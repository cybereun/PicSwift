"""MainWindow: 사용자 입력을 받아 Loader/EditSession/Canvas를 조립하는 컨트롤러."""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QByteArray, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QGuiApplication, QImage, QImageWriter, QKeySequence, QPainter
from PySide6.QtWidgets import (QComboBox, QFileDialog, QInputDialog, QLabel, QMainWindow,
                               QMessageBox, QToolBar, QVBoxLayout, QWidget)

from . import __version__, edits
from .canvas import ImageCanvas
from .edits import EditSession
from .filmstrip import Filmstrip
from .loader import ImageLoader
from .utils import (READ_EXTS, WRITE_FORMATS, format_for_path, human_size, is_image,
                    list_images, natural_key, reveal_in_explorer)

APP = "PicSwift"
SLIDESHOW_MS = 3000
# 자르기 비율: (표시 이름, 가로/세로). "원본" 은 현재 이미지 비율로 계산
CROP_RATIOS = [("자유", None), ("원본 비율", "orig"), ("1:1", 1.0), ("4:3", 4 / 3), ("3:4", 3 / 4),
               ("3:2", 3 / 2), ("2:3", 2 / 3), ("16:9", 16 / 9), ("9:16", 9 / 16)]
ANIMATED_EXTS = {".gif", ".webp"}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings(APP, APP)
        self._files: list[str] = []
        self.index = -1
        self.session: EditSession | None = None
        self._direction = 1
        self._load_started = 0.0

        self.canvas = ImageCanvas(self)
        self.filmstrip = Filmstrip(self)
        self.filmstrip.activated.connect(self._on_strip_clicked)
        central = QWidget(self)
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.canvas, 1)
        lay.addWidget(self.filmstrip)
        self.setCentralWidget(central)
        self.setAcceptDrops(True)
        self.loader = ImageLoader(self)
        self.loader.loaded.connect(self._on_loaded)

        self.canvas.zoomChanged.connect(lambda _z: self._update_status())
        self.canvas.cropFinished.connect(lambda r: self._edit(edits.crop, r))
        self.canvas.doubleClicked.connect(self.toggle_fullscreen)
        self.canvas.cropModeChanged.connect(self._on_crop_mode)

        self.slideshow = QTimer(self, interval=SLIDESHOW_MS)
        self.slideshow.timeout.connect(lambda: self.step(1, wrap=True))

        self._build_actions()
        self._build_ui()
        self._restore()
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
        self.a_open = A("열기…", self.open_dialog, ["Ctrl+O"])
        self.a_open_dir = A("폴더 열기…", self.open_folder_dialog, ["Ctrl+Shift+O"])
        self.a_save = A("저장", self.save, ["Ctrl+S"])
        self.a_save_as = A("다른 이름으로 저장…", self.save_as, ["Ctrl+Shift+S"])
        self.a_delete = A("휴지통으로 삭제", self.delete_current, ["Del"])
        self.a_reveal = A("탐색기에서 보기", self.reveal, ["Ctrl+E"])
        self.a_copy_path = A("경로 복사", self.copy_path, ["Ctrl+Shift+C"])
        self.a_copy = A("이미지 복사", self.copy_image, ["Ctrl+C"])
        self.a_paste = A("붙여넣기", self.paste_image, ["Ctrl+V"])
        self.a_quit = A("끝내기", self.close, ["Alt+F4"])

        self.a_next = A("다음 ▶", lambda: self.step(1), ["Right", "Space", "PgDown"])
        self.a_prev = A("◀ 이전", lambda: self.step(-1), ["Left", "Backspace", "PgUp"])
        self.a_first = A("처음", lambda: self.go(0), ["Home"])
        self.a_last = A("마지막", lambda: self.go(len(self.files) - 1), ["End"])
        self.a_slide = A("슬라이드쇼", self.toggle_slideshow, ["F5"])
        self.a_slide.setCheckable(True)

        self.a_fit = A("화면 맞춤", self.canvas.fit, ["0", "F"])
        self.a_100 = A("실제 크기", self.canvas.actual_size, ["1"])
        self.a_zin = A("확대", self.canvas.zoom_in, ["+", "=", "Ctrl+="])
        self.a_zout = A("축소", self.canvas.zoom_out, ["-", "Ctrl+-"])
        self.a_full = A("전체 화면", self.toggle_fullscreen, ["F11", "Return", "Enter"])
        self.a_esc = A("나가기", self.escape, ["Esc"])
        self.a_info = A("정보 표시", self.toggle_info, ["I"])
        self.a_info.setCheckable(True)
        self.a_strip = A("필름스트립", self.toggle_filmstrip, ["T"])
        self.a_strip.setCheckable(True)

        self.a_undo = A("실행 취소", self.undo, ["Ctrl+Z"])
        self.a_redo = A("다시 실행", self.redo, ["Ctrl+Y", "Ctrl+Shift+Z"])
        self.a_rot_r = A("⟳ 오른쪽 회전", lambda: self._edit(edits.rotate, 90), ["R"])
        self.a_rot_l = A("⟲ 왼쪽 회전", lambda: self._edit(edits.rotate, -90), ["L"])
        self.a_flip_h = A("⇆ 좌우 반전", lambda: self._edit(edits.flip, True), ["H"])
        self.a_flip_v = A("⇅ 상하 반전", lambda: self._edit(edits.flip, False), ["V"])
        self.a_crop = A("✂ 자르기", self.toggle_crop, ["C"])
        self.a_crop_ok = A("✔ 적용", self.canvas.commit_crop, tip="자르기 적용 (Enter)")
        self.a_crop_cancel = A("✖ 취소", lambda: self.canvas.set_crop_mode(False), tip="자르기 취소 (Esc)")
        self.a_resize = A("크기 조정…", self.resize_dialog, ["Ctrl+R"])
        self.a_adjust = A("보정…", self.adjust_dialog, ["Ctrl+B"])
        self.a_gray = A("흑백", lambda: self._edit(edits.grayscale, keep_view=True), ["G"])
        self.a_blur = A("흐리게", lambda: self._edit(edits.blur, 2.0, keep_view=True))
        self.a_sharp = A("선명하게", lambda: self._edit(edits.sharpen, keep_view=True))
        self.a_about = A("PicSwift 정보", self.about, ["F1"])

        self.edit_actions = [self.a_rot_r, self.a_rot_l, self.a_flip_h, self.a_flip_v, self.a_crop,
                             self.a_resize, self.a_adjust, self.a_gray, self.a_blur, self.a_sharp,
                             self.a_save_as, self.a_copy, self.a_fit, self.a_100, self.a_zin, self.a_zout]

    def _build_ui(self) -> None:
        mb = self.menuBar()
        groups = {
            "파일(&F)": [self.a_open, self.a_open_dir, None, self.a_save, self.a_save_as, None,
                       self.a_copy, self.a_paste, self.a_copy_path, self.a_reveal, None,
                       self.a_delete, None, self.a_quit],
            "보기(&V)": [self.a_prev, self.a_next, self.a_first, self.a_last, None, self.a_fit,
                       self.a_100, self.a_zin, self.a_zout, None, self.a_full, self.a_slide, self.a_info, self.a_strip],
            "편집(&E)": [self.a_undo, self.a_redo, None, self.a_rot_l, self.a_rot_r, self.a_flip_h,
                       self.a_flip_v, None, self.a_crop, self.a_resize, None, self.a_adjust,
                       self.a_gray, self.a_blur, self.a_sharp],
            "도움말(&H)": [self.a_about],
        }
        for title, acts in groups.items():
            m = mb.addMenu(title)
            for a in acts:
                m.addSeparator() if a is None else m.addAction(a)

        tb = QToolBar("도구", self)
        tb.setObjectName("main_toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        for a in (self.a_open, None, self.a_prev, self.a_next, None, self.a_fit, self.a_100, None,
                  self.a_rot_l, self.a_rot_r, self.a_flip_h, self.a_crop, self.a_adjust, None,
                  self.a_undo, self.a_redo, None, self.a_save, self.a_save_as, self.a_delete):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.addToolBar(tb)
        self.toolbar = tb

        # 자르기 모드에서만 보이는 도구: 비율 선택 + 적용/취소
        ctb = QToolBar("자르기", self)
        ctb.setObjectName("crop_toolbar")
        ctb.setMovable(False)
        ctb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        ctb.addWidget(QLabel("  자르기 비율 "))
        self.ratio_box = QComboBox()
        self.ratio_box.addItems([name for name, _ in CROP_RATIOS])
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

        self.st_left, self.st_right = QLabel(), QLabel()
        self.statusBar().addWidget(self.st_left, 1)
        self.statusBar().addPermanentWidget(self.st_right)

    def _restore(self) -> None:
        geo = self.settings.value("geometry")
        if isinstance(geo, QByteArray) and not geo.isEmpty():
            self.restoreGeometry(geo)
        else:
            self.resize(1200, 800)
        show_strip = str(self.settings.value("filmstrip", "true")).lower() == "true"
        self.a_strip.setChecked(show_strip)
        self.filmstrip.setVisible(show_strip)
        idx = int(self.settings.value("crop_ratio", 0))
        self.ratio_box.setCurrentIndex(idx if 0 <= idx < len(CROP_RATIOS) else 0)
        self._on_ratio_changed(self.ratio_box.currentIndex())

    # ================================================================ 열기 / 탐색
    def open_path(self, path: str) -> None:
        path = os.path.abspath(path)
        if not self._confirm_discard():
            return
        if os.path.isdir(path):
            self.files = list_images(path)
            self.settings.setValue("last_dir", path)
            if not self.files:
                self._show_empty("이 폴더에는 이미지가 없습니다")
                return
            self._load_index(0)
            return
        if not os.path.isfile(path):
            self._show_empty(f"파일을 찾을 수 없습니다:\n{path}")
            return
        self.settings.setValue("last_dir", os.path.dirname(path))
        self.files, self.index = [path], 0
        self._load_index(0)  # 첫 이미지 먼저 표시
        QTimer.singleShot(0, lambda: self._scan_folder(path))  # 그 다음 폴더 스캔

    def _scan_folder(self, current: str) -> None:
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
        self.filmstrip.set_current(self.index)
        self._prefetch()
        self._update_status()

    def open_dialog(self) -> None:
        pattern = " ".join(f"*{e}" for e in sorted(READ_EXTS))
        path, _ = QFileDialog.getOpenFileName(self, "이미지 열기", self._last_dir(),
                                              f"이미지 ({pattern});;모든 파일 (*)")
        if path:
            self.open_path(path)

    def open_folder_dialog(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "폴더 열기", self._last_dir())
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
            self.statusBar().showMessage("마지막 이미지입니다" if delta > 0 else "첫 이미지입니다", 1500)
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
        self.session = None
        self._load_started = time.perf_counter()
        self.st_left.setText(f"불러오는 중… {os.path.basename(self.files[i])}")
        self.loader.request(self.files[i])

    def _on_loaded(self, path: str, img: QImage, err: str) -> None:
        if not self.files or path != self.files[self.index]:
            return
        if img.isNull():
            self.session = None
            self.canvas.clear(f"이미지를 열 수 없습니다\n{os.path.basename(path)}\n\n{err}")
        else:
            self.session = EditSession(path, img)
            self.canvas.set_image(img)
            if os.path.splitext(path)[1].lower() in ANIMATED_EXTS:
                self.canvas.set_movie(path)
        ms = (time.perf_counter() - self._load_started) * 1000
        self.statusBar().showMessage(f"{ms:.0f} ms", 1200)
        self._update_title()
        self._update_status()
        self._update_actions()
        self._prefetch()

    def _prefetch(self) -> None:
        if not self.files:
            return
        d, i, n = self._direction, self.index, len(self.files)
        order = [i + d, i + 2 * d, i - d]
        self.loader.prefetch([self.files[j] for j in order if 0 <= j < n and j != i])

    def _show_empty(self, msg: str) -> None:
        self.files, self.index, self.session = [], -1, None
        self.canvas.clear(msg)
        self._update_title()
        self._update_status()
        self._update_actions()

    # ================================================================ 편집
    def _edit(self, fn, *args, keep_view: bool = False) -> None:
        if not self.session:
            return
        if self.canvas.is_animated():
            self.statusBar().showMessage("애니메이션은 현재 프레임 기준 정지 이미지로 편집됩니다", 3000)
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            img = self.session.apply(fn, *args)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP, f"편집 실패: {e}")
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.canvas.set_image(img, keep_view=keep_view)
        self._after_edit()

    def _after_edit(self) -> None:
        self._update_title()
        self._update_status()
        self._update_actions()

    def undo(self) -> None:
        if self.session and self.session.can_undo():
            self.canvas.set_image(self.session.undo())
            self._after_edit()

    def redo(self) -> None:
        if self.session and self.session.can_redo():
            self.canvas.set_image(self.session.redo())
            self._after_edit()

    def toggle_crop(self) -> None:
        if self.session:
            self.canvas.set_crop_mode(not self.canvas.crop_mode())
            self.canvas.setFocus()

    def resize_dialog(self) -> None:
        if not self.session:
            return
        from .dialogs import ResizeDialog
        dlg = ResizeDialog(self.session.image, self)
        if dlg.exec():
            s = dlg.target_size()
            self._edit(edits.resize, s.width(), s.height())

    def adjust_dialog(self) -> None:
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
        if not self.session:
            return False
        path = self.session.path
        fmt = format_for_path(path) if path else ""
        writable = {bytes(f).decode().upper() for f in QImageWriter.supportedImageFormats()}
        if not path or fmt not in writable or fmt == "GIF":
            # HEIC/AVIF/GIF 등은 원본을 덮지 않고 다른 이름으로 저장으로 유도
            return self.save_as()
        if QMessageBox.question(self, APP, f"원본 파일을 덮어쓸까요?\n{os.path.basename(path)}",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return False
        return self._write(path, fmt)

    def save_as(self) -> bool:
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
        path, chosen = QFileDialog.getSaveFileName(self, "다른 이름으로 저장", f"{base}_편집{ext}",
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
            quality, ok = QInputDialog.getInt(self, "품질", f"{fmt} 품질 (1–100)", q0, 1, 100)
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
        writer = QImageWriter(tmp, fmt.encode())
        writer.setQuality(quality)
        ok = writer.write(img)
        if ok:
            try:
                os.replace(tmp, path)  # 원자적 교체: 저장 중 오류로 원본이 깨지지 않음
            except OSError as e:
                ok, err = False, str(e)
        else:
            err = writer.errorString()
        if not ok:
            if os.path.exists(tmp):
                os.remove(tmp)
            QMessageBox.warning(self, APP, f"저장하지 못했습니다:\n{err}")
            return False
        self.loader.invalidate(path)
        self.filmstrip.invalidate(path)
        self.session.mark_saved(path)
        self.statusBar().showMessage(f"저장됨: {path}", 3000)
        if not self.files or os.path.dirname(path) == os.path.dirname(self.files[0]) or len(self.files) <= 1:
            self._scan_folder(path)
        self._update_title()
        self._update_status()
        return True

    def delete_current(self) -> None:
        if not self.files or not self.session or not self.session.path:
            return
        path = self.files[self.index]
        if QMessageBox.question(self, APP, f"휴지통으로 보낼까요?\n{os.path.basename(path)}",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        from PySide6.QtCore import QFile
        res = QFile.moveToTrash(path)
        ok = res[0] if isinstance(res, tuple) else bool(res)
        if not ok:
            QMessageBox.warning(self, APP, "삭제하지 못했습니다.")
            return
        self.loader.invalidate(path)
        self.session.dirty = False
        del self.files[self.index]
        self.filmstrip.remove(self.index)
        if not self.files:
            self._show_empty("폴더에 남은 이미지가 없습니다")
            return
        self._load_index(min(self.index, len(self.files) - 1))

    def reveal(self) -> None:
        if self.session and self.session.path:
            reveal_in_explorer(self.session.path)

    def copy_path(self) -> None:
        if self.session and self.session.path:
            QGuiApplication.clipboard().setText(os.path.normpath(self.session.path))
            self.statusBar().showMessage("경로를 복사했습니다", 1500)

    def copy_image(self) -> None:
        if self.session:
            QGuiApplication.clipboard().setImage(self.session.image)
            self.statusBar().showMessage("이미지를 클립보드에 복사했습니다", 1500)

    def paste_image(self) -> None:
        img = QGuiApplication.clipboard().image()
        if img.isNull():
            self.statusBar().showMessage("클립보드에 이미지가 없습니다", 1500)
            return
        if not self._confirm_discard():
            return
        self.files, self.index = [], -1
        self.session = EditSession("", img)
        self.session.dirty = True
        self.canvas.set_image(img)
        self._after_edit()

    # ================================================================ 보기
    def toggle_fullscreen(self) -> None:
        if self.canvas.crop_mode():  # Enter = 자르기 적용
            self.canvas.commit_crop()
            return
        full = not self.isFullScreen()
        self.menuBar().setVisible(not full)
        self.toolbar.setVisible(not full)
        self.filmstrip.setVisible(not full and self.a_strip.isChecked())
        if full:
            self.crop_toolbar.hide()
        self.statusBar().setVisible(not full)
        self.showFullScreen() if full else self.showNormal()

    def escape(self) -> None:
        if self.canvas.crop_mode():
            self.canvas.set_crop_mode(False)
        elif self.slideshow.isActive():
            self.toggle_slideshow()
        elif self.isFullScreen():
            self.toggle_fullscreen()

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
        self.canvas.show_overlay = self.a_info.isChecked()
        self._update_status()
        self.canvas.update()

    def about(self) -> None:
        QMessageBox.about(self, APP, f"<b>{APP} {__version__}</b><br>빠른 이미지 뷰어 + 간편 편집기"
                                     "<br><br>F1 도움말 · 단축키는 각 메뉴에 표시됩니다.")

    # ================================================================ 상태 표시
    def _update_title(self) -> None:
        name = os.path.basename(self.session.path) if self.session and self.session.path else \
            ("클립보드 이미지" if self.session else "")
        self.setWindowTitle(f"{name}[*] — {APP}" if name else APP)
        self.setWindowModified(bool(self.session and self.session.dirty))

    def _update_status(self) -> None:
        s = self.session
        if not s:
            self.st_left.setText("" if not self.files else self.st_left.text())
            self.st_right.setText("")
            self.canvas.overlay_lines = []
            return
        img = s.image
        pos = f"{self.index + 1} / {len(self.files)}" if self.files else "—"
        size = human_size(os.path.getsize(s.path)) if s.path and os.path.exists(s.path) else "—"
        zoom = f"{self.canvas.zoom * 100:.0f}%"
        self.st_left.setText(os.path.normpath(s.path) if s.path else "클립보드 이미지")
        self.st_right.setText(f"{pos}  ·  {img.width()}×{img.height()}  ·  {size}  ·  {zoom}")
        lines = [os.path.basename(s.path) or "클립보드 이미지", f"{img.width()} × {img.height()} px",
                 f"파일 크기  {size}", f"확대  {zoom}", f"순서  {pos}"]
        if s.path and os.path.exists(s.path):
            lines.append("수정  " + time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(s.path))))
        if s.dirty:
            lines.append("● 저장되지 않은 변경")
        self.canvas.overlay_lines = lines
        self.canvas.update()

    def _update_actions(self) -> None:
        has = self.session is not None
        for a in self.edit_actions:
            a.setEnabled(has)
        self.a_save.setEnabled(bool(has and self.session.dirty))
        self.a_undo.setEnabled(bool(has and self.session.can_undo()))
        self.a_redo.setEnabled(bool(has and self.session.can_redo()))
        self.a_delete.setEnabled(bool(has and self.session.path))
        self.a_reveal.setEnabled(bool(has and self.session.path))
        self.a_copy_path.setEnabled(bool(has and self.session.path))

    # ================================================================ 안전장치 / 이벤트
    def _confirm_discard(self) -> bool:
        if not self.session or not self.session.dirty:
            return True
        r = QMessageBox.question(
            self, APP, "변경 내용을 저장할까요?",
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
        super().closeEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        for url in e.mimeData().urls():
            p = url.toLocalFile()
            if p and (os.path.isdir(p) or is_image(p) or os.path.isfile(p)):
                self.open_path(p)
                break
