@echo off
setlocal
title Backtest Lab
color 1F
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    color 4F
    echo ERROR: Python environment missing. Run Setup Backtest Lab.bat first.
    pause
    exit /b 1
)
if not exist "frontend\dist\index.html" (
    color 4F
    echo ERROR: Built interface missing. Run Setup Backtest Lab.bat first.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m backtester.launch
if errorlevel 1 (
    color 4F
    echo.
    echo Backtest Lab stopped with an error. Copy the message above if you need help.
    pause
    exit /b 1
)
endlocal
