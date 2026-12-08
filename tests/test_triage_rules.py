"""Step 3 code gates, offline: Urgent rule, safety gate, emergency backstop, load_skill."""

import pytest

from triage import db
from triage.models import Report, Triage
from triage.rules import apply_urgent_rule, emergency_check, person_harmed, safety_gate
from triage.tools import load_skill

BASE = dict(report_id="T-1", submitted_at="2026-12-01T06:00:00", reporter="Test", mill="sawmill",
            area="Sawmill", asset_id="SM-HYD-01", description="x", reporter_says_urgent=False)


def report(description, **kw):
    return Report(**BASE | {"description": description} | kw)


def triage(severity="P3", safety=False):
    return Triage(severity=severity, safety_flag=safety, category="mechanical", reason="r", confidence="med")


def test_urgent_rules_out_p4():
    assert apply_urgent_rule(triage("P4"), report("x", reporter_says_urgent=True)).severity == "P3"
    assert apply_urgent_rule(triage("P4"), report("x")).severity == "P4"
    assert apply_urgent_rule(triage("P2"), report("x", reporter_says_urgent=True)).severity == "P2"


def test_gate_catches_hazard_words_the_model_missed():
    gate = safety_gate(report("Hydraulic leak by the carriage"), triage(safety=False))
    assert gate.safety_risk and gate.rules[0]["rule_id"] == "SR-09"


def test_gate_ignores_other_mills_rules():
    # SR-03 steam is a pulp_paper rule; this report is from the sawmill
    assert not safety_gate(report("steam leak at the kiln"), triage()).rules


def test_ordinary_wear_is_not_a_safety_risk():
    assert not safety_gate(report("Planer infeed rolls slipping"), triage()).safety_risk


@pytest.mark.parametrize("text,harmed", [
    ("One guy got some on his arm.", True),
    ("Two operators say their throats are burning.", True),
    ("Blade came off. Nobody hurt, saw is stopped.", False),
    ("Fan pump tripped, smells like a burnt seal.", False),
])
def test_person_harmed(text, harmed):
    assert person_harmed(text) is harmed


def test_backstop_pages_an_under_rated_injury():
    r = report("Hydraulic leak, oil spraying. One guy got some on his arm.")
    gate = safety_gate(r, triage("P2", safety=True))
    assert emergency_check(r, triage("P2", safety=True), gate)[0]


def test_contained_hazard_is_not_an_emergency():
    r = report("Blade came off the wheels, pieces in the guard. Nobody hurt, saw is stopped.")
    gate = safety_gate(r, triage("P2", safety=True))
    assert gate.safety_risk and not emergency_check(r, triage("P2", safety=True), gate)[0]


def test_load_skill():
    assert "Urgent rule" in load_skill.invoke({"name": "mill_severity"})
    assert "No skill named" in load_skill.invoke({"name": "nope"})


@pytest.fixture(autouse=True)
def mill_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "mill.sqlite")
    db.build()
