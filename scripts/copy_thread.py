# -*- coding: utf-8 -*-
"""Нитка копии: запись в журнале → карточка на сервере → открыта телефоном человека этой роли за 5 секунд; чужим ключом не открыта."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import pathlib
import secrets
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
LIMIT = 5.0                         # секунд от ответа журнала до открытой карточки
CLINIC, TEL, OM, SECRET = "c_0123456789ab", "t_00000000000000a1", "o_AAAAAAAAAAAA", "test-secret"
DIRECTOR = "135790"
ROLES = ("medic", "receptie", "director")
REAL_APP, REAL_CLOUD = ROOT / "bot" / "app" / "core" / "app_copy.py", ROOT / "cloud" / "app" / "copii.py"


# ---------- сервер ----------


def _cloud_python() -> pathlib.Path:
    for base in (ROOT, *(pathlib.Path(w.split(" ", 1)[1]) for w in subprocess.run(
            ["git", "worktree", "list", "--porcelain"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True,
            timeout=30).stdout.splitlines() if w.startswith("worktree "))):
        p = base / "cloud" / ".venv" / "Scripts" / "python.exe"
        if p.is_file():
            return p
    raise RuntimeError("нет окружения облака cloud\\.venv")


def serve() -> None:
    """Настоящий сервер под питоном облака: команды построчно со stdin, ответы — в stdout."""
    os.environ["DP_SECRET"] = SECRET
    sys.path[:0] = [str(ROOT / "cloud" / "tests"), str(ROOT / "cloud")]
    from app import auth
    from harness import Server
    from test_branches import _sql
    from test_patient import _put
    from test_phones import switched
    now = "strftime('%Y-%m-%dT%H:%M:%SZ','now')"
    with switched() as env, Server(env=env) as s:
        _put(s, CLINIC, "ABCDEF")
        _sql(s, "UPDATE subscriptions SET tier='premium'")
        print(json.dumps({"url": s.url}), flush=True)
        for line in sys.stdin:
            cmd = json.loads(line)
            if "token" in cmd:
                _sql(s, "UPDATE clinics SET renew_token=? WHERE id=?", cmd["token"], CLINIC)
                print("{}", flush=True)
                continue
            key = secrets.token_urlsafe(24)
            _sql(s, "INSERT INTO phones(id, clinic_id, secret_hash, role, label, kid, pk, om, pin_at, created_at, seen_at) "
                    f"VALUES(?,?,?,?,'Stand',?,?,?,{now},{now},{now})",
                 TEL, CLINIC, hashlib.sha256(key.encode()).hexdigest(), cmd["rol"], cmd["kid"], cmd["pk"], OM)
            print(json.dumps({"cookie": f"{auth.PHONE_COOKIE}={auth.phone_cookie(key)}"}), flush=True)


class RealServer:
    name = "настоящий"

    def __init__(self):
        self.proc = subprocess.Popen([str(_cloud_python()), "-X", "utf8", str(pathlib.Path(__file__).resolve()), "--serve"], cwd=ROOT / "cloud",
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.url = self._line()["url"]
        self.renew, self.cookie = self.url + "/v1/license", ""

    def _line(self) -> dict:
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("сервер не поднялся, причина выше")
        return json.loads(line)

    def _say(self, **cmd) -> dict:
        self.proc.stdin.write(json.dumps(cmd) + "\n")
        self.proc.stdin.flush()
        return self._line()

    def token(self, token: str) -> None:
        self._say(token=token)

    def phone(self, kid: str, pk: str, rol: str) -> None:
        self.cookie = self._say(kid=kid, pk=pk, rol=rol)["cookie"]

    def chei(self) -> dict | None:
        from harness import Client
        r = Client(self.url).get(f"/app/api/chei?tel={TEL}&have=0", {"Cookie": self.cookie})
        return json.loads(r.body) if r.status == 200 else None

    def get(self, want: list[str]) -> dict:
        from harness import Client
        r = Client(self.url).post_json("/app/api/copy/get", {"tel": TEL, "have": [], "want": want}, {"Cookie": self.cookie})
        if r.status != 200:
            raise RuntimeError(f"телефону отказано: {r.status} {r.body[:200]}")
        return json.loads(r.body)

    def close(self) -> None:
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class StubServer:
    name = "заглушка"

    def __init__(self):
        import test_cereri as tc
        self.cards: dict[str, dict] = {}
        self.metki: list[str] = []
        self.phones: list[dict] = []
        self.gen = 0
        self.stand = tc.AppStand()
        self.renew = self.stand.url
        take = self.stand.op_take
        copie = {"on": True, "stare": "la_zi", "max": 3, "oameni": 1, "acord": True, "epoca": "e_stub", "peste_la": None, "fise": []}

        def op_take(b: dict, dev: str):
            st, body = take(b, dev)
            body = {**body, "phones": self.phones, "copie": {**copie, "cur": len(self.cards), "gen": self.gen}} if st == 200 else body
            return st, body

        def op_people(b: dict, _dev: str):
            self.gen, self.metki = b["gen"], [t for o in b["oameni"] for t in o["t"]]
            return 200, {"ok": True, "max": 3, "peste": [], "peste_la": None}

        def op_put(b: dict, _dev: str):
            for c in (*b["cards"], *b["puls"]):
                self.cards[c["id"]] = {**c, "rev": len(self.cards) + 1}
            for i in b["del"]:
                self.cards.pop(i, None)
            done = [c["id"] for c in (*b["cards"], *b["puls"])] + b["del"]
            return 200, {"ok": True, "done": done, "refuz": [], "cur": len(self.cards), "epoca": copie["epoca"]}
        self.stand.op_take, self.stand.op_put, self.stand.op_people = op_take, op_put, op_people
        self.stand.op_stare = lambda b, _dev: (200, {"ok": True, "stare": b["stare"]})

    def token(self, token: str) -> None:
        pass

    def phone(self, kid: str, pk: str, rol: str) -> None:
        self.phones = [{"id": TEL, "state": "on", "want": False}]

    def get(self, want: list[str]) -> dict:
        have = [self.cards[i] for i in want if i in self.cards and self.cards[i]["t"] in self.metki]
        return {"ok": True, "cards": [{k: v for k, v in c.items() if k != "fp"} for c in have],
                "gone": [i for i in want if i not in {c["id"] for c in have}], "cur": len(self.cards), "rest": False}

    def close(self) -> None:
        self.stand.close()


# ---------- программа ----------


async def _stub_sender() -> None:
    """Вместо `app_copy`: дни врачей из базы, раз в полсекунды, изменившиеся — на сервер."""
    from app import db
    from app import engine as eng
    from app.core import app_key, app_keys, app_loop
    from app.core import app_wire as wire
    from app.core import license as lic
    sent: dict[tuple, str] = {}
    while True:
        await asyncio.sleep(0.5)
        days: dict[tuple, list] = {}
        for r in await db._fetch("SELECT id, doctor_id, starts_at, duration_min, status, comment FROM appointments ORDER BY starts_at"):
            at = r["starts_at"].astimezone(eng.TZ)
            days.setdefault((r["doctor_id"], f"{at:%Y-%m-%d}"), []).append(
                {"id": r["id"], "m": at.hour * 60 + at.minute, "d": r["duration_min"], "st": r["status"], "nota": r["comment"]})
        cards, prints = [], {}
        for (doc, day), viz in days.items():
            body, name = {"zi": day, "med": doc, "viz": viz}, f"zi:{doc}"
            if name in app_keys.nume_chei() and sent.get((doc, day)) != (fp := app_keys.fp_of("zi", body)):
                cards.append(app_keys.seal_card(name, "zi", day, body))
                prints[doc, day] = fp
        t, key = app_loop.target(), app_key.read()[1]
        if cards and t is not None and key is not None:
            outcome, body = await asyncio.to_thread(wire.copy_put, t[0], t[1], key.kid, app_keys.gen(), cards, extra=lic.identity())
            if outcome == wire.OK:
                sent.update(prints)
            else:
                print("  отправка:", outcome, body.get("code", ""))


async def _turn_on() -> asyncio.Task | None:
    from app.core import app_keys, app_loop
    if REAL_APP.is_file():
        from app.core import app_copy
        print("копия включена:", await app_copy.porneste("Stand"))
        return None
    link, why = await app_loop.ready()
    if link is None:
        raise RuntimeError(f"ключ клиники не объявлен: {why}")
    app_keys.creeaza(link.key.kid)
    app_keys.pune_pornita(True)
    return asyncio.create_task(_stub_sender())


class Thread:
    def __init__(self, server, port: int, rol: str):
        self.server, self.port, self.rol, self.bad = server, port, rol, 0

    def ok(self, what: str, good: bool, detail: str = "") -> None:
        self.bad += not good
        print(("  ok   " if good else "  НЕТ  ") + what + ("" if good or not detail else f" — {detail}"))

    async def card(self, id: str, since: float, good) -> tuple[dict | None, float]:
        """Карточка `id` телефону, как только её содержимое годится, и сколько на это ушло."""
        self.why = "карточки на сервере нет"
        while (spent := time.monotonic() - since) < LIMIT * 3:
            for c in (await asyncio.to_thread(self.server.get, [id]))["cards"]:
                body = await asyncio.to_thread(self.open, self.mine[0], self.day, c)
                if "got" in body and good(body["got"]):
                    return c, time.monotonic() - since
                self.why = f"телефон: {body.get('code', 'открыта, но содержимое прежнее')}"
            await asyncio.sleep(0.5)        # чаще сервер отвечает «помедленнее»
        return None, spent

    def open(self, key: dict, day: str, card: dict) -> dict:
        import test_app_key as tk
        return tk._node([["card", {"key": key, "clinic": CLINIC, "vid": "zi", "predmet": day, "card": card}]])[0]

    async def run(self) -> None:
        import test_app_key as tk
        from app import db
        from app import engine as eng
        from app.core import app_key, app_keys, auth
        from harness import Client, add_appt, clinic_today
        from datetime import timedelta
        ours, other = [d for d in eng.DOCTORS if eng.DOCTOR_META.get(d, {}).get("status", "") != "arhivat"][:2]
        day = clinic_today() + timedelta(days=3)
        while day.weekday() > 4:
            day += timedelta(days=1)
        self.day = day.isoformat()
        kid, pk = app_key.read()[1].kid, tk.KEYS["phone"]["pk"]
        names = ["fise", f"zi:{ours}"]
        # сперва в программе: телефон, которого у неё нет, она на сервере отключает
        auth.save_user("u0", name="Sef", role="director", pin=DIRECTOR)
        auth.save_user("u1", name="Stand", role=self.rol, doctor_id=ours if self.rol == "medic" else "", pin="246810")
        await db.app_people_add(OM, "u1")
        await db.app_phone_add(TEL, uid="u1", role=self.rol, name="Stand", pk=pk, kid=kid, label="Stand", by="Stand", om=OM)
        self.server.phone(kid, pk, self.rol)

        def opened(x: dict) -> list[dict]:
            r = tk._node([["open", {"kind": "chei", "me": "phone", "from": app_key.read()[1].pk, "clinic": CLINIC, "phone": TEL,
                                    "ref": x["seq"], "seen": 0, **{f: x[f] for f in ("s", "enc", "ct")}}]])[0]
            return r["got"]["chei"]

        def bundle(imena: list[str]) -> list[dict]:
            return opened(app_keys.seal_chei(OM, TEL, pk, imena))
        fise, *self.mine = await asyncio.to_thread(bundle, names)
        foreign = (await asyncio.to_thread(bundle, [f"zi:{other}"]))[0]

        c = await asyncio.to_thread(Client(f"http://127.0.0.1:{self.port}").login, DIRECTOR)
        r = await asyncio.to_thread(add_appt, c, self.day, "10:00", "Proba Unu", "+37360000001", ours)
        self.ok("запись в журнале", r.msg.startswith("ok"), f"{r.status} {r.msg}")
        id = app_keys.id_of(f"zi:{ours}", "zi", self.day)
        card, spent = await self.card(id, time.monotonic(), lambda b: any(v["m"] == 600 for v in b["viz"]))
        self.ok(f"карточка дня открыта телефоном за {spent:.1f} с", card is not None and spent <= LIMIT, f"предел {LIMIT:.0f} с; {self.why}")
        if card is None:
            return
        self.ok("чужим ключом не открыта",
                {(await asyncio.to_thread(self.open, k, self.day, {**card, "t": t})).get("code", "открыта")
                 for k in (fise, foreign) for t in (card["t"], app_keys.metka(k["n"]))} == {"cheie", "id"})

        if isinstance(self.server, RealServer):
            x = await asyncio.to_thread(self.server.chei)
            names = [k["n"] for k in await asyncio.to_thread(opened, x)] if x else None
            self.ok(f"связка на сервере — ровно права роли: {names}", names == app_keys.drepturi(auth.find_user("u1")))

        r = await asyncio.to_thread(add_appt, c, self.day, "12:00", "Proba Doi", "+37360000002", ours)
        self.ok("вторая запись", r.msg.startswith("ok"), f"{r.status} {r.msg}")
        again, spent = await self.card(id, time.monotonic(), lambda b: sum(v["m"] in (600, 720) for v in b["viz"]) == 2)
        self.ok(f"правка дошла тем же номером за {spent:.1f} с", again is not None and spent <= LIMIT, f"предел {LIMIT:.0f} с; {self.why}")

        r = await asyncio.to_thread(add_appt, c, self.day, "10:00", "Proba Trei", "+37360000003", other)
        self.ok("запись к другому врачу", r.msg.startswith("ok"), f"{r.status} {r.msg}")
        await asyncio.sleep(LIMIT)
        got = await asyncio.to_thread(self.server.get, [app_keys.id_of(f"zi:{other}", "zi", self.day)])
        if self.rol == "medic":
            self.ok("день другого врача телефону не отдан", (got["cards"], len(got["gone"])) == ([], 1), repr(got)[:200])
        else:
            body = [await asyncio.to_thread(self.open, foreign, self.day, x) for x in got["cards"]]
            self.ok("день другого врача открыт: роль видит весь журнал", len(body) == 1 and any(v["m"] == 600 for v in body[0].get("got", {}).get("viz", ())), repr(got)[:200])


async def _program(server, port: int, rol: str) -> int:
    import uvicorn
    uv = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(uv.serve())
    sender = None
    try:
        until = time.monotonic() + 60
        while not uv.started:
            if task.done() or time.monotonic() > until:
                raise RuntimeError("программа не поднялась")
            await asyncio.sleep(0.1)
        sender = await _turn_on()
        t = Thread(server, port, rol)
        await t.run()
        if sender is not None and sender.done():
            sender.result()
        return t.bad
    finally:
        if sender is not None:
            sender.cancel()
        uv.should_exit = True
        await asyncio.wait([task], timeout=20)


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if argv == ["--serve"]:
        serve()
        return 0
    rol = argv.pop() if argv and argv[-1] in ROLES else ROLES[0]
    if argv not in ([], ["--real"]):
        print(f"copy_thread.py [--real] [{' | '.join(ROLES)}]: без --real недостающее заменяет заглушка, с ним заглушка — отказ")
        return 2
    missing = [str(p.relative_to(ROOT)) for p in (REAL_APP, REAL_CLOUD) if not p.is_file()]
    if argv and missing:
        print("нитка не настоящая, в дереве нет:", ", ".join(missing))
        return 1
    sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "bot"), str(ROOT / "scripts")]
    import test_plink as tp
    import test_sms as ts
    from harness import PIN, _rmtree_settled, free_port
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_nitka_app_"))
    server = RealServer() if REAL_CLOUD.is_file() else StubServer()
    try:
        ts._clinic_weekdays(d)
        tp._license(d, {"url": server.renew, "token": ts.TOKEN}, {})
        server.token(ts.TOKEN)
        os.environ.update({"CLINIC_CONFIG": str(d / "clinic.json"), "DATABASE_URL": f"sqlite:///{d / 'dental.db'}", "DENTART_DATA_DIR": str(d),
                           "ADMIN_KEY": PIN, "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV})
        print(f"программа: отправка — {'настоящая' if REAL_APP.is_file() else 'заглушка'}; сервер — {server.name}; телефон — {rol}")
        bad = asyncio.run(_program(server, free_port(), rol))
        print("нитка прошла" if not bad else f"нитка не прошла: {bad}")
        return int(bool(bad))
    finally:
        server.close()
        _rmtree_settled(d)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
