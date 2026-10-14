# [TEMPLATE:FILE id=01KR6N6EQ18ADNXEB2PCCKQ9G1]
"""Project activation tool and state management (ADR-020, ADR-021, ADR-023).

Provides a reusable activate_project MCP tool implementation with:
  - Path validation (absolute, existing directory)
  - Per-project config loading from .APP_NAME/config.json
  - Config hot-reload background task with last-known-good fallback
  - Client logger project-tier sink activation
  - Config warning propagation to tool responses

Module-level state:
  - _active_project_root: Currently active project Path (or None)
  - _config_watcher_task: Background asyncio.Task for config polling
  - _last_valid_project_config: Last successfully parsed ProjectConfig
  - _config_warning: Non-None when local config has parse errors

Integration:
  - ClientLoggerMiddleware reads project_root via get_project_root() callable
  - ProjectActivationMiddleware checks _active_project_root is not None
  - Config tools (get_config, update_config) depend on active project

Values: APP_NAME, PACKAGE_NAME, DEFAULT_PORT (and the rest of the canonical set) come from the adopter-owned template_values module.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from loguru import logger

from ..config.settings import (
    PROJECT_CONFIG_DIR,
    PROJECT_CONFIG_FILE,
    ProjectConfig,
    load_project_config,
)

# --- Module-Level State ---

_active_project_root: Path | None = None
_config_watcher_task: asyncio.Task | None = None
_last_valid_project_config: ProjectConfig | None = None
_config_warning: str | None = None


def get_project_root() -> Path | None:
    """Return the currently active project root.

    Used as the get_project_root callable for ClientLoggerMiddleware (ADR-023).
    """
    return _active_project_root


def _get_config_warning() -> dict | None:
    """Return a config warning dict if a parse error is active, else None.

    Inject into tool responses to propagate config issues to MCP clients:

        result = {"data": tool_output}
        warning = _get_config_warning()
        if warning:
            result.update(warning)
        return result
    """
    if _config_warning is not None:
        return {"_config_warning": _config_warning}
    return None


# --- Project Config Application ---


def _apply_project_config(
    project_root: Path,
    project_config: ProjectConfig | None = None,
) -> None:
    """Rebuild server-scoped dependencies from project config.

    Adopter customization point: replace the stub body with logic that
    rebuilds your domain's per-project dependencies (e.g., PathValidator,
    ContentScanner, ShellValidator).

    Args:
        project_root: Project directory (used as fallback base_directory).
        project_config: Local config, or None to use global defaults with
            project_root as base_dir.
    """
    # [TEMPLATE:OPTIONAL id=apply_project_config v=1]
    # ADOPTER: rebuild per-project dependencies here. Safe to leave as `pass`
    # if the domain has no project-scoped state. Example:
    #
    # global path_validator, content_scanner
    # if project_config is not None:
    #     path_validator = PathValidator(
    #         base_directories=project_config.base_directories or [str(project_root)],
    #         ...
    #     )
    # else:
    #     path_validator = PathValidator(
    #         base_directories=[str(project_root)],
    #         ...
    #     )
    pass
    # [TEMPLATE:END id=apply_project_config]


# --- Config Watch Loop ---


async def _config_watch_loop(
    settings: "Settings",  # noqa: F821 - forward reference
    client_logger: "ClientLogger",  # noqa: F821 - forward reference
) -> None:
    """Background task that polls the local project config for changes.

    Uses ConfigWatcher for debounced change detection and maintains a
    last-known-good config fallback when the file contains errors.

    Args:
        settings: Global Settings instance (for poll interval).
        client_logger: ClientLogger instance (unused here but available
            for adopter extensions).
    """
    global _last_valid_project_config, _config_warning

    if _active_project_root is None:
        return

    config_path = _active_project_root / PROJECT_CONFIG_DIR / PROJECT_CONFIG_FILE

    # Import here to avoid circular dependency
    from ..config.config_watcher import ConfigWatcher

    watcher = ConfigWatcher(
        config_path,
        poll_seconds=settings.daemon.config_poll_seconds,
    )
    watcher.reset()

    while True:
        await asyncio.sleep(watcher.poll_seconds)
        if watcher.check_for_changes():
            logger.info("Project config changed, hot-reloading")
            try:
                project_config = load_project_config(_active_project_root)
                _apply_project_config(_active_project_root, project_config)
                if project_config is not None:
                    _last_valid_project_config = project_config
                _config_warning = None
                watcher.reset()
                logger.info("Project config reloaded successfully")
            except Exception as e:
                msg = f"Project config reload failed: {e}"
                logger.error(msg)
                _config_warning = msg
                # Fall back to last known good config
                if _last_valid_project_config is not None:
                    logger.info("Using last-known-good project config")
                    _apply_project_config(
                        _active_project_root, _last_valid_project_config
                    )
                watcher.reset()


# --- MCP Tool Handler ---


async def activate_project_tool(
    project_root: str,
    *,
    settings: "Settings",  # noqa: F821
    client_logger: "ClientLogger",  # noqa: F821
) -> dict:
    """Activate a project directory for MCP operations.

    Loads per-project configuration from {project_root}/.APP_NAME/config.json
    if it exists. This overrides global policy with project-specific settings.

    Call this once at the start of a session when working in a specific project.
    If no local config exists, the project root is used as the sole base directory
    with global defaults.

    Args:
        project_root: Absolute path to the project root directory.
        settings: Global Settings instance.
        client_logger: ClientLogger instance for project-tier sink activation.

    Returns:
        Activation result with effective config summary.
    """
    global _active_project_root, _config_watcher_task
    global _last_valid_project_config, _config_warning

    root = Path(project_root)
    if not root.is_absolute():
        return {"error": "project_root must be an absolute path"}
    if not root.is_dir():
        return {"error": f"Directory does not exist: {project_root}"}

    _active_project_root = root
    _config_warning = None

    # Activate project-level client logger sink (ADR-022)
    client_logger.set_project(root)

    # Create .APP_NAME/ dir if it doesn't exist (but not the config file)
    config_dir = root / PROJECT_CONFIG_DIR
    config_dir.mkdir(exist_ok=True)

    # Load local config
    has_local_config = False
    try:
        project_config = load_project_config(root)
        has_local_config = project_config is not None
        _apply_project_config(root, project_config)
        if project_config is not None:
            _last_valid_project_config = project_config
    except Exception as e:
        msg = f"Failed to load project config: {e}"
        logger.error(msg)
        _config_warning = msg
        # Apply defaults with project root as base
        _apply_project_config(root, None)

    # Start/restart config watcher
    if _config_watcher_task is not None:
        _config_watcher_task.cancel()
    _config_watcher_task = asyncio.create_task(
        _config_watch_loop(settings, client_logger)
    )

    result: dict = {
        "project_root": str(root),
        "has_local_config": has_local_config,
        "config_dir": str(config_dir),
    }
    if _config_warning:
        result["_config_warning"] = _config_warning
    return result
