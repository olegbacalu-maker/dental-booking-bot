"""Адреса для пациента без входа: `/app`, «Clinica mea», каталог, `/c/<код>`, заявка, `/v1/catalog`, счёт сканов; закрыты, пока `catalog.ON` выключен."""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import (
    auth, catalog, catalog_page, cereri, cereri_page, contlink, db, mea_page, phones, plicuri, plink_page, pwa, rez_page,
    trial, vizite, web,
)

SCANS_PER_HOUR = 30


def _on() -> None:
    if not catalog.ON:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(_on)])
_scans: dict[str, list[float]] = {}
_swept = [0.0]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _home(con: sqlite3.Connection, request: Request) -> str:
    """Куда ведёт общий вход: открытый здесь кабинет, иначе «День врача» телефона брони, иначе '' — экран пациента."""
    got = auth.current_session(request)
    acc = pwa.session(con, *got) if got else contlink.session(con, request)
    if acc is not None:
        return "/cont"
    return rez_page.REZERVARE if phones.ON and phones.mine(con, auth.phone_secret(request), _now()) else ""


@router.get("/app", response_class=HTMLResponse)
def app_home(request: Request, mai: str = "") -> Response:
    """Со значка вошедшего ведёт в кабинет; `mai` — нажатие на страницах пациента, оно показывает двери всем."""
    to = ""
    if not mai:
        with db.connect() as con:
            to = _home(con, request)
    if to:
        return RedirectResponse(to, status_code=303, headers={"Cache-Control": "no-store"})
    return HTMLResponse(catalog_page.welcome(bool(mai)), headers=catalog_page.HEADERS)


@router.get("/app/clinici", response_class=HTMLResponse)
def clinics() -> Response:
    now = _now()
    with db.connect() as con:
        cards = catalog.visible(con, now)
    return HTMLResponse(catalog_page.listing(cards, now), headers=catalog_page.HEADERS)


@router.get("/app/mea", response_class=HTMLResponse)
def mea() -> Response:
    """Карточки едут все, свою выбирает телефон: какая клиника чья, сервер не узнаёт."""
    now = _now()
    with db.connect() as con:
        cards = catalog.visible(con, now)
    return HTMLResponse(mea_page.page(cards, now, **({"visits": True} if vizite.VISITS else {})), headers=catalog_page.HEADERS)


@router.get("/c/{code}", response_class=HTMLResponse)
def clinic(code: str, s: str = "") -> Response:
    now = _now()
    with db.connect() as con:
        crd = catalog.by_code(con, code, now)
    page = catalog_page.clinic(crd, now, s == "qr") if crd else catalog_page.gone()
    return HTMLResponse(page, headers=catalog_page.HEADERS)


@router.get("/v1/catalog")
def feed() -> Response:
    now = _now()
    with db.connect() as con:
        cards = catalog.visible(con, now)
    return JSONResponse(catalog.feed(cards, now), headers={"Cache-Control": "max-age=300"})


def _scan_limited(ip: str) -> bool:
    now = time.time()
    if now - _swept[0] > 60:
        for k in [k for k, v in list(_scans.items()) if now - v[-1] >= 3600]:
            _scans.pop(k, None)
        _swept[0] = now
    stamps = [t for t in _scans.get(trial.bucket(ip), []) if now - t < 3600]
    if len(stamps) >= SCANS_PER_HOUR:
        return True
    _scans[trial.bucket(ip)] = [*stamps, now]
    return False


@router.post("/app/api/scan")
def scan(request: Request, c: str = Form("")) -> Response:
    """Ответ всегда один: по нему не узнать ни предела, ни того, есть ли такая клиника."""
    if (auth.same_origin_post(request) and not plink_page.is_bot(request.headers.get("user-agent", ""))
            and not _scan_limited(web.ip(request))):
        with db.connect(immediate=True) as con:
            catalog.scan(con, c, _now())
    return Response(status_code=204)


@router.get("/app/cerere/{code}", response_class=HTMLResponse)
def cerere(code: str, s: str = "") -> Response:
    now = _now()
    with db.connect() as con:
        crd = catalog.by_code(con, code, now)
        to = cereri.target(con, code, now) if crd else None
        keep = {"keep": True, "ios": vizite.IOS_KEEP} if to and vizite.keep_offer(con, to["clinic"]) else {}
    page = (cereri_page.page(crd, to, cereri.mark(crd["code"], now), s if s in cereri.SRC else "", now, **keep) if crd
            else catalog_page.gone())
    return HTMLResponse(page, headers=catalog_page.HEADERS)


def _json(got: tuple[int, dict]) -> Response:
    return JSONResponse(got[1], status_code=got[0], headers={"Cache-Control": "no-store"})


@router.post("/app/api/cerere")
async def cerere_send(request: Request) -> Response:
    """{clinica, dev, form, id, kid, enc, ct, src} → {st} или код отказа: слова к нему есть у страницы."""
    if not auth.same_origin_post(request):
        return _json(cereri.refuse("unknown"))
    raw = await plicuri.read(request, cereri.BODY_MAX)
    if raw is None:
        return _json(cereri.refuse("too_big"))
    return _json(await run_in_threadpool(_cerere_put, plicuri.body_of(raw), web.ip(request)))


def _cerere_put(body: dict | None, ip: str) -> tuple[int, dict]:
    now = _now().replace(microsecond=0)
    no = cereri.early(body, ip, now)
    if no is not None:
        return no
    with db.connect(immediate=True) as con:
        return cereri.submit(con, body, ip, now)


@router.get("/app/api/cerere/{id}")
def cerere_state(id: str) -> Response:
    with db.connect() as con:
        return _json(cereri.state(con, id, _now()))


@router.get(catalog_page.CSS_PATH)
@router.get(catalog_page.JS_PATH)
@router.get(catalog_page.CERERE_CSS)
@router.get(catalog_page.CERERE_JS)
@router.get(catalog_page.SEAL_JS)
@router.get(catalog_page.MEA_CSS)
@router.get(catalog_page.MEA_JS)
def static(request: Request) -> Response:
    """Адрес несёт отпечаток файла (`?v=`): правка меняет адрес, прежний можно хранить."""
    path = request.url.path
    return Response(catalog_page.asset(path), media_type=catalog_page.MEDIA[path],
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})
