@echo off
setlocal enableextensions
cd /d "%~dp0"
title AI Text to Speech
echo ==============================================
echo   AI TEXT TO SPEECH - launcher
echo ==============================================

rem ---- 1. Find Python (3.10 or newer) ----
set "PY_CMD="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
    python --version >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [ERROR] Python was not found.
    echo Install Python 3.11 from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
    pause
    exit /b 1
)
%PY_CMD% -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required. Please install Python 3.11.
    pause
    exit /b 1
)

rem ---- 2. Create the virtual environment if missing ----
if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment in .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Could not create the virtual environment.
        pause
        exit /b 1
    )
)

rem ---- 3. Activate it ----
call ".venv\Scripts\activate.bat"
if errorlevel 1 (
    echo [ERROR] Could not activate the virtual environment.
    pause
    exit /b 1
)

rem ---- 4. Install dependencies only when something is missing ----
python -c "import streamlit, edge_tts, docx, imageio_ffmpeg" >nul 2>&1
if errorlevel 1 (
    echo Installing dependencies ^(first run only, needs internet^) ...
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Dependency installation failed. Check your internet connection and try again.
        pause
        exit /b 1
    )
)

rem ---- 5. Launch ----
echo Starting the app - your browser will open automatically. Press Ctrl+C here to stop.
python -m streamlit run app.py --browser.gatherUsageStats false
if errorlevel 1 (
    echo [ERROR] The app stopped with an error. See logs\app.log for details.
    pause
    exit /b 1
)
endlocal
