"""새 버전 확인 + 자동 업데이트.

- 확인: GitHub 최신 Release 를 조회해 현재 버전과 비교 (urllib, 5초 제한, 백그라운드).
- 자동 업데이트(설치판만): 설치파일을 임시 폴더로 내려받고 → 릴리스의 SHA256SUMS.txt 로 검증 →
  조용히 설치(/S)하고 다시 실행(/RESTART). 설치파일이 앱 종료를 기다린 뒤 덮어쓴다.
- 보내는 정보는 User-Agent(PicSwift/<버전>) 뿐.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

from PySide6.QtCore import QObject, QRunnable, QThread, QThreadPool, Signal

from . import REPO, __version__

API = f"https://api.github.com/repos/{REPO}/releases/latest"
TIMEOUT = 5
DOWNLOAD_TIMEOUT = 30
INSTALLER_RE = re.compile(r"^PicSwift_Setup_(\d+(?:\.\d+)*)\.exe$", re.I)


def parse_version(v: str) -> tuple[int, ...]:
    """'v1.10.2' -> (1, 10, 2). 숫자 아닌 꼬리(-beta 등)는 무시."""
    nums = re.findall(r"\d+", v.split("-")[0])
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def _get(url: str, timeout: float):
    req = urllib.request.Request(url, headers={"User-Agent": f"PicSwift/{__version__}",
                                               "Accept": "application/vnd.github+json"})
    return urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - 고정된 https 주소


def parse_release(data: dict) -> dict:
    """GitHub release JSON -> {version, url, notes, installer_url, installer_name, size, sums_url}."""
    info = {"version": str(data.get("tag_name", "")).lstrip("v"),
            "url": data.get("html_url", f"https://github.com/{REPO}/releases"),
            "notes": str(data.get("body") or "")[:1500],
            "installer_url": "", "installer_name": "", "size": 0, "sums_url": ""}
    for a in data.get("assets") or []:
        name = str(a.get("name", ""))
        if INSTALLER_RE.match(name):
            info.update(installer_url=a.get("browser_download_url", ""), installer_name=name,
                        size=int(a.get("size") or 0))
        elif name.upper() == "SHA256SUMS.TXT":
            info["sums_url"] = a.get("browser_download_url", "")
    return info


def fetch_latest(url: str = API, timeout: float = TIMEOUT) -> dict:
    with _get(url, timeout) as r:
        return parse_release(json.loads(r.read().decode("utf-8")))


# ---------------------------------------------------------------- 설치판 / 검증 / 실행
def installed_root(executable: str | None = None) -> str:
    """설치판이면 설치 폴더(…\\PicSwift), 아니면 "" (소스 실행·개발 환경에서는 자동 설치 안 함).
    설치판 구조: <root>\\PicSwift.exe, <root>\\Uninstall.exe, <root>\\python\\pythonw.exe"""
    exe = os.path.abspath(executable or sys.executable)
    root = os.path.dirname(os.path.dirname(exe))
    if os.path.basename(os.path.dirname(exe)).lower() != "python":
        return ""
    ok = all(os.path.isfile(os.path.join(root, n)) for n in ("PicSwift.exe", "Uninstall.exe"))
    return root if ok else ""


def expected_sha256(sums_text: str, name: str) -> str:
    """'<hash>  <파일이름>' 줄들에서 name 의 해시 (소문자). 없으면 ""."""
    for line in sums_text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == name and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            return parts[0].lower()
    return ""


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_dir() -> str:
    d = os.path.join(tempfile.gettempdir(), "PicSwift-update")
    os.makedirs(d, exist_ok=True)
    return d


def download_update(info: dict, progress=None, cancelled=lambda: False) -> str:
    """설치파일을 내려받아 해시 검증 후 경로를 돌려준다. 실패하면 예외 (받다 만 파일은 지움)."""
    if not info.get("installer_url") or not info.get("sums_url"):
        raise RuntimeError("release has no installer or checksum file")
    with _get(info["sums_url"], TIMEOUT) as r:
        want = expected_sha256(r.read().decode("utf-8", "replace"), info["installer_name"])
    if not want:
        raise RuntimeError("checksum for installer not found")
    dest = os.path.join(download_dir(), info["installer_name"])
    if os.path.isfile(dest) and sha256_file(dest) == want:      # 이미 받아 둔 것
        return dest
    part = dest + ".part"
    try:
        with _get(info["installer_url"], DOWNLOAD_TIMEOUT) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or info.get("size") or 0)
            done = 0
            while True:
                if cancelled():
                    raise RuntimeError("cancelled")
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if sha256_file(part) != want:
            raise RuntimeError("checksum mismatch")
        os.replace(part, dest)
        return dest
    finally:
        if os.path.exists(part):
            os.remove(part)


def launch_installer(path: str, restart: bool = True) -> None:
    """조용히 설치(/S). restart 면 설치 후 PicSwift 를 다시 실행. 앱은 이 직후 종료해야 한다."""
    args = [path, "/S"] + (["/RESTART"] if restart else [])
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, close_fds=True, creationflags=flags)  # noqa: S603 - 검증된 설치파일


# ---------------------------------------------------------------- Qt 래퍼
class _Sig(QObject):
    done = Signal(dict, str)   # 결과, 오류


class _Job(QRunnable):
    def __init__(self, sig: _Sig, url: str):
        super().__init__()
        self.sig, self.url = sig, url

    def run(self) -> None:
        try:
            self.sig.done.emit(fetch_latest(self.url), "")
        except Exception as e:  # noqa: BLE001 - 오프라인/404/시간 초과 등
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


class UpdateDownloader(QThread):
    """백그라운드 내려받기: progress(done, total), ready(path, error)"""

    progress = Signal(int, int)
    ready = Signal(str, str)

    def __init__(self, info: dict, parent=None):
        super().__init__(parent)
        self.info = info
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        try:
            path = download_update(self.info, lambda d, t: self.progress.emit(d, t), lambda: self._cancel)
            self.ready.emit(path, "")
        except Exception as e:  # noqa: BLE001
            self.ready.emit("", str(e))
