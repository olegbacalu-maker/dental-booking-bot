"""Адреса телефона брони: подключение, часы, посылки, уведомления; кука телефона и ничего кроме; закрыты, пока `phones.ON` выключен."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response

from . import auth, catalog_page, config, contlink, copii, db, phones, plicuri, push, pwa, rez_page, rezervari, trial, web

LINK_PER_HOUR = 120             # запросов подключения с одного адреса: без куки каждый берёт замок записи
_links: dict[str, list[float]] = {}


def _on() -> None:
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


async def _run(request: Request, act, anon: bool = False) -> tuple[int, dict]:
    """Общее у POST: свой источник, тело целиком, одна транзакция; `act(con, body, secret, now)`."""
    if not auth.same_origin_post(request):
        return phones.refuse("unknown")
    secret = auth.phone_secret(request)
    raw = await plicuri.read(request, phones.BODY_MAX)
    body = plicuri.body_of(raw) if raw is not None else None
    if body is None:
        return phones.refuse("too_big" if raw is None else "unknown")

    def work() -> tuple[int, dict]:
        if not anon and not secret:         # без замка записи: такой запрос пришлёт кто угодно
            with db.connect() as con:
                return phones.fara(con, body.get("tel") or body.get("phone"))
        with db.connect(immediate=True) as con:
            return act(con, body, secret, _now())
    return await run_in_threadpool(work)


# ---------- страницы ----------


def _html(page: str) -> Response:
    return HTMLResponse(page, headers=rez_page.HEADERS)


@router.get(rez_page.LEAGA, response_class=HTMLResponse)
def leaga_page() -> Response:
    return _html(rez_page.leaga())


@router.get(rez_page.REZERVARE, response_class=HTMLResponse)
def rez_home(request: Request) -> Response:
    """Одна страница всем: чей телефон и подключён ли он, скрипт спрашивает сам."""
    got = auth.current_session(request)
    with db.connect() as con:
        acc = pwa.session(con, *got) if got else contlink.session(con, request)
    return _html(rez_page.rezervare(acc is not None))


@router.get(rez_page.CSS_PATH)
@router.get(rez_page.STORE_JS)
@router.get(rez_page.UI_JS)
@router.get(rez_page.LEAGA_JS)
@router.get(rez_page.REZ_JS)
def rez_static(request: Request) -> Response:
    """Адрес несёт отпечаток файла, прежний можно хранить."""
    path = request.url.path
    return Response(catalog_page.asset(path), media_type=rez_page.MEDIA[path],
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ---------- подключение ----------


async def _link(request: Request, act) -> Response:
    at = trial.bucket(web.ip(request))
    if phones.over(_links, at, LINK_PER_HOUR):
        return _json(phones.refuse("slow_down"))
    phones.note(_links, at)
    return _json(await _run(request, act, anon=True))


@router.post("/app/api/link/start")
async def tel_link_start(request: Request) -> Response:
    """{code, touch} → {lid, key, clinic, name, kid, pk, until}; `key` — секрет попытки, он же станет входом."""
    ua, ip = request.headers.get("user-agent", ""), web.ip(request)
    return await _link(request, lambda con, body, secret, now: phones.link_start(con, body, ua, secret, ip, now))


@router.post("/app/api/link/key")
async def tel_link_key(request: Request) -> Response:
    """{lid, key, pk, com}: открытый ключ телефона и обязательство на его число."""
    return await _link(request, lambda con, body, _secret, now: phones.link_key(con, body, now))


@router.post("/app/api/link/open")
async def tel_link_open(request: Request) -> Response:
    """{lid, key, nt}: телефон раскрывает число, на которое обязался."""
    return await _link(request, lambda con, body, _secret, now: phones.link_open(con, body, now))


@router.post("/app/api/link/yes")
async def tel_link_yes(request: Request) -> Response:
    """{lid, key, yes}: человек сравнил цифры на телефоне."""
    return await _link(request, lambda con, body, _secret, now: phones.link_yes(con, body, now))


@router.get("/app/api/link/{lid}")
def tel_link_wait(request: Request, lid: str, x_link_key: str = Header("")) -> Response:
    """→ {step, nc, yes, phone, clinic}; после «да» с обеих сторон ответ ставит куку, в базу не пишет."""
    with db.connect() as con:
        status, data, secret = phones.link_wait(con, lid, x_link_key, auth.phone_secret(request), _now())
    return _json((status, data), secret)


# ---------- бронь ----------


@router.get("/app/api/rez")
def tel_rez(request: Request, tel: str = "", have: int = -1) -> Response:
    """Экран брони: `tel` — строка нужной клиники (нет — первая), `have` — номер снимка, который уже на телефоне."""
    secret = auth.phone_secret(request)
    with db.connect() as con:
        return _json(rezervari.view(con, secret, tel, have, _now()))


@router.post("/app/api/rez")
async def tel_rez_send(request: Request) -> Response:
    """{phone, id, kid, enc, ct, anulare} → {st}; `anulare` — отмена, её принимают и с закрытого iPhone."""
    return _json(await _run(request, lambda con, body, secret, now: rezervari.early(body) or rezervari.submit(con, secret, body, now)))


@router.post("/app/api/rez/look")
async def tel_look(request: Request) -> Response:
    """{phone}: экран открыт — вход продлён на 30 дней, программа пришлёт свежие часы."""
    got = await _run(request, lambda con, body, secret, now: phones.look(con, secret, body.get("phone"), now))
    return _json(got, auth.phone_secret(request) if got[0] == 200 else "")


@router.post("/app/api/rez/drop")
async def tel_drop(request: Request) -> Response:
    """{id}: отказаться от посылки, пока её не забрали; иначе `already_taken`."""
    return _json(await _run(request, lambda con, body, secret, now: rezervari.drop(con, secret, body, now)))


@router.post("/app/api/rez/seen")
async def tel_seen(request: Request) -> Response:
    """{ids}: исходы показаны — сервер стирает их строки."""
    return _json(await _run(request, lambda con, body, secret, now: rezervari.seen(con, secret, body, now)))


# ---------- телефон ----------


@router.get("/app/api/phone/keep")
def tel_keep(request: Request) -> Response:
    """Нужна ли брони подписка браузера: кабинет спрашивает, прежде чем снять её у себя."""
    with db.connect() as con:
        return _json((200, {"ok": True, "keep": phones.subscribed(con, auth.phone_secret(request), _now())}))


@router.post("/app/api/phone/push")
async def tel_push(request: Request) -> Response:
    """{endpoint, keys:{p256dh, auth}, auto}: подписка всем клиникам телефона; `auto` — сверка, выключенное не включает."""
    session = auth.current_session(request)

    def act(con, body, secret, now):
        sub = push.fields(body)
        if sub is None or not push.enabled():
            return phones.refuse("unknown")
        on = phones.subscribe(con, secret, *sub, now, known=body.get("auto") is True)
        if on and session:
            push.resync(con, *session, *sub)
        return (200, {"ok": True, "on": on}) if on or phones.mine(con, secret, now) else phones.fara(con, body.get("phone"))
    return _json(await _run(request, act))


@router.post("/app/api/phone/push/off")
async def tel_push_off(request: Request) -> Response:
    """→ {keep}: подписка браузера ещё нужна кабинету, снимать её нельзя."""
    session = auth.current_session(request)

    def act(con, _body, secret, now):
        keep = push.shared(con, phones.endpoint(con, secret, now), session)
        phones.unsubscribe(con, secret)
        return 200, {"ok": True, "keep": keep}
    return _json(await _run(request, act))


@router.post("/app/api/phone/off")
async def tel_off(request: Request) -> Response:
    """{phone} → {left, keep}: отключить этот телефон от клиники; программа узнает на ближайшем заборе."""
    session = auth.current_session(request)

    def act(con, body, secret, now):
        at = phones.endpoint(con, secret, now)
        status, data = phones.leave(con, secret, body.get("phone"), now)
        return status, data if status != 200 else {**data, "keep": push.shared(con, at, session) or phones.subscribed(con, secret, now)}
    got = await _run(request, act)
    resp = _json(got)
    if got[1].get("left") == 0:
        # кука с `__Host-` снимается только с `Secure`: без него браузер ответ пропустит
        resp.delete_cookie(auth.PHONE_COOKIE, path="/", secure=config.SECURE_COOKIES, httponly=True, samesite="lax")
    return resp


# ---------- половина PIN и связка ключей ----------


@router.post("/app/api/half/set")
async def tel_half_set(request: Request) -> Response:
    """{tel, ce, dovada, vechi?} → {s}: придумать или сменить PIN, включить палец."""
    return _json(await _run(request, lambda con, body, secret, now: phones.half_set(con, secret, body, now)))


@router.post("/app/api/half/open")
async def tel_half_open(request: Request) -> Response:
    """{tel, ce, dovada} → {s}: вход; удачный продлевает куку на месяц."""
    got = await _run(request, lambda con, body, secret, now: phones.half_open(con, secret, body, now))
    return _json(got, auth.phone_secret(request) if got[0] == 200 else "")


@router.post("/app/api/half/drop")
async def tel_half_drop(request: Request) -> Response:
    """{tel, ce}: убрать половину пальца."""
    return _json(await _run(request, lambda con, body, secret, now: phones.half_drop(con, secret, body, now)))


@router.get("/app/api/chei")
def tel_chei(request: Request, tel: str = "", have: int = 0) -> Response:
    """→ {seq, s, enc, ct} — связка ключей новее `have`; новее нет — 204."""
    with db.connect() as con:
        status, data = copii.chei(con, auth.phone_secret(request), tel, have, _now())
    return _json((status, data)) if status != 204 else Response(status_code=204, headers={"Cache-Control": "no-store"})
