@echo off
setlocal
cd /d "%~dp0"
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
powershell.exe -NoProfile -File "%~dp0Clean-CapCut.ps1" %args%
set "rc=%errorlevel%"
pause
exit /b %rc%
