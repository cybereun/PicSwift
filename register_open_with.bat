@echo off
setlocal
chcp 65001 >nul
rem Adds PicSwift to Explorer's "Open with" menu for the current user (no admin needed).
set "EXE=%~dp0dist\PicSwift\PicSwift.exe"
if not exist "%EXE%" (
    echo [PicSwift] Build first with build.bat
    pause
    exit /b 1
)
set "KEY=HKCU\Software\Classes\Applications\PicSwift.exe"
reg add "%KEY%" /v FriendlyAppName /d "PicSwift" /f >nul
reg add "%KEY%\DefaultIcon" /ve /d "\"%EXE%\",0" /f >nul
reg add "%KEY%\shell\open\command" /ve /d "\"%EXE%\" \"%%1\"" /f >nul
for %%E in (.jpg .jpeg .jfif .png .bmp .gif .webp .tif .tiff .ico .tga) do (
    reg add "%KEY%\SupportedTypes" /v %%E /d "" /f >nul
    reg add "HKCU\Software\Classes\%%E\OpenWithList\PicSwift.exe" /f >nul
)
echo [PicSwift] Registered. Right-click an image ^> Open with ^> PicSwift
echo   (To make it the default: Open with ^> Choose another app ^> PicSwift ^> Always)
pause
