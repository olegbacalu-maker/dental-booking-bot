"""Открытые страницы для пациента: двери, каталог, страница клиники, сканы, общий вход приложения, выключатель раздела."""
import hashlib
import json
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import catalog, catalog_page, db, logmask, pwa, views  # noqa: E402
from test_branches import DIRECTOR, _enter, _register, _sql, _token_of  # noqa: E402
from test_catalog import EVIL, FORM, HOURS, _switched  # noqa: E402
from test_contlink import _link, _open  # noqa: E402

UTC = timezone.utc
LEAK = {"name": "Denumirea Juridica SRL", "idno": "1009600099999", "email": "secret@exemplu.test",
        "contact_name": "Director Ascuns", "phone": "069999999"}
ALWAYS = [["00:00", "23:59"]] * 7
# сняты с прежнего кода опытом: манифест и sw.js(«x») до общего входа
OLD_MANIFEST = "9ead89ea297c4396cc92d6031cf6111364ccd9524a54b12e970dc8f8deb6c619"
OLD_SW = "0a46ca2f93cd9d05d20fff32b51558c227aea333f7004e617a30fe3a7a4df21e"
PAGES = ("/app", "/app?mai=1", "/app/mea", "/app/mea.css", "/app/mea.js", "/app/clinici", "/c/ABCDEF", "/c/ABCDEF?s=qr", "/v1/catalog", "/app/pacient.css", "/app/pacient.js")


def _put(s: Server, cid: str, code: str, plan: str = "standard", days: int = 200, **over) -> None:
    f = {"city": "Chișinău", "sector": "Centru", "addr_ro": "bd. Model 12", "addr_ru": "", "way": "", "langs": ["ro"],
         "phone": "+373 00 000 012", "hours": HOURS, "dirs": ["terapie"], "shown": 1, "review": "ok", "name": cid, **over}
    until = (datetime.now(UTC) + timedelta(days=days)).strftime(db.TS)
    _sql(s, "INSERT INTO clinics(id, created_at, name, idno, email, contact_name, phone) "
            "VALUES(?,'2026-01-01T00:00:00Z',?,?,?,?,?)",
         cid, LEAK["name"], LEAK["idno"] + cid, LEAK["email"], LEAK["contact_name"], LEAK["phone"])
    _sql(s, "INSERT INTO subscriptions(clinic_id, plan, valid_until, grace_days, updated_at) VALUES(?,?,?,14,'2026-01-01T00:00:00Z')",
         cid, plan, until)
    f = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v for k, v in f.items()}
    _sql(s, f"INSERT INTO clinic_cards(clinic_id, edited_at, edited_by, {', '.join(f)}) "
            f"VALUES(?,'2026-12-02T10:00:00Z','cineva@exemplu.test'{',?' * len(f)})", cid, *f.values())
    _sql(s, "INSERT INTO card_codes(code, clinic_id, created_at) VALUES(?,?,'2026-01-01T00:00:00Z')", code, cid)


def _dump(s: Server) -> str:
    con = sqlite3.connect(s.dir / "cloud.db", timeout=10)
    try:
        return "\n".join(con.iterdump())
    finally:
        con.close()


class _Tree(HTMLParser):
    """Страница деревом: узлы `[тег, атрибуты, дети]`, текст — строкой."""
    VOID = {"meta", "link", "input", "br", "img", "path", "rect", "circle", "stop"}

    def __init__(self, page: str):
        super().__init__()
        self.root = ["#", {}, []]
        self.stack, self.all = [self.root], []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        node = [tag, {k: v or "" for k, v in attrs}, []]
        self.stack[-1][2].append(node)
        self.all.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        node = [tag, {k: v or "" for k, v in attrs}, []]
        self.stack[-1][2].append(node)
        self.all.append(node)

    def handle_endtag(self, tag):
        if any(n[0] == tag for n in self.stack):
            while self.stack.pop()[0] != tag:
                pass

    def handle_data(self, data):
        self.stack[-1][2].append(data)


def _text(node, lang: str = "ro") -> str:
    """Что видно на одном языке: вторую половину и спрятанное пропускает."""
    if isinstance(node, str):
        return node.replace("\u00a0", " ")
    tag, attrs, kids = node
    if tag in ("script", "style", "title") or "hidden" in attrs or attrs.get("class") == {"ro": "ru", "ru": "ro"}[lang]:
        return ""
    return "".join(_text(k, lang) for k in kids)


def _loose(page: str) -> list[str]:
    """Чего не пустит политика страницы: строковый стиль, скрипт или обработчик, адрес чужого сайта."""
    out = []
    for tag, attrs, kids in _Tree(page).all:
        if tag == "style" or (tag == "script" and (kids or not attrs.get("src", "").startswith("/app/"))):
            out.append(f"<{tag}> строкой")
        out += [f"{tag} {a}" for a in attrs if a == "style" or a.startswith("on")]
        for a in ("src", "href"):
            if a in attrs and not re.match(r"/(?!/)|#r[ou]$|tel:\+?\d+$|https://www\.google\.com/maps/search/\?", attrs[a]):
                out.append(f"{tag} {a}={attrs[a]}")
    return out


@contextmanager
def _on(on: bool = True):
    was, catalog.ON = catalog.ON, on
    try:
        yield
    finally:
        catalog.ON = was


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def suite_hours(res: Result) -> None:
    """Часы Кишинёва; первые дни набора — четверг, пятница и суббота, зимой UTC+2."""
    got = {t: catalog.opening(HOURS, _at(t)) for t in (
        "2026-12-24T06:59", "2026-12-24T07:00", "2026-12-24T16:59", "2026-12-24T17:00", "2026-12-25T18:00",
        "2026-12-26T12:00", "2026-12-24T22:30")}
    res.check("открыто с первой минуты и до последней, дальше — ближайшее открытие", got, {
        "2026-12-24T06:59": (False, 0, "09:00"), "2026-12-24T07:00": (True, 0, "19:00"),
        "2026-12-24T16:59": (True, 0, "19:00"), "2026-12-24T17:00": (False, 1, "09:00"),
        "2026-12-25T18:00": (False, 1, "09:00"), "2026-12-26T12:00": (False, 2, "09:00"),
        "2026-12-24T22:30": (False, 0, "09:00")})
    res.check("летом тот же час по UTC — другой в Кишинёве",
              [catalog.opening(HOURS, _at(t))[0] for t in ("2027-03-26T06:30", "2027-03-29T06:30")], [False, True])
    once = [[], [], [], ["10:00", "12:00"], [], [], []]
    res.check("открыта раз в неделю: после закрытия — через семь дней", catalog.opening(once, _at("2026-12-24T11:00")),
              (False, 7, "10:00"))
    res.check("часы не указаны — ничего", (catalog.opening([[]] * 7, _at("2026-12-24T11:00")), catalog.opening([], _at("2026-12-24T11:00"))),
              (None, None))
    base = {"code": "ABCDEF", **{k: FORM.get(k, "") for k in catalog.FIELDS}, "hours": HOURS, "edited_at": "2026-12-02T10:00:00Z"}
    line = lambda page, lang: next((_text(n, lang) for n in _Tree(page).all if n[1].get("class", "").startswith("op")), "")  # noqa: E731
    want = {"2026-12-24T10:00": ("Deschis acum · până la 19:00", "Открыто сейчас · до 19:00", "Deschis · până la 19:00"),
            "2026-12-24T05:00": ("Închis acum · se deschide azi la 09:00", "Сейчас закрыто · откроется сегодня в 09:00",
                                 "Închis · se deschide la 09:00"),
            "2026-12-24T20:00": ("Închis acum · se deschide mâine la 09:00", "Сейчас закрыто · откроется завтра в 09:00",
                                 "Închis · se deschide mâine la 09:00"),
            "2026-12-26T20:00": ("Închis acum · se deschide luni la 09:00", "Сейчас закрыто · откроется в понедельник в 09:00",
                                 "Închis · se deschide luni la 09:00")}
    res.check("слова о часах: открыто, сегодня, завтра, день недели",
              {t: (line(catalog_page.clinic(base, _at(t), False), "ro"), line(catalog_page.clinic(base, _at(t), True), "ru"),
                   line(catalog_page.listing([base], _at(t)), "ro")) for t in want}, want)
    near = lambda t: [_text(n) for n in _Tree(catalog_page.clinic(base, _at(t), True)).all if n[1].get("class") == "near"]  # noqa: E731
    res.check("в таблице помечен сегодняшний день, вечером — завтрашний",
              [near("2026-12-24T10:00"), near("2026-12-24T20:00")], [["Joi · azi09:00–19:00"], ["Vineri · mâine09:00–19:00"]])
    shut = _text(_Tree(catalog_page.clinic({**base, "hours": [[]] * 7}, _at("2026-12-24T10:00"), False)).root)
    res.ok("часы не указаны — ни строки «открыто», ни раздела", "Program" not in shut.replace("programare", "")
           and "chis" not in shut and "Sună" in shut, shut)
    call = lambda t: _text(_Tree(catalog_page.clinic(base, _at(t), True)).root)  # noqa: E731
    res.ok("закрыто — на кнопке час, с которого звонить",
           "Sună de la 09:00" in call("2026-12-24T20:00") and "Sună de la" not in call("2026-12-24T10:00"))


def suite_lunch(res: Result) -> None:
    """Перерыв на страницах пациента; первый день набора — четверг, зимой UTC+2."""
    lunch = [["09:00", "13:00", "14:00", "19:00"]] * 5 + [["09:00", "14:00"], []]
    got = [(catalog.opening(lunch, _at(f"2026-12-{t}")), catalog.paused(lunch, _at(f"2026-12-{t}"))) for t in (
        "24T10:59", "24T11:00", "24T11:59", "24T12:00", "24T17:00", "24T06:00", "26T12:30", "27T10:00")]
    res.check("перерыв: закрыто с первой минуты до последней, до него и после — часы своего отрезка", got, [
        ((True, 0, "13:00"), False), ((False, 0, "14:00"), True), ((False, 0, "14:00"), True), ((True, 0, "19:00"), False),
        ((False, 1, "09:00"), False), ((False, 0, "09:00"), False), ((False, 2, "09:00"), False), ((False, 1, "09:00"), False)])
    base = {"code": "ABCDEF", **{k: FORM.get(k, "") for k in catalog.FIELDS}, "hours": lunch, "edited_at": "2026-12-02T10:00:00Z", "cereri": True}
    page = _Tree(catalog_page.clinic(base, _at("2026-12-24T11:30"), True)).root
    ro, ru = _text(page, "ro"), _text(page, "ru")
    res.ok("в перерыв: слово «перерыв», час и звонок с этого часа, на двух языках",
           all(w in ro.replace("\xa0", " ") for w in ("Închis acum · pauză până la 14:00", "Sună de la 14:00", "Joi · azi09:00–13:00, 14:00–19:00"))
           and all(w in ru.replace("\xa0", " ") for w in ("Сейчас закрыто · перерыв до 14:00", "Звонки с 14:00")), ro + ru)
    res.ok("в списке — то же короче", "Închis · pauză până la 14:00" in _text(_Tree(catalog_page.listing([base], _at("2026-12-24T11:30"))).root).replace("\xa0", " "))
    res.check("/v1/catalog: часы прежнего вида, перерыв рядом", [catalog.feed([base], _at("2026-12-24T11:30"))["clinics"][0][k][4:] for k in ("hours", "pauza")],
              [[["09:00", "19:00"], ["09:00", "14:00"], []], [["13:00", "14:00"], [], []]])


def suite_words(res: Result) -> None:
    res.check("телефон в адресе звонка: цифры и первый плюс",
              [catalog.tel(p) for p in ("+373 (69) 00-00-12", "022 000 012", "0+22 000 012")],
              ["tel:+37369000012", "tel:022000012", "tel:022000012"])
    res.check("инициалы — как в предпросмотре кабинета",
              [catalog_page.initials(n) for n in ("Clinica Exemplu Dent", "Zâmbet", "Dent & Co", "«Șarm» Dent", "a")],
              ["CD", "ZÂ", "DC", "«Ș", "A"])
    res.check("счёт клиник: одна, две, двадцать",
              [_text(_Tree(catalog_page.count(n)).root) for n in (1, 2, 19, 20, 101, 120)],
              ["o clinică · în ordine alfabetică", "2 clinici · în ordine alfabetică", "19 clinici · în ordine alfabetică",
               "20 de clinici · în ordine alfabetică", "101 clinici · în ordine alfabetică",
               "120 de clinici · în ordine alfabetică"])
    res.check("направления переведены все", set(catalog_page.DIRS_RU), set(catalog.DIRS))
    marks = lambda s: sorted(re.findall(r"\{\w+\}", s))  # noqa: E731
    res.check("подстановки у обоих языков одни (кроме числа «o clinică»)",
              [k for k, (ro, ru) in catalog_page.T.items() if marks(ro) != marks(ru)], ["one"])


def suite_pages(res: Result) -> None:
    # понедельник этой недели, не дата: сроки лицензий в `_put` считаются от настоящего «сейчас»
    today = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0)
    with _switched(True, today - timedelta(days=today.weekday())) as env, Server(env=env) as s:
        _put(s, "c1", "AAAAAA", name="Zâmbet Dent", hours=ALWAYS, langs=["ro", "ru"], addr_ru="бул. Модел, 12",
             way="Etajul 1, din curte")
        _put(s, "c2", "BBBBBB", name="Șarm Dental", city="Bălți")
        _put(s, "c3", "CCCCCC", name="Studio Exemplu", phone="022 000 013", dirs=["chirurgie"])
        hidden = {"DDDDDD": {"shown": 0}, "EEEEEE": {"review": "new"}, "FFFFFF": {"plan": "trial"}, "GGGGGG": {"days": -60},
                  "HHHHHH": {"phone": ""}}
        for i, (code, over) in enumerate(hidden.items()):
            _put(s, f"h{i}", code, **{"name": f"Ascunsa {i}", **over})
        before, anon = _dump(s), Client(s.url)

        feed = anon.get("/v1/catalog")
        data = json.loads(feed.body) if feed.status == 200 else {}
        res.check("/v1/catalog: по алфавиту без диакритики, только видимые",
                  [c["name"] for c in data.get("clinics", [])], ["Șarm Dental", "Studio Exemplu", "Zâmbet Dent"])
        res.ok("/v1/catalog: открыт, пять минут в кэше",
               feed.status == 200 and feed.headers.get("cache-control") == "max-age=300", repr(feed.headers))
        res.check("/v1/catalog: ровно поля спецификации",
                  (sorted(data), sorted({k for c in data["clinics"] for k in c}), data["clinics"][-1]),
                  (["at", "clinics", "v"],
                   ["addr", "cereri", "city", "code", "dirs", "hours", "langs", "name", "pauza", "phone", "sector"],
                   {"code": "AAAAAA", "name": "Zâmbet Dent", "city": "Chișinău", "sector": "Centru",
                    "addr": {"ro": "bd. Model 12", "ru": "бул. Модел, 12"}, "phone": "+373 00 000 012",
                    "langs": ["ro", "ru"], "dirs": ["terapie"], "hours": ALWAYS, "pauza": [[]] * 7, "cereri": False}))

        got = {p: anon.get(p) for p in ("/app", "/app/clinici", "/app/mea", "/c/AAAAAA", "/c/AAAAAA?s=qr", "/c/aaaaaa", "/c/ZZZZZZ")}
        res.check("страницы открываются без входа", {p: r.status for p, r in got.items()}, dict.fromkeys(got, 200))
        policy = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
                  "manifest-src 'self'; worker-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
        res.check("политика страницы — из спецификации, без кэша, без куки, не для поиска",
                  [p for p, r in got.items() if (r.headers.get("content-security-policy"), r.headers.get("cache-control"),
                                                 r.headers.get("set-cookie"), r.headers.get("x-robots-tag"))
                   != (policy, "no-store", None, "noindex, nofollow")], [])
        res.check("ни строкового скрипта, ни стиля, ни чужого адреса", {p: _loose(r.body) for p, r in got.items() if _loose(r.body)}, {})
        first = _Tree(got["/app"].body)
        res.check("/app — для пациента: одна карточка, одна кнопка — каталог",
                  ([n[1]["href"] for n in first.all if n[0] == "a" and n[1].get("class", "").startswith("btn")],
                   sum(n[0] == "section" for n in first.all)), (["/app/clinici"], 1))
        res.check("/app: клинике — строка-ссылка в кабинет, по-русски — в русский",
                  [(n[1]["href"], _text(n)) for n in first.all if n[0] == "a" and n[1].get("href", "").startswith("/cont")],
                  [("/cont", "Lucrez într-o clinică"), ("/cont?lang=ru", "Я работаю в клинике")])
        page = _Tree(got["/app/clinici"].body)
        res.check("каталог без скрипта: все видимые клиники по алфавиту, каждая ведёт на свою страницу",
                  [(n[1]["href"], _text(n)) for n in page.all if n[1].get("class") == "nm"],
                  [("/c/BBBBBB", "Șarm Dental"), ("/c/CCCCCC", "Studio Exemplu"), ("/c/AAAAAA", "Zâmbet Dent")])
        full, scanned = _Tree(got["/c/AAAAAA"].body), _Tree(got["/c/AAAAAA?s=qr"].body)
        ro, ru = _text(full.root), _text(full.root, "ru")
        res.ok("страница клиники: имя, адрес с городом, как пройти, направления, языки, телефон, дата правки",
               all(w in ro for w in ("Zâmbet Dent", "bd. Model 12, Chișinău", "Etajul 1, din curte", "Terapie", "Română · Русский",
                                     "+373 00 000 012", "02.12.2026", "Luni · azi00:00–23:59", "Marți00:00–23:59")), ro)
        res.ok("по-русски: русский адрес и направления", "бул. Модел, 12, Chișinău" in ru and "Терапия" in ru
               and "Понедельник · сегодня00:00–23:59" in ru and "Вторник00:00–23:59" in ru and "bd. Model" not in ru, ru)
        res.ok("вместо кнопки заявки — «sunați la clinică»", "Pentru programare, sunați la clinică." in ro
               and "/app/cerere" not in got["/c/AAAAAA"].body)
        calls = [n[1]["href"] for n in full.all if n[1].get("href", "").startswith("tel:")]
        res.check("позвонить можно с кнопки и с номера", calls, ["tel:+37300000012"] * 2)
        res.ok("после скана: «Codul QR al clinicii», код для счёта; на обычной странице его нет",
               "Codul QR al clinicii" in _text(scanned.root) and "data-scan='AAAAAA'" in got["/c/AAAAAA?s=qr"].body
               and "data-scan" not in got["/c/AAAAAA"].body and "QR" not in ro)
        res.check("код строчными буквами — та же клиника", got["/c/aaaaaa"].body, got["/c/AAAAAA"].body)

        rule = re.search(r"redir https://cloud\.dentpilot\.md(/c/\S+) 302", (CLOUD / "deploy" / "Caddyfile").read_text(encoding="utf-8"))
        landed = anon.get(rule.group(1).replace("{re.card.1}", "AAAAAA")) if rule else None
        res.ok("наклейка: сразу страница клиники — экрана /app на пути после скана нет",
               landed is not None and (landed.status, landed.location) == (200, "") and "data-scan='AAAAAA'" in landed.body
               and "http-equiv" not in landed.body and not re.search(r"location(\.href)?\s*=[^=]|location\.(assign|replace)\(",
                                                                    anon.get("/app/pacient.js").body), landed and landed.location)

        asked = [*hidden, "ZZZZZZ", "abc", "%3Cscript%3E", "A" * 3000]
        same = {(r.status, r.body, r.headers.get("cache-control"), r.headers.get("content-security-policy"))
                for c in asked for q in ("", "?s=qr") for r in [anon.get(f"/c/{c}{q}")]}
        res.ok("скрытая клиника, свободный код и мусор — один и тот же ответ", len(same) == 1, f"разных ответов {len(same)}")
        res.ok("«недоступна» — словами, без кода", "Fișa clinicii nu este disponibilă acum." in _text(_Tree(got["/c/ZZZZZZ"].body).root)
               and "ZZZZZZ" not in got["/c/ZZZZZZ"].body)
        every = feed.body + "".join(r.body for r in got.values())
        res.check("ни юридического имени, ни IDNO, ни почты, ни директора, ни тарифа, ни скрытых клиник",
                  [w for w in (*LEAK.values(), "cineva@", "standard", "Ascunsa", "valid_until") if w in every], [])
        res.ok("просмотр ничего не пишет в базу", _dump(s) == before)

        for path, kind in (("/app/pacient.css", "text/css"), ("/app/pacient.js", "text/javascript")):
            r = anon.get(path)
            res.ok(f"{path}: свой тип, хранится год, адрес с отпечатком в странице",
                   r.status == 200 and r.headers["content-type"].startswith(kind) and "immutable" in r.headers["cache-control"]
                   and f"{path}?v={hashlib.sha256(r.body.encode()).hexdigest()[:12]}" in got["/app"].body, repr(r.headers))
            res.ok(f"{path}: ни одного чужого адреса", "http" not in r.body and "//" not in re.sub(r"^\s*//.*$", "", r.body, flags=re.M))


def suite_empty(res: Result) -> None:
    with _switched(True) as env, Server(env=env) as s:
        r = Client(s.url).get("/app/clinici")
        text = _text(_Tree(r.body).root)
        res.ok("пустой каталог открывается: словами, без счёта", r.status == 200 and "În Chișinău nu sunt încă clinici partenere." in text
               and "în ordine alfabetică" not in text, text)
        res.check("пустой /v1/catalog", json.loads(Client(s.url).get("/v1/catalog").body)["clinics"], [])


def suite_evil(res: Result) -> None:
    """Написанное клиникой — текст: ни тега, ни атрибута, ни своего адреса."""
    with _switched(True) as env, Server(env=env) as s:
        evil = EVIL + " onclick=x {addr}{ora}"
        _put(s, "c1", "AAAAAA", **{k: evil for k in ("name", "sector", "addr_ro", "addr_ru", "way", "city")},
             phone="+373 00 000 012'\"><b>")
        anon = Client(s.url)
        pages = {p: anon.get(p).body for p in ("/app/clinici", "/c/AAAAAA", "/c/AAAAAA?s=qr")}
        res.ok("якорь: клиника на страницах есть", all("onclick=x" in b for b in pages.values()))
        res.check("текст клиники не становится разметкой", {p: _loose(b) for p, b in pages.items() if _loose(b)}, {})
        res.ok("вписанное клиникой не создаёт тегов",
               not any(n[0] == "b" for b in pages.values() for n in _Tree(b).all)
               and all(sum(n[0] == "script" for n in _Tree(b).all) == 1 for b in pages.values()))
        res.ok("и видно буквами", all("<script>alert(1)</script>'\"&" in _text(_Tree(b).root) for b in pages.values()))
        page = anon.get("/app/mea").body
        nodes = _Tree(page).all
        res.check("«Clinica mea»: текст клиники — текст и в разметке, и в атрибуте для скрипта",
                  (_loose(page), sum(n[0] == "script" for n in nodes), [n[1]["data-nume"] for n in nodes if "data-nume" in n[1]],
                   [n[2] for n in nodes if n[1].get("class") == "nm" and n[2] and isinstance(n[2][0], str)]),
                  ([], 2, [evil], [[evil]]))


def suite_log(res: Result) -> None:
    """Кто какую клинику открывал, по журналам не видно: код клиники закрыт меткой, скан считается без журнала."""
    with _switched(True) as env, Server(env=env, log_level="info") as s:
        _put(s, "c1", "AAAAAA", name="Clinica Jurnal", cereri_on=1)
        c = Client(s.url)
        for path in ("/c/AAAAAA", "/c/AAAAAA?s=qr", "/c/ZZZZZZ", "/app/cerere/AAAAAA?s=qr", "/app/cerere/ZZZZZZ", "/app/clinici"):
            c.get(path)
        c.post("/app/api/scan", headers={"Origin": s.url}, c="AAAAAA")
        time.sleep(0.3)                  # журнал доступа пишется после ответа
        seen = re.findall(r'"(?:GET|POST) (\S+) HTTP', log := s.log())
        res.check("журнал доступа: страницы пациента — с меткой вместо кода", [p for p in seen if p.startswith(("/c/", "/app/"))],
                  ["/c/<cod>", "/c/<cod>?s=qr", "/c/<cod>", "/app/cerere/<cod>?s=qr", "/app/cerere/<cod>", "/app/clinici", "/app/api/scan"])
        res.ok("кода клиники в журнале нет ни в одной строке", "AAAAAA" not in log and "ZZZZZZ" not in log, log[-800:])
        res.check("скан посчитан и под меткой", _sql(s, "SELECT clinic_id, scans FROM qr_stats"), [("c1", 1)])
    caddy = (CLOUD / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    head, sites = caddy.replace("\r\n", "\n").split("\ncloud.dentpilot.md {\n", 1)
    res.check("Caddy журнала доступа не ведёт", re.findall(r"^\s*log\b.*", sites, re.M), [])
    rule = re.search(r'^\t\t\trequest>uri regexp "(.+)" "(.+)"$', head, re.M)
    res.ok("журнал ошибок Caddy: правило для адреса есть", rule)
    put = re.sub(r"\$\{(\d)\}", r"\\g<\1>", rule[2]) if rule else ""
    seen = lambda path: re.sub(rule[1], put, path) if rule else path  # noqa: E731
    known = [p for rx in (logmask._LINK, logmask._DLR) for p in re.match(r"\((.+?)\)", rx.pattern)[1].split("|")]
    res.check("журнал ошибок Caddy: каждый адрес, закрытый у uvicorn, закрыт и здесь",
              [seen(p + "K7Q2MX?l=ru") for p in known], [p + "<cod>?l=ru" for p in known])
    res.check("журнал ошибок Caddy: короткий адрес из SMS закрыт, прочие видны",
              [seen(p) for p in ("/K7Q2MX", "/k7q2mx?l=ru", "/og/confirm.png", "/cont?x=1", "/app/clinici", "/app/api/cerere")],
              ["/<cod>", "/<cod>?l=ru", "/og/confirm.png", "/cont?x=1", "/app/clinici", "/app/api/cerere"])
    res.ok("журнал ошибок Caddy: адреса прошлой страницы нет", "\n\t\t\trequest>headers>Referer delete\n" in head)


def suite_scan(res: Result) -> None:
    with _switched(True) as env, Server(env=env) as s:
        _put(s, "c1", "AAAAAA")
        _put(s, "c2", "BBBBBB", shown=0)
        c, ours = Client(s.url), {"Origin": s.url}
        stats = lambda: _sql(s, "SELECT clinic_id, scans, cereri FROM qr_stats")  # noqa: E731
        codes = [c.post("/app/api/scan", headers=h, c=code).status for code, h in (
            ("AAAAAA", ours), ("aaaaaa", ours), ("BBBBBB", ours), ("ZZZZZZ", ours), ("", ours),
            ("AAAAAA", {"Origin": "https://evil.example"}), ("AAAAAA", {**ours, "User-Agent": "WhatsApp/2.23"}))]
        res.check("ответ на скан всегда один: видимая, скрытая, чужая, робот", codes, [204] * 7)
        res.check("посчитаны только сканы видимой клиники со своей страницы", stats(), [("c1", 2, 0)])
        res.ok("месяц — по часам Кишинёва", re.fullmatch(r"20\d\d-\d\d", _sql(s, "SELECT month FROM qr_stats")[0][0]))
        for _ in range(40):
            c.post("/app/api/scan", headers=ours, c="AAAAAA")
        res.check("предел с одного адреса — 30 в час, вместе с промахами", stats(), [("c1", 27, 0)])
        res.ok("скан не оставляет ни журнала, ни адреса посетителя",
               not _sql(s, "SELECT 1 FROM audit WHERE clinic_id='c1'") and "127.0.0.1" not in _dump(s))
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript("CREATE TABLE clinics(id); CREATE TABLE card_codes(code, clinic_id);"
                      "CREATE TABLE qr_stats(clinic_id, month, scans DEFAULT 0, PRIMARY KEY(clinic_id, month));"
                      "INSERT INTO clinics VALUES('c1'); INSERT INTO card_codes VALUES('AAAAAA','c1')")
    real, catalog.hidden = catalog.hidden, lambda *_a: ""
    try:
        for t in ("2026-12-31T21:59", "2026-12-31T22:00"):
            catalog.scan(con, "AAAAAA", _at(t))
    finally:
        catalog.hidden = real
    res.check("полночь Кишинёва начинает новый месяц", [tuple(r) for r in con.execute("SELECT month, scans FROM qr_stats")],
              [("2026-12", 1), ("2027-01", 1)])
    con.close()


def suite_entry(res: Result) -> None:
    """Общий вход: открытый кабинет — туда, остальным — двери."""
    with _switched(True) as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        button = Client(s.url)
        _open(button, _link(Client(s.url), _token_of(s, cid))[1])
        before = _dump(s)
        got = [(r.status, r.location, r.headers.get("cache-control")) for r in (c.get("/app"), button.get("/app"), Client(s.url).get("/app"))]
        res.check("вход открыт (своей почтой, кнопкой программы) — кабинет, иначе — двери", got,
                  [(303, "/cont", "no-store")] * 2 + [(200, "", "no-store")])
        res.ok("общий вход ничего не пишет", _dump(s) == before)
        _sql(s, "UPDATE cont_sessions SET expires_at='2026-01-01T00:00:00Z'")
        res.check("сессия кончилась — двери", c.get("/app").status, 200)
        m = json.loads(c.get("/manifest.webmanifest").body)
        res.check("манифест: общий вход и имя, id и область прежние", {k: m.get(k) for k in ("id", "start_url", "scope", "name", "short_name")},
                  {"id": "/cont", "start_url": "/app", "scope": "/", "name": "DentPilot", "short_name": "DentPilot"})
        res.ok("/sw.js знает /app", 'startsWith("/app/")' in c.get("/sw.js").body)


def suite_doors(res: Result) -> None:
    """Вошедший в кабинет ходит по страницам пациента: в кабинет ведёт только «Lucrez într-o clinică»."""
    with _switched(True) as env, Server(env=env) as s:
        _put(s, "c1", "AAAAAA")
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        button = Client(s.url)
        _open(button, _link(Client(s.url), _token_of(s, cid))[1])
        before = _dump(s)
        for who, cl in (("своей почтой", c), ("кнопкой программы", button)):
            queue, seen, away = ["/app/clinici", "/c/AAAAAA?s=qr", "/app/cerere/AAAAAA", "/c/ZZZZZZ"], {}, {}
            while queue:
                at = queue.pop()
                r = seen[at] = cl.get(at)
                links = {n[1]["href"] for n in _Tree(r.body).all if n[0] == "a" and n[1].get("href", "").startswith("/")}
                away |= {at: r.location or r.status} if r.status != 200 else {}
                queue += [x for x in links if not x.startswith("/cont") and x not in seen and x not in queue]
            res.check(f"вход {who}: ни одна ссылка страниц пациента не уводит в кабинет", away, {})
            res.ok(f"вход {who}: «Mai mult» и логотип — экран с дверями", pwa.DOORS in seen
                   and seen[pwa.DOORS].body == Client(s.url).get(pwa.DOORS).body and "Lucrez într-o clinică" in seen[pwa.DOORS].body)
            res.check(f"вход {who}: «Lucrez într-o clinică» — кабинет без нового входа",
                      [(r.status, "/cont/iesire" in r.body) for r in (cl.get("/cont"), cl.get("/cont?lang=ru"))], [(200, True)] * 2)
            res.check(f"вход {who}: со значка — снова кабинет", cl.get("/app").location, "/cont")
        res.ok("обход страниц пациента ничего не пишет", _dump(s) == before)
    with _on():
        res.ok("«нет сети» на странице пациента: логотип — тоже двери", f"b.href='{pwa.DOORS}'" in views.offline_page())


def suite_off(res: Result) -> None:
    with _switched(False) as env, _on(False), Server(env=env) as s:
        _put(s, "c1", "ABCDEF")
        before, anon = _dump(s), Client(s.url)
        nowhere = anon.get("/nu-exista")
        got = {p: anon.get(p) for p in PAGES} | {"scan": anon.post("/app/api/scan", c="ABCDEF")}
        res.check("выключен: новые адреса отвечают как несуществующий",
                  {p for p, r in got.items() if (r.status, r.body) != (404, nowhere.body)}, set())
        res.ok("выключен: скан не пишется", _dump(s) == before)
        res.check("выключен: манифест байт в байт прежний", hashlib.sha256(anon.get("/manifest.webmanifest").body.encode()).hexdigest(),
                  OLD_MANIFEST)
        res.check("выключен: sw.js сервера — от прежнего текста", anon.get("/sw.js").body, pwa.sw_js(views.offline_page()))
    with _on(False):
        res.check("выключен: sw.js байт в байт прежний", hashlib.sha256(pwa.sw_js("x").encode()).hexdigest(), OLD_SW)


def _node(res: Result, code: str, files: dict[str, str]) -> dict | None:
    node = shutil.which("node")
    if not res.ok("node есть — скрипт проверяется исполнением", node is not None, "node не найден в PATH"):
        return None
    with tempfile.TemporaryDirectory(prefix="dp_patient_") as d:
        for name, text in {"run.js": code, **files}.items():
            pathlib.Path(d, name).write_text(text, encoding="utf-8")
        p = subprocess.run([node, "run.js"], cwd=d, capture_output=True, text=True, encoding="utf-8", timeout=60)
    try:
        return json.loads(p.stdout)
    except ValueError:
        res.ok("node исполнил скрипт", False, f"код {p.returncode}\n" + (p.stdout + p.stderr)[-1500:])
        return None


_SW_RUN = r"""
const src = require("fs").readFileSync("sw.js", "utf8"), O = "https://cloud.example", on = {};
const shown = [];
const self = {location: new URL(O + "/sw.js"), addEventListener: (t, f) => { on[t] = f; }, clients: {},
              registration: {showNotification: (t, o) => { shown.push(o.data.navigate); return Promise.resolve(); }}};
const caches = {match: (p) => Promise.resolve(p)};
new Function("self", "caches", "fetch", src)(self, caches, () => Promise.reject(new Error("offline")));
(async () => {
  const taken = {}, to = {};
  for (const p of ["/cont", "/cont/sms", "/app", "/app/clinici", "/app?mai=1", "/appx", "/contx", "/c/ABCDEF", "/admin", "/"]) {
    let got = null;
    on.fetch({request: {mode: "navigate", method: "GET", url: O + p}, respondWith: (r) => { got = r; }});
    taken[p] = got && await got;
  }
  for (const p of ["/cont?c=c1#plati", "/app/rezervare", "/app", "/appx", "/admin", "https://evil.example/app"]) {
    shown.length = 0;
    on.push({data: {json: () => ({web_push: 8030, notification: {title: "T", navigate: p}})}, waitUntil: () => {}});
    to[p] = shown[0].replace(O, "");
  }
  console.log(JSON.stringify({taken, to}));
})();
"""


def suite_sw(res: Result) -> None:
    with _on():
        out = _node(res, _SW_RUN, {"sw.js": pwa.sw_js("x")})
    if out is None:
        return
    off = pwa.OFFLINE_PATH
    res.check("без сети: своя страница у /cont и /app, остальное не перехвачено", out["taken"],
              {"/cont": off, "/cont/sms": off, "/app": off, "/app/clinici": off, "/app?mai=1": off, "/appx": None, "/contx": None,
               "/c/ABCDEF": None, "/admin": None, "/": None})
    res.check("уведомление ведёт на прежний адрес кабинета и на /app, чужое — на общий вход", out["to"],
              {"/cont?c=c1#plati": "/cont?c=c1#plati", "/app/rezervare": "/app/rezervare", "/app": "/app", "/appx": "/app",
               "/admin": "/app", "https://evil.example/app": "/app"})


# страница сервера, разобранная в дерево, и её же скрипт: браузера в прогоне нет
_DOM = r"""
let focused = "";
const fs = require("fs"), src = fs.readFileSync("pacient.js", "utf8"), D = JSON.parse(fs.readFileSync("in.json", "utf8"));
class El {
  constructor(n, up) {
    this.tag = n[0]; this.a = n[1]; this.up = up; this.on = {}; this.kids = n[2].map((k) => typeof k === "string" ? k : new El(k, this));
    if (this.tag === "select") { this.options = this.all("option").map((o) => ({value: o.textContent})); this.value = this.options[0].value; }
    if (this.tag === "input") this.value = "";
    const el = this;
    this.classList = {toggle(c, on) { const s = new Set((el.a.class || "").split(" ")); on ? s.add(c) : s.delete(c); el.a.class = [...s].join(" "); }};
  }
  getAttribute(k) { return k in this.a ? this.a[k] : null; }
  setAttribute(k, v) { this.a[k] = String(v); }
  removeAttribute(k) { delete this.a[k]; }
  get hidden() { return "hidden" in this.a; }
  set hidden(v) { if (v) this.a.hidden = ""; else delete this.a.hidden; }
  get textContent() { return this.kids.map((k) => typeof k === "string" ? k : k.textContent).join(""); }
  set textContent(v) { this.kids = [v]; }
  addEventListener(t, f) { (this.on[t] = this.on[t] || []).push(f); }
  focus() { focused = this.a.id; }
  fire(t) { let stopped = false; (this.on[t] || []).forEach((f) => f({preventDefault() { stopped = true; }})); return stopped; }
  walk() { return this.kids.flatMap((k) => typeof k === "string" ? [] : [k, ...k.walk()]); }
  is(sel) {
    const m = /^(\w*)(?:\.([\w-]+))?(?:\[([\w-]+)\])?$/.exec(sel);
    return (!m[1] || this.tag === m[1]) && (!m[2] || (this.a.class || "").split(" ").includes(m[2])) && (!m[3] || m[3] in this.a);
  }
  all(sel) {
    const kids = /^#(\w+) > (\w+)$/.exec(sel);
    if (kids) return this.walk().filter((e) => e.tag === kids[2] && e.up.a.id === kids[1]);
    return this.walk().filter((e) => e.is(sel));
  }
  querySelector(sel) { return this.all(sel)[0] || null; }
}
function open(tree, o) {
  const root = new El(tree, null), html = root.querySelector("html"), ev = {}, beacons = [], sw = [], reloads = [];
  const store = (m) => ({getItem(k) { if (o.closed) throw new Error("closed"); return k in m ? m[k] : null; },
                         removeItem(k) { delete m[k]; }, setItem(k, v) { if (o.closed) throw new Error("closed"); m[k] = v; }});
  const doc = {documentElement: html, body: root.querySelector("body"), visibilityState: "visible",
    addEventListener: (t, f) => { ev[t] = f; }, getElementById: (id) => root.walk().find((e) => e.a.id === id) || null,
    querySelector: (s) => root.querySelector(s), querySelectorAll: (s) => root.all(s)};
  const time = {now: 1000000};
  new Function("document", "location", "localStorage", "sessionStorage", "history", "navigator", "matchMedia", "URLSearchParams", "Date", "fetch", "window", src)(
    doc, {hash: o.hash || "", pathname: "/x", search: "", reload: () => reloads.push(1)}, store(o.local), store(o.tab), {replaceState() {}},
    {sendBeacon: (u, b) => { beacons.push(u + "?" + b); return true; },
     userAgent: o.ua || "Mozilla/5.0 (Linux; Android 14)", standalone: o.standalone, maxTouchPoints: 5,
     serviceWorker: {register: (u) => { sw.push(u); return Promise.resolve(); }}},
    () => ({matches: !!o.app}), URLSearchParams, {now: () => time.now},
    () => ({then: (ok, no) => o.down ? no() : ok({ok: true})}), {addEventListener: (t, f) => { ev[t] = f; }});
  const early = html.a["data-l"];
  if (o.early) ev.beforeinstallprompt(o.early);
  ev.DOMContentLoaded();
  const id = (x) => doc.getElementById(x), word = (el) => el.all("." + html.a["data-l"])[0].textContent;
  return {root, html, id, ev, beacons, sw, reloads, time, early,
    list: () => ({names: root.all("#list > li").filter((li) => !li.hidden).map((li) => li.all(".nm")[0].textContent),
                  cnt: id("cnt").hidden ? null : word(id("cnt")), nocity: id("nocity").hidden ? null : word(id("nocity")),
                  nomatch: !id("nomatch").hidden}),
    city: (v) => { id("city").value = v; id("city").fire("change"); }, type: (v) => { id("q").value = v; id("q").fire("input"); },
    dir: (k) => root.all("[data-dir]").find((b) => b.a["data-dir"] === k).fire("click"),
    say: (l) => root.all("[data-lang]").find((a) => a.a["data-lang"] === l).fire("click")};
}
const out = {};
const L = {}, T = {};
let p = open(D.list, {local: L, tab: T});
out.first = p.list();
p.type("sTUDIO"); out.typed = p.list(); p.type("model ZÂMBET"); out.fold = p.list(); p.type("бул"); out.ruAddr = p.list();
p.type("nimic"); out.miss = p.list(); p.type("");
p.dir("chirurgie"); out.dir = p.list(); out.pressed = p.root.all("[data-dir]").filter((b) => b.a["aria-pressed"] === "true").map((b) => b.a["data-dir"]);
p.dir(""); p.city("Bălți"); out.balti = p.list(); p.city("Soroca"); out.soroca = p.list();
out.stopped = p.say("ru"); out.ru = {l: p.html.a["data-l"], lang: p.html.lang, title: p.root.querySelector("title").textContent, hint: p.id("q").placeholder, list: p.list()};
out.kept = {...L};
p = open(D.list, {local: L, tab: T}); out.again = {early: p.early, city: p.id("city").value};
p = open(D.list, {local: {"dp-city": "Atlantida"}, tab: {}}); out.badCity = p.id("city").value;
p = open(D.list, {local: {}, tab: {}, hash: "#ru"}); out.hash = p.early;
const S = {}, W = {};
p = open(D.scan, {local: S, tab: W}); out.scan = p.beacons; out.mem = {...S}; out.sw = p.sw;
out.rescan = open(D.scan, {local: S, tab: W}).beacons;
p.time.now += 100000; p.ev.visibilitychange(); out.soon = p.reloads.length; p.time.now += 300000; p.ev.visibilitychange(); out.late = p.reloads.length;
p = open(D.scan, {local: {}, tab: {}, down: true}); p.time.now += 400000; p.ev.visibilitychange(); out.down = p.reloads.length;
p = open(D.list, {local: {}, tab: {}}); p.dir("chirurgie"); p.time.now += 400000; p.ev.visibilitychange(); out.busy = p.reloads.length;
const K = {"dp-clinic": "BBBBBB", "dp-cereri": JSON.stringify([{id: "x", c: "CCCCCC", st: "open"}, {id: "y", c: "DDDDDD", st: "unsure"}])};
const keep = (p) => ["pastr", "pastreaza", "pastrata"].map((x) => !p.id(x).hidden), codes = (m) => JSON.parse(m["dp-clinici"] || "null");
p = open(D.clinic, {local: K, tab: {}}); out.plain = p.beacons; out.idle = [keep(p), codes(K)];
p.id("pastreaza").fire("click"); out.pressed2 = [keep(p), codes(K), "dp-clinic" in K, focused];
out.kept2 = keep(open(D.clinic, {local: K, tab: {}})); K["dp-clinici"] = "[]"; p.ev.pageshow({}); out.dropped = keep(p);
out.noStore = keep(open(D.clinic, {local: {}, tab: {}, closed: true})); out.scanKeep = keep(open(D.scan, {local: {}, tab: {}}));
const G = {}, N = {}; open(D.scan, {local: G, tab: N}); G["dp-clinici"] = "[]"; out.backToScan = [keep(open(D.scan, {local: G, tab: N})), codes(G)];
p = open(D.list, {local: S, tab: {}}); out.mine = p.root.all(".mine").map((e) => !e.hidden);
p = open(D.scan, {local: {}, tab: {}, closed: true, app: true}); out.closed = {l: p.early, sent: p.beacons.length, sw: p.sw};
const ask = () => { const e = {held: 0, shown: 0, preventDefault() { e.held++; }, prompt() { e.shown++; }}; return e; };
const box = (p) => !p.root.querySelector("[data-pune]").hidden, note = (o) => !open(D.sent, {local: {}, tab: {}, ...o}).root.querySelector("[data-iphone]").hidden;
p = open(D.sent, {local: {}, tab: {}}); out.pune = [box(p)]; let e = ask(); p.ev.beforeinstallprompt(e); out.pune.push(box(p), e.held);
p.root.querySelector("[data-pune]").querySelector("button").fire("click"); out.pune.push(e.shown, box(p));
e = ask(); p.ev.beforeinstallprompt(e); out.pune.push(box(p)); p.ev.appinstalled({}); out.pune.push(box(p), e.shown);
e = ask(); out.early2 = [box(open(D.sent, {local: {}, tab: {}, early: e})), e.held];
out.quiet = [{app: true}, {ua: "Mozilla/5.0 (Windows NT 10.0)"}].map((o) => { e = ask(); return [box(open(D.sent, {local: {}, tab: {}, early: e, ...o})), e.held]; });
out.iphone = [note({standalone: false}), note({standalone: true}), note({})];
console.log(JSON.stringify(out));
"""


def suite_script(res: Result) -> None:
    now = _at("2026-12-24T10:00")
    base = {**{k: FORM.get(k, "") for k in catalog.FIELDS}, "hours": HOURS, "langs": [], "dirs": ["terapie"], "addr_ru": "",
            "city": "Chișinău", "edited_at": "2026-12-02T10:00:00Z"}
    cards = [{**base, "code": "BBBBBB", "name": "Șarm Dental", "city": "Bălți"},
             {**base, "code": "CCCCCC", "name": "Studio Exemplu", "dirs": ["chirurgie"], "addr_ro": "str. Probă 3"},
             {**base, "code": "AAAAAA", "name": "Zâmbet Dent", "addr_ru": "бул. Модел, 12"}]
    trees = {"list": catalog_page.listing(cards, now), "scan": catalog_page.clinic(cards[2], now, True),
             "clinic": catalog_page.clinic(cards[2], now, False),
             "sent": f"<html><head><title>x</title></head><body>{catalog_page.install('x')}<p data-iphone hidden></p></body></html>"}
    out = _node(res, _DOM, {"pacient.js": catalog_page.asset(catalog_page.JS_PATH).decode(),
                            "in.json": json.dumps({k: _Tree(v).root for k, v in trees.items()})})
    if out is None:
        return
    order = " · în ordine alfabetică"
    show = lambda names, cnt=None, nocity=None, nomatch=False: {"names": names, "cnt": cnt, "nocity": nocity, "nomatch": nomatch}  # noqa: E731
    two, z, st = ["Studio Exemplu", "Zâmbet Dent"], ["Zâmbet Dent"], ["Studio Exemplu"]
    res.check("каталог открывается на Кишинёве", out["first"], show(two, "2 clinici" + order))
    res.check("поиск: без регистра и диакритики, по имени и адресу на обоих языках",
              [out[k] for k in ("typed", "fold", "ruAddr")], [show(st, "o clinică" + order), show(z, "o clinică" + order), show(z, "o clinică" + order)])
    res.check("ничего не нашлось — словами", out["miss"], show([], nomatch=True))
    res.check("направление отбирает, нажато одно", (out["dir"], out["pressed"]), (show(st, "o clinică" + order), ["chirurgie"]))
    res.check("другой город — его клиники; город без клиник — словами с его именем", (out["balti"], out["soroca"]),
              (show(["Șarm Dental"], "o clinică" + order), show([], nocity="În Soroca nu sunt încă clinici partenere. Alegeți alt oraș.")))
    res.check("RU: язык, заголовок, подсказка поиска и слова скрипта; ссылка не уводит", (out["stopped"], out["ru"]),
              (True, {"l": "ru", "lang": "ru", "title": "Найти клинику", "hint": "Название или улица",
                      "list": show([], nocity="В городе Soroca пока нет клиник-партнёров. Выберите другой город.")}))
    res.check("город и язык остаются в телефоне", (out["kept"], out["again"]),
              ({"dp-city": "Soroca", "dp-lang": "ru"}, {"early": "ru", "city": "Soroca"}))
    res.check("незнакомый город из памяти — первый; #ru открывает по-русски", (out["badCity"], out["hash"]), ("Chișinău", "ru"))
    res.check("скан уходит один раз за вкладку и без ?s=qr не уходит", (out["scan"], out["rescan"], out["plain"]),
              (["/app/api/scan?c=AAAAAA"], [], []))
    res.check("скан: клиника в телефоне, в каталоге — «Clinica dvs.», на странице — ссылка на «Clinica mea»",
              (out["mem"], out["mine"], out["scanKeep"]),
              ({"dp-lang": "ro", "dp-clinici": '[{"c":"AAAAAA","n":"Zâmbet Dent"}]'}, [False, False, True], [True, False, True]))
    z = {"c": "AAAAAA", "n": "Zâmbet Dent"}
    res.check("просто открытая из каталога в телефон не попадает: есть кнопка", out["idle"], [[True, True, False], None])
    res.check("кнопка: клиника первой, прежняя отсканированная и клиника заявки — за ней, не дошедшая — нет", out["pressed2"],
              [[True, False, True], [z, {"c": "BBBBBB", "n": ""}, {"c": "CCCCCC", "n": ""}], False, "pastrata"])
    res.check("клинику убрали и «назад» на страницу после скана — она не вернулась", out["backToScan"], [[True, True, False], []])
    res.check("вернулись на страницу: сохранена — ссылка, убрана — снова кнопка", (out["kept2"], out["dropped"]),
              ([True, False, True], [True, True, False]))
    res.check("телефон не запоминает — кнопка не обещает", out["noStore"][0], False)
    res.check("вернулись через пять минут — свежие часы; раньше, без связи и с отбором — страница на месте",
              [out[k] for k in ("soon", "late", "down", "busy")], [0, 1, 0, 0])
    res.check("память телефона закрыта — страница работает; sw.js — только в окне приложения", (out["closed"], out["sw"]),
              ({"l": "ro", "sent": 1, "sw": ["/sw.js"]}, []))


    res.check("установка: карточка появляется с готовностью браузера, окно — раз на событие, после установки её нет", out["pune"],
              [False, True, 1, 1, False, True, False, 0])
    res.check("установка: событие раньше разметки не теряется", out["early2"], [True, 1])
    res.check("установка: в самом значке и на компьютере — ни карточки, ни вмешательства", out["quiet"], [[False, 0], [False, 0]])
    res.check("iPhone: строка «состояние здесь» — только во вкладке браузера", out["iphone"], [True, False, False])


def suite_caddy(res: Result) -> None:
    text = (CLOUD / "deploy" / "Caddyfile").read_text(encoding="utf-8").replace("\r\n", "\n")
    short = text[text.index("\nv.dentpilot.md {"):]
    rx = re.search(r"@card path_regexp card (\S+)", short)
    res.ok("наклейка: свой блок у v.dentpilot.md, переход 302 на страницу клиники с ?s=qr",
           rx is not None and "handle @card {\n\t\tredir https://cloud.dentpilot.md/c/{re.card.1}?s=qr 302\n\t}" in short
           and short.index("handle @card") < short.index("respond 404"))
    if rx:
        res.check("наклейка: ровно шесть знаков кода",
                  [bool(re.search(rx.group(1), p)) for p in ("/c/K7Q2MX", "/c/k7q2mx", "/c/K7Q2M", "/c/K7Q2MXX", "/x/c/K7Q2MX", "/c/K7Q2M/")],
                  [True, True, False, False, False, False])


SUITES = [
    ("Пациент: часы клиники и слова о них", suite_hours),
    ("Пациент: перерыв дня", suite_lunch),
    ("Пациент: телефон, инициалы, счёт, два языка", suite_words),
    ("Пациент: экран /app, каталог, страница клиники, /v1/catalog, «недоступна»", suite_pages),
    ("Пациент: пустой каталог", suite_empty),
    ("Пациент: написанное клиникой — только текст", suite_evil),
    ("Пациент: код клиники мимо журнала доступа", suite_log),
    ("Пациент: счёт сканов", suite_scan),
    ("Пациент: общий вход /app и манифест", suite_entry),
    ("Пациент: двери у вошедшего в кабинет", suite_doors),
    ("Пациент: раздел выключен — прежние ответы байт в байт", suite_off),
    ("Пациент: sw.js с общим входом, исполнением", suite_sw),
    ("Пациент: скрипт страницы, исполнением", suite_script),
    ("Пациент: переход с наклейки в Caddy", suite_caddy),
]
