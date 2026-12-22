@echo off
setlocal EnableExtensions
title Set up Backtest Lab
color 1F

cd /d "%~dp0"

echo.
echo ============================================================
echo                   SET UP BACKTEST LAB
echo ============================================================
echo.
echo This installer will:
echo   1. Check Python 3.11 or newer
echo   2. Create the private .venv environment if it is missing
echo   3. Install or update the required packages
echo   4. Open Backtest Lab when setup is complete
echo.
echo Existing market data, strategies, configurations, and results
echo will not be deleted or replaced.
echo.

set "USE_PY_LAUNCHER=0"
where py.exe >nul 2>&1
if not errorlevel 1 set "USE_PY_LAUNCHER=1"

if "%USE_PY_LAUNCHER%"=="0" (
    where python.exe >nul 2>&1
    if errorlevel 1 goto :python_missing
)

echo Checking the Python version...
if "%USE_PY_LAUNCHER%"=="1" (
    py.exe -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
) else (
    python.exe -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
)
if errorlevel 1 goto :python_old

if not exist "requirements.txt" (
    color 4F
    echo ERROR: requirements.txt is missing from this folder.
    echo Download or copy the complete Backtest Lab project and try again.
    echo.
    pause
    exit /b 1
)

if /i "%BACKTEST_LAB_SETUP_VALIDATE_ONLY%"=="1" (
    echo Setup launcher validation completed successfully.
    exit /b 0
)

if not exist ".venv\Scripts\python.exe" (
    echo.
    echo Creating the Backtest Lab Python environment...
    if "%USE_PY_LAUNCHER%"=="1" (
        py.exe -3 -m venv ".venv"
    ) else (
        python.exe -m venv ".venv"
    )
    if errorlevel 1 goto :setup_failed
) else (
    echo.
    echo Existing Backtest Lab environment found. It will be updated safely.
)

echo.
echo Updating the package installer...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check
if errorlevel 1 goto :setup_failed

echo.
echo Installing Backtest Lab requirements...
echo This can take several minutes on the first setup.
".venv\Scripts\python.exe" -m pip install --requirement "requirements.txt" --disable-pip-version-check
if errorlevel 1 goto :install_failed

echo.
echo Verifying the installation...
".venv\Scripts\python.exe" -c "import pandas, yfinance, plotly, pyarrow, yaml, fastapi, uvicorn; print('All required packages are ready.')"
if errorlevel 1 goto :setup_failed

if not exist "frontend\dist\index.html" (
    where npm.cmd >nul 2>&1
    if errorlevel 1 goto :node_missing
    echo.
    echo Building the Backtest Lab interface...
    pushd "frontend"
    call npm.cmd install --no-audit --no-fund
    if errorlevel 1 (
        popd
        goto :setup_failed
    )
    call npm.cmd run build
    if errorlevel 1 (
        popd
        goto :setup_failed
    )
    popd
)

color 2F
echo.
echo ============================================================
echo                  SETUP COMPLETED SUCCESSFULLY
echo ============================================================
echo.
echo Backtest Lab will open now.
echo For future use, double-click Open Backtest Lab.bat.
echo.
timeout /t 3 /nobreak >nul
call "Open Backtest Lab.bat"
exit /b %errorlevel%

:python_missing
color 4F
echo ERROR: Python was not found on this computer.
echo.
echo Install Python 3.11 or newer from:
echo https://www.python.org/downloads/windows/
echo.
echo During installation, select "Add Python to PATH".
echo Then double-click this setup file again.
echo.
pause
exit /b 1

:python_old
color 4F
echo ERROR: Backtest Lab requires Python 3.11 or newer.
echo.
echo Install a current Python version from:
echo https://www.python.org/downloads/windows/
echo.
pause
exit /b 1

:install_failed
color 4F
echo.
echo ERROR: The required packages could not be downloaded or installed.
echo Check the internet connection and try this setup file again.
echo Existing project files were not removed.
echo.
pause
exit /b 1

:setup_failed
color 4F
echo.
echo ERROR: Backtest Lab setup could not be completed.
echo Copy the error shown above and send it to the project owner.
echo Existing project files were not removed.
echo.
pause
exit /b 1

:node_missing
color 4F
echo ERROR: The built interface is missing and Node.js was not found.
echo Install Node.js, then run this setup again, or use a package
echo that includes frontend\dist.
pause
exit /b 1
