# PicSwift 개발 토탈 가이드 (Development Total Guide)

> Windows용 "빠르게 열리고, 가볍게 보고, 바로 편집하는" 이미지 뷰어/에디터를 만들기 위한
> 설계 원칙, 기술 선택, 성능 노하우, 구현 규칙, 테스트·배포 절차를 한 문서에 정리했다.
> 이 문서는 `MASTER_PROMPT.md` 의 근거 문서이며, 실제 코드(`picswift/`)는 이 문서를 따른다.

---

## 1. 제품 목표

| 목표 | 기준 (Definition of Done) |
|---|---|
| **빠른 실행** | 더블클릭 → 첫 이미지 표시까지 1초 내외 (onedir 빌드 기준) |
| **빠른 탐색** | 같은 폴더 다음/이전 이미지 전환이 체감상 즉시 (선로딩 캐시 적중 시 < 50ms) |
| **간편 편집** | 회전·반전·자르기·크기조정·밝기/대비/채도/선명도·흑백·흐림·샤픈, 실행취소/다시실행 |
| **안전한 저장** | 원본 덮어쓰기는 확인 후에만, 기본은 "다른 이름으로 저장", JPEG 품질 지정 |
| **Windows 친화** | 한글/유니코드 경로, 탐색기 "연결 프로그램", 드래그&드롭, 휴지통 삭제, HiDPI |
| **키보드 중심** | 모든 주요 기능에 단축키, 마우스만으로도 사용 가능 |

비목표(Non-goals): 레이어·브러시가 있는 포토샵급 편집, RAW 현상, 클라우드 동기화.

---

## 2. 기술 스택 선택과 근거

| 후보 | 장점 | 단점 | 결론 |
|---|---|---|---|
| C++/Qt | 최고 성능 | 개발·빌드 비용 큼 | 과함 |
| C#/WPF | Windows 네이티브 | 편집 라이브러리 별도, 크로스 테스트 불가 | 보류 |
| Electron | UI 자유도 | 메모리·시작 속도 나쁨 (뷰어와 상극) | 탈락 |
| **Python + PySide6(Qt6) + Pillow** | Qt 네이티브 렌더링·스레드·이미지 코덱 / Pillow의 검증된 편집 필터 / 빠른 개발 / 헤드리스 테스트 가능 | 인터프리터 시작 비용 | **채택** |

- **PySide6 (LGPL, Qt 공식 바인딩)**: `QImageReader`(EXIF 자동회전, 축소 디코딩), `QThreadPool`, `QMovie`(애니 GIF/WebP), `QFile.moveToTrash`(휴지통), HiDPI 자동 지원.
- **Pillow**: `ImageEnhance`(밝기/대비/채도/선명도), `ImageFilter`(블러/샤픈), Qt가 못 여는 포맷의 대체 디코더.
- 시작 비용은 **PyInstaller onedir** 빌드 + 지연 import(Pillow는 편집할 때만 로드)로 상쇄한다.

---

## 3. 아키텍처

```
picswift/
├── app.py        # 진입점: QApplication, 다크 테마, 인자(파일/폴더) 처리
├── window.py     # MainWindow: 메뉴·툴바·단축키·상태바, 각 모듈을 조립 (Controller)
├── canvas.py     # ImageCanvas: 확대/축소/이동/맞춤, 자르기 선택, 정보 오버레이 (View)
├── loader.py     # ImageLoader: 백그라운드 디코딩, LRU 캐시, 선로딩(prefetch) (Model/IO)
├── edits.py      # EditSession(실행취소 스택) + 순수 편집 함수들 (Model)
├── dialogs.py    # 크기조정, 보정(밝기/대비...) 대화상자 (실시간 미리보기)
├── filmstrip.py  # 하단 썸네일 띠 + 백그라운드 썸네일 로더 (v1.1)
├── single.py     # 단일 인스턴스: 이미 열린 창으로 파일 전달 (v1.1)
├── batch.py      # 일괄 처리 엔진 + 대화상자 (v1.2)
├── metadata.py   # EXIF 읽기/표시/저장 시 유지 (v1.2)
├── infopanel.py  # 오른쪽 정보 패널 (v1.2)
├── recent.py     # 최근 항목 (v1.2)
└── updater.py    # GitHub 최신 버전 확인 (v1.2)
└── utils.py      # 지원 확장자, 자연 정렬, 파일 크기 포맷, 탐색기 열기
```

원칙
1. **UI 스레드에서 디코딩 금지.** 디코딩은 `QThreadPool` 워커에서 `QImage` 로 수행 (QImage는 스레드 안전, QPixmap은 UI 스레드 전용).
2. **편집 함수는 순수 함수**: `QImage -> QImage`. 위젯을 모르므로 단위 테스트가 쉽다.
3. **단방향 흐름**: 사용자 입력 → Window(Controller) → EditSession/Loader → Canvas.setImage().
4. **요청 토큰(request id)**: 빠르게 넘길 때 늦게 도착한 이전 이미지 결과가 화면을 덮지 않게 경로 비교로 폐기.

---

## 4. 성능 노하우 (핵심)

### 4.1 디코딩
- `QImageReader.setAutoTransform(True)` → EXIF 방향 자동 적용 (세로 사진이 눕지 않음).
- `QImageReader.setAllocationLimit(0)` → Qt6 기본 256MB 제한 해제 (대형 파노라마 열기).
- Qt가 실패하면 Pillow로 재시도 (`ImageOps.exif_transpose` 포함).

### 4.2 캐시 & 선로딩
- **LRU 캐시**(OrderedDict) — 키: `(경로, 수정시각)`, 용량 기준(기본 600MB) 축출.
- 현재 이미지 표시 직후 **다음 2장 + 이전 1장**을 백그라운드 선로딩 → 넘김이 즉시.
- 이동 방향을 기억해 그 방향을 우선 선로딩.

### 4.3 렌더링
- 맞춤(축소) 보기: 화면 크기에 맞춘 **고품질 축소 픽스맵을 1회 생성해 캐시**, 이후 이동/리페인트는 그 픽스맵만 그린다.
- 확대(>100%): 보이는 영역만 그리고, 400% 이상은 **픽셀 그대로(Nearest)** — 픽셀 편집 확인에 유리.
- 휠 줌은 **커서 위치 고정 줌**(커서 아래 픽셀이 그대로 유지).
- HiDPI: `devicePixelRatio` 를 반영해 흐릿하지 않게.

### 4.4 시작 속도
- 무거운 모듈(Pillow 편집, 대화상자)은 **지연 import**.
- 첫 이미지를 먼저 표시하고, 폴더 목록 스캔(`os.scandir`)은 그 다음.
- 배포는 PyInstaller **onedir**(onefile은 매 실행마다 임시폴더 압축해제로 느림).

### 4.5 메모리
- 실행취소 스택은 최대 30단계 + 총 메모리 상한(약 1GB) 중 먼저 걸리는 쪽에서 오래된 것부터 폐기.
- 미리보기(보정 대화상자)는 최대 1200px로 축소한 이미지로 계산 → 슬라이더가 끊기지 않음.

---

## 5. 기능 명세 & 단축키

| 분류 | 기능 | 단축키 |
|---|---|---|
| 파일 | 열기 / 폴더 열기 | Ctrl+O / Ctrl+Shift+O |
| | 저장(덮어쓰기, 확인) / 다른 이름으로 저장 | Ctrl+S / Ctrl+Shift+S |
| | 휴지통으로 삭제 | Delete |
| | 탐색기에서 보기 / 경로 복사 | Ctrl+E / Ctrl+Shift+C |
| 탐색 | 다음 / 이전 | → Space PgDn / ← Backspace PgUp |
| | 처음 / 마지막 | Home / End |
| | 슬라이드쇼 | F5 |
| 보기 | 화면 맞춤 / 실제 크기 | 0 또는 F / 1 |
| | 확대 / 축소 | + / − / 마우스 휠 |
| | 전체 화면 | F11, Enter, 더블클릭 (Esc 해제) |
| | 정보 패널 (전체화면: 오버레이) | I |
| 편집 | 실행취소 / 다시실행 | Ctrl+Z / Ctrl+Y, Ctrl+Shift+Z |
| | 오른쪽/왼쪽 90° 회전 | R / L |
| | 좌우 / 상하 반전 | H / V |
| | 자르기 (드래그 → Enter 적용, Esc 취소) | C |
| | 크기 조정 | Ctrl+R |
| | 보정(밝기·대비·채도·선명도) | Ctrl+B |
| | 흑백 / 흐림 / 선명하게 | G / 메뉴 / 메뉴 |
| | 모자이크 / 화살표 / 텍스트 (v1.2) | M / A / Shift+T |
| | 일괄 처리 (v1.2) | Ctrl+Shift+B |
| | 클립보드 복사 / 붙여넣기 | Ctrl+C / Ctrl+V |

지원 포맷(읽기): JPG, JPEG, PNG, BMP, GIF(애니메이션), WEBP(애니메이션), TIF/TIFF, ICO, JFIF, PBM/PGM/PPM, TGA, **HEIC/HEIF, AVIF**(v1.1) 등 — Qt 플러그인 + Pillow 대체.
지원 포맷(쓰기): JPG(품질 지정), PNG, BMP, WEBP, TIFF.

---

## 6. 편집 데이터 모델

```
EditSession
 ├─ path          : 원본 경로
 ├─ image         : 현재 QImage
 ├─ _undo / _redo : QImage 스냅샷 스택
 └─ dirty         : 저장되지 않은 변경 여부
apply(fn, *args)  : undo에 현재 상태 push → image = fn(image, *args) → redo 비움
```
- 스냅샷 방식(명령 재생 방식보다 단순하고 버그가 적음). QImage는 암시적 공유(COW)라 복사 비용이 낮다.
- 이미지 이동/종료 시 `dirty` 면 **저장/버리기/취소** 묻기.
- 애니메이션 GIF는 편집 시작 시 현재 프레임 기준 정지 이미지로 전환(명시적으로 상태바에 안내).

---

## 7. UX 규칙
- 다크 테마(Fusion + 어두운 팔레트): 사진 색이 왜곡돼 보이지 않도록 중성 회색 배경.
- 창 제목: `파일명 [*] — PicSwift` (`*` = 미저장 변경).
- 상태바: `3 / 128 · 4032×3024 · 3.4 MB · 25%`.
- 빈 화면에는 "이미지를 끌어다 놓거나 Ctrl+O" 안내.
- 위험 동작(덮어쓰기, 삭제)은 확인창. 삭제는 영구삭제가 아니라 휴지통.
- 창 위치/크기, 마지막 폴더, JPEG 품질은 `QSettings`(레지스트리)에 저장.

---

## 8. Windows 통합
- **연결 프로그램**: `PicSwift.exe "경로"` 인자로 실행 → 해당 파일 표시 + 같은 폴더 탐색.
- **탐색기에서 보기**: `explorer /select,"경로"`.
- **휴지통**: `QFile.moveToTrash()` (추가 의존성 없음).
- **한글 경로**: Qt/Pillow 모두 유니코드 경로 처리. `open()`·`os` 함수만 사용, 콘솔 코드페이지 의존 금지.
- **AppUserModelID** 설정으로 작업표시줄 아이콘이 python 아이콘이 아닌 앱 아이콘으로 표시.

---

## 9. 코드 규칙
- Python 3.10+ 타입힌트, 모듈당 한 책임, 함수 50줄 이내 지향.
- 예외는 사용자 메시지로 변환(상태바/대화상자), 앱이 죽지 않게. 전역 `sys.excepthook` 로 마지막 방어.
- 매직넘버는 모듈 상단 상수로.
- UI 문자열은 한국어.

---

## 10. 테스트 전략
- `QT_QPA_PLATFORM=offscreen` 으로 헤드리스 실행 (CI/클라우드에서도 GUI 테스트 가능).
- 단위: 편집 함수(회전 후 크기 교환, 자르기 범위, 크기조정, 보정), 자연 정렬, 캐시 축출.
- 통합: 창 생성 → 폴더 열기 → 다음/이전 → 회전 → 실행취소 → 다른 이름으로 저장 → 파일 검증.
- 스모크: 손상 파일, 0바이트 파일, 한글 파일명, 대용량(8000×6000) 이미지.

---

## 11. 빌드 & 배포
1. `run.bat` : 처음 실행 시 `.venv` 생성 + 의존성 설치 후 실행(개발/즉시 사용용).
2. `build.bat` : PyInstaller onedir + `--windowed` + 아이콘 → `dist\PicSwift\PicSwift.exe`.
3. 배포 폴더를 통째로 복사하면 설치 없이 실행(포터블).
4. 선택: exe를 이미지 파일의 "연결 프로그램"으로 지정.
5. **일반 사용자 배포 = 설치파일(권장)** `installer/build_installer.sh`
   - 공식 Windows Python(NuGet) + PySide6-**Essentials** 휠을 그대로 담는다 (PyInstaller 불필요, Linux에서도 빌드 가능).
   - QtCore/QtGui/QtWidgets 외 모듈·도구·QML·번역 제거 → 277MB → 93MB, NSIS LZMA 압축 후 약 23MB.
   - 제거 후 `objdump` 로 Qt DLL 의존성 누락 검사 (빌드 실패로 처리).
   - `PicSwift.exe` 는 C로 만든 60KB 실행기: `python\pythonw.exe -I app\PicSwift.pyw %*` 실행.
     `-I`(격리 모드)로 PC에 깔린 다른 Python·PYTHONPATH 영향을 차단.
   - NSIS: 사용자 권한 설치(`%LOCALAPPDATA%\Programs`), 설치 시 compileall 로 첫 실행 가속,
     시작메뉴/바탕화면/연결 프로그램, 설정 → 앱 목록에 제거 등록.
   - 개발용 가상환경·빌드 임시폴더는 동기화 폴더(Google Drive) 밖 `%LOCALAPPDATA%` 에 둔다.

---

## 12. v1.1 설계 — 편의성 업그레이드

### 12.1 썸네일 필름스트립 (`filmstrip.py`)
- 하단 가로 띠(QListWidget, IconMode, 가로 한 줄, 균일 크기). T 키로 표시/숨김, 상태는 QSettings에 기억, 전체화면에서는 자동 숨김.
- **보이는 칸만** 썸네일 생성: 스크롤 후 50ms 디바운스 → 화면에 보이는 범위 ± 여유분만 요청.
  스크롤로 범위가 바뀌면 아직 시작 안 된 작업은 `QThreadPool.clear()` 로 버려 낭비를 막는다.
- 디코딩은 `QImageReader.setScaledSize()` — JPEG은 디코딩 단계에서 축소(DCT 스케일링)되어 원본 디코딩보다 수 배 빠르다.
  Qt가 못 읽으면 Pillow `draft()` + `thumbnail()` 폴백(HEIC/AVIF 포함).
- 현재 이미지 항목을 항상 가운데로 스크롤, 클릭하면 해당 이미지로 이동. 마우스 휠은 가로 스크롤로 변환.

### 12.2 이미 열린 창에서 열기 (`single.py`)
- `QLocalServer`(Windows 명명된 파이프) 이름 `PicSwift-<사용자명>`.
- 두 번째 실행은 QApplication 생성 직후 서버에 접속을 시도 → 성공하면 **절대경로**를 UTF-8 한 줄로 보내고 즉시 종료.
- 보내기 전 `AllowSetForegroundWindow(ASFW_ANY)` 호출: Windows는 백그라운드 프로세스의 창 앞으로 가져오기를 막기 때문에,
  사용자가 방금 실행한(포그라운드 권한이 있는) 쪽이 권한을 넘겨준다.
- 받은 쪽: 최소화 해제 → show/raise/activate → open_path. `--new-window` 인자로 새 창 강제 가능.
- 설치파일은 QtNetwork(Qt6Network.dll)를 포함해야 한다.

### 12.3 자르기 비율 고정 (`canvas.py`)
- 비율: 자유 / 원본 비율 / 1:1 / 4:3 / 3:4 / 3:2 / 2:3 / 16:9 / 9:16. 자르기 모드에서만 툴바에 비율 상자 + 적용/취소 버튼 표시.
- 선택 영역은 **이미지 좌표**로 저장(줌·이동해도 유지). 비율을 고르면 이미지 중앙에 최대 크기의 90% 영역을 바로 만들어 준다.
- 드래그 계산(순수 함수 `constrain_point`): 고정점→현재점 벡터를 비율에 맞추고, 이미지 경계를 넘으면 비율을 유지한 채 축소.
- 선택 영역 안쪽을 드래그하면 영역 이동(경계 안으로 고정).

### 12.4 HEIC / AVIF 지원
- AVIF: Pillow 11.2+ 내장 디코더. HEIC/HEIF: `pillow-heif` (`register_heif_opener()` 를 **처음 필요할 때만** 호출 → 시작 속도 유지).
- 확장자 목록과 "연결 프로그램" 등록에 .heic .heif .avif 추가.
- 쓰기는 지원하지 않는다: 이 형식을 편집 후 저장하면 원본을 덮지 않고 "다른 이름으로 저장"(기본 JPG)으로 유도.
  → 알 수 없는 확장자를 PNG로 간주해 덮어쓰던 위험을 `format_for_path()` 가 빈 값을 돌려주게 바꿔 차단.

## 13. v1.2 설계 — 실무 기능

### 13.1 일괄 처리 (`batch.py`)
- 대화상자: 대상 목록(체크박스, 기본 = 현재 폴더 전체, 파일 추가 가능) + 작업 옵션 + 출력 폴더.
- 옵션: 크기(그대로 / 긴 변 px / 퍼센트), 형식(원본 유지 / JPG / PNG / WebP), 품질, 회전(0/90/180/270),
  메타데이터(유지 / GPS만 제거 / 모두 제거), 파일 이름 접미사, 같은 이름이 있으면 번호 붙이기(덮어쓰기 금지).
- 처리는 **Pillow 순수 함수** `process_one(src, options) -> 결과 경로` (UI 무관 → 단위 테스트).
  EXIF 방향을 먼저 적용하고 Orientation=1 로 저장, 축소는 `Image.reduce`+`LANCZOS`, HEIC/AVIF 원본은 JPG로 저장.
- 백그라운드 스레드 1개에서 순차 실행(디스크 병목·메모리 예측 가능), 진행률/현재 파일/취소, 끝나면 실패 목록과 "출력 폴더 열기".
- 기본 출력 폴더는 `<원본 폴더>\PicSwift_출력` — **원본 폴더에 섞이지 않게**.

### 13.2 EXIF 보기·유지 (`metadata.py`)
- 정보 패널(오른쪽 도킹, I): 파일(이름·크기·해상도·수정일) + 촬영(날짜, 카메라, 렌즈, 초점거리, 조리개, 셔터, ISO) + GPS 좌표.
  Pillow `getexif()` 의 IFD0 / Exif IFD / GPS IFD 를 읽어 사람이 읽는 값으로 변환. 전체화면에서는 기존 오버레이.
- **저장 시 유지**: 원본의 EXIF + ICC 색 프로필을 다시 넣는다. 회전은 이미 픽셀에 반영됐으므로 Orientation=1,
  크기 태그(PixelX/YDimension) 갱신, IFD1 썸네일은 버린다(탐색기에 편집 전 미리보기가 보이는 문제 방지).
- 메뉴 옵션(설정 저장): "저장 시 메타데이터 유지"(기본 켬), "저장 시 위치정보(GPS) 제거"(기본 끔).
- EXIF를 넣어야 하는 저장은 Pillow로(JPEG/WebP/PNG), 그 외는 기존 QImageWriter. 둘 다 임시파일 → 원자적 교체.

### 13.3 모자이크·텍스트·화살표 (`canvas.py` 주석 모드 + `edits.py`)
- 캔버스 도구 모드: `mosaic`(사각형 드래그), `arrow`(선 드래그), `text`(클릭 위치). Esc 로 종료, **도구는 유지되어 연속 작업 가능**.
- 좌표는 이미지 좌표, 미리보기는 점선/선으로. 적용은 순수 함수:
  `pixelate(img, rect, block)`, `blur_region(img, rect, radius)`, `fill_region(img, rect, color)`,
  `draw_arrow(img, p1, p2, color, width)`, `draw_text(img, pos, text, color, size, box)`.
- 크기 기본값은 이미지 짧은 변 비례(선 굵기 0.6%, 글자 4%) → 고해상도 사진에서도 보이는 크기.
- 도구 막대: 모자이크 방식(모자이크/흐림/검정), 강도, 색상, 굵기/글자 크기. 단축키 M(모자이크) A(화살표) Shift+T(텍스트).
- 각 적용은 실행취소 한 단계.

### 13.4 최근 폴더 + 자동 갱신
- 최근 항목 10개(QSettings), 파일 메뉴 하위 메뉴(열 때마다 재구성, 없는 경로는 회색), "목록 지우기".
- `QFileSystemWatcher` 로 현재 폴더 감시 → 300ms 디바운스 → 다시 스캔, 현재 파일 유지(삭제됐으면 가까운 순번),
  필름스트립 갱신. 현재 파일이 밖에서 수정되면(편집 중이 아닐 때) 다시 불러온다.
- 자기 저장으로 생긴 변경은 2초간 무시(저장 직후 다시 불러와 실행취소 기록이 사라지는 문제 방지).

### 13.5 업데이트 알림
- 시작 5초 후, 하루 1회 `https://api.github.com/repos/<저장소>/releases/latest` 조회(백그라운드, 5초 제한).
  Python `urllib` 사용 → Qt TLS 플러그인 불필요. User-Agent `PicSwift/<버전>`, 그 외 정보 전송 없음.
- 더 높은 버전이면 상태바 안내 + "다운로드 페이지 열기" 대화상자. 도움말 메뉴에 "업데이트 확인"(수동), "자동 확인" 토글.
- 실패(오프라인, 비공개 저장소 404 등)는 자동 확인에서는 조용히 무시, 수동 확인에서만 안내.

### 13.6 공개 배포 준비 — 라이선스
- HEIC 해독은 **pi-heif**(BSD, libheif·libde265 = LGPL)로 교체. pillow-heif 휠에는 x265 인코더(GPL)가 포함되어 공개 배포에 부적합.
- 번들 구성요소와 라이선스를 `THIRD_PARTY_NOTICES.md` 에 기록하고 설치파일에 포함. LGPL 라이브러리는 DLL 그대로(동적 링크) 배포.
- 테스트용 HEIC 샘플은 `tests/data/` 에 고정 파일로 둔다(앱에는 인코더 없음).

## 14. 로드맵 (차기 버전 후보)
폴더 변경 감시, 비교 보기(2분할), 텍스트/화살표 주석, 일괄 변환·리사이즈, 색상 히스토그램, EXIF 패널.
