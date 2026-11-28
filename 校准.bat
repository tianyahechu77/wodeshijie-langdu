@echo off
chcp 65001 >nul
cd /d "%~dp0"
python "%~dp0校准聊天区域.py"
echo.
echo 结果图片在 _校准 目录，把图里的聊天框位置告诉 AI 来调 config.json 的 region。
pause
