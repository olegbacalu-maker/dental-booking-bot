"""Уведомления у часов, «мало SMS» по штукам и запуск вместе с Windows (Tauri, Т8).

Контракт — docs/dentpilot-2/tauri-contract.md § 2 («Запуск вместе с Windows»)
и § 4 («Уведомления»). Что держится здесь:
  - `GET /shell/notices` — только с токеном запуска оболочки, только с
    loopback, иначе 404 тем же телом, что у несуществующего адреса;
  - `id` детерминирован: тот же на повторном опросе, новый — только когда
    событие надо показать снова (версия, срок и порог, эпизод «мало SMS»);
  - обновление напоминает раз в сутки: день клиники в `id`, до 10:00 — ни
    слова, после установки (версия не новее) — тоже;
  - слово оболочке `DP1 notices`: один раз на новый `id`, без оболочки —
    молчание; конец проверки версии будит сторожа набора сразу;
  - строка «Notificări Windows»: состояние приходит от оболочки кодами
    (`POST /shell/notices/state`, та же дверь), слова — сервера; кнопка
    проверки и пять её исходов; вне оболочки строки нет;
  - пороги на границах: лицензия 8/7 дней и 1 день, SMS 31/30 и 11/10;
  - «мало SMS» — ОДНО правило: подсказка меню, баннер экрана SMS и
    уведомление говорят одно и то же одними словами;
  - галочка автозапуска — факт из реестра (подставной ключ HKCU прогона;
    настоящая автозагрузка разработчика не трогается).
"""
import json
import secrets
import sys
import tempfile
import pathlib
import types
from datetime import datetime, timedelta, timezone

from harness import (BOT, Client, Clock, Result, Server, TZ, _rmtree_settled,
                     clinic_now, shell_model)
import test_license_renew as lr
import test_sms as ts

sys.path.insert(0, str(BOT))

from app import update as upd  # noqa: E402
from app.core import notices, sms_loop  # noqa: E402
from app.modules.settings import autostart  # noqa: E402

TOKEN = secrets.token_hex(16)                     # 32 hex, как у оболочки
SHELL = {notices.TOKEN_ENV: TOKEN}
HDR = {notices.HEADER: TOKEN}
TS = "%Y-%m-%dT%H:%M:%SZ"


def _notices(s: Server, headers: dict | None = HDR) -> dict:
    r = Client(s.url).get("/shell/notices", headers=headers)
    return json.loads(r.body) if r.status == 200 else {"status": r.status, "body": r.body}


def _ids(data: dict, kind: str) -> list[str]:
    return [it["id"] for it in data.get("items", []) if it["id"].startswith(kind + ":")]


def _item(data: dict, kind: str) -> dict:
    return next((it for it in data.get("items", []) if it["id"].startswith(kind + ":")), {})


def _license(plan: str, issued: datetime, until: datetime, seq: int = 5,
             renew: dict | None = None) -> str:
    """Файл с подписью тестового ключа на заданные даты (льгота — 14 дней)."""
    base = lr.gen.CLAIMS["trial" if plan == "trial" else "valid"]
    claim = dict(base, seq=seq, issued_at=issued.strftime(TS), valid_until=until.strftime(TS),
                 grace_until=(until + timedelta(days=14)).strftime(TS))
    if renew is not None:
        claim["renew"] = renew
    payload = lr.gen.claim_bytes(claim)
    return lr.gen.envelope(payload, lr.gen.sign(payload, lr.gen.load_key()))


# ---------- чистые части: пороги, тексты, кто спрашивает ----------


def suite_rules(res: Result) -> None:
    """Пороги на границах и дверь маршрута — без сервера."""
    d = timedelta(days=1)
    res.check("лицензия: 8 дней — рано", notices.license_step(8 * d), 0)
    res.check("лицензия: 7 дней и 1 с — ещё рано", notices.license_step(7 * d + timedelta(seconds=1)), 0)
    res.check("лицензия: ровно 7 дней — порог 7", notices.license_step(7 * d), 7)
    res.check("лицензия: 2 дня — всё ещё порог 7", notices.license_step(2 * d), 7)
    res.check("лицензия: 1 день и 1 с — порог 7", notices.license_step(d + timedelta(seconds=1)), 7)
    res.check("лицензия: ровно 1 день — порог 1", notices.license_step(d), 1)
    res.check("лицензия: час до конца — порог 1", notices.license_step(timedelta(hours=1)), 1)

    res.check("SMS платный: 31 — хватает", sms_loop.low_limit(31, False), 0)
    res.check("SMS платный: 30 — мало (порог 30)", sms_loop.low_limit(30, False), 30)
    res.check("SMS платный: 0 — мало", sms_loop.low_limit(0, False), 30)
    res.check("SMS пробный: 11 — хватает", sms_loop.low_limit(11, True), 0)
    res.check("SMS пробный: 10 — мало (порог 10)", sms_loop.low_limit(10, True), 10)
    res.check("SMS пробный: 30 пробных — не «мало» с первой SMS", sms_loop.low_limit(30, True), 0)
    texts = [sms_loop.low_text(n, t) for n in (0, 1, 30) for t in (False, True)]
    res.ok("тексты «мало SMS» — без дней", not any("zi" in w.lower().split() or "zile" in w for w in texts),
           repr(texts))
    res.ok("0 — «s-a terminat», 30 — «Au rămas 30 SMS în pachet», пробный — «din perioada de probă»",
           "s-a terminat" in sms_loop.low_text(0, False)
           and sms_loop.low_text(30, False).startswith("Au rămas 30 SMS în pachet")
           and "din perioada de probă" in sms_loop.low_text(10, True), repr(texts))

    # Обновление — раз в сутки после UPDATE_HOUR по времени клиники (Олег 10.11).
    at = lambda h, m=0, d=10: datetime(2026, 11, d, h, m, tzinfo=TZ)  # noqa: E731
    res.check("час напоминания — 10", notices.UPDATE_HOUR, 10)
    res.check("обновление: 09:59 — рано", notices.update_day(at(9, 59)), None)
    res.check("обновление: 10:00 — день клиники", notices.update_day(at(10)), "20261110")
    res.check("обновление: 23:59 — тот же день", notices.update_day(at(23, 59)), "20261110")
    res.check("обновление: 00:30 назавтра — ещё рано, не ночью", notices.update_day(at(0, 30, 11)), None)
    res.check("обновление: 10:00 назавтра — новый день", notices.update_day(at(10, 0, 11)), "20261111")
    res.check("обновление: 08:00 UTC = 10:00 у клиники — уже пора (час по поясу клиники)",
              notices.update_day(datetime(2026, 11, 10, 8, 0, tzinfo=timezone.utc)), "20261110")
    res.check("обновление: 07:59 UTC = 09:59 у клиники — рано",
              notices.update_day(datetime(2026, 11, 10, 7, 59, tzinfo=timezone.utc)), None)
    keep_state = dict(upd.STATE)
    try:
        upd.STATE.update(latest="v9.9.9", setup_url="http://127.0.0.1:9/DentPilot.exe")
        res.check("обновление новее, 10:00 — с днём в id",
                  (notices.update_item(at(10)) or {}).get("id"), "update:9.9.9:20261110")
        res.check("обновление новее, 09:59 — молчит", notices.update_item(at(9, 59)), None)
        upd.STATE.update(latest="v" + notices.eng.APP_VERSION)
        res.check("поставлено (версия не новее) — молчит и после 10:00", notices.update_item(at(12)), None)
        # «Не показано баннером — напомнить» (поле `again`) — только поводы, которые
        # движок пометил сам: версия и лицензия. Ответ пациента и остаток SMS видны в
        # программе и без часов; пробное уведомление повторять незачем.
        upd.STATE.update(latest="v9.9.9")
        from app.core import plink_loop
        keep_cant, keep_allowed = dict(plink_loop._cant), plink_loop.allowed
        keep_want = dict(plink_loop._want)
        keep_test = dict(notices._test)
        try:
            plink_loop._cant["seq"], plink_loop.allowed = 7, (lambda: True)
            cant = plink_loop.cant_item() or {}
            plink_loop._want["seq"] = 9
            want = notices.want_item(at(12)) or {}
            res.check("«Vreau» на место у часов — номер перемены, без имени и места; ведёт в раздел мест",
                      (want.get("id"), want.get("title"), want.get("body"), want.get("open"), "again" in want),
                      ("loc:9", "Un pacient vrea un loc eliberat", "Deschideți „Locuri eliberate”.",
                       "/admin#locuri-eliberate", False))
            plink_loop._want["seq"] = 0
            res.check("«Vreau» у часов — пока стойке нечего ждать, молчит", notices.want_item(at(12)), None)
            notices.test_start(at(12))
            probe = notices.test_item(at(12)) or {}
            res.ok("поводы «Nu pot veni» и пробный нашлись (иначе проверять нечего)",
                   cant.get("id") == "plink:no:7" and probe.get("id", "").startswith("test:"), repr((cant, probe)))
            res.check("«напомнить» несёт версия; «Nu pot veni» и пробное — нет",
                      ((notices.update_item(at(12)) or {}).get("again"), "again" in cant, "again" in probe),
                      (True, False, False))
            res.ok("пробное уведомление — текст-константа: ни клиники, ни версии, ни времени в словах",
                   (probe.get("title"), probe.get("body")) == (notices.TEST_TITLE, notices.TEST_BODY)
                   and not (notices.eng.CLINIC_NAME and notices.eng.CLINIC_NAME in notices.TEST_TITLE + notices.TEST_BODY),
                   repr(probe))
        finally:
            plink_loop._cant.clear()
            plink_loop._cant.update(keep_cant)
            plink_loop._want.clear()
            plink_loop._want.update(keep_want)
            plink_loop.allowed = keep_allowed
            notices._test.clear()
            notices._test.update(keep_test)
    finally:
        upd.STATE.clear()
        upd.STATE.update(keep_state)

    def req(host: str, tok: str | None) -> object:
        return types.SimpleNamespace(client=types.SimpleNamespace(host=host),
                                     headers={notices.HEADER: tok} if tok is not None else {})

    import os
    keep = os.environ.get(notices.TOKEN_ENV)
    try:
        os.environ[notices.TOKEN_ENV] = TOKEN
        res.ok("дверь: loopback и верный токен — пускает", notices.shell_request_ok(req("127.0.0.1", TOKEN)))
        res.ok("дверь: ::1 и ::ffff:127.0.0.1 — тоже этот ПК",
               notices.shell_request_ok(req("::1", TOKEN)) and notices.shell_request_ok(req("::ffff:127.0.0.1", TOKEN)))
        res.ok("дверь: адрес из сети клиники с верным токеном — нет",
               not notices.shell_request_ok(req("192.168.1.5", TOKEN)))
        res.ok("дверь: пустой пир — нет", not notices.shell_request_ok(req("", TOKEN)))
        res.ok("дверь: чужой токен той же длины — нет",
               not notices.shell_request_ok(req("127.0.0.1", secrets.token_hex(16))))
        res.ok("дверь: без заголовка — нет", not notices.shell_request_ok(req("127.0.0.1", None)))
        os.environ[notices.TOKEN_ENV] = "1"
        res.ok("дверь: короткий «токен» из чужих рук — не токен",
               not notices.shell_request_ok(req("127.0.0.1", "1")))
        os.environ.pop(notices.TOKEN_ENV)
        res.ok("дверь: без токена запуска — нет", not notices.shell_request_ok(req("127.0.0.1", "")))
    finally:
        if keep is None:
            os.environ.pop(notices.TOKEN_ENV, None)
        else:
            os.environ[notices.TOKEN_ENV] = keep


# ---------- маршрут и обновление ----------


def suite_route(res: Result) -> None:
    """404 без токена, с чужим, без оболочки; ответ без сессии; обновление —
    раз в сутки после 10:00 (часы прогона: набор не зависит от того, в
    котором часу его гоняют)."""
    t0 = datetime(2026, 11, 10, 9, 59, tzinfo=TZ)
    with Clock(t0) as clock,             Server(env={**SHELL, "DENTART_FAKE_UPDATE_URL": "http://127.0.0.1:9/DentPilot.exe"}) as s:
        nope = Client(s.url).get("/shell/nope")
        for label, headers in (("без заголовка", None), ("с чужим токеном", {notices.HEADER: secrets.token_hex(16)}),
                               ("с пустым", {notices.HEADER: ""})):
            r = Client(s.url).get("/shell/notices", headers=headers)
            res.ok(f"{label} — 404 тем же телом, что у несуществующего адреса",
                   r.status == 404 and r.body == nope.body, f"{r.status} {r.body[:80]}")
        r = Client(s.url).get("/shell/notices", headers=HDR)
        res.ok("верный токен без входа — 200, конверт v1, пусто, без кэша",
               r.status == 200 and json.loads(r.body) == {"v": 1, "items": []}
               and "no-store" in r.header("cache-control"), f"{r.status} {r.body[:200]}")
        c = Client(s.url).login()
        c.post_json("/api/settings/system/check", {})
        res.check("обновление есть, но 09:59 — молчит (не будить ночью)", _ids(_notices(s), "update"), [])
        clock.set(t0.replace(hour=10, minute=0))
        data = _notices(s)
        it = _item(data, "update")
        res.check("обновление: 10:00 — id по версии и дню клиники", it.get("id"), "update:9.9.9:20261110")
        res.ok("обновление: текст с версией и экраном, клик — Stare sistem",
               it.get("body") == "DentPilot 9.9.9 este gata — actualizați în Setări › Stare sistem."
               and it.get("open") == "/admin/settings/system" and it.get("title"), repr(it))
        res.check("повторный опрос — тот же id", _ids(_notices(s), "update"), ["update:9.9.9:20261110"])
        clock.set(t0.replace(hour=23, minute=50))
        res.check("в 23:50 того же дня — тот же id, второй раз не показывается",
                  _ids(_notices(s), "update"), ["update:9.9.9:20261110"])
        clock.set(t0 + timedelta(days=1))
        res.check("назавтра в 09:59 — молчит", _ids(_notices(s), "update"), [])
        clock.set(t0 + timedelta(days=1, minutes=1))
        res.check("назавтра в 10:00 — новый id: оболочка покажет снова",
                  _ids(_notices(s), "update"), ["update:9.9.9:20261111"])
        res.ok("ни слова о пациентах: только три вида", all(i["id"].split(":")[0] in ("update", "license", "sms")
                                                            for i in data["items"]), repr(data))
    with Server() as s:
        res.check("без токена запуска (сервер, браузер) — 404 и с заголовком",
                  Client(s.url).get("/shell/notices", headers=HDR).status, 404)


# ---------- слово оболочке ----------


def _said(out) -> list[dict]:
    return [json.loads(ln[4:]) for ln in out.getvalue().splitlines()]


def suite_word(res: Result) -> None:
    """Слово `DP1 notices` (контракт § 2): уходит, когда в наборе появился
    новый `id`, и только тогда; без оболочки движок молчит; конец проверки
    версии будит сторожа сразу, не дожидаясь его минуты."""
    import asyncio
    import io
    import os
    import threading

    from app import sidecar

    word = [{"v": 1, "event": "notices"}]
    fake = {"item": None}
    keep = {"link": sidecar._LINK, "state": dict(upd.STATE), "told": notices._told,
            "hooks": list(upd._AFTER_CHECK), "sms_item": notices.sms_item,
            "watch": (notices._task, notices._loop, notices._wake),
            "from_server": upd._from_server, "schedule": upd._schedule, "channel": upd.channel,
            "env": os.environ.get("DENTART_FAKE_UPDATE_URL")}
    t0 = datetime(2026, 11, 10, 9, 59, tzinfo=TZ)
    try:
        notices.sms_item = lambda now=None: fake["item"]
        with Clock(t0) as clock:
            upd.STATE.update(latest="v9.9.9", setup_url="http://127.0.0.1:9/DentPilot-Setup-9.9.9.zip")
            clock.set(t0.replace(hour=10, minute=0))
            sidecar._LINK, notices._told = None, frozenset()
            res.ok("в 10:00 в наборе есть обновление (иначе проверять нечего)",
                   _ids(notices.items(clinic_now()), "update") == ["update:9.9.9:20261110"],
                   repr(notices.items(clinic_now())))
            res.check("без оболочки (сервер, прогон): набор пополнился — молчит и не падает",
                      notices.announce(clinic_now()), False)

            out = io.StringIO()
            sidecar._LINK, notices._told = sidecar.Link(out), frozenset()
            clock.set(t0)
            res.ok("09:59, набор пуст — молчит", notices.announce(clinic_now()) is False and _said(out) == [],
                   out.getvalue())
            clock.set(t0.replace(hour=10, minute=0))
            res.ok("10:00, появилось обновление — слово ушло",
                   notices.announce(clinic_now()) is True and _said(out) == word, out.getvalue())
            res.ok("слово без полей: содержание отдаёт только маршрут под токеном",
                   out.getvalue() == 'DP1 {"v":1,"event":"notices"}\n', repr(out.getvalue()))
            res.ok("следующий проход, набор тот же — молчит: слово ушло один раз",
                   notices.announce(clinic_now()) is False and _said(out) == word, out.getvalue())
            clock.set(t0.replace(hour=23, minute=50))
            res.ok("в 23:50 того же дня — молчит", notices.announce(clinic_now()) is False and len(_said(out)) == 1,
                   out.getvalue())
            clock.set(t0 + timedelta(days=1))
            res.ok("назавтра в 09:59 id пропал — не повод для слова",
                   notices.announce(clinic_now()) is False and len(_said(out)) == 1, out.getvalue())
            fake["item"] = {"id": "sms:30:e1", "title": "SMS", "body": "", "open": "/admin/settings/sms"}
            clock.set(t0 + timedelta(days=1, minutes=1))
            res.ok("назавтра в 10:00 новый id, и заодно «мало SMS»: два повода — одно слово",
                   notices.announce(clinic_now()) is True and _said(out) == word * 2, out.getvalue())
            upd.STATE.update(latest="v" + notices.eng.APP_VERSION)
            fake["item"] = None
            res.ok("обновили и пополнили (набор опустел) — молчит",
                   notices.announce(clinic_now()) is False and len(_said(out)) == 2, out.getvalue())

        # Сторож в цикле событий: тик и крючок проверки версии из чужого потока.
        async def wait_words(out, n: int, budget: float = 3.0) -> int:
            for _ in range(int(budget / 0.02)):
                if len(_said(out)) >= n:
                    break
                await asyncio.sleep(0.02)
            return len(_said(out))

        async def stop_watch() -> None:
            task = notices._task
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            notices._task = None

        async def run() -> None:
            sidecar._LINK, notices._told, notices._task = None, frozenset(), None
            before = list(upd._AFTER_CHECK)
            notices.watch_async(every=0.05)
            res.ok("без оболочки сторож не заводится и на проверку версии не подписан",
                   notices._task is None and upd._AFTER_CHECK == before, repr(upd._AFTER_CHECK))

            out = io.StringIO()
            sidecar._LINK, notices._told = sidecar.Link(out), frozenset()
            fake["item"] = None
            notices.watch_async(every=0.05)
            await asyncio.sleep(0.3)
            res.check("сторож идёт, набор пуст — за шесть проходов ни слова", _said(out), [])
            fake["item"] = {"id": "sms:30:e2", "title": "SMS", "body": "", "open": "/admin/settings/sms"}
            res.check("появился id — слово приносит ближайший проход", await wait_words(out, 1), 1)
            await asyncio.sleep(0.3)
            res.check("ещё шесть проходов с тем же набором — слово одно", len(_said(out)), 1)
            await stop_watch()

            # тик далеко (час): слово может прийти только по крючку проверки версии
            out = io.StringIO()
            sidecar._LINK, notices._told = sidecar.Link(out), frozenset()
            fake["item"] = None
            notices.watch_async(every=3600)
            await asyncio.sleep(0.1)
            res.ok("сторож подписан на конец проверки версии", notices.poke in upd._AFTER_CHECK,
                   repr(upd._AFTER_CHECK))
            fake["item"] = {"id": "sms:30:e3", "title": "SMS", "body": "", "open": "/admin/settings/sms"}
            os.environ["DENTART_FAKE_UPDATE_URL"] = "http://127.0.0.1:9/DentPilot-Setup-9.9.9.zip"
            threading.Thread(target=upd._check, daemon=True).start()
            res.check("проверка версии закончилась (подставная) — слово сразу, без ожидания тика",
                      await wait_words(out, 1), 1)
            os.environ.pop("DENTART_FAKE_UPDATE_URL", None)
            upd._from_server = lambda ch: {"tag": "v" + notices.eng.APP_VERSION, "url": "", "prerelease": False,
                                           "setup_url": "", "setup_size": 0, "setup_digest": ""}
            upd._schedule = lambda delay: None
            upd.channel = lambda: "stable"
            fake["item"] = {"id": "sms:30:e4", "title": "SMS", "body": "", "open": "/admin/settings/sms"}
            threading.Thread(target=upd._check, daemon=True).start()
            res.check("проверка версии закончилась (ответил сервер) — слово сразу",
                      await wait_words(out, 2), 2)
            threading.Thread(target=upd._check, daemon=True).start()
            await asyncio.sleep(0.3)
            res.check("ещё одна проверка, набор тот же — молчит", len(_said(out)), 2)
            await stop_watch()

        asyncio.run(run())
        res.ok("крючок после остановки цикла программу не роняет", notices.poke() is None, "")
    finally:
        sidecar._LINK, notices._told, notices.sms_item = keep["link"], keep["told"], keep["sms_item"]
        notices._task, notices._loop, notices._wake = keep["watch"]
        upd._AFTER_CHECK[:] = keep["hooks"]
        upd._from_server, upd._schedule, upd.channel = keep["from_server"], keep["schedule"], keep["channel"]
        upd.STATE.clear()
        upd.STATE.update(keep["state"])
        if keep["env"] is None:
            os.environ.pop("DENTART_FAKE_UPDATE_URL", None)
        else:
            os.environ["DENTART_FAKE_UPDATE_URL"] = keep["env"]


# ---------- строка «Notificări Windows» ----------


def _state(s: Server, body, headers: dict | None = HDR):
    return Client(s.url).post_json("/shell/notices/state", body, headers=headers)


def suite_windows(res: Result) -> None:
    """Оболочка сообщает коды — экран Stare sistem получает слова. Кнопка
    «Trimite o notificare de test»: пункт в `/shell/notices`, «ещё ждём», исход
    словами и временем сервера. Вне оболочки строки нет; режим чтения кнопку
    не закрывает."""
    t0 = datetime(2026, 11, 28, 15, 4, tzinfo=TZ)
    with Clock(t0) as clock, Server(env={**SHELL, "DENTART_FAKE_UPDATE_URL": "http://127.0.0.1:9/x.zip"}) as s:
        c = Client(s.url).login()
        row = lambda: ts._j(c.get("/api/settings/system"))["data"]["notices"]  # noqa: E731

        nope = Client(s.url).post_json("/shell/nope", {})
        for label, headers in (("без заголовка", None), ("с чужим токеном", {notices.HEADER: secrets.token_hex(16)})):
            r = _state(s, {"v": 1, "state": "off", "why": "app"}, headers)
            res.ok(f"состояние {label} — 404 тем же телом, что у несуществующего адреса",
                   r.status == 404 and r.body == nope.body, f"{r.status} {r.body[:80]}")
        got = row()
        res.ok("оболочка ещё ничего не сказала (и чужой её не подменил) — «necunoscut», серым, с советом проверить",
               got["state"] == "unknown" and got["tone"] == "mute" and got["icon"] == "info"
               and got["text"] == "necunoscut — Windows nu a răspuns" and "notificare de test" in got["sub"]
               and got["settings"] is False and got["test"] is None, repr(got))
        r = Client(s.url).post("/shell/notices/state", headers=HDR)
        res.check("не JSON — 422, состояние прежнее", (r.status, row()["state"]), (422, "unknown"))
        res.check("чужая версия конверта — 422", _state(s, {"v": 2, "state": "on"}).status, 422)

        r = _state(s, {"v": 1, "state": "on", "why": "", "centre": True, "shown": []})
        res.ok("состояние принято: 200, конверт v1, без кэша",
               r.status == 200 and json.loads(r.body) == {"v": 1} and "no-store" in r.header("cache-control"),
               f"{r.status} {r.body[:80]}")
        got = row()
        res.ok("включены: зелёная галочка, «pornite — notificările apar lângă ceas», поводы одной фразой",
               got["state"] == "on" and got["tone"] == "ok" and got["icon"] == "check"
               and got["text"] == "pornite — notificările apar lângă ceas" and "o versiune nouă" in got["sub"]
               and "„Nu pot veni”" in got["sub"] and got["settings"] is False, repr(got))

        want = (("off", "app", "oprite pentru DentPilot în setările Windows",
                 "Setări Windows › Sistem › Notificări › DentPilot", True),
                ("off", "system", "oprite în Windows pentru toate programele", "Setări Windows › Sistem › Notificări", True),
                ("off", "policy", "oprite de administratorul calculatorului", "regulă a calculatorului", False),
                ("off", "no_passport", "indisponibile — lipsește scurtătura DentPilot din meniul Start",
                 "Reinstalați DentPilot", False),
                ("quiet", "fullscreen", "acum fără banner — fereastra programului este pe tot ecranul",
                 "centrul de notificări Windows", False),
                ("quiet", "dnd", "acum fără banner — în Windows este pornit „Nu deranjați”", "Opriți „Nu deranjați”", True),
                ("quiet", "banners", "fără banner — bannerele DentPilot sunt oprite în setările Windows",
                 "Porniți bannerele", True))
        for state, why, text, sub, button in want:
            _state(s, {"v": 1, "state": state, "why": why, "centre": True})
            got = row()
            res.ok(f"{state}/{why}: «{text}», жёлтым, кнопка «Deschide setările Windows» — {button}",
                   (got["state"], got["why"], got["text"], got["tone"], got["icon"], got["settings"])
                   == (state, why, text, "warn", "excl", button) and sub in got["sub"], repr(got))
        _state(s, {"v": 1, "state": "quiet", "why": "banners", "centre": False})
        got = row()
        res.ok("сняты обе галочки — сказано, что уведомлений не видно нигде",
               got["text"].startswith("nu se văd — bannerele și centrul de notificări")
               and "nici pe ecran, nici în centrul de notificări" in got["sub"] and got["settings"], repr(got))
        for label, body in (("незнакомое состояние", {"v": 1, "state": "sleeping"}),
                            ("незнакомая причина", {"v": 1, "state": "quiet", "why": "moon"}),
                            ("причина без состояния", {"v": 1, "state": "off"})):
            res.ok(f"{label} — принято (200) и честно «не знаем»",
                   _state(s, body).status == 200 and row()["state"] == "unknown", repr(row()))

        # ---- кнопка проверки ----
        res.check("проверка без входа — 401", Client(s.url).post_json("/api/settings/notices/test", {}).status, 401)
        _state(s, {"v": 1, "state": "on", "why": "", "centre": True})
        clock.set(t0)
        r = c.post_json("/api/settings/notices/test", {})
        t = ts._j(r)["data"]["notices"]["test"]
        res.ok("нажали: ответ — свежая модель, «ещё ждём»",
               r.status == 200 and t == {"state": "wait", "tone": "mute", "icon": "clock", "pending": True,
                                         "lead": "Se așteaptă răspunsul Windows…", "text": ""}, repr(t))
        items = _notices(s)["items"]
        it = _item(_notices(s), "test")
        res.ok("пробное уведомление — пункт для оболочки: id test:<время>, текст-константа без клиники и пациентов",
               it.get("id") == "test:20261128T150400-1" and it.get("title") == notices.TEST_TITLE
               and it.get("body") == notices.TEST_BODY and "again" not in it, repr(items))
        res.check("повторный опрос — тот же пункт (один показ)", _ids(_notices(s), "test"), [it.get("id")])
        clock.set(t0 + timedelta(seconds=40))
        res.check("40 с без ответа — всё ещё ждём", row()["test"]["state"], "wait")
        clock.set(t0 + timedelta(seconds=9))
        _state(s, {"v": 1, "state": "on", "why": "", "centre": True,
                   "shown": [{"id": "update:9.9.9:20261128", "result": "banner", "why": ""},
                             {"id": it.get("id"), "result": "banner", "why": ""}]})
        t = row()["test"]
        res.ok("оболочка сказала «баннер был» — «Windows a afișat notificarea lângă ceas — la 15:04», зелёным",
               (t["state"], t["tone"], t["icon"], t["pending"]) == ("banner", "ok", "check", False)
               and t["lead"] == "Windows a afișat notificarea" and t["text"] == "lângă ceas — la 15:04.", repr(t))
        res.check("исход назван — пробного пункта в ответе оболочке больше нет", _ids(_notices(s), "test"), [])

        def tried(result: str, why: str = "", state: dict | None = None) -> dict:
            """Новая проверка в 15:10 и её исход от оболочки."""
            clock.set(t0.replace(minute=10))
            c.post_json("/api/settings/notices/test", {})
            tid = _item(_notices(s), "test").get("id")
            _state(s, {"v": 1, "state": "on", "why": "", "centre": True, **(state or {}),
                       "shown": [{"id": tid, "result": result, "why": why}]})
            return row()["test"]

        t = tried("quiet", "fullscreen", {"state": "quiet", "why": "fullscreen"})
        res.ok("баннера не было (окно во весь экран): «Trimisă la 15:10, dar fără banner» и причина",
               (t["state"], t["tone"], t["pending"]) == ("quiet", "warn", False)
               and t["lead"] == "Trimisă la 15:10, dar fără banner"
               and t["text"] == "— fereastra programului este pe tot ecranul. O găsiți în centrul de notificări Windows.",
               repr(t))
        t = tried("quiet", "dnd")
        res.ok("баннера не было («Nu deranjați») — своя причина", "„Nu deranjați”" in t["text"], repr(t))
        t = tried("quiet", "")
        res.check("баннера не было, причина неизвестна — без выдуманной причины",
                  t["text"], "O găsiți în centrul de notificări Windows.")
        t = tried("quiet", "banners", {"state": "quiet", "why": "banners", "centre": False})
        res.ok("сняты обе галочки — «nu a afișat-o nicăieri», в центр не отсылаем",
               "nicăieri" in t["lead"] and "centrul de notificări Windows." not in t["text"], repr(t))
        t = tried("off", "app", {"state": "off", "why": "app"})
        res.ok("Windows не приняла: «Windows nu a primit notificarea — notificările DentPilot sunt oprite…»",
               (t["state"], t["tone"]) == ("off", "warn") and t["lead"] == "Windows nu a primit notificarea"
               and t["text"] == "— notificările DentPilot sunt oprite. Porniți-le și încercați din nou.", repr(t))
        t = tried("failed")
        res.ok("сбой Windows — сказан сбой, а не «выключены»",
               t["state"] == "failed" and t["lead"] == "Notificarea nu a putut fi afișată", repr(t))
        t = tried("lost")
        res.check("Windows молчит минуту — «nu a confirmat afișarea»", t["lead"], "Windows nu a confirmat afișarea")
        t = tried("teleported")
        res.check("незнакомый исход пропущен — ждём дальше", t["state"], "wait")
        clock.set(t0.replace(minute=10) + timedelta(seconds=91))
        t = row()["test"]
        res.ok("ответа нет полторы минуты — «не подтвердила», и пункт оболочке снят",
               t["state"] == "lost" and not t["pending"] and _ids(_notices(s), "test") == [], repr(t))
        clock.set(t0.replace(minute=10) + timedelta(minutes=10, seconds=1))
        res.check("через десять минут ответ проверки с экрана уходит", row()["test"], None)

        clock.set(t0)
        c.post_json("/api/settings/system/check", {})
        got = _notices(s)
        res.ok("версия просит «напомнить, если баннера не было», пробное уведомление — нет",
               _item(got, "update").get("again") is True and _ids(got, "test") and "again" not in _item(got, "test"),
               repr(got))

    with Server() as s:
        c = Client(s.url).login()
        res.check("без оболочки: строки нет", ts._j(c.get("/api/settings/system"))["data"]["notices"], None)
        res.check("без оболочки: дверь состояния — 404 и с заголовком",
                  _state(s, {"v": 1, "state": "on"}).status, 404)
        res.check("без оболочки: кнопки проверки нет — 404",
                  c.post_json("/api/settings/notices/test", {}).status, 404)

    # Режим чтения: о конце абонемента программа говорит и у часов — проверить,
    # дойдёт ли это, директор вправе и с просроченным файлом.
    fix = pathlib.Path(lr.__file__).resolve().parent / "fixtures" / "license"
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_notice_ro_"))
    try:
        (d / "license.json").write_bytes((fix / "expired.json").read_bytes())
        with Server(dir_=d, env={"DENTART_LICENSE_KEYS": str(fix / "test-key.json"), **SHELL}) as s:
            c = Client(s.url).login()
            res.check("режим чтения стоит: запись отказывает 423", c.post_json("/api/patients", {}).status, 423)
            r = c.post_json("/api/settings/notices/test", {})
            res.ok("режим чтения: кнопка проверки работает — 200 и «ещё ждём»",
                   r.status == 200 and ts._j(r)["data"]["notices"]["test"]["pending"] is True, f"{r.status} {r.body[:160]}")
            res.check("режим чтения: оболочка сообщает состояние — 200",
                      _state(s, {"v": 1, "state": "on", "why": "", "centre": True}).status, 200)
    finally:
        _rmtree_settled(d)


# ---------- лицензия ----------


def suite_license(res: Result) -> None:
    """За 7 и за 1 день до конца; продлилась — молчит; пробный — своими словами."""
    t0 = datetime(2026, 11, 2, 10, 0, tzinfo=TZ)
    until = (t0 + timedelta(days=8)).astimezone(timezone.utc)
    stamp = until.strftime("%Y%m%dT%H%M%SZ")
    day = until.astimezone(TZ).strftime("%d.%m.%Y")
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_notice_lic_"))
    try:
        (d / "license.json").write_text(_license("standard", t0 - timedelta(days=40), until),
                                        encoding="utf-8")
        with Clock(t0) as clock:
            with Server(dir_=d, env={**ts.KEY_ENV, **SHELL}) as s:
                res.check("8 дней до конца — молчит", _ids(_notices(s), "license"), [])
                clock.set(until - timedelta(days=7))
                it = _item(_notices(s), "license")
                res.check("ровно 7 дней — порог 7", it.get("id"), f"license:{stamp}:7")
                res.check("лицензия просит напомнить, если баннера не было", it.get("again"), True)
                res.ok("текст: дата конца и куда идти, клик — Licența",
                       it.get("title") == "Abonamentul se termină" and day in it.get("body", "")
                       and "Setări › Licența" in it.get("body", "") and it.get("open") == "/admin/license",
                       repr(it))
                clock.set(until - timedelta(days=1, minutes=5))
                res.check("1 день и 5 минут — тот же id, повторно не показывается",
                          _ids(_notices(s), "license"), [f"license:{stamp}:7"])
                clock.set(until - timedelta(days=1))
                res.check("ровно 1 день — порог 1, новый id", _ids(_notices(s), "license"), [f"license:{stamp}:1"])
                c = Client(s.url).login()
                later = until + timedelta(days=365)
                r = c.post("/admin/license", text=_license("standard", until - timedelta(days=2), later, seq=6),
                           terms="1")
                res.check("новый файл принят", r.msg, "license_ok")
                res.check("продлилась — молчит", _ids(_notices(s), "license"), [])
        trial_until = (t0 + timedelta(days=1)).astimezone(timezone.utc)
        d2 = pathlib.Path(tempfile.mkdtemp(prefix="dp_notice_trial_"))
        try:
            (d2 / "license.json").write_text(_license("trial", t0 - timedelta(days=13), trial_until),
                                             encoding="utf-8")
            with Clock(t0):
                with Server(dir_=d2, env={**ts.KEY_ENV, **SHELL}) as s:
                    it = _item(_notices(s), "license")
                    res.ok("пробный за день до конца: «Perioada de probă», активировать в Licența",
                           it.get("id", "").endswith(":1") and it.get("title") == "Perioada de probă se termină"
                           and "activați abonamentul în Setări › Licența" in it.get("body", ""), repr(it))
        finally:
            _rmtree_settled(d2)
    finally:
        _rmtree_settled(d)


# ---------- «мало SMS»: одно правило на меню, экран и часы ----------


def _three(c: Client, s: Server) -> tuple[dict | None, str, dict]:
    """(low экрана SMS, подсказка пункта меню, уведомление) — три места одного правила."""
    data = ts._j(c.get("/api/settings/sms"))["data"]
    item = next((i for i in shell_model(c.get("/admin").body)["nav"]["sync"] if i["key"] == "sms"), {})
    return data["low"], item.get("alert", ""), _item(_notices(s), "sms")


def _balance(c: Client, stand, n: int) -> None:
    stand.account["balance"] = n
    c.post_json("/api/settings/sms/refresh", {})


def suite_sms(res: Result) -> None:
    """Платный 31/30, пополнение — новый эпизод; пробный 11/10."""
    stand = ts.Stand()
    renew = {"url": stand.url, "token": ts.TOKEN}
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_notice_sms_"))
    t0 = ts._at(2026, 11, 6, 9, 0)
    try:
        ts._clinic_weekdays(d)
        (d / "license.json").write_text(lr._file(5, renew), encoding="utf-8")
        with Clock(t0) as clock:
            with Server(dir_=d, env={**ts.KEY_ENV, **ts.TICK, **SHELL}) as s:
                c = Client(s.url).login()
                ts._wait(lambda: ts._j(c.get("/api/settings/sms"))["data"].get("active"))
                _balance(c, stand, 31)
                low, alert, it = _three(c, s)
                res.ok("31 платных — ни баннера, ни треугольника, ни уведомления",
                       low is None and not alert and not it, repr((low, alert, it)))
                _balance(c, stand, 30)
                low, alert, it = _three(c, s)
                res.ok("30 платных — экран: порог 30, «Au rămas 30 SMS în pachet»",
                       low is not None and low["limit"] == 30 and low["left"] == 30 and not low["trial"]
                       and low["text"].startswith("Au rămas 30 SMS în pachet"), repr(low))
                res.ok("одно правило: меню, экран и часы — одни слова",
                       low is not None and alert == f"{low['title']}. {low['text']}"
                       and it.get("title") == low["title"] and it.get("body") == low["text"]
                       and it.get("open") == "/admin/settings/sms", repr((alert, it)))
                first = it.get("id", "")
                res.ok("id — порог и эпизод", first.startswith("sms:30:") and len(first) > len("sms:30:"), first)
                res.ok("«мало SMS» напомнить не просит: его держит треугольник в меню", "again" not in it, repr(it))
                res.check("повторный опрос — тот же id", _item(_notices(s), "sms").get("id"), first)
                clock.set(t0 + timedelta(hours=1))
                _balance(c, stand, 29)
                res.check("ниже в том же эпизоде — тот же id", _item(_notices(s), "sms").get("id"), first)
                _balance(c, stand, 130)
                low, alert, it = _three(c, s)
                res.ok("пополнили — молчат все три", low is None and not alert and not it, repr((low, alert, it)))
                clock.set(t0 + timedelta(hours=2))
                _balance(c, stand, 0)
                low, alert, it = _three(c, s)
                res.ok("снова у порога после пополнения — новый эпизод, новый id",
                       it.get("id", "").startswith("sms:30:") and it.get("id") != first, repr((first, it)))
                res.ok("0 — «s-a terminat» во всех трёх",
                       low is not None and "s-a terminat" in low["text"] and "s-a terminat" in alert
                       and "s-a terminat" in it.get("body", ""), repr((low, alert)))
                # кнопка «SMS» в Rechemări (30.10) — тоже SMS: пока её галочка стоит
                # (умолчание), пакет активен и «мало» видно; снята и она — пакет не работает
                c.post_json("/api/settings/sms", {"day_before": {"on": False}, "same_day": {"on": False}})
                low, alert, it = _three(c, s)
                res.ok("события выключены, галочка Rechemări стоит — пакет активен, «мало» видно",
                       low is not None and bool(alert), repr((low, alert)))
                c.post_json("/api/settings/sms", {"day_before": {"on": False}, "same_day": {"on": False},
                                                  "recall": {"on": False}})
                low, alert, it = _three(c, s)
                res.ok("события и галочка Rechemări выключены (пакет не работает) — не «мало»",
                       low is None and not alert and not it, repr((low, alert, it)))
        d2 = pathlib.Path(tempfile.mkdtemp(prefix="dp_notice_smstrial_"))
        try:
            ts._clinic_weekdays(d2)
            now = datetime.now(timezone.utc).replace(microsecond=0)
            (d2 / "license.json").write_text(
                _license("trial", now - timedelta(days=3), now + timedelta(days=11), renew=renew),
                encoding="utf-8")
            with Server(dir_=d2, env={**ts.KEY_ENV, **ts.TICK, **SHELL}) as s:
                c = Client(s.url).login()
                ts._wait(lambda: ts._j(c.get("/api/settings/sms"))["data"].get("active"))
                _balance(c, stand, 11)
                low, alert, it = _three(c, s)
                res.ok("пробный: 11 — хватает", low is None and not alert and not it, repr((low, alert, it)))
                _balance(c, stand, 10)
                low, alert, it = _three(c, s)
                res.ok("пробный: 10 — порог 10, «din perioada de probă», id sms:10:…",
                       low is not None and low["limit"] == 10 and low["trial"]
                       and "din perioada de probă" in low["text"] and it.get("id", "").startswith("sms:10:")
                       and it.get("body") == low["text"] and alert == f"{low['title']}. {low['text']}",
                       repr((low, it)))
        finally:
            _rmtree_settled(d2)
    finally:
        stand.close()
        _rmtree_settled(d)


# ---------- запуск вместе с Windows ----------


def _reg_read(key: str, name: str) -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return str(winreg.QueryValueEx(k, name)[0])
    except OSError:
        return None


def _reg_drop(key: str) -> None:
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    except OSError:
        pass


def suite_autostart(res: Result) -> None:
    """Галочка — факт реестра; только в режиме движка; подсказка при сети."""
    if sys.platform != "win32":
        res.ok("не Windows — реестр не проверяется", True, "")
        return
    import winreg
    key = rf"Software\DentPilotTest\Run-{secrets.token_hex(4)}"
    real = _reg_read(autostart.RUN_KEY, autostart.VALUE)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_autostart_"))
    exe = tmp / "DentPilot.exe"
    exe.write_bytes(b"MZ")
    env = {"DENTART_SHELL": "tauri", autostart.KEY_ENV: key, autostart.EXE_ENV: str(exe)}
    want = f'"{exe}" --tray'
    try:
        with Server(env=env) as s:
            c = Client(s.url).login()
            sysd = lambda: ts._j(c.get("/api/settings/system"))["data"]  # noqa: E731
            res.check("режим движка, значения нет — галочка снята, без подсказки",
                      sysd()["autostart"], {"on": False, "other": "", "hint": ""})
            r = c.post_json("/api/settings/autostart", {"on": True})
            res.ok("включить — ok_set, свежая модель: on", r.msg == "ok_set" and ts._j(r)["data"]["autostart"]["on"],
                   r.body[:300])
            res.check("в реестре — «<BASE>\\DentPilot.exe» --tray", _reg_read(key, autostart.VALUE), want)
            res.check("не булево — 422 bad_set", c.post_json("/api/settings/autostart", {"on": "da"}).msg, "bad_set")
            r = c.post_json("/api/settings/autostart", {"on": False})
            res.ok("снять — значение убрано", not ts._j(r)["data"]["autostart"]["on"]
                   and _reg_read(key, autostart.VALUE) is None, r.body[:300])
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, autostart.VALUE, 0, winreg.REG_SZ, r'"D:\Vechi\DentPilot.exe" --tray')
            st = sysd()["autostart"]
            res.ok("значение ведёт к другому exe — снята, и он назван",
                   not st["on"] and r"D:\Vechi\DentPilot.exe" in st["other"], repr(st))
            c.post_json("/api/settings/autostart", {"on": True})
            res.check("включение переписывает на этот exe", _reg_read(key, autostart.VALUE), want)
            res.ok("галочку сняли мимо программы (Диспетчер задач) — экран видит факт",
                   (_reg_drop(key) or True) and sysd()["autostart"]["on"] is False)
        with Server(env={**env, "DENTART_LAN": "1"}) as s:
            c = Client(s.url).login()
            st = ts._j(c.get("/api/settings/system"))["data"]["autostart"]
            res.check("доступ из сети и галочка снята — подсказка включить", st["hint"], autostart.LAN_HINT)
            c.post_json("/api/settings/autostart", {"on": True})
            st = ts._j(c.get("/api/settings/system"))["data"]["autostart"]
            res.ok("включили — подсказки нет", st["on"] and st["hint"] == "", repr(st))
        env_no = {autostart.KEY_ENV: key, autostart.EXE_ENV: str(exe), "DENTART_SHELL": ""}
        with Server(env=env_no) as s:
            c = Client(s.url).login()
            res.check("не режим движка (сервер, исходники) — строки нет",
                      ts._j(c.get("/api/settings/system"))["data"]["autostart"], None)
            res.check("и маршрута нет — 404", c.post_json("/api/settings/autostart", {"on": False}).status, 404)
        with Server(env={"DENTART_SHELL": "tauri", autostart.EXE_ENV: str(exe), autostart.KEY_ENV: ""}) as s:
            c = Client(s.url).login()
            res.check("из исходников без подставного ключа — строки нет (настоящий Run не тронуть)",
                      ts._j(c.get("/api/settings/system"))["data"]["autostart"], None)
        res.check("настоящая автозагрузка разработчика не тронута",
                  _reg_read(autostart.RUN_KEY, autostart.VALUE), real)
    finally:
        _reg_drop(key)
        _reg_drop(r"Software\DentPilotTest")
        _rmtree_settled(tmp)
