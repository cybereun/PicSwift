"""지도 화면(장소 목록 + 지도 + 그곳 사진)과 위치 지정 대화상자 (v1.4)."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSplitter, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from . import geo, theme
from .i18n import tr
from .library import Library, city_key, city_name, in_group
from .librarypage import add_places, page_style
from .mapview import MapWidget
from .photogrid import PhotoGrid
from .thumbs import Thumbs

ROLE = Qt.UserRole


def allow_online(settings, parent) -> bool:
    """상세 지도는 보고 있는 지역을 OpenStreetMap 서버에 알리게 되므로 처음 한 번 묻는다."""
    if str(settings.value("map/consent", "false")).lower() == "true":
        return True
    ok = QMessageBox.question(
        parent, "PicSwift", tr("상세 지도는 인터넷에서 지도 그림을 받아 옵니다.\n"
                               "사진은 보내지 않지만, 보고 있는 지역이 어디인지는 OpenStreetMap 서버가 알 수 있습니다.\n\n"
                               "상세 지도를 켤까요?"),
        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes
    if ok:
        settings.setValue("map/consent", "true")
    return ok


class MapControls(QFrame):
    """지도 위에 떠 있는 확대·축소·상세 지도."""

    def __init__(self, view: MapWidget, settings, on_all=None):
        super().__init__(view)
        self.view, self.settings = view, settings
        self.setObjectName("mapctl")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 8, 4)
        for text, tip, slot in (("＋", tr("확대"), lambda: view.zoom_by(1)), ("－", tr("축소"), lambda: view.zoom_by(-1)),
                                ("⤢", tr("모든 사진이 보이게"), on_all)):
            if slot is None:
                continue
            b = QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, s=slot: s())
            lay.addWidget(b)
        self.detail = QToolButton()
        self.detail.setText(tr("🌐 상세 지도 (인터넷)"))
        self.detail.setCheckable(True)
        self.detail.setToolTip(tr("켜면 OpenStreetMap 에서 도로·건물까지 나오는 지도를 받아 옵니다"))
        self.detail.setChecked(str(settings.value("map/online", "false")).lower() == "true")
        view.set_online(self.detail.isChecked())
        self.detail.toggled.connect(self._toggle)
        lay.addWidget(self.detail)
        self.move(10, 10)
        self.apply_theme()

    def _toggle(self, on: bool) -> None:
        if on and not allow_online(self.settings, self):
            self.detail.blockSignals(True)
            self.detail.setChecked(False)
            self.detail.blockSignals(False)
            return
        self.settings.setValue("map/online", "true" if on else "false")
        self.view.set_online(on)

    def apply_theme(self) -> None:
        c = theme.colors()
        self.setStyleSheet(f"#mapctl{{background:{c['window']};border:1px solid {c['strip_border']};border-radius:8px;}}"
                           f"QToolButton:checked{{background:{c['highlight']};color:#ffffff;}}")
        self.adjustSize()


class MapPage(QWidget):
    openRequested = Signal(list, int)
    showInLibrary = Signal(str, object, str)     # 묶음 종류, 값, 제목

    def __init__(self, library: Library, thumbs: Thumbs, settings, parent=None):
        super().__init__(parent)
        self.library = library
        self._group: tuple = ("", None, "")
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setColumnCount(2)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, self.tree.header().ResizeMode.ResizeToContents)
        self.tree.setFrameShape(QFrame.NoFrame)
        self.tree.itemClicked.connect(lambda it, _c: self._on_place(*it.data(0, ROLE)))
        self.find_box = QLineEdit()
        self.find_box.setPlaceholderText(tr("🔍  장소 찾기"))
        self.find_box.setClearButtonEnabled(True)
        self.find_box.textChanged.connect(self._filter_tree)
        self.count = QLabel()
        self.count.setObjectName("muted")
        self.count.setWordWrap(True)
        self.nowhere_btn = QPushButton()
        self.nowhere_btn.setToolTip(tr("사진첩에서 골라 [위치 지정]으로 장소를 넣을 수 있습니다"))
        self.nowhere_btn.clicked.connect(lambda: self.showInLibrary.emit("nowhere", None, ""))
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(8, 10, 0, 8)
        sl.addWidget(self.find_box)
        sl.addWidget(self.tree, 1)
        sl.addWidget(self.count)
        sl.addWidget(self.nowhere_btn)

        self.view = MapWidget(thumbs)
        self.view.clusterClicked.connect(self._on_cluster)
        self.view.backgroundClicked.connect(self.close_strip)
        self.controls = MapControls(self.view, settings, lambda: self.view.fit(self._located()))

        # 고른 곳의 사진
        self.strip = QWidget()
        head = QHBoxLayout()
        head.setContentsMargins(14, 8, 10, 0)
        self.strip_title = QLabel()
        self.strip_title.setObjectName("title")
        to_lib = QPushButton(tr("사진첩에서 보기"))
        to_lib.clicked.connect(lambda: self.showInLibrary.emit(*self._group))
        close = QToolButton()
        close.setText("✕")
        close.clicked.connect(self.close_strip)
        head.addWidget(self.strip_title)
        head.addStretch(1)
        head.addWidget(to_lib)
        head.addWidget(close)
        self.grid = PhotoGrid(thumbs)
        self.grid.set_cell(120)
        self.grid.opened.connect(lambda i: self.openRequested.emit([p.path for p in self.grid.photos], i))
        st = QVBoxLayout(self.strip)
        st.setContentsMargins(0, 0, 0, 0)
        st.addLayout(head)
        st.addWidget(self.grid, 1)
        self.vsplit = QSplitter(Qt.Vertical)
        self.vsplit.addWidget(self.view)
        self.vsplit.addWidget(self.strip)
        self.vsplit.setStretchFactor(0, 3)
        self.vsplit.setStretchFactor(1, 1)
        self.vsplit.setSizes([560, 240])
        self.strip.hide()
        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(side)
        self.split.addWidget(self.vsplit)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([250, 950])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.split)
        self._dirty, self._fitted = True, False
        library.changed.connect(self._on_changed)
        self.apply_theme()

    def _located(self) -> list:
        return [p for p in self.library.photos() if p.located]

    def _on_changed(self) -> None:
        self._dirty = True
        if self.isVisible() and not self.library.is_scanning():
            self.refresh()

    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._dirty:
            self.refresh()

    def refresh(self) -> None:
        self._dirty = False
        photos = self.library.photos()
        located = [p for p in photos if p.located]
        self.view.set_photos(located)
        self.tree.clear()

        def add(parent, name: str, n: int, key: tuple) -> QTreeWidgetItem:
            it = QTreeWidgetItem([name, f"{n:,}"])
            it.setData(0, ROLE, key)
            it.setToolTip(0, name)
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            it.setForeground(1, theme.qcolor("muted"))
            parent.addChild(it)
            return it

        add_places(add, self.tree.invisibleRootItem(), located)
        self.tree.expandAll()
        self._filter_tree(self.find_box.text())
        self.count.setText(tr("위치 있는 사진 {n}장 / 전체 {total}장").format(n=f"{len(located):,}", total=f"{len(photos):,}")
                           if photos else tr("사진첩에 폴더를 추가하면 찍은 장소가 지도에 표시됩니다"))
        rest = len(photos) - len(located)
        self.nowhere_btn.setText(tr("위치 없는 사진 {n}장 보기").format(n=f"{rest:,}"))
        self.nowhere_btn.setVisible(rest > 0)
        if located and not self._fitted:
            self._fitted = True
            self.view.fit(located)

    def _filter_tree(self, text: str) -> None:
        words = text.casefold().split()

        def visit(it: QTreeWidgetItem, above: str) -> bool:
            hay = above + " " + it.text(0).casefold()
            below = [visit(it.child(i), hay) for i in range(it.childCount())]
            show = all(w in hay for w in words) or any(below)
            it.setHidden(not show)
            return show

        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i), "")

    def _on_place(self, kind: str, value) -> None:
        photos = [p for p in self._located() if in_group(p, kind, value)]
        name = {"country": geo.country_name, "admin": geo.admin_name, "city": city_name}[kind](value)
        self._show(photos, name, (kind, value, name))
        self.view.fit(photos)

    def _on_cluster(self, photos: list) -> None:
        names = {city_name(city_key(p)) for p in photos if p.place.country}
        name = next(iter(names)) if len(names) == 1 else tr("{n}개 지역").format(n=len(names)) if names else tr("고른 사진")
        self._show(photos, name, ("paths", frozenset(p.path for p in photos), name))

    def show_photo(self, path: str) -> None:
        """사진 한 장의 위치로 이동."""
        p = self.library.get(path)
        if p is None or not p.located:
            return
        if self._dirty:
            self.refresh()
        self._fitted = True
        self.view._pending_fit = None
        self.view.look_at(p.lat, p.lon, 12)
        self._show([p], p.place.label(), ("paths", frozenset([p.path]), p.place.label()))

    def _show(self, photos: list, name: str, group: tuple) -> None:
        photos = sorted(photos, key=lambda p: p.taken, reverse=True)
        self._group = group
        self.strip_title.setText(f"{name}  ·  " + tr("{n}장").format(n=f"{len(photos):,}"))
        self.grid.set_photos(photos, [("", 0, len(photos))], {})
        self.view.active = {p.path for p in photos}
        self.strip.show()
        self.view.update()

    def close_strip(self) -> None:
        self.strip.hide()
        self.view.active = set()
        self.view.update()

    def apply_theme(self) -> None:
        self.setStyleSheet(page_style(theme.colors()))
        self.controls.apply_theme()
        self._dirty = True
        if self.isVisible():
            self.refresh()


# ---------------------------------------------------------------- 위치 지정
class LocationDialog(QDialog):
    """이름으로 찾거나 지도를 눌러 사진의 위치를 정한다. 원본 파일은 바꾸지 않는다."""

    def __init__(self, photos: list, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("위치 지정"))
        self.resize(900, 600)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("🔍  장소 이름 (예: 애월, 해운대, 파리)"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.results = QListWidget()
        self.results.setFrameShape(QFrame.NoFrame)
        self.results.itemClicked.connect(self._on_result)
        self.view = MapWidget(None, pick=True)
        self.view.setMinimumSize(QSize(420, 360))
        self.view.picked.connect(lambda lat, lon: self._update())
        self.controls = MapControls(self.view, settings)
        self.where = QLabel()
        self.where.setObjectName("title")
        note = QLabel(tr("위치는 PicSwift 사진첩에만 저장되고 원본 사진 파일은 바뀌지 않습니다."))
        note.setObjectName("muted")
        self.bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.bb.button(QDialogButtonBox.Ok).setText(tr("{n}장에 적용").format(n=len(photos)))
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        left = QVBoxLayout()
        left.addWidget(self.search)
        left.addWidget(self.results, 1)
        body = QHBoxLayout()
        body.addLayout(left, 2)
        body.addWidget(self.view, 5)
        foot = QHBoxLayout()
        foot.addWidget(note, 1)
        foot.addWidget(self.bb)
        lay = QVBoxLayout(self)
        lay.addLayout(body, 1)
        lay.addWidget(self.where)
        lay.addLayout(foot)
        self.setStyleSheet(page_style(theme.colors()))
        located = next((p for p in photos if p.located), None)
        if located is not None:
            self.view.set_pin(located.lat, located.lon, 11)
        self._update()

    def spot(self) -> tuple[float, float] | None:
        return self.view.pin

    def _on_search(self, text: str) -> None:
        self.results.clear()
        for s in geo.search(text):
            it = QListWidgetItem(s.place.label())
            it.setData(ROLE, (s.lat, s.lon, 12 if s.place.district else 10 if s.place.city else 8))
            self.results.addItem(it)
        if self.results.count():
            self._on_result(self.results.item(0))

    def _on_result(self, it: QListWidgetItem) -> None:
        self.view.set_pin(*it.data(ROLE))
        self._update()

    def _update(self) -> None:
        pin = self.view.pin
        self.bb.button(QDialogButtonBox.Ok).setEnabled(pin is not None)
        if pin is None:
            self.where.setText(tr("지도를 눌러 위치를 정하세요"))
            return
        name = geo.lookup(*pin).label() or tr("이름 없는 곳")
        self.where.setText(f"📍 {name}   ({pin[0]:.5f}, {pin[1]:.5f})")
