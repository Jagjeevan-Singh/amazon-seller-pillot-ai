param([switch]$SkipSeed)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$python = Get-SellerPilotVenv
New-Item -Path (Join-Path $root 'data') -ItemType Directory -Force | Out-Null
Push-Location (Join-Path $root 'backend')
try {
    & $python -m alembic upgrade head
    if ($LASTEXITCODE) { throw 'Database migration failed.' }
    if (-not $SkipSeed) {
        & $python -m sellerpilot.seed
        if ($LASTEXITCODE) { throw 'Demo seeding failed. Use -SkipSeed outside Demo mode.' }
    }
} finally {
    Pop-Location
}
