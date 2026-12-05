"""Статика, знак, значки, манифест и логотип клиники."""
from __future__ import annotations

import json
import logging
import re

from fastapi import APIRouter
from fastapi.responses import Response

from ... import brand
from ... import engine as eng
from ... import paths
from ...core import theme
from ...core.layout import STATIC, _asset

router = APIRouter()
log = logging.getLogger("web")

_ASSET_MIME = {"css": "text/css", "js": "application/javascript",
               # woff2 и png читаются байтами, а не текстом (см. ветку ниже)
               "fonts": "font/woff2",
               # img/ — плитка зерна стиля Sticlă (scripts/make_noise.py);
               # картинки клиники (логотип) живут НЕ здесь — рядом с clinic.json
               "img": "image/png"}
# расширение файла по папке; у остальных папок оно совпадает с её именем
_ASSET_EXT = {"fonts": "woff2", "img": "png"}
_ASSET_BINARY = {"fonts", "img"}


@router.get("/static/{kind}/{name}")
async def static_asset(kind: str, name: str) -> Response:
    """Вшитая статика: только папки `_ASSET_MIME` и строгие имена — рядом в сборке лежит прочее вшитое."""
    mime = _ASSET_MIME.get(kind)
    # шрифты лежат в fonts/ (.woff2), картинки в img/ (.png), остальное — имя.<папка>
    ext = _ASSET_EXT.get(kind, kind)
    if not mime or not re.fullmatch(rf"[a-z0-9_-]+\.{ext}", name):
        return Response(status_code=404)
    try:
        # _asset() читает utf-8 и на woff2 падает; байты — мимо кеша текстов, шрифт кеширует браузер
        text = (STATIC / kind / name).read_bytes() if kind in _ASSET_BINARY \
            else _asset(kind, name)
    except OSError:
        log.error("не читается %s/%s — страница останется без него", kind, name)
        return Response(status_code=404)
    # у сборки адрес несёт версию (?v=): кеш вечный, новый файл придёт с обновлением
    cache = ("public, max-age=31536000, immutable" if paths.is_frozen()
             else "no-cache")
    return Response(text, media_type=mime,
                    headers={"Cache-Control": cache})


@router.get("/favicon.ico")
async def favicon() -> Response:
    """Тот же знак во вкладке браузера. Браузер сам просит /favicon.ico, поэтому
    один роут закрывает все страницы, включая печатные."""
    return Response(brand.mark_svg(None), media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"})


ICON_PX = (180, 192, 512)  # apple-touch-icon; манифест просит 192 и 512


@router.get("/icon-{px}.png")
async def app_icon(px: int) -> Response:
    """Знак значком приложения. Размеры перечислены намеренно: адрес открыт без
    входа, а `brand.png` РИСУЕТ картинку — свободный размер дал бы любому в сети
    клиники дешёвый способ занять процессор запросами вида /icon-9000.png."""
    if px not in ICON_PX:
        return Response(status_code=404)
    # 180 — тот, что забирает iPhone (apple-touch-icon), и ему нужен знак БЕЗ
    # прозрачности: см. brand.png. Остальные два берёт манифест, там прозрачные
    # углы — норма, значок ложится на подложку системы.
    return Response(brand.png(px, opaque=px == 180), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get("/manifest.webmanifest")
async def manifest() -> Response:
    """Манифест «приложения» для телефона, на лету: цвет и имя — клиники, адреса — относительные."""
    th = theme.current()
    bg = theme.STYLES[th["style"]]["--bg"]  # тот же цвет, что <meta theme-color>
    body = json.dumps({
        "id": "/admin",
        "name": f"{eng.CLINIC_NAME} — registru",
        "short_name": eng.CLINIC_NAME,
        "lang": "ro",
        "start_url": "/admin",
        "scope": "/",
        "display": "standalone",
        "background_color": bg,
        "theme_color": bg,
        "icons": [{"src": f"/icon-{px}.png", "sizes": f"{px}x{px}",
                   "type": "image/png"} for px in (192, 512)],
    }, ensure_ascii=False)
    return Response(body, media_type="application/manifest+json",
                    headers={"Cache-Control": "no-cache"})


@router.get("/clinic-logo")
async def clinic_logo() -> Response:
    """Логотип клиники без входа (нужен экрану входа); путь собирает theme, не запрос."""
    p = theme.logo_path()
    if p is None:
        return Response(status_code=404)
    try:
        data = p.read_bytes()
    except OSError:
        log.warning("логотип клиники не читается: %s", p)
        return Response(status_code=404)
    # адрес несёт отпечаток времени правки (theme.logo_url), поэтому кеш можно
    # держать долго: замена логотипа меняет адрес и доезжает сразу
    return Response(data, media_type=theme.logo_mime(p.name),
                    headers={"Cache-Control": "public, max-age=86400"})
