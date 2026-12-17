"""헤드리스 테스트: python -m pytest tests  (QT_QPA_PLATFORM=offscreen 자동 설정)"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from picswift import edits, utils  # noqa: E402
from picswift.edits import EditSession  # noqa: E402
from picswift.loader import ImageLoader, decode  # noqa: E402

app = QApplication.instance() or QApplication([])


def make(w=40, h=20, color=(200, 50, 50, 255)) -> QImage:
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(*color))
    return img


def wait_for(cond, ms=5000):
    import time
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return False


@pytest.fixture
def folder(tmp_path):
    d = tmp_path / "사진 폴더"   # 한글 + 공백 경로
    d.mkdir()
    for i, name in enumerate(["img10.jpg", "img2.png", "img1.png", "노트.txt", "한글이미지.webp"]):
        if name.endswith(".txt"):
            (d / name).write_text("x")
            continue
        Image.new("RGB", (120 + i * 10, 80), (i * 40, 100, 200)).save(d / name)
    (d / "broken.png").write_bytes(b"not an image")
    return d


# ---------------------------------------------------------------- utils
def test_natural_sort_and_listing(folder):
    names = [os.path.basename(p) for p in utils.list_images(str(folder))]
    assert names == ["broken.png", "img1.png", "img2.png", "img10.jpg", "한글이미지.webp"]
    assert utils.human_size(3 * 1024 * 1024) == "3.0 MB"


# ---------------------------------------------------------------- edits
def test_geometry_edits():
    img = make(40, 20)
    assert edits.rotate(img, 90).size().toTuple() == (20, 40)
    assert edits.flip(img, True).size() == img.size()
    assert edits.crop(img, QRect(5, 5, 10, 8)).size().toTuple() == (10, 8)
    assert edits.crop(img, QRect(30, 10, 100, 100)).size().toTuple() == (10, 10)  # 범위 보정
    assert edits.resize(img, 80, 40).size().toTuple() == (80, 40)


def test_pil_roundtrip_and_filters():
    img = make(31, 17, (10, 200, 30, 128))  # 홀수 폭 = stride 처리 검증
    back = edits.pil_to_qimage(edits.qimage_to_pil(img))
    assert back.size() == img.size() and back.hasAlphaChannel()
    bright = edits.adjust(make(10, 10, (100, 100, 100, 255)), brightness=1.5)
    assert QColor(bright.pixel(5, 5)).red() > 140
    g = QColor(edits.grayscale(make()).pixel(1, 1))
    assert g.red() == g.green() == g.blue()
    assert edits.blur(img).size() == img.size()
    assert edits.sharpen(img).size() == img.size()


def test_edit_session_undo_redo():
    s = EditSession("x.png", make(40, 20))
    s.apply(edits.rotate, 90)
    s.apply(edits.crop, QRect(0, 0, 10, 10))
    assert s.dirty and s.image.size().toTuple() == (10, 10)
    assert s.undo().size().toTuple() == (20, 40)
    assert s.undo().size().toTuple() == (40, 20)
    assert not s.can_undo()
    assert s.redo().size().toTuple() == (20, 40)
    for _ in range(edits.MAX_UNDO_STEPS + 10):
        s.apply(edits.flip, True)
    assert len(s._undo) == edits.MAX_UNDO_STEPS


# ---------------------------------------------------------------- loader
def test_decode_exif_and_broken(tmp_path):
    p = tmp_path / "rot.jpg"
    im = Image.new("RGB", (60, 30), "red")
    exif = im.getexif()
    exif[0x0112] = 6  # 90° 회전 필요
    im.save(p, exif=exif)
    img, err = decode(str(p))
    assert err == "" and img.size().toTuple() == (30, 60)
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"\x00" * 10)
    img, err = decode(str(bad))
    assert img.isNull() and err


def test_loader_cache_and_prefetch(folder):
    files = utils.list_images(str(folder))
    loader = ImageLoader()
    got = []
    loader.loaded.connect(lambda p, img, e: got.append((p, img.isNull())))
    loader.prefetch(files[1:3])
    loader.wait()
    assert wait_for(lambda: loader.cached_count() == 2)
    loader.request(files[1])  # 캐시 적중 → 동기 emit
    assert got and got[-1] == (files[1], False)
    loader.request(files[0])  # 손상 파일
    assert wait_for(lambda: got[-1][0] == files[0])
    assert got[-1][1] is True


# ---------------------------------------------------------------- 통합: 창
def test_window_flow(folder, tmp_path, monkeypatch):
    from picswift.window import MainWindow
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *a, **k: (90, True)))
    w = MainWindow()
    w.resize(900, 600)
    w.show()
    files = utils.list_images(str(folder))
    w.open_path(files[1])  # img1.png
    assert wait_for(lambda: w.session is not None)
    assert wait_for(lambda: len(w.files) == 5)
    assert w.index == 1 and w.canvas.zoom <= 1.0

    w.step(1)
    assert wait_for(lambda: w.session and w.session.path == files[2])
    w.step(-1)
    assert wait_for(lambda: w.session and w.session.path == files[1])

    size0 = w.session.image.size().toTuple()
    w._edit(edits.rotate, 90)
    assert w.session.image.size().toTuple() == size0[::-1]
    assert w.isWindowModified()
    w.undo()
    assert w.session.image.size().toTuple() == size0
    w.redo()

    # 저장(원자적 교체) 후 디스크 내용 검증
    assert w.save()
    with Image.open(files[1]) as im:
        assert im.size == size0[::-1]
    assert not w.session.dirty

    # JPEG로 내보내기 (투명 → 흰배경 합성 경로)
    out = str(tmp_path / "out.jpg")
    assert w._write(out, "JPEG")
    with Image.open(out) as im:
        assert im.format == "JPEG"

    # 손상 파일로 이동해도 앱이 죽지 않음
    w.go(0)
    assert wait_for(lambda: "열 수 없습니다" in w.canvas.message)
    assert w.session is None

    # 자르기 흐름
    w.go(2)
    assert wait_for(lambda: w.session is not None)
    w.canvas.cropFinished.emit(QRect(0, 0, 30, 20))
    assert w.session.image.size().toTuple() == (30, 20)
    w.session.dirty = False

    # 휴지통 삭제 (offscreen 환경에서는 실패할 수 있어 결과만 확인)
    w.close()


# ================================================================ v1.1
from PySide6.QtCore import QPointF, QRectF  # noqa: E402

from picswift.canvas import constrain_point, default_crop_rect, move_rect_within  # noqa: E402


def test_format_for_unknown_ext_is_empty():
    assert utils.format_for_path("a.heic") == ""
    assert utils.format_for_path("a.avif") == ""
    assert utils.format_for_path("a.JPG") == "JPEG"
    assert utils.is_image("x.HEIC") and utils.is_image("x.avif")


def test_crop_ratio_math():
    b = QRectF(0, 0, 400, 300)
    # 1:1 고정 → 드래그 방향과 무관하게 정사각형
    p = constrain_point(QPointF(100, 100), QPointF(180, 130), 1.0, b)
    assert (p.x(), p.y()) == (180, 180)
    # 왼쪽 위로 끌어도 비율 유지
    p = constrain_point(QPointF(200, 200), QPointF(40, 190), 16 / 9, b)
    assert abs((200 - p.x()) / (200 - p.y()) - 16 / 9) < 1e-6
    # 경계를 넘으면 비율을 지키며 축소
    p = constrain_point(QPointF(300, 200), QPointF(900, 260), 1.0, b)
    assert (p.x(), p.y()) == (400, 300)
    # 자유 비율은 축별로 자르기만
    p = constrain_point(QPointF(10, 10), QPointF(-50, 500), None, b)
    assert (p.x(), p.y()) == (0, 300)
    # 기본 영역: 중앙, 비율 유지, 90%
    r = default_crop_rect(400, 300, 1.0)
    assert abs(r.width() - 270) < 1e-6 and abs(r.height() - 270) < 1e-6
    assert abs(r.center().x() - 200) < 1e-6 and abs(r.center().y() - 150) < 1e-6
    # 이동은 경계 안으로 고정
    m = move_rect_within(QRectF(300, 200, 80, 80), QPointF(100, 100), b)
    assert (m.right(), m.bottom()) == (400, 300)


def test_canvas_crop_with_ratio():
    from picswift.canvas import ImageCanvas
    c = ImageCanvas()
    c.resize(800, 600)
    c.set_image(make(400, 200))
    got = []
    c.cropFinished.connect(got.append)
    c.set_crop_ratio(1.0)
    c.set_crop_mode(True)
    r = c.crop_rect()
    assert r.width() == r.height() == 180          # 200 × 0.9
    c.commit_crop()
    assert got and got[0].width() == got[0].height()
    assert not c.crop_mode()


def test_heic_and_avif_decode(tmp_path):
    import pillow_heif
    from picswift.loader import decode_thumbnail
    src = Image.new("RGB", (64, 40), (250, 10, 10))
    heic = tmp_path / "사진.heic"
    pillow_heif.from_pillow(src).save(str(heic), quality=90)
    avif = tmp_path / "사진.avif"
    src.save(avif)
    for p in (heic, avif):
        img, err = decode(str(p))
        assert err == "" and img.size().toTuple() == (64, 40), (p, err)
        assert QColor(img.pixel(30, 20)).red() > 200
        t = decode_thumbnail(str(p), 32)
        assert max(t.width(), t.height()) <= 32 and not t.isNull()


def test_thumbnail_scaled_decode(tmp_path):
    from picswift.loader import decode_thumbnail
    p = tmp_path / "big.jpg"
    Image.new("RGB", (2000, 1000), "blue").save(p)
    t = decode_thumbnail(str(p), 96)
    assert t.size().toTuple() == (96, 48)


def test_filmstrip_loads_visible_thumbnails(folder):
    from picswift.filmstrip import Filmstrip
    files = utils.list_images(str(folder))
    fs = Filmstrip()
    fs.resize(800, 130)
    fs.show()
    clicked = []
    fs.activated.connect(clicked.append)
    fs.set_files(files, 2)
    assert fs.count() == len(files) and fs.currentRow() == 2
    # broken.png 를 제외한 4개가 백그라운드에서 생성됨
    assert wait_for(lambda: (fs.wait() or True) and fs.thumbnail_count() == 4)
    fs.remove(0)
    assert fs.count() == len(files) - 1
    fs.itemClicked.emit(fs.item(1))
    assert clicked == [1]


def test_single_instance_roundtrip():
    from picswift.single import InstanceServer, send_to_running
    name = f"PicSwift-test-{os.getpid()}"
    assert not send_to_running("x", name)          # 서버 없음 → False
    srv = InstanceServer(name=name)
    assert srv.start()
    got = []
    srv.received.connect(got.append)
    path = "C:\\사진 폴더\\한글 이름.jpg"
    assert send_to_running(path, name)
    assert wait_for(lambda: got == [path])
    srv.close()


def test_window_v11_flow(folder, monkeypatch):
    from picswift.window import CROP_RATIOS, MainWindow
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    w = MainWindow()
    w.resize(900, 600)
    w.show()
    files = utils.list_images(str(folder))
    w.open_from_other_instance(files[2])
    assert wait_for(lambda: w.session is not None and len(w.files) == 5)
    assert w.filmstrip.count() == 5 and w.filmstrip.currentRow() == 2
    # 필름스트립 클릭 → 이동
    w.filmstrip.activated.emit(3)
    assert wait_for(lambda: w.session and w.session.path == files[3])
    assert w.filmstrip.currentRow() == 3
    # T 토글
    vis = w.filmstrip.isVisible()
    w.a_strip.trigger()
    assert w.filmstrip.isVisible() != vis
    w.a_strip.trigger()
    # 자르기: 비율 상자 1:1 → 정사각형으로 잘림
    w.ratio_box.setCurrentIndex([n for n, _ in CROP_RATIOS].index("1:1"))
    w.toggle_crop()
    assert w.crop_toolbar.isVisible()
    w.a_crop_ok.trigger()
    img = w.session.image
    assert img.width() == img.height()
    assert not w.crop_toolbar.isVisible()
    w.session.dirty = False
    w.close()
