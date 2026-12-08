"""Step 6 close-out: the crew's notes become a past fix the next search can find.

    open order + tech notes -> closeout agent (CloseoutSummary)
      -> check parts (code) -> close the order in mill.sqlite (code)
      -> add it to the past-fix vector store (code)
"""

from contextlib import closing
from datetime import datetime

from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy

from triage import db, past_fixes
from triage.agent import get_model, model_retry
from triage.models import CloseoutSummary, PastFix
from triage.tools import read_skill

CLOSEOUT_PROMPT = """\
You turn a maintenance crew's close-out notes into a clean past-fix record,
following the skill below.

{skill}
"""


def build_closeout_agent(model=None):
    """No tools: code puts the mill's parts list in the message. Left to call
    check_parts_inventory, Codex skipped it on 2 of 3 close-outs and recorded
    no parts at all."""
    return create_agent(
        model or get_model(),
        tools=[],
        system_prompt=CLOSEOUT_PROMPT.format(skill=read_skill("closeout_summary")),
        response_format=ToolStrategy(CloseoutSummary),
        middleware=[model_retry()],
        name="closeout",
    )


def open_order(wo_id: str) -> dict:
    with closing(db.connect()) as conn:
        row = conn.execute(
            """SELECT w.wo_id, w.asset_id, a.name AS asset_name, a.mill, w.status, w.priority,
                      w.symptom, w.crew_id, w.reported_at
               FROM work_orders w JOIN assets a USING (asset_id) WHERE w.wo_id = ?""",
            (wo_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"{wo_id} does not exist")
    if row["status"] == "closed":
        raise ValueError(f"{wo_id} is already closed")
    return dict(row)


def mill_parts(mill: str) -> str:
    """The mill's parts list, one line each, for the close-out message."""
    with closing(db.connect()) as conn:
        rows = conn.execute("SELECT part_id, description FROM parts_inventory WHERE mill = ?", (mill,)).fetchall()
    return "\n".join(f"- {r['part_id']}: {r['description']}" for r in rows)


def check_parts(summary: CloseoutSummary, mill: str) -> list[str]:
    """Every part used must exist at this mill. Stock is not checked: it was used."""
    errors = []
    with closing(db.connect()) as conn:
        for line in summary.parts:
            part = conn.execute("SELECT mill FROM parts_inventory WHERE part_id = ?", (line.part_id,)).fetchone()
            if part is None:
                errors.append(f"part {line.part_id} does not exist")
            elif part["mill"] != mill:
                errors.append(f"part {line.part_id} is stocked at the other mill")
    return errors


def close_order(wo: dict, summary: CloseoutSummary, closed_at: str) -> None:
    """Write the summary onto the order, mark it closed, and record the parts used."""
    with closing(db.connect()) as conn, conn:
        conn.execute(
            """UPDATE work_orders SET status = 'closed', symptom = ?, root_cause = ?, fix = ?,
                      hours = ?, closed_at = ? WHERE wo_id = ?""",
            (summary.symptom, summary.root_cause, summary.fix, summary.hours, closed_at, wo["wo_id"]),
        )
        conn.execute("DELETE FROM work_order_parts WHERE wo_id = ?", (wo["wo_id"],))
        conn.executemany("INSERT INTO work_order_parts (wo_id, part_id, qty) VALUES (?, ?, ?)",
                         [(wo["wo_id"], p.part_id, p.qty) for p in summary.parts])


def close_out(wo_id: str, notes: str, agent, closed_at: str | None = None) -> PastFix:
    """Summarize the notes, close the order, and make it searchable.

    A part the agent names that does not exist goes back to it once with the
    errors; if it still fails, nothing is written and ValueError is raised.
    """
    wo = open_order(wo_id)
    message = (
        f"Work order {wo_id} on {wo['asset_name']} ({wo['asset_id']}), {wo['mill']} mill.\n"
        f"Reported: {wo['symptom']}\nCrew: {wo['crew_id']}\n\nClose-out notes from the crew:\n{notes}\n\n"
        f"Parts stocked at this mill (map the parts the notes name to these part_ids):\n{mill_parts(wo['mill'])}"
    )
    messages = [{"role": "user", "content": message}]
    for _ in range(2):
        result = agent.invoke({"messages": messages})
        summary: CloseoutSummary = result["structured_response"]
        errors = check_parts(summary, wo["mill"])
        if not errors:
            break
        messages = result["messages"] + [{"role": "user", "content": "Fix these and summarize again:\n- " + "\n- ".join(errors)}]
    else:
        raise ValueError(f"{wo_id}: close-out parts still invalid: {errors}")

    closed_at = closed_at or datetime.now().strftime("%Y-%m-%d %H:%M")
    close_order(wo, summary, closed_at)
    past_fixes.add_fix(wo_id)
    return PastFix(**summary.model_dump(), wo_id=wo_id, asset_id=wo["asset_id"], mill=wo["mill"], closed_at=closed_at)
