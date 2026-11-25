@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Yuketang Helper - do not close this window

set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%PY%" goto run

echo [..] first run: creating venv ...
where py >nul 2>nul
if errorlevel 1 set "BOOT=python"
if not errorlevel 1 set "BOOT=py -3"
%BOOT% -m venv ".venv"
if errorlevel 1 goto novenv
"%PY%" -m pip install --upgrade pip >nul 2>nul
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto nodeps

:run
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
echo.
echo   ==========================================================
echo    Changjiang Yuketang Helper
echo    - the app panel window opens automatically
echo    - keep this black window open while it works
echo    - to quit: close this window or use the Stop shortcut
echo   ==========================================================
echo.
"%PY%" main.py --panel %*
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" echo [X] exited with code %RC% - see message above
pause
exit /b %RC%

:novenv
echo [X] failed to create venv. Install Python 3.10+ first.
pause
exit /b 1

:nodeps
echo [X] failed to install dependencies.
pause
exit /b 1
