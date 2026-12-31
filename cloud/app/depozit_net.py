"""Провод между облаком и вторым сервером, где лежат карточки: подпись запроса, упаковка, один вызов."""
from __future__ import annotations

import base64
import hmac
import json
import logging
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

from . import config, db

log = logging.getLogger("cloud.depozit")

DEPARTE = "2"                       # первая часть `copii.loc` у копии, которая лежит на втором сервере
PREFIX = "/depozit/"
SEMN, ORA, UNIC, LOC, BAZA = "X-Dp-Semn", "X-Dp-Ora", "X-Dp-Unic", "X-Dp-Loc", "X-Dp-Baza"
ALTA = "alta_baza"                  # отказ: второй сервер служит другой базе облака
KEY_MIN = 32                        # знаков секрета: короче — перебирается
BODY_MAX = 3 * 1024 * 1024          # пачка `copii.PUT_BODY` в этой упаковке; тот же предел в deploy/depozit/Caddyfile
REPLY_MAX = 8 * 1024 * 1024
_COD = re.compile(r"[a-z_]{1,20}")
TIMEOUT = 15.0                      # больше, чем `WAIT` и `WORK` хранилища: занятый файл отвечает своим словом, а не тишиной


class Tacere(Exception):
    """Второй сервер не ответил или отказал: слово отказа — в `code`."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def semn(key: str, method: str, path: str, loc: str, baza: str, ora: str, unic: str, body: bytes) -> str:
    """HMAC-SHA256 по способу, пути, копии, номеру базы, времени, случайному числу и телу."""
    head = "\n".join((method, path, loc, baza, ora, unic)).encode()
    return hmac.new(key.encode(), head + b"\n" + body, "sha256").hexdigest()


def impacheteaza(value) -> bytes:
    def odd(x):
        if isinstance(x, bytes):
            return {"$": base64.b64encode(x).decode("ascii")}
        if isinstance(x, (set, frozenset)):
            return sorted(x)
        raise TypeError(type(x).__name__)
    return json.dumps(value, default=odd, separators=(",", ":")).encode("ascii")


def despacheteaza(raw: bytes):
    """Обратно; кривое — ValueError."""
    return json.loads(raw, object_hook=lambda d: base64.b64decode(d["$"], validate=True) if d.keys() == {"$"} else d)


def neajuns(url: str, key: str) -> str:
    """Чем негодны адрес и секрет второго сервера; '' — годны."""
    try:
        at = urllib.parse.urlsplit(url)
        host = at.hostname or ""
    except ValueError:
        return "адрес не читается"
    if not host or at.path.strip("/") or at.query or at.fragment or "@" in at.netloc:
        return "нужен адрес без пути: https://<имя второго сервера>"
    if at.scheme != "https" and not (at.scheme == "http" and host in ("127.0.0.1", "localhost")):
        return "адрес не https"
    return "" if len(key) >= KEY_MIN else f"секрет короче {KEY_MIN} знаков"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


# прокси из окружения шифровкам не посредник, а переход увёл бы их на чужой адрес
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def baza() -> str:
    """Номер этой базы облака; едет в её резервной копии, поэтому восстановленная остаётся собой."""
    if not config.DB_PATH.exists():         # соединение завело бы пустую
        raise Tacere("fara_baza")
    ask = "SELECT value FROM schema_meta WHERE key='baza'"
    try:
        with db.connect() as con:
            row = con.execute(ask).fetchone()
        if row is None:
            with db.connect(immediate=True) as con:
                con.execute("INSERT OR IGNORE INTO schema_meta(key, value) VALUES('baza', ?)", (secrets.token_hex(16),))
                row = con.execute(ask).fetchone()
    except sqlite3.Error as e:
        log.error("depozit: %s", type(e).__name__)
        raise Tacere("fara_baza") from e
    return row[0]


def _cod(raw: bytes) -> str:
    try:
        said = json.loads(raw)
    except ValueError:
        return ""
    return said["code"] if isinstance(said, dict) and isinstance(said.get("code"), str) and _COD.fullmatch(said["code"]) else ""


def cere(op: str, loc: str, *args):
    """Один вызов хранилища по сети; любой сбой и любой отказ — `Tacere`."""
    if neajuns(config.DEPOZIT_URL, config.DEPOZIT_SECRET):
        log.error("depozit: second server not configured")
        raise Tacere("config")
    path, body, nr = PREFIX + op, impacheteaza(args), baza()
    ora, unic = str(time.time_ns() // 1_000), secrets.token_hex(16)
    req = urllib.request.Request(config.DEPOZIT_URL.rstrip("/") + path, data=body, method="POST", headers={
        "Content-Type": "application/json", LOC: loc, BAZA: nr, ORA: ora, UNIC: unic,
        SEMN: semn(config.DEPOZIT_SECRET, "POST", path, loc, nr, ora, unic, body)})
    try:
        with _OPENER.open(req, timeout=TIMEOUT) as r:
            raw = r.read(REPLY_MAX + 1)
        if len(raw) > REPLY_MAX:
            raise ValueError("reply")
        return despacheteaza(raw)["got"]
    except urllib.error.HTTPError as e:
        try:
            code = _cod(e.read(4096))
        except Exception:  # noqa: BLE001 — ответ оборвался: слова отказа нет
            code = ""
        log.error("depozit: second server refused, %s %s", e.code, code or "-")
        raise Tacere(code) from e
    # http.client бросает и не-OSError; чем бы вызов ни кончился, для копии это одно — хранилище молчит
    except Exception as e:  # noqa: BLE001
        log.error("depozit: second server silent, %s", type(e).__name__)
        raise Tacere("") from e
