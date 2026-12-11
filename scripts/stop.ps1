[CmdletBinding(SupportsShouldProcess)]
param()
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$runtime = Join-Path $sellerpilotCache 'runtime'
foreach ($name in @('web', 'api', 'ollama')) {
    $pidPath = Join-Path $runtime "$name.pid"
    if (-not (Test-Path -LiteralPath $pidPath)) { continue }
    $id = [int](Get-Content -LiteralPath $pidPath -Raw).Trim()
    $process = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($process -and $PSCmdlet.ShouldProcess("$name process $id", 'Stop')) {
        $command = (Get-CimInstance Win32_Process -Filter "ProcessId=$id").CommandLine
        if ($command -and ($command -like "*$root*" -or $name -eq 'ollama')) { Stop-Process -Id $id -Force }
    }
    Remove-Item -LiteralPath $pidPath -Force -ErrorAction SilentlyContinue
}
Write-Output 'SellerPilot processes stopped when owned by this workspace.'
