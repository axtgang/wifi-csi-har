@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\setup.ps1"
  if errorlevel 1 goto failed
)
echo Open http://127.0.0.1:8765 in your browser after the server starts.
echo Keep this window open. Press Ctrl+C to stop.
".venv\Scripts\python.exe" app.py --source demo
if errorlevel 1 goto failed
exit /b 0
:failed
echo Startup failed. Read the error above and docs\WINDOWS_QUICKSTART.md.
pause
exit /b 1
