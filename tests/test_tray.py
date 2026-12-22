"""Лоток «De mutat»: состояние визитов полки (`GET /api/schedule/tray`), визит на полке держит свой час, перенос и копия."""
import json
from datetime import timedelta

from harness import Client, Result, Server, add_appt, appt_id, clinic_today, pid_by_phone
import test_stock

NO_KEY = {"ADMIN_KEY": ""}


def _workday(ahead: int) -> str:
    d = clinic_today() + timedelta(days=ahead)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d.isoformat()


def _tray(c: Client, *ids) -> dict:
    r = c.get("/api/schedule/tray?ids=" + ",".join(str(i) for i in ids))
    return json.loads(r.body).get("data") or {}


def _item(c: Client, aid: int) -> dict:
    return next((x for x in _tray(c, aid).get("items", []) if x["id"] == aid), {})


def suite_state(res: Result) -> None:
    """Состояние визитов лотка: поля, порядок, исчезнувшие, закрытые, заметки, права врача."""
    with Server(env=NO_KEY) as s:
        boss, ana, med = test_stock._team(s)
        res.ok("исходники нашлись: маршрут лотка отвечает", ana.get("/api/schedule/tray?ids=").status == 200,
               "нет `GET /api/schedule/tray` — проверять нечего")
        day = _workday(2)
        add_appt(ana, day, "10:15", "Popa Ion", "069100001", doctor="d2")
        add_appt(ana, day, "11:00", "Rusu Ana", "069100002", doctor="d3")
        a2, a3 = appt_id(ana, day, "Popa Ion"), appt_id(ana, day, "Rusu Ana")
        ana.post_json(f"/api/schedule/appointments/{a2}/comment", {"comment": "vrea 02.01.2027"})

        it = _item(ana, a2)
        res.check("визит назван: день, час, минута, длительность, врач, пациент",
                  [it.get(k) for k in ("date", "time", "min", "dk", "name", "movable")],
                  [day, "10:15", 615, "d2", "Popa Ion", True])
        res.ok("длительность и услуга — как у записи", it.get("dur", 0) > 0 and bool(it.get("service"))
               and it.get("service_id") == "consult", str(it))
        res.check("комментарий визита — целиком", it.get("comment"), "vrea 02.01.2027")
        res.check("фиша визита — номером", it.get("pid"), pid_by_phone(ana, "069100001"))

        st = _tray(ana, a3, a2, 999999)
        res.check("несколько номеров: порядок по номеру, исчезнувший — в `gone`",
                  ([x["id"] for x in st["items"]], st["gone"]), (sorted([a2, a3]), [999999]))
        st = _tray(ana, "x", "", a2, a2, "-3")
        res.check("мусор в адресе не роняет, повтор номера не двоит", [x["id"] for x in st["items"]], [a2])
        st = _tray(ana, *range(900000, 900080))
        res.check("номеров не больше потолка", len(st["gone"]), 50)

        res.check("без входа — 401", Client(s.url).get(f"/api/schedule/tray?ids={a2}").status, 401)
        st = _tray(med, a2, a3)
        res.check("врач с правом «только свой журнал»: чужой визит не назван и не объявлен исчезнувшим",
                  ([x["id"] for x in st["items"]], st["gone"]), ([a3], []))

        ana.post_json("/api/schedule/notes", {"date": day, "time": "15:00", "doctor": "d2", "text": "Pauză", "until": 16})
        note = next(int(r["id"]) for r in json.loads(ana.get(f"/api/schedule/day?date={day}").body)["data"]["list"]
                    if r["is_note"])
        res.check("заметка стойки визитом не считается — в `gone`", _tray(ana, note), {"items": [], "gone": [note]})

        ana.post_json(f"/api/schedule/appointments/{a3}/status", {"to": "cancelled", "by": "pacient"})
        it = _item(ana, a3)
        res.check("отменённый визит: назван, но не переносится", (it.get("status"), it.get("movable")),
                  ("cancelled", False))


def suite_hold(res: Result) -> None:
    """Визит на полке держит свой час; положить — перенос на другой день; копия — новая запись той же фише."""
    with Server(env=NO_KEY) as s:
        _boss, ana, _med = test_stock._team(s)
        day, other = _workday(2), _workday(5)
        add_appt(ana, day, "10:00", "Morari Sergiu", "069200001", doctor="d2")
        aid = appt_id(ana, day, "Morari Sergiu")
        pid = pid_by_phone(ana, "069200001")
        ana.post_json(f"/api/schedule/appointments/{aid}/comment", {"comment": "doar după-amiază"})

        res.ok("исходники нашлись: визит на полке виден маршруту", _item(ana, aid).get("date") == day,
               "маршрут лотка не видит визит — остальное проверять не на чем")
        res.check("час визита, лежащего в лотке, занят: вторая запись отказана",
                  add_appt(ana, day, "10:00", "Alt Pacient", "069200002", doctor="d2").msg, "conflict")

        r = ana.post_json(f"/api/schedule/appointments/{aid}/move", {"date": other, "time": "14:30", "doctor": "d3"})
        res.check("положили на другой день к другому врачу — перенос принят", r.msg, "ok_move")
        it = _item(ana, aid)
        res.check("состояние лотка говорит новое место", [it.get(k) for k in ("date", "time", "dk")],
                  [other, "14:30", "d3"])
        res.check("комментарий «когда хочет» переехал с визитом", it.get("comment"), "doar după-amiază")
        res.check("прежний час свободен", add_appt(ana, day, "10:00", "Alt Pacient", "069200002", doctor="d2").msg, "ok")

        r = ana.post_json(f"/api/schedule/appointments/{aid}/move", {"date": other, "time": "14:30", "doctor": "d3"})
        res.ok("тот же перенос второй раз базу не ломает", r.status == 200, f"{r.status} {r.msg}")

        # копия: запись той же фише дверью записи — услуга и длительность оригинала, остальное с нуля
        ana.post_json(f"/api/schedule/desk/call/{aid}", {"result": "ok"})
        r = ana.post_json("/api/schedule/appointments",
                          {"date": day, "time": "12:00", "doctor": "d2", "service": it["service_id"], "name": "",
                           "phone": "", "nophone": False, "birth": "", "pid": pid, "duration": it["dur"]})
        res.check("копия на другой день — удача", r.msg, "ok")
        rows = json.loads(ana.get(f"/api/schedule/day?date={day}").body)["data"]
        cid = next(int(x["id"]) for x in rows["list"] if x["name"] == "Morari Sergiu")
        cp = _item(ana, cid)
        res.check("копия: тот же пациент, услуга и длительность",
                  [cp.get(k) for k in ("pid", "service_id", "dur")], [pid, it["service_id"], it["dur"]])
        res.check("копия: статус с нуля, комментария оригинала нет", (cp.get("status"), cp.get("comment")),
                  ("confirmed", ""))
        res.check("копия: отметки звонка оригинала нет", rows["cards"][str(cid)].get("call") or "", "")
        res.check("оригинал после копии на своём месте", [_item(ana, aid).get(k) for k in ("date", "time")],
                  [other, "14:30"])

        r = ana.post_json(f"/api/schedule/appointments/{aid}/status", {"to": "done"})
        res.ok("завершённый визит лотку больше не годится", _item(ana, aid).get("movable") is False,
               f"{r.status} {r.msg} {_item(ana, aid)}")
        r = ana.post_json(f"/api/schedule/appointments/{aid}/move", {"date": day, "time": "16:00", "doctor": "d2"})
        res.check("и сервер его не переносит", (r.status, r.msg), (409, "mv_closed"))
