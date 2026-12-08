"""The models must fit the seed data, so the agent and the database agree."""

import csv
from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from triage.db import build, connect
from triage.models import CrewId, PastFix, Report, WorkOrderDraft

ROOT = Path(__file__).resolve().parents[1]


def read_csv(path):
    with open(ROOT / path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_crew_ids_match_crew_map():
    assert set(get_args(CrewId)) == {r["crew_id"] for r in read_csv("data/crew_map.csv")}


def test_every_golden_report_is_a_valid_report():
    for row in read_csv("evals/golden_set.csv"):
        Report.model_validate({k: v or None for k, v in row.items() if not k.startswith(("expected_", "label_"))})


def test_closed_work_orders_load_as_past_fixes(tmp_path):
    db = tmp_path / "mill.sqlite"
    build(db)  # from the seed CSVs, so this works on a fresh clone
    conn = connect(db)
    rows = conn.execute(
        """SELECT w.*, a.mill FROM work_orders w JOIN assets a USING (asset_id)
           WHERE w.status = 'closed'"""
    ).fetchall()
    parts = conn.execute("SELECT wo_id, part_id, qty FROM work_order_parts").fetchall()
    fixes = [
        PastFix(**dict(r), parts=[{"part_id": p["part_id"], "qty": p["qty"]} for p in parts if p["wo_id"] == r["wo_id"]])
        for r in rows
    ]
    assert len(fixes) == 40


def test_draft_rejects_bad_crew_and_long_title():
    good = dict(title="Replace press roll bearing", problem="p", likely_cause="c", steps=["s"],
                loto_required=True, crew_id="PP-MW", est_hours=4, source="WO-1001")
    WorkOrderDraft(**good)
    with pytest.raises(ValidationError):
        WorkOrderDraft(**good | {"crew_id": "PP-XX"})
    with pytest.raises(ValidationError):
        WorkOrderDraft(**good | {"title": "x" * 81})
