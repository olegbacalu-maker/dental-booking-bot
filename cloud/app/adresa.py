"""Что отвечает на адресе приложения (`TEL_URL`), а что на остальных, и чей запрос берут `/app/api/*` телефона."""
# у адреса своё хранилище и кэш браузера: скрипт кабинета, админки и страницы пациента до телефона не достаёт. Кука
# же ходит между поддоменами одного сайта, поэтому источник запроса проверяется здесь
from __future__ import annotations

import re
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse, RedirectResponse

from . import config, phones

HOME = "/app/zi"
LOCAL = ("127.0.0.1", "localhost")      # стенд и наборы: видно всё
# страницы, скрипты и стили телефона: на его адресе открыто только это, на прочих этого нет
PAGES = frozenset({
    HOME, "/app/leaga", "/app/rezervare", "/app/zi.webmanifest", "/app/sw-zi.js",
    *(f"/app/{n}.js" for n in ("tel", "tel-ui", "pin", "amprenta", "inel", "cards", "cauta", "store", "leaga", "zi", "fisa", "scrie",
                               "porunci", "liber", "cer", "rez-ui", "rezervare")),
    *(f"/app/{n}.css" for n in ("tel", "zi", "fisa", "scrie", "cer", "rezervare"))})
_API = re.compile(r"/app/api/(link|phone|half|chei|copy|porunci|rez)(/.*)?", re.S)
_BOTH = re.compile(r"/app/seal\.js|/aplicatie/icon-[a-z0-9-]+\.png")


def is_api(path: str) -> bool:
    return _API.fullmatch(path) is not None


def _host(raw: str) -> str:
    return (urlsplit("//" + raw).hostname or "").rstrip(".") if raw else ""


def _where(raw: str) -> tuple[bool, bool]:
    """(адрес телефона, свой компьютер) по заголовку Host; непонятный — ни то ни другое, как `cloud`."""
    try:
        host = _host(raw)
    except ValueError:
        return False, False
    return host == urlsplit(config.TEL_URL).hostname and host not in LOCAL, host in LOCAL


def open_at(raw_host: str, path: str) -> bool:
    """Есть ли такой адрес на этом хосте."""
    if "\n" in path:            # `$` в шаблоне маршрута пропускает перевод строки в конце, а списки ниже — нет
        return False
    tel, local = _where(raw_host)
    if local or _BOTH.fullmatch(path):
        return True
    return (path in PAGES or is_api(path)) == tel


def own(method: str, headers: Headers) -> bool:
    """Запрос к `/app/api/*` пришёл со страницы самого телефона."""
    local, origin = _where(headers.get("host", ""))[1], headers.get("origin")
    home = f"http://{headers.get('host', '')}" if local else config.TEL_URL
    if origin is not None and origin != home:
        return False
    if method in ("GET", "HEAD"):
        return headers.get("sec-fetch-site", "same-origin") == "same-origin"
    return origin is not None or local


class Adresa:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path, headers = scope["path"], Headers(scope=scope)
        host = headers.get("host", "")
        answer = self.app
        if _where(host)[0] and path == "/":
            answer = RedirectResponse(HOME, status_code=303)
        elif not open_at(host, path):
            answer = JSONResponse({"detail": "Not Found"}, status_code=404)      # как у несуществующего маршрута
        elif phones.ON and is_api(path) and not own(scope["method"], headers):
            status, data = phones.refuse("unknown")
            answer = JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})
        await answer(scope, receive, send)
