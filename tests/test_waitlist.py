"""«Vrea mai devreme»: галочка, освободившиеся места, «Mută», «Mutări».

Что стережётся (перенос делает стойка, без SMS): место
записывают ровно отмена и перенос визита и только при желающих («нет желающих — нет строки»);
кандидат — тот же врач, запись позже места, визит влезает, у пациента нет другой записи в это
время, очередь — кто раньше попросил; «Mută» — проба и перенос общим швом `_move_appt` с
проверками «место впереди» и «влезает целиком»; галочка снимается сама при переносе раньше;
прежнее место перенесённого — новое место (цепочка); живой канал неподвижен; стирание
пациента уносит его приглашения, место остаётся; права — по журналу вошедшего.

Часы подменены: вторник, 10:00; клиника прогона открыта каждый день 07–21.
"""
import io
import json
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import date, datetime, timedelta, timezone

import test_plink as tp
import test_sms as ts
from harness import (BOT, FIXTURES, PYTHON, Client, Clock, Result, Server, TZ, _rmtree_settled, add_appt, appt_id,
                     day_model)

if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))
from app import db as appdb  # noqa: E402

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=TZ)
NO_KEY = {"ADMIN_KEY": ""}


def _d(n: int) -> str:
    return (date(2026, 12, 1) + timedelta(days=n)).isoformat()


def _j(r) -> dict:
    return json.loads(r.body)


def _book(c: Client, day: str, time: str, name: str, phone: str, doctor: str = "d2",
          dur: int = 30, **extra) -> int:
    r = add_appt(c, day, time, name, phone, doctor=doctor, duration=str(dur), **extra)
    if r.msg not in ("ok", "room_busy"):
        raise AssertionError(f"запись {name} {day} {time}: {r.status} {r.msg}")
    return appt_id(c, day, name)


def _earlier(c: Client, aid: int, on: bool = True):
    return c.post_json(f"/api/schedule/appointments/{aid}/earlier?screen=panel", {"on": on})


def _status(c: Client, aid: int, to: str):
    return c.post_json(f"/api/schedule/appointments/{aid}/status?screen=panel", {"to": to})


def _live(c: Client) -> dict:
    return _j(c.get("/api/schedule/live?screen=panel"))["data"]


def _wl(c: Client) -> dict:
    return _live(c)["desk"]["earlier"]


def _card(c: Client, day: str, aid: int) -> dict:
    return day_model(c, day)["cards"][str(aid)]


def _places(c: Client, q: str = "") -> dict:
    return _j(c.get("/api/schedule/places" + (f"?{q}" if q else "")))["data"]


def _probe(c: Client, oid: int, aid: int):
    return c.post_json(f"/api/schedule/places/{oid}/probe", {"appt": aid})


def _move(c: Client, oid: int, aid: int):
    return c.post_json(f"/api/schedule/places/{oid}/move", {"appt": aid})


def _feed(c: Client, pid: int) -> list:
    return [x["text"] for x in _j(c.get(f"/api/patients/{pid}/activity"))["data"]["items"]]


def _rows(s: Server, sql: str) -> list:
    con = sqlite3.connect(s.dir / "dental.db")
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def _start(c: Client, day: str, aid: int) -> str:
    return next(r["time"] for r in day_model(c, day)["list"] if r["id"] == aid)


def suite_flow(res: Result) -> None:
    """Случаи А1–А5, Г20, Е26, Е31: обычный ход стойки от галочки до «Mutări azi»."""
    with Clock(T0), Server() as s:
        c = Client(s.url).login()
        # желающие у d2: Popescu (галочка в окне записи), Ionescu (в окне визита, позже);
        # у d3 — Rotaru (другой врач); у d2 — визит Lungu на четверг 14:00, 60 минут
        a = _book(c, _d(6), "10:00", "Popescu Ana", "069300001", earlier=True)
        b = _book(c, _d(7), "11:00", "Ionescu Maria", "069300002", sms=False)
        res.check("галочка из окна визита — 200 без состояния", (_earlier(c, b).status,
                                                                 "data" in _j(_earlier(c, b))), (200, False))
        r3 = _book(c, _d(6), "09:00", "Rotaru Mihai", "069300003", doctor="d3", earlier=True)
        x = _book(c, _d(2), "14:00", "Lungu Petru", "069300004", dur=60)
        nb = _book(c, _d(2), "16:00", "Nicio Dorinta", "069300005", doctor="d4", dur=30)
        ca = _card(c, _d(6), a)
        res.check("окно визита: галочка с днём и автором",
                  (ca["earlier"], ca["earlier_gone"]), ({"on": True, "since": "01.12", "by": "Director"}, None))
        res.check("окно визита без галочки: строка есть, выключена",
                  _card(c, _d(2), x)["earlier"], {"on": False, "since": "", "by": ""})
        pa = _j(c.get(f"/api/patients?q=069300001"))["data"]["rows"][0]["id"]
        res.ok("летопись: «Vrea mai devreme: da»", "Vrea mai devreme: da" in _feed(c, pa), f"{_feed(c, pa)}")
        res.check("плитка канвы несёт галочку (будильник у имени)",
                  next(bl["earlier"]["on"] for col in day_model(c, _d(6))["canvas"]["columns"]
                       for bl in col["blocks"] if bl.get("id") == a), True)
        w = _wl(c)
        res.check("раздел до освобождения: мест 0, желающих 3, переносов нет",
                  (w["n"], w["n_wait"], w["places"], w["moved"]), (0, 3, [], []))
        res.check("кто ждёт — по очереди просьбы, с врачом",
                  [(x["name"], x["doctor"]) for x in w["waiting"]],
                  [("Popescu Ana", "Dr. Activ Doi"), ("Ionescu Maria", "Dr. Activ Doi"),
                   ("Rotaru Mihai", "Dr. Activ Trei")])

        # А1: отмена у врача без желающих — строки нет; у d2 — место с двумя желающими
        res.check("отмена у d4 без желающих — 200", _status(c, nb, "cancelled").status, 200)
        res.check("нет желающих — нет строки (таблица мест пуста)",
                  _rows(s, "SELECT COUNT(*) FROM slot_offers")[0][0], 0)
        _status(c, x, "cancelled")
        w = _wl(c)
        res.check("место: врач, день и час словами, минуты, причина",
                  [(p["doctor_id"], p["when"], p["minutes"], p["cause"], p["n"]) for p in w["places"]],
                  [("d2", "joi 03.12, 14:00", 60, "cancel", 2)])
        res.check("желающие по очереди «кто раньше попросил», другой врач — нет (В17)",
                  [(p["q"], p["name"], p["now"]) for p in w["places"][0]["people"]],
                  [(1, "Popescu Ana", "luni 07.12, 10:00"), (2, "Ionescu Maria", "marți 08.12, 11:00")])
        res.ok("Е26: «Fără SMS» не мешает строке стойки",
               any(p["name"] == "Ionescu Maria" for p in w["places"][0]["people"]))
        res.check("телефон человека — для звонка", w["places"][0]["people"][0]["phone"], "069300001")
        oid = w["places"][0]["id"]
        # А4 и сторож 9: тело неподвижно — второй опрос 204
        h = c.get("/api/schedule/live?screen=panel").header("X-DP-Hash")
        res.check("живой канал неподвижен: второй опрос — 204",
                  c.get("/api/schedule/live?screen=panel", {"X-DP-Hash": h}).status, 204)

        # А2: «Mută» — проба, потом перенос
        r = _probe(c, oid, a)
        res.check("первое нажатие — проба: «locul este liber», ничего не пишет",
                  (r.status, r.msg, _start(c, _d(6), a)), (200, "wl_ok", "10:00"))
        r = _move(c, oid, a)
        res.check("второе нажатие — перенос", (r.status, r.msg), (200, "ok_wl_move"))
        res.check("запись стоит на месте: четверг 14:00", _start(c, _d(2), a), "14:00")
        ca = _card(c, _d(2), a)
        res.check("галочка снялась сама, слово сервера с прежним началом и автором",
                  (ca["earlier"]["on"], ca["earlier_gone"]["kind"], ca["earlier_gone"]["text"].startswith(
                      "Mutată mai devreme, de pe luni 07.12, 10:00. Bifa „Vrea mai devreme” s-a scos singură — Director")),
                  (False, "moved", True))
        feed = _feed(c, pa)
        res.ok("летопись: перенос и снятие галочки",
               any(t.startswith("Vizită mutată: 03.12.2026 14:00") for t in feed)
               and "Vrea mai devreme: nu — vizita a fost mutată mai devreme" in feed, f"{feed}")
        w = _wl(c)
        res.check("«Mutări azi»: кто, куда, откуда, кем",
                  [(m["name"], m["to"], m["from"], m["by"]) for m in w["moved"]],
                  [("Popescu Ana", "joi 03.12, 14:00", "luni 07.12, 10:00", "Director")])
        # Г20: прежнее место победителя — место цепочки, у него свой желающий
        res.check("прежнее место перенесённого — новое место (цепочка) с желающим",
                  [(p["when"], p["cause"], [x["name"] for x in p["people"]]) for p in w["places"]],
                  [("luni 07.12, 10:00", "chain", ["Ionescu Maria"])])
        res.check("в таблице: первое место заполнено, цепочка — глубина 1 от него",
                  _rows(s, "SELECT state, cause, parent_id, depth FROM slot_offers ORDER BY id"),
                  [("filled", "cancel", None, 0), ("open", "chain", oid, 1)])
        res.check("повтор «Mută» по заполненному месту — отказ «locul nu mai este liber»",
                  (_move(c, oid, b).status, _move(c, oid, b).msg), (409, "wl_closed"))
        # А3: крестик закрывает место, галочка у пациента остаётся
        chain = w["places"][0]["id"]
        r = c.post_json(f"/api/schedule/places/{chain}/drop", {})
        res.check("крестик «Nu mai arăta» — место ушло с главной", (r.msg, _wl(c)["n"]), ("ok_wl_drop", 0))
        res.check("галочка Ionescu осталась", _card(c, _d(7), b)["earlier"]["on"], True)
        lst = _places(c)
        res.check("экран «Locuri eliberate»: исходы и перенос",
                  [(x["when"], x["outcome"], (x["moved"] or {}).get("name")) for x in lst["rows"]],
                  [("luni 07.12, 10:00", "închis de recepție", None),
                   ("joi 03.12, 14:00", "mutat", "Popescu Ana")])
        res.check("заполненное место помнит, сколько было желающих", lst["rows"][1]["n"], 2)
        res.check("отбор «Mutate»", [x["outcome"] for x in _places(c, "kind=won")["rows"]], ["mutat"])
        res.check("перенос без SMS о месте: «mutată» не ждут ни в «Mutări azi», ни на экране",
                  (w["moved"][0]["sms"], w["moved"][0]["sms_text"], (lst["rows"][1]["moved"] or {}).get("sms")),
                  ("", "", ""))

        # А5: отменили по ошибке и вернули — место ушло само
        y = _book(c, _d(3), "09:00", "Greseala Vasile", "069300006")
        _status(c, y, "cancelled")
        res.check("отмена — место есть", [p["when"] for p in _wl(c)["places"]], ["vineri 04.12, 09:00"])
        _status(c, y, "confirmed")
        res.check("«Redeschide» — место занято, строки нет", _wl(c)["places"], [])
        res.check("экран: исход читается «ocupat manual»",
                  next(x["outcome"] for x in _places(c)["rows"] if x["when"] == "vineri 04.12, 09:00"),
                  "ocupat manual")
        ry = _card(c, _d(6), r3)
        res.check("Rotaru у d3 галочку держит, мест у d3 нет", (ry["earlier"]["on"], _wl(c)["n_wait"]), (True, 2))


def suite_races(res: Result) -> None:
    """Случаи Б6–Б9, В16, В18, В19: место заняли, двое желающих, запись изменилась, не влезает."""
    with Clock(T0) as clock, Server() as s:
        c = Client(s.url).login()
        early = _book(c, _d(5), "10:00", "Primul Cerut", "069310001")
        late = _book(c, _d(5), "12:00", "Al Doilea", "069310002", earlier=True)
        long_ = _book(c, _d(6), "10:00", "Lung Nouazeci", "069310003", dur=90, earlier=True)
        dup = _book(c, _d(6), "12:00", "Are Alta", "069310004", earlier=True)
        clock.set(T0 + timedelta(minutes=5))
        _earlier(c, early)          # попросил ПОЗЖЕ всех: очередь по времени просьбы, не записи
        _book(c, _d(2), "14:00", "Are Alta", "069310004", doctor="d3", dur=30)
        x = _book(c, _d(2), "14:00", "Liber Patru", "069310005", dur=60)
        _book(c, _d(2), "15:00", "Vecin Dupa", "069310006", dur=30)
        _status(c, x, "cancelled")
        p = _wl(c)["places"][0]
        res.check("Б8: двое — первым тот, кто раньше попросил; В16: 90 минут не влезают; В18: занятый пациент — нет",
                  [q["name"] for q in p["people"]], ["Al Doilea", "Primul Cerut"])
        res.check("проба 90-минутного — «vizita nu încape»", _probe(c, p["id"], long_).msg, "wl_fit")
        res.check("проба пациента с записью в то же время — «are altă programare»", _probe(c, p["id"], dup).msg, "wl_dup")
        res.check("проба чужой записи без галочки — «programarea s-a schimbat»", _probe(c, p["id"], x).msg, "wl_gone")
        # Б9: запись желающего изменилась — он не кандидат, перенос отказывает; его
        # освободившееся время — новое место для остальных
        _status(c, late, "cancelled")
        res.check("отменённый желающий ушёл из строки", [q["name"] for q in _wl(c)["places"][0]["people"]],
                  ["Primul Cerut"])
        res.check("отмена желающего — его время стало местом для остальных",
                  [(q["when"], [x["name"] for x in q["people"]]) for q in _wl(c)["places"][1:]],
                  [("duminică 06.12, 12:00", ["Lung Nouazeci", "Are Alta"])])
        res.check("перенос отменённого — «programarea s-a schimbat»", _move(c, p["id"], late).msg, "wl_gone")
        # Б7: проба прошла, место заняли руками до второго нажатия
        res.check("проба — свободно", _probe(c, p["id"], early).msg, "wl_ok")
        _book(c, _d(2), "14:00", "Ocupat Manual", "069310007", doctor="d2", dur=30)
        r = _move(c, p["id"], early)
        res.check("Б7: второе нажатие после чужой записи — «locul a fost ocupat», запись прежняя",
                  (r.status, r.msg, _start(c, _d(5), early)), (409, "wl_taken", "10:00"))
        # Б6: строка места ушла сама, исход на экране — «ocupat manual»
        res.check("Б6: место заняли — строки нет", [q["id"] for q in _wl(c)["places"]].count(p["id"]), 0)
        res.check("Б6: экран — «ocupat manual»",
                  next(x["outcome"] for x in _places(c)["rows"] if x["id"] == p["id"]), "ocupat manual")
        # В19: место в полосе Control не предлагается; у врача с двумя кабинетами — перенос держит кабинет
        c.post_json("/api/doctors/d2/parallel", {"on": True})
        ctl = _book(c, _d(3), "11:00", "In Control", "069310008", room="~control", dur=30)
        before = len(_rows(s, "SELECT id FROM slot_offers"))
        _status(c, ctl, "cancelled")
        res.check("В19: отмена в полосе Control — места нет", len(_rows(s, "SELECT id FROM slot_offers")), before)
        ctl2 = _book(c, _d(4), "09:00", "Doritor Control", "069310009", room="~control", dur=30, earlier=True)
        y = _book(c, _d(3), "09:00", "Elibereaza Iar", "069310010", dur=30)
        _status(c, y, "cancelled")
        fri = next(q for q in _wl(c)["places"] if q["when"] == "vineri 04.12, 09:00")
        res.check("В19: запись из полосы Control — не кандидат (остальные — по очереди просьбы)",
                  [q["name"] for q in fri["people"]], ["Lung Nouazeci", "Are Alta", "Primul Cerut"])
        res.check("проба записи из Control — отказ", _probe(c, fri["id"], ctl2).msg, "wl_gone")


def _pid(c: Client, phone: str) -> int:
    return _j(c.get(f"/api/patients?q={phone}"))["data"]["rows"][0]["id"]


def suite_order_lab(res: Result) -> None:
    """Порядок лечения и лаборатория: место не предлагается раньше другого визита того же пациента
    (любого врача) — одно правило на список, пробу и перенос. Неполученная работа лаборатории
    кандидата не снимает: строка с флагом `lab` (стойка звонит, «Mută» можно)."""
    with Clock(T0), Server() as s:
        c = Client(s.url).login()
        # Doi Vizite: первый визит четверг 10:00 у d3, второй (с галочкой) — понедельник у d2
        _book(c, _d(2), "10:00", "Doi Vizite", "069370001", doctor="d3")
        second = _book(c, _d(6), "10:00", "Doi Vizite", "069370001", earlier=True)
        lab = _book(c, _d(6), "12:00", "Cu Lucrare", "069370002", earlier=True)
        plain = _book(c, _d(7), "09:00", "Fara Piedici", "069370003", earlier=True)
        lid = _j(c.post_json("/api/settings/lab/item", {"name": "Lab Test"}))["data"]["id"]
        r = c.post_json("/api/lab/order", {"pid": _pid(c, "069370002"), "lab_id": lid, "doctor_id": "d2",
                                           "appointment_id": lab,
                                           "items": [{"work": "Coroană", "teeth": [26]}]})
        res.check("заказ в лабораторию к записи заведён", r.msg, "ok_lab_new")
        order = _j(r)["data"]["id"]
        x = _book(c, _d(1), "14:00", "Elibereaza Miercuri", "069370004", dur=60)
        _status(c, x, "cancelled")
        p = _wl(c)["places"][0]

        def labs() -> dict:
            return {q["name"]: q["lab"] for q in _wl(c)["places"][0]["people"]}
        res.check("среда 14:00: в строке нет того, у кого визит раньше; неполученная работа — флаг lab",
                  labs(), {"Cu Lucrare": True, "Fara Piedici": False})
        res.check("проба второго визита при первом между — «are altă vizită înainte»",
                  (_probe(c, p["id"], second).status, _probe(c, p["id"], second).msg), (409, "wl_before"))
        res.check("проба записи с неполученной работой проходит — решает стойка звонком",
                  _probe(c, p["id"], lab).msg, "wl_ok")
        c.post_json(f"/api/lab/order/{order}/step", {"to": "gata"})
        res.check("работа готова в лаборатории, но не получена — флаг стоит", labs()["Cu Lucrare"], True)
        c.post_json(f"/api/lab/order/{order}/step", {"to": "primit"})
        res.check("работа получена — флаг снят", labs()["Cu Lucrare"], False)
        # место ПОСЛЕ первого визита: порядок лечения не ломается — кандидат
        y = _book(c, _d(3), "10:00", "Elibereaza Vineri", "069370005", dur=60)
        _status(c, y, "cancelled")
        fri = next(q for q in _wl(c)["places"] if q["when"] == "vineri 04.12, 10:00")
        res.check("место после первого визита — второй визит кандидат",
                  [q["name"] for q in fri["people"]][:1], ["Doi Vizite"])
        first = appt_id(c, _d(2), "Doi Vizite")
        _status(c, first, "cancelled")
        res.check("первый визит отменён — проба на среду проходит",
                  _probe(c, p["id"], second).msg, "wl_ok")
        r = c.post_json("/api/lab/order", {"pid": _pid(c, "069370003"), "lab_id": lid, "doctor_id": "d2",
                                           "appointment_id": plain, "items": [{"work": "Punte", "teeth": [36]}]})
        res.check("новый заказ к записи — флаг lab, проба проходит",
                  (labs()["Fara Piedici"], _probe(c, p["id"], plain).msg), (True, "wl_ok"))
        res.check("заказ отменён — флаг снят",
                  (c.post_json(f"/api/lab/order/{_j(r)['data']['id']}/cancel", {"why": "Pacientul a renunțat"}).msg,
                   labs()["Fara Piedici"]), ("ok_lab_cancel", False))
        r = _move(c, p["id"], lab)
        res.check("«Mută» записи, к которой работа была, — переносит", r.msg, "ok_wl_move")


def suite_time(res: Result) -> None:
    """Случаи В13, В15 и «место в прошлом»: время места решает, есть ли строка."""
    with Clock(T0) as clock, Server() as s:
        c = Client(s.url).login()
        _book(c, _d(4), "10:00", "Vrea Azi", "069320001", earlier=True)
        past = _book(c, _d(0), "09:00", "Trecut Deja", "069320002")
        _status(c, past, "cancelled")
        res.check("отмена визита, чьё время прошло, — места нет", _rows(s, "SELECT COUNT(*) FROM slot_offers")[0][0], 0)
        soon = _book(c, _d(0), "12:00", "Peste Doua Ore", "069320003")
        _status(c, soon, "cancelled")
        res.check("В13: место сегодня через 2 часа — строка есть (звонить)",
                  [p["when"] for p in _wl(c)["places"]], ["marți 01.12, 12:00"])
        w0 = _wl(c)
        clock.set(T0.replace(hour=11, minute=30))
        res.check("время идёт, место ещё впереди — раздел тот же", _wl(c), w0)
        clock.set(T0.replace(hour=12, minute=5))
        res.check("время места прошло — строка ушла сама", _wl(c)["places"], [])
        res.check("экран: «a trecut»", [x["outcome"] for x in _places(c)["rows"]], ["a trecut"])
        # В15: вечером, после закрытия клиники, место записывается и стоит утром
        clock.set(T0.replace(hour=22, minute=30))
        ev = _book(c, _d(1), "09:00", "Seara Anulat", "069320004")
        _status(c, ev, "cancelled")
        res.check("В15: отмена вечером — место на утро есть",
                  [p["when"] for p in _wl(c)["places"]], ["miercuri 02.12, 09:00"])
        # прошлое место закрывает следующая запись мест; через 90 дней строки уходят
        clock.set(T0 + timedelta(days=100))
        _book(c, (date(2026, 12, 1) + timedelta(days=104)).isoformat(), "10:00", "Dupa Trei Luni",
              "069320005", earlier=True)
        z = _book(c, (date(2026, 12, 1) + timedelta(days=101)).isoformat(), "10:00", "Elibereaza Nou",
                  "069320006")
        _status(c, z, "cancelled")
        res.check("хранение 90 дней: старые места ушли, новое есть",
                  [r[0] for r in _rows(s, "SELECT state FROM slot_offers ORDER BY id")], ["open"])


def suite_privacy(res: Result) -> None:
    """Ж35 и закон 195: приглашения — в выгрузке пациента и уходят при стирании, место остаётся."""
    with Clock(T0), Server() as s:
        c = Client(s.url).login()
        a = _book(c, _d(6), "10:00", "Sters Curand", "069330001", earlier=True)
        x = _book(c, _d(2), "14:00", "Elibereaza", "069330002")
        _status(c, x, "cancelled")
        oid = _wl(c)["places"][0]["id"]
        _move(c, oid, a)
        pid = _j(c.get("/api/patients?q=069330001"))["data"]["rows"][0]["id"]
        z = zipfile.ZipFile(io.BytesIO(c.get(f"/admin/patient/{pid}/export").raw))
        exp = json.loads(z.read("date-pacient.json").decode("utf-8"))
        res.ok("читаемая фиша называет перенос", "Mutări pe locuri eliberate (1)"
               in z.read("fisa-pacient.html").decode("utf-8"), "в HTML-копии нет раздела")
        res.check("выгрузка 195: перенос на место у пациента",
                  [(m["state"], m["moved_by"]) for m in exp.get("locuri_eliberate", [])], [("won", "Director")])
        r = c.post_json(f"/api/patients/{pid}/erase", {"confirm": "STERG"})
        res.ok("стирание прошло", r.status == 200, f"{r.status} {r.body[:200]}")
        res.check("приглашений пациента нет, место осталось заполненным",
                  (_rows(s, f"SELECT COUNT(*) FROM slot_invites WHERE patient_id = {pid}")[0][0],
                   _rows(s, "SELECT state FROM slot_offers")), (0, [("filled",)]))


# поля SMS о месте легли строками SQLITE_EXTRA_COLS поверх прежних таблиц мест
_SMS_COLS = {"slot_offers": ("wave", "wave_at", "send_at", "hold"),
             "slot_invites": ("wave", "code", "seq", "pressed_at")}


def suite_migrate(res: Result) -> None:
    """Таблицы и колонки без шага схемы: повторный старт на той же базе — без ошибки; база
    без полей SMS о месте получает их сама."""
    with Server(keep_dir=True) as s1:
        Client(s1.url).login()
    try:
        con = sqlite3.connect(s1.dir / "dental.db")
        try:
            for table, cols in _SMS_COLS.items():
                for col in cols:
                    con.execute(f"ALTER TABLE {table} DROP COLUMN {col}")
            con.commit()
        finally:
            con.close()
        with Server(dir_=s1.dir) as s2:
            c = Client(s2.url).login()
            res.check("второй старт на той же базе — журнал открывается", c.get("/api/schedule/live").status, 200)
            cols = {r[1] for r in _rows(s2, "PRAGMA table_info(appointments)")}
            res.ok("колонки галочки на месте", {"earlier_at", "earlier_by", "earlier_gone"} <= cols, f"{cols}")
            res.check("таблицы мест на месте", sorted(r[0] for r in _rows(
                s2, "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'slot_%'")),
                ["slot_invites", "slot_offers"])
            res.check("версия схемы не тронута", _rows(s2, "SELECT value FROM schema_meta WHERE key='version'"),
                      [(str(appdb.SCHEMA_VERSION),)])
            for table, need in _SMS_COLS.items():
                have = {r[1] for r in _rows(s2, f"PRAGMA table_info({table})")}
                res.ok(f"{table}: поля SMS о месте добавлены прежней базе", set(need) <= have, f"{have}")
        with Server(dir_=s1.dir) as s3:
            res.check("третий старт — поля уже есть, старт без ошибки",
                      Client(s3.url).login().get("/api/schedule/live").status, 200)
    finally:
        s1.drop()


def _login(url: str, pin: str) -> Client:
    c = Client(url)
    c.post("/admin/login", password=pin, next="/admin")
    return c


def suite_rights(res: Result) -> None:
    """Ж34 и права под PIN трёх ролей: директор и регистратура — всё, врач — только свои места."""
    with Clock(T0), Server(env=NO_KEY) as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        for body in ({"uid": "d2", "name": "Dr. Activ Doi", "role": "medic", "doctor_id": "d2", "pin": "2222"},
                     {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "4444"}):
            boss.post_json("/api/settings/users", body)
        a2 = _book(boss, _d(6), "10:00", "Doritor Doi", "069340001", earlier=True)
        a3 = _book(boss, _d(6), "10:00", "Doritor Trei", "069340002", doctor="d3", earlier=True)
        x2 = _book(boss, _d(2), "14:00", "Liber Doi", "069340003")
        x3 = _book(boss, _d(2), "14:00", "Liber Trei", "069340004", doctor="d3")
        _status(boss, x2, "cancelled")
        _status(boss, x3, "cancelled")
        med, rec = _login(s.url, "2222"), _login(s.url, "4444")
        by_doc = {p["doctor_id"]: p["id"] for p in _wl(boss)["places"]}
        res.check("директор видит оба места", sorted(by_doc), ["d2", "d3"])
        res.check("регистратура видит оба места", sorted(p["doctor_id"] for p in _wl(rec)["places"]), ["d2", "d3"])
        wm = _wl(med)
        res.check("врач видит только своё место и своих желающих",
                  ([p["doctor_id"] for p in wm["places"]], wm["n_wait"]), (["d2"], 1))
        res.check("«Trimite acum» — директору и регистратуре, врачу нет",
                  (_wl(boss)["send"], _wl(rec)["send"], wm["send"]), (True, True, False))
        res.check("врач: «Trimite acum» своего места — 403",
                  med.post_json(f"/api/schedule/places/{by_doc['d2']}/send", {}).status, 403)
        h = med.get("/api/schedule/live?screen=panel").header("X-DP-Hash")
        res.check("у врача второй опрос — 204", med.get("/api/schedule/live?screen=panel",
                                                        {"X-DP-Hash": h}).status, 204)
        res.check("врач: «Mută» на чужом месте — 403",
                  _probe(med, by_doc["d3"], a3).status, 403)
        res.check("врач: крестик чужого места — 403",
                  med.post_json(f"/api/schedule/places/{by_doc['d3']}/drop", {}).status, 403)
        res.check("врач: галочка чужой записи — 403", _earlier(med, a3, False).status, 403)
        res.check("врач: экран — только свои места", [x["doctor_id"] for x in _places(med)["rows"]], ["d2"])
        res.check("врач: отбор чужого врача — 403", med.get("/api/schedule/places?doctor=d3").status, 403)
        r = _move(med, by_doc["d2"], a2)
        res.check("врач переносит своего пациента на своё место", r.msg, "ok_wl_move")
        res.check("регистратура видит перенос врача в «Mutări azi»",
                  [(m["name"], m["by"]) for m in _wl(rec)["moved"]], [("Doritor Doi", "Dr. Activ Doi")])
        r = _move(rec, by_doc["d3"], a3)
        res.check("регистратура переносит у любого врача", r.msg, "ok_wl_move")
        res.check("без входа — 401", Client(s.url).get("/api/schedule/places").status, 401)
        res.check("экран «Locuri eliberate» открывается всем трём",
                  [cl.get("/admin/locuri").status for cl in (boss, rec, med)], [200, 200, 200])



def suite_sms_night(res: Result) -> None:
    """Часы клиники и «Trimite acum»: открыто и идёт пауза — причина пустая, кнопка шлёт волну сразу;
    клиника закрыта — «quiet» с днём и часом открытия, нажатие ничего не шлёт, волна уходит утром."""
    stand = OfferStand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_offer_night_"))
    env = {**ts.KEY_ENV, **ts.TICK, "DENTART_PLINK_TICK_S": "600", "DENTART_OFFER_TICK_S": "0.3"}
    try:
        _offer_clinic(d)
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {"sms_link": 400})
        with Clock(T0.replace(hour=20, minute=55)) as clock, Server(dir_=d, env=env) as s:
            c = Client(s.url).login()
            for i, (doc, day) in enumerate((("d2", 6), ("d2", 7), ("d3", 6), ("d3", 7))):
                _book(c, _d(day), "10:00", f"Seara {i}", f"06935000{i}", doctor=doc, earlier=True)
            _status(c, _book(c, _d(2), "14:00", "Seara Loc", "069350008"), "cancelled")
            eve = "joi 03.12, 14:00"
            res.ok("20:55, пауза кончится после закрытия: час первой SMS решил таймер",
                   ts._wait(lambda: _sms_of(c, eve)[0].get("send_at")), repr(_wl(c)))
            place = _sms_of(c, eve)[0]
            res.check("клиника ещё открыта — причина пустая (кнопка есть), SMS — завтра в 08:00",
                      (place["hold"], place["send_day"], place["send_hm"]), ("", "2026-12-02", "08:00"))
            oid = next(q["id"] for q in _wl(c)["places"] if q["when"] == eve)
            res.check("«Trimite acum» до закрытия", c.post_json(f"/api/schedule/places/{oid}/send", {}).msg,
                      "ok_wl_send")
            res.ok("до закрытия волна уходит сразу", ts._wait(lambda: len(_offer_sends(stand, oid)) >= 2),
                   repr(stand.sends))

            clock.set(T0.replace(hour=22, minute=30))
            _status(c, _book(c, _d(3), "14:00", "Noapte Loc", "069350009", doctor="d3"), "cancelled")
            night = "vineri 04.12, 14:00"
            res.ok("22:30: место есть, час первой SMS решил таймер",
                   ts._wait(lambda: _sms_of(c, night)[0].get("send_at")), repr(_wl(c)))
            place = _sms_of(c, night)[0]
            res.check("клиника закрыта — «quiet»: день и час открытия, без «Trimite acum»",
                      (place["hold"], place["send_day"], place["send_hm"]), ("quiet", "2026-12-02", "08:00"))
            oid2 = next(q["id"] for q in _wl(c)["places"] if q["when"] == night)
            c.post_json(f"/api/schedule/places/{oid2}/send", {})
            time.sleep(1.0)
            res.ok("нажатие ночью ничего не шлёт и «quiet» не снимает",
                   not _offer_sends(stand, oid2) and _sms_of(c, night)[0]["hold"] == "quiet",
                   repr((_offer_sends(stand, oid2), _sms_of(c, night)[0])))
            clock.set(datetime(2026, 12, 2, 8, 1, tzinfo=TZ))
            res.ok("с открытием волна уходит сама", ts._wait(lambda: len(_offer_sends(stand, oid2)) >= 2),
                   repr(stand.sends))
    finally:
        stand.close()
        _rmtree_settled(d)


_BELL_CODE = """
import asyncio, json, sys
from datetime import datetime
sys.path.insert(0, %r)
from app import db
from app.core import waitlist


async def main():
    await db.init()
    rows = await db.notice_places(datetime.fromisoformat(%r))
    words = [list(waitlist.place_words(r)) + [waitlist.place_open(r)] for r in rows]
    print(json.dumps({"rows": [{**r, "at": r["at"].isoformat(), "starts_at": r["starts_at"].isoformat()}
                               for r in rows], "words": words}))
    await db.close()

asyncio.run(main())
"""


def _bell(s: Server, clock: Clock, since: datetime, words: bool = False):
    """`db.notice_places` в своём процессе на базе сервера — так её зовёт колокольчик."""
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{s.dir / 'dental.db'}", "CLINIC_CONFIG": str(s.clinic),
           **clock.env()}
    p = subprocess.run([str(PYTHON), "-c", _BELL_CODE % (str(BOT), since.isoformat())], cwd=str(BOT),
                       text=True, capture_output=True, env=env, encoding="utf-8")
    if p.returncode:
        raise AssertionError(p.stderr[-400:])
    got = json.loads(p.stdout.strip().splitlines()[-1])
    return got["words"] if words else got["rows"]


def suite_bell(res: Result) -> None:
    """Функция колокольчика: открытые места с желающими после `since`, новые сверху; `at` — записанное
    время освобождения; место без желающих не попадает, закрытое уходит."""
    with Clock(T0) as clock, Server() as s:
        c = Client(s.url).login()
        _book(c, _d(8), "10:00", "Vrea Clopotel", "069350001", earlier=True)
        _book(c, _d(8), "11:00", "Vrea Si El", "069350002", earlier=True)
        x = _book(c, _d(2), "14:00", "Primul Loc", "069350003", dur=45)
        y = _book(c, _d(3), "09:00", "Al Doilea Loc", "069350004")
        z = _book(c, _d(3), "09:00", "Fara Doritori", "069350005", doctor="d4")
        res.check("мест нет — повода нет", _bell(s, clock, T0 - timedelta(days=1)), [])
        _status(c, x, "cancelled")
        clock.set(T0 + timedelta(minutes=7))
        _status(c, y, "cancelled")
        _status(c, z, "cancelled")
        rows = _bell(s, clock, T0 - timedelta(days=1))
        res.check("два места с желающими, новые сверху, начало в UTC; место без желающих не попало",
                  [(r["doctor_id"], r["starts_at"][:16], r["minutes"], r["n"]) for r in rows],
                  [("d2", "2026-12-04T07:00", 30, 2), ("d2", "2026-12-03T12:00", 45, 2)])
        res.ok("поля повода: id места, at, врач", all({"id", "at", "doctor_id", "doctor"} <= set(r) for r in rows),
               f"{rows}")
        stored = dict(_rows(s, "SELECT id, created_at FROM slot_offers"))
        res.check("`at` — записанное время освобождения, а не «сейчас»",
                  [datetime.fromisoformat(r["at"]) for r in rows],
                  [datetime.fromisoformat(stored[r["id"]]) for r in rows])
        clock.set(T0 + timedelta(minutes=30))
        res.check("повтор позже — тот же ответ (неподвижен)", _bell(s, clock, T0 - timedelta(days=1)), rows)
        res.check("`since` отсекает старое", [r["id"] for r in _bell(s, clock, T0 + timedelta(minutes=3))],
                  [rows[0]["id"]])
        c.post_json(f"/api/schedule/places/{rows[0]['id']}/drop", {})
        res.check("закрытое место уходит", [r["id"] for r in _bell(s, clock, T0 - timedelta(days=1))], [rows[1]["id"]])
        res.check("слова и путь повода", _bell(s, clock, T0 - timedelta(days=1), words=True),
                  [["A apărut un loc liber joi 03.12, 14:00", "2 pacienți vor mai devreme · Dr. Activ Doi, 45 min.",
                    "/admin#locuri-eliberate"]])


def suite_bell_place(res: Result) -> None:
    """Повод «A apărut un loc liber» в колокольчике: директору и регистратуре — места всех врачей, врачу —
    только свои; у часов повода нет; путь раскрывает раздел мест главной; закрытое место уходит."""
    from test_notices_api import SHELL, TOKEN, _bell, _kinds
    from app.core import notices
    with Clock(T0), Server(env={**NO_KEY, **SHELL}) as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        for body in ({"uid": "d2", "name": "Dr. Activ Doi", "role": "medic", "doctor_id": "d2", "pin": "2222"},
                     {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "4444"}):
            boss.post_json("/api/settings/users", body)
        _book(boss, _d(8), "10:00", "Clopot Doi", "069360001", earlier=True)
        _book(boss, _d(8), "10:00", "Clopot Trei", "069360002", doctor="d3", earlier=True)
        x2 = _book(boss, _d(2), "14:00", "Loc Doi", "069360003", dur=45)
        x3 = _book(boss, _d(3), "09:00", "Loc Trei", "069360004", doctor="d3")
        _status(boss, x2, "cancelled")
        _status(boss, x3, "cancelled")
        med, ana = _login(s.url, "2222"), _login(s.url, "4444")
        places = lambda d: [x for x in (d or {}).get("items", []) if x["id"].startswith("place:")]  # noqa: E731
        b = places(_bell(boss)[1])
        res.check("директор: два места в колокольчике", len(b), 2)
        p2 = next((x for x in b if "Dr. Activ Doi" in x["text"]), {})
        res.ok("строка места: день и час, сколько хотят, врач, путь к разделу, «Deschide locurile»",
               p2.get("title") == "A apărut un loc liber joi 03.12, 14:00"
               and p2.get("text") == "1 pacient vrea mai devreme · Dr. Activ Doi, 45 min."
               and p2.get("open") == "/admin#locuri-eliberate" and p2.get("act") == "Deschide locurile"
               and p2.get("kind") == "event", repr(p2))
        stored = {str(r[0]): r[1] for r in _rows(s, "SELECT id, created_at FROM slot_offers")}
        oid = (p2.get("id", "") + "::").split(":")[1]
        res.check("время повода — когда место освободилось (записанное)",
                  p2.get("at"), datetime.fromisoformat(stored.get(oid, "1970-01-01T00:00:00+00:00"))
                  .astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        res.check("регистратура: места всех врачей", len(places(_bell(ana)[1])), 2)
        m = places(_bell(med)[1])
        res.check("врач: только своё место", [("Dr. Activ Doi" in x["text"]) for x in m], [True])
        tray = json.loads(Client(s.url).get("/shell/notices", {notices.HEADER: TOKEN}).body)
        res.check("у часов повода о месте нет", [i["id"] for i in tray["items"] if "place" in i["id"]], [])
        boss.post_json(f"/api/schedule/places/{oid}/drop", {})
        res.check("закрытое место ушло из колокольчика", [x["id"] for x in places(_bell(boss)[1])].count(p2.get("id")), 0)
        res.ok("виды поводов директора", "place" in _kinds(_bell(boss)[1]), repr(_kinds(_bell(boss)[1])))


# ---------- SMS о месте (Premium): волны, ответы, автоперенос — стенд облака ----------


class OfferStand(tp.LinkStand):
    """Стенд SMS и ссылок с видом `offer`: `flags` — поле `offer` забора (None — старое облако,
    поля нет); `link_mode = "stop"` — стоп-кран `link_stop` на выдаче кодов; `results` — итоги
    `/v1/link/result` по порядку; `result_mode = "down"` — итог не доходит."""

    def __init__(self):
        super().__init__()
        self.flags: dict | None = {"sms": True, "auto": True}
        self.results: list[dict] = []
        self.result_mode = "ok"
        stand = self
        base_h = self.srv.RequestHandlerClass

        class H(base_h):
            def _reply(self, status, data):
                if isinstance(data, dict) and "seq" in data and "items" in data and stand.flags is not None:
                    data = {**data, "offer": stand.flags}
                super()._reply(status, data)

            def do_POST(self):
                if self.path == "/v1/link/result" or (self.path == "/v1/link/new" and stand.link_mode == "stop"):
                    raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                    body = json.loads(raw.decode("utf-8"))
                    if self.path == "/v1/link/result" and stand.result_mode == "down":
                        self._reply(503, None)
                    elif self.path == "/v1/link/result":
                        stand.results.extend(body.get("items") or [])
                        self._reply(200, {"ok": True, "done": len(body.get("items") or [])})
                    else:
                        stand.issued.append(body)
                        self._reply(423, {"ok": False, "code": "link_stop", "text": "Oprite temporar"})
                    return
                super().do_POST()

        self.srv.RequestHandlerClass = H


OFFER_SMS = {"day_before": {"on": False, "hour": 10, "variant": "standard"},
             "same_day": {"on": False, "hours": 2, "variant": "standard"},
             "link": {"offer": True, "offer_auto": True, "offer_chain": 0, "offer_daily": 4,
                      "offer_ack": {"ed": 1, "by": "Director", "at": "2026-11-30T08:00:00Z"}}}


def _offer_clinic(d: pathlib.Path) -> None:
    cfg = json.loads((FIXTURES / "clinic_test.json").read_text(encoding="utf-8"))
    cfg["sms"] = OFFER_SMS
    (d / "clinic.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")


def _offer_sends(stand: OfferStand, oid: int) -> dict:
    """SMS о месте `oid`: {номер записи: текст} по ключу повтора `offer:<место>:<запись>`."""
    out = {}
    for x in stand.sends:
        idem = x["json"].get("idem", "")
        if x["json"].get("kind") == "offer" and idem.startswith(f"offer:{oid}:"):
            out[int(idem.rsplit(":", 1)[1])] = x["json"]["text"]
    return out


def suite_sms_moved(res: Result) -> None:
    """После «Vreau acest loc» — одна SMS «am mutat», без напоминания следом; отменённой записи её не обещают."""
    stand = OfferStand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_offer3_"))
    env = {**ts.KEY_ENV, **ts.TICK, "DENTART_PLINK_TICK_S": "600", "DENTART_OFFER_TICK_S": "0.3"}
    try:
        cfg = json.loads((FIXTURES / "clinic_test.json").read_text(encoding="utf-8"))
        cfg["sms"] = {**OFFER_SMS, "day_before": {"on": True, "hour": 10, "variant": "standard"},
                      "same_day": {"on": True, "hours": 2, "variant": "standard"}}
        (d / "clinic.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {"sms_link": 400})
        with Clock(T0) as clock, Server(dir_=d, env=env) as s:
            c = Client(s.url).login()
            who = {n: _book(c, _d(7), hh, n, ph, earlier=True) for n, hh, ph in (
                ("Mut Unu", "10:00", "069320001"), ("Mut Doi", "11:00", "069320002"), ("Mut Trei", "12:00", "069320003"))}

            def take(name: str, day: int, hh: str, sent_at: datetime, press_at: datetime) -> int:
                """Место дня `day` освободили в `sent_at`, `name` нажимает «Vreau» в `press_at`."""
                clock.set(sent_at)
                x = _book(c, _d(day), hh, f"Elibereaza {day}", f"06932001{day}")
                _status(c, x, "cancelled")
                oid = ts._wait(lambda: next((q["id"] for q in _wl(c)["places"] if q["date"] == _d(day)), None))
                send = lambda: c.post_json(f"/api/schedule/places/{oid}/send", {})  # noqa: E731
                send()
                aid = who[name]

                def gone() -> bool:
                    # стенд под нагрузкой ответил позже таймаута программы: она повторит через 15 минут, стойка — кнопкой
                    if ts._rows(d, "SELECT hold FROM slot_offers WHERE id = ?", oid)[0]["hold"] == "offline":
                        send()
                    return aid in _offer_sends(stand, oid) and _wave(d, oid) == 1

                res.ok(f"{name}: SMS о месте ушла", ts._wait(gone, 60), repr(_offer_sends(stand, oid)))
                code = ts._rows(d, "SELECT code FROM slot_invites WHERE offer_id = ? AND appt_id = ?", oid, aid)[0]["code"]
                clock.set(press_at)
                stand.answer(code, "want", press_at)
                res.ok(f"{name}: запись на месте", ts._wait(lambda: _time_of(c, _d(day), aid) == hh))
                return aid

            def reminders(aid: int, kind: str) -> list:
                return tp._sent_for(stand, aid, kind)

            def moved_row(name: str) -> tuple:
                m = next((m for m in _wl(c)["moved"] if m["name"] == name), {})
                return m.get("sms"), m.get("sms_text")

            # ---- вторник: место на завтра, обе SMS могли бы уйти сразу ----
            unu = take("Mut Unu", 1, "14:00", T0 + timedelta(minutes=5), T0 + timedelta(minutes=15))
            res.ok("«am mutat» ушла", ts._wait(lambda: len(_moved_sends(stand)) == 1), repr(stand.sends))
            time.sleep(1.5)
            res.check("второй SMS о том же часе следом нет", reminders(unu, "day_before"), [])

            # ---- среда: в день визита — как обычно; у Trei «am mutat» не дошла ----
            clock.set(T0 + timedelta(days=1, hours=2, minutes=1))
            res.ok("в день визита напоминание уходит", ts._wait(lambda: reminders(unu, "same_day")), repr(stand.sends[-2:]))
            wed = T0 + timedelta(days=1, hours=3)
            trei = take("Mut Trei", 2, "15:00", wed, wed + timedelta(minutes=10))
            res.ok("«am mutat» — Trei", ts._wait(lambda: len(_moved_sends(stand)) == 2), repr(stand.sends))
            row = ts._wait(lambda: next(iter(ts._rows(
                d, "SELECT cloud_id FROM sms_log WHERE kind = 'changed' AND text LIKE '%03.12%'")), None))
            stand.states[row["cloud_id"]] = "undelivered"
            clock.set(wed + timedelta(minutes=30))
            res.ok("«am mutat» не дошла — напоминание накануне уходит", ts._wait(lambda: reminders(trei, "day_before")),
                   repr(ts._rows(d, "SELECT kind, state FROM sms_log")))

            # ---- четверг: нажали вечером, «am mutat» ждёт утра, запись отменили ----
            thu = T0 + timedelta(days=2)
            doi = take("Mut Doi", 3, "16:00", thu, thu.replace(hour=21, minute=30))
            res.ok("ночью «am mutat» ждёт часов клиники",
                   ts._wait(lambda: moved_row("Mut Doi") == ("wait", "SMS pleacă în orele clinicii")), repr(moved_row("Mut Doi")))
            res.check("запись отменена", _status(c, doi, "cancelled").status, 200)
            res.check("главная: SMS отменённой записи больше не обещают", moved_row("Mut Doi"), ("", ""))
            clock.set((thu + timedelta(days=1)).replace(hour=9))
            time.sleep(1.0)
            won = {x["moved"]["name"]: x["moved"]["sms"] for x in _places(c, "kind=won")["rows"]}
            res.check("экран «Locuri eliberate» на другой день — тоже", won.get("Mut Doi"), "")
            res.check("и «am mutat» об отменённой не ушла", len(_moved_sends(stand)), 2)
    finally:
        stand.close()
        _rmtree_settled(d)


_ATOMIC_CODE = """
import asyncio, json, sys
from datetime import datetime, timedelta
sys.path.insert(0, %r)
from app import db
from app import engine as eng
from app.modules.schedule import routes, waitlist


async def main():
    await db.init()
    aid, how, ahead = %d, %r, %r
    a = await db.earlier_appt(aid)
    slot = datetime.fromisoformat(%r)
    oid = await db.offer_add("d2", eng.DOCTORS["d2"], None, slot, 30, "cancel")
    inv = await db.invite_add(oid, aid, a["patient_id"], a["starts_at"], db.INVITE_SENT, wave=1, code="AbCdEfGhJk")
    seen, done = [], False

    async def loop():
        now = datetime.fromisoformat(%r)
        while not done:
            for r in await db.sms_candidates(now, now + timedelta(days=9), "changed:"):
                if r["id"] == aid:
                    seen.append([r["starts_at"] == slot, r["moved_id"] is not None])

    task = asyncio.create_task(loop())
    if ahead:
        # стойка перетащила визит на то же место между чтением и замком
        real = routes._move_appt

        async def late(*args, **kw):
            await db.move_appointment(aid, "d2", eng.DOCTORS["d2"], slot)
            return await real(*args, **kw)

        routes._move_appt = late
    code = await waitlist.move(oid, aid, how)
    done = True
    await task
    row = (await db.invites_of(oid))[0]
    print(json.dumps({"code": code, "seen": seen, "n": len(await db.invites_of(oid)), "same": row["id"] == inv,
                      "state": row["state"], "how": row["moved_how"], "from": (row["moved_from"] or slot).isoformat()}))
    await db.close()

asyncio.run(main())
"""


def suite_move_atomic(res: Result) -> None:
    """Перенос на место и отметка «занял место» видны рассылке одним шагом: иначе напоминание и «am mutat» вместе."""
    with Clock(T0) as clock, Server() as s:
        c = Client(s.url).login()
        aid = _book(c, _d(7), "10:00", "Un Pas", "069370001", earlier=True)
        two = _book(c, _d(8), "10:00", "Doi Deodata", "069370003", earlier=True)
        _book(c, _d(2), "09:00", "Alt Pacient", "069370002")
        slot = datetime.combine(T0.date() + timedelta(days=1), T0.timetz()).replace(hour=14, minute=0)
        env = {**os.environ, "DATABASE_URL": f"sqlite:///{s.dir / 'dental.db'}", "CLINIC_CONFIG": str(s.clinic),
               **clock.env()}

        def run(appt: int, at: datetime, ahead: bool) -> dict:
            p = subprocess.run([str(PYTHON), "-c", _ATOMIC_CODE % (str(BOT), appt, "auto", ahead, at.isoformat(),
                                                                   T0.isoformat())], cwd=str(BOT),
                               text=True, capture_output=True, env=env, encoding="utf-8", timeout=60)
            if p.returncode:
                raise AssertionError(p.stderr[-600:])
            return json.loads(p.stdout.strip().splitlines()[-1])

        got = run(aid, slot, False)
        res.check("перенос прошёл, приглашение то же и одно", (got["code"], got["n"], got["same"], got["state"], got["how"]),
                  ("ok_wl_move", 1, True, "won", "auto"))
        res.check("«откуда» — прежний час визита", datetime.fromisoformat(got["from"]).astimezone(TZ).strftime("%H:%M"),
                  "10:00")
        res.ok("якорь: рассылка видела визит и до переноса, и после",
               [False, False] in got["seen"] and [True, True] in got["seen"], repr(got["seen"][:6]))
        res.check("новый час без отметки места рассылка не видела ни разу", got["seen"].count([True, False]), 0)
        got = run(two, slot + timedelta(hours=1), True)
        res.check("стойка успела раньше — «занял место» всё равно записано, и «откуда» прежнее",
                  (got["code"], got["state"], datetime.fromisoformat(got["from"]).astimezone(TZ).date()),
                  ("ok_wl_move", "won", date.fromisoformat(_d(8))))


_NESTED_CODE = """
import asyncio, json, sqlite3, sys
from datetime import datetime
sys.path.insert(0, %r)
from app import db
from app import engine as eng
from app.modules.schedule import routes


class Outer:
    # соединение, у которого транзакцию ведёт вызывающий: подтверждать её двери не вправе
    own_tx = True

    def __init__(self, con):
        self.con = con

    async def commit(self):
        pass

    def __getattr__(self, name):
        return getattr(self.con, name)


async def main():
    await db.init()
    aid, two, slot, busy = %d, %d, datetime.fromisoformat(%r), datetime.fromisoformat(%r)
    a = await db.earlier_appt(aid)
    oid = await db.offer_add("d2", eng.DOCTORS["d2"], None, slot, 30, "cancel")
    await db.set_appt_call(aid, "ok")
    con = db._CONN
    look = sqlite3.connect(%r)

    def row():
        return look.execute("SELECT starts_at, status, (SELECT COUNT(*) FROM appt_calls), (SELECT COUNT(*) FROM slot_invites), "
                            "(SELECT COUNT(*) FROM activity) FROM appointments WHERE id = ?", (aid,)).fetchone()

    before = row()
    await con.execute("BEGIN IMMEDIATE")
    db._CONN = Outer(con)
    won = {"offer": oid, "invite": None, "how": "auto", "by": "x"}
    at = slot.astimezone(eng.TZ)
    codes = [await routes._move_appt(aid, at.date().isoformat(), at.strftime("%%H:%%M"), "d2", won=won)]
    inside, alive = row(), con.in_transaction
    codes.append(await routes._set_status(aid, "cancelled", by="clinica"))
    db._CONN = con
    await con.rollback()
    after = row()

    # место занято на уровне индекса: ни одной строки рядом с отказом
    async def free(*a, **kw):
        return ""

    db.schedule._pick_room = free
    codes.append(await db.move_appointment(two, "d2", eng.DOCTORS["d2"], busy, won=won))
    left = look.execute("SELECT COUNT(*) FROM slot_invites").fetchone()[0]
    print(json.dumps({"codes": codes, "inside": inside == before, "alive": alive, "after": after == before, "left": left}))
    look.close()
    await db.close()

asyncio.run(main())
"""


def suite_move_nested(res: Result) -> None:
    """Перенос и статус внутри чужой транзакции её не подтверждают; отказ базы не оставляет половины записанного."""
    with Clock(T0) as clock, Server() as s:
        c = Client(s.url).login()
        aid = _book(c, _d(7), "10:00", "In Tranzactie", "069370011", earlier=True)
        two = _book(c, _d(8), "10:00", "Loc Ocupat", "069370012")
        _book(c, _d(2), "09:00", "Sta Deja", "069370013")
        slot = datetime.combine(T0.date() + timedelta(days=1), T0.timetz()).replace(hour=14, minute=0)
        busy = datetime.combine(date.fromisoformat(_d(2)), T0.timetz()).replace(hour=9, minute=0)
        env = {**os.environ, "DATABASE_URL": f"sqlite:///{s.dir / 'dental.db'}", "CLINIC_CONFIG": str(s.clinic),
               **clock.env()}
        p = subprocess.run([str(PYTHON), "-c", _NESTED_CODE % (str(BOT), aid, two, slot.isoformat(), busy.isoformat(),
                                                               str(s.dir / "dental.db"))], cwd=str(BOT),
                           text=True, capture_output=True, env=env, encoding="utf-8", timeout=60)
        if p.returncode:
            raise AssertionError(p.stderr[-600:])
        got = json.loads(p.stdout.strip().splitlines()[-1])
        res.check("перенос и отмена прошли, занятый час — отказ", got["codes"], ["ok_move", "", "conflict"])
        res.check("транзакция вызывающего открыта, снаружи её правок не видно", (got["alive"], got["inside"]), (True, True))
        res.check("вызывающий откатил — не осталось ничего", got["after"], True)
        res.check("отказ базы: «занял место» без переноса не записано", got["left"], 0)


def _wave(d: pathlib.Path, oid: int) -> int:
    """Номер волны места в базе: он ложится после последней SMS волны, а облако видит SMS раньше."""
    return ts._rows(d, "SELECT wave FROM slot_offers WHERE id = ?", oid)[0]["wave"]


def _moved_sends(stand: OfferStand) -> list:
    return [(x["json"]["idem"], x["json"]["text"]) for x in stand.sends if x["json"].get("kind") == "changed"]


def _codes(d: pathlib.Path, slot: str) -> dict:
    """Коды места с началом `slot` (UTC, без пояса): {номер записи: строка кода}."""
    return {r["appt_id"]: r for r in ts._rows(d, "SELECT * FROM sms_links WHERE kind = 'offer' AND until_at LIKE ?",
                                              slot + "%")}


def _sms_of(c: Client, when: str) -> tuple[dict, dict]:
    """SMS места `when` в разделе главной: (место, {имя: SMS человека})."""
    p = next((q for q in _wl(c)["places"] if q["when"] == when), None)
    if p is None or "sms" not in p:
        return {}, {}
    return p["sms"], {q["name"]: q["sms"] for q in p["people"]}


def _time_of(c: Client, day: str, aid: int) -> str:
    return next((r["time"] for r in day_model(c, day)["list"] if r["id"] == aid), "")


def suite_sms(res: Result) -> None:
    """SMS о месте (Premium): пауза и первая волна, кому положена, текст и код, ответы, автоперенос с
    итогами и «mutată», «Nu mai doresc oferte» после «ocupat», цепочка по настройке; старое облако —
    «Vreau» стойке и «Mută»; «Trimite acum», стоп-кран с повтором, вторая волна, галочка и крестик."""
    from test_notices_api import _bell as _nbell
    stand = OfferStand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_offer_"))
    # цикл ссылок спит: ответы, итоги и закрытия до сервера доводит таймер мест перед волной
    env = {**ts.KEY_ENV, **ts.TICK, "DENTART_PLINK_TICK_S": "600", "DENTART_OFFER_TICK_S": "0.3",
           "DENTART_SHELL_TOKEN": tp.SHELL_TOKEN}
    try:
        _offer_clinic(d)
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {"sms_link": 400})
        with Clock(T0) as clock, Server(dir_=d, env=env) as s:
            c = Client(s.url).login()
            who = {}
            for name, day, hh, ph in (("Sms Lab", 6, "12:00", "069310008"), ("Sms Unu", 6, "10:00", "069310001"),
                                       ("Sms Doi", 6, "11:00", "069310002"), ("Sms Trei", 7, "09:00", "069310003"),
                                       ("Sms Patru", 7, "10:00", "069310004"), ("Sms Cinci", 8, "09:00", "069310005"),
                                       ("Sms Sase", 8, "10:00", "069310006"), ("Sms Sapte", 8, "11:00", "069310007")):
                who[name] = _book(c, _d(day), hh, name, ph, earlier=True)
            lid = _j(c.post_json("/api/settings/lab/item", {"name": "Lab Sms"}))["data"]["id"]
            r = c.post_json("/api/lab/order", {"pid": _pid(c, "069310008"), "lab_id": lid, "doctor_id": "d2",
                                               "appointment_id": who["Sms Lab"],
                                               "items": [{"work": "Coroană", "teeth": [26]}]})
            res.check("заказ в лабораторию к записи", r.msg, "ok_lab_new")

            # ---- день 1: место, пауза, первая волна ----
            x = _book(c, _d(1), "14:00", "Elibereaza Sms", "069310009")
            _status(c, x, "cancelled")
            wed = "miercuri 02.12, 14:00"
            res.ok("место с SMS-видом в разделе главной: час первой SMS решил таймер",
                   ts._wait(lambda: _sms_of(c, wed)[0].get("send_at")), repr(_wl(c)))
            place, people = _sms_of(c, wed)
            oid = next(q["id"] for q in _wl(c)["places"] if q["when"] == wed)
            res.check("место: SMS ещё не уходили, первая — после паузы 10 минут", (place["wave"], place["send_at"], place["hold"]),
                      (0, "marți 01.12, 10:10", ""))
            res.check("человек: работа лаборатории — «Sunați» с причиной, остальным SMS положена",
                      (people["Sms Lab"]["state"], people["Sms Lab"]["why"], people["Sms Lab"]["why_text"],
                       people["Sms Unu"]["state"]),
                      ("call", "lab", "Lucrarea de laborator pentru această programare nu este primită", "wait"))
            res.check("место в паузе: день и час первой SMS — стойка скажет «la 10:10» сама, SMS ещё нет",
                      (place["send_day"], place["send_hm"], place["sent"], place["asked"]), ("2026-12-01", "10:10", 0, 0))
            time.sleep(1.0)
            res.ok("до конца паузы ни кода, ни SMS", not stand.issued and not stand.sends, repr(stand.issued))
            clock.set(T0.replace(minute=11))
            res.ok("пауза прошла — три SMS", ts._wait(lambda: len(_offer_sends(stand, oid)) >= 3 and _wave(d, oid) == 1),
                   repr(stand.sends))
            new = [q for q in stand.issued if q.get("kind") == "offer"]
            res.ok("коды: один запрос волны, slot = until = начало места, подпись и телефон клиники",
                   len(new) == 1 and new[0]["slot"] == new[0]["until"] == "2026-12-02T12:00:00Z"
                   and new[0]["langs"] == ["ro", "ro", "ro"] and new[0]["label"] == "Clinica Test"
                   and new[0]["phone"] == "+373 60 000 000", repr(new))
            sent = _offer_sends(stand, oid)
            res.check("первая рассылка: трое первых по очереди, кому SMS положена",
                      sorted(sent), sorted([who["Sms Unu"], who["Sms Doi"], who["Sms Trei"]]))
            codes = _codes(d, "2026-12-02T12:00:00")
            t1 = sent.get(who["Sms Unu"], "")
            res.check("текст: день, дата и час места, ссылка последней строкой",
                      t1, "Clinica Test: loc liber mai devreme - maine, 02.12, ora 14:00. Va mutam programarea? "
                          f"Raspundeti:\nhttps://{tp.HOST}/{codes.get(who['Sms Unu'], {}).get('code')}")
            res.check("текст — одна SMS", ts.rule.parts(t1)[2], 1)
            res.check("код: начало — запись пациента (перенос иначе закроет код)",
                      codes[who["Sms Unu"]]["starts_key"], "2026-12-07T08:00:00Z")
            place, people = _sms_of(c, wed)
            res.check("после первой рассылки: трое «sent», четвёртый ждёт",
                      (place["wave"], [people[n]["state"] for n in ("Sms Unu", "Sms Doi", "Sms Trei", "Sms Patru")]),
                      (1, ["sent", "sent", "sent", "wait"]))
            res.check("место после рассылки: часа SMS нет, три ушли, никто не просил",
                      (place["send_at"], place["send_day"], place["sent"], place["asked"]), ("", "", 3, 0))
            res.ok("у человека с SMS — день SMS для подсказки", people["Sms Unu"].get("day", "").startswith("marți 01.12, 10:1"),
                   repr(people["Sms Unu"]))
            res.ok("летопись: SMS о месте с часом места", "SMS trimis (loc liber 02.12 14:00)"
                   in _feed(c, _pid(c, "069310001")), repr(_feed(c, _pid(c, "069310001"))))

            # ---- ответы: «Nu», затем «Vreau» с автопереносом; итог до сервера пока не доходит ----
            stand.answer(codes[who["Sms Doi"]]["code"], "no", T0.replace(minute=12))
            res.ok("«Nu» — строка человека", ts._wait(lambda: _sms_of(c, wed)[1].get("Sms Doi", {}).get("state") == "no"))
            stand.result_mode = "down"
            stand.answer(codes[who["Sms Unu"]]["code"], "want", T0.replace(minute=13))
            res.ok("«Vreau» при автопереносе: запись на месте",
                   ts._wait(lambda: _time_of(c, _d(1), who["Sms Unu"]) == "14:00"))
            # запись сдвигается раньше, чем приглашение становится `won` и ставится отметка: ждём каждое
            res.ok("«Mutări azi»: переносит программа", ts._wait(
                lambda: [(m["name"], m["by"]) for m in _wl(c)["moved"]] == [("Sms Unu", "automat")]), repr(_wl(c)["moved"]))
            calls = lambda: ts._rows(d, "SELECT result, via, actor FROM appt_calls WHERE appointment_id = ?",  # noqa: E731
                                     who["Sms Unu"])
            res.ok("отметка «Confirmat · SMS» от пациента",
                   ts._wait(lambda: calls() == [{"result": "ok", "via": "sms", "actor": "pacient"}]), repr(calls()))
            res.ok("летопись: «cerut de pacient prin SMS»", ts._wait(lambda: "Loc eliberat: cerut de pacient prin SMS "
                   "(02.12 14:00)" in _feed(c, _pid(c, "069310001"))), repr(_feed(c, _pid(c, "069310001"))))
            inv = ts._rows(d, "SELECT id FROM slot_invites WHERE appt_id = ? AND state = 'won'", who["Sms Unu"])
            res.ok("SMS «mutată» победителю", ts._wait(lambda: _moved_sends(stand)), repr(stand.sends))
            res.ok("«Mutări azi»: у переноса — что стало с SMS «mutată»",
                   ts._wait(lambda: [(m["sms"], m["sms_text"]) for m in _wl(c)["moved"]]
                            in ([("sent", "SMS trimis")], [("delivered", "SMS trimis · livrat")])), repr(_wl(c)["moved"]))
            res.check("«Mutări azi»: запись переноса — для «Deschide vizita»", [m["appt"] for m in _wl(c)["moved"]],
                      [who["Sms Unu"]])
            won = [x["moved"] for x in _places(c, "kind=won")["rows"]]
            res.ok("экран «Locuri eliberate»: то же состояние у заполненного места",
                   [(m["name"], m["sms"] in ("sent", "delivered")) for m in won] == [("Sms Unu", True)], repr(won))
            res.check("«mutată»: ключ приглашения, новое начало и телефон клиники", _moved_sends(stand)[:1],
                      [(f"moved:{inv[0]['id'] if inv else 0}",
                        "Clinica Test: am mutat programarea dvs. pe maine, 02.12, ora 14:00. "
                        "Daca nu va convine, sunati: +373 60 000 000")])
            mon = "luni 07.12, 10:00"
            res.ok("прежнее место победителя — цепочка, глубже настройки: SMS нет",
                   ts._wait(lambda: _sms_of(c, mon)[0].get("hold") == "chain"), repr(_sms_of(c, mon)))
            # кто уже получил SMS о месте сегодня, остаётся со своей причиной «today»
            wait = {(q["state"], q["why"], q["why_text"]) for n, q in _sms_of(c, mon)[1].items() if n != "Sms Lab"}
            res.ok("цепочка выключена: ждущим — «Sunați» со словом места",
                   {w[0] for w in wait} == {"call"}
                   and ("call", "chain", "Loc eliberat de o mutare pe un loc — fără SMS pentru astfel de locuri") in wait,
                   repr(wait))

            # ---- «Nu mai doresc oferte», нажатый, пока итог «ocupat» не дошёл до сервера ----
            stand.answer(codes[who["Sms Trei"]]["code"], "no", T0.replace(minute=14))
            stand.answer(codes[who["Sms Trei"]]["code"], "stop", T0.replace(minute=15))
            time.sleep(1.0)
            res.check("живых кодов нет — забора нет, пока итог не принят", _card(c, _d(7), who["Sms Trei"])["earlier"]["on"],
                      True)
            stand.result_mode = "ok"
            res.ok("итоги серверу: победителю moved, прочим taken", ts._wait(lambda: len(stand.results) >= 3))
            res.check("итоги по кодам", {q["code"]: q["state"] for q in stand.results},
                      {codes[who["Sms Unu"]]["code"]: "moved", codes[who["Sms Doi"]]["code"]: "taken",
                       codes[who["Sms Trei"]]["code"]: "taken"})
            res.ok("стоп после «ocupat»: галочка снята словом пациента",
                   ts._wait(lambda: not _card(c, _d(7), who["Sms Trei"])["earlier"]["on"]))
            res.ok("летопись: «Vrea mai devreme: nu — prin SMS»", "Vrea mai devreme: nu — prin SMS"
                   in _feed(c, _pid(c, "069310003")), repr(_feed(c, _pid(c, "069310003"))))
            res.check("код окончательно «stop»", ts._rows(d, "SELECT state FROM sms_links WHERE code = ?",
                                                         codes[who["Sms Trei"]]["code"]), [{"state": "stop"}])

            # ---- день 2: старое облако — «Vreau» стойке; «Trimite acum»; «Mută» после нажатия ----
            clock.set(T0 + timedelta(days=1, hours=-1))
            stand.flags = None
            y = _book(c, _d(2), "15:00", "Elibereaza Joi", "069310010")
            _status(c, y, "cancelled")
            thu = "joi 03.12, 15:00"
            res.ok("место четверга", ts._wait(lambda: _sms_of(c, thu)[0]))
            oid2 = next(q["id"] for q in _wl(c)["places"] if q["when"] == thu)
            r = c.post_json(f"/api/schedule/places/{oid2}/send", {})
            res.check("«Trimite acum»", (r.status, r.msg), (200, "ok_wl_send"))
            res.ok("волна без паузы", ts._wait(lambda: len(_offer_sends(stand, oid2)) >= 3 and _wave(d, oid2) == 1))
            res.check("волна: Doi, Patru, Cinci (Trei отказался от предложений)", sorted(_offer_sends(stand, oid2)),
                      sorted([who["Sms Doi"], who["Sms Patru"], who["Sms Cinci"]]))
            r = c.post_json(f"/api/schedule/places/{oid2}/send", {})
            res.check("«Trimite acum» после волны", (r.status, r.msg), (409, "wl_sent"))
            codes2 = _codes(d, "2026-12-03T13:00:00")
            stand.answer(codes2[who["Sms Patru"]]["code"], "want", T0 + timedelta(days=1, hours=-1, minutes=2))
            res.ok("«Vreau» — строка стойке", ts._wait(lambda: _sms_of(c, thu)[1].get("Sms Patru", {}).get("state")
                                                     == "want"))
            res.check("место: три SMS, один попросил", [_sms_of(c, thu)[0].get(k) for k in ("sent", "asked")], [3, 1])
            clock_ids = [x["id"] for x in ts._j(Client(s.url).get(
                "/shell/notices", {"X-DentPilot-Shell": tp.SHELL_TOKEN})).get("items", [])]
            res.ok("у часов — «Un pacient vrea un loc eliberat», своим началом id",
                   any(i.startswith("loc:") for i in clock_ids), repr(clock_ids))
            wants = lambda: [x for x in _nbell(c)[1]["items"] if x["id"].startswith("want:")]  # noqa: E731
            res.check("колокольчик: «Vreau» ждёт стойку — кто, какое место, путь к разделу",
                      [(x["title"], x["text"], x["open"], x["act"]) for x in wants()],
                      [("Sms Patru vrea locul de joi 03.12, 15:00",
                        "A cerut prin SMS · Dr. Activ Doi, 30 min.",
                        "/admin#locuri-eliberate", "Deschide locurile")])
            time.sleep(1.0)
            res.check("старое облако (нет поля offer) — само не переносит", _time_of(c, _d(7), who["Sms Patru"]),
                      "10:00")
            r = _move(c, oid2, who["Sms Patru"])
            res.check("«Mută» стойки после нажатия", r.msg, "ok_wl_move")
            res.check("после переноса «Vreau» уходит из колокольчика", wants(), [])
            res.check("отметка «Confirmat · SMS» — время нажатия, от пациента",
                      ts._rows(d, "SELECT result, via, actor FROM appt_calls WHERE appointment_id = ?",
                               who["Sms Patru"]), [{"result": "ok", "via": "sms", "actor": "pacient"}])
            res.ok("«mutată» и после «Mută» стойки", ts._wait(lambda: len(_moved_sends(stand)) >= 2), repr(stand.sends))
            res.ok("итоги: Patru moved, Doi и Cinci taken", ts._wait(
                lambda: {q["code"]: q["state"] for q in stand.results}.get(codes2[who["Sms Cinci"]]["code"]) == "taken"
                and {q["code"]: q["state"] for q in stand.results}.get(codes2[who["Sms Patru"]]["code"]) == "moved"))

            # ---- день 3: стоп-кран и повтор, вторая волна, галочка и крестик ----
            day3 = T0 + timedelta(days=2, hours=-1)
            clock.set(day3)
            stand.link_mode = "stop"
            z = _book(c, _d(3), "16:00", "Elibereaza Vineri", "069310011")
            _status(c, z, "cancelled")
            fri = "vineri 04.12, 16:00"
            res.ok("место пятницы", ts._wait(lambda: _sms_of(c, fri)[0]))
            oid3 = next(q["id"] for q in _wl(c)["places"] if q["when"] == fri)
            c.post_json(f"/api/schedule/places/{oid3}/send", {})
            res.ok("стоп-кран: место «stop», SMS нет", ts._wait(lambda: _sms_of(c, fri)[0].get("hold") == "stop")
                   and not _offer_sends(stand, oid3), repr(_sms_of(c, fri)))
            res.check("слово стоп-крана у места", _sms_of(c, fri)[0]["hold_text"],
                      "SMS-urile despre locuri sunt oprite temporar de DentPilot")
            res.check("стоп-кран: SMS не уйдёт, пока его не поднимут, — ждущим «Sunați» со словом места",
                      {(q["state"], q["why"]) for n, q in _sms_of(c, fri)[1].items() if n != "Sms Lab"},
                      {("call", "stop")})
            n = len(stand.issued)
            time.sleep(1.5)
            res.check("стоп-кран не спрашивают каждый тик", len(stand.issued), n)
            stand.link_mode = "ok"
            clock.set(day3 + timedelta(minutes=16))
            res.ok("через 15 минут — повтор, волна ушла",
                   ts._wait(lambda: len(_offer_sends(stand, oid3)) >= 3 and _wave(d, oid3) == 1))
            first = sorted(_offer_sends(stand, oid3))
            res.check("первая рассылка: Doi, Cinci, Sase", first, sorted([who["Sms Doi"], who["Sms Cinci"], who["Sms Sase"]]))
            codes3 = _codes(d, "2026-12-04T14:00:00")
            for n_, name in enumerate(("Sms Doi", "Sms Cinci", "Sms Sase")):
                stand.answer(codes3[who[name]]["code"], "no", day3 + timedelta(minutes=17 + n_))
            res.ok("все сказали «Nu» — вторая волна сразу",
                   ts._wait(lambda: who["Sms Sapte"] in _offer_sends(stand, oid3) and _wave(d, oid3) == 2),
                   repr(_offer_sends(stand, oid3)))
            res.check("место: вторая рассылка", _sms_of(c, fri)[0]["wave"], 2)
            sapte = _codes(d, "2026-12-04T14:00:00")[who["Sms Sapte"]]["code"]
            res.check("галочку сняли руками", _earlier(c, who["Sms Sapte"], False).status, 200)
            res.ok("снятая галочка закрывает код на сервере", ts._wait(lambda: sapte in stand.closed), repr(stand.closed))
            r = c.post_json(f"/api/schedule/places/{oid3}/drop", {})
            res.check("крестик", r.msg, "ok_wl_drop")
            nos = {codes3[who[n]]["code"] for n in ("Sms Doi", "Sms Cinci", "Sms Sase")}
            res.ok("крестик закрывает живые коды места", ts._wait(lambda: nos <= set(stand.closed)), repr(stand.closed))
            w = _book(c, _d(4), "17:00", "Elibereaza Sambata", "069310012")
            _status(c, w, "cancelled")
            sat = "sâmbătă 05.12, 17:00"
            res.ok("новое место в тот же день", ts._wait(lambda: _sms_of(c, sat)[1]), repr(_wl(c)))
            res.check("кому сегодня SMS уже ушла — «Sunați»: одна в день",
                      (_sms_of(c, sat)[1]["Sms Doi"]["state"], _sms_of(c, sat)[1]["Sms Doi"]["why"]), ("call", "today"))
            res.ok("потолок дня (4) исчерпан к часу отправки — «Sunați», часа SMS у места нет",
                   ts._wait(lambda: _sms_of(c, sat)[0].get("hold") == "cap"), repr(_sms_of(c, sat)[0]))
            res.check("слово потолка и пустой час", (_sms_of(c, sat)[0]["hold_text"], _sms_of(c, sat)[0]["send_at"]),
                      ("Limita de 4 SMS despre locuri pe zi este atinsă", ""))
    finally:
        stand.close()
        _rmtree_settled(d)
