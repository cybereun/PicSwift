"""v1.4: 사진첩 · 장소 · 지도 · 통계 · 콜라주 (헤드리스)."""
import csv
import http.server
import os
import sys
import tempfile
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PICSWIFT_NO_UPDATE_CHECK"] = "1"
os.environ.setdefault("PICSWIFT_SETTINGS", os.path.join(tempfile.mkdtemp(prefix="picswift-test-"), "settings.ini"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox  # noqa: E402

from picswift import collage, geo, library, metadata, ratings, tone  # noqa: E402
from picswift.library import Library, Query, find, stats  # noqa: E402

app = QApplication.instance() or QApplication([])
JEJU, PARIS = (33.4616, 126.3103), (48.8566, 2.3522)


def wait_for(cond, ms=8000):
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return False


def dms(v):
    v = abs(v)
    d, m = int(v), int((v - int(v)) * 60)
    return float(d), float(m), round((v - d - m / 60) * 3600, 4)


def photo(path, taken="", gps=None, camera="", size=(60, 40)):
    im = Image.new("RGB", size, (90, 120, 200))
    ex = im.getexif()
    if camera:
        ex[metadata.MODEL] = camera
    if taken:
        ex.get_ifd(metadata.IFD_EXIF)[metadata.DT_ORIGINAL] = taken
    if gps:
        g = ex.get_ifd(metadata.IFD_GPS)
        g[1], g[2] = "N" if gps[0] >= 0 else "S", dms(gps[0])
        g[3], g[4] = "E" if gps[1] >= 0 else "W", dms(gps[1])
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, exif=ex)
    return os.path.normpath(str(path))


@pytest.fixture(autouse=True)
def own_settings(tmp_path_factory, monkeypatch):
    """창 배치·정보 패널 같은 설정이 다른 테스트로 새지 않게 한다."""
    monkeypatch.setenv("PICSWIFT_SETTINGS", str(tmp_path_factory.mktemp("settings") / "settings.ini"))


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("PICSWIFT_DATA_DIR", str(tmp_path / "data"))
    r = tmp_path / "사진들"
    photo(r / "제주" / "a1.jpg", "2025:05:01 10:20:30", JEJU, "Phone X")
    photo(r / "제주" / "a2.jpg", "2025:05:01 11:00:00", JEJU, "Phone X")
    photo(r / "파리" / "b1.jpg", "2024:09:10 18:00:00", PARIS, "Canon R6")
    photo(r / "KakaoTalk_20231225_101500123.jpg")
    (r / "broken.png").write_bytes(b"nope")
    (r / "메모.txt").write_text("x")
    return r


@pytest.fixture
def lib(root):
    x = Library()
    x.add_root(str(root))
    assert wait_for(lambda: not x.is_scanning())
    yield x
    x.close()


@pytest.fixture
def win(root, monkeypatch):
    from picswift.window import MainWindow
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *a, **k: (90, True)))
    w = MainWindow()
    w.resize(1100, 720)
    w.show()
    w.show_page("library")
    w.library.add_root(str(root))
    page = w._pages["library"]
    assert wait_for(lambda: not w.library.is_scanning() and len(page.grid.photos) == 5)
    yield w
    if w.session:
        w.session.dirty = False
    w.close()


def names(photos):
    return [p.name for p in photos]


# ---------------------------------------------------------------- 장소
def test_geo_lookup_and_search():
    assert geo.lookup(*JEJU).label() == "제주특별자치도 제주시 애월읍"
    assert geo.lookup(37.24, 131.87).label().startswith("경상북도 울릉군")            # 독도
    assert geo.lookup(*PARIS).parts() == ["프랑스", "일드프랑스", "파리"]
    assert geo.lookup(-33.8688, 151.2093).country == "AU"
    assert geo.lookup(0.0, -30.0) == geo.NOWHERE                                   # 대서양 한가운데
    assert geo.lookup(-18.14, 179.99).country == geo.lookup(-18.14, -179.99).country  # 날짜 변경선
    assert geo.search("해운대")[0].place.city == "해운대구" and geo.search("Paris")[0].place.country == "FR"
    assert geo.search("") == []
    lat, lon = geo.unmercator(*geo.mercator(37.5, 127.0))
    assert abs(lat - 37.5) < 1e-9 and abs(lon - 127.0) < 1e-9


def test_read_shot_bad_values(tmp_path):
    p = photo(tmp_path / "z.jpg", "0000:00:00 00:00:00", (0.0, 0.0))               # 시계·GPS 안 맞춘 기기
    s = metadata.read_shot(p)
    assert s.taken == "" and s.gps is None and (s.width, s.height) == (60, 40)
    assert not metadata.valid_gps(float("nan"), 1.0) and not metadata.valid_gps(91, 0)
    assert library.guess_taken("IMG_20240229_235959.jpg", 0) == ("2024-02-29 23:59:59", "name")
    assert library.guess_taken("20230230.jpg", 0)[1] == "file"                     # 없는 날짜
    assert library.guess_taken("1234567890123.jpg", 0)[1] == "file"


# ---------------------------------------------------------------- 색인
def test_library_scan_find_and_rescan(lib, root):
    st = ratings.MarkStore(str(root.parent / "m"))
    all_ = lib.photos()
    assert len(all_) == 5
    assert names(find(all_, Query(), st))[-1] == "KakaoTalk_20231225_101500123.jpg" or \
        names(find(all_, Query(), st))[0] == "broken.png"
    assert names(find(all_, Query(text="제주 2025", order="old"), st)) == ["a1.jpg", "a2.jpg"]
    assert names(find(all_, Query(text="프랑스"), st)) == ["b1.jpg"] == names(find(all_, Query(text="canon"), st))
    assert names(find(all_, Query("month", "2025-05", order="name"), st)) == ["a1.jpg", "a2.jpg"]
    assert names(find(all_, Query("folder", str(root / "파리")), st)) == ["b1.jpg"]
    assert len(find(all_, Query("nowhere"), st)) == 2 and len(find(all_, Query("country", "KR"), st)) == 2
    st.set_rating(lib.get(str(root / "파리" / "b1.jpg")).path, 4)
    assert names(find(all_, Query("fav"), st)) == ["b1.jpg"]
    # 추가·삭제·변경을 다시 훑어 반영
    os.remove(root / "제주" / "a2.jpg")
    photo(root / "새 폴더" / "c.jpg", "2026:01:02 03:04:05")
    lib.scan()
    assert wait_for(lambda: not lib.is_scanning())
    assert sorted(names(lib.photos())) == ["KakaoTalk_20231225_101500123.jpg", "a1.jpg", "b1.jpg", "broken.png", "c.jpg"]
    # 다시 열어도 그대로
    again = Library()
    assert len(again.photos()) == 5 and again.get(str(root / "제주" / "a1.jpg")).place.district == "애월읍"
    again.close()
    st.close()


def test_library_roots(lib, root, tmp_path):
    assert not lib.add_root(str(root / "제주"))                # 이미 포함
    assert not lib.add_root(str(tmp_path / "없음"))
    os.rename(root, str(root) + "_x")                          # 드라이브가 빠진 것처럼
    lib.scan()
    assert wait_for(lambda: not lib.is_scanning())
    assert len(lib.photos()) == 5                              # 기록을 지우지 않는다
    os.rename(str(root) + "_x", root)
    lib.remove_root(str(root))
    assert lib.photos() == [] and (root / "제주" / "a1.jpg").exists()


def test_online_only_files_are_not_opened(tmp_path, monkeypatch):
    """OneDrive·Google Drive 의 온라인 전용 파일은 색인하면서 내려받지 않는다."""
    p = photo(tmp_path / "x.jpg", "2025:01:01 00:00:00", JEJU)
    monkeypatch.setattr(metadata, "read_shot", lambda _p: pytest.fail("파일을 열었다"))
    item = library.read_photo(p, -1, 0, online=True)
    assert not item.located and item.size == -1


def test_manual_location(lib, root):
    path = os.path.normpath(str(root / "KakaoTalk_20231225_101500123.jpg"))
    before = open(path, "rb").read()
    lib.set_location([path], PARIS)
    p = lib.get(path)
    assert p.manual and p.place.country == "FR" and "파리" in p.hay
    assert open(path, "rb").read() == before                   # 원본은 그대로
    again = Library()
    assert again.get(path).manual
    again.close()
    new = os.path.join(os.path.dirname(path), "옮김.jpg")
    os.rename(path, new)
    lib.moved([(path, new)])
    assert lib.get(path) is None and lib.get(new).manual
    lib.set_location([new], None)
    assert not lib.get(new).located
    # GPS 가 있던 사진은 지정한 위치를 지우면 원래 위치로
    a1 = str(root / "제주" / "a1.jpg")
    lib.set_location([a1], PARIS)
    lib.set_location([a1], None)
    assert lib.get(a1).place.country == "KR" and not lib.get(a1).manual


def test_stats_and_csv(lib, tmp_path):
    s = stats([p for p in lib.photos() if p.name != "broken.png"])
    assert (s.total, s.located, s.timed, s.days) == (4, 3, 3, 3)
    assert s.by_year == [("2023", 1), ("2024", 1), ("2025", 2)] and s.by_month[4] == 2 and s.by_hour[18] == 1
    assert s.by_weekday[3] == 2                                # 2025-05-01 = 목요일
    assert library.city_name(s.cities[0][0]) == "제주특별자치도 제주시" and s.countries == [("KR", 2), ("FR", 1)]
    assert stats([]).by_year == []
    st = ratings.MarkStore(str(tmp_path / "m"))
    out = tmp_path / "목록.csv"
    lib.photos()[0].camera = "=cmd()"
    library.export_csv(lib.photos(), st, str(out))
    rows = list(csv.reader(open(out, encoding="utf-8-sig")))
    assert len(rows) == 6 and any("애월읍" in r[2] for r in rows) and any(r[5] == "'=cmd()" for r in rows)
    st.close()


# ---------------------------------------------------------------- 격자
def test_group_photos_merges_sparse_days():
    from picswift.librarypage import group_photos
    days = ["2025-05-09"] * 6 + ["2025-05-08", "2025-05-07", "2025-05-01", "2025-04-30"]
    ps = [library.Photo(f"{i}.jpg", 1, 0, d + " 10:00:00") for i, d in enumerate(days)]
    g = group_photos(ps, "new")
    assert [(a, n) for _, a, n in g] == [(0, 6), (6, 3), (9, 1)]
    assert "1일 – 8일" in g[1][0] and g[2][0].startswith("2025년 4월 30일")
    assert group_photos([], "new") == [("", 0, 0)]


def test_grid_select_and_keys(win):
    g = win._pages["library"].grid
    vp = g.viewport()
    at = lambda i: g.item_rect(i).center() - QPoint(0, g.verticalScrollBar().value())     # noqa: E731
    for i in range(5):
        assert g.item_at(at(i)) == i
    QTest.mouseClick(vp, Qt.LeftButton, Qt.NoModifier, at(1))
    assert g.selected == {1}
    QTest.mouseClick(vp, Qt.LeftButton, Qt.ControlModifier, at(3))
    assert g.selected == {1, 3}
    QTest.mouseClick(vp, Qt.LeftButton, Qt.ShiftModifier, at(4))
    assert g.selected == {3, 4}
    g.setFocus()
    QTest.keyClick(g, Qt.Key_Home)
    assert g.selected == {0}
    QTest.keyClick(g, Qt.Key_Right)
    assert g.selected == {1}
    QTest.keyClick(g, Qt.Key_A, Qt.ControlModifier)
    assert len(g.selected) == 5
    QTest.keyClick(g, Qt.Key_Escape)
    assert not g.selected
    assert wait_for(lambda: all(g.thumbs.get(p) is not None for p in g.photos))
    assert g.thumbs.get(next(p for p in g.photos if p.name == "broken.png")).isNull()


# ---------------------------------------------------------------- 창
def test_window_library_flow(win, root, tmp_path, monkeypatch):
    page = win._pages["library"]
    g = page.grid
    assert not win.a_next.isEnabled() and win.a_find.isEnabled()       # 방향키는 목록으로
    page.search.setText("제주")
    assert wait_for(lambda: len(g.photos) == 2)
    # 검색 결과를 그대로 넘겨 본다
    g.opened.emit(0)
    assert win.page == "viewer" and len(win.files) == 2
    assert wait_for(lambda: win.session is not None)
    win.step(1)
    assert wait_for(lambda: win.session and win.session.path.endswith("a1.jpg"))
    # 자동 보정 → 다른 이름으로 저장: 목록과 사진첩에 바로 나타난다
    win.a_auto.trigger()
    assert win.session.dirty
    out = str(root / "제주" / "a1_편집.jpg")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (out, "JPEG (*.jpg *.jpeg)")))
    assert win.save_as()
    assert len(win.files) == 3 and win.files[win.index] == out
    assert win.library.get(out).place.district == "애월읍"
    win.escape()                                                       # Esc = 사진첩으로
    assert win.page == "library"
    assert wait_for(lambda: len(g.photos) == 3)
    # 별점은 고른 사진 모두에
    g.select_all()
    win.a_find.isEnabled() and win.rating_actions[4].trigger()
    assert all(win.marks.get(p.path).rating == 4 for p in g.photos)
    win.label_actions[1].trigger()
    win.label_actions[1].trigger()                                     # 같은 라벨 다시 = 해제
    assert all(win.marks.get(p.path).label == "" for p in g.photos)


def test_window_delete_and_move(win, root, tmp_path, monkeypatch):
    from PySide6.QtCore import QFile
    page = win._pages["library"]
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: (os.remove(p) is None, "")))
    i = next(k for k, p in enumerate(page.grid.photos) if p.name == "broken.png")
    page.grid.select_only(i)
    win.a_delete.trigger()
    assert not (root / "broken.png").exists()
    assert wait_for(lambda: len(page.grid.photos) == 4)
    dest = tmp_path / "밖"
    dest.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(dest)))
    page.grid.select_only(0)
    name = page.grid.photos[0].name
    win._library_action("move")
    assert (dest / name).exists() and wait_for(lambda: len(page.grid.photos) == 3)


def test_open_path_after_library(win, root):
    """사진첩에서 보다가 탐색기로 다른 사진을 열면 그 폴더를 넘겨 본다."""
    page = win._pages["library"]
    page.grid.opened.emit(0)
    win.open_path(str(root / "제주" / "a1.jpg"))
    assert wait_for(lambda: len(win.files) == 2 and win.session)
    assert win.page == "viewer" and not win._collection and win.a_next.isEnabled()


# ---------------------------------------------------------------- 지도 · 통계 화면
def test_map_page(win, root):
    from picswift.mapview import make_clusters
    win.show_page("map")
    m = win._pages["map"]
    assert wait_for(lambda: len(m.view._points) == 3)
    pts = m.view._points
    assert sorted(len(c.photos) for c in make_clusters(pts, 3)) == [1, 2]
    assert sum(len(c.photos) for c in make_clusters(pts, 18)) == 3
    m._on_place("admin", "KR.01")
    assert m.strip.isVisible() and len(m.grid.photos) == 2
    c = next(c for c, _ in m.view._on_view() if len(c.photos) == 2)
    pos = m.view.to_screen(c.x, c.y).toPoint()
    m.close_strip()
    QTest.mouseClick(m.view, Qt.LeftButton, Qt.NoModifier, m.view.to_screen(c.x, c.y).toPoint())
    assert m.strip.isVisible() and "제주" in m.strip_title.text(), pos
    assert not m.view.grab().isNull()
    m.showInLibrary.emit(*m._group)
    assert win.page == "library" and len(win._pages["library"].grid.photos) == 2
    win._pages["library"].grid.select_only(0)
    win.show_on_map()
    assert win.page == "map" and len(m.grid.photos) == 1


def test_map_tiles_only_when_enabled(tmp_path, monkeypatch):
    """상세 지도를 켜기 전에는 네트워크 요청이 없고, 켜면 받은 타일을 디스크에 둔다."""
    from picswift.mapview import MapWidget
    hits = []
    src = tmp_path / "t.png"
    Image.new("RGB", (256, 256), (10, 200, 10)).save(src)

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append((self.path, self.headers.get("User-Agent", "")))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(src.read_bytes())

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("PICSWIFT_TILE_URL", f"http://127.0.0.1:{srv.server_port}/{{z}}/{{x}}/{{y}}.png")
    monkeypatch.setenv("PICSWIFT_DATA_DIR", str(tmp_path / "d"))
    v = MapWidget()
    v.resize(300, 300)
    v.show()
    v.grab()
    QTest.qWait(150)
    assert not hits
    v.set_online(True)
    v.grab()
    assert wait_for(lambda: v.tiles._mem and not v.tiles._busy)
    assert hits and all(ua.startswith("PicSwift/") for _, ua in hits)
    assert QColor(v.grab().toImage().pixel(150, 150)).green() > 150
    n = len(hits)
    v2 = MapWidget()
    v2.resize(300, 300)
    v2.set_online(True)
    v2.grab()
    assert wait_for(lambda: v2.tiles._mem and not v2.tiles._busy)
    assert len(hits) == n                                              # 디스크 캐시
    srv.shutdown()


def test_stats_page_and_location_dialog(win):
    from picswift.mappage import LocationDialog
    win.show_page("stats")
    s = win._pages["stats"]
    assert s.t_total.value.text() == "5" and not s.grab().isNull()
    s.year.setCurrentIndex(s.year.findData("2025"))
    assert s.t_total.value.text() == "2"
    s.c_places.clicked.emit(s.c_places.items[0][2])
    assert win.page == "library" and len(win._pages["library"].grid.photos) == 2
    d = LocationDialog(win.library.photos()[:1], win.settings, win)
    d.search.setText("해운대")
    assert geo.lookup(*d.spot()).city == "해운대구"
    d.close()


# ---------------------------------------------------------------- 콜라주 · 자동 보정
def test_collage_layout_and_compose():
    for n in range(2, 13):
        for ratio in (1.0, 16 / 9, 9 / 16):
            for kind in ("grid", "hero"):
                cells = collage.layout(n, ratio, kind)
                assert len(cells) == n
                assert abs(sum(c.width() * c.height() for c in cells) - 1) < 1e-6, (n, ratio, kind)    # 빈틈·겹침 없음
    red, blue = QImage(80, 60, QImage.Format_RGB32), QImage(60, 80, QImage.Format_RGB32)
    red.fill(QColor("red"))
    blue.fill(QColor("blue"))
    out = collage.compose([red, blue], ratio=16 / 9, gap=0.02, background="#ffffff", caption="제주", long_side=800)
    assert (out.width(), out.height()) == (800, 450)
    assert QColor(out.pixel(200, 150)) == QColor("red") and QColor(out.pixel(600, 150)) == QColor("blue")
    assert QColor(out.pixel(2, 2)) == QColor("white")


def test_collage_opens_as_unsaved_image(win, monkeypatch):
    page = win._pages["library"]
    page.grid.selected = {0, 1, 2}
    page.grid._changed()
    monkeypatch.setattr(collage.CollageDialog, "exec", lambda self: self._make() or 1)
    win.collage_dialog()
    assert win.page == "viewer" and win.session.dirty and win.session.path == "" and win.toolbar.isVisible()
    assert win.a_toolbar.isChecked() and not win.settings.value("toolbar", False, bool)   # 설정은 그대로
    assert max(win.session.image.width(), win.session.image.height()) == collage.LONG_SIDE


def test_auto_enhance():
    im = Image.linear_gradient("L").point(lambda v: 40 + v // 4).convert("RGB")       # 어둡고 흐린 사진
    from picswift.edits import pil_to_qimage
    img = pil_to_qimage(im)
    out = tone.auto_enhance(img)
    span = lambda q: (lambda h: tone.auto_levels(h))(tone.histogram(q))                # noqa: E731
    a, b = span(img), span(out)
    assert b[1] - b[0] > a[1] - a[0] and out.size() == img.size()
    flat = QImage(20, 20, QImage.Format_RGB32)
    flat.fill(QColor(128, 128, 128))
    assert abs(QColor(tone.auto_enhance(flat).pixel(5, 5)).red() - 128) <= 12         # 멀쩡한 톤은 거의 그대로
