"""헤드리스 테스트: python -m pytest tests  (QT_QPA_PLATFORM=offscreen 자동 설정)"""
import os
import time
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import re  # noqa: E402
import tempfile  # noqa: E402
os.environ["PICSWIFT_NO_UPDATE_CHECK"] = "1"   # 테스트 중 실제 네트워크 요청 금지
os.environ["PICSWIFT_SETTINGS"] = os.path.join(tempfile.mkdtemp(prefix="picswift-test-"), "settings.ini")
os.environ["PICSWIFT_DATA_DIR"] = tempfile.mkdtemp(prefix="picswift-data-")   # 별점 DB 격리
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QAction, QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox, QPushButton  # noqa: E402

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
    import shutil
    from picswift.loader import decode_thumbnail
    data = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    heic = tmp_path / "사진.heic"   # 앱에는 HEIC 인코더가 없으므로 고정 샘플 사용
    shutil.copy(os.path.join(data, "red_64x40.heic"), heic)
    avif = tmp_path / "사진.avif"
    Image.new("RGB", (64, 40), (250, 10, 10)).save(avif)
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


# ================================================================ v1.2
def make_exif_jpeg(path, size=(300, 200), orientation=1, gps=True):
    from PIL import TiffImagePlugin
    im = Image.new("RGB", size, (200, 30, 30))
    ex = im.getexif()
    ex[0x010F], ex[0x0110], ex[0x0112] = "Canon", "Canon EOS R6", orientation
    e = ex.get_ifd(0x8769)
    e[0x9003] = "2025:05:01 10:20:30"
    e[0x829A] = TiffImagePlugin.IFDRational(1, 250)
    e[0x829D] = TiffImagePlugin.IFDRational(28, 10)
    e[0x8827] = 400
    e[0x920A] = TiffImagePlugin.IFDRational(50, 1)
    if gps:
        ex.get_ifd(0x8825).update({1: "N", 2: (37.0, 33.0, 59.4), 3: "E", 4: (126.0, 58.0, 40.8)})
    im.save(path, "JPEG", exif=ex.tobytes(), icc_profile=b"")
    return path


def test_read_info_exif(tmp_path):
    from picswift import metadata
    p = make_exif_jpeg(str(tmp_path / "사진.jpg"))
    info = metadata.read_info(p, 300, 200)
    rows = {k: v for _, rs in info.sections for k, v in rs}
    assert rows["카메라"] == "Canon EOS R6"            # 제조사 중복 제거
    assert rows["촬영 날짜"] == "2025-05-01 10:20:30"
    assert rows["셔터 속도"] == "1/250 초" and rows["조리개"] == "f/2.8" and rows["ISO"] == "400"
    assert rows["초점 거리"] == "50 mm"
    lat, lon = info.gps
    assert abs(lat - 37.5665) < 1e-3 and abs(lon - 126.978) < 1e-3
    # EXIF 없는 파일도 파일 정보는 나온다
    q = tmp_path / "plain.png"
    Image.new("RGB", (10, 10)).save(q)
    assert len(metadata.read_info(str(q), 10, 10).sections) == 1


def _window_with(path, monkeypatch, keep=True, strip_gps=False):
    from picswift.window import MainWindow
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QInputDialog, "getInt", staticmethod(lambda *a, **k: (90, True)))
    w = MainWindow()
    w.a_keep_meta.setChecked(keep)
    w.a_strip_gps.setChecked(strip_gps)
    w.open_path(path)
    assert wait_for(lambda: w.session is not None)
    return w


def test_save_keeps_exif_after_rotate(tmp_path, monkeypatch):
    p = make_exif_jpeg(str(tmp_path / "a.jpg"))
    w = _window_with(p, monkeypatch)
    w._edit(edits.rotate, 90)
    assert w.save()
    with Image.open(p) as im:
        ex = im.getexif()
        assert im.size == (200, 300)
        assert ex[0x0110] == "Canon EOS R6" and ex.get(0x0112, 1) == 1   # 방향은 이미 반영 → 1
        assert ex.get_ifd(0x8769)[0xA002] == 200                          # 크기 태그 갱신
        assert ex.get_ifd(0x8825)                                         # GPS 유지(기본)
    w.close()


def test_save_strip_gps_and_no_meta(tmp_path, monkeypatch):
    p = make_exif_jpeg(str(tmp_path / "b.jpg"))
    w = _window_with(p, monkeypatch, strip_gps=True)
    w._edit(edits.flip, True)
    assert w.save()
    with Image.open(p) as im:
        ex = im.getexif()
        assert ex[0x0110] == "Canon EOS R6" and not ex.get_ifd(0x8825)
    w.close()
    q = make_exif_jpeg(str(tmp_path / "c.jpg"))
    w = _window_with(q, monkeypatch, keep=False)
    w._edit(edits.flip, True)
    assert w.save()
    with Image.open(q) as im:
        assert 0x0110 not in im.getexif()
    w.close()


def test_info_panel_toggle(tmp_path, monkeypatch):
    p = make_exif_jpeg(str(tmp_path / "d.jpg"))
    w = _window_with(p, monkeypatch)
    w.show()
    w.a_info.setChecked(True)
    w.toggle_info()
    assert w.info_panel.isVisible()
    assert "Canon EOS R6" in w.info_panel.label.text() and "지도에서 보기" in w.info_panel.label.text()
    w.a_info.setChecked(False)
    w.toggle_info()
    assert not w.info_panel.isVisible()
    w.close()


def test_batch_engine(tmp_path):
    import shutil
    from picswift import metadata
    from picswift.batch import BatchOptions, process_one
    out = str(tmp_path / "출력")
    # 1) 긴 변 축소 + EXIF 방향 반영 + GPS 제거
    src = make_exif_jpeg(str(tmp_path / "세로.jpg"), size=(400, 300), orientation=6)
    o = process_one(src, BatchOptions(out_dir=out, resize="long", resize_value=200, meta=metadata.STRIP_GPS))
    with Image.open(o) as im:
        assert im.size == (150, 200)                       # 회전 반영된 세로 사진, 긴 변 200
        ex = im.getexif()
        assert ex.get(0x0112, 1) == 1 and ex[0x0110] == "Canon EOS R6" and not ex.get_ifd(0x8825)
    # 2) 같은 이름은 번호 붙이기 (덮어쓰지 않음)
    o2 = process_one(src, BatchOptions(out_dir=out, resize="long", resize_value=200))
    assert o2.endswith("세로 (2).jpg") and os.path.exists(o)
    # 3) 투명 PNG → JPG (흰 배경), 퍼센트, 회전, 접미사, 메타 전부 제거
    png = tmp_path / "투명.png"
    Image.new("RGBA", (100, 50), (0, 0, 0, 0)).save(png)
    o3 = process_one(str(png), BatchOptions(out_dir=out, resize="percent", resize_value=50, fmt="JPEG",
                                            rotate=90, suffix="_s", meta=metadata.STRIP_ALL))
    with Image.open(o3) as im:
        assert o3.endswith("투명_s.jpg") and im.size == (25, 50) and im.getpixel((10, 10))[0] > 240
    # 4) 작은 이미지는 확대하지 않음, HEIC → JPG
    heic = tmp_path / "아이폰.heic"
    shutil.copy(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "red_64x40.heic"), heic)
    o4 = process_one(str(heic), BatchOptions(out_dir=out, resize="long", resize_value=1920))
    with Image.open(o4) as im:
        assert im.format == "JPEG" and im.size == (64, 40)
    # 5) GIF 원본 유지 → PNG (애니메이션 보존 불가)
    gif = tmp_path / "a.gif"
    Image.new("P", (20, 20)).save(gif)
    assert process_one(str(gif), BatchOptions(out_dir=out)).endswith("a.png")
    assert not [f for f in os.listdir(out) if f.endswith(".picswift-tmp")]


def test_batch_worker_and_dialog(folder, tmp_path):
    from picswift.batch import BatchDialog, BatchOptions, BatchWorker
    files = utils.list_images(str(folder))
    w = BatchWorker(files, BatchOptions(out_dir=str(tmp_path / "o"), fmt="PNG"))
    got = []
    w.finished_with.connect(got.append)
    w.start()
    assert wait_for(lambda: bool(got), 10000)
    res = got[0]
    assert len(res.done) == 4 and len(res.failed) == 1      # broken.png 만 실패, 나머지는 계속
    # 대화상자: 체크 해제 반영 + 옵션 변환
    from PySide6.QtCore import QSettings
    st = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    d = BatchDialog(files, str(folder), st)
    assert len(d.checked_files()) == 5
    d.list.item(0).setCheckState(Qt.Unchecked)
    assert len(d.checked_files()) == 4
    o = d.options()
    assert o.out_dir.endswith("PicSwift_출력") and o.resize == "long"


def _gradient(w=200, h=120) -> QImage:
    img = QImage(w, h, QImage.Format_RGB32)
    for y in range(h):
        for x in range(w):
            img.setPixel(x, y, QColor((x * 255) // w, (y * 255) // h, 128).rgb())
    return img


def test_annotation_edits():
    img = _gradient()
    r = QRect(20, 20, 80, 60)
    m = edits.pixelate(img, r, 10)
    # 같은 블록 안 픽셀은 같은 색, 영역 밖은 그대로
    assert m.pixel(21, 21) == m.pixel(28, 28)
    assert m.pixel(150, 100) == img.pixel(150, 100)
    b = edits.blur_region(img, r, 6)
    assert b.pixel(150, 100) == img.pixel(150, 100) and b.size() == img.size()
    f = edits.fill_region(img, r, QColor(0, 0, 0))
    assert QColor(f.pixel(50, 50)).red() == 0 and f.pixel(5, 5) == img.pixel(5, 5)
    red = QColor(255, 0, 0)
    a = edits.draw_arrow(img, QPointF(10, 60), QPointF(190, 60), red, 4)
    assert QColor(a.pixel(100, 60)).red() > 200 and QColor(a.pixel(100, 60)).green() < 60
    assert a.pixel(100, 10) == img.pixel(100, 10)
    t = edits.draw_text(img, QPointF(10, 10), "안녕 Hi", QColor(255, 255, 0), 24, box=True)
    assert t.size() == img.size() and t != img
    assert edits.draw_text(img, QPointF(0, 0), "   ", red, 20) is img   # 빈 글자는 변화 없음
    s = edits.default_sizes(QImage(4000, 3000, QImage.Format_RGB32))
    assert s["line"] == 18 and s["text"] == 120 and s["block"] == 60


def test_canvas_tool_gestures():
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QMouseEvent
    from picswift.canvas import ImageCanvas
    c = ImageCanvas()
    c.resize(400, 240)
    c.set_image(_gradient(200, 120))     # 맞춤 = 100%, 가운데 (100, 60) 오프셋
    rects, lines, points = [], [], []
    c.annotateRect.connect(rects.append)
    c.annotateLine.connect(lambda a, b: lines.append((a, b)))
    c.annotatePoint.connect(points.append)

    def drag(p1, p2):
        for typ, pos, btns in ((QEvent.MouseButtonPress, p1, Qt.LeftButton),
                               (QEvent.MouseMove, p2, Qt.LeftButton),
                               (QEvent.MouseButtonRelease, p2, Qt.NoButton)):
            ev = QMouseEvent(typ, QPointF(pos), QPointF(pos), Qt.LeftButton, btns, Qt.NoModifier)
            QApplication.sendEvent(c, ev)

    c.set_tool("mosaic")
    drag(QPoint(110, 70), QPoint(150, 100))
    assert rects and rects[0] == QRect(10, 10, 40, 30)
    drag(QPoint(120, 80), QPoint(121, 81))          # 너무 작은 영역은 무시
    assert len(rects) == 1 and c.tool() == "mosaic"  # 도구는 계속 유지
    c.set_tool("arrow")
    drag(QPoint(100, 60), QPoint(200, 120))
    a, b = lines[0]
    assert (a.x(), a.y(), b.x(), b.y()) == (0, 0, 100, 60)
    c.set_tool("text")
    drag(QPoint(130, 90), QPoint(130, 90))
    assert (points[0].x(), points[0].y()) == (30, 30)
    c.set_crop_mode(True)                           # 자르기를 켜면 도구는 꺼진다
    assert c.tool() == "" and c.crop_mode()


def test_window_annotate_flow(folder, monkeypatch):
    from picswift.window import MainWindow
    monkeypatch.setattr(QInputDialog, "getMultiLineText", staticmethod(lambda *a, **k: ("메모", True)))
    w = MainWindow()
    w.resize(900, 600)
    w.show()
    w.open_path(utils.list_images(str(folder))[1])
    assert wait_for(lambda: w.session is not None)
    orig = w.session.image
    w.a_mosaic.trigger()
    assert w.canvas.tool() == "mosaic" and w.tool_toolbar.isVisible()
    w.canvas.annotateRect.emit(QRect(5, 5, 40, 30))
    w.canvas.annotateLine.emit(QPointF(0, 0), QPointF(60, 40))   # 다른 도구 신호도 각각 한 단계
    w.canvas.annotatePoint.emit(QPointF(10, 10))                  # 글상자는 아직 떠 있는 층
    assert len(w.session._undo) == 2 and w.session.dirty and len(w.canvas.text_items) == 1
    w.undo(); w.undo(); w.undo()                                   # 글상자 → 화살표 → 모자이크 순서
    assert not w.canvas.text_items
    assert w.session.image == orig
    w.escape()
    assert w.canvas.tool() == "" and not w.tool_toolbar.isVisible() and not w.a_mosaic.isChecked()
    w.session.dirty = False
    w.close()


def test_recent_list(tmp_path):
    from PySide6.QtCore import QSettings
    from picswift import recent
    st = QSettings(str(tmp_path / "r.ini"), QSettings.IniFormat)
    for i in range(12):
        recent.add(st, str(tmp_path / f"f{i}"))
    items = recent.load(st)
    assert len(items) == recent.MAX_RECENT and items[0].endswith("f11")
    recent.add(st, str(tmp_path / "f5"))          # 다시 열면 맨 앞으로, 중복 없음
    items = recent.load(st)
    assert items[0].endswith("f5") and sum(p.endswith("f5") for p in items) == 1
    recent.clear(st)
    assert recent.load(st) == []


def test_window_recent_menu(folder, tmp_path):
    from picswift.window import MainWindow
    w = MainWindow()
    w.open_path(str(folder))                      # 첫 파일은 손상 파일이라 세션은 없음 → 목록으로 확인
    assert wait_for(lambda: len(w.files) == 5)
    w._build_recent_menu()
    texts = [a.text() for a in w.recent_menu.actions()]
    assert "사진 폴더" in texts[0] and texts[-1] == "목록 지우기"
    file_menu = w.menuBar().actions()[0].menu()
    acts = file_menu.actions()
    assert acts[acts.index(w.a_open_dir) + 1].menu() is w.recent_menu   # 폴더 열기 바로 아래
    w.close()


def test_folder_watch(folder, monkeypatch):
    from picswift.window import MainWindow
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    w = MainWindow()
    files = utils.list_images(str(folder))
    w.open_path(files[2])                         # img2.png
    assert wait_for(lambda: w.session is not None and len(w.files) == 5)
    # 1) 다른 파일 추가 → 목록만 갱신, 현재 사진 유지
    Image.new("RGB", (30, 30), "green").save(folder / "img3.png")
    assert wait_for(lambda: len(w.files) == 6, 4000)
    assert w.session.path == files[2] and w.filmstrip.count() == 6
    # 2) 내가 편집 후 저장 → 자기 저장은 무시 (실행취소 기록 유지)
    w._edit(edits.rotate, 90)
    assert w.save()
    time.sleep(0.6)
    wait_for(lambda: False, 600)
    assert w.session.can_undo()
    # 3) 다른 프로그램이 현재 파일 수정 → 다시 불러오기
    w._ignore_fs_until = 0
    Image.new("RGB", (77, 33), "blue").save(files[2])
    assert wait_for(lambda: w.session and w.session.image.width() == 77, 4000)
    # 4) 현재 파일이 밖에서 삭제 → 가까운 사진으로 이동
    os.remove(files[2])
    assert wait_for(lambda: w.session and w.session.path != files[2] and len(w.files) == 5, 4000)
    w.close()


def test_updater(monkeypatch, tmp_path):
    import http.server
    import json
    import threading
    from picswift import updater
    assert updater.is_newer("1.10.0", "1.9.9") and updater.is_newer("v2.0", "1.2.0")
    assert not updater.is_newer("1.2.0", "1.2.0") and not updater.is_newer("1.1.9", "1.2.0")
    assert updater.parse_version("v1.3.0-beta") == (1, 3, 0)

    import hashlib
    payload = b"MZ fake installer" * 1000
    sums = f"{hashlib.sha256(payload).hexdigest()}  PicSwift_Setup_9.9.9.exe\n0000  other.exe\n".encode()
    files = {"/inst": payload, "/sums": sums, "/bad": b"tampered"}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ua = self.headers.get("User-Agent", "")
            data = files.get(self.path, body)
            self.send_response(200 if ua.startswith("PicSwift/") else 400)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    url = base + "/latest"
    body = json.dumps({"tag_name": "v9.9.9", "html_url": "https://example.invalid/r", "body": "새 기능",
                       "assets": [
                           {"name": "PicSwift_Setup.exe", "browser_download_url": base + "/bad", "size": 8},
                           {"name": "PicSwift_Setup_9.9.9.exe", "browser_download_url": base + "/inst",
                            "size": len(payload)},
                           {"name": "SHA256SUMS.txt", "browser_download_url": base + "/sums", "size": 99}]}).encode()
    info = updater.fetch_latest(url)
    assert info["version"] == "9.9.9" and info["url"] == "https://example.invalid/r" and info["notes"] == "새 기능"
    assert info["installer_name"] == "PicSwift_Setup_9.9.9.exe" and info["installer_url"] == base + "/inst"
    assert info["sums_url"] == base + "/sums" and info["size"] == len(payload)
    assert updater.parse_release({"tag_name": "v1"})["installer_url"] == ""          # 첨부 없는 릴리스

    # 체크섬 파일 해석 / 설치판 판별 (개발 환경 = 설치판 아님 → 자동 설치 안 함)
    assert updater.expected_sha256(sums.decode(), "PicSwift_Setup_9.9.9.exe") == hashlib.sha256(payload).hexdigest()
    assert updater.expected_sha256(sums.decode(), "nope.exe") == ""
    assert updater.installed_root() == ""
    root = tmp_path / "PicSwift"
    (root / "python").mkdir(parents=True)
    for n in ("PicSwift.exe", "Uninstall.exe", "python/pythonw.exe"):
        (root / n).write_bytes(b"")
    assert updater.installed_root(str(root / "python" / "pythonw.exe")) == str(root)

    # 내려받기: 진행률, 해시 검증, 변조된 파일은 거부하고 흔적을 남기지 않음
    monkeypatch.setattr(updater, "download_dir", lambda: str(tmp_path))
    prog = []
    path = updater.download_update(info, progress=lambda d, t: prog.append((d, t)))
    assert open(path, "rb").read() == payload and prog[-1] == (len(payload), len(payload))
    assert updater.download_update(info) == path                                   # 이미 받은 파일 재사용
    os.remove(path)
    with pytest.raises(RuntimeError):
        updater.download_update(dict(info, installer_url=base + "/bad"))
    assert not any(n.startswith("PicSwift_Setup") for n in os.listdir(tmp_path))

    got = []
    c = updater.UpdateChecker(url=url)
    c.result.connect(lambda i, e, m: got.append((i, e, m)))
    c.check(manual=True)
    assert wait_for(lambda: bool(got), 5000) and got[0][0]["version"] == "9.9.9" and got[0][2] is True
    bad = updater.UpdateChecker(url=f"http://127.0.0.1:{srv.server_port}/x".replace(str(srv.server_port), "1"))
    errs = []
    bad.result.connect(lambda i, e, m: errs.append(e))
    bad.check()
    assert wait_for(lambda: bool(errs), 8000) and errs[0]           # 실패는 오류 문자열로 (예외 아님)

    # 창 처리: 새 버전 → 대화상자, 최신/실패 → 수동일 때만 안내
    from picswift.window import MainWindow
    shown, pick = [], [""]

    def fake_exec(self):
        shown.append(self.text() + "|" + "/".join(b.text() for b in self.buttons()))
        self.clickedButton = lambda: next((b for b in self.buttons() if b.text() == pick[0]), None)
        return 0

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(a[2])))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: shown.append(a[2])))
    w = MainWindow()
    w._on_update_result({"version": "9.9.9", "url": "u", "notes": ""}, "", False)
    w._on_update_result({"version": "0.0.1", "url": "u", "notes": ""}, "", False)  # 자동+최신 → 조용히
    w._on_update_result({}, "404", False)                                        # 자동+실패 → 조용히
    w._on_update_result({}, "404", True)                                         # 수동+실패 → 안내
    assert len(shown) == 2 and "9.9.9" in shown[0] and "확인할 수 없습니다" in shown[1]
    assert "설치하고 다시 실행" not in shown[0] and "다운로드 페이지 열기" in shown[0]   # 설치판이 아니면 자동 설치 없음

    # 설치판: 먼저 묻고, [나중에]면 아무것도 내려받지 않고 다음에 켤 때 다시 묻는다
    launched = []
    monkeypatch.setattr(w, "_can_self_update", lambda i: True)
    monkeypatch.setattr(updater, "launch_installer", launched.append)
    downloaded = tmp_path / "PicSwift_Setup_9.9.9.exe"
    pick[0] = "나중에"
    for n in (3, 4):
        w._on_update_result(info, "", False)
        assert len(shown) == n and "설치하고 다시 실행" in shown[-1] and w._downloader is None
    assert not downloaded.exists() and not launched
    # 허용했지만 받은 파일이 변조됨 → 안내만 하고 설치하지 않음
    pick[0] = "설치하고 다시 실행"
    w._on_update_result(dict(info, installer_url=base + "/bad"), "", False)
    assert wait_for(lambda: w._downloader is None, 8000) and "checksum" in shown[-1] and not launched
    # 내려받기 취소 → 설치하지 않음
    w._on_update_result(info, "", False)
    w._update_progress.findChild(QPushButton).click()                            # [취소]
    assert wait_for(lambda: w._downloader is None, 8000) and not launched
    # [이 버전 건너뛰기] → 자동으로는 다시 묻지 않지만 직접 확인하면 묻는다
    pick[0], n = "이 버전 건너뛰기", len(shown)
    w._on_update_result(info, "", False)
    w._on_update_result(info, "", False)
    assert len(shown) == n + 1
    # 허용 → 내려받고 바로 설치 프로그램 실행 후 앱 종료
    w.show()
    pick[0] = "설치하고 다시 실행"
    w._on_update_result(info, "", True)
    assert wait_for(lambda: bool(launched), 8000) and launched == [str(downloaded)]
    assert not w.isVisible()
    w.settings.remove("skipped_version")
    # 설치 프로그램을 띄우지 못하면 앱을 닫지 않는다
    def fail(_p):
        raise OSError("blocked")
    monkeypatch.setattr(updater, "launch_installer", fail)
    w = MainWindow()
    w.show()
    w._install_update(str(downloaded))
    assert w.isVisible() and "blocked" in shown[-1]
    w.close()
    srv.shutdown()


def test_update_check_on_every_start(monkeypatch):
    """시간 간격 제한 없이 켤 때마다 확인하고, 메뉴에서 끄면 확인하지 않는다."""
    from picswift import updater, window
    calls = []
    monkeypatch.delenv("PICSWIFT_NO_UPDATE_CHECK")
    monkeypatch.setattr(window, "UPDATE_DELAY_MS", 0)
    monkeypatch.setattr(updater.UpdateChecker, "check", lambda self, manual=False: calls.append(manual))
    for n in (1, 2):
        w = window.MainWindow()
        assert wait_for(lambda: len(calls) == n, 2000)
        w.close()
    w.settings.setValue("auto_update", "false")
    w = window.MainWindow()
    wait_for(lambda: False, 200)
    assert calls == [False, False]
    w.settings.remove("auto_update")
    w.close()


def test_title_version_and_hidden_toolbar():
    from picswift import __version__
    from picswift.window import MainWindow
    w = MainWindow()
    w.show()
    assert __version__ in w.windowTitle()
    assert not w.toolbar.isVisible() and not w.a_toolbar.isChecked()             # 평소엔 숨김
    w.a_toolbar.trigger()
    assert w.toolbar.isVisible() and w.settings.value("toolbar", False, bool)
    assert w.menuBar().cornerWidget() is w.toolbar_btn
    w.a_toolbar.trigger()
    assert not w.toolbar.isVisible()
    w.close()


# ================================================================ v1.3
from picswift import ratings, tone  # noqa: E402


def _folder_window(folder, monkeypatch, index=1):
    """첫 파일(broken.png)은 열 수 없으므로 목록을 기다린 뒤 index 번째로 이동."""
    from picswift.window import MainWindow
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    w = MainWindow()
    w.open_path(str(folder))
    assert wait_for(lambda: len(w.files) >= 5)
    w.go(index)
    assert wait_for(lambda: w.session is not None and w.session.path == w.files[index])
    return w


def test_mark_store_and_filters(tmp_path):
    st = ratings.MarkStore(str(tmp_path / "db"))
    a, b, c = (str(tmp_path / n) for n in ("a.jpg", "b.jpg", "c.jpg"))
    assert st.get(a) == ratings.EMPTY
    st.set_rating(a, 4)
    st.set_label(a, "red")
    st.set_rating(b, 2)
    assert st.get(a) == ratings.Mark(4, "red")
    assert st.set_label(a, "red").label == ""          # 같은 라벨 = 해제
    st.set_label(a, "green")
    st.set_rating(b, 9)                                 # 범위 보정
    assert st.get(b).rating == 5
    st.set_rating(b, 0)
    assert st.get(b).empty()
    # 다시 열어도 유지 (캐시가 아닌 DB)
    st.close()
    st = ratings.MarkStore(str(tmp_path / "db"))
    marks = st.get_many([a, b, c])
    assert marks[a] == ratings.Mark(4, "green") and marks[c].empty()
    m = ratings.matches
    assert m(marks[a], "r3") and not m(marks[a], "r5") and m(marks[a], "label:green")
    assert m(marks[c], "none") and not m(marks[a], "none") and m(marks[c], "all")
    st.move(a, c)
    assert st.get(a).empty() and st.get(c).rating == 4
    assert ratings.filter_name("r3") == "★★★ 이상" and ratings.filter_name("r5") == "★★★★★"


def test_collect_copy_and_move(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    files = []
    for n in ("x.jpg", "y.jpg"):
        Image.new("RGB", (10, 10)).save(src / n)
        files.append(str(src / n))
    dest = tmp_path / "picked"
    dest.mkdir()
    Image.new("RGB", (10, 10)).save(dest / "x.jpg")           # 이름 충돌
    st = ratings.MarkStore(str(tmp_path / "db"))
    st.set_rating(files[0], 5)
    res = ratings.collect(files[:1], str(dest), move=False, store=st)
    assert not res.failed and res.done[0][1].endswith("x (2).jpg")
    assert os.path.exists(files[0]) and st.get(res.done[0][1]).rating == 5
    res = ratings.collect(files, str(dest), move=True, store=st)
    assert len(res.done) == 2 and not os.path.exists(files[0])
    moved = res.done[0][1]
    assert st.get(files[0]).empty() and st.get(moved).rating == 5
    res = ratings.collect([moved], str(dest), move=True)        # 이미 그 폴더 → 실패로 보고, 파일 그대로
    assert res.failed and os.path.exists(moved)


def test_window_rating_filter_flow(folder, monkeypatch):
    w = _folder_window(folder, monkeypatch)
    w.rating_actions[3].trigger()                     # Ctrl+3
    w.label_actions[1].trigger()                      # Alt+1 빨강
    assert w.current_mark() == ratings.Mark(3, "red")
    assert "★★★" in w.st_mark.text()
    w.go(3)
    assert wait_for(lambda: w.session and w.session.path.endswith("img10.jpg"))
    w.set_rating(5)
    # 필터 ★3 이상 → 2장만
    w.set_filter("r3")
    assert [os.path.basename(p) for p in w.files] == ["img1.png", "img10.jpg"]
    assert w.filter_box.currentData() == "r3"
    # 필터 중 별점을 낮추면 목록에서 빠지고 다음 사진으로
    assert wait_for(lambda: w.session and w.session.path.endswith("img10.jpg"))
    w.set_rating(1)
    assert wait_for(lambda: [os.path.basename(p) for p in w.files] == ["img1.png"])
    assert wait_for(lambda: w.session and w.session.path.endswith("img1.png"))
    # 폴더에 새 파일이 생겨도 필터 유지
    Image.new("RGB", (30, 30)).save(folder / "new.png")
    w._on_folder_changed()
    assert [os.path.basename(p) for p in w.files] == ["img1.png"] and len(w._all_files) == 6
    w.set_filter("label:red")
    assert [os.path.basename(p) for p in w.files] == ["img1.png"]
    w.set_filter("label:blue")
    assert w.files == [] and w.session is None
    w.set_filter("all")
    assert wait_for(lambda: len(w.files) == 6 and w.filmstrip.count() == 6)
    w.close()


def test_compare_view_sync_and_swap(folder, monkeypatch):
    w = _folder_window(folder, monkeypatch)
    w.resize(1200, 800)
    w.show()
    # 편집 전후
    w._edit(edits.rotate, 90)
    w.toggle_compare("before")
    assert w.compare_canvas.isVisible() and w.compare_toolbar.isVisible()
    assert w.compare_canvas.image().size() == w.session.original.size() != w.session.image.size()
    assert w.compare_canvas.caption == "원본"
    w.undo()
    assert w.canvas.caption.startswith("편집 후")
    # 보기 동기화: 오른쪽을 확대하면 왼쪽도 같은 표시 폭/중심
    w.canvas.zoom_in()
    w.canvas.zoom_in()
    l, r = w.compare_canvas.view_state(), w.canvas.view_state()
    assert not l[0] and abs(l[1] - r[1]) < 0.5 and abs(l[2] - r[2]) < 0.01
    # 두 사진 비교: 고정 후 넘기기, 좌우 바꾸기
    w.session.dirty = False          # (저장 여부 질문 생략)
    w.toggle_compare("pin")
    assert w.compare_mode == "pin" and w._pin[0].endswith("img1.png")
    w.step(1)
    assert wait_for(lambda: w.session and w.session.path.endswith("img2.png"))
    assert w.compare_canvas.caption.startswith("img1.png") and w.canvas.caption.startswith("img2.png")
    w.swap_compare()
    assert wait_for(lambda: w.session and w.session.path.endswith("img1.png"))
    assert w._pin[0].endswith("img2.png")
    w.escape()
    assert not w.compare_mode and not w.compare_canvas.isVisible() and w.canvas.caption == ""
    w.close()


def test_tone_luts_and_histogram():
    assert tone.levels_lut() == tone.IDENTITY
    assert tone.curve_lut([(0, 0), (255, 255)]) == tone.IDENTITY
    lv = tone.levels_lut(20, 200)
    assert lv[20] == 0 and lv[200] == 255 and lv[110] in (127, 128)
    assert tone.levels_lut(gamma=2.0)[64] > 64                      # 감마 > 1 = 밝게
    assert tone.levels_lut(out_black=30, out_white=220)[0] == 30
    # 단조 점 → 단조 곡선 (출렁임 없음), 점을 정확히 지남
    lut = tone.curve_lut([(0, 0), (64, 20), (80, 200), (255, 255)])
    assert all(lut[i] <= lut[i + 1] for i in range(255))
    assert lut[64] == 20 and lut[80] == 200
    img = make(100, 50, (100, 150, 200, 255))
    h = tone.histogram(img)
    assert h["r"][100] == 5000 and h["g"][150] == 5000 and sum(h["l"]) == 5000
    assert tone.clipping(h) == (0.0, 0.0)
    out = tone.apply_luts(img, rgb=tone.levels_lut(0, 200), r=[255 - i for i in range(256)])
    c = out.pixelColor(0, 0)
    assert (c.red(), c.green(), c.blue()) == (tone.levels_lut(0, 200)[155], 191, 255)
    assert tone.apply_luts(img) is img
    # 알파 보존
    t = tone.apply_luts(make(4, 4, (10, 10, 10, 77)), rgb=tone.levels_lut(0, 128))
    assert t.pixelColor(0, 0).alpha() == 77
    g = _gradient()
    b, w_ = tone.auto_levels(tone.histogram(g))
    assert 0 <= b < w_ <= 255


def test_tone_dialog_and_window(folder, monkeypatch):
    from picswift.tonedialog import ToneDialog, gamma_from_slider
    assert gamma_from_slider(0) == 1.0 and gamma_from_slider(100) == 4.0
    dlg = ToneDialog(_gradient())
    assert dlg.is_identity()
    dlg.s_black.setValue(30)
    dlg.curves["r"] = [(0, 0), (128, 180), (255, 255)]
    luts = dlg.luts()
    assert luts["rgb"][30] == 0 and luts["r"][128] == 180 and luts["g"] is None
    dlg.reset()
    assert dlg.is_identity()
    dlg.s_white.setValue(10)                         # 흰점이 검정점보다 작아지지 않음
    assert dlg.s_black.value() < dlg.s_white.value()
    w = _window_with(str(folder / "img1.png"), monkeypatch)
    w.show()
    w.a_info.setChecked(True)
    w.toggle_info()
    assert wait_for(lambda: w.info_panel.histogram.hist)
    before = w.session.image.pixelColor(0, 0)
    monkeypatch.setattr(ToneDialog, "exec", lambda self: (self.s_black.setValue(100), 1)[1])
    w.tone_dialog()
    after = w.session.image.pixelColor(0, 0)
    assert w.session.dirty and after != before and w.session.can_undo()
    w.close()


def test_theme_switch(folder, monkeypatch):
    from picswift import theme
    w = _folder_window(folder, monkeypatch)
    w.set_theme("light")
    assert theme.current() == "light" and app.palette().window().color().lightness() > 200
    assert theme.colors()["strip"] in w.filmstrip.styleSheet()
    w.set_theme("dark")
    assert theme.current() == "dark" and app.palette().window().color().lightness() < 80
    assert w.settings.value("theme") == "dark"
    w.close()


def test_english_ui(monkeypatch):
    from picswift import i18n
    from picswift.i18n import tr
    i18n.set_language("en")
    try:
        assert tr("열기…") == "Open…"
        assert ratings.filter_name("label:red") == "Label: Red"
        from picswift.window import MainWindow
        w = MainWindow()
        titles = [a.text() for a in w.menuBar().actions()]
        assert titles[0] == "&File" and not any(re.search("[가-힣]", t) for t in titles)
        texts = [a.text() for a in w.findChildren(QAction)] + [a.toolTip() for a in w.findChildren(QAction)]
        hangul = [t for t in texts if re.search("[가-힣]", t) and t != "한국어"]
        assert not hangul, hangul[:5]
        w.close()
    finally:
        i18n.set_language("ko")


def _hangul_literals(path):
    """docstring 과 tr()/N_() 인자 외의 한글 문자열 리터럴 (= 번역 누락)."""
    import ast
    tree = ast.parse(open(path, encoding="utf-8").read())
    ok_nodes, docs = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("tr", "N_"):
            for a in node.args:
                ok_nodes.update(id(n) for n in ast.walk(a))
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search("[가-힣]", node.value):
            if id(node) not in ok_nodes and id(node) not in docs and node.value not in ALLOWED_HANGUL:
                bad.append((node.lineno, node.value))
    return bad


ALLOWED_HANGUL = {"한국어"}     # 언어 이름은 그 언어로 표시


def _tr_keys(path):
    import ast
    keys = []
    for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("tr", "N_") and node.args:
            a = node.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str):
                keys.append((node.lineno, a.value))
    return keys


def test_translation_coverage():
    import glob
    import string
    from picswift.i18n_en import EN
    src = sorted(glob.glob(os.path.join(os.path.dirname(edits.__file__), "*.py")))
    src = [p for p in src if not p.endswith("i18n_en.py")]
    missing, untranslated = [], []
    for p in src:
        untranslated += [(os.path.basename(p), *x) for x in _hangul_literals(p)]
        missing += [(os.path.basename(p), ln, k) for ln, k in _tr_keys(p)
                    if re.search("[가-힣]", k) and k not in EN]
    assert not untranslated, untranslated[:20]
    assert not missing, missing[:20]
    fmt = string.Formatter()
    for k, v in EN.items():
        names = lambda s: sorted(f for _, f, _, _ in fmt.parse(s) if f is not None)  # noqa: E731
        assert names(k) == names(v), (k, v)
        assert not re.search("[가-힣]", v), v
        assert k.count("&") == v.count("&"), (k, v)       # 메뉴 가속키 유지


def test_text_box_move_edit_delete(folder, monkeypatch):
    """글상자: 넣은 뒤에도 끌어 옮기고, 더블클릭으로 고치고, Del 로 지우고, 다른 편집 때 사진에 합쳐진다."""
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QPoint
    answers = ["첫 글", "고친 글"]
    monkeypatch.setattr(QInputDialog, "getMultiLineText", staticmethod(lambda *a, **k: (answers.pop(0), True)))
    w = _folder_window(folder, monkeypatch)
    w.resize(900, 600)
    w.show()
    c = w.canvas
    orig = w.session.image
    w.a_text.trigger()
    c.fit()
    QTest.qWait(30)
    at = lambda x, y: c.to_widget(QPointF(x, y)).toPoint()               # noqa: E731
    QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, at(10, 10))      # 빈 곳 → 새 글상자
    assert len(c.text_items) == 1 and c.text_sel == 0
    assert w.session.image == orig and "[*]" in w.windowTitle() and w.isWindowModified()
    r0 = edits.text_rect(c.text_items[0]["pos"], "첫 글", c.text_items[0]["size"])

    # 끌어서 옮기기
    start = at(r0.center().x(), r0.center().y())
    QTest.mousePress(c, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(c, start + QPoint(60, 40))
    QTest.mouseRelease(c, Qt.LeftButton, Qt.NoModifier, start + QPoint(60, 40))
    moved = c.text_items[0]["pos"]
    assert moved.x() > r0.x() + 10 and moved.y() > r0.y() + 10 and len(c.text_items) == 1

    # 더블클릭 → 내용 수정, 색·크기 바꾸면 선택한 글상자에 적용
    r1 = edits.text_rect(moved, "첫 글", c.text_items[0]["size"])
    c.textEditRequested.emit(c.text_at(r1.center()))
    assert c.text_items[0]["text"] == "고친 글"
    old = c.text_items[0]["size"]
    w.size_box.setCurrentIndex(len(SIZES_W()) - 1)
    assert c.text_items[0]["size"] > old

    # Del 은 파일이 아니라 선택한 글상자를 지운다
    deleted = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: deleted.append(1) or QMessageBox.No))
    w.a_delete.trigger()
    assert not c.text_items and not deleted and os.path.exists(w.session.path)

    # 다시 넣고 → 다른 도구로 바꾸면 사진에 새겨짐 (실행취소 1단계)
    answers.append("남길 글")
    QTest.mouseClick(c, Qt.LeftButton, Qt.NoModifier, at(20, 20))
    assert len(c.text_items) == 1
    w.a_arrow.trigger()
    assert not c.text_items and w.session.image != orig and len(w.session._undo) == 1
    w.undo()
    assert w.session.image == orig
    w.session.dirty = False
    w.close()


def SIZES_W():
    from picswift.window import SIZES
    return SIZES


def test_wheel_flips_photos_unless_zoom_checked(folder, monkeypatch):
    from PySide6.QtCore import QPoint as P
    from PySide6.QtGui import QWheelEvent
    w = _folder_window(folder, monkeypatch)
    w.resize(900, 600)
    w.show()
    c = w.canvas

    def wheel(dy, mods=Qt.NoModifier):
        pos = QPointF(c.width() / 2, c.height() / 2)
        ev = QWheelEvent(pos, c.mapToGlobal(pos), P(0, 0), P(0, dy), Qt.NoButton, mods, Qt.NoScrollPhase, False)
        QApplication.sendEvent(c, ev)

    assert not w.zoom_check.isChecked() and not c.wheel_zoom              # 기본: 사진 넘기기
    i, z = w.index, c.zoom
    wheel(-120)                                                            # 아래로 → 다음 사진
    assert w.index == i + 1
    wheel(120)
    assert w.index == i
    wheel(-40); wheel(-40)                                                 # 터치패드: 모아서 한 칸
    assert w.index == i
    wheel(-40)
    assert w.index == i + 1
    assert wait_for(lambda: w.session is not None)
    z = c.zoom
    wheel(120, Qt.ControlModifier)                                         # Ctrl+휠은 항상 확대
    assert c.zoom > z and w.index == i + 1

    w.zoom_check.setChecked(True)                                          # 확대 체크 → 휠 = 확대/축소
    assert w.a_wheel_zoom.isChecked() and c.wheel_zoom and w.settings.value("wheel_zoom") == "true"
    z = c.zoom
    wheel(-120)
    assert c.zoom < z and w.index == i + 1
    w.a_wheel_zoom.trigger()                                               # 메뉴/단축키(Z)와 체크 상자 동기화
    assert not w.zoom_check.isChecked() and not c.wheel_zoom
    w.close()
