@echo off
setlocal EnableDelayedExpansion

set "SCRIPT_DIR=%~dp0"
pushd "%SCRIPT_DIR%"

set "SKIP_DEPLOY=0"
set "VAST_ENV=prod"
for %%A in (%*) do (
    if /I "%%~A"=="--skip-deploy" set "SKIP_DEPLOY=1"
    if /I "%%~A"=="dev" set "VAST_ENV=dev"
)

echo ============================================================================
echo   Lumina Studio — Deploy Vast.ai API + Build ^& Start Docker Containers
echo ============================================================================

:: Step 1: Deploy any local API changes to active Vast.ai instance(s) (prod Video Box + optional RTX 3090 Image Box)
if "%SKIP_DEPLOY%"=="0" (
    echo.
    echo [1/3] Checking active Vast.ai '%VAST_ENV%' ^& 'image' instances ^& deploying API changes...
    python "%SCRIPT_DIR%scripts\deploy_api.py" --env %VAST_ENV%
    if errorlevel 1 (
        echo   [Note] Vast.ai '%VAST_ENV%' API deploy skipped ^(no active '%VAST_ENV%' instance running or unreachable^).
        echo          Run `.\vast.bat prod provision` when ready to start cloud GPU instance^(s^).
    ) else (
        echo   [OK] Vast.ai '%VAST_ENV%' Video API deployed and healthy.
    )
    python "%SCRIPT_DIR%scripts\deploy_api.py" --env image >nul 2>&1
    if not errorlevel 1 (
        echo   [OK] Vast.ai 'image' ^(RTX 3090^) Image API deployed and healthy ^(Split-GPU Mode active!^).
    )
) else (
    echo [1/3] Skipping Vast.ai API deploy ^(--skip-deploy^).
)

:: Step 2: Resolve shared LUMINA_DATA_DIR from config.toml (fallback: Downloads\vast-stories)
echo.
echo [2/3] Preparing Docker volumes ^& building Lumina UI + Story Worker containers...
for /f "usebackq delims=" %%D in (`python -c "import os, pathlib, tomllib; p=pathlib.Path('config.toml'); cfg=tomllib.loads(p.read_text('utf-8')) if p.exists() else {}; d=(cfg.get('studio') or {}).get('base_dir') or '~/Downloads/vast-stories'; out=pathlib.Path(d).expanduser().resolve(); out.mkdir(parents=True, exist_ok=True); print(out)"`) do (
    set "LUMINA_DATA_DIR=%%D"
)
if not defined LUMINA_DATA_DIR set "LUMINA_DATA_DIR=%USERPROFILE%\Downloads\vast-stories"
if not exist "%LUMINA_DATA_DIR%" mkdir "%LUMINA_DATA_DIR%"
if not exist "%SCRIPT_DIR%.vast_instance_state.json" echo []>"%SCRIPT_DIR%.vast_instance_state.json"

echo   Shared Studio Data Dir: %LUMINA_DATA_DIR%

:: Free port 8765 ONLY if an old local python.exe is listening (NEVER kill Docker Desktop!)
powershell -NoProfile -Command "$pids = (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue).OwningProcess | Select-Object -Unique; foreach ($p in $pids) { $proc = Get-Process -Id $p -ErrorAction SilentlyContinue; if ($proc -and $proc.ProcessName -match '^python') { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue } }"

docker info >nul 2>&1
if errorlevel 1 (
    echo.
    echo [ERROR] Docker Desktop is not running. Please start Docker Desktop and re-run start-lumina-studio.bat.
    popd
    exit /b 1
)

docker compose up -d --build
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to build or start Lumina Studio Docker containers.
    popd
    exit /b 1
)

:: Step 3: Wait for UI container health and launch browser
echo.
echo [3/3] Waiting for Lumina Studio UI ^(http://127.0.0.1:8765^) to come online...
for /L %%i in (1,1,20) do (
    powershell -NoProfile -Command "try { $r = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8765/api/meta' -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }"
    if !errorlevel! equ 0 goto :ready
    timeout /t 2 /nobreak >nul
)

:ready
echo.
echo ============================================================================
echo   Lumina Studio Containers Running:
echo     - lumina-ui           : http://127.0.0.1:8765
echo     - lumina-story-worker : http://127.0.0.1:8766
echo   Logs: docker compose logs -f
echo   Stop: docker compose down
echo ============================================================================
start "" "http://127.0.0.1:8765"

popd
exit /b 0
