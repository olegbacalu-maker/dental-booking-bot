"""Талон визита и ссылка в сообщении WhatsApp: код — только по нажатию, лист без сети, кому положено, режим чтения."""
from __future__ import annotations

import html
import pathlib
import sqlite3
import sys
import tempfile
from datetime import datetime

import test_license_renew as lr
import test_plink as tp
import test_sms as ts
import test_stock
from harness import BOT, Client, Clock, Result, Server, _rmtree_settled, add_appt, appt_id

DAY = "2026-11-09"
NO_CODE = "Codul QR nu s-a putut pregăti"
if str(BOT) not in sys.path:
    sys.path.insert(0, str(BOT))


def _press(c: Client, aid: int):
    return c.post_json(f"/api/schedule/appointments/{aid}/link", {})


def _sheet(c: Client, aid: int, tail: str = ""):
    return c.get(f"/admin/visit/{aid}/talon?back=/admin/all{tail}")


def _data(r) -> dict:
    return ts._j(r)["data"] or {}


def _news(stand) -> int:
    return stand.ops().count("new")


def _sql(d: pathlib.Path, sql: str, *args) -> list:
    con = sqlite3.connect(str(d / "dental.db"))
    try:
        rows = con.execute(sql, args).fetchall()
        con.commit()
        return rows
    finally:
        con.close()


def _expired(d: pathlib.Path) -> None:
    """Файл новее принятого, льгота которого кончилась до дня стенда."""
    claim = dict(lr.gen.CLAIMS["valid"], seq=9, issued_at="2026-09-01T00:00:00Z", valid_until="2026-10-01T00:00:00Z",
                 grace_until="2026-10-15T00:00:00Z")
    payload = lr.gen.claim_bytes(claim)
    (d / "license.json").write_text(lr.gen.envelope(payload, lr.gen.sign(payload, lr.gen.load_key())), encoding="utf-8")


def suite_live(res: Result) -> None:
    """Нажатие рождает код, открытие окна и листа — нет; связи нет, страница выключена, права, режим чтения."""
    stand = tp.LinkStand(visits=True)
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_talon_"))
    env = {**ts.KEY_ENV, **ts.TICK, "ADMIN_KEY": ""}
    try:
        ts._clinic_weekdays(d, {"link": {"confirm": False}})
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {"sms_link": 400})
        with Clock(ts._at(*tp.FRI, 9, 0)) as clock:
            stand.now = lambda: clock.now(ts.TZ)
            with Server(dir_=d, env=env) as s:
                boss, ana, med = test_stock._team(s)
                for hh, name, phone, doc in (("12:00", "Talon Unu", "069180001", "d2"), ("13:00", "Talon Doi", "069180002", "d3"),
                                             ("14:00", "Talon Trei", "069180003", "d2")):
                    res.check(f"визит {name}", add_appt(boss, DAY, hh, name, phone, doctor=doc).msg, "ok")
                a, b, c3 = (appt_id(boss, DAY, n) for n in ("Talon Unu", "Talon Doi", "Talon Trei"))
                old = _data(boss.get(f"/api/schedule/appointments/{a}/wa"))
                res.check("окно открыли: страница есть, текст прежний", (old["page"], "https://" in old["text"]), (True, False))
                page = _sheet(boss, a)
                res.check("лист до нажатия: кода нет, на экране об этом слово", (page.status, "<svg" in page.body, NO_CODE in page.body),
                          (200, False, True))
                res.check("код не родился без нажатия: ни запроса, ни строки",
                          (stand.asked, _sql(d, "SELECT COUNT(*) FROM visit_codes")), ([], [(0,)]))

                got = _data(_press(ana, a))
                code = _sql(d, "SELECT code FROM visit_codes WHERE appt_id = ?", a)[0][0]
                url = f"https://{tp.HOST}/{code}"
                res.check("нажали: тот же текст и адрес визита последней строкой", got,
                          {"link": True, "why": "", "text": f"{old['text']}\nVizita dvs.: {url}", "lang": "ro"})
                asked = len(stand.asked)
                page = _sheet(boss, a)
                res.check("лист: QR, короткий адрес, без слова об отказе", ("<svg" in page.body, f"<b>{url[8:]}</b>" in page.body,
                                                                         NO_CODE in page.body), (True, True, False))
                res.check("лист и второе нажатие нового кода не просят", (_data(_press(boss, a))["text"], _news(stand)), (got["text"], 1))
                res.check("лист в сеть не ходил", [x for x in stand.asked[asked:] if x[0] == "new"], [])
                res.ok("RO: клиника, день, час, телефон", all(x in page.body for x in (
                    "Clinica Test", "Luni, 9 noiembrie 2026", "ora 12:00", "Telefon: +373 60 000 000")), page.body[-900:])
                res.ok("на листе нет имени, врача, услуги, телефона пациента", not [x for x in (
                    "Talon Unu", "Dr.", "Activ", "Consulta", "069180001") if x in page.body], page.body[-900:])
                res.ok("просили без кода — QR нет и слова нет", "<svg" not in _sheet(boss, a, "&fara=1").body
                       and NO_CODE not in _sheet(boss, a, "&fara=1").body)
                _sql(d, "UPDATE patients SET lang = 'ru' WHERE phone LIKE '%180001%'")
                page = _sheet(boss, a).body
                res.ok("RU: язык фиши", all(x in page for x in ("lang='ru'", "Понедельник, 9 ноября 2026", "в 12:00", "Телефон: ")), page[-900:])
                res.check("RU: строка ссылки", _data(_press(boss, a))["text"].splitlines()[-1], f"Ваш визит: {url}")
                bad = boss.get(f"/admin/visit/{a}/talon?back=https://evil.example/")
                res.ok("чужой адрес в back — журнал", 'href="/admin"' in bad.body and "evil" not in bad.body)
                back = "/admin/doctor/d2?date=2026-11-09"
                res.ok("свой адрес в back цел", f'href="{html.escape(back)}"' in boss.get(
                    f"/admin/visit/{a}/talon?back={back.replace('?', '%3F')}").body)

                # ---- кому положено ----
                res.check("врач: чужой визит — ни кода, ни листа",
                          (_press(med, a).status, _sheet(med, a).status, _news(stand)), (403, 403, 1))
                res.check("врач: свой визит — лист открыт", _sheet(med, b).status, 200)
                res.check("без входа", (_press(Client(s.url), a).status, _sheet(Client(s.url), a).status in (303, 307)), (401, True))
                res.check("нет визита", (ts._j(_press(boss, 99999))["code"], _sheet(boss, 99999).status), ("mv_gone", 404))
                pid = _sql(d, "SELECT patient_id FROM appointments WHERE id = ?", c3)[0][0]
                _sql(d, "UPDATE appointments SET patient_id = NULL WHERE id = ?", c3)
                res.check("визит без фиши — кода не выдают, листа нет",
                          (ts._j(_press(boss, c3))["code"], _sheet(boss, c3).status, _news(stand)), ("wa_closed", 409, 1))
                _sql(d, "UPDATE appointments SET patient_id = ? WHERE id = ?", pid, c3)

                # ---- связи нет ----
                stand.link_mode = "down"
                got = _data(_press(boss, b))
                res.check("сервер молчит: прежний текст и причина", (got["link"], got["why"], "https://" in got["text"], "13:00" in got["text"]),
                          (False, "wait", False, True))
                res.check("выданный раньше код годится и без связи", _data(_press(boss, a))["link"], True)
                stand.link_mode = "ok"
                boss.post_json(f"/api/schedule/appointments/{c3}/status?screen=panel", {"to": "cancelled"})
                res.check("отменённый визит", (ts._j(_press(boss, c3))["code"], _sheet(boss, c3).status), ("wa_closed", 409))
                word = ts._j(boss.post_json(f"/api/schedule/appointments/{c3}/link?ticket=1", {}))["text"]
                res.check("отказ говорит о том, что нажали: о талоне — словами листа, о сообщении — своими",
                          (word, _sheet(boss, c3).body.strip() == word, ts._j(_press(boss, c3))["text"].startswith("Mesajul")),
                          ("Talonul se tipărește doar pentru o programare viitoare, cu pacient", True, True))

            # ---- страница выключена ----
            cfg = (d / "clinic.json").read_text(encoding="utf-8")
            (d / "clinic.json").write_text(cfg.replace('"confirm": false', '"confirm": false, "page": false'), encoding="utf-8")
            with Server(dir_=d, env=env) as s:
                boss = Client(s.url)
                boss.post("/admin/login", password="1111", next="/admin")
                n = _news(stand)
                got = _data(_press(boss, b))
                res.check("выключена: словом `off`, сервер не спрошен", (got["why"], _news(stand) - n,
                                                                        _data(boss.get(f"/api/schedule/appointments/{b}/wa"))["page"]), ("off", 0, False))
                page = _sheet(boss, a)
                res.check("выключена: лист без QR и без слова, даже если код был", (page.status, "<svg" in page.body, NO_CODE in page.body),
                          (200, False, False))
            (d / "clinic.json").write_text(cfg, encoding="utf-8")

            # ---- режим чтения ----
            _expired(d)
            with Server(dir_=d, env=env) as s:
                res.ok("сервер в readonly", "license: state=readonly" in s._log_path.read_text(encoding="utf-8", errors="replace"))
                boss = Client(s.url)
                boss.post("/admin/login", password="1111", next="/admin")
                res.check("режим чтения: код не выдают, текст говорит «страницы нет»",
                          (_press(boss, b).status, _data(boss.get(f"/api/schedule/appointments/{b}/wa"))["page"]), (423, False))
                page = _sheet(boss, b)
                res.check("режим чтения: талон печатается, без QR", (page.status, "13:00" in page.body, "<svg" in page.body, NO_CODE in page.body),
                          (200, True, False, False))
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_sheet(res: Result) -> None:
    """Чистая сборка листа: ровно свои поля, экранирование, пустые телефон и адрес, семь дней."""
    from app.modules.schedule import talon
    data = {"clinic": "Dent <b>", "address": {"ro": "", "ru": ""}, "phone": "", "start": datetime(2027, 1, 28, 15, 30), "link": ""}
    page = talon.render("ro", data, "/admin")
    res.ok("название экранировано; ни адреса, ни телефона, ни QR", "Dent &lt;b&gt;" in page and "Telefon" not in page and "<svg" not in page, page[-600:])
    res.ok("кнопки листа на бумагу не идут: правило печати стоит после их раскладки",
           0 < page.rindex(".noprint{display:flex") < page.rindex("@media print{body{padding:0}.noprint{display:none}}"), page[:300])
    for extra in ({**data, "name": "Ana"}, {k: v for k, v in data.items() if k != "phone"}):
        try:
            talon.render("ro", extra, "/admin")
            res.ok("лишнее или пропавшее поле — отказ", False, str(sorted(extra)))
        except ValueError:
            res.ok("лишнее или пропавшее поле — отказ", True)
    for lang in talon.TEXTS:
        res.check(f"{lang}: семь дней недели", len({talon.day_line(lang, datetime(2027, 1, n)) for n in range(4, 11)}), 7)
    res.check("день — именительным", talon.day_line("ru", data["start"]), "Четверг, 28 января 2027")


if __name__ == "__main__":
    from harness import run
    sys.exit(run([("Талон визита: код по нажатию, лист, права", suite_live), ("Талон визита: сборка листа", suite_sheet)]))
