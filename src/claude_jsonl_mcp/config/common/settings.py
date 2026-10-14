# [TEMPLATE:FILE id=01KR6N6EFRX9M8NZAX7QDAQDT0]
"""Type-safe configuration using pydantic-settings v2 custom source pattern.

Provides Settings class with:
- JsonConfigSettingsSource as a proper PydanticBaseSettingsSource subclass
- settings_customise_sources() wiring: init kwargs > JSON file > defaults
- get_settings() singleton with optional explicit config_path override
- from_file() classmethod for multi-user dispatcher per-user configs
- ClientLoggerConfig, ShellConfig infrastructure sections
- ProjectConfig + ProjectActivationMiddleware for per-project scoping
- ServerConfig section for application-specific settings (P9 placeholder)

This is the v2 PydanticBaseSettingsSource approach. Uses
settings_customise_sources() instead of model_validator(mode='before')
for proper integration with the pydantic-settings source chain.

Priority: init kwargs -> JSON config -> defaults.
Environment variables are NOT used to prevent silent overrides.
Secrets use explicit os.getenv() in their config models.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

from ...infrastructure.paths import get_config_file_path
from ...template_values import APP_NAME, DEFAULT_PORT



# ============================================================
# JSON Config Source (pydantic-settings v2 protocol)
# ============================================================


def _strip_comments(data: dict) -> dict:
    """Recursively remove _-prefixed and $-prefixed comment fields."""
    if not isinstance(data, dict):
        return data
    return {
        k: _strip_comments(v) if isinstance(v, dict) else v
        for k, v in data.items()
        if not k.startswith('_') and not k.startswith('$')
    }


class JsonConfigSettingsSource(PydanticBaseSettingsSource):
    """Pydantic-Settings v2 custom source that reads a JSON config file.

    Implements the PydanticBaseSettingsSource protocol:
    - __init__(settings_cls, config_path): resolves path via get_config_file_path() if not provided
    - get_field_value(field, field_name): returns (default, field_name, False) per protocol
    - __call__(): reads JSON file, strips comments, filters to known fields (ADR-019)

    Priority in settings_customise_sources: init kwargs > JSON file > defaults.
    """

    def __init__(
        self,
        settings_cls: type[BaseSettings],
        config_path: Path | None = None,
    ) -> None:
        super().__init__(settings_cls)
        self._config_path = config_path or get_config_file_path()

    def get_field_value(
        self,
        field: FieldInfo,
        field_name: str,
    ) -> tuple[Any, str, bool]:
        """Return (field_default, field_name, False) as required by the protocol."""
        return field.default, field_name, False

    def __call__(self) -> dict[str, Any]:
        """Read JSON config file and return filtered settings dict."""
        if self._config_path is None or not self._config_path.exists():
            return {}
        try:
            raw = json.loads(self._config_path.read_text(encoding='utf-8'))
            stripped = _strip_comments(raw)
            # ADR-019: Filter to known model fields to prevent ValidationError
            valid_keys = set(self.settings_cls.model_fields.keys())
            return {k: v for k, v in stripped.items() if k in valid_keys}
        except (json.JSONDecodeError, OSError):
            return {}


# ============================================================
# Infrastructure Config Sections (template-owned)
# ============================================================


class DaemonConfig(BaseModel):
    """Daemon service configuration."""
    enabled: bool = True
    host: str = '127.0.0.1'
    port: int | None = Field(default=DEFAULT_PORT, ge=1024, le=65535)
    transport: Literal['streamable-http', 'stdio'] = 'streamable-http'
    log_level: str = 'DEBUG'
    config_poll_seconds: int = 3
    config_debounce_seconds: float = 1.0
    session_poll_seconds: int = 3
    wait_for_session: bool = True
    health_check_interval: int = 30

    @field_validator('host')
    @classmethod
    def host_must_not_be_empty(cls, v: str) -> str:
        """Validate that host is not empty or whitespace-only."""
        if not v or not v.strip():
            raise ValueError('host must be a non-empty string')
        return v


class ClientLoggerConfig(BaseModel):
    """Client logger configuration (ADR-022).

    Controls the 3-tier hierarchical client logging system.
    See templates/CLIENT_LOGGING.template.md for architecture details.
    """
    enabled: bool = True
    log_to_project: bool = True
    log_to_global: bool = True
    include_args: bool = True
    include_details: bool = True


class ShellConfig(BaseModel):
    """Shell execution configuration (ADR-025).

    Controls process guard limits for subprocess containment.
    Uncomment the `shell` field on Settings to enable.
    Adopters add their own fields as needed (enabled, deny_patterns,
    timeout_max, etc.).
    """
    process_limit: int = Field(
        default=50,
        ge=1,
        le=1000,
        description="Max concurrent processes per Job Object (Win) or RLIMIT_NPROC (POSIX)",
    )


# ---------------------------------------------------------------------------
# ADOPTER: Replace ServerConfig with your domain configuration.
#
# ServerConfig is a PLACEHOLDER. It represents all configuration specific
# to what your daemon DOES (its domain), as opposed to how it RUNS (daemon
# infrastructure) or what it RECORDS (client_logger).
#
# -- WHAT TO DO --
#
# 1. Create a root domain config class named <AppName>Config.
#
# 2. Nest ALL domain config sections inside it. Each section is a
#    separate BaseModel class named for the BEHAVIOR it controls.
#
# 3. On Settings, replace `server: ServerConfig` with:
#       [app_name]: <AppName>Config = Field(default_factory=<AppName>Config)
#
# 4. Delete the ServerConfig class.
#
# -- NAMING GUIDELINES (P9) --
#
# Config keys are read by users editing JSON files and by agents reading
# code. Names must be self-describing: a reader should understand what a
# key controls without needing to read the docstring or implementation.
#
# Rule 1: Name sections by the USER-FACING BEHAVIOR they control, not by
#          the implementation mechanism.
#
#   BAD:  scheduler, watcher, thread_pool, handler    (implementation nouns)
#   GOOD: push, fetch, export, ingest, lookup         (what the daemon does)
#
# Rule 2: Name fields by WHAT they affect + the UNIT or TYPE.
#
#   BAD:  interval, timeout, limit, count, enabled    (ambiguous without context)
#   GOOD: push_interval_minutes, api_timeout_seconds,
#         max_items_per_batch, cache_enabled           (self-describing)
#
# Rule 3: Avoid vendor-specific section names. Use the generic behavior.
#
#   BAD:  slack, postgres, stripe        (locks config to one vendor)
#   GOOD: notify, storage, billing       (behavior that could target any vendor)
#
# Rule 4: One section per behavior. Never two sections controlling the same
#          thing (e.g., don't have both `export` and `storage` for outputs).
#
# -- SETTINGS STRUCTURE --
#
# The three-layer pattern separates infrastructure from domain:
#
#   class Settings(BaseSettings):
#       daemon: DaemonConfig              # HOW the process runs
#       client_logger: ClientLoggerConfig  # WHAT gets recorded
#       [app_name]: <AppName>Config      # WHAT the process does
#
# The domain config class contains sections for each behavior the daemon
# performs. Think of it as a component diagram: each section maps to a
# logical component in the daemon's data flow.
#
# Example: a daemon that ingests data from an API, transforms it, and
# pushes results to downstream consumers:
#
#   [ingest] --> [transform] --> [export]
#       |                           |
#   api credentials         endpoint list + CSV
#   rate limits             retry policy
#   batch tuning            output format
#
# Each box becomes a config section under the domain root:
#
#   class <AppName>Config(BaseModel):
#       ingest: IngestConfig       # Source API credentials + rate limits
#       transform: TransformConfig # Processing rules + output format
#       export: ExportConfig       # Destination endpoints + file export
#       targets: list[TargetConfig]  # What entities to track
#
# -- BROWNFIELD PROJECTS --
#
# If the existing codebase has flat top-level config sections, nest them
# all under a single root domain config class. Rename sections that use
# implementation nouns or vendor names. Do NOT keep domain fields flat
# alongside daemon/client_logger.
# See helpers/migrate-brownfield.md Step 5b.
# ---------------------------------------------------------------------------

# [TEMPLATE:BEGIN id=domain_config_classes v=1]
# ADOPTER: define your domain config classes here. At minimum, you must
# replace ServerConfig with a class named after your app (e.g., AbidConfig)
# and update the `domain_root` field on Settings below to match. ServerConfig
# must not ship to production as-is.
class ServerConfig(BaseModel):
    """PLACEHOLDER -- Replace with your domain configuration class.

    See the naming guidelines above. This class and the `server` field
    on Settings must not ship to production as-is.
    """
    pass
# [TEMPLATE:END id=domain_config_classes]


# ============================================================
# Settings Root
# ============================================================


class Settings(BaseSettings):
    """Application settings with JSON + env var support (pydantic-settings v2 pattern).

    Priority (highest wins):
    1. init kwargs (constructor arguments / CLI overrides)
    2. JSON config file (auto-discovered via paths module, or explicit config_path)
    3. Built-in defaults (defined in DaemonConfig/ServerConfig/etc.)

    Environment variables and dotenv are excluded to prevent silent overrides.
    Uses settings_customise_sources() for proper pydantic-settings v2 integration.
    """
    model_config = SettingsConfigDict(
        case_sensitive=False,
        extra="ignore",
    )

    # -- Infrastructure (keep as-is) --
    daemon: DaemonConfig = Field(default_factory=DaemonConfig)
    client_logger: ClientLoggerConfig = Field(default_factory=ClientLoggerConfig)
    # Uncomment if your daemon executes shell commands (ADR-025):
    # shell: ShellConfig = Field(default_factory=ShellConfig)

    # -- Domain (ADOPTER) --
    server: ServerConfig = Field(default_factory=ServerConfig)  # [TEMPLATE:INLINE id=domain_root] Rename `server` to your app key and ServerConfig to your domain class

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Wire custom JSON source into the priority chain.

        Priority: init kwargs -> JSON config -> defaults.
        Environment variables and dotenv excluded to prevent silent overrides.
        """
        return (init_settings, JsonConfigSettingsSource(settings_cls))

    @classmethod
    def from_file(cls, config_path: Path) -> 'Settings':
        """Load from explicit path (used by dispatcher for per-user configs).

        Bypasses the default get_config_file_path() auto-discovery and reads
        from the given path directly. Uses JsonConfigSettingsSource internally
        so the same comment-stripping and ADR-019 field filtering apply.
        """
        source = JsonConfigSettingsSource(cls, config_path)
        return cls(**source())


# ============================================================
# Settings Singleton
# ============================================================


_settings_cache: Optional[Settings] = None


def get_settings(
    config_path: Path | None = None,
    *,
    _force_reload: bool = False,
) -> Settings:
    """Get cached settings singleton.

    Args:
        config_path: Optional explicit path to JSON config file. When provided,
            bypasses auto-discovery and uses this path directly.
        _force_reload: If True, discard cache and construct fresh Settings.

    Returns:
        Cached Settings instance (or new instance if cache is empty/force-reload).
    """
    global _settings_cache
    if _settings_cache is None or _force_reload:
        if config_path is not None:
            _settings_cache = Settings.from_file(config_path)
        else:
            _settings_cache = Settings()
    return _settings_cache


# ============================================================
# Per-Project Configuration (ADR-020)
# ============================================================

PROJECT_CONFIG_DIR = f'.{APP_NAME}'
PROJECT_CONFIG_FILE = 'config.json'

_active_project_root: Optional[Path] = None


class ProjectConfig(BaseModel):
    """Per-project config loaded from .APP_NAME/config.json.

    Override this with project-scoped fields from your domain config.
    Values replace (not merge with) the corresponding Settings fields.
    """
    pass


def load_project_config(project_root: Path) -> Optional[ProjectConfig]:
    """Load project-local config. Returns None if file doesn't exist."""
    config_path = project_root / PROJECT_CONFIG_DIR / PROJECT_CONFIG_FILE
    if not config_path.exists():
        return None
    raw = json.loads(config_path.read_text(encoding='utf-8'))
    cleaned = _strip_comments(raw)
    return ProjectConfig.model_validate(cleaned)


# ============================================================
# Activation Guard Middleware (ADR-021)
# ============================================================

from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.tool import ToolResult
from mcp.types import TextContent

_ACTIVATION_EXEMPT_TOOLS: frozenset[str] = frozenset({
    # "[prefix]_activate_project",
    # "health_tool",
})


class ProjectActivationMiddleware(Middleware):
    """Reject non-exempt tool calls when no project is active.

    Enforces that MCP clients call the activate_project tool before
    using any project-scoped tools. Returns a clear error guiding
    the client to activate first.

    Usage:
        mcp = FastMCP(APP_NAME)
        mcp.add_middleware(ProjectActivationMiddleware())
    """

    def __init__(
        self,
        *,
        exempt_tools: frozenset[str] | None = None,
        activation_check: Callable[[], bool] | None = None,
    ):
        self._exempt_tools = exempt_tools or _ACTIVATION_EXEMPT_TOOLS
        self._check_active = activation_check or (lambda: _active_project_root is not None)

    async def on_call_tool(
        self,
        context: MiddlewareContext,
        call_next: CallNext,
    ) -> ToolResult:
        tool_name = context.message.name
        if tool_name not in self._exempt_tools and not self._check_active():
            return ToolResult(
                content=[TextContent(
                    type="text",
                    text=(
                        f"Error: No project activated. "
                        f"Call the activate_project tool with "
                        f'project_root="/path/to/project" '
                        f"before using {tool_name}."
                    ),
                )],
            )
        return await call_next(context)
