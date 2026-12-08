"""Agents, built with LangChain v1 create_agent. The model comes from AGENT_MODEL,
so the same code runs on Claude or Codex."""

import json
import os
import sqlite3

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import ToolRetryMiddleware
from langchain.chat_models import init_chat_model

from triage.models import IntakeCheck, MatchPick, Report, Triage, TroubleshootOptions
from triage.tools import INTAKE_TOOLS, SEARCH_TOOLS, read_skill

INTAKE_PROMPT = """\
You check new equipment reports from a pulp and paper mill and a sawmill.

For each report:
1. Call lookup_asset with the report's asset_id to confirm the machine.
2. Call find_open_work_orders with the same asset_id.
3. Decide whether the report describes the SAME problem as one of those open
   orders. Same machine with a different symptom or failure is NOT a duplicate.
   For example, a squealing belt is not the same problem as a high discharge
   temperature, even on the same blower.

Return duplicate_of as the matching wo_id, or null if none match, plus a
one-line reason. Do not classify severity or suggest fixes; later steps do that.
"""


def get_model():
    """The chat model named in AGENT_MODEL, e.g. 'openai:gpt-5.3-codex'."""
    load_dotenv()
    return init_chat_model(os.environ["AGENT_MODEL"])


def build_intake_agent(model=None):
    """Agent that confirms the asset and checks for an open duplicate."""
    return create_agent(
        model or get_model(),
        tools=INTAKE_TOOLS,
        system_prompt=INTAKE_PROMPT,
        response_format=IntakeCheck,
        middleware=[
            # A locked or busy database is worth retrying; bad SQL or a missing
            # table is a bug and should fail loudly instead.
            ToolRetryMiddleware(max_retries=2, retry_on=(sqlite3.OperationalError,), initial_delay=0.5),
        ],
        name="intake",
    )


CLASSIFY_PROMPT = """\
You rate equipment reports from a pulp and paper mill and a sawmill, using
the mill_severity skill below. You are given the report and the asset record;
nothing else is needed.

{skill}
"""


def build_classify_agent(model=None):
    """Agent that rates severity and safety, returning a Triage.

    Classify always needs the same one skill, so code puts it in the prompt.
    When the model was left to call load_skill, Codex skipped it about once in
    30 reports and rated without the rules (one skip paged a line-down report
    as P1). load_skill stays for steps where the agent picks between skills.
    """
    return create_agent(
        model or get_model(),
        tools=[],
        system_prompt=CLASSIFY_PROMPT.format(skill=read_skill("mill_severity")),
        response_format=Triage,
        name="classify",
    )


def classify_message(report: Report, asset: dict) -> str:
    """Classify sees only the report and the asset (practice 3.5: context per step)."""
    return (
        f"{report_message(report)}\n\n"
        f"Asset: {asset['name']} ({asset['asset_id']}), {asset['area']}, "
        f"criticality {asset['criticality']}"
    )


def report_message(report: Report) -> str:
    """The report as the agent sees it: only the fields that matter for intake."""
    return (
        f"Report {report.report_id} from {report.reporter}, {report.mill} mill, {report.area}.\n"
        f"asset_id: {report.asset_id}\n"
        f"Reporter ticked Urgent: {'yes' if report.reporter_says_urgent else 'no'}\n"
        f"Description: {report.description}"
    )


# --- Step 4: search past fixes, propose 3 options ------------------------------

SEARCH_PROMPT = """\
You find how a reported problem was fixed before, in a pulp and paper mill
and a sawmill.

1. Call search_past_fixes with the reporter's description and the report's mill.
2. Call get_asset_history for the asset to see repeat failures.
3. Pick the ONE past fix whose failure is the same as this report's, so the
   same fix would likely work again. A fix on the same machine for a
   different failure is not a match. If nothing fits, return null; an
   engineer will then work the problem, which is better than a wrong fix.

Only pick a wo_id that a tool returned.
"""


def build_search_agent(model=None):
    """Agent that searches past fixes and picks the one that fits, or none."""
    return create_agent(
        model or get_model(),
        tools=SEARCH_TOOLS,
        system_prompt=SEARCH_PROMPT,
        response_format=MatchPick,
        middleware=[ToolRetryMiddleware(max_retries=2, retry_on=(sqlite3.OperationalError,), initial_delay=0.5)],
        name="search",
    )


OPTIONS_PROMPT = """\
You propose troubleshooting options to a mill engineer, following the
skill(s) below.

{skills}
"""


def build_options_agent(model=None, safety: bool = False):
    """Agent that proposes exactly 3 unverified options.

    Code picks the skills by path (practice 3.6): troubleshoot_3_options
    always, safety_hazards on the safety path once it is written.
    """
    names = ["troubleshoot_3_options"] + (["safety_hazards"] if safety else [])
    skills = []
    for name in names:
        try:
            skills.append(read_skill(name))
        except ValueError:  # skill file still empty
            pass
    return create_agent(
        model or get_model(),
        tools=[],
        system_prompt=OPTIONS_PROMPT.format(skills="\n\n".join(skills)),
        response_format=TroubleshootOptions,
        name="options_safety" if safety else "options",
    )


def options_message(report: Report, asset: dict, triage: Triage, history: list[dict],
                    near_misses: list[dict], controls: list[str]) -> str:
    """Only what the options step needs: report, asset, triage, history, close-but-wrong fixes."""
    parts = [
        classify_message(report, asset),
        f"Triage: {triage.severity}, category {triage.category}, safety {'yes' if triage.safety_flag else 'no'}. {triage.reason}",
    ]
    if controls:
        parts.append("Required safety controls (put these first):\n" + "\n".join(f"- {c}" for c in controls))
    parts.append("Asset history (newest first):\n" + json.dumps(history, indent=1))
    if near_misses:
        parts.append("Closest past fixes, judged NOT a match for this problem:\n" + json.dumps(near_misses, indent=1))
    return "\n\n".join(parts)
