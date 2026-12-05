# SessionStart hook: prints the first 40 lines of the local resume card, .claude/state/RESUME.md,
# as additional context. The card is local and gitignored; campaigns live on GitHub Issues.
# Prints nothing when the card is absent or empty. Never fails the session.
$ErrorActionPreference = 'Stop'
$cardLines = 40

try {
    [void][Console]::In.ReadToEnd()
    $root = if ($env:CLAUDE_PROJECT_DIR) { $env:CLAUDE_PROJECT_DIR } else { (Get-Location).Path }
    $cardPath = Join-Path $root '.claude/state/RESUME.md'
    if (-not (Test-Path -LiteralPath $cardPath -PathType Leaf)) { exit 0 }

    $body = @(Get-Content -LiteralPath $cardPath -Encoding utf8 -TotalCount $cardLines)
    if ($body.Count -eq 0) { exit 0 }
    $pointerLine = 'Context was compacted or the session started. The local resume card follows (.claude/state/RESUME.md).'
    $card = (@($pointerLine) + $body) -join "`n"
    $out = @{ hookSpecificOutput = @{ hookEventName = 'SessionStart'; additionalContext = $card } }
    [Console]::Out.WriteLine(($out | ConvertTo-Json -Compress -Depth 4))
} catch {
    exit 0
}
exit 0
