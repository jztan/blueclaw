"""Tool loading and MCP server configuration."""

from __future__ import annotations

import os
import shlex
from pathlib import Path
from typing import Callable, NamedTuple
from urllib.parse import urlparse

from blueclaw.models import SessionConfig
from blueclaw.tools.shell import make_shell_command
from blueclaw.tools.web import make_http_request, make_web_search
from blueclaw.tools.retrieve_output import make_retrieve_output

TOOL_REGISTRY: dict[str, Callable] = {
    "web": lambda config, workspace, cancellation: [
        make_web_search(),
        make_http_request(
            config.allowlist_domains, extract_main=config.http_extract_main
        ),
    ],
    "shell": lambda config, workspace, cancellation: [
        make_shell_command(workspace, cancellation=cancellation)
    ],
}


def get_tools(
    names: list[str], config: SessionConfig, workspace=None, cancellation=None
) -> list[Callable]:
    """Create configured tool instances based on names and config."""
    tools = []
    for name in names:
        if name in TOOL_REGISTRY:
            tools.extend(TOOL_REGISTRY[name](config, workspace, cancellation))
        elif name.startswith("mcp:"):
            continue  # MCP tools handled separately
        elif name == "pdf":
            continue  # Handled via MCP server
        else:
            raise ValueError(f"Unknown tool: {name}")
    if workspace is not None:
        tools.append(make_retrieve_output(workspace))
    return tools


class StdioSpec(NamedTuple):
    """A host-supplied stdio MCP server: argv, working directory, extra env."""

    command: list[str]
    cwd: Path | None = None
    env: dict[str, str] = {}


def get_mcp_servers(
    config: SessionConfig, extra: list[StdioSpec] | None = None
) -> list:
    """Return MCPClient instances for bundled, configured and host MCP servers."""
    from strands.tools.mcp import MCPClient
    from mcp.client.sse import sse_client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    def stdio_params(
        command: str,
        args: list[str] | None = None,
        cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> StdioServerParameters:
        env = dict(os.environ)
        env["FASTMCP_SHOW_SERVER_BANNER"] = "false"
        env["FASTMCP_CHECK_FOR_UPDATES"] = "off"
        env["FASTMCP_LOG_LEVEL"] = "WARNING"
        env["FASTMCP_ENABLE_RICH_LOGGING"] = "false"
        env.update(extra_env or {})
        return StdioServerParameters(command=command, args=args or [], env=env, cwd=cwd)

    servers = []
    if "pdf" in config.tools:
        servers.append(MCPClient(lambda: stdio_client(stdio_params("pdf-mcp"))))
    # Add custom MCP servers from config
    for tool_name in config.tools:
        if tool_name.startswith("mcp:"):
            target = tool_name[4:]
            parsed = urlparse(target)
            if parsed.scheme in {"http", "https"}:
                servers.append(MCPClient(lambda u=target: sse_client(u)))
            else:
                argv = shlex.split(target)
                servers.append(
                    MCPClient(lambda a=argv: stdio_client(stdio_params(a[0], a[1:])))
                )
    for spec in extra or []:
        servers.append(
            MCPClient(
                lambda s=spec: stdio_client(
                    stdio_params(s.command[0], s.command[1:], s.cwd, s.env)
                )
            )
        )
    return servers
