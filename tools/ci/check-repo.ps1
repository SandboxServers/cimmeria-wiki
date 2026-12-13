# Repository check: layout, JSON, PowerShell parse, agent and skill front matter, the agent
# roster and its tool rules, hook files named in settings.json, relative links, line endings,
# file length, banned wording, and a scan for secrets, e-mail addresses and non-loopback
# addresses. Prints each problem and one status line; exits 0 on pass. Values are not printed.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$problems = [System.Collections.Generic.List[string]]::new()

# Files as git sees them (tracked, or untracked and not ignored). Outside git, walk the tree.
$files = @(git -C $root ls-files -co --exclude-standard 2>$null)
if ($LASTEXITCODE -ne 0 -or $files.Count -eq 0) {
    $files = @(Get-ChildItem -LiteralPath $root -Recurse -File |
        Where-Object { $_.FullName -notmatch '[\\/](\.git|\.venv|stack[\\/](vendor|state))[\\/]' } |
        ForEach-Object { $_.FullName.Substring($root.Length + 1).Replace('\', '/') })
}

# Layout: the real names at the root, no dot-claude folder, no *.wiki.md renames.
# The hook files are checked through the commands in settings.json instead.
$required = @(
    'CLAUDE.md', 'AGENTS.md', 'README.md', '.gitattributes', '.gitignore', '.mcp.json',
    '.claude/settings.json', '.claude/agent-pages.lock', '.claude/agents/README.md',
    '.claude/skills/README.md', 'evidence/p0/.gitkeep', 'evidence/p1/.gitkeep',
    'evidence/gates/README.md', 'docs/style/README.md', 'docs/runbooks/README.md',
    'tests/visual/README.md', 'tools/ci/check-repo.ps1', 'tools/ci/test-hooks.ps1',
    'tools/ci/test-check-repo.ps1')
foreach ($item in $required) {
    if (-not (Test-Path -LiteralPath (Join-Path $root $item) -PathType Leaf)) {
        $problems.Add("layout: missing $item")
    }
}
foreach ($file in $files) {
    if ($file -match '(^|/)dot-claude/' -or $file -match '\.wiki\.md$') {
        $problems.Add("layout: forbidden name $file")
    }
}

# JSON that must parse.
foreach ($json in @('.claude/settings.json', '.mcp.json', '.claude/agent-pages.lock')) {
    try {
        Get-Content -LiteralPath (Join-Path $root $json) -Raw | ConvertFrom-Json | Out-Null
    } catch {
        $problems.Add("json: $json does not parse")
    }
}

# settings.json: every hook file a command names must exist; allow entries must not be bare tool names.
$settingsObj = Get-Content -LiteralPath (Join-Path $root '.claude/settings.json') -Raw | ConvertFrom-Json
foreach ($event in $settingsObj.hooks.PSObject.Properties) {
    foreach ($group in $event.Value) {
        foreach ($hook in $group.hooks) {
            foreach ($match in [regex]::Matches([string]$hook.command, 'hooks/([\w.-]+\.ps1)')) {
                $hookFile = $match.Groups[1].Value
                if (-not (Test-Path -LiteralPath (Join-Path $root ".claude/hooks/$hookFile") -PathType Leaf)) {
                    $problems.Add("hook: .claude/hooks/$hookFile is named in settings.json but missing")
                }
            }
        }
    }
}
if ($settingsObj.PSObject.Properties.Name -contains 'permissions' -and
    $settingsObj.permissions.PSObject.Properties.Name -contains 'allow') {
    foreach ($entry in @($settingsObj.permissions.allow)) {
        if ([string]$entry -match '^\s*[A-Za-z_]+\s*$') {
            $problems.Add("settings: allow entry '$entry' is a bare tool name")
        }
    }
}

# Every .ps1 parses.
foreach ($file in @($files | Where-Object { $_ -like '*.ps1' })) {
    $tokens = $null
    $errors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root $file), [ref]$tokens, [ref]$errors)
    if ($errors.Count -gt 0) { $problems.Add("parse: $file has $($errors.Count) error(s)") }
}

function Get-FrontMatter([string]$Path) {
    $lines = [IO.File]::ReadAllLines($Path)
    if ($lines.Count -lt 3 -or $lines[0] -ne '---') { return $null }
    $end = [Array]::IndexOf($lines, '---', 1)
    if ($end -lt 2) { return $null }
    $map = @{}
    foreach ($line in $lines[1..($end - 1)]) {
        if ($line -match '^([a-z]+):\s*(.*)$') {
            $map[$Matches[1]] = $Matches[2].Trim().Trim("'").Trim('"')
        }
    }
    return $map
}

# The agent roster: name and model from the roster table; tool rules from the roster.
$roster = [ordered]@{
    'orchestrator' = 'sonnet'; 'architect' = 'opus'; 'page-drafter' = 'haiku'
    'page-enricher' = 'sonnet'; 'fact-checker' = 'sonnet'; 'style-reviewer' = 'sonnet'
    'page-designer' = 'sonnet'; 'design-reviewer' = 'sonnet'; 'data-steward' = 'haiku'
    'ops' = 'haiku'; 'infra-dev' = 'sonnet'; 'upgrade-steward' = 'sonnet'
    'security-reviewer' = 'opus'; 'backup-warden' = 'haiku'; 'patrol-assistant' = 'haiku'
    'incident-watcher' = 'sonnet'; 'docs-writer' = 'sonnet'; 'memory-curator' = 'sonnet'
    'packet-coder' = 'haiku'; 'packet-reviewer' = 'sonnet'
}
$noShell = @('orchestrator', 'page-drafter', 'page-enricher', 'fact-checker', 'style-reviewer')
$readOnly = @('fact-checker', 'style-reviewer', 'design-reviewer', 'security-reviewer', 'packet-reviewer')
$agentFiles = @($files | Where-Object { $_ -match '^\.claude/agents/[^/]+\.md$' -and $_ -ne '.claude/agents/README.md' })

foreach ($name in $roster.Keys) {
    $path = ".claude/agents/$name.md"
    if ($path -notin $agentFiles) { $problems.Add("agent: $path missing"); continue }
    $fm = Get-FrontMatter (Join-Path $root $path)
    if ($null -eq $fm) { $problems.Add("agent: $path front matter broken"); continue }
    if ($fm['name'] -ne $name) { $problems.Add("agent: $path name is '$($fm['name'])'") }
    if ([string]::IsNullOrWhiteSpace($fm['description'])) { $problems.Add("agent: $path has no description") }
    if ($fm['model'] -ne $roster[$name]) {
        $problems.Add("agent: $path model is '$($fm['model'])', roster says '$($roster[$name])'")
    }
    $tools = @(([string]$fm['tools']) -split ',\s*' | Where-Object { $_ })
    if ($name -in $noShell -and ($tools -contains 'Bash' -or $tools -contains 'PowerShell')) {
        $problems.Add("agent: $path is a no-shell agent but lists a shell tool")
    }
    if ($name -in $readOnly -and ($tools -contains 'Write' -or $tools -contains 'Edit')) {
        $problems.Add("agent: $path is read-only but lists Write or Edit")
    }
}
foreach ($file in $agentFiles) {
    $name = [IO.Path]::GetFileNameWithoutExtension($file)
    if (-not $roster.Contains($name)) { $problems.Add("agent: $file is not in the roster") }
}

# Skills: each folder's SKILL.md names its folder.
foreach ($file in @($files | Where-Object { $_ -match '^\.claude/skills/[^/]+/SKILL\.md$' })) {
    $folder = ($file -split '/')[2]
    $fm = Get-FrontMatter (Join-Path $root $file)
    if ($null -eq $fm -or $fm['name'] -ne $folder) { $problems.Add("skill: $file front matter name is not '$folder'") }
    elseif ([string]::IsNullOrWhiteSpace($fm['description'])) { $problems.Add("skill: $file has no description") }
}

# The agents README lists every agent.
$rosterText = [IO.File]::ReadAllText((Join-Path $root '.claude/agents/README.md'))
foreach ($name in $roster.Keys) {
    if ($rosterText -notmatch "``$name``") { $problems.Add("roster: .claude/agents/README.md does not list $name") }
}

# Relative markdown links resolve.
foreach ($file in @($files | Where-Object { $_ -like '*.md' })) {
    $text = [IO.File]::ReadAllText((Join-Path $root $file))
    $dir = Split-Path -Parent (Join-Path $root $file)
    foreach ($match in [regex]::Matches($text, '\]\(([^)\s#]+)(#[^)]*)?\)')) {
        $target = $match.Groups[1].Value
        if ($target -match '^(https?:|mailto:)') { continue }
        if (-not (Test-Path -LiteralPath (Join-Path $dir $target))) {
            $problems.Add("link: $file -> $target does not resolve")
        }
    }
}

# Line endings: *.md and *.ps1 CRLF throughout; everything else LF.
foreach ($file in $files) {
    if ($file -match '\.png$') { continue }
    $path = Join-Path $root $file
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { continue }
    $text = [IO.File]::ReadAllText($path)
    if ($file -match '\.(md|ps1)$') {
        if ($text -match "(?<!`r)`n") { $problems.Add("eol: $file has LF line endings, expected CRLF") }
    } elseif ($text.Contains("`r")) {
        $problems.Add("eol: $file has CR line endings, expected LF")
    }
}

# File length: over 700 lines is a problem; over 500 is a warning (not counted).
foreach ($file in $files) {
    if ($file -match '\.png$') { continue }
    $path = Join-Path $root $file
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { continue }
    # Exemption: evidence/**/*.json is machine-written (indented) output of the evidence writer,
    # not authored prose, so the caps do not apply to it. Nothing else is exempt.
    if ($file -cmatch '^evidence/.+\.json$') { continue }
    $lineCount = ([IO.File]::ReadAllLines($path)).Count
    if ($lineCount -gt 700) { $problems.Add("length: $file has $lineCount lines, the limit is 700") }
    elseif ($lineCount -gt 500) { [Console]::Out.WriteLine("check-repo: warn: $file has $lineCount lines (warns above 500)") }
}

# Banned wording in markdown. The allowlist holds the existing prohibition lines as file:line, plus docs/style/*.md by path
# (case-sensitive, direct children only; the style guide defines the tier label '2009 design' and must be able to say it).
$bannedWording = '\b(?:original|retail)\b|\b2009\b'
$bannedAllowed = @('CLAUDE.md:13', '.claude/agents/fact-checker.md:10', '.claude/agents/page-drafter.md:12')
$bannedAllowedPath = '^docs/style/[^/]+\.md$'
foreach ($file in @($files | Where-Object { $_ -like '*.md' })) {
    $lines = [IO.File]::ReadAllLines((Join-Path $root $file))
    for ($index = 0; $index -lt $lines.Count; $index++) {
        if ($lines[$index] -match $bannedWording -and $file -cnotmatch $bannedAllowedPath -and "${file}:$($index + 1)" -notin $bannedAllowed) {
            $problems.Add("wording: $file line $($index + 1) uses a banned word (original, retail or 2009)")
        }
    }
}

# Secrets and addresses: anything that is not loopback is a problem.
$address = '\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b'
# IPv6 literals: a compressed form (with a double colon) that holds a digit. ::1 is the only one allowed.
$ipv6 = '(?<![\w:])(?=[0-9A-Fa-f:]*\d)(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4}){0,6})?::(?:[0-9A-Fa-f]{1,4}(?::[0-9A-Fa-f]{1,4}){0,6})?(?![\w:])'
$email = '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
# Owner decision D15 (2026-12-12), packet LR-40: the public legal contact address may appear in these
# three pages only. An exact, case-sensitive path list with no wildcards; it relaxes the e-mail rule
# alone, so the address, secret, wording and other rules still apply to these files.
$emailAllowedPaths = @('pages/Project/Contact.wiki', 'pages/Project/DMCA_notice.wiki', 'pages/Project/DMCA_counter-notice.wiki')
$secrets = @(
    '(?i)(password|passwd|api[_-]?key|client[_-]?secret|token)\s*[:=]\s*[''"]?[A-Za-z0-9/+_\-]{12,}',
    'AKIA[0-9A-Z]{16}',
    '-----BEGIN [A-Z ]*PRIVATE KEY-----',
    'gh[pousr]_[A-Za-z0-9]{20,}'
)
# LR-03b: a literal assigned to a secret-named setting is a problem. Scanned: *.php, *.sh, *.env*,
# Dockerfile*, *.yaml, *.yml and *.json. PHP and shell forms: $name = '...', $name['key'] = '...',
# 'key' => '...', define('KEY', '...'), a concatenation of literals, a heredoc or nowdoc body, and a
# literal inside a call such as hex2bin('...'). Line forms (not PHP): NAME=value, export NAME=value,
# key: value, "key": "value", ENV NAME value and ARG NAME=value. A value is a secret when it holds a
# run of 12 or more token characters (after an optional Bearer, Basic or Token prefix) and it is not
# a placeholder. A placeholder must be the WHOLE value, so a real value that only contains example,
# todo or your- is still flagged. Environment reads (getenv, env(), $_ENV, $_SERVER), references
# ($VAR, ${VAR}, $(...), a leading ${{ ... }}) and empty values are not literals.
$secretKeyword = '(?:secret|pass(?:word|wd|phrase)?|pwd|key|token|salt|signing|credential|auth|private|jwt|hmac|bearer|cert|dsn|nonce)'
# A placeholder word may carry at most two dash or underscore segments, so a split real value is not whitelisted.
$placeholder = '(?i)^(?:<[^<>]*>|\$\{[^{}]*\}|x{4,}|\*{4,}|\.{3,}|redacted|(?:change[_-]?me|replace[_-]?me|placeholder|dummy|example|todo)(?:[_-][a-z0-9]{1,11}){0,2}|your(?:[_-][a-z0-9]{1,11}){0,2}[_-]here)\z'
# A quoted string, then a right-hand side that stops at an unquoted comma, semicolon or line end.
# Brackets nest two levels, so hex2bin(substr('...', 0, 32)) is read whole.
$quoted = '(?:''(?:[^''\\\r\n]|\\.)*''|"(?:[^"\\\r\n]|\\.)*")'
$nested2 = '\((?:[^()''"\r\n]|' + $quoted + ')*\)'
$nested1 = '\((?:[^()''"\r\n]|' + $quoted + '|' + $nested2 + ')*\)'
# The right-hand side runs to the ';' (a newline does not end it, so a split concatenation is joined),
# and stops early at a ',' or a closing bracket.
$rhsPattern = [regex]('\G(?:[^;,()\[\]{}''"]|' + $quoted + '|' + $nested1 + ')*')
# Operators: => and = (not == or != or <=). A define() call takes the value after its comma.
# Bracket chains after the key ($wg['secret']['value'] =, $x['secret'] ['y'] =) and the .= append.
$phpStart = [regex]('(?i)(?:define\(\s*[''"](?<k>\w*' + $secretKeyword + '\w*)[''"]\s*,\s*|(?<k>\w*' + $secretKeyword + '\w*)[''"]?\s*[\])]?\s*(?:\[\s*[''"]?[\w.-]*[''"]?\s*\]\s*)*(?<![!<>=])(?:=>|\.?=(?!=))\s*)')
$heredoc = [regex]'\G<<<[ \t]*[''"]?(\w+)[''"]?\r?\n([\s\S]*?)\r?\n[ \t]*\1\b'
$lineAssign = [regex]('(?im)^[ \t]*(?:-[ \t]+)?(?:export[ \t]+|ENV[ \t]+|ARG[ \t]+)?["'']?([\w.-]*' + $secretKeyword + '[\w.-]*)["'']?[ \t]*[:=][ \t]*([^\r\n]*)\r?$')
$lineSpace = [regex]('(?im)^[ \t]*(?:ENV|ARG)[ \t]+([\w.-]*' + $secretKeyword + '[\w.-]*)[ \t]+([^\r\n]+)\r?$')
$jsonPair = [regex]('(?i)"([\w.-]*' + $secretKeyword + '[\w.-]*)"\s*:\s*(' + $quoted + ')')
# Scope: every tracked text file (the binary image types are skipped), so a literal in .py, .conf,
# .ini, .toml, .lua, .js, .txt, .md, .php.* or *.example is checked as well as the formats named above.
$scanScope = '(?i)^(?!.*\.(?:png|jpe?g|gif|webp|ico|pdf|zip|gz|tar|woff2?)$).+$'
# A key is secret-named when its name ends with a secret keyword (SECRET_MSG is not; DB_PASSWORD is).
function Test-SecretName([string]$Name) { return [regex]::IsMatch($Name, '(?i)' + $secretKeyword + '$') }
# A literal under a secret-named key is any non-placeholder value of 8 or more characters, spaces included.
# Elsewhere a single word is a literal when it holds a run of 12 token characters or three of the four
# character classes (lower, upper, digit, symbol); a value with spaces is prose.
function Test-LiteralSecret([string]$Value, [bool]$Named = $false) {
    $v = [regex]::Replace($Value.Trim(), '(?i)^(?:bearer|basic|token)[ \t]+', '')
    if ($v.Length -lt 8 -or $v -match $placeholder) { return $false }
    # An environment variable name (UPPER_CASE with underscores) is a reference by name, not a value.
    if ($v -cmatch '^[A-Z][A-Z0-9]*(?:[_.][A-Z0-9]+)+$') { return $false }
    if ($Named) { return $true }
    if ($v -match '\s') { return $false }
    if ($v.Length -ge 12 -and [regex]::IsMatch($v, '[A-Za-z0-9+/=_\-]{12,}')) { return $true }
    $classes = 0
    foreach ($class in @('[a-z]', '[A-Z]', '[0-9]', '[^A-Za-z0-9\s]')) {
        if ($v -cmatch $class) { $classes++ }
    }
    return ($classes -ge 3)
}
# Path values: a _FILE, _PATH, _DIR or _FILENAME key holds a path, and a key or cert file with a 12+ character
# token segment before its filename is a literal. $pathFileRx and $pathNameRx support Get-LineValue.
$pathFileRx = '(?:^|/)[A-Za-z0-9+=_\-]{12,}/[^/]*\.(?:key|pem|p12|pfx)$'
$pathNameRx = '(?i)_(?:file|path|dir|filename)$'
function Get-LineValue([string]$Raw, [string]$Key = '') {
    $v = ($Raw.Trim() -replace ',$', '').Trim()
    # An environment read in any language is not a literal.
    if ($v -match '(?i)getenv|environ|process\.env|\$_(?:ENV|SERVER)') { return '' }
    # A path to a certificate or key file is a reference to a file, not a literal. Base64 has no dot.
    if ($v -match '^[\w~./-]*/[\w~./-]*\.(?:pem|crt|cer|key|p12|pfx|der)$' -and $v -notmatch $pathFileRx) { return '' }
    if ($v.Length -ge 2 -and $v[0] -eq $v[-1] -and ($v[0] -eq '"' -or $v[0] -eq "'")) {
        $v = $v.Substring(1, $v.Length - 2)
    } else {
        $v = [regex]::Replace($v, '\s+#.*$', '')
    }
    $v = $v.Trim()
    # A reference is only $NAME, ${NAME}, a $( command substitution or a ${{ ... }} expression at the start.
    # A {{ elsewhere in the value is not a reference, and a $2y$ bcrypt-style value is a literal.
    if ($v -match '^[\x22\x27]?(?:\$[A-Za-z_]\w*|\$\{\w+\}|\$\(|\$\{\{)') { return '' }
    # A path reference: a value that starts with /, ./ or ~/ (no spaces, no =), or a path-shaped value under a key
    # ending in _FILE, _PATH, _DIR or _FILENAME. A key or cert file with a 12+ character token segment is a literal.
    if ($v -notmatch $pathFileRx -and ($v -match '^(?:/|\./|~/)[^\s=]*$' -or ($Key -match $pathNameRx -and $v -match '^[\w~./-]*/[\w~./-]*$'))) { return '' }
    return $v
}
function Test-PhpLiterals([string]$Text) {
    foreach ($start in $phpStart.Matches($Text)) {
        $pos = $start.Index + $start.Length
        $named = Test-SecretName $start.Groups['k'].Value
        $doc = $heredoc.Match($Text, $pos)
        if ($doc.Success) {
            if (Test-LiteralSecret $doc.Groups[2].Value $named) { return $true }
            continue
        }
        $rhs = $rhsPattern.Match($Text, $pos).Value
        $clean = [regex]::Replace($rhs, 'getenv\s*\([^()]*\)|\benv\s*\([^()]*\)|\$_(?:ENV|SERVER)\s*\[[^\]]*\]', ' ')
        $parts = @([regex]::Matches($clean, '''((?:[^''\\]|\\.)*)''|"((?:[^"\\]|\\.)*)"') | ForEach-Object {
            if ($_.Groups[1].Success) { $_.Groups[1].Value } else { $_.Groups[2].Value } })
        foreach ($part in $parts) { if (Test-LiteralSecret $part $named) { return $true } }
        if ($parts.Count -gt 1 -and (Test-LiteralSecret ($parts -join '') $named)) { return $true }
    }
    return $false
}
# LR-03b fix B6: mid-line forms. NAME=value after a space, a quote or a -e flag (docker run -e, run: export,
# RUN echo "NAME=value") in a non-code file. A Kubernetes env entry (name: NAME, then value:) and a YAML
# block scalar under a secret-named key are literals too. Authorization: Bearer <token> is read anywhere.
$midAssign = [regex]('(?i)(?<![\w.$-])["'']?([\w.-]*' + $secretKeyword + '[\w.-]*)=(?:"([^"\r\n]*)"|''([^''\r\n]*)''|([^\s"''\r\n;&|)<>=]*))')
$bearerAuth = [regex]'(?i)Authorization["'']?[ \t]*:[ \t]*["'']?(?:Bearer|Basic|Token)[ \t]+([^\s"''\r\n]+)'
$k8sPair = [regex]('(?im)^[ \t]*(?:-[ \t]+)?name:[ \t]*["'']?([\w.-]*' + $secretKeyword + '[\w.-]*)["'']?[ \t]*\r?\n[ \t]*value:[ \t]*([^\r\n]*)\r?$')
$blockScalar = [regex]('(?im)^[ \t]*([\w.-]*' + $secretKeyword + '[\w.-]*)[ \t]*:[ \t]*[|>][-+0-9]*[ \t]*\r?\n((?:[ \t]+[^\r\n]*(?:\r?\n|$))+)')
function Test-InlineLiterals([string]$Text, [bool]$Code) {
    foreach ($m in $bearerAuth.Matches($Text)) {
        if (Test-LiteralSecret (Get-LineValue $m.Groups[1].Value) $true) { return $true }
    }
    if ($Code) { return $false }
    foreach ($m in $midAssign.Matches($Text)) {
        $value = if ($m.Groups[2].Success) { $m.Groups[2].Value } elseif ($m.Groups[3].Success) { $m.Groups[3].Value } else { $m.Groups[4].Value }
        if (Test-LiteralSecret (Get-LineValue $value $m.Groups[1].Value) (Test-SecretName $m.Groups[1].Value)) { return $true }
    }
    foreach ($m in $k8sPair.Matches($Text)) {
        if (Test-LiteralSecret (Get-LineValue $m.Groups[2].Value $m.Groups[1].Value) (Test-SecretName $m.Groups[1].Value)) { return $true }
    }
    foreach ($m in $blockScalar.Matches($Text)) {
        $named = Test-SecretName $m.Groups[1].Value
        foreach ($line in ($m.Groups[2].Value -split '\r?\n')) {
            if (Test-LiteralSecret (Get-LineValue $line $m.Groups[1].Value) $named) { return $true }
        }
    }
    return $false
}
# LR-03b fix B9: in a code file a quoted (or Lua [[...]], Ruby %q(...)) literal assigned mid-line to a
# secret-named key is a literal: connect(password='X'), {'password': 'X'}, password: str = 'X', $password = 'X',
# $s = ConvertTo-SecureString 'X' and [string]$Password = 'X'. A self. or $ prefix, a type annotation and a
# b, f, r or u string prefix are allowed. Calls, attribute reads and references are not literals.
$codeMid = [regex]('(?i)(?<![\w-])([\w.-]*' + $secretKeyword + '[\w.-]*)(?:["'']?[ \t]*\])?["'']?(?:[ \t]*:[ \t]*[\w.\[\]<>]+)?[ \t]*(?::=|:|=>|=)[ \t]*(?:ConvertTo-SecureString[ \t]+)?[bBfFrRuU]{0,2}(?:''(?<s>(?:[^''\\\r\n]|\\.)*)''|"(?<t>(?:[^"\\\r\n]|\\.)*)"|\[\[(?<l>[\s\S]*?)\]\]|%[qQ]?\((?<r>[^)\r\n]*)\))')
# LR-03b fix S2: a literal fallback of an environment read (getenv, environ.get, process.env ||), and a
# secret-named key in a tuple ('api_key', 'X') or an assignment of a tuple (auth=('user', 'X')). The env call is
# dropped; the quoted fallback is tested. A call with no literal fallback is not matched.
$fbQuoted = '(?:''(?<s>(?:[^''\\\r\n]|\\.)*)''|"(?<t>(?:[^"\\\r\n]|\\.)*)")'
$fbKey = '[\w.-]*' + $secretKeyword + '[\w.-]*'
$fallback = [regex]('(?i)(?:(?:getenv|environ\.get|env\.get)\s*\(\s*["''](?<k>' + $fbKey + ')["'']\s*,\s*|process\.env\.(?<k>' + $fbKey + ')\s*(?:\|\||\?\?)\s*|(?<![\w.-])(?<k>' + $fbKey + ')\s*=\s*\(\s*["''][^"''\r\n]*["'']\s*,\s*|\(\s*["''](?<k>' + $fbKey + ')["'']\s*,\s*)' + $fbQuoted)
function Test-FallbackLiterals([string]$Text) {
    foreach ($m in $fallback.Matches($Text)) {
        $inner = if ($m.Groups['s'].Success) { $m.Groups['s'].Value } else { $m.Groups['t'].Value }
        # An environment fallback is a secret under any secret-named key; a tuple or assignment needs a token-like value.
        $envRead = $m.Value -cmatch '^(?i:getenv|environ|env\.get|process\.env)'
        if (Test-LiteralSecret (Get-LineValue ('"' + $inner + '"') $m.Groups['k'].Value) $envRead) { return $true }
    }
    return $false
}
function Test-CodeMidLiterals([string]$Text) {
    foreach ($m in $codeMid.Matches($Text)) {
        $inner = foreach ($g in @('s', 't', 'l', 'r')) { if ($m.Groups[$g].Success) { $m.Groups[$g].Value; break } }
        if (Test-LiteralSecret (Get-LineValue ('"' + [string]$inner + '"') $m.Groups[1].Value) (Test-SecretName $m.Groups[1].Value)) { return $true }
    }
    return $false
}
# In code files (Python, JavaScript, Lua and the like) only a quoted value is a literal; an unquoted
# right-hand side is an expression such as a call or an attribute read.
function Test-LineLiterals([string]$Text, [bool]$QuotedOnly) {
    foreach ($m in @($lineAssign.Matches($Text)) + @($lineSpace.Matches($Text)) + @($jsonPair.Matches($Text))) {
        $raw = $m.Groups[2].Value.Trim()
        if ($QuotedOnly -and $raw -notmatch '^[\x22\x27]') { continue }
        if (Test-LiteralSecret (Get-LineValue $raw $m.Groups[1].Value) (Test-SecretName $m.Groups[1].Value)) { return $true }
    }
    return $false
}
foreach ($file in $files) {
    if ($file -match '\.png$') { continue }
    $path = Join-Path $root $file
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { continue }
    $text = [IO.File]::ReadAllText($path)
    foreach ($match in [regex]::Matches($text, $address)) {
        if ($match.Value -ne '127.0.0.1') { $problems.Add("address: $file contains an address that is not loopback") }
    }
    foreach ($match in [regex]::Matches($text, $ipv6)) {
        if ($match.Value -ne '::1') { $problems.Add("address: $file contains an IPv6 literal that is not ::1") }
    }
    if (($emailAllowedPaths -cnotcontains $file) -and ($text -match $email)) { $problems.Add("email: $file contains an e-mail address") }
    $leaf = [IO.Path]::GetFileName($file)
    $isPhp = $leaf -match '(?i)\.php(?:\..+)?$'
    $isCode = $leaf -match '(?i)\.(?:py|js|ts|lua|rb|go|java|cs|kt|rs|swift|ps1|psm1)$'
    $literal = $leaf -match $scanScope -and ((($isPhp) -and (Test-PhpLiterals $text)) -or ((-not $isPhp) -and (Test-LineLiterals $text $isCode)) -or (Test-InlineLiterals $text ($isCode -or $isPhp)) -or ($isCode -and (Test-CodeMidLiterals $text)) -or ($isCode -and (Test-FallbackLiterals $text)))
    if ($literal) {
        $problems.Add("secret: $file assigns a literal value to a secret-named setting")
    }
    foreach ($pattern in $secrets) {
        if ($text -match $pattern) { $problems.Add("secret: $file matches a credential pattern") }
    }
}

foreach ($problem in $problems) { [Console]::Out.WriteLine("check-repo: $problem") }
$status = if ($problems.Count -eq 0) { 'pass' } else { 'fail' }
[Console]::Out.WriteLine("status=$status problems=$($problems.Count) files=$($files.Count)")
if ($problems.Count -gt 0) { exit 1 }
exit 0
