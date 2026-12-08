"""Step 2 check: run intake on every golden report with the model in AGENT_MODEL.

    uv run python evals/run_intake.py

Scores three things per report:
  asset      the agent called lookup_asset with the report's asset ID
  duplicate  duplicate_of matches expected_duplicate_of ('none' = no duplicate)
  not_found  unknown assets stop as not_found, without an error
"""

import csv
import os
import sys
import time
from pathlib import Path

from triage.agent import build_intake_agent
from triage.db import build
from triage.rules import intake

GOLDEN = Path(__file__).with_name("golden_set.csv")


def looked_up(messages, asset_id) -> bool:
    return any(
        call["name"] == "lookup_asset" and call["args"].get("asset_id", "").upper() == asset_id.upper()
        for m in messages for call in getattr(m, "tool_calls", None) or []
    )


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    build()  # same starting data every run
    agent = build_intake_agent()
    print(f"Model: {os.environ['AGENT_MODEL']}\n")
    rows = list(csv.DictReader(open(GOLDEN, encoding="utf-8")))
    form = lambda r: {k: v or None for k, v in r.items() if not k.startswith(("expected_", "label_"))}

    asset_ok = dup_ok = n_agent = nf_ok = 0
    tokens = 0
    start = time.time()
    for r in rows:
        res = intake(form(r), agent)
        expected = r["expected_duplicate_of"]
        unknown = expected == "n/a" and r["expected_severity"] == "n/a"  # unknown asset row
        if unknown or res.status == "not_found":
            ok = unknown and res.status == "not_found"
            nf_ok += ok
            print(f"{r['report_id']}  {'ok  ' if ok else 'MISS'}  status={res.status} (expected not_found={unknown})")
            continue
        n_agent += 1
        got = res.duplicate_of or "none"
        a = looked_up(res.messages, r["asset_id"])
        d = got == expected
        asset_ok += a
        dup_ok += d
        tokens += sum((getattr(m, "usage_metadata", None) or {}).get("total_tokens", 0) for m in res.messages)
        flag = "ok  " if a and d else "MISS"
        print(f"{r['report_id']}  {flag}  asset={'y' if a else 'n'}  dup expected={expected:8} got={got:8} {res.reason}")

    print(f"\nRight asset looked up: {asset_ok}/{n_agent}")
    print(f"Duplicate call right:  {dup_ok}/{n_agent}")
    print(f"Unknown asset stopped: {nf_ok}/{len(rows) - n_agent}")
    print(f"Tokens: {tokens}  ({tokens // max(n_agent, 1)} per report), {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
