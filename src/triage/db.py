"""The mill's data: data/mill.sqlite, rebuilt from the seed CSVs in data/.

The CSVs are the source of truth you edit. This file builds a fresh database
from them, so every eval run starts from the same data. Agent tools read and
write the database; nothing writes back to the CSVs.

Rebuild:  uv run python -m triage.db
"""

import csv
import sqlite3
from contextlib import closing
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DB_PATH = DATA_DIR / "mill.sqlite"

SCHEMA = """
CREATE TABLE crew_map (
    crew_id            TEXT PRIMARY KEY,
    mill               TEXT NOT NULL CHECK (mill IN ('pulp_paper', 'sawmill')),
    trade              TEXT NOT NULL CHECK (trade IN ('millwright', 'electrical', 'instrumentation', 'saw_filer')),
    cmms_queue         TEXT NOT NULL,
    channel            TEXT NOT NULL,
    on_call_supervisor TEXT NOT NULL
);

CREATE TABLE assets (
    asset_id     TEXT PRIMARY KEY,
    mill         TEXT NOT NULL CHECK (mill IN ('pulp_paper', 'sawmill')),
    area         TEXT NOT NULL,
    name         TEXT NOT NULL,
    asset_type   TEXT NOT NULL,
    criticality  TEXT NOT NULL CHECK (criticality IN ('A', 'B', 'C')),
    crew_id      TEXT NOT NULL REFERENCES crew_map (crew_id)
);

CREATE TABLE parts_inventory (
    part_id            TEXT PRIMARY KEY,
    description        TEXT NOT NULL,
    mill               TEXT NOT NULL CHECK (mill IN ('pulp_paper', 'sawmill')),
    qty_on_hand        INTEGER NOT NULL CHECK (qty_on_hand >= 0),
    min_qty            INTEGER NOT NULL DEFAULT 0,
    storeroom_location TEXT NOT NULL,
    unit_cost          REAL CHECK (unit_cost >= 0)  -- catalog price, for close-out estimates
);

-- Every saved work order, in its lifecycle: approved -> in_progress -> closed.
-- Drafts and rejections live in the agent's thread until a supervisor approves.
-- Past fixes = status 'closed'; duplicates check = any other status.
CREATE TABLE work_orders (
    wo_id        TEXT PRIMARY KEY,
    asset_id     TEXT NOT NULL REFERENCES assets (asset_id),
    status       TEXT NOT NULL CHECK (status IN ('approved', 'in_progress', 'closed')),
    priority     TEXT NOT NULL CHECK (priority IN ('P1', 'P2', 'P3', 'P4')),
    safety_flag  INTEGER NOT NULL DEFAULT 0 CHECK (safety_flag IN (0, 1)),
    symptom      TEXT NOT NULL,
    root_cause   TEXT,
    fix          TEXT,
    hours        REAL CHECK (hours > 0),
    crew_id      TEXT NOT NULL REFERENCES crew_map (crew_id),
    reported_at  TEXT NOT NULL,
    closed_at    TEXT,
    -- The approved plan, saved with the order so the crew can open it.
    report_id    TEXT,
    title        TEXT,
    plan         TEXT,  -- JSON: likely_cause, steps, loto_required, permits, est_hours
    -- What the crew entered at close-out.
    closeout_notes TEXT,
    closed_by    TEXT,
    other_costs  TEXT   -- JSON: [{description, amount}], e.g. a vendor part or a rental
);

-- Parts used (closed orders) or needed (open orders), one row per part.
CREATE TABLE work_order_parts (
    wo_id    TEXT NOT NULL REFERENCES work_orders (wo_id),
    part_id  TEXT NOT NULL REFERENCES parts_inventory (part_id),
    qty      INTEGER NOT NULL CHECK (qty > 0),
    unit_cost REAL CHECK (unit_cost >= 0),  -- set at close-out: the price the crew used
    PRIMARY KEY (wo_id, part_id)
);

-- The web app's runs, one per submitted report. The run itself (state, drafts,
-- decisions) is in the LangGraph checkpointer; this is the index the work
-- queue lists, so it needs no checkpoint reads. Not loaded from a CSV.
CREATE TABLE runs (
    thread_id    TEXT PRIMARY KEY,
    report_id    TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('queued', 'running', 'waiting', 'done', 'error')),
    waiting_for  TEXT CHECK (waiting_for IN ('engineer_pick', 'supervisor_review')),
    summary      TEXT NOT NULL,  -- JSON: what the queue shows
    error        TEXT
);
"""

# Load order matters: a table loads after the tables it references.
TABLES = ["crew_map", "assets", "parts_inventory", "work_orders", "work_order_parts"]


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    """Open the mill database with foreign keys on and rows usable as dicts.

    DB_PATH is read at call time, so tests can point it at a temp file.
    """
    conn = sqlite3.connect(db_path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# Columns added after the first deploy. upgrade() adds them to a database built
# before they existed (the Railway volume keeps its database across deploys).
ADDED_COLUMNS = {
    "parts_inventory": ["unit_cost REAL"],
    "work_orders": ["report_id TEXT", "title TEXT", "plan TEXT", "closeout_notes TEXT",
                    "closed_by TEXT", "other_costs TEXT"],
    "work_order_parts": ["unit_cost REAL"],
}


def upgrade(db_path: Path | None = None, csv_dir: Path = DATA_DIR) -> list[str]:
    """Add missing columns and fill in catalog prices the seed has. Safe to rerun."""
    added = []
    with closing(connect(db_path)) as conn, conn:
        for table, cols in ADDED_COLUMNS.items():
            have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for col in cols:
                if col.split()[0] not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
                    added.append(f"{table}.{col.split()[0]}")
        with open(csv_dir / "parts_inventory.csv", newline="", encoding="utf-8") as f:
            prices = [(r["unit_cost"], r["part_id"]) for r in csv.DictReader(f) if r.get("unit_cost")]
        conn.executemany("UPDATE parts_inventory SET unit_cost = ? WHERE part_id = ? AND unit_cost IS NULL", prices)
    return added


def build(db_path: Path | None = None, csv_dir: Path = DATA_DIR) -> dict[str, int]:
    """Delete the database and rebuild it from the seed CSVs. Returns row counts."""
    db_path = db_path or DB_PATH
    db_path.unlink(missing_ok=True)
    conn = connect(db_path)
    counts = {}
    with conn:
        conn.executescript(SCHEMA)
        for table in TABLES:
            with open(csv_dir / f"{table}.csv", newline="", encoding="utf-8") as f:
                rows = [{k: (v or None) for k, v in row.items()} for row in csv.DictReader(f)]
            if rows:
                cols = list(rows[0])
                conn.executemany(
                    f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                    [tuple(r[c] for c in cols) for r in rows],
                )
            counts[table] = len(rows)
    conn.close()
    return counts


if __name__ == "__main__":
    for table, n in build().items():
        print(f"{table:18} {n} rows")
    print(f"Built {DB_PATH}")
