"""
OpenTelemetry gRPC receiver for Claude Code session events.

Receives OTLP log events via gRPC and updates session state for liveness tracking.
Gracefully degrades when grpcio/opentelemetry-proto are not installed.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Optional

logger = logging.getLogger(__name__)

# Graceful degradation: check if gRPC dependencies are available
GRPC_AVAILABLE = False
try:
    import grpc
    from grpc import aio
    from opentelemetry.proto.collector.logs.v1 import logs_service_pb2
    from opentelemetry.proto.collector.logs.v1 import logs_service_pb2_grpc
    GRPC_AVAILABLE = True
except ImportError as e:
    logger.warning(
        "OTel receiver dependencies not available (grpcio or opentelemetry-proto). "
        "Install with: pip install -e '.[otel]'. OTel receiver will be disabled."
    )


@dataclass
class SessionOtelState:
    """Session state tracked from OTel events."""
    session_id: str
    api_in_flight: bool = False
    last_api_start: Optional[datetime] = None
    last_duration_ms: Optional[float] = None
    last_ttft_ms: Optional[float] = None
    last_attempt: Optional[int] = None
    last_event_name: Optional[str] = None
    last_event_ts: Optional[datetime] = None
    pending_tool_decisions: list = field(default_factory=list)


class OtelReceiver:
    """
    Async gRPC server that receives OTLP log events and updates session state.

    Events handled:
    - tengu_api_query: marks API call start
    - tengu_api_success: marks API call completion with timing info
    - claude_code.tool_decision: records tool decision events
    - claude_code.user_prompt: records user prompt events
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 4317):
        """
        Initialize OTel receiver.

        Args:
            host: Bind address (default: 127.0.0.1)
            port: Bind port (default: 4317 - standard OTLP gRPC port)
        """
        if not GRPC_AVAILABLE:
            raise RuntimeError(
                "Cannot initialize OtelReceiver: grpcio or opentelemetry-proto not installed. "
                "Install with: pip install -e '.[otel]'"
            )

        self.host = host
        self.port = port
        self._server: Optional[aio.Server] = None
        self._session_states: Dict[str, SessionOtelState] = {}
        logger.debug(f"OtelReceiver initialized for {host}:{port}")

    async def start(self) -> None:
        """Start the gRPC server."""
        if not GRPC_AVAILABLE:
            logger.error("Cannot start OtelReceiver: gRPC dependencies not available")
            return

        # Pre-flight port check
        bind_address = f"{self.host}:{self.port}"
        try:
            # Quick port availability check using socket
            import socket
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1)
            result = sock.connect_ex((self.host, self.port))
            sock.close()

            if result == 0:
                raise RuntimeError(f"Port {self.port} is already in use")
        except socket.error as e:
            # Port check failed, but might be available - proceed with caution
            logger.warning(f"Port availability check failed: {e}")

        # Create and configure gRPC server
        self._server = aio.server()

        # Add our servicer
        servicer = self._LogsServicer(self._session_states)
        logs_service_pb2_grpc.add_LogsServiceServicer_to_server(servicer, self._server)

        # Bind and start
        self._server.add_insecure_port(bind_address)
        await self._server.start()
        logger.info(f"OTel receiver started on {bind_address}")

    async def stop(self) -> None:
        """Stop the gRPC server gracefully."""
        if self._server is not None:
            logger.info("Stopping OTel receiver...")
            await self._server.stop(grace=5)
            await self._server.wait_for_termination()
            logger.info("OTel receiver stopped")

    def get_session_state(self, session_id: str) -> Optional[SessionOtelState]:
        """
        Get current state for a session.

        Args:
            session_id: Session ID to query

        Returns:
            SessionOtelState if available, None otherwise
        """
        return self._session_states.get(session_id)

    if GRPC_AVAILABLE:
        class _LogsServicer(logs_service_pb2_grpc.LogsServiceServicer):
            """gRPC servicer for OTLP logs export."""

            def __init__(self, session_states: Dict[str, SessionOtelState]):
                self._session_states = session_states

            async def Export(self, request, context):
                """Handle incoming OTLP log export requests."""
                try:
                    # Iterate through the protobuf structure: ResourceLogs -> ScopeLogs -> LogRecords
                    for resource_logs in request.resource_logs:
                        for scope_logs in resource_logs.scope_logs:
                            for log_record in scope_logs.log_records:
                                self._process_log_record(log_record)

                    # Return success response
                    return logs_service_pb2.ExportLogsServiceResponse()

                except Exception as e:
                    logger.error(f"Error processing OTLP log export: {e}", exc_info=True)
                    # Return partial success to avoid breaking the sender
                    return logs_service_pb2.ExportLogsServiceResponse(
                        partial_success=logs_service_pb2.ExportLogsPartialSuccess(
                            rejected_log_records=len(list(request.resource_logs)),
                            error_message=str(e)
                        )
                    )

            def _process_log_record(self, log_record) -> None:
                """Process a single LogRecord and update session state."""
                # Extract event name from body
                event_name = None
                if log_record.HasField("body"):
                    if log_record.body.HasField("string_value"):
                        event_name = log_record.body.string_value

                if not event_name:
                    logger.debug("Skipping log record with no event name")
                    return

                # Extract attributes into a dict
                attributes = {}
                for kv in log_record.attributes:
                    key = kv.key
                    value = None

                    # Handle different AnyValue types
                    if kv.value.HasField("string_value"):
                        value = kv.value.string_value
                    elif kv.value.HasField("int_value"):
                        value = kv.value.int_value
                    elif kv.value.HasField("double_value"):
                        value = kv.value.double_value
                    elif kv.value.HasField("bool_value"):
                        value = kv.value.bool_value

                    if value is not None:
                        attributes[key] = value

                # Extract session_id (try multiple key variations)
                session_id = attributes.get("session_id") or attributes.get("claude_code.session_id")
                if not session_id:
                    logger.debug(f"Skipping event '{event_name}' with no session_id")
                    return

                # Update session state based on event type
                if event_name == "tengu_api_query":
                    self._handle_api_query(session_id, attributes)
                elif event_name == "tengu_api_success":
                    self._handle_api_success(session_id, attributes)
                elif event_name == "claude_code.tool_decision":
                    self._handle_tool_decision(session_id, attributes)
                elif event_name == "claude_code.user_prompt":
                    self._handle_user_prompt(session_id, attributes)
                else:
                    logger.debug(f"Ignoring unhandled event type: {event_name}")

            def _handle_api_query(self, session_id: str, attributes: dict) -> None:
                """Handle tengu_api_query event."""
                now = datetime.now(timezone.utc)

                # Get or create session state
                if session_id not in self._session_states:
                    self._session_states[session_id] = SessionOtelState(session_id=session_id)

                state = self._session_states[session_id]
                state.api_in_flight = True
                state.last_api_start = now
                state.last_event_name = "tengu_api_query"
                state.last_event_ts = now

                logger.debug(f"Session {session_id}: API query started")

            def _handle_api_success(self, session_id: str, attributes: dict) -> None:
                """Handle tengu_api_success event."""
                now = datetime.now(timezone.utc)

                # Get session state (should exist from prior api_query)
                if session_id not in self._session_states:
                    logger.warning(f"Received api_success for unknown session: {session_id}")
                    self._session_states[session_id] = SessionOtelState(session_id=session_id)

                state = self._session_states[session_id]
                state.api_in_flight = False

                # Extract timing attributes (try multiple key variations)
                state.last_duration_ms = (
                    attributes.get("duration_ms") or
                    attributes.get("tengu.duration_ms")
                )
                state.last_ttft_ms = (
                    attributes.get("ttft_ms") or
                    attributes.get("tengu.ttft_ms")
                )
                state.last_attempt = (
                    attributes.get("attempt") or
                    attributes.get("tengu.attempt")
                )

                state.last_event_name = "tengu_api_success"
                state.last_event_ts = now

                logger.debug(
                    f"Session {session_id}: API completed in {state.last_duration_ms}ms "
                    f"(TTFT: {state.last_ttft_ms}ms, attempt: {state.last_attempt})"
                )

            def _handle_tool_decision(self, session_id: str, attributes: dict) -> None:
                """Handle claude_code.tool_decision event."""
                now = datetime.now(timezone.utc)

                if session_id not in self._session_states:
                    self._session_states[session_id] = SessionOtelState(session_id=session_id)

                state = self._session_states[session_id]
                state.pending_tool_decisions.append({
                    "timestamp": now,
                    "attributes": attributes
                })
                state.last_event_name = "claude_code.tool_decision"
                state.last_event_ts = now

                logger.debug(f"Session {session_id}: Tool decision recorded")

            def _handle_user_prompt(self, session_id: str, attributes: dict) -> None:
                """Handle claude_code.user_prompt event."""
                now = datetime.now(timezone.utc)

                if session_id not in self._session_states:
                    self._session_states[session_id] = SessionOtelState(session_id=session_id)

                state = self._session_states[session_id]
                state.last_event_name = "claude_code.user_prompt"
                state.last_event_ts = now

                logger.debug(f"Session {session_id}: User prompt recorded")
