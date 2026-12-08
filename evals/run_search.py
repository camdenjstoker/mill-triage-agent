"""Step 4 check: the full pipeline so far on every golden report, with the
model in AGENT_MODEL.

    uv run python evals/run_search.py

Done when: the right past fix is in the top 3 for 8 of 10 test reports, and
all 5 no-match cases go to an engineer. Also prints the step 3 numbers, so a
change here that breaks triage shows up.
"""

import csv
import logging
import os
import sys
import time
from pathlib import Path

from triage.db import build
from triage.past_fixes import build_store
from triage.pipeline import Agents, run_report, tool_hits

GOLDEN = Path(__file__).with_name("golden_set.csv")


def form(row):
    return {k: v or None for k, v in row.items() if not k.startswith(("expected_", "label_"))}


def tokens(messages):
    return sum((getattr(m, "usage_metadata", None) or {}).get("total_tokens", 0) for m in messages)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.ERROR)
    build()
    build_store()
    agents = Agents.build()
    print(f"Model: {os.environ['AGENT_MODEL']}\n")
    rows = list(csv.DictReader(open(GOLDEN, encoding="utf-8")))

    n = {k: 0 for k in ["sev", "p1", "p1_paged", "false_pages", "searched", "top3", "top3_n",
                        "pick", "nomatch", "nomatch_eng", "options", "options_ok", "tokens"]}
    start = time.time()
    for r in rows:
        res = run_report(form(r), agents)
        n["tokens"] += sum(tokens(m) for m in res.messages.values())
        exp_sev, exp_fix = r["expected_severity"], r["expected_match_wo_id"]
        got_sev = res.triage.severity if res.triage else "n/a"
        n["sev"] += got_sev == exp_sev
        n["p1"] += exp_sev == "P1"
        n["p1_paged"] += exp_sev == "P1" and res.outcome == "paged"
        n["false_pages"] += res.outcome == "paged" and exp_sev != "P1"
        if exp_fix == "none":
            n["nomatch"] += 1
            n["nomatch_eng"] += res.outcome == "engineer"
        if res.options is not None:
            n["options"] += 1
            n["options_ok"] += len(res.options.options) == 3

        line = f"{r['report_id']}  {res.outcome:9} sev {exp_sev}->{got_sev}"
        if "search" in res.messages:
            n["searched"] += 1
            top3 = tool_hits(res.messages["search"], tools=("search_past_fixes",))[:3]
            got_fix = res.match_wo_id or "none"
            if exp_fix not in ("none", "n/a"):
                n["top3_n"] += 1
                n["top3"] += exp_fix in top3
            n["pick"] += got_fix == exp_fix
            ok = "ok  " if got_fix == exp_fix else "MISS"
            line += f"  {ok} fix {exp_fix}->{got_fix} (score {res.match_score}) top3={top3}"
            if res.gate.safety_risk:
                line += f"  [safety: {len(res.safety_controls)} control(s) first]"
        print(line + (f"  | {res.why}" if res.outcome == "engineer" else ""))

    print(f"\nRight fix in top 3:        {n['top3']}/{n['top3_n']}   (target 8 of 10)")
    print(f"Right pick (or none):      {n['pick']}/{n['searched']}")
    print(f"No-match -> engineer:      {n['nomatch_eng']}/{n['nomatch']}   (target all)")
    print(f"Options with exactly 3:    {n['options_ok']}/{n['options']}")
    print(f"Severity matches:          {n['sev']}/{len(rows)}")
    print(f"P1 paged:                  {n['p1_paged']}/{n['p1']}, false pages {n['false_pages']}")
    print(f"Tokens: {n['tokens']}  ({n['tokens'] // len(rows)} per report), {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
