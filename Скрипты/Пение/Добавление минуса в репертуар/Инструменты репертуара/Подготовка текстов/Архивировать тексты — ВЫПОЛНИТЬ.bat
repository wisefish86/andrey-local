@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3 "Подготовить тексты.py" archive --apply
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
