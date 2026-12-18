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

---

## v1.1 업그레이드 프롬프트 (v1.0 코드베이스에 이어서 적용)

```text
PicSwift v1.0 코드에 다음 4가지를 추가해 v1.1.0을 만들어라. 기존 성능 규칙과 구조를 지켜라.

1) 썸네일 필름스트립 (picswift/filmstrip.py)
   - 창 하단 가로 한 줄 QListWidget(IconMode, 균일 크기), T 키 토글, 설정 저장, 전체화면에서 숨김
   - 보이는 범위만 백그라운드 썸네일 생성(QImageReader.setScaledSize, Pillow 폴백), 스크롤 시 대기 작업 취소
   - 현재 이미지 동기화(가운데 스크롤), 클릭 이동, 휠=가로 스크롤, 저장/삭제 시 갱신

2) 이미 열린 창에서 열기 (picswift/single.py)
   - QLocalServer "PicSwift-<사용자>" ; 두 번째 실행은 절대경로를 보내고 종료, --new-window 로 우회
   - Windows: 보내는 쪽이 AllowSetForegroundWindow(ASFW_ANY), 받는 쪽은 최소화 해제 후 앞으로
   - 설치파일 화이트리스트에 QtNetwork 추가

3) 자르기 비율 고정 (canvas.py + window.py)
   - 자유/원본/1:1/4:3/3:4/3:2/2:3/16:9/9:16, 자르기 모드에서만 툴바에 비율 상자와 적용/취소 버튼
   - 선택 영역은 이미지 좌표로 저장, 비율 선택 시 중앙 90% 영역 자동 생성, 영역 내부 드래그=이동
   - 비율 고정 + 경계 클램프는 순수 함수로 분리해 단위 테스트

4) HEIC/HEIF/AVIF 읽기
   - pillow-heif 의존성 추가, 폴백 디코더에서 최초 1회만 register_heif_opener()
   - 확장자/연결 프로그램 목록 추가, 쓰기 불가 형식은 덮어쓰지 않고 다른 이름으로 저장(JPG) 유도
   - format_for_path 는 모르는 확장자에 빈 문자열 반환(잘못된 형식으로 덮어쓰기 방지)

공통: 버전 1.1.0, 헤드리스 테스트 추가(썸네일, IPC 왕복, 비율 계산, HEIC/AVIF 디코딩), README·가이드 갱신.
```

---

## v1.2 업그레이드 프롬프트 (v1.1 코드베이스에 이어서 적용)

```text
PicSwift v1.1 에 다음을 추가해 v1.2.0 을 만들어라. 저장소 공개를 전제로 라이선스도 정리한다.

1) 일괄 처리 (batch.py) — Ctrl+Shift+B
   - 체크박스 목록(기본 현재 폴더), 크기(그대로/긴 변 px/%), 형식(원본/JPG/PNG/WebP), 품질, 회전,
     메타데이터(유지/GPS 제거/모두 제거), 접미사, 출력 폴더(기본 <원본>\PicSwift_출력), 이름 충돌 시 번호
   - Pillow 순수 함수 process_one(), 백그라운드 순차 처리 + 진행률/취소 + 결과 요약
2) EXIF (metadata.py, infopanel.py) — I
   - 오른쪽 정보 패널(파일·촬영·GPS), 전체화면은 오버레이
   - 저장 시 EXIF+ICC 유지(Orientation=1, 크기 태그 갱신, IFD1 썸네일 제거), GPS 제거 옵션, 원자적 저장 유지
3) 모자이크·텍스트·화살표 — M / A / Shift+T
   - 캔버스 주석 모드(이미지 좌표, 연속 작업, Esc 종료), 도구 막대(방식·강도·색·굵기)
   - 순수 함수 pixelate/blur_region/fill_region/draw_arrow/draw_text, 크기 기본값은 이미지 비례
4) 최근 폴더(recent.py) + QFileSystemWatcher 자동 갱신(디바운스, 자기 저장 2초 무시, 외부 수정 시 재로딩)
5) 업데이트 알림(updater.py): 하루 1회 GitHub releases/latest, urllib, 실패는 조용히, 수동 확인 메뉴
6) 라이선스: pillow-heif(x265=GPL 포함) → pi-heif, THIRD_PARTY_NOTICES.md 작성·설치파일 포함,
   HEIC 테스트 샘플은 tests/data 에 고정
공통: 버전 1.2.0, 각 기능 헤드리스 테스트, README·가이드 갱신, 설치파일 의존성 검사 통과.
```

## v1.3 업그레이드 프롬프트 (v1.2 코드베이스에 이어서 적용)

```text
PicSwift v1.2 에 다음을 추가해 v1.3.0 을 만들어라. 가이드 14장을 따른다.

1) 고르기 (ratings.py): 별점 0–5(Ctrl+0–5), 색 라벨 5색(Alt+1–5, Alt+0 해제)
   - 원본 파일 무수정, 앱 데이터 폴더 SQLite 에 저장(PICSWIFT_DATA_DIR 로 테스트 격리)
   - 필름스트립 배지, 상태바/정보 패널 표시, 필터(모두/★n 이상/라벨/표시 없음), 필터는 폴더 갱신 후에도 유지
   - "고른 사진 모으기": 조건 → 복사/이동 → 폴더(기본 <폴더>\선택), 이름 충돌 번호, 이동 시 기록 이전
2) 비교 (compare.py): 좌=기준, 우=기존 캔버스. "\" 편집 전후, K 두 사진(현재 사진 고정 후 넘기기), 좌우 바꾸기
   - 보기 동기화 (맞춤, 표시 폭, 정규화 중심) — 해상도가 달라도 같은 부분 비교, 동기화 끄기
3) 색 (tone.py, histogram.py): 정보 패널 히스토그램(RGB+명도, 클리핑 %),
   레벨·커브 대화상자 Ctrl+L (레벨/자동/커브 단조 3차 보간/채널별), 축소본 미리보기, 실행취소 1단계
4) 테마·언어 (theme.py, i18n.py): 어둡게/밝게/시스템 즉시 적용, 한국어/English/시스템(재시작 적용)
   - tr()/N_() + EN 사전, AST 테스트로 번역 누락·자리표시자 불일치 금지
공통: 버전 1.3.0, 각 기능 헤드리스 테스트, README·가이드 갱신, 단축키 충돌 금지, 설치파일 의존성 검사 통과.
```
