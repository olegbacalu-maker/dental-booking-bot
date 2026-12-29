"""Телефон принадлежит человеку: ключи ровно по его правам, полный список серверу, «Oprește» с обрывом на каждом шаге."""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import timedelta

import test_app_key as tk
import test_app_phones as tph
import test_plink as tp
import test_sms as ts
from harness import BOT, PYTHON, Result, Server, _rmtree_settled

KEYS = tk.KEYS
PHONES = {"u1": "phone", "u2": "stranger", "u3": "clinic2"}      # чей телефон — какой ключевой парой
FALS = 5_000_000_000                                             # `gen`, которого честный сервер не назовёт


class Crash(RuntimeError):
    """Программа упала ровно здесь."""


class World(tph.World):
    async def up(self) -> None:
        from app import engine as eng
        from app.core import app_keys, app_people
        self.k, self.eng, self.pe = app_keys, eng, app_people
        self.docs = list(eng.DOCTORS)
        k = app_keys
        k._st, k._root, k._kid, k._last, k._gen_srv, k._nou = None, b"", "", 0, None, ""
        k._keys.clear()
        await super().up()
        self.loop._run["copy"] = ""

    async def again(self) -> None:
        """Программу перезапустили: память чистая, забора ещё не было."""
        await self.down()
        await self.up()

    async def ticks(self, n: int = 2) -> None:
        for _ in range(n):
            await self.loop.tick()

    async def team(self) -> dict[str, str]:
        """Директор, регистратура и врач со своей карточкой — у каждого телефон и связка."""
        await self.staffed()
        self.stand.rez["max"] = 50      # стенд считает и отключённые
        self.auth.save_user("u3", name="Med Rusu", role="medic", doctor_id=self.docs[0])
        tels = {uid: await self.linked(uid, pk=KEYS[who]["pk"]) for uid, who in PHONES.items()}
        self.k.creeaza(self.stand.key["kid"])
        await self.ticks()
        return tels

    def ok(self, label: str, good) -> None:
        self.check(label, bool(good), True)

    async def om(self, uid: str) -> str:
        return next(p["om"] for p in await self.db.app_people_rows() if p["uid"] == uid)

    def file(self) -> dict:
        return json.loads((self.d / self.k.NAME).read_text(encoding="utf-8"))

    def g(self) -> dict[str, int]:
        d = self.file()
        return {n: d["g"].get(n, d["g0"]) for n in self.k.nume_chei()}

    def newer(self, was: dict[str, int]) -> list[str]:
        """У каких ключей сменилось поколение."""
        return sorted(n for n, g in self.g().items() if g != was[n])

    def chei(self, uid: str, tel: str) -> dict[str, int]:
        """Связка глазами телефона: {имя: поколение}."""
        c = self.stand.bundles.get(tel)
        if c is None:
            return {}
        r = tk._node([["open", {"kind": "chei", "me": PHONES[uid], "from": self.stand.key["pk"], "clinic": self.clinic, "phone": tel,
                                "ref": c["seq"], "seen": 0, **{f: c[f] for f in ("s", "enc", "ct")}}]])[0]
        return {x["n"]: x["g"] for x in r["got"]["chei"]}

    def rights(self, uid: str) -> list[str]:
        return self.k.drepturi(self.auth.find_user(uid))

    @contextmanager
    def broken(self, name: str, after: int = 0):
        """Падение на `after`-м вызове двери базы, какой её видит `app_phones`."""
        real, left = self.db, [after]

        async def boom(*a, **kw):
            if left[0]:
                left[0] -= 1
                return await getattr(real, name)(*a, **kw)
            raise Crash(name)
        self.ap.db = type("Db", (), {"__getattr__": lambda _, n: boom if n == name else getattr(real, n)})()
        try:
            yield
        finally:
            self.ap.db = real

    @contextmanager
    def busy(self, after: int = 0):
        """Файл ключей занят с `after`-й записи."""
        real, left = self.ak.save, [after]

        def save(p, d):
            if left[0] or p.name != self.k.NAME:
                left[0] -= p.name == self.k.NAME
                return real(p, d)
            raise OSError("занят")
        self.ak.save = save
        try:
            yield
        finally:
            self.ak.save = real

    async def crash(self, coro) -> str:
        try:
            await coro
        except Crash as e:
            return str(e)
        return "не упала"

    async def alive(self) -> tuple[list[str], list[str]]:
        """(чьи телефоны живы у нас, кто из людей жив)."""
        by = {p["om"]: p["uid"] for p in await self.db.app_people_rows() if p["off_at"] is None}
        return sorted(r["uid"] for r in await self.db.app_phone_rows() if r["off_at"] is None), sorted(by.values())


# ---------- сцены ----------


async def _s_share(w: World) -> None:
    """Каждому — ровно его ключи; серверу — случайный номер, метки и числа, и ничего о человеке."""
    await w.staffed()
    w.check("врач без своей карточки телефона не получает", (await w.ap.start("u3"), w.ap.window(), "link/new" in w.stand.names()),
            (w.ap.GONE, None, False))
    w.auth.save_user("u3", name="Med Rusu", role="medic", doctor_id=w.docs[0])
    tels = {uid: await w.linked(uid, pk=KEYS[who]["pk"]) for uid, who in PHONES.items()}
    oms = {uid: await w.om(uid) for uid in PHONES}
    w.check("якорь: телефонов три, у каждого свой человек", (len(set(tels.values())), len(set(oms.values()))), (3, 3))
    last = w.stand.lists[-1]
    w.check("ключей копии ещё нет: люди названы, меток и связок нет", ({o["om"]: (o["t"], o["tel"]) for o in last["oameni"]}, last["chei"]),
            ({oms[u]: ([], [tels[u]]) for u in PHONES}, []))
    w.k.creeaza(w.stand.key["kid"])
    await w.ticks()
    last = w.stand.lists[-1]
    w.check("метки в списке — по правам, первой картотека", {o["om"]: o["t"] for o in last["oameni"]},
            {oms[u]: [w.k.metka(n) for n in w.rights(u)] for u in PHONES})
    w.check("директор остаётся сам", {o["om"]: o["ramane"] for o in last["oameni"]}, {oms["u1"]: True, oms["u2"]: False, oms["u3"]: False})
    w.check("имена в связке — ровно права человека", {u: list(w.chei(u, tels[u])) for u in PHONES}, {u: w.rights(u) for u in PHONES})
    w.check("якорь: права у всех разные, у врача — картотека и свой журнал", (len({str(w.rights(u)) for u in PHONES}), w.rights("u3")),
            (3, ["fise", f"zi:{w.docs[0]}"]))
    n = len(w.stand.lists)
    await w.ticks(3)
    w.check("ничего не сменилось — список не повторяется", len(w.stand.lists), n)
    w.ok("связки розданы", w.pe.rozdat(w.k.gen()))
    sent = json.dumps([b for _, b in w.stand.calls], ensure_ascii=False)
    w.check("серверу не ушло ни имени, ни учётки, ни имён ключей",
            [s for s in ("Popa", "Ana", "Rusu", '"u1"', '"u2"', '"u3"', "zi:", '"fise"', '"cont"', "bani") if s in sent], [])
    w.check("поля списка — поимённо", ({k for b in w.stand.lists for k in b}, {k for b in w.stand.lists for o in b["oameni"] for k in o}),
            ({"kid", "gen", "v", "oameni", "chei"}, {"om", "t", "tel", "ramane", "lim"}))
    w.check("в лог ни номера, ни ключа", [x for x in w.log.said if any(s in x for s in (*tels.values(), *oms.values()))], [])

    w.check("предел фиш: пациентов нет — запас, в день новых ключей вдвое", {o["lim"] for o in last["oameni"]}, {1000})
    w.check("предел: вдвое больше пациентов его дней и запас",
            [w.pe._lim(w.auth.find_user(u), w.rights(u), {w.docs[0]: 3, w.docs[1]: 4, "": 6}, new) for u, new in (("u1", False), ("u3", False), ("u3", True))],
            [512, 506, 1012])


async def _s_count(w: World) -> None:
    """Пациенты его дней считаются из журнала, повторный приём — один раз."""
    await w.up()
    from datetime import datetime
    base = datetime.now(w.eng.TZ).replace(hour=10, minute=0, second=0, microsecond=0)

    async def visit(name: str, tel: str, days: int, doc: str, hour: int = 10) -> None:
        at = (base + timedelta(days=days)).replace(hour=hour)
        await w.db.admin_add(name, tel, "Consultație", w.eng.DOCTORS[doc], at, doctor_id=doc, service_id="consult", duration_min=30,
                             rooms=w.eng.room_plan(doc))
    a, b = w.docs[:2]
    await visit("Unu Proba", "022815001", 3, a)
    await visit("Unu Proba", "022815001", 14, a)
    await visit("Unu Proba", "022815001", 5, b)
    await visit("Doi Proba", "022815002", 30, a, 11)
    await visit("Trei Proba", "022815003", 31, a, 12)
    n = await w.pe._limite(set())
    w.check("один человек у врача — один раз, день за пределом не в счёт, всего — разные люди", (n.get(a), n.get(b), n[""]), (2, 1, 2))


async def _s_limit(w: World) -> None:
    """Предел фиш: числа те же, а журнал ради них читается редко и короткими частями."""
    import time
    from datetime import datetime
    tels = await w.team()
    calls, spans, count, fetch = [], [], w.db.app_people_patients, w.db.app_people._fetch

    async def counted(*a):
        calls.append(a)
        return await count(*a)

    async def fetched(sql, *a):
        if "appointments" in sql:
            spans.append((datetime.fromisoformat(a[1]) - datetime.fromisoformat(a[0]), sql, a))
        return await fetch(sql, *a)
    base = datetime.now(w.eng.TZ).replace(minute=0, second=0, microsecond=0)
    for d in range(-7, 31):             # каждый день — свой человек, каждый седьмой — один и тот же
        doc, who = w.docs[d % 2], 10 + d if d % 7 else 99
        await w.db.admin_add(f"Proba {who}", f"0228150{who:02d}", "Consultație", w.eng.DOCTORS[doc], (base + timedelta(days=d)).replace(hour=10), doctor_id=doc,
                             service_id="consult", duration_min=30, rooms=w.eng.room_plan(doc))
    w.db.app_people_patients, w.db.app_people._fetch = counted, fetched
    try:
        w.pe.reset()
        await w.ticks(3)
        w.check("три прохода подряд — счёт один", len(calls), 1)
        w.check("журнал читается частями, по индексу дня",
                (len(spans) > 1, max(s for s, _, _ in spans) <= timedelta(days=5, hours=1),
                 {"ix_appt_starts" in " ".join(r["detail"] for r in await fetch("EXPLAIN QUERY PLAN " + q, *a)) for _, q, a in spans}), (True, True, {True}))
        raw = await fetch("SELECT doctor_id AS k, count(DISTINCT patient_id) AS n FROM appointments GROUP BY doctor_id")
        want = {**{r["k"]: r["n"] for r in raw}, "": 33}
        w.check("числа — как одним запросом по всему сроку", ({k: v for k, v in w.pe._num["n"].items() if v}, len(raw)), (want, 2))
        oms = {await w.om(u): u for u in tels}
        w.check("в списке — предел по этим числам", {oms[o["om"]]: o["lim"] for o in w.stand.lists[-1]["oameni"]},
                {u: 2 * (2 * n + w.pe.LIM_PLUS) for u, n in (("u1", want[""]), ("u2", want[""]), ("u3", want[w.docs[0]]))})

        docs = {k.removeprefix(w.k.ZI) for u in tels for k in w.rights(u) if k.startswith(w.k.ZI)} | {"nou"}
        await w.pe._limite(docs)
        await w.pe._limite(docs)
        w.check("врача ещё не считали — сразу, и один раз", (len(calls), w.pe._num["n"].get("nou")), (2, 0))
        w.pe._num["at"] = time.monotonic() - 540
        await w.ticks()
        w.check("десяти минут не прошло — прежние числа", len(calls), 2)
        w.pe._num["at"] -= 61
        await w.ticks()
        w.check("прошло — заново, один раз", len(calls), 3)

        class Mai(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz) + timedelta(days=1)
        w.pe.datetime = Mai
        try:
            await w.ticks()
        finally:
            w.pe.datetime = datetime
        w.check("сменился день — заново, один раз", (len(calls), calls[-1][0] - calls[0][0]), (4, timedelta(days=1)))
        w.pe.reset()
        await w.ticks()
        w.check("программу перезапустили — заново", len(calls), 5)
    finally:
        w.db.app_people_patients, w.db.app_people._fetch = count, fetch


async def _s_role(w: World) -> None:
    """Роль сменили: телефон тот же, лишние ключи сменились, недостающие выданы."""
    tels = await w.team()
    was, seq = w.g(), w.stand.bundles[tels["u2"]]["seq"]
    before = w.rights("u2")
    w.auth.save_user("u2", name="Ana", role="medic", doctor_id=w.docs[1])
    await w.ap.swept()
    await w.ticks()
    after = w.rights("u2")
    lost = sorted(set(before) - set(after))
    w.check("якорь: прав стало меньше", (len(lost) > 1, set(after) <= set(before)), (True, True))
    w.check("телефон жив, на сервере тоже", (await w.alive(), w.stand.told[tels["u2"]]), ((["u1", "u2", "u3"], ["u1", "u2", "u3"]), "on"))
    w.check("сменились ровно ключи, которых у него больше нет", w.newer(was), lost)
    w.check("новая связка — без лишнего ключа", (list(w.chei("u2", tels["u2"])), w.stand.bundles[tels["u2"]]["seq"] > seq), (after, True))
    w.check("остальным — новые поколения", {u: w.chei(u, tels[u]) == {n: w.g()[n] for n in w.rights(u)} for u in PHONES}, dict.fromkeys(PHONES, True))
    was = w.g()
    w.auth.save_user("u2", name="Ana", role="receptie")
    await w.ap.swept()
    await w.ticks()
    w.check("прав стало больше — ключи прежние, связка полнее", (w.newer(was), list(w.chei("u2", tels["u2"]))), ([], w.rights("u2")))
    d = await w.ap.data()
    w.check("на экране — нынешняя роль", next(p["role"] for p in d["phones"] if p["id"] == tels["u2"]), "receptie")

    # файл занят, когда права отнимали: забыть лишние ключи раньше смены нельзя
    w.auth.save_user("u2", name="Ana", role="medic", doctor_id=w.docs[1])
    with w.busy():
        await w.ap.swept()
        await w.ticks(1)
    held = next(p for p in await w.db.app_people_rows() if p["uid"] == "u2")["drepturi"]
    w.check("файл занят: лишнее не забыто, ключи прежние", (sorted(held), w.newer(was)), (sorted(before), []))
    await w.ticks()
    w.check("освободился — доведено", (w.newer(was), list(w.chei("u2", tels["u2"]))), (lost, after))


async def _done(w: World, name: str, tels: dict, was: dict, his: list[str]) -> None:
    """Чем кончается любое «Oprește» врача, где бы оно ни оборвалось."""
    off, left = tels["u3"], ("u1", "u2")
    n = w.stand.lists[-1]["oameni"]
    w.check(f"{name}: телефон и человек погашены, сервер знает", (await w.alive(), w.stand.told[off]), ((["u1", "u2"], ["u1", "u2"]), "off"))
    w.check(f"{name}: сменились ровно его ключи", w.newer(was), sorted(his))
    w.check(f"{name}: оставшимся — новые связки, ему — нет",
            ([w.chei(u, tels[u]) == {k: w.g()[k] for k in w.rights(u)} for u in left], w.chei("u3", off) == {k: was[k] for k in his}, len(n)),
            ([True, True], True, 2))
    w.check(f"{name}: пометка «не доведено» ждёт перешифровки, связки розданы",
            ([(x["chei"], "scris" in x) for x in w.file()["nedus"]], w.pe.rozdat(w.k.gen())), ([(sorted(his), False)], True))


async def _s_off(w: World) -> None:
    """«Oprește» целиком; потом база из старой копии его не оживляет."""
    tels = await w.team()
    was, his, om = w.g(), w.rights("u3"), await w.om("u3")
    seq = w.stand.bundles[tels["u3"]]["seq"]
    n = len(w.file()["nedus"])
    w.check("«Oprește»", (await w.pe.opreste(om, "Dir Popa"), n), (w.ap.OUT, 0))
    w.check("ещё до прохода: у нас погашен, ключи сменены", (await w.alive(), w.newer(was)), ((["u1", "u2"], ["u1", "u2"]), sorted(his)))
    await w.ticks()
    await _done(w, "целиком", tels, was, his)
    w.check("второй раз — некого", await w.pe.opreste(om, "x"), w.ap.GONE)
    w.check("летопись", (await w.said())[-1], "Telefon oprit: Samsung A54 — Med Rusu")

    # базу восстановили из старой копии, и сервер тоже зовёт его живым
    await w.db._execute("UPDATE app_phones SET off_at = NULL, off_sent = 0 WHERE id = ?", tels["u3"])
    await w.db._execute("UPDATE app_people SET off_at = NULL WHERE om = ?", om)
    w.stand.told[tels["u3"]] = "on"
    now = w.g()
    await w.again()
    w.check("якорь: база снова считает его живым", (await w.alive())[1], ["u1", "u2", "u3"])
    await w.ticks()
    w.check("база вернулась: погашен до первого списка, связка прежняя",
            (await w.alive(), w.stand.told[tels["u3"]], w.stand.bundles[tels["u3"]]["seq"], [len(b["oameni"]) for b in w.stand.lists[-1:]]),
            ((["u1", "u2"], ["u1", "u2"]), "off", seq, [2]))
    w.check("ключи из-за этого второй раз не меняются", w.newer(now), [])
    again = await w.linked("u3", pk=KEYS["clinic2"]["pk"])
    await w.ticks()
    w.check("сотрудник вернулся — номер новый, связка есть", (await w.om("u3") != om, list(w.chei("u3", again))), (True, his))


async def _s_cut(w: World) -> None:
    """«Oprește» оборвалось на каждом шаге: файл, база, сервер, связки; программа доводит сама."""
    tels = await w.team()
    was, his, om = w.g(), w.rights("u3"), await w.om("u3")
    w.stand.offs.clear()
    with w.busy():
        w.check("файл ключей занят: отказ, и не тронуто ничего", (await w.ap.person_off(om, "x"), await w.alive(), w.newer(was), w.stand.offs),
                ("app_key_fail", (["u1", "u2", "u3"], ["u1", "u2", "u3"]), [], []))
    shutil.copytree(w.d, w.d.parent / (w.d.name + "_cp"), ignore=shutil.ignore_patterns("*.log"))
    stand = (dict(w.stand.told), dict(w.stand.bundles), w.stand.gen)
    spare = w.d.parent / (w.d.name + "_cp")

    async def back() -> None:
        """Всё как до нажатия: база, файл ключей, сервер."""
        await w.down()
        for f in w.d.glob("dental.db*"):
            f.unlink()
        for f in (*spare.glob("dental.db*"), spare / w.k.NAME):
            shutil.copy(f, w.d / f.name)
        w.stand.told, w.stand.bundles, w.stand.gen = dict(stand[0]), dict(stand[1]), stand[2]
        w.stand.why.clear()
        await w.up()
    try:
        for name, door in (("после файла, до телефона в базе", "app_phone_off"), ("после телефона, до человека в базе", "app_people_off")):
            await back()
            await w.ticks()
            with w.broken(door):
                w.check(f"якорь: {name}: упала", await w.crash(w.ap.person_off(om, "x")), door)
            w.check(f"{name}: файл уже всё знает", (w.newer(was), w.k.oprit(om, "")), (sorted(his), True))
            await w.again()
            await w.ticks()
            await _done(w, name, tels, was, his)

        await back()
        await w.ticks()
        w.stand.mode = "down"
        await w.ap.person_off(om, "x")
        await w.ticks()
        w.check("сервер молчит: у нас погашен, сервер не знает", (await w.states(), w.stand.told[tels["u3"]]), (["on", "on", "off_wait"], "on"))
        await w.again()
        w.stand.mode = "ok"
        await w.ticks()
        await _done(w, "после базы, до сервера", tels, was, his)

        await back()
        await w.ticks()
        w.stand.people_mode = "down"
        await w.ap.person_off(om, "x")
        await w.ticks()
        w.check("список не дошёл: связки прежние и розданными не считаются",
                (w.chei("u1", tels["u1"]) == {k: was[k] for k in w.rights("u1")}, w.pe.rozdat(w.k.gen())), (True, False))
        await w.again()
        w.stand.people_mode = "ok"
        await w.ticks()
        await _done(w, "после сервера, до связок", tels, was, his)

        # до первого забора отключение только записывается
        await back()
        w.check("до первого забора", (await w.ap.person_off(om, "x"), w.newer(was), [x.get("scris") for x in w.file()["nedus"]]),
                (w.ap.OUT, [], [True]))
        await w.again()
        await w.ticks()
        await _done(w, "до первого забора и сразу упала", tels, was, his)
    finally:
        shutil.rmtree(spare, ignore_errors=True)


async def _s_wait(w: World) -> None:
    """Запечатать нельзя (`stale_g`) — ждать, а не считать связку розданной; откаченный файл — тоже."""
    tels = await w.team()
    good, om = w.stand.gen, await w.om("u3")
    before = (w.d / w.k.NAME).read_text(encoding="utf-8")
    seqs = {t: c["seq"] for t, c in w.stand.bundles.items()}
    await w.again()
    w.stand.gen = FALS
    await w.ap.person_off(om, "x")
    w.stand.op_people = lambda b, dev: (200, {"ok": True, "max": 3, "peste": [], "peste_la": None})
    await w.ticks()
    w.check("верного `gen` нет: связки не запечатаны и розданными не считаются",
            ({t: c["seq"] for t, c in w.stand.bundles.items()} == seqs, w.pe.rozdat(w.k.gen()), [x.get("scris") for x in w.file()["nedus"]]),
            (True, False, [True]))
    del w.stand.op_people
    w.stand.gen = good
    await w.ticks()
    w.check("верный пришёл — доведено", (w.pe.rozdat(w.k.gen()), w.chei("u1", tels["u1"]) == {k: w.g()[k] for k in w.rights("u1")}), (True, True))

    await w.down()
    (w.d / w.k.NAME).write_text(before, encoding="utf-8")
    await w.up()
    n, seqs = len(w.stand.lists), {t: c["seq"] for t, c in w.stand.bundles.items()}
    await w.ticks()
    w.check("файл откатили: списка и связок нет, телефоны целы",
            (len(w.stand.lists), {t: c["seq"] for t, c in w.stand.bundles.items()} == seqs, w.pe.rozdat(0), (await w.alive())[0]),
            (n, True, False, ["u1", "u2"]))
    # номера берутся порцией наперёд часов: файл здесь откатили за доли секунды, у клиники между ними дни
    while w.k._ms() <= max(seqs.values()):
        await asyncio.sleep(0.05)
    w.k.cheile_noi()
    await w.ticks()
    w.check("номер связки новее прежнего", w.stand.bundles[tels["u2"]]["seq"] > seqs[tels["u2"]], True)
    w.check("«Schimbă cheile» лечит", (w.pe.rozdat(w.k.gen()), w.chei("u2", tels["u2"]) == {k: w.g()[k] for k in w.rights("u2")}), (True, True))


async def _s_server(w: World) -> None:
    """Отключил сервер: по причине решается, менять ли ключи; программа могла быть выключена."""
    tels = await w.team()
    his = sorted(w.rights("u2"))

    async def gone(tel: str, why: str) -> list[str]:
        was = w.g()
        w.stand.told[tel], w.stand.why[tel] = "off", why
        await w.ticks()
        w.check(f"{why}: у нас погашен", (await w.db.app_phone_get(tel))["off_at"] is not None, True)
        return w.newer(was)

    async def fresh(uid: str = "u2") -> str:
        # время подключения — до секунды: рукой двух телефонов за секунду не подключить, стенд успевает
        for r in await w.db.app_phone_rows():
            await w.db._execute("UPDATE app_phones SET linked_at = ? WHERE id = ?", (r["linked_at"] - timedelta(minutes=1)).isoformat(), r["id"])
        return await w.linked(uid, pk=KEYS["stranger"]["pk"])

    tel = tels["u2"]
    for why in ("cont", "telefon", "pin"):
        w.check(f"{why}: ключи человека сменились", await gone(tel, why), his)
        tel = await fresh()
    w.check("десять ошибок PIN: человек остался, место его", (await w.alive())[1], ["u1", "u2", "u3"])
    w.check("месяц не открывали: ключи прежние", await gone(tel, "vechi"), [])
    was = w.g()
    w.check("«Pierdut sau furat» — и у отключённого", (await w.pe.pierdut(tel, "Dir Popa"), w.newer(was)), (w.ap.OUT, his))
    w.check("просто убрать отключённый нельзя", await w.ap.remove(tel, "x"), w.ap.GONE)

    old = await fresh()
    new = await fresh()
    w.check("подключил заново сам — ключи прежние", await gone(old, "program"), [])
    await fresh("u3")
    w.check("телефон перешёл другому — ключи прежнего сменились", await gone(new, "program"), his)
    lone = await fresh()
    w.check("«заново», а нового телефона у нас нет — как кража", await gone(lone, "program"), his)
    lone = await fresh()
    w.check("причина не названа — как кража", await gone(lone, "неизвестно"), his)

    tel = await fresh()
    await w.down()
    was = w.g()
    w.stand.told[tel], w.stand.why[tel] = "off", "cont"
    await w.up()
    await w.ticks()
    w.check("отключили из кабинета при выключенной программе — включилась и сменила", ((await w.db.app_phone_get(tel))["off_at"] is not None, w.newer(was)),
            (True, his))
    w.check("и раздала остальным", w.chei("u1", tels["u1"]) == {k: w.g()[k] for k in w.rights("u1")}, True)

    tel = await fresh()
    was = w.g()
    w.stand.told[tel], w.stand.why[tel] = "off", "cont"
    with w.broken("app_phone_off"):
        await w.loop.tick()
    w.check("упала между файлом и базой: файл первый", (w.newer(was), (await w.db.app_phone_get(tel))["off_at"]), (his, None))
    was = w.g()
    await w.again()
    await w.ticks()
    w.check("на старте доведено, второй смены нет", ((await w.db.app_phone_get(tel))["off_at"] is not None, w.newer(was)), (True, []))

    tel = await fresh()
    was = w.g()
    w.stand.told[tel], w.stand.why[tel] = "off", "pin"
    with w.busy():
        await w.ticks()
        w.check("файл занят: база ждёт файла", ((await w.db.app_phone_get(tel))["off_at"], w.newer(was)), (None, []))
    await w.ticks()
    w.check("освободился — сменилось", ((await w.db.app_phone_get(tel))["off_at"] is not None, w.newer(was)), (True, his))


async def _s_all(w: World) -> None:
    """«Oprește toate telefoanele»: оборвалось посередине — доводится, ключи новые все."""
    tels = await w.team()
    root, was = w.k._root, w.g()
    with w.busy(after=1):
        w.check("файл занят на втором человеке — не доведено", (await w.pe.opreste_tot("x"), len((await w.alive())[1])), ("app_key_fail", 2))
    await w.again()
    await w.ticks()
    w.check("на старте доведено: никого, сервер знает", (await w.alive(), [w.stand.told[t] for t in tels.values()]), (([], []), ["off"] * 3))
    w.check("корень новый, все поколения выше", (w.k._root != root, min(w.g().values()) > max(was.values())), (True, True))
    said = [x for x in await w.said() if x == "Toate telefoanele au fost oprite"]
    root = w.k._root
    await w.ticks()
    w.check("и один раз", (len(said), w.k._root == root), (1, True))
    back = await w.linked("u2", pk=KEYS["stranger"]["pk"])
    await w.ticks()
    w.check("подключили заново — связка новая", list(w.chei("u2", back)), w.rights("u2"))
    w.check("целиком", (await w.pe.opreste_tot("x"), await w.alive()), (w.ap.OUT, ([], [])))


async def _s_window(w: World) -> None:
    """Полный список не гасит телефон, который в эту минуту подключают."""
    tels = await w.team()
    p = await w.to_compare("u2", pk=KEYS["stranger"]["pk"])
    p.yes()
    w.stand.end_mode = "lost"
    id = w.ap.window()["id"]
    w.check("ответ на «Da» потерян", await w.ap.finish(id, True, "x"), w.ap.OFFLINE)
    tel = p.k["phone"]
    w.check("якорь: на сервере телефон уже есть, у нас нет", (w.stand.told[tel], await w.db.app_phone_get(tel)), ("on", None))
    n = len(w.stand.lists)
    w.auth.save_user("u3", name="Med Rusu", role="medic", doctor_id=w.docs[1])
    await w.ticks()
    w.check("список подождал, телефон жив", (len(w.stand.lists), w.stand.told[tel]), (n, "on"))
    w.stand.end_mode = "ok"
    w.check("повторили «Da»", await w.ap.finish(id, True, "x"), w.ap.LINKED)
    await w.ticks()
    mine = next(o for o in w.stand.lists[-1]["oameni"] if tel in o["tel"])
    w.check("второй телефон — у того же человека, связка есть", (sorted(mine["tel"]), mine["om"], list(w.chei("u2", tel))),
            (sorted([tels["u2"], tel]), await w.om("u2"), w.rights("u2")))

    # «Oprește» во время «Da»: что бы ни успело первым, живого телефона у отключённого нет
    p = await w.to_compare("u2", pk=KEYS["stranger"]["pk"])
    p.yes()
    om = await w.om("u2")
    await asyncio.gather(w.ap.finish(w.ap.window()["id"], True, "x"), w.ap.person_off(om, "x"))
    await w.ticks(3)
    w.check("«Da» и «Oprește» разом", ("u2" in (await w.alive())[0], w.stand.told.get(p.k["phone"]) == "on"), (False, False))


async def _s_lost(w: World) -> None:
    """Файл ключей пропал или испорчен: с ним пропал список отключённых, и верить нельзя никому."""
    tels = await w.team()
    f = w.d / w.k.NAME
    for name, hurt in (("испорчен", lambda: f.write_text("{", encoding="utf-8")), ("пропал", f.unlink)):
        w.check(f"якорь: {name}: телефоны живы", len((await w.alive())[0]), 3)
        await w.down()
        hurt()
        await w.up()
        await w.ticks()
        w.check(f"{name}: телефоны погашены и у нас, и на сервере", ((await w.alive())[0], {w.stand.told[t] for t in tels.values()}), ([], {"off"}))
        tels = {uid: await w.linked(uid, pk=KEYS[who]["pk"]) for uid, who in PHONES.items()}
        w.k.creeaza(w.stand.key["kid"])
        await w.ticks()
        w.check(f"{name}: подключили заново — ключи есть", list(w.chei("u3", tels["u3"])), w.rights("u3"))
    for uid in PHONES:
        await w.ap.person_off(await w.om(uid), "x")
    await w.ticks()
    await w.linked("u1", pk=KEYS["phone"]["pk"])
    await w.db._execute("UPDATE app_people SET drepturi = '[]'")
    await w.down()
    f.unlink()
    await w.up()
    await w.ticks()
    w.check("ключей ещё не выдавали — файла и не было, телефон цел", (await w.alive())[0], ["u1"])


async def _s_screen(w: World) -> None:
    """Модель экрана, выбор «кто остаётся», предел дня, отказы сервера, адрес QR."""
    tels = await w.team()
    w.auth.save_user("u4", name="Med Fara", role="medic", pin="112233")
    oms = {u: await w.om(u) for u in PHONES}
    d = await w.pe.lista()
    w.check("каждый — со своими телефонами, врач без карточки серый",
            [(o["uid"], o["om"], o["gata"], o["ramane"], [p["id"] for p in o["phones"]]) for o in d["oameni"]],
            [("u1", oms["u1"], True, True, [tels["u1"]]), ("u2", oms["u2"], True, False, [tels["u2"]]),
             ("u3", oms["u3"], True, False, [tels["u3"]]), ("u4", "", False, False, [])])
    w.stand.places = 2
    w.auth.save_user("u2", name="Ana", role="medic", doctor_id=w.docs[1])
    await w.ticks()
    w.check("мест стало два", (await w.pe.lista())["max"], 2)
    w.check("больше мест не выбрать, чужого не назвать", (await w.pe.alege([oms["u2"], oms["u3"]]), await w.pe.alege(["o_strain"])), (False, False))
    w.check("выбор", await w.pe.alege([oms["u3"]]), True)
    await w.ticks()
    w.check("сервер узнал, кто остаётся", {o["om"]: o["ramane"] for o in w.stand.lists[-1]["oameni"]}, {oms["u1"]: True, oms["u2"]: False, oms["u3"]: True})

    w.stand.fise = [{"om": oms["u3"], "n": 1000}]
    await w.ticks(3)
    text = "Descărcare neobișnuită pe telefon: Med Rusu"
    w.check("предел дня: в летописи один раз, на экране видно", ([x for x in await w.said() if "neobișnuit" in x], [o["uid"] for o in (await w.pe.lista())["oameni"] if o["limita"]]),
            ([text], ["u3"]))

    for code, want in (("rez_off", w.ap.STAFF), ("prea_multi", w.ap.LIMIT), ("rez_limit", w.ap.LIMIT), ("prea_multe_telefoane", w.ap.PREA_MULTE),
                       ("altceva", w.ap.OFFLINE)):
        w.stand.new_reply = (409, {"ok": False, "code": code, "text": ""})
        w.check(f"отказ сервера {code}", (await w.ap.start("u1"), w.ap.window()), (want, None))
    w.stand.new_reply = None

    link, _ = await w.loop.ready()
    live = type(link)(w.loop.wire.base_of(w.lic.SERVER_URL), link.token, link.clinic, link.key, {})
    who, good = w.auth.find_user("u1"), {"lid": "l" * 22, "code": "ABCDEFGH", "ios": False}
    w.check("якорь: боевой сервер — cloud", live.base, "https://cloud.dentpilot.md/v1/app/")
    w.check("QR боевого сервера ведёт только на zi", {h: w.ap._opened({**good, "url": f"https://{h}/leaga#ABCDEFGH"}, live, who, "o_x") is not None
                                                     for h in ("zi.dentpilot.md", "cloud.dentpilot.md", "zi.dentpilot.md.exemplu.md", "app.dentpilot.md")},
            {"zi.dentpilot.md": True, "cloud.dentpilot.md": False, "zi.dentpilot.md.exemplu.md": False, "app.dentpilot.md": False})


async def _s_stop(w: World) -> None:
    """Учётку удалили или врач остался без карточки — человек отключён; профиль в правке ничего не решает."""
    tels = await w.team()
    was, his = w.g(), sorted(w.rights("u3"))
    rev = w.eng.CLINIC_REV
    w.eng.CLINIC_REV = rev + 1
    w.auth.save_user("u3", name="Med Rusu", role="medic", doctor_id="")
    await w.ap.sweep()
    w.check("профиль правят в эту минуту — никого не трогаем", (await w.alive())[1], ["u1", "u2", "u3"])
    w.eng.CLINIC_REV = rev
    await w.ap.swept()
    await w.ticks()
    w.check("врач без своей карточки: отключён, ключи сменены", ((await w.alive())[1], w.newer(was), w.stand.told[tels["u3"]]), (["u1", "u2"], his, "off"))
    was, his = w.g(), sorted(w.rights("u2"))
    w.auth.delete_user("u2")
    await w.ap.swept()
    await w.ticks()
    w.check("учётку удалили", ((await w.alive())[1], w.newer(was)), (["u1"], his))
    real, w.auth.phone_people = w.auth.phone_people, lambda: None
    was = w.g()
    await w.ticks()
    w.check("учётки не читаются — ждём", ((await w.alive())[1], w.newer(was)), (["u1"], []))
    w.auth.phone_people = real


SCENES = {"share": _s_share, "count": _s_count, "limit": _s_limit, "role": _s_role, "off": _s_off, "cut": _s_cut, "wait": _s_wait, "server": _s_server,
          "all": _s_all, "window": _s_window, "lost": _s_lost, "screen": _s_screen, "stop": _s_stop}


def _worker(name: str, d: str) -> None:
    base = pathlib.Path(d)
    ts._clinic_weekdays(base)
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
                       "DENTART_DATA_DIR": str(base), "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV})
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


def _scene(name: str):
    def suite(res: Result) -> None:
        d = pathlib.Path(tempfile.mkdtemp(prefix=f"dp_people_{name}_"))
        try:
            p = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "worker", name, str(d)], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=300, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), "RESULT []")
            out = json.loads(line[7:])
            for label, ok, detail in out:
                res.ok(label, ok, detail)
            res.ok(f"сцена дошла до конца ({len(out)})", p.returncode == 0 and bool(out), p.stderr[-2500:])
        finally:
            _rmtree_settled(d)
    suite.__doc__ = SCENES[name].__doc__
    return suite


suite_share, suite_count, suite_limit, suite_role, suite_off = (_scene(n) for n in ("share", "count", "limit", "role", "off"))
suite_cut, suite_wait, suite_server, suite_all = (_scene(n) for n in ("cut", "wait", "server", "all"))
suite_window, suite_lost, suite_screen, suite_stop = (_scene(n) for n in ("window", "lost", "screen", "stop"))


def suite_step(res: Result) -> None:
    """Шаг людей: база прежней схемы, обрыв между таблицей и колонкой, повтор строк не трогает."""
    sys.path.insert(0, str(BOT))
    from app import db as appdb
    step = next((k for k, v in appdb.MIGRATIONS.items() if v is appdb.APP_PEOPLE_DDL), 0)
    if not res.ok("якорь: шаг людей есть и исполняется", 0 < step <= appdb.SCHEMA_VERSION, str(step)):
        return
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_people_"))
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
                    con.execute("SELECT id, om FROM app_phones").fetchall(), con.execute("SELECT om, uid FROM app_people").fetchall())
        finally:
            con.close()
    v, back = str(appdb.SCHEMA_VERSION), f"UPDATE schema_meta SET value = '{step - 1}' WHERE key = 'version'"
    row = "INSERT INTO app_phones(id, uid, role, pk, kid, linked_at) VALUES('t', 'u', 'director', 'p', 'k', '2026-12-24T08:00:00+00:00')"
    try:
        with Server(dir_=work):
            pass
        res.check("чистая база", run(), (v, [], []))
        res.check("прежняя схема: телефон цел, человека у него нет",
                  run(row, "DROP TABLE app_people", "ALTER TABLE app_phones DROP COLUMN om", back), (v, [("t", "")], []))
        res.check("обрыв между таблицей и колонкой", run("ALTER TABLE app_phones DROP COLUMN om", back), (v, [("t", "")], []))
        res.check("всё есть, версия не дописана: строки целы",
                  run("INSERT INTO app_people(om, uid, on_at) VALUES('o_1', 'u', '2026-12-24T08:00:00+00:00')", "UPDATE app_phones SET om = 'o_1'", back),
                  (v, [("t", "o_1")], [("o_1", "u")]))
    finally:
        _rmtree_settled(work)


def suite_quiet(res: Result) -> None:
    """Живая программа без телефонов: ни списка людей, ни строк, ни слова в логе."""
    stand = tph.PhoneStand()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_people_quiet_"))
    try:
        ts._clinic_weekdays(d)
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {})
        with Server(dir_=d, env={**ts.KEY_ENV, "DENTART_APP_TICK_S": "0.3"}) as s:
            res.ok("три прохода прошли", ts._wait(lambda: stand.ops().count("take") >= 3))
            log = s.log_text()
        res.check("ничего, кроме забора", set(stand.ops()), {"take"})
        res.check("в логе о людях ни слова", re.findall(r"people:.*|phones:.*", log), [])
        con = sqlite3.connect(str(d / "dental.db"))
        try:
            res.check("людей в базе нет", con.execute("SELECT count(*) FROM app_people").fetchone()[0], 0)
        finally:
            con.close()
    finally:
        stand.close()
        _rmtree_settled(d)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        _worker(sys.argv[2], sys.argv[3])
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Люди с телефоном\"")
        sys.exit(2)
