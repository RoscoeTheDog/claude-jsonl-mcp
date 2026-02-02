---
id: "6"
title: "Add build_installer.py for bundle creation"
type: feature
status: queued
depends_on: ["1"]
created_at: "2026-02-02"
---

# Story 6: Add build_installer.py for bundle creation

## Description

Add the Python Embedded Bundle builder script from the template v1.9.0. This enables creation of standalone installers for offline/enterprise deployment that include:
- Embedded Python 3.12
- Bundled uv package manager
- All dependencies pre-installed
- One-click installer for end users

## Source Template

Copy from: `C:\Users\Admin\Documents\GitHub\claude-code-tooling\claude-mcp\daemon-service\resources\snippets\scripts\build_installer.py`

## Placeholder Substitutions

| Placeholder | Value |
|-------------|-------|
| `[APP_NAME]` | `Claude JSONL MCP` |
| `[APPNAME]` | `CLAUDE_JSONL_MCP` |
| `[appname]` | `claude-jsonl-mcp` |
| `[PACKAGE_NAME]` | `claude_jsonl_mcp` |
| `[PORT]` | `8422` |

## Acceptance Criteria

- [ ] AC-6.1: `scripts/build_installer.py` exists
- [ ] AC-6.2: Downloads Python 3.12 embeddable package
- [ ] AC-6.3: Downloads and bundles uv binary
- [ ] AC-6.4: Installs package and dependencies into bundle
- [ ] AC-6.5: Creates launcher scripts in `bin/`
- [ ] AC-6.6: Generates `._pth` isolation config
- [ ] AC-6.7: `--no-uv` flag for pip-only bundles
- [ ] AC-6.8: Creates zip archive in `dist/`
- [ ] AC-6.9: All placeholders replaced correctly

## Bundle Structure

```
claude-jsonl-mcp-v{version}-win64/
|-- install.bat                  # One-click installer
|-- uninstall.bat                # Clean uninstaller
|-- python/                      # Embedded Python 3.12
|   |-- python.exe
|   |-- pythonw.exe
|   |-- python312.dll
|   |-- python312.zip            # Stdlib (compressed)
|   |-- python312._pth           # Isolation config
|   |-- Lib/
|       |-- site-packages/       # Vendored dependencies
|-- uv/                          # uv package manager
|   |-- uv.exe
|-- bin/
|   |-- claude-jsonl-mcp.bat     # Launcher script
|-- VERSION
```

## Size Estimates

| Component | Size |
|-----------|------|
| Python 3.12 embeddable | ~15 MB |
| uv package manager | ~10 MB |
| Core dependencies | ~30-40 MB |
| Application | ~1-5 MB |
| **Total (compressed)** | **~50-65 MB** |

## Test Plan

1. Run `python scripts/build_installer.py` - should create bundle
2. Verify `dist/claude-jsonl-mcp-v*-win64.zip` exists
3. Extract and verify all components present
4. Test `install.bat` from extracted bundle
