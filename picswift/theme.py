"""테마: 어둡게 / 밝게 / 시스템 따르기. 색은 colors() 한 곳에서 가져간다 (즉시 전환)."""
from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

THEMES = ("system", "dark", "light")

DARK = {
    "window": "#28292d", "base": "#1e1f22", "alt": "#34353a", "text": "#e6e6e8",
    "disabled": "#78787d", "highlight": "#4285f4", "hover": "#4a4b50", "status": "#b8b8bc",
    "canvas": "#202124", "checker_light": "#46464a", "checker_dark": "#323236", "message": "#96969b",
    "strip": "#1b1c1f", "strip_border": "#333333", "scroll": "#55575d", "scroll_hover": "#6c6e75",
    "placeholder": "#34353a", "hover_border": "#5a5c62",
    "accent": "#8ab4f8", "muted": "#8a8a90", "key": "#9a9aa0", "warn": "#f2b84b",
    "star": "#f5c518", "star_off": "#5a5c62",
    "map_sea": "#1d2733", "map_land": "#39424b", "map_line": "#566270", "map_label": "#c3cad2",
}
LIGHT = {
    "window": "#f3f3f5", "base": "#ffffff", "alt": "#e6e7ea", "text": "#1f1f22",
    "disabled": "#9a9aa0", "highlight": "#1a73e8", "hover": "#dcdde1", "status": "#55565b",
    "canvas": "#e9e9ec", "checker_light": "#ffffff", "checker_dark": "#d6d6da", "message": "#6b6b70",
    "strip": "#e2e3e6", "strip_border": "#c9cacf", "scroll": "#b4b6bb", "scroll_hover": "#989a9f",
    "placeholder": "#cfd0d4", "hover_border": "#a0a2a8",
    "accent": "#1a5fc8", "muted": "#6b6b70", "key": "#6b6b70", "warn": "#b06000",
    "star": "#e0a800", "star_off": "#b4b6bb",
    "map_sea": "#cfe0ee", "map_land": "#f7f5ef", "map_line": "#b9b6ab", "map_label": "#4a4d52",
}
_current = "dark"


def resolve(name: str) -> str:
    if name in ("dark", "light"):
        return name
    try:  # Qt 6.5+: Windows 앱 모드(밝게/어둡게) 따라가기
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QGuiApplication
        if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light:
            return "light"
    except Exception:  # noqa: BLE001
        pass
    return "dark"


def current() -> str:
    return _current


def colors() -> dict[str, str]:
    return LIGHT if _current == "light" else DARK


def qcolor(key: str) -> QColor:
    return QColor(colors()[key])


def apply(app, name: str) -> str:
    """팔레트 + 스타일시트 적용. 실제로 적용된 테마(dark/light)를 돌려준다."""
    global _current
    _current = resolve(name)
    c = colors()
    app.setStyle("Fusion")
    pal = QPalette()
    for role, key in ((QPalette.Window, "window"), (QPalette.Base, "base"),
                      (QPalette.AlternateBase, "alt"), (QPalette.Button, "alt"),
                      (QPalette.WindowText, "text"), (QPalette.Text, "text"),
                      (QPalette.ButtonText, "text"), (QPalette.ToolTipBase, "alt"),
                      (QPalette.ToolTipText, "text"), (QPalette.Highlight, "highlight"),
                      (QPalette.Link, "accent"), (QPalette.PlaceholderText, "muted")):
        pal.setColor(role, QColor(c[key]))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, QColor(c["disabled"]))
    app.setPalette(pal)
    app.setStyleSheet("QToolBar{border:0;spacing:2px;padding:2px;}"
                      "QToolButton{padding:4px 8px;border-radius:4px;}"
                      f"QToolButton:hover{{background:{c['hover']};}}"
                      f"QToolButton:checked{{background:{c['hover']};}}"
                      f"QStatusBar{{color:{c['status']};}}")
    return _current
