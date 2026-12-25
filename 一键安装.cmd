@echo off
rem wb-armor one-click setup for a clean Windows machine:
rem winget installs Python/Node if missing, then dual-line login + config + start.
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
echo.
echo setup finished (exit %ERRORLEVEL%). Daily use: double-click the launcher cmd.
pause
endlocal
