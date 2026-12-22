@echo off
rem M3 launcher: run from any directory.
rem Usage:
rem   M3\run_m3.cmd -f data\tle\iridium.tle --hours 24 --step 10 --freq 1.621e9
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%~dp0..;%~dp0..\.pylibs"
python "%~dp0m3_pass_doppler.py" %*
exit /b %ERRORLEVEL%
