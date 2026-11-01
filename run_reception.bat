@echo off
cd /d "%~dp0"
if not exist logs mkdir logs
set PYTHONIOENCODING=utf-8
rem Start the Telegram bot in its own minimized window
start "Amir Bot" /min cmd /c "%~dp0run_reception_bot.bat"
rem Open the browser after 5 seconds so the server is ready
start "" cmd /c "timeout /t 5 /nobreak >nul & start http://localhost:5000"
:loop
echo [%date% %time%] Starting reception... >> logs\reception.log
python -m reception >> logs\reception.log 2>&1
echo [%date% %time%] Reception stopped. Restarting in 5 seconds... >> logs\reception.log
timeout /t 5 /nobreak >nul
goto loop
