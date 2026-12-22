@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
python "%SCRIPT_DIR%scripts\sync_models_to_r2.py" %*
exit /b %ERRORLEVEL%
