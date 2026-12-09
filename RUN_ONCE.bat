@echo off
title Stephen's AI Job Hunter (Run Once - Naukri & Indeed Exclusively)
color 0A
cd /d "%~dp0"

echo =====================================================================
echo         STEPHEN'S AI JOB HUNTER - SINGLE RUN (0-2 YOE)
echo =====================================================================
echo  Mode      : LOCAL SELF-HOSTED RUNNER (Residential IP)
echo  Platforms : Naukri (Playwright) + Indeed (JobSpy) EXCLUSIVELY
echo  Cloud Note: LinkedIn, Internshala ^& Foundit handled by GitHub Actions
echo  AI Engine : Gemini multi-model + NVIDIA fallback + manual review
echo =====================================================================
echo.

set LOCAL_ONLY_SCRAPERS=true
set ENABLE_LOCAL_SCRAPERS=true

".venv\Scripts\python.exe" -u hunter.py
set "SCAN_EXIT=%ERRORLEVEL%"


echo.
echo =====================================================================
if "%SCAN_EXIT%"=="0" (
    echo Scan complete and Telegram delivery confirmed.
) else (
    echo Scan finished without delivered job cards or encountered an error.
    echo Review the messages above.
)
echo =====================================================================
echo.
pause

