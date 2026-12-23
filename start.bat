@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run install.bat first.
 pause
 exit /b
)
fltmc >nul 2>&1
if errorlevel 1 (
 set "DOFUS_LAUNCHER=%~f0"
 powershell -NoProfile -Command "Start-Process -FilePath $env:DOFUS_LAUNCHER -Verb RunAs"
 exit /b
)
".venv\Scripts\python.exe" main.py
if errorlevel 1 pause
