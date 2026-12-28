"""Бронь часа с телефона: посылка → журнал → запечатанный ответ, занятые часы врачей, обрывы, гонки, тишина без телефонов."""
from __future__ import annotations

import asyncio
import io
import json
import os
import pathlib
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta

import test_app_phones as tph
import test_cereri as tc
import test_plink as tp
import test_sms as ts
from harness import BOT, FIXTURES, PYTHON, Client, Result, Server, _rmtree_settled, add_appt, appt_id, clinic_today

KEYS = tc.FIX["keys"]
CODES = set(tc.FIX["codes"]["rez_program"])
STATES = set(tc.FIX["codes"]["rez_state"])


def _new_id() -> str:
    return tph._b64(secrets.token_bytes(16))


class RezStand(tph.PhoneStand):
    """Двойник сервера с бронями: ответы и снимки; `drop` — принять ответ, но подтверждение потерять."""

    def __init__(self):
        super().__init__()
        self.want: set[str] = set()
        self.replies: dict[str, list[dict]] = {}
        self.snaps: dict[str, dict] = {}
        self.snap_calls: list[dict] = []
        self.drop, self.snap_code = False, ""

    def op_take(self, b: dict, dev: str):
        st, body = super().op_take(b, dev)
        if st == 200:
            body = {**body, "phones": [{**p, "want": p["id"] in self.want} for p in body["phones"]],
                    "items": [i for i in body["items"] if i["kind"] in b["kinds"]]}
        return st, body

    def op_answer(self, b: dict, dev: str):
        if self.answer_mode == "down":
            return 503, None
        ours = [a for a in b["items"] if "res" in a]
        st, body = super().op_answer({"items": [a for a in b["items"] if "res" not in a]}, dev)
        for a in ours:
            self.replies.setdefault(a["id"], []).append(a)
            self.rows[a["id"]]["st"] = "answered"
            body["done"].append(a["id"])
        return (503, None) if self.drop else (st, body)

    def op_snap(self, b: dict, dev: str):
        self.snap_calls.append(b)
        if self.snap_code:
            return self._no(403, self.snap_code)
        old, whole = self.snaps.get(b["phone"]), "ct" in b
        if old and (b["seq"] < old["seq"] or whole and b["seq"] == old["seq"]) or not whole and (not old or b["seq"] != old["seq"]):
            return 409, {"ok": False, "code": "seq_old", "seq": old["seq"] if old else -1}
        if whole:
            self.snaps[b["phone"]] = b
        return 200, {"ok": True}


class Hand:
    """Сам телефон: печатает просьбы и вскрывает ответы своим ключом."""

    def __init__(self, w: "World", pid: str, who: str = "phone"):
        from Cryptodome.PublicKey import ECC
        self.w, self.pid, self.pk = w, pid, KEYS[who]["pk"]
        self.sk = ECC.construct(curve="p256", d=int.from_bytes(tph._raw(KEYS[who]["d"]), "big"))

    def send(self, body: dict, id: str = "", *, sk=None, **over) -> str:
        w, id = self.w, id or _new_id()
        info, aad = w.ak.bind("rezervare", w.clinic, w.stand.key["kid"], id, self.pid)
        plain = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
        c = w.ak._cipher("rezervare", w.ak._public(w.stand.key["pk"]), sk or self.sk, info)
        ct = c.seal(plain + b" " * (-len(plain) % 256), aad)
        w.stand.rows[id] = {"st": "wait", "it": {"id": id, "kind": "rezervare", "v": 1, "kid": w.stand.key["kid"], "phone": self.pid,
                                                 "enc": w.ak.b64(c.enc), "ct": w.ak.b64(ct), "at": tc._z(tc._now()), "src": None, **over}}
        return id

    def ask(self, at: datetime, minutes: int = 60, med: str = "d2", id: str = "", **kw) -> str:
        return self.send({"v": 1, "op": "pune", "med": med, "zi": at.strftime("%Y-%m-%d"), "ora": at.strftime("%H:%M"),
                          "min": minutes, "t": tc._z(tc._now()), **kw}, id)

    def cancel(self, rez: str) -> str:
        return self.send({"v": 1, "op": "anuleaza", "rez": rez, "t": tc._z(tc._now())})

    def _open(self, kind: str, ref, enc: str, ct: str) -> tuple[dict, int]:
        w = self.w
        info, aad = w.ak.bind(kind, w.clinic, w.stand.key["kid"], ref, self.pid)
        plain = w.ak._cipher(kind, self.sk, w.ak._public(w.stand.key["pk"]), info, tph._raw(enc)).unseal(tph._raw(ct), aad)
        return json.loads(plain), len(plain)

    def read(self, id: str) -> tuple[str, dict]:
        """(уведомление, содержимое) последнего ответа."""
        a = self.w.stand.replies[id][-1]
        return a["res"], self._open("raspuns", id, a["enc"], a["ct"])[0]

    def cod(self, id: str) -> str:
        return self.read(id)[1]["cod"] if id in self.w.stand.replies else "-"

    def ore(self) -> tuple[dict, int]:
        s = self.w.stand.snaps[self.pid]
        return self._open("ore", s["seq"], s["enc"], s["ct"])


class World(tph.World):
    def __init__(self, d: pathlib.Path):
        super().__init__(d)
        self.stand.close()
        self.stand = RezStand()
        tp._license(d, {"url": self.stand.url, "token": ts.TOKEN}, {})

    async def up(self) -> None:
        await super().up()
        from app import engine as eng
        from app.core import app_rez
        self.eng, self.rez = eng, app_rez
        for known in (app_rez._want, app_rez._saved, app_rez._tried, app_rez._mute):
            known.clear()
        app_rez.attach()
        await app_rez.startup()

    @contextmanager
    def swap(self, **fakes):
        """Двери базы, какими их видит только приём броней."""
        real = self.db
        self.rez.db = type("Db", (), {"__getattr__": lambda _, n: fakes[n] if n in fakes else getattr(real, n)})()
        try:
            yield
        finally:
            self.rez.db = real

    async def hand(self, uid: str = "u1", who: str = "phone") -> Hand:
        return Hand(self, await self.linked(uid, pk=KEYS[who]["pk"]), who)

    def at(self, days: int, h: int, m: int = 0) -> datetime:
        d = datetime.now(self.eng.TZ).date() + timedelta(days=days)
        return datetime(d.year, d.month, d.day, h, m, tzinfo=self.eng.TZ)

    async def holds(self, where: str = "rez_id IS NOT NULL") -> list[tuple]:
        return [(r["rez_id"], r["source"], r["status"]) for r in await self.db._fetch(
            f"SELECT rez_id, source, status FROM appointments WHERE {where} ORDER BY id")]

    async def visit(self, name: str, tel: str, at: datetime, doc: str = "d2", minutes: int = 60, **kw):
        return await self.db.admin_add(name, tel, "Consultație", self.eng.DOCTORS[doc], at, doctor_id=doc, service_id="consult",
                                       duration_min=minutes, rooms=self.eng.room_plan(doc), **kw)

    async def answered(self, hand: Hand, id: str) -> tuple[str, str]:
        await self.loop.tick()
        res, body = hand.read(id) if id in self.stand.replies else ("-", {"cod": "-"})
        return res, body["cod"]

    def expire(self, days: int) -> None:
        """Файл лицензии: `days` < 0 — срок и льгота вышли."""
        now, z = tc._now(), lambda t: t.strftime(tp.lr.TS)
        self.seq = getattr(self, "seq", 5) + 1
        until = now + timedelta(days=days)
        claim = dict(tp.lr.gen.CLAIMS["valid"], seq=self.seq, issued_at=z(now - timedelta(days=90 if days < 0 else 0)), valid_until=z(until),
                     grace_until=z(until + timedelta(days=5)), renew={"url": self.stand.url, "token": ts.TOKEN}, features={})
        payload = tp.lr.gen.claim_bytes(claim)
        (self.d / "license.json").write_text(tp.lr.gen.envelope(payload, tp.lr.gen.sign(payload, tp.lr.gen.load_key())), encoding="utf-8")


# ---------- сцены ----------


async def _s_place(w: World) -> None:
    """Бронь и отмена целиком: журнал, ответ, колокольчик, список желающих, повтор."""
    from app.core import notices, waitlist
    await w.staffed()
    h = await w.hand()
    w.check("вид объявлен вместе с крючком", "rezervare" in w.stand.key["kinds"], True)
    poked, freed = [], []
    poke, free = notices.poke, waitlist.freed

    async def spy(*a, **kw):
        freed.append((a[0], a[2], a[3], a[5], kw["appt_id"]))
        return await free(*a, **kw)
    notices.poke, waitlist.freed = lambda: poked.append(1), spy
    at = w.at(3, 10)
    a = h.ask(at, 45)
    w.check("бронь встала, ответ — ok", await w.answered(h, a), ("ok", "booked"))
    body = h.read(a)[1]
    w.check("ответ: что просили, без имён", {k: body[k] for k in ("v", "med", "zi", "ora", "min", "alt")},
            {"v": 1, "med": "d2", "zi": f"{at:%Y-%m-%d}", "ora": "10:00", "min": 45, "alt": []})
    w.check("поля ответа — и ничего больше", sorted(body), ["alt", "cod", "med", "min", "ora", "t", "v", "zi"])
    row = (await w.db._fetch("SELECT * FROM appointments WHERE rez_id = ?", a))[0]
    w.check("строка: чья, с какого телефона, минуты", (row["rez_by"], row["rez_name"], row["rez_tel"], row["duration_min"], row["patient_id"]),
            ("u1", "Dir Popa", h.pid, 45, None))
    w.check("телефон отмечен, колокольчик разбужен", ((await w.db.app_phone_get(h.pid))["used_at"] is not None, len(poked)), (True, 1))
    b = h.cancel(a)
    w.check("отмена — молча", await w.answered(h, b), ("quiet", "cancelled"))
    w.check("час предложен желающим: тот же врач, начало, минуты", freed, [("d2", at, 45, "cancel", row["id"])])
    b = h.cancel(a)
    w.check("вторая отмена — не отказ, места второй раз нет", (await w.answered(h, b), len(freed)), (("quiet", "cancelled"), 1))
    w.check("отмена неизвестной брони", await w.answered(h, h.cancel(_new_id())), ("quiet", "cancelled"))

    async def broken(*a, **kw):
        raise RuntimeError("сбой")
    waitlist.freed = broken
    a = h.ask(at)
    await w.loop.tick()
    b = h.cancel(a)
    w.check("список желающих сломался — отмена всё равно подтверждена", await w.answered(h, b), ("quiet", "cancelled"))
    notices.poke, waitlist.freed = poke, free
    log = [r["text"] for r in await w.db._fetch("SELECT text FROM activity WHERE kind = 'rezervare' ORDER BY id")]
    w.check("летопись клиники: по строке на дело", [x.split(":")[0] for x in log],
            ["Oră rezervată de pe telefon", "Rezervare anulată de pe telefon"] * 2)


async def _s_refuse(w: World) -> None:
    """Каждый отказ § 0.2 — своим кодом; отвечает только тот, чей ключ в таблице."""
    await w.staffed()
    h, other = await w.hand(), await w.hand("u2", "stranger")
    at = w.at(3, 10)
    await w.visit("Pac Unu", "022811001", at)
    seen: dict[str, str] = {}

    async def refused(name: str, code: str, id: str, by: Hand = h, res: str = "no") -> dict:
        got = await w.answered(by, id)
        w.check(name, got, (res, code))
        seen[code] = name
        return by.read(id)[1] if id in w.stand.replies else {}

    body = await refused("час занят", "busy", h.ask(at))
    w.check("три часа взамен, ближние первыми", [(x["med"], x["zi"], x["ora"]) for x in body["alt"]],
            [("d2", f"{at:%Y-%m-%d}", o) for o in ("09:00", "11:00", "08:45")])
    x = body["alt"][0]
    w.check("предложенный час принимается", await w.answered(h, h.ask(at.replace(hour=int(x["ora"][:2]), minute=int(x["ora"][3:])))), ("ok", "booked"))
    await refused("час прошёл", "past_hour", h.ask(w.at(-1, 10)))
    await refused("вне часов клиники", "closed", h.ask(w.at(3, 5)))
    await refused("врача нет", "no_doctor", h.ask(at, med="d99"))
    await refused("длительность не та", "bad_dur", h.ask(at, 7))
    await refused("отрицательная длительность", "bad_dur", h.ask(at, -30))
    base = {"v": 1, "op": "pune", "med": "d2", "zi": f"{at:%Y-%m-%d}", "ora": "15:00", "min": 30, "t": tc._z(tc._now())}
    for name, change in {"версия новее": {"v": 2}, "версия true": {"v": True}, "дело незнакомое": {"op": "muta"}, "день не день": {"zi": "2026-02-31"},
                         "час не час": {"ora": "25:00"}, "минуты вне шага": {"ora": "15:03"}, "врач — список": {"med": ["d2"]},
                         "минуты строкой": {"min": "30"}, "минуты с запасом": {"min": 10**30}, "цифры чужие": {"ora": "١٥:٠٠"}}.items():
        await refused(name, "old_program", h.send({**base, **change}))
    await refused("отмена без номера", "old_program", h.send({"v": 1, "op": "anuleaza", "rez": "x'--", "t": base["t"]}), res="quiet")
    w.check("из кривых посылок в журнал не попало ничего", len(await w.holds()), 1)

    mine = h.ask(w.at(4, 9))
    await w.loop.tick()
    await refused("чужая отмена", "no_right", other.cancel(mine), other, "quiet")
    w.check("чужая бронь цела", (await w.holds(f"rez_id = '{mine}'"))[0][2], "confirmed")
    hold = (await w.db._fetch("SELECT id FROM appointments WHERE rez_id = ?", mine))[0]["id"]
    await w.visit("Pac Doi", "022811002", w.at(4, 9), hold=hold)
    await refused("пациент уже вписан", "cancel_filled", h.cancel(mine), res="quiet")

    for i in range(w.eng.FREE_DAYS + 1):
        for hh in range(7, 21):
            await w.db.add_note(w.eng.DOCTORS["d4"], w.at(i, hh), "Plin", doctor_id="d4")
    await refused("свободного нет во всём горизонте", "busy_none", h.ask(w.at(1, 10), med="d4"))

    n = 0
    while len(await w.db.phone_holds(h.pid, w.rez._now(), w.rez._now())) < 21:      # одна из них уже с пациентом
        h.ask(w.at(5 + n // 10, 8 + n % 10), med="d3")
        n += 1
        await w.loop.tick()
    last = list(w.stand.rows)[-1]
    await refused("двадцать броней без пациента", "too_many_holds", h.ask(w.at(8, 10)))
    w.stand.rows[last]["st"] = "wait"
    w.check("повтор уже поставленной при полном счёте — прежний ответ", await w.answered(h, last), ("ok", "booked"))
    w.check("у другого телефона счёт свой", await w.answered(other, other.ask(w.at(8, 10))), ("ok", "booked"))

    # ключ — только из своей таблицы
    forged = h.send({**base, "zi": f"{w.at(9, 10):%Y-%m-%d}"}, sk=other.sk)
    as_other = h.send({**base, "zi": f"{w.at(9, 11):%Y-%m-%d}"}, phone=other.pid)
    nobody = h.send({**base, "zi": f"{w.at(9, 12):%Y-%m-%d}"}, phone="t_strain")
    old = h.send({**base, "t": tc._z(tc._now() - timedelta(days=3, minutes=1))})
    said = len(w.log.said)
    for _ in range(3):
        await w.loop.tick()
    w.check("чужая подпись, чужой номер телефона, незнакомый телефон, старая посылка — ни записи, ни ответа",
            ([i for i in (forged, as_other, nobody, old) if i in w.stand.replies], await w.holds("rez_id IS NOT NULL AND starts_at >= '" + w.db._iso(w.at(9, 0)) + "'")), ([], []))
    w.check("в логе о каждой — одна строка, а не по строке за проход", len(w.log.said) - said, 4)
    for i in (forged, as_other, nobody, old):
        w.stand.rows.pop(i)

    real, w.auth.phone_people = w.auth.phone_people, lambda: None
    later = h.ask(w.at(9, 9), med="d3")
    await w.loop.tick()
    w.check("учётки не читаются — ответа пока нет", later in w.stand.replies, False)
    w.auth.phone_people = lambda: [u for u in real() if u["id"] != "u1"]
    await refused("право отняли", "no_right", later)
    w.auth.phone_people = real
    gone = h.ask(w.at(9, 9), med="d3")
    await w.ap.remove(h.pid, "Dir Popa")
    await refused("телефон убран", "no_right", gone)
    w.check("от убранного телефона записи нет", await w.holds(f"rez_id = '{gone}'"), [])

    kept, gone = other.ask(w.at(9, 15), med="d3"), other.ask(w.at(9, 16), med="d3")
    await w.loop.tick()
    undo = other.cancel(gone)
    await w.loop.tick()
    w.expire(-20)
    await w.lic.refresh()
    w.check("программа в режиме чтения", w.lic.current().state, w.lic.st.READONLY)
    w.stand.calls.clear()
    cer = w.put(7)
    a, b = other.ask(w.at(9, 13), med="d3"), other.cancel(_new_id())
    await refused("«только чтение»: бронь", "readonly", a, other)
    await refused("«только чтение»: отмена", "readonly", b, other, "quiet")
    w.check("заявки пациентов ждут, спрошены только брони",
            (w.stand.st(cer), [c[1]["kinds"] for c in w.stand.calls if c[0] == "take"], "key" in w.stand.ops()), ("wait", [["rezervare"]] * 2, False))
    before = await w.holds()
    for id in (kept, gone, undo):
        w.stand.rows[id]["st"] = "wait"
    late = other.cancel(kept)
    w.check("ответ потерялся, и началось «только чтение»: повтор узнаёт, что бронь стоит, а отмена прошла",
            [await w.answered(other, x) for x in (kept, gone, undo, late)],
            [("ok", "booked"), ("quiet", "cancelled"), ("quiet", "cancelled"), ("quiet", "readonly")])
    w.check("и в журнал ничего не записано", await w.holds(), before)
    w.expire(30)
    await w.lic.refresh()
    w.check("оплатили — бронь ставится", await w.answered(other, other.ask(w.at(9, 13), med="d3")), ("ok", "booked"))
    w.check("названы все коды отказа образца", sorted(seen), sorted(CODES))


async def _s_breaks(w: World) -> None:
    """Повтор и обрыв на каждом шаге: одна строка, один и тот же ответ."""
    await w.staffed()
    h = await w.hand()

    async def restart() -> None:
        await w.down()
        await w.up()

    def boom(*a, **kw):
        raise RuntimeError("Dr. Activ 10:00 сбой")
    a = h.ask(w.at(3, 10))
    with w.swap(add_hold=boom):
        await w.loop.tick()
    await restart()
    w.check("упала до записи: после запуска бронь одна", (await w.answered(h, a), len(await w.holds())), (("ok", "booked"), 1))
    a = h.ask(w.at(3, 12))
    real, w.ak.seal_raspuns = w.ak.seal_raspuns, boom
    await w.loop.tick()
    w.ak.seal_raspuns = real
    w.check("упала после записи: ответа ещё нет, строка есть", (a in w.stand.replies, len(await w.holds(f"rez_id = '{a}'"))), (False, 1))
    await restart()
    w.check("после запуска — тот же ответ, строка одна", (await w.answered(h, a), len(await w.holds(f"rez_id = '{a}'"))), (("ok", "booked"), 1))
    a = h.ask(w.at(3, 14))
    w.stand.answer_mode = "down"
    await w.loop.tick()
    await restart()
    w.stand.answer_mode = "ok"
    w.check("ответ не дошёл", (await w.answered(h, a), len(await w.holds(f"rez_id = '{a}'"))), (("ok", "booked"), 1))
    a = h.ask(w.at(3, 16))
    w.stand.drop = True
    await w.loop.tick()
    w.stand.drop, w.stand.rows[a]["st"] = False, "wait"
    first = h.read(a)
    await w.loop.tick()
    w.check("подтверждение потеряно: ответ повторён слово в слово, кроме времени",
            ({**first[1], "t": 0}, len(w.stand.replies[a]), len(await w.holds(f"rez_id = '{a}'"))), ({**h.read(a)[1], "t": 0}, 2, 1))
    b = h.cancel(a)
    w.stand.answer_mode = "down"
    await w.loop.tick()
    await restart()
    w.stand.answer_mode = "ok"
    w.check("отмена с потерянным ответом", (await w.answered(h, b), (await w.holds(f"rez_id = '{a}'"))[0][2]), (("quiet", "cancelled"), "cancelled"))
    w.stand.rows[a]["st"] = "wait"
    w.check("повтор снятой брони её не возвращает", (await w.answered(h, a), len(await w.holds(f"rez_id = '{a}'"))), (("quiet", "cancelled"), 1))
    a = h.ask(w.at(4, 10))
    await w.loop.tick()
    hold = (await w.db._fetch("SELECT id FROM appointments WHERE rez_id = ?", a))[0]["id"]
    await w.visit("Pac Trei", "022811003", w.at(4, 10), hold=hold)
    w.stand.rows[a]["st"] = "wait"
    w.check("повтор брони, куда уже вписали пациента, — удача, а не «час не забронирован»", await w.answered(h, a), ("ok", "filled"))
    text = [r["text"] for r in await w.db._fetch("SELECT text FROM activity WHERE kind = 'rezervare'")]
    w.check("в летописи постановок столько же, сколько броней", sum("rezervată" in t for t in text), len(await w.holds()))
    w.check("текст исключения в лог не ушёл", [x for x in w.log.said if "10:00" in x or "Dr." in x], [])


async def _s_race(w: World) -> None:
    """Две брони и запись за столом на один час."""
    await w.staffed()
    h, other = await w.hand(), await w.hand("u2", "stranger")
    a, b = h.ask(w.at(3, 10)), other.ask(w.at(3, 10))
    await w.loop.tick()
    w.check("две брони разом: одной час, другой — отказ с часами", (h.cod(a), other.cod(b), len(other.read(b)[1]["alt"])), ("booked", "busy", 3))
    for n, day in enumerate((4, 5)):
        c = h.ask(w.at(day, 10))
        jobs = [w.loop.tick(), w.visit(f"Pac {n}", f"02281200{n}", w.at(day, 10))]
        await asyncio.gather(*(jobs if n else jobs[::-1]))
        rows = await w.db._fetch("SELECT source FROM appointments WHERE starts_at = ? AND status = 'confirmed'", w.db._iso(w.at(day, 10)))
        w.check(f"бронь против стола, порядок {n + 1}: строка одна, ответ о ней", (len(rows), h.cod(c)),
                (1, "booked" if rows[0]["source"] == "note" else "busy"))


async def _s_hours(w: World) -> None:
    """Свободные часы — ровно те, что принимает бронь; снимок с ними согласен."""
    from app.modules.doctors import routes as droutes
    await w.staffed()
    eng, db = w.eng, w.db
    await droutes._save_doctor("d2", name=eng.DOCTORS["d2"], rooms=[{"name": "1"}, {"name": "3"}])
    await droutes._set_parallel("d2", True)
    day = 3
    r1, r2 = eng.doctor_rooms("d2")
    await w.visit("Pac Cab", "022813001", w.at(day, 9), room=r1)
    await w.visit("Pac Doi", "022813002", w.at(day, 13), room=r2, minutes=50)
    await w.visit("Pac Ctl", "022813003", w.at(day, 16), room=db.CONTROL_LANE, minutes=15)
    await db.add_note(eng.DOCTORS["d2"], w.at(day, 18), "Pauză secretă", doctor_id="d2")
    h = await w.hand()
    w.stand.want.add(h.pid)
    await w.loop.tick()
    snap, size = h.ore()
    i = [m[0] for m in snap["med"]].index("d2")
    work, busy = snap["z"][i][day]
    w.check("занятое — слитыми отрезками, приём с хвостом меньше 10 минут не склеен с пустым часом",
            [(a // 12, a % 12 * 5, b // 12, b % 12 * 5) for a, b in zip(busy[::2], busy[1::2], strict=True)],
            [(9, 0, 10, 0), (13, 0, 13, 50), (16, 0, 16, 15), (18, 0, 19, 0)])
    for minutes in (45, 5):
        d = w.at(day, 0).date()
        free = (await eng.free_days("d2", d, 1, minutes, whole=True))[d]
        took, seen = [], []
        t = w.at(day, 7)
        while t < w.at(day, 21):
            if t.minute % eng.offer_step(minutes) == 0:
                rez = _new_id()
                if (await db.add_hold(rez, "u1", "x", "d2", t, minutes, tel="proba"))["code"] == "booked":
                    took.append(t)
                    await db.cancel_hold(rez, "u1", "x", tel="proba")
                u = (t.hour * 60 + t.minute) // 5
                fits = any(a <= u and u + minutes // 5 <= b for a, b in zip(work[::2], work[1::2], strict=True))
                if fits and not any(a < u + minutes // 5 and u < b for a, b in zip(busy[::2], busy[1::2], strict=True)):
                    seen.append(t)
            t += timedelta(minutes=5)
        w.check(f"{minutes} минут: предложено ровно принятое", (len(free) > 20, free == took), (True, True))
        w.check(f"{minutes} минут: свободное на снимке — то же", seen == took, True)
    days = await eng.free_days("d2", w.at(0, 0).date(), 14, 45, whole=True)
    one = {d: await eng.free_starts("d2", d, 45, whole=True) for d in days}
    w.check("четырнадцать дней разом — то же, что по одному", days == one, True)
    loose = {d: await eng.free_starts("d2", d, 45) for d in days}
    w.check("обычные свободные часы кабинетов прежние: их больше", all(set(days[d]) <= set(loose[d]) for d in days) and loose != days, True)
    calls, real = [], db.schedule._fetch

    async def count(sql, *a):
        calls.append(sql)
        return await real(sql, *a)
    db.schedule._fetch = count
    await w.rez._hours(w.rez._now())
    db.schedule._fetch = real
    w.check("все врачи и дни — одной выборкой", len(calls), 1)
    text = json.dumps(snap, ensure_ascii=False)
    w.check("имён, услуг и заметок в снимке нет", [x for x in ("Pac", "022813", "Consult", "secret", "Popa", "Cab", "Control") if x in text], [])
    w.check("длина кратна 1024", (size % 1024, size > 0), (0, True))
    await w.db.add_note(eng.DOCTORS["d2"], w.at(day, 14), "x", doctor_id="d2")
    z = eng.day_units("d2", w.at(day, 0).date(), (await db.busy_spans({"d2": eng.DOCTORS["d2"]}, w.at(day, 0), w.at(day + 1, 0)))["d2"])
    w.check("просвет ровно 10 минут виден", (13 * 12, 13 * 12 + 10, 14 * 12) == (z[1][2], z[1][3], z[1][4]), True)
    near = [(w.at(day, 9), 60), (w.at(day, 10, 5), 30)]
    w.check("просвет 5 минут слит", eng.day_units("d2", w.at(day, 0).date(), near)[1], [108, 127])


async def _s_snap(w: World) -> None:
    """Когда снимок уходит, какой номер несёт и что в нём о своих бронях."""
    await w.staffed()
    h = await w.hand()
    clock = [w.rez._now()]
    w.rez._now = lambda: clock[0]

    async def go(**step) -> list[tuple]:
        """Проход через `step`; что ушло: (номер, целиком ли)."""
        clock[0] += timedelta(**step)
        w.stand.snap_calls.clear()
        await w.loop.tick()
        return [(c["seq"], "ct" in c) for c in w.stand.snap_calls]
    w.check("телефон не открывали ни разу — ничего", await go(minutes=1), [])
    w.stand.want.add(h.pid)
    w.check("открыли — снимок целиком", await go(seconds=20), [(1, True)])
    snap = h.ore()[0]
    w.check("состав снимка", (sorted(snap), snap["v"], snap["seq"], snap["zi0"], len(snap["z"]), {len(z) for z in snap["z"]}, snap["ale"]),
            (["ale", "at", "clin", "med", "seq", "tel", "v", "z", "zi0"], 1, 1, f"{w.at(0, 0):%Y-%m-%d}", len(snap["med"]), {14}, []))
    w.check("экран открыт, перемен нет — молчим", await go(seconds=20), [])
    w.check("раз в 5 минут — «не изменилось»", await go(minutes=5), [(1, False)])
    a = h.ask(w.at(3, 10))
    w.check("бронь встала: снимок — тем же проходом", await go(seconds=20), [(2, True)])
    w.check("своя бронь в снимке", h.ore()[0]["ale"], [[a, "booked", 3, 0, 120, 12]])
    w.stand.want.clear()
    await w.visit("Pac Unu", "022814001", w.at(4, 10))
    w.check("экран закрыт: перемена ждёт", await go(seconds=20), [])
    w.check("и уходит не чаще раза в 5 минут", await go(minutes=5), [(3, True)])
    w.check("неделю не открывали — тишина", await go(days=7), [])
    w.stand.want.add(h.pid)
    w.check("открыли снова", [x[1] for x in await go(seconds=20)], [True])
    w.stand.want.clear()
    await w.down()
    await w.up()
    w.check("перезапуск: когда открывали — помнит, содержимое прежнее", [x[1] for x in await go(minutes=6)], [False])

    seq = w.stand.snaps[h.pid]["seq"]
    w.stand.want.add(h.pid)
    w.stand.snaps.clear()
    w.check("сервер снимок стёр (-1): тут же целиком", await go(minutes=6), [(seq, False), (seq + 1, True)])
    w.stand.snaps[h.pid]["seq"] = 40
    w.check("номер сервера впереди (база из копии): дальше его", await go(minutes=6), [(seq + 1, False), (41, True)])
    h.ore()
    w.stand.snaps[h.pid]["seq"] = 2**53 - 1
    w.check("номер предельный: проход цел", (len(await go(minutes=6)) <= 3, w.loop.status()["works"]), (True, True))
    w.stand.snaps.clear()
    w.stand.snap_code = "rez_limit"
    w.check("прочий отказ — без повтора в том же проходе", len(await go(minutes=6)), 1)
    w.stand.snap_code = ""

    b, c, d = h.ask(w.at(5, 10)), h.ask(w.at(5, 12)), h.ask(w.at(5, 14))
    clock[0] = datetime.now(tc.timezone.utc)
    await w.loop.tick()
    ids = {r["rez_id"]: r["id"] for r in await w.db._fetch("SELECT id, rez_id FROM appointments WHERE rez_id IS NOT NULL")}
    await w.db.move_appointment(ids[b], "d3", w.eng.DOCTORS["d3"], w.at(6, 9), rooms=w.eng.room_plan("d3"))
    await w.db.set_status(ids[c], "cancelled", by=w.db.CANCEL_CLINIC, hold=True)
    await w.visit("Pac Doi", "022814002", w.at(5, 14), hold=ids[d])
    await w.db._execute("UPDATE appointments SET starts_at = ? WHERE id = ?", w.db._iso(w.at(-1, 10)), ids[a])
    got = {x[0]: x[1:] for x in await w.rez._own(await w.rez._hours(w.rez._now()), h.pid, w.rez._now())}
    w.check("свои брони: прошла, перенесена на новое место, снята клиникой, вписан пациент", (got[a], got[b], got[c][0], got[d][0]),
            (["past", -1, 0, 120, 12], ["moved", 6, 1, 108, 12], "freed", "filled"))
    w.check("слова состояний — из образца", {x[0] for x in got.values()} <= STATES, True)
    many = [{"rez": str(i), "code": "cancelled" if i < 60 else "booked", "doctor_id": "d2", "starts_at": w.at(1, 8), "duration_min": 5} for i in range(80)]
    with w.swap(phone_holds=lambda *a: asyncio.sleep(0, many)):
        own = await w.rez._own({"med": []}, "x", w.rez._now())
    w.check("не больше 50, живые не вытеснены", (len(own), sum(x[1] == "booked" for x in own)), (50, 20))
    many = [{**r, "code": "filled" if i < 60 else "moved", "starts_at": w.at(1 + i // 10, 8)} for i, r in enumerate(many)]
    with w.swap(phone_holds=lambda *a: asyncio.sleep(0, many)):
        own = await w.rez._own({"med": []}, "x", w.rez._now())
    w.check("дальняя живая бронь не вытеснена ближними с пациентом", (len(own), sum(x[1] == "moved" for x in own)), (50, 20))
    big = w.rez._fit({"z": [[[[84, 252], list(range(200))]] * 14] * 30, "med": []})
    w.check("больше 48 КБ — дни убраны с конца у всех врачей поровну", (w.rez._len(big) <= w.rez.JSON_MAX, len({len(z) for z in big["z"]}), 0 < len(big["z"][0]) < 14),
            (True, 1, True))


async def _s_quiet(w: World) -> None:
    """Без телефонов программа ведёт себя как прежде; в логе и летописи доступа — ничего о бронях."""
    w.stand.cereri = {"visible": True, "on": True}
    await w.staffed()
    w.stand.calls.clear()
    for _ in range(3):
        await w.loop.tick()
    w.check("без телефонов — только забор", w.stand.ops(), ["take"] * 3)
    w.check("следа в базе нет", await w.db.get_meta(w.rez.META_WANT), None)
    w.expire(-20)
    await w.lic.refresh()
    w.stand.calls.clear()
    await w.loop.tick()
    w.check("режим чтения без телефонов — ни запроса", w.stand.ops(), [])
    w.expire(30)
    await w.lic.refresh()
    h = await w.hand()
    w.stand.want.add(h.pid)
    ids = [h.ask(w.at(3, 10)), h.ask(w.at(3, 10)), h.ask(w.at(3, 5))]
    await w.loop.tick()
    ids.append(h.cancel(ids[0]))
    await w.loop.tick()
    w.check("ответы есть", [h.cod(i) for i in ids], ["booked", "busy", "closed", "cancelled"])
    snap = w.stand.snaps[h.pid]
    day = w.at(3, 0)
    secret = [f"{day:%Y-%m-%d}", f"{day:%d.%m}", "10:00", "05:00", "d2", "Activ", "Dir Popa", h.pk, w.stand.key["pk"], h.pid, *ids, snap["ct"][:20]]
    ours = [x for x in w.log.said if not x.startswith("aiosqlite")]
    w.check("в логе нет ни дня, ни часа, ни врача, ни имени, ни ключей, ни номеров", [s for s in secret if any(s in x for x in ours)], [])
    w.check("в журнале доступа — только подключение", [x.split(":")[0] for x in await w.said()], ["Telefon legat"])
    sent = json.dumps([b for op, b in w.stand.calls if op in ("answer", "snap", "take")], ensure_ascii=False)
    w.check("серверу открыто не ушло ни дня, ни часа, ни врача, ни кода отказа",
            [s for s in (f"{day:%Y-%m-%d}", "10:00", '"d2"', "Activ", "Popa", "busy", "booked", "closed", "cancelled") if s in sent], [])
    w.check("поля ответа и снимка — поимённо", ({k for a in (x for r in w.stand.replies.values() for x in r) for k in a}, set(snap)),
            ({"id", "res", "enc", "ct"}, {"phone", "seq", "enc", "ct"}))


async def _s_new_pc(w: World) -> None:
    """Второй компьютер: раздел телефонов виден и там, где заявки закрыты."""
    w.stand.key = {"kid": "k_0a1b2c3d4e5f", "pk": KEYS["clinic"]["pk"], "dev": "alt-pc", "kinds": []}
    await w.up()
    w.check("сервер о бронях не сказал — раздела нет", (await w.loop.tick(), w.ap.shown()), ("key_elsewhere", False))
    w.stand.elsewhere_extra = {"rez": {"on": True, "roles": ["director"], "max": 1}}
    w.check("сказал — раздел виден, перевод предложен", (await w.loop.tick(), w.ap.shown(), w.ap.limit(), w.loop.status()["elsewhere"]),
            ("key_elsewhere", True, 1, True))
    w.stand.elsewhere_extra = {"rez": "да"}
    w.check("кривое поле известного не стирает", (await w.loop.tick(), w.ap.shown()), ("key_elsewhere", True))


async def _s_old(w: World) -> None:
    """Бронь, у которой телефон не записан: отмену, счёт и снимок не ломает."""
    await w.staffed()
    h = await w.hand()
    ids = [_new_id() for _ in range(10)]
    for i, id in enumerate(ids):
        await w.db.add_hold(id, "u1", "Dir Popa", "d3", w.at(3 + i // 5, 9 + i % 5), 30, tel=h.pid)
    await w.db._execute("UPDATE appointments SET rez_tel = NULL, rez_was = NULL WHERE rez_id IS NOT NULL")
    w.check("телефону её не снять: чужая", await w.answered(h, h.cancel(ids[0])), ("quiet", "no_right"))
    w.check("в потолок броней телефона не идёт", await w.answered(h, h.ask(w.at(5, 10), med="d3")), ("ok", "booked"))
    w.stand.want.add(h.pid)
    await w.loop.tick()
    ore = h.ore()[0]
    w.check("в своих бронях её нет, час занят", (len(ore["ale"]), ore["z"][[m[0] for m in ore["med"]].index("d3")][3][1][:2]), (1, [108, 114]))
    row = (await w.db._fetch("SELECT id FROM appointments WHERE rez_id = ?", ids[1]))[0]["id"]
    w.check("клиника снимает как обычно", await w.db.set_status(row, "cancelled", by=w.db.CANCEL_CLINIC, hold=True), "")


SCENES = {"place": _s_place, "refuse": _s_refuse, "breaks": _s_breaks, "race": _s_race, "hours": _s_hours, "snap": _s_snap, "quiet": _s_quiet,
          "new_pc": _s_new_pc, "old": _s_old}


def _worker(name: str, d: str) -> None:
    base = pathlib.Path(d)
    shutil.copy(FIXTURES / "clinic_test.json", base / "clinic.json")
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
                       "DENTART_DATA_DIR": str(base), "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV})
    sys.path.insert(0, str(BOT))
    w = World(base)

    async def go() -> None:
        try:
            await SCENES[name](w)
        finally:
            await w.down()
    try:
        asyncio.run(go())
    finally:
        w.stand.close()
        print("RESULT " + json.dumps(w.out, ensure_ascii=False))
        sys.stdout.flush()


def _scene(name: str):
    def suite(res: Result) -> None:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_rez_"))
        try:
            p = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "worker", name, str(d)], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=300, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), "RESULT []")
            out = json.loads(line[7:])
            for label, ok, detail in out:
                res.ok(label, ok, detail)
            res.ok(f"сцена дошла до конца ({len(out)})", p.returncode == 0 and bool(out), p.stderr[-2500:])
        finally:
            _rmtree_settled(d)
    suite.__doc__ = SCENES[name].__doc__
    return suite


suite_place, suite_refuse, suite_breaks, suite_race = (_scene(n) for n in ("place", "refuse", "breaks", "race"))
suite_hours, suite_snap, suite_quiet, suite_new_pc, suite_old = (_scene(n) for n in ("hours", "snap", "quiet", "new_pc", "old"))


def suite_cols(res: Result) -> None:
    """Колонки брони без шага схемы: база без них, обрыв между двумя, повтор; наружу они не выходят."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_rez_cols_"))
    f, day = d / "dental.db", (clinic_today() + timedelta(days=1)).isoformat()
    cols = ("rez_tel", "rez_was")

    def sql(*steps: str) -> list:
        con = sqlite3.connect(str(f))
        try:
            got = [con.execute(q).fetchall() for q in steps]
            con.commit()
            return got[-1]
        finally:
            con.close()

    def seen() -> tuple:
        have = [r[1] for r in sql("PRAGMA table_info(appointments)") if r[1] in cols]
        return sorted(have), sql("SELECT COUNT(*) FROM appointments")[0][0], sql("SELECT value FROM schema_meta WHERE key = 'version'")[0][0]

    def start() -> tuple:
        with Server(dir_=d):
            pass
        return seen()
    try:
        with Server(dir_=d) as s:
            c = Client(s.url).login()
            res.check("якорь: две записи стоят", [add_appt(c, day, t, "Ana Proba", "022815001").msg for t in ("09:00", "11:00")], ["ok", "ok"])
        whole = seen()
        res.check("якорь: колонки есть", whole[:2], (sorted(cols), 2))
        for label, gone in (("база схемы 18 без обеих колонок", cols), ("обрыв между двумя колонками", cols[1:])):
            sql(*(f"ALTER TABLE appointments DROP COLUMN {x}" for x in gone))
            res.check(f"якорь: {label}", seen()[0], sorted(set(cols) - set(gone)))
            res.check(f"{label}: поднялась, строки целы, и второй раз тоже", (start(), start()), (whole, whole))
        # одна строка — визит вписанного пациента, другая — бронь
        sql("UPDATE appointments SET rez_id = 'rez-' || id, rez_by = 'u1', rez_name = 'Dir Popa', rez_tel = 'TAINATEL', rez_was = 'TAINAWAS'",
            "UPDATE appointments SET source = 'note', patient_id = NULL, service = '' WHERE id = (SELECT MAX(id) FROM appointments)")
        with Server(dir_=d) as s:
            c = Client(s.url).login()
            pid = sql("SELECT patient_id FROM appointments WHERE patient_id IS NOT NULL")[0][0]
            aid = appt_id(c, day, "Ana Proba")
            pages = [f"/api/schedule/{x}?date={day}" for x in ("day", "live", "canvas", "week", "tray", "places")]
            pages += [f"/api/visits/{aid}", f"/api/patients/{pid}", f"/api/patients/{pid}/activity", "/api/notices", "/api/stats", "/api/doctors/d2",
                      "/api/chair"]
            got = {p: c.get(p) for p in pages}
            res.check("якорь: адреса живые", {p: r.status for p, r in got.items() if r.status != 200}, {})
            res.check("якорь: день показывает и визит, и бронь", [x in got[pages[0]].body for x in ("Ana Proba", '"hold"')], [True, True])
            res.check("ответы экранам колонок не несут", [p for p, r in got.items() if "TAINA" in r.body or any(x in r.body for x in cols)], [])
            for p in (f"/admin/patient/{pid}/export", "/admin/export.xlsx", "/admin/patients.xlsx"):
                raw = c.get(p).raw
                files = [z.read(n) for z in [zipfile.ZipFile(io.BytesIO(raw))] for n in z.namelist()]
                res.check(f"выгрузка {p.split('/')[-1]}: файлы есть, колонок нет",
                          (bool(files), [x for x in (b"TAINA", *(k.encode() for k in cols)) if any(x in t for t in files)]), (True, []))
            log = s.log_text()
        res.check("и лог тоже", [x for x in ("TAINA", *cols) if x in log], [])
    finally:
        _rmtree_settled(d)


def suite_live(res: Result) -> None:
    """Программа целиком без телефонов: сервер видит только забор, вид броней назван."""
    stand = RezStand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_rez_live_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {})
        with Server(dir_=d, env={**ts.KEY_ENV, "DENTART_APP_TICK_S": "0.3"}) as s:
            Client(s.url).login()
            res.ok("три прохода прошли", ts._wait(lambda: stand.ops().count("take") >= 3))
        res.check("ничего, кроме забора", set(stand.ops()), {"take"})
        res.check("вид броней назван с первого забора", "rezervare" in stand.calls[0][1]["kinds"], True)
    finally:
        stand.close()
        _rmtree_settled(d)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        _worker(sys.argv[2], sys.argv[3])
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Rezervări\"")
        sys.exit(2)
