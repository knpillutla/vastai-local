@echo off
setlocal enabledelayedexpansion

set "SCRIPT_DIR=%~dp0"
set "VAST_SCRIPTS=%SCRIPT_DIR%services\vast-gpu-provisioner\scripts"
set "VAST_CONFIG=%SCRIPT_DIR%config.toml"
set "PY_CMD=python"
where python >nul 2>&1
if errorlevel 1 set "PY_CMD=py -3"
set "ENV=%~1"
set "ROLE="
set "PHASE=%~2"
set "EXTRA=%~3"
set "SHIFT_CNT=2"

if "%ENV%"=="" goto :usage
if /I "%ENV%"=="-h" goto :usage
if /I "%ENV%"=="--help" goto :usage
if /I "%ENV%"=="help" goto :usage

if /I not "%ENV%"=="dev" if /I not "%ENV%"=="prod" (
    echo [ERROR] Invalid environment "%ENV%". Must be "dev" or "prod".
    echo.
    goto :usage
)

REM Optional role argument: vast.bat <dev|prod> <image|video> <phase> [args...]
if /I "%~2"=="image" (
    set "ROLE=image"
    set "PHASE=%~3"
    set "EXTRA=%~4"
    set "SHIFT_CNT=3"
) else if /I "%~2"=="video" (
    set "ROLE=video"
    set "PHASE=%~3"
    set "EXTRA=%~4"
    set "SHIFT_CNT=3"
)

if "%PHASE%"=="" (
    echo [ERROR] Missing phase argument.
    echo.
    goto :usage
)

REM Map (ENV, ROLE) -> target config environment name
set "TARGET_ENV=%ENV%"
if /I "%ENV%"=="prod" if /I "%ROLE%"=="image" set "TARGET_ENV=image"
set "SSH_ALIAS=vast-video-%ENV%"
if /I "%TARGET_ENV%"=="image" set "SSH_ALIAS=vast-image-3090"

if /I "%PHASE%"=="bootstrap" goto :phase_bootstrap
if /I "%PHASE%"=="build"     goto :phase_build
if /I "%PHASE%"=="provision" goto :phase_provision
if /I "%PHASE%"=="deploy"    goto :phase_deploy
if /I "%PHASE%"=="run"       goto :phase_run
if /I "%PHASE%"=="download"  goto :phase_download
if /I "%PHASE%"=="full"      goto :phase_full
if /I "%PHASE%"=="status"    goto :phase_status
if /I "%PHASE%"=="destroy"   goto :phase_destroy

echo [ERROR] Unknown phase "%PHASE%".
echo.
goto :usage

REM ============================================================================
REM PHASE 1: BOOTSTRAP (Create bare-bones instance + install stack & models)
REM ============================================================================
:phase_bootstrap
echo ============================================================================
echo [%ENV%] PHASE: BOOTSTRAP (Create bare-bones instance + Setup ^& Models)
echo ============================================================================
call "%SCRIPT_DIR%scripts\create_instance.bat" --env %ENV%
if errorlevel 1 exit /b %errorlevel%

echo.
echo [%ENV%] Running remote setup...
call "%SCRIPT_DIR%scripts\setup_instance.bat" --env %ENV%
exit /b %errorlevel%

REM ============================================================================
REM PHASE 2: BUILD (Sync scripts from running instance + build & push Docker image)
REM ============================================================================
:phase_build
echo ============================================================================
echo [%ENV%] PHASE: BUILD (Sync scripts + Build ^& Push Docker image)
echo ============================================================================
call "%SCRIPT_DIR%build_image.bat" --env %ENV% --sync-from-instance
exit /b %errorlevel%

REM ============================================================================
REM PHASE 3: PROVISION (Fast provision from your pre-baked Docker image)
REM          prod defaults to --video-only (4 workers); use "prod image" for image box
REM ============================================================================
:phase_provision
echo ============================================================================
if "%ROLE%"=="" (
    if /I "%ENV%"=="prod" (
        echo [%ENV%] PHASE: PROVISION ^(Video-only default, 4 workers^)
    ) else (
        echo [%ENV%] PHASE: PROVISION ^(From custom Docker image^)
    )
) else (
    echo [%ENV% %ROLE%] PHASE: PROVISION ^(From custom Docker image, 4 workers default^)
)
echo ============================================================================
set "PROV_ARGS="
shift
shift
if "%SHIFT_CNT%"=="3" shift
:collect_prov_args
if "%~1"=="" goto :run_prov_args
set "PROV_ARGS=!PROV_ARGS! %1"
shift
goto :collect_prov_args
:run_prov_args
if /I "%ENV%"=="prod" if /I "%ROLE%"=="image" (
    call "%SCRIPT_DIR%provision_instance.bat" --env image --download-models!PROV_ARGS!
) else if /I "%ENV%"=="prod" if /I "%ROLE%"=="video" (
    %PY_CMD% "%VAST_SCRIPTS%\orchestrate_prod.py" --config "%VAST_CONFIG%" --env prod!PROV_ARGS!
) else if /I "%ENV%"=="prod" (
    %PY_CMD% "%VAST_SCRIPTS%\orchestrate_prod.py" --config "%VAST_CONFIG%" --env prod!PROV_ARGS!
) else (
    call "%SCRIPT_DIR%provision_instance.bat" --env dev!PROV_ARGS!
)
exit /b %errorlevel%

REM ============================================================================
REM PHASE 4: RUN (Generate video on instance + timed download to Downloads)
REM ============================================================================
:phase_run
echo ============================================================================
echo [%ENV%] PHASE: RUN (Generate video + Download MP4 to Downloads)
echo ============================================================================
if /I "%ENV%"=="prod" goto :run_prod
goto :run_dev

:run_prod
if "%EXTRA%"=="" (
    ssh -t %SSH_ALIAS% "bash /workspace/run_ltx25.sh"
) else (
    ssh -t %SSH_ALIAS% "bash /workspace/run_ltx25.sh '%EXTRA%'"
)
goto :run_after

:run_dev
if "%EXTRA%"=="" (
    ssh -t %SSH_ALIAS% "HF_HOME=/workspace/models python3 /workspace/test_video_gen.py"
) else (
    ssh -t %SSH_ALIAS% "HF_HOME=/workspace/models python3 /workspace/test_video_gen.py --prompt '%EXTRA%'"
)
goto :run_after

:run_after
if errorlevel 1 exit /b %errorlevel%

echo.
echo [%ENV%] Downloading generated MP4 to Downloads folder...
call "%SCRIPT_DIR%download_outputs.bat" --env %ENV%
exit /b %errorlevel%

REM ============================================================================
REM DOWNLOAD ONLY (Timed download of generated MP4 to Downloads)
REM ============================================================================
:phase_download
echo ============================================================================
echo [%ENV%] PHASE: DOWNLOAD (Timed MP4 download to Downloads)
echo ============================================================================
call "%SCRIPT_DIR%download_outputs.bat" --env %ENV%
exit /b %errorlevel%

REM ============================================================================
REM FULL PIPELINE (Bootstrap -> Generate Video -> Timed Download to Downloads)
REM ============================================================================
:phase_full
echo ============================================================================
echo [%ENV%] PHASE: FULL (Bootstrap -^> Generate Video -^> Download MP4)
echo ============================================================================
call "%SCRIPT_DIR%scripts\create_instance.bat" --env %ENV%
if errorlevel 1 exit /b %errorlevel%

call "%SCRIPT_DIR%scripts\setup_instance.bat" --env %ENV%
if errorlevel 1 exit /b %errorlevel%

if /I "%ENV%"=="prod" (
    ssh -t %SSH_ALIAS% "bash /workspace/run_ltx25.sh"
) else (
    ssh -t %SSH_ALIAS% "HF_HOME=/workspace/models python3 /workspace/test_video_gen.py"
)
if errorlevel 1 exit /b %errorlevel%

call "%SCRIPT_DIR%download_outputs.bat" --env %ENV%
exit /b %errorlevel%

REM ============================================================================
REM STATUS (List active Vast.ai instances)
REM ============================================================================
:phase_status
call "%SCRIPT_DIR%status.bat" --env %TARGET_ENV%
exit /b %errorlevel%

REM ============================================================================
REM DEPLOY (Auto-detect 1..4 workers, upload latest GPU API + daemon, restart)
REM ============================================================================
:phase_deploy
echo ============================================================================
echo [%ENV%] PHASE: DEPLOY (Auto-detect 1-4 workers + restart FastAPI)
echo ============================================================================
set "DEPLOY_ARGS="
set "WATCH_FLAG=--watch"
set "EXIT_FLAG=--exit-when-full"
shift
shift
if "%SHIFT_CNT%"=="3" shift
:collect_deploy_args
if "%~1"=="" goto :run_deploy_args
if /I "%~1"=="--once" (
    set "WATCH_FLAG="
) else if /I "%~1"=="--no-watch" (
    set "WATCH_FLAG="
) else if /I "%~1"=="--keep-watching" (
    set "EXIT_FLAG="
) else (
    set "DEPLOY_ARGS=!DEPLOY_ARGS! %1"
)
shift
goto :collect_deploy_args
:run_deploy_args
%PY_CMD% "%VAST_SCRIPTS%\deploy_api.py" --config "%VAST_CONFIG%" --env %TARGET_ENV% --max-workers 4 %WATCH_FLAG% %EXIT_FLAG%!DEPLOY_ARGS!
exit /b %errorlevel%

REM ============================================================================
REM DESTROY (Destroy tracked instance for dev or prod [image|video])
REM ============================================================================
:phase_destroy
echo ============================================================================
echo [%ENV% %ROLE%] PHASE: DESTROY (target=%TARGET_ENV%)
echo ============================================================================
call "%SCRIPT_DIR%destroy_instance.bat" --env %TARGET_ENV% -y
exit /b %errorlevel%

REM ============================================================================
REM USAGE
REM ============================================================================
:usage
echo Usage:
echo   vast.bat ^<dev^|prod^> [image^|video] ^<phase^> [options...]
echo.
echo Phases:
echo   bootstrap   Create bare-bones instance + setup SSH/packages/models
echo               (dev: Wan2.1-T2V-1.3B ^| prod: LTX-2.5 + LoRAs)
echo   build       Sync scripts from running instance + build ^& push Docker image
echo   provision   Fast provision from custom Docker image (prod defaults to --video-only, 4 workers)
echo   deploy      Auto-detect 1-4 workers, upload API + daemon, restart (exits when full by default)
echo   run         Generate test video on instance + timed download to Downloads
echo   download    Download generated MP4 to Downloads (prints start/end/total time)
echo   full        End-to-end: bootstrap -^> generate video -^> download MP4
echo   status      List active Vast.ai instances
echo   destroy     Destroy the tracked instance (unattended)
echo.
echo Examples:
echo   vast.bat prod provision --yes
echo   vast.bat prod video provision --yes
echo   vast.bat prod image provision --yes
echo   vast.bat prod video provision --workers 1 --yes
echo   vast.bat prod deploy
echo   vast.bat prod deploy --keep-watching
echo   vast.bat prod deploy --once
echo   vast.bat dev provision --workers 1
