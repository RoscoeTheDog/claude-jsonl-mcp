---
slug: settings-extra-ignore
display_id: C4
file: src/claude_jsonl_mcp/config.py
lines: L103-L106
phase: 1
confidence: high
depends_on: []
shared_files:
  - src/claude_jsonl_mcp/config.py
blind_spots: []
priority: medium
finding_status: partial
---
### C4: `src/claude_jsonl_mcp/config.py` — Add `extra="ignore"` to `SettingsConfigDict` (ADR-019)

- **Currently**: `config.py` lines 103–106 configure `SettingsConfigDict` as:
  ```python
  model_config = SettingsConfigDict(
      env_prefix='CLAUDE_JSONL_MCP_',
      env_nested_delimiter='__'
  )
  ```
  Without `extra="ignore"`, any unknown key in `config.json` (e.g., a key added by a future template version or by a user experimenting with configuration) will cause a Pydantic `ValidationError` and crash the settings load. The existing `load_json_config` validator's `{**stripped, **values}` merge passes unknown keys straight to Pydantic without filtering.

- **Change**: Add `extra="ignore"` to `SettingsConfigDict` in `Settings` (line 103–106):
  ```python
  model_config = SettingsConfigDict(
      env_prefix='CLAUDE_JSONL_MCP_',
      env_nested_delimiter='__',
      extra="ignore",
  )
  ```

  This is the template's ADR-019 protection (documented in `resources/snippets/server/config/settings.py` line 299–302). It allows config.json to evolve forward-compatibly: adding new top-level sections (e.g., a future `otel` section not yet modeled) does not cause `ValidationError`. The merge in `load_json_config` at line 131 (`merged = {**stripped, **values}`) already passes all keys; `extra="ignore"` is the model-level gate.

  **Note on env-var divergence**: The template's `settings.py` deliberately omits `env_prefix` and `env_nested_delimiter`, with the rationale "Environment variables NOT used to prevent silent overrides from hooks or shell state." The jsonl-mcp explicitly enables env var support (`CLAUDE_JSONL_MCP_DAEMON__PORT` etc.), which is a valid adopter choice documented in the existing `config.py` docstring. This shard does NOT remove the env var prefix — it only adds the missing `extra="ignore"` guard which is orthogonal to env var support.

- **Impact**: Robustness. Without this fix, a user who adds `"_comment": "..."` at the root of their `config.json` (a documented comment pattern already stripped by `_strip_comment_fields`) but forgets the underscore prefix, or a config file updated by a newer template version, causes `ValidationError` and the server falls back to defaults — silently, since `load_json_config` swallows parse errors. With `extra="ignore"`, unknown fields are discarded gracefully.

#### Verification
1. Add an unknown key `"future_feature": {"enabled": true}` to `config.json`; confirm `Settings()` loads successfully without `ValidationError`.
2. Remove the unknown key; confirm all existing fields still load correctly.

#### Constraint compliance
- **Liveness**: template pattern sourced from live `resources/snippets/server/config/settings.py` lines 266–273.
- **Property**: infra-only (settings loading); domain tools unaffected.
- **Scope**: `src/claude_jsonl_mcp/config.py` is in-scope.
- **Anti-claim**: absence of `extra="ignore"` confirmed by Grep returning 0 matches.
- **Reuse**: jsonl-mcp specific.
