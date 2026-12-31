@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if not exist "%~dp0runtime-win\python.exe" (
  echo Extract the entire Nexus ZIP first. Keep both projects together.
  pause
  exit /b 1
)
set "LOCALAPPDATA=%~dp0Review data"
set "TCL_LIBRARY=%~dp0runtime-win\tcl\tcl8.6"
set "TK_LIBRARY=%~dp0runtime-win\tcl\tk8.6"
if /i "%~1"=="--check" goto check
echo Starting Nexus Exchange. For local review, use Settings then Resume offline.
"%~dp0runtime-win\python.exe" -E -s -B -u -X utf8 "%~dp0Nexus-Exchange\desktop.py"
if errorlevel 1 (
  echo Nexus closed with an error. Check START-HERE.md for platform requirements.
  pause
  exit /b 1
)
exit /b 0
:check
"%~dp0runtime-win\python.exe" -E -s -B -u -X utf8 "%~dp0Nexus-Exchange\tools\windows_review\probe.py"
exit /b %errorlevel%
