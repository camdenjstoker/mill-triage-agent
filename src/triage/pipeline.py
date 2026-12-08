"""Runs the steps in order. Each step is either code (rules.py) or one agent.

    intake -> classify -> safety gate -> emergency check     (steps 2-3)
      emergency -> page the supervisor and stop, even if intake found a duplicate
      duplicate -> stop, linked to the open order
      otherwise -> search past fixes -> match check          (step 4)
          match    -> "draft" (step 5 picks up here); a safety risk
                      carries its required controls, to go first
          no match -> 3 options (unverified) -> engineer review,
                      with the safety skill and controls on a safety risk

A safety risk with a known fix is drafted from that fix, controls first,
instead of going to the engineer as unverified options.

    draft (step 5) -> validate (code, retried by the agent) -> supervisor
      approve -> saved, routed to the crew
      reject  -> reason back to the draft agent, redraft; 2nd reject -> engineer
    The engineer path drafts from the option the engineer picks (unverified).

`supervisor` and `engineer` are functions passed to run_report, so the evals
can stand in for the people. Without a supervisor the run stops at "draft".
"""

import json
from contextlib import closing
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.messages import ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from triage import db
from triage.agent import (build_classify_agent, build_draft_agent, build_intake_agent,
                          build_options_agent, build_search_agent, classify_message, draft_message,
                          options_message, report_message)
from triage.models import Triage, TroubleshootOptions, WorkOrderDraft
from triage.past_fixes import asset_history, closed_orders, search
from triage.rules import (GateResult, IntakeResult, apply_urgent_rule, emergency_check,
                          engineer_review, intake, match_check, page_supervisor, route_and_notify,
                          safety_gate)
from triage.tools import DraftContext

Outcome = Literal["not_found", "duplicate", "paged", "engineer", "draft",
                  "approved", "rejected", "waiting_parts", "draft_failed"]


@dataclass
class Agents:
    intake: object
    classify: object
    search: object
    options: object
    options_safety: object
    draft: object
    draft_safety: object

    @classmethod
    def build(cls, model=None, checkpointer=None):
        """checkpointer: the SqliteSaver from memory.open_memory() in production. The
        default InMemorySaver keeps eval runs from resuming old threads."""
        cp = checkpointer or InMemorySaver()
        return cls(build_intake_agent(model), build_classify_agent(model), build_search_agent(model),
                   build_options_agent(model), build_options_agent(model, safety=True),
                   build_draft_agent(model, cp), build_draft_agent(model, cp, safety=True))


@dataclass
class RunResult:
    outcome: Outcome
    intake: IntakeResult
    triage: Triage | None = None
    gate: GateResult | None = None
    why: str = ""
    page: str | None = None
    match_wo_id: str | None = None   # set when outcome is "draft"
    match_score: float | None = None
    search_hits: list[str] = field(default_factory=list)  # every wo_id the search agent saw
    safety_controls: list[str] = field(default_factory=list)  # required_controls of matched safety rules
    options: TroubleshootOptions | None = None
    drafts: list[WorkOrderDraft] = field(default_factory=list)  # every draft the supervisor saw
    decisions: list[dict] = field(default_factory=list)
    wo_id: str | None = None
    route: dict | None = None
    messages: dict = field(default_factory=dict)  # agent name -> its messages, for evals


def ask(agent, content: str) -> dict:
    return agent.invoke({"messages": [{"role": "user", "content": content}]})


def tool_hits(messages, tools=("search_past_fixes", "get_asset_history")) -> list[str]:
    """wo_ids returned by the search tools, in the order the agent saw them."""
    seen = []
    for m in messages:
        if isinstance(m, ToolMessage) and m.name in tools:
            try:
                rows = json.loads(m.content)
            except (TypeError, ValueError):  # a tool error message, not results
                continue
            for row in rows:
                if row["wo_id"] not in seen:
                    seen.append(row["wo_id"])
    return seen


def run_report(data: dict, agents: Agents, supervisor=None, engineer=None) -> RunResult:
    # 1. Intake (code + intake agent)
    got = intake(data, agents.intake)
    msgs = {"intake": got.messages}
    if got.status == "not_found":
        return RunResult(got.status, got, why=got.reason, messages=msgs)
    report, asset = got.report, got.asset

    # 2. Classify (classify agent with mill_severity), then the Urgent rule (code)
    result = ask(agents.classify, classify_message(report, asset))
    msgs["classify"] = result["messages"]
    triage = apply_urgent_rule(result["structured_response"], report)

    # 3. Safety gate and emergency check (code). A duplicate is still checked:
    # an open order on the machine must never silence an emergency.
    gate = safety_gate(report, triage)
    run = RunResult("engineer", got, triage, gate, messages=msgs)
    if gate.safety_risk:
        emergency, why = emergency_check(report, triage, gate)
        if emergency:
            if triage.severity != "P1":  # the code backstop overruled the model
                run.triage = triage.model_copy(update={"severity": "P1", "safety_flag": True})
            if got.status == "duplicate":
                why += f" (also linked to open {got.duplicate_of})"
            run.outcome, run.why = "paged", why
            run.page = page_supervisor(report, asset, run.triage, why)
            return run
    if got.status == "duplicate":
        run.outcome, run.why = "duplicate", got.reason
        return run
    if gate.safety_risk:
        # Safety risk, not an emergency: search like any report, controls go first
        run.safety_controls = [r["required_controls"] for r in gate.rules]

    # 4. Search past fixes (search agent), then the match check (code)
    result = ask(agents.search, report_message(report))
    msgs["search"] = result["messages"]
    run.search_hits = tool_hits(result["messages"])
    wo_id, score, why = match_check(report, result["structured_response"], set(run.search_hits))
    run.match_score = score
    if wo_id:
        run.outcome, run.match_wo_id, run.why = "draft", wo_id, why
        if supervisor is None:
            return run
        fix = next(f for f in closed_orders() if f["wo_id"] == wo_id)
        basis = f"Past fix to follow ({wo_id}):\n" + json.dumps(
            {k: fix[k] for k in ("symptom", "root_cause", "fix", "parts", "hours", "crew_id")}, indent=1)
        return draft_and_approve(run, agents, basis, wo_id, supervisor)
    if gate.safety_risk:
        propose_options(run, agents.options_safety, f"safety risk ({gate.why}), {why}",
                        controls=run.safety_controls)
    else:
        propose_options(run, agents.options, why)
    if supervisor is None or engineer is None or (pick := engineer(run)) is None:
        return run  # the engineer writes their own plan
    option = run.options.options[pick]
    basis = "Engineer's chosen option (UNVERIFIED, use source engineer_option):\n" + option.model_dump_json(indent=1)
    return draft_and_approve(run, agents, basis, None, supervisor)


def propose_options(run: RunResult, agent, why: str, controls: list[str] = ()) -> RunResult:
    """3 unverified options for an engineer, with history and close-but-wrong fixes as context."""
    report, asset = run.intake.report, run.intake.asset
    near = [h for h in search(report.description, report.mill) if h["wo_id"] not in {run.match_wo_id}]
    msg = options_message(report, asset, run.triage, asset_history(report.asset_id), near, list(controls))
    result = ask(agent, msg)
    run.messages["options"] = result["messages"]
    run.options = result["structured_response"]
    run.outcome, run.why = "engineer", why
    engineer_review(report, run.options, why)
    return run


def draft_and_approve(run: RunResult, agents: Agents, basis: str, source_wo_id: str | None, supervisor) -> RunResult:
    """Draft, then loop on the supervisor's decisions. Code counts the rejections."""
    report, asset, triage = run.intake.report, run.intake.asset, run.triage
    safety = bool(run.safety_controls) or triage.safety_flag
    agent = agents.draft_safety if safety else agents.draft
    ctx = DraftContext(report.report_id, report.asset_id, report.mill, triage.severity, safety,
                       report.submitted_at.isoformat(timespec="minutes"), source_wo_id, run.safety_controls)
    config = {"configurable": {"thread_id": report.report_id}}
    with closing(db.connect()) as conn:
        crews = [dict(r) for r in conn.execute("SELECT crew_id, trade FROM crew_map WHERE mill = ?", (report.mill,))]
    msg = draft_message(report, asset, triage, crews, basis, asset_history(report.asset_id), run.safety_controls)

    result = agent.invoke({"messages": [{"role": "user", "content": msg}]}, config, context=ctx)
    while "__interrupt__" in result:
        request = result["__interrupt__"][0].value["action_requests"][0]
        draft = WorkOrderDraft.model_validate(request["args"]["draft"])
        run.drafts.append(draft)
        decision = supervisor(run, draft)
        run.decisions.append(decision)
        if decision["type"] == "reject" and sum(d["type"] == "reject" for d in run.decisions) >= 2:
            run.outcome, run.why = "engineer", f"rejected twice: {decision.get('message', '')}"
            log_messages(run, agent, config)
            return run
        result = agent.invoke(Command(resume={"decisions": [decision]}), config, context=ctx)
    log_messages(run, agent, config)

    saved = [m.content for m in result["messages"] if isinstance(m, ToolMessage) and str(m.content).startswith("Saved as ")]
    if saved:
        run.wo_id = saved[-1].split()[2]
        run.outcome, run.why = "approved", f"approved as {run.wo_id}"
        run.route = route_and_notify(run.wo_id, run.drafts[-1], report)
    elif any("WAITING ON PARTS" in str(m.content) for m in result["messages"] if isinstance(m, ToolMessage)):
        run.outcome, run.why = "waiting_parts", "a part is out of stock; sent to a planner"
    elif run.decisions and run.decisions[-1]["type"] == "reject":
        # The agent took the rejection as final (e.g. "not now") and did not redraft
        run.outcome, run.why = "rejected", f"closed by supervisor: {run.decisions[-1].get('message', '')}"
    else:
        run.outcome, run.why = "draft_failed", "no valid draft after 3 tries; sent to a person"
    return run


def log_messages(run: RunResult, agent, config):
    run.messages["draft"] = agent.get_state(config).values.get("messages", [])
