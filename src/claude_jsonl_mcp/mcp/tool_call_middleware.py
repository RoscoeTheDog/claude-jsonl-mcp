# [TEMPLATE:FILE id=01KR6N6EQ30M7GG2DPXKJ4F69G]
"""
FastMCP tool call middleware for MCP tool call interception (ADR-022 companion).

Intercepts MCP tool calls and emits structured JSONL tool call entries via
server/observability/tool_call_logger.py. The transport-neutral ToolCallLogger
knows nothing about FastMCP; this middleware is the integration layer
that bridges FastMCP's MiddlewareContext to ToolCallLogger.log_entry().

Placed in server/mcp/ (not server/observability/) because it imports
fastmcp.server.middleware.Middleware, making the transport coupling
explicit. This matches the template convention for FastMCP-coupled
components (see server/mcp/activate_project.py for prior art).

Usage:
    from fastmcp import FastMCP
    from PACKAGE_NAME.observability.tool_call_logger import ToolCallLogger
    from PACKAGE_NAME.mcp.tool_call_middleware import ToolCallMiddleware
    from PACKAGE_NAME.config.settings import ToolCallLogConfig

    mcp = FastMCP(...)
    tool_call_logger = ToolCallLogger(ToolCallLogConfig(enabled=True))
    mcp.add_middleware(ToolCallMiddleware(tool_call_logger))
"""

import time
from datetime import datetime, timezone
from typing import Any

from fastmcp.server.middleware import Middleware, MiddlewareContext

from ..observability.tool_call_logger import ToolCallLogger


class ToolCallMiddleware(Middleware):
    """FastMCP middleware that records MCP tool calls via ToolCallLogger.

    On each tool call, captures:
    - UTC timestamp
    - Tool name and arguments (if include_args=True)
    - Duration in milliseconds
    - Result status (success / error)
    - Error message (on failure)

    Tool call entries are written to all enabled log tiers via
    ToolCallLogger.log_entry(). The middleware is a no-op (passthrough)
    when tool_call_logger.config.enabled is False.
    """

    def __init__(self, tool_call_logger: ToolCallLogger) -> None:
        self.tool_call_logger = tool_call_logger

    async def on_call_tool(
        self,
        context: MiddlewareContext,
        call_next: Any,
    ) -> Any:
        """Intercept tool calls, record timing, and write the tool call entry."""
        if not self.tool_call_logger.config.enabled:
            return await call_next(context)

        tool_name: str = getattr(context.message, "name", "unknown")
        raw_args: dict[str, Any] = getattr(context.message, "arguments", {}) or {}
        args_field = raw_args if self.tool_call_logger.config.include_args else None

        start = time.monotonic()
        result_status = "success"
        error_msg = None

        try:
            result = await call_next(context)
        except Exception as exc:
            result_status = "error"
            error_msg = str(exc)
            raise
        finally:
            duration_ms = (time.monotonic() - start) * 1000
            entry: dict[str, Any] = {
                "timestamp": datetime.now(tz=timezone.utc).isoformat(),
                "tool_name": tool_name,
                "args": args_field,
                "user": "unknown",
                "duration_ms": round(duration_ms, 3),
                "result_status": result_status,
                "error": error_msg,
            }
            await self.tool_call_logger.log_entry(entry)

        return result
