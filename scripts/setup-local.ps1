param([string]$Email = "admin@relevantz.com", [switch]$NoStart, [switch]$Fresh)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Info($text) { Write-Host "    $text" -ForegroundColor Gray }
function Warn($text) { Write-Host "    $text" -ForegroundColor Yellow }

if ($Fresh) {
    Step "Clean start - removing old database and config"
    Remove-Item (Join-Path $root "data\database\engageiq.db*") -Force -ErrorAction SilentlyContinue
    Remove-Item (Join-Path $root ".env"), (Join-Path $root "web\.env.local") -Force -ErrorAction SilentlyContinue
    Info "Cleaned"
}

if ($Email -notmatch '^[^@\s]+@[^@\s]+\.[^@\s]+$') {
    Write-Error "Invalid email: $Email"
    exit 1
}

Get-Process | Where-Object { $_.ProcessName -in @('node','npm','python','uvicorn') } | ForEach-Object {
    try {
        if ($_.CommandLine -and $_.CommandLine -match [regex]::Escape($root)) {
            Warn "Stopping $($_.ProcessName)"
            Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
        }
    } catch {}
}
Start-Sleep 1

Step "Prerequisites"
if (-not (Test-Path $python)) {
    Write-Error "Python venv missing"
    exit 1
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Error "npm not found"
    exit 1
}
Info "Python: $(& $python --version)"
Info "npm: $(npm -v)"

function GetPassword {
    while ($true) {
        $pw1 = Read-Host "Password for $Email (10+ chars with letters and numbers)" -AsSecureString
        $pw2 = Read-Host "Repeat" -AsSecureString
        $p1 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pw1))
        $p2 = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($pw2))
        if ($p1 -cne $p2) {
            Write-Warning "Passwords dont match"
            continue
        }
        if ($p1.Length -lt 10 -or $p1 -notmatch '[A-Za-z]' -or $p1 -notmatch '[0-9]') {
            Write-Warning "Need 10+ chars with letters and numbers"
            continue
        }
        $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
        $hash = $p1 | & $python -X utf8 (Join-Path $root "scripts\hash_password.py") --stdin
        $p1 = $null
        $p2 = $null
        return $hash.Trim()
    }
}

Step "Secrets"
$apiKey = & $python -c "import secrets; print(secrets.token_urlsafe(32))"
$identity = & $python -c "import secrets; print(secrets.token_urlsafe(48))"
$session = & $python -c "import secrets; print(secrets.token_urlsafe(48))"
Info "Generated"

Step ".env (API)"
$hash = GetPassword
$lines = @(
    "ENGAGEIQ_API_KEY=$apiKey",
    "ENGAGEIQ_IDENTITY_SECRET=$identity",
    "ENGAGEIQ_ALLOW_LOCAL_IDENTITY=false",
    "ENGAGEIQ_ADMIN_EMAILS=$Email",
    "ENGAGEIQ_ADMIN_PASSWORD_HASH='$hash'",
    "ENGAGEIQ_ALLOWED_DOMAINS=relevantz.com"
)
Set-Content (Join-Path $root ".env") $lines
Info "Created"

Step "web/.env.local (Dashboard)"
$lines = @(
    "ENGAGEIQ_API_URL=http://127.0.0.1:8000",
    "ENGAGEIQ_API_KEY=$apiKey",
    "ENGAGEIQ_IDENTITY_SECRET=$identity",
    "AUTH_MODE=password",
    "AUTH_SECRET=$session",
    "AUTH_URL=http://localhost:3000",
    "AUTH_ALLOWED_DOMAINS=relevantz.com",
    "AUTH_SESSION_HOURS=8"
)
Set-Content (Join-Path $root "web\.env.local") $lines
Info "Created"

Step "npm packages"
Push-Location (Join-Path $root "web")
try {
    if ((Test-Path "node_modules\.bin\next.cmd") -or (Test-Path "node_modules\.bin\next")) {
        Info "Already installed"
    } else {
        Info "Installing (1-3 min)..."
        npm ci --no-audit --no-fund
        Info "Done"
    }
} finally {
    Pop-Location
}

Step "Build dashboard"
Push-Location (Join-Path $root "web")
try {
    $env:NEXT_OUTPUT = "standalone"
    $env:NEXT_TELEMETRY_DISABLED = "1"
    Info "Building (1-2 min)..."
    npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Build failed"
    }
    Remove-Item Env:NEXT_OUTPUT -ErrorAction SilentlyContinue
    Remove-Item Env:NEXT_TELEMETRY_DISABLED -ErrorAction SilentlyContinue
    Info "Complete"
} finally {
    Pop-Location
}

if ($NoStart) {
    Write-Host "`nSetup done! Run: .\scripts\start.ps1" -ForegroundColor Green
} else {
    Step "Start"
    & $python -m app.worker.run_sync
    Start-Process -FilePath $python -ArgumentList "-m","uvicorn","app.presentation.api.main:app","--host","127.0.0.1","--port","8000" -WorkingDirectory $root
    Start-Process -FilePath "npm.cmd" -ArgumentList "run","start" -WorkingDirectory (Join-Path $root "web")
    Write-Host "`n" -ForegroundColor Green
    Write-Host "Setup complete!" -ForegroundColor Green
    Write-Host "http://localhost:3000" -ForegroundColor Green
    Write-Host "Email: $Email" -ForegroundColor Green
}
