"""지도 위젯: 오프라인 지도(앱에 든 해안선·지명) + 선택한 경우에만 OpenStreetMap 상세 지도 (v1.4).

좌표는 Web Mercator 를 0..1 로 정규화한 값. 확대 단계 z 에서 세계의 너비 = 256 × 2^z 픽셀.
"""
from __future__ import annotations

import math
import os
import queue
import threading
import time
from collections import OrderedDict

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QToolTip, QWidget

from . import REPO, __version__, geo, theme
from .i18n import tr
from .photogrid import cover_rect, draw_pin
from .ratings import default_data_dir
from .thumbs import Thumbs

MIN_Z, MAX_Z = 1.0, 18.0
TILE = 256
TILE_DAYS = 30                   # 받은 타일은 이 기간 동안 다시 받지 않는다 (OSM 이용 규칙: 7일 이상)
TILE_MEMORY = 200
CLUSTER = 64                     # 이 픽셀 안의 사진은 하나로 묶는다
MARK = 46


def tile_url(z: int, x: int, y: int) -> str:
    return os.environ.get("PICSWIFT_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png").format(z=z, x=x, y=y)


# ---------------------------------------------------------------- 상세 지도 타일 (켰을 때만)
class Tiles(QObject):
    ready = Signal()
    _got = Signal(tuple, QImage)

    def __init__(self, parent=None, folder: str | None = None):
        super().__init__(parent)
        self.folder = folder or os.path.join(default_data_dir(), "tiles")
        self._mem: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._failed: dict[tuple, float] = {}
        self._busy: set[tuple] = set()
        self._jobs: queue.LifoQueue = queue.LifoQueue()      # 방금 본 곳 먼저
        self._wanted: set[tuple] = set()
        self._started = False
        self._got.connect(self._on_got)

    @property
    def offline(self) -> bool:
        """최근 요청이 모두 실패 (인터넷 끊김)."""
        return bool(self._failed) and not self._mem

    def get(self, key: tuple) -> QPixmap | None:
        pm = self._mem.get(key)
        if pm is not None:
            self._mem.move_to_end(key)
        return pm

    def want(self, keys: list[tuple]) -> None:
        self._wanted = set(keys)
        for k in keys:
            if k in self._mem or k in self._busy or time.monotonic() - self._failed.get(k, -1e9) < 30:
                continue
            self._busy.add(k)
            self._jobs.put(k)
        if not self._started and self._busy:
            self._started = True
            for _ in range(2):                               # OSM 이용 규칙: 동시 연결은 적게
                threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        while True:
            k = self._jobs.get()
            img = QImage() if k not in self._wanted else self._fetch(k)
            try:
                self._got.emit(k, img)
            except RuntimeError:                             # 창이 닫힘
                return

    def _fetch(self, k: tuple) -> QImage:
        path = os.path.join(self.folder, "_".join(map(str, k)) + ".png")
        try:
            if time.time() - os.path.getmtime(path) < TILE_DAYS * 86400:
                img = QImage(path)
                if not img.isNull():
                    return img
        except OSError:
            pass
        try:
            import urllib.request
            req = urllib.request.Request(tile_url(*k), headers={
                "User-Agent": f"PicSwift/{__version__} (+https://github.com/{REPO})"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = r.read(2_000_000)
            img = QImage.fromData(data)
            if not img.isNull():
                os.makedirs(self.folder, exist_ok=True)
                with open(path, "wb") as f:
                    f.write(data)
            return img
        except Exception:  # noqa: BLE001 - 오프라인이면 기본 지도로 충분
            return QImage(path)                              # 오래됐어도 있으면 쓴다

    def _on_got(self, k: tuple, img: QImage) -> None:
        self._busy.discard(k)
        if img.isNull():
            if k in self._wanted:
                self._failed[k] = time.monotonic()
        else:
            self._failed.pop(k, None)
            self._mem[k] = QPixmap.fromImage(img)
            while len(self._mem) > TILE_MEMORY:
                self._mem.popitem(last=False)
        self.ready.emit()


# ---------------------------------------------------------------- 오프라인 지도 모양
class _Shape:
    __slots__ = ("pts", "rough", "box")

    def __init__(self, pts: list[tuple[float, float]]):
        self.pts = pts
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        self.box = (min(xs), min(ys), max(xs), max(ys))
        self.rough = [pts[0]]                                # 세계 지도 크기에서 쓰는 간단한 모양
        for p in pts[1:]:
            q = self.rough[-1]
            if abs(p[0] - q[0]) + abs(p[1] - q[1]) > 1 / 3000:
                self.rough.append(p)


_shapes: dict[str, list[_Shape]] = {}
_labels: list[tuple[float, float, str, int]] = []


def _load_shapes() -> None:
    if not _shapes:
        _shapes.update({k: [_Shape(r) for r in rings] for k, rings in geo.shapes().items()})
        _labels.extend((*geo.mercator(s.lat, s.lon), geo.spot_name(s), s.population) for s in geo.big_places())


def clip_polygon(pts: list[tuple[float, float]], x0: float, y0: float, x1: float, y1: float) -> list[tuple[float, float]]:
    """Sutherland–Hodgman: 크게 확대했을 때 화면 밖의 먼 점이 그리기 한계를 넘지 않게 자른다."""
    for axis, limit, sign in ((0, x0, 1), (0, x1, -1), (1, y0, 1), (1, y1, -1)):
        out, n = [], len(pts)
        for i in range(n):
            a, b = pts[i - 1], pts[i]
            ia, ib = (a[axis] - limit) * sign >= 0, (b[axis] - limit) * sign >= 0
            if ia != ib:
                t = (limit - a[axis]) / (b[axis] - a[axis])
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            if ib:
                out.append(b)
        pts = out
        if not pts:
            break
    return pts


# ---------------------------------------------------------------- 사진 묶음
class Cluster:
    __slots__ = ("x", "y", "photos")

    def __init__(self, x: float, y: float, photos: list):
        self.x, self.y, self.photos = x, y, photos


def make_clusters(points: list[tuple[float, float, object]], z: float) -> list[Cluster]:
    """가까운 사진끼리 묶는다: 격자로 모은 뒤, 큰 묶음이 옆 칸의 작은 묶음을 흡수."""
    cell = CLUSTER / (TILE * 2 ** z)
    grid: dict[tuple[int, int], list] = {}
    for x, y, photo in points:
        g = grid.setdefault((int(x / cell), int(y / cell)), [0.0, 0.0, []])
        g[0] += x
        g[1] += y
        g[2].append(photo)
    out, taken = [], set()
    for key, (sx, sy, photos) in sorted(grid.items(), key=lambda kv: -len(kv[1][2])):
        if key in taken:
            continue
        taken.add(key)
        n = len(photos)
        cx, cy, members = sx / n, sy / n, list(photos)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                k2 = (key[0] + dx, key[1] + dy)
                g = grid.get(k2)
                if g is None or k2 in taken:
                    continue
                m = len(g[2])
                if math.hypot(g[0] / m - cx, g[1] / m - cy) < cell * 0.85:
                    taken.add(k2)
                    members += g[2]
        out.append(Cluster(cx, cy, members))
    return out


class MapWidget(QWidget):
    clusterClicked = Signal(list)        # list[Photo]
    picked = Signal(float, float)        # 위치 고르기 모드에서 누른 곳
    backgroundClicked = Signal()

    def __init__(self, thumbs: Thumbs | None = None, parent=None, pick: bool = False):
        super().__init__(parent)
        self.thumbs = thumbs
        self.pick = pick
        self.pin: tuple[float, float] | None = None          # 고르기 모드의 현재 위치 (위도, 경도)
        self.online = False
        self.tiles = Tiles(self)
        self.tiles.ready.connect(self._on_tiles)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(240, 200)
        self.cx, self.cy = geo.mercator(36.3, 127.8)         # 처음 = 한국
        self.z = 6.6
        self._points: list[tuple[float, float, object]] = []
        self._clusters: list[Cluster] = []
        self._cluster_z = None
        self.active: set[str] = set()                        # 강조할 사진 경로
        self._base: QPixmap | None = None
        self._base_key: tuple = ()
        self._drag: QPointF | None = None
        self._moved = False
        self._hover: Cluster | None = None
        self._pending_fit: tuple | None = None
        self._thumb_timer = QTimer(self, singleShot=True, interval=60)
        self._thumb_timer.timeout.connect(self._want_thumbs)
        if thumbs is not None:
            thumbs.ready.connect(lambda _p: self.isVisible() and self.update())

    # ------------------------------------------------------------ 내용
    def set_photos(self, photos: list) -> None:
        self._points = [(*geo.mercator(p.lat, p.lon), p) for p in photos if p.located]
        self._cluster_z = None
        self._hover = None
        self.update()
        self._thumb_timer.start()

    def set_online(self, on: bool) -> None:
        self.online = on
        self.update()

    def set_pin(self, lat: float, lon: float, zoom: float | None = None) -> None:
        self.pin = (lat, lon)
        if zoom is not None:
            self.look_at(lat, lon, zoom)
        self.update()

    # ------------------------------------------------------------ 보기
    def scale(self) -> float:
        return TILE * 2 ** self.z

    def to_screen(self, x: float, y: float) -> QPointF:
        s = self.scale()
        return QPointF((x - self.cx) * s + self.width() / 2, (y - self.cy) * s + self.height() / 2)

    def to_world(self, p: QPointF) -> tuple[float, float]:
        s = self.scale()
        return self.cx + (p.x() - self.width() / 2) / s, self.cy + (p.y() - self.height() / 2) / s

    def look_at(self, lat: float, lon: float, zoom: float) -> None:
        self.cx, self.cy = geo.mercator(lat, lon)
        self.z = max(MIN_Z, min(MAX_Z, zoom))
        self._view_changed()

    def fit(self, photos: list) -> None:
        """사진들이 모두 보이게."""
        pts = [geo.mercator(p.lat, p.lon) for p in photos if p.located]
        if not pts:
            return
        if not self.isVisible():                             # 크기가 정해진 뒤에
            self._pending_fit = (list(photos),)
            return
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        self.cx, self.cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        w, h = max(max(xs) - min(xs), 1e-9), max(max(ys) - min(ys), 1e-9)
        room = math.log2(min(max(80, self.width() - 140) / w, max(80, self.height() - 140) / h) / TILE)
        self.z = max(MIN_Z, min(14.0, room))
        self._view_changed()

    def zoom_by(self, d: float, anchor: QPointF | None = None) -> None:
        anchor = anchor or QPointF(self.width() / 2, self.height() / 2)
        before = self.to_world(anchor)
        self.z = max(MIN_Z, min(MAX_Z, self.z + d))
        after = self.to_world(anchor)
        self.cx += before[0] - after[0]
        self.cy += before[1] - after[1]
        self._view_changed()

    def _view_changed(self) -> None:
        self.cx, self.cy = max(0.0, min(1.0, self.cx)), max(0.0, min(1.0, self.cy))
        self._hover = None
        self.update()
        self._thumb_timer.start()

    def _on_tiles(self) -> None:
        if self.online:
            self.update()

    def clusters(self) -> list[Cluster]:
        level = round(self.z * 2) / 2                        # 조금 움직일 때마다 묶음이 바뀌지 않게
        if self._cluster_z != level:
            self._cluster_z = level
            self._clusters = make_clusters(self._points, level)
        return self._clusters

    def _on_view(self, margin: float = MARK) -> list[tuple[Cluster, QPointF]]:
        out = []
        for c in self.clusters():
            p = self.to_screen(c.x, c.y)
            if -margin < p.x() < self.width() + margin and -margin < p.y() < self.height() + margin:
                out.append((c, p))
        return out

    def _cover(self, c: Cluster):
        """묶음 대표 사진: 강조된 것이 있으면 그것, 아니면 가장 최근."""
        return max(c.photos, key=lambda p: (p.path in self.active, p.taken))

    def _want_thumbs(self) -> None:
        if self.thumbs is not None and self.isVisible():
            self.thumbs.want([self._cover(c) for c, _ in self._on_view()])

    # ------------------------------------------------------------ 그리기
    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.drawPixmap(0, 0, self._base_map())
        if self.online:
            self._paint_tiles(p)
        items = self._on_view()
        items.sort(key=lambda it: (it[0] is self._hover, len(it[0].photos)))
        for c, pos in items:
            self._paint_cluster(p, c, pos)
        if self.pin is not None:
            draw_pin(p, self.to_screen(*geo.mercator(*self.pin)), 38)
        self._paint_credit(p)

    def _base_map(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (self.cx, self.cy, self.z, self.width(), self.height(), dpr, theme.current())
        if self._base is not None and key == self._base_key:
            return self._base
        _load_shapes()
        c = theme.colors()
        pm = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor(c["map_sea"]))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        x0, y0 = self.to_world(QPointF(-20, -20))
        x1, y1 = self.to_world(QPointF(self.width() + 20, self.height() + 20))
        s, ox, oy = self.scale(), self.width() / 2 - self.cx * self.scale(), self.height() / 2 - self.cy * self.scale()

        def draw(name: str) -> None:
            for sh in _shapes[name]:
                b = sh.box
                if b[2] < x0 or b[0] > x1 or b[3] < y0 or b[1] > y1 or (b[2] - b[0]) * s < 0.7 > (b[3] - b[1]) * s:
                    continue
                pts = sh.rough if self.z < 3.5 else sh.pts
                if b[0] < x0 or b[1] < y0 or b[2] > x1 or b[3] > y1:
                    pts = clip_polygon(pts, x0, y0, x1, y1)
                p.drawPolygon(QPolygonF([QPointF(x * s + ox, y * s + oy) for x, y in pts]))

        p.setPen(QPen(QColor(c["map_line"]), 1))
        p.setBrush(QColor(c["map_land"]))
        draw("land")
        if self.z >= 5.5:
            p.setBrush(Qt.NoBrush)
            draw("provinces")
        if not self.online:
            self._paint_labels(p, c, (x0, y0, x1, y1))
        p.end()
        self._base, self._base_key = pm, key
        return pm

    def _paint_labels(self, p: QPainter, c: dict, view: tuple) -> None:
        """인구가 많은 곳부터, 서로 겹치지 않게."""
        floor = 0 if self.z >= 9 else 10 ** (7.2 - 0.42 * self.z)
        used: list[QRectF] = []
        f = p.font()
        f.setPixelSize(12)
        p.setFont(f)
        fm = p.fontMetrics()
        x0, y0, x1, y1 = view
        for x, y, name, pop in _labels:
            if pop < floor or len(used) >= 60:               # 인구 순이라 여기서 끝내도 된다
                break
            if not (x0 < x < x1 and y0 < y < y1):
                continue
            pt = self.to_screen(x, y)
            box = QRectF(pt.x() + 5, pt.y() - fm.height() / 2, fm.horizontalAdvance(name) + 4, fm.height())
            if any(box.adjusted(-14, -5, 14, 5).intersects(u) for u in used):
                continue
            used.append(box)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(c["map_label"]))
            p.drawEllipse(pt, 2, 2)
            path = QPainterPath()
            path.addText(QPointF(box.x(), box.y() + fm.ascent()), f, name)
            p.strokePath(path, QPen(QColor(c["map_land"]), 3))
            p.fillPath(path, QColor(c["map_label"]))

    def _paint_tiles(self, p: QPainter) -> None:
        z = max(1, min(18, round(self.z)))
        n = 2 ** z
        x0, y0 = self.to_world(QPointF(0, 0))
        x1, y1 = self.to_world(QPointF(self.width(), self.height()))
        size = self.scale() / n
        keys = []
        for ty in range(max(0, int(y0 * n)), min(n - 1, int(y1 * n)) + 1):
            for tx in range(max(0, int(x0 * n)), min(n - 1, int(x1 * n)) + 1):
                keys.append((z, tx, ty))
                pos = self.to_screen(tx / n, ty / n)
                target = QRectF(pos.x(), pos.y(), size + 0.6, size + 0.6)
                pm = self.tiles.get((z, tx, ty))
                if pm is not None:
                    p.drawPixmap(target, pm, QRectF(pm.rect()))
                    continue
                for up in (1, 2, 3):                         # 아직 없으면 한 단계 넓은 타일을 늘려서
                    pm = self.tiles.get((z - up, tx >> up, ty >> up))
                    if pm is not None:
                        k = pm.width() / 2 ** up
                        p.drawPixmap(target, pm, QRectF((tx % 2 ** up) * k, (ty % 2 ** up) * k, k, k))
                        break
        mid = ((x0 + x1) / 2 * n, (y0 + y1) / 2 * n)         # 가운데 타일이 마지막(= 먼저 꺼냄)
        keys.sort(key=lambda t: -math.hypot(t[1] + 0.5 - mid[0], t[2] + 0.5 - mid[1]))
        self.tiles.want(keys)

    def _paint_cluster(self, p: QPainter, c: Cluster, pos: QPointF) -> None:
        hot = c is self._hover or any(ph.path in self.active for ph in c.photos) if self.active else c is self._hover
        side = MARK + (6 if c is self._hover else 0)
        box = QRectF(pos.x() - side / 2, pos.y() - side / 2, side, side)
        hi = theme.qcolor("highlight")
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        p.drawRoundedRect(box.translated(0, 2), 9, 9)
        p.setBrush(hi if hot else QColor("#ffffff"))
        p.drawRoundedRect(box, 9, 9)
        inner = box.adjusted(3, 3, -3, -3)
        pm = self.thumbs.get(self._cover(c)) if self.thumbs is not None else None
        path = QPainterPath()
        path.addRoundedRect(inner, 6, 6)
        p.fillPath(path, theme.qcolor("placeholder"))
        if pm is not None and not pm.isNull():
            p.save()
            p.setClipPath(path)
            p.drawPixmap(inner, pm, cover_rect(pm.width(), pm.height(), inner))
            p.restore()
        if len(c.photos) > 1:
            f = p.font()
            f.setPixelSize(12)
            f.setBold(True)
            p.setFont(f)
            text = f"{len(c.photos):,}"
            w = max(20, p.fontMetrics().horizontalAdvance(text) + 11)
            tag = QRectF(box.right() - w + 8, box.top() - 9, w, 20)
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.setBrush(hi)
            p.drawRoundedRect(tag, 10, 10)
            p.setPen(QColor("#ffffff"))
            p.drawText(tag, Qt.AlignCenter, text)

    def _paint_credit(self, p: QPainter) -> None:
        text = "© OpenStreetMap contributors" if self.online else "Natural Earth · GeoNames"
        if self.online and self.tiles.offline:
            text = tr("인터넷에 연결할 수 없어 기본 지도로 표시합니다") + "  ·  " + text
        f = p.font()
        f.setPixelSize(11)
        f.setBold(False)
        p.setFont(f)
        w = p.fontMetrics().horizontalAdvance(text) + 12
        box = QRectF(self.width() - w, self.height() - 18, w, 18)
        p.fillRect(box, QColor(255, 255, 255, 200) if self.online else QColor(0, 0, 0, 0))
        p.setPen(QColor("#333333") if self.online else theme.qcolor("muted"))
        p.drawText(box, Qt.AlignCenter, text)

    # ------------------------------------------------------------ 입력
    def _hit(self, pos: QPointF) -> Cluster | None:
        best, best_d = None, 1e9
        for c, pt in self._on_view():
            dx, dy = abs(pt.x() - pos.x()), abs(pt.y() - pos.y())
            if dx <= MARK / 2 + 2 and dy <= MARK / 2 + 2 and dx + dy < best_d:
                best, best_d = c, dx + dy
        return best

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self._drag, self._moved = e.position(), False

    def mouseMoveEvent(self, e) -> None:
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            d = e.position() - self._drag
            if not self._moved and d.manhattanLength() < 5:
                return
            self._moved = True
            self.cx -= d.x() / self.scale()
            self.cy -= d.y() / self.scale()
            self._drag = e.position()
            self.setCursor(Qt.ClosedHandCursor)
            self._view_changed()
            return
        hit = self._hit(e.position())
        if hit is not self._hover:
            self._hover = hit
            self.setCursor(Qt.PointingHandCursor if hit else Qt.CrossCursor if self.pick else Qt.ArrowCursor)
            if hit:
                place = self._cover(hit).place.label()
                text = tr("{n}장").format(n=f"{len(hit.photos):,}")
                QToolTip.showText(e.globalPosition().toPoint(), f"{place}\n{text}" if place else text, self)
            self.update()

    def mouseReleaseEvent(self, e) -> None:
        if e.button() != Qt.LeftButton or self._drag is None:
            return
        self._drag = None
        self.setCursor(Qt.CrossCursor if self.pick else Qt.ArrowCursor)
        if self._moved:
            return
        if self.pick:
            lat, lon = geo.unmercator(*self.to_world(e.position()))
            if -180 <= lon <= 180:
                self.pin = (lat, lon)
                self.update()
                self.picked.emit(lat, lon)
            return
        hit = self._hit(e.position())
        if hit:
            self.clusterClicked.emit(sorted(hit.photos, key=lambda p: p.taken, reverse=True))
        else:
            self.backgroundClicked.emit()

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.LeftButton and not self.pick:
            hit = self._hit(e.position())
            if hit and len(hit.photos) > 1 and self.z < 13:
                self.fit(hit.photos)
            else:
                self.zoom_by(1, e.position())

    def wheelEvent(self, e) -> None:
        self.zoom_by(e.angleDelta().y() / 240, e.position())
        e.accept()

    def keyPressEvent(self, e) -> None:
        step = 80 / self.scale()
        move = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}.get(e.key())
        if move:
            self.cx += move[0]
            self.cy += move[1]
            self._view_changed()
        elif e.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_by(0.5)
        elif e.key() == Qt.Key_Minus:
            self.zoom_by(-0.5)
        else:
            super().keyPressEvent(e)

    def leaveEvent(self, _e) -> None:
        self._hover = None
        self.update()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self._thumb_timer.start()
        if self._pending_fit is not None:
            photos, self._pending_fit = self._pending_fit[0], None
            QTimer.singleShot(0, lambda: self.fit(photos))

    def resizeEvent(self, _e) -> None:
        self._thumb_timer.start()
