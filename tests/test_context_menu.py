"""우클릭 컨텍스트 메뉴 및 파일 관리(복사·이동·이름변경·배경화면·EXIF) 테스트."""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["PICSWIFT_NO_UPDATE_CHECK"] = "1"
os.environ.setdefault("PICSWIFT_SETTINGS", os.path.join(tempfile.mkdtemp(prefix="picswift-ctx-test-"), "settings.ini"))
os.environ.setdefault("PICSWIFT_DATA_DIR", tempfile.mkdtemp(prefix="picswift-ctx-data-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, QSettings, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox  # noqa: E402

from picswift import ratings  # noqa: E402

app = QApplication.instance() or QApplication([])


def make_img(w=60, h=40, color=(80, 140, 220, 255)) -> QImage:
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(QColor(*color))
    return img


# ---------------------------------------------------------------- Task 1: fileops
def test_dest_dirs_lru_and_limit(tmp_path):
    from picswift import fileops

    settings = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)
    assert fileops.load_dest_dirs(settings) == []

    dirs = [tmp_path / f"dir_{i}" for i in range(7)]
    for d in dirs:
        d.mkdir()
        fileops.add_dest_dir(settings, str(d))

    loaded = fileops.load_dest_dirs(settings)
    assert len(loaded) == fileops.MAX_DEST_DIRS == 5
    assert loaded[0] == os.path.normpath(str(dirs[-1]))
    assert os.path.normpath(str(dirs[0])) not in loaded

    # 기존 항목을 대소문자 다르게 다시 추가하면 맨 앞으로 올라오고 중복 없음
    again = str(dirs[3]).upper()
    fileops.add_dest_dir(settings, again)
    loaded2 = fileops.load_dest_dirs(settings)
    assert len(loaded2) == 5
    assert os.path.normcase(loaded2[0]) == os.path.normcase(str(dirs[3]))

    fileops.clear_dest_dirs(settings)
    assert fileops.load_dest_dirs(settings) == []


def test_validate_rename_rules(tmp_path):
    from picswift import fileops

    src = tmp_path / "photo.jpg"
    other = tmp_path / "other.jpg"
    src.write_bytes(b"a")
    other.write_bytes(b"b")

    # 확장자 생략 시 원본 확장자 자동 유지
    dst, err = fileops.validate_rename(str(src), "vacation")
    assert err == "" and dst == str(tmp_path / "vacation.jpg")

    # 확장자 직접 지정 허용
    dst, err = fileops.validate_rename(str(src), "vacation.png")
    assert err == "" and dst == str(tmp_path / "vacation.png")

    # 완전히 동일한 이름은 그대로 반환
    dst, err = fileops.validate_rename(str(src), "photo.jpg")
    assert err == "" and dst == str(src)

    # 대소문자만 변경하는 경우 허용 (Windows case-insensitive FS 충돌 오인 방지)
    dst, err = fileops.validate_rename(str(src), "Photo.jpg")
    assert err == "" and dst == str(tmp_path / "Photo.jpg")

    # 잘못된 이름들 거부
    for bad in ("", "   ", "a/b.jpg", "a\\b.jpg", "a:b.jpg", "a*b.jpg", "a?b.jpg",
                'a"b.jpg', "a<b.jpg", "a>b.jpg", "a|b.jpg", "bad.", "CON", "nul.jpg", "COM1.png"):
        dst, err = fileops.validate_rename(str(src), bad)
        assert dst is None and err, f"should reject {bad!r}"

    # 다른 기존 파일과 충돌 거부
    dst, err = fileops.validate_rename(str(src), "other.jpg")
    assert dst is None and err


def test_copy_and_move_file_with_marks_and_unique_name(tmp_path):
    from picswift import fileops

    src_dir = tmp_path / "src"
    dst_dir = tmp_path / "dst"
    src_dir.mkdir()
    dst_dir.mkdir()
    src = src_dir / "pic.png"
    Image.new("RGB", (20, 20), "blue").save(src)
    store = ratings.MarkStore(str(tmp_path / "db"))
    store.set_rating(str(src), 4)
    store.set_label(str(src), "green")

    # 같은 폴더로 복사/이동 거부
    out, err = fileops.copy_or_move_file(str(src), str(src_dir), move=False, store=store)
    assert out is None and err
    out, err = fileops.copy_or_move_file(str(src), str(src_dir), move=True, store=store)
    assert out is None and err

    # 복사 1회 + 충돌 시 자동 번호 부여 + 별점/라벨 복제
    out1, err = fileops.copy_or_move_file(str(src), str(dst_dir), move=False, store=store)
    assert err == "" and out1 == str(dst_dir / "pic.png")
    assert os.path.exists(src) and os.path.exists(out1)
    assert store.get(out1) == ratings.Mark(4, "green")

    out2, err = fileops.copy_or_move_file(str(src), str(dst_dir), move=False, store=store)
    assert err == "" and out2 == str(dst_dir / "pic (2).png")
    assert os.path.exists(out2)

    # 이동: 원본 제거, 대상 자동 번호(3), 별점/라벨 이관
    out3, err = fileops.copy_or_move_file(str(src), str(dst_dir), move=True, store=store)
    assert err == "" and out3 == str(dst_dir / "pic (3).png")
    assert not os.path.exists(src) and os.path.exists(out3)
    assert store.get(str(src)).empty()
    assert store.get(out3) == ratings.Mark(4, "green")
    store.close()


# ---------------------------------------------------------------- Task 2: wallpaper
def test_wallpaper_saves_png_and_applies_styles(tmp_path):
    from picswift import wallpaper

    img = make_img(80, 50, (30, 120, 200, 255))
    reg_calls = []
    spi_calls = []

    expected = {"fill": ("10", "0"), "fit": ("6", "0"), "center": ("0", "0")}
    for style, pair in expected.items():
        reg_calls.clear()
        spi_calls.clear()
        ok, path = wallpaper.apply_wallpaper(
            img,
            style=style,
            data_dir=str(tmp_path),
            _set_reg=lambda s, t: reg_calls.append((s, t)),
            _set_spi=lambda p: spi_calls.append(p) or True,
            _platform="win32",
        )
        assert ok is True
        assert os.path.isfile(path) and path.endswith("wallpaper.png")
        assert not os.path.exists(path + ".tmp")
        assert reg_calls == [pair]
        assert spi_calls == [os.path.abspath(path)]
        # 저장된 PNG가 실제 유효한 이미지인지 확인
        loaded = QImage(path)
        assert not loaded.isNull() and loaded.size().toTuple() == (80, 50)


def test_wallpaper_handles_non_windows_and_api_failure(tmp_path):
    from picswift import wallpaper

    img = make_img(20, 20)
    ok, err = wallpaper.apply_wallpaper(img, data_dir=str(tmp_path), _platform="linux")
    assert ok is False and err

    ok, err = wallpaper.apply_wallpaper(QImage(), data_dir=str(tmp_path), _platform="win32")
    assert ok is False and err

    ok, err = wallpaper.apply_wallpaper(
        img,
        style="fill",
        data_dir=str(tmp_path),
        _set_reg=lambda _s, _t: None,
        _set_spi=lambda _p: False,
        _platform="win32",
    )
    assert ok is False and err


# ---------------------------------------------------------------- Task 3: ExifDialog
def test_exif_dialog_renders_sections_gps_and_clipboard():
    from picswift.infopanel import ExifDialog, render_info_html
    from picswift.metadata import Info
    from picswift import tone

    info = Info(
        sections=[
            ("파일", [("이름", "shot.jpg"), ("해상도", "4000 × 3000")]),
            ("촬영 정보", [("카메라", "Sony A7"), ("ISO", "400")]),
        ],
        gps=(37.5665, 126.9780),
        has_exif=True,
    )
    html_text = render_info_html(info, note="편집 중")
    assert "Sony A7" in html_text and "400" in html_text
    assert "openstreetmap.org/?mlat=37.566500&mlon=126.978000" in html_text
    assert "편집 중" in html_text

    hist = tone.histogram(make_img(20, 20))
    clip = tone.clipping(hist)
    dlg = ExifDialog(info, hist, clip, note="편집 중")
    assert "Sony A7" in dlg.label.text()
    assert "openstreetmap.org" in dlg.label.text()
    dlg.close()

    # 클립보드 이미지 등 info=None 케이스
    dlg2 = ExifDialog(None, hist, clip, empty_text="클립보드 이미지  60 × 40")
    assert "클립보드 이미지  60 × 40" in dlg2.label.text()
    dlg2.close()


