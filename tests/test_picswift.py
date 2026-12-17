"""헤드리스 테스트: python -m pytest tests  (QT_QPA_PLATFORM=offscreen 자동 설정)"""
import os
import time
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile  # noqa: E402
os.environ["PICSWIFT_NO_UPDATE_CHECK"] = "1"   # 테스트 중 실제 네트워크 요청 금지
os.environ["PICSWIFT_SETTINGS"] = os.path.join(tempfile.mkdtemp(prefix="picswift-test-"), "settings.ini")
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
    w.canvas.annotatePoint.emit(QPointF(10, 10))
    assert len(w.session._undo) == 3 and w.session.dirty
    w.undo(); w.undo(); w.undo()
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


def test_updater(monkeypatch):
    import http.server
    import json
    import threading
    from picswift import updater
    assert updater.is_newer("1.10.0", "1.9.9") and updater.is_newer("v2.0", "1.2.0")
    assert not updater.is_newer("1.2.0", "1.2.0") and not updater.is_newer("1.1.9", "1.2.0")
    assert updater.parse_version("v1.3.0-beta") == (1, 3, 0)

    body = json.dumps({"tag_name": "v9.9.9", "html_url": "https://example.invalid/r", "body": "새 기능"}).encode()

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            ua = self.headers.get("User-Agent", "")
            self.send_response(200 if ua.startswith("PicSwift/") else 400)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/latest"
    info = updater.fetch_latest(url)
    assert info == {"version": "9.9.9", "url": "https://example.invalid/r", "notes": "새 기능"}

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
    srv.shutdown()

    # 창 처리: 새 버전 → 대화상자, 최신/실패 → 수동일 때만 안내
    from picswift.window import MainWindow
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: shown.append(self.text()) or 0)
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: shown.append(a[2])))
    w = MainWindow()
    w._on_update_result({"version": "9.9.9", "url": "u", "notes": ""}, "", False)
    w._on_update_result({"version": "0.0.1", "url": "u", "notes": ""}, "", False)  # 자동+최신 → 조용히
    w._on_update_result({}, "404", False)                                        # 자동+실패 → 조용히
    w._on_update_result({}, "404", True)                                         # 수동+실패 → 안내
    assert len(shown) == 2 and "9.9.9" in shown[0] and "확인할 수 없습니다" in shown[1]
    w.close()
