"""Окно визита: блок следующего визита, место по нажатию, права врача и текст WhatsApp; часы — суббота 28.11.2026, 10:00."""
import json
import sqlite3
from datetime import datetime, timedelta

import sys

from harness import BOT, TZ, Client, Clock, Result, Server, add_appt, clinic_today, new_patient
import test_stock

sys.path.insert(0, str(BOT))
from app.core import wa_text  # noqa: E402

NO_KEY = {"ADMIN_KEY": ""}
NOW = datetime(2026, 11, 28, 10, 0, tzinfo=TZ)        # суббота


def _j(r) -> dict:
    return json.loads(r.body)


def _sql(s: Server, sql: str, *args):
    con = sqlite3.connect(str(s.dir / "dental.db"))
    try:
        row = con.execute(sql, args).fetchone()
        con.commit()
        return row[0] if row else None
    finally:
        con.close()


def _visit(c: Client, day: str, time: str, pid, doctor: str = "d2", **extra) -> int:
    """Визит выбранной фише путём клиники; ответ — номер визита."""
    r = c.post_json("/api/schedule/appointments",
                    {"date": day, "time": time, "doctor": doctor, "service": "consult", "name": "",
                     "phone": "", "nophone": False, "birth": "", "pid": pid, **extra})
    if r.status != 200:
        raise AssertionError(f"визит {day} {time} не записан: {r.status} {r.body[:200]}")
    cards = _j(c.get(f"/api/schedule/day?date={day}"))["data"]["cards"]
    found = [int(k) for k, v in cards.items() if v["pid"] == pid and v["time"] == time]
    if not found:
        raise AssertionError(f"визит {day} {time} фиши {pid} не найден в дне")
    return found[0]


def _status(c: Client, aid: int, to: str):
    return c.post_json(f"/api/schedule/appointments/{aid}/status?screen=panel", {"to": to})


def _next(c: Client, aid: int):
    return c.get(f"/api/schedule/appointments/{aid}/next")


def _place(c: Client, aid: int, weeks) -> dict:
    return _j(c.get(f"/api/schedule/appointments/{aid}/next/place?weeks={weeks}"))


def _note(place: dict) -> str:
    return "".join(p["t"] for p in place["data"]["note"])


def _bold(place: dict) -> list:
    return [p["t"] for p in place["data"]["note"] if p["b"]]


def suite_block(res: Result) -> None:
    """Блок «Următoarea vizită»: кому, дни-цели, место по нажатию, будущая запись, права врача."""
    with Clock(NOW) as clock, Server(env=NO_KEY) as s:
        boss, ana, med = test_stock._team(s)
        today = clinic_today()
        res.check("часы набора встали: суббота 28.11.2026", (today.isoformat(), today.weekday()),
                  ("2026-11-28", 5))
        day = today.isoformat()
        ana_p = new_patient(boss, "Ana Popescu", "069112233")
        aid = _visit(boss, day, "09:00", ana_p)

        r = _next(boss, aid)
        res.check("запись «programată» с пациентом: блок есть — «Adaugă programare» в любом статусе",
                  (r.status, [t["date"] for t in _j(r)["data"]["targets"]], _j(r)["data"]["booked"]),
                  (200, ["2026-12-05", "2026-12-12", "2026-12-26"], None))
        res.check("место у «programată» ищется тем же правилом", _place(boss, aid, 1)["data"]["date"], "2026-12-05")
        res.check("завершили визит", _status(boss, aid, "done").status, 200)

        r = _next(boss, aid)
        d = _j(r)["data"]
        res.check("завершённый визит с пациентом: блок есть", r.status, 200)
        res.check("врач, длительность и услуга — этого визита",
                  (d["doctor"], d["dur"], d["service"]),
                  ({"dk": "d2", "name": "Dr. Activ Doi"}, 60, "consult"))
        res.check("фиша пациента — для окна записи",
                  (d["person"]["id"], d["person"]["name"], d["person"]["phone"]),
                  (ana_p, "Ana Popescu", "069112233"))
        res.check("три дня-цели: тот же день недели через 1, 2 и 4 недели от дня визита",
                  [(t["weeks"], t["date"], t["label"]) for t in d["targets"]],
                  [(1, "2026-12-05", "sâ 05.12"), (2, "2026-12-12", "sâ 12.12"),
                   (4, "2026-12-26", "sâ 26.12")])
        res.check("будущей записи нет, запрета нет", (d["booked"], d["blocked"]), (None, None))

        # ---- место по нажатию ----
        p = _place(boss, aid, 1)
        res.check("через неделю: тот же день недели, первый свободный час врача",
                  (p["data"]["date"], p["data"]["time"], p["data"]["found"], p["data"]["shifted"]),
                  ("2026-12-05", "07:00", True, False))
        res.ok("строка окна: откуда запись, день словами и час",
               _note(p) == ("Următoarea vizită, peste o săptămână după cea din 28.11.2026. "
                            "sâmbătă, 5 decembrie — primul loc liber la Dr. Activ Doi: 07:00."), _note(p))
        res.check("в строке выделены день и час", _bold(p), ["sâmbătă, 5 decembrie", "07:00"])
        res.ok("кабинета в ответе нет: его ставит запись", "room" not in p["data"], str(p["data"]))

        add_appt(boss, "2026-12-12", "07:00", "Vecin Unu", "060000101")
        p = _place(boss, aid, 2)
        res.check("первый час врача занят — следующий свободный старт (шаг 15 минут)",
                  (p["data"]["date"], p["data"]["time"], p["data"]["shifted"]),
                  ("2026-12-12", "08:00", False))
        res.ok("строка называет занятый первый час", "(07:00 este ocupat)" in _note(p)
               and "peste 2 săptămâni" in _note(p), _note(p))

        for h in range(7, 21):
            r = add_appt(boss, "2026-12-26", f"{h:02d}:00", f"Plin {h}", f"0600002{h:02d}")
            if r.msg != "ok":
                raise AssertionError(f"засев полного дня: {h}:00 — {r.status} {r.msg}")
        p = _place(boss, aid, 4)
        res.check("день-цель полон — первый следующий день, признак «день сдвинут»",
                  (p["data"]["date"], p["data"]["time"], p["data"]["found"], p["data"]["shifted"]),
                  ("2026-12-27", "07:00", True, True))
        res.ok("строка говорит, почему не тот день, и называет новый",
               "Sâmbătă, 26 decembrie, Dr. Activ Doi nu are loc liber de 60 min" in _note(p)
               and _bold(p) == ["duminică, 27 decembrie", "07:00"], _note(p))
        res.check("у другого врача тот же день свободен: место ищется у врача визита",
                  add_appt(boss, "2026-12-26", "07:00", "La Trei", "060000301", doctor="d3").msg, "ok")

        p = _place(boss, aid, 0)
        res.check("«altă dată…»: места не ищем — день от визита, часа нет",
                  (p["data"]["date"], p["data"]["time"], p["data"]["found"]), (day, "", False))
        res.ok("строка просит выбрать день и час", _note(p).endswith("— alegeți ziua și ora."), _note(p))
        for bad in ("3", "", "x", "-1"):
            r = boss.get(f"/api/schedule/appointments/{aid}/next/place?weeks={bad}")
            res.check(f"число недель «{bad}» — 422, не место", (r.status, _j(r)["code"]), (422, "bad"))
        res.check("запросы блока ничего не записали: у пациента по-прежнему одна запись",
                  _sql(s, "SELECT count(*) FROM appointments WHERE patient_id = ?", ana_p), 1)

        # ---- у пациента уже есть будущая запись ----
        nxt = _visit(boss, "2026-12-01", "10:00", ana_p, doctor="d3")
        d = _j(_next(boss, aid))["data"]
        res.check("будущая запись пациента — она вместо кнопок: когда, к кому, номер",
                  d["booked"], {"id": nxt, "date": "2026-12-01", "when": "marți, 1 decembrie 2026, 10:00",
                                "doctor": "Dr. Activ Trei", "mine": True})
        res.check("дни-цели при этом остаются — «Încă o programare»", len(d["targets"]), 3)
        _status(boss, nxt, "cancelled")
        res.check("отменённая запись будущей не считается", _j(_next(boss, aid))["data"]["booked"], None)
        late = _visit(boss, day, "15:00", ana_p, doctor="d3")
        res.check("запись сегодня позже — тоже будущая",
                  _j(_next(boss, aid))["data"]["booked"]["id"], late)
        res.check("у будущей «programată» сам визит своей будущей записью не назван",
                  (_next(boss, late).status, _j(_next(boss, late))["data"]["booked"]), (200, None))
        after = _visit(boss, "2026-12-01", "11:00", ana_p, doctor="d3")
        res.check("у будущей «programată» будущая — та, что ПОСЛЕ неё, а у прошлого визита — ближайшая",
                  (_j(_next(boss, late))["data"]["booked"]["id"], _j(_next(boss, aid))["data"]["booked"]["id"]),
                  (after, late))
        _status(boss, after, "cancelled")

        # ---- права врача ----
        r = _next(med, aid)
        res.check("врач d3: чужой завершённый визит — отказ `other_doctor`",
                  (r.status, _j(r)["code"]), (403, "other_doctor"))
        r = med.get(f"/api/schedule/appointments/{aid}/next/place?weeks=1")
        res.check("врач d3: место по чужому визиту — тот же отказ", (r.status, _j(r)["code"]),
                  (403, "other_doctor"))
        res.check("регистратура: блок чужих врачей открыт", _next(ana, aid).status, 200)
        res.check("в блоке регистратуры будущая запись её журнала помечена своей",
                  _j(_next(ana, aid))["data"]["booked"]["mine"], True)
        _status(boss, late, "done")
        d = _j(_next(med, late))["data"]
        res.check("врач d3: свой завершённый визит — блок с кнопками к себе",
                  (d["doctor"]["dk"], d["blocked"], len(d["targets"])), ("d3", None, 3))
        other = _visit(boss, "2026-12-02", "11:00", ana_p, doctor="d2")
        d = _j(_next(med, late))["data"]
        res.check("врач d3: будущая запись пациента у другого врача названа, но не его журнала",
                  (d["booked"]["id"], d["booked"]["doctor"], d["booked"]["mine"]),
                  (other, "Dr. Activ Doi", False))
        _status(boss, other, "cancelled")

        # ---- врач больше не принимает ----
        off = _visit(boss, day, "08:00", new_patient(boss, "Petru Lungu", "069111222"), doctor="d4")
        _status(boss, off, "done")
        card = _j(boss.get("/api/doctors/d4"))["data"]
        r = boss.post_json("/api/doctors/d4", {
            "name": card["name"], "spec": card["spec"], "phone": card["phone"], "email": card["email"],
            "color": card["color"], "auto_color": card["auto_color"], "work_from": "", "work_to": "",
            "status": "concediu", "rooms": []})
        res.check("врач d4 ушёл в отпуск", r.msg, "ok_med")
        d = _j(_next(boss, off))["data"]
        res.check("врач в отпуске: кнопок нет, причина словами",
                  (d["targets"], d["blocked"]["code"], d["blocked"]["tone"], bool(d["blocked"]["text"])),
                  ([], "next_off", "warn", True))
        r = boss.get(f"/api/schedule/appointments/{off}/next/place?weeks=1")
        res.check("место к врачу в отпуске не ищется", (r.status, _j(r)["code"]), (409, "next_off"))

        # ---- кому блока нет ----
        r = boss.post_json("/api/schedule/notes",
                           {"date": day, "time": "12:00", "doctor": "d2", "text": "Furnizor", "until": "13"})
        note = [x["id"] for x in _j(boss.get(f"/api/schedule/day?date={day}"))["data"]["list"] if x["is_note"]]
        res.check("заметка стойки записана", (r.msg, len(note)), ("ok_note", 1))
        r = _next(boss, note[0])
        res.check("заметке стойки блока нет", (r.status, _j(r)["code"]), (409, "next_closed"))
        res.check("несуществующий визит — `mv_gone`",
                  (_next(boss, 999999).status, _j(_next(boss, 999999))["code"]), (409, "mv_gone"))
        _sql(s, "UPDATE patients SET session_key = ? WHERE id = ?", f"anon:{ana_p}", ana_p)
        r = _next(boss, aid)
        res.check("обезличенной фише следующий визит не предлагают",
                  (r.status, _j(r)["code"]), (409, "next_closed"))
        res.check("без входа — 401", Client(s.url).get(f"/api/schedule/appointments/{aid}/next").status, 401)

        # ---- визит в прошлом: недели считаются от сегодня ----
        clock.set(NOW + timedelta(days=10))               # вторник 08.12.2026
        d = _j(_next(boss, off))["data"]
        res.check("врач в отпуске и через десять дней — без дней-целей", d["targets"], [])
        r = boss.post_json("/api/doctors/d4", {
            "name": card["name"], "spec": card["spec"], "phone": card["phone"], "email": card["email"],
            "color": card["color"], "auto_color": card["auto_color"], "work_from": "", "work_to": "",
            "status": "activ", "rooms": []})
        res.check("врач d4 вернулся", r.msg, "ok_med")
        d = _j(_next(boss, off))["data"]
        res.check("визит десять дней назад: дни-цели — от сегодня, тот же день недели, что сегодня",
                  [(t["date"], t["label"]) for t in d["targets"]],
                  [("2026-12-15", "ma 15.12"), ("2026-12-22", "ma 22.12"), ("2027-01-05", "ma 05.01")])
        p = _place(boss, off, 1)
        res.ok("строка окна говорит и день визита, и «от сегодня»",
               _note(p).startswith("Următoarea vizită după cea din 28.11.2026, peste o săptămână de azi. ")
               and p["data"]["date"] == "2026-12-15", _note(p))


RO = ("Bună ziua! Vă așteptăm la Clinica Test joi, 3 decembrie, la ora 14:30.\n"
      "Adresa: str. Test 1, Cahul\nTelefon: +373 60 000 000")
RU = ("Здравствуйте! Clinica Test ждёт вас в четверг, 3 декабря, в 14:30.\n"
      "Адрес: ул. Тест 1, Кахул\nТелефон: +373 60 000 000")


def _wa(c: Client, aid: int):
    return c.get(f"/api/schedule/appointments/{aid}/wa")


def _warns(c: Client, day: str, aid: int) -> list:
    """Строка «без адреса» у записи там, откуда окно визита берёт её при открытии: карточка дня,
    блок канвы дня и блок канвы живого канала панели. None — ключа нет."""
    data = _j(c.get(f"/api/schedule/day?date={day}"))["data"]
    live = _j(c.get(f"/api/schedule/live?screen=panel&date={day}"))["data"]

    def block(canvas):
        return next(b for col in canvas["columns"] for b in col["blocks"] if b["id"] == aid)
    return [data["cards"][str(aid)].get("wa_warn"), block(data["canvas"]).get("wa_warn"),
            block(live["canvas"]).get("wa_warn")]


def _clinic(c: Client, **over) -> str:
    body = {"name": "Clinica Test", "phone": "+373 60 000 000",
            "address": {"ro": "str. Test 1, Cahul", "ru": "ул. Тест 1, Кахул"}, **over}
    return c.post_json("/api/settings/clinic", body).msg


def suite_wa(res: Result) -> None:
    """Текст для WhatsApp: оба языка, адрес по языку, без адреса, кому кнопка, права врача."""
    when = datetime(2026, 12, 3, 14, 30, tzinfo=TZ)                    # четверг
    res.check("словарь: подстановки — клиника, день, дата, час, новый час опоздания, адрес, телефон, ссылка",
              wa_text.PLACEHOLDERS, ("clinica", "ziua", "data", "ora", "ora_noua", "adresa", "telefon", "link"))
    m = wa_text.message("ro", "Zâmbet Dent", {"ro": "str. Ștefan cel Mare 12", "ru": ""}, "", when)
    res.check("чистая сборка: «Clinica» дописана, телефона клиники нет — строки «Telefon» нет",
              (m["text"], m["no_address"]),
              ("Bună ziua! Vă așteptăm la Clinica Zâmbet Dent joi, 3 decembrie, la ora 14:30.\n"
               "Adresa: str. Ștefan cel Mare 12", False))
    m = wa_text.message("ru", "Zâmbet Dent", {"ro": "str. Ștefan cel Mare 12", "ru": ""}, "022 123 456", when)
    res.check("чистая сборка: русский адрес пуст — румынский; «Клиника» дописана",
              m["text"], "Здравствуйте! Клиника Zâmbet Dent ждёт вас в четверг, 3 декабря, в 14:30.\n"
                         "Адрес: str. Ștefan cel Mare 12\nТелефон: 022 123 456")
    m = wa_text.message("de", "Clinica {ora}", None, " ", when)
    res.check("незнакомый язык — румынский; скобки в названии второй раз не разбираются; ни адреса, ни телефона",
              (m["text"], m["lang"], m["no_address"]),
              ("Bună ziua! Vă așteptăm la Clinica {ora} joi, 3 decembrie, la ora 14:30.", "ro", True))
    res.check("ссылка — последней строкой, на языке сообщения",
              [wa_text.message(x, "X", None, "022", when, "https://v/K7Q2MX")["text"].splitlines()[-1] for x in ("ro", "ru")],
              ["Vizita dvs.: https://v/K7Q2MX", "Ваш визит: https://v/K7Q2MX"])
    for lang in wa_text.LANGS:
        days = {wa_text.message(lang, "X", None, "", when + timedelta(days=i))["text"] for i in range(7)}
        res.check(f"{lang}: семь дней недели — семь разных текстов", len(days), 7)
        months = {wa_text.message(lang, "X", None, "", datetime(2026, mo, 3, 9, 0, tzinfo=TZ))["text"]
                  for mo in range(1, 13)}
        res.check(f"{lang}: двенадцать месяцев словом", len(months), 12)

    with Clock(NOW), Server(env=NO_KEY) as s:
        boss, ana, med = test_stock._team(s)
        today = clinic_today().isoformat()
        pid = new_patient(boss, "Petru Lungu", "069111222")
        aid = _visit(boss, "2026-12-03", "14:30", pid)

        r = _wa(boss, aid)
        d = _j(r)["data"]
        res.check("будущая запись с пациентом: текст готов, румынский", (r.status, d["lang"]), (200, "ro"))
        res.check("RO: клиника без удвоения слова, день недели, дата словом, час, адрес, телефон", d["text"], RO)
        res.ok("в ответе о тексте предупреждения нет: его несёт карточка визита", "warn" not in d, str(sorted(d)))
        res.check("адрес заполнен — у записи ключа `wa_warn` нет ни в карточке, ни в блоках канвы",
                  _warns(boss, "2026-12-03", aid), [None, None, None])
        res.ok("в тексте нет ни врача, ни услуги, ни имени пациента",
               not any(w in d["text"] for w in ("Dr.", "Activ", "Consulta", "Petru", "Lungu")), d["text"])

        _sql(s, "UPDATE patients SET lang = 'ru' WHERE id = ?", pid)
        d = _j(_wa(boss, aid))["data"]
        res.check("RU: язык фиши — русский двойник, адрес из русского поля", (d["lang"], d["text"]), ("ru", RU))

        res.check("русский адрес стёрт", _clinic(boss, address={"ro": "str. Test 1, Cahul", "ru": ""}), "ok_set")
        d = _j(_wa(boss, aid))["data"]
        res.ok("RU без русского адреса — румынский адрес, предупреждения нет",
               "\nАдрес: str. Test 1, Cahul\n" in d["text"]
               and _warns(boss, "2026-12-03", aid) == [None, None, None], d["text"])
        _sql(s, "UPDATE patients SET lang = 'ro' WHERE id = ?", pid)
        res.check("румынский адрес стёрт, русский есть", _clinic(boss, address={"ro": "", "ru": "ул. Тест 1, Кахул"}),
                  "ok_set")
        d = _j(_wa(boss, aid))["data"]
        res.ok("RO без румынского адреса — русский адрес, предупреждения нет: «адреса нет» не зависит от языка",
               "\nAdresa: ул. Тест 1, Кахул\n" in d["text"]
               and _warns(boss, "2026-12-03", aid) == [None, None, None], d["text"])
        _sql(s, "UPDATE patients SET lang = 'ru' WHERE id = ?", pid)

        res.check("оба адреса стёрты", _clinic(boss, address={"ro": "", "ru": ""}), "ok_set")
        d = _j(_wa(boss, aid))["data"]
        res.check("без адреса: строки «Адрес» нет, телефон остаётся",
                  d["text"], "Здравствуйте! Clinica Test ждёт вас в четверг, 3 декабря, в 14:30.\n"
                             "Телефон: +373 60 000 000")
        warns = _warns(boss, "2026-12-03", aid)
        res.ok("без адреса: слово предупреждения — уже в карточке визита и в блоках канвы (дня и панели), "
               "окно знает его в момент открытия",
               len(set(warns)) == 1 and str(warns[0]).startswith("Mesajul pleacă fără adresa clinicii"), str(warns))
        tag = boss.get("/api/schedule/live?screen=panel&date=2026-12-03").header("X-DP-Hash")
        res.check("живой канал с предупреждением неподвижен: второй опрос — 204",
                  boss.get("/api/schedule/live?screen=panel&date=2026-12-03", {"X-DP-Hash": tag}).status, 204)
        _sql(s, "UPDATE patients SET lang = 'ro' WHERE id = ?", pid)
        res.check("клиника без слова в названии", _clinic(boss, name="Zâmbet Dent"), "ok_set")
        d = _j(_wa(boss, aid))["data"]
        res.ok("название без слова «clinic»: «la Clinica Zâmbet Dent», с диакритикой",
               d["text"].startswith("Bună ziua! Vă așteptăm la Clinica Zâmbet Dent joi, 3 decembrie"), d["text"])

        # ---- кому кнопка: то же правило, что у отметки звонка ----
        card = _j(boss.get("/api/schedule/day?date=2026-12-03"))["data"]["cards"][str(aid)]
        res.check("карточка той же записи — `callable`", card["callable"], True)
        res.check("регистратура текст получает", _wa(ana, aid).status, 200)
        r = _wa(med, aid)
        res.check("врач d3: чужая запись — `other_doctor`", (r.status, _j(r)["code"]), (403, "other_doctor"))
        mine = _visit(boss, "2026-12-03", "16:00", pid, doctor="d3")
        res.check("врач d3: своя запись — текст есть", _wa(med, mine).status, 200)

        now_v = _visit(boss, today, "18:00", pid)
        res.check("запись сегодня позже — текст есть", _wa(boss, now_v).status, 200)
        res.check("клиника снова без адреса", _clinic(boss, name="Zâmbet Dent", address={"ro": "", "ru": ""}), "ok_set")
        res.ok("у записи с кнопкой предупреждение есть", bool(_warns(boss, today, now_v)[0]))
        _status(boss, now_v, "waiting")
        res.check("пациент пришёл — кнопки нет, и предупреждения у записи нет: высоту окна оно не занимает",
                  _warns(boss, today, now_v), [None, None, None])
        r = _wa(boss, now_v)
        res.check("пациент уже пришёл — кнопки нет: `wa_closed` словами",
                  (r.status, _j(r)["code"], bool(_j(r)["text"])), (409, "wa_closed", True))
        _status(boss, aid, "cancelled")
        res.check("отменённой записи текста нет", (_wa(boss, aid).status, _j(_wa(boss, aid))["code"]),
                  (409, "wa_closed"))
        old = _visit(boss, "2026-11-27", "10:00", pid, done=False)
        res.check("вчерашней незакрытой записи текста нет",
                  (_wa(boss, old).status, _j(_wa(boss, old))["code"]), (409, "wa_closed"))
        res.check("несуществующий визит — `mv_gone`", _j(_wa(boss, 999999))["code"], "mv_gone")
        res.check("без входа — 401", Client(s.url).get(f"/api/schedule/appointments/{mine}/wa").status, 401)


if __name__ == "__main__":
    from harness import run
    sys.exit(run([("Следующий визит: блок окна, место, права", suite_block),
                  ("Текст для WhatsApp: языки, адрес, кому кнопка", suite_wa)]))
