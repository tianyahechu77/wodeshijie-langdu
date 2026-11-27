@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "run.pid" (
  echo 没有找到运行中的实例。
  pause
  exit /b 0
)
set /p PID=<run.pid
taskkill /PID %PID% /F >nul 2>&1
del "run.pid" >nul 2>&1
echo 已停止（PID %PID%）。
timeout /t 2 >nul
