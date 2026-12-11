[CmdletBinding()]
param([int]$Keep = 5, [string]$OutputDirectory = '.cache/backups')
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$destination = Join-Path $root $OutputDirectory
New-Item -ItemType Directory -Path $destination -Force | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$output = Join-Path $destination "sellerpilot-$stamp.db.enc"
Push-Location (Join-Path $root 'backend')
try {
    $python = Get-SellerPilotVenv
    $passphrase = Read-Host 'Independent backup passphrase' -AsSecureString
    $confirmation = Read-Host 'Confirm backup passphrase' -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($passphrase)
    $confirmBstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($confirmation)
    try {
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        $plainConfirm = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($confirmBstr)
        $plain + "`n" + $plainConfirm | & $python -m sellerpilot.local_backup backup $output
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($confirmBstr)
        Remove-Variable plain, plainConfirm -ErrorAction SilentlyContinue
    }
    if ($LASTEXITCODE) { throw 'Encrypted SQLite backup failed.' }
} finally { Pop-Location }
Get-ChildItem -LiteralPath $destination -Filter '*.db.enc' -File | Sort-Object LastWriteTime -Descending | Select-Object -Skip $Keep | Remove-Item -Force
Write-Output "Encrypted backup created at $output"
