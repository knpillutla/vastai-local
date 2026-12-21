@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%"

echo ============================================================================
echo   Lumina Studio — Stopping Containers
echo ============================================================================

docker compose down
if errorlevel 1 (
    echo   [Note] docker compose down returned an error ^(Docker may not be running^).
)

:: Also stop any standalone local Python instance listening on 8765
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8765 " ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)

echo.
echo   [OK] Lumina Studio stopped.
popd
exit /b 0
