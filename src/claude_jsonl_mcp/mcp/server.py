# [TEMPLATE:FILE id=01KR6N6EQEKRSXKS79RH70YH6D]
"""MCP server entry point.

Provides the FastMCP server instance with:
- Lifespan hook for background service startup/shutdown
- Readiness checks for server_entry's startup gate: a port bind check
  (exit code 48 = EADDRINUSE) and a non-localhost exposure warning
- HTTP health endpoint via custom route
- Loguru file-based logging (required for daemon-launched processes)
- main() entry point compatible with dispatcher's ``-c`` launch pattern

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.

Usage (dispatcher launches via crash-protected entry point):
    python -c "from PACKAGE_NAME.infrastructure.server_entry import main; main()"
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import socket
import sys
from collections.abc import AsyncIterator
from ..template_values import APP_NAME, PACKAGE_NAME

# Windows: Use WindowsSelectorEventLoopPolicy to prevent ProactorEventLoop
# issues. Must be set BEFORE importing fastmcp, which interacts with the
# event loop at import time and hangs with ProactorEventLoop on some versions.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from fastmcp import FastMCP
from loguru import logger

# ---------------------------------------------------------------------------
# Logging setup (must happen before anything else in main())
# ---------------------------------------------------------------------------

def _configure_logging() -> None:
    """Configure file-based loguru logging through USL's setup_logging().

    stderr is not visible from daemon-launched processes, so all logging
    MUST go to a file under the platform logs directory. setup_logging()
    redacts on write (patcher + the file sink's filter), refuses with one
    REDACTION_UNAVAILABLE event when the detector is missing, and holds and
    retries the file mid-run -- the same as every other disk log.
    """
    from ..infrastructure.paths import get_logs_dir
    from ..observability.logging_setup import setup_logging

    logs_dir = get_logs_dir()
    logs_dir.mkdir(parents=True, exist_ok=True)

    setup_logging(
        package_name=PACKAGE_NAME,
        level="DEBUG",
        log_to_file=True,
        log_file=logs_dir / "mcp_server.log",
        rotation="10 MB",
        retention=3,
        service_mode=True,
    )

# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------

_SAFE_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _listen_address() -> tuple[str, int]:
    """(host, port) from settings, falling back to defaults (ADR-019)."""
    try:
        from ..config.settings import get_settings
        settings = get_settings()
    except Exception:
        logger.warning("Failed to load settings, using defaults")
        from ..config.settings import Settings
        settings = Settings()
    return settings.daemon.host, settings.daemon.port


def _preflight_port_check(host: str, port: int) -> None:
    """Verify the port is available for binding.

    Raises ReadinessFailure with exit_code 48 (conventional EADDRINUSE) if the
    port is occupied: the gate reports it and exits 48 when it is the only refusal.
    A small TOCTOU window between close() and mcp.run() bind is acceptable.
    """
    from ..infrastructure.server_entry import ReadinessFailure
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
    except OSError as exc:
        sock.close()
        _configure_logging()  # the gate runs before _main_inner() configures it
        logger.error(f"Port {port} already in use on {host}: {exc}")
        raise ReadinessFailure(f"port {port} already in use on {host}: {exc}",
                               remedy="stop the process holding the port, or set "
                               "daemon.port to a free one", exit_code=48) from exc
    else:
        sock.close()


def _exposure_warning(host: str, port: int) -> str:
    """The warning to raise when the server is exposed beyond loopback, else ''."""
    if host in _SAFE_HOSTS:
        return ""
    return (f"{APP_NAME} bound to {host}:{port} - server is exposed to network "
            "access. Streamable-HTTP transport has no built-in authentication.")


def readiness_checks() -> list:
    """Checks server_entry's readiness gate runs before _main_inner() binds.

    The exposure warning is non-core: reported, never refused on. The port
    check is core and refuses with exit_code 48 (the supervisor contract): the
    report is written either way, and the process exits 48 when the port is the
    only thing refusing, else the gate's own code.
    """
    from ..infrastructure.server_entry import ReadinessCheck, ReadinessWarning
    host, port = _listen_address()

    def exposure() -> None:
        warning = _exposure_warning(host, port)
        if warning:
            raise ReadinessWarning(warning, remedy="set daemon.host to 127.0.0.1 "
                                   "unless network access is intended")

    checks = [
        ReadinessCheck("exposure", verify=exposure, core=False),
        ReadinessCheck("port", verify=lambda: _preflight_port_check(host, port)),
        # [TEMPLATE:APPEND id=readiness_checks]
        # ADOPTER: append ReadinessCheck(...) items below. Trailing comma required.
    ]
    return checks

# ---------------------------------------------------------------------------
# Lifespan hook
# ---------------------------------------------------------------------------

@contextlib.asynccontextmanager
async def _server_lifespan(app: FastMCP) -> AsyncIterator[None]:
    """Startup/shutdown hook for background services.

    Integrates BackgroundTaskRegistry and ClientLogger with the server
    lifecycle so resources are cleaned up on shutdown.

    Adopter code lives in two marker regions: `lifespan_startup` for service
    startup (runs before `yield`), and `lifespan_shutdown` for cleanup (runs
    in the finally block, before the template-owned drain_logs() call).
    """
    # [TEMPLATE:BEGIN id=lifespan_startup v=1]
    # ADOPTER: start domain services here (background registries, caches,
    # upstream managers). Assign long-lived handles to module globals or
    # app.state if the transport supports it.
    # Example (uncomment after copying background_tasks.py):
    # from PACKAGE_NAME.io.background_tasks import background_registry
    # await background_registry.start()
    # logger.info("Background task registry started")
    from ..tools import start_otel_receiver
    await start_otel_receiver()  # Layer 3 liveness; no-op unless otel.enabled
    # [TEMPLATE:END id=lifespan_startup]

    try:
        yield
    finally:
        # [TEMPLATE:BEGIN id=lifespan_shutdown v=1]
        # ADOPTER: clean up domain services in reverse startup order.
        # This block runs before the template-owned drain_logs() call.
        # Example (uncomment after copying client_logger.py):
        # from PACKAGE_NAME.observability.client_logger import client_logger
        # client_logger.close()
        # await background_registry.shutdown()
        # logger.info("Background task registry shut down")
        from ..tools import stop_otel_receiver
        await stop_otel_receiver()
        # [TEMPLATE:END id=lifespan_shutdown]

        # Flush loguru async queue to ensure no log messages are lost (USL)
        from ..observability.logging_setup import drain_logs
        drain_logs()

# ---------------------------------------------------------------------------
# FastMCP instance
# ---------------------------------------------------------------------------

mcp = FastMCP(APP_NAME, lifespan=_server_lifespan)

# ---------------------------------------------------------------------------
# Health endpoint
# ---------------------------------------------------------------------------

@mcp.custom_route("/health", methods=["GET"])
async def health_endpoint(request):
    """HTTP health check consumed by the dispatcher's port polling."""
    from starlette.responses import JSONResponse
    from ..observability.health import check_health

    return JSONResponse(check_health())

# ---------------------------------------------------------------------------
# Middleware registration (order matters: outermost runs first)
# ---------------------------------------------------------------------------

# [TEMPLATE:BEGIN id=middleware_stack v=1]
# ADOPTER: register middleware in outermost-first order. Each call to
# mcp.add_middleware() appends to the stack. Leave the region empty if
# the server has no middleware.
# Example (uncomment after copying the relevant snippets):
# from PACKAGE_NAME.observability.client_logger import ClientLoggerMiddleware
# from PACKAGE_NAME.config.settings import ProjectActivationMiddleware
# from PACKAGE_NAME.middleware.validation_middleware import ValidationErrorMiddleware
#
# mcp.add_middleware(ValidationErrorMiddleware())   # outermost: catch errors
# mcp.add_middleware(ClientLoggerMiddleware())      # log every tool call
# mcp.add_middleware(ProjectActivationMiddleware()) # innermost: gate access
# [TEMPLATE:END id=middleware_stack]

# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------

# [TEMPLATE:ANCHOR id=domain_tool_imports]
# ADOPTER: import the modules that define your @mcp.tool() functions.
# Importing them here (at module scope) triggers the decorators so tools
# register on the FastMCP instance above. Call new_request_context() at the
# top of each tool function for USL request-correlated tracing:
#
# from PACKAGE_NAME.observability.logging_setup import new_request_context
#
# @mcp.tool()
# async def my_tool(arg: str) -> str:
#     """Tool description."""
#     new_request_context()  # All logs within this call share a request_id
#     ...
from .. import tools  # noqa: E402, F401  -- registers the claude-jsonl-mcp session tools

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _main_inner() -> None:
    """Server startup logic (called by server_entry.py's crash wrapper)."""
    _configure_logging()
    logger.info(f"{APP_NAME} server main() entered (PID {os.getpid()})")

    # The port and exposure checks already ran in the readiness gate.
    host, port = _listen_address()

    # Start the server
    logger.info(f"Starting {APP_NAME} on {host}:{port} (transport=streamable-http)")
    mcp.run(transport="streamable-http", host=host, port=port)


def main() -> None:
    """Server entry point (no crash protection, no readiness gate).

    For service/daemon context, use PACKAGE_NAME.infrastructure.server_entry.main()
    instead -- it catches import errors that would be silent if this
    module fails to load. Without the gate, the port and exposure checks
    run here.
    """
    from ..infrastructure.server_entry import ReadinessFailure
    host, port = _listen_address()
    try:
        _preflight_port_check(host, port)
    except ReadinessFailure as exc:
        sys.exit(exc.exit_code)
    warning = _exposure_warning(host, port)
    if warning:
        logger.warning(warning)
    _main_inner()
