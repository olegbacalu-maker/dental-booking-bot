"""Группы врачей (`core/doctor_groups.py`): дверь настроек и модель дня; прочих писателей — `test_plan_tpl`."""
import json

from harness import Client, Result, Server, day_model, shell_model
from test_api import NO_KEY
from test_plan_tpl import _team

API = "/api/settings/doctor-groups"


def _j(r) -> dict:
    return json.loads(r.body)


def _cfg(s: Server) -> dict:
    return json.loads(s.clinic.read_text(encoding="utf-8"))


def _groups(c: Client) -> list:
    return [(g["id"], g["name"], g["doctors"]) for g in _j(c.get(API))["data"]["groups"]]


def _day(c: Client) -> list:
    return [(g["id"], g["name"], g["doctors"]) for g in day_model(c)["groups"]]


def _fail(r) -> tuple:
    return r.status, r.msg, _j(r).get("field", "")


def _status(c: Client, dk: str, status: str) -> str:
    """Состояние врача тем же путём, что у карточки на «Medici»: профиль целиком."""
    d = _j(c.get(f"/api/doctors/{dk}"))["data"]
    keep = ("name", "spec", "room", "phone", "email", "color", "auto_color", "work_from", "work_to")
    return c.post_json(f"/api/doctors/{dk}", {**{k: d[k] for k in keep}, "status": status}).msg


def suite_door(res: Result) -> None:
    """Запись, отказы, номер группы, целость профиля и права на ветке PIN-файла."""
    with Server(env=NO_KEY) as s:
        boss, ana, med = _team(s)
        res.check("старый профиль без ключа — групп нет, пределы названы",
                  (_j(boss.get(API))["data"]["groups"], _j(boss.get(API))["data"]["max"]),
                  ([], {"name": 24, "groups": 12, "doctors": 2}))
        nou = _j(boss.post_json("/api/doctors", {"name": "Dr. Patru Nou", "spec": "Chirurgie"}))["data"]["id"]
        before = _cfg(s)

        r = boss.post_json(API, {"new": [{"name": "  Chirurgie   maxilo  ", "doctors": [nou, "zz", "d1", "d2", 5]}]})
        res.check("новая группа: имя без лишних пробелов, чужой ключ и архивный отброшены, порядок клиники",
                  (r.msg, _j(r)["data"]["created"], _groups(boss)),
                  ("ok_set", ["g1"], [("g1", "Chirurgie maxilo", ["d2", nou])]))
        after = _cfg(s)
        res.check("остальные разделы профиля целы, счётчик номера записан",
                  ({k: v for k, v in after.items() if k not in ("doctor_groups", "seq")}, after["seq"]),
                  ({k: v for k, v in before.items() if k != "seq"}, {**before.get("seq", {}), "doctor_group": 1}))

        for what, body, want in (
                ("один врач после отбора чужих", {"new": [{"name": "Etaj 1", "doctors": ["d2", "zz"]}]},
                 (422, "bad_grp", "doctors")),
                ("без имени", {"new": [{"name": "   ", "doctors": ["d2", "d3"]}]}, (422, "bad_grp", "name")),
                ("имя другой группы, в другом регистре", {"new": [{"name": "CHIRURGIE MAXILO", "doctors": ["d2", "d3"]}]},
                 (422, "dup_grp", "name")),
                ("правка без врачей", {"groups": {"g1": {"doctors": []}}}, (422, "bad_grp", "doctors")),
                ("правка не словарём", {"groups": {"g1": ["d2"]}}, (422, "bad_grp", "")),
                ("врачи строкой", {"new": [{"name": "Etaj 1", "doctors": "d2,d3"}]}, (422, "bad_grp", "doctors")),
                ("больше двенадцати групп", {"new": [{"name": f"G{i}", "doctors": ["d2", "d3"]} for i in range(12)]},
                 (422, "bad_grp", ""))):
            res.check(f"отказ: {what}", _fail(boss.post_json(API, body)), want)
        res.check("после отказов профиль тот же", _cfg(s), after)

        r = boss.post_json(API, {"groups": {"g1": {"name": "Chirurgie"}, "g9": {"name": "Nimeni"}},
                                 "new": [{"name": "Etaj 1", "doctors": ["d3", "d2"]}]})
        res.check("правка имени не трогает врачей; группы из другого окна нет — пропущена",
                  (r.msg, _groups(boss)), ("ok_set", [("g1", "Chirurgie", ["d2", nou]), ("g2", "Etaj 1", ["d2", "d3"])]))
        boss.post_json(API, {"deleted": ["g2"]})
        res.check("номер удалённой группы новой не достаётся",
                  _j(boss.post_json(API, {"new": [{"name": "Etaj 2", "doctors": ["d3", nou]}]}))["data"]["created"], ["g3"])

        now = _cfg(s)
        for who, c in (("регистратуре без права на настройки клиники", ana), ("врачу", med)):
            res.check(f"{who}: читать и писать группы — 403 no_access",
                      [(r.status, r.msg) for r in (c.get(API), c.post_json(API, {"deleted": ["g1"]}))],
                      [(403, "no_access")] * 2)
        res.check("после отказов в праве профиль тот же", _cfg(s), now)

        boss.post_json("/api/settings/security/clinic-by", {"value": "receptie"})
        res.check("директор открыл регистратуре настройки клиники — она правит группы",
                  (shell_model(ana.get("/admin").body)["identity"]["can"]["clinic"],
                   ana.post_json(API, {"groups": {"g3": {"name": "Etaj doi"}}}).msg), (True, "ok_set"))
        res.check("врачу и тогда закрыто", med.post_json(API, {"deleted": ["g1"]}).status, 403)


def suite_day(res: Result) -> None:
    """Группы в модели дня: работающие врачи, без групп у врача, архивный переживает правку и возвращается."""
    with Server(env=NO_KEY) as s:
        boss, ana, med = _team(s)
        nou1 = _j(boss.post_json("/api/doctors", {"name": "Dr. Patru Nou"}))["data"]["id"]
        nou2 = _j(boss.post_json("/api/doctors", {"name": "Dr. Cinci Nou"}))["data"]["id"]
        boss.post_json(API, {"new": [{"name": "Chirurgie", "doctors": ["d2", nou1, nou2]},
                                     {"name": "Copii", "doctors": [nou1, nou2]}]})
        res.check("день у директора и регистратуры — группы с работающими врачами",
                  (_day(boss), _day(ana)), ([("g1", "Chirurgie", ["d2", nou1, nou2]), ("g2", "Copii", [nou1, nou2])],) * 2)
        res.check("у врача групп нет: выбирать не из кого", day_model(med)["groups"], [])
        res.check("день одного врача у регистратуры несёт те же группы",
                  [g["id"] for g in day_model(ana, doctor="d2")["groups"]], ["g1", "g2"])

        res.check("врач ушёл в отпуск, другой в архив", (_status(boss, nou1, "concediu"), _status(boss, nou2, "arhivat")),
                  ("ok_med", "ok_med"))
        res.check("в выборе их нет; группа без работающих врачей не приходит",
                  _day(ana), [("g1", "Chirurgie", ["d2"])])
        res.check("на экране правки отпускник есть, архивного нет",
                  _groups(boss), [("g1", "Chirurgie", ["d2", nou1]), ("g2", "Copii", [nou1])])
        boss.post_json(API, {"groups": {"g1": {"doctors": ["d2", "d3", nou1]}}})
        res.check("правка состава не стирает архивного: о нём экран не сообщал",
                  next(g["doctors"] for g in _cfg(s)["doctor_groups"] if g["id"] == "g1"), ["d2", "d3", nou1, nou2])
        _status(boss, nou1, "activ")
        _status(boss, nou2, "activ")
        res.check("вернулись на работу — снова в группах", _day(ana),
                  [("g1", "Chirurgie", ["d2", "d3", nou1, nou2]), ("g2", "Copii", [nou1, nou2])])


def suite_hand_edited(res: Result) -> None:
    """Профиль правят и руками: кривая запись пропускается, удалённый из справочника врач выпадает."""
    s = Server()
    cfg = _cfg(s)
    cfg["doctor_groups"] = [
        {"id": "g1", "name": "Chirurgie", "doctors": ["d2", "d9", "d3", "d2"]},
        {"id": "g1", "name": "Dublu", "doctors": ["d2", "d3"]},
        {"id": "x7", "name": "Fără număr", "doctors": ["d2", "d3"]},
        {"id": "g4", "name": "", "doctors": ["d2", "d3"]},
        {"id": "g5", "name": "Fără listă", "doctors": "d2"},
        "gunoi",
        {"id": "g6", "name": "Doar arhivați", "doctors": ["d1", "d9"]}]
    s.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    with s:
        c = Client(s.url).login()
        res.check("в выборе — одна целая группа, без врача, которого нет в справочнике, и без повтора",
                  _day(c), [("g1", "Chirurgie", ["d2", "d3"])])
        res.check("на экране правки — целые записи, архивного нет",
                  _groups(c), [("g1", "Chirurgie", ["d2", "d3"]), ("g6", "Doar arhivați", [])])
        r = c.post_json(API, {"new": [{"name": "Etaj 1", "doctors": ["d2", "d3"]}]})
        res.check("новый номер — после самого большого в файле, хоть счётчика и нет",
                  (r.msg, _j(r)["data"]["created"]), ("ok_set", ["g7"]))

    s = Server()
    cfg = _cfg(s)
    cfg["doctor_groups"] = "nu e listă"
    s.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    with s:
        c = Client(s.url).login()
        res.check("раздел не списком — групп нет, программа работает", (_groups(c), day_model(c)["groups"]), ([], []))

    s = Server()
    cfg = _cfg(s)
    cfg["seq"] = {"doctor_group": "x"}
    cfg["doctor_groups"] = [{"id": "g9", "name": "Pusă de mână", "doctors": ["d2", "d3"]}]
    s.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    with s:
        c = Client(s.url).login()
        r = c.post_json(API, {"deleted": ["g9"]})
        res.check("кривой счётчик не мешает; удалённый номер, заведённый руками, остаётся в счётчике",
                  (r.msg, _cfg(s)["seq"]), ("ok_set", {"doctor_group": 9}))
        r = c.post_json(API, {"new": [{"name": "Etaj 1", "doctors": ["d2", "d3"]}]})
        res.check("новая группа не получает номер удалённой", _j(r)["data"]["created"], ["g10"])
