@echo off
REM ============================================================
REM R&D Knowledge Hub - Windows one-click launcher
REM Steps: check Python -> create venv -> install deps (vendor offline first)
REM        -> generate Mock data -> clean -> build DB -> build research plan
REM        -> start Streamlit dashboard
REM ============================================================
cd /d "%~dp0"

echo [run.bat] Checking Python...
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found. Install Python 3.9+ and check "Add to PATH".
    pause
    exit /b 1
)

echo [run.bat] Checking virtual environment...
if not exist ".venv\Scripts\python.exe" (
    echo [run.bat] First run: creating venv .venv ...
    python -m venv .venv
)
set "PY=.venv\Scripts\python.exe"

echo [run.bat] Checking dependencies...
"%PY%" -c "import streamlit, pandas, yaml" >nul 2>nul
if errorlevel 1 (
    echo [run.bat] Installing deps, try vendor/ offline first...
    "%PY%" -m pip install --no-index --find-links=vendor -r requirements.txt
    if errorlevel 1 (
        echo [run.bat] vendor offline install failed, try online...
        "%PY%" -m pip install -r requirements.txt
    )
)

echo [run.bat] Starting: Mock data - clean - DB - research plan - dashboard
"%PY%" main.py

echo.
echo [run.bat] Dashboard exited. Press any key to close...
pause
