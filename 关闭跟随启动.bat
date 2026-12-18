@echo off
call "%~dp0tools\find_python.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
"%PYEXE%" "%~dp0tools\launcher.py" follow_off
pause