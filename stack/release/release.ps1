# Local release registry, release image layer and promote check (WB-18a, contract C6/C10).
# Throwaway stack only: a registry:2 on loopback stands in for GHCR and the :live tag.
# Usage:
#   release.ps1 registry-up | registry-down
#   release.ps1 build -Version v1|v2 [-AllowTagBase]  (needs the stack up; writes stack/state/release/<v>/)
#   release.ps1 make -Version v1|v2      (manifest and ed25519-local signature)
#   release.ps1 promote -Version v1|v2 [-ManifestPath <f> -SigPath <f>] [-LocalOnly]
# promote refuses on any failure and moves :live only after every check passes.
# -LocalOnly (WB-19a) lets a pinned=false build through the pinned rule. It needs a loopback target, and it is the only waiver.
# BASE must be a digest-pinned local reference. -AllowTagBase builds from the mutable tag and records pinned=false.
# A digest base that does not build locally falls back to the local tag, pinned=false, build.log keeps the failure.
# The two path options exist for the contract test (tampered manifest, label mismatch).
# Keys, manifests and build contexts live in stack/state/ (gitignored). No secret is printed.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('registry-up', 'registry-down', 'build', 'make', 'promote')]
    [string]$Command,
    [ValidateSet('v1', 'v2')]
    [string]$Version,
    [string]$ManifestPath,
    [string]$SigPath,
    [switch]$AllowTagBase,
    [switch]$LocalOnly
)

$ErrorActionPreference = 'Stop'
$ReleaseDir = Split-Path -Parent $PSCommandPath
$StackDir = Split-Path -Parent $ReleaseDir
$WorktreeDir = Split-Path -Parent $StackDir
$Py = Join-Path $WorktreeDir '.venv\Scripts\python.exe'
$StateRelease = Join-Path $StackDir 'state\release'
$KeysDir = Join-Path $StackDir 'state\keys'
$RegEnvPath = Join-Path $StateRelease 'registry.env'
$RegCompose = Join-Path $ReleaseDir 'registry.yaml'
$StackEnvPath = Join-Path $StackDir 'state\.env'
$LockPath = Join-Path $StackDir 'versions.lock.json'
$CheckPath = Join-Path $WorktreeDir 'tools\release\check_promote.py'
$Repo = 'cimwiki-release'
# Compose project for the registry (WB-18a open point: differs from the R7 pattern; see the PR body).
$RegProject = 'cimwiki-' + ((Split-Path -Leaf $WorktreeDir).ToLowerInvariant() -replace '[^a-z0-9_-]', '-') + '-reg'
$AcceptManifest = 'application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.index.v1+json'

function Write-Utf8([string]$Path, [string]$Text) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Path) | Out-Null
    [IO.File]::WriteAllText($Path, $Text)
}

function Read-EnvMap([string]$Path) {
    $map = @{}
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        foreach ($line in (Get-Content -LiteralPath $Path)) {
            if ($line -match '^([A-Z0-9_]+)=(.*)$') { $map[$Matches[1]] = $Matches[2] }
        }
    }
    return $map
}

# Runs a native command and returns its exit code and output lines. Never throws on a non-zero exit.
function Invoke-Native([string]$Exe, [string[]]$Arguments) {
    $out = @(& $Exe @Arguments 2>&1 | ForEach-Object { "$_" })
    return [pscustomobject]@{ Code = $LASTEXITCODE; Out = $out }
}

# Runs the venv python from the worktree root, so that wikilib imports resolve.
function Invoke-Py([string[]]$Arguments) {
    Push-Location $WorktreeDir
    try {
        return Invoke-Native $Py $Arguments
    } finally {
        Pop-Location
    }
}

function Get-FreePort {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    $listener.Start()
    $port = ([System.Net.IPEndPoint]$listener.LocalEndpoint).Port
    $listener.Stop()
    return $port
}

function Get-RegistryPort {
    $map = Read-EnvMap $RegEnvPath
    if (-not $map['REG_PORT']) { throw 'registry is not up; run release.ps1 registry-up' }
    return [int]$map['REG_PORT']
}

function Invoke-RegCompose([string[]]$Rest) {
    $res = Invoke-Native 'docker' (@('compose', '-p', $RegProject, '-f', $RegCompose, '--env-file', $RegEnvPath) + $Rest)
    if ($res.Code -ne 0) {
        $res.Out | Select-Object -Last 20 | Out-Host
        throw "docker compose $($Rest[0]) failed for the registry (exit $($res.Code))"
    }
    return $res.Out
}

function Get-PushDigest([string[]]$Out) {
    $m = [regex]::Match(($Out -join "`n"), 'digest: (sha256:[0-9a-f]{64})')
    if (-not $m.Success) { throw 'docker push printed no digest' }
    return $m.Groups[1].Value
}

# The digest the local registry reports for a tag (Docker-Content-Digest), read over loopback HTTP.
function Get-RegistryDigest([string]$Tag) {
    $uri = "http://127.0.0.1:$(Get-RegistryPort)/v2/$Repo/manifests/$Tag"
    $resp = Invoke-WebRequest -Uri $uri -Method Head -Headers @{ Accept = $AcceptManifest } -UseBasicParsing -NoProxy -TimeoutSec 10
    $digest = [string]($resp.Headers['Docker-Content-Digest'] | Select-Object -First 1)
    if ($digest -notmatch '^sha256:[0-9a-f]{64}$') { throw "registry gave no digest for tag $Tag" }
    return $digest
}

function Invoke-RegistryUp {
    $map = Read-EnvMap $RegEnvPath
    $port = if ($map['REG_PORT']) { [int]$map['REG_PORT'] } else { Get-FreePort }
    Write-Utf8 $RegEnvPath "REG_PORT=$port`n"
    Invoke-RegCompose @('up', '-d') | Out-Host
    $url = "http://127.0.0.1:$port/v2/"
    $deadline = (Get-Date).AddSeconds(60)
    $up = $false
    while (-not $up -and (Get-Date) -lt $deadline) {
        try {
            $up = (Invoke-WebRequest -Uri $url -UseBasicParsing -NoProxy -TimeoutSec 5).StatusCode -eq 200
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    if (-not $up) { throw 'registry did not answer on loopback within 60 seconds' }
    Write-Output "registry-up status=ok project=$RegProject registry=127.0.0.1:$port"
}

function Invoke-RegistryDown {
    if (Test-Path -LiteralPath $RegEnvPath -PathType Leaf) {
        Invoke-RegCompose @('down', '-v') | Out-Host
        Write-Output "registry-down status=ok project=$RegProject"
        return
    }
    # registry.env is gone, but the registry project may still run. Compose needs REG_PORT to parse
    # registry.yaml, so a placeholder is set for this process only. down -v removes the project by label.
    Write-Output "registry-down: no registry.env; composing down project $RegProject with a placeholder port"
    $savedPort = $env:REG_PORT
    $env:REG_PORT = '1'
    try {
        $res = Invoke-Native 'docker' @('compose', '-p', $RegProject, '-f', $RegCompose, 'down', '-v')
    } finally {
        $env:REG_PORT = $savedPort
    }
    $res.Out | Select-Object -Last 20 | Out-Host
    if ($res.Code -ne 0) { throw "docker compose down failed for the registry (exit $($res.Code))" }
    Write-Output "registry-down status=ok project=$RegProject"
}

function Invoke-Build {
    $stackMap = Read-EnvMap $StackEnvPath
    if (-not $stackMap['WEB_IMAGE']) { throw 'stack is not up; run stack.ps1 up first' }
    $webImage = $stackMap['WEB_IMAGE']
    $inspect = Invoke-Native 'docker' @('image', 'inspect', '--format', '{{.Id}}', $webImage)
    if ($inspect.Code -ne 0) { throw "web image $webImage is missing; run stack.ps1 up" }
    # Repository name without the tag. Split at the last ':' after the last '/', so a host:port registry keeps its port.
    $slash = $webImage.LastIndexOf('/')
    $colon = $webImage.LastIndexOf(':')
    $repoName = if ($colon -gt $slash) { $webImage.Substring(0, $colon) } else { $webImage }
    # A digest-pinned local reference. Under the containerd image store, FROM <bare image ID> does not resolve.
    $digestRun = Invoke-Native 'docker' @('image', 'inspect', '--format', '{{json .RepoDigests}}', $webImage)
    if ($digestRun.Code -ne 0) { $digestRun.Out | Select-Object -Last 10 | Out-Host; throw "docker image inspect (RepoDigests) failed for $webImage" }
    $pinned = @(([string]$digestRun.Out[0] | ConvertFrom-Json) | Where-Object { $_ -like "$repoName@sha256:*" })
    if ($pinned.Count -gt 0) {
        $base = [string]$pinned[0]
        $basePinned = $true
    } elseif ($AllowTagBase) {
        $base = $webImage
        $basePinned = $false
    } else {
        throw "web image $webImage has no RepoDigests, so BASE would be the mutable tag. Push or pull it by digest, or pass -AllowTagBase (recorded as pinned=false)"
    }
    $commit = (Invoke-Native 'git' @('-C', $WorktreeDir, 'rev-parse', 'HEAD')).Out[0].Trim()
    if ($commit -notmatch '^[0-9a-f]{40}$') { throw 'git rev-parse HEAD gave no commit' }

    # P0 bundle and data export. v2 adds the probe schema and sets needs-update-php.
    $probe = if ($Version -eq 'v2') { '1' } else { '0' }
    $needs = if ($Version -eq 'v2') { 'true' } else { 'false' }
    $bundle = [ordered]@{ pages = [ordered]@{
        'Template:P0 probe' = "P0 probe template $Version"
        'Module:P0 probe' = "-- P0 probe $Version`nreturn {}"
    } }
    $data = [ordered]@{ version = $Version; records = [ordered]@{ 'Record:P0/1' = "P0 record $Version" } }

    $dir = Join-Path $StateRelease $Version
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Copy-Item -LiteralPath (Join-Path $ReleaseDir 'Dockerfile.release') -Destination $dir -Force
    # Hooks (WB-18b): Dockerfile.release COPYs hooks/ from the build context.
    $hooksDir = Join-Path $dir 'hooks'
    if (Test-Path -LiteralPath $hooksDir) { Remove-Item -LiteralPath $hooksDir -Recurse -Force }
    Copy-Item -LiteralPath (Join-Path $ReleaseDir 'hooks') -Destination $hooksDir -Recurse -Force
    $bundlePath = Join-Path $dir 'bundle.json'
    $dataPath = Join-Path $dir 'data-export.json'
    Write-Utf8 $bundlePath ((ConvertTo-Json -Compress -Depth 6 $bundle) + "`n")
    Write-Utf8 $dataPath ((ConvertTo-Json -Compress -Depth 6 $data) + "`n")
    $bundleSha = (Get-FileHash -Algorithm SHA256 -LiteralPath $bundlePath).Hash.ToLowerInvariant()
    $dataSha = (Get-FileHash -Algorithm SHA256 -LiteralPath $dataPath).Hash.ToLowerInvariant()

    $port = Get-RegistryPort
    $ref = "127.0.0.1:$port/$($Repo):$Version"
    # Output of every failed attempt goes to build.log beside build.json, so the reason is kept.
    $buildLog = Join-Path $dir 'build.log'
    function Get-BuildArgs([string]$BaseRef) {
        return @(
            'build', '-f', (Join-Path $dir 'Dockerfile.release'), '-t', $ref,
            '--build-arg', "BASE=$BaseRef",
            '--build-arg', "PROBE=$probe",
            '--build-arg', "BUNDLE_SHA256=$bundleSha",
            '--build-arg', "DATA_SHA256=$dataSha",
            '--build-arg', "DATA_VERSION=$Version",
            '--build-arg', "NEEDS_UPDATE_PHP=$needs",
            '--build-arg', "SOURCE_COMMIT=$commit",
            $dir
        )
    }
    $buildFallback = $null
    $built = Invoke-Native 'docker' (Get-BuildArgs $base)
    if ($built.Code -ne 0) {
        Write-Utf8 $buildLog (($built.Out -join "`n") + "`n")
        if (-not $basePinned) { $built.Out | Select-Object -Last 30 | Out-Host; throw "docker build failed for $Version (output in build.log)" }
        # Local-only fallback (WB-18b ruling): the digest form does not build on this host, so the mutable tag of
        # the same local web image is used and the release is recorded as pinned=false. CI stays digest-pinned.
        $buildFallback = "digest base $base did not build locally (output in build.log); tag base $webImage used"
        Write-Output "build note: $buildFallback"
        $base = $webImage
        $basePinned = $false
        $built = Invoke-Native 'docker' (Get-BuildArgs $base)
        if ($built.Code -ne 0) {
            Add-Content -LiteralPath $buildLog -Value (($built.Out -join "`n") + "`n")
            $built.Out | Select-Object -Last 30 | Out-Host
            throw "docker build failed for $Version with the digest and the tag base (output in build.log)"
        }
    }
    $pushed = Invoke-Native 'docker' @('push', $ref)
    if ($pushed.Code -ne 0) { $pushed.Out | Select-Object -Last 20 | Out-Host; throw "docker push failed for $Version" }
    $digest = Get-PushDigest $pushed.Out

    $record = [ordered]@{
        version = $Version; ref = $ref; digest = $digest; base = $base; source_commit = $commit
        bundle_sha256 = $bundleSha; data_sha256 = $dataSha; data_version = $Version
        needs_update_php = ($needs -eq 'true'); pinned = $basePinned; base_fallback = $buildFallback
    }
    Write-Utf8 (Join-Path $dir 'build.json') ((ConvertTo-Json -Depth 4 $record) + "`n")
    $pinnedText = $basePinned.ToString().ToLowerInvariant()
    Write-Output "build status=ok version=$Version digest=$digest pinned=$pinnedText"
}

function Get-ReleaseKeys {
    $priv = Join-Path $KeysDir 'release.key.pem'
    $pub = Join-Path $KeysDir 'release.pub.pem'
    if (-not ((Test-Path -LiteralPath $priv -PathType Leaf) -and (Test-Path -LiteralPath $pub -PathType Leaf))) {
        New-Item -ItemType Directory -Force -Path $KeysDir | Out-Null
        $code = 'import sys; from pathlib import Path; from wikilib.signing import generate_ed25519; p, q = generate_ed25519(); Path(sys.argv[1]).write_bytes(p); Path(sys.argv[2]).write_bytes(q)'
        $gen = Invoke-Py @('-c', $code, $priv, $pub)
        if ($gen.Code -ne 0) { $gen.Out | Out-Host; throw 'ed25519 key generation failed' }
    }
    return [pscustomobject]@{ Private = $priv; Public = $pub }
}

function Invoke-Make {
    $dir = Join-Path $StateRelease $Version
    $buildPath = Join-Path $dir 'build.json'
    if (-not (Test-Path -LiteralPath $buildPath -PathType Leaf)) { throw "no build for $Version; run release.ps1 build -Version $Version" }
    $build = Get-Content -LiteralPath $buildPath -Raw | ConvertFrom-Json
    $lock = Get-Content -LiteralPath $LockPath -Raw | ConvertFrom-Json
    $extensions = [ordered]@{}
    foreach ($prop in $lock.extensions.PSObject.Properties) { $extensions[$prop.Name] = [string]$prop.Value.commit }
    # WB-19a: pinned is copied from build.json. A build without a boolean pinned gives no manifest.
    if ($build.pinned -isnot [bool]) { throw "build.json for $Version has no boolean pinned; run release.ps1 build -Version $Version again" }
    $port = Get-RegistryPort
    $fields = @(
        "release=p0-local-$Version",
        "created_at=$((Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'))",
        "source_commit=$($build.source_commit)",
        ('image=' + (ConvertTo-Json -Compress @{ repository = "127.0.0.1:$port/$Repo"; digest = $build.digest })),
        "mediawiki=$($lock.mediawiki_version)",
        ('extensions=' + (ConvertTo-Json -Compress $extensions)),
        ('bundle=' + (ConvertTo-Json -Compress @{ sha256 = $build.bundle_sha256; path = 'bundle.json' })),
        ('data_export=' + (ConvertTo-Json -Compress @{ version = $build.data_version; sha256 = $build.data_sha256; path = 'data-export.json' })),
        "needs_update_php=$(([string]$build.needs_update_php).ToLowerInvariant())",
        "pinned=$(([string]$build.pinned).ToLowerInvariant())"
    )
    $manifest = Join-Path $dir 'manifest.json'
    $sig = Join-Path $dir 'manifest.json.sig'
    $argv = @('-m', 'wikilib.manifest', 'build', '--out', $manifest)
    foreach ($f in $fields) { $argv += @('--field', $f) }
    $made = Invoke-Py $argv
    if ($made.Code -ne 0) { $made.Out | Out-Host; throw "manifest build failed for $Version" }
    $keys = Get-ReleaseKeys
    $code = 'import base64, sys; from pathlib import Path; from wikilib.signing import sign_ed25519; data = Path(sys.argv[1]).read_bytes(); sig = sign_ed25519(data, Path(sys.argv[2]).read_bytes()); Path(sys.argv[3]).write_text(base64.b64encode(sig).decode("ascii") + "\n", encoding="ascii")'
    $signed = Invoke-Py @('-c', $code, $manifest, $keys.Private, $sig)
    if ($signed.Code -ne 0) { $signed.Out | Out-Host; throw "signing failed for $Version" }
    Write-Output "make status=ok version=$Version manifest=$manifest sig=$sig"
}

function Invoke-Promote {
    $dir = Join-Path $StateRelease $Version
    $manifest = if ($ManifestPath) { $ManifestPath } else { Join-Path $dir 'manifest.json' }
    $sig = if ($SigPath) { $SigPath } else { Join-Path $dir 'manifest.json.sig' }
    $keys = Get-ReleaseKeys
    $verified = Invoke-Py @('-m', 'wikilib.manifest', 'verify', '--manifest', $manifest, '--sig', $sig, '--pubkey', $keys.Public)
    if ($verified.Code -ne 0) { $verified.Out | Out-Host; throw "promote refused for ${Version}:manifest verify failed" }

    $port = Get-RegistryPort
    $digest = Get-RegistryDigest $Version
    $ref = "127.0.0.1:$port/$Repo@$digest"
    $pulled = Invoke-Native 'docker' @('pull', $ref)
    if ($pulled.Code -ne 0) { $pulled.Out | Select-Object -Last 10 | Out-Host; throw "promote refused for ${Version}:pull by digest failed" }
    $inspect = Invoke-Native 'docker' @('image', 'inspect', '--format', '{{json .Config.Labels}}', $ref)
    if ($inspect.Code -ne 0) { throw "promote refused for ${Version}:no image labels" }
    $labelsPath = Join-Path $dir 'labels.json'
    Write-Utf8 $labelsPath (([string]$inspect.Out[0]).Trim() + "`n")

    $target = "127.0.0.1:$port/$Repo"
    $checkArgs = @($CheckPath, '--manifest', $manifest, '--digest', $digest, '--labels-json', $labelsPath, '--repository', $target)
    if ($LocalOnly) {
        # WB-19a: the pinned waiver is only for a loopback target. Anything else throws before check_promote runs.
        if ($target -notmatch '^(127\.\d{1,3}\.\d{1,3}\.\d{1,3}|localhost|\[::1\])(:\d+)?/') { throw "promote refused for ${Version}: -LocalOnly needs a loopback target, got $target" }
        $checkArgs += '--local-only'
    }
    $checked = Invoke-Py $checkArgs
    $checked.Out | Out-Host
    if ($checked.Code -ne 0) { throw "promote refused for ${Version}:check_promote found problems" }

    $live = "127.0.0.1:$port/$($Repo):live"
    $tagged = Invoke-Native 'docker' @('tag', $ref, $live)
    if ($tagged.Code -ne 0) { throw "docker tag failed for $Version" }
    $pushed = Invoke-Native 'docker' @('push', $live)
    if ($pushed.Code -ne 0) { $pushed.Out | Select-Object -Last 10 | Out-Host; throw "docker push of :live failed for $Version" }
    $liveDigest = Get-PushDigest $pushed.Out
    if ($liveDigest -ne $digest) { throw "live digest $liveDigest does not match $digest" }
    Write-Output "promote status=ok version=$Version digest=$digest tag=live"
}

try {
    if ($Command -in @('build', 'make', 'promote') -and -not $Version) {
        throw "-Version v1|v2 is required for $Command"
    }
    if (-not (Test-Path -LiteralPath $Py -PathType Leaf)) { throw 'the .venv is missing; run tools/dev/bootstrap.ps1' }
    switch ($Command) {
        'registry-up' { Invoke-RegistryUp }
        'registry-down' { Invoke-RegistryDown }
        'build' { Invoke-Build }
        'make' { Invoke-Make }
        'promote' { Invoke-Promote }
    }
    exit 0
} catch {
    Write-Output "release.ps1 status=fail command=$Command reason=$($_.Exception.Message)"
    exit 1
}
