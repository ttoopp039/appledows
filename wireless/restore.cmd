@echo off
setlocal
set "PODDESK_SETUP=%~dp0install.ps1"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "$ErrorActionPreference='Stop'; $argsLine='-NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File '+[char]34+$env:PODDESK_SETUP+[char]34+' -Action Restore'; $p=Start-Process -Verb RunAs -WindowStyle Hidden -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList $argsLine -PassThru -Wait; exit $p.ExitCode"
if errorlevel 1 (
  echo Restore failed or cancelled. Check "%ProgramFiles%\PodDeskWireless\setup.log".
) else (
  echo Restore completed.
)
pause
