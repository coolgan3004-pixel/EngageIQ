<#
.SYNOPSIS
  Starts the EngageIQ API (port 8000) and the Next.js dashboard (port 3000) in two windows.
  First time: python -m app.worker.run_sync ; cd web ; npm install ; npm run build
#>
param([switch]$Dev)

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"

Start-Process -FilePath $python -ArgumentList "-m", "uvicorn", "app.presentation.api.main:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $root
$npmScript = if ($Dev) { "dev" } else { "start" }
Start-Process -FilePath "npm.cmd" -ArgumentList "run", $npmScript -WorkingDirectory (Join-Path $root "web")
Write-Host "API: http://127.0.0.1:8000/api/health   Dashboard: http://localhost:3000"
