"""진입점: QApplication 생성, 테마·언어, 명령행 인자, 전역 예외 처리."""
from __future__ import annotations

import os
import sys
import traceback

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox


def _resource(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, *parts)


def _excepthook(exc_type, exc, tb) -> None:
    msg = "".join(traceback.format_exception(exc_type, exc, tb))
    if sys.stderr:  # pythonw/윈도우 exe 에서는 stderr 가 None
        sys.stderr.write(msg)
    if QApplication.instance():
        from .i18n import tr
        QMessageBox.critical(None, tr("PicSwift 오류"), tr("예상치 못한 오류가 발생했습니다.\n\n{err}").format(err=exc))


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    if sys.platform == "win32":  # 작업표시줄에 python 아이콘 대신 앱 아이콘
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PicSwift.Viewer.1")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication(argv)
    args = [a for a in argv[1:] if not a.startswith("-")]
    target = os.path.abspath(args[0]) if args else ""

    # 이미 실행 중이면 그 창으로 경로를 넘기고 종료 (--new-window 로 새 창 강제)
    from .single import InstanceServer, send_to_running
    if "--new-window" not in argv and send_to_running(target):
        return 0

    app.setApplicationName("PicSwift")
    app.setOrganizationName("PicSwift")
    icon = _resource("assets", "icon.png")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    from . import i18n, theme
    from .utils import open_settings
    settings = open_settings()
    i18n.set_language(i18n.resolve(str(settings.value("language", "auto"))))
    i18n.install_qt_translator(app)
    theme.apply(app, str(settings.value("theme", "dark")))
    sys.excepthook = _excepthook

    from .window import MainWindow
    win = MainWindow()
    server = InstanceServer(win)
    server.received.connect(win.open_from_other_instance)
    server.start()
    win.show()
    if target:
        win.open_path(target)
    else:                       # 파일 없이 실행하면 사진첩부터
        win.show_page("library")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
