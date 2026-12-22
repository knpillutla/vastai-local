@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%"

set "FAST_MODE=0"
set "DEPLOY_API=0"
set "UI_ONLY=0"
for %%A in (%*) do (
    if /I "%%~A"=="--fast" set "FAST_MODE=1"
    if /I "%%~A"=="--deploy" set "DEPLOY_API=1"
    if /I "%%~A"=="--ui-only" set "UI_ONLY=1"
)

echo ============================================================================
echo   Lumina Studio — Restarting Containers
echo ============================================================================

if "%UI_ONLY%"=="1" (
    echo   Rebuilding ^& restarting ONLY lumina-ui ^(worker ^& GPU stay 100%% uninterrupted^)...
    docker compose up -d --build --no-deps lumina-ui
    if errorlevel 1 (
        popd
        exit /b 1
    )
    echo   [OK] lumina-ui restarted cleanly at http://127.0.0.1:8765 ^(running jobs untouched^)
    popd
    exit /b 0
)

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
