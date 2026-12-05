# PreToolUse guard for Write and Edit, for the orchestrator session only.
# The orchestrator dispatches, asks the owner and keeps its local card; it writes only
# .claude/state/** (gitignored). Campaigns live on GitHub Issues, not in this repository.
# Calls from a subagent (payload agent_id) are allowed. An empty agent_type is the default
# orchestrator, so a payload without one is guarded; only a named non-orchestrator agent passes.
# Protocol as in shell_guard.ps1: exit 2 refuses and the stderr text goes back to the model.
$ErrorActionPreference = 'Stop'
$allowedPrefixes = @('.claude/state/')
# Paths compare case-insensitively on Windows only; Linux and macOS file names are case-sensitive.
$comparison = if ($IsWindows) { [StringComparison]::OrdinalIgnoreCase } else { [StringComparison]::Ordinal }

try {
    $payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
} catch {
    exit 0
}
if (-not [string]::IsNullOrEmpty([string]$payload.agent_id)) { exit 0 }
$agentType = [string]$payload.agent_type
if ($agentType -ne '' -and $agentType -ne 'orchestrator') { exit 0 }

$target = [string]$payload.tool_input.file_path
if ([string]::IsNullOrWhiteSpace($target)) { exit 0 }

$root = if ($env:CLAUDE_PROJECT_DIR) { $env:CLAUDE_PROJECT_DIR } else { (Get-Location).Path }
$rootFull = [IO.Path]::GetFullPath($root).TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
if ([IO.Path]::IsPathRooted($target)) {
    $full = [IO.Path]::GetFullPath($target)
} else {
    $full = [IO.Path]::GetFullPath([IO.Path]::Combine($rootFull, $target))
}

$allowed = $false
if ($full.StartsWith($rootFull, $comparison)) {
    $rel = $full.Substring($rootFull.Length).Replace('\', '/')
    foreach ($prefix in $allowedPrefixes) {
        if ($rel.StartsWith($prefix, $comparison)) { $allowed = $true }
    }
}
if (-not $allowed) {
    [Console]::Error.WriteLine('orchestrator_guard: the orchestrator writes only .claude/state/**. Dispatch docs-writer or packet-coder for other files.')
    exit 2
}
exit 0
