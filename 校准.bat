@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=python"
where python >nul 2>&1 || set "PY=py -3"
%PY% "%~dp0校准聊天区域.py"
echo.
echo 结果图片在 _校准 目录：对照标注图，把聊天文字的实际位置填进 config.json 的 region（相对比例 0~1）。
pause
