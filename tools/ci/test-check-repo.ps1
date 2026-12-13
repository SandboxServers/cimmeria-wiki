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

function Invoke-Case([string]$Label, [scriptblock]$Inject, [int]$Expected, [string]$Wording = '', [string]$Email = '') {
    $dir = Join-Path ([IO.Path]::GetTempPath()) ('cw-check-' + [guid]::NewGuid().ToString('N'))
    try {
        New-Copy $dir
        & $Inject $dir
        $lines = @(Get-Problems $dir)
        Assert-Case "check-repo: $Label expected $Expected problem line(s), got $($lines.Count)" ($lines.Count -eq $Expected)
        if ($Wording) {
            $has = @($lines | Where-Object { $_ -like 'check-repo: wording:*' }).Count -gt 0
            Assert-Case "check-repo: $Label wording problem $(if ($Wording -eq 'present') { 'expected' } else { 'unexpected' })" ($has -eq ($Wording -eq 'present'))
        }
        if ($Email) {
            $hasMail = @($lines | Where-Object { $_ -like 'check-repo: email:*' }).Count -gt 0
            Assert-Case "check-repo: $Label email problem $(if ($Email -eq 'present') { 'expected' } else { 'unexpected' })" ($hasMail -eq ($Email -eq 'present'))
        }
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
$bw = "# Title`r`n`r`nThe 2009 design tier, not original or retail.`r`n"
Invoke-Case 'banned words in docs/style/x.md are allowed by path' {
    param($dir)
    Write-Text $dir 'docs/style/x.md' $bw
} 0 'absent'
Invoke-Case 'banned words in docs/other.md are flagged' {
    param($dir)
    Write-Text $dir 'docs/other.md' $bw
} 1 'present'
Invoke-Case 'banned words in docs/style/sub/x.md are flagged' {
    param($dir)
    Write-Text $dir 'docs/style/sub/x.md' $bw
} 1 'present'
Invoke-Case 'banned words in docs/style/X.MD are flagged' {
    param($dir)
    Write-Text $dir 'docs/style/X.MD' $bw
} 1 'present'
Invoke-Case 'address in docs/style/x.md is still flagged by the address check' {
    param($dir)
    $address = (@('10', '1', '2', '3') -join '.')
    Write-Text $dir 'docs/style/x.md' ("# Title`r`n`r`nHost $address`r`n")
} 1 'absent'
# Owner decision D15 (2026-12-12), LR-40: e-mail allowed on three exact paths only. Built at run time.
$mailText = 'Write to ops' + [char]64 + 'example.org' + "`n"
foreach ($allowed in @('pages/Project/Contact.wiki', 'pages/Project/DMCA_notice.wiki', 'pages/Project/DMCA_counter-notice.wiki')) {
    Invoke-Case "e-mail in $allowed is allowed by path" {
        param($dir)
        Write-Text $dir $allowed $mailText
    } 0 '' 'absent'
}
Invoke-Case 'e-mail in pages/Project/Other.wiki is flagged' {
    param($dir)
    Write-Text $dir 'pages/Project/Other.wiki' $mailText
} 1 '' 'present'
Invoke-Case 'e-mail in docs/x.md is flagged' {
    param($dir)
    Write-Text $dir 'docs/x.md' ("# Title`r`n`r`n" + $mailText.Replace("`n", "`r`n"))
} 1 '' 'present'
Invoke-Case 'address in an e-mail-allowed path is still flagged by the address check' {
    param($dir)
    $address = (@('10', '1', '2', '3') -join '.')
    Write-Text $dir 'pages/Project/Contact.wiki' ($mailText + "Host $address`n")
} 1 '' 'absent'
# LR-03b: a literal assigned to a secret-named PHP setting is a problem. getenv() and $_ENV reads,
# and obvious placeholders, are not. The values are built here so that this file holds none.
$secretHex = [Convert]::ToHexString([byte[]](0..31 | ForEach-Object { ($_ * 7 + 3) -band 0xFF }))
Invoke-Case 'PHP secret setting assigned a hex literal' {
    param($dir)
    Write-Text $dir 'stack/mediawiki/Extra.php' ('$wgSecretKey = ''' + $secretHex + ''';' + "`n")
} 1
Invoke-Case 'PHP upgrade key assigned a literal' {
    param($dir)
    Write-Text $dir 'stack/mediawiki/Extra.php' ('$wgUpgradeKey = ''' + $secretHex + ''';' + "`n")
} 1
Invoke-Case 'PHP clientSecret array entry assigned a literal' {
    param($dir)
    Write-Text $dir 'stack/mediawiki/Extra.php' ("'" + ('client' + 'Secret') + "' => '" + $secretHex + "',`n")
} 1
Invoke-Case 'PHP secret setting read with getenv is not flagged' {
    param($dir)
    Write-Text $dir 'stack/mediawiki/Extra.php' ('$wgSecretKey = getenv(''CIM_WG_SECRET_KEY'');' + "`n")
} 0
Invoke-Case 'PHP secret setting read from $_ENV is not flagged' {
    param($dir)
    Write-Text $dir 'stack/mediawiki/Extra.php' ('$wgSecretKey = $_ENV[''CIM_WG_SECRET_KEY''] ?? '''';' + "`n")
} 0
Invoke-Case 'PHP clientSecret read with getenv is not flagged' {
    param($dir)
    Write-Text $dir 'stack/mediawiki/Extra.php' ("'clientSecret' => getenv('CIM_CLIENT_SECRET'),`n")
} 0
Invoke-Case 'PHP secret setting left as a changeme placeholder is not flagged' {
    param($dir)
    Write-Text $dir 'stack/mediawiki/Extra.php' ('$wgSecretKey = ''changeme-changeme-1'';' + "`n")
} 0
Invoke-Case 'PHP secret setting left as an angle-bracket placeholder is not flagged' {
    param($dir)
    Write-Text $dir 'stack/mediawiki/Extra.php' ('$wgSecretKey = ''<your-secret-here>'';' + "`n")
} 0
# LR-03b, more forms. PHP: define(), subscripts, a concatenation, heredoc and nowdoc bodies, a call
# wrapper, a Bearer prefix and placeholder-looking prefixes on a real value (flagged). Line forms in
# .env, shell, Dockerfile, YAML and JSON files, and inline JSON pairs (flagged). Environment reads,
# references, empty values and whole-value placeholders are not flagged.
function Invoke-TextCase([string]$Label, [string]$Relative, [string]$Text, [int]$Expected) {
    if ($Relative -like '*.ps1') { $Text = $Text.Replace("`r`n", "`n").Replace("`n", "`r`n") }; $inject = { param($dir) Write-Text $dir $Relative $Text }
    Invoke-Case $Label $inject $Expected
}
$php = 'stack/mediawiki/Extra.php'
Invoke-TextCase 'PHP define() secret assigned a hex literal' $php ("define('SECRET_KEY', '" + $secretHex + "');`n") 1
Invoke-TextCase 'PHP secret subscript assigned a hex literal' $php ("`$wgFoo[" + [char]39 + ('sec' + 'ret') + [char]39 + "] = '" + $secretHex + "';`n") 1
Invoke-TextCase 'PHP OAuth private key assigned a hex literal' $php ('$wgOAuth2PrivateKey = ''' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP JWT key assigned a hex literal' $php ('$wgJwtKey = ''' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP secret concatenated with a literal' $php ('$wgSecretKey = ''abcd'' . ''' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP secret in a heredoc body' $php ('$wgSecretKey = <<<EOT' + "`n" + $secretHex + "`n" + 'EOT;' + "`n") 1
Invoke-TextCase 'PHP secret in a nowdoc body' $php ('$wgSecretKey = <<<''EOT''' + "`n" + $secretHex + "`n" + 'EOT;' + "`n") 1
Invoke-TextCase 'PHP secret wrapped in hex2bin' $php ('$wgSecretKey = hex2bin(''' + $secretHex + ''');' + "`n") 1
Invoke-TextCase 'PHP secret token with a Bearer prefix' $php ('$wgSecretToken = ''Bearer ' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP real value starting example- is flagged' $php ('$wgSecretKey = ''example-' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP real value starting todo is flagged' $php ('$wgSecretKey = ''todo' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP real value starting your- is flagged' $php ('$wgSecretKey = ''your-' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP getenv with an empty fallback is not flagged' $php ('$wgSecretKey = getenv(''CIM_WG_SECRET_KEY'') ?: '''';' + "`n") 0
Invoke-TextCase 'PHP $_SERVER read is not flagged' $php ('$wgSecretKey = $_SERVER[''CIM_WG_SECRET_KEY''] ?? '''';' + "`n") 0
Invoke-TextCase 'PHP whole-value your-secret-here placeholder is not flagged' $php ('$wgSecretKey = ''your-secret-here'';' + "`n") 0
Invoke-TextCase 'PHP whole-value todo placeholder is not flagged' $php ('$wgSecretKey = ''todo_set_later'';' + "`n") 0
Invoke-TextCase 'env file literal secret is flagged' 'deploy/app.env' ('CIMWIKI_SECRET_KEY=' + $secretHex + "`n") 1
Invoke-TextCase 'shell export of a literal upgrade key is flagged' 'deploy/run.sh' ('export CIMWIKI_UPGRADE_KEY=' + $secretHex + "`n") 1
Invoke-TextCase 'shell NAME=value with a secret name is flagged' 'deploy/run.sh' ('SOME_SECRET=' + $secretHex + "`n") 1
Invoke-TextCase 'Dockerfile ENV NAME=literal is flagged' 'Dockerfile' ('ENV CIMWIKI_SECRET_KEY=' + $secretHex + "`n") 1
Invoke-TextCase 'Dockerfile ENV NAME literal with a space is flagged' 'deploy/Dockerfile.build' ('ENV CIMWIKI_SECRET_KEY ' + $secretHex + "`n") 1
Invoke-TextCase 'Dockerfile ARG NAME=literal is flagged' 'deploy/Dockerfile.arg' ('ARG CIMWIKI_SIGNING_KEY=' + $secretHex + "`n") 1
Invoke-TextCase 'YAML secretKey literal is flagged' 'deploy/values.yaml' ('secretKey: ' + $secretHex + "`n") 1
Invoke-TextCase 'YAML quoted secretKey literal is flagged' 'deploy/values.yml' ('    ' + ('secret' + 'Key') + ': "' + $secretHex + '"' + "`n") 1
Invoke-TextCase 'compose list entry with a secret literal is flagged' 'deploy/compose.yaml' ('    environment:' + "`n" + '      - CIMWIKI_SECRET_KEY=' + $secretHex + "`n") 1
Invoke-TextCase 'JSON upgradeKey literal is flagged' 'deploy/upgrade.json' ("{`n  ""upgradeKey"": """ + $secretHex + """`n}`n") 1
Invoke-TextCase 'one-line JSON upgradeKey literal is flagged' 'deploy/upgrade.json' ('{ ' + [char]34 + 'upgradeKey' + [char]34 + ': ' + [char]34 + $secretHex + [char]34 + ' }' + "`n") 1
Invoke-TextCase 'Dockerfile ENV with a $NAME reference is not flagged' 'Dockerfile' 'ENV CIMWIKI_SECRET_KEY=$CIMWIKI_SECRET_KEY' 0
Invoke-TextCase 'Dockerfile ENV with a ${NAME} reference is not flagged' 'Dockerfile' 'ENV CIMWIKI_SECRET_KEY=${CIMWIKI_SECRET_KEY}' 0
Invoke-TextCase 'YAML GitHub secrets expression is not flagged' 'deploy/values.yaml' 'secretKey: ${{ secrets.CIMWIKI_SECRET_KEY }}' 0
Invoke-TextCase 'YAML empty secretKey is not flagged' 'deploy/values.yaml' 'secretKey:' 0
Invoke-TextCase 'YAML angle-bracket placeholder is not flagged' 'deploy/values.yaml' 'secretKey: <your-secret-here>' 0
Invoke-TextCase 'JSON changeme placeholder is not flagged' 'deploy/upgrade.json' '{ "upgradeKey": "changeme-changeme-1" }' 0
Invoke-TextCase 'shell password from a root-password variable is not flagged' 'deploy/run.sh' 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -u root wiki' 0
Invoke-TextCase 'env file with an empty secret is not flagged' 'deploy/app.env' 'CIMWIKI_SECRET_KEY=' 0
# LR-03b fix B1: the scope is every text file, and .php.* files are read as PHP.
Invoke-TextCase 'python settings literal is flagged' 'stack/app/settings.py' ('SECRET' + '_KEY = ''' + $secretHex + "'`n") 1
Invoke-TextCase 'conf file literal is flagged' 'stack/app/app.conf' ('secret=' + $secretHex + "`n") 1
Invoke-TextCase 'toml literal is flagged' 'deploy/app.toml' ('signing_key' + ' = "' + $secretHex + '"' + "`n") 1
Invoke-TextCase 'lua literal is flagged' 'stack/app/init.lua' ('secret' + ' = "' + $secretHex + '"' + "`n") 1
Invoke-TextCase 'text file literal is flagged' 'docs/notes.txt' ('signing_key=' + $secretHex + "`n") 1
Invoke-TextCase 'example file literal is flagged' 'deploy/app.example' ('upgrade_key=' + $secretHex + "`n") 1
Invoke-TextCase 'PHP backup file literal is flagged' 'stack/mediawiki/LocalSettings.php.bak' ('$wgSecretKey = ''' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'python os.environ read is not flagged' 'stack/app/settings.py' "SECRET_KEY = os.environ.get('CIMWIKI_SECRET_KEY')`n" 0
Invoke-TextCase 'python empty secret is not flagged' 'stack/app/settings.py' "SECRET_KEY = ''`n" 0
Invoke-TextCase 'python unquoted call on a key name is not flagged' 'wikilib/signing.py' "key = ed25519.Ed25519PrivateKey.generate()`n" 0
Invoke-TextCase 'python environment variable name as a value is not flagged' 'wikilib/stack.py' "DB_ROOT_KEY = 'CIMWIKI_DB_ROOT_PASSWORD'`n" 0
Invoke-TextCase 'python prose message on a secret-named key is not flagged' 'tests/unit/t.py' ('SECRET_MSG = "uptime.yml: references secrets.UPTIME_ALERT_WEBHOOK, which"' + "`n") 0
# LR-03b fix B2: bracket chains after the key, and the .= append.
Invoke-TextCase 'PHP nested subscript secret assigned a hex literal' $php ('$wg[''secret''][''value''] = ''' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP spaced subscript chain secret assigned a hex literal' $php ('$wgFoo[''secret''] [''x''] = ''' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP secret appended with .= a hex literal' $php ('$wgSecretKey .= ''' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'PHP spaced subscript chain read with getenv is not flagged' $php ('$wgFoo[''secret''] [''x''] = getenv(''CIM_X'');' + "`n") 0
Invoke-TextCase 'PHP secret appended with .= from getenv is not flagged' $php ('$wgSecretKey .= getenv(''CIM_X'');' + "`n") 0
Invoke-TextCase 'PHP secret compared with == is not flagged' $php ('if ($wgSecretKey == ''' + $secretHex + ''') { }' + "`n") 0
# LR-03b fix B3 and B4: a secret-named literal of 8 or more (spaces and punctuation included), a
# mixed-class value under an ordinary key, a concatenation split over lines, and a placeholder word
# with three segments. Values are built from parts at run time.
$passphrase = 'correct ' + 'horse battery'
$punctPw = '!#%^&*' + '()Qz'
$mixedVal = 'Ab3' + '!xQ9z'
Invoke-TextCase 'PHP secret passphrase with spaces is flagged' $php ('$wgSecretKey = ''' + $passphrase + ''';' + "`n") 1
Invoke-TextCase 'PHP clientSecret punctuation password is flagged' $php ("'" + ('client' + 'Secret') + "' => '" + $punctPw + "',`n") 1
Invoke-TextCase 'YAML secretKey passphrase with spaces is flagged' 'deploy/values.yaml' ('secretKey: ' + $passphrase + "`n") 1
Invoke-TextCase 'PHP secret of 8 characters under a short key is flagged' $php ('$wgSecretKey = ''' + $secretHex.Substring(0, 8) + ''';' + "`n") 1
Invoke-TextCase 'PHP secret shorter than 8 characters is not flagged' $php ('$wgSecretKey = ''' + $secretHex.Substring(0, 7) + ''';' + "`n") 0
Invoke-TextCase 'mixed-class value under an ordinary secret-like key is flagged' 'deploy/app.conf' ('secret_blob_v2=' + $mixedVal + "`n") 1
Invoke-TextCase 'single-class value under an ordinary secret-like key is not flagged' 'deploy/app.conf' 'secret_hint=abcdefgh' 0
Invoke-TextCase 'prose under an ordinary secret-like key is not flagged' 'deploy/app.conf' 'secret_note = rotate the key every quarter' 0
Invoke-TextCase 'PHP concatenation split over two lines is joined and flagged' $php ('$wgSecretKey = ''' + $secretHex.Substring(0, 8) + ''' .' + "`n" + '''' + $secretHex.Substring(8, 8) + ''';' + "`n") 1
Invoke-TextCase 'PHP placeholder word with three segments is not whitelisted' $php ('$wgSecretKey = ''' + [string]::Join('-', @('changeme', 'set', 'by', 'ops', 'now')) + ''';' + "`n") 1
# LR-03b fix B5: only $NAME, ${NAME} and $( are references; {{ counts only at the start (${{ ... }}).
# A bcrypt-style $2y$ value is a literal. Values are built at run time.
$bcryptLike = '$2y$10$' + $secretHex.Substring(0, 22)
$midBraces = 'ab{{' + $secretHex.Substring(0, 16) + '}}'
Invoke-TextCase 'bcrypt-style $2y$ secret value is flagged' 'deploy/values.yaml' ('secretKey: ' + $bcryptLike + "`n") 1
Invoke-TextCase 'secret with {{ inside the value is flagged' 'deploy/app.env' ('CIMWIKI_SECRET_KEY=' + $midBraces + "`n") 1
Invoke-TextCase 'secret read with a $( command substitution is not flagged' 'deploy/app.env' 'CIMWIKI_SECRET_KEY=$(cat /run/secrets/key)' 0
Invoke-TextCase 'YAML secret with a leading ${{ expression is not flagged' 'deploy/values.yaml' 'secretKey: ${{ secrets.CIMWIKI_SECRET_KEY }}' 0
# LR-03b fix B6: mid-line forms (docker run -e, run: export, RUN echo "..."), Authorization: Bearer
# anywhere, a Kubernetes env entry and a YAML block scalar. A log fragment (pass=status=running) is not a value.
Invoke-TextCase 'docker run -e literal secret in a shell script is flagged' 'deploy/run.sh' ('docker run -e CIMWIKI_SECRET_KEY' + '=' + $secretHex + ' wiki:latest' + "`n") 1
Invoke-TextCase 'workflow run export of a literal upgrade key is flagged' 'deploy/ci.yml' ('    run: export CIMWIKI_UPGRADE_KEY=' + $secretHex + "`n") 1
Invoke-TextCase 'Dockerfile RUN echo of a literal secret line is flagged' 'Dockerfile' ('RUN echo "CIMWIKI_SECRET_KEY' + '=' + $secretHex + '" > /etc/cimwiki.env' + "`n") 1
Invoke-TextCase 'NAME=literal after a space in prose is flagged' 'docs/ops.txt' ('set CIMWIKI_UPGRADE_KEY' + '=' + $secretHex + ' before the run' + "`n") 1
Invoke-TextCase 'Authorization Bearer literal in markdown is flagged' 'docs/auth.md' ('Send Authorization: Bearer ' + $secretHex + ' with the request.' + "`r`n") 1
Invoke-TextCase 'Authorization Bearer literal in a python header is flagged' 'stack/app/client.py' ("HEADER = 'Authorization: Bearer " + $secretHex + "'`n") 1
Invoke-TextCase 'Kubernetes env entry with a literal secret value is flagged' 'deploy/k8s.yaml' ("        - name: CIMWIKI_SECRET_KEY`n          value: " + $secretHex + "`n") 1
Invoke-TextCase 'YAML literal block scalar under a secret key is flagged' 'deploy/values.yaml' ("secretKey: |`n  " + $secretHex + "`n") 1
Invoke-TextCase 'YAML folded block scalar under a token key is flagged' 'deploy/values.yaml' ("apiToken: >-`n  " + $passphrase + "`n") 1
Invoke-TextCase 'docker run -e with a $NAME reference is not flagged' 'deploy/run.sh' 'docker run -e CIMWIKI_SECRET_KEY=$CIMWIKI_SECRET_KEY wiki:latest' 0
Invoke-TextCase 'workflow export from a secrets expression is not flagged' 'deploy/ci.yml' 'run: export CIMWIKI_UPGRADE_KEY=${{ secrets.CIMWIKI_UPGRADE_KEY }}' 0
Invoke-TextCase 'Dockerfile RUN echo of a reference is not flagged' 'Dockerfile' 'RUN echo "CIMWIKI_SECRET_KEY=$CIMWIKI_SECRET_KEY" > /etc/cimwiki.env' 0
Invoke-TextCase 'Authorization Bearer placeholder is not flagged' 'docs/auth.md' 'Send Authorization: Bearer <your-token-here> with the request.' 0
# LR-03b fix S2: Authorization Basic and Token headers carry a literal too. The Basic value is base64 built at run time.
$b64 = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes($secretHex.Substring(0, 24)))
Invoke-TextCase 'Authorization Basic literal is flagged' 'docs/auth.md' ('Send Authorization: Basic ' + $b64 + ' with the request.' + "`r`n") 1
Invoke-TextCase 'Authorization Token literal is flagged' 'stack/app/client.py' ("HEADER = 'Authorization: Token " + $secretHex + "'`n") 1
Invoke-TextCase 'Authorization Basic env reference is not flagged' 'docs/auth.md' 'Send Authorization: Basic ${CIMWIKI_TOKEN} with the request.' 0
Invoke-TextCase 'Authorization Bearer env reference in python is not flagged' 'stack/app/client.py' 'HEADER = ''Authorization: Bearer ${CIMWIKI_TOKEN}''' 0
Invoke-TextCase 'Kubernetes env entry read from a reference is not flagged' 'deploy/k8s.yaml' ('        - name: CIMWIKI_SECRET_KEY' + "`n" + '          value: $CIMWIKI_SECRET_KEY' + "`n") 0
Invoke-TextCase 'Kubernetes env entry with an empty value is not flagged' 'deploy/k8s.yaml' ('        - name: CIMWIKI_SECRET_KEY' + "`n" + '          value:' + "`n") 0
Invoke-TextCase 'YAML block scalar with a placeholder is not flagged' 'deploy/values.yaml' ("secretKey: |`n  <your-secret-here>`n") 0
Invoke-TextCase 'log fragment pass=status=running is not flagged' 'docs/run-log.txt' 'drill finished after pass=status=running exit=0' 0
# LR-03b fix B7: the keywords private, jwt, hmac, bearer, cert, dsn and nonce. A value under one of these
# names is a literal when it is not a reference, placeholder or short value. A certificate or key file path is not.
Invoke-TextCase 'private keyword literal is flagged' 'deploy/app.env' ('CIMWIKI_PRIVATE=' + $secretHex + "`n") 1
Invoke-TextCase 'PHP private setting assigned a hex literal' $php ('$wgOAuth2Private = ''' + $secretHex + ''';' + "`n") 1
Invoke-TextCase 'jwt keyword literal is flagged' 'deploy/app.env' ('CIMWIKI_JWT=' + $secretHex + "`n") 1
Invoke-TextCase 'hmac keyword literal is flagged' 'deploy/app.env' ('CIMWIKI_HMAC=' + $secretHex + "`n") 1
Invoke-TextCase 'bearer keyword literal is flagged' 'deploy/app.env' ('CIMWIKI_BEARER=' + $secretHex + "`n") 1
Invoke-TextCase 'cert keyword literal is flagged' 'deploy/app.env' ('CIMWIKI_CERT=' + $secretHex + "`n") 1
Invoke-TextCase 'dsn keyword literal is flagged' 'deploy/app.env' ('CIMWIKI_DSN=' + $secretHex + "`n") 1
Invoke-TextCase 'nonce keyword literal is flagged' 'deploy/app.env' ('CIMWIKI_NONCE=' + $secretHex + "`n") 1
# LR-03b fix B8: negative cases for the B7 keywords (references, empty values, placeholders, short values,
# a file path, prose and a getenv read).
Invoke-TextCase 'private keyword reference is not flagged' 'deploy/app.env' 'CIMWIKI_PRIVATE=$CIMWIKI_PRIVATE' 0
Invoke-TextCase 'PHP private setting read with getenv is not flagged' $php ('$wgOAuth2Private = getenv(''CIM_PRIV'');' + "`n") 0
Invoke-TextCase 'jwt keyword empty is not flagged' 'deploy/app.env' 'CIMWIKI_JWT=' 0
Invoke-TextCase 'hmac keyword placeholder is not flagged' 'deploy/app.env' 'CIMWIKI_HMAC=changeme-changeme-1' 0
Invoke-TextCase 'bearer keyword angle placeholder is not flagged' 'deploy/app.env' 'CIMWIKI_BEARER=<your-bearer-here>' 0
Invoke-TextCase 'cert keyword file path is not flagged' 'deploy/app.env' 'CIMWIKI_CERT=/etc/ssl/certs/wiki.pem' 0
Invoke-TextCase 'cert keyword relative key path is not flagged' 'deploy/app.env' 'CIMWIKI_CERT=./run/tls/wiki.key' 0
Invoke-TextCase 'dsn keyword reference is not flagged' 'deploy/app.env' 'CIMWIKI_DSN=${WIKI_DSN_VALUE}' 0
Invoke-TextCase 'nonce keyword short value is not flagged' 'deploy/app.env' 'CIMWIKI_NONCE=sync-1' 0
Invoke-TextCase 'keyword words in prose are not flagged' 'docs/notes.txt' 'Rotate the nonce and the jwt every quarter.' 0
# LR-03b fix B9: mid-line quoted literals under a secret-named key in code files (Python, JavaScript,
# PowerShell, Lua). Keyword arguments, dict entries, annotations, a self. prefix, a bytes prefix, a
# [string] cast, ConvertTo-SecureString and a Lua long string are literals. Reads, placeholders and
# empty values are not. Keys and quotes are joined at run time, so no such assignment is written here.
$pk = 'password'
$sk = 'secret'
$pn = 'Password'
$q = [string][char]39
$py = 'stack/app/client.py'
$ps = 'deploy/setup.ps1'
Invoke-TextCase 'python keyword argument password literal is flagged' $py ('connect(' + $pk + '=' + $q + $passphrase + $q + ')' + "`n") 1
Invoke-TextCase 'python dict entry password literal is flagged' $py ('cfg = {' + $q + $pk + $q + ': ' + $q + $passphrase + $q + '}' + "`n") 1
Invoke-TextCase 'python bytes password literal is flagged' $py ($pk + ' = b' + $q + $passphrase + $q + "`n") 1
Invoke-TextCase 'python annotated password literal is flagged' $py ($pk + ': str = ' + $q + $passphrase + $q + "`n") 1
Invoke-TextCase 'python self attribute password literal is flagged' $py ('self.' + $pk + ' = ' + $q + $passphrase + $q + "`n") 1
Invoke-TextCase 'javascript object password literal is flagged' 'stack/app/client.js' ('const c = { ' + $pk + ': "' + $passphrase + '" };' + "`n") 1
Invoke-TextCase 'lua long-string secret literal is flagged' 'stack/app/init.lua' ('local ' + $sk + ' = [[' + $secretHex + ']]' + "`n") 1
Invoke-TextCase 'powershell variable password literal is flagged' $ps ('$' + $pk + ' = ' + $q + $passphrase + $q + "`n") 1
Invoke-TextCase 'powershell SecureString literal is flagged' $ps ('$' + $sk + ' = ConvertTo-SecureString ' + $q + $secretHex + $q + ' -AsPlainText -Force' + "`n") 1
Invoke-TextCase 'powershell typed parameter default literal is flagged' $ps ('param([string]$' + $pn + ' = ' + $q + $passphrase + $q + ')' + "`n") 1
Invoke-TextCase 'python keyword argument from os.environ is not flagged' $py ('connect(' + $pk + '=os.environ[' + $q + 'CIM_PW' + $q + '])' + "`n") 0
Invoke-TextCase 'python annotated password with an empty value is not flagged' $py ($pk + ': str = ' + $q + $q + "`n") 0
Invoke-TextCase 'powershell password from an env variable is not flagged' $ps ('$' + $pk + ' = $env:CIM_PW' + "`n") 0
Invoke-TextCase 'python password from a ${NAME} reference is not flagged' $py ($pk + ' = ' + $q + '${CIM_PW}' + $q + "`n") 0
Invoke-TextCase 'python secret with a changeme placeholder is not flagged' $py ($sk + ': str = ' + $q + 'changeme-changeme-1' + $q + "`n") 0
Invoke-TextCase 'python self password of one character is not flagged' $py ('self.' + $pk + ' = ' + $q + 'x' + $q + "`n") 0
Invoke-TextCase 'powershell SecureString from a variable is not flagged' $ps ('$' + $sk + ' = ConvertTo-SecureString $CIM_SECRET -AsPlainText -Force' + "`n") 0
# LR-03b fix S1, S2 and S4: subscript assignments, literal fallbacks of environment reads and tuples,
# and Go short declarations. The value is a mixed-case run-time string of 15 characters; keys are joined at run time.
$dq = [string][char]34
$fbVal = 'Qz' + 'Vb7' + 'mLp' + 'Ks9Ty' + 'Ra'
$dbKey = 'DB_' + 'PASSWORD'
$apiKey = 'api_' + 'key'
$hdrKey = 'x-api-' + 'key'
Invoke-TextCase 'python subscript password literal is flagged' $py ('cfg[' + $q + $pk + $q + '] = ' + $q + $fbVal + $q + "`n") 1
Invoke-TextCase 'python os.environ subscript literal is flagged' $py ('os.environ[' + $q + $dbKey + $q + '] = ' + $q + $fbVal + $q + "`n") 1
Invoke-TextCase 'javascript headers x-api-key subscript literal is flagged' 'stack/app/client.js' ('headers[' + $q + $hdrKey + $q + '] = ' + $q + $fbVal + $q + ';' + "`n") 1
Invoke-TextCase 'python subscript password from a variable is not flagged' $py ('cfg[' + $q + $pk + $q + '] = password_from_env' + "`n") 0
Invoke-TextCase 'python subscript read from os.environ is not flagged' $py ('x = os.environ[' + $q + $dbKey + $q + ']' + "`n") 0
Invoke-TextCase 'python os.environ.get fallback literal is flagged' $py ('os.environ.get(' + $q + $dbKey + $q + ', ' + $q + $fbVal + $q + ')' + "`n") 1
Invoke-TextCase 'python os.getenv fallback literal is flagged' $py ('os.getenv(' + $q + $dbKey + $q + ', ' + $q + $fbVal + $q + ')' + "`n") 1
Invoke-TextCase 'javascript process.env fallback literal is flagged' 'stack/app/client.js' ('const v = process.env.' + $dbKey + ' || ' + $q + $fbVal + $q + ';' + "`n") 1
Invoke-TextCase 'python tuple api_key literal is flagged' $py ('creds = (' + $q + $apiKey + $q + ', ' + $q + $fbVal + $q + ')' + "`n") 1
Invoke-TextCase 'python auth tuple literal is flagged' $py ('auth=(' + $q + 'user' + $q + ', ' + $q + $fbVal + $q + ')' + "`n") 1
Invoke-TextCase 'python getenv without a fallback is not flagged' $py ('os.getenv(' + $q + $dbKey + $q + ')' + "`n") 0
Invoke-TextCase 'python environ read without a fallback is not flagged' $py ('x = os.environ[' + $q + 'CIM_' + 'X' + $q + ']' + "`n") 0
Invoke-TextCase 'python tuple api_key with an unquoted value is not flagged' $py ('creds = (' + $q + $apiKey + $q + ', cfg_value)' + "`n") 0
Invoke-TextCase 'go short declaration password literal is flagged' 'stack/app/main.go' ($pk + ' := ' + $dq + $fbVal + $dq + "`n") 1
Invoke-TextCase 'go password:= literal is flagged' 'stack/app/main.go' ($pk + ':=' + $q + $fbVal + $q + "`n") 1
Invoke-TextCase 'go password from os.Getenv is not flagged' 'stack/app/main.go' ($pk + ' := os.Getenv(' + $dq + $dbKey + $dq + ')' + "`n") 0
# LR-03b fix S3: Docker secrets path settings. A _FILE, _PATH, _DIR or _FILENAME key with a path value is a reference,
# not a literal. A key or cert file with a 12+ token segment before the filename, and a value under a secret name, are judged as before.
Invoke-TextCase 'env file Docker secrets path is not flagged' 'deploy/app.env' 'MYSQL_PASSWORD_FILE=/run/secrets/x' 0
Invoke-TextCase 'Dockerfile ENV Docker secrets path is not flagged' 'Dockerfile' 'ENV MYSQL_PASSWORD_FILE=/run/secrets/x' 0
Invoke-TextCase 'YAML Docker secrets path is not flagged' 'deploy/values.yaml' 'MYSQL_PASSWORD_FILE: /run/secrets/mysql_password' 0
Invoke-TextCase 'compose list Docker secrets path is not flagged' 'deploy/compose.yaml' "    environment:`n      - MYSQL_PASSWORD_FILE=/run/secrets/x`n" 0
Invoke-TextCase 'python Docker secrets path assignment is not flagged' 'stack/app/settings.py' "MYSQL_PASSWORD_FILE = '/run/secrets/x'`n" 0
Invoke-TextCase 'python getenv Docker secrets path fallback is not flagged' 'stack/app/settings.py' "PW = os.getenv('MYSQL_PASSWORD_FILE', '/run/secrets/x')`n" 0
Invoke-TextCase 'MYSQL_PASSWORD with a mixed run-time value is flagged twice' 'deploy/app.env' ('MYSQL_PASSWORD=' + $fbVal + "`n") 2
Invoke-TextCase 'MYSQL_PASSWORD_FILE with a mixed run-time value and no leading slash is flagged' 'deploy/app.env' ('MYSQL_PASSWORD_FILE=' + $fbVal + "`n") 1
Invoke-TextCase 'cert path with a 12+ character token segment is flagged' 'deploy/app.env' ('CIMWIKI_CERT=/run/' + $fbVal + '/wiki.key' + "`n") 1
[Console]::Out.WriteLine('test-check-repo: cases use a copy of the repository')
foreach ($failure in $failures) { [Console]::Out.WriteLine("test-check-repo: FAIL $failure") }
$status = if ($failures.Count -eq 0) { 'pass' } else { 'fail' }
[Console]::Out.WriteLine("status=$status cases=$cases failures=$($failures.Count)")
if ($failures.Count -gt 0) { exit 1 }
exit 0
