<#
.SYNOPSIS
  Registers a Windows scheduled task that refreshes EngageIQ every working day (read-only sync).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\register_daily_task.ps1 -Time 07:30
#>
param(
    [string]$Time = "07:30",
    [string]$TaskName = "EngageIQ Daily Refresh"
)

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Python venv not found at $python" }

$action = New-ScheduledTaskAction -Execute $python -Argument "-m app.worker.run_sync" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday, Tuesday, Wednesday, Thursday, Friday -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "Reads the sprint metrics workbooks and MOMs of the active data source; recalculates project health (read-only)." -Force | Out-Null
Write-Host "Registered '$TaskName' - runs Mon-Fri at $Time as $env:USERNAME (OneDrive must be signed in)."
