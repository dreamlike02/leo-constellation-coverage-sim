@echo off
rem M2 launcher: run from any directory.
rem Switches to the project root (parent of this file) and adds .pylibs.
rem Usage:
rem   M2\run_m2.cmd -c iridium --at 2026-10-27T00:00:00Z --limit 5 --freq 1.621e9
setlocal
cd /d "%~dp0.."
set "PYTHONPATH=%~dp0..;%~dp0..\.pylibs"
python "%~dp0m2_geometry.py" %*
exit /b %ERRORLEVEL%
