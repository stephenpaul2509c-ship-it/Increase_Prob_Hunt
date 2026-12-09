@echo off
title Stephen's AI Job Hunter - Analytical Dashboard
color 0B
cd /d "%~dp0"

echo =====================================================================
echo         STEPHEN'S AI JOB HUNTER - ANALYTICAL DASHBOARD
echo =====================================================================
echo  Serving at: http://localhost:5050
echo  Access via Phone (Same Wi-Fi): Check terminal below for your IP!
echo =====================================================================
echo.

:: Automatically open default browser after 1.5 seconds in background
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://localhost:5050"

:: Start Python Dashboard Server
".venv\Scripts\python.exe" dashboard_server.py

pause

