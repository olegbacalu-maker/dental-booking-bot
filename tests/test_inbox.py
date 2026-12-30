"""«Пришло с телефона» над журналом: что ждёт человека, что вошло, ответ за компьютером, колокольчик, глаза врача, тишина без телефонов."""
from __future__ import annotations

import asyncio
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import types
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_cereri as tc
import test_porunci as tpo
from harness import PYTHON, Result, _rmtree_settled

NOBODY = {"id": "u9", "name": "Med Fara", "role": "medic", "doctor_id": ""}


class World(tpo.World):
    async def up(self) -> None:
        await super().up()
        from app.core import api as core_api
        from app.modules.schedule import api, inbox
        self.api, self.box, self.hash = api, inbox, core_api.live_hash

    def me(self, uid: str) -> dict:
        self.auth.set_request_user(NOBODY if uid == "u9" else self.auth.find_user(uid))
        return self.auth.request_user()

    async def live(self, uid: str, day: int = 0) -> dict:
        self.me(uid)
        now = datetime.now(self.eng.TZ)
        return await self.routes._panel_live(now.date() + timedelta(days=day), now, self.api.my_scope())

    async def polosa(self, uid: str) -> dict:
        return (await self.live(uid)).get("inbox", {})

    async def ask(self, uid: str, id: str) -> dict:
        return next((x for x in (await self.polosa(uid)).get("open", []) if x["id"] == id), {})

    async def door(self, uid: str, name: str, *a, body: dict | None = None) -> tuple[int, dict]:
        """Дверь `api.name` вошедшим `uid`: (статус, тело ответа)."""
        self.me(uid)
        req = types.SimpleNamespace(method="POST", headers={}, query_params={})
        kw = {} if body is None else {"date_q": "", "doctor": "", "f": "", "screen": "panel"}
        with mock.patch.object(self.api, "api_guard", lambda _r: None), mock.patch.object(self.api, "api_require", lambda *_: None), \
                mock.patch.object(self.api, "api_body", mock.AsyncMock(return_value=body)):
            r = await getattr(self.api, name)(req, *a, **kw)
        return r.status_code, json.loads(r.body)

    async def bell(self, uid: str) -> list[dict]:
        await self.notices.refresh()
        return [x for x in self.notices.bell(self.me(uid))["items"] if x["id"].startswith("telefon:")]

    def night(self, h: tpo.Hand, *a, hours: float = 10, **kw) -> str:
        """Поручение, которое сервер принял `hours` часов назад, а программа забрала только сейчас."""
        at = datetime.now(timezone.utc) - timedelta(hours=hours)
        return h.send(*a, ago=hours * 3600, over={"at": tc._z(at), "varsta": 0}, **kw)


def _near(wall: str, at: datetime) -> bool:
    return abs(datetime.fromisoformat(wall).replace(tzinfo=at.tzinfo) - at) < timedelta(minutes=3)


def _nou(t: datetime, **kw) -> dict:
    return tpo._nou(t, **kw)


async def _s_polosa(w: World) -> None:
    """Компьютер включили утром: спорное ждёт человека, вошедшее — строкой."""
    dir_, rec, med = await w.crew()
    w.check("ничего не приходило — ни ключа, ни строки колокольчика", ("inbox" in await w.live("u1"), await w.bell("u1")), (False, []))
    t = w.at(3, 10, 30)
    busy = await w.visit("Nina Model", "069100001", t)
    moved = await w.visit("Pavel Model", "069100002", w.at(4, 9))
    late = await w.visit("Vera Model", "069100003", w.at(-1, 9))
    gone = await w.visit("Ion Model", "069100004", w.at(4, 12))
    a = w.night(rec, "programeaza", {"nou_pac": {"nume": "Ana Proba", "tel": "069200001"}}, _nou(t, nota="durere"), hours=12)
    b = w.night(rec, "muta", moved, {"la": tpo._la(w.at(4, 16)), "med": "d2"}, tpo._era(w.at(4, 9)), hours=11)
    c = w.night(rec, "stare", late, {"st": "waiting"}, hours=10)
    d = w.night(rec, "programeaza", {"nou_pac": {"nume": "Elena Proba", "tel": "069200002"}}, _nou(w.at(5, 9)), hours=9)
    e = w.night(rec, "anuleaza", gone, {"cine": "pacient"}, tpo._era(w.at(4, 12)), hours=8)
    f = w.night(rec, "nota", busy, {"nota": "alt text"}, {"nota": tpo._fp("nu asta")}, hours=7)
    w.check("якорь: перенесли и на компьютере", await w.routes._move_appt(moved["viz"]["id"], w.at(4, 13).date().isoformat(), "13:00", "d2"), "ok_move")
    await w.loop.tick()
    w.check("якорь: коды", [rec.cod(x) for x in (a, b, c, d, e, f)], ["ocupat", "schimbat", "nu_azi", "ok", "ok", "schimbat"])

    m = await w.polosa("u2")
    w.check("ждут трое, новые сверху; заметка решения не просит", ([x["id"] for x in m["open"]], m["n_open"]), ([c, b, a], 3))
    w.check("вошло двое, без кнопок", ([x["id"] for x in m["done"]], m["n_done"], "acts" in m["done"][0]), ([e, d], 2, False))
    x = await w.ask("u2", a)
    w.check("запись: кто и чего просил", (x["who"], x["ask"]["la"], x["ask"]["dk"], x["ask"]["serv"] != ""),
            ({"name": "Ana Proba", "phone": "069200001", "nou": True}, tpo._la(t), "d2", True))
    w.check("час занят: кем и когда записан здесь", (x["why"]["cod"], x["why"]["who"], x["why"]["at"][:10]),
            ("ocupat", "Nina Model", datetime.now(w.eng.TZ).date().isoformat()))
    w.check("кнопки записи", x["acts"], ["renunta", "alege"])
    x = await w.ask("u2", b)
    w.check("перенос: просили, стоит, кнопки", (x["ask"]["la"], x["viz"]["la"], x["acts"]), (tpo._la(w.at(4, 16)), tpo._la(w.at(4, 13)), ["ramane", "muta"]))
    x = await w.ask("u2", c)
    w.check("«a venit» за вчера: одна кнопка", (x["ask"]["mark"], x["viz"]["la"], x["acts"]), ("a venit", tpo._la(w.at(-1, 9)), ["inteles"]))
    ora = datetime.now(w.eng.TZ)
    w.check("срок без связи — от первого нажатия до утра", (_near(m["from"], ora - timedelta(hours=12)), _near(m["to"], ora)), (True, True))

    live = await w.live("u2")
    w.check("второй опрос — тот же отпечаток", w.hash(await w.live("u2")), w.hash(live))
    with mock.patch.object(w.box, "datetime", _Later):
        w.check("и через час без перемен", w.hash((await w.polosa("u2"))), w.hash(m))

    day = await w.live("u2", 5)
    tiles = {b["name"]: b.get("tel") for col in day["canvas"]["columns"] for b in col["blocks"]}
    w.check("значок у визита с телефона: кто и когда", (tiles["Elena Proba"]["by"], _near(tiles["Elena Proba"]["at"], ora - timedelta(hours=9))),
            (w.auth.find_user("u2")["name"], True))
    day = await w.live("u2", 3)
    w.check("у визита стойки значка нет", ["tel" in b for col in day["canvas"]["columns"] for b in col["blocks"]], [False])
    w.me("u2")
    model = await w.routes._day_model(w.at(5, 0).date(), "", "", None)
    w.check("«Programări» рисует ту же канву", model["canvas"], (await w.live("u2", 5))["canvas"])

    lines = await w.bell("u2")
    w.check("колокольчик — о трёх, о вошедшем молчит", [(x["title"], x["open"]) for x in lines], [("De pe telefon: 3 de rezolvat", "/admin#de-pe-telefon")])
    w.check("имени в строке нет", any(n in json.dumps(lines) for n in ("Ana", "Pavel", "Vera")), False)
    await w.notices.mark_read(w.me("u2"), [lines[0]["id"]])
    await w.door("u2", "api_inbox_close", c)
    after = await w.bell("u2")
    w.check("решили одно из прочитанных — строка не новая", (after[0]["title"], after[0]["unread"]), ("De pe telefon: 2 de rezolvat", False))


class _Later(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.now(tz) + timedelta(hours=1)


async def _s_raspuns(w: World) -> None:
    """Ответ за компьютером: закрыть, перенести, отменить, записать на другой час; первый ответ — последний."""
    dir_, rec, med = await w.crew()
    t = w.at(3, 10, 30)
    await w.visit("Nina Model", "069110001", t)
    a = rec.send("programeaza", {"nou_pac": {"nume": "Ana Proba", "tel": "069210001"}}, _nou(t, dur=45, nota="durere"))
    b = rec.send("programeaza", {"nou_pac": {"nume": "Dan Proba", "tel": "069210002"}}, _nou(t))
    await w.loop.tick()
    st, r = await w.door("u2", "api_inbox", a)
    p = r["data"]["preset"]
    w.check("окно: имя, врач, длительность", (st, p["name"], p["phone"], p["doctor"], p["duration"]), (200, "Ana Proba", "069210001", "d2", 45))
    w.check("час — свободный, а не занятый", (p["date"], p["time"] != "10:30"), (t.date().isoformat(), True))
    body = {**{k: p[k] for k in ("date", "time", "doctor", "service", "name", "phone", "duration")}, "por": a}
    st, r = await w.door("u2", "api_add", body={**body, "time": "10:30"})
    w.check("занятый час — отказ, вопрос открыт", (st, bool(await w.ask("u2", a))), (409, True))
    st, r = await w.door("u2", "api_add", body=body)
    row = (await w.db._fetch("SELECT comment FROM appointments ORDER BY id DESC LIMIT 1"))[0] if st == 200 else {}
    w.check("другой час: визит с заметкой телефона, вопрос закрыт", (st, row.get("comment"), await w.ask("u2", a)), (200, "durere", {}))
    n = await w.count("appointments")
    st, r = await w.door("u1", "api_add", body={**body, "time": "15:00"})
    w.check("второй ответ — отказ словом, визита нет", (st, r["code"], r["text"], await w.count("appointments")), (409, "por_rezolvat_aici", "Rezolvat la clinică.", n))
    rec.send("gata", {"por": b}, {"gata": "ramane"})
    await w.loop.tick()
    st, r = await w.door("u2", "api_inbox_close", b)
    w.check("ответили с телефона раньше", (st, r["text"]), (409, "Întrebarea a fost deja rezolvată de pe telefon."))
    w.check("неизвестный номер", (await w.door("u2", "api_inbox_close", "nimic"))[0], 404)
    w.check("не строка в `por`", (await w.door("u2", "api_add", body={**body, "por": 5}))[0], 422)

    v, z = await w.visit("Pavel Model", "069110002", w.at(4, 9)), await w.visit("Ion Model", "069110003", w.at(4, 11))
    for x, h in ((v, 13), (z, 14)):
        await w.routes._move_appt(x["viz"]["id"], w.at(4, h).date().isoformat(), f"{h}:00", "d2")
    c = rec.send("muta", v, {"la": tpo._la(w.at(4, 16)), "med": "d2"}, tpo._era(w.at(4, 9)))
    d = rec.send("anuleaza", z, {"cine": "pacient"}, tpo._era(w.at(4, 11)))
    await w.loop.tick()
    was = {"date": w.at(4, 0).date().isoformat(), "time": "13:00", "doctor": "d2", "status": "confirmed"}
    st, _ = await w.door("u2", "api_move", v["viz"]["id"], body={"date": was["date"], "time": "16:00", "doctor": "d2", "was": was, "por": c})
    w.check("«Mută la» переносит и закрывает", (st, tpo._la((await w.row(v["viz"]["id"]))["starts_at"].astimezone(w.eng.TZ)), await w.ask("u2", c)),
            (200, tpo._la(w.at(4, 16)), {}))
    x = await w.ask("u2", d)
    w.check("отмена перенесённого: оставить или отменить", (x["acts"], x["ask"]["cine"]), (["ramane", "anuleaza"], "pacient"))
    st, _ = await w.door("u2", "api_status", z["viz"]["id"], body={"to": "cancelled", "by": "pacient", "por": d, "was": {**was, "time": "14:00"}})
    got = await w.row(z["viz"]["id"])
    w.check("отмена за компьютером", (st, got["status"], got["cancel_by"], await w.polosa("u2")), (200, "cancelled", "pacient", {}))

    e = rec.send("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(t))
    await w.loop.tick()
    two = {**body, "name": "Rita Proba", "phone": "069210003", "por": e}
    got = await asyncio.gather(*(w.door("u2", "api_add", body={**two, "time": h}) for h in ("08:30", "16:30")))
    w.check("два ПК нажали разом — визит один", (sorted(s for s, _ in got), await w.count("appointments", "patient_id = (SELECT id FROM patients WHERE name = 'Rita Proba')")),
            ([200, 409], 1))


async def _s_inloc(w: World) -> None:
    """На невошедшее отвечают и стойка, и телефон: дело делается один раз, и второй узнаёт, что решено."""
    dir_, rec, med = await w.crew()
    t = w.at(3, 10, 30)
    await w.visit("Nina Model", "069110001", t)

    async def refused(op: str, ob: dict, nou: dict, era: dict | None = None) -> str:
        id = rec.send(op, ob, nou, era)
        await w.loop.tick()
        w.check(f"якорь: {op} не вошло", rec.read(id)[0], "nu_a_intrat")
        return id

    async def told(what: str, id: str) -> None:
        st, r = rec.read(id)
        w.check(f"{what}: телефон разбужен и видит, что не вошло и решено без него", (st, r["cod"], r.get("acum")), ("nu_a_intrat", "cerere_alta", {"cer": "închisă"}))
        w.check(f"{what}: стойку второй раз не спрашивают", await w.ask("u2", id), {})

    ob = {"nou_pac": {"nume": "Ana Proba", "tel": "069210001"}}
    a = await refused("programeaza", ob, _nou(t))
    p = (await w.door("u2", "api_inbox", a))[1]["data"]["preset"]
    body = {**{k: p[k] for k in ("date", "time", "doctor", "service", "name", "phone", "duration")}, "por": a}
    w.check("якорь: стойка записала на другой час", (await w.door("u2", "api_add", body=body))[0], 200)
    n = await w.count("appointments")
    b = rec.send("programeaza", ob, _nou(w.at(4, 15)), in_loc=a)
    await w.loop.tick()
    w.check("запись с телефона взамен решённой: второго визита нет", await w.count("appointments"), n)
    await told("запись", b)

    v = await w.visit("Pavel Model", "069110002", w.at(4, 9))
    c = await refused("muta", v, {"la": tpo._la(t), "med": "d2"}, tpo._era(w.at(4, 9)))
    w.check("якорь: стойка оставила как было", (await w.door("u2", "api_inbox_close", c))[0], 200)
    d = rec.send("muta", v, {"la": tpo._la(w.at(4, 16)), "med": "d2"}, tpo._era(w.at(4, 9)), in_loc=c)
    await w.loop.tick()
    w.check("перенос взамен решённого: визит на месте", tpo._la((await w.row(v["viz"]["id"]))["starts_at"].astimezone(w.eng.TZ)), tpo._la(w.at(4, 9)))
    await told("перенос", d)

    ob = {"nou_pac": {"nume": "Dan Proba", "tel": "069210002"}}
    e = await refused("programeaza", ob, _nou(t))
    p = (await w.door("u2", "api_inbox", e))[1]["data"]["preset"]
    body = {**{k: p[k] for k in ("date", "time", "doctor", "service", "name", "phone", "duration")}, "por": e}
    f, real, ticks = rec.send("programeaza", ob, _nou(w.at(5, 15)), in_loc=e), w.box.close, []

    async def slow(id: str) -> bool:
        ticks.append(asyncio.create_task(w.loop.tick()))
        await asyncio.wait(ticks, timeout=1)
        return await real(id)
    n = await w.count("appointments")
    with mock.patch.object(w.box, "close", slow):
        w.check("якорь: стойка записала, вопрос ещё открыт", ((await w.door("u2", "api_add", body=body))[0], len(ticks)), (200, 1))
    await asyncio.gather(*ticks)
    w.check("телефон успел между визитом и ответом стойки: визит один", await w.count("appointments"), n + 1)
    await told("между визитом и ответом", f)

    g = await refused("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(t))
    await w.door("u2", "api_inbox_close", g)
    last = (await w.db._fetch("SELECT patient_id, actor, kind, text FROM activity ORDER BY id DESC LIMIT 1"))[0]
    w.check("в летописи — кто отказался и от чего, без имени того, у кого нет фиши", (last["patient_id"], last["actor"], last["kind"], last["text"]),
            (None, w.auth.find_user("u2")["name"], "telefon", f"De pe telefon, nu a intrat: programare · {t:%d.%m %H:%M} · {w.eng.DOCTORS['d2']} · "
             f"trimis de {w.auth.find_user('u2')['name']}. Închis fără schimbări în jurnal"))
    last = (await w.db._fetch("SELECT actor, text FROM activity WHERE patient_id = ? AND kind = 'telefon'", (await w.row(v["viz"]["id"]))["patient_id"]))
    w.check("у пациента с фишей строка — в его летописи", [(x["actor"], "mutare" in x["text"]) for x in last], [(w.auth.find_user("u2")["name"], True)])
    await w.loop.tick()
    w.check("«Renunță» за компьютером: автор видит, что вопрос закрыт", (rec.read(g)[0], rec.read(g)[1]["cod"], rec.read(g)[1].get("de")), ("inchis", "inchis", None))
    h = await refused("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(t))
    dir_.send("gata", {"por": h}, {"gata": "ramane"})
    await w.loop.tick()
    await w.loop.tick()
    await w.loop.tick()
    w.check("закрыли с другого телефона: автор видит и это", (rec.read(h)[0], rec.read(h)[1]["cod"], rec.read(h)[1].get("de")), ("inchis", "inchis", "telefon"))

    i = await refused("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(t))
    with mock.patch.object(w.box, "request_user", lambda: {"id": "u2", "name": ""}):
        await w.door("u2", "api_inbox_close", i)
    j, n = rec.send("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(w.at(5, 11)), in_loc=i), await w.count("appointments")
    await w.loop.tick()
    w.check("закрыл вошедший без имени: взамен тоже не исполняется", (rec.cod(j), await w.count("appointments")), ("cerere_alta", n))

    real_answer = w.stand.op_answer

    def closes(b: dict, dev: str):
        """Стойка закрывает вопрос, пока отказ в пути."""
        got = real_answer(b, dev)
        if any(a["id"] == m for a in b["items"]) and not shut:
            shut.append(asyncio.run_coroutine_threadsafe(w.box.close(m), aio).result(10))
        return got
    shut, aio = [], asyncio.get_running_loop()
    w.me("u2")
    m = rec.send("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(t))
    w.stand.op_answer = closes
    await w.loop.tick()
    await w.loop.tick()
    w.stand.op_answer = real_answer
    w.check("закрыли, пока отказ был в пути: автор узнаёт и об этом", (shut, rec.cod(m)), ([True], "inchis"))

    q, sent, shut = await refused("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(t)), w.db.porunci_trimise, []
    await w.db.porunca_iar(q)

    async def between(ids) -> None:
        if q in ids and not shut:
            shut.append(await w.box.close(q))
        await sent(ids)
    with mock.patch.object(w.db, "porunci_trimise", between):
        await w.loop.tick()
        await w.loop.tick()
    w.check("закрыли, пока принятый ответ отмечали: автор узнаёт и об этом", (shut, rec.cod(q)), ([True], "inchis"))

    for what in ("«Renunță» с другого компьютера", "отзыв с телефона"):
        r = await refused("programeaza", ob, _nou(t))
        p = (await w.door("u2", "api_inbox", r))[1]["data"]["preset"]
        body, gave = {**{k: p[k] for k in ("date", "time", "doctor", "service", "name", "phone", "duration")}, "por": r}, []

        async def both(id: str, r=r, what=what, gave=gave) -> bool:
            if not gave:
                if "телефон" in what:
                    rec.send("renunta", {"por": r}, {})
                gave.append(asyncio.create_task(w.loop.tick() if "телефон" in what else w.door("u1", "api_inbox_close", r)))
                await asyncio.wait(gave, timeout=1)
            return await real(id)
        said = await w.count("activity", "kind = 'telefon'")
        with mock.patch.object(w.box, "close", both):
            w.check(f"якорь: {what}, пока стойка пишет визит", (await w.door("u2", "api_add", body=body))[0], 200)
            await asyncio.gather(*gave)
        o = (await w.orders(r))[0]
        w.check(f"{what}, пока стойка пишет визит: закрыла стойка, отказа в летописи нет",
                (o["inchis_de"], await w.count("activity", "kind = 'telefon'")), (w.auth.find_user("u2")["name"], said))

    k = await refused("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(t))
    await w.door("u2", "api_inbox_close", k)
    await w.db._execute(w.db.porunci._porunci_forget_sql([k])[0])
    await w.db._execute("UPDATE phone_orders SET sters = 2 WHERE id = ?", k)
    await w.loop.tick()
    w.check("закрыли, а пациента стёрли: ответ уходит один раз", (await w.orders(k))[0]["sent"], 1)

    k = await refused("programeaza", {"nou_pac": {"nume": "Rita Proba", "tel": "069210003"}}, _nou(t))
    seen = len(w.stand.replies[k])
    await w.db._execute("UPDATE app_phones SET kid = 'alta-cheie' WHERE id = ?", rec.tel)
    await w.door("u2", "api_inbox_close", k)
    await w.loop.tick()
    w.check("телефон под прежним ключом: о закрытом не будят и не пытаются снова", (len(w.stand.replies[k]), (await w.orders(k))[0]["sent"]), (seen, 1))


async def _s_medic(w: World) -> None:
    """Врач видит своё: свои поручения и о своих визитах; чужого имени в причине нет."""
    dir_, rec, med = await w.crew()
    t = w.at(3, 10)
    await w.visit("Strain Model", "069120001", t, doc="d3")
    mine = await w.visit("Al Meu", "069120002", w.at(4, 9), doc="d2")
    other = await w.visit("Al Altuia", "069120003", w.at(4, 9), doc="d3")
    for x, dk in ((mine, "d2"), (other, "d3")):
        await w.routes._move_appt(x["viz"]["id"], w.at(4, 0).date().isoformat(), "13:00", dk)
    a = rec.send("programeaza", {"nou_pac": {"nume": "Ana Straina", "tel": "069220001"}}, _nou(t, med="d3"))
    b = rec.send("muta", mine, {"la": tpo._la(w.at(4, 16)), "med": "d3"}, tpo._era(w.at(4, 9)))
    c = rec.send("anuleaza", other, {"cine": "clinica"}, tpo._era(w.at(4, 9), "d3"))
    d = med.send("programeaza", {"nou_pac": {"nume": "Ion Alu", "tel": "069220002"}}, _nou(t, med="d3"))
    e = rec.send("programeaza", {"nou_pac": {"nume": "Pac Intrat", "tel": "069220003"}}, _nou(w.at(5, 9), med="d3"))
    await w.loop.tick()
    w.check("якорь: коды", [h.cod(x) for h, x in ((rec, a), (rec, b), (rec, c), (med, d), (rec, e))], ["ocupat", "schimbat", "schimbat", "fara_drept", "ok"])
    m = await w.polosa("u3")
    w.check("чужое врачу не видно", (sorted(x["id"] for x in m["open"]), m["n_open"], m["n_done"]), (sorted([b, d]), 2, 0))
    w.check("чужих имён в его конверте нет", [n for n in ("Strain", "Straina", "Altuia", "Intrat") if n in json.dumps(await w.live("u3", 5))], [])
    x = await w.ask("u3", b)
    w.check("перенос к чужому врачу он сам не сделает", x["acts"], ["ramane", "alege"])
    w.check("регистратуре видно всё", (await w.polosa("u2"))["n_open"], 4)
    w.check("врач без привязки не видит ничего", ("inbox" in await w.live("u9"), await w.bell("u9")), (False, []))
    w.check("счёт колокольчика — тот же, что у списка", [(await w.bell(u))[0]["title"] for u in ("u2", "u3")],
            ["De pe telefon: 4 de rezolvat", "De pe telefon: 2 de rezolvat"])
    for name, args, body in (("api_inbox_close", (a,), None), ("api_inbox", (a,), None)):
        w.check(f"чужой вопрос закрыт и для двери {name}", (await w.door("u3", name, *args, body=body))[0], 403)
    got = await w.door("u3", "api_status", mine["viz"]["id"], body={"to": "cancelled", "by": "clinica", "por": a})
    w.check("и чужим `por` его не закрыть", (got[0], (await w.row(mine["viz"]["id"]))["status"], bool(await w.ask("u2", a))), (403, "confirmed", True))
    await w.visit("Nina Vecina", "069120004", w.at(6, 9), doc="d2")
    f = med.send("programeaza", {"nou_pac": {"nume": "Pac Al Meu", "tel": "069220004"}}, _nou(w.at(6, 9)))
    await w.loop.tick()
    w.check("занял его же пациент — имя названо", (await w.ask("u3", f))["why"].get("who"), "Nina Vecina")
    w.check("якорь: визит отдали другому врачу", await w.routes._move_appt(mine["viz"]["id"], w.at(4, 0).date().isoformat(), "17:00", "d3"), "ok_move")
    w.check("визит ушёл к другому врачу — ушёл и вопрос", await w.ask("u3", b), {})


async def _s_restul(w: World) -> None:
    """Нечитаемое, отключённый телефон, заявка, стёртая фиша, 14 дней, без разрыва связи."""
    dir_, rec, med = await w.crew()
    t = w.at(3, 9)
    a = rec.send("programeaza", {"nou_pac": {"nume": "Pac Oprit", "tel": "069230001"}}, _nou(t), over={"oprit": True})
    bad = rec.raw({"v": 1, "op": "muta", "ora": "x", "ob": [1], "nou": {"la": 7, "med": {}, "dur": "1"}, "nr": 90})
    await w.loop.tick()
    x = await w.ask("u2", a)
    w.check("отключённый телефон: своя причина, записать можно", (x["why"], x["acts"]), ({"cod": "telefon_oprit"}, ["renunta", "alege"]))
    x = await w.ask("u2", bad)
    w.check("непонятное не роняет журнал", (x["who"], x["acts"], x["ask"]["la"]), (None, ["inteles"], ""))
    m = await w.polosa("u2")
    w.check("связь была — срока нет", ("from" in m, "to" in m), (False, False))

    pid = (await w.pac("Pac Sters", "069230002"))
    await w.visit("Nina Model", "069130001", t)
    b = rec.send("programeaza", pid, _nou(t))
    await w.loop.tick()
    st, r = await w.door("u2", "api_inbox", b)
    w.check("фиша из картотеки приходит в окно строкой", (st, [p["name"] for p in r["data"]["people"]]), (200, ["Pac Sters"]))
    await w.db.anonymize_patient(pid["pac"]["id"])
    text = json.dumps(await w.polosa("u2"))
    w.check("стёртого пациента в списке нет", ("Pac Sters" in text, "069230002" in text), (False, False))
    mut = await w.visit("Pac Mutat", "069230004", w.at(4, 9))
    m = rec.send("muta", mut, {"la": tpo._la(t), "med": "d2"}, tpo._era(w.at(4, 9)))
    await w.loop.tick()
    gone = (await w.row(mut["viz"]["id"]))["patient_id"]
    with mock.patch.object(w.db, "patient_gone", mock.AsyncMock(return_value=True)):
        await w.box.give_up(m)
    w.check("в летопись обезличенного не дописывают", (await w.count("activity", f"kind = 'telefon' AND patient_id = {gone}"),
                                                       await w.count("activity", "kind = 'telefon' AND patient_id IS NULL")), (0, 1))

    w.stand.cereri = {"visible": True, "on": True}
    await w.loop.tick()
    cid = w.stand.put(tpo._id(), w.clinic)
    w.stand.rows[cid]["n"] = 0
    await w.loop.tick()
    cer = {"cer": {"id": cid, "rev": (await w.db.cerere_get(cid))["rev"]}}
    c = rec.send("programeaza", {"nou_pac": {"nume": "Pac Cerere", "tel": "069230003"}, **cer}, _nou(t))
    await w.loop.tick()
    st, r = await w.door("u2", "api_inbox", c)
    w.check("запись по заявке: окно несёт заявку", (rec.cod(c), st, r["data"]["cerere"]), ("ocupat", 200, cer["cer"]))
    await w.db.cerere_set(cid, cer["cer"]["rev"], "refuzat", "Stoika")
    w.check("заявку решили — записывать нечего", (await w.ask("u2", c))["acts"], ["inteles"])
    w.check("и окно не откроется", (await w.door("u2", "api_inbox", c))[0], 409)

    n = (await w.polosa("u2"))["n_open"]
    old = (datetime.now(timezone.utc) - timedelta(days=14, minutes=1)).isoformat()
    await w.db._execute("UPDATE phone_orders SET done_at = ? WHERE id = ?", old, a)
    w.check("через 14 дней уходит само", ((await w.polosa("u2"))["n_open"], len(await w.ask("u2", a))), (n - 1, 0))


async def _s_liniste(w: World) -> None:
    """Телефонов нет: конверт, день и колокольчик прежние, о поручениях базу не спрашивают."""
    from app.core import app_phones
    w.stand.rez = {"on": False, "roles": [], "max": 0}
    await w.staffed()
    w.check("якорь: сервер телефонов не открыл", app_phones.shown(), False)
    await w.visit("Pac Stoika", "069140001", w.at(0, 12))
    live = await w.live("u1")
    w.check("ключа списка нет", "inbox" in live, False)
    w.check("значков нет", ["tel" in b for col in live["canvas"]["columns"] for b in col["blocks"]], [False])
    got = w.notices.bell(w.me("u1"))
    w.check("в колокольчике о телефонах ни слова", "telefon" in json.dumps([got["items"], got["empty"], got["foot"]], ensure_ascii=False).lower(), False)
    seen: list[str] = []
    real = w.db.notices._fetch

    async def spy(sql: str, *a):
        seen.append(sql)
        return await real(sql, *a)
    asked = lambda: len([s for s in seen if "phone_orders" in s])
    with mock.patch.object(w.db.notices, "_fetch", spy):
        await w.notices.refresh()
        again = await w.live("u1")
        await w.routes._day_model(w.at(0, 0).date(), "", "", None)
        w.check("ни опрос, ни день, ни колокольчик о поручениях не спрашивают", asked(), 0)
        w.check("конверт тот же до байта", json.dumps(again, default=str), json.dumps(live, default=str))
        with mock.patch.object(app_phones, "shown", lambda: True):
            await w.live("u1")
        w.check("телефоны открыли — один запрос о вошедшем на день, один о ждущих", asked(), 2)
    w.notices._orders.update(rows=[], on=None)
    await w.db.porunca_pune("ramas-0001", tel="t0", om="o0", nr=1, op="nota", cod="schimbat", st=w.db.POR_ASTEAPTA, at=datetime.now(timezone.utc))
    await w.notices.refresh()
    w.check("телефоны убрали, а вопрос от них остался — после перезапуска виден", len(await w.bell("u1")), 1)


SCENES = {"polosa": _s_polosa, "raspuns": _s_raspuns, "inloc": _s_inloc, "medic": _s_medic, "restul": _s_restul, "liniste": _s_liniste}


def _scene(name: str):
    def suite(res: Result) -> None:
        d = pathlib.Path(tempfile.mkdtemp(prefix="dp_inbox_"))
        try:
            p = subprocess.run([str(PYTHON), str(pathlib.Path(__file__).resolve()), "worker", name, str(d)],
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


suite_polosa, suite_raspuns, suite_inloc, suite_medic, suite_restul, suite_liniste = (_scene(n) for n in SCENES)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "worker":
        tpo.SCENES, tpo.World = SCENES, World
        tpo._worker(sys.argv[2], sys.argv[3], False)
    else:
        print("Это файл наборов. Запускать: .\\dev test \"Пришло с телефона\"")
        sys.exit(2)
