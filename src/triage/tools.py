"""Agent tools that read the mill database.

The type hints become each tool's input schema and the docstring becomes the
description the model reads, so both are written for the model.
"""

from contextlib import closing
from dataclasses import dataclass, field

from langchain.tools import ToolRuntime, tool

from triage import db
from triage.models import WorkOrderDraft


def get_asset(asset_id: str) -> dict | None:
    """Asset record joined with its default crew, or None. Used by tools and code."""
    with closing(db.connect()) as conn:
        row = conn.execute(
            """SELECT a.asset_id, a.mill, a.area, a.name, a.asset_type, a.criticality,
                      a.crew_id AS default_crew_id, c.trade AS default_crew_trade
               FROM assets a JOIN crew_map c USING (crew_id)
               WHERE a.asset_id = ?""",
            (asset_id.strip().upper(),),
        ).fetchone()
    return dict(row) if row else None


def get_open_work_orders(asset_id: str) -> list[dict]:
    """Every work order on the asset that is not closed, newest first."""
    with closing(db.connect()) as conn:
        rows = conn.execute(
            """SELECT wo_id, status, priority, symptom, crew_id, reported_at
               FROM work_orders
               WHERE asset_id = ? AND status != 'closed'
               ORDER BY reported_at DESC""",
            (asset_id.strip().upper(),),
        ).fetchall()
    return [dict(r) for r in rows]


@tool
def lookup_asset(asset_id: str) -> dict:
    """Look up a machine by its asset ID, e.g. 'PM3-PRESS-01' or 'SM-HR-01'.

    Returns the mill, area, machine name, criticality (A = most critical) and
    the asset's default crew. If the ID is not in the asset list, returns
    found=false: do not guess a different asset.
    """
    asset = get_asset(asset_id)
    if asset is None:
        return {"found": False, "asset_id": asset_id, "message": f"Asset {asset_id} not found"}
    return {"found": True, **asset}


@tool
def find_open_work_orders(asset_id: str) -> dict:
    """List the open work orders (approved or in_progress) on one machine.

    Use this to decide whether a new report repeats a problem that is already
    being worked. Each order has wo_id, status, priority, symptom, crew_id and
    reported_at. These are the ONLY open orders: if the list is empty, the
    report cannot be a duplicate. Never use a wo_id that is not in this list.
    """
    orders = get_open_work_orders(asset_id)
    # A bare [] made Codex re-call the tool and sometimes invent an order ID,
    # so the empty case is spelled out.
    message = f"{len(orders)} open work order(s) on {asset_id}" if orders else (
        f"No open work orders on {asset_id}. This report is not a duplicate."
    )
    return {"asset_id": asset_id, "open_work_orders": orders, "message": message}


INTAKE_TOOLS = [lookup_asset, find_open_work_orders]


# --- Skills: markdown instructions loaded only when a step needs them ---------

SKILLS_DIR = db.DATA_DIR.parent / "skills"

# One line per skill, shown in the system prompt so the model knows what to load.
SKILLS = {
    "mill_severity": "P1-P4 definitions for both mills, the Urgent rule, safety flag, examples",
    "work_order_writer": "Work order format and rules",
    "safety_hazards": "LOTO points, permits and hazards by area",
    "troubleshoot_3_options": "How to give 3 ranked troubleshooting options",
    "closeout_summary": "Turning close-out notes into a past-fix record",
}


def skills_prompt(names: list[str]) -> str:
    """The skills list for one agent's system prompt: only the skills that step uses."""
    return "\n".join(f"- {n}: {SKILLS[n]}" for n in names)


def read_skill(name: str) -> str:
    """One skill's markdown, for code that puts a skill straight into a prompt."""
    path = SKILLS_DIR / f"{name}.md"
    if name not in SKILLS or not path.exists():
        raise FileNotFoundError(f"No skill named {name!r}. Available: {', '.join(SKILLS)}")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise ValueError(f"Skill {name} is empty")
    return text


@tool
def load_skill(name: str) -> str:
    """Load one skill's instructions by name. Call this before the step that needs it."""
    try:
        return read_skill(name)
    except (FileNotFoundError, ValueError) as e:
        return str(e)


def get_crew(crew_id: str) -> dict:
    """One crew_map row: trade, CMMS queue, channel, on-call supervisor."""
    with closing(db.connect()) as conn:
        return dict(conn.execute("SELECT * FROM crew_map WHERE crew_id = ?", (crew_id,)).fetchone())


# --- Step 4: past fixes ------------------------------------------------------

@tool
def search_past_fixes(query: str, mill: str) -> list[dict]:
    """Find the 3 closed work orders most similar to a problem description.

    query: the problem in plain words; start with the reporter's description.
    mill: 'pulp_paper' or 'sawmill' (only that mill's fixes are searched).
    Each result has wo_id, asset_id, symptom, cause, fix, parts and score
    (cosine similarity, higher is closer; above about 0.6 is usually related).
    """
    from triage.past_fixes import search

    return search(query, mill, k=3)


@tool
def get_asset_history(asset_id: str) -> list[dict]:
    """The last 10 closed work orders on one machine, newest first.

    Use it to spot repeat failures (the same part failing again).
    """
    from triage.past_fixes import asset_history

    return asset_history(asset_id)


SEARCH_TOOLS = [search_past_fixes, get_asset_history]


# --- Step 5: parts, save (needs approval) --------------------------------------


@dataclass
class DraftContext:
    """Facts about the report that code sets; the draft agent never fills these."""

    report_id: str
    asset_id: str
    mill: str
    priority: str
    safety_flag: bool
    reported_at: str
    # The source the draft must name: the matched past fix, "engineer_plan", or None = engineer_option
    source_wo_id: str | None = None
    safety_controls: list[str] = field(default_factory=list)
    # The one save_work_order call a supervisor approved. Code sets it from the
    # supervisor's answer; without it nothing saves, whatever the model does.
    approved_call_id: str | None = None


@tool
def check_parts_inventory(mill: str, part_ids: list[str] | None = None, search: str = "") -> list[dict]:
    """Look up storeroom parts for one mill ('pulp_paper' or 'sawmill').

    Give part_ids to check those exact parts, or search to find parts by words
    in the description (e.g. 'bearing', 'seal'). Returns part_id, description,
    qty_on_hand and storeroom_location. qty_on_hand 0 means out of stock.
    """
    sql = "SELECT part_id, description, qty_on_hand, storeroom_location FROM parts_inventory WHERE mill = ?"
    args: list = [mill]
    if part_ids:
        sql += f" AND part_id IN ({','.join('?' * len(part_ids))})"
        args += [p.strip().upper() for p in part_ids]
    elif search:
        sql += " AND lower(description) LIKE ?"
        args.append(f"%{search.lower()}%")
    with closing(db.connect()) as conn:
        rows = [dict(r) for r in conn.execute(sql, args).fetchall()]
    return rows or [{"message": "No parts found. Use only part_ids you have seen."}]


@tool
def save_work_order(draft: WorkOrderDraft, runtime: ToolRuntime[DraftContext]) -> str:
    """Save the work order. A supervisor approves or rejects it first.

    If the draft has problems, nothing is saved and you get the list of
    problems to fix. If the supervisor rejects it, you get their reason.
    """
    from triage.rules import save_approved, validate_draft

    ctx = runtime.context
    errors, short = validate_draft(draft, ctx)
    if errors:
        return "NOT SAVED. Fix these and call save_work_order again:\n- " + "\n- ".join(errors)
    if not ctx.approved_call_id or runtime.tool_call_id != ctx.approved_call_id:
        # Belt and braces: the approval pause should make this unreachable. Only a
        # supervisor's approve, recorded by code, can save a work order.
        return "NOT SAVED: a supervisor has not approved this draft. Call save_work_order again for review."
    wo_id = save_approved(draft, ctx)
    if short:
        return f"Saved as {wo_id} (approved). PARTS TO ORDER: " + "; ".join(short) + ". A planner will order them."
    return f"Saved as {wo_id} (approved)."


DRAFT_TOOLS = [check_parts_inventory, save_work_order]
