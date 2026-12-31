"""DentPilot Cloud — сервер лицензий и кабинет клиники (docs/dentpilot-2/cloud.md); здесь только сборка приложения."""
# main не импортирует никто (tests/test_routes.py): он подключает роутеры, обратный импорт замкнул бы круг
from __future__ import annotations

import logging
import sqlite3

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import (adresa, auth, config, contlink, db, license, logmask, push, robots, smsmd, routes_admin, routes_admin_pay,
               routes_cont, routes_copie, routes_patient, routes_pay, routes_program, routes_public, routes_tel_pages,
               routes_telefon, routes_vizite, views)

APP_VERSION = "0.1.0"
log = logging.getLogger("cloud")
# секрет уведомлений sms.md стоит в пути запроса — журнал доступа его не видит (logmask.py)
logmask.install()
app = FastAPI(title="DentPilot Cloud", docs_url=None, redoc_url=None)


@app.middleware("http")
async def _push_after(request: Request, call_next):
    """Уведомления, поставленные в очередь этим запросом (push.queue), уходят ПОСЛЕ ответа: транзакции
    закрыты, программа и браузер службу push не ждут. Не поставил ничего — ни прохода, ни базы."""
    mark = push.watch()
    response = await call_next(request)
    if mark:
        tasks = BackgroundTasks()
        if response.background is not None:
            tasks.add_task(response.background)
        tasks.add_task(push.flush_after)
        response.background = tasks
    return response


@app.middleware("http")
async def _cont_program_only(request: Request, call_next):
    """Вход кнопкой программы — одна клиника: разделы обо всех клиниках кабинета (contlink.DENY) закрыты до маршрута."""
    if contlink.closed(request.url.path) and auth.current_clinic_id(request):
        return RedirectResponse(f"/cont?msg={contlink.DENIED_MSG}", status_code=303)
    return await call_next(request)


# до прочих посредников: закрытый на этом адресе маршрут не доходит ни до одного из них
app.add_middleware(adresa.Adresa)
# NoIndex — последним: Starlette первым исполняет добавленный последним, и ранний ответ посредника выше ушёл бы
# без заголовка; почему заголовком, а не robots.txt, — robots.py
app.add_middleware(robots.NoIndex)


BUSY = "Serverul este ocupat", "Cererea nu a fost finalizată. Reîncercați peste un minut."


@app.exception_handler(sqlite3.OperationalError)
async def _ocupat(request: Request, exc: sqlite3.OperationalError) -> Response:
    """Замка записи не дождались: запрос отменён целиком, его повторят; любая другая ошибка базы остаётся 500."""
    if not db.ocupata(exc):
        raise exc
    path = request.url.path
    log.warning("база занята: 503 на %s", logmask.mask(path))
    headers = {"Retry-After": "30", "Cache-Control": "no-store"}
    if path.startswith("/app/api/"):
        return JSONResponse({"ok": False, "code": "depozit_off"}, status_code=503, headers=headers)
    if "text/html" in request.headers.get("accept", ""):
        return HTMLResponse(views._public(BUSY[0], f"<div class='card'><h1>{BUSY[0]}</h1><p>{BUSY[1]}</p></div>"), status_code=503, headers=headers)
    return JSONResponse({"ok": False, "code": "busy"}, status_code=503, headers=headers)


@app.on_event("startup")
def startup() -> None:
    db.init()
    if not config.ADMIN_HASH:
        log.warning("DP_ADMIN_HASH пуст: вход невозможен — python -m app.tools hash-password")
    try:
        k = license.key()
        if k is None:
            log.warning("DP_LICENSE_KEY пуст: файлы выдавать нечем")
        else:
            log.info("ключ выдачи kid=%s, %d бит", k.kid, k.n.bit_length())
    except (OSError, ValueError) as e:
        log.error("ключ выдачи не прочитан: %r", e)
    if not config.SMTP_HOST and not config.MAIL_OUTBOX:
        log.warning("ни DP_SMTP_HOST, ни DP_MAIL_OUTBOX: письма отправлять некуда")
    if not smsmd.enabled():
        log.warning("DP_SMSMD_TOKEN пуст: SMS-пакет выключен, программы получают sms_unconfigured")


@app.get("/health")
def health() -> JSONResponse:
    return JSONResponse({"ok": True, "version": APP_VERSION})


# ---------- маршруты — по роутерам ----------
# порядок подключения не важен: один адрес ловит один маршрут (tests/test_routes.py)
app.include_router(routes_program.router)
app.include_router(routes_pay.router)
app.include_router(routes_cont.router)
app.include_router(routes_admin.router)
app.include_router(routes_admin_pay.router)
app.include_router(routes_public.router)
app.include_router(routes_patient.router)
app.include_router(routes_tel_pages.router)
app.include_router(routes_telefon.router)
app.include_router(routes_copie.router)
app.include_router(routes_vizite.router)
