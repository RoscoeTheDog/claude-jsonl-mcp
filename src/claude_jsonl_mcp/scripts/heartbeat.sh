#!/usr/bin/env bash
# Heartbeat hook script for Claude Code (Bash)
# Reads hook event JSON from stdin, extracts session info, and appends heartbeat entry to .heartbeat.jsonl
# IMPORTANT: Always exits 0 to be non-blocking

# Ensure we always exit 0
trap "exit 0" EXIT

# Read stdin
stdin_content=$(cat)

# Extract fields using lightweight grep/sed patterns (no jq dependency required)
# If jq is available, use it for robust parsing; otherwise use bash string manipulation

if command -v jq >/dev/null 2>&1; then
    # jq is available - use it for robust parsing
    session_id=$(echo "$stdin_content" | jq -r '.session_id // empty' 2>/dev/null || true)
    event_name=$(echo "$stdin_content" | jq -r '.hook_event_name // empty' 2>/dev/null || true)
    tool_name=$(echo "$stdin_content" | jq -r '.tool_name // empty' 2>/dev/null || true)
    transcript_path=$(echo "$stdin_content" | jq -r '.transcript_path // empty' 2>/dev/null || true)
else
    # Fallback: lightweight JSON extraction using grep/sed
    session_id=$(echo "$stdin_content" | grep -o '"session_id"[[:space:]]*:[[:space:]]*"[^"]*"' | sed 's/.*"\([^"]*\)".*/\1/' || true)
    event_name=$(echo "$stdin_content" | grep -o '"hook_event_name"[[:space:]]*:[[:space:]]*"[^"]*"' | sed 's/.*"\([^"]*\)".*/\1/' || true)
    tool_name=$(echo "$stdin_content" | grep -o '"tool_name"[[:space:]]*:[[:space:]]*"[^"]*"' | sed 's/.*"\([^"]*\)".*/\1/' || true)
    transcript_path=$(echo "$stdin_content" | grep -o '"transcript_path"[[:space:]]*:[[:space:]]*"[^"]*"' | sed 's/.*"\([^"]*\)".*/\1/' || true)
fi

# Derive heartbeat directory from transcript_path
transcript_dir=$(dirname "$transcript_path" 2>/dev/null || true)
heartbeat_path="${transcript_dir}/.heartbeat.jsonl"

# Create directory if needed
mkdir -p "$transcript_dir" 2>/dev/null || true

# Get current timestamp in UTC ISO8601 format
timestamp=$(date -u +"%Y-%m-%dT%H:%M:%SZ" 2>/dev/null || echo "1970-01-01T00:00:00Z")

# Build compact JSON line
# tool field: if tool_name is non-empty, use it as a quoted string, otherwise use null
if [[ -n "$tool_name" ]]; then
    tool_field="\"$tool_name\""
else
    tool_field="null"
fi

json_line=$(printf '{"ts":"%s","ev":"%s","sid":"%s","tool":%s}' "$timestamp" "$event_name" "$session_id" "$tool_field")

# Append to heartbeat file (atomic for lines under PIPE_BUF)
echo "$json_line" >> "$heartbeat_path" 2>/dev/null || true

# Exit 0 is guaranteed by trap
