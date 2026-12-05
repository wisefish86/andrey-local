@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3 modules\mp3_lyrics_gui.py
set "RESULT=%ERRORLEVEL%"
echo.
set /p "CLOSE_WINDOW=Нажмите Enter для закрытия окна..."
exit /b %RESULT%
