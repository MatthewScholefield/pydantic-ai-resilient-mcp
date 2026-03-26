"""Crash-resilient wrapper for Pydantic AI MCP servers."""

import asyncio
import logging
from typing import Any

from pydantic_ai.exceptions import ModelRetry
from pydantic_ai.mcp import MCPServerSSE
from pydantic_ai.tools import RunContext
from pydantic_ai.toolsets.abstract import AbstractToolset, ToolsetTool

logger = logging.getLogger(__name__)


__all__ = ['ResilientMCPSSE']


class ResilientMCPSSE(AbstractToolset):
    """Crash-resilient wrapper for SSE-based MCP servers.

    Handles server crashes gracefully by catching connection errors and
    returning clean error messages instead of crashing the agent.

    Example:
        ```python
        from pydantic_ai import Agent
        from resilient_mcp import ResilientMCPSSE

        server = ResilientMCPSSE('http://localhost:8000/sse')

        async with server:
            agent = Agent(model, toolsets=[server])
            result = await agent.run('Your prompt')
        ```
    """

    def __init__(self, url: str, toolset_id: str | None = None):
        """Initialize the resilient SSE MCP server wrapper.

        Args:
            url: The URL of the SSE MCP server (e.g., 'http://localhost:8000/sse')
            toolset_id: Optional ID for the toolset
        """
        self.url = url
        self._toolset_id = toolset_id
        self._server: MCPServerSSE | None = None
        self._crashed = False
        self._crash_message: str | None = None
        self._lock = asyncio.Lock()

    def id(self) -> str | None:
        """Return the toolset ID."""
        return self._toolset_id

    async def __aenter__(self):
        """Enter the context manager and connect to the MCP server."""
        self._server = MCPServerSSE(self.url)
        await self._server.__aenter__()
        self._crashed = False
        self._crash_message = None
        logger.info(f"Connected to SSE MCP server at {self.url}")
        return self

    async def __aexit__(self, *args):
        """Exit the context manager and disconnect from the MCP server."""
        if self._server:
            await self._server.__aexit__(*args)
            logger.info(f"Disconnected from SSE MCP server at {self.url}")

    @property
    def is_crashed(self) -> bool:
        """Check if the server has crashed."""
        return self._crashed

    def get_crash_message(self) -> str | None:
        """Get the crash message if the server has crashed."""
        return self._crash_message

    async def get_tools(self, ctx: RunContext[Any]) -> dict[str, ToolsetTool[Any]]:
        """Get tools from the SSE MCP server, handling crashes gracefully.

        Args:
            ctx: The run context

        Returns:
            Dictionary of tool names to ToolsetTool objects

        Raises:
            RuntimeError: If the server has crashed and cannot be used
        """
        async with self._lock:
            if self._crashed:
                logger.error(f"SSE MCP server has crashed: {self._crash_message}")
                raise RuntimeError(
                    f"SSE MCP server has crashed and cannot be used. "
                    f"Crash reason: {self._crash_message}"
                )

            if not self._server:
                raise RuntimeError("SSE MCP server not initialized. Use 'async with' context manager.")

            try:
                return await self._server.get_tools(ctx)
            except ModelRetry as e:
                self._crashed = True
                self._crash_message = str(e)
                logger.error(f"SSE MCP server crashed during get_tools: {e}")
                raise RuntimeError(
                    f"SSE MCP server has crashed and cannot be used. "
                    f"Crash reason: {self._crash_message}"
                )
            except Exception as e:
                self._crashed = True
                self._crash_message = str(e)
                logger.error(f"SSE MCP server crashed during get_tools: {e}")
                raise RuntimeError(
                    f"SSE MCP server has crashed and cannot be used. "
                    f"Crash reason: {self._crash_message}"
                )

    async def call_tool(
        self, name: str, tool_args: dict[str, Any], ctx: RunContext[Any], tool: ToolsetTool[Any]
    ) -> Any:
        """Call a tool on the SSE MCP server, handling crashes gracefully.

        Args:
            name: Tool name
            tool_args: Tool arguments
            ctx: Run context
            tool: Toolset tool

        Returns:
            Tool result or error message if server has crashed
        """
        async with self._lock:
            if self._crashed:
                logger.warning(f"Attempted to call tool {name} on crashed SSE MCP server")
                return {
                    "error": "Host server crashed. Cannot use tools anymore",
                    "tool_name": name,
                    "crash_reason": self._crash_message,
                }

            if not self._server:
                raise RuntimeError("SSE MCP server not initialized. Use 'async with' context manager.")

            try:
                result = await self._server.direct_call_tool(name, tool_args)
                logger.info(f"Tool {name} called successfully on SSE MCP server")
                return result
            except ModelRetry as e:
                self._crashed = True
                self._crash_message = str(e)
                logger.error(f"SSE MCP server crashed during tool call {name}: {e}")
                return {
                    "error": "Host server crashed. Cannot use tools anymore",
                    "tool_name": name,
                    "crash_reason": self._crash_message,
                }
            except Exception as e:
                self._crashed = True
                self._crash_message = str(e)
                logger.error(f"SSE MCP server crashed during tool call {name}: {e}")
                return {
                    "error": "Host server crashed. Cannot use tools anymore",
                    "tool_name": name,
                    "crash_reason": self._crash_message,
                }
