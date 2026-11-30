@echo off
pushd "%~dp0.."
start "" ".venv\Scripts\pythonw.exe" "tools\run_reader.pyw"
popd
exit
