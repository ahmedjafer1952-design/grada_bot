@echo off
cd /d "%~dp0"
if not exist logs mkdir logs
set PYTHONIOENCODING=utf-8
:loop
echo [%date% %time%] Starting center bot... >> logs\reception_bot.log
python -m reception.bot >> logs\reception_bot.log 2>&1
rem Exit code 3 = no RECEPTION_BOT_TOKEN in .env, so do not restart
if %errorlevel%==3 goto :eof
timeout /t 10 /nobreak >nul
goto loop
