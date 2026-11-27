@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=python"
where python >nul 2>&1 || set "PY=py -3"
if "%~1"=="" (
  set /p TEXT=请输入要试听的文字: 
) else (
  set "TEXT=%~1"
)
%PY% "%~dp0mchat.py" --say "%TEXT%"
echo.
pause
