@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || goto failed
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
if exist ".venv\Scripts\python.exe" goto local
py -3.12 -c "import sys;sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
if not errorlevel 1 goto launcher
python -c "import sys;sys.exit(sys.version_info[:2] != (3,12))" >nul 2>&1
if errorlevel 1 goto missing
python -B install_windows.py
goto done
:launcher
py -3.12 -B install_windows.py
goto done
:local
".venv\Scripts\python.exe" -B install_windows.py
:done
if errorlevel 1 goto failed
pause
exit /b 0
:missing
echo Install Python 3.12 x64 with the Python launcher or add Python to PATH.
echo https://www.python.org/downloads/release/python-31210/
:failed
echo See docs\INSTALL.md for troubleshooting.
pause
exit /b 1
