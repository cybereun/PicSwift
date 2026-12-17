"""편집 함수(순수 함수: QImage -> QImage)와 실행취소 가능한 EditSession."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QImage, QTransform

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
