@echo off
rem M4 launcher: run from any directory.
rem Usage:
rem   M4\run_m4.cmd -c oneweb --hours 24 --step 60
rem   M4\run_m4.cmd --compare --hours 24 --step 60
rem   M4\run_m4.cmd -c oneweb --grid 18,28,105,122,2
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%~dp0..;%~dp0..\.pylibs"
python "%~dp0m4_coverage.py" %*
exit /b %ERRORLEVEL%
