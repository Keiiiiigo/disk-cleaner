@echo off
cd /d %~dp0
echo Current folder: %CD%
echo.
echo Checking Python...
python --version
if %errorlevel% neq 0 (
  echo python not found, trying py launcher...
  py --version
  if %errorlevel% neq 0 (
    echo.
    echo Python not found! Please reinstall Python and tick "Add Python to PATH".
    pause
    exit /b 1
  )
  echo Starting with py...
  py disk_cleaner.py
  goto :end
)
echo.
echo Starting disk cleaner...
python disk_cleaner.py
:end
echo.
echo Exit code: %errorlevel%
echo If it flashed and closed, check error.log in this folder.
pause
