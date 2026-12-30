"""Люди с телефоном: случайный номер вместо имени, ключи по правам, полный список и связки серверу, «Oprește»."""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from datetime import datetime, timedelta

from .. import db
from .. import engine as eng
from . import app_cards, app_key, app_keys, app_loop, auth, clinic_log
from . import app_wire as wire

log = logging.getLogger("app_people")

LIM_BACK, LIM_AHEAD, LIM_PLUS = 7, 30, 500      # предел фиш в день: дважды пациенты этих дней и ещё столько
LIM_AGAIN = 600.0               # пациентов заново — не чаще: счёт читает журнал за 38 дней
AGAIN = 50.0                    # тот же список — не чаще: пока копия досылается, проходы идут по пять в секунду
CHEI_AGAIN = 86400.0            # связка заново: сервер, вернувший базу из копии, мог её забыть
CHEI_BYTES = 40 * 1024          # связок в одном запросе; остальные — следующим, список в каждом полный
META_TOT = "app_oprit_tot"      # «Oprește toate» начато и не доведено
GEN_ORICE = 2 ** 53             # раздавать некому: для любого поколения «роздано»
# файла ключей нет или он чужой: менять нечего, и отключению он не помеха
NO_KEYS = (app_key.ABSENT, app_key.DAMAGED, app_key.UNREADABLE, "kid")

_date: dict[str, tuple[tuple, float]] = {}      # телефон → (метки ключей в связке, когда принята сервером)
_num: dict = {"day": None, "at": 0.0, "n": {}}  # сколько пациентов у врача, на какой день и когда посчитано
_sent: dict = {"list": "", "at": 0.0, "why": ""}
_srv: dict = {"max": 0, "peste": set(), "peste_la": None, "fise": {}, "gen": -1}


def reset() -> None:
    """Старт программы: что знал о людях прежний запуск, не в счёт."""
    _date.clear()
    _num.update({"day": None, "at": 0.0, "n": {}})
    _sent.update({"list": "", "at": 0.0, "why": ""})
    _srv.update({"max": 0, "peste": set(), "peste_la": None, "fise": {}, "gen": -1})


# ---------- кто сейчас вправе ----------


def oameni() -> dict[str, tuple[dict, list[str]]] | None:
    """Учётка → (она сама, имена её ключей); None — учётки или профиль сейчас не прочесть, и решать рано."""
    rev = eng.CLINIC_REV
    people = auth.phone_people()
    got = {u["id"]: (u, app_keys.drepturi(u)) for u in people} if people is not None else None
    # профиль меняют в эту минуту: врач, которого в нём «нет», стоил бы человеку телефона
    return None if rev % 2 or rev != eng.CLINIC_REV else got


async def vii() -> dict[str, dict]:
    """Номер → человек, которого не отключали."""
    return {p["om"]: p for p in await db.app_people_rows() if p["off_at"] is None}


# ---------- файл ключей ----------


async def file() -> str:
    """Состояние файла ключей словом: READY, ABSENT, DAMAGED…; '' — занят."""
    try:
        await asyncio.to_thread(app_keys.gen)
    except app_key.KeyProblem as e:
        return str(e)
    except OSError:
        return ""
    return app_key.READY


async def oprit(om: str, tel: str) -> bool:
    """Отключён ли по файлу ключей: он пишется раньше базы и её возврат из копии не забывает."""
    try:
        return await asyncio.to_thread(app_keys.oprit, om, tel)
    except (app_key.KeyProblem, OSError):
        return False


async def revoke(om: str, tel: str, imena: list[str]) -> bool:
    """Записать отключение и сменить ключи `imena`; False — файл занят, и дальше идти нельзя: база с сервером — только после него."""
    try:
        await asyncio.to_thread(app_keys.revoke, om, tel, imena)
    except app_key.KeyProblem as e:
        if str(e) not in NO_KEYS:
            log.warning("people: keys not changed: %s", wire.word(str(e)))
            return False
    except OSError as e:
        log.warning("people: keys not changed: %s", type(e).__name__)
        return False
    return True


async def chei_lui(om: str) -> list[str]:
    """Ключи, которые человеку выданы или положены: база из старой копии о последних выданных могла забыть."""
    p = next((p for p in await db.app_people_rows() if p["om"] == om), None)
    if p is None:
        return []
    now = (oameni() or {}).get(p["uid"], (None, []))[1]
    return sorted({*p["drepturi"], *now})


async def pierdute(oameni_vii: dict[str, dict]) -> bool:
    """Файл ключей испорчен или пропал, когда ключи уже роздали: вместе с ним мог пропасть список отключённых, верить нельзя никому."""
    state = await file()
    return state == app_key.DAMAGED or state == app_key.ABSENT and any(p["drepturi"] for p in oameni_vii.values())


# ---------- человек ----------


async def om_al(uid: str) -> str:
    """Номер человека: прежний, пока его не отключали; вернувшемуся сотруднику — новый."""
    p = next((p for p in (await vii()).values() if p["uid"] == uid), None)
    return p["om"] if p is not None and not await oprit(p["om"], "") else "o_" + secrets.token_urlsafe(9)


async def drepturi(p: dict, now: list[str]) -> bool:
    """Свести ключи человека с его правами. Лишние — сперва сменить, потом забыть; недостающие — сперва записать, потом выдать."""
    if set(p["drepturi"]) == set(now):
        return True
    state = await file()
    if state != app_key.READY:
        return state in NO_KEYS         # ключей ещё никому не давали
    lost = [n for n in p["drepturi"] if n not in now]
    if lost and not await revoke("", "", lost):
        return False
    await db.app_people_keys(p["om"], now)
    p["drepturi"] = now
    return True


# ---------- список и связки серверу ----------


async def _limite(docs: set[str]) -> dict[str, int]:
    """Сколько пациентов у врачей в эти дни, под пустым ключом — у всех вместе; врача, которого ещё не считали, считает сразу."""
    day = datetime.now(eng.TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    if _num["day"] != day or time.monotonic() - _num["at"] >= LIM_AGAIN or not docs <= _num["n"].keys():
        n = await db.app_people_patients(day - timedelta(days=LIM_BACK), day + timedelta(days=LIM_AHEAD + 1))
        _num.update(day=day, at=time.monotonic(), n={**dict.fromkeys(docs, 0), **n})
    return _num["n"]


def _lim(u: dict, imena: list[str], n: dict[str, int], nou: bool) -> int:
    own = [k.removeprefix(app_keys.ZI) for k in imena if k.startswith(app_keys.ZI)]
    many = n[""] if auth.can(u, auth.PERM_SCHEDULE_ALL) else sum(n.get(k, 0) for k in own)
    return (2 * many + LIM_PLUS) * (2 if nou else 1)


def _pack(people: list[dict], phones: dict[str, list[dict]], live: set, copie: dict) -> dict | None:
    """В потоке: {gen, oameni, chei, wait}; None — ключи сейчас не прочесть или откачены, список подождёт."""
    try:
        gen = app_keys.gen()
        if app_keys.intors():
            return None
        t = {p["om"]: tuple(app_keys.metka(n) for n in p["drepturi"]) for p in people}
    except app_key.KeyProblem as e:
        if str(e) != app_key.ABSENT:
            return None
        gen, t = max(0, copie.get("gen", 0)), {p["om"]: () for p in people}
    if copie.get("gen", 0) < gen:
        _date.clear()                   # сервер ключей этого поколения ещё не видел или вернулся из копии
    out, clock, wait = [], time.monotonic(), False
    for p in people:
        for r in phones[p["om"]]:
            was = _date.get(r["id"])
            if not t[p["om"]] or r["id"] not in live or was and was[0] == t[p["om"]] and clock - was[1] < CHEI_AGAIN:
                continue
            try:
                out.append((r["id"], t[p["om"]], app_keys.seal_chei(p["om"], r["id"], r["pk"], p["drepturi"])))
            except app_key.KeyProblem as e:
                wait = wait or str(e) != "oprit"        # смена записана, но не доведена: доведёт ближайший забор
            except app_key.SealError as e:
                log.warning("people: keys not sealed: %s", wire.word(e.args[0]))
    return {"gen": gen, "chei": out, "wait": wait, "nou": gen >= time.time() - 86400,
            "oameni": [{"om": p["om"], "t": list(t[p["om"]]), "tel": [r["id"] for r in phones[p["om"]]]} for p in people]}


def _parti(chei: list[tuple]) -> list[list[tuple]]:
    """Связки по запросам; пустая часть — список без связок."""
    out, size = [[]], 0
    for c in chei:
        n = len(c[2]["ct"]) + len(c[2]["enc"]) + 100
        if out[-1] and size + n > CHEI_BYTES:
            out.append([])
            size = 0
        out[-1].append(c)
        size += n
    return out


async def trimite(link: app_loop.Link, rows: list[dict]) -> None:
    """Назвать серверу всех людей и их телефоны, раздать связки. Зовёт `app_phones._work` под `_desk`: иначе список погасил бы подключаемый телефон."""
    who, people = oameni(), await vii()
    if who is None:
        return
    copie = link.body.get("copie") or {}
    phones = {om: [r for r in rows if r["om"] == om and r["off_at"] is None and r["kid"] == link.key.kid] for om in people}
    mine = [p for om, p in people.items() if phones[om] and p["uid"] in who]
    live = {p["id"] for p in link.body.get("phones", ()) if p["state"] in ("on", "over")}
    if not mine and not live and not _sent["list"]:
        _srv["gen"] = GEN_ORICE
        return
    if _srv["gen"] == GEN_ORICE:
        _srv["gen"] = -1
    for p in mine:
        if not await drepturi(p, who[p["uid"]][1]):
            return
    pack = await asyncio.to_thread(_pack, mine, phones, live, copie)
    if pack is None:
        return
    n = await _limite({k.removeprefix(app_keys.ZI) for p in mine for k in who[p["uid"]][1] if k.startswith(app_keys.ZI)})
    listed = [{**o, "ramane": p["ramane"] or who[p["uid"]][0]["role"] == auth.ROLE_DIRECTOR, "lim": _lim(*who[p["uid"]], n, pack["nou"])}
              for o, p in zip(pack["oameni"], mine, strict=True)]
    vers = dict.fromkeys(sorted({*app_cards.KINDS, "puls"}), app_keys.V)
    if wire.PORUNCA in app_loop.kinds():
        vers["porunci"] = wire.V            # без ключа телефон прячет кнопки записи
    seen = json.dumps([pack["gen"], vers, listed])
    if not pack["chei"] and seen == _sent["list"] and time.monotonic() - _sent["at"] < AGAIN:
        return
    for part in _parti(pack["chei"]):
        outcome, got = await link.call(wire.people, link.key.kid, pack["gen"], vers, listed, [c[2] for c in part])
        if outcome != wire.OK:
            why = got["code"] if outcome == wire.DENIED else outcome
            if why != _sent["why"]:
                log.warning("people: list refused: %s", wire.word(why))
            _sent["why"] = why
            return
        _date.update({tel: (t, time.monotonic()) for tel, t, _c in part})
    _sent.update({"list": seen if listed else "", "at": time.monotonic(), "why": ""})
    _srv.update({"max": got["max"], "peste": set(got["peste"]), "peste_la": got["peste_la"], "gen": -1 if pack["wait"] else pack["gen"]})


def rozdat(gen: int) -> bool:
    """Все живые телефоны получили связки ключей поколения `gen`: шаг 3 смены ключей сделан, прежние карточки можно стирать."""
    return _srv["gen"] >= gen


async def fise(copie: dict | None) -> None:
    """Кто упёрся в предел фиш: в летопись — раз в день."""
    today, now = datetime.now(eng.TZ).date(), {f["om"] for f in (copie or {}).get("fise", ())}
    said = {om for om, day in _srv["fise"].items() if day == today}
    if new := now - said:
        names = {r["om"]: r["name"] for r in await db.app_phone_rows()}
        for om in sorted(new & names.keys()):
            await db.log_clinic_event(clinic_log.ACCESS, f"Descărcare neobișnuită pe telefon: {names[om]}")
    _srv["fise"] = dict.fromkeys(said | now, today)


# ---------- «Oprește toate» ----------


async def oprire_incepe() -> None:
    await db.set_meta(META_TOT, "1")


async def oprire_inceputa() -> bool:
    return bool(await db.get_meta(META_TOT))


async def oprire_gata() -> bool:
    """Все отключены: новый корень ключей, и только потом «сделано»; False — файл занят."""
    try:
        await asyncio.to_thread(app_keys.cheile_noi)
    except app_key.KeyProblem as e:
        if str(e) not in NO_KEYS:
            log.warning("people: keys not changed: %s", wire.word(str(e)))
            return False
    except OSError as e:
        log.warning("people: keys not changed: %s", type(e).__name__)
        return False
    await db.set_meta(META_TOT, "")
    return True


# ---------- экрану и кнопкам ----------


def _tel():
    from . import app_phones        # он стоит на этом модуле: таблицу телефонов и замок `_desk` держит он
    return app_phones


async def lista() -> dict:
    """Модель «Acces de pe telefon»: каждый, кому можно подключить телефон, и врачи, которым мешает только отсутствие своей карточки."""
    who, people = oameni() or {}, {p["uid"]: p for p in (await vii()).values()}
    data = await _tel().data()
    today = datetime.now(eng.TZ).date()
    out = []
    for u in auth.all_users():
        p, own = people.get(u["id"]), who.get(u["id"])
        if own is None and u["role"] != auth.ROLE_MEDIC:
            continue
        om = p["om"] if p else ""
        out.append({"uid": u["id"], "om": om, "name": u["name"], "role": u["role"], "role_label": auth.ROLE_LABEL.get(u["role"], u["role"]),
                    "gata": own is not None, "ramane": u["role"] == auth.ROLE_DIRECTOR or bool(p and p["ramane"]),
                    "peste": om in _srv["peste"], "limita": _srv["fise"].get(om) == today,
                    "phones": [r for r in data["phones"] if om and r["om"] == om]})
    return {"max": _srv["max"], "peste_la": _srv["peste_la"], "oameni": out}


async def alege(oms: list[str]) -> bool:
    """Выбор «кто остаётся»: директора остаются сами; больше, чем мест, не выбрать."""
    async with _tel()._desk:
        who, people = oameni(), await vii()
        if who is None or not set(oms) <= people.keys():
            return False
        boss = {om for om, p in people.items() if p["uid"] in who and who[p["uid"]][0]["role"] == auth.ROLE_DIRECTOR}
        if len(boss | set(oms)) > _srv["max"]:
            return False
        await db.app_people_keep(sorted(set(oms) - boss))
    app_loop.wake()
    return True


async def opreste(om: str, by: str) -> str:
    """«Oprește accesul»: человек теряет все телефоны и ключи; код ответа для экрана."""
    return await _tel().person_off(om, by)


async def opreste_tot(by: str) -> str:
    """«Oprește toate telefoanele»: после взлома сервера половины и связки считаются украденными."""
    return await _tel().all_off(by)


async def pierdut(tel: str, by: str) -> str:
    """«Pierdut sau furat»: меняет ключи и у телефона, который уже отключён без смены."""
    return await _tel().remove(tel, by, lost=True)
