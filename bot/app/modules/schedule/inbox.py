"""«Пришло с телефона» над журналом: что ждёт человека, что вошло само, и двери, которыми вопрос закрывают; слова — у экрана."""
from __future__ import annotations

import contextlib
from datetime import datetime, timedelta

from fastapi.responses import JSONResponse

from ... import db
from ... import engine as eng
from ...core import app_cards, app_loop, auth
from ...core.auth import PERM_CERERI, request_user
from ...core.cereri import STATE as CERERE_WORD
from ...core.labels import CALL_LABEL, STATUS_LABEL
from ...core.layout import msg_json
from ...core.notices import order_seen, orders_on
from ...core.visits import mine, my_scope
from . import tel_orders as tel

OFFLINE = timedelta(minutes=15)     # дольше ждали — связи не было: прошлое поручение того же телефона ждут до десяти минут
SHOWN = 50                          # строк в конверте; счётчик называет все
RENUNTA, ALEGE, RAMANE, MUTA, ANULEAZA, INTELES = "renunta", "alege", "ramane", "muta", "anuleaza", "inteles"
WHAT = {"programeaza": "programare", "muta": "mutare", "anuleaza": "anulare", "stare": "starea vizitei", "cerere": "cerere"}
DONE_HERE = "Rezolvat la clinică."


def _d(raw) -> dict:
    return raw if isinstance(raw, dict) else {}


def _s(raw) -> str:
    return raw if isinstance(raw, str) else ""


def _i(raw) -> int | None:
    return raw if type(raw) is int and 0 < raw < 2 ** 53 else None


def _wall(at: datetime | None) -> str:
    return at.astimezone(eng.TZ).strftime("%Y-%m-%dT%H:%M") if at else ""


def _start(raw) -> datetime | None:
    # поручение, которого программа не поняла, хранится как пришло: поля в нём любые
    try:
        return tel._la(raw)
    except tel.Shape:
        return None


def _parts(o: dict) -> tuple[dict, dict]:
    cerut = _d(o["cerut"])
    return _d(cerut.get("ob")), _d(cerut.get("nou"))


# ---------- что видно ----------


async def today(now: datetime) -> list[dict]:
    """Вошедшее за день клиники: в полночь строка и значки уходят сами."""
    if not orders_on():
        return []
    return await db.inbox_entered(now.astimezone(eng.TZ).replace(hour=0, minute=0, second=0, microsecond=0))


def mark(rows: list, entered: list[dict]) -> list:
    """К строкам дня — `tel`: визит поставили сегодня с телефона."""
    by = {o["viz"]: o for o in entered if o["op"] == "programeaza"}
    for r in rows:
        if o := by.get(r["id"]):
            r["tel"] = o
    return rows


async def model(now: datetime, scope: str | None, entered: list[dict]) -> dict | None:
    """Список целиком; None — ничего не приходило, и значка нет."""
    if not orders_on():
        return None
    uid = (request_user() or {}).get("id")
    wait = [o for o in await db.inbox_waiting(now - db.PORUNCI_ASTEAPTA) if order_seen(o, uid, scope)]
    done = [o for o in entered if order_seen(o, uid, scope)]
    if not wait and not done:
        return None
    visits = await db.inbox_visits({o["viz"] for o in done})
    last = {o["viz"]: o for o in reversed(done) if o["viz"] in visits}      # визит считается раз, каким стал
    lines = sorted(last.values(), key=lambda o: -o["n"])
    return {"open": [await _ask(o, scope) for o in wait[:SHOWN]], "n_open": len(wait),
            "done": [_entered(o, visits[o["viz"]], scope) for o in lines[:SHOWN]], "n_done": len(lines), **_period(wait + done)}


def _period(rows: list[dict]) -> dict:
    """Срок без связи — только когда всё показанное ждало одного и того же перерыва."""
    spans = sorted((o["at"], o["done_at"]) for o in rows if o["at"] and o["done_at"] - o["at"] > OFFLINE)
    if len(spans) < len(rows):
        return {}
    end = spans[0][1]
    for a, b in spans[1:]:
        if a > end:
            return {}
        end = max(end, b)
    return {"from": _wall(spans[0][0]), "to": _wall(end)}


def _entered(o: dict, v: dict, scope: str | None) -> dict:
    out = {"id": o["id"], "op": o["op"], "by": o["by_name"] or "", "at": _wall(o["apasat"] or o["done_at"]), "viz": o["viz"]}
    if not mine(v, scope):      # визит с тех пор ушёл к другому врачу
        return {**out, "name": "", "la": "", "med": "", "serv": ""}
    return {**out, "name": v["name"] or "", "la": _wall(v["starts_at"]), "med": v["doctor"] or "", "serv": v["service"] or ""}


# ---------- одно невошедшее ----------


async def _visit(o: dict, ob: dict) -> dict | None:
    """Визит, о котором просили, каким он стоит сейчас; тот же номер у другого визита — не он."""
    viz, aid, sign = _d(ob.get("viz")), o["viz"], None
    if aid is None and viz:
        aid, sign = _i(viz.get("id")), _s(viz.get("c"))
    elif aid is None and _s(ob.get("por")):
        aid = (await db.porunca_get(ob["por"]) or {}).get("viz")
    v = (await db.inbox_visits([aid])).get(aid) if aid else None
    return v if v and v["source"] != "note" and (sign is None or app_cards.created(v["creat"]) == sign) else None


async def _who(o: dict, ob: dict, v: dict | None, scope: str | None) -> dict | None:
    """О ком просили: имя, телефон и номер фиши, если она есть; None — его в программе больше нет или он не для этих глаз."""
    pac, fresh, cer = _d(ob.get("pac")), _d(ob.get("nou_pac")), _d(ob.get("cer"))
    if fresh:
        return {"name": _s(fresh.get("nume")), "phone": _s(fresh.get("tel")), "nou": True}
    if pid := _i(pac.get("id")):
        p = (await db.inbox_people([pid])).get(pid)
        same = p is not None and app_cards.created(p["creat"]) == _s(pac.get("c"))
        return {"name": p["name"] or "", "phone": p["phone"] or "", "pid": pid} if same else None
    if v:
        return {"name": v["name"] or "", "phone": v["phone"] or "", **({"pid": v["patient_id"]} if v["patient_id"] else {})}
    if _s(cer.get("id")) and auth.can(request_user(), PERM_CERERI) and (c := await db.cerere_get(cer["id"])):
        return {"name": c["nume"], "phone": c["tel"]}
    return None


async def _busy(med: str, start: datetime, dur: int, own: int | None, scope: str | None) -> dict:
    """Кто держит час сейчас; чужой врачу визит — без имени."""
    rows = [r for r in await db.busy_with(med, start, dur) if r["id"] != own]
    if not rows:
        return {"free": True}
    first = min(rows, key=lambda r: (r["starts_at"], r["id"]))
    v = (await db.inbox_visits([first["id"]])).get(first["id"])
    if v is None or not mine(v, scope):
        return {}
    return {"who": first["name"] or "", **({} if v["tel"] else {"at": _wall(v["created_at"])})}


def _mark(op: str, nou: dict) -> str:
    """Отметка, которую просили поставить, — словом программы."""
    if op == "nota":
        return _s(nou.get("nota"))
    words, key = {"stare": (STATUS_LABEL, "st"), "suna": (CALL_LABEL, "suna"), "cerere": (CERERE_WORD, "cer")}.get(op, ({}, op))
    return words.get(_s(nou.get(key)), "")


async def _ask(o: dict, scope: str | None) -> dict:
    """Строка списка: кто, чего просил, почему не вошло и что с этим можно сделать."""
    ob, nou = _parts(o)
    op = o["op"] or ""
    v = await _visit(o, ob)
    v = v if v and mine(v, scope) else None
    who = await _who(o, ob, v, scope)
    start, med, dur = _start(nou.get("la")), _s(nou.get("med")), _i(nou.get("dur")) or int((v or {}).get("duration_min") or 60)
    # отключённому телефону отвечают раньше, чем читают час нажатия
    why: dict = {"cod": "telefon_oprit" if o["cod"] == tel.FARA_DREPT and o["apasat"] is None else o["cod"] or ""}
    if o["cod"] == tel.OCUPAT and start and med in eng.DOCTORS and (scope is None or med == scope):
        why.update(await _busy(med, start, dur, (v or {}).get("id"), scope))
    out = {"id": o["id"], "op": op, "by": o["by_name"] or "", "who": who, "why": why, "acts": await _acts(o, op, ob, nou, v, who, scope),
           "ask": {"la": _wall(start), "dk": med if med in eng.DOCTORS else "", "med": eng.DOCTORS.get(med, ""),
                   "serv": eng.SERVICES.get(_s(nou.get("serv")), {}).get("ro", ""), "mark": _mark(op, nou), "cine": _s(nou.get("cine"))}}
    if v:
        out["viz"] = {"id": v["id"], "la": _wall(v["starts_at"]), "dk": v["doctor_id"] or "", "med": v["doctor"] or "", "st": v["status"]}
    return out


async def _acts(o: dict, op: str, ob: dict, nou: dict, v: dict | None, who: dict | None, scope: str | None) -> list[str]:
    """Кнопки по тому, как визит стоит сейчас, а не каким его застало поручение."""
    if op == "programeaza" or op == "muta" and v and v["status"] == "cancelled":
        return [RENUNTA, ALEGE] if who and await _cerere(op, ob) is not None else [INTELES]
    if v is None or v["status"] != "confirmed":
        return [INTELES]
    start, med = _start(nou.get("la")), _s(nou.get("med"))
    if op == "muta" and start:
        if v["starts_at"] == start and v["doctor_id"] == med:
            return [RAMANE]
        shut = (o["cod"] in (tel.OCUPAT, tel.INCHIS_ORA, tel.FARA_MEDIC) or med not in eng.ACTIVE_DOCTORS
                or scope is not None and med != scope or eng.is_past(start))
        return [RAMANE, ALEGE if shut else MUTA]
    if op == "anuleaza" and o["cod"] != tel.TRECUT and _s(nou.get("cine")) in db.CANCEL_BY:
        return [RAMANE, ANULEAZA]
    return [INTELES]


async def _cerere(op: str, ob: dict) -> dict | None:
    """Заявка, по которой записывали: {} — записывали без неё, None — её уже решили или решать её не вошедшему."""
    cer = _d(ob.get("cer")) if op == "programeaza" else {}
    if not cer:
        return {}
    c = await db.cerere_get(_s(cer.get("id"))) if auth.can(request_user(), PERM_CERERI) else None
    return {"id": c["id"], "rev": c["rev"]} if c and c["state"] in db.CERERE_OPEN else None


async def window(id: str) -> dict | None:
    """Окно записи взамен невошедшей: чем его заполнить и чья фиша; None — записывать некого."""
    o, scope = await db.inbox_order(id), my_scope()
    ob, nou = _parts(o)
    v = await _visit(o, ob)
    v = v if v and mine(v, scope) else None
    who, cer = await _who(o, ob, v, scope), await _cerere(o["op"] or "", ob)
    if who is None or cer is None:
        return None
    serv, med, now = _s(nou.get("serv")), _s(nou.get("med")), datetime.now(eng.TZ)
    dur = _i(nou.get("dur")) or int((v or {}).get("duration_min") or 60)
    out: dict = {"name": who["name"], "phone": who["phone"]}
    if v and not serv:
        serv = v["service_id"] or ""
    if serv in eng.SERVICES:
        out["service"] = serv
    if eng.dur_ok(dur) and dur != (eng.svc_duration(serv) if serv in eng.SERVICES else 0):
        out["duration"] = dur
    if med in eng.ACTIVE_DOCTORS and (scope is None or med == scope):
        out["doctor"] = med
        start = max(_start(nou.get("la")) or now, now)
        if free := await eng.hold_starts(med, start, dur):
            out |= {"date": free[0].astimezone(eng.TZ).date().isoformat(), "time": free[0].astimezone(eng.TZ).strftime("%H:%M")}
    people = await db.pick_rows([who["pid"]]) if who.get("pid") else []
    return {"preset": out, "cerere": cer or None, "people": people}


# ---------- ответ человека ----------


async def refusal(id: str) -> JSONResponse | None:
    """Можно ли решать этот вопрос вошедшему: чужой, неизвестный или уже решённый — ответом."""
    o = await db.inbox_order(id)
    if o is None or not order_seen(o, (request_user() or {}).get("id"), my_scope()):
        return msg_json(False, "other_doctor" if o else "", status=403 if o else 404)
    if o["st"] == db.POR_ASTEAPTA:
        return None
    there = (o["inchis_de"] or "").endswith(tel.SUFFIX)
    return msg_json(False, "por_rezolvat" if there else "", text="" if there else DONE_HERE, status=409)


async def close(id: str) -> bool:
    if not await tel.inchide(id, (request_user() or {}).get("name") or ""):
        return False
    app_loop.wake()
    return True


async def give_up(id: str) -> bool:
    """Закрыть, ничего не меняя в журнале: в летописи остаётся, кто так решил."""
    if not await close(id):
        return False
    o = await db.inbox_order(id)
    ob, nou = _parts(o)
    v = await _visit(o, ob)
    who, start = await _who(o, ob, v, None) or {}, _start(nou.get("la")) or (v or {}).get("starts_at")
    doc = eng.DOCTORS.get(_s(nou.get("med")), "") or (v or {}).get("doctor") or ""
    what = " · ".join(x for x in (WHAT.get(o["op"] or "", "modificare"), start and start.astimezone(eng.TZ).strftime("%d.%m %H:%M"), doc,
                                  o["by_name"] and f"trimis de {o['by_name']}") if x)
    text, name = f"De pe telefon, nu a intrat: {what}. Închis fără schimbări în jurnal", (request_user() or {}).get("name") or ""
    if who.get("pid") and not await db.patient_gone(who["pid"]):
        await db.log_event(who["pid"], "telefon", text, actor=name)
    else:       # фиши нет, а имени в общей ленте не место
        await db.log_clinic_event("telefon", text, name)
    return True


class Answer:
    """Действие за компьютером взамен невошедшего поручения; `deny` — отвечать поздно или не вошедшему."""

    def __init__(self, id: str = "", deny: JSONResponse | None = None):
        self.id, self.deny = id, deny

    async def done(self) -> None:
        if self.id:
            await close(self.id)

    async def nota(self) -> str:
        """Заметка невошедшей записи: визит, поставленный взамен, получает её же."""
        o = await db.inbox_order(self.id) if self.id else None
        return _s(_parts(o)[1].get("nota")).strip()[:tel.NOTA_MAX] if o and o["op"] == "programeaza" else ""


@contextlib.asynccontextmanager
async def answering(body: dict):
    """Ключ `por` тела команды журнала: какое поручение она закрывает; нет ключа — обычная команда."""
    if "por" not in body:
        yield Answer()
        return
    if not isinstance(body["por"], str):
        yield Answer(deny=msg_json(False, "bad", status=422))
        return
    async with tel.desk:
        yield Answer(body["por"], await refusal(body["por"]))
