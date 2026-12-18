@echo off
setlocal
python "%~dp0scripts\generate_image.py" %*
exit /b %ERRORLEVEL%
