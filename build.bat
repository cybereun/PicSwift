@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\PicSwift\venv"
set "WORK=%LOCALAPPDATA%\PicSwift\build"

if not exist "%VENV%\Scripts\python.exe" (
    echo [PicSwift] Run run.bat once first to create the Python environment.
    pause
    exit /b 1
)
"%VENV%\Scripts\python.exe" -m pip install -q pyinstaller
if errorlevel 1 goto fail

"%VENV%\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --onedir ^
  --name PicSwift ^
  --icon "%~dp0assets\icon.ico" ^
  --add-data "%~dp0assets;assets" ^
  --add-data "%~dp0picswift\data;picswift\data" ^
  --workpath "%WORK%" --specpath "%WORK%" --distpath "%~dp0dist" ^
  "%~dp0PicSwift.pyw"
if errorlevel 1 goto fail

echo.
echo [PicSwift] Done:  %~dp0dist\PicSwift\PicSwift.exe
echo   Optional: run register_open_with.bat to add PicSwift to "Open with".
pause
exit /b 0

:fail
echo [PicSwift] Build failed.
pause
exit /b 1
