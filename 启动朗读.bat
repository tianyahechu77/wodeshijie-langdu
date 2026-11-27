@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYW="
rem 优先用 runtime_path.txt 里记下的 pythonw，其次找沙箱/便携运行时自带的，最后退回 PATH
if exist "%~dp0runtime_path.txt" set /p PYW=<"%~dp0runtime_path.txt"
if not defined PYW for /d %%D in ("%LOCALAPPDATA%\Doubao\User Data\sandbox_runtime\bases\*") do if exist "%%~D\python\pythonw.exe" set "PYW=%%~D\python\pythonw.exe"
if not defined PYW for /f "delims=" %%P in ('where pythonw 2^>nul') do if not defined PYW set "PYW=%%P"
if not defined PYW (
  echo 找不到 pythonw.exe，请先安装 Python 3。
  pause
  exit /b 1
)
start "" "%PYW%" "%~dp0mchat.py"
echo 已在后台启动（无窗口）。日志在 logs\mchat.log
timeout /t 2 >nul
