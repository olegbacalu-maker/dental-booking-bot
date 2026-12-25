"""JSON API «Telefoane pentru rezervări» и перевода приёма на этот компьютер; порядок подключения — `core/app_phones`."""
from __future__ import annotations

from fastapi import APIRouter, Request

from ... import db
from ...core import app_loop, app_phones, clinic_log
from ...core.api import api_body, api_guard, api_require
from ...core.auth import (PERM_USERS, REZ_LABEL, REZ_ROLES, _pin_rec, can, client_is_local, current_user, local_only,
                          remember_auth_file, rez_by, set_rez_by)
from ...core.layout import msg_json, msg_text, msg_view
from ...core.messages import phone_limit_text

# без prefix: карта экранов и сторож раскладки читают полный адрес из декоратора
router = APIRouter()

REZ_BY_TITLE = "Cine poate rezerva de pe telefon"
_HTTP = {app_phones.OFFLINE: 503, "app_key_fail": 503}


def _closed(request: Request):
    """Кому раздела нет: не директору — словами, директору без броней — как у выключенного раздела."""
    if not can(current_user(request), PERM_USERS):
        return msg_json(False, "phone_director", status=403)
    return None if app_phones.shown() else msg_json(False, status=404)


def _window() -> dict | None:
    """Окно для экрана; `notice` — почему встало, словами сервера."""
    w = app_phones.window()
    if w is None:
        return None
    offline = w.pop("offline")
    code = app_phones.NO if w["state"] == app_phones.REFUSED else app_phones.OFFLINE if offline else ""
    return {**w, "notice": msg_view(code) if code else None}


async def _data(request: Request) -> dict:
    mode, model = rez_by(), await app_phones.data()
    return {**model, "elsewhere": msg_view("app_elsewhere") if model["elsewhere"] else None,
            "staff_note": msg_text(app_phones.STAFF),
            "rez_by": {"title": REZ_BY_TITLE, "value": mode,
                       "options": [{"value": m, "label": REZ_LABEL[m]} for m in REZ_ROLES]},
            "remote": None if client_is_local(request) else msg_view("phone_local")}


async def _reply(request: Request, code: str, ok: bool):
    text = phone_limit_text(app_phones.limit() or app_phones.active()) if code == app_phones.LIMIT else ""
    return msg_json(ok, code, status=200 if ok else _HTTP.get(code, 409), text=text, data=await _data(request))


@router.get("/api/settings/phones")
async def api_phones(request: Request):
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    return msg_json(True, data=await _data(request))


@router.get("/api/settings/phones/link")
async def api_phone_window(request: Request):
    """Открытое окно подключения; `null` — окна нет."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    return msg_json(True, data={"window": _window()})


@router.post("/api/settings/phones/link")
async def api_phone_link(request: Request):
    """Начать подключение: `{"uid": чей телефон}`."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    uid = (await api_body(request) or {}).get("uid")
    code = await app_phones.start(uid) if isinstance(uid, str) else app_phones.GONE
    if code:
        return await _reply(request, code, False)
    return msg_json(True, data={"window": _window()})


@router.post("/api/settings/phones/link/end")
async def api_phone_link_end(request: Request):
    """Решение директора: `{"id": окно, "yes": true | false}`."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    body = await api_body(request) or {}
    if not isinstance(body.get("id"), str) or not isinstance(body.get("yes"), bool):
        return await _reply(request, app_phones.GONE, False)
    code = await app_phones.finish(body["id"], body["yes"], db._actor_now())
    return await _reply(request, code, code in (app_phones.LINKED, app_phones.NO))


@router.post("/api/settings/phones/{pid}/off")
async def api_phone_off(request: Request, pid: str):
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    code = await app_phones.remove(pid, db._actor_now())
    return await _reply(request, code, code == app_phones.OUT)


@router.post("/api/settings/phones/rez-by")
async def api_phones_rez_by(request: Request):
    """«Cine poate rezerva de pe telefon»: `{"value": режим из auth.REZ_ROLES}`."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := local_only(request, words="phone_local")) is not None:
        return deny
    if (deny := _closed(request)) is not None:
        return deny
    if not _pin_rec():
        return msg_json(False, status=404)
    mode = (await api_body(request) or {}).get("value")
    if not isinstance(mode, str) or mode not in REZ_ROLES:
        return msg_json(False, "bad_set", status=422, field="value")
    if mode != rez_by():
        set_rez_by(mode)
        await remember_auth_file()
        await db.log_clinic_event(clinic_log.ACCESS, f"{REZ_BY_TITLE}: {REZ_LABEL[mode]}", actor=db._actor_now())
        await app_phones.swept()
    return msg_json(True, "ok_set", data=await _data(request))


@router.post("/api/settings/app-here")
async def api_app_here(request: Request):
    """Заявки и брони с телефонов принимает этот компьютер."""
    if (deny := api_require(request, PERM_USERS)) is not None:
        return deny
    if (deny := local_only(request)) is not None:
        return deny
    code = await app_loop.take_over(db._actor_now(), app_phones.shown())
    ok = code in ("app_here", "cereri_here")
    return msg_json(ok, code, status=200 if ok else _HTTP.get(code, 409))
