@echo off
setlocal enabledelayedexpansion

set "SCRIPT_DIR=%~dp0"
set "ENV=%~1"
set "PHASE=%~2"
set "EXTRA=%~3"

if "%ENV%"=="" goto :usage
if /I "%ENV%"=="-h" goto :usage
if /I "%ENV%"=="--help" goto :usage
if /I "%ENV%"=="help" goto :usage

if /I not "%ENV%"=="dev" if /I not "%ENV%"=="prod" (
    echo [ERROR] Invalid environment "%ENV%". Must be "dev" or "prod".
    echo.
    goto :usage
)

if "%PHASE%"=="" (
    echo [ERROR] Missing phase argument.
    echo.
    goto :usage
)

set "SSH_ALIAS=vast-video-%ENV%"

if /I "%PHASE%"=="bootstrap" goto :phase_bootstrap
if /I "%PHASE%"=="build"     goto :phase_build
if /I "%PHASE%"=="provision" goto :phase_provision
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
REM ============================================================================
:phase_provision
echo ============================================================================
echo [%ENV%] PHASE: PROVISION (From custom Docker image)
echo ============================================================================
set "PROV_ARGS="
shift
shift
:collect_prov_args
if "%~1"=="" goto :run_prov_args
set "PROV_ARGS=!PROV_ARGS! %1"
shift
goto :collect_prov_args
:run_prov_args
if /I "%ENV%"=="prod" (
    call "%SCRIPT_DIR%provision_instance.bat" --env prod --download-models!PROV_ARGS!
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
call "%SCRIPT_DIR%status.bat" --env %ENV%
exit /b %errorlevel%

REM ============================================================================
REM DESTROY (Destroy tracked instance for dev or prod)
REM ============================================================================
:phase_destroy
echo ============================================================================
echo [%ENV%] PHASE: DESTROY
echo ============================================================================
call "%SCRIPT_DIR%destroy_instance.bat" --env %ENV% -y
exit /b %errorlevel%

REM ============================================================================
REM USAGE
REM ============================================================================
:usage
echo Usage:
echo   vast.bat ^<dev^|prod^> ^<phase^> [optional_prompt]
echo.
echo Phases:
echo   bootstrap   Create bare-bones instance + setup SSH/packages/models
echo               (dev: Wan2.1-T2V-1.3B ^| prod: LTX-2.5 + LoRAs)
echo   build       Sync scripts from running instance + build ^& push Docker image
echo   provision   Fast provision from your pre-baked Docker image (+ LTX-2.5 on prod)
echo   run         Generate test video on instance + timed download to Downloads
echo   download    Download generated MP4 to Downloads (prints start/end/total time)
echo   full        End-to-end: bootstrap -^> generate video -^> download MP4
echo   status      List active Vast.ai instances
echo   destroy     Destroy the dev or prod instance (unattended)
echo.
echo Examples:
echo   vast.bat dev bootstrap
echo   vast.bat dev run "A golden retriever on a beach at sunset"
echo   vast.bat prod bootstrap
echo   vast.bat prod build
echo   vast.bat prod provision
echo   vast.bat prod run
echo   vast.bat prod destroy
exit /b 1
