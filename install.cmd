@echo off
rem DropDeck one-shot installer: venv + dependencies + "drops" on PATH.
rem Run this after cloning, from anywhere. Safe to re-run (idempotent).
setlocal
cd /d "%~dp0"

rem The Microsoft Store alias passes "where python" but fails when executed,
rem so actually run it. Fall back to the py launcher.
set "PYCMD="
python --version >nul 2>nul && set "PYCMD=python"
if not defined PYCMD (
  py -3 --version >nul 2>nul && set "PYCMD=py -3"
)
if not defined PYCMD (
  echo Python 3.11+ was not found on PATH.
  echo Install it from https://www.python.org/downloads/ and tick
  echo "Add python.exe to PATH" during the install, then run this again.
  pause
  exit /b 1
)

if not exist .venv (
  echo Creating virtual environment...
  %PYCMD% -m venv .venv
  if errorlevel 1 (
    echo Failed to create .venv
    pause
    exit /b 1
  )
)

echo Installing DropDeck...
.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
.venv\Scripts\python.exe -m pip install --quiet .
if errorlevel 1 (
  echo Installation failed - see the messages above.
  pause
  exit /b 1
)

rem Put "drops" on PATH via a shim folder (NOT .venv\Scripts - that would
rem shadow python/pip for every terminal).
set "SHIM=%LOCALAPPDATA%\DropDeck\bin"
if not exist "%SHIM%" mkdir "%SHIM%"
> "%SHIM%\drops.cmd" echo @echo off
>>"%SHIM%\drops.cmd" echo "%~dp0.venv\Scripts\python.exe" -m dropdeck %%*

powershell -NoProfile -Command "$p=[Environment]::GetEnvironmentVariable('Path','User'); if ($p -notlike '*%SHIM%*') { [Environment]::SetEnvironmentVariable('Path', $p.TrimEnd(';')+';%SHIM%', 'User'); Write-Host 'Added DropDeck to your PATH.' } else { Write-Host 'PATH already configured.' }"

echo.
echo  Done! Open a NEW terminal and type:  drops
echo  Dashboard: http://127.0.0.1:8787/
echo  (If you move this folder later, run install.cmd again.)
pause