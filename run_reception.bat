@echo off
cd /d "%~dp0"
if not exist logs mkdir logs
set PYTHONIOENCODING=utf-8
start "" http://localhost:5000
:loop
echo [%date% %time%] Starting reception... >> logs\reception.log
python -m reception.app >> logs\reception.log 2>&1
echo [%date% %time%] Reception stopped. Restarting in 5 seconds... >> logs\reception.log
timeout /t 5 /nobreak >nul
goto loop
