"""통계 화면: 사진첩 전체 또는 한 해의 요약 숫자와 막대그래프, CSV 내보내기 (v1.4)."""
from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QScrollArea, QSizePolicy, QToolTip, QVBoxLayout, QWidget)

from . import geo, ratings, theme
from .i18n import tr
from .library import Library, city_name, export_csv, stats
from .librarypage import WEEKDAYS, page_style
from .utils import human_size

BAR = 20                     # 막대 두께 상한
ROW = 32
TOP_N = 10


def nice_step(top: float, ticks: int = 4) -> int:
    """눈금 간격: 1·2·5 × 10^n."""
    if top <= ticks:
        return 1
    raw, mag = top / ticks, 1
    while mag * 10 <= raw:
        mag *= 10
    return next(int(m * mag) for m in (1, 2, 5, 10) if m * mag >= raw)


def bar_path(r: QRectF, up: bool) -> QPainterPath:
    """자료 쪽 끝만 둥글고 기준선 쪽은 각진 막대."""
    k = min(4.0, r.width() / 2, r.height()) if up else min(4.0, r.height() / 2, r.width())
    path = QPainterPath()
    if up:
        path.moveTo(r.bottomLeft())
        path.lineTo(r.left(), r.top() + k)
        path.quadTo(r.topLeft(), QPointF(r.left() + k, r.top()))
        path.lineTo(r.right() - k, r.top())
        path.quadTo(r.topRight(), QPointF(r.right(), r.top() + k))
        path.lineTo(r.bottomRight())
    else:
        path.moveTo(r.topLeft())
        path.lineTo(r.right() - k, r.top())
        path.quadTo(r.topRight(), QPointF(r.right(), r.top() + k))
        path.lineTo(r.right(), r.bottom() - k)
        path.quadTo(r.bottomRight(), QPointF(r.right() - k, r.bottom()))
        path.lineTo(r.bottomLeft())
    path.closeSubpath()
    return path


class _Chart(QWidget):
    clicked = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.items: list[tuple[str, int, object, str]] = []     # (이름, 값, 누르면 보낼 값, 설명)
        self._hover = -1

    def set_items(self, items: list[tuple[str, int, object, str]]) -> None:
        self.items, self._hover = items, -1
        self.updateGeometry()
        self.update()

    def _at(self, pos) -> int:
        raise NotImplementedError

    def mouseMoveEvent(self, e) -> None:
        i = self._at(e.position())
        if i != self._hover:
            self._hover = i
            self.setCursor(Qt.PointingHandCursor if i >= 0 and self.items[i][2] is not None and self.items[i][1]
                           else Qt.ArrowCursor)
            self.update()
        if i >= 0:
            name, n, _key, tip = self.items[i]
            QToolTip.showText(e.globalPosition().toPoint(), f"{tip or name}\n" + tr("{n}장").format(n=f"{n:,}"), self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, _e) -> None:
        self._hover = -1
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        i = self._at(e.position())
        if e.button() == Qt.LeftButton and i >= 0 and self.items[i][2] is not None and self.items[i][1]:
            self.clicked.emit(self.items[i][2])

    def _fill(self, i: int) -> QColor:
        col = theme.qcolor("highlight")
        return col.lighter(118) if i == self._hover else col


class ColumnChart(_Chart):
    """시간 순서가 있는 값: 세로 막대. 가장 큰 값에만 숫자를 붙이고 나머지는 눈금과 말풍선으로."""
    LEFT, TOP, BOTTOM = 44, 20, 24

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def _slot(self) -> float:
        return (self.width() - self.LEFT - 6) / max(1, len(self.items))

    def _at(self, pos) -> int:
        i = int((pos.x() - self.LEFT) // self._slot()) if pos.x() >= self.LEFT else -1
        return i if 0 <= i < len(self.items) else -1

    def paintEvent(self, _e) -> None:
        if not self.items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme.colors()
        f = p.font()
        f.setPixelSize(12)
        p.setFont(f)
        fm = p.fontMetrics()
        top = max(1, max(n for _, n, _, _ in self.items))
        base, h = self.height() - self.BOTTOM, self.height() - self.BOTTOM - self.TOP
        step = nice_step(top)
        for v in range(0, top + 1, step):
            y = round(base - h * v / top) + 0.5
            p.setPen(QPen(QColor(c["strip_border"]), 1))
            p.drawLine(QPointF(self.LEFT, y), QPointF(self.width(), y))
            p.setPen(QColor(c["muted"]))
            p.drawText(QRectF(0, y - 9, self.LEFT - 8, 18), Qt.AlignRight | Qt.AlignVCenter, f"{v:,}")
        slot = self._slot()
        w = min(BAR, max(2.0, slot - 2))
        every = max(1, int((max(fm.horizontalAdvance(x[0]) for x in self.items) + 8) // slot) + 1)
        peak = next(i for i, x in enumerate(self.items) if x[1] == top) if any(x[1] for x in self.items) else -1
        for i, (name, n, _key, _tip) in enumerate(self.items):
            mid = self.LEFT + slot * (i + 0.5)
            if n:
                bh = max(2.0, h * n / top)
                p.fillPath(bar_path(QRectF(mid - w / 2, base - bh, w, bh), True), self._fill(i))
            if i == peak:
                p.setPen(QColor(c["text"]))
                p.drawText(QRectF(mid - 40, base - h - 19, 80, 17), Qt.AlignCenter, f"{n:,}")
            if i % every == 0:
                p.setPen(QColor(c["muted"]))
                p.drawText(QRectF(mid - 40, base + 5, 80, 18), Qt.AlignHCenter | Qt.AlignTop, name)


class RankChart(_Chart):
    """순위: 가로 막대. 이름은 왼쪽, 값은 막대 끝."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_items(self, items) -> None:
        super().set_items(items)
        self.setFixedHeight(max(1, len(items)) * ROW + 4)

    def _at(self, pos) -> int:
        i = int(pos.y() // ROW)
        return i if 0 <= i < len(self.items) and pos.y() >= 0 else -1

    def paintEvent(self, _e) -> None:
        if not self.items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme.colors()
        f = p.font()
        f.setPixelSize(13)
        p.setFont(f)
        fm = p.fontMetrics()
        left = min(int(self.width() * 0.45), max(fm.horizontalAdvance(x[0]) for x in self.items) + 12)
        right = fm.horizontalAdvance(f"{self.items[0][1]:,}") + 12
        room = max(10, self.width() - left - right)
        top = max(1, max(x[1] for x in self.items))
        for i, (name, n, _key, _tip) in enumerate(self.items):
            y = i * ROW
            p.setPen(QColor(c["text"]))
            p.drawText(QRectF(0, y, left - 10, ROW), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(name, Qt.ElideRight, left - 10))
            w = max(3.0, room * n / top)
            p.fillPath(bar_path(QRectF(left, y + (ROW - 18) / 2, w, 18), False), self._fill(i))
            p.drawText(QRectF(left + w + 7, y, right, ROW), Qt.AlignVCenter | Qt.AlignLeft, f"{n:,}")


class _Tile(QFrame):
    def __init__(self, label: str):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        name = QLabel(label)
        name.setObjectName("muted")
        self.value = QLabel("0")
        self.value.setObjectName("big")
        self.note = QLabel("")
        self.note.setObjectName("muted")
        for w in (name, self.value, self.note):
            lay.addWidget(w)


class StatsPage(QWidget):
    showInLibrary = Signal(str, object, str)     # 묶음 종류, 값, 제목

    def __init__(self, library: Library, marks: ratings.MarkStore, settings, parent=None):
        super().__init__(parent)
        self.library, self.marks, self.settings = library, marks, settings
        self.year = QComboBox()
        self.year.currentIndexChanged.connect(lambda _i: self._fill())
        self.export_btn = QPushButton(tr("⬇ 목록 저장 (CSV)…"))
        self.export_btn.setToolTip(tr("사진 이름·날짜·장소·좌표·카메라를 엑셀에서 열 수 있는 파일로 저장"))
        self.export_btn.clicked.connect(self.export)
        title = QLabel(tr("통계"))
        title.setObjectName("title")
        head = QHBoxLayout()
        head.addWidget(title)
        head.addWidget(self.year)
        head.addStretch(1)
        head.addWidget(self.export_btn)

        self.t_total, self.t_days = _Tile(tr("사진")), _Tile(tr("사진 찍은 날"))
        self.t_places, self.t_located = _Tile(tr("다녀온 지역")), _Tile(tr("위치가 있는 사진"))
        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        for t in (self.t_total, self.t_days, self.t_places, self.t_located):
            tiles.addWidget(t, 1)

        self.c_time, self.c_places, self.c_countries = ColumnChart(), RankChart(), RankChart()
        self.c_cameras, self.c_hour, self.c_week = RankChart(), ColumnChart(), ColumnChart()
        for ch in (self.c_time, self.c_places, self.c_countries, self.c_cameras):
            ch.clicked.connect(self._on_click)
        self.cards: dict[str, QFrame] = {}
        self.titles: dict[str, QLabel] = {}
        grid = QGridLayout()
        grid.setSpacing(12)
        grid.addWidget(self._card("time", "", self.c_time), 0, 0, 1, 2)
        grid.addWidget(self._card("places", tr("많이 찍은 곳"), self.c_places), 1, 0, 2, 1)
        grid.addWidget(self._card("cameras", tr("카메라"), self.c_cameras), 1, 1)
        grid.addWidget(self._card("countries", tr("나라"), self.c_countries), 2, 1)
        grid.addWidget(self._card("hour", tr("시간대별 사진 수"), self.c_hour), 3, 0)
        grid.addWidget(self._card("week", tr("요일별 사진 수"), self.c_week), 3, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        self.empty = QLabel(tr("사진첩에 폴더를 추가하면 통계가 표시됩니다"))
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self.body = QWidget()
        bl = QVBoxLayout(self.body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(12)
        bl.addLayout(tiles)
        bl.addLayout(grid)
        inner = QWidget()
        inner.setObjectName("statsbody")
        il = QVBoxLayout(inner)
        il.setContentsMargins(20, 14, 20, 20)
        il.setSpacing(12)
        il.addLayout(head)
        il.addWidget(self.empty)
        il.addWidget(self.body)
        il.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setWidget(inner)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(area)
        self._dirty = True
        self._photos: list = []
        library.changed.connect(self._on_changed)
        self.apply_theme()

    def _card(self, key: str, title: str, chart: QWidget) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 12)
        label = QLabel(title)
        label.setObjectName("cardtitle")
        lay.addWidget(label)
        lay.addWidget(chart)
        lay.addStretch(1)
        self.cards[key], self.titles[key] = card, label
        return card

    def _on_changed(self) -> None:
        self._dirty = True
        if self.isVisible() and not self.library.is_scanning():
            self.refresh()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._dirty:
            self.refresh()

    def refresh(self) -> None:
        self._dirty = False
        years = sorted({p.taken[:4] for p in self.library.photos()}, reverse=True)
        cur = self.year.currentData() or ""
        self.year.blockSignals(True)
        self.year.clear()
        self.year.addItem(tr("전체 기간"), "")
        for y in years:
            self.year.addItem(tr("{y}년").format(y=y), y)
        self.year.setCurrentIndex(max(0, self.year.findData(cur)))
        self.year.blockSignals(False)
        self._fill()

    def _fill(self) -> None:
        y = self.year.currentData() or ""
        self._photos = [p for p in self.library.photos() if p.taken.startswith(y)]
        s = stats(self._photos)
        self.body.setVisible(s.total > 0)
        self.empty.setVisible(s.total == 0)
        self.export_btn.setEnabled(s.total > 0)
        self.t_total.value.setText(f"{s.total:,}")
        self.t_total.note.setText(human_size(s.size))
        self.t_days.value.setText(f"{s.days:,}")
        self.t_days.note.setText(tr("하루 평균 {n}장").format(n=f"{s.total / s.days:.1f}") if s.days else "")
        self.t_places.value.setText(f"{len(s.cities):,}")
        self.t_places.note.setText(tr("{n}개 나라").format(n=len(s.countries)))
        self.t_located.value.setText(f"{s.located * 100 / s.total:.0f}%" if s.total else "0%")
        self.t_located.note.setText(tr("{n}장").format(n=f"{s.located:,}"))
        month = [tr("{m}월").format(m=m) for m in range(1, 13)]
        if y:
            self.titles["time"].setText(tr("{y}년 월별 사진 수").format(y=y))
            self.c_time.set_items([(month[i], n, ("month", f"{y}-{i + 1:02d}"), "") for i, n in enumerate(s.by_month)])
        else:
            self.titles["time"].setText(tr("연도별 사진 수"))
            self.c_time.set_items([(k, n, ("year", k), "") for k, n in s.by_year])
        self.c_places.set_items([(city_name(k), n, ("city", k), "") for k, n in s.cities[:TOP_N]])
        self.c_countries.set_items([(geo.country_name(k), n, ("country", k), "") for k, n in s.countries[:5]])
        self.c_cameras.set_items([(k, n, ("camera", k), "") for k, n in s.cameras[:5]])
        self.c_hour.set_items([(str(h), n, None, tr("{a}시 – {b}시").format(a=h, b=h + 1)) for h, n in enumerate(s.by_hour)])
        self.c_week.set_items([(tr(WEEKDAYS[i]), n, None, "") for i, n in enumerate(s.by_weekday)])
        self.cards["places"].setVisible(bool(s.cities))
        self.cards["countries"].setVisible(len(s.countries) > 1)      # 한 나라뿐이면 비교할 것이 없다
        self.cards["cameras"].setVisible(bool(s.cameras))
        self.cards["hour"].setVisible(s.timed > 0)

    def _on_click(self, key: tuple) -> None:
        """막대를 누르면 그 사진들을 사진첩에서 보여 준다 (연도를 골랐으면 그 해 것만)."""
        kind, value = key
        y = self.year.currentData() or ""
        if not y or kind == "month":
            self.showInLibrary.emit(kind, value, "")
            return
        from .library import in_group
        name = {"city": city_name, "country": geo.country_name}.get(kind, str)(value)
        paths = frozenset(p.path for p in self._photos if in_group(p, kind, value))
        self.showInLibrary.emit("paths", paths, f"{name}  ·  " + tr("{y}년").format(y=y))

    def export(self) -> None:
        y = self.year.currentData() or ""
        base = os.path.join(str(self.settings.value("last_dir", os.path.expanduser("~"))),
                            tr("사진목록") + (f"_{y}" if y else "") + ".csv")
        path, _ = QFileDialog.getSaveFileName(self, tr("목록 저장"), base, "CSV (*.csv)")
        if not path:
            return
        try:
            export_csv(sorted(self._photos, key=lambda p: p.taken), self.marks, path)
        except OSError as e:
            QMessageBox.warning(self, "PicSwift", tr("저장하지 못했습니다:\n{err}").format(err=e))
            return
        QMessageBox.information(self, "PicSwift", tr("{n}장의 목록을 저장했습니다.").format(n=f"{len(self._photos):,}"))

    def apply_theme(self) -> None:
        c = theme.colors()
        self.setStyleSheet(
            page_style(c) + f"#card{{background:{c['base']};border:1px solid {c['strip_border']};border-radius:10px;}}"
            f"#big{{font-size:28px;font-weight:600;color:{c['text']};}}#cardtitle{{font-weight:600;color:{c['text']};}}")
        self.update()
