---
id: "3"
title: "Create configuration system"
type: feature
status: queued
depends_on: ["2"]
acceptance_criteria:
  - "AC-3.1: config.py created at src/claude_jsonl_mcp/config.py"
  - "AC-3.2: DaemonConfig model with enabled, host, port, log_level, config_poll_seconds, session_poll_seconds"
  - "AC-3.3: ServerConfig model with default_timeout_seconds, poll_interval"
  - "AC-3.4: Settings class using pydantic-settings with env_prefix=CLAUDE_JSONL_"
  - "AC-3.5: Config loads from JSON file at get_config_file_path()"
  - "AC-3.6: Environment variables override file config"
  - "AC-3.7: Default port is 8450"
---

## Description

Implement pydantic-settings based configuration system following CONFIG.template.md pattern. The config supports both file-based configuration and environment variable overrides.

## Implementation Notes

```python
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

class DaemonConfig(BaseModel):
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 8450
    log_level: str = "INFO"
    config_poll_seconds: int = 3
    session_poll_seconds: int = 3

class ServerConfig(BaseModel):
    default_timeout_seconds: float = 30.0
    poll_interval: float = 0.5

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CLAUDE_JSONL_",
        env_nested_delimiter="__",
    )
    daemon: DaemonConfig = Field(default_factory=DaemonConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
```

## Verification

```bash
uv run python -c "from claude_jsonl_mcp.config import Settings; s = Settings(); print(s.daemon.port)"
# Should print: 8450
```
