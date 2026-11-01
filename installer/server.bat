@echo off
cd /d "%~dp0"
if not exist logs mkdir logs
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
:loop
echo [%date% %time%] Starting system... >> logs\server.log
"%~dp0python\python.exe" -m reception >> logs\server.log 2>&1
timeout /t 5 /nobreak >nul
goto loop
