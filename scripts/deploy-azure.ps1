<#
.SYNOPSIS
  Deploys EngageIQ to your own Azure subscription: two Linux web apps (dashboard + API) on ONE free F1 plan.
  Safe to re-run: secrets already stored in the apps are reused, code is redeployed.

  Sign-in uses e-mail + password accounts stored in the app's own SQLite database (no e-mail service,
  no app registration). On the first run the script asks for YOUR admin password and stores only its
  scrypt hash; later runs keep it unless you pass -ResetAdminPassword (forgotten password).

.PREREQUISITES
  - Azure CLI (winget install Microsoft.AzureCLI), then: az login

.EXAMPLE
  .\scripts\deploy-azure.ps1 -AppName engageiq-gp -AdminEmail you@relevantz.com
  .\scripts\deploy-azure.ps1 -AppName engageiq-gp -AdminEmail you@relevantz.com -ResetAdminPassword
#>
param(
    [Parameter(Mandatory)] [ValidatePattern('^[a-z0-9-]{3,40}$')] [string]$AppName,
    [Parameter(Mandatory)] [ValidatePattern('^[^@\s]+@[^@\s]+\.[^@\s]+$')] [string]$AdminEmail,
    [switch]$ResetAdminPassword,
    [string]$ResourceGroup = "rg-engageiq",
    [string]$Location = "centralindia",
    [string]$Sku = "F1",
    [string]$AllowedDomains = "relevantz.com",
    [switch]$SkipBuild
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$plan = "$AppName-plan"; $webApp = $AppName; $apiApp = "$AppName-api"
$webUrl = "https://$webApp.azurewebsites.net"; $apiUrl = "https://$apiApp.azurewebsites.net"

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Az { $out = & az @args; if ($LASTEXITCODE -ne 0) { throw "az $($args -join ' ') failed" }; return $out }
function NewSecret { & $python -c "import secrets; print(secrets.token_urlsafe(48))" }
function AdminPasswordHash {
    while ($true) {
        $first = Read-Host "Choose the admin password for $AdminEmail (10+ characters, letters and numbers)" -AsSecureString
        $second = Read-Host "Repeat it" -AsSecureString
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($first))
        $again = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($second))
        if ($plain -cne $again) { Write-Warning "The passwords don't match - try again."; continue }
        $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
        $hash = $plain | & $python -X utf8 (Join-Path $root "scripts\hash_password.py") --stdin
        $plain = $null; $again = $null
        if ($LASTEXITCODE -eq 0 -and $hash) { return $hash.Trim() }
    }
}
function ExistingSetting($app, $name) {
    try {
        $value = az webapp config appsettings list -g $ResourceGroup -n $app --query "[?name=='$name'].value | [0]" -o tsv 2>$null
        if ($LASTEXITCODE -eq 0 -and $value) { return $value.Trim() }
    } catch { }
    return $null
}

if (-not (Get-Command az -ErrorAction SilentlyContinue)) { throw "Azure CLI not found. Install: winget install Microsoft.AzureCLI, then run: az login" }
if (-not (Test-Path $python)) { throw "Python venv not found at $python" }
$account = az account show --query "{name:name, user:user.name}" -o tsv 2>$null
if ($LASTEXITCODE -ne 0) { throw "Not signed in to Azure. Run: az login" }
Write-Host "Subscription: $account"

Step "Resource group, $Sku Linux plan and the two web apps"
Az group create -n $ResourceGroup -l $Location -o none
Az appservice plan create -g $ResourceGroup -n $plan --is-linux --sku $Sku -o none
function AppExists($app) { az webapp show -g $ResourceGroup -n $app -o none 2>$null; return ($LASTEXITCODE -eq 0) }
if (-not (AppExists $apiApp)) {
    Az webapp create -g $ResourceGroup -p $plan -n $apiApp --runtime "PYTHON:3.12" -o none
}
if (-not (AppExists $webApp)) {
    Az webapp create -g $ResourceGroup -p $plan -n $webApp --runtime "NODE:22-lts" -o none
}
Az webapp update -g $ResourceGroup -n $apiApp --https-only true -o none
Az webapp update -g $ResourceGroup -n $webApp --https-only true -o none

Step "Secrets (reused when the apps already have them)"
$apiKey = ExistingSetting $apiApp "ENGAGEIQ_API_KEY"; if (-not $apiKey) { $apiKey = NewSecret }
$identity = ExistingSetting $apiApp "ENGAGEIQ_IDENTITY_SECRET"; if (-not $identity) { $identity = NewSecret }
$session = ExistingSetting $webApp "AUTH_SECRET"; if (-not $session) { $session = NewSecret }
$adminHash = if ($ResetAdminPassword) { $null } else { ExistingSetting $apiApp "ENGAGEIQ_ADMIN_PASSWORD_HASH" }
if (-not $adminHash) { $adminHash = AdminPasswordHash } else { Write-Host "Admin password unchanged (use -ResetAdminPassword to set a new one)." }

Step "API settings ($apiApp)"
$apiSettings = @(
    "ENGAGEIQ_API_KEY=$apiKey", "ENGAGEIQ_IDENTITY_SECRET=$identity",
    "ENGAGEIQ_ADMIN_EMAILS=$AdminEmail", "ENGAGEIQ_ADMIN_PASSWORD_HASH=$adminHash",
    "ENGAGEIQ_ALLOWED_DOMAINS=$AllowedDomains", "ENGAGEIQ_ALLOW_LOCAL_IDENTITY=false",
    "ENGAGEIQ_DATA_DIR=/home/data", "ENGAGEIQ_LOG_DIR=/home/logs",
    "ENGAGEIQ_DATABASE_URL=sqlite:////home/data/engageiq.db", "ENGAGEIQ_SQLITE_JOURNAL_MODE=DELETE",
    "ENGAGEIQ_UPLOAD_MAX_MB=50", "ENGAGEIQ_UPLOAD_MAX_EXTRACTED_MB=300", "ENGAGEIQ_UPLOAD_KEEP=1",
    "ENGAGEIQ_SYNC_TIMEZONE=Asia/Kolkata", "SCM_DO_BUILD_DURING_DEPLOYMENT=true"
)
Az webapp config appsettings set -g $ResourceGroup -n $apiApp --settings @apiSettings -o none
Az webapp config set -g $ResourceGroup -n $apiApp -o none `
    --startup-file "python -m uvicorn app.presentation.api.main:app --host 0.0.0.0 --port 8000 --proxy-headers"

Step "Dashboard settings ($webApp)"
$webSettings = @(
    "ENGAGEIQ_API_URL=$apiUrl", "ENGAGEIQ_API_KEY=$apiKey", "ENGAGEIQ_IDENTITY_SECRET=$identity",
    "AUTH_MODE=password", "AUTH_SECRET=$session", "AUTH_URL=$webUrl", "AUTH_ALLOWED_DOMAINS=$AllowedDomains",
    "AUTH_SESSION_HOURS=8", "SCM_DO_BUILD_DURING_DEPLOYMENT=false", "NODE_ENV=production"
)
Az webapp config appsettings set -g $ResourceGroup -n $webApp --settings @webSettings -o none
Az webapp config set -g $ResourceGroup -n $webApp --startup-file "node start.js" -o none

Step "Restrict the API to the dashboard's outbound IP addresses (best effort)"
try {
    $ips = (Az webapp show -g $ResourceGroup -n $webApp --query possibleOutboundIpAddresses -o tsv).Split(",") | Where-Object { $_ } | Sort-Object -Unique
    $priority = 100
    foreach ($ip in $ips) {
        $rule = "dashboard-" + ($ip -replace '\.', '-')
        az webapp config access-restriction add -g $ResourceGroup -n $apiApp --rule-name $rule --action Allow `
            --ip-address "$ip/32" --priority $priority -o none 2>$null
        $priority++
    }
    Write-Host "API accepts traffic only from the dashboard ($($ips.Count) outbound IPs)."
} catch {
    Write-Warning "Could not add access restrictions on this plan. The API is still protected by the API key and the signed identity."
}

$build = Join-Path $env:TEMP "engageiq-deploy"; New-Item -ItemType Directory -Force $build | Out-Null
Step "Package and deploy the API"
& $python (Join-Path $root "scripts\make_zip.py") api (Join-Path $build "api.zip")
Az webapp deploy -g $ResourceGroup -n $apiApp --src-path (Join-Path $build "api.zip") --type zip -o none

Step "Build and deploy the dashboard"
if (-not $SkipBuild) {
    Push-Location (Join-Path $root "web")
    try {
        $env:NEXT_OUTPUT = "standalone"
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed" }
    } finally { Remove-Item Env:NEXT_OUTPUT -ErrorAction SilentlyContinue; Pop-Location }
}
& $python (Join-Path $root "scripts\make_zip.py") web (Join-Path $build "web.zip")
Az webapp deploy -g $ResourceGroup -n $webApp --src-path (Join-Path $build "web.zip") --type zip -o none

Step "Done"
Write-Host "Dashboard: $webUrl"
Write-Host "API health: $apiUrl/api/health"
Write-Host "Sign in with $AdminEmail and the admin password you chose, then Settings -> Data source -> Upload a ZIP."
Write-Host "Add people under Users & access - each gets a temporary password to send them (they choose their own at first sign-in)."
Write-Host "First request after ~20 idle minutes takes 30-60 s on F1 (the app wakes up)."
