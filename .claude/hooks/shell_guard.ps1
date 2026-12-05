# PreToolUse guard for shell tool calls (Bash and PowerShell).
# Protocol: the tool call arrives as JSON on stdin. Exit code 2 refuses it and the stderr
# text goes back to the model. Any parse failure allows the call. A command that ends with
# "# guard-ok" skips the plain-read block on purpose; the git, gh, docker and test-runner
# rules always apply.
#
# Refused: a plain file read (use the Read or Grep tools), direct test runners (use
# tools/ci/*.ps1), git stash, git worktree prune, destructive git push (force, delete,
# mirror, a +refspec, or a push to main or master), GitHub operations reserved to the owner,
# docker system or volume prune. Quoted text in git commit, gh pr create or comment and in
# search commands is not matched, so a commit message may name a banned command.
$ErrorActionPreference = 'Stop'

$readVerbs = @('cat', 'type', 'get-content', 'gc', 'head', 'tail', 'less', 'more', 'sed')
$filterVerbs = @('grep', 'rg', 'select-string', 'findstr', 'sort', 'uniq', 'wc', 'cut', 'tr',
    'select-object', 'where-object', 'measure-object')

# A git invocation, with -C <path> and long options before the subcommand.
$g = '\bgit(?:\s+(?:-[Cc]\s+(?:"[^"]*"|''[^'']*''|\S+)|--[\w-]+(?:=\S+)?))*'
# Stages whose quoted text is prose (a commit message, a PR body, a search pattern).
$proseStage = '^(?:git\s+commit|gh\s+pr\s+(?:create|comment)|rg|grep|select-string|sls)\b'
$quoted = '"[^"]*"|''[^'']*'''

$rules = @(
    @{ Pattern = $g + '\s+stash\b'; Reason = 'git stash is refused in this repository. Commit the work or ask the owner.' }
    @{ Pattern = $g + '\s+worktree\s+prune\b'; Reason = 'git worktree prune is refused. Ask the owner.' }
    @{ Pattern = $g + '\s+push\b[^;|&\r\n]*?(?:\s-f\b|\s--force(?:-with-lease|-if-includes)?\b|\s\+\S|\s--mirror\b|\s--delete\b|\s:\S)'; Reason = 'destructive git push (force, delete, mirror or a +refspec) is refused.' }
    @{ Pattern = $g + '\s+push\b[^;|&\r\n]*\s(?:\S+:)?(?:refs/heads/)?(?:main|master)\b'; Reason = 'a push to main or master is refused. After the first commit, changes go by PR.' }
    @{ Pattern = '\bgh\s+(?:repo\s+(?:delete|edit|archive|rename|transfer)|secret\b|variable\b|ruleset\b|release\s+delete|pr\s+merge\b[^;|&\r\n]*--admin|api\b[^;|&\r\n]*(?:-X\s*|--method(?:=|\s+))(?:PUT|PATCH|DELETE|POST))'; Reason = 'owner-only GitHub operation. Ask the owner.' }
    @{ Pattern = '\bdocker\s+(system|volume)\s+prune\b'; Reason = 'docker system or volume prune is refused; it deletes stack volumes.' }
    @{ Pattern = '(?:^|[\s;&|(])(?:[\w./\\:~-]*[\\/])?(?:python[\d.]*|py)(?:\.exe)?(?:\s+-[\w.]+)*\s+-m\s+(?:unittest|pytest)\b|(?:^|[\s;&|(])pytest\b'; Reason = 'Run checks through tools/ci/check-repo.ps1 or tools/ci/test-hooks.ps1, not a test runner directly.' }
)

function Exit-Refused([string]$Reason) {
    [Console]::Error.WriteLine("shell_guard: $Reason")
    exit 2
}

try {
    $payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
    $command = [string]$payload.tool_input.command
} catch {
    exit 0
}
if ([string]::IsNullOrWhiteSpace($command)) { exit 0 }

# The rules see the command with the quoted text of prose stages removed.
$parts = [regex]::Split($command, '(\|\||&&|[|;\r\n])')
$ruleText = (@($parts | ForEach-Object {
    $piece = [string]$_
    if (($piece -replace '^[&(\s]+', '') -imatch $proseStage) { $piece -replace $quoted, '""' } else { $piece }
}) -join '')

foreach ($rule in $rules) {
    if ($ruleText -match $rule.Pattern) {
        Exit-Refused $rule.Reason
    }
}
if ($command -match '#\s*guard-ok\s*$') { exit 0 }

# A plain read: every pipeline stage is a read or a text filter, and nothing writes a file.
$stages = @($command -split '\|\||&&|[|;\r\n]' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$verbs = @($stages | ForEach-Object { ((($_ -replace '^[&(\s]+', '') -split '\s+')[0]).ToLowerInvariant() })
if ($verbs.Count -gt 0 -and $verbs[0] -in $readVerbs -and $command -notmatch '>') {
    $others = @($verbs | Where-Object { $_ -notin ($readVerbs + $filterVerbs) })
    if ($others.Count -eq 0) {
        Exit-Refused 'a plain file read. Use the Read tool for a file and Grep for a search.'
    }
}
exit 0
