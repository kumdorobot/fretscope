@echo off
cd /d "%~dp0"
wsl.exe --cd "%~dp0." bash ./start.sh --open
if errorlevel 1 pause
