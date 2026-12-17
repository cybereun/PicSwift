@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
rem Virtual env lives in LOCALAPPDATA so Google Drive does not sync thousands of files.
set "VENV=%LOCALAPPDATA%\PicSwift\venv"

if exist "%VENV%\Scripts\pythonw.exe" goto run

echo [PicSwift] First run: creating Python environment (1-2 min)...
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m venv "%VENV%"
) else (
    python -m venv "%VENV%"
)
if not exist "%VENV%\Scripts\python.exe" goto nopython
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip
"%VENV%\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail

:run
start "" "%VENV%\Scripts\pythonw.exe" "%~dp0PicSwift.pyw" %*
exit /b 0

:nopython
echo.
echo [PicSwift] Python 3.10+ is required.
echo   Install from https://www.python.org/downloads/  (check "Add python.exe to PATH")
echo   or run:  winget install Python.Python.3.12
pause
exit /b 1

:fail
echo [PicSwift] Package install failed. Check your internet connection and retry.
pause
exit /b 1
