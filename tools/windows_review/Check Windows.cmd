@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
echo Nexus offline checks. Close other Nexus windows before starting.
echo Two example reviews per app. The Exchange window will open and close.
echo [1/2] Testing Operative paper portal...
call "Recovery Operative.cmd" --check
if errorlevel 1 goto failed
call "Review Paper Trial.cmd" --check
if errorlevel 1 goto failed
call "Compare Paper Observations.cmd" --check
if errorlevel 1 goto failed
call "Start Operative.cmd" --check
if errorlevel 1 goto failed
echo [2/2] Testing Exchange desktop...
call "Recovery Exchange.cmd" --check
if errorlevel 1 goto failed
call "Start Exchange.cmd" --check
if errorlevel 1 goto failed
echo PASS - Both applications ran DeepSeek and Gemma on local examples.
if /i "%~1"=="--batch" exit /b 0
pause
exit /b 0
:failed
echo CHECK FAILED - Review the message above and START-HERE.md.
if /i "%~1"=="--batch" exit /b 1
pause
exit /b 1
