@echo off
setlocal
cd /d "%~dp0"
set "PY="
py -3.11 -c "" >nul 2>&1 && set "PY=py -3.11"
if not defined PY py -3 -c "import sys; sys.exit(sys.version_info[:2] < (3, 11))" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(sys.version_info[:2] < (3, 11))" >nul 2>&1 && set "PY=python"
if not defined PY goto nopython
%PY% -m venv .venv
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
echo Installation complete. Install Npcap and Tesseract as well.
echo Run start.bat next.
pause
exit /b
:nopython
echo Python 3.11 or newer was not found. Install it from python.org, then run install.bat again.
pause
exit /b 1
:fail
echo Installation failed. Copy the error shown above.
pause
