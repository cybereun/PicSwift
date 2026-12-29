"""사진첩·지도용 썸네일: 메모리 → 디스크 → 원본 순으로 찾는다 (한 번 본 사진은 다음 실행에도 바로 뜬다)."""
from __future__ import annotations

import hashlib
import os
from collections import OrderedDict

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QImage, QPixmap

from .loader import decode_thumbnail
from .ratings import default_data_dir

SIDE = 360                       # 긴 변
MAX_MEMORY = 500                 # 장 (360px 기준 약 200MB)
MAX_DISK = 600 * 1024 * 1024


def cache_file(folder: str, path: str, size: int, mtime: float) -> str:
    h = hashlib.sha1(f"{os.path.normcase(path)}|{size}|{mtime}".encode()).hexdigest()
    return os.path.join(folder, h[:2], h)


class _Sig(QObject):
    done = Signal(str, float, QImage)      # 경로, 수정 시각, 그림


class _Job(QRunnable):
    def __init__(self, path: str, mtime: float, cache: str, sig: _Sig):
        super().__init__()
        self.path, self.mtime, self.cache, self.sig = path, mtime, cache, sig

    def run(self) -> None:
        img = QImage(self.cache)
        if img.isNull():
            img = decode_thumbnail(self.path, SIDE)
            if not img.isNull():
                try:
                    os.makedirs(os.path.dirname(self.cache), exist_ok=True)
                    img.save(self.cache, "PNG" if img.hasAlphaChannel() else "JPEG", -1 if img.hasAlphaChannel() else 85)
                except OSError:              # 디스크가 가득 차도 화면에는 보여 준다
                    pass
        try:
            self.sig.done.emit(self.path, self.mtime, img)
        except RuntimeError:                 # 창이 이미 닫힘
            pass


class _Prune(QRunnable):
    """캐시가 너무 커지면 오래된 것부터 절반까지 줄인다."""

    def __init__(self, folder: str):
        super().__init__()
        self.folder = folder

    def run(self) -> None:
        files = []
        for root, _, names in os.walk(self.folder):
            for n in names:
                try:
                    st = os.stat(os.path.join(root, n))
                    files.append((st.st_mtime, st.st_size, os.path.join(root, n)))
                except OSError:
                    pass
        total = sum(f[1] for f in files)
        if total <= MAX_DISK:
            return
        for _, size, path in sorted(files):
            if total <= MAX_DISK // 2:
                break
            try:
                os.remove(path)
                total -= size
            except OSError:
                pass


class Thumbs(QObject):
    ready = Signal(str)

    def __init__(self, parent=None, folder: str | None = None):
        super().__init__(parent)
        self.folder = folder or os.path.join(default_data_dir(), "thumbs")
        self._mem: OrderedDict[str, tuple[float, QPixmap]] = OrderedDict()
        self._busy: set[str] = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(2, min(4, (os.cpu_count() or 4) - 1)))
        self._sig = _Sig()
        self._sig.done.connect(self._on_done)
        self._pool.start(_Prune(self.folder), -1)

    def get(self, photo) -> QPixmap | None:
        """메모리에 있으면 바로. 읽을 수 없는 파일은 빈 QPixmap."""
        hit = self._mem.get(photo.path)
        if hit is None or hit[0] != photo.mtime:
            return None
        self._mem.move_to_end(photo.path)
        return hit[1]

    def want(self, photos: list) -> None:
        """화면에 보이는 사진들. 아직 시작하지 않은 이전 요청은 버린다."""
        self._pool.clear()
        self._busy.clear()
        for p in photos:
            if p.path not in self._busy and self.get(p) is None:
                self._busy.add(p.path)
                cache = cache_file(self.folder, p.path, p.size, p.mtime)
                self._pool.start(_Job(p.path, p.mtime, cache, self._sig))

    def forget(self, photo) -> None:
        """삭제한 사진의 썸네일이 캐시에 남지 않게."""
        self._mem.pop(photo.path, None)
        try:
            os.remove(cache_file(self.folder, photo.path, photo.size, photo.mtime))
        except OSError:
            pass

    def _on_done(self, path: str, mtime: float, img: QImage) -> None:
        self._busy.discard(path)
        self._mem[path] = (mtime, QPixmap.fromImage(img))
        while len(self._mem) > MAX_MEMORY:
            self._mem.popitem(last=False)
        self.ready.emit(path)

    def close(self) -> None:
        self._pool.clear()
        self._pool.waitForDone()
