# [TEMPLATE:FILE id=01KR6N6EW1BPY2RMP5SRFQ74QA]
"""CLI entry point for daemon management using Typer.

Provides the command-line interface for managing the daemon:

Bootstrap Commands (OS Service Lifecycle):
  APP_NAME bootstrap install     Register as OS service and start
  APP_NAME bootstrap uninstall   Stop and remove from OS services
  APP_NAME bootstrap start       Start the registered OS service
  APP_NAME bootstrap stop        Stop the OS service
  APP_NAME bootstrap status      Show OS service status

Daemon Commands (MCP Server Control):
  APP_NAME daemon start          Enable MCP daemon in config
  APP_NAME daemon stop           Disable MCP daemon in config
  APP_NAME daemon status         Show MCP server health and port
  APP_NAME daemon logs           View daemon log files

No top-level aliases. install and uninstall are reached through the bootstrap
group above, and are deliberately not also exposed bare:

  - This docstring advertised "APP_NAME install" and "APP_NAME uninstall" as
    convenience aliases from the first commit of this layout. They were never
    implemented -- no @app.command("install") has ever existed here -- so the
    help text promised commands that error out. Removed rather than built.
  - Building them would put service verbs back at the top level, which is the
    collision this package is shaped to avoid: an adopter whose own program has
    an install command would then have two meanings for one word. The verbs are
    grouped for that reason (bootstrap install vs daemon start), and the
    bootstrap FUNCTIONS carry a bootstrap_ prefix for the same reason one level
    down -- see cli/bootstrap.py.

Log Query:
  APP_NAME logs                  Query unified JSONL logs (USL)

Reveal Buffer (the bounded raw copy; off unless reveal_buffer.retention_minutes is set):
  APP_NAME reveal-buffer export  Retained entries as JSON lines, REDACTED (--reveal: raw)
  APP_NAME reveal-buffer rescan  What the current rules catch that write-time redaction missed

Dependencies:
    typer>=0.9, rich>=13.0 (optional for enhanced output)

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

import io
import sys
from typing import Annotated, Optional

import typer
from ...template_values import APP_NAME, PACKAGE_NAME

# Ensure stdout can handle unicode (Windows terminals default to cp1252)
if sys.stdout and sys.stdout.encoding != "utf-8":
    try:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    except Exception:
        pass

from ... import __version__
from ...observability.logging_setup import get_logger, setup_logging

# Configure logging for CLI context (console only, domain-only, no file)
setup_logging(
    package_name=PACKAGE_NAME,
    console_level="INFO",
    log_to_console=True,
    log_to_file=False,
    console_domain_only=True,
)
logger = get_logger(__name__)

# =============================================================================
# Typer App Configuration
# =============================================================================

app = typer.Typer(
    name=APP_NAME,
    help=f"{APP_NAME} - MCP daemon service",
    no_args_is_help=True,
)

daemon_app = typer.Typer(
    help="Daemon management commands",
    no_args_is_help=True,
)

bootstrap_app = typer.Typer(
    help="OS service lifecycle management (install/uninstall/start/stop)",
    no_args_is_help=True,
)

config_app = typer.Typer(
    help="Configuration management commands",
    no_args_is_help=True,
)

reveal_buffer_app = typer.Typer(
    help="Read the reveal buffer (redacted unless --reveal) and re-scan it with the current rules",
    no_args_is_help=True,
)

app.add_typer(daemon_app, name="daemon")
app.add_typer(bootstrap_app, name="bootstrap")
app.add_typer(config_app, name="config")
app.add_typer(reveal_buffer_app, name="reveal-buffer")

# =============================================================================
# Version Callback
# =============================================================================


def version_callback(value: bool) -> None:
    """Display version and exit if --version is passed."""
    if value:
        typer.echo(f"{APP_NAME} version {__version__}")
        raise typer.Exit()


@app.callback()
def main_callback(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=version_callback,
            is_eager=True,
            help="Show version and exit.",
        ),
    ] = False,
    no_interactive: Annotated[
        bool,
        typer.Option(
            "--no-interactive",
            "-n",
            help="Disable interactive prompts for automation.",
        ),
    ] = False,
) -> None:
    """MCP daemon service."""
    from . import _helpers
    _helpers._no_interactive = no_interactive


# =============================================================================
# Top-Level Commands
# =============================================================================


@app.command("version")
def version_command() -> None:
    """Show version information."""
    typer.echo(f"{APP_NAME} version {__version__}")


@app.command("logs")
def logs_command(
    level: Annotated[
        Optional[str],
        typer.Option("--level", "-l", help="Minimum log level (DEBUG, INFO, WARNING, ERROR)"),
    ] = None,
    module: Annotated[
        Optional[str],
        typer.Option("--module", "-m", help="Filter by module name prefix"),
    ] = None,
    request_id: Annotated[
        Optional[str],
        typer.Option("--request-id", "-r", help="Filter by request ID (causal chain)"),
    ] = None,
    tail: Annotated[
        Optional[int],
        typer.Option("--tail", "-n", help="Show last N matching records"),
    ] = None,
    last: Annotated[
        Optional[str],
        typer.Option("--last", help="Show logs from last duration (e.g., 5m, 1h, 30s)"),
    ] = None,
    count_by_module: Annotated[
        bool,
        typer.Option("--count-by-module", help="Count records per module"),
    ] = False,
    count_by_level: Annotated[
        bool,
        typer.Option("--count-by-level", help="Count records per level"),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Output as JSON"),
    ] = False,
) -> None:
    """Query unified JSONL log files for debugging.

    Supports filtering by level, module, request ID, and time range.
    Designed for AI-agent-assisted debugging workflows (USL).
    """
    from .log_tools import query_logs, format_record_text, _get_default_log_path, _parse_duration
    import json as json_mod

    log_file = _get_default_log_path()
    if not log_file.exists():
        typer.echo(f"Log file not found: {log_file}")
        raise typer.Exit(1)

    last_td = _parse_duration(last) if last else None

    result = query_logs(
        log_file=log_file,
        level=level,
        module=module,
        request_id=request_id,
        tail=tail,
        count_by_module=count_by_module,
        count_by_level=count_by_level,
        last=last_td,
    )

    if count_by_module or count_by_level:
        if json_output:
            typer.echo(json_mod.dumps(result, indent=2))
        else:
            for key, count in result.items():
                typer.echo(f"  {key}: {count}")
    elif json_output:
        typer.echo(json_mod.dumps(result, indent=2, default=str))
    else:
        for rec in result:
            typer.echo(format_record_text(rec))


@reveal_buffer_app.command("export")
def reveal_buffer_export_command(
    reveal: Annotated[
        bool,
        typer.Option("--reveal", help="Print RAW values. Without it every entry is redacted."),
    ] = False,
    last: Annotated[
        Optional[str],
        typer.Option("--last", help="Only entries from the last duration (e.g., 5m, 1h)"),
    ] = None,
) -> None:
    """Export the retained entries as JSON lines, redacted by the current rules."""
    from .log_tools import reveal_buffer_export

    raise typer.Exit(reveal_buffer_export(reveal=reveal, last=last))


@reveal_buffer_app.command("rescan")
def reveal_buffer_rescan_command(
    last: Annotated[
        Optional[str],
        typer.Option("--last", help="Only entries from the last duration (e.g., 5m, 1h)"),
    ] = None,
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Output as JSON"),
    ] = False,
) -> None:
    """Report what the current rules catch that the redaction at write time missed."""
    from .log_tools import reveal_buffer_rescan

    raise typer.Exit(reveal_buffer_rescan(last=last, json_output=json_output))


# =============================================================================
# Import subcommand modules (registers commands on bootstrap_app, daemon_app, etc.)
# =============================================================================

# Template-owned: bootstrap commands ship with every adopter.
from . import bootstrap  # noqa: E402, F401

# [TEMPLATE:BEGIN id=domain_command_imports v=1]
# ADOPTER: import domain command modules here. Each imported module must
# register its commands on one of the Typer sub-apps (daemon_app,
# config_app, or app itself) at import time via @<app>.command decorators.
# Example:
# from . import daemon   # noqa: E402, F401
# from . import config   # noqa: E402, F401
# from . import setup    # noqa: E402, F401
from . import daemon   # noqa: E402, F401  -- daemon start/stop/restart/status/logs
from . import config   # noqa: E402, F401  -- config init/show/edit/validate
from . import setup    # noqa: E402, F401  -- setup wizard
from . import hooks    # noqa: E402, F401  -- heartbeat/OTel hook install
from . import install  # noqa: E402, F401  -- quick-install / uninstall
# [TEMPLATE:END id=domain_command_imports]


# =============================================================================
# Entry point
# =============================================================================

def app_main() -> None:
    """CLI entry point (called by pyproject.toml [project.scripts])."""
    app()


def main() -> None:
    """Alias for app_main (backward compat)."""
    app_main()
