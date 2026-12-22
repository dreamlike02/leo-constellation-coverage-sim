@echo off
rem M5 launcher: run from any directory, then open http://127.0.0.1:8050
rem Usage:
rem   M5\run_m5.cmd
rem   M5\run_m5.cmd --check
rem   M5\run_m5.cmd --port 8051
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%~dp0..;%~dp0..\.pylibs"
python "%~dp0m5_web.py" %*
exit /b %ERRORLEVEL%
