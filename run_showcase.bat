@echo off
setlocal
python "%~dp0scripts\run_showcase.py" %*
exit /b %ERRORLEVEL%
