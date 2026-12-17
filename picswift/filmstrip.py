"""하단 썸네일 필름스트립 + 보이는 칸만 만드는 백그라운드 썸네일 로더."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QPoint, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QListView, QListWidget, QListWidgetItem,
                               QStyle, QStyledItemDelegate)

from .loader import decode_thumbnail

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
            p.setPen(QPen(QColor(66, 133, 244) if selected else QColor(90, 92, 98), 2.5 if selected else 1.5))
            p.setBrush(QColor(66, 133, 244, 40) if selected else Qt.NoBrush)
            p.drawRoundedRect(r, 6, 6)
        icon = index.data(Qt.DecorationRole)
        if isinstance(icon, QIcon):
            pm = icon.pixmap(QSize(THUMB, THUMB))
            size = pm.deviceIndependentSize().toSize()
            x = r.x() + (r.width() - size.width()) // 2
            y = r.y() + (r.height() - size.height()) // 2
            p.drawPixmap(x, y, pm)
        p.restore()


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
        self.setStyleSheet(
            "QListWidget{background:#1b1c1f;border:0;border-top:1px solid #333;padding-top:2px;}"
            f"QScrollBar:horizontal{{height:{SCROLLBAR}px;background:transparent;margin:0 4px;}}"
            "QScrollBar::handle:horizontal{background:#55575d;border-radius:4px;min-width:40px;}"
            "QScrollBar::handle:horizontal:hover{background:#6c6e75;}"
            "QScrollBar::add-line,QScrollBar::sub-line{width:0;}"
            "QScrollBar::add-page,QScrollBar::sub-page{background:none;}")

        self._files: list[str] = []
        self._index: dict[str, int] = {}
        self._cache: dict[str, QIcon] = {}
        self._pending: set[str] = set()
        self._placeholder = self._make_placeholder()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)  # 본 이미지 디코딩보다 우선하지 않게 적게
        self._sig = _Sig()
        self._sig.done.connect(self._on_thumb)
        self._timer = QTimer(self, singleShot=True, interval=50)
        self._timer.timeout.connect(self._load_visible)
        self.horizontalScrollBar().valueChanged.connect(lambda _v: self._timer.start())
        self.itemClicked.connect(lambda it: self.activated.emit(self.row(it)))

    # ------------------------------------------------------------ 외부 API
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
        p.setBrush(QColor(52, 53, 58))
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
