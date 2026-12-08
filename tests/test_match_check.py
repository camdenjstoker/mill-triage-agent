"""Step 4 match check, offline: the score is faked so no embeddings are called."""

import pytest

from triage import past_fixes
from triage.models import MatchPick, Report
from triage.rules import MATCH_FLOOR, match_check

REPORT = Report(report_id="T-1", submitted_at="2026-12-01T06:00:00", reporter="Test", mill="sawmill",
                area="Sawmill", asset_id="SM-PLN-01", description="Planer infeed rolls slipping")


@pytest.fixture(autouse=True)
def fake_scores(monkeypatch):
    scores = {"WO-1040": 0.82, "WO-1037": MATCH_FLOOR - 0.01}
    monkeypatch.setattr(past_fixes, "score_against", lambda q, wo: scores.get(wo))


def pick(wo_id):
    return MatchPick(wo_id=wo_id, reason="r")


def test_good_pick_is_a_match():
    assert match_check(REPORT, pick("WO-1040"), {"WO-1040", "WO-1037"})[0] == "WO-1040"


def test_no_pick_or_text_null_is_no_match():
    assert match_check(REPORT, pick(None), {"WO-1040"})[0] is None
    assert match_check(REPORT, pick("null"), {"WO-1040"})[0] is None


def test_pick_the_agent_never_saw_is_rejected():
    wo, _, why = match_check(REPORT, pick("WO-1040"), {"WO-1037"})
    assert wo is None and "not in the search results" in why


def test_pick_below_the_floor_is_rejected():
    wo, score, _ = match_check(REPORT, pick("WO-1037"), {"WO-1037"})
    assert wo is None and score < MATCH_FLOOR
