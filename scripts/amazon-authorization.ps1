[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][ValidateSet('ads','sp')][string]$Family,
    [Parameter(Mandatory = $true)][ValidateSet('url','exchange')][string]$Action,
    [Parameter(Mandatory = $true)][string]$ClientId,
    [Parameter(Mandatory = $true)][string]$RedirectUri
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$python = Get-SellerPilotVenv
Push-Location (Join-Path $root 'backend')
try {
    if ($Action -eq 'url') {
        if ($Family -ne 'ads') { throw 'SP-API private applications use self-authorization in Solution Provider Portal. Use exchange after a documented public-app callback only.' }
        & $python -m sellerpilot.amazon_oauth auth-url ads $ClientId $RedirectUri
    } else {
        & $python -m sellerpilot.amazon_oauth exchange-code $Family $ClientId $RedirectUri
    }
    if ($LASTEXITCODE) { throw 'Amazon authorization operation failed.' }
} finally { Pop-Location }
