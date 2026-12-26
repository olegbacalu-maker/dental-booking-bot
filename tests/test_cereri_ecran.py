"""«Cereri» на экране: права каждого адреса, пункт меню с числом, отметки, запись из заявки, клиника без раздела."""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import test_sms as ts
from harness import BOT, FIXTURES, PYTHON, TZ, Client, Clock, Result, Server, _rmtree_settled, add_appt, new_patient, shell_model

sys.path.insert(0, str(BOT))
from app.db.conn import _iso  # noqa: E402

AT = datetime(2026, 12, 21, 8, 0, tzinfo=TZ)
AZI, ZI = "2026-12-21", "2026-12-23"
NO_KEY = {"ADMIN_KEY": ""}
DESK, SECOND = "127.0.0.1", "192.168.1.50"
API, ADD = "/api/cereri", "/api/schedule/appointments?screen=new_appt"
IMG = "<img src=x onerror=alert(1)>"
STAFF = ({"uid": "d3", "name": "Dr. Activ Trei", "role": "medic", "doctor_id": "d3", "pin": "2222"},
         {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "4444"})


def _id(n) -> str:
    return str(n).rjust(22, "A")


def _j(r) -> dict:
    return json.loads(r.body)


def put(s: Server, n, nume="Ion Cerere", tel="+37369111222", state="noua", **kw) -> str:
    """Заявка прямо в базе — как её кладёт приём; решений приёма здесь не проверяют."""
    now = kw.pop("now", AT)
    row = {"id": _id(n), "nume": nume, "tel": tel, "tel_key": "0" + tel[-8:], "zi": ZI, "parte": "dimineata", "motiv": "consultatie",
           "a_mai_fost": 0, "src": "app", "state": state, "at": _iso(now), "created_at": _iso(now), **kw}
    con = sqlite3.connect(str(s.dir / "dental.db"), timeout=10)
    try:
        con.execute(f"INSERT INTO cereri({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        con.commit()
    finally:
        con.close()
    return row["id"]


def _sql(s: Server, q: str, *a) -> list:
    con = sqlite3.connect(str(s.dir / "dental.db"), timeout=10)
    try:
        got = con.execute(q, a).fetchall()
        con.commit()
        return got
    finally:
        con.close()


def _seen(s: Server, on: bool = True) -> None:
    """Сервер заявок уже отвечал этой программе — так помнит приём (`app_loop.META_SEEN`)."""
    _sql(s, "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('app_seen', ?)", json.dumps({"visible": True, "on": on}))


def _login(s: Server, pin: str) -> Client:
    c = Client(s.url)
    c.post("/admin/login", password=pin, next="/admin")
    return c


def _nav(c: Client) -> list[tuple]:
    return [(i["key"], i.get("count")) for i in shell_model(c.get("/admin").body)["nav"]["items"]]


def _row(c: Client, id: str, tab: str = "") -> dict:
    return next((r for r in _j(c.get(API + tab))["data"]["rows"] if r["id"] == id), {})


def _visit(id: str, rev: int, **kw) -> dict:
    return {"date": ZI, "time": "09:00", "doctor": "d2", "service": "consult", "name": "Ion Cerere", "phone": "+37369111222",
            "cerere": {"id": id, "rev": rev}, **kw}


def suite_quiet(res: Result) -> None:
    """Сервер заявок не отвечал ни разу: ни пункта, ни поля в опросе, адрес закрыт."""
    with Clock(AT), Server() as s:
        c = Client(s.url).login()
        res.check("пункты меню — прежние", [k for k, _ in _nav(c)],
                  ["dash", "prog", "pat", "lab", "rec", "reg", "stoc", "tarife", "med", "stat", "set"])
        res.check("в ответе колокольчика — только прежние поля", list(_j(c.get("/api/notices"))["data"]), ["items", "unread", "empty", "foot"])
        r = c.get("/admin/cereri")
        res.check("адрес — как закрытый раздел", (r.status, r.msg), (303, "no_access"))
        d = _j(c.get(API))["data"]
        res.check("API молчит и меню не заводит", (d["rows"], d["menu"], d["app"]["known"]), ([], None, False))


def suite_rights(res: Result) -> None:
    """Врач не видит ни пункта, ни адреса, ни одного маршрута; регистратура — всё."""
    with Clock(AT), Server(env=NO_KEY) as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        for body in STAFF:
            boss.post_json("/api/settings/users", body)
        med, ana, out = _login(s, "2222"), _login(s, "4444"), Client(s.url)
        quiet = med.get("/api/notices").body
        a = put(s, 1)
        boss.get(API)
        calls = {"список": lambda c: c.get(API), "отметка": lambda c: c.post_json(f"{API}/{a}/mark", {"rev": 0, "state": "sunat"}),
                 "открыть заново": lambda c: c.post_json(f"{API}/{a}/reopen", {"rev": 0}),
                 "окно записи": lambda c: c.get(f"/api/schedule/cerere/{a}"),
                 "запись": lambda c: c.post_json(ADD, _visit(a, 0, doctor="d3"))}
        for name, go in calls.items():
            r = go(med)
            res.check(f"врач: {name} — 403 без данных", (r.status, "Cerere" in r.body, "69111222" in r.body), (403, False, False))
            res.check(f"без входа: {name} — 401", go(out).status, 401)
        res.check("врач: заявка не тронута, визита нет",
                  (_sql(s, "SELECT state, rev FROM cereri"), _sql(s, "SELECT COUNT(*) FROM appointments")), ([("noua", 0)], [(0,)]))
        res.ok("врач: адрес закрыт", med.get("/admin/cereri").status in (303, 403), str(med.get("/admin/cereri").status))
        res.ok("врач: пункта нет", "cer" not in [k for k, _ in _nav(med)], repr(_nav(med)))
        res.check("врач: ответ колокольчика тот же, что до заявок", med.get("/api/notices").body, quiet)
        keys = _nav(ana)
        res.check("регистратура: пункт после «Programări», с числом новых", keys[1:4], [("prog", None), ("cer", 1), ("pat", None)])
        bell = _j(ana.get("/api/notices"))["data"]["cereri"]
        res.check("опрос несёт тот же пункт", (bell["item"]["key"], bell["item"]["count"]), ("cer", 1))
        page = ana.get("/admin/cereri")
        res.check("открытый раздел: страница есть, окно программы её не хранит",
                  (page.status, 'data-screen="cereri"' in page.body, page.header("Cache-Control")), (200, True, "no-store"))
        frame = shell_model(page.body)["frame"]
        res.check("у заголовка метка, в подписи — что раздел на пробе",
                  (frame["tag"], "în perioada de probă" in frame["sub"]), ("Beta", True))
        res.check("перевод на этот компьютер — только директору",
                  [_j(c.get(API))["data"]["can_take"] for c in (boss, ana)], [True, False])
        res.check("отметка подписана вошедшей", (ana.post_json(f"{API}/{a}/mark", {"rev": 0, "state": "refuzat", "by": "Altul"}).msg,
                                                _sql(s, "SELECT closed_by FROM cereri")), ("ok_recall", [("Ana R",)]))


def suite_marks(res: Result) -> None:
    """Отметки: число и отпечаток меняются на каждой, устаревшая строка — отказ, кривое тело — 422."""
    with Clock(AT), Server() as s:
        c = Client(s.url).login()
        a, _ = put(s, 1), put(s, 9, tel="+37369999888")     # вторая держит раздел, пока первая закрыта
        stamps = [_j(c.get(API))["data"]["menu"]["stamp"]]

        def mark(rev, state, id=a):
            r = c.post_json(f"{API}/{id}/mark", {"rev": rev, "state": state})
            bell = _j(c.get("/api/notices"))["data"].get("cereri")
            stamps.append(bell["stamp"] if bell else None)
            return r.status, r.msg
        res.check("«nu răspunde»", mark(0, "nu_raspunde"), (200, "ok_recall"))
        res.check("второй компьютер с прежней строкой — отказ", mark(0, "refuzat"), (409, "cerere_stale"))
        res.check("строка свежая у обоих", {k: _row(c, a)[k] for k in ("state", "tries", "rev", "open")},
                  {"state": "nu_raspunde", "tries": 1, "rev": 1, "open": True})
        res.check("ещё раз — счёт два", (mark(1, "nu_raspunde"), _row(c, a)["tries"]), ((200, "ok_recall"), 2))
        res.check("стёртой нет", mark(0, "sunat", _id("Z")), (409, "cerere_gone"))
        res.check("запись визитом отметкой не ставится", mark(2, "programat"), (422, "bad"))
        res.check("«Fals» закрывает", (mark(2, "fals"), _row(c, a), _row(c, a, "?tab=inchise")["state_text"]),
                  ((200, "ok_recall"), {}, "falsă"))
        for name, body in {"нет rev": {"state": "sunat"}, "rev true": {"rev": True, "state": "sunat"}, "rev строкой": {"rev": "3", "state": "sunat"},
                           "rev больше целого базы": {"rev": 2 ** 70, "state": "sunat"}}.items():
            res.check(f"{name} — 422", [c.post_json(f"{API}/{a}/{x}", body).status for x in ("mark", "reopen")], [422, 422])
        res.check("открыта заново — с прежним состоянием", (c.post_json(f"{API}/{a}/reopen", {"rev": 3}).msg, _row(c, a)["state"]),
                  ("ok_cerere_open", "nu_raspunde"))
        stamps.append(_j(c.get(API))["data"]["menu"]["stamp"])
        res.check("отпечаток: сдвинулся на каждой перемене, стоит на отказах", len(set(stamps) - {None}), 5)
        two = [_j(c.get("/api/notices"))["data"] for _ in range(2)]
        res.check("без перемен опрос неподвижен", two[0], two[1])
        long = put(s, 2, nume=IMG + "Я" * 51)
        r = _row(c, long)
        res.check("имя едет как есть, 80 знаков", (r["nume"], len(r["nume"])), (IMG + "Я" * 51, 79))
        res.ok("на странице его нет вовсе", IMG not in c.get("/admin/cereri").body and "onerror" not in c.get("/admin/cereri").body, "")


def suite_booking(res: Result) -> None:
    """Запись из заявки — дверью журнала: отказ оставляет её открытой, удача закрывает, вторая запись не проходит."""
    with Clock(AT), Server() as s:
        c = Client(s.url).login()
        pid = new_patient(c, "Ion Cerere", "069111222")
        a = put(s, 1)
        w = _j(c.get(f"/api/schedule/cerere/{a}"))["data"]
        res.check("окно: день, врач и первый свободный час части дня", w["preset"],
                  {"date": ZI, "service": "consult", "doctor": "d2", "time": "09:00"})
        res.check("окно: фиша с этим номером, часы и части — словами",
                  ([p["id"] for p in w["people"]], w["cerere"]["ore"], w["cerere"]["parte_text"]), ([pid], "09–12", "dimineața"))
        add_appt(c, ZI, "09:00", "Vecin", "069333444", duration="60")
        res.check("занятый час окно не предлагает", _j(c.get(f"/api/schedule/cerere/{a}"))["data"]["preset"]["time"], "10:00")
        book = lambda **kw: c.post_json(ADD, _visit(a, kw.pop("rev", 0), **kw))  # noqa: E731
        bad = {"час занят": {}, "вне часов": {"time": "23:00"}, "длительность": {"time": "11:00", "duration": "7"},
               "врача нет": {"doctor": "dx"}, "фиши нет": {"pid": 9999, "time": "11:00"}}
        got = {k: book(**v) for k, v in bad.items()}
        res.ok("отказы журнала — те же", all(r.status in (409, 422) for r in got.values()), repr({k: (r.status, r.msg) for k, r in got.items()}))
        res.check("после отказов заявка открыта и не тронута", (_row(c, a)["state"], _row(c, a)["rev"]), ("noua", 0))
        for name, bad_c in {"не объект": "x", "rev true": {"id": a, "rev": True}, "без id": {"rev": 0}, "null": None}.items():
            r = c.post_json(ADD, {**_visit(a, 0, time="11:00"), "cerere": bad_c})
            res.check(f"cerere {name} — 422, визита нет", (r.status, r.msg), (422, "bad"))
        res.check("устаревшая строка — отказ", (lambda r: (r.status, r.msg))(book(rev=5, time="11:00")), (409, "cerere_stale_book"))
        res.check("в журнале только сосед", _sql(s, "SELECT COUNT(*) FROM appointments"), [(1,)])
        r = book(pid=pid, name="", phone="", time="11:00")
        aid = _sql(s, "SELECT id FROM appointments WHERE patient_id = ?", pid)
        res.check("записано в выбранную фишу, слово — о заявке", (r.status, r.msg, len(aid)), (200, "ok_cerere", 1))
        res.check("заявка закрыта визитом", (lambda x: (x["state"], x["appt_id"]))(_row(c, a, "?tab=inchise")), ("programat", aid[0][0]))
        res.check("в летописи фиши — строка от пациента",
                  _sql(s, "SELECT COUNT(*) FROM activity WHERE patient_id = ? AND actor = 'pacient' AND kind = 'cerere'", pid), [(1,)])
        res.check("закрытую не открыть окном и не записать", (c.get(f"/api/schedule/cerere/{a}").msg, book(rev=1, time="12:00").msg),
                  ("cerere_stale_book", "cerere_stale_book"))
        res.check("стёртой нет", c.get(f"/api/schedule/cerere/{_id('Z')}").msg, "cerere_gone")
        b = put(s, 2, nume="Nou Pacient", tel="+37368000111")
        with ThreadPoolExecutor(2) as ex:
            two = list(ex.map(lambda t: Client(s.url).login().post_json(ADD, _visit(b, 0, time=t, name="Nou Pacient", phone="068000111")).msg,
                              ("14:00", "15:00")))
        res.check("двое разом: записал один", sorted(two), ["cerere_stale_book", "ok_cerere"])
        res.check("и визит один", _sql(s, "SELECT COUNT(*) FROM appointments a JOIN patients p ON p.id = a.patient_id WHERE p.name = 'Nou Pacient'"), [(1,)])
        other = Client(s.url).login()
        c.post_json(f"{API}/{a}/reopen", {"rev": _row(c, a, "?tab=inchise")["rev"]})
        rev, first = _row(c, a)["rev"], aid[0][0]
        many = lambda: _sql(s, "SELECT COUNT(*) FROM appointments WHERE patient_id = ?", pid)[0][0]  # noqa: E731
        words = f"Pentru această cerere există deja o programare: {ZI[8:]}.{ZI[5:7]}.{ZI[:4]}, 11:00, Dr. Activ Doi."
        stands = {"id": first, "text": words, "href": f"/admin/all?date={ZI}#vizita-{first}"}
        res.check("открыта заново: окно говорит, что визит по ней уже стоит", _j(c.get(f"/api/schedule/cerere/{a}"))["data"]["visit"], stands)
        for name, given in {"без согласия": {}, "согласие не на тот": {"visit": first + 1}, "согласие без номера": {"visit": True}}.items():
            r = other.post_json(ADD, {**_visit(a, rev, pid=pid, time="15:00"), "cerere": {"id": a, "rev": rev, **given}})
            res.check(f"второй визит {name} — отказ с первым", (r.status, r.msg, _j(r)["text"], _j(r)["data"], many()),
                      (409, "cerere_visit", words, {"visit": stands}, 1))
        r = c.post_json(ADD, {**_visit(a, rev, pid=pid, time="16:00"), "cerere": {"id": a, "rev": rev, "visit": first}})
        res.check("с согласием на этот самый — записан", (r.status, r.msg, many()), (200, "ok_cerere", 2))
        _sql(s, "UPDATE appointments SET status = 'cancelled' WHERE patient_id = ?", pid)
        c.post_json(f"{API}/{a}/reopen", {"rev": rev + 1})
        res.check("визиты отменены — окно молчит, запись идёт сразу", (_j(c.get(f"/api/schedule/cerere/{a}"))["data"]["visit"],
                  c.post_json(ADD, _visit(a, rev + 2, pid=pid, time="16:00")).msg), (None, "ok_cerere"))
        d = put(s, 3, nume="Trecut Test", tel="+37368000222")
        r = c.post_json(ADD, _visit(d, 0, date="2026-12-18", name="Trecut Test", phone="068000222"))
        res.check("прошедший день: предупреждение журнала важнее, заявка закрыта", (r.msg, _row(c, d)), ("ok_past", {}))
        res.check("без заявки дверь прежняя", add_appt(c, ZI, "17:00", "Obisnuit", "069555666").msg, "ok")


def suite_preset(res: Result) -> None:
    """Что окно предлагает: услуга по причине, день не в прошлом, часть дня; свободного в ней нет — ближайший час дня."""
    with Clock(AT) as clock, Server() as s:
        c = Client(s.url).login()

        def preset(n, **kw) -> dict:
            return _j(c.get(f"/api/schedule/cerere/{put(s, n, **kw)}"))["data"]["preset"]
        res.check("«Igienizare» — своей услугой", preset(1, motiv="igienizare")["service"], "hygiene")
        res.check("после-обеда — с 15:00", preset(2, parte="dupa_amiaza")["time"], "15:00")
        res.check("oricând — с открытия", preset(3, parte="oricand")["time"], "07:00")
        res.check("день уже прошёл — ближайший рабочий", preset(4, zi="2026-12-20")["date"], AZI)
        res.check("дня нет — ближайший рабочий", preset(5, zi="")["date"], AZI)
        clock.set(AT.replace(hour=13))
        got = preset(6, zi=AZI)
        res.ok("утро сегодня уже прошло — ближайший к нему час того же дня",
               got["date"] == AZI and "13:00" <= got["time"] < "14:00", repr(got))
        clock.set(AT.replace(hour=22))
        got = preset(7, zi=AZI)
        res.check("день кончился — час не назван", (got["date"], got.get("time")), (AZI, None))


def suite_strips(res: Result) -> None:
    """Полосы списка: другой компьютер, непрочитанные, пришли до пуска; состояние помнится до ответа сервера."""
    with Clock(AT), Server(keep_dir=True) as s:
        Client(s.url).login().get("/admin")
        _seen(s, on=False)
    try:
        with Clock(AT), Server(dir_=s.dir) as t:
            c = Client(t.url).login()
            res.ok("раздел виден сразу после пуска, новых нет", ("cer", 0) in _nav(c), repr(_nav(c)))
            d = _j(c.get(API))["data"]
            res.check("заявки выключены в кабинете", (d["app"]["known"], d["app"]["on"], d["rows"], d["readonly"]), (True, False, [], False))
            boot = datetime.now(timezone.utc)
            put(t, 1, at=_iso(AT - timedelta(hours=9)), created_at=_iso(max(boot, AT) + timedelta(days=400)))
            put(t, 2, at=_iso(max(boot, AT) + timedelta(days=399)), created_at=_iso(max(boot, AT) + timedelta(days=400)))
            d = _j(c.get(API))["data"]
            res.check("пришла, пока было закрыто: число и сама строка", (d["closed_time"], {r["id"]: r["while_closed"] for r in d["rows"]}),
                      (1, {_id(1): True, _id(2): False}))
            res.check("броней с телефонов нет — экран о них не говорит", d["rez"], False)
    finally:
        s.drop()


def suite_locked(res: Result) -> None:
    """Режим чтения: список виден и говорит об этом, ни отметки, ни записи."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_cereri_ro_"))
    try:
        shutil.copy(FIXTURES / "license" / "expired.json", d / "license.json")
        with Server(dir_=d, env=dict(ts.KEY_ENV)) as s:
            c = Client(s.url).login()
            a = put(s, 1, now=datetime.now(TZ))
            r = c.get(API)
            res.check("список открыт и назван режим", (r.status, len(_j(r)["data"]["rows"]), _j(r)["data"]["readonly"]), (200, 1, True))
            res.check("отметка, возврат и запись закрыты воротами лицензии",
                      [c.post_json(u, b).status for u, b in ((f"{API}/{a}/mark", {"rev": 0, "state": "sunat"}),
                                                             (f"{API}/{a}/reopen", {"rev": 0}), (ADD, _visit(a, 0)))], [423] * 3)
            res.check("заявка не тронута", _sql(s, "SELECT state, rev FROM cereri"), [("noua", 0)])
    finally:
        _rmtree_settled(d)


def _worker_lan(tmpdir: str) -> None:
    """Живое приложение как ASGI: сервер прогона слушает только 127.0.0.1, запрос из сети через него не предъявить."""
    base = pathlib.Path(tmpdir)
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
                       "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", "DENTART_LAN": "1"})
    from app import db
    from app.main import app

    async def call(method: str, path: str, ip: str, body=None, cookie: str = "") -> tuple[dict, bytes]:
        form = isinstance(body, str)
        raw = body.encode() if form else json.dumps(body).encode() if body is not None else b""
        kind = b"application/x-www-form-urlencoded" if form else b"application/json"
        head, got = {}, []

        async def receive():
            return {"type": "http.request", "body": raw, "more_body": False}

        async def send(msg):
            head.update({k.decode().lower(): v.decode() for k, v in msg.get("headers", [])})
            got.append(msg.get("body", b""))

        await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
                   "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "", "client": (ip, 40000),
                   "server": ("127.0.0.1", 8088),
                   "headers": [(b"host", b"127.0.0.1:8088"), (b"content-type", kind), (b"cookie", cookie.encode()),
                               (b"content-length", str(len(raw)).encode())]}, receive, send)
        return head, b"".join(got)

    async def main() -> None:
        async with app.router.lifespan_context(app):
            try:
                await call("POST", "/admin/setup", DESK, "pin1=246810&pin2=246810")
                boss = (await call("POST", "/api/auth/login", DESK, {"pin": "246810", "uid": ""}))[0]["set-cookie"].split(";")[0]
                await call("POST", "/api/settings/users", DESK, {**STAFF[1], "pin": "135791"}, boss)
                ana = (await call("POST", "/api/auth/login", DESK, {"pin": "135791", "uid": "ana"}))[0]["set-cookie"].split(";")[0]
                out = {who: {ip: json.loads((await call("GET", API, ip, cookie=jar))[1])["data"]["can_take"] for ip in (DESK, SECOND)}
                       for who, jar in (("boss", boss), ("ana", ana))}
            finally:
                await db.close()
        (base / "out.json").write_text(json.dumps(out), encoding="utf-8")

    asyncio.run(main())


def suite_lan(res: Result) -> None:
    """Кнопка перевода приёма — там же, где сработает её маршрут: у директора за компьютером клиники."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_cer_lan_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
        r = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), str(d)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        if not res.ok("список открылся обоим с обоих адресов", (d / "out.json").exists(), f"rc={r.returncode}: {(r.stderr or '')[-1500:]}"):
            return
        got = json.loads((d / "out.json").read_text(encoding="utf-8"))
        res.check("директор: за компьютером клиники — да, из сети — нет", got["boss"], {DESK: True, SECOND: False})
        res.check("регистратура: нет ни там, ни там", got["ana"], {DESK: False, SECOND: False})
    finally:
        _rmtree_settled(d)


if __name__ == "__main__":
    _worker_lan(sys.argv[1])
