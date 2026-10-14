# [TEMPLATE:FILE id=01KR6N6EGQZBP9CX2CMYCVRR0H]
"""Type-safe configuration using pydantic-settings.

Provides Settings class with:
- JSON config file auto-loading via model_validator
- CLI/init argument overrides (highest priority)
- from_file() classmethod for multi-user dispatcher
- ServerConfig section for application-specific settings (P9 placeholder)

Priority: CLI args -> JSON config -> defaults.
Environment variables are NOT used to prevent silent overrides.
Secrets use explicit os.getenv() in their config models.

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Callable, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Import path resolver - adjust import for your package structure
# from .paths import get_config_file_path
from ..infrastructure.paths import get_config_file_path
from ..template_values import APP_NAME, DEFAULT_PORT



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


# ---------------------------------------------------------------------------
# ADOPTER: Replace ServerConfig with your domain configuration.
#
# ServerConfig is a PLACEHOLDER. It represents all configuration specific
# to what your daemon DOES (its domain), as opposed to how it RUNS (daemon
# infrastructure) or what it RECORDS (client_logger).
#
# ── WHAT TO DO ──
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
# ── NAMING GUIDELINES (P9) ──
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
# ── SETTINGS STRUCTURE ──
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
# ── BROWNFIELD PROJECTS ──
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
    """claude-jsonl-mcp domain configuration: how session files are read.

    Kept under the top-level `server` key (owner ruling 2026-10-14: existing
    config.json files keep their shape). The `otel` section lives on
    claude_jsonl_mcp.app_settings.AppSettings.

    Attributes:
        default_timeout_seconds: Default timeout for server operations
        poll_interval: How often to poll for updates in seconds
        idle_threshold_seconds: Seconds after which a completed turn is idle
    """
    default_timeout_seconds: float = 30.0
    poll_interval: float = 0.5
    idle_threshold_seconds: float = 120.0
# [TEMPLATE:END id=domain_config_classes]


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


class ToolCallLogConfig(BaseModel):
    """Tool call log configuration (ADR-022 companion).

    Controls the MCP tool call log via server/mcp/tool_call_middleware.py
    and server/observability/tool_call_logger.py. Shares the 3-tier shape
    (user/project/global) with ClientLoggerConfig by design: both log to
    the same platform directories, just to different files (audit.log
    vs client logs).

    Decoupled from ClientLoggerConfig so adopters can have the tool call
    log on while client logging is off (or vice versa). Default
    enabled=False because the tool call log has privacy and volume
    implications that adopters should opt into consciously.
    """
    enabled: bool = False
    log_to_project: bool = True
    log_to_global: bool = True
    include_args: bool = True
    include_details: bool = True


class RetryConfig(BaseModel):
    """Retry configuration for upstream requests with exponential backoff.

    Consumed by server/resilience/base.py via duck-typed
    `getattr(cfg, 'max_retries', ...)` access, so adopters can pass
    instances of this class OR a compatible subclass with extra fields.
    """
    enabled: bool = Field(default=True, description="Enable/disable retry logic")
    max_retries: int = Field(default=3, ge=0, description="Maximum retry attempts (0 = no retries)")
    initial_delay_ms: int = Field(default=1000, gt=0, description="Initial retry delay in milliseconds")
    max_delay_ms: int = Field(default=30000, gt=0, description="Maximum delay cap in milliseconds")
    multiplier: float = Field(default=2.0, ge=1.0, description="Exponential backoff multiplier")
    retryable_status_codes: list[int] = Field(
        default=[429, 502, 503, 504],
        description="HTTP status codes that trigger retry",
    )


class CircuitBreakerConfig(BaseModel):
    """Circuit breaker for upstream resilience.

    Consumed by `ComposableCircuitBreaker.from_config()` in
    server/resilience/base.py. Returns None from that factory when
    `enabled=False`, so the caller short-circuits without pybreaker overhead.
    """
    enabled: bool = Field(default=True, description="Enable/disable circuit breaker")
    failure_threshold: int = Field(default=5, ge=1, description="Consecutive failures to trip circuit open")
    recovery_timeout_seconds: int = Field(default=60, ge=1, description="Seconds before half-open probe")
    half_open_requests: int = Field(default=1, ge=1, description="Probe requests in half-open state")


class RateLimitingConfig(BaseModel):
    """Rate limiting, retry, and circuit breaker stack for upstream calls.

    Groups the three composable resilience primitives that
    server/resilience/base.py wires together: a RateLimiter (aiolimiter),
    a RetryConfig (tenacity), and a CircuitBreakerConfig (pybreaker).

    Adopters typically extend this class in their own settings file with
    a domain-specific api field (e.g., `api: RateLimiterConfig`) and wire
    it into each upstream client's factory:

        UpstreamClient.create(
            rate_limiter=RateLimiter.from_config(settings.rate_limiting.api),
            circuit_breaker=ComposableCircuitBreaker.from_config(
                settings.rate_limiting.circuit_breaker, name="api",
            ),
            retry_config=settings.rate_limiting.backoff,
        )
    """
    circuit_breaker: CircuitBreakerConfig = Field(default_factory=CircuitBreakerConfig)
    backoff: RetryConfig = Field(default_factory=RetryConfig)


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


class Settings(BaseSettings):
    """Application settings with JSON + env var support.

    Priority (highest wins):
    1. Environment variables (APP_NAME_DAEMON__PORT=9000)
    2. JSON config file (auto-discovered via paths module)
    3. Built-in defaults (defined in DaemonConfig/ServerConfig)
    """
    model_config = SettingsConfigDict(
        # Environment variables excluded — prevents silent overrides from
        # hooks or shell state. Secrets use explicit os.getenv() in models.
        # Priority: CLI args -> JSON config -> defaults.
        case_sensitive=False,
        extra="ignore",
    )

    # -- Infrastructure (keep as-is) --
    daemon: DaemonConfig = Field(default_factory=DaemonConfig)
    client_logger: ClientLoggerConfig = Field(default_factory=ClientLoggerConfig)
    # The bounded RAW reveal buffer (observability/log_redaction.py), for development only:
    # {"retention_minutes": 60, "max_bytes": 8388608}. Unset -- the deployment setting --
    # means no buffer; so does any value the buffer's own parser rejects. Typed Any on
    # purpose: a bad value must turn the buffer off, never fail Settings() and the server.
    reveal_buffer: Any = None
    # Uncomment if your daemon uses server/mcp/tool_call_middleware.py
    # to record MCP tool calls to the JSONL tool call log (ADR-022 companion).
    # A project that already loads this section as `audit` keeps that key:
    # renaming it orphans the `audit` block in its config.json (extra="ignore").
    # tool_call_log: ToolCallLogConfig = Field(default_factory=ToolCallLogConfig)
    # Uncomment if your upstream clients use the resilience stack
    # (server/resilience/base.py). Requires `pybreaker`, `tenacity`,
    # and `aiolimiter` (see PYPROJECT.template.md optional deps):
    # rate_limiting: RateLimitingConfig = Field(default_factory=RateLimitingConfig)
    # Uncomment if your daemon executes shell commands (ADR-025):
    # shell: ShellConfig = Field(default_factory=ShellConfig)

    # -- Domain (ADOPTER) --
    server: ServerConfig = Field(default_factory=ServerConfig)  # [TEMPLATE:INLINE id=domain_root] Rename `server` to your app key and ServerConfig to your domain class

    @model_validator(mode='before')
    @classmethod
    def load_json_config(cls, values: dict[str, Any]) -> dict[str, Any]:
        """Auto-load config from JSON file if it exists."""
        config_path = get_config_file_path()
        if config_path is not None and config_path.exists():
            try:
                raw = json.loads(config_path.read_text(encoding='utf-8'))
                stripped = _strip_comments(raw)
                # ADR-019: Filter to known model fields to prevent ValidationError
                # from extra keys added by config evolution or template customization
                valid_keys = set(cls.model_fields.keys())
                filtered = {k: v for k, v in stripped.items() if k in valid_keys}
                return {**filtered, **values}
            except (json.JSONDecodeError, OSError):
                pass
        return values

    @classmethod
    def from_file(cls, config_path: Path) -> 'Settings':
        """Load from explicit path (used by dispatcher for per-user configs)."""
        if config_path.exists():
            try:
                raw = json.loads(config_path.read_text(encoding='utf-8'))
                stripped = _strip_comments(raw)
                # ADR-019: Filter to known model fields
                valid_keys = set(cls.model_fields.keys())
                filtered = {k: v for k, v in stripped.items() if k in valid_keys}
                return cls(**filtered)
            except (json.JSONDecodeError, OSError):
                pass
        return cls()


def _strip_comments(data: dict) -> dict:
    """Recursively remove _-prefixed and $-prefixed comment fields."""
    if not isinstance(data, dict):
        return data
    return {
        k: _strip_comments(v) if isinstance(v, dict) else v
        for k, v in data.items()
        if not k.startswith('_') and not k.startswith('$')
    }


_settings: Optional[Settings] = None

def get_settings(*, _force_reload: bool = False) -> Settings:
    """Get cached settings singleton."""
    global _settings
    if _settings is None or _force_reload:
        _settings = Settings()
    return _settings


# --- Per-Project Configuration (ADR-020) ---

PROJECT_CONFIG_DIR = f'.{APP_NAME}'
PROJECT_CONFIG_FILE = 'config.json'


class ProjectConfig(BaseModel):
    """Per-project config loaded from .APP_NAME/config.json.

    Override this with project-scoped fields from your domain config.
    Values replace (not merge with) the corresponding Settings fields.
    """
    pass  # Adopter adds project-scoped fields here


def load_project_config(project_root: Path) -> Optional[ProjectConfig]:
    """Load project-local config. Returns None if file doesn't exist."""
    config_path = project_root / PROJECT_CONFIG_DIR / PROJECT_CONFIG_FILE
    if not config_path.exists():
        return None
    raw = json.loads(config_path.read_text(encoding='utf-8'))
    cleaned = _strip_comments(raw)
    return ProjectConfig.model_validate(cleaned)


# --- Activation Guard Middleware (ADR-021) ---

from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools.tool import ToolResult
from mcp.types import TextContent

# Tools exempt from activation requirement.
# Adopter customizes: replace [prefix] with your tool name prefix.
_ACTIVATION_EXEMPT_TOOLS: frozenset[str] = frozenset({
    # "[prefix]_activate_project",
    # "health_tool",
})


def _default_activation_check() -> bool:
    """True when a project is active (the activation module imports this one, so look it up lazily)."""
    import importlib

    from ..template_values import SERVER_PACKAGE

    _rel = f"..{SERVER_PACKAGE}.activate_project" if SERVER_PACKAGE else "..activate_project"
    get_project_root = importlib.import_module(_rel, __package__).get_project_root

    return get_project_root() is not None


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
        self._check_active = activation_check or _default_activation_check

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

