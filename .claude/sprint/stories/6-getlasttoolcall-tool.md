---
$schema: story-file-v5.1
id: '6'
title: get_last_tool_call Tool
type: feature
status: queued
parent: null
created_at: '2026-01-31T10:10:15.392185+00:00'
updated_at: '2026-01-31T10:10:15.392185+00:00'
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

# Story 6: get_last_tool_call Tool

## Description

Implement get_last_tool_call MCP tool to find most recent tool_use and matching tool_result. Returns tool name, input_summary, has_result, success status, and result_preview. Truncates large inputs and results appropriately.

## Acceptance Criteria

- [ ] AC-6.1: Finds matching tool_use and tool_result pair correctly
- [ ] AC-6.2: Truncates large inputs and results to reasonable preview size

## Context

[Background, constraints - optional]
