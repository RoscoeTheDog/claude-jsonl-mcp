# [TEMPLATE:FILE id=01KR6N6ERHK5EEG6PRS9SJPRVR]
"""3-Tier Hierarchical Client Logging (ADR-022, ADR-023).

Provides client logging to three tiers:
  1. Project: {project}/.APP_NAME/logs/client.log
  2. User:    {USER_LOGS_DIR}/client.log
  3. System:  {SHARED_DIR}/logs/client.log

Uses loguru sinks with serialize=True (JSONL) and enqueue=True (ADR-005).
Filter key: client_log=True in record["extra"] separates client logs from operational logs.
Every sink's filter also REDACTS the record (log_redaction.py) -- the sink's own guarantee,
independent of setup_logging()'s patcher. With include_args on (the default) arguments are
logged, and a secret in one is written as <<REDACTED:{rule}:len={n}>> with its field and
length under extra.redactions. Construction raises RedactionUnavailable when the content
scanner is missing or does not detect, after writing one REDACTION_UNAVAILABLE event.
A client.log that fails MID-RUN is held and retried exactly like setup_logging()'s file sink
(logging_setup.ResilientSink): records held in memory, the file reopened, a graceful stop
asked for only if it never recovers.

Session context (session_id, client_id, request_id) is extracted directly
from FastMCP's MiddlewareContext.fastmcp_context (ADR-023). Project root
is read via a get_project_root callable passed to ClientLoggerMiddleware.

Integration:
  - ClientLoggerMiddleware wraps every tool call (FastMCP Middleware)
  - ClientLogger.set_project() called from activate_project tool
  - ClientLoggerConfig in Settings controls behavior

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger
from pydantic import BaseModel

# Import path resolver - adjust for your package structure
from ..infrastructure.paths import get_logs_dir, get_shared_dir
from ..template_values import APP_NAME
from .log_redaction import RedactionUnavailable, get_redactor, record_unavailable
from .logging_setup import (SINK_FAILED_EVENT, ResilientSink, SinkRetryPolicy, _LoguruFileSink,
                            _report_sink_event)

# --- Configuration ---


class ClientLoggerConfig(BaseModel):
    """Client logger configuration."""
    enabled: bool = True
    log_to_project: bool = True
    log_to_global: bool = True
    include_args: bool = True
    include_details: bool = True


# --- Client Log Entry ---


@dataclass
class ClientLogEntry:
    """Structured client log entry."""
    timestamp: str  # ISO 8601 UTC
    tool_name: str
    result_status: str  # "success" | "error" | "ok" | "empty"
    duration_ms: int
    session_id: str = "unknown"
    client_id: Optional[str] = None
    request_id: str = "unknown"
    project_root: Optional[str] = None
    args_summary: dict[str, Any] = field(default_factory=dict)
    result_code: Optional[str] = None
    details: Optional[dict[str, Any]] = None


# --- Sink Filter ---


def _client_log_filter(record: dict) -> bool:
    """Only pass records with client_log=True in extra."""
    return record["extra"].get("client_log", False)


# --- Client Logger ---

# Rotation/retention defaults per tier
_PROJECT_ROTATION = "5 MB"
_PROJECT_RETENTION = "14 days"
_USER_ROTATION = "10 MB"
_USER_RETENTION = "30 days"
_SYSTEM_ROTATION = "10 MB"
_SYSTEM_RETENTION = "90 days"

PROJECT_CLIENT_LOG_DIR = f'.{APP_NAME}'


class ClientLogger:
    """Manages 3-tier client logging sinks.

    Usage:
        cl = ClientLogger(config, user_log_dir, system_log_dir)
        cl.set_project(project_root)  # on activate_project
        cl.log(entry)                 # per tool call
        cl.close()                    # on shutdown
    """

    def __init__(
        self,
        config: ClientLoggerConfig,
        user_log_dir: Optional[Path] = None,
        system_log_dir: Optional[Path] = None,
        *,
        sink_retry: Optional[SinkRetryPolicy] = None,
        on_sink_unrecoverable: Optional[Callable[[], None]] = None,
    ):
        """sink_retry / on_sink_unrecoverable: as setup_logging()'s, for every client.log sink."""
        self._config = config
        self._sink_ids: list[int] = []
        self._project_sink_id: Optional[int] = None
        self._sink_retry = sink_retry
        self._on_sink_unrecoverable = on_sink_unrecoverable

        if not config.enabled:
            return

        # Built (and self-tested) before any sink exists: a broken detector fails here, at
        # startup, not on the first tool call -- after the REDACTION_UNAVAILABLE event reaches
        # each file this constructor would have opened.
        try:
            self._filter = get_redactor().loguru_filter(_client_log_filter)
        except RedactionUnavailable as exc:
            if config.log_to_global:
                for tier_dir in (user_log_dir or get_logs_dir(),
                                 system_log_dir or (get_shared_dir() / "logs")):
                    record_unavailable(tier_dir / "client.log", exc)
            raise

        # User-tier sink (always active when enabled + log_to_global)
        if config.log_to_global:
            log_dir = user_log_dir or get_logs_dir()
            log_dir.mkdir(parents=True, exist_ok=True)
            sid = self._add_sink(log_dir / "client.log", _USER_ROTATION, _USER_RETENTION)
            self._sink_ids.append(sid)

            # System-tier sink (best-effort, PermissionError is non-fatal)
            sys_log_dir = system_log_dir or (get_shared_dir() / "logs")
            try:
                sys_log_dir.mkdir(parents=True, exist_ok=True)
                sid = self._add_sink(sys_log_dir / "client.log", _SYSTEM_ROTATION,
                                     _SYSTEM_RETENTION)
                self._sink_ids.append(sid)
            except PermissionError:
                logger.debug("System-tier client logging sink unavailable (permission denied)")

    def _add_sink(self, path: Path, rotation: str, retention: str) -> int:
        """Add one client.log sink; a write that fails mid-run is held and retried (ResilientSink).

        A file that cannot be opened still raises here, as the plain path sink did.
        """
        options: dict[str, Any] = dict(filter=self._filter, serialize=True, enqueue=True)
        if _LoguruFileSink is None:
            _report_sink_event(SINK_FAILED_EVENT, "this loguru has no loguru._file_sink.FileSink: "
                               "client.log is NOT held and retried if it fails mid-run")
            return logger.add(path, rotation=rotation, retention=retention, **options)
        target = str(path)

        def _open_file_sink(delay: bool) -> Any:
            return _LoguruFileSink(target, rotation=rotation, retention=retention, delay=delay)

        return logger.add(
            ResilientSink(_open_file_sink, policy=self._sink_retry,
                          on_unrecoverable=self._on_sink_unrecoverable),
            colorize=False, **options)

    def set_project(self, project_root: Optional[Path]) -> None:
        """Add or remove the project-tier sink.

        Called from the activate_project tool when a project is activated
        or deactivated.

        Args:
            project_root: Path to the project root, or None to deactivate.
        """
        # Remove existing project sink
        if self._project_sink_id is not None:
            try:
                logger.remove(self._project_sink_id)
            except ValueError:
                pass
            self._project_sink_id = None

        if not self._config.enabled or not self._config.log_to_project:
            return

        if project_root is None:
            return

        project_log_dir = project_root / PROJECT_CLIENT_LOG_DIR / "logs"
        project_log_dir.mkdir(parents=True, exist_ok=True)
        self._project_sink_id = self._add_sink(project_log_dir / "client.log",
                                               _PROJECT_ROTATION, _PROJECT_RETENTION)

    def log(self, entry: ClientLogEntry) -> None:
        """Emit an client log entry to all active sinks.

        Args:
            entry: The structured client log entry to log.
        """
        if not self._config.enabled:
            return

        extra: dict[str, Any] = {
            "client_log": True,
            "timestamp": entry.timestamp,
            "tool_name": entry.tool_name,
            "result_status": entry.result_status,
            "duration_ms": entry.duration_ms,
            "session_id": entry.session_id,
            "client_id": entry.client_id,
            "request_id": entry.request_id,
            "project_root": entry.project_root,
            "result_code": entry.result_code,
        }
        if self._config.include_args:
            extra["args_summary"] = entry.args_summary
        if self._config.include_details and entry.details is not None:
            extra["details"] = entry.details

        logger.bind(**extra).info(
            "client_log: {tool} -> {status} ({duration_ms}ms)",
            tool=entry.tool_name,
            status=entry.result_status,
            duration_ms=entry.duration_ms,
        )

    def close(self) -> None:
        """Remove all client logging sinks (for shutdown or testing)."""
        if self._project_sink_id is not None:
            try:
                logger.remove(self._project_sink_id)
            except ValueError:
                pass
            self._project_sink_id = None
        for sid in self._sink_ids:
            try:
                logger.remove(sid)
            except ValueError:
                pass
        self._sink_ids.clear()


# --- Helpers ---

# Large-content arg keys that get truncated in client log entries
_TRUNCATE_ARG_KEYS: frozenset[str] = frozenset({"content"})
_TRUNCATE_THRESHOLD = 200


def _extract_args_summary(
    args: dict,
    truncate_keys: frozenset[str] | None = None,
    truncate_threshold: int = _TRUNCATE_THRESHOLD,
) -> dict:
    """Extract loggable args, truncating large content values.

    Args:
        args: Raw tool arguments.
        truncate_keys: Keys whose string values should be truncated.
            Defaults to {"content"}.
        truncate_threshold: Maximum character length before truncation.

    Returns:
        Copy of args with large values replaced by "<N chars>".
    """
    keys = truncate_keys if truncate_keys is not None else _TRUNCATE_ARG_KEYS
    summary = dict(args)
    for key in keys:
        if key in summary and isinstance(summary[key], str) and len(summary[key]) > truncate_threshold:
            summary[key] = f"<{len(summary[key])} chars>"
    return summary


def _parse_tool_result(result: "ToolResult") -> tuple[str, str | None, dict | None]:
    """Extract status/code/details from a ToolResult.

    Attempts to parse the first text content as JSON to extract
    structured status information. Falls back to "ok" for non-JSON
    or empty results.

    Args:
        result: The FastMCP ToolResult from the tool call.

    Returns:
        Tuple of (result_status, error_code, details).
    """
    if not result.content:
        return ("empty", None, None)
    first = result.content[0]
    text = first.text if hasattr(first, "text") else str(first)
    try:
        data = json.loads(text)
        status = data.get("status", "ok") if isinstance(data, dict) else "ok"
        error_code = data.get("error_code") if isinstance(data, dict) else None
        details: dict = {}
        if isinstance(data, dict):
            for key in ("exit_code", "matched_pattern", "task_id"):
                if key in data:
                    details[key] = data[key]
        return (status, error_code, details or None)
    except (json.JSONDecodeError, TypeError, IndexError):
        return ("ok", None, None)


# --- Client Logger Middleware ---


from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.tool import ToolResult


class ClientLoggerMiddleware(Middleware):
    """FastMCP middleware that automatically logs every tool call.

    Extracts session context (session_id, client_id, request_id) directly
    from FastMCP's MiddlewareContext.fastmcp_context (ADR-023). Project root
    is read via an optional get_project_root callable.

    Usage:
        client_logger = ClientLogger(config, user_log_dir, system_log_dir)
        mcp = FastMCP(APP_NAME)
        mcp.add_middleware(ClientLoggerMiddleware(
            client_logger=client_logger,
            get_project_root=lambda: _active_project_root,
        ))
    """

    def __init__(
        self,
        *,
        client_logger: ClientLogger,
        get_project_root: Callable[[], Path | None] | None = None,
        truncate_keys: frozenset[str] | None = None,
        truncate_threshold: int = _TRUNCATE_THRESHOLD,
    ):
        """Initialize the client logger middleware.

        Args:
            client_logger: The ClientLogger instance to emit entries to.
            get_project_root: Optional callable returning the active project
                root Path. Used to populate project_root in client log entries.
                If not provided, project_root defaults to None.
            truncate_keys: Keys whose string values should be truncated
                in args_summary. Defaults to {"content"}.
            truncate_threshold: Maximum character length before truncation.
        """
        self._logger = client_logger
        self._get_project_root = get_project_root
        self._truncate_keys = truncate_keys
        self._truncate_threshold = truncate_threshold

    async def on_call_tool(
        self,
        context: MiddlewareContext,
        call_next: CallNext,
    ) -> ToolResult:
        start = time.monotonic()

        # Extract session info from FastMCP context (ADR-023)
        session_id = "unknown"
        client_id = None
        request_id = "unknown"
        if context.fastmcp_context:
            try:
                session_id = context.fastmcp_context.session_id
            except Exception:
                pass
            client_id = getattr(context.fastmcp_context, "client_id", None)
            try:
                request_id = context.fastmcp_context.request_id
            except Exception:
                pass

        tool_name = context.message.name
        args = _extract_args_summary(
            context.message.arguments or {},
            truncate_keys=self._truncate_keys,
            truncate_threshold=self._truncate_threshold,
        )

        # Read project root
        project_root = None
        if self._get_project_root is not None:
            project_root = self._get_project_root()

        # Execute the actual tool (inner middleware + handler)
        result_status = "ok"
        result_code = None
        details = None
        try:
            result = await call_next(context)
        except Exception as exc:
            duration_ms = int((time.monotonic() - start) * 1000)
            entry = ClientLogEntry(
                timestamp=datetime.now(timezone.utc).isoformat(),
                tool_name=tool_name,
                result_status="error",
                duration_ms=duration_ms,
                session_id=session_id,
                client_id=client_id,
                request_id=request_id,
                project_root=str(project_root) if project_root else None,
                args_summary=args,
                result_code=type(exc).__name__,
                details={"exception": str(exc)},
            )
            self._logger.log(entry)
            raise

        duration_ms = int((time.monotonic() - start) * 1000)
        result_status, result_code, details = _parse_tool_result(result)

        entry = ClientLogEntry(
            timestamp=datetime.now(timezone.utc).isoformat(),
            tool_name=tool_name,
            result_status=result_status,
            duration_ms=duration_ms,
            session_id=session_id,
            client_id=client_id,
            request_id=request_id,
            project_root=str(project_root) if project_root else None,
            args_summary=args,
            result_code=result_code,
            details=details,
        )
        self._logger.log(entry)

        return result
