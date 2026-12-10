"""Охрана и разбор JSON API (`/api/*`): отказ JSON-ом 401/403, не 303 — за редиректом fetch сходил бы сам."""
from __future__ import annotations

import hashlib
import json

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from .. import db
from .. import engine as eng
from .auth import _secret, can, current_user, same_origin_post
from .layout import msg_json
from .visits import mine, my_scope


# ---- живой канал данными ---------------------------------------------------
# «не менялось», пока состояние то же: иначе React перерисовывал бы панель на каждом опросе
LIVE_TAG = "x-dp-hash"


def live_canon(data) -> str:
    """Канонические байты состояния — единственный вид: от него отпечаток, он же уезжает клиенту."""
    # sort_keys: порядок ключей — порядок вставки, перестановка строк сборки сменила бы отпечаток;
    # separators и ensure_ascii — тот же текст даёт те же байты при любых настройках дампа
    return json.dumps(data, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def live_hash(data) -> str:
    """Отпечаток состояния — от тех же байтов, что отправляются."""
    return hashlib.md5(live_canon(data).encode("utf-8")).hexdigest()


def live_envelope(screen: str, d, state: dict | None) -> dict:
    """Конверт живого состояния, одно место сборки: `live` — имя того же факта, что состав, а не флаг рядом."""
    # «кто рисует» не спрашивается: всё в data попадёт в отпечаток, а меняется оно от дня, не от профиля
    out = {"screen": screen, "date": d.isoformat(), "live": state is not None}
    if state is not None:
        out.update(state)
    return out


def live_reply(request: Request, data) -> Response:
    """204 «состояние прежнее» или 200 с состоянием; свой заголовок, не ETag/304: у WebView2 и туннеля свои кеши."""
    h = live_hash(data)
    # версия едет и на 204: вкладка видит обновление exe и в тихий день и перезагружается целиком
    headers = {"X-DP-Hash": h, "X-DP-V": eng.APP_VERSION,
               "Cache-Control": "no-store"}
    if request.headers.get(LIVE_TAG) == h:
        return Response(status_code=204, headers=headers)
    # конверт — тот же `msg_json`: второй, собранный по месту, развёл бы разбор ответов у клиента
    out = msg_json(True, data=data)
    out.headers.update(headers)
    return out


def api_guard(request: Request) -> JSONResponse | None:
    """Вошёл ли человек: ветки `_guard`, ответ JSON 401; изменяющий метод с чужим Origin — 403."""
    if not _secret():
        return msg_json(False, status=401)
    if current_user(request) is None:
        return msg_json(False, status=401)
    if request.method not in ("GET", "HEAD") and not same_origin_post(request):
        return msg_json(False, status=403)
    return None


def api_require(request: Request, *perms: str) -> JSONResponse | None:
    """Сперва вход, потом право (хватает любого): 403 `no_access` — тем же словом, что на странице."""
    if (deny := api_guard(request)) is not None:
        return deny
    me = current_user(request)
    if any(can(me, p) for p in perms):
        return None
    return msg_json(False, "no_access", status=403)


async def api_body(request: Request) -> dict | None:
    """Тело запроса словарём; None — не JSON-объект, отказ 422 со своим кодом строит вызывающий."""
    try:
        data = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


# ---- журнал врача: только свои визиты ----------------------------------------
# последняя линия: чужих визитов клиент не получает, но адрес набирают руками (roles.md)


def api_own_doctor(doctor: str) -> JSONResponse | None:
    """403 `other_doctor` на запись, заметку или перенос к чужому врачу; незнакомый врач — `bad` правила."""
    scope = my_scope()
    if scope is None or (scope and (doctor == scope or doctor not in eng.DOCTORS)):
        return None
    return msg_json(False, "other_doctor", status=403)


async def api_own_appt(appt_id: int) -> JSONResponse | None:
    """403 `other_doctor` на команду к чужому визиту — по строке базы: тело переноса говорит «куда», не «чей»."""
    scope = my_scope()
    if scope is None:
        return None
    cur = await db.appointment_brief(appt_id)
    if cur is None or mine(cur, scope):
        return None
    return msg_json(False, "other_doctor", status=403)
