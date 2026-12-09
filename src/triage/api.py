"""FastAPI backend for the web app.

    uv run uvicorn triage.api:app --reload        # http://localhost:8000/docs

Agent runs take 10-30 s, so a POST queues the work and returns at once; the
frontend polls GET /api/runs/{thread_id}. One worker thread runs jobs in
order: the agents share one SQLite database and one vector store, and it
keeps API spend to one report at a time.

Demo guards (env): DEMO_PASSCODE (asked for at sign-in; unset = open; see
auth.py for the roles and what each may do), DEMO_DAILY_RUNS (new reports per day, default 50). APP_DATA_DIR holds
the app's mill.sqlite and memory.sqlite (default: the Railway volume's mount
path if there is one, else data/app), so evals never touch the app's data.
REQUIRE_DEMO_PASSCODE=1 (set in the Dockerfile) refuses to start without a
passcode, so a public deploy can't spend API credits for anyone who finds it.

When web/dist exists (npm run build, or the Docker image), the same app also
serves the React frontend, so production is one service on one origin.
"""

import csv
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from triage import db, past_fixes, pipeline, runs
from triage.auth import ROLES, Role, User, check_passcode, current_user, make_token, require
from triage.models import Mill, Report

ROOT = Path(__file__).resolve().parents[2]
WEB_DIST = ROOT / "web" / "dist"
RESULTS_DIR = ROOT / "evals" / "results"


@dataclass
class Services:
    agents: object
    checkpointer: object
    executor: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(max_workers=1))
    closeout_agent: object = None

    def wait_idle(self) -> None:
        """Block until every queued job has run (tests)."""
        self.executor.submit(lambda: None).result()


def default_services() -> Services:
    """Real agents on AGENT_MODEL, the app's own data files, and the past-fix store."""
    from triage.memory import open_memory

    load_dotenv()
    if os.environ.get("REQUIRE_DEMO_PASSCODE") == "1" and not os.environ.get("DEMO_PASSCODE"):
        raise RuntimeError("Set DEMO_PASSCODE: this deploy runs paid models and must not be open")
    data_dir = Path(os.environ.get("APP_DATA_DIR") or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
                    or ROOT / "data" / "app")
    data_dir.mkdir(parents=True, exist_ok=True)
    db.DB_PATH = data_dir / "mill.sqlite"
    if not db.DB_PATH.exists():
        db.build()
    past_fixes.build_store()
    checkpointer, _ = open_memory(data_dir / "memory.sqlite")
    return Services(pipeline.Agents.build(checkpointer=checkpointer), checkpointer)


# --- Request bodies -----------------------------------------------------------------


class ReportIn(BaseModel):
    """The New report form. Code sets report_id and submitted_at; the reporter
    defaults to the signed-in user."""
    reporter: str | None = Field(None, min_length=1, max_length=80)
    mill: Mill
    asset_id: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1, max_length=2000)
    area: str | None = None
    reporter_says_urgent: bool = False
    photo_url: str | None = None


class EngineerPick(BaseModel):
    pick: int | None = Field(ge=0, le=2, description="Option 0-2, or null to write their own plan")


class Decision(BaseModel):
    type: Literal["approve", "reject"]
    message: str | None = Field(None, max_length=1000)


class CloseoutIn(BaseModel):
    notes: str = Field(min_length=1, max_length=4000)


class LoginIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    role: Role
    passcode: str | None = None


# --- The app -------------------------------------------------------------------------

def create_app(setup=default_services) -> FastAPI:
    """setup() builds the Services at startup; tests pass one with fake agents."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.services = setup()
        yield
        app.state.services.executor.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Mill Triage API", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=os.environ.get(
        "FRONTEND_ORIGINS", "http://localhost:5173").split(","), allow_methods=["*"], allow_headers=["*"])

    @app.get("/api/health")
    def health():
        return {"ok": True, "model": os.environ.get("AGENT_MODEL"),
                "passcode_required": bool(os.environ.get("DEMO_PASSCODE")), "roles": ROLES}

    @app.post("/api/login")
    def login(body: LoginIn):
        """Demo sign-in: the passcode, a name and a role -> a signed session token."""
        check_passcode(body.passcode)
        user = User(body.name.strip(), body.role)
        return {"token": make_token(user), "user": user.public()}

    api = APIRouter(prefix="/api", dependencies=[Depends(current_user)])

    @api.get("/me")
    def me(user: User = Depends(current_user)):
        return user.public()

    def svc() -> Services:
        return app.state.services

    # Jobs: each runs on the one worker thread and leaves the runs table up to date.
    def job(thread_id: str, work) -> None:
        runs.set_status(thread_id, "running")
        try:
            state, waiting = work()
        except Exception as e:  # shown on the run page; the run can be retried as a new report
            runs.set_status(thread_id, "error", f"{type(e).__name__}: {e}"[:500])
            return
        runs.update(thread_id, state, waiting)

    def view(thread_id: str) -> dict:
        row = runs.get(thread_id)
        if row is None:
            raise HTTPException(404, f"No run {thread_id}")
        state, waiting = pipeline.get_run(thread_id, svc().agents)
        out = runs.run_view(thread_id, state, waiting, row)
        if waiting and waiting["type"] == "supervisor_review":  # the draft agent's work so far
            agent, _, cfg = pipeline.draft_setup(state, svc().agents, pipeline.thread(thread_id))
            msgs = agent.get_state(cfg).values.get("messages", [])
            out["trace"]["draft"] = runs.trace(msgs)
        return out

    def waiting_for(thread_id: str, kind: str) -> None:
        row = runs.get(thread_id)
        if row is None:
            raise HTTPException(404, f"No run {thread_id}")
        if row["status"] != "waiting" or row["waiting_for"] != kind:
            raise HTTPException(409, f"Run {thread_id} is not waiting for {kind} (status {row['status']})")

    # Reports and runs
    @api.post("/reports", status_code=202)
    def submit_report(body: ReportIn, user: User = Depends(require("submit_report"))):
        limit = int(os.environ.get("DEMO_DAILY_RUNS", "50"))
        if runs.started_today() >= limit:
            raise HTTPException(429, f"Demo limit of {limit} reports a day reached")
        from triage.tools import get_asset

        asset = get_asset(body.asset_id)
        form = body.model_dump() | {
            "reporter": body.reporter or user.name,
            "report_id": runs.next_report_id(),
            "submitted_at": datetime.now().isoformat(timespec="seconds"),
            "area": body.area or (asset["area"] if asset else "Unknown"),
        }
        try:
            Report.model_validate(form)
        except ValidationError as e:
            raise HTTPException(422, e.errors(include_url=False)) from e
        thread_id = f"{form['report_id']}:{secrets.token_hex(4)}"
        runs.create(thread_id, form)
        svc().executor.submit(job, thread_id, lambda: pipeline.start_report(form, svc().agents, thread_id)[1:])
        return runs.get(thread_id)

    @api.get("/runs")
    def list_runs():
        return runs.list_runs()

    @api.get("/runs/{thread_id}")
    def get_run(thread_id: str):
        return view(thread_id)

    @api.post("/runs/{thread_id}/engineer", status_code=202)
    def engineer_pick(thread_id: str, body: EngineerPick, user: User = Depends(require("engineer_pick"))):
        waiting_for(thread_id, "engineer_pick")
        runs.set_status(thread_id, "queued")
        answer = body.model_dump() | {"by": f"{user.name} ({ROLES[user.role]})"}
        svc().executor.submit(job, thread_id, lambda: pipeline.resume_report(thread_id, answer, svc().agents))
        return runs.get(thread_id)

    @api.post("/runs/{thread_id}/review", status_code=202)
    def supervisor_review(thread_id: str, body: Decision, user: User = Depends(require("review"))):
        waiting_for(thread_id, "supervisor_review")
        if body.type == "reject" and not (body.message or "").strip():
            raise HTTPException(422, "A rejection needs a note for the agent")
        runs.set_status(thread_id, "queued")
        answer = body.model_dump(exclude_none=True) | {"by": f"{user.name} ({ROLES[user.role]})"}
        svc().executor.submit(job, thread_id, lambda: pipeline.resume_report(thread_id, answer, svc().agents))
        return runs.get(thread_id)

    # Mill data
    @api.get("/assets")
    def assets(mill: Mill | None = None):
        with closing(db.connect()) as conn:
            rows = conn.execute(
                """SELECT asset_id, mill, area, name, criticality, crew_id FROM assets
                   WHERE ? IS NULL OR mill = ? ORDER BY mill, area, name""", (mill, mill)).fetchall()
        return [dict(r) for r in rows]

    @api.get("/work-orders")
    def work_orders(status: Literal["open", "closed", "all"] = "open"):
        where = {"open": "w.status != 'closed'", "closed": "w.status = 'closed'", "all": "1"}[status]
        with closing(db.connect()) as conn:
            rows = conn.execute(
                f"""SELECT w.wo_id, w.asset_id, a.name AS asset_name, a.mill, w.status, w.priority,
                           w.safety_flag, w.symptom, w.crew_id, w.reported_at, w.closed_at
                    FROM work_orders w JOIN assets a USING (asset_id) WHERE {where}
                    ORDER BY w.reported_at DESC""").fetchall()
        return [dict(r) | {"safety_flag": bool(r["safety_flag"])} for r in rows]

    @api.post("/work-orders/{wo_id}/close")
    def close_work_order(wo_id: str, body: CloseoutIn, user: User = Depends(require("close_work_order"))):
        """Crew notes -> past fix. Runs on the worker (waits for it), so it never
        overlaps a report run."""
        from triage.closeout import build_closeout_agent, close_out

        def work():
            s = svc()
            s.closeout_agent = s.closeout_agent or build_closeout_agent()
            return close_out(wo_id, body.notes, s.closeout_agent)

        try:
            fix = svc().executor.submit(work).result()
        except ValueError as e:  # unknown or already closed order, or parts still invalid
            raise HTTPException(409, str(e)) from e
        return fix.model_dump(mode="json")

    @api.get("/past-fixes")
    def search_past_fixes(q: str | None = Query(None, max_length=500), mill: Mill | None = None):
        if q:
            return past_fixes.search(q, mill, k=10)
        return [f for f in past_fixes.closed_orders() if mill is None or f["mill"] == mill]

    @api.get("/scorecard")
    def scorecard(user: User = Depends(require("scorecard"))):
        return load_scorecard()

    @api.post("/demo/reset")
    def reset_demo(user: User = Depends(require("reset_demo"))):
        """Back to the seed data: rebuild the mill database and past-fix store,
        and delete every run's saved threads."""
        def work():
            for thread_id in runs.thread_ids():
                svc().checkpointer.delete_thread(thread_id)
                for rnd in range(pipeline.ENGINEER_ROUNDS + 1):
                    svc().checkpointer.delete_thread(pipeline.draft_thread(thread_id, rnd))
            db.build()
            past_fixes.build_store()
        svc().executor.submit(work).result()
        return {"ok": True}

    app.include_router(api)
    serve_frontend(app, Path(os.environ.get("WEB_DIST", WEB_DIST)))
    return app


def serve_frontend(app: FastAPI, dist: Path) -> None:
    """The built React app: real files as they are, any other path gets index.html
    so React Router can draw the page. Unknown /api paths stay 404s."""
    if not (dist / "index.html").is_file():
        return
    root = dist.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "Not found")
        file = (root / path).resolve()
        if path and file.is_file() and file.is_relative_to(root):
            hashed = file.parent.name == "assets"  # Vite puts a content hash in these names
            return FileResponse(file, headers={"Cache-Control": "public, max-age=31536000, immutable"} if hashed else None)
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})


CHECKS = ["severity", "p1_paged", "safety", "stop", "fix", "crew", "approved"]


def load_scorecard() -> list[dict]:
    """The newest results file per model in evals/results, summed the way run_evals.py prints it."""
    latest: dict[str, Path] = {}
    for path in sorted(RESULTS_DIR.glob("*.csv")):  # names end in a timestamp, so later wins
        latest[path.stem.rsplit("-", 2)[0]] = path
    cards = []
    for path in latest.values():
        rows = list(csv.DictReader(open(path, encoding="utf-8")))
        if not rows:
            continue
        checks = {}
        for key in CHECKS:
            vals = [int(r[key]) for r in rows if r.get(key, "") != ""]
            checks[key] = {"passed": sum(vals), "total": len(vals)}
        misses: dict[tuple, int] = {}
        for r in rows:
            for key in CHECKS:
                if r.get(key) == "0":
                    misses[(r["report_id"], key)] = misses.get((r["report_id"], key), 0) + 1
        n = len(rows)
        cards.append({
            "model": rows[0]["model"], "file": path.name, "runs": len({r["run"] for r in rows}), "reports": n,
            "checks": checks, "false_pages": sum(int(r["false_page"] or 0) for r in rows),
            "errors": sum(1 for r in rows if r["error"]),
            "input_tokens": round(sum(int(r["input_tokens"]) for r in rows) / n),
            "output_tokens": round(sum(int(r["output_tokens"]) for r in rows) / n),
            "seconds": round(sum(float(r["seconds"]) for r in rows) / n, 1),
            "misses": [{"report_id": rid, "check": key, "count": c}
                       for (rid, key), c in sorted(misses.items(), key=lambda x: -x[1])],
        })
    return cards


app = create_app()
