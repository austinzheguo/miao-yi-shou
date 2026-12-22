@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || goto failed
if not exist ".venv\Scripts\python.exe" goto missing
".venv\Scripts\python.exe" server.py --open
if errorlevel 1 goto failed
exit /b 0

:missing
echo Run the installer first. See docs\INSTALL.md.
:failed
pause
exit /b 1
