"""Заявки пациентов из приложения: приём посылки, отметки стойки и привязка к визиту — двери будущего экрана."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone

from .. import db
from .. import engine as eng
from . import app_key, app_loop, plink, plink_loop
from . import app_wire as wire
from .labels import dmy
from .messages import cerere_visit_text

log = logging.getLogger("cereri")

KEEP = timedelta(days=30)               # закрытая заявка живёт в программе столько
TIDY_EVERY = timedelta(hours=1)
STALE, GONE, BAD = "cerere_stale", "cerere_gone", "bad"
STALE_BOOK, VISIT = "cerere_stale_book", "cerere_visit"      # отказы окна записи
MARKED, REOPENED, BOOKED = "ok_recall", "ok_cerere_open", "ok_cerere"
MARKS = (db.CERERE_SUNAT, db.CERERE_NU_RASPUNDE, db.CERERE_REFUZAT, db.CERERE_FALS)
PARTE = {"dimineata": "dimineața", "pranz": "la prânz", "dupa_amiaza": "după-amiaza", "oricand": "oricând"}
MOTIV = {"consultatie": "Consultație", "durere": "Durere", "igienizare": "Igienizare", "control": "Control",
         "altceva": "Altceva"}
# часы частей дня: их же обещает форма заявки на телефоне
ORE = {"dimineata": (9, 12), "pranz": (12, 15), "dupa_amiaza": (15, 19)}
STATE = {"noua": "nouă", "sunat": "am sunat", "nu_raspunde": "nu răspunde", "programat": "programat",
         "refuzat": "refuzat", "fals": "falsă"}

# отметка, запись визитом и открытие заново идут по одному: иначе двое запишут одну заявку дважды
_desk = asyncio.Lock()
_counts: dict = {"noua": 0, "deschise": 0, "inchise": 0, "newest": None, "stamp": ""}
_run: dict = {"boot": None, "tidy": None}


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- приём ----------


async def _take(it: dict, link: app_loop.Link) -> dict | None:
    """Вскрыть, проверить, записать. Ответ `open` уйдёт из базы: он не может опередить запись."""
    if it["v"] != wire.V:
        return _bad(it["id"])
    try:
        body = app_key.open_cerere(link.key, link.clinic, it["id"], it["enc"], it["ct"])
    except app_key.SealError:
        log.warning("cereri: request not opened")
        return _bad(it["id"])
    now = _now()
    r, why = wire.cerere(body, now)
    if r is None:
        log.warning("cereri: request not accepted: %s", wire.word(why))
        return _bad(it["id"])
    at = min(it["at"] or now, now)
    if await db.cerere_add(it["id"], {**r, "src": it["src"]}, db.phone_key(r["tel"]), at):
        await refresh()
    else:
        await db.cerere_again(it["id"])     # сервер прислал снова — прошлый ответ до него не дошёл
    if plink.nr_ok(body.get("nr")):
        await db.cerere_phone_add(it["id"], body["nr"])
    return None


def _bad(id: str) -> dict:
    return {"st": wire.ST_UNREAD}


async def _work(link: app_loop.Link) -> None:
    """«Fals» закрывает устройство на сервере раньше ответа `closed`: потом сервер его уже не знает."""
    for id in await db.cereri_to_block():
        await db.cerere_blocking(id)
        outcome, _ = await link.call(wire.block, id)
        if outcome not in (wire.OK, wire.DENIED):
            return
        await db.cerere_blocked(id)


async def _tidy() -> None:
    now = _now()
    if _run["tidy"] is None or now - _run["tidy"] >= TIDY_EVERY:
        _run["tidy"] = now
        if await db.cereri_prune(now - KEEP):
            await refresh()
        await db.cereri_phones_prune()


def attach() -> None:
    app_loop.attach(wire.CERERE, app_loop.Hook(take=_take, bad=_bad, owed=db.cereri_owed, settled=db.cereri_settled,
                                               work=_work, tidy=_tidy))


async def startup() -> None:
    _run["boot"] = _now()
    await refresh()


# ---------- меню и колокольчик ----------


async def refresh() -> None:
    """Счёт в память: модель оболочки и колокольчик собираются без `await`."""
    _counts.update(await db.cereri_counts())


def counts() -> dict:
    """{noua, deschise, inchise, newest, stamp} последнего пересчёта."""
    return dict(_counts)


def stamp() -> str:
    """Сменилась — открытому списку пора перечитаться: заявки или то, что сказал о них сервер."""
    s = app_loop.status()
    return f"{_counts['stamp']}|{s['known']:d}{s['on']:d}{s['elsewhere']:d}|{s['lost']}"


def shown() -> bool:
    """Есть ли раздел у клиники: сервер его открыл или открытые заявки остались в программе."""
    return app_loop.status()["visible"] or _counts["deschise"] > 0


def menu() -> int | None:
    """Число у пункта меню — новые заявки; None — пункта нет."""
    return _counts["noua"] if shown() else None


# ---------- список ----------


def _iso(at: datetime | None) -> str | None:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at else None


def ore_text(parte: str) -> str:
    h = ORE.get(parte)
    return f"{h[0]:02d}–{h[1]:02d}" if h else ""


def _while_closed(r: dict) -> bool:
    """Одна из тех, что считает `db.cereri_while_closed`: к ним ведёт «Vezi»."""
    boot = _run["boot"] and _run["boot"].replace(microsecond=0)
    return bool(boot) and r["state"] == db.CERERE_NOUA and r["at"] < boot <= r["created_at"]


def _view(r: dict, fise: list, n: int) -> dict:
    fost = r["a_mai_fost"]
    same = db.cerere_name(r["nume"])
    fise = sorted(fise, key=lambda p: db.cerere_name(p["name"] or "") != same)
    return {"id": r["id"], "rev": r["rev"], "nume": r["nume"], "tel": r["tel"], "zi": r["zi"],
            "parte": r["parte"], "parte_text": PARTE.get(r["parte"], ""), "ore": ore_text(r["parte"]),
            "motiv": r["motiv"], "motiv_text": MOTIV.get(r["motiv"], ""),
            "a_mai_fost": None if fost is None else bool(fost), "limba": r["limba"], "src": r["src"],
            "state": r["state"], "tries": r["tries"], "state_at": _iso(r["state_at"]), "at": _iso(r["at"]),
            "state_text": STATE.get(r["state"], ""), "open": r["state"] in db.CERERE_OPEN,
            "closed_by": r["closed_by"], "appt_id": r["appt_id"], "while_closed": _while_closed(r), "repetata": n if n > 1 else 0,
            "in_fisa": [{"id": p["id"], "name": p["name"] or "", "file_no": (p["file_no"] or "").strip() or str(p["id"]),
                         "archived": bool(p["archived"]), "same": db.cerere_name(p["name"] or "") == same} for p in fise]}


async def _views(rows: list) -> list[dict]:
    fise = await db.patients_by_phone_keys(r["tel_key"] for r in rows)
    midnight = datetime.combine(datetime.now(eng.TZ).date(), time(), tzinfo=eng.TZ)
    today = await db.cereri_same_phone(midnight.astimezone(timezone.utc))
    return [_view(r, fise.get(r["tel_key"], []), today.get(r["tel_key"], 0)) for r in rows]


async def lista(closed: bool = False) -> dict:
    """Одна вкладка: {rows, noua, deschise, inchise, closed_time, app}; `app` — `app_loop.status()` для полос."""
    await refresh()
    return {"rows": await _views(await db.cereri_rows(closed)),
            **{k: _counts[k] for k in ("noua", "deschise", "inchise")},
            "closed_time": await db.cereri_while_closed(_run["boot"]) if _run["boot"] else 0, "app": app_loop.status()}


async def una(id: str) -> dict | None:
    """Одна заявка тем же видом, что в списке: окну записи."""
    r = await db.cerere_get(id)
    return (await _views([r]))[0] if r else None


async def visit(id: str) -> dict | None:
    """Визит, уже стоящий по этой заявке: {id, text, href} — окну записи."""
    v = await db.cerere_visit(id)
    if v is None:
        return None
    at = v["starts_at"].astimezone(eng.TZ)
    return {"id": v["id"], "text": cerere_visit_text(f"{at:%d.%m.%Y, %H:%M}", v["doctor"] or ""),
            "href": f"/admin/all?date={at:%Y-%m-%d}#vizita-{v['id']}"}


_EXPORT = ("id", "nume", "tel", "zi", "parte", "motiv", "a_mai_fost", "limba", "src", "state", "tries", "at", "shut_at")


def export_rows(rows: list[dict]) -> list[dict]:
    """Строки для копии данных пациента: без внутренних полей."""
    return [{k: r[k] for k in _EXPORT} for r in rows]


# ---------- отметки и запись ----------


async def _after() -> None:
    await refresh()
    app_loop.wake()


async def _refusal(id: str) -> str:
    return STALE if await db.cerere_get(id) else GONE


async def mark(id: str, rev: int, state: str, by: str) -> str:
    """Отметка стойки из `MARKS`: код ответа. `rev` — тот, что видел человек."""
    if state not in MARKS:
        return BAD
    async with _desk:
        if not await db.cerere_set(id, rev, state, by):
            return await _refusal(id)
    await _after()
    return MARKED


async def reopen(id: str, rev: int) -> str:
    """Открыть закрытую заново; визит, если он был записан, остаётся в журнале."""
    async with _desk:
        if not await db.cerere_reopen(id, rev):
            return await _refusal(id)
    await _after()
    return REOPENED


@dataclass
class Booking:
    """Заявка, занятая записью: `code` — отказ (визит не создавать) или пусто."""
    code: str
    cerere: dict | None = None

    async def booked(self, pid: int, appt_id: int, by: str) -> str:
        """Визит создан: заявка — `programat`, в летописи фиши — строка от имени пациента."""
        r = self.cerere
        if self.code or r is None:
            return self.code or GONE
        if not await db.cerere_bind(r["id"], appt_id, by):
            return BOOKED                   # заявку стёрли, пока визит создавался: он стоит, отказ записал бы его дважды
        want = ", ".join(x for x in (dmy(r["zi"]), PARTE.get(r["parte"], "")) if x)
        await db.log_event(pid, "cerere", "Cerere de programare din aplicația DentPilot" + (f": {want}" if want else ""),
                           actor="pacient")
        await plink_loop.cerere_booked(r["id"], pid, appt_id)
        await _after()
        return BOOKED


@asynccontextmanager
async def booking(id: str, rev: int):
    """Держит заявку, пока создаётся визит: второй компьютер ждёт и получает отказ."""
    async with _desk:
        r = await db.cerere_get(id)
        code = GONE if r is None else STALE_BOOK if r["rev"] != rev or r["state"] not in db.CERERE_OPEN else ""
        yield Booking(code, r)
