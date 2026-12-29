# PicSwift 우클릭 컨텍스트 메뉴 및 파일 관리 기능 설계

- **작성일**: 2026-12-23
- **대상 버전**: PicSwift v1.3.1 이후

## 1. 목적 (Intent & Why)

사진을 감상하거나 정리할 때 상단 메뉴나 단축키를 찾지 않고도, 사진 위에서 **마우스 오른쪽 클릭 한 번**으로 가장 자주 쓰는 작업(복사·이동·이름 변경·삭제·바탕화면 설정·EXIF 확인·빠른 회전/편집/고르기)을 즉시 실행할 수 있게 한다.

현재 PicSwift(`v1.3.1`)의 `ImageCanvas`에는 컨텍스트 메뉴가 없으며, 단일 파일의 **다른 폴더로 복사/이동**, **이름 변경**, **바탕화면 배경 설정** 기능도 아직 구현되어 있지 않다. 이번 작업은 우클릭 팝업 메뉴와 함께 이 핵심 기능들을 앱의 기존 UX(정보 패널, 필름스트립, 별점·라벨 DB, 다국어, 테마)에 자연스럽게 통합한다.

## 2. 목표 · 비목표 · 금지사항

### 목표 (Goals)
- 사진 캔버스(`canvas`, `compare_canvas`)에서 우클릭 시 상황(사진 있음 / 클립보드 이미지 / 빈 화면 / 자르기·텍스트 모드)에 맞는 컨텍스트 메뉴 표시
- 신규 파일 관리 기능 추가 및 상단 `파일(&F)` 메뉴·단축키 일관 연동:
  - **다른 폴더로 복사** / **다른 폴더로 이동** (+ 최근 복사·이동 대상 폴더 최대 5개 원클릭)
  - **이름 변경** (`F2`)
  - **바탕화면 배경으로 설정** (`채우기` / `맞춤` / `가운데`)
- **EXIF · 사진 정보**: 일반 화면에서는 기존 오른쪽 `InfoPanel`을 열고, 전체 화면에서는 동일한 EXIF/파일/히스토그램 정보를 담은 팝업 대화상자 표시
- 꼭 필요한 기존 기능(이미지 복사, 삭제, 탐색기에서 보기, 경로 복사, 회전, 편집 하위 메뉴, 고르기 하위 메뉴, 화면 맞춤/실제 크기, 전체 화면, 도구 모음 표시)을 깔끔하게 배치
- 한/영 다국어(`i18n.py` / `i18n_en.py`) 완전 지원 및 헤드리스 단위/UI 테스트 추가

### 비목표 (Non-Goals)
- 다중 파일 선택 후 일괄 복사/이동 (기존 `고른 사진 모으기…`, `일괄 처리…`가 담당)
- EXIF 메타데이터 직접 편집
- macOS/Linux 바탕화면 API 지원 (Windows 10/11 대상; 비-Windows 환경에서는 미지원 안내)

### 금지사항 (Anti-Goals)
- 대상 폴더에 같은 이름의 파일이 있을 때 경고 없이 덮어쓰지 않는다 (`utils.unique_path` 사용).
- 이동 시 저장되지 않은 편집 내용(`dirty` 또는 미확정 글상자)을 확인 없이 폐기하지 않는다.
- 이름 변경/이동 후 필름스트립, 별점·색 라벨(`MarkStore`), `QFileSystemWatcher`, `ImageLoader` 캐시가 불일치 상태로 남지 않는다.
- 테스트 실행 시 실제 Windows 바탕화면이나 사용자 설정을 건드리지 않는다.

## 3. 제약 조건 (Constraints)

- 외부 라이브러리 추가 없이 PySide6(Qt6), Pillow, Python 표준 라이브러리(`os`, `shutil`, `ctypes`, `winreg`)만 사용
- 모든 UI 문자열은 `tr()`/`N_()`을 사용하고 `picswift/i18n_en.py`에 동일 자리표시자로 번역 등록 (`tests`의 i18n 무결성 검사 통과 필수)
- `PICSWIFT_SETTINGS`, `PICSWIFT_DATA_DIR` 환경변수 격리 규칙 준수

## 4. 검토한 접근 방식 (Approaches)

| 방식 | 구성 | 장단점 |
|---|---|---|
| **방식 A** | 간결한 실전형 메뉴 + 기존 정보 패널 연계 (복사/이동은 폴더 선택 창 + 직전 폴더 기억) | 메뉴 길이가 적당하고 기존 앱과 일관되나, 여러 폴더로 분류할 때 매번 폴더 창을 열어야 함 |
| **방식 B** | 방식 A + 최근 폴더 원클릭 하위 메뉴 + 독립 EXIF 팝업 창 전용 | 분류 속도는 빠르나 기존 오른쪽 정보 패널(`I`)과 EXIF 팝업이 이원화됨 |
| **방식 C** | 모든 기능을 하위 메뉴 없이 1단계에 나열 *(기각)* | 항목이 20개를 넘어 작은 창에서 스크롤이 생기고 핵심 작업이 묻힘 |

- **선택된 방식**: **방식 A + 최근 복사/이동 폴더 조합** (사용자 승인)
  - 메뉴 구조와 EXIF 패널 연계는 방식 A의 깔끔함과 일관성을 따르되, 전체 화면에서만 EXIF 팝업을 띄워 가시성을 보완한다.
  - `다른 폴더로 복사 ▸` / `다른 폴더로 이동 ▸`에는 최근 대상 폴더(최대 5개)를 하위 메뉴로 제공해 사진 분류 속도를 높인다.

## 5. 상세 설계

### 5.1 우클릭 컨텍스트 메뉴 구성

`ImageCanvas`에서 `contextMenuRequested = Signal(QPoint)`(전역 좌표 `globalPos` 또는 위젯 좌표)를 방출하거나 `MainWindow`가 `Qt.CustomContextMenu`로 연결해 `MainWindow._show_canvas_menu(canvas, pos)`에서 동적으로 `QMenu`를 생성한다.

#### (1) 일반 사진 보기 상태
```text
  [모드 전용 항목 — 자르기 또는 텍스트/주석 도구 활성화 시에만 상단 표시]
    - 자르기 모드: ✔ 자르기 적용 (Enter) / ✖ 자르기 취소 (Esc)
    - 텍스트 도구: (클릭 위치에 글상자가 있으면) 텍스트 수정 / 선택 글상자 삭제
    - 주석 도구 공통: ✔ 도구 끝내기 (Esc)
  ────────────────────────
  이미지 복사 (Ctrl+C)
  다른 폴더로 복사 ▸  [폴더 선택… | ─── | 최근 폴더 1..5 | ─── | 목록 지우기]
  다른 폴더로 이동 ▸  [폴더 선택… | ─── | 최근 폴더 1..5 | ─── | 목록 지우기]
  이름 변경… (F2)
  휴지통으로 삭제 (Del)
  ────────────────────────
  바탕화면 배경으로 설정 ▸  [채우기 / 맞춤 / 가운데]
  EXIF · 사진 정보 (I)
  탐색기에서 보기 (Ctrl+E)
  경로 복사 (Ctrl+Shift+C)
  ────────────────────────
  ⟳ 오른쪽 회전 (R)
  ⟲ 왼쪽 회전 (L)
  편집 ▸   [자르기 · 크기 조정… · 보정… · 레벨 · 커브… | 모자이크 · 화살표 · 텍스트 | 저장 · 다른 이름으로 저장…]
  고르기 ▸  [별점 ★★★★★..★ · 별점 지우기 | 색 라벨 5색 · 라벨 지우기]
  ────────────────────────
  화면 맞춤 (F)
  실제 크기 (1)
  전체 화면 (F11)
  ☰ 도구 모음
```

#### (2) 클립보드 이미지 (파일 경로 없음)
- 파일 경로가 필요한 항목(`다른 폴더로 복사`, `다른 폴더로 이동`, `이름 변경`, `휴지통으로 삭제`, `탐색기에서 보기`, `경로 복사`, `고르기`)은 비활성화한다.
- `이미지 복사`, `바탕화면 배경으로 설정`, `EXIF · 사진 정보`, `회전`, `편집`, `보기`는 정상 동작한다.

#### (3) 빈 화면 (열린 사진 없음)
- `열기… (Ctrl+O)`, `폴더 열기… (Ctrl+Shift+O)`, `붙여넣기 (Ctrl+V)`, 구분선, `☰ 도구 모음`만 간결하게 표시한다.

#### (4) 비교 보기(`compare_canvas`)
- 오른쪽 메인 캔버스(`self.canvas`)와 동일한 메뉴를 띄우되, 파일/편집 동작은 현재 활성 사진(`self.session`) 기준으로 동작한다.

#### (5) 상단 `파일(&F)` 메뉴 연계
- `다른 이름으로 저장…` 아래 또는 `탐색기에서 보기` 주변에 `다른 폴더로 복사…`, `다른 폴더로 이동…`, `이름 변경… (F2)`, `바탕화면 배경으로 설정 ▸`을 함께 배치해 키보드 단축키(`F2`)와 메뉴 탐색 일관성을 유지한다.

### 5.2 다른 폴더로 복사 / 이동 + 최근 대상 폴더

- **최근 대상 폴더 저장**: `recent.py`에 키와 최대 개수를 인자로 받을 수 있는 공용 헬퍼(또는 `recent_dest` 함수)를 두고 `QSettings` 키 `"recent_dest_dirs"`에 최대 5개 저장(복사/이동 공용).
- **폴더 선택 창**: `QFileDialog.getExistingDirectory`의 시작 경로는 최근 대상 폴더 1순위 → 없으면 `self._last_dir()`.
- **복사 (`copy_file_to(dest=None)`)**:
  1. `self.session`과 실제 파일 경로(`os.path.isfile`) 확인.
  2. 대상 폴더가 원본 폴더와 같으면 상태바/안내로 알리고 중단.
  3. `out = utils.unique_path(os.path.join(dest, os.path.basename(src)))`
  4. `shutil.copy2(src, out)` 실행.
  5. 원본에 별점/라벨이 있으면 `self.marks`에 복사본 경로에도 동일하게 기록.
  6. 최근 대상 폴더 목록에 `dest` 추가, 상태바에 `"복사됨: {folder}/{name}"` 표시.
- **이동 (`move_file_to(dest=None)`)**:
  1. `self.session`과 실제 파일 경로 확인.
  2. 미저장 변경이 있으면 `_confirm_discard()` 먼저 수행(취소 시 중단).
  3. 대상 폴더가 원본 폴더와 같으면 안내 후 중단.
  4. `self._ignore_fs_until`을 갱신해 감시자 중복 이벤트 방지.
  5. `out = utils.unique_path(os.path.join(dest, os.path.basename(src)))`, `shutil.move(src, out)`.
  6. `self.marks.move(src, out)`, `self.loader.invalidate(src)`, `self._all_files`/`self.files`/`self.filmstrip`에서 제거하고 다음 인덱스 이미지 로드(`delete_current`와 동일한 흐름).
  7. 최근 대상 폴더 목록에 `dest` 추가, 상태바에 `"이동됨: {folder}/{name}"` 표시.

### 5.3 이름 변경 (`rename_current`, `F2`)

- **입력 UI**: 이름 변경 대화상자(`QDialog` 또는 `QInputDialog` 커스터마이즈)에서 현재 파일명을 보여주되, 확장자를 제외한 파일명 본문만 자동 선택해 바로 입력할 수 있게 한다.
- **유효성 검증 (순수 함수로 분리해 단위 테스트)**:
  - 앞뒤 공백 정리 후 빈 이름 거부
  - Windows 금지 문자(`\/:*?"<>|`) 및 제어 문자 거부, 끝 마침표/공백 거부
  - 확장자가 입력되지 않았으면 기존 파일의 확장자를 자동으로 붙임
  - 기존 파일명과 완전히 같으면 무동작 반환
  - 대소문자만 변경하는 경우(`old.lower() == new.lower()`): Windows에서 허용하되 `os.rename(src, dst)` 수행
  - 다른 파일과 충돌(`os.path.exists(dst)` and `normcase(src) != normcase(dst)`): 덮어쓰기 금지 경고 후 거부
- **상태 동기화**:
  - `self._ignore_fs_until` 갱신 → `os.rename(src, dst)`
  - `self.marks.move(src, dst)`, `self.loader.invalidate(src)`
  - `self.session.path = dst`로 교체 (미저장 편집 상태 `dirty`와 실행취소 스택은 보존)
  - `self._all_files`, `self.files`에서 경로 치환 후 자연 정렬(`natural_key`) 유지, `self.index` 재계산, `filmstrip` 목록·현재 위치·마크 동기화
  - `self._watch_file(dst)`, `_update_title()`, `_update_status()`, `_refresh_info()` 갱신 및 상태바 알림.

### 5.4 바탕화면 배경으로 설정 (`picswift/wallpaper.py`)

- **지원 스타일**:
  - `"fill"` (`채우기`): `WallpaperStyle = "10"`, `TileWallpaper = "0"`
  - `"fit"` (`맞춤`): `WallpaperStyle = "6"`, `TileWallpaper = "0"`
  - `"center"` (`가운데`): `WallpaperStyle = "0"`, `TileWallpaper = "0"`
- **이미지 준비**:
  - `self.flush_texts()` 후 현재 `self.session.image`를 `default_data_dir()` 아래 `wallpaper.png`로 원자적 저장(`.tmp` → `os.replace`).
  - 이렇게 하면 HEIC/AVIF/WebP/클립보드 이미지/회전·보정 중인 이미지까지 Windows 배경화면 API가 안정적으로 인식한다.
- **Windows 적용**:
  - `winreg`로 `HKCU\Control Panel\Desktop`의 `WallpaperStyle`, `TileWallpaper` 기록
  - `ctypes.windll.user32.SystemParametersInfoW(20, 0, abs_path, 0x01 | 0x02)` 호출
  - 호출 실패 또는 비-Windows 플랫폼에서는 명확한 오류 메시지 반환 및 경고 표시.

### 5.5 EXIF · 사진 정보 (`show_exif_info`)

- `infopanel.py`의 HTML 생성 로직을 공용 함수 `render_info_html(info, note="")`로 추출한다.
- **일반 화면**: 우클릭 `EXIF · 사진 정보` 실행 시 오른쪽 `InfoPanel`이 닫혀 있으면 열어주고(`a_info` 체크 동기화), 이미 열려 있으면 포커스/표시를 유지한다.
- **전체 화면**: `InfoPanel` 도킹 위젯이 숨겨져 있으므로, `ExifDialog(QDialog)` 팝업을 띄워 히스토그램 + 파일/촬영(EXIF)/위치(GPS, 지도 링크 포함) 정보를 보여준다. `Esc` 또는 닫기 버튼으로 즉시 전체 화면으로 돌아온다.

## 6. 구현자에게 맡기는 영역 (What's Left to the Builder)

- 파일/함수 분리 세부 구조(`picswift/fileops.py` 분리 여부 vs `utils.py` 확장, `ExifDialog` 배치 위치)
- 최근 폴더 표시 문자열 포맷(폴더명 + 상위 경로 툴팁/보조 표기)
- 메뉴 항목 아이콘/기호 세부 톤(기존 PicSwift 메뉴 스타일과 일관 유지)
- 헤드리스 테스트 케이스 세부 구성 (파일명 검증, 복사/이동/이름변경/마크 이관, 컨텍스트 메뉴 항목 활성화 조건, 배경화면 API 모킹, 전체화면 EXIF 팝업, i18n 키 검증)
