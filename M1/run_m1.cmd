@echo off
rem M1 launcher: run from any directory.
rem Switches to the project root (parent of this file) and adds .pylibs so
rem that the shared spg package and its dependencies are importable.
rem Usage:
rem   M1\run_m1.cmd -c iridium --at 2026-10-27T00:00:00Z --limit 5
rem   M1\run_m1.cmd -f data\tle\iss.tle --at now
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%~dp0..;%~dp0..\.pylibs"
python "%~dp0m1_tle_sgp4.py" %*
exit /b %ERRORLEVEL%
