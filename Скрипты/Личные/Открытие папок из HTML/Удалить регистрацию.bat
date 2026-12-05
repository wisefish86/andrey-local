@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3 folder_links.py --uninstall
set "RESULT=%ERRORLEVEL%"
echo.
set /p "CLOSE_WINDOW=Press Enter to close..."
exit /b %RESULT%
