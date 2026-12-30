"""Карточка клиники в каталоге (catalog.py): шаг 29, поля, видимость, кабинет, одобрение, выключатель раздела."""
import html
import json
import pathlib
import re
import sqlite3
import sys
import tempfile
import urllib.parse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import archive, catalog, config, db, terms, views  # noqa: E402
from test_branches import BANK_ENV, DIRECTOR, MAIN, _add, _enter, _register, _sql, _token_of  # noqa: E402
from test_contlink import _link, _open  # noqa: E402

ENV = {**BANK_ENV, "DP_TRIAL_MODE": "auto"}
NOW = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
HOURS = [["09:00", "19:00"]] * 5 + [["09:00", "14:00"], []]
FORM = {"name": "Exemplu Dent", "city": "Chișinău", "sector": "Centru", "addr_ro": "bd. Model 12",
        "addr_ru": "бул. Модел, 12", "way": "Etajul 1", "phone": "+373 22 000 012", "langs": ["ro", "ru"],
        "dirs": ["terapie", "chirurgie"], "opens": [h[0] if h else "" for h in HOURS],
        "closes": [h[1] if h else "" for h in HOURS], "shut": ["6"], "shown": "1", "terms": "1"}
EVIL = "<script>alert(1)</script>'\"&"


@contextmanager
def _switched(on: bool, now: datetime | None = None):
    """Окружение сервера, в котором раздел открыт или закрыт; `now` останавливает часы страниц пациента."""
    clock = (f"import datetime\nimport app.routes_patient\n"
             f"app.routes_patient._now = lambda: datetime.datetime.fromisoformat({now.isoformat()!r})\n") if now else ""
    with tempfile.TemporaryDirectory(prefix="dp_card_on_") as d:
        pathlib.Path(d, "sitecustomize.py").write_text(
            f"import sys\nsys.path.insert(0, {str(CLOUD)!r})\nimport app.catalog\napp.catalog.ON = {on}\n{clock}",
            encoding="utf-8")
        yield {**ENV, "PYTHONPATH": d}


@contextmanager
def _mem(last: int = db.SCHEMA_VERSION):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE schema_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    for step in range(1, last + 1):
        db.apply_step(con, step)
    con.execute("PRAGMA foreign_keys=ON")
    was = config.DB_PATH
    # рядом с базой лежит файл половин PIN: своя папка каждому
    with tempfile.TemporaryDirectory(prefix="dp_mem_", ignore_cleanup_errors=True) as d:
        config.DB_PATH = pathlib.Path(d) / "cloud.db"
        try:
            yield con
        finally:
            config.DB_PATH = was
            con.close()


def _clinic(con, cid: str = "c1", plan: str = "standard", days: int = 30, grace: int = 14):
    con.execute("INSERT INTO clinics(id, name, created_at) VALUES(?, 'Clinica', '2026-01-01T00:00:00Z')", (cid,))
    con.execute("INSERT INTO subscriptions(clinic_id, plan, valid_until, grace_days, updated_at) VALUES(?,?,?,?,?)",
                (cid, plan, (NOW + timedelta(days=days)).strftime(db.TS), grace, "2026-01-01T00:00:00Z"))
    return _row(con, cid)


def _row(con, cid: str = "c1"):
    return con.execute("SELECT * FROM clinics WHERE id=?", (cid,)).fetchone()


def _fields(**over) -> dict:
    f, code = catalog.clean({**FORM, **over})
    assert not code, code
    return f


def _msg(r) -> str:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r.location).query)).get("msg", "")


def _pane(body: str, key: str) -> str:
    i = body.find(f"<section class='pane' data-pane='{key}'>")
    return body[i:body.find("</section>", i)] if i >= 0 else ""


def _paid(s: Server, cid: str, days: int = 200, grace: int = 14) -> None:
    until = (datetime.now(timezone.utc) + timedelta(days=days)).strftime(db.TS)
    _sql(s, "UPDATE subscriptions SET plan='standard', valid_until=?, grace_days=? WHERE clinic_id=?", until, grace, cid)


def suite_schema(res: Result) -> None:
    with _mem(28) as con:
        con.execute("INSERT INTO clinics(id, name, created_at) VALUES('old', 'Veche', '2026-01-01T00:00:00Z')")
        db.apply_step(con, 29)
        db.apply_step(con, 31)      # правит карточку нынешний код, ему нужна и колонка перерыва
        saved = catalog.save(con, "old", _fields(), True, "a@x.md")
        db.apply_step(con, 29)
        res.ok("шаг 29 на прежней базе и повтор шага: клиника и карточка на месте",
               saved == catalog.SAVED and catalog.card(con, "old")["name"] == FORM["name"] and db.SCHEMA_VERSION >= 29)
        res.check("qr_stats: только счётчики по месяцам", [r[1] for r in con.execute("PRAGMA table_info(qr_stats)")],
                  ["clinic_id", "month", "scans", "cereri"])
    with _mem() as con:
        _clinic(con)
        catalog.save(con, "c1", _fields(), True, "a@x.md")
        code = catalog.code(con, "c1")
        con.execute("INSERT INTO qr_stats(clinic_id, month, scans) VALUES('c1', '2026-12', 3)")
        res.ok("код: шесть знаков, выдан один раз", re.fullmatch(r"[A-Z2-9]{6}", code) and catalog.code(con, "c1") == code)
        con.execute("UPDATE clinics SET archived_at='2026-12-01T00:00:00Z' WHERE id='c1'")
        con.execute("DELETE FROM subscriptions")
        archive.delete(con, _row(con), "probă", archive.CONFIRM_WORD, "oleg")
        left = [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("clinics", "clinic_cards", "qr_stats")]
        res.check("удаление клиники с карточкой: карточка и счётчики стёрты", left, [0, 0, 0])
        res.check("код удалённой клиники остаётся занятым, без клиники",
                  [tuple(r) for r in con.execute("SELECT code, clinic_id FROM card_codes")], [(code, None)])
        _clinic(con, "c2")
        real, seq = catalog.secrets.choice, iter(code + "ABCDEF")
        catalog.secrets.choice = lambda _a: next(seq)
        try:
            res.check("занятый код второй клинике не достаётся", catalog.code(con, "c2"), "ABCDEF")
        finally:
            catalog.secrets.choice = real


def suite_clean(res: Result) -> None:
    f = _fields()
    res.check("часы: семь дней, закрытый день пуст", f["hours"], HOURS)
    res.check("город — только из списка", _fields(city="Atlantida")["city"], "")
    res.check("направления и языки — только известные, в своём порядке",
              (_fields(dirs=["chirurgie", "x", "terapie"])["dirs"], _fields(langs=["en", "<b>", "ro"])["langs"]),
              (["terapie", "chirurgie"], ["ro", "en"]))
    res.check("длина полей обрезана сервером",
              [len(_fields(**{k: "a" * 5000})[k]) for k in ("name", "sector", "addr_ro", "addr_ru", "way")],
              [catalog.NAME_MAX, catalog.SECTOR_MAX, catalog.ADDR_MAX, catalog.ADDR_MAX, catalog.WAY_MAX])
    res.check("переносы, управляющие и невидимые знаки не проходят",
              _fields(name="A\r\nB\x00\u202eC\u200b  D")["name"], "A BC D")
    bad = ("069", "abc12345678", "+373 22 000 012 <b>", "javascript:12345678", "1" * 16, "٠٦٩١٢٣٤٥٦", "22 000 012; 13")
    res.check("телефон: чужие знаки и длина — отказ", [catalog.clean({**FORM, "phone": p})[1] for p in bad],
              [catalog.BAD_PHONE] * len(bad))
    res.check("телефон: обычные записи и пустой принимаются",
              [catalog.clean({**FORM, "phone": p})[1] for p in ("022 000 012", "+373 (69) 00-00-12", "")], [""] * 3)
    mon = FORM["closes"][1:]
    res.check("часы: закрытие не позже открытия, половина дня, не время — отказ",
              [catalog.clean({**FORM, "closes": [x, *mon]})[1] for x in ("09:00", "08:00", "", "24:00", "19:00<b>")],
              [catalog.BAD_HOURS] * 5)
    res.ok("адрес карты — наш, адрес клиники в нём закодирован",
           (u := catalog.map_url(_fields(addr_ro="x&y=1#z\"'>, 1"))).startswith("https://www.google.com/maps/search/?api=1&query=")
           and not set("#\"'<> ") & set(u) and u.count("&") == 1, u)


def _lunch(*rows, **over) -> tuple[list | None, str]:
    """Перерывы, как их шлёт форма: строка — (с, до, дни)."""
    f, wrong = catalog.clean({**FORM, "pauza_de": [r[0] for r in rows], "pauza_la": [r[1] for r in rows],
                              "pauza_zi": [f"{n}:{i}" for n, r in enumerate(rows) for i in r[2]], **over})
    return f["pauza"], wrong


def suite_pause(res: Result) -> None:
    """Перерыв: часы вводят один раз и отмечают дни; отказ называет день."""
    one, two = ["13:00", "14:00"], ["11:00", "11:30"]
    res.check("перерыв ложится на отмеченные дни", _lunch((*one, range(5)), ("", "", ())), ([one] * 5 + [[], []], ""))
    res.check("второй перерыв — для других дней", _lunch((*one, (0, 2)), (*two, (1, 5))), ([one, two, one, [], [], two, []], ""))
    res.check("пустые строки — без перерыва", _lunch(("", "", ()), ("", "", ())), ([[]] * 7, ""))
    res.check("наполовину, конец не позже начала, не время — отказ",
              [_lunch((a, b, (0,)))[1] for a, b in (("13:00", ""), ("", "14:00"), ("14:00", "13:00"), ("13:00", "13:00"), ("13", "14:00"), ("", ""))],
              [catalog.BAD_PAUSE] * 6)
    res.check("часы без единого дня — отказ", _lunch((*one, ()))[1], catalog.PAUSE_DAYS)
    res.check("день в двух перерывах — отказ с этим днём", _lunch((*one, (0, 1)), (*two, (1,)))[1], catalog.PAUSE_TWICE + "1")
    res.check("вне часов дня и вплотную к ним — отказ с этим днём",
              [_lunch((a, b, d))[1] for a, b, d in ((*one, (0, 5)), ("09:00", "10:00", (2,)), ("18:00", "19:00", (3,)))],
              [catalog.PAUSE_OUT + d for d in "523"])
    res.check("закрытый день перерыва не берёт", (_lunch((*one, (0, 6)))[0][6], _lunch((*one, (6,)))[1]), ([], catalog.PAUSE_DAYS))
    said = [views.CONT_MSG[c + str(i)] for c in (catalog.PAUSE_OUT, catalog.PAUSE_TWICE) for i in range(7)]
    res.ok("слова отказа начинаются с дня", all(s.startswith(catalog.DAYS[i % 7].capitalize() + ":") for i, s in enumerate(said)), said)
    res.ok("слова отказа без дня есть", all(k in views.CONT_MSG for k in (catalog.BAD_PAUSE, catalog.PAUSE_DAYS)))
    with _mem(30) as con:
        _clinic(con)
        con.execute("INSERT INTO clinic_cards(clinic_id, name, hours, edited_at, edited_by) VALUES('c1', 'X', ?, '2026-01-01T00:00:00Z', 'a')",
                    (json.dumps(HOURS),))
        db.apply_step(con, 31)
        db.apply_step(con, 31)
        old = catalog.card(con, "c1")
        res.check("шаг 31 и его повтор: прежняя карточка читается без перерыва", (old["pauza"], catalog.week(old)), ([[]] * 7, HOURS))
        lunch = {**_fields(), "pauza": [one] * 5 + [[], []]}
        catalog.save(con, "c1", lunch, True, "a@x.md")
        cut = [["09:00", *one, "19:00"]] * 5 + [["09:00", "14:00"], []]
        res.check("неделя — отрезками, часы в базе прежнего вида", (catalog.week(catalog.card(con, "c1")), catalog.card(con, "c1")["hours"]), (cut, HOURS))
        catalog.save(con, "c1", _fields(way="Etajul 3"), True, "a@x.md")
        res.check("страница без строк перерыва его не стирает", catalog.card(con, "c1")["pauza"], lunch["pauza"])
        n = con.execute("SELECT count(*) FROM audit").fetchone()[0]
        catalog.save(con, "c1", {**lunch, "way": "Etajul 3"}, True, "a@x.md")
        res.check("тот же перерыв ещё раз — журнал молчит", con.execute("SELECT count(*) FROM audit").fetchone()[0], n)
        con.execute("UPDATE clinic_cards SET hours=?", (json.dumps([["14:00", "19:00"]] * 7),))
        res.check("перерыв вне часов дня не показывается", catalog.week(catalog.card(con, "c1")), [["14:00", "19:00"]] * 7)
        catalog.save(con, "c1", {**lunch, "pauza": [[]] * 7}, True, "a@x.md")
        res.check("убранный перерыв стёрт", catalog.card(con, "c1")["pauza"], [[]] * 7)


def suite_pause_cabinet(res: Result) -> None:
    """Перерыв проходит кабинет и админку: форма, баннер отказа, вкладка «Каталог»."""
    form = {**FORM, "pauza_de": ["13:00", ""], "pauza_la": ["14:00", ""], "pauza_zi": [f"0:{i}" for i in range(5)]}
    with _switched(True) as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        body = _pane(c.get("/cont").body, "clinica")
        res.check("новая карточка: семь строк перерыва, видна одна", (body.count("class='pz'"), body.count("hidden data-gol")), (7, 6))
        res.check("сохранён", _msg(c.post("/cont/fisa", **form)), catalog.SAVED)
        body = _pane(c.get("/cont").body, "clinica")
        res.ok("часы и дни вернулись в форму", "name='pauza_de' value='13:00'" in body and "name='pauza_la' value='14:00'" in body
               and [f"value='0:{i}'" in "".join(re.findall(r"<input type='checkbox' name='pauza_zi'[^>]* checked>", body)) for i in range(7)]
               == [True] * 5 + [False] * 2)
        kept = _sql(s, "SELECT pauza FROM clinic_cards")
        bad = c.post("/cont/fisa", **{**form, "pauza_zi": ["0:5"]})
        res.check("отказ: в адресе код, перерыв прежний", (_msg(bad), _sql(s, "SELECT pauza FROM clinic_cards")), (catalog.PAUSE_OUT + "5", kept))
        res.ok("баннер называет день", "Sâmbătă: pauza trebuie să înceapă după deschidere" in c.get(bad.location).body)
        card = Client(s.url).login().get(f"/admin/clinics/{cid}").body
        res.ok("админка: день отрезками", "luni 09:00–13:00, 14:00–19:00; " in card and "sâmbătă 09:00–14:00; duminică închis" in card)


def suite_hidden(res: Result) -> None:
    with _mem() as con:
        _clinic(con)
        why = lambda: catalog.hidden(con, _row(con), NOW)  # noqa: E731
        res.check("карточки нет — off", why(), "off")
        catalog.save(con, "c1", _fields(phone=""), True, "a@x.md")
        con.execute("UPDATE clinic_cards SET review='ok', approved_at='2026-12-01T00:00:00Z'")
        res.check("одобрена, но без телефона — incomplete", why(), "incomplete")
        for k in ("name", "city", "addr_ro"):
            catalog.save(con, "c1", _fields(**{k: ""}), True, "a@x.md")
            res.check(f"без поля {k} — incomplete", why(), "incomplete")
        catalog.save(con, "c1", _fields(), True, "a@x.md")
        res.check("одобрена и заполнена — видна", why(), "")
        # каждая следующая причина ставится поверх прежних и обязана их заслонить
        for sql, want in (("UPDATE clinic_cards SET phone=''", "incomplete"),
                          ("UPDATE clinic_cards SET review='new'", "not_approved"),
                          ("UPDATE clinic_cards SET shown=0", "off"),
                          ("UPDATE subscriptions SET valid_until='2026-12-01T00:00:00Z', grace_days=3", "license"),
                          ("UPDATE subscriptions SET plan='trial'", "trial"),
                          ("UPDATE clinics SET revoked_at='2026-12-20T00:00:00Z'", "revoked"),
                          ("UPDATE clinics SET archived_at='2026-12-21T00:00:00Z'", "archived")):
            con.execute(sql)
            res.check(f"порядок причин: {want} заслоняет прежние", why(), want)
        for review in ("back", "off"):
            _clinic(con, f"c_{review}")
            catalog.save(con, f"c_{review}", _fields(), True, "a@x.md")
            con.execute("UPDATE clinic_cards SET review=? WHERE clinic_id=?", (review, f"c_{review}"))
            res.check(f"возвращена или снята ({review}) — not_approved",
                      catalog.hidden(con, _row(con, f"c_{review}"), NOW), "not_approved")
        _clinic(con, "c_grace", days=-3)
        catalog.save(con, "c_grace", _fields(), True, "a@x.md")
        catalog.approve(con, "c_grace", "", "oleg")
        res.check("льгота — ещё видна", catalog.hidden(con, _row(con, "c_grace"), NOW), "")
        con.execute("INSERT INTO clinics(id, name, created_at) VALUES('c_nofile', 'X', '2026-01-01T00:00:00Z')")
        res.check("файла нет — license", catalog.hidden(con, _row(con, "c_nofile"), NOW), "license")


def suite_review(res: Result) -> None:
    with _mem() as con:
        cl = _clinic(con)
        crd = lambda: catalog.card(con, "c1")  # noqa: E731
        res.check("неполная с включённым показом: сохранена, ответ — чего не хватает",
                  (catalog.save(con, "c1", _fields(phone=""), True, "a@x.md"), crd()["name"]), (catalog.MISSING, FORM["name"]))
        res.ok("неполная проверки не ждёт", not catalog.waits(cl, crd()))
        catalog.save(con, "c1", _fields(), False, "a@x.md")
        res.ok("выключенная проверки не ждёт", not catalog.waits(cl, crd()))
        catalog.save(con, "c1", _fields(), True, "a@x.md")
        res.ok("полная и включённая — ждёт", catalog.waits(cl, crd()))
        res.check("вернуть без причины нельзя", (catalog.refuse(con, "c1", " \n ", "oleg"), crd()["review"]),
                  (catalog.NEED_REASON, "new"))
        res.check("вернуть с причиной", (catalog.refuse(con, "c1", "Adresa  greșită", "oleg"), crd()["review"],
                                         crd()["review_reason"]), (catalog.RETURNED, "back", "Adresa greșită"))
        res.ok("возвращённая не ждёт", not catalog.waits(cl, crd()))
        catalog.save(con, "c1", _fields(), False, "a@x.md")
        res.check("сохранена с выключенным показом — причина остаётся", crd()["review"], "back")
        catalog.save(con, "c1", _fields(), True, "a@x.md")
        res.ok("сохранена снова — опять ждёт проверки", catalog.waits(cl, crd()))
        catalog.approve(con, "c1", crd()["edited_at"], "oleg")
        res.check("одобрена — видна, метки правки нет", (catalog.hidden(con, cl, NOW), crd()["changed"]), ("", 0))
        con.execute("UPDATE clinic_cards SET approved_at='2026-12-01T00:00:00Z'")
        catalog.save(con, "c1", _fields(way="Etajul 2"), True, "a@x.md")
        res.check("правка после одобрения: видна сразу, с меткой", (catalog.hidden(con, cl, NOW), crd()["changed"]), ("", 1))
        catalog.approve(con, "c1", crd()["edited_at"], "oleg")
        res.check("повторное «Одобрить» снимает метку, дата показа прежняя", (crd()["changed"], crd()["approved_at"]),
                  (0, "2026-12-01T00:00:00Z"))
        catalog.approve(con, "c1", "2020-01-01T00:00:00Z", "oleg")
        res.check("одобрена не та правка, что на экране, — метка остаётся", crd()["changed"], 1)
        n = con.execute("SELECT count(*) FROM audit").fetchone()[0]
        catalog.save(con, "c1", _fields(way="Etajul 2"), True, "a@x.md")
        res.check("пересохранение без правки — журнал молчит", con.execute("SELECT count(*) FROM audit").fetchone()[0], n)
        res.check("снять с показа", (catalog.refuse(con, "c1", "Date vechi", "oleg"), crd()["review"],
                                     catalog.hidden(con, cl, NOW)), (catalog.REMOVED, "off", "not_approved"))
        catalog.save(con, "c1", _fields(way="Etajul 5"), True, "a@x.md")
        res.check("снятую одно сохранение на показ не возвращает", (catalog.hidden(con, cl, NOW), catalog.waits(cl, crd())),
                  ("not_approved", True))
        catalog.approve(con, "c1", crd()["edited_at"], "oleg")
        res.check("снятую возвращает новое одобрение", catalog.hidden(con, cl, NOW), "")
        log = " ".join(r[0] or "" for r in con.execute("SELECT detail FROM audit WHERE what='card_saved'"))
        res.ok("журнал правки: названия полей, не значения", "way" in log and "Etajul" not in log and FORM["phone"] not in log, log)


def suite_cabinet(res: Result) -> None:
    with _switched(True) as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        body = _pane(c.get("/cont").body, "clinica")
        res.ok("пробный: карточка на вкладке «Clinica», подсказка про пробный, имя подставлено, телефон — нет",
               "Clinica în aplicația DentPilot" in body and "În perioada de probă pregătiți fișa." in body
               and "name='name' value='Clinica Zambet'" in body and "name='phone' value='' maxlength='24'" in body)
        res.ok("того, чего ещё нет, на экране нет", not any(w in body for w in ("Deschide în aplicație", "Pagina pe dentpilot.md")))
        res.ok("раздел включён: переключатель «Primiți cereri de programare» на экране",
               "Primiți cereri de programare" in body and "name='cereri'" in body)
        res.check("неполная — сохранена, баннер называет, чего нет",
                  _msg(c.post("/cont/fisa", **{**FORM, "phone": ""})), catalog.MISSING)
        r = c.post("/cont/fisa", **FORM)
        res.check("сохранение", (r.status, _msg(r)), (303, catalog.SAVED))
        page = c.get("/cont?msg=card_saved").body
        body = _pane(page, "clinica")
        res.ok("ждёт проверки: метка и пояснение, баннер зелёный", "așteaptă verificarea DentPilot" in body
               and "Verificăm fișa o singură dată" in body and "<div class='banner ok'" in page
               and "Fișa clinicii a fost salvată." in page)
        res.ok("поля вернулись на страницу", all(html.escape(FORM[k]) in body for k in ("sector", "addr_ru", "way", "phone"))
               and "<option selected>Chișinău</option>" in body and "value='terapie' checked" in body)
        res.check("плохой телефон — отказ, прежний цел", (_msg(c.post("/cont/fisa", **{**FORM, "phone": "abc"})),
                  _sql(s, "SELECT phone FROM clinic_cards")), (catalog.BAD_PHONE, [(FORM["phone"],)]))
        res.check("чужой Origin — 403", c.post("/cont/fisa", headers={"Origin": "https://evil.example"}, **FORM).status, 403)
        anon = Client(s.url).post("/cont/fisa", **{**FORM, "name": "Hack"})
        res.ok("без входа — на вход", anon.status == 303 and "/cont/login" in anon.location, anon.location)

        admin = Client(s.url).login()
        res.check("маршрут админки без входа не пускает",
                  Client(s.url).post(f"/admin/clinics/{cid}/card", action="approve").status in (303, 401, 403), True)
        front = admin.get("/admin").body
        card = admin.get(f"/admin/clinics/{cid}").body
        line = "Карточка клиники «Exemplu Dent» ждёт проверки"
        res.ok("«Ждёт вас» — в списке клиник и на карточке", line in front and line in _pane(card, "overview")
               and "data-tab='catalog'" in card)
        res.ok("вкладка «Каталог»: ждёт проверки, «Одобрить», «Вернуть с причиной»", all(
            w in _pane(card, "catalog") for w in ("ждёт проверки", "Одобрить</button>", "Вернуть с причиной", "bd. Model 12")))
        res.ok("ни одного id с ключом вкладки", "id='catalog'" not in card and "id='clinica'" not in page)
        go = lambda **f: _msg(admin.post(f"/admin/clinics/{cid}/card", **f))  # noqa: E731
        res.check("без причины не вернуть", go(action="refuse", reason=" "), catalog.NEED_REASON)
        res.check("вернуть", go(action="refuse", reason=f"Telefon greșit {EVIL}"), catalog.RETURNED)
        body = _pane(c.get("/cont").body, "clinica")
        res.ok("клиника видит причину, экранированной", "Fișa nu a fost aprobată: Telefon greșit" in body
               and "<script>alert" not in body)
        c.post("/cont/fisa", **FORM)
        res.check("неизвестное действие — 400", admin.post(f"/admin/clinics/{cid}/card", action="x").status, 400)
        res.check("одобрить", go(action="approve", seen=_sql(s, "SELECT edited_at FROM clinic_cards")[0][0]), catalog.APPROVED)
        res.ok("одобрена в пробном: клинике — «verificată», не «vizibilă»; админке — причина",
               "verificată de DentPilot" in (body := _pane(c.get("/cont").body, "clinica")) and "vizibilă din" not in body
               and "скрыта: пробный период" in admin.get(f"/admin/clinics/{cid}").body)
        _paid(s, cid)
        today = datetime.now(timezone.utc)
        res.ok("оплачена: «vizibilă din …», в админке «показывается с …», «Снять с показа»",
               f"vizibilă din {today:%d.%m.%Y}" in _pane(c.get("/cont").body, "clinica")
               and f"показывается с {today:%Y-%m-%d}" in (card := admin.get(f"/admin/clinics/{cid}").body)
               and "Снять с показа" in card and "ждёт проверки" not in card)
        c.post("/cont/fisa", **{**FORM, "way": "Etajul 9"})
        res.ok("правка после одобрения: метка в админке, показ не снят",
               "изменена после одобрения" in (card := admin.get(f"/admin/clinics/{cid}").body) and "показывается с" in card)
        _paid(s, cid, days=-60)
        res.ok("режим чтения: клинике — «ascunsă», админке — «режим чтения»",
               "programul este în regim de citire" in (body := _pane(c.get("/cont").body, "clinica"))
               and "vizibilă din" not in body and "скрыта: режим чтения" in admin.get(f"/admin/clinics/{cid}").body)
        _paid(s, cid)
        res.check("снять с показа", go(action="refuse", reason="Date vechi"), catalog.REMOVED)
        res.ok("снята: в админке «снята вами», у клиники причина", "снята вами" in admin.get(f"/admin/clinics/{cid}").body
               and "Fișa a fost scoasă de la afișare: Date vechi. Corectați și salvați" in (
                   body := _pane(c.get("/cont").body, "clinica")) and "nu a fost aprobată" not in body)
        _sql(s, "UPDATE clinics SET revoked_at='2026-12-20T00:00:00Z' WHERE id=?", cid)
        c.post("/cont/fisa", **FORM)
        res.ok("отозванная проверки не ждёт", "ждёт проверки" not in admin.get("/admin").body
               and "скрыта: лицензия отозвана" in admin.get(f"/admin/clinics/{cid}").body
               and "așteaptă verificarea" not in _pane(c.get("/cont").body, "clinica"))
        _sql(s, "UPDATE clinics SET revoked_at=NULL, archived_at='2026-12-20T00:00:00Z' WHERE id=?", cid)
        res.ok("архивная проверки не ждёт", "ждёт проверки" not in admin.get("/admin").body
               and "скрыта: в архиве" in admin.get(f"/admin/clinics/{cid}").body)
        _sql(s, "UPDATE clinics SET archived_at=NULL WHERE id=?", cid)

        evil = {k: f"{k}{EVIL}" for k in ("name", "sector", "addr_ro", "addr_ru", "way")}
        c.post("/cont/fisa", **{**FORM, **evil, "city": EVIL, "langs": [EVIL], "dirs": [EVIL]})
        pages = [c.get("/cont").body, admin.get("/admin").body, admin.get(f"/admin/clinics/{cid}").body]
        res.ok("разметка в полях не исполняется ни в кабинете, ни в админке",
               all("alert(1)" in p for p in (pages[0], pages[2])) and not any("<script>alert" in p or "alert(1)</script>" in p
                                                                             for p in pages))
        res.ok("в журнале сервера ни трейсбека", "Traceback" not in s.log(), s.log()[-1500:])


def suite_terms(res: Result) -> None:
    """Акт условий при включении показа: только без действующей версии, один раз, источником card."""
    box = "name='terms' value='1' required"
    with _switched(True) as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        acts = lambda: _sql(s, "SELECT version, actor, source, ip FROM terms_acceptances")  # noqa: E731
        post = lambda **f: _msg(c.post("/cont/fisa", **{**FORM, "terms": "", **f}))  # noqa: E731
        form = lambda: _pane(c.get("/cont").body, "clinica")  # noqa: E731
        res.ok("версия не принята — галочка в форме карточки", box in form())
        res.check("черновик без показа сохраняется без галочки, акта нет", (post(shown=""), acts()), (catalog.SAVED, []))
        res.check("показ без галочки: отказ словами, показ выключен, акта нет",
                  (post(), _sql(s, "SELECT shown FROM clinic_cards"), acts()), (catalog.NEED_TERMS, [(0,)], []))
        res.check("плохой телефон с галочкой: отказ, акта нет", (post(phone="abc", terms="1"), acts()),
                  (catalog.BAD_PHONE, []))
        want = [(terms.CURRENT, MAIN["contact_name"], "card", "127.0.0.1")]
        res.check("показ с галочкой — акт source=card", (post(terms="1"), acts()), (catalog.SAVED, want))
        res.ok("принята — галочки больше нет", box not in form())
        res.check("правка, выключение и новое включение второго акта не дают",
                  (post(way="Etajul 3", terms="1"), post(shown=""), post(), acts()), (*[catalog.SAVED] * 3, want))
        res.ok("акт виден клинике и админке своими словами",
               terms.SOURCE_RO["card"] in c.get("/cont/acceptari").body
               and terms.SOURCE_RU["card"] in Client(s.url).login().get(f"/admin/clinics/{cid}").body)
        post(shown="")
        _sql(s, "UPDATE terms_acceptances SET version='01.01.2020', source='trial'")
        res.check("принята только прежняя версия — галочка снова нужна", (box in form(), post(), len(acts())),
                  (True, catalog.NEED_TERMS, 1))
        res.check("и новый акт — рядом с прежним", (post(terms="1"), [a[2] for a in acts()]), (catalog.SAVED, ["trial", "card"]))


def suite_foreign(res: Result) -> None:
    with _switched(True) as env, Server(env=env) as s:
        a, b = _enter(s, DIRECTOR), _enter(s, "altul@example.md")
        main = _register(s, a)
        b.post("/cont/inregistrare", name="Alta Clinica", idno="1002600000803", contact_name="Ana", phone="022000000",
               consent="1")
        other = _sql(s, "SELECT id FROM clinics WHERE name='Alta Clinica'")[0][0]
        a.post("/cont/fisa", **FORM)
        r = b.post(f"/cont/fisa?c={main}", **{**FORM, "name": "Hack"})
        res.check("чужую карточку не изменить: отказ словами, запись прежняя",
                  (r.status, _msg(r), _sql(s, "SELECT clinic_id, name FROM clinic_cards")),
                  (303, "pick_clinic", [(main, FORM["name"])]))
        res.ok("чужую карточку не увидеть", FORM["way"] not in b.get(f"/cont?c={main}").body)
        _add(a, main)
        branch = _sql(s, "SELECT id FROM clinics WHERE name='Zambet Botanica'")[0][0]
        res.check("две клиники, форма не назвала свою — ни в одну не пишет",
                  (_msg(a.post("/cont/fisa", **{**FORM, "name": "Oricare"})), _sql(s, "SELECT count(*) FROM clinic_cards")[0][0]),
                  ("pick_clinic", 1))
        a.post(f"/cont/fisa?c={branch}", **{**FORM, "name": "Botanica Dent"})
        res.check("у филиала своя карточка и свой код",
                  (sorted(_sql(s, "SELECT clinic_id, name FROM clinic_cards")),
                   len(set(_sql(s, "SELECT code FROM card_codes"))), other in {x[0] for x in _sql(s, "SELECT clinic_id FROM card_codes")}),
                  (sorted([(main, FORM["name"]), (branch, "Botanica Dent")]), 2, False))
        button = Client(s.url)
        _open(button, _link(Client(s.url), _token_of(s, branch))[1])
        r = button.post(f"/cont/fisa?c={main}", **{**FORM, "name": "Hack"})
        own = button.post("/cont/fisa", **{**FORM, "name": "Botanica Nou"})
        res.check("вход кнопкой программы филиала: карточка главной — отказ, своя сохраняется",
                  (_msg(r), _msg(own), sorted(_sql(s, "SELECT clinic_id, name FROM clinic_cards"))),
                  ("pick_clinic", catalog.SAVED, sorted([(main, FORM["name"]), (branch, "Botanica Nou")])))
        res.ok("форма филиала ведёт к филиалу", f"action='/cont/fisa?c={branch}'" in a.get(f"/cont?c={branch}").body)


def suite_off(res: Result) -> None:
    res.check("раздел открыт", catalog.ON, True)
    with _switched(False) as env, Server(env=env) as s:
        c, admin = _enter(s, DIRECTOR), Client(s.url).login()
        cid = _register(s, c)
        urls = ("/cont", "/cont?msg=saved"), ("/admin", f"/admin/clinics/{cid}")
        shots = lambda: [cl.get(u).body for cl, us in zip((c, admin), urls) for u in us]  # noqa: E731
        shots()                                 # первое открытие пишет «последний вход»
        before = shots()
        for sql, args in (("INSERT INTO clinic_cards(clinic_id, name, city, addr_ro, phone, shown, edited_at) "
                           "VALUES(?,'Ascunsa','Chișinău','str. X','022000012',1,'2026-12-24T00:00:00Z')", (cid,)),
                          ("INSERT INTO card_codes(code, clinic_id, created_at) VALUES('ABCDEF',?,'2026-12-24T00:00:00Z')", (cid,))):
            _sql(s, sql, *args)
        res.ok("выключен: с карточкой в базе кабинет и админка отвечают байт в байт как без неё", shots() == before)
        res.ok("выключен: ни слова о карточке", not any(w in p for p in before for w in (
            "Clinica în aplicația DentPilot", "/cont/fisa", "data-tab='catalog'", "kpv", "ждёт проверки")))
        res.ok("выключен: переключателя заявок нет", not any(w in p for p in before for w in ("Primiți cereri", "name='cereri")))
        res.check("выключен: запросы раздела — 404",
                  (c.post("/cont/fisa", **FORM).status, Client(s.url).post("/cont/fisa", **FORM).status,
                   admin.post(f"/admin/clinics/{cid}/card", action="approve").status), (404, 404, 404))
        res.check("выключен: акта условий от карточки нет", _sql(s, "SELECT count(*) FROM terms_acceptances WHERE source='card'"),
                  [(0,)])
        res.check("выключен: карточка не тронута", _sql(s, "SELECT name, review FROM clinic_cards"), [("Ascunsa", "new")])


def suite_texts(res: Result) -> None:
    res.ok("у каждого ответа карточки есть слова", all(k in views.CONT_MSG for k in (
        catalog.SAVED, catalog.MISSING, catalog.BAD_PHONE, catalog.BAD_HOURS, catalog.NEED_TERMS)) and all(k in views.MSG for k in (
            catalog.APPROVED, catalog.RETURNED, catalog.REMOVED, catalog.NEED_REASON)))
    res.ok("предпросмотр кладёт значения только текстом", "textContent" in views._CARD_JS and not any(
        w in views._CARD_JS for w in ("innerHTML", "insertAdjacent", "document.write", "outerHTML", "eval(")))
    res.ok("города без повторов, столица первой", len(set(catalog.CITIES)) == len(catalog.CITIES)
           and catalog.CITIES[0] == "Chișinău")
    crd = {**_fields(), "edited_at": "2026-12-24T10:00:00Z"}
    words = json.loads(html.unescape(re.search(r"data-t='([^']+)'", views._card_preview(crd)).group(1)))
    res.check("слова предпросмотра", (words["open"], words["shut"], words["callat"]),
              ("Deschis acum · până la {ora}", "Închis acum · se deschide {zi} la {ora}", "Sună de la {ora}"))
