"""Agent tools that read the mill database.

The type hints become each tool's input schema and the docstring becomes the
description the model reads, so both are written for the model.
"""

from contextlib import closing

from langchain.tools import tool

from triage import db


def get_asset(asset_id: str) -> dict | None:
    """Asset record joined with its default crew, or None. Used by tools and code."""
    with closing(db.connect()) as conn:
        row = conn.execute(
            """SELECT a.asset_id, a.mill, a.area, a.name, a.asset_type, a.criticality,
                      a.crew_id AS default_crew_id, c.trade AS default_crew_trade
               FROM assets a JOIN crew_map c USING (crew_id)
               WHERE a.asset_id = ?""",
            (asset_id.strip().upper(),),
        ).fetchone()
    return dict(row) if row else None


def get_open_work_orders(asset_id: str) -> list[dict]:
    """Every work order on the asset that is not closed, newest first."""
    with closing(db.connect()) as conn:
        rows = conn.execute(
            """SELECT wo_id, status, priority, symptom, crew_id, reported_at
               FROM work_orders
               WHERE asset_id = ? AND status != 'closed'
               ORDER BY reported_at DESC""",
            (asset_id.strip().upper(),),
        ).fetchall()
    return [dict(r) for r in rows]


@tool
def lookup_asset(asset_id: str) -> dict:
    """Look up a machine by its asset ID, e.g. 'PM3-PRESS-01' or 'SM-HR-01'.

    Returns the mill, area, machine name, criticality (A = most critical) and
    the asset's default crew. If the ID is not in the asset list, returns
    found=false: do not guess a different asset.
    """
    asset = get_asset(asset_id)
    if asset is None:
        return {"found": False, "asset_id": asset_id, "message": f"Asset {asset_id} not found"}
    return {"found": True, **asset}


@tool
def find_open_work_orders(asset_id: str) -> dict:
    """List the open work orders (approved or in_progress) on one machine.

    Use this to decide whether a new report repeats a problem that is already
    being worked. Each order has wo_id, status, priority, symptom, crew_id and
    reported_at. These are the ONLY open orders: if the list is empty, the
    report cannot be a duplicate. Never use a wo_id that is not in this list.
    """
    orders = get_open_work_orders(asset_id)
    # A bare [] made Codex re-call the tool and sometimes invent an order ID,
    # so the empty case is spelled out.
    message = f"{len(orders)} open work order(s) on {asset_id}" if orders else (
        f"No open work orders on {asset_id}. This report is not a duplicate."
    )
    return {"asset_id": asset_id, "open_work_orders": orders, "message": message}


INTAKE_TOOLS = [lookup_asset, find_open_work_orders]
