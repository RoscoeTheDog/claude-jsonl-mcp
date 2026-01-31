---
$schema: story-file-v5.1
id: '1'
title: Project Setup
type: feature
status: queued
parent: null
created_at: '2026-01-31T10:08:48.109057+00:00'
updated_at: '2026-01-31T10:08:48.109057+00:00'
depends_on: []
blocks: []
cross_story_impact: []
affected_by: []
deferred_reason: null
deferred_at: null
validation:
  status: null
  runs: 0
  latest_artifact: null
  active_remediation: null
---

# Story 1: Project Setup

## Description

Initialize project structure with pyproject.toml, FastMCP dependencies, and directory layout matching the plan: src/claude_jsonl_mcp/ with __init__.py, server.py, session_reader.py, session_monitor.py

## Acceptance Criteria

- [ ] AC-1.1: pyproject.toml exists with mcp>=1.0.0 and fastmcp>=0.1.0 dependencies
- [ ] AC-1.2: Package structure matches plan (src/claude_jsonl_mcp/ with __init__.py)
- [ ] AC-1.3: uv sync succeeds without errors

## Context

[Background, constraints - optional]
