@echo off
rem wb-armor - open guided setup; services start after user chooses clients
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch-app.ps1"
if errorlevel 2 (
  echo.
  echo python not found in PATH - install Python 3.10+ first.
  pause
)
endlocal
