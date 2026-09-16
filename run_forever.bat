@echo off
cd /d "%~dp0"

:loop
echo [%date% %time%] Starting grada_bot... >> logs\bot.log
python run.py >> logs\bot.log 2>&1
echo [%date% %time%] Bot stopped/crashed. Restarting in 5 seconds... >> logs\bot.log
timeout /t 5 /nobreak >nul
goto loop
