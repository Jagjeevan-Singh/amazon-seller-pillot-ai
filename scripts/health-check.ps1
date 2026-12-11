[CmdletBinding()]
param([switch]$Detailed)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'local-environment.ps1')
if (-not (Test-Path -LiteralPath (Join-Path $root '.env'))) { throw 'Missing .env. Run setup.ps1 or onboarding.ps1.' }
$checks = @(
    @{ Name = 'API liveness'; Uri = 'http://127.0.0.1:8000/health/live' },
    @{ Name = 'API readiness'; Uri = 'http://127.0.0.1:8000/health/ready' },
    @{ Name = 'Frontend'; Uri = 'http://127.0.0.1:3000' }
)
$failed = 0
function Test-LocalListener([int]$Port) {
    try {
        if (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction Stop) { return $true }
    } catch { }
    # Some hardened Windows environments expose netstat but restrict the
    # NetTCPIP cmdlet. Keep the check local and exact in that case.
    $line = netstat -ano -p tcp 2>$null | Select-String ("127\.0\.0\.1:{0}\s+.*LISTENING" -f $Port)
    return [bool]$line
}
foreach ($check in $checks) {
    try {
        $response = Invoke-WebRequest -Uri $check.Uri -TimeoutSec 8 -UseBasicParsing
        Write-Output ("PASS  {0}  HTTP {1}" -f $check.Name, $response.StatusCode)
        if ($Detailed) { Write-Output $response.Content }
    } catch { Write-Output ("FAIL  {0}  {1}" -f $check.Name, $_.Exception.Message); $failed++ }
}
if (-not (Test-LocalListener 8000)) { $failed++ ; Write-Output 'FAIL  API listener 127.0.0.1:8000 is not listening' }
if (-not (Test-LocalListener 3000)) { $failed++ ; Write-Output 'FAIL  frontend listener 127.0.0.1:3000 is not listening' }
if ($failed) { throw "$failed health check(s) failed." }
Write-Output 'SellerPilot health checks passed.'
