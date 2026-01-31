---
$schema: story-file-v5.1
id: '3'
title: query_session Tool
type: feature
status: queued
parent: null
created_at: '2026-01-31T10:10:00.140046+00:00'
updated_at: '2026-01-31T10:10:00.140046+00:00'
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

# Story 3: query_session Tool

## Description

Implement query_session MCP tool to query messages from a JSONL session file with filtering by message_types, last_n count, since_timestamp, and format options (summary, compact, full). Token-efficient summaries by default.

## Acceptance Criteria

- [ ] AC-3.1: Filtering by message type works correctly
- [ ] AC-3.2: last_n parameter returns correct count of messages
- [ ] AC-3.3: Summary format is token-efficient (preview text, not full content)

## Context

[Background, constraints - optional]
