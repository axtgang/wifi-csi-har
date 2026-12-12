@echo off
set "STUDIO_CODE=%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"
if not exist "%STUDIO_CODE%" set "STUDIO_CODE=%ProgramFiles%\Microsoft VS Code\Code.exe"
if not exist "%STUDIO_CODE%" (
  echo Open VS Code manually and choose File - Open Folder, then select:
  echo %~dp0
  pause
  exit /b 1
)
start "" "%STUDIO_CODE%" --new-window "%~dp0WiFi-CSI-Recording-Studio.code-workspace" "%~dp0docs\VSCODE_GUIDE.md"
