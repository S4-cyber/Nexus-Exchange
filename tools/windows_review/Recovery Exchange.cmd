@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if /i "%~1"=="--check" goto check
"%~dp0runtime-win\python.exe" -I -B -u -X utf8 "%~dp0Nexus-Exchange\tools\windows_review\recovery.py"
set "result=%errorlevel%"
pause
exit /b %result%
:check
"%~dp0runtime-win\python.exe" -I -B -u -X utf8 "%~dp0Nexus-Exchange\tools\windows_review\recovery.py" --check
exit /b %errorlevel%
