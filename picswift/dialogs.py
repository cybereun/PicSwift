"""크기 조정 / 보정 대화상자."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QSpinBox, QVBoxLayout)

from . import edits
from .i18n import N_, tr

PREVIEW_MAX = 1200


class ResizeDialog(QDialog):
    def __init__(self, img: QImage, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("크기 조정"))
        self._w0, self._h0 = img.width(), img.height()
        self._busy = False

        self.unit = QComboBox()
        self.unit.addItems([tr("픽셀"), tr("퍼센트")])
        self.w = QSpinBox(maximum=100000, minimum=1, value=self._w0)
        self.h = QSpinBox(maximum=100000, minimum=1, value=self._h0)
        self.keep = QCheckBox(tr("가로세로 비율 유지"), checked=True)
        self.info = QLabel(tr("원본: {w} × {h}").format(w=self._w0, h=self._h0))

        form = QFormLayout()
        form.addRow(tr("단위"), self.unit)
        form.addRow(tr("너비"), self.w)
        form.addRow(tr("높이"), self.h)
        form.addRow("", self.keep)
        form.addRow("", self.info)

        presets = QHBoxLayout()
        for pct in (25, 50, 75, 200):
            b = QPushButton(f"{pct}%")
            b.clicked.connect(lambda _=False, p=pct: self._preset(p))
            presets.addWidget(b)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(presets)
        lay.addWidget(bb)

        self.w.valueChanged.connect(lambda _v: self._sync("w"))
        self.h.valueChanged.connect(lambda _v: self._sync("h"))
        self.unit.currentIndexChanged.connect(self._unit_changed)

    def _is_pct(self) -> bool:
        return self.unit.currentIndex() == 1

    def _preset(self, pct: int) -> None:
        self.unit.setCurrentIndex(1)
        self.keep.setChecked(True)
        self.w.setValue(pct)

    def _unit_changed(self) -> None:
        self._busy = True
        if self._is_pct():
            self.w.setValue(100)
            self.h.setValue(100)
        else:
            self.w.setValue(self._w0)
            self.h.setValue(self._h0)
        self._busy = False

    def _sync(self, changed: str) -> None:
        if self._busy or not self.keep.isChecked():
            return
        self._busy = True
        if self._is_pct():
            (self.h if changed == "w" else self.w).setValue((self.w if changed == "w" else self.h).value())
        elif changed == "w":
            self.h.setValue(max(1, round(self.w.value() * self._h0 / self._w0)))
        else:
            self.w.setValue(max(1, round(self.h.value() * self._w0 / self._h0)))
        self._busy = False

    def target_size(self) -> QSize:
        if self._is_pct():
            return QSize(max(1, round(self._w0 * self.w.value() / 100)),
                         max(1, round(self._h0 * self.h.value() / 100)))
        return QSize(self.w.value(), self.h.value())


class AdjustDialog(QDialog):
    """밝기/대비/채도/선명도. 축소본으로 실시간 미리보기, 확정 시 원본에 적용."""

    FIELDS = (("brightness", N_("밝기")), ("contrast", N_("대비")),
              ("saturation", N_("채도")), ("sharpness", N_("선명도")))

    def __init__(self, img: QImage, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("보정"))
        self._small = img if max(img.width(), img.height()) <= PREVIEW_MAX else \
            img.scaled(PREVIEW_MAX, PREVIEW_MAX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setMinimumSize(480, 360)
        self.preview.setStyleSheet("background:#202124;")
        self.sliders: dict[str, QSlider] = {}
        self._labels: dict[str, QLabel] = {}

        grid = QGridLayout()
        for row, (key, name) in enumerate(self.FIELDS):
            s = QSlider(Qt.Horizontal, minimum=-100, maximum=100, value=0)
            val = QLabel("0", minimumWidth=36)
            s.valueChanged.connect(lambda v, lab=val: (lab.setText(str(v)), self._timer.start()))
            grid.addWidget(QLabel(tr(name)), row, 0)
            grid.addWidget(s, row, 1)
            grid.addWidget(val, row, 2)
            self.sliders[key] = s

        reset = QPushButton(tr("초기화"))
        reset.clicked.connect(lambda: [s.setValue(0) for s in self.sliders.values()])
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.addButton(reset, QDialogButtonBox.ResetRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(self.preview, 1)
        lay.addLayout(grid)
        lay.addWidget(bb)

        self._timer = QTimer(self, singleShot=True, interval=60)  # 슬라이더 디바운스
        self._timer.timeout.connect(self._refresh)
        self._refresh()

    def factors(self) -> dict[str, float]:
        # 슬라이더 -100..100 -> 배율 0.0..2.0 (0 = 변화 없음)
        return {k: 1.0 + s.value() / 100.0 for k, s in self.sliders.items()}

    def is_identity(self) -> bool:
        return all(s.value() == 0 for s in self.sliders.values())

    def _refresh(self) -> None:
        img = self._small if self.is_identity() else edits.adjust(self._small, **self.factors())
        pm = QPixmap.fromImage(img).scaled(self.preview.size(), Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation)
        self.preview.setPixmap(pm)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._timer.start()
