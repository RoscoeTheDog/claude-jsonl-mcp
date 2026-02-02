---
id: "9"
title: "Update config.py for template alignment"
type: feature
status: queued
depends_on: ["8"]
created_at: "2026-02-02"
---

# Story 9: Update config.py for template alignment

## Description

Update the `src/claude_jsonl_mcp/config.py` module to align with template v1.9.0 configuration patterns:
- Use paths from updated `paths.py`
- Support config file generation with defaults
- Interactive prompts for config init
- Config schema aligned with template

## Template Config Schema

```json
{
  "daemon": {
    "enabled": true,
    "host": "127.0.0.1",
    "port": 8422,
    "log_level": "DEBUG",
    "config_poll_seconds": 3,
    "wait_for_session": true
  },
  "server": {
    // Server-specific configuration
  }
}
```

## Acceptance Criteria

- [ ] AC-9.1: Config uses `get_config_dir()` from paths module
- [ ] AC-9.2: Default config schema matches template
- [ ] AC-9.3: `config init` command supports `--port` flag
- [ ] AC-9.4: `config init` command supports `--no-interactive` flag
- [ ] AC-9.5: `config init` command supports `--force` flag
- [ ] AC-9.6: Interactive mode prompts for port and log level
- [ ] AC-9.7: Config file created at platform-specific location
- [ ] AC-9.8: Existing config preserved unless `--force` used

## CLI Interface

```bash
# Interactive config generation
claude-jsonl-mcp config init

# Non-interactive with defaults
claude-jsonl-mcp config init --no-interactive

# Custom port
claude-jsonl-mcp config init --port 8500

# Force overwrite
claude-jsonl-mcp config init --force
```

## Implementation Notes

- Reference: `daemon-service/resources/snippets/common/config_init.py`
- Use typer for interactive prompts (with input() fallback)
- Default port: 8422
- Default log level: DEBUG

## Test Plan

1. Run `config init` fresh - should create config
2. Run `config init` again - should error (exists)
3. Run `config init --force` - should overwrite
4. Run `config init --port 9000` - should use custom port
5. Verify config file location matches platform
