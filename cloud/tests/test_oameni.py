"""Люди с телефоном (oameni.py, jumatati.py): список программы, места, метки прав, половины PIN, возврат базы, предел фиш."""
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import archive, auth, config, copii, db, jumatati, oameni, phones, porunci, tools  # noqa: E402
from test_catalog import NOW, _clinic, _mem, _row  # noqa: E402
from test_cereri import CT, ENC, K1, K2, KINDS, PC1, WIRE, _id, _open, _post, _prog  # noqa: E402
from test_copii import base, body, card, stare, tel  # noqa: E402
from test_depozit import T1, T2, T3  # noqa: E402
from test_patient import _dump  # noqa: E402
from test_phones import b64, code_of, half, link, link_http, om_nou, on, pin, optiune_srv, ready, states, switched, take  # noqa: E402

DAY = timedelta(days=1)


def om_row(om: str, t=(), tels=(), ramane: bool = False, lim: int = 500) -> dict:
    return {"om": om, "t": list(t), "tel": list(tels), "ramane": ramane, "lim": lim}


def cheie(pid: str, seq: int, s: int = 1, ct: str = CT) -> dict:
    return {"tel": pid, "seq": seq, "s": s, "enc": ENC, "ct": ct}


def people(*rows, kid: str = K1["kid"], gen: int = 1, chei=(), **over) -> dict:
    return {"kid": kid, "gen": gen, "v": {"zi": 1}, "oameni": list(rows), "chei": list(chei), **over}


def send(con, *rows, cid: str = "c1", now=NOW, **over) -> dict:
    return {"code": "ok", **copii.oameni_noi(con, _row(con, cid), people(*rows, **over), now)[1]}


def _phone(con, pid: str):
    return con.execute("SELECT * FROM phones WHERE id=?", (pid,)).fetchone()


def _kill_files() -> None:
    for tail in ("", "-wal", "-shm"):
        Path(f"{jumatati._path()}{tail}").unlink(missing_ok=True)


def suite_schema(res: Result) -> None:
    """Шаг 35: обрыв на середине и повтор; сервер не заводит места для имени человека."""
    with _mem(34) as con:
        _clinic(con)
        cols = lambda t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")}      # noqa: E731
        before = cols("phones")
        con.execute("ALTER TABLE phones ADD COLUMN om TEXT NOT NULL DEFAULT ''")
        for _ in range(2):
            db.apply_step(con, 35)
        res.ok("шаг после обрыва и повтора: колонки и таблицы на месте", {"om", "why", "pin_at", "chei_ct", "fise_n", "mutat_at"} <= cols("phones") - before
               and {"peste_la", "verif"} <= cols("copii") and con.execute("SELECT pas FROM copii_meta").fetchone()[0] == 0)
        res.check("таблица людей: номер, метки, предел — и ничего о самом человеке", cols("oameni"), {"clinic_id", "om", "t", "ramane", "lim", "on_at", "off_at"})
    res.ok("удаление клиники: люди и телефоны раньше самой клиники", archive.CLEARED.index("oameni") < archive.CLEARED.index("phones"))


def suite_lift(res: Result) -> None:
    """Сервер на схеме 31 или 33 поднимается до 35 одним стартом; номер, занятый чужим шагом, он бы молча пропустил."""
    theirs = {"phones", "phone_links", "phone_snaps", "phone_out", "link_phones"}
    need = theirs | {"copii", "oameni", "copii_meta"}
    keep = config.DB_PATH, db.SCHEMA_VERSION
    with tempfile.TemporaryDirectory(prefix="dp_step35_") as d:
        config.DB_PATH = Path(d, "c.db")

        def start(last: int, back: int = 0) -> tuple:
            if back:
                with closing(sqlite3.connect(config.DB_PATH)) as con, con:
                    con.execute("UPDATE schema_meta SET value=? WHERE key='version'", (str(back),))
            db.SCHEMA_VERSION = last
            try:
                db.init()
            except sqlite3.OperationalError as e:
                return ("сервер не встал", str(e))
            with closing(sqlite3.connect(config.DB_PATH)) as con:
                cols = lambda t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")}      # noqa: E731
                return (con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0],
                        need & {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")},
                        "pauza" in cols("clinic_cards"), {"om", "pin_at"} <= cols("phones"), "verif" in cols("copii"))
        try:
            res.check("схема 31: перерыв есть, наших таблиц ещё нет", start(31), ("31", set(), True, False, False))
            res.check("следующий старт: телефоны, копия и люди на месте", start(35), ("35", need, True, True, True))
            res.check("шаги с 32 по 35 повторены с любого места — ничего не сломано", [start(35, back) for back in (31, 32, 33, 34)], [("35", need, True, True, True)] * 4)
            config.DB_PATH = Path(d, "c33.db")
            res.check("схема 33: телефоны и визиты есть, копии и людей нет", start(33), ("33", theirs, True, False, False))
            res.check("со схемы 33 следующий старт ставит копию и людей", start(35), ("35", need, True, True, True))
        finally:
            config.DB_PATH, db.SCHEMA_VERSION = keep


def suite_people(res: Result) -> None:
    """Список программы: метки — по человеку, кто не назван — погашен, связка — только новее."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        me, she = om_nou(), om_nou()
        a, sa = link(con, "medic", om=me)
        b, sb = link(con, "director", om=she)
        far, _ = link(con, cid="c2", key=K2)
        res.check("до списка прав нет ни у кого, слово роли ничего не даёт", [copii.metki(con, _phone(con, p)) for p in (a, b)], [frozenset()] * 2)
        got = send(con, om_row(me, [T1, T2], [a]), om_row(she, [T1, T3], [b], True), gen=5)
        res.check("ответ: сколько мест, лишних нет", got, {"code": "ok", "ok": True, "max": 10, "peste": [], "peste_la": None})
        res.check("метки — своего человека", [copii.metki(con, _phone(con, p)) for p in (a, b)], [{T1, T2}, {T1, T3}])
        res.check("список принят и до включения копии, `gen` помнится", (take(con)["copie"]["stare"], take(con)["copie"]["gen"], take(con)["copie"]["oameni"]), ("oprita", 5, 2))
        res.check("`gen` откатили — список не принят", (send(con, om_row(me, [T3], [a]), gen=4)["code"], copii.metki(con, _phone(con, a))), ("stale_g", {T1, T2}))
        res.check("связка нужна своему телефону; чужой и неназванный её не получит",
                  (send(con, om_row(me, [T1, T2], [a]), om_row(she, [T1], [b], True), gen=5, chei=[cheie(a, 2, 3), cheie(far, 9)])["code"],
                   _phone(con, a)["chei_seq"], _phone(con, far)["chei_seq"]), ("ok", 2, 0))
        send(con, om_row(me, [T1, T2], [a]), om_row(she, [T1], [b], True), gen=5, chei=[cheie(a, 1, 9, b64(b"\x09" * 40))])
        res.check("связка старее лежащей её не затирает", (_phone(con, a)["chei_seq"], _phone(con, a)["chei_ct"]), (2, CT))
        stare(con)
        res.check("телефон берёт свою связку, той же второй раз не дают, чужой куке — нет",
                  [copii.chei(con, s, a, h, NOW) for s, h in ((sa, 0), (sa, 2), (sb, 0))],
                  [(200, {"ok": True, "seq": 2, "s": 3, "enc": ENC, "ct": CT}), (204, {}), (401, {"ok": False, "code": "phone_lipsa"})])
        res.check("`cur` называет номер связки", copii.cur(con, sa, a, NOW)[1]["chei"], 2)
        got = send(con, om_row(me, [T1, T2], [a]), om_row(she, [T1], [b], True), gen=5, v={"zi": 1, "porunci": 1})
        res.check("новый вид в `v` принят и дошёл до телефона", (got["code"], copii.cur(con, sa, a, NOW)[1]["v"]), ("ok", {"zi": 1, "porunci": 1}))
        send(con, om_row(she, [T1], [b], True), gen=6)
        res.check("человека в списке нет — телефон погашен, метки сняты", (tel(con, sa, a), _phone(con, a)["why"], copii.metki(con, _phone(con, a)), tel(con, sb, b)),
                  ("phone_off", "program", frozenset(), "prima"))
        res.check("программа узнаёт причину", [p for p in take(con)["phones"] if p["id"] == a], [{"id": a, "state": "off", "why": "program"}])
        send(con, om_row(me, [T1], [b]), om_row(she, [T1], []), gen=6)
        res.check("телефон назван чужому человеку — погашен, а не перешёл", (tel(con, sb, b), _phone(con, b)["om"]), ("phone_off", she))
        res.check("соседняя клиника списком не тронута", states(con, cid="c2", kid=K2["kid"]), {far: "on"})
        res.check("чужой ключ, без ключа, чужая клиника", [send(con, kid=K2["kid"])["code"], send(con, kid=None)["code"], copii.oameni_noi(con, None, people(), NOW)[1]["code"]],
                  ["key_elsewhere", "bad_json", "token_unknown"])


def suite_payload(res: Result) -> None:
    """Список понят наполовину — не принят весь; лишнего поля сервер не хранит."""
    ok, t = om_row("o_000000000abc", [T1], ["t_" + "0" * 16]), "t_" + "0" * 16
    bad = {"om": ["o_", 1, None, "o_000000000abc\n"], "t": [["x"], [T1 + "A"], "x", [T1] * 201, [None]], "tel": ["x", [1], [t] * 51, ["ы"]],
           "ramane": [1, None], "lim": [-1, True, "1", 10 ** 9]}
    res.ok("якорь: годный список принят", oameni.lista(people(ok, chei=[cheie(t, 1)])))
    res.check("кривое поле человека — отказ всему", {k: [oameni.lista(people({**ok, k: v})) for v in vs] for k, vs in bad.items()}, {k: [None] * len(vs) for k, vs in bad.items()})
    res.check("кривая связка — отказ всему", [oameni.lista(people(ok, chei=[{**cheie(t, 1), **x}])) for x in
              ({"seq": 0}, {"seq": True}, {"enc": "x"}, {"ct": ""}, {"ct": b64(b"1" * 16)}, {"ct": b64(b"1" * (oameni.CHEI_CT + 1))}, {"tel": 1})], [None] * 7)
    res.check("кривое тело, один человек дважды, людей без счёта", [oameni.lista(x) for x in (people(ok, ok), people(ok, v=1), people(ok, v={"A": 1}), {**people(), "oameni": 1},
              people(*[om_row(f"o_{n:012d}") for n in range(201)]))], [None] * 5)
    with _mem() as con, on():
        ready(con)
        send(con, {**ok, "nume": "Ion Popescu", "email": "ion@exemplu.md", "uid": "u_17"})
        dump = "\n".join(con.iterdump())
        res.check("имя, почту и учётку, даже присланные, сервер не хранит", ["o_000000000abc" in dump, *(x in dump for x in ("Popescu", "ion@", "u_17"))], [True, False, False, False])


def suite_wire(res: Result) -> None:
    """Общие образцы: список программы и PIN телефона проходят сервер как есть; ответы — с теми же полями."""
    ask, reply = WIRE["mea"]["wire"]["people"]
    pin_ask, pin_reply = WIRE["mea"]["wire"]["half_set"]
    one = ask["oameni"][0]
    with _mem() as con, on():
        ready(con)
        a, s = link(con, om=one["om"], with_pin=False)
        con.execute("UPDATE phones SET id=? WHERE id=?", (one["tel"][0], a))
        a = one["tel"][0]
        http, got = copii.oameni_noi(con, _row(con), ask, NOW)
        res.check("список образца принят, ответ — с его полями", (http, set(got)), (200, set(reply)))
        res.check("метки и связка — байт в байт", (copii.metki(con, _phone(con, a)), {k: _phone(con, a)["chei_" + k] for k in ("seq", "s", "enc", "ct")}),
                  (set(one["t"]), {k: ask["chei"][0][k] for k in ("seq", "s", "enc", "ct")}))
        http, got = phones.half_set(con, s, pin_ask, NOW)
        res.check("PIN образца принят, ответ — с его полями", (http, set(got), len(got["s"])), (200, set(pin_reply), len(pin_reply["s"])))
        phones.drop(con, _phone(con, a), NOW, "test", phones.PIN)
        res.check("отключённый в заборе — с полями образца", [p for p in take(con)["phones"] if p["id"] == a], [WIRE["mea"]["wire"]["take_phone"]])


def suite_locuri(res: Result) -> None:
    """Людей больше, чем мест: четырнадцать дней работают все, потом — оставленные директором."""
    with _mem() as con, on():
        ready(con, tier="premium")
        who = [om_nou() for _ in range(3)]
        tels = [link(con, om=o, now=NOW + timedelta(seconds=i)) for i, o in enumerate(who)]
        two, s2 = link(con, om=who[0])
        rows = lambda *kept: [om_row(o, [T1], [tels[i][0]] + ([two] if i == 0 else []), o in kept) for i, o in enumerate(who)]      # noqa: E731
        send(con, *rows(who[0]))
        stare(con)
        see = lambda now: [tel(con, s, p, now) for p, s in (*tels, (two, s2))]      # noqa: E731
        res.check("якорь: мест хватает", (take(con)["copie"]["peste_la"], see(NOW)), (None, ["prima"] * 4))
        con.execute("UPDATE subscriptions SET copie=1")
        got = send(con, *rows(who[0]))
        res.check("оплачено меньше людей: день отмечен, лишние названы", (got["max"], got["peste"], got["peste_la"]), (1, who[1:], phones.ts(NOW)))
        res.check("четырнадцать дней работают все, и день не сдвигается", (see(NOW + 13 * DAY), take(con, NOW + 5 * DAY)["copie"]["peste_la"]), (["prima"] * 4, phones.ts(NOW)))
        res.check("потом — только оставленные, на всех их телефонах", see(NOW + 14 * DAY), ["prima", "prea_multi", "prea_multi", "prima"])
        send(con, *rows(who[1]), now=NOW + 14 * DAY)
        res.check("директор выбрал другого", see(NOW + 14 * DAY), ["prea_multi", "prima", "prea_multi", "prea_multi"])
        con.execute("UPDATE subscriptions SET copie=10")
        res.check("число вернулось — ожили сами, день снят", (take(con, NOW + 15 * DAY)["copie"]["peste_la"], see(NOW + 15 * DAY)), (None, ["prima"] * 4))
        con.execute("UPDATE subscriptions SET copie=1")
        for i in (1, 2):
            phones.phone_off(con, _row(con), {"id": tels[i][0]}, NOW)
        res.check("лишние отключены — мест хватает", (take(con)["copie"]["oameni"], take(con)["copie"]["peste_la"]), (1, None))


def suite_half(res: Result) -> None:
    """Половина PIN: положить, войти, сменить, десять ошибок; отвечаем только куке этого телефона."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        me = om_nou()
        a, s = link(con, om=me, with_pin=False)
        b, s2 = link(con)
        far, sf = link(con, cid="c2", key=K2)
        stare(con)
        res.check("до PIN ни карточек, ни связки", tel(con, s, a), "phone_lipsa")
        first = half(con, s, a, 1)
        res.check("положена; ответ потерялся — повтор даёт ту же", (first["code"], len(first["s"]), half(con, s, a, 1)["s"] == first["s"]), ("ok", 43, True))
        res.check("после PIN телефон работает", tel(con, s, a), "prima")
        res.check("вход своим PIN", half(con, s, a, 1, "open")["s"], first["s"])
        res.check("половина — только по куке этого телефона: чужой кукой, соседней клиникой, без куки", [half(con, x, a, 1, "open")["code"] for x in (s2, sf, "", "ю")], ["phone_lipsa"] * 4)
        res.check("новый PIN поверх прежнего без прежнего не положить", half(con, s, a, 2)["code"], "pin_gresit")
        res.check("неверный прежний — тоже", half(con, s, a, 2, vechi=pin(3))["code"], "pin_gresit")
        nou = half(con, s, a, 2, vechi=pin(1))
        res.check("смена: новая половина другая, обрыв — прежний PIN ещё открывает", (nou["code"], nou["s"] != first["s"], half(con, s, a, 1, "open").get("s")), ("ok", True, first["s"]))
        res.check("новым вошли — прежний больше не годится", (half(con, s, a, 2, "open")["s"], half(con, s, a, 1, "open")["code"], half(con, s, a, 2, "open")["s"]), (nou["s"], "pin_gresit", nou["s"]))
        with_finger = half(con, s, a, 7, ce="amprenta")
        res.check("палец: своя половина, на вход PIN не влияет", (with_finger["code"], with_finger["s"] != nou["s"], half(con, s, a, 7, "open", "amprenta")["s"] == with_finger["s"],
                                                          half(con, s, a, 2, "open")["s"] == nou["s"]), ("ok", True, True, True))
        res.check("палец — тоже только по куке этого телефона", [half(con, x, a, 7, "open", "amprenta")["code"] for x in (s2, "")], ["phone_lipsa"] * 2)
        res.check("палец до PIN нельзя, PIN так не снять, чужое слово и кривое — отказ",
                  [half(con, link(con, with_pin=False)[1], "t_x", 1, ce="amprenta")["code"], half(con, s, a, 2, "drop")["code"], half(con, s, a, 2, ce="pin_nou")["code"],
                   half(con, s, a, 2, "open", dovada="x")["code"], half(con, s, a, 2, vechi=b64(b"1"))["code"]], ["phone_lipsa", "unknown", "unknown", "unknown", "unknown"])
        half(con, s, a, 7, "drop", "amprenta")
        res.check("палец убран, PIN цел", (half(con, s, a, 7, "open", "amprenta")["code"], half(con, s, a, 2, "open")["code"]), ("phone_lipsa", "ok"))
        half(con, s, a, 7, ce="amprenta")
        spent = [half(con, s, a, 8, "open", "amprenta") for _ in range(10)]
        res.check("десять чужих пальцев: палец погас, телефон и PIN живы", ({x["code"] for x in spent}, spent[-1]["ramase"], half(con, s, a, 7, "open", "amprenta")["code"], half(con, s, a, 2, "open")["code"]),
                  ({"pin_gresit"}, 0, "pin_gresit", "ok"))
        res.check("погашенный палец включают заново", (half(con, s, a, 7, ce="amprenta")["code"], half(con, s, a, 7, "open", "amprenta")["code"]), ("ok", "ok"))
        tries = [half(con, s, a, 9, "open") for _ in range(9)]
        res.check("девять ошибок: сколько осталось, и вход верным обнуляет", ([x["ramase"] for x in tries], half(con, s, a, 2, "open")["code"], half(con, s, a, 9, "open")["ramase"]), (list(range(9, 0, -1)), "ok", 9))
        for _ in range(4):
            half(con, s, a, 3, vechi=pin(8))
        res.check("ошибки входа и смены — в одном счёте; верная смена его не обнуляет", (half(con, s, a, 3, vechi=pin(2))["code"], half(con, s, a, 9, "open")["ramase"]), ("ok", 4))
        last = [half(con, s, a, 9, "open")["code"] for _ in range(4)]
        res.check("десятая ошибка: половины нет, телефон отключён", (last, _phone(con, a)["why"], half(con, s, a, 2, "open")["code"], jumatati.are(a)), (["pin_gresit"] * 3 + ["half_gone"], "pin", "phone_off", False))
        res.check("соседний телефон того же человека и чужой не тронуты", states(con)[b], "on")
        res.check("программа узнаёт: отключён десятью ошибками", [p["why"] for p in take(con)["phones"] if p["id"] == a], ["pin"])
        assert far


def suite_half_edges(res: Result) -> None:
    """Обрывы и края: сервер упал между половиной и отключением, файла нет, PIN не придумали, стирание."""
    with _mem() as con, on():
        ready(con)
        stare(con)
        a, s = link(con)
        for _ in range(10):
            jumatati.deschide(a, jumatati.PIN, b"x" * 32)      # десятая ошибка записана, до отключения телефона дело не дошло
        res.check("якорь: половины нет, телефон ещё числится", (jumatati.are(a), states(con)[a]), (False, "on"))
        res.check("следующий вход доводит отключение", (half(con, s, a, 1, "open")["code"], states(con)[a]), ("half_gone", "off"))
        a, s = link(con)
        _kill_files()
        res.check("файл половин потерян: подключиться заново, ничего не стирая", (half(con, s, a, 1, "open")["code"], half(con, s, a, 1)["code"]), ("phone_lipsa", "phone_lipsa"))
    with _mem() as con, on():
        ready(con)
        stare(con)
        a, s = link(con, with_pin=False)
        late = NOW + timedelta(minutes=10)
        res.check("без PIN телефон живёт десять минут", (states(con, late - timedelta(seconds=1))[a], half(con, s, a, 1, now=late)["code"], states(con, late)[a]), ("on", "phone_off", "off"))
        a, s = link(con, with_pin=False)
        b, _ = link(con)
        porunci.purge(con, late)
        res.check("и чистка гасит только его", (states(con, late)[a], states(con, late)[b]), ("off", "on"))
        c, sc = link(con)
        half_c = bytes(sqlite3.connect(jumatati._path()).execute("SELECT half FROM jumatati WHERE tel=?", (c,)).fetchone()[0])
        phones.leave(con, sc, c, NOW)
        left = [half_c in Path(f"{jumatati._path()}{t}").read_bytes() for t in ("", "-wal") if Path(f"{jumatati._path()}{t}").exists()]
        res.ok("отключили — байтов половины нет ни в файле, ни в журнале", left and not any(left), str(left))
        clinic = _row(con)
        con.execute("UPDATE clinics SET archived_at=? WHERE id='c1'", (phones.ts(NOW),))
        said = archive.delete(con, _row(con), "demo", archive.CONFIRM_WORD, "test")
        res.check("клинику удалили — половин её телефонов нет", (said, jumatati.are(b)), (archive.DELETED, False))
        assert clinic


def suite_race(res: Result) -> None:
    """Пятьдесят входов разом: ошибка записана раньше, чем сверена."""
    with _mem() as con, on():
        ready(con)
        for word, good in (("неверных", 9), ("из них один верный последним", 1)):
            a, _ = link(con)
            right = hashlib.sha256(b"pin 1").digest()
            got, gate = [], threading.Barrier(50)

            def go(right=right, a=a):
                gate.wait()
                got.append(jumatati.deschide(a, jumatati.PIN, b"x" * 32)[0])
            crowd = [threading.Thread(target=go) for _ in range(50)]
            for t in crowd:
                t.start()
            for t in crowd:
                t.join(60)
            res.check(f"пятьдесят разом, {word}: до половины дошли десять, остальные — нет", (len(got), got.count("pin_gresit"), set(got), jumatati.deschide(a, jumatati.PIN, right)[0]),
                      (50, 9, {"pin_gresit", "half_gone"}, "half_gone"))


@contextmanager
def _real():
    """База облака файлом: возврат из копии."""
    with base(), on():
        with db.connect(immediate=True) as con:
            ready(con)
            stare(con)
            a, sa = link(con, om=(oa := om_nou()))
            b, sb = link(con, om=(ob := om_nou()))
            send(con, om_row(oa, [T1], [a]), om_row(ob, [T1], [b]))
        yield (oa, a, sa), (ob, b, sb)


def suite_backup(res: Result) -> None:
    """Базу вернули из копии: телефоны закрыты до полного списка; половин в копии нет."""
    with _real() as ((oa, a, sa), (ob, b, sb)):
        copy = config.DB_PATH.with_name("copie.db")
        src, dst = sqlite3.connect(config.DB_PATH), sqlite3.connect(copy)
        src.backup(dst)
        src.close()
        dst.close()
        halves = [bytes(r[0]) for r in sqlite3.connect(jumatati._path()).execute("SELECT half FROM jumatati")]
        raw = copy.read_bytes()
        res.ok("половин PIN в резервной копии нет", len(halves) == 2 and not any(h in raw for h in halves))
        res.ok("и команда копии берёт только базу", [p.name for p in tools.backup(config.DB_PATH, copy.parent / "bk").parent.iterdir()][0].startswith("cloud-"))
        db.init()
        ask = lambda s, p: _with(lambda con: tel(con, s, p))      # noqa: E731
        res.check("якорь: база своя — телефоны работают", (ask(sa, a), ask(sb, b)), ("prima", "prima"))
        with db.connect(immediate=True) as con:
            phones.phone_off(con, _row(con), {"id": a}, NOW)
        for tail in ("-wal", "-shm"):
            Path(f"{config.DB_PATH}{tail}").unlink(missing_ok=True)
        shutil.copyfile(copy, config.DB_PATH)
        db.init()
        res.check("базу вернули: отключённый в ней снова жив, но закрыты все и никто не стирает", (_with(lambda con: _phone(con, a)["off_at"]), ask(sa, a), ask(sb, b)), (None, "se_verifica", "se_verifica"))
        res.check("и половину не отдают", _with(lambda con: half(con, sb, b, 1, "open")["code"]), "se_verifica")
        late = NOW + 40 * DAY
        _with(lambda con: porunci.purge(con, late))
        res.check("чистка по старым часам никого не гасит", _with(lambda con: _phone(con, b)["off_at"]), None)
        res.check("и программе живой телефон отключённым не назван", {p["id"]: p["state"] for p in _with(lambda con: take(con, late))["phones"]}.get(b), "on")
        _with(lambda con: send(con, om_row(ob, [T1], [b]), now=late))
        res.check("полный список: свой открыт и месяц считается заново, отключённый — отключён", (_with(lambda con: tel(con, sb, b, late)), ask(sa, a), _with(lambda con: half(con, sb, b, 1, "open", now=late)["code"])),
                  ("prima", "phone_off", "ok"))
        db.init()
        res.check("второй раз проверять нечего", ask(sb, b), "prima")
    with _real() as ((_, a, sa), _):
        _kill_files()
        db.init()
        res.check("потеряли файл половин — тоже закрыто, не стёрто", _with(lambda con: tel(con, sa, a)), "se_verifica")


def _with(act):
    with db.connect(immediate=True) as con:
        return act(con)


def suite_lipsa(res: Result) -> None:
    """«Отключён» велит телефону стирать: это слово — только по строке, которая есть и отключена."""
    with _mem() as con, on():
        ready(con)
        stare(con)
        a, s = link(con)
        res.check("без куки, с чужой и с незнакомым номером — не «отключён»", [tel(con, x, p) for x, p in (("", a), ("чужая", a), (s, "t_" + "1" * 16), ("", "t_" + "1" * 16))], ["phone_lipsa"] * 4)
        res.check("те же вопросы у дверей брони", [code_of(phones.fara(con, x)) for x in (a, None, "", ["x"], "ю")], ["phone_lipsa"] * 5)
        phones.phone_off(con, _row(con), {"id": a}, NOW)
        res.check("отключённому говорят и без куки", (tel(con, "", a), code_of(phones.fara(con, a))), ("phone_off", "phone_off"))
        res.check("и через полгода", (porunci.purge(con, NOW + 180 * DAY), tel(con, "", a, NOW + 180 * DAY))[1], "phone_off")
        rows = {w: None for w in ("cont", "telefon", "pin", "vechi", "program")}
        res.check("слова причин — общие с программой", {phones.CONT, phones.TELEFON, phones.PIN, phones.VECHI, phones.PROGRAM}, set(rows))
        c, _ = link(con)
        phones.disconnect(con, "c1", c, "test", NOW)
        x, sx = link(con)
        phones.leave(con, sx, x, NOW)
        y, _ = link(con)
        porunci.purge(con, NOW + 31 * DAY)
        res.check("причина — чья рука", [_phone(con, p)["why"] for p in (a, c, x, y)], ["program", "cont", "telefon", "vechi"])


def suite_mutat(res: Result) -> None:
    """Приём ушёл на другой компьютер: четырнадцать дней телефон открывает своё неотправленное."""
    with _mem() as con, on():
        ready(con)
        stare(con)
        me = om_nou()
        a, s = link(con, om=me)
        send(con, om_row(me, [T1], [a]), chei=[cheie(a, 1)])
        porunci.put_key(con, _row(con), PC1, {"kid": K2["kid"], "pk": K2["pk"], "kinds": KINDS}, NOW, {})
        res.check("карточек больше нет, связка стёрта, половина открывает", (tel(con, s, a), _phone(con, a)["chei_ct"], half(con, s, a, 1, "open")["code"]), ("key_changed", "", "ok"))
        send(con, kid=K2["kid"], now=NOW + DAY)
        res.check("список нового компьютера прежний телефон не гасит", half(con, s, a, 1, "open", now=NOW + DAY)["code"], "ok")
        end = NOW + phones.MUTAT_FOR
        porunci.purge(con, end - timedelta(seconds=1))
        near = half(con, s, a, 1, "open", now=end - timedelta(seconds=1))["code"]
        porunci.purge(con, end)
        res.check("четырнадцать дней, дальше — отключён", (near, half(con, s, a, 1, "open", now=end)["code"], jumatati.are(a)), ("ok", "phone_off", False))


def suite_fise(res: Result) -> None:
    """Предел фиш в день — на человека, со всех его телефонов; прочие карточки и пульс не в счёт."""
    row = lambda n, fel="c", t=T1: {"id": _id(n), "t": t, "fel": fel}      # noqa: E731
    with _mem() as con, on():
        ready(con)
        me = om_nou()
        a, b = link(con, om=me)[0], link(con, om=me)[0]
        send(con, om_row(me, [T1, T2], [a, b], lim=3), om_row(om_nou(), [T1], []))
        ask = lambda p, cards, now=NOW: copii.masoara(con, _phone(con, p), {"cards": cards, "gone": [], "cur": 1, "rest": False}, now)      # noqa: E731
        got, no = ask(a, [row(1), row(2), row(3, t=T2), row(4, "p")])
        res.check("фиши в счёт, день врача и пульс — нет", (len(got["cards"]), got["rest"], no, _phone(con, a)["fise_n"]), (4, False, None, 2))
        got, no = ask(b, [row(5), row(6), row(7, t=T2)])
        res.check("второй телефон — тот же счёт: лишнее не едет, прочее едет, «есть ещё»", ([c["id"] for c in got["cards"]], got["rest"], no), ([_id(5), _id(7)], True, None))
        res.check("ехать нечему — отказ своим словом", ask(a, [row(8)])[1], (429, {"ok": False, "code": "prea_multe_fise"}))
        res.check("программе названо, кто упёрся", take(con)["copie"]["fise"], [{"om": me, "n": 3}])
        phones.phone_off(con, _row(con), {"id": b}, NOW)
        c = link(con, om=me)[0]
        res.check("подключить другой телефон — счёт прежний", (ask(c, [row(8)])[1] or (0, {}))[1].get("code"), "prea_multe_fise")
        d = link(con, om=(she := om_nou()))[0]
        send(con, om_row(me, [T1, T2], [a, c], lim=3), om_row(she, [T1], [d], lim=9))
        ask(d, [row(10)])
        send(con, om_row(me, [T1, T2], [a, c], lim=3))
        res.check("отключённый, скачавший одну фишу, упёршимся не назван", take(con)["copie"]["fise"], [{"om": me, "n": 3}])
        res.check("завтра — заново", (ask(a, [row(8), row(9)], NOW + DAY)[1], take(con, NOW + DAY)["copie"]["fise"]), (None, []))


def suite_off_all(res: Result) -> None:
    """Отключить всех после взлома; проверка адреса телефона; кука боевого сервера."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        a, b = link(con)[0], link(con)[0]
        c = link(con, cid="c2", key=K2)[0]
        res.check("одной клинике", (phones.opreste_tot(con, "c1", NOW), states(con), states(con, cid="c2", kid=K2["kid"])), (2, {a: "off", b: "off"}, {c: "on"}))
        res.check("всем; причина велит сменить ключи; половин нет", (phones.opreste_tot(con, None, NOW), _phone(con, c)["why"], [jumatati.are(x) for x in (a, b, c)]), (1, "cont", [False] * 3))
    line = tools.tel_line
    res.check("адрес телефона боевого облака", [bool(line(*x)) for x in (("https://cloud.dentpilot.md", "https://zi.dentpilot.md"), ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
              ("https://cloud.dentpilot.md", "https://cloud.dentpilot.md"), ("https://cloud.dentpilot.md", "http://zi.dentpilot.md"), ("https://cloud.dentpilot.md", ""))], [False, False, True, True, True])
    src = (CLOUD / "app" / "auth.py").read_text(encoding="utf-8")
    res.ok("кука телефона на боевом сервере — `__Host-`: поддомен её не подложит", 'PHONE_COOKIE = "__Host-dp_tel" if config.SECURE_COOKIES' in src)
    raw = auth.phone_cookie("секрет")

    def read(x: str):
        try:
            return auth._read("telefon", x)
        except TypeError:
            return "сбой"
    res.check("подпись не латиницей — нет, а не сбой", [read(x) for x in (raw, raw.rsplit(".", 1)[0] + ".ю", "ю.ю", "ю")], ["секрет", None, None, None])


def suite_server(res: Result) -> None:
    """По сети: врач открывает свой день, чужое — «нет», вошёл по PIN, отключили — 401; в журналах чисто."""
    # пятьдесят входов разом — проверка половин, а не частоты
    with switched(more="import app.poarta\napp.poarta.HALF = 100\n") as env, Server(env=env, log_level="info") as s:
        _open(s)
        optiune_srv(s)
        prog, med, dirt = Client(s.url), Client(s.url), Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "prima", "n": 0, "total": 3}, _prog())
        om, od = om_nou(), om_nou()
        a, b = link_http(prog, med, "medic", om=om), link_http(prog, dirt, om=od)
        _post(prog, "/v1/app/copy/put", body(card(1, t=T1), card(2, t=T2), card(3, t=T3)), _prog())
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "la_zi", "n": 3, "total": 3}, _prog())
        ask = lambda c, pid: (lambda r: (r[0], sorted(x["id"] for x in r[1].get("cards", [])), r[1].get("gone", r[1].get("code"))))(      # noqa: E731
            _post(c, "/app/api/copy/get", {"tel": pid, "want": [_id(1), _id(2), _id(3)]}))
        res.check("до списка людей врачу не отдают ничего", ask(med, a), (200, [], [_id(1), _id(2), _id(3)]))
        st, got = _post(prog, "/v1/app/people", people(om_row(om, [T1, T2], [a]), om_row(od, [T1, T2, T3], [b], True), chei=[cheie(a, 1)]), _prog())
        res.check("список принят", (st, got), (200, {"ok": True, "max": 10, "peste": [], "peste_la": None}))
        res.check("врач открывает своё, чужая метка — «нет»; директор — всё", (ask(med, a), ask(dirt, b)), ((200, [_id(1), _id(2)], [_id(3)]), (200, [_id(1), _id(2), _id(3)], [])))
        r = med.get(f"/app/api/chei?tel={a}&have=0")
        res.check("связка: новая — телом, та же — пусто", (r.status, json.loads(r.body)["seq"], med.get(f"/app/api/chei?tel={a}&have=1").status), (200, 1, 204))
        st, got = _post(med, "/app/api/half/open", {"tel": a, "ce": "pin", "dovada": pin(1)})
        res.check("вход по PIN: половина, кука продлена", (st, len(got["s"]), len(med.jar)), (200, 43, 1))
        res.check("неверный PIN, без куки, чужая кука", [_post(c, "/app/api/half/open", {"tel": a, "ce": "pin", "dovada": pin(n)}) for c, n in ((med, 2), (Client(s.url), 1), (dirt, 1))],
                  [(403, {"ok": False, "code": "pin_gresit", "ramase": 9}), *[(401, {"ok": False, "code": "phone_lipsa"})] * 2])
        got = []
        crowd = [threading.Thread(target=lambda: got.append(_post(Client(s.url), "/app/api/half/open", {"tel": b, "ce": "pin", "dovada": pin(1)},
                                                                  {"Cookie": f"{auth.PHONE_COOKIE}={next(k.value for k in dirt.jar)}"})[0])) for _ in range(50)]
        for t in crowd:
            t.start()
        for t in crowd:
            t.join(60)
        res.check("пятьдесят верных входов разом — все приняты", (len(got), set(got)), (50, {200}))
        _post(prog, "/v1/app/phone/off", {"id": a}, _prog())
        res.check("«Oprește»: 401 на каждой двери", [ask(med, a)[::2], med.get(f"/app/api/chei?tel={a}").status, _post(med, "/app/api/half/open", {"tel": a, "ce": "pin", "dovada": pin(1)})[1]["code"],
                                              json.loads(med.get(f"/app/api/copy/cur?tel={a}").body)["code"]], [(401, "phone_off"), 401, "phone_off", "phone_off"])
        res.check("чужой программе — свои слова", _post(prog, "/v1/app/people", people(), _prog(token="nu")), (401, {"ok": False, "code": "token_unknown"}))
        log, dump = s.log(), _dump(s)
        res.ok("в журнале ни номеров, ни доказательств; в базе половин нет", "Traceback" not in log and not any(x in log for x in (a, b, om, od, pin(1))) and pin(1) not in dump, log[-1500:])
        res.check("PIN и половины — в своём файле рядом с базой", sorted(p.name for p in s.dir.glob("jumatati.db")), ["jumatati.db"])
        res.ok("номера попыток в журнале скрыты", re.search(r"/app/api/chei\?<cod>", log) is not None)


SUITES = [
    ("Люди: шаг 35", suite_schema),
    ("Люди: сервер со схемы 31 и 33", suite_lift),
    ("Люди: список программы", suite_people),
    ("Люди: разбор списка", suite_payload),
    ("Люди: общие образцы", suite_wire),
    ("Люди: места по тарифу", suite_locuri),
    ("Люди: половина PIN", suite_half),
    ("Люди: половина PIN, обрывы", suite_half_edges),
    ("Люди: пятьдесят входов разом", suite_race),
    ("Люди: базу вернули из копии", suite_backup),
    ("Люди: «отключён» и «нет такого»", suite_lipsa),
    ("Люди: приём на другом компьютере", suite_mutat),
    ("Люди: предел фиш в день", suite_fise),
    ("Люди: отключить всех, адрес, кука", suite_off_all),
    ("Люди: весь путь по сети", suite_server),
]

if __name__ == "__main__":
    from harness import run
    sys.exit(run(SUITES))
