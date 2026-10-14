#!/bin/bash
# [TEMPLATE:FILE id=01KR6N6ENQVKQFED0DXM7GT421]
#
# LaunchAgent installer for MCP daemon bootstrap service (macOS).
#
# Usage:
#   ./launchd_installer.sh install    # Install and start service
#   ./launchd_installer.sh uninstall  # Stop and remove service
#   ./launchd_installer.sh status     # Check service status
#   ./launchd_installer.sh logs       # Tail service logs
#
# Placeholders to customize:
#   - APP_NAME: Display name (e.g., "Graphiti")
#   - APP_NAME: Lowercase name (e.g., "graphiti")
#   - BOOTSTRAP_PATH: Path to bootstrap script
#

set -e

# =============================================================================
# Configuration - Customize these for your MCP server
# =============================================================================

APP_NAME="APP_NAME"  # TODO: Replace with your app name
APP_NAME="appname"  # TODO: Replace with lowercase app name
BOOTSTRAP_PATH=""  # TODO: Set path to bootstrap script

# Derived paths
PLIST_NAME="com.${APP_NAME}.daemon.plist"
PLIST_PATH="$HOME/Library/LaunchAgents/$PLIST_NAME"
LOG_DIR="$HOME/Library/Logs/$APP_NAME"
SUPPORT_DIR="$HOME/Library/Application Support/$APP_NAME"

# =============================================================================
# Helper functions
# =============================================================================

log_info() {
    echo "[INFO] $1"
}

log_error() {
    echo "[ERROR] $1" >&2
}

ensure_dirs() {
    mkdir -p "$LOG_DIR"
    mkdir -p "$SUPPORT_DIR"
    mkdir -p "$HOME/Library/LaunchAgents"
}

# =============================================================================
# Install
# =============================================================================

install_service() {
    log_info "Installing $APP_NAME daemon service..."

    # Validate bootstrap path
    if [ -z "$BOOTSTRAP_PATH" ]; then
        log_error "BOOTSTRAP_PATH not set. Edit this script first."
        exit 1
    fi

    if [ ! -x "$BOOTSTRAP_PATH" ]; then
        log_error "Bootstrap script not found or not executable: $BOOTSTRAP_PATH"
        exit 1
    fi

    # Create directories
    ensure_dirs

    # Generate plist
    cat > "$PLIST_PATH" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.${APP_NAME}.daemon</string>
    <key>ProgramArguments</key>
    <array>
        <string>${BOOTSTRAP_PATH}</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>WorkingDirectory</key>
    <string>${SUPPORT_DIR}</string>
    <key>StandardOutPath</key>
    <string>${LOG_DIR}/stdout.log</string>
    <key>StandardErrorPath</key>
    <string>${LOG_DIR}/stderr.log</string>
    <key>ThrottleInterval</key>
    <integer>30</integer>
    <key>ProcessType</key>
    <string>Background</string>
</dict>
</plist>
EOF

    log_info "Plist created at $PLIST_PATH"

    # Load the service
    launchctl load "$PLIST_PATH"
    log_info "Service loaded and started"

    # Show status
    show_status
}

# =============================================================================
# Uninstall
# =============================================================================

uninstall_service() {
    log_info "Uninstalling $APP_NAME daemon service..."

    # Unload if loaded
    if launchctl list | grep -q "$PLIST_NAME" 2>/dev/null; then
        launchctl unload "$PLIST_PATH" 2>/dev/null || true
        log_info "Service unloaded"
    fi

    # Remove plist
    if [ -f "$PLIST_PATH" ]; then
        rm "$PLIST_PATH"
        log_info "Plist removed"
    fi

    log_info "Service uninstalled"
    log_info "Note: Config and logs preserved in $SUPPORT_DIR and $LOG_DIR"
}

# =============================================================================
# Status
# =============================================================================

show_status() {
    log_info "Service status:"

    if launchctl list | grep -q "com.${APP_NAME}.daemon"; then
        echo "  Installed: yes"
        # Get PID if running
        pid=$(launchctl list | grep "com.${APP_NAME}.daemon" | awk '{print $1}')
        if [ "$pid" != "-" ] && [ -n "$pid" ]; then
            echo "  Running: yes (PID: $pid)"
        else
            echo "  Running: no"
        fi
    else
        echo "  Installed: no"
    fi

    echo "  Plist: $PLIST_PATH"
    echo "  Logs: $LOG_DIR"
}

# =============================================================================
# Logs
# =============================================================================

show_logs() {
    if [ -f "$LOG_DIR/stderr.log" ]; then
        tail -f "$LOG_DIR/stderr.log" "$LOG_DIR/stdout.log"
    else
        log_error "No logs found at $LOG_DIR"
        exit 1
    fi
}

# =============================================================================
# Start/Stop (via launchctl)
# =============================================================================

start_service() {
    log_info "Starting service..."
    launchctl load "$PLIST_PATH" 2>/dev/null || launchctl start "com.${APP_NAME}.daemon"
    show_status
}

stop_service() {
    log_info "Stopping service..."
    launchctl stop "com.${APP_NAME}.daemon" 2>/dev/null || true
    show_status
}

# =============================================================================
# Main
# =============================================================================

case "${1:-}" in
    install)
        install_service
        ;;
    uninstall)
        uninstall_service
        ;;
    status)
        show_status
        ;;
    logs)
        show_logs
        ;;
    start)
        start_service
        ;;
    stop)
        stop_service
        ;;
    *)
        echo "Usage: $0 {install|uninstall|status|logs|start|stop}"
        exit 1
        ;;
esac
