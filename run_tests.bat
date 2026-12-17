@echo off
setlocal
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\PicSwift\venv"
"%VENV%\Scripts\python.exe" -m pip install -q pytest
"%VENV%\Scripts\python.exe" -m pytest -q tests
pause
