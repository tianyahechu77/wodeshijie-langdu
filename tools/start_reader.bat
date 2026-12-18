@echo off
call "%~dp0find_python.bat"
if errorlevel 1 exit /b 1
pushd "%~dp0.."
start "" "%PYW%" "tools\run_reader.pyw"
popd
exit /b 0