"""Command-line interface for claude-jsonl-mcp."""

import typer

from .. import __version__

app = typer.Typer(
    name="claude-jsonl-mcp",
    help="MCP server for Claude Code session files",
    no_args_is_help=True,
)


@app.command()
def version():
    """Show version information."""
    typer.echo(f"claude-jsonl-mcp {__version__}")


# Import and register subcommands from install.py
from .install import quick_install, uninstall

app.command(name="quick-install")(quick_install)
app.command(name="uninstall")(uninstall)


# Conditionally import future subcommands (stories 7-9)
# These will be added as they are implemented
try:
    from .bootstrap import app as bootstrap_app
    app.add_typer(bootstrap_app, name="bootstrap")
except ImportError:
    pass

try:
    from .daemon import app as daemon_app
    app.add_typer(daemon_app, name="daemon")
except ImportError:
    pass

try:
    from .config import app as config_app
    app.add_typer(config_app, name="config")
except ImportError:
    pass

try:
    from .setup import app as setup_app
    app.add_typer(setup_app, name="setup")
except ImportError:
    pass

try:
    from .hooks import app as hooks_app
    app.add_typer(hooks_app, name="hooks")
except ImportError:
    pass


__all__ = ["app"]
