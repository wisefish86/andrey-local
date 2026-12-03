@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul
    if not errorlevel 1 goto use_py
)
where python >nul 2>nul
if not errorlevel 1 (
    python -c "import sys; assert sys.version_info >= (3, 10)" >nul 2>nul
    if not errorlevel 1 goto use_python
)
echo Python 3.10+ is required. Install it from https://www.python.org/downloads/
goto failed
:use_py
py -3 bootstrap.py %*
goto result
:use_python
python bootstrap.py %*
:result
if errorlevel 1 goto failed
echo Done.
pause
exit /b 0
:failed
echo Startup or parsing failed. See the messages above.
pause
exit /b 1
