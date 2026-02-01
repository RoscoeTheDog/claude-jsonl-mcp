---
$schema: story-file-v5.1
id: '5'
title: wait_for_activity Tool
type: feature
status: queued
parent: null
created_at: '2026-01-31T10:10:09.820301+00:00'
updated_at: '2026-01-31T10:10:09.820301+00:00'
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

# Story 5: wait_for_activity Tool

## Description

Implement wait_for_activity MCP tool that blocks until session shows new activity or timeout. Internal polling with configurable timeout_seconds, min_messages, and poll_interval. Returns waited_seconds, status (active or timeout), new_messages, last_tool.

## Acceptance Criteria

- [ ] AC-5.1: Blocks until activity detected or timeout reached
- [ ] AC-5.2: Returns accurate wait time in waited_seconds
- [ ] AC-5.3: Detects new messages correctly based on min_messages parameter

## Context

[Background, constraints - optional]
