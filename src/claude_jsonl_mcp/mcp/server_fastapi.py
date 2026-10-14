# [TEMPLATE:FILE id=01KR6N6EQTF3G1H28BMND4VH44]
"""Hybrid FastAPI + MCP server entry point.

Use this snippet instead of server.py when your daemon needs REST API routes
(e.g., /api/v1/health, /api/v1/decode) alongside the MCP endpoint at /mcp.

Architecture:
    FastAPI app (owns uvicorn, lifespan, REST routes)
      +-- mount("/mcp", FastMCP.http_app())  # MCP streamable-http endpoint
      +-- include_router(api_router)          # REST API routes at /api/v1/*

Key difference from server.py:
    server.py uses mcp.run() which owns the ASGI server internally.
    server_fastapi.py creates a FastAPI app, mounts FastMCP as a sub-app,
    and runs uvicorn directly. This allows REST routes and MCP to coexist
    on the same port.

Lifespan:
    FastMCP.http_app() returns a StarletteWithLifespan that has its own
    lifespan context. This snippet nests it inside the FastAPI lifespan
    so both run correctly. Do NOT use the removed
    fastmcp.utilities.lifespan.combine_lifespans (deleted in fastmcp 2.x).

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
from ..template_values import APP_NAME, DEFAULT_PORT, PACKAGE_NAME, SERVER_PACKAGE

# Windows: Use WindowsSelectorEventLoopPolicy to prevent ProactorEventLoop
# issues. Must be set BEFORE importing fastmcp, which interacts with the
# event loop at import time and hangs with ProactorEventLoop on some versions.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

import uvicorn
from fastapi import FastAPI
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
    return settings.daemon.host, settings.daemon.port or DEFAULT_PORT


def _preflight_port_check(host: str, port: int) -> None:
    """Verify the port is available for binding.

    Raises ReadinessFailure with exit_code 48 (conventional EADDRINUSE) if the
    port is occupied: the gate reports it and exits 48 when it is the only refusal.
    """
    from ..infrastructure.server_entry import ReadinessFailure
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind((host, port))
    except OSError as exc:
        _configure_logging()  # the gate runs before _main_inner() configures it
        logger.error(f"Port {port} already in use on {host}: {exc}")
        raise ReadinessFailure(f"port {port} already in use on {host}: {exc}",
                               remedy="stop the process holding the port, or set "
                               "daemon.port to a free one", exit_code=48) from exc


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
# FastAPI lifespan (startup/shutdown for application resources)
# ---------------------------------------------------------------------------

@contextlib.asynccontextmanager
async def _app_lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application startup/shutdown hook.

    Wire up your upstream clients, caches, and background services here.
    This runs OUTSIDE the FastMCP lifespan -- if you need both, the
    combined lifespan in create_app() nests them correctly.

    Adopter code lives in two marker regions: `lifespan_startup` (runs
    before yield) and `lifespan_shutdown` (runs in finally). The opening
    log line and drain_logs() call are template-owned.
    """
    logger.info(f"Starting {APP_NAME}")
    # [TEMPLATE:BEGIN id=lifespan_startup v=1]
    # ADOPTER: initialize upstream clients, caches, and background services.
    # Assign long-lived handles to app.state.* for access from routes.
    # Example:
    # client = HttpClient(base_url)
    # await client.__aenter__()
    # app.state.client = client
    # [TEMPLATE:END id=lifespan_startup]

    try:
        yield
    finally:
        logger.info(f"Shutting down {APP_NAME}")
        # [TEMPLATE:BEGIN id=lifespan_shutdown v=1]
        # ADOPTER: clean up domain services in reverse startup order.
        # This block runs before the template-owned drain_logs() call.
        # Example:
        # await client.__aexit__(None, None, None)
        # [TEMPLATE:END id=lifespan_shutdown]

        # Flush loguru async queue to ensure no log messages are lost (USL)
        from ..observability.logging_setup import drain_logs
        drain_logs()

# ---------------------------------------------------------------------------
# FastMCP instance
# ---------------------------------------------------------------------------

mcp = FastMCP(APP_NAME)

# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------

# [TEMPLATE:ANCHOR id=domain_tool_imports]
# ADOPTER: import the modules that define your @mcp.tool() functions.
# Importing them here (at module scope) triggers the decorators so tools
# register on the FastMCP instance above. Call new_request_context() at
# the top of each tool function for USL request-correlated tracing:
#
# from PACKAGE_NAME.observability.logging_setup import new_request_context
#
# @mcp.tool()
# async def my_tool(arg: str) -> str:
#     """Tool description."""
#     new_request_context()  # All logs within this call share a request_id
#     ...

# ---------------------------------------------------------------------------
# REST API routes (adopter adds their own routers)
# ---------------------------------------------------------------------------

# [TEMPLATE:ANCHOR id=domain_routers]
# ADOPTER: define your FastAPI routers at module scope. Include them inside
# create_app() via the `router_registration` region below.
# Example:
# from fastapi import APIRouter
# api_router = APIRouter(prefix="/api/v1")
#
# @api_router.get("/health")
# async def health():
#     return {"status": "healthy"}

# ---------------------------------------------------------------------------
# Application factory
# ---------------------------------------------------------------------------

def create_app() -> FastAPI:
    """Create the hybrid FastAPI + FastMCP application.

    Mounts the FastMCP ASGI app at /mcp so the MCP endpoint coexists
    with REST routes on the same port.

    Returns:
        Configured FastAPI application with MCP mounted at /mcp.
    """
    # Create MCP ASGI sub-app (path="/" since we mount at /mcp below)
    mcp_asgi_app = mcp.http_app(path="/")

    # Nest FastAPI lifespan and FastMCP lifespan together.
    # FastMCP.http_app() returns StarletteWithLifespan with its own lifespan.
    # We nest it inside the app lifespan so both startup/shutdown hooks run.
    #
    # NOTE: Do NOT use fastmcp.utilities.lifespan.combine_lifespans --
    # that module was removed in fastmcp 2.x.
    mcp_lifespan = mcp_asgi_app.lifespan

    @contextlib.asynccontextmanager
    async def combined_lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with _app_lifespan(app):
            if mcp_lifespan is not None:
                async with mcp_lifespan(app):
                    yield
            else:
                yield

    fastapi_app = FastAPI(
        title=APP_NAME,
        description=f"{APP_NAME} daemon service. MCP endpoint at /mcp.",
        lifespan=combined_lifespan,
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )

    # [TEMPLATE:BEGIN id=router_registration v=1]
    # ADOPTER: include FastAPI routers defined at module scope (see the
    # `domain_routers` anchor above). Routers are mounted in declaration order.
    # Example:
    # fastapi_app.include_router(api_router)
    # [TEMPLATE:END id=router_registration]

    # Mount MCP at /mcp (streamable-http transport)
    fastapi_app.mount("/mcp", mcp_asgi_app)

    return fastapi_app


# Create the application instance (imported by uvicorn as module:app)
app = create_app()

# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _main_inner() -> None:
    """Server startup logic (called by server_entry.py's crash wrapper)."""
    _configure_logging()
    logger.info(f"{APP_NAME} server main() entered (PID {os.getpid()})")

    # The port and exposure checks already ran in the readiness gate.
    host, port = _listen_address()

    # Start uvicorn with the FastAPI app
    logger.info(f"Starting {APP_NAME} on {host}:{port} (transport=streamable-http)")
    uvicorn.run(
        f"{PACKAGE_NAME}.{SERVER_PACKAGE}.server:app" if SERVER_PACKAGE
        else f"{PACKAGE_NAME}.server:app",
        host=host,
        port=port,
        log_level="info",
        reload=False,
    )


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
