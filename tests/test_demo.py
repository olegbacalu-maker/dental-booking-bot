"""Демо-режим (DENTART_DEMO=1, core/demo.py): живое демо с сайта.

Что стережётся: флаг прячет ровно то, что меняет машину и учётки (список
BLOCKED) — страницы, JSON и плитки хаба одним списком — и ничего больше;
баннер демо на каждом экране; вход по ключу остаётся входом (демо не
открывает журнал без куки); потолок загрузки ниже. Без флага ничего из этого
не происходит — иначе клиника получила бы «демо» вместо программы.

Шлюз перед демо (demo/gate.py) сам в прогон не поднимается: ему нужен httpx,
а в окружение сборки лишнее не ставится. Здесь — его решение «кому слот»
(demo/admit.py, чистая функция); вживую шлюз проверяет demo/check_gate.py.
"""
import json
import pathlib
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, time, timedelta, timezone

from harness import TZ, ROOT, Client, Result, Server, clinic_now, shell_model, shell_signal

DEMO = {"DENTART_DEMO": "1"}
CLOSED_PAGES = ("/admin/settings/system", "/admin/settings/crypt",
                "/admin/settings/backup", "/admin/settings/security",
                "/admin/settings/lan", "/admin/license")
CLOSED_API = ("/api/settings/system", "/api/settings/crypt", "/api/settings/backup",
              "/api/settings/security", "/api/license")
OPEN_PAGES = ("/admin/settings", "/admin/settings/clinic", "/admin/settings/hours",
              "/admin/settings/services", "/admin/settings/theme", "/admin/settings/faq",
              "/admin/all", "/admin/search", "/admin/medici", "/admin/stats")
HUB_CLOSED = {"/admin/settings/system", "/admin/settings/crypt",
              "/admin/settings/backup", "/admin/settings/security"}
HUB_OPEN = {"/admin/settings/clinic", "/admin/settings/hours", "/admin/settings/services",
            "/admin/settings/theme", "/admin/settings/faq"}
BANNER = "Versiune demonstrativă"


def _j(r) -> dict:
    return json.loads(r.body)


def _banner_of(page: str) -> str:
    """Полоса демо страницы: у старой — в разметке, у React-экрана — сигнал
    `demo` модели оболочки (`data-shell`), который оболочка рисует как есть."""
    model = shell_model(page)
    return model["signals"]["demo"]["html"] if model else page


def _hub(c: Client) -> set:
    return {t["href"] for t in _j(c.get("/api/settings/hub"))["data"]["tiles"]}


ABORTED = -1     # соединение оборвано, ответа нет (см. _upload)


def _patient(c: Client) -> int:
    """Фиша для загрузок: база сервера набора пуста."""
    return _j(c.post_json("/api/patients", {"name": "Test Încărcare"}))["data"]["id"]


def _docs(c: Client, pid: int) -> list:
    return [d["filename"] for d in _j(c.get(f"/api/patients/{pid}"))["data"]["documents"]]


def _upload(c: Client, pid: int, size: int, name: str) -> int:
    """Код ответа на загрузку файла в `size` байт в фишу, или ABORTED."""
    # маршрут настоящий: `File(...)` дочитывает тело до обработчика (ранний ответ рвал соединение);
    # потолок отвечает ДО чтения тела: обрыв — тот же отказ, что 413, а лёг ли файл — видно в фише
    try:
        return c.post_file(f"/api/patients/{pid}/documents", "file", name, b"0" * size,
                           mime="application/pdf").status
    except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
        return ABORTED


def suite_demo(res: Result) -> None:
    with Server(env=DEMO) as s:
        r = Client(s.url).get("/admin")
        res.ok("без куки демо не пускает — вход по ключу остаётся входом",
               r.status == 303 and r.location.startswith("/admin/login"), repr(r))
        c = Client(s.url).login()
        r = c.get("/admin")
        res.check("после входа журнал открыт", r.status, 200)
        res.ok("баннер демо на журнале", BANNER in _banner_of(r.body), "полосы демо нет")
        # срок называет шлюз (DENTART_DEMO_TTL); без шлюза — час, и заготовка
        # срока на экран не уезжает
        res.ok("без шлюза полоса называет срок «o oră»",
               "după o oră" in _banner_of(r.body) and "__TTL__" not in r.body, "срока в полосе нет")
        res.ok("баннер ведёт в шлюз: /demo/reset", "href='/demo/reset'" in _banner_of(r.body),
               "ссылки сброса нет")
        res.ok("баннер демо и на списке пациентов (сигнал оболочки React)",
               BANNER in _banner_of(c.get("/admin/search").body),
               "полоса есть только на главной")
        # закрытые адреса — страницы и формы, одним кодом
        for path in CLOSED_PAGES:
            r = c.get(path)
            res.ok(f"{path}: в демо нет", r.status == 303 and r.msg == "demo_off", repr(r))
        # формы учёток и PIN — только в API, их закрывает проверка ниже
        for path, fields in (("/admin/update/run", {}), ("/admin/backup/export", {}),
                             ("/admin/settings/crypt/confirm", {"ack": "1"})):
            r = c.post(path, **fields)
            res.ok(f"POST {path}: в демо нет", r.status == 303 and r.msg == "demo_off", repr(r))
        # отказ стоит ДО маршрута: адрес под закрытым префиксом, которого нет,
        # получает тот же отказ, а не 404 — и ничего под ним не разбирается
        r = c.get("/admin/settings/crypt/oricare")
        res.ok("закрытый префикс закрывает и адрес под ним", r.status == 303 and r.msg == "demo_off",
               repr(r))
        # закрытые адреса — JSON: 403 тем же кодом, не 303 на вход
        for path in CLOSED_API:
            r = c.get(path)
            res.ok(f"{path}: 403 demo_off", r.status == 403 and _j(r).get("code") == "demo_off",
                   repr(r)[:120])
        for path, body in (("/api/settings/users", {"name": "x"}),
                           ("/api/settings/pin", {"old_pin": "1", "new1": "2", "new2": "2"})):
            r = c.post_json(path, body)
            res.ok(f"POST {path}: 403 demo_off",
                   r.status == 403 and _j(r).get("code") == "demo_off", repr(r)[:120])
        # код отказа — слово для человека, не голый код
        res.ok("demo_off переводится в текст", _j(c.get("/api/license")).get("text", "").startswith("În versiunea"),
               _j(c.get("/api/license")).get("text", ""))
        # открытые разделы — как у клиники
        for path in OPEN_PAGES:
            res.check(f"{path}: открыт", c.get(path).status, 200)
        hrefs = _hub(c)
        res.ok("плитки закрытых разделов спрятаны", not (hrefs & HUB_CLOSED),
               str(sorted(hrefs & HUB_CLOSED)))
        res.ok("плитки клиники, часов, услуг, вида и FAQ на месте", HUB_OPEN <= hrefs,
               str(sorted(HUB_OPEN - hrefs)))
        # потолок загрузки ниже: 9 МБ — 413 ещё до маршрута, 1 МБ ложится в фишу
        pid = _patient(c)
        big = _upload(c, pid, 9 * 1024 * 1024, "mare.pdf")
        res.ok("загрузка 9 МБ в демо — 413 (или обрыв до чтения тела)", big in (413, ABORTED), str(big))
        res.check("1 МБ проходит потолок демо", _upload(c, pid, 1024 * 1024, "mic.pdf"), 200)
        res.check("в фише только 1 МБ: отказ 9 МБ файла не оставил", _docs(c, pid), ["mic.pdf"])
    with Server(env={**DEMO, "DENTART_DEMO_TTL": "30 de minute"}) as s:
        c = Client(s.url).login()
        for path in ("/admin", "/admin/search"):
            body = _banner_of(c.get(path).body)
            res.ok(f"{path}: срок в полосе — словами шлюза",
                   "după 30 de minute" in body and "după o oră" not in body
                   and "__TTL__" not in body, "в полосе не срок шлюза")
    with Server() as s:
        c = Client(s.url).login()
        res.ok("без флага полосы демо нет", not shell_signal(c.get("/admin").body, "demo")["shown"],
               "полоса демо у клиники")
        res.check("без флага «Stare sistem» открыт", c.get("/admin/settings/system").status, 200)
        res.ok("без флага плитка системы на месте", "/admin/settings/system" in _hub(c),
               "плитка пропала без демо")
        res.check("без флага 9 МБ не упираются в потолок демо",
                  _upload(c, _patient(c), 9 * 1024 * 1024, "mare.pdf"), 200)


def _suite_seed_live(res: Result, c: Client, url: str, db_file: pathlib.Path, counts: dict) -> None:
    """«Laborator», «Stoc», «Registre» в демо не пусты: засев дверью программы, как зовёт шлюз (`demo/seed_live.py`)."""
    from demo import seed_live  # noqa: E402
    ck = next((k.value for k in c.jar if k.name == "admin_auth"), "")
    try:
        got = seed_live.seed(url, ck, db_file, counts)
    except seed_live.SeedError as e:
        res.ok("засев лаборатории, склада и регистров дверью программы", False, str(e))
        return
    res.ok("засев лаборатории, склада и регистров дверью программы", True, str(got))
    lab = _j(c.get("/api/lab?f=toate"))["data"]
    st = {o["status"] for o in lab["orders"]}
    res.ok("«Laborator»: просроченный, готовый к выдаче, в клинике и закрытый",
           any(o["late"] for o in lab["orders"]) and any(o["ready"] for o in lab["orders"])
           and {"trimis", "gata", "primit", "proba", "finalizat"} <= st, f"{lab['counts']} {sorted(st)}")
    stock = _j(c.get("/api/stock"))["data"]
    n = stock["counts"]
    res.ok("«Stoc»: категории, ниже минимума, близкий срок, заказанный",
           len(stock["cats"]) >= 5 and n["low"] >= 1 and n["soon"] >= 1 and n["ordered"] >= 1, str(n))
    reg = _j(c.get("/api/registre"))["data"]
    res.ok("«Registre»: идёт цикл автоклава, горит лампа, лампа на исходе, уборка ждёт проверки",
           any(x.get("running") for x in reg["sters"]) and any(x.get("on") for x in reg["lamps"])
           and any(x.get("low") for x in reg["lamps"])
           and bool(reg["waiting"]), json.dumps({k: reg[k] for k in ("lamps", "waiting")}, ensure_ascii=False)[:400])
    con = sqlite3.connect(db_file)
    try:
        hist = {t: con.execute(f"SELECT COUNT(*) FROM {t} WHERE deleted_at IS NULL").fetchone()[0]
                for t in ("san_cycles", "san_cleanings", "san_uv")}
        wait = con.execute("SELECT COUNT(*) FROM san_cycles WHERE bio = 'wait'").fetchone()[0]
    finally:
        con.close()
    res.ok("«Registre»: история прошлых дней и биотест, ждущий результата",
           hist["san_cycles"] >= 5 and hist["san_cleanings"] >= 4 and hist["san_uv"] >= 3 and wait >= 1,
           f"{hist}, bio wait {wait}")
    feed = _j(c.get(f"/api/registre?month={(clinic_now() - timedelta(days=6)):%Y-%m}"))
    res.ok("«Registre»: прошлые строки читаются программой (колонки засева = схема)",
           feed.get("ok") is True and len((feed["data"]["rows"] or {}).get("257") or []) >= 1, str(feed)[:300])


def _recall_rows(db_file: pathlib.Path, clinic_json: pathlib.Path, today) -> list[dict]:
    """Список «Rechemări» засеянной базы ПРАВИЛОМ программы без сервера: те же
    выборки, что `db.recall_done_last`/`recall_future`/`recall_marks`, в чистую
    `recall.compute` — так засев проходится по многим дням за секунды."""
    from app import db as appdb
    from app.core import recall
    cfg = json.loads(clinic_json.read_text(encoding="utf-8"))
    svcs = [{"id": s["id"], "ro": s["ro"], "months": s["recall"]["months"],
             "since": s["recall"]["since"]}
            for s in cfg["services"] if (s.get("recall") or {}).get("months")]
    when = lambda v: datetime.fromisoformat(v) if v else None  # noqa: E731
    start = datetime.combine(today, time(0), tzinfo=TZ).astimezone(timezone.utc)
    act = ",".join("?" * len(appdb.ACTIVE_STATUSES))
    c = sqlite3.connect(db_file)
    c.row_factory = sqlite3.Row
    try:
        done = [{**dict(r), "last_at": when(r["last_at"])} for r in c.execute(
            "SELECT a.patient_id, a.service_id, a.id AS aid, MAX(a.starts_at) AS last_at, p.name "
            "FROM appointments a JOIN patients p ON p.id = a.patient_id "
            "WHERE a.status = 'done' GROUP BY a.patient_id, a.service_id")]
        future = [{**dict(r), "next_at": when(r["next_at"])} for r in c.execute(
            f"SELECT patient_id, service_id, service, MIN(starts_at) AS next_at FROM appointments "
            f"WHERE patient_id IS NOT NULL AND status IN ({act}) AND starts_at >= ? "
            f"GROUP BY patient_id, service_id",
            (*appdb.ACTIVE_STATUSES, start.isoformat(timespec="seconds")))]
        marks = [{**dict(r), "at": when(r["at"])}
                 for r in c.execute("SELECT * FROM recall_marks ORDER BY id")]
    finally:
        c.close()
    return recall.compute(done, future, marks, svcs, today)["rows"]


def _recall_show_missing(rows: list[dict]) -> list[str]:
    """Каких витринных строк «Rechemări» нет в списке (засев: двое записаны на
    другую услугу, «nu răspunde ×2», «amânat»)."""
    want = {"записан на другую услугу": lambda r: r["booked"] and not r["mark"],
            "nu răspunde ×2": lambda r: r["mark"] and r["mark"]["n_noanswer"] == 2,
            "amânat": lambda r: r["mark"] and r["mark"]["result"] == "later"
                                 and r["tab"] == "snoozed"}
    return [k for k, f in want.items() if not any(f(r) for r in rows)]


def suite_seed(res: Result) -> None:
    """Засев демо (demo/seed.py) ложится на схему ПРОГРАММЫ: базу создаёт
    первый сервер, засев её наполняет, второй сервер открывает экраны. Это
    единственный сторож колонок, которые засев знает сам: смена схемы без
    правки засева краснеет здесь, а не у посетителя сайта."""
    sys.path.insert(0, str(ROOT))
    from demo import seed as dseed  # noqa: E402 — пакет демо лежит в корне репозитория
    sys.path.insert(0, str(__import__("harness").BOT))
    from app import teeth_svg as tsvg  # noqa: E402
    # копия словаря состояний в засеве (пакет `app` засев не импортирует):
    # новое состояние без строки там уронило бы засев KeyError на летописи
    res.check("засев: словарь состояний зуба = программы (STATE_RO)", dseed.STATE_RO, tsvg.STATE_RO)
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_demo_"))
    try:
        shutil.copy(ROOT / "demo" / "clinic.json", work / "clinic.json")
        with Server(env=DEMO, dir_=work):
            pass                                   # схема и миграции — от программы
        # «сегодня» — ближайший РАБОЧИЙ день по часам клиники: демо-клиника по воскресеньям закрыта
        # (`sun: null`), и засев от настоящего воскресенья оставлял «сегодня» пустым
        at = clinic_now().replace(hour=12, minute=40, second=0, microsecond=0)
        while at.weekday() >= 5:
            at += timedelta(days=1)
        # витрина «Rechemări» — в КАЖДЫЙ день, а не в день прогона: срок гигиены случаен и уходит за окно
        # списка; 35 дней подряд (посетитель приходит и в воскресенье) всегда пересекают конец месяца
        sweep = work / "sweep"
        sweep.mkdir()
        shutil.copy(work / "clinic.json", sweep / "clinic.json")
        fresh = sqlite3.connect(work / "dental.db")
        bad = []
        try:
            for k in range(35):
                day = at + timedelta(days=k)
                (sweep / "dental.db").unlink(missing_ok=True)
                dst = sqlite3.connect(sweep / "dental.db")
                fresh.backup(dst)                  # схема с -wal, не копия файла
                dst.close()
                dseed.seed(sweep / "dental.db", sweep / "clinic.json", now=day)
                miss = _recall_show_missing(_recall_rows(sweep / "dental.db", sweep / "clinic.json",
                                                         day.date()))
                if miss:
                    bad.append(f"{day:%d.%m}: {', '.join(miss)}")
        finally:
            fresh.close()
        res.ok("витрина «Rechemări» засевается в любой день (35 дней подряд)", not bad, "; ".join(bad))
        counts = dseed.seed(work / "dental.db", work / "clinic.json", now=at)
        res.ok("засев: пациенты, визиты, план, оплаты",
               counts["patients"] > 200 and counts["appointments"] > 400
               and counts["plan_items"] > 100 and counts["payments"] > 100, str(counts))
        res.ok("засев: сегодня есть визиты", sum(counts["today"].values()) > 0, str(counts["today"]))
        # плитка журнала выделяет первое слово имени: фамилия должна стоять первой, как в поле «Nume și prenume»
        db = sqlite3.connect(work / "dental.db")
        try:
            names = [r[0] for r in db.execute("SELECT name FROM patients")]
        finally:
            db.close()
        wrong = [n for n in names if n.split()[0] not in dseed.LAST or n.split()[-1] not in dseed.FIRST]
        res.ok("засев: пациент записан «Nume Prenume»", len(names) > 200 and not wrong, f"{len(wrong)} из {len(names)}: {wrong[:4]}")
        with Server(env=DEMO, dir_=work) as s:
            c = Client(s.url).login()
            res.check("журнал открывается на засеве", c.get("/admin").status, 200)
            live = _j(c.get("/api/schedule/live"))["data"]
            desk = live.get("desk") or {}
            res.ok("«La recepție» не пуста: подтверждения и план без записи",
                   bool(desk.get("confirm")) and bool(desk.get("unscheduled")),
                   str({k: len(v) if isinstance(v, list) else v for k, v in desk.items()}))
            # «Rechemări»: срок у гигиены в clinic.json + визиты 5–7 мес. назад
            res.ok("«Rechemări» на засеве не пуста (срок у гигиены, визиты полгода назад)",
                   (desk.get("recall") or {}).get("n", 0) >= 5 and counts["recall"] >= 10,
                   f"{desk.get('recall')} / {counts.get('recall')}")
            rc = _j(c.get("/api/recall"))["data"]
            res.ok("в списке есть записанный на другую услугу, «nu răspunde ×2» и «amânat»",
                   not _recall_show_missing(rc["rows"]),
                   f"нет: {_recall_show_missing(rc['rows'])} · "
                   + str([(r["name"], r["booked"], r["mark"]) for r in rc["rows"]])[:300])
            cer, shut = (_j(c.get(f"/api/cereri{q}"))["data"] for q in ("", "?tab=inchise"))
            res.check("«Cereri» на засеве: четыре открытых в разных состояниях и закрытая",
                      ([r["state"] for r in cer["rows"]], [r["state"] for r in shut["rows"]]),
                      (["noua", "noua", "sunat", "nu_raspunde"], ["refuzat"]))
            res.ok("«Cereri» на засеве: одна — из картотеки, две — с одного номера",
                   [r["in_fisa"][0]["name"] for r in cer["rows"] if r["in_fisa"]] == ["Popescu Maria"]
                   and sum(r["repetata"] == 2 for r in cer["rows"]) == 2,
                   str([(r["nume"], r["repetata"], [p["name"] for p in r["in_fisa"]]) for r in cer["rows"]]))
            res.check("«Cereri» на засеве: пункт меню с числом, полос нет",
                      (cer["menu"]["item"]["count"], cer["closed_time"], cer["app"]["elsewhere"], cer["app"]["lost"]),
                      (2, 0, False, 0))
            res.check("демо: сервера заявок нет, на него не ходят", cer["app"]["works"], False)
            pats = _j(c.get("/api/patients?q=Popescu"))["data"]
            rows = pats.get("rows") or pats.get("patients") or pats.get("items") or []
            pid = next((r["id"] for r in rows if r.get("name") == "Popescu Maria"), None)
            res.ok("витринный пациент находится поиском", pid is not None, str(pats)[:200])
            if pid is not None:
                card = _j(c.get(f"/api/patients/{pid}"))
                res.ok("фиша витринного пациента отдаётся", card.get("ok") is True
                       and "Popescu Maria" in json.dumps(card, ensure_ascii=False), str(card)[:200])
                odo = _j(c.get(f"/api/patients/{pid}/odontogram"))
                res.ok("одонтограмма с состояниями", odo.get("ok") is True
                       and "carie" in json.dumps(odo), str(odo)[:200])
                perio = _j(c.get(f"/api/patients/{pid}/perio"))
                res.ok("пародонтограмма с осмотром", perio.get("ok") is True
                       and "Examen parodontal" in json.dumps(perio, ensure_ascii=False), str(perio)[:200])
                # прикус: без записи слой «Ocluzie» демо показывал бы «nu e înregistrată»
                oz = (odo.get("data") or {}).get("ocluzie") or {}
                res.ok("прикус витринного пациента записан (слой «Ocluzie»)",
                       oz.get("recorded") is True and "Angle" in (oz.get("summary") or ""), str(oz)[:200])
                page = c.get(f"/admin/patient/{pid}/fisa043").body
                res.ok("043/e печатается с данными", "Popescu Maria" in page and "2003078140017" in page,
                       "в 043/e нет пациента или IDNP")
                res.ok("acord печатается с юрлицом демо", "Clinica Demo SRL" in c.get(f"/admin/patient/{pid}/acord").body,
                       "acord без юрлица")
                res.ok("фиша пациента открывается",
                       c.get(f"/admin/patient/{pid}").status == 200, "")
            _suite_seed_live(res, c, s.url, work / "dental.db", counts)
            for path in ("/admin/all", "/admin/week", "/admin/medici", "/admin/stats",
                         "/admin/search", "/admin/settings", "/admin/lab", "/admin/stoc", "/admin/registre"):
                res.check(f"{path} на засеве", c.get(path).status, 200)
            st = _j(c.get("/api/stats"))
            res.ok("аналитика считается на засеве", st.get("ok") is True, str(st)[:200])
    finally:
        shutil.rmtree(work, ignore_errors=True)


# Заголовки и User-Agent — как их шлют на самом деле (Chrome 141, Firefox 143,
# Safari 17 и 15, браузеры мессенджеров, роботы и превью ссылок)
_CHROME = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36")
_UA = {
    "Chrome": _CHROME,
    "Edge": _CHROME + " Edg/141.0.0.0",
    "Firefox": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:143.0) Gecko/20100101 Firefox/143.0",
    "Safari 17": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
                  "(KHTML, like Gecko) Version/17.6 Safari/605.1.15"),
    "Safari 15 (iOS)": ("Mozilla/5.0 (iPhone; CPU iPhone OS 15_8 like Mac OS X) "
                        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/15.6 "
                        "Mobile/15E148 Safari/604.1"),
    "Yandex Browser": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/138.0.0.0 YaBrowser/25.8.0.0 Safari/537.36"),
    "браузер Telegram": ("Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 (KHTML, "
                         "like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36 "
                         "Telegram-Android/12.0.1 (Samsung SM-A546B; Android 14; SDK 34; AVERAGE)"),
    "браузер Facebook": ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
                         "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/22A3354 "
                         "[FBAN/FBIOS;FBAV/480.0.0.40.103;FBDV/iPhone15,2;FBSN/iOS;FBLC/ro_RO]"),
    "headless Edge": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) HeadlessChrome/141.0.0.0 Safari/537.36 Edg/141.0.0.0"),
    "Googlebot": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "Googlebot Smartphone": ("Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) "
                             "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.7390.54 "
                             "Mobile Safari/537.36 (compatible; Googlebot/2.1; "
                             "+http://www.google.com/bot.html)"),
    "bingbot": "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
    "YandexBot": "Mozilla/5.0 (compatible; YandexBot/3.0; +http://yandex.com/bots)",
    "TelegramBot": "TelegramBot (like TwitterBot)",
    "Facebook": "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
    "WhatsApp": "WhatsApp/2.23.20.0 A",
    "Skype": "Mozilla/5.0 (Windows NT 6.1; WOW64) SkypeUriPreview Preview/0.5",
    "Slack": "Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
    "Discord": "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)",
    "curl": "curl/8.9.1",
    "python-requests": "python-requests/2.32.3",
    "Go": "Go-http-client/2.0",
    "пустой": "",
}
_NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Site": "same-site", "Sec-Fetch-User": "?1",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
_FETCH = {"Sec-Fetch-Mode": "cors", "Sec-Fetch-Dest": "empty",
          "Sec-Fetch-Site": "same-origin", "Accept": "*/*"}
_SCRIPT = {"Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "script",
           "Sec-Fetch-Site": "same-origin"}
_OLD = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


def _hd(base: dict, ua: str, **extra) -> dict:
    return {**base, "User-Agent": _UA[ua], **extra}


def suite_gate_admit(res: Result) -> None:
    """Шлюз демо даёт слот только навигации браузера (`demo/admit.py`): таблица решений в обе стороны."""
    # слот на час для любого запроса без куки (робот, превью ссылки, curl) — шести хватает, чтобы занять все
    # копии; заголовки настоящих браузеров и роботов: слот людям (иначе демо закрыто правилом), остальным нет
    sys.path.insert(0, str(ROOT))
    from demo import admit  # noqa: E402 — пакет демо лежит в корне репозитория
    res.ok("решение шлюза берётся из репозитория",
           pathlib.Path(admit.__file__).resolve() == (ROOT / "demo" / "admit.py").resolve(),
           admit.__file__)

    cases = []
    # люди: навигация вкладки — слот; без куки вовсе — сперва проба
    for ua in ("Chrome", "Edge", "Firefox", "Safari 17", "Yandex Browser",
               "браузер Telegram", "браузер Facebook"):
        cases.append((f"{ua}: переход на журнал — слот", "GET", "/admin", _hd(_NAV, ua), True,
                      admit.SLOT))
    cases += [
        ("Chrome без куки вовсе — проба, не слот", "GET", "/admin", _hd(_NAV, "Chrome"), False,
         admit.PROBE),
        ("Chrome: глубокая ссылка журнала — слот", "GET", "/admin/patient/5",
         _hd(_NAV, "Chrome"), True, admit.SLOT),
        # безголовый браузер — как посетитель: кадры сайта снимаются так
        ("headless Edge (кадры сайта) — слот", "GET", "/admin", _hd(_NAV, "headless Edge"), True,
         admit.SLOT),
        ("браузер без Sec-Fetch (Safari 15) — страница с кнопкой", "GET", "/admin",
         _hd(_OLD, "Safari 15 (iOS)"), True, admit.PAGE),
        ("переход внутри iframe — не слот", "GET", "/admin",
         _hd(_NAV, "Chrome", **{"Sec-Fetch-Dest": "iframe", "Sec-Fetch-Site": "cross-site"}),
         True, admit.PAGE),
        ("предзагрузка — не слот", "GET", "/admin",
         _hd(_NAV, "Chrome", **{"Sec-Purpose": "prefetch"}), True, admit.LATER),
        ("prerender — не слот", "GET", "/admin",
         _hd(_NAV, "Chrome", **{"Sec-Purpose": "prefetch;prerender"}), True, admit.LATER),
        ("робот, назвавшийся в UA, с заголовками навигации — не слот", "GET", "/admin",
         _hd(_NAV, "Googlebot Smartphone"), True, admit.PAGE),
        ("пустой User-Agent с заголовками навигации — не слот", "GET", "/admin",
         _hd(_NAV, "пустой"), True, admit.PAGE),
        # клиент без куки: fetch страницы (переход B4), API, формы
        ("fetch страницы (переход без перезагрузки) — не слот", "GET", "/admin/week",
         _hd(_FETCH, "Chrome"), True, admit.PAGE),
        ("GET /api/… — 401, не слот", "GET", "/api/schedule/live", _hd(_FETCH, "Chrome"), True,
         admit.API),
        ("POST /api/… — 401, не слот", "POST", "/api/patients", _hd(_FETCH, "Chrome"), True,
         admit.API),
        ("навигация на /api — 401, не слот", "GET", "/api", _hd(_NAV, "Chrome"), True, admit.API),
        ("форма без слота — на /admin", "POST", "/admin/appointment/add", _hd(_NAV, "Chrome"),
         True, admit.HOME),
        ("DELETE fetch без слота — 401", "DELETE", "/admin/x", _hd(_FETCH, "Chrome"), True,
         admit.API),
        ("HEAD журнала — не слот", "HEAD", "/admin", _hd(_NAV, "Chrome"), True, admit.PAGE),
        ("HEAD мимо журнала — 404", "HEAD", "/wp-login.php", _hd(_OLD, "curl"), False, admit.NONE),
        ("неизвестный адрес навигацией — на /admin", "GET", "/oricare", _hd(_NAV, "Chrome"), True,
         admit.HOME),
        ("сканер на /wp-login.php — 404", "GET", "/wp-login.php", _hd(_OLD, "curl"), False,
         admit.NONE),
        ("сканер на /.env — 404", "GET", "/.env", _hd(_OLD, "python-requests"), False, admit.NONE),
    ]
    for path, headers in (("/static/js/bundle.js", _hd(_SCRIPT, "Chrome")),
                          ("/static/css/panel.css", _hd(_OLD, "Googlebot")),
                          ("/favicon.ico", _hd(_OLD, "Googlebot")),
                          ("/manifest.webmanifest", _hd(_FETCH, "Chrome")),
                          ("/icon-180.png", _hd(_OLD, "Safari 15 (iOS)")),
                          ("/health", _hd(_OLD, "curl"))):
        cases.append((f"{path} без куки — отдаётся без слота", "GET", path, headers, False,
                      admit.PUBLIC))
    # роботы, превью ссылок, скрипты: без заголовков навигации — страница демо
    for ua in ("Googlebot", "bingbot", "YandexBot", "TelegramBot", "Facebook", "WhatsApp",
               "Skype", "Slack", "Discord", "curl", "python-requests", "Go"):
        cases.append((f"{ua} на журнал — страница демо, не слот", "GET", "/admin",
                      _hd(_OLD, ua), True, admit.PAGE))
    res.ok("таблица решений не пуста", len(cases) > 40, str(len(cases)))
    for label, method, path, headers, has_cookie, want in cases:
        res.check(label, admit.classify(method, path, headers, has_cookie), want)

    # второй рубеж — строка UA: роботы ловятся, браузеры нет (YaBrowser рядом
    # с YandexBot, браузеры внутри мессенджеров, безголовый Edge)
    for ua in ("Googlebot", "bingbot", "YandexBot", "TelegramBot", "Facebook", "Skype",
               "Slack", "Discord", "curl", "python-requests", "Go", "пустой"):
        res.ok(f"робот по UA: {ua}", admit.robot(_UA[ua]), _UA[ua])
    for ua in ("Chrome", "Edge", "Firefox", "Safari 17", "Safari 15 (iOS)", "Yandex Browser",
               "браузер Telegram", "браузер Facebook", "headless Edge"):
        res.ok(f"браузер не робот: {ua}", not admit.robot(_UA[ua]), _UA[ua])

    res.ok("robots.txt закрывает всё", "Disallow: /\n" in admit.ROBOTS_TXT
           and "User-agent: *" in admit.ROBOTS_TXT, admit.ROBOTS_TXT)

    # куда вести после выдачи: только журнал, не вход/выход и не чужой хост
    for raw, want in (("/admin", "/admin"),
                      ("/admin/patient/5?tab=odo", "/admin/patient/5?tab=odo"),
                      ("/admin?d=2026-10-07", "/admin?d=2026-10-07"),
                      ("/admin/search?q=Ștefan", "/admin/search?q=Ștefan"),
                      ("", "/admin"), ("/administrator", "/admin"),
                      ("//evil.example/admin", "/admin"), ("https://evil.example/admin", "/admin"),
                      ("/admin//evil.example", "/admin"), ("/admin/\\evil.example", "/admin"),
                      ("/admin/login?next=/admin/week", "/admin"), ("/admin/logout", "/admin"),
                      ("/demo/reset", "/admin"), ("/admin/x\r\nSet-Cookie: a=b", "/admin")):
        res.check(f"next {raw!r}", admit.safe_next(raw), want)


def suite_gate_words(res: Result) -> None:
    """Срок копии словами (`demo/words.py`) для шлюза и полосы демо: «de» после 20 и падежи — ошибка без лога."""
    sys.path.insert(0, str(ROOT))
    from demo import words  # noqa: E402 — пакет демо лежит в корне репозитория
    for minutes, ro, ru in ((60, "o oră", "час"), (30, "30 de minute", "30 минут"),
                            (45, "45 de minute", "45 минут"), (15, "15 minute", "15 минут"),
                            (19, "19 minute", "19 минут"), (20, "20 de minute", "20 минут"),
                            (21, "21 de minute", "21 минуту"), (22, "22 de minute", "22 минуты"),
                            (11, "11 minute", "11 минут"), (1, "un minut", "1 минуту"),
                            (2, "două minute", "2 минуты"), (90, "90 de minute", "90 минут"),
                            (101, "101 minute", "101 минуту"), (112, "112 minute", "112 минут"),
                            (120, "două ore", "2 часа"), (300, "5 ore", "5 часов"),
                            (1200, "20 de ore", "20 часов")):
        res.check(f"{minutes} мин по-румынски", words.ttl_ro(minutes), ro)
        res.check(f"{minutes} мин по-русски", words.ttl_ru(minutes), ru)
