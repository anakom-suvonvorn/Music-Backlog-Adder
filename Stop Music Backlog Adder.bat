@echo off
REM Stop the Music Backlog Adder web app when its own Stop button can't be reached
REM (it hangs, or shows "Internal Server Error"). Start it again with "Start Music Backlog Adder.bat".
cd /d "%~dp0"

echo Stopping Music Backlog Adder...
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\stop_app.ps1"
timeout /t 4 >nul
exit /b
