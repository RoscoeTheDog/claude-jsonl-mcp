# Sprint Tooling Feedback Report

**Date**: 2026-01-31
**Command**: `/sprint:CREATE_SPRINT`
**Sprint System Version**: v5.1/v5.2
**Project**: claude-jsonl-mcp

---

## Executive Summary

During the execution of the `CREATE_SPRINT` command, multiple tooling errors and schema mismatches were encountered. This document catalogs each issue, the error messages received, and the solutions applied. These findings should inform improvements to the sprint tooling CLI and documentation.

---

## Issue #1: `create-story-file` Flag Syntax

### Error
```
usage: queue_helpers create-story-file [-h] --json JSON [--force]
queue_helpers create-story-file: error: argument --json: expected one argument
```

### Context
Initial attempt used individual flags for story parameters:
```bash
"$PY" "$QH" create-story-file --json \
  --id 1 \
  --title "Project Setup" \
  --type setup \
  --description "..." \
  --ac "AC-1.1: ..."
```

### Root Cause
The `--json` flag expects a single JSON string argument, not separate flags for each field. The CLI does not support individual `--id`, `--title`, `--ac` flags.

### Solution
Pass all story parameters as a single JSON object:
```bash
"$PY" "$QH" create-story-file --json '{
  "id": 1,
  "title": "Project Setup",
  "type": "feature",
  "description": "...",
  "acceptance_criteria": [...]
}'
```

### Recommendation
- **Documentation**: Add clear examples showing the JSON format required
- **Alternative**: Consider adding individual flag support for simpler CLI usage:
  ```bash
  create-story-file --id 1 --title "..." --type feature --ac "AC-1" --ac "AC-2"
  ```

---

## Issue #2: Invalid Story Type "setup"

### Error
```json
{
  "success": false,
  "error": "Invalid type: setup (must be 'feature' or 'remediation')"
}
```

### Context
Attempted to create a story with `"type": "setup"` for the project initialization story.

### Root Cause
The story file schema only accepts two types:
- `feature`
- `remediation`

There is no `setup`, `chore`, `infrastructure`, or similar type.

### Solution
Use `"type": "feature"` for all non-remediation stories, regardless of whether they're setup/infrastructure work.

### Recommendation
- **Schema Enhancement**: Consider adding additional story types:
  - `setup` - Project initialization, configuration
  - `chore` - Non-feature work (refactoring, cleanup)
  - `infrastructure` - CI/CD, tooling
  - `documentation` - Docs-only changes
- **Documentation**: Clearly document valid story types in the command help text

---

## Issue #3: Acceptance Criteria Format Mismatch

### Error
```json
{
  "success": false,
  "error": "Unexpected error: 'str' object has no attribute 'get'"
}
```

### Context
Passed acceptance criteria as a list of strings:
```json
"acceptance_criteria": [
  "AC-1.1: pyproject.toml exists with mcp>=1.0.0",
  "AC-1.2: Package structure matches plan",
  "AC-1.3: uv sync succeeds without errors"
]
```

### Root Cause
The `acceptance_criteria` field expects a list of objects with `id` and `text` fields, not plain strings.

### Solution
Use the correct object format:
```json
"acceptance_criteria": [
  {"id": "AC-1.1", "text": "pyproject.toml exists with mcp>=1.0.0"},
  {"id": "AC-1.2", "text": "Package structure matches plan"},
  {"id": "AC-1.3", "text": "uv sync succeeds without errors"}
]
```

### Recommendation
- **Error Message**: The error `'str' object has no attribute 'get'` is cryptic. Improve to:
  ```
  Invalid acceptance_criteria format: expected list of {id, text} objects, got list of strings
  ```
- **Schema Flexibility**: Consider accepting both formats:
  - `["AC-1: text"]` - Auto-parse into `{id: "AC-1", text: "text"}`
  - `[{id: "AC-1", text: "text"}]` - Current format
- **Documentation**: Add schema examples in `--help` output

---

## Issue #4: JSON Escape Sequences in Bash

### Error
```json
{
  "error": "Invalid JSON: Invalid \\escape: line 5 column 125 (char 194)"
}
```

### Context
JSON string contained backslashes for escaping:
```json
"description": "...path encoding function (replace :, \\, / with -)..."
```

### Root Cause
Bash interprets `\\` before passing to Python. The JSON parser then sees invalid escape sequences.

### Solution
Avoid backslashes in JSON strings passed via bash, or use alternative descriptions:
```json
"description": "...path encoding function (replace colon, backslash, slash with dash)..."
```

### Recommendation
- **CLI Enhancement**: Support reading JSON from stdin or file:
  ```bash
  create-story-file --json-file story.json
  # or
  cat story.json | create-story-file --json -
  ```
- **Documentation**: Warn about shell escaping issues when using `--json` inline

---

## Issue #5: Story Files Not Auto-Added to Queue

### Observation
After creating 9 story files with `create-story-file`, the queue showed 0 stories:
```json
{
  "count": 0,
  "stories": []
}
```

### Root Cause
`create-story-file` only creates the `.md` file in `.claude/sprint/stories/`. It does NOT automatically add the story to `queue.json`.

### Solution
Manually add each story to the queue using `add-story`:
```bash
"$PY" "$QH" add-story '{"id": "1", "title": "...", "story_type": "feature", "status": "queued", "depends_on": []}'
```

### Recommendation
- **Workflow Integration**: `create-story-file` should optionally auto-add to queue:
  ```bash
  create-story-file --json '...' --add-to-queue
  ```
- **Documentation**: The CREATE_SPRINT.md command doc should clarify this two-step process
- **Alternative**: Single command that does both:
  ```bash
  create-story --json '...'  # Creates file AND adds to queue
  ```

---

## Issue #6: `add-story` Flag Syntax

### Error
```
queue_helpers: error: unrecognized arguments: --story-id
```

### Context
Attempted:
```bash
"$PY" "$QH" add-story --story-id "1"
```

### Root Cause
`add-story` takes a positional JSON argument, not flags.

### Solution
```bash
"$PY" "$QH" add-story '{"id": "1", ...}'
```

### Recommendation
- **Consistency**: Consider supporting both positional and flag-based syntax across all commands
- **Help Text**: The help shows `json` as positional but doesn't show the expected schema

---

## Issue #7: Field Name Mismatch - `type` vs `story_type`

### Error
```json
{
  "error": "Failed to add story: Missing required field(s): story_type. Required: id, status, story_type."
}
```

### Context
Used `"type": "feature"` (matching `create-story-file` schema).

### Root Cause
Schema inconsistency between tools:
- `create-story-file` uses `"type": "feature"`
- `add-story` uses `"story_type": "feature"`

### Solution
Use `"story_type"` for `add-story`:
```json
{"id": "1", "story_type": "feature", "status": "queued", ...}
```

### Recommendation
- **Schema Unification**: Use consistent field names across all commands
- **Aliasing**: Accept both `type` and `story_type` as aliases
- **Migration**: If changing, provide clear deprecation warnings

---

## Issue #8: Invalid Status "pending"

### Error
```json
{
  "error": "Failed to add story: Invalid status: 'pending' - valid statuses are: ['deferred', 'done', 'passed', 'queued', 'remediating']"
}
```

### Context
Used `"status": "pending"` which seemed logical for new stories.

### Root Cause
The stored status values differ from display/logical statuses:
- **Stored**: `queued`, `done`, `passed`, `deferred`, `remediating`
- **Display**: `pending`, `in_progress`, `completed`, etc.

### Solution
Use `"status": "queued"` for new stories.

### Recommendation
- **Documentation**: Clearly document the valid status values in help text
- **Status Aliasing**: Accept common aliases:
  - `pending` -> `queued`
  - `completed` -> `done`
  - `in_progress` -> `executing`

---

## Issue #9: Checkpoint Schema Version Mismatch

### Observation
Queue initialized with schema `queue-v5.1`, but checkpoint initialized with version `5.2.0`:
```json
// queue.json
{"$schema": "queue-v5.1", "version": "5.1.0", ...}

// .orchestration-state.json
{"version": "5.2.0", ...}
```

### Impact
No immediate error, but version mismatches could cause issues during orchestration.

### Recommendation
- **Version Sync**: Ensure all sprint artifacts use consistent versioning
- **Validation**: Add cross-file schema validation during init

---

## Summary Table

| Issue | Category | Severity | Status |
|-------|----------|----------|--------|
| #1 Flag Syntax | UX/Documentation | Medium | Worked around |
| #2 Invalid Type | Schema Limitation | Low | Worked around |
| #3 AC Format | Error Messaging | High | Worked around |
| #4 JSON Escaping | Shell Integration | Medium | Worked around |
| #5 No Auto-Queue | Workflow Gap | High | Worked around |
| #6 add-story Flags | UX/Documentation | Medium | Worked around |
| #7 type vs story_type | Schema Inconsistency | High | Worked around |
| #8 Invalid Status | Documentation | Medium | Worked around |
| #9 Version Mismatch | Schema Consistency | Low | Observed |

---

## Recommended Improvements

### High Priority
1. **Unify field names** across `create-story-file` and `add-story` (`type` vs `story_type`)
2. **Improve error messages** for schema validation failures (show expected format)
3. **Add `--add-to-queue` flag** to `create-story-file` or create unified `create-story` command

### Medium Priority
4. **Support JSON from file/stdin** to avoid shell escaping issues
5. **Accept status aliases** (`pending` -> `queued`)
6. **Add schema examples** to `--help` output for all commands

### Low Priority
7. **Consider additional story types** (setup, chore, infrastructure)
8. **Add cross-file version validation** during sprint init
9. **Support flexible AC format** (strings auto-parsed to objects)

---

## Appendix: Working Command Sequence

For reference, here is the working command sequence after resolving all issues:

```bash
# Setup
PY="$HOME/.claude/resources/.venv/Scripts/python.exe"
QH="$HOME/.claude/resources/commands/sprint/scripts/queue_helpers.py"

# Initialize sprint infrastructure
"$PY" "$QH" init-queue --force
"$PY" "$QH" checkpoint-init --force
"$PY" "$QH" config-init --force

# Create story file (correct format)
"$PY" "$QH" create-story-file --json '{
  "id": 1,
  "title": "Project Setup",
  "type": "feature",
  "description": "Initialize project structure...",
  "acceptance_criteria": [
    {"id": "AC-1.1", "text": "pyproject.toml exists..."},
    {"id": "AC-1.2", "text": "Package structure matches..."}
  ]
}'

# Add to queue (correct format - note story_type not type)
"$PY" "$QH" add-story '{
  "id": "1",
  "title": "Project Setup",
  "story_type": "feature",
  "status": "queued",
  "depends_on": []
}'
```
