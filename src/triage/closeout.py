"""Step 6 close-out: the crew's notes become a past fix the next search can find.

    open order + tech notes -> closeout agent (CloseoutSummary)
      -> check parts (code) -> close the order in mill.sqlite (code)
      -> add it to the past-fix vector store (code)
"""

import json
from contextlib import closing
from datetime import datetime

from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy

from triage import db, past_fixes
from triage.agent import get_model, model_retry
from triage.models import CloseoutSummary, OtherCost, PartLine, PastFix, UsedPart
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


def check_parts(lines, mill: str) -> list[str]:
    """Every part used must exist at this mill. Stock is not checked: it was used."""
    errors = []
    with closing(db.connect()) as conn:
        for line in lines:
            part = conn.execute("SELECT mill FROM parts_inventory WHERE part_id = ?", (line.part_id,)).fetchone()
            if part is None:
                errors.append(f"part {line.part_id} does not exist")
            elif part["mill"] != mill:
                errors.append(f"part {line.part_id} is stocked at the other mill")
    return errors


def planned_parts(wo_id: str) -> list[UsedPart]:
    with closing(db.connect()) as conn:
        rows = conn.execute("SELECT part_id, qty FROM work_order_parts WHERE wo_id = ?", (wo_id,)).fetchall()
    return [UsedPart(part_id=r["part_id"], qty=r["qty"]) for r in rows]


def catalog(part_ids: list[str]) -> dict[str, dict]:
    with closing(db.connect()) as conn:
        rows = conn.execute(
            f"SELECT part_id, description, unit_cost FROM parts_inventory WHERE part_id IN ({','.join('?' * len(part_ids))})",
            part_ids).fetchall()
    return {r["part_id"]: dict(r) for r in rows}


def close_order(wo: dict, summary: CloseoutSummary, closed_at: str, *, prices: dict[str, float | None] | None = None,
                notes: str | None = None, closed_by: str | None = None, other_costs: list[OtherCost] = ()) -> None:
    """Write the summary onto the order, mark it closed, and record the parts used
    with the price of each (the crew's, else the catalog's)."""
    prices = prices or {}
    known = catalog([p.part_id for p in summary.parts]) if summary.parts else {}
    with closing(db.connect()) as conn, conn:
        conn.execute(
            """UPDATE work_orders SET status = 'closed', symptom = ?, root_cause = ?, fix = ?, hours = ?,
                      closed_at = ?, closeout_notes = ?, closed_by = ?, other_costs = ? WHERE wo_id = ?""",
            (summary.symptom, summary.root_cause, summary.fix, summary.hours, closed_at, notes, closed_by,
             json.dumps([c.model_dump() for c in other_costs]) if other_costs else None, wo["wo_id"]),
        )
        conn.execute("DELETE FROM work_order_parts WHERE wo_id = ?", (wo["wo_id"],))
        conn.executemany(
            "INSERT INTO work_order_parts (wo_id, part_id, qty, unit_cost) VALUES (?, ?, ?, ?)",
            [(wo["wo_id"], p.part_id, p.qty,
              prices.get(p.part_id) if prices.get(p.part_id) is not None else (known.get(p.part_id) or {}).get("unit_cost"))
             for p in summary.parts])


def close_out(wo_id: str, notes: str, agent, closed_at: str | None = None, *, parts: list[UsedPart] | None = None,
              hours: float | None = None, other_costs: list[OtherCost] = (), closed_by: str | None = None,
              plan: dict | None = None, plan_finished: bool = False) -> PastFix:
    """Summarize the notes, close the order, and make it searchable.

    parts: what the crew entered on the form. When given, that list is the record
    (the agent only writes the text); when None, the agent maps the parts the notes
    name to part_ids. A part the agent names that does not exist goes back to it
    once with the errors; if it still fails, nothing is written and ValueError is raised.
    hours: the crew's labour hours, which win over the agent's reading of the notes.
    plan_finished: the crew did the approved plan as written, so notes are optional
    and the agent summarizes the plan. Without notes, planned parts and hours stand
    in for what the crew did not enter.
    """
    wo = open_order(wo_id)
    notes = notes.strip()
    plan_text = ""
    if plan_finished:
        if not (plan and plan.get("steps")):
            raise ValueError(f"{wo_id} has no saved plan: add a note on what was done")
        est = plan.get("est_hours")
        if not notes:
            if parts is None:
                parts = planned_parts(wo_id)
            hours = hours or est
            if not hours:
                raise ValueError(f"{wo_id}: the plan has no hours estimate, so enter the labour hours")
        plan_text = ("The crew confirms they finished the approved plan as written:\n"
                     + "\n".join(f"{i}. {step}" for i, step in enumerate(plan["steps"], 1))
                     + (f"\nLikely cause in the plan: {plan['likely_cause']}" if plan.get("likely_cause") else "")
                     + (f"\nHours estimated in the plan: {est:g}" if est else "") + "\n\n")
    elif not notes:
        raise ValueError(f"{wo_id}: add a note, or confirm the plan was finished")
    if parts is not None:
        merged: dict[str, UsedPart] = {}
        for line in parts:  # the same part twice on the form is one line
            if line.part_id in merged:
                line = line.model_copy(update={"qty": merged[line.part_id].qty + line.qty})
            merged[line.part_id] = line
        parts = list(merged.values())
        if errors := check_parts(parts, wo["mill"]):
            raise ValueError(f"{wo_id}: " + "; ".join(errors))
        names = catalog([p.part_id for p in parts]) if parts else {}
        parts_text = ("Parts the crew used (from their form; this is the full list):\n"
                      + ("\n".join(f"- {p.part_id} x{p.qty}: {names[p.part_id]['description']}" for p in parts) or "- none"))
    else:
        parts_text = f"Parts stocked at this mill (map the parts the notes name to these part_ids):\n{mill_parts(wo['mill'])}"
    message = (
        f"Work order {wo_id} on {wo['asset_name']} ({wo['asset_id']}), {wo['mill']} mill.\n"
        f"Reported: {wo['symptom']}\nCrew: {wo['crew_id']}\n\nClose-out notes from the crew:\n{notes or '(none)'}\n\n"
        + plan_text
        + (f"Labour hours logged by the crew: {hours:g}\n\n" if hours else "")
        + parts_text
    )
    messages = [{"role": "user", "content": message}]
    for _ in range(2):
        result = agent.invoke({"messages": messages})
        summary: CloseoutSummary = result["structured_response"]
        if parts is not None:  # the crew's list is the record
            summary = summary.model_copy(update={"parts": [PartLine(part_id=p.part_id, qty=p.qty) for p in parts]})
        errors = check_parts(summary.parts, wo["mill"])
        if not errors:
            break
        messages = result["messages"] + [{"role": "user", "content": "Fix these and summarize again:\n- " + "\n- ".join(errors)}]
    else:
        raise ValueError(f"{wo_id}: close-out parts still invalid: {errors}")
    if hours:
        summary = summary.model_copy(update={"hours": hours})

    closed_at = closed_at or datetime.now().strftime("%Y-%m-%d %H:%M")
    close_order(wo, summary, closed_at, prices={p.part_id: p.unit_cost for p in parts or []},
                notes="\n".join(filter(None, [plan_finished and "Plan finished as written.", notes])), closed_by=closed_by, other_costs=list(other_costs))
    past_fixes.add_fix(wo_id)
    return PastFix(**summary.model_dump(), wo_id=wo_id, asset_id=wo["asset_id"], mill=wo["mill"], closed_at=closed_at)
