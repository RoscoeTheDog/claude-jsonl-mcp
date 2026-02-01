---
$schema: story-file-v5.1
id: '7'
title: validate_dispatch Tool
type: feature
status: queued
parent: null
created_at: '2026-01-31T10:10:22.935993+00:00'
updated_at: '2026-01-31T10:10:22.935993+00:00'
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

# Story 7: validate_dispatch Tool

## Description

Implement validate_dispatch MCP tool to validate subagent dispatch with 5 configurable check levels: Level 1 JSONL file exists, Level 2 queue-operation entry present, Level 3 sessionId matches, Level 4 user message delivered, Level 5 assistant message responding. Blocks up to timeout_seconds.

## Acceptance Criteria

- [ ] AC-7.1: Each validation level check works correctly
- [ ] AC-7.2: Returns level_passed accurately indicating highest level achieved
- [ ] AC-7.3: Blocks appropriately per level with proper timeout handling

## Context

[Background, constraints - optional]
