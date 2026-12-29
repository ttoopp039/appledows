@echo off
rem Restore the original Bluetooth driver and unregister PodDeskBluetooth.
rem The shared USBip package is left installed.
powershell.exe -NoProfile -Command "$p = Start-Process -Verb RunAs -FilePath (Join-Path $env:ProgramFiles 'PodDeskBluetooth\poddesk-bluetooth.exe') -ArgumentList '--uninstall' -PassThru -Wait -WindowStyle Hidden -ErrorAction Stop; exit $p.ExitCode"
if errorlevel 1 (
  echo Restore failed or was cancelled. Check the PodDeskBluetooth service log.
) else (
  echo Native Bluetooth restored. PodDeskBluetooth service removed.
)
pause
