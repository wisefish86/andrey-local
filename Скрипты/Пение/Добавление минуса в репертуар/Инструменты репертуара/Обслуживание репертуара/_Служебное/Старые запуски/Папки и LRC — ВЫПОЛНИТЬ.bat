@echo off
chcp 65001 >nul
cd /d "%~dp0..\.."
py -3 main.py --only-lyrics --apply --open-report
set "RESULT=%ERRORLEVEL%"
echo.
set /p "CLOSE_WINDOW=Нажмите Enter для закрытия окна..."
exit /b %RESULT%
