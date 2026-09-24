@echo off
REM Open Drizzle Studio (a web GUI to browse/inspect the app's SQLite database).
REM Starts drizzle-kit studio (if not already running) in a small window, then opens
REM the browser. Close that "Drizzle Studio" window to stop it.
cd /d "%~dp0"

powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 4983 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if %errorlevel%==0 goto open

echo Starting Drizzle Studio (database browser)...
start "Drizzle Studio" /MIN cmd /c "npx drizzle-kit studio"
powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){ if(Get-NetTCPConnection -LocalPort 4983 -State Listen -ErrorAction SilentlyContinue){break}; Start-Sleep -Milliseconds 500 }"

:open
start "" https://local.drizzle.studio
exit /b
