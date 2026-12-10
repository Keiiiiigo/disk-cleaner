@echo off
cd /d %~dp0
echo === Diagnostic ===
python --version
py --version
echo.
echo === Running, errors will stay in this window ===
python disk_cleaner.py > run.log 2>&1
echo.
echo === Finished, exit code %errorlevel% ===
type run.log
echo.
echo === If there is a Traceback above, screenshot it ===
pause
