"""Заявки пациентов из приложения: провод, цикл с двойником сервера, отметки, запись, стирание, шаг 17."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

import test_plink as tp
import test_sms as ts
from harness import BOT, FIXTURES, PYTHON, Client, Result, Server, _rmtree_settled

WIRE = BOT / "app" / "core" / "app_wire.py"
WIRE_IMPORTS = ts.WIRE_IMPORTS | {"re", "unicodedata", "datetime"}
FIX = json.loads((FIXTURES / "app_wire.json").read_text(encoding="utf-8"))
wire = tp._load("app_wire_alone", WIRE)
NAME, TEL, KEY = "Ștefan Probă-Rară", "+37360123456", "060123456"
DIRECTOR = {"id": "u1", "role": "director", "name": "Dir"}
RECEPTIE = {"id": "u2", "role": "receptie", "name": "Ana"}
MEDIC = {"id": "u3", "role": "medic", "name": "Med"}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _z(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _id(n) -> str:
    return str(n).rjust(22, "A")


def _body(**kw) -> dict:
    return {"v": 1, "nume": NAME, "tel": TEL, "zi": (_now() + timedelta(days=4)).strftime("%Y-%m-%d"),
            "parte": "dimineata", "motiv": "durere", "a_mai_fost": False, "acord": True, "limba": "ro", "t": _z(_now()),
            **kw}


class AppStand(ts.Stand):
    """Стенд лицензий и `/v1/app/*` по § 1.2. `mode`: ok | old (404) | down; `answer_mode`: ok | down."""

    def __init__(self):
        super().__init__()
        self.mode, self.answer_mode, self.block_mode = "ok", "ok", "ok"
        self.cereri = {"visible": True, "on": True}
        self.key: dict = {}
        self.elsewhere_extra: dict = {}         # сервер прежнего выпуска раздела в отказе не называет
        self.rows: dict[str, dict] = {}
        self.calls: list[tuple] = []
        self.answers: list[tuple] = []
        self.blocked: list[tuple] = []
        self.held: set = set()
        self.page = 20
        self.phones: list[dict] = []
        stand, base_h = self, self.srv.RequestHandlerClass

        class H(base_h):
            def do_POST(self):
                if not self.path.startswith("/v1/app/"):
                    super().do_POST()
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                op, dev = self.path.rsplit("/", 1)[1], self.headers.get("X-DentPilot-Device", "")
                stand.calls.append((op, body))
                if stand.mode != "ok":
                    self._reply(*((404, {"detail": "Not Found"}) if stand.mode == "old" else (503, None)))
                    return
                self._reply(*getattr(stand, "op_" + op)(body, dev))

        self.srv.RequestHandlerClass = H

    def put(self, id: str, clinic: str = "", body: dict | None = None, *, at: datetime | None = None, **over) -> str:
        """Посылка на сервере: запечатана ключом, который он знает; `over` — подмена полей конверта."""
        from app.core import app_key as ak
        info, aad = ak.bind("cerere", clinic, self.key["kid"], id)
        plain = json.dumps(body or _body(), ensure_ascii=False).encode()
        c = ak._cipher("cerere", ak._public(self.key["pk"]), None, info)
        ct = c.seal(plain + b" " * (-len(plain) % 512), aad)
        self.rows[id] = {"st": "wait", "it": {"id": id, "kind": "cerere", "v": 1, "kid": self.key["kid"], "enc": ak.b64(c.enc),
                                              "ct": ak.b64(ct), "at": _z(at or _now()), "src": "app", **over}}
        return id

    def st(self, id: str) -> str:
        return self.rows[id]["st"] if id in self.rows else "-"

    def ops(self) -> list[str]:
        return [op for op, _ in self.calls]

    def elsewhere(self):
        return 409, {"ok": False, "code": "key_elsewhere", "text": "", **self.elsewhere_extra}

    def op_key(self, b: dict, dev: str):
        if self.key and self.key["dev"] != dev and not b["take_over"]:
            return self.elsewhere()
        lost = [r for r in self.rows.values() if r["st"] == "wait" and r["it"]["kid"] != b["kid"]]
        for r in lost:
            r["st"] = "unread"
        self.key = {"kid": b["kid"], "pk": b["pk"], "dev": dev, "kinds": b["kinds"]}
        return 200, {"ok": True, "lost": len(lost)}

    def op_take(self, b: dict, dev: str):
        if self.key and self.key["dev"] != dev:
            return self.elsewhere()
        wait = [r["it"] for r in self.rows.values() if r["st"] == "wait"] if b["kid"] else []
        return 200, {"ok": True, "items": wait[:self.page], "more": len(wait) > self.page, "phones": self.phones,
                     "rez": {"on": False, "roles": [], "max": 0}, "cereri": self.cereri}

    def op_answer(self, b: dict, dev: str):
        if self.answer_mode == "down":
            return 503, None
        done, gone = [], []
        for a in b["items"]:
            self.answers.append((a["id"], a["st"]))
            if a["id"] in self.rows:
                self.rows[a["id"]]["st"] = a["st"]
                if a["st"] == "open":
                    self.held.discard(a["id"])
                done.append(a["id"])
            else:
                gone.append(a["id"])
        return 200, {"ok": True, "done": done, "gone": gone}

    def op_block(self, b: dict, dev: str):
        if self.block_mode == "down":
            return 503, None
        self.blocked.append((b["id"], self.st(b["id"])))
        self.held.add(b["id"])
        if self.block_mode == "lost":
            return 503, None
        return 200, {"ok": True}


# ---------- провод ----------


def suite_wire(res: Result) -> None:
    """core/app_wire.py: чистый модуль; кривые конверты и содержимое — отдельно, словом, без текста посылки."""
    if not res.ok("исходник провода нашёлся", WIRE.is_file(), str(WIRE)):
        return
    ts._pure(res, "провод приложения", WIRE, WIRE_IMPORTS)
    res.check("номера и ключ — по образцам фикстуры",
              (wire.ID_RE.pattern, wire.KID_RE.pattern), (FIX["patterns"]["id"].strip("^$"), FIX["patterns"]["kid"].strip("^$")))
    res.check("предел шифровки и ключа — из фикстуры", (wire.CT_CAP, wire.ENC_LEN),
              ({k: FIX["kinds"][k]["cap"] for k in wire.CT_CAP}, FIX["enc_len"]))
    res.check("у каждого вида забора предел есть", set(wire.KINDS) - set(wire.CT_CAP), {wire.PORUNCA})
    res.check("ключи формы — из фикстуры", (list(wire.PARTI), list(wire.MOTIVE), list(wire.SURSE)),
              (FIX["cerere"]["parte"], FIX["cerere"]["motiv"], FIX["cerere"]["src"]))
    res.check("адрес — тот же сервер, что у лицензии",
              [wire.base_of(x) for x in ("https://cloud.dentpilot.md/v1/license", "", "cloud.dentpilot.md")],
              ["https://cloud.dentpilot.md/v1/app/", "", ""])

    good = {"id": _id(1), "kind": "cerere", "v": 1, "kid": "k_0a1b2c3d4e5f", "enc": "A" * 87, "ct": "B" * 700,
            "phone": None, "at": "2026-12-24T08:00:00Z", "src": "qr", "nume": "лишнее"}
    it, why = wire._item(good, ["cerere"])
    res.check("годный конверт: поля поимённо, лишнего нет", (why, sorted(it), it["src"], it["phone"]),
              ("", ["at", "ct", "enc", "id", "kid", "kind", "phone", "src", "v"], "qr", ""))
    bad = {"не объект": 7, "чужой вид": {**good, "kind": "ore"}, "вид — список": {**good, "kind": ["cerere"]},
           "номер короткий": {**good, "id": "A"}, "номер с юникодом": {**good, "id": "٣" * 22},
           "версия true": {**good, "v": True}, "ключ чужого вида": {**good, "kid": "k_XYZ"},
           "шифровка больше предела": {**good, "ct": "B" * 2049}, "шифровка не строка": {**good, "ct": None},
           "ключ длиннее точки": {**good, "enc": "A" * 88}, "телефон с пробелом": {**good, "phone": "a b"}}
    res.check("кривой конверт — словом", {k: wire._item(v, ["cerere"])[1] for k, v in bad.items()},
              {"не объект": "shape", "чужой вид": "kind", "вид — список": "kind", "номер короткий": "id",
               "номер с юникодом": "id", "версия true": "shape", "ключ чужого вида": "shape",
               "шифровка больше предела": "shape", "шифровка не строка": "shape", "ключ длиннее точки": "shape",
               "телефон с пробелом": "shape"})
    res.check("вид без крючка — незнакомый", wire._item({**good, "kind": "rezervare"}, ["cerere"])[1], "kind")

    now = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)
    base = {**_body(), "t": "2026-12-24T08:00:00Z", "zi": "2026-12-28"}
    r, why = wire.cerere(base, now)
    res.check("годная заявка", (why, r), ("", {"nume": NAME, "tel": TEL, "zi": "2026-12-28", "parte": "dimineata",
                                              "motiv": "durere", "a_mai_fost": False, "limba": "ro"}))
    refuse = {"v": {"v": 2}, "acord": {"acord": 1}, "t": {"t": "вчера"}, "old": {"t": "2026-12-09T08:00:00Z"},
              "nume": {"nume": " \u202e\x00 "}, "tel": {"tel": "12"}}
    res.check("отказ — словом", {k: wire.cerere({**base, **v}, now) for k, v in refuse.items()},
              {k: (None, k) for k in refuse})
    res.check("типы не те — отказ, а не исключение",
              [wire.cerere({**base, k: v}, now)[1] for k, v in (("nume", ["x"]), ("tel", 60123456), ("t", 5), ("t", "2026-12-24T08:00:00"),
                                                               ("v", True), ("acord", "true"))],
              ["nume", "tel", "t", "t", "v", "acord"])
    soft = wire.cerere({**base, "zi": "2026-02-31", "parte": "noaptea", "motiv": {"a": 1}, "limba": 3, "a_mai_fost": "da"}, now)
    res.check("незнакомый день, часть дня, причина — пусто, заявка живёт",
              (soft[1], {k: soft[0][k] for k in ("zi", "parte", "motiv", "limba", "a_mai_fost")}),
              ("", {"zi": "", "parte": "", "motiv": "", "limba": "ro", "a_mai_fost": None}))
    res.check("далёкий и прошлый день — пусто",
              [wire.cerere({**base, "zi": z}, now)[0]["zi"] for z in ("9999-12-31", "2020-01-01", "0001-01-01", "٢٠٢٦-12-28")], [""] * 4)
    res.check("имя: одна строка, без управляющих и разворота, не длиннее 80",
              (wire.cerere({**base, "nume": "Ana\n\x07 \u202eMaria\u200b"}, now)[0]["nume"],
               len(wire.cerere({**base, "nume": "Я" * 5000}, now)[0]["nume"])), ("Ana Maria", 80))
    res.check("телефон — только цифры и плюс",
              [wire.cerere({**base, "tel": t}, now)[0]["tel"] for t in ("+373 (60) 12-34-56", "060 123 456")], [TEL, KEY])
    res.check("номер с невидимыми знаками, неразрывными пробелами и дефисами — тот же",
              [wire.cerere({**base, "tel": t}, now)[0]["tel"] for t in ("\u202a+373 60 123 456\u202c", "060\u2011123\u2011456",
                                                                       "060\u00a0123\u202f456", "\u2066060\u2212123\u2013456\u2069")],
              [TEL, KEY, KEY, KEY])
    res.check("телефон чужими цифрами или с буквами — отказ",
              [wire.cerere({**base, "tel": t}, now)[1] for t in ("٠٦٠١٢٣٤٥٦", "060123456 <b>", "+" + "1" * 16)], ["tel"] * 3)
    parts = wire.batches([{"id": _id(i), "st": "open"} for i in range(120)])
    res.check("ответы — пачками по 50", [len(p) for p in parts], [50, 50, 20])
    big = wire.batches([{"id": _id(i), "res": "x", "enc": "A" * 87, "ct": "B" * 2000} for i in range(50)])
    res.ok("и не больше предела тела", len(big) > 1 and sum(map(len, big)) == 50
           and all(len(wire._pack({"items": p})) <= wire.BODY_MAX for p in big), repr([len(p) for p in big]))

    stand = AppStand()
    try:
        base_url = wire.base_of(stand.url)
        stand.mode = "old"
        res.check("сервер прежнего выпуска — absent", wire.take(base_url, "t", "", ["cerere"]), (wire.ABSENT, {}))
        stand.mode = "down"
        res.check("сервер лежит — offline", wire.take(base_url, "t", "", ["cerere"]), (wire.OFFLINE, {}))
        res.check("некому ответить — offline", wire.take("http://127.0.0.1:9/v1/app/", "t", "", ["cerere"], timeout=1)[0], wire.OFFLINE)
        stand.mode = "ok"
        for name, reply in {"items не список": {"ok": True, "items": {"a": 1}, "phones": 7, "rez": [], "cereri": "da"},
                            "пустой ответ": {"ok": True}}.items():
            stand.op_take = lambda b, dev, reply=reply: (200, reply)
            out, body = wire.take(base_url, "t", "k_0a1b2c3d4e5f", ["cerere"])
            res.check(f"{name}: разобран без исключения", (out, body["items"], body["more"], body["phones"], body["cereri"]),
                      (wire.OK, [], False, [], None))
        stand.op_take = lambda b, dev: (200, {"ok": True, "items": [good, good, bad["номер короткий"], {**good, "id": _id(2), "ct": "?"}]})
        _, body = wire.take(base_url, "t", "k_0a1b2c3d4e5f", ["cerere"])
        res.check("повтор в одном ответе — одна посылка; кривые названы", ([i["id"] for i in body["items"]], body["odd"]),
                  ([_id(1)], [{"why": "id", "kind": "cerere", "id": ""}, {"why": "shape", "kind": "cerere", "id": _id(2)}]))
        stand.op_take = lambda b, dev: (409, {"ok": False, "code": "Ștefan 060123456", "text": NAME})
        res.check("код сервера — только словом", wire.take(base_url, "t", "", ["cerere"]), (wire.DENIED, {"code": "other"}))
        stand.op_take = lambda b, dev: (200, {"ok": True, "items": [], "pad": "x" * (wire.MAX_REPLY + 10)})
        res.check("ответ больше предела — offline", wire.take(base_url, "t", "", ["cerere"])[0], wire.OFFLINE)
        stand.op_answer = lambda b, dev: (200, {"ok": True, "done": [_id(1), _id(9), 5, None], "gone": {"a": 1}})
        res.check("done — только то, что спрашивали", wire.answer(base_url, "t", [{"id": _id(1), "st": "open"}]),
                  (wire.OK, {"done": {_id(1)}, "gone": set()}))
    finally:
        stand.close()


# ---------- сцены: настоящие модули программы и двойник сервера в отдельном процессе ----------


class _Log(logging.Handler):
    def __init__(self):
        super().__init__()
        self.said: list[str] = []

    def emit(self, rec):
        self.said.append(self.format(rec))


class World:
    """База, лицензия и модули программы в папке `d`; перезапуск — `down` и `up`."""

    def __init__(self, d: pathlib.Path):
        self.d, self.out, self.stand = d, [], AppStand()
        self.log = _Log()
        logging.getLogger().addHandler(self.log)
        tp._license(d, {"url": self.stand.url, "token": ts.TOKEN}, {})
        self.key_file = d / "app-key.json"

    def check(self, label, got, want) -> None:
        self.out.append([label, got == want, f"получено {got!r}, ожидалось {want!r}"])

    async def up(self) -> None:
        from app import db
        from app.core import app_key, app_loop, cereri
        from app.core import license as lic
        self.db, self.loop, self.cereri, self.lic, self.ak = db, app_loop, cereri, lic, app_key
        self.key_file = self.d / app_key.NAME
        app_loop._run.update(outcome="", elsewhere=False, told=None, wait=app_loop.IDLE)
        app_loop._seen.update(known=False, visible=False, on=False)
        app_loop._lost.update(kid="", n=0, at=None)
        cereri._run["tidy"] = None
        await db.init([])
        await lic.startup()
        self.clinic = lic.current().claim.clinic_id
        cereri.attach()
        await cereri.startup()
        await app_loop.startup()

    async def down(self) -> None:
        await self.db.close()

    async def ready(self) -> None:
        """Ключ объявлен, заявки включены."""
        await self.up()
        self.check("проход с новым ключом", await self.loop.tick(), "ok")

    def put(self, n, body=None, **kw) -> str:
        return self.stand.put(_id(n), self.clinic, body, **kw)

    async def rows(self) -> list[tuple]:
        return [(r["id"][-1], r["state"], r["sent"]) for r in await self.db._fetch("SELECT * FROM cereri ORDER BY id")]

    async def rev(self, id: str) -> int:
        return (await self.db.cerere_get(id))["rev"]


async def _s_old(w: World) -> None:
    from app.core import notices
    w.stand.mode = "old"
    await w.up()
    w.check("прежний сервер", (await w.loop.tick(), w.loop._run["wait"]), ("absent", 3600.0))
    w.check("ключ не рождён, следа в базе нет", (w.key_file.exists(), await w.db.get_meta(w.loop.META_SEEN)), (False, None))
    w.check("в логе тишина", [x for x in w.log.said if x.startswith("app")], [])
    w.check("на экранах ничего", (w.cereri.menu(), w.loop.status()["known"]), (None, False))
    await notices.refresh()
    b = notices.bell(DIRECTOR)
    w.check("в колокольчике ни строки, ни слова", ([x["id"] for x in b["items"] if x["id"].startswith("cerere:")],
                                                  "cererile de programare" in b["empty"]), ([], False))
    w.check("спросили один раз", w.stand.ops(), ["take"])
    w.stand.mode = "down"
    w.check("сервер лежит: пауза обычная, ключа нет", (await w.loop.tick(), w.loop._run["wait"], w.key_file.exists()),
            ("offline", 60.0, False))
    w.stand.mode = "ok"
    await w.loop.tick()
    w.stand.mode = "old"
    w.check("знакомый сервер на минуту ответил 404 — пауза обычная", (await w.loop.tick(), w.loop._run["wait"]), ("absent", 60.0))


async def _s_first(w: World) -> None:
    w.stand.cereri = {"visible": True, "on": False}
    await w.up()
    w.check("заявки выключены: ключ не нужен", (await w.loop.tick(), w.key_file.exists(), w.stand.ops(), w.loop._run["wait"]),
            ("ok", False, ["take"], 60.0))
    w.check("раздел уже виден, новых нет", w.cereri.menu(), 0)
    w.check("без ключа просят пустым номером", w.stand.calls[0][1], {"kid": "", "kinds": ["cerere"]})
    w.stand.cereri = {"visible": True, "on": True}
    w.stand.calls.clear()
    w.check("включили: ключ родился и объявлен тем же проходом", (await w.loop.tick(), w.stand.ops(), w.loop._run["wait"]),
            ("ok", ["take", "key", "take"], 20.0))
    w.check("виды — только с крючком, без перевода", (w.stand.key["kinds"], w.stand.calls[1][1]["take_over"]), (["cerere"], False))
    a = w.put(1)
    await w.loop.tick()
    w.check("заявка в базе и подтверждена", (await w.rows(), w.stand.st(a)), ([("1", "noua", "open")], "open"))
    r = await w.db.cerere_get(a)
    w.check("поля заявки", (r["nume"], r["tel"], r["tel_key"], r["parte"], r["motiv"], r["a_mai_fost"], r["src"]),
            (NAME, TEL, KEY, "dimineata", "durere", 0, "app"))
    w.stand.calls.clear()
    await w.loop.tick()
    w.check("дальше — одно обращение за проход", w.stand.ops(), ["take"])
    kid = w.stand.key["kid"]
    await w.down()
    await w.up()
    w.check("после перезапуска раздел виден до первого запроса", (w.cereri.menu(), w.loop.status()["on"]), (1, True))
    w.stand.calls.clear()
    await w.loop.tick()
    w.check("ключ прежний, объявлен заново", (w.stand.ops(), w.stand.key["kid"]), (["key", "take"], kid))
    w.stand.key = {}
    w.stand.op_take = lambda b, dev: (409, {"ok": False, "code": "key_unknown"})
    w.check("сервер забыл ключ", await w.loop.tick(), "key_unknown")
    del w.stand.op_take
    await w.loop.tick()
    w.check("объявлен снова сам", w.stand.key["kid"], kid)


async def _s_order(w: World) -> None:
    await w.ready()
    a = w.put(1)
    w.stand.answer_mode = "down"
    await w.loop.tick()
    w.check("ответ не дошёл: заявка уже в базе", (await w.rows(), w.stand.st(a)), ([("1", "noua", "")], "wait"))
    await w.down()
    await w.up()
    w.stand.answer_mode = "ok"
    await w.loop.tick()
    w.check("после обрыва та же посылка — без двойника", (await w.rows(), w.stand.st(a)), ([("1", "noua", "open")], "open"))
    w.stand.rows[a]["st"] = "wait"
    w.stand.answers.clear()
    await w.loop.tick()
    w.check("сервер прислал подтверждённую ещё раз — ответ повторён, строка одна", (await w.rows(), w.stand.answers),
            ([("1", "noua", "open")], [(a, "open")]))
    await w.db._execute("CREATE TRIGGER t_bad BEFORE INSERT ON cereri WHEN NEW.nume = 'Strica' "
                        "BEGIN SELECT RAISE(ABORT, 'Strica 060999888'); END")
    b, c = w.put(2, _body(nume="Strica")), w.put(3)
    w.stand.answers.clear()
    await w.loop.tick()
    w.check("запись не удалась: ответа нет, соседняя принята", (w.stand.st(b), w.stand.st(c), w.stand.answers), ("wait", "open", [(c, "open")]))
    w.check("в логе — вид ошибки без текста", [x for x in w.log.said if "Strica" in x or "060999888" in x], [])
    await w.db._execute("DROP TRIGGER t_bad")
    await w.loop.tick()
    w.check("в следующий проход принята", w.stand.st(b), "open")
    d = w.put(4)
    w.stand.op_answer = lambda body, dev: (200, {"ok": True, "done": [], "gone": [x["id"] for x in body["items"]]})
    await w.loop.tick()
    w.stand.calls.clear()
    del w.stand.rows[d]
    await w.loop.tick()
    w.check("gone — доставлено, повтора нет", ((await w.rows())[-1], w.stand.ops()), (("4", "noua", "gone"), ["take"]))
    del w.stand.op_answer
    w.check("и дальше она живёт как обычная", await w.cereri.mark(d, await w.rev(d), "refuzat", "Ana"), "ok_recall")
    w.stand.calls.clear()
    await w.loop.tick()
    w.check("закрытие стёртой строки серверу не шлётся", w.stand.ops(), ["take"])
    w.stand.page = 2
    for n in range(5, 10):
        w.put(n)
    w.stand.calls.clear()
    await w.loop.tick()
    w.check("more: добрано тем же проходом", (len(await w.rows()), w.stand.ops().count("take")), (9, 3))
    w.stand.answer_mode = "down"
    w.put(0)
    w.put("B")
    w.put("C")
    w.stand.calls.clear()
    await w.loop.tick()
    w.check("сервер не двигается — по кругу не ходим", w.stand.ops().count("take"), 1)


async def _s_bad(w: World) -> None:
    await w.ready()
    ids = [w.put(1, _body(acord=False)), w.put(2, _body(tel="abc")), w.put(3, ct="A" * 700), w.put(4, v=2),
           w.put(5, enc="B" * 87), w.put(6, ct="?"), w.put(7, _body(v=9)), w.put(8, {"v": 1, "nume": NAME})]
    good = w.put(9)
    w.stand.rows["чужой"] = {"st": "wait", "it": {**w.stand.rows[good]["it"], "id": _id("Z"), "kind": "ore"}}
    await w.loop.tick()
    w.check("кривые — unread, годная принята", ([w.stand.st(i) for i in ids], w.stand.st(good), await w.rows()),
            (["unread"] * 8, "open", [("9", "noua", "open")]))
    w.check("незнакомый вид без ответа", w.stand.st("чужой"), "wait")
    text = "\n".join(w.log.said)
    w.check("в логе — ни имени, ни телефона, ни номера посылки",
            [x for x in (NAME, "Prob", TEL, KEY, "60123456", _id(1), w.stand.key["pk"][:20], ts.TOKEN) if x in text], [])
    w.check("но повод назван", ("cereri: request not accepted: acord" in text, "app: parcel not understood: kind ore" in text), (True, True))


async def _s_key(w: World) -> None:
    w.stand.key = {"kid": "k_aaaaaaaaaaaa", "pk": "x", "dev": "alt-pc", "kinds": ["cerere"]}
    await w.up()
    w.check("ключ у другого компьютера: свой не рождается", (await w.loop.tick(), w.key_file.exists(), w.loop.status()["elsewhere"]),
            ("key_elsewhere", False, True))
    w.check("сам приём не переводит", [b.get("take_over") for op, b in w.stand.calls if op == "key"], [])
    w.stand.key = {}
    await w.loop.tick()
    w.check("ключ освободился — приём пошёл", (w.loop.status()["works"], w.loop.status()["elsewhere"]), (True, False))
    mine = dict(w.stand.key)
    w.put(1)
    w.stand.key = {**mine, "kid": "k_bbbbbbbbbbbb", "dev": "alt-pc"}
    w.check("ключ увели: забора нет", (await w.loop.tick(), w.loop.status()["elsewhere"], await w.rows()), ("key_elsewhere", True, []))
    for _ in range(3):
        await w.loop.tick()
    w.check("без нажатия директора перевода нет, в логе одна строка",
            (w.stand.key["dev"], sum("key_elsewhere" in x for x in w.log.said)), ("alt-pc", 2))
    w.stand.rows[_id(1)]["it"]["kid"] = "k_bbbbbbbbbbbb"
    w.stand.mode = "down"
    w.check("перевод без связи — отказ словом, ключ на месте", (await w.loop.take_over("Dir"), w.ak.read()[1].kid), ("license_request_offline", mine["kid"]))
    w.stand.mode = "ok"
    w.check("перевод по нажатию", (await w.loop.take_over("Dir"), w.stand.key["dev"]), ("app_here", mine["dev"]))
    w.check("ключ новый: не прежний здешний и не того компьютера", w.stand.key["kid"] in (mine["kid"], "k_bbbbbbbbbbbb"), False)
    moved = w.stand.key["kid"]
    w.put(4)
    w.check("броней с телефонов нет — слова ответа и летописи только о заявках", (await w.loop.take_over("Dir", False),
            await w.db._fetchval("SELECT text FROM activity WHERE kind = 'app' ORDER BY id DESC LIMIT 1")),
            ("cereri_here", "Acest calculator primește acum cererile"))
    w.check("неприкаянные посчитаны, повтор число не удваивает",
            (w.loop.status()["lost"], await w.loop.take_over("Dir"), w.loop.status()["lost"]), (1, "app_here", 1))
    w.check("приём уже здесь: повтор ключа не меняет, ждущая заявка цела", (w.stand.key["kid"], w.stand.st(_id(4))), (moved, "wait"))
    w.check("в летописи клиники — кто", await w.db._fetchval("SELECT actor FROM activity WHERE kind = 'app' LIMIT 1"), "Dir")
    w.check("приём идёт", (await w.loop.tick(), w.loop.status()["elsewhere"], w.stand.st(_id(4))), ("ok", False, "open"))

    saved = json.loads(w.key_file.read_text(encoding="utf-8"))
    w.key_file.write_text(json.dumps({**saved, "sk": "dpapi:AAAA"}), encoding="utf-8")
    w.put(2)
    await w.loop.tick()
    w.check("ключ не расшифровался — новый, непрочитанная названа",
            (w.stand.key["kid"] != moved, w.stand.st(_id(2)), w.loop.status()["lost"]), (True, "unread", 2))
    c = w.put(3)
    await w.loop.tick()
    w.check("новые приходят как обычно", w.stand.st(c), "open")
    await w.down()
    await w.up()
    w.check("число непрочитанных переживает перезапуск", w.loop.status()["lost"], 2)
    w.loop._lost["at"] -= timedelta(days=31)
    w.check("и уходит через месяц", w.loop.status()["lost"], 0)

    read, kid = w.ak.read, w.stand.key["kid"]

    def busy():
        raise PermissionError(13, "занят")
    w.ak.read = busy
    w.stand.calls.clear()
    w.check("файл ключа занят: ждём, новый не рождается", (await w.loop.tick(), w.stand.ops()), ("key_busy", []))
    w.ak.read = read
    w.check("ключ тот же", ((await w.loop.tick()), w.ak.read()[1].kid), ("ok", kid))


async def _s_new_pc(w: World) -> None:
    """Компьютер, который заявок ещё не принимал: раздел виден по отказу сервера, приём — только нажатием."""
    other = {"kid": "k_aaaaaaaaaaaa", "pk": "x", "dev": "alt-pc", "kinds": ["cerere"]}
    w.stand.key = dict(other)
    await w.up()
    look = lambda: (w.loop.status()["elsewhere"], w.loop.status()["known"], w.cereri.shown(), w.cereri.menu())  # noqa: E731
    w.check("сервер раздела не назвал — показывать нечего", (await w.loop.tick(), look()), ("key_elsewhere", (True, False, False, None)))
    for bad in ("da", {}, {"visible": "true", "on": True}, {"visible": True}):
        w.stand.elsewhere_extra = {"cereri": bad}
        await w.loop.tick()
    w.check("кривое поле — как будто его нет", look(), (True, False, False, None))
    w.stand.elsewhere_extra = {"cereri": {"visible": False, "on": False}}
    await w.loop.tick()
    w.check("раздел у клиники закрыт — не показан и здесь", look(), (True, True, False, None))
    w.stand.elsewhere_extra = {"cereri": {"visible": True, "on": True}}
    w.check("раздел открыт — виден и на новом компьютере", (await w.loop.tick(), look()), ("key_elsewhere", (True, True, True, 0)))
    w.check("ключ не родился, приём не переведён", (w.key_file.exists(), w.stand.key, "key" in w.stand.ops()), (False, other, False))
    w.stand.elsewhere_extra = {"cereri": {"visible": "нет"}}
    await w.loop.tick()
    w.check("кривое поле известного не стирает", look(), (True, True, True, 0))
    from app.core import app_phones
    app_phones.attach()
    was, base = app_phones.shown(), w.stand.elsewhere_extra
    w.stand.elsewhere_extra = {**base, "rez": {"on": True, "roles": ["medic"], "max": 2}}
    await w.loop.tick()
    w.check("брони открыты: новый компьютер узнаёт о них из того же отказа", (was, app_phones.shown()), (False, True))
    w.stand.elsewhere_extra = {**base, "rez": "да"}
    await w.loop.tick()
    w.check("кривое поле броней известного не стирает", app_phones.shown(), True)
    w.stand.elsewhere_extra = base
    w.stand.mode = "down"
    await w.down()
    await w.up()
    await w.loop.tick()
    w.check("раздел переживает перезапуск без связи", (w.loop.status()["known"], w.cereri.shown()), (True, True))
    w.stand.mode = "ok"
    w.check("перевод по нажатию", (await w.loop.take_over("Dir"), w.key_file.exists(), w.stand.key["dev"] != "alt-pc"),
            ("app_here", True, True))
    w.put(1)
    w.check("приём пошёл сюда", (await w.loop.tick(), look(), [r[1] for r in await w.rows()]), ("ok", (False, True, True, 1), ["noua"]))

    # база восстановлена из старой копии, ключ рядом цел: отказ приходит уже на объявление ключа
    await w.db.set_meta(w.loop.META_SEEN, "")
    await w.db._execute("DELETE FROM cereri")
    w.stand.key = dict(other)
    w.stand.elsewhere_extra = {"cereri": {"visible": True, "on": True}}
    await w.down()
    await w.up()
    w.stand.calls.clear()
    w.check("отказ на объявлении ключа тоже открывает раздел", (await w.loop.tick(), w.stand.ops(), look()),
            ("key_elsewhere", ["key"], (True, True, True, 0)))


async def _s_readonly(w: World) -> None:
    await w.ready()
    a = w.put(1)
    lic_file = w.d / "license.json"
    good = lic_file.read_text(encoding="utf-8")
    past = lambda n: (_now() - timedelta(days=n)).strftime(tp.lr.TS)  # noqa: E731
    claim = dict(tp.lr.gen.CLAIMS["valid"], seq=6, issued_at=past(90), valid_until=past(40), grace_until=past(20),
                 renew={"url": w.stand.url, "token": ts.TOKEN}, features={})
    payload = tp.lr.gen.claim_bytes(claim)
    lic_file.write_text(tp.lr.gen.envelope(payload, tp.lr.gen.sign(payload, tp.lr.gen.load_key())), encoding="utf-8")
    await w.lic.refresh()
    w.check("программа в режиме чтения", w.lic.current().state in (w.lic.st.ACTIVE, w.lic.st.GRACE), False)
    w.stand.calls.clear()
    w.check("заявки не забираются, перевод ключа закрыт",
            (await w.loop.tick(), w.stand.ops(), await w.loop.take_over("Dir"), await w.rows()), ("none", [], "license_readonly", []))
    claim = dict(json.loads(json.dumps(claim)), seq=7, issued_at=past(0),
                 valid_until=(_now() + timedelta(days=30)).strftime(tp.lr.TS), grace_until=(_now() + timedelta(days=44)).strftime(tp.lr.TS))
    payload = tp.lr.gen.claim_bytes(claim)
    lic_file.write_text(tp.lr.gen.envelope(payload, tp.lr.gen.sign(payload, tp.lr.gen.load_key())), encoding="utf-8")
    await w.lic.refresh()
    await w.loop.tick()
    w.check("оплатили — пришла", (w.stand.st(a), len(await w.rows()), bool(good)), ("open", 1, True))


async def _s_marks(w: World) -> None:
    await w.ready()
    a, b = w.put(1), w.put(2)
    await w.loop.tick()
    mark = w.cereri.mark
    w.check("звонили", (await mark(a, 0, "sunat", "Ana"), (await w.db.cerere_get(a))["state"]), ("ok_recall", "sunat"))
    w.check("старый номер правки — отказ, ничего не сохранено", (await mark(a, 0, "refuzat", "Ion"), (await w.db.cerere_get(a))["state"]),
            ("cerere_stale", "sunat"))
    await mark(a, 1, "nu_raspunde", "Ana")
    await mark(a, 2, "nu_raspunde", "Ana")
    r = await w.db.cerere_get(a)
    w.check("не отвечает ×2, открыта", (r["state"], r["tries"], r["rev"]), ("nu_raspunde", 2, 3))
    w.check("чужие состояния отметкой не ставятся", [await mark(a, 3, s, "Ana") for s in ("noua", "programat", "x", "")], ["bad"] * 4)
    w.check("нет такой", await mark(_id("Q"), 0, "sunat", "Ana"), "cerere_gone")
    two = await asyncio.gather(mark(b, 0, "sunat", "Ana"), mark(b, 0, "refuzat", "Ion"))
    w.check("двое разом — прошёл один", sorted(two), ["cerere_stale", "ok_recall"])
    await w.loop.tick()
    w.stand.answers.clear()
    w.check("отказ", await mark(a, 3, "refuzat", "Ana"), "ok_recall")
    await w.loop.tick()
    r = await w.db.cerere_get(a)
    w.check("закрыта: кто, когда, серверу closed", (r["closed_by"], r["shut_at"] is not None, w.stand.answers), ("Ana", True, [(a, "closed")]))
    w.check("по закрытой отметка — отказ", await mark(a, 4, "sunat", "Ana"), "cerere_stale")
    w.check("открыта заново прежним состоянием", (await w.cereri.reopen(a, 4), {k: (await w.db.cerere_get(a))[k] for k in
            ("state", "tries", "shut_at", "closed_by")}), ("ok_cerere_open", {"state": "nu_raspunde", "tries": 2, "shut_at": None, "closed_by": ""}))
    w.check("открытую открыть нельзя", await w.cereri.reopen(a, 5), "cerere_stale")
    await w.loop.tick()
    w.check("серверу снова open", w.stand.st(a), "open")
    w.stand.block_mode = "down"
    await mark(a, 5, "fals", "Ana")
    await w.loop.tick()
    w.check("fals: пока устройство не закрыто, ответ ждёт", (w.stand.st(a), w.stand.blocked), ("open", []))
    w.stand.block_mode = "ok"
    await w.loop.tick()
    w.check("устройство закрыто раньше ответа", (w.stand.blocked, w.stand.st(a)), ([(a, "open")], "closed"))
    await w.loop.tick()
    w.check("второй раз не закрывают", len(w.stand.blocked), 1)
    w.check("отметка между запросом и подтверждением уходит следом", await _late_mark(w, b), "closed")


async def _s_unblock(w: World) -> None:
    """«Fals» и «Redeschide»: запрет телефона снимается вместе с отметкой — при обрыве, без сети, после перезапуска."""
    await w.ready()
    a = w.put(1)
    await w.loop.tick()

    async def fals(id: str = a) -> str:
        return await w.cereri.mark(id, await w.rev(id), "fals", "Ana")

    async def reopen(id: str = a) -> str:
        return await w.cereri.reopen(id, await w.rev(id))

    async def look(id: str = a) -> tuple:
        await w.loop.tick()
        return id in w.stand.held, w.stand.st(id), await w.db._fetchval("SELECT blocked FROM cereri WHERE id = ?", id)
    await fals()
    w.check("запрет стоит", await look(), (True, "closed", 1))
    await reopen()
    w.check("открыли — снят", await look(), (False, "open", 0))
    await w.loop.tick()
    w.check("сам не возвращается", (await look(), len(w.stand.blocked)), ((False, "open", 0), 1))

    await fals()
    await reopen()
    w.stand.answers.clear()
    w.check("передумали до связи: серверу нечего говорить", (await look(), w.stand.answers, len(w.stand.blocked)), ((False, "open", 0), [], 1))

    await fals()
    w.stand.block_mode = "lost"
    w.check("сервер запретил, а ответ потерялся", await look(), (True, "open", 3))
    await reopen()
    await fals()
    await reopen()
    w.check("открыли, снова отметили и снова открыли — снят и такой", await look(), (False, "open", 0))
    w.stand.block_mode = "ok"

    await fals()
    await w.loop.tick()
    w.stand.mode = "down"
    await reopen()
    w.check("без сети: ждёт", await look(), (True, "closed", 2))
    await w.down()
    await w.up()
    w.stand.mode = "ok"
    w.check("перезапуск, связь вернулась — снят", await look(), (False, "open", 0))

    await fals()
    await w.loop.tick()
    await reopen()
    await w.cereri.mark(a, await w.rev(a), "refuzat", "Ana")
    await w.loop.tick()
    w.check("открыли и закрыли отказом между проходами: запрет снят, итог — отказ", await look(), (False, "closed", 0))
    await reopen()

    await fals()
    await w.loop.tick()
    await reopen()
    await fals()
    w.check("снова «fals» до связи — запрет на месте", await look(), (True, "closed", 1))

    call = w.loop.Link.call

    async def slow(self, fn, *args):
        """Стойка открывает заявку, пока запрос запрета в пути."""
        got = await call(self, fn, *args)
        if fn is w.loop.wire.block:
            await reopen()
        return got
    await reopen()
    await w.loop.tick()
    await fals()
    w.loop.Link.call = slow
    try:
        await w.loop.tick()
    finally:
        w.loop.Link.call = call
    w.check("открыли, пока запрет был в пути: он не остался", await look(), (False, "open", 0))


async def _late_mark(w: World, b: str) -> str:
    """Стойка закрыла заявку, пока сервер принимал прежний ответ."""
    row = await w.db.cerere_get(b)
    if row["state"] not in w.db.CERERE_OPEN:
        await w.cereri.reopen(b, row["rev"])
    await w.db.cerere_again(b)
    owed = [x for x in await w.db.cereri_owed() if x["id"] == b]
    await w.cereri.mark(b, await w.rev(b), "refuzat", "Ana")
    await w.db.cereri_settled(owed, set())
    await w.loop.tick()
    return w.stand.st(b)


async def _visit(w: World, name: str, phone: str, hour: int, key: str = "") -> tuple[int, int]:
    at = _now().replace(hour=hour, minute=0, second=0) + timedelta(days=5)
    aid = await w.db.create_appointment(key or f"tel:{phone}:{name}", name, phone, "ro", "Consultație", "Dr. Test", at, doctor_id="d1")
    return await w.db._fetchval("SELECT patient_id FROM appointments WHERE id = ?", aid), aid


async def _s_booking(w: World) -> None:
    await w.ready()
    a, b = w.put(1), w.put(2, _body(zi="", parte=""))
    await w.loop.tick()

    async def book(who: str, hour: int):
        async with w.cereri.booking(a, 0) as c:
            if c.code:
                return c.code, None
            pid, aid = await _visit(w, NAME, TEL, hour)
            return await c.booked(pid, aid, who), aid
    got = await asyncio.gather(book("Ana", 9), book("Ion", 11), w.cereri.mark(a, 0, "refuzat", "Ion"))
    w.check("двое разом: визит один", [g if isinstance(g, str) else g[0] for g in got], ["ok_cerere", "cerere_stale_book", "cerere_stale"])
    r = await w.db.cerere_get(a)
    w.check("заявка записана визитом", (r["state"], r["closed_by"], r["appt_id"]), ("programat", "Ana", got[0][1]))
    ev = await w.db._fetch("SELECT actor, text FROM activity WHERE kind = 'cerere'")
    day = datetime.strptime(r["zi"], "%Y-%m-%d").strftime("%d.%m.%Y")
    w.check("летопись фиши — от пациента", [(e["actor"], e["text"]) for e in ev],
            [("pacient", f"Cerere de programare din aplicația DentPilot: {day}, dimineața")])
    async with w.cereri.booking(b, 0) as c:
        w.check("заявка окну записи", (c.code, c.cerere["nume"]), ("", NAME))
    w.check("передумали — заявка открыта", (await w.db.cerere_get(b))["state"], "noua")
    async with w.cereri.booking(b, 0) as c:
        pid, aid = await _visit(w, "Alt Pacient", "069111222", 14)
        await c.booked(pid, aid, "Ana")
    w.check("без дня и части дня — без хвоста", (await w.db._fetch("SELECT text FROM activity WHERE kind = 'cerere' ORDER BY id"))[-1]["text"],
            "Cerere de programare din aplicația DentPilot")
    async with w.cereri.booking(_id("Q"), 0) as c:
        w.check("стёртая", c.code, "cerere_gone")
        w.check("запись без заявки — тот же отказ", await c.booked(pid, aid, "Ana"), "cerere_gone")
    d = w.put(3)
    await w.loop.tick()
    async with w.cereri.booking(d, 0) as c:
        pid, aid = await _visit(w, "Pacient Nou", "069333444", 16)
        await w.db._execute("DELETE FROM cereri WHERE id = ?", d)
        w.check("заявку стёрли, пока визит создавался: визит стоит, это не отказ", await c.booked(pid, aid, "Ana"), "ok_cerere")
    vis = await w.cereri.visit(a)
    w.check("визит по заявке назван днём, часом и врачом", (vis["id"], vis["text"].endswith("Dr. Test."), vis["href"].endswith(f"#vizita-{vis['id']}")),
            (got[0][1], True, True))
    w.check("открыта заново — о визите помнит, а записанной не считается", (await w.cereri.reopen(a, await w.rev(a)), (await w.cereri.visit(a))["id"],
            (await w.db.cerere_get(a))["state"]), ("ok_cerere_open", got[0][1], "noua"))
    for how, sql in {"отменён": "UPDATE appointments SET status = 'cancelled' WHERE id = ?", "удалён": "DELETE FROM appointments WHERE id = ?"}.items():
        await w.db._execute(sql, got[0][1])
        w.check(f"визит {how} — предупреждать не о чем", await w.cereri.visit(a), None)
    async with w.cereri.booking(a, await w.rev(a)) as c:
        pid, aid = await _visit(w, NAME, TEL, 10)
        await c.booked(pid, aid, "Ana")
    await w.loop.tick()
    w.check("серверу booked", [w.stand.st(i) for i in (a, b)], ["booked", "booked"])


async def _s_phone(w: World) -> None:
    """Номер телефона из заявки: ждёт рядом с ней, при записи закрепляется за пациентом, уходит со стиранием."""
    from app.core import plink_loop
    A, B = "A" * 22, "B" * 22
    w.stand.cereri = {"visible": True, "on": True}
    await w.ready()
    a, b, c, bad = w.put(1, _body(nr=A)), w.put(2, _body(nume="Copil Probă", nr=A)), w.put(3), w.put(4, _body(nr="короткий"))
    await w.loop.tick()
    w.check("заявки приняты, кривой номер отброшен молча", ([r[0] for r in await w.rows()], [(await w.db.cerere_phone(x) or {}).get("nr")
                                                                                        for x in (a, b, c, bad)]),
            (["1", "2", "3", "4"], [A, A, None, None]))
    phones = lambda: w.db._fetch("SELECT patient_id, appt_id, nr FROM visit_phones ORDER BY patient_id, appt_id")  # noqa: E731
    who = lambda rows: [(r["patient_id"], r["appt_id"], r["nr"]) for r in rows]  # noqa: E731
    w.check("до записи ни у кого", await phones(), [])

    async def book(id: str, pid: int, aid: int) -> None:
        async with w.cereri.booking(id, await w.rev(id)) as k:
            w.check("запись по заявке", await k.booked(pid, aid, "Ana"), "ok_cerere")
    wrong, x = await _visit(w, "Alt Pacient", "069111222", 14)
    await book(a, wrong, x)
    w.check("телефон — у пациента, на все будущие визиты", who(await phones()), [(wrong, 0, A)])
    await w.cereri.reopen(a, await w.rev(a))
    pid, y = await _visit(w, NAME, TEL, 9)
    await book(a, pid, y)
    w.check("записали другому: у прежнего номер забран", who(await phones()), [(pid, 0, A)])
    kid, z = await _visit(w, "Copil Probă", TEL, 10)
    await book(b, kid, z)
    w.check("один телефон на двоих", who(await phones()), [(pid, 0, A), (kid, 0, A)])
    d = w.put(5, _body(nr=B))
    await w.loop.tick()
    _, q = await _visit(w, NAME, TEL, 16)
    await book(d, pid, q)
    w.check("заявка с другого телефона — только этот визит", who(await phones()), [(pid, 0, A), (pid, q, B), (kid, 0, A)])
    n, o = await _visit(w, "Fara Telefon", "069222333", 11)
    await book(c, n, o)
    w.check("заявка без номера ничего не закрепляет", len(await phones()), 3)
    await w.db.anonymize_patient(pid)
    left = [r["nr"] for r in await w.db._fetch("SELECT nr FROM cereri_phones")]
    w.check("стёрт: его номеров нет, номер семьи остался ребёнку, серверу назван только свой",
            (who(await phones()), left, await w.db.get_meta(w.db.VISIT_DROP_META)), ([(kid, 0, A)], [A], B))
    await w.db.delete_patient_fully(kid)
    w.check("стёрт последний — назван и общий", (await phones(), await w.db.get_meta(w.db.VISIT_DROP_META)), ([], f"{B},{A}"))
    e = w.put(6, _body(nr=B))
    await w.loop.tick()
    await w.db._execute("DELETE FROM cereri WHERE id = ?", e)
    await w.db.cereri_phones_prune()
    w.check("заявка ушла по сроку — номер с ней", await w.db.cerere_phone(e), None)
    # пациент стёрт раньше, чем по его заявке записали: номер известен только ей
    C = "C" * 22
    lone, _ = await _visit(w, "Zoe Singură", "069777888", 12)
    w.put(7, _body(nume="Zoe Singură", tel="069777888", nr=C))
    await w.loop.tick()
    await w.db.anonymize_patient(lone)
    w.check("номер незаписанной заявки назван серверу", (C in (await w.db.get_meta(w.db.VISIT_DROP_META) or ""),
                                                        await w.db._fetch("SELECT id FROM cereri_phones WHERE nr = ?", C)), (True, []))
    w.check("номера нет в логе", [t for t in w.log.said if A in t or B in t or C in t], [])
    w.check("модуль визитов под рукой", callable(plink_loop.cerere_booked), True)


async def _s_list(w: World) -> None:
    from app.core import notices
    await w.ready()
    old = w.put(1, _body(nume="Ion Vechi", tel="069500500"), at=_now() - timedelta(days=2))
    await w.loop.tick()
    v = await w.cereri.lista()
    w.check("пришла до пуска — «пока было закрыто»", (v["closed_time"], v["noua"], v["deschise"], v["inchise"]), (1, 1, 1, 0))
    await notices.refresh()
    b1 = [x for x in notices.bell(DIRECTOR)["items"] if x["id"].startswith("cerere:")]
    w.check("колокольчик: одна", [(x["title"], x["text"], x["open"], x["act"]) for x in b1],
            [("Cerere nouă de programare", "Sunați pacientul și stabiliți ora.", "/admin/cereri", "Deschide Cereri")])
    pid, _ = await _visit(w, "Popa Maria", TEL, 9)
    pid2, _ = await _visit(w, "Rară Probă Stefan", "0" + TEL[4:], 10)
    a, b = w.put(2), w.put(3)
    await w.loop.tick()
    rows = {r["id"]: r for r in (await w.cereri.lista())["rows"]}
    w.check("новые сверху", [r["id"] for r in (await w.cereri.lista())["rows"]][-1], old)
    w.check("в фише: совпавшее имя первым", [f["id"] for f in rows[a]["in_fisa"]], [pid2, pid])
    w.check("повтор за день; старая — не повтор и новый пациент",
            (rows[a]["repetata"], rows[b]["repetata"], rows[old]["repetata"], rows[old]["in_fisa"]), (2, 2, 0, []))
    w.check("слова дня и причины", (rows[a]["parte_text"], rows[a]["motiv_text"], rows[a]["a_mai_fost"]), ("dimineața", "Durere", False))
    await notices.refresh()
    b2 = [x for x in notices.bell(RECEPTIE)["items"] if x["id"].startswith("cerere:")]
    w.check("колокольчик: три одной строкой, без имён", ([x["title"] for x in b2], NAME in json.dumps(b2, ensure_ascii=False)),
            (["Cereri noi de programare: 3"], False))
    w.check("врачу — ни строки, ни слова", ([x for x in notices.bell(MEDIC)["items"] if x["id"].startswith("cerere:")],
                                          "cererile de programare" in notices.bell(MEDIC)["empty"]), ([], False))
    w.check("слово в «Aici apar» — стойке", "cererile de programare" in notices.bell(RECEPTIE)["empty"], True)
    w.check("у часов — нет", [x for x in notices.items()["items"] if "cerere" in x["id"]], [])
    await notices.mark_read(RECEPTIE, [b2[0]["id"]])
    await w.cereri.mark(a, 0, "sunat", "Ana")
    w.check("разобрали одну — строка не стала новой",
            [(x["title"], x["unread"]) for x in notices.bell(RECEPTIE)["items"] if x["id"].startswith("cerere:")], [("Cereri noi de programare: 2", False)])
    w.check("число в меню — новые", w.cereri.menu(), 2)
    w.stand.cereri = {"visible": False, "on": False}
    await w.loop.tick()
    w.check("сервер раздел снял, открытые остались — пункт есть", w.cereri.menu(), 2)
    for i in (a, b, old):
        await w.cereri.mark(i, await w.rev(i), "refuzat", "Ana")
    w.check("закрыли последнюю — пункта нет", w.cereri.menu(), None)
    w.check("вкладка закрытых", len((await w.cereri.lista(True))["rows"]), 3)
    w.check("одна заявка тем же видом", (await w.cereri.una(a))["state"], "refuzat")
    await w.db._execute("UPDATE cereri SET shut_at = ? WHERE id = ?", w.db._iso(_now() - timedelta(days=31)), a)
    await w.db._execute("UPDATE cereri SET shut_at = ? WHERE id = ?", w.db._iso(_now() - timedelta(days=29)), b)
    w.cereri._run["tidy"] = None
    await w.loop.tick()
    w.check("закрытая 31 день назад стёрта, 29 — нет", [r[0] for r in await w.rows()], ["1", "3"])


async def _s_erase(w: World) -> None:
    await w.ready()
    pid, aid = await _visit(w, NAME, TEL, 9)
    mum, _ = await _visit(w, "Probă Mama", TEL, 10)
    alone, _ = await _visit(w, "Ion Singur", "069500500", 11)
    other, _ = await _visit(w, "Vecin Strain", "069777777", 12)
    ids = {"визитом": w.put(1, _body(nume="Alt Nume", tel="069777777")), "по имени": w.put(2, _body(nume="Probă-Rară Stefan")),
           "мамина": w.put(3, _body(nume="Mama Proba")), "ничья": w.put(4, _body(nume="Copil Probă")),
           "одинокий": w.put(5, _body(nume="Как угодно", tel="+373 69 500 500"))}
    await w.loop.tick()
    async with w.cereri.booking(ids["визитом"], 0) as c:
        await c.booked(pid, aid, "Ana")
    own = lambda p: w.db.cereri_of(p)  # noqa: E731
    w.check("чьи заявки", [[r["id"][-1] for r in await own(p)] for p in (pid, mum, alone)], [["1", "2"], ["3"], ["5"]])
    w.check("записана визитом, а номер в ней чужой: владельцу номера не принадлежит", await own(other), [])
    from app.modules.patients import export
    data = await export.collect(pid)
    page = export.render_html(data)
    w.check("в копии данных — свои, соседа по номеру нет", ([r["nume"] for r in data["cereri"]], "Mama Proba" in page, "Alt Nume" in page),
            (["Alt Nume", "Probă-Rară Stefan"], False, True))
    w.check("без внутренних полей", sorted(set(data["cereri"][0]) & {"rev", "sent", "tel_key", "was", "closed_by", "booked_pid"}), [])
    await w.db.anonymize_patient(pid)
    w.check("обезличен: его заявок нет, чужие целы", [r[0] for r in await w.rows()], ["3", "4", "5"])
    w.stand.rows[ids["по имени"]]["st"] = "wait"
    w.stand.answers.clear()
    await w.loop.tick()
    w.check("посылка стёртого пришла снова — не легла, серверу closed",
            ([r[0] for r in await w.rows()], w.stand.st(ids["по имени"]), await w.db.cereri_dropped()), (["3", "4", "5"], "closed", []))
    await w.db._execute("DELETE FROM appointments WHERE patient_id = ?", alone)
    w.stand.answer_mode = "down"
    await w.db.delete_patient_fully(alone)
    w.check("удалён целиком: заявки нет, номер ждёт сервера", ([r[0] for r in await w.rows()], await w.db.cereri_dropped()),
            (["3", "4"], [ids["одинокий"]]))
    await w.db.anonymize_patient(mum)
    w.check("второе стирание номер не затёрло", await w.db.cereri_dropped(), [ids["одинокий"], ids["мамина"], ids["ничья"]])
    w.stand.answer_mode = "ok"
    await w.loop.tick()
    w.check("сервер подтвердил — следа нет", ([w.stand.st(ids[k]) for k in ("одинокий", "мамина")], await w.db.cereri_dropped(), await w.rows()),
            (["closed", "closed"], [], []))
    una, _ = await _visit(w, "Ana Una", "069888888", 13)
    doi, _ = await _visit(w, "Țurcanu Ion", "+373 69 888 888", 14)
    w.put(6, _body(nume="ion TURCANU", tel="069888888"))
    w.put(7, _body(nume="Ион Цуркану", tel="069888888"))
    w.put(8, _body(nume="Nimeni Altul", tel="069888888"))
    await w.loop.tick()
    got = {p: [r["nume"] for r in (await export.collect(p))["cereri"]] for p in (una, doi)}
    w.check("общий номер: имя без регистра, диакритики и порядка; кириллица не сводится; ничья — ни в чьей копии", (got[una], got[doi]),
            ([], ["ion TURCANU"]))
    await w.db.delete_patient_fully(doi)
    w.check("и стирание берёт ровно то же", [r[0] for r in await w.rows()], ["7", "8"])
    from app.db import cereri as store
    read, (x, y) = store.cereri_dropped, (_id("X"), _id("Y"))
    await w.db.set_meta(w.db.CERERI_CLOSE_META, x)

    async def late() -> list[str]:
        have = await read()
        await w.db.set_meta(w.db.CERERI_CLOSE_META, f"{x},{y}")
        return have
    store.cereri_dropped = late
    try:
        await w.db.cereri_settled([{"id": x, "st": "closed"}], set())
        w.check("стёрли, пока сервер подтверждал: новый номер цел", await read(), [y])
        store.cereri_dropped = lambda: asyncio.sleep(0, [])
        r = {"nume": NAME, "tel": TEL, "zi": "", "parte": "", "motiv": "", "a_mai_fost": None, "limba": "ro", "src": ""}
        w.check("вставка сама видит стёртую, соседнюю кладёт",
                [await w.db.cerere_add(i, r, KEY, _now()) for i in (y, _id("Z"))], [False, True])
    finally:
        store.cereri_dropped = read

    async def copy(p: int) -> tuple[bool, bool]:
        d = await export.collect(p)
        return "cereri" in d, "Cereri din aplicația" in export.render_html(d)
    await w.db._execute("DELETE FROM cereri")
    c = w.put(9, _body(nume="Ana Una", tel="069888888"))
    await w.loop.tick()
    w.check("раздел есть: рубрика в копии и у того, кто заявок не слал", (await copy(una), await copy(other)), ((True, True), (True, True)))
    await w.cereri.mark(c, 0, "refuzat", "Ana")
    w.stand.cereri = {"visible": False, "on": False}
    await w.loop.tick()
    w.check("раздела нет: рубрика и ключ — только у того, чьи заявки лежат", (w.cereri.shown(), await copy(una), await copy(other)),
            (False, (True, True), (False, False)))


SCENES = {"old": _s_old, "first": _s_first, "order": _s_order, "bad": _s_bad, "key": _s_key, "new_pc": _s_new_pc, "readonly": _s_readonly,
          "marks": _s_marks, "unblock": _s_unblock, "booking": _s_booking, "list": _s_list, "erase": _s_erase, "phone": _s_phone}


def _worker(name: str, d: str) -> None:
    base = pathlib.Path(d)
    ts._clinic_weekdays(base)
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
                       "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV})
    sys.path.insert(0, str(BOT))
    w = World(base)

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
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_cereri_"))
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


suite_old, suite_first, suite_order, suite_bad, suite_key = (_scene(n) for n in ("old", "first", "order", "bad", "key"))
suite_phone = _scene("phone")
suite_new_pc, suite_readonly, suite_marks, suite_unblock, suite_booking, suite_list, suite_erase = (
    _scene(n) for n in ("new_pc", "readonly", "marks", "unblock", "booking", "list", "erase"))


# ---------- живая программа ----------


def suite_live(res: Result) -> None:
    """Программа целиком: заявка доходит сама, видна по ролям, лог сервера без данных; прежний сервер — тишина."""
    sys.path.insert(0, str(BOT))
    stand = AppStand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_cereri_live_"))
    try:
        ts._clinic_weekdays(d)
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {})
        clinic = tp.lr.gen.CLAIMS["valid"]["clinic_id"]
        stand.mode = "old"
        with Server(dir_=d, env=dict(ts.KEY_ENV)) as s:
            c = Client(s.url).login()
            time.sleep(2.5)
            before = ts._j(c.get("/api/notices"))["data"]
            res.check("прежний сервер: спросили один раз, ключа нет", (stand.ops(), (d / "app-key.json").exists()), (["take"], False))
            res.ok("в колокольчике слова нет", "cererile de programare" not in before["empty"], repr(before["empty"]))
            res.ok("в логе программы — ни строки приёма", "app:" not in ts._log(s) and "app_loop" not in ts._log(s), ts._log(s)[-600:])
        stand.mode = "ok"
        with Server(dir_=d, env={**ts.KEY_ENV, "DENTART_APP_TICK_S": "0.3"}) as s:
            c = Client(s.url).login()
            res.ok("ключ объявлен сам", ts._wait(lambda: bool(stand.key)))
            stand.put(_id(1), clinic)
            res.ok("заявка забрана", ts._wait(lambda: stand.st(_id(1)) == "open"), stand.st(_id(1)))
            got = [x for x in ts._j(c.get("/api/notices"))["data"]["items"] if x["id"].startswith("cerere:")]
            res.check("повод в колокольчике", [x["title"] for x in got], ["Cerere nouă de programare"])
            stand.put(_id(2), clinic, _body(tel="?"))
            res.ok("кривая получила ответ", ts._wait(lambda: stand.st(_id(2)) == "unread"), stand.st(_id(2)))
            log = ts._log(s)
            res.check("в логе программы нет имени, телефона и токена",
                      [x for x in (NAME, "Prob", "60123456", ts.TOKEN, _id(1)) if x in log], [])
        con = sqlite3.connect(str(d / "dental.db"))
        try:
            res.check("и в журнале действий тоже", con.execute(
                "SELECT COUNT(*) FROM activity WHERE text LIKE '%Prob%' OR text LIKE '%60123456%'").fetchone()[0], 0)
        finally:
            con.close()
        n = len(stand.calls)
        (d / "clinic.json").write_text("{", encoding="utf-8")
        for bak in d.glob("clinic.json.bak*"):
            bak.unlink()
        with Server(dir_=d, env={**ts.KEY_ENV, "DENTART_APP_TICK_S": "0.3"}):
            time.sleep(1.5)
        res.check("профиль не читается — программа заявок не берёт", len(stand.calls), n)
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_step(res: Result) -> None:
    """Шаг 17: оборван после любого оператора, база шага 16 и база 2.33.1 (схема 15); повтор данных не трогает."""
    sys.path.insert(0, str(BOT))
    from app import db as appdb
    step = next(k for k, v in appdb.MIGRATIONS.items() if v is appdb.CERERI_DDL)
    res.check("шаг 17 исполняется", (step, step <= appdb.SCHEMA_VERSION, len(appdb.CERERI_DDL)), (17, True, 4))
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_cereri_"))
    f = work / "dental.db"
    index = ("ix_cereri_state", "ix_cereri_tel", "ix_cereri_appt")

    def state() -> tuple:
        con = sqlite3.connect(str(f))
        try:
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master")}
            return (con.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[0], "cereri" in names,
                    set(index) <= names, con.execute("SELECT COUNT(*) FROM cereri").fetchone()[0])
        finally:
            con.close()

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
        return state()
    v = str(appdb.SCHEMA_VERSION)
    try:
        with Server(dir_=work):
            pass
        res.check("чистая база", state(), (v, True, True, 0))
        back = "UPDATE schema_meta SET value = '{}' WHERE key = 'version'"
        res.check("база шага 16", run("DROP TABLE cereri", back.format(16)), (v, True, True, 0))
        run("INSERT INTO cereri(id, nume, tel, tel_key, at, created_at) VALUES('x', 'n', 't', 'k', '2026-12-24T08:00:00+00:00', "
            "'2026-12-24T08:00:00+00:00')")
        for done in range(len(index), -1, -1):
            res.check(f"оборвался после {done} индексов — строка цела",
                      run(*[f"DROP INDEX {i}" for i in index[done:]], back.format(16)), (v, True, True, 1))
        res.check("база 2.33.1: шаги 16 и 17 подряд",
                  run("DROP TABLE cereri", "DROP INDEX ix_appt_rez", *[f"ALTER TABLE appointments DROP COLUMN {c}" for c in
                                                                       ("rez_id", "rez_by", "rez_name")], back.format(15)), (v, True, True, 0))
    finally:
        _rmtree_settled(work)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        _worker(sys.argv[2], sys.argv[3])
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Cereri\"")
        sys.exit(2)
