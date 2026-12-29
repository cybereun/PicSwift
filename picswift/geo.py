"""오프라인 장소 이름: 위도·경도 → 나라 / 시도 / 시군구 / 읍면동 (인터넷에 아무것도 보내지 않음).

지명은 GeoNames(CC BY 4.0), 나라·시도 이름과 지도 모양은 Natural Earth(퍼블릭 도메인).
tools/build_geodata.py 가 만든 picswift/data/*.gz 를 처음 쓸 때 한 번만 읽는다.
가장 가까운 지명을 고르는 방식이라 행정구역 경계 근처에서는 옆 동네로 나올 수 있다.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import threading
from dataclasses import dataclass

from . import i18n

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
MAX_KM = 120.0              # 이보다 멀면 이름 없음 (바다 한가운데 등)


@dataclass(frozen=True)
class Place:
    country: str = ""       # ISO 두 글자
    admin: str = ""         # "KR.01"
    city: str = ""
    city_en: str = ""
    district: str = ""
    district_en: str = ""

    def parts(self) -> list[str]:
        """넓은 곳 → 좁은 곳, 현재 언어로. 빈 항목·반복은 뺀다."""
        en = i18n.language() == "en"
        out: list[str] = []
        for s in (country_name(self.country), admin_name(self.admin),
                  self.city_en if en else self.city, self.district_en if en else self.district):
            if s and s not in out:
                out.append(s)
        return out

    def label(self) -> str:
        """화면 표시용: 국내는 나라 이름을 뺀다. '제주특별자치도 제주시 애월읍'."""
        p = self.parts()
        if self.country == "KR" and len(p) > 1:
            p = p[1:]
        return ", ".join(reversed(p)) if i18n.language() == "en" else " ".join(p)


@dataclass(frozen=True)
class Spot:
    lat: float
    lon: float
    place: Place
    population: int = 0


NOWHERE = Place()
_spots: list[Spot] = []
_labels: list[Spot] = []
_grid: dict[tuple[int, int], list[Spot]] = {}
_countries: dict[str, tuple[str, str]] = {}
_admins: dict[str, tuple[str, str]] = {}
_loaded = False
_lock = threading.Lock()


def load() -> None:
    if not _loaded:
        with _lock:                 # 검색 스레드와 화면이 동시에 처음 부를 수 있다
            if not _loaded:
                _load()


def _load() -> None:
    global _loaded
    spots: list[Spot] = []
    grid: dict[tuple[int, int], list[Spot]] = {}
    with gzip.open(os.path.join(DATA, "places.tsv.gz"), "rt", encoding="utf-8") as f:
        for ln in f:
            r = ln.rstrip("\n").split("\t")
            if r[0] == "C":
                _countries[r[1]] = (r[2], r[3])
            elif r[0] == "A":
                _admins[r[1]] = (r[2], r[3])
            else:
                s = Spot(float(r[1]), float(r[2]),
                         Place(r[3], f"{r[3]}.{r[4]}" if r[4] else "", r[5], r[6], r[7], r[8]), int(r[9] or 0))
                if r[0] == "L":
                    _labels.append(s)
                    continue
                spots.append(s)
                grid.setdefault((math.floor(s.lat), math.floor(s.lon)), []).append(s)
    _spots.extend(spots)
    _grid.update(grid)
    _loaded = True


def country_name(code: str) -> str:
    load()
    names = _countries.get(code)
    return names[i18n.language() == "en"] if names else code


def admin_name(code: str) -> str:
    load()
    names = _admins.get(code)
    return names[i18n.language() == "en"] if names else ""


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    a, b = math.radians(lat1), math.radians(lat2)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742.0 * math.asin(min(1.0, math.sqrt(h)))


def lookup(lat: float, lon: float) -> Place:
    """가장 가까운 지명. 1도 칸을 가까운 고리부터 넓혀 가며 찾는다."""
    load()
    best, best_km = NOWHERE, MAX_KM
    cy, cx = math.floor(lat), math.floor(lon)
    kx = 111.0 * max(0.1, math.cos(math.radians(lat)))
    for ring in range(0, 13):
        # 이 고리의 칸은 적어도 (ring-1)칸 떨어져 있다 → 더 볼 필요 없으면 끝
        if ring and (ring - 1) * min(111.0, kx) > best_km:
            break
        for dy in range(-ring, ring + 1):
            for dx in range(-ring, ring + 1):
                if max(abs(dx), abs(dy)) != ring:
                    continue
                for s in _grid.get((cy + dy, (cx + dx + 180) % 360 - 180), ()):
                    km = distance_km(lat, lon, s.lat, s.lon)
                    if km < best_km:
                        best, best_km = s.place, km
    return best


def search(text: str, limit: int = 30) -> list[Spot]:
    """장소 이름으로 찾기 (한글·영어, 여러 낱말은 모두 포함). 이름이 딱 맞고 큰 도시부터."""
    load()
    words = text.casefold().split()
    if not words:
        return []
    hits = []
    for s in _labels + _spots:
        p = s.place
        a = _admins.get(p.admin, ("", ""))
        c = _countries.get(p.country, ("", ""))
        own = (p.district or p.city or a[0]).casefold(), (p.district_en or p.city_en or a[1]).casefold()
        if not any(w in own[0] or w in own[1] for w in words):
            continue
        hay = f"{own[0]} {own[1]} {p.city} {p.city_en} {a[0]} {a[1]} {c[0]} {c[1]}".casefold()
        if all(w in hay for w in words):
            exact = 0 if words[-1] in own else 1 if any(o.startswith(words[-1]) for o in own) else 2
            hits.append((exact, -s.population, len(own[0]), s))
    hits.sort(key=lambda h: h[:3])
    return [h[3] for h in hits[:limit]]


def big_places() -> list[Spot]:
    """지도 이름표 후보: 인구 많은 순."""
    load()
    return sorted(_labels + [s for s in _spots if s.population >= 5000], key=lambda s: -s.population)


def spot_name(s: Spot) -> str:
    p = s.place
    en = i18n.language() == "en"
    return ((p.district_en or p.city_en) if en else (p.district or p.city)) or admin_name(p.admin)


# ---------------------------------------------------------------- 지도 모양 (Web Mercator 0..1)
def mercator(lat: float, lon: float) -> tuple[float, float]:
    lat = max(-85.0511, min(85.0511, lat))
    return (lon + 180.0) / 360.0, 0.5 - math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) / (2 * math.pi)


def unmercator(x: float, y: float) -> tuple[float, float]:
    return math.degrees(2 * math.atan(math.exp((0.5 - y) * 2 * math.pi)) - math.pi / 2), x * 360.0 - 180.0


def shapes() -> dict[str, list[list[tuple[float, float]]]]:
    """{'land': [외곽선…], 'provinces': […]} — 점은 메르카토르 0..1 좌표."""
    with gzip.open(os.path.join(DATA, "shapes.json.gz"), "rt", encoding="utf-8") as f:
        raw = json.load(f)
    k = raw["scale"]
    out: dict[str, list] = {}
    for name in ("land", "provinces"):
        out[name] = []
        for flat in raw[name]:
            pts, x, y = [], 0, 0
            for i in range(0, len(flat), 2):
                x += flat[i]
                y += flat[i + 1]
                pts.append(mercator(y / k, x / k))
            out[name].append(pts)
    return out
