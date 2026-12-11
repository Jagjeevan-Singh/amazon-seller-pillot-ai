@echo off
setlocal
cd /d "%~dp0"
echo Starting SellerPilot AI on the local workstation...
powershell.exe -NoProfile -File "%~dp0scripts\start.ps1" -SkipMigrations -Production -OpenBrowser
if errorlevel 1 (
  echo SellerPilot could not start. Review .cache\runtime\api.err.log and web.err.log.
  pause
)
endlocal
