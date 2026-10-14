# [TEMPLATE:FILE id=01KR6N6EXX50R3XZH4VMMP5HME]
"""Installer package entry point — menus and CLI dispatch.

This module provides the interactive menu system and CLI argument parsing.
All actual work is delegated to submodules:
- _core.py:          Shared infrastructure (colors, paths, helpers)
- _steps.py:         Installation pipeline steps
- _service_tools.py: Service control and Server Tools submenu
- _log_viewer.py:    Log viewing and parsing

Usage:
    python -m installer              # Interactive menu
    python -m installer install      # Install with defaults
    python -m installer uninstall    # Uninstall
    python -m installer restart      # Restart service
    python -m installer test         # Run connectivity tests
    python -m installer logs         # View recent log output

IMPORTANT: This file uses ONLY Python stdlib. No third-party imports.
"""
from __future__ import annotations

import argparse
import sys

from installer._core import (
    APP_NAME,
    DEFAULT_PORT,
    INSTALLER_VERSION,
    Colors,
    detect_package_version,
)
from installer._service_tools import (
    _render_status_bar,
    _run_server_tools,
    run_edit_config as run_edit_config,
    run_restart_service,
    run_start_service,
    run_stop_service,
)
from installer._log_viewer import run_view_logs
from installer._steps import (
    run_installation,
    run_test,
    run_uninstall,
)


# ============================================================
# Interactive Menus
# ============================================================


def _interactive_install_options(editable: bool = False) -> dict:
    """Gather installation options interactively."""
    options = {"force": True, "editable": editable, "port": DEFAULT_PORT, "skip_tests": False}

    print()
    print("  " + "-" * 44)
    print("  Installation Options")
    print("  " + "-" * 44)

    # Port selection
    print()
    print(f"  Server port [{DEFAULT_PORT}]: ", end="")
    port_input = input().strip()
    if port_input:
        try:
            port = int(port_input)
            if 1024 <= port <= 65535:
                options["port"] = port
            else:
                print(f"  {Colors.YELLOW}Invalid port, using default {DEFAULT_PORT}{Colors.RESET}")
        except ValueError:
            print(f"  {Colors.YELLOW}Invalid port, using default {DEFAULT_PORT}{Colors.RESET}")

    # Skip tests option
    print()
    print("  Run connectivity tests after install? (y/n): ", end="")
    while True:
        test_input = input().strip().lower()
        if test_input in ("y", "yes"):
            break
        elif test_input in ("n", "no"):
            options["skip_tests"] = True
            break
        else:
            print(f"  {Colors.YELLOW}Please enter y or n.{Colors.RESET}")
            print("  Run connectivity tests after install? (y/n): ", end="")

    return options


def _interactive_uninstall_options() -> dict:
    """Gather uninstall options interactively."""
    options = {"remove_all": False, "remove_system": False}

    print()
    print("  " + "-" * 44)
    print("  Uninstall Options")
    print("  " + "-" * 44)

    # Remove user data
    print()
    print("  Remove user data (config, logs)? (y/n): ", end="")
    while True:
        user_input = input().strip().lower()
        if user_input in ("n", "no"):
            break
        elif user_input in ("y", "yes"):
            options["remove_all"] = True
            break
        else:
            print(f"  {Colors.YELLOW}Please enter y or n.{Colors.RESET}")
            print("  Remove user data (config, logs)? (y/n): ", end="")

    # Remove system files
    print()
    print("  Remove system files (uv, shared data)? (y/n): ", end="")
    while True:
        system_input = input().strip().lower()
        if system_input in ("n", "no"):
            break
        elif system_input in ("y", "yes"):
            options["remove_system"] = True
            break
        else:
            print(f"  {Colors.YELLOW}Please enter y or n.{Colors.RESET}")
            print("  Remove system files (uv, shared data)? (y/n): ", end="")

    # Confirmation
    print()
    print(f"  {Colors.YELLOW}This will stop and remove the service.{Colors.RESET}")
    if options["remove_all"]:
        print(f"  {Colors.YELLOW}User data will be deleted.{Colors.RESET}")
    if options["remove_system"]:
        print(f"  {Colors.YELLOW}System files will be deleted.{Colors.RESET}")
    print()
    print("  Continue with uninstall? (y/n): ", end="")
    while True:
        confirm = input().strip().lower()
        if confirm in ("n", "no"):
            return {"cancelled": True}
        elif confirm in ("y", "yes"):
            break
        else:
            print(f"  {Colors.YELLOW}Please enter y or n.{Colors.RESET}")
            print("  Continue with uninstall? (y/n): ", end="")

    return options


def interactive_menu() -> tuple:
    """Display main interactive menu and gather user choices.

    The banner names BOTH versions: the package version that an Install
    action will install (from the resolved source tree) and this setup
    tooling's own version -- so a user always knows what they are
    installing and with what installer.
    """
    print("\n" + "=" * 48)
    print(f"  {APP_NAME} Setup")
    print(f"  package:   v{detect_package_version()}  (what gets installed)")
    print(f"  installer: v{INSTALLER_VERSION}  (setup tooling)")
    print("=" * 48)
    _render_status_bar()
    print("=" * 48)
    print()
    print("  Select an action:")
    print()
    print(f"    {Colors.BOLD}1{Colors.RESET}) Install Server      (production)")
    print(f"    {Colors.BOLD}2{Colors.RESET}) Install Server      (dev/editable)")
    print(f"    {Colors.BOLD}3{Colors.RESET}) Uninstall Server")
    print(f"    {Colors.BOLD}4{Colors.RESET}) Server Tools")
    print(f"    {Colors.BOLD}5{Colors.RESET}) Quit")
    print()

    while True:
        choice = input("  Enter choice (1-5): ").strip()
        if choice == "1":
            return "install", _interactive_install_options(editable=False)
        elif choice == "2":
            return "install", _interactive_install_options(editable=True)
        elif choice == "3":
            print()
            print(f"  {Colors.YELLOW}Are you sure you want to uninstall?{Colors.RESET} (y/n): ", end="")
            confirm = input().strip().lower()
            if confirm not in ("y", "yes"):
                print("  Uninstall cancelled.")
                continue
            return "uninstall", _interactive_uninstall_options()
        elif choice == "4":
            _run_server_tools()
            return "back", {}
        elif choice == "5":
            return "quit", {}
        else:
            print(f"  {Colors.RED}Invalid choice. Please enter 1-5.{Colors.RESET}")


# ============================================================
# Main Entry Point
# ============================================================


def main() -> None:
    """Main entry point."""
    exit_code = 1
    cli_mode = False

    try:
        parser = argparse.ArgumentParser(
            description=f"{APP_NAME} Setup",
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        parser.add_argument(
            "--version",
            action="version",
            version=(
                f"{APP_NAME} installer v{INSTALLER_VERSION} "
                f"(installs package v{detect_package_version()})"
            ),
        )
        subparsers = parser.add_subparsers(dest="command", help="Command to run")

        install_parser = subparsers.add_parser("install", help=f"Install {APP_NAME}")
        install_parser.add_argument("--force", "-f", action="store_true")
        install_parser.add_argument("--editable", "-e", action="store_true",
                                    help="Install in editable/dev mode (pip install -e)")
        install_parser.add_argument("--service-tree", metavar="PATH",
                                    help="with --editable: run the service from this separate clone "
                                         "(created or reused, detached at origin's primary branch); "
                                         "move it after each promote with scripts/service_tree.py refresh")
        install_parser.add_argument("--port", "-p", type=int, default=DEFAULT_PORT)
        install_parser.add_argument("--skip-tests", action="store_true")

        uninstall_parser = subparsers.add_parser("uninstall", help=f"Uninstall {APP_NAME}")
        uninstall_parser.add_argument("--all", "-a", dest="remove_all", action="store_true")
        uninstall_parser.add_argument("--system", "-s", dest="remove_system", action="store_true")

        subparsers.add_parser("start", help="Start the daemon service")
        subparsers.add_parser("stop", help="Stop the daemon service")
        subparsers.add_parser("restart", help="Restart the daemon service")

        test_parser = subparsers.add_parser("test", help="Verify server is running")
        test_parser.add_argument("--port", "-p", type=int, default=DEFAULT_PORT)

        subparsers.add_parser("logs", help="View recent log output")

        args = parser.parse_args()
        if args.command == "install" and args.service_tree and not args.editable:
            parser.error("--service-tree needs --editable: a non-editable install copies the code "
                         "and never follows the tree")

        if args.command is None and sys.stdin.isatty():
            while True:
                command, options = interactive_menu()
                if command == "quit":
                    print("\n  Goodbye!")
                    exit_code = 0
                    break
                elif command == "install":
                    if options.get("cancelled"):
                        print("\n  Installation cancelled.")
                    else:
                        run_installation(
                            force=options.get("force", False),
                            port=options.get("port", DEFAULT_PORT),
                            skip_tests=options.get("skip_tests", False),
                            editable=options.get("editable", False),
                        )
                elif command == "uninstall":
                    if options.get("cancelled"):
                        print("\n  Uninstall cancelled.")
                    else:
                        run_uninstall(
                            remove_all=options.get("remove_all", False),
                            remove_system=options.get("remove_system", False),
                        )
                elif command == "back":
                    continue
                else:
                    continue
                # Pause so user can read output before menu redraws
                try:
                    input("\nPress Enter to return to menu...")
                except EOFError:
                    # stdin closed under us (headless/piped run) -- the
                    # menu cannot continue; leave cleanly.
                    exit_code = 0
                    break
        elif args.command == "install":
            cli_mode = True
            exit_code = run_installation(
                force=args.force, port=args.port, skip_tests=args.skip_tests,
                editable=args.editable, service_tree=args.service_tree,
            )
        elif args.command == "uninstall":
            cli_mode = True
            exit_code = run_uninstall(
                remove_all=args.remove_all, remove_system=args.remove_system,
            )
        elif args.command == "start":
            cli_mode = True
            exit_code = run_start_service()
        elif args.command == "stop":
            cli_mode = True
            exit_code = run_stop_service()
        elif args.command == "restart":
            cli_mode = True
            exit_code = run_restart_service()
        elif args.command == "test":
            cli_mode = True
            exit_code = run_test(port=args.port)
        elif args.command == "logs":
            cli_mode = True
            exit_code = run_view_logs()
        elif args.command is None:
            cli_mode = True
            exit_code = run_installation()
        else:
            parser.print_help()
            exit_code = 0

    except KeyboardInterrupt:
        print(f"\n\n{Colors.YELLOW}Operation cancelled by user{Colors.RESET}")
        exit_code = 130

    except Exception as e:
        print(f"\n{Colors.RED}Unexpected error: {e}{Colors.RESET}")
        import traceback
        traceback.print_exc()
        exit_code = 1

    finally:
        if cli_mode:
            sys.exit(exit_code)
