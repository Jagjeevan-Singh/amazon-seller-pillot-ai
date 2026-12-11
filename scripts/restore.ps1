[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Backup,
    [string]$Output = '.cache/recovery/restored.db',
    [switch]$Activate
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$backupPath = (Resolve-Path -LiteralPath (Join-Path $root $Backup)).Path
$outputPath = Join-Path $root $Output
if (-not $backupPath.StartsWith($root + '\', [StringComparison]::OrdinalIgnoreCase) -or -not $outputPath.StartsWith($root + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Backup and restore paths must remain inside SellerPilot on D:.' }
if ((Resolve-Path -LiteralPath $backupPath).Path -eq (Join-Path $root '.env')) { throw 'The environment file cannot be used as a backup.' }
New-Item -ItemType Directory -Path (Split-Path -Parent $outputPath) -Force | Out-Null
$python = Get-SellerPilotVenv
Push-Location (Join-Path $root 'backend')
try {
    $passphrase = Read-Host 'Independent backup passphrase' -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($passphrase)
    try {
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        $plain | & $python -m sellerpilot.local_backup restore $backupPath $outputPath
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        Remove-Variable plain -ErrorAction SilentlyContinue
    }
    if ($LASTEXITCODE) { throw 'Restore or integrity verification failed.' }
}
finally { Pop-Location }
if ($Activate) { throw 'Activation is intentionally manual. Stop services, take a fresh backup, then update .env after reviewing the verified restored file.' }
Write-Output "Verified recovery copy written to $outputPath"
