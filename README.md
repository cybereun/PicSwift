# PicSwift 1.1 — 빠른 이미지 뷰어 + 간편 편집기 (Windows)

빠르게 열고, 키보드로 휙휙 넘기고, 회전·자르기·보정까지 바로 하는 가벼운 이미지 앱.

## 가장 쉬운 설치 (권장)
**`PicSwift_Setup_1.1.0.exe`** ([Releases](../../releases)에서 다운로드) 더블클릭 → 다음 → 설치. 끝.
- Python 내장 — 별도 설치·터미널 필요 없음, 관리자 권한 불필요 (`%LOCALAPPDATA%\Programs\PicSwift` 에 설치)
- 시작 메뉴 / 바탕화면 바로가기, 탐색기 우클릭 **연결 프로그램** 등록(선택)
- 제거: **설정 → 앱 → 설치된 앱 → PicSwift → 제거** (설정까지 깨끗이 삭제)
- 처음 실행 시 "Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행** (코드 서명 인증서가 없는 개인 제작 앱이라 표시됨)

## 소스에서 실행 (개발용)
1. **Python 3.10 이상** 설치 (최초 1회) — <https://www.python.org/downloads/> 설치 시 *Add python.exe to PATH* 체크
   또는 PowerShell에서 `winget install Python.Python.3.12`
2. `run.bat` 더블클릭 → 처음에만 1~2분 설치, 이후 바로 실행
3. (선택) `build.bat` → `dist\PicSwift\PicSwift.exe` 생성 (Python 없이 실행 가능한 포터블 앱)
4. (선택) `register_open_with.bat` → 탐색기 우클릭 **연결 프로그램**에 PicSwift 추가

> 가상환경과 빌드 임시파일은 `%LOCALAPPDATA%\PicSwift` 에 만들어집니다.
> (Google Drive 같은 동기화 폴더에 수천 개 파일이 올라가지 않도록)

## v1.1 새 기능
- **썸네일 필름스트립**: 창 아래에 폴더 사진 미리보기 띠, 클릭으로 이동 (T 키로 표시/숨김)
- **이미 열린 창에서 열기**: 탐색기에서 사진을 더블클릭해도 창이 새로 뜨지 않고 기존 창에서 열림
- **자르기 비율 고정**: 자유 / 원본 / 1:1 / 4:3 / 3:4 / 3:2 / 2:3 / 16:9 / 9:16, 영역 이동, 3분할 안내선
- **HEIC(아이폰 사진)·AVIF 지원**: 그대로 열어 보고 편집 후 JPG 등으로 저장

## 주요 기능
- **보기**: 폴더 단위 탐색(자연 정렬), 백그라운드 디코딩 + 선로딩 캐시로 즉시 넘김, 커서 기준 휠 줌, 드래그 이동,
  전체화면, 슬라이드쇼, 정보 오버레이, EXIF 자동 회전, 애니메이션 GIF/WebP 재생, 투명 배경 체커보드
- **편집**: 회전, 반전, 자르기, 크기 조정, 밝기·대비·채도·선명도(실시간 미리보기), 흑백, 흐리게, 선명하게, 실행취소/다시실행(30단계)
- **파일**: 저장(덮어쓰기 확인, 원자적 저장), 다른 이름으로 저장(JPG/PNG/WebP/BMP/TIFF, 품질 지정),
  휴지통 삭제, 탐색기에서 보기, 경로 복사, 클립보드 복사/붙여넣기, 드래그&드롭
- 한글 경로 완벽 지원, 창 위치·마지막 폴더·JPEG 품질 기억

## 단축키
| 동작 | 키 | 동작 | 키 |
|---|---|---|---|
| 다음 / 이전 | → Space / ← Backspace | 처음 / 마지막 | Home / End |
| 화면 맞춤 / 실제 크기 | 0, F / 1 | 확대 / 축소 | + / − / 휠 |
| 전체 화면 | F11, Enter, 더블클릭 | 나가기 | Esc |
| 슬라이드쇼 | F5 | 정보 표시 | I |
| 필름스트립 | T | 새 창으로 열기 | `PicSwift.exe --new-window 파일` |
| 오른쪽 / 왼쪽 회전 | R / L | 좌우 / 상하 반전 | H / V |
| 자르기 | C → 비율 선택·드래그 → Enter | 크기 조정 | Ctrl+R |
| 보정 | Ctrl+B | 흑백 | G |
| 실행취소 / 다시실행 | Ctrl+Z / Ctrl+Y | 저장 / 다른 이름 | Ctrl+S / Ctrl+Shift+S |
| 열기 / 폴더 열기 | Ctrl+O / Ctrl+Shift+O | 휴지통 삭제 | Delete |
| 이미지 복사 / 붙여넣기 | Ctrl+C / Ctrl+V | 탐색기에서 보기 | Ctrl+E |

## 폴더 구조
```
PicSwift/
├── PicSwift.pyw            런처 (콘솔 창 없음)
├── run.bat / build.bat     실행 / exe 빌드
├── register_open_with.bat  "연결 프로그램" 등록
├── run_tests.bat           테스트 실행
├── installer/              설치파일 빌드 (build_installer.sh, PicSwift.nsi, launcher.c)
├── picswift/               소스 (app, window, canvas, loader, edits, dialogs, filmstrip, single, utils)
├── tests/                  헤드리스 자동 테스트
├── assets/                 아이콘
└── docs/
    ├── DEVELOPMENT_GUIDE.md  개발 토탈 가이드 (설계·성능 노하우·규칙)
    └── MASTER_PROMPT.md      마스터 프롬프트 (이 앱을 만든 지시서)
```

## 개발자용
```
python -m pip install -r requirements.txt pytest
python -m picswift [파일 또는 폴더]
python -m pytest -q tests
```

## 설치파일 다시 만들기
Linux 또는 WSL에서 `installer/build_installer.sh` 실행 → `installer/out/PicSwift_Setup_<버전>.exe`
(필요: nsis, mingw-w64, python3, curl, unzip — Windows용 Python·Qt를 내려받아 필요한 부분만 담아 23MB로 압축)

## 새 버전 출시 (자동 릴리스)
1. `picswift/__init__.py` 의 `__version__` 을 올린다 (예: `1.0.1`) → 커밋·푸시
2. 같은 버전으로 태그 푸시: `git tag v1.0.1 && git push origin v1.0.1`
   (또는 GitHub 웹 Releases → Draft a new release 에서 새 태그 생성)
3. GitHub Actions(`.github/workflows/release.yml`)가 테스트 → 설치파일 빌드 → Release 생성 + exe 첨부까지 자동 처리
   - 태그와 `__version__` 이 다르면 빌드를 중단해 잘못된 버전 배포를 막는다
