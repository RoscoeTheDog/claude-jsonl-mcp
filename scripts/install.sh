#!/bin/bash
# ============================================
#   Claude JSONL MCP Installer (macOS/Linux)
# ============================================
# Placeholders: [APP_NAME], [APPNAME], [appname], [PACKAGE_NAME], [PORT]
#
# This script:
#   1. Checks Python installation
#   2. Locates the project source (relative to scripts/ or user-specified)
#   3. Installs uv package manager (10-100x faster than pip)
#   4. Creates virtual environment
#   5. Installs package from local source via uv (fallback to pip)
#   6. Generates default config
#   7. Installs launchd/systemd service
#   8. Starts daemon
#   9. Prints status and usage
#
# Options:
#   --system    Install to system-wide location (requires sudo)
#   --no-uv     Skip uv installation, use pip only
#   --force     Force reinstall even if already installed
#   --source    Specify custom path to project root

set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

APPNAME="claude-jsonl-mcp"
APP_NAME="Claude JSONL MCP"
PACKAGE_NAME="claude_jsonl_mcp"
DEFAULT_PORT=8422

# Parse arguments
SYSTEM_WIDE=0
NO_UV=0
FORCE=0
CUSTOM_SOURCE=""

while [[ $# -gt 0 ]]; do
    case $1 in
        --system)
            SYSTEM_WIDE=1
            shift
            ;;
        --no-uv)
            NO_UV=1
            shift
            ;;
        --force)
            FORCE=1
            shift
            ;;
        --source)
            CUSTOM_SOURCE="$2"
            shift 2
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 [--system] [--no-uv] [--force] [--source PATH]"
            exit 1
            ;;
    esac
done

echo "============================================"
echo "  ${APP_NAME} Installer"
echo "============================================"
echo ""

# ============================================
# Detect Platform
# ============================================
detect_platform() {
    if [[ "$OSTYPE" == "darwin"* ]]; then
        echo "macos"
    elif [[ "$OSTYPE" == "linux-gnu"* ]]; then
        echo "linux"
    else
        echo "unknown"
    fi
}

PLATFORM=$(detect_platform)
echo -e "${GREEN}[OK]${NC} Platform: ${PLATFORM}"
echo ""

# ============================================
# Locate Project Source
# ============================================
# The installer expects to be run from {project_root}/scripts/
# It will look for pyproject.toml in the parent directory

echo "Locating project source..."

# Get the directory where this script is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [[ -n "$CUSTOM_SOURCE" ]]; then
    # User specified custom path
    if [[ -f "${CUSTOM_SOURCE}/pyproject.toml" ]]; then
        SOURCE_PATH="$CUSTOM_SOURCE"
        echo -e "${GREEN}[OK]${NC} Using custom source: ${SOURCE_PATH}"
    else
        echo -e "${RED}[ERROR]${NC} pyproject.toml not found at: ${CUSTOM_SOURCE}"
        echo "Please ensure the path points to a valid Python project root."
        exit 1
    fi
elif [[ -f "${PROJECT_ROOT}/pyproject.toml" ]]; then
    # Found in expected location
    SOURCE_PATH="$PROJECT_ROOT"
    echo -e "${GREEN}[OK]${NC} Found project at: ${SOURCE_PATH}"
else
    # Not found - prompt user
    echo -e "${YELLOW}[!]${NC} Could not find pyproject.toml in ${PROJECT_ROOT}"
    echo ""
    echo "This installer expects to be located in {project_root}/scripts/"
    echo ""
    echo "Options:"
    echo "  1. Enter custom path to project root"
    echo "  2. Exit and move installer to correct location"
    echo ""
    echo -n "Enter project root path (or press Enter to exit): "
    read -r CUSTOM_PATH

    if [[ -z "$CUSTOM_PATH" ]]; then
        echo ""
        echo "Installation cancelled."
        exit 1
    fi

    # Validate custom path
    if [[ -f "${CUSTOM_PATH}/pyproject.toml" ]]; then
        SOURCE_PATH="$CUSTOM_PATH"
        echo -e "${GREEN}[OK]${NC} Found project at: ${SOURCE_PATH}"
    else
        echo -e "${RED}[ERROR]${NC} pyproject.toml not found at: ${CUSTOM_PATH}"
        echo "Please ensure the path points to a valid Python project root."
        exit 1
    fi
fi
echo ""

# ============================================
# Check Python Installation
# ============================================
echo "Checking Python installation..."

if ! command -v python3 &> /dev/null; then
    echo -e "${RED}[ERROR]${NC} Python 3 not found"
    echo ""
    if [[ "$PLATFORM" == "macos" ]]; then
        echo "Install Python via Homebrew:"
        echo "  brew install python@3.12"
    else
        echo "Install Python via package manager:"
        echo "  Ubuntu/Debian: sudo apt install python3 python3-pip python3-venv"
        echo "  Fedora: sudo dnf install python3 python3-pip"
        echo "  Arch: sudo pacman -S python python-pip"
    fi
    exit 1
fi

PYTHON_VERSION=$(python3 --version 2>&1)
echo -e "${GREEN}[OK]${NC} ${PYTHON_VERSION}"
echo ""

# ============================================
# Set Installation Directories
# ============================================
if [[ "$SYSTEM_WIDE" == "1" ]]; then
    # System-wide installation
    if [[ "$PLATFORM" == "macos" ]]; then
        SHARED_DIR="/Library/Application Support/${APP_NAME}"
        UV_DIR="${SHARED_DIR}/uv"
    else
        SHARED_DIR="/opt/${APPNAME}"
        UV_DIR="${SHARED_DIR}/uv"
    fi

    # Check for root/sudo
    if [[ $EUID -ne 0 ]]; then
        echo -e "${YELLOW}[!]${NC} System-wide installation requires sudo"
        echo "Re-running with sudo..."
        exec sudo "$0" "$@"
    fi
fi

if [[ "$PLATFORM" == "macos" ]]; then
    CONFIG_DIR="$HOME/Library/Application Support/${APP_NAME}"
    LOGS_DIR="$HOME/Library/Logs/${APP_NAME}"
    DATA_DIR="$HOME/Library/Application Support/${APP_NAME}/data"
    VENV_DIR="$HOME/.local/share/${APPNAME}/venv"
    UV_USER_DIR="$HOME/.local/share/${APPNAME}/uv"
else
    # Linux - XDG directories
    CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/${APPNAME}"
    LOGS_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/${APPNAME}/logs"
    DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/${APPNAME}"
    VENV_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/${APPNAME}/venv"
    UV_USER_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/${APPNAME}/uv"
fi

echo "Installation directories:"
echo "  Config: ${CONFIG_DIR}"
echo "  Logs:   ${LOGS_DIR}"
echo "  Data:   ${DATA_DIR}"
echo "  Venv:   ${VENV_DIR}"
echo ""

# Create directories
mkdir -p "${CONFIG_DIR}"
mkdir -p "${LOGS_DIR}"
mkdir -p "${DATA_DIR}"

# ============================================
# Install uv Package Manager
# ============================================
install_uv() {
    local uv_target="${1:-$UV_USER_DIR}"

    echo "Installing uv package manager..."

    # Determine architecture
    local arch
    case "$(uname -m)" in
        x86_64)
            if [[ "$PLATFORM" == "macos" ]]; then
                arch="uv-x86_64-apple-darwin"
            else
                arch="uv-x86_64-unknown-linux-gnu"
            fi
            ;;
        arm64|aarch64)
            if [[ "$PLATFORM" == "macos" ]]; then
                arch="uv-aarch64-apple-darwin"
            else
                arch="uv-aarch64-unknown-linux-gnu"
            fi
            ;;
        *)
            echo -e "${YELLOW}[!]${NC} Unsupported architecture: $(uname -m)"
            return 1
            ;;
    esac

    local url="https://github.com/astral-sh/uv/releases/latest/download/${arch}.tar.gz"

    mkdir -p "$uv_target"

    echo "  Downloading from: ${url}"
    if command -v curl &> /dev/null; then
        curl -fsSL "$url" | tar -xz -C "$uv_target" --strip-components=1
    elif command -v wget &> /dev/null; then
        wget -qO- "$url" | tar -xz -C "$uv_target" --strip-components=1
    else
        echo -e "${RED}[ERROR]${NC} Neither curl nor wget found"
        return 1
    fi

    chmod +x "${uv_target}/uv"
    echo -e "${GREEN}[OK]${NC} uv installed to ${uv_target}/uv"
}

UV_EXE=""

if [[ "$NO_UV" != "1" ]]; then
    echo "Checking uv package manager..."

    # Check system-wide location first
    if [[ "$SYSTEM_WIDE" == "1" ]] && [[ -x "${UV_DIR}/uv" ]]; then
        UV_EXE="${UV_DIR}/uv"
        echo -e "${GREEN}[OK]${NC} Using system uv: ${UV_EXE}"
    # Check user location
    elif [[ -x "${UV_USER_DIR}/uv" ]]; then
        UV_EXE="${UV_USER_DIR}/uv"
        echo -e "${GREEN}[OK]${NC} Using user uv: ${UV_EXE}"
    # Check PATH
    elif command -v uv &> /dev/null; then
        UV_EXE=$(command -v uv)
        echo -e "${GREEN}[OK]${NC} Using uv from PATH: ${UV_EXE}"
    # Check cargo install location
    elif [[ -x "$HOME/.cargo/bin/uv" ]]; then
        UV_EXE="$HOME/.cargo/bin/uv"
        echo -e "${GREEN}[OK]${NC} Using cargo uv: ${UV_EXE}"
    else
        # Install uv
        if [[ "$SYSTEM_WIDE" == "1" ]]; then
            install_uv "$UV_DIR" && UV_EXE="${UV_DIR}/uv"
        else
            install_uv "$UV_USER_DIR" && UV_EXE="${UV_USER_DIR}/uv"
        fi
    fi
    echo ""
fi

# ============================================
# Create Virtual Environment
# ============================================
echo "Setting up virtual environment..."

if [[ -d "${VENV_DIR}" ]] && [[ "$FORCE" != "1" ]]; then
    echo -e "${YELLOW}[!]${NC} Existing venv found, upgrading..."
else
    if [[ -n "$UV_EXE" ]]; then
        echo "Creating venv with uv..."
        "$UV_EXE" venv "${VENV_DIR}" --quiet
    else
        echo "Creating venv with Python..."
        python3 -m venv "${VENV_DIR}"
    fi
    echo -e "${GREEN}[OK]${NC} Virtual environment created"
fi

# Get venv Python path
VENV_PYTHON="${VENV_DIR}/bin/python"
echo ""

# ============================================
# Install Package from Local Source
# ============================================
echo "Installing ${APP_NAME} from local source..."
echo "  Source: ${SOURCE_PATH}"

if [[ -n "$UV_EXE" ]]; then
    # Install with uv (10-100x faster) in editable mode
    "$UV_EXE" pip install -e "${SOURCE_PATH}" --quiet --python "${VENV_PYTHON}"
    install_status=$?
    if [[ $install_status -ne 0 ]]; then
        echo -e "${YELLOW}[!]${NC} uv install failed, trying pip..."
        "${VENV_PYTHON}" -m pip install --upgrade pip --quiet
        "${VENV_PYTHON}" -m pip install -e "${SOURCE_PATH}" --quiet
    fi
else
    # Fallback to pip in editable mode
    "${VENV_PYTHON}" -m pip install --upgrade pip --quiet
    "${VENV_PYTHON}" -m pip install -e "${SOURCE_PATH}" --quiet
fi

if [[ $? -ne 0 ]]; then
    echo -e "${RED}[ERROR]${NC} Failed to install ${PACKAGE_NAME} from ${SOURCE_PATH}"
    echo ""
    echo "Please ensure:"
    echo "  - pyproject.toml exists and is valid"
    echo "  - The project has a valid src/ layout"
    exit 1
fi

echo -e "${GREEN}[OK]${NC} Package installed (editable mode)"
echo ""

# ============================================
# Generate Configuration
# ============================================
echo "Generating configuration..."

CONFIG_FILE="${CONFIG_DIR}/config.json"
if [[ -f "${CONFIG_FILE}" ]] && [[ "$FORCE" != "1" ]]; then
    echo -e "${GREEN}[OK]${NC} Configuration already exists"
else
    "${VENV_PYTHON}" -m ${PACKAGE_NAME} config init --no-interactive || echo -e "${YELLOW}[!]${NC} Config init failed, using defaults"
    echo -e "${GREEN}[OK]${NC} Configuration created"
fi
echo ""

# ============================================
# Install Service (Platform-Specific)
# ============================================
echo "Installing service..."

if [[ "$PLATFORM" == "macos" ]]; then
    # macOS - launchd LaunchAgent
    PLIST_DIR="$HOME/Library/LaunchAgents"
    PLIST_FILE="${PLIST_DIR}/com.${APPNAME}.daemon.plist"

    mkdir -p "${PLIST_DIR}"

    cat > "${PLIST_FILE}" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.${APPNAME}.daemon</string>
    <key>ProgramArguments</key>
    <array>
        <string>${VENV_DIR}/bin/python</string>
        <string>-m</string>
        <string>${PACKAGE_NAME}.daemon.bootstrap</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>${LOGS_DIR}/stdout.log</string>
    <key>StandardErrorPath</key>
    <string>${LOGS_DIR}/stderr.log</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>${VENV_DIR}/bin:/usr/local/bin:/usr/bin:/bin</string>
    </dict>
</dict>
</plist>
EOF

    echo -e "${GREEN}[OK]${NC} LaunchAgent plist created: ${PLIST_FILE}"

else
    # Linux - systemd user service
    SYSTEMD_DIR="$HOME/.config/systemd/user"
    SERVICE_FILE="${SYSTEMD_DIR}/${APPNAME}-daemon.service"

    mkdir -p "${SYSTEMD_DIR}"

    cat > "${SERVICE_FILE}" << EOF
[Unit]
Description=${APP_NAME} Daemon Bootstrap
After=network.target

[Service]
Type=simple
ExecStart=${VENV_DIR}/bin/python -m ${PACKAGE_NAME}.daemon.bootstrap
Restart=always
RestartSec=30
Environment="PATH=${VENV_DIR}/bin:/usr/local/bin:/usr/bin:/bin"

[Install]
WantedBy=default.target
EOF

    echo -e "${GREEN}[OK]${NC} systemd service created: ${SERVICE_FILE}"

    # Reload systemd
    systemctl --user daemon-reload

    # Enable service
    systemctl --user enable ${APPNAME}-daemon

    # Check linger (for persistence after logout)
    if [[ ! -f "/var/lib/systemd/linger/${USER}" ]]; then
        echo -e "${YELLOW}[!]${NC} Linger not enabled. Service may stop after logout."
        echo "    Enable with: loginctl enable-linger ${USER}"
    fi
fi
echo ""

# ============================================
# Start Service
# ============================================
echo "Starting service..."

if [[ "$PLATFORM" == "macos" ]]; then
    launchctl load "${PLIST_FILE}" 2>/dev/null || true
    echo -e "${GREEN}[OK]${NC} LaunchAgent loaded"
else
    systemctl --user start ${APPNAME}-daemon
    echo -e "${GREEN}[OK]${NC} systemd service started"
fi
echo ""

# ============================================
# Enable Daemon
# ============================================
echo "Enabling MCP daemon..."

"${VENV_PYTHON}" -m ${PACKAGE_NAME} daemon start || echo -e "${YELLOW}[!]${NC} Daemon enable failed"
echo -e "${GREEN}[OK]${NC} Daemon enabled"
echo ""

# ============================================
# Configure Claude Code CLI
# ============================================
echo "Configuring Claude Code CLI..."

"${VENV_PYTHON}" "${SOURCE_PATH}/scripts/configure_claude_code.py" --venv "${VENV_DIR}"
if [[ $? -eq 0 ]]; then
    echo -e "${GREEN}[OK]${NC} Claude Code CLI configured"
else
    echo -e "${YELLOW}[!]${NC} Claude Code CLI configuration failed"
    echo "    Run manually: python scripts/configure_claude_code.py --venv ${VENV_DIR}"
fi
echo ""

# ============================================
# Installation Complete
# ============================================
echo "============================================"
echo "  Installation Complete!"
echo "============================================"
echo ""
echo "Locations:"
echo "  Source: ${SOURCE_PATH} (editable install)"
echo "  Config: ${CONFIG_FILE}"
echo "  Logs:   ${LOGS_DIR}"
echo "  Venv:   ${VENV_DIR}"
if [[ -n "$UV_EXE" ]]; then
    echo "  uv:     ${UV_EXE}"
fi
echo ""
echo "Commands:"
echo "  ${APPNAME} daemon status    - Check status"
echo "  ${APPNAME} daemon logs -f   - View logs"
echo "  ${APPNAME} daemon stop      - Stop daemon"
echo "  ${APPNAME} daemon start     - Start daemon"
echo ""
echo "Claude Code CLI:"
echo "  MCP server has been configured in ~/.claude.json"
echo "  Restart Claude Code to activate."
echo ""
echo "Manual configuration (if needed):"
echo "  python scripts/configure_claude_code.py --show    - Show config"
echo "  python scripts/configure_claude_code.py --remove  - Remove config"
echo ""
