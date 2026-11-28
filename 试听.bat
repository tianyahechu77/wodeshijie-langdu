@echo off
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="" (
  set /p TEXT=请输入要试听的文字: 
) else (
  set "TEXT=%~1"
)
python "%~dp0朗读主程序.py" --say "%TEXT%"
pause

