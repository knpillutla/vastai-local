@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%"

set "FAST_MODE=0"
set "DEPLOY_API=0"
for %%A in (%*) do (
    if /I "%%~A"=="--fast" set "FAST_MODE=1"
    if /I "%%~A"=="--deploy" set "DEPLOY_API=1"
)

echo ============================================================================
echo   Lumina Studio — Restarting Containers
echo ============================================================================

if "%FAST_MODE%"=="1" (
    echo   Quick restart ^(no rebuild^)...
    docker compose restart
    if errorlevel 1 (
        popd
        exit /b 1
    )
    echo   [OK] Lumina Studio restarted at http://127.0.0.1:8765
    popd
    exit /b 0
)

call "%SCRIPT_DIR%stop-lumina-studio.bat"
if "%DEPLOY_API%"=="1" (
    call "%SCRIPT_DIR%start-lumina-studio.bat"
) else (
    call "%SCRIPT_DIR%start-lumina-studio.bat" --skip-deploy
)

popd
exit /b %ERRORLEVEL%
