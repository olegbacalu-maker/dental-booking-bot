"""Страницы и файлы телефона сотрудника; без входа и без базы. Закрыты, пока `phones.ON` выключен."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response

from . import catalog_page, config, phones, tel_page, tel_pwa


async def _on() -> None:
    if not phones.ON:
        raise HTTPException(404)


router = APIRouter(dependencies=[Depends(_on)])
FILES = tel_page.FILES
_gata: dict[tuple, tuple[bytes, bytes]] = {}


def _pagina() -> tuple[bytes, bytes]:
    """Страница и `sw-zi.js`, собранные один раз на процесс: файлы и слова меняет только выкатка, а она его перезапускает."""
    key = phones.IOS_REZ, config.BASE_URL, config.VAPID_PRIVATE
    if key not in _gata:
        _gata.clear()
        _gata[key] = tel_page.page().encode("utf-8"), tel_pwa.sw_js().encode("utf-8")
    return _gata[key]


@router.get(tel_page.HOME, response_class=HTMLResponse)
@router.get(tel_page.LEAGA, response_class=HTMLResponse)
async def tel_home() -> Response:
    """Одна страница всем: чей телефон и подключён ли он, знает сам телефон."""
    return HTMLResponse(_pagina()[0], headers=tel_page.HEADERS)


@router.get(tel_page.MANIFEST_PATH)
def tel_manifest() -> Response:
    return Response(tel_pwa.manifest_json(), media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@router.get(tel_page.SW_PATH)
async def tel_sw() -> Response:
    return Response(_pagina()[1], media_type="text/javascript; charset=utf-8", headers={"Cache-Control": "no-cache"})


def tel_file(request: Request) -> Response:
    """Адрес несёт отпечаток файла, прежний можно хранить."""
    path = request.url.path
    return Response(catalog_page.asset(path), media_type=FILES[path], headers={"Cache-Control": "public, max-age=31536000, immutable"})


for _path in FILES:
    router.add_api_route(_path, tel_file, methods=["GET"])
