@echo off
cd /d "%~dp0"
if not exist logs mkdir logs
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
:loop
echo [%date% %time%] Starting bot... >> logs\bot.log
"%~dp0python\python.exe" -m reception.bot >> logs\bot.log 2>&1
if %errorlevel%==3 goto :eof
timeout /t 15 /nobreak >nul
goto loop
