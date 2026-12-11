[CmdletBinding()]
param([switch]$Demo, [switch]$Force)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
. (Join-Path $PSScriptRoot 'local-environment.ps1')
$envPath = Join-Path $root '.env'
if ((Test-Path -LiteralPath $envPath) -and -not $Force) { throw '.env already exists. Use -Force only after taking a backup.' }
$business = Read-Host 'Business name [Bold & Brew]'; if (-not $business) { $business = 'Bold & Brew' }
$marketplace = Read-Host 'Marketplace [IN]'; if (-not $marketplace) { $marketplace = 'IN' }
$mode = if ($Demo) { 'demo' } else { Read-Host 'Mode [demo/manual]' }
if ($mode -notin @('demo','manual','sandbox','production')) { throw 'Mode must be demo, manual, sandbox or production.' }
$margin = Read-Host 'Target contribution margin percentage [20]'; if (-not $margin) { $margin = '20' }
$budget = Read-Host 'Daily advertising budget INR [1000]'; if (-not $budget) { $budget = '1000' }
$ai = Read-Host 'Enable local Ollama assistant/listing drafting? [y/N]'
$template = Get-Content -LiteralPath (Join-Path $root '.env.example') -Raw
$template = $template -replace '(?m)^SELLERPILOT_MODE=.*$', "SELLERPILOT_MODE=$mode"
$template = $template -replace '(?m)^SELLERPILOT_DATABASE_URL=.*$', 'SELLERPILOT_DATABASE_URL=sqlite:///../data/sellerpilot.db'
$aiValue = if ($ai -match '^(y|yes)$') { 'true' } else { 'false' }
$template = $template -replace '(?m)^SELLERPILOT_ENABLE_ASSISTANT_AI=.*$', "SELLERPILOT_ENABLE_ASSISTANT_AI=$aiValue"
$template = $template -replace '(?m)^SELLERPILOT_ENABLE_LISTING_AI=.*$', "SELLERPILOT_ENABLE_LISTING_AI=$aiValue"
Set-Content -LiteralPath $envPath -Value $template -Encoding ascii
$profile = [ordered]@{ business = $business; marketplace = $marketplace; target_margin_percent = [decimal]$margin; daily_budget_inr = [decimal]$budget; completed_at = (Get-Date).ToUniversalTime().ToString('o'); production_api = 'unconfigured' }
$profile | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $sellerpilotCache 'onboarding.json') -Encoding utf8
& (Join-Path $PSScriptRoot 'init-db.ps1') -SkipSeed:($mode -ne 'demo')
Write-Output 'Onboarding profile saved. Product costs, reports and optional Amazon API credentials remain explicit next steps in the UI.'
