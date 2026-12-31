"""«Acces de pe telefon»: подключение с двойником сервера и телефона, обманщик, обрывы, права, маршруты, шаг 18."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import pathlib
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

import test_cereri as tc
import test_plink as tp
import test_sms as ts
from harness import BOT, PYTHON, Client, Result, Server, _rmtree_settled

FIX, LINK, SRV = tc.FIX, tc.FIX["link"], tc.FIX["link_server"]
KEYS = FIX["keys"]
DESK, LAN = "127.0.0.1", "192.168.1.55"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
OM = re.compile(r"o_[A-Za-z0-9_-]{12}")


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _raw(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _digest(tag: bytes, *parts: bytes) -> bytes:
    """Свой расчёт по тексту спецификации, не через программу."""
    return hashlib.sha256(b"".join(len(x).to_bytes(2, "big") + x for x in (tag, *parts))).digest()


def _com(lid: str, pkc: str, pkt: str, nt: bytes) -> str:
    return _b64(_digest(b"DentPilot legare v1", lid.encode(), _raw(pkc), _raw(pkt), nt))


def _cod(lid: str, pkc: str, pkt: str, nc: bytes, nt: bytes) -> str:
    h = _digest(b"DentPilot cod v1", lid.encode(), _raw(pkc), _raw(pkt), nc, nt)
    return str(int.from_bytes(h[:4], "big") % 10**6).zfill(6)


class PhoneStand(tc.AppStand):
    """Двойник § 1.2 для подключения. `lie(ответ) -> ответ` подменяет `GET link/<lid>`; `end_mode`: ok | lost (сделал, но не ответил)."""

    def __init__(self):
        super().__init__()
        self.cereri = {"visible": False, "on": False}
        self.rez = {"on": True, "roles": ["director", "receptie", "medic"], "max": 5}
        self.gen, self.lists, self.bundles, self.why = 0, [], {}, {}
        self.people_mode, self.places, self.fise = "ok", 3, []
        self.ios, self.end_mode, self.new_reply, self.lie = False, "ok", None, None
        self.links: dict[str, dict] = {}
        self.told: dict[str, str] = {}          # телефон → состояние на сервере
        self.om: dict[str, str] = {}            # телефон → чей
        self.offs: list[str] = []
        self.next_id = None
        stand, base_h = self, self.srv.RequestHandlerClass

        class H(base_h):
            def do_GET(self):
                if not self.path.startswith("/v1/app/link/"):
                    super().do_GET()
                    return
                lid = self.path.rsplit("/", 1)[1]
                stand.calls.append(("look", lid))
                if stand.mode != "ok":
                    self._reply(*((404, {"detail": "Not Found"}) if stand.mode == "old" else (503, None)))
                    return
                self._reply(*stand.look(lid))

            def do_POST(self):
                deep = {"/v1/app/link/new": stand.link_new, "/v1/app/link/step": stand.link_step,
                        "/v1/app/link/end": stand.link_end, "/v1/app/phone/off": stand.phone_off}.get(self.path)
                if deep is None:
                    super().do_POST()
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                stand.calls.append((self.path[8:], body))
                if stand.mode != "ok":
                    self._reply(*((404, {"detail": "Not Found"}) if stand.mode == "old" else (503, None)))
                    return
                self._reply(*deep(body))

        self.srv.RequestHandlerClass = H

    def _no(self, status: int, code: str):
        return status, {"ok": False, "code": code, "text": ""}

    def oameni(self) -> list[str]:
        """Люди с живым телефоном по строке на телефон — от них сервер считает места."""
        return [self.om[i] for i, st in self.told.items() if st != "off" and self.om.get(i)]

    def loc_nou(self, om: str) -> str:
        """Как `cloud/app/oameni.py › loc_nou`: место занимает человек, а не телефон."""
        rows = self.oameni()
        if rows.count(om) >= 3:
            return "prea_multe_telefoane"
        return "prea_multi" if om not in rows and len(set(rows)) >= self.rez["max"] else ""

    def link_new(self, b: dict):
        if self.new_reply is not None:
            return self.new_reply
        if not self.rez["on"] or b["role"] not in self.rez["roles"]:
            return self._no(403, "rez_off")
        if why := self.loc_nou(b.get("om", "")):
            return self._no(403, why)
        lid, code = _b64(secrets.token_bytes(16)), "".join(secrets.choice(ALPHABET) for _ in range(8))
        self.links[lid] = {"step": "wait", "code": code, "role": b["role"], "om": b.get("om", ""), "pkc": self.key["pk"], "nc": None, "pk": None,
                           "com": None, "nt": None, "label": None, "yes": False, "phone_yes": False, "phone": None}
        return 200, {"ok": True, "lid": lid, "code": code, "url": f"{self.base}/app/leaga#{code}",
                     "until": tc._z(tc._now() + timedelta(minutes=10)), "ios": self.ios}

    def look(self, lid: str):
        k = self.links.get(lid)
        if k is None:
            return self._no(404, "gone")
        out = {"ok": True, **{f: k[f] for f in ("step", "label", "pk", "com", "nt")}}
        return 200, self.lie(out) if self.lie else out

    def link_step(self, b: dict):
        k = self.links.get(b["lid"])
        if k is None or not k["com"] or k["nc"] not in (None, b["nc"]):
            return self._no(409, "bad_step")
        k.update(nc=b["nc"], step="nonce")
        return 200, {"ok": True}

    def link_end(self, b: dict):
        k = self.links.get(b["lid"])
        if not b["yes"]:
            self.links.pop(b["lid"], None)
            return 200, {"ok": True}
        if k is None or not k["nt"]:
            return self._no(409, "bad_step")
        if k["phone"] is None and (why := self.loc_nou(k["om"])):
            return self._no(403, why)
        if k["phone"] is None:
            k.update(yes=True, step="done", phone=self.next_id or "t_" + secrets.token_hex(6))
        self._both(k)
        return (503, None) if self.end_mode == "lost" else (200, {"ok": True, "phone": k["phone"]})

    def _both(self, k: dict) -> None:
        if k["yes"] and k["phone_yes"]:
            self.told[k["phone"]], self.om[k["phone"]] = "on", k["om"]

    def phone_off(self, b: dict):
        self.offs.append(b["id"])
        if b["id"] in self.told:
            self.told[b["id"]] = "off"
        return 200, {"ok": True}

    def op_people(self, b: dict, dev: str):
        """Полный список: телефон вне него гаснет; связка с прежним номером не ложится, список прежних ключей — отказ."""
        if self.people_mode == "down":
            return 503, None
        if b["gen"] < self.gen:
            return self._no(409, "stale_g")
        self.gen = b["gen"]
        self.lists.append(b)
        named = {t for o in b["oameni"] for t in o["tel"]}
        for i in [i for i, st in self.told.items() if st != "off" and i not in named]:
            self.told[i], self.why[i] = "off", "program"
        for c in b["chei"]:
            if c["tel"] in named and c["seq"] > self.bundles.get(c["tel"], {"seq": 0})["seq"]:
                self.bundles[c["tel"]] = c
        return 200, {"ok": True, "max": self.places, "peste": [], "peste_la": None}

    def op_take(self, b: dict, dev: str):
        self.phones = [{"id": i, "state": s, **({"why": self.why[i]} if s == "off" and i in self.why else {})}
                       for i, s in self.told.items()] if b["kid"] else []
        st, body = super().op_take(b, dev)
        copie = {"on": True, "stare": "oprita", "acord": True, "max": self.places, "oameni": len(set(self.oameni())), "cur": 0, "gen": self.gen, "epoca": "",
                 "peste_la": None, "fise": self.fise}
        return st, {**body, "rez": self.rez, "copie": copie} if st == 200 else body

    def names(self) -> list[str]:
        return [op for op, _ in self.calls if op not in ("take", "key", "answer", "people")]


class Phone:
    """Страница телефона: считает своими формулами."""

    def __init__(self, stand: PhoneStand, lid: str, pk: str = KEYS["phone"]["pk"], label: str = "Samsung A54"):
        self.k, self.stand, self.lid, self.pk, self.nt = stand.links[lid], stand, lid, pk, secrets.token_bytes(16)
        self.label = label

    def send(self) -> None:
        self.k.update(pk=self.pk, label=self.label, com=_com(self.lid, self.k["pkc"], self.pk, self.nt), step="sent")

    def show(self) -> None:
        self.k.update(nt=_b64(self.nt), step="compare")

    def cod(self) -> str:
        return _cod(self.lid, self.k["pkc"], self.pk, _raw(self.k["nc"]), self.nt)

    def yes(self) -> None:
        self.k["phone_yes"] = True
        self.stand._both(self.k)


class World(tc.World):
    def __init__(self, d: pathlib.Path):
        super().__init__(d)
        self.stand.close()
        self.stand = PhoneStand()
        tp._license(d, {"url": self.stand.url, "token": ts.TOKEN}, {})

    async def up(self) -> None:
        await super().up()
        from app.core import app_phones as ap
        from app.core import auth
        self.ap, self.auth = ap, auth
        ap._pair = None
        ap._ended.clear()
        ap._rez.update(on=False, roles=[], max=0)
        ap._run.update(active=0, listed=None, tidy=None)
        ap.attach()
        await ap.startup()

    async def staffed(self) -> None:
        """Директор и регистратура в файле учёток, сервер уже ответил про брони."""
        await self.up()
        self.auth.save_user("u1", name="Dir Popa", role="director", pin="246810")
        self.auth.save_user("u2", name="Ana", role="receptie", pin="135791")
        self.auth.save_user("u3", name="Med", role="medic", pin="975310")
        await self.loop.tick()

    async def open(self, uid: str = "u1", **kw) -> Phone:
        code = await self.ap.start(uid)
        if code:
            raise AssertionError(f"окно не открылось: {code}")
        return Phone(self.stand, self.ap._pair.lid, **kw)

    async def to_compare(self, uid: str = "u1", **kw) -> Phone:
        p = await self.open(uid, **kw)
        p.send()
        await self.loop.tick()
        p.show()
        await self.loop.tick()
        return p

    async def linked(self, uid: str = "u1", **kw) -> str:
        p = await self.to_compare(uid, **kw)
        p.yes()
        code = await self.ap.finish(self.ap.window()["id"], True, "Dir Popa")
        if code != self.ap.LINKED:
            raise AssertionError(f"не подключился: {code}")
        await self.loop.tick()
        return p.k["phone"]

    async def phones(self) -> list[tuple]:
        return [(r["name"], r["off_at"] is not None, bool(r["off_sent"])) for r in await self.db.app_phone_rows()]

    async def states(self) -> list[str]:
        return [p["state"] for p in (await self.ap.data())["phones"]]

    async def said(self) -> list[str]:
        return [r["text"] for r in await self.db._fetch("SELECT text FROM activity WHERE kind = 'access' ORDER BY id")]


# ---------- сцены ----------


async def _s_link(w: World) -> None:
    """Подключение целиком: порядок, цифры, запись, летопись, лог."""
    await w.staffed()
    w.check("сервер открыл брони: плитка есть, ключ из-за неё не родился", (w.ap.shown(), w.key_file.exists()), (True, False))
    w.check("окна нет — такт обычный", (w.ap.window(), w.ap._pace()), (None, None))
    p = await w.open()
    win = w.ap.window()
    w.check("ключ родился с первым телефоном и объявлен", (w.key_file.exists(), w.stand.key["pk"] == p.k["pkc"]), (True, True))
    w.check("окно: код, без цифр", (win["state"], win["code"], win["cod"], win["name"], win["ios"], 590 < win["left"] <= 600),
            ("code", p.k["code"], "", "Dir Popa", False, True))
    w.check("QR — картинкой в ответе", win["qr"].startswith("data:image/png;base64,"), True)
    asked = next(b for o, b in w.stand.calls if o == "link/new")
    w.check("сервер знает роль, номер ключа и случайный номер человека, имени — нет", (asked, bool(OM.fullmatch(asked["om"]))),
            ({"kid": w.stand.key["kid"], "role": "director", "om": w.ap._pair.om}, True))
    w.check("окно открыто — раз в 2 секунды", w.loop._pause(), 2.0)
    await w.loop.tick()
    w.check("телефон молчит — числа клиники сервер не видел", ("link/step" in w.stand.names(), w.ap.window()["state"]), (False, "code"))
    p.send()
    await w.loop.tick()
    first = p.k["nc"]
    w.check("обязательство пришло — ушло своё число", (bool(first), len(_raw(first or "")), w.ap.window()["state"]), (True, 16, "code"))
    await w.loop.tick()
    w.check("число уходит один раз", w.stand.names().count("link/step"), 1)
    w.check("«Da» раньше цифр — отказ, телефона нет", (await w.ap.finish(win["id"], True, "x"), await w.phones()), (w.ap.GONE, []))
    p.show()
    await w.loop.tick()
    win = w.ap.window()
    w.check("цифры те же, что на телефоне", (win["state"], win["cod"], win["label"]), ("compare", p.cod(), "Samsung A54"))
    await w.loop.tick()
    w.check("без «Da» телефона нет", (await w.phones(), "link/end" in w.stand.names()), ([], False))
    w.check("чужое окно — отказ", await w.ap.finish("другое", True, "x"), w.ap.GONE)
    p.yes()
    w.check("«Da»", (await w.ap.finish(win["id"], True, "Dir Popa"), w.ap.window(), w.ap._pace()), (w.ap.LINKED, None, None))
    r = (await w.db.app_phone_rows())[0]
    w.check("строка: чей, каким ключом, кто подключил",
            (r["id"], r["uid"], r["role"], r["name"], r["pk"], r["kid"], r["label"], r["linked_by"], r["off_at"], r["om"]),
            (p.k["phone"], "u1", "director", "Dir Popa", p.pk, w.stand.key["kid"], "Samsung A54", "Dir Popa", None, asked["om"]))
    w.check("повтор «Da» второй строки не даёт", (await w.ap.finish(win["id"], True, "x"), len(await w.phones())), (w.ap.GONE, 1))
    await w.loop.tick()
    w.check("телефон работает, сервер его видел", (await w.states(), (await w.db.app_phone_get(r["id"]))["ok_at"] is not None), (["on"], True))
    w.check("летопись", await w.said(), ["Telefon legat: Samsung A54 — Dir Popa"])
    secret = [p.k["code"], p.k["nc"], p.k["nt"], p.pk, p.k["pkc"], p.lid, p.cod(), p.k["com"], ts.TOKEN, "leaga"]
    w.check("в логе нет ни кода, ни чисел, ни ключей, ни адреса", [s for s in secret if any(s in x for x in w.log.said)], [])
    w.check("и в тексте открытого окна тоже", [s for s in secret if s in repr(w.ap._Pair(
        "i", "u", "o", "r", "n", p.lid, p.k["code"], "leaga", False, p.k["pkc"], "k", 0, 0))], [])


async def _s_wire(w: World) -> None:
    """Формулы — по общему образцу."""
    await w.up()
    a = (LINK["lid"], KEYS["clinic"]["pk"], KEYS["phone"]["pk"])
    nc, nt = _raw(LINK["nc"]), _raw(LINK["nt"])
    w.check("обязательство и цифры — из фикстуры", (w.ap.commitment(*a, nt), w.ap.digits(*a, nc, nt)), (LINK["com"], LINK["cod"]))
    w.check("и независимым расчётом", (_com(*a, nt), _cod(*a, nc, nt)), (LINK["com"], LINK["cod"]))
    zero = next(n for n in range(10**5) if _cod(*a, nc, n.to_bytes(16, "big")).startswith("0"))
    w.check("ноль впереди не теряется", w.ap.digits(*a, nc, zero.to_bytes(16, "big")), _cod(*a, nc, zero.to_bytes(16, "big")))
    w.check("код, шаг отказа и состояния телефона — из фикстуры",
            (w.ap.CODE_RE.pattern, w.ap.SRV_REFUSED in SRV["step"], sorted((w.ap.SRV_ON, w.ap.SRV_OVER, w.ap.SRV_OFF))),
            (SRV["code"].strip("^$"), True, sorted(SRV["phone_state"])))
    w.check("срок кода", w.ap.TTL, SRV["ttl_s"])


async def _s_liar(w: World) -> None:
    """Сервер-обманщик: подмена, раннее раскрытие, повтор — каждый раз отказ и сожжённый код."""
    await w.staffed()
    other = KEYS["stranger"]["pk"]

    async def refused(name: str, p: Phone, steps: int, *, sent: bool) -> None:
        """Обман включён — окно в отказе, цифр нет, «Da» не проходит, число клиники ушло только если `sent`."""
        for _ in range(steps):
            await w.loop.tick()
        win = w.ap.window()
        got = (win["state"], win["cod"], win["code"], await w.ap.finish(win["id"], True, "x"), p.k["nc"] is not None, await w.phones())
        w.check(name, got, ("refused", "", "", w.ap.GONE, sent, []))
        w.stand.lie = None
        await w.loop.tick()
        w.check(f"{name}: код сожжён и на сервере", p.lid in w.stand.links, False)

    p = await w.open()
    p.send()
    p.show()
    await refused("число телефона раскрыто раньше нашего", p, 1, sent=False)
    for name, field, bad in (("ключ не точка кривой", "pk", "B" * 87), ("ключ клиники вместо телефона", "pk", None),
                             ("ключ не строка", "pk", 7), ("обязательство короче хеша", "com", "AAAA"), ("обязательство не строка", "com", [1])):
        p = await w.open()
        p.send()
        w.stand.lie = lambda r, field=field, bad=bad: {**r, field: w.stand.key["pk"] if bad is None else bad}
        await refused(name, p, 1, sent=False)
    for name, change in (("ключ сменился после обязательства", {"pk": other}), ("обязательство сменилось", {"com": _b64(b"x" * 32)}),
                         ("ключ пропал", {"pk": None})):
        p = await w.open()
        p.send()
        await w.loop.tick()
        w.stand.lie = lambda r, change=change: {**r, **change}
        await refused(name, p, 1, sent=True)
    for name, nt in (("раскрыто не то число", _b64(b"y" * 16)), ("число короче", _b64(b"y" * 8)), ("число не строка", 5)):
        p = await w.open()
        p.send()
        await w.loop.tick()
        w.stand.lie = lambda r, nt=nt: {**r, "nt": nt}
        await refused(name, p, 1, sent=True)
    # посредник сам себе телефон: свой ключ и обязательство на своё число годны, но цифры на экранах разные
    p = await w.open()
    p.send()
    mitm = Phone(w.stand, p.lid, pk=other)
    com = _com(p.lid, p.k["pkc"], other, mitm.nt)
    w.stand.lie = lambda r: {**r, "pk": other, "com": com}
    await w.loop.tick()
    w.stand.lie = lambda r: {**r, "pk": other, "com": com, "nt": _b64(mitm.nt)}
    await w.loop.tick()
    w.check("посредник с чужим ключом: цифры не те, что на телефоне", (w.ap.window()["state"], w.ap.window()["cod"] == p.cod()), ("compare", False))
    w.check("«Refuză»", await w.ap.finish(w.ap.window()["id"], False, "x"), w.ap.NO)
    w.stand.lie = None
    for name, change in (("число сменилось после цифр", {"nt": _b64(b"z" * 16)}), ("ключ сменился после цифр", {"pk": other}),
                         ("отказ на телефоне", {"step": "refused"})):
        p = await w.to_compare()
        w.stand.lie = lambda r, change=change: {**r, **change}
        await refused(name, p, 1, sent=True)
    p = await w.open()
    p.send()
    w.stand.link_step = lambda b: w.stand._no(409, "bad_step")
    await refused("сервер не принял наше число", p, 1, sent=False)
    del w.stand.link_step

    first = await w.linked(label="Samsung")
    was = await w.db.app_phone_get(first)
    w.stand.next_id = first
    await w.to_compare(uid="u2", pk=other)
    code = await w.ap.finish(w.ap.window()["id"], True, "x")
    w.check("номер подключённого телефона вторым ключом не переписать", (code, await w.db.app_phone_get(first) == was, len(await w.phones())),
            (w.ap.GONE, True, 1))
    w.stand.told["t_strain"] = "on"
    await w.loop.tick()
    w.check("телефон, которого не подключали: в таблицу не попал, сервер просят убрать",
            (len(await w.phones()), "t_strain" in w.stand.offs, await w.ap.booker("t_strain", w.stand.key["kid"])), (1, True, None))
    w.stand.links.clear()
    for name, reply in {"адрес QR чужой": {"url": "https://exemplu.md/app/leaga#ABCDEFGH"}, "код другой, чем в адресе": {"code": "ABCDEFGH"},
                        "адрес без шифра": {"url": "ftp://x/#ABCDEFGH"}, "код с разметкой": {"code": "<b>AB</b>"}, "номера нет": {"lid": None},
                        "номер — путь": {"lid": "../key"}}.items():
        good = PhoneStand.link_new(w.stand, {"role": "director"})[1]
        w.stand.new_reply = (200, {**good, **reply})
        w.check(f"{name}: окна нет", (await w.ap.start("u1"), w.ap.window()), (w.ap.OFFLINE, None))
    w.stand.new_reply = None


async def _s_breaks(w: World) -> None:
    """Окно закрыли, время вышло, сеть оборвалась, программу перезапустили — половинчатого телефона нет."""
    await w.staffed()
    mono = time.monotonic
    shift = [0.0]
    w.ap.time = type("T", (), {"monotonic": staticmethod(lambda: mono() + shift[0])})

    p = await w.to_compare()
    shift[0] += w.ap.LEASE + 1
    await w.loop.tick()
    await w.loop.tick()
    w.check("экран закрыли: окна нет, код сожжён", (w.ap.window(), p.lid in w.stand.links, w.ap._pace()), (None, False, None))

    p = await w.open()
    w.stand.mode = "down"
    pace = [w.ap._pace()]
    shift[0] += w.ap.LEASE + 1
    await w.loop.tick()
    pace.append(w.ap._pace())
    w.ap.window()
    pace.append(w.ap._pace())
    for _ in range(8):
        shift[0] += 80
        w.ap.window()
    pace.append(w.ap._pace())
    w.check("без связи частый такт кончается с окном и со сроком", pace, [2.0, None, 2.0, None])
    w.stand.mode = "ok"
    await w.loop.tick()

    real, w.auth.phone_people = w.auth.phone_people, None
    w.stand.calls.clear()
    await w.ap.swept()
    await w.loop.tick()
    w.auth.phone_people = real
    w.check("телефоны сломались: правка учёток не падает, заявки забираются", "take" in w.stand.ops(), True)

    p = await w.to_compare()
    for _ in range(8):
        shift[0] += 80
        w.ap.window()
    win = w.ap.window()
    w.check("прошло 10 минут: «Da» уже не подключает", (win["state"], win["cod"], await w.ap.finish(win["id"], True, "x")), ("expired", "", w.ap.GONE))
    await w.loop.tick()
    w.check("и окно говорит «истёк», телефона нет", (w.ap.window()["state"], w.ap.window()["code"], await w.phones()), ("expired", "", []))

    p = await w.open()
    del w.stand.links[p.lid]
    await w.loop.tick()
    w.check("сервер забыл код", w.ap.window()["state"], "expired")

    p = await w.open()
    q = await w.open()
    await w.loop.tick()
    w.check("второе окно сожгло первое", (p.lid in w.stand.links, q.lid in w.stand.links, w.ap.window()["code"] == q.k["code"]), (False, True, True))

    p = await w.open()
    w.stand.mode = "down"
    await w.loop.tick()
    win = w.ap.window()
    w.check("сеть пропала: код на месте, экран знает", (win["state"], win["offline"], w.loop._pause()), ("code", True, 2.0))
    w.stand.mode = "ok"
    p.send()
    await w.loop.tick()
    p.show()
    await w.loop.tick()
    w.check("вернулась: дошли до цифр", (w.ap.window()["state"], w.ap.window()["offline"], w.ap.window()["cod"]), ("compare", False, p.cod()))
    w.stand.mode = "down"
    w.check("«Da» без сети: окно осталось", (await w.ap.finish(w.ap.window()["id"], True, "x"), w.ap.window()["state"], await w.phones()),
            (w.ap.OFFLINE, "compare", []))
    w.stand.mode, w.stand.end_mode = "ok", "lost"
    p.yes()
    w.check("сервер подключил, ответ потерялся", (await w.ap.finish(w.ap.window()["id"], True, "x"), p.k["phone"] in w.stand.told), (w.ap.OFFLINE, True))
    await w.loop.tick()
    w.check("пока «Da» могут повторить, телефон не сбрасываем", (w.stand.told[p.k["phone"]], w.ap.window()["state"]), ("on", "compare"))
    w.stand.end_mode = "ok"
    w.check("повтор «Da» — тот же телефон", (await w.ap.finish(w.ap.window()["id"], True, "x"),
                                             [r["id"] for r in await w.db.app_phone_rows()]), (w.ap.LINKED, [p.k["phone"]]))
    await w.ap.remove(p.k["phone"], "x")
    await w.loop.tick()

    w.stand.end_mode = "lost"
    p = await w.to_compare()
    p.yes()
    await w.ap.finish(w.ap.window()["id"], True, "x")
    n = len(await w.phones())
    await w.down()
    w.stand.end_mode = "ok"
    await w.up()
    w.check("перезапуск после потерянного «Da»: окна нет", w.ap.window(), None)
    await w.loop.tick()
    w.check("сервер просят убрать телефон, у нас его нет", (w.stand.told[p.k["phone"]], len(await w.phones())), ("off", n))

    p = await w.to_compare()
    w.stand.key = {}
    w.key_file.unlink()
    await w.ap.sweep()
    w.loop._run["told"] = None
    await w.loop.ready()
    w.check("ключ клиники сменился на полпути — отказ", (await w.ap.finish(w.ap._pair.id, True, "x"), len(await w.phones())), (w.ap.GONE, n))

    p = await w.to_compare("u2")
    w.auth.delete_user("u2")
    w.check("учётку удалили, пока сверяли", (await w.ap.finish(w.ap.window()["id"], True, "x"), len(await w.phones())), (w.ap.GONE, n))

    p = await w.linked()
    w.stand.told.pop(p)
    await w.db._execute("UPDATE app_phones SET ok_at = NULL, linked_at = ? WHERE id = ?",
                        (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat(), p)
    await w.loop.tick()
    w.check("на самом телефоне так и не подтвердили — убран", (await w.db.app_phone_get(p))["off_at"] is not None, True)


async def _s_rights(w: World) -> None:
    """Кому можно: роль, удаление, обрыв связи, тариф, `booker`."""
    await w.staffed()
    a = w.auth
    w.check("врач без своей карточки телефон подключить не может", await w.ap.start("u3"), w.ap.GONE)
    kid = lambda: w.stand.key["kid"]  # noqa: E731
    one, two = await w.linked("u1", label="iPhone"), await w.linked("u2", pk=KEYS["stranger"]["pk"])

    async def who(id: str) -> tuple:
        b = await w.ap.booker(id, kid())
        return (b.uid, b.name, b.code) if b else None
    w.check("чьи телефоны", (await who(one), await who(two)), (("u1", "Dir Popa", ""), ("u2", "Ana", "")))
    w.check("ключ телефона — из своей таблицы", (await w.ap.booker(two, kid())).pk, KEYS["stranger"]["pk"])
    w.check("под другим ключом клиники телефона нет", await w.ap.booker(one, "k_000000000000"), None)
    a.save_user("u2", name="Ana Rusu", role="receptie")
    w.check("человека переименовали — имя новое", await who(two), ("u2", "Ana Rusu", ""))

    good = (w.d / "auth.json").read_text(encoding="utf-8")
    (w.d / "auth.json").write_text(good[:40], encoding="utf-8")
    await w.loop.tick()
    w.check("файл учёток не читается: телефоны целы, отвечать рано", ([x[1] for x in await w.phones()], (await who(one))[2]),
            ([False, False], "later"))
    (w.d / "auth.json").write_text(good, encoding="utf-8")

    (w.d / "auth.json").write_text(json.dumps({**json.loads(good), "rez_by": "director"}), encoding="utf-8")
    await w.ap.swept()
    w.check("выбор «кто бронирует» прежней версии телефонов не касается", ([x[1] for x in await w.phones()], (await who(two))[2]), ([False, False], ""))
    a.save_user("u1", name="Dir Popa", role="director", pin="864209")
    w.check("и уходит из файла с первой записью", "rez_by" in json.loads((w.d / "auth.json").read_text(encoding="utf-8")), False)
    a.delete_user("u2")
    w.check("учётку удалили — сразу нельзя, ещё до прохода", (await who(two))[2], "no_right")
    w.stand.mode = "down"
    await w.ap.swept()
    await w.loop.tick()
    w.check("нет связи: погас у нас, сервер не знает", (await w.states(), await w.phones()),
            (["on", "off_wait"], [("Dir Popa", False, False), ("Ana", True, False)]))
    w.stand.mode = "ok"
    await w.loop.tick()
    w.check("связь вернулась — сервер узнал", (w.stand.told[two], await w.states()), ("off", ["on", "off"]))
    a.save_user("u2", name="Ana Rusu", role="receptie", pin="135791")
    await w.loop.tick()
    w.check("учётку вернули — телефон сам не ожил", (await w.states(), (await who(two))[2]), (["on", "off"], "no_right"))
    (w.d / "auth.json").write_text(good, encoding="utf-8")

    three = await w.linked("u2", pk=KEYS["stranger"]["pk"])
    a.save_user("u2", name="Ana Rusu", role="director")
    await w.ap.sweep()
    w.check("роль сменилась — телефон работает дальше", ((await w.db.app_phone_get(three))["off_at"], (await who(three))[2]), (None, ""))
    a.save_user("u2", name="Ana Rusu", role="receptie")
    four = await w.linked("u2", pk=KEYS["stranger"]["pk"])
    a.delete_user("u2")
    await w.ap.sweep()
    w.check("учётку удалили", (await who(four))[2], "no_right")

    w.stand.told[one] = "over"
    await w.loop.tick()
    w.check("сверх числа тарифа — метка, строка живая", (await w.states())[0], "over")
    w.stand.told[one] = "on"
    w.stand.told[three] = "on"
    w.stand.offs.clear()
    await w.loop.tick()
    w.check("сервер считает убранный рабочим — напоминаем", w.stand.offs, [three])
    w.stand.told[one] = "off"
    await w.loop.tick()
    w.check("сервер убрал телефон — погас и у нас", ((await who(one))[2], (await w.states())[0]), ("no_right", "off"))
    w.check("убрать дважды — «уже не активна»", await w.ap.remove(one, "x"), w.ap.GONE)

    five = await w.linked("u1")
    w.check("убрали кнопкой", (await w.ap.remove(five, "Dir Popa"), (await who(five))[2]), (w.ap.OUT, "no_right"))
    said = await w.said()
    w.check("летопись называет телефон и человека", said[-1], "Telefon oprit: Samsung A54 — Dir Popa")
    await w.db._execute("UPDATE app_phones SET off_at = ?", (datetime.now(timezone.utc) - timedelta(days=31)).isoformat())
    await w.loop.tick()
    w.ap._run["tidy"] = None
    await w.loop.tick()
    w.check("убранные больше месяца назад ушли из списка", await w.phones(), [])


async def _s_locuri(w: World) -> None:
    """Места — по людям, как у настоящего сервера: отключённый телефон и отключённый человек места не занимают."""
    await w.staffed()
    w.auth.save_user("u4", name="Ion", role="receptie", pin="864213")
    w.stand.rez = {"on": True, "roles": ["director", "receptie", "medic"], "max": 2}
    await w.loop.tick()
    pk = {k: KEYS[k]["pk"] for k in ("phone", "stranger", "clinic2")}

    async def seats() -> tuple:
        await w.loop.tick()
        return len(set(w.stand.oameni())), sorted(w.stand.told.values())

    old = await w.linked("u1", pk=pk["phone"])
    await w.ap.remove(old, "Dir Popa")
    w.check("человек без живых телефонов места не занимает", await seats(), (0, ["off"]))
    await w.linked("u1", pk=pk["stranger"])
    w.check("отключённый и новый телефон — одно место", await seats(), (1, ["off", "on"]))
    hers = await w.linked("u2", pk=pk["clinic2"])
    w.check("второй человек — второе место", await seats(), (2, ["off", "on", "on"]))
    w.check("третьему места нет", (await w.ap.start("u4"), w.ap.window()), (w.ap.LIMIT, None))
    w.check("второй телефон тому, у кого место есть, — можно", await w.ap.start("u1"), "")
    await w.ap.finish(w.ap.window()["id"], False, "Dir Popa")
    await w.ap.remove(hers, "Dir Popa")
    w.check("человека отключили — место свободно", await seats(), (1, ["off", "off", "on"]))
    w.check("и его получает третий", await w.ap.start("u4"), "")


async def _s_plan(w: World) -> None:
    """Тариф, отказы сервера, другой компьютер, режим чтения."""
    await w.staffed()
    await w.linked("u2", pk=KEYS["stranger"]["pk"])
    w.stand.rez = {"on": True, "roles": ["director"], "max": 1}
    await w.loop.tick()
    d = await w.ap.data()
    w.check("Basic: телефон регистратуры виден с причиной", ([p["state"] for p in d["phones"]], d["staff"], [x["open"] for x in d["people"]]),
            (["staff"], False, [True, False]))
    w.stand.calls.clear()
    w.check("и новый ей не подключить — словами тарифа", (await w.ap.start("u2"), w.ap.window()), (w.ap.STAFF, None))
    w.check("отказ тарифа — своими словами, сервер не спрошен", w.stand.ops(), [])
    w.check("число телефонов вышло", (await w.ap.start("u1"), w.ap.limit()), (w.ap.LIMIT, 1))
    await w.down()
    await w.up()
    w.check("после перезапуска тарифа не помним, раздел держат телефоны", (w.ap._rez["on"], w.ap.shown()), (False, True))
    await w.loop.tick()
    w.check("первый же ответ сервера его вернул", (w.ap._rez["on"], w.ap._rez["roles"], w.ap.limit()), (True, ["director"], 1))
    w.stand.rez = {"on": False, "roles": [], "max": 0}
    await w.loop.tick()
    w.check("брони выключили: телефоны ещё есть — раздел виден", w.ap.shown(), True)
    await w.down()
    await w.up()
    w.check("после перезапуска помнит и без связи", (w.ap._rez["on"], w.ap.shown()), (False, True))
    w.stand.rez = {"on": True, "roles": ["director", "receptie"], "max": 5}
    await w.loop.tick()
    await w.to_compare()
    w.stand.key["dev"] = "другой"
    w.loop._run["told"] = None
    w.check("приём перевели на другой компьютер", (await w.ap.start("u1"), (await w.loop.ready())[1]), ("app_elsewhere", "app_elsewhere"))
    w.check("«Da» там не проходит", (await w.ap.finish(w.ap._pair.id, True, "x"), len(await w.phones())), ("app_elsewhere", 1))
    w.check("вернули сюда", await w.loop.take_over("Dir Popa"), "app_here")
    w.lic._status = None
    w.check("лицензии нет — отказ словами", await w.ap.start("u1"), "license_readonly")


async def _s_old(w: World) -> None:
    """Сервер без броней: программа как 2.33.1."""
    for mode in ("old", "ok"):
        w.stand.mode = mode
        w.stand.rez = {"on": False, "roles": [], "max": 0}
        await w.up()
        w.auth.save_user("u1", name="Dir Popa", role="director", pin="246810")
        await w.loop.tick()
        w.check(f"{mode}: плитки нет, ключа нет, следа в базе нет",
                (w.ap.shown(), w.key_file.exists(), await w.db.get_meta("app_rez"), await w.phones()), (False, False, None, []))
        w.check(f"{mode}: такт прежний, вопрос серверу один", (w.loop._run["wait"], w.stand.ops()), (3600.0 if mode == "old" else 60.0, ["take"]))
        w.check(f"{mode}: в логе ни строки", [x for x in w.log.said if "phones" in x], [])
        w.stand.calls.clear()
        await w.down()
    await w.up()


def _labels(w: World) -> None:
    w.check("подпись телефона не несёт чужих шести цифр",
            [w.ap._label(x) for x in ("Samsung SM-G998B · Android 13", "Samsung · 482 913", "Pixel 4-8-2-9-1-3", "\u0664\u0668\u0662\u0669\u0661\u0663", None)],
            ["Samsung SM-G998B · Android 13", "Telefon", "Telefon", "Telefon", "Telefon"])


def _door(w: World) -> tuple:
    """Запрос через приложение со всеми посредниками: ворота лицензии стоят там, а не в маршруте."""
    from app.main import app
    heads: dict[str, dict] = {}
    bodies: dict[str, bytes] = {}

    async def call(method: str, path: str, ip: str, who: dict | None, js: dict | None = None):
        from starlette.responses import Response
        body = json.dumps(js).encode() if js is not None else b""
        head = [(b"host", b"127.0.0.1:8088"), (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        if who:
            r = Response()
            w.auth._set_auth_cookie(r, who)
            head.append((b"cookie", r.headers["set-cookie"].split(";")[0].encode()))
        got: dict = {"b": b""}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(m):
            if m["type"] == "http.response.start":
                got["st"] = m["status"]
                heads[path] = dict(m["headers"])
                bodies[path] = b""
            else:
                got["b"] += m.get("body", b"")
                bodies[path] = got["b"]
        await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http", "path": path,
                   "raw_path": path.encode(), "query_string": b"", "root_path": "", "headers": head, "client": (ip, 40000),
                   "server": ("127.0.0.1", 8088)}, receive, send)
        env = json.loads(got["b"] or b"{}") if path.startswith("/api/") else {}
        return got["st"], env.get("code"), env.get("text"), env.get("data")
    return call, heads, bodies


async def _s_routes(w: World) -> None:
    """Каждый адрес: директор с компьютера клиники — да, из сети — L45, не директор — L47."""
    await w.staffed()
    _labels(w)
    from app.core import messages
    from app.modules.settings import phones as api
    boss, desk = (w.auth.find_user(i) for i in ("u1", "u2"))

    call, heads, bodies = _door(w)
    L45, L47 = (messages.MSG_BANNER[k][1] for k in ("phone_local", "phone_director"))
    closed = [("GET", "/api/settings/phones/link", None), ("POST", "/api/settings/phones/link", {"uid": "u1"}),
              ("POST", "/api/settings/phones/link/end", {"id": "x", "yes": True}), ("POST", "/api/settings/phones/t_1/off", {}),
              ("POST", "/api/settings/phones/t_1/lost", {}), ("POST", "/api/settings/phones/person/o_1/off", {}),
              ("POST", "/api/settings/phones/all-off", {}), ("POST", "/api/settings/phones/keep", {"om": []}),
              ("POST", "/api/settings/phones/copy", {"on": True}), ("POST", "/api/settings/phones/copy/check", {}),
              ("POST", "/api/settings/phones/copy/keys", {"yes": True})]
    w.check("якорь: перечислены все адреса раздела", {re.sub(r"/[to]_1", "/{}", p) for _m, p, _j in closed} | {"/api/settings/phones"},
            {re.sub(r"\{\w+\}", "{}", r.path) for r in api.router.routes if r.path.startswith("/api/settings/phones")})
    for m, path, js in closed:
        lan, staff, none = await call(m, path, LAN, boss, js), await call(m, path, DESK, desk, js), await call(m, path, DESK, None, js)
        w.check(f"{m} {path}", ((lan[0], lan[2]), (staff[0], staff[2]), none[0]), ((403, L45), (403, L47), 401))
    here = "/api/settings/app-here"
    w.check("перевод приёма: из сети и не директор", ((await call("POST", here, LAN, boss, {}))[:2], (await call("POST", here, DESK, desk, {}))[:2]),
            ((403, "only_local"), (403, "no_access")))
    w.check("ничего из этого до сервера не дошло", w.stand.names(), [])
    st, _c, _t, d = await call("GET", "/api/settings/phones", LAN, boss)
    w.check("список из сети: виден, с подсказкой", (st, d["remote"]["text"], d["n"], d["others"]), (200, L45, 0, []))
    w.check("список не директору — нет", (await call("GET", "/api/settings/phones", DESK, desk))[::2], (403, L47))

    page = "/admin/settings/telefoane"
    w.check("страница: директору — да, регистратуре — нет", [(await call("GET", page, DESK, u))[0] for u in (boss, desk)], [200, 303])

    await call("GET", page, DESK, boss)
    w.check("открытая страница — React, в кэш браузера не ложится", (b'data-screen="settings_phones"' in bodies[page],
            heads[page].get(b"cache-control")), (True, b"no-store"))

    async def named(who: dict) -> tuple:
        tiles = [t["href"] for t in (await call("GET", "/api/settings/hub", DESK, who))[3]["tiles"]]
        stays = (await call("GET", "/api/settings/security", DESK, boss))[3]["clinic_by"]["stays"]
        faq = (await call("GET", "/api/settings/faq", DESK, boss))[3]["items"]
        return page in tiles, "Acces de pe telefon" in stays, any("accesul de pe telefon" in i["answer"] for i in faq)
    w.check("сервер с бронями: плитка, перечень и справка называют раздел", await named(boss), (True, True, True))
    w.check("из сети страница открывается, подключить нельзя", ((await call("GET", page, LAN, boss))[0],
            (await call("POST", "/api/settings/phones/link", LAN, boss, {"uid": "u1"}))[::2]), (200, (403, L45)))
    every = [("GET", "/api/settings/phones", None), *closed]

    async def doors() -> tuple:
        return (await call("GET", page, DESK, boss))[0], [(await call(m, path, DESK, boss, js))[0] for m, path, js in every]
    w.ap._rez["on"] = False
    w.check("без броней: ни плитки, ни слова", await named(boss), (False, False, False))
    w.check("без броней: закрыты и страница, и каждый адрес", await doors(), (303, [404] * len(every)))
    w.check("без броней не директору — прежний отказ", (await call("GET", "/api/settings/phones", DESK, desk))[::2], (403, L47))
    w.check("ни один закрытый адрес ничего не сделал", (w.stand.names(), w.ap.window()), ([], None))
    w.check("перевод приёма открыт и без броней, слова — только о заявках", (await call("POST", here, DESK, boss, {}))[:2], (200, "cereri_here"))
    w.ap._rez["on"] = True

    st, _c, _t, d = await call("GET", "/api/settings/phones", DESK, boss)
    w.check("приём здесь, ссылка в кабинет есть", (d["elsewhere"], d["account"].startswith("/cont/")), (None, True))
    w.check("слова о телефонах не называют пакет: опция есть у любого",
            [k for k, v in messages.MSG_BANNER.items() if k.startswith("phone_") and any(t in v[1] for t in ("Basic", "Plus", "Premium"))], [])
    w.check("модель экрана", (st, d["remote"], [(p["name"], p["gata"], p["why"]) for p in d["people"]], d["max"], d["n"]),
            (200, None, [("Dir Popa", True, ""), ("Ana", True, ""), ("Med", False, api.NO_DOCTOR)], 5, 0))
    yes = {"uid": "u2", "ack": d["ack"]}
    link = lambda js: call("POST", "/api/settings/phones/link", DESK, boss, js)  # noqa: E731
    w.check("без отметки условий кода нет", [(await link(js))[:2] for js in ({"uid": "u2"}, {"uid": "u2", "ack": True}, {"uid": "u2", "ack": "01.01.2020"})],
            [(422, "phone_ack")] * 3)
    w.check("копии на сервере ещё нет — не подключить", (await link(yes))[:3], (409, "phone_prima", "Telefoanele se leagă după ce se trimite prima copie"))
    w.check("до сервера не дошло, в летописи ничего", (w.stand.names(), w.ap.window(), await w.said()), ([], None, []))
    real = api.app_copy.status
    api.app_copy.status = lambda: {**real(), "on": True, "stare": "la_zi"}      # копия — в сцене `copie`
    st, _c, _t, d = await link(yes)
    w.check("что условия отмечены — в летописи, с датой текста", await w.said(), [f"Condițiile pentru telefon, confirmate: Ana (textul din {yes['ack']})"])
    p = Phone(w.stand, w.ap._pair.lid)
    w.check("окно открыто", (st, d["window"]["code"], d["window"]["role_label"]), (200, p.k["code"], "Recepție"))
    p.send()
    await w.loop.tick()
    p.show()
    await w.loop.tick()
    win = (await call("GET", "/api/settings/phones/link", DESK, boss))[3]["window"]
    w.check("цифры в опросе окна", (win["cod"], win["state"]), (p.cod(), "compare"))
    w.check("пока всё идёт — причины нет", win["notice"], None)
    w.stand.mode = "down"
    await w.loop.tick()
    win = (await call("GET", "/api/settings/phones/link", DESK, boss))[3]["window"]
    w.check("сети нет: окно живо, причина словами", (win["state"], win["notice"]["text"]),
            ("compare", messages.MSG_BANNER["license_request_offline"][1]))
    w.stand.mode = "ok"
    await w.loop.tick()
    p.yes()
    w.check("кривое «Da» — отказ", [(await call("POST", "/api/settings/phones/link/end", DESK, boss, js))[1]
                                   for js in ({"id": win["id"], "yes": "true"}, {"id": win["id"]}, {"yes": True}, {})], [w.ap.GONE] * 4)
    got = await call("POST", "/api/settings/phones/link/end", DESK, boss, {"id": win["id"], "yes": True})
    w.check("«Da»", (got[0], got[2], [(x["name"], len(x["phones"])) for x in got[3]["people"]], got[3]["n"]),
            (200, "Telefonul a fost legat", [("Dir Popa", 0), ("Ana", 1), ("Med", 0)], 1))
    w.stand.rez["max"] = 1
    await w.loop.tick()
    w.check("мест нет — словами", (await link({**yes, "uid": "u1"}))[:3], (409, "phone_limit", "Locurile sunt ocupate: opriți întâi accesul cuiva."))
    got = await call("POST", "/api/settings/users/u2/delete", DESK, boss, {})
    w.check("удалили учётку — телефон погас тем же запросом", (got[1], [x[1] for x in await w.phones()]), ("ok_user_del", [True]))
    d = (await call("GET", "/api/settings/phones", DESK, boss))[3]
    w.check("телефон ушедшего человека виден отдельно", ([p["name"] for p in d["people"]], [(p["name"], p["state"][:3]) for p in d["others"]]),
            (["Dir Popa", "Med"], [("Ana", "off")]))
    w.check("перевод приёма", (await call("POST", here, DESK, boss))[:2], (200, "app_here"))
    w.stand.rez = {"on": True, "roles": ["director"], "max": 5}
    await w.loop.tick()
    left = await w.linked("u1")
    w.stand.rez = {"on": False, "roles": [], "max": 0}
    await w.loop.tick()
    st, _c, _t, d = await call("GET", "/api/settings/phones", DESK, boss)
    w.check("сервер брони закрыл, телефон остался: страница и список есть", ((await call("GET", page, DESK, boss))[0], st,
            [p["id"] for o in d["people"] for p in o["phones"] if not p["off"]], await named(boss)), (200, 200, [left], (True, True, True)))
    w.check("новый там не подключить", (await link({**yes, "uid": "u1"}))[0], 503)
    got = await call("POST", f"/api/settings/phones/{left}/off", DESK, boss)
    w.check("убрать можно", (got[0], [x[1] for x in await w.phones()]), (200, [True, True]))
    w.check("убрали последний — раздел закрылся", await doors(), (303, [404] * len(every)))
    w.stand.mode = "down"
    w.check("сервер не ответил", (await call("POST", here, DESK, boss))[:2], (503, "license_request_offline"))


async def _s_sees(w: World) -> None:
    """«Ce va vedea»: слова экрана — из прав, по которым телефону дадут ключи."""
    await w.up()
    from app import engine as eng
    from app.modules.settings import phones as api
    MONEY, DEBT, ALL, OWN = "Banii încasați pe zi", "Fișele și datoria pacientului", "Programările tuturor medicilor", "Doar programările sale"
    got = {r: api.sees({"id": "x", "role": r, "doctor_id": next(iter(eng.DOCTORS))}) for r in ("director", "receptie", "medic")}
    w.check("касса — только директору", {r: (MONEY in y, MONEY in n) for r, (y, n) in got.items()},
            {"director": (True, False), "receptie": (False, True), "medic": (False, True)})
    w.check("долг — не врачу", {r: (DEBT in y, "Datoria pacientului" in n) for r, (y, n) in got.items()},
            {"director": (True, False), "receptie": (True, False), "medic": (False, True)})
    w.check("врач — только свой журнал", {r: (ALL in y, OWN in y, "Jurnalul altor medici" in n) for r, (y, n) in got.items()},
            {"director": (True, False, False), "receptie": (True, False, False), "medic": (False, True, True)})
    w.check("снимков, IDNP и адреса — никому", [{"IDNP-ul și adresa", "Radiografiile și documentele"} <= set(n) for _y, n in got.values()], [True] * 3)
    w.check("одно и то же не стоит в обоих списках", [set(y) & set(n) for y, n in got.values()], [set()] * 3)


def _copy_world(d: pathlib.Path):
    """Мир с двойником хранилища; импорт здесь: `test_copie` сам стоит на этом модуле."""
    import test_copie as tcop

    class CopyWorld(tcop.World, World):
        pass
    w = CopyWorld(d)
    w.stand.rez, w.stand.places = {"on": True, "roles": ["director", "receptie", "medic"], "max": 3}, 3
    return w


async def _missed(w, copy) -> None:
    """Не собралось взаправду — экран называет вид без имён и кодов; починили — строка уходит сама; фиши считаются отдельно."""
    from app.core import app_copy
    from app.core.app_cards_fisa import index
    from test_copie_cereri import _add
    run, val = w.db._execute, w.db._fetchval
    aid = await w.appt("Proba Lipsa", 2)
    pid = await val("SELECT patient_id FROM appointments WHERE id = ?", aid)
    await w.db.add_payment(pid, 300, "numerar", "")
    cid = await _add(w)
    await w.drain()

    async def said() -> tuple:
        c = await copy()
        return c["missing"], c["failed"]
    w.check("всё собралось — сказать нечего", await said(), ([], 0))
    name = w.eng.CLINIC_NAME

    async def rename(to: str) -> None:
        w.eng.CLINIC_NAME = to
        w.eng.CLINIC_REV += 2

    async def sql(*a) -> None:
        await run(*a)
    # значение, которое база держит, а карточка собрать не может
    breaks = {
        "zi": (lambda: sql("UPDATE appointments SET waiting_at = 'stricat' WHERE id = ?", aid),
               lambda: sql("UPDATE appointments SET waiting_at = NULL WHERE id = ?", aid)),
        "cereri": (lambda: sql("UPDATE cereri SET at = 'stricat' WHERE id = ?", cid),
                   lambda: sql("UPDATE cereri SET at = ? WHERE id = ?", datetime.now(timezone.utc).isoformat(timespec="seconds"), cid)),
        "bani": (lambda: sql("UPDATE payments SET method = X'FF' WHERE patient_id = ?", pid),
                 lambda: sql("UPDATE payments SET method = 'numerar' WHERE patient_id = ?", pid)),
        "clinica": (lambda: rename("Clinica \ud800"), lambda: rename(name)),
    }
    got, back = {}, {}
    for kind, (spoil, heal) in breaks.items():
        await spoil()
        await w.drain()
        got[kind] = (await said())[0], sorted({x.split("|")[0] for x in app_copy.status()["nu_s_au_strans"]} - {"fisa", "cont"})
        await heal()
        await w.drain()
        back[kind] = await said()
    w.check("испорчено в базе или профиле — экран называет вид", got, {k: ([k], [k]) for k in breaks})
    w.check("починили — строка ушла сама", back, dict.fromkeys(breaks, ([], 0)))

    index.pregateste = lambda *_a: 1 // 0
    await run("UPDATE patients SET name = 'Proba Alta' WHERE id = ?", pid)
    await w.drain()
    w.check("указатель поиска", await said(), (["idx"], 0))
    del index.pregateste

    async def again() -> None:
        for where in (app_copy._bad, app_copy._lost):
            for k, x in where.items():
                where[k] = (x[0], 0.0) if isinstance(x, tuple) else 0.0
        await w.drain()
    await again()
    w.check("и он починился", await said(), ([], 0))

    marks = {"a": ("zi", "zi", lambda: run("UPDATE appointments SET comment = 'x' WHERE id = ?", aid)),
             "q": ("cereri", "cereri", lambda: run("UPDATE cereri SET motiv = 'consult' WHERE id = ?", cid)),
             "m": ("bani", "bani", lambda: run("UPDATE payments SET amount_mdl = 400 WHERE patient_id = ?", pid)),
             "p": ("fisa", "alte", lambda: run("UPDATE patients SET name = 'Proba Noua' WHERE id = ?", pid)),
             w.cards.PROFIL: ("clinica", "clinica", lambda: rename(name))}
    got = {}
    for mark, (vid, _word, touch) in marks.items():
        good = w.cards.KINDS[vid]

        def torn(con, k, v, good=good, mark=mark):
            if k == mark:
                raise ValueError("Proba Rupt")
            return good.plan(con, k, v)
        w.cards.kind(vid, good.build, good.tables, torn, good.rank, good.fel)
        await touch()
        await w.drain()
        got[mark] = await said()
        w.cards.KINDS[vid] = good
        await again()
    w.check("сорвался разбор правки — названо и это", got, {m: ([word], 0) for m, (_v, word, _t) in marks.items()})
    w.check("и после него экран чист", await said(), ([], 0))

    await run("INSERT INTO bridges(patient_id, teeth, material, created_at) VALUES(?, 'stricat', 'x', ?)", pid, "2026-01-01T08:00:00+00:00")
    await w.drain()
    w.check("фиша — своим числом, не этой строкой", await said(), ([], 1))
    await run("UPDATE appointments SET waiting_at = 'stricat' WHERE id = ?", aid)
    await w.drain()
    w.check("вместе — обе", await said(), (["zi"], 1))
    await run("DELETE FROM bridges")
    await run("UPDATE appointments SET waiting_at = NULL WHERE id = ?", aid)
    await w.drain()
    w.check("починили обе", await said(), ([], 0))


async def _s_copie(w) -> None:
    """Раздел целиком: включили, первая отправка, связь людей, ключи по вопросу, откат файла, выключили — на сервере пусто."""
    from starlette.requests import Request

    from app.modules.settings import phones as api
    await w.staffed()
    w.auth.save_user("u3", name="Med", role="medic", doctor_id=next(iter(w.eng.DOCTORS)))
    boss = w.auth.find_user("u1")
    api.current_user, api.api_guard = lambda _r: boss, lambda _r: None

    async def do(fn, js=None, **kw) -> tuple:
        raw = json.dumps(js).encode()

        async def receive():
            return {"type": "http.request", "body": raw, "more_body": False}
        r = Request({"type": "http", "method": "POST", "path": "/", "query_string": b"", "client": (DESK, 1),
                     "headers": [(b"content-type", b"application/json")]}, receive)
        got = json.loads((await fn(r, **kw)).body)
        return got["code"], got["text"], got.get("data") or {}

    async def copy() -> dict:
        return (await do(api.api_phones))[2]["copy"]
    ack = {"ack": api.ACK_DATE}
    await w.appt("Proba Unu", 1)
    await w.appt("Proba Doi", 1, 12)
    w.check("выключена: слов об отказе нет", [(await copy())[k] for k in ("on", "stare", "notice", "at")], [False, "oprita", None, None])
    w.check("ключи выключенной копии не меняют", (await do(api.api_copy_keys, {"yes": True}))[0], "copie_oprita")
    code, text, d = await do(api.api_copy_switch, {"on": True})
    w.check("включили — идёт первая отправка", (code, text, d["copy"]["on"], d["copy"]["stare"]), ("copie_pornita", "Copia s-a pornit", True, "prima"))
    w.check("телефон — после первой копии", (await do(api.api_phone_link, {"uid": "u1", **ack}))[0], "phone_prima")
    w.check("проверять нечего, пока идёт первая", (await do(api.api_copy_check))[0], "copie_nu_verifica")
    await w.drain()
    c = await copy()
    w.check("ушла: когда и сколько", (c["stare"], c["at"] is not None and re.fullmatch(r"\d\d\.\d\d\.\d{4} \d\d:\d\d", f"{c['at']['zi']} {c['at']['ora']}") is not None,
                                     c["fise"], c["total"], c["notice"]), ("la_zi", True, 2, 2, None))
    late = [(await copy())["late"]]
    w.stand.mode = "down"
    await w.loop.tick()
    late.append((await copy())["late"])
    w.stand.mode = "ok"
    await w.loop.tick()
    w.check("связи нет — «la zi» экран не говорит", (late, (await copy())["late"]), ([False, True], False))
    w.check("проверить копию", (await do(api.api_copy_check))[0], "copie_se_verifica")
    await w.drain()
    await _missed(w, copy)

    async def tie(uid: str, who: str) -> str:
        got = await do(api.api_phone_link, {"uid": uid, **ack})
        if "window" not in got[2]:
            raise AssertionError(f"окно не открылось: {got[:2]}")
        p = Phone(w.stand, w.ap._pair.lid, pk=KEYS[who]["pk"])
        p.send()
        await w.loop.tick()
        p.show()
        await w.loop.tick()
        p.yes()
        w.check(f"{uid} подключён", (await do(api.api_phone_link_end, {"id": w.ap.window()["id"], "yes": True}))[0], "phone_linked")
        await w.drain()
        return p.k["phone"]
    tels = [await tie(u, k) for u, k in (("u1", "phone"), ("u2", "stranger"), ("u3", "clinic2"))]

    async def alive() -> list[str]:
        return sorted(r["uid"] for r in await w.db.app_phone_rows() if r["off_at"] is None)
    root = lambda: json.loads((w.d / "app-copy.json").read_text(encoding="utf-8"))["r"]  # noqa: E731
    was, gen = root(), w.keys.gen()
    w.check("без ответа на вопрос ключи прежние", ([(await do(api.api_copy_keys, js))[0] for js in ({}, {"yes": "da"}, {"yes": False})], root() == was, w.keys.gen()),
            (["bad_set"] * 3, True, gen))
    code, text, d = await do(api.api_copy_keys, {"yes": True})
    w.check("«Schimbă cheile»: корень новый, летопись", (code, root() == was, w.keys.gen() > gen, (await w.said())[-1]),
            ("copie_chei", False, True, "Cheile copiei au fost schimbate"))
    await w.drain()
    w.check("копия ушла заново, телефоны подключены", ((await copy())["stare"], await alive(), len(w.stand.lay) > 0), ("la_zi", ["u1", "u2", "u3"], True))

    file = w.d / "app-copy.json"
    image = file.read_bytes()
    await do(api.api_copy_keys, {"yes": True})
    await w.drain()
    await w.down()
    file.write_bytes(image)
    await w.up()
    await w.loop.tick()
    await w.loop.tick()
    c = await copy()
    w.check("файл ключей откатили — A32 и «Schimbă cheile» первой", (c["on"], c["stale"], c["notice"] and c["notice"]["text"]),
            (True, True, "Cheile copiei de pe acest calculator sunt vechi. Copia s-a oprit."))
    w.check("и телефон сейчас не подключить", (await do(api.api_phone_link, {"uid": "u1", **ack}))[0], "stale_g")
    await do(api.api_copy_keys, {"yes": True})
    await w.drain()
    c = await copy()
    w.check("сменили — копия снова уходит, телефоны подключены", (c["stare"], c["stale"], c["notice"], await alive()), ("la_zi", False, None, ["u1", "u2", "u3"]))

    code, text, d = await do(api.api_phone_off, pid=tels[1])
    w.check("«Oprește telefonul»", (code, text, d["n"]), ("phone_out", "Telefonul a fost oprit", 2))
    await w.drain()
    was = w.keys.gen()
    w.check("«Pierdut sau furat» меняет ключи и у отключённого", ((await do(api.api_phone_lost, pid=tels[1]))[0], w.keys.gen() > was), ("phone_out", True))
    await w.drain()
    om = next(o["om"] for o in d["people"] if o["uid"] == "u3")
    code, text, d = await do(api.api_person_off, om=om)
    w.check("«Oprește accesul»", (code, text, await alive()), ("phone_person_out", "Accesul a fost oprit", ["u1"]))
    w.check("человека уже нет", (await do(api.api_person_off, om=om))[0], "phone_gone")
    await w.drain()
    w.check("кривой выбор «кто остаётся»", [(await do(api.api_phones_keep, js))[0] for js in ({}, {"om": "x"}, {"om": [1]}, {"om": ["o_strain"]})], ["phone_keep_bad"] * 4)
    w.check("«Oprește toate telefoanele»", ((await do(api.api_phones_all_off))[:2], await alive()), (("phone_all_out", "Toate telefoanele au fost oprite"), []))
    await w.drain()

    code, text, d = await do(api.api_copy_switch, {"on": False})
    w.check("выключили — стирается, и это сказано", (code, text, d["copy"]["on"], d["copy"]["stare"]), ("copie_se_sterge", "Copia se șterge de pe server", False, "se_sterge"))
    await w.loop.tick()
    c = await copy()
    w.check("сервер погасил, а файл ещё не стёр — «se șterge», без времени", (c["stare"], c["erased"], c["left"]), ("se_sterge", None, False))
    c = await api._copy(elsewhere=True)
    w.check("приём у другого компьютера — вечного «se șterge» нет", (c["stare"], c["erased"], c["left"]), ("oprita", None, False))
    await w.loop.tick()
    c = await copy()
    w.check("на сервере пусто, и экран говорит когда", (w.stand.lay, c["stare"], c["erased"] is not None, c["left"]), ({}, "oprita", True, False))
    w.stand.stare_mode = "no_acord"
    w.check("без согласия — слова про кабинет", (await do(api.api_copy_switch, {"on": True}))[:2],
            ("no_acord", "Mai întâi directorul acceptă acordul privind copia pe server, în contul clinicii."))
    w.stand.stare_mode = "opt_off"
    w.check("опции нет — что это и где её взять", "contul clinicii" in (await do(api.api_copy_switch, {"on": True}))[1], True)
    w.stand.stare_mode = "altceva"
    w.check("незнакомый отказ — не пустая плашка", (await do(api.api_copy_switch, {"on": True}))[0], "license_request_offline")
    w.check("«включить» ждёт да или нет", (await do(api.api_copy_switch, {"on": "da"}))[0], "bad_set")


async def _s_ecran(w) -> None:
    """Чего нет в `status()`: слова забора при выключенной копии, лежит ли она — по базе, когда стёрта, сколько фиш принято."""
    from app import paths
    from app.core import app_copy as copy

    async def said() -> tuple:
        e = await copy.ecran()
        return e["on"], e["acord"]
    copy._zis.update(on=None, acord=None)
    await w.up()
    w.check("забора не было — не знаем, а не «опции нет»", await said(), (None, None))
    await w.loop.tick()
    w.check("копия выключена, а опция и согласие известны", (copy.status()["on"], await said()), (False, (True, True)))
    await copy._seen({"copie": {"on": False, "acord": False, "stare": "oprita"}})
    w.check("и отказ в них виден до включения", await said(), (False, False))
    await copy._seen({"copie": None})
    w.check("сервер о копии промолчал — прежнее слово стоит", await said(), (False, False))

    w.check("копии нет", ((await copy.ecran())["la_server"], (await copy.ecran())["stearsa"]), (False, None))
    await w.patient("Proba Unu")
    await w.patient("Proba Doi")
    await w.on()
    e = await copy.ecran()
    w.check("принятые фиши — без указателя, денег и дней", (e["fise"], e["fise_total"], e["la_server"], copy.status()["n"] > 2), (2, 2, True, True))
    fel = next(it for it in copy._sent if it[1] == "fisa")
    was = copy._sent.pop(fel)
    e = await copy.ecran()
    w.check("не принятая фиша в счёт не идёт", (e["fise"], e["fise_total"]), (1, 2))
    copy._sent[fel] = was

    w.stand.mode = "down"
    w.check("выключили без связи", await copy.opreste("Dir Popa"), copy.STERGE)
    await w.loop.tick()
    e = await copy.ecran()
    w.check("сервер не ответил — «ещё лежит», времени стирания нет", (e["la_server"], e["stearsa"], copy.status()["stare"]), (True, None, "se_sterge"))
    copy._run["owe"] = False
    w.check("память забыла — база помнит", (copy.status()["stare"], copy.la_server()), ("oprita", True))
    copy._run["owe"] = True
    w.stand.mode = "ok"
    await w.loop.tick()
    e = await copy.ecran()
    w.check("сервер ответил «погасил», файл ещё там — лежит, времени нет", (e["la_server"], e["stearsa"], copy._run["owe"]), (True, "", False))
    await w.loop.tick()
    e = await copy.ecran()
    at = datetime.fromisoformat(e["stearsa"] or "2000-01-01T00:00:00+00:00")
    w.check("забор сказал «стёрта» — со временем", (e["la_server"], abs((datetime.now(timezone.utc) - at).total_seconds()) < 60), (False, True))
    await w.on()
    w.check("включили снова — времени стирания нет", (await copy.ecran())["stearsa"], None)
    plain = w.stand.copy_stare

    def at_once(b: dict):
        st, body = plain(b)
        return st, {**body, "stare": "oprita"} if b["stare"] == "se_sterge" else body
    w.stand.copy_stare = at_once
    await copy.opreste("Dir Popa")
    await w.loop.tick()
    e = await copy.ecran()
    w.check("сервер стёр сразу — время с первого ответа", (e["la_server"], bool(e["stearsa"])), (False, True))
    await w.on()
    w.stand.copy_stare = lambda b: (403, {"ok": False, "code": "opt_off"})
    await copy.opreste("Dir Popa")
    await w.loop.tick()
    e = await copy.ecran()
    w.check("«опции нет» в ответ на стирание — ещё не «стёрта»", (e["la_server"], e["stearsa"], copy._run["owe"]), (True, "", False))
    await copy._seen({"copie": {"on": False, "acord": True, "stare": "oprita"}})
    e = await copy.ecran()
    w.check("и не навсегда: следующий забор это решает", (e["la_server"], bool(e["stearsa"])), (False, True))
    w.stand.copy_stare = plain
    await w.on()

    real, gone = paths.db_file, w.d / "nu-exista.db"
    try:
        paths.db_file = lambda: gone
        w.check("базы не прочесть — «лежит», и пустой файл не родился", (copy.la_server(), gone.exists()), (True, False))
        gone.write_bytes(b"nu e o baza" * 200)
        w.check("файл не база — тоже «лежит»", copy.la_server(), True)
    finally:
        paths.db_file = real
    w.check("в schema_meta — только время", [r["value"] for r in await w.db._fetch("SELECT value FROM schema_meta WHERE key = 'copie_stearsa'")], [])


async def _s_citire(w) -> None:
    """Режим чтения: закрыть доступ и выключить копию можно, остальное закрыто; сервер узнаёт сразу, оплаты не ждут."""
    await w.staffed()
    w.auth.save_user("u3", name="Med", role="medic", doctor_id=next(iter(w.eng.DOCTORS)))
    w.stand.rez["max"] = 5
    boss = w.auth.find_user("u1")
    ask, _heads, _bodies = _door(w)
    root = "/api/settings/phones"

    async def post(path: str, js: dict | None = None):
        return await ask("POST", path, DESK, boss, js or {})

    async def lic(seq: int, days: int) -> None:
        """Оплачено до «сегодня + days»; льгота — ещё 14 дней."""
        now, lr = datetime.now(timezone.utc), tp.lr
        claim = dict(lr.gen.CLAIMS["valid"], seq=seq, issued_at=(now - timedelta(days=90)).strftime(lr.TS), features={},
                     valid_until=(now + timedelta(days=days)).strftime(lr.TS), grace_until=(now + timedelta(days=days + 14)).strftime(lr.TS),
                     renew={"url": w.stand.url, "token": ts.TOKEN})
        payload = lr.gen.claim_bytes(claim)
        (w.d / "license.json").write_text(lr.gen.envelope(payload, lr.gen.sign(payload, lr.gen.load_key())), encoding="utf-8")
        await w.lic.refresh()

    async def left() -> list[str]:
        return sorted(r["id"] for r in await w.db.app_phone_rows() if r["off_at"] is None)
    await w.patient("Proba Unu")
    await w.on()
    a, b, c, d = [await w.linked(u, pk=KEYS[k]["pk"]) for u, k in (("u1", "phone"), ("u1", "clinic"), ("u2", "stranger"), ("u3", "clinic2"))]
    await w.drain()
    w.check("якорь: четыре телефона и копия", (await left(), len(w.stand.lay) > 0, len(await w.triggers()) > 0), (sorted([a, b, c, d]), True, True))

    await lic(6, -40)
    await w.loop.tick()
    model = (await ask("GET", root, DESK, boss))[3]
    w.check("экран знает о режиме чтения", (w.lic.current().state, model["readonly"], model["copy"]["on"], model["copy"]["late"]), ("readonly", True, True, True))
    w.stand.calls.clear()
    states, puts, gen = len(w.stand.states), len(w.stand.puts), w.keys.gen()
    shut = [("/copy/check", {}), ("/copy/keys", {"yes": True}), ("/link", {"uid": "u1", "ack": model["ack"]}), ("/link/end", {"id": "x", "yes": True}),
            ("/keep", {"om": []})]
    w.check("остальное закрыто", [(await post(root + p, js))[:2] for p, js in shut] + [(await post("/api/settings/app-here"))[:2]],
            [(423, "license_readonly")] * 6)
    w.check("и ничего не сделало", (await left(), w.keys.gen()), (sorted([a, b, c, d]), gen))

    om = next(p["om"] for p in model["people"] if p["uid"] == "u3")
    got = await post(f"{root}/{a}/lost")
    w.check("«Pierdut sau furat» закрывает телефон", (got[0], got[1], await left()), (200, "phone_out", sorted([b, c, d])))
    got = await post(f"{root}/{c}/off")
    w.check("«Oprește telefonul»", (got[0], got[1], await left()), (200, "phone_out", sorted([b, d])))
    got = await post(f"{root}/person/{om}/off")
    w.check("«Oprește accesul»", (got[0], got[1], await left()), (200, "phone_person_out", [b]))
    got = await post(f"{root}/all-off")
    w.check("«Oprește toate telefoanele»", (got[0], got[1], await left()), (200, "phone_all_out", []))
    got = await post(root + "/copy", {"on": False})
    w.check("копия выключена, и сказано, что она стирается с сервера, без слов об оплате", (got[0], got[1], got[2], got[3]["copy"]["on"], got[3]["copy"]["stare"], got[3]["copy"]["erased"]),
            (200, "copie_se_sterge", "Copia se șterge de pe server", False, "se_sterge", None))
    w.check("триггеров нет, а что копия на сервере, база помнит", (await w.triggers(), await w.db.copy_get(w.db.COPY_HERE), w.keys.pornita()), ([], "1", False))
    phones = lambda m: sorted((p["id"], p["state"]) for p in [*m["others"], *(p for o in m["people"] for p in o["phones"])])      # noqa: E731
    m = (await ask("GET", root, DESK, boss))[3]
    w.check("связи ещё не было — сервер о телефонах не знает, и экран так и говорит", (phones(m), w.stand.offs), (sorted((x, "off_wait") for x in (a, b, c, d)), []))
    await w.loop.tick()
    w.check("оплаты не ждали: сервер отключил четыре телефона и стёр копию, карточек не слали",
            (sorted(w.stand.offs), [x for x, *_ in w.stand.states[states:]], w.stand.lay, len(w.stand.puts) - puts), (sorted([a, b, c, d]), ["se_sterge"], {}, 0))
    await w.loop.tick()
    m = (await ask("GET", root, DESK, boss))[3]
    w.check("директор видит это до оплаты", (m["readonly"], phones(m), m["copy"]["stare"], m["copy"]["erased"] is not None),
            (True, sorted((x, "off") for x in (a, b, c, d)), "oprita", True))
    n = len(w.stand.calls)
    await w.loop.tick()
    w.check("сделано — сервер больше не трогают", len(w.stand.calls), n)
    w.check("включить нельзя", (await post(root + "/copy", {"on": True}))[:2], (409, "license_readonly"))
    await w.down()
    await w.up()

    await lic(7, 30)
    await w.drain()
    for _ in range(3):
        await w.loop.tick()
    m = (await ask("GET", root, DESK, boss))[3]
    w.check("оплатили — копия стёрта, телефоны погашены на сервере",
            (w.stand.lay, m["readonly"], m["copy"]["stare"], m["copy"]["erased"] is not None, phones(m)),
            ({}, False, "oprita", True, sorted((x, "off") for x in (a, b, c, d))))

    await lic(8, -40)
    w.stand.calls.clear()
    states = len(w.stand.states)
    got = await post(root + "/copy", {"on": True})
    w.check("включение в режиме чтения — отказ", (got[0], got[1], got[3]["copy"]["on"]), (409, "license_readonly", False))
    w.check("после него ни триггеров, ни признака, ни COPY_HERE, ни посылки",
            (await w.triggers(), w.keys.pornita(), await w.db.copy_get(w.db.COPY_HERE), len(w.stand.states), w.stand.calls), ([], False, None, states, []))


SCENES = {"wire": _s_wire, "link": _s_link, "liar": _s_liar, "breaks": _s_breaks, "rights": _s_rights, "locuri": _s_locuri, "plan": _s_plan, "old": _s_old,
          "routes": _s_routes, "sees": _s_sees, "copie": _s_copie, "ecran": _s_ecran, "citire": _s_citire}


def _worker(name: str, d: str) -> None:
    base = pathlib.Path(d)
    ts._clinic_weekdays(base)
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
                       "DENTART_DATA_DIR": str(base), "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV})
    sys.path.insert(0, str(BOT))
    w = _copy_world(base) if name in ("copie", "ecran", "citire") else World(base)

    async def go() -> None:
        try:
            await SCENES[name](w)
        finally:
            await w.down()
    try:
        asyncio.run(go())
    finally:
        w.stand.close()
        print("RESULT " + json.dumps(w.out, ensure_ascii=False))
        sys.stdout.flush()


def _scene(name: str):
    def suite(res: Result) -> None:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_phones_"))
        try:
            p = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "worker", name, str(d)], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=180, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), "RESULT []")
            out = json.loads(line[7:])
            for label, ok, detail in out:
                res.ok(label, ok, detail)
            res.ok(f"сцена дошла до конца ({len(out)})", p.returncode == 0 and bool(out), p.stderr[-2500:])
        finally:
            _rmtree_settled(d)
    suite.__doc__ = SCENES[name].__doc__
    return suite


suite_wire, suite_link, suite_liar, suite_breaks = (_scene(n) for n in ("wire", "link", "liar", "breaks"))
suite_rights, suite_plan, suite_old, suite_routes = (_scene(n) for n in ("rights", "plan", "old", "routes"))
suite_locuri = _scene("locuri")
suite_sees, suite_copie, suite_ecran, suite_citire = (_scene(n) for n in ("sees", "copie", "ecran", "citire"))


# ---------- живая программа ----------


def suite_live(res: Result) -> None:
    """Программа целиком: цикл сам ведёт окно, лог сервера и программы без кода и чисел."""
    stand = PhoneStand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_phones_live_"))
    try:
        ts._clinic_weekdays(d)
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {})
        with Server(dir_=d, env=dict(ts.KEY_ENV)) as s:
            c = Client(s.url).login()
            res.ok("сервер ответил про брони", ts._wait(lambda: "take" in stand.ops()))
            res.check("ключа ещё нет", (d / "app-key.json").exists(), False)
            res.check("список", ts._j(c.get("/api/settings/phones"))["data"]["others"], [])
            log = ts._log(s)
        res.check("в логе нет токена", ts.TOKEN in log, False)
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_step(res: Result) -> None:
    """Шаг 18: база шага 17, обрыв до и после таблицы, повтор строк не трогает."""
    sys.path.insert(0, str(BOT))
    from app import db as appdb
    step = next(k for k, v in appdb.MIGRATIONS.items() if v is appdb.APP_PHONES_DDL)
    res.check("шаг 18 исполняется", (step, step <= appdb.SCHEMA_VERSION), (18, True))
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_phones_"))
    f = work / "dental.db"

    def run(*sql: str) -> tuple:
        con = sqlite3.connect(str(f))
        try:
            for q in sql:
                con.execute(q)
            con.commit()
        finally:
            con.close()
        with Server(dir_=work):
            pass
        con = sqlite3.connect(str(f))
        try:
            return (con.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[0],
                    con.execute("SELECT COUNT(*) FROM app_phones").fetchone()[0])
        finally:
            con.close()
    v, back = str(appdb.SCHEMA_VERSION), "UPDATE schema_meta SET value = '17' WHERE key = 'version'"
    try:
        with Server(dir_=work):
            pass
        res.check("чистая база", run(), (v, 0))
        res.check("база шага 17", run("DROP TABLE app_phones", back), (v, 0))
        res.check("таблица есть, версия не дописана: строка цела", run(
            "INSERT INTO app_phones(id, uid, role, pk, kid, linked_at) VALUES('t', 'u', 'director', 'p', 'k', '2026-12-24T08:00:00+00:00')",
            back), (v, 1))
    finally:
        _rmtree_settled(work)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        _worker(sys.argv[2], sys.argv[3])
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Telefoane\"")
        sys.exit(2)
