# Mill triage agent

A LangChain agent that triages equipment issue reports from a **pulp and paper mill** and a **sawmill**. It rates severity, finds how the problem was fixed before, drafts a work order for a supervisor to approve, and routes it to the right crew.

It runs on either **Claude (Opus 5.5)** or an **OpenAI Codex model**, switched by one model string in `create_agent`.

Design whiteboard (diagram, tools and skills guide, data shapes, build map): https://claude.ai/artifact/H5LPSVoiewchEMtdmtLEHw

## How it works

1. **Intake** (code): validate the web form, look up the asset, check for an open duplicate.
2. **Classify severity** (LLM + `mill_severity` skill): P1–P4 plus a separate safety flag. A ticked "Urgent" box rules out P4.
3. **Safety gate** (code): safety risk → **Emergency?** check. A true emergency pages the on-call supervisor and stops. Other safety risks go to *Propose 3 options*.
4. **Search past fixes** (LLM + `search_past_fixes`, `get_asset_history`).
5. **Good match?** (code): match → *Draft work order*. No match → *Propose 3 options* (marked unverified) → engineer review.
6. **Draft work order** (LLM + `work_order_writer`, `safety_hazards`, `check_parts_inventory`).
7. **Validate draft** (code): Pydantic schema + parts in stock; retry on invalid.
8. **Supervisor approves** (human in the loop). A rejection sends the reason back to Draft; a 2nd rejection goes to an engineer.
9. **Route to crew** (code, crew map) → CMMS queue + company channel.
10. **Close-out**: the crew logs what worked, an LLM summarizes it, and it becomes a new past fix.

## Agent tools

| Tool | What it does |
| --- | --- |
| `lookup_asset` | Asset record: mill, area, criticality, crew |
| `find_open_work_orders` | Open orders on the same asset, to avoid duplicates |
| `search_past_fixes` | Top 3 similar past work orders with match scores |
| `get_asset_history` | Last 10 work orders on this exact machine (repeat failures) |
| `check_parts_inventory` | Parts on hand and storeroom location |
| `load_skill` | Loads one skill's instructions when a step needs it |
| `save_work_order` | Saves the approved order (pauses for human approval) |

## Skills

`mill_severity`, `work_order_writer`, `safety_hazards`, `troubleshoot_3_options`, `closeout_summary`

## Build map

1. **Fake the mill:** CSVs for assets, past and open work orders, safety rules, crew map, parts. Hand-label 30 test reports (golden set).
2. **One model, one tool:** `create_agent` + `lookup_asset` on both Claude and Codex.
3. **Classify + safety:** severity skill, safety gate, emergency check.
4. **Search + match check:** past fixes, asset history, the no-match path.
5. **Draft, approve, route:** schema, parts check, human approval, routing.
6. **Close-out + grade:** run the golden set on both models and compare.

## v2 backlog

`get_manual_section`, `get_sensor_readings`, `ask_reporter`, `check_shutdown_calendar`. Add one only when an eval failure points to it.

## Setup

Copy `.env.example` to `.env` and add your API keys. Never commit `.env`.
