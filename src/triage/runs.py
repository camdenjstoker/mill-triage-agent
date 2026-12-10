"""The web app's run index (the `runs` table) and the JSON views the API returns.

A run's full state lives in the LangGraph checkpointer (pipeline.get_run).
The runs table only keeps what the work queue lists, updated after every
step a worker finishes, so listing the queue never reads checkpoints.
"""

import json
from contextlib import closing
from datetime import datetime

from langchain_core.messages import AIMessage, ToolMessage

from triage import db


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def summarize(state: dict, form: dict | None = None) -> dict:
    """What the queue shows for one run, from its graph state (or just the form)."""
    report = state.get("report") or form or {}
    asset = state.get("asset") or {}
    triage = state.get("triage") or {}
    gate = state.get("gate") or {}
    draft = state.get("pending_draft") or ((state.get("drafts") or [None])[-1])
    return {
        "report_id": report.get("report_id"),
        "reporter": report.get("reporter"),
        "mill": report.get("mill"),
        "area": report.get("area"),
        "asset_id": report.get("asset_id"),
        "asset_name": asset.get("name"),
        "description": report.get("description"),
        "submitted_at": report.get("submitted_at"),
        "severity": triage.get("severity"),
        "safety": bool(gate.get("safety_risk") or triage.get("safety_flag")),
        "outcome": state.get("outcome"),
        "why": state.get("why"),
        "match_wo_id": state.get("match_wo_id"),
        "own_plan": bool(state.get("engineer_plan")),
        "wo_id": state.get("wo_id"),
        "crew_id": (state.get("route") or {}).get("crew_id") or (draft or {}).get("crew_id"),
        "attempt": len(state.get("drafts") or []) + (1 if state.get("pending_draft") else 0),
    }


def create(thread_id: str, form: dict) -> None:
    with closing(db.connect()) as conn, conn:
        conn.execute(
            "INSERT INTO runs (thread_id, report_id, created_at, updated_at, status, summary) VALUES (?, ?, ?, ?, 'queued', ?)",
            (thread_id, form["report_id"], now(), now(), json.dumps(summarize({}, form))),
        )


def set_status(thread_id: str, status: str, error: str | None = None) -> None:
    """Queued, running or error: no longer waiting for a person, so the queue's
    "waiting for approval" count drops while the agent works and comes back
    when update() records the next pause."""
    with closing(db.connect()) as conn, conn:
        conn.execute("UPDATE runs SET status = ?, error = ?, waiting_for = NULL, updated_at = ? WHERE thread_id = ?",
                     (status, error, now(), thread_id))


def update(thread_id: str, state: dict, waiting: dict | None) -> None:
    """After a worker finishes a step: waiting for a person, or done."""
    with closing(db.connect()) as conn, conn:
        conn.execute(
            """UPDATE runs SET status = ?, waiting_for = ?, summary = ?, error = NULL, updated_at = ?
               WHERE thread_id = ?""",
            ("waiting" if waiting else "done", waiting["type"] if waiting else None,
             json.dumps(summarize(state)), now(), thread_id),
        )


# A run plus the status of the work order it became (None if it has none)
SELECT_RUNS = """SELECT r.*, (SELECT w.status FROM work_orders w
                              WHERE w.wo_id = json_extract(r.summary, '$.wo_id')) AS wo_status FROM runs r"""


def row_view(row) -> dict:
    return {"thread_id": row["thread_id"], "report_id": row["report_id"], "created_at": row["created_at"],
            "updated_at": row["updated_at"], "status": row["status"], "waiting_for": row["waiting_for"],
            "error": row["error"], "wo_status": row["wo_status"], **json.loads(row["summary"])}


def get(thread_id: str) -> dict | None:
    with closing(db.connect()) as conn:
        row = conn.execute(f"{SELECT_RUNS} WHERE r.thread_id = ?", (thread_id,)).fetchone()
    return row_view(row) if row else None


def list_runs(limit: int = 200) -> list[dict]:
    """Newest first. The frontend sorts "needs a person" to the top."""
    with closing(db.connect()) as conn:
        rows = conn.execute(f"{SELECT_RUNS} ORDER BY r.created_at DESC, r.rowid DESC LIMIT ?", (limit,)).fetchall()
    return [row_view(r) for r in rows]


def thread_ids() -> list[str]:
    with closing(db.connect()) as conn:
        return [r[0] for r in conn.execute("SELECT thread_id FROM runs")]


def started_today() -> int:
    with closing(db.connect()) as conn:
        return conn.execute("SELECT COUNT(*) FROM runs WHERE created_at >= ?",
                            (datetime.now().strftime("%Y-%m-%d"),)).fetchone()[0]


def next_report_id() -> str:
    with closing(db.connect()) as conn:
        n = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    return f"R-{n + 1:04d}"


# --- Views of a run's state -------------------------------------------------------


def trace(messages: list) -> list[dict]:
    """An agent's conversation as tool calls, tool results and tokens, for the
    'what the agent did' panel. The prompts themselves are left out."""
    out = []
    for m in messages:
        if isinstance(m, AIMessage):
            tokens = (m.usage_metadata or {}).get("total_tokens", 0)
            for call in m.tool_calls:
                out.append({"kind": "tool_call", "name": call["name"], "args": call["args"], "tokens": tokens})
                tokens = 0
            if not m.tool_calls and m.content:
                out.append({"kind": "answer", "text": str(m.content)[:1000], "tokens": tokens})
        elif isinstance(m, ToolMessage):
            out.append({"kind": "tool_result", "name": m.name, "text": str(m.content)[:1500]})
    return out


STEPS = [  # (key, label, who does it)
    ("intake", "Intake", "code + AI"),
    ("classify", "Classify", "AI"),
    ("gate", "Safety gate", "code"),
    ("search", "Past-fix search", "AI + code check"),
    ("options", "3 options", "AI"),
    ("engineer", "Engineer picks", "person"),
    ("draft", "Draft + validate", "AI + code check"),
    ("review", "Supervisor approval", "person"),
]


def steps(state: dict, waiting: dict | None, status: str) -> list[dict]:
    """The run's path through the graph, each step done, waiting, running or not reached."""
    s = state
    rnd = s.get("round", 0)
    this_round = [d for d in s.get("decisions") or [] if d.get("round", 0) == rnd]
    busy = status in ("queued", "running")
    reached = {
        "intake": "report" in s,
        "classify": bool(s.get("triage")),
        "gate": bool(s.get("gate")),
        "search": "search_hits" in s,
        "options": bool(s.get("options")),
        # a pick, or "write my own plan" once the run has stopped there
        "engineer": bool(s.get("engineer_plan")) or bool(s.get("options")) and (s.get("engineer_pick") is not None
                                                or ("engineer_pick" in s and not busy)),
        "draft": bool(this_round or s.get("pending_draft") or s.get("outcome") in
                      ("approved", "rejected", "waiting_parts", "draft_failed")),
        "review": bool(this_round) and not s.get("pending_draft") and not s.get("back_to_options"),
    }
    if waiting:
        reached["engineer" if waiting["type"] == "engineer_pick" else "review"] = "waiting"
    out, stopped = [], False
    for key, label, who in STEPS:
        if key in ("options", "engineer") and s.get("match_wo_id") and not rnd:
            continue  # matched a past fix: the engineer path is not taken
        if key == "options" and rnd and not s.get("options") and (
                s.get("engineer_plan") or (waiting or {}).get("type") == "engineer_pick"):
            continue  # no options this round: the engineer writes the plan
        if key in ("search", "options", "engineer", "draft", "review") and s.get("outcome") in ("paged", "duplicate", "not_found"):
            continue
        state_ = "waiting" if reached[key] == "waiting" else "done" if reached[key] else "pending"
        if state_ == "pending" and status in ("queued", "running") and not stopped:
            state_, stopped = "running", True
        out.append({"key": key, "label": label, "who": who, "state": state_})
    return out


def run_view(thread_id: str, state: dict, waiting: dict | None, row: dict) -> dict:
    """Everything the run page needs, as JSON."""
    msgs = state.get("agent_messages", {})
    clean = {k: v for k, v in state.items() if k not in ("agent_messages", "form", "basis")}
    return {
        **row,
        "waiting": waiting,
        "state": clean,
        "steps": steps(state, waiting, row["status"]),
        "trace": {name: trace(m) for name, m in msgs.items()},
        "tokens": sum(((getattr(m, "usage_metadata", None) or {}).get("total_tokens", 0))
                      for ms in msgs.values() for m in ms),
    }
