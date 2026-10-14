# [TEMPLATE:FILE id=01KR6N6ER7TJDQT919YNJAHCWQ]
"""
3-tier JSONL tool call log for MCP tool calls (ADR-022 companion).

Writes structured JSONL tool call entries to up to three log tiers
(the tier files keep their pre-rename name, audit.log):
- User tier:    get_logs_dir()/audit.log          (always active when enabled)
- Project tier: .APP_NAME/audit.log in cwd    (if log_to_project=True)
- System tier:  platform system-wide log dir     (if log_to_global=True)

The transport-neutral part lives here. The FastMCP middleware that
wires this into tool-call interception lives in
server/mcp/tool_call_middleware.py (co-located with other FastMCP-coupled
components).

Usage:
    from PACKAGE_NAME.observability.tool_call_logger import ToolCallLogger
    from PACKAGE_NAME.mcp.tool_call_middleware import ToolCallMiddleware
    from PACKAGE_NAME.config.settings import ToolCallLogConfig

    tool_call_logger = ToolCallLogger(ToolCallLogConfig(enabled=True))
    tool_call_middleware = ToolCallMiddleware(tool_call_logger)
    mcp.add_middleware(tool_call_middleware)

Consumes ToolCallLogConfig from server/config/settings.py (decoupled from
ClientLoggerConfig so adopters can toggle the tool call log and client
logging independently).

Redaction (always on): log_entry() is the one place this log is written, so it is
where the entry is redacted (log_redaction.py). With include_args on (the default)
arguments are logged, and a secret anywhere in the entry is written as
<<REDACTED:{rule}:len={n}>>, with rule, field and length under "redactions".
Construction raises RedactionUnavailable when the content scanner is missing or
does not detect, after writing one REDACTION_UNAVAILABLE event to every tier file.
"""

import json
import sys
from pathlib import Path
from typing import Any

from ..config.settings import ToolCallLogConfig
from ..infrastructure.paths import get_logs_dir
from ..template_values import APP_NAME
from .log_redaction import REDACTIONS_KEY, RedactionUnavailable, get_redactor, record_unavailable


def _get_system_logs_dir() -> Path:
    """Return platform-specific system-wide log directory."""
    if sys.platform == "win32":
        import os
        program_data = Path(os.environ.get("ProgramData", "C:\\ProgramData"))
        return program_data / APP_NAME / "logs"
    elif sys.platform == "darwin":
        return Path(f"/Library/Logs/{APP_NAME}")
    else:
        return Path(f"/var/log/{APP_NAME}")


class ToolCallLogger:
    """Writes JSONL tool call entries to configured log tiers.

    Transport-neutral: knows nothing about FastMCP, HTTP, or the
    incoming tool-call format. See server/mcp/tool_call_middleware.py
    for the FastMCP integration layer.
    """

    def __init__(self, config: ToolCallLogConfig) -> None:
        self.config = config
        self._tier_paths: list[Path] = self._resolve_tiers()
        # Built (and self-tested) at construction, so a broken detector stops startup --
        # after each tier file records the REDACTION_UNAVAILABLE event.
        try:
            self._redactor = get_redactor()
        except RedactionUnavailable as exc:
            for log_path in self._tier_paths:
                record_unavailable(log_path, exc)
            raise

    def _resolve_tiers(self) -> list[Path]:
        """Return list of log file paths for all active tiers."""
        paths: list[Path] = []
        # User tier: always active when enabled
        paths.append(get_logs_dir() / "audit.log")
        # Project tier: cwd/.APP_NAME/audit.log
        if self.config.log_to_project:
            paths.append(Path.cwd() / f".{APP_NAME}" / "audit.log")
        # System/global tier
        if self.config.log_to_global:
            paths.append(_get_system_logs_dir() / "audit.log")
        return paths

    async def log_entry(self, entry: dict[str, Any]) -> None:
        """Serialize entry as JSONL and append to all active tier files.

        One tier failing (permission denied, disk full, etc.) must
        not block writes to the other tiers. Each tier is independent.

        The entry is redacted first; the caller's dict is never modified.
        """
        entry, redactions = self._redactor.redact_mapping(entry)
        if redactions:
            entry = {**entry, REDACTIONS_KEY: redactions}
        line = json.dumps(entry, default=str) + "\n"
        for log_path in self._tier_paths:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                # One tier failing must not block others
                pass
