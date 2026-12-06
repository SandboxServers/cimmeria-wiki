# Throwaway MediaWiki stack for P0 and P1 (WB-09). Docker on this workstation, loopback ports only.
# Usage: stack.ps1 fetch | up [-Overlay <names>] [-ComposeOverride <file>] | accounts | status | down | checkpoint <dir> | restore <path>
# checkpoint writes <dir>\db.sql.gz and <dir>\images.tar.gz. restore takes such a directory, or one *.sql.gz
# file for the database only (WB-18b, ruling 1). The Moderation stash is inside both (ruling 2).
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('fetch', 'up', 'accounts', 'status', 'down', 'checkpoint', 'restore')]
    [string]$Command,
    [string[]]$Overlay = @(),
    [string]$ComposeOverride,
    [Parameter(Position = 1)]
    [string]$Path
)

$ErrorActionPreference = 'Stop'
$StackDir = Split-Path -Parent $PSCommandPath
$WorktreeDir = Split-Path -Parent $StackDir
$LockPath = Join-Path $StackDir 'versions.lock.json'
$ComposePath = Join-Path $StackDir 'compose.yaml'
$BucketOverridePath = Join-Path $StackDir 'compose.bucket.yaml'
$StateDir = Join-Path $StackDir 'state'
$EnvPath = Join-Path $StateDir '.env'
$StackJsonPath = Join-Path $StateDir 'stack.json'
$AccountsPath = Join-Path $StateDir 'accounts.json'
$LogDir = Join-Path $StateDir 'logs'
$Project = 'cimwiki-' + ((Split-Path -Leaf $WorktreeDir).ToLowerInvariant() -replace '[^a-z0-9_-]', '-')
$CheckpointsDir = Join-Path $StateDir 'checkpoints'
# Names inside a checkpoint directory (WB-18b, ruling 1).
$CheckpointDbName = 'db.sql.gz'
$CheckpointImagesName = 'images.tar.gz'
# Compose override for up (WB-18c). Holds the override path relative to stack/, or is absent.
$OverrideRecordPath = Join-Path $StateDir 'compose-override.txt'
$RegistryEnvPath = Join-Path $StateDir 'release\registry.env'

# C4 test roles. Groups are comma-separated for createAndPromote --custom-groups.
$Roles = @(
    [pscustomobject]@{ Role = 'user'; Username = 'P0 User'; Groups = '' },
    [pscustomobject]@{ Role = 'autoconfirmed'; Username = 'P0 Autoconfirmed'; Groups = 'p0-autoconfirm' },
    [pscustomobject]@{ Role = 'trusted'; Username = 'P0 Trusted'; Groups = 'p0-autoconfirm,trusted' },
    [pscustomobject]@{ Role = 'moderator'; Username = 'P0 Moderator'; Groups = 'p0-autoconfirm,moderator' },
    [pscustomobject]@{ Role = 'sysop'; Username = 'P0 Sysop'; Groups = 'p0-autoconfirm,sysop' },
    [pscustomobject]@{ Role = 'import-bot'; Username = 'P0 Import bot'; Groups = 'import-bot' },
    [pscustomobject]@{ Role = 'sync-bot'; Username = 'P0 Sync bot'; Groups = 'sync-bot' },
    [pscustomobject]@{ Role = 'publisher'; Username = 'P0 Publisher'; Groups = 'ai-agent' },
    [pscustomobject]@{ Role = 'feedback-bot'; Username = 'P0 Feedback bot'; Groups = 'feedback-bot' }
)
$BotGrants = 'basic,highvolume,editpage,editprotected,createeditmovepage,uploadfile,uploadeditmovefile,patrol,rollback,editinterface,editsiteconfig,cimwiki-records,cimwiki-review,cimwiki-agentpages,cimwiki-sync,cimwiki-generated'
# p1-bucket test fixture only (WB-16). A privileged maintenance account that does not exist in production.
# Its group and rights are defined in stack/overlays/p1-bucket.php. Added by accounts only while p1-bucket is active.
$P1MaintRole = [pscustomobject]@{ Role = 'p1-maint'; Username = 'P1 Maintenance'; Groups = 'p1-maint'; Grants = 'basic,createeditmovepage,delete,cimwiki-records' }

function Get-Lock {
    return Get-Content -LiteralPath $LockPath -Raw | ConvertFrom-Json
}

function New-HexSecret([int]$Bytes) {
    $buf = [System.Security.Cryptography.RandomNumberGenerator]::GetBytes($Bytes)
    return -join ($buf | ForEach-Object { $_.ToString('x2') })
}

function Get-FreePort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port
    $listener.Stop()
    return $port
}

function Read-EnvFile {
    $map = @{}
    if (Test-Path -LiteralPath $EnvPath -PathType Leaf) {
        foreach ($line in (Get-Content -LiteralPath $EnvPath)) {
            if ($line -match '^([A-Z0-9_]+)=(.*)$') { $map[$Matches[1]] = $Matches[2] }
        }
    }
    return $map
}

function Write-EnvFile([hashtable]$Map) {
    $lines = @($Map.Keys | Sort-Object | ForEach-Object { "$_=$($Map[$_])" })
    [IO.File]::WriteAllText($EnvPath, (($lines -join "`n") + "`n"))
}

# True when the p1-bucket overlay is active. up copies the overlays into state/overlays-active first.
function Test-BucketOverlay {
    return (Test-Path -LiteralPath (Join-Path $StateDir 'overlays-active\p1-bucket.php') -PathType Leaf)
}

# Full path of the compose override recorded by up, or $null when none is recorded.
function Get-OverrideFile {
    if (-not (Test-Path -LiteralPath $OverrideRecordPath -PathType Leaf)) { return $null }
    return Join-Path $StackDir (Get-Content -LiteralPath $OverrideRecordPath -Raw).Trim()
}

# Checks -ComposeOverride and returns its path relative to stack/. The file must exist under stack/.
function Resolve-OverrideRelPath([string]$Given) {
    $full = [IO.Path]::GetFullPath([IO.Path]::Combine((Get-Location).Path, $Given))
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { throw "compose override not found: $Given" }
    $prefix = $StackDir.TrimEnd('\') + '\'
    if (-not $full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { throw "compose override must be a file under stack/: $Given" }
    return $full.Substring($prefix.Length)
}

# Compose project flags. compose.bucket.yaml joins only while p1-bucket is active; the base stack is unchanged.
# While an override is recorded, its file joins, and registry.env joins as an env file when it exists.
function Get-ComposeFlags {
    $flags = @('-p', $Project, '--project-directory', $StackDir, '-f', $ComposePath)
    if (Test-BucketOverlay) { $flags += @('-f', $BucketOverridePath) }
    $override = Get-OverrideFile
    if ($override) {
        $flags += @('-f', $override)
        if (Test-Path -LiteralPath $RegistryEnvPath -PathType Leaf) { $flags += @('--env-file', $RegistryEnvPath) }
    }
    return $flags
}

# Runs docker compose for this project and returns its output lines. Throws on a non-zero exit.
function Invoke-ComposeRaw {
    param([Parameter(Mandatory = $true)][string[]]$Rest)
    $out = @(& docker compose @(Get-ComposeFlags) --env-file $EnvPath @Rest 2>&1 | ForEach-Object { "$_" })
    if ($LASTEXITCODE -ne 0) {
        $out | Select-Object -Last 20 | Out-Host
        throw "docker compose $($Rest[0]) failed (exit $LASTEXITCODE)"
    }
    return $out
}

# Runs a command in the web container as www-data and returns the exit code and output.
function Invoke-WebExec([string[]]$Command) {
    $out = @(& docker compose @(Get-ComposeFlags) --env-file $EnvPath exec -T --user www-data web @Command 2>&1 | ForEach-Object { "$_" })
    return [pscustomobject]@{ Code = $LASTEXITCODE; Out = $out }
}

function Get-SiteInfo([string]$WikiUrl) {
    if (-not $WikiUrl) { return $null }
    $uri = $WikiUrl.TrimEnd('/') + '/api.php?action=query&meta=siteinfo&siprop=general&format=json'
    try {
        $resp = Invoke-WebRequest -Uri $uri -UseBasicParsing -NoProxy -TimeoutSec 10
        if ([int]$resp.StatusCode -ne 200) { return $null }
        return ($resp.Content | ConvertFrom-Json).query.general
    } catch {
        return $null
    }
}

# True when the wiki database already has MediaWiki tables (an earlier up installed them).
# Reads the db container with its own environment, so no secret is written to the command line.
function Test-WikiInstalled {
    $out = @(& docker compose @(Get-ComposeFlags) --env-file $EnvPath exec -T db sh -c 'mariadb -N -B -u wiki -p"$MARIADB_PASSWORD" wiki -e "SHOW TABLES"' 2>&1 | ForEach-Object { "$_" })
    if ($LASTEXITCODE -ne 0) { return $false }
    return (@($out | ForEach-Object { $_.Trim() }) -contains 'page')
}

function Wait-Until([scriptblock]$Check, [int]$TimeoutSeconds, [string]$What) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (& $Check) { return }
        Start-Sleep -Seconds 2
    }
    throw "timed out waiting for $What"
}

function Invoke-Fetch {
    $lock = Get-Lock
    $vendor = Join-Path $StackDir 'vendor'
    New-Item -ItemType Directory -Force -Path $vendor | Out-Null
    foreach ($prop in $lock.extensions.PSObject.Properties) {
        $name = $prop.Name
        $ext = $prop.Value
        $target = Join-Path $vendor $name
        if (Test-Path -LiteralPath (Join-Path $target '.git')) {
            $head = (git -C $target rev-parse HEAD).Trim()
            if ($head -eq $ext.commit) {
                Write-Output "fetch $name ok commit=$head cached=1"
                continue
            }
            Remove-Item -Recurse -Force -LiteralPath $target
        }
        git clone --quiet --filter=blob:none --no-checkout $ext.repo $target
        if ($LASTEXITCODE -ne 0) { throw "fetch $name failed: clone" }
        git -C $target fetch --quiet origin $ext.commit
        git -C $target checkout --quiet --detach $ext.commit
        if ($LASTEXITCODE -ne 0) { throw "fetch $name failed: checkout $($ext.commit)" }
        $head = (git -C $target rev-parse HEAD).Trim()
        if ($head -ne $ext.commit) { throw "fetch $name failed: HEAD $head" }
        Write-Output "fetch $name ok commit=$head cached=0"
    }
}

function Invoke-Up {
    $overrideRel = if ($ComposeOverride) { Resolve-OverrideRelPath $ComposeOverride } else { $null }
    $lock = Get-Lock
    foreach ($prop in $lock.extensions.PSObject.Properties) {
        if (-not (Test-Path -LiteralPath (Join-Path $StackDir "vendor\$($prop.Name)\.git"))) {
            throw "vendor/$($prop.Name) is missing; run stack.ps1 fetch first"
        }
    }
    $names = @($Overlay | ForEach-Object { $_ -split ',' } | Where-Object { $_ })
    foreach ($n in $names) {
        if ($n -notmatch '^[a-z0-9-]+$') { throw "bad overlay name: $n" }
        if (-not (Test-Path -LiteralPath (Join-Path $StackDir "overlays\$n.php") -PathType Leaf)) {
            throw "overlay not found: overlays/$n.php"
        }
    }

    foreach ($d in @('state', 'state\flags', 'state\logs', 'state\checkpoints', 'state\overlays-active')) {
        New-Item -ItemType Directory -Force -Path (Join-Path $StackDir $d) | Out-Null
    }
    # up without -ComposeOverride drops an override recorded by an earlier up.
    if ($overrideRel) {
        [IO.File]::WriteAllText($OverrideRecordPath, $overrideRel + "`n")
    } else {
        Remove-Item -LiteralPath $OverrideRecordPath -Force -ErrorAction SilentlyContinue
    }
    $active = Join-Path $StateDir 'overlays-active'
    Get-ChildItem -LiteralPath $active -Force | Remove-Item -Force
    foreach ($n in $names) {
        Copy-Item -LiteralPath (Join-Path $StackDir "overlays\$n.php") -Destination (Join-Path $active "$n.php")
    }

    $map = Read-EnvFile
    foreach ($k in @('CIMWIKI_DB_PASSWORD', 'CIMWIKI_DB_ROOT_PASSWORD', 'CIMWIKI_ADMIN_PASSWORD')) {
        if (-not $map[$k]) { $map[$k] = New-HexSecret 24 }
    }
    if (-not $map['CIMWIKI_SECRET_KEY']) { $map['CIMWIKI_SECRET_KEY'] = New-HexSecret 32 }
    # Bucket's own DB account password (WB-16 stack fix). Written only while p1-bucket is active.
    if (Test-BucketOverlay) {
        if (-not $map['CIMWIKI_BUCKET_DB_PASSWORD']) { $map['CIMWIKI_BUCKET_DB_PASSWORD'] = New-HexSecret 24 }
    } else {
        $map.Remove('CIMWIKI_BUCKET_DB_PASSWORD')
    }
    if (-not $map['WIKI_PORT']) { $map['WIKI_PORT'] = [string](Get-FreePort) }
    if (-not $map['FILES_PORT'] -or $map['FILES_PORT'] -eq $map['WIKI_PORT']) {
        $files = [string](Get-FreePort)
        while ($files -eq $map['WIKI_PORT']) { $files = [string](Get-FreePort) }
        $map['FILES_PORT'] = $files
    }
    $map['CIMWIKI_SERVER'] = "http://127.0.0.1:$($map['WIKI_PORT'])"
    $map['WEB_IMAGE'] = "cimwiki-web-$($Project):local"
    $map['MARIADB_IMAGE'] = [string]$lock.mariadb_image
    $map['NGINX_IMAGE'] = [string]$lock.nginx_image
    Write-EnvFile $map

    Invoke-ComposeRaw @('up', '-d', '--build') | Out-Host
    $dbId = (Invoke-ComposeRaw @('ps', '-q', 'db') | Select-Object -First 1).Trim()
    Wait-Until -TimeoutSeconds 180 -What 'database health' -Check {
        (docker inspect -f '{{.State.Health.Status}}' $dbId 2>$null) -eq 'healthy'
    }

    $server = $map['CIMWIKI_SERVER']
    $installLog = Join-Path $LogDir 'install.log'
    # Install only once: a database that already has MediaWiki tables is kept and only update.php runs.
    if (Test-WikiInstalled) {
        $installPath = 'existing'
        Write-Output 'install status=skipped reason=already-installed'
    } else {
        $install = Invoke-WebExec @('php', 'maintenance/run.php', 'installPreConfigured')
        [IO.File]::WriteAllText($installLog, (($install.Out) -join "`n"))
        if ($install.Code -ne 0) {
            throw "install failed at step installPreConfigured (exit $($install.Code)); see $installLog"
        }
        $installPath = 'installPreConfigured'
    }

    $update = Invoke-WebExec @('php', 'maintenance/update.php', '--quick')
    [IO.File]::WriteAllText((Join-Path $LogDir 'update.log'), (($update.Out) -join "`n"))
    if ($update.Code -ne 0) { throw "update.php --quick failed (exit $($update.Code)); see $(Join-Path $LogDir 'update.log')" }

    # Bucket's DB account needs the bucket_* tables that update.php just created. Idempotent; no secret on the command line.
    if (Test-BucketOverlay) {
        Invoke-ComposeRaw @('exec', '-T', 'db', 'sh', '/cimwiki/bucket-account.sh') | Out-Null
        Write-Output 'bucket-account status=ok user=bucket'
    }

    Wait-Until -TimeoutSeconds 180 -What 'siteinfo' -Check { $null -ne (Get-SiteInfo $server) }
    $general = Get-SiteInfo $server

    $expectedGenerator = 'MediaWiki ' + [string]$lock.mediawiki_version
    if ([string]$general.generator -ne $expectedGenerator) {
        Write-Warning "siteinfo generator '$($general.generator)' differs from the lock value '$expectedGenerator'"
    }

    $info = [ordered]@{
        project = $Project
        wiki_url = $server
        files_url = "http://127.0.0.1:$($map['FILES_PORT'])"
        wiki_port = [int]$map['WIKI_PORT']
        files_port = [int]$map['FILES_PORT']
        generator = [string]$general.generator
        mediawiki_version = [string]$lock.mediawiki_version
        install_path = $installPath
        overlays = @($names)
    }
    [IO.File]::WriteAllText($StackJsonPath, (($info | ConvertTo-Json) + "`n"))
    Write-Output "up status=ok project=$Project install=$installPath generator=$($general.generator)"
}

function Invoke-Accounts {
    $map = Read-EnvFile
    if (-not (Test-Path -LiteralPath $StackJsonPath -PathType Leaf)) { throw 'stack is not up; run stack.ps1 up' }
    if (Test-Path -LiteralPath $AccountsPath -PathType Leaf) {
        Write-Output "accounts status=exists path=state/accounts.json (run down and up to rotate)"
        return
    }
    if (-not (Get-SiteInfo $map['CIMWIKI_SERVER'])) { throw 'wiki is not answering; run stack.ps1 status' }

    $accounts = [ordered]@{}
    $roles = @($Roles)
    if (Test-BucketOverlay) { $roles += $P1MaintRole }
    foreach ($r in $roles) {
        $accountPw = New-HexSecret 24
        $create = @('php', 'maintenance/createAndPromote.php', '--force')
        if ($r.Groups) { $create += @('--custom-groups', $r.Groups) }
        $create += @($r.Username, $accountPw)
        $made = Invoke-WebExec $create
        if ($made.Code -ne 0) { throw "createAndPromote failed for role $($r.Role) (exit $($made.Code))" }

        $botPw = New-HexSecret 24
        $grants = if ($r.Grants) { $r.Grants } else { $BotGrants }
        $bot = Invoke-WebExec @('php', 'maintenance/createBotPassword.php', '--appid', 'p0', '--grants', $grants, $r.Username, $botPw)
        if ($bot.Code -ne 0) { throw "createBotPassword failed for role $($r.Role) (exit $($bot.Code))" }
        $accounts[$r.Role] = [ordered]@{
            username = $r.Username
            login = "$($r.Username)@p0"
            password = $botPw
        }
        Write-Output "account role=$($r.Role) ok"
    }
    [IO.File]::WriteAllText($AccountsPath, (($accounts | ConvertTo-Json -Depth 3) + "`n"))
    Write-Output "accounts status=ok roles=$($accounts.Count)"
}

function Invoke-Status {
    $url = '-'
    $up = $false
    if (Test-Path -LiteralPath $StackJsonPath -PathType Leaf) {
        $cfg = Get-Content -LiteralPath $StackJsonPath -Raw | ConvertFrom-Json
        $url = [string]$cfg.wiki_url
        $up = $null -ne (Get-SiteInfo $url)
    }
    $state = if ($up) { 'up' } else { 'down' }
    Write-Output "stack status=$state project=$Project wiki_url=$url"
    if ($up) { exit 0 } else { exit 1 }
}

function Invoke-Down {
    if (Test-Path -LiteralPath $EnvPath -PathType Leaf) {
        # registry.env is gone while an override is recorded: compose needs REG_PORT to parse the override.
        # A placeholder is set for this call only, and restored at once.
        $savedPort = $env:REG_PORT
        $placeholder = ($null -ne (Get-OverrideFile)) -and -not (Test-Path -LiteralPath $RegistryEnvPath -PathType Leaf)
        if ($placeholder) { $env:REG_PORT = '1' }
        try {
            # --profile '*' brings profile services (the bystander) into the down, so none of them survives it.
            Invoke-ComposeRaw @('--profile', '*', 'down', '-v', '--rmi', 'local') | Out-Host
        } finally {
            $env:REG_PORT = $savedPort
        }
    } else {
        Write-Output 'down: no state/.env; nothing to compose down'
    }
    if (Test-Path -LiteralPath $StateDir) {
        Remove-Item -Recurse -Force -LiteralPath $StateDir
    }
    Write-Output "stack status=down project=$Project wiki_url=-"
}

function Assert-StackUp {
    if (-not (Test-Path -LiteralPath $EnvPath -PathType Leaf)) { throw 'stack is not up; run stack.ps1 up' }
}

# checkpoint <dir>: dumps the wiki database (Moderation and UploadStash tables included) and the whole
# images volume (temp/ included) into <dir>. Files leave the containers with docker compose cp.
function Invoke-Checkpoint {
    Assert-StackUp
    if (-not $Path) { throw 'checkpoint needs a directory: stack.ps1 checkpoint <dir>' }
    $dir = [IO.Path]::GetFullPath($Path)
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $dbOut = Join-Path $dir $CheckpointDbName
    $imagesOut = Join-Path $dir $CheckpointImagesName
    if ((Test-Path -LiteralPath $dbOut) -or (Test-Path -LiteralPath $imagesOut)) {
        throw "checkpoint directory already holds a checkpoint; use an empty directory: $dir"
    }

    # Runs in db with its own environment, so the password never reaches the command line.
    $dump = 'MYSQL_PWD="$MARIADB_PASSWORD" mariadb-dump --single-transaction --quick --no-tablespaces -u wiki wiki > /tmp/cimwiki-checkpoint.sql && gzip -f /tmp/cimwiki-checkpoint.sql && gzip -t /tmp/cimwiki-checkpoint.sql.gz'
    try {
        Invoke-ComposeRaw @('exec', '-T', 'db', 'sh', '-c', $dump) | Out-Null
        Invoke-ComposeRaw @('cp', 'db:/tmp/cimwiki-checkpoint.sql.gz', $dbOut) | Out-Null
    } finally {
        Invoke-ComposeRaw @('exec', '-T', 'db', 'rm', '-f', '/tmp/cimwiki-checkpoint.sql.gz') | Out-Null
    }

    $tar = Invoke-WebExec @('sh', '-c', 'tar -C /var/www/html -czf /tmp/cimwiki-checkpoint-images.tar.gz images && tar -tzf /tmp/cimwiki-checkpoint-images.tar.gz > /dev/null')
    try {
        if ($tar.Code -ne 0) { $tar.Out | Select-Object -Last 10 | Out-Host; throw "images archive failed (exit $($tar.Code))" }
        Invoke-ComposeRaw @('cp', 'web:/tmp/cimwiki-checkpoint-images.tar.gz', $imagesOut) | Out-Null
    } finally {
        Invoke-ComposeRaw @('exec', '-T', 'web', 'rm', '-f', '/tmp/cimwiki-checkpoint-images.tar.gz') | Out-Null
    }
    Write-Output "checkpoint status=ok dir=$dir files=$CheckpointDbName,$CheckpointImagesName"
}

# restore <dir>|<file.sql.gz>: stops web, reloads the database as root and (for a directory) refills the
# images volume. Starts web again, so the running image is kept. Binary data never passes through a pipe.
function Invoke-Restore {
    Assert-StackUp
    if (-not $Path) { throw 'restore needs a checkpoint: stack.ps1 restore <dir> or stack.ps1 restore <file.sql.gz>' }
    $src = [IO.Path]::GetFullPath($Path)
    if (Test-Path -LiteralPath $src -PathType Container) {
        $dbFile = Join-Path $src $CheckpointDbName
        $imagesFile = Join-Path $src $CheckpointImagesName
        if (-not ((Test-Path -LiteralPath $dbFile -PathType Leaf) -and (Test-Path -LiteralPath $imagesFile -PathType Leaf))) {
            throw "restore directory needs $CheckpointDbName and $CheckpointImagesName, not found in $src"
        }
        $withImages = $true
    } elseif ((Test-Path -LiteralPath $src -PathType Leaf) -and ($src -like '*.sql.gz')) {
        $dbFile = $src
        $withImages = $false
    } else {
        throw "restore takes a checkpoint directory or a *.sql.gz file: $src"
    }
    $envMap = Read-EnvFile

    Invoke-ComposeRaw @('stop', 'web') | Out-Host
    Invoke-ComposeRaw @('cp', $dbFile, 'db:/tmp/cimwiki-restore.sql.gz') | Out-Null
    $load = 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -u root -e "DROP DATABASE wiki; CREATE DATABASE wiki" && gzip -dc /tmp/cimwiki-restore.sql.gz > /tmp/cimwiki-restore.sql && MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -u root wiki < /tmp/cimwiki-restore.sql; rc=$?; rm -f /tmp/cimwiki-restore.sql /tmp/cimwiki-restore.sql.gz; exit $rc'
    Invoke-ComposeRaw @('exec', '-T', 'db', 'sh', '-c', $load) | Out-Null

    if ($withImages) {
        # The images archive reaches the run container through the /cimwiki/checkpoints mount (state/checkpoints).
        New-Item -ItemType Directory -Force -Path $CheckpointsDir | Out-Null
        $staged = Join-Path $CheckpointsDir 'restore-images.tar.gz'
        Copy-Item -LiteralPath $imagesFile -Destination $staged -Force
        try {
            $refill = 'find /var/www/html/images -mindepth 1 -delete && tar -C /var/www/html -xzf /cimwiki/checkpoints/restore-images.tar.gz'
            Invoke-ComposeRaw @('run', '--rm', '--no-deps', '--entrypoint', 'sh', 'web', '-c', $refill) | Out-Null
        } finally {
            Remove-Item -LiteralPath $staged -Force -ErrorAction SilentlyContinue
        }
    }

    Invoke-ComposeRaw @('start', 'web') | Out-Null
    $server = [string]$envMap['CIMWIKI_SERVER']
    Wait-Until -TimeoutSeconds 180 -What 'siteinfo after restore' -Check { $null -ne (Get-SiteInfo $server) }
    Write-Output "restore status=ok source=$src images=$($withImages.ToString().ToLowerInvariant())"
}

if ($ComposeOverride -and $Command -ne 'up') { throw '-ComposeOverride is accepted only with up' }

switch ($Command) {
    'fetch' { Invoke-Fetch }
    'up' { Invoke-Up }
    'accounts' { Invoke-Accounts }
    'status' { Invoke-Status }
    'down' { Invoke-Down }
    'checkpoint' { Invoke-Checkpoint }
    'restore' { Invoke-Restore }
}
