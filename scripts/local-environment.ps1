$sellerpilotRoot = Split-Path -Parent $PSScriptRoot
$sellerpilotDrive = [IO.Path]::GetPathRoot($sellerpilotRoot)
if ($sellerpilotDrive -ieq 'C:\') { throw 'Run SellerPilot from a workspace on D:.' }
$sellerpilotCache = Join-Path $sellerpilotRoot '.cache'

function Resolve-SellerPilotTool([string]$Path, [string]$Name) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "$Name was not found at $Path" }
    $resolved = (Resolve-Path -LiteralPath $Path).Path
    if ([IO.Path]::GetPathRoot($resolved) -ine $sellerpilotDrive) {
        throw "$Name must be installed on $sellerpilotDrive"
    }
    return $resolved
}

function Get-SellerPilotNode {
    $candidate = $env:SELLERPILOT_NODE_EXE
    if (-not $candidate) { $candidate = Join-Path $sellerpilotCache 'toolchains/node/node.exe' }
    return Resolve-SellerPilotTool $candidate 'Node.js'
}

function Get-SellerPilotVenv {
    $environment = Join-Path $sellerpilotRoot '.venv'
    $config = Join-Path $environment 'pyvenv.cfg'
    if (-not (Test-Path -LiteralPath $config -PathType Leaf)) { throw 'Run scripts/setup.ps1 to create the Python environment.' }
    $homeLine = Get-Content -LiteralPath $config | Where-Object { $_ -match '^home\s*=' } | Select-Object -First 1
    if (-not $homeLine -or [IO.Path]::GetPathRoot(($homeLine -split '=', 2)[1].Trim()) -ine $sellerpilotDrive) {
        throw "The virtual environment must use a base Python on $sellerpilotDrive"
    }
    return Resolve-SellerPilotTool (Join-Path $environment 'Scripts/python.exe') 'Python virtual environment'
}

$env:TEMP = Join-Path $sellerpilotCache 'tmp'
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PIP_CACHE_DIR = Join-Path $sellerpilotCache 'pip'
$env:UV_CACHE_DIR = Join-Path $sellerpilotCache 'uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $sellerpilotCache 'toolchains/python'
$env:npm_config_cache = Join-Path $sellerpilotCache 'npm'
$env:npm_config_prefix = Join-Path $sellerpilotCache 'npm-global'
$env:npm_config_userconfig = Join-Path $sellerpilotCache 'npmrc'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $sellerpilotCache 'playwright'
Remove-Item Env:SELLERPILOT_BROWSER_CHANNEL -ErrorAction SilentlyContinue
$env:PYTHONPYCACHEPREFIX = Join-Path $sellerpilotCache 'pycache'
$env:NEXT_TELEMETRY_DISABLED = '1'
New-Item -Path $env:TEMP -ItemType Directory -Force | Out-Null

$nodeCandidate = $env:SELLERPILOT_NODE_EXE
if (-not $nodeCandidate) { $nodeCandidate = Join-Path $sellerpilotCache 'toolchains/node/node.exe' }
if (Test-Path -LiteralPath $nodeCandidate -PathType Leaf) {
    $nodeDirectory = Split-Path -Parent (Get-SellerPilotNode)
    if (($env:Path -split ';')[0] -ine $nodeDirectory) {
        $env:Path = $nodeDirectory + ';' + $env:Path
    }
}
