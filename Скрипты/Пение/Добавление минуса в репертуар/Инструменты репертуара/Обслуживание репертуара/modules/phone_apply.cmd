@echo off
cd /d "%~dp0"
py -3 distribute_phone.py --apply
exit /b %ERRORLEVEL%
