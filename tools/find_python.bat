@echo off
rem Locate a Python interpreter and set PYEXE / PYW. Exit code 1 if not found.
set "PYEXE="
set "PYW="
if exist "%~dp0..\.venv\Scripts\python.exe" set "PYEXE=%~dp0..\.venv\Scripts\python.exe"
if exist "%~dp0..\.venv\Scripts\pythonw.exe" set "PYW=%~dp0..\.venv\Scripts\pythonw.exe"
if not defined PYEXE for %%I in (python.exe) do if not defined PYEXE set "PYEXE=%%~$PATH:I"
if not defined PYW for %%I in (pythonw.exe) do if not defined PYW set "PYW=%%~$PATH:I"
if not defined PYEXE (
  where py >nul 2>nul
  if not errorlevel 1 for /f "usebackq delims=" %%I in (`py -3 -c "import sys;print(sys.executable)" 2^>nul`) do if not defined PYEXE set "PYEXE=%%I"
)
if not defined PYEXE goto :nopython
if defined PYW goto :eof
for %%I in ("%PYEXE%") do set "PYW=%%~dpIpythonw.exe"
if exist "%PYW%" goto :eof
set "PYW=%PYEXE%"
goto :eof
:nopython
echo.
echo Python 3.9+ not found.
echo Please install 64-bit Python from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during setup.
echo.
exit /b 1