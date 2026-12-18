"""편집 함수(순수 함수: QImage -> QImage)와 실행취소 가능한 EditSession."""
from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QLineF, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPolygonF, QTransform

MAX_UNDO_STEPS = 30
MAX_UNDO_BYTES = 1024 * 1024 * 1024  # 1GB


# ---------------------------------------------------------------- 기하 변환 (Qt, 빠름)
def rotate(img: QImage, degrees: int) -> QImage:
    return img.transformed(QTransform().rotate(degrees), Qt.SmoothTransformation)


def flip(img: QImage, horizontal: bool) -> QImage:
    if horizontal:
        return img.flipped(Qt.Horizontal)
    return img.flipped(Qt.Vertical)


def crop(img: QImage, rect: QRect) -> QImage:
    r = rect.normalized().intersected(img.rect())
    if r.isEmpty():
        return img
    return img.copy(r)


def resize(img: QImage, width: int, height: int) -> QImage:
    return img.scaled(QSize(max(1, width), max(1, height)),
                      Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


# ---------------------------------------------------------------- Pillow 기반 필터
def qimage_to_pil(img: QImage):
    from PIL import Image  # 지연 import: 시작 속도 확보
    has_alpha = img.hasAlphaChannel()
    fmt = QImage.Format_RGBA8888 if has_alpha else QImage.Format_RGB888
    src = img.convertToFormat(fmt)
    w, h, bpl = src.width(), src.height(), src.bytesPerLine()
    mode = "RGBA" if has_alpha else "RGB"
    data = bytes(src.constBits())[: bpl * h]
    return Image.frombuffer(mode, (w, h), data, "raw", mode, bpl, 1).copy()


def pil_to_qimage(im) -> QImage:
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    fmt = QImage.Format_RGBA8888 if im.mode == "RGBA" else QImage.Format_RGB888
    data = im.tobytes()
    bpl = im.width * (4 if im.mode == "RGBA" else 3)
    return QImage(data, im.width, im.height, bpl, fmt).copy()  # copy: 버퍼 수명 분리


def adjust(img: QImage, brightness=1.0, contrast=1.0, saturation=1.0, sharpness=1.0) -> QImage:
    from PIL import ImageEnhance
    im = qimage_to_pil(img)
    alpha = im.getchannel("A") if im.mode == "RGBA" else None
    rgb = im.convert("RGB")
    for enhancer, factor in ((ImageEnhance.Brightness, brightness),
                             (ImageEnhance.Contrast, contrast),
                             (ImageEnhance.Color, saturation),
                             (ImageEnhance.Sharpness, sharpness)):
        if abs(factor - 1.0) > 1e-3:
            rgb = enhancer(rgb).enhance(factor)
    if alpha is not None:
        rgb.putalpha(alpha)
    return pil_to_qimage(rgb)


def grayscale(img: QImage) -> QImage:
    if img.hasAlphaChannel():
        from PIL import Image
        im = qimage_to_pil(img)
        g = im.convert("L")
        return pil_to_qimage(Image.merge("RGBA", (g, g, g, im.getchannel("A"))))
    return img.convertToFormat(QImage.Format_Grayscale8).convertToFormat(QImage.Format_RGB32)


def blur(img: QImage, radius: float = 2.0) -> QImage:
    from PIL import ImageFilter
    return pil_to_qimage(qimage_to_pil(img).filter(ImageFilter.GaussianBlur(radius)))


def sharpen(img: QImage) -> QImage:
    from PIL import ImageFilter
    return pil_to_qimage(qimage_to_pil(img).filter(
        ImageFilter.UnsharpMask(radius=2, percent=120, threshold=3)))


# ---------------------------------------------------------------- 편집 세션
class EditSession:
    """현재 이미지 + 스냅샷 기반 실행취소/다시실행. QImage는 COW라 스냅샷 비용이 낮다."""

    def __init__(self, path: str, image: QImage):
        self.path = path
        self.image = image
        self.original = image          # 불러온 그대로 (편집 전후 비교용, v1.3)
        self._undo: list[QImage] = []
        self._redo: list[QImage] = []
        self.dirty = False

    def apply(self, fn: Callable[..., QImage], *args, **kwargs) -> QImage:
        new = fn(self.image, *args, **kwargs)
        if new is self.image or new.isNull():
            return self.image
        self._undo.append(self.image)
        self._redo.clear()
        self._trim()
        self.image = new
        self.dirty = True
        return new

    def replace(self, new: QImage) -> None:
        """외부에서 계산된 결과(대화상자 등)를 한 단계로 기록."""
        self.apply(lambda _img: new)

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> QImage:
        if self._undo:
            self._redo.append(self.image)
            self.image = self._undo.pop()
            self.dirty = True
        return self.image

    def redo(self) -> QImage:
        if self._redo:
            self._undo.append(self.image)
            self.image = self._redo.pop()
            self.dirty = True
        return self.image

    def mark_saved(self, path: str) -> None:
        self.path = path
        self.dirty = False

    def _trim(self) -> None:
        while len(self._undo) > MAX_UNDO_STEPS:
            self._undo.pop(0)
        while self._undo and sum(i.sizeInBytes() for i in self._undo) > MAX_UNDO_BYTES:
            self._undo.pop(0)


# ---------------------------------------------------------------- 주석: 모자이크 · 화살표 · 텍스트 (v1.2)
def default_sizes(img: QImage) -> dict[str, int]:
    """이미지 짧은 변에 비례한 기본 크기 → 4000px 사진에서도, 800px 캡처에서도 보기 좋은 굵기."""
    s = max(1, min(img.width(), img.height()))
    return {"line": max(2, round(s * 0.006)), "text": max(14, round(s * 0.04)), "block": max(6, round(s * 0.02))}


def _paintable(img: QImage) -> QImage:
    fmt = QImage.Format_ARGB32_Premultiplied if img.hasAlphaChannel() else QImage.Format_RGB32
    return img.convertToFormat(fmt)  # 항상 새 버퍼 (원본은 실행취소 스택에 그대로)


def _region(img: QImage, rect: QRect) -> QRect:
    return rect.normalized().intersected(img.rect())


def pixelate(img: QImage, rect: QRect, block: int) -> QImage:
    r = _region(img, rect)
    if r.isEmpty():
        return img
    part = img.copy(r)
    small = part.scaled(max(1, r.width() // max(1, block)), max(1, r.height() // max(1, block)),
                        Qt.IgnoreAspectRatio, Qt.SmoothTransformation)   # 블록 평균색
    big = small.scaled(r.width(), r.height(), Qt.IgnoreAspectRatio, Qt.FastTransformation)  # 계단 모양
    out = _paintable(img)
    p = QPainter(out)
    p.drawImage(r.topLeft(), big)
    p.end()
    return out


def blur_region(img: QImage, rect: QRect, radius: float) -> QImage:
    from PIL import ImageFilter
    r = _region(img, rect)
    if r.isEmpty():
        return img
    # 가장자리까지 고르게 흐리도록 여유를 두고 잘라서 흐린 뒤 원래 영역만 붙인다
    pad = int(radius * 3)
    outer = r.adjusted(-pad, -pad, pad, pad).intersected(img.rect())
    blurred = pil_to_qimage(qimage_to_pil(img.copy(outer)).filter(ImageFilter.GaussianBlur(radius)))
    out = _paintable(img)
    p = QPainter(out)
    p.drawImage(r.topLeft(), blurred, QRect(r.topLeft() - outer.topLeft(), r.size()))
    p.end()
    return out


def fill_region(img: QImage, rect: QRect, color: QColor) -> QImage:
    r = _region(img, rect)
    if r.isEmpty():
        return img
    out = _paintable(img)
    p = QPainter(out)
    p.fillRect(r, color)
    p.end()
    return out


def draw_arrow(img: QImage, p1: QPointF, p2: QPointF, color: QColor, width: int) -> QImage:
    line = QLineF(p1, p2)
    if line.length() < 2:
        return img
    head = max(width * 4.0, 12.0)
    out = _paintable(img)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    # 선은 화살촉 밑변까지만 그려야 끝이 뭉툭하게 튀어나오지 않는다
    shaft = QLineF(p1, p2)
    shaft.setLength(max(0.0, line.length() - head * 0.8))
    p.setPen(QPen(color, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawLine(shaft)
    ang = math.atan2(p1.y() - p2.y(), p1.x() - p2.x())
    spread = math.radians(25)
    tip = QPolygonF([p2,
                     QPointF(p2.x() + head * math.cos(ang + spread), p2.y() + head * math.sin(ang + spread)),
                     QPointF(p2.x() + head * math.cos(ang - spread), p2.y() + head * math.sin(ang - spread))])
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawPolygon(tip)
    p.end()
    return out


def _text_font(size: int) -> QFont:
    font = QFont()
    font.setPixelSize(max(6, size))
    font.setBold(True)
    return font


def text_rect(pos: QPointF, text: str, size: int) -> QRectF:
    """글상자 영역 (이미지 좌표). 미리보기·끌어 옮기기·최종 그리기가 같은 값을 쓴다."""
    fm = QFontMetricsF(_text_font(size))
    lines = text.splitlines() or [text]
    w = max(fm.horizontalAdvance(s) for s in lines)
    h = fm.height() * len(lines)
    pad = round(size * 0.35)
    return QRectF(pos.x(), pos.y(), w + pad * 2, h + pad * 2)


def paint_text(p: QPainter, pos: QPointF, text: str, color: QColor, size: int, box: bool = True) -> None:
    """painter 는 이미지 좌표계여야 한다 (화면 미리보기는 줌/이동 변환을 걸고 호출)."""
    if not text.strip():
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    font = _text_font(size)
    p.setFont(font)
    fm = QFontMetricsF(font)
    lines = text.splitlines() or [text]
    pad = round(size * 0.35)
    rect = text_rect(pos, text, size)
    if box:  # 반투명 배경: 사진 위 어디서나 읽히게
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 150) if color.lightness() > 110 else QColor(255, 255, 255, 190))
        p.drawRoundedRect(rect, pad, pad)
    p.setPen(color)
    for i, s in enumerate(lines):
        p.drawText(QPointF(pos.x() + pad, pos.y() + pad + fm.ascent() + i * fm.height()), s)
    p.restore()


def draw_text(img: QImage, pos: QPointF, text: str, color: QColor, size: int, box: bool = True) -> QImage:
    return draw_texts(img, [{"pos": pos, "text": text, "color": color, "size": size, "box": box}])


def draw_texts(img: QImage, items: list) -> QImage:
    """글상자 여러 개를 한 번에 사진에 새긴다 (실행취소 1단계).
    item = {"pos": QPointF, "text": str, "color": QColor, "size": int, "box": bool}"""
    items = [t for t in items if t["text"].strip()]
    if not items:
        return img
    out = _paintable(img)
    p = QPainter(out)
    for t in items:
        paint_text(p, QPointF(t["pos"]), t["text"], QColor(t["color"]), t["size"], t["box"])
    p.end()
    return out
