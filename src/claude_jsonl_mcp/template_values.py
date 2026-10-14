# [TEMPLATE:FILE id=01M2VSWA5A261ASPCVPNW9S6X5]
"""Adopter values for the daemon-service snippets -- the ONE substituted code file.

Every other python snippet is byte-identical between canon and every adopter: it
imports these names instead of carrying a substituted copy of them. This module is
rendered ONCE at adoption (the ``@TOKEN@`` defaults below are replaced by the codec
``@([A-Z][A-Z0-9_]*)@``), then owned by the adopter -- PULL never overwrites the
SKELETON region, PUSH never carries it upstream.

Package modules import it relative to their own depth (``from ..template_values import
APP_NAME``). Standalone scripts under ``scripts/`` load it BY PATH (``src/<pkg>/
template_values.py``) so they stay stdlib-only and never import the package.

Names (the canonical placeholder set; ``components/templates/daemon-service/CLAUDE.md``
"Placeholders" is the table of record):
    APP_NAME              lowercase-hyphenated app name (service name = f"{APP_NAME}-daemon")
    PACKAGE_NAME          python package name (underscores)
    DEFAULT_PORT          default daemon port
    CONFIG_PATH           platform config path pattern for the port-discovery manifest
    SERVER_PACKAGE        subpackage holding the server module ("mcp"), or "" when the module
                          sits directly under the package root
    SERVER_MODULE         server boot module inside SERVER_PACKAGE ("server" or "server_fastapi")
    RUNTIME_NAME, RUNTIME_CANDIDATES, RUNTIME_INSTALL_URL, VERSION_CMD, INVOKE_CMD
                          the five launcher values the installer renders into
                          scripts/setup.bat and scripts/setup.sh
"""
from __future__ import annotations

# [TEMPLATE:SKELETON id=values v=2]
APP_NAME: str = "claude-jsonl-mcp"
PACKAGE_NAME: str = "claude_jsonl_mcp"
DEFAULT_PORT: int = int("8422")
CONFIG_PATH: str = "$LOCALAPPDATA/claude-jsonl-mcp/config/config.json"
SERVER_PACKAGE: str = "mcp"
SERVER_MODULE: str = "server"

# Launcher values (rendered into scripts/setup.bat + scripts/setup.sh by the installer;
# never imported by the daemon itself).
RUNTIME_NAME: str = "Python"
RUNTIME_CANDIDATES: str = "python3 python"
RUNTIME_INSTALL_URL: str = "https://python.org"
VERSION_CMD: str = "--version"
INVOKE_CMD: str = "-m installer"
# [TEMPLATE:END id=values]

SERVICE_NAME: str = f"{APP_NAME}-daemon"

__all__ = [
    "APP_NAME", "PACKAGE_NAME", "DEFAULT_PORT", "CONFIG_PATH", "SERVER_PACKAGE", "SERVER_MODULE",
    "RUNTIME_NAME", "RUNTIME_CANDIDATES", "RUNTIME_INSTALL_URL", "VERSION_CMD", "INVOKE_CMD",
    "SERVICE_NAME",
]
