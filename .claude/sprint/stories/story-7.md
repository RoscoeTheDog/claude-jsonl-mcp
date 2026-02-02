---
id: "7"
title: "Add quick-install CLI command"
type: feature
status: queued
depends_on: ["2", "3"]
created_at: "2026-02-02"
---

# Story 7: Add quick-install CLI command

## Description

Add a `quick-install` CLI command that provides all-in-one installation functionality:
1. Check/request admin privileges (Windows)
2. Install the bootstrap service
3. Generate default configuration
4. Start the service
5. Enable the MCP daemon

This allows users to set up the entire application with a single command:
`claude-jsonl-mcp quick-install`

## Source Template

Reference: `C:\Users\Admin\Documents\GitHub\claude-code-tooling\claude-mcp\daemon-service\resources\snippets\common\quick_install.py`

## Acceptance Criteria

- [ ] AC-7.1: `claude-jsonl-mcp quick-install` command works
- [ ] AC-7.2: `--force` flag for reinstallation
- [ ] AC-7.3: `--port` flag to specify custom port
- [ ] AC-7.4: `--no-start` flag to skip service start
- [ ] AC-7.5: `--use-task-scheduler` flag for Windows Task Scheduler instead of Windows Service
- [ ] AC-7.6: Admin privilege check on Windows with elevation prompt
- [ ] AC-7.7: Service installation via existing bootstrap commands
- [ ] AC-7.8: Config generation if not exists
- [ ] AC-7.9: Service start and daemon enable
- [ ] AC-7.10: Summary output with paths and next steps

## CLI Interface

```bash
# Basic installation
claude-jsonl-mcp quick-install

# Custom port
claude-jsonl-mcp quick-install --port 8500

# Force reinstall
claude-jsonl-mcp quick-install --force

# Install without starting
claude-jsonl-mcp quick-install --no-start

# Use Task Scheduler on Windows
claude-jsonl-mcp quick-install --use-task-scheduler
```

## Also Add: Uninstall Command

```bash
# Basic uninstall (keeps config and logs)
claude-jsonl-mcp uninstall

# Remove config
claude-jsonl-mcp uninstall --remove-config

# Remove logs
claude-jsonl-mcp uninstall --remove-logs

# Skip confirmation
claude-jsonl-mcp uninstall --force
```

## Implementation Notes

- Add to `src/claude_jsonl_mcp/cli/install.py` or create new file
- Use existing bootstrap commands for service operations
- Use existing config commands for configuration
- Handle admin elevation on Windows using ctypes
- Use rich console for pretty output (with fallback)

## Test Plan

1. Run `claude-jsonl-mcp quick-install --help` - should show options
2. Run `claude-jsonl-mcp quick-install` - should complete full installation
3. Run `claude-jsonl-mcp uninstall` - should remove service
