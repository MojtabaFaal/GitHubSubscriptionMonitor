@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
  echo Python 3.15 or newer is required. Install the latest stable Python and try again.
  pause
  exit /b 1
)
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,15) else 1)"
if errorlevel 1 (
  echo Python 3.15 or newer is required.
  pause
  exit /b 1
)
py -3 GitHubSubscriptionMonitor.py
if errorlevel 1 pause
