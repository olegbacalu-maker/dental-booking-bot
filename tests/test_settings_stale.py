"""Настройки с двух компьютеров: экран сообщает тронутое, чужая свежая правка не затирается."""
import json
import re
import urllib.parse

from harness import Client, Result, Server
from test_settings_api import NO_KEY, _cfg, _j, _rec

CLINIC, HOURS, SERVICES = "/api/settings/clinic", "/api/settings/hours", "/api/settings/services"
USERS, SECURITY = "/api/settings/users", "/api/settings/security"


def _svc(s: Server, sid: str) -> dict:
    return next((x for x in _cfg(s)["services"] if x["id"] == sid), {})


def suite_clinic(res: Result) -> None:
    with Server() as s:
        c = Client(s.url).login()
        old = _j(c.get(CLINIC))["data"]
        res.check("другой ПК меняет телефон", c.post_json(CLINIC, {**old, "phone": "+373 11"}).msg, "ok_set")
        r = c.post_json(CLINIC, {"was": {"address": {"ro": old["address"]["ro"]}},
                                 "address": {"ro": "str. Nouă 2"}})
        cfg = _cfg(s)
        res.ok("старая вкладка правит адрес — чужой телефон цел",
               r.msg == "ok_set" and cfg["phone"] == "+373 11" and cfg["address"]["ro"] == "str. Nouă 2"
               and cfg["address"]["ru"] == old["address"]["ru"], f"{r!r} {cfg['phone']}")
        before = s.clinic.read_bytes()
        r = c.post_json(CLINIC, {"was": {"phone": old["phone"]}, "phone": "+373 22"})
        res.ok("то же поле успел сменить другой — 409 словами", r.status == 409 and r.msg == "set_stale"
               and "între timp" in _j(r)["text"], r.body)
        res.ok("отказ профиль не тронул", s.clinic.read_bytes() == before, "")
        r = c.post_json(CLINIC, {"was": {"phone": old["phone"]}, "phone": "+373 11"})
        res.check("оба написали одно и то же — не спор", r.msg, "ok_set")
        r = c.post_json(CLINIC, {"was": {"name": old["name"]}, "name": " "})
        res.check("пустое имя — отказ с полем", (r.status, _j(r).get("field")), (422, "name"))
        r = c.post_json(CLINIC, {"was": "x", "phone": "1"})
        res.check("«было» не объектом — 422", r.status, 422)
        c.post_json(CLINIC, old)
        res.check("прежняя вкладка шлёт всё — работает, как раньше", _cfg(s)["phone"], old["phone"])


def suite_hours(res: Result) -> None:
    with Server() as s:
        c = Client(s.url).login()
        old = _j(c.get(HOURS))["data"]["hours"]
        c.post_json(HOURS, {"hours": {**old, "mon": [8, 16]}})
        r = c.post_json(HOURS, {"was": {"tue": old["tue"]}, "hours": {"tue": [9, 18, 13, 14]}})
        h = _cfg(s)["hours"]
        res.ok("старая вкладка правит вторник — чужой понедельник цел",
               r.msg == "ok_set" and h["mon"] == [8, 16] and h["tue"] == [9, 18, 13, 14]
               and h["wed"] == old["wed"], f"{r!r} {h}")
        r = c.post_json(HOURS, {"was": {"mon": old["mon"]}, "hours": {"mon": [10, 12]}})
        res.check("тот же день успел сменить другой — 409", (r.status, r.msg), (409, "set_stale"))
        res.check("понедельник цел", _cfg(s)["hours"]["mon"], [8, 16])


def suite_services(res: Result) -> None:
    with Server() as s:
        c = Client(s.url).login()
        rows = _j(c.get(SERVICES))["data"]["services"]
        old = {x["id"]: x for x in rows}
        # другой ПК: цена и новая услуга
        c.post_json(SERVICES, {"services": [{**x, "price": "900 MDL"} if x["id"] == "hygiene" else x
                                            for x in rows]
                               + [{"id": "", "ro": "Albire", "ru": "", "price": "1500", "duration": 60}]})
        new_id = next(x["id"] for x in _cfg(s)["services"] if x["ro"] == "Albire")
        untouched = {x["id"]: x for x in _cfg(s)["services"]}

        def save(**kw):
            return c.post_json(SERVICES, {"scope": "agenda", "services": {}, "new": [], "removed": [],
                                          "was": {}, **kw})
        r = save(services={"long": {"duration": 90}}, was={"long": {"duration": old["long"]["duration"]}})
        res.ok("старая вкладка правит длительность — чужая цена и чужая услуга целы",
               r.msg == "ok_set" and _svc(s, "long")["duration"] == 90
               and _svc(s, "hygiene")["price"] == "900 MDL" and _svc(s, new_id).get("ro") == "Albire",
               f"{r!r}")
        res.check("нетронутые строки — байт в байт",
                  {k: _svc(s, k) for k in untouched if k != "long"},
                  {k: v for k, v in untouched.items() if k != "long"})
        r = save(services={"hygiene": {"price": "700 MDL"}}, was={"hygiene": {"price": old["hygiene"]["price"]}})
        res.ok("ту же цену успел сменить другой — 409 словами",
               r.status == 409 and r.msg == "set_stale" and _svc(s, "hygiene")["price"] == "900 MDL", r.body[:200])
        r = save(removed=["hygiene"], was={"hygiene": old["hygiene"]})
        res.check("удалить услугу, которую успели изменить, — 409", (r.status, bool(_svc(s, "hygiene"))),
                  (409, True))
        fresh = {x["id"]: x for x in _j(c.get(SERVICES))["data"]["services"]}
        r = save(removed=["orphan"], was={"orphan": fresh["orphan"]},
                 new=[{"ro": "Sigilare", "ru": "", "price": "300", "duration": 30}])
        res.ok("удаление и новая строка одним сохранением",
               r.msg == "ok_set" and any(x["ro"] == "Sigilare" and x["duration"] == 30
                                         for x in _cfg(s)["services"]), f"{r!r}")
        r = save(services={new_id: {"ro": "X"}}, was={new_id: {"ro": "Albire"}},
                 removed=["pain"])
        res.check("удаление без «было» принимается (сравнивать не с чем)", r.msg, "ok_set")
        r = save(services={"nu-exista": {"ro": "X"}}, was={"nu-exista": {"ro": "Y"}})
        res.check("услугу уже удалили на другом ПК — 409", (r.status, r.msg), (409, "set_stale"))
        for bad in ({"services": {"long": "x"}}, {"new": "x"}, {"new": ["x"]}, {"removed": [1]}, {"was": []}):
            res.check(f"кривое тело {bad} — 422", save(**bad).status, 422)


def suite_service_name(res: Result) -> None:
    """Стёртое название — отказ словами, а не удаление услуги."""
    with Server() as s:
        c = Client(s.url).login()
        rows = _j(c.get(SERVICES))["data"]["services"]
        before = s.clinic.read_bytes()
        r = c.post_json(SERVICES, {"scope": "agenda", "services": [
            {**x, "ro": " "} if x["id"] == "hygiene" else x for x in rows]})
        res.ok("весь список, имя стёрто — 422 svc_name с полем",
               (r.status, r.msg, _j(r).get("field")) == (422, "svc_name", "ro")
               and "denumirea" in _j(r)["text"], r.body[:200])
        r = c.post_json(SERVICES, {"scope": "agenda", "services": {"hygiene": {"ro": ""}},
                                   "was": {"hygiene": {"ro": "Igienizare"}}, "new": [], "removed": []})
        res.ok("тронутое, имя стёрто — отказ", r.status in (409, 422), f"{r!r}")
        r = c.post_json(SERVICES, {"scope": "agenda", "services": rows + [
            {"id": "", "ro": "", "ru": "", "price": "100", "duration": 60}]})
        res.check("новая строка с ценой и без имени — отказ", (r.status, r.msg), (422, "svc_name"))
        res.ok("профиль не тронут", s.clinic.read_bytes() == before, "")
        r = c.post_json(SERVICES, {"scope": "agenda", "services": rows + [
            {"id": "", "ro": "", "ru": "", "price": "", "duration": 60}]})
        res.check("совсем пустая новая строка — не ошибка, её нет",
                  (r.msg, len(_cfg(s)["services"])), ("ok_set", len(rows)))


def suite_service_ru_copy(res: Result) -> None:
    """Русское имя, которого не писали, едет за румынским и не держит старое; своё — остаётся."""
    with Server() as s:
        c = Client(s.url).login()

        def rows() -> list[dict]:
            return _j(c.get(SERVICES))["data"]["services"]

        def touch(services: dict, was: dict, new=()):
            return c.post_json(SERVICES, {"scope": "agenda", "services": services, "was": was,
                                          "new": list(new), "removed": []})

        def whole(edit: dict, *extra: dict):
            return c.post_json(SERVICES, {"scope": "agenda", "services": [
                {**x, **edit.get(x["id"], {})} for x in rows()] + list(extra)})

        def fresh(ro: str, ru: str = "") -> dict:
            return {"ro": ro, "ru": ru, "price": "500", "duration": 60}

        def names(sid: str) -> tuple:
            return _svc(s, sid).get("ro"), _svc(s, sid).get("ru")

        res.check("две услуги без русского имени и одна со своим", touch({}, {}, [
            fresh("Albire"), fresh("Sigilare"), fresh("Fațete", "Виниры")]).msg, "ok_set")
        a, b, own = (next(x["id"] for x in rows() if x["ro"] == n) for n in ("Albire", "Sigilare", "Fațete"))

        r = touch({a: {"ro": "Albire laser"}}, {a: {"ro": "Albire"}})
        res.check("тронутое: копия поехала за румынским", (r.msg, names(a)), ("ok_set", ("Albire laser",) * 2))
        res.check("…и старое имя свободно", touch({}, {}, [fresh("Albire")]).msg, "ok_set")

        r = whole({b: {"ro": "Sigilare fisuri"}})
        res.check("список старой вкладки с прежним ru: то же", (r.msg, names(b)), ("ok_set", ("Sigilare fisuri",) * 2))
        res.check("…и старое имя свободно", whole({}, {"id": "", **fresh("Sigilare")}).msg, "ok_set")

        touch({own: {"ro": "Fațete ceramice"}}, {own: {"ro": "Fațete"}})
        res.check("тронутое: своё русское имя не трогается", names(own), ("Fațete ceramice", "Виниры"))
        whole({own: {"ro": "Fațete E-max"}})
        res.check("список: своё русское имя не трогается", names(own), ("Fațete E-max", "Виниры"))

        touch({a: {"ro": "Albire LED", "ru": "Отбеливание"}}, {a: {"ro": "Albire laser", "ru": "Albire laser"}})
        res.check("оба имени написали сразу — как написали", names(a), ("Albire LED", "Отбеливание"))
        touch({a: {"ru": ""}}, {a: {"ru": "Отбеливание"}})
        res.check("русское стёрли — снова копия", names(a), ("Albire LED",) * 2)
        before = {x["id"]: x for x in _cfg(s)["services"]}
        whole({})
        res.check("пересохранили без правки — байт в байт", {x["id"]: x for x in _cfg(s)["services"]}, before)


def _boss(s: Server) -> Client:
    boss = Client(s.url)
    boss.post("/admin/setup", pin1="1111", pin2="1111")
    for uid, name, role, dk, pin in (("ana", "Ana R", "director", "", "3333"),
                                     ("d2", "Dr. Liviu", "medic", "d2", "2222")):
        boss.post_json(USERS, {"uid": uid, "name": name, "role": role, "doctor_id": dk, "pin": pin})
    return boss


def _user(s: Server, uid: str) -> dict:
    return next((u for u in _rec(s)["users"] if u["id"] == uid), {})


def suite_users(res: Result) -> None:
    """Права: старая вкладка меняет только тронутое и не возвращает снятую роль."""
    with Server(env=NO_KEY) as s:
        boss = _boss(s)
        # другая вкладка: снята роль, сменён врач
        boss.post_json(USERS, {"uid": "ana", "name": "Ana R", "role": "receptie", "doctor_id": "", "pin": ""})
        boss.post_json(USERS, {"uid": "d2", "name": "Dr. Liviu", "role": "medic", "doctor_id": "d3", "pin": ""})
        r = boss.post_json(USERS, {"uid": "ana", "was": {}, "pin": "4545"})
        res.ok("старая вкладка меняет PIN — снятая роль не вернулась",
               r.msg == "ok_user" and _user(s, "ana")["role"] == "receptie", f"{r!r} {_user(s, 'ana')}")
        res.ok("новый PIN действует", Client(s.url).login("4545").get("/admin").status == 200, "")
        boss.post_json(USERS, {"uid": "d2", "was": {}, "pin": "4646"})
        res.check("и врач остался новый", _user(s, "d2")["doctor_id"], "d3")
        r = boss.post_json(USERS, {"uid": "ana", "was": {"role": "director"}, "role": "medic"})
        res.ok("ту же роль успел сменить другой — 409 словами",
               r.status == 409 and r.msg == "set_stale" and _user(s, "ana")["role"] == "receptie", r.body[:200])
        r = boss.post_json(USERS, {"uid": "ana", "was": {"role": "receptie"}, "role": "medic"})
        res.ok("свежая вкладка роль меняет, имя цело",
               r.msg == "ok_user" and (_user(s, "ana")["role"], _user(s, "ana")["name"]) == ("medic", "Ana R"),
               f"{r!r}")
        boss.post_json(f"{USERS}/ana/delete", {})
        r = boss.post_json(USERS, {"uid": "ana", "was": {}, "pin": "4747"})
        res.ok("PIN уже удалённой учётке — отказ, а не новая учётка",
               r.status == 409 and r.msg == "set_stale" and not _user(s, "ana"), r.body[:200])
        r = boss.post_json(USERS, {"uid": "clinic", "was": {"role": "director"}, "role": "medic"})
        res.check("последний директор по-прежнему не снимается", (r.status, r.msg), (409, "last_dir"))


def suite_signed_out_action(res: Result) -> None:
    """Вход истёк — кнопка-форма ведёт после PIN на страницу, где её нажали, а не на адрес действия."""
    with Server(env=NO_KEY) as s:
        _boss(s)
        for path, page in (("/admin/license/renew", "/admin/license"),
                           ("/admin/license/request", "/admin/license"),
                           ("/admin/license/verify", "/admin/license"),
                           ("/admin/license/terms", "/admin/license"),
                           ("/admin/backup/export", "/admin/settings/backup"),
                           ("/admin/update/run", "/admin/settings/system"),
                           ("/admin/settings/crypt/confirm", "/admin/settings/crypt/sheet"),
                           ("/admin/security/ack", "/admin?d=2026-12-23")):
            for ref, want in ((s.url + page, page), ("", None),
                              ("http://atacator.example/admin/license", None),
                              (s.url + path, None)):
                c = Client(s.url)
                r = c.post(path, parola="0123456789", headers={"Referer": ref} if ref else None)
                nxt = (urllib.parse.parse_qs(urllib.parse.urlparse(r.location).query).get("next") or [""])[0]
                back = c.post("/admin/login", password="1111", next=nxt).location
                page_ok = c.get(back).status
                res.ok(f"{path} (Referer {ref.replace(s.url, '') or 'нет'}): после PIN — страница",
                       page_ok in (200, 303) and (want is None or back == want), f"{back!r} → {page_ok}")
        c = Client(s.url)
        r = c.get("/admin/settings/backup?x=1")
        res.ok("обычная страница запоминается, как раньше",
               re.search(r"next=%2Fadmin%2Fsettings%2Fbackup%3Fx%3D1$", r.location) is not None, r.location)
