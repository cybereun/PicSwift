"""사진 격자: 날짜별 묶음, 여러 장 선택, 키보드 이동. 보이는 칸만 그려서 수만 장도 가볍다 (v1.4)."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDrag, QKeySequence, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractScrollArea, QApplication, QToolTip

from . import theme
from .i18n import tr
from .library import Photo
from .ratings import EMPTY, LABEL_COLOR, Mark
from .thumbs import Thumbs

GAP = 6
SIDE_PAD = 14
HEADER_H = 40
NAME_H = 22
MIN_CELL, MAX_CELL = 90, 340


@dataclass
class _Row:
    y: int
    h: int
    title: str = ""              # 비어 있지 않으면 묶음 제목 줄
    first: int = 0               # 이 줄(또는 묶음)의 첫 사진 번호
    count: int = 0


def cover_rect(pw: float, ph: float, target: QRectF) -> QRectF:
    """그림(pw×ph)에서 target 비율로 가운데를 잘라 쓸 영역."""
    k = max(target.width() / pw, target.height() / ph)
    w, h = target.width() / k, target.height() / k
    return QRectF((pw - w) / 2, (ph - h) / 2, w, h)


class PhotoGrid(QAbstractScrollArea):
    opened = Signal(int)                 # 더블클릭 / Enter
    selectionChanged = Signal()
    menuRequested = Signal(QPoint)       # 화면 좌표
    cellSizeChanged = Signal(int)        # Ctrl+휠

    def __init__(self, thumbs: Thumbs, parent=None):
        super().__init__(parent)
        self.thumbs = thumbs
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.setFocusPolicy(Qt.StrongFocus)
        self.viewport().setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.photos: list[Photo] = []
        self.marks: dict[str, Mark] = {}
        self.selected: set[int] = set()
        self.current = -1
        self.show_names = False
        self.message = ""
        self.cell = 170
        self._anchor = -1
        self._hover = -1
        self._groups: list[tuple[str, int, int]] = []        # (제목, 첫 번호, 장수)
        self._rows: list[_Row] = []
        self._ys: list[int] = []
        self._cols = 1
        self._w = self.cell                                  # 실제 칸 너비 (줄을 꽉 채우게 늘린 값)
        self._press: QPoint | None = None
        self._press_item = -1
        self._band: QRect | None = None                      # 빈 곳에서 끌어 고르기 (내용 좌표)
        self._timer = QTimer(self, singleShot=True, interval=40)
        self._timer.timeout.connect(self._load_visible)
        thumbs.ready.connect(self._on_thumb)
        self.verticalScrollBar().valueChanged.connect(lambda _v: self._timer.start())

    # ------------------------------------------------------------ 내용
    def set_photos(self, photos: list[Photo], groups: list[tuple[str, int, int]], marks: dict[str, Mark],
                   keep: bool = False) -> None:
        """keep=True 면 선택과 스크롤 위치를 유지 (색인이 갱신될 때)."""
        old_sel = {self.photos[i].path for i in self.selected} if keep else set()
        old_cur = self.photos[self.current].path if keep and 0 <= self.current < len(self.photos) else ""
        scroll = self.verticalScrollBar().value() if keep else 0
        self.photos, self._groups, self.marks = photos, groups, marks
        self.selected = {i for i, p in enumerate(photos) if p.path in old_sel} if old_sel else set()
        self.current = next((i for i, p in enumerate(photos) if p.path == old_cur), -1) if old_cur else -1
        self._anchor, self._hover = self.current, -1
        self._layout()
        self.verticalScrollBar().setValue(scroll)
        self.viewport().update()
        self._timer.start()
        self.selectionChanged.emit()

    def set_marks(self, marks: dict[str, Mark]) -> None:
        self.marks.update(marks)
        self.viewport().update()

    def set_cell(self, size: int) -> None:
        size = max(MIN_CELL, min(MAX_CELL, size))
        if size == self.cell:
            return
        keep = self.current if self.current >= 0 else self._first_visible()
        self.cell = size
        self._layout()
        if keep >= 0:
            self.ensure_visible(keep, center=True)
        self.viewport().update()
        self._timer.start()

    def selected_photos(self) -> list[Photo]:
        return [self.photos[i] for i in sorted(self.selected)]

    def select_only(self, i: int) -> None:
        self.current = self._anchor = i
        self.selected = {i} if 0 <= i < len(self.photos) else set()
        self._changed()

    def clear_selection(self) -> None:
        self.selected = set()
        self._changed()

    def select_all(self) -> None:
        self.selected = set(range(len(self.photos)))
        self._changed()

    def _changed(self) -> None:
        self.viewport().update()
        self.selectionChanged.emit()

    # ------------------------------------------------------------ 배치
    def _layout(self) -> None:
        width = max(MIN_CELL, self.viewport().width() - SIDE_PAD * 2)
        self._cols = max(1, (width + GAP) // (self.cell + GAP))
        self._w = min((width - GAP * (self._cols - 1)) // self._cols, int(self.cell * 1.6))
        row_h = self._w + (NAME_H if self.show_names else 0) + GAP
        rows, y = [], 8
        for title, first, count in self._groups:
            if title:
                rows.append(_Row(y, HEADER_H, title, first, count))
                y += HEADER_H
            for a in range(first, first + count, self._cols):
                rows.append(_Row(y, row_h, "", a, min(self._cols, first + count - a)))
                y += row_h
            y += 6
        self._rows, self._ys = rows, [r.y for r in rows]
        sb = self.verticalScrollBar()
        page = self.viewport().height()
        sb.setRange(0, max(0, y + 10 - page))
        sb.setPageStep(page)
        sb.setSingleStep(max(30, self._w // 2))

    def _visible_rows(self, margin: int = 0) -> list[_Row]:
        top = self.verticalScrollBar().value() - margin
        bottom = top + self.viewport().height() + margin * 2
        i = max(0, bisect_right(self._ys, top) - 1)
        out = []
        while i < len(self._rows) and self._rows[i].y < bottom:
            if self._rows[i].y + self._rows[i].h > top:
                out.append(self._rows[i])
            i += 1
        return out

    def _first_visible(self) -> int:
        return next((r.first for r in self._visible_rows() if not r.title), -1)

    def _row_of(self, i: int) -> int:
        """사진 번호 → 줄 번호."""
        lo, hi = 0, len(self._rows)
        while lo < hi:
            mid = (lo + hi) // 2
            r = self._rows[mid]
            if r.first > i or (r.title and r.first == i):
                if r.title and r.first == i:
                    return mid + 1
                hi = mid
            elif not r.title and r.first <= i < r.first + r.count:
                return mid
            else:
                lo = mid + 1
        return -1

    def item_rect(self, i: int) -> QRect:
        """내용 좌표."""
        k = self._row_of(i)
        if k < 0:
            return QRect()
        r = self._rows[k]
        return QRect(SIDE_PAD + (i - r.first) * (self._w + GAP), r.y, self._w, r.h - GAP)

    def item_at(self, pos: QPoint) -> int:
        y = pos.y() + self.verticalScrollBar().value()
        k = bisect_right(self._ys, y) - 1
        if k < 0 or self._rows[k].title:
            return -1
        r = self._rows[k]
        c, rest = divmod(pos.x() - SIDE_PAD, self._w + GAP)
        return r.first + c if 0 <= c < r.count and rest < self._w and y < r.y + r.h - GAP else -1

    def _header_at(self, pos: QPoint) -> _Row | None:
        y = pos.y() + self.verticalScrollBar().value()
        k = bisect_right(self._ys, y) - 1
        return self._rows[k] if k >= 0 and self._rows[k].title and y < self._rows[k].y + HEADER_H else None

    def ensure_visible(self, i: int, center: bool = False) -> None:
        r = self.item_rect(i)
        if r.isNull():
            return
        sb, page = self.verticalScrollBar(), self.viewport().height()
        if center:
            sb.setValue(r.center().y() - page // 2)
        elif r.top() < sb.value() + 8:
            sb.setValue(r.top() - 8)
        elif r.bottom() > sb.value() + page - 8:
            sb.setValue(r.bottom() - page + 8)

    # ------------------------------------------------------------ 썸네일
    def _load_visible(self) -> None:
        if not self.isVisible():
            return
        want: list[Photo] = []
        for margin in (0, self.viewport().height() // 2):     # 보이는 것 먼저, 그다음 위아래 여유분
            for r in self._visible_rows(margin):
                if not r.title:
                    want += self.photos[r.first:r.first + r.count]
        self.thumbs.want(want)

    def _on_thumb(self, _path: str) -> None:
        if self.isVisible():
            self.viewport().update()

    # ------------------------------------------------------------ 그리기
    def paintEvent(self, _e) -> None:
        p = QPainter(self.viewport())
        c = theme.colors()
        p.fillRect(self.viewport().rect(), QColor(c["canvas"]))
        if not self.photos:
            p.setPen(QColor(c["message"]))
            f = p.font()
            f.setPointSizeF(f.pointSizeF() + 2)
            p.setFont(f)
            p.drawText(self.viewport().rect().adjusted(20, 20, -20, -20), Qt.AlignCenter | Qt.TextWordWrap, self.message)
            return
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        top = self.verticalScrollBar().value()
        for r in self._visible_rows():
            if r.title:
                self._paint_header(p, r, top, c)
                continue
            for k in range(r.count):
                i = r.first + k
                self._paint_cell(p, i, QRect(SIDE_PAD + k * (self._w + GAP), r.y - top, self._w, self._w), c)
        if self._band is not None:
            hi = QColor(c["highlight"])
            p.setPen(QPen(hi, 1))
            hi.setAlpha(45)
            p.setBrush(hi)
            p.drawRect(self._band.normalized().translated(0, -top))

    def _paint_header(self, p: QPainter, r: _Row, top: int, c: dict) -> None:
        box = QRect(SIDE_PAD, r.y - top, self.viewport().width() - SIDE_PAD * 2, HEADER_H - 6)
        p.save()
        f = p.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() + 1)
        p.setFont(f)
        p.setPen(QColor(c["text"]))
        p.drawText(box, Qt.AlignLeft | Qt.AlignBottom, r.title)
        x = box.x() + p.fontMetrics().horizontalAdvance(r.title) + 10
        f.setBold(False)
        f.setPointSizeF(f.pointSizeF() - 1)
        p.setFont(f)
        p.setPen(QColor(c["muted"]))
        p.drawText(box.adjusted(x - box.x(), 0, 0, 0), Qt.AlignLeft | Qt.AlignBottom, tr("{n}장").format(n=r.count))
        p.restore()

    def _paint_cell(self, p: QPainter, i: int, cell: QRect, c: dict) -> None:
        photo = self.photos[i]
        selected = i in self.selected
        box = QRectF(cell).adjusted(5, 5, -5, -5) if selected else QRectF(cell)
        path = QPainterPath()
        path.addRoundedRect(box, 6, 6)
        pm = self.thumbs.get(photo)
        p.fillPath(path, QColor(c["placeholder"]))
        if pm is not None and not pm.isNull():
            p.save()
            p.setClipPath(path)
            p.drawPixmap(box, pm, cover_rect(pm.width(), pm.height(), box))
            p.restore()
        elif pm is not None:                                  # 읽을 수 없는 파일
            p.setPen(QColor(c["muted"]))
            p.drawText(box, Qt.AlignCenter | Qt.TextWordWrap, tr("미리보기 없음") + "\n" + photo.name)
        if selected or i == self._hover or (i == self.current and self.hasFocus()):
            col = QColor(c["highlight"] if selected or i == self.current else c["hover_border"])
            p.setPen(QPen(col, 3 if selected else 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(cell).adjusted(1.5, 1.5, -1.5, -1.5), 7, 7)
        if selected or i == self._hover:
            self._paint_check(p, self._check_rect(cell), selected, c)
        self._paint_badges(p, box, photo)
        if self.show_names:
            p.setPen(QColor(c["text"]))
            r = QRect(cell.x(), cell.bottom() + 3, cell.width(), NAME_H)
            p.drawText(r, Qt.AlignHCenter | Qt.AlignTop, p.fontMetrics().elidedText(photo.name, Qt.ElideMiddle, r.width()))

    @staticmethod
    def _check_rect(cell: QRect) -> QRect:
        return QRect(cell.x() + 9, cell.y() + 9, 22, 22)

    @staticmethod
    def _paint_check(p: QPainter, r: QRect, on: bool, c: dict) -> None:
        p.setPen(QPen(QColor("#ffffff"), 1.6))
        p.setBrush(QColor(c["highlight"]) if on else QColor(0, 0, 0, 90))
        p.drawEllipse(r)
        if on:
            p.setPen(QPen(QColor("#ffffff"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            x, y = r.x(), r.y()
            p.drawPolyline([QPointF(x + 6, y + 11.5), QPointF(x + 9.8, y + 15), QPointF(x + 16, y + 7.5)])

    def _paint_badges(self, p: QPainter, box: QRectF, photo: Photo) -> None:
        m = self.marks.get(photo.path, EMPTY)
        if m.label:
            p.setPen(QPen(QColor(0, 0, 0, 120), 1))
            p.setBrush(QColor(LABEL_COLOR.get(m.label, "#888")))
            p.drawEllipse(QRectF(box.right() - 20, box.top() + 8, 12, 12))
        if m.rating:
            f = p.font()
            old = p.font()
            f.setPixelSize(12)
            p.setFont(f)
            text = "★" * m.rating
            w = p.fontMetrics().horizontalAdvance(text) + 10
            tag = QRectF(box.left() + 6, box.bottom() - 24, w, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 165))
            p.drawRoundedRect(tag, 5, 5)
            p.setPen(QColor(theme.DARK["star"]))
            p.drawText(tag, Qt.AlignCenter, text)
            p.setFont(old)
        if photo.located:                                     # 위치 핀
            draw_pin(p, QPointF(box.right() - 13, box.bottom() - 7), 13)

    # ------------------------------------------------------------ 마우스
    def mousePressEvent(self, e) -> None:
        pos = e.position().toPoint()
        i = self.item_at(pos)
        mods = e.modifiers()
        self._press, self._press_item = None, -1
        if e.button() == Qt.RightButton:
            if i >= 0 and i not in self.selected:
                self.select_only(i)
            return
        if e.button() != Qt.LeftButton:
            return
        if i < 0:
            head = self._header_at(pos)
            if head is not None:                              # 묶음 제목 클릭 = 그날 사진 모두 고르기/풀기
                group = set(range(head.first, head.first + head.count))
                self.selected = self.selected - group if group <= self.selected else self.selected | group
                self._changed()
                return
            if not mods & (Qt.ControlModifier | Qt.ShiftModifier):
                self.clear_selection()
            self._press = pos
            return
        on_check = self._check_rect(self.item_rect(i).translated(0, -self.verticalScrollBar().value())).contains(pos)
        if mods & Qt.ShiftModifier and self._anchor >= 0:
            self.selected = set(range(min(self._anchor, i), max(self._anchor, i) + 1))
            self.current = i
        elif mods & Qt.ControlModifier or on_check:
            self.selected ^= {i}
            self.current = self._anchor = i
        else:
            self._press, self._press_item = pos, i
            self.current = self._anchor = i
            if i not in self.selected:
                self.selected = {i}
        self._changed()

    def mouseMoveEvent(self, e) -> None:
        pos = e.position().toPoint()
        if e.buttons() & Qt.LeftButton and self._press is not None:
            if self._band is None and (pos - self._press).manhattanLength() < QApplication.startDragDistance():
                return
            if self._press_item >= 0:
                self._press = None
                self._start_drag()
                return
            top = self.verticalScrollBar().value()
            if self._band is None:
                self._band = QRect(self._press + QPoint(0, top), self._press + QPoint(0, top))
            self._band.setBottomRight(pos + QPoint(0, top))
            self._select_band()
            if pos.y() < 0 or pos.y() > self.viewport().height():
                self.verticalScrollBar().setValue(top + (30 if pos.y() > 0 else -30))
            return
        i = self.item_at(pos)
        if i != self._hover:
            self._hover = i
            self.viewport().update()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self._press_item >= 0 and self._press is not None:
            if len(self.selected) > 1:                        # 여러 장 선택 중 한 장을 눌렀다 뗌 → 그 장만
                self.selected = {self._press_item}
                self._changed()
        self._press, self._press_item = None, -1
        if self._band is not None:
            self._band = None
            self.viewport().update()

    def _select_band(self) -> None:
        band = self._band.normalized()
        hit = set()
        k = max(0, bisect_right(self._ys, band.top()) - 1)
        while k < len(self._rows) and self._rows[k].y <= band.bottom():
            r = self._rows[k]
            if not r.title:
                hit.update(i for i in range(r.first, r.first + r.count) if self.item_rect(i).intersects(band))
            k += 1
        if hit != self.selected:
            self.selected = hit
            self.selectionChanged.emit()
        self.viewport().update()

    def _start_drag(self) -> None:
        """고른 사진을 탐색기·메신저 등으로 끌어다 놓기 (항상 복사)."""
        photos = self.selected_photos()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(p.path) for p in photos])
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm = self.thumbs.get(photos[0]) if photos else None
        if isinstance(pm, QPixmap) and not pm.isNull():
            drag.setPixmap(pm.scaled(90, 90, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        drag.exec(Qt.CopyAction)

    def mouseDoubleClickEvent(self, e) -> None:
        i = self.item_at(e.position().toPoint())
        if e.button() == Qt.LeftButton and i >= 0:
            self._press = None
            self.opened.emit(i)

    def contextMenuEvent(self, e) -> None:
        if self.selected:
            self.menuRequested.emit(e.globalPos())

    def leaveEvent(self, _e) -> None:
        self._hover = -1
        self.viewport().update()

    def wheelEvent(self, e) -> None:
        if e.modifiers() & Qt.ControlModifier:
            self.set_cell(self.cell + (20 if e.angleDelta().y() > 0 else -20))
            self.cellSizeChanged.emit(self.cell)
            e.accept()
            return
        super().wheelEvent(e)

    def viewportEvent(self, e) -> bool:
        if e.type() == QEvent.ToolTip:
            i = self.item_at(e.pos())
            if i >= 0:
                p = self.photos[i]
                lines = [p.name, p.taken[:16] + ("" if p.source != "file" else "  " + tr("(파일 날짜)"))]
                if p.place.country:
                    lines.append(p.place.label())
                if p.camera:
                    lines.append(p.camera)
                QToolTip.showText(e.globalPos(), "\n".join(lines), self.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(e)

    # ------------------------------------------------------------ 키보드
    def keyPressEvent(self, e) -> None:
        k, n = e.key(), len(self.photos)
        if not n:
            super().keyPressEvent(e)
            return
        if e.matches(QKeySequence.SelectAll):
            self.select_all()
            return
        if k in (Qt.Key_Return, Qt.Key_Enter) and self.current >= 0:
            self.opened.emit(self.current)
            return
        if k == Qt.Key_Escape:
            self.clear_selection()
            return
        if k == Qt.Key_Space and self.current >= 0:
            self.selected ^= {self.current}
            self._changed()
            return
        cur = self.current
        page = max(1, self.viewport().height() // (self._w + GAP)) * self._cols
        to = {Qt.Key_Left: cur - 1, Qt.Key_Right: cur + 1, Qt.Key_Home: 0, Qt.Key_End: n - 1,
              Qt.Key_PageUp: cur - page, Qt.Key_PageDown: cur + page,
              Qt.Key_Up: self._vertical(cur, -1), Qt.Key_Down: self._vertical(cur, 1)}.get(k)
        if to is None:
            super().keyPressEvent(e)
            return
        to = max(0, min(n - 1, to)) if cur >= 0 else 0
        if e.modifiers() & Qt.ShiftModifier and self._anchor >= 0:
            self.current = to
            self.selected = set(range(min(self._anchor, to), max(self._anchor, to) + 1))
            self._changed()
        else:
            self.select_only(to)
        self.ensure_visible(to)

    def _vertical(self, i: int, d: int) -> int:
        """위/아래 줄의 같은 칸 (묶음 제목은 건너뛰고, 짧은 줄이면 마지막 칸)."""
        k = self._row_of(i)
        if k < 0:
            return 0
        col = i - self._rows[k].first
        k += d
        while 0 <= k < len(self._rows) and self._rows[k].title:
            k += d
        if not 0 <= k < len(self._rows):
            return i
        r = self._rows[k]
        return r.first + min(col, r.count - 1)

    # ------------------------------------------------------------ 기타
    def resizeEvent(self, _e) -> None:
        keep = self._first_visible()
        self._layout()
        if keep > 0 and self.verticalScrollBar().value():
            self.ensure_visible(keep)
        self._timer.start()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._timer.start()


def draw_pin(p: QPainter, tip: QPointF, h: float, color: QColor | None = None) -> None:
    """위치 핀. tip = 뾰족한 끝."""
    r = h * 0.36
    c = QPointF(tip.x(), tip.y() - h + r)
    path = QPainterPath(tip)
    path.cubicTo(QPointF(tip.x() - r * 0.5, tip.y() - h * 0.3), QPointF(c.x() - r, c.y() + r * 0.8), QPointF(c.x() - r, c.y()))
    path.arcTo(QRectF(c.x() - r, c.y() - r, r * 2, r * 2), 180, -180)
    path.cubicTo(QPointF(c.x() + r, c.y() + r * 0.8), QPointF(tip.x() + r * 0.5, tip.y() - h * 0.3), tip)
    p.save()
    p.setPen(QPen(QColor(255, 255, 255, 230), max(1.0, h * 0.07)))
    p.setBrush(color or QColor("#e5484d"))
    p.drawPath(path)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(c, r * 0.38, r * 0.38)
    p.restore()
