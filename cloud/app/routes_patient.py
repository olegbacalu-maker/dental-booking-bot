"""Адреса для пациента без входа: `/app`, каталог, `/c/<код>`, `/v1/catalog`, счёт сканов; закрыты, пока `catalog.ON` выключен."""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import auth, catalog, catalog_page, contlink, db, plink_page, pwa, trial, web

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
    """Куда ведёт общий вход: кабинет, если он открыт на этом телефоне, иначе '' — две двери."""
    got = auth.current_session(request)
    acc = pwa.session(con, *got) if got else contlink.session(con, request)
    return "/cont" if acc is not None else ""


@router.get("/app", response_class=HTMLResponse)
def app_home(request: Request) -> Response:
    with db.connect() as con:
        to = _home(con, request)
    if to:
        return RedirectResponse(to, status_code=303, headers={"Cache-Control": "no-store"})
    return HTMLResponse(catalog_page.doors(), headers=catalog_page.HEADERS)


@router.get("/app/clinici", response_class=HTMLResponse)
def clinics() -> Response:
    now = _now()
    with db.connect() as con:
        cards = catalog.visible(con, now)
    return HTMLResponse(catalog_page.listing(cards, now), headers=catalog_page.HEADERS)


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


@router.get(catalog_page.CSS_PATH)
@router.get(catalog_page.JS_PATH)
def static(request: Request) -> Response:
    """Адрес несёт отпечаток файла (`?v=`): правка меняет адрес, прежний можно хранить."""
    path = request.url.path
    return Response(catalog_page.asset(path), media_type=catalog_page.MEDIA[path],
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})
