# ADR-012: OTel gRPC Receiver with Graceful Degradation

**Status**: Accepted
**Date**: 2026-01

## Decision

Include an optional OpenTelemetry gRPC OTLP receiver that enriches session liveness detection, with graceful degradation when OTel dependencies are unavailable.

## Context

Claude Code emits OpenTelemetry traces during API calls (TTFT, retry counts, streaming status). Capturing these provides real-time session activity signals beyond JSONL file polling.

## Rationale

- OTel dependencies (grpcio, opentelemetry-proto) are optional (`pip install .[otel]`)
- Receiver starts only when `otel.enabled=true` in config and deps are available
- When unavailable, the system falls back to JSONL-only activity detection (no degradation in core functionality)
- 3-layer liveness architecture: JSONL messages + OTel events + combined session state

## Implementation

- `otel_receiver.py:L44-286`: Full gRPC OTLP receiver with `TraceServiceServicer`
- `otel_receiver.py:L30-42`: `SessionOtelState` dataclass tracking API activity
- `activity_tracker.py`: Combines JSONL + OTel signals into unified `SessionState`
- `server.py:L31-74`: Lifespan context manager for receiver lifecycle
- `config.py`: `OtelConfig` section with `enabled`, `receiver_host`, `receiver_port`
- `pyproject.toml:L29-32`: Optional `[otel]` dependency group

## Alternatives Rejected

| Alternative | Reason |
|-------------|--------|
| OTel as required dependency | Heavy deps (grpcio ~50MB), not all users need it |
| Polling Claude Code API | No API available; JSONL + OTel are the only signals |
| File-watching only | Misses real-time API activity (retries, TTFT, streaming) |
