@echo off
chcp 65001 >nul
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\_设虚拟内存.ps1"
type "%~dp0logs\pagefile.txt"
echo.
echo 改完需要重启才完全生效（当前游戏可以先不关）。
pause
