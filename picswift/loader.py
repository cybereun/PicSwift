"""백그라운드 이미지 디코딩 + LRU 캐시 + 선로딩(prefetch)."""
from __future__ import annotations

import os
import threading
from collections import OrderedDict

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QImage, QImageReader

CACHE_BYTES = 600 * 1024 * 1024
_heif_ready = False
_heif_lock = threading.Lock()  # 여러 워커 스레드가 동시에 등록하지 않도록


def open_with_pillow(path: str):
    """Pillow로 열기. HEIC/HEIF 플러그인은 처음 필요할 때 한 번만 등록(시작 속도 유지)."""
    global _heif_ready
    from PIL import Image
    with _heif_lock:
        if not _heif_ready:
            try:
                from pi_heif import register_heif_opener  # 해독 전용(GPL 인코더 없음)
                register_heif_opener()
            except Exception:  # noqa: BLE001 - 미설치여도 다른 형식은 정상 동작
                pass
            _heif_ready = True
    return Image.open(path)


def decode(path: str) -> tuple[QImage, str]:
    """(이미지, 오류메시지). Qt 우선, 실패 시 Pillow 폴백."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)       # EXIF 방향 반영
    try:
        reader.setAllocationLimit(0)     # Qt6 기본 256MB 제한 해제
    except AttributeError:
        pass
    img = reader.read()
    if not img.isNull():
        return img, ""
    qt_err = reader.errorString()
    try:
        from PIL import ImageOps
        from .edits import pil_to_qimage
        with open_with_pillow(path) as im:
            im = ImageOps.exif_transpose(im)
            im.load()
            return pil_to_qimage(im), ""
    except Exception as e:  # noqa: BLE001 - 손상 파일 등 어떤 오류든 메시지로
        return QImage(), f"{qt_err} / {e}"


def decode_thumbnail(path: str, size: int) -> QImage:
    """size×size 안에 맞춘 썸네일. JPEG은 디코딩 단계에서 축소되어 매우 빠르다."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    src = reader.size()
    if src.isValid() and not src.isEmpty():
        if src.width() > size or src.height() > size:
            reader.setScaledSize(src.scaled(size, size, Qt.KeepAspectRatio))
        img = reader.read()
        if not img.isNull():
            return img
    try:
        from PIL import ImageOps
        from .edits import pil_to_qimage
        with open_with_pillow(path) as im:
            im.draft("RGB", (size, size))
            im = ImageOps.exif_transpose(im)
            im.thumbnail((size, size))
            return pil_to_qimage(im)
    except Exception:  # noqa: BLE001
        return QImage()


class _Signals(QObject):
    done = Signal(str, float, QImage, str)  # path, mtime, image, error


class _Job(QRunnable):
    def __init__(self, path: str, mtime: float, signals: _Signals):
        super().__init__()
        self.path, self.mtime, self.signals = path, mtime, signals

    def run(self) -> None:
        img, err = decode(self.path)
        self.signals.done.emit(self.path, self.mtime, img, err)


class ImageLoader(QObject):
    """request(path) -> loaded(path, image, error) 시그널. 캐시 적중 시 즉시 emit."""

    loaded = Signal(str, QImage, str)

    def __init__(self, parent=None, cache_bytes: int = CACHE_BYTES):
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(2, min(4, os.cpu_count() or 2)))
        self._signals = _Signals()
        self._signals.done.connect(self._on_done)
        self._cache: OrderedDict[tuple[str, float], QImage] = OrderedDict()
        self._cache_bytes = cache_bytes
        self._pending: set[tuple[str, float]] = set()
        self._wanted: str | None = None

    @staticmethod
    def _key(path: str) -> tuple[str, float]:
        try:
            return path, os.path.getmtime(path)
        except OSError:
            return path, 0.0

    def request(self, path: str) -> None:
        self._wanted = path
        key = self._key(path)
        img = self._cache.get(key)
        if img is not None:
            self._cache.move_to_end(key)
            self.loaded.emit(path, img, "")
            return
        self._submit(key, priority=10)

    def prefetch(self, paths: list[str]) -> None:
        for p in paths:
            key = self._key(p)
            if key not in self._cache:
                self._submit(key, priority=0)

    def invalidate(self, path: str) -> None:
        for k in [k for k in self._cache if k[0] == path]:
            del self._cache[k]

    def _submit(self, key: tuple[str, float], priority: int) -> None:
        if key in self._pending:
            return
        self._pending.add(key)
        self._pool.start(_Job(key[0], key[1], self._signals), priority)

    def _on_done(self, path: str, mtime: float, img: QImage, err: str) -> None:
        self._pending.discard((path, mtime))
        if not img.isNull():
            self._put((path, mtime), img)
        if path == self._wanted:  # 늦게 도착한 다른 이미지 결과는 화면에 반영하지 않음
            self.loaded.emit(path, img, err)

    def _put(self, key, img: QImage) -> None:
        self._cache[key] = img
        self._cache.move_to_end(key)
        total = sum(i.sizeInBytes() for i in self._cache.values())
        while total > self._cache_bytes and len(self._cache) > 1:
            _, old = self._cache.popitem(last=False)
            total -= old.sizeInBytes()

    def cached_count(self) -> int:
        return len(self._cache)

    def wait(self) -> None:
        self._pool.waitForDone()
