"""하단 썸네일 필름스트립 + 보이는 칸만 만드는 백그라운드 썸네일 로더."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QPoint, QRect, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QListView, QListWidget, QListWidgetItem,
                               QStyle, QStyledItemDelegate)

from . import theme
from .loader import decode_thumbnail
from .ratings import EMPTY, LABEL_COLOR, Mark

MARK_ROLE = Qt.UserRole + 1   # 항목별 Mark (별점·라벨 배지)
THUMB = 96                 # 썸네일 최대 변 (논리 픽셀)
CELL = QSize(THUMB + 12, THUMB + 12)
SCROLLBAR = 8
MARGIN_ITEMS = 6           # 보이는 범위 양옆으로 미리 만들 개수
MAX_CACHE = 3000           # 썸네일 캐시 상한(개수) — 96px 기준 약 100MB 이하


class _Sig(QObject):
    done = Signal(str, QImage)


class _ThumbJob(QRunnable):
    def __init__(self, path: str, size: int, sig: _Sig):
        super().__init__()
        self.path, self.size, self.sig = path, size, sig

    def run(self) -> None:
        self.sig.done.emit(self.path, decode_thumbnail(self.path, self.size))


class _ThumbDelegate(QStyledItemDelegate):
    """셀 가운데 썸네일 + 선택/호버 테두리만 그린다 (텍스트 영역 없음)."""

    def sizeHint(self, _option, _index) -> QSize:
        return CELL

    def paint(self, p: QPainter, opt, index) -> None:
        r = opt.rect.adjusted(3, 3, -3, -3)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        selected = bool(opt.state & QStyle.State_Selected)
        if selected or opt.state & QStyle.State_MouseOver:
            hi = theme.qcolor("highlight")
            p.setPen(QPen(hi if selected else theme.qcolor("hover_border"), 2.5 if selected else 1.5))
            fill = QColor(hi)
            fill.setAlpha(40)
            p.setBrush(fill if selected else Qt.NoBrush)
            p.drawRoundedRect(r, 6, 6)
        icon = index.data(Qt.DecorationRole)
        if isinstance(icon, QIcon):
            pm = icon.pixmap(QSize(THUMB, THUMB))
            size = pm.deviceIndependentSize().toSize()
            x = r.x() + (r.width() - size.width()) // 2
            y = r.y() + (r.height() - size.height()) // 2
            p.drawPixmap(x, y, pm)
        mark = index.data(MARK_ROLE)
        if isinstance(mark, Mark) and not mark.empty():
            self._paint_mark(p, r, mark)
        p.restore()

    @staticmethod
    def _paint_mark(p: QPainter, r, mark: Mark) -> None:
        if mark.label:
            p.setPen(QPen(QColor(0, 0, 0, 120), 1))
            p.setBrush(QColor(LABEL_COLOR.get(mark.label, "#888")))
            p.drawEllipse(r.right() - 17, r.top() + 5, 12, 12)
        if mark.rating:
            text = "★" * mark.rating
            f = p.font()
            f.setPixelSize(11)
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance(text) + 8
            box = QRect(r.center().x() - w // 2, r.bottom() - 19, w, 16)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 160))
            p.drawRoundedRect(box, 5, 5)
            p.setPen(QColor(theme.DARK["star"]))
            p.drawText(box, Qt.AlignCenter, text)


class Filmstrip(QListWidget):
    activated = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.ListMode)
        self.setFlow(QListView.LeftToRight)
        self.setItemDelegate(_ThumbDelegate(self))
        self.setMouseTracking(True)
        self.setWrapping(False)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setIconSize(QSize(THUMB, THUMB))
        self.setSpacing(0)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.NoFocus)  # 키보드는 계속 캔버스/창 단축키로
        self.setFixedHeight(CELL.height() + SCROLLBAR + 6)

        self._files: list[str] = []
        self._index: dict[str, int] = {}
        self._cache: dict[str, QIcon] = {}
        self._pending: set[str] = set()
        self._marks: dict[str, Mark] = {}
        self.apply_theme()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)  # 본 이미지 디코딩보다 우선하지 않게 적게
        self._sig = _Sig()
        self._sig.done.connect(self._on_thumb)
        self._timer = QTimer(self, singleShot=True, interval=50)
        self._timer.timeout.connect(self._load_visible)
        self.horizontalScrollBar().valueChanged.connect(lambda _v: self._timer.start())
        self.itemClicked.connect(lambda it: self.activated.emit(self.row(it)))

    def apply_theme(self) -> None:
        c = theme.colors()
        self.setStyleSheet(
            f"QListWidget{{background:{c['strip']};border:0;border-top:1px solid {c['strip_border']};padding-top:2px;}}"
            f"QScrollBar:horizontal{{height:{SCROLLBAR}px;background:transparent;margin:0 4px;}}"
            f"QScrollBar::handle:horizontal{{background:{c['scroll']};border-radius:4px;min-width:40px;}}"
            f"QScrollBar::handle:horizontal:hover{{background:{c['scroll_hover']};}}"
            "QScrollBar::add-line,QScrollBar::sub-line{width:0;}"
            "QScrollBar::add-page,QScrollBar::sub-page{background:none;}")
        old = getattr(self, "_placeholder", None)
        self._placeholder = self._make_placeholder()
        if old is not None:
            for i in range(self.count()):
                if self.item(i).icon().cacheKey() == old.cacheKey():
                    self.item(i).setIcon(self._placeholder)

    # ------------------------------------------------------------ 외부 API
    def set_marks(self, marks: dict[str, Mark]) -> None:
        self._marks = dict(marks)
        for i, p in enumerate(self._files):
            self.item(i).setData(MARK_ROLE, self._marks.get(p, EMPTY))

    def set_mark(self, path: str, mark: Mark) -> None:
        self._marks[path] = mark
        i = self._index.get(path)
        if i is not None:
            self.item(i).setData(MARK_ROLE, mark)

    def set_files(self, files: list[str], current: int = -1) -> None:
        if files == self._files:
            self.set_current(current)
            return
        self._files = list(files)
        self._index = {p: i for i, p in enumerate(self._files)}
        self._pool.clear()
        self._pending.clear()
        self.setUpdatesEnabled(False)
        self.clear()
        for p in self._files:
            it = QListWidgetItem(self._cache.get(p, self._placeholder), "")
            it.setToolTip(os.path.basename(p))
            it.setSizeHint(CELL)
            it.setData(MARK_ROLE, self._marks.get(p, EMPTY))
            self.addItem(it)
        self.setUpdatesEnabled(True)
        self.set_current(current)
        self._timer.start()

    def set_current(self, index: int) -> None:
        if not 0 <= index < self.count():
            self.clearSelection()
            return
        self.blockSignals(True)
        self.setCurrentRow(index)
        self.blockSignals(False)
        self.scrollToItem(self.item(index), QAbstractItemView.PositionAtCenter)
        self._timer.start()

    def remove(self, index: int) -> None:
        if 0 <= index < len(self._files):
            del self._files[index]
            self._index = {p: i for i, p in enumerate(self._files)}
            self.takeItem(index)

    def invalidate(self, path: str) -> None:
        self._cache.pop(path, None)
        i = self._index.get(path)
        if i is not None:
            self.item(i).setIcon(self._placeholder)
            self._request(path)

    def thumbnail_count(self) -> int:
        return len(self._cache)

    # ------------------------------------------------------------ 내부
    def _make_placeholder(self) -> QIcon:
        pm = QPixmap(THUMB, THUMB)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.qcolor("placeholder"))
        p.drawRoundedRect(8, 14, THUMB - 16, THUMB - 28, 6, 6)
        p.end()
        return QIcon(pm)

    def _visible_range(self) -> tuple[int, int]:
        if not self.count():
            return 0, -1
        y = self.viewport().height() // 2
        first = self.indexAt(QPoint(1, y)).row()
        last = self.indexAt(QPoint(self.viewport().width() - 2, y)).row()
        first = 0 if first < 0 else first
        last = self.count() - 1 if last < 0 else last
        return max(0, first - MARGIN_ITEMS), min(self.count() - 1, last + MARGIN_ITEMS)

    def _load_visible(self) -> None:
        if not self.isVisible():
            return
        first, last = self._visible_range()
        self._pool.clear()       # 화면 밖으로 지나간 대기 작업 취소
        self._pending.clear()    # (이미 실행 중인 작업 결과는 그대로 받아 캐시)
        for i in range(first, last + 1):
            path = self._files[i]
            if path in self._cache:
                if self.item(i).icon().cacheKey() == self._placeholder.cacheKey():
                    self.item(i).setIcon(self._cache[path])
            else:
                self._request(path)

    def _request(self, path: str) -> None:
        if path in self._pending:
            return
        self._pending.add(path)
        dpr = self.devicePixelRatioF()
        self._pool.start(_ThumbJob(path, round(THUMB * dpr), self._sig))

    def _on_thumb(self, path: str, img: QImage) -> None:
        self._pending.discard(path)
        if img.isNull():
            return
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(self.devicePixelRatioF())
        icon = QIcon(pm)
        if len(self._cache) >= MAX_CACHE:
            self._cache.pop(next(iter(self._cache)))
        self._cache[path] = icon
        i = self._index.get(path)
        if i is not None:
            self.item(i).setIcon(icon)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._timer.start()

    def wheelEvent(self, e) -> None:
        # 세로 휠 → 가로 스크롤 (필름스트립은 가로로만 움직인다)
        d = e.angleDelta().y() or e.angleDelta().x()
        sb = self.horizontalScrollBar()
        sb.setValue(sb.value() - d)
        e.accept()

    def wait(self) -> None:
        self._pool.waitForDone()
