# Used by "Stop Music Backlog Adder.bat". Stops the app for when its own Stop button can't be reached,
# e.g. it hangs or answers "Internal Server Error" after the drive dropped out.
# Finds it in two ways, because a stuck app may no longer hold its port:
#   1. whatever Python program listens on the port
#   2. this folder's Python running the app's start file, and what that started (the app is a pair: a
#      small starter from .venv + the app itself, whose command doesn't name the folder)
# The preview copy (port 8079) has another start file, so it's left alone.
param([int]$Port = 8077, [string]$StartFile = "run_server.py")

$root = Split-Path $PSScriptRoot -Parent

function Find-App {
    $python = @(Get-CimInstance Win32_Process -Filter "Name like 'python%'")
    $listening = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })
    # "restart_app.py <port>" is the helper behind "Restart the app": left alive, it would start the app again.
    $isStart = "(^|[\\/\s""])" + [regex]::Escape($StartFile) + """?\s*$"
    $starters = @($python | Where-Object { $_.CommandLine -match $isStart -and $_.CommandLine.Contains($root) } | ForEach-Object { $_.ProcessId })
    @($python | Where-Object {
        ($listening -contains $_.ProcessId) -or
        ($starters -contains $_.ProcessId) -or ($starters -contains $_.ParentProcessId) -or
        ($_.CommandLine -match "restart_app\.py""?\s+$Port\s")
    })
}

$found = @(Find-App)  # @(): a single one would have no Count
if ($found.Count -eq 0) { Write-Host "The app isn't running." }
foreach ($p in $found) {
    # /T also ends what it started (ffmpeg and such). One that ended with its parent gives an error: fine.
    cmd /c "taskkill /PID $($p.ProcessId) /T /F >nul 2>&1"
}

for ($i = 0; $i -lt 20; $i++) {
    $left = @(Find-App)
    $other = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($left.Count -eq 0 -and $other.Count -eq 0) {
        if ($found.Count -gt 0) { Write-Host "Stopped. Port $Port is free." }
        exit 0
    }
    if ($left.Count -eq 0) { break }
    Start-Sleep -Milliseconds 250
}
if ($left.Count -gt 0) {
    Write-Host "Couldn't stop it (process $($left.ProcessId -join ', ')). Restarting Windows will."
} else {
    $name = (Get-Process -Id $other[0].OwningProcess -ErrorAction SilentlyContinue).ProcessName
    Write-Host "Port $Port is used by another program: $name (process $($other[0].OwningProcess)). I left it alone."
}
exit 1
