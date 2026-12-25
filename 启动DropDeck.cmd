@echo off
chcp 65001 >nul
title DropDeck · 双平台掉落挂机
cd /d "%~dp0"

set "PYCMD="
python --version >nul 2>nul && set "PYCMD=python"
if not defined PYCMD (
  py -3 --version >nul 2>nul && set "PYCMD=py -3"
)
if not defined PYCMD (
  echo 未找到 Python 3.11+。请到 https://www.python.org/downloads/ 安装并勾选 "Add python.exe to PATH"。
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo 首次运行：正在创建本地环境...
  %PYCMD% -m venv .venv || goto :fail
  .venv\Scripts\python.exe -m pip install --quiet --upgrade pip || goto :fail
  .venv\Scripts\python.exe -m pip install --quiet . || goto :fail
)

echo 正在启动 DropDeck... 浏览器将自动打开管理页面。
.venv\Scripts\python.exe -m dropdeck
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo 启动失败，请把上面的报错发给我。
pause
exit /b 1
