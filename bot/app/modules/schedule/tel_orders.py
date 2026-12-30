"""Поручения с телефонов сотрудников: исполнить дверями журнала ровно один раз и ответить; правила споров — здесь же."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ... import db
from ... import engine as eng
from ...core import app_cards, app_key, app_keys, app_loop, app_people, app_phones, auth, cereri, visits
from ...core import app_wire as wire
from . import routes

log = logging.getLogger("tel_orders")

KEEP = timedelta(days=14)           # старше не исполняется; столько же сервер хранит шифровку
SKEW = timedelta(minutes=10)        # часы телефона и сервера разошлись больше — часу нажатия не верим
PREC_WAIT = 600.0                   # столько ждём прошлое поручение того же телефона
TRIES = 5
TIDY_EVERY = timedelta(hours=1)
NOTA_MAX, NUME_MAX, TEL_MAX, VAZUT_MAX = 300, 80, 25, 50
SUFFIX = " · telefon"               # подпись летописи; по ней же видно, где закрыли невошедшее

OK, OCUPAT, SCHIMBAT, ANULAT, INCHIS_VIZ, A_VENIT = "ok", "ocupat", "schimbat", "anulat", "inchis_viz", "a_venit"
DISPARUT, TRECUT, NU_AZI, INCHIS_ORA, FARA_MEDIC = "disparut", "trecut", "nu_azi", "inchis_ora", "fara_medic"
DURATA, SERVICIU, CERERE_ALTA, DEPINDE, MAI_NOU = "durata", "serviciu", "cerere_alta", "depinde", "mai_nou"
FARA_DREPT, EXPIRAT, READONLY, OLD, DEJA, EROARE, INCHIS = (
    "fara_drept", "expirat", "readonly", "old_program", "deja", "eroare", "inchis")

# код двери → код телефону; незнакомый — `eroare`: его увидит регистратура
DOOR = {"conflict": OCUPAT, "dup": OCUPAT, "appt_moved": SCHIMBAT, "appt_stale": SCHIMBAT, "comment_stale": SCHIMBAT,
        "appt_cancelled": ANULAT, "appt_came": A_VENIT, "appt_closed": INCHIS_VIZ, "mv_closed": INCHIS_VIZ, "appt_future": NU_AZI,
        "pat_erased": DISPARUT, "mv_gone": DISPARUT, "pick_gone": DISPARUT, "outside": INCHIS_ORA, "outside_doc": INCHIS_ORA,
        "bad_time": INCHIS_ORA, "bad_off": FARA_MEDIC, "bad_dur": DURATA, "svc_not_agenda": SERVICIU, "bad": OLD, "bad_name": OLD,
        "bad_phone": OLD, "bad_bd": OLD}
BOOKED = ("ok", "ok_other", "ok_past", "room_busy")
STATE = {"cancelled": ANULAT, "waiting": A_VENIT, "arrived": A_VENIT, "done": INCHIS_VIZ, "noshow": INCHIS_VIZ}
STEPS = ("confirmed", "waiting", "arrived", "done")
DECIDE = ("programeaza", "muta", "anuleaza", "cerere")      # отказ в них решает человек, прочие — нечего

_LA = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-2][0-9]:[0-5][0-9]")
_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
_C = re.compile(r"[0-9a-f]{8}")
_FP = re.compile(r"(?:[0-9a-f]{16})?")

# ответы на невошедшее идут по одному: два ПК или стойка с телефоном не дадут двух визитов вместо одного
desk = asyncio.Lock()

_link: app_loop.Link | None = None
_stop: set[str] = set()             # телефоны, чьи следующие поручения ждут следующего прохода
_fails: dict[str, int] = {}
_waits: dict[str, float] = {}       # поручение → когда впервые увидели, что прошлого нет
_again: dict = {"known": False, "need": False}
_tidied: datetime | None = None


class Shape(Exception):
    """Содержимое не по договору: телефон новее программы."""


@dataclass
class Order:
    """Поручение в работе: что просят, кто и когда нажал."""
    id: str
    op: str
    body: dict
    user: dict
    scope: str | None               # None — все врачи, ключ — только его, пусто — ничьи
    name: str
    pressed: datetime
    sure: bool                      # часу нажатия можно верить

    def ob(self, key: str) -> dict | None:
        return _dict(_dict(self.body.get("ob")).get(key)) or None

    @property
    def nou(self) -> dict:
        return _dict(self.body.get("nou"))

    @property
    def era(self) -> dict:
        return _dict(self.body.get("era"))


@dataclass
class Said:
    """Чем кончилось: код, поля ответа, визит и пациент для строки; `ore` — у кого, когда и сколько минут искать взамен."""
    cod: str
    more: dict = field(default_factory=dict)
    viz: int | None = None
    pid: int | None = None
    ore: tuple[str, datetime, int] | None = None


def _dict(raw) -> dict:
    return raw if isinstance(raw, dict) else {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _need(raw, rx: re.Pattern) -> str:
    if not (isinstance(raw, str) and rx.fullmatch(raw)):
        raise Shape
    return raw


def _la(raw) -> datetime:
    try:
        return datetime.fromisoformat(_need(raw, _LA)).replace(tzinfo=eng.TZ)
    except ValueError as e:
        raise Shape from e


def _num(raw) -> int:
    if type(raw) is not int or not 0 < raw < 2 ** 53:
        raise Shape
    return raw


def _text(raw, most: int) -> str:
    if not isinstance(raw, str):
        raise Shape
    return raw.strip()[:most]


def _op(body: dict) -> str:
    return body["op"] if isinstance(body.get("op"), str) else ""


def _wall(at: datetime) -> str:
    return at.astimezone(eng.TZ).strftime("%Y-%m-%dT%H:%M")


def nota_fp(text: str | None) -> str:
    """Отпечаток заметки: по нему телефон говорит, с какой правил."""
    return hashlib.sha256(text.encode()).hexdigest()[:16] if text else ""


# ---------- предмет ----------


async def _visit(o: Order) -> tuple[dict | None, Said | None]:
    """Визит поручения или чем оно кончилось: чужому врачу — без подробностей."""
    viz, by = o.ob("viz"), _dict(o.body.get("ob")).get("por")
    if viz is None:
        put = await db.porunca_get(_need(by, wire.ID_RE))
        if put is None or put["op"] != "programeaza" or put["cod"] != OK:
            return None, Said(DEPINDE)
    r = await db.viz_semn(_num(viz.get("id")) if viz else put["viz"])
    if r is None or r["source"] == "note" or viz and app_cards.created(r["creat"]) != _need(viz.get("c"), _C):
        return None, Said(DISPARUT)
    if o.scope is not None and not visits.mine(r, o.scope):
        return None, Said(FARA_DREPT)
    # внутри транзакции: стирание могло пройти между прочтением и записью
    if r["patient_id"] and await db.patient_gone(r["patient_id"]):
        return None, Said(DISPARUT)
    return r, None


def _said(r: dict, cod: str, **acum) -> Said:
    return Said(cod, {"acum": acum} if acum else {}, r["id"], r["patient_id"])


def _place(r: dict) -> dict:
    return {"la": _wall(r["starts_at"]), "med": r["doctor_id"] or ""}


def _moved(o: Order, r: dict, doctor: bool = True) -> bool:
    """Визит уже не там, где его видел телефон."""
    return _wall(r["starts_at"]) != _wall(_la(o.era.get("la"))) or doctor and bool(r["doctor_id"]) and r["doctor_id"] != _need(o.era.get("med"), _KEY)


def _was(r: dict) -> dict:
    # состояние телефон не присылает: перенос и отмена — только у того, кто ещё не пришёл
    return {"starts_at": r["starts_at"], "doctor_id": r["doctor_id"], "status": "confirmed"}


def _door(r: dict, code: str, ore: tuple | None = None) -> Said:
    cod = DOOR.get(code, EROARE)
    s = _said(r, cod, **_place(r)) if cod == SCHIMBAT else _said(r, cod)
    s.ore = ore if cod == OCUPAT else None
    return s


# ---------- дела ----------


async def _programeaza(o: Order, held: cereri.Booking | None) -> Said:
    nou, pac, fresh = o.nou, o.ob("pac"), o.ob("nou_pac")
    start, med, serv, dur = _la(nou.get("la")), _need(nou.get("med"), _KEY), _need(nou.get("serv"), _KEY), _num(nou.get("dur"))
    if (pac is None) == (fresh is None) or type(nou.get("sms", False)) is not bool:
        raise Shape
    nota = _text(nou.get("nota", ""), NOTA_MAX)
    pid = _num(pac.get("id")) if pac else None
    if o.scope is not None and med != o.scope or held is not None and not auth.can(o.user, auth.PERM_CERERI):
        return Said(FARA_DREPT)
    if held is not None and held.code:
        return Said(DISPARUT) if held.cerere is None else Said(CERERE_ALTA, {"acum": {"cer": held.cerere["state"]}})
    if pac:
        creat = await db.pac_semn(pid)
        if creat is None or app_cards.created(creat) != _need(pac.get("c"), _C) or await db.patient_gone(pid):
            return Said(DISPARUT)
    if med not in eng.DOCTORS:
        return Said(FARA_MEDIC, pid=pid)
    if serv not in eng.SERVICES:
        return Said(SERVICIU, pid=pid)
    if eng.is_past(start):
        return Said(TRECUT, pid=pid)
    day, hour, sms = start.date().isoformat(), start.strftime("%H:%M"), nou.get("sms")
    if pac:
        code, aid = await routes._book_pick(pid, day, hour, med, serv, asms=sms, adur=str(dur))
    else:
        tel = _text(fresh.get("tel", ""), TEL_MAX)
        code, aid = await routes._book_appt(day, hour, med, serv, _text(fresh.get("nume"), NUME_MAX), tel, "" if tel else "1",
                                            _text(fresh.get("dn", ""), 10), asms=sms, adur=str(dur))
    if aid is None or code not in BOOKED:
        cod = DOOR.get(code, EROARE)
        return Said(cod, pid=pid, ore=(med, start, dur) if cod == OCUPAT else None)
    r = await db.viz_semn(aid)
    if nota:
        await routes._set_comment(aid, nota, "")
    if held is not None:
        await held.booked(r["patient_id"], aid, o.name)
    more = {"cabinet": True} if await db.appt_room_busy(aid, eng.room_plan(med)) else {}
    return Said(OK, {**more, **({"alt_nume": True} if code == "ok_other" else {})}, aid, r["patient_id"])


async def _muta(o: Order, _held) -> Said:
    start, med = _la(o.nou.get("la")), _need(o.nou.get("med"), _KEY)
    r, no = await _visit(o)
    if r is None:
        return no
    if o.scope is not None and med != o.scope:
        return Said(FARA_DREPT)
    if r["status"] in db.ACTIVE_STATUSES and _place(r) == {"la": _wall(start), "med": med}:
        return _said(r, OK)
    if r["status"] != "confirmed":
        return _said(r, STATE[r["status"]], st=r["status"])
    if _moved(o, r):
        return _said(r, SCHIMBAT, **_place(r))
    if med not in eng.DOCTORS:
        return _said(r, FARA_MEDIC)
    if eng.is_past(start):
        return _said(r, TRECUT)
    code = await routes._move_appt(r["id"], start.date().isoformat(), start.strftime("%H:%M"), med, was=_was(r))
    if code not in routes.MOVE_OK:
        return _door(r, code, (med, start, int(r["duration_min"] or 60)))
    s = _said(r, OK)
    if await db.appt_room_busy(r["id"], eng.room_plan(med)):
        s.more["cabinet"] = True
    return s


async def _anuleaza(o: Order, _held) -> Said:
    cine = o.nou.get("cine")
    if cine not in db.CANCEL_BY:
        raise Shape
    r, no = await _visit(o)
    if r is None:
        return no
    if r["status"] == "cancelled":
        return _said(r, OK)
    if r["status"] != "confirmed":
        return _said(r, STATE[r["status"]], st=r["status"])
    if _moved(o, r):
        return _said(r, SCHIMBAT, **_place(r))
    if r["starts_at"] <= o.pressed:
        return _said(r, TRECUT)
    code = await routes._set_status(r["id"], "cancelled", by=cine, was=_was(r), at=o.pressed)
    return _door(r, code) if code else _said(r, OK)


async def _stare(o: Order, _held) -> Said:
    to = o.nou.get("st")
    if to not in STEPS[1:]:
        raise Shape
    r, no = await _visit(o)
    if r is None:
        return no
    if r["status"] not in STEPS:
        return _said(r, STATE[r["status"]], st=r["status"])
    if STEPS.index(r["status"]) >= STEPS.index(to):
        return _said(r, OK)
    day, today = r["starts_at"].astimezone(eng.TZ).date(), datetime.now(eng.TZ).date()
    if day > min(today, o.pressed.astimezone(eng.TZ).date()) or to == "waiting" and day != today:
        return _said(r, NU_AZI, **_place(r))
    # «было» здесь не нужно: перенос отметке не мешает, а ребро сверяет сама дверь
    code = await routes._set_status(r["id"], to, at=o.pressed)
    return _door(r, code) if code else _said(r, OK)


async def _nota(o: Order, _held) -> Said:
    text, seen = _text(o.nou.get("nota"), NOTA_MAX), _need(o.era.get("nota"), _FP)
    r, no = await _visit(o)
    if r is None:
        return no
    now = r["comment"] or ""
    if now == text:
        return _said(r, OK)
    if nota_fp(now) != seen:
        return _said(r, SCHIMBAT, nota=now)
    code = await routes._set_comment(r["id"], text, now)
    return _said(r, OK) if code == "ok_comment" else _door(r, code)


async def _suna(o: Order, _held) -> Said:
    mark = o.nou.get("suna")
    if mark not in ("ok", "noanswer", ""):
        raise Shape
    r, no = await _visit(o)
    if r is None:
        return no
    if r["status"] not in db.ACTIVE_STATUSES:
        return _said(r, STATE[r["status"]], st=r["status"])
    now = (await db.appt_calls([r["id"]])).get(r["id"])
    if (now["result"] if now else "") == mark:
        return _said(r, OK)
    if _moved(o, r, doctor=False):
        return _said(r, SCHIMBAT, **_place(r))
    if now and now["at"] > o.pressed:
        return _said(r, MAI_NOU, suna=now["result"])
    await db.set_appt_call(r["id"], mark, at=o.pressed)
    if mark:
        when = r["starts_at"].astimezone(eng.TZ).strftime("%d.%m %H:%M")
        await db.log_event(r["patient_id"], "call", f"Confirmare telefonică ({when}): " + ("confirmat" if mark == "ok" else "nu răspunde"))
    return _said(r, OK)


async def _cerere(o: Order, _held) -> Said:
    cer, to = o.ob("cer"), o.nou.get("cer")
    if cer is None or to not in cereri.MARKS:
        raise Shape
    id, rev = _need(cer.get("id"), wire.ID_RE), cer.get("rev")
    if type(rev) is not int:
        raise Shape
    if not auth.can(o.user, auth.PERM_CERERI):
        return Said(FARA_DREPT)
    if await db.cerere_set(id, rev, to, o.name):
        return Said(OK)
    now = await db.cerere_get(id)
    if now is None:
        return Said(DISPARUT)
    return Said(OK) if now["state"] == to else Said(CERERE_ALTA, {"acum": {"cer": now["state"]}})


async def _sees(o: Order, row: dict) -> bool:
    """Кому видно невошедшее: регистратуре и директору — всё, врачу — своё и о своих визитах."""
    if o.scope is None or row["om"] == o.body["om"]:
        return True
    r = await db.viz_semn(row["viz"]) if row["viz"] else None
    return r is not None and visits.mine(r, o.scope)


async def inchide(id: str, by: str, tel: str = "") -> bool:
    """Закрыть вопрос. Автору уходит новый ответ, если закрыл не его телефон `tel`; False — закрыли раньше."""
    if not await db.porunca_inchide(id, by):
        return False
    if (await db.porunca_get(id))["tel"] != tel:
        await db.porunca_iar(id)
    return True


def _shut_by(row: dict) -> dict:
    return {"de": "telefon"} if (row["inchis_de"] or "").endswith(SUFFIX) else {}


async def _instead(o: Order) -> tuple[str, Said | None]:
    """Невошедшее, взамен которого прислано это, и отказ, если на него уже ответили."""
    loc = o.body.get("in_loc")
    row = await db.porunca_get(loc) if isinstance(loc, str) and wire.ID_RE.fullmatch(loc) else None
    if row is None or not await _sees(o, row):
        return "", None
    if row["cod"] == OK:
        return loc, Said(DEJA, await _viz_of(row["viz"]))
    # о заметке и звонке стойку не спрашивали: «не ждёт» ещё не значит «решено»
    done = row["inchis_la"] or row["st"] == db.POR_RENUNTAT
    # слова для «решено без вас» у телефона нет, а незнакомое он ставит в «Acum: …» как есть
    return loc, Said(CERERE_ALTA, {"acum": {"cer": "închisă"}}) if done else None


async def _gata(o: Order, _held) -> Said:
    por = _need(_dict(o.body.get("ob")).get("por"), wire.ID_RE)
    if o.nou.get("gata") != "ramane":
        raise Shape
    row = await db.porunca_get(por)
    if row is None:
        return Said(DISPARUT)
    if not await _sees(o, row):
        return Said(FARA_DREPT)
    if await inchide(por, o.name, o.body["tel"]):
        return Said(OK)
    if row["cod"] == OK:
        return Said(DEJA, await _viz_of(row["viz"]))
    if not row["inchis_la"]:
        return Said(OK)
    return Said(INCHIS, _shut_by(row))


async def _viz_of(aid: int | None) -> dict:
    r = await db.viz_semn(aid) if aid else None
    return {"viz": {"id": aid, "c": app_cards.created(r["creat"])}} if r else {}


async def _renunta(o: Order, _held) -> Said:
    por = _need(_dict(o.body.get("ob")).get("por"), wire.ID_RE)
    row = await db.porunca_get(por)
    if row is None:
        # номер записан раньше, чем пришло само поручение: теперь оно не исполнится, когда бы ни дошло
        await db.porunca_pune(por, tel=o.body["tel"], om=o.body["om"], cod=INCHIS, st=db.POR_RENUNTAT, sent=1,
                              rasp={"v": wire.V, "n": o.body["n"], "id": por, "cod": INCHIS, "de": "telefon"})
        return Said(OK)
    if row["om"] != o.body["om"] and row["tel"] != o.body["tel"]:
        return Said(FARA_DREPT)
    if row["cod"] == OK:
        return Said(DEJA, await _viz_of(row["viz"]))
    await inchide(por, o.name, o.body["tel"])
    return Said(OK)


async def _vazut(o: Order, _held) -> Said:
    pac = _dict(o.body.get("ob")).get("pac")
    if not isinstance(pac, list) or len(pac) > VAZUT_MAX:
        raise Shape
    now, rows, tel = _now(), [], await db.app_phone_get(o.body["tel"])
    for p in map(_dict, pac):
        pid, c, ora = _num(p.get("id")), _need(p.get("c"), _C), _ora(p.get("ora"))
        creat = await db.pac_semn(pid)
        if creat is not None and app_cards.created(creat) == c and not await db.patient_gone(pid):
            rows.append((pid, ora if ora and tel["linked_at"] <= ora <= now else now))
    if rows:
        await db.vazut_pune(rows, o.name)
    return Said(OK)


DO: dict[str, Callable[[Order, cereri.Booking | None], Awaitable[Said]]] = {
    "programeaza": _programeaza, "muta": _muta, "anuleaza": _anuleaza, "stare": _stare, "nota": _nota, "suna": _suna,
    "cerere": _cerere, "gata": _gata, "renunta": _renunta, "vazut": _vazut}
FREE = ("renunta", "vazut")         # вне очереди телефона: прошлого не ждут и следующих не держат


# ---------- время ----------


def _ora(raw) -> datetime | None:
    try:
        return datetime.fromtimestamp(raw / 1000, timezone.utc) if type(raw) is int else None
    except (ValueError, OverflowError, OSError):
        return None


def _pressed(it: dict, ora: datetime | None, now: datetime) -> tuple[datetime, bool]:
    """Когда нажали и можно ли верить: час телефона и час сервера сверяются друг с другом, порознь врать может любой."""
    age = timedelta(seconds=it["varsta"]) if 0 <= it["varsta"] <= KEEP.total_seconds() else None
    if age is None or it["at"] is None or ora is None or abs(it["at"] - age - ora) > SKEW or it["at"] - age > now + SKEW:
        return now, False
    return min(it["at"] - age, now), True


def _old(it: dict, ora: datetime | None, now: datetime) -> bool:
    # по обоим часам: сервер, придержавший отмену на три недели, дал бы ей свежий `at`
    return any(t is not None and now - t > KEEP for t in (it["at"], ora))


async def _hours_line(o: Order, pid: int | None) -> None:
    now = _now()
    if not o.sure:
        text = "De pe telefon: ora de pe telefon nu este sigură"
    elif now - o.pressed > SKEW:
        text = "De pe telefon: apăsat " + " · înregistrat ".join(
            t.astimezone(eng.TZ).strftime("%d.%m %H:%M") for t in (o.pressed, now))
    else:
        return
    await db.log_event(pid, "telefon", text)


# ---------- одно поручение ----------


def _state(op: str, body: dict, cod: str) -> str:
    """Ждёт ли отказ человека за компьютером."""
    if cod == OK:
        return db.POR_INTRAT
    if op == "vazut":
        return db.POR_INCHIS
    came = op == "stare" and _dict(body.get("nou")).get("st") == "waiting" and cod == NU_AZI
    return db.POR_ASTEAPTA if op in DECIDE or came or cod == EROARE else db.POR_INCHIS


@contextlib.asynccontextmanager
async def _held(o: Order | None):
    """До часов журнала заняты вопрос, на который отвечают, и заявка поручения — в том же порядке, что у стойки."""
    cer = o.ob("cer") if o is not None else None
    async with desk if o is not None and (o.op in ("gata", "renunta") or "in_loc" in o.body) else contextlib.nullcontext():
        if cer is None:
            yield None
        elif o.op == "programeaza":
            rev = cer.get("rev")
            async with cereri.booking(_need(cer.get("id"), wire.ID_RE), rev if type(rev) is int else -1) as b:
                yield b
        else:
            async with cereri._desk:
                yield None


async def _hours(ore: tuple[str, datetime, int]) -> list[dict]:
    med, start, dur = ore
    return [{"la": _wall(t), "med": med} for t in await eng.hold_starts(med, start, dur)]


async def _write(it: dict, b: app_phones.Booker, body: dict, o: Order | None, cod: str = "", st: str = "") -> None:
    """Дело и отметка о нём одной транзакцией; `cod` — ответ, решённый до дверей."""
    n, op = await asyncio.to_thread(app_keys.urm_n), _op(body) if _op(body) in DO else None
    body = {**body, "n": n, "tel": b.id, "om": b.om}
    if o is not None:
        o.body = body
    async with _held(o) as held, db.order_tx() as tx:
        said, loc = Said(cod), ""
        if o is not None:
            loc, late = await _instead(o)
            if late is not None:
                st = db.POR_INCHIS
            try:
                said = late or await DO[o.op](o, held)
            except Shape:
                said = Said(OLD)
            if said.cod == OK:
                await _hours_line(o, said.pid)
            else:
                await tx.undo()
                if said.ore and (ore := await _hours(said.ore)):
                    said.more["ore"] = ore
        # слова неисполненного вернули бы стёртого в базу; ответ телефону при этом обязан дойти
        despre, gone = (db.DESPRE_VIU, None) if said.cod == OK else await db.porunca_despre(body.get("ob"))
        rasp = {"v": wire.V, "n": n, "id": it["id"], "cod": said.cod, **said.more}
        if said.cod == OK and said.viz and op != "vazut":
            rasp.update(await _viz_of(said.viz))
        ask = None if op == "vazut" or despre != db.DESPRE_VIU else {k: v for k, v in body.items() if k not in ("n", "tel", "om")}
        in_loc = body.get("in_loc") if isinstance(body.get("in_loc"), str) and wire.ID_RE.fullmatch(body["in_loc"]) else None
        nr = body.get("nr") if type(body.get("nr")) is int and 0 < body["nr"] < 2 ** 53 else None
        row = await db.porunca_pune(
            it["id"], tel=b.id, om=b.om, nr=nr, op=op, cod=said.cod,
            st=db.POR_INCHIS if despre == db.DESPRE_STERS else st or _state(op or "", body, said.cod), viz=said.viz, patient_id=said.pid or gone,
            cerut=ask, acum=said.more.get("acum"), rasp=rasp,
            in_loc=in_loc, at=it["at"], apasat=o.pressed if o else None, sters=3 if despre == db.DESPRE_STERS else int(o is None and cod == DISPARUT))
        if loc:
            await inchide(loc, o.name, b.id)
    await _after(row, b, o, said, it["id"] if despre == db.DESPRE_STERS else "")


async def _after(row: int, b: app_phones.Booker, o: Order | None, said: Said, sters: str = "") -> None:
    """Последствия уже сделанной записи: их сбой ответа телефону не отменяет."""
    async def pushed() -> None:
        await asyncio.to_thread(app_keys.porunca_pusa, row)

    steps = [pushed()]
    if sters:
        steps.append(asyncio.to_thread(app_keys.adauga_sterse, [sters]))    # и после возврата базы не исполнится
    if o is not None and said.cod == OK and o.op != "vazut":
        steps.append(app_phones.used(b.id))
    if o is not None and o.ob("cer"):
        steps.append(cereri.refresh())      # счёт, снятый внутри транзакции, мог уйти с откатом
    for step in steps:
        try:
            await step
        except Exception as e:  # noqa: BLE001 — в тексте исключения может быть содержимое поручения
            log.warning("orders: follow-up failed: %s", type(e).__name__)


async def _unread(it: dict, b: app_phones.Booker | None = None) -> dict:
    """Не вскрылось: молчать нельзя — сервер присылал бы его четырнадцать дней, а человек ничего не узнал бы."""
    log.warning("orders: parcel not opened")
    await db.porunca_pune(it["id"], tel=it["tel"], om=b.om if b else None, cod=EROARE, st=db.POR_ASTEAPTA, at=it["at"], sent=1)
    return {"st": wire.ST_NECITIT}


def _seal(link: app_loop.Link, b: app_phones.Booker, rasp: dict, op: str | None) -> dict:
    enc, ct = app_key.seal_rasp(link.key, link.clinic, rasp["id"], rasp, phone=b.id, phone_pk=b.pk)
    # на `nu_a_intrat` сервер будит человека, а просмотры телефон шлёт сам
    st = wire.ST_INTRAT if rasp["cod"] == OK else wire.ST_INCHIS if rasp["cod"] == INCHIS or op == "vazut" else wire.ST_NU
    return {"st": st, "enc": enc, "ct": ct}


async def _prec_missing(it: dict, body: dict) -> bool:
    """Прошлого поручения этого телефона ещё нет: ждём его, но не дольше `PREC_WAIT`."""
    prec = body.get("prec")
    if not isinstance(prec, str) or await db.porunca_get(prec) is not None:
        _waits.pop(it["id"], None)
        return False
    if time.monotonic() - _waits.setdefault(it["id"], time.monotonic()) < PREC_WAIT:
        return True
    _waits.pop(it["id"], None)
    log.warning("orders: executed without the previous one")
    return False


def _user(b: app_phones.Booker, people: dict, op: str) -> dict | None:
    if op == "vazut":                       # фишу уже видели: право, снятое потом, имени из журнала доступа не убирает
        gone = {"id": b.uid, "role": "", "name": b.name, "doctor_id": ""}      # учётки уже нет — имя из строки телефона
        return next((u for u in auth.all_users() if u["id"] == b.uid), gone)
    got = people.get(b.uid)
    return got[0] if got else None


async def _repeat(it: dict, row: dict, link: app_loop.Link) -> dict | None:
    """Тот же номер снова: повторяется ответ, а не дело."""
    mute = app_loop.target() is None        # в режиме чтения ответ из базы сам не уйдёт
    if row["sters"] or row["rasp"] is not None and not mute:
        await db.porunca_iar(it["id"])
    return await _reply(row, link) if mute or row["rasp"] is None and not row["sters"] else None


async def _reply(row: dict, link: app_loop.Link) -> dict:
    """Ответ по строке: шифруется заново, содержимое — прежнее, пока вопрос не закрыли; слова стёртого пациента стёрты — «его больше нет»."""
    b = await app_phones.booker(row["tel"], link.key.kid)
    rasp = row["rasp"]
    if b is not None and rasp is None and row["sters"]:
        rasp = {"v": wire.V, "n": await asyncio.to_thread(app_keys.urm_n), "id": row["id"], "cod": DISPARUT}
    elif b is not None and row["inchis_la"]:
        # телефон показывает ответ с большим `n`
        rasp = {"v": wire.V, "n": await asyncio.to_thread(app_keys.urm_n), "id": row["id"], "cod": INCHIS, **_shut_by(row)}
    return _seal(link, b, rasp, row["op"]) if b is not None and rasp is not None else {"st": wire.ST_NECITIT}


async def _take(it: dict, link: app_loop.Link) -> dict | None:
    """Одно поручение. None — ответ уйдёт из базы или отвечать рано."""
    global _link
    _link = link
    row = await db.porunca_get(it["id"])
    if row is not None:
        return await _repeat(it, row, link)
    b = await app_phones.booker(it["tel"], it["kid"])
    if b is None:
        return await _unread(it)
    try:
        body = app_key.open_porunca(link.key, link.clinic, it["id"], it["enc"], it["ct"], phone=b.id, phone_pk=b.pk, s=it["s"])
    except app_key.SealError:
        return await _unread(it, b)
    op = _op(body)
    mute = app_loop.target() is None
    if mute and op != "vazut":              # просмотр и на компьютере пишется в режиме чтения
        # строкой: иначе после возврата базы сервер отдал бы его заново, и отказанное исполнилось бы
        if not await _erased(it, b, op):
            await _write(it, b, body, None, READONLY)
        return await _reply(await db.porunca_get(it["id"]), link)
    if it["tel"] in _stop and op not in FREE:
        return None
    people = app_people.oameni()
    if b.code == "later" or people is None:
        _stop.add(it["tel"])                # учётки или профиль сейчас не читаются: решать рано
        return None
    try:
        await _one(it, b, body, op, _user(b, people, op))
        _fails.pop(it["id"], None)
    except db.OrderBusy:
        _hold(it, op)
    except Exception as e:  # noqa: BLE001 — в тексте исключения может быть содержимое поручения
        _fails[it["id"]] = _fails.get(it["id"], 0) + 1
        log.warning("orders: failed: %s", type(e).__name__)
        _hold(it, op)
        if _fails[it["id"]] >= TRIES:
            await _write(it, b, body, None, EROARE)     # не легло и это — следующий проход повторит
            _fails.pop(it["id"])
            _stop.discard(it["tel"])
    if mute and (row := await db.porunca_get(it["id"])) is not None:
        return await _reply(row, link)
    return None


def _hold(it: dict, op: str) -> None:
    if op not in FREE:
        _stop.add(it["tel"])


async def _erased(it: dict, b: app_phones.Booker, op: str) -> bool:
    """Базу вернули из копии, снятой до стирания: строки о стёртом в ней нет, а номер помнит файл."""
    if it["id"] not in await asyncio.to_thread(app_keys.sterse):
        return False
    await _write(it, b, {"op": op}, None, DISPARUT, db.POR_INCHIS)
    return True


async def _one(it: dict, b: app_phones.Booker, body: dict, op: str, user: dict | None) -> None:
    now = _now()
    seen = op == "vazut"
    ora = None if seen else _ora(body.get("ora"))
    if await _erased(it, b, op):
        return
    if user is None or not seen and (b.code or it["oprit"] or await app_people.oprit(b.om, b.id)):
        await _write(it, b, body, None, FARA_DREPT, db.POR_INCHIS if op in ("vazut", "gata", "renunta") else db.POR_ASTEAPTA)
        return
    if not seen and _old(it, ora, now):     # просмотр был, сколько бы пачка ни шла
        await _write(it, b, body, None, EXPIRAT)
        return
    if op not in FREE and await _prec_missing(it, body):
        _stop.add(it["tel"])
        return
    if type(body.get("v")) is not int or body["v"] != wire.V or op not in DO or ora is None and not seen:
        await _write(it, b, body, None, OLD)
        return
    pressed, sure = _pressed(it, ora, now)
    o = Order(it["id"], op, body, user, auth.schedule_scope(user, eng.DOCTORS), user["name"] + SUFFIX, pressed, sure or seen)
    before = auth.request_user()
    auth.set_request_user({**user, "name": o.name})
    try:
        with db.booked_by(o.name):
            await _write(it, b, body, o)
    except Shape:
        await _write(it, b, body, None, OLD)
    finally:
        auth.set_request_user(before)


# ---------- ответы и проход ----------


async def _owed() -> list[dict]:
    """Ответы, которых сервер ещё не подтвердил."""
    if _link is None:
        return []
    out = [(r, await _reply(r, _link)) for r in await db.porunci_datorate()]
    # отвечать некому: `necitit` заменил бы прежний ответ и разбудил бы человека о закрытом вопросе
    if mute := [r["id"] for r, a in out if r["inchis_la"] and a["st"] == wire.ST_NECITIT]:
        await db.porunci_trimise(mute)
    return [{"id": r["id"], **a} for r, a in out if r["id"] not in mute]


async def _settled(done: list[dict], gone: set) -> None:
    await db.porunci_trimise([a["id"] for a in done] + sorted(gone))
    # закрыли, пока прежний ответ был в пути: новый ещё не ушёл; спрашивают после отметки, иначе она накрыла бы и его
    for a in done:
        row = await db.porunca_get(a["id"]) if a["st"] != wire.ST_INCHIS else None
        if row is not None and row["inchis_la"] and not row["sters"]:
            await db.porunca_iar(a["id"])


async def _work(link: app_loop.Link) -> None:
    global _link
    _link = link                            # ответ, не дошедший до перезапуска, уходит и без нового забора
    if _again["need"]:
        await _back(link)
    if ids := await db.porunci_de_sters(_now()):
        await asyncio.to_thread(app_keys.adauga_sterse, ids)
        for part in _pages(ids):
            outcome, _ = await link.call(wire.porunci_sterge, link.key.kid, part)
            if outcome != wire.OK:
                return
            await db.porunci_sterse_dus(part)


def _pages(ids: list[str]) -> list[list[str]]:
    return [ids[i:i + wire.IDS_MAX] for i in range(0, len(ids), wire.IDS_MAX)]


async def _back(link: app_loop.Link) -> None:
    """Базу вернули из копии: сказать серверу, что в ней осталось, — прочее он отдаст заново, и только потом новое."""
    gone = await asyncio.to_thread(app_keys.sterse)
    pages = _pages(list(dict.fromkeys([*await db.porunci_ids(_now() - KEEP), *gone]))) or [[]]
    for i, page in enumerate(pages):
        outcome, _ = await link.call(wire.again, link.key.kid, page, i == len(pages) - 1)
        if outcome != wire.OK:
            return
    await asyncio.to_thread(app_keys.again_gata, await db.porunci_max())
    _again["need"] = False
    log.warning("orders: base came back from a copy, asked again")
    app_loop.wake()


async def _check() -> None:
    """Вернулась ли база из копии: файл ключей помнит номер, до которого она уже доходила."""
    if await app_people.file() != app_key.READY:
        return
    _again.update(known=True, need=await asyncio.to_thread(app_keys.cere_again, await db.porunci_max()))


async def _tidy() -> None:
    global _tidied
    _stop.clear()       # раз в проход, а не на каждый забор: иначе пять попыток ушли бы за секунду
    if not _again["known"]:
        await _check()
    now = _now()
    if _again["known"] and (_tidied is None or now - _tidied >= TIDY_EVERY):
        _tidied = now
        await db.porunci_curata(now)


# ---------- старт ----------


def attach() -> None:
    app_loop.attach(wire.PORUNCA, app_loop.Hook(
        take=_take, bad=lambda _id: {"st": wire.ST_NECITIT}, owed=_owed, settled=_settled, work=_work, tidy=_tidy,
        late=lambda: app_phones.active() > 0, wait=lambda: _again["need"] or not _again["known"]))


async def startup() -> None:
    """До первого прохода: пока не известно, цела ли база, поручения не забираются."""
    global _link, _tidied
    _link = _tidied = None
    for known in (_stop, _fails, _waits):
        known.clear()
    _again.update(known=False, need=False)
    await _check()
