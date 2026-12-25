@echo off
chcp 65001 >nul
title DropDeck - Twitch / Kick drops dashboard
cd /d "%~dp0"

set "PYCMD="
python --version >nul 2>nul && set "PYCMD=python"
if not defined PYCMD (
  py -3 --version >nul 2>nul && set "PYCMD=py -3"
)
if not defined PYCMD (
  echo Python 3.11+ not found. Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo First run: creating the local environment...
  %PYCMD% -m venv .venv || goto :fail
  .venv\Scripts\python.exe -m pip install --quiet --upgrade pip || goto :fail
  .venv\Scripts\python.exe -m pip install --quiet . || goto :fail
)

echo Starting DropDeck... the dashboard will open in your browser.
.venv\Scripts\python.exe -m dropdeck
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo Failed to start. Please check the error above.
pause
exit /b 1
