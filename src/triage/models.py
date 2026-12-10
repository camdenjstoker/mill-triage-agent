"""Pydantic models from the design whiteboard's "data shapes" board.

Models the LLM fills (passed as response_format) hold only what needs
judgment. IDs, status and timestamps are set by plain Python, so the model
never has to copy or invent them:

    Triage              LLM: classify step
    TroubleshootOptions LLM: no-match / safety path (3 options)
    WorkOrderDraft      LLM: draft step   -> WorkOrder adds IDs + status
    CloseoutSummary     LLM: close-out    -> PastFix adds IDs + closed_at

Field descriptions are sent to the model as part of the schema, so they are
written as instructions.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

Mill = Literal["pulp_paper", "sawmill"]
Severity = Literal["P1", "P2", "P3", "P4"]
Category = Literal["mechanical", "electrical", "instrumentation", "hydraulic", "saw_blade", "process"]
Confidence = Literal["low", "med", "high"]
# Must match data/crew_map.csv (tests/test_models.py checks this).
CrewId = Literal["PP-MW", "PP-EL", "PP-IN", "SM-MW", "SM-EL", "SM-IN", "SM-SF"]
Permit = Literal["confined_space", "hot_work", "line_break", "work_at_height"]
# draft/rejected live in the agent thread; approved onward are saved to mill.sqlite.
WorkOrderStatus = Literal["draft", "rejected", "approved", "in_progress", "closed"]


class Report(BaseModel):
    """What the web form sends in. Checked by intake()."""

    report_id: str
    submitted_at: datetime
    reporter: str = Field(description="Name and shift, e.g. 'Dana M. (A shift)'")
    mill: Mill
    area: str = Field(description="e.g. 'Paper Machine 3', 'Sawmill'")
    asset_id: str
    description: str = Field(min_length=1, description="The problem in the reporter's own words")
    photo_url: str | None = None
    reporter_says_urgent: bool = Field(
        default=False, description="Reporter ticked Urgent: rules out P4"
    )


class Triage(BaseModel):
    """Classify step output. The Urgent rule is enforced in rules.py, not here."""

    severity: Severity = Field(description="P1-P4 per the mill_severity skill")
    safety_flag: bool = Field(description="True if anyone could get hurt, at any severity")
    category: Category
    reason: str = Field(max_length=200, description="One line the supervisor will read")
    confidence: Confidence


class IntakeCheck(BaseModel):
    """Intake agent output: is this report a repeat of an open work order?"""

    duplicate_of: str | None = Field(
        description="wo_id of the open order that describes the SAME problem, or null. "
        "An open order on the same machine for a different problem is not a duplicate."
    )
    reason: str = Field(max_length=200, description="One line the supervisor will read")


class MatchPick(BaseModel):
    """Search agent output: the past fix that solves THIS problem, or none."""

    wo_id: str | None = Field(
        description="wo_id of the past fix for the same failure, or null if none fits. "
        "Same machine with a different failure is not a match."
    )
    reason: str = Field(max_length=200, description="One line the supervisor will read")


class PartLine(BaseModel):
    part_id: str = Field(description="part_id from parts_inventory, e.g. 'PP-BRG-22328'")
    qty: int = Field(gt=0)


class TroubleshootOption(BaseModel):
    title: str = Field(max_length=80)
    steps: list[str] = Field(min_length=1, description="Checks or actions, in order")
    why: str = Field(description="What symptom this option explains")


class EngineerPlan(BaseModel):
    """The engineer's own plan, when none of the 3 options fits. The draft agent
    turns it into a work order; the supervisor still approves it."""

    title: str = Field(min_length=1, max_length=80)
    likely_cause: str = Field("", max_length=500)
    steps: list[Annotated[str, Field(min_length=1, max_length=500)]] = Field(min_length=1, max_length=30)


class TroubleshootOptions(BaseModel):
    """No-match or non-emergency safety path. Always unverified; an engineer reviews."""

    options: list[TroubleshootOption] = Field(min_length=3, max_length=3)


class WorkOrderDraft(BaseModel):
    """Draft step output: the parts of a work order that need judgment."""

    title: str = Field(max_length=80)
    problem: str
    likely_cause: str
    steps: list[str] = Field(min_length=1, description="Repair steps, in order")
    parts: list[PartLine] = Field(default_factory=list)
    loto_required: bool = Field(description="True for any energy source: electrical, steam, hydraulic, air, gravity")
    permits: list[Permit] = Field(default_factory=list)
    crew_id: CrewId
    est_hours: float = Field(gt=0)
    source: str = Field(description="wo_id of the past fix this follows, 'engineer_option', or 'engineer_plan'")


class WorkOrder(WorkOrderDraft):
    """A draft plus the fields code sets. validate_draft() checks parts stock."""

    wo_id: str
    report_id: str
    asset_id: str
    priority: Severity = Field(description="Copied from Triage.severity")
    unverified: bool = Field(description="True on the no-match path")
    status: WorkOrderStatus = "draft"
    rejection_reason: str | None = None


class CloseoutSummary(BaseModel):
    """Close-out step output, written from the crew's notes."""

    symptom: str = Field(description="What was seen or heard")
    root_cause: str
    fix: str = Field(description="What actually worked")
    parts: list[PartLine] = Field(default_factory=list)
    hours: float = Field(gt=0)


class UsedPart(BaseModel):
    """A part the crew says they used, entered on the close-out form."""

    part_id: str = Field(min_length=1, max_length=40)
    qty: int = Field(gt=0, le=1000)
    unit_cost: float | None = Field(None, ge=0, le=1_000_000, description="Blank = the catalog price")


class OtherCost(BaseModel):
    """A cost that is not a stocked part: a vendor part, a rental, an outside service."""

    description: str = Field(min_length=1, max_length=200)
    amount: float = Field(ge=0, le=10_000_000)


class PastFix(CloseoutSummary):
    """A closed work order, as stored and as search_past_fixes returns it."""

    wo_id: str
    asset_id: str
    mill: Mill
    closed_at: datetime
