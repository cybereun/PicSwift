"""ImageCanvas: 맞춤/확대/이동/자르기 선택/정보 오버레이/애니메이션 재생."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QImage, QMovie, QPainter, QPen, QPixmap)
from PySide6.QtWidgets import QWidget

MIN_ZOOM, MAX_ZOOM = 0.02, 32.0
ZOOM_STEP = 1.25
NEAREST_FROM = 4.0          # 400% 이상은 픽셀 그대로
BG = QColor(32, 33, 36)


class ImageCanvas(QWidget):
    zoomChanged = Signal(float)
    cropFinished = Signal(QRect)      # 이미지 좌표계
    cropModeChanged = Signal(bool)
    doubleClicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._img = QImage()
        self._pix = QPixmap()
        self._scaled: QPixmap | None = None    # 축소 보기용 캐시
        self._scaled_zoom = 0.0
        self._zoom = 1.0
        self._fit = True
        self._offset = QPointF(0, 0)           # 이미지 좌상단의 위젯 좌표
        self._drag_from: QPoint | None = None
        self._crop_mode = False
        self._crop_a: QPointF | None = None
        self._crop_b: QPointF | None = None
        self._movie: QMovie | None = None
        self.message = ""                      # 빈 화면/오류 안내
        self.overlay_lines: list[str] = []
        self.show_overlay = False

    # ------------------------------------------------------------ 이미지 설정
    def set_image(self, img: QImage, keep_view: bool = False) -> None:
        self._stop_movie()
        self._set_frame(img)
        self.message = ""
        if not keep_view or self._fit:
            self.fit()
        else:
            self._clamp_offset()
            self.update()

    def set_movie(self, path: str) -> bool:
        """애니메이션 GIF/WebP면 재생하고 True."""
        movie = QMovie(path)
        if not movie.isValid() or movie.frameCount() == 1:
            return False
        self._stop_movie()
        self._movie = movie
        movie.frameChanged.connect(self._on_frame)
        movie.start()
        return True

    def is_animated(self) -> bool:
        return self._movie is not None

    def clear(self, message: str = "") -> None:
        self._stop_movie()
        self._img, self._pix, self._scaled = QImage(), QPixmap(), None
        self.message = message
        self.update()

    def image(self) -> QImage:
        return self._img

    def _set_frame(self, img: QImage) -> None:
        self._img = img
        self._pix = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
        self._scaled = None

    def _on_frame(self, _n: int) -> None:
        if self._movie:
            first = self._img.isNull() or self._img.size() != self._movie.currentImage().size()
            self._set_frame(self._movie.currentImage())
            if first:
                self.fit()
            self.update()

    def _stop_movie(self) -> None:
        if self._movie:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None

    # ------------------------------------------------------------ 줌
    @property
    def zoom(self) -> float:
        return self._zoom

    def fit_zoom(self) -> float:
        if self._img.isNull():
            return 1.0
        w, h = self._img.width(), self._img.height()
        z = min(self.width() / w, self.height() / h)
        return min(z, 1.0)  # 작은 이미지는 확대하지 않음 (흐려짐 방지)

    def fit(self) -> None:
        self._fit = True
        self._set_zoom(self.fit_zoom(), None)

    def actual_size(self) -> None:
        self._fit = False
        self._set_zoom(1.0, None)

    def zoom_in(self) -> None:
        self._fit = False
        self._set_zoom(self._zoom * ZOOM_STEP, None)

    def zoom_out(self) -> None:
        self._fit = False
        self._set_zoom(self._zoom / ZOOM_STEP, None)

    def _set_zoom(self, z: float, anchor: QPointF | None) -> None:
        if self._img.isNull():
            self.update()
            return
        z = max(MIN_ZOOM, min(MAX_ZOOM, z))
        if anchor is None:
            anchor = QPointF(self.width() / 2, self.height() / 2)
        # 앵커 아래의 이미지 좌표를 고정
        img_pt = (anchor - self._offset) / self._zoom if self._zoom else QPointF()
        self._zoom = z
        if self._fit:
            self._center()
        else:
            self._offset = anchor - img_pt * z
            self._clamp_offset()
        self.zoomChanged.emit(z)
        self.update()

    def _center(self) -> None:
        w, h = self._img.width() * self._zoom, self._img.height() * self._zoom
        self._offset = QPointF((self.width() - w) / 2, (self.height() - h) / 2)

    def _clamp_offset(self) -> None:
        w, h = self._img.width() * self._zoom, self._img.height() * self._zoom
        x, y = self._offset.x(), self._offset.y()
        x = (self.width() - w) / 2 if w <= self.width() else min(0, max(self.width() - w, x))
        y = (self.height() - h) / 2 if h <= self.height() else min(0, max(self.height() - h, y))
        self._offset = QPointF(x, y)

    # ------------------------------------------------------------ 좌표 변환
    def to_image(self, p: QPointF) -> QPointF:
        return (p - self._offset) / self._zoom

    def to_widget(self, p: QPointF) -> QPointF:
        return p * self._zoom + self._offset

    # ------------------------------------------------------------ 자르기
    def set_crop_mode(self, on: bool) -> None:
        if self._img.isNull() and on:
            return
        self._crop_mode = on
        self._crop_a = self._crop_b = None
        self.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        self.cropModeChanged.emit(on)
        self.update()

    def crop_mode(self) -> bool:
        return self._crop_mode

    def crop_rect(self) -> QRect:
        if self._crop_a is None or self._crop_b is None:
            return QRect()
        a, b = self.to_image(self._crop_a), self.to_image(self._crop_b)
        r = QRectF(a, b).normalized().toAlignedRect()
        return r.intersected(self._img.rect())

    def commit_crop(self) -> None:
        r = self.crop_rect()
        self.set_crop_mode(False)
        if r.width() > 1 and r.height() > 1:
            self.cropFinished.emit(r)

    # ------------------------------------------------------------ 이벤트
    def resizeEvent(self, e) -> None:
        if self._fit:
            self._set_zoom(self.fit_zoom(), None)
        else:
            self._clamp_offset()
        super().resizeEvent(e)

    def wheelEvent(self, e) -> None:
        if self._img.isNull():
            return
        steps = e.angleDelta().y() / 120.0
        if steps == 0:
            return
        self._fit = False
        self._set_zoom(self._zoom * (ZOOM_STEP ** steps), e.position())

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            if self._crop_mode:
                self._crop_a = self._crop_b = e.position()
            else:
                self._drag_from = e.position().toPoint()
                self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._crop_mode and self._crop_a is not None and e.buttons() & Qt.LeftButton:
            self._crop_b = e.position()
            self.update()
        elif self._drag_from is not None:
            d = e.position().toPoint() - self._drag_from
            self._drag_from = e.position().toPoint()
            self._offset += QPointF(d)
            self._clamp_offset()
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self._drag_from is not None:
            self._drag_from = None
            self.setCursor(Qt.ArrowCursor)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if not self._crop_mode:
            self.doubleClicked.emit()

    def keyPressEvent(self, e) -> None:
        if self._crop_mode and e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.commit_crop()
        elif self._crop_mode and e.key() == Qt.Key_Escape:
            self.set_crop_mode(False)
        else:
            super().keyPressEvent(e)

    # ------------------------------------------------------------ 그리기
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), BG)
        if self._pix.isNull():
            self._paint_message(p)
            return
        target = QRectF(self._offset, QSize(self._pix.width(), self._pix.height()) * self._zoom)
        if self._img.hasAlphaChannel():
            self._paint_checker(p, target.intersected(QRectF(self.rect())))
        if self._zoom < 1.0:
            p.drawPixmap(target.topLeft(), self._scaled_pixmap())
        else:
            smooth = self._zoom < NEAREST_FROM
            p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)
            visible = target.intersected(QRectF(self.rect()))
            src = QRectF(self.to_image(visible.topLeft()), self.to_image(visible.bottomRight()))
            p.drawPixmap(visible, self._pix, src)
        if self._crop_mode:
            self._paint_crop(p, target)
        if self.show_overlay and self.overlay_lines:
            self._paint_overlay(p)

    def _scaled_pixmap(self) -> QPixmap:
        if self._scaled is None or abs(self._scaled_zoom - self._zoom) > 1e-6:
            dpr = self.devicePixelRatioF()
            size = QSize(max(1, round(self._pix.width() * self._zoom * dpr)),
                         max(1, round(self._pix.height() * self._zoom * dpr)))
            self._scaled = self._pix.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            self._scaled.setDevicePixelRatio(dpr)
            self._scaled_zoom = self._zoom
        return self._scaled

    def _paint_checker(self, p: QPainter, r: QRectF) -> None:
        tile = 10
        light, dark = QColor(70, 70, 74), QColor(50, 50, 54)
        p.save()
        p.setClipRect(r)
        p.fillRect(r, dark)
        x0, y0 = int(r.left()) // tile * tile, int(r.top()) // tile * tile
        for y in range(y0, int(r.bottom()) + tile, tile):
            for x in range(x0 + ((y // tile) % 2) * tile, int(r.right()) + tile, tile * 2):
                p.fillRect(x, y, tile, tile, light)
        p.restore()

    def _paint_crop(self, p: QPainter, target: QRectF) -> None:
        r = self.crop_rect()
        p.save()
        shade = QColor(0, 0, 0, 140)
        if r.isEmpty():
            p.fillRect(target, QColor(0, 0, 0, 60))
            hint = "드래그해서 자를 영역 선택  ·  Enter 적용  ·  Esc 취소"
            self._paint_badge(p, hint, QPoint(self.width() // 2, 30))
        else:
            wr = QRectF(self.to_widget(QPointF(r.topLeft())),
                        self.to_widget(QPointF(r.topLeft() + QPoint(r.width(), r.height()))))
            for part in (QRectF(target.left(), target.top(), target.width(), wr.top() - target.top()),
                         QRectF(target.left(), wr.bottom(), target.width(), target.bottom() - wr.bottom()),
                         QRectF(target.left(), wr.top(), wr.left() - target.left(), wr.height()),
                         QRectF(wr.right(), wr.top(), target.right() - wr.right(), wr.height())):
                if part.width() > 0 and part.height() > 0:
                    p.fillRect(part, shade)
            p.setPen(QPen(QColor(255, 255, 255), 1, Qt.DashLine))
            p.drawRect(wr)
            self._paint_badge(p, f"{r.width()} × {r.height()}  ·  Enter 적용", QPoint(self.width() // 2, 30))
        p.restore()

    def _paint_badge(self, p: QPainter, text: str, center: QPoint) -> None:
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() + 1)
        p.setFont(f)
        br = p.fontMetrics().boundingRect(text).adjusted(-12, -6, 12, 6)
        br.moveCenter(center)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(br, 8, 8)
        p.setPen(QColor(240, 240, 240))
        p.drawText(br, Qt.AlignCenter, text)

    def _paint_overlay(self, p: QPainter) -> None:
        p.save()
        fm = p.fontMetrics()
        w = max(fm.horizontalAdvance(s) for s in self.overlay_lines) + 24
        h = fm.height() * len(self.overlay_lines) + 16
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 160))
        p.drawRoundedRect(QRect(12, 12, w, h), 8, 8)
        p.setPen(QColor(235, 235, 235))
        for i, line in enumerate(self.overlay_lines):
            p.drawText(24, 20 + fm.ascent() + i * fm.height(), line)
        p.restore()

    def _paint_message(self, p: QPainter) -> None:
        text = self.message or "이미지를 여기로 끌어다 놓거나  Ctrl+O 로 여세요"
        p.setPen(QColor(150, 150, 155))
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() + 3)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, text)
