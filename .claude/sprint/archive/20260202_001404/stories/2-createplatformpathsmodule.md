---
id: "2"
title: "Create platform paths module"
type: feature
status: queued
depends_on: ["1"]
acceptance_criteria:
  - "AC-2.1: paths.py created at src/claude_jsonl_mcp/paths.py"
  - "AC-2.2: get_install_dir() returns platform-appropriate Programs location"
  - "AC-2.3: get_config_dir() returns platform-appropriate config location"
  - "AC-2.4: get_logs_dir() returns platform-appropriate logs location"
  - "AC-2.5: get_data_dir() returns platform-appropriate runtime state location"
  - "AC-2.6: get_config_file_path() returns full path to config.json"
  - "AC-2.7: All functions work on Windows, macOS, and Linux"
---

## Description

Create cross-platform path helpers following the SSOT/directory-structure.md pattern. These provide consistent locations for config, logs, and data across all supported platforms.

## Implementation Notes

Platform-specific paths:

**Windows:**
- config: `%LOCALAPPDATA%\claude-jsonl-mcp\config\`
- logs: `%LOCALAPPDATA%\claude-jsonl-mcp\logs\`
- data: `%LOCALAPPDATA%\claude-jsonl-mcp\data\`

**macOS:**
- config: `~/Library/Preferences/claude-jsonl-mcp/`
- logs: `~/Library/Logs/claude-jsonl-mcp/`
- data: `~/Library/Application Support/claude-jsonl-mcp/`

**Linux:**
- config: `~/.config/claude-jsonl-mcp/`
- logs: `~/.local/share/claude-jsonl-mcp/logs/`
- data: `~/.local/share/claude-jsonl-mcp/`

## Verification

```bash
uv run python -c "from claude_jsonl_mcp.paths import get_config_dir; print(get_config_dir())"
```
