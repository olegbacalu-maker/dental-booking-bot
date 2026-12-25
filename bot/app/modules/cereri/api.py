"""JSON API «Cereri»: список, отметки, «Redeschide»; запись из заявки — дверью журнала (`schedule/api.py`)."""
from __future__ import annotations

from fastapi import APIRouter, Query, Request

from ... import engine as eng
from ...core import app_phones, cereri
from ...core import license as lic
from ...core.api import api_body, api_require
from ...core.auth import PERM_CERERI, PERM_USERS, can, client_is_local, request_user
from ...core.layout import cereri_item, msg_json

router = APIRouter()

_OK = (cereri.MARKED, cereri.REOPENED)
_STATUS = {**dict.fromkeys(_OK, 200), cereri.STALE: 409, cereri.GONE: 409}


@router.get("/api/cereri")
async def api_cereri(request: Request, tab: str = Query("")):
    """Одна вкладка (`?tab=inchise` — закрытые) и всё для полос: `app`, `readonly`, `can_take`, `rez` (есть ли брони); `menu` — как в опросе."""
    if (deny := api_require(request, PERM_CERERI)) is not None:
        return deny
    d = await cereri.lista(tab == "inchise")
    me = request_user()
    d["readonly"] = bool(lic.refuses("/api/cereri/mark", "POST"))
    # те же условия, что у маршрута перевода: из сети он отказывает и директору
    d["can_take"] = can(me, PERM_USERS) and client_is_local(request)
    d["rez"] = app_phones.shown()
    d["tz"] = str(eng.TZ)
    item = cereri_item(me)
    d["menu"] = {"item": item, "stamp": cereri.stamp()} if item else None
    return msg_json(True, data=d)


def _rev(b: dict | None) -> int | None:
    rev = (b or {}).get("rev")
    return rev if type(rev) is int and 0 <= rev < 2**63 else None


def _said(code: str):
    return msg_json(code in _OK, code, status=_STATUS.get(code, 422))


@router.post("/api/cereri/{cid}/mark")
async def api_cereri_mark(request: Request, cid: str):
    """Отметка {rev, state}; `rev` — тот, что видел человек, подпись — вошедший."""
    if (deny := api_require(request, PERM_CERERI)) is not None:
        return deny
    b = await api_body(request)
    if (rev := _rev(b)) is None:
        return msg_json(False, "bad", status=422)
    return _said(await cereri.mark(cid, rev, str(b.get("state") or ""), (request_user() or {}).get("name", "")))


@router.post("/api/cereri/{cid}/reopen")
async def api_cereri_reopen(request: Request, cid: str):
    """«Redeschide cererea» {rev}; визит, если был, остаётся в журнале."""
    if (deny := api_require(request, PERM_CERERI)) is not None:
        return deny
    if (rev := _rev(await api_body(request))) is None:
        return msg_json(False, "bad", status=422)
    return _said(await cereri.reopen(cid, rev))
