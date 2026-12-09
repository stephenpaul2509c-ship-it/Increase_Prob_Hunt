@echo off
title Stephen's AI Job Hunter (Local: Naukri & Indeed Exclusively)
color 0B
cd /d "%~dp0"

echo =====================================================================
echo           STEPHEN'S AI JOB HUNTER (0-2 YOE CV / ML / GEOAI)
echo =====================================================================
echo  Mode      : LOCAL SELF-HOSTED RUNNER (Residential IP)
echo  Platforms : Naukri (Playwright) + Indeed (JobSpy) EXCLUSIVELY
echo  Cloud Note: LinkedIn, Internshala ^& Foundit handled by GitHub Actions
echo  AI Engine : Gemini multi-model + NVIDIA fallback + manual review
echo  Auto-Apply: Direct Gmail dispatch for match ^>= 90%%
echo  Delivery  : Real-time cards to Telegram
echo =====================================================================
echo  CONTROL: While this window is OPEN, the bot checks every 15 minutes by default.
echo          Close this window (click 'X') ANYTIME to completely STOP.
echo =====================================================================
echo.

set LOCAL_ONLY_SCRAPERS=true
set ENABLE_LOCAL_SCRAPERS=true
if not defined SCAN_INTERVAL_MINUTES set "SCAN_INTERVAL_MINUTES=15"
set /a SCAN_INTERVAL_SECONDS=SCAN_INTERVAL_MINUTES*60

:LOOP
echo [%date% %time%] Starting job scan (Naukri + Indeed exclusively)...
echo.

".venv\Scripts\python.exe" -u hunter.py
set "SCAN_EXIT=%ERRORLEVEL%"


echo.
echo =====================================================================
if "%SCAN_EXIT%"=="0" (
    echo [%date% %time%] Scan complete and Telegram delivery confirmed.
) else (
    echo [%date% %time%] Scan finished without delivered job cards or encountered an error.
    echo Review the messages above. The next scheduled scan will still run.
)
echo Waiting %SCAN_INTERVAL_MINUTES% minutes for the next scan...
echo (Simply close this window anytime to STOP and free 100%% resources)
echo =====================================================================
echo.

timeout /t %SCAN_INTERVAL_SECONDS% /nobreak
goto LOOP

