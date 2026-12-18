@echo off
setlocal
python "%~dp0scripts\stop_gpu.py" %*
exit /b %ERRORLEVEL%
