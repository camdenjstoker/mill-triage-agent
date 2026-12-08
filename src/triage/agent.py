"""Agents, built with LangChain v1 create_agent. The model comes from AGENT_MODEL,
so the same code runs on Claude or Codex."""

import os
import sqlite3

from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import ToolRetryMiddleware
from langchain.chat_models import init_chat_model

from triage.models import IntakeCheck, Report, Triage
from triage.tools import INTAKE_TOOLS, read_skill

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
