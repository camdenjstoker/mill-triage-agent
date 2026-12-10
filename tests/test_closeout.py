"""Step 6 close-out, offline with a stub agent: what code writes to mill.sqlite."""

from contextlib import closing

import pytest

from triage import db, past_fixes
from triage.closeout import close_out
from triage.models import CloseoutSummary, OtherCost, UsedPart


@pytest.fixture(autouse=True)
def mill_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "mill.sqlite")
    monkeypatch.setattr(past_fixes, "_store", None)  # add_fix is a no-op without a store
    db.build()


class Stub:
    """Returns the summaries in order, one per call."""

    def __init__(self, *summaries):
        self.summaries, self.calls = list(summaries), 0

    def invoke(self, _):
        self.calls += 1
        return {"structured_response": self.summaries.pop(0), "messages": []}


def summary(parts):
    return CloseoutSummary(symptom="Fan 2 shaking", root_cause="Motor bearings worn",
                           fix="Replaced both motor bearings", parts=parts, hours=5)


def test_close_out_closes_the_order_with_parts():
    fix = close_out("WO-1043", "notes", Stub(summary([{"part_id": "SM-KLN-BRG", "qty": 2}])), closed_at="2026-12-08 10:00")
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT status, root_cause, hours, closed_at FROM work_orders WHERE wo_id = 'WO-1043'").fetchone()
        parts = conn.execute("SELECT part_id, qty FROM work_order_parts WHERE wo_id = 'WO-1043'").fetchall()
    assert tuple(row) == ("closed", "Motor bearings worn", 5.0, "2026-12-08 10:00")
    assert [tuple(p) for p in parts] == [("SM-KLN-BRG", 2)] and fix.wo_id == "WO-1043"


def test_bad_part_gets_one_retry():
    agent = Stub(summary([{"part_id": "SM-NOPE", "qty": 1}]), summary([{"part_id": "SM-KLN-BRG", "qty": 2}]))
    close_out("WO-1043", "notes", agent)
    assert agent.calls == 2


def test_still_bad_after_retry_writes_nothing():
    bad = summary([{"part_id": "PP-BRG-22328", "qty": 1}])  # other mill's part
    with pytest.raises(ValueError):
        close_out("WO-1043", "notes", Stub(bad, bad))
    with closing(db.connect()) as conn:
        assert conn.execute("SELECT status FROM work_orders WHERE wo_id = 'WO-1043'").fetchone()[0] == "approved"


def test_closed_order_cannot_be_closed_again():
    with pytest.raises(ValueError, match="already closed"):
        close_out("WO-1001", "notes", Stub())


def test_crew_parts_and_prices_are_the_record():
    """The form's parts win over the agent's; prices default to the catalog."""
    agent = Stub(summary([{"part_id": "SM-NOPE", "qty": 9}]))  # ignored: the crew listed parts
    close_out("WO-1043", "Swapped both bearings and the motor", agent, hours=4.5, closed_by="Kim (Maintenance crew)",
              parts=[UsedPart(part_id="SM-KLN-BRG", qty=2, unit_cost=55), UsedPart(part_id="SM-KLN-MTR", qty=1)],
              other_costs=[OtherCost(description="Crane rental", amount=300)])
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT hours, closed_by, closeout_notes, other_costs FROM work_orders WHERE wo_id = 'WO-1043'").fetchone()
        parts = conn.execute("SELECT part_id, qty, unit_cost FROM work_order_parts WHERE wo_id = 'WO-1043' ORDER BY part_id").fetchall()
    assert row["hours"] == 4.5 and row["closed_by"] == "Kim (Maintenance crew)"
    assert row["closeout_notes"].startswith("Swapped") and "Crane rental" in row["other_costs"]
    assert [tuple(p) for p in parts] == [("SM-KLN-BRG", 2, 55.0), ("SM-KLN-MTR", 1, 3900.0)]
    assert agent.calls == 1


def test_crew_part_from_the_other_mill_is_refused_before_the_agent_runs():
    agent = Stub()
    with pytest.raises(ValueError, match="other mill"):
        close_out("WO-1043", "notes", agent, parts=[UsedPart(part_id="PP-BRG-22328", qty=1)])
    assert agent.calls == 0


def test_upgrade_adds_new_columns_to_an_old_database(tmp_path):
    old = tmp_path / "old.sqlite"
    with closing(db.connect(old)) as conn, conn:
        conn.execute("CREATE TABLE parts_inventory (part_id TEXT PRIMARY KEY, description TEXT)")
        conn.execute("INSERT INTO parts_inventory VALUES ('SM-KLN-BRG', 'bearing')")
        conn.execute("CREATE TABLE work_orders (wo_id TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE work_order_parts (wo_id TEXT, part_id TEXT, qty INTEGER)")
    assert "work_orders.plan" in db.upgrade(old)
    assert db.upgrade(old) == []  # safe to rerun
    with closing(db.connect(old)) as conn:
        assert conn.execute("SELECT unit_cost FROM parts_inventory").fetchone()[0] == 48.0


PLAN = {"likely_cause": "Worn motor bearings", "steps": ["Lock out the fan", "Replace both bearings"], "est_hours": 4}


def test_plan_finished_needs_no_notes():
    """The plan's steps go to the agent; planned parts and hours are the record."""
    with closing(db.connect()) as conn, conn:
        conn.execute("DELETE FROM work_order_parts WHERE wo_id = 'WO-1043'")
        conn.execute("INSERT INTO work_order_parts (wo_id, part_id, qty) VALUES ('WO-1043', 'SM-KLN-BRG', 2)")
    seen = []

    class Agent(Stub):
        def invoke(self, request):
            seen.append(request["messages"][0]["content"])
            return super().invoke(request)

    fix = close_out("WO-1043", "", Agent(summary([])), plan=PLAN, plan_finished=True)
    assert "finished the approved plan" in seen[0] and "2. Replace both bearings" in seen[0]
    assert fix.hours == 4 and [(p.part_id, p.qty) for p in fix.parts] == [("SM-KLN-BRG", 2)]
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT status, closeout_notes FROM work_orders WHERE wo_id = 'WO-1043'").fetchone()
    assert tuple(row) == ("closed", "Plan finished as written.")


@pytest.mark.parametrize("kwargs, message", [
    ({}, "add a note"),
    ({"plan_finished": True}, "no saved plan"),
    ({"plan_finished": True, "plan": PLAN | {"est_hours": None}}, "enter the labour hours"),
])
def test_close_out_refuses_to_guess(kwargs, message):
    agent = Stub()
    with pytest.raises(ValueError, match=message):
        close_out("WO-1043", " ", agent, **kwargs)
    assert agent.calls == 0
