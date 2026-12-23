"""Setări › Securitate и вход: след о правах, свой PIN в своей строке, слова отказов, срок блокировки."""
import json
import re
import time

from harness import Client, Result, Server
from test_settings_api import NO_KEY, _j

USERS, SEC, PIN = "/api/settings/users", "/api/settings/security", "/api/settings/pin"


def _boss(s: Server) -> Client:
    c = Client(s.url)
    c.post("/admin/setup", pin1="4321", pin2="4321")
    return c


def _lines(c: Client) -> list[tuple[str, str]]:
    return [(r["who"], r["text"]) for r in _j(c.get(SEC))["data"]["changes"]["rows"]]


def suite_access_log(res: Result) -> None:
    """Создание, роль, врач, PIN и удаление учётки — строками «Modificări în setări»; без правки — ни одной."""
    with Server(env=NO_KEY) as s:
        c = _boss(s)
        res.check("до правок список пуст", _lines(c), [])
        c.post_json(USERS, {"new": True, "name": "Ana R", "role": "receptie", "pin": "5555"})
        c.post_json(USERS, {"uid": "ana-r", "role": "medic", "doctor_id": "d2",
                            "was": {"role": "receptie", "doctor_id": ""}})
        c.post_json(USERS, {"uid": "ana-r", "pin": "6666", "was": {}})
        before = len(_lines(c))
        # старая вкладка шлёт строку целиком: без правки следа нет
        c.post_json(USERS, {"uid": "ana-r", "name": "Ana R", "role": "medic", "doctor_id": "d2", "pin": ""})
        res.check("пересохранили без правки — строки не прибавилось", len(_lines(c)), before)
        res.check("отказ следа не оставляет", (c.post_json(USERS, {"uid": "ana-r", "pin": "4321", "was": {}}).msg,
                                              len(_lines(c))), ("dup_user", before))
        r = c.post_json(f"{USERS}/ana-r/delete", {})
        doc = next(d["name"] for d in _j(c.get(SEC))["data"]["doctors"] if d["id"] == "d2")
        res.check("строки: завели, роль, врач, PIN, удалили — свежие первыми, с именем директора",
                  _lines(c), [("Director", t) for t in (
                      "Utilizator șters: „Ana R”, rol: Medic", "Utilizator „Ana R”: PIN schimbat",
                      f"Utilizator „Ana R”, medic: „{doc}” (înainte: necompletat)",
                      "Utilizator „Ana R”, rol: Medic (înainte: Recepție)",
                      "Utilizator nou: „Ana R”, rol: Recepție")])
        res.check("удаление говорит «șters», а не «salvat»", (r.msg, _j(r)["text"]), ("ok_user_del", "Utilizator șters"))
        res.ok("самих PIN в летописи нет", not re.search(r"5555|6666", json.dumps(_lines(c))))


def suite_own_pin_row(res: Result) -> None:
    """Директор меняет PIN себе в своей строке: эта вкладка остаётся, прочие его сессии закрыты."""
    with Server(env=NO_KEY) as s:
        c = _boss(s)
        other = Client(s.url)
        other.post("/admin/login", password="4321", next="/admin")
        me = _j(c.get(SEC))["data"]["me"]
        r = c.post_json(USERS, {"uid": me, "pin": "8765", "was": {}})
        res.check("сохранено, и экран знает, кто я", (r.msg, _j(r)["data"]["me"]), ("ok_user", me))
        res.check("та же вкладка работает дальше", (c.get("/admin").status, c.get(SEC).status), (200, 200))
        res.check("вкладка на другом ПК со старым PIN закрыта", other.get("/admin").status, 303)
        new = Client(s.url)
        new.post("/admin/login", password="8765", next="/admin")
        res.check("новый PIN пускает", new.get("/admin").status, 200)
        c.post_json(USERS, {"new": True, "name": "Ana R", "role": "receptie", "pin": "5555"})
        r = c.post_json(USERS, {"uid": "ana-r", "pin": "6666", "was": {}})
        res.ok("чужой PIN куки не выдаёт", "admin_auth=" not in r.header("Set-Cookie"), r.header("Set-Cookie"))


def suite_pin_words(res: Result) -> None:
    """«Schimbă PIN»: неверный старый, несовпавший новый и не та длина — три разных отказа."""
    with Server(env=NO_KEY) as s:
        c = _boss(s)
        for body, code, word in (
                ({"old_pin": "9999", "new1": "5678", "new2": "5678"}, "bad_pin", "vechi"),
                ({"old_pin": "4321", "new1": "5678", "new2": "5679"}, "pin_diff", "nu coincid"),
                ({"old_pin": "4321", "new1": "12", "new2": "12"}, "pin_len", "numărul de cifre")):
            r = c.post_json(PIN, body)
            res.ok(f"{body} — {code}", (r.status, r.msg) == (422, code) and word in _j(r)["text"]
                   and ("vechi" in _j(r)["text"]) == (code == "bad_pin"), r.body[:200])
        res.check("PIN прежний", c.post_json(PIN, {"old_pin": "4321", "new1": "5678", "new2": "5678"}).msg, "ok_pin")


def suite_version_line(res: Result) -> None:
    """Строка «DentPilot v…» стоит под карточкой, в своём месте внизу документа, а не поверх текста окна."""
    with Server(env=NO_KEY) as s:
        c = _boss(s)
        for path in ("/admin/license", "/admin/login"):
            css = c.get(path).body.split("</style>")[0].replace(" ", "")
            line = re.search(r"\.dp-by\{([^}]*)\}", css)
            room = re.findall(r"padding-bottom:(\d+)px!important", css)
            res.ok(f"{path}: строка версии не закреплена за окном, место под неё оставлено",
                   bool(line) and "position:absolute" in line[1] and bool(room) and int(room[0]) >= 48,
                   f"{line and line[1]} / {room}")


def suite_lock_page(res: Result) -> None:
    """Страница запертого входа: срок этого устройства убывает с F5 и уходит вместе с блокировкой."""
    def left(c: Client, url: str) -> int | None:
        m = re.search(r"Încercați peste (\d+) sec", c.get(url).body)
        return int(m[1]) if m else None

    with Server(env=NO_KEY) as s:
        _boss(s)
        c = Client(s.url)
        for _ in range(5):
            r = c.post("/admin/login", password="1111", next="/admin")
        url = r.location
        res.ok("вход заперт", "err=lock" in url, url)
        a = left(c, url)
        time.sleep(2.2)
        b = left(c, url)
        res.ok("F5 — срок убыл", a is not None and b is not None and 1 <= a - b <= 4, f"{a} → {b}")
        time.sleep((b or 0) + 1)
        page = c.get(url).body
        res.ok("срок вышел — предупреждения нет, поле PIN на месте",
               "Prea multe" not in page and "class='err'" not in page and "password" in page)
        r = c.post("/admin/login", password="4321", next="/admin")
        res.check("и вход правда открыт", (r.status, r.location), (303, "/admin"))
