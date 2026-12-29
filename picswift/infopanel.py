"""오른쪽 정보 패널: 히스토그램 · 고르기 · 파일 · 촬영(EXIF) · 위치."""
from __future__ import annotations

import html

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDockWidget, QLabel, QScrollArea, QVBoxLayout, QWidget

from . import theme
from .histogram import HistogramWidget
from .i18n import tr
from .metadata import Info

PANEL_WIDTH = 290
APP_MAP = "picswift:map"


def breakable(text: str) -> str:
    """긴 경로가 패널 밖으로 넘치지 않게 폴더 구분 기호 뒤에서 줄을 바꿀 수 있게 한다."""
    return html.escape(text).replace("\\", "\\&#8203;").replace("/", "/&#8203;")


class InfoPanel(QDockWidget):
    mapRequested = Signal()     # "앱 지도에서 보기" (v1.4)
    closed = Signal()   # 사용자가 X 로 닫음 (전체화면 전환으로 숨긴 것과 구분)

    def closeEvent(self, e) -> None:
        super().closeEvent(e)
        self.closed.emit()

    def __init__(self, parent=None):
        super().__init__(tr("정보"), parent)
        self.setObjectName("info_panel")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable)
        self.histogram = HistogramWidget()
        self.clip_label = QLabel()
        self.label = QLabel()
        self.label.setTextFormat(Qt.RichText)
        self.label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.label.setWordWrap(True)
        self.label.linkActivated.connect(self._on_link)      # 바깥 링크는 사용자가 누를 때만 열린다
        self.label.setTextInteractionFlags(Qt.TextBrowserInteraction)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(4)
        lay.addWidget(self.histogram)
        lay.addWidget(self.clip_label)
        lay.addWidget(self.label, 1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.NoFrame)
        area.setWidget(body)
        self.setWidget(area)
        self.setMinimumWidth(PANEL_WIDTH)
        self._last: tuple = ()
        self.show_empty()

    def _on_link(self, url: str) -> None:
        if url == APP_MAP:
            self.mapRequested.emit()
        else:
            QDesktopServices.openUrl(QUrl(url))

    def show_empty(self, text: str = "") -> None:
        self._last = ("empty", text)
        self.histogram.set_histogram({})
        self.histogram.setVisible(False)
        self.clip_label.setText("")
        text = text or tr("이미지를 열면 정보가 표시됩니다")
        self.label.setText(f"<p style='color:{theme.colors()['muted']}'>{html.escape(text)}</p>")

    def show_histogram(self, hist: dict, clip: tuple[float, float] = (0.0, 0.0)) -> None:
        self.histogram.setVisible(bool(hist))
        self.histogram.set_histogram(hist)
        dark, bright = clip
        c = theme.colors()
        warn = lambda v: c["warn"] if v >= 0.01 else c["muted"]   # noqa: E731 - 1% 이상이면 강조
        self.clip_label.setText(
            f"<span style='color:{warn(dark)}'>{tr('검정 잘림')} {dark * 100:.1f}%</span>&nbsp;&nbsp;&nbsp;"
            f"<span style='color:{warn(bright)}'>{tr('흰색 잘림')} {bright * 100:.1f}%</span>" if hist else "")

    def show_info(self, info: Info, note: str = "", on_map: bool = False) -> None:
        self._last = ("info", info, note, on_map)
        c = theme.colors()
        parts = []
        for title, rows in info.sections:
            parts.append(f"<p style='margin:10px 0 4px 0;color:{c['accent']};font-weight:600'>{html.escape(title)}</p>"
                         "<table cellspacing='0' cellpadding='2' width='100%'>")
            for k, v in rows:
                parts.append(f"<tr><td style='color:{c['key']};white-space:nowrap;padding-right:10px' valign='top'>"
                             f"{html.escape(k)}</td><td>{breakable(v)}</td></tr>")
            parts.append("</table>")
        if on_map:
            parts.append(f"<p><a style='color:{c['accent']}' href='{APP_MAP}'>{html.escape(tr('📍 내 지도에서 보기'))}</a></p>")
        if info.gps:
            lat, lon = info.gps
            url = f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=16/{lat:.6f}/{lon:.6f}"
            parts.append(f"<p><a style='color:{c['accent']}' href='{url}'>{html.escape(tr('지도에서 보기 ↗'))}</a></p>")
        if not info.has_exif:
            parts.append(f"<p style='color:{c['muted']};margin-top:12px'>"
                         f"{html.escape(tr('촬영 정보(EXIF)가 없는 이미지입니다.'))}</p>")
        if note:
            parts.append(f"<p style='color:{c['warn']};margin-top:12px'>{html.escape(note)}</p>")
        self.label.setText("".join(parts))

    def apply_theme(self) -> None:
        """테마가 바뀌면 마지막 내용을 새 색으로 다시 그린다."""
        if self._last and self._last[0] == "info":
            self.show_info(*self._last[1:])
        elif self._last:
            self.show_empty(self._last[1])
        self.histogram.update()
