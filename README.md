# PicSwift 1.4 — 사진첩 · 빠른 뷰어 · 간편 편집기 (Windows)

<p align="center">
  <a href="https://github.com/cybereun/PicSwift/releases/latest"><img alt="최신 버전" src="https://img.shields.io/github/v/release/cybereun/PicSwift?label=release&color=4f8ef7"></a>
  <a href="https://github.com/cybereun/PicSwift/releases"><img alt="다운로드" src="https://img.shields.io/github/downloads/cybereun/PicSwift/total?color=30a46c"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/github/license/cybereun/PicSwift?color=f5c518"></a>
  <img alt="Windows 10/11" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6?logo=windows&logoColor=white">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="Qt PySide6" src="https://img.shields.io/badge/Qt-PySide6-41CD52?logo=qt&logoColor=white">
  <a href="https://github.com/cybereun/PicSwift/actions/workflows/release.yml"><img alt="Release build" src="https://img.shields.io/github/actions/workflow/status/cybereun/PicSwift/release.yml?label=build"></a>
  <a href="https://github.com/cybereun"><img alt="Developer: cybereun" src="https://img.shields.io/badge/developer-cybereun-181717?logo=github"></a>
</p>

사진을 날짜·장소·카메라로 바로 찾고, 지도와 통계로 돌아보고, 회전·자르기·보정·콜라주까지 바로 하는 가벼운 사진 앱.

**소개 페이지 · 다운로드: <https://cybereun.github.io/PicSwift/>**

## 가장 쉬운 설치 (권장)
**`PicSwift_Setup_<버전>.exe`** ([Releases](../../releases)에서 다운로드) 더블클릭 → 다음 → 설치. 끝.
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

![PicSwift](docs/screenshot.png)

## v1.4 새 기능
- **사진첩** (F2): 폴더를 한 번 추가하면 하위 폴더까지 **날짜·장소·카메라별로 자동 정리**. "제주 2025년 5월"처럼 입력해 바로 찾기(Ctrl+F),
  날짜별 묶음, 여러 장 골라 별점·복사·이동·삭제·일괄 처리, 탐색기나 메신저로 끌어다 놓기. 원본은 옮기거나 바꾸지 않음
- **지도** (F4): GPS 가 든 사진을 찍은 곳에 표시. 장소를 누르면 그곳 사진만 모아 보기. 장소 이름은 **인터넷 없이** 읍·면·동까지.
  도로·건물이 필요하면 *상세 지도*(OpenStreetMap)를 켤 수 있음 — 켜기 전에는 아무것도 전송하지 않음
- **위치 지정**: GPS 가 없는 사진도 이름으로 찾거나 지도를 눌러 장소를 넣기 (사진첩에만 기록, 원본 파일은 그대로)
- **통계** (F6): 연도·월·요일·시간대별 사진 수, 많이 찍은 곳, 나라, 카메라. 막대를 누르면 그 사진들로 이동. 목록을 엑셀용 CSV 로 저장
- **콜라주**: 2–12장을 한 장으로 (비율·배치·간격·배경·제목) → 편집 화면에서 이어서 꾸미고 저장
- **자동 보정** (E): 밝기·대비·색을 한 번에

| 사진첩 | 지도 | 통계 |
|---|---|---|
| ![사진첩](docs/screenshot_library.png) | ![지도](docs/screenshot_map.png) | ![통계](docs/screenshot_stats.png) |

## v1.3 기능
- **별점·색 라벨로 고르기**: Ctrl+1–5 별점, Ctrl+0 지우기, Alt+1–5 색 라벨(빨강·노랑·초록·파랑·보라), Alt+0 지우기.
  필름스트립에 배지 표시, 상태바의 **필터**로 "★3 이상"·"빨강 라벨"만 보기, **고르기 → 고른 사진 모으기**(Ctrl+Shift+P)로
  좋은 사진만 다른 폴더에 복사/이동. 원본 파일은 건드리지 않음 (기록은 앱 데이터 폴더에 저장)
- **2장 나란히 비교**: `\` 편집 전후(왼쪽 원본 / 오른쪽 편집본), K 두 사진 비교(지금 사진을 왼쪽에 고정하고 ←/→ 로 오른쪽만 넘기기,
  Shift+K 좌우 바꾸기). 확대·이동이 양쪽에 함께 적용되어 같은 부분을 비교
- **히스토그램 · 레벨 · 커브**: 정보 패널(I) 맨 위에 RGB 히스토그램과 검정/흰색 잘림 %, **레벨·커브**(Ctrl+L)로
  검정점·중간톤·흰점·자동 대비, 채널별 커브를 미리 보며 조정
- **라이트 테마 / English UI**: 보기 → 테마(어둡게·밝게·시스템 따르기, 즉시 적용), 보기 → 언어(한국어·English·시스템 따르기)

| 두 사진 비교 | 레벨 · 커브 |
|---|---|
| ![비교](docs/screenshot_compare.png) | ![커브](docs/screenshot_curves.png) |

| 라이트 테마 · English | 별점 필터 |
|---|---|
| ![Light](docs/screenshot_light_en.png) | ![필터](docs/screenshot_filter.png) |

## v1.2 기능
- **일괄 처리** (Ctrl+Shift+B): 여러 장을 한 번에 크기 조정·형식 변환(HEIC→JPG 등)·회전·메타데이터 정리. 원본은 그대로, 결과는 `PicSwift_출력` 폴더에
- **촬영 정보(EXIF)**: 정보 패널(I)에서 카메라·렌즈·노출·GPS 확인, 지도에서 보기. 편집 후 저장해도 촬영 정보와 색 프로필 유지, 위치 정보만 지우고 저장 가능
- **모자이크·화살표·텍스트** (M / A / Shift+T): 개인정보 가리기, 설명 달기. 여러 번 연속 작업, 각각 실행취소 가능
- **최근 항목 + 폴더 자동 갱신**: 파일 메뉴에서 최근 연 폴더/파일, 폴더에 사진이 추가·삭제·수정되면 바로 반영
- **우클릭 메뉴** (v1.5): 사진 위에서 오른쪽 클릭으로 다른 폴더로 복사·이동(최근 폴더 5개 기억), 이름 변경(Shift+F2), 삭제,
  바탕화면 배경으로 설정, 회전·편집·별점, 촬영 정보. 별점·라벨·지정한 위치는 옮긴 파일을 따라감
- **자동 업데이트**: 켤 때마다 새 버전을 확인해 설치할지 묻고, 허용하면 내려받기(SHA-256 검증) → 설치 → 다시 실행까지 자동으로 진행
  (도움말 메뉴에서 끄기 가능. 제목 표시줄에 현재 버전 표시)
- **휠로 사진 넘기기** (v1.3.1): 기본은 휠 = 이전/다음 사진. 상태 표시줄 **🔍 확대**를 체크(또는 Z)하면 휠 = 확대/축소, Ctrl+휠은 항상 확대
- **고칠 수 있는 글상자** (v1.3.1): 텍스트 도구가 켜져 있는 동안 글상자를 끌어 옮기고, 더블클릭으로 글 수정, 색·크기 변경, Del 로 삭제.
  다른 도구로 바꾸거나 저장할 때 사진에 합쳐짐 (실행취소 1단계)
- **깔끔한 화면** (v1.3.1): 도구 모음은 평소에 숨김. 메뉴 오른쪽 끝 **☰** 버튼이나 Ctrl+T 로 보이기/숨기기

| 모자이크·화살표·텍스트 | 일괄 처리 |
|---|---|
| ![주석](docs/screenshot_annotate.png) | ![일괄 처리](docs/screenshot_batch.png) |

## v1.1 기능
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
| 사진첩 / 보기·편집 | F2 / F3 | 지도 / 통계 | F4 / F6 |
| 이름 변경 | Shift+F2 | 자주 쓰는 기능 | 사진 우클릭 |
| 사진 찾기 | Ctrl+F | 자동 보정 | E |
| 사진첩: 열기 / 모두 선택 | Enter / Ctrl+A | 사진첩으로 돌아가기 | Esc |
| 다음 / 이전 | → Space / ← Backspace | 처음 / 마지막 | Home / End |
| 화면 맞춤 / 실제 크기 | 0, F / 1 | 확대 / 축소 | + / − / Ctrl+휠 |
| 전체 화면 | F11, Enter, 더블클릭 | 나가기 | Esc |
| 슬라이드쇼 | F5 | 정보 패널 | I |
| 필름스트립 | T | 새 창으로 열기 | `PicSwift.exe --new-window 파일` |
| 오른쪽 / 왼쪽 회전 | R / L | 좌우 / 상하 반전 | H / V |
| 자르기 | C → 비율 선택·드래그 → Enter | 크기 조정 | Ctrl+R |
| 보정 | Ctrl+B | 흑백 | G |
| 모자이크 / 화살표 / 텍스트 | M / A / Shift+T | 일괄 처리 | Ctrl+Shift+B |
| 별점 1–5 / 지우기 | Ctrl+1–5 / Ctrl+0 | 색 라벨 / 지우기 | Alt+1–5 / Alt+0 |
| 편집 전후 비교 | \\ | 두 사진 비교 / 좌우 바꾸기 | K / Shift+K |
| 레벨 · 커브 | Ctrl+L | 고른 사진 모으기 | Ctrl+Shift+P |
| 실행취소 / 다시실행 | Ctrl+Z / Ctrl+Y | 저장 / 다른 이름 | Ctrl+S / Ctrl+Shift+S |
| 열기 / 폴더 열기 | Ctrl+O / Ctrl+Shift+O | 휴지통 삭제 | Delete |
| 이미지 복사 / 붙여넣기 | Ctrl+C / Ctrl+V | 탐색기에서 보기 | Ctrl+E |
| 도구 모음 보이기/숨기기 | Ctrl+T, ☰ | 휠로 확대 켜기/끄기 | Z, 상태 표시줄 🔍 확대 |
| 휠 (기본) | 이전 / 다음 사진 | 글상자 | 끌기 = 이동, 더블클릭 = 수정, Del = 삭제 |

## 폴더 구조
```
PicSwift/
├── PicSwift.pyw            런처 (콘솔 창 없음)
├── run.bat / build.bat     실행 / exe 빌드
├── register_open_with.bat  "연결 프로그램" 등록
├── run_tests.bat           테스트 실행
├── site/                   소개 페이지 (GitHub Pages, .github/workflows/pages.yml 로 자동 배포)
├── installer/              설치파일 빌드 (build_installer.sh, PicSwift.nsi, launcher.c)
├── picswift/               소스 (app, window, canvas, loader, edits, dialogs, filmstrip, single,
│                           batch, metadata, infopanel, recent, updater, utils,
│                           ratings, collectdialog, tone, histogram, tonedialog, theme, i18n, i18n_en,
│                           library, librarypage, photogrid, thumbs, geo, mapview, mappage, statspage, collage)
│   └── data/              오프라인 지도·지명 (tools/build_geodata.py 로 생성)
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

## 라이선스
PicSwift 소스 코드는 [MIT 라이선스](LICENSE)로 배포됩니다 — 자유롭게 쓰고, 고치고, 다시 배포할 수 있습니다(저작권·라이선스 고지 유지).
설치파일에 함께 들어가는 오픈소스 구성요소는 각자의 라이선스를 따릅니다(아래).

## 오픈소스 구성요소
장소 이름은 [GeoNames](https://www.geonames.org/)(CC BY 4.0), 지도는 [Natural Earth](https://www.naturalearthdata.com/)(퍼블릭 도메인) 데이터를 가공해 씁니다.
설치파일에는 Python, Qt/PySide6(LGPL-3.0), Pillow, pi-heif(libheif·libde265, LGPL-3.0) 등이 포함됩니다.
자세한 목록과 라이선스는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 를 참고하세요.

## 개인정보
PicSwift 는 사진을 어디에도 업로드하지 않습니다. 네트워크 사용은 **업데이트 확인**(GitHub Releases 에서 최신 버전 조회·설치파일 내려받기, 끌 수 있음)과
사용자가 직접 누른 **지도에서 보기** 링크뿐입니다. 별점·라벨 기록은 내 PC(`%LOCALAPPDATA%\PicSwift`)에만 저장됩니다.

## 개발자
| | |
|---|---|
| 개발 | **cybereun** — [github.com/cybereun](https://github.com/cybereun) |
| 프로젝트 | [github.com/cybereun/PicSwift](https://github.com/cybereun/PicSwift) · 소개 페이지 <https://cybereun.github.io/PicSwift/> |
| 문의 · 버그 신고 | [Issues](https://github.com/cybereun/PicSwift/issues) 에 남겨 주세요 |
| 라이선스 | [MIT](LICENSE) © 2026 cybereun |
