@echo off
setlocal
title DropDeck - Twitch / Kick drops dashboard
cd /d "%~dp0"

set "PYCMD="
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYCMD=python"
if not defined PYCMD (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYCMD=py -3"
)
if not defined PYCMD (
  echo Python 3.11 or newer is required.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo First run: creating the local environment...
  %PYCMD% -m venv .venv || goto :fail
)

.venv\Scripts\python.exe -c "import dropdeck, httpx, yaml, websockets, cryptography" >nul 2>nul
if errorlevel 1 (
  echo Installing DropDeck...
  .venv\Scripts\python.exe -m pip install --quiet --upgrade pip || goto :fail
  .venv\Scripts\python.exe -m pip install --quiet . || goto :fail
)

echo Starting DropDeck... the dashboard will open in your browser.
.venv\Scripts\python.exe -m dropdeck %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo Failed to start. Please check the error above.
pause
exit /b 1
