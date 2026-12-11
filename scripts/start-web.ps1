param([switch]$Production)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$node = Get-SellerPilotNode
$command = if ($Production) { 'start' } else { 'dev' }
Push-Location (Join-Path $root 'frontend')
try {
    & $node 'node_modules/next/dist/bin/next' $command --hostname 127.0.0.1
    if ($LASTEXITCODE) { throw 'Frontend process failed.' }
} finally {
    Pop-Location
}
