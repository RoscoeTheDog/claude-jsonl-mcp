"""Hook management commands for Claude Code integration."""

import json
import shutil
import sys
from pathlib import Path
from typing import Tuple

import typer

from .install import print_step, print_success, print_error, print_warning
from ...app_settings import get_app_settings as get_settings

app = typer.Typer(
    name="hooks",
    help="Manage Claude Code heartbeat hooks"
)

# Constants
HOOK_EVENTS = [
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "Stop",
    "SubagentStart",
    "SubagentStop",
]

HOOKS_DIR = Path.home() / ".claude-jsonl-mcp" / "hooks"
SETTINGS_PATH = Path.home() / ".claude" / "settings.json"


def _get_scripts_dir() -> Path:
    """Find the heartbeat scripts directory.

    Checks multiple locations:
    1. Package install: claude_jsonl_mcp/scripts/ (frozen install)
    2. Editable/dev install: repo_root/scripts/

    Returns:
        Path to scripts directory

    Raises:
        FileNotFoundError: If scripts directory cannot be found
    """
    current_file = Path(__file__).resolve()

    # Try package-internal location first (frozen install)
    package_root = current_file.parents[2]  # infrastructure/cli/hooks.py -> claude_jsonl_mcp
    scripts_dir = package_root / "scripts"

    if scripts_dir.exists() and (scripts_dir / "heartbeat.ps1").exists():
        return scripts_dir

    # Fallback to repo root (editable/dev install)
    repo_root = current_file.parents[4]  # -> src -> repo_root
    scripts_dir = repo_root / "scripts"

    if scripts_dir.exists() and (scripts_dir / "heartbeat.ps1").exists():
        return scripts_dir

    raise FileNotFoundError(
        "Cannot find heartbeat scripts. Expected at:\n"
        f"  {package_root / 'scripts'}\n"
        f"  {repo_root / 'scripts'}"
    )


def _read_settings() -> Tuple[dict, Path]:
    """Read Claude Code settings.json.

    Returns:
        Tuple of (settings dict, settings path)
    """
    settings_path = SETTINGS_PATH

    if not settings_path.exists():
        return {}, settings_path

    try:
        with open(settings_path, 'r', encoding='utf-8') as f:
            settings = json.load(f)
        return settings, settings_path
    except (json.JSONDecodeError, OSError) as e:
        print_error(f"Failed to read settings: {e}")
        return {}, settings_path


def _write_settings(settings: dict, path: Path):
    """Write Claude Code settings.json with backup.

    Args:
        settings: Settings dictionary to write
        path: Path to settings file
    """
    # Create parent directory if needed
    path.parent.mkdir(parents=True, exist_ok=True)

    # Backup existing file
    if path.exists():
        backup_path = path.with_suffix('.json.bak')
        shutil.copy2(path, backup_path)
        print_step(f"Backed up existing settings to {backup_path.name}")

    # Write new settings
    try:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(settings, f, indent=2)
            f.write('\n')  # Add trailing newline
    except OSError as e:
        print_error(f"Failed to write settings: {e}")
        raise


def _get_hook_command(script_path: Path) -> str:
    """Generate hook command for the current platform.

    Args:
        script_path: Path to the heartbeat script

    Returns:
        Command string for the hook
    """
    if sys.platform == 'win32':
        # Use PowerShell on Windows
        ps1_script = script_path.parent / "heartbeat.ps1"
        return f'powershell.exe -ExecutionPolicy Bypass -File "{ps1_script}"'
    else:
        # Use bash on Unix-like systems
        sh_script = script_path.parent / "heartbeat.sh"
        return f'bash "{sh_script}"'


def _generate_otel_script(template_path: Path, output_path: Path):
    """Generate OTel hook script with baked-in configuration.

    Args:
        template_path: Path to script template
        output_path: Path to write generated script

    Raises:
        FileNotFoundError: If template file not found
    """
    # Load OTel configuration
    settings = get_settings()
    otel_config = settings.otel

    # Build OTel endpoint URL
    endpoint = f"http://{otel_config.receiver_host}:{otel_config.receiver_port}"
    protocol = otel_config.protocol

    # Read template
    with open(template_path, 'r', encoding='utf-8') as f:
        template_content = f.read()

    # Replace placeholders
    script_content = template_content.replace("{{OTEL_ENDPOINT}}", endpoint)
    script_content = script_content.replace("{{OTEL_PROTOCOL}}", protocol)

    # Write generated script
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(script_content)


def _is_our_hook(hook_entry: dict) -> bool:
    """Check if a hook entry belongs to our heartbeat or OTel system.

    Args:
        hook_entry: Hook entry from settings.json

    Returns:
        True if this is our hook
    """
    if not isinstance(hook_entry, dict):
        return False

    command = hook_entry.get("command", "")
    if not isinstance(command, str):
        return False

    # Check if command references our scripts (heartbeat or otel-env)
    return "claude-jsonl-mcp" in command or str(HOOKS_DIR) in command or "heartbeat" in command or "otel-env" in command


@app.command()
def install(
    force: bool = typer.Option(False, "--force", help="Overwrite existing hooks"),
    otel: bool = typer.Option(False, "--otel", help="Also install OpenTelemetry environment hook")
):
    """Install Claude Code heartbeat hooks for all event types.

    This command:
    1. Copies heartbeat scripts to ~/.claude-jsonl-mcp/hooks/
    2. Registers hooks in ~/.claude/settings.json for all 7 event types
    3. Creates backup of settings.json before modification
    4. Optionally installs OTel environment configuration hook (--otel)
    """
    hook_type = "heartbeat and OTel" if otel else "heartbeat"
    print_step(f"Installing Claude Code {hook_type} hooks...")

    try:
        # Get scripts directory
        scripts_dir = _get_scripts_dir()
        print_step(f"Found scripts at: {scripts_dir}")

        # Create hooks directory
        HOOKS_DIR.mkdir(parents=True, exist_ok=True)
        print_step(f"Created hooks directory: {HOOKS_DIR}")

        # Copy heartbeat scripts
        scripts_to_copy = ["heartbeat.ps1", "heartbeat.sh"]
        for script_name in scripts_to_copy:
            src = scripts_dir / script_name
            dst = HOOKS_DIR / script_name

            if src.exists():
                shutil.copy2(src, dst)
                print_step(f"Copied {script_name}")

                # Make .sh executable on Unix
                if script_name.endswith('.sh') and sys.platform != 'win32':
                    dst.chmod(0o755)
                    print_step(f"Made {script_name} executable")

        # Read settings
        settings, settings_path = _read_settings()

        # Ensure hooks key exists
        if "hooks" not in settings:
            settings["hooks"] = {}

        # Get hook command
        hook_script = HOOKS_DIR / ("heartbeat.ps1" if sys.platform == 'win32' else "heartbeat.sh")
        hook_command = _get_hook_command(hook_script)

        # Register hooks for each event type
        hooks_added = 0
        hooks_skipped = 0

        for event_type in HOOK_EVENTS:
            # Initialize event hooks array if needed
            if event_type not in settings["hooks"]:
                settings["hooks"][event_type] = []

            # Check if our hook already exists
            existing_hooks = settings["hooks"][event_type]
            has_our_hook = any(_is_our_hook(h) for h in existing_hooks)

            if has_our_hook and not force:
                print_warning(f"Hook already exists for {event_type} (use --force to overwrite)")
                hooks_skipped += 1
                continue

            # Remove old hook if force mode
            if has_our_hook and force:
                settings["hooks"][event_type] = [
                    h for h in existing_hooks if not _is_our_hook(h)
                ]
                print_step(f"Removed old hook for {event_type}")

            # Add new hook entry
            hook_entry = {
                "matcher": "",  # Match all
                "hooks": [
                    {
                        "command": hook_command
                    }
                ]
            }
            settings["hooks"][event_type].append(hook_entry)
            hooks_added += 1
            print_step(f"Registered hook for {event_type}")

        # Write updated settings (for heartbeat hooks)
        _write_settings(settings, settings_path)

        # Install OTel hooks if requested
        if otel:
            print_step("\nInstalling OpenTelemetry environment hook...")

            # Generate OTel scripts from templates
            otel_scripts_generated = 0
            for script_name in ["otel-env.ps1", "otel-env.sh"]:
                template_path = scripts_dir / script_name
                output_path = HOOKS_DIR / script_name

                if template_path.exists():
                    _generate_otel_script(template_path, output_path)
                    print_step(f"Generated {script_name}")
                    otel_scripts_generated += 1

                    # Make .sh executable on Unix
                    if script_name.endswith('.sh') and sys.platform != 'win32':
                        output_path.chmod(0o755)
                        print_step(f"Made {script_name} executable")

            # Re-read settings to add OTel hook
            settings, _ = _read_settings()

            # Ensure SessionStart hook array exists
            if "SessionStart" not in settings["hooks"]:
                settings["hooks"]["SessionStart"] = []

            # Get OTel hook command
            otel_script = HOOKS_DIR / ("otel-env.ps1" if sys.platform == 'win32' else "otel-env.sh")
            if sys.platform == 'win32':
                otel_command = f'powershell.exe -ExecutionPolicy Bypass -File "{otel_script}"'
            else:
                otel_command = f'bash "{otel_script}"'

            # Check if OTel hook already exists
            otel_hooks = [h for h in settings["hooks"]["SessionStart"] if _is_our_hook(h) and "otel-env" in h.get("command", "")]
            has_otel_hook = len(otel_hooks) > 0

            if has_otel_hook and not force:
                print_warning("OTel hook already exists for SessionStart (use --force to overwrite)")
            else:
                # Remove old OTel hook if force mode
                if has_otel_hook and force:
                    settings["hooks"]["SessionStart"] = [
                        h for h in settings["hooks"]["SessionStart"]
                        if not (_is_our_hook(h) and "otel-env" in h.get("command", ""))
                    ]
                    print_step("Removed old OTel hook for SessionStart")

                # Add OTel hook entry (empty matcher = match all SessionStart events)
                otel_hook_entry = {
                    "matcher": "",
                    "hooks": [
                        {
                            "command": otel_command
                        }
                    ]
                }
                settings["hooks"]["SessionStart"].append(otel_hook_entry)
                print_step("Registered OTel hook for SessionStart")

                # Write settings again with OTel hook
                _write_settings(settings, settings_path)

            print_success(f"OTel scripts generated: {otel_scripts_generated}")

        # Summary
        print_success(f"\nInstallation complete!")
        print_success(f"  Heartbeat hooks added: {hooks_added}")
        if hooks_skipped > 0:
            print_warning(f"  Heartbeat hooks skipped: {hooks_skipped}")
        if otel:
            print_success(f"  OTel hook installed: SessionStart")
        print_success(f"  Scripts installed to: {HOOKS_DIR}")

    except FileNotFoundError as e:
        print_error(str(e))
        raise typer.Exit(1)
    except Exception as e:
        print_error(f"Installation failed: {e}")
        raise typer.Exit(1)


@app.command()
def uninstall(
    remove_scripts: bool = typer.Option(False, "--remove-scripts", help="Also delete copied scripts")
):
    """Uninstall Claude Code heartbeat hooks.

    This command:
    1. Removes hook entries from ~/.claude/settings.json
    2. Optionally deletes copied scripts (use --remove-scripts)
    3. Creates backup of settings.json before modification
    """
    print_step("Uninstalling Claude Code heartbeat hooks...")

    try:
        # Read settings
        settings, settings_path = _read_settings()

        if "hooks" not in settings or not settings["hooks"]:
            print_warning("No hooks configured in settings.json")
            return

        # Remove our hooks from each event type
        hooks_removed = 0

        for event_type in HOOK_EVENTS:
            if event_type not in settings["hooks"]:
                continue

            original_hooks = settings["hooks"][event_type]
            # Keep only hooks that are NOT ours
            filtered_hooks = [h for h in original_hooks if not _is_our_hook(h)]

            removed_count = len(original_hooks) - len(filtered_hooks)
            if removed_count > 0:
                settings["hooks"][event_type] = filtered_hooks
                hooks_removed += removed_count
                print_step(f"Removed {removed_count} hook(s) from {event_type}")

            # Remove empty event arrays
            if not settings["hooks"][event_type]:
                del settings["hooks"][event_type]
                print_step(f"Removed empty {event_type} array")

        # Write updated settings if any changes were made
        if hooks_removed > 0:
            _write_settings(settings, settings_path)
            print_success(f"Removed {hooks_removed} hook(s) from settings.json")
        else:
            print_warning("No heartbeat hooks found in settings.json")

        # Optionally remove scripts (including OTel scripts)
        if remove_scripts and HOOKS_DIR.exists():
            shutil.rmtree(HOOKS_DIR)
            print_success(f"Removed scripts directory: {HOOKS_DIR}")
            print_step("  (includes heartbeat and OTel scripts)")
        elif HOOKS_DIR.exists():
            print_step(f"Scripts preserved at: {HOOKS_DIR} (use --remove-scripts to delete)")
            print_step("  (includes heartbeat and OTel scripts if installed)")

        print_success("Uninstallation complete!")

    except Exception as e:
        print_error(f"Uninstallation failed: {e}")
        raise typer.Exit(1)


@app.command()
def status():
    """Show status of Claude Code heartbeat and OTel hooks.

    Reports:
    - Which heartbeat hooks are currently installed
    - Whether OTel hook is installed
    - Whether scripts exist
    - Summary of installation status
    """
    print_step("Checking Claude Code hook status...")

    try:
        # Read settings
        settings, settings_path = _read_settings()

        if not settings_path.exists():
            print_warning(f"Settings file not found: {settings_path}")
            print_warning("Claude Code may not be configured yet")
            return

        # Check heartbeat hooks for each event type
        installed_count = 0

        print_step("\nHeartbeat Hook Status:")
        for event_type in HOOK_EVENTS:
            hooks = settings.get("hooks", {}).get(event_type, [])
            has_heartbeat_hook = any(
                _is_our_hook(h) and "heartbeat" in h.get("command", "")
                for h in hooks
            )

            status_str = "[OK] installed" if has_heartbeat_hook else "[  ] not installed"
            typer.echo(f"  {status_str:20s} {event_type}")

            if has_heartbeat_hook:
                installed_count += 1

        # Check OTel hook
        print_step("\nOTel Hook Status:")
        session_start_hooks = settings.get("hooks", {}).get("SessionStart", [])
        has_otel_hook = any(
            _is_our_hook(h) and "otel-env" in h.get("command", "")
            for h in session_start_hooks
        )
        otel_status_str = "[OK] installed" if has_otel_hook else "[  ] not installed"
        typer.echo(f"  {otel_status_str:20s} SessionStart (OTel environment)")

        # Check scripts
        print_step("\nScript Status:")
        scripts_exist = HOOKS_DIR.exists()

        if scripts_exist:
            # Heartbeat scripts
            typer.echo("  Heartbeat scripts:")
            for script_name in ["heartbeat.ps1", "heartbeat.sh"]:
                script_path = HOOKS_DIR / script_name
                exists = script_path.exists()
                status_str = "[OK] found" if exists else "[  ] missing"
                typer.echo(f"    {status_str:20s} {script_name}")

            # OTel scripts
            typer.echo("  OTel scripts:")
            for script_name in ["otel-env.ps1", "otel-env.sh"]:
                script_path = HOOKS_DIR / script_name
                exists = script_path.exists()
                status_str = "[OK] found" if exists else "[  ] missing"
                typer.echo(f"    {status_str:20s} {script_name}")
        else:
            print_warning(f"  Scripts directory not found: {HOOKS_DIR}")

        # Summary
        print_step("\nSummary:")
        typer.echo(f"  Heartbeat hooks: {installed_count} of {len(HOOK_EVENTS)}")
        typer.echo(f"  OTel hook: {'installed' if has_otel_hook else 'not installed'}")
        typer.echo(f"  Scripts location: {HOOKS_DIR}")

        if installed_count == len(HOOK_EVENTS) and scripts_exist:
            print_success("All heartbeat hooks are installed and configured!")
            if has_otel_hook:
                print_success("OTel hook is also installed!")
            else:
                print_step("Run 'claude-jsonl-mcp hooks install --otel' to add OTel hook")
        elif installed_count == 0:
            print_warning("No hooks are installed. Run 'claude-jsonl-mcp hooks install' to install.")
        else:
            print_warning(f"Partial installation detected ({installed_count}/{len(HOOK_EVENTS)} heartbeat hooks)")
            print_warning("Consider running 'claude-jsonl-mcp hooks install --force' to complete installation")

    except Exception as e:
        print_error(f"Status check failed: {e}")
        raise typer.Exit(1)


# Register on the snippet's root app (cli/__init__.py domain_command_imports).
from . import app as _root_app  # noqa: E402

_root_app.add_typer(app, name="hooks")
