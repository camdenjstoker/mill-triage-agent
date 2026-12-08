"""Agent memory, all in one SQLite file (data/memory.sqlite).

Short-term: a checkpointer saves every message of a conversation under its
thread_id. One issue report = one thread, so the thread is the chat record for
that report. Human approval (step 5) needs this checkpointer too.

Long-term: a store keeps facts that outlive a single conversation, grouped by
namespace, e.g. ("assets", "PM3-PRESS-01") for notes about one machine. Tools
read and write it through runtime.store, on Claude and Codex alike.
"""

import sqlite3
from pathlib import Path

from langchain.tools import ToolRuntime, tool
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.store.sqlite import SqliteStore

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "memory.sqlite"


def open_memory(db_path: Path = DB_PATH) -> tuple[SqliteSaver, SqliteStore]:
    """Return (checkpointer, store), both saved in the same SQLite file.

    Pass both to create_agent(..., checkpointer=..., store=...). Each gets its
    own connection: the store needs autocommit mode, the saver does not.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)
    checkpointer = SqliteSaver(sqlite3.connect(db_path, check_same_thread=False))
    checkpointer.setup()
    store = SqliteStore(
        sqlite3.connect(db_path, check_same_thread=False, isolation_level=None)
    )
    store.setup()
    return checkpointer, store


def thread_config(report_id: str) -> dict:
    """Config that ties an agent run to one report's conversation."""
    return {"configurable": {"thread_id": report_id}}


def get_history(agent, report_id: str) -> list:
    """All messages saved for one report, oldest first."""
    state = agent.get_state(thread_config(report_id))
    return state.values.get("messages", [])


# --- Long-term memory tools -------------------------------------------------


@tool
def recall_asset_notes(asset_id: str, runtime: ToolRuntime) -> str:
    """Get lessons saved from earlier conversations about one machine.

    Args:
        asset_id: The asset ID from lookup_asset, e.g. "PM3-PRESS-01".
    """
    items = runtime.store.search(("assets", asset_id), limit=20)
    if not items:
        return f"No saved notes for {asset_id}."
    return "\n".join(f"- {item.value['note']}" for item in items)


@tool
def save_asset_note(asset_id: str, note: str, runtime: ToolRuntime) -> str:
    """Save one short lesson about a machine for future reports.

    Only save facts a future triage would need, such as a repeat failure or a
    quirk of this machine. Do not save the whole conversation.

    Args:
        asset_id: The asset ID from lookup_asset.
        note: One sentence, e.g. "Felt guide roll bearing failed 3 times in 2026."
    """
    namespace = ("assets", asset_id)
    key = f"note-{len(runtime.store.search(namespace, limit=1000)) + 1}"
    runtime.store.put(namespace, key, {"note": note})
    return f"Saved note for {asset_id}."


MEMORY_TOOLS = [recall_asset_notes, save_asset_note]
