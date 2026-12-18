"""UI 언어: 한국어 원문이 키, 영어 번역은 i18n_en.EN.

- tr("원문")         : 현재 언어로 바꾼 문자열
- N_("원문")         : 모듈 상수용 표시(번역 안 함). 쓰는 곳에서 tr() 한다.
- 형식 문자열은 tr("{n}장").format(n=3) 처럼 이름 있는 자리표시자만 쓴다.
언어는 프로그램 시작 시 한 번 정한다(바꾸면 다시 시작해서 적용).
"""
from __future__ import annotations

LANGS = ("auto", "ko", "en")
_lang = "ko"


def N_(text: str) -> str:
    return text


def tr(text: str) -> str:
    if _lang == "ko":
        return text
    from .i18n_en import EN
    return EN.get(text, text)


def language() -> str:
    return _lang


def resolve(setting: str) -> str:
    """설정값(auto/ko/en) -> 실제 언어. auto 는 시스템 로캘이 한국어면 ko, 아니면 en."""
    if setting in ("ko", "en"):
        return setting
    from PySide6.QtCore import QLocale
    return "ko" if QLocale.system().language() == QLocale.Korean else "en"


def set_language(lang: str) -> None:
    global _lang
    _lang = lang if lang in ("ko", "en") else "ko"


def install_qt_translator(app) -> None:
    """Qt 기본 대화상자 버튼(예/아니요/취소…)을 현재 언어로. 영어는 Qt 기본값이라 불필요."""
    if _lang != "ko":
        return
    from PySide6.QtCore import QLibraryInfo, QTranslator
    tr_ = QTranslator(app)
    if tr_.load("qtbase_ko", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr_)
