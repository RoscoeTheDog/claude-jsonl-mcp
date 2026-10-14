# [TEMPLATE:FILE id=01KR6N6EVJ6PCFFT337S6W3TYS]
"""Bootstrap commands for OS service lifecycle management.

Provides Typer subcommands for registering, starting, stopping, and
querying the daemon's OS service (Windows Service / launchd / systemd).

FUNCTION NAMES ARE PREFIXED `bootstrap_`; THE COMMAND NAMES ARE NOT.

What the operator types is unchanged -- `APP_NAME bootstrap start` -- because the
verb lives in the decorator, not in the function name. The prefix exists because
this module and the adopter's own daemon module both want to call something
`start`: one starts the OS service, the other starts the MCP server. In separate
modules that is fine, and `CLI_COMMANDS.template.md` shows both shapes side by
side. An adopter that brings the two surfaces into ONE namespace -- which is a
normal thing to do -- silently gets the second definition and loses the first,
with no error at import and no failing test. One adopter hit exactly this and
prefixed these functions locally; upstream now carries the prefix so nobody else
has to discover it.

Do not "tidy" the prefixes away to match the command names. The command names are
already namespaced by their Typer group; the function names are not namespaced by
anything.

Owner ruling 2026-09-25 (by question, after a first verdict taken on a wrong
premise was withdrawn): rename the FUNCTIONS, leave the COMMANDS alone.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""

from __future__ import annotations

from typing import Annotated, Optional

import typer

from . import bootstrap_app
from ._helpers import (
    _check_admin_or_exit,
    _output_json,
    _output_json_error,
)
from ...observability.logging_setup import get_logger
from ...install.installer import get_installer
from ...lifecycle.session_detector import get_active_sessions as _get_active_sessions
from ...template_values import APP_NAME

logger = get_logger(__name__)


@bootstrap_app.command("install")
def bootstrap_install(
    username: Annotated[
        Optional[str],
        typer.Option(
            "--username",
            "-u",
            help="Target username for per-user service (not yet implemented)",
        ),
    ] = None,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            "-f",
            help="Reinstall even if already installed.",
        ),
    ] = False,
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Output result in JSON format.",
        ),
    ] = False,
    _deprecated: bool = False,
) -> None:
    """Register with OS service manager.

    Registers APP_NAME as an OS service and starts it. The daemon will
    automatically start when you log in.
    """
    _check_admin_or_exit(json_output)

    if username:
        logger.warning("--username is not yet implemented, installing for current user")

    try:
        installer = get_installer()
        state = installer.install(force=force)

        if json_output:
            _output_json({
                "status": "installed",
                "state": state.value if hasattr(state, 'value') else str(state),
                "message": f"{APP_NAME} service installed successfully",
            })

        typer.echo(f"{APP_NAME} service installed successfully")

    except Exception as e:
        if json_output:
            _output_json_error(str(e))
        typer.echo(f"Installation failed: {e}")
        raise typer.Exit(1)


@bootstrap_app.command("uninstall")
def bootstrap_uninstall(
    json_output: Annotated[
        bool,
        typer.Option(
            "--json",
            help="Output result in JSON format.",
        ),
    ] = False,
) -> None:
    """Unregister from OS service manager.

    Stops and removes the APP_NAME OS service.
    """
    _check_admin_or_exit(json_output)

    try:
        installer = get_installer()
        installer.stop()
    except Exception:
        pass  # Service may not be running

    try:
        installer = get_installer()
        installer.uninstall()

        if json_output:
            _output_json({"status": "uninstalled"})
        typer.echo(f"{APP_NAME} service uninstalled")
    except Exception as e:
        if json_output:
            _output_json_error(str(e))
        typer.echo(f"Uninstall failed: {e}")
        raise typer.Exit(1)


@bootstrap_app.command("start")
def bootstrap_start(
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Output result in JSON format."),
    ] = False,
) -> None:
    """Start the OS service."""
    try:
        installer = get_installer()
        installer.start()
        if json_output:
            _output_json({"status": "started"})
        typer.echo("Service started")
    except Exception as e:
        if json_output:
            _output_json_error(str(e))
        typer.echo(f"Start failed: {e}")
        raise typer.Exit(1)


@bootstrap_app.command("stop")
def bootstrap_stop(
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Output result in JSON format."),
    ] = False,
) -> None:
    """Stop the OS service."""
    try:
        installer = get_installer()
        installer.stop()
        if json_output:
            _output_json({"status": "stopped"})
        typer.echo("Service stopped")
    except Exception as e:
        if json_output:
            _output_json_error(str(e))
        typer.echo(f"Stop failed: {e}")
        raise typer.Exit(1)


@bootstrap_app.command("status")
def bootstrap_status(
    json_output: Annotated[
        bool,
        typer.Option("--json", help="Output result in JSON format."),
    ] = False,
) -> None:
    """Show OS service and session state."""
    try:
        installer = get_installer()
        state = installer.status()

        sessions = []
        try:
            sessions = _get_active_sessions()
        except Exception:
            pass

        if json_output:
            _output_json({
                "service_state": state.value if hasattr(state, 'value') else str(state),
                "sessions": sessions,
            })

        typer.echo(f"{APP_NAME} Bootstrap Status")
        typer.echo("=" * 40)
        typer.echo("\nOS Service:")
        typer.echo(f"  State:       {state}")
        typer.echo(f"\nActive Sessions: {len(sessions)}")
        for s in sessions:
            typer.echo(f"  {s}")

    except Exception as e:
        if json_output:
            _output_json_error(str(e))
        typer.echo(f"Status check failed: {e}")
        raise typer.Exit(1)
