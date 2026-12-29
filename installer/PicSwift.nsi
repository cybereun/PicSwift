; PicSwift 설치 스크립트 (NSIS 3) — 관리자 권한 없이 사용자 폴더에 설치
Unicode true
!define APP      "PicSwift"
!ifndef VERSION
  !define VERSION "1.0.0"   ; build_installer.sh 가 picswift/__init__.py 버전으로 전달
!endif
!define STAGE    "stage"          ; build_installer.sh 가 채우는 폴더
!define UNINST   "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APP}"
!define APPKEY   "Software\Classes\Applications\${APP}.exe"

Name "${APP} ${VERSION}"
OutFile "out\${APP}_Setup_${VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\${APP}"
InstallDirRegKey HKCU "Software\${APP}\Install" "Path"
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
ManifestDPIAware true
BrandingText "${APP} ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APP}"
VIAddVersionKey "FileDescription" "${APP} 설치 프로그램"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "(c) 2026 cybereun - MIT License"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!define MUI_ICON   "..\assets\icon.ico"
!define MUI_UNICON "..\assets\icon.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP}.exe"
!define MUI_FINISHPAGE_RUN_TEXT "지금 PicSwift 실행"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Korean"

; 이미 실행 중이면 안내 (파일 덮어쓰기 실패 방지).
; 실행 중인 exe 는 쓰기로 열 수 없다 → 이 폴더에 설치된 PicSwift 가 완전히 끝났는지 정확히 알 수 있다
; (창 제목으로 찾으면 창만 닫히고 아직 정리 중인 프로세스를 놓치고, 다른 폴더의 PicSwift 에 막힌다).
; 조용한 설치(/S, 앱의 자동 업데이트)에서는 앱이 스스로 종료하므로 최대 60초 기다린다.
!macro CheckRunning
  StrCpy $1 0
  ${Do}
    ${IfNot} ${FileExists} "$INSTDIR\python\pythonw.exe"
      ${Break}
    ${EndIf}
    ClearErrors
    FileOpen $0 "$INSTDIR\python\pythonw.exe" a
    ${IfNot} ${Errors}
      FileClose $0
      ${Break}
    ${EndIf}
    ${If} ${Silent}
      IntOp $1 $1 + 1
      ${If} $1 > 120
        Abort
      ${EndIf}
      Sleep 500
    ${Else}
      MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION "PicSwift가 실행 중입니다. 창을 닫은 뒤 확인을 누르세요." IDOK +2
      Abort
    ${EndIf}
  ${Loop}
!macroend

; 자동 업데이트(/S /RESTART): 설치하는 동안 안내 창을 띄우고, 끝나면 PicSwift 를 다시 실행한다.
; 설치하지 못했을 때도 다시 실행해 앱이 사라진 채로 남지 않게 한다.
Var Restart
Function .onInit
  StrCpy $Restart ""
  ${GetParameters} $R0
  ClearErrors
  ${GetOptions} $R0 "/RESTART" $R1
  ${IfNot} ${Errors}
    StrCpy $Restart "1"
    Banner::show "PicSwift ${VERSION} 설치 중... 끝나면 자동으로 다시 실행됩니다."
  ${EndIf}
FunctionEnd

Function RestartApp
  ${If} $Restart == "1"
    Banner::destroy
    ${If} ${FileExists} "$INSTDIR\${APP}.exe"
      Exec '"$INSTDIR\${APP}.exe"'
    ${EndIf}
  ${EndIf}
FunctionEnd

Function .onInstSuccess
  Call RestartApp
FunctionEnd

Function .onInstFailed
  Call RestartApp
FunctionEnd

Section "PicSwift (필수)" SecMain
  SectionIn RO
  !insertmacro CheckRunning
  SetOutPath "$INSTDIR"
  ; 이전 버전 잔여 파일 제거 후 새로 설치 (업데이트 시 깨끗한 상태 유지)
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  File /r "${STAGE}\*.*"

  ; 첫 실행 속도를 위해 설치 시점에 바이트코드 미리 컴파일 (창 없이)
  DetailPrint "실행 속도 최적화 중..."
  nsExec::Exec '"$INSTDIR\python\python.exe" -I -m compileall -q -j 0 "$INSTDIR\python\Lib" "$INSTDIR\app"'
  Pop $0

  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\${APP}\Install" "Path" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST}" "Publisher" "${APP}"
  WriteRegStr HKCU "${UNINST}" "DisplayIcon" "$INSTDIR\${APP}.exe"
  WriteRegStr HKCU "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINST}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNINST}" "EstimatedSize" 100000

  CreateShortCut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${APP}.exe"
SectionEnd

Section "바탕화면 바로가기" SecDesktop
  ${If} ${Silent}
  ${AndIfNot} ${FileExists} "$DESKTOP\${APP}.lnk"
    Return
  ${EndIf}
  CreateShortCut "$DESKTOP\${APP}.lnk" "$INSTDIR\${APP}.exe"
SectionEnd

Section "탐색기 '연결 프로그램'에 추가" SecOpenWith
  ${If} ${Silent}
    ReadRegStr $0 HKCU "${APPKEY}" "FriendlyAppName"
    ${If} $0 == ""
      Return
    ${EndIf}
  ${EndIf}
  WriteRegStr HKCU "${APPKEY}" "FriendlyAppName" "${APP}"
  WriteRegStr HKCU "${APPKEY}\DefaultIcon" "" '"$INSTDIR\${APP}.exe",0'
  WriteRegStr HKCU "${APPKEY}\shell\open\command" "" '"$INSTDIR\${APP}.exe" "%1"'
  !macro AddExt EXT
    WriteRegStr HKCU "${APPKEY}\SupportedTypes" "${EXT}" ""
    WriteRegStr HKCU "Software\Classes\${EXT}\OpenWithList\${APP}.exe" "" ""
  !macroend
  !insertmacro AddExt ".jpg"
  !insertmacro AddExt ".jpeg"
  !insertmacro AddExt ".jfif"
  !insertmacro AddExt ".png"
  !insertmacro AddExt ".bmp"
  !insertmacro AddExt ".gif"
  !insertmacro AddExt ".webp"
  !insertmacro AddExt ".tif"
  !insertmacro AddExt ".tiff"
  !insertmacro AddExt ".ico"
  !insertmacro AddExt ".tga"
  !insertmacro AddExt ".heic"
  !insertmacro AddExt ".heif"
  !insertmacro AddExt ".avif"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'  ; 탐색기에 변경 알림
SectionEnd

LangString DESC_MAIN    ${LANG_KOREAN} "PicSwift 프로그램 (Python 내장, 별도 설치 불필요)"
LangString DESC_DESKTOP ${LANG_KOREAN} "바탕화면에 PicSwift 아이콘을 만듭니다."
LangString DESC_OPEN    ${LANG_KOREAN} "이미지 우클릭 > 연결 프로그램 목록에 PicSwift를 추가합니다."
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain}    $(DESC_MAIN)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} $(DESC_DESKTOP)
  !insertmacro MUI_DESCRIPTION_TEXT ${SecOpenWith} $(DESC_OPEN)
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\${APP}.exe"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${APPKEY}"
  !macro DelExt EXT
    DeleteRegKey HKCU "Software\Classes\${EXT}\OpenWithList\${APP}.exe"
  !macroend
  !insertmacro DelExt ".jpg"
  !insertmacro DelExt ".jpeg"
  !insertmacro DelExt ".jfif"
  !insertmacro DelExt ".png"
  !insertmacro DelExt ".bmp"
  !insertmacro DelExt ".gif"
  !insertmacro DelExt ".webp"
  !insertmacro DelExt ".tif"
  !insertmacro DelExt ".tiff"
  !insertmacro DelExt ".ico"
  !insertmacro DelExt ".tga"
  !insertmacro DelExt ".heic"
  !insertmacro DelExt ".heif"
  !insertmacro DelExt ".avif"
  DeleteRegKey HKCU "${UNINST}"
  DeleteRegKey HKCU "Software\${APP}"   ; 설치 경로 + 앱 설정(창 위치 등)
  ; 별점·색 라벨(v1.3), 사진첩 색인·직접 지정한 위치(v1.4)는 사용자 데이터 → 물어보고 지운다 (자동/무인 제거는 보존)
  IfFileExists "$LOCALAPPDATA\${APP}\${APP}\*.db" 0 +3
    MessageBox MB_YESNO|MB_ICONQUESTION "사진첩 목록과 별점·색 라벨·지정한 위치 기록도 삭제할까요?$\n(사진 파일은 지워지지 않습니다)" /SD IDNO IDNO +2
    RMDir /r "$LOCALAPPDATA\${APP}\${APP}"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd
