@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "%~dp0朗读主程序.py" --status
pause

