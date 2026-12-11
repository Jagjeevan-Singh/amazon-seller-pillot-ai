$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$python = Get-SellerPilotVenv
Push-Location (Join-Path $root 'backend')
try {
    & $python -m uvicorn sellerpilot.main:app --host 127.0.0.1 --port 8000 --timeout-keep-alive 65 --no-access-log --no-proxy-headers
    if ($LASTEXITCODE) { throw 'API process failed.' }
} finally {
    Pop-Location
}
