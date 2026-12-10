"""The FastAPI backend, offline: fake agents (as in test_graph.py), a temp
database, and the worker drained after each request."""

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

import triage.pipeline as pipeline
from test_graph import Stub, agents as fake_agents, save_call
from triage import db, past_fixes
from triage.api import Services, create_app
from triage.memory import open_memory
from triage.models import CloseoutSummary, Triage

FORM = dict(reporter="Test (A shift)", mill="sawmill", asset_id="SM-HYD-01",
            description="Central hydraulic pump whining louder than normal.")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "mill.sqlite")
    monkeypatch.setattr(pipeline, "search", lambda *a, **k: [])
    monkeypatch.setattr(past_fixes, "_store", None)
    monkeypatch.delenv("DEMO_PASSCODE", raising=False)
    db.build()
    cp, _ = open_memory(tmp_path / "memory.sqlite")
    replies = [save_call(1), save_call(2, title="Hydraulic pump whine, redraft"), AIMessage("Saved.")]
    services = Services(fake_agents(cp, replies), cp)
    with TestClient(create_app(lambda: services)) as c:
        c.services = services
        c.headers.update(sign_in(c, "admin", "Dev"))  # admin may do everything; role tests sign in again
        yield c


def sign_in(client, role, name="Pat", passcode=None):
    r = client.post("/api/login", json={"name": name, "role": role, "passcode": passcode})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def post(client, url, body):
    r = client.post(url, json=body)
    client.services.wait_idle()
    return r


def test_report_to_approved_order(client):
    r = post(client, "/api/reports", FORM)
    assert r.status_code == 202 and r.json()["report_id"] == "R-0001"
    tid = r.json()["thread_id"]

    run = client.get(f"/api/runs/{tid}").json()
    assert run["status"] == "waiting" and run["waiting_for"] == "engineer_pick"
    assert len(run["waiting"]["options"]["options"]) == 3
    assert [s["state"] for s in run["steps"] if s["key"] == "engineer"] == ["waiting"]
    assert "agent_messages" not in run["state"]

    # The wrong person's answer is refused
    assert client.post(f"/api/runs/{tid}/review", json={"type": "approve"}).status_code == 409

    post(client, f"/api/runs/{tid}/engineer", {"pick": 1})
    run = client.get(f"/api/runs/{tid}").json()
    assert run["waiting_for"] == "supervisor_review" and run["waiting"]["attempt"] == 1
    assert any(t["kind"] == "tool_call" and t["name"] == "save_work_order" for t in run["trace"]["draft"])

    assert client.post(f"/api/runs/{tid}/review", json={"type": "reject"}).status_code == 422  # needs a note
    post(client, f"/api/runs/{tid}/review", {"type": "reject", "message": "Add the strainer"})
    run = client.get(f"/api/runs/{tid}").json()
    assert run["waiting_for"] == "supervisor_review" and run["attempt"] == 2

    post(client, f"/api/runs/{tid}/review", {"type": "approve"})
    run = client.get(f"/api/runs/{tid}").json()
    assert run["status"] == "done" and run["outcome"] == "approved" and run["wo_id"]
    assert run["crew_id"] == "SM-MW" and run["state"]["route"]["channel"] == "#sm-millwrights"

    queue = client.get("/api/runs").json()
    assert queue[0]["thread_id"] == tid and queue[0]["outcome"] == "approved"
    open_ids = [w["wo_id"] for w in client.get("/api/work-orders").json()]
    assert run["wo_id"] in open_ids


def test_unknown_asset_stops(client):
    tid = post(client, "/api/reports", FORM | {"asset_id": "SM-XYZ-99"}).json()["thread_id"]
    run = client.get(f"/api/runs/{tid}").json()
    assert run["status"] == "done" and run["outcome"] == "not_found"


def test_bad_form_is_rejected(client):
    assert client.post("/api/reports", json=FORM | {"mill": "steel"}).status_code == 422
    assert client.post("/api/reports", json=FORM | {"description": ""}).status_code == 422


def test_sign_in_and_daily_limit(client, monkeypatch):
    monkeypatch.setenv("DEMO_PASSCODE", "mill")
    assert client.get("/api/health").json()["passcode_required"] is True
    assert client.get("/api/runs", headers={"Authorization": ""}).status_code == 401  # not signed in
    assert client.get("/api/runs", headers={"Authorization": "Bearer forged.token"}).status_code == 401
    bad = client.post("/api/login", json={"name": "Pat", "role": "supervisor", "passcode": "nope"})
    assert bad.status_code == 401
    # The passcode signs the token, so a new passcode signs everyone out
    headers = sign_in(client, "supervisor", passcode="mill")
    me = client.get("/api/me", headers=headers).json()
    assert me["role"] == "supervisor" and "review" in me["can"] and "engineer_pick" not in me["can"]
    monkeypatch.setenv("DEMO_DAILY_RUNS", "0")
    assert client.post("/api/reports", json=FORM, headers=headers).status_code == 429


def test_each_role_can_only_do_its_job(client):
    """Permissions are enforced by the API, not only hidden in the UI."""
    as_ = {role: sign_in(client, role, name) for role, name in
           [("operator", "Olu"), ("crew", "Cam"), ("engineer", "Eli"), ("supervisor", "Sam")]}
    r = client.post("/api/reports", json={k: v for k, v in FORM.items() if k != "reporter"}, headers=as_["operator"])
    client.services.wait_idle()
    tid = r.json()["thread_id"]
    assert client.get(f"/api/runs/{tid}").json()["state"]["report"]["reporter"] == "Olu"  # from the sign-in

    for role in ("operator", "crew", "supervisor"):
        assert client.post(f"/api/runs/{tid}/engineer", json={"pick": 0}, headers=as_[role]).status_code == 403
    assert client.post(f"/api/runs/{tid}/engineer", json={"pick": 0}, headers=as_["engineer"]).status_code == 202
    client.services.wait_idle()
    for role in ("operator", "crew", "engineer"):
        assert client.post(f"/api/runs/{tid}/review", json={"type": "approve"}, headers=as_[role]).status_code == 403
    assert client.post(f"/api/runs/{tid}/review", json={"type": "approve"}, headers=as_["supervisor"]).status_code == 202
    client.services.wait_idle()
    state = client.get(f"/api/runs/{tid}").json()["state"]
    assert state["engineer_by"] == "Eli (Engineer)" and state["decisions"][-1]["by"] == "Sam (Supervisor)"

    assert client.post("/api/demo/reset", headers=as_["supervisor"]).status_code == 403
    assert client.get("/api/scorecard", headers=as_["operator"]).status_code == 403
    assert client.post("/api/work-orders/WO-1045/close", json={"notes": "x"}, headers=as_["engineer"]).status_code == 403


def test_close_out_and_reset(client):
    client.services.closeout_agent = Stub(CloseoutSummary(
        symptom="Blower running hot", root_cause="Plugged inlet filter", fix="Cleaned filter", parts=[], hours=1.5))
    r = client.post("/api/work-orders/WO-1045/close", json={"notes": "Cleaned the filter, 1.5 hrs."})
    assert r.status_code == 200 and r.json()["wo_id"] == "WO-1045"
    assert client.post("/api/work-orders/WO-1045/close", json={"notes": "again"}).status_code == 409
    newest = client.get("/api/work-orders?status=closed").json()[0]  # the closed list shows the summary
    assert newest["wo_id"] == "WO-1045" and newest["fix"] and newest["closed_by"]

    post(client, "/api/reports", FORM)
    assert client.post("/api/demo/reset").json() == {"ok": True}
    assert client.get("/api/runs").json() == []
    assert "WO-1045" in [w["wo_id"] for w in client.get("/api/work-orders").json()]  # open again


def test_scorecard_reads_results(client):
    cards = client.get("/api/scorecard").json()
    codex = next(c for c in cards if "codex" in c["model"])
    assert codex["checks"]["fix"]["total"] > 0 and codex["runs"] >= 1


def test_serves_frontend(tmp_path, monkeypatch):
    """The built React app: files as they are, page routes get index.html, /api stays the API."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<div id=root></div>")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("no")
    monkeypatch.setenv("WEB_DIST", str(dist))
    monkeypatch.delenv("DEMO_PASSCODE", raising=False)
    with TestClient(create_app(lambda: Services(None, None))) as c:
        page = c.get("/runs/R-0001:abc")
        assert page.status_code == 200 and "root" in page.text and page.headers["cache-control"] == "no-cache"
        js = c.get("/assets/index-abc123.js")
        assert js.text == "console.log(1)" and "immutable" in js.headers["cache-control"]
        assert c.get("/api/nope").status_code == 404
        assert c.get("/api/health").json()["ok"]
        assert "no" != c.get("/..%2Fsecret.txt").text


def test_deploy_needs_passcode(monkeypatch):
    from triage.api import default_services

    monkeypatch.setenv("REQUIRE_DEMO_PASSCODE", "1")
    monkeypatch.delenv("DEMO_PASSCODE", raising=False)
    monkeypatch.setattr("triage.api.load_dotenv", lambda: None)
    with pytest.raises(RuntimeError, match="DEMO_PASSCODE"):
        default_services()


def test_working_run_leaves_the_approval_count(client):
    """While the agent redrafts, the run is not waiting for approval; it comes back when the redraft pauses."""
    from triage import runs

    tid = post(client, "/api/reports", FORM).json()["thread_id"]
    post(client, f"/api/runs/{tid}/engineer", {"pick": 0})
    assert runs.get(tid)["waiting_for"] == "supervisor_review"
    post(client, f"/api/runs/{tid}/review", {"type": "reject", "message": "Add the strainer"})
    row = runs.get(tid)  # the redraft is back in the approval list
    assert row["status"] == "waiting" and row["waiting_for"] == "supervisor_review" and row["attempt"] == 2
    runs.set_status(tid, "running")  # what the worker does while the agent redrafts
    assert runs.get(tid)["waiting_for"] is None


def test_passcode_forgives_spaces_and_quotes(monkeypatch):
    from fastapi import HTTPException
    from triage.auth import check_passcode

    for stored in ['mill-2026', ' mill-2026\n', '"mill-2026"', "'mill-2026'"]:
        monkeypatch.setenv("DEMO_PASSCODE", stored)
        check_passcode("mill-2026")
        check_passcode(" mill-2026 ")
    monkeypatch.setenv("DEMO_PASSCODE", "café")
    check_passcode("café")  # non-ASCII must not crash
    with pytest.raises(HTTPException):
        check_passcode("cafe")
    with pytest.raises(HTTPException):
        check_passcode(None)


def test_work_order_detail_and_priced_close_out(client):
    # A new order saved by the pipeline keeps its plan and links back to its report
    tid = post(client, "/api/reports", FORM).json()["thread_id"]
    post(client, f"/api/runs/{tid}/engineer", {"pick": 1})
    post(client, f"/api/runs/{tid}/review", {"type": "reject", "message": "Add the strainer"})  # the stub's script
    post(client, f"/api/runs/{tid}/review", {"type": "approve"})
    wo_id = client.get(f"/api/runs/{tid}").json()["wo_id"]
    wo = client.get(f"/api/work-orders/{wo_id}").json()
    assert wo["title"] and wo["plan"]["steps"] and wo["report"]["thread_id"] == tid
    assert wo["crew"]["channel"] == "#sm-millwrights" and wo["closeout"] is None

    assert client.get("/api/work-orders/WO-9999").status_code == 404
    parts = client.get("/api/parts?mill=sawmill").json()
    assert parts and all(p["mill"] == "sawmill" and p["unit_cost"] is not None for p in parts)

    # The crew closes WO-1045 with their own parts, a price override and an extra cost
    client.headers.update(sign_in(client, "crew", "Kim"))
    client.services.closeout_agent = Stub(CloseoutSummary(
        symptom="Blower running hot", root_cause="Worn belts", fix="New belt set", parts=[], hours=1))
    r = client.post("/api/work-orders/WO-1045/close", json={
        "notes": "Replaced the belt set.", "hours": 2,
        "parts": [{"part_id": "PP-BLW-BELT", "qty": 1}, {"part_id": "PP-PT-100", "qty": 2, "unit_cost": 100}],
        "other_costs": [{"description": "Belt tension gauge rental", "amount": 40}]})
    assert r.status_code == 200, r.text
    wo = client.get("/api/work-orders/WO-1045").json()
    assert wo["status"] == "closed" and wo["closeout"]["closed_by"] == "Kim (Maintenance crew)"
    assert wo["closeout"]["hours"] == 2
    assert wo["costs"] == {"parts": 410.0, "other": 40.0, "total": 450.0, "missing_prices": 0}

    bad = client.post("/api/work-orders/WO-1044/close", json={"notes": "x", "parts": [{"part_id": "SM-HYD-PMP", "qty": 1}]})
    assert bad.status_code == 409 and "other mill" in bad.json()["detail"]


def test_paged_p1_goes_to_the_crew_and_closes(client):
    client.services.agents.classify = Stub(Triage(
        severity="P1", safety_flag=True, category="hydraulic", reason="oil hit someone", confidence="high"))
    tid = post(client, "/api/reports", FORM).json()["thread_id"]
    run = client.get(f"/api/runs/{tid}").json()
    assert run["outcome"] == "paged" and run["wo_id"] is None
    url, body = f"/api/runs/{tid}/emergency-order", {"instructions": "Isolate the unit\nReplace the burst hose"}

    client.headers.update(sign_in(client, "crew", "Kim"))
    assert client.post(url, json=body).status_code == 403  # only a supervisor sends it
    client.headers.update(sign_in(client, "supervisor", "Sam"))
    sent = client.post(url, json=body)
    assert sent.status_code == 200, sent.text
    assert sent.json()["outcome"] == "paged" and sent.json()["wo_status"] == "approved"
    assert client.post(url, json=body).status_code == 409  # once

    wo_id = sent.json()["wo_id"]
    run = client.get(f"/api/runs/{tid}").json()
    assert run["status"] == "done" and run["waiting"] is None and run["state"]["route"]["wo_id"] == wo_id
    wo = client.get(f"/api/work-orders/{wo_id}").json()
    assert wo["priority"] == "P1" and wo["report"]["thread_id"] == tid
    assert wo["plan"]["steps"][-2:] == ["Isolate the unit", "Replace the burst hose"]
    assert wo["plan"]["sent_by"] == "Sam (Supervisor)"

    # The supervisor can close it too, without notes
    client.services.closeout_agent = Stub(CloseoutSummary(
        symptom="Burst hose", root_cause="Not recorded", fix="Replaced the hose", parts=[], hours=1))
    close = f"/api/work-orders/{wo_id}/close"
    assert client.post(close, json={}).status_code == 422
    assert client.post(close, json={"plan_finished": True, "hours": 3}).status_code == 200
    assert client.get(f"/api/runs/{tid}").json()["wo_status"] == "closed"
    history = client.get("/api/past-fixes").json()
    assert history[0]["wo_id"] == wo_id and history[0]["hours"] == 3  # newest first


def test_only_a_page_becomes_an_emergency_order(client):
    tid = post(client, "/api/reports", FORM).json()["thread_id"]  # waits for the engineer
    assert client.post(f"/api/runs/{tid}/emergency-order", json={"instructions": "go"}).status_code == 409


def test_engineer_answer_is_an_option_or_a_plan(client):
    tid = post(client, "/api/reports", FORM).json()["thread_id"]
    url = f"/api/runs/{tid}/engineer"
    plan = {"title": "Own plan", "steps": ["Check the strainer"]}
    for bad in ({}, {"pick": None}, {"pick": 1, "plan": plan}, {"plan": plan | {"steps": []}}, {"plan": plan | {"steps": [""]}}):
        assert client.post(url, json=bad).status_code == 422
    client.headers.update(sign_in(client, "engineer", "Eve"))
    assert post(client, url, {"plan": plan}).status_code == 202
    state = client.get(f"/api/runs/{tid}").json()["state"]
    assert state["engineer_plan"]["steps"] == ["Check the strainer"] and state["engineer_by"] == "Eve (Engineer)"
