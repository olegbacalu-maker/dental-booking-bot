"""Кабинет клиники: сводка над вкладками, SMS за месяц по видам, итоги ответов по ссылке (Premium).

Без сервера: календарный месяц по Кишинёву тем же подсчётом, что у админки (`smsreport.clinic_month`, сторож «30 дней»);
месячные счётчики ссылок — состав `link_stats` без кода, дня и часа, `plink.purge` кладёт стёртое в счётчик в той же
транзакции, итог месяца одинаков до уборки и после (ни потери, ни двойного счёта), повтор шага 28; плитки сводки по
состояниям лицензии, нот и компьютеров (`views._cont_summary`).
Через живой сервер: полоса над вкладками, «SMS în …» и «Răspunsuri prin link și locuri libere» во вкладке SMS,
прошлый месяц ссылкой, уборка ежедневной задачей не меняет числа, после ухода с Premium видны только месяцы с числами.
"""
import re
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import config, db, fleet, plink, sms, smsreport, views  # noqa: E402
from test_account import BANK_ENV, _sql  # noqa: E402
from test_branches import _enter  # noqa: E402
from test_plink import SMS_ENV, _premium  # noqa: E402

UTC = timezone.utc
TS = db.TS
# состав счётчика — словами здесь, а не из plink: колонка, добавленная в шаг схемы, обязана покраснеть
STATS_COLUMNS = ["clinic_id", "month", "kind", "state", "n"]


def _mem() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE schema_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    for step in range(1, db.SCHEMA_VERSION + 1):
        db.apply_step(con, step)
    con.execute("INSERT INTO clinics(id, name, created_at) VALUES('c1', 'Clinica Luna', '2026-01-01T00:00:00Z')")
    return con


def _msg(con, at: str, kind: str, state: str, segments: int = 1, cid: str = "c1") -> None:
    n = con.execute("SELECT count(*) FROM sms_messages").fetchone()[0]
    con.execute("INSERT INTO sms_messages(clinic_id, idem, kind, sender, segments, state, sent_at, state_at) "
                "VALUES(?,?,?,?,?,?,?,?)", (cid, f"i{n}", kind, "DentPilot", segments, state, at, at))


def _link(con, code: str, kind: str, state: str, until: str, cid: str = "c1") -> None:
    con.execute("INSERT INTO links(code, clinic_id, kind, state, until, created_at) VALUES(?,?,?,?,?,?)",
                (code, cid, kind, state, until, until))


def suite_month(res: Result) -> None:
    """SMS за месяц: календарный месяц по суткам Кишинёва, одним подсчётом с админкой."""
    res.ok("исходники нашлись: smsreport.clinic_month и общий _counts",
           callable(getattr(smsreport, "clinic_month", None)) and callable(getattr(smsreport, "_counts", None)))
    con = _mem()
    now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    # зимой Кишинёв = UTC+2: `30.11 22:30` UTC — уже 1 декабря 00:30, `30.11 21:30` UTC — ещё 30 ноября 23:30
    _msg(con, "2026-11-30T22:30:00Z", "day_before", sms.DELIVERED)
    _msg(con, "2026-11-30T21:30:00Z", "day_before", sms.DELIVERED)
    _msg(con, "2026-11-20T09:00:00Z", "recall", sms.DELIVERED)          # в пределах «30 дней», но ноябрь
    for state in (sms.DELIVERED, sms.DELIVERED, sms.UNDELIVERED, sms.FAILED, sms.REJECTED, sms.SENT, sms.REFUSED,
                  sms.RETRY):
        _msg(con, "2026-12-10T08:00:00Z", "day_before", state, segments=2)
    _msg(con, "2026-12-11T08:00:00Z", "recall", sms.DELIVERED)
    _msg(con, "2026-12-11T08:00:00Z", "offer", sms.QUEUED)
    _msg(con, "2026-12-11T08:00:00Z", "test", sms.REFUSED)                # не принят: строки вида нет
    con.execute("INSERT INTO sms_ledger(clinic_id, delta, reason, at, who) VALUES('c1', -21, 'send', "
                "'2026-12-10T08:00:00Z', 'program')")
    con.execute("INSERT INTO sms_ledger(clinic_id, delta, reason, at, who) VALUES('c1', 4, 'refund', "
                "'2026-12-10T09:00:00Z', 'program')")
    m = smsreport.clinic_month(con, "c1", "", now)
    rows = dict(m["rows"])
    res.check("месяц — текущий по Кишинёву", (m["month"], m["current"]), ("2026-12", "2026-12"))
    res.check("SMS за месяц: календарный месяц по Кишинёву — 1-е число 00:30 входит, `30.11 23:30` и «30 дней» нет",
              rows.get("day_before", {}).get("sent"), 1 + 6)
    res.check("по виду: отправлено · доставлено · не доставлено (undelivered, failed, rejected) · в пути",
              rows.get("day_before"), {"sent": 7, "delivered": 3, "lost": 3, "pending": 1})
    res.check("виды по порядку, только с отправленными (test не принят — строки нет)",
              [k for k, _ in m["rows"]], ["day_before", "recall", "offer"])
    res.check("итог — сумма видов", m["total"], {"sent": 9, "delivered": 4, "lost": 3, "pending": 2})
    res.check("не приняты оператором (refused, retry) — отдельным числом", m["dropped"], 3)
    res.ok("три не принятых — множественным числом",
           "3 SMS nu au plecat: operatorul nu le-a primit" in views._cont_sms_month(m, "")
           and "Nu s-au scăzut din sold." in views._cont_sms_month(m, ""))
    res.check("списано из остатка — по журналу остатка, как в админке", m["spent"], 17)
    s, e, _ = smsreport.month_bounds("2026-12", now)
    res.check("одна функция с админкой: _counts того же месяца даёт те же «отправлено»",
              smsreport._counts(con, "c1", s, e)["sent"], m["total"]["sent"])
    nov = smsreport.clinic_month(con, "c1", "2026-11", now)
    res.check("прошлый месяц: ноябрь — `30.11 23:30` по Кишинёву и `20.11`",
              (nov["month"], [(k, x["sent"]) for k, x in nov["rows"]]), ("2026-11", [("day_before", 1), ("recall", 1)]))
    res.check("будущий и кривой месяц — текущий",
              [smsreport.clinic_month(con, "c1", x, now)["month"] for x in ("2027-01", "luna", "2026-1", None)],
              ["2026-12"] * 4)
    empty = smsreport.clinic_month(con, "c1", "2026-10", now)
    res.check("пустой месяц: ни строк, ни не принятых", (empty["rows"], empty["dropped"]), ([], 0))
    con.close()


def suite_counters(res: Result) -> None:
    """Итоги ссылок: счётчики без кода, дня и часа; уборка кладёт стёртое в счётчик; итог без двойного счёта."""
    res.ok("исходники нашлись: plink.purge, plink.month_stats, шаг 28",
           callable(getattr(plink, "month_stats", None)) and 28 in db.MIGRATIONS and db.SCHEMA_VERSION >= 28)
    con = _mem()
    cols = [r[1] for r in con.execute("PRAGMA table_info(link_stats)")]
    res.check("link_stats: клиника, месяц, вид, состояние, число — ни кода, ни дня, ни часа", cols, STATS_COLUMNS)
    try:
        db.apply_step(con, 28)
        again = ""
    except sqlite3.OperationalError as e:
        again = str(e)
    res.ok("шаг 28: повтор шага без ошибки", not again, again)
    now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    # ноябрь по Кишинёву (`30.11 21:30` UTC = 23:30), декабрь (`30.11 22:30` UTC = `1.12 00:30`), живые декабрьские
    old = [("AAAAA2", "confirm", "yes", "2026-11-30T21:30:00Z"), ("AAAAA3", "confirm", "yes", "2026-11-30T22:30:00Z"),
           ("AAAAA4", "confirm", "no", "2026-12-05T08:00:00Z"), ("AAAAA5", "offer", "moved", "2026-12-06T08:00:00Z"),
           ("AAAAA6", "offer", "taken", "2026-12-06T08:00:00Z"), ("AAAAA7", "confirm", "yes", "2026-12-07T08:00:00Z")]
    live = [("BBBBB2", "confirm", "yes", "2026-12-14T08:00:00Z"), ("BBBBB3", "confirm", "open", "2026-12-16T08:00:00Z")]
    for code, kind, state, until in old + live:
        _link(con, code, kind, state, until)
    s, e, _ = smsreport.month_bounds("2026-12", now)
    sn, en, _ = smsreport.month_bounds("2026-11", now)
    before, before_nov = plink.month_stats(con, "c1", s, e), plink.month_stats(con, "c1", sn, en)
    gone = plink.purge(con, now)
    after, after_nov = plink.month_stats(con, "c1", s, e), plink.month_stats(con, "c1", sn, en)
    res.check("уборка стёрла коды старше срока, живые остались",
              (gone, sorted(r[0] for r in con.execute("SELECT code FROM links"))), (6, ["BBBBB2", "BBBBB3"]))
    res.check("purge кладёт стёртое в счётчик: месяц по Кишинёву от until, вид, состояние",
              sorted(tuple(r) for r in con.execute("SELECT month, kind, state, n FROM link_stats")),
              [("2026-11", "confirm", "yes", 1), ("2026-12", "confirm", "no", 1), ("2026-12", "confirm", "yes", 2),
               ("2026-12", "offer", "moved", 1), ("2026-12", "offer", "taken", 1)])
    res.ok("месяц счётчика — «ГГГГ-ММ», без дня", all(re.fullmatch(r"\d{4}-\d{2}", r[0])
                                                    for r in con.execute("SELECT month FROM link_stats")))
    res.check("итог месяца до уборки и после — тот же: живые плюс счётчики, без двойного счёта",
              (after, after_nov), (before, before_nov))
    res.check("декабрь: Vin 3, Nu 1, перенесено 1 (живые и стёртые)",
              (after.get(("confirm", "yes")), after.get(("confirm", "no")), after.get(("offer", "moved"))), (3, 1, 1))
    _link(con, "DDDDD2", "confirm", "yes", "2026-12-08T08:00:00Z")
    plink.purge(con, now)
    res.check("вторая уборка прибавляет к счётчику, а не перезаписывает",
              plink.month_stats(con, "c1", s, e).get(("confirm", "yes")), 4)
    res.check("чужая клиника своих чисел не видит", plink.month_stats(con, "c2", s, e), {})
    con.close()


def _c(**over) -> dict:
    return {"id": "c1", "declined_at": None, "revoked_at": None, **over}


def _issue(valid: datetime, grace: datetime, reason: str = "") -> dict:
    return {"valid_until": valid.strftime(TS), "grace_until": grace.strftime(TS), "reason": reason}


def _tiles(body: str) -> dict:
    """{ключ плитки: (класс, текст без разметки)} полосы сводки."""
    m = re.search(r"<div class='sumar' data-k='sumar'>(.*?)</div>", body, re.S)
    if not m:
        return {}
    out = {}
    for cls, key, inner in re.findall(r"<a class='it (\w+)' href='#\w+' data-s='(\w+)'>(.*?)</a>", m.group(1), re.S):
        v = re.search(r"<span class='v'>(.*)</span>$", inner, re.S).group(1)
        out[key] = (cls, re.sub(r"<[^>]+>", "", v))
    return out


def suite_summary(res: Result) -> None:
    """Плитки сводки — слова по состоянию (тексты разведки pwa-more § 1)."""
    now = datetime(2026, 12, 15, 10, 0, tzinfo=UTC)
    vu, gr = datetime(2026, 12, 31, 22, 0, tzinfo=UTC), datetime(2027, 1, 14, 22, 0, tzinfo=UTC)
    sub = {"plan": "standard", "valid_until": vu.strftime(TS), "grace_days": 14}

    def tiles(c=None, issue=None, st="active", sub_=sub, devices=(), latest="2.27.1", due=False, group=False, n=0):
        return _tiles(views._cont_summary(c or _c(), sub_, issue, st, now, list(devices), latest, due, group, n))
    iss = _issue(vu, gr)
    res.check("лицензия действует", tiles(issue=iss)["lic"], ("ok", "activă până la 31.12.2026"))
    res.check("пробный", tiles(issue=iss, sub_={**sub, "plan": "trial"})["lic"],
              ("ok", "perioada de probă până la 31.12.2026"))
    res.check("льгота", tiles(issue=iss, st="grace")["lic"], ("warn", "expirată · lucru complet până la 14.01.2027"))
    res.check("режим чтения", tiles(issue=iss, st="readonly")["lic"], ("bad", "regim de citire din 14.01.2027"))
    res.check("отозвана", tiles(c=_c(revoked_at="2026-12-01T00:00:00Z"), issue=iss)["lic"],
              ("bad", "retrasă · scrieți-ne"))
    res.check("ещё не выдана", tiles()["lic"], ("mute", "cererea este în lucru"))
    res.check("первая нота филиала (ADVANCE) — срок оплаты, не «activă»",
              tiles(issue=_issue(vu, gr, reason=views.pay.ADVANCE))["lic"], ("warn", "nota de plată până la 31.12.2026"))
    res.check("нот нет", tiles(issue=iss)["nota"], ("ok", "nimic de achitat"))
    res.check("своя нота", tiles(issue=iss, due=True)["nota"], ("warn", "de achitat · Vezi nota"))
    res.check("общая нота и нота SMS", tiles(issue=iss, due=True, group=True, n=1)["nota"],
              ("warn", "în nota comună și 1 notă SMS · Vezi nota"))
    res.check("только ноты SMS", tiles(issue=iss, n=2)["nota"], ("warn", "de achitat: 2 note SMS · Vezi nota"))
    res.ok("нота только SMS ведёт во вкладку SMS", "href='#sms' data-s='nota'" in
           views._cont_summary(_c(), sub, iss, "active", now, [], "", False, False, 1))
    res.check("компьютеров нет", tiles(issue=iss)["pc"], ("mute", "niciun calculator încă"))

    def dev(ago: timedelta, version: str = "2.27.1") -> dict:
        return {"last_seen_at": (now - ago).strftime(TS), "version": version}
    res.check("один компьютер, проверка сегодня по Кишинёву", tiles(issue=iss, devices=[dev(timedelta(hours=2))])["pc"],
              ("ok", "1 calculator · ultima verificare azi"))
    res.check("вчера; выброшенный (40 дней) не считается и старой версией не метит",
              tiles(issue=iss, devices=[dev(timedelta(hours=30)), dev(timedelta(days=40), "2.20.0")])["pc"],
              ("ok", "1 calculator · ultima verificare ieri"))
    res.check("живой компьютер на старой версии — бирка",
              tiles(issue=iss, devices=[dev(timedelta(hours=1)), dev(timedelta(days=2), "2.25.2")])["pc"],
              ("ok", "2 calculatoare · ultima verificare azi versiune veche"))
    res.check("молчит: самый свежий — 4 дня назад", tiles(issue=iss, devices=[dev(timedelta(days=4, hours=5)),
                                                                             dev(timedelta(days=9))])["pc"],
              ("warn", "niciun calculator de 4 zile"))
    res.check("порог молчания — три дня, одно имя с push «Programul nu s-a conectat»", fleet.CLINIC_SILENT_DAYS, 3)
    saved = fleet.CLINIC_SILENT_DAYS
    try:
        fleet.CLINIC_SILENT_DAYS = 5
        moved = tiles(issue=iss, devices=[dev(timedelta(days=4, hours=5))])["pc"][0]
    finally:
        fleet.CLINIC_SILENT_DAYS = saved
    res.check("плитка читает порог флота, своего числа у неё нет: порог 5 — 4 дня ещё не «молчит»", moved, "ok")


def _pane(body: str, key: str) -> str:
    m = re.search(rf"<section class='pane' data-pane='{key}'>(.*?)</section>", body, re.S)
    return m.group(1) if m else ""


def _links_card(pane: str) -> dict:
    """{строка: число} карточки «Răspunsuri prin link…»; {} — карточки нет."""
    m = re.search(r"<div class='card' data-k='linkuri'>(.*?)<p class='note'>", pane, re.S)
    if not m:
        return {}
    return {t: int(n) for n, t in re.findall(r"<div class='r'><b>(\d+)</b><div><div class='t'>([^<]+)</div>",
                                             m.group(1))}


def suite_screen(res: Result) -> None:
    """Живой кабинет: полоса над вкладками, SMS за месяц и итоги Premium, прошлый месяц, уборка, уход с Premium."""
    now = datetime.now(UTC).replace(microsecond=0)
    start, end, first = smsreport.month_bounds(sms.local(now).strftime("%Y-%m"), now)
    prev_first = (first - timedelta(days=1)).replace(day=1)
    # в этом месяце, уже прошло и моложе срока кодов: иначе ежедневная задача набора уберёт их в счётчик месяца
    mid = (now - min(now - start, timedelta(days=config.LINK_KEEP_DAYS)) / 2).strftime(TS)
    old = (start - timedelta(days=4)).strftime(TS)           # прошлый месяц, старше срока ссылок
    with Server(env={**BANK_ENV, **SMS_ENV}) as s:
        admin = Client(s.url).login()
        cid, _tok = _premium(s, admin, "Clinica Luna Dent", "7777777777791")
        c = _enter(s, "7777777777791@example.md")
        n = 0
        for at, kind, state in ([(mid, "day_before", "delivered")] * 2 + [(mid, "day_before", "undelivered"),
                                (mid, "recall", "delivered"), (mid, "offer", "delivered"), (mid, "day_before", "refused"),
                                (old, "offer", "delivered"), (old, "offer", "delivered")]):
            n += 1
            _sql(s, "INSERT INTO sms_messages(clinic_id, idem, kind, sender, segments, state, sent_at, state_at) "
                    "VALUES(?,?,?,?,?,?,?,?)", cid, f"i{n}", kind, "DentPilot", 1, state, at, at)
        codes = ([("PPPPP2", "confirm", "yes", old), ("PPPPP3", "confirm", "yes", old), ("PPPPP4", "confirm", "yes", old),
                  ("PPPPP5", "confirm", "no", old), ("PPPPP6", "offer", "moved", old), ("PPPPP7", "offer", "moved", old),
                  ("PPPPP8", "confirm", "open", old), ("QQQQQ2", "confirm", "yes", mid), ("QQQQQ3", "confirm", "yes", mid)])
        for code, kind, state, until in codes:
            _sql(s, "INSERT INTO links(code, clinic_id, kind, state, until, created_at) VALUES(?,?,?,?,?,?)",
                 code, cid, kind, state, until, until)
        home = c.get("/cont")
        res.check("кабинет Premium открыт", home.status, 200)
        head = home.body[:home.body.find("<div class='tabbed'")]
        res.ok("сводка — полосой над вкладками, три плитки", list(_tiles(head)) == ["lic", "nota", "pc"], head[-1500:])
        res.check("плитки: лицензия действует, нот нет, компьютеров ещё нет",
                  [v[0] for v in _tiles(head).values()], ["ok", "ok", "mute"])
        sms_pane = _pane(home.body, "sms")
        month = views.month_ro(first)
        res.ok("SMS за месяц — во вкладке SMS под пакетами, над именем отправителя",
               f"SMS în {month}" in sms_pane
               and sms_pane.find("data-k='smsluna'") < sms_pane.find("numele expeditorului")
               and sms_pane.find("Clinica are <b>") < sms_pane.find("data-k='smsluna'"), sms_pane[:3000])
        res.ok("строки видов: Cu o zi înainte 3 · 2 · 1 · 0, Loc liber с пометкой Premium, Total",
               "<tr><td><b>Cu o zi înainte</b></td><td>3</td><td>2</td><td class=nl>1</td><td>0</td></tr>" in sms_pane
               and "<b>Loc liber</b> <span class='when'>(Premium)</span>" in sms_pane
               and "<tr class='tot'><td>Total</td><td>5</td><td>4</td><td class=nl>1</td><td>0</td></tr>" in sms_pane,
               sms_pane[:4000])
        res.ok("не принятый оператором — строкой под таблицей, один — единственным числом",
               "1 SMS nu a plecat: operatorul nu l-a primit" in sms_pane and "Nu s-a scăzut din sold." in sms_pane,
               sms_pane[:4000])
        res.check("итоги Premium текущего месяца: Vin 2, Nu 0, SMS о местах 1, перенесено 0", _links_card(sms_pane),
                  {views.LINKS_RO["yes"]: 2, views.LINKS_RO["no"]: 0, views.LINKS_RO["offer"]: 1,
                   views.LINKS_RO["moved"]: 0})
        res.ok("карточка Premium — отчёт, без «вернул визиты»",
               views.LINKS_RO["foot"] in sms_pane and not re.search(r"recuper|v-a adus|câștigat", sms_pane))
        res.ok("ссылка «Luna trecută ›» — на прошлый месяц вкладки SMS",
               f"href='/cont?luna={prev_first:%Y-%m}#sms'>Luna trecută ›</a>" in sms_pane, sms_pane[-2000:])

        def prev_numbers() -> dict:
            return _links_card(_pane(c.get(f"/cont?luna={prev_first:%Y-%m}").body, "sms"))
        want_prev = {views.LINKS_RO["yes"]: 3, views.LINKS_RO["no"]: 1, views.LINKS_RO["offer"]: 2,
                     views.LINKS_RO["moved"]: 2}
        past = c.get(f"/cont?luna={prev_first:%Y-%m}")
        res.ok("прошлый месяц: заголовок и «Luna curentă ›»",
               f"SMS în {views.month_ro(prev_first)}" in past.body and ">Luna curentă ›</a>" in past.body)
        res.check("прошлый месяц до уборки — живые коды", prev_numbers(), want_prev)
        p = subprocess.run([sys.executable, "-m", "app.jobs", "daily"], cwd=str(CLOUD), env=s.env, capture_output=True,
                           text=True, encoding="utf-8", timeout=120)
        res.check("ежедневная задача стёрла коды прошлого месяца",
                  (p.returncode, _sql(s, "SELECT count(*) FROM links WHERE until=?", old)[0][0]), (0, 0))
        res.check("после уборки числа прошлого месяца те же — из счётчиков", prev_numbers(), want_prev)
        pages = [admin.get(u) for u in (f"/admin/clinics/{cid}", "/admin/sms")]
        res.ok("в админке итогов ссылок нет (карточка клиники и раздел SMS открыты)",
               [r.status for r in pages] == [200, 200] and not any(views.LINKS_RO["yes"] in r.body for r in pages),
               str([r.status for r in pages]))
        admin.post(f"/admin/clinics/{cid}/tier", tier="plus")
        res.check("ушла с Premium: прошлый месяц с числами виден", prev_numbers(), want_prev)
        _sql(s, "DELETE FROM links WHERE until=?", mid)
        _sql(s, "DELETE FROM sms_messages WHERE kind='offer' AND sent_at=?", mid)
        cur = _pane(c.get("/cont").body, "sms")
        res.ok("ушла с Premium: месяц без чисел — карточки нет, SMS за месяц есть",
               "data-k='linkuri'" not in cur and "data-k='smsluna'" in cur, cur[:3000])
        quiet = (prev_first - timedelta(days=1)).replace(day=1)
        plus = _pane(c.get(f"/cont?luna={quiet:%Y-%m}").body, "sms")
        res.ok("Plus: пустой месяц — одной строкой",
               f"În {views.LUNI[quiet.month - 1]} programul nu a trimis SMS." in plus, plus[:3000])
        admin.post(f"/admin/clinics/{cid}/tier", tier="basic")
        basic = _pane(c.get(f"/cont?luna={quiet:%Y-%m}").body, "sms")
        res.ok("Basic SMS не шлёт: пустого месяца нет, месяц с SMS до перехода виден",
               "data-k='smsluna'" not in basic and "data-k='smsluna'" in _pane(c.get("/cont").body, "sms"),
               basic[:2000])


SUITES = [
    ("Кабинет: SMS за месяц — календарный месяц по Кишинёву, один подсчёт с админкой", suite_month),
    ("Кабинет: итоги ссылок — счётчики без кода и дня, уборка в счётчик, без двойного счёта", suite_counters),
    ("Кабинет: сводка над вкладками — слова плиток по состояниям", suite_summary),
    ("Кабинет: полоса, SMS за месяц и итоги Premium на живом сервере, прошлый месяц, уборка", suite_screen),
]
