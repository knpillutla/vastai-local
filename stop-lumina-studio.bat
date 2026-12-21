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

:: Also stop any standalone local python.exe listening on 8765 (NEVER kill Docker Desktop!)
powershell -NoProfile -Command "$pids = (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue).OwningProcess | Select-Object -Unique; foreach ($p in $pids) { $proc = Get-Process -Id $p -ErrorAction SilentlyContinue; if ($proc -and $proc.ProcessName -match '^python') { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue } }"

echo.
echo   [OK] Lumina Studio stopped.
popd
exit /b 0
