"""고른 사진 모으기: 별점/라벨 조건에 맞는 사진을 다른 폴더로 복사 또는 이동."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressDialog,
                               QPushButton, QRadioButton, QVBoxLayout)

from . import ratings
from .i18n import N_, tr
from .utils import reveal_in_explorer

DEST_NAME = N_("선택")       # 기본 대상: <폴더>\선택


class CollectDialog(QDialog):
    def __init__(self, files: list[str], store: ratings.MarkStore, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("고른 사진 모으기"))
        self.files, self.store, self.settings = files, store, settings
        self.marks = store.get_many(files)
        self.result_: ratings.CollectResult | None = None

        self.min_rating = QComboBox()
        self.min_rating.addItem(tr("상관없음"), 0)
        for n in range(1, 6):
            self.min_rating.addItem(ratings.filter_name(f"r{n}"), n)
        self.label = QComboBox()
        self.label.addItem(tr("상관없음"), "")
        for k, name, _ in ratings.LABELS:
            self.label.addItem(tr(name), k)
        self.min_rating.setCurrentIndex(int(settings.value("collect/min_rating", 1)))
        self.label.setCurrentIndex(int(settings.value("collect/label", 0)))
        self.count = QLabel()

        self.copy_btn = QRadioButton(tr("복사 (원본은 그대로)"))
        self.move_btn = QRadioButton(tr("이동"))
        grp = QButtonGroup(self)
        grp.addButton(self.copy_btn)
        grp.addButton(self.move_btn)
        (self.move_btn if settings.value("collect/move", "false") == "true" else self.copy_btn).setChecked(True)
        mode = QHBoxLayout()
        mode.addWidget(self.copy_btn)
        mode.addWidget(self.move_btn)
        mode.addStretch(1)

        folder = os.path.dirname(files[0]) if files else os.path.expanduser("~")
        self.dest = QLineEdit(os.path.join(folder, tr(DEST_NAME)))
        browse = QPushButton(tr("찾아보기…"))
        browse.clicked.connect(self._browse)
        dest = QHBoxLayout()
        dest.addWidget(self.dest, 1)
        dest.addWidget(browse)

        form = QFormLayout()
        form.addRow(tr("별점"), self.min_rating)
        form.addRow(tr("색 라벨"), self.label)
        form.addRow("", self.count)
        form.addRow(tr("방법"), mode)
        form.addRow(tr("보낼 폴더"), dest)

        self.bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.bb.button(QDialogButtonBox.Ok).setText(tr("모으기"))
        self.bb.accepted.connect(self.run)
        self.bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(tr("현재 폴더에서 조건에 맞는 사진을 한 폴더로 모읍니다.")))
        lay.addLayout(form)
        lay.addWidget(self.bb)
        self.min_rating.currentIndexChanged.connect(self._update_count)
        self.label.currentIndexChanged.connect(self._update_count)
        self._update_count()
        self.resize(520, self.sizeHint().height())

    def selected(self) -> list[str]:
        n, lab = self.min_rating.currentData(), self.label.currentData()
        out = []
        for p in self.files:
            m = self.marks.get(p, ratings.EMPTY)
            if m.rating >= n and (not lab or m.label == lab) and (n or lab or not m.empty()):
                out.append(p)
        return out

    def _update_count(self) -> None:
        n = len(self.selected())
        self.count.setText(tr("{n}장 선택됨").format(n=n))
        self.bb.button(QDialogButtonBox.Ok).setEnabled(n > 0)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, tr("보낼 폴더"), self.dest.text())
        if d:
            self.dest.setText(d)

    def run(self) -> None:
        paths, dest, move = self.selected(), self.dest.text().strip(), self.move_btn.isChecked()
        if not paths or not dest:
            return
        s = self.settings
        s.setValue("collect/min_rating", self.min_rating.currentIndex())
        s.setValue("collect/label", self.label.currentIndex())
        s.setValue("collect/move", "true" if move else "false")
        prog = QProgressDialog(tr("모으는 중…"), tr("취소"), 0, len(paths), self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(400)

        def step(i: int, _n: int) -> bool:
            prog.setValue(i)
            QApplication.processEvents()
            return not prog.wasCanceled()

        try:
            self.result_ = ratings.collect(paths, dest, move, self.store, step)
        except OSError as e:
            prog.close()
            QMessageBox.warning(self, tr("고른 사진 모으기"), tr("폴더를 만들 수 없습니다:\n{err}").format(err=e))
            return
        prog.close()
        res = self.result_
        msg = (tr("{n}장을 이동했습니다.") if move else tr("{n}장을 복사했습니다.")).format(n=len(res.done))
        if res.failed:
            msg += "\n\n" + tr("실패 {n}장:").format(n=len(res.failed)) + "\n" + \
                "\n".join(f"{os.path.basename(p)} — {e}" for p, e in res.failed[:10])
        box = QMessageBox(QMessageBox.Information, tr("고른 사진 모으기"), msg, parent=self)
        open_btn = box.addButton(tr("폴더 열기"), QMessageBox.ActionRole)
        box.addButton(QMessageBox.Ok)
        box.exec()
        if box.clickedButton() is open_btn and res.done:
            reveal_in_explorer(res.done[0][1])
        self.accept()
