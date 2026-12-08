"""Step 6 close-out, offline with a stub agent: what code writes to mill.sqlite."""

from contextlib import closing

import pytest

from triage import db, past_fixes
from triage.closeout import close_out
from triage.models import CloseoutSummary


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
