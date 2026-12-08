"""Runs the steps in order. Each step is either code (rules.py) or one agent.

Step 3: intake -> classify -> safety gate -> emergency check.
Later steps add search, draft, approval and routing after these.
"""

from dataclasses import dataclass, field
from typing import Literal

from triage.agent import build_classify_agent, build_intake_agent, classify_message
from triage.models import Triage
from triage.rules import (GateResult, IntakeResult, apply_urgent_rule, emergency_check, intake,
                          page_supervisor, safety_gate)

# Where a report ends up. "options" and "search" are where step 4 picks up.
Outcome = Literal["not_found", "duplicate", "paged", "options", "search"]


@dataclass
class Agents:
    intake: object
    classify: object

    @classmethod
    def build(cls, model=None):
        return cls(build_intake_agent(model), build_classify_agent(model))


@dataclass
class RunResult:
    outcome: Outcome
    intake: IntakeResult
    triage: Triage | None = None
    gate: GateResult | None = None
    why: str = ""
    page: str | None = None
    messages: dict = field(default_factory=dict)  # agent name -> its messages, for evals


def run_report(data: dict, agents: Agents) -> RunResult:
    # 1. Intake (code + intake agent)
    got = intake(data, agents.intake)
    msgs = {"intake": got.messages}
    if got.status != "new":
        return RunResult(got.status, got, why=got.reason, messages=msgs)

    # 2. Classify (classify agent + mill_severity skill), then the Urgent rule (code)
    result = agents.classify.invoke(
        {"messages": [{"role": "user", "content": classify_message(got.report, got.asset)}]}
    )
    msgs["classify"] = result["messages"]
    triage = apply_urgent_rule(result["structured_response"], got.report)

    # 3. Safety gate (code)
    gate = safety_gate(got.report, triage)
    if not gate.safety_risk:
        return RunResult("search", got, triage, gate, gate.why, messages=msgs)

    # 4. Emergency check (code): page and stop, or hand off to Propose 3 options
    emergency, why = emergency_check(got.report, triage, gate)
    if emergency:
        if triage.severity != "P1":  # the code backstop overruled the model
            triage = triage.model_copy(update={"severity": "P1", "safety_flag": True})
        page = page_supervisor(got.report, got.asset, triage, why)
        return RunResult("paged", got, triage, gate, why, page, msgs)
    return RunResult("options", got, triage, gate, gate.why, messages=msgs)
