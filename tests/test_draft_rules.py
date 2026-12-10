"""Step 5 code checks, offline: validate, the approval gate, save and route."""

from contextlib import closing
from types import SimpleNamespace

import pytest

from triage import db
from triage.models import Report, WorkOrderDraft
from triage.rules import draft_ready_for_supervisor, route_and_notify, save_approved, validate_draft
from triage.tools import DraftContext


@pytest.fixture(autouse=True)
def mill_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "mill.sqlite")
    db.build()


CTX = DraftContext(report_id="T-1", asset_id="PM3-PRESS-01", mill="pulp_paper", priority="P3",
                   safety_flag=False, reported_at="2026-12-01T06:00", source_wo_id="WO-1001")

GOOD = dict(title="PM3 2nd press bearing", problem="Growl and heat", likely_cause="Bearing wear",
            steps=["LOTO", "Replace bearing"], parts=[{"part_id": "PP-BRG-22328", "qty": 1}],
            loto_required=True, crew_id="PP-MW", est_hours=6, source="WO-1001")


def draft(**changes):
    return WorkOrderDraft(**GOOD | changes)


def test_good_draft_passes():
    assert validate_draft(draft(), CTX) == ([], [])


@pytest.mark.parametrize("changes,expected", [
    ({"crew_id": "SM-MW"}, "not a pulp_paper crew"),
    ({"parts": [{"part_id": "PP-NOPE", "qty": 1}]}, "does not exist"),
    ({"parts": [{"part_id": "SM-HYD-PMP", "qty": 1}]}, "other mill"),
    ({"source": "WO-1003"}, "source must be WO-1001"),
])
def test_fixable_errors(changes, expected):
    errors, short = validate_draft(draft(**changes), CTX)
    assert any(expected in e for e in errors) and not short


def test_safety_risk_needs_loto():
    errors, _ = validate_draft(draft(loto_required=False), DraftContext(**CTX.__dict__ | {"safety_flag": True}))
    assert any("loto_required" in e for e in errors)


def test_out_of_stock_is_short_not_an_error():
    errors, short = validate_draft(draft(parts=[{"part_id": "PP-WSH-SEAL", "qty": 1}]), CTX)
    assert not errors and short and "0 on hand" in short[0]


def test_bad_schema_from_raw_args_is_an_error():
    errors, _ = validate_draft(GOOD | {"title": "x" * 81}, CTX)
    assert errors


def test_supervisor_only_sees_valid_drafts():
    request = lambda args: SimpleNamespace(tool_call={"args": {"draft": args}}, runtime=SimpleNamespace(context=CTX))
    assert draft_ready_for_supervisor(request(GOOD))
    assert not draft_ready_for_supervisor(request(GOOD | {"crew_id": "SM-MW"}))
    # Short on stock is not an error: the supervisor sees it, flagged, and a planner orders on approval
    assert draft_ready_for_supervisor(request(GOOD | {"parts": [{"part_id": "PP-WSH-SEAL", "qty": 1}]}))


def test_save_inserts_an_approved_order_with_parts():
    wo_id = save_approved(draft(), CTX)
    assert wo_id == "WO-1046"
    with closing(db.connect()) as conn:
        row = conn.execute("SELECT status, crew_id FROM work_orders WHERE wo_id = ?", (wo_id,)).fetchone()
        parts = conn.execute("SELECT part_id FROM work_order_parts WHERE wo_id = ?", (wo_id,)).fetchall()
    assert tuple(row) == ("approved", "PP-MW") and [p[0] for p in parts] == ["PP-BRG-22328"]


def test_route_uses_the_drafts_crew():
    report = Report(report_id="T-1", submitted_at="2026-12-01T06:00:00", reporter="t", mill="pulp_paper",
                    area="Bleach Plant", asset_id="BLEACH-CLO2-01", description="motor hot")
    route = route_and_notify("WO-1046", "Title", "PP-EL", report)
    assert route["crew_id"] == "PP-EL" and route["cmms_queue"]


def test_short_trigger_words_must_start_a_word():
    from triage.rules import has_trigger

    assert has_trigger("the mcc is arcing", "arc") and has_trigger("driveshaft noise", "shaft")
    assert not has_trigger("oil sprayed on marco", "arc")
