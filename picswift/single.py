"""단일 인스턴스: 이미 열린 PicSwift 창으로 파일 경로를 넘긴다 (QLocalServer = Windows 명명된 파이프)."""
from __future__ import annotations

import getpass
import re
import sys

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

CONNECT_MS = 300
WRITE_MS = 1000


def server_name() -> str:
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = "user"
    return "PicSwift-" + re.sub(r"[^A-Za-z0-9_.-]", "_", user)


def _allow_foreground() -> None:
    """Windows는 백그라운드 프로세스가 창을 앞으로 가져오는 것을 막는다.
    사용자가 방금 실행한(포그라운드 권한이 있는) 이쪽이 권한을 넘겨준다."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
        except Exception:  # noqa: BLE001
            pass


def send_to_running(path: str, name: str | None = None) -> bool:
    """실행 중인 인스턴스가 있으면 경로를 보내고 True. 없으면 False."""
    sock = QLocalSocket()
    sock.connectToServer(name or server_name())
    if not sock.waitForConnected(CONNECT_MS):
        return False
    _allow_foreground()
    sock.write((path + "\n").encode("utf-8"))
    sock.flush()  # 대부분 여기서 전부 전송됨 → 남은 게 있을 때만 대기
    ok = sock.bytesToWrite() == 0 or sock.waitForBytesWritten(WRITE_MS)
    sock.disconnectFromServer()
    return ok


class InstanceServer(QObject):
    """다른 실행에서 보낸 경로를 received(path) 로 알린다 (빈 문자열 = 창만 앞으로)."""

    received = Signal(str)

    def __init__(self, parent=None, name: str | None = None):
        super().__init__(parent)
        self._name = name or server_name()
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._on_connection)

    def start(self) -> bool:
        if self._server.listen(self._name):
            return True
        QLocalServer.removeServer(self._name)  # 비정상 종료로 남은 소켓 정리 (Linux/macOS)
        return self._server.listen(self._name)

    def close(self) -> None:
        self._server.close()

    def _on_connection(self) -> None:
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            # 소켓 수명은 서버(부모)가 관리한다. deleteLater 를 쓰지 않는 이유:
            # 서버가 먼저 파괴되면 지연 삭제 이벤트가 이미 사라진 객체를 가리켜 충돌할 수 있다.
            buf = bytearray()
            sock.readyRead.connect(lambda s=sock, b=buf: self._on_read(s, b))
            sock.disconnected.connect(lambda s=sock, b=buf: self._finish(s, b))

    def _on_read(self, sock: QLocalSocket, buf: bytearray) -> None:
        buf += bytes(sock.readAll())
        if buf.endswith(b"\n"):
            self._finish(sock, buf)

    def _finish(self, sock: QLocalSocket, buf: bytearray) -> None:
        if buf.endswith(b"\x00"):  # 이미 처리됨 표시
            return
        buf += bytes(sock.readAll())  # 연결 종료 직전에 도착한 나머지 데이터
        text = bytes(buf).decode("utf-8", "replace").strip()
        buf += b"\x00"
        self.received.emit(text)
