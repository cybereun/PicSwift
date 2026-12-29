"""사진첩 색인: 등록한 폴더의 사진을 날짜·장소·카메라로 찾고 통계를 낸다 (v1.4).

원본 사진은 읽기만 한다. 색인과 직접 지정한 위치는 앱 데이터 폴더의 library.db 에 둔다.
- Library : DB + 메모리 목록 (화면 스레드에서만 사용)
- Scanner : 폴더를 훑어 새로 생기거나 바뀐 파일만 읽는 스레드 (DB 는 만지지 않고 결과만 보낸다)
"""
from __future__ import annotations

import csv
import os
import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QThread, Signal

from . import geo, i18n, metadata, ratings
from .geo import NOWHERE, Place
from .i18n import tr
from .utils import human_size, is_image, natural_key

BATCH = 60                       # 이만큼 읽을 때마다 화면에 반영
SKIP_DIRS = {"$recycle.bin", "system volume information", "appdata", "node_modules", "__pycache__"}
CLOUD_ONLY = 0x400000 | 0x40000 | 0x1000   # 온라인 전용 파일(OneDrive·Google Drive): 읽으면 내려받기가 시작된다
# 파일 이름의 날짜: IMG_20250501_102030, 2025-05-01 10.20.30, KakaoTalk_20250501_102030123
_NAME_DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)[-_.]?(0[1-9]|1[0-2])[-_.]?(0[1-9]|[12]\d|3[01])"
                        r"(?:[-_ .T]*([01]\d|2[0-3])[-_.:]?([0-5]\d)[-_.:]?([0-5]\d))?")


@dataclass(slots=True)
class Photo:
    path: str
    size: int
    mtime: float
    taken: str                   # "YYYY-MM-DD HH:MM:SS" — 항상 채워져 있다
    source: str = "file"         # 날짜 출처: exif | name | file
    camera: str = ""
    lens: str = ""
    width: int = 0
    height: int = 0
    lat: float | None = None
    lon: float | None = None
    place: Place = NOWHERE
    manual: bool = False         # 위치를 사용자가 직접 지정
    hay: str = ""                # 검색용 소문자 문자열

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def folder(self) -> str:
        return os.path.dirname(self.path)

    @property
    def located(self) -> bool:
        return self.lat is not None


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def is_under(path: str, folder: str) -> bool:
    p, f = _norm(path), _norm(folder).rstrip("\\/")
    return p == f or p.startswith(f + os.sep)


def guess_taken(name: str, mtime: float) -> tuple[str, str]:
    m = _NAME_DATE.search(os.path.splitext(name)[0])
    if m:
        y, mo, d, h, mi, s = m.groups()
        text = f"{y}-{mo}-{d} {h or '00'}:{mi or '00'}:{s or '00'}"
        try:
            time.strptime(text, "%Y-%m-%d %H:%M:%S")
            return text, "name"
        except ValueError:
            pass
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(max(0, mtime))), "file"


def read_photo(path: str, size: int, mtime: float, online: bool = False) -> Photo:
    shot = metadata.Shot() if online else metadata.read_shot(path)
    taken, source = (shot.taken, "exif") if shot.taken else guess_taken(os.path.basename(path), mtime)
    p = Photo(path, size, mtime, taken, source, shot.camera, shot.lens, shot.width, shot.height)
    if shot.gps:
        p.lat, p.lon = shot.gps
        p.place = geo.lookup(*shot.gps)
    return p


# ---------------------------------------------------------------- 폴더 훑기
class Scanner(QThread):
    batch = Signal(object)               # list[Photo]
    progress = Signal(int)               # 지금까지 확인한 사진 수
    done = Signal(object, object, object) # 본 파일 키, 훑은 루트, 읽지 못한 폴더

    def __init__(self, roots: list[str], known: dict[str, tuple[int, float]], parent=None):
        super().__init__(parent)
        self.roots, self.known = list(roots), known
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        seen: set[str] = set()
        walked, errors, out = [], [], []
        for root in self.roots:
            if not os.path.isdir(root):      # 연결 안 된 드라이브: 기록을 지우지 않는다
                continue
            walked.append(root)
            stack = [root]
            while stack:
                folder = stack.pop()
                try:
                    with os.scandir(folder) as it:
                        entries = list(it)
                except OSError:
                    errors.append(folder)
                    continue
                for e in entries:
                    if self._stop:
                        return
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if not e.name.startswith(".") and e.name.lower() not in SKIP_DIRS:
                                stack.append(e.path)
                            continue
                        if not is_image(e.name) or not e.is_file():
                            continue
                        st = e.stat()
                    except OSError:
                        continue
                    k = _norm(e.path)
                    seen.add(k)
                    if len(seen) % 500 == 0:
                        self.progress.emit(len(seen))
                    online = bool(getattr(st, "st_file_attributes", 0) & CLOUD_ONLY)
                    size = -1 if online else st.st_size      # 내려받은 뒤에는 크기가 달라져 다시 읽는다
                    if self.known.get(k) == (size, st.st_mtime):
                        continue
                    out.append(read_photo(e.path, size, st.st_mtime, online))
                    if len(out) >= BATCH:
                        self.batch.emit(out)
                        out = []
                        self.progress.emit(len(seen))
        if out:
            self.batch.emit(out)
        self.done.emit(seen, walked, errors)


# ---------------------------------------------------------------- 저장소
class Library(QObject):
    changed = Signal()                   # 목록이 바뀜 (화면 다시 그리기)
    scanning = Signal(bool, int)         # 진행 중인지, 확인한 사진 수

    def __init__(self, folder: str | None = None, parent=None):
        super().__init__(parent)
        folder = folder or ratings.default_data_dir()
        os.makedirs(folder, exist_ok=True)
        self._db = sqlite3.connect(os.path.join(folder, "library.db"))
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS roots (path TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS photos (key TEXT PRIMARY KEY, path TEXT, size INTEGER, mtime REAL, taken TEXT,
                source TEXT, camera TEXT, lens TEXT, width INTEGER, height INTEGER, lat REAL, lon REAL,
                country TEXT, admin TEXT, city TEXT, city_en TEXT, district TEXT, district_en TEXT);
            CREATE TABLE IF NOT EXISTS locations (key TEXT PRIMARY KEY, lat REAL NOT NULL, lon REAL NOT NULL);
        """)
        self._db.commit()
        self.roots = [r[0] for r in self._db.execute("SELECT path FROM roots ORDER BY path")]
        self._manual = {k: (la, lo) for k, la, lo in self._db.execute("SELECT key, lat, lon FROM locations")}
        self._photos: dict[str, Photo] = {}
        for r in self._db.execute("SELECT * FROM photos"):
            self._remember(r[0], Photo(*r[1:12], Place(*r[12:18])))
        self._scanner: Scanner | None = None
        self._finished: Scanner | None = None
        self._again = False
        self.last_scan = 0.0

    def close(self) -> None:
        if self._scanner is not None:
            self._again = False
            self._scanner.stop()
            self._scanner.wait()
            self._scanner = None
        self._db.close()

    # ------------------------------------------------------------ 목록
    def photos(self) -> list[Photo]:
        return list(self._photos.values())

    def get(self, path: str) -> Photo | None:
        return self._photos.get(_norm(path))

    def covers(self, path: str) -> bool:
        return any(is_under(path, r) for r in self.roots)

    def _remember(self, k: str, p: Photo) -> None:
        """직접 지정한 위치를 덧씌우고 검색 문자열을 만든다."""
        spot = self._manual.get(k)
        if spot:
            p.lat, p.lon = spot
            p.place, p.manual = geo.lookup(*spot), True
        pl = p.place
        words = [p.path, p.taken[:10], p.camera, p.lens, pl.city, pl.city_en, pl.district, pl.district_en]
        if pl.country:
            words += [geo.country_name(pl.country), geo.admin_name(pl.admin)]
        y, m, d = p.taken[:4], int(p.taken[5:7]), int(p.taken[8:10])
        words.append(tr("{y}년 {m}월 {d}일").format(y=y, m=m, d=d))
        p.hay = " ".join(words).casefold()
        self._photos[k] = p

    def _store(self, items: list[Photo]) -> None:
        rows = []
        for p in items:
            pl = p.place
            rows.append((_norm(p.path), p.path, p.size, p.mtime, p.taken, p.source, p.camera, p.lens, p.width, p.height,
                         p.lat, p.lon, pl.country, pl.admin, pl.city, pl.city_en, pl.district, pl.district_en))
        self._db.executemany(f"INSERT OR REPLACE INTO photos VALUES({','.join('?' * 18)})", rows)
        self._db.commit()
        for row, p in zip(rows, items):
            self._remember(row[0], p)

    def _forget(self, keys: list[str]) -> None:
        self._db.executemany("DELETE FROM photos WHERE key=?", [(k,) for k in keys])
        self._db.commit()
        for k in keys:
            self._photos.pop(k, None)

    # ------------------------------------------------------------ 폴더 등록
    def add_root(self, folder: str) -> bool:
        """이미 포함된 폴더면 False. 등록된 폴더의 상위를 넣으면 하나로 합친다."""
        folder = os.path.normpath(os.path.abspath(folder))
        if not os.path.isdir(folder) or self.covers(folder):
            return False
        self.roots = sorted([r for r in self.roots if not is_under(r, folder)] + [folder])
        self._save_roots()
        self.scan()
        return True

    def remove_root(self, folder: str) -> None:
        """사진첩에서만 뺀다 (파일은 그대로)."""
        self.roots = [r for r in self.roots if _norm(r) != _norm(folder)]
        self._save_roots()
        self._forget([k for k, p in self._photos.items() if not self.covers(p.path)])
        self.changed.emit()

    def _save_roots(self) -> None:
        self._db.execute("DELETE FROM roots")
        self._db.executemany("INSERT INTO roots VALUES(?)", [(r,) for r in self.roots])
        self._db.commit()

    # ------------------------------------------------------------ 훑기
    def scan(self) -> None:
        if self._scanner is not None:        # 진행 중이면 끝난 뒤 한 번 더
            self._again = True
            return
        if not self.roots:
            return
        self._again = False
        self._scanner = Scanner(self.roots, {k: (p.size, p.mtime) for k, p in self._photos.items()})
        self._scanner.batch.connect(self._on_batch)
        self._scanner.progress.connect(lambda n: self.scanning.emit(True, n))
        self._scanner.done.connect(self._on_done)
        self._scanner.finished.connect(self._on_finished)
        self.scanning.emit(True, 0)
        self._scanner.start(QThread.LowPriority)

    def is_scanning(self) -> bool:
        return self._scanner is not None

    def _on_batch(self, items: list[Photo]) -> None:
        items = [p for p in items if self.covers(p.path)]    # 훑는 동안 뺀 폴더
        self._store(items)
        self.changed.emit()

    def _on_done(self, seen: set, walked: list, errors: list) -> None:
        gone = [k for k in self._photos if k not in seen and any(is_under(k, r) for r in walked)
                and not any(is_under(k, e) for e in errors) and not os.path.exists(self._photos[k].path)]
        if gone:
            self._forget(gone)
            self.changed.emit()

    def _on_finished(self) -> None:
        if self._scanner is None:            # 닫는 중
            return
        # deleteLater 를 쓰지 않는다: 삭제가 예약된 채로 Library 가 먼저 사라지면(창 닫기) 프로세스가 죽는다.
        # 부모 없이 만들고, 완전히 끝난 뒤 다음 훑기 때까지 참조만 들고 있는다.
        self._scanner.wait()
        self._finished, self._scanner = self._scanner, None
        self.last_scan = time.monotonic()
        self.scanning.emit(False, len(self._photos))
        if self._again:
            self.scan()

    # ------------------------------------------------------------ 앱 안에서 생긴 변경
    def refresh_file(self, path: str) -> None:
        """저장·복사로 생기거나 바뀐 파일 하나를 바로 반영."""
        if not self.covers(path) or not is_image(path):
            return
        try:
            st = os.stat(path)
        except OSError:
            return
        self._store([read_photo(os.path.normpath(path), st.st_size, st.st_mtime)])
        self.changed.emit()

    def remove(self, paths: list[str]) -> None:
        keys = [_norm(p) for p in paths]
        self._forget([k for k in keys if k in self._photos])
        self._db.executemany("DELETE FROM locations WHERE key=?", [(k,) for k in keys])
        self._db.commit()
        for k in keys:
            self._manual.pop(k, None)
        self.changed.emit()

    def moved(self, pairs: list[tuple[str, str]]) -> None:
        """파일을 옮겼을 때: 직접 지정한 위치도 따라간다."""
        for old, new in pairs:
            spot = self._manual.get(_norm(old))
            if spot:
                self._put_location(_norm(new), spot)
            self.refresh_file(new)
        self.remove([old for old, new in pairs if _norm(old) != _norm(new)])   # 대소문자만 바꾼 이름은 같은 기록

    # ------------------------------------------------------------ 위치 직접 지정
    def _put_location(self, k: str, spot: tuple[float, float] | None) -> None:
        if spot is None:
            self._manual.pop(k, None)
            self._db.execute("DELETE FROM locations WHERE key=?", (k,))
        else:
            self._manual[k] = spot
            self._db.execute("INSERT OR REPLACE INTO locations VALUES(?,?,?)", (k, *spot))
        self._db.commit()

    def set_location(self, paths: list[str], spot: tuple[float, float] | None) -> None:
        """None = 직접 지정한 위치를 지우고 사진에 든 GPS 로 되돌린다."""
        for path in paths:
            k = _norm(path)
            if k not in self._photos:
                continue
            self._put_location(k, spot)
            row = self._db.execute("SELECT * FROM photos WHERE key=?", (k,)).fetchone()
            self._remember(k, Photo(*row[1:12], Place(*row[12:18])))
        self.changed.emit()


# ---------------------------------------------------------------- 찾기 (순수 함수)
@dataclass
class Query:
    kind: str = "all"            # all fav recent located nowhere folder year month country admin city camera paths
    value: object = None
    text: str = ""
    marks: str = "all"           # ratings.FILTERS
    order: str = "new"           # new old name


def city_key(p: Photo) -> tuple[str, str, str]:
    return p.place.country, p.place.admin, p.place.city_en if i18n.language() == "en" else p.place.city


def in_group(p: Photo, kind: str, value) -> bool:
    if kind == "located":
        return p.located
    if kind == "nowhere":
        return not p.located
    if kind == "folder":
        return is_under(p.path, value)
    if kind in ("year", "month", "recent"):
        return p.taken >= value if kind == "recent" else p.taken.startswith(value)
    if kind == "country":
        return p.place.country == value
    if kind == "admin":
        return p.place.admin == value
    if kind == "city":
        return city_key(p) == value
    if kind == "camera":
        return p.camera == value
    if kind == "paths":
        return p.path in value
    return True


def find(photos: list[Photo], q: Query, store: ratings.MarkStore) -> list[Photo]:
    out = [p for p in photos if in_group(p, q.kind, q.value)] if q.kind not in ("all", "fav") else list(photos)
    words = q.text.casefold().split()
    if words:
        out = [p for p in out if all(w in p.hay for w in words)]
    flt = "r1" if q.kind == "fav" and q.marks == "all" else q.marks
    if flt != "all":
        marks = store.get_many([p.path for p in out])
        out = [p for p in out if ratings.matches(marks[p.path], flt)]
    if q.order == "name":
        out.sort(key=lambda p: natural_key(p.name))
    else:
        out.sort(key=lambda p: (p.taken, natural_key(p.name)), reverse=q.order == "new")
    return out


# ---------------------------------------------------------------- 통계 (순수 함수)
@dataclass
class Stats:
    total: int = 0
    size: int = 0
    located: int = 0
    days: int = 0
    cities: list[tuple[tuple, int]] = field(default_factory=list)       # (city_key, 장수) 많은 순
    countries: list[tuple[str, int]] = field(default_factory=list)
    cameras: list[tuple[str, int]] = field(default_factory=list)
    by_year: list[tuple[str, int]] = field(default_factory=list)
    by_month: list[int] = field(default_factory=lambda: [0] * 12)
    by_hour: list[int] = field(default_factory=lambda: [0] * 24)
    by_weekday: list[int] = field(default_factory=lambda: [0] * 7)      # 월요일부터
    timed: int = 0               # 촬영 시각을 믿을 수 있는 사진 (EXIF)


def stats(photos: list[Photo]) -> Stats:
    s = Stats(total=len(photos))
    cities, countries, cameras, years, days = Counter(), Counter(), Counter(), Counter(), set()
    weekday: dict[str, int] = {}
    for p in photos:
        s.size += max(0, p.size)
        day = p.taken[:10]
        days.add(day)
        years[p.taken[:4]] += 1
        s.by_month[int(p.taken[5:7]) - 1] += 1
        if day not in weekday:
            weekday[day] = time.strptime(day, "%Y-%m-%d").tm_wday
        s.by_weekday[weekday[day]] += 1
        if p.source == "exif":
            s.timed += 1
            s.by_hour[int(p.taken[11:13])] += 1
        if p.located:
            s.located += 1
            if p.place.country:
                cities[city_key(p)] += 1
                countries[p.place.country] += 1
        if p.camera:
            cameras[p.camera] += 1
    s.days = len(days)
    s.cities, s.countries, s.cameras = cities.most_common(), countries.most_common(), cameras.most_common()
    if years:                    # 사진이 없는 해도 0 으로 (시간 축이 끊기지 않게)
        s.by_year = [(str(y), years.get(str(y), 0)) for y in range(int(min(years)), int(max(years)) + 1)]
    return s


def city_name(key: tuple[str, str, str]) -> str:
    """'제주시', 같은 이름이 헷갈리지 않게 시도를 붙인다: '제주특별자치도 제주시'."""
    country, admin, city = key
    a = geo.admin_name(admin)
    if i18n.language() == "en":
        return ", ".join(x for x in (city, a if a != city else "") if x) or geo.country_name(country)
    return " ".join(x for x in (a if a != city else "", city) if x) or geo.country_name(country)


def _cell(text: str) -> str:
    """엑셀이 파일 이름·카메라 이름을 수식으로 실행하지 않게."""
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def export_csv(photos: list[Photo], store: ratings.MarkStore, path: str) -> None:
    marks = store.get_many([p.path for p in photos])
    with open(path, "w", newline="", encoding="utf-8-sig") as f:      # BOM: 엑셀에서 한글이 깨지지 않게
        w = csv.writer(f)
        w.writerow([tr("이름"), tr("촬영 날짜"), tr("장소"), tr("위도"), tr("경도"), tr("카메라"), tr("렌즈"),
                    tr("가로"), tr("세로"), tr("크기"), tr("별점"), tr("폴더")])
        for p in photos:
            w.writerow([_cell(p.name), p.taken, _cell(p.place.label()), "" if p.lat is None else f"{p.lat:.6f}",
                        "" if p.lon is None else f"{p.lon:.6f}", _cell(p.camera), _cell(p.lens), p.width, p.height,
                        human_size(max(0, p.size)), marks[p.path].rating or "", _cell(p.folder)])
