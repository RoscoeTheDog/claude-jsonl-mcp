---
id: "10"
title: "Integration testing for install scripts"
type: feature
status: queued
depends_on: ["4", "5", "6", "7"]
created_at: "2026-02-02"
---

# Story 10: Integration testing for install scripts

## Description

Create comprehensive integration tests to verify all install/uninstall scripts work correctly across platforms. This is the final validation story to ensure template v1.9.0 integration is complete.

## Acceptance Criteria

- [ ] AC-10.1: Test suite for `scripts/bootstrap_uv.py`
- [ ] AC-10.2: Test suite for `scripts/install.bat` (Windows)
- [ ] AC-10.3: Test suite for `scripts/install.sh` (macOS/Linux)
- [ ] AC-10.4: Test suite for `scripts/uninstall.bat` (Windows)
- [ ] AC-10.5: Test suite for `scripts/uninstall.sh` (macOS/Linux)
- [ ] AC-10.6: Test suite for `scripts/build_installer.py`
- [ ] AC-10.7: Test suite for `quick-install` CLI command
- [ ] AC-10.8: All tests pass on CI
- [ ] AC-10.9: Documentation updated with new installation methods

## Test Categories

### 1. Unit Tests (`tests/test_install_scripts.py`)

- Path function tests for all platforms
- Config generation tests
- Placeholder substitution verification

### 2. Integration Tests (Manual/CI)

**bootstrap_uv.py:**
- `--check` returns correct status
- Download and install succeeds
- Verification passes

**install.bat (Windows):**
- Admin elevation works
- Bundle mode detection
- uv installation
- venv creation
- Service installation

**install.sh (macOS/Linux):**
- Flag parsing
- Platform detection
- uv installation
- Service creation

**build_installer.py:**
- Bundle creation
- All components present
- Launcher scripts work

### 3. End-to-End Tests

- Fresh install from scratch
- Upgrade from previous version
- Uninstall and reinstall
- Multi-user scenario (Windows)

## Documentation Updates

- [ ] README.md - Installation section
- [ ] INSTALLATION.md - Detailed install guide
- [ ] Update CLI help text

## Test Plan

1. Run unit tests: `pytest tests/test_install_scripts.py`
2. Manual testing on Windows VM
3. Manual testing on macOS (if available)
4. Manual testing on Linux VM
5. Document any platform-specific issues
