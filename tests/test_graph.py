"""The StateGraph end to end, offline: stub agents for steps 2-4, the real draft
agent (with its approval middleware) on a fake model, saved in SQLite.

Engineer path: no past fix -> options -> engineer picks -> draft -> supervisor
rejects -> redraft -> approve -> saved and routed; two rejects in a round go
back to new options and the engineer. The process "restarts"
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
from triage.runs import steps
from triage.pipeline import Agents, get_run, resume_report, run_report, start_report

REPORT = dict(report_id="T-9", submitted_at="2026-12-01T06:00:00", reporter="Test", mill="sawmill",
              area="Sawmill", asset_id="SM-HYD-01", reporter_says_urgent=False,
              description="Central hydraulic pump whining louder than normal.")

DRAFT = dict(title="Hydraulic pump whine", problem="Pump whining", likely_cause="Low oil or worn pump",
             steps=["LOTO the pump", "Check oil level", "Check suction strainer"], parts=[],
             loto_required=True, permits=[], crew_id="SM-MW", est_hours=2, source="engineer_option")


class Stub:
    def __init__(self, out):
        self.out, self.seen = out, []

    def invoke(self, request):
        self.seen.append(request)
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


def test_second_reject_goes_back_to_options(tmp_path):
    """Reject, reject -> 3 new options written with the notes -> engineer -> fresh draft -> approve."""
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(1), save_call(2, title="Pump whine, redraft"),
                    save_call(3, title="Pump whine, new plan"), AIMessage("Saved.")])
    decisions = iter([{"type": "reject", "message": "Check the relief valve first"},
                      {"type": "reject", "message": "Still no relief valve check"}, {"type": "approve"}])
    picks = []
    res = run_report(REPORT, a, supervisor=lambda run, draft: next(decisions),
                     engineer=lambda run: picks.append(run.why) or len(picks) - 1)
    assert res.outcome == "approved" and res.wo_id
    assert len(picks) == 2 and "rejected the draft twice" in picks[1]  # the engineer was asked again
    assert [d["round"] for d in res.decisions] == [0, 0, 1]
    assert [d.title for d in res.drafts] == [DRAFT["title"], "Pump whine, redraft", "Pump whine, new plan"]
    second_options = a.options.seen[1]["messages"][0]["content"]
    assert "REJECTED" in second_options and "Still no relief valve check" in second_options


def test_rejected_in_every_round_ends_with_engineer(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "ENGINEER_ROUNDS", 1)
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(n, title=f"Draft {n}") for n in range(1, 5)])
    res = run_report(REPORT, a, supervisor=lambda run, draft: {"type": "reject", "message": "no"},
                     engineer=lambda run: 0)
    assert res.outcome == "engineer" and "engineer writes the plan" in res.why
    assert len(res.drafts) == 4 and res.wo_id is None


PLAN = {"title": "Replace the suction strainer", "likely_cause": "Pump is starving", "steps": ["Pull the strainer", "Fit a new one"]}


def test_own_plan_is_drafted_and_still_needs_the_supervisor(tmp_path):
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(1), save_call(2, source="engineer_plan", title="Strainer"), AIMessage("Saved.")])
    thread_id, _, _ = start_report(REPORT, a)
    state, waiting = resume_report(thread_id, {"plan": PLAN, "by": "Eve"}, a)
    # The first draft named the wrong source, so code sent it back; the second one reached the supervisor
    assert waiting["type"] == "supervisor_review" and waiting["draft"]["source"] == "engineer_plan"
    assert "Fit a new one" in state["basis"] and state["engineer_by"] == "Eve" and state.get("wo_id") is None
    state, waiting = resume_report(thread_id, {"type": "approve"}, a)
    assert waiting is None and state["outcome"] == "approved" and state["wo_id"]


def test_out_of_rounds_the_engineer_writes_the_plan(tmp_path, monkeypatch):
    """No dead end: after the last round the same run waits for a plan, then goes on to approval."""
    monkeypatch.setattr(pipeline, "ENGINEER_ROUNDS", 0)
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(1), save_call(2), save_call(3, source="engineer_plan"), AIMessage("Saved.")])
    thread_id, _, _ = start_report(REPORT, a)
    resume_report(thread_id, {"pick": 0}, a)
    resume_report(thread_id, {"type": "reject", "message": "no"}, a)
    state, waiting = resume_report(thread_id, {"type": "reject", "message": "still no"}, a)
    assert waiting["type"] == "engineer_pick" and waiting["options"] is None and "writes the plan" in waiting["why"]
    assert "options" not in [x["key"] for x in steps(state, waiting, "waiting")]
    _, waiting = resume_report(thread_id, {"plan": PLAN}, a)
    assert waiting["type"] == "supervisor_review" and waiting["attempt"] == 1
    state, _ = resume_report(thread_id, {"type": "approve"}, a)
    assert state["outcome"] == "approved"


def test_agent_that_gives_up_is_told_to_redraft(tmp_path):
    """The model answers a rejection with text instead of a new draft: code sends the note back."""
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(1), AIMessage("Understood, I will not save it."), save_call(2, title="Redraft")])
    thread_id, _, waiting = start_report(REPORT, a)
    _, waiting = resume_report(thread_id, {"pick": 0}, a)
    state, waiting = resume_report(thread_id, {"type": "reject", "message": "Add the strainer"}, a)
    assert waiting["type"] == "supervisor_review" and waiting["attempt"] == 2
    assert waiting["draft"]["title"] == "Redraft"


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


def test_readme_diagram_matches_the_graph():
    """Same arrows between the same steps. Anything past the graph's own nodes is its end."""
    import re
    from pathlib import Path

    a = SimpleNamespace(**{k: None for k in ("intake", "classify", "search", "options", "options_safety",
                                             "draft", "draft_safety")})
    graph = pipeline.build_graph(a).get_graph()
    nodes = set(graph.nodes) - {"__start__", "__end__"}
    real = {(e.source, e.target, e.conditional) for e in graph.edges if e.source in nodes}

    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    diagram = readme.split("```mermaid")[1].split("```")[0]
    arrows = re.findall(r"^ *(\w+) (-\.->|-->)(?:\|[^|]*\|)? *(\w+)", diagram, re.M)
    drawn = {(src, dst if dst in nodes else "__end__", arrow == "-.->") for src, arrow, dst in arrows if src in nodes}
    assert drawn == real


def test_out_of_stock_still_goes_to_the_supervisor(tmp_path):
    """A short part does not skip review: the supervisor sees it flagged, approves, and it saves."""
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(1, parts=[{"part_id": "SM-HYD-PMP", "qty": 1}]), AIMessage("Saved.")])
    thread_id, _, _ = start_report(REPORT, a)
    _, waiting = resume_report(thread_id, {"pick": 0}, a)
    assert waiting["type"] == "supervisor_review" and "SM-HYD-PMP" in waiting["short_parts"][0]
    state, waiting = resume_report(thread_id, {"type": "approve"}, a)
    assert waiting is None and state["outcome"] == "approved" and state["wo_id"]
    assert "parts to order: SM-HYD-PMP" in state["why"]


def test_reject_never_closes_the_run(tmp_path):
    """The agent gives up even after being told to redraft: the engineer gets new options, not a closed run."""
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(1), AIMessage("Please send me part numbers."), AIMessage("I need part numbers first.")])
    thread_id, _, _ = start_report(REPORT, a)
    resume_report(thread_id, {"pick": 0}, a)
    state, waiting = resume_report(thread_id, {"type": "reject", "message": "Add the parts needed"}, a)
    assert waiting["type"] == "engineer_pick" and state["round"] == 1
    assert "could not make a new draft" in state["why"] and state["outcome"] != "rejected"


def test_nothing_saves_without_the_supervisor(tmp_path, monkeypatch):
    """Even if the approval pause were skipped, the save tool refuses: only an approve recorded by code saves."""
    from contextlib import closing

    import triage.rules as rules
    monkeypatch.setattr(rules, "draft_ready_for_supervisor", lambda request: False)  # the pause never fires
    count = lambda: closing(db.connect()).__enter__().execute("SELECT COUNT(*) FROM work_orders").fetchone()[0]
    before = count()
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    a = agents(cp, [save_call(1), AIMessage("Saved, it was minor.")])
    thread_id, _, _ = start_report(REPORT, a)
    state, waiting = resume_report(thread_id, {"pick": 0}, a)
    assert state["outcome"] != "approved" and not state.get("wo_id")
    assert count() == before  # no work order was written
