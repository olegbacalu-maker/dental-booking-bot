"""Список пациентов (`GET /api/patients`): отбор, порядок и страница считаются в базе; выдача записана буквально."""
import io
import json
import re
import sqlite3
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from datetime import date

from harness import Client, Result, Server, add_appt, appt_id, new_patient, pid_by_phone
from test_admin import _d
from test_settings_api import NO_KEY, _j


def _seed(c: Client) -> dict[str, int]:
    """Картотека с каждой веткой статуса, долгом и авансом, врачом из фиши и
    врачом с последнего визита, вторым номером в заметке, датой рождения,
    диакритикой и добором до второй страницы. id идут по порядку заведения."""

    def add(name: str, phone: str, day: int, time: str, doc: str) -> int:
        c.post_json("/api/schedule/appointments", {"date": _d(day), "time": time,
                                                  "doctor": doc, "service": "consult",
                                                  "name": name, "phone": phone})
        return pid_by_phone(c, phone)

    def charge(pid: int, price: int) -> None:
        r = c.post_json(f"/api/patients/{pid}/plan", {"procedure": "Plombă", "tooth": "11",
                                                     "price": str(price)})
        iid = _j(r)["data"]["plan"]["items"][0]["id"]
        c.post_json(f"/api/patients/{pid}/plan/{iid}/status", {"to": "in_lucru"})
        c.post_json(f"/api/patients/{pid}/plan/{iid}/status", {"to": "finalizat"})

    p = {}
    p["balan"] = add("Elena Bălan", "068111222", -400, "10:00", "d2")      # 1: год без визита
    p["ganea"] = add("Dumitru Ganea", "069222444", -5, "11:00", "d3")      # 2: аллергия
    p["ionescu"] = add("Maria Ionescu", "069987654", -10, "12:00", "d2")   # 3: план
    p["ciobanu"] = add("Svetlana Ciobanu", "078333555", -12, "13:00", "d4")  # 4: архив
    p["marin"] = add("Radu Marin", "079444666", 2, "14:00", "d2")          # 5: только будущий визит, долг
    p["popescu"] = add("Avans Popescu", "022220022", -3, "15:00", "d2")    # 6: аванс, активен
    c.post_json(f"/api/patients/{p['balan']}/profile", {"name": "Elena Bălan",
                                                       "phone": "068111222",
                                                       "email": "elena@example.com"})
    c.post_json(f"/api/patients/{p['ganea']}/profile", {"name": "Dumitru Ganea",
                                                       "phone": "069222444", "file_no": "D-77"})
    c.post_json(f"/api/patients/{p['ganea']}/alerts", {"kind": "allergy", "text": "Penicilină"})
    c.post_json(f"/api/patients/{p['ionescu']}/plan", {"procedure": "Coroană", "price": "1200"})
    c.post_json(f"/api/patients/{p['ciobanu']}/archive", {"on": True})
    c.post_json(f"/api/patients/{p['marin']}/profile", {"name": "Radu Marin",
                                                       "phone": "079444666",
                                                       "notes": "soția: 069 555 444"})
    charge(p["marin"], 1200)
    charge(p["popescu"], 500)
    c.post_json(f"/api/patients/{p['popescu']}/payments", {"amount": "800", "method": "card"})
    # 7: без телефона, с датой рождения и медиком курантом из фиши
    p["turcanu"] = new_patient(c, "Ion Țurcanu", birth_date="2003-01-01",
                               primary_doctor="Dr. Activ Trei")
    for i in range(8):                                                      # 8..15
        c.post_json("/api/patients", {"name": f"Pacient Masiv {i}", "phone": f"0611000{i:02d}"})
    return p


# Выдача на засеве `_seed` по отборам (запрос как в адресе): (люди по порядку, счёт всего, страница);
# имена — ключи `_seed`, «mass» — восемь «Pacient Masiv» по порядку заведения.
_DEFAULT = ["popescu", "ganea", "ionescu", "balan", "marin", "turcanu", "mass"]
QUERIES = {
    "": (_DEFAULT, 14, 1),
    "sort=name": (["popescu", "ganea", "balan", "turcanu", "ionescu", "mass", "marin"], 14, 1),
    # «новые первыми» — по created_at, а он у засева совпадает до секунды
    # кусками: ничьи решает id, и порядок зависит от того, на какую секунду
    # пришёлся засев. Ожидание считается из базы (см. suite_list)
    "sort=new": (None, 14, 1),
    "sort=debt": (["marin", "balan", "ganea", "ionescu", "turcanu", "mass", "popescu"], 14, 1),
    "sort=zzz": (_DEFAULT, 14, 1),
    "q=balan": (["balan"], 1, 1), "q=elena@example": (["balan"], 1, 1),
    "q=444+666": (["marin"], 1, 1), "q=069555444": (["marin"], 1, 1),
    "q=d-77": (["ganea"], 1, 1),
    "q=01.01.2003": (["turcanu"], 1, 1), "q=1.1.2003": (["turcanu"], 1, 1),
    "q=02.01.2003": ([], 0, 1), "q=x": ([], 0, 1),
    "q=Pacient+Masiv": (["mass"], 8, 1),
    "q=Svetlana": (["ciobanu"], 1, 1), "q=svetlana&st=arhivat": (["ciobanu"], 1, 1),
    "st=atentie": (["ganea"], 1, 1), "st=tratament": (["ionescu"], 1, 1),
    "st=arhivat": (["ciobanu"], 1, 1),
    "st=activ": (["popescu", "ganea", "ionescu"], 3, 1),
    "st=inactiv": (["balan"], 1, 1),
    "st=fara_vizite": (["marin", "turcanu", "mass"], 10, 1),
    "med=-": (["mass"], 8, 1),
    "med=Dr.+Activ+Trei": (["ganea", "turcanu"], 2, 1),
    "med=Dr.+Activ+Doi&sort=name": (["popescu", "balan", "ionescu", "marin"], 4, 1),
    "ch=manual": (_DEFAULT, 14, 1), "ch=tg": ([], 0, 1), "ch=web": ([], 0, 1),
    "dat=da": (["marin"], 1, 1), "dat=avans": (["popescu"], 1, 1),
    "per=10": (["popescu", "ganea", "ionescu", "balan", "marin", "turcanu", "mass[:4]"], 14, 1),
    "per=10&page=2": (["mass[4:]"], 14, 2), "per=10&page=99": (["mass[4:]"], 14, 2),
    "per=7": (_DEFAULT, 14, 1),
    "per=50&sort=debt": (["marin", "balan", "ganea", "ionescu", "turcanu", "mass", "popescu"], 14, 1),
    "q=Pacient&st=fara_vizite&sort=name": (["mass"], 8, 1), "q=Pacient&st=inactiv": ([], 0, 1),
    "st=fara_vizite&dat=da": (["marin"], 1, 1),
    "med=-&per=10&page=2": (["mass"], 8, 1),
}
# статус строки выводится из данных (`_pl_status`): архив, предупреждение, план,
# давность визита; у «Pacient Masiv» визитов нет, у Marin он только впереди
STATUSES = {"balan": "inactiv", "ganea": "atentie", "ionescu": "tratament", "ciobanu": "arhivat",
            "marin": "fara_vizite", "popescu": "activ", "turcanu": "fara_vizite", "mass": "fara_vizite"}


def _expand(p: dict, names: list) -> list[int]:
    """Имена таблицы → id засева; «mass» — восемь подряд, со срезом страницы."""
    mass = list(range(p["turcanu"] + 1, p["turcanu"] + 9))
    part = {"mass": mass, "mass[:4]": mass[:4], "mass[4:]": mass[4:]}
    out: list[int] = []
    for n in names:
        out += part[n] if n in part else [p[n]]
    return out


def suite_list(res: Result) -> None:
    """Выдача списка для каждого отбора и порядка — люди, порядок, статусы,
    счёт и страница — на засеве с каждой веткой; карточки и фильтры над
    списком; предпросмотр."""
    with Server() as s:
        c = Client(s.url).login()
        p = _seed(c)
        who = {v: k for k, v in p.items()}
        con = sqlite3.connect(str(s.dir / "dental.db"))
        try:
            created = dict(con.execute("SELECT id, created_at FROM patients"))
        finally:
            con.close()
        live = _expand(p, _DEFAULT)
        for qs, (names, total, page) in QUERIES.items():
            d = _j(c.get("/api/patients" + (f"?{qs}" if qs else "")))["data"]
            # created_at — ISO одного вида: строкой сравнивается как временем;
            # свежие первыми, при равенстве — по id
            want = (_expand(p, names) if names is not None
                    else sorted(live, key=lambda i: (created[i], -i), reverse=True))
            res.check(f"[{qs or 'без фильтров'}] те люди в том порядке, счёт и страница",
                      ([r["id"] for r in d["rows"]], d["total"], d["page"]), (want, total, page))
            res.check(f"[{qs or 'без фильтров'}] статусы выведены из данных",
                      {r["id"]: r["status"] for r in d["rows"]},
                      {i: STATUSES[who.get(i, "mass")] for i in want})
        res.check("архивный скрыт и посчитан, пока его не спросили",
                  [_j(c.get("/api/patients" + q))["data"]["hidden_arh"]
                   for q in ("", "?q=Svet", "?st=arhivat")], [1, 0, 0])

        sm = _j(c.get("/api/patients/summary"))["data"]
        res.check("врачи в фильтре: каталог плюс те, кто есть в строках",
                  sm["doctors"], ["Dr. Activ Doi", "Dr. Activ Patru", "Dr. Activ Trei", "Dr. Arhivat Unu"])
        res.check("каналы в фильтре: только «Recepție», пока других пациентов нет",
                  [(x["id"], x["label"]) for x in sm["channels"]], [("manual", "Recepție")])
        res.check("статусы — порядок словаря и слова",
                  [(x["id"], x["label"]) for x in sm["statuses"]],
                  [("arhivat", "Arhivat"), ("atentie", "Necesită atenție"),
                   ("tratament", "În tratament"), ("fara_vizite", "Fără vizite"), ("inactiv", "Inactiv"),
                   ("activ", "Activ")])
        marin = next(r for r in _j(c.get("/api/patients?q=Marin"))["data"]["rows"])
        res.ok("записан, но ещё не был: «Fără vizite», а дата записи — в строке",
               (marin["status"], marin["last"]) == ("fara_vizite", "") and marin["next"] != "", str(marin))
        res.ok("предпросмотр: тот же статус, что у строки",
               re.search(r"<span class='pl-badge off'>Fără vizite</span>",
                         _j(c.get(f"/api/patients/{p['marin']}/peek"))["data"]["html"]) is not None)
        data = _j(c.get(f"/api/patients/{p['ionescu']}/peek"))["data"]
        peek = data["html"]
        res.ok("предпросмотр — сводка фиши словами сервера: имя, статус, план",
               "Maria Ionescu" in peek and "În tratament" in peek and "Plan de tratament" in peek,
               peek[:200])
        # «Editează» открывает форму данных, а не ту же фишу, что «Profil complet»
        pid = p["ionescu"]
        res.check("предпросмотр: «Editează» — в данные с раскрытой формой, «Profil complet» — в фишу",
                  re.findall(r"href='([^']*)'[^>]*>[^<]*(?:<svg.*?</svg>)?\s*(Editează|Profil complet)",
                             peek, re.S),
                  [(f"/admin/patient/{pid}?tab=date&amp;edit=1", "Editează"),
                   (f"/admin/patient/{pid}", "Profil complet")])
        res.check("предпросмотр: кнопка записи одна и раньше прочих",
                  re.findall(r"(data-book|Editează|Profil complet)", peek),
                  ["data-book", "Editează", "Profil complet"])
        row = next(r for r in _j(c.get("/api/patients?q=Ionescu"))["data"]["rows"] if r["id"] == pid)
        res.check("предпросмотр: пациент для окна записи — те же поля, что у строки списка",
                  data["person"], {k: row[k] for k in ("id", "name", "phone", "year", "file_no", "last")})
        res.check("предпросмотр: год рождения и пустой телефон",
                  {k: _j(c.get(f"/api/patients/{p['turcanu']}/peek"))["data"]["person"][k]
                   for k in ("phone", "year", "last")}, {"phone": "", "year": "2003", "last": ""})
        arh = _j(c.get(f"/api/patients/{p['ciobanu']}/peek"))["data"]
        res.ok("предпросмотр: у архивной фиши нет ни пациента, ни кнопки записи",
               arh["person"] is None and "data-book" not in arh["html"] and "Editează" in arh["html"], str(arh["person"]))
        c.post_json(f"/api/patients/{p['turcanu']}/alerts", {"kind": "allergy", "text": "Latex"})
        never = {r["id"]: r["status"] for r in _j(c.get("/api/patients?st=fara_vizite"))["data"]["rows"]}
        res.check("ни разу не был и с аллергией: бейдж «atenție», а под фильтром «Fără vizite» — есть",
                  (never.get(p["turcanu"]), never.get(p["marin"])), ("atentie", "fara_vizite"))


# Кто что прожил: [(день, статус)], дальше — чего ждём: статус строки, день последнего визита, сколько визитов
VISITS = {
    "neprezentat": ([(-3, "noshow")], "fara_vizite", None, 0),
    "anulat": ([(-3, "cancelled")], "fara_vizite", None, 0),
    "viitor": ([(3, "confirmed")], "fara_vizite", None, 0),
    "demult": ([(-400, "done"), (-4, "noshow")], "inactiv", -400, 1),
    "nemarcat": ([(-5, "confirmed")], "activ", -5, 1),
    "asteapta": ([(-6, "waiting")], "activ", -6, 1),
    "cabinet": ([(-7, "arrived")], "activ", -7, 1),
    "amestec": ([(-30, "done"), (-9, "confirmed"), (-2, "noshow"), (-1, "cancelled"), (4, "confirmed")],
                "activ", -9, 2),
}


def _xl_rows(blob: bytes) -> list[dict]:
    """Строки книги словарями «колонка → текст ячейки»."""
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    tree = ET.fromstring(zipfile.ZipFile(io.BytesIO(blob)).read("xl/worksheets/sheet1.xml"))
    rows = [{re.sub(r"\d", "", c.get("r")): "".join(c.itertext()) for c in r.iter(ns + "c")}
            for r in tree.iter(ns + "row")]
    return [{name: r.get(col, "") for col, name in rows[0].items()} for r in rows[1:]]


def suite_visits(res: Result) -> None:
    """Визит — начался и не отменён, не неявка: список, карточка, книга, фиша и окно записи говорят одно."""
    with Server() as s:
        c = Client(s.url).login()
        pid = {}
        for i, (name, (visits, *_)) in enumerate(VISITS.items()):
            phone = f"0697700{i:02d}"
            for day, status in visits:
                add_appt(c, _d(day), f"{9 + i}:00", name, phone)
                if status != "confirmed":
                    aid = appt_id(c, _d(day), name)
                    c.post_json(f"/api/schedule/appointments/{aid}/status?screen=panel", {"to": status})
            pid[name] = pid_by_phone(c, phone)
        con = sqlite3.connect(str(s.dir / "dental.db"))
        try:
            got = con.execute("SELECT patient_id, status FROM appointments ORDER BY id").fetchall()
        finally:
            con.close()
        if not res.check("якорь: статусы записей легли в базу", sorted(got),
                         sorted((pid[n], st) for n, (v, *_) in VISITS.items() for _, st in v)):
            return

        def rows(qs: str = "") -> list[dict]:
            return _j(c.get("/api/patients" + qs))["data"]["rows"]

        line = {r["id"]: r for r in rows()}
        book = {r["Nume"]: r for r in _xl_rows(c.get("/admin/patients.xlsx").raw)}
        word = {"fara_vizite": "Fără vizite", "inactiv": "Inactiv", "activ": "Activ"}
        for name, (_, status, day, n) in VISITS.items():
            r, x = line[pid[name]], book[name]
            when = date.fromisoformat(_d(day)) if day is not None else None
            dmy = when.strftime("%d.%m.%Y") if when else ""
            data = _j(c.get(f"/api/patients/{pid[name]}/peek"))["data"]
            html = data["html"]
            res.check(f"{name}: строка — статус, последний визит, счёт",
                      (r["status"], r["last"], r["n_visits"]), (status, dmy, n))
            res.check(f"{name}: карточка — то же",
                      (re.search(r"pl-badge \w+'>([^<]+)<", html).group(1),
                       (re.search(r"Ultima vizită<span>([^<]+)<", html) or ["", ""])[1],
                       int(re.search(r"pp-foot'>(\d+) ", html).group(1)), data["person"]["last"]),
                      (word[status], dmy, n, dmy))
            res.check(f"{name}: книга — то же",
                      (x["Status"], x["Ultima vizită"], x["Vizite"]),
                      (word[status], str((when - date(1899, 12, 30)).days) if when else "", str(n)))
            res.check(f"{name}: врача называют все трое — и по неявке, и по будущей записи",
                      (r["doctor"], x["Medic"], r["doctor"] in html),
                      ("",) * 2 + (True,) if name == "anulat" else ("Dr. Activ Doi",) * 2 + (True,))
            f = _j(c.get(f"/api/patients/{pid[name]}"))["data"]
            res.check(f"{name}: фиша — последний визит, давность, счёт",
                      ((f["hero"]["last"] or {}).get("date", ""), f["hero"]["days_ago"], f["kpi"]["visits"]),
                      (dmy, None if day is None else -day, n))
            had = [st for _, st in VISITS[name][0]]
            res.check(f"{name}: история фиши — все записи, и неявка, и отменённая",
                      (sorted(v["status"] for v in f["visits"]["history"]), f["visits"]["n_total"],
                       len(f["visits"]["live"]), f["kpi"]["canc"]),
                      (sorted(had), len(had), len(had) - had.count("cancelled"), had.count("cancelled")))
            recent = _j(c.post_json("/api/schedule/pick/recent", {"here": pid[name]}))["data"]["rows"][0]
            match = _j(c.post_json("/api/schedule/pick/match", {"phone": r["phone"], "name": name}))["data"]
            res.check(f"{name}: окно записи — «Recenți» и совпадения по телефону и имени",
                      [(x["id"], x["last"]) for x in (recent, match["phone"], *match["name"])],
                      [(pid[name], dmy)] * 3)
        for st in word:
            res.check(f"фильтр {st}: ровно те, у кого такой бейдж",
                      {r["id"] for r in rows(f"?st={st}")}, {pid[n] for n, v in VISITS.items() if v[1] == st})
        order = sorted(VISITS, key=lambda n: (VISITS[n][2] is None, -(VISITS[n][2] or 0), pid[n]))
        res.check("порядок «Ultima vizită»: по настоящему визиту, не бывшие — в конце",
                  [r["id"] for r in rows("?sort=last")], [pid[n] for n in order])
        res.check("будущая запись видна и у того, кто ещё не был",
                  [bool(line[pid[n]]["next"]) for n in ("viitor", "amestec", "neprezentat")], [True, True, False])
        html = _j(c.get(f"/api/patients/{pid['viitor']}/peek"))["data"]["html"]
        res.ok("карточка: будущая запись — блоком «Următoarea vizită»", "Următoarea vizită" in html, html[:200])

        # столько визитов окнами записи не засеять: дописываются в базу уже закрытыми
        con, said, have = sqlite3.connect(str(s.dir / "dental.db")), {}, 0
        try:
            for n in (0, 1, 2, 19, 20, 21, 101, 120):
                con.executemany("INSERT INTO appointments (patient_id, service, doctor, starts_at, status, source, created_at)"
                                " VALUES (?, 'Consultație', 'Dr. Activ Doi', ?, 'done', 'manual', '2020-01-01')",
                                [(pid["anulat"], f"2020-01-01T08:{k // 60:02d}:{k % 60:02d}+00:00") for k in range(have, n)])
                con.commit()
                have = n
                html = _j(c.get(f"/api/patients/{pid['anulat']}/peek"))["data"]["html"]
                said[n] = re.search(r"pp-foot'>([^<]+)<", html).group(1)
        finally:
            con.close()
        res.check("карточка: число визитов по-румынски", said, {
            0: "0 vizite în total", 1: "1 vizită în total", 2: "2 vizite în total", 19: "19 vizite în total",
            20: "20 de vizite în total", 21: "21 de vizite în total", 101: "101 vizite în total",
            120: "120 de vizite în total"})


# Поиск стойки: номер в любом виде, имя в любом порядке
# слов, IDNP с начала. Запрос → кого находит (ключи засева `suite_search_forms`).
SEARCH_FORMS = {
    "079111222": ["ion"], "79111222": ["ion"], "+37379111222": ["ion"],
    "00373 79 111": ["ion"], "37379111": ["ion"], "+373 79": ["ion"],
    "+373 69 123 456": ["ana"], "069 12": ["ana"], "37369123456": ["ana"],
    "068900112": ["andrei"],
    "popescu ion": ["ion"], "ION  POPESCU": ["ion"], "TURCANU ana": ["ana"],
    "maria țurcanu": ["ana"], "ion vasile": [], "popescu": ["ion", "vasile"],
    "200301": ["ion"], "2003012345678": ["ion"], "20030": [], "345678": [],
}


def suite_search_forms(res: Result) -> None:
    """Поиск списка находит фишу так, как её диктуют у стойки: номер с +373,
    00373, с нулём и без, кусками; имя и фамилию в любом порядке; IDNP."""
    with Server() as s:
        c = Client(s.url).login()
        p = {"ion": new_patient(c, "Ion Popescu", "+373 79 111 222"),
             "ana": new_patient(c, "Ana-Maria Țurcanu", "069123456"),
             "andrei": new_patient(c, "Andrei Ionescu", "0037368900112"),
             "vasile": new_patient(c, "Vasile Popescu", "060777888")}
        r = c.post_json(f"/api/patients/{p['ion']}/profile", {"name": "Ion Popescu", "phone": "+373 79 111 222",
                                                            "idnp": "2003012345678"})
        res.check("засев: IDNP записан", r.msg, "ok_card")
        who = {v: k for k, v in p.items()}
        for q, want in SEARCH_FORMS.items():
            d = _j(c.get("/api/patients?q=" + urllib.parse.quote(q)))["data"]
            res.check(f"поиск «{q}» находит {want or 'никого'}",
                      sorted(who.get(x["id"], "?") for x in d["rows"]), sorted(want))


def suite_api(res: Result) -> None:
    """Форма ответа, откаты чужих параметров, охрана, новая фиша."""
    with Server() as s:
        anon = Client(s.url)
        for path in ("/api/patients", "/api/patients/summary", "/api/patients/1/peek"):
            res.check(f"без входа {path} — 401", anon.get(path).status, 401)
        res.check("без входа фиша не заводится — 401",
                  anon.post_json("/api/patients", {"name": "X"}).status, 401)

        c = Client(s.url).login()
        p = _seed(c)
        d = _j(c.get("/api/patients?per=10"))["data"]
        res.check("страница: счёт, страницы, размер", (d["total"], d["pages"], d["per"], d["page"]),
                  (14, 2, 10, 1))
        res.check("строк на странице — per", len(d["rows"]), 10)
        by = {r["id"]: r for r in d["rows"]}
        pop = by[p["popescu"]]
        res.check("строка: поля для стойки", sorted(pop),
                  sorted(["id", "name", "initials", "phone", "email", "channel", "birth", "age",
                          "doctor", "doctor_own", "last", "next", "n_visits", "debt", "status",
                          "archived", "year", "file_no"]))
        res.ok("даты уже в виде dd.mm.yyyy", re.fullmatch(r"\d\d\.\d\d\.\d{4}", pop["last"]),
               f"{pop['last']!r}")
        res.check("аванс — отрицательный долг", pop["debt"], -300)
        res.check("врач с последнего визита — не «свой»",
                  (pop["doctor"], pop["doctor_own"]), ("Dr. Activ Doi", False))
        mar = by[p["marin"]]
        res.ok("ближайший визит — dd.mm HH:MM", re.fullmatch(r"\d\d\.\d\d \d\d:\d\d", mar["next"]),
               f"{mar['next']!r}")
        res.check("долг, без прошлого визита", (mar["debt"], mar["last"], mar["n_visits"]),
                  (1200, "", 0))
        tur = by[p["turcanu"]]
        res.check("медик курант из фиши — «свой», дата рождения и возраст",
                  (tur["doctor"], tur["doctor_own"], tur["birth"], tur["phone"], tur["channel"]),
                  ("Dr. Activ Trei", True, "01.01.2003", "", "manual"))
        res.ok("возраст посчитан", isinstance(tur["age"], int) and tur["age"] >= 23, f"{tur['age']}")
        res.check("инициалы с сервера", by[p["balan"]]["initials"], "EB")

        res.check("page за пределом — последняя",
                  _j(c.get("/api/patients?per=10&page=99"))["data"]["page"], 2)
        res.check("page=0 — первая", _j(c.get("/api/patients?page=0"))["data"]["page"], 1)
        res.check("чужой per — 20", _j(c.get("/api/patients?per=7"))["data"]["per"], 20)
        res.check("чужой sort — last", _j(c.get("/api/patients?sort=zzz"))["data"]["sort"], "last")
        res.check("чужой статус — все", _j(c.get("/api/patients?st=zzz"))["data"]["total"], 14)
        res.check("архив в счёте только по запросу",
                  (_j(c.get("/api/patients"))["data"]["hidden_arh"],
                   _j(c.get("/api/patients?q=Svet"))["data"]["hidden_arh"],
                   _j(c.get("/api/patients?st=arhivat"))["data"]["hidden_arh"]), (1, 0, 0))
        res.check("длинный запрос режется до 60 знаков — как форма",
                  _j(c.get("/api/patients?q=" + "b" * 70))["data"]["total"], 0)

        sm = _j(c.get("/api/patients/summary"))["data"]
        res.check("карточки: всего живых и новых за месяц",
                  [t["value"] for t in sm["tiles"]][:2], ["14", "15"])
        res.check("карточка записей ведёт в статистику", sm["tiles"][2]["href"], "/admin/stats")
        res.check("варианты «на страницу»", sm["per"], [10, 20, 50])
        res.check("врачи диалога — каталог клиники", sm["clinic_doctors"],
                  ["Dr. Arhivat Unu", "Dr. Activ Doi", "Dr. Activ Trei", "Dr. Activ Patru"])

        r = c.get(f"/api/patients/{p['ganea']}/peek")
        res.ok("предпросмотр: кусок с аллергией", r.status == 200
               and "Penicilină" in _j(r)["data"]["html"], f"{r.status}")
        res.check("предпросмотр несуществующего — 404", c.get("/api/patients/9999/peek").status, 404)

        r = c.post_json("/api/patients", {"name": "Grigore Nou", "phone": "060 777 888",
                                          "birth_date": "1978-02-02", "email": "gn@example.com",
                                          "primary_doctor": "Dr. Activ Doi"})
        d = _j(r)
        res.check("новая фиша: код и адрес фиши", (r.status, d["code"]), (200, "new_pat"))
        new_id = d["data"]["id"]
        res.check("адрес ведёт в фишу с плашкой", d["data"]["url"], f"/admin/patient/{new_id}?msg=new_pat")
        res.check("новый пациент виден в списке",
                  [x["name"] for x in _j(c.get("/api/patients?q=060777888"))["data"]["rows"]],
                  ["Grigore Nou"])
        prof = _j(c.get(f"/api/patients/{new_id}"))["data"]["profile"]
        res.check("дата рождения и врач сохранены", (prof["birth"], prof["primary_doctor"]),
                  ("02.02.1978", "Dr. Activ Doi"))
        r = c.post_json("/api/patients", {"name": "Alt Nume", "phone": "060777888"})
        d = _j(r)
        res.check("тот же телефон — та же фиша, не двойник",
                  (r.status, d["code"], d["data"]["id"], d["tone"]), (200, "dup_pat", new_id, "warn"))
        res.check("имя существующего не перезаписано",
                  _j(c.get(f"/api/patients/{new_id}"))["data"]["name"], "Grigore Nou")
        r = c.post_json("/api/patients", {"name": "  "})
        res.check("без имени — 422 с полем", (r.status, _j(r)["code"], _j(r).get("field")),
                  (422, "bad_pat", "name"))
        res.check("имя не строкой — 422", c.post_json("/api/patients", {"name": ["x"]}).status, 422)
        res.check("не JSON — 422", c.post("/api/patients", name="X").status, 422)
        res.check("чужой Origin — 403",
                  c.post_json("/api/patients", {"name": "Csrf"},
                              headers={"Origin": "http://evil.example"}).status, 403)
        res.check("без телефона заводится", _j(c.post_json("/api/patients", {"name": "Fara Tel"}))["code"],
                  "new_pat")


def suite_switch(res: Result) -> None:
    """Список — узел React: отбор из адреса, экспорт отдаётся."""
    with Server() as s:
        c = Client(s.url).login()
        res.ok("без флага — тоже React (старого списка нет)",
               '<div id="root" data-screen="patients_search"' in c.get("/admin/search").body,
               "узла нет")

    s = Server()
    with s:
        c = Client(s.url).login()
        new_patient(c, "Flag Test", "060333444")
        page = c.get("/admin/search").body
        # подпись раздела печатает сам экран — сервер отдаёт пустую
        res.ok("узел React в рамке раздела",
               '<div id="root" data-screen="patients_search"' in page
               and "pacienții clinicii" not in page and "/static/js/bundle.js?v=" in page, "узла нет")
        # модель оболочки приезжает ИНЛАЙНОМ тем же узлом
        res.ok("модель оболочки на узле", 'data-shell="' in page, "модели нет")
        # негативный сторож: серверного каркаса на React-маршруте нет
        res.ok("серверного каркаса нет",
               "<aside" not in page and 'class="top"' not in page, "две оболочки разом")
        res.ok("старой таблицы нет", "pl-tbl" not in page and "npdlg" not in page, "две разметки")
        res.ok("не внутри #live", 'id="live"' not in page, "живой кусок")
        page = c.get("/admin/search?q=balan&st=inactiv&per=10&sort=last&page=1").body
        params = json.loads(page.split("data-params=\"", 1)[1].split("\"", 1)[0]
                            .replace("&quot;", '"'))
        res.check("отбор из адреса — параметрами узла, без значений по умолчанию",
                  params, {"q": "balan", "st": "inactiv", "per": "10"})
        res.ok("?msg= на React-странице — плашка сервера",
               "dp_toast" in c.get("/admin/search?msg=new_pat").body, "плашки нет")
        res.ok("экспорт отдаётся", c.get("/admin/patients.xlsx").status == 200, "нет")
        res.check("без входа React-страница закрыта", Client(s.url).get("/admin/search").status, 303)

    s = Server()
    s.extra_env = dict(NO_KEY)
    with s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana", "role": "receptie", "pin": "2222"})
        rec = Client(s.url)
        rec.post("/admin/login", password="2222", next="/admin")
        res.ok("регистратуре список открыт и по PIN",
               'data-screen="patients_search"' in rec.get("/admin/search").body, "закрыт")
        res.check("и API по PIN отвечает", rec.get("/api/patients").status, 200)
