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
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from picswift import ratings  # noqa: E402

app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def own_settings(tmp_path_factory, monkeypatch):
    """창 배치·정보 패널 같은 설정이 다른 테스트로 새지 않게 한다."""
    monkeypatch.setenv("PICSWIFT_SETTINGS", str(tmp_path_factory.mktemp("settings") / "settings.ini"))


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
    again = str(dirs[3]).upper() if os.name == "nt" else str(dirs[3])      # 다른 OS 는 대소문자를 구분한다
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


# ---------------------------------------------------------------- Task 4: Context menu & MainWindow
def _wait_for(cond, ms=5000):
    import time
    end = time.time() + ms / 1000
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return False


@pytest.fixture
def img_folder(tmp_path):
    d = tmp_path / "사진 모음"
    d.mkdir()
    for i, name in enumerate(["img1.png", "img2.png", "img10.jpg"]):
        Image.new("RGB", (80 + i * 10, 60), (40 * (i + 1), 100, 180)).save(d / name)
    return d


def _open_win(folder, monkeypatch):
    from picswift.window import MainWindow
    w = MainWindow()
    w.open_path(str(folder))
    assert _wait_for(lambda: w.session is not None and len(w.files) >= 1)
    return w


def _menu_texts(menu):
    return [a.text() for a in menu.actions() if not a.isSeparator()]


def _find_action(menu, text):
    for a in menu.actions():
        if a.text() == text:
            return a
    return None


def test_context_menu_empty_clipboard_file_and_modes(img_folder, monkeypatch):
    from picswift.window import MainWindow

    w = MainWindow()
    assert w.canvas.contextMenuPolicy() == Qt.CustomContextMenu
    assert w.compare_canvas.contextMenuPolicy() == Qt.CustomContextMenu

    # 1) 빈 화면: 열기 / 폴더 열기 / 붙여넣기 / 도구 모음만 표시
    m_empty = w.build_canvas_menu(w.canvas)
    texts = _menu_texts(m_empty)
    assert "열기…" in texts and "폴더 열기…" in texts and "붙여넣기" in texts and "☰ 도구 모음" in texts
    assert "이름 변경…" not in texts and "휴지통으로 삭제" not in texts

    # 2) 파일 열린 상태
    w.open_path(str(img_folder))
    assert _wait_for(lambda: w.session is not None and len(w.files) == 3)
    m_file = w.build_canvas_menu(w.canvas)
    texts = _menu_texts(m_file)
    for label in ("이미지 복사", "다른 폴더로 복사", "다른 폴더로 이동", "이름 변경…",
                  "휴지통으로 삭제", "바탕화면 배경으로 설정", "EXIF · 사진 정보",
                  "탐색기에서 보기", "경로 복사", "⟳ 오른쪽 회전", "⟲ 왼쪽 회전",
                  "편집", "고르기", "화면 맞춤", "실제 크기", "전체 화면", "☰ 도구 모음"):
        act = _find_action(m_file, label)
        assert act is not None, f"missing action: {label}"
        assert act.isEnabled(), f"expected enabled: {label}"

    # 바탕화면 하위 메뉴에 채우기/맞춤/가운데 존재
    wp_sub = _find_action(m_file, "바탕화면 배경으로 설정").menu()
    assert _menu_texts(wp_sub) == ["채우기", "맞춤", "가운데"]

    # 3) 자르기 모드: 상단에 적용/취소 표시
    w.toggle_crop()
    m_crop = w.build_canvas_menu(w.canvas)
    crop_texts = _menu_texts(m_crop)
    assert crop_texts[:2] == ["✔ 적용", "✖ 취소"]
    w.canvas.set_crop_mode(False)

    # 4) 텍스트 도구 + 글상자 위 우클릭
    w.resize(800, 600)
    w.show()
    w.canvas.fit()
    w.toggle_tool("text")
    w.canvas.text_items.append({
        "pos": QPointF(10, 10), "text": "메모", "color": QColor("#ff3b30"), "size": 24, "box": True,
    })
    w.canvas.text_sel = 0
    box_pos = w.canvas.to_widget(QPointF(20, 20)).toPoint()
    m_text = w.build_canvas_menu(w.canvas, box_pos)
    t_texts = _menu_texts(m_text)
    assert "텍스트 수정" in t_texts[:3] and "선택 글상자 삭제" in t_texts[:3] and "✔ 끝내기" in t_texts[:4]
    w.canvas.take_texts()
    w.canvas.set_tool("")

    # 5) 클립보드 이미지: 파일 전용 항목은 비활성, 이미지 복사/바탕화면/EXIF/편집은 활성
    QApplication.clipboard().setImage(make_img(40, 30))
    w.paste_image()
    m_clip = w.build_canvas_menu(w.canvas)
    for disabled in ("다른 폴더로 복사", "다른 폴더로 이동", "이름 변경…", "휴지통으로 삭제",
                     "탐색기에서 보기", "경로 복사", "고르기"):
        assert not _find_action(m_clip, disabled).isEnabled(), f"expected disabled: {disabled}"
    for enabled in ("이미지 복사", "바탕화면 배경으로 설정", "EXIF · 사진 정보", "편집"):
        assert _find_action(m_clip, enabled).isEnabled(), f"expected enabled: {enabled}"
    w.session.dirty = False
    w.close()


def test_copy_to_and_move_to_with_recent_folders(img_folder, tmp_path, monkeypatch):
    from picswift import fileops

    w = _open_win(img_folder, monkeypatch)
    fileops.clear_dest_dirs(w.settings)
    dest1 = tmp_path / "분류1"
    dest2 = tmp_path / "분류2"
    dest1.mkdir()
    dest2.mkdir()

    src0 = w.files[0]
    w.set_rating(5)
    w.set_label("blue")

    # 다른 폴더로 복사
    assert w.copy_file_to(str(dest1)) is True
    copied = dest1 / os.path.basename(src0)
    assert copied.is_file() and os.path.isfile(src0)
    assert w.marks.get(str(copied)) == ratings.Mark(5, "blue")
    assert len(w.files) == 3

    # 최근 폴더가 우클릭 하위 메뉴에 표시되는지 확인
    m = w.build_canvas_menu(w.canvas)
    copy_sub = _find_action(m, "다른 폴더로 복사").menu()
    sub_texts = _menu_texts(copy_sub)
    assert any("분류1" in t for t in sub_texts)

    # dirty 상태에서 이동 취소 시 파일 유지
    w.a_rot_r.trigger()
    assert w.session.dirty
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Cancel))
    assert w.move_file_to(str(dest2)) is False
    assert os.path.isfile(src0) and not (dest2 / os.path.basename(src0)).exists()

    # dirty 해제 후 이동 성공 → 원본 제거, 마크 이관, 다음 사진 로드
    w.session.dirty = False
    assert w.move_file_to(str(dest2)) is True
    moved = dest2 / os.path.basename(src0)
    assert moved.is_file() and not os.path.exists(src0)
    assert w.marks.get(str(moved)) == ratings.Mark(5, "blue")
    assert w.marks.get(src0).empty()
    assert len(w.files) == 2 and w.filmstrip.count() == 2
    assert _wait_for(lambda: w.session is not None and w.session.path == w.files[0])

    # 폴더에 마지막 1장만 남은 경우 이동하면 빈 화면 전환
    solo_dir = tmp_path / "혼자폴더"
    solo_dir.mkdir()
    Image.new("RGB", (30, 30), "red").save(solo_dir / "only.png")
    w.open_path(str(solo_dir))
    assert _wait_for(lambda: w.session is not None and len(w.files) == 1)
    assert w.move_file_to(str(dest2)) is True
    assert w.files == [] and w.session is None
    w.close()


def test_rename_current_preserves_dirty_marks_and_sort(img_folder, monkeypatch):
    w = _open_win(img_folder, monkeypatch)
    assert os.path.basename(w.files[0]) == "img1.png"
    old_path = w.files[0]
    w.set_rating(3)
    w.set_label("red")
    w.a_rot_r.trigger()
    assert w.session.dirty and w.session.can_undo()

    # 충돌 이름 거부
    warns = []
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warns.append(a) or QMessageBox.Ok))
    assert w.rename_current("img2.png") is False
    assert warns and os.path.isfile(old_path)

    # 유효한 이름 변경 (확장자 생략 → .png 유지, 자연 정렬로 마지막으로 이동, dirty/undo/mark 유지)
    assert w.rename_current("img99") is True
    new_path = str(img_folder / "img99.png")
    assert not os.path.exists(old_path) and os.path.isfile(new_path)
    assert w.session.path == new_path
    assert w.session.dirty and w.session.can_undo()
    assert w.marks.get(new_path) == ratings.Mark(3, "red")
    assert w.marks.get(old_path).empty()
    assert [os.path.basename(p) for p in w.files] == ["img2.png", "img10.jpg", "img99.png"]
    assert w.index == 2 and "img99.png" in w.windowTitle()
    w.session.dirty = False
    w.close()


def test_set_wallpaper_action_flushes_texts_and_calls_api(img_folder, monkeypatch):
    from picswift import wallpaper

    w = _open_win(img_folder, monkeypatch)
    w.toggle_tool("text")
    w.canvas.text_items.append({
        "pos": QPointF(5, 5), "text": "배경", "color": QColor("#ffffff"), "size": 20, "box": True,
    })
    calls = []
    monkeypatch.setattr(wallpaper, "apply_wallpaper",
                        lambda img, style="fill", **kw: (calls.append((img.size().toTuple(), style)) or True, "ok.png"))
    assert w.set_wallpaper("fit") is True
    assert not w.canvas.text_items
    assert len(calls) == 1 and calls[0][1] == "fit"

    # 실패 시 경고
    warns = []
    monkeypatch.setattr(wallpaper, "apply_wallpaper", lambda *a, **kw: (False, "권한 오류"))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warns.append(a) or QMessageBox.Ok))
    assert w.set_wallpaper("center") is False
    assert warns
    w.session.dirty = False
    w.close()


def test_show_exif_info_normal_and_fullscreen(img_folder, monkeypatch):
    from picswift import infopanel

    w = _open_win(img_folder, monkeypatch)
    w.show()
    # 일반 화면: 오른쪽 정보 패널 열기
    if w.a_info.isChecked():
        w.a_info.trigger()
    assert not w.info_panel.isVisible()
    w.show_exif_info()
    assert w.a_info.isChecked() and w.info_panel.isVisible()

    # 전체 화면: ExifDialog 팝업 호출
    opened = []
    monkeypatch.setattr(w, "isFullScreen", lambda: True)
    monkeypatch.setattr(infopanel.ExifDialog, "exec", lambda self: opened.append(self.label.text()) or 0)
    w.show_exif_info()
    assert len(opened) == 1 and "img1.png" in opened[0]
    w.close()


# ---------------------------------------------------------------- Review Fix Pass Tests
def test_case_only_rename_preserves_mark(img_folder, monkeypatch):
    """Critical #1: Windows 대소문자만 변경해도 별점·라벨이 유지되어야 한다."""
    w = _open_win(img_folder, monkeypatch)
    w.set_rating(4)
    w.set_label("purple")
    assert w.rename_current("IMG1.png") is True
    assert w.marks.get(w.session.path) == ratings.Mark(4, "purple")
    w.close()


def test_move_cancel_or_same_folder_preserves_dirty_and_texts(img_folder, monkeypatch):
    """Important #2: 폴더 선택 취소/같은 폴더 선택 시 dirty·글상자가 날아가면 안 된다."""
    from PySide6.QtWidgets import QFileDialog

    w = _open_win(img_folder, monkeypatch)
    w.a_rot_r.trigger()
    w.toggle_tool("text")
    w.canvas.text_items.append({
        "pos": QPointF(5, 5), "text": "유지", "color": QColor("#ffffff"), "size": 20, "box": True,
    })
    prompts = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: prompts.append(1) or QMessageBox.Discard))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Ok))

    # 폴더 선택 취소 → 저장 묻지 않고 dirty/글상자 그대로 유지
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
    assert w.move_file_to() is False
    assert not prompts and w.session.dirty and len(w.canvas.text_items) == 1

    # 같은 폴더 지정 → 저장 묻지 않고 dirty/글상자 그대로 유지
    assert w.move_file_to(str(img_folder)) is False
    assert not prompts and w.session.dirty and len(w.canvas.text_items) == 1
    w.canvas.take_texts()
    w.session.dirty = False
    w.close()


def test_validate_rename_rejects_multi_dot_reserved_and_non_image_ext(tmp_path):
    """Important #3 & #4: 다중 점 예약어(CON.foo.jpg) 및 비이미지 확장자(.txt) 거부."""
    from picswift import fileops

    src = tmp_path / "photo.jpg"
    src.write_bytes(b"x")
    for bad in ("CON.foo.jpg", "NUL.a.png", "COM1 .extra.jpg", "photo.txt", "photo.exe"):
        dst, err = fileops.validate_rename(str(src), bad)
        assert dst is None and err, f"should reject {bad!r}"


def test_rename_and_move_stop_animated_movie_first(tmp_path, monkeypatch):
    """Important #5: 애니메이션 GIF 이름변경/이동 전 QMovie 를 멈춰 파일 잠금을 해제한다."""
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.Ok))
    d = tmp_path / "gifdir"
    d.mkdir()
    dst_dir = tmp_path / "dest"
    dst_dir.mkdir()
    gif = d / "anim.gif"
    f1 = Image.new("RGB", (30, 30), "red")
    f2 = Image.new("RGB", (30, 30), "blue")
    f1.save(gif, save_all=True, append_images=[f2], duration=100, loop=0)

    w = _open_win(d, monkeypatch)
    assert w.canvas.is_animated()
    assert w.rename_current("anim2.gif") is True
    assert os.path.isfile(d / "anim2.gif") and w.canvas.is_animated()

    assert w.move_file_to(str(dst_dir)) is True
    assert os.path.isfile(dst_dir / "anim2.gif") and not os.path.exists(d / "anim2.gif")
    w.close()


def test_context_menu_delete_deletes_file_even_when_text_box_selected(img_folder, monkeypatch):
    """Important #6: 글상자가 선택된 상태에서도 메뉴의 '휴지통으로 삭제'는 파일을 삭제한다."""
    from PySide6.QtCore import QFile

    w = _open_win(img_folder, monkeypatch)
    w.resize(800, 600)
    w.show()
    w.canvas.fit()
    w.toggle_tool("text")
    w.canvas.text_items.append({
        "pos": QPointF(10, 10), "text": "메모", "color": QColor("#ff3b30"), "size": 24, "box": True,
    })
    w.canvas.text_sel = 0
    box_pos = w.canvas.to_widget(QPointF(20, 20)).toPoint()
    menu = w.build_canvas_menu(w.canvas, box_pos)
    del_act = _find_action(menu, "휴지통으로 삭제")
    assert del_act is not None

    trashed = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QFile, "moveToTrash", staticmethod(lambda p: trashed.append(p) or (True, p)))
    del_act.trigger()
    assert len(trashed) == 1 and os.path.basename(trashed[0]) == "img1.png"
    w.close()


def test_rename_updates_pinned_compare_path(img_folder, monkeypatch):
    """Important #7: 두 사진 비교 모드에서 고정된 사진을 이름 변경하면 _pin 경로도 동기화된다."""
    w = _open_win(img_folder, monkeypatch)
    w.toggle_compare("pin")
    assert w._pin and os.path.basename(w._pin[0]) == "img1.png"
    assert w.rename_current("pinned_renamed") is True
    assert w._pin[0] == str(img_folder / "pinned_renamed.png")
    assert "pinned_renamed.png" in w.compare_canvas.caption
    w.close()






# ---------------------------------------------------------------- 잠깐 잠긴 파일
@pytest.mark.skipif(os.name != "nt", reason="열려 있는 파일을 막는 것은 Windows 뿐")
def test_save_rename_move_wait_for_briefly_locked_file(img_folder, tmp_path, monkeypatch):
    """백신·썸네일 읽기처럼 다른 곳에서 잠깐 열고 있는 파일도 저장·이름 변경·이동이 된다."""
    import threading
    import time
    from picswift import fileops

    warns = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: warns.append(a[2])))

    def hold(path, seconds=0.3):
        f = open(path, "rb")
        threading.Thread(target=lambda: (time.sleep(seconds), f.close())).start()

    w = _open_win(img_folder, monkeypatch)
    w.a_rot_r.trigger()
    hold(w.session.path)
    assert w.save(), warns
    hold(w.session.path)
    assert w.rename_current("locked"), warns
    sub = tmp_path / "옮길 곳"
    sub.mkdir()
    hold(w.session.path)
    assert w.move_file_to(str(sub)), warns
    assert os.listdir(sub) == ["locked.png"] and not (img_folder / "locked.png").exists()
    w.close()

    # 계속 잠겨 있으면 실패를 알리고, 대상 폴더에 사본을 남기지 않는다
    src = img_folder / "img2.png"
    with open(src, "rb"):
        out, err = fileops.copy_or_move_file(str(src), str(sub), move=True)
    assert out is None and err and src.is_file() and os.listdir(sub) == ["locked.png"]


# ---------------------------------------------------------------- v1.4 사진첩과 함께
def _library_win(folder, tmp_path, monkeypatch):
    from picswift.window import MainWindow
    monkeypatch.setenv("PICSWIFT_DATA_DIR", str(tmp_path / "libdata"))
    w = MainWindow()
    w.library.add_root(str(folder))
    assert _wait_for(lambda: len(w.library.photos()) == 3 and not w.library.is_scanning())
    return w


def test_rename_and_move_keep_library_location_and_order(img_folder, tmp_path, monkeypatch):
    """사진첩에서 연 사진: 색인·직접 지정한 위치가 새 경로로 따라가고 목록 순서는 그대로."""
    w = _library_win(img_folder, tmp_path, monkeypatch)
    paths = [str(img_folder / n) for n in ("img10.jpg", "img1.png", "img2.png")]      # 이름순이 아닌 목록
    w.library.set_location([paths[0]], (33.46, 126.31))
    w.open_collection(paths, 0)
    assert _wait_for(lambda: w.session is not None and w.session.path == paths[0])

    assert w.rename_current("zz") is True
    new = str(img_folder / "zz.jpg")
    assert w.files == [new, paths[1], paths[2]] and w.index == 0
    assert w.library.get(paths[0]) is None
    assert w.library.get(new).manual and round(w.library.get(new).lat, 2) == 33.46

    assert w.rename_current("ZZ.jpg") is True                     # 대소문자만 변경해도 색인에서 사라지지 않음
    new = str(img_folder / "ZZ.jpg")
    assert w.library.get(new).manual and len(w.library.photos()) == 3

    sub = img_folder / "하위"
    sub.mkdir()
    assert w.move_file_to(str(sub)) is True
    p = w.library.get(str(sub / "ZZ.jpg"))
    assert p.manual and w.library.get(new) is None and w.files == paths[1:]
    assert _wait_for(lambda: w.session is not None)
    assert w.copy_file_to(str(sub)) is True
    assert w.library.get(str(sub / "img1.png")) is not None
    w.close()


def test_rename_keeps_location_when_library_not_opened(img_folder, tmp_path, monkeypatch):
    """탐색기에서 사진만 열어 이름을 바꿔도 지난번에 지정한 위치를 잃지 않는다."""
    w = _library_win(img_folder, tmp_path, monkeypatch)
    w.library.set_location([str(img_folder / "img1.png")], (33.46, 126.31))
    w.close()
    w = _open_win(img_folder, monkeypatch)
    assert w._library is None and w.rename_current("jeju") is True
    assert w.library.get(str(img_folder / "jeju.png")).manual
    w.close()


def test_file_actions_follow_page_and_shortcuts_are_unique(img_folder, tmp_path, monkeypatch):
    w = _library_win(img_folder, tmp_path, monkeypatch)
    w.open_path(str(img_folder))
    assert _wait_for(lambda: w.session is not None)
    acts = (w.a_rename, w.a_copy_to, w.a_move_to, w.a_exif_info)
    assert all(a.isEnabled() for a in acts)
    w.show_page("library")                                        # 보이지 않는 사진을 바꾸지 않게
    assert not any(a.isEnabled() for a in acts)
    keys = [k.toString() for a in w.actions() for k in a.shortcuts()]
    assert len(keys) == len(set(keys)), sorted(k for k in keys if keys.count(k) > 1)
    w.close()


def test_move_to_other_drive_copies_then_removes(tmp_path, monkeypatch):
    import errno
    from picswift import fileops

    def other_drive(*_a):
        raise OSError(errno.EXDEV, "different drive")

    monkeypatch.setattr(fileops.os, "rename", other_drive)
    src, dst = tmp_path / "a.png", tmp_path / "usb"
    dst.mkdir()
    src.write_bytes(b"data")
    out, err = fileops.copy_or_move_file(str(src), str(dst), move=True)
    assert err == "" and open(out, "rb").read() == b"data" and not src.exists()

    # 원본을 지울 수 없으면 실패로 알리고 사본도 남기지 않는다
    src.write_bytes(b"data2")
    monkeypatch.setattr(fileops.os, "remove", lambda p, _r=os.remove: other_drive() if p == str(src) else _r(p))
    out, err = fileops.copy_or_move_file(str(src), str(dst), move=True)
    assert out is None and err and src.exists() and os.listdir(dst) == ["a.png"]
