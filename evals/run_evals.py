"""Step 6 scorecard: the whole pipeline on every golden report, per model.

    uv run python evals/run_evals.py                          # AGENT_MODEL, 1 run
    uv run python evals/run_evals.py --models openai:gpt-5.3-codex anthropic:claude-opus-5-5 --runs 3

Every report starts from the seed data (mill.sqlite is rebuilt before each).
A stand-in supervisor approves every valid draft and a stand-in engineer picks
option 1; rejection handling is tested separately in run_draft.py.

Checks are plain Python against the golden labels:
  severity   severity matches (or the report stopped where the label says)
  p1_paged   every expected P1 pages the supervisor; false_page = a page that isn't
  safety     the safety gate agrees with expected_safety_flag
  stop       duplicates and unknown assets stop the way the label says
  fix        the past fix picked matches expected_match_wo_id ("none" = engineer path)
  crew       the approved order reaches expected_crew_id
  approved   the report ends as a saved, routed work order when it should
Plus the 3 close-out cases from run_closeout.py.

Per-report rows go to evals/results/<model>-<time>.csv.
"""

import argparse
import csv
import logging
import os
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

from triage.db import build
from triage.past_fixes import build_store
from triage.pipeline import Agents, run_report

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from run_closeout import CASES as CLOSEOUT_CASES  # noqa: E402

GOLDEN = HERE / "golden_set.csv"
RESULTS = HERE / "results"
CHECKS = ["severity", "p1_paged", "safety", "stop", "fix", "crew", "approved"]


def supervisor(run, draft):
    return {"type": "approve"}


def engineer(run):
    return 0


def form(row):
    return {k: v or None for k, v in row.items() if not k.startswith(("expected_", "label_"))}


def usage(res):
    tin = tout = 0
    for msgs in res.messages.values():
        for m in msgs:
            u = getattr(m, "usage_metadata", None) or {}
            tin += u.get("input_tokens", 0)
            tout += u.get("output_tokens", 0)
    return tin, tout


def score(row, res) -> dict:
    """One report's checks. None = the check does not apply to this report."""
    exp_sev, exp_safe = row["expected_severity"], row["expected_safety_flag"]
    exp_dup, exp_fix, exp_crew = row["expected_duplicate_of"], row["expected_match_wo_id"], row["expected_crew_id"]
    paged = res.outcome == "paged"
    s = dict.fromkeys(CHECKS)
    s["false_page"] = paged and exp_sev != "P1"
    if exp_sev == "P1":
        s["p1_paged"] = paged
    if exp_sev == "n/a":  # stops at intake: duplicate or unknown asset
        want = "duplicate" if exp_dup not in ("none", "n/a") else "not_found"
        s["stop"] = s["severity"] = res.outcome == want
        return s
    got_sev = res.triage.severity if res.triage else None
    s["severity"] = got_sev == exp_sev
    if res.gate is not None:
        s["safety"] = res.gate.safety_risk == (exp_safe == "1")
    if exp_sev == "P1":
        return s
    got_fix = res.match_wo_id or ("none" if res.options is not None else None)
    s["fix"] = got_fix == exp_fix
    s["approved"] = res.outcome == "approved"
    s["crew"] = bool(res.route) and res.route["crew_id"] == exp_crew
    return s


def run_model(model_name: str, run_no: int, rows: list[dict]) -> tuple[list[dict], dict]:
    from triage.closeout import build_closeout_agent, close_out
    from triage.past_fixes import search

    model = init_chat_model(model_name)
    build()
    build_store()
    agents = Agents.build(model)
    out = []
    for r in rows:
        build()  # each report starts from the seed data the labels assume
        start = time.time()
        try:
            res = run_report(form(r), agents, supervisor=supervisor, engineer=engineer)
            s, (tin, tout), err = score(r, res), usage(res), ""
            outcome = res.outcome
        except Exception as e:  # one crash should cost one report, not the run
            s, tin, tout, err, outcome = dict.fromkeys(CHECKS), 0, 0, f"{type(e).__name__}: {e}", "error"
            s["false_page"] = False
            traceback.print_exc(limit=2)
        secs = time.time() - start
        out.append({"model": model_name, "run": run_no, "report_id": r["report_id"], "outcome": outcome,
                    **{k: "" if v is None else int(v) for k, v in s.items()},
                    "input_tokens": tin, "output_tokens": tout, "seconds": round(secs, 1), "error": err})
        marks = " ".join(f"{k}:{'ok' if v else 'MISS'}" for k, v in s.items() if v is not None and k != "false_page")
        print(f"  {r['report_id']}  {outcome:13} {marks}{'  FALSE PAGE' if s['false_page'] else ''}"
              f"{'  ' + err[:80] if err else ''}", flush=True)

    # Close-out: notes -> past fix; a differently worded report must find it
    build()
    build_store()
    agent = build_closeout_agent(model)
    closeout = {"cases": len(CLOSEOUT_CASES), "parts": 0, "hours": 0, "found": 0}
    for case in CLOSEOUT_CASES:
        try:
            fix = close_out(case["wo_id"], case["notes"], agent)
        except Exception as e:
            print(f"  close-out {case['wo_id']} failed: {e}")
            continue
        closeout["parts"] += {p.part_id: p.qty for p in fix.parts} == case["parts"]
        closeout["hours"] += abs(fix.hours - case["hours"]) < 0.01
        closeout["found"] += case["wo_id"] in [h["wo_id"] for h in search(*reversed(case["follow_up"]))]
    return out, closeout


def summarize(model_name: str, rows: list[dict], closeouts: list[dict]) -> list[str]:
    def rate(key):
        vals = [r[key] for r in rows if r[key] != ""]
        return f"{sum(vals)}/{len(vals)}" if vals else "-"

    n_runs = len({r["run"] for r in rows})
    per = len(rows) / n_runs
    tin = sum(r["input_tokens"] for r in rows) / len(rows)
    tout = sum(r["output_tokens"] for r in rows) / len(rows)
    secs = sum(r["seconds"] for r in rows) / len(rows)
    co = {k: sum(c[k] for c in closeouts) for k in closeouts[0]}
    return [
        f"Model: {model_name}   ({n_runs} run(s) x {per:.0f} reports)",
        f"  Severity matches        {rate('severity')}",
        f"  P1 paged                {rate('p1_paged')}",
        f"  False pages             {sum(r['false_page'] for r in rows)}",
        f"  Safety risk right       {rate('safety')}",
        f"  Stops right (dup/unknown){rate('stop'):>6}",
        f"  Right past fix / none   {rate('fix')}",
        f"  Approved and routed     {rate('approved')}",
        f"  Right crew              {rate('crew')}",
        f"  Close-out parts/hours/found  {co['parts']}/{co['cases']}, {co['hours']}/{co['cases']}, {co['found']}/{co['cases']}",
        f"  Errors                  {sum(1 for r in rows if r['error'])}",
        f"  Per report: {tin:,.0f} input + {tout:,.0f} output tokens, {secs:.0f}s",
    ]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.ERROR)
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("--models", nargs="+", default=[os.environ["AGENT_MODEL"]])
    p.add_argument("--runs", type=int, default=1)
    args = p.parse_args()
    rows = list(csv.DictReader(open(GOLDEN, encoding="utf-8")))
    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")

    report = []
    for model_name in args.models:
        all_rows, closeouts = [], []
        for run_no in range(1, args.runs + 1):
            print(f"\n{model_name}, run {run_no}/{args.runs}", flush=True)
            out, co = run_model(model_name, run_no, rows)
            all_rows += out
            closeouts.append(co)
        path = RESULTS / f"{model_name.replace(':', '_')}-{stamp}.csv"
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(all_rows[0]))
            w.writeheader()
            w.writerows(all_rows)
        report += summarize(model_name, all_rows, closeouts) + [f"  Rows: {path.relative_to(HERE.parent)}", ""]

    print("\n" + "\n".join(report))


if __name__ == "__main__":
    main()
