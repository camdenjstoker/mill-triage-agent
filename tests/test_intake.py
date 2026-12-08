"""Intake tools and gates, run offline against a fresh mill.sqlite (no API calls)."""

import pytest
from pydantic import ValidationError

from triage import db
from triage.models import IntakeCheck
from triage.rules import intake
from triage.tools import find_open_work_orders, lookup_asset

REPORT = dict(report_id="T-1", submitted_at="2026-12-01T06:00:00", reporter="Test (A shift)",
              mill="sawmill", area="Sawmill", asset_id="SM-HYD-01",
              description="Hydraulic pump whining under load", reporter_says_urgent=False)


@pytest.fixture(autouse=True)
def mill_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "mill.sqlite")
    db.build()


class StubAgent:
    """Stands in for the LLM agent: returns a fixed IntakeCheck and records the call."""

    def __init__(self, duplicate_of=None):
        self.check = IntakeCheck(duplicate_of=duplicate_of, reason="stub")
        self.calls = 0

    def invoke(self, _input):
        self.calls += 1
        return {"structured_response": self.check, "messages": []}


def test_lookup_asset_found_and_not_found():
    assert lookup_asset.invoke({"asset_id": "SM-HR-01"})["default_crew_id"] == "SM-SF"
    assert lookup_asset.invoke({"asset_id": "sm-hr-01 "})["found"] is True
    missing = lookup_asset.invoke({"asset_id": "SM-XYZ-99"})
    assert missing["found"] is False and "not found" in missing["message"]


def test_find_open_work_orders_skips_closed():
    assert [w["wo_id"] for w in find_open_work_orders.invoke({"asset_id": "SM-HYD-01"})["open_work_orders"]] == ["WO-1041"]
    assert find_open_work_orders.invoke({"asset_id": "SM-TRIM-01"})["open_work_orders"] == []


def test_unknown_asset_stops_without_calling_the_agent():
    agent = StubAgent()
    result = intake(REPORT | {"asset_id": "SM-XYZ-99"}, agent)
    assert result.status == "not_found" and agent.calls == 0


def test_duplicate_links_to_the_open_order():
    result = intake(REPORT, StubAgent("WO-1041"))
    assert (result.status, result.duplicate_of) == ("duplicate", "WO-1041")


def test_made_up_or_closed_duplicate_is_ignored():
    for wo_id in ["WO-9999", "WO-1038"]:  # does not exist; closed on this asset
        result = intake(REPORT, StubAgent(wo_id))
        assert result.status == "new" and result.duplicate_of is None


def test_invalid_form_raises():
    with pytest.raises(ValidationError):
        intake(REPORT | {"mill": "steel_mill"}, StubAgent())


def test_text_null_means_no_duplicate():
    result = intake(REPORT, StubAgent("null"))
    assert result.status == "new" and "Ignored" not in result.reason
