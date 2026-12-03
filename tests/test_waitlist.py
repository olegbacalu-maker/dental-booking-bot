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
import sqlite3
import subprocess
import zipfile
from datetime import date, datetime, timedelta, timezone

from harness import BOT, PYTHON, Client, Clock, Result, Server, TZ, add_appt, appt_id, day_model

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
                      [("15",)])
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
