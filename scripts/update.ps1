[CmdletBinding(SupportsShouldProcess)]
param([switch]$InstallDependencies, [switch]$BuildFrontend, [switch]$SkipBackup)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'local-environment.ps1')
if (-not $SkipBackup) { & (Join-Path $PSScriptRoot 'backup.ps1') }
if ($InstallDependencies) { & (Join-Path $PSScriptRoot 'setup.ps1') -SkipSeed }
& (Join-Path $PSScriptRoot 'init-db.ps1') -SkipSeed
if ($BuildFrontend) {
    $node = Get-SellerPilotNode
    $npm = Resolve-SellerPilotTool (Join-Path (Split-Path -Parent $node) 'node_modules/npm/bin/npm-cli.js') 'npm CLI'
    & $node $npm --prefix (Join-Path $root 'frontend') run build
    if ($LASTEXITCODE) { throw 'Frontend build failed. The previous installation remains intact.' }
}
& (Join-Path $PSScriptRoot 'health-check.ps1')
Write-Output 'SellerPilot update verification passed.'
