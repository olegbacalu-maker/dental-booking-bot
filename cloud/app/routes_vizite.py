"""Двери «Vizitele mele» для телефона пациента: страница визита, ответ, список, хранение и отказ; вход не нужен."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response

from . import auth, catalog, catalog_page, db, plicuri, plink, plink_page, vizite, web


def _on() -> None:
    if not catalog.ON:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(_on)])


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _look():
    from . import vizite_page
    return vizite_page


def _html(text: str, status: int = 200) -> Response:
    return HTMLResponse(text, status_code=status, headers=catalog_page.HEADERS)


def _missed(request: Request) -> bool:
    """Кода нет: промах в общий счёт страниц с кодом; True — предел адреса исчерпан."""
    return plink_page.missed(web.ip(request), request.headers.get("user-agent", ""))


def _full(lang: str) -> Response:
    return _html(_look().dead(lang if lang in plink.LANGS else "ro", True), 429)


def _model(con: sqlite3.Connection, row: sqlite3.Row | None, now: datetime) -> tuple[dict | None, dict | None]:
    """Модель визита и открытая карточка клиники: адрес и часы страница берёт из неё."""
    if row is None:
        return None, None
    v = vizite.view(con, row, now)
    return v, catalog.by_code(con, v["clinic"], now) if v["clinic"] else None


def _dead(request: Request, lang: str) -> Response:
    over = _missed(request)
    return _html(_look().dead(lang if lang in plink.LANGS else "ro", over), 429 if over else 404)


def _page(request: Request, v: dict, crd: dict | None, asked: str, now: datetime, just: bool = False, status: int = 200) -> Response:
    lang = asked if asked in plink.LANGS else v["lang"]
    if v["state"] == plink.CLOSED:
        return _html(_look().closed(v, lang, crd=crd, now=now), status)
    return _html(_look().page(v, now, lang, mark=vizite.mark(v["cod"], now), crd=crd, just=just,
                              keep=vizite.keep(v, request.headers.get("user-agent", "")), ios=vizite.IOS_KEEP), status)


@router.get(vizite.PAGE + "/{code}", response_class=HTMLResponse)
def visit_page(request: Request, code: str, l: str = "") -> Response:  # noqa: E741 — имя параметра в адресе
    """Ничего не пишет: ссылку открывают роботы превью раньше человека."""
    if plink_page.blocked(web.ip(request)):
        return _full(l)
    now = _now()
    with db.connect() as con:
        row = vizite.find(con, code, now)
        v, crd = _model(con, row, now)
    return _dead(request, l) if v is None else _page(request, v, crd, l, now)


@router.post(vizite.PAGE + "/{code}", response_class=HTMLResponse)
def visit_answer(request: Request, code: str, a: str = Form(""), t: str = Form(""), l: str = Form(""),  # noqa: E741
                 u: str = Form("")) -> Response:
    """Ответ на час `u`; час уже другой или кнопки больше нет — ничего не пишем, страница показывает нынешнее."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    if plink_page.blocked(web.ip(request)) or plink_page.post_limited(web.ip(request)):
        return _full(l)
    now, code = _now(), plink.norm(code)
    signed = vizite.mark_ok(code, t, now)
    with db.connect(immediate=True) as con:
        row, just = vizite.respond(con, code, a, u, now) if signed else (vizite.find(con, code, now), False)
        v, crd = _model(con, row, now)
    if v is None:
        return _dead(request, l)
    return _page(request, v, crd, l, now, just, 200 if signed else 403)


def _json(got: tuple[int, dict]) -> Response:
    return JSONResponse(got[1], status_code=got[0], headers={"Cache-Control": "no-store"})


async def _ask(request: Request, what: str, act) -> Response:
    """Общее у дверей телефона: свой Origin, предел адреса, целое тело. Номера едут в теле: адрес попал бы в журнал."""
    if not auth.same_origin_post(request):
        return _json(vizite.refuse("origin"))
    if vizite.limited(what, web.ip(request)):
        return _json(vizite.refuse("viz_limit"))
    raw = await plicuri.read(request, vizite.BODY_MAX)
    body = plicuri.body_of(raw) if raw is not None else None
    return _json(vizite.refuse("viz_bad") if body is None else await run_in_threadpool(act, body))


@router.post("/app/api/vizite")
async def visit_list(request: Request) -> Response:
    """{nr:[…]} → визиты этого телефона и номера, которых на сервере уже нет."""
    def act(body: dict) -> tuple[int, dict]:
        nrs = vizite.clean_nr(body.get("nr"), vizite.NR_MAX)
        if not nrs:
            return vizite.refuse("viz_bad")
        with db.connect() as con:
            return 200, vizite.listing(con, nrs, _now())

    return await _ask(request, "list", act)


@router.post("/app/api/vizite/tine")
async def visit_keep(request: Request) -> Response:
    """{cod} или {clinica}, и свои номера → номер телефона для этой клиники."""
    def act(body: dict) -> tuple[int, dict]:
        if plink_page.blocked(web.ip(request)):
            return vizite.refuse("viz_limit")
        with db.connect(immediate=True) as con:
            got = vizite.hold(con, body, _now())
        # подбор кода здесь стоил бы столько же, сколько на странице
        return vizite.refuse("viz_limit") if got[0] == 404 and _missed(request) else got

    return await _ask(request, "keep", act)


@router.post("/app/api/vizite/renunta")
async def visit_drop(request: Request) -> Response:
    """{nr:[…]} — стереть сразу; незнакомый номер — тот же ответ."""
    def act(body: dict) -> tuple[int, dict]:
        nrs = vizite.clean_nr(body.get("nr"), vizite.NR_MAX)
        if not nrs:
            return vizite.refuse("viz_bad")
        with db.connect(immediate=True) as con:
            vizite.drop(con, nrs)
        return 200, {"ok": True}

    return await _ask(request, "drop", act)


@router.get("/app/vizite.css")
@router.get("/app/vizite.js")
def visit_static(request: Request) -> Response:
    """Адрес несёт отпечаток файла, как у остальных страниц пациента."""
    path = request.url.path
    return Response(catalog_page.asset(path), media_type=catalog_page.MEDIA[path],
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})
