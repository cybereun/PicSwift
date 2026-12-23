"""ImageCanvas: 맞춤/확대/이동/자르기 선택/정보 오버레이/애니메이션 재생."""
from __future__ import annotations

from PySide6.QtCore import QLineF, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QImage, QMovie, QPainter, QPen, QPixmap)
from PySide6.QtWidgets import QWidget

from . import edits, theme
from .i18n import N_, tr

MIN_ZOOM, MAX_ZOOM = 0.02, 32.0
ZOOM_STEP = 1.25
NEAREST_FROM = 4.0          # 400% 이상은 픽셀 그대로


class ImageCanvas(QWidget):
    zoomChanged = Signal(float)
    cropFinished = Signal(QRect)      # 이미지 좌표계
    cropModeChanged = Signal(bool)
    doubleClicked = Signal()
    # 주석 도구 (v1.2): 결과는 이미지 좌표
    annotateRect = Signal(QRect)
    annotateLine = Signal(QPointF, QPointF)
    annotatePoint = Signal(QPointF)
    toolChanged = Signal(str)   # "" = 도구 없음
    textEditRequested = Signal(int)   # 글상자 더블클릭 → 내용 수정 (v1.3.1)
    textsChanged = Signal()           # 글상자 이동·선택 변경
    wheelStep = Signal(int)           # 휠 = 사진 넘기기 (+1 다음, -1 이전)
    viewChanged = Signal()      # 줌/이동 (비교 보기 동기화, v1.3)

    TOOL_HINTS = {
        "mosaic": N_("가릴 영역을 드래그  ·  여러 번 가능  ·  Esc 끝내기"),
        "arrow": N_("시작점에서 끝점으로 드래그  ·  Esc 끝내기"),
        "text": N_("빈 곳 클릭 = 새 글상자  ·  끌기 = 이동  ·  더블클릭 = 수정  ·  Del = 삭제  ·  Esc 끝내기"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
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
        # 자르기 선택은 "이미지 좌표"로 저장 → 줌/이동해도 유지된다 (v1.1)
        self._crop_a: QPointF | None = None      # 고정점
        self._crop_b: QPointF | None = None      # 끌고 있는 점
        self._crop_ratio: float | None = None    # 가로/세로, None = 자유
        self._crop_move_from: QPointF | None = None
        self._tool = ""                          # "", "mosaic", "arrow", "text"
        # 휠 동작 (v1.3.1): 기본은 사진 넘기기, wheel_zoom 이 켜져 있거나 Ctrl+휠이면 확대/축소
        self.wheel_zoom = False
        self._wheel_acc = 0
        self._tool_a: QPointF | None = None
        self._tool_b: QPointF | None = None
        # 글상자 (v1.3.1): 텍스트 도구가 켜져 있는 동안은 사진에 새기지 않은 "떠 있는" 층.
        # 끌어 옮기고, 더블클릭으로 고치고, Del 로 지울 수 있다. 다른 편집·저장 때 사진에 합쳐진다.
        self.text_items: list[dict] = []
        self.text_sel = -1
        self._text_grab: QPointF | None = None   # 끌기 시작점과 글상자 원점의 차이
        self._movie: QMovie | None = None
        self.message = ""                      # 빈 화면/오류 안내
        self.overlay_lines: list[str] = []
        self.show_overlay = False
        self.caption = ""                      # 비교 보기 하단 이름표
        self.caption_color: QColor | None = None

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

    def stop_movie(self) -> None:
        self._stop_movie()

    def _stop_movie(self) -> None:
        if self._movie:
            self._movie.stop()
            self._movie.setFileName("")   # deleteLater() 전에 Windows 파일 핸들을 즉시 해제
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
        self.viewChanged.emit()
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

    # ------------------------------------------------------------ 보기 상태 (비교 동기화)
    def view_state(self) -> tuple[bool, float, float, float]:
        """(맞춤 여부, 표시 폭 px, 화면 중심의 정규화 이미지 좌표 cx, cy).
        해상도가 다른 두 이미지도 같은 부분이 같은 크기로 보이게 '표시 폭' 기준으로 맞춘다."""
        if self._img.isNull():
            return True, 0.0, 0.5, 0.5
        c = self.to_image(QPointF(self.width() / 2, self.height() / 2))
        return (self._fit, self._zoom * self._img.width(),
                c.x() / self._img.width(), c.y() / self._img.height())

    def set_view_state(self, state: tuple[bool, float, float, float]) -> None:
        fit, disp_w, cx, cy = state
        if self._img.isNull():
            return
        self.blockSignals(True)
        try:
            if fit or disp_w <= 0:
                self.fit()
            else:
                self._fit = False
                self._zoom = max(MIN_ZOOM, min(MAX_ZOOM, disp_w / self._img.width()))
                center = QPointF(self.width() / 2, self.height() / 2)
                self._offset = center - QPointF(cx * self._img.width(), cy * self._img.height()) * self._zoom
                self._clamp_offset()
        finally:
            self.blockSignals(False)
        self.update()

    # ------------------------------------------------------------ 좌표 변환
    def to_image(self, p: QPointF) -> QPointF:
        return (p - self._offset) / self._zoom

    def to_widget(self, p: QPointF) -> QPointF:
        return p * self._zoom + self._offset

    # ------------------------------------------------------------ 자르기
    def set_crop_mode(self, on: bool) -> None:
        if self._img.isNull() and on:
            return
        if on and self._tool:
            self.set_tool("")
        self._crop_mode = on
        self._crop_a = self._crop_b = None
        self._crop_move_from = None
        self.setCursor(Qt.CrossCursor if on else Qt.ArrowCursor)
        if on and self._crop_ratio:
            self._crop_default_rect()
        self.cropModeChanged.emit(on)
        self.update()

    def crop_mode(self) -> bool:
        return self._crop_mode

    # ------------------------------------------------------------ 주석 도구
    def set_tool(self, tool: str) -> None:
        if tool and self._img.isNull():
            return
        if tool and self._crop_mode:
            self.set_crop_mode(False)
        self._tool = tool
        self._tool_a = self._tool_b = None
        self._text_grab = None
        if tool != "text":
            self.text_sel = -1
        self.setCursor(Qt.CrossCursor if tool else Qt.ArrowCursor)
        self.toolChanged.emit(tool)
        self.update()

    def tool(self) -> str:
        return self._tool

    # ------------------------------------------------------------ 글상자 (v1.3.1)
    def text_at(self, p: QPointF) -> int:
        """이미지 좌표 p 아래의 글상자 번호 (위에 그려진 것 우선), 없으면 -1."""
        for i in range(len(self.text_items) - 1, -1, -1):
            t = self.text_items[i]
            if edits.text_rect(QPointF(t["pos"]), t["text"], t["size"]).contains(p):
                return i
        return -1

    def take_texts(self) -> list[dict]:
        """떠 있는 글상자를 모두 꺼낸다 (사진에 합치기 직전)."""
        items, self.text_items, self.text_sel = self.text_items, [], -1
        self._text_grab = None
        self.update()
        return items

    def set_crop_ratio(self, ratio: float | None) -> None:
        """ratio = 가로/세로 (None = 자유). 자르기 중이면 중앙에 새 영역을 만든다."""
        self._crop_ratio = ratio if ratio and ratio > 0 else None
        if self._crop_mode:
            if self._crop_ratio:
                self._crop_default_rect()
            self.update()

    def crop_rect(self) -> QRect:
        if self._crop_a is None or self._crop_b is None:
            return QRect()
        r = QRectF(self._crop_a, self._crop_b).normalized()
        return QRect(round(r.left()), round(r.top()), round(r.width()), round(r.height())) \
            .intersected(self._img.rect())

    def commit_crop(self) -> None:
        r = self.crop_rect()
        self.set_crop_mode(False)
        if r.width() > 1 and r.height() > 1:
            self.cropFinished.emit(r)

    def _bounds(self) -> QRectF:
        return QRectF(0, 0, self._img.width(), self._img.height())

    def _crop_default_rect(self) -> None:
        r = default_crop_rect(self._img.width(), self._img.height(), self._crop_ratio)
        self._crop_a, self._crop_b = r.topLeft(), r.bottomRight()

    def _clamp_to_image(self, p: QPointF) -> QPointF:
        return QPointF(min(max(p.x(), 0.0), self._img.width()), min(max(p.y(), 0.0), self._img.height()))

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
        dy = e.angleDelta().y()
        if dy == 0:
            return
        if not (self.wheel_zoom or e.modifiers() & Qt.ControlModifier):
            # 터치패드처럼 잘게 들어오는 값은 모아서 한 칸(120)마다 한 장
            if (self._wheel_acc > 0) != (dy > 0):
                self._wheel_acc = 0
            self._wheel_acc += dy
            while abs(self._wheel_acc) >= 120:
                up = self._wheel_acc > 0                       # 위로 굴리면 이전, 아래로 다음
                self._wheel_acc -= 120 if up else -120
                step = -1 if up else 1
                self.wheelStep.emit(step)
            return
        steps = dy / 120.0
        self._fit = False
        self._set_zoom(self._zoom * (ZOOM_STEP ** steps), e.position())

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and self._tool == "text":
            p = self.to_image(e.position())
            hit = self.text_at(p)
            self.text_sel = hit
            if hit >= 0:
                self._text_grab = p - QPointF(self.text_items[hit]["pos"])
                self.setCursor(Qt.ClosedHandCursor)
            else:
                self._tool_a = self._tool_b = self._clamp_to_image(p)
            self.textsChanged.emit()
            self.update()
            return
        if e.button() == Qt.LeftButton and self._tool:
            self._tool_a = self._tool_b = self._clamp_to_image(self.to_image(e.position()))
            self.update()
            return
        if e.button() == Qt.LeftButton:
            if self._crop_mode:
                p = self._clamp_to_image(self.to_image(e.position()))
                cur = QRectF(self._crop_a, self._crop_b).normalized() if self._crop_a else QRectF()
                if cur.width() > 2 and cur.height() > 2 and cur.contains(p):
                    self._crop_move_from = p           # 영역 안 → 이동
                else:
                    self._crop_a = self._crop_b = p    # 영역 밖 → 새로 그리기
                    self._crop_move_from = None
            else:
                self._drag_from = e.position().toPoint()
                self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._tool == "text":
            p = self.to_image(e.position())
            if self._text_grab is not None and 0 <= self.text_sel < len(self.text_items) \
                    and e.buttons() & Qt.LeftButton:
                item = self.text_items[self.text_sel]
                r = edits.text_rect(QPointF(0, 0), item["text"], item["size"])
                # 글상자가 사진 밖으로 완전히 나가지 않게 (최소 일부는 사진 안)
                x = min(max(p.x() - self._text_grab.x(), -r.width() * 0.8), self._img.width() - r.width() * 0.2)
                y = min(max(p.y() - self._text_grab.y(), -r.height() * 0.8), self._img.height() - r.height() * 0.2)
                item["pos"] = QPointF(x, y)
                self.update()
                return
            if not e.buttons():
                self.setCursor(Qt.OpenHandCursor if self.text_at(p) >= 0 else Qt.CrossCursor)
        if self._tool and self._tool_a is not None and e.buttons() & Qt.LeftButton:
            self._tool_b = self._clamp_to_image(self.to_image(e.position()))
            self.update()
            return
        if self._crop_mode and self._crop_a is not None and e.buttons() & Qt.LeftButton:
            p = self.to_image(e.position())
            if self._crop_move_from is not None:
                r = move_rect_within(QRectF(self._crop_a, self._crop_b).normalized(),
                                     p - self._crop_move_from, self._bounds())
                self._crop_move_from = self._clamp_to_image(p)
                self._crop_a, self._crop_b = r.topLeft(), r.bottomRight()
            else:
                self._crop_b = constrain_point(self._crop_a, p, self._crop_ratio, self._bounds())
            self.update()
        elif self._crop_mode and self._crop_a is not None:
            r = QRectF(self._crop_a, self._crop_b).normalized()
            inside = r.width() > 2 and r.contains(self.to_image(e.position()))
            self.setCursor(Qt.SizeAllCursor if inside else Qt.CrossCursor)
        elif self._drag_from is not None:
            d = e.position().toPoint() - self._drag_from
            self._drag_from = e.position().toPoint()
            self._offset += QPointF(d)
            self._clamp_offset()
            self.viewChanged.emit()
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        self._crop_move_from = None
        if self._text_grab is not None and e.button() == Qt.LeftButton:
            self._text_grab = None
            self.setCursor(Qt.OpenHandCursor)
            self.textsChanged.emit()
            return
        if self._tool and self._tool_a is not None and e.button() == Qt.LeftButton:
            a, b = self._tool_a, self._tool_b or self._tool_a
            self._tool_a = self._tool_b = None
            self.update()
            if self._tool == "mosaic":
                r = QRectF(a, b).normalized().toAlignedRect().intersected(self._img.rect())
                if r.width() > 2 and r.height() > 2:
                    self.annotateRect.emit(r)
            elif self._tool == "arrow":
                if QLineF(a, b).length() > 3:
                    self.annotateLine.emit(a, b)
            elif self._tool == "text":
                self.annotatePoint.emit(a)
            return
        if self._drag_from is not None:
            self._drag_from = None
            self.setCursor(Qt.ArrowCursor)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if self._tool == "text" and e.button() == Qt.LeftButton:
            hit = self.text_at(self.to_image(e.position()))
            if hit >= 0:
                self.text_sel = hit
                self.textEditRequested.emit(hit)
            return
        if not self._crop_mode and not self._tool:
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
        p.fillRect(self.rect(), theme.qcolor("canvas"))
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
        if self.text_items:
            self._paint_texts(p)
        if self._crop_mode:
            self._paint_crop(p, target)
        if self._tool:
            self._paint_tool(p)
        if self.show_overlay and self.overlay_lines:
            self._paint_overlay(p)
        if self.caption:
            self._paint_badge(p, self.caption, QPoint(self.width() // 2, self.height() - 24), self.caption_color)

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
        light, dark = theme.qcolor("checker_light"), theme.qcolor("checker_dark")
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
            hint = tr("드래그해서 자를 영역 선택  ·  Enter 적용  ·  Esc 취소")
            self._paint_badge(p, hint, QPoint(self.width() // 2, 30))
        else:
            wr = QRectF(self.to_widget(QPointF(r.topLeft())),
                        self.to_widget(QPointF(r.x() + r.width(), r.y() + r.height())))
            for part in (QRectF(target.left(), target.top(), target.width(), wr.top() - target.top()),
                         QRectF(target.left(), wr.bottom(), target.width(), target.bottom() - wr.bottom()),
                         QRectF(target.left(), wr.top(), wr.left() - target.left(), wr.height()),
                         QRectF(wr.right(), wr.top(), target.right() - wr.right(), wr.height())):
                if part.width() > 0 and part.height() > 0:
                    p.fillRect(part, shade)
            # 3분할 안내선 (구도 잡기)
            p.setPen(QPen(QColor(255, 255, 255, 90), 1))
            for k in (1, 2):
                x = wr.left() + wr.width() * k / 3
                y = wr.top() + wr.height() * k / 3
                p.drawLine(QPointF(x, wr.top()), QPointF(x, wr.bottom()))
                p.drawLine(QPointF(wr.left(), y), QPointF(wr.right(), y))
            p.setPen(QPen(QColor(255, 255, 255), 1, Qt.DashLine))
            p.drawRect(wr)
            self._paint_badge(p, tr("{w} × {h}  ·  안쪽 드래그 = 이동  ·  Enter 적용").format(w=r.width(), h=r.height()),
                              QPoint(self.width() // 2, 30))
        p.restore()

    def _paint_texts(self, p: QPainter) -> None:
        p.save()
        p.translate(self._offset)
        p.scale(self._zoom, self._zoom)
        for t in self.text_items:
            edits.paint_text(p, QPointF(t["pos"]), t["text"], QColor(t["color"]), t["size"], t["box"])
        p.restore()
        if self._tool == "text":                      # 고칠 수 있는 글상자 표시
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            for i, t in enumerate(self.text_items):
                r = edits.text_rect(QPointF(t["pos"]), t["text"], t["size"])
                wr = QRectF(self.to_widget(r.topLeft()), self.to_widget(r.bottomRight())).adjusted(-3, -3, 3, 3)
                sel = i == self.text_sel
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(0, 0, 0, 160), 3 if sel else 1))
                p.drawRect(wr)
                p.setPen(QPen(theme.qcolor("accent") if sel else QColor(255, 255, 255, 200), 2 if sel else 1, Qt.DashLine))
                p.drawRect(wr)
                if sel:
                    p.setPen(Qt.NoPen)
                    p.setBrush(theme.qcolor("accent"))
                    for c in (wr.topLeft(), wr.topRight(), wr.bottomLeft(), wr.bottomRight()):
                        p.drawRect(QRectF(c.x() - 3, c.y() - 3, 6, 6))
            p.restore()

    def _paint_tool(self, p: QPainter) -> None:
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        if self._tool_a is not None and self._tool_b is not None:
            a, b = self.to_widget(self._tool_a), self.to_widget(self._tool_b)
            if self._tool == "mosaic":
                r = QRectF(a, b).normalized()
                p.fillRect(r, QColor(255, 255, 255, 50))
                p.setPen(QPen(QColor(255, 255, 255), 1, Qt.DashLine))
                p.drawRect(r)
            elif self._tool == "arrow":
                p.setPen(QPen(QColor(255, 80, 80), 3, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(a, b)
                p.setBrush(QColor(255, 80, 80))
                p.drawEllipse(b, 5, 5)
        self._paint_badge(p, tr(self.TOOL_HINTS.get(self._tool, "")), QPoint(self.width() // 2, 30))
        p.restore()

    def _paint_badge(self, p: QPainter, text: str, center: QPoint, accent: QColor | None = None) -> None:
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() + 1)
        p.setFont(f)
        br = p.fontMetrics().boundingRect(text).adjusted(-12, -6, 12, 6)
        br.moveCenter(center)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(br, 8, 8)
        if accent is not None:      # 색 라벨: 왼쪽 띠
            p.setBrush(accent)
            p.drawRoundedRect(QRect(br.left(), br.top(), 6, br.height()), 3, 3)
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
        text = self.message or tr("이미지를 여기로 끌어다 놓거나  Ctrl+O 로 여세요")
        p.setPen(theme.qcolor("message"))
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() + 3)
        p.setFont(f)
        p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, text)


# ---------------------------------------------------------------- 자르기 계산 (순수 함수, 단위 테스트 대상)
def constrain_point(a: QPointF, p: QPointF, ratio: float | None, bounds: QRectF) -> QPointF:
    """고정점 a 에서 p 쪽으로 끄는 사각형의 반대 꼭짓점. 비율(가로/세로)을 지키며 bounds 안으로 제한."""
    w, h = p.x() - a.x(), p.y() - a.y()
    sx = 1.0 if w >= 0 else -1.0
    sy = 1.0 if h >= 0 else -1.0
    w, h = abs(w), abs(h)
    if ratio:
        if w / ratio >= h:
            h = w / ratio
        else:
            w = h * ratio
    max_w = (bounds.right() - a.x()) if sx > 0 else (a.x() - bounds.left())
    max_h = (bounds.bottom() - a.y()) if sy > 0 else (a.y() - bounds.top())
    if ratio:
        k = min(1.0, max_w / w if w else 1.0, max_h / h if h else 1.0)
        w, h = w * k, h * k
    else:
        w, h = min(w, max_w), min(h, max_h)
    return QPointF(a.x() + sx * w, a.y() + sy * h)


def move_rect_within(r: QRectF, delta: QPointF, bounds: QRectF) -> QRectF:
    out = r.translated(delta)
    dx = max(bounds.left() - out.left(), 0) - max(out.right() - bounds.right(), 0)
    dy = max(bounds.top() - out.top(), 0) - max(out.bottom() - bounds.bottom(), 0)
    return out.translated(dx, dy)


def default_crop_rect(img_w: int, img_h: int, ratio: float | None, fill: float = 0.9) -> QRectF:
    """이미지 중앙에 비율을 지킨 최대 크기 × fill 영역."""
    if not ratio:
        ratio = img_w / img_h if img_h else 1.0
    w, h = float(img_w), img_w / ratio
    if h > img_h:
        h, w = float(img_h), img_h * ratio
    w, h = w * fill, h * fill
    return QRectF((img_w - w) / 2, (img_h - h) / 2, w, h)
