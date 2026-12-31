"""Служба второго сервера: двери `depozit.py` по сети, только для запросов с подписью облака. Один процесс: принятые числа — в памяти."""
from __future__ import annotations

import contextlib
import hmac
import logging
import os
import re
import secrets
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
BAZA = "baza"                   # файл рядом с копиями: номер базы облака, которой они принадлежат
HTTP = {"semn": 403, "ora": 403, net.ALTA: 403, "repetat": 409, "ocupat": 503, "oprit": 503, "lipsa": 404, "stricat": 500, "prea_mare": 413, "cerere": 400}


class Paza:
    """Кого пускать: подпись, время, неповторимость, порядок записей одной копии."""

    def __init__(self, key: str, born: int):
        # числа, принятые прежним процессом, забыты вместе с ним: подписанное до старта не принимается вовсе
        self.key, self.born = key, born
        self._prag = 0              # что старше, забыто и поэтому уже не принимается: часы могли прыгнуть вперёд и вернуться
        self._seen: dict[str, int] = {}
        self._last: dict[str, int] = {}
        self._busy: set[str] = set()

    def refuz(self, method: str, path: str, head, body: bytes, now: int) -> str:
        """Слово отказа или ''; принятое число запомнено."""
        loc, baza, ora, unic, mark = (head.get(x, "") for x in (net.LOC, net.BAZA, net.ORA, net.UNIC, net.SEMN))
        if not _UNIC.fullmatch(unic) or not _UNIC.fullmatch(baza) or not _ORA.fullmatch(ora):
            return "semn"
        if not hmac.compare_digest(net.semn(self.key, method, path, loc, baza, ora, unic, body).encode(), mark.encode("utf-8", "replace")):
            return "semn"
        at = int(ora)
        if abs(now - at) > FRESH or at < max(self.born, self._prag):
            return "ora"
        self._prag = max(self._prag, now - FRESH)
        self._seen = {k: t for k, t in self._seen.items() if t >= self._prag}
        if unic in self._seen:
            return "repetat"
        self._seen[unic] = at
        return ""

    def intra(self, loc: str, ora: int) -> bool:
        """Начать запись копии: одну за раз и не раньше уже принятой — задержавшаяся в сети пачка вернула бы стёртую карточку."""
        self._last = {k: t for k, t in self._last.items() if t >= self._prag}
        # пока читали аргументы, забыть могли и более новую запись этой копии
        if loc in self._busy or ora < self._prag or ora <= self._last.get(loc, 0):
            return False
        self._last[loc] = ora
        self._busy.add(loc)
        return True

    def iesi(self, loc: str) -> None:
        self._busy.discard(loc)


def _baza() -> str:
    try:
        return (config.DEPOZIT / BAZA).read_text(encoding="ascii")
    except FileNotFoundError:
        return ""


def _pune_baza(nr: str, peste: bool) -> None:
    """Записать номер целиком или никак; `peste` — вместо прежнего."""
    config.DEPOZIT.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = config.DEPOZIT / f"{BAZA}.{secrets.token_hex(8)}"
    try:
        with tmp.open("w", encoding="ascii") as f:
            f.write(nr)
            f.flush()
            os.fsync(f.fileno())
        if peste:
            os.replace(tmp, config.DEPOZIT / BAZA)
        else:
            # вторая из двух первых баз своего номера не кладёт
            with contextlib.suppress(FileExistsError):
                os.link(tmp, config.DEPOZIT / BAZA)
    finally:
        tmp.unlink(missing_ok=True)


def _a_noastra(nr: str) -> bool:
    """Та ли это база, чьи копии здесь лежат; первая, кто пришла, становится ею."""
    if not _baza():
        _pune_baza(nr, False)
    return _baza() == nr


def baza(nr: str, muta: bool) -> dict:
    """Дверь команды `depozit-baza`: своя ли база и сколько копий; `muta` — отдать хранилище ей."""
    if muta:
        _pune_baza(nr, True)
    return {"a_ta": _baza() in ("", nr), "copii": len(depozit.files.aici())}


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
    if op not in (*DOORS, BAZA) or not isinstance(args, list):
        return _no("cerere")
    nr = request.headers[net.BAZA]
    try:
        if op == BAZA:
            return _json(200, {"got": await run_in_threadpool(baza, nr, args == [True])})
        if not await run_in_threadpool(_a_noastra, nr):
            log.warning("depozit: refused, %s", net.ALTA)
            return _no(net.ALTA)
    except (OSError, ValueError, depozit.Oprit) as e:
        log.error("depozit: %s", type(e).__name__)
        return _no("oprit")
    if op in WRITES and not paza.intra(loc, ora):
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
