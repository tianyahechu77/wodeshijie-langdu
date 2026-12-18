@echo off
call "%~dp0tools\find_python.bat"
if errorlevel 1 exit /b 1
"%PYEXE%" "%~dp0tools\launcher.py" stop
timeout /t 2 >nul