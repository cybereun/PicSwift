"""MainWindow: 사용자 입력을 받아 Loader/EditSession/Canvas를 조립하는 컨트롤러."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QByteArray, QFileSystemWatcher, QMimeData, QPoint, QPointF, Qt, QTimer, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QGuiApplication, QImage, QImageWriter,
                           QKeySequence, QPainter)
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QInputDialog,
                               QLabel, QLineEdit, QApplication, QHBoxLayout, QMainWindow, QMenu, QMessageBox,
                               QProgressDialog, QSizePolicy, QStackedWidget, QToolBar, QToolButton, QVBoxLayout, QWidget)

from . import REPO, __version__, edits, fileops, i18n, ratings, recent, theme, tone, wallpaper
from .i18n import N_, tr
from .canvas import ImageCanvas
from .edits import EditSession
from .filmstrip import Filmstrip
from .infopanel import ExifDialog, InfoPanel
from . import metadata
from .loader import ImageLoader
from .ratings import EMPTY, LABEL_COLOR, LABELS, Mark
from .utils import (READ_EXTS, WRITE_FORMATS, format_for_path, human_size, is_image,
                    list_images, natural_key, open_settings, reveal_in_explorer, when_free)

APP = "PicSwift"
SLIDESHOW_MS = 3000
WATCH_DEBOUNCE_MS = 300      # 폴더 변경 알림을 모아서 한 번만 다시 스캔
SELF_SAVE_IGNORE_S = 2.0     # 내가 저장해서 생긴 변경은 무시 (저장 직후 다시 불러와 실행취소가 사라지지 않게)
UPDATE_DELAY_MS = 1500          # 켤 때마다 확인: 첫 화면이 뜬 직후
UPDATE_BUSY_RETRY_MS = 3000     # 전체화면·다른 대화상자가 떠 있으면 조금 뒤에 묻는다
# 자르기 비율: (표시 이름, 가로/세로). "원본" 은 현재 이미지 비율로 계산
MOSAIC_STYLES = [N_("모자이크"), N_("흐리게"), N_("검정으로 가리기")]
STRENGTHS = [(N_("약하게"), 0.5), (N_("보통"), 1.0), (N_("강하게"), 2.0)]       # 모자이크 블록/흐림 강도 배율
SIZES = [(N_("작게"), 0.6), (N_("보통"), 1.0), (N_("크게"), 1.6), (N_("아주 크게"), 2.5)]  # 선 굵기·글자 크기 배율
CROP_RATIOS = [(N_("자유"), None), (N_("원본 비율"), "orig"), ("1:1", 1.0), ("4:3", 4 / 3), ("3:4", 3 / 4),
               ("3:2", 3 / 2), ("2:3", 2 / 3), ("16:9", 16 / 9), ("9:16", 9 / 16)]
ANIMATED_EXTS = {".gif", ".webp"}
RESCAN_S = 120               # 사진첩·지도를 다시 열 때 이보다 오래됐으면 폴더를 다시 훑는다
# 화면: (키, 이름, 단축키) (v1.4)
PAGES = [("library", N_("📷 사진첩"), "F2"), ("viewer", N_("✎ 보기 · 편집"), "F3"),
         ("map", N_("📍 지도"), "F4"), ("stats", N_("📊 통계"), "F6")]


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        # PICSWIFT_SETTINGS=<파일> 이면 그 INI 파일 사용 (테스트가 실제 사용자 설정/레지스트리를 건드리지 않게)
        self.settings = open_settings()
        self._files: list[str] = []
        self.index = -1
        self.session: EditSession | None = None
        self._direction = 1
        self._load_started = 0.0

        self._all_files: list[str] = []      # 폴더 전체 (필터 전)
        self._collection = False              # 폴더가 아니라 사진첩에서 고른 목록을 보는 중 (v1.4)
        self.page = "viewer"
        self._back = ""                       # Esc 로 돌아갈 화면
        self._library = None                  # 처음 쓸 때 만든다 (사진 한 장만 볼 때의 시작 속도 유지)
        self._thumbs = None
        self._pages: dict[str, QWidget] = {}
        self.filter = "all"
        self.marks = self._open_mark_store()
        self.compare_mode = ""                # "" | "before" (편집 전후) | "pin" (두 사진)
        self._pin: tuple[str, QImage] | None = None
        self._syncing = False

        self.canvas = ImageCanvas(self)
        self.compare_canvas = ImageCanvas(self)   # 비교 보기 왼쪽(기준). 오른쪽은 self.canvas
        self.compare_canvas.hide()
        self.compare_canvas.setFocusPolicy(Qt.ClickFocus)
        self.filmstrip = Filmstrip(self)
        self.filmstrip.activated.connect(self._on_strip_clicked)
        central = QWidget(self)
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        row.addWidget(self.compare_canvas, 1)
        row.addWidget(self.canvas, 1)
        lay.addLayout(row, 1)
        lay.addWidget(self.filmstrip)
        self._pages["viewer"] = central
        self.stack = QStackedWidget(self)
        self.stack.addWidget(central)
        self.setCentralWidget(self.stack)
        self.info_panel = InfoPanel(self)
        self.info_panel.closed.connect(lambda: (self.a_info.setChecked(False), self.toggle_info()))
        self.info_panel.mapRequested.connect(self.show_on_map)
        self.addDockWidget(Qt.RightDockWidgetArea, self.info_panel)
        self.info_panel.hide()
        self.setAcceptDrops(True)
        self.loader = ImageLoader(self)
        self.loader.loaded.connect(self._on_loaded)

        self.canvas.zoomChanged.connect(lambda _z: self._update_status())
        self.canvas.cropFinished.connect(lambda r: self._edit(edits.crop, r))
        self.canvas.doubleClicked.connect(self.toggle_fullscreen)
        self.canvas.cropModeChanged.connect(self._on_crop_mode)
        self.canvas.viewChanged.connect(lambda: self._sync_view(self.canvas, self.compare_canvas))
        self.compare_canvas.viewChanged.connect(lambda: self._sync_view(self.compare_canvas, self.canvas))
        for c in (self.canvas, self.compare_canvas):
            c.wheelStep.connect(self.step)
            c.customContextMenuRequested.connect(lambda pos, cv=c: self._show_canvas_menu(cv, pos))

        self.slideshow = QTimer(self, interval=SLIDESHOW_MS)
        self.slideshow.timeout.connect(lambda: self.step(1, wrap=True))

        self._build_actions()
        self._build_ui()
        self._ignore_fs_until = 0.0
        self._loaded_mtime = 0.0     # 현재 파일을 불러온/저장한 시점의 수정 시각
        self.watcher = QFileSystemWatcher(self)
        self._dir_timer = QTimer(self, singleShot=True, interval=WATCH_DEBOUNCE_MS)
        self._dir_timer.timeout.connect(self._on_folder_changed)
        self._file_timer = QTimer(self, singleShot=True, interval=WATCH_DEBOUNCE_MS)
        self._file_timer.timeout.connect(self._on_file_changed)
        self.watcher.directoryChanged.connect(lambda _p: self._dir_timer.start())
        self.watcher.fileChanged.connect(lambda _p: self._file_timer.start())

        from .updater import UpdateChecker
        self.updater = UpdateChecker(self)
        self._downloader = None
        self._update_progress: QProgressDialog | None = None
        self._update_cancelled = False
        self.updater.result.connect(self._on_update_result)

        self._restore()
        if self.a_auto_update.isChecked() and not os.environ.get("PICSWIFT_NO_UPDATE_CHECK"):
            QTimer.singleShot(UPDATE_DELAY_MS, self.updater.check)
        self._update_title()
        self._update_actions()

    # ================================================================ 파일 목록 (필름스트립과 동기화)
    @property
    def files(self) -> list[str]:
        return self._files

    @files.setter
    def files(self, value: list[str]) -> None:
        self._files = value
        if hasattr(self, "filmstrip"):
            self.filmstrip.set_files(value, getattr(self, "index", -1))

    # ================================================================ UI 구성
    def _act(self, text: str, slot, keys=(), tip: str = "") -> QAction:
        a = QAction(text, self)
        if keys:
            a.setShortcuts([QKeySequence(k) for k in keys])
        a.setToolTip(f"{tip or text}  ({', '.join(keys)})" if keys else (tip or text))
        a.triggered.connect(slot)
        self.addAction(a)  # 전체화면(메뉴 숨김)에서도 단축키 동작
        return a

    def _build_actions(self) -> None:
        A = self._act
        self.a_open = A(tr("열기…"), self.open_dialog, ["Ctrl+O"])
        self.a_open_dir = A(tr("폴더 열기…"), self.open_folder_dialog, ["Ctrl+Shift+O"])
        self.a_save = A(tr("저장"), self.save, ["Ctrl+S"])
        self.a_save_as = A(tr("다른 이름으로 저장…"), self.save_as, ["Ctrl+Shift+S"])
        self.a_copy_to = A(tr("다른 폴더로 복사…"), lambda: self.copy_file_to())
        self.a_move_to = A(tr("다른 폴더로 이동…"), lambda: self.move_file_to())
        self.a_rename = A(tr("이름 변경…"), lambda: self.rename_current(), ["Shift+F2"])   # F2 = 사진첩
        self.a_delete = A(tr("휴지통으로 삭제"), self.delete_current, ["Del"])
        self.a_reveal = A(tr("탐색기에서 보기"), self.reveal, ["Ctrl+E"])
        self.a_copy_path = A(tr("경로 복사"), self.copy_path, ["Ctrl+Shift+C"])
        self.a_copy = A(tr("이미지 복사"), self.copy_image, ["Ctrl+C"])
        self.a_paste = A(tr("붙여넣기"), self.paste_image, ["Ctrl+V"])
        self.a_exif_info = A(tr("EXIF · 사진 정보"), self.show_exif_info)
        self.wallpaper_actions: dict[str, QAction] = {}
        for key, label, _s, _t in wallpaper.WALLPAPER_STYLES:
            self.wallpaper_actions[key] = A(tr(label), lambda _=False, k=key: self.set_wallpaper(k))
        self.a_quit = A(tr("끝내기"), self.close, ["Alt+F4"])
        self.a_batch = A(tr("일괄 처리…"), self.batch_dialog, ["Ctrl+Shift+B"],
                         tip=tr("여러 장 크기 조정·형식 변환·회전"))
        self.a_keep_meta = A(tr("저장 시 촬영 정보(EXIF) 유지"), lambda: self._save_flag("keep_meta", self.a_keep_meta))
        self.a_keep_meta.setCheckable(True)
        self.a_strip_gps = A(tr("저장 시 위치 정보(GPS) 제거"), lambda: self._save_flag("strip_gps", self.a_strip_gps))
        self.a_strip_gps.setCheckable(True)

        self.a_next = A(tr("다음 ▶"), lambda: self.step(1), ["Right", "Space", "PgDown"])
        self.a_prev = A(tr("◀ 이전"), lambda: self.step(-1), ["Left", "Backspace", "PgUp"])
        self.a_first = A(tr("처음"), lambda: self.go(0), ["Home"])
        self.a_last = A(tr("마지막"), lambda: self.go(len(self.files) - 1), ["End"])
        self.a_slide = A(tr("슬라이드쇼"), self.toggle_slideshow, ["F5"])
        self.a_slide.setCheckable(True)

        self.a_fit = A(tr("화면 맞춤"), self.canvas.fit, ["0", "F"])
        self.a_100 = A(tr("실제 크기"), self.canvas.actual_size, ["1"])
        self.a_zin = A(tr("확대"), self.canvas.zoom_in, ["+", "=", "Ctrl+="])
        self.a_zout = A(tr("축소"), self.canvas.zoom_out, ["-", "Ctrl+-"])
        self.a_full = A(tr("전체 화면"), self.toggle_fullscreen, ["F11", "Return", "Enter"])
        self.a_esc = A(tr("나가기"), self.escape, ["Esc"])
        self.a_info = A(tr("정보 패널"), self.toggle_info, ["I"])
        self.a_wheel_zoom = A(tr("휠로 확대/축소"), self.toggle_wheel_zoom, ["Z"],
                              tip=tr("켜면 마우스 휠로 확대/축소, 끄면 휠로 사진 넘기기 (Ctrl+휠은 항상 확대)"))
        self.a_wheel_zoom.setCheckable(True)
        self.a_info.setCheckable(True)
        self.a_strip = A(tr("필름스트립"), self.toggle_filmstrip, ["T"])
        self.a_strip.setCheckable(True)

        self.a_undo = A(tr("실행 취소"), self.undo, ["Ctrl+Z"])
        self.a_redo = A(tr("다시 실행"), self.redo, ["Ctrl+Y", "Ctrl+Shift+Z"])
        self.a_rot_r = A(tr("⟳ 오른쪽 회전"), lambda: self._edit(edits.rotate, 90), ["R"])
        self.a_rot_l = A(tr("⟲ 왼쪽 회전"), lambda: self._edit(edits.rotate, -90), ["L"])
        self.a_flip_h = A(tr("⇆ 좌우 반전"), lambda: self._edit(edits.flip, True), ["H"])
        self.a_flip_v = A(tr("⇅ 상하 반전"), lambda: self._edit(edits.flip, False), ["V"])
        self.a_crop = A(tr("✂ 자르기"), self.toggle_crop, ["C"])
        self.a_mosaic = A(tr("▦ 모자이크"), lambda: self.toggle_tool("mosaic"), ["M"], tip=tr("모자이크·흐림으로 가리기"))
        self.a_arrow = A(tr("➚ 화살표"), lambda: self.toggle_tool("arrow"), ["A"])
        self.a_text = A(tr("T 텍스트"), lambda: self.toggle_tool("text"), ["Shift+T"])
        for a in (self.a_mosaic, self.a_arrow, self.a_text):
            a.setCheckable(True)
        self.a_crop_ok = A(tr("✔ 적용"), self.canvas.commit_crop, tip=tr("자르기 적용 (Enter)"))
        self.a_crop_cancel = A(tr("✖ 취소"), lambda: self.canvas.set_crop_mode(False), tip=tr("자르기 취소 (Esc)"))
        self.a_resize = A(tr("크기 조정…"), self.resize_dialog, ["Ctrl+R"])
        self.a_adjust = A(tr("보정…"), self.adjust_dialog, ["Ctrl+B"])
        self.a_gray = A(tr("흑백"), lambda: self._edit(edits.grayscale, keep_view=True), ["G"])
        self.a_blur = A(tr("흐리게"), lambda: self._edit(edits.blur, 2.0, keep_view=True))
        self.a_sharp = A(tr("선명하게"), lambda: self._edit(edits.sharpen, keep_view=True))
        self.a_about = A(tr("PicSwift 정보"), self.about, ["F1"])
        self.a_check_update = A(tr("업데이트 확인…"), lambda: self.updater.check(manual=True))
        self.a_auto_update = A(tr("시작할 때 새 버전 자동 확인"),
                               lambda: self._save_flag("auto_update", self.a_auto_update))
        self.a_auto_update.setCheckable(True)
        self.a_toolbar = A(tr("☰ 도구 모음"), self.toggle_toolbar, ["Ctrl+T"], tip=tr("도구 모음 보이기/숨기기"))
        self.a_toolbar.setCheckable(True)

        # ---- 고르기: 별점·색 라벨·필터·모으기 (v1.3)
        self.rating_actions = [A(tr("별점 지우기"), lambda: self.set_rating(0), ["Ctrl+0"])]
        for n in range(1, 6):
            self.rating_actions.append(A("★" * n + "☆" * (5 - n), lambda _=False, n=n: self.set_rating(n),
                                         [f"Ctrl+{n}"], tip=tr("별점 {n}").format(n=n)))
        self.label_actions = [A(tr("라벨 지우기"), lambda: self.set_label(""), ["Alt+0"])]
        for i, (key, name, _color) in enumerate(LABELS, start=1):
            self.label_actions.append(A(tr(name), lambda _=False, k=key: self.set_label(k), [f"Alt+{i}"]))
            self.label_actions[-1].setIcon(self._dot_icon(LABEL_COLOR[key]))
        self.filter_group = QActionGroup(self)
        self.filter_actions: dict[str, QAction] = {}
        for flt in ratings.FILTERS:
            a = QAction(ratings.filter_name(flt), self, checkable=True)
            a.triggered.connect(lambda _=False, f=flt: self.set_filter(f))
            self.filter_group.addAction(a)
            self.filter_actions[flt] = a
        self.filter_actions["all"].setChecked(True)
        self.a_collect = A(tr("고른 사진 모으기…"), self.collect_dialog, ["Ctrl+Shift+P"],
                           tip=tr("별점·라벨로 고른 사진을 한 폴더에 복사/이동"))

        # ---- 비교 보기 (v1.3)
        self.a_compare_before = A(tr("편집 전후 비교"), lambda: self.toggle_compare("before"), ["\\"],
                                  tip=tr("왼쪽 = 원본, 오른쪽 = 편집 후"))
        self.a_compare_pin = A(tr("두 사진 비교"), lambda: self.toggle_compare("pin"), ["K"],
                               tip=tr("지금 사진을 왼쪽에 고정하고 ←/→ 로 오른쪽 사진을 넘기며 비교"))
        for a in (self.a_compare_before, self.a_compare_pin):
            a.setCheckable(True)
        self.a_compare_swap = A(tr("⇄ 좌우 바꾸기"), self.swap_compare, ["Shift+K"])
        self.a_compare_sync = A(tr("확대·이동 함께"), self._on_sync_toggled)
        self.a_compare_sync.setCheckable(True)
        self.a_compare_close = A(tr("✖ 비교 끝내기"), lambda: self.toggle_compare(""))

        # ---- 색 (v1.3)
        self.a_tone = A(tr("레벨 · 커브…"), self.tone_dialog, ["Ctrl+L"], tip=tr("히스토그램을 보며 밝기·대비·색 조정"))

        # ---- 테마 · 언어 (v1.3)
        self.theme_group = QActionGroup(self)
        self.theme_actions: dict[str, QAction] = {}
        for key, name in (("system", N_("시스템 설정 따르기")), ("dark", N_("어둡게")), ("light", N_("밝게"))):
            a = QAction(tr(name), self, checkable=True)
            a.triggered.connect(lambda _=False, k=key: self.set_theme(k))
            self.theme_group.addAction(a)
            self.theme_actions[key] = a
        self.lang_group = QActionGroup(self)
        self.lang_actions: dict[str, QAction] = {}
        for key, name in (("auto", N_("시스템 설정 따르기")), ("ko", "한국어"), ("en", "English")):
            a = QAction(tr(name) if key == "auto" else name, self, checkable=True)
            a.triggered.connect(lambda _=False, k=key: self.set_language(k))
            self.lang_group.addAction(a)
            self.lang_actions[key] = a

        # ---- 화면 전환 · 사진첩 (v1.4)
        self.page_group = QActionGroup(self)
        self.page_actions: dict[str, QAction] = {}
        for key, name, keys in PAGES:
            a = A(tr(name), lambda _=False, k=key: self.show_page(k), [keys])
            a.setCheckable(True)
            self.page_group.addAction(a)
            self.page_actions[key] = a
        self.page_actions["viewer"].setChecked(True)
        self.a_find = A(tr("사진 찾기…"), self.find_photos, ["Ctrl+F"], tip=tr("이름·장소·날짜·카메라로 찾기"))
        self.a_add_folder = A(tr("사진첩에 폴더 추가…"), self.add_library_folder)
        self.a_auto = A(tr("✨ 자동 보정"), lambda: self._edit(tone.auto_enhance, keep_view=True), ["E"],
                        tip=tr("밝기·대비·색을 한 번에 맞추기"))
        self.a_collage = A(tr("▦ 콜라주…"), self.collage_dialog, tip=tr("여러 장을 한 장으로 이어 붙이기 (2–12장)"))
        self.a_location = A(tr("📍 위치 지정…"), self.location_dialog, tip=tr("GPS 가 없는 사진에 찍은 장소를 넣습니다"))
        self.a_show_map = A(tr("🌏 지도에서 보기"), self.show_on_map)

        # 보기·편집 화면에서만 쓰는 것: 다른 화면에서 꺼 두어야 방향키·글자 키가 목록과 검색창으로 간다
        self.nav_actions = [self.a_next, self.a_prev, self.a_first, self.a_last, self.a_slide, self.a_full, self.a_esc,
                            self.a_wheel_zoom, self.a_strip, self.a_toolbar, self.a_crop_ok, self.a_crop_cancel,
                            self.a_compare_sync, self.a_compare_close]
        self.edit_actions = [self.a_auto, self.a_rot_r, self.a_rot_l, self.a_flip_h, self.a_flip_v, self.a_crop,
                             self.a_resize, self.a_adjust, self.a_gray, self.a_blur, self.a_sharp,
                             self.a_mosaic, self.a_arrow, self.a_text, self.a_tone, self.a_save_as, self.a_copy, self.a_fit, self.a_100, self.a_zin, self.a_zout]

    def _build_ui(self) -> None:
        mb = self.menuBar()
        groups = {
            N_("파일(&F)"): [self.a_open, self.a_open_dir, self.a_add_folder, None, self.a_batch, None, self.a_save, self.a_save_as, None,
                       self.a_copy, self.a_paste, self.a_copy_path, self.a_reveal, None,
                       self.a_copy_to, self.a_move_to, self.a_rename, None,
                       self.a_keep_meta, self.a_strip_gps, None,
                       self.a_delete, None, self.a_quit],
            N_("보기(&V)"): [*self.page_actions.values(), None, self.a_find, self.a_show_map, None, self.a_prev, self.a_next, self.a_first, self.a_last, None, self.a_fit,
                       self.a_100, self.a_zin, self.a_zout, None, self.a_compare_before, self.a_compare_pin,
                       self.a_compare_swap, None, self.a_full, self.a_slide, self.a_toolbar, self.a_wheel_zoom, self.a_info, self.a_strip],
            N_("편집(&E)"): [self.a_undo, self.a_redo, None, self.a_rot_l, self.a_rot_r, self.a_flip_h,
                       self.a_flip_v, None, self.a_crop, self.a_resize, None, self.a_auto, self.a_adjust, self.a_tone,
                       self.a_gray, self.a_blur, self.a_sharp, None,
                       self.a_mosaic, self.a_arrow, self.a_text, None, self.a_collage, self.a_location],
            N_("고르기(&P)"): [*self.rating_actions[1:], self.rating_actions[0], None,
                         *self.label_actions[1:], self.label_actions[0], None, self.a_collect],
            N_("도움말(&H)"): [self.a_check_update, self.a_auto_update, None, self.a_about],
        }
        for title, acts in groups.items():
            m = mb.addMenu(tr(title))
            for a in acts:
                m.addSeparator() if a is None else m.addAction(a)
            if title == N_("보기(&V)"):
                m.addSeparator()
                for name, group in ((N_("테마"), self.theme_actions), (N_("언어 (Language)"), self.lang_actions)):
                    sub = m.addMenu(tr(name))
                    sub.addActions(list(group.values()))
            if title == N_("고르기(&P)"):
                self.filter_menu = QMenu(tr("필터"), m)
                self.filter_menu.addActions(list(self.filter_actions.values()))
                m.insertMenu(self.a_collect, self.filter_menu)
            if title == N_("파일(&F)"):
                self.recent_menu = QMenu(tr("최근 항목"), m)
                items = m.actions()
                after = items[items.index(self.a_open_dir) + 1]
                m.insertMenu(after, self.recent_menu)       # "폴더 열기" 바로 아래
                self.recent_menu.aboutToShow.connect(self._build_recent_menu)
                self.wallpaper_menu = QMenu(tr("바탕화면 배경으로 설정"), m)
                self.wallpaper_menu.addActions(list(self.wallpaper_actions.values()))
                items = m.actions()
                m.insertMenu(items[items.index(self.a_rename) + 1], self.wallpaper_menu)

        self._build_nav()
        tb = QToolBar(tr("도구"), self)
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.compare_menu = QMenu(self)
        self.compare_menu.addActions([self.a_compare_before, self.a_compare_pin])
        self.a_compare_btn = QAction(tr("◫ 비교"), self)
        self.a_compare_btn.setToolTip(tr("2장 나란히 비교 (\\ 편집 전후, K 두 사진)"))
        self.a_compare_btn.setMenu(self.compare_menu)
        self.a_compare_btn.triggered.connect(self._compare_button)
        # 저장·되돌리기를 앞에: 창이 좁아도 밀려나 숨지 않게 (열기·이전/다음은 사진첩·필름스트립·휠로)
        for a in (self.a_save, self.a_undo, self.a_redo, None, self.a_rot_l, self.a_rot_r, self.a_crop, None,
                  self.a_auto, self.a_adjust, self.a_tone, None, self.a_mosaic, self.a_arrow, self.a_text, None,
                  self.a_compare_btn, self.a_fit, None, self.a_save_as, self.a_delete):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.addToolBar(tb)
        self.toolbar = tb
        btn = tb.widgetForAction(self.a_compare_btn)
        if isinstance(btn, QToolButton):
            btn.setPopupMode(QToolButton.MenuButtonPopup)
        # 도구 모음은 평소 숨김 → 메뉴 막대 오른쪽 ☰ 버튼(또는 Ctrl+T)으로 열고 닫기
        self.toolbar_btn = QToolButton(self)
        self.toolbar_btn.setDefaultAction(self.a_toolbar)
        self.toolbar_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.toolbar_btn.setAutoRaise(True)
        self.menuBar().setCornerWidget(self.toolbar_btn, Qt.TopRightCorner)

        # 자르기 모드에서만 보이는 도구: 비율 선택 + 적용/취소
        ctb = QToolBar(tr("자르기"), self)
        ctb.setObjectName("crop_toolbar")
        ctb.setMovable(False)
        ctb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        ctb.addWidget(QLabel(tr("  자르기 비율 ")))
        self.ratio_box = QComboBox()
        self.ratio_box.addItems([tr(name) for name, _ in CROP_RATIOS])
        self.ratio_box.setFocusPolicy(Qt.NoFocus)
        self.ratio_box.currentIndexChanged.connect(self._on_ratio_changed)
        ctb.addWidget(self.ratio_box)
        ctb.addSeparator()
        ctb.addAction(self.a_crop_ok)
        ctb.addAction(self.a_crop_cancel)
        self.addToolBarBreak()
        self.addToolBar(ctb)
        ctb.hide()
        self.crop_toolbar = ctb
        self._build_tool_toolbar()
        self._build_compare_toolbar()

        self.st_left, self.st_right = QLabel(), QLabel()
        self.st_mark = QLabel()
        self.filter_box = QComboBox()
        for flt in ratings.FILTERS:
            self.filter_box.addItem(ratings.filter_name(flt), flt)
        self.filter_box.setFocusPolicy(Qt.NoFocus)
        self.filter_box.setToolTip(tr("필터: 별점·라벨로 보이는 사진 거르기"))
        self.filter_box.currentIndexChanged.connect(lambda i: self.set_filter(self.filter_box.itemData(i)))
        self.statusBar().addWidget(self.st_left, 1)
        self.zoom_check = QCheckBox(tr("🔍 확대"))
        self.zoom_check.setFocusPolicy(Qt.NoFocus)
        self.zoom_check.setToolTip(self.a_wheel_zoom.toolTip())
        self.zoom_check.toggled.connect(lambda on: on != self.a_wheel_zoom.isChecked() and self.a_wheel_zoom.trigger())
        self.statusBar().addPermanentWidget(self.zoom_check)
        self.statusBar().addPermanentWidget(self.st_mark)
        self.statusBar().addPermanentWidget(self.filter_box)
        self.statusBar().addPermanentWidget(self.st_right)

    def _build_nav(self) -> None:
        """맨 위 화면 전환 막대: 사진첩 · 보기/편집 · 지도 · 통계 (v1.4)."""
        nav = QToolBar(tr("화면"), self)
        nav.setObjectName("nav_toolbar")
        nav.setMovable(False)
        nav.setContextMenuPolicy(Qt.PreventContextMenu)
        nav.setToolButtonStyle(Qt.ToolButtonTextOnly)
        nav.addActions(list(self.page_actions.values()))
        gap = QWidget()
        gap.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        nav.addWidget(gap)
        self.tools_btn = QToolButton()
        self.tools_btn.setText(tr("🎨 편집 도구"))
        self.tools_btn.setToolTip(self.a_toolbar.toolTip())
        self.tools_btn.setCheckable(True)
        self.tools_btn.setFocusPolicy(Qt.NoFocus)
        self.tools_btn.clicked.connect(lambda _on: self.a_toolbar.trigger())
        self.a_toolbar.toggled.connect(self.tools_btn.setChecked)
        self.nav_tools = nav.addWidget(self.tools_btn)
        nav.addAction(self.a_info)
        self.addToolBar(nav)
        self.addToolBarBreak()
        self.nav = nav
        self._style_nav()

    def _style_nav(self) -> None:
        c = theme.colors()
        self.nav.setStyleSheet(
            f"QToolBar{{background:{c['window']};border-bottom:1px solid {c['strip_border']};padding:4px 8px;spacing:4px;}}"
            "QToolButton{padding:6px 14px;border-radius:6px;font-size:13px;}"
            f"QToolButton:checked{{background:{c['highlight']};color:#ffffff;font-weight:600;}}")

    def _build_compare_toolbar(self) -> None:
        t = QToolBar(tr("비교"), self)
        t.setObjectName("compare_toolbar")
        t.setMovable(False)
        t.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.compare_label = QLabel()
        t.addWidget(self.compare_label)
        t.addSeparator()
        t.addAction(self.a_compare_swap)
        t.addAction(self.a_compare_sync)
        t.addSeparator()
        t.addAction(self.a_compare_close)
        self.addToolBar(t)
        t.hide()
        self.compare_toolbar = t

    @staticmethod
    def _dot_icon(color: str):
        from PySide6.QtGui import QIcon, QPixmap
        pm = QPixmap(14, 14)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(color))
        p.setPen(QColor(0, 0, 0, 90))
        p.drawEllipse(1, 1, 12, 12)
        p.end()
        return QIcon(pm)

    def _build_tool_toolbar(self) -> None:
        """주석 도구 옵션: 도구가 켜졌을 때만 보이고, 도구에 맞는 항목만 표시."""
        t = QToolBar(tr("주석"), self)
        t.setObjectName("tool_toolbar")
        t.setMovable(False)
        t.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.tool_label = QLabel()
        t.addWidget(self.tool_label)
        self.mosaic_style = QComboBox()
        self.mosaic_style.addItems([tr(n) for n in MOSAIC_STYLES])
        self.strength = QComboBox()
        self.strength.addItems([tr(n) for n, _ in STRENGTHS])
        self.size_box = QComboBox()
        self.size_box.addItems([tr(n) for n, _ in SIZES])
        self.color_btn = QToolButton()
        self.color_btn.clicked.connect(self._choose_color)
        self.text_box = QCheckBox(tr("배경 상자"))
        st = self.settings.value
        self.mosaic_style.setCurrentIndex(int(st("tool/mosaic_style", 0)))
        self.strength.setCurrentIndex(int(st("tool/strength", 1)))
        self.size_box.setCurrentIndex(int(st("tool/size", 1)))
        self.text_box.setChecked(self._flag("tool/text_box", True))
        self.tool_color = QColor(str(st("tool/color", "#ff3b30")))
        self._update_color_btn()
        self._tool_widgets = {}
        for key, label, w in (("style", tr("방식"), self.mosaic_style), ("strength", tr("강도"), self.strength),
                              ("color", tr("색"), self.color_btn), ("size", tr("크기"), self.size_box),
                              ("box", "", self.text_box)):
            w.setFocusPolicy(Qt.NoFocus)
            acts = []
            if label:
                acts.append(t.addWidget(QLabel(f"  {label} ")))
            acts.append(t.addWidget(w))
            self._tool_widgets[key] = acts
        for w in (self.mosaic_style, self.strength, self.size_box):
            w.currentIndexChanged.connect(lambda _i: self._save_tool_settings())
        self.text_box.toggled.connect(lambda _b: self._save_tool_settings())
        # 선택된 글상자가 있으면 색·크기·배경 바꾸기가 그 글상자에 바로 적용
        self.size_box.currentIndexChanged.connect(lambda _i: self._restyle_text())
        self.text_box.toggled.connect(lambda _b: self._restyle_text())
        t.addSeparator()
        self.a_tool_done = self._act(tr("✔ 끝내기"), lambda: self.canvas.set_tool(""), tip=tr("도구 끝내기 (Esc)"))
        t.addAction(self.a_tool_done)
        self.addToolBar(t)
        t.hide()
        self.tool_toolbar = t
        self.canvas.toolChanged.connect(self._on_tool_changed)
        self.canvas.annotateRect.connect(self._apply_mosaic)
        self.canvas.annotateLine.connect(self._apply_arrow)
        self.canvas.annotatePoint.connect(self._apply_text)
        self.canvas.textEditRequested.connect(self._edit_text)
        self.canvas.textsChanged.connect(self._on_texts_changed)

    def _restore(self) -> None:
        geo = self.settings.value("geometry")
        if isinstance(geo, QByteArray) and not geo.isEmpty():
            self.restoreGeometry(geo)
        else:
            self.resize(1200, 800)
        self.a_auto_update.setChecked(self._flag("auto_update", True))
        self.a_toolbar.setChecked(self._flag("toolbar", False))
        self.a_wheel_zoom.setChecked(self._flag("wheel_zoom", False))
        for c in (self.canvas, self.compare_canvas):
            c.wheel_zoom = self.a_wheel_zoom.isChecked()
        self.zoom_check.blockSignals(True)
        self.zoom_check.setChecked(self.a_wheel_zoom.isChecked())
        self.zoom_check.blockSignals(False)
        self.toolbar.setVisible(self.a_toolbar.isChecked())
        self.a_keep_meta.setChecked(self._flag("keep_meta", True))
        self.a_strip_gps.setChecked(self._flag("strip_gps", False))
        if self._flag("info_panel", False):
            self.a_info.setChecked(True)
            self.toggle_info()
        show_strip = str(self.settings.value("filmstrip", "true")).lower() == "true"
        self.a_strip.setChecked(show_strip)
        self.filmstrip.setVisible(show_strip)
        self.a_compare_sync.setChecked(self._flag("compare_sync", True))
        name = str(self.settings.value("theme", "dark"))
        self.theme_actions.get(name, self.theme_actions["dark"]).setChecked(True)
        lang = str(self.settings.value("language", "auto"))
        self.lang_actions.get(lang, self.lang_actions["auto"]).setChecked(True)
        idx = int(self.settings.value("crop_ratio", 0))
        self.ratio_box.setCurrentIndex(idx if 0 <= idx < len(CROP_RATIOS) else 0)
        self._on_ratio_changed(self.ratio_box.currentIndex())

    # ================================================================ 열기 / 탐색
    def open_path(self, path: str) -> None:
        path = os.path.abspath(path)
        if not self._confirm_discard():
            return
        self._collection = False
        self.show_page("viewer")
        self._reset_filter()
        if os.path.isdir(path):
            self._set_listing(list_images(path))
            self.settings.setValue("last_dir", path)
            recent.add(self.settings, path)
            self._watch_folder(path)
            if not self.files:
                self._show_empty(tr("이 폴더에는 이미지가 없습니다"))
                return
            self._load_index(0)
            return
        if not os.path.isfile(path):
            self._all_files = []
            self._show_empty(tr("파일을 찾을 수 없습니다:\n{path}").format(path=path))
            return
        self.settings.setValue("last_dir", os.path.dirname(path))
        recent.add(self.settings, path)
        self._watch_folder(os.path.dirname(path))
        self._all_files = [path]
        self.files, self.index = [path], 0
        self._load_index(0)  # 첫 이미지 먼저 표시
        QTimer.singleShot(0, lambda: self._scan_folder(path))  # 그 다음 폴더 스캔

    def _scan_folder(self, current: str) -> None:
        if self._collection:                     # 사진첩 목록: 새로 저장한 파일만 옆에 끼워 넣는다
            if current not in self._all_files:
                at = self._all_files.index(self.files[self.index]) + 1 if self.files else 0
                self._all_files.insert(at, current)
                files = list(self.files)
                files.insert(self.index + 1, current)
                self.index += 1
                self.files = files
            return
        files = list_images(os.path.dirname(current))
        norm = os.path.normcase(current)
        for i, f in enumerate(files):
            if os.path.normcase(f) == norm:
                self.files, self.index = files, i
                break
        else:  # 확장자가 목록에 없는 파일을 직접 연 경우
            files.append(current)
            files.sort(key=lambda p: natural_key(os.path.basename(p)))
            self.files, self.index = files, files.index(current)
        self._all_files = list(self.files)
        self.filmstrip.set_marks(self.marks.get_many(self.files))
        self.filmstrip.set_current(self.index)
        self._prefetch()
        self._update_status()

    def open_dialog(self) -> None:
        pattern = " ".join(f"*{e}" for e in sorted(READ_EXTS))
        path, _ = QFileDialog.getOpenFileName(self, tr("이미지 열기"), self._last_dir(),
                                              tr("이미지 ({pattern});;모든 파일 (*)").format(pattern=pattern))
        if path:
            self.open_path(path)

    def open_folder_dialog(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("폴더 열기"), self._last_dir())
        if path:
            self.open_path(path)

    def _last_dir(self) -> str:
        return str(self.settings.value("last_dir", os.path.expanduser("~")))

    def step(self, delta: int, wrap: bool = False) -> None:
        if not self.files:
            return
        n = len(self.files)
        i = self.index + delta
        if wrap:
            i %= n
        elif not 0 <= i < n:
            self.statusBar().showMessage(tr("마지막 이미지입니다") if delta > 0 else tr("첫 이미지입니다"), 1500)
            return
        self._direction = 1 if delta > 0 else -1
        self.go(i)

    def go(self, i: int) -> None:
        if not self.files or not 0 <= i < len(self.files) or i == self.index and self.session:
            return
        if self.canvas.crop_mode():
            self.canvas.set_crop_mode(False)
        if not self._confirm_discard():
            return
        self._load_index(i)

    def _load_index(self, i: int) -> None:
        self.index = i
        self.filmstrip.set_current(i)
        self.canvas.take_texts()
        self.session = None
        self._load_started = time.perf_counter()
        self.st_left.setText(tr("불러오는 중… {name}").format(name=os.path.basename(self.files[i])))
        self.loader.request(self.files[i])

    def _on_loaded(self, path: str, img: QImage, err: str) -> None:
        if not self.files or path != self.files[self.index]:
            return
        if img.isNull():
            self.session = None
            self.canvas.clear(tr("이미지를 열 수 없습니다\n{name}\n\n{err}").format(name=os.path.basename(path), err=err))
        else:
            self.session = EditSession(path, img)
            self.canvas.set_image(img)
            self._watch_file(path)
            self._loaded_mtime = self._mtime(path)
            if os.path.splitext(path)[1].lower() in ANIMATED_EXTS:
                self.canvas.set_movie(path)
        ms = (time.perf_counter() - self._load_started) * 1000
        self.statusBar().showMessage(f"{ms:.0f} ms", 1200)
        self._update_title()
        self._update_status()
        self._update_actions()
        self._refresh_info()
        self._update_compare()
        self._prefetch()

    def _prefetch(self) -> None:
        if not self.files:
            return
        d, i, n = self._direction, self.index, len(self.files)
        order = [i + d, i + 2 * d, i - d]
        self.loader.prefetch([self.files[j] for j in order if 0 <= j < n and j != i])

    def _show_empty(self, msg: str) -> None:
        if self.compare_mode:
            self.toggle_compare("")
        self.files, self.index, self.session = [], -1, None
        self.canvas.clear(msg)
        self._update_title()
        self._update_status()
        self._update_actions()

    # ================================================================ 편집
    def _edit(self, fn, *args, keep_view: bool = False) -> None:
        if not self.session:
            return
        if fn is not edits.draw_texts:
            self.flush_texts()
        if self.canvas.is_animated():
            self.statusBar().showMessage(tr("애니메이션은 현재 프레임 기준 정지 이미지로 편집됩니다"), 3000)
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            img = self.session.apply(fn, *args)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP, tr("편집 실패: {err}").format(err=e))
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.canvas.set_image(img, keep_view=keep_view)
        self._after_edit()

    def _after_edit(self) -> None:
        self._update_compare()
        self._refresh_info()
        self._update_title()
        self._update_status()
        self._update_actions()

    def undo(self) -> None:
        if self.canvas.text_items:                 # 아직 새기지 않은 글상자: 마지막 것부터 취소
            self.canvas.text_items.pop()
            self.canvas.text_sel = -1
            self.canvas.update()
            self._on_texts_changed()
            return
        if self.session and self.session.can_undo():
            self.canvas.set_image(self.session.undo())
            self._after_edit()

    def redo(self) -> None:
        self.flush_texts()
        if self.session and self.session.can_redo():
            self.canvas.set_image(self.session.redo())
            self._after_edit()

    def toggle_crop(self) -> None:
        if self.session:
            self.canvas.set_crop_mode(not self.canvas.crop_mode())
            self.canvas.setFocus()

    def resize_dialog(self) -> None:
        self.flush_texts()
        if not self.session:
            return
        from .dialogs import ResizeDialog
        dlg = ResizeDialog(self.session.image, self)
        if dlg.exec():
            s = dlg.target_size()
            self._edit(edits.resize, s.width(), s.height())

    def batch_dialog(self) -> None:
        from .batch import BatchDialog
        files = self._selected_paths() if self.page == "library" else list(self.files)
        folder = os.path.dirname(files[0]) if files else self._last_dir()
        BatchDialog(files, folder, self.settings, self).exec()

    def adjust_dialog(self) -> None:
        self.flush_texts()
        if not self.session:
            return
        from .dialogs import AdjustDialog
        dlg = AdjustDialog(self.session.image, self)
        dlg.resize(760, 640)
        if dlg.exec() and not dlg.is_identity():
            factors = dlg.factors()
            self._edit(lambda im: edits.adjust(im, **factors), keep_view=True)

    # ================================================================ 저장 / 파일
    def save(self) -> bool:
        self.flush_texts()
        if not self.session:
            return False
        path = self.session.path
        fmt = format_for_path(path) if path else ""
        writable = {bytes(f).decode().upper() for f in QImageWriter.supportedImageFormats()}
        if not path or fmt not in writable or fmt == "GIF":
            # HEIC/AVIF/GIF 등은 원본을 덮지 않고 다른 이름으로 저장으로 유도
            return self.save_as()
        if QMessageBox.question(self, APP, tr("원본 파일을 덮어쓸까요?\n{name}").format(name=os.path.basename(path)),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        return self._write(path, fmt)

    def save_as(self) -> bool:
        self.flush_texts()
        if not self.session:
            return False
        cur = self.session.path or os.path.join(self._last_dir(), "image.png")
        base, ext = os.path.splitext(cur)
        if not format_for_path(cur) or format_for_path(cur) == "GIF":
            ext = ".jpg"   # 쓰기 불가 형식(HEIC/AVIF 등)은 JPG를 기본으로 제안
            cur = base + ext
        filters = list(WRITE_FORMATS)
        selected = next((f for f, (e, _) in WRITE_FORMATS.items()
                         if format_for_path(cur) == format_for_path("x" + e)), filters[1])
        path, chosen = QFileDialog.getSaveFileName(self, tr("다른 이름으로 저장"), base + tr("_편집") + ext,
                                                   ";;".join(filters), selected)
        if not path:
            return False
        if not format_for_path(path):   # 확장자 없음/쓰기 불가 → 선택한 형식의 확장자로
            path = os.path.splitext(path)[0] + WRITE_FORMATS.get(chosen, (".png", "PNG"))[0]
        return self._write(path, format_for_path(path))

    def _write(self, path: str, fmt: str) -> bool:
        img = self.session.image
        quality = -1
        if fmt in ("JPEG", "WEBP"):
            q0 = int(self.settings.value("jpeg_quality", 92))
            quality, ok = QInputDialog.getInt(self, tr("품질"), tr("{fmt} 품질 (1–100)").format(fmt=fmt), q0, 1, 100)
            if not ok:
                return False
            self.settings.setValue("jpeg_quality", quality)
        if fmt == "JPEG" and img.hasAlphaChannel():  # JPEG는 투명도 미지원 → 흰 배경 합성
            flat = QImage(img.size(), QImage.Format_RGB32)
            flat.fill(QColor("white"))
            p = QPainter(flat)
            p.drawImage(0, 0, img)
            p.end()
            img = flat
        tmp = path + ".picswift-tmp"
        self._ignore_fs_until = time.monotonic() + SELF_SAVE_IGNORE_S
        ok, err = self._write_file(img, tmp, fmt, quality)
        if ok:
            try:
                when_free(os.replace, tmp, path)  # 원자적 교체: 저장 중 오류로 원본이 깨지지 않음
            except OSError as e:
                ok, err = False, str(e)
        if not ok:
            if os.path.exists(tmp):
                os.remove(tmp)
            QMessageBox.warning(self, APP, tr("저장하지 못했습니다:\n{err}").format(err=err))
            return False
        self.loader.invalidate(path)
        self.filmstrip.invalidate(path)
        self.session.mark_saved(path)
        self._watch_file(path)                 # 교체 저장으로 풀린 감시를 다시 등록
        self._loaded_mtime = self._mtime(path)
        self._refresh_info()
        self.statusBar().showMessage(tr("저장됨: {path}").format(path=path), 3000)
        if self._library is not None:
            self._library.refresh_file(path)
        if self._collection or not self.files or os.path.dirname(path) == os.path.dirname(self.files[0]) \
                or len(self.files) <= 1:
            self._scan_folder(path)
        self._update_title()
        self._update_status()
        return True

    def _write_file(self, img: QImage, path: str, fmt: str, quality: int) -> tuple[bool, str]:
        """메타데이터 유지가 켜져 있고 원본에 EXIF/색 프로필이 있으면 Pillow 로, 아니면 Qt 로 저장."""
        src = self.session.path if self.session else ""
        if self.a_keep_meta.isChecked() and fmt in metadata.PILLOW_FORMATS:
            exif, icc = metadata.source_metadata(src)
            if (exif is not None and len(exif)) or icc:
                try:
                    mode = metadata.STRIP_GPS if self.a_strip_gps.isChecked() else metadata.KEEP
                    exif_bytes = metadata.clean_exif(exif, img.width(), img.height(), mode)
                    metadata.save_pillow(edits.qimage_to_pil(img), path, fmt, quality, exif_bytes, icc)
                    return True, ""
                except Exception as e:  # noqa: BLE001 - 메타데이터 문제로 저장 자체가 막히지 않게 Qt 로 재시도
                    self.statusBar().showMessage(tr("메타데이터 없이 저장합니다: {err}").format(err=e), 4000)
        writer = QImageWriter(path, fmt.encode())
        writer.setQuality(quality)
        if writer.write(img):
            return True, ""
        return False, writer.errorString()

    def delete_current(self, file_only: bool = False) -> None:
        if self.page == "library":
            self._delete_selected()
            return
        if not file_only and self.canvas.tool() == "text" and self.canvas.text_sel >= 0:   # Del = 선택한 글상자 지우기
            del self.canvas.text_items[self.canvas.text_sel]
            self.canvas.text_sel = -1
            self.canvas.update()
            self._on_texts_changed()
            return
        if not self.files or not self.session or not self.session.path:
            return
        path = self.files[self.index]
        if QMessageBox.question(self, APP, tr("휴지통으로 보낼까요?\n{name}").format(name=os.path.basename(path)),
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        from PySide6.QtCore import QFile
        res = QFile.moveToTrash(path)
        ok = res[0] if isinstance(res, tuple) else bool(res)
        if not ok:
            QMessageBox.warning(self, APP, tr("삭제하지 못했습니다."))
            return
        self.loader.invalidate(path)
        self._forget_photos([path])
        if path in self._all_files:
            self._all_files.remove(path)
        self.session.dirty = False
        del self.files[self.index]
        self.filmstrip.remove(self.index)
        if not self.files:
            self._show_empty(tr("폴더에 남은 이미지가 없습니다"))
            return
        self._load_index(min(self.index, len(self.files) - 1))

    def _forget_photos(self, paths: list[str]) -> None:
        """휴지통으로 간 사진의 별점·썸네일·색인을 지운다."""
        for p in paths:
            self.marks.forget(p)
        if self._library is not None:
            for p in paths:
                photo = self._library.get(p)
                if photo is not None:
                    self.thumbs.forget(photo)
            self._library.remove(paths)

    def _delete_selected(self) -> None:
        paths = self._selected_paths()
        if not paths:
            return
        text = tr("휴지통으로 보낼까요?\n{name}").format(name=os.path.basename(paths[0])) if len(paths) == 1 else \
            tr("고른 사진 {n}장을 휴지통으로 보낼까요?").format(n=len(paths))
        if QMessageBox.question(self, APP, text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.Yes) != QMessageBox.Yes:
            return
        from PySide6.QtCore import QFile
        gone = []
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for p in paths:
                res = QFile.moveToTrash(p)
                if res[0] if isinstance(res, tuple) else res:
                    gone.append(p)
                    self.loader.invalidate(p)
        finally:
            QGuiApplication.restoreOverrideCursor()
        self._forget_photos(gone)
        self._drop_from_viewer()
        if len(gone) < len(paths):
            QMessageBox.warning(self, APP, tr("{n}장을 삭제하지 못했습니다.").format(n=len(paths) - len(gone)))
        else:
            self.statusBar().showMessage(tr("{n}장을 휴지통으로 보냈습니다").format(n=len(gone)), 3000)

    def reveal(self) -> None:
        if self.page == "library":
            for p in self._selected_paths()[:1]:
                reveal_in_explorer(p)
            return
        if self.session and self.session.path:
            reveal_in_explorer(self.session.path)

    def copy_path(self) -> None:
        if self.page == "library":
            QGuiApplication.clipboard().setText("\n".join(os.path.normpath(p) for p in self._selected_paths()))
            self.statusBar().showMessage(tr("경로를 복사했습니다"), 1500)
            return
        if self.session and self.session.path:
            QGuiApplication.clipboard().setText(os.path.normpath(self.session.path))
            self.statusBar().showMessage(tr("경로를 복사했습니다"), 1500)

    def copy_image(self) -> None:
        if self.page == "library":               # 사진첩: 파일째 복사 (탐색기·메신저에 붙여넣기)
            paths = self._selected_paths()
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
            QGuiApplication.clipboard().setMimeData(mime)
            self.statusBar().showMessage(tr("사진 {n}장을 복사했습니다").format(n=len(paths)), 1500)
            return
        self.flush_texts()
        if self.session:
            QGuiApplication.clipboard().setImage(self.session.image)
            self.statusBar().showMessage(tr("이미지를 클립보드에 복사했습니다"), 1500)

    def paste_image(self) -> None:
        img = QGuiApplication.clipboard().image()
        if img.isNull():
            self.statusBar().showMessage(tr("클립보드에 이미지가 없습니다"), 1500)
            return
        self._open_new_image(img)

    def _open_new_image(self, img: QImage) -> None:
        """파일이 없는 새 이미지(붙여넣기·콜라주)를 편집 화면에."""
        if not self._confirm_discard():
            return
        self._collection = False
        self.show_page("viewer")
        self.files, self.index, self._all_files = [], -1, []
        self.session = EditSession("", img)
        self.session.dirty = True
        self.canvas.set_image(img)
        self._after_edit()

    def _ask_dest_dir(self, title: str) -> str:
        recent_dirs = fileops.load_dest_dirs(self.settings)
        start = next((d for d in recent_dirs if os.path.isdir(d)), self._last_dir())
        return QFileDialog.getExistingDirectory(self, title, start)

    def copy_file_to(self, dest: str | None = None) -> bool:
        if not self.session or not self.session.path or not os.path.isfile(self.session.path):
            return False
        src = self.session.path
        if dest is None:
            dest = self._ask_dest_dir(tr("다른 폴더로 복사"))
            if not dest:
                return False
        out, err = fileops.copy_or_move_file(src, dest, move=False, store=self.marks)
        if not out:
            QMessageBox.warning(self, APP, tr("복사하지 못했습니다:\n{err}").format(err=err))
            return False
        fileops.add_dest_dir(self.settings, dest)
        if self._library is not None:
            self._library.refresh_file(out)
        folder_name = os.path.basename(dest.rstrip("\\/")) or dest
        self.statusBar().showMessage(
            tr("복사됨: {folder}/{name}").format(folder=folder_name, name=os.path.basename(out)), 3000)
        return True

    def move_file_to(self, dest: str | None = None) -> bool:
        if not self.session or not self.session.path or not os.path.isfile(self.session.path):
            return False
        src = self.session.path
        if dest is None:
            dest = self._ask_dest_dir(tr("다른 폴더로 이동"))
            if not dest:
                return False
        if not os.path.isdir(dest):
            QMessageBox.warning(self, APP, tr("이동하지 못했습니다:\n{err}").format(err=tr("대상 폴더를 찾을 수 없습니다.")))
            return False
        if os.path.normcase(os.path.dirname(os.path.abspath(src))) == os.path.normcase(os.path.abspath(dest)):
            QMessageBox.warning(self, APP, tr("이동하지 못했습니다:\n{err}").format(err=tr("이미 대상 폴더에 있습니다")))
            return False
        if not self._confirm_discard():
            return False
        if not self.session or not self.session.path or not os.path.isfile(self.session.path):
            return False
        src = self.session.path
        self._ignore_fs_until = time.monotonic() + SELF_SAVE_IGNORE_S
        self._watch_file("")
        was_anim = self.canvas.is_animated()
        self.canvas.stop_movie()
        out, err = fileops.copy_or_move_file(src, dest, move=True, store=self.marks)
        if not out:
            if was_anim:
                self.canvas.set_movie(src)
            self._watch_file(src)
            QMessageBox.warning(self, APP, tr("이동하지 못했습니다:\n{err}").format(err=err))
            return False
        fileops.add_dest_dir(self.settings, dest)
        self._library_moved(src, out)
        self.loader.invalidate(src)
        if self._pin and self._pin[0] == src:
            self._pin = (out, self._pin[1])
        if src in self._all_files:
            self._all_files.remove(src)
        self.session.dirty = False
        if self.files and 0 <= self.index < len(self.files) and self.files[self.index] == src:
            del self.files[self.index]
            self.filmstrip.remove(self.index)
        folder_name = os.path.basename(dest.rstrip("\\/")) or dest
        self.statusBar().showMessage(
            tr("이동됨: {folder}/{name}").format(folder=folder_name, name=os.path.basename(out)), 3000)
        if not self.files:
            self._show_empty(tr("폴더에 남은 이미지가 없습니다"))
        else:
            self._load_index(min(self.index, len(self.files) - 1))
        return True

    def _library_moved(self, old: str, new: str) -> None:
        """사진첩 색인과 직접 지정한 위치가 옮긴 파일을 따라가게 한다. 사진첩을 쓴 적이 없으면 아무것도 하지 않는다."""
        if self._library is not None or os.path.isfile(os.path.join(ratings.default_data_dir(), "library.db")):
            self.library.moved([(old, os.path.normpath(new))])

    def _ask_rename(self, current_name: str) -> tuple[str, bool]:
        dlg = QDialog(self)
        dlg.setWindowTitle(tr("이름 변경"))
        dlg.resize(380, 110)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(tr("새 파일 이름:")))
        edit = QLineEdit(current_name)
        stem, _ext = os.path.splitext(current_name)
        edit.setSelection(0, len(stem) if stem else len(current_name))
        lay.addWidget(edit)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        edit.setFocus()
        ok = dlg.exec() == QDialog.Accepted
        return edit.text(), ok

    def rename_current(self, new_name: str | None = None) -> bool:
        if not self.session or not self.session.path or not os.path.isfile(self.session.path):
            return False
        src = self.session.path
        if new_name is None:
            new_name, ok = self._ask_rename(os.path.basename(src))
            if not ok:
                return False
        dst, err = fileops.validate_rename(src, new_name)
        if dst is None:
            QMessageBox.warning(self, APP, tr("이름을 변경하지 못했습니다:\n{err}").format(err=err))
            return False
        if dst == src:
            return False
        self._ignore_fs_until = time.monotonic() + SELF_SAVE_IGNORE_S
        self._watch_file("")
        was_anim = self.canvas.is_animated()
        self.canvas.stop_movie()
        try:
            when_free(os.rename, src, dst)
        except OSError as e:
            if was_anim:
                self.canvas.set_movie(src)
            self._watch_file(src)
            QMessageBox.warning(self, APP, tr("이름을 변경하지 못했습니다:\n{err}").format(err=e))
            return False
        if was_anim and os.path.splitext(dst)[1].lower() in ANIMATED_EXTS:
            self.canvas.set_movie(dst)
        self.marks.move(src, dst)
        self._library_moved(src, dst)
        self.loader.invalidate(src)
        if self._pin and self._pin[0] == src:
            self._pin = (dst, self._pin[1])
        self.session.path = dst
        self._loaded_mtime = self._mtime(dst)
        def renamed(paths: list[str]) -> list[str]:
            out = [dst if p == src else p for p in paths]
            # 사진첩에서 연 목록은 날짜순 등이므로 순서를 그대로 둔다
            return out if self._collection else sorted(out, key=lambda p: natural_key(os.path.basename(p)))

        self._all_files = renamed(self._all_files)
        new_files = renamed(self.files)
        self.index = new_files.index(dst) if dst in new_files else self.index
        self.files = new_files
        self.filmstrip.set_marks(self.marks.get_many(self._all_files))
        self.filmstrip.set_current(self.index)
        self._watch_file(dst)
        self._update_title()
        self._update_status()
        self._refresh_info()
        self._update_compare()
        self.statusBar().showMessage(tr("이름 변경됨: {name}").format(name=os.path.basename(dst)), 3000)
        return True

    def set_wallpaper(self, style: str = "fill") -> bool:
        self.flush_texts()
        if not self.session:
            return False
        ok, res = wallpaper.apply_wallpaper(self.session.image, style=style)
        if not ok:
            QMessageBox.warning(self, APP, tr("바탕화면 배경을 설정하지 못했습니다:\n{err}").format(err=res))
            return False
        label = tr(wallpaper.WALLPAPER_MAP.get(style, wallpaper.WALLPAPER_MAP["fill"])[0])
        self.statusBar().showMessage(tr("바탕화면 배경으로 설정했습니다 ({style})").format(style=label), 3000)
        return True

    def show_exif_info(self) -> None:
        if not self.session:
            return
        if not self.isFullScreen():
            if not self.a_info.isChecked():
                self.a_info.setChecked(True)
                self.toggle_info()
            else:
                self._refresh_info()
            self.info_panel.show()
            self.info_panel.raise_()
            return
        s = self.session
        hist = tone.histogram(s.image)
        clip = tone.clipping(hist)
        if not s.path:
            dlg = ExifDialog(
                None, hist, clip,
                empty_text=tr("클립보드 이미지  {w} × {h}").format(w=s.image.width(), h=s.image.height()),
                parent=self,
            )
        else:
            info, _on_map = self._photo_info(s.path, s.image.width(), s.image.height())
            note = tr("● 저장되지 않은 변경이 있습니다 (해상도는 편집 후 기준)") if s.dirty else ""
            dlg = ExifDialog(info, hist, clip, note=note, parent=self)
        dlg.exec()

    def _delete_text_at(self, idx: int) -> None:
        if 0 <= idx < len(self.canvas.text_items):
            del self.canvas.text_items[idx]
            self.canvas.text_sel = -1
            self.canvas.update()
            self._on_texts_changed()

    def _build_dest_menu(self, parent: QMenu, title: str, move: bool, enabled: bool) -> QMenu:
        sub = QMenu(title, parent)
        sub.menuAction().setEnabled(enabled)
        if not enabled:
            return sub
        fn = self.move_file_to if move else self.copy_file_to
        sub.addAction(tr("폴더 선택…"), lambda: fn())
        dirs = fileops.load_dest_dirs(self.settings)
        if dirs:
            sub.addSeparator()
            for d in dirs:
                name = os.path.basename(d.rstrip("\\/")) or d
                parent_dir = os.path.dirname(d)
                label = f"{name}    —  {parent_dir}" if parent_dir else name
                act = sub.addAction(label)
                act.setEnabled(os.path.isdir(d))
                act.triggered.connect(lambda _=False, path=d, f=fn: f(path))
            sub.addSeparator()
            sub.addAction(tr("목록 지우기"), lambda: fileops.clear_dest_dirs(self.settings))
        return sub

    def build_canvas_menu(self, canvas: ImageCanvas, pos: QPoint | None = None) -> QMenu:
        menu = QMenu(self)
        if not self.session:
            for a in (self.a_open, self.a_open_dir, self.a_paste, None, self.a_toolbar):
                menu.addSeparator() if a is None else menu.addAction(a)
            return menu

        if canvas.crop_mode():
            menu.addAction(self.a_crop_ok)
            menu.addAction(self.a_crop_cancel)
            menu.addSeparator()
        elif canvas.tool():
            if canvas.tool() == "text" and pos is not None:
                hit = canvas.text_at(canvas.to_image(QPointF(pos)))
                if hit >= 0:
                    canvas.text_sel = hit
                    canvas.update()
                    self._on_texts_changed()
                    menu.addAction(tr("텍스트 수정"), lambda i=hit: self._edit_text(i))
                    menu.addAction(tr("선택 글상자 삭제"), lambda i=hit: self._delete_text_at(i))
            menu.addAction(self.a_tool_done)
            menu.addSeparator()

        has_file = bool(self.session.path and os.path.isfile(self.session.path))
        menu.addAction(self.a_copy)
        menu.addMenu(self._build_dest_menu(menu, tr("다른 폴더로 복사"), move=False, enabled=has_file))
        menu.addMenu(self._build_dest_menu(menu, tr("다른 폴더로 이동"), move=True, enabled=has_file))
        menu.addAction(self.a_rename)
        del_act = menu.addAction(tr("휴지통으로 삭제"), lambda: self.delete_current(file_only=True))
        del_act.setEnabled(has_file)
        menu.addSeparator()

        wp_menu = menu.addMenu(tr("바탕화면 배경으로 설정"))
        wp_menu.addActions(list(self.wallpaper_actions.values()))
        menu.addAction(self.a_exif_info)
        menu.addAction(self.a_reveal)
        menu.addAction(self.a_copy_path)
        menu.addSeparator()

        menu.addAction(self.a_rot_r)
        menu.addAction(self.a_rot_l)
        edit_menu = menu.addMenu(tr("편집"))
        for a in (self.a_auto, self.a_crop, self.a_resize, self.a_adjust, self.a_tone, None,
                  self.a_mosaic, self.a_arrow, self.a_text, None, self.a_save, self.a_save_as):
            edit_menu.addSeparator() if a is None else edit_menu.addAction(a)
        pick_menu = menu.addMenu(tr("고르기"))
        pick_menu.menuAction().setEnabled(has_file)
        for a in (*self.rating_actions[1:], self.rating_actions[0], None,
                  *self.label_actions[1:], self.label_actions[0]):
            pick_menu.addSeparator() if a is None else pick_menu.addAction(a)
        menu.addSeparator()

        for a in (self.a_fit, self.a_100, self.a_full, self.a_toolbar):
            menu.addAction(a)
        return menu

    def _show_canvas_menu(self, canvas: ImageCanvas, pos: QPoint) -> None:
        menu = self.build_canvas_menu(canvas, pos)
        menu.exec(canvas.mapToGlobal(pos))

    # ================================================================ 보기
    def toggle_fullscreen(self) -> None:
        if self.canvas.crop_mode():  # Enter = 자르기 적용
            self.canvas.commit_crop()
            return
        full = not self.isFullScreen()
        self.menuBar().setVisible(not full)
        self.nav.setVisible(not full)
        self.toolbar.setVisible(not full and self.a_toolbar.isChecked())
        self.filmstrip.setVisible(not full and self.a_strip.isChecked())
        if full:
            self.crop_toolbar.hide()
            self.tool_toolbar.hide()
            self.compare_toolbar.hide()
        elif self.compare_mode:
            self.compare_toolbar.show()
        self.statusBar().setVisible(not full)
        self.showFullScreen() if full else self.showNormal()
        if self.a_info.isChecked():   # 정보: 일반=패널, 전체화면=오버레이
            self.toggle_info()

    def escape(self) -> None:
        if self.canvas.tool() == "text" and self.canvas.text_sel >= 0:   # 먼저 선택만 해제
            self.canvas.text_sel = -1
            self.canvas.update()
        elif self.canvas.tool():
            self.canvas.set_tool("")
        elif self.canvas.crop_mode():
            self.canvas.set_crop_mode(False)
        elif self.compare_mode:
            self.toggle_compare("")
        elif self.slideshow.isActive():
            self.toggle_slideshow()
        elif self.isFullScreen():
            self.toggle_fullscreen()
        elif self._back:
            self.show_page(self._back)

    # ---------------------------------------------------------------- 화면 전환 · 사진첩 · 지도 · 통계 (v1.4)
    @property
    def library(self):
        if self._library is None:
            from .library import Library
            try:
                self._library = Library(parent=self)
            except Exception:  # noqa: BLE001 - 데이터 폴더를 못 쓰면 이번 실행만 임시 폴더에
                import tempfile
                self._library = Library(tempfile.mkdtemp(prefix="picswift-"), self)
            self._library.changed.connect(self._update_page_status)
            QTimer.singleShot(300, lambda: self._library is not None and self._library.scan())
        return self._library

    @property
    def thumbs(self):
        if self._thumbs is None:
            from .thumbs import Thumbs
            self._thumbs = Thumbs(self)
        return self._thumbs

    def _page_widget(self, name: str) -> QWidget:
        w = self._pages.get(name)
        if w is not None:
            return w
        if name == "library":
            from .librarypage import LibraryPage
            w = LibraryPage(self.library, self.thumbs, self.marks, self.settings)
            w.openRequested.connect(self.open_collection)
            w.actionRequested.connect(self._library_action)
            w.addFolderRequested.connect(self.add_library_folder)
            w.selectionChanged.connect(self._on_library_selection)
        elif name == "map":
            from .mappage import MapPage
            w = MapPage(self.library, self.thumbs, self.settings)
            w.openRequested.connect(self.open_collection)
            w.showInLibrary.connect(self._show_group)
        else:
            from .statspage import StatsPage
            w = StatsPage(self.library, self.marks, self.settings)
            w.showInLibrary.connect(self._show_group)
        self._pages[name] = w
        self.stack.addWidget(w)
        return w

    def show_page(self, name: str) -> None:
        if name != "viewer":
            if self.slideshow.isActive():
                self.toggle_slideshow()
            if self.isFullScreen():
                self.toggle_fullscreen()
            if self.canvas.crop_mode():
                self.canvas.set_crop_mode(False)
            if self.canvas.tool():
                self.canvas.set_tool("")
            if self.compare_mode:
                self.toggle_compare("")
            self._back = ""
        w = self._page_widget(name)
        old, self.page = self.page, name
        if name == "viewer" and old != "viewer":
            self._back = old
        self.page_actions[name].setChecked(True)
        self.stack.setCurrentWidget(w)
        viewer = name == "viewer"
        self.toolbar.setVisible(viewer and self.a_toolbar.isChecked() and not self.isFullScreen())
        self.nav_tools.setVisible(viewer)
        for x in (self.zoom_check, self.st_mark, self.filter_box):
            x.setVisible(viewer)
        if not self.isFullScreen():
            self.info_panel.setVisible(self.a_info.isChecked() and name in ("viewer", "library"))
        if name in ("library", "map", "stats") and self.library.last_scan \
                and time.monotonic() - self.library.last_scan > RESCAN_S:
            self.library.scan()
        if viewer:
            self.canvas.setFocus()
            self._update_title()
            self._update_status()
        else:
            if name == "library":
                w.grid.setFocus()
            self._update_page_status()
        self._refresh_info()
        self._update_actions()

    def _update_page_status(self) -> None:
        """사진첩·지도·통계 화면의 상태 표시줄."""
        if self.page == "viewer":
            return
        lib = self.library
        self.st_right.setText(self._pages["library"].summary() if self.page == "library" else
                              tr("전체 {n}장").format(n=f"{len(lib.photos()):,}") if lib.roots else "")
        p = self._pages["library"].current_photo() if self.page == "library" else None
        self.st_left.setText(os.path.normpath(p.path) + (f"   📍 {p.place.label()}" if p.place.country else "") if p else "")

    def _on_library_selection(self) -> None:
        if self.page == "library":
            self._update_page_status()
            self._update_actions()
            self._refresh_info()

    def _selected_paths(self) -> list[str]:
        """사진첩에서 고른 사진. 보기 화면이면 지금 사진."""
        if self.page == "library":
            return [p.path for p in self._pages["library"].grid.selected_photos()]
        p = self._current_path()
        return [p] if p else []

    def open_collection(self, paths: list[str], i: int) -> None:
        """사진첩·지도에서 고른 목록을 보기 화면에서 연다 (여러 폴더의 사진이 섞일 수 있음)."""
        if not paths or not self._confirm_discard():
            return
        self._reset_filter()
        self._collection = True
        old = self.watcher.directories()
        if old:
            self.watcher.removePaths(old)
        self.session = None
        self.index = i
        self._set_listing(paths)
        self.show_page("viewer")
        self._load_index(i)

    def _show_group(self, kind: str, value, title: str) -> None:
        self.show_page("library")
        self._pages["library"].show_group(kind, value, title or None)

    def find_photos(self) -> None:
        self.show_page("library")
        self._pages["library"].focus_search()

    def add_library_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, tr("사진첩에 넣을 폴더"), self._last_dir())
        if path:
            self._add_root(path)

    def _add_root(self, path: str) -> None:
        self.show_page("library")
        if self.library.add_root(path):
            self._pages["library"].show_group("all", None)
        else:
            self.statusBar().showMessage(tr("이미 사진첩에 있는 폴더입니다"), 3000)

    def _show_tools(self) -> None:
        """[편집]을 눌러 들어왔으면 편집 도구를 바로 보여 준다."""
        if self.page == "viewer" and not self.a_toolbar.isChecked():
            self.a_toolbar.setChecked(True)      # 이번만 표시: 사용자의 보이기/숨기기 설정은 저장하지 않는다
            self.toolbar.setVisible(not self.isFullScreen())

    def _library_action(self, key: str) -> None:
        if key.startswith("rate"):
            self.set_rating(int(key[4:]))
        elif key == "edit":
            self._pages["library"].open_selected()
            self._show_tools()
        elif key in ("copy", "move"):
            self._send_selected(key == "move")
        elif key == "clear_location":
            self.library.set_location(self._selected_paths(), None)
        else:
            {"location": self.location_dialog, "map": self.show_on_map, "collage": self.collage_dialog,
             "batch": self.batch_dialog, "reveal": self.reveal, "delete": self.delete_current}[key]()

    def _send_selected(self, move: bool) -> None:
        paths = self._selected_paths()
        dest = QFileDialog.getExistingDirectory(self, tr("이동할 폴더") if move else tr("복사할 폴더"), self._last_dir())
        if not paths or not dest:
            return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = ratings.collect(paths, dest, move, self.marks)
        except OSError as e:
            QMessageBox.warning(self, APP, tr("폴더를 만들 수 없습니다:\n{err}").format(err=e))
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self._after_transfer(res.done, move)
        msg = (tr("{n}장을 이동했습니다.") if move else tr("{n}장을 복사했습니다.")).format(n=len(res.done))
        if res.failed:
            QMessageBox.warning(self, APP, msg + "\n\n" + tr("실패 {n}장:").format(n=len(res.failed)) + "\n" +
                                "\n".join(f"{os.path.basename(p)} — {e}" for p, e in res.failed[:10]))
        else:
            self.statusBar().showMessage(msg, 3000)

    def _after_transfer(self, pairs: list[tuple[str, str]], move: bool) -> None:
        pairs = [(a, os.path.normpath(b)) for a, b in pairs]
        if move:
            self.library.moved(pairs)
            self._drop_from_viewer()
        elif self._library is not None:
            for _, new in pairs:
                self._library.refresh_file(new)

    def _drop_from_viewer(self) -> None:
        """사진첩에서 지우거나 옮긴 사진을 보기 화면의 목록에서도 뺀다."""
        if self._collection:
            self._on_folder_changed()

    def location_dialog(self) -> None:
        photos = [p for p in map(self.library.get, self._selected_paths()) if p is not None]
        if not photos:
            self.statusBar().showMessage(tr("사진첩에 등록한 폴더의 사진만 위치를 지정할 수 있습니다"), 4000)
            return
        from .mappage import LocationDialog
        dlg = LocationDialog(photos, self.settings, self)
        if dlg.exec() and dlg.spot():
            self.library.set_location([p.path for p in photos], dlg.spot())
            self.statusBar().showMessage(tr("{n}장의 위치를 지정했습니다").format(n=len(photos)), 3000)
            self._refresh_info()

    def show_on_map(self) -> None:
        path = next((p for p in self._selected_paths() if (x := self.library.get(p)) and x.located), "")
        if not path:
            self.statusBar().showMessage(tr("이 사진에는 위치가 없거나, 사진첩에 등록하지 않은 폴더의 사진입니다"), 4000)
            return
        self.show_page("map")
        self._pages["map"].show_photo(path)

    def collage_dialog(self) -> None:
        photos = self._pages["library"].grid.selected_photos() if self.page == "library" else []
        if not 2 <= len(photos) <= 12:
            return
        from .collage import CollageDialog
        dlg = CollageDialog(photos, self.settings, self)
        if dlg.exec() and dlg.result_ is not None:
            self._open_new_image(dlg.result_)
            self._show_tools()
            self.statusBar().showMessage(tr("콜라주를 만들었습니다. 저장(Ctrl+S)하면 파일이 생깁니다."), 5000)

    def toggle_slideshow(self) -> None:
        if self.slideshow.isActive():
            self.slideshow.stop()
            self.a_slide.setChecked(False)
            if self.isFullScreen():
                self.toggle_fullscreen()
        elif len(self.files) > 1:
            self.a_slide.setChecked(True)
            if not self.isFullScreen():
                self.toggle_fullscreen()
            self.slideshow.start()
        else:
            self.a_slide.setChecked(False)

    # ---------------------------------------------------------------- 고르기: 별점 · 라벨 · 필터 (v1.3)
    def _open_mark_store(self) -> ratings.MarkStore:
        try:
            return ratings.MarkStore()
        except Exception:  # noqa: BLE001 - 데이터 폴더를 못 쓰면 이번 실행만 임시 폴더에
            import tempfile
            return ratings.MarkStore(tempfile.mkdtemp(prefix="picswift-"))

    def _filtered(self, files: list[str]) -> list[str]:
        if self.filter == "all":
            return list(files)
        marks = self.marks.get_many(files)
        return [p for p in files if ratings.matches(marks[p], self.filter)]

    def _set_listing(self, all_files: list[str]) -> None:
        """폴더 전체 목록을 받아 필터를 적용해 화면 목록으로."""
        self._all_files = list(all_files)
        self.files = self._filtered(all_files)
        self.filmstrip.set_marks(self.marks.get_many(self._all_files))

    def _reset_filter(self) -> None:
        if self.filter != "all":
            self.filter = "all"
            self._sync_filter_ui()

    def _sync_filter_ui(self) -> None:
        self.filter_actions[self.filter].setChecked(True)
        i = self.filter_box.findData(self.filter)
        if i != self.filter_box.currentIndex():
            self.filter_box.blockSignals(True)
            self.filter_box.setCurrentIndex(i)
            self.filter_box.blockSignals(False)
        self.filter_box.setStyleSheet("" if self.filter == "all" else
                                      f"QComboBox{{color:{theme.colors()['accent']};font-weight:600;}}")

    def set_filter(self, flt: str) -> None:
        if flt not in ratings.FILTERS or (flt == self.filter):
            return
        if not self._confirm_discard():
            self._sync_filter_ui()
            return
        cur = self.files[self.index] if self.files and 0 <= self.index < len(self.files) else None
        self.filter = flt
        self._sync_filter_ui()
        self._refilter(cur)

    def _refilter(self, prefer: str | None) -> None:
        """필터를 다시 적용. prefer 가 남아 있으면 그 사진, 아니면 같은 순번 근처."""
        if not self._all_files:
            return
        old_index = max(self.index, 0)
        self.files = self._filtered(self._all_files)
        if not self.files:
            self._show_empty(tr("필터 조건에 맞는 사진이 없습니다") + "\n\n" + tr("필터: {name}").format(
                name=ratings.filter_name(self.filter)))
            return
        if prefer in self.files:
            self.index = self.files.index(prefer)
            self.filmstrip.set_current(self.index)
            self._update_status()
            if not self.session:
                self._load_index(self.index)
            return
        self._load_index(min(old_index, len(self.files) - 1))

    def _current_path(self) -> str:
        return self.session.path if self.session and self.session.path else ""

    def current_mark(self) -> Mark:
        p = self._current_path()
        return self.marks.get(p) if p else EMPTY

    def _mark_selected(self, fn, message: str) -> None:
        """사진첩: 고른 사진 모두에 별점·라벨."""
        paths = self._selected_paths()
        for p in paths:
            fn(p)
        for p in paths:
            self.filmstrip.set_mark(p, self.marks.get(p))
        self._pages["library"].marks_changed(paths)
        self._refresh_info()
        self.statusBar().showMessage(message, 1200)

    def set_rating(self, n: int) -> None:
        if self.page == "library":
            self._mark_selected(lambda p: self.marks.set_rating(p, n),
                                tr("별점 {n}").format(n=n) if n else tr("별점 지움"))
            return
        p = self._current_path()
        if not p:
            return
        self._after_mark(p, self.marks.set_rating(p, n))
        self.statusBar().showMessage(tr("별점 {n}").format(n=n) if n else tr("별점 지움"), 1200)

    def set_label(self, key: str) -> None:
        if self.page == "library":
            paths = self._selected_paths()
            if key and paths and all(self.marks.get(p).label == key for p in paths):
                key = ""                              # 모두 같은 라벨이면 해제
            self._mark_selected(lambda p: self.marks.get(p).label != key and self.marks.set_label(p, key),
                                tr("라벨: {name}").format(name=tr(ratings.LABEL_NAME[key])) if key else tr("라벨 지움"))
            return
        p = self._current_path()
        if not p:
            return
        m = self.marks.set_label(p, key)
        self._after_mark(p, m)
        self.statusBar().showMessage(tr("라벨: {name}").format(name=tr(ratings.LABEL_NAME[m.label]))
                                     if m.label else tr("라벨 지움"), 1200)

    def _after_mark(self, path: str, mark: Mark) -> None:
        self.filmstrip.set_mark(path, mark)
        if "library" in self._pages:
            self._pages["library"].marks_changed([path])
        self._update_status()
        self._refresh_info()
        self._update_compare()
        if not ratings.matches(mark, self.filter):
            # 필터에서 빠진 사진: 같은 순번의 다음 사진으로 (고르기 흐름)
            QTimer.singleShot(150, lambda: self._refilter(None))

    def collect_dialog(self) -> None:
        files = [p.path for p in self._pages["library"].grid.photos] if self.page == "library" else \
            self._all_files or self.files
        if not files:
            self.statusBar().showMessage(tr("먼저 폴더를 여세요"), 2000)
            return
        from .collectdialog import CollectDialog
        dlg = CollectDialog(list(files), self.marks, self.settings, self)
        done = dlg.result_.done if dlg.exec() and dlg.result_ else []
        if done:
            self._after_transfer(done, dlg.move_btn.isChecked())
        if done and dlg.move_btn.isChecked():
            self._on_folder_changed()       # 이동했으면 목록 즉시 갱신 (감시 알림을 기다리지 않음)

    # ---------------------------------------------------------------- 비교 보기 (v1.3)
    def _compare_button(self) -> None:
        if self.compare_mode:
            self.toggle_compare("")
        else:
            self.toggle_compare("before" if self.session and self.session.dirty else "pin")

    def toggle_compare(self, mode: str) -> None:
        self.flush_texts()
        if mode and (not self.session or mode == self.compare_mode):
            mode = ""
        if mode == "pin":
            self._pin = (self.session.path, self.session.image)
        self.compare_mode = mode
        self.a_compare_before.setChecked(mode == "before")
        self.a_compare_pin.setChecked(mode == "pin")
        self.compare_canvas.setVisible(bool(mode))
        self.compare_toolbar.setVisible(bool(mode) and not self.isFullScreen())
        self.a_compare_swap.setEnabled(mode == "pin")
        if not mode:
            self._pin = None
            self.compare_canvas.clear()
            self.canvas.caption = ""
            self.canvas.caption_color = None
            self.canvas.update()
            return
        self.compare_label.setText("  " + (tr("편집 전후 비교") if mode == "before" else
                                           tr("두 사진 비교 — ←/→ 로 오른쪽 사진을 넘기세요")) + "  ")
        self.compare_canvas.set_image(self._compare_left_image())
        QTimer.singleShot(0, self._after_compare_layout)
        self._update_compare()

    def _after_compare_layout(self) -> None:
        """나란히 놓여 캔버스 폭이 바뀐 뒤 맞춤 → 왼쪽을 오른쪽 보기에 맞춘다."""
        if self.canvas._fit:
            self.canvas.fit()
        self._sync_view(self.canvas, self.compare_canvas, force=True)

    def _compare_left_image(self) -> QImage:
        if self.compare_mode == "before" and self.session:
            return self.session.original
        if self.compare_mode == "pin" and self._pin:
            return self._pin[1]
        return QImage()

    def _caption(self, path: str) -> tuple[str, QColor | None]:
        m = self.marks.get(path) if path else EMPTY
        name = os.path.basename(path) if path else tr("클립보드 이미지")
        text = name + (f"   {'★' * m.rating}" if m.rating else "")
        return text, (QColor(LABEL_COLOR[m.label]) if m.label else None)

    def _update_compare(self) -> None:
        if not self.compare_mode:
            return
        if not self.session:
            self.canvas.caption = ""
            return
        if self.compare_mode == "before":
            left = self.session.original
            if left.cacheKey() != self.compare_canvas.image().cacheKey():
                self.compare_canvas.set_image(left)
                self._sync_view(self.canvas, self.compare_canvas, force=True)
            self.compare_canvas.caption = tr("원본")
            self.canvas.caption = tr("편집 후") if self.session.dirty else tr("편집 후 (아직 변경 없음)")
            self.compare_canvas.caption_color = self.canvas.caption_color = None
        else:
            path = self._pin[0] if self._pin else ""
            self.compare_canvas.caption, self.compare_canvas.caption_color = self._caption(path)
            self.canvas.caption, self.canvas.caption_color = self._caption(self.session.path)
            self._sync_view(self.canvas, self.compare_canvas, force=True)
        self.compare_canvas.update()
        self.canvas.update()

    def swap_compare(self) -> None:
        """두 사진 비교: 왼쪽(고정)과 오른쪽(현재)을 맞바꾼다."""
        self.flush_texts()
        if self.compare_mode != "pin" or not self._pin or not self.session:
            return
        old_path, _old_img = self._pin
        if old_path not in self.files:
            self.statusBar().showMessage(tr("고정한 사진이 현재 목록에 없습니다"), 2000)
            return
        new_pin = (self.session.path, self.session.image)
        if not self._confirm_discard():
            return
        self._pin = new_pin
        self.compare_canvas.set_image(new_pin[1])
        i = self.files.index(old_path)
        self._direction = 1 if i >= self.index else -1
        self._load_index(i)

    def _on_sync_toggled(self) -> None:
        self._save_flag("compare_sync", self.a_compare_sync)
        if self.a_compare_sync.isChecked():
            self._sync_view(self.canvas, self.compare_canvas, force=True)

    def _sync_view(self, src: ImageCanvas, dst: ImageCanvas, force: bool = False) -> None:
        if self._syncing or not self.compare_mode or not (force or self.a_compare_sync.isChecked()):
            return
        self._syncing = True
        try:
            dst.set_view_state(src.view_state())
        finally:
            self._syncing = False

    # ---------------------------------------------------------------- 색: 레벨 · 커브 (v1.3)
    def tone_dialog(self) -> None:
        self.flush_texts()
        if not self.session:
            return
        from .tonedialog import ToneDialog
        dlg = ToneDialog(self.session.image, self)
        dlg.resize(980, 640)
        if dlg.exec() and not dlg.is_identity():
            luts = dlg.luts()
            self._edit(lambda im: tone.apply_luts(im, **luts), keep_view=True)

    # ---------------------------------------------------------------- 테마 · 언어 (v1.3)
    def set_theme(self, name: str) -> None:
        self.settings.setValue("theme", name)
        app = QApplication.instance()
        if app is not None:
            theme.apply(app, name)
        self.apply_theme()

    def apply_theme(self) -> None:
        self.filmstrip.apply_theme()
        self.info_panel.apply_theme()
        self._style_nav()
        for name, w in self._pages.items():
            if name != "viewer":
                w.apply_theme()
        self._sync_filter_ui()
        self._update_color_btn()
        self.canvas.update()
        self.compare_canvas.update()

    def set_language(self, lang: str) -> None:
        old = str(self.settings.value("language", "auto"))
        self.settings.setValue("language", lang)
        if i18n.resolve(lang) == i18n.language() or lang == old:
            return
        # 바뀐 언어로 안내 (새 언어 기준 문구)
        ko = i18n.resolve(lang) == "ko"
        text = tr("언어를 바꾸려면 다시 시작해야 합니다.\n지금 다시 시작할까요?") if ko else \
            "PicSwift needs to restart to change the language.\nRestart now?"
        if QMessageBox.question(self, APP, text, QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.Yes) == QMessageBox.Yes:
            self.restart()

    def restart(self) -> None:
        if not self._confirm_discard():
            return
        import sys
        from PySide6.QtCore import QProcess
        args = [a for a in sys.argv[1:] if a.startswith("-") and a != "--new-window"]
        target = self._current_path() or (os.path.dirname(self.files[0]) if self.files else "")
        script = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ""
        if getattr(sys, "frozen", False):
            pargs = []
        elif script.endswith((".py", ".pyw")) and os.path.basename(script) != "__main__.py":
            pargs = (["-I"] if sys.flags.isolated else []) + [script]
        else:
            pargs = ["-m", "picswift"]
        prog = sys.executable
        if self.session:
            self.session.dirty = False
        QProcess.startDetached(prog, pargs + args + ["--new-window"] + ([target] if target else []))
        self.close()
        QApplication.instance().quit()

    # ---------------------------------------------------------------- 최근 항목
    def _build_recent_menu(self) -> None:
        m = self.recent_menu
        m.clear()
        items = recent.load(self.settings)
        if not items:
            m.addAction(tr("(비어 있음)")).setEnabled(False)
            return
        for i, p in enumerate(items):
            kind = "📁" if os.path.isdir(p) else "🖼"
            name = os.path.basename(p.rstrip("\\/")) or p
            act = m.addAction(f"&{(i + 1) % 10}  {kind} {name}    —  {os.path.dirname(p)}")
            act.setEnabled(os.path.exists(p))   # 지워졌거나 연결 안 된 드라이브는 회색
            act.triggered.connect(lambda _=False, path=p: self.open_path(path))
        m.addSeparator()
        m.addAction(tr("목록 지우기"), lambda: recent.clear(self.settings))

    # ---------------------------------------------------------------- 폴더 자동 갱신
    def _watch_folder(self, folder: str) -> None:
        old = self.watcher.directories()
        if old:
            self.watcher.removePaths(old)
        if os.path.isdir(folder):
            self.watcher.addPath(folder)

    def _watch_file(self, path: str) -> None:
        old = self.watcher.files()
        if old:
            self.watcher.removePaths(old)
        if os.path.isfile(path):
            self.watcher.addPath(path)   # 덮어쓰기(교체) 후엔 감시가 풀리므로 불러올 때마다 다시 등록

    @staticmethod
    def _mtime(path: str) -> float:
        try:
            return os.path.getmtime(path)
        except OSError:
            return 0.0

    def _on_folder_changed(self) -> None:
        dirs = self.watcher.directories()
        if self._collection:                     # 사진첩 목록: 사라진 파일만 뺀다
            all_new = [p for p in self._all_files if os.path.isfile(p)]
        elif not dirs:
            return
        else:
            all_new = list_images(dirs[0])
        if all_new == self._all_files:
            # 목록은 같아도 현재 파일이 "교체 저장"(다른 프로그램)됐을 수 있다: 파일 감시는 이때 풀린다
            self._on_file_changed()
            return
        self._all_files = all_new
        new = self._filtered(all_new)
        self.filmstrip.set_marks(self.marks.get_many(all_new))
        cur = self.files[self.index] if self.files and 0 <= self.index < len(self.files) else None
        if cur in new:                                  # 추가/삭제된 다른 파일만 반영
            self.files, self.index = new, new.index(cur)
            self.filmstrip.set_current(self.index)
            self._update_status()
            return
        if self.session and self.session.dirty:         # 편집 중인 파일이 밖에서 지워짐 → 화면은 유지
            self.files, self.index = new, min(self.index, len(new) - 1)
            self.statusBar().showMessage(tr("원본 파일이 폴더에서 사라졌습니다. 저장하면 다시 만들어집니다."), 5000)
            return
        if not new:
            self._show_empty(tr("폴더에 남은 이미지가 없습니다") if not all_new else tr("필터 조건에 맞는 사진이 없습니다"))
            return
        self.files = new
        self._load_index(min(max(self.index, 0), len(new) - 1))

    def _on_file_changed(self) -> None:
        if time.monotonic() < self._ignore_fs_until or not self.session or self.session.dirty:
            return
        path = self.session.path
        if not (path and os.path.isfile(path) and self.files and self.files[self.index] == path):
            return
        if self._mtime(path) != self._loaded_mtime:
            self.loader.invalidate(path)
            self.filmstrip.invalidate(path)
            self._load_index(self.index)                # 다른 프로그램이 고친 내용으로 다시 불러오기
            self.statusBar().showMessage(tr("파일이 바뀌어 다시 불러왔습니다"), 2500)

    # ---------------------------------------------------------------- 업데이트: 켤 때 확인 → 묻기 → 내려받기 → 설치 → 재실행
    def _can_self_update(self, info: dict) -> bool:
        from .updater import installed_root
        return bool(installed_root() and info.get("installer_url") and info.get("sums_url"))

    def _on_update_result(self, info: dict, err: str, manual: bool) -> None:
        from .updater import is_newer
        if err or not info.get("version"):
            if manual:
                QMessageBox.information(self, APP, tr("업데이트를 확인할 수 없습니다.\n"
                                                      "인터넷 연결을 확인하거나 잠시 후 다시 시도하세요."))
            return
        latest = info["version"]
        if not is_newer(latest):
            if manual:
                QMessageBox.information(self, APP, tr("최신 버전입니다. (현재 {version})").format(version=__version__))
            return
        if self._downloader is not None:
            return
        if not manual:
            if self.settings.value("skipped_version", "") == latest:
                return
            if self.isFullScreen() or QApplication.activeModalWidget() is not None:      # 보던 것을 끊지 않는다
                QTimer.singleShot(UPDATE_BUSY_RETRY_MS, lambda: self._on_update_result(info, err, manual))
                return
        self._ask_update(info, manual)

    def _ask_update(self, info: dict, manual: bool) -> None:
        """설치할지 묻는다. 허용하기 전에는 아무것도 내려받지 않는다."""
        latest, can_install = info["version"], self._can_self_update(info)
        box = QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QMessageBox.Question)
        box.setText(tr("새 버전 <b>{latest}</b> 이 있습니다. (현재 {version})").format(latest=latest, version=__version__))
        if can_install:
            box.setInformativeText(tr("지금 설치할까요? 설치하는 동안 창이 잠시 닫히고, 끝나면 자동으로 다시 실행됩니다."))
        if info.get("notes"):
            box.setDetailedText(info["notes"])
        if can_install:
            yes = box.addButton(tr("설치하고 다시 실행"), QMessageBox.AcceptRole)
        else:                                            # 소스 실행 등: 자동 설치 불가
            yes = box.addButton(tr("다운로드 페이지 열기"), QMessageBox.AcceptRole)
        later = box.addButton(tr("나중에"), QMessageBox.RejectRole)
        skip = box.addButton(tr("이 버전 건너뛰기"), QMessageBox.DestructiveRole) if not manual else None
        box.setDefaultButton(yes)
        box.setEscapeButton(later)
        box.exec()
        clicked = box.clickedButton()
        if clicked is None:
            return
        if clicked is yes and can_install:
            self._start_download(info)
        elif clicked is yes:
            QDesktopServices.openUrl(QUrl(info["url"]))
        elif clicked is skip:
            self.settings.setValue("skipped_version", latest)

    def _start_download(self, info: dict) -> None:
        from .updater import UpdateDownloader
        self._update_cancelled = False
        prog = QProgressDialog(tr("새 버전 {latest} 내려받는 중…").format(latest=info["version"]), tr("취소"), 0, 100, self)
        prog.setWindowTitle(APP)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(0)
        prog.setAutoClose(False)
        prog.setAutoReset(False)
        prog.canceled.connect(self._cancel_download)
        prog.setValue(0)
        self._update_progress = prog
        self._downloader = UpdateDownloader(info, self)
        self._downloader.progress.connect(self._on_download_progress)
        self._downloader.ready.connect(self._on_download_ready)
        self._downloader.start()

    def _cancel_download(self) -> None:
        self._update_cancelled = True
        if self._downloader is not None:
            self._downloader.cancel()

    def _on_download_progress(self, done: int, total: int) -> None:
        if total and self._update_progress is not None and not self._update_cancelled:
            self._update_progress.setValue(min(100, done * 100 // total))

    def _on_download_ready(self, path: str, err: str) -> None:
        if self._downloader is not None:
            self._downloader.wait()
            self._downloader = None
        if self._update_progress is not None:
            self._update_progress.canceled.disconnect(self._cancel_download)   # close() 도 canceled 를 보낸다
            self._update_progress.close()
            self._update_progress = None
        if self._update_cancelled:
            return
        if err or not path:
            QMessageBox.warning(self, APP, tr("업데이트를 내려받지 못했습니다:\n{err}").format(err=err))
            return
        self._install_update(path)

    def _install_update(self, path: str) -> None:
        """저장할 것을 확인한 뒤 설치 프로그램을 띄우고 종료한다. 설치 프로그램이 끝나면 앱을 다시 실행한다."""
        if not self._confirm_discard():                  # 편집 중 [취소] → 이번에는 설치하지 않음
            return
        if self.session:
            self.session.dirty = False
        if not self._launch_update(path):
            return
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _launch_update(self, path: str) -> bool:
        from .updater import launch_installer
        try:
            launch_installer(path)
            return True
        except OSError as e:
            QMessageBox.warning(self, APP, tr("업데이트를 시작하지 못했습니다:\n{err}").format(err=e))
            return False

    def toggle_wheel_zoom(self) -> None:
        on = self.a_wheel_zoom.isChecked()
        self._save_flag("wheel_zoom", self.a_wheel_zoom)
        for c in (self.canvas, self.compare_canvas):
            c.wheel_zoom = on
        self.zoom_check.blockSignals(True)
        self.zoom_check.setChecked(on)
        self.zoom_check.blockSignals(False)
        self.statusBar().showMessage(tr("휠: 확대/축소") if on else tr("휠: 사진 넘기기"), 1500)

    def toggle_toolbar(self) -> None:
        on = self.a_toolbar.isChecked()
        self._save_flag("toolbar", self.a_toolbar)
        self.toolbar.setVisible(on and self.page == "viewer" and not self.isFullScreen())

    # ---------------------------------------------------------------- 주석 도구
    def toggle_tool(self, tool: str) -> None:
        if not self.session:
            return
        self.canvas.set_tool("" if self.canvas.tool() == tool else tool)
        self.canvas.setFocus()

    def _on_tool_changed(self, tool: str) -> None:
        if tool != "text":
            self.flush_texts()
        for a, key in ((self.a_mosaic, "mosaic"), (self.a_arrow, "arrow"), (self.a_text, "text")):
            a.setChecked(tool == key)
        show = {"mosaic": {"style", "strength"}, "arrow": {"color", "size"},
                "text": {"color", "size", "box"}}.get(tool, set())
        for key, acts in self._tool_widgets.items():
            for act in acts:
                act.setVisible(key in show)
        self.tool_label.setText({"mosaic": tr("  모자이크"), "arrow": tr("  화살표"), "text": tr("  텍스트")}.get(tool, ""))
        self.tool_toolbar.setVisible(bool(tool) and not self.isFullScreen())

    def _choose_color(self) -> None:
        c = QColorDialog.getColor(self.tool_color, self, tr("색 선택"))
        if c.isValid():
            self.tool_color = c
            self._update_color_btn()
            self._save_tool_settings()
            self._restyle_text()

    def _update_color_btn(self) -> None:
        self.color_btn.setText("      ")
        self.color_btn.setStyleSheet(f"QToolButton{{background:{self.tool_color.name()};border:1px solid #888;"
                                     "border-radius:3px;min-width:28px;}")

    def _save_tool_settings(self) -> None:
        s = self.settings
        s.setValue("tool/mosaic_style", self.mosaic_style.currentIndex())
        s.setValue("tool/strength", self.strength.currentIndex())
        s.setValue("tool/size", self.size_box.currentIndex())
        s.setValue("tool/text_box", "true" if self.text_box.isChecked() else "false")
        s.setValue("tool/color", self.tool_color.name())

    def _apply_mosaic(self, rect) -> None:
        if not self.session:
            return
        base = edits.default_sizes(self.session.image)
        k = STRENGTHS[self.strength.currentIndex()][1]
        style = self.mosaic_style.currentIndex()
        if style == 0:
            self._edit(edits.pixelate, rect, max(3, round(base["block"] * k)), keep_view=True)
        elif style == 1:
            self._edit(edits.blur_region, rect, max(2.0, base["block"] * 0.8 * k), keep_view=True)
        else:
            self._edit(edits.fill_region, rect, QColor(0, 0, 0), keep_view=True)

    def _apply_arrow(self, a, b) -> None:
        if self.session:
            k = SIZES[self.size_box.currentIndex()][1]
            width = max(1, round(edits.default_sizes(self.session.image)["line"] * k))
            self._edit(edits.draw_arrow, a, b, QColor(self.tool_color), width, keep_view=True)

    def _text_size(self) -> int:
        k = SIZES[self.size_box.currentIndex()][1]
        return max(8, round(edits.default_sizes(self.session.image)["text"] * k))

    def _ask_text(self, title: str, current: str = "") -> tuple[str, bool]:
        return QInputDialog.getMultiLineText(self, title, tr("넣을 글자 (여러 줄 가능):"), current)

    def _apply_text(self, pos) -> None:
        """빈 곳 클릭 → 새 글상자 (사진에 새기기 전까지 이동·수정 가능)."""
        if not self.session:
            return
        text, ok = self._ask_text(tr("텍스트 넣기"))
        if ok and text.strip():
            self.canvas.text_items.append({"pos": QPointF(pos), "text": text, "color": QColor(self.tool_color),
                                           "size": self._text_size(), "box": self.text_box.isChecked()})
            self.canvas.text_sel = len(self.canvas.text_items) - 1
            self.canvas.update()
            self._on_texts_changed()

    def _edit_text(self, i: int) -> None:
        if not 0 <= i < len(self.canvas.text_items):
            return
        item = self.canvas.text_items[i]
        text, ok = self._ask_text(tr("텍스트 수정"), item["text"])
        if not ok:
            return
        if text.strip():
            item["text"] = text
        else:                                           # 글자를 다 지우면 글상자 삭제
            del self.canvas.text_items[i]
            self.canvas.text_sel = -1
        self.canvas.update()
        self._on_texts_changed()

    def _restyle_text(self) -> None:
        i = self.canvas.text_sel
        if self.session and self.canvas.tool() == "text" and 0 <= i < len(self.canvas.text_items):
            item = self.canvas.text_items[i]
            item.update(color=QColor(self.tool_color), size=self._text_size(), box=self.text_box.isChecked())
            self.canvas.update()

    def _on_texts_changed(self) -> None:
        """선택한 글상자의 색·크기·배경을 도구 막대에 보여 준다 + 저장 버튼/제목 갱신."""
        i = self.canvas.text_sel
        if 0 <= i < len(self.canvas.text_items):
            item = self.canvas.text_items[i]
            self.tool_color = QColor(item["color"])
            self._update_color_btn()
            for w in (self.size_box, self.text_box):
                w.blockSignals(True)
            self.text_box.setChecked(item["box"])
            base = edits.default_sizes(self.session.image)["text"] if self.session else 0
            if base:
                k = item["size"] / base
                best = min(range(len(SIZES)), key=lambda n: abs(SIZES[n][1] - k))
                self.size_box.setCurrentIndex(best)
            self.size_box.blockSignals(False)
            self.text_box.blockSignals(False)
        self._update_title()
        self._update_actions()

    def flush_texts(self) -> None:
        """떠 있는 글상자를 사진에 새긴다 (실행취소 1단계). 다른 편집·저장·이동 전에 호출."""
        if not self.canvas.text_items:
            return
        items = self.canvas.take_texts()
        if self.session:
            self._edit(edits.draw_texts, items, keep_view=True)

    def toggle_filmstrip(self) -> None:
        on = self.a_strip.isChecked()
        self.settings.setValue("filmstrip", "true" if on else "false")
        self.filmstrip.setVisible(on and not self.isFullScreen())

    def _on_strip_clicked(self, i: int) -> None:
        self._direction = 1 if i >= self.index else -1
        self.go(i)
        self.canvas.setFocus()

    def _on_crop_mode(self, on: bool) -> None:
        self.crop_toolbar.setVisible(on and not self.isFullScreen())
        if on:
            self._on_ratio_changed(self.ratio_box.currentIndex())

    def _on_ratio_changed(self, idx: int) -> None:
        self.settings.setValue("crop_ratio", idx)
        ratio = CROP_RATIOS[idx][1] if 0 <= idx < len(CROP_RATIOS) else None
        if ratio == "orig":
            img = self.canvas.image()
            ratio = img.width() / img.height() if not img.isNull() and img.height() else None
        self.canvas.set_crop_ratio(ratio)

    def open_from_other_instance(self, path: str) -> None:
        """다른 실행(탐색기에서 더블클릭 등)이 보낸 경로를 이 창에서 연다."""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        if path:
            self.open_path(path)

    def toggle_info(self) -> None:
        """일반 화면: 오른쪽 정보 패널 / 전체 화면: 사진 위 오버레이."""
        on = self.a_info.isChecked()
        self.settings.setValue("info_panel", "true" if on else "false")
        full = self.isFullScreen()
        self.canvas.show_overlay = on and full
        self.info_panel.setVisible(on and not full and self.page in ("viewer", "library"))
        self._refresh_info()
        self._update_status()
        self.canvas.update()

    def _refresh_info(self) -> None:
        if not self.info_panel.isVisible():
            return
        if self.page == "library":
            p = self._pages["library"].current_photo()
            self.info_panel.show_empty(tr("사진을 고르면 정보가 표시됩니다"))
            if p is not None:
                self._show_info(p.path, p.width, p.height, "")
            return
        s = self.session
        if not s:
            self.info_panel.show_empty()
            return
        hist = tone.histogram(s.image)
        self.info_panel.show_histogram(hist, tone.clipping(hist))
        if not s.path:
            self.info_panel.show_empty(tr("클립보드 이미지  {w} × {h}").format(w=s.image.width(), h=s.image.height()))
            return
        self._show_info(s.path, s.image.width(), s.image.height(),
                        tr("● 저장되지 않은 변경이 있습니다 (해상도는 편집 후 기준)") if s.dirty else "")

    def _show_info(self, path: str, width: int, height: int, note: str) -> None:
        info, on_map = self._photo_info(path, width, height)
        self.info_panel.show_info(info, note, on_map=on_map)

    def _photo_info(self, path: str, width: int, height: int) -> tuple[metadata.Info, bool]:
        """정보 패널과 전체화면 정보 창이 함께 쓰는 내용, 앱 지도에 있는 사진인지."""
        from . import geo
        info = metadata.read_info(path, width, height)
        photo = self._library.get(path) if self._library is not None else None
        if photo is not None and photo.manual:               # 직접 지정한 위치 (사진에 든 GPS 보다 우선)
            info.gps = (photo.lat, photo.lon)
            info.sections.append((tr("직접 지정한 위치"), [
                (tr("장소"), photo.place.label() or tr("이름 없는 곳")),
                (tr("위도, 경도"), f"{photo.lat:.5f}, {photo.lon:.5f}")]))
        elif info.gps:
            info.sections[-1][1].insert(0, (tr("장소"), geo.lookup(*info.gps).label() or tr("이름 없는 곳")))
        m = self.marks.get(path)
        info.sections.insert(0, (tr("고르기"), [
            (tr("별점"), ratings.stars_text(m.rating) or tr("없음")),
            (tr("색 라벨"), tr(ratings.LABEL_NAME[m.label]) if m.label else tr("없음"))]))
        return info, photo is not None and photo.located

    def _flag(self, key: str, default: bool) -> bool:
        return str(self.settings.value(key, "true" if default else "false")).lower() == "true"

    def _save_flag(self, key: str, action: QAction) -> None:
        self.settings.setValue(key, "true" if action.isChecked() else "false")

    def about(self) -> None:
        QMessageBox.about(
            self, APP,
            f"<b>{APP} {__version__}</b><br>" + tr("사진첩 · 빠른 뷰어 · 간편 편집기") + "<br><br>"
            f"<a href='https://github.com/{REPO}'>github.com/{REPO}</a><br>"
            + tr("MIT 라이선스로 배포되는 오픈소스입니다.") + "<br>"
            + tr("지명: GeoNames (CC BY 4.0) · 지도: Natural Earth") + "<br><br>"
            + tr("단축키는 각 메뉴에 표시됩니다.<br>"
                 "오픈소스 구성요소(Qt·PySide6 LGPL-3.0, Python, Pillow, pi-heif 등)의 라이선스는<br>"
                 "설치 폴더의 <code>app\\THIRD_PARTY_NOTICES.md</code> 를 참고하세요."))

    # ================================================================ 상태 표시
    def _update_title(self) -> None:
        name = os.path.basename(self.session.path) if self.session and self.session.path else \
            (tr("클립보드 이미지") if self.session else "")
        app = f"{APP} {__version__}"
        self.setWindowTitle(f"{name}[*] — {app}" if name else app)
        self.setWindowModified(bool(self.session and (self.session.dirty or self.canvas.text_items)))

    def _update_status(self) -> None:
        if self.page != "viewer":
            return
        s = self.session
        if not s:
            self.st_left.setText("" if not self.files else self.st_left.text())
            self.st_right.setText("")
            self.st_mark.setText("")
            self.canvas.overlay_lines = []
            return
        img = s.image
        pos = f"{self.index + 1} / {len(self.files)}" if self.files else "—"
        size = human_size(os.path.getsize(s.path)) if s.path and os.path.exists(s.path) else "—"
        zoom = f"{self.canvas.zoom * 100:.0f}%"
        self.st_left.setText(os.path.normpath(s.path) if s.path else tr("클립보드 이미지"))
        self.st_right.setText(f"{pos}  ·  {img.width()}×{img.height()}  ·  {size}  ·  {zoom}")
        m = self.marks.get(s.path) if s.path else EMPTY
        dot = f"<span style='color:{LABEL_COLOR[m.label]}'>●</span> " if m.label else ""
        stars = f"<span style='color:{theme.colors()['star']}'>{'★' * m.rating}</span>" if m.rating else ""
        self.st_mark.setText(dot + stars)
        lines = [os.path.basename(s.path) or tr("클립보드 이미지"), f"{img.width()} × {img.height()} px",
                 tr("파일 크기  {size}").format(size=size), tr("확대  {zoom}").format(zoom=zoom),
                 tr("순서  {pos}").format(pos=pos)]
        if s.path and os.path.exists(s.path):
            lines.append(tr("수정  ") + time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(s.path))))
        if m.rating or m.label:
            lines.append(("★" * m.rating + "  " if m.rating else "") +
                         (tr(ratings.LABEL_NAME[m.label]) if m.label else ""))
        if s.dirty:
            lines.append(tr("● 저장되지 않은 변경"))
        self.canvas.overlay_lines = lines
        self.canvas.update()

    def _update_actions(self) -> None:
        has = self.session is not None
        for a in self.edit_actions:
            a.setEnabled(has)
        can_mark = bool(has and self.session.path)
        for a in self.rating_actions + self.label_actions:
            a.setEnabled(can_mark)
        self.a_compare_before.setEnabled(has)
        self.a_compare_pin.setEnabled(has)
        self.a_compare_btn.setEnabled(has)
        self.a_save.setEnabled(bool(has and (self.session.dirty or self.canvas.text_items)))
        self.a_undo.setEnabled(bool(has and (self.session.can_undo() or self.canvas.text_items)))
        self.a_redo.setEnabled(bool(has and self.session.can_redo()))
        self.a_delete.setEnabled(bool(has and self.session.path))
        self.a_reveal.setEnabled(bool(has and self.session.path))
        self.a_copy_path.setEnabled(bool(has and self.session.path))
        viewer = self.page == "viewer"
        for a in self.nav_actions:
            a.setEnabled(viewer)
        self.a_compare_swap.setEnabled(viewer and self.compare_mode == "pin")
        self.a_collage.setEnabled(False)
        for a in (self.a_location, self.a_show_map):
            a.setEnabled(can_mark)
        self.a_copy_to.setEnabled(can_mark and viewer)
        self.a_move_to.setEnabled(can_mark and viewer)
        self.a_rename.setEnabled(can_mark and viewer)
        self.a_exif_info.setEnabled(has and viewer)
        self.wallpaper_menu.menuAction().setEnabled(has and viewer)
        for a in self.wallpaper_actions.values():
            a.setEnabled(has and viewer)
        if viewer:
            return
        n = len(self._selected_paths()) if self.page == "library" else 0
        for a in (*self.edit_actions, self.a_compare_before, self.a_compare_pin, self.a_compare_btn,
                  self.a_save, self.a_undo, self.a_redo):
            a.setEnabled(False)
        for a in (*self.rating_actions, *self.label_actions, self.a_delete, self.a_reveal, self.a_copy_path,
                  self.a_copy, self.a_location, self.a_show_map):
            a.setEnabled(n > 0)
        self.a_collage.setEnabled(2 <= n <= 12)

    # ================================================================ 안전장치 / 이벤트
    def _confirm_discard(self) -> bool:
        self.flush_texts()
        if not self.session or not self.session.dirty:
            return True
        r = QMessageBox.question(
            self, APP, tr("변경 내용을 저장할까요?"),
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Save)
        if r == QMessageBox.Save:
            return self.save_as() if not self.session.path else self.save()
        if r == QMessageBox.Discard:
            self.session.dirty = False
            return True
        return False

    def closeEvent(self, e) -> None:
        if not self._confirm_discard():
            e.ignore()
            return
        if not self.isFullScreen():
            self.settings.setValue("geometry", self.saveGeometry())
        if self._downloader is not None:                 # 내려받는 중에 닫음 → 중단하고 끝날 때까지 기다린다
            self._cancel_download()
            self._downloader.wait()
        if self._library is not None:
            self._library.close()
            self._library = None
        if self._thumbs is not None:
            self._thumbs.close()
        super().closeEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls() and e.source() is None:    # 사진첩에서 끌어낸 것을 자기 창에 놓는 경우는 제외
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        if self.page == "library":               # 사진첩에 폴더를 끌어다 놓으면 추가
            folders = [u.toLocalFile() for u in e.mimeData().urls() if os.path.isdir(u.toLocalFile())]
            for d in folders:
                self._add_root(d)
            if folders:
                return
        for url in e.mimeData().urls():
            p = url.toLocalFile()
            if p and (os.path.isdir(p) or is_image(p) or os.path.isfile(p)):
                self.open_path(p)
                break
