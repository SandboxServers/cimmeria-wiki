# Test runner. Default: unit tests in tests/unit. -Lint: every tools/ci/check_*.py, php -l in
# Docker for stack/**/*.php, and docker compose config. -Contract: needs the stack up.
# -Pattern selects test files (default test_*.py). Last line: test.ps1 status=... (contract C2).
# Exit: 0 pass, 1 fail, 2 no .venv (run bootstrap.ps1), 3 stack is down.
[CmdletBinding()]
param(
    [switch]$Lint,
    [switch]$Contract,
    [string]$Pattern = 'test_*.py'
)
$ErrorActionPreference = 'Stop'
$env:PYTHONDONTWRITEBYTECODE = '1'
$W = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$py = Join-Path $W '.venv\Scripts\python.exe'
$suite = if ($Lint) { 'lint' } elseif ($Contract) { 'contract' } else { 'unit' }

function Write-Status([string]$Status, [string]$Name, [int]$Ran, [int]$Failed) {
    Write-Output "test.ps1 status=$Status suite=$Name ran=$Ran failed=$Failed"
}

function Invoke-Unittest([string]$Dir) {
    Push-Location $W
    try {
        $out = @(& $py -m unittest discover -s $Dir -t . -p $Pattern 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    $out | Out-Host
    $text = $out -join "`n"
    $ran = if ($text -match 'Ran (\d+) test') { [int]$Matches[1] } else { 0 }
    $failures = if ($text -match 'failures=(\d+)') { [int]$Matches[1] } else { 0 }
    $errors = if ($text -match 'errors=(\d+)') { [int]$Matches[1] } else { 0 }
    $failed = $failures + $errors
    if ($code -ne 0 -and $failed -eq 0) { $failed = 1 }
    return [pscustomobject]@{ Ran = $ran; Failed = $failed }
}

if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
    Write-Output 'test.ps1: .venv is missing; run bootstrap.ps1 first (pwsh -NoProfile -File tools/dev/bootstrap.ps1)'
    Write-Status 'fail' $suite 0 0
    exit 2
}

if ($Lint) {
    $ran = 0
    $failed = 0
    Push-Location $W
    try {
        $checks = @(Get-ChildItem -LiteralPath (Join-Path $W 'tools\ci') -Filter 'check_*.py' -File | Sort-Object Name)
        foreach ($check in $checks) {
            $ran++
            & $py $check.FullName 2>&1 | ForEach-Object { "$_" } | Out-Host
            if ($LASTEXITCODE -ne 0) { $failed++; Write-Output "lint: $($check.Name) failed" }
        }

        $image = 'php:8.3-cli'
        $lock = Join-Path $W 'stack\versions.lock.json'
        if (Test-Path -LiteralPath $lock -PathType Leaf) {
            $pinned = Get-Content -LiteralPath $lock -Raw | ConvertFrom-Json
            if ($pinned.PSObject.Properties.Name -contains 'php_lint_image' -and $pinned.php_lint_image) {
                $image = [string]$pinned.php_lint_image
            }
        }
        $stackDir = Join-Path $W 'stack'
        $phpFiles = @()
        if (Test-Path -LiteralPath $stackDir -PathType Container) {
            $phpFiles = @(Get-ChildItem -LiteralPath $stackDir -Recurse -Filter '*.php' -File | Sort-Object FullName)
        }
        foreach ($php in $phpFiles) {
            $ran++
            $rel = $php.FullName.Substring($W.Length).TrimStart('\', '/').Replace('\', '/')
            & docker run --rm -v "${W}:/src:ro" $image php -l "/src/$rel" 2>&1 | ForEach-Object { "$_" } | Out-Host
            if ($LASTEXITCODE -ne 0) { $failed++; Write-Output "lint: php -l failed for $rel" }
        }

        if (Test-Path -LiteralPath (Join-Path $W 'stack\compose.yaml') -PathType Leaf) {
            $ran++
            & docker compose -f stack/compose.yaml config -q 2>&1 | ForEach-Object { "$_" } | Out-Host
            if ($LASTEXITCODE -ne 0) { $failed++; Write-Output 'lint: docker compose config failed' }
        $stackOverride = Join-Path $W 'stack\release\watchtower.yaml'
        if (Test-Path -LiteralPath $stackOverride -PathType Leaf) {
            $ran++
            # REG_PORT is a placeholder for this call only; it is restored after the call.
            $savedRegPort = [Environment]::GetEnvironmentVariable('REG_PORT')
            [Environment]::SetEnvironmentVariable('REG_PORT', '5000')
            try {
                & docker compose -f stack/compose.yaml -f stack/release/watchtower.yaml config -q 2>&1 | ForEach-Object { "$_" } | Out-Host
                $overrideCode = $LASTEXITCODE
            } finally {
                [Environment]::SetEnvironmentVariable('REG_PORT', $savedRegPort)
            }
            if ($overrideCode -ne 0) { $failed++; Write-Output 'lint: docker compose config with stack/release/watchtower.yaml failed' }
        }

        $coloCompose = Join-Path $W 'deploy\colo\compose.yaml'
        $coloEnv = Join-Path $W 'deploy\colo\env.example'
        if ((Test-Path -LiteralPath $coloCompose -PathType Leaf) -and (Test-Path -LiteralPath $coloEnv -PathType Leaf)) {
            $ran++
            # One placeholder per name in env.example, set in this process only; nothing is written to disk.
            $names = @(Get-Content -LiteralPath $coloEnv | Where-Object { $_ -match '^[A-Z][A-Z0-9_]*=' } | ForEach-Object { ($_ -split '=', 2)[0] })
            $saved = @{}
            foreach ($n in $names) {
                $saved[$n] = [Environment]::GetEnvironmentVariable($n)
                $value = if ($n -eq 'WATCHTOWER_NOTIFICATIONS_LEVEL') { 'info' } elseif ($n -eq 'CIMWIKI_HTTP_PORT') { '18080' } elseif ($n -eq 'CIMWIKI_FILES_PORT') { '18081' } else { 'placeholder' }
                [Environment]::SetEnvironmentVariable($n, $value)
            }
            try {
                & docker compose -f deploy/colo/compose.yaml config -q 2>&1 | ForEach-Object { "$_" } | Out-Host
                $coloCode = $LASTEXITCODE
            } finally {
                foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $saved[$n]) }
            }
            if ($coloCode -ne 0) { $failed++; Write-Output 'lint: docker compose config for deploy/colo failed' }
        }
        }
    } finally {
        Pop-Location
    }
    Write-Status $(if ($failed -eq 0) { 'pass' } else { 'fail' }) 'lint' $ran $failed
    if ($failed -eq 0) { exit 0 } else { exit 1 }
}

if ($Contract) {
    $down = $true
    $state = Join-Path $W 'stack\state\stack.json'
    if (Test-Path -LiteralPath $state -PathType Leaf) {
        try {
            $cfg = Get-Content -LiteralPath $state -Raw | ConvertFrom-Json
            $url = ([string]$cfg.wiki_url).TrimEnd('/') + '/api.php?action=query&meta=siteinfo&format=json'
            $resp = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 10
            if ([int]$resp.StatusCode -eq 200) { $down = $false }
        } catch {
            $down = $true
        }
    }
    if ($down) {
        Write-Output 'test.ps1: stack is down; start it with stack/stack.ps1 up'
        Write-Status 'fail' 'contract' 0 0
        exit 3
    }
    $env:CIMWIKI_CONTRACT = '1'
    $env:CIMWIKI_REQUIRE_STACK = '1'
    $result = Invoke-Unittest 'tests/contract'
    Write-Status $(if ($result.Failed -eq 0) { 'pass' } else { 'fail' }) 'contract' $result.Ran $result.Failed
    if ($result.Failed -eq 0) { exit 0 } else { exit 1 }
}

$result = Invoke-Unittest 'tests/unit'
Write-Status $(if ($result.Failed -eq 0) { 'pass' } else { 'fail' }) 'unit' $result.Ran $result.Failed
if ($result.Failed -eq 0) { exit 0 } else { exit 1 }
