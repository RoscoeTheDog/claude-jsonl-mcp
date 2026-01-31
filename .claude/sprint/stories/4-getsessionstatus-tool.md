---
$schema: story-file-v5.1
id: '4'
title: get_session_status Tool
type: feature
status: queued
parent: null
created_at: '2026-01-31T10:10:04.867750+00:00'
updated_at: '2026-01-31T10:10:04.867750+00:00'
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

# Story 4: get_session_status Tool

## Description

Implement get_session_status MCP tool for quick status check returning session_id, status, message_count, last_activity (relative time like 2s ago), last_tool, and file_path

## Acceptance Criteria

- [ ] AC-4.1: All status fields populated correctly (session_id, status, message_count, last_activity, last_tool, file_path)
- [ ] AC-4.2: Timestamps displayed as relative time (e.g., 2s ago, 5m ago)

## Context

[Background, constraints - optional]
