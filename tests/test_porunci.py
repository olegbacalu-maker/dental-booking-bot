"""Поручения с телефонов сотрудников: каждое дело и спор, ровно один раз при обрыве, база из копии, стойка рядом, стирание."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_app_people as tpe
import test_app_phones as tph
import test_cereri as tc
import test_plink as tp
import test_sms as ts
from harness import BOT, FIXTURES, PYTHON, Result, _rmtree_settled

FIX = json.loads((FIXTURES / "porunci.json").read_text(encoding="utf-8"))
KEYS = tpe.KEYS
CODES = set(FIX["coduri"])
DAY = 86400


def _id() -> str:
    return tph._b64(secrets.token_bytes(16))


def _fp(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16] if text else ""


def _c(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()[:8]


def _la(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M")


class PorStand(tph.PhoneStand):
    """Двойник сервера с поручениями. `drop` — принять ответ, но подтверждение потерять."""

    def __init__(self):
        super().__init__()
        self.replies: dict[str, list[dict]] = {}
        self.pages: list[dict] = []
        self.wiped: list[str] = []
        self.drop, self.again_down, self.on_take = False, False, None

    def op_take(self, b: dict, dev: str):
        st, body = super().op_take(b, dev)
        if st != 200:
            return st, body
        if self.on_take:
            self.on_take(b)
        rows = sorted((r["it"].get("fel", "p"), r.get("n", 0), i) for i, r in self.rows.items() if r["st"] == "wait" and r["it"]["kind"] in b["kinds"])
        return 200, {**body, "items": [self.rows[i]["it"] for _, _, i in rows[:self.page]] if b["kid"] else [], "more": len(rows) > self.page}

    def op_answer(self, b: dict, dev: str):
        st, body = super().op_answer(b, dev)
        if st == 200:
            for a in b["items"]:
                self.replies.setdefault(a["id"], []).append(a)
        return (503, None) if self.drop else (st, body)

    def op_again(self, b: dict, dev: str):
        if self.again_down:
            return 503, None
        self.pages.append(b)
        if not b["gata"]:
            return 200, {"ok": True, "n": 0}
        have = {i for p in self.pages for i in p["am"]}
        back = [i for i, r in self.rows.items() if r["st"] != "wait" and i not in have]
        for i in back:
            self.rows[i]["st"] = "wait"
        return 200, {"ok": True, "n": len(back)}

    def op_sterge(self, b: dict, dev: str):
        self.wiped += b["am"]
        return 200, {"ok": True, "done": b["am"]}


class Hand:
    """Телефон сотрудника: печатает поручения и вскрывает ответы своим ключом."""

    def __init__(self, w: "World", tel: str, uid: str):
        from Cryptodome.PublicKey import ECC
        who = tpe.PHONES[uid]
        self.w, self.tel, self.uid, self.pk, self.nr, self.prec = w, tel, uid, KEYS[who]["pk"], 0, None
        self.sk = ECC.construct(curve="p256", d=int.from_bytes(tph._raw(KEYS[who]["d"]), "big"))

    def raw(self, body: dict, id: str = "", *, sk=None, ago: float = 0, **over) -> str:
        """Посылка с готовым содержимым; `ago` — сколько секунд назад нажато."""
        w, id = self.w, id or _id()
        info, aad = w.ak.bind("porunca", w.clinic, w.stand.key["kid"], id, self.tel, 1)
        plain = json.dumps(body, separators=(",", ":")).encode()
        c = w.ak._cipher("porunca", w.ak._public(w.stand.key["pk"]), sk or self.sk, info)
        ct = c.seal(plain + b" " * (-len(plain) % 512), aad)
        w.n += 1
        w.stand.rows[id] = {"st": "wait", "n": w.n, "it": {
            "id": id, "kind": "porunca", "tel": self.tel, "kid": w.stand.key["kid"], "fel": "v" if body.get("op") == "vazut" else "p",
            "varsta": int(ago), "s": 1, "enc": w.ak.b64(c.enc), "ct": w.ak.b64(ct), "at": tc._z(tc._now()), "oprit": False, **over}}
        return id

    def send(self, op: str, ob: dict | None = None, nou: dict | None = None, era: dict | None = None, *, id: str = "", ago: float = 0,
             prec=True, over: dict | None = None, **more) -> str:
        id = id or _id()
        self.nr += 1
        body = {"v": 1, "op": op, "nr": self.nr, "ora": int((time.time() - ago) * 1000)}
        if prec and self.prec:
            body["prec"] = self.prec
        body.update({k: v for k, v in (("ob", ob), ("era", era), ("nou", nou)) if v is not None})
        self.raw({**body, **more}, id, ago=ago, **(over or {}))
        self.prec = id
        return id

    def read(self, id: str) -> tuple[str, dict]:
        """(открытое слово, содержимое) последнего ответа."""
        w, a = self.w, self.w.stand.replies[id][-1]
        if "ct" not in a:
            return a["st"], {}
        info, aad = w.ak.bind("rasp", w.clinic, w.stand.key["kid"], id, self.tel)
        plain = w.ak._cipher("rasp", self.sk, w.ak._public(w.stand.key["pk"]), info, tph._raw(a["enc"])).unseal(tph._raw(a["ct"]), aad)
        return a["st"], json.loads(plain)

    def cod(self, id: str) -> str:
        return self.read(id)[1].get("cod", self.read(id)[0]) if id in self.w.stand.replies else "-"


class World(tpe.World):
    n = 0

    def __init__(self, d: pathlib.Path):
        super().__init__(d)
        self.stand.close()
        self.stand = PorStand()
        tp._license(d, {"url": self.stand.url, "token": ts.TOKEN}, {})

    async def up(self) -> None:
        await super().up()
        from app.core import notices, waitlist
        from app.modules.schedule import routes, tel_orders
        self.t, self.routes, self.notices, self.waitlist = tel_orders, routes, notices, waitlist
        tel_orders.attach()
        await tel_orders.startup()

    async def crew(self) -> tuple[Hand, Hand, Hand]:
        """Директор, регистратура и врач d2 с телефонами."""
        await self.staffed()
        self.stand.rez["max"] = 50
        self.auth.save_user("u3", name="Med Doi", role="medic", doctor_id="d2")
        out = []
        for uid, who in tpe.PHONES.items():
            out.append(Hand(self, await self.linked(uid, pk=KEYS[who]["pk"]), uid))
        self.k.creeaza(self.stand.key["kid"])
        await self.ticks()
        return tuple(out)

    def at(self, days: int, h: int, m: int = 0) -> datetime:
        d = datetime.now(self.eng.TZ).date() + timedelta(days=days)
        return datetime(d.year, d.month, d.day, h, m, tzinfo=self.eng.TZ)

    def soon(self, minutes: int) -> datetime:
        """Час сегодняшнего дня рядом с «сейчас», по сетке."""
        t = datetime.now(self.eng.TZ).replace(second=0, microsecond=0) + timedelta(minutes=minutes)
        return t - timedelta(minutes=t.minute % 5)

    async def raw_at(self, table: str, id: int) -> str:
        return await self.db._fetchval(f"SELECT CAST(created_at AS TEXT) FROM {table} WHERE id = ?", id)

    async def visit(self, name: str, tel: str, at: datetime, doc: str = "d2", minutes: int = 30, st: str = "") -> dict:
        """Визит стойки: {viz: {id, c}} для поручения."""
        aid = await self.db.admin_add(name, tel, "Consultație", self.eng.DOCTORS[doc], at, doctor_id=doc, service_id="consult",
                                      duration_min=minutes, rooms=self.eng.room_plan(doc))
        if not isinstance(aid, int):
            raise AssertionError(f"якорь: визит не встал: {aid}")
        if st:
            await self.db._execute("UPDATE appointments SET status = ? WHERE id = ?", st, aid)
        return await self.viz(aid)

    async def viz(self, aid: int) -> dict:
        return {"viz": {"id": aid, "c": _c(await self.raw_at("appointments", aid))}}

    async def pac(self, name: str, tel: str = "") -> dict:
        pid = await self.db.create_patient(self.db.manual_key(tel or name), name, tel)
        return {"pac": {"id": pid, "c": _c(await self.raw_at("patients", pid))}}

    async def row(self, aid: int) -> dict:
        return (await self.db._fetch("SELECT * FROM appointments WHERE id = ?", aid))[0]

    async def orders(self, id: str = "") -> list[dict]:
        return await self.db._fetch("SELECT * FROM phone_orders" + (" WHERE id = ?" if id else " ORDER BY n"), *([id] if id else []))

    async def do(self, h: Hand, *a, **kw) -> tuple[str, dict]:
        """Поручение и один проход: (код, ответ)."""
        id = h.send(*a, **kw)
        await self.loop.tick()
        return (h.cod(id), h.read(id)[1]) if id in self.stand.replies else ("-", {})

    async def count(self, table: str, where: str = "1") -> int:
        return await self.db._fetchval(f"SELECT COUNT(*) FROM {table} WHERE {where}")

    def expire(self, days: int) -> None:
        """Файл лицензии: `days` < 0 — срок и льгота вышли."""
        now, z = tc._now(), lambda t: t.strftime(tp.lr.TS)
        self.seq = getattr(self, "seq", 5) + 1
        until = now + timedelta(days=days)
        claim = dict(tp.lr.gen.CLAIMS["valid"], seq=self.seq, issued_at=z(now - timedelta(days=90 if days < 0 else 0)), valid_until=z(until),
                     grace_until=z(until + timedelta(days=5)), renew={"url": self.stand.url, "token": ts.TOKEN}, features={})
        payload = tp.lr.gen.claim_bytes(claim)
        (self.d / "license.json").write_text(tp.lr.gen.envelope(payload, tp.lr.gen.sign(payload, tp.lr.gen.load_key())), encoding="utf-8")

    @contextmanager
    def fails(self, where, name: str, exc=RuntimeError, times: int = 10 ** 6):
        """Дверь `where.name` падает `times` раз."""
        real, left = getattr(where, name), [times]

        def boom(*a, **kw):
            if left[0] > 0:
                left[0] -= 1
                raise exc("Pac Taina 069")
            return real(*a, **kw)
        setattr(where, name, boom)
        try:
            yield
        finally:
            setattr(where, name, real)


def _nou(t: datetime, med: str = "d2", dur: int = 30, **kw) -> dict:
    return {"la": _la(t), "med": med, "serv": "consult", "dur": dur, **kw}


def _era(t: datetime, med: str = "d2") -> dict:
    return {"la": _la(t), "med": med}


# ---------- сцены ----------


async def _s_deeds(w: World) -> None:
    """Каждое дело: журнал, строка поручения, ответ, летопись, подпись."""
    dir_, rec, med = await w.crew()
    w.check("вид поручений объявлен серверу", "porunca" in w.stand.key["kinds"], True)
    t = w.at(3, 10)
    ob = await w.pac("Proba Unu", "069000001")
    pid = ob["pac"]["id"]
    cod, r = await w.do(rec, "programeaza", ob, _nou(t, nota="durere 36"))
    aid = r["viz"]["id"]
    v = await w.row(aid)
    w.check("запись: код, поля ответа", (cod, sorted(r)), ("ok", ["cod", "id", "n", "v", "viz"]))
    w.check("запись: визит", (v["patient_id"], v["doctor_id"], v["starts_at"].astimezone(w.eng.TZ), v["duration_min"], v["comment"], v["status"]),
            (pid, "d2", t, 30, "durere 36", "confirmed"))
    w.check("c в ответе — как в карточке", r["viz"]["c"], _c(await w.raw_at("appointments", aid)))
    o = (await w.orders())[0]
    w.check("строка поручения", (o["op"], o["cod"], o["st"], o["viz"], o["patient_id"], o["sent"], o["tel"], bool(o["om"]), o["nr"]),
            ("programeaza", "ok", "intrat", aid, pid, 1, rec.tel, True, 1))
    who = {a["actor"] for a in await w.db._fetch("SELECT actor FROM activity WHERE patient_id = ? AND kind LIKE 'appt%'", pid)}
    w.check("летопись подписана человеком и телефоном", who, {"Ana · telefon"})
    w.check("после поручения подписи запроса нет", w.auth.request_user(), None)
    cod, r = await w.do(rec, "programeaza", {"nou_pac": {"nume": "Proba Doi", "tel": "069000002", "dn": "1990-05-02"}}, _nou(w.at(3, 11)))
    p2 = await w.row(r["viz"]["id"])
    w.check("новый пациент заведён", (cod, (await w.db.get_patient(p2["patient_id"]))["name"]), ("ok", "Proba Doi"))
    cod, r = await w.do(rec, "programeaza", {"nou_pac": {"nume": "Alt Nume", "tel": "+37369000002"}}, _nou(w.at(4, 11)))
    w.check("номер уже у другого: та же фиша и отметка", (cod, r.get("alt_nume"), (await w.row(r["viz"]["id"]))["patient_id"]), ("ok", True, p2["patient_id"]))
    cod, r = await w.do(rec, "programeaza", {"nou_pac": {"nume": "Fara Telefon"}}, _nou(w.at(4, 12)))
    w.check("новый без телефона", cod, "ok")

    here = await w.viz(aid)
    cod, r = await w.do(rec, "muta", here, {"la": _la(w.at(5, 9)), "med": "d3"}, _era(t))
    v = await w.row(aid)
    w.check("перенос к другому врачу", (cod, v["doctor_id"], v["starts_at"].astimezone(w.eng.TZ)), ("ok", "d3", w.at(5, 9)))
    cod, _ = await w.do(rec, "muta", here, {"la": _la(w.at(5, 9)), "med": "d3"}, _era(t))
    w.check("уже там — ok, хотя «было» устарело", cod, "ok")
    cod, _ = await w.do(rec, "nota", here, {"nota": "aduce radiografia"}, {"nota": _fp("durere 36")})
    w.check("заметка", (cod, (await w.row(aid))["comment"]), ("ok", "aduce radiografia"))
    cod, r = await w.do(rec, "nota", here, {"nota": "alta"}, {"nota": _fp("durere 36")})
    w.check("заметку правили на стойке", (cod, r["acum"], (await w.row(aid))["comment"]), ("schimbat", {"nota": "aduce radiografia"}, "aduce radiografia"))
    cod, _ = await w.do(rec, "nota", here, {"nota": "aduce radiografia"}, {"nota": ""})
    w.check("та же заметка — ok", cod, "ok")
    cod, _ = await w.do(rec, "nota", here, {"nota": ""}, {"nota": _fp("aduce radiografia")})
    w.check("заметка стёрта", (cod, (await w.row(aid))["comment"]), ("ok", ""))
    cod, _ = await w.do(rec, "suna", here, {"suna": "ok"}, {"la": _la(w.at(5, 9))})
    call = (await w.db.appt_calls([aid]))[aid]
    w.check("звонок и строка летописи", (cod, call["result"], await w.count("activity", f"patient_id = {pid} AND kind = 'call' AND text LIKE '%confirmat'")), ("ok", "ok", 1))
    cod, _ = await w.do(rec, "suna", here, {"suna": "noanswer"}, {"la": _la(w.at(5, 9))}, ago=3600)
    w.check("отметка на компьютере новее нажатия", cod, "mai_nou")
    cod, _ = await w.do(rec, "suna", here, {"suna": ""}, {"la": _la(w.at(5, 9))})
    w.check("отметка снята", (cod, await w.db.appt_calls([aid])), ("ok", {}))
    cod, _ = await w.do(rec, "anuleaza", here, {"cine": "pacient"}, _era(w.at(5, 9), "d3"))
    v = await w.row(aid)
    w.check("отмена пациентом", (cod, v["status"], v["cancel_by"], v["cancelled_at"] is not None), ("ok", "cancelled", "pacient", True))
    w.check("отмена отменённого — ok", (await w.do(rec, "anuleaza", here, {"cine": "clinica"}, _era(t)))[0], "ok")

    now = w.soon(30)
    if now.date() == datetime.now(w.eng.TZ).date():
        ob = await w.visit("Proba Trei", "069000003", now)
        aid = ob["viz"]["id"]
        for st, col in (("waiting", "waiting_at"), ("arrived", "arrived_at"), ("done", "done_at")):
            cod, _ = await w.do(med, "stare", ob, {"st": st}, ago=120)
            v = await w.row(aid)
            age = (datetime.now(timezone.utc) - v[col]).total_seconds() if v[col] else -1
            w.check(f"статус {st}: дело и время нажатия", (cod, v["status"], 100 < age < 180), ("ok", st, True))
        w.check("статус раньше нынешнего — ok, визит не тронут",
                ((await w.do(med, "stare", ob, {"st": "waiting"}))[0], (await w.row(aid))["status"]), ("ok", "done"))
    pac = [{**ob2["pac"], "ora": int((time.time() - 300) * 1000)} for ob2 in [await w.pac("Proba Patru", "069000004")]]
    await w.db._execute("UPDATE app_phones SET linked_at = ? WHERE id = ?", w.db._iso(datetime.now(timezone.utc) - timedelta(days=30)), rec.tel)
    more = [{**pac[0], "ora": int((time.time() + s) * 1000)} for s in (-20 * DAY, -40 * DAY, 3600)]
    id = rec.raw({"v": 1, "op": "vazut", "ob": {"pac": pac + more + [{"id": 99999, "c": "00000000", "ora": 5}]}},
                 at=tc._z(tc._now() - timedelta(days=15)))
    await w.loop.tick()
    seen = await w.db._fetch("SELECT at, actor FROM activity WHERE kind = 'view' AND patient_id = ? ORDER BY id", pac[0]["id"])
    ages = [round((datetime.now(timezone.utc) - x["at"]).total_seconds() / 60) for x in seen]
    w.check("просмотр — в журнал доступа временем просмотра, и через двадцать дней; до подключения и из будущего — часом приёма",
            (rec.cod(id), {x["actor"] for x in seen}, ages), ("ok", {"Ana · telefon"}, [5, 20 * DAY // 60, 0, 0]))
    w.check("телефон отмечен работавшим", (await w.db.app_phone_get(rec.tel))["used_at"] is not None, True)
    # режим чтения и телефон без права: пишется просмотр и ничего больше
    note = await w.visit("Proba Cinci", "069000005", w.at(6, 9))

    async def only_view(h: Hand, **over) -> tuple:
        was = await w.db._fetchval("SELECT MAX(id) FROM activity")
        both = {**note, "pac": [{**pac[0], "ora": int((time.time() - 60) * 1000)}]}
        v = h.raw({"v": 1, "op": "vazut", "ora": int(time.time() * 1000), "ob": both, "nou": {"nota": "strain", "st": "cancelled"}}, **over)
        x = h.send("nota", note, {"nota": "strain"}, {"nota": ""}, prec=False, over=over)
        await w.loop.tick()
        r, new = await w.row(note["viz"]["id"]), await w.db._fetch("SELECT kind, actor, text FROM activity WHERE id > ? ORDER BY id", was)
        return h.cod(v), h.cod(x), [(a["kind"], a["actor"], a["text"]) for a in new], r["comment"] or "", r["status"]
    ana, doi = (("view", f"{x} · telefon", "Fișa deschisă") for x in ("Ana", "Med Doi"))
    w.expire(-20)
    await w.lic.refresh()
    w.check("режим чтения: просмотр пишется, как на компьютере, заметка — нет", await only_view(rec), ("ok", "readonly", [ana], "", "confirmed"))
    w.expire(30)
    await w.lic.refresh()
    w.check("сервер сказал «отключён»: только просмотр", await only_view(rec, oprit=True), ("ok", "fara_drept", [ana], "", "confirmed"))
    w.auth.save_user("u3", name="Med Doi", role="medic", doctor_id="")
    w.check("право снято, учётка есть: только просмотр и строка о самом отключении", await only_view(med),
            ("ok", "fara_drept", [("access", "recepție", "Telefon oprit: Samsung A54 — Med Doi"), doi], "", "confirmed"))
    await w.db._execute("UPDATE app_phones SET off_at = ? WHERE id = ?", w.db._iso(datetime.now(timezone.utc) - timedelta(hours=1)), med.tel)
    w.check("смотрели после отключения: только просмотр", await only_view(med), ("ok", "fara_drept", [doi], "", "confirmed"))
    w.auth.delete_user("u3")
    w.check("уволенный: просмотр подписан именем из строки телефона", await only_view(med), ("ok", "fara_drept", [doi], "", "confirmed"))
    w.check("в логе нет ни имени, ни номера", [x for x in w.log.said if "Proba" in x or "069000" in x or "37369" in x], [])


async def _s_refuse(w: World) -> None:
    """Отказы и споры: код, что сейчас, три часа взамен, ничего не тронуто; ждёт ли человека."""
    dir_, rec, med = await w.crew()
    t = w.at(3, 10)
    ob = await w.visit("Pac Unu", "069100001", t)
    aid = ob["viz"]["id"]
    seen: set[str] = set()
    before = await w.row(aid)

    async def no(label: str, want: str, *a, by: Hand = rec, st: str | None = None, same: bool = True, **kw) -> dict:
        id = by.send(*a, **kw)
        await w.loop.tick()
        cod, r = by.cod(id), by.read(id)[1] if id in w.stand.replies else {}
        rows = await w.orders(id)
        got_st = rows[0]["st"] if rows else "-"
        w.check(label, (cod, got_st if st else st), (want, st))
        if same:
            w.check(f"{label}: визит цел", await w.row(aid), before)
        seen.add(cod)
        return r

    p = await w.pac("Pac Doi", "069100002")
    n = await w.count("appointments")
    r = await no("час занят", "ocupat", "programeaza", p, _nou(t), st="nerezolvat")
    w.check("три часа взамен, тот же врач", (len(r["ore"]), {x["med"] for x in r["ore"]}, r["ore"][0]["la"][:10]), (3, {"d2"}, _la(t)[:10]))
    await no("час прошёл", "trecut", "programeaza", p, _nou(w.at(-1, 10)), st="nerezolvat")
    await no("клиника закрыта", "inchis_ora", "programeaza", p, _nou(w.at(3, 5)))
    await no("врача нет", "fara_medic", "programeaza", p, _nou(t, med="d99"))
    await no("врач в архиве", "fara_medic", "programeaza", p, _nou(t, med="d1"))
    await no("длительность", "durata", "programeaza", p, _nou(w.at(3, 15), dur=7))
    await no("услуги нет", "serviciu", "programeaza", p, {**_nou(w.at(3, 15)), "serv": "nu_exista"})
    await no("пациент под тем же номером другой", "disparut", "programeaza", {"pac": {"id": p["pac"]["id"], "c": "deadbeef"}}, _nou(w.at(3, 15)))
    w.check("ни одного визита не прибавилось", await w.count("appointments"), n)
    fresh = await w.count("patients")
    await no("новый пациент на занятый час", "ocupat", "programeaza", {"nou_pac": {"nume": "Pac Fantoma", "tel": "069199999"}}, _nou(t))
    w.check("отказ фиши не оставил", await w.count("patients"), fresh)

    real = w.routes._set_comment

    async def half(aid: int, text: str, was: str) -> str:
        await real(aid, "pe jumătate", was)
        return "comment_stale"
    w.routes._set_comment = half
    try:
        await no("дверь записала и отказала: записанного нет", "schimbat", "nota", ob, {"nota": "nou"}, {"nota": ""}, st="inchis")
    finally:
        w.routes._set_comment = real

    r = await no("визит уже перенесли", "schimbat", "muta", ob, {"la": _la(w.at(4, 9)), "med": "d2"}, _era(w.at(3, 9)), st="nerezolvat")
    w.check("где он сейчас", r["acum"], {"la": _la(t), "med": "d2"})
    await no("отмена не того часа", "schimbat", "anuleaza", ob, {"cine": "clinica"}, _era(t, "d3"), st="nerezolvat")
    await no("перенос в прошлое", "trecut", "muta", ob, {"la": _la(w.at(-1, 9)), "med": "d2"}, _era(t))
    await no("«a venit» завтрашнему", "nu_azi", "stare", ob, {"st": "waiting"}, st="nerezolvat")
    await no("«finalizat» завтрашнему", "nu_azi", "stare", ob, {"st": "done"}, st="inchis")
    await no("визита под этим знаком нет", "disparut", "muta", {"viz": {"id": aid, "c": "00000000"}}, {"la": _la(w.at(4, 9)), "med": "d2"}, _era(t))
    await no("звонок о прежнем часе", "schimbat", "suna", ob, {"suna": "ok"}, {"la": _la(w.at(3, 9))}, st="inchis")
    busy = await w.visit("Pac Trei", "069100003", w.at(3, 12))
    r = await no("перенос на занятый", "ocupat", "muta", ob, {"la": _la(w.at(3, 12)), "med": "d2"}, _era(t))
    w.check("и часы взамен", len(r["ore"]), 3)
    for st, cod in (("cancelled", "anulat"), ("waiting", "a_venit"), ("arrived", "a_venit"), ("done", "inchis_viz"), ("noshow", "inchis_viz")):
        await w.db._execute("UPDATE appointments SET status = ? WHERE id = ?", st, busy["viz"]["id"])
        r = await no(f"перенос, когда визит {st}", cod, "muta", busy, {"la": _la(w.at(4, 9)), "med": "d2"}, _era(w.at(3, 12)))
        w.check(f"и состояние {st} названо", r["acum"], {"st": st})
        await no(f"звонок, когда визит {st}", cod if st not in ("waiting", "arrived") else "ok", "suna", busy, {"suna": "ok"}, {"la": _la(w.at(3, 12))})
    past = await w.visit("Pac Patru", "069100004", w.at(-1, 10))
    await no("отмена после часа визита", "trecut", "anuleaza", past, {"cine": "pacient"}, _era(w.at(-1, 10)), st="nerezolvat")
    w.check("отмена, нажатая до часа визита, принимается",
            (await w.do(rec, "anuleaza", past, {"cine": "pacient"}, _era(w.at(-1, 10)), ago=3 * DAY))[0], "ok")
    await no("«a venit» вчерашнему", "nu_azi", "stare", await w.visit("Pac Cinci", "069100005", w.at(-1, 12)), {"st": "waiting"})

    # врач
    alien = await w.visit("Pac Sase", "069100006", w.at(3, 10), "d3")
    r = await no("врач: чужой визит", "fara_drept", "muta", alien, {"la": _la(w.at(4, 9)), "med": "d2"}, _era(t, "d3"), by=med)
    w.check("без подробностей", sorted(r), ["cod", "id", "n", "v"])
    await no("врач: запись к другому", "fara_drept", "programeaza", p, _nou(w.at(3, 15), med="d3"), by=med)
    await no("врач: перенос к другому", "fara_drept", "muta", ob, {"la": _la(w.at(4, 9)), "med": "d3"}, _era(t), by=med)
    w.check("врач к себе — можно", (await w.do(med, "programeaza", p, _nou(w.at(3, 15))))[0], "ok")
    await no("врач: заявка", "fara_drept", "cerere", {"cer": {"id": _id(), "rev": 0}}, {"cer": "sunat"}, by=med)

    # кривое
    good = {"v": 1, "op": "stare", "ora": int(time.time() * 1000), "ob": ob, "nou": {"st": "waiting"}}
    for label, change in {"версия новее": {"v": 2}, "версия true": {"v": True}, "дело незнакомое": {"op": "sterge_tot"}, "дело — список": {"op": ["stare"]},
                          "час строкой": {"ora": "azi"}, "предмет — список": {"ob": [1]}, "номер визита строкой": {"ob": {"viz": {"id": "1", "c": "0" * 8}}},
                          "состояние чужое": {"nou": {"st": "cancelled"}}, "предмета нет": {"ob": None}, "номер огромный": {"ob": {"viz": {"id": 2 ** 70, "c": "0" * 8}}},
                          "визит без номера": {"ob": {"viz": {"c": "0" * 8}}}, "счётчик огромный": {"nr": 2 ** 70, "op": "nou"},
                          "взамен — не номер": {"in_loc": "x' OR 1", "op": "nou"}}.items():
        id = rec.raw({**good, **change})
        await w.loop.tick()
        w.check(f"кривое: {label}", rec.cod(id), "old_program")
    seen.add("old_program")
    for label, body in {"час не час": {"nou": {**_nou(t), "la": "2026-02-31T10:00"}}, "sms строкой": {"nou": {**_nou(t), "sms": "da"}},
                        "и пациент, и новый": {"ob": {**p, "nou_pac": {"nume": "X"}}}, "имени нет": {"ob": {"nou_pac": {}}},
                        "заявка без номера": {"ob": {**p, "cer": {"rev": 1}}}}.items():
        id = rec.raw({**good, "op": "programeaza", "ob": p, "nou": _nou(w.at(6, 9)), **body})
        await w.loop.tick()
        w.check(f"кривая запись: {label}", rec.cod(id), "old_program")

    # сроки и телефон
    await no("старше 14 дней по часам телефона", "expirat", "muta", ob, {"la": _la(w.at(4, 9)), "med": "d2"}, _era(t), ago=15 * DAY, over={"varsta": 0})
    await no("старше 14 дней по серверу", "expirat", "muta", ob, {"la": _la(w.at(4, 9)), "med": "d2"}, _era(t),
             over={"at": tc._z(tc._now() - timedelta(days=15))})
    await no("сервер сказал: отключён", "fara_drept", "muta", ob, {"la": _la(w.at(4, 9)), "med": "d2"}, _era(t), over={"oprit": True}, st="nerezolvat")
    real, w.auth.phone_people = w.auth.phone_people, lambda: None
    id = rec.send("muta", ob, {"la": _la(w.at(4, 9)), "med": "d2"}, _era(t))
    id2 = rec.send("nota", ob, {"nota": "x"}, {"nota": ""})
    await w.loop.tick()
    w.check("учётки не читаются — ответа нет и строки нет", (rec.cod(id), await w.orders(id), await w.orders(id2)), ("-", [], []))
    w.auth.phone_people = real
    await w.loop.tick()
    w.check("прочитались — исполнено по порядку", (rec.cod(id), rec.cod(id2)), ("ok", "ok"))

    w.expire(-20)
    await w.lic.refresh()
    before_n = await w.count("phone_orders")
    a = rec.send("nota", ob, {"nota": "y"}, {"nota": _fp("x")})
    w.stand.rows[id]["st"] = "wait"
    await w.loop.tick()
    w.check("только чтение: отказ, а исполненное раньше — прежний ответ", (rec.cod(a), rec.cod(id), await w.count("phone_orders") - before_n), ("readonly", "ok", 1))
    seen.add("readonly")
    w.expire(30)
    await w.lic.refresh()
    w.check("после продления следующее не ждёт отказанного", (await w.do(rec, "nota", ob, {"nota": "x"}, {"nota": _fp("x")}))[0], "ok")

    # не вскрылось
    bad = rec.raw({"v": 1}, sk=dir_.sk)
    strange, half = rec.raw({"v": 1}, tel="t_strain"), rec.raw({"v": 1, "op": "nota", "nou": {"nota": "\ud800"}})
    await w.loop.tick()
    w.check("чужая подпись, незнакомый телефон, половина символа: necitit и строка человеку",
            [(rec.read(i)[0], (await w.orders(i))[0]["st"], (await w.orders(i))[0]["cod"]) for i in (bad, strange, half)], [("necitit", "nerezolvat", "eroare")] * 3)

    # сбой
    with w.fails(w.routes, "_set_comment"):
        id, page, w.stand.page = rec.send("nota", ob, {"nota": "z"}, {"nota": _fp("x")}), w.stand.page, 2
        more = [dir_.raw({"v": 1, "op": "vazut", "ob": {"pac": []}}) for _ in range(8)]
        await w.loop.tick()
        w.check("проход из пяти заборов — одна попытка", ({dir_.cod(i) for i in more[:4]}, w.t._fails), ({"ok"}, {id: 1}))
        w.stand.page = page
        nxt = rec.send("stare", ob, {"st": "waiting"})
        for _ in range(3):
            await w.loop.tick()
        w.check("четыре сбоя: ждёт, и следующее того же телефона тоже", (rec.cod(id), rec.cod(nxt)), ("-", "-"))
        await w.loop.tick()
    w.check("пятый — eroare человеку", (rec.cod(id), (await w.orders(id))[0]["st"]), ("eroare", "nerezolvat"))
    seen.add("eroare")
    w.check("в логе нет текста исключения", [x for x in w.log.said if "Taina" in x], [])
    w.check("коды вне образца не встретились", seen - CODES, set())


async def _s_chain(w: World) -> None:
    """Цепочка: `por`, `prec`, `in_loc`, `gata`, `renunta` — и кто кого ждёт."""
    dir_, rec, med = await w.crew()
    t, p = w.at(3, 10), await w.pac("Pac Lant", "069200001")
    a = rec.send("programeaza", p, _nou(t))
    b = rec.send("muta", {"por": a}, {"la": _la(w.at(3, 14)), "med": "d2"}, _era(t))
    await w.loop.tick()
    w.check("перенос визита, поставленного поручением до него", (rec.cod(a), rec.cod(b)), ("ok", "ok"))
    a = rec.send("programeaza", p, _nou(w.at(3, 14)))
    b = rec.send("anuleaza", {"por": a}, {"cine": "clinica"}, _era(w.at(3, 14)))
    await w.loop.tick()
    w.check("запись не вошла — и отменять нечего", (rec.cod(a), rec.cod(b)), ("ocupat", "depinde"))
    hold = await w.visit("Pac Ocupa", "069200009", w.at(4, 9))
    a1 = rec.send("programeaza", p, _nou(w.at(4, 9)))
    await w.loop.tick()
    b1 = rec.send("programeaza", p, _nou(w.at(4, 15)), in_loc=a1)
    await w.loop.tick()
    w.check("другой час взамен закрывает прежнее", (rec.cod(b1), (await w.orders(a1))[0]["st"], (await w.orders(a1))[0]["inchis_de"]), ("ok", "inchis", "Ana · telefon"))
    n = await w.count("appointments")
    b2 = rec.send("programeaza", p, _nou(w.at(4, 16)), in_loc=a1)
    b3 = rec.send("programeaza", p, _nou(w.at(4, 17)), in_loc=b1)
    await w.loop.tick()
    w.check("взамен уже решённого и взамен вошедшего не исполняется", (rec.cod(b2), rec.cod(b3), await w.count("appointments") - n), ("cerere_alta", "deja", 0))
    w.check("и стойка о них не спрашивает", {(await w.orders(x))[0]["st"] for x in (b2, b3)}, {"inchis"})
    b4 = rec.send("programeaza", p, _nou(w.at(4, 16)), in_loc=_id())
    n1 = rec.send("nota", hold, {"nota": "x"}, {"nota": _fp("alta")})
    n2 = rec.send("nota", hold, {"nota": ""}, {"nota": ""}, in_loc=n1)
    await w.loop.tick()
    w.check("прежнего в базе нет — исполняется", rec.cod(b4), "ok")
    w.check("заметка, о которой стойку не спрашивали, посылается снова", (rec.cod(n1), rec.cod(n2)), ("schimbat", "ok"))
    g = dir_.send("gata", {"por": a1}, {"gata": "ramane"})
    await w.loop.tick()
    w.check("второй закрывший узнаёт, что закрыто с телефона", dir_.read(g)[1].get("de"), "telefon")
    a2 = rec.send("programeaza", p, _nou(w.at(4, 9)))
    await w.loop.tick()
    w.check("на стойке закрыли", await w.db.porunca_inchide(a2, "Dir"), True)
    g = dir_.send("gata", {"por": a2}, {"gata": "ramane"})
    a3 = rec.send("programeaza", p, _nou(w.at(4, 9)))
    await w.loop.tick()
    g2, gm = dir_.send("gata", {"por": a3}, {"gata": "ramane"}), None
    gm = med.send("gata", {"por": a3}, {"gata": "ramane"})
    await w.loop.tick()
    w.check("закрыто на компьютере; своё — ok", (dir_.read(g)[1]["cod"], dir_.read(g)[1].get("de"), dir_.cod(g2)), ("inchis", None, "ok"))
    w.check("врачу чужое невошедшее закрыть нельзя", med.cod(gm), "fara_drept")

    # prec
    lost = _id()
    rec.prec = lost
    a = rec.send("nota", hold, {"nota": "dupa"}, {"nota": ""})
    other = dir_.send("suna", hold, {"suna": "ok"}, {"la": _la(w.at(4, 9))})
    r = rec.raw({"v": 1, "op": "renunta", "nr": 99, "prec": _id(), "ora": int(time.time() * 1000), "ob": {"por": lost}})
    v = rec.raw({"v": 1, "op": "vazut", "ob": {"pac": []}})
    bad = rec.raw({"v": 1, "op": "vazut", "ob": {"pac": 1}})
    odd = rec.raw({"v": 2, "op": "renunta", "ora": int(time.time() * 1000), "ob": {"por": lost}})
    await w.loop.tick()
    w.check("негодный просмотр никого не будит, негодное поручение будит", (rec.read(bad)[0], rec.cod(bad), rec.read(odd)[0]), ("inchis", "old_program", "nu_a_intrat"))
    w.check("прошлого нет: ждёт только это; чужой телефон, отказ и просмотр идут", (rec.cod(a), dir_.cod(other), rec.cod(r), rec.cod(v)), ("-", "ok", "ok", "ok"))
    await w.loop.tick()
    w.check("прошлое отозвано — очередь пошла", rec.cod(a), "ok")
    rec.send("programeaza", p, _nou(w.at(5, 15)), id=lost)
    n = await w.count("appointments")
    await w.loop.tick()
    w.check("отозванное, дошедшее позже, не исполняется", (rec.read(lost), await w.count("appointments") - n)[1], 0)
    w.check("и отвечено «закрыто»", (rec.read(lost)[0], rec.cod(lost)), ("inchis", "inchis"))
    rec.prec = _id()
    a = rec.send("nota", hold, {"nota": "tarziu"}, {"nota": _fp("dupa")})
    await w.loop.tick()
    w.check("прошлого нет — ждём", rec.cod(a), "-")
    w.t._waits = {k: x - 599 for k, x in w.t._waits.items()}
    await w.loop.tick()
    w.check("девять минут — всё ещё ждём", rec.cod(a), "-")
    w.t._waits = {k: x - 60 for k, x in w.t._waits.items()}
    await w.loop.tick()
    w.check("десять — исполнено, в логе счёт", (rec.cod(a), sum("without the previous" in x for x in w.log.said)), ("ok", 1))
    done = rec.send("programeaza", p, _nou(w.at(6, 9)))
    await w.loop.tick()
    r = rec.send("renunta", {"por": done})
    await w.loop.tick()
    w.check("отзыв исполненного", (rec.cod(r), "viz" in rec.read(r)[1]), ("deja", True))
    r = dir_.send("renunta", {"por": done})
    await w.loop.tick()
    w.check("отозвать чужое нельзя", dir_.cod(r), "fara_drept")


async def _s_time(w: World) -> None:
    """Время нажатия: два часа сверяются, расхождение — минутой прихода и строкой летописи."""
    _, rec, _ = await w.crew()
    now = w.soon(30)
    if now.date() != datetime.now(w.eng.TZ).date():
        now = w.soon(-30)

    async def one(i: int, **kw) -> tuple[float, list[str]]:
        ob = await w.visit(f"Pac Ceas{i}", f"06930000{i}", now + timedelta(minutes=0), ("d2", "d3", "d4")[i % 3], 5)
        await w.do(rec, "stare", ob, {"st": "waiting"}, **kw)
        v = await w.row(ob["viz"]["id"])
        said = [x["text"] for x in await w.db._fetch("SELECT text FROM activity WHERE patient_id = ? AND kind = 'telefon'", v["patient_id"])]
        await w.db._execute("UPDATE appointments SET status = 'cancelled' WHERE id = ?", ob["viz"]["id"])
        return (datetime.now(timezone.utc) - v["waiting_at"]).total_seconds(), said
    age, said = await one(0, ago=240)
    w.check("четыре минуты назад: время нажатия, летопись молчит", (230 < age < 260, said), (True, []))
    age, said = await one(1, ago=0, over={"varsta": 3000})
    w.check("часы разошлись: минута прихода и строка", (age < 20, said), (True, ["De pe telefon: ora de pe telefon nu este sigură"]))
    age, said = await one(2, ago=0, over={"varsta": -7200})
    w.check("возраст из будущего: минута прихода", (age < 20, len(said)), (True, 1))
    ob = await w.visit("Pac Dimineata", "069300009", w.at(5, 9))
    await w.do(rec, "suna", ob, {"suna": "ok"}, {"la": _la(w.at(5, 9))}, ago=1800)
    aid = ob["viz"]["id"]
    text = [x["text"] for x in await w.db._fetch("SELECT text FROM activity WHERE kind = 'telefon' AND patient_id = ?", (await w.row(aid))["patient_id"])]
    w.check("полчаса без сети: оба часа в летописи", [x.startswith("De pe telefon: apăsat ") and " · înregistrat " in x for x in text], [True])
    at = (await w.db.appt_calls([aid]))[aid]["at"]
    w.check("и отметка звонка — временем нажатия", 1790 < (datetime.now(timezone.utc) - at).total_seconds() < 1830, True)


async def _s_cereri(w: World) -> None:
    """Заявка: запись по ней, отметка, устаревшая, замок в том же порядке, что у стойки."""
    dir_, rec, med = await w.crew()
    w.stand.cereri = {"visible": True, "on": True}
    await w.loop.tick()

    def put() -> str:
        id = w.stand.put(_id(), w.clinic)
        w.stand.rows[id]["n"] = 0
        return id
    a, b, c = put(), put(), put()
    await w.loop.tick()
    w.check("якорь: заявки в программе", [bool(await w.db.cerere_get(x)) for x in (a, b, c)], [True] * 3)

    async def cer(id: str) -> dict:
        return {"cer": {"id": id, "rev": (await w.db.cerere_get(id))["rev"]}}
    ob = {"nou_pac": {"nume": "Pac Cerere", "tel": "069400001"}, **await cer(a)}
    w.check("запись по заявке", (await w.do(rec, "programeaza", ob, _nou(w.at(3, 9))))[0], "ok")
    w.check("заявка закрыта записью", (await w.db.cerere_get(a))["state"], "programat")
    cod, r = await w.do(rec, "programeaza", ob, _nou(w.at(3, 11)))
    w.check("вторая запись по ней — отказ, визита нет", (cod, r["acum"], await w.count("appointments")), ("cerere_alta", {"cer": "programat"}, 1))
    old = await cer(b)
    w.check("отметка заявки", ((await w.do(rec, "cerere", old, {"cer": "sunat"}))[0], (await w.db.cerere_get(b))["state"]), ("ok", "sunat"))
    w.check("та же отметка другим номером — ok", (await w.do(dir_, "cerere", old, {"cer": "sunat"}))[0], "ok")
    cod, r = await w.do(rec, "cerere", old, {"cer": "refuzat"})
    w.check("пометили раньше", (cod, r["acum"]), ("cerere_alta", {"cer": "sunat"}))
    w.check("заявки нет", (await w.do(rec, "cerere", {"cer": {"id": _id(), "rev": 0}}, {"cer": "sunat"}))[0], "disparut")
    await w.visit("Pac Ocupa", "069400002", w.at(4, 9))
    w.check("час занят — заявка не тронута",
            ((await w.do(rec, "programeaza", {"nou_pac": {"nume": "Pac C", "tel": "069400003"}, **await cer(c)}, _nou(w.at(4, 9))))[0],
             (await w.db.cerere_get(c))["state"]), ("ocupat", "noua"))
    w.check("врачу заявка не видна", (await w.do(med, "programeaza", {"nou_pac": {"nume": "Pac C", "tel": "069400003"}, **await cer(c)}, _nou(w.at(4, 11))))[0],
            "fara_drept")

    # стойка и поручение по одной заявке разом: замки в одном порядке
    async def desk() -> str:
        async with w.cereri.booking(c, (await w.db.cerere_get(c))["rev"]) as h:
            if h.code:
                return h.code
            code, aid = await w.routes._book_appt(w.at(5, 9).date().isoformat(), "09:00", "d2", "consult", "Pac Stoika", "069400004")
            await h.booked((await w.row(aid))["patient_id"], aid, "Ana")
            return code
    id = rec.send("programeaza", {"nou_pac": {"nume": "Pac C", "tel": "069400003"}, **await cer(c)}, _nou(w.at(5, 11)))
    got = await asyncio.wait_for(asyncio.gather(desk(), w.loop.tick()), 20)
    w.check("заявку получил ровно один", sorted([got[0] == "ok", rec.cod(id) == "ok"]), [False, True])


async def _s_once(w: World) -> None:
    """Обрыв на каждом шаге: одно дело, одна отметка, один и тот же ответ — и после перезапуска."""
    _, rec, _ = await w.crew()
    db, t = w.db, w.t
    hour = iter(range(8, 20))

    async def cut(label: str, where, name: str, after: int = 0) -> None:
        """Программа упала внутри `where.name`: дальше — новый запуск."""
        h = next(hour)
        real, left = getattr(where, name), [after]

        def boom(*a, **kw):
            if left[0]:
                left[0] -= 1
                return real(*a, **kw)
            raise asyncio.CancelledError
        id = rec.send("programeaza", {"nou_pac": {"nume": f"Pac Taie {h}", "tel": f"0695000{h:02d}"}}, _nou(w.at(6, h), nota="dureri"))
        setattr(where, name, boom)
        try:
            await w.loop.tick()
        except asyncio.CancelledError:
            pass
        finally:
            setattr(where, name, real)
        half = (await w.count("appointments", f"starts_at = '{db._iso(w.at(6, h))}'"), len(await w.orders(id)))
        await w.again()
        await w.loop.tick()
        await w.loop.tick()
        w.check(f"обрыв: {label} — до запуска или всё, или ничего; после — одно дело и ответ",
                (half in ((0, 0), (1, 1)), await w.count("appointments", f"starts_at = '{db._iso(w.at(6, h))}'"),
                 await w.count("patients", f"name = 'Pac Taie {h}'"), len(await w.orders(id)), rec.cod(id)), (True, 1, 1, 1, "ok"))
    await cut("до вскрытия", w.ak, "open_porunca")
    await cut("перед дверью", w.routes, "_book_appt")
    await cut("после двери, до заметки", w.routes, "_set_comment")
    await cut("перед отметкой", db, "porunca_pune")
    await cut("после фиксации", t, "_after")
    await cut("при запечатывании ответа", w.ak, "seal_rasp")
    await cut("до пометки «сервер принял»", db, "porunci_trimise")

    id = rec.send("programeaza", {"nou_pac": {"nume": "Pac Pierdut", "tel": "069599999"}}, _nou(w.at(6, 20)))
    w.stand.drop = True
    await w.loop.tick()
    w.stand.drop, w.stand.rows[id]["st"] = False, "wait"
    first = rec.read(id)[1]
    await w.again()
    await w.loop.tick()
    w.check("подтверждение потеряно: ответ повторён слово в слово", (rec.read(id)[1], len(w.stand.replies[id]) > 1, await w.count("patients", "name = 'Pac Pierdut'")),
            (first, True, 1))
    w.check("ничего не должно", await db.porunci_datorate(), [])
    n, w.stand.rows[id]["st"] = len(w.stand.replies[id]), "wait"
    await w.loop.tick()
    w.check("сервер прислал исполненное снова: прежний ответ, а не второе дело",
            (len(w.stand.replies[id]) - n, rec.read(id)[1], await w.count("patients", "name = 'Pac Pierdut'")), (1, first, 1))


async def _s_tx(w: World) -> None:
    """Транзакция: никто не подтверждает внутри, отказ снимает всё, фоновая задача в неё не пишет, стойка не ждёт."""
    _, rec, _ = await w.crew()
    db = w.db
    seen = []
    async with db.order_tx() as tx:
        await db._execute("INSERT INTO schema_meta(key, value) VALUES('proba_tx', '1')")
        await db._CONN.commit()

        async def outside() -> None:
            seen.append(await db.get_meta("proba_tx"))
        await asyncio.create_task(outside())
        await db.set_meta("proba_tx2", "1")
        await tx.undo()
        seen.append(await db.get_meta("proba_tx"))
        await db.set_meta("proba_tx3", "1")
    w.check("до конца снаружи не видно; отказ снимает; записанное после — остаётся",
            (seen, [await db.get_meta(k) for k in ("proba_tx", "proba_tx2", "proba_tx3")]), ([None, None], [None, None, "1"]))
    try:
        async with db.order_tx():
            await db.set_meta("proba_tx4", "1")
            raise ValueError
    except ValueError:
        pass
    w.check("исключение: ничего не осталось, транзакции нет", (await db.get_meta("proba_tx4"), db._CONN.second._conn.in_transaction), (None, False))

    made = []
    real = w.waitlist.freed

    async def freed(*a, **kw):
        async def late() -> None:
            await asyncio.sleep(0)
            made.append(db.order_now())
            await db.set_meta("proba_fond", "1")
        made.append(asyncio.create_task(late()))
        return await real(*a, **kw)
    w.waitlist.freed = freed
    ob = await w.visit("Pac Fond", "069600001", w.at(3, 9))
    with w.fails(db, "porunca_pune", times=1):
        await w.do(rec, "anuleaza", ob, {"cine": "clinica"}, _era(w.at(3, 9)))
    await asyncio.gather(*[x for x in made if isinstance(x, asyncio.Task)])
    w.check("задача, рождённая в поручении, пишет сама за себя: откат её не снял",
            (await db.get_meta("proba_fond"), (await w.row(ob["viz"]["id"]))["status"]), ("1", "confirmed"))
    w.waitlist.freed = real
    await w.loop.tick()
    w.check("вторая попытка прошла", (await w.row(ob["viz"]["id"]))["status"], "cancelled")

    # запрос, который обходит всю картотеку, на большой базе держал бы стойку при каждом поручении
    from app.db import conn
    asked, job = {}, conn._job

    def noted(raw, sql, args, *a):
        asked.setdefault(sql, args)
        return job(raw, sql, args, *a)
    conn._job = noted
    try:
        ob, era = await w.visit("Pac Plan", "069600002", w.at(4, 9)), _era(w.at(4, 9))
        cods = [(await w.do(rec, op, ob, nou, was))[0] for op, nou, was in (
            ("nota", {"nota": "da"}, {"nota": ""}), ("suna", {"suna": "ok"}, era), ("muta", {"la": _la(w.at(4, 11)), "med": "d2"}, era),
            ("anuleaza", {"cine": "clinica"}, _era(w.at(4, 11))))]
        cods.append((await w.do(rec, "programeaza", {"nou_pac": {"nume": "Pac Plan Nou", "tel": "069600003"}}, _nou(w.at(4, 13))))[0])
        mine = len(asked)
        await w.notices.refresh()
    finally:
        conn._job = job
    whole, big = [], r"\b(appointments|patients|activity)\b(?:\s+(?:AS\s+)?(\w+))?"
    for sql, args in asked.items():
        if sql.lstrip().upper().startswith(("SELECT", "UPDATE", "DELETE", "WITH")):
            names = {x for pair in re.findall(big, sql) for x in pair}
            whole += [" ".join(sql.split())[:120] for r in await db._fetch("EXPLAIN QUERY PLAN " + sql, *args)
                      if (t := re.match(r"SCAN (\w+)", r["detail"])) and t[1] in names]
    w.check("поручения и опрос колокольчика не просматривают визиты, пациентов и летопись целиком",
            (cods, mine > 20, len(asked) > mine, whole), (["ok"] * 5, True, True, []))

    # тысяча записей стойки рядом с поручениями
    ids = [rec.send("programeaza", {"nou_pac": {"nume": f"Pac Rand {i}", "tel": f"0696{i:05d}"}}, _nou(w.at(7 + i // 20, 8 + i % 10, 30 * (i // 10 % 2)), "d3"))
           for i in range(60)]
    slow, errors, orders = [], [], [0]

    async def desk() -> None:
        for i in range(1000):
            t0 = time.perf_counter()
            try:
                await db.set_meta(f"stoika_{i % 7}", str(i))
            except Exception as e:  # noqa: BLE001
                errors.append(type(e).__name__)
            slow.append(time.perf_counter() - t0)
            await asyncio.sleep(0)

    async def phone() -> None:
        while any(rec.cod(i) == "-" for i in ids) and orders[0] < 30:
            orders[0] += 1
            await w.loop.tick()
    await asyncio.wait_for(asyncio.gather(desk(), phone()), 120)
    w.check("1000 записей стойки рядом с 60 поручениями: ни отказа, поручения исполнены",
            (errors, len(slow), {rec.cod(i) for i in ids}), ([], 1000, {"ok"}))
    w.check("и стойка не ждала по секунде", max(slow) < 1.0, True)

    # база занята
    blocker = sqlite3.connect(str(w.d / "dental.db"), isolation_level=None) if not getattr(w, "crypt", False) else None
    if blocker is not None:
        await db._CONN.second._execute(db._CONN.second._conn.execute, "PRAGMA busy_timeout = 50")
        blocker.execute("BEGIN IMMEDIATE")
        id = rec.send("programeaza", {"nou_pac": {"nume": "Pac Astept", "tel": "069699999"}}, _nou(w.at(12, 15)))
        for _ in range(7):
            w.t._stop.clear()
            try:
                await asyncio.wait_for(w.t._take(dict(w.stand.rows[id]["it"], at=tc._now()), w.t._link), 10)
            except TimeoutError:
                pass
        blocker.execute("ROLLBACK")
        blocker.close()
        w.check("занятая база — не сбой: семь раз подряд, и строки «eroare» нет", (await w.orders(id), w.t._fails), ([], {}))
        await w.loop.tick()
        w.check("освободилась — исполнено", rec.cod(id), "ok")


async def _s_copy(w: World) -> None:
    """База из копии: сначала сервер возвращает прежние, потом новые; ничего не дважды, стёртые не возвращаются."""
    _, rec, _ = await w.crew()
    p = await w.pac("Pac Vechi", "069700001")
    a = rec.send("programeaza", p, _nou(w.at(3, 9)))
    await w.loop.tick()
    await w.down()
    shutil.copy(w.d / "dental.db", w.d / "copie.db")
    await w.up()
    b = rec.send("programeaza", p, _nou(w.at(3, 11)))
    gone = rec.send("programeaza", {"nou_pac": {"nume": "Pac Sters", "tel": "069700002"}}, _nou(w.at(3, 13)))
    m = rec.send("muta", {"por": b}, {"la": _la(w.at(4, 11)), "med": "d2"}, _era(w.at(3, 11)))
    await w.loop.tick()
    w.check("якорь: всё исполнено", [rec.cod(x) for x in (a, b, gone, m)], ["ok"] * 4)
    pid = (await w.orders(gone))[0]["patient_id"]
    await w.db.delete_patient_fully(pid)
    row = (await w.orders(gone))[0]
    w.check("стёрт: слов в строке нет, номер есть", (row["cerut"], row["acum"], row["rasp"], row["id"]), (None, None, None, gone))
    await w.loop.tick()
    w.check("сервер стёр шифровки, файл помнит", (w.stand.wiped, w.k.sterse()), ([gone], [gone]))
    await w.down()
    for x in ("dental.db-wal", "dental.db-shm"):
        (w.d / x).unlink(missing_ok=True)
    shutil.copy(w.d / "copie.db", w.d / "dental.db")
    await w.up()
    new = rec.send("programeaza", p, _nou(w.at(5, 9)))
    w.stand.again_down, w.stand.pages = True, []
    asked = []
    w.stand.on_take = lambda x: asked.append("porunca" in x["kinds"])
    await w.loop.tick()
    w.check("пока сервер не вернул прежние — новых не берём", (asked, rec.cod(new)), ([False], "-"))
    w.stand.again_down = False
    await w.loop.tick()
    await w.loop.tick()
    await w.loop.tick()
    w.check("что осталось в базе и что стёрто — названо", (set(w.stand.pages[0]["am"]) >= {a, gone}, w.stand.pages[-1]["gata"]), (True, True))
    w.stand.rows[gone]["st"] = "wait"       # сервер всё-таки прислал стёртое
    await w.loop.tick()
    when = [x["starts_at"].astimezone(w.eng.TZ) for x in await w.db._fetch("SELECT starts_at FROM appointments WHERE patient_id = ? ORDER BY starts_at", p["pac"]["id"])]
    w.check("прежние вернулись по порядку, ни одного дважды", when, [w.at(3, 9), w.at(4, 11), w.at(5, 9)])
    w.check("стёртый пациент не ожил", (await w.count("patients", "name = 'Pac Sters'"), rec.cod(gone)), (0, "disparut"))
    w.check("и на сервере стёрт ещё раз", w.stand.wiped, [gone] * 2)
    w.stand.rows[gone]["st"] = "wait"
    await w.loop.tick()
    w.check("прислал и в третий — стёрт и в третий", (w.stand.wiped, rec.cod(gone)), ([gone] * 3, "disparut"))
    w.check("новое исполнено после прежних", (rec.cod(new), (await w.orders(new))[0]["n"] > (await w.orders(m))[0]["n"]), ("ok", True))
    pages = len(w.stand.pages)
    await w.again()
    await w.loop.tick()
    w.check("второй раз не спрашиваем", len(w.stand.pages), pages)

    # режим чтения раньше, чем сервер вернул прежние
    w.k._save(again=True)
    w.expire(-20)
    await w.again()
    shut, n = rec.send("programeaza", p, _nou(w.at(5, 13))), await w.count("appointments")
    w.stand.pages = []
    await w.loop.tick()
    w.check("отказ режима чтения; прежних не спрашивали", (rec.cod(shut), w.stand.pages), ("readonly", []))
    w.expire(30)
    await w.lic.refresh()
    for _ in range(3):
        await w.loop.tick()
    w.check("отказанное названо серверу и не исполнено", (shut in {i for x in w.stand.pages for i in x["am"]}, rec.cod(shut), await w.count("appointments") - n),
            (True, "readonly", 0))


async def _s_erase(w: World) -> None:
    """Стирание и обезличивание: слова поручений уходят, номер остаётся; через тридцать дней — у всех."""
    _, rec, med = await w.crew()
    ob = await w.visit("Pac Anonim", "069800001", w.at(3, 9))
    past = await w.visit("Pac Anonim", "069800001", w.at(-1, 10))
    a = rec.send("nota", ob, {"nota": "secret"}, {"nota": ""})
    new = rec.send("programeaza", {"nou_pac": {"nume": "Pac Anonim", "tel": "+373 69 800 001"}}, _nou(w.at(3, 9)))
    keep = rec.send("programeaza", {"nou_pac": {"nume": "Pac Altul", "tel": "069800002"}}, _nou(w.at(3, 9)))
    bare = rec.send("programeaza", {"nou_pac": {"nume": "anonim PAC"}}, _nou(w.at(3, 9)))
    rec.raw({"v": 1, "op": "programeaza", "ora": int(time.time() * 1000), "ob": [1], "nou": {}})
    rec.raw({"v": 1, "op": "programeaza", "ora": int(time.time() * 1000), "ob": {"nou_pac": [1]}, "nou": {}})
    pid = (await w.row(ob["viz"]["id"]))["patient_id"]
    from app.core import app_cards
    fisa = {"pac": {"id": pid, "c": app_cards.created(await w.db.pac_semn(pid))}}
    loose = [rec.raw({"v": 2, "op": "nota", "ora": int(time.time() * 1000), "ob": ob, "nou": {"nota": "secret"}}),
             rec.raw({"v": 2, "op": "programeaza", "ora": int(time.time() * 1000), "ob": fisa, "nou": {"nota": "secret"}}),
             rec.raw({"v": 2, "op": "anuleaza", "ora": int(time.time() * 1000), "ob": {"por": a}, "nou": {}})]
    w.stand.answer_mode = "down"
    await w.loop.tick()
    w.check("невошедшее находится по телефону, имени без телефона, визиту, фише и прежнему поручению", sorted(await w.db.porunci_ale(pid)), sorted([a, new, bare, *loose]))
    await w.db.anonymize_patient(pid)
    left = {o["id"]: (o["cerut"], o["rasp"], o["st"]) for o in await w.orders()}
    w.check("слов нет, ждать некого", (left[a][:2], left[new]), ((None, None), (None, None, "inchis")))
    w.check("чужое цело", left[keep][0] is not None, True)
    w.stand.answer_mode = "ok"
    await w.loop.tick()
    w.check("не дошедший ответ о стёртом — «больше нет»", (rec.cod(a), rec.cod(new), rec.cod(keep)), ("disparut", "disparut", "ocupat"))
    late = rec.send("nota", ob, {"nota": "iar"}, {"nota": ""})
    await w.loop.tick()
    w.check("поручение о стёртом", (rec.cod(late), (await w.row(ob["viz"]["id"]))["comment"] or ""), ("disparut", ""))
    call = rec.send("suna", past, {"suna": "ok"}, {"la": _la(w.at(-1, 10))})
    await w.loop.tick()
    w.check("прошлый визит стёртого остался, но отметки звонка и строки в летописи он не получает",
            ((await w.row(past["viz"]["id"]))["patient_id"], rec.cod(call), await w.count("appt_calls"), await w.count("activity", f"patient_id = {pid} AND kind = 'call'")),
            (pid, "disparut", 0, 0))
    later = [late, rec.send("programeaza", fisa, _nou(w.at(4, 9), nota="secret")),
             rec.raw({"v": 2, "op": "muta", "ora": int(time.time() * 1000), "ob": {"por": a}, "nou": {"nota": "secret"}})]
    await w.loop.tick()
    later.append(rec.send("nota", {"por": later[1]}, {"nota": "secret"}, {"nota": ""}))
    await w.loop.tick()

    async def left_of(ids: list[str]) -> list[tuple]:
        return [(r["cerut"] is None, r["st"], r["sters"]) for i in ids for r in await w.orders(i)]
    w.check("дошло после стирания: слов нет, ждать некого", await left_of(later), [(True, "inchis", 3)] * 4)
    w.check("телефону — ответ, сразу сервер его не стирает, номера помнит файл",
            ([rec.cod(i) for i in later], set(w.stand.wiped) & set(later), set(w.k.sterse()) >= set(later)),
            (["disparut", "disparut", "old_program", "depinde"], set(), True))

    await w.db._execute("UPDATE phone_orders SET done_at = ? WHERE sters = 3", w.db._iso(datetime.now(timezone.utc) - timedelta(days=1, minutes=1)))
    await w.loop.tick()
    w.check("через сутки сервер стирает и шифровку", (set(w.stand.wiped) >= set(later), {s for *_, s in await left_of(later)}), (True, {2}))

    # визит удалён, а человек жив: так его снимает отмена импорта
    db, imp = w.db, await w.visit("Pac Import", "069800005", w.at(5, 9))
    aid, iid = imp["viz"]["id"], await w.db.import_open("proba.xlsx", 1)
    alive = (await w.row(aid))["patient_id"]
    await db.import_appt_mark(aid, iid, False)
    w.check("якорь: отмена импорта визит сняла, пациент цел", (await db.import_appt_drop(aid), await db.patient_gone(alive)), (True, False))
    lost = [rec.send("muta", imp, {"la": _la(w.at(5, 11)), "med": "d2"}, _era(w.at(5, 9))), med.send("nota", imp, {"nota": "secret"}, {"nota": ""})]
    known = rec.send("programeaza", {"pac": {"id": alive, "c": app_cards.created(await db.pac_semn(alive))}}, _nou(w.at(-1, 9), nota="doare"))
    for _ in range(3):
        await w.loop.tick()
    w.check("визита нет, чей — не узнать: слов нет, перенос ждёт человека, сервер ничего не стирает",
            (await left_of(lost), set(w.stand.wiped) & set(lost), set(w.k.sterse()) & set(lost)), ([(True, "nerezolvat", 0), (True, "inchis", 0)], set(), set()))
    w.check("телефон узнал, что не вошло", (rec.cod(lost[0]), med.cod(lost[1])), ("disparut", "disparut"))
    w.check("перенос виден среди невошедших", lost[0] in {r["id"] for r in await db.porunci_lista()}, True)
    w.check("отказ о живом — слова на месте", (rec.cod(known), json.loads((await w.orders(known))[0]["cerut"])["nou"]["nota"]), ("trecut", "doare"))
    old = datetime.now(timezone.utc)
    w.check("двадцать восемь дней — ещё есть", await w.db.porunci_curata(old + timedelta(days=28)), 0)
    await w.db.porunci_curata(old + timedelta(days=31))
    w.check("через тридцать — только номер", [(o["cerut"], o["rasp"], o["acum"]) for o in await w.orders()], [(None,) * 3] * 17)


async def _s_card(w: World) -> None:
    """Карточка дня: по `x` телефон узнаёт визит своего поручения, у отменённого — кто отменил."""
    _, rec, _ = await w.crew()
    from app.core import app_cards
    t = w.at(3, 9)
    a = rec.send("programeaza", {"nou_pac": {"nume": "Pac Card", "tel": "069900001"}}, _nou(t))
    await w.loop.tick()
    ob = await w.visit("Pac Stoika", "069900002", w.at(3, 11))

    def card() -> dict:
        return {v["m"]: v for v in app_cards.build(w.db._CONN._conn, ("zi:d2", "zi", t.date().isoformat()))["viz"]}
    got = await w.db._CONN._execute(card)
    w.check("x — только у визита с телефона", (got[540].get("x"), got[660].get("x"), "cine" in got[540]), (a, None, False))
    w.check("знак визита в карточке — как в ответе", got[540]["c"], rec.read(a)[1]["viz"]["c"])
    await w.do(rec, "anuleaza", ob, {"cine": "pacient"}, _era(w.at(3, 11)))
    got = await w.db._CONN._execute(card)
    w.check("кто отменил", (got[660]["st"], got[660].get("cine")), ("cancelled", "pacient"))

    lists = w.stand.lists
    w.check("программа говорит телефону, что поручения понимает", lists[-1]["v"].get("porunci"), FIX["v"])
    n = len(lists)
    del w.loop._hooks["porunca"]
    await w.loop.tick()
    w.check("исполнителя нет — ушёл новый список, и ключа в нём нет", (len(lists) - n, "porunci" in lists[-1]["v"]), (1, False))
    w.t.attach()
    await w.loop.tick()
    w.check("появился — список ушёл снова", (len(lists) - n, lists[-1]["v"].get("porunci")), (2, FIX["v"]))


async def _s_sms(w: World) -> None:
    """Напоминание берёт визит из журнала: ждущее и отказанное поручение SMS не рождает, исполненное — одно."""
    _, rec, _ = await w.crew()
    from app.core import sms_loop, sms_plan
    s, t = sms_plan.settings({"day_before": {"on": True}, "same_day": {"on": False}}), w.at(3, 11)
    win = sms_plan.window(sms_plan.DAY_BEFORE, t, datetime.now(w.eng.TZ), hour=s["day_before"]["hour"], is_open=lambda d: bool(w.eng.hours_for(d)))
    now = (win[0] + timedelta(minutes=1)).astimezone(timezone.utc)

    async def queued() -> int:
        await sms_loop._enqueue_due(now, s)
        return await w.count("sms_log")
    await w.visit("Pac Ocupa", "", w.at(3, 9))
    wait = rec.send("programeaza", {"nou_pac": {"nume": "Pac Sms", "tel": "069920001"}}, _nou(t, nota="x"))
    w.check("поручение ждёт — исходящих ноль", (await queued(), rec.cod(wait)), (0, "-"))
    with w.fails(w.routes, "_set_comment"):
        await w.loop.tick()
    w.check("сбилось после записи в журнал — исходящих ноль", (await queued(), rec.cod(wait)), (0, "-"))
    w.stand.rows[wait]["st"] = "hold"
    no = rec.send("programeaza", {"nou_pac": {"nume": "Pac Sms", "tel": "069920001"}}, _nou(w.at(3, 9)), prec=False)
    await w.loop.tick()
    w.check("отказано — исходящих ноль", (await queued(), rec.cod(no)), (0, "ocupat"))
    w.stand.rows[wait]["st"] = "wait"
    await w.loop.tick()
    w.check("исполнено — одно напоминание, повтор прохода второго не ставит", (rec.cod(wait), await queued(), await queued()), ("ok", 1, 1))


async def _s_quiet(w: World) -> None:
    """Телефонов нет: второе соединение не открыто, таблица пуста, сервер ничего нового не видит."""
    await w.staffed()
    await w.ticks(3)
    code, aid = await w.routes._book_appt(w.at(3, 9).date().isoformat(), "09:00", "d2", "consult", "Pac Liniste", "069950001")
    w.check("стойка пишет как раньше", (code, aid is not None, await w.routes._set_status(aid, "waiting")), ("ok", True, "appt_future"))
    w.check("второго соединения нет, строк нет", (w.db._CONN.second, await w.count("phone_orders")), (None, 0))
    w.check("новых адресов сервер не видел", {o for o in w.stand.names() if o in ("again", "sterge")}, set())
    w.check("забор вида поручений не просит", [b for o, b in w.stand.calls if o == "take" and "porunca" in b["kinds"]], [])


def _shape(res: Result) -> None:
    """Дела, коды и образцы — одни у программы и телефона."""
    sys.path.insert(0, str(BOT))
    from app.core import app_wire as wire
    from app.modules.schedule import tel_orders as t
    res.check("дела — как в образце", set(t.DO), set(FIX["fel"]["p"]) | set(FIX["fel"]["v"]))
    res.check("вне очереди — отзыв и просмотр", t.FREE, ("renunta", "vazut"))
    codes = {v for k, v in vars(t).items() if k.isupper() and isinstance(v, str) and k not in ("SUFFIX",)}
    res.check("коды — как в образце", codes, CODES)
    res.check("двери переводятся в известные коды", set(t.DOOR.values()) - CODES, set())
    lim = FIX["limite"]
    res.check("пределы — из образца", (t.NOTA_MAX, t.NUME_MAX, t.VAZUT_MAX, t.KEEP.days, t.SKEW.seconds // 60, t.PREC_WAIT / 60),
              (lim["nota"], lim["nume"], lim["vazut"], lim["zile"], lim["ora_min"], lim["prec_min"]))
    res.check("отпечаток заметки — первые 16 знаков", (t.nota_fp("password"), t.nota_fp("")), ("5e884898da280471", ""))
    res.check("слова исхода серверу", (wire.ST_INTRAT, wire.ST_NU, wire.ST_INCHIS, wire.ST_NECITIT), ("intrat", "nu_a_intrat", "inchis", "necitit"))
    res.check("значения дел — из образца", (list(t.STEPS[1:]), sorted(t.cereri.MARKS)), (FIX["valori"]["stare"], sorted(FIX["valori"]["cer"])))


async def _s_new_pc(w: World) -> None:
    """Второй компьютер: раздел телефонов виден и там, где заявки закрыты."""
    w.stand.key = {"kid": "k_0a1b2c3d4e5f", "pk": KEYS["clinic"]["pk"], "dev": "alt-pc", "kinds": []}
    await w.up()
    w.check("сервер о телефонах не сказал — раздела нет", (await w.loop.tick(), w.ap.shown()), ("key_elsewhere", False))
    w.stand.elsewhere_extra = {"rez": {"on": True, "roles": ["director"], "max": 1}}
    w.check("сказал — раздел виден, перевод предложен", (await w.loop.tick(), w.ap.shown(), w.ap.limit(), w.loop.status()["elsewhere"]),
            ("key_elsewhere", True, 1, True))
    w.stand.elsewhere_extra = {"rez": "да"}
    w.check("кривое поле известного не стирает", (await w.loop.tick(), w.ap.shown()), ("key_elsewhere", True))


async def _s_race(w: World) -> None:
    """Поручение, вошедшее, пока пациента удаляют: слова не остаются, визита нет, телефону — «больше нет»."""
    _, rec, _ = await w.crew()
    from app.db import erasure
    p = await w.pac("Pac Cursa", "069700009")
    real, got = erasure.visit_forget_sql, {}

    async def meanwhile(*a):
        got["id"] = rec.send("programeaza", p, _nou(w.at(3, 9), nota="secret"))
        got["tick"] = asyncio.create_task(w.loop.tick())
        await asyncio.wait({got["tick"]}, timeout=3)      # под замком проход ждёт конца удаления
        return await real(*a)
    erasure.visit_forget_sql = meanwhile
    try:
        await w.db.delete_patient_fully(p["pac"]["id"])
    finally:
        erasure.visit_forget_sql = real
    await got["tick"]
    await w.loop.tick()
    r = (await w.orders(got["id"]))[0]
    w.check("слов нет, сервер узнает, визита нет", (r["cerut"], r["acum"], r["sters"] > 0, await w.count("appointments")), (None, None, True, 0))
    w.check("телефону — «больше нет»", rec.cod(got["id"]), "disparut")


async def _s_fel(w: World) -> None:
    """Визит состоялся или появился, пока фишу стирают: лечение не пропадает, ответ и летопись — о сделанном."""
    _, rec, _ = await w.crew()
    from app.db import erasure
    from app.modules.patients import pimport_api
    from app.modules.patients import routes as fise
    from app.modules.schedule import gcal_auto
    db = w.db

    async def amid(door, change):
        """Дверь нажали, пока журнал занят другим делом; оно кончилось — дверь идёт дальше."""
        async with db._slot_lock():
            got = asyncio.create_task(door)
            await asyncio.wait({got}, timeout=1)
            anchor.append(got.done())
            await change
        return await got

    async def left(pid: int) -> tuple:
        name = await db._fetchval("SELECT name FROM patients WHERE id = ?", pid)
        return name, await w.count("appointments", f"patient_id = {pid}")
    anchor = []

    aid = (await w.visit("Pac Fel", "069700010", w.at(2, 9)))["viz"]["id"]
    pid = (await w.row(aid))["patient_id"]
    w.check("якорь: до визита фиша стирается целиком", await db.erasure_kind(pid), "delete")
    cod = await amid(fise._erase(pid, "STERG"), db._execute("UPDATE appointments SET status = 'done' WHERE id = ?", aid))
    w.check("визит состоялся посреди стирания: фиша обезличена, визит цел, ответ и летопись — об этом",
            (cod, await left(pid), await w.count("activity", f"patient_id = {pid} AND kind = 'erase'")), ("ok_anon", (f"Pacient anonimizat #{pid}", 1), 1))

    ob = await w.visit("Pac Telefon", "069700011", w.soon(30))
    pid, real, got = (await w.row(ob["viz"]["id"]))["patient_id"], erasure.erasure_kind, {}

    async def then(p: int) -> str:
        kind = await real(p)
        if not got:
            got["id"] = rec.send("stare", ob, {"st": "waiting"})
            got["tick"] = asyncio.create_task(w.loop.tick())
            await asyncio.wait({got["tick"]}, timeout=3)      # под замком проход ждёт конца стирания
        return kind
    with mock.patch.object(erasure, "erasure_kind", then), mock.patch.object(db, "erasure_kind", then):
        cod = await fise._erase(pid, "STERG")
    await got["tick"]
    await w.loop.tick()
    w.check("«a venit» с телефона сразу после решения: фиши нет — и телефону «больше нет»", (cod, await left(pid), rec.cod(got["id"])), ("ok_del", (None, 0), "disparut"))

    async def pair(nr: int) -> list[int]:
        return [(await w.pac(f"Pac Nou {nr}{k}", f"0697{nr}000{k}"))["pac"]["id"] for k in (1, 2)]

    def book(pid: int, day: int):
        return db._book_locked(pid, "Consultație", w.eng.DOCTORS["d2"], w.at(day, 9), "admin", "d2", "consult", 30)

    iid, (busy, free) = await db.import_open("proba.xlsx", 2), await pair(1)
    for x in (busy, free):
        await db.import_mark(x, iid)
    name = (await left(busy))[0]
    asked = types.SimpleNamespace(query_params={"id": str(iid), "phase": "p"})
    with mock.patch.object(pimport_api, "api_require", lambda *a: None), mock.patch.object(pimport_api, "local_only", lambda *a: None):
        r = await amid(pimport_api.api_pimport_undo(asked), book(busy, 5))
    w.check("отмена импорта: фиша с новым визитом осталась как была, пустая снята, счёт верный",
            (await left(busy), await left(free), json.loads(r.body)["data"]["removed"]), ((name, 1), (None, 0), 1))

    busy, free = await pair(2)
    name, key = (await left(busy))[0], f"auto:{db._utcnow_iso()}:abc"
    rows = [{"id": i, "appt_id": i, "move_key": key, "move_pid": x} for i, x in enumerate((busy, free), 1)]
    fake = {"gcal_rows": rows, "gcal_unlink": False, "gcal_unmove": True}
    with mock.patch.multiple(db, **{k: mock.AsyncMock(return_value=v) for k, v in fake.items()}), \
            mock.patch.object(gcal_auto, "moves", mock.AsyncMock(return_value=[{"key": key, "n": 2, "at": db._utcnow_iso()}])):
        _, done = await amid(gcal_auto.undo(key), book(busy, 6))
    w.check("отмена автопереноса Google: так же", (await left(busy), await left(free), done["cards"]), ((name, 1), (None, 0), 1))
    w.check("якорь: каждая дверь ждала журнала", anchor, [False] * 3)


async def _s_plata(w: World) -> None:
    """Платёж вошёл, пока фишу стирают: деньги целы, ответ — о сделанном; обрыв не меняет ничего, файлы уходят последними."""
    _, rec, _ = await w.crew()
    from app.db import erasure
    from app.modules.patients import pimport_api
    from app.modules.patients import routes as fise
    from app.modules.schedule import gcal_auto
    db, real, late = w.db, erasure.visit_forget_sql, set()

    async def pays(pid: int, *a):
        if pid in late:
            late.discard(pid)
            await db.add_payment(pid, 700, "numerar", "")
        return await real(pid, *a)

    async def breaks(*a):
        raise RuntimeError("proba")

    async def pac(nr: int, k: int = 1) -> tuple[int, pathlib.Path]:
        pid = (await w.pac(f"Pac Plata {nr}{k}", f"0698{nr}000{k}"))["pac"]["id"]
        file = fise._files_dir(pid) / "proba.txt"
        file.write_text("proba", encoding="utf-8")
        return pid, file

    async def left(pid: int) -> tuple:
        return await db._fetchval("SELECT name FROM patients WHERE id = ?", pid), await w.count("payments", f"patient_id = {pid} AND amount_mdl = 700")

    pid, file = await pac(1)
    late.add(pid)
    w.check("якорь: до платежа фиша стирается целиком", await db.erasure_kind(pid), "delete")
    with mock.patch.object(erasure, "visit_forget_sql", pays):
        cod = await fise._erase(pid, "STERG")
    w.check("якорь: платёж вошёл посреди стирания", late, set())
    w.check("стирание фиши: платёж цел, фиша обезличена, ответ и летопись — об этом",
            (cod, await left(pid), await w.count("activity", f"patient_id = {pid} AND kind = 'erase'")), ("ok_anon", (f"Pacient anonimizat #{pid}", 1), 1))
    w.check("и файлы фиши на месте", file.exists(), True)

    (busy, _), (free, _) = await pac(2), await pac(2, 2)
    iid, name = await db.import_open("proba.xlsx", 2), (await left(busy))[0]
    for x in (busy, free):
        await db.import_mark(x, iid)
    late.add(busy)
    asked = types.SimpleNamespace(query_params={"id": str(iid), "phase": "p"})
    with mock.patch.object(pimport_api, "api_require", lambda *a: None), mock.patch.object(pimport_api, "local_only", lambda *a: None), \
            mock.patch.object(erasure, "visit_forget_sql", pays):
        r = await pimport_api.api_pimport_undo(asked)
    w.check("отмена импорта: фиша с платежом осталась как была, пустая снята, счёт верный",
            (late, await left(busy), await left(free), json.loads(r.body)["data"]["removed"]), (set(), (name, 1), (None, 0), 1))

    (busy, _), (free, _) = await pac(3), await pac(3, 2)
    name, key = (await left(busy))[0], f"auto:{db._utcnow_iso()}:abc"
    late.add(busy)
    rows = [{"id": i, "appt_id": i, "move_key": key, "move_pid": x} for i, x in enumerate((busy, free), 1)]
    fake = {"gcal_rows": rows, "gcal_unlink": False, "gcal_unmove": True}
    with mock.patch.multiple(db, **{k: mock.AsyncMock(return_value=v) for k, v in fake.items()}), mock.patch.object(erasure, "visit_forget_sql", pays), \
            mock.patch.object(gcal_auto, "moves", mock.AsyncMock(return_value=[{"key": key, "n": 2, "at": db._utcnow_iso()}])):
        _, done = await gcal_auto.undo(key)
    w.check("отмена автопереноса Google: так же", (late, await left(busy), await left(free), done["cards"]), (set(), (name, 1), (None, 0), 1))

    pid, file = await pac(4)
    ob = {"pac": {"id": pid, "c": _c(await w.raw_at("patients", pid))}}
    cod, _ = await w.do(rec, "programeaza", ob, _nou(w.at(3, 9), nota="durere"))
    w.check("якорь: у фиши есть визит с телефона, и она стирается целиком", (cod, await db.erasure_kind(pid)), ("ok", "delete"))

    async def whole() -> tuple:
        return (await left(pid), await db._fetch("SELECT id, status FROM appointments WHERE patient_id = ?", pid), await w.count("activity", f"patient_id = {pid}"),
                await db._fetch("SELECT cerut, sters FROM phone_orders WHERE patient_id = ?", pid))

    async def broken(door) -> tuple:
        file.parent.mkdir(exist_ok=True)
        file.write_text("proba", encoding="utf-8")
        try:
            await door
            out = "прошло"
        except Exception as e:  # noqa: BLE001
            out = "proba" in str(e)
        return out, [c.in_transaction for c in (db._CONN, db._CONN.second) if c is not None], await whole() == before, file.exists()
    before = await whole()
    with mock.patch.object(erasure, "visit_forget_sql", breaks):
        w.check("обрыв до скрипта: ошибка, транзакции нет, фиша и файлы целы", await broken(fise._erase(pid, "STERG")), (True, [False, False], True, True))
        other, _ = await pac(5)
        name = (await left(other))[0]
        w.check("то же у снятия пачкой", (await broken(db.delete_untouched(other)), await left(other)), ((True, [False, False], True, True), (name, 0)))
    await db._execute("CREATE TRIGGER proba_rupt BEFORE DELETE ON patients BEGIN SELECT RAISE(ABORT, 'proba'); END")
    w.check("обрыв на последней строке: откат целиком, транзакции нет, файлы целы", await broken(fise._erase(pid, "STERG")), (True, [False, False], True, True))
    await db._execute("DROP TRIGGER proba_rupt")
    w.check("повтор доводит до конца, файлов нет", (await fise._erase(pid, "STERG"), await left(pid), file.parent.exists()), ("ok_del", (None, 0), False))


SCENES = {"new_pc": _s_new_pc, "deeds": _s_deeds, "refuse": _s_refuse, "chain": _s_chain, "time": _s_time, "cereri": _s_cereri, "once": _s_once, "tx": _s_tx,
          "copy": _s_copy, "erase": _s_erase, "card": _s_card, "sms": _s_sms, "quiet": _s_quiet, "race": _s_race, "fel": _s_fel, "plata": _s_plata}


def _encrypt(base: pathlib.Path) -> None:
    """Новая картотека этой папки родится под ключом."""
    from app.core import dbkey
    if not dbkey.store(dbkey.generate(), base):
        raise AssertionError("якорь: ключ картотеки не сохранился")


def _worker(name: str, where: str, crypt: bool) -> None:
    base = pathlib.Path(where)
    shutil.copy(FIXTURES / "clinic_test.json", base / "clinic.json")
    os.environ.update({"CLINIC_CONFIG": str(base / "clinic.json"), "DATABASE_URL": f"sqlite:///{base / 'dental.db'}",
                       "DENTART_DATA_DIR": str(base), "ADMIN_KEY": "", "DENTART_NO_RESTART": "1", "DENTART_UPDATE_CHECK": "off", **ts.KEY_ENV})
    sys.path.insert(0, str(BOT))
    if crypt:
        _encrypt(base)
    w = World(base)
    w.crypt = crypt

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


def _scene(name: str, crypt: bool = False):
    def suite(res: Result) -> None:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_porunci_"))
        try:
            p = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "worker", name, str(d), "crypt" if crypt else ""],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
                               env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            line = next((x for x in p.stdout.splitlines() if x.startswith("RESULT ")), "RESULT []")
            out = json.loads(line[7:])
            for label, ok, detail in out:
                res.ok(label, ok, detail)
            res.ok(f"сцена дошла до конца ({len(out)})", p.returncode == 0 and bool(out), p.stderr[-2500:])
        finally:
            _rmtree_settled(d)
    suite.__doc__ = SCENES[name].__doc__
    return suite


suite_shape = _shape
suite_deeds, suite_refuse, suite_chain, suite_time = (_scene(n) for n in ("deeds", "refuse", "chain", "time"))
suite_cereri, suite_once, suite_tx, suite_copy = (_scene(n) for n in ("cereri", "once", "tx", "copy"))
suite_erase, suite_card, suite_sms, suite_quiet = (_scene(n) for n in ("erase", "card", "sms", "quiet"))
suite_new_pc, suite_race, suite_fel = _scene("new_pc"), _scene("race"), _scene("fel")
suite_once_crypt, suite_tx_crypt = _scene("once", True), _scene("tx", True)
suite_plata, suite_plata_crypt = _scene("plata"), _scene("plata", True)


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "worker":
        _worker(sys.argv[2], sys.argv[3], sys.argv[4] == "crypt")
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Porunci\"")
        sys.exit(2)
