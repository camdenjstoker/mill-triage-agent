# Mill triage agent

A LangChain agent that triages equipment issue reports from a **pulp and paper mill** and a **sawmill**. It rates severity, finds how the problem was fixed before, drafts a work order for a supervisor to approve, and routes it to the right crew.

It runs on either **Claude (Opus 5.5)** or an **OpenAI Codex model**, switched by one model string in `create_agent`.

Design whiteboard (diagram, tools and skills guide, data shapes, build map): https://claude.ai/artifact/H5LPSVoiewchEMtdmtLEHw

LangChain build plan (step-by-step instructions, docs links, done-when tests): https://claude.ai/artifact/SgehR5gAZAKEv2aM4LYQsH

Built with LangChain v1 `create_agent` (tools, middleware, structured output), joined by a LangGraph `StateGraph` in LangChain's [custom workflow](https://docs.langchain.com/oss/python/langchain/multi-agent/custom-workflow) pattern ([pipeline.py](src/triage/pipeline.py)). Code steps (gates, checks, routing) and agents are nodes; the LLM only does what needs judgment: classify, search, draft, propose. The two waits for a person, the engineer's pick and the supervisor's approval, are graph interrupts, so a run pauses, is saved by the checkpointer, and resumes later from a web request or after a restart.

```mermaid
graph TD
    report([Issue report]) --> intake

    subgraph graph1 [One run: the LangGraph StateGraph in pipeline.py]
        intake((Intake))
        classify((Classify<br/>severity))
        gate{{Safety gate +<br/>emergency check}}
        search((Search past fixes<br/>+ match check))
        options((Propose<br/>3 options))
        engineer[/Engineer picks<br/>or writes a plan/]
        draft((Draft work order<br/>+ validate))
        review[/Supervisor<br/>reviews/]
    end

    intake -.->|unknown asset| unknown([End: not found])
    intake -.-> classify
    classify --> gate
    gate -.->|duplicate| linked([End: linked to open order])
    gate -.->|emergency| page[/Supervisor paged,<br/>writes the P1 order/]
    gate -.->|no emergency| search
    search -.->|good match| draft
    search -.->|no match| options
    options --> engineer
    engineer -->|option or own plan| draft
    draft -.->|valid draft| review
    draft -.->|no valid draft in 3 tries| failed([End: needs a person])
    review -.->|1st reject: agent redrafts with the note| review
    review -.->|2nd reject: 3 new options| options
    review -.->|rejected after 2 rounds of options: write the plan| engineer
    review -.->|approve| route[Save + route to crew]

    page --> route
    route --> crew[/Crew or supervisor<br/>closes it out/]
    crew --> closeout((Summarize<br/>the fix))
    closeout --> pastfixes

    assets[(Asset registry)] --- intake
    openorders[(Open work orders)] --- intake
    rules[(Safety rules)] --- gate
    pastfixes[(Past fixes +<br/>asset history)] --- search
    parts[(Parts inventory)] --- draft
    crews[(Crew map)] --- route
    route --> openorders

    s1>skill: mill_severity] --- classify
    s2>skills: troubleshoot_3_options,<br/>safety_hazards] --- options
    s3>skills: work_order_writer,<br/>safety_hazards] --- draft
    s4>skill: closeout_summary] --- closeout

    classDef agent fill:#E5F4FF,stroke:#006DDD,stroke-width:2px,color:#030710
    classDef code fill:#FDF3FF,stroke:#7E65AE,stroke-width:2px,color:#504B5F
    classDef human fill:#FFF1DB,stroke:#B9651B,stroke-width:2px,color:#4A2A08
    classDef data fill:#E6F4EA,stroke:#2E7D4F,stroke-width:2px,color:#0F3320
    classDef context fill:#FFFDE7,stroke:#A69B2D,stroke-width:2px,color:#403C10
    classDef trigger fill:#F6FFDB,stroke:#6E8900,stroke-width:2px,color:#2E3900
    class intake,classify,search,options,draft,closeout agent
    class gate,route code
    class engineer,review,page,crew human
    class assets,openorders,rules,pastfixes,parts,crews data
    class s1,s2,s3,s4 context
    class report,unknown,linked,failed trigger
    style graph1 fill:transparent,stroke:#8A8A8A
```

| Shape | Kind | What it means here |
| --- | --- | --- |
| Circle, blue | **Agent** | An LLM call (`create_agent`). "+ check" means code checks the answer inside the same node |
| Hexagon or box, purple | **Code** | Plain Python rules: no LLM decides |
| Slanted box, orange | **Human** | A person acts. `engineer` and `review` pause the run (graph interrupts); the page and the close-out happen in the web app |
| Cylinder, green | **Knowledge** | Data the step reads (solid line) or writes (arrow) |
| Flag, yellow | **Context** | A skill file that code puts in that agent's prompt, only at that step |
| Rounded, lime | **Start / end** | Where a run starts or stops |

A solid arrow always happens; a dashed arrow happens only if its label is true. The box is one run of the graph; an approved order is saved and routed as the review step finishes. The crew's work and the close-out come later, outside the run, and they close the loop: each closed order becomes knowledge for the next search. `tests/test_graph.py` compares this diagram's arrows with the compiled graph, so the two can't drift apart.

`engineer` and `review` are the interrupts. The draft agent keeps its own thread with `HumanInTheLoopMiddleware`; the review node turns that pause into the graph's interrupt, so code, not the agent, decides what a rejection does: the 1st in a round always gets a redraft with the supervisor's note (if the agent stops without one, code sends the note back as an instruction); the 2nd sends the run back to 3 new options, written with every note so far, for the engineer to pick from, and a fresh draft goes to the supervisor. After 2 trips back there are no more AI options: the same run waits for the engineer to write the plan. An engineer can also write their own plan instead of picking an option. Either way the draft agent keeps their steps, adds lockout, parts and crew, and the supervisor still approves it.

## How it works

1. **Intake** (code): validate the web form, look up the asset, check for an open duplicate.
2. **Classify severity** (LLM + `mill_severity` skill): P1–P4 plus a separate safety flag. A ticked "Urgent" box rules out P4.
3. **Safety gate** (code): safety risk → **Emergency?** check. A true emergency pages the on-call supervisor and stops; the supervisor then writes the crew's instructions and sends it as a P1 work order. Other safety risks continue to the search with their required safety controls attached: a known fix is drafted with the controls first, and no match goes to *Propose 3 options* with the safety skill.
4. **Search past fixes** (LLM + `search_past_fixes`, `get_asset_history`).
5. **Good match?** (code): match → *Draft work order*. No match → *Propose 3 options* (marked unverified) → the engineer picks one or writes their own plan.
6. **Draft work order** (LLM + `work_order_writer`, `safety_hazards`, `check_parts_inventory`).
7. **Validate draft** (code): Pydantic schema, crew and parts at the right mill; the agent gets the errors and retries, up to 3 tries. The approval pause only fires for a draft that passes, so a broken draft never reaches the supervisor. A draft that is only short on stock still goes to the supervisor, flagged, and approving it tells a planner to order the parts.
8. **Supervisor approves** (human in the loop). A rejection sends the reason back to Draft for a redraft; a 2nd rejection goes back to 3 new options and the engineer, then to a fresh draft.
9. **Route to crew** (code, crew map) → CMMS queue + company channel. The crew follows the kind of work, not the asset's default crew (a hot motor on a millwright asset goes to electrical), so the LLM picks `crew_id` in the draft and code checks that the crew is in the asset's mill.
10. **Close-out**: the crew (or a supervisor) logs what worked, or just confirms the plan was finished. An LLM summarizes it, and it becomes a new past fix.

## Agent tools

| Tool | What it does |
| --- | --- |
| `lookup_asset` | Asset record: mill, area, criticality, crew |
| `find_open_work_orders` | Open orders on the same asset, to avoid duplicates |
| `search_past_fixes` | Top 3 similar past work orders with match scores |
| `get_asset_history` | Last 10 work orders on this exact machine (repeat failures) |
| `check_parts_inventory` | Parts on hand and storeroom location |
| `load_skill` | Loads one skill's instructions. Not given to any agent now: code puts each step's skill in the prompt, because the model skipped the call about once in 30 reports |
| `save_work_order` | Saves the approved order (pauses for human approval) |
| `recall_asset_notes` | Lessons saved from earlier conversations about this machine. Built and tested, not given to an agent yet |
| `save_asset_note` | Saves one short lesson about a machine for future reports. Built and tested, not given to an agent yet |

## Memory

Both kinds of memory live in one SQLite file, `data/memory.sqlite` (gitignored), set up in [src/triage/memory.py](src/triage/memory.py). They work the same on Claude and Codex.

| Kind | LangChain piece | Scope | What it holds |
| --- | --- | --- | --- |
| Short-term | `SqliteSaver` checkpointer | One run of a report (`thread_id` = `<report ID>:<run>`; the draft agent uses `<thread>:draft`) | The graph's state after every step, plus every message and tool call of the draft conversation. A paused run resumes from it, even after a restart. |
| Long-term | `SqliteStore` | All reports | Short notes per machine, namespace `("assets", <asset_id>)`, for the memory tools (built, not given to an agent yet) |

Read a run with `get_run(thread_id, agents)`: its state and what it is waiting for, if anything. Docs: [Short-term memory](https://docs.langchain.com/oss/python/langchain/short-term-memory), [Long-term memory](https://docs.langchain.com/oss/python/langchain/long-term-memory).

## Skills

`mill_severity`, `work_order_writer`, `safety_hazards`, `troubleshoot_3_options`, `closeout_summary`

## Web API

[src/triage/api.py](src/triage/api.py) is a FastAPI backend for the web app. Start it with `uv run uvicorn triage.api:app --reload` and open http://localhost:8000/docs.

An agent run takes 10–30 s, so a POST queues the work and returns at once; the frontend polls the run. One worker thread runs jobs in order, because the agents share one SQLite database and one vector store, and it keeps API spend to one report at a time.

| Endpoint | What it does |
| --- | --- |
| `POST /api/login` | Demo sign-in: `{name, role, passcode}` → a signed session token (send it as `Authorization: Bearer …`) |
| `GET /api/me` | The signed-in user, their role and what it may do |
| `POST /api/reports` | Submit a report (mill, asset_id, description, urgent). Code sets the report ID and time; the reporter is the signed-in user. |
| `GET /api/runs` | The work queue: every run, with status and what it waits for |
| `GET /api/runs/{thread_id}` | One run: state, steps (done / waiting), each agent's tool calls, tokens |
| `POST /api/runs/{thread_id}/engineer` | Engineer: `{"pick": 0-2}` or `{"plan": {"title", "likely_cause", "steps": [...]}}` |
| `POST /api/runs/{thread_id}/review` | Supervisor: `{"type": "approve"}` or `{"type": "reject", "message": "..."}` |
| `POST /api/runs/{thread_id}/emergency-order` | Supervisor: `{"instructions": "..."}` turns a paged P1 into a work order for the crew, once |
| `GET /api/assets`, `GET /api/work-orders`, `GET /api/past-fixes?q=`, `GET /api/parts?mill=` | Mill data for the forms and lists (parts include storeroom prices) |
| `GET /api/work-orders/{wo_id}` | One order: machine, crew, approved plan, parts with storeroom and price, cost total, its report, the close-out |
| `POST /api/work-orders/{wo_id}/close` | Crew or supervisor: `notes` or `plan_finished` (or both), optional `hours`, `parts` (`part_id`, `qty`, optional `unit_cost`) and `other_costs` → close-out agent → a new past fix. Parts on the form are the record; leave them out and the agent reads them from the notes |
| `GET /api/scorecard` | The newest eval results per model, from `evals/results/` |
| `POST /api/demo/reset` | Admin: back to the seed data, rebuild the database and store, delete every run's threads |

### Roles

Sign-in ([auth.py](src/triage/auth.py)) is a name and one of five roles, behind the demo passcode. The server signs a token holding the role and checks it on every call, so permissions are enforced by the API, not only hidden in the UI. Who picked an option and who approved or rejected is recorded on the run.

| Role | Home page | May |
| --- | --- | --- |
| Line operations | My reports | Submit reports, follow their own |
| Maintenance crew | Open work orders | Submit reports, close out any order, P1 to P4, with notes or "plan finished" |
| Engineer | Engineer review | Pick 1 of 3 options or write their own plan; scorecard |
| Supervisor | Approvals | Approve / reject drafts; send a paged P1 to the crew; close out any order; scorecard |
| Dev / admin | Work queue | Everything, plus agent traces and demo reset |

Everyone can read reports, work orders and past fixes. A work order saves only with a supervisor's approval: besides the approval pause, the save tool refuses any call except the one the supervisor approved (`approved_call_id`, set by code). For production, swap `auth.py`'s sign-in for the mill's SSO and keep the roles table.

Demo settings in `.env`: `DEMO_PASSCODE` (asked for at sign-in, and it signs the session tokens; unset means open), `SESSION_SECRET` (optional, signs tokens instead of the passcode), `DEMO_DAILY_RUNS` (new reports per day, default 50), `APP_DATA_DIR` (the app's `mill.sqlite` and `memory.sqlite`, default `data/app/`, kept apart from the eval database), `FRONTEND_ORIGINS` (CORS, default `http://localhost:5173`).

## Web app

`web/` is the React frontend (Vite, TypeScript, Tailwind, TanStack Query, React Router), in palette 12 (warm timber neutrals, steel-cyan accent) with light, dark and auto themes. Run it next to the API:

```bash
uv run uvicorn triage.api:app --reload   # terminal 1: the API on :8000
cd web && npm install && npm run dev     # terminal 2: http://localhost:5173 (/api goes to :8000)
```

| Page | What it shows |
| --- | --- |
| Work queue (`/`) | Every run; items that need a person on top; counts of paged, approvals, engineer reviews, routed |
| New report (`/new`) | The operator's form, with 4 golden-set examples to try in one click |
| Run (`/runs/:id`) | Each step as it runs (code / AI / you), the past fix it follows, each agent's tool calls, and the action: pick an option (engineer) or approve / reject with a note (supervisor) |
| Work orders (`/work-orders`, `?status=closed`) | Open orders, and closed ones with what was done; click one for its detail page. The work queue opens the same page once a report has an order |
| Work order (`/work-orders/:id`) | The plan, LOTO and permits, parts with storeroom location and price, and the crew's close-out: what was done, hours, parts used (prices editable), other costs and a running total |
| Past fixes (`/past-fixes`) | Closed orders, searchable the way a reporter would say it |
| Scorecard (`/scorecard`) | The newest eval results per model, with misses ranked by how often they happen |

## Deploy (Railway)

One service runs everything: the `Dockerfile` builds the React app, then runs FastAPI, which serves the API and the built frontend on the same origin. SQLite lives on a Railway volume, so runs, work orders and paused threads survive redeploys. `railway.json` sets the Dockerfile builder and the `/api/health` check.

1. In Railway: **New project → Deploy from GitHub repo** and pick this repo (deploy branch: `main`, or `build-steps` until it's merged).
2. **Add a volume** to the service, mounted at `/data`. The app finds it through `RAILWAY_VOLUME_MOUNT_PATH`; on first start it builds `mill.sqlite` there from the seed CSVs.
3. **Variables** on the service:

   | Variable | Value |
   | --- | --- |
   | `OPENAI_API_KEY` | your key (and `ANTHROPIC_API_KEY` for Claude) |
   | `AGENT_MODEL` | e.g. `openai:gpt-5.3-codex` |
   | `DEMO_PASSCODE` | required: the image refuses to start without it |
   | `DEMO_DAILY_RUNS` | optional, new reports per day (default 50) |

4. **Settings → Networking → Generate domain**, then open it, pick a role, and enter the passcode.

Keep one replica (a volume can't be shared). Test the same image locally:

```bash
docker build -t mill-triage .
docker run -p 8000:8000 --env-file .env -e DEMO_PASSCODE=pick-one -e RAILWAY_VOLUME_MOUNT_PATH=/data -v mill-data:/data mill-triage
```

## Build plan

Each step ends with a test, so the agent works end to end before the next piece is added. Full instructions are in the [build plan](https://claude.ai/artifact/SgehR5gAZAKEv2aM4LYQsH).

| Step | What gets built | Done when |
| --- | --- | --- |
| 0. Setup and model swap | uv project, `.env`, `init_chat_model(AGENT_MODEL)`, `smoke_test.py` | Smoke test passes on both models by changing only `AGENT_MODEL` |
| 1. Fake the mill + golden set | Seed CSVs in `data/` → `mill.sqlite`, Pydantic models (`Report`, `Triage`, `WorkOrderDraft`→`WorkOrder`, `CloseoutSummary`→`PastFix`), 30 labeled reports (5 no-match, 3 emergencies) | A mill tech would believe the data; every golden row has an expected answer |
| 2. First agent, first tools | `lookup_asset`, `find_open_work_orders`, `create_agent`, `intake()`, `ToolRetryMiddleware` | Right asset on both models; unknown asset ID returns "not found", not an error |
| 3. Classify + safety | `mill_severity` skill, `load_skill`, `response_format=Triage`, `safety_gate()`, `emergency_check()` | Every golden P1 (emergency) is paged; severity matches on 25 of 30 |
| 4. Past fixes + match check | `InMemoryVectorStore` of past fixes, `search_past_fixes` (k=3), `get_asset_history`, `match_check()`, 3-options agent | Right fix in top 3 for 8 of 10; all 5 no-match cases go to an engineer |
| 5. Draft, approve, route | `save_work_order(draft: WorkOrderDraft)`, `validate_draft()` as the pause's `when`, `HumanInTheLoopMiddleware` on `save_work_order`, `route_and_notify()` | Nothing saves without approval; a rejected draft comes back changed; every report reaches the right crew |
| 6. Close-out + evals | `closeout_summary` agent, optional LangSmith tracing, `evals/run_evals.py` on both models, scorecard | You can say which model wins and why, with numbers |

## Mill data

The CSVs in `data/` are the seed data you edit. `uv run python -m triage.db` rebuilds `data/mill.sqlite` from them, and the agent's tools read and write that database. Rebuilding gives every eval run the same starting data. The database is gitignored because it can always be rebuilt. Open it in VS Code with the SQLite Viewer extension.

| Table (seed CSV) | One row per | Allowed values |
| --- | --- | --- |
| `crew_map` | Crew | `mill`: `pulp_paper`, `sawmill`; `trade`: `millwright`, `electrical`, `instrumentation`, `saw_filer` |
| `assets` | Machine, with its default crew | `criticality`: `A`, `B`, `C` |
| `parts_inventory` | Storeroom part | `qty_on_hand` ≥ 0 |
| `work_orders` | Saved work order (closed ones are the past fixes) | `status`: `approved`, `in_progress`, `closed`; `priority`: `P1`–`P4`; `safety_flag`: `0`, `1`; `hours` > 0 |
| `work_order_parts` | Part on a work order | `qty` > 0 |

Drafts and rejected drafts never reach the database; they live in the agent's thread until a supervisor approves. Any status other than `closed` counts as open for the duplicate check.

The Pydantic models in [src/triage/models.py](src/triage/models.py) follow the whiteboard's data shapes. The LLM fills only the judgment fields (`Triage`, `TroubleshootOptions`, `WorkOrderDraft`, `CloseoutSummary`); code adds IDs, status and timestamps to make a `WorkOrder` or `PastFix`.

Foreign keys are enforced, so a row that names an unknown asset, crew or part fails the rebuild. `safety_rules.csv` stays a plain CSV because it is fixed reference text, not data the agent changes.

## Layout

```
data/        seed CSVs (above), safety_rules.csv
             mill.sqlite, memory.sqlite (built, gitignored)
skills/      mill_severity.md, work_order_writer.md, safety_hazards.md,
             troubleshoot_3_options.md, closeout_summary.md
src/triage/  models.py (Pydantic), tools.py, rules.py (gates, routing),
             agent.py (create_agent), pipeline.py (the StateGraph: nodes, interrupts, start/resume),
             db.py (mill.sqlite schema + rebuild),
             past_fixes.py (vector store of closed orders, asset history),
             closeout.py (crew notes -> past fix, closes the order),
             memory.py (checkpointer, store, memory tools),
             api.py (FastAPI backend), runs.py (the app's run index and JSON views),
             mcp_config.py (MCP servers, all off by default)
web/         React frontend (Vite); FastAPI serves web/dist in production
Dockerfile, railway.json   the Railway deploy (one service + a volume)
evals/       golden_set.csv, run_intake.py (step 2), run_triage.py (step 3),
             run_search.py (step 4),
             run_draft.py (step 5),
             run_closeout.py (step 6), run_evals.py
tests/
```

## v2 backlog

`get_manual_section`, `get_sensor_readings` (via the `mill_sensors` MCP server below), `ask_reporter`, `check_shutdown_calendar`. Add one only when an eval failure points to it.

## MCP servers

The agent can load extra tools from MCP servers through LangChain's [`MCPAdapter`](https://docs.langchain.com/oss/python/langchain/mcp) (beta), on Claude and Codex alike. The servers are listed in [src/triage/mcp_config.py](src/triage/mcp_config.py). All start disabled, so the agent runs on its own tools until an eval failure calls for one.

| Server | Role | Status |
| --- | --- | --- |
| `mill_sensors` | Fake vibration, temperature and motor amps per asset (`get_sensor_readings`) | Planned: build with FastMCP after step 6 |
| `opcua` | Live readings from the plant's [OPC UA](https://mcpservers.org/servers/industriagents/opcua-mcp) server, read-only | Production path, replaces `mill_sensors` |
| `pi_historian` | Sensor history from AVEVA PI via [HighByte](https://www.automation.com/article/highbyte-industrial-mcp-server-agentic-ai) | Production path, replaces `mill_sensors` |
| `maintainx` | Real work orders and assets in a CMMS ([community server](https://lobehub.com/vi-VN/mcp/davidee-alt-maintainx-mcp-server)) | Production path, replaces `mill.sqlite` |

**Production path:** the class version fakes the mill with `mill.sqlite` and `mill_sensors`. In a real mill, a CMMS MCP would replace the database and an OPC UA or PI MCP would replace the fake sensors, with no change to the agent's flow.

**For development, not the agent:** the official [LangSmith MCP](https://docs.langchain.com/langsmith/langsmith-mcp-server) lets Claude Code read your traces and run experiments in step 6. Add it to Claude Code with `claude mcp add langsmith -e LANGSMITH_API_KEY=<key> -- uvx langsmith-mcp-server`.

## Setup

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
uv sync                      # create .venv from uv.lock
cp .env.example .env         # then add ANTHROPIC_API_KEY, OPENAI_API_KEY, AGENT_MODEL
uv run python -m triage.db   # build data/mill.sqlite from the CSVs
```

Never commit `.env`.

Run on either model:

```bash
AGENT_MODEL=anthropic:claude-opus-5-5 uv run python tests/smoke_test.py
AGENT_MODEL=openai:gpt-5.3-codex      uv run python tests/smoke_test.py
uv run pytest                        # offline, no API calls
uv run python evals/run_intake.py    # step 2 check on AGENT_MODEL
uv run python evals/run_triage.py    # step 3 check on AGENT_MODEL
uv run python evals/run_search.py    # step 4 check (runs the whole pipeline so far)
uv run python evals/run_draft.py     # step 5 check, with a stand-in supervisor
uv run python evals/run_closeout.py  # step 6 close-out check
uv run python evals/run_evals.py
```
