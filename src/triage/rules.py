"""Plain-Python control flow: gates, checks and routing. No LLM decides here."""

import csv
import json
import logging
import re
from contextlib import closing
from dataclasses import dataclass, field
from typing import Literal

from pydantic import ValidationError

from triage import db
from triage.agent import report_message
from triage.db import DATA_DIR
from triage.models import IntakeCheck, Report, Triage, WorkOrderDraft
from triage.tools import get_asset, get_crew, get_open_work_orders

log = logging.getLogger("triage")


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
    # Codex sometimes returns the text "null" instead of a JSON null.
    if (check.duplicate_of or "").strip().lower() in ("", "null", "none"):
        check = check.model_copy(update={"duplicate_of": None})

    # Gate 2 (code): only trust a duplicate that really is open on this asset.
    open_ids = {wo["wo_id"] for wo in get_open_work_orders(report.asset_id)}
    if check.duplicate_of and check.duplicate_of in open_ids:
        return IntakeResult(report, "duplicate", asset, check.duplicate_of, check.reason, result["messages"])
    reason = check.reason
    if check.duplicate_of:
        reason = f"Ignored made-up duplicate_of={check.duplicate_of}: not an open order on this asset. {reason}"
    return IntakeResult(report, "new", asset, None, reason, result["messages"])


# --- Step 3: Urgent rule, safety gate, emergency check ------------------------


def apply_urgent_rule(triage: Triage, report: Report) -> Triage:
    """A ticked Urgent box rules out P4, whatever the model said."""
    if report.reporter_says_urgent and triage.severity == "P4":
        return triage.model_copy(update={"severity": "P3", "reason": f"[Urgent ticked: P4 raised to P3] {triage.reason}"})
    return triage


def load_safety_rules() -> list[dict]:
    with open(DATA_DIR / "safety_rules.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def has_trigger(text: str, word: str) -> bool:
    """Anywhere in the text, so "driveshaft" hits "shaft". Short words must start a
    word: "arc" is arcing, not Marco."""
    if len(word) > 3:
        return word in text
    return re.search(rf"\b{re.escape(word)}", text) is not None


def matching_safety_rules(report: Report) -> list[dict]:
    """Safety rules for this mill whose trigger words appear in the description."""
    text = report.description.lower()
    return [
        rule for rule in load_safety_rules()
        if rule["mill"] in (report.mill, "both")
        and any(has_trigger(text, w.strip().lower()) for w in rule["trigger_words"].split(";") if w.strip())
    ]


@dataclass
class GateResult:
    safety_risk: bool
    rules: list[dict]  # matched safety rules: their required_controls go to later steps
    why: str


def safety_gate(report: Report, triage: Triage) -> GateResult:
    """Safety risk if the model flagged it, rated it P1, OR a safety rule's words match.

    The rule match is the code backstop: it catches a hazard even when the
    model misses it.
    """
    rules = matching_safety_rules(report)
    reasons = []
    if triage.safety_flag:
        reasons.append("model flagged safety")
    if triage.severity == "P1":
        reasons.append("rated P1")
    if rules:
        reasons.append("matched " + ", ".join(r["rule_id"] for r in rules))
    return GateResult(bool(reasons), rules, "; ".join(reasons) or "no safety risk")


# Words that mean a person is hurt or exposed right now. A clause with a
# negation ("nobody hurt") does not count.
PERSON_HARM = re.compile(
    r"\b(hurt|injur\w*|bleeding|unconscious|can'?t breathe|throats?|burned|"
    r"on (his|her|their) (arm|hand|face|leg)|fire|flames)\b"
)
NEGATION = re.compile(r"\b(nobody|no one|no-one|not|no)\b")


def person_harmed(text: str) -> bool:
    clauses = re.split(r"[.,;!?]", text.lower())
    return any(PERSON_HARM.search(c) and not NEGATION.search(c) for c in clauses)


def emergency_check(report: Report, triage: Triage, gate: GateResult) -> tuple[bool, str]:
    """Emergency if the model said P1, or a safety rule matched AND a person is harmed.

    The second half is the code backstop for a P1 the model under-rated.
    """
    if triage.severity == "P1":
        return True, "rated P1"
    if gate.rules and person_harmed(report.description):
        return True, f"backstop: {gate.rules[0]['rule_id']} with a person harmed"
    return False, "not an emergency"


def page_supervisor(report: Report, asset: dict, triage: Triage, why: str) -> str:
    """Stub: logs the page. Later this is the company's paging system or Teams."""
    crew = get_crew(asset["default_crew_id"])
    msg = (f"PAGE {crew['on_call_supervisor']}: {report.report_id} {asset['name']} "
           f"({report.area}) - {triage.reason} [{why}]")
    log.warning(msg)
    return msg


# --- Step 4: match check, engineer review -------------------------------------

# Floor on cosine similarity between the report and the picked fix. Measured on
# the golden set with text-embedding-3-small: real matches scored 0.57-0.82,
# the best no-match hits 0.38-0.55. Scores alone overlap too closely to decide,
# so the search agent judges and this floor only rejects a weak pick.
MATCH_FLOOR = 0.5


def match_check(report: Report, pick, search_hits: set[str]) -> tuple[str | None, float | None, str]:
    """Good match = the agent picked a fix it actually found, scoring above the floor."""
    from triage.past_fixes import score_against

    wo_id = pick.wo_id
    if wo_id and wo_id.strip().lower() in ("null", "none", ""):
        wo_id = None
    if wo_id is None:
        return None, None, f"no match: {pick.reason}"
    if wo_id not in search_hits:
        return None, None, f"no match: {wo_id} was not in the search results"
    score = score_against(report.description, wo_id)
    if score is None or score < MATCH_FLOOR:
        return None, score, f"no match: {wo_id} scored {score} < {MATCH_FLOOR}"
    return wo_id, score, pick.reason


def engineer_review(report: Report, options, why: str) -> str:
    """Stub: logs the hand-off. Later this is a CMMS queue for the reliability engineer."""
    titles = "; ".join(o.title for o in options.options)
    msg = f"ENGINEER REVIEW {report.report_id} ({why}): UNVERIFIED options: {titles}"
    log.info(msg)
    return msg


# --- Step 5: validate, save, route ---------------------------------------------


def validate_draft(draft, ctx) -> tuple[list[str], list[str]]:
    """Check a draft before the supervisor sees it.

    Returns (errors the model must fix, parts that are short). Short parts are
    not the model's to fix: the draft waits for a planner instead.
    """
    if not isinstance(draft, WorkOrderDraft):
        try:
            draft = WorkOrderDraft.model_validate(draft)
        except ValidationError as e:
            return [f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()], []
    errors, short = [], []
    with closing(db.connect()) as conn:
        crew = conn.execute("SELECT mill FROM crew_map WHERE crew_id = ?", (draft.crew_id,)).fetchone()
        if crew is None or crew["mill"] != ctx.mill:
            errors.append(f"crew_id {draft.crew_id} is not a {ctx.mill} crew")
        for line in draft.parts:
            part = conn.execute("SELECT mill, qty_on_hand FROM parts_inventory WHERE part_id = ?",
                                (line.part_id,)).fetchone()
            if part is None:
                errors.append(f"part {line.part_id} does not exist; use check_parts_inventory")
            elif part["mill"] != ctx.mill:
                errors.append(f"part {line.part_id} is stocked at the other mill")
            elif part["qty_on_hand"] < line.qty:
                short.append(f"{line.part_id}: need {line.qty}, {part['qty_on_hand']} on hand")
    expected_source = ctx.source_wo_id or "engineer_option"
    if draft.source != expected_source:
        errors.append(f"source must be {expected_source}")
    if ctx.safety_flag and not draft.loto_required:
        errors.append("this is a safety risk: loto_required must be true")
    return errors, short


def draft_ready_for_supervisor(request) -> bool:
    """HumanInTheLoopMiddleware `when`: pause only for a draft that passes validation.

    A broken draft skips the pause; save_work_order then returns the errors
    instead of saving, so a broken draft never reaches the supervisor. A draft
    that is only short on stock does pause: the supervisor sees the short
    parts, and approving saves it and tells a planner to order them.
    """
    errors, _ = validate_draft(request.tool_call["args"].get("draft", {}), request.runtime.context)
    return not errors


def insert_order(*, asset_id, priority, safety_flag, symptom, crew_id, reported_at, report_id, title, plan, parts=()) -> str:
    with closing(db.connect()) as conn, conn:
        n = conn.execute("SELECT MAX(CAST(SUBSTR(wo_id, 4) AS INTEGER)) FROM work_orders").fetchone()[0]
        wo_id = f"WO-{(n or 1000) + 1}"
        conn.execute(
            """INSERT INTO work_orders (wo_id, asset_id, status, priority, safety_flag, symptom,
                                        crew_id, reported_at, report_id, title, plan)
               VALUES (?, ?, 'approved', ?, ?, ?, ?, ?, ?, ?, ?)""",
            (wo_id, asset_id, priority, int(safety_flag), symptom, crew_id, reported_at, report_id, title,
             json.dumps(plan)),
        )
        conn.executemany("INSERT INTO work_order_parts (wo_id, part_id, qty) VALUES (?, ?, ?)",
                         [(wo_id, p.part_id, p.qty) for p in parts])
    return wo_id


def save_approved(draft: WorkOrderDraft, ctx) -> str:
    """Insert an approved work order and its parts. Runs only after the supervisor approves."""
    plan = draft.model_dump(include={"likely_cause", "steps", "loto_required", "permits", "est_hours"}, mode="json")
    return insert_order(asset_id=ctx.asset_id, priority=ctx.priority, safety_flag=ctx.safety_flag,
                        symptom=draft.problem, crew_id=draft.crew_id, reported_at=ctx.reported_at,
                        report_id=ctx.report_id, title=draft.title, plan=plan, parts=draft.parts)


def save_emergency(report: Report, asset: dict, controls: list[str], instructions: str, sent_by: str) -> str:
    """A paged P1 as a work order, written by the supervisor who sends it: the
    matched safety rules' controls first, then their instructions, a step a line."""
    steps = controls + [line.strip() for line in instructions.splitlines() if line.strip()]
    plan = {"likely_cause": "", "steps": steps, "loto_required": True, "permits": [], "est_hours": None,
            "sent_by": sent_by}
    return insert_order(asset_id=report.asset_id, priority="P1", safety_flag=True, symptom=report.description,
                        crew_id=asset["default_crew_id"], reported_at=report.submitted_at.isoformat(timespec="minutes"),
                        report_id=report.report_id, title=f"EMERGENCY: {asset['name']}", plan=plan)


def route_and_notify(wo_id: str, title: str, crew_id: str, report: Report) -> dict:
    """Stub: post the approved order to the crew's CMMS queue and channel."""
    crew = get_crew(crew_id)
    msg = (f"{wo_id} [{report.report_id}] {title} -> {crew['cmms_queue']} "
           f"and {crew['channel']}")
    log.info("ROUTE %s", msg)
    return {"wo_id": wo_id, "crew_id": crew_id, "cmms_queue": crew["cmms_queue"],
            "channel": crew["channel"], "message": msg}
