# -*- coding: utf-8 -*-
"""Засев сетки журнала для `look_sweep --grid`: 8 или 15 врачей, Control, два кабинета, все статусы и отметки звонка."""
from __future__ import annotations

import json
import pathlib
import random
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from harness import ROOT, Client, add_appt, day_model

# профиль прогона (`clinic_test.json`) открыт 7–21 каждый день; часы врача за ними — сегодня он не принимает
CLOSE = 21


class Doc(NamedTuple):
    name: str
    spec: str
    rooms: list[str]
    control: bool
    hours: tuple[int, int]
    photo: str = ""


DOCTORS = [
    Doc("Dr. Elena Rusu", "Terapie", ["Cabinet 1"], True, (8, 19), "d1.jpg"),
    Doc("Dr. Ana Codreanu", "Igienă · Albire", ["Cabinet 2"], False, (8, 13)),
    Doc("Dr. Ion Munteanu", "Chirurgie · Implantologie", ["Chirurgie", "Implant"], False, (8, 19), "d2.jpg"),
    Doc("Dr. Vasile Ciobanu", "Protetică", ["Cabinet 3"], True, (8, 19), "d4.jpg"),
    Doc("Dr. Mariana Lungu", "Ortodonție", ["Cabinet 4"], False, (8, 15)),
    Doc("Dr. Victor Țurcanu", "Endodonție", ["Cabinet 5"], False, (8, 19)),
    Doc("Dr. Cristina Botnaru", "Pedodonție", ["Cabinet 6"], False, (13, 19)),
    Doc("Dr. Sergiu Popa", "Chirurgie", ["Cabinet 7"], False, (CLOSE, CLOSE + 1)),
    Doc("Dr. Natalia Cebotari", "Terapie", ["Cabinet 8"], False, (8, 19)),
    Doc("Dr. Andrei Moraru", "Implantologie", ["Cabinet 9"], False, (8, 14)),
    Doc("Dr. Irina Sârbu", "Igienă", ["Cabinet 10"], False, (8, 19)),
    Doc("Dr. Dumitru Cojocaru", "Protetică", ["Cabinet 11"], False, (13, 19)),
    Doc("Dr. Olga Vieru", "Ortodonție", ["Cabinet 12"], False, (15, 19)),
    Doc("Dr. Pavel Rotaru", "Terapie", ["Cabinet 13"], False, (8, 19)),
    Doc("Dr. Tatiana Guțu", "Pedodonție", ["Cabinet 14"], False, (8, 19)),
]
SIZES = (8, 15)

# consult, pain, hygiene и long уже есть в профиле прогона
SERVICES = [
    ("filling", "Tratament carie", 60), ("endo", "Tratament canal", 90), ("extraction", "Extracție dinte", 45),
    ("implant", "Implant dentar", 90), ("crowns", "Coroană ceramică", 60), ("ortho", "Control aparat dentar", 30),
    ("kids", "Sigilare (copii)", 30), ("whitening", "Albire dentară", 90), ("xray", "Radiografie", 15),
    ("control", "Control", 15),
]
DUR = {"consult": 30, "pain": 30, "hygiene": 60, "long": 120, **{s: d for s, _, d in SERVICES}}
BY_SPEC = {
    "Terapie": ["filling", "consult", "filling", "endo", "xray", "pain"],
    "Igienă · Albire": ["hygiene", "hygiene", "whitening"],
    "Igienă": ["hygiene", "consult"],
    "Chirurgie · Implantologie": ["extraction", "implant", "consult", "pain", "long"],
    "Chirurgie": ["extraction", "consult"],
    "Implantologie": ["implant", "consult", "implant"],
    "Protetică": ["crowns", "consult", "crowns"],
    "Ortodonție": ["ortho", "ortho", "consult"],
    "Endodonție": ["endo", "endo", "consult"],
    "Pedodonție": ["kids", "kids", "consult", "filling"],
}
FIRST = ["Maria", "Ion", "Elena", "Andrei", "Ana", "Mihai", "Cristina", "Victor", "Natalia", "Sergiu", "Olga",
         "Dumitru", "Tatiana", "Alexandru", "Irina", "Vlad", "Daniela", "Nicolae", "Liliana", "Roman"]
LAST = ["Popescu", "Ceban", "Bivol", "Turcan", "Bodiu", "Gheorghiu", "Cazacu", "Melnic", "Rață", "Bejenaru",
        "Grosu", "Pascal", "Cucu", "Ursu", "Croitoru", "Toma", "Morari", "Crudu", "Zaharia", "Lupu"]
CALLS = ("", "ok", "noanswer", "cant")
STATUSES = ("confirmed", "waiting", "arrived", "done", "noshow")
CONTROL = "~control"
# лишние полминуты держат счётчик ожидания на одной минуте, если кадр снят за `look_sweep.DRIFT_MS`
WAIT = timedelta(minutes=12, seconds=30)


def _hm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _need(r, want: str, what: str) -> None:
    if r.status != 200 or r.msg != want:
        raise SystemExit(f"засев сетки: {what} — {r.status} {r.msg!r}: {r.body[:200]}")


def _doctors(c: Client, n: int) -> list[tuple]:
    """Врачи профиля прогона переименовываются, недостающие заводятся — фишей врача, как у клиники."""
    have = [d["id"] for d in json.loads(c.get("/api/doctors").body)["data"]["doctors"] if d["status"] == "activ"]
    out = []
    for i, (name, spec, rooms, ctl, (wf, wt), photo) in enumerate(DOCTORS[:n]):
        if i < len(have):
            dk = have[i]
        else:
            r = c.post_json("/api/doctors", {"name": name, "spec": spec})
            _need(r, "new_med", f"врач {name}")
            dk = json.loads(r.body)["data"]["id"]
        r = c.post_json(f"/api/doctors/{dk}", {
            "name": name, "spec": spec, "phone": "", "email": "", "color": "", "auto_color": True,
            "work_from": str(wf), "work_to": str(wt), "status": "activ", "rooms": [{"name": x} for x in rooms]})
        _need(r, "ok_med", f"фиша {name}")
        lanes = [x["id"] for x in json.loads(r.body)["data"]["rooms"]]
        if ctl:
            _need(c.post_json(f"/api/doctors/{dk}/parallel", {"on": True}), "ok_par_on", f"Control у {name}")
        if photo:
            pic = (ROOT / "demo" / "photos" / photo).read_bytes()
            _need(c.post_file(f"/api/doctors/{dk}/photo", "file", photo, pic, mime="image/jpeg"),
                  "ok_photo", f"фото {name}")
        out.append((dk, spec, lanes + ([CONTROL] if ctl else []), wf, wt))
    return out


def _services(c: Client) -> None:
    """Прайс шире профиля прогона — у плиток сетки разные цвета услуг; врачи у услуг не ограничены."""
    rows = json.loads(c.get("/api/settings/services").body)["data"]["services"]
    rows += [{"id": sid, "ro": ro, "ru": ro, "price": "", "duration": dur} for sid, ro, dur in SERVICES]
    for row in rows:
        row["docs"] = []
    _need(c.post_json("/api/settings/services", {"services": rows}), "ok_set", "услуги")


def _plan(docs: list[tuple], n: int) -> list[tuple]:
    """Плотный день: визиты подряд с редкими окнами, второй кабинет реже, у Control — короткие контроли поверх."""
    rnd = random.Random(1207 + n)
    out = []
    for dk, spec, lanes, wf, wt in docs:
        if wf >= CLOSE:
            continue
        rooms = [x for x in lanes if x != CONTROL]
        for k, room in enumerate(rooms):
            m = wf * 60 + 60 * k
            while m < wt * 60 - 15:
                if rnd.random() > (0.45 if k else 0.86):
                    m += rnd.choice((30, 45, 60, 90))
                    continue
                svc = rnd.choice(BY_SPEC[spec])
                if m + DUR[svc] > wt * 60:
                    break
                if 13 * 60 <= m < 14 * 60 and rnd.random() < 0.5:
                    m = 14 * 60
                    continue
                out.append((dk, m, svc, DUR[svc], room))
                m += DUR[svc] + rnd.choice((0, 0, 0, 5, 15))
        if CONTROL in lanes:
            for m in sorted(rnd.sample(range(wf * 60 + 30, wt * 60 - 30, 15), 4)):
                out.append((dk, m, "control", 15, CONTROL))
    return sorted(out, key=lambda x: (x[1], x[0]))


def seed(c: Client, day: str, n: int, clock, t0: datetime) -> list[int]:
    """Врачи, услуги, визиты и исходы путём клиники; часы сервера ставятся на миг каждого исхода. Ответ — визиты «nu poate veni»."""
    if n not in SIZES:
        raise SystemExit(f"--grid: засев знает {SIZES} врачей, а не {n}")
    docs = _doctors(c, n)
    _services(c)
    plan = _plan(docs, n)
    rnd = random.Random(42 + n)
    names = [f"{a} {b}" for a, b in rnd.sample([(a, b) for a in LAST for b in FIRST], len(plan))]
    for i, ((dk, m, svc, dur, room), name) in enumerate(zip(plan, names)):
        _need(add_appt(c, day, _hm(m), name, f"0607{n:02d}{i:03d}", doctor=dk, service=svc,
                       duration=str(dur), room=room), "ok", f"визит {dk} {_hm(m)} {svc} ({room})")
    aid = {r["name"]: r["id"] for r in day_model(c, day)["list"] if not r["is_note"]}

    base = t0.replace(hour=0, minute=0)
    now = t0.hour * 60 + t0.minute
    late, cant, k = False, [], 0
    for i, ((dk, m, svc, dur, room), name) in enumerate(zip(plan, names)):
        if m + dur <= now:
            steps = ([("noshow", base + timedelta(minutes=m + 15))] if i % 9 == 4 else
                     [("waiting", base + timedelta(minutes=m - 10)), ("arrived", base + timedelta(minutes=m)),
                      ("done", base + timedelta(minutes=m + dur))])
        elif m <= now - 10 and not late:
            late, steps = True, []
        elif m <= now:
            steps = [("waiting", base + timedelta(minutes=m - 10)), ("arrived", base + timedelta(minutes=m))]
        elif m - now <= 20:
            steps = [("waiting", t0 - WAIT)]
        else:
            steps, call = [], CALLS[k % len(CALLS)]
            k += 1
            if call == "cant":
                cant.append(aid[name])
            elif call:
                _need(c.post_json(f"/api/schedule/desk/call/{aid[name]}?screen=panel", {"result": call}),
                      "", f"звонок {call} у {name}")
        for to, at in steps:
            clock.set(at)
            _need(c.post_json(f"/api/schedule/appointments/{aid[name]}/status?screen=panel", {"to": to}),
                  "", f"исход {to} у {name}")
    clock.set(t0)
    return cant


def answer_cant(db: pathlib.Path, aids: list[int], at: datetime) -> None:
    """«Nu pot veni» ссылкой из SMS: строку пишет только облако (`schedule/plink.apply`), здесь — той же строкой в базу."""
    stamp = at.astimezone(timezone.utc).isoformat(timespec="seconds")
    con = sqlite3.connect(db)
    try:
        con.executemany("INSERT INTO appt_calls(appointment_id, result, actor, at, via) VALUES(?, 'cant', 'pacient', ?, 'sms')"
                        " ON CONFLICT(appointment_id) DO UPDATE SET result = 'cant', at = excluded.at, via = 'sms'",
                        [(a, stamp) for a in aids])
        con.commit()
    finally:
        con.close()


def check(c: Client, day: str, n: int) -> dict:
    """Сетка засеяна целиком — иначе отказ словами; ответ — параметры адресов карты (`mount_sweep.fill`)."""
    cols = day_model(c, day)["canvas"]["columns"]
    appts = [(col, b) for col in cols for b in col["blocks"] if b.get("kind") == "appt"]
    missing = ([f"врачей {len(cols)} из {n}"] if len(cols) != n else [])
    missing += [f"статус {s}" for s in STATUSES if not any(b["status"] == s for _, b in appts)]
    missing += [f"звонок {x or 'нет'}" for x in CALLS
                if not any(b["status"] == "confirmed" and b["call"] == x for _, b in appts)]
    ctl = {col["id"] for col, b in appts if b.get("room_id") == CONTROL}
    missing += [f"визиты Control у двух врачей, а не у {len(ctl)}"] if len(ctl) != 2 else []
    if not any(sum(not x.get("control") for x in col["rooms"]) > 1 for col in cols):
        missing.append("врач с двумя кабинетами")
    missing += [] if any(not any(col["cells"]) for col in cols) else ["врач без часов"]
    if missing:
        raise SystemExit("засев сетки неполон: " + "; ".join(missing))
    # день врача, фиша и окно визита — у врача с Control: там и дорожка, и факты карточки
    mine = sorted(((col, b) for col, b in appts if col["id"] in ctl), key=lambda x: x[1]["status"] != "arrived")
    col, b = mine[0]
    return {"dk": col["id"], "pid": str(b["pid"]), "appt_id": str(b["id"])}
