"""별점(0–5)·색 라벨 기록과 고르기(필터·모으기).

원본 이미지 파일은 건드리지 않는다: 앱 데이터 폴더의 SQLite(marks.db)에 경로별로 저장.
PICSWIFT_DATA_DIR 로 저장 위치를 바꿀 수 있다(테스트 격리).
"""
from __future__ import annotations

import os
import shutil
import sqlite3
from dataclasses import dataclass

from .i18n import N_, tr
from .utils import unique_path

# (키, 이름, 색)
LABELS = [("red", N_("빨강"), "#e5484d"), ("yellow", N_("노랑"), "#f5c518"),
          ("green", N_("초록"), "#30a46c"), ("blue", N_("파랑"), "#3e63dd"),
          ("purple", N_("보라"), "#8e4ec6")]
LABEL_KEYS = [k for k, _, _ in LABELS]
LABEL_COLOR = {k: c for k, _, c in LABELS}
LABEL_NAME = {k: n for k, n, _ in LABELS}

# 필터 키: all | r1..r5 (별 n개 이상) | label:<키> | none (표시 없음)
FILTERS = ["all"] + [f"r{n}" for n in range(1, 6)] + [f"label:{k}" for k in LABEL_KEYS] + ["none"]


def filter_name(flt: str) -> str:
    if flt.startswith("r") and flt[1:].isdigit():
        n = int(flt[1:])
        return "★" * n + (tr(" 이상") if n < 5 else "")
    if flt.startswith("label:") and flt[6:] in LABEL_NAME:
        return tr("라벨: {name}").format(name=tr(LABEL_NAME[flt[6:]]))
    return tr("표시 없음") if flt == "none" else tr("모두 보기")


@dataclass(frozen=True)
class Mark:
    rating: int = 0
    label: str = ""

    def empty(self) -> bool:
        return not self.rating and not self.label


EMPTY = Mark()


def matches(mark: Mark, flt: str) -> bool:
    if flt in ("", "all"):
        return True
    if flt == "none":
        return mark.empty()
    if flt.startswith("r") and flt[1:].isdigit():
        return mark.rating >= int(flt[1:])
    if flt.startswith("label:"):
        return mark.label == flt[6:]
    return True


def stars_text(rating: int) -> str:
    return "★" * rating + "☆" * (5 - rating) if rating else ""


def default_data_dir() -> str:
    env = os.environ.get("PICSWIFT_DATA_DIR")
    if env:
        return env
    from PySide6.QtCore import QStandardPaths
    return QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation) or \
        os.path.join(os.path.expanduser("~"), ".picswift")


def key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


class MarkStore:
    def __init__(self, folder: str | None = None):
        folder = folder or default_data_dir()
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, "marks.db")
        self._db = sqlite3.connect(self.path)
        self._db.execute("CREATE TABLE IF NOT EXISTS marks (path TEXT PRIMARY KEY, "
                         "rating INTEGER NOT NULL DEFAULT 0, label TEXT NOT NULL DEFAULT '')")
        self._db.commit()
        self._cache: dict[str, Mark] = {}

    def close(self) -> None:
        self._db.close()

    def get(self, path: str) -> Mark:
        k = key(path)
        if k not in self._cache:
            row = self._db.execute("SELECT rating, label FROM marks WHERE path=?", (k,)).fetchone()
            self._cache[k] = Mark(int(row[0]), str(row[1])) if row else EMPTY
        return self._cache[k]

    def get_many(self, paths: list[str]) -> dict[str, Mark]:
        """폴더 전체를 한 번에 (필터·필름스트립 배지). 없으면 EMPTY."""
        keys = {key(p): p for p in paths}
        missing = [k for k in keys if k not in self._cache]
        for i in range(0, len(missing), 500):       # SQLite 변수 개수 제한
            chunk = missing[i:i + 500]
            for k in chunk:
                self._cache[k] = EMPTY
            q = f"SELECT path, rating, label FROM marks WHERE path IN ({','.join('?' * len(chunk))})"
            for k, r, lab in self._db.execute(q, chunk):
                self._cache[k] = Mark(int(r), str(lab))
        return {p: self._cache[k] for k, p in keys.items()}

    def _put(self, path: str, mark: Mark) -> Mark:
        k = key(path)
        if mark.empty():
            self._db.execute("DELETE FROM marks WHERE path=?", (k,))
        else:
            self._db.execute("INSERT INTO marks(path, rating, label) VALUES(?,?,?) "
                             "ON CONFLICT(path) DO UPDATE SET rating=excluded.rating, label=excluded.label",
                             (k, mark.rating, mark.label))
        self._db.commit()
        self._cache[k] = mark
        return mark

    def set_rating(self, path: str, rating: int) -> Mark:
        rating = max(0, min(5, int(rating)))
        return self._put(path, Mark(rating, self.get(path).label))

    def set_label(self, path: str, label: str) -> Mark:
        """같은 라벨을 다시 지정하면 해제(토글)."""
        cur = self.get(path)
        label = "" if label == cur.label or label not in LABEL_KEYS else label
        return self._put(path, Mark(cur.rating, label))

    def forget(self, path: str) -> None:
        self._put(path, EMPTY)

    def move(self, old: str, new: str) -> None:
        if key(old) == key(new):
            return
        m = self.get(old)
        if not m.empty():
            self._put(new, m)
            self.forget(old)


@dataclass
class CollectResult:
    done: list[tuple[str, str]]
    failed: list[tuple[str, str]]


def collect(paths: list[str], dest: str, move: bool = False, store: MarkStore | None = None,
            progress=None) -> CollectResult:
    """paths 를 dest 로 복사(또는 이동). 같은 이름은 번호를 붙이고 덮어쓰지 않는다.
    이동하면 store 의 기록도 새 경로로 옮긴다. progress(i, n) 가 False 를 돌려주면 중단."""
    os.makedirs(dest, exist_ok=True)
    res = CollectResult([], [])
    for i, src in enumerate(paths):
        if progress is not None and progress(i, len(paths)) is False:
            break
        try:
            if os.path.normcase(os.path.dirname(os.path.abspath(src))) == os.path.normcase(os.path.abspath(dest)):
                raise OSError(tr("이미 대상 폴더에 있습니다"))
            out = unique_path(os.path.join(dest, os.path.basename(src)))
            if move:
                shutil.move(src, out)
                if store is not None:
                    store.move(src, out)
            else:
                shutil.copy2(src, out)
                if store is not None and not store.get(src).empty():
                    store._put(out, store.get(src))   # 복사본도 같은 표시
            res.done.append((src, out))
        except OSError as e:
            res.failed.append((src, str(e)))
    return res
