"""Plain-Python control flow: gates, checks and routing. No LLM decides here."""

from dataclasses import dataclass, field
from typing import Literal

from triage.agent import report_message
from triage.models import IntakeCheck, Report
from triage.tools import get_asset, get_open_work_orders


@dataclass
class IntakeResult:
    report: Report
    status: Literal["not_found", "duplicate", "new"]
    asset: dict | None = None
    duplicate_of: str | None = None
    reason: str = ""
    messages: list = field(default_factory=list)  # the agent's conversation, for evals


def intake(data: dict, agent) -> IntakeResult:
    """Validate the web form, confirm the asset, and stop on an open duplicate.

    Raises pydantic.ValidationError if the form is invalid.
    """
    report = Report.model_validate(data)

    # Gate 1 (code): an unknown asset stops here, without spending an LLM call.
    asset = get_asset(report.asset_id)
    if asset is None:
        return IntakeResult(report, "not_found", reason=f"Asset {report.asset_id} not found")

    # Judgment (LLM): is this the same problem as an open order?
    result = agent.invoke({"messages": [{"role": "user", "content": report_message(report)}]})
    check: IntakeCheck = result["structured_response"]

    # Gate 2 (code): only trust a duplicate that really is open on this asset.
    open_ids = {wo["wo_id"] for wo in get_open_work_orders(report.asset_id)}
    if check.duplicate_of and check.duplicate_of in open_ids:
        return IntakeResult(report, "duplicate", asset, check.duplicate_of, check.reason, result["messages"])
    reason = check.reason
    if check.duplicate_of:
        reason = f"Ignored made-up duplicate_of={check.duplicate_of}: not an open order on this asset. {reason}"
    return IntakeResult(report, "new", asset, None, reason, result["messages"])
