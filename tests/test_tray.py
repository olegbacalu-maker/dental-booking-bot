"""Лоток «De mutat»: состояние визитов полки (`GET /api/schedule/tray`), визит на полке держит свой час, перенос и копия."""
import json
import pathlib
import shutil
import sqlite3
import tempfile
from datetime import timedelta

from harness import ROOT, Client, Result, Server, _rmtree_settled, add_appt, appt_id, clinic_today, pid_by_phone
import test_stock

NO_KEY = {"ADMIN_KEY": ""}
FIX = ROOT / "tests" / "fixtures" / "license"
KEY_ENV = {"DENTART_LICENSE_KEYS": str(FIX / "test-key.json")}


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


def _row(day: dict, aid: int) -> dict:
    return next((x for x in day["list"] if int(x["id"]) == aid), {})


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
        res.ok("цвет плитки — переменной темы: в памяти компьютера его нет", str(it.get("bar", "")).startswith("var(--"),
               str(it.get("bar")))
        res.check("запись открыта — слова отказа нет", _tray(ana, a2).get("locked"), "")

        st = _tray(ana, a3, a2, 999999)
        res.check("несколько номеров: порядок по номеру, исчезнувший — в `gone`",
                  ([x["id"] for x in st["items"]], st["gone"]), (sorted([a2, a3]), [999999]))
        st = _tray(ana, "x", "", a2, a2, "-3")
        res.check("мусор в адресе не роняет, повтор номера не двоит", [x["id"] for x in st["items"]], [a2])
        # номера приходят из памяти браузера, то есть из рук: что не номер строки базы — не визит и не ошибка
        for what, junk in (("знак-цифра «²», который не число", "%C2%B2"), ("цифры другой письменности", "%D9%A3"),
                           ("число длиннее целого базы", "9" * 30), ("число за пределом целого базы", str(2 ** 63)),
                           ("число в пять тысяч знаков", "9" * 5000), ("минус и дробь", "-3,1.5,1e3")):
            r = ana.get(f"/api/schedule/tray?ids={junk},{a2}")
            got = json.loads(r.body).get("data") or {} if r.status == 200 else {}
            res.check(f"{what}: отброшено без ошибки, настоящий номер назван",
                      (r.status, [x["id"] for x in got.get("items", [])], got.get("gone")), (200, [a2], []))
        st = _tray(ana, 2 ** 63 - 1, 0)
        res.check("наибольшее целое базы и ноль — номера: таких визитов нет, оба в `gone`",
                  (st.get("items"), st.get("gone")), ([], [2 ** 63 - 1, 0]))
        st = _tray(ana, *range(900000, 900080))
        res.check("номеров не больше потолка", len(st["gone"]), 50)

        res.check("без входа — 401", Client(s.url).get(f"/api/schedule/tray?ids={a2}").status, 401)
        st = _tray(med, a2, a3)
        res.check("врач с правом «только свой журнал»: чужой визит не назван и не объявлен исчезнувшим",
                  ([x["id"] for x in st["items"]], st["gone"]), ([a3], []))
        body = med.get(f"/api/schedule/tray?ids={a2},{a3}").body
        res.ok("и имени чужого пациента в ответе врачу нет: лоток регистратуры на том же компьютере ему не виден",
               "Popa Ion" not in body and "vrea 02.01.2027" not in body and "Rusu Ana" in body, body[:200])
        res.check("регистратура после врача видит оба визита: вход врача её лоток не трогает",
                  [x["id"] for x in _tray(ana, a2, a3)["items"]], sorted([a2, a3]))

        ana.post_json("/api/schedule/notes", {"date": day, "time": "15:00", "doctor": "d2", "text": "Pauză", "until": 16})
        note = next(int(r["id"]) for r in json.loads(ana.get(f"/api/schedule/day?date={day}").body)["data"]["list"]
                    if r["is_note"])
        res.check("заметка стойки визитом не считается — в `gone`", _tray(ana, note), {"items": [], "gone": [note], "locked": ""})

        ana.post_json(f"/api/schedule/appointments/{a3}/status", {"to": "cancelled", "by": "pacient"})
        it = _item(ana, a3)
        res.check("отменённый визит: назван, но не переносится", (it.get("status"), it.get("movable")),
                  ("cancelled", False))


def suite_hold(res: Result) -> None:
    """Визит на полке держит свой час; положить — перенос на другой день; копия — новая запись той же фише."""
    with Server(env=NO_KEY) as s:
        boss, ana, _med = test_stock._team(s)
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
        two = "Alergie la lidocaină\nSună după 17 joi"
        ana.post_json(f"/api/schedule/appointments/{aid}/comment", {"comment": two})
        res.check("комментарий в две строки: перенос строки цел и в базе, и в состоянии лотка",
                  _item(ana, aid).get("comment"), two)
        res.check("прежний час свободен", add_appt(ana, day, "10:00", "Alt Pacient", "069200002", doctor="d2").msg, "ok")

        r = ana.post_json(f"/api/schedule/appointments/{aid}/move", {"date": other, "time": "14:30", "doctor": "d3"})
        res.ok("тот же перенос второй раз базу не ломает", r.status == 200, f"{r.status} {r.msg}")

        # копия: запись той же фише дверью записи — услуга и длительность оригинала, остальное с нуля
        ana.post_json(f"/api/schedule/desk/call/{aid}", {"result": "ok"})
        base = s.dir / "dental.db"
        res.ok("исходники нашлись: картотека прогона на месте", base.is_file(), str(base))
        con = sqlite3.connect(str(base), timeout=5)
        try:
            con.execute("UPDATE appointments SET reminded_day = 1, reminded_2h = 1 WHERE id = ?", (aid,))
            con.commit()
        finally:
            con.close()
        was = json.loads(ana.get(f"/api/schedule/day?date={other}").body)["data"]
        res.ok("у оригинала отметки есть: звонок и напоминание",
               bool(was["cards"][str(aid)].get("call")) and _row(was, aid).get("reminded") is True,
               str((was["cards"][str(aid)].get("call"), _row(was, aid).get("reminded"))))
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
        res.check("копия: отметки напоминания оригинала нет",
                  (_row(rows, cid).get("reminded"), _row(rows, cid).get("reminded_sms")), (False, False))
        con = sqlite3.connect(str(base), timeout=5)
        try:
            flags = con.execute("SELECT reminded_day, reminded_2h, status FROM appointments WHERE id = ?", (cid,)).fetchone()
        finally:
            con.close()
        res.check("копия в базе: флаги напоминаний нулевые, статус — запись", tuple(flags), (0, 0, "confirmed"))

        # копия в прошедший день: обычное предупреждение двери записи; открытый визит прошлого дня лотку годится
        past = _workday(-3)
        r = ana.post_json("/api/schedule/appointments",
                          {"date": past, "time": "11:00", "doctor": "d2", "service": it["service_id"], "name": "",
                           "phone": "", "nophone": False, "birth": "", "pid": pid, "duration": it["dur"]})
        res.check("копия в прошедший день — удача с предупреждением двери", (r.status, r.msg), (200, "ok_past"))
        old = appt_id(ana, past, "Morari Sergiu")
        res.check("открытый визит прошедшего дня лотку годится: его как раз переносят",
                  [_item(ana, old).get(k) for k in ("date", "status", "movable")], [past, "confirmed", True])
        res.check("оригинал после копии на своём месте", [_item(ana, aid).get(k) for k in ("date", "time")],
                  [other, "14:30"])

        r = ana.post_json(f"/api/schedule/appointments/{aid}/status", {"to": "done"})
        res.ok("завершённый визит лотку больше не годится", _item(ana, aid).get("movable") is False,
               f"{r.status} {r.msg} {_item(ana, aid)}")
        r = ana.post_json(f"/api/schedule/appointments/{aid}/move", {"date": day, "time": "16:00", "doctor": "d2"})
        res.check("и сервер его не переносит", (r.status, r.msg), (409, "mv_closed"))

        # копия визита, чью услугу дверь записи не возьмёт: лоток говорит это заранее, экран даёт выбрать другую
        add_appt(ana, day, "15:00", "Vechi Ion", "069200009", doctor="d2")
        add_appt(ana, day, "16:00", "Plan Ana", "069200010", doctor="d2", service="hygiene")
        old, off = appt_id(ana, day, "Vechi Ion"), appt_id(ana, day, "Plan Ana")
        con = sqlite3.connect(str(base), timeout=5)
        try:
            con.execute("UPDATE appointments SET service_id = NULL, service = 'Proteză veche' WHERE id = ?", (old,))
            con.commit()
        finally:
            con.close()
        res.check("услуга первого оригинала в журнале есть: копию ставят как есть", _item(ana, cid).get("svc_ok"), True)
        lg = _item(ana, old)
        res.check("визит без ключа услуги: лоток называет текст и говорит, что услугу копии надо выбрать",
                  (lg.get("service"), lg.get("service_id"), lg.get("svc_ok")), ("Proteză veche", "", False))

        def copy(pid, sid, at):
            return ana.post_json("/api/schedule/appointments",
                                 {"date": other, "time": at, "doctor": "d2", "service": sid, "name": "", "phone": "",
                                  "nophone": False, "birth": "", "pid": pid, "duration": 30})

        res.check("дверь записи без ключа услуги не ставит", copy(pid_by_phone(ana, "069200009"), "", "09:00").msg, "bad")
        res.check("та же копия с выбранной услугой — удача",
                  copy(pid_by_phone(ana, "069200009"), "consult", "09:00").msg, "ok")
        got = _item(ana, appt_id(ana, other, "Vechi Ion"))
        res.check("копия несёт выбранную услугу, а не текст оригинала",
                  (got.get("service_id"), got.get("svc_ok")), ("consult", True))

        rows = json.loads(boss.get("/api/settings/services").body)["data"]["services"]
        r = boss.post_json("/api/settings/services",
                           {"services": [{**x, "where": "plan"} if x["id"] == "hygiene" else x for x in rows]})
        res.ok("исходники нашлись: услугу убрали из журнала", r.msg == "ok_set", f"{r.status} {r.msg} {r.body[:200]}")
        pl = _item(ana, off)
        res.check("услуга ушла из журнала: ключ у визита прежний, но копии её не поставить",
                  (pl.get("service_id"), pl.get("svc_ok")), ("hygiene", False))
        res.check("дверь записи такую услугу не ставит и говорит почему",
                  copy(pid_by_phone(ana, "069200010"), "hygiene", "10:00").msg, "svc_not_agenda")
        res.check("копия с услугой журнала — удача", copy(pid_by_phone(ana, "069200010"), "consult", "10:00").msg, "ok")

        # карточка лежит часами: комментарий, с которого начали правку, мог устареть — дверь с `was` чужого не затирает
        def say(c, aid, text, was=None):
            return c.post_json(f"/api/schedule/appointments/{aid}/comment?screen=panel",
                               {"comment": text} if was is None else {"comment": text, "was": was})

        alien = "NOU: alergie la penicilină"
        res.check("якорь: комментарий пишется прежней дверью", (say(ana, old, "vechi").msg, _item(ana, old)["comment"]),
                  ("ok_comment", "vechi"))
        res.check("с другого входа комментарий заменили", say(boss, old, alien).msg, "ok_comment")
        late = say(ana, old, "vechi + joi", was="vechi")
        res.check("правка от устаревшего текста — отказ своим словом",
                  (late.status, late.msg, json.loads(late.body).get("text")),
                  (409, "comment_stale", "Comentariul a fost schimbat între timp — verificați textul"))
        res.check("чужой текст в базе цел", _item(ana, old)["comment"], alien)
        res.check("правка от свежего текста ложится",
                  (say(ana, old, alien + " + joi", was=alien).msg, _item(ana, old)["comment"]),
                  ("ok_comment", alien + " + joi"))
        res.check("без `was` дверь пишет как раньше — окно визита и фиша",
                  (say(boss, old, "din fișă").msg, _item(ana, old)["comment"]), ("ok_comment", "din fișă"))
        res.check("у визита без комментария `was` пуст — запись ложится",
                  (say(ana, off, "prima", was="").msg, _item(ana, off)["comment"]), ("ok_comment", "prima"))
        res.check("стирают комментарий от свежего текста",
                  (say(ana, off, "", was="prima").msg, _item(ana, off)["comment"]), ("ok_comment", ""))


def suite_readonly(res: Result) -> None:
    """Режим чтения лицензии: состояние лотка открыто и несёт слово отказа, перенос закрыт теми же воротами."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_tray_ro_"))
    try:
        shutil.copy(FIX / "expired.json", d / "license.json")
        with Server(dir_=d, env=KEY_ENV) as s:
            res.ok("исходники нашлись: сервер в режиме чтения", "license: state=readonly" in
                   s._log_path.read_text(encoding="utf-8", errors="replace"))
            c = Client(s.url).login()
            r = c.get("/api/schedule/tray?ids=7")
            data = json.loads(r.body).get("data") or {}
            res.check("состояние лотка в режиме чтения открыто", (r.status, data.get("gone")), (200, [7]))
            res.ok("и несёт слово отказа: в лоток не кладут то, что не поставить",
                   "regim de citire" in (data.get("locked") or ""), repr(data.get("locked")))
            mv = c.post_json("/api/schedule/appointments/7/move", {"date": _workday(2), "time": "10:00", "doctor": "d2"})
            res.check("перенос закрыт воротами лицензии", (mv.status, json.loads(mv.body).get("code")),
                      (423, "license_readonly"))
            res.check("слово лотка — слово этого отказа", data.get("locked"), json.loads(mv.body).get("text"))
    finally:
        _rmtree_settled(d)
