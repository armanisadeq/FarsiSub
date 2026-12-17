@echo off
cd /d "%~dp0"
python install.py
if errorlevel 1 echo Installation failed. Check the message above.
pause
