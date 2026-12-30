"""Час врача без пациента: заметка стойки не ложится поверх визита, бронь часа ставится, снимается и получает пациента."""
from __future__ import annotations

import asyncio
import io
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone

from harness import (BOT, FIXTURES, PYTHON, TZ, Client, Result, Server, _rmtree_settled, add_appt, appt_id, clinic_today,
                     day_model, new_patient, panel_live, set_rooms)

if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))
from app import db as appdb  # noqa: E402


def _d(offset: int) -> str:
    return (clinic_today() + timedelta(days=offset)).isoformat()


def _cmd(c: Client, aid: int, what: str, body: dict, day: str) -> str:
    return c.post_json(f"/api/schedule/appointments/{aid}/{what}?date={day}", body).msg


def _note(c: Client, day: str, time: str, text: str, dk: str = "d2") -> int:
    r = c.post_json(f"/api/schedule/notes?date={day}", {"date": day, "time": time, "doctor": dk, "text": text})
    if r.msg != "ok_note":
        raise AssertionError(f"заметка {text} не поставлена: {r.msg}")
    return next(x["id"] for x in day_model(c, day)["list"] if x["is_note"] and x["service"] == text)


def _row(c: Client, day: str, aid: int) -> dict:
    return next((x for x in day_model(c, day)["list"] if x["id"] == aid), {})


def _at(c: Client, day: str, aid: int) -> tuple:
    r = _row(c, day, aid)
    return r.get("time"), r.get("status")


def suite_note(res: Result) -> None:
    """Перенос и «Restabilește» заметки: час врача занят хоть одним визитом — отказ, как у новой заметки."""
    with Server() as s:
        c = Client(s.url).login()
        r1, r2 = set_rooms(c, "d2", "1", "3")
        day, mv = _d(2), {"date": _d(2), "doctor": "d2"}
        note = _note(c, day, "15:00", "Pauza A")
        other = _d(3)
        back = _note(c, other, "10:00", "Pauza B")
        res.check("заметка сняла свой час", _cmd(c, back, "status", {"to": "cancelled"}, other), "")
        res.check("визит встал на час снятой заметки, первый кабинет свободен",
                  add_appt(c, other, "10:00", "Nota Bis", "022810005", "d2", room=r2).msg, "ok")

        res.check("«Restabilește» заметки, чей час отдан визиту, — отказ",
                  _cmd(c, back, "status", {"to": "confirmed"}, other), "conflict")
        res.check("снятая заметка осталась снятой", _at(c, other, back), ("10:00", "cancelled"))
        res.check("визит поставлен во второй кабинет, первый свободен",
                  add_appt(c, day, "10:00", "Nota Unu", "022810001", "d2", room=r2).msg, "ok")
        res.check("перенос заметки на час визита — отказ, свободный кабинет не помогает",
                  _cmd(c, note, "move", {**mv, "time": "10:00"}, day), "conflict")
        res.check("то же со свободным кабинетом, названным явно",
                  _cmd(c, note, "move", {**mv, "time": "10:00", "room": r1}, day), "conflict")
        res.check("пересечение по минутам — тоже отказ",
                  _cmd(c, note, "move", {**mv, "time": "09:30"}, day), "conflict")
        res.check("заметка осталась на своём часе", _at(c, day, note), ("15:00", "confirmed"))
        res.check("на свободный час заметка переносится",
                  _cmd(c, note, "move", {**mv, "time": "12:00", "room": r2}, day), "ok_move")
        res.check("перенесённая заметка держит врача целиком: оба кабинета закрыты",
                  [add_appt(c, day, "12:00", "Nota Doi", "022810002", "d2", room=x).msg for x in (r1, r2)],
                  ["conflict", "conflict"])
        res.check("прежний час свободен", add_appt(c, day, "15:00", "Nota Trei", "022810003", "d2").msg, "ok")
        res.check("снятая заметка со свободным часом возвращается",
                  [_cmd(c, note, "status", {"to": x}, day) for x in ("cancelled", "confirmed")], ["", ""])

        # визит полосы Control держит заметку так же, как новую
        c.post_json("/api/doctors/d3/parallel", {"on": True})
        ctl = _note(c, day, "15:00", "Pauza C", "d3")
        res.check("визит в полосе Control поставлен",
                  add_appt(c, day, "11:00", "Nota Ctl", "022810004", "d3", room="~control", duration=15).msg, "ok")
        res.check("перенос заметки на час визита Control — отказ",
                  _cmd(c, ctl, "move", {"date": day, "doctor": "d3", "time": "11:00"}, day), "conflict")

        # визиту правило не меняется: второй кабинет по-прежнему годится
        aid = next(x["id"] for x in day_model(c, day)["list"] if x["name"] == "Nota Trei")
        res.check("перенос визита на час с занятым кабинетом — в свободный",
                  _cmd(c, aid, "move", {**mv, "time": "10:00"}, day), "ok_move")
        raw = json.loads(c.get(f"/api/schedule/day?date={day}").body)["data"]
        res.ok("день после отказов отдаётся", len(raw["list"]) >= 4, str(len(raw["list"])))


# ---- бронь: правила базы и гонки, отдельным процессом на своей папке клиники ----

def _worker(tmpdir: str) -> None:
    import asyncio

    base = pathlib.Path(tmpdir)
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"),
                       "DATABASE_URL": f"sqlite:///{base / 'dental.db'}", "ADMIN_KEY": ""})
    from app import db
    from app import engine as eng
    from app.modules.doctors import routes as droutes

    out: dict = {}
    d2 = eng.DOCTORS["d2"]

    def at(days: int, h: int, m: int = 0) -> datetime:
        d = datetime.now(eng.TZ).date() + timedelta(days=days)
        return datetime(d.year, d.month, d.day, h, m, tzinfo=eng.TZ)

    async def rows(where: str = "1=1", *a) -> list:
        return [dict(r) for r in await db._fetch(
            f"SELECT id, patient_id, service, source, status, starts_at, duration_min, room_id, rez_id "
            f"FROM appointments WHERE {where} ORDER BY id", *a)]

    async def hold(rez: str, start: datetime, minutes: int = 60, doc: str = "d2", uid: str = "u1") -> dict:
        r = await db.add_hold(rez, uid, "Ana Probă", doc, start, minutes)
        return {**r, "offers": [t.isoformat() for t in r["offers"]]}

    async def visit(name: str, phone: str, start: datetime, room: str | None = None, hold: int | None = None,
                    minutes: int = 60, **kw):
        return await db.admin_add(name, phone, "Consultație", d2, start, doctor_id="d2", service_id="consult",
                                  duration_min=minutes, rooms=eng.room_plan("d2"), room=room, hold=hold, **kw)

    async def people(name: str) -> int:
        return await db._fetchval("SELECT COUNT(*) FROM patients WHERE name = ?", name)

    async def main() -> None:
        await db.init([])
        try:
            # постановка и повтор посылки
            first = await hold("r1", at(2, 10))
            again = await hold("r1", at(2, 10))
            out["place"] = [first["code"], again["code"], first["hold"] == again["hold"], len(await rows("rez_id='r1'"))]
            row = (await rows("rez_id = 'r1'"))[0]
            out["row"] = [row["patient_id"], row["service"], row["source"], row["status"], row["duration_min"]]
            twin = await asyncio.gather(hold("r2", at(2, 12)), hold("r2", at(2, 12)))
            out["twin"] = [[x["code"] for x in twin], len(await rows("rez_id = 'r2'"))]
            out["foreign"] = (await hold("r1", at(2, 10), uid="u2"))["code"]
            out["refused"] = {
                "past": (await hold("x1", at(-1, 10)))["code"], "doc": (await hold("x2", at(2, 9), doc="dX"))["code"],
                "off": (await hold("x3", at(2, 9), doc="d1"))["code"], "dur": (await hold("x4", at(2, 9), 7))["code"],
                "closed": (await hold("x5", at(2, 5)))["code"], "tail": (await hold("x6", at(2, 20, 30)))["code"]}
            out["refused_rows"] = len(await rows("rez_id LIKE 'x%'"))
            busy = await hold("b1", at(2, 10, 30))
            out["busy"] = [busy["code"], busy["hold"], busy["offers"],
                           [t.isoformat() for t in (at(2, 11), at(2, 9), at(2, 8, 45))]]

            # отмена с телефона
            c1 = [(await db.cancel_hold("r2", "u1", "Ana Probă"))[0] for _ in range(2)]
            out["cancel"] = [*c1, (await db.cancel_hold("net", "u1", "Ana Probă"))[0],
                             (await db.cancel_hold("r1", "u2", "Alt Om"))[0], (await hold("r2", at(2, 12)))["code"],
                             (await rows("rez_id = 'r1'"))[0]["status"]]

            # вписать пациента: два компьютера разом, новый пациент у каждого
            two = await asyncio.gather(visit("Hd Unu", "022811001", at(2, 10), hold=first["hold"]),
                                       visit("Hd Doi", "022811002", at(2, 10), hold=first["hold"]))
            row = (await rows("rez_id = 'r1'"))[0]
            out["fill_race"] = [sorted(str(x) for x in two), str(first["hold"]), row["source"], row["service"],
                                await people("Hd Unu") + await people("Hd Doi"),
                                len(await rows("starts_at = ? AND doctor_id = 'd2'", db._iso(at(2, 10))))]
            out["after_fill"] = [(await hold("r1", at(2, 10)))["code"], (await db.cancel_hold("r1", "u1", "Ana Probă"))[0],
                                 (await rows("rez_id = 'r1'"))[0]["status"]]

            # бронь сняли, пока окно открыто: ни фиши, ни правки прежней
            gone = await hold("r3", at(3, 10))
            await visit("Hd Vechi", "022811004", at(9, 10))
            await db.cancel_hold("r3", "u1", "Ana Probă")
            out["gone"] = [await visit("Hd Trei", "022811003", at(3, 10), hold=gone["hold"]), await people("Hd Trei"),
                           await visit("Hd Vechi", "022811004", at(3, 10), hold=gone["hold"], birth_year=1980),
                           await db._fetchval("SELECT birth_year FROM patients WHERE name = 'Hd Vechi'"),
                           await visit("Hd Trei", "022811003", at(3, 10), hold=999999)]
            note = await db.add_note(d2, at(3, 15), "Pauza", doctor_id="d2")
            nid = (await rows("service = 'Pauza'"))[0]["id"]
            out["note_not_hold"] = [bool(note), await visit("Hd Trei", "022811003", at(3, 15), hold=nid)]

            # час и длительность сменили в окне: своя бронь не мешает, чужое время — мешает
            h4 = (await hold("r4", at(4, 10)))["hold"]
            await visit("Hd Vecin", "022811005", at(4, 12))
            out["shift_busy"] = [await visit("Hd Patru", "022811006", at(4, 11, 30), hold=h4), await people("Hd Patru"),
                                 (await rows("rez_id = 'r4'"))[0]["source"]]
            got = await visit("Hd Patru", "022811006", at(4, 10, 30), hold=h4, minutes=90)
            row = (await rows("rez_id = 'r4'"))[0]
            out["shift_ok"] = [got == h4, row["starts_at"] == at(4, 10, 30), row["duration_min"], row["source"]]
            h5 = (await hold("r5", at(4, 14)))["hold"]
            await db.admin_add("Hd Dublu", "022811007", "Consultație", eng.DOCTORS["d3"], at(4, 14), doctor_id="d3",
                               service_id="consult", rooms=eng.room_plan("d3"))
            out["dup"] = [await visit("Hd Dublu", "022811007", at(4, 14), hold=h5),
                          (await rows("rez_id = 'r5'"))[0]["source"]]

            # бронь против записи на один час, в обоих порядках
            races = []
            for n, day in enumerate((5, 6)):
                jobs = [hold(f"q{n}", at(day, 10)), visit(f"Hd Cursa {n}", f"02281101{n}", at(day, 10))]
                await asyncio.gather(*(jobs if n == 0 else jobs[::-1]))
                races.append(len(await rows("starts_at = ? AND status = 'confirmed'", db._iso(at(day, 10)))))
            out["race"] = races

            # врач с двумя кабинетами и Control
            await droutes._save_doctor("d2", name=d2, rooms=[{"name": "1"}, {"name": "3"}])
            await droutes._set_parallel("d2", True)
            r1, _r2 = eng.doctor_rooms("d2")
            day = 7
            await visit("Hd Cab", "022811020", at(day, 9), room=r1)
            await visit("Hd Ctl", "022811021", at(day, 12), room=db.CONTROL_LANE, minutes=15)
            out["whole"] = [(await hold("w1", at(day, 9, 30)))["code"], (await hold("w2", at(day, 12), 30))["code"],
                            (await hold("w3", at(day, 15)))["code"],
                            await visit("Hd Lîngă", "022811022", at(day, 15), room=_r2),
                            await visit("Hd Lîngă", "022811022", at(day, 15), room=db.CONTROL_LANE, minutes=15)]
            d = at(day, 0).date()
            free = await eng.free_starts("d2", d, 45, whole=True)
            loose = await eng.free_starts("d2", d, 45)
            verdict = {}
            t = at(day, 7)
            while t < at(day, 21):
                r = await db.add_hold(f"s{t:%H%M}", "u1", "Ana Probă", "d2", t, 45)
                verdict[t] = r["code"]
                await db.cancel_hold(f"s{t:%H%M}", "u1", "Ana Probă")
                t += timedelta(minutes=eng.OFFER_STEP)
            out["offers"] = [len(free) > 20, sorted(free) == sorted(k for k, v in verdict.items() if v == "booked"),
                             len(set(loose) - set(free)) > 0, set(free) <= set(loose)]
            # весь горизонт занят — предлагать нечего
            for i in range(eng.FREE_DAYS + 1):
                for h in range(7, 21):
                    await db.add_note(eng.DOCTORS["d4"], at(i, h), "Plin", doctor_id="d4")
            out["none"] = [(await hold("n1", at(1, 10), doc="d4"))["code"], (await hold("n1", at(1, 10), doc="d4"))["offers"]]

            log = [dict(r) for r in await db._fetch("SELECT kind, text, actor FROM activity ORDER BY id")]
            rez = [e for e in log if e["kind"] == "rezervare"]
            out["log"] = [e["text"] for e in rez if " 10:00–11:00" in e["text"] or "refuzată" in e["text"]]
            out["log_names"] = [e["text"] for e in rez if "Hd " in e["text"]]
            out["log_actors"] = sorted({e["actor"] for e in rez})
            out["log_pid"] = await db._fetchval("SELECT COUNT(*) FROM activity WHERE kind = 'rezervare' AND patient_id IS NOT NULL")
            out["date"] = f"{at(2, 10):%d.%m.%Y}"
        finally:
            await db.close()

    asyncio.run(main())
    print("OUT" + json.dumps(out, default=str))


def suite_rules(res: Result) -> None:
    """Бронь часа: постановка, повтор, отказы, отмена, вписывание пациента, гонки, врач целиком, летопись."""
    base = pathlib.Path(tempfile.mkdtemp(prefix="dp_hold_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", base / "clinic.json")
        r = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "worker", str(base)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                           env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        line = next((x for x in (r.stdout or "").splitlines() if x.startswith("OUT")), "")
        if not res.ok("проба прошла", r.returncode == 0 and bool(line), f"rc={r.returncode} {(r.stderr or '')[-1800:]}"):
            return
        o = json.loads(line[3:])
    finally:
        _rmtree_settled(base)
    res.check("бронь встала, повтор посылки — тот же ответ и та же строка", o["place"], ["booked", "booked", True, 1])
    res.check("строка брони: без пациента и услуги, свой час и минуты", o["row"], [None, "", "note", "confirmed", 60])
    res.check("две одинаковые посылки разом — одна строка", o["twin"], [["booked", "booked"], 1])
    res.check("чужая учётка с тем же номером посылки ответа не получает", o["foreign"], "no_right")
    res.check("отказы по порядку § 4.2", o["refused"],
              {"past": "past_hour", "doc": "no_doctor", "off": "no_doctor", "dur": "bad_dur",
               "closed": "closed", "tail": "closed"})
    res.check("отказанная посылка строки не оставила", o["refused_rows"], 0)
    res.check("занято: без строки, три часа — ближайшие к просимому", o["busy"][:3], ["busy", None, o["busy"][3]])
    res.check("отмена: снята, повтор, неизвестная, чужая; повтор посылки говорит «снята»", o["cancel"],
              ["cancelled", "cancelled", "cancelled", "no_right", "cancelled", "confirmed"])
    fr = o["fill_race"]
    res.check("два вписывания разом: одному визит в той же строке, другому hold_taken; фиша и строка одни",
              fr, [sorted([fr[1], "hold_taken"]), fr[1], "manual", "Consultație", 1, 1])
    res.check("после вписывания: посылка — filled, отмена с телефона визит не трогает", o["after_fill"],
              ["filled", "cancel_filled", "confirmed"])
    res.check("бронь сняли: hold_gone, новой фиши нет, прежняя не правлена; строки нет — тоже hold_gone", o["gone"],
              ["hold_gone", 0, "hold_gone", None, "hold_gone"])
    res.check("заметка стойки — не бронь, пациента в неё не вписать", o["note_not_hold"], [True, "hold_gone"])
    res.check("новый час в окне занят: отказ, фиши нет, бронь стоит", o["shift_busy"], [None, 0, "note"])
    res.check("новый час поверх своей же брони и другая длительность — та же строка", o["shift_ok"],
              [True, True, 90, "manual"])
    res.check("у пациента свой визит в этот час — dup, бронь стоит", o["dup"], ["dup", "note"])
    res.check("бронь против записи на один час: осталась одна строка в обоих порядках", o["race"], [1, 1])
    res.check("врач с двумя кабинетами и Control занят целиком: визит в кабинете, визит Control, сама бронь",
              o["whole"], ["busy", "busy", "booked", None, None])
    res.check("предложенные часы = ровно те, что принимает add_hold; прежний расчёт предлагал бы лишние", o["offers"],
              [True, True, True, True])
    res.check("свободного часа нет во всём горизонте — busy_none", o["none"], ["busy_none", []])
    d = o["date"]
    for text in (f"Oră rezervată de pe telefon: Dr. Activ Doi · {d} 10:00–11:00",
                 f"Rezervare completată cu pacient: Dr. Activ Doi · {d} 10:00–11:00"):
        res.check(f"летопись: {text[:32]}… — одна строка", o["log"].count(text), 1)
    res.ok("летопись: отмена и четыре причины отказа",
           any(x.startswith("Rezervare anulată de pe telefon: ") for x in o["log"])
           and all(any(f"refuzată ({w})" in x for x in o["log"])
                   for w in ("ora ocupată", "ora a trecut", "în afara programului", "medicul nu primește")), str(o["log"]))
    res.check("имени пациента в строках клиники нет, строки — не фиши", [o["log_names"], o["log_pid"]], [[], 0])
    res.ok("подпись — человек и телефон", "Ana Probă · telefon" in o["log_actors"], str(o["log_actors"]))


# ---- бронь на экранах и командами журнала ----

def _put(s: Server, day: str, time: str, dk: str = "d2", minutes: int = 45, rez: str = "") -> int:
    """Строка брони прямо в базу сервера: телефона, который её поставит, ещё нет."""
    st = datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=TZ).astimezone(timezone.utc)
    con = sqlite3.connect(str(s.dir / "dental.db"), timeout=10)
    try:
        cur = con.execute(
            "INSERT INTO appointments(patient_id, service, doctor, starts_at, source, doctor_id, duration_min, created_at, "
            "rez_id, rez_by, rez_name) VALUES(NULL, '', ?, ?, 'note', ?, ?, ?, ?, 'u1', 'Ana Probă')",
            ({"d2": "Dr. Activ Doi", "d3": "Dr. Activ Trei", "d4": "Dr. Activ Patru"}[dk], st.strftime("%Y-%m-%dT%H:%M:%SZ"), dk, minutes,
             "2026-01-05T08:00:00Z", rez or f"rez-{day}-{time}-{dk}"))
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _events(s: Server) -> list[tuple]:
    con = sqlite3.connect(str(s.dir / "dental.db"), timeout=10)
    try:
        return con.execute("SELECT text, actor FROM activity WHERE kind = 'rezervare' ORDER BY id").fetchall()
    finally:
        con.close()


def _block(model: dict, aid: int) -> dict:
    return next((b for col in model["canvas"]["columns"] for b in col["blocks"] if b["id"] == aid), {})


def _body(day: str, time: str, name: str, phone: str, **kw) -> dict:
    return {"date": day, "time": time, "doctor": "d2", "service": "consult", "name": name, "phone": phone, **kw}


def suite_screens(res: Result) -> None:
    """Бронь на экранах: свои слова, автор и кнопки; в счётчики пациентов не входит; без броней ответ прежний."""
    with Server() as s:
        c = Client(s.url).login()
        today, day = _d(0), _d(2)
        add_appt(c, day, "09:00", "Hs Pacient", "022812001", "d2")
        note = _note(c, day, "16:00", "Pauza")
        before, live = day_model(c, day), panel_live(c, day)
        res.ok("без броней ключа `hold` нет ни в списке, ни на канве, повестка пуста от броней",
               not any("hold" in r for r in before["list"]) and "hold" not in _block(before, note)
               and live["agenda"]["holds"] == [], "")
        n0 = [(col["id"], col["count"]) for col in before["canvas"]["columns"]]
        aid = _put(s, day, "11:00")
        m, live = day_model(c, day), panel_live(c, day)
        row = next(r for r in m["list"] if r["id"] == aid)
        res.check("«Lista zilei»: слова, источник, статус, телефона нет",
                  (row["is_note"], row["name"], row["source_label"], row["status_label"], row["phone"]),
                  (True, "Rezervat, fără pacient", "de pe telefon", "rezervat", ""))
        ask = ("Eliberați ora 11:00–11:45? Rezervarea dispare din grila zilei, iar pe telefon apare „Eliberat la clinică”.")
        want = {"id": aid, "by": "Ana Probă", "interval": "11:00–11:45", "at": "05.01, 10:00",
                "actions": [{"to": "cancelled", "cls": "b-cancel", "label": "Eliberează ora", "confirm": ask}]}
        res.check("признак брони: автор, часы, кнопка со своим вопросом", row["hold"], want)
        b = _block(m, aid)
        res.check("плитка: вид заметки (старый экран её рисует), слова непустые, тот же признак",
                  (b["kind"], b["label"], b["title"], b["text"], b["hold"], b["busy"], b["movable"]),
                  ("note", "Rezervat · 11:00–11:45", "Rezervat de pe telefon de Ana Probă, fără pacient. "
                   "Apăsați pentru a completa pacientul.", "Rezervat de pe telefon, fără pacient", want, True, True))
        res.check("панель рисует ту же плитку, что день", _block(live, aid), b)
        res.check("число пациентов врача бронь не меняет", [(x["id"], x["count"]) for x in m["canvas"]["columns"]], n0)
        ag = live["agenda"]
        res.check("«Agenda»: бронь отдельной строкой, счётчик и строки визитов прежние",
                  (ag["count"], [x["name"] for x in ag["items"]], [(h["id"], h["time"], h["end"], h["name"]) for h in ag["holds"]]),
                  (1, ["Hs Pacient"], [(aid, "11:00", "11:45", "Rezervat, fără pacient")]))
        res.check("неизменный день отвечает тем же телом", panel_live(c, day), live)
        wk = json.dumps(json.loads(c.get(f"/api/schedule/week?date={day}").body)["data"], ensure_ascii=False)
        res.ok("неделя: слово и признак", '"text_cut": "Rezervat"' in wk and '"interval": "11:00–11:45"' in wk, wk[:300])
        xl = c.get(f"/admin/export.xlsx?from={day}&to={day}")
        with zipfile.ZipFile(io.BytesIO(xl.raw)) as z:
            sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        res.ok("Excel: бронь и заметка названы по-своему",
               sheet.count("— rezervat de pe telefon —") == 1 and sheet.count("— notiță —") == 1, "")
        t_id = _put(s, today, "20:00")
        card = json.loads(c.get("/api/doctors/d2").body)["data"]
        t_row = next(x for x in card["today"] if x["id"] == t_id)
        res.check("карточка врача: слова и признак", (t_row["note"], t_row["service"], t_row["status_label"],
                                                     t_row["hold"]["interval"]),
                  (True, "rezervat de pe telefon", "rezervat", "20:00–20:45"))


def suite_commands(res: Result) -> None:
    """Команды журнала над бронью: отказ словами, вписать пациента, освободить, вернуть, перенести."""
    with Server() as s:
        c = Client(s.url).login()
        day = _d(2)
        url = f"/api/schedule/appointments?date={day}"
        aid = _put(s, day, "11:00", rez="cmd-1")
        r = c.post_json(url, _body(day, "11:30", "Hc Alt", "022813001"))
        res.check("обычная запись на час брони: отказ называет бронь", (r.status, r.msg, json.loads(r.body)["text"]),
                  (409, "conflict", "Ora este rezervată de pe telefon (11:00–11:45) — completați pacientul din rezervare "
                                    "sau alegeți altă oră"))
        add_appt(c, day, "14:00", "Hc Vecin", "022813002", "d2")
        r = c.post_json(url, _body(day, "14:00", "Hc Alt", "022813001"))
        res.check("час занят визитом — прежние слова", json.loads(r.body)["text"], "Intervalul este deja ocupat la acest medic")
        res.check("номер брони не числом — отказ", c.post_json(url, _body(day, "11:00", "Hc X", "022813009", hold="1")).status, 422)

        res.check("номер брони вне чисел базы — отказ, не ошибка сервера",
                  [c.post_json(url, _body(day, "11:00", "Hc X", "022813009", hold=x)).status for x in (10**30, 0, -1)],
                  [422, 422, 422])
        r = c.post_json(url, _body(day, "11:00", "Hc Unu", "022813003", hold=aid))
        row = _row(c, day, aid)
        res.check("пациент вписан той же строкой, обычный визит", (r.msg, row["name"], row["is_note"], "hold" in row),
                  ("ok", "Hc Unu", False, False))
        con = sqlite3.connect(str(s.dir / "dental.db"), timeout=10)
        try:
            made = con.execute("SELECT created_at FROM appointments WHERE id = ?", (aid,)).fetchone()[0]
        finally:
            con.close()
        res.ok("время записи — вписывание, а не бронь: по нему SMS решает, поздно ли напоминать",
               abs((datetime.now(timezone.utc) - datetime.fromisoformat(made.replace("Z", "+00:00"))).total_seconds()) < 300, made)
        pid = new_patient(c, "Hc Doi", "022813004")
        r = c.post_json(url, _body(day, "11:00", "", "", pid=pid, hold=aid))
        res.check("второй компьютер с выбранной фишей: hold_taken", (r.status, r.msg), (409, "hold_taken"))
        res.check("«Eliberează ora» старого экрана визит не отменяет",
                  (_cmd(c, aid, "status", {"to": "cancelled", "hold": True}, day), _row(c, day, aid)["status"]),
                  ("hold_taken", "confirmed"))

        b2 = _put(s, day, "17:00", rez="cmd-2")
        res.check("«Eliberează ora»", _cmd(c, b2, "status", {"to": "cancelled", "hold": True}, day), "hold_freed")
        row = _row(c, day, b2)
        res.check("снятая: метка и кнопка «Restabilește» с вопросом",
                  (row["status_label"], [(a["to"], a["label"], a["confirm"]) for a in row["hold"]["actions"]]),
                  ("eliberată", [("confirmed", "Restabilește", "Restabiliți rezervarea?")]))
        r = c.post_json(url, _body(day, "17:00", "", "", pid=pid, hold=b2))
        res.check("вписать в снятую: hold_gone, визита нет",
                  (r.status, r.msg, [x["id"] for x in day_model(c, day)["list"] if x["name"] == "Hc Doi"]),
                  (409, "hold_gone", []))
        res.check("«Restabilește»", _cmd(c, b2, "status", {"to": "confirmed", "hold": True}, day), "hold_back")
        res.check("старый экран («Șterge» без признака) освобождает так же",
                  _cmd(c, b2, "status", {"to": "cancelled"}, day), "hold_freed")
        add_appt(c, day, "17:15", "Hc Trei", "022813005", "d2")
        res.check("час отдан визиту — вернуть нельзя, своим словом",
                  (_cmd(c, b2, "status", {"to": "confirmed"}, day), _row(c, day, b2)["status"]), ("hold_lost", "cancelled"))
        con = sqlite3.connect(str(s.dir / "dental.db"), timeout=10)
        try:
            res.check("снята клиникой — телефон отличит от своей отмены",
                      con.execute("SELECT cancel_by FROM appointments WHERE id = ?", (b2,)).fetchone()[0], "clinica")
        finally:
            con.close()

        b3, to = _put(s, day, "08:00", rez="cmd-3"), _d(3)
        mv = {"date": day, "time": "14:15", "doctor": "d2"}
        res.check("перенос брони на час визита — отказ", _cmd(c, b3, "move", mv, day), "conflict")
        res.check("перенос на другой день и к другому врачу",
                  (_cmd(c, b3, "move", {"date": to, "time": "09:30", "doctor": "d3"}, day), _at(c, to, b3)),
                  ("ok_move", ("09:30", "confirmed")))
        ro = [datetime.fromisoformat(x).strftime("%d.%m.%Y") for x in (day, to)]
        texts = [t for t, _a in _events(s)]
        res.check("летопись клиники: вписана, освобождена дважды, перенесена", texts, [
            f"Rezervare completată cu pacient: Dr. Activ Doi · {ro[0]} 11:00–12:00",
            f"Oră rezervată, eliberată la clinică: Dr. Activ Doi · {ro[0]} 17:00–17:45",
            f"Oră rezervată, eliberată la clinică: Dr. Activ Doi · {ro[0]} 17:00–17:45",
            f"Oră rezervată, mutată la clinică: Dr. Activ Doi · {ro[0]} 08:00–08:45 › Dr. Activ Trei · {ro[1]} 09:30–10:15"])
        old = {"to": "cancelled", "hold": True, "was": {"date": day, "time": "08:00", "doctor": "d2", "status": "confirmed"}}
        res.check("«Eliberează ora» по прежнему часу: бронь уже перенесли — отказ, она цела",
                  (_cmd(c, b3, "status", old, day), _at(c, to, b3)), ("appt_moved", ("09:30", "confirmed")))
        res.check("вписанный пациент важнее «было»: слово то же, что и без него",
                  _cmd(c, aid, "status", {**old, "was": {**old["was"], "time": "11:00"}}, day), "hold_taken")
        def fills(name: str, phone: str, was: str = "", time: str = "08:30", **kw) -> str:
            seen = {"was": {"date": day, "time": was, "doctor": "d2", "status": "confirmed"}} if was else {}
            return c.post_json(url, _body(day, time, name, phone, hold=b6, **seen, **kw)).msg

        def cards() -> int:
            con = sqlite3.connect(str(s.dir / "dental.db"), timeout=10)
            try:
                return con.execute("SELECT count(*) FROM patients").fetchone()[0]
            finally:
                con.close()

        b6 = _put(s, day, "08:30", rez="cmd-6")
        _cmd(c, b6, "move", {"date": to, "time": "12:00", "doctor": "d2"}, day)
        n0 = cards()
        res.check("вписать по старому окну в перенесённую бронь: отказ новому и выбранной фише, перенос цел, фиш не прибавилось",
                  (fills("Hc Sapte", "022813010", "08:30"), fills("", "", "08:30", pid=pid), _at(c, to, b6), _row(c, to, b6).get("is_note"),
                   cards() - n0), ("appt_moved", "appt_moved", ("12:00", "confirmed"), True, 0))
        _cmd(c, b6, "move", {"date": day, "time": "08:30", "doctor": "d3"}, to)
        res.check("тот же час у другого врача — тоже отказ", fills("Hc Sapte", "022813010", "08:30"), "appt_moved")
        _cmd(c, b6, "move", {"date": day, "time": "08:30", "doctor": "d2"}, day)
        res.check("бронь на месте, минуту сменили в самом окне — вписан",
                  (fills("Hc Sapte", "022813010", "08:30", time="08:35"), _at(c, day, b6)), ("ok", ("08:35", "confirmed")))
        res.check("вписанный пациент сильнее «было» и здесь", fills("Hc Opt", "022813011", "09:00"), "hold_taken")
        b6 = _put(s, to, "15:00", rez="cmd-7")
        _cmd(c, b6, "move", {"date": day, "time": "12:30", "doctor": "d2"}, to)
        res.check("«было» не прислали (старая вкладка) — как прежде",
                  (fills("Hc Opt", "022813011", time="12:45"), _at(c, day, b6)), ("ok", ("12:45", "confirmed")))
        c.post_json("/api/doctors/d3/parallel", {"on": True})
        b4 = _put(s, day, "10:00", "d3", rez="cmd-4")
        add_appt(c, day, "11:00", "Hc Patru", "022813006", "d3")
        r = c.post_json(url, {**_body(day, "10:00", "Hc Cinci", "022813007", hold=b4, duration="90"), "doctor": "d3"})
        res.check("врач с Control: отказ называет визит, а не саму заполняемую бронь",
                  (r.msg, json.loads(r.body)["data"]["who"]), ("conflict", "Hc Patru"))
        arch = {"name": "Dr. Activ Patru", "status": "arhivat"}
        b5 = _put(s, day, "10:00", "d4", rez="cmd-5")
        r = c.post_json("/api/doctors/d4", arch)
        res.check("врача с бронью в архив нельзя, и причина — бронь", (r.status, r.msg, json.loads(r.body)["text"]),
                  (409, "arch_hold", "Medicul are ore rezervate de pe telefon — completați pacienții sau eliberați orele, "
                                    "apoi arhivați-l"))
        add_appt(c, day, "14:00", "Hc Sase", "022813008", "d4")
        res.check("бронь и визит вместе — названа бронь", c.post_json("/api/doctors/d4", arch).msg, "arch_hold")
        _cmd(c, b5, "status", {"to": "cancelled", "hold": True}, day)
        res.check("бронь освобождена, визит остался — прежний отказ о визитах", c.post_json("/api/doctors/d4", arch).msg, "arch_busy")
        note = _note(c, day, "19:00", "Pauza")
        res.check("заметка стойки — прежние ответы", (_cmd(c, note, "status", {"to": "cancelled"}, day),
                                                     _cmd(c, note, "status", {"to": "confirmed"}, day)), ("", ""))


def _hold_items(d: dict) -> list[tuple]:
    return [(x["title"], x["text"], x["open"], x["act"], x["tone"]) for x in d["items"] if x["id"].startswith("hold")]


def _watch_once(notices, rows: list) -> frozenset:
    """Один круг сторожа часов; отдаёт набор `id`, который он посчитал."""
    async def fetch() -> list:
        return rows

    async def run() -> None:
        notices._wake = asyncio.Event()
        task = asyncio.create_task(notices._watch(60))
        await asyncio.sleep(0.05)
        task.cancel()

    keep = (notices._wake, notices._told, dict(notices._holds), appdb.notice_holds, appdb._CONN)
    try:
        notices._holds.update(rows=[], top=None)
        appdb.notice_holds, appdb._CONN = fetch, object()
        asyncio.run(run())
        return notices._told
    finally:
        notices._wake, notices._told, holds, appdb.notice_holds, appdb._CONN = keep
        notices._holds.update(holds)


def suite_bell(res: Result) -> None:
    """Колокольчик: брони без пациента и прошедшие — по строке на вид; каждому — брони его журнала."""
    from app.core import notices    # не вверху: рабочему процессу наборов движок нужен после своего профиля
    with Server() as s:
        c = Client(s.url).login()

        def bell() -> dict:
            return json.loads(c.get("/api/notices").body)["data"]

        day = _d(2)
        _note(c, day, "16:00", "Pauza")
        d = bell()
        res.ok("без броней ни строки, ни слова в подсказке", not _hold_items(d) and "rezervăr" not in d["empty"] + d["foot"],
               d["empty"])
        a = _put(s, day, "11:00")
        when = datetime.fromisoformat(day)
        wd = ("luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică")
        word = f"{wd[when.weekday()]} {when:%d.%m}, 11:00 · Dr. Activ Doi. "
        go = f"/admin/all?date={day}#rezervare-{a}"
        res.check("одна бронь", _hold_items(bell()), [
            ("Rezervare fără pacient", word + "Completați pacientul sau eliberați ora.", go, "Deschide rezervarea", "brand")])
        _put(s, day, "12:00", "d3")
        res.check("две — числом, в тексте ближайшая", [(x[0], x[2]) for x in _hold_items(bell())],
                  [("Rezervări fără pacient: 2", go)])
        old = _d(-1)
        p = _put(s, old, "10:00")
        got = _hold_items(bell())
        d = bell()
        res.ok("с бронями подсказки их называют", all("rezervările fără pacient" in d[k] for k in ("empty", "foot")), str(d))
        res.check("час прошёл — своя строка, в числе остальных её нет", sorted((x[0], x[2], x[4]) for x in got),
                  sorted([("Rezervări fără pacient: 2", go, "brand"),
                          ("Rezervare fără pacient", f"/admin/all?date={old}#rezervare-{p}", "warn")]))
        res.ok("…и её слова", any(x[1].endswith("Ora a trecut fără pacient.") for x in got), str(got))
        res.check("второй опрос — то же тело", bell(), bell())
        for x, at in ((a, day), (p, old)):
            _cmd(c, x, "status", {"to": "cancelled", "hold": True}, at)
        res.check("освобождённые ушли, чужая осталась", [x[0] for x in _hold_items(bell())], ["Rezervare fără pacient"])

    now = datetime.now(timezone.utc)
    keep = dict(notices._holds)
    notices._holds["top"] = None
    try:
        notices._holds["rows"] = [
            {"id": i, "starts_at": now + timedelta(days=1), "duration_min": 30, "doctor": n, "doctor_id": dk, "at": now}
            for i, (dk, n) in enumerate(notices.eng.DOCTORS.items(), 1)]
        it = notices.hold_item(now)
        res.check("у часов Windows — без имени, часа и врача", it, {
            "id": f"rezervare:{now:%Y%m%dT%H%M%S}Z", "title": "Oră rezervată de pe telefon",
            "body": "Completați pacientul în Panoul principal.", "open": "/admin"})
        res.check("…час прошёл — часы молчат", notices.hold_item(now + timedelta(days=2)), None)
        first = next(iter(notices.eng.DOCTORS))
        med = _hold_items(notices.bell({"id": "m", "role": "medic", "doctor_id": first}))
        res.check("врачу — только своя бронь", [(x[0], x[2].rsplit("-", 1)[1]) for x in med], [("Rezervare fără pacient", "1")])
        res.check("учётке врача без привязки — ничего", _hold_items(notices.bell({"id": "x", "role": "medic"})), [])
        desk = {"id": "r-read", "role": "receptie"}
        two = [{**notices._holds["rows"][0], "id": 1, "at": now - timedelta(minutes=5)}, {**notices._holds["rows"][0], "id": 2}]
        notices._holds["rows"] = two
        late = next(x["id"] for x in notices.bell(desk)["items"] if x["id"].startswith("holds_open"))
        appdb._READS["r-read"] = {late: now}
        notices._holds["rows"] = two[:1]
        res.check("прочитал позднюю, её разобрали — прежняя не новость",
                  [x["unread"] for x in notices.bell(desk)["items"] if x["id"].startswith("holds_open")], [False])
        notices._holds["rows"] = [{**two[0], "id": 3, "at": now + timedelta(minutes=5)}]
        res.check("…а новая бронь — новость",
                  [x["unread"] for x in notices.bell(desk)["items"] if x["id"].startswith("holds_open")], [True])
        appdb._READS.pop("r-read")
        pair = [{**two[0], "id": 4}, {**two[0], "id": 5, "at": now}]
        heard = _watch_once(notices, pair)
        res.check("две брони за один круг — одно уведомление", len([i for i in heard if i.startswith("rezervare:")]), 1)
        notices._holds.update(rows=pair[:1], top=now)
        res.check("…позднюю разобрали — часы о прежней второй раз не говорят", notices.hold_item(now), None)
        notices._holds["top"] = None
        res.ok("сторож часов читает брони сам, без опроса колокольчика", any(i.startswith("rezervare:") for i in heard), str(heard))
        notices._holds["rows"] = [
            {"id": i, "starts_at": now + timedelta(days=1), "duration_min": 30, "doctor": n, "doctor_id": dk, "at": now}
            for i, (dk, n) in enumerate(notices.eng.DOCTORS.items(), 1)]
        res.check("регистратуре — все", [x[0] for x in _hold_items(notices.bell({"id": "r", "role": "receptie"}))],
                  [f"Rezervări fără pacient: {len(notices.eng.DOCTORS)}"])
    finally:
        notices._holds.update(keep)
    demo = {p.name: p.read_text(encoding="utf-8") for p in (BOT.parent / "demo").glob("*.py")}
    res.ok("засев демо сайта броней не ставит", "seed.py" in demo
           and not [n for n, t in demo.items() if "add_hold" in t or "rez_id" in t], str(sorted(demo)))


def suite_bell_plan(res: Result) -> None:
    """Колокольчик спрашивает о бронях постоянно: выборка идёт по номерам броней, а не по всем визитам, и порядок прежний."""
    from app.db import notices as rows
    asked, real = [], rows._fetch

    async def fetch(sql: str, *args) -> list:
        asked.append((sql, args))
        return []
    rows._fetch = fetch
    try:
        asyncio.run(rows.notice_holds())
    finally:
        rows._fetch = real
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_hold_plan_"))
    try:
        with Server(dir_=work) as s:
            c, day = Client(s.url).login(), _d(2)
            add_appt(c, day, "09:00", "Hp Unu", "022815101", "d2")
            _note(c, day, "16:00", "Pauza")
            ids = [_put(s, d, t, dk, rez=rez) for d, t, dk, rez in (
                (day, "12:00", "d3", "a"), (_d(3), "10:00", "d2", "b"), (day, "12:00", "d2", "c"), (_d(1), "15:00", "d2", "d"))]
            _cmd(c, _put(s, day, "13:00", "d2", rez="e"), "status", {"to": "cancelled", "hold": True}, day)
        con = sqlite3.connect(str(work / "dental.db"))
        try:
            (sql, args), = asked
            plan = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, args)]
            got = [r[0] for r in con.execute(sql, args)]
        finally:
            con.close()
        res.check("визиты целиком не читаются: только брони", [p for p in plan if "appointments" in p],
                  ["SEARCH appointments USING INDEX ix_appt_rez (rez_id>?)"])
        res.check("брони по времени, в один час — по номеру; снятой, визита и заметки нет", got, [ids[3], ids[0], ids[2], ids[1]])
    finally:
        _rmtree_settled(work)


# ---- шаг схемы ----

def suite_step(res: Result) -> None:
    """Шаг 16 приходит повторно: оборвался после любого оператора; старые записи целы, номер посылки один."""
    step = next(k for k, v in appdb.MIGRATIONS.items() if v is appdb.REZ_DDL)
    res.check("шаг 16 исполняется", (step, step <= appdb.SCHEMA_VERSION, len(appdb.REZ_DDL)), (16, True, 4))
    cols = ("rez_id", "rez_by", "rez_name")
    day = _d(2)
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_rez_"))
    try:
        dbfile = work / "dental.db"
        with Server(dir_=work) as s:
            c = Client(s.url).login()
            add_appt(c, day, "09:00", "Hm Vechi", "022814001", "d2")
            _note(c, day, "12:00", "Pauza veche")
            old = [(r["id"], r["time"], r["name"], r["service"], r["status"]) for r in day_model(c, day)["list"]]
        for done in range(len(cols), -1, -1):
            con = sqlite3.connect(str(dbfile))
            try:
                con.execute("DROP INDEX IF EXISTS ix_appt_rez")
                for name in cols[done:]:
                    con.execute(f"ALTER TABLE appointments DROP COLUMN {name}")
                con.execute("UPDATE schema_meta SET value = '15' WHERE key = 'version'")
                con.commit()
            finally:
                con.close()
            with Server(dir_=work) as s:
                c = Client(s.url).login()
                now = [(r["id"], r["time"], r["name"], r["service"], r["status"]) for r in day_model(c, day)["list"]]
                con = sqlite3.connect(str(dbfile))
                try:
                    have = {r[1] for r in con.execute("PRAGMA table_info(appointments)")}
                    sql = con.execute("SELECT sql FROM sqlite_master WHERE name = 'ix_appt_rez'").fetchone()
                    ver = con.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[0]
                finally:
                    con.close()
            res.check(f"оборвался после {done} колонок: версия, колонки, индекс, прежний день",
                      (ver, set(cols) <= have, bool(sql) and "UNIQUE" in sql[0] and "rez_id IS NOT NULL" in sql[0], now),
                      (str(appdb.SCHEMA_VERSION), True, True, old))
        with Server(dir_=work) as s:
            _put(s, day, "15:00", rez="una")
            try:
                _put(s, _d(3), "15:00", rez="una")
                twice = "легла"
            except sqlite3.IntegrityError:
                twice = "отказ"
            res.check("вторая строка с тем же номером посылки", twice, "отказ")
    finally:
        _rmtree_settled(work)


def suite_cols(res: Result) -> None:
    """Колонки брони без шага схемы: база без них, обрыв между двумя, повтор; наружу они не выходят."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_hold_cols_"))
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


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "worker":
        _worker(sys.argv[2])
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Бронь\"")
        sys.exit(2)
