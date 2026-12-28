"""Брони часов с телефона клиники: посылка → бронь и запечатанный ответ, занятые часы врачей — каждому телефону."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from datetime import datetime, time, timedelta, timezone

from .. import db
from .. import engine as eng
from . import app_key, app_loop, app_phones, auth, notices, waitlist
from . import app_wire as wire

log = logging.getLogger("app_rez")

MAX_HOLDS = 20                      # будущих броней без пациента у одного телефона
OLD = timedelta(days=3)             # посылка старше не исполняется: человек давно решил иначе
OK, NO, QUIET = "ok", "no", "quiet"     # как телефону об ответе сказать: уведомлением или молча
# повтор посылки отвечает по нынешней строке: за это время вписали пациента или бронь сняли с телефона
RES = {"booked": OK, "filled": OK, "cancelled": QUIET}

DAYS = 14
ALE_MAX = 50
JSON_MAX = 48 * 1024
CONFIRM = timedelta(minutes=5)      # не чаще — телефону с закрытым экраном и «не изменилось»
ASLEEP = timedelta(days=7)          # телефон не открывали столько — снимков ему нет
WANT_SAVE = timedelta(hours=1)
MUTE_MAX = 500
META_WANT = "app_rez_want"          # когда каждый телефон открывали в последний раз

_ZI = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_ORA = re.compile(r"[0-2][0-9]:[0-5][0-9]")
_MED = re.compile(r"[A-Za-z0-9_-]{1,64}")

_want: dict[str, datetime] = {}
_saved: dict[str, datetime] = {}
_tried: dict[str, datetime] = {}
_mute: set[str] = set()             # посылки, о которых лог уже знает: сервер присылает их каждый проход


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- посылка ----------


def _asked(body: dict) -> tuple[str, datetime] | None:
    """(врач, начало) из просьбы; None — разобрать нельзя."""
    med, zi, ora = body.get("med"), body.get("zi"), body.get("ora")
    if not (isinstance(med, str) and _MED.fullmatch(med) and isinstance(zi, str) and _ZI.fullmatch(zi)
            and isinstance(ora, str) and _ORA.fullmatch(ora) and type(body.get("min")) is int and abs(body["min"]) < 10_000):
        return None
    try:
        start = datetime.fromisoformat(f"{zi}T{ora}").replace(tzinfo=eng.TZ)
    except ValueError:
        return None
    return (med, start) if eng.start_ok(start) else None


def _hour(med: str, start: datetime) -> dict:
    at = start.astimezone(eng.TZ)
    return {"med": med, "zi": at.date().isoformat(), "ora": at.strftime("%H:%M")}


def _quietly(id: str, why: str) -> None:
    if id not in _mute:
        if len(_mute) >= MUTE_MAX:
            _mute.clear()
        _mute.add(id)
        log.warning("rez: parcel left without an answer: %s", why)


async def _mine(b: app_phones.Booker, now: datetime) -> list[dict]:
    """Брони телефона, о которых ещё может прийти повтор посылки."""
    return await db.phone_holds(b.id, now - OLD - timedelta(days=1), now)


async def _shut(id: str, body: dict, b: app_phones.Booker) -> dict:
    """Режим чтения: ничего не пишется, но повтор уже исполненной посылки узнаёт правду, а не отказ."""
    cancel = body.get("op") == "anuleaza"
    code = next((h["code"] for h in await _mine(b, _now()) if h["rez"] == (body.get("rez") if cancel else id)), None)
    if cancel:
        return {"cod": "cancelled" if code in ("cancelled", "freed") else "readonly"}
    if code is None or (asked := _asked(body)) is None:
        return {"cod": "readonly"}
    return {"cod": "booked" if code in ("moved", "past") else code, **_hour(*asked), "min": body["min"], "alt": []}


async def _place(id: str, body: dict, b: app_phones.Booker) -> dict:
    """Бронь: содержимое ответа."""
    asked = _asked(body)
    if asked is None:
        return {"cod": "old_program"}
    med, start = asked
    echo = {**_hour(med, start), "min": body["min"]}
    now = _now()
    mine = await _mine(b, now)
    if (sum(h["code"] in ("booked", "moved") for h in mine) >= MAX_HOLDS and all(h["rez"] != id for h in mine)):
        return {"cod": "too_many_holds", **echo}
    r = await db.add_hold(id, b.uid, b.name, med, start, body["min"], tel=b.id)
    if r["code"] == "booked":
        await _after(app_phones.used(b.id), notices.refresh())
        notices.poke()
    return {"cod": r["code"], **echo, "alt": [_hour(med, t) for t in r["offers"]]}


async def _cancel(body: dict, b: app_phones.Booker) -> dict:
    """Отмена своей брони: содержимое ответа."""
    rez = body.get("rez")
    if not (isinstance(rez, str) and wire.ID_RE.fullmatch(rez)):
        return {"cod": "old_program"}
    code, cur = await db.cancel_hold(rez, b.uid, b.name, tel=b.id)
    if cur is not None:
        await _after(waitlist.freed(cur["doctor_id"], cur["doctor"] or "", cur["starts_at"], int(cur["duration_min"] or 60),
                                    cur["room_id"], "cancel", appt_id=cur["id"]), notices.refresh())
        notices.poke()
    return {"cod": code}


async def _after(*steps) -> None:
    """Последствия уже сделанной записи: их сбой ответа телефону не отменяет."""
    for step in steps:
        try:
            await step
        except Exception as e:  # noqa: BLE001 — в тексте исключения может быть содержимое посылки
            log.warning("rez: follow-up failed: %s", type(e).__name__)


def _shut_out(b: app_phones.Booker) -> str:
    """Врачу часы не едут: снимок показывает занятое у всех врачей."""
    return b.code or ("no_right" if b.role == auth.ROLE_MEDIC else "")


async def _take(it: dict, link: app_loop.Link) -> dict | None:
    """Одна посылка: проверить, записать, запечатать ответ. None — отвечать некому или рано."""
    b = await app_phones.booker(it["phone"], it["kid"])
    if b is None:
        _quietly(it["id"], "phone")
        return None
    if b.code == "later":
        return None
    try:
        body = app_key.open_rezervare(link.key, link.clinic, it["id"], it["enc"], it["ct"], phone=b.id, phone_pk=b.pk)
    except app_key.SealError:
        _quietly(it["id"], "seal")
        return None
    cancel = body.get("op") == "anuleaza"
    if app_loop.target() is None:
        said = await _shut(it["id"], body, b)
    elif code := _shut_out(b):
        said = {"cod": code}
    elif type(body.get("v")) is not int or body["v"] != wire.V or it["v"] != wire.V or body.get("op") not in ("pune", "anuleaza"):
        said = {"cod": "old_program"}
    else:
        t = wire.when(body.get("t"))
        if t is None or _now() - t > OLD:
            _quietly(it["id"], "old")
            return None
        said = await (_cancel(body, b) if cancel else _place(it["id"], body, b))
    enc, ct = app_key.seal_raspuns(link.key, link.clinic, it["id"], {"v": wire.V, **said, "t": _utc(_now())},
                                   phone=b.id, phone_pk=b.pk)
    return {"res": QUIET if cancel else RES.get(said["cod"], NO), "enc": enc, "ct": ct}


# ---------- занятые часы ----------


async def _hours(now: datetime) -> dict:
    """Общая часть снимка: врачи и их дни, без имён пациентов и услуг; занятое — одной выборкой."""
    day = now.astimezone(eng.TZ).date()
    days = [day + timedelta(days=i) for i in range(DAYS)]
    start = datetime.combine(day, time(), eng.TZ)
    docs = dict(eng.ACTIVE_DOCTORS)
    busy = await db.busy_spans(docs, start, datetime.combine(day + timedelta(days=DAYS), time(), eng.TZ))
    return {"zi0": day.isoformat(), "clin": eng.CLINIC_NAME, "tel": eng.CLINIC_PHONE, "med": [[k, n] for k, n in docs.items()],
            "z": [[eng.day_units(k, d, busy[k]) for d in days] for k in docs]}


async def _own(hours: dict, phone: str, now: datetime) -> list:
    """Брони одного телефона со вчерашнего дня; не влезли все — первыми остаются живые, последними снятые."""
    day = now.astimezone(eng.TZ).date()
    keys = [m[0] for m in hours["med"]]
    rows = await db.phone_holds(phone, datetime.combine(day - timedelta(days=1), time(), eng.TZ), now)
    rank = {"booked": 0, "moved": 0, "cancelled": 2, "freed": 2}
    rows = sorted(rows, key=lambda r: rank.get(r["code"], 1))[:ALE_MAX]
    out = []
    for r in sorted(rows, key=lambda r: r["starts_at"]):
        at = r["starts_at"].astimezone(eng.TZ)
        out.append([r["rez"], r["code"], (at.date() - day).days, keys.index(r["doctor_id"]) if r["doctor_id"] in keys else -1,
                    (at.hour * 60 + at.minute) // eng.START_STEP, int(r["duration_min"] or 60) // eng.START_STEP])
    return out


def _len(body: dict) -> int:
    return len(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _fit(body: dict) -> dict:
    """Снимок не длиннее `JSON_MAX`: лишние дни убираются с конца."""
    while _len(body) > JSON_MAX and body["z"] and len(body["z"][0]) > 1:
        body = {**body, "z": [days[:-1] for days in body["z"]]}
    return body


def _print(body: dict) -> str:
    """Отпечаток содержимого; из программы не выходит — по нему проверяли бы догадки."""
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _snap(base: str, token: str, phone: str, seq: int, sealed: tuple[str, str] | None, **net):
    """Снимок телефону; без шифровки — «не изменилось»."""
    return wire.call(base, "snap", token, {"phone": phone, "seq": seq, **(dict(zip(("enc", "ct"), sealed, strict=True)) if sealed else {})},
                     **net)


async def _send(link: app_loop.Link, b: app_phones.Booker, body: dict, now: datetime) -> bool:
    """Отправить снимок или подтвердить прежний; False — сервер не ответил, дальше в этот проход не ходить."""
    was, fp = await app_phones.snap(b.id), _print(body)
    seq, whole = was["seq"], fp != was["fp"]
    for _ in range(3):
        sealed = None
        if whole:
            seq += 1
            sealed = app_key.seal_ore(link.key, link.clinic, seq, {"v": wire.V, "seq": seq, "at": _utc(now), **body},
                                      phone=b.id, phone_pk=b.pk)
        outcome, got = await link.call(_snap, b.id, seq, sealed)
        if outcome == wire.OK:
            await app_phones.snapped(b.id, seq, fp)
            return True
        # номер у сервера свой, если картотеку вернули из копии, ответ потерялся или снимок стёрт по сроку
        if outcome != wire.DENIED or got["code"] != "seq_old" or type(got.get("seq")) is not int:
            return outcome == wire.DENIED
        seq, whole = max(seq, got["seq"]), True
    return True


async def _opened(ids: set[str], phones: list[dict], now: datetime) -> None:
    """Запомнить, какие телефоны сейчас открыты; в базу — не чаще раза в час."""
    _want.update({p["id"]: now for p in phones if p["want"]})
    for known in (_want, _saved, _tried):
        for id in known.keys() - ids:
            del known[id]
    if any(id not in _saved or at - _saved[id] >= WANT_SAVE for id, at in _want.items()):
        _saved.clear()
        _saved.update(_want)
        await db.set_meta(META_WANT, json.dumps({id: _utc(at) for id, at in _want.items()}))


async def _work(link: app_loop.Link) -> None:
    """Часы каждому телефону: открытому — сразу, закрытому — раз в `CONFIRM`, забытому — ничего."""
    phones, now, hours = [p for p in link.body["phones"] if p["state"] == app_phones.SRV_ON], _now(), None
    if not phones:
        return
    await _opened({p["id"] for p in phones}, phones, now)
    for p in phones:
        b = await app_phones.booker(p["id"], link.key.kid)
        if b is None or _shut_out(b) or now - _want.get(p["id"], now - ASLEEP) >= ASLEEP:
            continue
        rested = p["id"] not in _tried or now - _tried[p["id"]] >= CONFIRM
        if not (p["want"] or rested):
            continue
        hours = hours or await _hours(now)
        body = _fit({**hours, "ale": await _own(hours, b.id, now)})
        if not rested and _print(body) == (await app_phones.snap(b.id))["fp"]:
            continue
        _tried[p["id"]] = now
        if not await _send(link, b, body, now):
            return


# ---------- старт ----------


def attach() -> None:
    app_loop.attach(wire.REZERVARE, app_loop.Hook(take=_take, work=_work, late=lambda: app_phones.active() > 0))


async def startup() -> None:
    try:
        was = json.loads(await db.get_meta(META_WANT) or "{}")
    except ValueError:
        was = {}
    for id, raw in was.items() if isinstance(was, dict) else ():
        if (at := wire.when(raw)) is not None:
            _want[id] = _saved[id] = at
