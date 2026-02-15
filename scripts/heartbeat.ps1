# Heartbeat hook script for Claude Code (PowerShell)
# Reads hook event JSON from stdin, extracts session info, and appends heartbeat entry to .heartbeat.jsonl
# IMPORTANT: Always exits 0 to be non-blocking

try {
    # Read all stdin as a JSON string
    $stdinContent = [System.Console]::In.ReadToEnd()

    # Parse JSON
    $hookData = $stdinContent | ConvertFrom-Json

    # Extract fields
    $sessionId = $hookData.session_id
    $eventName = $hookData.hook_event_name
    $toolName = $hookData.tool_name  # May be null/missing
    $transcriptPath = $hookData.transcript_path

    # Derive heartbeat directory from transcript_path parent directory
    $transcriptDir = Split-Path -Parent $transcriptPath
    $heartbeatPath = Join-Path $transcriptDir ".heartbeat.jsonl"

    # Ensure directory exists
    $null = New-Item -ItemType Directory -Force -Path $transcriptDir -ErrorAction SilentlyContinue

    # Get current timestamp in UTC ISO8601 format
    $timestamp = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

    # Build compact JSON line
    # tool field: if toolName exists, use it, otherwise use null
    $toolField = if ($toolName) { "`"$toolName`"" } else { "null" }
    $jsonLine = "{`"ts`":`"$timestamp`",`"ev`":`"$eventName`",`"sid`":`"$sessionId`",`"tool`":$toolField}"

    # Append to heartbeat file
    Add-Content -Path $heartbeatPath -Value $jsonLine -ErrorAction SilentlyContinue

} catch {
    # Silently swallow all errors
}

# Always exit 0 to be non-blocking
exit 0
