<#
.SYNOPSIS
  One-command local development setup for EngageIQ with password login.
  Creates secrets, initializes .env files, builds the dashboard, and runs the app.

.EXAMPLE
  .\scripts\setup-local.ps1
  .\scripts\setup-local.ps1 -Email your.name@relevantz.com
  .\scripts\setup-local.ps1 -Email your.name@relevantz.com -NoStart
#>
param(
    [string]$Email = "admin@relevantz.com",
    [switch]$NoStart
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Info($text) { Write-Host "    $text" -ForegroundColor Gray }
function Warn($text) { Write-Host "    $text" -ForegroundColor Yellow }

# Validate email format for non-localhost
if ($Email -notmatch '^[^@\s]+@[^@\s]+\.[^@\s]+$') {
    Write-Error "Invalid email format: $Email (must be name@domain.com)"
    exit 1
}

# Kill any running npm/node/python processes from this repo
$repoPath = $root
Get-Process | Where-Object { $_.ProcessName -in @('node', 'npm', 'python', 'uvicorn') } | ForEach-Object {
    try {
        $cmdline = $_.CommandLine
        if ($cmdline -and $cmdline -match [regex]::Escape($repoPath)) {
            Warn "Stopping $($_.ProcessName) (PID $($_.Id))"
            Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
        }
    } catch { }
}
Start-Sleep 1

Step "Check prerequisites"
if (-not (Test-Path $python)) {
    Write-Error "Python venv not found at $python. Run:`n  python -m venv .venv`n  .\.venv\Scripts\python.exe -m pip install -e '.[dev]'"
    exit 1
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Error "npm not found. Install Node.js from https://nodejs.org (LTS), then reopen the terminal."
    exit 1
}
Info "Python: $(& $python --version)"
Info "npm: $(npm -v)"

function GetPassword {
    while ($true) {
        $pw1 = Read-Host "Choose a password for $Email (10+ characters, letters and numbers)" -AsSecureString
        $pw2 = Read-Host "Repeat it" -AsSecureString
        $plain1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pw1))
        $plain2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pw2))
        if ($plain1 -cne $plain2) {
            Write-Warning "Passwords don't match. Try again."
            continue
        }
        if ($plain1.Length -lt 10 -or $plain1 -notmatch '[A-Za-z]' -or $plain1 -notmatch '[0-9]') {
            Write-Warning "Use at least 10 characters with letters and numbers."
            continue
        }
        $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
        $hash = $plain1 | & $python -X utf8 (Join-Path $root "scripts\hash_password.py") --stdin
        $plain1 = $null; $plain2 = $null
        return $hash.Trim()
    }
}

Step "Generate secrets"
$apiKey = & $python -c "import secrets; print(secrets.token_urlsafe(32))"
$identity = & $python -c "import secrets; print(secrets.token_urlsafe(48))"
$session = & $python -c "import secrets; print(secrets.token_urlsafe(48))"
Info "Generated API key, identity secret, and session secret"

Step "Create .env (Python API)"
$adminHash = GetPassword
@"
ENGAGEIQ_API_KEY=$apiKey
ENGAGEIQ_IDENTITY_SECRET=$identity
ENGAGEIQ_ALLOW_LOCAL_IDENTITY=false
ENGAGEIQ_ADMIN_EMAILS=$Email
ENGAGEIQ_ADMIN_PASSWORD_HASH='$adminHash'
ENGAGEIQ_ALLOWED_DOMAINS=relevantz.com
"@ | Set-Content (Join-Path $root ".env")
Info ".env created"

Step "Create web/.env.local (Next.js dashboard)"
@"
ENGAGEIQ_API_URL=http://127.0.0.1:8000
ENGAGEIQ_API_KEY=$apiKey
ENGAGEIQ_IDENTITY_SECRET=$identity
AUTH_MODE=password
AUTH_SECRET=$session
AUTH_URL=http://localhost:3000
AUTH_ALLOWED_DOMAINS=relevantz.com
AUTH_SESSION_HOURS=8
"@ | Set-Content (Join-Path $root "web\.env.local")
Info "web/.env.local created"

Step "Install npm packages"
Push-Location (Join-Path $root "web")
try {
    if ((Test-Path "node_modules\.bin\next.cmd") -or (Test-Path "node_modules\.bin\next")) {
        Info "npm packages already installed (skipping)"
    } else {
        Info "Installing npm packages (this may take 1-3 minutes)..."
        npm ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
        Info "npm packages installed"
    }
} finally { Pop-Location }

Step "Build dashboard (standalone)"
Push-Location (Join-Path $root "web")
try {
    $env:NEXT_OUTPUT = "standalone"
    $env:NEXT_TELEMETRY_DISABLED = "1"
    Info "Building Next.js (this may take 1-2 minutes)..."
    npm run build 2>&1 | Tee-Object -Variable buildOutput | Select-String -Pattern "✓|error|Error"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`nBuild failed. Full output:" -ForegroundColor Red
        $buildOutput | Write-Host
        throw "npm run build failed with exit code $LASTEXITCODE"
    }
    Remove-Item Env:NEXT_OUTPUT -ErrorAction SilentlyContinue
    Remove-Item Env:NEXT_TELEMETRY_DISABLED -ErrorAction SilentlyContinue
    Info "Dashboard built successfully"
} finally { Pop-Location }

if (-not $NoStart) {
    Step "Starting EngageIQ"
    & $python -m app.worker.run_sync
    Start-Process -FilePath $python -ArgumentList "-m", "uvicorn", "app.presentation.api.main:app", `
        "--host", "127.0.0.1", "--port", "8000" -WorkingDirectory $root
    Start-Process -FilePath "npm.cmd" -ArgumentList "run", "start" -WorkingDirectory (Join-Path $root "web")
    
    Write-Host "`n" -ForegroundColor Green
    Write-Host "✓ Setup complete!" -ForegroundColor Green
    Write-Host "  Dashboard: http://localhost:3000" -ForegroundColor Green
    Write-Host "  API health: http://127.0.0.1:8000/api/health" -ForegroundColor Green
    Write-Host "  Sign in with: $Email" -ForegroundColor Green
    Write-Host "  Then: Settings → Data source → Upload a ZIP or choose your OneDrive folder" -ForegroundColor Green
} else {
    Write-Host "`n" -ForegroundColor Green
    Write-Host "✓ Setup complete! To start the app, run:" -ForegroundColor Green
    Write-Host "  .\scripts\start.ps1" -ForegroundColor Green
    Write-Host "  Then open http://localhost:3000 and sign in with: $Email" -ForegroundColor Green
}
