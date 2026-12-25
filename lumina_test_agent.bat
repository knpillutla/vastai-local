@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
docker cp "%SCRIPT_DIR%tests\lumina_testing_agent.py" lumina-ui:/tmp/lumina_testing_agent.py >nul 2>&1
docker exec lumina-ui python -u /tmp/lumina_testing_agent.py --base-url http://127.0.0.1:8765 %*
exit /b %ERRORLEVEL%
