"""Колокольчик в шапке: реестр поводов, `GET /api/notices`, «прочитано» у каждого своё.

Что держится здесь:
  - один реестр (`core/notices.CAUSES`, `EVENTS`) на две двери: `/shell/notices` —
    поводы с `clock` и в прежнем порядке, колокольчик — по правам вошедшего;
  - версия в колокольчике — сразу, без правила 10:00 (оно для часов);
  - кто что видит — право из `PERMS`, не роль: директор — всё, регистратура — ответы
    всех врачей и версию «Spuneți directorului», врач — свои ответы и версию;
  - ответ «Nu poate veni» держится 7 дней, потом уходит сам; ответ старше — не виден;
  - опрос без изменений — 204 тем же отпечатком; «прочитано» — по `uid` вошедшего:
    отметка директора не гасит строку регистратуре, переживает перезапуск;
  - у часов — ни имени пациента, ни времени визита;
  - число непрочитанных — полем `notices_unread` модели оболочки, НЕ в `signals`;
    ссылки «versiune nouă» в шапке нет ни у кого.

Ветка PIN-файла (`ADMIN_KEY` пустой), как `test_doctor_rights`: остальные наборы
входят по `ADMIN_KEY`, роль у него одна — директор, и ролей не видят.
"""
import json
import secrets
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from harness import BOT, Client, Clock, Result, Server, TZ, add_appt, appt_id, clinic_now, said_late, shell_model

sys.path.insert(0, str(BOT))

from app import update as upd  # noqa: E402
from app.core import notices  # noqa: E402

NO_KEY = {"ADMIN_KEY": ""}
TOKEN = secrets.token_hex(16)
SHELL = {notices.TOKEN_ENV: TOKEN, "DENTART_FAKE_UPDATE_URL": "http://127.0.0.1:9/DentPilot-Setup-9.9.9.zip"}
D2, D3 = "Dr. Activ Doi", "Dr. Activ Trei"


def _bell(c: Client, tag: str = ""):
    r = c.get("/api/notices", {"X-DP-Hash": tag} if tag else None)
    return r, (json.loads(r.body)["data"] if r.status == 200 else None)


def _wait_bell(c: Client, cond, tries: int = 60) -> dict:
    """Версию сервер узнаёт в фоне после старта — ждём, пока строка придёт."""
    import time
    d = {}
    for _ in range(tries):
        d = _bell(c)[1] or {}
        if cond(d):
            return d
        time.sleep(0.25)
    return d


def _kinds(d: dict) -> list:
    return [x["id"].split(":")[0] for x in d.get("items", [])]


def _login(url: str, pin: str) -> Client:
    c = Client(url)
    c.post("/admin/login", password=pin, next="/admin")
    return c


def _answer(s: Server, aid: int, at: datetime) -> None:
    """Пациент ответил «Nu pot veni» ссылкой — так строку пишет `schedule/plink.apply`."""
    con = sqlite3.connect(s.dir / "dental.db")
    con.execute("""INSERT INTO appt_calls(appointment_id, result, actor, at, via) VALUES(?, 'cant', 'pacient', ?, 'sms')
                   ON CONFLICT(appointment_id) DO UPDATE SET result = excluded.result, at = excluded.at,
                   via = excluded.via""", (aid, at.astimezone(timezone.utc).isoformat(timespec="seconds")))
    con.commit()
    con.close()


# ---------- реестр без сервера ----------


def suite_registry(res: Result) -> None:
    res.ok("исходники нашлись: реестр и две двери",
           bool(notices.CAUSES) and bool(notices.EVENTS) and callable(notices.bell) and callable(notices.items))
    clock = [c.clock for c in notices.CAUSES if c.clock]
    res.check("у часов — поводы в своём порядке, бронь с телефона — после «cerere de loc»",
              clock, ["update_item", "license_item", "sms_item", "cant_item", "want_item", "late_item", "hold_item", "test_item"])
    res.ok("каждый повод у часов — функция этого модуля",
           all(callable(getattr(notices, n, None)) for n in clock), repr(clock))
    res.ok("у события нет двери к часам (в нём имя пациента)",
           all(not hasattr(e, "clock") for e in notices.EVENTS))
    res.ok("у каждого повода колокольчика — значок, тон, слово для пустого списка",
           all(c.icon and c.what for c in notices.CAUSES if c.bell)
           and all(e.icon and e.what for e in notices.EVENTS))
    res.check("никто не вошёл — пусто", notices.bell(None)["items"], [])
    keep = dict(upd.STATE)
    try:
        upd.STATE.update(latest="v9.9.9", setup_url="http://127.0.0.1:9/x.zip")
        early = datetime(2026, 12, 2, 8, 5, tzinfo=TZ)
        res.check("в 08:05 у часов версии нет (правило 10:00)", notices.update_item(early), None)
        it = notices._update_bell(early)
        res.ok("…а в колокольчике она есть сразу", bool(it) and it["id"] == "update:9.9.9", repr(it))
        later = notices._update_bell(early + timedelta(hours=3))
        res.check("«с какого» — записанное: второй вызов отдаёт то же время", later["at"], it["at"])
        upd.STATE.update(latest=keep["latest"] or "")
        notices.bell(None, early)
        upd.STATE.update(latest="v9.9.9")
        again = notices._update_bell(early + timedelta(hours=5))
        res.check("исправленное состояние забыто: вернулось — новое «с какого»",
                  again["at"], early + timedelta(hours=5))
    finally:
        upd.STATE.clear()
        upd.STATE.update(keep)
        notices._seen.clear()
    res.check("подсказка пустого списка — словами реестра", notices._join(["a", "b", "c"]), "a, b și c")


# ---------- три роли под PIN ----------


def suite_roles(res: Result) -> None:
    t0 = datetime(2026, 12, 2, 9, 0, tzinfo=TZ)          # среда, до 10:00
    s1 = Server(env={**NO_KEY, **SHELL}, keep_dir=True)
    try:
        _roles(res, t0, s1)
    finally:
        s1.drop()


def suite_late(res: Result) -> None:
    """«Întârzii»: колокольчику — с именем и по праву на визит, часам — раз на нажатие и без имени."""
    t0 = datetime(2027, 1, 13, 9, 0, tzinfo=TZ)
    with Clock(t0) as clock, Server(env={**NO_KEY, **SHELL}) as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        boss.post_json("/api/settings/users", {"uid": "d2", "name": D2, "role": "medic", "doctor_id": "d2", "pin": "2222"})
        med, day = _login(s.url, "2222"), t0.date().isoformat()
        add_appt(boss, day, "11:00", "Ion Popa", "069170170", doctor="d2")
        add_appt(boss, day, "12:00", "Maria Rusu", "069170171", doctor="d3")
        own, other = (appt_id(boss, day, n) for n in ("Ion Popa", "Maria Rusu"))

        def late(c: Client) -> list:
            return [(x["title"], x["text"]) for x in _bell(c)[1]["items"] if x["id"].startswith("late:")]

        def clocks() -> list:
            _bell(boss)                       # часы читают то, что обновил опрос или сторож
            body = json.loads(Client(s.url).get("/shell/notices", {notices.HEADER: TOKEN}).body)
            return [i for i in body["items"] if i["id"].startswith("intarzie")]

        res.check("никто не предупреждал — пусто", (late(boss), clocks()), ([], []))
        said_late(s, own, 20, clinic_now())
        first = clocks()
        res.check("часам — минуты, без имени, врача и часа", [(i["title"], i["body"]) for i in first],
                  [("Pacientul întârzie", "Un pacient a apăsat „Întârzii”: vine cu ~20 min mai târziu. Îl vedeți în Panoul principal.")])
        res.ok("ярлык у часов — до двоеточия, не длиннее 16 знаков", len(first[0]["id"].split(":")[0]) <= 16, first[0]["id"])
        clock.set(t0 + timedelta(minutes=5))
        said_late(s, other, 10, clinic_now())
        second = clocks()
        res.ok("второй пациент — новый id", len(second) == 1 and second[0]["id"] != first[0]["id"], repr(second))
        res.check("директору — оба, новее выше", late(boss),
                  [("Maria Rusu întârzie ~10 min", f"Vizita de miercuri 13.01, 12:00 · {D3} — a anunțat pacientul."),
                   ("Ion Popa întârzie ~20 min", f"Vizita de miercuri 13.01, 11:00 · {D2} — a anunțat pacientul.")])
        res.check("врачу — только свой", [t for t, _ in late(med)], ["Ion Popa întârzie ~20 min"])
        boss.post_json(f"/api/schedule/appointments/{other}/late/seen?screen=panel", {"minutes": 10})
        res.check("закрыли последнего: строка ушла, о первом часы второй раз не говорят",
                  ([t for t, _ in late(boss)], clocks()), (["Ion Popa întârzie ~20 min"], []))
        boss.post_json(f"/api/schedule/appointments/{own}/move?screen=panel", {"date": day, "time": "15:00", "doctor": "d2"})
        res.check("визит перенесли — предупреждение о прежнем часе ушло", late(boss), [])


def suite_license_bell(res: Result) -> None:
    """Конец абонемента в колокольчике: в заголовке — день, один и тот же за 7 дней, за 5 и за 1."""
    until = datetime(2026, 12, 28, 12, 0, tzinfo=TZ)
    keep = notices.lic.applies, notices.lic.current
    try:
        notices.lic.applies = lambda: True
        for days in (7, 5, 2, 1):
            now = until - timedelta(days=days)
            for plan, word in (("standard", "Abonamentul"), ("trial", "Perioada de probă")):
                notices.lic.current = lambda: SimpleNamespace(  # noqa: B023 — зовётся в этом же круге
                    state=notices.lic.st.ACTIVE, valid_until=until, now=now, claim=SimpleNamespace(plan=plan))
                it = notices._license_bell(now) or {}
                res.check(f"до конца {days} дн., {plan}: заголовок с днём, без «peste 7 zile»",
                          it.get("title"), f"{word} se termină la 28.12.2026")
    finally:
        notices.lic.applies, notices.lic.current = keep


def _roles(res: Result, t0: datetime, s1: Server) -> None:
    with Clock(t0) as clock, s1 as s:
        boss = Client(s.url)
        boss.post("/admin/setup", pin1="1111", pin2="1111")
        for body in ({"uid": "d2", "name": D2, "role": "medic", "doctor_id": "d2", "pin": "2222"},
                     {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "4444"}):
            res.check(f"учётка {body['role']} заведена",
                      boss.post_json("/api/settings/users", body).msg, "ok_user")
        med, ana = _login(s.url, "2222"), _login(s.url, "4444")
        day = (clinic_now() + timedelta(days=1)).date().isoformat()
        add_appt(boss, day, "11:00", "Ion Popa", "069170170", doctor="d2")
        add_appt(boss, day, "12:00", "Maria Rusu", "069170171", doctor="d3")
        add_appt(boss, day, "13:00", "Vechi Raspuns", "069170172", doctor="d2")
        own, other, old = (appt_id(boss, day, n) for n in ("Ion Popa", "Maria Rusu", "Vechi Raspuns"))
        said = clinic_now().replace(microsecond=0) - timedelta(hours=1)
        _answer(s, own, said)
        _answer(s, other, clinic_now() - timedelta(hours=10))
        _answer(s, old, clinic_now() - timedelta(days=7, minutes=1))

        boss.post_json("/api/settings/system/check", {})
        d = _wait_bell(boss, lambda d: "update" in _kinds(d))
        res.check("директор: версия и два ответа, старше недели — нет",
                  sorted(_kinds(d)), ["cant", "cant", "update"])
        res.check("директор: три непрочитанных", d.get("unread"), 3)
        ver = next((x for x in d["items"] if x["id"].startswith("update:")), {})
        res.ok("версия в 09:00 — в колокольчике (без правила 10:00), директору — «Actualizați»",
               ver.get("id") == "update:9.9.9" and ver.get("act") == "Actualizați în Stare sistem"
               and ver.get("open") == "/admin/settings/system" and ver.get("tell") is None, repr(ver))
        tray = json.loads(Client(s.url).get("/shell/notices", {notices.HEADER: TOKEN}).body)
        res.check("…а у часов в 09:00 её нет", [i["id"] for i in tray["items"] if i["id"].startswith("update")], [])
        cant = next(x for x in d["items"] if x["title"].startswith("Ion Popa"))
        res.ok("ответ пациента: имя, день и час визита, врач, «Deschide vizita» на день журнала",
               cant["title"] == "Ion Popa nu poate veni" and "11:00" in cant["text"] and D2 in cant["text"]
               and cant["open"] == f"/admin/all?date={day}#vizita-{own}" and cant["act"] == "Deschide vizita"
               and cant["kind"] == "event", repr(cant))
        res.ok("время — записанное, ISO UTC (не «сейчас»)",
               cant["at"] == said.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               cant["at"])
        res.check("порядок: непрочитанные, новее выше",
                  [x["title"].split(" nu ")[0] if x["kind"] == "event" else "v" for x in d["items"]],
                  ["Ion Popa", "Maria Rusu", "v"] if d["items"][0]["kind"] == "event" else ["v", "Ion Popa", "Maria Rusu"])
        res.ok("подвал директора говорит, что у часов без имён", "fără nume de pacienți" in d["foot"], d["foot"])

        a = _bell(ana)[1]
        res.check("регистратура: ответы всех врачей и версия", sorted(_kinds(a)), ["cant", "cant", "update"])
        av = next(x for x in a["items"] if x["id"].startswith("update:"))
        res.ok("регистратуре версия без перехода — «Spuneți directorului»",
               av["tell"] == "Spuneți directorului" and av["act"] is None and av["open"] == "", repr(av))
        m = _bell(med)[1]
        res.check("врач: только свой пациент и версия",
                  sorted(x["title"] for x in m["items"]), ["Ion Popa nu poate veni", "Versiune nouă DentPilot 9.9.9"])
        res.ok("врачу подвал без строки о часах", "ceas" not in m["foot"], m["foot"])

        # ---- 204 и отпечаток ----
        r1, _ = _bell(boss)
        r2, _ = _bell(boss, r1.header("X-DP-Hash"))
        res.check("опрос без изменений — 204 тем же отпечатком",
                  (r2.status, r2.header("X-DP-Hash")), (204, r1.header("X-DP-Hash")))

        # ---- «прочитано» у каждого своё ----
        r = boss.post_json("/api/notices/read", {"ids": [cant["id"]]})
        d = json.loads(r.body)["data"]
        res.check("директор отметил строку — у него два непрочитанных", d["unread"], 2)
        res.ok("ответ «прочитано» несёт отпечаток: следующий опрос — 204",
               _bell(boss, r.header("X-DP-Hash"))[0].status == 204, r.header("X-DP-Hash"))
        res.ok("строка осталась, только без точки",
               any(x["id"] == cant["id"] and not x["unread"] for x in d["items"]), repr(d["items"]))
        res.check("…а у регистратуры та же строка непрочитана", _bell(ana)[1]["unread"], 3)
        mine = next(x for x in _bell(med)[1]["items"] if x["kind"] == "event")
        foreign = next(x for x in a["items"] if x["title"].startswith("Maria"))
        med.post_json("/api/notices/read", {"ids": [foreign["id"]]})
        res.check("чужую строку врач отметить не может — у него ничего не изменилось", _bell(med)[1]["unread"], 2)
        res.check("…и у директора Maria по-прежнему непрочитана",
                  next(x["unread"] for x in _bell(boss)[1]["items"] if x["id"] == foreign["id"]), True)
        res.check("тело не по форме — 422", boss.post_json("/api/notices/read", {"ids": "x"}).status, 422)
        r = ana.post_json("/api/notices/read", {"all": True})
        res.check("«Marchează toate ca citite» — ноль у регистратуры", json.loads(r.body)["data"]["unread"], 0)
        res.check("…директор свои по-прежнему видит", _bell(boss)[1]["unread"], 2)
        res.check("врач свою строку видит непрочитанной", (mine["unread"], _bell(med)[1]["unread"]), (True, 2))

        # ---- модель оболочки ----
        page = boss.get("/admin").body
        sm = shell_model(page)
        res.check("число на колокольчике с первого кадра — поле модели", sm.get("notices_unread"), 2)
        res.check("в signals ключей не прибавилось",
                  sorted(sm["signals"]), ["backup", "demo", "license", "setup", "slot", "split", "tamper"])
        res.ok("ссылки «versiune nouă» в шапке нет ни у кого",
               "update" not in sm["frame"] and "versiune nouă" not in page
               and "update" not in shell_model(ana.get("/admin").body)["frame"], repr(sorted(sm["frame"])))

        # ---- у часов — без имён ----
        clock.set(t0.replace(hour=10, minute=1))
        tray = Client(s.url).get("/shell/notices", {notices.HEADER: TOKEN}).body
        ids = [i["id"] for i in json.loads(tray)["items"]]
        res.ok("у часов в 10:01 — версия; только поводы из закрытого списка",
               any(i.startswith("update:9.9.9:") for i in ids)
               and all(i.split(":")[0] in ("update", "license", "sms", "plink", "test") for i in ids), repr(ids))
        res.ok("у часов ни имени пациента, ни часа визита",
               not any(w in tray for w in ("Ion Popa", "Maria Rusu", "11:00", "12:00")), tray[:300])

        # ---- семь дней ----
        clock.set(t0 + timedelta(days=6, hours=22))
        res.check("ответу 6 дней 23 часа — ещё в списке, ответу 7 дней 8 часов — уже нет",
                  sorted(x["title"] for x in _bell(boss)[1]["items"] if x["kind"] == "event"),
                  ["Ion Popa nu poate veni"])
        clock.set(t0 + timedelta(days=7, minutes=1))
        res.check("через 7 дней ответы ушли сами", _kinds(_bell(boss)[1]), ["update"])
        clock.set(t0.replace(hour=10, minute=2))
        unread_before = _bell(boss)[1]["unread"]
    with Clock(t0.replace(hour=10, minute=3)), Server(env={**NO_KEY, **SHELL}, dir_=s1.dir) as s2:
        boss = _login(s2.url, "1111")
        boss.post_json("/api/settings/system/check", {})
        d = _wait_bell(boss, lambda d: "update" in _kinds(d))
        res.check("«прочитано» переживает перезапуск", d.get("unread"), unread_before)

