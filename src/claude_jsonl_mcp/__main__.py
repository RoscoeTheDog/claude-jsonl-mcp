# [TEMPLATE:FILE id=01KR6N6EJ874TX7HTY5WW5CVKP]
"""Entry point for python -m PACKAGE_NAME.

Enables: python -m PACKAGE_NAME
Which invokes the Typer CLI app.

NOTE: This is for developer/CLI use only. The daemon dispatcher
uses 'python -c "from PACKAGE_NAME.infrastructure.server_entry import main; main()"'
to launch workers via crash-protected entry point. Do NOT use
'python -m' for daemon worker launch.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""
from .infrastructure.cli import app

if __name__ == "__main__":
    app()
