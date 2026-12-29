"""EXIF 읽기(사람이 읽는 형태) + 저장 시 메타데이터 유지/정리."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

from .i18n import tr

# EXIF 태그 번호 (Pillow ExifTags 와 동일, 의존 없이 쓰려고 상수로)
IFD_EXIF, IFD_GPS = 0x8769, 0x8825
MAKE, MODEL, ORIENTATION, SOFTWARE, DATETIME = 0x010F, 0x0110, 0x0112, 0x0131, 0x0132
DT_ORIGINAL, EXPOSURE, FNUMBER, ISO = 0x9003, 0x829A, 0x829D, 0x8827
FOCAL, FOCAL35, LENS, BIAS, FLASH = 0x920A, 0xA405, 0xA434, 0x9204, 0x9209
PIXEL_X, PIXEL_Y = 0xA002, 0xA003

# 메타데이터 처리 방식
KEEP, STRIP_GPS, STRIP_ALL = "keep", "strip_gps", "strip_all"


@dataclass
class Info:
    sections: list[tuple[str, list[tuple[str, str]]]]
    gps: tuple[float, float] | None = None
    has_exif: bool = False      # 촬영/위치 정보가 하나라도 있었는지


# ---------------------------------------------------------------- 읽기
def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _text(v) -> str:
    if isinstance(v, bytes):
        v = v.split(b"\x00", 1)[0].decode("utf-8", "replace")
    return str(v).strip().strip("\x00")


def _dms(values, ref) -> float | None:
    try:
        d, m, s = (float(x) for x in values)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    deg = d + m / 60 + s / 3600
    return -deg if _text(ref).upper() in ("S", "W") else deg


def _exposure(v) -> str:
    t = _num(v)
    if not t:
        return ""
    return tr("{v} 초").format(v=f"1/{round(1 / t)}" if t < 1 else f"{t:g}")


def _date(v) -> str:
    s = _text(v)
    # "2025:05:01 10:20:30" -> "2025-05-01 10:20:30"
    return s[:10].replace(":", "-") + s[10:] if len(s) >= 10 and s[4] == ":" else s


def read_info(path: str, width: int = 0, height: int = 0) -> Info:
    """파일·촬영·위치 정보를 표시용 문자열로. 실패해도 파일 정보는 돌려준다."""
    file_rows: list[tuple[str, str]] = [(tr("이름"), os.path.basename(path))]
    if width and height:
        mp = width * height / 1_000_000
        file_rows.append((tr("해상도"), f"{width} × {height}  ({mp:.1f} MP)"))
    try:
        st = os.stat(path)
        from .utils import human_size
        file_rows.append((tr("크기"), human_size(st.st_size)))
        file_rows.append((tr("수정한 날짜"), time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))))
    except OSError:
        pass
    file_rows.append((tr("폴더"), os.path.dirname(path)))
    info = Info([(tr("파일"), file_rows)])

    try:
        from .loader import open_with_pillow
        with open_with_pillow(path) as im:
            fmt = im.format or ""
            exif = im.getexif()
            icc = bool(im.info.get("icc_profile"))
    except Exception:  # noqa: BLE001 - 손상/미지원 파일
        return info
    if fmt:
        file_rows.insert(1, (tr("형식"), fmt + (tr("  · 색 프로필 포함") if icc else "")))
    if not exif:
        return info

    ex = exif.get_ifd(IFD_EXIF)
    shot: list[tuple[str, str]] = []

    def add(label: str, value: str) -> None:
        if value:
            shot.append((label, value))

    add(tr("촬영 날짜"), _date(ex.get(DT_ORIGINAL) or exif.get(DATETIME, "")))
    add(tr("카메라"), camera_name(exif))
    add(tr("렌즈"), _text(ex.get(LENS, "")))
    f, f35 = _num(ex.get(FOCAL)), _num(ex.get(FOCAL35))
    if f:
        add(tr("초점 거리"), f"{f:g} mm" + (tr("  (35mm 환산 {v} mm)").format(v=f"{f35:g}") if f35 else ""))
    fn = _num(ex.get(FNUMBER))
    add(tr("조리개"), f"f/{fn:g}" if fn else "")
    add(tr("셔터 속도"), _exposure(ex.get(EXPOSURE)))
    iso = ex.get(ISO)
    add("ISO", str(iso[0] if isinstance(iso, tuple) else iso) if iso else "")
    bias = _num(ex.get(BIAS))
    add(tr("노출 보정"), f"{bias:+.1f} EV" if bias else "")
    flash = ex.get(FLASH)
    if flash is not None:
        add(tr("플래시"), tr("사용") if int(flash) & 1 else tr("사용 안 함"))
    add(tr("소프트웨어"), _text(exif.get(SOFTWARE, "")))
    if shot:
        info.sections.append((tr("촬영 정보"), shot))
        info.has_exif = True

    gps = exif.get_ifd(IFD_GPS)
    if gps and 2 in gps and 4 in gps:
        lat, lon = _dms(gps[2], gps.get(1, "N")), _dms(gps[4], gps.get(3, "E"))
        if valid_gps(lat, lon):
            info.gps = (lat, lon)
            rows = [(tr("위도, 경도"), f"{lat:.5f}, {lon:.5f}")]
            alt = _num(gps.get(6))
            if alt is not None:
                rows.append((tr("고도"), f"{alt:.0f} m"))
            info.sections.append((tr("위치 (GPS)"), rows))
            info.has_exif = True
    return info


# ---------------------------------------------------------------- 사진첩 색인용 (v1.4)
@dataclass
class Shot:
    """정렬·검색·통계에 쓰는 원값. 못 읽은 항목은 빈 값."""
    taken: str = ""                 # "2025-05-01 10:20:30"
    camera: str = ""
    lens: str = ""
    width: int = 0
    height: int = 0
    gps: tuple[float, float] | None = None


def camera_name(exif) -> str:
    make, model = _text(exif.get(MAKE, "")), _text(exif.get(MODEL, ""))
    return model if make and model.lower().startswith(make.lower().split()[0]) else f"{make} {model}".strip()


def valid_gps(lat, lon) -> bool:
    """빈 GPS 칸을 0,0 이나 0/0(nan)으로 채우는 기기가 많다."""
    return lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and (lat, lon) != (0, 0)


def read_shot(path: str) -> Shot:
    """파일 머리만 읽는다 (사진을 풀지 않음)."""
    shot = Shot()
    try:
        from .loader import open_with_pillow
        with open_with_pillow(path) as im:
            shot.width, shot.height = im.size
            exif = im.getexif()
        if not exif:
            return shot
        if exif.get(ORIENTATION, 1) in (5, 6, 7, 8):
            shot.width, shot.height = shot.height, shot.width
        ex = exif.get_ifd(IFD_EXIF)
        taken = _date(ex.get(DT_ORIGINAL) or exif.get(DATETIME, ""))[:19]
        try:
            time.strptime(taken, "%Y-%m-%d %H:%M:%S")
            shot.taken = taken
        except ValueError:          # "0000:00:00 …" 처럼 시계를 맞추지 않은 기기
            pass
        shot.camera, shot.lens = camera_name(exif), _text(ex.get(LENS, ""))
        gps = exif.get_ifd(IFD_GPS)
        if gps and 2 in gps and 4 in gps:
            lat, lon = _dms(gps[2], gps.get(1, "N")), _dms(gps[4], gps.get(3, "E"))
            if valid_gps(lat, lon):
                shot.gps = (lat, lon)
    except Exception:  # noqa: BLE001 - 손상 파일도 이름·날짜로는 찾을 수 있게
        pass
    return shot


# ---------------------------------------------------------------- 저장 시 정리
def clean_exif(exif, width: int, height: int, mode: str = KEEP) -> bytes:
    """픽셀에 이미 반영된 방향은 1로, 크기 태그 갱신, 필요시 GPS/전체 제거. IFD1 썸네일은 Pillow가 쓰지 않음."""
    if mode == STRIP_ALL or exif is None or not len(exif):
        return b""
    if ORIENTATION in exif:
        exif[ORIENTATION] = 1
    ex = exif.get_ifd(IFD_EXIF)
    if ex:
        ex[PIXEL_X], ex[PIXEL_Y] = width, height
    if mode == STRIP_GPS and IFD_GPS in exif:
        del exif[IFD_GPS]
    return exif.tobytes()


def source_metadata(path: str):
    """원본 파일의 (Exif 객체, ICC 프로필). 없거나 못 읽으면 (None, None)."""
    if not path or not os.path.exists(path):
        return None, None
    try:
        from .loader import open_with_pillow
        with open_with_pillow(path) as im:
            return im.getexif(), im.info.get("icc_profile")
    except Exception:  # noqa: BLE001
        return None, None


PILLOW_FORMATS = {"JPEG", "WEBP", "PNG"}   # EXIF 를 함께 쓸 수 있는 형식


def save_pillow(im, path: str, fmt: str, quality: int, exif: bytes, icc) -> None:
    """Pillow 로 저장 (EXIF/ICC 포함). JPEG 은 4:2:0 대신 고품질일 때 4:4:4."""
    kw: dict = {}
    if exif:
        kw["exif"] = exif
    if icc:
        kw["icc_profile"] = icc
    if fmt == "JPEG":
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        q = quality if quality > 0 else 92
        kw.update(quality=q, optimize=True, subsampling=0 if q >= 90 else 2)
    elif fmt == "WEBP":
        kw.update(quality=quality if quality > 0 else 90, method=4)
    elif fmt == "PNG":
        kw.update(optimize=False, compress_level=6)
    im.save(path, fmt, **kw)
