"""Копия для телефонов: пометки каждой таблицы, снятие по квитанции, карточка дня на сервере, включение, выключение, шаг 20."""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import zlib
from datetime import datetime, timedelta, timezone

import test_app_phones as tap
import test_cereri as tc
import test_plink as tp
import test_sms as ts
from harness import BOT, PYTHON, Client, Result, Server, _rmtree_settled, add_appt, appt_id, clinic_today

# свой список, не из программы: таблица, выпавшая из `COPY_MARKS`, обязана покраснеть здесь
TABLES = ("patients", "patient_alerts", "anamneza", "teeth", "bridges", "visit_records", "plan_items", "payments",
          "appointments", "appt_calls", "cereri")
BANNED = ("2001122334455", "str. Ascunsă 7", "proba@exemplu.test", "CNAM-778", "gender-x")


def _keys_file(d: pathlib.Path) -> dict:
    """Ключи копии живой программы."""
    end = time.monotonic() + 1
    while True:
        try:
            return json.loads((d / "app-copy.json").read_text(encoding="utf-8"))
        except PermissionError:
            # пока программа подменяет файл, Windows отказывает чужому чтению
            if time.monotonic() > end:
                raise
        time.sleep(0.02)


def card_body(d: pathlib.Path, clinic: str, card: dict, imya: str, vid: str, predmet: str) -> dict | None:
    """Открыть карточку, как телефон; None — это карточка другого предмета."""
    from Cryptodome.Cipher import AES

    from app import dpapi
    from app.core import app_key as ak
    st = _keys_file(d)
    g = st["g"].get(imya, st["g0"])
    k = ak.card_key(imya, g, ak.drept(ak.unb64(dpapi.unprotect(st["r"]), 32), clinic, imya, g))
    if ak.card_id(k, vid, predmet) != card["id"]:
        return None
    raw = ak.unb64(card["ct"], 256 * 1024)
    c = AES.new(k.kc, AES.MODE_GCM, nonce=ak.unb64(card["iv"], 12))
    c.update(ak.parti(ak.CARD, clinic, card["id"], k.t, k.g, ak.CARD_SET))
    plain = c.decrypt_and_verify(raw[:-16], raw[-16:])
    return json.loads(zlib.decompress(plain[4:4 + int.from_bytes(plain[:4], "big")]))


class CopyStand(tap.PhoneStand):
    """Двойник хранилища: `put_mode` — ok | lost (записал, не ответил) | down | код отказа; `take_n` — столько ещё принять, дальше ничего."""
    # как настоящее: стирает раньше, чем кладёт, а повтор с тем же отпечатком принимает, но не записывает

    def __init__(self):
        super().__init__()
        self.put_mode, self.stare_mode, self.take_n, self.refuz = "ok", "ok", None, set()
        self.on, self.shut = True, None     # shut: чем отвечает закрытый раздел; 404 — и поля `copie` в заборе нет
        self.lay: dict[str, dict] = {}          # что лежит: номер → карточка
        self.pulses: dict[str, dict] = {}
        self.at: dict[str, float] = {}          # когда карточка легла
        self.puts: list[dict] = []
        self.states: list[tuple] = []
        self.open: set[str] = set()             # ключи клиники, чья копия начата словом «prima»
        self.gen, self.page, self.lists = 0, 1500, 0
        self.stare, self.epoca, self.cur = "", "e1", 0
        stand, base_h = self, self.srv.RequestHandlerClass

        class H(base_h):
            def do_POST(self):
                deep = {"/v1/app/copy/put": stand.copy_put, "/v1/app/copy/stare": stand.copy_stare, "/v1/app/copy/list": stand.copy_list}.get(self.path)
                if deep is None:
                    super().do_POST()
                    return
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                self._reply(*deep(body))

        self.srv.RequestHandlerClass = H

    def copy_put(self, b: dict):
        self.puts.append(b)
        if self.shut:
            return self.shut
        if self.put_mode in ("down", "absent"):
            return 503 if self.put_mode == "down" else 404, None
        if b["kid"] not in self.open:
            return self._no(403, "opt_off")
        if self.put_mode not in ("ok", "lost"):
            return self._no(403, self.put_mode)
        self.gen = b["gen"]
        ids = list(dict.fromkeys([c["id"] for c in b["cards"]] + b["del"]))
        taken = [i for i in ids if i not in self.refuz][:self.take_n]
        self.take_n = None if self.take_n is None else self.take_n - len(taken)
        for i in b["del"]:
            if i in taken:
                self.cur += self.lay.pop(i, None) is not None
                self.pulses.pop(i, None)
        for c in b["cards"]:
            old = self.lay.get(c["id"])
            if c["id"] in taken and (old is None or (old["fp"], old["g"]) != (c["fp"], c["g"])):
                self.lay[c["id"]], self.at[c["id"]] = c, time.time()
                self.cur += 1
        for c in b["puls"]:
            self.pulses[c["id"]] = c
        if self.put_mode == "lost":
            return 503, None
        return 200, {"ok": True, "done": taken + [c["id"] for c in b["puls"]], "cur": self.cur, "epoca": self.epoca,
                     "refuz": [{"id": i, "code": "size"} for i in ids if i in self.refuz]}

    def copy_list(self, b: dict):
        if b["kid"] not in self.open:
            return self._no(403, "opt_off")
        self.lists += 1
        rows = sorted([c["id"], c["fp"], c["g"]] for c in (*self.lay.values(), *self.pulses.values()) if c["id"] > b["dupa"])
        return 200, {"ok": True, "rand": rows[:self.page], "urm": rows[self.page - 1][0] if len(rows) > self.page else ""}

    def lose(self, epoca: str) -> None:
        """Файл копии пропал, и хранилище завело новый, пустой."""
        self.lay.clear()
        self.pulses.clear()
        self.epoca, self.cur, self.stare = epoca, 0, "ramane"

    def op_take(self, b: dict, dev: str):
        st, body = super().op_take(b, dev)
        live = b.get("kid") in self.open
        if self.shut and self.shut[0] == 404:
            return st, {k: v for k, v in body.items() if k != "copie"}
        return st, {**body, "copie": {"on": self.on, "stare": self.stare if live else "oprita", "acord": True, "gen": self.gen,
                                      "cur": self.cur if live else 0, "epoca": self.epoca if live else ""}} if st == 200 else body

    def copy_stare(self, b: dict):
        if self.shut:
            return self.shut
        if self.stare_mode == "down":
            return 503, None
        if self.stare_mode != "ok":
            return self._no(403, self.stare_mode)
        self.states.append((b["stare"], b["n"], b["total"]))
        if b["stare"] == "se_sterge" and not self.open and not self.lay:
            return 200, {"ok": True, "stare": "oprita"}     # как настоящий: стирать уже нечего
        self.stare = b["stare"]
        if b["stare"] == "prima":
            self.open.add(b["kid"])
        if b["stare"] == "se_sterge":
            self.open.discard(b["kid"])
            self.lay.clear()
            self.pulses.clear()
        return 200, {"ok": True, "stare": b["stare"]}


class World(tc.World):
    def __init__(self, d: pathlib.Path):
        super().__init__(d)
        self.stand.close()
        self.stand, self.works = CopyStand(), False
        self.stand.cereri = {"visible": False, "on": False}
        tp._license(d, {"url": self.stand.url, "token": ts.TOKEN}, {})

    async def up(self) -> None:
        await super().up()
        from app import engine as eng
        from app.core import app_cards, app_copy, app_keys
        self.eng, self.cards, self.copy, self.keys = eng, app_cards, app_copy, app_keys
        app_keys._st = None                 # перезапуск программы: память пуста, файл на месте
        app_copy._run["at"] = None
        app_copy.attach()
        await app_copy.startup()
        self.works = True

    async def down(self) -> None:
        self.works = False
        await super().down()

    async def on(self) -> None:
        if not self.works:
            await self.up()
        self.check("включилась", await self.copy.porneste("Dir Popa"), "copie_pornita")
        await self.drain()

    def expire(self, days: int) -> None:
        """Файл лицензии со сроком через `days`; меньше нуля — и льгота вышла."""
        until, z = tc._now() + timedelta(days=days), lambda t: t.strftime(tp.lr.TS)
        claim = dict(tp.lr.gen.CLAIMS["valid"], seq=9, issued_at=z(tc._now() - timedelta(days=90)), valid_until=z(until),
                     grace_until=z(until + timedelta(days=5)), renew={"url": self.stand.url, "token": ts.TOKEN}, features={})
        payload = tp.lr.gen.claim_bytes(claim)
        (self.d / "license.json").write_text(tp.lr.gen.envelope(payload, tp.lr.gen.sign(payload, tp.lr.gen.load_key())), encoding="utf-8")

    async def drain(self, most: int = 60) -> None:
        """Проходы до тишины: очередь пуста и сверка кончилась."""
        for _ in range(most):
            await self.loop.tick()
            while self.copy._walk and not self.copy._steps.done():
                await asyncio.sleep(0.01)
            if not self.copy._run["go"] and not self.copy._aud["st"]:
                return
        raise AssertionError(f"копия не догнала за {most} проходов")

    async def triggers(self) -> list[str]:
        return [r["name"] for r in await self.db._fetch("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'copy_%'")]

    async def dirty(self) -> list[tuple]:
        return [(r["k"], r["v"]) for r in await self.db._fetch("SELECT k, v FROM copy_dirty ORDER BY id")]

    async def appt(self, name: str, days: int, hour: int = 10, dk: str = "d2", phone: str = "") -> int:
        start = datetime.combine(self.cards.today() + timedelta(days=days), datetime.min.time(), self.eng.TZ).replace(hour=hour)
        got = await self.db.create_appointment(f"proba:{name}", name, phone, "ro", "Consultație", self.eng.DOCTORS[dk], start, doctor_id=dk,
                                               service_id="consult", duration_min=30)
        if not isinstance(got, int):
            raise AssertionError(f"визит не записан: {got!r}")
        return got

    async def patient(self, name: str, days: int = 1) -> int:
        """Новая фиша с визитом в первый свободный час этого дня; отдаёт номер фиши."""
        for hour in range(6, 23):
            try:
                aid = await self.appt(name, days, hour)
            except AssertionError:
                continue
            return await self.db._fetchval("SELECT patient_id FROM appointments WHERE id = ?", aid)
        raise AssertionError("в дне не осталось свободного часа")

    def day(self, days: int) -> str:
        return (self.cards.today() + timedelta(days=days)).isoformat()

    def zi(self, days: int, dk: str = "d2") -> dict | None:
        return self.body(f"zi:{dk}", "zi", self.day(days))

    def body(self, imya: str, vid: str, predmet: str = "") -> dict | None:
        where = self.stand.pulses if vid == "puls" else self.stand.lay
        return next((b for c in where.values() if (b := card_body(self.d, self.clinic, c, imya, vid, predmet)) is not None), None)

    def fise(self) -> dict[str, dict]:
        """Фиши на сервере по имени пациента."""
        got = [self.body("fise", "fisa", str(p)) for p in range(1, 60)]
        return {b["n"]: b for b in got if b}

    def cauta(self) -> list[list] | None:
        """Указатель, как его собирает телефон; None — головы нет или она называет часть, которой на сервере нет."""
        head, rows = self.body("fise", "idx"), {}
        if head is None:
            return None
        for part in [*(f"{head['baza']}|{i}" for i in range(head["n"])), *(f"{head['baza']}|+{j}" for j in range(head["urm"]))]:
            if (b := self.body("fise", "idx", part)) is None:
                return None
            rows |= {r[0]: r for r in b["rand"]}
        return [rows[k] for k in sorted(rows)]

    def card(self, imya: str, vid: str, predmet: str = "") -> dict | None:
        """Открытая карточка по её номеру: быстрее, чем примерять ключ ко всем."""
        i = self.keys.id_of(imya, vid, predmet)
        c = (self.stand.pulses if vid == "puls" else self.stand.lay).get(i)
        return c and card_body(self.d, self.clinic, c, imya, vid, predmet)

    async def diverg(self) -> list[str]:
        """Чем сервер расходится с картотекой, и что телефон счёл бы потерянным. Пусто — сошлось."""
        from app.core.app_cards_fisa import HEAD, index
        want, out = {}, []
        with self.db.reader() as con:
            for it in self.cards.plan(con, "*", "") - {HEAD}:
                if body := self.cards.build(con, it):
                    want[self.keys.id_of(*it)] = "|".join(it), self.keys.fp_of(it[1], body)
        have = {i: c["fp"] for i, c in self.stand.lay.items()}
        parts = {self.keys.id_of(*HEAD[:2], p) for p in index.predmete()}
        out += [f"нет {n}" if i not in have else f"старая {n}" for i, (n, fp) in want.items() if have.get(i) != fp]
        out += [f"лишняя {i}" for i in have.keys() - want.keys() - parts]
        rows = await self.db._fetch("SELECT id, name, phone FROM patients WHERE session_key NOT LIKE 'anon:%' ORDER BY id")
        if [[r["id"], r["name"], r["phone"] or None] for r in rows] != [[r[0], r[2], r[3]] for r in self.cauta() or []]:
            out.append("указатель")
        named = set()
        for k in self.keys.nume_chei():
            puls = self.card(k, "puls") or {"r": [], "gata": None}
            for name, n in puls["r"]:
                c = self.card(k, *name.split("|", 1))
                named.add(self.keys.id_of(k, *name.split("|", 1)))
                if c is None or c["h"]["n"] < n:
                    out.append(f"оглавление {k} {name}")
        out += [f"не названа {n}" for i, (n, _fp) in want.items() if n.split("|")[1] in ("clinica", "zi", "bani") and i not in named]
        return sorted(out)

    def names(self, days: int, dk: str = "d2") -> list[str]:
        return [v["p"]["n"] for v in (self.zi(days, dk) or {"viz": []})["viz"]]


# ---------- сцены ----------


async def _s_off(w: World) -> None:
    """Копию не включали: ни триггеров, ни запросов, ни файла ключей."""
    await w.up()
    await w.appt("Proba Unu", 1)
    await w.loop.tick()
    w.check("триггеров и пометок нет", (await w.triggers(), await w.dirty()), ([], []))
    w.check("серверу о копии ничего", (w.stand.puts, w.stand.states), ([], []))
    w.check("файла ключей копии нет, задача не запущена", ((w.d / "app-copy.json").exists(), w.copy._task), (False, None))
    w.check("состояние для экрана", w.copy.status(), {"on": False, "stare": "oprita", "n": 0, "total": 0, "at": None, "nu_s_au_strans": []})


async def _s_flow(w: World) -> None:
    """Включили — первая отправка; правки журнала доходят до карточки дня; содержимое — по спецификации."""
    await w.up()
    aid = await w.appt("Proba Unu", 1, phone="+37360000001")
    pid = await w.db._fetchval("SELECT patient_id FROM appointments WHERE id = ?", aid)
    await w.db.update_patient(pid, {"name": "Proba Unu", "phone": "+37360000001", "birth_date": "1990-05-02", "idnp": BANNED[0],
                                    "address": BANNED[1], "email": BANNED[2], "insurance": BANNED[3], "gender": BANNED[4]})
    await w.db.add_alert(pid, "allergy", "Penicilină")
    w.check("включилась", await w.copy.porneste("Dir Popa"), "copie_pornita")
    w.check("триггеры: по три на таблицу и предел", sorted(await w.triggers()),
            sorted([f"copy_{t}_{op}" for t in TABLES for op in ("ins", "upd", "del")] + ["copy_dirty_cap"]))
    await w.drain()
    w.check("сперва «prima», в конце «la_zi»", (w.stand.states[0][0], w.stand.states[-1]), ("prima", ("la_zi", 6, 6)))
    w.check("пометок не осталось", await w.dirty(), [])
    st = w.copy.status()
    w.check("экрану", (st["on"], st["stare"], st["n"], st["total"], st["at"] is not None), (True, "la_zi", 6, 6, True))

    zi = w.zi(1)
    v = zi["viz"][0]
    w.check("карточка дня", (zi["zi"], zi["med"], zi["h"]["k"], len(zi["viz"])), (w.day(1), "d2", "zi", 1))
    w.check("визит", {k: v.get(k) for k in ("id", "m", "d", "s", "sn", "st", "tip", "nota")},
            {"id": aid, "m": 600, "d": 30, "s": "consult", "sn": "Consultație", "st": "confirmed", "tip": None, "nota": None})
    w.check("пациент", {k: x for k, x in v["p"].items() if k != "c"},
            {"id": pid, "n": "Proba Unu", "t": "+37360000001", "dn": "1990-05-02", "al": [{"ton": "orange", "text": "Penicilină"}]})
    raw = await w.db._fetchval("SELECT CAST(created_at AS TEXT) || '' AS x FROM appointments WHERE id = ?", aid)
    w.check("отпечаток строки", v["c"], w.cards.created(raw))
    text = json.dumps([zi, w.body("fise", "clinica")], ensure_ascii=False)
    w.check("в карточках нет IDNP, адреса, почты, страховки, пола", [x for x in BANNED if x in text], [])

    cl = w.body("fise", "clinica")
    w.check("клиника", (cl["nume"], cl["tara"], cl["valuta"], cl["prefix"], cl["fus"], cl["pas"], cl["oferta"]),
            (w.eng.CLINIC_NAME, "MD", "MDL", "373", "Europe/Chisinau", 5, 15))
    w.check("врачи", [(m["id"], m["activ"]) for m in cl["med"]], [(k, w.eng.DOCTOR_META[k]["active"]) for k in w.eng.DOCTORS])
    week = cl["orar"]["d2"]["s"]
    w.check("часы врача: семь дней, выходные пусты", (len(week), week[5], week[6], bool(week[0])), (7, [], [], True))
    w.check("в услугах нет цены", {k for s in cl["serv"] for k in s} <= {"id", "nume", "dur", "med"}, True)

    p2, pf = w.body("zi:d2", "puls"), w.body("fise", "puls")
    w.check("оглавление врача", (p2["gata"], [r[0] for r in p2["r"]]), (True, [f"zi|{w.day(1)}"]))
    w.check("оглавление клиники: фиш первой отправки в нём нет", [r[0] for r in pf["r"]], ["clinica|", "idx|"])
    w.check("номер в оглавлении не больше номера карточки", 0 < p2["r"][0][1] <= zi["h"]["n"], True)
    w.check("у врача без визитов оглавление пустое", w.body("zi:d3", "puls")["r"], [])
    w.check("оглавления — отдельной последней посылкой", [(len(p["cards"]), bool(p["puls"])) for p in w.stand.puts][-1], (0, True))

    n = len(w.stand.puts)
    await w.loop.tick()
    w.check("ничего не менялось — запросов нет", len(w.stand.puts), n)
    await w.db._execute("UPDATE patients SET notes = 'x' WHERE id = ?", pid)
    await w.drain()
    w.check("правка мимо карточки: пометка снята, карточка не едет", (await w.dirty(), len(w.stand.puts)), ([], n))

    await w.db.set_appt_call(aid, "noanswer")
    await w.db.save_anamneza(pid, "diabet", {})
    await w.db.set_status(aid, "waiting")
    await w.drain()
    v = w.zi(1)["viz"][0]
    w.check("звонок, приход и анамнез в карточке", (v["ap"]["r"], v["st"], list(v["in"]), len(v["p"]["al"])),
            ("noanswer", "waiting", ["waiting"], 2))
    w.check("новый номер в оглавлении больше прежнего", w.body("zi:d2", "puls")["r"][0][1] > p2["r"][0][1], True)
    await w.db.add_note(w.eng.DOCTORS["d3"], datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(days=2),
                        "Ședință", doctor_id="d3")
    await w.drain()
    got = [v for d in (1, 2, 3) for v in (w.zi(d, "d3") or {"viz": []})["viz"]]
    w.check("заметка журнала — без пациента", [(v["tip"], v["sn"], "p" in v) for v in got], [("nota", "Ședință", False)])


async def _s_day(w: World) -> None:
    """День опустел — стёрт, оглавление его не называет; отменённый визит едет; перенос пересобирает оба дня."""
    await w.up()
    one, two = await w.appt("Proba Unu", 1), await w.appt("Proba Doi", 2)
    await w.on()
    w.check("якорь: оба дня на сервере", (w.names(1), w.names(2)), (["Proba Unu"], ["Proba Doi"]))
    await w.db.set_status(two, "cancelled")
    await w.drain()
    w.check("отменённый остался в карточке", [v["st"] for v in w.zi(2)["viz"]], ["cancelled"])
    start = datetime.combine(w.cards.today() + timedelta(days=3), datetime.min.time(), w.eng.TZ).replace(hour=11)
    w.check("перенесён", await w.db.move_appointment(one, "d3", w.eng.DOCTORS["d3"], start), "")
    await w.drain()
    w.check("прежний день стёрт, новый у другого врача", (w.zi(1), w.names(3, "d3")), (None, ["Proba Unu"]))
    w.check("оглавление прежнего врача пустой день не называет", [r[0] for r in w.body("zi:d2", "puls")["r"]], [f"zi|{w.day(2)}"])
    await w.db._execute("DELETE FROM appointments WHERE id = ?", two)
    await w.down()
    await w.up()
    await w.drain()
    w.check("день опустел перед самым выключением — после старта стёрт", w.zi(2), None)
    old, n = await w.appt("Proba Trei", -20), len(w.stand.puts)
    await w.db._execute("UPDATE appointments SET starts_at = ? WHERE id = ?", f"{w.day(-40)}T09:00:00+00:00", old)
    await w.drain()
    w.check("старше месяца телефону не едет, и стирать просят один прежний день",
            (w.zi(-40), sum(len(p["del"]) for p in w.stand.puts[n:])), (None, 1))


async def _s_receipt(w: World) -> None:
    """Пометка живёт до квитанции: сервер лежал, ответ потерялся, принята часть, карточке отказано, программу перезапустили."""
    await w.on()
    w.stand.put_mode = "down"
    aid = await w.appt("Proba Unu", 1)
    await w.loop.tick()
    kept = await w.dirty()
    w.check("сервер лежит — пометки на месте", bool(kept), True)
    w.stand.put_mode = "lost"
    await w.loop.tick()
    w.check("сервер записал, ответ потерялся — пометки на месте", (w.names(1), await w.dirty()), (["Proba Unu"], kept))
    w.stand.put_mode = "ok"
    await w.drain()
    w.check("квитанция пришла — сняты", (w.names(1), await w.dirty()), (["Proba Unu"], []))

    # пациент с визитами в двух днях: пометка одна, карточек две
    await w.appt("Proba Unu", 2)
    await w.drain()
    pid = await w.db._fetchval("SELECT patient_id FROM appointments WHERE id = ?", aid)
    await w.db._execute("UPDATE patients SET name = 'Proba Nou' WHERE id = ?", pid)
    w.stand.take_n = 1
    await w.loop.tick()
    w.check("принята одна карточка из двух — пометка стоит", (w.names(1), w.names(2), await w.dirty()),
            (["Proba Nou"], ["Proba Unu"], [("p", str(pid))]))
    w.stand.take_n = None
    await w.drain()
    w.check("обе приняты — снята", (w.names(1), w.names(2), await w.dirty()), (["Proba Nou"], ["Proba Nou"], []))

    w.stand.put_mode = "down"
    await w.db._execute("UPDATE patients SET name = 'Proba Alt' WHERE id = ?", pid)
    await w.loop.tick()
    await w.down()
    w.stand.put_mode = "ok"
    await w.up()
    await w.drain()
    w.check("перезапуск ничего не потерял", (w.names(1), await w.dirty()), (["Proba Alt"], []))

    # остаётся одна карточка, которой сервер отказал: пометка ждёт, прочие идут
    w.stand.refuz = {w.keys.id_of("zi:d2", "zi", w.day(1))}
    await w.db._execute("UPDATE patients SET name = 'Proba Zece' WHERE id = ?", pid)
    await w.drain()
    w.check("отказ одной карточке другую не держит", (w.names(1), w.names(2), len(await w.dirty())), (["Proba Alt"], ["Proba Zece"], 1))
    w.check("экран её называет", w.copy.status()["nu_s_au_strans"], [f"zi|{w.day(1)}"])
    w.stand.refuz = set()
    for it in w.copy._bad:
        w.copy._bad[it] = 0.0
    await w.drain()
    w.check("через час прошла", (w.names(1), await w.dirty(), w.copy.status()["nu_s_au_strans"]), (["Proba Zece"], [], []))


async def _s_broken(w: World) -> None:
    """Один день не собирается: остальные ушли, готовность он не держит, в логе ни имени, ни даты."""
    await w.up()
    await w.appt("Proba Unu", 1)
    two = await w.appt("Proba Doi", 2)
    good, bad = w.cards.KINDS["zi"], w.day(1)

    def build(con, imya, predmet):
        if predmet == bad:
            raise ValueError("Proba Unu")
        return good.build(con, imya, predmet)

    w.cards.kind("zi", build, good.tables, good.plan, good.rank)
    try:
        w.check("включилась", await w.copy.porneste("Dir Popa"), "copie_pornita")
        await w.drain()
        s = w.copy.status()
        w.check("второй день ушёл, первый — нет", (w.zi(1), w.names(2)), (None, ["Proba Doi"]))
        w.check("готова, несобранное названо", (s["stare"], s["n"], s["total"], s["nu_s_au_strans"]), ("la_zi", 7, 8, [f"zi|{bad}"]))
        w.check("пометка стоит", await w.dirty(), [("*", "")])
        w.check("оглавление её не называет", [r[0] for r in w.body("zi:d2", "puls")["r"]], [f"zi|{w.day(2)}"])
        said = [x for x in w.log.said if x.startswith("copy")]
        w.check("в логе вид и тип ошибки", said, ["copy: card not built: zi ValueError"])
    finally:
        w.cards.KINDS["zi"] = good
    for it in w.copy._bad:
        w.copy._bad[it] = 0.0
    await w.drain()
    w.check("починилась — ушла, пометка снята", (w.names(1), await w.dirty()), (["Proba Unu"], []))

    calls: list = []
    pid = await w.db._fetchval("SELECT patient_id FROM appointments WHERE id = ?", two)

    def torn(con, k, v):
        calls.append(k)
        if k == "p" and v == str(pid):
            raise ValueError("Proba Rupt")
        return good.plan(con, k, v)

    w.cards.kind("zi", good.build, good.tables, torn, good.rank)
    n = len(w.log.said)
    try:
        await w.db._execute("UPDATE patients SET name = 'Proba Rupt' WHERE id = ?", pid)
        await w.appt("Proba Trei", 3)
        await w.drain()
        w.check("якорь: у больной пометки плана нет", (calls.count("p") > 0, w.names(2)), (True, ["Proba Doi"]))
        w.check("обычная правка доехала", w.names(3), ["Proba Trei"])
        w.check("больная пометка ждёт в базе и видна экрану", (await w.dirty(), w.copy.status()["stare"], w.copy.status()["nu_s_au_strans"]),
                ([("p", str(pid))], "la_zi", [f"p|{pid}"]))
        calls.clear()
        await w.loop.tick()
        w.check("до срока её не пробуют", calls, [])
        w.copy._lost["p", str(pid)] = (w.copy._lost["p", str(pid)][0], 0.0)
        await w.loop.tick()
        w.check("в срок пробуют, и снова ждёт", (calls, await w.dirty()), (["p"], [("p", str(pid))]))
        w.check("в логе одна строка: вид и тип ошибки", [x for x in w.log.said[n:] if x.startswith("copy")], ["copy: mark not planned: p ValueError"])
    finally:
        w.cards.KINDS["zi"] = good
    w.copy._lost["p", str(pid)] = (w.copy._lost["p", str(pid)][0], 0.0)
    await w.drain()
    w.check("вылечилась — уехала, пометка снята", (w.names(2), await w.dirty(), w.copy.status()["nu_s_au_strans"]), (["Proba Rupt"], [], []))
    await w.db._execute("UPDATE patients SET name = 'Proba Doi' WHERE id = ?", pid)
    await w.drain()

    def half(con, k, v):
        if k != "a" or calls:
            return good.plan(con, k, v)
        calls.append(k)
        w.eng.CLINIC_REV += 2           # профиль сохранили, пока план смотрел на пустой список врачей
        return []

    w.cards.kind("zi", good.build, good.tables, half, good.rank)
    calls.clear()
    try:
        await w.db._execute("DELETE FROM appointments WHERE starts_at LIKE ?", w.day(3) + "%")
        w.copy._forget()                # как после перезапуска: что лежит на сервере, программа не помнит
        await w.drain()
        await w.drain()
        w.check("профиль сменился во время разбора — опустевший день стёрт", (calls, w.zi(3), await w.dirty()), (["a"], None, []))
    finally:
        w.cards.KINDS["zi"] = good

    def blind(con, k, v):
        if k == w.cards.PROFIL:
            raise ValueError("proba")
        return good.plan(con, k, v)

    w.cards.kind("zi", good.build, good.tables, blind, good.rank)
    try:
        w.eng.CLINIC_REV += 2
        w.copy._run.update(stare="prima", puls=-w.copy.PULS)     # оглавление — сразу
        await w.drain()
        w.check("план всей копии сорвался — «готово» не говорится", (w.copy.status()["stare"], w.stand.states[-1][0], w.body("zi:d2", "puls")["gata"]),
                ("prima", "prima", False))
    finally:
        w.cards.KINDS["zi"] = good
    w.copy._lost[w.cards.PROFIL, ""] = ([], 0.0)
    await w.drain()
    w.check("план удался — готова", (w.copy.status()["stare"], w.copy._lost), ("la_zi", {}))

    # знаки случайные, чтобы не сжались: шифровка больше 64 КиБ
    w.cards.kind("zi", lambda *a: {**good.build(*a), "x": secrets.token_hex(70_000)}, good.tables, good.plan, good.rank)
    try:
        await w.db._execute("UPDATE appointments SET comment = 'x' WHERE id = ?", two)
        n = len(w.stand.puts)
        await w.drain()
        w.check("больше предела — не отправлена, на сервере прежняя", ([c for p in w.stand.puts[n:] for c in p["cards"]], w.names(2)),
                ([], ["Proba Doi"]))
        w.check("сказано кодом, пометка стоит", ([x for x in w.log.said if x.startswith("copy")][-1], bool(await w.dirty()),
                                                 w.copy.status()["nu_s_au_strans"]), ("copy: card not sealed: zi size", True, [f"zi|{w.day(2)}"]))
    finally:
        w.cards.KINDS["zi"] = good


async def _s_switch(w: World) -> None:
    """Выключение: связь есть, связи нет, перезапуск посередине; отказы сервера при включении и потом."""
    await w.up()
    await w.appt("Proba Unu", 1)
    w.stand.stare_mode = "no_acord"
    w.check("сервер отказал — не включена", (await w.copy.porneste("Dir Popa"), w.keys.pornita(), await w.triggers()), ("no_acord", False, []))
    w.stand.stare_mode = "down"
    w.check("связи нет — не включена", (await w.copy.porneste("Dir Popa"), w.keys.pornita()), ("license_request_offline", False))
    w.stand.stare_mode = "ok"
    await w.copy.porneste("Dir Popa")
    await w.drain()
    w.check("якорь: копия на сервере", len(w.stand.lay), 6)
    w.check("задача, которая замечает правку, запущена", w.copy._task is not None and not w.copy._task.done(), True)
    w.check("второе нажатие — то же слово, без новой отправки", (await w.copy.porneste("Dir Popa"), w.copy.status()["stare"]),
            ("copie_pornita", "la_zi"))

    w.stand.stare_mode = "down"
    w.check("выключена без связи", await w.copy.opreste("Dir Popa"), "copie_se_sterge")
    w.check("триггеров и пометок нет сразу", (await w.triggers(), await w.dirty(), w.copy._task), ([], [], None))
    await w.loop.tick()
    w.check("сервер ещё не знает", (len(w.stand.lay), w.copy.status()["stare"]), (6, "se_sterge"))
    await w.down()
    w.stand.stare_mode = "ok"
    await w.up()
    w.check("после перезапуска триггеров нет", (await w.triggers(), w.copy.status()["stare"]), ([], "se_sterge"))
    await w.loop.tick()
    w.check("сервер стёр", (w.stand.lay, w.copy.status()["stare"]), ({}, "oprita"))
    n = len(w.stand.states)
    await w.down()
    await w.up()
    await w.loop.tick()
    w.check("дважды не просит", len(w.stand.states), n)

    await w.copy.porneste("Dir Popa")
    await w.drain()
    w.stand.put_mode = "opt_neplatit"
    await w.appt("Proba Doi", 2)
    await w.loop.tick()
    w.check("не оплачено — триггеры и пометки остались", (len(await w.triggers()), bool(await w.dirty()), w.copy.status()["stare"]),
            (34, True, "opt_neplatit"))
    n = len(w.stand.puts)
    await w.loop.tick()
    w.check("и до срока не стучится", len(w.stand.puts), n)
    w.stand.put_mode = w.stand.stare_mode = "opt_off"
    w.copy._run["until"] = 0.0
    await w.loop.tick()
    await w.loop.tick()
    w.check("опции нет — выключена", (await w.triggers(), await w.dirty(), w.keys.pornita(), w.copy.status()["stare"]), ([], [], False, "oprita"))
    said = [r["text"] for r in await w.db._fetch("SELECT text FROM activity WHERE kind = 'app' AND text LIKE 'Copia pe server%' ORDER BY id")]
    w.check("летопись", said, ["Copia pe server a fost pornită", "Copia pe server a fost oprită"] * 2)

    w.stand.put_mode = w.stand.stare_mode = "ok"
    await w.copy.porneste("Dir Popa")
    await w.drain()
    w.check("якорь: копия снова на сервере", (w.names(1), w.names(2)), (["Proba Unu"], ["Proba Doi"]))
    w.stand.put_mode = "absent"
    await w.appt("Proba Trei", 3)
    await w.loop.tick()
    left = w.copy._run["until"] - time.monotonic()
    w.check("404 на минуту выкладки — пауза минута, не час", (w.copy.status()["stare"], 0 < left <= 60), ("absent", True))
    w.stand.put_mode, w.stand.stare_mode = "ok", "down"
    await w.copy.opreste("Dir Popa")
    await w.db._execute("DELETE FROM appointments WHERE starts_at LIKE ?", w.day(2) + "%")
    w.check("прежняя копия не стёрта — новая не начинается", (await w.copy.porneste("Dir Popa"), w.keys.pornita()), ("license_request_offline", False))
    w.stand.stare_mode = "ok"
    w.check("включена снова", await w.copy.porneste("Dir Popa"), "copie_pornita")
    await w.drain()
    w.check("стёртое, пока копия была выключена, на сервере не осталось", (w.names(1), w.zi(2), len(w.stand.lay)), (["Proba Unu"], None, 9))

    await w.down()
    (w.d / "app-copy.json").unlink()
    await w.up()
    await w.loop.tick()
    w.check("файл ключей пропал — само ничего не стирается", (w.copy.status()["stare"], len(w.stand.lay)), ("oprita", 9))
    await w.copy.opreste("Dir Popa")
    await w.loop.tick()
    w.check("а нажали «выключить» — сервер стёр", (w.copy.status()["stare"], w.stand.lay), ("oprita", {}))

    await w.copy.porneste("Dir Popa")
    await w.drain()
    ids = set(w.stand.lay)
    await w.down()
    (w.d / "app-copy.json").unlink()
    await w.up()
    await w.copy.porneste("Dir Popa")
    await w.drain()
    w.check("файл ключей пропал, включили снова — прежних карточек нет", (len(ids), len(w.stand.lay), ids & set(w.stand.lay)), (9, 9, set()))


async def _s_shut(w: World) -> None:
    """Раздел на сервере закрыт или право кончилось: одно `on: false` не снимает ни триггеров, ни пометок, ни просьбы стереть."""
    await w.up()
    await w.appt("Proba Unu", 1)
    await w.on()
    w.check("якорь: копия на сервере, триггеры стоят", (len(w.stand.lay), len(await w.triggers())), (5, 31))
    for n, (name, shut) in enumerate((("одно `on: false`", None), ("503 opt_inchis", (503, {"ok": False, "code": "opt_inchis"})), ("404, поля в заборе нет", (404, None)))):
        w.stand.on, w.stand.shut, w.stand.put_mode, had = False, shut, "down", len(w.stand.lay)
        w.copy._run["until"] = 0.0
        await w.appt("Proba Doi", 2 + n)
        for _ in range(3):
            await w.loop.tick()
            w.copy._run["until"] = 0.0
        w.check(f"{name}: триггеры, пометки и ключи целы", (len(await w.triggers()), bool(await w.dirty()), w.keys.pornita(), w.copy.status()["on"], len(w.stand.lay)),
                (31, True, True, True, had))
        w.stand.on, w.stand.shut, w.stand.put_mode = True, None, "ok"
        w.copy._run["until"] = 0.0
        await w.drain()
        w.check(f"{name}: открыли — правка доехала без новой отправки", (bool(await w.dirty()), w.copy.status()["stare"], w.names(2 + n), [s for s, *_ in w.stand.states].count("prima")),
                (False, "la_zi", ["Proba Doi"], 1))

    for shut in ((503, {"ok": False, "code": "opt_inchis"}), (404, None)):
        w.stand.on, w.stand.shut = False, shut
        w.check(f"{shut[0]}: просьба стереть ждёт", await w.copy.opreste("Dir Popa"), "copie_se_sterge")
        for _ in range(2):
            await w.loop.tick()
        await w.down()
        await w.up()
        await w.loop.tick()
        w.check(f"{shut[0]}: и после перезапуска, а стёртой её не называют", (len(w.stand.lay) > 0, w.copy.status()["stare"], await w.db.get_meta(w.copy.STEARSA) or ""), (True, "se_sterge", ""))
        w.stand.on, w.stand.shut = True, None
        await w.loop.tick()
        w.check(f"{shut[0]}: открыли — стёрта", (w.stand.lay, w.copy.status()["stare"]), ({}, "oprita"))
        await w.copy.porneste("Dir Popa")
        await w.drain()


async def _s_late(w: World) -> None:
    """Режим чтения: стереть копию и отключить телефон можно, карточки не едут; лицензия кончилась совсем — то же."""
    await w.up()
    await w.appt("Proba Unu", 1)
    await w.on()
    w.stand.told["tel1"] = "on"
    await w.db.app_phone_add("tel1", uid="u1", role="director", name="Dir Popa", pk="pk", kid="k", label="Android", by="Dir Popa", om="om1")
    w.check("якорь: копия на сервере", (len(w.stand.lay) > 0, w.copy.status()["stare"]), (True, "la_zi"))

    w.expire(-20)
    await w.lic.refresh()
    w.check("якорь: режим чтения", (w.loop.target(), w.loop.target(late=True) is not None), (None, True))
    puts, states, calls = len(w.stand.puts), len(w.stand.states), len(w.stand.calls)
    await w.appt("Proba Doi", 2)
    await w.loop.tick()
    w.check("правка ждёт: ни карточки, ни слова серверу", (len(w.stand.puts) - puts, len(w.stand.states) - states, len(w.stand.calls) - calls,
                                                           bool(await w.dirty())), (0, 0, 0, True))

    await w.db.app_phone_off("tel1")
    await w.loop.tick()
    await w.loop.tick()
    w.check("телефон отключён на сервере, один раз; копия цела", (w.stand.offs, len(w.stand.lay) > 0), (["tel1"], True))

    w.stand.stare_mode = "down"
    w.check("«выключить» в режиме чтения", await w.copy.opreste("Dir Popa"), "copie_se_sterge")
    await w.loop.tick()
    w.check("связи нет — просьба ждёт", (len(w.stand.lay) > 0, w.copy.status()["stare"]), (True, "se_sterge"))
    w.stand.stare_mode = "ok"
    await w.loop.tick()
    w.check("сервер стёр, карточек не слали", (w.stand.lay, w.copy.status()["stare"], [s for s, *_ in w.stand.states[states:]],
                                               len(w.stand.puts) - puts), ({}, "oprita", ["se_sterge"], 0))
    w.check("сервер стирает, но «стёрта» ещё не сказал — программа тоже", await w.db.get_meta(w.copy.STEARSA), "")
    await w.loop.tick()
    w.check("спросила ещё раз, услышала «копии нет» и записала когда", (len(w.stand.states) - states, bool(await w.db.get_meta(w.copy.STEARSA))), (2, True))
    await w.loop.tick()
    w.check("дальше не спрашивает", (len(w.stand.states) - states, w.stand.offs), (2, ["tel1"]))


async def _s_damaged(w: World) -> None:
    """Файл ключей испорчен: включённая копия остаётся включённой, выключенная — выключенной."""
    file = w.d / "app-copy.json"

    async def spoil(how) -> None:
        await w.down()
        how()
        await w.up()

    def alien() -> None:
        file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), "r": "dpapi:AAAA"}), encoding="utf-8")

    await w.up()
    await w.appt("Proba Unu", 1)
    await w.on()
    w.check("якорь: копия на сервере", (w.names(1), w.copy.status()["stare"]), (["Proba Unu"], "la_zi"))
    n = len(w.stand.states)
    await spoil(lambda: file.write_text("{", encoding="utf-8"))
    w.check("до прохода экран говорит о ключах, а не «выключена»", (w.copy.status()["on"], w.copy.status()["stare"]), (True, "app_key_fail"))
    await w.appt("Proba Doi", 2)
    await w.drain()
    w.check("файл заведён заново — копия включена и едет", (w.keys.pornita(), w.names(1), w.names(2), len(await w.triggers()), w.copy.status()["stare"]),
            (True, ["Proba Unu"], ["Proba Doi"], 34, "la_zi"))
    await w.down()
    await w.up()
    await w.drain()
    w.check("и после перезапуска сервер стереть не просили", ([s for s, *_ in w.stand.states[n:] if s == "se_sterge"], w.names(2), w.keys.pornita()),
            ([], ["Proba Doi"], True))

    await spoil(alien)
    await w.drain()
    w.check("чужой Windows — то же", (w.keys.pornita(), w.names(2), w.copy.status()["stare"]), (True, ["Proba Doi"], "la_zi"))

    await spoil(alien)
    w.check("«выключить» при испорченном файле", (await w.copy.opreste("Dir Popa"), w.copy.status()["stare"]), ("copie_se_sterge", "se_sterge"))
    await w.loop.tick()
    w.check("сервер стёр", (w.stand.lay, w.keys.pornita(), await w.triggers()), ({}, False, []))
    await w.down()
    await w.up()
    w.check("после перезапуска сама не включилась", (w.keys.pornita(), await w.triggers(), w.copy.status()["stare"]), (False, [], "oprita"))

    await w.copy.porneste("Dir Popa")
    await w.drain()
    w.stand.stare_mode = "down"
    await w.copy.opreste("Dir Popa")
    await spoil(lambda: file.write_text("{", encoding="utf-8"))
    w.stand.stare_mode = "ok"
    await w.loop.tick()
    w.check("выключена до порчи — сервер стёр, копия не ожила", (w.stand.lay, w.keys.pornita(), w.copy.status()["stare"]), ({}, False, "oprita"))


async def _s_marks(w: World) -> None:
    """Каждая таблица, каждое действие: пометка стоит и у прежнего, и у нового хозяина строки."""
    await w.up()
    a1, a2 = await w.appt("Proba Unu", 1), await w.appt("Proba Doi", 2)
    row = {i: (await w.db._fetch("SELECT patient_id AS p, starts_at || '|' || doctor_id AS d FROM appointments WHERE id = ?", i))[0]
           for i in (a1, a2)}
    p1, p2, d1, d2 = row[a1]["p"], row[a2]["p"], row[a1]["d"], row[a2]["d"]
    await w.db._execute("INSERT INTO copy_dirty(k, v) VALUES('p', '1')")
    await w.db.copy_hook()
    w.check("триггеры поставлены — помечено всё, прежняя пометка цела", await w.dirty(), [("p", "1"), ("*", "")])
    got: dict = {}

    async def did(table: str, op: str, sql: str, *args) -> None:
        await w.db._execute("DELETE FROM copy_dirty")
        await w.db._execute(sql, *args)
        got[table, op] = sorted(set(await w.dirty()))

    async def row_of(table: str, **known) -> str:
        """Вставить строку: чего не назвали — по типу колонки; имена колонок берёт у базы."""
        cols = [c for c in await w.db._fetch(f"PRAGMA table_info({table})")
                if c["name"] in known or c["notnull"] and c["dflt_value"] is None]
        vals = [known.get(c["name"], 1 if c["type"] == "INTEGER" else "2026-12-01T08:00:00+00:00") for c in cols]
        await did(table, "ins", f"INSERT INTO {table}({', '.join(c['name'] for c in cols)}) VALUES({', '.join('?' * len(cols))})", *vals)

    P1, P2 = ("p", str(p1)), ("p", str(p2))
    for t in ("patient_alerts", "anamneza", "teeth", "bridges", "plan_items"):
        await row_of(t, patient_id=p1)
        await did(t, "upd", f"UPDATE {t} SET patient_id = ? WHERE patient_id = ?", p2, p1)
        await did(t, "del", f"DELETE FROM {t} WHERE patient_id = ?", p2)
        w.check(t, [got[t, op] for op in ("ins", "upd", "del")], [[P1], sorted([P1, P2]), [P2]])

    t = "visit_records"
    await row_of(t, patient_id=p1, appointment_id=a1)
    await did(t, "upd", f"UPDATE {t} SET patient_id = ?", p2)
    await did(t, "del", f"DELETE FROM {t}")
    w.check(t, [got[t, op] for op in ("ins", "upd", "del")], [[P1], sorted([P1, P2]), [P2]])

    t = "cereri"
    await row_of(t)
    await did(t, "upd", f"UPDATE {t} SET rev = rev + 1")
    await did(t, "del", f"DELETE FROM {t}")
    w.check(t, [got[t, op] for op in ("ins", "upd", "del")], [[("q", "")]] * 3)

    t, m1, m2 = "payments", "2026-12-01T08:00:00+00:00", "2026-12-02T08:00:00+00:00"
    await row_of(t, patient_id=p1, at=m1)
    await did(t, "upd", f"UPDATE {t} SET at = ?", m2)
    await did(t, "del", f"DELETE FROM {t}")
    w.check(t, [got[t, op] for op in ("ins", "upd", "del")], [[("m", m1), P1], [("m", m1), ("m", m2), P1], [("m", m2), P1]])

    t = "appt_calls"
    await row_of(t, appointment_id=a1)
    await did(t, "upd", f"UPDATE {t} SET appointment_id = ?", a2)
    await did(t, "del", f"DELETE FROM {t}")
    w.check(t, [got[t, op] for op in ("ins", "upd", "del")], [[("a", d1)], sorted([("a", d1), ("a", d2)]), [("a", d2)]])

    t = "patients"
    await did(t, "ins", "INSERT INTO patients(session_key, name, created_at) VALUES('proba:x', 'Proba X', '2026-12-01T08:00:00+00:00')")
    px = ("p", str(await w.db._fetchval("SELECT id FROM patients WHERE session_key = 'proba:x'")))
    await did(t, "upd", "UPDATE patients SET phone = '069100200' WHERE session_key = 'proba:x'")
    await did(t, "del", "DELETE FROM patients WHERE session_key = 'proba:x'")
    w.check(t, [got[t, op] for op in ("ins", "upd", "del")], [[px]] * 3)

    t, day = "appointments", d1.replace("|d2", "|d3")
    await did(t, "upd", "UPDATE appointments SET doctor_id = 'd3', patient_id = ? WHERE id = ?", p2, a1)
    w.check("визит переписан на другого врача и пациента", got[t, "upd"], sorted([("a", d1), ("a", day), P1, P2]))
    await did(t, "del", "DELETE FROM appointments WHERE id = ?", a1)
    w.check("визит удалён", got[t, "del"], sorted([("a", day), P2]))
    await row_of(t, starts_at="2026-12-05T08:00:00+00:00")
    w.check("заметка без пациента и врача", got[t, "ins"], [("a", "2026-12-05T08:00:00+00:00|")])
    w.check("проверены все таблицы и действия", sorted(got), sorted((t, op) for t in TABLES for op in ("ins", "upd", "del")))

    await w.db._execute("DELETE FROM copy_dirty")
    await w.db._execute("WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 50001) "
                        "INSERT INTO copy_dirty(k, v) SELECT 'p', i FROM n")
    w.check("пометок больше предела — одна «сверить всё»", await w.dirty(), [("*", "")])


async def _s_watch(w: World) -> None:
    """Правку замечают сами: после двух спокойных проверок, а при правках подряд — не позже десятой."""
    await w.up()
    await w.db.copy_hook()
    woke, polls = [], [0]
    real_wake, real_sign = w.loop.wake, w.copy._sign

    async def sign():
        polls[0] += 1
        if busy[0]:
            await w.db._execute("INSERT INTO copy_dirty(k, v) VALUES('p', '1')")
        return await real_sign()

    busy, w.copy.POLL, w.copy._sign, w.loop.wake = [False], 0.02, sign, lambda: woke.append(polls[0])

    async def until(n: int) -> bool:
        for _ in range(500):
            if len(woke) >= n:
                return True
            await asyncio.sleep(0.01)
        return False

    try:
        w.copy._watching(True)
        w.check("после старта разбудили", await until(1), True)
        at = polls[0]
        await asyncio.sleep(0.3)
        w.check("якорь: опрос идёт, тишина не будит", (polls[0] > at + 3, len(woke)), (True, 1))
        await w.db._execute("INSERT INTO copy_dirty(k, v) VALUES('p', '1')")
        at = polls[0]
        w.check("правка базы будит", (await until(2), woke[-1] - at <= 4), (True, True))
        w.eng.save_config(dict(w.eng.CONFIG))
        at = polls[0]
        w.check("правка профиля будит", (await until(3), woke[-1] - at <= 4), (True, True))
        busy[0], at = True, polls[0]
        w.check("правки подряд не держат отправку", (await until(4), woke[-1] - at <= 12), (True, True))
    finally:
        w.copy._watching(False)
        w.copy.POLL, w.copy._sign, w.loop.wake = 1.0, real_sign, real_wake


async def _s_keys(w: World) -> None:
    """Ключи сменились — всё едет заново; профиль сменился — едет клиника, дни те же."""
    await w.up()
    await w.appt("Proba Unu", 1)
    await w.on()
    ids = set(w.stand.lay)
    w.eng.save_config({**w.eng.CONFIG, "name": "Clinica Nouă"})
    n = len(w.stand.puts)
    await w.drain()
    w.check("новое имя клиники дошло", w.body("fise", "clinica")["nume"], "Clinica Nouă")
    w.check("дни не пересылались", [len(p["cards"]) for p in w.stand.puts[n:]], [1, 0])
    real = w.eng.apply_config

    def boom(_cfg):
        raise ValueError("proba")

    w.eng.apply_config = boom
    try:
        w.eng.save_config(dict(w.eng.CONFIG))
        w.check("якорь: применение профиля сорвалось", False, True)
    except ValueError:
        pass
    finally:
        w.eng.apply_config = real
    await w.appt("Proba Doi", 2)
    await w.drain()
    w.check("профиль не применился — копия не встала", (w.eng.CLINIC_REV % 2, w.names(2)), (0, ["Proba Doi"]))

    ids, image, file = set(w.stand.lay), (w.d / "app-copy.json").read_bytes(), w.d / "app-copy.json"
    w.keys.revoke("", "t_1", w.keys.nume_chei())
    await w.drain()
    w.check("у всех карточек новый номер, прежние стёрты", (len(set(w.stand.lay) - ids), len(ids & set(w.stand.lay)), w.names(1)), (8, 0, ["Proba Unu"]))
    w.check("`gen` назван", w.stand.puts[-1]["gen"], w.keys.gen())

    w.stand.gen += 100
    n = len(w.stand.puts)
    await w.loop.tick()
    w.check("сервер ушёл вперёд при работающей программе — видно без единой правки", (w.copy.status()["stare"], len(w.stand.puts)), ("stale_g", n))
    w.stand.gen -= 100
    await w.loop.tick()
    w.check("сошлось — слово снято", w.copy.status()["stare"], "la_zi")

    await w.down()
    file.write_bytes(image)
    n = len(w.stand.puts)
    await w.up()
    await w.loop.tick()
    w.check("файл ключей откатили — своё слово экрану, карточки не едут",
            (w.copy.status()["stare"], w.copy.status()["on"], len(w.stand.puts), len(await w.triggers())), ("stale_g", True, n, 34))
    ids = set(w.stand.lay)
    w.keys.cheile_noi()
    await w.drain()
    w.check("ключи сменили — копия пошла", (w.copy.status()["stare"], len(set(w.stand.lay) - ids), w.names(1)), ("la_zi", 8, ["Proba Unu"]))

    n = len(w.stand.states)
    w.check("перевод, когда приём уже здесь", await w.loop.take_over("Dir Popa"), "app_here")
    await w.drain()
    w.check("копию заново не начинали", len(w.stand.states), n)

    w.stand.key.update(kid="k_bbbbbbbbbbbb", dev="alt-pc")
    ids, n = set(w.stand.lay), len(w.stand.states)
    w.check("приём переведён с другого компьютера", await w.loop.take_over("Dir Popa"), "app_here")
    await w.drain()
    w.check("новому ключу копию начали заново, она не выключилась", (w.stand.states[n][0], w.stand.states[-1][0], w.keys.pornita()),
            ("prima", "la_zi", True))
    w.check("карточки уехали под новыми ключами", (len(set(w.stand.lay) - ids), w.names(1)), (8, ["Proba Unu"]))

    # часы второго компьютера спешат на сутки: корень, рождённый при переводе, отстаёт от сервера
    ahead = w.stand.gen = w.keys.gen() + 86400
    w.stand.key.update(kid="k_cccccccccccc", dev="alt-pc")
    ids, n, m = set(w.stand.lay), len(w.stand.puts), len(w.stand.states)
    w.check("приём вернули с компьютера, где часы спешат", await w.loop.take_over("Dir Popa"), "app_here")
    await w.drain()
    w.check("корень родился ещё раз — на экране «готово», а не «файл откатили»", (w.copy.status()["stare"], w.keys.intors()), ("la_zi", False))
    w.check("переслано всё и под поколением новее серверного",
            (len(set(w.stand.lay) - ids), w.names(1), w.names(2), min(p["gen"] for p in w.stand.puts[n:]) > ahead),
            (8, ["Proba Unu"], ["Proba Doi"], True))
    w.check("копию начали один раз", w.stand.states[m:].count(("prima", 0, 0)), 1)
    n = len(w.stand.puts)
    await w.appt("Proba Trei", 3)
    await w.drain()
    w.check("следующая правка едет одна: день, фиша, дописка, голова", ([len(p["cards"]) for p in w.stand.puts[n:]], w.names(3)), ([3, 1, 0], ["Proba Trei"]))


SCENES = {"off": _s_off, "flow": _s_flow, "day": _s_day, "receipt": _s_receipt, "broken": _s_broken, "switch": _s_switch,
          "marks": _s_marks, "watch": _s_watch, "keys": _s_keys, "damaged": _s_damaged, "late": _s_late, "shut": _s_shut}


def _env(base: pathlib.Path) -> dict:
    return {"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}", "DENTART_DATA_DIR": str(base),
            "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV}


def _worker(name: str, d: str, scenes: dict | None = None) -> None:
    base = pathlib.Path(d)
    if name != "enable":
        ts._clinic_weekdays(base)
    os.environ.update(_env(base))
    sys.path.insert(0, str(BOT))
    if name == "enable":
        asyncio.run(_enable())
        return
    w = World(base)

    async def go() -> None:
        try:
            await (scenes or SCENES)[name](w)
        finally:
            await w.down()
    try:
        asyncio.run(go())
    finally:
        w.stand.close()
        print("RESULT " + json.dumps(w.out, ensure_ascii=False))
        sys.stdout.flush()


async def _enable() -> None:
    """Включить копию в папке живой программы, пока та не запущена: экрана у переключателя ещё нет."""
    from app import db
    from app.core import app_copy, app_loop
    from app.core import license as lic
    await db.init([])
    await lic.startup()
    await app_loop.startup()
    app_copy.attach()
    await app_copy.startup()
    print("RESULT " + json.dumps([await app_copy.porneste("Dir Popa"), lic.current().claim.clinic_id]))
    app_copy._watching(False)
    await db.close()


def _run(name: str, d: pathlib.Path, file: str = __file__) -> tuple[list, subprocess.CompletedProcess]:
    p = subprocess.run([str(PYTHON), str(pathlib.Path(file).resolve()), "worker", name, str(d)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=300, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), "RESULT []")
    return json.loads(line[7:]), p


def _scene(name: str, scenes: dict | None = None, file: str = __file__):
    def suite(res: Result) -> None:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_copie_"))
        try:
            out, p = _run(name, d, file)
            for label, ok, detail in out:
                res.ok(label, ok, detail)
            res.ok(f"сцена дошла до конца ({len(out)})", p.returncode == 0 and bool(out), p.stderr[-2500:])
        finally:
            _rmtree_settled(d)
    suite.__doc__ = (scenes or SCENES)[name].__doc__
    return suite


suite_off, suite_flow, suite_day, suite_receipt, suite_broken = (_scene(n) for n in ("off", "flow", "day", "receipt", "broken"))
suite_switch, suite_marks, suite_watch, suite_keys, suite_damaged, suite_late, suite_shut = (
    _scene(n) for n in ("switch", "marks", "watch", "keys", "damaged", "late", "shut"))


# ---------- живая программа ----------


def _live(res: Result, tag: str, crypt: bool) -> None:
    sys.path.insert(0, str(BOT))
    stand = CopyStand()
    stand.cereri = {"visible": False, "on": False}
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_copie_live_"))
    try:
        ts._clinic_weekdays(d)
        tp._license(d, {"url": stand.url, "token": ts.TOKEN}, {})
        if crypt:
            from app.core import dbkey
            res.ok(f"{tag}: ключ базы сохранён", dbkey.store(dbkey.generate(), d), "не Windows или DPAPI отказал")
        out, p = _run("enable", d)
        res.ok(f"{tag}: копия включена", out[:1] == ["copie_pornita"], p.stderr[-1500:])
        if not out:
            return
        clinic, day = out[1], clinic_today() + timedelta(days=1)
        while day.weekday() > 4:
            day += timedelta(days=1)
        iso = day.isoformat()

        def zi() -> tuple[float, dict] | None:
            for i, c in list(stand.lay.items()):
                if (b := card_body(d, clinic, c, "zi:d2", "zi", iso)) is not None:
                    return stand.at[i], b
            return None

        with Server(dir_=d, env=dict(ts.KEY_ENV)) as s:
            c = Client(s.url).login()
            res.ok(f"{tag}: первая отправка дошла до конца", ts._wait(lambda: stand.states and stand.states[-1][0] == "la_zi"), repr(stand.states))
            t0 = time.time()
            add_appt(c, iso, "10:00", "Proba Unu", "069000111")
            got = ts._wait(zi)
            res.ok(f"{tag}: запись в журнале — карточка на сервере за 5 с", bool(got) and got[0] - t0 < 5, f"{got and got[0] - t0}")
            res.check(f"{tag}: в карточке этот визит", got and [v["p"]["n"] for v in got[1]["viz"]], ["Proba Unu"])
            aid, t0 = appt_id(c, iso, "Proba Unu"), time.time()
            c.post_json(f"/api/schedule/appointments/{aid}/status?date={iso}", {"to": "cancelled"})
            got = ts._wait(lambda: (z := zi()) and z[1]["viz"][0]["st"] == "cancelled" and z)
            res.ok(f"{tag}: отмена — за 5 с", bool(got) and got[0] - t0 < 5, f"{got and got[0] - t0}")
            log = ts._log(s)
        res.check(f"{tag}: в логе нет ни имени, ни телефона", [x for x in ("Proba Unu", "069000111", "69000111") if x in log], [])
        if crypt:
            res.ok(f"{tag}: база и правда зашифрована", not (d / "dental.db").read_bytes().startswith(b"SQLite format 3"))
    finally:
        stand.close()
        _rmtree_settled(d)


def suite_live(res: Result) -> None:
    """Живая программа: действие в журнале — карточка дня на сервере за 5 секунд."""
    _live(res, "открытая база", False)


def suite_live_crypt(res: Result) -> None:
    """То же на зашифрованной картотеке: второе соединение открывается её ключом."""
    _live(res, "зашифрованная база", True)


def _step(res: Result, crypt: bool) -> None:
    sys.path.insert(0, str(BOT))
    from app import db as appdb
    from app.core import dbkey
    step = next(k for k, v in appdb.MIGRATIONS.items() if v is appdb.COPIE_DDL)
    res.check("шаг 20 исполняется", (step, step <= appdb.SCHEMA_VERSION), (20, True))
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_copie_"))
    f, key = work / "dental.db", dbkey.generate() if crypt else None
    if crypt and not res.ok("ключ базы сохранён", dbkey.store(key, work), "не Windows или DPAPI отказал"):
        _rmtree_settled(work)
        return

    def base():
        if not crypt:
            return sqlite3.connect(str(f))
        import sqlcipher3.dbapi2 as sqlcipher
        con = sqlcipher.connect(str(f))
        con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
        return con

    def run(*sql: str) -> tuple:
        con = base()
        try:
            for q in sql:
                con.execute(q)
            con.commit()
        finally:
            con.close()
        with Server(dir_=work):
            pass
        con = base()
        try:
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE name LIKE 'copy_%'")}
            return con.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[0], sorted(names)
        finally:
            con.close()
    want = (str(appdb.SCHEMA_VERSION), ["copy_dirty", "copy_state"])
    back = "UPDATE schema_meta SET value = '19' WHERE key = 'version'"
    # триггер, который уронил бы любую правку patients: шагам он не должен достаться
    trap = "CREATE TRIGGER copy_patients_upd AFTER UPDATE ON patients BEGIN INSERT INTO copy_net(k) VALUES('p'); END"
    try:
        with Server(dir_=work):
            pass
        res.check("чистая база: таблицы есть, триггеров нет", run(), want)
        res.check("база шага 19", run("DROP TABLE copy_dirty", "DROP TABLE copy_state", back), want)
        res.check("оборван между таблицами: первая есть, второй нет", run("DROP TABLE copy_state", back), want)
        res.check("таблицы есть, версия не дописана", run(back), want)
        # фиша без ключа номера: заполнение шага 19 правит patients, и ловушка сработала бы
        res.check("триггеры сняты до шагов", run(
            "DROP TRIGGER tr_patients_tel_ins",
            "INSERT INTO patients(session_key, name, phone, created_at) VALUES('proba:x', 'Proba X', '069100200', '2026-12-01T08:00:00+00:00')",
            trap, "UPDATE schema_meta SET value = '18' WHERE key = 'version'"), want)
        res.check("триггеры сняты до шага, который правит их таблицу", run(
            trap.replace("patients", "teeth"), "UPDATE schema_meta SET value = '4' WHERE key = 'version'"), want)
        res.check("копия выключена, а триггеры в базе — сняты", run(*appdb.copy_triggers().values()), want)
        res.check("второй старт на той же базе", run(), want)
        res.ok("база того вида, что проверяли", f.read_bytes().startswith(b"SQLite format 3") is not crypt)
    finally:
        _rmtree_settled(work)


def suite_step(res: Result) -> None:
    """Шаг 20: база шага 19, оборванный шаг, база с триггерами копии; старт снимает их до шагов, повтор ничего не меняет."""
    _step(res, False)


def suite_step_crypt(res: Result) -> None:
    """Шаг 20 на зашифрованной картотеке: те же случаи, у sqlcipher3 свои исключения."""
    _step(res, True)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        _worker(sys.argv[2], sys.argv[3])
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Copia\"")
        sys.exit(2)
