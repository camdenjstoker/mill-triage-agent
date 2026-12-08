"""MCP servers the agent can load tools from.

Rule from the README's v2 backlog: turn a server on only when an eval failure
points to it. Every server starts disabled, so today the agent loads no MCP
tools and runs exactly as before.

Usage in agent.py:

    async with mcp_tools() as extra_tools:
        agent = create_agent(model, tools=[*TOOLS, *extra_tools], ...)

Tools from MCPAdapter work on Claude and Codex alike. Each tool name gets its
server key as a prefix, e.g. mill_sensors_get_readings.
Docs: https://docs.langchain.com/oss/python/langchain/mcp

Not here: the LangSmith MCP. It helps you (through Claude Code) read traces and
run experiments in step 6; it is not a tool the triage agent should call. Add it
to Claude Code instead, as the README's MCP section shows.
"""

from contextlib import asynccontextmanager
from dataclasses import dataclass

from langchain.mcp import MCPAdapter


@dataclass(frozen=True)
class MCPServer:
    purpose: str
    config: dict | None  # an MCPConfig server entry; None = not wired up yet
    enabled: bool = False
    source: str = ""


MCP_SERVERS: dict[str, MCPServer] = {
    # --- Class project: build this one yourself after step 6 ---------------
    "mill_sensors": MCPServer(
        purpose=(
            "get_sensor_readings (v2 backlog): fake vibration, temperature and "
            "motor amps per asset, fixed values so evals stay repeatable."
        ),
        config={"command": "uv", "args": ["run", "python", "-m", "triage.servers.mill_sensors"]},
        source="Write src/triage/servers/mill_sensors.py with FastMCP (installed with langchain[mcp]).",
    ),
    # --- Production path: real mill systems that replace the fakes ---------
    "opcua": MCPServer(
        purpose="Live machine readings from the plant's OPC UA server. Replaces mill_sensors. Read-only only.",
        config=None,
        source="https://mcpservers.org/servers/industriagents/opcua-mcp",
    ),
    "pi_historian": MCPServer(
        purpose="Sensor history from an AVEVA PI historian via HighByte. Replaces mill_sensors.",
        config=None,
        source="https://www.automation.com/article/highbyte-industrial-mcp-server-agentic-ai",
    ),
    "maintainx": MCPServer(
        purpose="Real work orders and assets in a CMMS. Replaces mill.sqlite. Community-built, not official.",
        config=None,
        source="https://lobehub.com/vi-VN/mcp/davidee-alt-maintainx-mcp-server",
    ),
}


def active_config() -> dict:
    """MCPConfig for the servers that are enabled and wired up."""
    return {
        "mcpServers": {
            name: server.config
            for name, server in MCP_SERVERS.items()
            if server.enabled and server.config
        }
    }


@asynccontextmanager
async def mcp_tools():
    """Yield LangChain tools from every enabled MCP server ([] if none)."""
    config = active_config()
    if not config["mcpServers"]:
        yield []
        return
    async with MCPAdapter(config) as adapter:
        yield await adapter.list_tools()
