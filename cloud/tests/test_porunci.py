"""Очередь поручений: приём и повторы, порядок у программы, ответы, возврат из копии, стирание, сроки, уведомления, замок, журнал."""
import json
import logging
import sys
import time
from datetime import datetime, timedelta, timezone

from harness import CLOUD, ROOT, Client, Result, Server, load_by_path

sys.path.insert(0, str(CLOUD))
from app import archive, config, copii, db, jobs, phones, plicuri, porunci, push  # noqa: E402
from test_branches import _sql  # noqa: E402
from test_catalog import NOW, _clinic, _mem, _row, _switched  # noqa: E402
from test_cereri import CT, ENC, K1, K2, KINDS, PC1, PC2, _id, _open, _post, _prog  # noqa: E402
from test_lock import _quiet, waits  # noqa: E402
from test_patient import _dump  # noqa: E402
from test_phones import b64, code_of, link, link_http, om_nou, on, ready, switched, take  # noqa: E402
from test_push import Stand, _decrypt, _phone, _sub_json, _wire  # noqa: E402

BODY = b64(b"\x09" * 528)       # 512 байт с меткой
REPLY = b64(b"\x0a" * 528)
MOST = b64(b"\x05" * 4096)
DAY = timedelta(days=1)
TICK = timedelta(seconds=1)


def parcel(n: int, **over) -> dict:
    return {"id": _id(n), "fel": "p", "varsta": 5, "s": 1, "enc": ENC, "ct": BODY, **over}


def copie(con, cid: str = "c1", kid: str = K1["kid"]) -> None:
    copii.stare(con, _row(con, cid), {"kid": kid, "stare": "prima", "n": 0, "total": 0}, NOW)


def gata(con, cid: str = "c1", key: dict = K1) -> None:
    """Клиника, у которой телефоны работают: тариф, ключ, копия."""
    ready(con, cid, key=key)
    copie(con, cid, key["kid"])


def send(con, who: tuple, n: int = 1, now=NOW, **over) -> str:
    copii._asks.clear()
    got = porunci.primeste(con, who[1], {"tel": who[0], **parcel(n, **over)}, now)[1]
    return got.get("code") or got["st"]


def stare(con, who: tuple, *ns, now=NOW, amp: str = "") -> dict:
    copii._asks.clear()
    return porunci.stare(con, who[1], {"tel": who[0], "am": [[_id(n), amp] for n in ns]}, now)[1]


def states(con, who: tuple, *ns, now=NOW) -> list:
    """Состояния по номерам; нет в ответе — `None`, сервер не знает — «lipsa»."""
    got = stare(con, who, *ns, now=now)
    by = {r["id"]: (r["st"], r["luat"]) for r in got["rand"]}
    return ["lipsa" if _id(n) in got["lipsa"] else by.get(_id(n)) for n in ns]


def reply(con, n: int, st: str = "intrat", now=NOW, cid: str = "c1", **over) -> dict:
    a = {"id": _id(n), "st": st, "enc": ENC, "ct": REPLY, **over}
    return porunci.answers(con, _row(con, cid), {"items": [a]}, now)[1]


def ids(got: dict) -> list:
    return [i["id"] for i in got["items"]]


def nr(*ns) -> list:
    return [_id(n) for n in ns]


def again(con, am=(), gata=True, now=NOW, kid: str = K1["kid"], cid: str = "c1") -> dict:
    return porunci.again(con, _row(con, cid), {"kid": kid, "am": nr(*am), "gata": gata}, now)[1]


def sterge(con, *ns, kid: str = K1["kid"], cid: str = "c1") -> dict:
    return porunci.sterge(con, _row(con, cid), {"kid": kid, "am": nr(*ns)}, NOW)[1]


def lipsesc(con) -> int:
    return con.execute("SELECT count(*) FROM porunci WHERE ct<>'' OR enc<>'' OR res_ct<>'' OR res_enc<>''").fetchone()[0]


def suite_schema(res: Result) -> None:
    """Шаг 36 после обрыва и повтора; удаление клиники уносит очередь."""
    cols = lambda con: {r[1] for r in con.execute("PRAGMA table_info(porunci)")}      # noqa: E731
    with _mem(35) as con:
        _clinic(con)
        con.execute("INSERT INTO app_in(id, clinic_id, kind, kid, enc, ct, at) VALUES(?,'c1','cerere',?,?,?,?), (?,'c1','rezervare',?,?,?,?)",
                    (_id(1), K1["kid"], ENC, CT, phones.ts(NOW), _id(2), K1["kid"], ENC, CT, phones.ts(NOW)))
        for sql in db.MIGRATIONS[36][:1]:
            con.execute(sql)
        db.apply_step(con, 36)
        db.apply_step(con, 36)
        res.check("шаг 36 после обрыва и повтора: очередь пуста, заявка цела, посылок прежнего вида нет",
                  (con.execute("SELECT count(*) FROM porunci").fetchone()[0], [r[0] for r in con.execute("SELECT kind FROM app_in")]), (0, ["cerere"]))
        res.check("в таблице — ни имени, ни дня, ни часа приёма", cols(con),
                  {"seq", "clinic_id", "id", "phone_id", "om", "kid", "fel", "varsta", "s", "enc", "ct", "at", "retrage", "st", "taken_at",
                   "res_enc", "res_ct", "res_at", "seen_at", "iar", "stie", "oprit_la"})
    order = [archive.CLEARED.index(t) for t in ("porunci", "phone_out", "phones", "app_keys")]
    res.check("удаление клиники: поручения раньше телефонов", order, sorted(order))


def suite_primeste(res: Result) -> None:
    """Приём: повтор — то же поручение, чужое и кривое — отказ; квоты поручений и пачек раздельны."""
    with _mem() as con, on():
        gata(con)
        gata(con, "c2", K2)
        a, far, near = link(con), link(con, cid="c2", key=K2), link(con, "receptie")
        count = lambda: con.execute("SELECT count(*) FROM porunci").fetchone()[0]      # noqa: E731
        got = porunci.primeste(con, a[1], {"tel": a[0], **parcel(1)}, NOW)
        res.check("принято: состояние и час сервера", got, (200, {"ok": True, "st": "trimis", "at": phones.ts(NOW)}))
        res.check("повтор: те же байты со свежей давностью — то же поручение, помнится первая",
                  (send(con, a, varsta=900), count(), con.execute("SELECT varsta FROM porunci").fetchone()[0]), ("trimis", 1, 5))
        res.check("тот же номер с другим содержимым и с другого телефона клиники — отказ",
                  [send(con, a, ct=REPLY), send(con, a, enc=K1["pk"]), send(con, near)], ["id_taken"] * 3)
        res.check("тот же номер в другой клинике — своё поручение", (send(con, far), count()), ("trimis", 2))
        res.check("чужой телефон, пустая кука", (send(con, (far[0], a[1]), 2), send(con, (a[0], ""), 2)), ("phone_lipsa", "phone_lipsa"))
        bad = ({"id": "x"}, {"fel": "x"}, {"fel": None}, {"varsta": "5"}, {"varsta": True}, {"varsta": None}, {"s": 2}, {"s": True}, {"enc": "x"},
               {"ct": ""}, {"ct": None}, {"retrage": "x"}, {"retrage": _id(3)}, {"retrage": _id(9), "fel": "v"})
        res.check("кривое тело", [send(con, a, 3, **o) for o in bad], ["unknown"] * len(bad))
        res.check("предел шифровки — 4096 байт с меткой", [send(con, a, 4, ct=MOST), send(con, a, 5, ct=b64(b"\x05" * 4097)), send(con, a, 5, ct=b64(b"\x05" * 6000))],
                  ["trimis", "too_big", "too_big"])
        send(con, a, 6, varsta=10 ** 15)
        res.check("безумная давность зажата в то, что программа прочтёт", con.execute("SELECT max(varsta) FROM porunci").fetchone()[0], 10 ** 9)
        con.execute("UPDATE phones SET label=? WHERE id=?", (sorted(phones.IOS)[0], a[0]))
        res.check("iPhone ещё закрыт — поручения не берём", send(con, a, 7), "ios_off")
        con.execute("UPDATE phones SET label='Android' WHERE id=?", (a[0],))
        con.execute("UPDATE copii SET stare='oprita' WHERE clinic_id='c1'")
        res.check("клиника выключила телефоны — не принимаем", send(con, a, 7), "opt_off")
        con.execute("UPDATE copii SET stare='prima' WHERE clinic_id='c1'")
        phones.phone_off(con, _row(con), {"id": a[0]}, NOW)
        res.check("отключённый телефон — отказ и своим повтором", [send(con, a, n) for n in (1, 8)], ["phone_off"] * 2)
    with _mem() as con, on():
        gata(con)
        a, b = link(con), link(con)
        got = [send(con, a, n) for n in range(1, 52)]
        res.check("без ответа пятьдесят, дальше подождать; сосед не ждёт", (set(got[:-1]), got[-1], send(con, b, 60)), ({"trimis"}, "slow_down", "trimis"))
        res.check("у пачек свой счёт", send(con, a, 61, fel="v"), "trimis")
        res.check("очередь полна, а отзыв проходит: он освобождает место", send(con, a, 62, retrage=_id(1)), "trimis")
        res.check("просроченные места не держат", send(con, a, 63, now=NOW + 14 * DAY), "trimis")
        porunci._sent.clear()
        con.execute("DELETE FROM porunci")
        got = []
        for n in range(1, 62):
            got.append(send(con, a, n))
            reply(con, n)
        res.check("шестьдесят в час", (set(got[:-1]), got[-1]), ({"trimis"}, "slow_down"))
        copii._asks.clear()
        left = porunci.primeste(con, a[1], {"tel": a[0], **parcel(70)}, NOW)[1].get("peste", 0)
        res.ok("сказано, сколько секунд ждать; повтор принятого не ждёт", 3500 < left <= 3601 and send(con, a, 1) == "intrat", str(left))
        got = [send(con, b, n, fel="v") for n in range(100, 113)]
        res.check("пачек — двенадцать в час", (set(got[:-1]), got[-1]), ({"trimis"}, "slow_down"))


def suite_ordine(res: Result) -> None:
    """Забор: у телефона — подряд самые ранние, отзыв первым; телефоны по кругу; пачки в хвосте; заявкам есть место."""
    with _mem() as con, on():
        gata(con)
        a = link(con)
        for n in (1, 2, 3):
            send(con, a, n)
        first = take(con)
        send(con, a, 4)
        res.check("порядок одного телефона: невыданное не обгоняет выданное без ответа", (ids(first), ids(take(con))), (nr(1, 2, 3), nr(1, 2, 3, 4)))
        aw = load_by_path("dp_app_wire_por", ROOT / "bot" / "app" / "core" / "app_wire.py")
        item = first["items"][0]
        read, why = aw._item(item, (plicuri.PORUNCA,))
        res.check("строку читает сама программа, лишнего в ней нет", (why, set(item) - set(read), read["at"], read["oprit"], read["varsta"]), ("", set(), NOW, False, 5))
        reply(con, 2)
        send(con, a, 5, retrage=_id(4))
        res.check("отзыв — первым, раньше прежних без ответа", ids(take(con)), nr(5, 1, 3, 4))
        send(con, a, 6)
        got = porunci.primeste(con, a[1], {"tel": a[0], **parcel(7, retrage=_id(6))}, NOW)[1]
        late = porunci.primeste(con, a[1], {"tel": a[0], **parcel(8, retrage=_id(1))}, NOW)[1]
        res.check("не забранное снято сразу, забранное — уже нет, и телефон это знает", (got["retras"], late["retras"], _id(6) in ids(take(con)), _id(1) in ids(take(con))),
                  (True, False, False, True))
        b = link(con)
        send(con, b, 20)
        res.check("чужой номер отзывом не снять", (porunci.primeste(con, a[1], {"tel": a[0], **parcel(9, retrage=_id(20))}, NOW)[1]["retras"], _id(20) in ids(take(con))),
                  (False, True))
    with _mem() as con, on():
        gata(con)
        a, b = link(con), link(con, "receptie")
        for n in range(1, 26):
            send(con, a, n)
        res.check("двадцать за раз и слово «есть ещё»", ((got := take(con))["more"], ids(got)), (True, nr(*range(1, 21))))
        send(con, b, 30)
        send(con, b, 31)
        got = ids(take(con))
        res.check("двадцать застрявших одного телефона остальных не держат", ([i for i in got if i in nr(30, 31)], len(got)), (nr(30, 31), 20))
        send(con, b, 32, fel="v")
        res.check("пачка просмотров уступает место поручениям", _id(32) in ids(take(con)), False)
        for n in range(1, 24):
            reply(con, n)
        res.check("пачка едет последней, и её никто не держит", ids(take(con)), nr(24, 25, 30, 31, 32))
        for n in range(40, 65):
            con.execute("INSERT INTO app_in(id, clinic_id, kind, kid, enc, ct, at) VALUES(?,'c1','cerere',?,?,?,?)", (_id(n), K1["kid"], ENC, CT, phones.ts(NOW)))
        for n in range(70, 90):
            send(con, a, n)
        got = take(con)
        res.check("поручений полно — заявкам десять мест, вместе двадцать", ([k["kind"] for k in got["items"]].count("cerere"), len(got["items"]), got["more"]), (10, 20, True))
        ask = {"kid": K1["kid"], "kinds": ["cerere"]}
        got = porunci.take(con, _row(con), PC1, ask, NOW, {})[1]
        res.check("программе, которая поручений не назвала, их не отдают", {i["kind"] for i in got["items"]}, {"cerere"})
        res.check("пустой ключ — телефоны видны, посылок нет", (len((got := take(con, kid=""))["phones"]), got["items"]), (2, []))
    with _mem() as con, on():
        gata(con)
        a = link(con)
        for n in range(1, 26):
            send(con, a, n)
        res.check("без ответа двадцать первых не уступают следующим", (ids(take(con)), ids(take(con))), (nr(*range(1, 21)),) * 2)
        send(con, a, 26, retrage=_id(1))
        res.check("отзыв проходит вперёд двадцати застрявших", ids(take(con)), nr(26, *range(1, 20)))
    with _mem() as con, on():
        gata(con)
        who = [link(con) for _ in range(3)]
        for k, w in enumerate(who):
            for n in range(20):
                send(con, w, 100 * (k + 1) + n, ct=MOST)
        got = take(con)
        res.check("забор — от каждого телефона поровну", sorted([i["tel"] for i in got["items"]].count(w[0]) for w in who), [6, 7, 7])
        size = len(json.dumps(got, ensure_ascii=False, separators=(",", ":")).encode())
        res.ok("самый большой забор укладывается в предел программы", size + 50 * 80 < 128 * 1024, str(size))
    with _mem() as con, on():
        gata(con)
        a = link(con)

        def program(kinds: list, at) -> list:
            body = {"kid": K1["kid"], "pk": K1["pk"], "kinds": kinds}
            porunci.put_key(con, _row(con), PC1, body, at, {})
            return porunci.take(con, _row(con), PC1, body, at, {})[1]["items"]
        send(con, a, 3)
        old = program(["cerere"], NOW)
        got = [send(con, a, n, now=NOW + n * TICK) for n in (1, 2)]
        old += program(["cerere"], NOW + DAY)
        new = program(KINDS, NOW + 2 * DAY)
        res.check("программа старая: поручения приняты и ждут, после обновления едут в прежнем порядке",
                  (got, old, [i["id"] for i in new], {i["oprit"] for i in new}), (["trimis"] * 2, [], nr(3, 1, 2), {False}))


def suite_raspuns(res: Result) -> None:
    """Ответ: исполненное хранится, ответ заменяется, чужая клиника мимо; телефону едет только разница."""
    with _mem() as con, on():
        gata(con)
        gata(con, "c2", K2)
        a, b = link(con), link(con, "receptie")
        for n in (1, 2, 3):
            send(con, a, n)
        res.check("якорь: до забора «trimis»", states(con, a, 1), [("trimis", False)])
        take(con)
        res.check("программа взяла — телефон это видит без всякого ответа", states(con, a, 1), [("luat", True)])
        res.check("чужая клиника на поручение не ответит", (reply(con, 1, cid="c2")["gone"], states(con, a, 1)), (nr(1), [("luat", True)]))
        bad = ({"ct": "x"}, {"enc": None}, {"id": "x"}, {"ct": b64(b"1" * 4097)}, {"ct": ""})
        res.check("кривой ответ — весь мимо", [reply(con, 1, **o).get("code") for o in bad], ["bad_json"] * len(bad))
        items = [{"id": _id(1), "st": "intrat", "enc": ENC, "ct": REPLY}, {"id": _id(50), "st": "open"}, {"id": _id(2), "st": "necitit"}]
        got = porunci.answers(con, _row(con), {"items": items}, NOW)[1]
        res.check("поручения и заявка в одном ответе", (got["done"], got["gone"]), (nr(1, 2), nr(50)))
        res.check("больше пятидесяти — отказ", code_of(porunci.answers(con, _row(con), {"items": items[:1] * 51}, NOW)), "bad_json")
        res.check("исполненное с сервера не стирается", con.execute("SELECT enc, ct FROM porunci WHERE id=?", (_id(1),)).fetchone()[:], (ENC, BODY))
        res.check("исполненное программе само не возвращается", ids(take(con)), nr(3))
        row = next(r for r in stare(con, a, 1, 2)["rand"] if r["id"] == _id(1))
        res.check("ответ едет телефону как есть; «не прочла» — без шифровки", (row, states(con, a, 2)),
                  ({"id": _id(1), "st": "intrat", "luat": True, "s": 1, "enc": ENC, "ct": REPLY}, [("necitit", True)]))
        amp = porunci.amprenta("intrat", True, REPLY)
        res.check("что телефон уже знает, второй раз не едет", (len(amp), stare(con, a, 1, amp=amp)["rand"]), (8, []))
        res.check("«взято» известно — не едет и оно", stare(con, a, 3, amp=porunci.amprenta("luat", True, ""))["rand"], [])
        two = b64(b"\x0b" * 528)
        reply(con, 1, "inchis", ct=two, now=NOW + DAY)
        res.check("вопрос закрыли в программе: ответ заменён", [(r["st"], r["ct"] == two) for r in stare(con, a, 1, amp=amp)["rand"]], [("inchis", True)])
        res.check("чужой телефон своей клиники — «не знаю»", states(con, b, 1), ["lipsa"])
        con.execute("INSERT INTO devices(id, clinic_id, first_seen_at, last_seen_at) VALUES(?, 'c1', ?, ?) ON CONFLICT(id) DO UPDATE SET last_seen_at=excluded.last_seen_at",
                    (PC1, phones.ts(NOW), phones.ts(NOW)))
        res.check("номер, которого сервер не знает, и час связи программы", ((got := stare(con, a, 77))["lipsa"], got["prog_at"]), (nr(77), phones.ts(NOW)))
        bad = ("x", [["x", ""]], [[_id(1)]], [[_id(1), None]], [[_id(1), ""]] * 201, None)
        res.check("кривой вопрос о состояниях", [code_of(porunci.stare(con, a[1], {"tel": a[0], "am": x}, NOW)) for x in bad], ["unknown"] * len(bad))
        copii._asks.clear()
        con.execute("DELETE FROM porunci")
        res.check("базу сервера вернули из копии: телефон прислал пропавшее сам", (states(con, a, 1), send(con, a, 1), ids(take(con))), (["lipsa"], "trimis", nr(1)))
        phones.phone_off(con, _row(con), {"id": a[0]}, NOW)
        got = take(con)["items"]
        res.check("телефон отключили — ждущее едет программе с отметкой", [(i["id"], i["oprit"]) for i in got], [(_id(1), True)])
        res.check("отключённому — ни состояний", stare(con, a, 1)["code"], "phone_off")
        con.execute("DELETE FROM phones WHERE id=?", (a[0],))
        res.check("и когда строки телефона уже нет", [i["oprit"] for i in take(con)["items"]], [True])


def suite_again(res: Result) -> None:
    """Базу клиники вернули: исполненное едет снова в прежнем порядке; стёртое — никогда."""
    with _mem() as con, on():
        gata(con)
        gata(con, "c2", K2)
        a, b = link(con), link(con, "receptie")
        for n, who in ((1, a), (2, b), (3, a), (4, a), (5, b)):
            send(con, who, n, now=NOW + n * TICK)
        take(con)
        for n in range(1, 6):
            reply(con, n)
        res.check("якорь: всё исполнено, забирать нечего", ids(take(con)), [])
        res.check("не последняя страница ничего не отдаёт", (again(con, (1,), False)["n"], ids(take(con))), (0, []))
        res.check("последняя: едет всё, чего в базе нет", (again(con, (4,))["n"], ids(take(con))), (3, nr(2, 3, 5)))
        res.check("пока нового ответа нет, телефон видит прежний", states(con, a, 3), [("intrat", True)])
        reply(con, 3)
        res.check("исполнено снова — больше не едет", ids(take(con)), nr(2, 5))
        sterge(con, 2, 1)
        res.check("стёртое по просьбе программы по `again` не возвращается", (again(con)["n"], ids(take(con))), (3, nr(3, 4, 5)))
        res.check("стёрты шифровка и ответ, номер помнится", (con.execute("SELECT enc, ct, res_enc, res_ct FROM porunci WHERE id=?", (_id(1),)).fetchone()[:], states(con, a, 1)),
                  (("",) * 4, [("sters", True)]))
        res.check("телефон прислал стёртое ещё раз — «стёрто», не новое", (send(con, a, 1), _id(1) in ids(take(con))), ("sters", False))
        res.check("ответ на стёртое принят и ничего не вернул", (reply(con, 1)["done"], states(con, a, 1), lipsesc(con)), (nr(1), [("sters", True)], 3))
        res.check("незнакомый номер — тоже сделано; повтор безвреден", (sterge(con, 88, 1, 1)["done"]), nr(88, 1))
        again(con, (3, 4, 5))
        res.check("всё названо — всё снято с возврата", ids(take(con)), [])
        again(con, (3,), False)
        res.check("страница оборванной серии через час не в счёт", (again(con, (4,), now=NOW + timedelta(hours=1))["n"], ids(take(con))), (2, nr(3, 5)))
        res.check("ключ чужой или кривой, кривое тело", [again(con, kid=K2["kid"]).get("code"), sterge(con, 3, kid=K2["kid"]).get("code"), again(con, cid="c2", kid=K1["kid"]).get("code"),
                                                         porunci.again(con, _row(con), {"kid": K1["kid"], "am": ["x"], "gata": True}, NOW)[1].get("code"),
                                                         porunci.again(con, _row(con), {"kid": K1["kid"], "am": [], "gata": 1}, NOW)[1].get("code"),
                                                         porunci.sterge(con, _row(con), {"kid": K1["kid"], "am": nr(1) * 2001}, NOW)[1].get("code")],
                  ["key_elsewhere"] * 3 + ["bad_json"] * 3)
        porunci.sterge(con, _row(con, "c2"), {"kid": K2["kid"], "am": nr(3)}, NOW)
        res.check("чужая клиника чужого номера не сотрёт", states(con, a, 3), [("intrat", True)])
        send(con, a, 10)
        send(con, a, 11, retrage=_id(10))
        again(con)
        res.check("снятое отзывом и ни разу не взятое не всплывает", _id(10) in ids(take(con)), False)
        reply(con, 11, "inchis")
        for n, who, back, first, late in ((20, a, 21, "intrat", "inchis"), (22, b, 23, "inchis", "intrat")):
            send(con, who, n)
            take(con)
            reply(con, n, first)
            send(con, who, back, retrage=_id(n))
            take(con)
            reply(con, back, late)
        again(con, (3, 4, 5, 10, 11))
        res.check("опоздавший отзыв едет после исполненного, успевший — раньше снятого", ids(take(con)), nr(23, 20, 21, 22))
        res.check("на пятнадцатый день возвращать нечего", again(con, now=NOW + 15 * DAY)["n"], 0)


def suite_termene(res: Result) -> None:
    """14 дней шифровке, 30 — номеру; на границах, до чистки и после неё."""
    for swept in (False, True):
        when = "после чистки" if swept else "до чистки"
        with _mem() as con, on():
            gata(con)
            a = link(con)
            send(con, a, 1)
            take(con)
            send(con, a, 2)
            send(con, a, 3)
            reply(con, 3)

            def at(delta: timedelta) -> tuple:
                if swept:
                    porunci.purge(con, NOW + delta)
                return states(con, a, 1, 2, 3, now=NOW + delta), ids(take(con, NOW + delta)), lipsesc(con)
            got = at(14 * DAY - TICK)
            res.check(f"{when}: до четырнадцати дней всё на месте", (got[0], got[2]), ([("luat", True), ("trimis", False), ("intrat", True)], 3))
            con.execute("UPDATE porunci SET taken_at=NULL WHERE id=?", (_id(2),))
            got = at(14 * DAY)
            res.check(f"{when}: ровно четырнадцать — «не дошло», и видно, брала ли программа; прежний ответ верен", got[0], [("tarziu", True), ("tarziu", False), None])
            res.check(f"{when}: просроченное программе не едет", got[1], [])
            res.check(f"{when}: ответить на просроченное нельзя", (reply(con, 1, now=NOW + 14 * DAY)["gone"], reply(con, 3, now=NOW + 14 * DAY)["gone"]), (nr(1), nr(3)))
            res.check(f"{when}: старое, присланное заново, новым не становится", send(con, a, 1, now=NOW + 14 * DAY), "tarziu")
            porunci.purge(con, NOW + 14 * DAY)
            res.check(f"{when}: чистка стёрла все шифровки, номера целы", (lipsesc(con), con.execute("SELECT count(*) FROM porunci").fetchone()[0]), (0, 3))
            porunci.purge(con, NOW + 30 * DAY - TICK)
            keep = con.execute("SELECT count(*) FROM porunci").fetchone()[0]
            porunci.purge(con, NOW + 30 * DAY)
            res.check(f"{when}: номера — тридцать дней", (keep, con.execute("SELECT count(*) FROM porunci").fetchone()[0]), (3, 0))
    with _mem() as con, on():
        gata(con)
        a = link(con)
        send(con, a, 1)
        send(con, a, 2)
        reply(con, 2)
        stop = lambda st, at: (con.execute("UPDATE copii SET stare=?", (st,)), porunci.purge(con, NOW + at))      # noqa: E731
        stop("oprita", 3 * DAY)
        stop("prima", 4 * DAY - TICK)
        stop("se_sterge", 4 * DAY)
        stop("oprita", 5 * DAY - TICK)
        res.check("телефоны выключили: сутки от выключения программа ещё забирает принятое", (ids(take(con, NOW + 5 * DAY - TICK)), lipsesc(con)), (nr(1), 2))
        stop("oprita", 5 * DAY)
        res.check("через сутки шифровок нет", (lipsesc(con), [r[0] for r in con.execute("SELECT st FROM porunci ORDER BY seq")]), (0, ["tarziu", "intrat"]))
    with _mem() as con, on():
        gata(con)
        a = link(con)
        send(con, a, 1)
        send(con, a, 2)
        reply(con, 2)
        porunci.put_key(con, _row(con), PC2, {"kid": K2["kid"], "pk": K2["pk"], "kinds": KINDS, "take_over": True}, NOW, {})
        res.check("ключ клиники сменили: ждавшее прежний ключ — «не дошло», исполненное цело", [r[0] for r in con.execute("SELECT st FROM porunci ORDER BY seq")], ["tarziu", "intrat"])


def suite_push(res: Result) -> None:
    """Уведомление — только о том, что не вошло, автору и один раз; в нём нет ни имени, ни часа, ни врача."""
    stand = Stand()
    private, _ = push.generate()
    try:
        with _mem() as con, on(), _wire(private, stand.url):
            gata(con)
            a, b = link(con), link(con, "receptie")
            sub = _phone(stand.url + "/a")[2]
            res.check("сверка выключенное не включает, нажатие — включает",
                      [phones.subscribe(con, a[1], sub["endpoint"], sub["p256dh"], sub["auth"], NOW, known=k) for k in (True, False, True)], [False, True, True])
            for n in range(1, 8):
                send(con, a, n)
            send(con, a, 8, fel="v")
            send(con, b, 9)
            take(con)
            for n, st in ((1, "intrat"), (2, "nu_a_intrat"), (3, "inchis"), (4, "necitit"), (8, "nu_a_intrat"), (9, "nu_a_intrat"), (2, "nu_a_intrat")):
                reply(con, n, st)
            out = lambda: [r[:] for r in con.execute("SELECT phone_id, kind, key FROM phone_out ORDER BY id")]      # noqa: E731
            res.check("вошедшее молчит; не вошло — автору и один раз; пачка и телефон без подписки молчат", out(),
                      [(a[0], "por_nu", _id(2)), (a[0], "por_nu", _id(4))])
            res.check("показано на экране — ждавшее уведомление снято; чужое поручение телефон не тронет",
                      ([porunci.aratat(con, w[1], {"tel": w[0], "id": _id(n)}, NOW) for w, n in ((a, 4), (b, 2))], out()), ([phones.OK] * 2, [(a[0], "por_nu", _id(2))]))
            reply(con, 4, "necitit")
            res.check("повтор ответа о показанном второй раз не звонит", len(out()), 1)
            res.check("кривой номер показанного", code_of(porunci.aratat(con, a[1], {"tel": a[0], "id": "x"}, NOW)), "unknown")
            send(con, a, 10)
            send(con, a, 11)
            send(con, a, 12, retrage=_id(11))
            send(con, a, 13, fel="v")
            send(con, a, 14)
            con.execute("UPDATE phones SET seen_at=?", (phones.ts(NOW + 13 * DAY),))
            porunci.aratat(con, a[1], {"tel": a[0], "id": _id(14)}, NOW + 14 * DAY)
            for _ in range(2):
                porunci.purge(con, NOW + 14 * DAY)
            res.check("не дошло: только о том, чего никто не брал, не отзывал и не видел, и один раз", out()[1:], [(a[0], "por_tarziu", _id(10)), (a[0], "por_tarziu", _id(12))])
            seen = [json.loads(r[0])["notification"] for r in con.execute("SELECT payload FROM phone_out")]
            url = config.TEL_URL.rstrip("/") + "/app/zi"
            res.check("тексты и адрес — из списка", {(n["title"], n["body"], n["navigate"]) for n in seen},
                      {("Nu a intrat în jurnal", "O modificare făcută de pe telefon nu s-a înscris. Deschideți DentPilot ca să o rezolvați.", url), ("Nu a ajuns la clinică", "O modificare făcută de pe telefon nu a fost primită. Deschideți DentPilot.", url)})
            res.check("ни телефона, ни клиники, ни цифр в словах", [n for n in seen if any(x in json.dumps(n) for x in (a[0], "c1", "Clinica")) or any(c.isdigit() for c in n["title"] + n["body"])], [])
            ready(con, "c2", key=K2)
            c = link(con, cid="c2", cookie=a[1], key=K2)
            phones.subscribe(con, a[1], sub["endpoint"], sub["p256dh"], sub["auth"], NOW)
            send(con, a, 20)
            reply(con, 20, "nu_a_intrat")
            res.ok("клиник две — текст начинается именем клиники, и только им",
                   json.loads(con.execute("SELECT payload FROM phone_out ORDER BY id DESC").fetchone()[0])["notification"]["body"] == "Clinica: o modificare făcută de pe telefon nu s-a înscris. Deschideți DentPilot ca să o rezolvați.")
            res.check("чистка очереди — тридцать дней", (push.purge(con, NOW), push.purge(con, datetime.now(timezone.utc) + 31 * DAY) >= 4, out()), (0, True, []))
            assert c
        try:
            push.ring(None, {}, "paid", "x")
            said = ""
        except ValueError as e:
            said = type(e).__name__
        res.check("чужое событие в очередь телефона не ставится", said, "ValueError")
    finally:
        stand.close()


# ---------- заявки пациентов: поручения им не мешают ----------


def _seed(s: Server, now: datetime) -> str:
    """Очередь заявок: просроченная, под чужим ключом, уже забранная и двадцать две новых → время заявок."""
    at = (now - 5 * DAY).strftime("%Y-%m-%dT%H:%M:%SZ")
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
    """Тот же разговор, как его ведёт сервер без телефонов; `rez` — что сказано о них."""
    text = lambda d: json.dumps(d, ensure_ascii=False, separators=(",", ":"))      # noqa: E731
    mode = {"visible": True, "on": True}
    copy = {"copie": {"on": True, "acord": True, "max": rez["max"], "stare": "oprita", "cur": 0, "epoca": "", "gen": 0, "oameni": 0, "peste_la": None,
                      "fise": []}} if rez["on"] else {}
    away = {"cereri": mode, **({"rez": rez} if rez["on"] else {})}
    item = lambda n: {"id": _id(n), "kind": "cerere", "v": 1, "kid": K1["kid"], "enc": ENC, "ct": CT, "phone": "", "at": at, "src": ""}      # noqa: E731
    got = lambda more, *ns: (200, text({"ok": True, "more": more, "phones": [], "rez": rez, "cereri": mode, "items": [item(n) for n in ns], **copy}))      # noqa: E731
    no = lambda http, code, **extra: (http, text({"ok": False, "code": code, "text": plicuri.CODES[code][1], **extra}))      # noqa: E731
    first = (3, *range(4, 23))
    return [got(True, *range(4, 24)), got(True, 24, 25, *first[:18]), got(True, *first), got(False),
            (200, text({"ok": True, "done": [_id(4), _id(5)], "gone": [_id(77)]})), no(400, "bad_json"), no(400, "bad_json"), (200, '{"ok":true}'),
            no(400, "bad_key"), no(409, "key_elsewhere", **away), no(409, "key_elsewhere", **away), (200, '{"ok":true,"lost":1}'),
            (200, '{"ok":true,"lost":20}')]       # отмеченная «fals» закрыта сразу: под прежним ключом она не осталась


EXTRA = {"items": [{"id": _id(9), "st": "open", "res": "ok"}]}


def suite_cereri(res: Result) -> None:
    """Ответы программе о заявках — байт в байт прежние, открыты телефоны или нет."""
    key = {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}
    now = datetime.now(timezone.utc)
    with _switched(True) as env, Server(env=env) as s:
        _open(s)
        _post(Client(s.url), "/v1/app/key", key, _prog())
        at = _seed(s, now)
        res.check("телефоны закрыты: разговор о заявках прежний", _talk(s), _said(at, {"on": False, "roles": [], "max": 0}))
        _sql(s, "UPDATE app_in SET kid=?", K2["kid"])
        got = _post(Client(s.url), "/v1/app/answer", {"items": [{"id": _id(9), "st": "intrat", "enc": ENC, "ct": REPLY}]}, _prog(PC2))
        res.check("телефоны закрыты: ответа на поручение сервер не знает", (got[0], got[1].get("code")), (400, "bad_json"))
        res.check("лишнее поле заявке не мешает, телефоны закрыты", _post(Client(s.url), "/v1/app/answer", EXTRA, _prog(PC2)), (200, {"ok": True, "done": nr(9), "gone": []}))
    with switched() as env, Server(env=env) as s:
        _open(s)
        _post(Client(s.url), "/v1/app/key", key, _prog())
        at = _seed(s, now)
        res.check("телефоны открыты: иначе сказано только о них", _talk(s), _said(at, {"on": True, "roles": ["director", "receptie", "medic"], "max": 3}))
        _sql(s, "UPDATE app_in SET kid=?", K2["kid"])
        res.check("лишнее поле заявке не мешает, телефоны открыты", _post(Client(s.url), "/v1/app/answer", EXTRA, _prog(PC2)), (200, {"ok": True, "done": nr(9), "gone": []}))
    with _mem() as con, on(cereri=False):
        ready(con, tier="basic")
        far = {"kid": K2["kid"], "pk": K2["pk"], "kinds": KINDS}
        ask = lambda: [f(con, _row(con), PC2, far, NOW, {})[1].get("rez") for f in (porunci.take, porunci.put_key)]      # noqa: E731
        open_, _ = ask(), con.execute("UPDATE subscriptions SET valid_until='2026-01-01T00:00:00Z'")
        res.check("отказ новому компьютеру о телефонах говорит то же, что забор: вариант клиники, без лицензии — нет", (open_, ask()),
                  ([{"on": True, "roles": ["director", "receptie", "medic"], "max": 1}] * 2, [{"on": False, "roles": [], "max": 0}] * 2))
    orders = []
    for busy in (False, True):
        with _mem() as con, on():
            gata(con)
            a = link(con)
            for n in range(1, 16):
                con.execute("INSERT INTO app_in(id, clinic_id, kind, kid, enc, ct, at) VALUES(?,'c1','cerere',?,?,?,?)", (_id(n), K1["kid"], ENC, CT, phones.ts(NOW)))
            for n in range(50, 55) if busy else ():
                send(con, a, n)
            orders.append([[i["id"] for i in take(con)["items"] if i["kind"] == "cerere"] for _ in range(2)])
    res.check("поручения рядом порядок заявок не меняют", orders, [[nr(*range(1, 16))] * 2] * 2)
    with _mem() as con, on():
        gata(con)
        a = link(con)
        send(con, a, 99)
        there = take(con)
        phones.ON = False
        got = take(con)
        phones.ON = True
        res.check("закрыли после подключений: программе ни о телефонах, ни поручений; телефон цел",
                  (len(there["phones"]), ids(there), got["phones"], got["items"], got["rez"]["on"], ids(take(con))), (1, nr(99), [], [], False, nr(99)))


# ---------- живой сервер ----------


def _tel(c: Client, path: str, body: dict, **h) -> tuple:
    return _post(c, "/app/api/" + path, body, h)


def _wait(cond) -> bool:
    for _ in range(50):
        if cond():
            return True
        time.sleep(0.1)
    return False


def suite_server(res: Result) -> None:
    """Весь путь по сети двумя двойниками; что видно в журнале и на `/health`; уведомление уходит и снимается."""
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
            for x in (h, h2):
                _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, x)
                _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "prima", "n": 0, "total": 0}, x)
            pid, far = link_http(prog, tel), link_http(prog, other, h=h2)
            cookie = next(k for k in tel.jar)
            res.check("кука: только сервером, свой путь, тридцать дней", (cookie.name, cookie.path, cookie.has_nonstandard_attr("HttpOnly"),
                                                                      29 * 86400 < cookie.expires - datetime.now().timestamp() <= 30 * 86400), ("dp_tel", "/", True, True))
            key, secret, sub = _phone(stand.url + "/push/tel")
            _, bad = _tel(tel, "phone/push", _sub_json({**sub, "endpoint": "https://evil.example/x"}))
            res.check("подписка: чужая служба — отказ, своя — записана", (bad["code"], _tel(tel, "phone/push", _sub_json(sub))[1]), ("unknown", {"ok": True, "on": True}))
            one = {"tel": pid, **parcel(1)}
            res.check("чужой Origin, без куки, велико", [_tel(tel, "porunci", one, Origin="https://evil.example")[1]["code"], _tel(Client(s.url), "porunci", one)[1]["code"],
                                                       _tel(tel, "porunci", {**one, "ct": "A" * 9000})[1]["code"]], ["unknown", "phone_lipsa", "too_big"])
            got = _tel(tel, "porunci", one)
            res.check("поручение отправлено", (got[0], got[1]["st"]), (200, "trimis"))
            ask = {"tel": pid, "am": [[_id(1), ""]]}
            res.check("чужому телефону — ни строки, ни чужим номером", [_tel(other, "porunci/stare", b)[1].get("code") or _tel(other, "porunci/stare", b)[1]["lipsa"] for b in (ask, {**ask, "tel": far})],
                      ["phone_lipsa", nr(1)])
            before = _dump(s)
            got = [tel.get(p).status for p in (f"/app/api/copy/cur?tel={pid}", f"/app/api/chei?tel={pid}", "/app/api/phone/keep", "/app/api/link/x", "/health")]
            res.ok("ни один GET телефона не пишет", got[0] == 200 and _dump(s) == before, str(got))
            most = {"tel": pid, "am": [[_id(1), ""]] + [[_id(n), "0" * 8] for n in range(1000, 1199)]}
            got = _tel(tel, "porunci/stare", most)
            res.check("двести номеров проходят, вопрос ничего не пишет", (got[0], [r["st"] for r in got[1]["rand"]], len(got[1]["lipsa"]), _dump(s) == before), (200, ["trimis"], 199, True))
            res.check("вопрос ровно в 16 КиБ проходит", _tel(tel, "porunci/stare", json.dumps(most).encode().ljust(16384))[0], 200)
            res.check("предел вопроса — 16 КиБ, поручения — 8", [_tel(tel, p, b"[" * n)[1]["code"] for p, n in (("porunci/stare", 16385), ("porunci", 8193))], ["too_big"] * 2)
            res.check("подписка телефону нужна", json.loads(tel.get("/app/api/phone/keep").body)["keep"], True)
            health = tel.get("/health").body
            res.ok("на /health ничего о телефонах", not any(x in health for x in ("phone", "rez", "tel", "porunc")), health)
            data = _post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, h)[1]
            res.check("программа: поручение и телефон", (ids(data), data["items"][0]["tel"], data["phones"]), (nr(1), pid, [{"id": pid, "state": "on", "want": False}]))
            nu = lambda n: _post(prog, "/v1/app/answer", {"items": [{"id": _id(n), "st": "nu_a_intrat", "enc": ENC, "ct": REPLY}]}, h)      # noqa: E731
            nu(1)
            _wait(lambda: stand.seen)
            text = json.loads(_decrypt(stand.seen[0][3], key, secret)[0]) if stand.seen else {}
            res.check("уведомление ушло на этот телефон", text.get("notification", {}).get("title"), push.TEXTS["por_nu"][0])
            res.check("Topic службе не шлётся", [r for r in stand.seen if "topic" in {str(k).lower() for k in dict(r[2])}] if stand.seen else None, [])
            res.check("телефон получил ответ и сказал, что показал", (_tel(tel, "porunci/stare", ask)[1]["rand"][0]["ct"], _tel(tel, "porunci/seen", {"tel": pid, "id": _id(1)})), (REPLY, (200, {"ok": True})))
            res.check("база клиники вернулась, поручение едет снова; стёрли — нет",
                      (_post(prog, "/v1/app/again", {"kid": K1["kid"], "am": [], "gata": True}, h)[1], ids(_post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, h)[1]),
                       _post(prog, "/v1/app/porunci/sterge", {"kid": K1["kid"], "am": nr(1)}, h)[1], ids(_post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, h)[1])),
                      ({"ok": True, "n": 1}, nr(1), {"ok": True, "done": nr(1)}, []))
            big = {"kid": K1["kid"], "am": nr(*range(2000, 4000)), "gata": True}
            res.check("две тысячи номеров проходят в предел тела", (len(json.dumps(big, separators=(",", ":"))) < plicuri.BODY_MAX, _post(prog, "/v1/app/again", big, h)[0]), (True, 200))
            stand.status = 410
            _tel(tel, "porunci", {"tel": pid, **parcel(2)})
            nu(2)
            _wait(lambda: _sql(s, "SELECT endpoint FROM phones WHERE id=?", pid) == [(None,)])
            res.check("служба сказала «подписки нет» — снята", _sql(s, "SELECT endpoint FROM phones WHERE id=?", pid), [(None,)])
            _tel(tel, "porunci", {"tel": pid, **parcel(3)})
            res.check("отключить сам: кука снята, программа узнаёт и получает ждавшее", (_tel(tel, "phone/off", {})[1], len(tel.jar),
                                                                                (got := _post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, h)[1])["phones"][0]["state"],
                                                                                [(i["id"], i["oprit"]) for i in got["items"]]),
                      ({"ok": True, "left": 0, "keep": False}, 0, "off", [(_id(3), True)]))
            res.check("тело программы сверх 64 КиБ", [_post(prog, p, b"[" * 65537, h)[1]["code"] for p in ("/v1/app/again", "/v1/app/porunci/sterge", "/v1/app/link/new")], ["too_big"] * 3)
            log = s.log()
            res.ok("журнал доступа без номеров, ключей, шифровок, куки и подписки",
                   "/app/api/porunci/stare" in log and "/v1/app/again" in log and "Traceback" not in log
                   and not any(x in log for x in (BODY[:24], REPLY[:24], K1["pk"][:24], cookie.value, _id(1), "/push/tel", pid, far)), log[-2500:])
            res.check("журнал клиники: подпись и вид доступа", {d for d, in _sql(s, "SELECT detail FROM audit WHERE what LIKE 'rez_%'")}, {"Android · Chrome, director"})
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
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "prima", "n": 0, "total": 0}, _prog())
        pid = link_http(prog, tel)
        js = {"Content-Type": "application/json"}
        for path, body in (("porunci", {"tel": pid, **parcel(1)}), ("porunci/seen", {"tel": pid, "id": _id(1)}), ("phone/push/off", {})):
            waits(res, s, f"/app/api/{path}", lambda path=path, body=body: tel._do(f"/app/api/{path}", json.dumps(body).encode(), js), 200)
        for op, body in (("take", {"kid": K1["kid"], "kinds": KINDS}), ("answer", {"items": [{"id": _id(1), "st": "necitit"}]}), ("again", {"kid": K1["kid"], "am": [], "gata": True}),
                         ("porunci/sterge", {"kid": K1["kid"], "am": nr(1)}), ("link/new", {"kid": K1["kid"], "role": "director", "om": om_nou()}), ("phone/off", {"id": pid})):
            waits(res, s, f"/v1/app/{op}", lambda op=op, body=body: prog._do(f"/v1/app/{op}", json.dumps(body).encode(), {**js, **_prog()}), 200)
        _quiet(res, s)


def suite_jobs(res: Result) -> None:
    """Ежечасный проход зовёт чистку; её сбой — словом, без строки базы, и уведомлений не держит."""
    calls, saved = [], (porunci.purge, jobs.db.connect, jobs.settle_cards, jobs._push, jobs.cereri.hourly)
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
        porunci.purge = lambda con, now: calls.append("purge") or 3
        res.check("проход: чистка поручений и заявок, потом уведомления", (jobs.cards().cereri, calls), (5, ["purge", "push"]))

        def boom(con, now):
            raise RuntimeError("ct=" + BODY)
        porunci.purge = boom
        rep = jobs.cards()
        res.check("сбой чистки: тип словом, уведомления ушли", (rep.failed, calls[-1], any(BODY[:20] in x for x in heard), any("RuntimeError" in x for x in heard)),
                  ([("porunci", "RuntimeError")], "push", False, True))
    finally:
        porunci.purge, jobs.db.connect, jobs.settle_cards, jobs._push, jobs.cereri.hourly = saved
        logging.getLogger("cloud.jobs").removeHandler(grab)


SUITES = [
    ("Поручения: шаг 36 и удаление", suite_schema),
    ("Поручения: приём", suite_primeste),
    ("Поручения: порядок забора", suite_ordine),
    ("Поручения: ответ и состояния", suite_raspuns),
    ("Поручения: возврат из копии и стирание", suite_again),
    ("Поручения: сроки", suite_termene),
    ("Поручения: уведомления", suite_push),
    ("Поручения: чистка по часам", suite_jobs),
    ("Поручения: замок записи", suite_lock),
    ("Поручения: заявки пациентов — прежние", suite_cereri),
    ("Поручения: весь путь по сети", suite_server),
]
