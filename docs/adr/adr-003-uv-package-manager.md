# ADR-003: uv Package Manager

**Status**: Accepted
**Date**: 2025-12

## Decision

Use uv as the primary package manager for venv creation and package installation, with pip as fallback.

## Context

The installer needs to create isolated Python environments and install dependencies quickly and reliably.

## Rationale

- 10-100x faster than pip for dependency resolution and installation
- Deterministic resolution (lock-file compatible)
- `--managed-python` provides stable Python independent of installer Python
- Automatic fallback to pip if uv unavailable (graceful degradation)

## Implementation

- `scripts/installer.py`: `step_install_uv()` bootstraps uv, `step_create_venv()` uses uv for venv
- `cli/bootstrap.py`: Uses uv for runtime operations
- Fallback chain: uv -> pip (both tested in installer)
