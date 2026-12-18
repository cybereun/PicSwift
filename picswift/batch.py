"""일괄 처리: 여러 장을 한 번에 크기 조정·형식 변환·회전·메타데이터 정리.

엔진(process_one)은 UI와 무관한 Pillow 순수 함수 → 단위 테스트 대상.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressDialog,
                               QPushButton, QSpinBox, QVBoxLayout)

from . import metadata
from .i18n import N_, tr
from .utils import READ_EXTS, natural_key, reveal_in_explorer, unique_path

OUT_DIR_NAME = N_("PicSwift_출력")
FORMAT_EXT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp", "TIFF": ".tif", "GIF": ".gif"}


@dataclass
class BatchOptions:
    out_dir: str
    resize: str = "none"            # none | long | percent
    resize_value: int = 1920
    fmt: str = "keep"               # keep | JPEG | PNG | WEBP
    quality: int = 90
    rotate: int = 0                 # 시계 방향 0/90/180/270
    meta: str = metadata.KEEP       # keep | strip_gps | strip_all
    suffix: str = ""
    upscale: bool = False           # 작은 이미지는 확대하지 않음(기본)


@dataclass
class BatchResult:
    done: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    cancelled: bool = False


def _target_size(w: int, h: int, opts: BatchOptions) -> tuple[int, int]:
    if opts.resize == "long" and opts.resize_value > 0:
        k = opts.resize_value / max(w, h)
    elif opts.resize == "percent" and opts.resize_value > 0:
        k = opts.resize_value / 100
    else:
        return w, h
    if k > 1 and not opts.upscale:
        return w, h
    return max(1, round(w * k)), max(1, round(h * k))


_unique_path = unique_path   # v1.3: utils 로 옮김 (ratings.collect 와 공유)


def process_one(src: str, opts: BatchOptions) -> str:
    from PIL import Image, ImageOps
    from .loader import open_with_pillow

    with open_with_pillow(src) as im:
        im.load()
        src_fmt = (im.format or "").upper()
        exif = im.getexif()
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)  # 방향을 픽셀에 반영 (저장 시 Orientation=1)

    fmt = opts.fmt if opts.fmt != "keep" else (src_fmt if src_fmt in FORMAT_EXT else "JPEG")
    if fmt == "GIF":
        fmt = "PNG"  # 애니메이션 정보를 보존할 수 없으므로 첫 프레임을 PNG 로

    if opts.rotate % 360:
        im = im.rotate(-opts.rotate, expand=True)  # Pillow 는 반시계 → 음수 = 시계 방향
    w, h = _target_size(im.width, im.height, opts)
    if (w, h) != im.size:
        if im.mode in ("P", "1"):
            im = im.convert("RGBA" if "transparency" in im.info else "RGB")
        im = im.resize((w, h), Image.LANCZOS, reducing_gap=3.0)

    if fmt == "JPEG" and im.mode not in ("RGB", "L"):
        if im.mode in ("RGBA", "LA", "P"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))  # 투명 → 흰 배경
            bg.paste(rgba, mask=rgba.getchannel("A"))
            im = bg
        else:
            im = im.convert("RGB")

    os.makedirs(opts.out_dir, exist_ok=True)
    name = os.path.splitext(os.path.basename(src))[0] + opts.suffix + FORMAT_EXT[fmt]
    out = _unique_path(os.path.join(opts.out_dir, name))
    tmp = out + ".picswift-tmp"
    try:
        if fmt in metadata.PILLOW_FORMATS:
            exif_bytes = metadata.clean_exif(exif, im.width, im.height, opts.meta)
            metadata.save_pillow(im, tmp, fmt, opts.quality, exif_bytes,
                                 icc if opts.meta != metadata.STRIP_ALL else None)
        else:
            im.save(tmp, fmt)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return out


class BatchWorker(QThread):
    """순차 처리(디스크 병목·메모리 예측 가능). 취소는 다음 파일 시작 전에 반영."""

    progress = Signal(int, int, str)   # 완료 개수, 전체, 다음 파일 이름
    finished_with = Signal(object)     # BatchResult

    def __init__(self, files: list[str], opts: BatchOptions, parent=None):
        super().__init__(parent)
        self.files, self.opts = files, opts
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        res = BatchResult()
        n = len(self.files)
        for i, f in enumerate(self.files):
            if self._cancel.is_set():
                res.cancelled = True
                break
            self.progress.emit(i, n, os.path.basename(f))
            try:
                res.done.append(process_one(f, self.opts))
            except Exception as e:  # noqa: BLE001 - 한 장 실패가 전체를 멈추지 않게
                res.failed.append((f, str(e)))
        self.progress.emit(len(res.done) + len(res.failed), n, "")
        self.finished_with.emit(res)


class BatchDialog(QDialog):
    def __init__(self, files: list[str], folder: str, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("일괄 처리"))
        self.resize(820, 560)
        self.settings = settings
        self.worker: BatchWorker | None = None
        self.result: BatchResult | None = None

        # ---- 대상 목록
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for f in files:
            self._add_item(f)
        b_all, b_none, b_add = QPushButton(tr("모두 선택")), QPushButton(tr("모두 해제")), QPushButton(tr("파일 추가…"))
        b_all.clicked.connect(lambda: self._check_all(True))
        b_none.clicked.connect(lambda: self._check_all(False))
        b_add.clicked.connect(self._add_files)
        self.count_label = QLabel()
        self.list.itemChanged.connect(lambda _i: self._update_count())
        left = QVBoxLayout()
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        for b in (b_all, b_none, b_add):
            row.addWidget(b)
        left.addLayout(row)
        left.addWidget(self.count_label)

        # ---- 옵션
        v = settings.value
        self.resize_mode = QComboBox()
        self.resize_mode.addItems([tr("그대로"), tr("긴 변을 지정 크기로(px)"), tr("비율(%)")])
        self.resize_mode.setCurrentIndex(int(v("batch/resize", 1)))
        self.resize_value = QSpinBox(minimum=1, maximum=20000)
        self.resize_value.setValue(int(v("batch/resize_value", 1920)))
        self.fmt = QComboBox()
        self.fmt.addItems([tr("원본 형식 유지 (HEIC/AVIF → JPG)"), "JPG", "PNG", "WebP"])
        self.fmt.setCurrentIndex(int(v("batch/fmt", 0)))
        self.quality = QSpinBox(minimum=1, maximum=100)
        self.quality.setValue(int(v("batch/quality", 90)))
        self.rotate = QComboBox()
        self.rotate.addItems([tr("회전 안 함"), tr("오른쪽 90°"), "180°", tr("왼쪽 90°")])
        self.meta = QComboBox()
        self.meta.addItems([tr("촬영 정보 유지"), tr("위치 정보(GPS)만 제거"), tr("모두 제거")])
        self.meta.setCurrentIndex(int(v("batch/meta", 0)))
        self.suffix = QLineEdit(str(v("batch/suffix", "")))
        self.suffix.setPlaceholderText(tr("예: _small  (비우면 원래 이름)"))
        self.out_dir = QLineEdit(os.path.join(folder, tr(OUT_DIR_NAME)) if folder else "")
        b_out = QPushButton(tr("찾아보기…"))
        b_out.clicked.connect(self._choose_out)
        out_row = QHBoxLayout()
        out_row.addWidget(self.out_dir, 1)
        out_row.addWidget(b_out)
        self.open_after = QCheckBox(tr("끝나면 출력 폴더 열기"), checked=True)

        form = QFormLayout()
        form.addRow(tr("크기"), self.resize_mode)
        form.addRow("", self.resize_value)
        form.addRow(tr("형식"), self.fmt)
        form.addRow(tr("품질 (JPG/WebP)"), self.quality)
        form.addRow(tr("회전"), self.rotate)
        form.addRow(tr("메타데이터"), self.meta)
        form.addRow(tr("파일 이름 뒤에"), self.suffix)
        box = QGroupBox(tr("작업"))
        box.setLayout(form)
        out_box = QGroupBox(tr("저장 위치 (원본은 바뀌지 않으며, 같은 이름은 번호를 붙여 저장)"))
        ob = QVBoxLayout(out_box)
        ob.addLayout(out_row)
        ob.addWidget(self.open_after)
        right = QVBoxLayout()
        right.addWidget(box)
        right.addWidget(out_box)
        right.addStretch(1)

        body = QHBoxLayout()
        body.addLayout(left, 1)
        body.addLayout(right, 1)
        self.buttons = QDialogButtonBox()
        self.run_btn = self.buttons.addButton(tr("실행"), QDialogButtonBox.AcceptRole)
        self.buttons.addButton(tr("닫기"), QDialogButtonBox.RejectRole)
        self.run_btn.clicked.connect(self.start)
        self.buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(body, 1)
        lay.addWidget(self.buttons)

        self.resize_mode.currentIndexChanged.connect(self._on_resize_mode)
        self._on_resize_mode(self.resize_mode.currentIndex())
        self._update_count()

    # ------------------------------------------------------------ 목록
    def _add_item(self, path: str) -> None:
        it = QListWidgetItem(os.path.basename(path))
        it.setData(Qt.UserRole, path)
        it.setToolTip(path)
        it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
        it.setCheckState(Qt.Checked)
        self.list.addItem(it)

    def _check_all(self, on: bool) -> None:
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def _add_files(self) -> None:
        pattern = " ".join(f"*{e}" for e in sorted(READ_EXTS))
        paths, _ = QFileDialog.getOpenFileNames(self, tr("파일 추가"), "", tr("이미지 ({pattern})").format(pattern=pattern))
        have = set(self.checked_files(all_items=True))
        for p in sorted(paths, key=lambda x: natural_key(os.path.basename(x))):
            if p not in have:
                self._add_item(p)
        self._update_count()

    def checked_files(self, all_items: bool = False) -> list[str]:
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if all_items or it.checkState() == Qt.Checked:
                out.append(it.data(Qt.UserRole))
        return out

    def _update_count(self) -> None:
        self.count_label.setText(tr("선택: {n} / {total} 장").format(n=len(self.checked_files()), total=self.list.count()))

    def _on_resize_mode(self, idx: int) -> None:
        self.resize_value.setEnabled(idx != 0)
        self.resize_value.setSuffix(" px" if idx == 1 else " %")
        if idx == 2 and self.resize_value.value() > 400:
            self.resize_value.setValue(50)
        elif idx == 1 and self.resize_value.value() < 16:
            self.resize_value.setValue(1920)

    def _choose_out(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("저장 위치"), self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    # ------------------------------------------------------------ 실행
    def options(self) -> BatchOptions:
        return BatchOptions(
            out_dir=self.out_dir.text().strip(),
            resize=("none", "long", "percent")[self.resize_mode.currentIndex()],
            resize_value=self.resize_value.value(),
            fmt=("keep", "JPEG", "PNG", "WEBP")[self.fmt.currentIndex()],
            quality=self.quality.value(),
            rotate=(0, 90, 180, 270)[self.rotate.currentIndex()],
            meta=(metadata.KEEP, metadata.STRIP_GPS, metadata.STRIP_ALL)[self.meta.currentIndex()],
            suffix=self.suffix.text(),
        )

    def _save_settings(self) -> None:
        s = self.settings
        s.setValue("batch/resize", self.resize_mode.currentIndex())
        s.setValue("batch/resize_value", self.resize_value.value())
        s.setValue("batch/fmt", self.fmt.currentIndex())
        s.setValue("batch/quality", self.quality.value())
        s.setValue("batch/meta", self.meta.currentIndex())
        s.setValue("batch/suffix", self.suffix.text())

    def start(self) -> None:
        files = self.checked_files()
        opts = self.options()
        if not files:
            QMessageBox.information(self, tr("일괄 처리"), tr("처리할 파일을 선택하세요."))
            return
        if not opts.out_dir:
            QMessageBox.information(self, tr("일괄 처리"), tr("저장 위치를 지정하세요."))
            return
        self._save_settings()
        self.run_btn.setEnabled(False)
        self.progress = QProgressDialog(tr("준비 중…"), tr("취소"), 0, len(files), self)
        self.progress.setWindowTitle(tr("일괄 처리 중"))
        self.progress.setWindowModality(Qt.WindowModal)
        self.progress.setMinimumDuration(0)
        self.worker = BatchWorker(files, opts, self)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished_with.connect(self._on_finished)
        self.progress.canceled.connect(self.worker.cancel)
        self.worker.start()

    def _on_progress(self, i: int, n: int, name: str) -> None:
        self.progress.setValue(i)
        if name:
            self.progress.setLabelText(f"{i + 1} / {n}  ·  {name}")

    def _on_finished(self, res: BatchResult) -> None:
        self.result = res
        self.progress.close()
        self.run_btn.setEnabled(True)
        self.worker.wait()
        msg = tr("완료: {n}장").format(n=len(res.done))
        if res.failed:
            msg += "\n" + tr("실패: {n}장").format(n=len(res.failed)) + "\n\n" + "\n".join(
                f"· {os.path.basename(f)}: {e}" for f, e in res.failed[:10])
        if res.cancelled:
            msg += tr("\n\n(사용자가 취소했습니다)")
        QMessageBox.information(self, tr("일괄 처리"), msg)
        if res.done and self.open_after.isChecked():
            reveal_in_explorer(res.done[0])

    def reject(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait()
        super().reject()
