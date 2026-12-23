@echo off
rem Starts Lumen. The first start also installs the Python packages it needs.
title Lumen
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Preparing Lumen for the first time. This can take a few minutes...
    py -3 -m venv .venv 2>nul || python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Lumen needs Python. Install it from https://www.python.org/downloads/ and start Lumen again.
    pause
    exit /b 1
)

rem Install packages only when requirements.txt has changed
fc /b requirements.txt .venv\installed.txt >nul 2>&1
if errorlevel 1 (
    echo Installing the packages Lumen needs...
    .venv\Scripts\python.exe -m pip install --quiet --disable-pip-version-check -r requirements.txt
    if errorlevel 1 (
        echo.
        echo The packages could not be installed. Check your internet connection and start Lumen again.
        pause
        exit /b 1
    )
    copy /y requirements.txt .venv\installed.txt >nul
)

.venv\Scripts\python.exe run.py %*
if errorlevel 1 pause
