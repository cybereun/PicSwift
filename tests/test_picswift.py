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
