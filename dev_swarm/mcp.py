"""MCP servers as pydantic-ai toolsets, built from config.

Heavy imports (`pydantic_ai.mcp`, `fastmcp`) stay inside the factory so the
core works without them. Tests inject a fake factory — no subprocess, no network.
"""

from __future__ import annotations

from typing import Any

from .config import MCPServerDef


class MCPUnavailable(Exception):
    """Raised when MCP support (packages) is missing. Callers fall back gracefully."""


class MCPServerFactory:
    """Builds pydantic-ai toolsets from `MCPServerDef`. Override in tests."""

    def create(self, name: str, definition: MCPServerDef) -> Any:
        toolset = self.build_transport(name, definition)
        return self.apply_allowlist(toolset, definition)

    def build_transport(self, name: str, definition: MCPServerDef) -> Any:
        """Construct the raw MCPToolset. Raises MCPUnavailable without the packages."""
        try:
            from pydantic_ai.mcp import MCPToolset
        except ImportError as exc:
            raise MCPUnavailable(f"mcp support not installed ({exc}); install it to use MCP servers")
        if definition.url:
            return MCPToolset(definition.url, headers=definition.headers or None, id=name)
        try:
            from fastmcp.client.transports import StdioTransport
        except ImportError as exc:
            raise MCPUnavailable(f"fastmcp client not installed ({exc})")
        return MCPToolset(
            StdioTransport(command=definition.command or "",
                           args=list(definition.args), env=dict(definition.env) or None),
            id=name,
        )

    @staticmethod
    def apply_allowlist(toolset: Any, definition: MCPServerDef) -> Any:
        """Restrict the toolset to the declared tools (no-op when unset)."""
        if definition.tools:
            allowed = set(definition.tools)
            return toolset.filtered(lambda _ctx, tool_def: tool_def.name in allowed)
        return toolset


def build_toolsets(names: list[str], servers: dict[str, MCPServerDef],
                   factory: MCPServerFactory | None = None) -> list[Any]:
    """Build one toolset per server name. Unknown names are a config error."""
    factory = factory or MCPServerFactory()
    out = []
    for name in names:
        if name not in servers:
            raise ValueError(f"unknown MCP server {name!r}")
        out.append(factory.create(name, servers[name]))
    return out


def run_with_mcp_servers(output_type: type, system: str, prompt: str, model: str,
                         servers: dict[str, MCPServerDef], factory: MCPServerFactory | None = None,
                         session_id: str | None = None, usage_sink: list | None = None,
                         extra_toolsets: list | None = None, deps=None,
                         message_history: list | None = None, history_sink: list | None = None,
                         cancel_event=None, fallback_model: str | None = None,
                         usage_limits=None, event_handler=None, capability=None, reasoning_effort=None):
    """Run one pydantic-ai agent call with MCP toolsets attached (async)."""
    import asyncio

    async def _run():
        toolsets = build_toolsets(list(servers), servers, factory)
        if extra_toolsets:
            toolsets = toolsets + list(extra_toolsets)
        try:
            from .llm import build_agent, cancellation_bridge
        except ImportError as exc:
            raise MCPUnavailable(f"llm support is not importable ({exc})")
        try:
            agent = build_agent(output_type, system, model, toolsets=toolsets,
                                session_id=session_id,
                                deps_type=type(deps) if deps is not None else None,
                                fallback_model=fallback_model, event_handler=event_handler,
                                capabilities=capability.caps(fallback_model)
                                if capability is not None else None,
                                reasoning_effort=reasoning_effort)
        except ImportError as exc:
            raise MCPUnavailable(f"pydantic-ai is not installed ({exc})")
        with cancellation_bridge(cancel_event) as token:
            result = await agent.run(prompt, message_history=message_history or None,
                                     deps=deps, cancellation_token=token,
                                     usage_limits=usage_limits)
        from .llm import harvest

        harvest(result, history_sink, usage_sink)
        return result.output

    return asyncio.run(_run())
