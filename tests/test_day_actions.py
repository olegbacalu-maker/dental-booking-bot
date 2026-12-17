"""Действия дня через JSON: модель несёт всё для диалогов; отказ — кодом, один на все входы, удача — свежим днём."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

from harness import TZ, Client, Clock, Result, Server, add_appt, appt_id, clinic_today, pid_by_phone


def _j(r) -> dict:
    return json.loads(r.body)


def _day(c: Client, date_: str, doctor: str = "") -> dict:
    q = f"?date={date_}" + (f"&doctor={doctor}" if doctor else "")
    return _j(c.get(f"/api/schedule/day{q}"))["data"]


def _day_f(c: Client, date_: str, f: str) -> dict:
    return _j(c.get(f"/api/schedule/day?date={date_}&f={f}"))["data"]


def _items(model: dict) -> list[dict]:
    """Блоки канвы дня — визиты и заметки, которые видны на экране."""
    return [b for col in model["canvas"]["columns"] for b in col["blocks"]]


# ------------------------------------------------------------ модель


def suite_model(res: Result) -> None:
    """Что GET /api/schedule/day отдаёт для формы и диалогов."""
    day = (clinic_today() + timedelta(days=3)).isoformat()
    with Server() as s:
        c = Client(s.url).login()
        c.post_json("/api/schedule/appointments", {"date": day, "time": "09:00",
                                                  "doctor": "d3", "service": "consult",
                                                  "name": "Ion Popa", "phone": "069160160"})
        aid = str(appt_id(c, day, "Ion Popa"))
        long_text = ("Alergie la penicilină; de sunat cu o zi înainte; "
                     "vine cu mama; preferă dimineața")
        c.post_json(f"/api/schedule/appointments/{aid}/comment", {"comment": long_text})

        m = _day(c, day)
        # `day_label` — подпись шапки (строит сервер, как у панели), `canvas` — канва, которой экран
        # рисует день; `remote` — подсказка вместо «Excel» дня у открывшего из сети
        res.check("в модели есть всё, чем живут шапка, канва, окна и список",
                  sorted(set(m) - {"date", "doctors"}),
                  ["actions", "canvas", "cards", "day_label", "day_long", "filter", "form", "groups", "lab",
                   "list", "minical", "note_actions", "note_ends", "notice", "remote"])
        # ТРИ значения: обрезок ячейки носит своё имя рядом с полным — под одним именем диалог,
        # накормленный блоком, записал бы обрезок обратно, и типы не возразили бы (оба `str`)
        blk = next(x for x in _items(m) if x["id"] == int(aid))
        res.check("комментарий: в карточке полный, в блоке ПОЛНЫЙ и обрезок "
                  "рядом — под своим именем",
                  (m["cards"][aid]["comment"], blk["comment"], blk["comment_cut"]),
                  (long_text, long_text, long_text[:60]))
        # и ВСЕ остальные поля — поле в поле: диалог панели питается блоком, диалог дня — карточкой;
        # разойдись сборки — разницу видно, только открыв оба
        shared = ("name", "phone", "service", "time", "age", "status",
                  "doctor", "pid", "rec", "comment")
        card = m["cards"][aid]
        res.check("карточка и блок описывают ОДНУ запись, поле в поле",
                  {k: blk.get(k) for k in shared},
                  {k: card.get(k) for k in shared})

        res.check("часы формы — у каждого врача формы, от открытия до последнего часа",
                  {dk: (t[0], t[-1]) for dk, t in m["form"]["times"].items()},
                  {dk: ("07:00", "20:00") for dk in ("d2", "d3", "d4")})
        res.check("минуту выбирает окно: шаг сетки стартов едет в форме",
                  m["form"]["step"], 5)
        res.check("концы блокировки — открытые часы плюс один",
                  m["note_ends"], list(range(8, 22)))
        res.check("услуги — все из clinic.json, в его порядке",
                  [x["id"] for x in m["form"]["services"]],
                  ["consult", "pain", "hygiene", "orphan", "long"])
        res.check("КНОПКИ — матрица по состояниям, весь конвейер",
                  {st: sorted(x["to"] for x in acts) for st, acts in m["actions"].items()},
                  {"confirmed": ["arrived", "cancelled", "done", "noshow", "waiting"],
                   "waiting": ["arrived", "cancelled", "done"],
                   "arrived": ["cancelled", "done"],
                   "done": ["confirmed"], "noshow": ["confirmed"], "cancelled": ["confirmed"]})
        # вопрос несут возврат и отмена визита (отмена не уходит без вопроса), шаги приёма — нет
        res.ok("возврат и отмена визита несут вопрос, а остальные кнопки — нет",
               all(bool(x["confirm"]) == (x["cls"] in ("b-reopen", "b-cancel"))
                   for acts in m["actions"].values() for x in acts),
               "подтверждение разошлось с правилом: спрашивают только возврат и отмена")
        ask_of = {x["cls"]: x["confirm"] for acts in m["actions"].values() for x in acts
                  if x["confirm"]}
        res.check("вопросы названы словами — отмена говорит, где её вернуть",
                  ask_of, {"b-cancel": "Anulați programarea? Ea dispare din grila zilei; "
                                       "o puteți redeschide din «Lista zilei».",
                           "b-reopen": "Redeschideți programarea (înapoi la «programată»)?"})

        # --- список дня ---
        c.post_json("/api/schedule/notes", {"date": day, "time": "15:00", "doctor": "d2",
                                           "text": "Livrare materiale"})
        c.post_json("/api/schedule/appointments", {"date": day, "time": "11:00",
                                                  "doctor": "d2", "service": "pain",
                                                  "name": "Urgent Unu", "phone": "069160161"})
        m = _day(c, day)
        res.check("СПИСОК: строки дня по времени, вместе с заметкой",
                  [(x["time"], x["name"] or x["service"]) for x in m["list"]],
                  [("09:00", "Ion Popa"), ("11:00", "Urgent Unu"),
                   ("15:00", "Livrare materiale")])
        note = next(x for x in m["list"] if x["is_note"])
        res.check("заметка в списке: без имени и телефона, со своим словом",
                  (note["name"], note["phone"], note["source_label"],
                   note["service"]), ("", "", "notiță", "Livrare materiale"))
        res.check("срочная услуга помечена, обычная нет",
                  sorted({x["urgent"] for x in m["list"] if not x["is_note"]}),
                  [False, True])
        res.check("кнопки заметки — своя матрица, и она не пуста",
                  ({k: [b["to"] for b in v] for k, v in m["note_actions"].items()},
                   [b["confirm"] for b in m["note_actions"]["cancelled"]]),
                  ({"confirmed": ["cancelled"], "cancelled": ["confirmed"]},
                   ["Restabiliți notița?"]))

        # плитка фильтрует список и называет себя — теми же словами, что баннер
        mf = _day_f(c, day, "urg")
        res.check("ФИЛЬТР: только подходящие строки и подпись со счётом",
                  (len(mf["list"]), mf["filter"]),
                  (1, {"key": "urg", "label": "urgențe", "count": 1}))
        res.check("канва при фильтре та же", mf["canvas"], m["canvas"])
        res.check("чужой фильтр — как будто его нет",
                  _day_f(c, day, "nimic")["filter"], None)
        res.check("у дня врача фильтра нет вовсе",
                  _j(c.get(f"/api/schedule/day?date={day}&doctor=d2&f=urg"))["data"]["filter"],
                  None)

        # список ФОРМЫ — активные врачи, даже когда в сетке колонок больше
        c.post_json("/api/doctors/d3", {"name": "Dr. Activ Trei", "status": "concediu"})
        m = _day(c, day)
        res.check("ВЫКЛЮЧЕННЫЙ ВРАЧ: в шапке дня есть, в форме его нет",
                  ("d3" in [x["id"] for x in m["doctors"]],
                   "d3" in [x["id"] for x in m["form"]["doctors"]]),
                  (True, False))
        res.check("часы есть у каждого врача формы",
                  sorted(m["form"]["times"]),
                  sorted(x["id"] for x in m["form"]["doctors"]))

        # день врача: один врач формы, у выключенного формы нет вовсе
        res.check("день врача: в форме он один",
                  [x["id"] for x in _day(c, day, "d2")["form"]["doctors"]], ["d2"])
        res.check("у выключенного врача формы нет", _day(c, day, "d3")["form"], None)


# ------------------------------------------------------------ действия


def suite_actions(res: Result) -> None:
    """Пять действий: удача несёт свежий день, отказ — код и поле."""
    day = (clinic_today() + timedelta(days=3)).isoformat()
    with Server() as s:
        c = Client(s.url).login()
        q = f"?date={day}"

        res.check("без входа — 401",
                  Client(s.url).post_json(f"/api/schedule/appointments{q}", {}).status, 401)
        res.check("чужой Origin — 403",
                  c.post_json(f"/api/schedule/appointments{q}", {},
                              headers={"Origin": "http://evil.example"}).status, 403)
        res.check("не JSON — 422",
                  c.post(f"/api/schedule/appointments{q}", name="X").status, 422)

        # --- запись ---
        ok = {"date": day, "time": "09:00", "doctor": "d2", "service": "consult",
              "name": "Ion Popa", "phone": "069161161"}
        r = c.post_json(f"/api/schedule/appointments{q}", ok)
        j = _j(r)
        res.check("запись принята и ответ несёт СВЕЖИЙ день",
                  (r.status, j["code"], [x["name"] for x in _items(j["data"])]),
                  (200, "ok", ["Ion Popa"]))
        res.ok("и текст плашки приезжает с сервера",
               j["text"] and j["tone"] == "ok", f"{j.get('text')!r}")
        aid = _items(j["data"])[0]["id"]

        res.check("тот же час у того же врача — 409 conflict",
                  [(r.status, _j(r)["code"]) for r in
                   [c.post_json(f"/api/schedule/appointments{q}",
                                {**ok, "name": "Alt Pacient", "phone": "069161999"})]],
                  [(409, "conflict")])
        res.check("тот же пациент на тот же час к другому врачу — 409 dup",
                  [(r.status, _j(r)["code"]) for r in
                   [c.post_json(f"/api/schedule/appointments{q}", {**ok, "doctor": "d3"})]],
                  [(409, "dup")])

        for body, want, field in (
            ({**ok, "date": "not-a-date"}, "bad", "time"),
            ({**ok, "time": "10:07"}, "bad_time", "time"),
            ({**ok, "name": "  "}, "bad_name", "name"),
            ({**ok, "phone": "12"}, "bad_phone", "phone"),
            ({**ok, "doctor": "d1"}, "bad_off", ""),
            ({**ok, "doctor": "nimeni"}, "bad", "time"),
            ({**ok, "service": "nimic"}, "bad", "time"),
            ({**ok, "time": "23:00"}, "outside", "time"),
            ({**ok, "birth": "2200-01-01", "time": "10:00"}, "bad_bd", "birth"),
        ):
            r = c.post_json(f"/api/schedule/appointments{q}", body)
            j = _j(r)
            res.check(f"отказ «{want}»: код, состояние и поле",
                      (j["code"], r.status, j.get("field", "")),
                      (want, 409 if want == "bad_off" else 422, field))

        res.check("галочка «без телефона» принимается вместо номера",
                  _j(c.post_json(f"/api/schedule/appointments{q}",
                                 {**ok, "time": "10:00", "phone": "",
                                  "nophone": True, "name": "Fara Telefon"}))["code"], "ok")

        # --- заметка ---
        r = c.post_json(f"/api/schedule/notes{q}",
                        {"date": day, "time": "15:00", "doctor": "d2",
                         "text": "Ședință", "until": 18})
        j = _j(r)
        res.check("заметка на три часа: код и три блока в свежем дне",
                  (r.status, j["code"],
                   sorted(x["time"] for x in _items(j["data"]) if x["kind"] == "note")),
                  (200, "ok_note", ["15:00", "16:00", "17:00"]))
        res.check("час занят, остальные легли — part_note",
                  _j(c.post_json(f"/api/schedule/notes{q}",
                                 {"date": day, "time": "17:00", "doctor": "d2",
                                  "text": "Altă", "until": 19}))["code"], "part_note")
        r = c.post_json(f"/api/schedule/notes{q}",
                        {"date": day, "time": "12:00", "doctor": "d2", "text": " ",
                         "until": 13})
        res.check("пустой текст — 422 и поле текста",
                  (r.status, _j(r)["code"], _j(r).get("field")), (422, "bad", "text"))

        # --- комментарий ---
        r = c.post_json(f"/api/schedule/appointments/{aid}/comment{q}",
                        {"comment": "x" * 400})
        j = _j(r)
        res.check("комментарий сохранён, обрезан сервером и виден в карточке",
                  (r.status, j["code"], len(j["data"]["cards"][str(aid)]["comment"])),
                  (200, "ok_comment", 300))

        # --- статус ---
        r = c.post_json(f"/api/schedule/appointments/{aid}/status{q}", {"to": "done"})
        j = _j(r)
        res.check("статус сменился, свежий день это показывает",
                  (r.status, j["code"],
                   next(x["status"] for x in _items(j["data"]) if x["id"] == aid)),
                  (200, "", "done"))
        r = c.post_json(f"/api/schedule/appointments/{aid}/status{q}", {"to": "pending"})
        res.check("НЕБЫВАЛЫЙ статус — отказом, а не молчанием",
                  (r.status, _j(r)["code"]), (422, "bad"))

        # --- перенос ---
        r = c.post_json(f"/api/schedule/appointments/{aid}/move{q}",
                        {"date": day, "time": "11:00", "doctor": "d2"})
        res.check("завершённый визит не переносится — 409 mv_closed",
                  (r.status, _j(r)["code"]), (409, "mv_closed"))
        c.post_json(f"/api/schedule/appointments/{aid}/status{q}", {"to": "confirmed"})
        r = c.post_json(f"/api/schedule/appointments/{aid}/move{q}",
                        {"date": day, "time": "11:30", "doctor": "d3"})
        j = _j(r)
        res.check("перенос принят, свежий день кладёт визит на новое место",
                  (r.status, j["code"],
                   next(x["time"] for x in _items(j["data"]) if x["id"] == aid)),
                  (200, "ok_move", "11:30"))
        r = c.post_json(f"/api/schedule/appointments/999999/move{q}",
                        {"date": day, "time": "12:00", "doctor": "d2"})
        res.check("несуществующая запись — 409 mv_gone",
                  (r.status, _j(r)["code"]), (409, "mv_gone"))

        # свежий день приходит для ЭКРАНА, а не для даты визита
        j = _j(c.post_json(f"/api/schedule/appointments{q}&doctor=d3",
                           {**ok, "time": "14:00", "doctor": "d3",
                            "name": "Doar La Trei", "phone": "069161777"}))
        res.check("день врача в ответе — только он и его колонка",
                  ([x["id"] for x in j["data"]["doctors"]],
                   [x["id"] for x in j["data"]["canvas"]["columns"]]), (["d3"], ["d3"]))

        # --- галочка «SMS reminder» — у клиники БЕЗ пакета ---
        # С пакетом и по ролям — test_sms.suite_box.
        res.check("без пакета SMS галочки нет в форме дня",
                  j["data"]["form"]["sms"], False)
        r = c.post_json(f"/api/schedule/appointments{q}",
                        {**ok, "time": "15:00", "doctor": "d3", "name": "Fara Sms",
                         "phone": "069161888", "sms": False})
        pid = next(x["pid"] for x in _items(_j(r)["data"]) if x.get("name") == "Fara Sms")
        res.check("присланная галочка без пакета — sms_off пациента не тронут",
                  (_j(r)["code"], _j(c.get(f"/api/patients/{pid}"))["data"]["profile"]["sms_off"]),
                  ("ok", False))


# ------------------------------------------------------- таблица отказов


def suite_parity(res: Result) -> None:
    """Каждый отказ называет себя СВОИМ кодом, таблицей; отказы ничего не меняют — идут подряд на одном сервере."""
    day = (clinic_today() + timedelta(days=3)).isoformat()
    with Server() as s:
        c = Client(s.url).login()
        c.post_json("/api/schedule/appointments", {"date": day, "time": "09:00",
                                                  "doctor": "d2", "service": "consult",
                                                  "name": "Ocupa Ora", "phone": "069162162"})
        aid = appt_id(c, day, "Ocupa Ora")

        base = {"date": day, "time": "10:00", "doctor": "d2", "service": "consult",
                "name": "N", "phone": "069162001"}
        for body, want in (({"time": "x"}, "bad"), ({"time": "10:07"}, "bad_time"),
                           ({"name": "   "}, "bad_name"), ({"phone": "12"}, "bad_phone"),
                           ({"doctor": "d1"}, "bad_off"), ({"time": "23:00"}, "outside"),
                           ({"time": "09:00"}, "conflict"),
                           ({"birth": "3000-01-01"}, "bad_bd")):
            r = c.post_json(f"/api/schedule/appointments?date={day}", {**base, **body})
            res.check(f"запись {body}: код «{want}»", _j(r)["code"], want)

        for body, want in (({"text": "  "}, "bad"), ({"until": 11}, "bad"),
                           ({"doctor": "nimeni"}, "bad")):
            r = c.post_json(f"/api/schedule/notes?date={day}",
                            {"date": day, "time": "12:00", "doctor": "d2", "text": "T",
                             "until": 13, **body})
            res.check(f"заметка {body}: код «{want}»", _j(r)["code"], want)

        for body, want in (({"time": "10:07"}, "bad_time"), ({"doctor": "d1"}, "bad_off"),
                           ({"time": "23:00"}, "outside"), ({"date": "x"}, "bad")):
            r = c.post_json(f"/api/schedule/appointments/{aid}/move?date={day}",
                            {"date": day, "time": "10:00", "doctor": "d2", **body})
            res.check(f"перенос {body}: код «{want}»", _j(r)["code"], want)


# ------------------------------------------------- перенос на другой день


def suite_move_day(res: Result) -> None:
    """Окно «Mută» меняет ДЕНЬ записи тем же маршрутом, что перетаскивание.

    Под часами (среда, 10:00): «сегодня в прошедший час» и «вчера» не зависят
    от часа прогона. Запись остаётся той же строкой: пациент, процедура,
    длительность и комментарий не трогаются.
    """
    wed, thu, fri = "2026-11-11", "2026-11-12", "2026-11-13"
    tue, mon = "2026-11-10", "2026-11-09"
    with Clock(datetime(2026, 11, 11, 10, 0, tzinfo=TZ)):
        with Server() as s:
            c = Client(s.url).login()
            res.check("запись на четверг", add_appt(c, thu, "09:00", "Muta Ziua", "069163001",
                                                    duration=45).msg, "ok")
            aid = appt_id(c, thu, "Muta Ziua")
            c.post_json(f"/api/schedule/appointments/{aid}/comment", {"comment": "alergie la latex"})
            pid = pid_by_phone(c, "069163001")

            def move(day: str, time: str, screen: str = thu, doctor: str = "d2"):
                r = c.post_json(f"/api/schedule/appointments/{aid}/move?date={screen}",
                                {"date": day, "time": time, "doctor": doctor})
                return r, _j(r)

            def block(day: str) -> dict | None:
                return next((b for b in _items(_day(c, day)) if b["id"] == aid), None)

            r, j = move(fri, "10:30")
            res.check("на другой день: принят, тон удачи, в свежем дне ЭКРАНА записи уже нет",
                      (r.status, j["code"], j["tone"], [b for b in _items(j["data"]) if b["id"] == aid]),
                      (200, "ok_move", "ok", []))
            b = block(fri) or {}
            card = _day(c, fri)["cards"][str(aid)]
            res.check("в новом дне — та же запись: час, длительность, пациент, процедура, комментарий",
                      (b.get("time"), b.get("dur"), card["name"], card["pid"], card["service_id"],
                       card["comment"]),
                      ("10:30", 45, "Muta Ziua", pid, "consult", "alergie la latex"))
            feed = [a["text"] for a in
                    _j(c.get(f"/api/patients/{pid}"))["data"]["activity"]["items"]]
            res.ok("летопись называет новый день датой, а не одним часом",
                   any(t.startswith("Vizită mutată: 13.11.2026 10:30") for t in feed), repr(feed))

            r, j = move(fri, "11:00", screen=fri)
            res.check("в том же дне летопись остаётся с одним часом",
                      (j["code"], any(t.startswith("Vizită mutată: 11:00") for t in (
                          a["text"] for a in
                          _j(c.get(f"/api/patients/{pid}"))["data"]["activity"]["items"]))),
                      ("ok_move", True))

            # прошлое: запрета нет, граница предупреждения — закрытый ДЕНЬ, и только другой
            r, j = move(wed, "09:00", screen=fri)
            res.check("на сегодня в уже прошедший час — обычный перенос, без предупреждения",
                      (r.status, j["code"], j["tone"]), (200, "ok_move", "ok"))
            r, j = move(tue, "09:00", screen=wed)
            res.check("на вчера — перенесено, но с предупреждением о прошедшем дне",
                      (r.status, j["code"], j["tone"], (block(tue) or {}).get("time")),
                      (200, "ok_move_past", "warn", "09:00"))
            res.ok("слово предупреждения есть и говорит про день",
                   "zi trecută" in j["text"], repr(j["text"]))
            r, j = move(tue, "10:00", screen=tue)
            res.check("внутри того же прошедшего дня — без предупреждения",
                      (j["code"], j["tone"]), ("ok_move", "ok"))
            r, j = move(mon, "10:00", screen=tue)
            res.check("с прошедшего дня на другой прошедший — снова предупреждение",
                      j["code"], "ok_move_past")
            r, j = move(fri, "09:00", screen=mon)
            res.check("обратно в будущее — обычный перенос", j["code"], "ok_move")

            # отказы — словами сервера, запись остаётся на месте
            add_appt(c, thu, "12:00", "Sta Pe Loc", "069163002")
            r, j = move(thu, "12:00")
            res.check("занятый час другого дня — 409 conflict со словами, запись на прежнем месте",
                      (r.status, j["code"], bool(j["text"]), (block(fri) or {}).get("time")),
                      (409, "conflict", True, "09:00"))
            r, j = move(thu, "22:00")
            res.check("час вне графика клиники в другом дне — 422 outside и поле часа",
                      (r.status, j["code"], j.get("field"), (block(fri) or {}).get("time")),
                      (422, "outside", "time", "09:00"))

            # закрытую запись окно не двигает и на другой день — как перетаскивание
            c.post_json(f"/api/schedule/appointments/{aid}/status", {"to": "cancelled"})
            r, j = move(thu, "10:00")
            res.check("отменённая на другой день не переносится — 409 mv_closed",
                      (r.status, j["code"]), (409, "mv_closed"))


def _sql(s: Server, sql: str, *args) -> list:
    con = sqlite3.connect(str(s.dir / "dental.db"), timeout=5)
    try:
        rows = con.execute(sql, args).fetchall()
        con.commit()
        return rows
    finally:
        con.close()


def suite_cancel_by(res: Result) -> None:
    """Кто отменил: выбор пишется со временем, «Redeschide» снимает, без выбора — «неизвестно», чужое слово — 422."""
    from app.core.labels import CANCEL_BY_ASK, CANCEL_BY_LABEL
    from app.db.schedule import CANCEL_BY

    res.check("слова «кто отменил» — на каждое значение колонки, и только на них",
              (sorted(CANCEL_BY_LABEL), sorted(CANCEL_BY_ASK)), (sorted(CANCEL_BY), sorted(CANCEL_BY)))
    day = (clinic_today() + timedelta(days=3)).isoformat()
    people = ("Ana Pacient", "Ion Clinica", "Vlad Necunoscut", "Rita Gresit", "Nae Nuvine", "Lia Link")
    with Server() as s:
        c = Client(s.url).login()
        for i, who in enumerate(people):
            add_appt(c, day, f"{9 + i:02d}:00", who, f"06916500{i}")
        ids = {who: appt_id(c, day, who) for who in people}

        def status(who: str, body: dict):
            r = c.post_json(f"/api/schedule/appointments/{ids[who]}/status?date={day}", body)
            return r.status, _j(r)["code"]

        def marks(who: str) -> tuple:
            return tuple(_sql(s, "SELECT status, cancel_by, cancelled_at IS NOT NULL FROM appointments "
                                 "WHERE id = ?", ids[who])[0])

        acts = _j(c.get(f"/api/schedule/day?date={day}"))["data"]["actions"]["confirmed"]
        res.check("матрица: у «Anulează» визита — выбор «кто отменил», у прочих кнопок его нет",
                  {a["to"]: [b["key"] for b in a.get("by", [])] for a in acts},
                  {"waiting": [], "arrived": [], "done": [], "noshow": [], "cancelled": list(CANCEL_BY)})
        res.check("отмена пациентом: кто и когда записаны",
                  (status("Ana Pacient", {"to": "cancelled", "by": "pacient"}), marks("Ana Pacient")),
                  ((200, ""), ("cancelled", "pacient", 1)))
        res.check("отмена клиникой",
                  (status("Ion Clinica", {"to": "cancelled", "by": "clinica"}), marks("Ion Clinica")),
                  ((200, ""), ("cancelled", "clinica", 1)))
        res.check("без выбора (старая вкладка) — «неизвестно», время есть",
                  (status("Vlad Necunoscut", {"to": "cancelled"}), marks("Vlad Necunoscut")),
                  ((200, ""), ("cancelled", None, 1)))
        res.check("чужое слово — 422 bad, визит не отменён",
                  (status("Rita Gresit", {"to": "cancelled", "by": "cineva"}), marks("Rita Gresit")),
                  ((422, "bad"), ("confirmed", None, 0)))
        res.check("«кто» у неявки не пишется",
                  (status("Nae Nuvine", {"to": "noshow", "by": "pacient"}), marks("Nae Nuvine")),
                  ((200, ""), ("noshow", None, 0)))
        texts = [r[0] for r in _sql(s, "SELECT e.text FROM activity e JOIN patients p ON p.id = e.patient_id "
                                       "WHERE e.kind = 'appt_status' AND p.name IN (?, ?, ?) ORDER BY e.id",
                                    "Ana Pacient", "Ion Clinica", "Vlad Necunoscut")]
        res.check("летопись называет, кто отменил; без выбора — прежняя строка",
                  [t.split(":")[0] for t in texts],
                  ["Vizită anulată de pacient", "Vizită anulată de clinică", "Vizită anulată"])
        res.check("«Redeschide» снимает и кто, и когда",
                  (status("Ana Pacient", {"to": "confirmed"}), marks("Ana Pacient")),
                  ((200, ""), ("confirmed", None, 0)))

        # пациент ответил «nu vin» ссылкой за трое суток, стойка нажала «Anulează» позже: отмена — от ответа
        start = datetime.fromisoformat(_sql(s, "SELECT starts_at FROM appointments WHERE id = ?",
                                            ids["Lia Link"])[0][0])
        said = (start - timedelta(days=3)).astimezone(timezone.utc).isoformat(timespec="seconds")
        stale = (start - timedelta(days=9)).astimezone(timezone.utc).isoformat(timespec="seconds")
        for code, key, at in (("NVLNK2", "strftime('%Y-%m-%dT%H:%M:%SZ', starts_at)", said),
                              ("NVOLD3", "'2020-01-01T09:00:00Z'", stale)):
            _sql(s, "INSERT INTO sms_links(code, kind, appt_id, patient_id, starts_key, state, until_at, "
                    f"created_at, answer_at) SELECT ?, 'confirm', id, patient_id, {key}, 'no', starts_at, ?, ? "
                    "FROM appointments WHERE id = ?", code, at, at, ids["Lia Link"])
        status("Lia Link", {"to": "cancelled", "by": "pacient"})
        got = _sql(s, "SELECT cancelled_at FROM appointments WHERE id = ?", ids["Lia Link"])[0][0]
        res.check("ответ «nu vin» ссылкой — время отмены; ссылка на прежнее начало визита не в счёт",
                  datetime.fromisoformat(got), datetime.fromisoformat(said))
        status("Lia Link", {"to": "confirmed"})
        status("Lia Link", {"to": "cancelled", "by": "clinica"})
        got = _sql(s, "SELECT cancelled_at FROM appointments WHERE id = ?", ids["Lia Link"])[0][0]
        res.ok("отмена клиникой ответ ссылкой не берёт — время нажатия",
               abs(datetime.fromisoformat(got) - datetime.now(timezone.utc)) < timedelta(minutes=2), got)


def suite_steps(res: Result) -> None:
    """Окно визита: время шагов шкалы, строка закрытого исхода, штамп «Finalizat» и визит с бумаги без штампа."""
    d = clinic_today() + timedelta(days=3)
    day = d.isoformat()
    people = ("Pas Treptat", "Nae Nuvine", "Ana Pacient", "Ion Clinica", "Vechi Anulat", "Rita Programata")
    with Server() as s:
        c = Client(s.url).login()
        for i, who in enumerate(people):
            add_appt(c, day, f"{9 + i:02d}:00", who, f"06917700{i}")
        ids = {who: appt_id(c, day, who) for who in people}
        if not res.check("якорь: шесть визитов дня легли", sorted(ids) == sorted(people) and all(ids.values()), True):
            return

        def go(who: str, to: str, by: str = "") -> int:
            return c.post_json(f"/api/schedule/appointments/{ids[who]}/status?date={day}",
                               {"to": to, **({"by": by} if by else {})}).status

        def stamps(who: str) -> tuple:
            return tuple(v is not None for v in _sql(
                s, "SELECT waiting_at, arrived_at, done_at FROM appointments WHERE id = ?", ids[who])[0])

        def put(who: str, col: str, delta: timedelta | None) -> None:
            start = datetime.fromisoformat(_sql(s, "SELECT starts_at FROM appointments WHERE id = ?", ids[who])[0][0])
            at = (start + delta).astimezone(timezone.utc).isoformat(timespec="seconds") if delta is not None else None
            _sql(s, f"UPDATE appointments SET {col} = ? WHERE id = ?", at, ids[who])

        def view(who: str) -> tuple:
            m = _day(c, day)
            card = m["cards"][str(ids[who])]
            blk = next((b for b in _items(m) if b.get("id") == ids[who]), None)
            return (card["step_at"], card["closed"]), (blk["step_at"], blk["closed"]) if blk else None

        res.check("programată: шкала пуста, строки исхода нет — и в карточке, и в блоке",
                  view("Rita Programata"), (({}, None), ({}, None)))
        res.check("ход по шкале кнопками: A venit › În cabinet › Finalizat",
                  [go("Pas Treptat", t) for t in ("waiting", "arrived", "done")], [200, 200, 200])
        res.check("«Finalizat» кнопкой пишет время закрытия рядом со штампами прихода",
                  stamps("Pas Treptat"), (True, True, True))
        put("Pas Treptat", "waiting_at", timedelta(minutes=-10))
        put("Pas Treptat", "arrived_at", timedelta(minutes=5))
        put("Pas Treptat", "done_at", timedelta(minutes=50))
        steps = {"waiting": "08:50", "arrived": "09:05", "done": "09:50"}
        res.check("шкала: время шагов по часам клиники, «чч:мм» в день визита; карточка и блок — одно",
                  view("Pas Treptat"), ((steps, None), (steps, None)))
        put("Pas Treptat", "done_at", timedelta(hours=23, minutes=15))
        nxt = (d + timedelta(days=1)).strftime("%d.%m")
        res.check("закрыли на следующий день — с датой",
                  view("Pas Treptat")[0][0]["done"], f"{nxt}, 08:15")
        res.check("«Redeschide» стирает и приход, и закрытие",
                  (go("Pas Treptat", "confirmed"), stamps("Pas Treptat"), view("Pas Treptat")[0]),
                  (200, (False, False, False), ({}, None)))

        res.check("«Nu a venit»: строка исхода без времени, шкала пуста",
                  (go("Nae Nuvine", "noshow"), view("Nae Nuvine")),
                  (200, (({}, {"word": "nu a venit", "at": None}), ({}, {"word": "nu a venit", "at": None}))))
        go("Ana Pacient", "cancelled", "pacient")
        put("Ana Pacient", "cancelled_at", timedelta(hours=-24, minutes=-20))
        prev = (d - timedelta(days=1)).strftime("%d.%m")
        res.check("отмена пациентом: кто и когда клиника узнала; отменённого на канве нет",
                  view("Ana Pacient"), (({}, {"word": "anulată de pacient", "at": f"{prev}, 10:40"}), None))
        go("Ion Clinica", "cancelled", "clinica")
        got = view("Ion Clinica")[0][1]
        res.check("отмена клиникой — своим словом, время есть", (got["word"], bool(got["at"])),
                  ("anulată de clinică", True))
        go("Vechi Anulat", "cancelled")
        put("Vechi Anulat", "cancelled_at", None)
        res.check("отмена до колонок — без «кто» и «когда»", view("Vechi Anulat")[0][1], {"word": "anulată", "at": None})

        past = (clinic_today() - timedelta(days=2)).isoformat()
        r = add_appt(c, past, "10:00", "Hartie Veche", "069177099", done=True)
        paper = appt_id(c, past, "Hartie Veche")
        res.check("визит с бумаги: сразу «finalizată», но время закрытия неизвестно — штампа нет",
                  (r.msg, _sql(s, "SELECT status, done_at FROM appointments WHERE id = ?", paper)[0],
                   _day(c, past)["cards"][str(paper)]["step_at"]),
                  ("ok_past_done", ("done", None), {}))
