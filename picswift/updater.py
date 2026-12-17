"""새 버전 확인: GitHub 최신 Release 를 조회해 현재 버전과 비교.

- Python urllib 사용 (Qt TLS 플러그인 불필요), 5초 제한, 백그라운드 스레드.
- 보내는 정보는 User-Agent(PicSwift/<버전>) 뿐.
"""
from __future__ import annotations

import json
import re
import urllib.request

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from . import REPO, __version__

API = f"https://api.github.com/repos/{REPO}/releases/latest"
TIMEOUT = 5


def parse_version(v: str) -> tuple[int, ...]:
    """'v1.10.2' -> (1, 10, 2). 숫자 아닌 꼬리(-beta 등)는 무시."""
    nums = re.findall(r"\d+", v.split("-")[0])
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def fetch_latest(url: str = API, timeout: float = TIMEOUT) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": f"PicSwift/{__version__}",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - 고정된 https 주소
        data = json.loads(r.read().decode("utf-8"))
    return {"version": str(data.get("tag_name", "")).lstrip("v"),
            "url": data.get("html_url", f"https://github.com/{REPO}/releases"),
            "notes": str(data.get("body") or "")[:1500]}


class _Sig(QObject):
    done = Signal(dict, str)   # 결과, 오류


class _Job(QRunnable):
    def __init__(self, sig: _Sig, url: str):
        super().__init__()
        self.sig, self.url = sig, url

    def run(self) -> None:
        try:
            self.sig.done.emit(fetch_latest(self.url), "")
        except Exception as e:  # noqa: BLE001 - 오프라인/비공개 저장소(404)/시간 초과 등
            self.sig.done.emit({}, str(e))


class UpdateChecker(QObject):
    """check(manual) -> result(info, error, manual)"""

    result = Signal(dict, str, bool)

    def __init__(self, parent=None, url: str = API):
        super().__init__(parent)
        self.url = url
        self._sig = _Sig()
        self._manual = False
        self._sig.done.connect(lambda info, err: self.result.emit(info, err, self._manual))

    def check(self, manual: bool = False) -> None:
        self._manual = manual
        QThreadPool.globalInstance().start(_Job(self._sig, self.url))
