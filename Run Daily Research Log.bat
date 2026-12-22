@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -m research.daily_research_log --refresh
) else (
  python -m research.daily_research_log --refresh
)
if errorlevel 1 (
  echo Daily research update failed. Check the error above.
  pause
  exit /b 1
)
echo Daily research log is up to date.
pause
