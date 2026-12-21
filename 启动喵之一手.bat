@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || goto failed
if not exist ".venv\Scripts\python.exe" goto missing
".venv\Scripts\python.exe" server.py --open
if errorlevel 1 goto failed
exit /b 0

:missing
echo Missing local Python environment. Please use the installed desktop shortcut.
:failed
pause
exit /b 1
