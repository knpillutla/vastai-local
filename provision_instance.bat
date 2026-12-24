@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
where python >nul 2>&1
if %ERRORLEVEL% equ 0 (
    python "%SCRIPT_DIR%services\vast-gpu-provisioner\scripts\provision_instance.py" --config "%SCRIPT_DIR%config.toml" %*
) else (
    py -3 "%SCRIPT_DIR%services\vast-gpu-provisioner\scripts\provision_instance.py" --config "%SCRIPT_DIR%config.toml" %*
)

exit /b %ERRORLEVEL%
