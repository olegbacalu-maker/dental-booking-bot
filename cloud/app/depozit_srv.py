"""Служба второго сервера: двери `depozit.py` по сети, только для запросов с подписью облака. Один процесс: принятые числа — в памяти."""
from __future__ import annotations

import hmac
import logging
import re
import time

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from starlette.requests import ClientDisconnect

from . import config, depozit
from . import depozit_net as net

log = logging.getLogger("cloud.depozit")

FRESH = 60_000_000              # мкс: подпись старше и новее не годится
DOORS = {"put": depozit.put, "get": depozit.get, "rows": depozit.rows, "erase": depozit.erase, "files": depozit.files}
WRITES = ("put", "erase")
_UNIC = re.compile(r"[0-9a-f]{32}")
_ORA = re.compile(r"[0-9]{16}")
HTTP = {"semn": 403, "ora": 403, "repetat": 409, "ocupat": 503, "oprit": 503, "lipsa": 404, "stricat": 500, "prea_mare": 413, "cerere": 400}


class Paza:
    """Кого пускать: подпись, время, неповторимость, порядок записей одной копии."""

    def __init__(self, key: str, born: int):
        # числа, принятые прежним процессом, забыты вместе с ним: подписанное до старта не принимается вовсе
        self.key, self.born = key, born
        self._seen: dict[str, int] = {}
        self._last: dict[str, int] = {}
        self._busy: set[str] = set()

    def refuz(self, method: str, path: str, head, body: bytes, now: int) -> str:
        """Слово отказа или ''; принятое число запомнено."""
        loc, ora, unic, mark = (head.get(x, "") for x in (net.LOC, net.ORA, net.UNIC, net.SEMN))
        if not _UNIC.fullmatch(unic) or not _ORA.fullmatch(ora):
            return "semn"
        if not hmac.compare_digest(net.semn(self.key, method, path, loc, ora, unic, body).encode(), mark.encode("utf-8", "replace")):
            return "semn"
        at = int(ora)
        if abs(now - at) > FRESH or at < self.born:
            return "ora"
        self._seen = {k: t for k, t in self._seen.items() if now - t <= FRESH}
        if unic in self._seen:
            return "repetat"
        self._seen[unic] = at
        return ""

    def intra(self, loc: str, ora: int, now: int) -> bool:
        """Начать запись копии: одну за раз и не раньше уже принятой — задержавшаяся в сети пачка вернула бы стёртую карточку."""
        self._last = {k: t for k, t in self._last.items() if now - t <= FRESH}
        if loc in self._busy or ora <= self._last.get(loc, 0):
            return False
        self._last[loc] = ora
        self._busy.add(loc)
        return True

    def iesi(self, loc: str) -> None:
        self._busy.discard(loc)


def _now() -> int:
    return time.time_ns() // 1_000


def _json(status: int, data) -> Response:
    return Response(net.impacheteaza(data), status_code=status, media_type="application/json", headers={"Cache-Control": "no-store"})


def _no(code: str) -> Response:
    return _json(HTTP[code], {"code": code})


if len(config.DEPOZIT_SECRET) < net.KEY_MIN:
    raise RuntimeError(f"DP_DEPOZIT_SECRET: нужно не меньше {net.KEY_MIN} знаков")
paza = Paza(config.DEPOZIT_SECRET, _now())
app = FastAPI(title="DentPilot depozit", docs_url=None, redoc_url=None, openapi_url=None)


async def _body(request: Request) -> bytes | None:
    raw = bytearray()
    async for part in request.stream():
        raw += part
        if len(raw) > net.BODY_MAX:
            return None
    return bytes(raw)


@app.get("/health")
def health() -> JSONResponse:
    return JSONResponse({"ok": True})


@app.post(net.PREFIX + "{op}")
async def door(op: str, request: Request) -> Response:
    """[аргументы двери] → {got} или {code}; копию называет заголовок."""
    try:
        body = await _body(request)
    except ClientDisconnect:
        return _no("cerere")
    if body is None:
        return _no("prea_mare")
    if why := paza.refuz(request.method, request.url.path, request.headers, body, _now()):
        log.warning("depozit: refused, %s", why)
        return _no(why)
    loc, ora = request.headers.get(net.LOC, ""), int(request.headers[net.ORA])
    try:
        args = net.despacheteaza(body)
    except ValueError:
        return _no("cerere")
    if op not in DOORS or not isinstance(args, list):
        return _no("cerere")
    if op in WRITES and not paza.intra(loc, ora, _now()):
        return _no("ocupat")
    try:
        got = await run_in_threadpool(DOORS[op].aici, *([loc] if op != "files" else []), *args)
    except depozit.Lipsa:
        return _no("lipsa")
    except depozit.Stricat:
        return _no("stricat")
    except depozit.Oprit:
        return _no("oprit")
    except (TypeError, ValueError, KeyError, AttributeError) as e:
        log.error("depozit: bad request, %s", type(e).__name__)
        return _no("cerere")
    finally:
        if op in WRITES:
            paza.iesi(loc)
    return _json(200, {"got": got})
