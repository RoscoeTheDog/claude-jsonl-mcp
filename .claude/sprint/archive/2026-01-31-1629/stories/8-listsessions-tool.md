---
$schema: story-file-v5.1
id: '8'
title: list_sessions Tool
type: feature
status: queued
parent: null
created_at: '2026-01-31T10:10:28.910324+00:00'
updated_at: '2026-01-31T10:10:28.910324+00:00'
depends_on:
- '2'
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

# Story 8: list_sessions Tool

## Description

Implement list_sessions MCP tool to scan ~/.claude/projects/ for JSONL files. Filter by days (look back period) and project_filter (substring match). Returns list of sessions with metadata.

## Acceptance Criteria

- [ ] AC-8.1: Finds sessions across all project directories
- [ ] AC-8.2: Date filtering by days parameter works correctly
- [ ] AC-8.3: Project filter substring matching works correctly

## Context

[Background, constraints - optional]
