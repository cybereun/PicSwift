"""진입점: QApplication 생성, 다크 테마, 명령행 인자, 전역 예외 처리."""
from __future__ import annotations

import os
import sys
import traceback

from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox


def _resource(*parts: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, *parts)


def _dark_palette(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    base, alt, text = QColor(40, 41, 45), QColor(52, 53, 58), QColor(230, 230, 232)
    for role, color in ((QPalette.Window, base), (QPalette.Base, QColor(30, 31, 34)),
                        (QPalette.AlternateBase, alt), (QPalette.Button, alt),
                        (QPalette.WindowText, text), (QPalette.Text, text),
                        (QPalette.ButtonText, text), (QPalette.ToolTipBase, alt),
                        (QPalette.ToolTipText, text), (QPalette.Highlight, QColor(66, 133, 244)),
                        (QPalette.HighlightedText, QColor(255, 255, 255))):
        pal.setColor(role, color)
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(120, 120, 125))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(120, 120, 125))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor(120, 120, 125))
    app.setPalette(pal)
    app.setStyleSheet("QToolBar{border:0;spacing:2px;padding:2px;}"
                      "QToolButton{padding:4px 8px;border-radius:4px;}"
                      "QToolButton:hover{background:#4a4b50;}"
                      "QStatusBar{color:#b8b8bc;}")


def _excepthook(exc_type, exc, tb) -> None:
    msg = "".join(traceback.format_exception(exc_type, exc, tb))
    if sys.stderr:  # pythonw/윈도우 exe 에서는 stderr 가 None
        sys.stderr.write(msg)
    if QApplication.instance():
        QMessageBox.critical(None, "PicSwift 오류", f"예상치 못한 오류가 발생했습니다.\n\n{exc}")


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
    _dark_palette(app)
    sys.excepthook = _excepthook

    from .window import MainWindow
    win = MainWindow()
    server = InstanceServer(win)
    server.received.connect(win.open_from_other_instance)
    server.start()
    win.show()
    if target:
        win.open_path(target)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
