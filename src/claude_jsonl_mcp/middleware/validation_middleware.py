# [TEMPLATE:FILE id=01KR6N6EQWNY386VFQ5XNC01XS]
"""Pydantic ValidationError middleware for FastMCP servers.

Catches pydantic.ValidationError raised during tool execution and returns
a structured JSON error response with machine-readable error details.

Middleware chain (registration order):
    mcp.add_middleware(ClientLoggerMiddleware(...))              # 1st: outermost
    mcp.add_middleware(ProjectActivationMiddleware(...))  # 2nd: activation gate
    mcp.add_middleware(ValidationErrorMiddleware(...))    # 3rd: innermost

Execution order:
    Request -> ClientLoggerMiddleware -> ProjectActivationMiddleware -> ValidationErrorMiddleware -> Tool

Placeholders:
    None -- this module is self-contained and requires no substitution.
"""
from __future__ import annotations
import json
from pydantic import ValidationError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.tool import ToolResult
from mcp.types import TextContent


class ValidationErrorMiddleware(Middleware):
    """Catch Pydantic ValidationError and return a structured JSON error.

    Registered as the innermost middleware so that validation errors from
    request model construction are caught before reaching the tool handler.
    Returns structured_content for FastMCP 3.0 compatibility.

    The error response includes a machine-readable ``errors`` list from
    ``e.errors()``, which provides per-field validation details (field path,
    error type, and message) that clients can parse programmatically.

    Usage::

        mcp = FastMCP(APP_NAME)
        mcp.add_middleware(ClientLoggerMiddleware(...))              # Outermost
        mcp.add_middleware(ProjectActivationMiddleware(...))  # Middle
        mcp.add_middleware(ValidationErrorMiddleware(...))    # Innermost
    """

    async def on_call_tool(
        self,
        context: MiddlewareContext,
        call_next: CallNext,
    ) -> ToolResult:
        try:
            return await call_next(context)
        except ValidationError as e:
            error_dict = {
                "status": "error",
                "error_code": "VALIDATION_ERROR",
                "message": str(e),
                "errors": e.errors(),
            }
            return ToolResult(
                content=[TextContent(type="text", text=json.dumps(error_dict))],
                structured_content=error_dict,
            )
