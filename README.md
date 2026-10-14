<!-- [ADOPTER:OWN id=01M4WDZZW2E8YW2F40NEHQKS6A anchored_to=01KR6NJHC2PMN2QZM4T6BN9VB9] -->
# Claude JSONL MCP Server

MCP server for querying Claude Code JSONL session files with session liveness detection.

## Features

- Query session messages by content, type, or timestamp
- Get session summaries and user prompts
- Real-time session liveness detection via three-layer resolution system
- OpenTelemetry integration for API call tracking
- Heartbeat hook system for fine-grained activity monitoring

## Session Status Values

The server provides real-time session liveness detection through a three-layer resolution system:

### Status Values

- **active**: Session recently produced assistant output (within `idle_threshold_seconds`)
- **thinking**: User or tool_result message with no assistant response yet
- **tool_running**: tool_use message without matching tool_result (tool execution in progress)
- **streaming**: OTel reports API call in flight (Layer 3, attempt=1)
- **retrying**: OTel reports API retry in flight (Layer 3, attempt>1)
- **idle**: Last assistant message older than `idle_threshold_seconds`
- **unknown**: No meaningful messages found

### Three-Layer Resolution System

1. **Layer 1 - JSONL Message Heuristics** (`activity_tracker.py`):
   - Reverse-walk JSONL messages to find last meaningful message
   - Apply pattern-matching rules based on message type and timing
   - Skip progress, file-history, system, and queue-operation messages

2. **Layer 2 - Heartbeat Sidecar Override** (`heartbeat.py`):
   - Monitors Claude Code lifecycle events via hooks
   - Overrides Layer 1 'idle' to 'thinking' if recent UserPromptSubmit event detected
   - Tracks 7 events: SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, Stop, SubagentStart, SubagentStop

3. **Layer 3 - OTel Enrichment** (`otel_receiver.py`):
   - Receives OpenTelemetry log events from Claude Code
   - Provides independent status signals: streaming, retrying
   - Tracks time-to-first-token (TTFT) and retry counts
   - Gracefully degrades if OTel dependencies not installed

The final status is resolved by combining all three layers, with Layer 3 taking precedence when API calls are in flight.

## Configuration

Configuration is loaded from `config.json` in the platform config directory (Windows: `%LOCALAPPDATA%\claude-jsonl-mcp\config\config.json`). Environment variables do not override it: edit the file, or use `claude-jsonl-mcp config edit`.

### Configuration Fields

```json
{
  "server": {
    "idle_threshold_seconds": 120.0,
    "default_timeout_seconds": 30.0,
    "poll_interval": 0.5
  },
  "daemon": {
    "enabled": true,
    "host": "127.0.0.1",
    "port": 8422,
    "transport": "streamable-http",
    "log_level": "DEBUG",
    "config_poll_seconds": 3,
    "session_poll_seconds": 3,
    "wait_for_session": true
  },
  "otel": {
    "enabled": false,
    "receiver_host": "127.0.0.1",
    "receiver_port": 4317,
    "protocol": "grpc"
  }
}
```

### Server Configuration

- **idle_threshold_seconds** (default: 120.0): Seconds after which a completed assistant turn is considered idle
- **default_timeout_seconds** (default: 30.0): Default timeout for server operations
- **poll_interval** (default: 0.5): How often to poll for updates in seconds

### OTel Configuration

- **enabled** (default: false): Whether the OTel receiver should run
- **receiver_host** (default: 127.0.0.1): gRPC bind address for OTel receiver
- **receiver_port** (default: 4317): gRPC bind port (standard OTLP)
- **protocol** (default: grpc): Protocol type (currently only 'grpc' supported)

## Hook Installation

The server includes a heartbeat hook system for tracking Claude Code lifecycle events.

### CLI Commands

```bash
# Install heartbeat hooks for all 7 events
claude-jsonl-mcp hooks install

# Install heartbeat hooks + OTel environment hook
claude-jsonl-mcp hooks install --otel

# Overwrite existing hooks
claude-jsonl-mcp hooks install --force

# Remove hooks from settings.json
claude-jsonl-mcp hooks uninstall

# Remove hooks and delete script files
claude-jsonl-mcp hooks uninstall --remove-scripts

# Show hook installation status
claude-jsonl-mcp hooks status
```

### Hook Events

The system tracks 7 Claude Code lifecycle events:

1. **SessionStart**: New session started
2. **UserPromptSubmit**: User submitted a prompt
3. **PreToolUse**: About to execute a tool
4. **PostToolUse**: Tool execution completed
5. **Stop**: Session stopped
6. **SubagentStart**: Subagent started
7. **SubagentStop**: Subagent stopped

### Script Location

Hook scripts are installed to `~/.claude-jsonl-mcp/hooks/` and registered in `~/.claude/settings.json`.

## OTel Setup

OpenTelemetry integration enables Layer 3 status detection by receiving log events from Claude Code.

### Setup Steps

1. **Install OTel dependencies**:
   ```bash
   pip install -e '.[otel]'
   ```
   This installs `grpcio` and `opentelemetry-proto` packages.

2. **Enable OTel in configuration**:
   ```json
   {
     "otel": {
       "enabled": true
     }
   }
   ```

3. **Install OTel hook**:
   ```bash
   claude-jsonl-mcp hooks install --otel
   ```

4. **SessionStart hook sets environment variables**:
   The hook writes the following to `CLAUDE_ENV_FILE`:
   ```bash
   CLAUDE_CODE_ENABLE_TELEMETRY=1
   OTEL_LOGS_EXPORTER=otlp
   OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4317
   OTEL_EXPORTER_OTLP_PROTOCOL=grpc
   ```

### Graceful Degradation

If `grpcio` or `opentelemetry-proto` are not installed, the OTel receiver logs a warning and is disabled. Layer 1 (JSONL heuristics) and Layer 2 (heartbeat) continue working independently.

## Installation

```bash
# Install with UV (recommended)
uv pip install -e .

# Install with OTel support
uv pip install -e '.[otel]'

# Traditional pip install
pip install -e .
```

## Usage

The server runs as a Windows service and serves MCP over streamable-HTTP at `http://127.0.0.1:8422/mcp` (port configurable). Installs before 0.5 used SSE at `/sse`; the setup wizard rewrites an old `"transport": "sse"` config value and the Claude Code registration on reinstall.

### Available Tools

- `list_sessions`: List session files, filterable by repo, date range and first prompt
- `search_session`: Search messages by content, type, or timestamp; reports scan coverage and can count only
- `search_sessions`: Search across sessions in one call, with coverage and a count-only mode
- `session_timeline`: A session's compactions, clears and resumes
- `get_session_summary`: Get high-level session summary
- `get_user_prompts`: Get a session's prompts, each labelled by kind, including messages typed mid-turn
- `get_session_status`: Get real-time session liveness status

## Development

```bash
# Run tests
pytest

# Run tests with coverage
pytest --cov=claude_jsonl_mcp

# Install in development mode
uv pip install -e '.[dev,otel]'
```

## Documentation

- **[Full documentation index](docs/index.md)**
- [Architecture decision records](docs/adr/README.md)
- [Pagination](docs/pagination.md)
- [Developer re-entry brief](DEVELOPER.md)
- [Changelog](CHANGELOG.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Pending work is tracked in [BACKLOG.md](BACKLOG.md).

## Security

See [SECURITY.md](SECURITY.md) for vulnerability reporting.

## License

claude-jsonl-mcp is distributed under the MIT License. See [LICENSE](LICENSE).
