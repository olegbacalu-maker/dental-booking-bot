"""JSON API журнала: неделя, день «Programări», живой канал панели, команды — буквально на известном засеве."""
import json
import pathlib
import sqlite3
import sys
import time
from datetime import datetime, timedelta

from harness import (TZ, Client, Clock, Result, Server, add_appt, appt_id, clinic_now, clinic_today,
                     day_model, old_status, panel_live, said_late, shell_model)

# правило сведения рисков (`core.risks`) проверяется и чистым вызовом
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bot"))

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 64

# Сокращения дней недели — те же, что у движка (`engine.RO_DOW`): подпись дня
# в шапке «Jo 24.09.2026» строит сервер, и здесь она проверяется буквально.
_DOW = ("Lu", "Ma", "Mi", "Jo", "Vi", "Sâ", "Du")


def _j(r) -> dict:
    return json.loads(r.body)


def _label(day: str) -> str:
    """Подпись дня так, как её обязан построить сервер (`day.day_title`)."""
    d = datetime.strptime(day, "%Y-%m-%d").date()
    return f"{_DOW[d.weekday()]} {d.strftime('%d.%m')}.{d.year}"


def _seed(s: Server, c: Client, monday):
    """Неделя с записью, заметкой стойки, неявкой и отменой."""
    d = lambda i: (monday + timedelta(days=i)).isoformat()  # noqa: E731
    c.post_json("/api/schedule/appointments", {"date": d(1), "time": "09:00", "doctor": "d2",
                                              "service": "consult", "name": "Ion Popa",
                                              "phone": "069120120"})
    c.post_json("/api/schedule/appointments", {"date": d(1), "time": "10:30", "doctor": "d3",
                                              "service": "pain", "name": "Maria Rusu",
                                              "phone": "069120121"})
    c.post_json("/api/schedule/notes", {"date": d(1), "time": "12:00", "doctor": "d2",
                                       "text": "Livrare materiale"})
    c.post_json("/api/schedule/appointments", {"date": d(3), "time": "16:00", "doctor": "d2",
                                              "service": "hygiene", "name": "Vasile Lupu",
                                              "phone": "069120122"})
    old_status(s, appt_id(c, d(1), "Ion Popa"), "noshow")
    return d


def suite_api(res: Result) -> None:
    """Неделя данными: состав, дни, счётчики, чипы, цвета — и охрана маршрута."""
    with Server() as s:
        res.check("без входа — 401",
                  Client(s.url).get("/api/schedule/week").status, 401)
        c = Client(s.url).login()
        monday = clinic_today() + timedelta(days=7 - clinic_today().weekday())
        d = _seed(s, c, monday)

        j = _j(c.get(f"/api/schedule/week?date={d(1)}"))["data"]
        # `notice` — подсказка учётке без врача: у полного журнала null, но ключ в составе всегда
        res.check("состав", sorted(j),
                  sorted(["monday", "sunday", "prev", "next", "span", "total",
                          "days", "day", "notice", "minical"]))
        wcells = {x["date"]: x for w in j["minical"]["weeks"] for x in w}
        res.check("календарь недели: день месяца открывает свою неделю, выбран день адреса",
                  (wcells[d(1)]["href"], wcells[d(1)]["selected"],
                   j["minical"]["next"]["href"].split("?")[0]),
                  (f"/admin/week?date={d(1)}", True, "/admin/week"))
        res.check("границы недели и соседние недели",
                  (j["monday"], j["sunday"], j["prev"], j["next"], j["day"]),
                  (monday.isoformat(), d(6),
                   (monday - timedelta(days=7)).isoformat(),
                   (monday + timedelta(days=7)).isoformat(), d(1)))
        res.check("диапазон словами — для шапки экрана", j["span"],
                  f"{monday.strftime('%d.%m')} – "
                  f"{(monday + timedelta(days=6)).strftime('%d.%m.%Y')}")
        # датами, а не числом: закрытый день без записей выпадает, и «столько же колонок» не
        # доказывает совпадения; у фикстуры открыты все семь
        res.check("дни: все семь, датами и по порядку",
                  [x["date"] for x in j["days"]], [d(i) for i in range(7)])
        res.check("счётчики дней — пациенты, без заметки",
                  [x["count"] for x in j["days"]], [0, 2, 0, 1, 0, 0, 0])
        res.check("подписи дней — сокращения по-румынски, с понедельника",
                  [x["label"] for x in j["days"]], list(_DOW))
        res.check("«сегодня» на будущей неделе не отмечено",
                  [x["today"] for x in j["days"]], [False] * 7)
        res.check("итог недели — сумма пациентов", j["total"], 3)

        tue = next(x for x in j["days"] if x["date"] == d(1))
        res.check("во вторнике три чипа: две записи и заметка",
                  [x["kind"] for x in tue["items"]], ["appt", "appt", "note"])
        res.check("чип записи: час, имя, услуга",
                  [(x["time"], x["name"], x["service"]) for x in tue["items"]
                   if x["kind"] == "appt"],
                  [("09:00", "Ion Popa", "Consultație"),
                   ("10:30", "Maria Rusu", "Durere acută")])
        res.check("заметка стойки — своим видом и без имени пациента",
                  [x for x in tue["items"] if x["kind"] == "note"],
                  [{"kind": "note", "time": "12:00", "text_cut": "Livrare materiale"}])
        res.ok("цвет приезжает переменной темы, а не хексом",
               all(x["bg"].startswith("var(--") and x["bar"].startswith("var(--")
                   for x in tue["items"] if x["kind"] == "appt"),
               "в JSON зашитый цвет — он останется зелёным на синей теме")
        res.check("неявка помечена",
                  [x["noshow"] for x in tue["items"] if x["kind"] == "appt"], [True, False])
        res.ok("цвет неявки — красный",
               next(x for x in tue["items"] if x.get("noshow"))["bg"] == "var(--red-soft)",
               "неявка не покраснела")

        # отмена: запись исчезает и из чипов, и из счётчика
        aid = next(x["id"] for x in tue["items"] if x["kind"] == "appt" and not x["noshow"])
        c.post_json(f"/api/schedule/appointments/{aid}/status", {"to": "cancelled"})
        j2 = _j(c.get(f"/api/schedule/week?date={d(1)}"))["data"]
        tue2 = next(x for x in j2["days"] if x["date"] == d(1))
        res.check("отменённая запись ушла и из списка, и из счётчика",
                  ([x["kind"] for x in tue2["items"]], tue2["count"]),
                  (["appt", "note"], 1))

        # любая дата недели даёт ту же неделю, кривая — текущую
        res.check("любой день недели открывает ту же неделю",
                  _j(c.get(f"/api/schedule/week?date={d(4)}"))["data"]["monday"],
                  monday.isoformat())
        res.check("кривая дата — текущая неделя, а не отказ",
                  _j(c.get("/api/schedule/week?date=2026-13-99"))["data"]["monday"],
                  (clinic_today() - timedelta(days=clinic_today().weekday())).isoformat())


def _node_params(page: str) -> dict:
    if 'data-params="' not in page:
        return {}
    return json.loads(page.split('data-params="', 1)[1].split('"', 1)[0]
                      .replace("&quot;", '"'))


def suite_switch(res: Result) -> None:
    """Неделя — узел React с датой параметром, раздел «Programări»."""
    with Server() as s:
        c = Client(s.url).login()
        monday = clinic_today() + timedelta(days=7 - clinic_today().weekday())
        page = c.get(f"/admin/week?date={monday.isoformat()}").body
        res.ok("узел React на месте",
               '<div id="root" data-screen="schedule_week"' in page
               and "/static/js/bundle.js?v=" in page, "узла нет")
        res.check("дата экрана — параметром узла",
                  _node_params(page), {"date": monday.isoformat()})
        shell = shell_model(page)
        res.check("неделя — раздел «Programări»",
                  (shell["nav"]["active"], shell["frame"]["title"]),
                  ("prog", "Programări"))
        res.check("без входа закрыта", Client(s.url).get("/admin/week").status, 303)


# --- день «Programări» данными -----------------------------------------------


def _seed_full(s: Server, c: Client, day: str) -> None:
    """День, задевающий каждое правило дня: два врача, длинный визит, неявка, отмена, заметка стойки."""
    c.post_json("/api/schedule/appointments", {"date": day, "time": "09:00", "doctor": "d2",
                                              "service": "consult", "name": "Ion Popa",
                                              "phone": "069170170"})
    c.post_json("/api/schedule/appointments", {"date": day, "time": "10:00", "doctor": "d3",
                                              "service": "pain", "name": "Maria Rusu",
                                              "phone": "069170171"})
    c.post_json("/api/schedule/appointments", {"date": day, "time": "11:00", "doctor": "d2",
                                              "service": "long", "name": "Vasile Lupu",
                                              "phone": "069170172"})
    c.post_json("/api/schedule/appointments", {"date": day, "time": "12:30", "doctor": "d2",
                                              "service": "consult", "name": "Ana Gheorghiu",
                                              "phone": "069170173"})
    c.post_json("/api/schedule/notes", {"date": day, "time": "15:00", "doctor": "d2",
                                       "text": "Livrare materiale"})
    old_status(s, appt_id(c, day, "Ion Popa"), "noshow")
    c.post_json(f"/api/schedule/appointments/{appt_id(c, day, 'Maria Rusu')}/status",
                {"to": "cancelled"})


def _blocks(canvas: dict) -> list:
    return [b for col in canvas["columns"] for b in col["blocks"]]


def suite_day_parity(res: Result) -> None:
    """День «Programări»: шапка, врачи, канва — у общего дня и у дня врача."""
    with Server() as s:
        res.check("без входа — 401",
                  Client(s.url).get("/api/schedule/day").status, 401)
        c = Client(s.url).login()
        day = (clinic_today() + timedelta(days=3)).isoformat()
        _seed_full(s, c, day)
        m = day_model(c, day)

        res.check("врачи дня: активные справочника, с подписью",
                  [(x["id"], x["name"], x["spec"]) for x in m["doctors"]],
                  [("d2", "Dr. Activ Doi", "Chirurgie"), ("d3", "Dr. Activ Trei", "Igienă"),
                   ("d4", "Dr. Activ Patru", "Protetică")])
        res.check("подпись дня — сокращение дня недели и полная дата",
                  m["day_label"], _label(day))
        canvas_panel = _j(c.get(f"/api/schedule/live?screen=panel&date={day}"))["data"]["canvas"]
        res.ok("канва общего дня — та же, что у панели этого дня",
               m["canvas"] == canvas_panel,
               f"колонки {[x['id'] for x in m['canvas'].get('columns', [])]} против "
               f"{[x['id'] for x in canvas_panel.get('columns', [])]}")
        visits = [b for b in _blocks(canvas_panel) if b["kind"] == "appt"]
        res.ok("засев: на канве панели визиты, и у каждого фиша", len(visits) >= 2 and all(b["pid"] for b in visits),
               f"{[(b['name'], b['pid']) for b in visits]}")
        # сканов, плана и анкеты в засеве нет: ждут Acord 195 и опросник, согласие к плану не нужно
        res.check("карандаш на главной и «Programări»: блок визита с фишей несёт неподписанные бланки",
                  {b["name"]: [(d_["key"], d_["state"]) for d_ in b.get("docs", [])] for b in visits},
                  {b["name"]: [("acord195", "none"), ("chestionar", "none")] for b in visits})
        res.ok("у заметки стойки бланков нет",
               all("docs" not in b for b in _blocks(canvas_panel) if b["kind"] == "note"), "docs у заметки")
        d2_ids = sorted(b["id"] for x in canvas_panel["columns"] if x["id"] == "d2"
                        for b in x["blocks"])
        one = day_model(c, day, doctor="d2")["canvas"]
        res.ok("у врача d2 в этом дне есть записи — иначе проверка ниже пустая",
               len(d2_ids) >= 2, f"{d2_ids}")
        res.check("у дня врача в канве — только его колонка, с его записями",
                  ([x["id"] for x in one["columns"]],
                   sorted(b["id"] for b in one["columns"][0]["blocks"]) if one["columns"] else []),
                  (["d2"], d2_ids))
        res.ok("колонки «Sursă» нет (бот удалён)", "source_col" not in m, "поле source_col вернулось")

        blocks = _blocks(m["canvas"])
        noshow = next(b for b in blocks if b.get("status") == "noshow")
        res.check("неявка на канве — своим словом и красным",
                  (noshow["name"], noshow["status_label"], noshow["bg"]),
                  ("Ion Popa", "nu a venit", "var(--red-soft)"))
        note = next(b for b in blocks if b["kind"] == "note")
        res.check("заметка стойки — своим видом и текстом",
                  (note["kind"], note["text"]), ("note", "Livrare materiale"))
        res.check("отменённая запись не на канве, но в «Lista zilei» и в карточках",
                  ("Maria Rusu" in [b.get("name") for b in blocks],
                   [r["status"] for r in m["list"] if r["name"] == "Maria Rusu"],
                   str(appt_id(c, day, "Maria Rusu")) in m["cards"]),
                  (False, ["cancelled"], True))

        # --- день врача: тот же построитель, другие данные ---
        one_m = day_model(c, day, doctor="d2")
        res.check("день врача: один врач, и в его списке только его записи",
                  ([x["id"] for x in one_m["doctors"]],
                   sorted({r["doctor"] for r in one_m["list"]})),
                  (["d2"], ["Dr. Activ Doi"]))
        res.check("чужой врач — 404, а не пустая сетка",
                  c.get("/api/schedule/day?doctor=d999").status, 404)


def suite_day_orphan(res: Result) -> None:
    """Легаси-строка без `doctor_id` (имя — живого врача): на дне врача своя колонка-сирота рядом с его."""
    import sqlite3
    with Server() as s:
        c = Client(s.url).login()
        day = (clinic_today() + timedelta(days=4)).isoformat()
        c.post_json("/api/schedule/appointments", {"date": day, "time": "09:00",
                                                  "doctor": "d2", "service": "consult",
                                                  "name": "Legacy Pacient", "phone": "069180180"})
        c.post_json("/api/schedule/appointments", {"date": day, "time": "10:00",
                                                  "doctor": "d3", "service": "consult",
                                                  "name": "Nou Pacient", "phone": "069180181"})
        legacy = appt_id(c, day, "Legacy Pacient")
        # интерфейсом такую не создать (запись всегда пишет `doctor_id`) — так лежат строки
        # клиник, обновившихся со старых версий
        con = sqlite3.connect(s.dir / "dental.db")
        con.execute("UPDATE appointments SET doctor_id = NULL WHERE id = ?", (legacy,))
        con.commit()
        con.close()

        one = day_model(c, day, doctor="d2")
        cols = [(x["id"], x["name"], [b["id"] for b in x["blocks"]])
                for x in one["canvas"]["columns"]]
        res.check("день врача: его колонка и рядом сирота с легаси-записью",
                  cols, [("d2", "Dr. Activ Doi", []), (None, "Dr. Activ Doi", [legacy])])
        res.check("и в «Lista zilei» врача она есть",
                  [r["id"] for r in one["list"]], [legacy])
        everyone = _blocks(day_model(c, day)["canvas"])
        res.check("на общем дне — ровно один раз, не задвоилась",
                  sum(1 for b in everyone if b["id"] == legacy), 1)
        res.check("из колонки-сироты переносить неоткуда — адреса у неё нет",
                  [b["movable"] for b in _blocks(one["canvas"]) if b["id"] == legacy],
                  [False])


def suite_day_switch(res: Result) -> None:
    """Дневные экраны — узел React с параметрами из адреса."""
    with Server() as s:
        c = Client(s.url).login()
        day = (clinic_today() + timedelta(days=2)).isoformat()
        for path, screen, params in (
                (f"/admin/all?date={day}", "schedule_all", {"date": day}),
                (f"/admin/doctor/d2?date={day}", "schedule_doctor",
                 {"date": day, "dk": "d2"})):
            page = c.get(path).body
            res.ok(f"{path}: узел React",
                   f'<div id="root" data-screen="{screen}"' in page, "узла нет")
            res.check(f"{path}: параметры узла", _node_params(page), params)
        res.check("отбор «Lista zilei» — параметром узла, только известный",
                  (_node_params(c.get(f"/admin/all?date={day}&f=urg").body).get("f"),
                   "f" in _node_params(c.get(f"/admin/all?date={day}&f=nope").body)),
                  ("urg", False))
        res.check("чужой врач в адресе — на журнал",
                  c.get("/admin/doctor/d999").status, 307)
        res.check("без входа закрыта", Client(s.url).get("/admin/all").status, 303)


# ------------------------------------------- живой канал ДАННЫМИ


def suite_live_envelope(res: Result) -> None:
    """Конверт `GET /api/schedule/live`: «не менялось» по отпечатку (`live: false` — `test_api`)."""
    with Server() as s:
        c = Client(s.url).login()
        day = clinic_today().isoformat()
        for i, (hh, nm) in enumerate((("09:00", "Live Unu"), ("10:00", "Live Doi"),
                                      ("11:00", "Live Trei"))):
            c.post_json("/api/schedule/appointments", {"date": day, "time": hh, "doctor": "d2",
                                                      "service": "consult", "name": nm,
                                                      "phone": f"06980010{i}"})
        ids = {nm: appt_id(c, day, nm) for nm in ("Live Unu", "Live Doi", "Live Trei")}
        c.post_json(f"/api/schedule/appointments/{ids['Live Unu']}/status", {"to": "waiting"})
        for nm in ("Live Doi", "Live Trei"):
            c.post_json(f"/api/schedule/appointments/{ids[nm]}/status", {"to": "done"})
        # ничья: две законченные на одну минуту ложатся (индекс слота частичный), и без
        # тай-брейка по `a.id` их порядок, а с ним геометрия блоков, — от базы
        import sqlite3 as _sq
        con = _sq.connect(s.dir / "dental.db")
        con.execute("UPDATE appointments SET starts_at = (SELECT starts_at FROM"
                    " appointments WHERE id = ?) WHERE id = ?",
                    (ids["Live Doi"], ids["Live Trei"]))
        con.commit()
        con.close()

        url = f"/api/schedule/live?date={day}"
        a = c.get(url)
        if not res.check("якорь: канал отвечает состоянием панели",
                         (a.status, _j(a)["data"]["live"],
                          "canvas" in _j(a)["data"],
                          len(_j(a)["data"]["canvas"]["columns"]) > 0),
                         (200, True, True, True)):
            return

        # --- 1. детерминизм: ДАННЫЕ, а не разметка ---
        b = c.get(url)
        if a.body != b.body:
            # могли пересечь границу часа: подсветка часа вправе меняться раз в час, второй шанс
            # отличает редкий переход от настоящего недетерминизма
            a, b = c.get(url), c.get(url)
        res.check("два запроса при неизменном дне дают ОДНИ И ТЕ ЖЕ данные",
                  (a.body == b.body,
                   a.header("X-DP-Hash") == b.header("X-DP-Hash")),
                  (True, True))
        res.ok("и в дне ЕСТЬ то, обо что отпечаток спотыкается",
               any(x.get("wait_since") for col in _j(a)["data"]["canvas"]["columns"]
                   for x in col["blocks"])
               and any(b2["of"] == 2 for col in _j(a)["data"]["canvas"]["columns"]
                       for b2 in col["blocks"]),
               "ни ожидающего, ни ничьей — проверка шла бы мимо своего предмета")

        # --- 2. отпечаток считается ОТ ТОГО ЖЕ, что отправлено ---
        canon = json.dumps(_j(a)["data"], sort_keys=True, ensure_ascii=False,
                           separators=(",", ":"))
        import hashlib as _h
        res.check("ОТПЕЧАТОК — от отправленных данных, а не от чего-то рядом",
                  _h.md5(canon.encode("utf-8")).hexdigest(), a.header("X-DP-Hash"))

        # --- 3. совпал — 204 без тела ---
        same = c.get(url, headers={"X-DP-Hash": a.header("X-DP-Hash")})
        res.check("совпавший отпечаток → 204 и пустое тело",
                  (same.status, same.body.strip()), (204, ""))
        res.ok("у 204 те же заголовки: версия и запрет кеша",
               same.header("X-DP-V") != "" and same.header("X-DP-Hash") != ""
               and same.header("Cache-Control") == "no-store",
               "без X-DP-V клиент не узнает об обновлении exe, без no-store "
               "WebView2 вправе отдать вчерашний ответ")
        # вернись заголовок поверхности со значением «legacy» — React-панель перезагружалась бы
        # по кругу (`nextLive` › reload)
        res.check("заголовка поверхности нет ни на 200, ни на 204",
                  (a.header("X-DP-Surface"), same.header("X-DP-Surface")), ("", ""))

        # --- 4. изменение двигает ИМЕННО относящееся ---
        c.post_json("/api/schedule/appointments", {"date": day, "time": "14:00",
                                                  "doctor": "d3", "service": "consult",
                                                  "name": "Live Nou", "phone": "069800199"})
        after = c.get(url, headers={"X-DP-Hash": a.header("X-DP-Hash")})
        blocks = lambda r: [x["id"] for col in _j(r)["data"]["canvas"]["columns"]  # noqa: E731
                            for x in col["blocks"]]
        res.check("новая запись меняет отпечаток и приезжает В КАНВЕ",
                  (after.status,
                   after.header("X-DP-Hash") != a.header("X-DP-Hash"),
                   len(blocks(after)) == len(blocks(a)) + 1),
                  (200, True, True))
        res.check("а то, чего она не касается, осталось прежним",
                  (_j(after)["data"]["screen"], _j(after)["data"]["date"],
                   _j(after)["data"]["live"]),
                  (_j(a)["data"]["screen"], _j(a)["data"]["date"], True))

        # --- 4a. каноническое значение, а не проекция показа (граница комментария — 60 знаков):
        # правка внутри границы (а), за ней при том же начале (б), полное значение у клиента (в)
        aid = ids["Live Unu"]
        head = "Alergie la penicilina, de sunat inainte, vine cu mama, X"  # 56
        cmt_a = head + "AAAA" + "1" * 60
        cmt_b = head + "AAAA" + "2" * 60      # совпадает первые 60, дальше нет
        cmt_c = head + "BBBB" + "1" * 60      # отличие ВНУТРИ первых 60
        assert cmt_a[:60] == cmt_b[:60] and cmt_a[:60] != cmt_c[:60], "фикстура"

        def _cmt(txt):
            r = c.post_json(f"/api/schedule/appointments/{aid}/comment",
                            {"comment": txt})
            assert r.status == 200, (r.status, r.body[:120])
            rr = c.get(url)
            blk = next(b for col in _j(rr)["data"]["canvas"]["columns"]
                       for b in col["blocks"] if b.get("id") == aid)
            return rr.header("X-DP-Hash"), blk

        h_a, blk_a = _cmt(cmt_a)
        h_c, _ = _cmt(cmt_c)
        res.check("(а) правка ВНУТРИ видимой границы двигает отпечаток",
                  h_c != h_a, True)
        h_a2, _ = _cmt(cmt_a)
        h_b, blk_b = _cmt(cmt_b)
        res.check("(б) ТО ЖЕ начало и другой хвост — тоже двигает отпечаток",
                  (blk_a["comment_cut"] == blk_b["comment_cut"], h_b != h_a2),
                  (True, True))
        res.check("(в) полное значение доезжает ДО КЛИЕНТА, а не только до хеша",
                  (blk_b["comment"], len(blk_b["comment_cut"])), (cmt_b, 60))
        # у заметки полный `text` в конверте — следствие вида `day.appt_view`, ставшее решением
        note_txt = "Sedinta de dimineata cu tot personalul clinicii, sala mare" \
                   " si proiectorul nou, " + "9" * 60
        assert len(note_txt) > 80
        c.post_json("/api/schedule/notes", {"date": day, "time": "15:00", "doctor": "d3",
                                           "text": note_txt})
        nb = next(b for col in _j(c.get(url))["data"]["canvas"]["columns"]
                  for b in col["blocks"] if b.get("kind") == "note")
        # 120 — потолок самой заметки (`_add_note`), а не показа: полным считается то,
        # что легло в базу
        res.check("у заметки в конверте ПОЛНЫЙ текст, а обрезки — рядом и с "
                  "другими именами",
                  (nb["text"], len(nb["title"]), len(nb["label"])),
                  (note_txt[:120], 80, 40))

        # --- 4b. то, чем живут диалоги ---
        env = _j(c.get(url))["data"]
        res.check("диалог собирается из КОНВЕРТА: кнопки, концы заметки, форма",
                  (sorted(env["actions"]), "cancelled" in env["note_actions"],
                   sorted(env["slotform"]),
                   all(isinstance(x, int) for x in env["note_ends"])),
                  (sorted(env["actions"]), True,
                   ["birth_max", "dur_max", "dur_step", "durations", "services", "sms",
                    "step"], True))
        # от `date.today()` потолок переворачивал бы отпечаток в полночь по часам машины
        # и расходился бы под `TZ=UTC0` с остальной моделью
        res.check("потолок даты рождения — сегодня КЛИНИКИ, а не машины",
                  env["slotform"]["birth_max"], clinic_today().isoformat())
        # --- 4c. заметка: состояние в блоке, им индексируется матрица; без него клиент завёл бы
        # второе знание о состоянии («confirmed» по умолчанию), а такие пары расходятся молча
        res.check("состояние заметки приезжает блоком и спрашивает её кнопку",
                  (nb.get("status"),
                   [b["label"] for b in env["note_actions"].get(nb.get("status", ""), [])],
                   sorted(env["note_actions"])),
                  ("confirmed", ["Șterge"], ["cancelled", "confirmed"]))
        blk = next(b for col in env["canvas"]["columns"] for b in col["blocks"]
                   if b.get("id") == aid)
        res.check("в блоке есть всё, что нужно диалогу, и ничего сверх",
                  sorted(k for k in ("doctor", "pid", "rec", "status", "comment")
                         if k in blk),
                  ["comment", "doctor", "pid", "rec", "status"])

        # --- 4b2. команда живой поверхности состояния не возвращает; контраст с днём обязателен:
        # без него проверка зелена и у маршрута, который данных не отдаёт никому ---
        panel_ok = c.post_json(
            f"/api/schedule/appointments/{aid}/comment?screen=panel", {"comment": "x"})
        day_ok = c.post_json(
            f"/api/schedule/appointments/{aid}/comment?date={day}", {"comment": "x"})
        res.check("панели — код без состояния, дню — свежий день",
                  (panel_ok.status, "data" in _j(panel_ok),
                   day_ok.status, "data" in _j(day_ok)),
                  (200, False, 200, True))
        # 409 у этих команд недостижим (комментарий и исход ни с чем не спорят) — отказ
        # без состояния пинится на 422, слове не из конвейера
        bad_to = c.post_json(
            f"/api/schedule/appointments/{aid}/status?screen=panel", {"to": "nope"})
        res.check("отказ тоже без состояния, и он JSON, а не редирект",
                  (bad_to.status, "data" in _j(bad_to), _j(bad_to)["ok"]),
                  (422, False, False))

        # --- 4c. отменённая запись отпечаток не двигает: карточек (`_collect_cards` несёт и
        # отменённые) в конверте нет, иначе правка невидимой записи гнала бы пустую перерисовку
        c.post_json(f"/api/schedule/appointments/{aid}/status", {"to": "cancelled"})
        gone = c.get(url)
        res.ok("отменённая запись ушла с канвы",
               not any(b.get("id") == aid
                       for col in _j(gone)["data"]["canvas"]["columns"]
                       for b in col["blocks"]),
               "отменённая осталась на канве — сторож ниже проверял бы не то")
        h_before = gone.header("X-DP-Hash")
        r_cmt = c.post_json(f"/api/schedule/appointments/{aid}/comment",
                            {"comment": "правка у невидимой записи"})
        res.check("правка принята сервером (иначе сторож ниже зелен впустую)",
                  r_cmt.status, 200)
        res.check("⭐ и отпечаток панели НЕ двинулся: на экране не изменилось ничего",
                  c.get(url).header("X-DP-Hash"), h_before)

        # --- 5. охрана: JSON 401, а не редирект на форму входа ---
        anon = Client(s.url).get(url)
        res.check("опрос без входа → JSON 401, НЕ 303",
                  (anon.status, _j(anon).get("ok")), (401, False))

        # --- 6. эхо параметров и кривая дата ---
        res.check("экран и дата возвращаются эхом",
                  (_j(a)["data"]["screen"], _j(a)["data"]["date"]), ("panel", day))
        bad = c.get("/api/schedule/live?date=31-31-31")
        res.check("кривая дата молча открывает сегодняшний день",
                  (bad.status, _j(bad)["data"]["date"]), (200, clinic_today().isoformat()))
        res.check("неизвестный экран отбивается с полем, а не молча пустотой",
                  (c.get("/api/schedule/live?screen=nope").status,
                   _j(c.get("/api/schedule/live?screen=nope")).get("field")),
                  (422, "screen"))

        # --- 7. адрес без даты — «сегодня сервера» на каждый запрос: в полночь новый день приезжает
        # тем же опросом; запрос, попавший на полночь, законно отвечает любым из двух дней ---
        before = clinic_today().isoformat()
        bare = _j(c.get("/api/schedule/live?screen=panel"))["data"]
        after = clinic_today().isoformat()
        res.check("без даты — сегодняшний день клиники и подпись ЭТОГО дня",
                  (bare["date"] in (before, after), bare["day_label"] == _label(bare["date"])),
                  (True, True))
        # подпись идёт за эхом, а не за часами: от `now` оба случая выше зеленели бы,
        # а панель любого другого дня называла бы себя сегодняшней
        other = (clinic_today() + timedelta(days=9)).isoformat()
        far = _j(c.get(f"/api/schedule/live?date={other}"))["data"]
        res.check("подпись другого дня — его собственная",
                  (far["date"], far["day_label"], far["day_label"] != bare["day_label"]),
                  (other, _label(other), True))


def suite_dash_flag(res: Result) -> None:
    """Панель дня — узел React; канал не спрашивает, кто рисует."""
    day = clinic_today().isoformat()
    # `notice` (учётке без врача) и `stock` (плашка склада) бывают null, но в составе
    # конверта всегда
    keys = ["actions", "agenda", "canvas", "day_label", "day_long", "desk", "lab",
            "minical", "note_actions", "note_ends", "notice", "occupancy", "slotform", "stock"]
    with Server() as s:
        c = Client(s.url).login()
        page = c.get(f"/admin?date={day}").body
        res.check("узел React панели",
                  '<div id="root" data-screen="schedule_dash"' in page, True)
        # узел описывает документ, то есть момент загрузки: день из него застывал бы до утра;
        # экран берёт день из адреса, шапку — из эха канала
        res.check("в узле панели нет дня — ни даты, ни подписи",
                  ("date" in _node_params(page), "day_label" in _node_params(page)),
                  (False, False))
        r = c.get(f"/api/schedule/live?date={day}")
        live = _j(r)["data"]
        res.check("канал везёт состояние ЦЕЛИКОМ",
                  (live["live"], live["screen"], live["date"],
                   sorted(k for k in live if k not in ("screen", "date", "live"))),
                  (True, "panel", day, keys))
        res.check("и не называет поверхность", r.header("X-DP-Surface"), "")
        # `?msg=` — не параметром узла: баннер едет моделью оболочки и виден при первой отрисовке;
        # на `/admin` приземляется отказ в правах со всей программы
        deny = c.get("/admin?msg=no_access").body
        res.check("отказ в правах виден СРАЗУ, его печатает сервер",
                  ("rezervată directorului" in shell_model(deny)["frame"]["msg"],
                   "msg" in _node_params(deny)),
                  (True, False))
    # загрузка кресел — подзаголовок панели: одно число, без тренда к вчера
    with Server() as s:
        c = Client(s.url).login()
        tomorrow = (clinic_today() + timedelta(days=1)).isoformat()
        c.post_json("/api/schedule/appointments", {"date": tomorrow, "time": "09:00",
                                                  "doctor": "d2", "service": "long",
                                                  "name": "Ocupat Lung", "phone": "069800300"})
        # 120′ из 3 активных врачей × 14 рабочих часов (07–21) = 120/2520 ≈ 5%
        res.check("загрузка кресел дня — одно число по активным врачам",
                  _j(c.get(f"/api/schedule/live?date={tomorrow}"))["data"]["occupancy"],
                  {"value": 5})


def suite_live_shell(res: Result) -> None:
    """Четыре экрана журнала на общей оболочке React: проверки структурные, а не по литералу разметки."""
    day = clinic_today().isoformat()
    with Server() as srv:
        cfg = json.loads(srv.clinic.read_text(encoding="utf-8"))
        dk = next(d["id"] for d in cfg["doctors"] if d.get("status") != "arhivat")
        c = Client(srv.url).login()
        # у панели и дня подзаголовок пуст: дату и сводку печатает экран из конверта (`day_long`),
        # двух подписей в шапке не бывает; у недели подпись сервера
        want = {"/admin": ("schedule_dash", "dash", False),
                "/admin/week": ("schedule_week", "prog", True),
                "/admin/all": ("schedule_all", "prog", False),
                f"/admin/doctor/{dk}": ("schedule_doctor", "prog", False)}
        for path, (screen, active, has_sub) in want.items():
            page = c.get(f"{path}?date={day}").body
            shell = shell_model(page)
            res.check(f"{path}: узел экрана и модель оболочки на нём",
                      (f'<div id="root" data-screen="{screen}"' in page,
                       shell.get("nav", {}).get("active"),
                       bool(shell.get("frame", {}).get("sub"))),
                      (True, active, has_sub))
            # без отрицательной половины зелено и там, где оболочку печатают оба; `panel.js` — тегом:
            # имя есть в пояснении скрипта анимаций в голове документа
            res.check(f"{path}: серверного каркаса нет",
                      ('<aside class="side' in page, '<div class="top"' in page,
                       "<h1>" in page, 'src="/static/js/panel.js' in page),
                      (False, False, False, False))


def suite_free_day_owner(res: Result) -> None:
    """«Zi liberă» говорит один владелец — холст React (по графику и записям), не баннер сервера."""
    # нужен закрытый день (`sun: null`): у `clinic_test.json` открыты все семь, и дубль на нём
    # не воспроизводится — проверка зеленела бы впустую
    with Server(clinic="clinic_panel.json") as srv:
        c = Client(srv.url).login()
        d = clinic_today()
        sun = d + timedelta(days=(6 - d.weekday()) % 7 or 7)
        page = c.get(f"/admin?date={sun.isoformat()}").body
        res.check("закрытый день: сервер фразу НЕ печатает",
                  page.count("Zi liber"), 0)
        # вторая половина пары: без неё проверка выше зеленела бы и на экране, потерявшем
        # сообщение совсем
        cv = _j(c.get(f"/api/schedule/canvas?date={sun.isoformat()}"))["data"]
        res.check("а холст закрытый день видит и объявляет пустым",
                  (cv["empty"], cv["hours"]), (True, []))


def suite_panel_cmds(res: Result) -> None:
    """`screen=panel` у создающих команд: ни удача, ни отказ не несут состояния (контраст — с днём)."""
    with Server() as s:
        c = Client(s.url).login()
        day = clinic_today().isoformat()
        base = {"date": day, "doctor": "d2", "service": "consult",
                "nophone": False, "birth": ""}

        def add(hh: str, nm: str, phone: str, panel: bool):
            q = f"?screen=panel&date={day}" if panel else f"?date={day}"
            return c.post_json(f"/api/schedule/appointments{q}",
                               {**base, "time": hh, "name": nm, "phone": phone})

        def note(hh: str, txt: str, until: int, panel: bool):
            q = f"?screen=panel&date={day}" if panel else f"?date={day}"
            return c.post_json(f"/api/schedule/notes{q}",
                               {"date": day, "time": hh, "doctor": "d2",
                                "text": txt, "until": until})

        ok_panel = add("09:00", "Panel Unu", "069800101", True)
        ok_day = add("10:00", "Panel Doi", "069800102", False)
        if not res.check("запись: панели — код без состояния, дню — свежий день",
                         (ok_panel.status, _j(ok_panel)["code"],
                          "data" in _j(ok_panel),
                          ok_day.status, "data" in _j(ok_day)),
                         (200, "ok", False, 200, True)):
            return

        busy = add("09:00", "Panel Trei", "069800103", True)
        res.check("отказ записи — 409, JSON, и тоже без состояния",
                  (busy.status, _j(busy)["code"], "data" in _j(busy),
                   _j(busy)["ok"]),
                  (409, "conflict", False, False))

        n_panel = note("12:00", "Pauză de masă", 13, True)
        n_day = note("14:00", "Ședință", 15, False)
        res.check("заметка: панели — код без состояния, дню — свежий день",
                  (n_panel.status, _j(n_panel)["code"], "data" in _j(n_panel),
                   n_day.status, "data" in _j(n_day)),
                  (200, "ok_note", False, 200, True))

        # 10:00 занят визитом, 11:00 свободен: часть легла, часть нет
        part = note("10:00", "Blocare parțială", 12, True)
        res.check("⭐ `part_note` — это УДАЧА, и она приезжает КОДОМ",
                  (part.status, _j(part)["code"], "data" in _j(part),
                   _j(part)["ok"]),
                  (200, "part_note", False, True))

        clash = note("09:00", "Peste tot ocupat", 10, True)
        res.check("отказ заметки — 409 и без состояния, поле отказа «text»",
                  (clash.status, _j(clash)["code"], "data" in _j(clash),
                   _j(clash).get("field")),
                  (409, "conflict", False, "text"))

        # --- перенос: тот же договор у третьего маршрута ---
        mid = appt_id(c, day, "Panel Doi")

        def move(hh: str, panel: bool):
            q = f"?screen=panel&date={day}" if panel else f"?date={day}"
            return c.post_json(f"/api/schedule/appointments/{mid}/move{q}",
                               {"date": day, "time": hh, "doctor": "d2"})

        mv_panel = move("15:00", True)
        mv_day = move("16:00", False)
        res.check("перенос: панели — код без состояния, дню — свежий день",
                  (mv_panel.status, _j(mv_panel)["code"], "data" in _j(mv_panel),
                   mv_day.status, "data" in _j(mv_day)),
                  (200, "ok_move", False, 200, True))

        # 09:00 занят другим визитом — правду говорит сервер, а не подсказка
        mv_busy = move("09:00", True)
        res.check("занятый час — отказ сервера, 409 и без состояния",
                  (mv_busy.status, _j(mv_busy)["code"], "data" in _j(mv_busy),
                   _j(mv_busy)["ok"]),
                  (409, "conflict", False, False))


def suite_status_edges(res: Result) -> None:
    """Статус — по ребру матрицы кнопок (`visits.status_actions`); повтор — тихий успех."""
    with Server() as s:
        c = Client(s.url).login()
        day = clinic_today().isoformat()
        for hh, nm in (("09:00", "Edge Unu"), ("10:00", "Edge Doi"), ("11:00", "Edge Trei")):
            c.post_json("/api/schedule/appointments",
                        {"date": day, "time": hh, "doctor": "d2", "service": "consult",
                         "name": nm, "phone": "0691" + hh.replace(":", "")})
        a1, a2, a3 = (appt_id(c, day, nm) for nm in ("Edge Unu", "Edge Doi", "Edge Trei"))

        def to(aid: int, st: str):
            r = c.post_json(f"/api/schedule/appointments/{aid}/status?screen=panel", {"to": st})
            return r.status, _j(r)["code"]

        def status_of(aid: int) -> str:
            return next(r["status"] for r in day_model(c, day)["list"] if r["id"] == aid)

        # матрица — та, что отдаётся клиенту: проверяем против неё, а не копии
        actions = day_model(c, day)["actions"]
        res.ok("матрица кнопок приехала", set(actions) >= {"confirmed", "waiting", "arrived",
                                                             "done", "noshow", "cancelled"},
               str(sorted(actions)))

        # programată → arrived (в кабинет) — есть ребро
        res.check("confirmed → arrived: ребро есть", to(a1, "arrived"), (200, ""))
        # из кресла назад в приёмную ребра нет; «не пришёл» тому, кто в кресле, — тоже
        res.check("arrived → waiting: ребра нет — 409 bad_step", to(a1, "waiting"), (409, "bad_step"))
        res.check("arrived → noshow: ребра нет", to(a1, "noshow"), (409, "bad_step"))
        res.check("статус не тронут", status_of(a1), "arrived")
        res.check("arrived → done: ребро есть", to(a1, "done"), (200, ""))
        # у закрытого — только возврат в programată
        res.check("done → noshow: ребра нет", to(a1, "noshow"), (409, "bad_step"))
        res.check("done → cancelled: ребра нет", to(a1, "cancelled"), (409, "bad_step"))
        res.check("done → confirmed (Redeschide): ребро есть", to(a1, "confirmed"), (200, ""))

        # повтор того же статуса — тихий успех, штамп прихода не двигается
        res.check("confirmed → waiting", to(a2, "waiting"), (200, ""))
        res.check("waiting → waiting: повтор — тихий успех", to(a2, "waiting"), (200, ""))
        res.check("повтор статус не переписал", status_of(a2), "waiting")

        # слово не из конвейера — 422, визита нет — 409 mv_gone (не «успех»)
        res.check("слово не из конвейера — 422 bad", to(a3, "nope"), (422, "bad"))
        res.check("визита нет — 409 mv_gone, а не успех", to(999999, "done"), (409, "mv_gone"))
        res.check("третий визит не тронут", status_of(a3), "confirmed")

        # заметка стойки — своя матрица: убрать и вернуть, исхода у неё нет
        c.post_json("/api/schedule/notes", {"date": day, "time": "14:00", "doctor": "d2",
                                           "text": "Edge notă"})
        nid = next(r["id"] for r in day_model(c, day)["list"] if r["is_note"])
        res.check("заметка → done: ребра нет", to(nid, "done"), (409, "bad_step"))
        res.check("заметка → cancelled (Șterge): ребро есть", to(nid, "cancelled"), (200, ""))
        res.check("заметка → confirmed (Restabilește): ребро есть", to(nid, "confirmed"), (200, ""))


def suite_was(res: Result) -> None:
    """Два компьютера: перенос и смена состояния по старому экрану (`was`) чужой правки не перебивают."""
    with Server() as s:
        c = Client(s.url).login()
        day, nxt = ((clinic_today() + timedelta(days=n)).isoformat() for n in (0, 1))
        for hh, nm in (("09:00", "Was Unu"), ("10:00", "Was Doi"), ("11:00", "Was Trei")):
            add_appt(c, day, hh, nm, "0698" + hh.replace(":", ""), duration=30)
        a1, a2, a3 = (appt_id(c, day, nm) for nm in ("Was Unu", "Was Doi", "Was Trei"))
        pid = day_model(c, day)["cards"][str(a1)]["pid"]

        def move(aid: int, d: str, hh: str, was=None, doctor: str = "d2"):
            r = c.post_json(f"/api/schedule/appointments/{aid}/move?screen=panel&date={day}",
                            {"date": d, "time": hh, "doctor": doctor, **({"was": was} if was else {})})
            return r.status, _j(r)["code"]

        def to(aid: int, st: str, was=None, **extra):
            r = c.post_json(f"/api/schedule/appointments/{aid}/status?screen=panel",
                            {"to": st, **extra, **({"was": was} if was else {})})
            return r.status, _j(r)["code"]

        def at(aid: int) -> tuple | None:
            return next(((d, r["time"], r["status"]) for d in (day, nxt) for r in day_model(c, d)["list"]
                         if r["id"] == aid), None)

        def moves() -> int:
            return sum(a["text"].startswith("Vizită mutată") for a in
                       _j(c.get(f"/api/patients/{pid}"))["data"]["activity"]["items"])

        nine = {"date": day, "time": "09:00", "doctor": "d2"}
        res.check("перенос со свежего экрана — без вопросов", move(a1, day, "12:00", nine), (200, "ok_move"))
        res.check("старый экран: тот же визит в другой час — 409", move(a1, day, "13:00", nine), (409, "appt_moved"))
        res.check("чужой перенос цел", at(a1), (day, "12:00", "confirmed"))
        n = moves()
        res.check("просят место, где визит уже стоит, — тихая удача без строки: старый экран и свежий, с «было» и без",
                  ([move(a1, day, "12:00", w) for w in (nine, {**nine, "time": "12:00"}, None)], moves() - n),
                  ([(200, "ok_move")] * 3, 0))
        res.check("сменился только врач — тоже спор",
                  move(a1, day, "14:00", {"date": day, "time": "12:00", "doctor": "d3"}), (409, "appt_moved"))
        res.check("без «было» — как у старой вкладки", move(a1, day, "09:00"), (200, "ok_move"))
        res.check("«было» не разобрать — как без него", move(a1, day, "09:30", {"date": "x", "time": 7}), (200, "ok_move"))
        res.check("«было» не словарь — как без него", move(a1, day, "09:00", "09:30"), (200, "ok_move"))

        ten = {"date": day, "time": "10:00", "doctor": "d2", "status": "confirmed"}
        res.check("состояние со свежего экрана", to(a2, "waiting", ten), (200, ""))
        res.check("второй компьютер жмёт то же — тихая удача", to(a2, "waiting", ten), (200, ""))
        res.check("второй компьютер отменяет по старому экрану, а пациент пришёл", to(a2, "cancelled", ten, by="pacient"),
                  (409, "appt_came"))
        res.check("переносят по старому экрану пришедшего", move(a2, day, "16:00", ten), (409, "appt_came"))
        res.check("состояние цело", at(a2), (day, "10:00", "waiting"))
        res.check("пришёл — правда и у перенесённого на другой час", (
            move(a2, day, "16:00"), to(a2, "arrived", {**ten, "status": "waiting"})), ((200, "ok_move"), (200, "")))
        res.check("«Redeschide» по старому экрану — тоже спор, хотя вернуть можно из любого состояния",
                  to(a2, "confirmed", {**ten, "status": "done"}), (409, "appt_came"))
        eleven = {"date": day, "time": "11:00", "doctor": "d2", "status": "confirmed"}
        res.check("визит перенесли — отмена и неявка по старому часу не ставятся",
                  (move(a3, nxt, "11:00"), to(a3, "cancelled", eleven), to(a3, "noshow", eleven), at(a3)),
                  ((200, "ok_move"), (409, "appt_moved"), (409, "appt_moved"), (nxt, "11:00", "confirmed")))
        res.check("сменился врач — отмена тоже спор",
                  (move(a3, nxt, "11:00", doctor="d3"), to(a3, "cancelled", {**eleven, "date": nxt})),
                  ((200, "ok_move"), (409, "appt_moved")))
        res.check("отменённый: и перенос, и «пришёл» по старому экрану называют отмену",
                  (move(a3, day, "11:00"), to(a3, "cancelled"), to(a3, "waiting", eleven), move(a3, day, "15:00", eleven)),
                  ((200, "ok_move"), (200, ""), (409, "appt_cancelled"), (409, "appt_cancelled")))
        res.check("возвращённый в «programată» — общий спор", (to(a3, "confirmed"), to(a3, "done", {**eleven, "status": "waiting"})),
                  ((200, ""), (409, "appt_stale")))
        res.check("завершённый: состояние — «закрыт», перенос — прежнее слово",
                  (to(a3, "done"), to(a3, "waiting", eleven), move(a3, day, "15:00", eleven)),
                  ((200, ""), (409, "appt_closed"), (409, "mv_closed")))
        res.check("без «было» — по ребру, как раньше", to(a2, "done"), (200, ""))


def suite_future(res: Result) -> None:
    """Исход дня («пришёл», «в кабинете», «завершён», «не пришёл») визиту будущего дня не ставится."""
    with Server() as s:
        c = Client(s.url).login()
        now = clinic_now()
        day, nxt = (now.date() + timedelta(days=n) for n in (0, 1))
        add_appt(c, day.isoformat(), "20:00", "Vine Azi", "069860001", duration=30)
        add_appt(c, nxt.isoformat(), "08:00", "Vine Maine", "069860002", duration=30)
        a, b = appt_id(c, day.isoformat(), "Vine Azi"), appt_id(c, nxt.isoformat(), "Vine Maine")

        def to(aid: int, st: str, q: str = "?screen=panel", **extra):
            return c.post_json(f"/api/schedule/appointments/{aid}/status{q}", {"to": st, **extra})

        word = f"Vizita este pe {nxt:%d.%m.%Y} — dacă pacientul a venit azi, mutați-o mai întâi pe azi"
        for q, where in (("?screen=panel", "панель"), (f"?date={nxt}", "день и список"), ("?screen=med", "карточка врача"), ("", "кресло")):
            got = [(r.status, r.msg, _j(r)["text"]) for r in (to(b, st, q) for st in ("waiting", "arrived", "done", "noshow"))]
            res.check(f"завтрашний, {where}: четыре исхода — отказ с датой визита", got, [(409, "appt_future", word)] * 4)
        res.check("сегодняшний вечерний — ставится", (to(a, "waiting").status, to(a, "arrived").status), (200, 200))
        res.check("завтрашний: отмена и возврат — как раньше",
                  [to(b, st, by="pacient").status for st in ("cancelled", "confirmed")], [200, 200])
        con = sqlite3.connect(s.dir / "dental.db")
        with con:
            con.execute("UPDATE appointments SET status = 'waiting', waiting_at = starts_at WHERE id = ?", (b,))
        con.close()
        res.check("прежняя отметка будущего визита: дальше не идёт, назад — можно",
                  [(r.status, r.msg) for r in (to(b, "arrived"), to(b, "confirmed"))], [(409, "appt_future"), (200, "")])
        res.check("перенесли на сегодня — исход ставится", (c.post_json(
            f"/api/schedule/appointments/{b}/move?screen=panel", {"date": day.isoformat(), "time": "19:00", "doctor": "d2"}).msg,
            to(b, "waiting").status), ("ok_move", 200))


def suite_call_moved(res: Result) -> None:
    """Отметка звонка — про день и час: сменились — снимается, сменился врач или длительность — остаётся."""
    with Server() as s:
        c = Client(s.url).login()
        day, nxt = ((clinic_today() + timedelta(days=n)).isoformat() for n in (2, 3))
        add_appt(c, day, "09:00", "Sunat Mutat", "069850001", duration=30)
        aid = appt_id(c, day, "Sunat Mutat")
        n = 0
        for mark in ("ok", "noanswer"):
            for what, body, left in (
                    ("другой врач", {"date": day, "time": "09:00", "doctor": "d3"}, mark),
                    ("другой час", {"date": day, "time": "10:00", "doctor": "d3"}, ""),
                    ("другой день", {"date": nxt, "time": "10:00", "doctor": "d3"}, ""),
                    ("обратно", {"date": day, "time": "09:00", "doctor": "d2"}, "")):
                c.post_json(f"/api/schedule/desk/call/{aid}", {"result": mark})
                r = c.post_json(f"/api/schedule/appointments/{aid}/move?screen=panel", body)
                got = day_model(c, body["date"])["cards"][str(aid)]["call"]
                n += r.msg == "ok_move"
                res.check(f"{mark}, {what}", got or "", left)
        res.check("якорь: все переносы прошли", n, 8)
        pid = day_model(c, day)["cards"][str(aid)]["pid"]
        said = [a["text"] for a in _j(c.get(f"/api/patients/{pid}/activity?views=1"))["data"]["items"]]
        res.check("в летописи — снятое «confirmat», и только оно",
                  said.count("Confirmarea nu mai e valabilă: vizita a fost mutată"), 3)


def suite_late_said(res: Result) -> None:
    """«Întârzii» пациента: строка стойки, повестка, канва и окно — до крестика «Am văzut» или до переноса."""
    with Clock(datetime(2027, 1, 13, 13, 40, tzinfo=TZ)), Server(env={"ADMIN_KEY": ""}) as s:
        c = Client(s.url)
        c.post("/admin/setup", pin1="1111", pin2="1111")
        c.post_json("/api/settings/users", {"uid": "d3", "name": "Dr. Activ Trei", "role": "medic", "doctor_id": "d3", "pin": "3333"})
        day = clinic_today().isoformat()
        for hh, name, phone in (("14:00", "Rusu Ion", "069850011"), ("15:00", "Lupu Ana", "069850012"),
                                ("16:00", "Popa Vlad", "069850013")):
            add_appt(c, day, hh, name, phone, duration=30)
        rusu, lupu, popa = (appt_id(c, day, n) for n in ("Rusu Ion", "Lupu Ana", "Popa Vlad"))

        def seen() -> dict:
            """Где видно опоздание: {визит: минуты} по каждой модели."""
            p, d = panel_live(c, day), day_model(c, day)
            blocks = [b for m in (p["canvas"], d["canvas"]) for col in m["columns"] for b in col["blocks"]]
            return {"стойка": {x["id"]: x["late"]["min"] for x in p["desk"]["confirm_today"]["items"] if "late" in x},
                    "повестка": {x["id"]: x["late"]["min"] for x in p["agenda"]["items"] if "late" in x},
                    "канвы": sorted((b["id"], b["late"]["min"]) for b in blocks if "late" in b),
                    "карточка": {int(k): v["late"]["min"] for k, v in d["cards"].items() if "late" in v}}

        def at(want: dict) -> dict:
            return {"стойка": want, "повестка": want, "канвы": sorted(list(want.items()) * 2), "карточка": want}

        res.check("никто не предупреждал — поля нет нигде", seen(), at({}))
        said_late(s, rusu, 20, clinic_now() - timedelta(minutes=2))
        said_late(s, lupu, 10, clinic_now() - timedelta(hours=20))
        said_late(s, popa, 30, clinic_now() - timedelta(hours=1), call="")
        res.check("видно везде; подтвердивший вчера из «De confirmat azi» не пропал", seen(), at({rusu: 20, lupu: 10, popa: 30}))
        card = day_model(c, day)["cards"][str(rusu)]
        res.check("в карточке — минуты и записанное время нажатия", card["late"], {"min": 20, "at": "13.01, 13:38"})
        items = {x["id"]: x for x in panel_live(c, day)["agenda"]["items"]}
        res.check("повестка: «pacient» — у ответа пациента, не у звонка стойки",
                  [(items[i]["badge"]["label"], items[i]["badge"].get("by")) for i in (rusu, popa)],
                  [("Confirmată", "pacient"), ("Confirmată", None)])
        r = c.get(f"/api/schedule/live?screen=panel&date={day}")
        res.check("второй опрос — 204: в конверте ни одного «сейчас»",
                  c.get(f"/api/schedule/live?screen=panel&date={day}", {"X-DP-Hash": r.header("X-DP-Hash")}).status, 204)

        from app.modules.schedule import desk     # не вверху: движку нужен профиль прогона
        lst = panel_live(c, day)["desk"]["confirm_today"]
        got = desk._answers(lst, {"date": lst["date"], "items": []}, clinic_today())
        res.check("плашки: опоздание с минутами — и поверх звонка стойки, по времени нажатия",
                  [(a["id"], a["late"]) for a in got], [(lupu, 10), (popa, 30), (rusu, 20)])

        def shut(who: Client, aid: int, minutes: object = 20, q: str = "screen=panel&"):
            return who.post_json(f"/api/schedule/appointments/{aid}/late/seen?{q}date={day}", {} if minutes is None else {"minutes": minutes})

        med = Client(s.url)
        med.post("/admin/login", password="3333", next="/admin")
        res.check("врач чужое опоздание не закрывает", (shut(med, rusu).status, seen()["стойка"].get(rusu)), (403, 20))
        res.check("без входа — 401", shut(Client(s.url), rusu).status, 401)
        res.check("минут нет или они кривые — 422, ничего не закрыто",
                  ([shut(c, rusu, m).status for m in (None, "20", True, 0, -5, 20.5)], seen()["стойка"].get(rusu)), ([422] * 6, 20))
        # на экране ещё «~20», а пациент уже назвал 30
        said_late(s, rusu, 30, clinic_now())
        r = shut(c, rusu, 20)
        res.check("крестик на прежних минутах — обычный ответ, новые минуты стоят везде",
                  (r.status, _j(r)["ok"], seen()), (200, True, at({rusu: 30, lupu: 10, popa: 30})))
        r = shut(c, rusu, 30)
        res.check("крестик главной — без состояния", (r.status, "data" in _j(r)), (200, False))
        res.check("закрыто всюду, час и отметка прежние", (seen(), day_model(c, day)["cards"][str(rusu)]["call"]), (at({lupu: 10, popa: 30}), "ok"))
        r = shut(c, lupu, 10, "")
        res.check("крестик «Programări» — свежим днём", "late" in _j(r)["data"]["cards"][str(lupu)], False)
        res.check("второе место закрывает то же — не ошибка", shut(c, lupu, 10).status, 200)
        c.post_json(f"/api/schedule/appointments/{popa}/move?screen=panel", {"date": day, "time": "17:00", "doctor": "d2"})
        res.check("перенос: предупреждение было о прежнем часе", seen(), at({}))
        said_late(s, rusu, 30, clinic_now())
        res.check("нажал ещё раз — снова видно", seen()["карточка"], {rusu: 30})
        c.post_json(f"/api/schedule/appointments/{rusu}/status?screen=panel", {"to": "waiting"})
        res.check("«A venit» — предупреждение снято отовсюду: опаздывающим его не считают", seen(), at({}))


def suite_service(res: Result) -> None:
    """Смена процедуры у стоящей записи; засев: d2 — consult (60), pain (60), long (120), не hygiene; 7–21."""
    with Server() as s:
        c = Client(s.url).login()
        day = (clinic_today() + timedelta(days=2)).isoformat()
        for hh, nm in (("09:00", "Svc Unu"), ("10:00", "Svc Doi"), ("13:00", "Svc Trei"),
                       ("15:00", "Svc Patru"), ("20:00", "Svc Cinci")):
            add_appt(c, day, hh, nm, "0697" + hh.replace(":", ""))
        a1, a2, a3, a4, a5 = (appt_id(c, day, nm) for nm in (
            "Svc Unu", "Svc Doi", "Svc Trei", "Svc Patru", "Svc Cinci"))

        def svc(aid: int, sid: str, panel: bool = True):
            q = f"?screen=panel&date={day}" if panel else f"?date={day}"
            return c.post_json(f"/api/schedule/appointments/{aid}/service{q}",
                               {"service_id": sid})

        def row(aid: int) -> tuple:
            m = day_model(c, day)
            lst = next(r for r in m["list"] if r["id"] == aid)
            blk = next(b for col in m["canvas"]["columns"] for b in col["blocks"]
                       if b["id"] == aid)
            return lst["service"], m["cards"][str(aid)]["service_id"], blk["dur"]

        def feed(aid: int) -> list[str]:
            pid = day_model(c, day)["cards"][str(aid)]["pid"]
            return [a["text"] for a in _j(c.get(
                f"/api/patients/{pid}/activity?views=1"))["data"]["items"]]

        def opts(aid: int) -> tuple:
            r = c.get(f"/api/schedule/appointments/{aid}/service")
            d = _j(r).get("data") or {}
            return r.status, d.get("service_id"), [o["id"] for o in d.get("options", [])]

        m = day_model(c, day)
        blk1 = next(b for col in m["canvas"]["columns"] for b in col["blocks"] if b["id"] == a1)
        res.check("карточка и блок канвы: ключ процедуры и флаг, без списка",
                  ({k: m["cards"][str(a1)][k] for k in ("service_id", "service_edit")},
                   {k: blk1[k] for k in ("service_id", "service_edit")},
                   "service_opts" in blk1),
                  ({"service_id": "consult", "service_edit": True},
                   {"service_id": "consult", "service_edit": True}, False))
        res.check("GET …/service: услуги ЭТОГО врача, подписями (без hygiene d3)",
                  opts(a1), (200, "consult", ["consult", "pain", "long"]))
        res.check("GET …/service: визита нет — 409", opts(999999)[0], 409)

        # длинная упирается в соседа 10:00 — отказ, запись цела
        r = svc(a1, "long")
        res.check("09:00 → long (120) наезжает на 10:00 — 409 conflict, без состояния",
                  (r.status, r.msg, "data" in _j(r)), (409, "conflict", False))
        res.check("отказ: запись не тронута", row(a1), ("Consultație", "consult", 60))

        # длинная без соседа: 13:00–15:00, сосед ровно в 15:00 — не наезд
        r = svc(a3, "long", panel=False)
        res.check("13:00 → long — удача, дню свежий день",
                  (r.status, r.msg, "data" in _j(r)), (200, "ok_svc", True))
        res.check("сменены подпись, ключ и длительность", row(a3),
                  ("Tratament lung", "long", 120))
        res.ok("строка в летописи: было › стало",
               "Procedura schimbată: Consultație › Tratament lung" in feed(a3),
               str(feed(a3)[:3]))

        # короткая: 120 → 60 — проверки соседа нет, интервал сжался
        r = svc(a3, "pain")
        res.check("long → pain (короче) — удача, панели без состояния",
                  (r.status, r.msg, "data" in _j(r)), (200, "ok_svc", False))
        res.check("короткая: подпись, ключ, длительность", row(a3),
                  ("Durere acută", "pain", 60))

        # повтор той же услуги — тихий успех, летопись не пишется
        n = len(feed(a3))
        r = svc(a3, "pain")
        res.check("та же услуга — тихий успех", (r.status, r.msg), (200, ""))
        res.check("повтор летопись не пишет", len(feed(a3)), n)

        # услуга не этого врача
        r = svc(a1, "hygiene")
        res.check("hygiene (только d3) у d2 — 409 svc_doc", (r.status, r.msg), (409, "svc_doc"))
        r = svc(a1, "nope")
        res.check("неизвестная услуга — 422 bad", (r.status, r.msg), (422, "bad"))

        # 20:00 + 120 = 22:00 при закрытии в 21:00
        r = svc(a5, "long")
        res.check("20:00 → long не влезает в часы клиники — outside",
                  (r.status, r.msg), (422, "outside"))
        res.check("отказ часов: запись цела", row(a5), ("Consultație", "consult", 60))

        # «în cabinet» — активный визит, процедуру уточняют как раз у кресла
        old_status(s, a4, "arrived")
        r = svc(a4, "pain")
        res.check("«în cabinet» → pain — удача", (r.status, r.msg), (200, "ok_svc"))

        # закрытый визит
        old_status(s, a2, "done")
        res.check("закрытый: флаг снят, список пуст",
                  (day_model(c, day)["cards"][str(a2)]["service_edit"], opts(a2)[2]),
                  (False, []))
        r = svc(a2, "pain")
        res.check("закрытый — 409 svc_closed", (r.status, r.msg), (409, "svc_closed"))
        res.check("закрытый не тронут", row(a2), ("Consultație", "consult", 60))
        r = svc(999999, "pain")
        res.check("визита нет — 409 mv_gone", (r.status, r.msg), (409, "mv_gone"))

        # заметка стойки: в `service` у неё ТЕКСТ — не процедура
        c.post_json("/api/schedule/notes", {"date": day, "time": "17:00", "doctor": "d2",
                                           "text": "Livrare materiale"})
        nid = next(r["id"] for r in day_model(c, day)["list"] if r["is_note"])
        r = svc(nid, "pain")
        res.check("заметка — 422 bad", (r.status, r.msg), (422, "bad"))
        res.check("текст заметки цел",
                  next(r["service"] for r in day_model(c, day)["list"] if r["id"] == nid),
                  "Livrare materiale")

        # статистика считает по НОВОМУ ключу: consult бесплатна, long — 2000 MDL
        today = clinic_today().isoformat()
        add_appt(c, today, "07:00", "Svc Stat", "069707000")
        sid_ = appt_id(c, today, "Svc Stat")
        r = c.post_json(f"/api/schedule/appointments/{sid_}/service?screen=panel",
                        {"service_id": "long"})
        res.check("визит дня (07:00, обычно уже прошёл) → long — удача",
                  (r.status, r.msg), (200, "ok_svc"))
        st = _j(c.get(f"/api/stats?from={today}&to={today}"))["data"]["services"]
        res.check("статистика: услуга и цена — по новому ключу",
                  [(x["label"], x["cnt"], x["val_n"]) for x in st],
                  [("Tratament lung", 1, 2000)])


def suite_duration(res: Result) -> None:
    """Длительность визита руками; засев: d2 — consult (60), pain (60), long (120); клиника 7–21."""
    with Server() as s:
        c = Client(s.url).login()
        day = (clinic_today() + timedelta(days=2)).isoformat()
        for hh, nm in (("09:00", "Dur Unu"), ("10:00", "Dur Doi"), ("13:00", "Dur Trei"),
                       ("20:00", "Dur Patru")):
            add_appt(c, day, hh, nm, "0698" + hh.replace(":", ""))
        a1, a2, a3, a4 = (appt_id(c, day, nm) for nm in (
            "Dur Unu", "Dur Doi", "Dur Trei", "Dur Patru"))

        def dur(aid: int, minutes, panel: bool = True):
            q = f"?screen=panel&date={day}" if panel else f"?date={day}"
            return c.post_json(f"/api/schedule/appointments/{aid}/duration{q}",
                               {"minutes": minutes})

        def svc(aid: int, sid: str):
            return c.post_json(f"/api/schedule/appointments/{aid}/service?screen=panel",
                               {"service_id": sid})

        def row(aid: int) -> tuple:
            m = day_model(c, day)
            blk = next(b for col in m["canvas"]["columns"] for b in col["blocks"]
                       if b["id"] == aid)
            card = m["cards"][str(aid)]
            return card["service_id"], card["dur"], blk["dur"]

        def info(aid: int) -> tuple:
            d = _j(c.get(f"/api/schedule/appointments/{aid}/service")).get("data") or {}
            return d.get("dur"), d.get("dur_set"), d.get("durations")

        def rule(aid: int) -> tuple:
            d = _j(c.get(f"/api/schedule/appointments/{aid}/service")).get("data") or {}
            return d.get("dur_step"), d.get("dur_max")

        def feed(aid: int) -> list[str]:
            pid = day_model(c, day)["cards"][str(aid)]["pid"]
            return [a["text"] for a in _j(c.get(
                f"/api/patients/{pid}/activity?views=1"))["data"]["items"]]

        QUICK = [5, 10, 15, 20, 30, 45, 60, 90, 120]
        m = day_model(c, day)
        res.check("форма записи: услуги с минутами и список длительностей",
                  ([(x["id"], x["dur"]) for x in m["form"]["services"]
                    if x["id"] in ("consult", "long")], m["form"]["durations"]),
                  ([("consult", 60), ("long", 120)], QUICK))
        res.check("правило «другой» длительности — в форме записи и в окне визита",
                  ((m["form"]["dur_step"], m["form"]["dur_max"]), rule(a1)),
                  ((5, 240), (5, 240)))
        res.check("окно визита: длительность, не задана руками, список; услуги с минутами",
                  (info(a1), [(o["id"], o["dur"]) for o in _j(c.get(
                      f"/api/schedule/appointments/{a1}/service"))["data"]["options"]]),
                  ((60, False, QUICK),
                   [("consult", 60), ("pain", 60), ("long", 120)]))

        # короче — соседа не спрашиваем
        r = dur(a1, 30, panel=False)
        res.check("09:00 60 → 30 — удача, дню свежий день",
                  (r.status, r.msg, "data" in _j(r)), (200, "ok_dur", True))
        res.check("длительность в карточке и в блоке канвы", row(a1), ("consult", 30, 30))
        res.check("признак «задана руками»", info(a1)[1], True)
        res.ok("строка в летописи: было › стало",
               any("Durata schimbată: 60 › 30 min" in t for t in feed(a1)), str(feed(a1)[:3]))

        # пересохранение той же длительности — тождественно
        n = len(feed(a1))
        r = dur(a1, 30)
        res.check("та же длительность — тихий успех", (r.status, r.msg), (200, "ok_dur"))
        res.check("повтор летопись не пишет", len(feed(a1)), n)
        r = dur(a3, 60)
        res.check("нетронутая 60 → 60: признак НЕ ставится (тождественно)",
                  (r.status, info(a3)[1]), (200, False))

        # сосед: 09:00 + 90 = 10:30 наезжает на 10:00
        r = dur(a1, 90)
        res.check("09:00 → 90 наезжает на 10:00 — 409 conflict, без состояния",
                  (r.status, r.msg, "data" in _j(r)), (409, "conflict", False))
        res.check("отказ: длительность прежняя", row(a1), ("consult", 30, 30))
        r = dur(a1, 60)
        res.check("09:00 → 60 встык с 10:00 — не наезд", (r.status, r.msg), (200, "ok_dur"))

        # смена процедуры не перебивает ручную длительность
        r = svc(a1, "long")
        res.check("ручные 60, процедура → long (120): удача, сосед не мешает",
                  (r.status, r.msg), (200, "ok_svc"))
        res.check("процедура сменилась, длительность — ручная", row(a1), ("long", 60, 60))
        # без ручной — как раньше: длительность услуги
        r = svc(a3, "long")
        res.check("нетронутая длительность: процедура → long берёт 120",
                  (r.status, row(a3)), (200, ("long", 120, 120)))

        # не по правилу (не кратно 5, ноль, выше потолка) и мусор
        for bad in (7, 0, "x", 245, 3):
            r = dur(a2, bad)
            res.check(f"длительность {bad!r} не по правилу — 422 bad_dur", (r.status, r.msg),
                      (422, "bad_dur"))
        # любая кратная 5: 25 минут — вне быстрых значений, но законна
        r = dur(a2, 25)
        res.check("10:00 60 → 25 — удача", (r.status, r.msg, row(a2)[1:]),
                  (200, "ok_dur", (25, 25)))
        r = dur(a2, 60)
        res.check("и обратно 25 → 60 (сосед в 13:00 не мешает)", (r.status, r.msg),
                  (200, "ok_dur"))
        # часы клиники: 20:00 + 90 = 21:30 при закрытии в 21:00
        r = dur(a4, 90)
        res.check("20:00 → 90 не влезает в часы клиники — outside", (r.status, r.msg),
                  (422, "outside"))

        # «în cabinet» — можно; закрытый — нельзя
        old_status(s, a2, "arrived")
        r = dur(a2, 30)
        res.check("«în cabinet» 60 → 30 — удача", (r.status, r.msg), (200, "ok_dur"))
        old_status(s, a2, "done")
        r = dur(a2, 45)
        res.check("finalizat — 409 dur_closed", (r.status, r.msg), (409, "dur_closed"))
        res.check("закрытый не тронут", row(a2)[1], 30)
        r = dur(999999, 30)
        res.check("визита нет — 409 mv_gone", (r.status, r.msg), (409, "mv_gone"))

        # заметка стойки
        c.post_json("/api/schedule/notes", {"date": day, "time": "17:00", "doctor": "d2",
                                           "text": "Livrare materiale"})
        nid = next(x["id"] for x in day_model(c, day)["list"] if x["is_note"])
        r = dur(nid, 30)
        res.check("заметка — 422 bad", (r.status, r.msg), (422, "bad"))

        # окно записи: тронутая длительность — визит этой длины и с признаком
        r = add_appt(c, day, "15:00", "Dur Cinci", "069815000", duration=45)
        a5 = appt_id(c, day, "Dur Cinci")
        res.check("запись с duration=45: длительность и признак",
                  (r.msg, row(a5), info(a5)[1]), ("ok", ("consult", 45, 45), True))
        r = add_appt(c, day, "16:00", "Dur Sase", "069816000")
        a6 = appt_id(c, day, "Dur Sase")
        res.check("запись без поля: длительность услуги, признака нет",
                  (r.msg, row(a6), info(a6)[1]), ("ok", ("consult", 60, 60), False))
        r = add_appt(c, day, "18:00", "Dur Sapte", "069818000", duration=7)
        res.check("запись с duration=7 (не кратно 5) — bad_dur", r.msg, "bad_dur")
        r = add_appt(c, day, "18:00", "Dur Sapte", "069818000", duration=245)
        res.check("запись с duration=245 (выше потолка) — bad_dur", r.msg, "bad_dur")
        r = add_appt(c, day, "18:05", "Dur Sapte", "069818000", duration=25)
        a7 = appt_id(c, day, "Dur Sapte")
        res.check("запись 18:05 на 25 минут — старт по 5 минут, длина кратна 5",
                  (r.msg, row(a7)), ("ok", ("consult", 25, 25)))
        r = add_appt(c, day, "18:30", "Dur Sapte Bis", "069818301", duration=5)
        res.check("сосед впритык к концу (18:30 после 18:05–18:30) — принят", r.msg, "ok")
        r = add_appt(c, day, "18:25", "Dur Sapte Ter", "069818251", duration=5)
        res.check("а на пять минут раньше — conflict", r.msg, "conflict")
        r = add_appt(c, day, "16:30", "Dur Opt", "069816300", duration=15)
        res.check("запись 16:30 при 16:00–17:00 — conflict", r.msg, "conflict")
        # длина окна идёт и в часы клиники: 20:30 + 60 (услуга) — после закрытия,
        # 20:30 + 15 — в часах, и отказывает уже сосед 20:00–21:00
        r = add_appt(c, day, "20:30", "Dur Noua", "069820300")
        res.check("запись 20:30 без поля (60) — outside", r.msg, "outside")
        r = add_appt(c, day, "20:30", "Dur Zece", "069820301", duration=15)
        res.check("запись 20:30 + 15 — часы проходят, отказ соседа", r.msg, "conflict")

def suite_doctor_day(res: Result) -> None:
    """День одного врача: факты карточки (`extras`) только у него, буквально на засеве и без «сейчас»."""
    from app.core import risks
    from app.modules.patients import anamneza as panam

    # списки имён гниют молча (`_AUTH_WRITERS`): новая галочка анамнеза без корней
    # дублировалась бы в колонке, новое поле — пропало бы из неё
    res.check("корни галочек — на каждую галочку анамнеза",
              sorted(risks.FLAG_ROOTS), sorted(panam.FLAGS["ro"]))
    res.check("порядок свободных полей — все поля анамнеза",
              sorted(risks.FREE_ORDER), sorted(k for k, *_ in panam.TEXTS))
    res.check("сведение без анамнеза — только atenționări",
              [x["text"] for x in risks.merge([{"kind": "allergy", "text": "Alergie: latex"}],
                                              None)],
              ["Alergie: latex"])
    res.check("«alergie la …» узнаётся по веществу, а не по слову «alergie»",
              [x["text"] for x in risks.merge(
                  [{"kind": "allergy", "text": "Alergie: penicilină"}],
                  {"flags": "", "alergii": "alergie la latex; Penicilina"})],
              ["Alergie: penicilină", "alergie la latex"])
    # «ничем из перечисленного» — не риск: merge его не выдаёт, дату
    # опроса отдаёт denied_since (последнее сохранение), без ключа — None
    stamp = datetime(2026, 10, 1, 9, 0)
    res.check("ключ «niciuna» — не риск; дата опроса — updated_at, иначе created_at",
              ([x["text"] for x in risks.merge([], {"flags": panam.NONE_KEY, "alergii": ""})],
               risks.denied_since({"flags": panam.NONE_KEY, "created_at": stamp, "updated_at": None}),
               risks.denied_since({"flags": panam.NONE_KEY, "created_at": stamp,
                                   "updated_at": stamp + timedelta(days=2)}),
               risks.denied_since({"flags": "diabet", "created_at": stamp, "updated_at": None}),
               risks.denied_since(None)),
              ([], stamp, stamp + timedelta(days=2), None, None))

    with Server() as s:
        c = Client(s.url).login()
        today = clinic_today()
        d0 = today + timedelta(days=3)
        day = d0.isoformat()
        # день того же месяца, где есть только чужой врач: точка у главной, не у d2
        other = (d0 - timedelta(days=1) if d0.day > 1 else d0 + timedelta(days=1)).isoformat()
        past = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
        tel = "069300300"
        add_appt(c, past(130), "09:00", "Pavel Moraru", tel)
        add_appt(c, past(100), "09:00", "Pavel Moraru", tel)
        add_appt(c, past(70), "09:00", "Pavel Moraru", tel)
        add_appt(c, past(40), "10:00", "Pavel Moraru", tel, service="pain")
        add_appt(c, past(30), "11:00", "Pavel Moraru", tel)
        add_appt(c, past(20), "11:00", "Pavel Moraru", tel)
        c.post_json(f"/api/schedule/appointments/{appt_id(c, past(30), 'Pavel Moraru')}/status",
                    {"to": "cancelled"})
        c.post_json(f"/api/schedule/appointments/{appt_id(c, past(20), 'Pavel Moraru')}/status",
                    {"to": "noshow"})
        r = c.post_json(f"/api/visits/{appt_id(c, past(40), 'Pavel Moraru')}",
                        {"tratament": "Extracție 46", "done": []})
        res.check("засев: дневник прошлого визита записан", r.msg, "ok_visit")
        add_appt(c, day, "09:00", "Pavel Moraru", tel, service="long")
        add_appt(c, day, "12:00", "Ana Nouă", "069300301")
        add_appt(c, day, "14:00", "Vasile Lupu", "069300302")
        add_appt(c, day, "15:00", "Maria Sanatoasa", "069300304")
        # две записи одного пациента в день экрана у того же врача
        for when in ("13:00", "16:00"):
            add_appt(c, day, when, "Elena Doua", "069300305")
        add_appt(c, day, "10:00", "Ion Strain", "069300303", doctor="d3")
        add_appt(c, other, "10:00", "Ion Strain", "069300303", doctor="d3")
        # следующие записи (тот же день недели — врачи работают): у Pavel — через две недели у другого врача, а
        # раньше неё отменённая; у Ana — тем же днём позже, у другого врача; у Vasile — только отменённая
        ahead = lambda n: (d0 + timedelta(days=n)).isoformat()  # noqa: E731
        for when, who, ph in (("09:00", "Pavel Moraru", tel), ("14:00", "Vasile Lupu", "069300302")):
            add_appt(c, ahead(7), when, who, ph)
            c.post_json(f"/api/schedule/appointments/{appt_id(c, ahead(7), who)}/status", {"to": "cancelled"})
        add_appt(c, ahead(14), "11:30", "Pavel Moraru", tel, doctor="d3", service="pain")
        add_appt(c, day, "16:30", "Ana Nouă", "069300301", doctor="d3")
        c.post_json("/api/schedule/notes", {"date": day, "time": "16:00", "doctor": "d2",
                                           "text": "Livrare materiale"})
        blocks = {b["name"]: b for b in _blocks(day_model(c, day)["canvas"])
                  if b["kind"] == "appt"}
        pav, ana = blocks["Pavel Moraru"]["pid"], blocks["Ana Nouă"]["pid"]
        mar = blocks["Maria Sanatoasa"]["pid"]
        c.post_json(f"/api/patients/{mar}/anamneza", {"flags": [panam.NONE_KEY]})
        for kind, text in (("allergy", "Alergie: penicilină"),
                           ("medication", "Anticoagulant: Xarelto 20 mg")):
            c.post_json(f"/api/patients/{pav}/alerts", {"kind": kind, "text": text})
        c.post_json(f"/api/patients/{pav}/anamneza",
                    {"flags": ["cardio", "coagulare"], "boli": "", "anestezie": "",
                     "medicamente": "Xarelto 20 mg/zi, Concor 5 mg",
                     "alergii": "penicilină, latex"})
        c.post_json(f"/api/patients/{ana}/alerts",
                    {"kind": "warning", "text": "Sarcină, trimestrul II"})
        c.post_json(f"/api/patients/{ana}/anamneza", {"flags": ["sarcina"]})
        for tooth, proc, price in (("46", "Implant", "9500"), ("45", "Obturație compozit", "900"),
                                   ("36", "Tratament endodontic", "1200")):
            c.post_json(f"/api/patients/{pav}/plan", {"tooth": tooth, "procedure": proc,
                                                     "doctor": "Dr. Activ Doi", "price": price,
                                                     "due_date": ""})
        items = {it["procedure"]: it["id"] for it in
                 _j(c.get(f"/api/patients/{pav}"))["data"]["plan"]["items"]}
        endo = items["Tratament endodontic"]
        c.post_json(f"/api/patients/{pav}/plan/{items['Implant']}/status", {"to": "in_lucru"})
        c.post_json(f"/api/patients/{pav}/plan/{endo}/status", {"to": "in_lucru"})
        c.post_json(f"/api/patients/{pav}/plan/{endo}/status", {"to": "finalizat"})
        c.post_json(f"/api/patients/{pav}/payments", {"amount": "500", "method": "card", "note": ""})
        # бланки: Pavel подписал 195 и согласие к плану, Ana — опросник, Maria — всё, но позиция плана легла
        # после её согласия; у Elena план без согласия; скан Vasile — чужой категории и бланк не закрывает
        ele, vas = blocks["Elena Doua"]["pid"], blocks["Vasile Lupu"]["pid"]
        plan_row = lambda tooth, proc: {"tooth": tooth, "procedure": proc, "doctor": "Dr. Activ Doi",  # noqa: E731
                                        "price": "1500", "due_date": ""}
        c.post_json(f"/api/patients/{ele}/plan", plan_row("11", "Coroană ceramică"))
        # даты в секундах: согласие той же секунды, что правка плана, — уже «план изменён после подписи»
        time.sleep(1.1)
        scans = [c.post_file(f"/api/patients/{pid_}/documents", "file", f"{cat}.png", PNG,
                             mime="image/png", category=cat).msg
                 for pid_, cat in ((pav, "acord195"), (pav, "acord_plan"), (ana, "chestionar"),
                                   (mar, "acord195"), (mar, "chestionar"), (mar, "acord_plan"),
                                   (vas, "radiografie"))]
        c.post_json(f"/api/patients/{mar}/plan", plan_row("21", "Obturație compozit"))
        res.check("засев: сканы бланков легли", scans, ["ok_doc"] * 7)
        # заказы в лабораторию: у Pavel — d2 со сроком после дня и просроченный (отправлен в день визита 40 дней
        # назад), d3 и отменённый; у Ana — без врача; у Vasile — готовый; у Maria — принятый
        lab_id = _j(c.post_json("/api/settings/lab/item", {"name": "Dental Lab Prim", "days": 3}))["data"]["id"]
        lab_codes, nrs = [], {}

        def order(tag: str, pid_: int, dk: str, sent: str, due: str, then: str = "") -> None:
            r_ = c.post_json("/api/lab/order", {"pid": pid_, "lab_id": lab_id, "doctor_id": dk, "sent_on": sent,
                                                "due_on": due, "items": [{"work": "Coroană", "teeth": [26]}]})
            lab_codes.append(r_.msg)
            oid = _j(r_)["data"]["id"]
            nrs[tag] = _j(r_)["data"]["nr"]
            if then == "anulat":
                lab_codes.append(c.post_json(f"/api/lab/order/{oid}/cancel", {"why": "Renunțat"}).msg)
            elif then:
                lab_codes.append(c.post_json(f"/api/lab/order/{oid}/step", {"to": then}).msg)
        order("vine", pav, "d2", today.isoformat(), ahead(5))
        order("late", pav, "d2", past(40), past(35))
        order("d3", pav, "d3", today.isoformat(), ahead(20))
        order("off", pav, "d2", today.isoformat(), ahead(5), "anulat")
        order("free", ana, "", past(2), today.isoformat())
        order("gata", vas, "d2", past(5), past(1), "gata")
        order("in", mar, "d2", past(5), past(1), "primit")
        res.check("засев: заказы в лабораторию легли",
                  lab_codes, ["ok_lab_new"] * 4 + ["ok_lab_cancel", "ok_lab_new", "ok_lab_new", "ok_lab_step",
                                                    "ok_lab_new", "ok_lab_step"])

        m = day_model(c, day, doctor="d2")
        ids = {b["name"]: str(b["id"]) for b in _blocks(m["canvas"]) if b["kind"] == "appt"}
        elena = {b["time"]: str(b["id"]) for b in _blocks(m["canvas"])
                 if b["kind"] == "appt" and b["name"] == "Elena Doua"}
        x = m.get("extras") or {}
        res.check("факты — у каждого визита дня врача с пациентом, без заметки и чужих",
                  sorted(x), sorted([*(ids[n] for n in ("Pavel Moraru", "Ana Nouă", "Vasile Lupu",
                                                        "Maria Sanatoasa")), *elena.values()]))
        res.check("две записи в день: у первой следующая — вторая, у второй — нет; первая — прошлый визит второй",
                  ((x.get(elena.get("13:00", ""), {}).get("next") or {}).get("time"),
                   x.get(elena.get("16:00", ""), {}).get("next"),
                   [v["date"] for v in x.get(elena.get("16:00", ""), {}).get("last", [])]),
                  ("16:00", None, [day]))
        p = x.get(ids["Pavel Moraru"], {})
        consult = blocks["Ana Nouă"]["service"]
        res.check("Pavel: пятый визит; прошлые — последний первым, не больше трёх, первый — с графой "
                  "«Tratament» дневника (отмена и неявка — не визиты)",
                  (p.get("nth"), p.get("last")),
                  (5, [{"date": past(40), "what": "Extracție 46"}, {"date": past(70), "what": consult},
                       {"date": past(100), "what": consult}]))
        res.check("Pavel: следующая запись — первая после этого визита у любого врача; отменённая — не запись",
                  p.get("next"),
                  {"date": ahead(14), "time": "11:30",
                   "what": next(b["service"] for b in _blocks(day_model(c, ahead(14))["canvas"])
                                if b["kind"] == "appt" and b["name"] == "Pavel Moraru")})
        res.check("Pavel: риски без дублей — «Xarelto» и «penicilină» анамнеза и "
                  "галочка «coagulare» ушли, «Concor» и «latex» остались",
                  [(r_["text"], r_["tone"], r_["icon"]) for r_ in p.get("risks", [])],
                  [("Alergie: penicilină", "orange", "sos"),
                   ("Anticoagulant: Xarelto 20 mg", "orange", "pill"),
                   ("latex", "amber", "sos"), ("Concor 5 mg", "amber", "pill"),
                   ("Boli cardiovasculare", "amber", "")])
        res.check("подсказка свободного поля называет поле, галочки — полностью",
                  [r_["title"] for r_ in p.get("risks", [])][2:],
                  ["Alergii: latex", "Medicamente: Concor 5 mg",
                   "Boli cardiovasculare / hipertensiune"])
        res.check("Pavel: активный план с номерами зубов, «în lucru» отмечен; "
                  "финализированное — не план",
                  (p.get("plan"), p.get("anam")),
                  ([{"tooth": 46, "proc": "Implant", "work": True},
                    {"tooth": 45, "proc": "Obturație compozit", "work": False}], True))
        # набор ключей, а не «нет debt»: деньги вернулись бы и под другим
        # именем (balance, sold), а у Pavel долг 700 есть — было бы что везти.
        res.check("денег в фактах нет: ни debt, ни ключа сверх одиннадцати",
                  sorted({k for v in x.values() for k in v}),
                  ["anam", "denies", "docs", "lab", "last", "late_cancel", "next", "noshow", "nth", "plan", "risks"])
        res.check("Pavel: неявки за 12 месяцев — одна; отмена — не неявка", p.get("noshow"), [past(20)])
        res.check("Pavel: отмена без «кто отменил» — неизвестно чья, в поздние не идёт", p.get("late_cancel"), [])
        mark = lambda tag, state, due: {"nr": nrs[tag], "state": state, "due": due,  # noqa: E731
                                        "work": "Coroană", "lab": "Dental Lab Prim"}
        res.check("лаборатория: работа не в клинике — у врача заказа или без врача; срок первым; d3, отменённый "
                  "и принятый — без метки",
                  {n: x.get(ids[n], {}).get("lab") for n in ("Pavel Moraru", "Ana Nouă", "Vasile Lupu",
                                                              "Maria Sanatoasa")},
                  {"Pavel Moraru": [mark("late", "neprimita", past(35)), mark("vine", "vine", ahead(5))],
                   "Ana Nouă": [mark("free", "neprimita", today.isoformat())],
                   "Vasile Lupu": [mark("gata", "gata", past(1))],
                   "Maria Sanatoasa": []})
        res.check("лаборатория: у пациента без заказов — пусто", [x.get(e, {}).get("lab") for e in elena.values()],
                  [[], []])
        blk = {str(b["id"]): b for b in _blocks(m["canvas"]) if b["kind"] == "appt"}
        res.check("окно визита: метки лаборатории в карточке и блоке — те же, что в фактах; пусто — ключа нет",
                  {i: (m["cards"][i].get("lab"), blk[i].get("lab")) for i in x},
                  {i: (f_["lab"] or None, f_["lab"] or None) for i, f_ in x.items()})
        m_all = day_model(c, day)
        live = _j(c.get(f"/api/schedule/live?screen=panel&date={day}"))["data"]
        live_blk = {str(b["id"]): b for b in _blocks(live["canvas"]) if b["kind"] == "appt"}
        res.check("окно визита: общий день и живая главная несут те же метки (врач — самого визита)",
                  ({i: m_all["cards"][i].get("lab") for i in x}, {i: live_blk[i].get("lab") for i in x}),
                  ({i: f_["lab"] or None for i, f_ in x.items()},) * 2)
        who = {"Pavel Moraru": pav, "Ana Nouă": ana, "Vasile Lupu": vas, "Maria Sanatoasa": mar}
        res.check("бланки дня: три бланка × нет / подписан / план изменён после подписи / не нужен",
                  {**{n: [(d_["key"], d_["state"]) for d_ in x.get(ids[n], {}).get("docs", [])] for n in who},
                   **{t: [(d_["key"], d_["state"]) for d_ in x.get(e, {}).get("docs", [])]
                      for t, e in elena.items()}},
                  {"Pavel Moraru": [("chestionar", "none")],
                   "Ana Nouă": [("acord195", "none")],
                   "Vasile Lupu": [("acord195", "none"), ("chestionar", "none")],
                   "Maria Sanatoasa": [("acord_plan", "stale")],
                   "13:00": [("acord195", "none"), ("acord_plan", "none"), ("chestionar", "none")],
                   "16:00": [("acord195", "none"), ("acord_plan", "none"), ("chestionar", "none")]})

        def tab(pid_: int) -> list:
            """Неподписанное по вкладке «Documente» фиши: нужный бланк без подписи или со `stale`."""
            fs = _j(c.get(f"/api/patients/{pid_}"))["data"]["forms"]
            return [(f["key"], "none" if f["signed"] is None else "stale", f["sign"]) for f in fs
                    if f["key"] in ("acord195", "acord_plan", "chestionar")
                    and not (f["key"] == "acord_plan" and not f.get("n_active"))
                    and (f["signed"] is None or f.get("stale"))]
        res.check("«Documente» фиши и карточка дня — один ответ (бланк, состояние, подпись на экране)",
                  {n: [(d_["key"], d_["state"], d_["sign"]) for d_ in x.get(ids[n], {}).get("docs", [])]
                   for n in [*who, "Elena Doua"]},
                  {n: tab(pid_) for n, pid_ in [*who.items(), ("Elena Doua", ele)]})
        all_blk = {str(b["id"]): b for b in _blocks(m_all["canvas"]) if b["kind"] == "appt"}
        res.ok("засев: у дня врача есть бланки без подписи — иначе проверка ниже пустая",
               any(f_["docs"] for f_ in x.values()), f"{[f_['docs'] for f_ in x.values()]}")
        res.check("бланки: блок дня врача, его карточка, общий день и живая главная — те же, что в фактах; "
                  "всё подписано — ключа нет",
                  {i: (blk[i].get("docs"), m["cards"][i].get("docs"), all_blk[i].get("docs"),
                       live_blk[i].get("docs")) for i in x},
                  {i: (f_["docs"] or None,) * 4 for i, f_ in x.items()})
        res.check("опросник без анамнеза на экране не подписать — нечего печатать",
                  [d_["sign"] for e in (ids["Vasile Lupu"], elena.get("13:00", ""))
                   for d_ in x.get(e, {}).get("docs", []) if d_["key"] == "chestionar"],
                  [False, False])
        res.check("Pavel: анамнез с болезнями — denies нет", p.get("denies"), None)
        a = x.get(ids["Ana Nouă"], {})
        res.check("Ana: новая, «Sarcină» галочкой не дублирует atenționare",
                  (a.get("nth"), a.get("last"), [r_["text"] for r_ in a.get("risks", [])],
                   a.get("plan")),
                  (1, [], ["Sarcină, trimestrul II"], []))
        res.check("Ana: неявок нет", a.get("noshow"), [])
        res.check("Ana: следующая — тем же днём позже, у другого врача",
                  (a.get("next") or {}).get("date"), day)
        res.check("Ana: время следующей — по часам клиники", (a.get("next") or {}).get("time"), "16:30")
        v = x.get(ids["Vasile Lupu"], {})
        res.check("Vasile: анамнез не собран — флагом, слово рисует экран",
                  (v.get("anam"), v.get("risks"), v.get("denies")), (False, [], None))
        res.check("Vasile: будущая только отменённая — следующей записи нет", v.get("next"), None)
        mf = x.get(ids["Maria Sanatoasa"], {})
        res.check("Maria: заявила, что здорова — анамнез есть, рисков нет, denies = дата "
                  "опроса ISO по часам клиники (слово рисует экран)",
                  (mf.get("anam"), mf.get("risks"), mf.get("denies")),
                  (True, [], clinic_today().isoformat()))
        res.check("Maria: ни следующей записи, ни прошлых", (mf.get("next"), mf.get("last")), (None, []))
        res.ok("факты не зависят от момента запроса (ни одного «сейчас»)",
               day_model(c, day, doctor="d2")["extras"] == x)
        # прошлый день: следующая — после ТОГО визита, а не после «сегодня»
        def next_on(d: str) -> dict:
            m_ = day_model(c, d, doctor="d2")
            aid = next(str(b["id"]) for b in _blocks(m_["canvas"])
                       if b["kind"] == "appt" and b["name"] == "Pavel Moraru")
            return (m_.get("extras") or {}).get(aid, {}).get("next") or {}
        res.check("прошлый день: за визитом 70 дней назад — визит 40 дней назад, хоть он и в прошлом",
                  next_on(past(70)).get("date"), past(40))
        res.check("прошлый день: за визитом 40 дней назад отмена и неявка — не записи, следующая — день экрана",
                  (next_on(past(40)).get("date"), next_on(past(40)).get("time")), (day, "09:00"))
        m70 = day_model(c, past(70), doctor="d2")
        res.check("прошлый день: заказ, отправленный в день визита или позже, — не метка этого визита",
                  [(m_.get("extras") or {}).get(str(b["id"]), {}).get("lab")
                   for m_ in (m70, day_model(c, past(40), doctor="d2")) for b in _blocks(m_["canvas"])
                   if b["kind"] == "appt" and b["name"] == "Pavel Moraru"],
                  [[], []])

        def on_d3(d_: str, who_: str) -> list | None:
            m_ = day_model(c, d_, doctor="d3")
            return next(((m_.get("extras") or {}).get(str(b["id"]), {}).get("lab") for b in _blocks(m_["canvas"])
                         if b["kind"] == "appt" and b["name"] == who_), None)
        res.check("лаборатория у d3: свой заказ и заказ без врача — да, заказы d2 — нет",
                  (on_d3(ahead(14), "Pavel Moraru"), on_d3(day, "Ana Nouă"), on_d3(day, "Ion Strain")),
                  ([mark("d3", "vine", ahead(20))], [mark("free", "neprimita", today.isoformat())], []))
        res.check("прошлый день: бланки — как сейчас во вкладке «Documente», не на день экрана",
                  [(m70.get("extras") or {}).get(str(b["id"]), {}).get("docs") for b in _blocks(m70["canvas"])
                   if b["kind"] == "appt" and b["name"] == "Pavel Moraru"],
                  [p.get("docs")])

        # неявки — свой день, чтобы не трогать d0: окно — 365 дней до НАЧАЛА дня экрана, раньше начала визита
        dd = d0 + timedelta(days=21)
        back = lambda n: (dd - timedelta(days=n)).isoformat()  # noqa: E731
        dor, dtel = "Dorin Lipsa", "069300306"
        for when in (back(366), back(365), back(60), back(10), (dd + timedelta(days=7)).isoformat()):
            add_appt(c, when, "09:00", dor, dtel)
            old_status(s, appt_id(c, when, dor), "noshow")
        for when in ("11:00", "17:00", "18:00"):
            add_appt(c, dd.isoformat(), when, dor, dtel)
        dor_id = lambda m_: {b["time"]: str(b["id"]) for b in _blocks(m_["canvas"])  # noqa: E731
                             if b["kind"] == "appt" and b["name"] == dor}
        old_status(s, dor_id(day_model(c, dd.isoformat()))["17:00"], "noshow")
        md = day_model(c, dd.isoformat(), doctor="d2")
        nd = {t: (md.get("extras") or {}).get(i, {}).get("noshow") for t, i in dor_id(md).items()}
        res.check("неявки: три в окне, свежие первыми; старше 365 дней от дня экрана, после дня и позже визита "
                  "в тот же день — не в счёт; сам визит-неявка себя не считает",
                  nd, {"11:00": [back(10), back(60), back(365)],
                       "17:00": [back(10), back(60), back(365)],
                       "18:00": [dd.isoformat(), back(10), back(60), back(365)]})
        res.check("неявки без единого визита: первый визит («Pacient nou») и три неявки разом",
                  ((md.get("extras") or {}).get(dor_id(md)["11:00"], {}).get("nth"), len(nd["11:00"] or [])), (1, 3))
        res.ok("неявки: два одинаковых запроса — одни факты",
               day_model(c, dd.isoformat(), doctor="d2")["extras"] == md["extras"])

        # поздние отмены — тот же день dd: в счёт только «a anulat pacientul» меньше чем за сутки до начала
        lid, ltel = "Lidia Anulari", "069300307"
        cancels = ((past(5), "pacient"), (past(6), "clinica"), (past(7), ""), (past(4), "pacient"),
                   (past(400), "pacient"), ((d0 + timedelta(days=7)).isoformat(), "pacient"))
        for when, by in cancels:
            add_appt(c, when, "08:00", lid, ltel)
        # past(4): «nu vin» ссылкой за трое суток до начала — стойка нажала «Anulează» позже, отмена не поздняя
        con = sqlite3.connect(str(s.dir / "dental.db"), timeout=5)
        try:
            con.execute(
                "INSERT INTO sms_links(code, kind, appt_id, patient_id, starts_key, state, until_at, created_at, "
                "answer_at) SELECT 'LDNVN4', 'confirm', id, patient_id, strftime('%Y-%m-%dT%H:%M:%SZ', starts_at), "
                "'no', starts_at, starts_at, strftime('%Y-%m-%dT%H:%M:%S+00:00', starts_at, '-3 days') "
                "FROM appointments WHERE id = ?", (appt_id(c, past(4), lid),))
            con.commit()
        finally:
            con.close()
        for when, by in cancels:
            r = c.post_json(f"/api/schedule/appointments/{appt_id(c, when, lid)}/status",
                            {"to": "cancelled", **({"by": by} if by else {})})
            res.check(f"засев: отмена {when} ({by or 'без выбора'})", r.status, 200)
        add_appt(c, dd.isoformat(), "14:00", lid, ltel)
        ml = day_model(c, dd.isoformat(), doctor="d2")
        lb = next(b for b in _blocks(ml["canvas"]) if b["kind"] == "appt" and b["name"] == lid)
        res.check("поздние отмены: только пациентом и меньше чем за сутки; клиникой, без выбора, ответ ссылкой "
                  "заранее, за сутки и раньше, старше 365 дней — не в счёт",
                  (ml.get("extras") or {}).get(str(lb["id"]), {}).get("late_cancel"), [past(5)])
        res.ok("поздние отмены: два одинаковых запроса — одни факты",
               day_model(c, dd.isoformat(), doctor="d2")["extras"] == ml["extras"])
        marks = lambda pid_, d_: _j(c.get(f"/api/schedule/patient/{pid_}/marks?date={d_}"))["data"]  # noqa: E731
        dpid = next(b["pid"] for b in _blocks(ml["canvas"]) if b["kind"] == "appt" and b["name"] == dor)
        res.check("окно записи: тот же счёт на день записи — неявки дня записи в счёт, отмены по тому же правилу",
                  (marks(lb["pid"], dd.isoformat()), marks(dpid, dd.isoformat())),
                  ({"noshow": [], "late_cancel": [past(5)], "lab": []},
                   {"noshow": [dd.isoformat(), back(10), back(60), back(365)], "late_cancel": [], "lab": []}))
        res.check("окно записи: без входа — 401",
                  Client(s.url).get(f"/api/schedule/patient/{lb['pid']}/marks?date={day}").status, 401)

        general = day_model(c, day)
        live = _j(c.get(f"/api/schedule/live?screen=panel&date={day}"))["data"]
        res.check("у общего дня и у живого канала фактов нет",
                  ("extras" in general, "extras" in live), (False, False))
        res.ok("блоки канвы фактов не несут (едут в каждый опрос главной)",
               not any(k in b for b in _blocks(live["canvas"]) for k in ("risks", "nth", "plan")),
               f"{sorted(_blocks(live['canvas'])[0])}")
        gcal = general.get("minical") or {}
        gcells = {c_["date"]: c_ for w in gcal.get("weeks", []) for c_ in w}
        res.check("календарь общего дня: ссылки — на общий день, точки всех врачей",
                  (gcells.get(day, {}).get("href"), gcal.get("prev", {}).get("href", "").split("?")[0],
                   gcells.get(day, {}).get("selected"), gcells.get(other, {}).get("busy")),
                  (f"/admin/all?date={day}", "/admin/all", True, True))

        cal = m.get("minical") or {}
        cells = {c_["date"]: c_ for w in cal.get("weeks", []) for c_ in w}
        res.check("календарь врача: ссылки дня и месяца — на день этого врача",
                  (cells.get(day, {}).get("href"),
                   cal.get("next", {}).get("href", "").split("?")[0]),
                  (f"/admin/doctor/d2?date={day}", "/admin/doctor/d2"))
        live_busy = {c_["date"]: c_["busy"] for w in live["minical"]["weeks"] for c_ in w}
        res.check("точки — дни с записями ЭТОГО врача: свой день есть, день "
                  "одного d3 — только у главной",
                  (cells.get(day, {}).get("busy"), cells.get(other, {}).get("busy"),
                   live_busy.get(other)),
                  (True, False, True))
        res.check("выбранный день — день экрана", cells.get(day, {}).get("selected"), True)

        # ответ действия — свежий день экрана, с фактами (`_done`)
        r = c.post_json(f"/api/schedule/appointments/{ids['Vasile Lupu']}/comment"
                        f"?date={day}&doctor=d2", {"comment": "Sună înainte"})
        res.check("ответ действия на дне врача несёт факты",
                  (r.msg, sorted(_j(r).get("data", {}).get("extras", {}))),
                  ("ok_comment", sorted(x)))
