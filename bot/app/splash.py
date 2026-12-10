"""Шрифт заставки оболочки — @font-face программы data-адресами (берёт `shell/assets.py`, `brand.md`)."""
# у заставки нет сервера, поэтому data-адреса; только латиница — кириллица заставке не нужна, а это 60 КБ
from __future__ import annotations

import base64
import re

from . import paths

_FONT_FILES = ("inter-latin-ext.woff2", "inter-latin.woff2")


def _fonts() -> str:
    """@font-face из static/css/fonts.css data-адресами; пропажа файла заставку не роняет — будет системный шрифт."""
    try:
        css = paths.resource("static", "css", "fonts.css").read_text(encoding="utf-8")
    except OSError:
        return ""
    out = []
    for rule in re.findall(r"@font-face\{[^}]*\}", css):
        m = re.search(r"/static/fonts/([\w.-]+\.woff2)", rule)
        if not m or m.group(1) not in _FONT_FILES:
            continue
        try:
            data = paths.resource("static", "fonts", m.group(1)).read_bytes()
        except OSError:
            continue
        uri = "data:font/woff2;base64," + base64.b64encode(data).decode()
        out.append(rule.replace(f"/static/fonts/{m.group(1)}", uri))
    return "\n".join(out)
