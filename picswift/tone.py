"""색조: 히스토그램 · 레벨 · 커브 (순수 함수, UI 무관 → 단위 테스트 대상).

LUT(look-up table) = 길이 256 의 0..255 정수 리스트. Pillow Image.point 로 적용(빠름).
"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from .edits import pil_to_qimage, qimage_to_pil

HIST_SIDE = 512          # 히스토그램은 축소본으로 (모양은 같고 훨씬 빠름)
IDENTITY = list(range(256))


def histogram(img: QImage, max_side: int = HIST_SIDE) -> dict[str, list[int]]:
    """R, G, B, 명도(l) 각 256칸. 빈 이미지는 빈 dict."""
    if img.isNull():
        return {}
    if max(img.width(), img.height()) > max_side:
        img = img.scaled(max_side, max_side, Qt.KeepAspectRatio, Qt.FastTransformation)
    rgb = qimage_to_pil(img).convert("RGB")
    h = rgb.histogram()
    return {"r": h[0:256], "g": h[256:512], "b": h[512:768], "l": rgb.convert("L").histogram()}


def clipping(hist: dict[str, list[int]]) -> tuple[float, float]:
    """명도 0(완전 검정) / 255(완전 흰색) 픽셀 비율 (0..1)."""
    lum = hist.get("l") or []
    total = sum(lum)
    return (lum[0] / total, lum[255] / total) if total else (0.0, 0.0)


def _clamp(v: float) -> int:
    return 0 if v < 0 else 255 if v > 255 else int(round(v))


def levels_lut(in_black: int = 0, in_white: int = 255, gamma: float = 1.0,
               out_black: int = 0, out_white: int = 255) -> list[int]:
    """입력 [in_black, in_white] 를 [out_black, out_white] 로, 중간톤은 gamma(>1 밝게)."""
    in_white = max(in_white, in_black + 1)
    gamma = max(0.1, min(10.0, gamma))
    lut = []
    for i in range(256):
        x = min(1.0, max(0.0, (i - in_black) / (in_white - in_black)))
        lut.append(_clamp(out_black + (x ** (1.0 / gamma)) * (out_white - out_black)))
    return lut


def curve_lut(points: list[tuple[float, float]]) -> list[int]:
    """조절점을 지나는 단조 3차 보간(Fritsch–Carlson). 점이 단조이면 곡선도 출렁이지 않는다.
    첫 점 왼쪽/마지막 점 오른쪽은 수평."""
    pts = sorted((float(x), float(y)) for x, y in points)
    dedup: list[tuple[float, float]] = []
    for x, y in pts:                        # 같은 x 는 마지막 것만
        if dedup and abs(dedup[-1][0] - x) < 1e-9:
            dedup[-1] = (x, y)
        else:
            dedup.append((x, y))
    pts = dedup
    if len(pts) < 2:
        return list(IDENTITY) if not pts else [_clamp(pts[0][1])] * 256
    n = len(pts)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    d = [(ys[k + 1] - ys[k]) / (xs[k + 1] - xs[k]) for k in range(n - 1)]   # 구간 기울기
    m = [d[0]] + [0.0] * (n - 2) + [d[-1]]
    for k in range(1, n - 1):
        m[k] = 0.0 if d[k - 1] * d[k] <= 0 else (d[k - 1] + d[k]) / 2
    for k in range(n - 1):                  # 넘침 방지 (단조 유지)
        if d[k] == 0:
            m[k] = m[k + 1] = 0.0
            continue
        a, b = m[k] / d[k], m[k + 1] / d[k]
        s = a * a + b * b
        if s > 9:
            t = 3 / s ** 0.5
            m[k], m[k + 1] = t * a * d[k], t * b * d[k]
    lut = []
    k = 0
    for i in range(256):
        if i <= xs[0]:
            lut.append(_clamp(ys[0]))
            continue
        if i >= xs[-1]:
            lut.append(_clamp(ys[-1]))
            continue
        while xs[k + 1] < i:
            k += 1
        h = xs[k + 1] - xs[k]
        t = (i - xs[k]) / h
        t2, t3 = t * t, t * t * t
        v = ((2 * t3 - 3 * t2 + 1) * ys[k] + (t3 - 2 * t2 + t) * h * m[k]
             + (-2 * t3 + 3 * t2) * ys[k + 1] + (t3 - t2) * h * m[k + 1])
        lut.append(_clamp(v))
    return lut


def compose(first: list[int], then: list[int]) -> list[int]:
    return [then[v] for v in first]


def auto_levels(hist: dict[str, list[int]], clip: float = 0.001) -> tuple[int, int]:
    """명도 히스토그램 양 끝에서 clip 비율만큼 잘라낸 검정점/흰점 (자동 대비)."""
    lum = hist.get("l") or []
    total = sum(lum)
    if not total:
        return 0, 255
    cut = total * clip
    acc, black = 0, 0
    for i, c in enumerate(lum):
        acc += c
        if acc > cut:
            black = i
            break
    acc, white = 0, 255
    for i in range(255, -1, -1):
        acc += lum[i]
        if acc > cut:
            white = i
            break
    if white - black < 8:          # 거의 단색 이미지는 손대지 않음
        return 0, 255
    return black, white


def apply_luts(img: QImage, rgb: list[int] | None = None, r: list[int] | None = None,
               g: list[int] | None = None, b: list[int] | None = None) -> QImage:
    """채널별 LUT 를 먼저, 그다음 공통(rgb) LUT. 알파는 그대로."""
    chans = []
    for ch in (r, g, b):
        lut = ch or IDENTITY
        chans.append(compose(lut, rgb) if rgb else lut)
    if all(c == IDENTITY for c in chans):
        return img
    im = qimage_to_pil(img)
    alpha = im.getchannel("A") if im.mode == "RGBA" else None
    out = im.convert("RGB").point(chans[0] + chans[1] + chans[2])
    if alpha is not None:
        out.putalpha(alpha)
    return pil_to_qimage(out)


def auto_enhance(img: QImage) -> QImage:
    """한 번에 보정: 자동 대비 + 어둡거나 밝은 중간톤을 살짝 가운데로 + 채도 조금 (v1.4)."""
    from .edits import adjust
    hist = histogram(img)
    black, white = auto_levels(hist)
    black, white = min(black, 60), max(white, 195)      # 안개·야경처럼 의도된 톤을 과하게 펴지 않게
    lum = hist.get("l") or []
    total, acc, median = sum(lum), 0, 128
    for i, c in enumerate(lum):
        acc += c
        if acc * 2 >= total:
            median = i
            break
    x = min(0.98, max(0.02, (median - black) / (white - black)))
    gamma = min(1.35, max(0.85, 1 + (math.log(x) / math.log(0.45) - 1) * 0.5))
    if total and black == 0 and white == 255 and abs(gamma - 1) < 0.03:
        return adjust(img, saturation=1.08)
    return adjust(apply_luts(img, rgb=levels_lut(black, white, gamma)), saturation=1.08)
