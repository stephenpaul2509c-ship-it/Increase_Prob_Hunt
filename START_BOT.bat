@echo off
title Stephen's AI Job Hunter - Dual Telegram Bot Listener
color 0A
cd /d "%~dp0"

echo =====================================================================
echo         STEPHEN'S AI JOB HUNTER - DUAL TELEGRAM BOT RUNNER
echo =====================================================================
echo  Engineering Bot  : Active
echo  Annotation Bot   : Active (@Annotation_hunter_25_bot)
echo =====================================================================
echo  Send "hunt" or "/hunt" in either Telegram bot to trigger a hunt!
echo  Send "/reject <reason>" in reply to any job card to block pattern.
echo =====================================================================
echo.

".venv\Scripts\python.exe" bot.py

pause

