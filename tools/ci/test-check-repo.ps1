# Behaviour tests for tools/ci/check-repo.ps1. A clean copy of the repository must pass, and each
# case injects one violation into a copy and expects exactly one check-repo: problem line.
# Injected values are built at run time so that this file holds no such value itself.
# Prints one status line; exits 0 on pass.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$failures = [System.Collections.Generic.List[string]]::new()
$cases = 0

function Assert-Case([string]$Label, [bool]$Ok) {
    $script:cases++
    if (-not $Ok) { $script:failures.Add($Label) }
}

# Copies the repository without its .git folder into a new temp directory.
function New-Copy([string]$Dir) {
    New-Item -ItemType Directory -Force -Path $Dir | Out-Null
    Get-ChildItem -LiteralPath $root -Force | Where-Object { $_.Name -ne '.git' } |
        Copy-Item -Destination $Dir -Recurse -Force
}

# Runs check-repo in a copy and returns its problem lines (warnings and the status line excluded).
function Get-Problems([string]$Dir) {
    $out = & pwsh -NoProfile -File (Join-Path $Dir 'tools/ci/check-repo.ps1') 2>&1 | Out-String
    return @($out -split "`r?`n" | Where-Object { $_ -like 'check-repo: *' -and $_ -notlike 'check-repo: warn:*' })
}

function Invoke-Case([string]$Label, [scriptblock]$Inject, [int]$Expected) {
    $dir = Join-Path ([IO.Path]::GetTempPath()) ('cw-check-' + [guid]::NewGuid().ToString('N'))
    try {
        New-Copy $dir
        & $Inject $dir
        $lines = @(Get-Problems $dir)
        Assert-Case "check-repo: $Label expected $Expected problem line(s), got $($lines.Count)" ($lines.Count -eq $Expected)
    } finally {
        Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Write-Text([string]$Dir, [string]$Relative, [string]$Text) {
    $path = Join-Path $Dir $Relative
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path) | Out-Null
    [IO.File]::WriteAllText($path, $Text)
}

# The clean copy passes first; each case then adds one violation.
Invoke-Case 'clean copy' { param($dir) } 0
Invoke-Case 'stray address' {
    param($dir)
    $address = (@('10', '1', '2', '3') -join '.')
    Write-Text $dir 'docs/notes.txt' "host $address`n"
} 1
Invoke-Case 'e-mail address' {
    param($dir)
    $mail = 'ops' + [char]64 + 'example.org'
    Write-Text $dir 'docs/contact.txt' "reach $mail`n"
} 1
Invoke-Case 'file over 700 lines' {
    param($dir)
    Write-Text $dir 'docs/long.txt' ((1..701 | ForEach-Object { 'line' }) -join "`n")
} 1
Invoke-Case 'generated evidence JSON over 700 lines is exempt' {
    param($dir)
    Write-Text $dir 'evidence/p0/long.json' ((1..701 | ForEach-Object { '{}' }) -join "`n")
} 0
Invoke-Case 'uppercase evidence JSON over 700 lines is not exempt' {
    param($dir)
    Write-Text $dir 'evidence/p0/long.JSON' ((1..701 | ForEach-Object { '{}' }) -join "`n")
} 1
Invoke-Case 'evidence markdown over 700 lines is not exempt' {
    param($dir)
    Write-Text $dir 'evidence/p0/long.md' ((1..701 | ForEach-Object { 'line' }) -join "`r`n")
} 1
Invoke-Case 'hook file named in settings.json missing' {
    param($dir)
    Remove-Item -LiteralPath (Join-Path $dir '.claude/hooks/resume_card.ps1')
} 1
Invoke-Case 'LF markdown file' {
    param($dir)
    Write-Text $dir 'docs/lf.md' "# Title`nBody`n"
} 1
Invoke-Case 'banned word in a new file' {
    param($dir)
    Write-Text $dir 'docs/word.md' "# Title`r`n`r`nThe retail release.`r`n"
} 1

[Console]::Out.WriteLine('test-check-repo: cases use a copy of the repository')
foreach ($failure in $failures) { [Console]::Out.WriteLine("test-check-repo: FAIL $failure") }
$status = if ($failures.Count -eq 0) { 'pass' } else { 'fail' }
[Console]::Out.WriteLine("status=$status cases=$cases failures=$($failures.Count)")
if ($failures.Count -gt 0) { exit 1 }
exit 0
