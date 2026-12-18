@echo off
setlocal
python "%~dp0scripts\gpu_status.py" %*
exit /b %ERRORLEVEL%
