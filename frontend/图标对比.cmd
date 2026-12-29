@echo off
setlocal
pushd "%~dp0.." || exit /b 1
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m frontend.gallery
) else (
    py -3.13 -m frontend.gallery
    if errorlevel 1 pause
)
popd
