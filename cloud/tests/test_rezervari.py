"""Посылки брони: приём и повторы, порядок у программы, ответы, сроки, уведомления одному телефону, замок, журнал."""
import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import config, jobs, phones, plicuri, push, rezervari  # noqa: E402
from test_branches import _sql  # noqa: E402
from test_catalog import NOW, _mem, _row, _switched  # noqa: E402
from test_cereri import CT, ENC, K1, K2, KINDS, PC1, PC2, _id, _open, _post, _prog  # noqa: E402
from test_lock import _quiet, waits  # noqa: E402
from test_patient import _dump  # noqa: E402
from test_phones import b64, code_of, link, link_http, om_nou, on, ready, switched, take  # noqa: E402
from test_push import Stand, _decrypt, _phone, _sub_json, _wire  # noqa: E402
from test_pwa import IPHONE  # noqa: E402

BODY = b64(b"\x09" * 272)       # 256 байт с меткой
REPLY = b64(b"\x0a" * 272)
DAY = timedelta(days=1)
TICK = timedelta(seconds=1)


def parcel(n: int, **over) -> dict:
    return {"id": _id(n), "kid": K1["kid"], "enc": ENC, "ct": BODY, **over}


def send(con, secret: str, n: int = 1, now=NOW, **over) -> str:
    body = parcel(n, **over)
    got = rezervari.early(body) or rezervari.submit(con, secret, body, now)
    return got[1].get("code") or got[1]["st"]


def view(con, secret: str, now=NOW, tel: str = "", have: int = -1) -> dict:
    return rezervari.view(con, secret, tel, have, now)[1]


def states(con, secret: str, now=NOW) -> dict:
    return {i["id"]: i["st"] for i in view(con, secret, now)["cur"]["items"]}


def answer(con, n: int, res: str = "ok", now=NOW, cid: str = "c1", **over) -> dict:
    return rezervari.answers(con, _row(con, cid), {"items": [{"id": _id(n), "res": res, "enc": ENC, "ct": REPLY, **over}]}, now)[1]


def ids(got: dict) -> list:
    return [i["id"] for i in got["items"]]


def suite_send(res: Result) -> None:
    """Приём: повтор — та же посылка, чужое и кривое — отказ; каждая причина отказа своим словом."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        p, s = link(con)
        far, other = link(con, cid="c2", key=K2)
        _, near = link(con, "receptie")
        res.check("принята, повтор — та же строка", (send(con, s), send(con, s), con.execute("SELECT count(*) FROM app_in").fetchone()[0]), ("wait", "wait", 1))
        res.check("тот же номер с другим содержимым и с чужого телефона — отказ",
                  [send(con, s, ct=REPLY), send(con, s, enc=K1["pk"]), send(con, other, kid=K2["kid"]), send(con, near)], ["id_taken"] * 4)
        res.check("номер заявки пациента бронью не занять, и наоборот", (_foreign(con, s), send(con, s, 1)), ("id_taken", "wait"))
        res.check("кривое тело", [send(con, s, 2, **o) for o in ({"id": "x"}, {"kid": "x"}, {"enc": "x"}, {"ct": ""}, {"ct": b64(b"\x01" * 1025)}, {"ct": None})],
                  ["unknown", "unknown", "unknown", "unknown", "too_big", "unknown"])
        res.check("предел шифровки — 1024 байта вместе с меткой", send(con, s, 3, ct=b64(b"\x01" * 1024)), "wait")
        res.check("чужая строка телефона и пустая кука", (send(con, s, 4, phone=far), send(con, "", 4)), ("phone_lipsa", "phone_lipsa"))
        res.check("шифровано не тем ключом, под которым телефон подключён", send(con, s, 4, kid=K2["kid"]), "key_changed")

        def why(sql: str, back: str, *args) -> str:
            con.execute(sql, args)
            got = send(con, s, 4)
            con.execute(back)
            return got
        far_past = phones.ts(NOW - 40 * DAY)
        res.check("причина отказа — своя и первая", [
            why("UPDATE subscriptions SET valid_until=?", f"UPDATE subscriptions SET valid_until='{phones.ts(NOW + 40 * DAY)}'", far_past),
            why("UPDATE clinics SET archived_at='2026-12-01T00:00:00Z'", "UPDATE clinics SET archived_at=NULL"),
            why("UPDATE clinics SET revoked_at='2026-12-01T00:00:00Z'", "UPDATE clinics SET revoked_at=NULL"),
            why("UPDATE phones SET om=''", "UPDATE phones SET om='o_000000000000'"),
            why("UPDATE app_keys SET kinds='cerere'", "UPDATE app_keys SET kinds='cerere rezervare'"),
            why("UPDATE app_keys SET kid='k_000000000000' WHERE clinic_id='c1'", f"UPDATE app_keys SET kid='{K1['kid']}' WHERE clinic_id='c1'")],
            ["license_off"] * 3 + ["rez_off", "old_program", "key_changed"])
        res.check("повтор принятого отвечает состоянием и лишнему телефону",
                  why("UPDATE phones SET om=''", "UPDATE phones SET om='o_000000000000'") == "rez_off" and send(con, s), "wait")
        res.check("без ответа десять посылок, дальше подождать", ([send(con, s, n) for n in range(10, 18)], send(con, s, 18)), (["wait"] * 8, "slow_down"))
        rezervari._sent.clear()
        tries = [send(con, s) for _ in range(61)]
        res.check("шестьдесят отправок в час, дальше — пауза", (tries.count("wait"), tries[-1]), (60, "slow_down"))
        rezervari._sent.clear()
        phones.phone_off(con, _row(con), {"id": p}, NOW)
        res.check("отключённый телефон: ни отправить, ни увидеть, посылки стёрты",
                  (send(con, s, 30, phone=p), view(con, s, tel=p)["code"], ids(take(con))), ("phone_off", "phone_off", []))


def _foreign(con, secret: str) -> str:
    con.execute("INSERT INTO app_in(id, clinic_id, kind, kid, dev, enc, ct, at) VALUES(?,'c1','cerere',?,?,?,?,?)",
                (_id(99), K1["kid"], _id(1), ENC, CT, phones.ts(NOW)))
    got = send(con, secret, 99)
    con.execute("DELETE FROM app_in WHERE id=?", (_id(99),))
    return got


def suite_ios(res: Result) -> None:
    with _mem() as con, on(ios=True):
        ready(con)
        _, s = link(con, ua=IPHONE)
        phones.IOS_REZ = False
        res.check("выключатель закрыли позже: новой брони нет, отмена проходит, часы видны",
                  (send(con, s), send(con, s, anulare=1), send(con, s, anulare=True), view(con, s)["phones"][0]["why"] in phones.HOURS),
                  ("ios_off", "ios_off", "wait", True))
        res.check("отказаться от своей посылки можно", (rezervari.drop(con, s, {"id": _id(1)}, NOW), states(con, s)), (phones.OK, {_id(1): "dropped"}))
        phones.IOS_REZ = True
        res.check("открыли — бронь проходит", send(con, s, 2), "wait")


def suite_program(res: Result) -> None:
    """Забор, ответ, показ: порядок брони и отмены, чужая клиника, повтор, опоздавший ответ, отказ от посылки."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        p, s = link(con)
        q, s2 = link(con, "receptie")
        send(con, s, 1)
        got = take(con)
        res.check("посылка с номером телефона", [(i["id"], i["kind"], i["phone"], i["ct"] == BODY) for i in got["items"]], [(_id(1), "rezervare", p, True)])
        res.check("забрана: телефон видит «taken», отказаться поздно", (states(con, s), code_of(rezervari.drop(con, s, {"id": _id(1)}, NOW))),
                  ({_id(1): "taken"}, "already_taken"))
        send(con, s2, 2)
        send(con, s, 3)
        res.check("отмена не обгоняет свою бронь, чужая неотвеченная не мешает", ids(take(con)), [_id(1), _id(2), _id(3)])
        send(con, s2, 4)
        res.check("новая посылка тянет за собой только прежние того же телефона", ids(take(con)), [_id(2), _id(4), _id(1), _id(3)])
        res.check("чужая клиника на бронь не ответит", (answer(con, 1, cid="c2")["gone"], states(con, s)[_id(1)]), ([_id(1)], "taken"))
        res.check("кривой ответ — весь мимо", [answer(con, 1, **o).get("code") for o in ({"res": "da"}, {"ct": "x"}, {"enc": None}, {"id": "x"}, {"res": ["ok"]}, {"ct": b64(b"1" * 1025)})],
                  ["bad_json"] * 6)
        mixed = rezervari.answers(con, _row(con), {"items": [{"id": _id(1), "res": "ok", "enc": ENC, "ct": REPLY}, {"id": _id(50), "st": "open"}]}, NOW)[1]
        res.check("бронь и заявка в одном ответе", (mixed["done"], mixed["gone"]), ([_id(1)], [_id(50)]))
        many = [{"id": _id(1), "res": "ok", "enc": ENC, "ct": REPLY}] * 51
        res.check("больше пятидесяти — отказ", code_of(rezervari.answers(con, _row(con), {"items": many}, NOW)), "bad_json")
        item = next(i for i in view(con, s)["cur"]["items"] if i["id"] == _id(1))
        res.check("ответ едет телефону как есть, посылки на сервере уже нет",
                  (item, tuple(con.execute("SELECT enc, ct FROM app_in WHERE id=?", (_id(1),)).fetchone())),
                  ({"id": _id(1), "st": "answered", "at": phones.ts(NOW), "enc": ENC, "ct": REPLY}, ("", "")))
        answer(con, 1, "no", ct=b64(b"\x0b" * 272), now=NOW + DAY)
        res.check("второй ответ первого не меняет и срок не продлевает", tuple(con.execute("SELECT res, a_ct, answered_at FROM app_in WHERE id=?", (_id(1),)).fetchone()),
                  ("ok", REPLY, phones.ts(NOW)))
        res.check("чужой телефон ответа не видит и строку не сотрёт",
                  (sorted(states(con, s2)), rezervari.seen(con, s2, {"ids": [_id(1)]}, NOW) and _id(1) in states(con, s)), ([_id(2), _id(4)], True))
        rezervari.seen(con, s, {"ids": [_id(1), _id(3), "x", 7]}, NOW)
        res.check("показано — ответ стёрт, ждущая посылка цела", states(con, s), {_id(3): "taken"})
        res.check("кривой список показанных", code_of(rezervari.seen(con, s, {"ids": "x"}, NOW)), "unknown")
        send(con, s, 5)
        res.check("отказ от посылки до забора: программа её не увидит, ответить на неё нельзя, повтор — успех, телефон видит «dropped»",
                  (rezervari.drop(con, s2, {"id": _id(5)}, NOW), states(con, s)[_id(5)], rezervari.drop(con, s, {"id": _id(5)}, NOW),
                   rezervari.drop(con, s, {"id": _id(5)}, NOW), _id(5) in ids(take(con)), answer(con, 5)["gone"], send(con, s, 5)),
                  (phones.OK, "wait", phones.OK, phones.OK, False, [_id(5)], "dropped"))
        got = rezervari.take(con, _row(con), PC1, {"kid": K1["kid"], "kinds": ["cerere"]}, NOW, {})[1]
        res.check("программе, которая броней не знает, их не отдают", got["items"], [])
        for n in range(20, 30):
            send(con, s2, n)
        res.ok("пустой ключ — телефоны видны, посылок нет", len((got := take(con, kid=""))["phones"]) == 2 and not got["items"])
        con.execute("UPDATE subscriptions SET tier='basic'")
        take(con)
        con.execute("UPDATE copii SET peste_la='2026-01-01T00:00:00Z'")
        res.check("Basic, выбор не сделан: лишний телефон ответ получает, часов — нет",
                  (view(con, s2)["phones"][0]["why"], view(con, s2)["cur"]["ore"], len(states(con, s2))),
                  ("rez_limit", None, rezervari.OPEN_MAX))
        assert q


def suite_terms(res: Result) -> None:
    """Три дня до ответа, три дня до показа — на границах, до чистки и после неё."""
    for swept in (False, True):
        when = "после чистки" if swept else "до чистки"
        with _mem() as con, on():
            ready(con)
            _, s = link(con)
            send(con, s, 1)
            send(con, s, 2)
            take(con, NOW)
            send(con, s, 3)
            answer(con, 2, now=NOW + DAY)

            def at(delta: timedelta) -> dict:
                now = NOW + delta
                if swept:
                    rezervari.purge(con, now)
                return states(con, s, now)
            res.check(f"{when}: до трёх дней", at(3 * DAY - TICK), {_id(1): "taken", _id(2): "answered", _id(3): "wait"})
            res.check(f"{when}: ровно три дня", (at(3 * DAY), ids(take(con, NOW + 3 * DAY))), ({_id(1): "late", _id(2): "answered", _id(3): "late"}, []))
            res.check(f"{when}: срок вышел — телефон знает, какую программа забирала",
                      {i["id"]: i.get("taken", False) for i in view(con, s, NOW + 3 * DAY)["cur"]["items"]}, {_id(1): True, _id(2): False, _id(3): False})
            res.check(f"{when}: ответ показан три дня", [_id(2) in at(4 * DAY - TICK), _id(2) in at(4 * DAY)], [True, False])
            res.check(f"{when}: опоздавший ответ о забранной нужен, о незабранной быть не может",
                      (answer(con, 1, now=NOW + 4 * DAY)["done"], answer(con, 3, now=NOW + 4 * DAY)["gone"]), ([_id(1)], [_id(3)]))
            res.check(f"{when}: «не дошло» показывают три дня", [_id(3) in at(6 * DAY - TICK), _id(3) in at(6 * DAY)], [True, False])
            rezervari.purge(con, NOW + 8 * DAY)
            res.check(f"{when}: строк не осталось", con.execute("SELECT count(*) FROM app_in").fetchone()[0], 0)
    with _mem() as con, on():
        ready(con)
        _, s = link(con)
        send(con, s, 1)
        for n in range(20, 45):
            con.execute("INSERT INTO app_in(id, clinic_id, kind, kid, phone_id, enc, ct, at) VALUES(?,'c1','rezervare',?,'t_x',?,?,?)",
                        (_id(n), K1["kid"], ENC, BODY, phones.ts(NOW - 4 * DAY)))
        con.execute("UPDATE app_in SET seq=seq+1000 WHERE id=?", (_id(1),))
        res.check("просроченные не загораживают живую", ids(take(con)), [_id(1)])


def suite_push(res: Result) -> None:
    """Уведомление — одному телефону, без имени, дня и часа; `quiet` и забранная без ответа молчат; 410 снимает подписку у обоих."""
    stand = Stand()
    private, _ = push.generate()
    try:
        with _mem() as con, on(), _wire(private, stand.url):
            ready(con)
            p, s = link(con)
            q, s2 = link(con, "receptie")
            sub = _phone(stand.url + "/a")[2]
            res.check("сверка выключенное не включает, нажатие — включает",
                      [phones.subscribe(con, s, sub["endpoint"], sub["p256dh"], sub["auth"], NOW, known=k) for k in (True, False, True)], [False, True, True])
            for n in range(1, 6):
                send(con, s, n)
            send(con, s2, 9)
            take(con)
            for n, r in ((1, "ok"), (2, "no"), (3, "quiet"), (9, "ok")):
                answer(con, n, r)
            answer(con, 1)
            out = lambda: [r[:] for r in con.execute("SELECT phone_id, kind, key FROM phone_out ORDER BY id")]      # noqa: E731
            res.check("ok и no — бронировавшему, quiet и чужой без подписки — ничего, повтор — не вторая", out(), [(p, "rez_ok", _id(1)), (p, "rez_no", _id(2))])
            send(con, s, 6)
            rezervari.purge(con, NOW + 3 * DAY)
            res.check("не дошло: только о той, которую никто не забрал", out()[2:], [(p, "rez_late", _id(6))])
            rezervari.purge(con, NOW + 3 * DAY)
            res.check("вторая чистка второго не ставит", len(out()), 3)
            seen = [json.loads(r[0]) for r in con.execute("SELECT payload FROM phone_out")]
            res.check("тексты и адрес — из списка, номера телефона и клиники нет",
                      ([(n["notification"]["title"], n["notification"]["body"], n["notification"]["navigate"]) for n in seen],
                       any(x in json.dumps(seen) for x in (p, "c1", "Clinica"))),
                      ([(*push.TEXTS[k], config.BASE_URL.rstrip("/") + "/app/rezervare") for k in ("rez_ok", "rez_no", "rez_late")], False))
            ready(con, "c2", key=K2)
            r, _s = link(con, cid="c2", cookie=s, key=K2)
            phones.subscribe(con, s, sub["endpoint"], sub["p256dh"], sub["auth"], NOW)
            send(con, s, 7, phone=p)
            take(con)
            answer(con, 7)
            res.ok("клиник две — текст начинается именем клиники", json.loads(con.execute("SELECT payload FROM phone_out ORDER BY id DESC").fetchone()[0])
                   ["notification"]["body"].startswith("Clinica: programul a pus"))
            res.check("новый ключ клиники: ждавшая посылка — «не дошла»", _rekeyed(con, s, p), ("late", "rez_late"))
            res.check("чистка очереди — тридцать дней", (push.purge(con, NOW), push.purge(con, datetime.now(timezone.utc) + 31 * DAY) >= 5, out()), (0, True, []))
            assert q and r
        res.check("чужое событие в очередь телефона не ставится", _raises(lambda: push.ring(None, {}, "paid", "x")), True)
    finally:
        stand.close()


def _rekeyed(con, s: str, p: str) -> tuple:
    send(con, s, 8, phone=p)
    rezervari.put_key(con, _row(con), PC1, {"kid": K2["kid"], "pk": K2["pk"], "kinds": KINDS}, NOW, {})
    return ({i["id"]: i["st"] for i in view(con, s, tel=p)["cur"]["items"]}[_id(8)], con.execute("SELECT kind FROM phone_out ORDER BY id DESC").fetchone()[0])


def _raises(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    return False


def _tel(c: Client, path: str, body: dict, **h) -> tuple:
    return _post(c, "/app/api/" + path, body, h)


def _seed(s: Server, now: datetime) -> str:
    """Очередь заявок: просроченная, под чужим ключом, уже забранная и двадцать две новых → время заявок."""
    at = (now - 5 * DAY).strftime("%Y-%m-%dT%H:%M:%SZ")       # срок брони уже вышел бы, срок заявки — нет
    for n in range(1, 26):
        _sql(s, "INSERT INTO app_in(id, clinic_id, kind, kid, dev, enc, ct, at, taken_at) VALUES(?,'c1','cerere',?,?,?,?,?,?)", _id(n),
             K2["kid"] if n == 2 else K1["kid"], _id(1), ENC, CT, (now - 15 * DAY).strftime("%Y-%m-%dT%H:%M:%SZ") if n == 1 else at, at if n == 3 else None)
    return at


def _talk(s: Server) -> list:
    """Разговор программы о заявках → [(код ответа, тело как пришло)]."""
    js = {"Content-Type": "application/json"}
    say = lambda op, body, **h: (lambda r: (r.status, r.body))(Client(s.url)._do(f"/v1/app/{op}", json.dumps(body).encode(), {**js, **_prog(**h)}))      # noqa: E731
    mine, far = ({"kid": k["kid"], "pk": k["pk"], "kinds": KINDS} for k in (K1, K2))
    ask = {"kid": K1["kid"], "kinds": KINDS}
    return [say("take", ask), say("take", ask), say("take", {**ask, "kinds": ["cerere"]}), say("take", {**ask, "kid": ""}),
            say("answer", {"items": [{"id": _id(4), "st": "open"}, {"id": _id(5), "st": "booked"}, {"id": _id(77), "st": "closed"}]}),
            say("answer", {"items": [{"id": _id(4), "st": "wait"}]}), say("answer", {"items": {}}), say("block", {"id": _id(6)}),
            say("take", {**ask, "kid": K2["kid"]}), say("take", {**ask, "kid": ""}, device=PC2), say("key", far, device=PC2), say("key", mine),
            say("key", {**far, "take_over": True}, device=PC2)]


def _said(at: str, rez: dict) -> list:
    """Тот же разговор, как его ведёт сервер без броней; `rez` — что сказано о бронях."""
    text = lambda d: json.dumps(d, ensure_ascii=False, separators=(",", ":"))      # noqa: E731
    mode = {"visible": True, "on": True}
    copie = {"copie": {"on": True, "acord": True, "max": rez["max"], "stare": "oprita", "cur": 0, "epoca": "", "gen": 0, "oameni": 0, "peste_la": None,
                       "fise": []}} if rez["on"] else {}
    away = {"cereri": mode, **({"rez": rez} if rez["on"] else {})}
    item = lambda n: {"id": _id(n), "kind": "cerere", "v": 1, "kid": K1["kid"], "enc": ENC, "ct": CT, "phone": "", "at": at, "src": ""}      # noqa: E731
    got = lambda more, *ns: (200, text({"ok": True, "more": more, "phones": [], "rez": rez, "cereri": mode, "items": [item(n) for n in ns], **copie}))      # noqa: E731
    no = lambda http, code, **extra: (http, text({"ok": False, "code": code, "text": plicuri.CODES[code][1], **extra}))      # noqa: E731
    first = (3, *range(4, 23))
    return [got(True, *range(4, 24)), got(True, 24, 25, *first[:18]), got(True, *first), got(False),
            (200, text({"ok": True, "done": [_id(4), _id(5)], "gone": [_id(77)]})), no(400, "bad_json"), no(400, "bad_json"), (200, '{"ok":true}'),
            no(400, "bad_key"), no(409, "key_elsewhere", **away), no(409, "key_elsewhere", **away), (200, '{"ok":true,"lost":1}'),
            (200, '{"ok":true,"lost":20}')]       # отмеченная «fals» закрыта сразу: под прежним ключом она не осталась


def suite_cereri(res: Result) -> None:
    """Заявкам пациентов брони не мешают: ответы программе — байт в байт прежние, открыты брони или нет."""
    key = {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}
    now = datetime.now(timezone.utc)
    with _switched(True) as env, Server(env=env) as s:
        _open(s)
        _post(Client(s.url), "/v1/app/key", key, _prog())
        at = _seed(s, now)
        res.check("брони закрыты: разговор о заявках прежний", _talk(s), _said(at, {"on": False, "roles": [], "max": 0}))
        _sql(s, "UPDATE app_in SET kid=?", K2["kid"])
        got = _post(Client(s.url), "/v1/app/answer", {"items": [{"id": _id(9), "st": "open", "res": "ok"}]}, _prog(PC2))
        res.check("брони закрыты: ответа на бронь сервер не знает, лишнее поле заявке не мешает", got, (200, {"ok": True, "done": [_id(9)], "gone": []}))
    with switched() as env, Server(env=env) as s:
        _open(s)
        _post(Client(s.url), "/v1/app/key", key, _prog())
        at = _seed(s, now)
        res.check("брони открыты: иначе сказано только о бронях", _talk(s), _said(at, {"on": True, "roles": ["director", "receptie", "medic"], "max": 3}))
    with _mem() as con, on(cereri=False):
        ready(con, tier="basic")
        far = {"kid": K2["kid"], "pk": K2["pk"], "kinds": KINDS}
        ask = lambda: [f(con, _row(con), PC2, far, NOW, {})[1].get("rez") for f in (rezervari.take, rezervari.put_key)]      # noqa: E731
        open_, _ = ask(), con.execute("UPDATE subscriptions SET valid_until='2026-01-01T00:00:00Z'")
        res.check("отказ новому компьютеру о бронях говорит то же, что забор: вариант клиники, без лицензии — нет", (open_, ask()),
                  ([{"on": True, "roles": ["director", "receptie", "medic"], "max": 1}] * 2, [{"on": False, "roles": [], "max": 0}] * 2))
    with _mem() as con, on():
        ready(con)
        _, phone = link(con)
        for n in range(1, 31):
            if n % 3:
                con.execute("INSERT INTO app_in(id, clinic_id, kind, kid, enc, ct, at) VALUES(?,'c1','cerere',?,?,?,?)", (_id(n), K1["kid"], ENC, CT, phones.ts(NOW)))
            else:
                send(con, phone, n)
        order = [[i["id"] for i in take(con)["items"] if i["kind"] == "cerere"] for _ in range(2)]
        res.check("брони в той же очереди порядок заявок не меняют", order, [[_id(n) for n in range(1, 21) if n % 3], [_id(n) for n in (22, 23, 25, 26, 28, 29, 1, 2, 4, 5)]])
        there = len(take(con)["phones"])
        phones.ON = False
        got = take(con)
        phones.ON = True
        res.check("закрыли после подключений: программе о телефонах ни слова, телефон цел", (there, got["phones"], got["rez"]["on"], len(take(con)["phones"])), (1, [], False, 1))


def suite_server(res: Result) -> None:
    """Весь путь по сети двумя двойниками; что пишут GET, что видно в журнале, на `/health` и в базе; уведомление уходит."""
    stand = Stand()
    private, _ = push.generate()
    more = f"import app.config as c\nc.VAPID_PRIVATE = {private!r}\nc.PUSH_STAND = {stand.url!r}\n"
    try:
        with switched(more=more) as env, Server(env=env, log_level="info") as s:
            _open(s)
            _open(s, "c2", "ABCDEG")
            _sql(s, "UPDATE subscriptions SET tier='premium'")
            prog, tel, other = Client(s.url), Client(s.url), Client(s.url)
            h, h2 = _prog(), _prog("d_" + "c" * 12, "tok-c2")
            _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, h)
            _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, h2)
            pid = link_http(prog, tel)
            far = link_http(prog, other, h=h2)
            cookie = next(k for k in tel.jar)
            res.check("кука: только сервером, свой путь, тридцать дней", (cookie.name, cookie.path, cookie.has_nonstandard_attr("HttpOnly"),
                                                                      29 * 86400 < cookie.expires - datetime.now().timestamp() <= 30 * 86400), ("dp_tel", "/", True, True))
            key, secret, sub = _phone(stand.url + "/push/tel")
            _, bad = _tel(tel, "phone/push", _sub_json({**sub, "endpoint": "https://evil.example/x"}))
            res.check("подписка: чужая служба — отказ, своя — записана", (bad["code"], _tel(tel, "phone/push", _sub_json(sub))[1]), ("unknown", {"ok": True, "on": True}))
            res.check("чужой Origin, без куки, велико", [_tel(tel, "rez", parcel(1), Origin="https://evil.example")[1]["code"], _tel(Client(s.url), "rez", parcel(1))[1]["code"],
                                                       _tel(tel, "rez", parcel(1, ct="A" * 9000))[1]["code"]], ["unknown", "phone_lipsa", "too_big"])
            res.check("бронь отправлена", _tel(tel, "rez", parcel(1)), (200, {"ok": True, "st": "wait"}))
            res.check("чужому телефону: ни снимка, ни строки, ни чужим номером",
                      (json.loads(other.get(f"/app/api/rez?tel={pid}").body)["cur"], json.loads(other.get("/app/api/rez").body)["cur"]["items"]), (None, []))
            res.check("снимок этому телефону; от чужой клиники — нет", [_post(prog, "/v1/app/snap", {"phone": pid, "seq": 1, "enc": ENC, "ct": CT}, x)[1].get("code", "ok") for x in (h, h2)],
                      ["ok", "gone"])
            before = _dump(s)
            got = [tel.get(p) for p in ("/app/api/rez", "/app/api/rez?have=1", "/app/api/phone/keep", "/app/api/link/x", "/health")]
            _tel_get = json.loads(got[0].body)
            res.ok("ни один GET телефона не пишет", _dump(s) == before)
            res.check("экран: клиника, часы, посылка; открытого ключа клиники сервер не напоминает",
                      (_tel_get["phones"][0]["clinic"], _tel_get["cur"]["ore"]["ct"], _tel_get["cur"]["items"][0]["st"], _tel_get["cur"]["tel"], K1["pk"] in got[0].body),
                      ("c1", CT, "wait", "+373 00 000 012", False))
            res.check("подписка нужна брони", json.loads(got[2].body)["keep"], True)
            res.ok("на /health ничего о броне", not any(x in got[4].body for x in ("phone", "rez", "tel")), got[4].body)
            _tel(tel, "rez/look", {})
            data = _post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, h)[1]
            res.check("программа: посылка, телефон, просьба свежих часов", (ids(data), data["phones"]), ([_id(1)], [{"id": pid, "state": "on", "want": True}]))
            _post(prog, "/v1/app/answer", {"items": [{"id": _id(1), "res": "ok", "enc": ENC, "ct": REPLY}]}, h)
            for _ in range(50):
                if stand.seen:
                    break
                time.sleep(0.1)
            text = json.loads(_decrypt(stand.seen[0][3], key, secret)[0]) if stand.seen else {}
            res.check("уведомление ушло на этот телефон", text.get("notification", {}).get("title"), push.TEXTS["rez_ok"][0])
            res.check("телефон получил ответ и сказал, что показал", (json.loads(tel.get("/app/api/rez").body)["cur"]["items"][0]["ct"], _tel(tel, "rez/seen", {"ids": [_id(1)]})[0],
                                                               _sql(s, "SELECT count(*) FROM app_in")), (REPLY, 200, [(0,)]))
            stand.status = 410
            _tel(tel, "rez", parcel(2))
            _post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, h)
            _post(prog, "/v1/app/answer", {"items": [{"id": _id(2), "res": "no", "enc": ENC, "ct": REPLY}]}, h)
            for _ in range(50):
                if _sql(s, "SELECT endpoint FROM phones WHERE id=?", pid) == [(None,)]:
                    break
                time.sleep(0.1)
            res.check("служба сказала «подписки нет» — снята", _sql(s, "SELECT endpoint FROM phones WHERE id=?", pid), [(None,)])
            res.check("отключить сам: кука снята, программа узнаёт", (_tel(tel, "phone/off", {})[1], len(tel.jar), _post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, h)[1]["phones"][0]["state"]),
                      ({"ok": True, "left": 0, "keep": False}, 0, "off"))
            res.check("тело снимка сверх 96 КиБ, ответ сверх 64 КиБ", [_post(prog, p, b"[" * n, h)[1]["code"] for p, n in (("/v1/app/snap", 98305), ("/v1/app/link/new", 65537))], ["too_big"] * 2)
            res.check("страница кода не раскрывает: пятый знак и номер — нет такой попытки", other.get("/app/api/link/nu", {"X-Link-Key": "x"}).status, 404)
            log = s.log()
            rows = _sql(s, "SELECT detail FROM audit WHERE what LIKE 'rez_%'")
            res.ok("журнал доступа без номера попытки, ключей, шифровок, куки и подписки",
                   "/app/api/link/<cod>" in log and "/v1/app/link/<cod>" in log and "Traceback" not in log
                   and not any(x in log for x in (CT[:24], BODY[:24], K1["pk"][:24], cookie.value, _id(1), "/push/tel", far)), log[-2500:])
            res.check("журнал клиники: подпись и вид доступа", {d for d, in rows}, {"Android · Chrome, director"})
    finally:
        stand.close()




def suite_lock(res: Result) -> None:
    """Каждая запись ждёт соседа, а не падает: программа и телефон."""
    more = ("import app.db as d, app.routes_program as p\ndef _read(request):\n    with d.connect() as con:\n"
            "        return con.execute(\"SELECT * FROM clinics WHERE id='c1'\").fetchone(), None\np._sms_clinic = _read\n")
    with switched(more=more) as env, Server(env=env) as s:
        _open(s)
        prog, tel = Client(s.url), Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        pid = link_http(prog, tel)
        js = {"Content-Type": "application/json"}
        for path, body in (("rez", parcel(1)), ("rez/look", {}), ("rez/drop", {"id": _id(1)}), ("rez/seen", {"ids": [_id(1)]}), ("phone/push/off", {})):
            waits(res, s, f"/app/api/{path}", lambda path=path, body=body: tel._do(f"/app/api/{path}", json.dumps(body).encode(), js), 200)
        for op, body in (("snap", {"phone": pid, "seq": 1, "enc": ENC, "ct": CT}), ("link/new", {"kid": K1["kid"], "role": "director", "om": om_nou()}), ("phone/off", {"id": pid})):
            waits(res, s, f"/v1/app/{op}", lambda op=op, body=body: prog._do(f"/v1/app/{op}", json.dumps(body).encode(), {**js, **_prog()}), 200)
        _quiet(res, s)


def suite_jobs(res: Result) -> None:
    """Ежечасный проход зовёт чистку; её сбой — словом, без строки базы, и уведомлений не держит."""
    calls, saved = [], (rezervari.purge, jobs.db.connect, jobs.settle_cards, jobs._push, jobs.cereri.hourly)
    heard = []
    grab = logging.Handler()
    grab.emit = lambda r: heard.append(r.getMessage())
    logging.getLogger("cloud.jobs").addHandler(grab)

    class Con:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    try:
        jobs.db.connect, jobs.settle_cards, jobs.cereri.hourly = lambda immediate=False: Con(), lambda *a: None, lambda con, now: 2
        jobs._push = lambda rep: calls.append("push")
        rezervari.purge = lambda con, now: calls.append("purge") or 3
        res.check("проход: чистка броней и заявок, потом уведомления", (jobs.cards().cereri, calls), (5, ["purge", "push"]))

        def boom(con, now):
            raise RuntimeError("ct=" + BODY)
        rezervari.purge = boom
        rep = jobs.cards()
        res.check("сбой чистки: тип словом, уведомления ушли", (rep.failed, calls[-1], any(BODY[:20] in x for x in heard), any("RuntimeError" in x for x in heard)),
                  ([("rezervari", "RuntimeError")], "push", False, True))
    finally:
        rezervari.purge, jobs.db.connect, jobs.settle_cards, jobs._push, jobs.cereri.hourly = saved
        logging.getLogger("cloud.jobs").removeHandler(grab)


SUITES = [
    ("Брони: приём посылки", suite_send),
    ("Брони: закрытый iPhone отменяет", suite_ios),
    ("Брони: забор, ответ, показ", suite_program),
    ("Брони: сроки", suite_terms),
    ("Брони: уведомления", suite_push),
    ("Брони: чистка по часам", suite_jobs),
    ("Брони: замок записи", suite_lock),
    ("Брони: заявки пациентов — прежние", suite_cereri),
    ("Брони: весь путь по сети", suite_server),
]
