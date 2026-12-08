"""The StateGraph end to end, offline: stub agents for steps 2-4, the real draft
agent (with its approval middleware) on a fake model, saved in SQLite.

Engineer path: no past fix -> options -> engineer picks -> draft -> supervisor
rejects -> redraft -> approve -> saved and routed. The process "restarts"
(new graph, new saver on the same file) at both waits for a person.
"""

import logging
from types import SimpleNamespace

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

import triage.pipeline as pipeline
from triage import db
from triage.agent import build_draft_agent
from triage.memory import open_memory
from triage.models import IntakeCheck, MatchPick, Triage, TroubleshootOptions
from triage.pipeline import Agents, get_run, resume_report, run_report, start_report

REPORT = dict(report_id="T-9", submitted_at="2026-12-01T06:00:00", reporter="Test", mill="sawmill",
              area="Sawmill", asset_id="SM-HYD-01", reporter_says_urgent=False,
              description="Central hydraulic pump whining louder than normal.")

DRAFT = dict(title="Hydraulic pump whine", problem="Pump whining", likely_cause="Low oil or worn pump",
             steps=["LOTO the pump", "Check oil level", "Check suction strainer"], parts=[],
             loto_required=True, permits=[], crew_id="SM-MW", est_hours=2, source="engineer_option")


class Stub:
    def __init__(self, out):
        self.out = out

    def invoke(self, _):
        return {"structured_response": self.out, "messages": []}


class FakeToolModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def save_call(n, **changes):
    return AIMessage("", tool_calls=[{"name": "save_work_order", "args": {"draft": DRAFT | changes}, "id": f"c{n}"}])


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "mill.sqlite")
    db.build()
    monkeypatch.setattr(pipeline, "search", lambda *a, **k: [])  # near misses: no embeddings offline


def agents(checkpointer, replies):
    triage = Triage(severity="P3", safety_flag=False, category="hydraulic", reason="r", confidence="high")
    options = TroubleshootOptions(options=[dict(title=f"Option {i}", steps=["check"], why="w") for i in range(3)])
    draft = build_draft_agent(FakeToolModel(messages=iter(replies)), checkpointer)
    return Agents(Stub(IntakeCheck(duplicate_of=None, reason="no open order")), Stub(triage),
                  Stub(MatchPick(wo_id=None, reason="nothing fits")), Stub(options), Stub(options),
                  draft, draft, checkpointer)


def test_pauses_survive_a_restart(tmp_path, caplog):
    mem = tmp_path / "memory.sqlite"
    caplog.set_level(logging.WARNING)

    # 1. Runs until the engineer has to pick
    cp, _ = open_memory(mem)
    thread_id, state, waiting = start_report(REPORT, agents(cp, []))
    assert waiting["type"] == "engineer_pick" and len(waiting["options"]["options"]) == 3

    # 2. Restart, engineer picks option 1 -> the draft agent drafts -> supervisor review
    cp, _ = open_memory(mem)
    a = agents(cp, [save_call(1), save_call(2, title="Hydraulic pump whine, redraft")])
    state, waiting = resume_report(thread_id, {"pick": 1}, a)
    assert waiting["type"] == "supervisor_review" and waiting["draft"]["title"] == DRAFT["title"]

    # 3. Supervisor rejects -> redraft -> review again
    state, waiting = resume_report(thread_id, {"type": "reject", "message": "Add a strainer part"}, a)
    assert waiting["type"] == "supervisor_review" and waiting["attempt"] == 2  # still paused, would be lost in memory

    # 4. Restart, supervisor approves the redraft -> saved and routed
    cp, _ = open_memory(mem)
    a = agents(cp, [AIMessage("Saved.")])  # the redraft was made before the restart
    state, waiting = resume_report(thread_id, {"type": "approve"}, a)
    assert waiting is None
    assert state["outcome"] == "approved" and state["wo_id"] and state["route"]["crew_id"] == "SM-MW"
    assert [d["type"] for d in state["decisions"]] == ["reject", "approve"]
    assert [d["title"] for d in state["drafts"]] == [DRAFT["title"], "Hydraulic pump whine, redraft"]

    # The state reads back the same from a fresh process
    assert get_run(thread_id, agents(open_memory(mem)[0], []))[0]["wo_id"] == state["wo_id"]
    assert "unregistered type" not in caplog.text


def test_second_reject_goes_to_engineer(tmp_path):
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(1), save_call(2, title="Hydraulic pump whine, redraft")])
    decisions = iter([{"type": "reject", "message": "no"}, {"type": "reject", "message": "still no"}])
    res = run_report(REPORT, a, supervisor=lambda run, draft: next(decisions), engineer=lambda run: 0)
    assert res.outcome == "engineer" and "rejected twice" in res.why
    assert len(res.drafts) == 2 and res.wo_id is None


def test_no_supervisor_stops_before_drafting(tmp_path):
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    res = run_report(REPORT, agents(cp, []), engineer=lambda run: 0)
    assert res.outcome == "engineer" and not res.drafts


def test_graph_draws():
    a = SimpleNamespace(**{k: None for k in ("intake", "classify", "search", "options", "options_safety",
                                             "draft", "draft_safety")})
    mermaid = pipeline.build_graph(a).get_graph().draw_mermaid()
    for node in ("intake", "classify", "gate", "search", "options", "engineer", "draft", "review"):
        assert node in mermaid
