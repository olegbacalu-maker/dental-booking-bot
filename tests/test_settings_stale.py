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


def _boss(s: Server) -> Client:
    boss = Client(s.url)
    boss.post("/admin/setup", pin1="1111", pin2="1111")
    for uid, name, role, dk, pin in (("ana", "Ana R", "director", "", "3333"),
                                     ("d2", "Dr. Liviu", "medic", "d2", "2222")):
        boss.post_json(USERS, {"uid": uid, "name": name, "role": role, "doctor_id": dk, "pin": pin})
    return boss


def _user(s: Server, uid: str) -> dict:
    return next((u for u in _rec(s)["users"] if u["id"] == uid), {})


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
