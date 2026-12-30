"""Страница телефона сотрудника на `TEL_URL`: одна разметка у `/app/zi` и `/app/leaga`, экраны строит скрипт."""
# пациентов сервер не знает: они бывают только внутри шифровок, вписать их в страницу нечем. Слова — в `tel_text.py`
from __future__ import annotations

import json

from . import adresa, catalog_page, config, phones, push, pwa, tel_text, views

HOME, LEAGA = adresa.HOME, "/app/leaga"
MANIFEST_PATH, SW_PATH = "/app/zi.webmanifest", "/app/sw-zi.js"
# имя — ключ `data-*`, из него скрипты берут адрес соседа: адрес несёт отпечаток файла
JS = {
    "ui": "/app/tel-ui.js",
    "store": "/app/store.js",
    "inel": "/app/inel.js",
    "cards": "/app/cards.js",
    "cauta": "/app/cauta.js",
    "leaga": "/app/leaga.js",
    "pin": "/app/pin.js",
    "amprenta": "/app/amprenta.js",
    "porunci": "/app/porunci.js",
    "liber": "/app/liber.js",
    "luna": "/app/luna.js",
    "zi": "/app/zi.js",
    "fisa": "/app/fisa.js",
    "scrie": "/app/scrie.js",
    "cer": "/app/cer.js",
    "notif": "/app/notif.js",
}
TEL_JS = "/app/tel.js"
CSS = ("/app/tel.css", "/app/zi.css", "/app/fisa.css", "/app/scrie.css", "/app/cer.css")
# `seal.js` отдаёт раздел пациента: он общий у обоих адресов
FILES = {**dict.fromkeys(CSS, "text/css; charset=utf-8"), **dict.fromkeys((TEL_JS, *JS.values()), "text/javascript; charset=utf-8")}
HEADERS = {"Cache-Control": "no-store",
           "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                                      "manifest-src 'self'; worker-src 'self'; form-action 'none'; base-uri 'none'; "
                                      "frame-ancestors 'none'"}

_ICONS = {
    "back": "<path d='M14.5 5.5L8 12l6.5 6.5'/>",
    "check": "<path d='M5 12.5l4.5 4.5L19 7'/>",
    "day": "<rect x='3.5' y='5' width='17' height='15.5' rx='2.5'/><path d='M3.5 10h17M8.5 3v4M15.5 3v4'/>",
    "del": "<path d='M9 6h11v12H9l-6-6zM12.5 9.5l5 5M17.5 9.5l-5 5'/>",
    "finger": "<path d='M6 8.5a7 7 0 0 1 12.8 3.8c0 2-.1 3.6-.6 5.2M5 12.5c.2 2 .1 3.3-.5 4.7M8.5 20c1-2.2 1.2-4.5 1.2-7.2a2.5 2.5 0 0 1 5 0"
              "c0 2.8-.2 5.2-1.2 7.7M12 12.8c0 1.8-.1 3.5-.5 5'/>",
    "nonet": "<path d='M3 9.5a14 14 0 0 1 4.6-2.9M11 5.5A14 14 0 0 1 21 9.5M6.2 13a9 9 0 0 1 3.6-2.2M14.5 11a9 9 0 0 1 3.3 2"
             "M9.5 16.4a4 4 0 0 1 5 0M12 20h.1M4 4l16 16'/>",
    "lock": "<rect x='5' y='11' width='14' height='9.5' rx='2'/><path d='M8 11V8a4 4 0 0 1 8 0v3'/>",
    "trash": "<path d='M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13M10 11v5.5M14 11v5.5'/>",
    "go": "<path d='M9 5.5l6.5 6.5L9 18.5'/>",
    "list": "<path d='M9 6h11M9 12h11M9 18h11M4.5 6h.1M4.5 12h.1M4.5 18h.1'/>",
    "doc": "<rect x='4' y='3.5' width='16' height='17' rx='2.5'/><path d='M8 9h8M8 13h8M8 17h5'/>",
    "grid": "<rect x='3.5' y='4' width='17' height='16' rx='2'/><path d='M9.2 4v16M14.8 4v16M3.5 9.5h17'/>",
    "warn": "<path d='M12 4.5L21 19.5H3zM12 10.5v4M12 17h.1'/>",
    "move": "<path d='M4 8.5h15M15.5 5L19 8.5 15.5 12M20 15.5H5M8.5 12L5 15.5 8.5 19'/>",
    "noshow": "<circle cx='12' cy='12' r='8'/><path d='M6.5 6.5l11 11'/>",
    **{k: views._ICO[k] for k in ("dots", "clock", "x", "call", "user", "bell", "search", "plus", "building", "key", "inbox", "globe")},
}
_SPRITE = ("<svg hidden aria-hidden='true'>" + "".join(f"<symbol id='i-{k}' viewBox='0 0 24 24'>{v}</symbol>" for k, v in _ICONS.items())
           + "</svg>")


def assets() -> list[str]:
    """Адреса всего, без чего телефон не откроется: их хранит `sw-zi.js`."""
    return [catalog_page.asset_url(p) for p in (*FILES, catalog_page.SEAL_JS)]


def page() -> str:
    esc, url, t = catalog_page.esc, catalog_page.asset_url, tel_text.T
    data = {"t": json.dumps(t, ensure_ascii=False, separators=(",", ":")), "ios": "1" if phones.IOS_REZ else "0", "home": HOME, "link": LEAGA,
            "sw": SW_PATH, "cont": config.BASE_URL + "/cont", "seal": url(catalog_page.SEAL_JS), "push": push.public_key(), **{k: url(p) for k, p in JS.items()}}
    icon = pwa.ICON_PATH
    return ("<!doctype html><html lang='ro'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
            f"<title>{esc(t['Z20/2'])}</title><link rel='manifest' href='{MANIFEST_PATH}'><meta name='theme-color' content='#ffffff'>"
            "<meta name='mobile-web-app-capable' content='yes'><meta name='format-detection' content='telephone=no'>"
            f"<meta name='apple-mobile-web-app-title' content='{esc(t['Z20'])}'>"
            f"<link rel='icon' href='{icon.format(key='32')}'><link rel='apple-touch-icon' href='{icon.format(key='180')}'>"
            + "".join(f"<link rel='stylesheet' href='{url(p)}'>" for p in CSS)
            + f"<script type='module' src='{url(TEL_JS)}'></script></head>"
            f"<body{''.join(f' data-{k}={chr(39)}{esc(v)}{chr(39)}' for k, v in data.items())}>{_SPRITE}<div id='app'>"
            f"<main class='pg late'><p>{esc(t['L14'])}</p></main></div></body></html>")
