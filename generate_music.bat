@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
python "%SCRIPT_DIR%scripts\suno_music.py" %*
exit /b %ERRORLEVEL%
