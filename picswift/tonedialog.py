"""레벨·커브 대화상자: 축소본 실시간 미리보기, 확정하면 원본에 LUT 적용."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSlider, QTabWidget, QVBoxLayout, QWidget)

from . import theme, tone
from .histogram import CHANNEL_COLORS, CurveEditor, HistogramWidget
from .i18n import N_, tr

PREVIEW_MAX = 1200
CHANNELS = [("rgb", N_("RGB (전체)")), ("r", N_("빨강")), ("g", N_("초록")), ("b", N_("파랑"))]
DEFAULT_CURVE = [(0.0, 0.0), (255.0, 255.0)]


def gamma_from_slider(v: int) -> float:
    """슬라이더 -100..100 → 감마 0.25..4 (0 = 1.0, 로그 눈금)."""
    return round(4 ** (v / 100), 2)


class ToneDialog(QDialog):
    def __init__(self, img: QImage, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("레벨 · 커브"))
        self._small = img if max(img.width(), img.height()) <= PREVIEW_MAX else \
            img.scaled(PREVIEW_MAX, PREVIEW_MAX, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.hist = tone.histogram(self._small)
        self.curves: dict[str, list[tuple[float, float]]] = {k: list(DEFAULT_CURVE) for k, _ in CHANNELS}

        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setMinimumSize(420, 320)
        self.preview.setStyleSheet(f"background:{theme.colors()['canvas']};")

        # ---- 레벨 탭
        lv = QWidget()
        self.level_hist = HistogramWidget()
        self.level_hist.setMinimumHeight(120)
        self.level_hist.set_histogram(self.hist)
        self.s_black = self._slider(0, 254, 0)
        self.s_gamma = self._slider(-100, 100, 0)
        self.s_white = self._slider(1, 255, 255)
        self.s_out_black = self._slider(0, 255, 0)
        self.s_out_white = self._slider(0, 255, 255)
        grid = QGridLayout()
        self._vals: dict[QSlider, QLabel] = {}
        for row, (name, s) in enumerate(((N_("검정점"), self.s_black), (N_("중간톤"), self.s_gamma),
                                         (N_("흰점"), self.s_white), (N_("출력 검정"), self.s_out_black),
                                         (N_("출력 흰색"), self.s_out_white))):
            lab = QLabel(minimumWidth=40)
            self._vals[s] = lab
            grid.addWidget(QLabel(tr(name)), row, 0)
            grid.addWidget(s, row, 1)
            grid.addWidget(lab, row, 2)
        auto = QPushButton(tr("자동"))
        auto.setToolTip(tr("가장 어두운/밝은 0.1%를 기준으로 대비를 자동으로 맞춥니다"))
        auto.clicked.connect(self.auto)
        lv_lay = QVBoxLayout(lv)
        lv_lay.addWidget(self.level_hist)
        lv_lay.addLayout(grid)
        lv_lay.addWidget(auto, 0, Qt.AlignLeft)
        lv_lay.addStretch(1)

        # ---- 커브 탭
        cv = QWidget()
        self.channel = QComboBox()
        self.channel.addItems([tr(n) for _, n in CHANNELS])
        self.channel.currentIndexChanged.connect(self._on_channel)
        self.curve = CurveEditor()
        self.curve.hist = self.hist
        self.curve.changed.connect(self._on_curve_changed)
        reset_ch = QPushButton(tr("이 채널 초기화"))
        reset_ch.clicked.connect(self._reset_channel)
        top = QHBoxLayout()
        top.addWidget(QLabel(tr("채널")))
        top.addWidget(self.channel, 1)
        top.addWidget(reset_ch)
        cv_lay = QVBoxLayout(cv)
        cv_lay.addLayout(top)
        cv_lay.addWidget(self.curve, 1)
        cv_lay.addWidget(QLabel(tr("클릭 = 점 추가 · 끌기 = 이동 · 우클릭/더블클릭 = 삭제")))

        self.tabs = QTabWidget()
        self.tabs.addTab(lv, tr("레벨"))
        self.tabs.addTab(cv, tr("커브"))
        self.tabs.setMinimumWidth(360)

        reset = QPushButton(tr("모두 초기화"))
        reset.clicked.connect(self.reset)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.addButton(reset, QDialogButtonBox.ResetRole)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)

        body = QHBoxLayout()
        body.addWidget(self.preview, 1)
        body.addWidget(self.tabs)
        lay = QVBoxLayout(self)
        lay.addLayout(body, 1)
        lay.addWidget(bb)

        self._timer = QTimer(self, singleShot=True, interval=50)
        self._timer.timeout.connect(self._refresh)
        self._update_labels()
        self._refresh()

    def _slider(self, lo: int, hi: int, v: int) -> QSlider:
        s = QSlider(Qt.Horizontal, minimum=lo, maximum=hi, value=v)
        s.valueChanged.connect(self._on_level)
        return s

    # ------------------------------------------------------------ 값
    def gamma(self) -> float:
        return gamma_from_slider(self.s_gamma.value())

    def level_lut(self) -> list[int]:
        return tone.levels_lut(self.s_black.value(), self.s_white.value(), self.gamma(),
                               self.s_out_black.value(), self.s_out_white.value())

    def luts(self) -> dict[str, list[int] | None]:
        """apply_luts 인자. 순서: 채널 커브 → (RGB 커브 ∘ 레벨)."""
        rgb = tone.compose(self.level_lut(), tone.curve_lut(self.curves["rgb"]))
        out: dict[str, list[int] | None] = {"rgb": None if rgb == tone.IDENTITY else rgb}
        for k in ("r", "g", "b"):
            lut = tone.curve_lut(self.curves[k])
            out[k] = None if lut == tone.IDENTITY else lut
        return out

    def is_identity(self) -> bool:
        return all(v is None for v in self.luts().values())

    # ------------------------------------------------------------ 동작
    def auto(self) -> None:
        black, white = tone.auto_levels(self.hist)
        self.s_black.setValue(black)
        self.s_white.setValue(white)
        self.s_gamma.setValue(0)

    def reset(self) -> None:
        for s, v in ((self.s_black, 0), (self.s_gamma, 0), (self.s_white, 255),
                     (self.s_out_black, 0), (self.s_out_white, 255)):
            s.setValue(v)
        self.curves = {k: list(DEFAULT_CURVE) for k, _ in CHANNELS}
        self._on_channel(self.channel.currentIndex())
        self._timer.start()

    def _reset_channel(self) -> None:
        self.curves[CHANNELS[self.channel.currentIndex()][0]] = list(DEFAULT_CURVE)
        self._on_channel(self.channel.currentIndex())
        self._timer.start()

    def _on_channel(self, idx: int) -> None:
        key = CHANNELS[idx][0]
        self.curve.color = CHANNEL_COLORS.get(key, theme.qcolor("text"))
        self.curve.set_points(self.curves[key])

    def _on_curve_changed(self) -> None:
        self.curves[CHANNELS[self.channel.currentIndex()][0]] = list(self.curve.points)
        self._timer.start()

    def _on_level(self) -> None:
        # 검정점 < 흰점 유지
        if self.s_black.value() >= self.s_white.value():
            sender = self.sender()
            if sender is self.s_black:
                self.s_white.setValue(self.s_black.value() + 1)
            else:
                self.s_black.setValue(self.s_white.value() - 1)
        self._update_labels()
        self._timer.start()

    def _update_labels(self) -> None:
        for s, lab in self._vals.items():
            lab.setText(f"{self.gamma():.2f}" if s is self.s_gamma else str(s.value()))

    def _refresh(self) -> None:
        img = self._small if self.is_identity() else tone.apply_luts(self._small, **self.luts())
        pm = QPixmap.fromImage(img).scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(pm)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._timer.start()

