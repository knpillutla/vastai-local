@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

if not exist "%SCRIPT_DIR%\run_dev_wan.py" (
    echo Error: run_dev_wan.py not found in %SCRIPT_DIR%
    exit /b 1
)
if not exist "%SCRIPT_DIR%\server.py" (
    echo Error: server.py not found in %SCRIPT_DIR%
    exit /b 1
)
if not exist "%SCRIPT_DIR%\vast_config.json" (
    echo Error: vast_config.json not found in %SCRIPT_DIR%
    echo Create vast_config.json with your Vast.ai SSH details.
    exit /b 1
)

if "%~1"=="" goto :usage

if /I "%~1"=="setup" (
    python "%SCRIPT_DIR%\run_dev_wan.py" --setup-only --prompt "setup" --output-dir "%SCRIPT_DIR%"
    exit /b %ERRORLEVEL%
)

if /I "%~1"=="restart" (
    python "%SCRIPT_DIR%\run_dev_wan.py" --setup-only --restart-server --prompt "restart" --output-dir "%SCRIPT_DIR%"
    exit /b %ERRORLEVEL%
)

REM Dedicated "animate" mode (defaults to fast 4-step; pass "hq" for 30-step)
if /I "%~1"=="animate" (
    setlocal EnableDelayedExpansion
    set "ASPECT=landscape"
    set "ANIM_IMG=%~2"
    set "ANIM_MOT=%~3"
    set "ANIM_OUT=%~4"
    set "ANIM_SEC=%~5"
    set "ANIM_QUAL=%~6"

    if /I "%~2"=="landscape" (
        set "ASPECT=landscape"
        set "ANIM_IMG=%~3"
        set "ANIM_MOT=%~4"
        set "ANIM_OUT=%~5"
        set "ANIM_SEC=%~6"
        set "ANIM_QUAL=%~7"
    ) else if /I "%~2"=="portrait" (
        set "ASPECT=portrait"
        set "ANIM_IMG=%~3"
        set "ANIM_MOT=%~4"
        set "ANIM_OUT=%~5"
        set "ANIM_SEC=%~6"
        set "ANIM_QUAL=%~7"
    )

    if "!ANIM_IMG!"=="" (
        echo Error: Missing input image path.
        endlocal
        exit /b 1
    )
    if "!ANIM_MOT!"=="" (
        echo Error: Missing motion prompt.
        endlocal
        exit /b 1
    )
    if "!ANIM_OUT!"=="" (
        echo Error: Missing output folder.
        endlocal
        exit /b 1
    )

    if /I "!ANIM_SEC!"=="--seconds" (
        set "ANIM_SEC=!ANIM_QUAL!"
        set "ANIM_QUAL=%~7"
    )
    if "!ANIM_SEC!"=="" set "ANIM_SEC=5"

    set "QUAL_FLAG=--fast"
    if /I "!ANIM_QUAL!"=="hq" set "QUAL_FLAG=--hq"
    if /I "!ANIM_QUAL!"=="--hq" set "QUAL_FLAG=--hq"

    python "%SCRIPT_DIR%\run_dev_wan.py" --mode animate --aspect "!ASPECT!" --image "!ANIM_IMG!" --prompt "!ANIM_MOT!" --seconds "!ANIM_SEC!" !QUAL_FLAG! --output-dir "!ANIM_OUT!"
    set "EXIT_CODE=!ERRORLEVEL!"
    endlocal & exit /b %EXIT_CODE%
)

REM Default to multi mode unless explicit mode keyword is passed
set "MODE=multi"
set "A1=%~1"
set "A2=%~2"
set "A3=%~3"
set "A4=%~4"
set "A5=%~5"
set "A6=%~6"

if /I "%~1"=="multi" (
    set "MODE=multi"
    set "A1=%~2" & set "A2=%~3" & set "A3=%~4" & set "A4=%~5" & set "A5=%~6" & set "A6=%~7"
) else if /I "%~1"=="img" (
    set "MODE=img"
    set "A1=%~2" & set "A2=%~3" & set "A3=%~4" & set "A4=%~5" & set "A5=%~6" & set "A6=%~7"
) else if /I "%~1"=="image" (
    set "MODE=img"
    set "A1=%~2" & set "A2=%~3" & set "A3=%~4" & set "A4=%~5" & set "A5=%~6" & set "A6=%~7"
) else if /I "%~1"=="t2v" (
    set "MODE=t2v"
    set "A1=%~2" & set "A2=%~3" & set "A3=%~4" & set "A4=%~5" & set "A5=%~6" & set "A6=%~7"
) else if /I "%~1"=="i2v" (
    set "MODE=i2v"
    set "A1=%~2" & set "A2=%~3" & set "A3=%~4" & set "A4=%~5" & set "A5=%~6" & set "A6=%~7"
) else if /I "%~1"=="run" (
    set "MODE=i2v"
    set "A1=%~2" & set "A2=%~3" & set "A3=%~4" & set "A4=%~5" & set "A5=%~6" & set "A6=%~7"
)

set "ASPECT=landscape"
set "ARG_PROMPT=%A1%"
set "ARG_OUT=%A2%"
set "ARG_4=%A3%"
set "ARG_5=%A4%"
set "ARG_6=%A5%"

if /I "%A1%"=="landscape" (
    set "ASPECT=landscape"
    set "ARG_PROMPT=%A2%"
    set "ARG_OUT=%A3%"
    set "ARG_4=%A4%"
    set "ARG_5=%A5%"
    set "ARG_6=%A6%"
) else if /I "%A1%"=="portrait" (
    set "ASPECT=portrait"
    set "ARG_PROMPT=%A2%"
    set "ARG_OUT=%A3%"
    set "ARG_4=%A4%"
    set "ARG_5=%A5%"
    set "ARG_6=%A6%"
)

if /I "%ARG_4%"=="--seconds" (
    set "ARG_4=%ARG_5%"
    set "ARG_5=%ARG_6%"
) else if /I "%ARG_4%"=="--scenes" (
    set "ARG_4=%ARG_5%"
    set "ARG_5=%ARG_6%"
)

if "%ARG_PROMPT%"=="" (
    echo Error: Missing prompt.
    exit /b 1
)
if "%ARG_OUT%"=="" (
    echo Error: Missing output folder.
    exit /b 1
)

if "%MODE%"=="multi" (
    if "%ARG_4%"=="" set "ARG_4=4"
    if "%ARG_5%"=="" set "ARG_5=0"
    python "%SCRIPT_DIR%\run_dev_wan.py" --mode multi --aspect "%ASPECT%" --fast --prompt "%ARG_PROMPT%" --output-dir "%ARG_OUT%" --scenes "%ARG_4%" --total-seconds "%ARG_5%"
) else (
    if "%ARG_4%"=="" set "ARG_4=5"
    set "QUAL_FLAG=--fast"
    if /I "%ARG_5%"=="hq" set "QUAL_FLAG=--hq"
    if /I "%ARG_5%"=="--hq" set "QUAL_FLAG=--hq"
    python "%SCRIPT_DIR%\run_dev_wan.py" --mode "%MODE%" --aspect "%ASPECT%" --seconds "%ARG_4%" %QUAL_FLAG% --prompt "%ARG_PROMPT%" --output-dir "%ARG_OUT%"
)

endlocal
exit /b %ERRORLEVEL%

:usage
echo Usage (defaults to fast 4-step landscape video):
echo   run-dev-wan.bat "prompt1; prompt2; ..." C:\out [num_scenes=4] [loop_total_seconds]
echo   run-dev-wan.bat img [landscape^|portrait] "prompt" C:\out
echo   run-dev-wan.bat t2v [landscape^|portrait] "prompt" C:\out [seconds=5] [hq]
echo   run-dev-wan.bat i2v [landscape^|portrait] "prompt" C:\out [seconds=5] [hq]
echo   run-dev-wan.bat animate [landscape^|portrait] C:\path\to\img.png "motion prompt" C:\out [seconds=5] [hq]
echo   run-dev-wan.bat setup
echo   run-dev-wan.bat restart
endlocal
exit /b 1
