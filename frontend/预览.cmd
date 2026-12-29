@echo off
setlocal
set "pythonw=%~dp0..\.venv\Scripts\pythonw.exe"
if exist "%pythonw%" (
    start "" "%pythonw%" "%~dp0preview.py"
) else (
    py -3.13 "%~dp0preview.py"
    if errorlevel 1 pause
)
