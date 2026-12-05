# Behaviour tests for the three session hooks, and for each hook command in
# .claude/settings.json run under sh: with the real root and a refusing payload, with
# pwsh missing from PATH, and with the hook file missing. Prints one status line; exits 0 on pass.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$hooks = Join-Path $root '.claude/hooks'
$failures = [System.Collections.Generic.List[string]]::new()
$cases = 0

function Invoke-Hook([string]$Name, [object]$Payload, [string]$ProjectDir) {
    $env:CLAUDE_PROJECT_DIR = $ProjectDir
    $json = $Payload | ConvertTo-Json -Compress -Depth 6
    $out = $json | pwsh -NoProfile -File (Join-Path $hooks $Name) 2>&1
    return [pscustomobject]@{ Code = $LASTEXITCODE; Text = ($out | Out-String) }
}

function Assert-Case([string]$Label, [bool]$Ok) {
    $script:cases++
    if (-not $Ok) { $script:failures.Add($Label) }
}

function Shell-Payload([string]$Command) {
    return @{ tool_name = 'PowerShell'; tool_input = @{ command = $Command } }
}

# agent_type and agent_id are left out of the payload when empty.
function Write-Payload([string]$Path, [string]$AgentType, [string]$AgentId) {
    $payload = @{ tool_name = 'Write'; tool_input = @{ file_path = $Path } }
    if ($AgentType) { $payload['agent_type'] = $AgentType }
    if ($AgentId) { $payload['agent_id'] = $AgentId }
    return $payload
}

# shell_guard: refused cases exit 2, allowed cases exit 0.
$shellCases = @(
    @{ Command = 'Get-Content x.txt'; Code = 2 },
    @{ Command = 'cat docs/x.md | head -n 5'; Code = 2 },
    @{ Command = 'git status'; Code = 0 },
    @{ Command = 'git log | Select-String fix'; Code = 0 },
    @{ Command = 'python -m unittest'; Code = 2 },
    @{ Command = 'py -3 -m pytest'; Code = 2 },
    @{ Command = 'pytest'; Code = 2 },
    @{ Command = 'git stash'; Code = 2 },
    @{ Command = 'git -C C:/repo stash'; Code = 2 },
    @{ Command = 'git --no-pager stash list'; Code = 2 },
    @{ Command = 'git push --force origin feature'; Code = 2 },
    @{ Command = 'git push --force-with-lease origin x'; Code = 2 },
    @{ Command = 'git push origin +feature'; Code = 2 },
    @{ Command = 'git push origin :feature'; Code = 2 },
    @{ Command = 'git push --delete origin feature'; Code = 2 },
    @{ Command = 'git push origin main'; Code = 2 },
    @{ Command = 'git push origin HEAD:main'; Code = 2 },
    @{ Command = 'git push origin feature'; Code = 0 },
    @{ Command = 'git worktree prune'; Code = 2 },
    @{ Command = 'docker volume prune -f'; Code = 2 },
    @{ Command = 'docker system prune -af'; Code = 2 },
    @{ Command = 'type x.md'; Code = 2 },
    @{ Command = 'tail -n 5 x.md'; Code = 2 },
    @{ Command = 'gh repo delete owner/x --yes'; Code = 2 },
    @{ Command = 'gh secret set TOKEN'; Code = 2 },
    @{ Command = 'gh api -X PUT repos/owner/x/branches'; Code = 2 },
    @{ Command = 'gh api repos/x/y --method=DELETE'; Code = 2 },
    @{ Command = 'gh api repos/x/y -XDELETE'; Code = 2 },
    @{ Command = 'gh pr merge 1 --admin'; Code = 2 },
    @{ Command = 'gh api repos/owner/x'; Code = 0 },
    @{ Command = 'git commit -m "docs: ban git stash"'; Code = 0 },
    @{ Command = 'bash -c "git stash"'; Code = 2 },
    @{ Command = 'git stash # guard-ok'; Code = 2 },
    @{ Command = 'Get-Content x.txt # guard-ok'; Code = 0 }
)
foreach ($case in $shellCases) {
    $result = Invoke-Hook 'shell_guard.ps1' (Shell-Payload $case.Command) $root
    Assert-Case "shell_guard: '$($case.Command)' expected $($case.Code) got $($result.Code)" ($result.Code -eq $case.Code)
}

# orchestrator_guard: the orchestrator writes only .claude/state. An empty agent_type is the
# orchestrator. Case folding follows the platform, so the upper-case path is tested per platform.
$guardCases = @(
    @{ Payload = (Write-Payload 'tools/x.ps1' 'orchestrator' $null); Code = 2; Label = 'orchestrator write to tools/x.ps1' },
    @{ Payload = (Write-Payload 'tools/x.ps1' $null $null); Code = 2; Label = 'write with no agent_type' },
    @{ Payload = (Write-Payload '.claude/state/active-campaign' 'orchestrator' $null); Code = 0; Label = 'orchestrator write to .claude/state' },
    @{ Payload = (Write-Payload '.claude/state/../../tools/x.ps1' 'orchestrator' $null); Code = 2; Label = 'traversal out of .claude/state' },
    @{ Payload = (Write-Payload 'C:\Windows\x.txt' 'orchestrator' $null); Code = 2; Label = 'absolute path outside the root' },
    @{ Payload = (Write-Payload 'tools/x.ps1' 'packet-coder' $null); Code = 0; Label = 'non-orchestrator write' },
    @{ Payload = (Write-Payload 'tools/x.ps1' 'orchestrator' 'sub-1'); Code = 0; Label = 'subagent write' },
    @{ Payload = (Write-Payload '.CLAUDE/STATE/active-campaign' 'orchestrator' $null); Code = $(if ($IsWindows) { 0 } else { 2 }); Label = 'case of the state folder name (per platform)' }
)
foreach ($case in $guardCases) {
    $result = Invoke-Hook 'orchestrator_guard.ps1' $case.Payload $root
    Assert-Case "orchestrator_guard: $($case.Label) expected $($case.Code) got $($result.Code)" ($result.Code -eq $case.Code)
}

# resume_card: the first 40 lines of .claude/state/RESUME.md after the pointer line; nothing without the card.
$temp = Join-Path ([IO.Path]::GetTempPath()) ('cw-hooks-' + [guid]::NewGuid().ToString('N'))
try {
    New-Item -ItemType Directory -Force -Path (Join-Path $temp '.claude/state') | Out-Null
    $resumeLines = 1..50 | ForEach-Object { "line $_" }
    [IO.File]::WriteAllText((Join-Path $temp '.claude/state/RESUME.md'), ($resumeLines -join "`r`n"))
    $card = Invoke-Hook 'resume_card.ps1' @{} $temp
    $context = [string](($card.Text | ConvertFrom-Json).hookSpecificOutput.additionalContext)
    Assert-Case 'resume_card: card present, expected 41 lines (pointer + 40)' (@($context -split "`n").Count -eq 41)
    Remove-Item -LiteralPath (Join-Path $temp '.claude/state/RESUME.md')
    $none = Invoke-Hook 'resume_card.ps1' @{} $temp
    Assert-Case 'resume_card: no card, expected no output' ([string]::IsNullOrWhiteSpace($none.Text))
} finally {
    Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue
}

# Hook commands under sh. Git for Windows ships sh next to its bin directory, which is not always on PATH.
$sh = $null
$shCommand = Get-Command sh -ErrorAction SilentlyContinue
if ($shCommand) {
    $sh = $shCommand.Source
} else {
    $gitCmd = Get-Command git -ErrorAction SilentlyContinue
    if ($gitCmd) {
        $candidate = Join-Path (Split-Path -Parent (Split-Path -Parent $gitCmd.Source)) 'bin/sh.exe'
        if (Test-Path -LiteralPath $candidate) { $sh = $candidate }
    }
}
if ($null -eq $sh) {
    Assert-Case 'settings: sh not found; the hook commands cannot be run' $false
} else {
    $settings = Get-Content -LiteralPath (Join-Path $root '.claude/settings.json') -Raw | ConvertFrom-Json
    $commands = @()
    foreach ($event in $settings.hooks.PSObject.Properties) {
        foreach ($group in $event.Value) { foreach ($hook in $group.hooks) { $commands += $hook.command } }
    }
    # The refusing payload for each hook: a shell stash, or an orchestrator write outside .claude/state.
    $refusing = @{
        'shell_guard.ps1' = (Shell-Payload 'git stash')
        'orchestrator_guard.ps1' = (Write-Payload 'tools/x.ps1' $null $null)
        'resume_card.ps1' = @{}
    }
    $rootSh = $root -replace '\\', '/'
    $missing = (Join-Path ([IO.Path]::GetTempPath()) ('cw-missing-' + [guid]::NewGuid().ToString('N'))) -replace '\\', '/'
    $savedPath = $env:PATH
    try {
        foreach ($command in $commands) {
            $hookName = if ($command -match 'hooks/([\w.-]+\.ps1)') { $Matches[1] } else { '' }
            Assert-Case "settings: hook command names a hook file: $command" ($refusing.ContainsKey($hookName))
            if (-not $refusing.ContainsKey($hookName)) { continue }
            # SessionStart is fail-open (0); PreToolUse guards refuse (2).
            $expect = if ($hookName -eq 'resume_card.ps1') { 0 } else { 2 }
            $payloadJson = $refusing[$hookName] | ConvertTo-Json -Compress -Depth 6

            $env:CLAUDE_PROJECT_DIR = $rootSh
            $payloadJson | & $sh -c $command 2>&1 | Out-Null
            Assert-Case "settings: $hookName exits $expect under sh with the real root" ($LASTEXITCODE -eq $expect)

            $env:PATH = '/nonexistent'
            $payloadJson | & $sh -c $command 2>&1 | Out-Null
            $env:PATH = $savedPath
            Assert-Case "settings: $hookName exits $expect with pwsh missing from PATH (got $LASTEXITCODE)" ($LASTEXITCODE -eq $expect)

            $env:CLAUDE_PROJECT_DIR = $missing
            $payloadJson | & $sh -c $command 2>&1 | Out-Null
            Assert-Case "settings: $hookName exits 0 with the hook file missing" ($LASTEXITCODE -eq 0)
        }
    } finally {
        $env:PATH = $savedPath
    }
}

foreach ($failure in $failures) { [Console]::Out.WriteLine("test-hooks: FAIL $failure") }
$status = if ($failures.Count -eq 0) { 'pass' } else { 'fail' }
[Console]::Out.WriteLine("status=$status cases=$cases failures=$($failures.Count)")
if ($failures.Count -gt 0) { exit 1 }
exit 0
