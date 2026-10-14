"""Session activity tracking with message-type heuristics.

This module provides Layer 1 activity detection by analyzing JSONL messages
to infer session status (thinking, tool_running, active, idle, unknown).
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from .heartbeat import read_latest_heartbeat
from .session_reader import MessageType, ParsedMessage, has_matching_result


@dataclass
class SessionState:
    """Represents the resolved activity state of a session.

    Attributes:
        session_id: The session UUID
        status: One of: 'thinking', 'tool_running', 'active', 'idle', 'unknown', 'streaming', 'retrying'
        last_jsonl_ts: Timestamp of the last meaningful message
        last_jsonl_type: MessageType of the last meaningful message
        pending_tool_ids: List of tool_use ids without matching tool_result
        updated_at: When this state was computed
        last_heartbeat_ts: Timestamp from most recent heartbeat entry (Layer 2)
        last_heartbeat_ev: Event type from most recent heartbeat (Layer 2)
        layer1_status: Base status from L1+L2 resolution (before OTel enrichment)
        layer3_status: Independent OTel signal status
        otel_ttft_ms: Time to first token from OTel
        otel_retry_count: API retry count from OTel
        otel_api_in_flight: Whether API call is in flight from OTel
    """
    session_id: str
    status: str
    last_jsonl_ts: datetime | None
    last_jsonl_type: str | None
    pending_tool_ids: list[str]
    updated_at: datetime
    last_heartbeat_ts: datetime | None = None
    last_heartbeat_ev: str | None = None
    layer1_status: str | None = None
    layer3_status: str | None = None
    otel_ttft_ms: float | None = None
    otel_retry_count: int | None = None
    otel_api_in_flight: bool | None = None


class SessionActivityTracker:
    """Tracks session activity using message-type heuristics.

    This class implements Layer 1 detection logic: reverse-walk JSONL
    messages (skipping progress/file-history/system types) to find the
    last meaningful message, then apply pattern-matching rules.

    Attributes:
        idle_threshold_seconds: Seconds after which a completed turn is idle
    """

    # Message types to skip when finding the last meaningful message
    SKIPPED_TYPES = {
        MessageType.PROGRESS,
        MessageType.FILE_HISTORY,
        MessageType.SYSTEM,
        MessageType.QUEUE_OPERATION,
        MessageType.ATTACHMENT,
        MessageType.UNKNOWN,
    }

    def __init__(self, idle_threshold_seconds: float, encoded_project_dir: str | None = None, otel_receiver=None):
        """Initialize the activity tracker.

        Args:
            idle_threshold_seconds: Threshold from ServerConfig
            encoded_project_dir: Encoded project directory for heartbeat lookup
            otel_receiver: Optional OtelReceiver instance for Layer 3 resolution
        """
        self.idle_threshold_seconds = idle_threshold_seconds
        self.encoded_project_dir = encoded_project_dir
        self.otel_receiver = otel_receiver

    def resolve(self, session_id: str, messages: list[ParsedMessage]) -> SessionState:
        """Resolve session status from a list of messages.

        Args:
            session_id: The session UUID
            messages: List of ParsedMessage objects (in chronological order)

        Returns:
            SessionState with the resolved status and metadata

        Status logic:
            - Empty messages -> 'unknown'
            - Last TOOL_USE without matching result -> 'tool_running'
            - Last USER/TOOL_RESULT with no assistant after -> 'thinking'
            - Last ASSISTANT within threshold -> 'active'
            - Last ASSISTANT beyond threshold -> 'idle'
            - Layer 2: Heartbeat overrides 'idle' to 'thinking' if recent UserPromptSubmit
        """
        now = datetime.now(timezone.utc)

        # Handle empty message list
        if not messages:
            return SessionState(
                session_id=session_id,
                status='unknown',
                last_jsonl_ts=None,
                last_jsonl_type=None,
                pending_tool_ids=[],
                updated_at=now,
            )

        # Find last meaningful message (reverse walk, skip noise types)
        last_meaningful = None
        for msg in reversed(messages):
            if msg.type not in self.SKIPPED_TYPES:
                last_meaningful = msg
                break

        # If all messages are skippable, treat as unknown
        if last_meaningful is None:
            return SessionState(
                session_id=session_id,
                status='unknown',
                last_jsonl_ts=None,
                last_jsonl_type=None,
                pending_tool_ids=[],
                updated_at=now,
            )

        # Collect all pending tool_use ids (scan full list)
        pending_tool_ids = []
        for msg in messages:
            if msg.type == MessageType.TOOL_USE and msg.tool_id:
                if not has_matching_result(msg.tool_id, messages):
                    pending_tool_ids.append(msg.tool_id)

        # Check Layer 2 heartbeat signal
        heartbeat_ts = None
        heartbeat_ev = None
        if self.encoded_project_dir:
            heartbeat = self._check_heartbeat(session_id)
            if heartbeat:
                heartbeat_ts = heartbeat.get('ts')
                heartbeat_ev = heartbeat.get('ev')

        # Apply status resolution logic based on last meaningful message type
        base_status = self._resolve_status(
            last_meaningful, messages, pending_tool_ids, now, heartbeat_ts, heartbeat_ev
        )

        # Step 3: Apply Layer 3 OTel enrichment (AC-7.1)
        final_status = base_status
        layer3_status = None
        otel_ttft_ms = None
        otel_retry_count = None
        otel_api_in_flight = None

        if self.otel_receiver:
            try:
                otel_state = self.otel_receiver.get_session_state(session_id)
                if otel_state and otel_state.last_event_ts:
                    # AC-7.6: Check 5-minute expiry
                    seconds_since_otel = (now - otel_state.last_event_ts).total_seconds()
                    if seconds_since_otel <= 300:
                        # Apply compositional resolution
                        final_status, layer3_status = self._apply_otel_enrichment(
                            base_status, otel_state, now
                        )
                        # Populate OTel fields
                        otel_ttft_ms = otel_state.last_ttft_ms
                        otel_retry_count = otel_state.last_attempt if otel_state.last_attempt else 0
                        otel_api_in_flight = otel_state.api_in_flight
            except Exception:
                # Graceful fallback: OTel unavailable, use base status
                pass

        return SessionState(
            session_id=session_id,
            status=final_status,
            last_jsonl_ts=last_meaningful.timestamp,
            last_jsonl_type=last_meaningful.type.value,
            pending_tool_ids=pending_tool_ids,
            updated_at=now,
            last_heartbeat_ts=heartbeat_ts,
            last_heartbeat_ev=heartbeat_ev,
            layer1_status=base_status,
            layer3_status=layer3_status,
            otel_ttft_ms=otel_ttft_ms,
            otel_retry_count=otel_retry_count,
            otel_api_in_flight=otel_api_in_flight,
        )

    def _check_heartbeat(self, session_id: str) -> dict | None:
        """Check for recent heartbeat entry for the session.

        Args:
            session_id: The session UUID

        Returns:
            Heartbeat dict or None if not available
        """
        if not self.encoded_project_dir:
            return None
        return read_latest_heartbeat(session_id, self.encoded_project_dir)

    def _resolve_status(
        self,
        last_msg: ParsedMessage,
        all_messages: list[ParsedMessage],
        pending_tool_ids: list[str],
        now: datetime,
        heartbeat_ts: datetime | None = None,
        heartbeat_ev: str | None = None,
    ) -> str:
        """Resolve status from the last meaningful message.

        Args:
            last_msg: The last meaningful message
            all_messages: Full list of messages (for finding subsequent messages)
            pending_tool_ids: List of pending tool_use ids
            now: Current UTC time
            heartbeat_ts: Most recent heartbeat timestamp (Layer 2)
            heartbeat_ev: Most recent heartbeat event type (Layer 2)

        Returns:
            Status string: 'thinking', 'tool_running', 'active', 'idle'
        """
        # AC-1.4: Last message is TOOL_USE without matching result
        if last_msg.type == MessageType.TOOL_USE:
            if last_msg.tool_id and last_msg.tool_id in pending_tool_ids:
                return 'tool_running'

        # AC-1.5: Last message is USER with no assistant/tool_use after
        if last_msg.type == MessageType.USER:
            if not self._has_assistant_or_tool_after(last_msg, all_messages):
                return 'thinking'

        # AC-1.5: Last message is TOOL_RESULT with no assistant/tool_use after
        if last_msg.type == MessageType.TOOL_RESULT:
            if not self._has_assistant_or_tool_after(last_msg, all_messages):
                return 'thinking'

        # AC-1.8: Last message is ASSISTANT (completed turn)
        if last_msg.type == MessageType.ASSISTANT:
            seconds_since = (now - last_msg.timestamp).total_seconds()
            if seconds_since > self.idle_threshold_seconds:
                # Layer 2 override: Check for recent UserPromptSubmit heartbeat
                if heartbeat_ts and heartbeat_ev == 'UserPromptSubmit':
                    seconds_since_heartbeat = (now - heartbeat_ts).total_seconds()
                    if seconds_since_heartbeat <= self.idle_threshold_seconds:
                        # Override idle -> thinking (user submitted prompt but no response yet)
                        return 'thinking'
                return 'idle'
            return 'active'

        # Default fallback (should rarely happen)
        return 'unknown'

    def _has_assistant_or_tool_after(
        self, msg: ParsedMessage, all_messages: list[ParsedMessage]
    ) -> bool:
        """Check if any assistant/tool_use message exists after the given message.

        Args:
            msg: The reference message
            all_messages: Full list of messages in chronological order

        Returns:
            True if an ASSISTANT or TOOL_USE message exists after msg
        """
        found_ref = False
        for m in all_messages:
            if m is msg:
                found_ref = True
                continue
            if found_ref and m.type in {MessageType.ASSISTANT, MessageType.TOOL_USE}:
                return True
        return False

    def _apply_otel_enrichment(self, base_status: str, otel_state, now: datetime) -> tuple[str, str | None]:
        """Apply OTel data to enrich base status via compositional resolution.

        Args:
            base_status: The L1+L2 resolved status
            otel_state: SessionOtelState from OtelReceiver
            now: Current UTC time

        Returns:
            Tuple of (resolved_status, layer3_status)
        """
        # AC-7.4: Preserve tool_running (tool is local, API in-flight is unrelated)
        if base_status == 'tool_running':
            return (base_status, None)

        # Compute independent Layer 3 status (what OTel alone would say)
        layer3_status = None
        if otel_state.api_in_flight:
            if otel_state.last_attempt and otel_state.last_attempt > 1:
                layer3_status = 'retrying'
            else:
                layer3_status = 'streaming'

        # Apply compositional resolution rules
        if base_status == 'thinking' and otel_state.api_in_flight:
            # AC-7.3: Retrying takes priority
            if otel_state.last_attempt and otel_state.last_attempt > 1:
                return ('retrying', layer3_status)
            # AC-7.2: Streaming
            else:
                return ('streaming', layer3_status)

        # Default: keep base status
        return (base_status, layer3_status)
