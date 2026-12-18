@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
where python >nul 2>&1
if %ERRORLEVEL% equ 0 (
    python "%SCRIPT_DIR%scripts\auto_destroy_idle.py" %*
) else (
    py -3 "%SCRIPT_DIR%scripts\auto_destroy_idle.py" %*
)

exit /b %ERRORLEVEL%
