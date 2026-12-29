# PicSwift Context Menu & File Management Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a right-click context menu on the image canvas together with single-file Copy To / Move To (with up to 5 recent destination folders), Rename (`F2`), Set as Desktop Wallpaper (Fill / Fit / Center), and EXIF Info (InfoPanel in normal mode, ExifDialog popup in fullscreen).

**Architecture:** Extract pure file-operation helpers (`picswift/fileops.py`) and Windows wallpaper handling (`picswift/wallpaper.py`) so core logic and edge cases are testable headlessly without touching the OS desktop. Reuse `InfoPanel`'s HTML formatter to power a fullscreen `ExifDialog` in `picswift/infopanel.py`, wire `Qt.CustomContextMenu` on `ImageCanvas` into `MainWindow`, and register all new actions in both the context menu and the top `File` menu with full Korean/English `i18n` coverage.

**Tech Stack:** Python 3.10+, PySide6 (Qt6), Pillow, Python stdlib (`os`, `shutil`, `ctypes`, `winreg`, `re`), pytest (headless `QT_QPA_PLATFORM=offscreen`).

**Spec:** `docs/superpowers/specs/2026-12-23-context-menu-design.md`

## Global Constraints

- No new external dependencies: only PySide6, Pillow, and Python standard library.
- Never silently overwrite an existing file on copy, move, or rename (`utils.unique_path` for copy/move; reject conflict on rename).
- Never discard unsaved edits (`dirty` or uncommitted `canvas.text_items`) on move without `_confirm_discard()`.
- Keep `files`, `_all_files`, `filmstrip`, `MarkStore`, `ImageLoader`, and `QFileSystemWatcher` synchronized after move and rename.
- All Korean UI strings must go through `tr()` / `N_()` and have matching entries (same placeholders, same `&` count, no Hangul in English value) in `picswift/i18n_en.py`.
- All tests must remain isolated via `PICSWIFT_SETTINGS`, `PICSWIFT_DATA_DIR`, and mocked OS wallpaper calls.

## Review Focus

1. **Rename edge cases (Windows FS)**: case-only rename (`img.jpg` → `Img.jpg`) must succeed instead of failing as a conflict; omitting extension preserves original extension; Windows forbidden characters (`\/:*?"<>|`), trailing dots/spaces, and reserved device names (`CON`, `NUL`, `PRN`, `AUX`, `COM1`..`COM9`, `LPT1`..`LPT9`) must be rejected.
2. **Move with unsaved changes or last image in folder**: cancelling `_confirm_discard()` aborts the move leaving file untouched; moving the final image in a folder transitions cleanly to the empty state without stale selection or crashes.
3. **Rename during active edit (`dirty=True`) & natural sort re-indexing**: renaming a modified image preserves `session.dirty` and undo stack, updates `session.path`, re-sorts `files`/`_all_files` via `natural_key`, and keeps `self.index` pointing to the renamed file.
4. **Context menu state matrix (empty / clipboard / file / crop / text tool)**: clipboard images disable file-only actions while keeping copy image, wallpaper, edits, and EXIF enabled; empty canvas shows only Open / Open Folder / Paste / Toolbar; text-tool right-click on a text box exposes edit/delete text-box actions at top.
5. **Fullscreen EXIF popup & wallpaper failure safety**: fullscreen EXIF opens `ExifDialog` with histogram, EXIF, and GPS link; wallpaper export flushes floating text boxes first and reports non-Windows or Win32 API failure cleanly without crashing.

---

### Task 1: Pure File Operations & Recent Destination Folders (`picswift/fileops.py`)

**Files:**
- Create: `picswift/fileops.py`
- Test: `tests/test_context_menu.py`

**Interfaces:**
- Consumes: `picswift.utils.unique_path`, `picswift.ratings.MarkStore`, `picswift.i18n.tr`
- Produces:
  - `MAX_DEST_DIRS: int = 5`
  - `DEST_DIRS_KEY: str = "recent_dest_dirs"`
  - `load_dest_dirs(settings) -> list[str]`
  - `add_dest_dir(settings, folder: str) -> list[str]`
  - `clear_dest_dirs(settings) -> None`
  - `validate_rename(src: str, new_name: str) -> tuple[str | None, str]` — returns `(dst_path, "")` on valid new path, `(src, "")` when unchanged, or `(None, error_message)` on invalid/conflict.
  - `copy_or_move_file(src: str, dest_dir: str, move: bool = False, store: MarkStore | None = None) -> tuple[str | None, str]` — returns `(dst_path, "")` or `(None, error_message)`.

- [ ] **Step 1: Write failing unit tests for `fileops` in `tests/test_context_menu.py`**

```python
def test_dest_dirs_lru_and_limit(tmp_path):
    # Add 7 folders, verify cap at 5, dedup case-insensitively, clear resets to []
    ...

def test_validate_rename_rules(tmp_path):
    # Preserves extension when omitted; allows case-only rename; rejects empty,
    # forbidden chars (\/:*?"<>|), trailing dot/space, reserved names (CON, NUL.png),
    # and conflicts with another existing file.
    ...

def test_copy_and_move_file_with_marks_and_unique_name(tmp_path):
    # Copy creates unique_path on collision and clones Mark; rejects same-folder copy/move;
    # Move relocates file, transfers Mark from old to new, and removes source.
    ...
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests/test_context_menu.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picswift.fileops'`

- [ ] **Step 3: Implement `picswift/fileops.py`**

Implement `load_dest_dirs`, `add_dest_dir`, `clear_dest_dirs`, `validate_rename`, and `copy_or_move_file` matching exact signatures above:
- `validate_rename`: strip whitespace; reject empty; reject path separators or `<>:"|?*` or control chars (`ord(c) < 32`); if `os.path.splitext(name)[1]` is empty, append original extension from `src`; reject stem/name ending with `.` or space; reject reserved Windows device stems (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`, case-insensitive); if `name == os.path.basename(src)`, return `(src, "")`; compute `dst = os.path.join(os.path.dirname(src), name)`; if `os.path.exists(dst)` and `os.path.normcase(dst) != os.path.normcase(src)`, return `(None, tr("같은 이름의 파일이 이미 있습니다"))`.
- `copy_or_move_file`: validate `src` exists and `dest_dir` is a directory; reject if `normcase(dirname(abspath(src))) == normcase(abspath(dest_dir))` with `tr("이미 대상 폴더에 있습니다")`; compute `out = unique_path(os.path.join(dest_dir, os.path.basename(src)))`; use `shutil.move` (with `store.move(src, out)`) when `move=True` or `shutil.copy2` (cloning non-empty mark via `store._put(out, mark)` or helper) when `move=False`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests/test_context_menu.py -v`
Expected: PASS (3 tests)

- [ ] **Step 5: Commit Task 1**

```bash
git add picswift/fileops.py tests/test_context_menu.py
git commit -m "feat: add pure fileops helpers for copy, move, rename and recent folders"
```

---

### Task 2: Windows Desktop Wallpaper Module (`picswift/wallpaper.py`)

**Files:**
- Create: `picswift/wallpaper.py`
- Modify: `tests/test_context_menu.py`

**Interfaces:**
- Consumes: `picswift.ratings.default_data_dir`, `picswift.i18n.N_`, `picswift.i18n.tr`
- Produces:
  - `WALLPAPER_STYLES: list[tuple[str, str, str, str]]` — `[("fill", N_("채우기"), "10", "0"), ("fit", N_("맞춤"), "6", "0"), ("center", N_("가운데"), "0", "0")]`
  - `save_wallpaper_image(img: QImage, data_dir: str | None = None) -> str` — atomically writes `wallpaper.png` into `data_dir or default_data_dir()` and returns absolute path (raises `OSError` if image is null or save fails).
  - `apply_wallpaper(img: QImage, style: str = "fill", data_dir: str | None = None, *, _set_reg=None, _set_spi=None, _platform: str | None = None) -> tuple[bool, str]` — returns `(True, path)` or `(False, error_message)`.

- [ ] **Step 1: Write failing unit tests for `wallpaper` in `tests/test_context_menu.py`**

```python
def test_wallpaper_saves_png_and_applies_styles(tmp_path):
    # Verify fill=("10","0"), fit=("6","0"), center=("0","0") pass expected reg & SPI args,
    # PNG exists on disk and is readable, no temp file left behind.
    ...

def test_wallpaper_handles_non_windows_and_api_failure(tmp_path):
    # Non-win32 returns (False, msg); SPI returning 0 returns (False, msg);
    # null QImage returns (False, msg).
    ...
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests/test_context_menu.py -k wallpaper -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'picswift.wallpaper'`

- [ ] **Step 3: Implement `picswift/wallpaper.py`**

Implement `WALLPAPER_STYLES`, `save_wallpaper_image`, and `apply_wallpaper`:
- Default `_set_reg(style_val, tile_val)` writes `WallpaperStyle` and `TileWallpaper` under `HKCU\Control Panel\Desktop` via `winreg`.
- Default `_set_spi(path)` calls `ctypes.windll.user32.SystemParametersInfoW(20, 0, path, 0x01 | 0x02)` and checks nonzero return.
- Atomic write: save to `wallpaper.png.tmp` using `QImage.save(tmp, "PNG")` then `os.replace(tmp, out)`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests/test_context_menu.py -k wallpaper -v`
Expected: PASS

- [ ] **Step 5: Commit Task 2**

```bash
git add picswift/wallpaper.py tests/test_context_menu.py
git commit -m "feat: add Windows desktop wallpaper helper module"
```

---

### Task 3: Shared Info HTML Renderer & Fullscreen `ExifDialog` (`picswift/infopanel.py`)

**Files:**
- Modify: `picswift/infopanel.py`
- Modify: `tests/test_context_menu.py`

**Interfaces:**
- Consumes: `picswift.metadata.Info`, `picswift.histogram.HistogramWidget`, `picswift.theme`, `picswift.i18n.tr`
- Produces:
  - `render_info_html(info: Info, note: str = "") -> str`
  - `render_clip_html(clip: tuple[float, float]) -> str`
  - `ExifDialog(info: Info | None, hist: dict, clip: tuple[float, float], note: str = "", empty_text: str = "", parent=None)` — modal/closable `QDialog` showing histogram, clip stats, and scrollable EXIF/GPS rich text with a Close button (`Esc` closes).

- [ ] **Step 1: Write failing unit test for `render_info_html` and `ExifDialog` in `tests/test_context_menu.py`**

```python
def test_exif_dialog_renders_sections_gps_and_clipboard():
    # With Info containing EXIF + GPS: dialog HTML contains section values & openstreetmap link.
    # With info=None and empty_text: displays clipboard/empty text cleanly without crash.
    ...
```

- [ ] **Step 2: Run test to verify it fails**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests/test_context_menu.py -k exif_dialog -v`
Expected: FAIL with `ImportError` (`ExifDialog` / `render_info_html` not defined)

- [ ] **Step 3: Refactor `picswift/infopanel.py` to extract `render_info_html` / `render_clip_html` and add `ExifDialog`**

Keep `InfoPanel`'s existing visual behavior identical while delegating HTML formatting to `render_info_html` and `render_clip_html`. Add `ExifDialog(QDialog)` sized ~`420 × 560` with `HistogramWidget`, clip label, `QScrollArea` containing rich-text `QLabel` (`openExternalLinks=True`, `TextBrowserInteraction`), and a `QDialogButtonBox(QDialogButtonBox.Close)`.

- [ ] **Step 4: Run test to verify it passes**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests/test_context_menu.py -k exif_dialog -v`
Expected: PASS

- [ ] **Step 5: Commit Task 3**

```bash
git add picswift/infopanel.py tests/test_context_menu.py
git commit -m "feat: extract info HTML renderer and add fullscreen ExifDialog"
```

---

### Task 4: Canvas Right-Click Context Menu & MainWindow Actions (`picswift/canvas.py`, `picswift/window.py`)

**Files:**
- Modify: `picswift/canvas.py`
- Modify: `picswift/window.py`
- Modify: `tests/test_context_menu.py`

**Interfaces:**
- Consumes: `picswift.fileops` (Task 1), `picswift.wallpaper` (Task 2), `picswift.infopanel.ExifDialog` (Task 3)
- Produces (on `MainWindow`):
  - Actions: `a_copy_to`, `a_move_to`, `a_rename` (`F2`), `a_exif_info`, `wallpaper_actions: dict[str, QAction]`
  - Methods:
    - `copy_file_to(dest: str | None = None) -> bool`
    - `move_file_to(dest: str | None = None) -> bool`
    - `rename_current(new_name: str | None = None) -> bool`
    - `set_wallpaper(style: str = "fill") -> bool`
    - `show_exif_info() -> None`
    - `build_canvas_menu(canvas: ImageCanvas, pos: QPoint | None = None) -> QMenu`
    - `_show_canvas_menu(canvas: ImageCanvas, pos: QPoint) -> None`
    - `_ask_rename(current_name: str) -> tuple[str, bool]` (helper with stem pre-selected in QLineEdit, easily monkeypatchable in tests)

- [ ] **Step 1: Write failing UI integration tests in `tests/test_context_menu.py`**

Cover all Review Focus cases:
1. `test_context_menu_empty_clipboard_file_and_modes(folder, monkeypatch)`:
   - Empty window → menu has Open, Open folder, Paste, Toolbar (no Rename/Delete/Copy To).
   - File loaded → menu has Copy image, Copy to submenu (`폴더 선택…`), Move to submenu, Rename (`F2`), Delete, Wallpaper submenu (Fill/Fit/Center), EXIF info, Explorer, Copy path, Rotate R/L, Edit submenu, Pick submenu, Fit/100%/Fullscreen/Toolbar.
   - Clipboard image → file actions disabled; Copy image, Wallpaper, Edit, EXIF enabled.
   - Crop mode → top actions include Apply crop / Cancel crop.
   - Text tool right-clicking on a text box → top actions include Edit text / Delete text box / Exit tool.
2. `test_copy_to_and_move_to_with_recent_folders(folder, tmp_path, monkeypatch)`:
   - Copy to `dest1` copies file, clones rating/label, adds `dest1` to recent destination menu, keeps original in `files`.
   - Move to `dest2` moves file, transfers Mark, removes from `files`/`filmstrip`, advances selection, adds `dest2` to recent list.
   - Moving while `dirty=True` with user choosing Cancel aborts move.
   - Moving the last remaining file in a 1-file folder transitions cleanly to empty state.
3. `test_rename_current_preserves_dirty_marks_and_sort(folder, monkeypatch)`:
   - Renaming a `dirty=True` image with a rating/label renames on disk, preserves `dirty` and undo stack, transfers Mark, re-sorts naturally (`img1.png` → `img99.png` moves index), updates window title & filmstrip.
   - Conflict / invalid name shows warning and leaves file untouched.
4. `test_set_wallpaper_action_flushes_texts_and_calls_api(folder, monkeypatch)`:
   - Flushes floating text box before exporting, invokes `wallpaper.apply_wallpaper` with chosen style, updates status bar on success and warns on failure.
5. `test_show_exif_info_normal_and_fullscreen(folder, monkeypatch)`:
   - Normal mode opens `info_panel` (`a_info.isChecked() == True`).
   - Fullscreen mode opens `ExifDialog` (verify via monkeypatched `ExifDialog.exec`).

- [ ] **Step 2: Run tests to verify they fail**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests/test_context_menu.py -v`
Expected: FAIL (`AttributeError` for new methods/actions)

- [ ] **Step 3: Wire `CustomContextMenu` on `ImageCanvas` (`picswift/canvas.py`) and implement actions/menu/handlers in `picswift/window.py`**

Details:
- In `picswift/canvas.py`: ensure `mousePressEvent` does not hijack `Qt.RightButton` (already left-button gated); set `self.setContextMenuPolicy(Qt.CustomContextMenu)` in `ImageCanvas.__init__`.
- In `picswift/window.py`:
  - Connect `customContextMenuRequested` on both `self.canvas` and `self.compare_canvas` to `self._show_canvas_menu`.
  - Add `a_copy_to`, `a_move_to`, `a_rename` (`F2`), `a_exif_info`, and `wallpaper_actions` (`fill`/`fit`/`center`).
  - Add `a_copy_to`, `a_move_to`, `a_rename`, and `wallpaper_menu` to top `파일(&F)` menu.
  - Enable/disable new actions properly in `_update_actions()` (`a_copy_to`, `a_move_to`, `a_rename` require `bool(has and self.session.path)`; `wallpaper_actions` and `a_exif_info` require `has`).
  - Implement `_build_dest_menu(title, move)` showing `폴더 선택…`, then up to 5 recent folders (grayed out if missing, showing folder basename with parent path), plus `목록 지우기`.
  - Implement `_ask_rename(current_name)` using a small `QDialog` with `QLineEdit` pre-selecting `0..len(stem)` so typing immediately replaces only the base name.
  - Implement `copy_file_to`, `move_file_to`, `rename_current`, `set_wallpaper`, `show_exif_info`, `build_canvas_menu`, `_show_canvas_menu`.
  - In `rename_current`: update `_ignore_fs_until`, rename on disk, `marks.move`, `loader.invalidate`, `filmstrip.invalidate`, update `session.path`, update `_all_files` and `files` (re-sorted by `natural_key`), update `self.index`, call `filmstrip.set_files(self.files, self.index)` + `filmstrip.set_marks(...)`, `_watch_file(dst)`, `_update_title`, `_update_status`, `_refresh_info`, `_update_compare`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests/test_context_menu.py -v`
Expected: PASS

- [ ] **Step 5: Commit Task 4**

```bash
git add picswift/canvas.py picswift/window.py tests/test_context_menu.py
git commit -m "feat: add canvas right-click context menu and file management actions"
```

---

### Task 5: English Translations (`picswift/i18n_en.py`) & Full Verification

**Files:**
- Modify: `picswift/i18n_en.py`

**Interfaces:**
- Consumes: all new `tr()` / `N_()` strings introduced in Tasks 1–4.
- Produces: complete English entries in `EN` passing `tests/test_picswift.py::test_i18n_complete_and_valid` (or equivalent i18n test).

- [ ] **Step 1: Run existing full test suite to catch any missing i18n keys or regressions**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests -v`
Expected: Existing i18n test lists any missing Korean keys in `EN`.

- [ ] **Step 2: Add all missing English translations to `picswift/i18n_en.py`**

Ensure exact placeholder names (`{name}`, `{folder}`, `{err}`, `{style}`), matching `&` counts, and idiomatic English labels.

- [ ] **Step 3: Run the complete test suite and verify all tests pass**

Run: `"$env:LOCALAPPDATA\PicSwift\venv\Scripts\python.exe" -m pytest tests -v`
Expected: 100% PASS with 0 failures and 0 errors.

- [ ] **Step 4: Commit Task 5**

```bash
git add picswift/i18n_en.py
git commit -m "i18n: add English translations for context menu and file operations"
```
