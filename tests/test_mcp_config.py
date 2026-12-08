import asyncio

from triage.mcp_config import MCP_SERVERS, active_config, mcp_tools


def test_all_servers_start_disabled():
    assert not any(s.enabled for s in MCP_SERVERS.values())
    assert active_config() == {"mcpServers": {}}


def test_no_enabled_servers_means_no_tools():
    async def load():
        async with mcp_tools() as tools:
            return tools

    assert asyncio.run(load()) == []
