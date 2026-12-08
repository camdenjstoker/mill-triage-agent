"""Step 6 close-out check, with the model in AGENT_MODEL.

    uv run python evals/run_closeout.py

Closes 3 open orders from crew notes written the way crews write them (part
names, not IDs; hours for two techs), then checks:
  - the order is closed in mill.sqlite with the right parts and hours
  - a follow-up report, worded differently, finds the new fix in the top 3
"""

import os
import sys
import time
from contextlib import closing

from triage import db
from triage.closeout import build_closeout_agent, close_out
from triage.db import build
from triage.past_fixes import build_store, search

CASES = [
    dict(
        wo_id="WO-1043",
        notes=("Took vib readings, 0.45 in/s on the motor DE, bearing growling. LOTO'd the fan, pulled "
               "the motor and swapped both motor bearings with the 6309s from stores. Shaft and fan hub "
               "fine. Realigned, ran it up, vib down to 0.08. Me and Kyle, 2.5 hrs each."),
        parts={"SM-KLN-BRG": 2}, hours=5,
        follow_up=("sawmill", "Kiln 2 fan 6 shaking bad and the motor is growling"),
    ),
    dict(
        wo_id="WO-1045",
        notes=("Discharge temp was 105C. Inlet filter plugged solid with dust, cleaned it out. Belts were "
               "loose too, re-tensioned them, no new belts. Checked the RTD against a handheld, it reads "
               "right. Temp back to 78C after an hour. 1.5 hrs."),
        parts={}, hours=1.5,
        follow_up=("pulp_paper", "Blower 2 running hot at the discharge again"),
    ),
    dict(
        wo_id="WO-1042",
        notes=("End seal was torn at the bottom. Replaced the washer end seal (vendor rushed one in) and "
               "adjusted the packing gland. Seal wear plate is scored, couldn't do it now, needs the next "
               "outage. 2 of us, 8 hrs."),
        parts={"PP-WSH-SEAL": 1}, hours=16,
        follow_up=("pulp_paper", "Brownstock washer leaking at the drum end"),
    ),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    build()
    build_store()
    agent = build_closeout_agent()
    print(f"Model: {os.environ['AGENT_MODEL']}\n")
    passed = {"closed": 0, "parts": 0, "hours": 0, "found": 0}
    start = time.time()
    for case in CASES:
        fix = close_out(case["wo_id"], case["notes"], agent)
        with closing(db.connect()) as conn:
            status = conn.execute("SELECT status FROM work_orders WHERE wo_id = ?", (case["wo_id"],)).fetchone()[0]
        parts = {p.part_id: p.qty for p in fix.parts}
        mill, query = case["follow_up"]
        top3 = [h["wo_id"] for h in search(query, mill)]
        checks = {"closed": status == "closed", "parts": parts == case["parts"],
                  "hours": abs(fix.hours - case["hours"]) < 0.01, "found": case["wo_id"] in top3}
        for k, ok in checks.items():
            passed[k] += ok
        print(f"{case['wo_id']}  {'  '.join(f'{k}:{'ok' if ok else 'MISS'}' for k, ok in checks.items())}")
        print(f"  symptom:    {fix.symptom}\n  root_cause: {fix.root_cause}\n  fix:        {fix.fix}")
        print(f"  parts {parts} (expected {case['parts']}), hours {fix.hours} (expected {case['hours']})")
        print(f"  follow-up '{query}' -> top 3 {top3}\n")

    n = len(CASES)
    print(f"Closed in mill.sqlite:     {passed['closed']}/{n}")
    print(f"Parts right:               {passed['parts']}/{n}")
    print(f"Hours right:               {passed['hours']}/{n}")
    print(f"Follow-up finds new fix:   {passed['found']}/{n}")
    print(f"{time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
