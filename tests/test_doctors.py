"""Врачи: правят только `/api/doctors*` одними правилами; серверная форма — лишь `/admin/relink` главной."""
import colorsys
import json
import sqlite3
import urllib.parse

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bot"))

from app.core.visits import all_status_actions  # noqa: E402

from datetime import datetime, time  # noqa: E402

from harness import TZ, Client, Result, Server, clinic_today, new_patient  # noqa: E402

NO_KEY = {"ADMIN_KEY": ""}      # ветка PIN-файла — то, что получает клиника
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 120


def _j(r) -> dict:
    return json.loads(r.body)


def _cfg(s: Server) -> dict:
    return json.loads(s.clinic.read_text(encoding="utf-8"))


def _doc(s: Server, dk: str) -> dict:
    return next(d for d in _cfg(s)["doctors"] if d["id"] == dk)


def _svc(s: Server, sid: str) -> dict:
    return next(x for x in _cfg(s)["services"] if x["id"] == sid)


def _insert_appt(s: Server, pid: int, doctor: str, dk, starts: str,
                 status: str = "confirmed") -> None:
    """Строка записи мимо сервера — так выглядят и легаси-сироты (doctor_id
    NULL), и будущая бронь, которую нужно получить без формы. Сервер работает
    в WAL и увидит строку на следующем запросе."""
    con = sqlite3.connect(str(s.dir / "dental.db"))
    try:
        con.execute(
            "INSERT INTO appointments(patient_id, service, doctor, starts_at, status, "
            "source, created_at, doctor_id) VALUES(?, 'Consultație', ?, ?, ?, 'admin', "
            "'2026-01-10T08:05:00+00:00', ?)", (pid, doctor, starts, status, dk))
        con.commit()
    finally:
        con.close()


def suite_actions(res: Result) -> None:
    """Добавление врача, сброс цветов, перепривязка сирот — и их охрана правом
    (регистратура может, врач нет)."""
    with Server() as s:
        c = Client(s.url).login()
        r = c.post_json("/api/doctors", {"name": "Dr. Cinci", "spec": "Ortodonție"})
        res.check("новый врач — new_med", r.msg, "new_med")
        res.check("ответ называет его id", _j(r)["data"]["id"], "d5")
        d5 = _doc(s, "d5")
        res.check("id по счётчику — d5 (d1..d4 заняты)", d5["id"], "d5")
        res.check("специализация записана", d5.get("spec"), "Ortodonție")
        res.check("новый врач активен", d5.get("status"), "activ")
        res.check("счётчик seq.doctor = 5", _cfg(s).get("seq", {}).get("doctor"), 5)
        res.check("пустое имя — bad_med",
                  c.post_json("/api/doctors", {"name": "  "}).msg, "bad_med")
        res.check("тёзка (без учёта регистра) — dup_med",
                  c.post_json("/api/doctors", {"name": "dr. activ doi"}).msg, "dup_med")
        res.check("врачей по-прежнему пять", len(_cfg(s)["doctors"]), 5)

        # цвета: всем один и тот же → список предлагает сброс → сброс чистит
        for dk in ("d1", "d2", "d3", "d4", "d5"):
            c.post_json(f"/api/doctors/{dk}", {"name": _doc(s, dk)["name"],
                                              "color": "#112233",
                                              "status": _doc(s, dk).get("status", "activ")})
        res.check("одинаковый цвет у всех — список предлагает «Culori automate»",
                  _j(c.get("/api/doctors"))["data"]["same_color"], True)
        r = c.post_json("/api/doctors/colors", {})
        res.check("сброс цветов — ok_med", r.msg, "ok_med")
        res.ok("цвета сняты у всех", all("color" not in d for d in _cfg(s)["doctors"]),
               f"{[d.get('color') for d in _cfg(s)['doctors']]}")
        res.check("подсказка сброса исчезла",
                  _j(c.get("/api/doctors"))["data"]["same_color"], False)

        # перепривязка: сирота (старое имя, doctor_id NULL) → к врачу d2
        pid = new_patient(c, "Orfan Test", "060000111")
        _insert_appt(s, pid, "Dr. Vechi", None, "2026-12-01T08:00:00+00:00")
        r = c.post("/admin/relink", old_name="Dr. Vechi", dk="d2", back="/admin/all?date=2026-12-01")
        res.check("перепривязка — ok_set", r.msg, "ok_set")
        res.ok("возврат туда, откуда звали", r.location.startswith("/admin/all?date=2026-12-01"),
               r.location)
        con = sqlite3.connect(str(s.dir / "dental.db"))
        try:
            got = con.execute("SELECT doctor_id FROM appointments WHERE doctor = 'Dr. Vechi'"
                              ).fetchone()
        finally:
            con.close()
        res.check("сирота получил doctor_id", got[0] if got else None, "d2")
        r = c.post("/admin/relink", old_name="Dr. Vechi", dk="d9", back="/admin/all")
        res.ok("неизвестный врач — назад на панель без записи",
               r.status == 303 and r.location == "/admin", f"{r!r}")
        r = c.post("/admin/relink", old_name="Nimeni", dk="d2", back="http://evil/x")
        res.ok("чужой back не пускает наружу", r.location.startswith("/admin?"), r.location)

    with Server(env=NO_KEY) as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "3333"})
        boss.post_json("/api/settings/users", {"uid": "d2", "name": "Dr. Liviu",
                                              "role": "medic", "doctor_id": "d2",
                                              "pin": "2222"})
        ana = Client(s.url)
        ana.post("/admin/login", password="3333", next="/admin")
        res.check("регистратура добавляет врача",
                  ana.post_json("/api/doctors", {"name": "Dr. Sase"}).msg, "new_med")
        res.check("регистратура сбрасывает цвета",
                  ana.post_json("/api/doctors/colors", {}).msg, "ok_med")
        res.check("регистратура перепривязывает",
                  ana.post("/admin/relink", old_name="X", dk="d2").msg, "ok_set")
        med = Client(s.url)
        med.post("/admin/login", password="2222", next="/admin")
        for path, body in (("/api/doctors", {"name": "Dr. Hack"}),
                           ("/api/doctors/colors", {})):
            r = med.post_json(path, body)
            res.ok(f"врачу закрыт POST {path}", r.status == 403 and r.msg == "no_access",
                   f"{r!r}")
        r = med.post("/admin/relink", old_name="X", dk="d2")
        res.ok("врачу закрыт POST /admin/relink", r.status == 303 and r.msg == "no_access",
               f"{r!r}")
        # форм старых страниц нет ни у кого
        for path, kw in (("/admin/medici/add", {"name": "Dr. Hack"}),
                         ("/admin/medici/colors", {}),
                         ("/admin/doctor-card/d2/save", {"name": "Dr. Hack"}),
                         ("/admin/doctor-card/d2/services", {"svc": "consult"}),
                         ("/admin/doctor-card/d2/photo/del", {})):
            res.ok(f"старой формы {path} нет", boss.post(path, **kw).status in (404, 405),
                   "форма жива")


def suite_api(res: Result) -> None:
    """JSON API врачей: те же правила и коды, что у форм, плюс форма ответа."""
    with Server() as s:
        c = Client(s.url).login()
        res.check("без входа — 401", Client(s.url).get("/api/doctors").status, 401)

        d = _j(c.get("/api/doctors"))["data"]
        names = [x["id"] for x in d["doctors"]]
        res.check("список: четыре врача в порядке профиля", names, ["d1", "d2", "d3", "d4"])
        d1 = d["doctors"][0]
        res.ok("архивный помечен", d1["archived"] and d1["status"] == "arhivat", f"{d1}")
        d2 = d["doctors"][1]
        res.check("имя", d2["name"], "Dr. Activ Doi")
        res.check("специализация", d2["spec"], "Chirurgie")
        res.ok("цифры за 30 дней", set(d2["stats"]) == {"n", "pct", "noshow"}, f"{d2['stats']}")
        res.ok("цвет, инициалы, часы", d2["color"].startswith("#") and d2["initials"]
               and d2["hours"], f"{d2}")
        res.check("фото нет — пустая строка", d2["photo"], "")
        res.check("подписи состояний — с сервера", set(d["states"]),
                  {"activ", "concediu", "arhivat"})
        res.check("цвета не одинаковые", d["same_color"], False)

        r = c.post_json("/api/doctors", {"name": "Dr. Cinci", "spec": "Orto"})
        res.check("добавление — 200", r.status, 200)
        res.check("код new_med", _j(r)["code"], "new_med")
        res.check("id нового — d5", _j(r)["data"]["id"], "d5")
        res.check("файл: пять врачей", len(_cfg(s)["doctors"]), 5)
        r = c.post_json("/api/doctors", {"name": " "})
        res.ok("пустое имя — 422 bad_med, поле name",
               r.status == 422 and _j(r)["code"] == "bad_med" and _j(r).get("field") == "name",
               r.body)
        r = c.post_json("/api/doctors", {"name": "DR. CINCI"})
        res.ok("тёзка — 409 dup_med с текстом", r.status == 409 and _j(r)["code"] == "dup_med"
               and "unic" in _j(r)["text"], r.body)

        r = c.get("/api/doctors/d2")
        res.check("фиша — 200", r.status, 200)
        card = _j(r)["data"]
        res.check("фиша: имя", card["name"], "Dr. Activ Doi")
        res.ok("фиша: автоцвет и цвет палитры", card["auto_color"] and card["color"].startswith("#"),
               f"{card['color']} {card['auto_color']}")
        res.ok("фиша: часы «как у клиники»", card["work_from"] is None and card["work_to"] is None,
               f"{card['work_from']}")
        res.check("фиша: диапазон часов из констант", card["hours"], {"min": 7, "max": 21})
        res.check("фиша: неделя из 7 ячеек", len(card["week"]), 7)
        res.check("фиша: первая ячейка — Azi", card["week"][0]["label"], "Azi")
        res.ok("фиша: ячейка знает дату и открыт ли день",
               set(card["week"][0]) == {"date", "label", "dm", "count", "open"}, f"{card['week'][0]}")
        res.check("фиша: сегодня пусто", card["today"], [])
        # кнопки исхода — ТА ЖЕ матрица, что у списка дня: своя копия разошлась бы с журналом
        # молча — закрытая запись теряла бы кнопку возврата в одном месте и хранила в другом
        res.check("фиша: матрица кнопок — из core.visits",
                  card["actions"], all_status_actions())
        res.check("фиша: у заметки СВОЯ матрица",
                  card["note_actions"], all_status_actions(is_note=True))
        res.ok("у завершённой записи ровно одна кнопка — возврат, и он спрашивает",
               [b["to"] for b in card["actions"]["done"]] == ["confirmed"]
               and card["actions"]["done"][0]["confirm"], f"{card['actions']['done']}")

        # --- исход из фиши врача идёт ЖУРНАЛЬНЫМ маршрутом: состояние визита меняет одно место,
        # второй адрес под `/doctors/` был бы вторым владельцем правила ---
        day = clinic_today().isoformat()
        # час брони — ОДНОЙ константой на бронь и на ожидание «будущих» ниже: копии разошлись бы молча
        book_at = time(9, 0)
        c.post_json("/api/schedule/appointments", {"date": day,
                                                  "time": book_at.strftime("%H:%M"),
                                                  "doctor": "d2", "service": "consult",
                                                  "name": "Medic Card Unu", "phone": "069000031"})
        row = _j(c.get("/api/doctors/d2"))["data"]["today"][0]
        res.check("запись видна в сегодняшнем списке врача", row["status"], "confirmed")
        aid = row["id"]
        # контраст обязателен: без него проверка зелена и у маршрута,
        # который данных не отдаёт НИКОМУ, — а день на них живёт
        med_ok = c.post_json(
            f"/api/schedule/appointments/{aid}/status?screen=med", {"to": "waiting"})
        day_ok = c.post_json(
            f"/api/schedule/appointments/{aid}/status?date={day}", {"to": "arrived"})
        res.check("фише врача — код без состояния, дню — свежий день",
                  (med_ok.status, "data" in _j(med_ok),
                   day_ok.status, "data" in _j(day_ok)),
                  (200, False, 200, True))
        res.check("исход действительно применился",
                  _j(c.get("/api/doctors/d2"))["data"]["today"][0]["status"], "arrived")
        svc = {x["id"]: x for x in card["services"]}
        res.ok("фиша: consult у всех, hygiene не у d2",
               svc["consult"]["checked"] and svc["consult"]["note"] == "toți medicii"
               and not svc["hygiene"]["checked"] and svc["hygiene"]["note"] == "1 medic", f"{svc}")
        res.ok("фиша: состояния с подписью и подсказкой",
               card["states"]["concediu"]["label"] == "În concediu"
               and card["states"]["concediu"]["hint"], f"{card['states']}")
        res.check("фиша: будущих записей нет", card["future"], 0)
        # d2 — единственный АКТИВНЫЙ врач у «pain» (d1 в архиве) и «long»:
        # фиша предупреждает заранее, тем же текстом, что старая страница
        res.ok("фиша: предупреждение «если станет неактивен» — текст сервера",
               card["warning"].startswith("Atenție")
               and "Durere acută" in card["warning"] and "Tratament lung" in card["warning"],
               card["warning"])
        res.check("неизвестный врач — 404", c.get("/api/doctors/d9").status, 404)

        # ---- сохранение: те же правила, что у формы ----
        body = {"name": "Dr. Doi Nou", "spec": "Chirurgie", "room": "3", "phone": "101",
                "email": "doi@x.md", "color": "#123456", "auto_color": False,
                "work_from": 9, "work_to": 15, "status": "activ"}
        r = c.post_json("/api/doctors/d2", body)
        res.check("сохранение — 200", r.status, 200)
        res.check("код ok_med", _j(r)["code"], "ok_med")
        card = _j(r)["data"]
        res.ok("ответ несёт свежую фишу", card["name"] == "Dr. Doi Nou" and card["room"] == "3"
               and card["work_from"] == 9 and card["work_to"] == 15
               and card["color"] == "#123456" and not card["auto_color"], f"{card}")
        f = _doc(s, "d2")
        res.ok("файл: поля записаны", f["name"] == "Dr. Doi Nou" and f["email"] == "doi@x.md"
               and f["work_from"] == 9 and f["color"] == "#123456", f"{f}")
        res.ok("страница фиши видит новое имя (один файл)",
               "Dr. Doi Nou" in c.get("/admin/doctor-card/d2").body, "подпись фиши отстала")
        before = s.clinic.read_bytes()
        c.post_json("/api/doctors/d2", body)
        res.ok("повторный POST того же тела тождествен", s.clinic.read_bytes() == before,
               "файл изменился без правки")
        r = c.post_json("/api/doctors/d2", {**body, "auto_color": True})
        res.ok("автоцвет снимает свой цвет", _j(r)["data"]["auto_color"]
               and "color" not in _doc(s, "d2"), f"{_doc(s, 'd2').get('color')}")
        r = c.post_json("/api/doctors/d2", {**body, "name": "dr. activ trei"})
        res.ok("тёзка — 409 dup_med", r.status == 409 and _j(r)["code"] == "dup_med", r.body)
        r = c.post_json("/api/doctors/d2", {**body, "work_from": 12, "work_to": 10})
        res.ok("часы задом наперёд — 422 bad_med", r.status == 422 and _j(r)["code"] == "bad_med",
               r.body)
        r = c.post_json("/api/doctors/d2", {**body, "color": "red"})
        res.ok("цвет не hex — 422", r.status == 422, r.body)
        r = c.post_json("/api/doctors/d2", {**body, "name": ""})
        res.ok("пустое имя — 422, поле name", r.status == 422 and _j(r).get("field") == "name",
               r.body)
        res.check("отказы файл не тронули", _doc(s, "d2")["name"], "Dr. Doi Nou")
        r = c.post_json("/api/doctors/d2", {**body, "status": "concediu"})
        res.check("в отпуск — ok", _j(r)["code"], "ok_med")
        res.check("статус в файле", _doc(s, "d2")["status"], "concediu")
        r = c.post_json("/api/doctors/d3", {"name": "Dr. Activ Trei", "status": "concediu"})
        res.check("второй в отпуск — ok", _j(r)["code"], "ok_med")
        r = c.post_json("/api/doctors/d5", {"name": "Dr. Cinci", "status": "concediu"})
        res.check("третий в отпуск — ok", _j(r)["code"], "ok_med")
        r = c.post_json("/api/doctors/d4", {"name": "Dr. Activ Patru", "status": "concediu"})
        res.ok("последний активный в отпуск нельзя — 409 last_med",
               r.status == 409 and _j(r)["code"] == "last_med", r.body)
        card = _j(c.get("/api/doctors/d2"))["data"]
        res.ok("фиша отпускника предупреждает об услугах без врача",
               "Tratament lung" in card["warning"] and "nu pot fi programate" in card["warning"],
               card["warning"])
        c.post_json("/api/doctors/d2", {**body, "status": "activ"})
        pid = new_patient(c, "Viitor Test", "060000222")
        _insert_appt(s, pid, "Dr. Doi Nou", "d2", "2099-01-10T08:00:00+00:00")
        r = c.post_json("/api/doctors/d2", {**body, "status": "arhivat"})
        res.ok("в архив с будущей записью нельзя — 409 arch_busy",
               r.status == 409 and _j(r)["code"] == "arch_busy", r.body)
        # бронь «сегодня в book_at» выше тоже ЖИВАЯ: впереди, пока час по Кишинёву не наступил; ожидание —
        # по часам клиники ДВАЖДЫ, до и после запроса: «сейчас» сервера где-то между
        booked = datetime.combine(clinic_today(), book_at, tzinfo=TZ)
        before = datetime.now(TZ)
        got = _j(c.get("/api/doctors/d2"))["data"]["future"]
        after = datetime.now(TZ)
        expected = {1 + (1 if booked >= t else 0) for t in (before, after)}
        res.ok("фиша считает будущие", got in expected,
               f"получено {got}, ожидалось {sorted(expected)} "
               f"(сегодняшняя бронь {'ещё впереди' if booked >= after else 'уже прошла'})")

        # ---- услуги ----
        r = c.post_json("/api/doctors/d3/services", {"services": ["hygiene"]})
        res.check("услуги d3 — только hygiene: ok_svc_med", _j(r)["code"], "ok_svc_med")
        res.ok("consult материализован без d3",
               sorted(_svc(s, "consult")["docs"]) == ["d1", "d2", "d4", "d5"],
               f"{_svc(s, 'consult').get('docs')}")
        res.ok("ответ несёт свежие галочки",
               not next(x for x in _j(r)["data"]["services"] if x["id"] == "consult")["checked"],
               r.body[:200])
        r = c.post_json("/api/doctors/d3/services", {"services": ["consult"]})
        res.ok("снять себя с услуги, где ты последний, — 409 svc_empty",
               r.status == 409 and _j(r)["code"] == "svc_empty", r.body)
        r = c.post_json("/api/doctors/d3/services", {"services": "hygiene"})
        res.check("не список — 422", r.status, 422)

        # ---- фото ----
        r = c.post_file("/api/doctors/d2/photo", "file", "a.png", PNG)
        res.check("фото PNG — 200", r.status, 200)
        res.ok("код ok_photo и адрес фото", _j(r)["code"] == "ok_photo"
               and _j(r)["data"]["photo"].startswith("/admin/doctor-photo/d2?v="), r.body)
        res.ok("файл фото в профиле", _doc(s, "d2").get("photo", "").startswith("d2_"),
               f"{_doc(s, 'd2').get('photo')}")
        r = c.get("/admin/doctor-photo/d2")
        res.ok("фото отдаётся", r.status == 200 and r.raw[:8] == PNG[:8], f"код {r.status}")
        res.ok("список показывает фото", _j(c.get("/api/doctors"))["data"]["doctors"][1]["photo"] != "",
               "фото нет в списке")
        r = c.post_file("/api/doctors/d2/photo", "file", "x.png", b"not an image at all")
        res.ok("мусор — 422 bad_photo", r.status == 422 and _j(r)["code"] == "bad_photo", r.body)
        r = c.post_json("/api/doctors/d2/photo/delete", {})
        res.ok("удаление — ok_med, фото пусто", _j(r)["code"] == "ok_med"
               and _j(r)["data"]["photo"] == "", r.body)
        res.check("фото снято из профиля", _doc(s, "d2").get("photo", ""), "")

        # ---- цвета ----
        for dk in ("d1", "d2", "d3", "d4", "d5"):
            c.post_json(f"/api/doctors/{dk}", {"name": _doc(s, dk)["name"],
                                              "color": "#112233",
                                              "status": _doc(s, dk).get("status", "activ")})
        res.check("одинаковые цвета видны списку", _j(c.get("/api/doctors"))["data"]["same_color"], True)
        r = c.post_json("/api/doctors/colors", {})
        res.check("сброс — ok_med", _j(r)["code"], "ok_med")
        res.check("после сброса — не одинаковые", _j(c.get("/api/doctors"))["data"]["same_color"], False)

    with Server(env=NO_KEY) as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "3333"})
        boss.post_json("/api/settings/users", {"uid": "d2", "name": "Dr. Liviu",
                                              "role": "medic", "doctor_id": "d2",
                                              "pin": "2222"})
        ana = Client(s.url)
        ana.post("/admin/login", password="3333", next="/admin")
        res.check("регистратуре API врачей открыт", ana.get("/api/doctors").status, 200)
        med = Client(s.url)
        med.post("/admin/login", password="2222", next="/admin")
        r = med.get("/api/doctors")
        res.ok("врачу закрыт — 403 no_access", r.status == 403 and _j(r)["code"] == "no_access",
               r.body)
        res.check("врачу закрыт и POST", med.post_json("/api/doctors/d2", {"name": "X"}).status, 403)


# Палитра до замены жёлтого и красного: цвет врача без выбора зависит от места, и сменой
# всей палитры перекрасились бы все такие врачи клиники.
_HUES_BEFORE = ["#10B981", "#3B82F6", "#8B5CF6", "#F59E0B", "#DC2626", "#0891B2", "#6366F1", "#DB2777"]
_SWAPPED = (3, 4)


def suite_rename(res: Result) -> None:
    """Врача переименовали — в «Pacienți» он один: под новым именем все его пациенты, прежнего имени нет."""
    with Server() as s:
        c = Client(s.url).login()
        old, new = "Dr. Activ Doi", "Dr. Doi Rusu"
        seen = new_patient(c, "Ion Vizitat", "069100201")
        own = new_patient(c, "Ana Curanta", "069100202", primary_doctor=old)
        gone = new_patient(c, "Petru Vechi", "069100203")
        starts = f"{clinic_today().isoformat()}T07:00:00+00:00"
        _insert_appt(s, seen, old, "d2", starts)
        _insert_appt(s, gone, "Dr. Plecat", "d77", starts)

        def ids(med: str) -> list[int]:
            return sorted(r["id"] for r in _j(c.get("/api/patients?med=" + urllib.parse.quote(med)))["data"]["rows"])

        res.check("якорь: до переименования оба — его", ids(old), sorted([seen, own]))
        res.check("переименован", c.post_json("/api/doctors/d2", {"name": new, "status": "activ"}).status, 200)
        res.check("под новым именем — те же пациенты", ids(new), sorted([seen, own]))
        res.check("под прежним — никого", ids(old), [])
        names = _j(c.get("/api/patients/summary"))["data"]["doctors"]
        res.ok("в фильтре врач один", new in names and old not in names, f"{names}")
        row = {r["id"]: r["doctor"] for r in _j(c.get("/api/patients"))["data"]["rows"]}
        res.check("колонка «Medic»", (row[seen], row[own]), (new, new))
        html = _j(c.get(f"/api/patients/{seen}/peek"))["data"]["html"]
        res.ok("строка врача в карточке-сводке", f"</span>{new}</div>" in html, html)
        res.check("врач вне профиля остаётся со своим именем", ids("Dr. Plecat"), [gone])


def suite_services_touched(res: Result) -> None:
    """Услуги врача: экран сообщает тронутое; услуга, которой он не показывал, остаётся как была."""
    with Server() as s:
        c = Client(s.url).login()
        rows = _j(c.get("/api/doctors/d2"))["data"]["services"]
        shown = [x["id"] for x in rows if x["checked"]]
        rest = [x["id"] for x in rows]
        res.ok("якорь: услуга «toți medicii» на экране есть", "consult" in shown, f"{rows}")
        # экран открыт до появления «consult»: он о ней не знает и в списке не называет
        old_tab = [i for i in shown if i != "consult"]
        pick = next(i for i in rest if i != "consult" and i not in shown)
        r = c.post_json("/api/doctors/d2/services", {"services": [*old_tab, pick], "touched": [pick]})
        res.check("записано", (r.status, r.msg), (200, "ok_svc_med"))
        res.ok("непоказанная услуга не тронута", not _svc(s, "consult").get("docs"), f"{_svc(s, 'consult')}")
        res.ok("отмеченная — у врача", "d2" in _svc(s, pick)["docs"], f"{_svc(s, pick)}")
        r = c.post_json("/api/doctors/d2/services", {"services": old_tab, "touched": [pick]})
        res.ok("снятая тронутая снята", r.status == 200 and "d2" not in (_svc(s, pick).get("docs") or []), r.body)
        r = c.post_json("/api/doctors/d2/services", {"services": old_tab})
        res.ok("старая вкладка без «touched» — список целиком, как раньше",
               r.status == 200 and "d2" not in (_svc(s, "consult").get("docs") or ["d2"]), r.body)
        res.check("«touched» не список — отказ",
                  c.post_json("/api/doctors/d2/services", {"services": old_tab, "touched": "consult"}).status, 422)


def _hue_deg(hexv: str) -> float:
    r, g, b = (int(hexv[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)[0] * 360


def suite_auto_palette(res: Result) -> None:
    """Цвет врача без выбора: сменились только места жёлтого и красного, ни один не тёплый."""
    from app import engine as eng
    from app.core import visits
    n = len(_HUES_BEFORE)
    keys = [f"p{i}" for i in range(2 * n)]
    saved = eng.DOCTORS, eng.DOCTOR_META
    eng.DOCTORS, eng.DOCTOR_META = {k: k for k in keys}, {}
    try:
        hues = [visits._doc_hue(k) for k in keys]
    finally:
        eng.DOCTORS, eng.DOCTOR_META = saved
    kept = [i + 1 for i, h in enumerate(hues) if i % n not in _SWAPPED and h != _HUES_BEFORE[i % n]]
    res.ok("у врачей не на 4-м, 5-м (12-м, 13-м) месте цвет прежний", not kept, f"сменился у мест {kept}")
    same = [i + 1 for i in _SWAPPED if hues[i] == _HUES_BEFORE[i]]
    res.ok("на 4-м и 5-м месте цвет новый", not same, f"прежний у мест {same}: {hues[:n]}")
    warm = [h for h in hues[:n] if not 65 < _hue_deg(h) < 345]
    res.ok("ни красного, ни жёлтого: оттенок вне 345°–65°", not warm, f"тёплые: {warm}")
    res.ok("восемь цветов различны", len(set(hues[:n])) == n, f"{hues[:n]}")
    res.check("второй круг повторяет первый", hues[n:], hues[:n])


def suite_switch(res: Result) -> None:
    """Экраны врачей — узел React: параметры экрана атрибутом, право стоит и на странице."""
    with Server() as s:
        c = Client(s.url).login()
        res.ok("без флага — тоже React (старого списка нет)",
               '<div id="root" data-screen="doctors_list"' in c.get("/admin/medici").body,
               "узла нет")
        res.ok("без флага — тоже React (старой фиши нет)",
               'data-screen="doctor_card"' in c.get("/admin/doctor-card/d2").body, "узла нет")

    s = Server()
    with s:
        c = Client(s.url).login()
        page = c.get("/admin/medici").body
        res.ok("список: узел React", '<div id="root" data-screen="doctors_list"' in page,
               "узла нет")
        # модель оболочки приезжает ИНЛАЙНОМ тем же узлом — оболочка,
        # ждущая fetch, рисовала бы пустой сайдбар на первом кадре
        res.ok("список: модель оболочки на узле", 'data-shell="' in page, "модели нет")
        # негативный сторож: сервер каркас НЕ печатает — иначе на экране два сайдбара,
        # и увидеть это можно только глазами
        res.ok("список: серверного каркаса нет", "<aside" not in page
               and 'class="top"' not in page, "две оболочки разом")
        # подпись раздела печатает сам экран — сервер отдаёт пустую
        res.ok("список: рамка (подпись раздела и бандл)",
               "medicii clinicii" not in page and "/static/js/bundle.js?v=" in page, "рамка потеряна")
        res.ok("список: старой разметки нет", "class='medgrid'" not in page, "две разметки")
        res.ok("список: не внутри #live", 'id="live"' not in page, "живой кусок на экране React")
        page = c.get("/admin/doctor-card/d2").body
        res.ok("фиша: узел React с параметром dk",
               'data-screen="doctor_card"' in page and 'data-params="{&quot;dk&quot;: &quot;d2&quot;}"' in page,
               page[page.find("id=\"root\""):page.find("id=\"root\"") + 120])
        res.ok("фиша: подпись с именем врача", "fișa medicului · Dr. Activ Doi" in page, "подписи нет")
        res.ok("фиша: неизвестный врач по-прежнему ведёт в список",
               c.get("/admin/doctor-card/d9").location == "/admin/medici", "иначе")
        res.ok("?msg= на React-странице — плашка сервера",
               "dp_toast" in c.get("/admin/medici?msg=ok_med").body, "плашки нет")
        r = c.post_json("/api/doctors", {"name": "Dr. Flag"})
        res.check("врач добавляется через API", r.msg, "new_med")
        r = c.post_json("/api/doctors/d5", {"name": "Dr. Flag", "status": "activ"})
        res.check("врач правится через API", r.status, 200)

    s = Server()
    s.extra_env = dict(NO_KEY)
    with s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "d2", "name": "Dr. Liviu",
                                              "role": "medic", "doctor_id": "d2",
                                              "pin": "2222"})
        med = Client(s.url)
        med.post("/admin/login", password="2222", next="/admin")
        for path in ("/admin/medici", "/admin/doctor-card/d2"):
            r = med.get(path)
            res.ok(f"врачу React-страница {path} закрыта, как и старая",
                   r.status == 303 and r.msg == "no_access", f"{r!r}")
