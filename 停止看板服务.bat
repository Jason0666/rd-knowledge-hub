@echo off
REM ============================================================
REM R&D Knowledge Hub - Stop the dashboard service (port 8501)
REM Double-click this file to stop the service.
REM ============================================================
set FOUND=0
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :8501 ^| findstr LISTENING') do (
    taskkill /F /PID %%a >nul 2>nul
    set FOUND=1
)
if %FOUND%==1 (
    echo [OK] Dashboard service stopped (port 8501).
) else (
    echo [INFO] Service is not running.
)
timeout /t 2 >nul
