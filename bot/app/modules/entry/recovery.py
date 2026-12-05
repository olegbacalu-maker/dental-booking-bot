"""Режим восстановления: ключ под DPAPI не читается — вместо падения один экран для кода с листа."""
from __future__ import annotations

import html
import logging

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ... import engine as eng
from ... import paths
from ...core import dbkey
from ...core.auth import same_origin_post
from ...core.layout import fonts_css, standalone
from .pages import CONFIG_BROKEN_TMPL, RECOVER_DONE, RECOVER_TMPL

router = APIRouter()
log = logging.getLogger("web")

_active = False


def active() -> bool:
    """Идёт ли программа в режиме восстановления (ставит старт, снимает только
    перезапуск: ключ перезаписан, а база всё ещё не открыта)."""
    return _active


def enter() -> None:
    global _active
    _active = True


def config_broken_page() -> str:
    """Экран «профиль клиники не читается» (`eng.CONFIG_BROKEN`): какой файл
    восстановить. Отдаёт шлюз в `main.py` — база в этом состоянии тоже не
    открыта."""
    return (CONFIG_BROKEN_TMPL
            .replace("__PATH__", html.escape(str(eng.config_path())))
            .replace("__FONTS__", fonts_css()))


@router.get("/admin/recover", response_class=HTMLResponse)
async def recover_page(err: str = "") -> Response:
    if not _active:
        return RedirectResponse("/admin", status_code=303)
    # два исхода: отказ записи `db.key` к коду не относится — с верным кодом, услышав
    # «код неверен», клиника пошла бы чинить не то
    msg = {
        "1": "Codul nu este valid sau nu se potrivește cu această bază de date",
        "2": ("Codul este corect, dar cheia nu a putut fi salvată în dosarul "
              "cu date. Verificați drepturile pe dosar și încercați din nou."),
    }.get(err, "")
    return HTMLResponse(standalone(RECOVER_TMPL).replace(
        "__ERR__", f"<div class='err'>{msg}</div>" if msg else ""))


@router.post("/admin/recover")
async def recover_apply(request: Request, code: str = Form("")) -> Response:
    """Код с листа → ключ, проверенный на самой базе (опечатка не станет рабочим ключом) → под эту учётку."""
    if not _active:
        return RedirectResponse("/admin", status_code=303)
    if not same_origin_post(request):     # третий POST без куки, тот же щит
        return Response(status_code=403)
    key = dbkey.parse_recovery(code)
    path = paths.db_file()
    if key is None or not dbkey.opens_with(path, key):
        return RedirectResponse("/admin/recover?err=1", status_code=303)
    # Сюда мы попадаем, только если код ВЕРЕН: он открыл саму базу. Значит
    # неудача записи — это про папку, а не про ввод, и путать их нельзя.
    if not dbkey.store(key):
        log.error("ключ с листа верен, но db.key записать не удалось")
        return RedirectResponse("/admin/recover?err=2", status_code=303)
    log.warning("ключ базы восстановлен с листа — требуется перезапуск")
    return HTMLResponse(standalone(RECOVER_DONE))
