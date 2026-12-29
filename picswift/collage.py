"""콜라주: 사진 여러 장을 한 장으로 (v1.4). compose() 는 순수 함수, 대화상자는 미리보기만 맡는다.

결과는 저장하지 않은 새 이미지로 편집 화면에 열린다 → 글자·보정을 더한 뒤 저장.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QSlider, QToolButton, QVBoxLayout)

from . import theme
from .i18n import N_, tr
from .library import Photo, city_key, city_name
from .loader import decode_thumbnail
from .photogrid import cover_rect

MAX_PHOTOS = 12
LONG_SIDE = 3000
PREVIEW = 640
RATIOS = [("1:1", 1.0), ("4:3", 4 / 3), ("3:4", 3 / 4), ("16:9", 16 / 9), ("9:16", 9 / 16)]
LAYOUTS = [("grid", N_("고르게")), ("hero", N_("첫 사진 크게"))]


def rows_for(n: int, ratio: float) -> list[int]:
    """n장을 가로세로 비율에 맞는 줄로 나눈다: 칸이 정사각형에 가장 가까운 줄 수."""
    best = min(range(1, n + 1), key=lambda r: abs(math.log(ratio * r / (n / r))))
    base, extra = divmod(n, best)
    return [base + (1 if i >= best - extra else 0) for i in range(best)]


def layout(n: int, ratio: float, kind: str = "grid") -> list[QRectF]:
    """0..1 좌표의 칸들 (빈틈 없음)."""
    if kind == "hero" and n >= 3:
        wide = ratio >= 1
        rest = n - 1
        cols = 1 if rest <= 4 else 2
        lines = math.ceil(rest / cols)
        big = 0.66 if cols == 1 else 0.55
        cells = [QRectF(0, 0, big, 1) if wide else QRectF(0, 0, 1, big)]
        for i in range(rest):
            line, k = divmod(i, cols)
            in_line = cols if line < lines - 1 else rest - cols * (lines - 1)
            a, b = (1 - big) / in_line, 1 / lines
            cells.append(QRectF(big + k * a, line * b, a, b) if wide else QRectF(line * b, big + k * a, b, a))
        return cells
    rows = rows_for(n, ratio)
    return [QRectF(k / m, r / len(rows), 1 / m, 1 / len(rows)) for r, m in enumerate(rows) for k in range(m)]


def compose(images: list[QImage], ratio: float = 1.0, kind: str = "grid", gap: float = 0.012, radius: float = 0.0,
            background: QColor | str = "#ffffff", caption: str = "", long_side: int = LONG_SIDE) -> QImage:
    """gap·radius 는 긴 변에 대한 비율."""
    w, h = (long_side, round(long_side / ratio)) if ratio >= 1 else (round(long_side * ratio), long_side)
    out = QImage(w, h, QImage.Format_RGB32)
    bg = QColor(background)
    out.fill(bg)
    g = gap * long_side
    foot = long_side * 0.075 if caption.strip() else 0.0
    area = QRectF(g / 2, g / 2, w - g, h - g - foot)
    p = QPainter(out)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    for img, c in zip(images, layout(len(images), area.width() / area.height(), kind)):
        r = QRectF(area.x() + c.x() * area.width(), area.y() + c.y() * area.height(),
                   c.width() * area.width(), c.height() * area.height()).adjusted(g / 2, g / 2, -g / 2, -g / 2)
        if img.isNull() or r.width() <= 1 or r.height() <= 1:
            continue
        p.save()
        if radius:
            path = QPainterPath()
            path.addRoundedRect(r, radius * long_side, radius * long_side)
            p.setClipPath(path)
        p.drawImage(r, img, cover_rect(img.width(), img.height(), r))
        p.restore()
    if foot:
        f = QFont()
        f.setPixelSize(max(6, round(foot * 0.5)))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff") if bg.lightness() < 128 else QColor("#222222"))
        box = QRectF(g, h - foot - g * 0.6, w - g * 2, foot)
        p.drawText(box, Qt.AlignCenter, p.fontMetrics().elidedText(caption.strip(), Qt.ElideRight, int(box.width())))
    p.end()
    return out


def default_caption(photos: list[Photo]) -> str:
    """'제주특별자치도 제주시 · 2025.05.01 – 05.03' (한 곳에서 찍은 사진이면 장소도)."""
    places = {city_key(p) for p in photos if p.place.country}
    days = sorted(p.taken[:10].replace("-", ".") for p in photos)
    when = days[0] if days[0] == days[-1] else f"{days[0]} – {days[-1][5:] if days[0][:4] == days[-1][:4] else days[-1]}"
    return (city_name(next(iter(places))) + "  ·  " if len(places) == 1 else "") + when


class CollageDialog(QDialog):
    def __init__(self, photos: list[Photo], settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("콜라주 만들기"))
        self.photos, self.settings = photos[:MAX_PHOTOS], settings
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._small = [decode_thumbnail(p.path, 480) for p in self.photos]
        finally:
            QApplication.restoreOverrideCursor()
        self.result_: QImage | None = None
        self.color = QColor(str(settings.value("collage/color", "#ffffff")))

        self.ratio = QComboBox()
        for name, v in RATIOS:
            self.ratio.addItem(name, v)
        self.ratio.setCurrentIndex(int(settings.value("collage/ratio", 0)))
        self.kind = QComboBox()
        for key, name in LAYOUTS:
            self.kind.addItem(tr(name), key)
        self.kind.setCurrentIndex(int(settings.value("collage/layout", 0)))
        self.kind.setEnabled(len(self.photos) >= 3)
        self.gap = QSlider(Qt.Horizontal, minimum=0, maximum=40)
        self.gap.setValue(int(settings.value("collage/gap", 12)))
        self.round = QSlider(Qt.Horizontal, minimum=0, maximum=40)
        self.round.setValue(int(settings.value("collage/round", 0)))
        self.color_btn = QToolButton()
        self.color_btn.clicked.connect(self._pick_color)
        self.use_caption = QCheckBox(tr("제목 넣기"))
        self.use_caption.setChecked(str(settings.value("collage/caption", "true")).lower() == "true")
        self.caption = QLineEdit(default_caption(self.photos))
        self.caption.setEnabled(self.use_caption.isChecked())
        self.use_caption.toggled.connect(self.caption.setEnabled)
        form = QFormLayout()
        form.addRow(tr("비율"), self.ratio)
        form.addRow(tr("배치"), self.kind)
        form.addRow(tr("간격"), self.gap)
        form.addRow(tr("모서리 둥글게"), self.round)
        form.addRow(tr("배경색"), self.color_btn)
        form.addRow(self.use_caption)
        form.addRow(self.caption)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(PREVIEW, PREVIEW)
        self.preview.setStyleSheet(f"background:{theme.colors()['canvas']};")
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText(tr("만들고 편집하기"))
        bb.accepted.connect(self._make)
        bb.rejected.connect(self.reject)
        side = QVBoxLayout()
        side.addLayout(form)
        side.addStretch(1)
        side.addWidget(bb)
        lay = QHBoxLayout(self)
        lay.addWidget(self.preview, 1)
        lay.addLayout(side)
        self._timer = QTimer(self, singleShot=True, interval=30)
        self._timer.timeout.connect(self._draw)
        for sig in (self.ratio.currentIndexChanged, self.kind.currentIndexChanged, self.gap.valueChanged,
                    self.round.valueChanged, self.use_caption.toggled, self.caption.textChanged):
            sig.connect(lambda *_a: self._timer.start())
        self._draw()

    def options(self) -> dict:
        return {"ratio": self.ratio.currentData(), "kind": self.kind.currentData(), "gap": self.gap.value() / 1000,
                "radius": self.round.value() / 1000, "background": self.color,
                "caption": self.caption.text() if self.use_caption.isChecked() else ""}

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(self.color, self, tr("색 선택"))
        if c.isValid():
            self.color = c
            self._draw()

    def _draw(self) -> None:
        self.color_btn.setStyleSheet(f"QToolButton{{background:{self.color.name()};border:1px solid #888;"
                                     "border-radius:3px;min-width:48px;min-height:18px;}")
        dpr = self.devicePixelRatioF()
        pm = QPixmap.fromImage(compose(self._small, long_side=round((PREVIEW - 20) * dpr), **self.options()))
        pm.setDevicePixelRatio(dpr)
        self.preview.setPixmap(pm)

    def _make(self) -> None:
        s = self.settings
        for key, v in (("ratio", self.ratio.currentIndex()), ("layout", self.kind.currentIndex()),
                       ("gap", self.gap.value()), ("round", self.round.value()), ("color", self.color.name()),
                       ("caption", "true" if self.use_caption.isChecked() else "false")):
            s.setValue(f"collage/{key}", v)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            side = LONG_SIDE if len(self.photos) <= 4 else LONG_SIDE * 2 // 3      # 칸보다 크게 풀지 않는다
            self.result_ = compose([decode_thumbnail(p.path, side) for p in self.photos], **self.options())
        finally:
            QApplication.restoreOverrideCursor()
        self.accept()
