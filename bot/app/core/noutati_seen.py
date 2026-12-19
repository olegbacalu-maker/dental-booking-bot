"""«Ce e nou» человеку: что он ещё не видел (отметка по учётке в `schema_meta`) и пункты по его правам."""
from __future__ import annotations

import logging
from collections.abc import Callable

from .. import db
from .. import engine as eng
from . import noutati
from .auth import all_users, can

META_RAN = "noutati_ran"           # версия прошлого запуска на этих данных
META_FLOOR = "noutati_floor"       # до неё включительно — «видели все», у кого нет своей отметки
META_SEEN = "noutati_seen:"        # + uid: последняя версия, окно которой человек закрыл
WINDOW_MAX = 5                     # пунктов в окне за раз; остальное — в истории меню
ZERO = "0.0.0"

log = logging.getLogger("noutati")

_floor: dict = {"v": ""}


def floor_after(ran: str | None, floor: str | None, current: str, had_people: bool,
                found: list[dict]) -> str:
    """Порог «видели все» на этом запуске."""
    if noutati.ver(ran) is None:
        # окно на этих данных впервые: учётки есть — обновились с версии без окна, нет — чистая установка
        if not had_people:
            return current
        older = [e["version"] for e in found if noutati.ver(e["version"]) < noutati.ver(current)]
        return older[0] if older else ZERO
    if noutati.ver(ran) < noutati.ver(current):
        return ran
    old = floor if noutati.ver(floor) is not None else current
    return min(old, current, key=noutati.ver)


def plan(ran: str | None, floor: str | None, current: str, uids: list[str], marks: dict,
         found: list[dict]) -> tuple[str, dict]:
    """Порог этого запуска и что записать в schema_meta, по порядку: отметки, порог, версия запуска."""
    new = floor_after(ran, floor, current, bool(uids), found)
    writes = {}
    if noutati.ver(floor) is not None and noutati.ver(new) > noutati.ver(floor):
        # порог поднялся с обновлением: кто окна ещё не закрывал, сохраняет прежний — непросмотренное не пропадает
        writes.update({META_SEEN + uid: floor for uid in uids if marks.get(uid) is None})
    if new != floor:
        writes[META_FLOOR] = new
    if ran != current:
        writes[META_RAN] = current
    return new, writes


async def startup() -> None:
    """После `db.init`, до первого запроса: учётки в auth.json на этот миг — от прошлых запусков."""
    try:
        await _startup()
    except Exception as e:  # noqa: BLE001 — окно «Ce e nou» старт не роняет: без меток окна просто нет
        log.warning("noutati: метки окна не записаны: %r", e)
        _floor["v"] = eng.APP_VERSION


async def _startup() -> None:
    uids = [uid for uid in (str(u.get("id") or "") for u in all_users()) if uid]
    ran, floor = await db.get_meta(META_RAN), await db.get_meta(META_FLOOR)
    marks = {uid: await db.get_meta(META_SEEN + uid) for uid in uids}
    new, writes = plan(ran, floor, eng.APP_VERSION, uids, marks, noutati.entries())
    for key, value in writes.items():
        await db.set_meta(key, value)
    _floor["v"] = new


def view(found: list[dict], current: str, floor: str, mark: str | None, allowed: Callable[[str], bool],
         history: bool = False) -> dict:
    """Модель окна: непросмотренное новее выше, не больше `WINDOW_MAX` пунктов; `more` — сколько не влезло."""
    def shown(e: dict) -> dict:
        items = [{k: it[k] for k in ("icon", "title", "text", "where")}
                 for it in e["items"] if it["perm"] is None or allowed(it["perm"])]
        return {"version": e["version"], "date": e["date"], "main": e["main"], "items": items}

    cur = noutati.ver(current)
    mine = [x for x in (shown(e) for e in found if noutati.ver(e["version"]) <= cur) if x["items"]]
    # своя отметка важнее порога: отметивший 2.30 и пропустивший 2.31 видит обе
    seen = noutati.ver(mark) or noutati.ver(floor) or cur
    unseen, left, more = [], WINDOW_MAX, 0
    for e in (x for x in mine if noutati.ver(x["version"]) > seen):
        take = e["items"][:left]
        more += len(e["items"]) - len(take)
        left -= len(take)
        if take:
            unseen.append({**e, "items": take})
    out = {"version": current, "show": bool(unseen), "unseen": unseen, "more": more}
    if history:
        out["history"] = mine
    return out


def _uid(me: dict) -> str:
    return str(me.get("id") or "")


async def data(me: dict, history: bool = False) -> dict:
    mark = await db.get_meta(META_SEEN + _uid(me)) if _uid(me) else None
    return view(noutati.entries(), eng.APP_VERSION, _floor["v"] or eng.APP_VERSION, mark,
                lambda p: can(me, p), history)


async def mark_seen(me: dict, version: str) -> None:
    """Закрыл окно версии `version`: отметка только растёт — закрытое старое окно новую не гасит."""
    uid = _uid(me)
    if not uid or noutati.ver(version) is None:
        return
    mark = await db.get_meta(META_SEEN + uid)
    if noutati.ver(mark) is None or noutati.ver(version) > noutati.ver(mark):
        await db.set_meta(META_SEEN + uid, version)
