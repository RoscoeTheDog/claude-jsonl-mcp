# daemon-service 8.0.0 brownfield migration log (WIP)

Recorded 2026-10-14T06:04:40Z, session c690cb85. Upstream main @ c034066.

## Owner rulings (2026-10-14)
- Config shape: KEEP top-level `server` + `otel` sections (fill the snippet's domain_root `server` slot with ServerConfig fields; add `otel` as a second domain section). Record under CLAUDE.md Deliberate Deviations.
- Env overrides: DROP (config/settings.py stays canon; README env-override section -> 'edit config.json').
- Values module: claude-jsonl-mcp / claude_jsonl_mcp / 8422 / $LOCALAPPDATA/claude-jsonl-mcp/config/config.json / SERVER_PACKAGE mcp / SERVER_MODULE server; server variant mcp/server.py.

## Done
- 73 snippets planted at mirrored paths (64 new, 9 overwritten: scripts/{bootstrap_uv,build_installer,configure_claude_code,port_discovery,test_server,uninstaller}.py, setup.bat, setup.sh, src/claude_jsonl_mcp/__main__.py).

## Collisions to resolve
- src/claude_jsonl_mcp/config.py vs config/ package (package wins -> 12 importers break until rewired)
- scripts/installer.py vs scripts/installer/ package (move local customizations into installer/domain.py; BL-001)

## Next
1. Rewire per the matrix below (<=5 callers: update imports; 6+: re-export shim; 0: delete). MISSING names = domain extras to carry: paths.get_claude_projects_dir/_SYSTEM_ACCOUNTS/..., config ConfigWatcher/ResilientConfigLoader/mutate_config/load_config/init_config/find_available_port/generate_default_config/DEFAULT_PORT, health.get_daemon_status, windows_service.ClaudeJsonlMcpService, session_detector._get_linux_sessions_fallback.
2. server.py (2383L) -> domain tools module imported at mcp/server.py ANCHOR domain_tool_imports; lifespan domain startup -> lifespan_startup region.
3. cli/{config,daemon,hooks,install,setup}.py = domain commands registered onto infrastructure/cli app.
4. Step 6 deps; audits (audit_loguru_calls, audit_dispatcher_conformance); py_compile + ruff F + run_pytest once; check_upstream --language python.
5. Manifest daemon-service entry, plant_pointers (backport question), adoption profile, conflict report, PR.

## Legacy import graph
```
claude_jsonl_mcp  [5]: ~/cli/__init__.py, ~/server.py, tests/test_config.py, tests/test_paths.py, tests/test_server_main.py
claude_jsonl_mcp.__main__  [0]: 
claude_jsonl_mcp.__version__  [4]: ~/__init__.py, ~/cli/__init__.py, ~/server.py, tests/test_server_main.py
claude_jsonl_mcp.activity_tracker  [2]: ~/server.py, tests/test_e2e_liveness.py
claude_jsonl_mcp.cli  [1]: tests/test_cli.py
claude_jsonl_mcp.cli.bootstrap  [1]: ~/cli/__init__.py
claude_jsonl_mcp.cli.config  [2]: ~/cli/__init__.py, tests/test_cli.py
claude_jsonl_mcp.cli.daemon  [2]: ~/cli/__init__.py, tests/test_cli.py
claude_jsonl_mcp.cli.hooks  [1]: ~/cli/__init__.py
claude_jsonl_mcp.cli.install  [5]: ~/cli/__init__.py, ~/cli/bootstrap.py, ~/cli/hooks.py, ~/cli/setup.py, tests/test_cli.py
claude_jsonl_mcp.cli.setup  [2]: ~/cli/__init__.py, ~/cli/config.py
claude_jsonl_mcp.config  [12]: ~/cli/config.py, ~/cli/daemon.py, ~/cli/hooks.py, ~/cli/install.py, ~/cli/setup.py, ~/daemon/bootstrap.py, ~/daemon/dispatcher.py, ~/daemon/health.py, ~/server.py, tests/test_cli.py, tests/test_config.py, tests/test_dispatcher.py
claude_jsonl_mcp.daemon  [2]: tests/test_dispatcher.py, tests/test_session_detector.py
claude_jsonl_mcp.daemon.bootstrap  [1]: ~/daemon/__init__.py
claude_jsonl_mcp.daemon.dispatcher  [3]: ~/daemon/__init__.py, ~/daemon/windows_service.py, tests/test_dispatcher.py
claude_jsonl_mcp.daemon.health  [3]: ~/cli/daemon.py, tests/test_cli.py, tests/test_health.py
claude_jsonl_mcp.daemon.installer  [4]: ~/cli/bootstrap.py, ~/cli/install.py, ~/daemon/__init__.py, tests/test_installer.py
claude_jsonl_mcp.daemon.session_detector  [4]: ~/cli/bootstrap.py, ~/daemon/__init__.py, ~/daemon/bootstrap.py, tests/test_session_detector.py
claude_jsonl_mcp.daemon.windows_service  [2]: ~/daemon/__init__.py, ~/daemon/installer.py
claude_jsonl_mcp.heartbeat  [1]: ~/activity_tracker.py
claude_jsonl_mcp.logging_setup  [2]: ~/server.py, tests/test_logging_setup.py
claude_jsonl_mcp.otel_receiver  [2]: ~/server.py, tests/test_e2e_liveness.py
claude_jsonl_mcp.pagination  [3]: ~/server.py, tests/test_pagination.py, tests/test_v040_text_tier.py
claude_jsonl_mcp.paths  [11]: ~/cli/config.py, ~/cli/daemon.py, ~/cli/install.py, ~/cli/setup.py, ~/config.py, ~/daemon/bootstrap.py, ~/daemon/dispatcher.py, ~/daemon/health.py, ~/server.py, tests/test_cli.py, tests/test_paths.py
claude_jsonl_mcp.scripts  [0]: 
claude_jsonl_mcp.server  [6]: ~/server_entry.py, tests/test_comprehension_tools.py, tests/test_get_last_tool_call.py, tests/test_paths.py, tests/test_server_main.py, tests/test_v040_text_tier.py
claude_jsonl_mcp.server_entry  [0]: 
claude_jsonl_mcp.session_monitor  [1]: ~/server.py
claude_jsonl_mcp.session_reader  [6]: ~/activity_tracker.py, ~/server.py, ~/session_monitor.py, tests/test_comprehension_tools.py, tests/test_e2e_liveness.py, tests/test_v040_text_tier.py
```

## Legacy names imported vs snippet API
```
### paths -> infrastructure/paths   legacy=32 snippet=27
   MISSING APP_NAME                         <- tests/test_paths.py, ~/cli/setup.py, ~/daemon/dispatcher.py
   MISSING _SYSTEM_ACCOUNTS                 <- tests/test_paths.py
   MISSING _get_active_session_username     <- tests/test_paths.py
   OK  _get_platform                    <- tests/test_paths.py
   OK  _get_user_profile_path           <- ~/daemon/dispatcher.py
   MISSING _resolve_current_user_profile    <- tests/test_paths.py
   OK  ensure_logs_dir                  <- ~/server.py
   MISSING get_claude_projects_dir          <- tests/test_paths.py, ~/server.py
   OK  get_config_dir                   <- tests/test_paths.py, ~/cli/install.py, ~/cli/setup.py
   OK  get_config_file_path             <- tests/test_paths.py, ~/cli/config.py, ~/cli/install.py, ~/cli/setup.py, ~/config.py, ~/daemon/health.py
   OK  get_data_dir                     <- tests/test_paths.py, ~/cli/daemon.py, ~/cli/setup.py, ~/daemon/health.py, ~/server.py
   OK  get_install_dir                  <- tests/test_paths.py
   OK  get_logs_dir                     <- tests/test_paths.py, ~/cli/daemon.py, ~/cli/install.py, ~/cli/setup.py, ~/daemon/bootstrap.py, ~/daemon/health.py
   OK  get_shared_dir                   <- tests/test_paths.py
   OK  get_shared_python_dir            <- tests/test_paths.py
   OK  get_shared_uv_dir                <- tests/test_paths.py
   OK  get_user_config_file_path        <- tests/test_paths.py, ~/config.py, ~/daemon/dispatcher.py
   OK  get_user_dir                     <- tests/test_paths.py
   OK  get_user_logs_dir                <- tests/test_paths.py, ~/daemon/dispatcher.py
   OK  get_venv_dir                     <- tests/test_paths.py
### logging_setup -> observability/logging_setup   legacy=18 snippet=30
   OK  drain_logs                       <- ~/server.py
   OK  get_logger                       <- tests/test_logging_setup.py
   OK  setup_logging                    <- tests/test_logging_setup.py, ~/server.py
### server_entry -> infrastructure/server_entry   legacy=4 snippet=44
### config -> config/settings   legacy=15 snippet=19
   MISSING ConfigWatcher                    <- tests/test_config.py, ~/daemon/bootstrap.py
   MISSING DEFAULT_PORT                     <- tests/test_config.py, ~/cli/setup.py
   OK  DaemonConfig                     <- tests/test_config.py, ~/cli/config.py, ~/cli/install.py, ~/cli/setup.py
   MISSING ResilientConfigLoader            <- tests/test_config.py, ~/daemon/bootstrap.py
   OK  ServerConfig                     <- tests/test_config.py
   OK  Settings                         <- tests/test_config.py, tests/test_dispatcher.py, ~/cli/config.py, ~/cli/install.py, ~/cli/setup.py, ~/daemon/bootstrap.py, ~/daemon/dispatcher.py, ~/server.py
   MISSING find_available_port              <- tests/test_config.py, ~/cli/setup.py
   MISSING generate_default_config          <- tests/test_config.py
   OK  get_settings                     <- tests/test_config.py, ~/cli/hooks.py
   MISSING init_config                      <- tests/test_config.py
   MISSING load_config                      <- tests/test_config.py, ~/daemon/health.py
   MISSING mutate_config                    <- tests/test_config.py, ~/cli/daemon.py
### cli -> infrastructure/cli/__init__   legacy=3 snippet=14
   OK  app                              <- tests/test_cli.py
### cli.bootstrap -> infrastructure/cli/bootstrap   legacy=8 snippet=6
   MISSING app                              <- ~/cli/__init__.py
### daemon.bootstrap -> lifecycle/bootstrap_daemon   legacy=2 snippet=10
   OK  BootstrapDaemon                  <- ~/daemon/__init__.py
### daemon.dispatcher -> lifecycle/dispatcher   legacy=11 snippet=12
   OK  MultiUserDispatcher              <- ~/daemon/__init__.py, ~/daemon/windows_service.py
### daemon.health -> observability/health   legacy=3 snippet=8
   OK  _is_port_listening               <- tests/test_health.py
   OK  check_health                     <- tests/test_health.py, ~/cli/daemon.py
   MISSING get_daemon_status                <- tests/test_health.py
### daemon.installer -> install/installer   legacy=5 snippet=6
   OK  InstallerBase                    <- tests/test_installer.py, ~/daemon/__init__.py
   OK  LaunchdInstaller                 <- tests/test_installer.py
   OK  SystemdInstaller                 <- tests/test_installer.py
   OK  WindowsServiceInstaller          <- tests/test_installer.py
   OK  get_installer                    <- tests/test_installer.py, ~/cli/bootstrap.py, ~/cli/install.py, ~/daemon/__init__.py
### daemon.session_detector -> lifecycle/session_detector   legacy=8 snippet=5
   OK  _get_linux_sessions              <- tests/test_session_detector.py
   MISSING _get_linux_sessions_fallback     <- tests/test_session_detector.py
   OK  _get_macos_sessions              <- tests/test_session_detector.py
   OK  _get_windows_sessions            <- tests/test_session_detector.py
   OK  get_active_sessions              <- ~/daemon/__init__.py
   OK  is_user_session_active           <- ~/cli/bootstrap.py, ~/daemon/__init__.py, ~/daemon/bootstrap.py
### daemon.windows_service -> lifecycle/windows_service   legacy=7 snippet=10
   MISSING ClaudeJsonlMcpService            <- ~/daemon/__init__.py
   OK  install_service                  <- ~/daemon/__init__.py, ~/daemon/installer.py
   OK  start_service                    <- ~/daemon/__init__.py
   OK  stop_service                     <- ~/daemon/__init__.py
   OK  uninstall_service                <- ~/daemon/__init__.py, ~/daemon/installer.py
```
