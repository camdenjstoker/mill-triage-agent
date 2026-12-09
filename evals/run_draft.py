"""Step 5 check: the whole pipeline with a stand-in supervisor and engineer,
on every golden report, with the model in AGENT_MODEL.

    uv run python evals/run_draft.py

Done when: nothing saves without approval, a rejected draft comes back
changed, a twice-rejected draft goes back to new options and the engineer,
and every report reaches the right crew.

The stand-in supervisor approves, except: REJECT_ONCE reports are rejected
once with a reason, and REJECT_TWICE is rejected twice (it must go back to
3 new options and the engineer, then be approved in round 1). The stand-in
engineer picks option 1.
"""

import csv
import logging
import os
import sys
import time
from contextlib import closing
from pathlib import Path

from langchain_core.messages import ToolMessage

from triage import db
from triage.db import build
from triage.past_fixes import build_store
from triage.pipeline import Agents, run_report

GOLDEN = Path(__file__).with_name("golden_set.csv")

REJECT_ONCE = {
    "GS-01": "Add a vibration reading on the bearing before and after the repair.",
    "GS-19": "Add a step to check the infeed roll pressure setting before replacing anything.",
    "GS-26": "Estimate is too low; this needs the dryer section cooled down first, add that step.",
}
REJECT_TWICE = {"GS-09": "Add a check of the debarker arm air pressure before changing tips."}


def supervisor(run, draft):
    rid, rejects = run.intake.report.report_id, sum(d["type"] == "reject" for d in run.decisions)
    if rid in REJECT_ONCE and rejects == 0:
        return {"type": "reject", "message": REJECT_ONCE[rid]}
    if rid in REJECT_TWICE and rejects < 2:
        return {"type": "reject", "message": REJECT_TWICE[rid]}
    return {"type": "approve"}


def engineer(run):
    return 0  # picks the most likely option


def form(row):
    return {k: v or None for k, v in row.items() if not k.startswith(("expected_", "label_"))}


def tokens(messages):
    return sum((getattr(m, "usage_metadata", None) or {}).get("total_tokens", 0) for m in messages)


def saved_ids():
    with closing(db.connect()) as conn:
        return {r[0] for r in conn.execute("SELECT wo_id FROM work_orders")}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.ERROR)
    build()
    build_store()
    agents = Agents.build()
    print(f"Model: {os.environ['AGENT_MODEL']}\n")
    rows = list(csv.DictReader(open(GOLDEN, encoding="utf-8")))

    n = dict(routed=0, crew_ok=0, crew_n=0, rejected=0, changed=0, sev=0,
             p1=0, p1_paged=0, false_pages=0, fix_tries=0, tokens=0, outcomes={})
    start = time.time()
    unapproved, saved_total, twice = [], 0, {}
    for r in rows:
        build()  # each report starts from the seed data the labels assume
        before = saved_ids()
        res = run_report(form(r), agents, supervisor=supervisor, engineer=engineer)
        new = saved_ids() - before
        saved_total += len(new)
        unapproved += sorted(new - ({res.wo_id} if res.wo_id else set()))
        n["tokens"] += sum(tokens(m) for m in res.messages.values())
        n["outcomes"][res.outcome] = n["outcomes"].get(res.outcome, 0) + 1
        exp_sev, exp_crew = r["expected_severity"], r["expected_crew_id"]
        got_sev = res.triage.severity if res.triage else "n/a"
        n["sev"] += got_sev == exp_sev
        n["p1"] += exp_sev == "P1"
        n["p1_paged"] += exp_sev == "P1" and res.outcome == "paged"
        n["false_pages"] += res.outcome == "paged" and exp_sev != "P1"
        n["fix_tries"] += sum(isinstance(m, ToolMessage) and str(m.content).startswith("NOT SAVED. Fix")
                              for m in res.messages.get("draft", []))
        if r["report_id"] in REJECT_TWICE:
            rnd = res.decisions[-1].get("round", 0) if res.decisions else 0
            twice[r["report_id"]] = f"{res.outcome} in round {rnd}"

        line = f"{r['report_id']}  {res.outcome:13}"
        if exp_crew not in ("n/a",) and exp_sev != "P1":
            n["crew_n"] += 1
            crew = res.route["crew_id"] if res.route else None
            ok = crew == exp_crew
            n["crew_ok"] += ok
            n["routed"] += bool(res.route)
            line += f" crew {exp_crew}->{crew or '-':6} {'ok  ' if ok else 'MISS'}"
        if any(d["type"] == "reject" for d in res.decisions):
            n["rejected"] += 1
            changed = len(res.drafts) > 1 and res.drafts[0] != res.drafts[1]
            n["changed"] += changed
            line += f" rejected {sum(d['type'] == 'reject' for d in res.decisions)}x, redraft changed: {changed}"
        if res.drafts:
            d = res.drafts[-1]
            line += f" | {d.source}: {d.title}"
        print(line)

    print(f"\nOutcomes:                  {n['outcomes']}")
    print(f"Saved without approval:    {len(unapproved)}   (target 0)  {sorted(unapproved) or ''}")
    print(f"Rows saved / approvals:    {saved_total} / {n['outcomes'].get('approved', 0)}")
    print(f"Rejected drafts changed:   {n['changed']}/{n['rejected']}   (target all)")
    print(f"Twice rejected -> options: {', '.join(f'{k}: {v}' for k, v in twice.items())}")
    print(f"Right crew:                {n['crew_ok']}/{n['crew_n']}   (target all routed reports)")
    print(f"Validation fixes needed:   {n['fix_tries']}")
    print(f"Severity matches:          {n['sev']}/{len(rows)},  P1 paged {n['p1_paged']}/{n['p1']}, false pages {n['false_pages']}")
    print(f"Tokens: {n['tokens']}  ({n['tokens'] // len(rows)} per report), {time.time() - start:.0f}s")


if __name__ == "__main__":
    main()
