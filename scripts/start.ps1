[CmdletBinding()]
param(
    [switch]$Production,
    [switch]$SkipMigrations,
    [switch]$StartOllama,
    [switch]$OpenBrowser,
    [string]$OllamaExecutable = '.cache/toolchains/ollama/v0.40.19/ollama.exe'
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$runtime = Join-Path $sellerpilotCache 'runtime'
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
$python = Get-SellerPilotVenv
$node = Get-SellerPilotNode
$shell = (Get-Process -Id $PID).Path

function Test-Port([int]$Port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}
function Wait-Url([string]$Uri, [int]$Seconds = 45) {
    for ($i = 0; $i -lt $Seconds; $i++) {
        try { $response = Invoke-WebRequest -Uri $Uri -TimeoutSec 2 -UseBasicParsing; if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 500) { return } } catch { }
        Start-Sleep -Seconds 1
    }
    throw "Service did not become ready at $Uri"
}
function Start-Tracked([string]$Name, [string]$FilePath, [string[]]$Arguments, [string]$WorkingDirectory) {
    $out = Join-Path $runtime "$Name.out.log"
    $err = Join-Path $runtime "$Name.err.log"
    $process = Start-Process -FilePath $FilePath -ArgumentList $Arguments -WorkingDirectory $WorkingDirectory -WindowStyle Hidden -RedirectStandardOutput $out -RedirectStandardError $err -PassThru
    Set-Content -LiteralPath (Join-Path $runtime "$Name.pid") -Value $process.Id -Encoding ascii
    return $process
}

if (-not $SkipMigrations) {
    Push-Location (Join-Path $root 'backend')
    try { & $python -m alembic upgrade head; if ($LASTEXITCODE) { throw 'Database migration failed.' } }
    finally { Pop-Location }
}
if ($StartOllama) {
    $ollama = Resolve-SellerPilotTool (Join-Path $root $OllamaExecutable) 'Ollama executable'
    if (-not (Test-Port 11434)) { & (Join-Path $PSScriptRoot 'start-ollama.ps1') -Executable $ollama | Out-File (Join-Path $runtime 'ollama.out.log') -Encoding utf8 }
}
if (-not (Test-Port 8000)) {
    $apiArgs = @('-NoProfile', '-File', (Join-Path $PSScriptRoot 'start-api.ps1'))
    Start-Tracked 'api' $shell $apiArgs $root | Out-Null
}
Wait-Url 'http://127.0.0.1:8000/health/ready'
if (-not (Test-Port 3000)) {
    $webArgs = @('-NoProfile', '-File', (Join-Path $PSScriptRoot 'start-web.ps1'))
    if ($Production) { $webArgs += '-Production' }
    Start-Tracked 'web' $shell $webArgs $root | Out-Null
}
Wait-Url 'http://127.0.0.1:3000'
Write-Output 'SellerPilot is ready at http://127.0.0.1:3000'
Write-Output 'API readiness: http://127.0.0.1:8000/health/ready'
if ($OpenBrowser) { Start-Process 'http://127.0.0.1:3000' }
