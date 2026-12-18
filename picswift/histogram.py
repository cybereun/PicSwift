"""히스토그램 위젯(정보 패널·레벨 대화상자)과 커브 편집 위젯."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import theme

CHANNEL_COLORS = {"r": QColor(235, 70, 70), "g": QColor(70, 200, 90), "b": QColor(80, 130, 250)}


def _hist_path(counts: list[int], rect: QRectF, peak: float) -> QPainterPath:
    path = QPainterPath(QPointF(rect.left(), rect.bottom()))
    step = rect.width() / 256
    for i, c in enumerate(counts):
        y = rect.bottom() - min(1.0, c / peak) * rect.height() if peak else rect.bottom()
        path.lineTo(rect.left() + (i + 0.5) * step, y)
    path.lineTo(rect.right(), rect.bottom())
    path.closeSubpath()
    return path


def _peak(hist: dict[str, list[int]]) -> float:
    """막대 높이 기준: 최댓값 대신 두 번째로 큰 칸 근처로 → 하늘 같은 단색 영역 하나가 전체를 납작하게 만들지 않게."""
    vals = sorted((v for k in ("r", "g", "b") for v in hist.get(k, [])[1:255]), reverse=True)
    return float(vals[min(len(vals) - 1, 8)]) * 1.1 if vals and vals[0] else 1.0


def paint_histogram(p: QPainter, rect: QRectF, hist: dict[str, list[int]], faint: bool = False) -> None:
    if not hist:
        return
    peak = _peak(hist)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    alpha = 45 if faint else 110
    p.setCompositionMode(QPainter.CompositionMode_Plus if theme.current() == "dark"
                         else QPainter.CompositionMode_Multiply)
    for key in ("r", "g", "b"):
        c = QColor(CHANNEL_COLORS[key])
        if theme.current() != "dark":   # 밝은 배경에서는 곱하기로 겹침 표현
            c = QColor(255 - (255 - c.red()) // 2, 255 - (255 - c.green()) // 2, 255 - (255 - c.blue()) // 2)
        c.setAlpha(alpha if theme.current() == "dark" else 255)
        p.setBrush(c)
        p.drawPath(_hist_path(hist[key], rect, peak))
    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    line = theme.qcolor("text")
    line.setAlpha(90 if faint else 170)
    p.setPen(QPen(line, 1))
    p.setBrush(Qt.NoBrush)
    p.drawPath(_hist_path(hist["l"], rect, peak))
    p.restore()


class HistogramWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.hist: dict[str, list[int]] = {}
        self.setMinimumHeight(90)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(256, 100)

    def set_histogram(self, hist: dict[str, list[int]]) -> None:
        self.hist = hist or {}
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.fillRect(r, theme.qcolor("base"))
        paint_histogram(p, r.adjusted(2, 4, -2, -2), self.hist)
        p.setPen(QPen(theme.qcolor("strip_border"), 1))
        p.drawRect(r)


class CurveEditor(QWidget):
    """조절점 편집: 클릭=추가, 끌기=이동, 우클릭/더블클릭=삭제. 양 끝점은 x 고정."""
    changed = Signal()
    HIT = 9

    def __init__(self, parent=None):
        super().__init__(parent)
        self.points: list[tuple[float, float]] = [(0.0, 0.0), (255.0, 255.0)]
        self.hist: dict[str, list[int]] = {}
        self.color = QColor()
        self._drag = -1
        self.setMinimumSize(300, 300)
        self.setMouseTracking(True)

    def sizeHint(self) -> QSize:
        return QSize(320, 320)

    def set_points(self, pts: list[tuple[float, float]]) -> None:
        self.points = sorted(pts)
        self.update()

    def _area(self) -> QRectF:
        side = min(self.width(), self.height()) - 16
        return QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)

    def _to_w(self, x: float, y: float) -> QPointF:
        a = self._area()
        return QPointF(a.left() + x / 255 * a.width(), a.bottom() - y / 255 * a.height())

    def _to_v(self, p: QPointF) -> tuple[float, float]:
        a = self._area()
        x = (p.x() - a.left()) / a.width() * 255
        y = (a.bottom() - p.y()) / a.height() * 255
        return min(255.0, max(0.0, x)), min(255.0, max(0.0, y))

    def _hit(self, pos: QPointF) -> int:
        for i, (x, y) in enumerate(self.points):
            w = self._to_w(x, y)
            if abs(w.x() - pos.x()) <= self.HIT and abs(w.y() - pos.y()) <= self.HIT:
                return i
        return -1

    def mousePressEvent(self, e) -> None:
        pos = e.position()
        i = self._hit(pos)
        if e.button() == Qt.RightButton:
            self._remove(i)
            return
        if e.button() != Qt.LeftButton:
            return
        if i < 0:
            x, y = self._to_v(pos)
            if any(abs(x - px) < 3 for px, _ in self.points):
                return
            self.points.append((x, y))
            self.points.sort()
            i = self.points.index((x, y))
            self.changed.emit()
        self._drag = i
        self.update()

    def mouseMoveEvent(self, e) -> None:
        if self._drag < 0:
            self.setCursor(Qt.PointingHandCursor if self._hit(e.position()) >= 0 else Qt.CrossCursor)
            return
        x, y = self._to_v(e.position())
        i, n = self._drag, len(self.points)
        if i == 0:
            x = min(x, self.points[1][0] - 1)
        elif i == n - 1:
            x = max(x, self.points[-2][0] + 1)
        else:
            x = min(max(x, self.points[i - 1][0] + 1), self.points[i + 1][0] - 1)
        self.points[i] = (x, y)
        self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, _e) -> None:
        self._drag = -1

    def mouseDoubleClickEvent(self, e) -> None:
        self._remove(self._hit(e.position()))

    def _remove(self, i: int) -> None:
        if 0 < i < len(self.points) - 1:      # 양 끝점은 지우지 않음
            del self.points[i]
            self.changed.emit()
            self.update()

    def paintEvent(self, _e) -> None:
        from .tone import curve_lut
        p = QPainter(self)
        p.fillRect(self.rect(), theme.qcolor("window"))
        a = self._area()
        p.fillRect(a, theme.qcolor("base"))
        paint_histogram(p, a, self.hist, faint=True)
        grid = theme.qcolor("strip_border")
        p.setPen(QPen(grid, 1))
        for k in (1, 2, 3):
            x = a.left() + a.width() * k / 4
            y = a.top() + a.height() * k / 4
            p.drawLine(QPointF(x, a.top()), QPointF(x, a.bottom()))
            p.drawLine(QPointF(a.left(), y), QPointF(a.right(), y))
        p.setPen(QPen(theme.qcolor("disabled"), 1, Qt.DashLine))
        p.drawLine(a.bottomLeft(), a.topRight())
        p.setRenderHint(QPainter.Antialiasing)
        lut = curve_lut(self.points)
        path = QPainterPath(self._to_w(0, lut[0]))
        for i in range(1, 256):
            path.lineTo(self._to_w(i, lut[i]))
        color = self.color if self.color.isValid() else theme.qcolor("text")
        p.setPen(QPen(color, 2))
        p.drawPath(path)
        p.setBrush(theme.qcolor("base"))
        for x, y in self.points:
            p.drawEllipse(self._to_w(x, y), 5, 5)
        p.setPen(QPen(grid, 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(a)
