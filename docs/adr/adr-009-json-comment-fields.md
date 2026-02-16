# ADR-009: JSON Comment Field Stripping

**Status**: Accepted
**Date**: 2026-02

## Decision

Support `_`-prefixed and `$`-prefixed keys in config.json as inline documentation, stripped at load time before Pydantic validation.

## Context

JSON does not support comments natively. Users editing config.json have no way to document what each field does without breaking the parser or Pydantic validation.

## Rationale

- Enables human-readable documentation in config files
- `_comment`, `_help`, `$schema` keys are stripped before Pydantic sees them
- No impact on valid config keys (none start with `_` or `$`)
- Recursive: works for nested config sections

Example:
```json
{
  "_comment": "Daemon configuration for claude-jsonl-mcp",
  "daemon": {
    "port": 8422,
    "_port_help": "Default 8422. Set null for auto-assignment."
  }
}
```

## Implementation

- `config.py:_strip_comment_fields()`: Recursive dict filter
- Called in `Settings.load_json_config()` (model_validator) and `Settings.from_file()`
