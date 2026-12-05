"""JSON-дверь смены человека без перезагрузки окна; пускает или нет — только `try_login`."""
from __future__ import annotations

from fastapi import APIRouter, Request

from ...core.api import api_body, api_guard
from ...core.auth import (_as_user, _set_auth_cookie, client_is_local, client_peer,
                          login_people, revoke_cookie, same_origin_post)
from ...core.layout import msg_json
from .routes import LOGIN_BROKEN, LOGIN_OK, LOGIN_PICK, try_login

router = APIRouter()


@router.post("/api/auth/login")
async def api_login(request: Request):
    """Вход: без `api_guard` (куки ещё нет), но со сверкой Origin; 401 не отдаём — отказ показывает экран PIN."""
    if not same_origin_post(request):
        return msg_json(False, status=403)
    body = await api_body(request) or {}
    outcome, who, lock = await try_login(str(body.get("pin") or "")[:64],
                                         str(body.get("uid") or "")[:32],
                                         client_peer(request),
                                         remote=not client_is_local(request))
    if outcome == LOGIN_BROKEN:
        return msg_json(False, "auth_broken", status=409)
    if outcome == LOGIN_PICK:
        # список людей — только в этом ответе: экран PIN узнаёт, что он в
        # сети, по отказу, а не по модели оболочки
        return msg_json(False, "login_pick", field="uid", status=422,
                        data={"people": login_people()})
    if outcome != LOGIN_OK:
        if lock:
            return msg_json(False, "lock_pin", data={"left": lock}, status=423)
        return msg_json(False, "login_bad", field="pin", status=422)
    # кука — ПОСЛЕ try_login (миграция v1→v2 меняет ключ подписи); в ответе
    # имя вошедшего ради проверок, оболочку клиент перечитает документом
    me = _as_user(who) if who else {"id": "admin", "name": ""}
    return _set_auth_cookie(msg_json(True, data={"uid": me["id"], "name": me["name"]}),
                            who)


@router.post("/api/auth/logout")
async def api_logout(request: Request):
    """Выход: кука снимается и отзывается, как у `GET /admin/logout`; под `api_guard`, как весь `/api/`."""
    if (deny := api_guard(request)) is not None:
        return deny
    revoke_cookie(request)
    resp = msg_json(True)
    resp.delete_cookie("admin_auth")
    return resp
