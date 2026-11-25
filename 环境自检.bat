@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Yuketang Helper - self test
set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" goto noenv
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
echo === 1/3 identify pipeline ===
"%PY%" _selftest.py
echo.
echo === 2/3 browser pipeline ===
"%PY%" _selftest_browser.py
echo.
echo === 3/3 end to end ===
"%PY%" _selftest_e2e.py
echo.
echo All three passed = code is fine, just fill config.yaml.
pause
exit /b 0
:noenv
echo [X] Run the main launcher once first to set up the environment.
pause
exit /b 1
