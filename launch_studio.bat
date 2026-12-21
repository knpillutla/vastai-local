@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
set "LUMINA_PORT=8765"
echo ============================================================================
echo   Lumina Studio — AI Cinema ^& World Documentary SaaS
echo   Stopping any previous instance on port %LUMINA_PORT%...
echo ============================================================================
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":%LUMINA_PORT% " ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)
echo   Opening http://127.0.0.1:%LUMINA_PORT% ...
start "" "http://127.0.0.1:%LUMINA_PORT%"
python "%SCRIPT_DIR%studio\app.py"
exit /b %ERRORLEVEL%
