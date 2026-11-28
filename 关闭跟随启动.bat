@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "%~dp0跟随启动.py" uninstall
pause
