"""The triage workflow as a LangGraph StateGraph (LangChain's "custom workflow"
pattern): code steps and agents are nodes, and the two waits for a person are
interrupts, so a run can pause, be saved by the checkpointer, and resume later
(from a web request, after a restart).

    intake -> classify -> gate                                  (steps 2-3)
      not_found, emergency (paged), plain duplicate -> END
      an emergency pages the supervisor even if intake found a duplicate
    gate -> search -> match check                               (step 4)
      match    -> draft, from the past fix (a safety risk carries its controls)
      no match -> options (3, unverified) -> engineer (interrupt: pick one,
                  or write their own plan) -> draft
    draft -> review (interrupt: supervisor approve / reject) -> ...   (step 5)
      approve -> saved, routed to the crew
      reject  -> the draft agent always redrafts with the supervisor's note,
                 then the supervisor reviews again
      2nd reject in a round, or no new draft after a reject -> back to
                 options: 3 new options written with the supervisor's notes
                 -> engineer picks -> fresh draft -> review (a new round).
                 After ENGINEER_ROUNDS trips back, no more options: the
                 engineer writes the plan. A reject never closes a run.
      out-of-stock parts still go to the supervisor, flagged; approving
                 saves the order and a planner orders the parts.

The draft agent keeps its own thread ("<run thread>:draft") with its
HumanInTheLoopMiddleware pause; the review node turns that pause into the
graph's interrupt, so code (not the agent) counts rejections.

State holds plain JSON (model_dump) plus LangChain messages, so the
checkpointer can save it and an API can return it as is.

    start_report / resume_report / get_run   the API calls these
    run_report                               evals: drives a run to the end,
                                             with functions standing in for people
"""

import json
import operator
import uuid
from contextlib import closing
from dataclasses import asdict, dataclass, field
from typing import Annotated, Any, Literal, TypedDict

from langchain_core.messages import ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from triage import db
from triage.agent import (build_classify_agent, build_draft_agent, build_intake_agent,
                          build_options_agent, build_search_agent, classify_message, draft_message,
                          options_message, report_message)
from triage.models import EngineerPlan, Report, Triage, TroubleshootOptions, WorkOrderDraft
from triage.past_fixes import asset_history, closed_orders, search
from triage.rules import (GateResult, IntakeResult, apply_urgent_rule, emergency_check,
                          engineer_review, intake, match_check, page_supervisor, route_and_notify,
                          safety_gate, save_emergency)
from triage.tools import DraftContext

ENGINEER_ROUNDS = 2  # times a twice-rejected draft goes back to new options

REDRAFT = """\
The supervisor rejected your draft and did not save it. Their note:
"{note}"
Change the draft to do what they asked, check parts again if they changed,
and call save_work_order with the revised draft. Do not resend the same draft."""

Outcome = Literal["not_found", "duplicate", "paged", "engineer", "draft",
                  "approved", "rejected", "waiting_parts", "draft_failed"]


@dataclass
class Agents:
    intake: object
    classify: object
    search: object
    options: object
    options_safety: object
    draft: object
    draft_safety: object
    checkpointer: object = None
    graph: object = None  # compiled on first use

    @classmethod
    def build(cls, model=None, checkpointer=None):
        """checkpointer: the SqliteSaver from memory.open_memory() for the app, so a
        paused run survives a restart. The default InMemorySaver suits evals."""
        cp = checkpointer or InMemorySaver()
        return cls(build_intake_agent(model), build_classify_agent(model), build_search_agent(model),
                   build_options_agent(model), build_options_agent(model, safety=True),
                   build_draft_agent(model, cp), build_draft_agent(model, cp, safety=True), cp)


def merge(a: dict, b: dict) -> dict:
    return {**a, **b}


class TriageState(TypedDict, total=False):
    form: dict                     # input: the web form
    report: dict                   # Report, validated
    asset: dict | None
    intake_status: str             # new / duplicate / not_found
    duplicate_of: str | None
    intake_reason: str
    triage: dict | None            # Triage
    gate: dict | None              # GateResult
    outcome: str
    why: str
    page: str | None
    match_wo_id: str | None
    match_score: float | None
    search_hits: list[str]
    safety_controls: list[str]
    options: dict | None           # TroubleshootOptions
    engineer_pick: int | None
    engineer_plan: dict | None     # EngineerPlan, when they wrote their own instead
    engineer_by: str | None        # who picked, from the signed-in user
    basis: str                     # what the draft follows: a past fix or the engineer's option
    source_wo_id: str | None
    pending_draft: dict | None     # WorkOrderDraft waiting for the supervisor
    short_parts: list[str]         # the pending draft's out-of-stock parts, for the supervisor
    drafts: Annotated[list[dict], operator.add]     # every draft the supervisor saw
    decisions: Annotated[list[dict], operator.add]  # one per draft, with the round it was in
    round: int                     # 0, then +1 each time a twice-rejected draft goes back to options
    back_to_options: bool          # review -> options (cleared by the options step)
    back_to_engineer: bool         # review -> engineer, own plan only (cleared by the engineer step)
    wo_id: str | None
    route: dict | None
    agent_messages: Annotated[dict, merge]          # agent name -> its messages, for evals


@dataclass
class RunResult:
    """One run as the evals read it, built from the graph state."""
    outcome: Outcome
    intake: IntakeResult
    triage: Triage | None = None
    gate: GateResult | None = None
    why: str = ""
    page: str | None = None
    match_wo_id: str | None = None
    match_score: float | None = None
    search_hits: list[str] = field(default_factory=list)  # every wo_id the search agent saw
    safety_controls: list[str] = field(default_factory=list)  # required_controls of matched safety rules
    options: TroubleshootOptions | None = None
    drafts: list[WorkOrderDraft] = field(default_factory=list)
    decisions: list[dict] = field(default_factory=list)
    wo_id: str | None = None
    route: dict | None = None
    messages: dict = field(default_factory=dict)

    @classmethod
    def from_state(cls, s: dict) -> "RunResult":
        msgs = s.get("agent_messages", {})
        got = IntakeResult(Report.model_validate(s["report"]), s["intake_status"], s.get("asset"),
                           s.get("duplicate_of"), s.get("intake_reason", ""), msgs.get("intake", []))
        return cls(
            s.get("outcome", "engineer"), got,
            Triage.model_validate(s["triage"]) if s.get("triage") else None,
            GateResult(**s["gate"]) if s.get("gate") else None,
            s.get("why", ""), s.get("page"), s.get("match_wo_id"), s.get("match_score"),
            s.get("search_hits", []), s.get("safety_controls", []),
            TroubleshootOptions.model_validate(s["options"]) if s.get("options") else None,
            [WorkOrderDraft.model_validate(d) for d in s.get("drafts", [])], s.get("decisions", []),
            s.get("wo_id"), s.get("route"), msgs,
        )


def ask(agent, content: str) -> dict:
    return agent.invoke({"messages": [{"role": "user", "content": content}]})


def tool_hits(messages, tools=("search_past_fixes", "get_asset_history")) -> list[str]:
    """wo_ids returned by the search tools, in the order the agent saw them."""
    seen = []
    for m in messages:
        if isinstance(m, ToolMessage) and m.name in tools:
            try:
                rows = json.loads(m.content)
            except (TypeError, ValueError):  # a tool error message, not results
                continue
            for row in rows:
                if row["wo_id"] not in seen:
                    seen.append(row["wo_id"])
    return seen


def rejections(s, before_round: int | None = None) -> list[dict]:
    """The supervisor's rejections so far: the rejected draft's title and source, and the note."""
    drafts, out = s.get("drafts", []), []
    for draft, d in zip(drafts, s.get("decisions", [])):
        if d["type"] == "reject" and (before_round is None or d.get("round", 0) < before_round):
            out.append({"draft": draft.get("title"), "source": draft.get("source"), "note": d.get("message", "")})
    return out


def report_of(s) -> Report:
    return Report.model_validate(s["report"])


def triage_of(s) -> Triage:
    return Triage.model_validate(s["triage"])


def dump(model) -> dict:
    return model.model_dump(mode="json")


# --- Nodes: steps 2-4 ------------------------------------------------------------


def intake_node(s: TriageState, agents) -> dict:
    """Step 2: validate the form, confirm the asset, check for an open duplicate."""
    got = intake(s["form"], agents.intake)
    up = {"report": dump(got.report), "asset": got.asset, "intake_status": got.status,
          "duplicate_of": got.duplicate_of, "intake_reason": got.reason,
          "agent_messages": {"intake": got.messages}}
    if got.status == "not_found":
        up |= {"outcome": "not_found", "why": got.reason}
    return up


def classify_node(s: TriageState, agents) -> dict:
    """Step 3: the classify agent rates it, then the Urgent rule (code)."""
    report = report_of(s)
    result = ask(agents.classify, classify_message(report, s["asset"]))
    triage = apply_urgent_rule(result["structured_response"], report)
    return {"triage": dump(triage), "agent_messages": {"classify": result["messages"]}}


def gate_node(s: TriageState) -> dict:
    """Step 3: safety gate and emergency check (code). A duplicate is still checked:
    an open order on the machine must never silence an emergency."""
    report, triage = report_of(s), triage_of(s)
    gate = safety_gate(report, triage)
    up = {"gate": asdict(gate), "outcome": "engineer", "why": ""}
    if gate.safety_risk:
        emergency, why = emergency_check(report, triage, gate)
        if emergency:
            if triage.severity != "P1":  # the code backstop overruled the model
                triage = triage.model_copy(update={"severity": "P1", "safety_flag": True})
                up["triage"] = dump(triage)
            if s["intake_status"] == "duplicate":
                why += f" (also linked to open {s['duplicate_of']})"
            return up | {"outcome": "paged", "why": why,
                         "page": page_supervisor(report, s["asset"], triage, why)}
    if s["intake_status"] == "duplicate":
        return up | {"outcome": "duplicate", "why": s["intake_reason"]}
    if gate.safety_risk:
        # Safety risk, not an emergency: search like any report, controls go first
        up["safety_controls"] = [r["required_controls"] for r in gate.rules]
    return up


def search_node(s: TriageState, agents) -> dict:
    """Step 4: the search agent picks a past fix, then the match check (code)."""
    report = report_of(s)
    result = ask(agents.search, report_message(report))
    hits = tool_hits(result["messages"])
    wo_id, score, why = match_check(report, result["structured_response"], set(hits))
    up = {"search_hits": hits, "match_score": score, "why": why, "agent_messages": {"search": result["messages"]}}
    if wo_id:
        fix = next(f for f in closed_orders() if f["wo_id"] == wo_id)
        basis = f"Past fix to follow ({wo_id}):\n" + json.dumps(
            {k: fix[k] for k in ("symptom", "root_cause", "fix", "parts", "hours", "crew_id")}, indent=1)
        up |= {"outcome": "draft", "match_wo_id": wo_id, "basis": basis, "source_wo_id": wo_id}
    return up


def propose_options(s: TriageState, agents) -> dict:
    """Step 4, no match: 3 unverified options for an engineer, with history and
    close-but-wrong fixes as context. A safety risk gets the safety skill and controls."""
    report, triage, gate = report_of(s), triage_of(s), s["gate"]
    if gate["safety_risk"]:
        agent, why = agents.options_safety, f"safety risk ({gate['why']}), {s['why']}"
    else:
        agent, why = agents.options, s["why"]
    near = [h for h in search(report.description, report.mill) if h["wo_id"] != s.get("match_wo_id")]
    controls = s.get("safety_controls", [])
    msg = options_message(report, s["asset"], triage, asset_history(report.asset_id), near, controls,
                          rejections(s))
    result = ask(agent, msg)
    options = result["structured_response"]
    engineer_review(report, options, why)
    return {"options": dump(options), "outcome": "engineer", "why": why, "back_to_options": False,
            "agent_messages": {"options": result["messages"]}}


def engineer_node(s: TriageState) -> dict:
    """Wait for the engineer: resume with {"pick": 0-2}, or {"plan": EngineerPlan}
    for their own. With no options left (too many rejects) only a plan works.
    Either way the draft agent writes the order and the supervisor approves it."""
    answer = interrupt({"type": "engineer_pick", "report_id": s["report"]["report_id"],
                        "why": s["why"], "options": s.get("options")})
    pick, by = answer.get("pick"), answer.get("by")
    if answer.get("plan"):
        plan = EngineerPlan.model_validate(answer["plan"])
        basis = ("The engineer's own plan (use source engineer_plan). Keep every one of their steps, in their order; "
                 "add only the safety, test and return-to-service steps it lacks:\n" + plan.model_dump_json(indent=1))
        return {"engineer_pick": None, "engineer_plan": dump(plan), "engineer_by": by, "basis": basis,
                "source_wo_id": "engineer_plan", "back_to_engineer": False}
    option = TroubleshootOptions.model_validate(s["options"]).options[pick]
    basis = "Engineer's chosen option (UNVERIFIED, use source engineer_option):\n" + option.model_dump_json(indent=1)
    return {"engineer_pick": pick, "engineer_plan": None, "engineer_by": by, "basis": basis,
            "source_wo_id": None}


# --- Nodes: step 5 ---------------------------------------------------------------


def draft_setup(s: TriageState, agents, config: RunnableConfig):
    """The draft agent, its own thread, and the facts code sets for it."""
    report, triage = report_of(s), triage_of(s)
    controls = s.get("safety_controls", [])
    safety = bool(controls) or triage.safety_flag
    agent = agents.draft_safety if safety else agents.draft
    ctx = DraftContext(report.report_id, report.asset_id, report.mill, triage.severity, safety,
                       report.submitted_at.isoformat(timespec="minutes"), s.get("source_wo_id"), controls)
    cfg = {"configurable": {"thread_id": draft_thread(config["configurable"]["thread_id"], s.get("round", 0))}}
    return agent, ctx, cfg


def draft_thread(thread_id: str, rnd: int) -> str:
    """Each round drafts on a fresh thread; earlier rounds' notes come in the message."""
    return f"{thread_id}:draft" + (f":{rnd}" if rnd else "")


def draft_node(s: TriageState, agents, config: RunnableConfig) -> dict:
    """Step 5: the draft agent drafts and validates until a draft is ready for review."""
    agent, ctx, cfg = draft_setup(s, agents, config)
    report, triage = report_of(s), triage_of(s)
    with closing(db.connect()) as conn:
        crews = [dict(r) for r in conn.execute("SELECT crew_id, trade FROM crew_map WHERE mill = ?", (report.mill,))]
    msg = draft_message(report, s["asset"], triage, crews, s["basis"], asset_history(report.asset_id),
                        s.get("safety_controls", []), rejections(s, before_round=s.get("round", 0)))
    result = agent.invoke({"messages": [{"role": "user", "content": msg}]}, cfg, context=ctx)
    return after_draft(s, result, agent, cfg, s.get("decisions", []), s.get("drafts", []), ctx)


def review_node(s: TriageState, agents, config: RunnableConfig) -> dict:
    """Wait for the supervisor: resume with {"type": "approve"} or
    {"type": "reject", "message": "..."}. Code, not the agent, decides what a
    rejection does: the 1st in a round always gets a redraft with the note; the
    2nd goes back to 3 new options and the engineer (a new round), up to
    ENGINEER_ROUNDS times, then to the engineer to write the plan."""
    rnd = s.get("round", 0)
    attempt = sum(d.get("round", 0) == rnd for d in s.get("decisions", [])) + 1
    answer = interrupt({"type": "supervisor_review", "report_id": s["report"]["report_id"],
                        "attempt": attempt, "round": rnd, "draft": s["pending_draft"],
                        "short_parts": s.get("short_parts", [])})
    decision = {"type": answer["type"], "message": answer.get("message")} if answer["type"] == "reject" \
        else {"type": answer["type"]}
    agent, ctx, cfg = draft_setup(s, agents, config)
    drafts = s.get("drafts", []) + [s["pending_draft"]]
    record = decision | {"round": rnd} | ({"by": answer["by"]} if answer.get("by") else {})  # who decided
    decisions = s.get("decisions", []) + [record]
    up = {"drafts": [s["pending_draft"]], "decisions": [record], "pending_draft": None}
    note = decision.get("message") or ""
    if decision["type"] == "reject" and attempt >= 2:
        return up | back_to_engineer(s, agent, cfg, f"Supervisor rejected the draft twice ({note})")
    if decision["type"] == "approve":
        ctx.approved_call_id = pending_save_id(agent, cfg)  # the save tool refuses any other call
    result = agent.invoke(Command(resume={"decisions": [decision]}), cfg, context=ctx)
    if decision["type"] == "reject" and "__interrupt__" not in result and not ended(result):
        # The agent stopped without a new draft: send it the note as an instruction to redraft
        result = agent.invoke({"messages": [{"role": "user", "content": REDRAFT.format(note=note)}]},
                              cfg, context=ctx)
        if "__interrupt__" not in result and not ended(result):
            # Still no draft for the supervisor: a person takes it from here, never a silent close
            return up | back_to_engineer(s, agent, cfg, f"The agent could not make a new draft after the "
                                                        f"supervisor's note ({note})")
    return up | after_draft(s, result, agent, cfg, decisions, drafts, ctx)


def back_to_engineer(s, agent, cfg, reason: str) -> dict:
    """A new round: 3 new options with the supervisor's notes, for the engineer.
    After ENGINEER_ROUNDS trips back the AI's options are not helping, so the
    engineer writes the plan."""
    rnd = s.get("round", 0)
    msgs = {"agent_messages": {"draft": agent.get_state(cfg).values.get("messages", [])}, "short_parts": []}
    msgs |= {"outcome": "engineer", "round": rnd + 1, "options": None, "engineer_pick": None, "engineer_plan": None}
    if rnd >= ENGINEER_ROUNDS:
        return msgs | {"back_to_engineer": True, "why": f"{reason}; the engineer writes the plan."}
    return msgs | {"back_to_options": True,
                   "why": f"{reason}, so an engineer gets 3 new options that take the notes into account."}


def pending_save_id(agent, cfg) -> str | None:
    """The tool call id of the save_work_order call paused for the supervisor."""
    msgs = agent.get_state(cfg).values.get("messages", [])
    last = next((m for m in reversed(msgs) if getattr(m, "tool_calls", None)), None)
    return next((c["id"] for c in (last.tool_calls if last else []) if c["name"] == "save_work_order"), None)


def ended(result) -> bool:
    """The draft was saved: nothing left to redraft."""
    return any(str(m.content).startswith("Saved as ") for m in result["messages"] if isinstance(m, ToolMessage))


def after_draft(s, result, agent, cfg, decisions: list[dict], drafts: list[dict], ctx) -> dict:
    """Paused for review -> pending_draft (and its short parts). Otherwise the
    run's end: saved and routed, or no valid draft."""
    from triage.rules import validate_draft

    if "__interrupt__" in result:
        request = result["__interrupt__"][0].value["action_requests"][0]
        draft = WorkOrderDraft.model_validate(request["args"]["draft"])
        return {"pending_draft": dump(draft), "short_parts": validate_draft(draft, ctx)[1]}
    msgs = agent.get_state(cfg).values.get("messages", [])
    up = {"pending_draft": None, "short_parts": [], "agent_messages": {"draft": msgs}}
    tool_out = [str(m.content) for m in result["messages"] if isinstance(m, ToolMessage)]
    saved = [c for c in tool_out if c.startswith("Saved as ")]
    if saved:
        wo_id = saved[-1].split()[2]
        route = route_and_notify(wo_id, drafts[-1]["title"], drafts[-1]["crew_id"], report_of(s))
        why = f"approved as {wo_id}"
        if "PARTS TO ORDER: " in saved[-1]:
            why += "; parts to order: " + saved[-1].split("PARTS TO ORDER: ", 1)[1].split(". A planner")[0]
        return up | {"outcome": "approved", "why": why, "wo_id": wo_id, "route": route}
    return up | {"outcome": "draft_failed", "why": "no valid draft after 3 tries; sent to a person"}


# --- The graph -------------------------------------------------------------------


def build_graph(agents, checkpointer=None):
    """Compile the workflow. Every node is a step from the README's flow."""
    g = StateGraph(TriageState)
    g.add_node("intake", lambda s: intake_node(s, agents))
    g.add_node("classify", lambda s: classify_node(s, agents))
    g.add_node("gate", gate_node)
    g.add_node("search", lambda s: search_node(s, agents))
    g.add_node("options", lambda s: propose_options(s, agents))
    g.add_node("engineer", engineer_node)
    g.add_node("draft", lambda s, config: draft_node(s, agents, config))
    g.add_node("review", lambda s, config: review_node(s, agents, config))

    g.add_edge(START, "intake")
    g.add_conditional_edges("intake", lambda s: END if s["intake_status"] == "not_found" else "classify",
                            ["classify", END])
    g.add_edge("classify", "gate")
    g.add_conditional_edges("gate", lambda s: END if s["outcome"] in ("paged", "duplicate") else "search",
                            ["search", END])
    g.add_conditional_edges("search", lambda s: "draft" if s.get("match_wo_id") else "options",
                            ["draft", "options"])
    g.add_edge("options", "engineer")
    g.add_edge("engineer", "draft")
    g.add_conditional_edges("draft", lambda s: "review" if s.get("pending_draft") else END, ["review", END])
    g.add_conditional_edges(
        "review", lambda s: ("review" if s.get("pending_draft") else "options" if s.get("back_to_options")
                             else "engineer" if s.get("back_to_engineer") else END),
        ["review", "options", "engineer", END])
    return g.compile(checkpointer=checkpointer or getattr(agents, "checkpointer", None) or InMemorySaver(),
                     name="mill_triage")


def graph_of(agents):
    if getattr(agents, "graph", None) is None:
        agents.graph = build_graph(agents)
    return agents.graph


# --- Running it: the app (start / resume / get) and the evals (run_report) -------


def thread(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}}


def get_run(thread_id: str, agents) -> tuple[dict, dict | None]:
    """(state, waiting_for). waiting_for is the open interrupt's value: an
    engineer_pick or a supervisor_review request, or None when the run has ended."""
    snap = graph_of(agents).get_state(thread(thread_id))
    waiting = next((i.value for i in snap.interrupts), None)
    return snap.values, waiting


def send_emergency(thread_id: str, instructions: str, by: str, agents) -> tuple[dict, None]:
    """A supervisor turns a paged emergency into a P1 work order for the crew.
    No agent takes part: the run already ended at the page. Once per report."""
    s, _ = get_run(thread_id, agents)
    if s.get("outcome") != "paged":
        raise ValueError("only a paged emergency can be sent to the crew this way")
    if s.get("wo_id"):
        raise ValueError(f"already sent to the crew as {s['wo_id']}")
    report = report_of(s)
    controls = [r["required_controls"] for r in s["gate"]["rules"]]
    wo_id = save_emergency(report, s["asset"], controls, instructions, by)
    route = route_and_notify(wo_id, f"EMERGENCY: {s['asset']['name']}", s["asset"]["default_crew_id"], report)
    # as_node="gate": the outcome is still "paged", so the run stays ended
    graph_of(agents).update_state(thread(thread_id), {"wo_id": wo_id, "route": route}, as_node="gate")
    return get_run(thread_id, agents)


def start_report(data: dict, agents, thread_id: str | None = None,
                 stop_before_draft: bool = False) -> tuple[str, dict, dict | None]:
    """Run a new report until it ends or waits for a person. Each run gets a fresh
    thread, so a resubmitted report_id never picks up an old run's state.

    Raises pydantic.ValidationError if the form is invalid.
    """
    thread_id = thread_id or f"{data.get('report_id') or 'report'}:{uuid.uuid4().hex[:8]}"
    graph_of(agents).invoke({"form": data}, thread(thread_id),
                            interrupt_before=["draft"] if stop_before_draft else None)
    return (thread_id, *get_run(thread_id, agents))


def resume_report(thread_id: str, answer: dict, agents) -> tuple[dict, dict | None]:
    """Answer the open interrupt and run on: {"pick": n} or {"plan": ...} for the engineer,
    {"type": "approve"} or {"type": "reject", "message": ...} for the supervisor."""
    graph_of(agents).invoke(Command(resume=answer), thread(thread_id))
    return get_run(thread_id, agents)


def run_report(data: dict, agents, supervisor=None, engineer=None) -> RunResult:
    """Evals: drive one report to the end, with functions standing in for people.

    supervisor(run, draft) -> decision dict; engineer(run) -> option index, or None to
    stop there. The run also stops when only a person's own plan can continue it.
    Without a supervisor the run stops before drafting ("draft" or "engineer").
    """
    thread_id, state, waiting = start_report(data, agents, stop_before_draft=supervisor is None)
    while waiting:
        run = RunResult.from_state(state)
        if waiting["type"] == "engineer_pick":
            if engineer is None or supervisor is None or not waiting.get("options"):
                break
            answer = {"pick": engineer(run)}
            if answer["pick"] is None:
                break
        else:
            answer = supervisor(run, WorkOrderDraft.model_validate(waiting["draft"]))
        state, waiting = resume_report(thread_id, answer, agents)
    return RunResult.from_state(state)
