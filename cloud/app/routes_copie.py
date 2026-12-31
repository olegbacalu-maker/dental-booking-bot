"""Двери копии: `/v1/app/copy/*` программе по токену, `/app/api/copy/*` телефону по куке; закрыты, пока `phones.ON` выключен."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from . import auth, copii, db, depozit, fleet, phones, plicuri, poarta, web

BUSY_MAX = 12                   # вызовов хранилища разом: повисшее не займёт весь пул потоков, и `take` ответит
_busy = 0
_writes: set[str] = set()     # клиники, чья пачка сейчас пишется


async def _on() -> None:
    # 404 без `code` программа понимает как «сервер прежний»
    if not phones.ON:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(_on)])


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _json(got: tuple[int, dict]) -> Response:
    return JSONResponse(got[1], status_code=got[0], headers={"Cache-Control": "no-store"})


async def _ask(act, *args):
    """Вызов хранилища; счётчик трогает только цикл событий, замка ему не нужно."""
    global _busy
    if _busy >= BUSY_MAX:
        raise depozit.Oprit("busy")
    _busy += 1
    try:
        return await run_in_threadpool(act, *args)
    finally:
        _busy -= 1


async def _alone(cid: str, act, *args):
    """Пачки клиники — по одной: повисшая после следующей вернула бы стёртую карточку."""
    if cid in _writes:
        raise depozit.Oprit("busy")
    _writes.add(cid)
    try:
        return await act(*args)
    finally:
        _writes.discard(cid)


# ---------- программа ----------


def _token(request: Request) -> str:
    head = request.headers.get("authorization", "")
    return head[7:].strip() if head[:7].lower() == "bearer " else ""


def _clinic(request: Request) -> tuple[str, tuple[int, dict] | None]:
    """(номер клиники, None) по токену программы или ('', отказ)."""
    token = _token(request)
    if not token:
        return "", (401, {"ok": False, "code": "token_missing"})
    if (no := poarta.program(token, web.ip(request))) is not None:
        return "", no
    with db.connect(immediate=True) as con:
        c = con.execute("SELECT id FROM clinics WHERE renew_token=? AND renew_token<>''", (token,)).fetchone()
        if c is None:
            return "", (401, {"ok": False, "code": "token_unknown"})
        fleet.touch(con, c["id"], fleet.from_request(request))
    return c["id"], None


async def _body(request: Request, most: int) -> tuple[dict | None, tuple[int, dict] | None]:
    raw = await plicuri.read(request, most)
    body = plicuri.body_of(raw) if raw is not None else None
    return body, None if body is not None else plicuri.answer("too_big" if raw is None else "bad_json")


@router.post("/v1/app/copy/put")
async def copy_put(request: Request) -> Response:
    """{kid, gen, cards, del, puls} → {done, refuz, cur, epoca}: `done` — карточка на диске хранилища."""
    cid, no = await run_in_threadpool(_clinic, request)
    if no is None and (left := copii.slow_put(cid)):
        no = copii.refuse("slow_down", peste=left)
    if no is not None:
        return _json(no)
    body, no = await _body(request, copii.PUT_BODY)
    if no is not None:
        return _json(no)
    pack, no = await run_in_threadpool(copii.pachet, body)
    if no is not None:
        return _json(no)
    try:
        return _json(await _alone(cid, _write, cid, _token(request), body.get("kid"), pack))
    except depozit.Oprit:
        return _json(copii.refuse("depozit_off"))


async def _write(cid: str, token: str, kid, pack: dict) -> tuple[int, dict]:
    def before():
        with db.connect(immediate=True) as con:
            c = con.execute("SELECT * FROM clinics WHERE id=? AND renew_token=?", (cid, token)).fetchone()
            if c is None:       # пока тело ехало, токен сняли
                return None, (401, {"ok": False, "code": "token_unknown"})
            return copii.voie(con, c, kid, _now(), pack["gen"])

    row, no = await run_in_threadpool(before)
    if no is not None:
        return no
    def move() -> None:
        with db.connect(immediate=True) as con:
            copii.alt_loc(con, cid, row["loc"])

    try:
        got = await _ask(depozit.put, row["loc"], pack["drop"], pack["cards"], copii.stiut(row), copii.COPY_MAX)
    except depozit.Stricat:
        await run_in_threadpool(move)
        await _sweep()
        raise

    def after() -> bool:
        with db.connect(immediate=True) as con:
            return copii.primit(con, cid, row["loc"], pack["gen"], got, _now())

    if not await run_in_threadpool(after):
        await _sweep()
        return copii.refuse("opt_off")
    return copii.chitanta(pack, got)


async def _sweep() -> None:
    try:
        await _ask(copii.curata)
    except (depozit.Oprit, sqlite3.Error):
        pass                    # доберёт ежечасная задача


@router.post("/v1/app/copy/list")
async def copy_list(request: Request) -> Response:
    """{kid, dupa} → {rand:[[id, fp, g]], urm}: что лежит на сервере; файла нет — пусто, программа пришлёт всё."""
    cid, no = await run_in_threadpool(_clinic, request)
    body, no = await _body(request, plicuri.BODY_MAX) if no is None else (None, no)
    if no is not None:
        return _json(no)
    after = body.get("dupa") or ""
    if after and not plicuri.id_ok(after):
        return _json(plicuri.answer("bad_json"))

    def before():
        with db.connect() as con:
            return copii.voie(con, web.clinic(con, cid), body.get("kid"), _now())

    row, no = await run_in_threadpool(before)
    if no is not None:
        return _json(no)
    try:
        rand, urm = await _ask(depozit.rows, row["loc"], after, copii.ROWS_MAX)
    except depozit.Lipsa:
        rand, urm = [], ""
    except depozit.Oprit:
        return _json(copii.refuse("depozit_off"))
    return _json((200, {"ok": True, "rand": rand, "urm": urm}))


@router.post("/v1/app/copy/stare")
async def copy_stare(request: Request) -> Response:
    """{kid, stare, n, total} → {stare}; `se_sterge` в ответе — файл ещё не стёрт, сервер доделает сам."""
    cid, no = await run_in_threadpool(_clinic, request)
    body, no = await _body(request, plicuri.BODY_MAX) if no is None else (None, no)
    if no is not None:
        return _json(no)

    def act() -> tuple[int, dict]:
        with db.connect(immediate=True) as con:
            return copii.stare(con, web.clinic(con, cid), body, _now())

    status, data = await run_in_threadpool(act)
    if status == 200 and data["stare"] in (copii.SE_STERGE, copii.PRIMA):
        await _sweep()

        def look() -> str:
            with db.connect() as con:
                return copii.acum(con, cid)
        data["stare"] = await run_in_threadpool(look)
    return _json((status, data))


# ---------- телефон ----------


@router.get("/app/api/copy/cur")
async def copy_cur(request: Request, tel: str = "") -> Response:
    """→ {cur, puls, chei, epoca, prog_at, stare, v} — всегда с телом: час связи программы нужен и без изменений."""
    secret, ip = auth.phone_secret(request), web.ip(request)
    if (no := phones.oprit(ip, secret, tel)) is not None:
        return _json(no)

    def look() -> tuple[int, dict]:
        with db.connect() as con:
            if (no := phones.prag(con, secret, tel, ip, _now())) is not None:
                return no
            return copii.cur(con, secret, tel, _now())
    return _json(await run_in_threadpool(look))


@router.post("/app/api/copy/get")
async def copy_get(request: Request) -> Response:
    """{tel, have:[[id, rev]], want:[id]} → {cards, gone, cur, rest}: чужое и несуществующее — одно и то же `gone`."""
    secret, ip = auth.phone_secret(request), web.ip(request)
    if (no := phones.oprit(ip, secret, "")) is not None:
        return _json(no)
    raw = await plicuri.read(request, copii.GET_BODY)
    if raw is None:
        poarta.gresit(ip)
        return _json(copii.refuse("too_big"))
    body = plicuri.body_of(raw)
    asked, tel = (copii.cerut(body), body.get("tel")) if body is not None else (None, None)
    if asked is None or not isinstance(tel, str):
        poarta.gresit(ip)
        return _json(copii.refuse("unknown"))
    if (no := phones.oprit(ip, secret, tel)) is not None:
        return _json(no)

    def look():
        with db.connect() as con:
            if (no := phones.prag(con, secret, tel, ip, _now())) is not None:
                return None, None, None, no
            phone, row, no = copii.telefon(con, secret, tel, _now())
            return (phone, copii.metki(con, phone), row, None) if no is None else (None, None, None, no)

    phone, marks, row, no = await run_in_threadpool(look)
    if no is not None:
        return _json(no)
    try:
        got = await _ask(depozit.get, row["loc"], asked, marks, copii.stiut(row), copii.REPLY_MAX)
    except depozit.Oprit:
        return _json(copii.refuse("depozit_off"))

    def count():
        with db.connect(immediate=True) as con:
            return copii.masoara(con, phone, got, _now())
    if got["cards"]:
        got, no = await run_in_threadpool(count)
        if no is not None:
            return _json(no)
    return _json(await run_in_threadpool(copii.raspuns, got, row["stare"]))
