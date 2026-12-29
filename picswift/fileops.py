"""단일 파일 작업: 이름 변경 검증, 다른 폴더 복사/이동, 최근 대상 폴더(최대 5개)."""
from __future__ import annotations

import os
import shutil

from .i18n import tr
from .utils import is_image, unique_path, when_free

MAX_DEST_DIRS = 5
DEST_DIRS_KEY = "recent_dest_dirs"

_FORBIDDEN_CHARS = set('\\/:*?"<>|')
_RESERVED_NAMES = (
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def load_dest_dirs(settings) -> list[str]:
    v = settings.value(DEST_DIRS_KEY, [])
    if isinstance(v, str):
        v = [v]
    return [p for p in (v or []) if isinstance(p, str) and p]


def add_dest_dir(settings, folder: str) -> list[str]:
    folder = os.path.normpath(os.path.abspath(folder))
    k = os.path.normcase(folder)
    items = [folder] + [p for p in load_dest_dirs(settings) if os.path.normcase(os.path.normpath(p)) != k]
    items = items[:MAX_DEST_DIRS]
    settings.setValue(DEST_DIRS_KEY, items)
    return items


def clear_dest_dirs(settings) -> None:
    settings.setValue(DEST_DIRS_KEY, [])


def validate_rename(src: str, new_name: str) -> tuple[str | None, str]:
    """새 파일명 검증. 통과 시 (대상 경로, ""), 변경 없음 시 (src, ""), 오류 시 (None, 메시지)."""
    name = new_name.strip()
    if not name:
        return None, tr("파일 이름을 입력하세요.")
    if any(ch in _FORBIDDEN_CHARS or ord(ch) < 32 for ch in name):
        return None, tr("파일 이름에 사용할 수 없는 문자가 있습니다.")
    if name in (".", "..") or name.endswith("."):
        return None, tr("올바른 파일 이름이 아닙니다.")

    orig_base = os.path.basename(src)
    orig_ext = os.path.splitext(orig_base)[1]
    stem, ext = os.path.splitext(name)
    if not ext and orig_ext:
        name = stem + orig_ext
        stem, ext = os.path.splitext(name)
    if not stem or stem.endswith((" ", ".")) or stem.split(".", 1)[0].rstrip(" ").upper() in _RESERVED_NAMES:
        return None, tr("사용할 수 없는 파일 이름입니다.")
    if not is_image(name):
        return None, tr("지원하지 않는 이미지 확장자입니다.")

    if name == orig_base:
        return src, ""

    dst = os.path.join(os.path.dirname(src), name)
    if os.path.exists(dst) and os.path.normcase(os.path.abspath(dst)) != os.path.normcase(os.path.abspath(src)):
        return None, tr("같은 이름의 파일이 이미 있습니다.")
    return dst, ""


def _move(src: str, out: str) -> None:
    try:
        when_free(os.rename, src, out)
    except PermissionError:
        raise
    except OSError:                          # 다른 드라이브: 복사한 뒤 원본을 지운다
        try:
            shutil.copy2(src, out)
            when_free(lambda a, _b: os.remove(a), src, out)
        except OSError:                      # 원본이 남았으면 사본을 남기지 않는다
            if os.path.exists(src) and os.path.exists(out):
                os.remove(out)
            raise


def copy_or_move_file(src: str, dest_dir: str, move: bool = False, store=None) -> tuple[str | None, str]:
    """단일 파일을 dest_dir 로 복사하거나 이동. 덮어쓰지 않고 번호를 붙인다."""
    if not src or not os.path.isfile(src):
        return None, tr("원본 파일을 찾을 수 없습니다.")
    if not dest_dir or not os.path.isdir(dest_dir):
        return None, tr("대상 폴더를 찾을 수 없습니다.")
    src_dir = os.path.normcase(os.path.dirname(os.path.abspath(src)))
    if src_dir == os.path.normcase(os.path.abspath(dest_dir)):
        return None, tr("이미 대상 폴더에 있습니다")
    out = unique_path(os.path.join(dest_dir, os.path.basename(src)))
    try:
        if move:
            _move(src, out)
            if store is not None:
                store.move(src, out)
        else:
            shutil.copy2(src, out)
            if store is not None:
                mark = store.get(src)
                if not mark.empty():
                    store._put(out, mark)
    except OSError as e:
        return None, str(e)
    return out, ""
