"""최근 연 항목 (폴더/파일) 목록 — QSettings 에 저장."""
from __future__ import annotations

import os

MAX_RECENT = 10
KEY = "recent"


def load(settings) -> list[str]:
    v = settings.value(KEY, [])
    if isinstance(v, str):          # 항목이 1개면 문자열로 돌아오는 QSettings 특성
        v = [v]
    return [p for p in (v or []) if isinstance(p, str) and p]


def add(settings, path: str) -> list[str]:
    """맨 앞에 추가(중복 제거, 대소문자 무시 비교), 최대 MAX_RECENT 개."""
    path = os.path.normpath(os.path.abspath(path))
    key = os.path.normcase(path)
    items = [path] + [p for p in load(settings) if os.path.normcase(os.path.normpath(p)) != key]
    items = items[:MAX_RECENT]
    settings.setValue(KEY, items)
    return items


def clear(settings) -> None:
    settings.setValue(KEY, [])
