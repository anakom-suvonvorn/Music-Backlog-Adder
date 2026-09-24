@echo off
REM Start (if needed) and open the Music Backlog Adder web app.
REM - If the server is already running, just open the browser.
REM - Otherwise start it windowless (pythonw) and open the browser once it's up.
cd /d "%~dp0"

powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 8077 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }"
if %errorlevel%==0 goto open

echo Starting Music Backlog Adder...
powershell -NoProfile -Command "Start-Process (Resolve-Path '.venv\Scripts\pythonw.exe').Path -ArgumentList 'run_server.py' -WorkingDirectory (Get-Location).Path"
powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){ if(Get-NetTCPConnection -LocalPort 8077 -State Listen -ErrorAction SilentlyContinue){break}; Start-Sleep -Milliseconds 500 }"

:open
start "" http://localhost:8077
exit /b
