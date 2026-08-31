# Architectural Decision Records (ADR)

This directory contains architectural decision records for the claude-jsonl-mcp project. Each ADR documents a significant architectural choice, its context, rationale, and alternatives considered.

## Summary

| ADR | Decision | Key Rationale |
|-----|----------|---------------|
| [ADR-001](adr-001-pywin32-service.md) | pywin32 Windows Service | Network access, recovery options, boot-time start |
| [ADR-002](adr-002-config-based-daemon.md) | Config-Based Daemon Control | No admin needed for start/stop, atomic state, remote control |
| [ADR-003](adr-003-uv-package-manager.md) | uv Package Manager | 10-100x faster, deterministic resolution, pip fallback |
| [ADR-004](adr-004-loguru-enqueue.md) | Loguru enqueue=True | Thread-safe logging in service and async contexts |
| [ADR-005](adr-005-multi-user-dispatcher.md) | Multi-User Dispatcher | Single service, per-user workers, WTS session events |
| [ADR-006](adr-006-perpetual-backoff.md) | Perpetual Exponential Backoff | Self-healing restarts with plateau, never stops retrying |
| [ADR-007](adr-007-wts-session-detection.md) | WTS API Session Detection | Structured data, no subprocess, locale-independent |
| [ADR-008](adr-008-dynamic-port-fallback.md) | Dynamic Port Fallback | Auto-scan on conflict, status file for discovery |
| [ADR-009](adr-009-json-comment-fields.md) | JSON Comment Field Stripping | Enable documented config files without breaking Pydantic |
| [ADR-010](adr-010-tiered-response-verbosity.md) | Tiered Response Verbosity | 80-89% token reduction via detail parameter |
| [ADR-011](adr-011-batch-tool-pattern.md) | Batch Tool Design | Reduce N round-trips to 1 with optional list parameters |
| [ADR-012](adr-012-otel-receiver.md) | OTel gRPC Receiver | Graceful degradation when deps unavailable, session liveness enrichment |
| [ADR-013](adr-013-text-tier-response-budget.md) | Text Tier + Response Budget | format="text" for envelope-free content; per-page byte budget + stop_reason so pulling a whole JSONL can't happen by accident |

## Format

Each ADR follows the structure:
- **Status**: Accepted / Superseded / Deprecated
- **Date**: When the decision was made
- **Decision**: What was decided
- **Context**: Why a decision was needed
- **Rationale**: Why this option was chosen
- **Alternatives Rejected**: What else was considered
