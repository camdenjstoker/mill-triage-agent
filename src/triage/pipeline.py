"""Runs the steps in order. Each step is either code (rules.py) or one agent.

    intake -> classify -> safety gate -> emergency check     (steps 2-3)
      emergency -> page the supervisor and stop
      otherwise -> search past fixes -> match check          (step 4)
          match    -> "draft" (step 5 picks up here); a safety risk
                      carries its required controls, to go first
          no match -> 3 options (unverified) -> engineer review,
                      with the safety skill and controls on a safety risk

A safety risk with a known fix is drafted from that fix, controls first,
instead of going to the engineer as unverified options.
"""

import json
from dataclasses import dataclass, field
from typing import Literal

from langchain_core.messages import ToolMessage

from triage.agent import (build_classify_agent, build_intake_agent, build_options_agent,
                          build_search_agent, classify_message, options_message, report_message)
from triage.models import Triage, TroubleshootOptions
from triage.past_fixes import asset_history, search
from triage.rules import (GateResult, IntakeResult, apply_urgent_rule, emergency_check,
                          engineer_review, intake, match_check, page_supervisor, safety_gate)

Outcome = Literal["not_found", "duplicate", "paged", "engineer", "draft"]


@dataclass
class Agents:
    intake: object
    classify: object
    search: object
    options: object
    options_safety: object

    @classmethod
    def build(cls, model=None):
        return cls(build_intake_agent(model), build_classify_agent(model), build_search_agent(model),
                   build_options_agent(model), build_options_agent(model, safety=True))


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


def run_report(data: dict, agents: Agents) -> RunResult:
    # 1. Intake (code + intake agent)
    got = intake(data, agents.intake)
    msgs = {"intake": got.messages}
    if got.status != "new":
        return RunResult(got.status, got, why=got.reason, messages=msgs)
    report, asset = got.report, got.asset

    # 2. Classify (classify agent with mill_severity), then the Urgent rule (code)
    result = ask(agents.classify, classify_message(report, asset))
    msgs["classify"] = result["messages"]
    triage = apply_urgent_rule(result["structured_response"], report)

    # 3. Safety gate and emergency check (code)
    gate = safety_gate(report, triage)
    run = RunResult("engineer", got, triage, gate, messages=msgs)
    if gate.safety_risk:
        emergency, why = emergency_check(report, triage, gate)
        if emergency:
            if triage.severity != "P1":  # the code backstop overruled the model
                run.triage = triage.model_copy(update={"severity": "P1", "safety_flag": True})
            run.outcome, run.why = "paged", why
            run.page = page_supervisor(report, asset, run.triage, why)
            return run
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
        return run
    if gate.safety_risk:
        return propose_options(run, agents.options_safety, f"safety risk ({gate.why}), {why}",
                               controls=run.safety_controls)
    return propose_options(run, agents.options, why)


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
