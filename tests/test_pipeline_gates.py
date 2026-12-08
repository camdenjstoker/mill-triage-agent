"""Pipeline order, offline with stub agents: a duplicate must never silence an emergency."""

from types import SimpleNamespace

import pytest

from triage import db
from triage.models import IntakeCheck, Triage
from triage.pipeline import run_report

REPORT = dict(report_id="T-1", submitted_at="2026-12-01T06:00:00", reporter="Test", mill="sawmill",
              area="Sawmill", asset_id="SM-HYD-01", reporter_says_urgent=True,
              description="Hydraulic oil spraying by the carriage. One guy got some on his arm.")


@pytest.fixture(autouse=True)
def mill_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "mill.sqlite")
    db.build()


class Stub:
    def __init__(self, out):
        self.out = out

    def invoke(self, _):
        return {"structured_response": self.out, "messages": []}


def agents(severity):
    triage = Triage(severity=severity, safety_flag=True, category="hydraulic", reason="r", confidence="high")
    return SimpleNamespace(intake=Stub(IntakeCheck(duplicate_of="WO-1041", reason="same unit")),
                           classify=Stub(triage))


def test_emergency_duplicate_still_pages():
    res = run_report(REPORT, agents("P1"))
    assert res.outcome == "paged" and "WO-1041" in res.why


def test_ordinary_duplicate_stops():
    res = run_report(REPORT | {"description": "Hydraulic pump whining under load"}, agents("P3"))
    assert res.outcome == "duplicate"


def test_safety_risk_carries_controls(monkeypatch):
    """A safety risk that is not an emergency searches with its required controls attached."""
    import triage.pipeline as pipeline
    from triage.models import MatchPick

    monkeypatch.setattr(pipeline, "propose_options", lambda s, agents: {"outcome": "engineer"})
    triage = Triage(severity="P2", safety_flag=True, category="hydraulic", reason="r", confidence="high")
    a = SimpleNamespace(intake=Stub(IntakeCheck(duplicate_of=None, reason="no open order")),
                        classify=Stub(triage), search=Stub(MatchPick(wo_id=None, reason="none")),
                        options=None, options_safety=None)
    res = run_report(REPORT | {"description": "Hydraulic oil spraying from a hose by the carriage."}, a)
    assert res.gate.safety_risk and res.safety_controls
