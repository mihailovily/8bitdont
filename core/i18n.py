import json
import os
from pathlib import Path

LOCALES_DIR = Path(__file__).resolve().parent / "locales"
SUPPORTED_LANGS = ("en", "ru")
DEFAULT_LANG = "en"

_ACTIVE_LANG: str | None = None
_CATALOGS: dict[str, dict[str, str]] = {}


def normalize_lang(code: str | None) -> str:
    if not code:
        return DEFAULT_LANG
    base = code.strip().lower().replace("-", "_").split("_", 1)[0]
    return base if base in SUPPORTED_LANGS else DEFAULT_LANG


def get_lang() -> str:
    if _ACTIVE_LANG is not None:
        return _ACTIVE_LANG
    return normalize_lang(os.environ.get("EIGHTBITDONT_LANG"))


def set_lang(lang: str | None) -> str:
    global _ACTIVE_LANG
    _ACTIVE_LANG = None if lang is None else normalize_lang(lang)
    return get_lang()


def load_catalog(lang: str) -> dict[str, str]:
    norm = normalize_lang(lang)
    cat = _CATALOGS.get(norm)
    if cat is None:
        path = LOCALES_DIR / f"{norm}.json"
        cat = json.loads(path.read_text(encoding="utf-8"))
        _CATALOGS[norm] = cat
    return cat


def t(key: str, /, **kwargs) -> str:
    lang = get_lang()
    text = load_catalog(lang).get(key)
    if text is None and lang != DEFAULT_LANG:
        text = load_catalog(DEFAULT_LANG).get(key)
    if text is None:
        text = key
    return text.format(**kwargs) if kwargs else text
