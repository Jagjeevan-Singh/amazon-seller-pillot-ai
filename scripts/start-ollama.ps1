#Requires -Version 7.4
param(
    [Parameter(Mandatory = $true)][string]$Executable,
    [switch]$PullModel
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$ollamaBinary = Resolve-SellerPilotTool $Executable 'Portable Ollama executable'
$ollamaRoot = Join-Path $sellerpilotCache 'ollama'
$ollamaProfileDirectory = Join-Path $ollamaRoot 'profile'
$ollamaModelDirectory = Join-Path $ollamaRoot 'models'
$ollamaLocalAppDirectory = Join-Path $ollamaProfileDirectory 'AppData\Local'
$ollamaRoamingDirectory = Join-Path $ollamaProfileDirectory 'AppData\Roaming'
foreach ($directory in @($ollamaModelDirectory, $ollamaLocalAppDirectory, $ollamaRoamingDirectory)) {
    New-Item -ItemType Directory -Force -Path $directory | Out-Null
}

# Confine the portable child's key directory to D: without changing Windows user settings.
$ollamaChildEnvironment = @{
    USERPROFILE = $ollamaProfileDirectory
    LOCALAPPDATA = $ollamaLocalAppDirectory
    APPDATA = $ollamaRoamingDirectory
    OLLAMA_HOST = '127.0.0.1:11434'
    OLLAMA_MODELS = $ollamaModelDirectory
    OLLAMA_NO_CLOUD = '1'
    OLLAMA_NUM_PARALLEL = '1'
    OLLAMA_MAX_LOADED_MODELS = '1'
}
$common = @{
    FilePath = $ollamaBinary
    Environment = $ollamaChildEnvironment
    WorkingDirectory = $ollamaRoot
    WindowStyle = 'Hidden'
    PassThru = $true
}
$listener = netstat -ano | Select-String '127\.0\.0\.1:11434\s+0.0.0.0:0\s+LISTENING'
if ($listener) {
    $owner = [int](($listener -split '\s+')[-1])
    if ((Get-Process -Id $owner).Path -ne $ollamaBinary) {
        throw 'Port 11434 is occupied by another process. Stop it before starting the D-drive Ollama service.'
    }
} else {
    $server = Start-Process @common -ArgumentList 'serve' -RedirectStandardOutput (Join-Path $ollamaRoot 'server.out.log') -RedirectStandardError (Join-Path $ollamaRoot 'server.err.log')
    Write-Output "D-drive Ollama listening process $($server.Id)"
}
for ($i = 0; $i -lt 20; $i++) {
    try {
        $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2
        break
    } catch {
        if ($i -eq 19) { throw }
        Start-Sleep -Seconds 1
    }
}
if ($PullModel -and !($tags.models | Where-Object name -eq 'qwen2.5:7b')) {
    $pull = Start-Process @common -ArgumentList @('pull', 'qwen2.5:7b') -RedirectStandardOutput (Join-Path $ollamaRoot 'pull.out.log') -RedirectStandardError (Join-Path $ollamaRoot 'pull.err.log') -Wait
    if ($pull.ExitCode) { throw "Ollama pull exited with code $($pull.ExitCode). See the D-drive pull log." }
    $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 5
}
$tags.models | Select-Object name, size
