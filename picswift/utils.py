"""공용 유틸리티: 지원 확장자, 자연 정렬, 크기 포맷, 탐색기 연동."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time

READ_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".bmp", ".dib", ".gif", ".webp",
    ".tif", ".tiff", ".ico", ".pbm", ".pgm", ".ppm", ".tga", ".xbm", ".xpm",
    ".heic", ".heif", ".avif",  # v1.1: Pillow(+pillow-heif) 폴백으로 읽기 전용
}
WRITE_FORMATS = {  # 대화상자 필터 이름 -> (확장자, Qt 포맷)
    "JPEG (*.jpg *.jpeg)": (".jpg", "JPEG"),
    "PNG (*.png)": (".png", "PNG"),
    "WebP (*.webp)": (".webp", "WEBP"),
    "BMP (*.bmp)": (".bmp", "BMP"),
    "TIFF (*.tif *.tiff)": (".tif", "TIFF"),
}

_NUM_RE = re.compile(r"(\d+)")


def open_settings():
    """앱 설정. PICSWIFT_SETTINGS=<파일> 이면 그 INI (테스트가 실제 사용자 설정/레지스트리를 건드리지 않게)."""
    from PySide6.QtCore import QSettings
    ini = os.environ.get("PICSWIFT_SETTINGS")
    return QSettings(ini, QSettings.IniFormat) if ini else QSettings("PicSwift", "PicSwift")


def is_image(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in READ_EXTS


def natural_key(name: str):
    """'img2.png' < 'img10.png' 처럼 사람이 기대하는 순서 (Windows 탐색기와 유사)."""
    return [int(t) if t.isdigit() else t.casefold() for t in _NUM_RE.split(name)]


def list_images(folder: str) -> list[str]:
    try:
        with os.scandir(folder) as it:
            names = [e.name for e in it if e.is_file() and is_image(e.name)]
    except OSError:
        return []
    names.sort(key=natural_key)
    return [os.path.join(folder, n) for n in names]


def when_free(op, src: str, dst: str, seconds: float = 1.0) -> None:
    """op(src, dst). 백신·썸네일 읽기 등으로 파일이 잠깐 잠겨 있으면 조금 기다렸다 다시 한다 (Windows)."""
    end = time.monotonic() + (seconds if sys.platform == "win32" else 0)
    while True:
        try:
            op(src, dst)
            return
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.05)


def unique_path(path: str) -> str:
    """같은 이름이 있으면 '이름 (2).jpg' 처럼 번호를 붙인다 — 절대 덮어쓰지 않음."""
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


def reveal_in_explorer(path: str) -> None:
    path = os.path.normpath(path)
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", path])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path)])


def format_for_path(path: str) -> str:
    """저장 형식. 모르는/쓰기 불가 확장자는 "" (다른 형식으로 원본을 덮어쓰는 사고 방지)."""
    ext = os.path.splitext(path)[1].lower()
    return {
        ".jpg": "JPEG", ".jpeg": "JPEG", ".jpe": "JPEG", ".jfif": "JPEG",
        ".png": "PNG", ".webp": "WEBP", ".bmp": "BMP", ".dib": "BMP",
        ".tif": "TIFF", ".tiff": "TIFF", ".gif": "GIF", ".ico": "ICO",
    }.get(ext, "")
