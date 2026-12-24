"""Пробная страница `/app/proba`: что живой телефон делает с ключом, памятью и адресом запуска значка."""
from __future__ import annotations

import base64
import hashlib
import json

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, Response

from . import pwa

router = APIRouter()

PATH = "/app/proba"
MANIFEST_PATH = PATH + "/manifest.webmanifest"
SCRIPT_PATH = PATH + "/proba.js"

MANIFEST = {
    "id": PATH,
    "name": "Проба DentPilot",
    "short_name": "Проба",
    # хвост отличает запуск по манифесту от запуска тем адресом, с которого значок ставили
    "start_url": PATH + "?start=1",
    "scope": PATH,
    "display": "standalone",
    "lang": "ru",
    "dir": "ltr",
    "theme_color": pwa.COLOR,
    "background_color": "#ffffff",
    "icons": pwa.MANIFEST["icons"],
}

_CSS = """*{box-sizing:border-box}
body{margin:0;padding:16px 16px 40px;font:18px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#17202a;
background:#eef3f4}
main{max-width:560px;margin:0 auto}
h1{font-size:22px;margin:0 0 12px}
section{background:#fff;border-radius:14px;padding:14px 16px;margin:0 0 12px}
h2{font-size:16px;font-weight:600;color:#52616b;margin:0 0 4px}
.big{font-size:26px;font-weight:700;line-height:1.2;overflow-wrap:anywhere}
main>section:first-of-type{position:sticky;top:0;border:2px solid #0b6f61}
#next{font-size:20px;font-weight:600;line-height:1.35}
.big[data-k=ok]{color:#0b6b3a}
.big[data-k=no]{color:#a3401a}
p{margin:6px 0 0;overflow-wrap:anywhere}
button{display:block;width:100%;min-height:52px;margin:12px 0 0;border:0;border-radius:12px;background:#0b6f61;color:#fff;
font-family:inherit;font-size:18px;font-weight:600;line-height:1.2}
button:disabled{background:#5d6b73}
button:focus-visible{outline:3px solid #17202a;outline-offset:2px}
[hidden]{display:none}
textarea{width:100%;height:220px;margin:12px 0 0;padding:10px;border:1px solid #7b8a93;border-radius:10px;
font:14px/1.4 ui-monospace,Menlo,Consolas,monospace}
"""


def _section(title: str, key: str, more: str = "") -> str:
    return (f"<section><h2>{title}</h2><div class='big' id='{key}'>проверяю…</div>"
            f"<p id='{key}-more'></p>{more}</section>")


PAGE = (
    "<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
    "<meta name='viewport' content='width=device-width,initial-scale=1'>"
    "<meta name='robots' content='noindex,nofollow'><title>Проба DentPilot</title>"
    f"<link rel='manifest' href='{MANIFEST_PATH}'><meta name='theme-color' content='{pwa.COLOR}'>"
    f"<link rel='icon' type='image/png' sizes='32x32' href='{pwa.ICON_PATH.format(key='32')}'>"
    f"<link rel='apple-touch-icon' href='{pwa.ICON_PATH.format(key='180')}'>"
    "<meta name='apple-mobile-web-app-title' content='Проба'>"
    f"<style>{_CSS}</style></head><body><main><h1>Проба телефона</h1>"
    "<noscript><section><div class='big'>Скрипты в браузере выключены: проба не работает</div></section></noscript>"
    + _section("Что сделать сейчас / Ce faceți acum", "next")
    + _section("Где открыто", "place")
    + _section("Адрес", "url")
    + _section("Метка", "mark", "<button type='button' id='mark-set'>Поставить метку / Pune semnul</button>")
    + _section("Ключ", "key", "<button type='button' id='key-make' hidden>Создать ключ / Creează cheia</button>")
    + _section("Просьба не стирать память", "persist")
    + _section("Шифрование", "crypto")
    + "<section><h2>Итог для отправки</h2><button type='button' id='copy' disabled>Скопировать всё / Copiază tot</button>"
      "<p id='copy-said' role='status'></p>"
      "<textarea id='report' readonly aria-label='Итог текстом'></textarea></section>"
    + f"</main><script src='{SCRIPT_PATH}'></script></body></html>")

_CSS_HASH = base64.b64encode(hashlib.sha256(_CSS.encode("utf-8")).digest()).decode("ascii")
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": f"default-src 'none'; script-src 'self'; style-src 'sha256-{_CSS_HASH}'; "
                               "img-src 'self'; manifest-src 'self'; form-action 'none'; base-uri 'none'; "
                               "frame-ancestors 'none'",
}
_FILE = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}


@router.get(PATH, response_class=HTMLResponse)
def proba_page() -> Response:
    return HTMLResponse(PAGE, headers=HEADERS)


@router.get(MANIFEST_PATH)
def proba_manifest() -> Response:
    return Response(json.dumps(MANIFEST, ensure_ascii=False, indent=1), media_type="application/manifest+json",
                    headers=_FILE)


@router.get(SCRIPT_PATH)
def proba_script() -> Response:
    return Response((pwa.ASSETS / "proba.js").read_bytes(), media_type="text/javascript", headers=_FILE)
