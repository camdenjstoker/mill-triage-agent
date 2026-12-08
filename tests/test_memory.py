"""Memory tests that need no API keys: a fake model drives the agent."""

from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from triage.memory import MEMORY_TOOLS, get_history, open_memory, thread_config


class FakeToolModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def make_agent(db_path, replies):
    checkpointer, store = open_memory(db_path)
    model = FakeToolModel(messages=iter(replies))
    return create_agent(model, tools=MEMORY_TOOLS, checkpointer=checkpointer, store=store)


def test_history_survives_restart(tmp_path):
    db = tmp_path / "memory.sqlite"
    agent = make_agent(db, [AIMessage("Logged.")])
    agent.invoke({"messages": [{"role": "user", "content": "Press 3 is squealing"}]},
                 thread_config("R-001"))

    # A fresh agent on the same file still has the conversation.
    agent2 = make_agent(db, [])
    texts = [m.content for m in get_history(agent2, "R-001")]
    assert texts == ["Press 3 is squealing", "Logged."]
    assert get_history(agent2, "R-002") == []


def test_asset_notes_cross_threads(tmp_path):
    db = tmp_path / "memory.sqlite"
    save = AIMessage("", tool_calls=[{"name": "save_asset_note", "id": "c1",
        "args": {"asset_id": "PM3-PRESS-01", "note": "Bearing failed twice."}}])
    agent = make_agent(db, [save, AIMessage("Saved.")])
    agent.invoke({"messages": [{"role": "user", "content": "remember this"}]},
                 thread_config("R-001"))

    recall = AIMessage("", tool_calls=[{"name": "recall_asset_notes", "id": "c2",
        "args": {"asset_id": "PM3-PRESS-01"}}])
    agent2 = make_agent(db, [recall, AIMessage("Done.")])
    out = agent2.invoke({"messages": [{"role": "user", "content": "any history?"}]},
                        thread_config("R-002"))
    tool_result = out["messages"][2].content
    assert "Bearing failed twice." in tool_result
