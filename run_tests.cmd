@echo off
rem M1 test launcher: switch to the project folder and add .pylibs to PYTHONPATH.
rem Usage (from any directory):
rem   run_tests.cmd
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0;%~dp0.pylibs"
python -m pytest -v %*
exit /b %ERRORLEVEL%
