@echo off
setlocal
if /i "%~1"=="--console" goto menu
cmd.exe /d /k call "%~f0" --console
exit /b
:menu
cd /d "%~dp0"
if errorlevel 1 goto failed
echo 1 - Preview
echo 2 - Verify running CapCut version
echo 3 - Move old versions to Recycle Bin (close CapCut first)
echo 4 - Install weekly cleanup task
choice /c 1234 /n /m "Select: "
set "opt=%errorlevel%"
set "args="
if "%opt%"=="2" set "args=-Verify"
if "%opt%"=="3" set "args=-Apply"
if "%opt%"=="4" set "args=-InstallWeekly"
if not exist "%~dp0Clean-CapCut.ps1" goto failed
powershell.exe -NoProfile -File "%~dp0Clean-CapCut.ps1" %args%
set "rc=%errorlevel%"
echo.
echo PowerShell exit code: %rc%
echo Window stays open. Type exit to close.
exit /b %rc%
:failed
echo ERROR: Cannot locate script or working directory.
exit /b 1
