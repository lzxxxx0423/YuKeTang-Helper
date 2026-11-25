@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Yuketang Helper - DEMO MODE - fake model
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" goto noenv
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
echo.
echo   DEMO MODE: local fake model, no API key needed.
echo   Answers are NOT real - only to verify the whole pipeline works.
echo.
"%PY%" main.py --panel --mock %*
pause
exit /b 0
:noenv
echo [X] Run the main launcher once first to set up the environment.
pause
exit /b 1
