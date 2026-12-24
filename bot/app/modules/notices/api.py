"""JSON API колокольчика в шапке: список уведомлений вошедшего и «прочитано».

Что показывать, кому и какими словами — реестр `core/notices.py`; здесь только две
двери. Список — свой лёгкий опрос с отпечатком (`core/api.live_reply`, 204 «не
менялось»), не живой журнал: тот ходит одной дверью, и новое поле в его конверте
заставило бы мигать панель дня.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ...core import cereri, notices
from ...core.api import LIVE_TAG, api_body, api_guard, live_hash, live_reply
from ...core.auth import client_is_local, request_user
from ...core.layout import cereri_item, msg_json

router = APIRouter()


def _bell(request: Request) -> dict:
    """Список вошедшего; `cereri` {item, stamp} — пункт меню тем же опросом. Нет пункта — нет и поля."""
    me = request_user()
    data = notices.bell(me, local=client_is_local(request))
    if (item := cereri_item(me)) is not None:
        data["cereri"] = {"item": item, "stamp": cereri.stamp()}
    return data


@router.get("/api/notices")
async def api_notices(request: Request):
    """Список колокольчика: `items`, `unread`, `empty`, `foot`. Пришёл прежний
    отпечаток — 204 без тела."""
    if (deny := api_guard(request)) is not None:
        return deny
    await notices.refresh()
    return live_reply(request, _bell(request))


@router.post("/api/notices/read")
async def api_notices_read(request: Request):
    """Отметить прочитанным: `{"ids": [...]}` — строки, по которым нажали, или
    `{"all": true}` — «Marchează toate ca citite». Ответ — свежий список тем же
    конвертом, с отпечатком: следующий опрос получит 204."""
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    ids = body.get("ids") if body is not None else None
    every = body is not None and body.get("all") is True
    if not every and not (isinstance(ids, list) and all(isinstance(i, str) for i in ids)):
        return msg_json(False, status=422)
    me = request_user()
    await notices.refresh()
    if every:
        ids = [x["id"] for x in notices.bell(me)["items"]]
    await notices.mark_read(me, ids[:200])
    data = _bell(request)
    out = msg_json(True, data=data)
    out.headers.update({LIVE_TAG: live_hash(data), "Cache-Control": "no-store"})
    return out
