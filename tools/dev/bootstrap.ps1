# Creates <worktree>/.venv with python -m venv and installs requirements-dev.txt into it.
# Prints one status line and exits 0 on success, 1 on failure.
$ErrorActionPreference = 'Stop'
$W = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$venv = Join-Path $W '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
$req = Join-Path $W 'requirements-dev.txt'

if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Output 'bootstrap status=fail reason=python-not-on-PATH'
    exit 1
}
if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
    & python -m venv $venv
    if ($LASTEXITCODE -ne 0) {
        Write-Output 'bootstrap status=fail reason=venv-create'
        exit 1
    }
}
& $py -m pip install --disable-pip-version-check -r $req
if ($LASTEXITCODE -ne 0) {
    Write-Output 'bootstrap status=fail reason=pip-install'
    exit 1
}
$version = (& $py -c 'import platform; print(platform.python_version())').Trim()
Write-Output "bootstrap status=ok python=$version"
exit 0
