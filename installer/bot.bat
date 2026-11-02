@echo off
cd /d "%~dp0"
if not exist logs mkdir logs
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
rem Single instance: the lock file stays held while this copy runs.
rem If another copy already holds it, this one exits quietly.
2>nul 9>"logs\bot.lock" call :main
exit /b

:main
echo [%date% %time%] Starting bot... >> logs\bot.log
"%~dp0python\python.exe" -m reception.bot >> logs\bot.log 2>&1
if %errorlevel%==3 exit /b
ping -n 16 127.0.0.1 >nul
goto main
