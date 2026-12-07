@echo off
rem Morning autostart: setup_morning.bat (-> v4) or setup_morning.bat v3 (rollback)
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%1' -Verb RunAs"
    exit /b
)
set TO=%1
if "%TO%"=="" set TO=v4
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\setup_morning.ps1" -To %TO%
echo.
pause
