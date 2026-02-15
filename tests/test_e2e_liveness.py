"""E2E tests for session liveness detection system."""

import json
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from claude_jsonl_mcp.activity_tracker import SessionActivityTracker
from claude_jsonl_mcp.session_reader import parse_jsonl_file


def create_test_session(messages: list[dict]) -> Path:
    """Create a temporary JSONL session file with test messages."""
    tmp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False, encoding='utf-8')
    for msg in messages:
        tmp_file.write(json.dumps(msg) + '\n')
    tmp_file.close()
    return Path(tmp_file.name)


def _ts(offset_minutes: int = 0) -> str:
    """Generate an ISO timestamp offset from a fixed base time."""
    base = datetime(2026, 2, 6, 10, 0, 0, tzinfo=timezone.utc)
    return (base + timedelta(minutes=offset_minutes)).isoformat()


def test_pending_tool_use_returns_tool_running():
    """AC-9.5: Verify that pending tool_use without matching tool_result returns tool_running status.

    This test creates a JSONL session where the last message is a tool_use
    without a matching tool_result, simulating a tool execution in progress.
    The session status should resolve to 'tool_running' with the tool_use id
    tracked in pending_tool_ids.
    """
    # Build JSONL messages: user -> assistant -> tool_use (pending)
    messages = [
        {
            "type": "user",
            "content": [{"type": "text", "text": "Run the tests"}],
            "timestamp": _ts(0),
            "sessionId": "test-session-123",
        },
        {
            "type": "assistant",
            "content": [{"type": "text", "text": "I'll run the tests for you."}],
            "timestamp": _ts(1),
            "sessionId": "test-session-123",
        },
        {
            "type": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_123",
                    "name": "Bash",
                    "input": {"command": "pytest"},
                }
            ],
            "timestamp": _ts(2),
            "sessionId": "test-session-123",
        },
    ]

    # Create temp JSONL file and parse
    session_file = create_test_session(messages)
    try:
        parsed_messages = parse_jsonl_file(session_file)

        # Resolve session status
        tracker = SessionActivityTracker(idle_threshold_seconds=120.0)
        state = tracker.resolve("test-session-123", parsed_messages)

        # Assert tool_running status
        assert state.status == "tool_running", f"Expected 'tool_running', got '{state.status}'"
        assert "toolu_123" in state.pending_tool_ids, f"Expected 'toolu_123' in pending_tool_ids, got {state.pending_tool_ids}"
        assert state.session_id == "test-session-123"

    finally:
        # Cleanup temp file
        session_file.unlink()


def test_otel_events_produce_status_transitions():
    """AC-9.6: Verify that OTel events produce correct status transitions.

    This test directly manipulates OtelReceiver._session_states to simulate
    OTel events without needing a running gRPC server. It tests three scenarios:
    1. api_in_flight=True, attempt=1 -> 'streaming'
    2. api_in_flight=True, attempt>1 -> 'retrying'
    3. api_in_flight=False -> fallback to L1 status ('thinking')
    """
    # Try to import OTel dependencies and check GRPC_AVAILABLE flag
    try:
        from claude_jsonl_mcp.otel_receiver import GRPC_AVAILABLE, SessionOtelState
    except ImportError:
        pytest.skip("OTel receiver module not available")

    if not GRPC_AVAILABLE:
        pytest.skip("OTel dependencies (grpcio/opentelemetry-proto) not installed")

    # Create JSONL messages where L1 resolves to 'thinking'
    # (user message with no assistant response after)
    messages = [
        {
            "type": "user",
            "content": [{"type": "text", "text": "Hello, can you help?"}],
            "timestamp": _ts(0),
            "sessionId": "test-otel-session",
        },
    ]

    session_file = create_test_session(messages)
    try:
        parsed_messages = parse_jsonl_file(session_file)

        # Create a mock OTel receiver object with _session_states dict
        # We bypass OtelReceiver.__init__ to avoid RuntimeError when GRPC not available
        class MockOtelReceiver:
            def __init__(self):
                self._session_states = {}

            def get_session_state(self, session_id: str):
                return self._session_states.get(session_id)

        otel_receiver = MockOtelReceiver()

        # Scenario 1: api_in_flight=True, attempt=1 -> 'streaming'
        now = datetime.now(timezone.utc)
        otel_receiver._session_states["test-otel-session"] = SessionOtelState(
            session_id="test-otel-session",
            api_in_flight=True,
            last_attempt=1,
            last_event_ts=now,
            last_ttft_ms=None,
        )

        tracker = SessionActivityTracker(
            idle_threshold_seconds=120.0,
            otel_receiver=otel_receiver,
        )
        state = tracker.resolve("test-otel-session", parsed_messages)

        assert state.status == "streaming", f"Scenario 1: Expected 'streaming', got '{state.status}'"
        assert state.layer1_status == "thinking", f"Scenario 1: Expected layer1_status='thinking', got '{state.layer1_status}'"
        assert state.layer3_status == "streaming", f"Scenario 1: Expected layer3_status='streaming', got '{state.layer3_status}'"

        # Scenario 2: api_in_flight=True, attempt>1 -> 'retrying'
        otel_receiver._session_states["test-otel-session"] = SessionOtelState(
            session_id="test-otel-session",
            api_in_flight=True,
            last_attempt=2,
            last_event_ts=now,
            last_ttft_ms=None,
        )

        state = tracker.resolve("test-otel-session", parsed_messages)

        assert state.status == "retrying", f"Scenario 2: Expected 'retrying', got '{state.status}'"
        assert state.layer1_status == "thinking", f"Scenario 2: Expected layer1_status='thinking', got '{state.layer1_status}'"
        assert state.layer3_status == "retrying", f"Scenario 2: Expected layer3_status='retrying', got '{state.layer3_status}'"
        assert state.otel_retry_count == 2, f"Scenario 2: Expected otel_retry_count=2, got {state.otel_retry_count}"

        # Scenario 3: api_in_flight=False -> fallback to L1 ('thinking')
        otel_receiver._session_states["test-otel-session"] = SessionOtelState(
            session_id="test-otel-session",
            api_in_flight=False,
            last_attempt=None,
            last_event_ts=now,
            last_ttft_ms=150.5,
        )

        state = tracker.resolve("test-otel-session", parsed_messages)

        assert state.status == "thinking", f"Scenario 3: Expected 'thinking', got '{state.status}'"
        assert state.layer1_status == "thinking", f"Scenario 3: Expected layer1_status='thinking', got '{state.layer1_status}'"
        assert state.layer3_status is None, f"Scenario 3: Expected layer3_status=None, got '{state.layer3_status}'"
        assert state.otel_ttft_ms == 150.5, f"Scenario 3: Expected otel_ttft_ms=150.5, got {state.otel_ttft_ms}"

    finally:
        # Cleanup temp file
        session_file.unlink()
