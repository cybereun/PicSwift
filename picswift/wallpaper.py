"""Windows 바탕화면 배경 설정: 채우기 / 맞춤 / 가운데."""
from __future__ import annotations

import ctypes
import os
import sys

from PySide6.QtGui import QImage

from .i18n import N_, tr
from .ratings import default_data_dir

SPI_SETDESKWALLPAPER = 20
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02

# (키, 표시 이름, WallpaperStyle, TileWallpaper)
WALLPAPER_STYLES: list[tuple[str, str, str, str]] = [
    ("fill", N_("채우기"), "10", "0"),
    ("fit", N_("맞춤"), "6", "0"),
    ("center", N_("가운데"), "0", "0"),
]
WALLPAPER_MAP = {k: (label, s, t) for k, label, s, t in WALLPAPER_STYLES}


def save_wallpaper_image(img: QImage, data_dir: str | None = None) -> str:
    """현재 이미지를 앱 데이터 폴더에 wallpaper.png 로 원자적 저장."""
    if img is None or img.isNull():
        raise OSError(tr("이미지가 비어 있습니다."))
    folder = data_dir or default_data_dir()
    os.makedirs(folder, exist_ok=True)
    out = os.path.abspath(os.path.join(folder, "wallpaper.png"))
    tmp = out + ".tmp"
    if not img.save(tmp, "PNG"):
        if os.path.exists(tmp):
            os.remove(tmp)
        raise OSError(tr("배경화면 이미지를 저장하지 못했습니다."))
    try:
        os.replace(tmp, out)
    except OSError:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    return out


def _default_set_reg(style_val: str, tile_val: str) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, style_val)
        winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, tile_val)


def _default_set_spi(path: str) -> bool:
    return bool(ctypes.windll.user32.SystemParametersInfoW(
        SPI_SETDESKWALLPAPER, 0, path, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE))


def apply_wallpaper(
    img: QImage,
    style: str = "fill",
    data_dir: str | None = None,
    *,
    _set_reg=None,
    _set_spi=None,
    _platform: str | None = None,
) -> tuple[bool, str]:
    """Windows 바탕화면으로 설정. 성공 시 (True, 저장 경로), 실패 시 (False, 오류 메시지)."""
    plat = sys.platform if _platform is None else _platform
    if plat != "win32":
        return False, tr("Windows 에서만 바탕화면 배경을 설정할 수 있습니다.")
    _label, style_val, tile_val = WALLPAPER_MAP.get(style, WALLPAPER_MAP["fill"])
    try:
        path = save_wallpaper_image(img, data_dir)
        (_set_reg or _default_set_reg)(style_val, tile_val)
        ok = (_set_spi or _default_set_spi)(path)
    except OSError as e:
        return False, str(e)
    if not ok:
        return False, tr("바탕화면 배경을 변경하지 못했습니다.")
    return True, path
