#!/bin/bash
# [TEMPLATE:FILE id=01KR6N6EPEKGGPTPS85SBJTYXS]
#
# Systemd user service installer for MCP daemon bootstrap (Linux).
#
# Usage:
#   ./systemd_installer.sh install    # Install and start service
#   ./systemd_installer.sh uninstall  # Stop and remove service
#   ./systemd_installer.sh status     # Check service status
#   ./systemd_installer.sh logs       # Tail service logs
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

# XDG directories
XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
XDG_STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
XDG_CACHE_HOME="${XDG_CACHE_HOME:-$HOME/.cache}"

# Derived paths
SERVICE_NAME="${APP_NAME}-daemon"
SERVICE_FILE="$XDG_CONFIG_HOME/systemd/user/${SERVICE_NAME}.service"
DATA_DIR="$XDG_DATA_HOME/$APP_NAME"
CONFIG_DIR="$XDG_CONFIG_HOME/$APP_NAME"
STATE_DIR="$XDG_STATE_HOME/$APP_NAME"
LOG_DIR="$STATE_DIR/logs"

# =============================================================================
# Helper functions
# =============================================================================

log_info() {
    echo "[INFO] $1"
}

log_warn() {
    echo "[WARN] $1" >&2
}

log_error() {
    echo "[ERROR] $1" >&2
}

ensure_dirs() {
    mkdir -p "$XDG_CONFIG_HOME/systemd/user"
    mkdir -p "$DATA_DIR"
    mkdir -p "$CONFIG_DIR"
    mkdir -p "$STATE_DIR"
    mkdir -p "$LOG_DIR"
    mkdir -p "$XDG_CACHE_HOME/$APP_NAME"
}

check_linger() {
    if [ -f "/var/lib/systemd/linger/$USER" ]; then
        return 0
    else
        return 1
    fi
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

    # Generate service file
    cat > "$SERVICE_FILE" << EOF
[Unit]
Description=${APP_NAME} Daemon Bootstrap
After=network.target

[Service]
Type=simple
ExecStart=${BOOTSTRAP_PATH}
Restart=always
RestartSec=30
Environment=PATH=/usr/local/bin:/usr/bin:/bin
WorkingDirectory=${DATA_DIR}
LimitNOFILE=1024

# Security hardening
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=${DATA_DIR} ${CONFIG_DIR} ${STATE_DIR} ${XDG_CACHE_HOME}/${APP_NAME}
PrivateTmp=true

[Install]
WantedBy=default.target
EOF

    log_info "Service file created at $SERVICE_FILE"

    # Reload systemd
    systemctl --user daemon-reload
    log_info "Systemd reloaded"

    # Enable service
    systemctl --user enable "$SERVICE_NAME"
    log_info "Service enabled"

    # Start service
    systemctl --user start "$SERVICE_NAME"
    log_info "Service started"

    # Check linger
    if ! check_linger; then
        log_warn "Linger not enabled. Service may stop when you log out."
        log_warn "Enable with: loginctl enable-linger $USER"
    fi

    # Show status
    show_status
}

# =============================================================================
# Uninstall
# =============================================================================

uninstall_service() {
    log_info "Uninstalling $APP_NAME daemon service..."

    # Stop if running
    systemctl --user stop "$SERVICE_NAME" 2>/dev/null || true
    log_info "Service stopped"

    # Disable
    systemctl --user disable "$SERVICE_NAME" 2>/dev/null || true
    log_info "Service disabled"

    # Remove service file
    if [ -f "$SERVICE_FILE" ]; then
        rm "$SERVICE_FILE"
        log_info "Service file removed"
    fi

    # Reload systemd
    systemctl --user daemon-reload
    log_info "Systemd reloaded"

    log_info "Service uninstalled"
    log_info "Note: Config and data preserved in $CONFIG_DIR and $DATA_DIR"
}

# =============================================================================
# Status
# =============================================================================

show_status() {
    log_info "Service status:"

    if systemctl --user is-enabled "$SERVICE_NAME" &>/dev/null; then
        echo "  Enabled: yes"
    else
        echo "  Enabled: no"
    fi

    if systemctl --user is-active "$SERVICE_NAME" &>/dev/null; then
        echo "  Active: yes"
        # Get PID
        pid=$(systemctl --user show "$SERVICE_NAME" --property=MainPID --value)
        echo "  PID: $pid"
    else
        echo "  Active: no"
    fi

    if check_linger; then
        echo "  Linger: enabled"
    else
        echo "  Linger: disabled (service may stop on logout)"
    fi

    echo "  Service file: $SERVICE_FILE"
    echo "  Data dir: $DATA_DIR"
    echo "  Config dir: $CONFIG_DIR"
    echo "  Logs: journalctl --user -u $SERVICE_NAME"
}

# =============================================================================
# Logs
# =============================================================================

show_logs() {
    journalctl --user -u "$SERVICE_NAME" -f
}

# =============================================================================
# Start/Stop
# =============================================================================

start_service() {
    log_info "Starting service..."
    systemctl --user start "$SERVICE_NAME"
    show_status
}

stop_service() {
    log_info "Stopping service..."
    systemctl --user stop "$SERVICE_NAME"
    show_status
}

restart_service() {
    log_info "Restarting service..."
    systemctl --user restart "$SERVICE_NAME"
    show_status
}

# =============================================================================
# Enable linger
# =============================================================================

enable_linger() {
    log_info "Enabling linger for $USER..."
    loginctl enable-linger "$USER"
    if check_linger; then
        log_info "Linger enabled successfully"
    else
        log_error "Failed to enable linger (may require sudo)"
        exit 1
    fi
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
    restart)
        restart_service
        ;;
    enable-linger)
        enable_linger
        ;;
    *)
        echo "Usage: $0 {install|uninstall|status|logs|start|stop|restart|enable-linger}"
        exit 1
        ;;
esac
