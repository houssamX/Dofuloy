@echo off
setlocal
cd /d "%~dp0.."
if not exist ".venv\Scripts\python.exe" (
  echo Run install.bat first on this computer.
  pause
  exit /b 1
)
fltmc >nul 2>&1
if errorlevel 1 (
  set "SKIP_ENUTROSOR_LAUNCHER=%~f0"
  powershell -NoProfile -Command "Start-Process -FilePath $env:SKIP_ENUTROSOR_LAUNCHER -Verb RunAs"
  exit /b
)
".venv\Scripts\python.exe" "skip_enutrosor\guest.py"
if errorlevel 1 pause
