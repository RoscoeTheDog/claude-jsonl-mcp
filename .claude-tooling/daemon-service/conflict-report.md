# daemon-service 8.0.0 brownfield migration — conflict report

Adoption of `components/templates/daemon-service` 8.0.0 (upstream `main` @ c034066) into
claude-jsonl-mcp, per `resources/helpers/migrate-brownfield.md` (helper Step 7). Inputs and the
raw responsibility-matrix data: [migration-log.md](migration-log.md).

## Owner rulings (2026-10-14)

| Question | Ruling |
|---|---|
| Config file shape | keep top-level `server` + `otel` sections (CLAUDE.md Deliberate Deviations) |
| Env-var overrides (`CLAUDE_JSONL_MCP_<SECTION>__<FIELD>`) | dropped — `config/settings.py` stays canon |
| Transport | switch to streamable-HTTP (`/mcp`); legacy SSE migrated by the setup wizard |
| Backport | enabled (fetch + backport pointers planted) |
| Adoption profile | `daemon-service@1.2` accepted verbatim |

## Resolved conflicts

| # | Brownfield pattern | Template pattern | Resolution |
|---|---|---|---|
| 1 | Flat package layout (`server.py`, `paths.py`, `daemon/`, `cli/`) | Mirrored snippet layout (`mcp/`, `infrastructure/`, `lifecycle/`, `config/`, ...) | 73 snippets planted at mirrored paths; legacy modules rewired and removed |
| 2 | `server.py` owned FastMCP instance, lifespan, entry point and tools | `mcp/server.py` snippet owns the server; tools are a domain module | `server.py` -> `tools.py`, imported at the `domain_tool_imports` anchor; OTel start/stop in `lifespan_startup`/`lifespan_shutdown`; `new_request_context()` first in all 9 tools |
| 3 | `config.py`: Settings(daemon, server, otel) + env prefix + watcher/loader/init helpers | `config/settings.py` + `config_init.py` + `config_watcher.py` | `ServerConfig` filled in the snippet's `domain_config_classes` region; `otel` on `app_settings.AppSettings` (subclass); `mutate_config`/`load_config` in `app_settings.py`; watcher/loader/init from the snippets |
| 4 | SSE transport, client registered at `/sse` | streamable-HTTP hard-coded in `mcp/server.py` | `app_settings.migrate_legacy_config()` rewrites `daemon.transport: "sse"` (the snippet's DaemonConfig rejects it); the setup wizard runs it before the service step and re-registers a stale SSE client entry as `http://127.0.0.1:PORT/mcp` |
| 5 | Dynamic port fallback + `server_status.json` (ADR-008) | Readiness gate: occupied port -> exit 48, dispatcher backoff restarts | Template wins (helper Critical Rule 4); ADR-008 marked Superseded |
| 6 | Custom `/health` handler with circuit-breaker state | `health_endpoint` -> `observability.health.check_health()` | Snippet adopted |
| 7 | `paths.py` domain extras (LocalSystem-safe `get_claude_projects_dir`, fix 8b64941) | `infrastructure/paths.py` | Moved below the snippet's `domain_paths` anchor — fix preserved |
| 8 | CLI root with top-level `quick-install`/`uninstall`, legacy `bootstrap` group | `infrastructure/cli` app; service verbs only under `bootstrap` | Domain groups (`daemon`, `config`, `setup`, `hooks`) and `install.py` moved into `infrastructure/cli/` and registered via `domain_command_imports`; top-level `quick-install`/`uninstall` kept (deviation, not owner-ruled); legacy `bootstrap list` stub dropped |
| 9 | Flat `scripts/installer.py` (BL-001) | `scripts/installer/` package | Package planted; flat file removed; BL-001 completed |
| 10 | `content_scanner.py` absent | Style G REDIRECT shim -> runtime canonical | Planted from `components/runtime/resources/claude-runtime/scripts/content_scanner.py` |

## Unresolved gaps (requires attention)

| # | Item | Status | Action |
|---|---|---|---|
| 1 | Deploy | Not reinstalled | Run the installer (`scripts/setup.bat`); it migrates the live config and Claude Code registration; then `/mcp` once in each Claude Code session |
| 2 | `install/quick_install.py` snippet | Not wired | Domain `infrastructure/cli/install.py` still implements `quick-install` (carries `--use-task-scheduler`); wire to the snippet or drop the option |
| 3 | `mcp/server_fastapi.py` snippet | Inert (planted per "copy every snippet") | Only used if `SERVER_MODULE` is set to `server_fastapi`; needs `fastapi`/`uvicorn` deps then |
| 4 | Pre-existing ruff F-hits in domain code (`hooks.py` F541 x2, `otel_receiver.py` F401/F841) | Unchanged | BL-003 |
| 5 | README "Available Tools" lists 5 of 9 tools | Unchanged | Content fix, outside this migration |

## Responsibility matrix

| Snippet (target) | Legacy module(s) replaced | Callers | Strategy |
|---|---|---|---|
| `infrastructure/paths.py` | `paths.py` | cli/*, config, daemon/*, server, tests | Direct rewire; domain extras below the anchor |
| `observability/logging_setup.py` | `logging_setup.py` | server, tests | Direct |
| `infrastructure/server_entry.py` | `server_entry.py` | (entry) | Replaced |
| `config/settings.py` + `config_init.py` + `config_watcher.py` | `config.py` | 12 | Domain layer `app_settings.py`; direct rewire |
| `mcp/server.py` | `server.py` (server half) | server_entry | Domain tools module `tools.py` |
| `infrastructure/cli/*` | `cli/__init__.py`, `cli/bootstrap.py` | tests | Replaced; domain command modules moved in |
| `lifecycle/bootstrap_daemon.py`, `dispatcher.py`, `session_detector.py`, `windows_service.py` | `daemon/bootstrap.py`, `dispatcher.py`, `session_detector.py`, `windows_service.py`, `daemon/__init__.py` | cli/bootstrap, tests | Replaced |
| `observability/health.py` | `daemon/health.py` | cli/daemon, tests | Direct |
| `install/installer.py` | `daemon/installer.py` | cli/install, cli/bootstrap | Direct |
| `scripts/installer/` | `scripts/installer.py` | setup.bat/.sh | Replaced (rendered launchers) |

## Deprecated modules removed

`config.py`, `paths.py`, `logging_setup.py`, `server_entry.py`, `cli/__init__.py`, `cli/bootstrap.py`,
`daemon/` (7 modules), `scripts/installer.py` — all recoverable from git history (`8800293`).

## Tests

Final suite: 385 passed, 9 skipped, 0 failed (isolated venv; the snippet root `conftest.py`
confirmed no live config was touched). Retargeted: every reference to a moved module.
Rewritten: `tests/test_config.py` (domain config + migration). Removed because they asserted the
LEGACY API of code that is now canon (tested upstream): `tests/test_server_main.py`; 62 cases across
`test_bootstrap_uv`, `test_build_installer`, `test_cli` (1), `test_configure_claude_code`,
`test_dispatcher`, `test_health`, `test_install_scripts`, `test_installer`, `test_logging_setup`,
`test_paths`, `test_port_discovery`, `test_session_detector`; `TestInstallerPy` and 2
`TestInstallerManifest` cases (flat installer).

## Audits (helper Step 5a)

- Dispatcher conformance: 0 violations (`.audit-dispatcher.json`).
- Loguru call sites: 3 hits, all in the canonical `security/common/content_scanner.py`, which logs
  through stdlib `logging` where `%s` is correct — audit false positive (`.audit-loguru.json`).

## Upstream findings (not patched locally)

- `systemd_installer.sh`, `launchd_installer.sh`, `systemd.service`, `launchd.plist` are CRLF in canon
  (a CRLF shell script fails under bash on Linux).
- `audit_loguru_calls.py` flags the canonical `content_scanner.py`, which uses stdlib logging.
- The snippet root `conftest.py` resets cached settings only when the type is named `Settings`; a
  domain Settings subclass needs its own reset (done here in `tests/conftest.py`).
- `migrate-brownfield.md` Step 4 still carries the pre-v3.0.0 flat phase loop beside the mirrored rule.
