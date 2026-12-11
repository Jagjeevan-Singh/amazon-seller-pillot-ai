param([switch]$PostgreSQL, [switch]$Analytics, [switch]$SkipSeed)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$node = Get-SellerPilotNode
$npm = Resolve-SellerPilotTool (Join-Path (Split-Path -Parent $node) 'node_modules/npm/bin/npm-cli.js') 'npm CLI'
Push-Location $root
try {
    if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
        $basePython = $env:SELLERPILOT_PYTHON_EXE
        if (-not $basePython) { $basePython = Join-Path $sellerpilotDrive 'video-tools/Python311/python.exe' }
        $basePython = Resolve-SellerPilotTool $basePython 'Base Python'
        & $basePython -m venv .venv
        if ($LASTEXITCODE) { throw 'Virtual environment creation failed.' }
    }
    $python = Get-SellerPilotVenv
    & $python -m pip --version
    if ($LASTEXITCODE) {
        & $python -m ensurepip
        if ($LASTEXITCODE) { throw 'pip bootstrap failed.' }
    }
    & $python -m pip install --upgrade 'pip>=26.2,<27' 'setuptools>=84.1,<85'
    if ($LASTEXITCODE) { throw 'Python packaging security update failed.' }
    $requirements = if ($Analytics) { 'backend/requirements-analytics.txt' } else { 'backend/requirements.txt' }
    & $python -m pip install -r $requirements
    if ($LASTEXITCODE) { throw 'Python dependency installation failed.' }

    & $node $npm --prefix frontend ci
    if ($LASTEXITCODE) { throw 'Frontend dependency installation failed.' }

    if (-not (Test-Path -LiteralPath '.env')) {
        $template = Get-Content -LiteralPath '.env.example' -Raw
        if (-not $PostgreSQL) {
            $template = $template -replace '(?m)^SELLERPILOT_DATABASE_URL=.*$', 'SELLERPILOT_DATABASE_URL=sqlite:///../data/sellerpilot.db'
        }
        Set-Content -LiteralPath '.env' -Value $template -Encoding ascii
        if ($PostgreSQL) {
            Write-Host 'Set your PostgreSQL credentials in .env, then run scripts/init-db.ps1.'
            return
        }
    }
    & (Join-Path $PSScriptRoot 'init-db.ps1') -SkipSeed:$SkipSeed
} finally {
    Pop-Location
}
