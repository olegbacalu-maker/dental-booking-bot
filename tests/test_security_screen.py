"""Setări › Securitate и вход: след о правах, свой PIN в своей строке, слова отказов, срок блокировки."""
import re
import time

from harness import Client, Result, Server
from test_settings_api import NO_KEY, _j

USERS, SEC, PIN = "/api/settings/users", "/api/settings/security", "/api/settings/pin"


def _boss(s: Server) -> Client:
    c = Client(s.url)
    c.post("/admin/setup", pin1="4321", pin2="4321")
    return c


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
