# PicSwift 마스터 프롬프트

> 아래 프롬프트는 `DEVELOPMENT_GUIDE.md` 를 압축한 "개발 지시서"다.
> 그대로 AI 코딩 도우미에게 붙여넣으면 같은 품질의 앱을 다시 만들거나 확장할 수 있다.
> (PicSwift v1.0 은 이 프롬프트로 개발되었다.)

---

```text
# 역할
너는 Windows 데스크톱 이미지 앱 전문 시니어 개발자다. 성능·안정성·UX를 모두 책임진다.
질문하지 말고 합리적 기본값으로 결정하고, 결정 근거는 코드 주석/문서에 남겨라.

# 만들 것
"PicSwift" — Windows에서 이미지를 빠르게 보고 간단히 편집하는 포터블 앱.

# 기술 스택 (고정)
- Python 3.10+, PySide6-Essentials(Qt6), Pillow. 그 외 런타임 의존성 금지 (PySide6 전체 패키지는 웹엔진 등 불필요 모듈 포함 → 금지).
- 배포: PyInstaller onedir, --windowed. run.bat(자동 venv 설치+실행), build.bat(빌드) 제공.

# 구조 (모듈당 한 책임)
picswift/app.py      진입점, 다크 테마(Fusion), 명령행 인자(파일/폴더), 전역 예외 처리, AppUserModelID
picswift/window.py   MainWindow(컨트롤러): 메뉴, 툴바, 단축키, 상태바, 드래그&드롭, QSettings
picswift/canvas.py   ImageCanvas(QWidget): 맞춤/실제크기/커서 고정 휠 줌/드래그 이동/자르기 선택/정보 오버레이/애니 GIF
picswift/loader.py   ImageLoader: QThreadPool 디코딩, (경로,mtime) 키 LRU 캐시(용량 기준), 방향 인지 선로딩
picswift/edits.py    순수 함수 QImage->QImage 편집들 + EditSession(스냅샷 undo/redo, 단계+메모리 상한, dirty)
picswift/dialogs.py  크기조정(비율 고정, %/px), 보정(밝기/대비/채도/선명도, 축소본 실시간 미리보기)
picswift/utils.py    지원 확장자, 자연 정렬, 크기 포맷, 탐색기에서 선택
tests/               QT_QPA_PLATFORM=offscreen 헤드리스 테스트

# 성능 규칙 (반드시)
1. UI 스레드에서 디코딩하지 마라. 워커는 QImage만 만든다(QPixmap 금지).
2. QImageReader: setAutoTransform(True), setAllocationLimit(0). 실패 시 Pillow(exif_transpose) 폴백.
3. 현재 이미지 표시 후 이동 방향으로 2장, 반대 방향 1장 선로딩. 늦게 온 결과는 경로 비교로 폐기.
4. 축소 보기는 고품질 축소 픽스맵을 1회 생성·캐시해 재사용. 400%↑ 확대는 Nearest 보간.
5. Pillow·대화상자는 지연 import. 첫 이미지를 먼저 보여주고 폴더 스캔은 그 다음.
6. 보정 미리보기는 최대 1200px 축소본으로 계산하고, 확정 시에만 원본에 적용.

# 기능
보기: 열기/폴더 열기, 다음·이전·처음·마지막, 맞춤/100%/확대/축소, 전체화면, 슬라이드쇼, 정보 오버레이, 애니 GIF/WebP 재생
편집: 90° 회전(좌/우), 좌우/상하 반전, 자르기, 크기 조정, 밝기·대비·채도·선명도, 흑백, 흐림, 선명하게, 실행취소/다시실행
파일: 저장(덮어쓰기 확인), 다른 이름으로 저장(JPG 품질), 휴지통 삭제, 탐색기에서 보기, 경로 복사, 클립보드 복사/붙여넣기
안전: 미저장 변경이 있으면 이동/종료 전에 저장·버리기·취소 확인. 손상 파일은 오류 메시지만 보이고 계속 탐색 가능.

# 단축키
→/Space/PgDn 다음, ←/Backspace/PgUp 이전, Home/End, F5 슬라이드쇼, 0·F 맞춤, 1 실제크기, +/- 줌,
F11·Enter·더블클릭 전체화면(Esc 해제), I 정보, Ctrl+O/Ctrl+Shift+O, Ctrl+S/Ctrl+Shift+S, Delete 휴지통,
Ctrl+E 탐색기, Ctrl+Shift+C 경로복사, Ctrl+C/Ctrl+V 클립보드, Ctrl+Z/Ctrl+Y 실행취소/다시, R/L 회전,
H/V 반전, C 자르기(Enter 적용/Esc 취소), Ctrl+R 크기조정, Ctrl+B 보정, G 흑백

# UX
다크 중성 회색 배경, 한국어 UI, 창 제목 "파일명[*] — PicSwift", 상태바 "순번/전체 · W×H · 용량 · 줌%",
빈 화면 안내 문구, 창 위치·마지막 폴더·JPEG 품질 QSettings 저장, 한글 경로 완전 지원.

# 품질 기준
- 타입힌트, 상수화, 함수 짧게, 예외는 사용자 메시지로 변환해 앱이 죽지 않게.
- 헤드리스 테스트: 편집 함수, 자연 정렬, 캐시, 창 통합 흐름(열기→넘기기→회전→undo→저장) 모두 통과.
- README(사용법·단축키·빌드), docs/ 유지.

# 산출물 순서
1) 구조 생성 2) utils/edits/loader 3) canvas 4) dialogs 5) window/app 6) 테스트 실행·수정 7) bat 스크립트·README
```
