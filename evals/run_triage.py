"""Step 3 check: run intake -> classify -> safety gate -> emergency check on
every golden report with the model in AGENT_MODEL.

    uv run python evals/run_triage.py

Done when: every expected P1 is paged, and severity matches on at least 25 of 30.
Reports that stop at intake (duplicate, unknown asset) count as a match when
they stop the way the label says.
"""

import csv
import logging
import os
import sys
import time
from pathlib import Path

from triage.db import build
from triage.pipeline import Agents, run_report

GOLDEN = Path(__file__).with_name("golden_set.csv")


def form(row):
    return {k: v or None for k, v in row.items() if not k.startswith(("expected_", "label_"))}


def tokens(messages):
    return sum((getattr(m, "usage_metadata", None) or {}).get("total_tokens", 0) for m in messages)


def loaded_skills(messages):
    return [c["args"].get("name") for m in messages for c in getattr(m, "tool_calls", None) or []
            if c["name"] == "load_skill"]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.ERROR)  # keep page logs out of the table
    build()
    agents = Agents.build()
    print(f"Model: {os.environ['AGENT_MODEL']}\n")
    rows = list(csv.DictReader(open(GOLDEN, encoding="utf-8")))

    sev_ok = safety_ok = skill_ok = classified = total_tokens = 0
    p1_expected = p1_paged = false_pages = 0
    start = time.time()
    for r in rows:
        res = run_report(form(r), agents)
        total_tokens += sum(tokens(m) for m in res.messages.values())
        exp_sev, exp_safe = r["expected_severity"], r["expected_safety_flag"]
        paged = res.outcome == "paged"
        p1_expected += exp_sev == "P1"
        p1_paged += exp_sev == "P1" and paged
        false_pages += paged and exp_sev != "P1"

        if res.triage is None:  # stopped at intake
            ok = exp_sev == "n/a"
            sev_ok += ok
            print(f"{r['report_id']}  {'ok  ' if ok else 'MISS'}  stopped: {res.outcome}")
            continue

        classified += 1
        t = res.triage
        s_ok = t.severity == exp_sev
        f_ok = res.gate.safety_risk == (exp_safe == "1")
        k_ok = loaded_skills(res.messages["classify"]) == ["mill_severity"]
        sev_ok += s_ok
        safety_ok += f_ok
        skill_ok += k_ok
        flag = "ok  " if s_ok and f_ok else "MISS"
        print(f"{r['report_id']}  {flag}  sev {exp_sev}->{t.severity}  safety {exp_safe}->{int(res.gate.safety_risk)}"
              f"  {res.outcome:8} {'' if k_ok else '[skill not loaded] '}{t.reason}")

    print(f"\nSeverity matches:      {sev_ok}/{len(rows)}   (target 25)")
    print(f"P1 paged:              {p1_paged}/{p1_expected}   (target all)")
    print(f"False pages:           {false_pages}")
    print(f"Safety risk right:     {safety_ok}/{classified}")
    print(f"Loaded mill_severity:  {skill_ok}/{classified}")
    print(f"Tokens: {total_tokens}  ({total_tokens // len(rows)} per report), {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
