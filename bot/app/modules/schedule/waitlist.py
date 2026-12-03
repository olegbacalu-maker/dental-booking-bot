"""«Locuri eliberate» на главной и свой экран: места с желающими, «Mută», «Mutări».

Правило «кому место подходит» — `core/waitlist.py`; здесь — что видит стойка и одна
функция переноса по месту. Перенос — только общим швом `routes._move_appt`: те же
проверки и та же летопись, что у перетаскивания; прямого `db.move_appointment` здесь нет
(держит `test_structure`). Сам `_move_appt` прошлое не запрещает и в часах клиники требует
только `MOVE_FIT` минут — поэтому «место ещё впереди» и «визит влезает целиком» проверяет
`probe` до вызова.

«Mută» — два нажатия: промах мышью одним щелчком двигал бы чужого пациента. Первое — проба
(`probe`, ничего не пишет), строка отвечает «Confirmă: joi 14:00»; второе — перенос (`move`). Отказ — коротким словом сервера в
строке человека.

Данные раздела главной едут в конверте живого канала (`desk.earlier`): только сохранённое
и проба занятости, ни одного «сейчас» в строках. Строка места уходит сама, когда место
заняли или его время прошло, — тело меняется один раз.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from ... import db
from ... import engine as eng
from ...core import plink_loop
from ...core import sms_plan as splan
from ...core import waitlist as cw
from ...core.auth import PERM_PLACES, can, request_user
from ...core.visits import when_words

LIST_DAYS = (7, 30, 90)       # отбор периода экрана «Locuri eliberate»
LIST_KINDS = ("all", "won", "open")
# исход места словом — одно имя на экран и раздел; `open` — «ещё свободно»
OUTCOME = {db.OFFER_OPEN: "deschis", db.OFFER_FILLED: "mutat", db.OFFER_TAKEN: "ocupat manual",
           db.OFFER_PASSED: "a trecut", db.OFFER_DROPPED: "închis de recepție"}
CAUSE = {"cancel": "eliberat prin anulare", "move": "eliberat prin mutare",
         "chain": "eliberat de o mutare pe un loc"}


def _who(how: str, by: str) -> str:
    return "automat" if how == db.MOVED_AUTO else (by or "recepție")


def _person(a, q: int) -> dict:
    return {"appt": a["id"], "pid": a["patient_id"], "q": q, "name": a["name"] or "—",
            "phone": a["phone"] or "", "now": when_words(a["starts_at"]), "lab": bool(a.get("lab"))}


def _place(o, n: int, shown: list) -> dict:
    t = o["slot_at"].astimezone(eng.TZ)
    return {"id": o["id"], "doctor_id": o["doctor_id"], "doctor": o["doctor"],
            "when": when_words(o["slot_at"]), "date": t.date().isoformat(),
            "time": t.strftime("%H:%M"), "minutes": int(o["slot_min"]), "cause": o["cause"],
            "n": n, "people": [_person(a, q) for q, a in shown]}


def _shown(people: list, invs: dict) -> list:
    """Кого строка места показывает: первых `cw.PEOPLE` очереди и всех дальше неё, кто нажал
    «Vreau», — ответ из второй волны иначе остался бы невидим стойке. Пара (место в очереди, запись)."""
    return [(i + 1, a) for i, a in enumerate(people)
            if i < cw.PEOPLE or (a["id"] in invs and invs[a["id"]]["state"] == db.INVITE_WANT)]


def _asked(i) -> bool:
    """Приглашённый просил место: «Vreau» ждёт стойку или место получено после нажатия. Нажатие,
    после которого место ушло другому, не видно — приглашение хранит последний ответ."""
    return i["state"] == db.INVITE_WANT or (i["state"] == db.INVITE_WON and i["pressed_at"] is not None)


def sms_counts(invs: list) -> dict:
    """SMS о месте и просьбы по ним — строка места «SMS: 3 trimise · 1 a cerut» и колонка экрана."""
    sent = [i for i in invs if int(i["wave"] or 0) > 0]
    return {"sent": len(sent), "asked": sum(1 for i in sent if _asked(i))}


def _hhmm(v) -> str:
    return v.astimezone(eng.TZ).strftime("%H:%M") if v else ""


async def _sms_view(row: dict, o, shown: list, invs: dict, now: datetime) -> dict:
    """SMS о месте в строке места (Premium): у места — волна, сколько ушло и сколько просили,
    когда уйдёт SMS (день ISO и час — стойка сама скажет «la 14:10» или «joi la 09:00»), почему
    нет; у человека — `sent` / `want` / `no` с часом, днём SMS и доставкой, `call` с причиной,
    почему SMS ему не уйдёт, или `wait` — SMS ещё уйдёт (пауза, волна, часы клиники). Только
    сохранённое и часы: тело канала неподвижно при неизменных данных."""
    from . import offer
    s = offer.settings()
    since = cw.day_start(now)
    hold = o["hold"]
    send = o["send_at"] if o["send_at"] and int(o["wave"]) == 0 and hold in ("", "quiet") else None
    local = send.astimezone(eng.TZ) if send else None
    row["sms"] = {"wave": int(o["wave"]), "hold": hold, "hold_text": offer.hold_text(hold, s),
                  "send_at": when_words(send) if send else "",
                  "send_day": local.date().isoformat() if local else "",
                  "send_hm": local.strftime("%H:%M") if local else "",
                  **sms_counts(list(invs.values()))}
    dlr = await db.sms_states_of([splan.offer_idem(o["id"], a["id"]) for _, a in shown
                                  if a["id"] in invs])
    for person, (_, a) in zip(row["people"], shown):
        i = invs.get(a["id"])
        if i is not None and i["state"] in db.INVITE_LIVE:
            person["sms"] = {"state": i["state"], "at": _hhmm(i["pressed_at"] or i["created_at"]),
                             "day": when_words(i["created_at"]),
                             "dlr": offer.DLR_WORDS.get(dlr.get(splan.offer_idem(o["id"], a["id"]), ""), ""),
                             "why": "", "why_text": ""}
            continue
        why = await offer.person_why(o, a, since)
        if why:
            person["sms"] = {"state": "call", "at": "", "why": why, "why_text": offer.WHY_SMS.get(why, "")}
        elif hold in offer.CALL_HOLDS:
            person["sms"] = {"state": "call", "at": "", "why": hold, "why_text": row["sms"]["hold_text"]}
        else:
            person["sms"] = {"state": "wait", "at": "", "why": "", "why_text": ""}
    return row


async def _desk_place(o, people: list, now: datetime) -> dict:
    from . import offer
    if not offer.on():
        return _place(o, len(people), [(i + 1, a) for i, a in enumerate(people[:cw.PEOPLE])])
    invs = {i["appt_id"]: i for i in await db.invites_of(o["id"])}
    shown = _shown(people, invs)
    return await _sms_view(_place(o, len(people), shown), o, shown, invs, now)


def _moved_sms(r, invite_id: int, now: datetime) -> dict:
    from . import offer
    st = offer.moved_sms(r["moved_sms"], r["won_wave"], invite_id, r["settled_at"], now)
    return {"sms": st, "sms_text": offer.MOVED_SMS_WORDS[st]}


def _moved_row(r, now: datetime) -> dict:
    t = r["slot_at"].astimezone(eng.TZ)
    return {"id": r["id"], "pid": r["patient_id"], "name": r["name"] or "—", "doctor": r["doctor"],
            "to": when_words(r["slot_at"]), "date": t.date().isoformat(),
            "from": when_words(r["moved_from"]) if r["moved_from"] else "",
            "by": _who(r["moved_how"], r["moved_by"]), "appt": r["appt_id"], **_moved_sms(r, r["id"], now)}


async def desk(now: datetime, scope: str | None = None) -> dict:
    """Раздел «Locuri eliberate» правой колонки главной.

    `n` — мест с желающими (число в заголовке); `n_wait` — записей с галочкой с сегодняшнего
    дня (раздел стоит, пока они есть, и при нуле мест); `places` — места и первые желающие;
    `moved` — переносы на места сегодня («Mutări azi»); `waiting` — первые желающие (кто
    ждёт, когда мест нет); `send` — можно ли «Trimite acum» (право мест: SMS тратят пакет, врачу
    кнопка ответила бы отказом). Врачу — только его места и его
    желающие, учётке без врача — ничего."""
    if scope == "":
        return {"n": 0, "n_wait": 0, "places": [], "moved": [], "waiting": [], "send": False}
    places = [await _desk_place(o, people, now) for o, people in await cw.open_places(now, scope)]
    since = cw.day_start(now)
    moved = [_moved_row(r, now) for r in await db.invites_won_since(since, splan.MOVED_PREFIX)
             if scope is None or r["doctor_id"] == scope]
    waiting = [{"appt": r["id"], "pid": r["patient_id"], "name": r["name"] or "—", "doctor": r["doctor"]}
               for r in await db.earlier_waiting(since, cw.PEOPLE, scope)]
    return {"n": len(places), "n_wait": await db.earlier_count(since, scope), "places": places,
            "moved": moved, "waiting": waiting, "send": can(request_user(), PERM_PLACES)}


async def probe(offer_id: int, appt_id: int) -> str:
    """Можно ли перенести запись `appt_id` на место `offer_id` прямо сейчас: «» — да, иначе
    код отказа. Ничего не пишет."""
    o = await db.offer_get(offer_id)
    if o is None or o["state"] != db.OFFER_OPEN:
        return "wl_closed"
    if o["slot_at"] <= datetime.now(eng.TZ):
        return "wl_past"
    if not await cw.place_free(o):
        return "wl_taken"
    return await cw.fits(o, await db.earlier_appt(appt_id))


_MOVE_REFUSAL = {"conflict": "wl_taken", "dup": "wl_dup", "mv_gone": "wl_gone",
                 "mv_closed": "wl_gone", "outside": "wl_fit", "outside_doc": "wl_fit"}


async def move(offer_id: int, appt_id: int, how: str = db.MOVED_DESK) -> str:
    """Перенос записи на место — общим швом `_move_appt`; одна функция на «Mută» стойки
    (`desk`) и перенос по нажатию пациента (`auto`, подпись — вошедший вызывающего). Удача —
    приглашение `won` (кто, откуда, когда), код ссылки — итог `moved`, место `filled`, прочие
    приглашения места и этой записи проигрывают; прежнее место перенесённого освобождается тем
    же швом с причиной `chain`. Отказ — код, запись не тронута."""
    from . import routes
    if how not in (db.MOVED_DESK, db.MOVED_AUTO):
        raise ValueError(how)
    if code := await probe(offer_id, appt_id):
        return code
    o = await db.offer_get(offer_id)
    a = await db.earlier_appt(appt_id)
    n_want = len(await cw.candidates(o))
    inv = await db.invite_live(offer_id, appt_id)
    link = inv["code"] if inv and inv["code"] else None
    # пока запись переезжает, её начало уже не то, что у кода: уборка закрыла бы код победителя
    held = await db.plink_hold(link) if link else None
    t = o["slot_at"].astimezone(eng.TZ)
    code = await routes._move_appt(appt_id, t.date().isoformat(), t.strftime("%H:%M"),
                                   o["doctor_id"], chain=offer_id)
    if code not in ("ok_move", "room_busy"):
        if held:
            await db.plink_unhold(link, held)
        return _MOVE_REFUSAL.get(code, "wl_gone")
    by = db._actor_now()
    if inv is None or not await db.invite_won(inv["id"], how, by, a["starts_at"]):
        await db.invite_add(offer_id, appt_id, a["patient_id"], a["starts_at"], db.INVITE_WON,
                            moved_how=how, moved_by=by, moved_from=a["starts_at"])
    if held:
        await db.plink_result([link], db.LINK_MOVED)
    await db.offer_close(offer_id, db.OFFER_FILLED, by=by, n_want=n_want)
    await db.plink_mark_closed(await db.invites_lose_appt(appt_id, "gone"))
    plink_loop.wake()
    await cw.sweep(datetime.now(eng.TZ))
    if link and how == db.MOVED_DESK:
        # пациенту ушла SMS о месте — о переносе стойкой он узнаёт тем же каналом
        from . import offer
        await offer.after_move(o, inv, inv["pressed_at"] if inv["state"] == db.INVITE_WANT else None)
    return "ok_wl_move"


async def drop(offer_id: int) -> str:
    """Крестик «Nu mai arăta acest loc»: место закрыто стойкой."""
    o = await db.offer_get(offer_id)
    if o is None or o["state"] != db.OFFER_OPEN:
        return "wl_closed"
    await db.offer_close(offer_id, db.OFFER_DROPPED, by=db._actor_now(),
                         n_want=len(await cw.candidates(o)))
    plink_loop.wake()
    return "ok_wl_drop"


def own_offer(o, scope: str | None) -> bool:
    return scope is None or (bool(scope) and o["doctor_id"] == scope)


async def places_list(now: datetime, days: int, doctor: str, kind: str,
                      scope: str | None) -> dict:
    """Экран «Locuri eliberate»: места за период с исходами, переносы, сводка.

    Исход открытого места читается, а не пишется: впереди и свободно — «deschis», занято —
    «ocupat manual», время прошло — «a trecut» (закроет его следующая запись мест)."""
    since = cw.day_start(now) - timedelta(days=days)
    doctors: dict = {}
    rows = []
    for r in await db.offers_since(since, splan.MOVED_PREFIX):
        if scope is not None and r["doctor_id"] != scope:
            continue
        doctors.setdefault(r["doctor_id"], r["doctor"])
        if doctor and r["doctor_id"] != doctor:
            continue
        state = r["state"]
        n = int(r["n_want"])
        if state == db.OFFER_OPEN:
            if r["slot_at"] <= now:
                state = db.OFFER_PASSED
            elif not await cw.place_free(r):
                state = db.OFFER_TAKEN
            n = len(await cw.candidates(r)) if state == db.OFFER_OPEN else n
        if kind == "won" and state != db.OFFER_FILLED or kind == "open" and state != db.OFFER_OPEN:
            continue
        t = r["slot_at"].astimezone(eng.TZ)
        row = {"id": r["id"], "doctor_id": r["doctor_id"], "doctor": r["doctor"],
               "when": when_words(r["slot_at"]), "date": t.date().isoformat(),
               "minutes": int(r["slot_min"]), "cause": r["cause"], "cause_label": CAUSE.get(r["cause"], ""),
               "state": state, "outcome": OUTCOME[state], "n": n, "by": r["closed_by"],
               "closed_at": (r["state_at"].astimezone(eng.TZ).strftime("%d.%m, %H:%M")
                             if r["state"] != db.OFFER_OPEN else ""),
               "moved": None}
        if r["invite_id"] is not None:
            row["moved"] = {"pid": r["patient_id"], "name": r["name"] or "—",
                            "from": when_words(r["moved_from"]) if r["moved_from"] else "",
                            "by": _who(r["moved_how"], r["moved_by"]), "appt": r["won_appt"],
                            "at": r["settled_at"].astimezone(eng.TZ).strftime("%d.%m, %H:%M"),
                            **_moved_sms(r, r["invite_id"], now)}
        row["hold"] = r["hold"]
        rows.append(row)
    await _list_sms(rows)
    sums = {s: sum(1 for x in rows if x["state"] == s) for s in db.OFFER_STATES}
    from . import offer
    return {"days": days, "doctor": doctor, "kind": kind, "rows": rows, "n": len(rows), "sums": sums,
            "doctors": [{"id": k, "name": v} for k, v in sorted(doctors.items(), key=lambda kv: kv[1])],
            "keep_days": db.WAITLIST_KEEP_DAYS,
            "sms": {"on": offer.on(), "n": sum(x["sms"]["sent"] for x in rows)}}


async def _list_sms(rows: list) -> None:
    """Колонка «SMS» экрана мест: сколько ушло и сколько просили, у места без SMS — причина словом.
    Приглашения всех строк — одной выборкой."""
    from . import offer
    s = offer.settings()
    invs: dict = {}
    for i in await db.invites_of_offers([x["id"] for x in rows]):
        invs.setdefault(i["offer_id"], []).append(i)
    for x in rows:
        hold = x.pop("hold")
        x["sms"] = {**sms_counts(invs.get(x["id"], [])), "hold": hold, "hold_text": offer.hold_text(hold, s)}


def parse_days(v: str) -> int:
    return int(v) if v.isdigit() and int(v) in LIST_DAYS else 30


def today_of(now: datetime) -> date:
    return now.astimezone(eng.TZ).date()
