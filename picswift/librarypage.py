"""사진첩 화면: 왼쪽 묶음(폴더·날짜·장소·카메라) + 검색 + 사진 격자 + 고른 사진 작업 막대 (v1.4)."""
from __future__ import annotations

import os
import time
from collections import Counter

from PySide6.QtCore import QPoint, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSlider, QSplitter,
                               QStackedWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import geo, ratings, theme
from .i18n import N_, tr
from .library import Library, Photo, Query, city_key, city_name, find
from .photogrid import MAX_CELL, MIN_CELL, PhotoGrid
from .thumbs import Thumbs

RECENT_DAYS = 30
FEW = 4                      # 하루에 이보다 적게 찍었으면 이웃한 날과 합쳐 보여 준다
WEEKDAYS = [N_("월"), N_("화"), N_("수"), N_("목"), N_("금"), N_("토"), N_("일")]
ROLE = Qt.UserRole


def month_title(ym: str) -> str:
    return tr("{y}년 {m}월").format(y=ym[:4], m=int(ym[5:7]))


def day_title(day: str) -> str:
    wd = time.strptime(day, "%Y-%m-%d").tm_wday
    return tr("{y}년 {m}월 {d}일").format(y=day[:4], m=int(day[5:7]), d=int(day[8:10])) + f" ({tr(WEEKDAYS[wd])})"


def group_photos(photos: list[Photo], order: str) -> list[tuple[str, int, int]]:
    """날짜순이면 날짜별로 묶는다. 몇 장 안 찍은 날이 이어지면 같은 달 안에서 합쳐 빈칸을 줄인다."""
    if order == "name" or not photos:
        return [("", 0, len(photos))]
    days: list[list[int]] = []                                # [첫 번호, 장수]
    for i, p in enumerate(photos):
        if days and photos[days[-1][0]].taken[:10] == p.taken[:10]:
            days[-1][1] += 1
        else:
            days.append([i, 1])
    merged: list[tuple[int, int, bool]] = []
    for start, n in days:
        small = n < FEW
        if merged and small and merged[-1][2] and photos[merged[-1][0]].taken[:7] == photos[start].taken[:7]:
            merged[-1] = (merged[-1][0], merged[-1][1] + n, True)
        else:
            merged.append((start, n, small))
    groups = []
    for start, n, _small in merged:
        a, b = sorted((photos[start].taken[:10], photos[start + n - 1].taken[:10]))
        title = day_title(a) if a == b else month_title(a) + "  " + tr("{a}일 – {b}일").format(a=int(a[8:]), b=int(b[8:]))
        spots = Counter(city_key(p) for p in photos[start:start + n] if p.place.country)
        if spots:                                             # 그날 가장 많이 찍은 곳
            title += "  ·  " + city_name(spots.most_common(1)[0][0])
        groups.append((title, start, n))
    return groups


class LibraryPage(QWidget):
    openRequested = Signal(list, int)        # 경로 목록, 시작 번호
    actionRequested = Signal(str)            # 고른 사진에 할 일 (창이 처리)
    addFolderRequested = Signal()
    selectionChanged = Signal()

    def __init__(self, library: Library, thumbs: Thumbs, marks: ratings.MarkStore, settings, parent=None):
        super().__init__(parent)
        self.library, self.marks, self.settings = library, marks, settings
        self.query = Query(order=str(settings.value("library/order", "new")))
        self._title = tr("모든 사진")

        # ---- 왼쪽: 묶음
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setColumnCount(2)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, self.tree.header().ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, self.tree.header().ResizeMode.ResizeToContents)
        self.tree.setFrameShape(QFrame.NoFrame)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.currentItemChanged.connect(lambda it, _old: self._on_tree(it))
        self.add_btn = QPushButton(tr("＋ 사진 폴더 추가"))
        self.add_btn.clicked.connect(lambda: self.addFolderRequested.emit())
        self.scan_label = QLabel()
        self.scan_label.setObjectName("muted")
        self.scan_label.setWordWrap(True)
        self.rescan_btn = QToolButton()
        self.rescan_btn.setText("⟳")
        self.rescan_btn.setToolTip(tr("폴더 다시 훑기"))
        self.rescan_btn.clicked.connect(self.library.scan)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(8, 8, 0, 8)
        sl.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        foot.addWidget(self.scan_label, 1)
        foot.addWidget(self.rescan_btn)
        sl.addLayout(foot)
        sl.addWidget(self.add_btn)

        # ---- 위: 제목 · 검색 · 거르기 · 정렬 · 크기
        self.title = QLabel()
        self.title.setObjectName("title")
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("🔍  이름·장소·날짜·카메라로 찾기   예: 제주 2025년 5월"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(180)
        self.search.setMaximumWidth(460)
        self._search_timer = QTimer(self, singleShot=True, interval=180)
        self._search_timer.timeout.connect(self._on_search)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.search.returnPressed.connect(self._search_enter)
        self.rating_box = QComboBox()
        for flt in ratings.FILTERS:
            self.rating_box.addItem(tr("별점·라벨 모두") if flt == "all" else ratings.filter_name(flt), flt)
        self.rating_box.setToolTip(tr("필터: 별점·라벨로 보이는 사진 거르기"))
        self.rating_box.currentIndexChanged.connect(self._on_controls)
        self.order_box = QComboBox()
        for key, name in (("new", N_("최신순")), ("old", N_("오래된순")), ("name", N_("이름순"))):
            self.order_box.addItem(tr(name), key)
        self.order_box.setCurrentIndex(max(0, self.order_box.findData(self.query.order)))
        self.order_box.currentIndexChanged.connect(self._on_controls)
        self.size = QSlider(Qt.Horizontal, minimum=MIN_CELL, maximum=MAX_CELL)
        self.size.setFixedWidth(110)
        self.size.setToolTip(tr("사진 크기 (Ctrl+휠)"))
        top = QHBoxLayout()
        top.setContentsMargins(14, 10, 14, 6)
        top.setSpacing(8)
        top.addWidget(self.title)
        top.addStretch(1)
        top.addWidget(self.search, 3)
        for w in (self.rating_box, self.order_box, self.size):
            top.addWidget(w)

        # ---- 가운데: 격자 / 처음 안내
        self.grid = PhotoGrid(thumbs)
        self.grid.show_names = self.query.order == "name"
        self.grid.set_cell(int(settings.value("library/cell", 170)))
        self.size.setValue(self.grid.cell)
        self.size.valueChanged.connect(self._on_size)
        self.grid.cellSizeChanged.connect(self.size.setValue)
        self.grid.opened.connect(self._open)
        self.grid.selectionChanged.connect(self._on_selection)
        self.grid.menuRequested.connect(self._menu)
        self.welcome = self._build_welcome()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.welcome)

        # ---- 아래: 고른 사진 작업 막대
        self.bar = QFrame()
        self.bar.setObjectName("selbar")
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(14, 6, 14, 6)
        self.sel_label = QLabel()
        bl.addWidget(self.sel_label)
        bl.addStretch(1)
        self.bar_buttons: dict[str, QPushButton] = {}
        for key, text, tip in self.actions():
            if key in ("edit", "location", "collage", "batch", "copy", "delete"):
                b = QPushButton(text)
                b.setToolTip(tip)
                b.setFocusPolicy(Qt.NoFocus)
                b.clicked.connect(lambda _=False, k=key: self.actionRequested.emit(k))
                bl.addWidget(b)
                self.bar_buttons[key] = b
        clear = QToolButton()
        clear.setText("✕")
        clear.setToolTip(tr("선택 해제 (Esc)"))
        clear.setFocusPolicy(Qt.NoFocus)
        clear.clicked.connect(self.grid.clear_selection)
        bl.addWidget(clear)
        self.bar.hide()

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addLayout(top)
        rl.addWidget(self.stack, 1)
        rl.addWidget(self.bar)
        self.split = QSplitter(Qt.Horizontal)
        self.split.addWidget(side)
        self.split.addWidget(right)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([250, 950])
        self.split.setChildrenCollapsible(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.split)

        self._refresh_timer = QTimer(self, singleShot=True, interval=250)     # 훑는 동안 너무 자주 다시 그리지 않게
        self._refresh_timer.timeout.connect(self.refresh)
        library.changed.connect(self._on_library_changed)
        library.scanning.connect(self._on_scanning)
        self._dirty = True
        self.apply_theme()
        self._on_scanning(library.is_scanning(), 0)

    @staticmethod
    def actions() -> list[tuple[str, str, str]]:
        return [("edit", tr("✎ 편집"), tr("보기·편집 화면에서 열기 (Enter)")),
                ("location", tr("📍 위치 지정"), tr("GPS 가 없는 사진에 찍은 장소를 넣습니다")),
                ("map", tr("🌏 지도에서 보기"), ""),
                ("collage", tr("▦ 콜라주"), tr("여러 장을 한 장으로 이어 붙이기 (2–12장)")),
                ("batch", tr("⚙ 일괄 처리"), tr("여러 장 크기 조정·형식 변환·회전")),
                ("copy", tr("⧉ 복사…"), tr("고른 사진을 다른 폴더로 복사")),
                ("move", tr("➜ 이동…"), tr("고른 사진을 다른 폴더로 이동")),
                ("reveal", tr("탐색기에서 보기"), ""),
                ("delete", tr("삭제"), tr("휴지통으로 삭제 (Del)"))]

    # ------------------------------------------------------------ 처음 안내
    def _build_welcome(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addStretch(2)
        head = QLabel(tr("사진이 있는 폴더를 추가하세요"))
        head.setObjectName("title")
        text = QLabel(tr("한 번 추가하면 날짜·장소·카메라별로 자동 정리됩니다.\n"
                         "원본 사진은 옮기거나 바꾸지 않고, 사진과 위치 정보는 이 PC 안에만 저장됩니다."))
        text.setObjectName("muted")
        for x in (head, text):
            x.setAlignment(Qt.AlignCenter)
            lay.addWidget(x)
        lay.addSpacing(14)
        row = QHBoxLayout()
        row.addStretch(1)
        loc = QStandardPaths
        self.quick: list[QPushButton] = []
        for name, where in ((N_("📷 내 사진"), loc.PicturesLocation), (N_("💻 바탕 화면"), loc.DesktopLocation),
                            (N_("⬇ 다운로드"), loc.DownloadLocation)):
            path = loc.writableLocation(where)
            if path and os.path.isdir(path):
                b = QPushButton(tr(name))
                b.setToolTip(os.path.normpath(path))
                b.clicked.connect(lambda _=False, p=path: self.library.add_root(p))
                row.addWidget(b)
                self.quick.append(b)
        other = QPushButton(tr("📁 다른 폴더…"))
        other.clicked.connect(lambda: self.addFolderRequested.emit())
        row.addWidget(other)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addStretch(3)
        return w

    # ------------------------------------------------------------ 갱신
    def showEvent(self, e) -> None:
        super().showEvent(e)
        if self._dirty:
            self.refresh()

    def _on_library_changed(self) -> None:
        self._dirty = True
        if self.isVisible() and not self._refresh_timer.isActive():
            busy = self.library.is_scanning() and len(self.grid.photos) > 2000    # 처음 많은 사진을 넣는 중엔 드문드문
            self._refresh_timer.start(2500 if busy else 250)

    def _on_scanning(self, on: bool, n: int) -> None:
        self.rescan_btn.setEnabled(not on)
        self.scan_label.setText(tr("사진 찾는 중… {n}장").format(n=n) if on else "")

    def refresh(self) -> None:
        """색인이 바뀐 뒤: 묶음 목록과 격자를 다시 만든다 (선택·스크롤 유지)."""
        self._dirty = False
        self._build_tree()
        self.apply(keep=True)

    def _build_tree(self) -> None:
        photos = self.library.photos()
        opened: set = set()

        def walk(it: QTreeWidgetItem) -> None:
            if it.isExpanded():
                opened.add(it.data(0, ROLE))
            for i in range(it.childCount()):
                walk(it.child(i))

        first = not self.tree.topLevelItemCount()
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))
        self.tree.blockSignals(True)
        self.tree.clear()
        cur = (self.query.kind, self.query.value)

        def add(parent, name: str, n: int | None, key: tuple) -> QTreeWidgetItem:
            it = QTreeWidgetItem([name, "" if n is None else f"{n:,}"])
            it.setData(0, ROLE, key)
            it.setToolTip(0, name)
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            it.setForeground(1, theme.qcolor("muted"))
            parent.addChild(it) if parent is not None else self.tree.addTopLevelItem(it)
            return it

        since = time.strftime("%Y-%m-%d", time.localtime(time.time() - RECENT_DAYS * 86400))
        marks = self.marks.get_many([p.path for p in photos])
        located = sum(p.located for p in photos)
        add(None, tr("모든 사진"), len(photos), ("all", None))
        add(None, tr("★ 별점 준 사진"), sum(m.rating > 0 for m in marks.values()), ("fav", None))
        add(None, tr("🕘 최근 {n}일").format(n=RECENT_DAYS), sum(p.taken >= since for p in photos), ("recent", since))
        add(None, tr("📍 위치 없는 사진"), len(photos) - located, ("nowhere", None))
        heads = []

        # 폴더: 사진이 든 폴더만, 상위 폴더 수는 하위 포함
        head = add(None, tr("폴더"), None, ("head", "folder"))
        heads.append(head)
        counts = Counter(p.folder for p in photos)
        for root in self.library.roots:
            nodes = {os.path.normcase(root): add(head, os.path.basename(root) or root, 0, ("folder", root))}
            nodes[os.path.normcase(root)].setToolTip(0, root)
            totals: Counter = Counter()
            for folder in sorted(counts, key=str.casefold):
                chain, f = [], folder
                while os.path.normcase(f) not in nodes and len(f) > len(root):
                    chain.append(f)
                    f = os.path.dirname(f)
                if os.path.normcase(f) not in nodes:
                    continue                                  # 다른 루트의 폴더
                for sub in reversed(chain):
                    nodes[os.path.normcase(sub)] = add(nodes[os.path.normcase(os.path.dirname(sub))],
                                                       os.path.basename(sub), 0, ("folder", sub))
                f = os.path.normcase(folder)
                while f in nodes:
                    totals[f] += counts[folder]
                    f = os.path.dirname(f) if f != os.path.normcase(root) else ""
            for k, n in totals.items():
                nodes[k].setText(1, f"{n:,}")

        head = add(None, tr("날짜"), None, ("head", "date"))
        heads.append(head)
        years, months = Counter(p.taken[:4] for p in photos), Counter(p.taken[:7] for p in photos)
        for y in sorted(years, reverse=True):
            yi = add(head, tr("{y}년").format(y=y), years[y], ("year", y))
            for m in sorted((m for m in months if m.startswith(y)), reverse=True):
                add(yi, tr("{m}월").format(m=int(m[5:])), months[m], ("month", m))

        head = add(None, tr("장소"), None, ("head", "place"))
        heads.append(head)
        add_places(add, head, photos)

        cams = Counter(p.camera for p in photos if p.camera)
        if cams:
            head = add(None, tr("카메라"), None, ("head", "camera"))
            for name, n in cams.most_common():
                add(head, name, n, ("camera", name))

        def restore(it: QTreeWidgetItem) -> None:
            key = it.data(0, ROLE)
            if key in opened:
                it.setExpanded(True)
            if key == cur:
                self.tree.setCurrentItem(it)
            for i in range(it.childCount()):
                restore(it.child(i))

        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(0, ROLE)[0] == "head":
                f = it.font(0)
                f.setBold(True)
                it.setFont(0, f)
                it.setFlags(Qt.ItemIsEnabled)
            restore(it)
        if first:
            for h in heads:
                h.setExpanded(True)
        self.tree.blockSignals(False)

    def apply(self, keep: bool = False) -> None:
        """현재 조건으로 격자를 채운다."""
        photos = find(self.library.photos(), self.query, self.marks)
        self.grid.show_names = self.query.order == "name"
        self.grid.message = tr("조건에 맞는 사진이 없습니다") if self.library.photos() else \
            (tr("사진을 찾고 있습니다…") if self.library.is_scanning() else tr("이 폴더에는 이미지가 없습니다"))
        self.grid.set_photos(photos, group_photos(photos, self.query.order),
                             self.marks.get_many([p.path for p in photos]), keep=keep)
        self.stack.setCurrentWidget(self.grid if self.library.roots else self.welcome)
        self.title.setText(self._title)
        self.title.setToolTip(self._title)
        self.selectionChanged.emit()

    def summary(self) -> str:
        if not self.library.roots:
            return ""
        n = len(self.grid.photos)
        if self.grid.selected:
            return tr("{total}장 중 {n}장 선택됨").format(total=f"{n:,}", n=f"{len(self.grid.selected):,}")
        return tr("{n}장").format(n=f"{n:,}")

    # ------------------------------------------------------------ 조건 바꾸기
    def _on_tree(self, it: QTreeWidgetItem | None) -> None:
        if it is None or it.data(0, ROLE)[0] == "head":
            return
        kind, value = it.data(0, ROLE)
        self.show_group(kind, value, None, sync_tree=False)

    def show_group(self, kind: str, value, title: str | None = None, sync_tree: bool = True) -> None:
        """묶음 하나를 보여 준다 (왼쪽 목록, 지도, 통계에서 호출)."""
        self.query.kind, self.query.value = kind, value
        self._title = title or self._group_title(kind, value)
        if sync_tree:
            for box, v in ((self.search, ""),):
                box.blockSignals(True)
                box.setText(v)
                box.blockSignals(False)
            self.query.text = ""
            self._select_in_tree(kind, value)
        self.apply()

    def _group_title(self, kind: str, value) -> str:
        if kind == "folder":
            return os.path.basename(value) or value
        if kind == "year":
            return tr("{y}년").format(y=value)
        if kind == "month":
            return month_title(value)
        if kind == "country":
            return geo.country_name(value)
        if kind == "admin":
            return geo.admin_name(value)
        if kind == "city":
            return city_name(value)
        if kind == "camera":
            return value
        return {"fav": tr("별점 준 사진"), "recent": tr("최근 {n}일").format(n=RECENT_DAYS),
                "nowhere": tr("위치 없는 사진"), "paths": tr("고른 사진")}.get(kind, tr("모든 사진"))

    def _select_in_tree(self, kind: str, value) -> None:
        if self._dirty:
            self._dirty = False
            self._build_tree()
        found = None
        todo = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while todo and found is None:
            it = todo.pop()
            if it.data(0, ROLE) == (kind, value):
                found = it
            todo += [it.child(i) for i in range(it.childCount())]
        self.tree.blockSignals(True)
        self.tree.setCurrentItem(found)
        if found is not None:
            self.tree.scrollToItem(found)
        self.tree.blockSignals(False)

    def _on_search(self) -> None:
        text = self.search.text().strip()
        if text != self.query.text:
            self.query.text = text
            self.apply()

    def _search_enter(self) -> None:
        self._search_timer.stop()
        self._on_search()
        if self.grid.photos:
            self.grid.setFocus()
            self.grid.select_only(0)

    def _on_controls(self) -> None:
        self.query.marks = self.rating_box.currentData()
        self.query.order = self.order_box.currentData()
        self.settings.setValue("library/order", self.query.order)
        self.apply()

    def _on_size(self, v: int) -> None:
        self.grid.set_cell(v)
        self.settings.setValue("library/cell", self.grid.cell)

    # ------------------------------------------------------------ 고르기 · 열기
    def _open(self, i: int) -> None:
        """한 장 = 지금 보이는 목록 전체를 넘겨 보기, 여러 장 고른 상태 = 고른 사진만."""
        sel = sorted(self.grid.selected)
        idx = sel if len(sel) > 1 and i in self.grid.selected else range(len(self.grid.photos))
        paths = [self.grid.photos[k].path for k in idx]
        self.openRequested.emit(paths, list(idx).index(i))

    def open_selected(self) -> None:
        if self.grid.selected:
            cur = self.grid.current
            self._open(cur if cur in self.grid.selected else min(self.grid.selected))

    def current_photo(self) -> Photo | None:
        i = self.grid.current
        return self.grid.photos[i] if 0 <= i < len(self.grid.photos) and i in self.grid.selected else None

    def _on_selection(self) -> None:
        n = len(self.grid.selected)
        self.bar.setVisible(n > 0)
        self.sel_label.setText(tr("{n}장 선택됨").format(n=f"{n:,}"))
        self.bar_buttons["collage"].setEnabled(2 <= n <= 12)
        self.selectionChanged.emit()

    def marks_changed(self, paths: list[str]) -> None:
        """별점·라벨이 바뀜: 배지만 다시 그리고, 거르는 중이면 목록도 다시."""
        self.grid.set_marks(self.marks.get_many(paths))
        if self.query.kind == "fav" or self.query.marks != "all":
            self.apply(keep=True)

    def focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    # ------------------------------------------------------------ 메뉴
    def _menu(self, pos: QPoint) -> None:
        m = QMenu(self)
        n = len(self.grid.selected)
        for key, text, _tip in self.actions():
            if key in ("collage", "reveal", "delete"):
                m.addSeparator()
            a = m.addAction(text, lambda k=key: self.actionRequested.emit(k))
            if key == "collage":
                a.setEnabled(2 <= n <= 12)
            if key == "map":
                a.setEnabled(any(p.located for p in self.grid.selected_photos()))
        if any(p.manual for p in self.grid.selected_photos()):
            m.insertAction(m.actions()[3], m.addAction(tr("지정한 위치 지우기"),
                                                      lambda: self.actionRequested.emit("clear_location")))
        m.addSeparator()
        stars = m.addMenu(tr("별점"))
        for r in range(6):
            stars.addAction("★" * r + "☆" * (5 - r) if r else tr("별점 지우기"),
                            lambda r=r: self.actionRequested.emit(f"rate{r}"))
        m.exec(pos)

    def _tree_menu(self, pos: QPoint) -> None:
        it = self.tree.itemAt(pos)
        if it is None or it.data(0, ROLE)[0] != "folder":
            return
        folder = it.data(0, ROLE)[1]
        m = QMenu(self)
        m.addAction(tr("탐색기에서 보기"), lambda: os.startfile(folder) if hasattr(os, "startfile") else None)
        if folder in self.library.roots:
            m.addAction(tr("사진첩에서 빼기 (파일은 그대로)"), lambda: self._remove_root(folder))
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _remove_root(self, folder: str) -> None:
        self.query.kind, self.query.value, self._title = "all", None, tr("모든 사진")
        self.library.remove_root(folder)

    def apply_theme(self) -> None:
        c = theme.colors()
        self.setStyleSheet(page_style(c) + f"#selbar{{background:{c['alt']};border-top:1px solid {c['strip_border']};}}")
        self.grid.viewport().update()
        self._dirty = True
        if self.isVisible():
            self.refresh()


def add_places(add, head, photos: list[Photo]) -> None:
    """장소 묶음: 나라 > 시도 > 시군구, 많은 순. 국내뿐이면 나라 단계를 생략한다."""
    cities = Counter(city_key(p) for p in photos if p.place.country)
    admins, countries = Counter(), Counter()
    for (c, a, _), n in cities.items():
        admins[(c, a)] += n
        countries[c] += n
    for c, n in countries.most_common():
        ci = head if list(countries) == ["KR"] else add(head, geo.country_name(c), n, ("country", c))
        for (c2, a), n2 in admins.most_common():
            if c2 != c:
                continue
            ai = add(ci, geo.admin_name(a), n2, ("admin", a)) if geo.admin_name(a) else ci
            for key, n3 in cities.most_common():
                if key[:2] == (c, a) and key[2]:
                    add(ai, key[2], n3, ("city", key))


def page_style(c: dict) -> str:
    """사진첩·지도·통계 화면이 함께 쓰는 모양."""
    return (f"QTreeWidget{{background:transparent;outline:0;show-decoration-selected:1;}}"
            "QTreeWidget::item{padding:4px 2px;border:0;}"
            f"QTreeWidget::item:hover{{background:{c['hover']};}}"
            f"QTreeWidget::item:selected{{background:{c['highlight']};color:#ffffff;}}"
            f"#title{{font-size:17px;font-weight:600;color:{c['text']};}}#muted{{color:{c['muted']};}}"
            f"QPushButton{{background:{c['alt']};border:1px solid {c['strip_border']};border-radius:6px;padding:6px 12px;}}"
            f"QPushButton:hover{{background:{c['hover']};}}QPushButton:disabled{{color:{c['disabled']};}}"
            f"QLineEdit{{background:{c['base']};border:1px solid {c['strip_border']};border-radius:6px;padding:6px 8px;}}"
            f"QLineEdit:focus{{border-color:{c['highlight']};}}"
            f"QComboBox{{padding:4px 8px;}}QSplitter::handle{{background:{c['strip_border']};width:1px;}}")
