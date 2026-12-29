"""Ответ пациента ссылкой из SMS: провод, коды, забор ответов, отметка в журнале; сервер лицензий — стенд."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import logging
import os
import pathlib
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import test_license_renew as lr
import test_sms as ts
from harness import (BOT, PYTHON, Client, Clock, Result, Server, _rmtree_settled, add_appt, appt_id, day_model,
                     panel_live, pid_by_phone, said_late)

WIRE = BOT / "app" / "core" / "plink.py"
SHELL_TOKEN = "t" * 40
HOST = "v.dentpilot.md"
ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _load(name: str, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


wire = _load("plink_wire", WIRE)


def _license(d: pathlib.Path, renew: dict, features: dict) -> None:
    """Подписанный файл с `renew` и правами (`features`: имя → дней вперёд)."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    day = timedelta(days=1)
    claim = dict(lr.gen.CLAIMS["valid"], seq=5, issued_at=(now - 40 * day).strftime(lr.TS),
                 valid_until=(now + 400 * day).strftime(lr.TS), grace_until=(now + 414 * day).strftime(lr.TS),
                 renew=renew, features={k: (now + v * day).strftime(lr.TS) for k, v in features.items()})
    payload = lr.gen.claim_bytes(claim)
    (d / "license.json").write_text(lr.gen.envelope(payload, lr.gen.sign(payload, lr.gen.load_key())),
                                    encoding="utf-8")


class LinkStand(ts.Stand):
    """Стенд SMS + ссылки; `visits=False` — сервер до «Vizitele mele»: вид `visit` — link_bad, `set` — 404."""

    def __init__(self, visits: bool = False):
        super().__init__()
        self.visits = visits
        self.now = lambda: datetime.now(timezone.utc)
        self.vis: dict[str, dict] = {}      # коды визитов, как их помнит сервер
        self.phones: set[str] = set()
        self.asked: list[tuple[str, dict]] = []   # запросы двери визитов: new, set, close
        self.lost: set[str] = set()         # запрос исполнен, а ответ потерялся
        self.refuse_visits = ""
        self.before_set = None              # что пациент успел сделать, пока `set` ехал
        self.link_mode = "ok"
        self.inbox_mode = "ok"
        self.issued: list[dict] = []        # запросы /v1/link/new
        self.closed: list[str] = []
        self.inbox_calls: list[int] = []
        self.inbox_times: list[float] = []
        self.inbox_page = 0                 # >0 — столько перемен за ответ, остальное `more: true`
        self.events: list[dict] = []
        self.codes: dict[str, str] = {}     # код → язык
        self._n = 0
        stand = self
        base_h = self.srv.RequestHandlerClass

        class H(base_h):
            def do_GET(self):
                if self.path.startswith("/v1/link/inbox"):
                    after = int(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)["after"][0])
                    stand.inbox_calls.append(after)
                    stand.inbox_times.append(time.monotonic())
                    if stand.inbox_mode == "down":
                        self._reply(500, None)
                        return
                    items = [e for e in stand.events if e["seq"] > after]
                    more = bool(stand.inbox_page) and len(items) > stand.inbox_page
                    if stand.inbox_page:
                        items = items[:stand.inbox_page]
                    if stand.visits:
                        items = sorted(items + stand.v_inbox(after), key=lambda e: e["seq"])
                    self._reply(200, {"ok": True, "seq": max([after] + [e["seq"] for e in items]),
                                      "more": more, "items": items})
                    return
                super().do_GET()

            def do_POST(self):
                if not self.path.startswith("/v1/link/"):
                    super().do_POST()
                    return
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                body = json.loads(raw.decode("utf-8"))
                op = self.path.rsplit("/", 1)[1]
                if body.get("kind") == "visit" or op == "set" or op == "close" and stand.visits:
                    stand.asked.append((op, body))
                    status, data = stand.v_op(op, body)
                    self._reply(*((500, None) if op in stand.lost else (status, data)))
                    return
                if self.path == "/v1/link/new":
                    stand.issued.append(body)
                    if stand.link_mode == "down":
                        self._reply(503, None)
                        return
                    if stand.link_mode == "plan":
                        self._reply(403, {"ok": False, "code": "link_plan", "text": "Premium"})
                        return
                    codes = []
                    for lang in body["langs"]:
                        stand._n += 1
                        n = stand._n
                        code = "K" + "".join(ALPHA[(n * 7 + i * 11) % 32] for i in range(5))
                        stand.codes[code] = lang
                        codes.append(code)
                    self._reply(200, {"ok": True, "host": HOST, "codes": codes})
                elif self.path == "/v1/link/close":
                    stand.closed.extend(body.get("codes") or [])
                    self._reply(200, {"ok": True})
                else:
                    self._reply(404, {"ok": False})

            def _send(self, body):
                if stand.send_mode in ("ok", "retry_once", "silent"):
                    stand.v_sms(str(body.get("text") or ""))
                if stand.send_mode in ("silent", "busy"):   # sms.md промолчал — SMS могла уйти; отказал на время — не ушла
                    self._reply(503, {"ok": False, "code": "sms_retry", "id": 7, "text": "nu",
                                      **({"error": "rate_limit"} if stand.send_mode == "busy" else {})})
                    return
                super()._send(body)

        self.srv.RequestHandlerClass = H

    # ---- «Vizitele mele»: правила сервера ----

    def _z(self) -> str:
        return self.now().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _seq(self) -> int:
        return max([9100] + [e["seq"] for e in self.events] + [v["seq"] for v in self.vis.values()]) + 1

    def v_inbox(self, after: int) -> list[dict]:
        return [{"code": c, "seq": v["seq"], "state": v["state"], "at": v["at"], "until": v["until"], "late": v["late"],
                 "nr": v["nr"]} for c, v in self.vis.items() if v["seq"] > after and v["state"] in ("open", "yes", "no")]

    def v_op(self, op: str, body: dict) -> tuple[int, dict | None]:
        if op == "close":
            self.closed.extend(body.get("codes") or [])
            for c in body.get("codes") or []:
                if c in self.vis:
                    self.vis[c]["state"] = "closed"
            for nr in body.get("nr") or []:
                self.v_drop(nr)
            return 200, {"ok": True}
        if not self.visits:
            return (404, {"detail": "Not Found"}) if op == "set" else (400, {"ok": False, "code": "link_bad", "text": "nu"})
        if self.link_mode == "down":
            return 503, None
        gone_nr = sorted({x["nr"] for x in body["items"] if x["nr"]} - self.phones)
        if op == "new":
            if self.refuse_visits:
                return 429, {"ok": False, "code": self.refuse_visits, "text": "nu"}
            if any(x["until"] <= self._z() for x in body["items"]):
                return 400, {"ok": False, "code": "link_bad", "text": "nu"}
            codes = []
            for x in body["items"]:
                self._n += 1
                code = "V" + "".join(ALPHA[(self._n * 7 + i * 11) % 32] for i in range(5))
                nr = x["nr"] if x["nr"] in self.phones else ""
                self.vis[code] = {"until": x["until"], "ask": x["ask_at"], "way": x["way"], "nr": nr, "lang": x["lang"],
                                  "state": "open", "late": 0, "at": None, "seq": self._seq() if nr else 0}
                codes.append(code)
            return 200, {"ok": True, "host": HOST, "codes": codes, "nr_gone": gone_nr}
        if self.before_set is not None:
            fn, self.before_set = self.before_set, None
            fn()
            gone_nr = sorted({x["nr"] for x in body["items"] if x["nr"]} - self.phones)
        gone = []
        for x in body["items"]:
            v = self.vis.get(x["code"])
            if v is None:
                gone.append(x["code"])
                continue
            if x["until"] != v["until"]:
                v.update(until=x["until"], ask=x["ask_at"], state="open", late=0, at=None)
            else:
                v["ask"] = v["ask"] or x["ask_at"]
                if v["state"] == "closed" and x["until"] > self._z():
                    v.update(state="open", late=0, at=None)
            v.update(way=x["way"], nr=x["nr"] if x["nr"] in self.phones else v["nr"])
        return 200, {"ok": True, "done": len(body["items"]) - len(gone), "gone": gone, "nr_gone": gone_nr}

    def v_sms(self, text: str) -> None:
        for code, v in self.vis.items():
            if f"https://{HOST}/{code}" in text and not v["ask"]:
                v["ask"] = self._z()

    def v_page(self, code: str) -> tuple[str, str, bool]:
        """Что видит пациент: (состояние, начало, есть ли кнопки)."""
        v = self.vis[code]
        can = v["state"] != "closed" and v["until"] > self._z() and "" < v["ask"] <= self._z()
        return v["state"], v["until"], can

    def v_press(self, code: str, state: str, late: int = 0) -> None:
        self.vis[code].update(state=state, late=late, at=self._z(), seq=self._seq())

    def v_keep(self, code: str, nr: str) -> None:
        self.phones.add(nr)
        if self.vis[code]["nr"] != nr:
            self.vis[code].update(nr=nr, seq=self._seq())

    def v_drop(self, nr: str) -> None:
        self.phones.discard(nr)
        for v in self.vis.values():
            if v["nr"] == nr:
                v["nr"] = ""

    def ops(self) -> list[str]:
        return [op for op, _ in self.asked]

    def answer(self, code: str, state: str, at: datetime) -> None:
        seq = (self.events[-1]["seq"] if self.events else 9100) + 1
        self.events.append({"code": code, "seq": seq, "state": state,
                            "at": at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})


# ---------- провод ----------


def suite_wire(res: Result) -> None:
    """core/plink.py: чистый модуль, правило кода, форма ответов, исходы по коду, без редиректов."""
    if not res.ok("исходник провода ссылок нашёлся", WIRE.is_file(), str(WIRE)):
        return
    ts._pure(res, "провод ссылок", WIRE, ts.WIRE_IMPORTS | {"re"})
    res.check("алфавит кода: 32 знака без I O 0 1, длина 6",
              (all(wire.code_ok(c * 6) for c in ALPHA), [wire.code_ok(c * 6) for c in "IO01"],
               wire.code_ok("K7Q2M"), wire.code_ok("K7Q2MXX"), wire.code_ok("k7q2mx")),
              (True, [False] * 4, False, False, False))
    res.check("адрес в SMS — со схемой", wire.url(HOST, "K7Q2MX"), "https://v.dentpilot.md/K7Q2MX")
    res.check("кривой хост или код — пустой адрес",
              [wire.url("evil.md/x", "K7Q2MX"), wire.url(HOST, "K7Q2M0"), wire.url("", "K7Q2MX")], ["", "", ""])
    # телефон и подпись клиники — по правилу сервера: иначе `link_bad`, и все напоминания без ссылки
    res.check("телефон для страницы: первый номер, знаки правила, до 32, без цифр — пусто",
              [wire.page_phone(x) for x in ("022 123 456, 069 123 456", "022/123 456", "+373 (22) 12-34-56",
                                            "tel. 022 123;069", "", None, "fără telefon", "1" * 40)],
              ["022 123 456", "022", "+373 (22) 12-34-56", "022 123", "", "", "", "1" * 32])
    res.check("подпись для страницы: 1–60 знаков", [wire.page_label("x" * 70), wire.page_label("  "),
                                                     wire.page_label("Clinica  Test")],
              ["x" * 60, "Clinica", "Clinica Test"])
    res.check("base_of: /v1/link/ того же сервера", wire.base_of("https://cloud.dentpilot.md/v1/license"),
              "https://cloud.dentpilot.md/v1/link/")
    stand = LinkStand()
    base = stand.base + "/v1/link/"
    try:
        out, body = wire.new(base, ts.TOKEN, "2026-11-09T10:00:00Z", ["ro", "ru"], "Clinica Test", "022")
        res.ok("выдача: два кода по языкам и хост", out == wire.OK and len(body["codes"]) == 2
               and body["host"] == HOST and stand.issued[-1] == {"kind": "confirm", "until": "2026-11-09T10:00:00Z",
                                                                  "langs": ["ro", "ru"], "label": "Clinica Test",
                                                                  "phone": "022"}, repr((out, body, stand.issued)))
        stand.link_mode = "plan"
        out, body = wire.new(base, ts.TOKEN, "2026-11-09T10:00:00Z", ["ro"], "X", "")
        res.check("право снято — DENIED с кодом link_plan", (out, body.get("code")), (wire.DENIED, "link_plan"))
        stand.link_mode = "down"
        res.check("сервер упал — OFFLINE", wire.new(base, ts.TOKEN, "x", ["ro"], "X", "")[0], wire.OFFLINE)
        stand.link_mode = "ok"
        stand.answer("K7Q2MX", "yes", datetime(2026, 11, 6, 8, 4, tzinfo=timezone.utc))
        stand.events.append({"code": "BAD0", "seq": 9300, "state": "yes", "at": "x"})
        stand.events.append({"code": "K7Q2MY", "seq": 9301, "state": "pick", "at": "2026-11-06T08:05:00Z"})
        out, body = wire.inbox(base, ts.TOKEN, 0)
        res.ok("забор: кривой код и незнакомое состояние отброшены, seq — наибольший",
               out == wire.OK and [i["code"] for i in body["items"]] == ["K7Q2MX"] and body["seq"] == 9301,
               repr(body))
        stand.inbox_page = 1
        out, body = wire.inbox(base, ts.TOKEN, 0)
        res.ok("забор частями: одна перемена и more: true", out == wire.OK and len(body["items"]) == 1
               and body["more"] is True, repr(body))
        stand.inbox_page = 0
        stand.inbox_mode = "down"
        res.check("забор: сервер молчит — OFFLINE", wire.inbox(base, ts.TOKEN, 0)[0], wire.OFFLINE)
        res.check("закрытие: только годные коды", (wire.close(base, ts.TOKEN, ["K7Q2MX", "nope"])[0], stand.closed),
                  (wire.OK, ["K7Q2MX"]))
        res.check("редиректу не следует", wire.new(stand.base + "/redir?", ts.TOKEN, "x", ["ro"], "X", "")[0],
                  wire.OFFLINE)
    finally:
        stand.close()


# ---------- живой цикл ----------


def _card(c: Client, day: str, aid: int) -> dict:
    """Поля отметки визита в модели дня (канва и карточка — одним правилом `call_fields`)."""
    found = []

    def walk(x):
        if isinstance(x, dict):
            if x.get("id") == aid and "call_via" in x:
                found.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(day_model(c, day))
    return found[0] if found else {}


def _link_rows(d: pathlib.Path) -> list[dict]:
    return ts._rows(d, "SELECT * FROM sms_links ORDER BY created_at, code")


def _call(d: pathlib.Path, aid: int) -> dict:
    rows = ts._rows(d, "SELECT result, via, actor, at FROM appt_calls WHERE appointment_id = ?", aid)
    return rows[0] if rows else {}


def _calls_events(d: pathlib.Path, pid: int) -> list[tuple]:
    return [(r["actor"], r["text"]) for r in ts._rows(
        d, "SELECT actor, text FROM activity WHERE patient_id = ? AND kind = 'call' ORDER BY id", pid)]


def _sent_for(stand, aid: int, kind: str = "day_before") -> list[str]:
    return [x["json"]["text"] for x in stand.sends if x["json"].get("idem", "").startswith(f"appt:{aid}:{kind}:")]


def _code_of(text: str) -> str:
    for line in text.splitlines():
        for head in ("Confirmare/anulare: ", "Ответить: "):
            if line.startswith(head):
                return line[len(head):].rsplit("/", 1)[-1]
    return ""


def suite_live(res: Result) -> None:
    """Накануне: код до SMS, текст со ссылкой, ответы в журнал, смена ответа, звонок стойки,
    перенос, сервер молчит, право снято, стирание; в день визита ссылки нет."""
    stand = LinkStand()
    renew = {"url": stand.url, "token": ts.TOKEN}
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_plink_"))
    env = {**ts.KEY_ENV, **ts.TICK, "DENTART_PLINK_TICK_S": "0.3", "DENTART_SHELL_TOKEN": SHELL_TOKEN}
    fri, mon = (2026, 11, 6), (2026, 11, 9)
    sms = {"day_before": {"on": True, "hour": 10, "variant": "standard"},
           "same_day": {"on": True, "hours": 2, "variant": "standard"}, "phone_line": True,
           "link": {"confirm": True}}
    try:
        ts._clinic_weekdays(d, sms)
        _license(d, renew, {"sms_link": 400})
        with Clock(ts._at(*fri, 9, 0)) as clock:
            with Server(dir_=d, env=env) as s:
                c = Client(s.url).login()
                data = ts._wait(lambda: (ts._j(c.get("/api/settings/sms"))["data"] or {}).get("link", {}).get("on")
                                and ts._j(c.get("/api/settings/sms"))["data"]) or ts._j(c.get("/api/settings/sms"))["data"]
                res.ok("экран: право Premium есть, галочка стоит, ссылка работает, 2 части",
                       data["link"]["allowed"] and data["link"]["confirm"] and data["link"]["on"]
                       and data["link"]["parts"] == 2 and data["link"]["until"], repr(data.get("link")))
                res.ok("прогноз: накануне — 2 части (ссылка), в день визита — 1",
                       data["forecast"]["parts"] == {"day_before": 2, "same_day": 1}, repr(data["forecast"]))
                for day, hh, name, phone in ((mon, "12:00", "Link Alfa", "069100111"),
                                             (mon, "12:00", "Link Beta", "069100222"),
                                             (mon, "13:00", "Link Gamma", "069100333"),
                                             (mon, "14:00", "Link Delta", "069100444")):
                    r = add_appt(c, "2026-11-09", hh, name, phone, doctor="d3" if name == "Link Beta" else "d2")
                    res.check(f"визит {name} записан", r.msg, "ok")
                a, b, g, dl = (appt_id(c, "2026-11-09", n) for n in ("Link Alfa", "Link Beta", "Link Gamma", "Link Delta"))
                con = ts._db(d)
                con.execute("UPDATE patients SET lang = 'ru' WHERE phone LIKE '%100222%'")
                con.commit()
                con.close()
                time.sleep(1.0)
                res.ok("до часа X ни кода, ни SMS", not stand.issued and not stand.sends and not _link_rows(d),
                       repr(stand.issued))

                # ---- час X: коды до SMS, текст со ссылкой ----
                clock.set(ts._at(*fri, 10, 0, 30))
                res.ok("в 10:00 ушли четыре напоминания", ts._wait(lambda: len(stand.sends) >= 4), repr(stand.sends))
                res.ok("коды выданы запросом на каждое начало визита: until — начало, подпись и телефон клиники",
                       sorted((x["until"], tuple(sorted(x["langs"]))) for x in stand.issued)
                       == [("2026-11-09T10:00:00Z", ("ro", "ru")), ("2026-11-09T11:00:00Z", ("ro",)),
                           ("2026-11-09T12:00:00Z", ("ro",))]
                       and all(x["kind"] == "confirm" and x["label"] == "Clinica Test"
                               and x["phone"] == "+373 60 000 000" for x in stand.issued), repr(stand.issued))
                ta, tb = (_sent_for(stand, a) or [""])[0], (_sent_for(stand, b) or [""])[0]
                rows = {r["appt_id"]: r for r in _link_rows(d)}
                res.ok("текст RO: Detaliat со ссылкой, ссылка строкой выше «Anulare», ровно 2 части",
                       ta.startswith("Buna ziua! Clinica Test va reaminteste de programarea dvs.:\nluni, 09.11, ora 12:00.")
                       and f"\nConfirmare/anulare: https://{HOST}/{rows.get(a, {}).get('code')}\nAnulare: +373 60 000 000" in ta
                       and ta.endswith("Anulare: +373 60 000 000") and ts.rule.parts(ta)[2] == 2, repr(ta))
                res.ok("текст RU: «Ответить:» и код его языка", f"\nОтветить: https://{HOST}/{rows.get(b, {}).get('code')}" in tb
                       and stand.codes.get(rows.get(b, {}).get("code")) == "ru" and ts.rule.parts(tb)[2] == 2, repr(tb))
                res.ok("строка кода у визита: начало, срок — начало визита, open",
                       rows.get(a, {}).get("starts_key") == "2026-11-09T10:00:00Z" and rows[a]["state"] == "open"
                       and rows[a]["until_at"].startswith("2026-11-09T10:00:00"), repr(rows.get(a)))
                time.sleep(1.0)
                res.check("коды не множатся следующими проходами", len(stand.issued), 3)

                # ---- ответы: сервер молчит, потом «Vin» ----
                stand.inbox_mode = "down"
                stand.answer(rows[a]["code"], "yes", ts._at(*fri, 10, 4))
                time.sleep(1.5)
                res.ok("забор: сервер молчит — отметки нет, журнал работает",
                       not _call(d, a) and c.get("/admin").status == 200 and stand.inbox_calls, repr(_call(d, a)))
                stand.inbox_mode = "ok"
                got = ts._wait(lambda: _call(d, a).get("result") == "ok")
                res.ok("«Vin» → отметка ok · sms, подпись pacient, время нажатия",
                       got and _call(d, a)["via"] == "sms" and _call(d, a)["actor"] == "pacient"
                       and _call(d, a)["at"].startswith("2026-11-06T08:04"), repr(_call(d, a)))
                pa = pid_by_phone(c, "069100111")
                res.check("летопись готовой строкой, автор pacient", _calls_events(d, pa),
                          [("pacient", "Confirmare prin SMS (09.11 12:00): confirmat")])
                card = _card(c, "2026-11-09", a)
                res.check("окно визита: call / call_via / call_at", (card.get("call"), card.get("call_via"),
                                                                    card.get("call_at")), ("ok", "sms", "06.11, 10:04"))
                ans = panel_live(c)["desk"]["answers"]
                res.check("плашка «пациент ответил»: визит, день словом, отметка, время нажатия (UTC)",
                          [(x["id"], x["name"], x["when"], x["call"], x["answer_at"]) for x in ans or []],
                          [(a, "Link Alfa", "luni 09.11, 12:00", "ok", "2026-11-06T08:04:00Z")])
                h = c.get("/api/schedule/live?screen=panel").header("X-DP-Hash")
                res.check("живой канал неподвижен после ответа: второй опрос — 204",
                          c.get("/api/schedule/live?screen=panel", {"X-DP-Hash": h}).status, 204)

                # ---- смена ответа: «Nu pot veni» ----
                clock.set(ts._at(*fri, 10, 6, 30))
                stand.answer(rows[a]["code"], "no", ts._at(*fri, 10, 6))
                got = ts._wait(lambda: _call(d, a).get("result") == "cant")
                res.ok("смена ответа: последняя перемена побеждает — cant · sms", got and _call(d, a)["via"] == "sms",
                       repr(_call(d, a)))
                res.check("летопись: вторая строка", _calls_events(d, pa)[-1],
                          ("pacient", "Confirmare prin SMS (09.11 12:00): nu poate veni"))
                # второй «Nu pot veni» — у визита в 14:00: он обязан встать выше неотмеченного 12:00
                stand.answer(rows[dl]["code"], "no", ts._at(*fri, 10, 6))
                ts._wait(lambda: _call(d, dl).get("result") == "cant")
                conf = panel_live(c)["desk"]["confirm"]
                order = [x["id"] for x in conf["items"]]
                res.ok("«De confirmat»: «Nu poate veni» первыми (и 14:00 выше неотмеченного 12:00), счётчик n_cant",
                       order[:2] == [a, dl] and conf["items"][0]["call"] == "cant"
                       and conf["items"][0]["call_via"] == "sms" and conf["n_cant"] == 2, repr(conf))
                res.ok("окно визита: статус не тронут — программа ничего не отменяет",
                       ts._rows(d, "SELECT status FROM appointments WHERE id = ?", a)[0]["status"] == "confirmed")
                notes = ts._j(c.get("/shell/notices", {"X-DentPilot-Shell": SHELL_TOKEN}))
                item = next((i for i in notes.get("items", []) if i["id"].startswith("plink:no:")), None)
                res.ok("уведомление у часов на «Nu pot veni» — без имени пациента",
                       item is not None and "Link Alfa" not in json.dumps(item, ensure_ascii=False), repr(notes))

                ans = panel_live(c)["desk"]["answers"]
                res.check("плашки: «Nu pot veni» двоих, по времени нажатия",
                          [(x["id"], x["call"]) for x in ans or []], [(a, "cant"), (dl, "cant")])
                cur = ts._j(c.get("/api/settings/sms"))["data"]["settings"]
                r = c.post_json("/api/settings/sms", {**cur, "link": {"confirm": True, "notify": False}})
                res.ok("галочка плашек выключена — answers: null, ссылка работает",
                       r.msg == "ok_sms" and panel_live(c)["desk"]["answers"] is None
                       and ts._j(r)["data"]["link"]["on"] and not ts._j(r)["data"]["link"]["notify_on"],
                       repr(ts._j(r)["data"]["link"]))
                c.post_json("/api/settings/sms", {**cur, "link": {"confirm": True, "notify": True}})

                # ---- звонок стойки новее ответа ----
                clock.set(ts._at(*fri, 10, 9))
                r = c.post_json(f"/api/schedule/desk/call/{a}?screen=panel", {"result": "ok"})
                res.check("стойка дозвонилась", r.status, 200)
                stand.answer(rows[a]["code"], "yes", ts._at(*fri, 10, 7))
                time.sleep(1.5)
                res.ok("ответ, нажатый раньше звонка, звонок не перебивает: отметка стойки, канал ''",
                       _call(d, a).get("via") == "" and _call(d, a).get("result") == "ok"
                       and _call(d, a).get("actor") != "pacient", repr(_call(d, a)))

                # ---- перенос после отправки: старая ссылка закрыта, новая — новым кодом ----
                old = rows[g]["code"]
                r = c.post_json(f"/api/schedule/appointments/{g}/move?date=2026-11-09",
                                {"date": "2026-11-09", "time": "16:00", "doctor": "d2"})
                res.check("перенос Gamma на 16:00", r.msg, "ok_move")
                res.ok("старый код закрыт на сервере", ts._wait(lambda: old in stand.closed), repr(stand.closed))
                res.ok("у себя: closed и подтверждён сервером", ts._wait(lambda: next(
                    (x for x in _link_rows(d) if x["code"] == old and x["state"] == "closed" and x["shut_at"]), None)),
                       repr(_link_rows(d)))
                got = ts._wait(lambda: len(_sent_for(stand, g)) >= 2)
                new_code = _code_of(_sent_for(stand, g)[-1]) if got else ""
                res.ok("новое напоминание — с новым кодом и новым часом",
                       got and new_code and new_code != old and "ora 16:00" in _sent_for(stand, g)[-1],
                       repr(_sent_for(stand, g)))
                stand.answer(old, "yes", ts._at(*fri, 10, 12))
                time.sleep(1.5)
                res.ok("ответ по старому коду отметку не ставит", not _call(d, g), repr(_call(d, g)))

                # ---- сервер ссылок молчит: нет кода — нет строки ----
                stand.link_mode = "down"
                add_appt(c, "2026-11-09", "15:30", "Link Eps", "069100555", doctor="d4")
                e = appt_id(c, "2026-11-09", "Link Eps")
                time.sleep(1.5)
                res.ok("сервер ссылок молчит: SMS не ушла, в очереди строки нет",
                       not _sent_for(stand, e) and not ts._rows(d, "SELECT id FROM sms_log WHERE appt_id = ?", e),
                       repr(_sent_for(stand, e)))
                stand.link_mode = "ok"
                res.ok("сервер ответил — SMS со ссылкой", ts._wait(lambda: _code_of((_sent_for(stand, e) or [""])[0])),
                       repr(_sent_for(stand, e)))

                # ---- право снято на сервере: обычный текст ----
                stand.link_mode = "plan"
                add_appt(c, "2026-11-09", "17:00", "Link Zeta", "069100666", doctor="d4")
                z = appt_id(c, "2026-11-09", "Link Zeta")
                got = ts._wait(lambda: _sent_for(stand, z))
                tz_ = (got or [""])[0]
                res.ok("link_plan: обычный текст выбранного варианта, без ссылки, одна часть",
                       got and "Confirmare/anulare" not in tz_ and tz_.startswith("Buna ziua! Clinica Test va reaminteste ca")
                       and ts.rule.parts(tz_)[2] == 1, repr(tz_))
                res.ok("и кода у визита нет", not [x for x in _link_rows(d) if x["appt_id"] == z])
                stand.link_mode = "ok"

                # ---- стирание пациента: код закрыт на сервере ----
                pd = pid_by_phone(c, "069100444")
                dcode = next(x["code"] for x in _link_rows(d) if x["appt_id"] == dl)
                r = c.post_json(f"/api/patients/{pd}/erase", {"confirm": "STERG"})
                res.check("пациент без лечения стёрт", r.msg, "ok_del")
                res.ok("строк кода стёртого нет", not [x for x in _link_rows(d) if x["code"] == dcode])
                res.ok("его код закрыт на сервере, список закрытия пуст",
                       ts._wait(lambda: dcode in stand.closed)
                       and ts._wait(lambda: not (ts._rows(d, "SELECT value FROM schema_meta WHERE key = 'plink_close'")
                                                 or [{"value": ""}])[0]["value"]), repr(stand.closed))
                log = s.log_text()
                codes = [x["code"] for x in _link_rows(d)] + [old, dcode]
                res.ok("в логе сервера нет ни кода, ни адреса ссылки",
                       not any(cd in log for cd in codes) and HOST not in log and "Traceback" not in log, log[-600:])

            # ---- понедельник: «În ziua vizitei» ссылку не несёт ----
            clock.set(ts._at(*mon, 10, 0, 30))
            with Server(dir_=d, env=env) as s:
                got = ts._wait(lambda: _sent_for(stand, b, "same_day"))
                res.ok("в день визита — обычный текст без ссылки",
                       got and "Ответить" not in got[0] and "Confirmare/anulare" not in got[0], repr(got))
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_cant(res: Result) -> None:
    """«Nu pot veni» ссылкой: напоминание «în ziua vizitei» не уходит; передумал, дозвонились, перенесли — уходит."""
    stand = LinkStand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_plink4_"))
    env = {**ts.KEY_ENV, **ts.TICK, "DENTART_PLINK_TICK_S": "0.3"}
    fri, mon, day = (2026, 11, 6), (2026, 11, 9), "2026-11-09"
    try:
        ts._clinic_weekdays(d, {"day_before": {"on": True, "hour": 10, "variant": "standard"},
                                "same_day": {"on": True, "hours": 2, "variant": "standard"},
                                "phone_line": True, "link": {"confirm": True}})
        _license(d, {"url": stand.url, "token": ts.TOKEN}, {"sms_link": 400})
        with Clock(ts._at(*fri, 9, 0)) as clock, Server(dir_=d, env=env) as s:
            c = Client(s.url).login()
            aid = {}
            for name, hh, doc, phone in (("Cant Alfa", "12:00", "d2", "069400111"), ("Cant Beta", "12:00", "d3", "069400222"),
                                         ("Cant Gamma", "12:00", "d4", "069400333"), ("Cant Delta", "13:00", "d2", "069400444"),
                                         ("Cant Eps", "15:00", "d3", "069400555")):
                res.check(f"визит {name} записан", add_appt(c, day, hh, name, phone, doctor=doc).msg, "ok")
                aid[name] = appt_id(c, day, name)
            a, b, g, dl, e = aid.values()
            clock.set(ts._at(*fri, 10, 0, 30))
            res.ok("накануне — пять SMS со ссылкой", ts._wait(lambda: all(_sent_for(stand, x) for x in aid.values())),
                   repr(stand.sends))
            code = {x: _code_of(_sent_for(stand, x)[0]) for x in aid.values()}
            for x in (a, b, g, dl):
                stand.answer(code[x], "no", ts._at(*fri, 10, 5))
            res.ok("четверо ответили «Nu pot veni»",
                   ts._wait(lambda: all(_call(d, x).get("result") == "cant" for x in (a, b, g, dl))))
            clock.set(ts._at(*fri, 10, 20))
            stand.answer(code[b], "yes", ts._at(*fri, 10, 15))
            res.ok("Beta передумал — «Vin»", ts._wait(lambda: _call(d, b).get("result") == "ok"))
            r = c.post_json(f"/api/schedule/desk/call/{dl}?screen=panel", {"result": "ok"})
            res.check("стойка дозвонилась Delta — придёт", (r.status, _call(d, dl).get("result")), (200, "ok"))
            r = c.post_json(f"/api/schedule/appointments/{g}/move?date={day}", {"date": day, "time": "14:00", "doctor": "d4"})
            res.check("Gamma перенесён на 14:00", r.msg, "ok_move")
            res.ok("перенесённому — новое напоминание накануне", ts._wait(lambda: len(_sent_for(stand, g)) >= 2),
                   repr(_sent_for(stand, g)))

            clock.set(ts._at(*mon, 10, 0, 30))
            res.ok("понедельник: передумавшему Beta — «în ziua vizitei»",
                   ts._wait(lambda: _sent_for(stand, b, "same_day")), repr(stand.sends[-2:]))
            time.sleep(1.0)
            res.check("ответившему «Nu pot veni» напоминание о визите не уходит", _sent_for(stand, a, "same_day"), [])
            clock.set(ts._at(*mon, 12, 0, 30))
            res.ok("дозвонившемуся и перенесённому — уходит",
                   ts._wait(lambda: _sent_for(stand, dl, "same_day") and _sent_for(stand, g, "same_day")),
                   repr(stand.sends[-3:]))

            # ---- SMS уже в очереди, сервер SMS молчит, и тут приходит отказ ----
            stand.send_mode = "down"
            clock.set(ts._at(*mon, 13, 0, 30))
            queued = lambda: ts._rows(d, "SELECT state FROM sms_log WHERE appt_id = ? AND kind = 'same_day'", e)  # noqa: E731
            res.ok("Eps: строка ждёт в очереди", ts._wait(lambda: queued() == [{"state": "queued"}]), repr(queued()))
            stand.answer(code[e], "no", ts._at(*mon, 13, 1))
            res.ok("Eps ответил «Nu pot veni»", ts._wait(lambda: _call(d, e).get("result") == "cant"))
            n = len(_sent_for(stand, e, "same_day"))
            stand.send_mode = "ok"
            res.ok("строка снята из очереди без отправки", ts._wait(lambda: queued() == []), repr(queued()))
            time.sleep(1.0)
            res.ok("и после ожившего сервера SMS не ушла", len(_sent_for(stand, e, "same_day")) <= n + 1 and queued() == [],
                   repr(queued()))
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_late(res: Result) -> None:
    """Сервер ссылок молчит весь вечер: до последнего часа окна SMS нет, в 20:00 — «Detaliat» без
    ссылки, ровно одна, кода не просят и потом. Сервер ожил в 19:30 — SMS со ссылкой. Телефон
    клиники в профиле двумя номерами — серверу первый. Забор частями (`more`) — в том же тике."""
    stand = LinkStand()
    renew = {"url": stand.url, "token": ts.TOKEN}
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_plink3_"))
    env = {**ts.KEY_ENV, **ts.TICK, "DENTART_PLINK_TICK_S": "3"}
    try:
        ts._clinic_weekdays(d, {"day_before": {"on": True, "hour": 10, "variant": "standard"},
                                "same_day": {"on": False}, "phone_line": True, "link": {"confirm": True}})
        cfg = json.loads((d / "clinic.json").read_text(encoding="utf-8"))
        cfg["phone"] = "022 123 456, 069 123 456"
        (d / "clinic.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        _license(d, renew, {"sms_link": 400})
        stand.link_mode = "down"
        with Clock(ts._at(2026, 11, 6, 9, 0)) as clock:
            with Server(dir_=d, env=env) as s:
                c = Client(s.url).login()
                add_appt(c, "2026-11-09", "12:00", "Late Alfa", "069300111")
                x = appt_id(c, "2026-11-09", "Late Alfa")
                for hh, mm in ((10, 0), (19, 59)):
                    clock.set(ts._at(2026, 11, 6, hh, mm, 30))
                    time.sleep(1.5)
                    res.ok(f"сервер ссылок молчит, {hh:02}:{mm:02} — SMS нет", not _sent_for(stand, x),
                           repr(_sent_for(stand, x)))
                clock.set(ts._at(2026, 11, 6, 20, 0, 30))
                got = ts._wait(lambda: _sent_for(stand, x))
                text = (got or [""])[0]
                res.ok("20:00 — «Detaliat» без ссылки, «Anulare» по галочке, ровно 2 части",
                       text.startswith("Buna ziua! Clinica Test va reaminteste de programarea dvs.:\nluni, 09.11")
                       and "Daca nu puteti veni, anuntati-ne din timp" in text and "Confirmare/anulare" not in text
                       and text.endswith("\nAnulare: 022 123 456, 069 123 456") and ts.rule.parts(text)[2] == 2,
                       repr(text))
                res.ok("кода у визита нет", not [r for r in _link_rows(d) if r["appt_id"] == x])
                asked = len(stand.issued)
                stand.link_mode = "ok"
                clock.set(ts._at(2026, 11, 6, 20, 5))
                time.sleep(1.5)
                res.check("сервер ожил — второй SMS нет, кода этому визиту не просят",
                          (len(_sent_for(stand, x)), len(stand.issued) - asked), (1, 0))
                res.ok("лог: исход словом, без кода", "sent without it: 1" in s.log_text(), s.log_text()[-400:])

                # ---- понедельник: сервер ожил в 19:30 — со ссылкой ----
                stand.link_mode = "down"
                clock.set(ts._at(2026, 11, 9, 9, 0))
                add_appt(c, "2026-11-10", "12:00", "Late Beta", "069300222")
                add_appt(c, "2026-11-10", "12:00", "Late Gamma", "069300333", doctor="d3")
                y = appt_id(c, "2026-11-10", "Late Beta")
                z = appt_id(c, "2026-11-10", "Late Gamma")
                clock.set(ts._at(2026, 11, 9, 10, 0, 30))
                time.sleep(1.5)
                res.ok("понедельник 10:00, сервер ссылок молчит — SMS нет", not _sent_for(stand, y))
                stand.link_mode = "ok"
                clock.set(ts._at(2026, 11, 9, 19, 30))
                got = ts._wait(lambda: _sent_for(stand, y) and _sent_for(stand, z))
                res.ok("сервер ожил в 19:30 — SMS со ссылкой", got and _code_of(_sent_for(stand, y)[0])
                       and _code_of(_sent_for(stand, z)[0]), repr(_sent_for(stand, y)))
                res.ok("серверу — первый номер клиники и подпись SMS",
                       stand.issued and stand.issued[-1]["phone"] == "022 123 456"
                       and stand.issued[-1]["label"] == "Clinica Test", repr(stand.issued[-1:]))

                # ---- забор частями: две перемены, по одной за ответ — обе в одном тике ----
                stand.inbox_page = 1
                n0 = len(stand.inbox_calls)
                stand.answer(_code_of(_sent_for(stand, y)[0]), "yes", ts._at(2026, 11, 9, 19, 31))
                stand.answer(_code_of(_sent_for(stand, z)[0]), "no", ts._at(2026, 11, 9, 19, 31))
                got = ts._wait(lambda: _call(d, y).get("result") == "ok" and _call(d, z).get("result") == "cant",
                               timeout=8)
                burst = [t for t in stand.inbox_times[n0:]]
                res.ok("more: true — вторая порция забрана тем же тиком, не через 3 с",
                       got and len(burst) >= 2 and any(b - a < 1.0 for a, b in zip(burst, burst[1:])),
                       repr((stand.inbox_calls[n0:], [round(b - burst[0], 2) for b in burst])))
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_rights(res: Result) -> None:
    """Без права `sms_link` (Plus): галочка не действует — текст без ссылки, кодов не просят."""
    stand = LinkStand()
    renew = {"url": stand.url, "token": ts.TOKEN}
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_plink2_"))
    env = {**ts.KEY_ENV, **ts.TICK, "DENTART_PLINK_TICK_S": "0.3"}
    try:
        ts._clinic_weekdays(d, {"day_before": {"on": True, "hour": 10, "variant": "detaliat"},
                                "link": {"confirm": True}})
        _license(d, renew, {})
        with Clock(ts._at(2026, 11, 6, 10, 0, 30)):
            with Server(dir_=d, env=env) as s:
                c = Client(s.url).login()
                add_appt(c, "2026-11-09", "12:00", "Plus Alfa", "069200111")
                got = ts._wait(lambda: stand.sends)
                text = got[0]["json"]["text"] if got else ""
                res.ok("Plus: Detaliat без ссылки, ровно 2 части, кодов не просили",
                       got and "Confirmare/anulare" not in text and "10 minute mai devreme" in text
                       and ts.rule.parts(text)[2] == 2 and not stand.issued, repr(text))
                data = ts._j(c.get("/api/settings/sms"))["data"]
                res.ok("экран Plus: права нет, галочка в файле, ссылка не работает",
                       not data["link"]["allowed"] and data["link"]["confirm"] and not data["link"]["on"],
                       repr(data["link"]))
                res.check("прогноз Plus: накануне — по варианту Detaliat", data["forecast"]["parts"]["day_before"], 2)
                time.sleep(1.0)
                res.check("забор ответов без права не идёт", stand.inbox_calls, [])
    finally:
        stand.close()
        _rmtree_settled(d)



# ---------- «Vizitele mele»: сверка визитов с сервером ----------

FRI, MON = (2026, 11, 6), (2026, 11, 9)
NR_A, NR_B, NR_C = "A" * 22, "B" * 22, "C" * 22


class VWorld:
    """Программа без HTTP: база, лицензия и два цикла под поддельными часами; проходы зовёт сцена."""

    def __init__(self, d: pathlib.Path):
        self.d, self.out, self.n = d, [], 0
        self.stand = LinkStand(visits=True)
        self.clock = Clock(ts._at(*FRI, 9, 0))
        self.clock.file = pathlib.Path(os.environ["FAKECLOCK_FILE"])
        self.clock.set(self.clock._at)
        self.stand.now = lambda: self.clock.now(timezone.utc)
        self.said: list[str] = []
        world = self

        class H(logging.Handler):
            def emit(self, rec):
                world.said.append(self.format(rec))
        logging.getLogger().addHandler(H())
        logging.getLogger().setLevel(logging.INFO)
        self.right({"sms_link": 400})

    def right(self, features: dict) -> None:
        _license(self.d, {"url": self.stand.url, "token": ts.TOKEN}, features)

    def check(self, label, got, want) -> None:
        self.out.append([label, got == want, f"получено {got!r}, ожидалось {want!r}"])

    async def up(self) -> None:
        from app import db
        from app import engine as eng
        from app.core import license as lic
        from app.core import plink_loop, sms_loop
        from app.modules.schedule import plink as writer
        self.db, self.eng, self.lic, self.pl, self.sl = db, eng, lic, plink_loop, sms_loop
        plink_loop._srv.update(old=None, deny=None, full=True)
        plink_loop._pulled["at"] = None
        await db.init([])
        await lic.startup()
        plink_loop.attach(apply=writer.apply, offer=None)
        await plink_loop.startup()
        await sms_loop.startup()

    async def plan(self, features: dict) -> None:
        self.right(features)
        await self.lic.refresh()

    def link(self, **kw) -> None:
        self.eng.CONFIG["sms"]["link"].update(kw)

    def at(self, day: tuple, h: int, m: int = 0) -> None:
        self.clock.set(ts._at(*day, h, m))

    async def visit(self, name: str, phone: str, day: tuple, hour: int, doctor: str = "d1", lang: str = "ro") -> tuple[int, int]:
        aid = await self.db.create_appointment(f"tel:{phone}:{name}", name, phone, lang, "Consultație", "Dr. " + doctor,
                                               ts._at(*day, hour), doctor_id=doctor)
        assert isinstance(aid, int), aid
        return await self.db._fetchval("SELECT patient_id FROM appointments WHERE id = ?", aid), aid

    async def move(self, aid: int, day: tuple, hour: int) -> None:
        got = await self.db.move_appointment(aid, "d1", "Dr. d1", ts._at(*day, hour))
        assert got == "", got

    async def link_tick(self, n: int = 1) -> None:
        for _ in range(n):
            await self.pl.tick()

    async def sms_tick(self) -> None:
        await self.sl.tick()

    async def code(self, aid: int) -> str:
        return await self.db._fetchval("SELECT code FROM visit_codes WHERE appt_id = ?", aid) or ""

    async def mark(self, aid: int) -> tuple:
        c = (await self.db.appt_calls([aid])).get(aid)
        return (c["result"], c["via"]) if c else ()

    async def eve(self, name: str = "Vizita Unu", phone: str = "069500111", hour: int = 12) -> tuple[int, int, str]:
        """Пятница 10:00: SMS накануне ушла со ссылкой на визит понедельника."""
        self.at(FRI, 9)
        pid, aid = await self.visit(name, phone, MON, hour)
        self.at(FRI, 10, 1)
        await self.sms_tick()
        return pid, aid, await self.code(aid)

    def texts(self, aid: int, kind: str = "day_before") -> list[str]:
        return _sent_for(self.stand, aid, kind)


def _utc(day: tuple, hour: int) -> str:
    return ts._at(*day, hour).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def suite_polls_plan(res: Result) -> None:
    """Опрос колокольчика, канал журнала и проход цикла идут от своих строк и не читают все визиты клиники."""
    from app.db import notices as bell
    from app.db import plink as rows
    now, far = ts._at(*FRI, 9), ts._at(*FRI, 9) + timedelta(days=390)
    asked: list = []

    async def fetch(sql: str, *args) -> list:
        asked.append((sql, args))
        return [{"n": 0, "hot": 0}] if "AS hot" in sql else []

    def sql_of(mod, call) -> tuple:
        real, mod._fetch = mod._fetch, fetch
        try:
            asyncio.run(call)
        finally:
            mod._fetch = real
        return asked.pop()

    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_polls_"))
    try:
        with Clock(now), Server(dir_=d) as s:
            c, day = Client(s.url).login(), "2026-11-09"
            for t, name, phone in (("12:00", "Pl Unu", "069170501"), ("10:00", "Pl Doi", "069170502"), ("15:00", "Pl Trei", "069170503")):
                add_appt(c, day, t, name, phone)
            one, two, three = (appt_id(c, day, n) for n in ("Pl Unu", "Pl Doi", "Pl Trei"))
            for aid, minutes, back in ((one, 10, 3), (two, 20, 1), (three, 30, 2)):
                said_late(s, aid, minutes, now - timedelta(minutes=back))
        con = sqlite3.connect(str(d / "dental.db"))
        try:
            for i, aid in enumerate((one, two, three)):
                con.execute("""INSERT INTO sms_links(code, kind, appt_id, patient_id, starts_key, until_at, created_at)
                               SELECT ?, 'visit', id, patient_id, strftime('%Y-%m-%dT%H:%M:%SZ', starts_at), starts_at, created_at
                                 FROM appointments WHERE id = ?""", (f"PLANA{i + 2}", aid))
                con.execute("INSERT INTO visit_codes(code, appt_id, patient_id) SELECT ?, id, patient_id FROM appointments WHERE id = ?",
                            (f"PLANA{i + 2}", aid))
            sql, args = sql_of(rows, rows.visit_pace(now, now, now))
            res.check("«пора ли спросить ответы» — от кодов визитов, не от всех SMS",
                      [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, args)][0], "SCAN v")
            for label, (sql, args), start, want in (
                    ("колокольчик, «Întârzii» — новое выше", sql_of(bell, bell.notice_lates(now - timedelta(hours=1))), "SCAN t", [two, three, one]),
                    ("канал журнала, «Întârzii» дня", sql_of(rows, rows.visit_late_open([one, two])), "", None),
                    ("сверка с сервером — по времени визита", sql_of(rows, rows.visit_rows(now, far)), "SCAN v", ["PLANA3", "PLANA2", "PLANA4"]),
                    ("сверка одного визита", sql_of(rows, rows.visit_rows(now, far, [one])),
                     "SEARCH v USING INDEX ix_visit_codes_appt (appt_id=?)", ["PLANA2"])):
                plan = [r[3] for r in con.execute("EXPLAIN QUERY PLAN " + sql, args)]
                res.check(f"{label}: визит — только по номеру", [p for p in plan if p.split()[1] == "a"],
                          ["SEARCH a USING INTEGER PRIMARY KEY (rowid=?)"])
                if want:
                    res.check(f"{label}: начинает со своих строк", plan[0], start)
                    res.check(f"{label}: строки и порядок", [r[0] for r in con.execute(sql, args)], want)
        finally:
            con.close()
    finally:
        _rmtree_settled(d)


async def _v_eve(w: VWorld) -> None:
    """SMS накануне: код до очереди, состав запроса, вопрос от SMS, ответы и «Întârzii»; без причины к серверу не ходим."""
    pid, aid = await w.visit("Vizita Unu", "069500111", MON, 12)
    await w.link_tick(3)
    w.check("ни SMS, ни номера телефона — сервер о визите не знает и ответов не спрашивают", (w.stand.asked, w.stand.inbox_calls), ([], []))
    w.at(FRI, 10, 1)
    await w.sms_tick()
    code = await w.code(aid)
    w.check("запрос выдачи: только час, язык, «Cum ajung», номер телефона, подпись и телефон клиники", w.stand.asked,
            [("new", {"kind": "visit", "label": "Clinica Test", "phone": "+373 60 000 000",
                      "items": [{"until": _utc(MON, 12), "lang": "ro", "ask_at": "", "way": False, "nr": ""}]})])
    w.check("SMS одна, со ссылкой на визит", (len(w.texts(aid)), _code_of(w.texts(aid)[0]), code != ""), (1, code, True))
    w.check("SMS принята — у пациента вопрос", w.stand.v_page(code), ("open", _utc(MON, 12), True))
    await w.sms_tick()
    await w.link_tick(3)
    w.check("повтор прохода: ни второй SMS, ни второго кода", (len(w.stand.sends), w.stand.ops().count("new")), (1, 1))
    w.stand.v_press(code, "yes")
    await w.link_tick()
    w.check("«Vin» — отметка pacient", await w.mark(aid), ("ok", "sms"))
    n = len(w.stand.asked)
    await w.link_tick(3)
    w.check("дальше сверять нечего", w.stand.asked[n:], [])
    w.at(MON, 9)
    w.stand.v_press(code, "yes", 20)
    await w.link_tick()
    got = (await w.db.visit_late_open([aid])).get(aid)
    w.check("«Întârzii 20 de minute» — и отметка, и минуты", (await w.mark(aid), got and got["minutes"]), (("ok", "sms"), 20))
    w.stand.v_keep(code, NR_A)
    await w.link_tick()
    ev = [r["text"] for r in await w.db._fetch("SELECT text FROM activity WHERE kind = 'call' ORDER BY id")]
    w.check("летопись: два ответа; выбор хранить визиты на телефоне — не ответ", ev,
            ["Răspunsul pacientului (09.11 12:00): confirmat", "Răspunsul pacientului (09.11 12:00): confirmat, întârzie 20 min"])
    w.check("крестик стойки", (await w.db.visit_late_shut(aid, 10), await w.db.visit_late_shut(aid, 20), await w.db.visit_late_open([aid]),
                               await w.db.visit_late_shut(aid, 20)), (False, True, {}, False))
    w.stand.v_press(code, "yes", 0)
    await w.link_tick()
    w.check("«Ajung la timp» — минут нет", await w.db._fetchval("SELECT COUNT(*) FROM visit_late"), 0)
    w.stand.v_press(code, "no")
    await w.link_tick()
    w.check("«Nu pot veni»", (await w.mark(aid), await w.db.plink_no_at(aid) is not None), (("cant", "sms"), True))
    await w.sms_tick()
    w.check("и напоминание в день визита не идёт", w.texts(aid, "same_day"), [])


async def _v_move(w: VWorld) -> None:
    """Перенос: код прежний, час и вопрос — по SMS о нынешнем часе."""
    pid, aid, code = await w.eve()
    w.stand.v_press(code, "yes")
    await w.link_tick()
    await w.move(aid, MON, 16)
    await w.link_tick()
    w.check("перенос после SMS: код тот же, час новый, вопроса и ответа нет", w.stand.v_page(code), ("open", _utc(MON, 16), False))
    w.check("код не закрывался", (w.stand.closed, await w.code(aid)), ([], code))
    w.stand.vis[code].update(state="yes", at=w.stand._z(), until=_utc(MON, 12), seq=w.stand._seq())
    await w.db._execute("DELETE FROM appt_calls")
    await w.link_tick()
    w.check("ответ на прежний час отметки не ставит", await w.mark(aid), ())
    w.stand.vis[code].update(state="open", at=None, until=_utc(MON, 16))
    await w.sms_tick()
    w.check("окно открыто: новая SMS с тем же кодом — вопрос снова есть",
            ([_code_of(t) for t in w.texts(aid)], "ora 16:00" in w.texts(aid)[-1], w.stand.v_page(code)[2]), ([code, code], True, True))
    w.at(FRI, 22)
    await w.move(aid, MON, 10)
    await w.link_tick()
    await w.sms_tick()
    w.check("перенос ночью: новый час, кнопок нет, SMS накануне не будет", (w.stand.v_page(code), len(w.texts(aid))),
            (("open", _utc(MON, 10), False), 2))
    await w.move(aid, MON, 16)
    await w.link_tick()
    w.check("туда и обратно: тот же код, вопрос снова есть — SMS об этом часе у пациента", w.stand.v_page(code), ("open", _utc(MON, 16), True))
    w.stand.v_press(code, "yes")
    w.at(FRI, 22, 10)
    await w.link_tick()
    w.check("и ответ принимается", await w.mark(aid), ("ok", "sms"))
    w.at(MON, 9)
    await w.move(aid, MON, 17)
    await w.link_tick()
    w.check("перенос утром в день визита: новый час, кнопок нет", w.stand.v_page(code), ("open", _utc(MON, 17), False))
    _, b = await w.visit("Vizita Doi", "069500222", MON, 14, "d2")
    await w.link_tick()
    await w.sms_tick()
    w.check("запись в день визита: SMS без ссылки, кода нет", (await w.code(b), any("https://" in t for t in w.texts(b, "same_day"))), ("", False))


async def _v_cancel(w: VWorld) -> None:
    """Отмена, восстановление, архив, отказ от SMS, стирание."""
    pid, aid, code = await w.eve()
    w.stand.v_press(code, "yes")
    await w.link_tick()
    await w.db.set_status(aid, "cancelled")
    await w.link_tick()
    w.check("отмена закрывает код", w.stand.v_page(code)[0], "closed")
    await w.db.set_status(aid, "confirmed")
    await w.link_tick()
    w.check("восстановлен: открыт тот же код, вопрос есть", (await w.code(aid), w.stand.v_page(code)), (code, ("open", _utc(MON, 12), True)))
    w.stand.v_press(code, "no")
    await w.link_tick()
    w.check("ответ после восстановления доходит", await w.mark(aid), ("cant", "sms"))
    await w.db.set_status(aid, "cancelled")
    await w.db.set_status(aid, "confirmed")
    n = len(w.stand.asked)
    await w.link_tick()
    w.check("отменили и вернули между проходами — серверу ни слова", w.stand.asked[n:], [])
    await w.db.set_sms_off(pid, True)
    await w.link_tick()
    w.check("отказ от SMS после SMS код не закрывает", w.stand.v_page(code), ("no", _utc(MON, 12), True))
    await w.db.set_archived(pid, True)
    await w.link_tick()
    w.check("архив закрывает", w.stand.v_page(code)[0], "closed")
    await w.db.set_archived(pid, False)
    await w.link_tick()
    w.check("из архива — тот же код", w.stand.v_page(code)[0], "open")
    w.stand.v_keep(code, NR_A)
    await w.link_tick()
    await w.db.delete_patient_fully(pid)
    await w.link_tick()
    left = [await w.db._fetchval(f"SELECT COUNT(*) FROM {t}") for t in ("sms_links", "visit_codes", "visit_phones", "visit_late")]
    w.check("стёрт: код закрыт, номер у сервера стёрт, у нас ни строки, долга нет",
            (w.stand.v_page(code)[0], w.stand.phones, left, await w.db.get_meta(w.db.VISIT_DROP_META), await w.db.get_meta(w.db.PLINK_CLOSE_META)),
            ("closed", set(), [0, 0, 0, 0], "", ""))


async def _v_phone(w: VWorld) -> None:
    """Чей телефон видит будущие визиты: таблица случаев и живой путь."""
    f, ALL, ONE = w.pl.phone_scope, w.pl.ALL, w.pl.ONE
    w.check("таблица: телефона ещё нет; тот же; другой; другой сразу после QR у стойки",
            [f("", NR_A, False), f(NR_A, NR_A, False), f(NR_A, NR_B, False), f(NR_A, NR_B, True)], [ALL, ALL, ONE, ALL])
    pid, a, ca = await w.eve()
    _, b = await w.visit("Vizita Unu", "069500111", (2026, 11, 23), 12)
    w.stand.v_keep(ca, NR_A)
    await w.link_tick()
    cb = await w.code(b)
    w.check("первый телефон: будущий визит выдан серверу с его номером", (w.stand.vis[cb]["nr"], w.stand.v_page(cb)[2]), (NR_A, False))
    w.link(way=True)
    await w.link_tick()
    w.check("«Cum ajung» включили: сервер узнал о каждом визите", [w.stand.vis[x]["way"] for x in (ca, cb)], [True, True])
    w.stand.v_keep(ca, NR_B)
    await w.link_tick(2)
    _, c = await w.visit("Vizita Unu", "069500111", (2026, 12, 7), 12)
    await w.link_tick()
    w.check("другой телефон — только визит, чью ссылку открыли; сверка его не вытесняет",
            [w.stand.vis[await w.code(x)]["nr"] for x in (a, b, c)], [NR_B, NR_A, NR_A])
    w.at(FRI, 12)
    url, why = await w.pl.visit_url(b)
    w.check("QR визита у стойки — его адрес", (url, why), (f"https://{HOST}/{cb}", ""))
    w.stand.v_keep(cb, NR_C)
    await w.link_tick(2)
    w.check("телефон сразу после QR — все визиты, и отданный другому тоже",
            [w.stand.vis[await w.code(x)]["nr"] for x in (a, b, c)], [NR_C] * 3)
    w.at(FRI, 13)
    w.stand.v_keep(cb, NR_B)
    await w.link_tick(2)
    w.check("через час после QR — снова только этот визит", [w.stand.vis[await w.code(x)]["nr"] for x in (a, b, c)], [NR_C, NR_B, NR_C])
    w.stand.v_drop(NR_C)
    _, e = await w.visit("Vizita Unu", "069500111", (2026, 12, 14), 12)
    await w.link_tick(2)
    rows = await w.db._fetch("SELECT appt_id, nr FROM visit_phones")
    w.check("отказ от хранения: сервер назвал номер стёртым — у нас его нет, новым визитам кода не просим",
            ([(r["appt_id"], r["nr"]) for r in rows], await w.code(e), await w.db._fetchval("SELECT COUNT(*) FROM visit_codes WHERE nr = ?", NR_C)),
            ([(b, NR_B)], "", 0))
    w.stand.v_keep(ca, NR_A)
    await w.link_tick(2)
    w.stand.before_set = lambda: w.stand.v_keep(ca, NR_B)
    await w.move(a, (2026, 11, 25), 13)
    await w.link_tick()
    w.check("телефон выбран, пока ехал новый час визита, — его не вытеснил прежний", (w.stand.before_set, w.stand.vis[ca]["nr"]), (None, NR_B))
    await w.pl.visit_url(c)
    w.stand.v_keep(await w.code(c), NR_C)
    w.stand.before_set = lambda: w.stand.v_drop(NR_C)
    await w.link_tick()
    w.check("отказ от хранения, пока ехала сверка: номера нет и у нас",
            (w.stand.before_set, await w.db._fetchval("SELECT COUNT(*) FROM visit_phones WHERE nr = ?", NR_C)), (None, 0))
    w.stand.v_keep(ca, NR_A)
    await w.link_tick(2)
    p2, d = await w.visit("Copil Unu", "069500111", (2026, 11, 24), 12)
    url, _ = await w.pl.visit_url(d)
    w.stand.v_keep(url[-6:], NR_A)
    await w.link_tick()
    await w.db.delete_patient_fully(p2)
    await w.link_tick()
    w.check("семья на одном телефоне: стёрли одного — номер другого жив", (NR_A in w.stand.phones, w.stand.vis[ca]["nr"]), (True, NR_A))
    p3, f3 = await w.visit("Copil Doi", "069500111", (2026, 11, 26), 12)
    for who, visit in ((pid, a), (p3, f3)):
        await w.db.visit_phone_all(who, visit, NR_C)
    await w.db.delete_patient_fully(p3)
    w.check("то же, когда у другого номер есть, а кода с ним ещё нет", NR_C in (await w.db.get_meta(w.db.VISIT_DROP_META) or ""), False)


async def _v_queue(w: VWorld) -> None:
    """Код выдан, а SMS ещё нет: молчание, отказ и остаток вопроса не включают; Premium кончился — строка собирается заново."""
    w.stand.send_mode = "balance"
    pid, aid, code = await w.eve()
    await w.link_tick()
    w.check("SMS не ушла (остаток) — кнопок нет", (bool(code), w.stand.v_page(code)[2]), (True, False))
    queued = lambda: w.db._fetchval("SELECT text FROM sms_log WHERE appt_id = ? AND state = 'queued'", aid)  # noqa: E731
    w.check("строка ждёт с просьбой ответить", code in (await queued() or ""), True)
    await w.plan({})
    await w.sms_tick()
    text = await queued() or ""
    w.check("ушли с Premium: строка собрана заново, без просьбы", (bool(text), "Confirmare/anulare" in text, HOST in text), (True, False, False))
    w.link(plus=True)
    await w.db._execute("DELETE FROM sms_log")
    w.stand.send_mode = "ok"
    await w.sms_tick()
    got = w.texts(aid)[-1]
    w.check("ссылка на Plus: визит без вопроса, две части",
            (got.endswith(f"Multumim!\nVizita dvs.: https://{HOST}/{code}"), "Confirmare/anulare" in got, ts.rule.parts(got)[2]), (True, False, 2))
    await w.db._execute("DELETE FROM sms_log")
    w.stand.send_mode = "balance"
    await w.plan({"sms_link": 400})
    await w.sms_tick()
    w.check("Premium вернулся — снова просьба", "Confirmare/anulare" in (await queued() or ""), True)
    n, w.stand.send_mode = len(w.texts(aid)), "ok"
    await w.plan({})
    await w.sl._send_queued(*w.sl.target(), w.clock.now(timezone.utc))
    w.check("право кончилось посреди прохода: просьба не ушла, строка снята", (len(w.texts(aid)) - n, await queued()), (0, None))


async def _v_old(w: VWorld) -> None:
    """Сервер до «Vizitele mele»: `confirm` в тот же проход, визиты молчат час; обновился — код визита."""
    w.stand.visits = False
    pid, aid, code = await w.eve()
    old = _code_of(w.texts(aid)[0])
    w.check("SMS ушла тем же проходом с прежним кодом", (code, old[:1], w.stand.ops()), ("", "K", ["new"]))
    w.stand.answer(old, "yes", w.clock.now(timezone.utc))
    await w.link_tick(3)
    w.check("ответ по нему — отметка", await w.mark(aid), ("ok", "sms"))
    ev = [r["text"] for r in await w.db._fetch("SELECT text FROM activity WHERE kind = 'call'")]
    w.check("летопись прежними словами", ev, ["Confirmare prin SMS (09.11 12:00): confirmat"])
    _, b = await w.visit("Vizita Doi", "069500222", MON, 13)
    await w.sms_tick()
    w.check("час его о визитах не спрашивают", (len(w.texts(b)), w.stand.ops()), (1, ["new"]))
    w.stand.visits = True
    w.at(FRI, 11, 30)
    _, c = await w.visit("Vizita Trei", "069500333", MON, 14)
    await w.sms_tick()
    w.check("сервер обновился — код визита", (_code_of(w.texts(c)[0]), w.stand.v_page(await w.code(c))[2]), (await w.code(c), True))
    await w.move(aid, MON, 15)
    await w.link_tick()
    w.check("прежний код при переносе закрыт", old in w.stand.closed, True)


async def _v_lost(w: VWorld) -> None:
    """Обрывы связи: потерянный ответ выдачи, сверки и закрытия; сервер молчит; сервер поднят из копии."""
    w.stand.lost = {"new"}
    pid, aid, code = await w.eve()
    w.check("ответ на выдачу потерян — SMS не ушла", (code, w.stand.sends, len(w.stand.vis)), ("", [], 1))
    w.stand.lost = set()
    await w.sms_tick()
    code = await w.code(aid)
    w.check("следующий проход — свой код и SMS", (_code_of(w.texts(aid)[0]), len(w.stand.vis)), (code, 2))
    w.stand.v_keep(code, NR_A)
    await w.link_tick()
    _, b = await w.visit("Vizita Unu", "069500111", (2026, 11, 23), 12)
    w.stand.lost = {"new"}
    await w.link_tick()
    orphan = next(c for c, v in w.stand.vis.items() if v["until"] == _utc((2026, 11, 23), 12))
    w.stand.lost = set()
    await w.link_tick(2)
    seen = [c for c, v in w.stand.vis.items() if v["nr"] == NR_A and v["state"] != "closed" and v["until"] == _utc((2026, 11, 23), 12)]
    w.check("потерянный код с номером телефона закрыт: у пациента визит один", (w.stand.vis[orphan]["state"], seen), ("closed", [await w.code(b)]))
    w.stand.lost = {"set"}
    await w.move(aid, MON, 16)
    await w.link_tick()
    w.stand.vis[code]["ask"] = w.stand._z()
    w.stand.v_press(code, "yes")
    w.stand.lost = set()
    await w.link_tick()
    w.check("ответ на сверку потерян, пациент ответил на новый час — принят и не стёрт", (await w.mark(aid), w.stand.v_page(code)[0]), (("ok", "sms"), "yes"))
    w.stand.lost = {"close"}
    await w.db.set_status(aid, "cancelled")
    await w.link_tick()
    w.stand.lost = set()
    await w.db.set_status(aid, "confirmed")
    await w.link_tick()
    w.check("ответ на закрытие потерян, визит вернули — код открыт", w.stand.v_page(code)[0], "open")
    w.stand.inbox_mode = "down"
    await w.move(aid, MON, 11)
    n = len(w.stand.asked)
    await w.link_tick()
    w.check("ответы не забрать — новый час не шлём: он стёр бы ответ", w.stand.asked[n:], [])
    w.stand.inbox_mode = "ok"
    await w.link_tick()
    w.check("забрали — послали", w.stand.v_page(code)[1], _utc(MON, 11))
    del w.stand.vis[code]
    await w.db.close()
    await w.up()
    await w.link_tick()
    new = await w.code(aid)
    w.check("сервер поднят из копии и кода не знает: после пуска — новый", (new not in ("", code), w.stand.v_page(new)[1]), (True, _utc(MON, 11)))


async def _v_silent(w: VWorld) -> None:
    """Сервер ссылок молчит: SMS ждёт; последний час — без ссылки; выданный раньше код с верным часом годится."""
    _, b = await w.visit("Vizita Doi", "069500222", MON, 13)
    url, _ = await w.pl.visit_url(b)
    w.stand.link_mode = "down"
    pid, aid, code = await w.eve()
    w.check("без кода SMS ждёт; код из QR — в SMS и при молчащем сервере", (w.texts(aid), url in w.texts(b)[0]), ([], True))
    w.at(FRI, 20, 1)
    await w.sms_tick()
    w.check("последний час — SMS без ссылки", (len(w.texts(aid)), "https://" in w.texts(aid)[0]), (1, False))
    w.stand.link_mode = "ok"
    await w.link_tick()
    w.check("вопроса нет — кода никто не просил", await w.code(aid), "")
    w.stand.refuse_visits = "link_limit"
    w.at(MON, 9)
    await w.visit("Vizita Trei", "069500333", (2026, 11, 10), 12)
    _, c = await w.visit("Vizita Patru", "069500444", (2026, 11, 10), 13)
    w.at(MON, 10, 1)
    n = w.stand.ops().count("new")
    await w.sms_tick()
    w.check("потолок сервера: SMS уходит сразу, без ссылки", (len(w.texts(c)), "https://" in w.texts(c)[0], w.stand.ops().count("new") - n), (1, False, 1))


async def _v_page_off(w: VWorld) -> None:
    """Страница выключена: SMS с прежним кодом; выданный код живёт до переноса."""
    pid, aid, code = await w.eve()
    w.link(page=False)
    _, b = await w.visit("Vizita Doi", "069500222", MON, 13)
    await w.sms_tick()
    w.check("выключена: код прежнего вида", (await w.code(b), _code_of(w.texts(b)[0])[:1]), ("", "K"))
    w.check("QR — словом", await w.pl.visit_url(b), ("", "off"))
    w.stand.v_press(code, "yes")
    await w.link_tick()
    w.check("ответ по ушедшей SMS принят", await w.mark(aid), ("ok", "sms"))
    await w.move(aid, MON, 16)
    await w.link_tick()
    w.check("перенесли — код закрыт: нового часа серверу не говорим", w.stand.v_page(code)[0], "closed")
    w.link(page=True, way=True)
    await w.link_tick()
    w.check("включили — тот же код открыт с новым часом и «Cum ajung»", (w.stand.v_page(code)[:2], w.stand.vis[code]["way"]),
            (("open", _utc(MON, 16)), True))


async def _v_far(w: VWorld) -> None:
    """Границы сервера: слишком далёкий и уже начинающийся визит не губят весь запрос."""
    pid, aid, code = await w.eve()
    w.stand.v_keep(code, NR_A)
    await w.link_tick()
    _, far = await w.visit("Vizita Unu", "069500111", (2027, 12, 20), 12)
    _, near = await w.visit("Vizita Unu", "069500111", (2027, 3, 15), 12)
    await w.db._execute("UPDATE appointments SET starts_at = ? WHERE id = ?", w.db._iso(w.clock.now(timezone.utc) + timedelta(minutes=3)), aid)
    await w.link_tick(2)
    w.check("далёкому кода нет, обычному есть", (await w.code(far), bool(await w.code(near))), ("", True))
    await w.move(near, (2027, 12, 21), 12)
    n = await w.code(near)
    await w.link_tick()
    w.check("перенесён дальше границы — закрыт", w.stand.v_page(n)[0], "closed")
    n0 = len(w.stand.inbox_calls)
    w.at(MON, 20)
    await w.link_tick(4)
    w.check("все визиты далёкие — ответы раз в пять минут, не каждый проход", len(w.stand.inbox_calls) - n0 <= 1, True)


async def _v_quiet(w: VWorld) -> None:
    """Ни кода, ни номера телефона, ни имени — в логе и летописи; в выгрузке — без самого номера."""
    pid, aid, code = await w.eve("Ascuns Nume", "069599999")
    w.stand.v_keep(code, NR_A)
    w.stand.v_press(code, "yes", 10)
    await w.link_tick(2)
    w.stand.link_mode = "down"
    await w.move(aid, MON, 15)
    await w.link_tick()
    text = "\n".join(w.said) + "\n".join(r["text"] for r in await w.db._fetch("SELECT text FROM activity"))
    w.check("якорь: лог писался", any("plink:" in x for x in w.said), True)
    w.check("в логе и летописи — ни кода, ни номера", [x for x in (code, NR_A, HOST, "599999") if x in text], [])
    body = json.dumps(w.stand.asked, ensure_ascii=False)
    w.check("серверу — ни имени, ни телефона, ни врача, ни услуги", [x for x in ("Ascuns", "599999", "Dr. ", "Consulta") if x in body], [])
    from app.modules.patients import export
    data = await export.collect(pid)
    page = export.render_html(data)
    w.check("копия данных: телефон, код и опоздание есть, номера нет",
            ([len(data["vizite_pe_telefon"][k]) for k in ("telefoane", "coduri", "intarzieri")], NR_A in json.dumps(data, default=str), NR_A in page,
             [x in page for x in ("Vizitele pe telefonul pacientului (3)", "Telefon care vede vizitele", "min — ")]),
            ([1, 1, 1], False, False, [True] * 3))


async def _v_silence(w: VWorld) -> None:
    """sms.md промолчал до конца окна: SMS могла уйти — летопись не говорит «не ушла», вопрос у пациента есть."""
    w.stand.send_mode = "silent"
    pid, aid, code = await w.eve()
    w.check("молчание sms.md: вопрос включён", w.stand.v_page(code)[2], True)
    w.stand.send_mode = "down"
    w.at(FRI, 20, 30)
    await w.plan({})
    await w.sms_tick()
    w.check("Premium кончился: промолчавшую строку не переписываем — ушла бы вторая SMS", {t == w.texts(aid)[0] for t in w.texts(aid)}, {True})
    await w.plan({"sms_link": 400})
    w.at(FRI, 21, 1)
    await w.sms_tick()
    said = lambda: w.db._fetchval("SELECT text FROM activity WHERE kind = 'sms_fail' ORDER BY id DESC LIMIT 1")  # noqa: E731
    w.check("летопись: промолчал — не «netrimis»", await said(),
            "SMS neconfirmat (cu o zi înainte) — vizita 09.11.2026 12:00: operatorul SMS nu a răspuns, mesajul poate a ajuns")
    await w.move(aid, MON, 15)
    await w.move(aid, MON, 12)
    await w.link_tick()
    w.check("вопрос цел", w.stand.v_page(code)[2], True)
    w.stand.send_mode = "silent"
    w.at(MON, 8, 30)
    await w.db.set_status(aid, "cancelled")
    await w.visit("Vizita Doi", "069500222", (2026, 11, 10), 13)
    w.at(MON, 10, 1)
    await w.sms_tick()
    w.stand.send_mode = "busy"
    await w.sms_tick()
    w.at(MON, 21, 1)
    await w.sms_tick()
    w.check("промолчал, а на повтор отказал: SMS не ушла", await said(),
            "SMS netrimis (cu o zi înainte) — vizita 10.11.2026 13:00: operatorul SMS nu a răspuns")


V_SCENES = {"silence": _v_silence, "eve": _v_eve, "move": _v_move, "cancel": _v_cancel, "phone": _v_phone, "queue": _v_queue, "old": _v_old, "lost": _v_lost,
            "silent": _v_silent, "page_off": _v_page_off, "far": _v_far, "quiet": _v_quiet}


def _v_worker(name: str, d: str) -> None:
    base = pathlib.Path(d)
    ts._clinic_weekdays(base, {"day_before": {"on": True, "hour": 10, "variant": "standard"},
                               "same_day": {"on": True, "hours": 2, "variant": "standard"}, "phone_line": False, "link": {"confirm": True}})
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
                       "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV})
    sys.path.insert(0, str(BOT))
    w = VWorld(base)

    async def go() -> None:
        await w.up()
        try:
            await V_SCENES[name](w)
        finally:
            await w.db.close()
    try:
        asyncio.run(go())
    finally:
        w.stand.close()
        print("RESULT " + json.dumps(w.out, ensure_ascii=False, default=str))
        sys.stdout.flush()


def _v_scene(name: str):
    def suite(res: Result) -> None:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_vizite_"))
        try:
            with Clock(ts._at(*FRI, 9, 0)) as clock:
                p = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "worker", name, str(d)], capture_output=True,
                                   text=True, encoding="utf-8", errors="replace", timeout=180,
                                   env={**os.environ, "PYTHONIOENCODING": "utf-8", **clock.env(os.environ.get("PYTHONPATH", ""))})
            line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), "RESULT []")
            out = json.loads(line[7:])
            for label, ok, detail in out:
                res.ok(label, ok, detail)
            res.ok(f"сцена дошла до конца ({len(out)})", p.returncode == 0 and bool(out), p.stderr[-2500:])
        finally:
            _rmtree_settled(d)
    suite.__doc__ = V_SCENES[name].__doc__
    return suite


(suite_v_silence, suite_v_eve, suite_v_move, suite_v_cancel, suite_v_phone, suite_v_queue, suite_v_old, suite_v_lost, suite_v_silent, suite_v_page_off,
 suite_v_far, suite_v_quiet) = (_v_scene(n) for n in V_SCENES)


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "worker":
    _v_worker(sys.argv[2], sys.argv[3])
