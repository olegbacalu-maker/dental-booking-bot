"""Страницы и файлы телефона сотрудника; без входа и без базы. Закрыты, пока `phones.ON` выключен."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from . import auth, catalog_page, contlink, db, phones, pwa, rez_page, tel_page, tel_pwa


def _on() -> None:
    if not phones.ON:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(_on)])
FILES = {**rez_page.MEDIA, **tel_page.FILES}


@router.get(tel_page.HOME, response_class=HTMLResponse)
@router.get(tel_page.LEAGA, response_class=HTMLResponse)
def tel_home() -> Response:
    """Одна страница всем: чей телефон и подключён ли он, знает сам телефон."""
    return HTMLResponse(tel_page.page(), headers=tel_page.HEADERS)


@router.get(tel_page.MANIFEST_PATH)
def tel_manifest() -> Response:
    return Response(tel_pwa.manifest_json(), media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@router.get(tel_page.SW_PATH)
def tel_sw() -> Response:
    return Response(tel_pwa.sw_js(), media_type="text/javascript; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get(rez_page.REZERVARE, response_class=HTMLResponse)
def rez_home(request: Request) -> Response:
    """Прежний экран брони: живёт, пока его не заменит запись с телефона."""
    got = auth.current_session(request)
    with db.connect() as con:
        acc = pwa.session(con, *got) if got else contlink.session(con, request)
    return HTMLResponse(rez_page.rezervare(acc is not None), headers=rez_page.HEADERS)


def tel_file(request: Request) -> Response:
    """Адрес несёт отпечаток файла, прежний можно хранить."""
    path = request.url.path
    return Response(catalog_page.asset(path), media_type=FILES[path], headers={"Cache-Control": "public, max-age=31536000, immutable"})


for _path in FILES:
    router.add_api_route(_path, tel_file, methods=["GET"])
