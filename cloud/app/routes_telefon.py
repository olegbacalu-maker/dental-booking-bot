"""Адреса телефона сотрудника: кука телефона и ничего кроме; закрыты, пока `phones.ON` выключен."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from . import auth, config, copii, db, phones, plicuri, poarta, porunci, push, trial, web

LINK_PER_HOUR = 120             # кодов подключения, набранных с одного адреса
_links = poarta.Lista()


async def _on() -> None:
    if not phones.ON:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(_on)])


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _json(got: tuple[int, dict], secret: str = "") -> Response:
    resp = JSONResponse(got[1], status_code=got[0], headers={"Cache-Control": "no-store"})
    if secret:
        resp.set_cookie(auth.PHONE_COOKIE, auth.phone_cookie(secret), max_age=auth.PHONE_TTL, httponly=True, samesite="lax",
                        secure=config.SECURE_COOKIES, path="/")
    return resp


async def _body(request: Request, most: int = phones.BODY_MAX) -> tuple[dict | None, tuple[int, dict]]:
    """Тело POST целиком и только со своей страницы; None — и отказ рядом."""
    if not auth.same_origin_post(request):
        return None, phones.refuse("unknown")
    raw = await plicuri.read(request, most)
    return plicuri.body_of(raw) if raw is not None else None, phones.refuse("too_big" if raw is None else "unknown")


def _tel(body: dict) -> str:
    tel = body.get("tel") or body.get("phone")
    return tel if isinstance(tel, str) else ""


async def _run(request: Request, vede, act, half: bool = False) -> tuple[int, dict]:
    """Общее у POST телефона. `vede` отвечает простым чтением; None — писать есть что, и `act` проверяет всё ещё раз под замком."""
    secret, ip = auth.phone_secret(request), web.ip(request)
    if (no := phones.oprit(ip, secret, "")) is not None:
        return no
    body, no = await _body(request)
    if body is None:
        poarta.gresit(ip)
        return no
    if (no := phones.oprit(ip, secret, _tel(body))) is not None:
        return no

    def look(con) -> tuple[int, dict] | None:
        if (no := phones.prag(con, secret, _tel(body), ip, _now(), half)) is not None:
            return no
        return vede(con, body, secret, _now()) if secret else phones.fara(con, body.get("tel") or body.get("phone"))
    return await run_in_threadpool(_scrie, look, lambda con: act(con, body, secret, _now()))


def _scrie(look, act) -> tuple[int, dict]:
    """Отказ — без замка записи: такой запрос пришлёт кто угодно."""
    with db.connect() as con:
        no = look(con)
    if no is not None:
        return no
    with db.connect(immediate=True) as con:
        return act(con)


def _al_lui(con, body: dict, secret: str, now: datetime) -> tuple[int, dict] | None:
    return phones.strain(con, secret, body.get("tel"), now)


async def _citeste(request: Request, tel: str, citit) -> tuple[int, dict]:
    """Дверь, которая ничего не пишет: те же пределы, `citit(con, secret, now)`."""
    secret, ip = auth.phone_secret(request), web.ip(request)
    if (no := phones.oprit(ip, secret, tel)) is not None:
        return no

    def work() -> tuple[int, dict]:
        with db.connect() as con:
            no = phones.prag(con, secret, tel, ip, _now())
            return citit(con, secret, _now()) if no is None else no
    return await run_in_threadpool(work)


# ---------- подключение ----------


def _incearca(ip: str, lid: str) -> tuple[int, dict] | None:
    left = poarta.legatura(ip, poarta.nume("link", lid))
    return phones.refuse("slow_down", peste=left) if left else None


def _a_lui(lid: str, ip: str, code: str | None) -> None:
    """Запомнить исход: начатую попытку пределы чужих больше не держат."""
    who = poarta.nume("link", lid)
    if code != "gone":
        poarta.tine(who)
        return
    if not poarta.stiut(who):
        poarta.legatura_straina(ip)
    poarta.uita(who)


async def _link(request: Request, act) -> Response:
    """Дверь начатой попытки: {lid, key, …}."""
    ip = web.ip(request)
    body, no = await _body(request)
    if body is None:
        no = phones.oprit(ip, "", "") or no
        poarta.gresit(ip)
        return _json(no)
    lid = body.get("lid") if isinstance(body.get("lid"), str) else ""
    if (no := _incearca(ip, lid)) is not None:
        return _json(no)

    def look(con) -> tuple[int, dict] | None:
        no = phones.straina(con, body, _now())
        _a_lui(lid, ip, no and no[1]["code"])
        return no
    return _json(await run_in_threadpool(_scrie, look, lambda con: act(con, body, _now())))


@router.post("/app/api/link/start")
async def tel_link_start(request: Request) -> Response:
    """{code, touch} → {lid, key, clinic, name, kid, pk, until}; `key` — секрет попытки, он же станет входом."""
    ua, ip, secret = request.headers.get("user-agent", ""), web.ip(request), auth.phone_secret(request)
    at = trial.bucket(ip)
    if phones.over(_links, at, LINK_PER_HOUR):
        return _json(phones.refuse("slow_down"))
    # до тела: задержанные тела прошли бы предел все разом
    phones.note(_links, at)
    body, no = await _body(request)
    who = poarta.nume("cod", phones.curat((body or {}).get("code")))
    if left := poarta.cod(ip, who):
        return _json(phones.refuse("slow_down", peste=left))
    if body is None:
        return _json(no)
    got = await run_in_threadpool(_scrie, lambda con: phones.cod(con, body, ua, ip, _now())[2],
                                  lambda con: phones.link_start(con, body, ua, secret, ip, _now()))
    if got[0] == 200:
        poarta.uita(who)
        poarta.tine(poarta.nume("link", got[1]["lid"]))
    return _json(got)


@router.post("/app/api/link/key")
async def tel_link_key(request: Request) -> Response:
    """{lid, key, pk, com}: открытый ключ телефона и обязательство на его число."""
    return await _link(request, lambda con, body, now: phones.link_key(con, body, now))


@router.post("/app/api/link/open")
async def tel_link_open(request: Request) -> Response:
    """{lid, key, nt}: телефон раскрывает число, на которое обязался."""
    return await _link(request, lambda con, body, now: phones.link_open(con, body, now))


@router.post("/app/api/link/yes")
async def tel_link_yes(request: Request) -> Response:
    """{lid, key, yes}: человек сравнил цифры на телефоне."""
    return await _link(request, lambda con, body, now: phones.link_yes(con, body, now))


@router.get("/app/api/link/{lid}")
async def tel_link_wait(request: Request, lid: str, x_link_key: str = Header("")) -> Response:
    """→ {step, nc, yes, phone, clinic}; после «да» с обеих сторон ответ ставит куку, в базу не пишет."""
    ip, cookie = web.ip(request), auth.phone_secret(request)
    if (no := _incearca(ip, lid)) is not None:
        return _json(no)

    def work() -> tuple[int, dict, str]:
        with db.connect() as con:
            return phones.link_wait(con, lid, x_link_key, cookie, _now())
    status, data, secret = await run_in_threadpool(work)
    _a_lui(lid, ip, data.get("code"))
    if secret:
        phones.tine(secret, data["phone"])
    return _json((status, data), secret)


# ---------- поручения ----------


@router.post("/app/api/porunci")
async def tel_porunca(request: Request) -> Response:
    return _json(await _run(request, lambda con, body, secret, now: porunci.refuz(con, secret, body, now),
                            lambda con, body, secret, now: porunci.primeste(con, secret, body, now)))


@router.post("/app/api/porunci/stare")
async def tel_porunci_stare(request: Request) -> Response:
    if (no := phones.oprit(web.ip(request), auth.phone_secret(request), "")) is not None:
        return _json(no)
    body, no = await _body(request, porunci.STARE_BODY)
    if body is None:
        poarta.gresit(web.ip(request))
        return _json(no)
    return _json(await _citeste(request, _tel(body), lambda con, secret, now: porunci.stare(con, secret, body, now)))


@router.post("/app/api/porunci/seen")
async def tel_porunca_seen(request: Request) -> Response:
    return _json(await _run(request, _al_lui, lambda con, body, secret, now: porunci.aratat(con, secret, body, now)))


# ---------- телефон ----------


@router.post("/app/api/phone/push")
async def tel_push(request: Request) -> Response:
    """{endpoint, keys:{p256dh, auth}, auto}: подписка всем клиникам телефона; `auto` — сверка, выключенное не включает."""
    session = auth.current_session(request)

    def vede(con, body, secret, now):
        if push.fields(body) is None or not push.enabled():
            return phones.refuse("unknown")
        return None if phones.mine(con, secret, now) else phones.fara(con, body.get("phone"))

    def act(con, body, secret, now):
        sub = push.fields(body)
        if sub is None or not push.enabled():
            return phones.refuse("unknown")
        on = phones.subscribe(con, secret, *sub, now, known=body.get("auto") is True)
        if on and session:
            push.resync(con, *session, *sub)
        return (200, {"ok": True, "on": on}) if on or phones.mine(con, secret, now) else phones.fara(con, body.get("phone"))
    return _json(await _run(request, vede, act))


@router.post("/app/api/phone/push/off")
async def tel_push_off(request: Request) -> Response:
    """→ {keep}: подписка браузера ещё нужна кабинету, снимать её нельзя."""
    session = auth.current_session(request)

    def vede(con, _body, secret, now):
        keep = push.shared(con, phones.endpoint(con, secret, now), session)
        return None if phones.mine(con, secret, now) or phones.abonat(con, secret) else (200, {"ok": True, "keep": keep})

    def act(con, _body, secret, now):
        keep = push.shared(con, phones.endpoint(con, secret, now), session)
        phones.unsubscribe(con, secret)
        return 200, {"ok": True, "keep": keep}
    return _json(await _run(request, vede, act))


@router.post("/app/api/phone/off")
async def tel_off(request: Request) -> Response:
    """{phone} → {left, keep}: отключить этот телефон от клиники; программа узнает на ближайшем заборе."""
    session = auth.current_session(request)

    def vede(con, body, secret, now):
        return None if phones.pick(phones.mine(con, secret, now), body.get("phone")) is not None else phones.fara(con, body.get("phone"))

    def act(con, body, secret, now):
        at = phones.endpoint(con, secret, now)
        status, data = phones.leave(con, secret, body.get("phone"), now)
        return status, data if status != 200 else {**data, "keep": push.shared(con, at, session) or phones.subscribed(con, secret, now)}
    got = await _run(request, vede, act)
    resp = _json(got)
    if got[1].get("left") == 0:
        # кука с `__Host-` снимается только с `Secure`: без него браузер ответ пропустит
        resp.delete_cookie(auth.PHONE_COOKIE, path="/", secure=config.SECURE_COOKIES, httponly=True, samesite="lax")
    return resp


# ---------- половина PIN и связка ключей ----------


@router.post("/app/api/half/set")
async def tel_half_set(request: Request) -> Response:
    return _json(await _run(request, _al_lui, lambda con, body, secret, now: phones.half_set(con, secret, body, now), half=True))


@router.post("/app/api/half/open")
async def tel_half_open(request: Request) -> Response:
    got = await _run(request, _al_lui, lambda con, body, secret, now: phones.half_open(con, secret, body, now), half=True)
    return _json(got, auth.phone_secret(request) if got[0] == 200 else "")


@router.post("/app/api/half/drop")
async def tel_half_drop(request: Request) -> Response:
    return _json(await _run(request, _al_lui, lambda con, body, secret, now: phones.half_drop(con, secret, body, now), half=True))


@router.get("/app/api/chei")
async def tel_chei(request: Request, tel: str = "", have: int = 0) -> Response:
    """→ {seq, s, enc, ct} — связка ключей новее `have`; новее нет — 204."""
    status, data = await _citeste(request, tel, lambda con, secret, now: copii.chei(con, secret, tel, have, now))
    return _json((status, data)) if status != 204 else Response(status_code=204, headers={"Cache-Control": "no-store"})
