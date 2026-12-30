"""Копия клиники: кто и когда её пишет, что из неё видит телефон, гашение без следа, повисшее хранилище, выключенный раздел."""
import asyncio
import json
import logging
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import archive, config, copii, db, depozit, jobs, logmask, phones, routes_copie  # noqa: E402
from test_branches import _sql  # noqa: E402
from test_catalog import ENV, NOW, _mem, _row  # noqa: E402
from test_cereri import K1, K2, KINDS, PC1, PC2, WIRE, _id, _open, _post, _prog  # noqa: E402
from test_depozit import T1, T2, T3, folder  # noqa: E402
from test_patient import _dump  # noqa: E402
from test_phones import b64, code_of, link, link_http, on, optiune_srv, ready, switched, take  # noqa: E402

IV = b64(bytes(range(12)))
NEW = ("", 0, 0)                 # облако о файле ещё ничего не помнит
KEY = {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}
# сервер стенда отдаёт телефону карточки двух меток: прав у людей ещё нет, и без этого ответ пуст всегда
MARKS = f"import app.copii, app.depozit\napp.copii.metki = lambda con, phone: frozenset([{T1!r}, {T2!r}])\n"


def card(n: int, ct: bytes = b"\x01" * 40, t: str = T1, **over) -> dict:
    return {"id": _id(n), "t": t, "g": 1, "s": 0, "iv": IV, "ct": b64(ct), "fp": b64((n * 1000 + len(ct) + ct[0]).to_bytes(16, "big")), **over}


def body(*cards, kid: str = K1["kid"], gen: int = 1, drop=(), puls=()) -> dict:
    return {"kid": kid, "gen": gen, "cards": list(cards), "del": [_id(n) for n in drop], "puls": list(puls)}


def stare(con, want: str = "prima", cid: str = "c1", kid: str = K1["kid"], now=NOW, **over) -> str:
    got = copii.stare(con, _row(con, cid), {"kid": kid, "stare": want, "n": 0, "total": 3, **over}, now)
    return got[1].get("code") or got[1]["stare"]


def gone(act):
    """Ответ двери об удалённой клинике; упала — имя ошибки, чтобы покраснела проверка, а не весь набор."""
    try:
        return act()
    except TypeError as e:
        return type(e).__name__


def _row_loc(con) -> str:
    return con.execute("SELECT loc FROM copii WHERE clinic_id='c1'").fetchone()[0]


def voie(con, cid: str = "c1", kid=K1["kid"], gen=1, now=NOW) -> str:
    row, no = copii.voie(con, _row(con, cid), kid, now, gen)
    return no[1]["code"] if no else row["stare"]


def tel(con, secret: str, pid: str, now=NOW) -> str:
    _, row, no = copii.telefon(con, secret, pid, now)
    return no[1]["code"] if no else row["stare"]


@contextmanager
def base():
    """Настоящая база облака этому процессу: `curata` открывает её сама."""
    was = config.DB_PATH
    with tempfile.TemporaryDirectory(prefix="dp_copii_", ignore_cleanup_errors=True) as d, folder() as box:
        config.DB_PATH = Path(d) / "cloud.db"
        try:
            db.init()
            yield box
        finally:
            config.DB_PATH = was


def suite_voie(res: Result) -> None:
    """Программа: чей ключ, есть ли право, жива ли копия, не откатили ли ключи."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        res.check("копию не включали — опции нет", (voie(con), stare(con, "la_zi")), ("opt_off", "opt_off"))
        res.check("клинику удалили, пока ехала пачка: как чужой токен", [gone(lambda: copii.voie(con, None, K1["kid"], NOW, 1)[1]), gone(lambda: copii.stare(con, None, {"kid": K1["kid"], "stare": "prima"}, NOW))],
                  [(401, {"ok": False, "code": "token_unknown"})] * 2)
        res.check("включили: первая отправка", (stare(con), voie(con)), ("prima", "prima"))
        res.check("кривой ключ, чужой ключ, клиника без копии", [voie(con, kid=None), voie(con, kid="k_x"), voie(con, kid=K2["kid"]), voie(con, "c2", K2["kid"])],
                  ["bad_json", "bad_json", "key_elsewhere", "opt_off"])
        con.execute("UPDATE copii SET gen=5")
        res.check("`gen` меньше прежнего — ключи откатили", [voie(con, gen=g) for g in (4, 5, 6)], ["stale_g", "prima", "prima"])
        res.check("лицензия кончилась — не оплачено, а не выключено", voie(con, now=NOW + timedelta(days=900)), "opt_neplatit")
        con.execute("UPDATE clinics SET revoked_at='2026-01-01T00:00:00Z' WHERE id='c1'")
        res.check("отозвана — ни копии, ни включения; погасить можно", (voie(con), stare(con), stare(con, "se_sterge")), ("revoked", "revoked", "se_sterge"))
        con.execute("UPDATE clinics SET revoked_at=NULL")
        res.check("пока стирается, писать нельзя", (voie(con, gen=9), stare(con, "la_zi")), ("opt_off", "opt_off"))
        loc = con.execute("SELECT loc FROM copii").fetchone()[0]
        res.check("включили снова: другой файл, `gen` прежний", (stare(con), con.execute("SELECT loc<>?, gen FROM copii", (loc,)).fetchone()[:]), ("prima", (1, 5)))
        con.execute("UPDATE app_keys SET kid=?, pk=? WHERE clinic_id='c1'", (K2["kid"], K2["pk"]))
        res.check("новый компьютер: прежняя копия не его", (voie(con), voie(con, kid=K2["kid"], gen=9), take(con, kid=K2["kid"])["copie"]["stare"]),
                  ("key_elsewhere", "opt_off", "oprita"))
        res.check("новому компьютеру `gen` клиники назван до включения и им не сброшен",
                  (take(con, kid=K2["kid"])["copie"]["gen"], stare(con, kid=K2["kid"]), take(con, kid=K2["kid"])["copie"]["gen"]), (5, "prima", 5))
        res.check("кривое состояние", [stare(con, w, kid=K2["kid"]) for w in ("oprita", "", None, 1, [])] + [stare(con, kid=K2["kid"], n=-1), stare(con, kid=K2["kid"], total=True)],
                  ["bad_json"] * 7)
        phones.ON = False
        res.check("раздел выключен: программа ждёт, а не снимает пометки", voie(con, kid=K2["kid"], gen=9), "opt_inchis")


def suite_imagine(res: Result) -> None:
    """Приём ушёл на другой компьютер, там сменили ключи, а прежний вернули из старого образа вместе с его парой."""
    with _mem() as con, on():
        ready(con)
        recunoaste = lambda k: con.execute("UPDATE app_keys SET kid=?, pk=? WHERE clinic_id='c1'", (k["kid"], k["pk"]))      # noqa: E731
        scrie = lambda gen: copii.primit(con, "c1", _row_loc(con), gen, {"epoca": "e", "cur": 1, "puls": 0, "bytes": 1}, NOW)      # noqa: E731
        res.check("якорь: первый компьютер пишет с `gen` 5", (stare(con), scrie(5), take(con)["copie"]["gen"]), ("prima", True, 5))
        recunoaste(K2)
        res.check("якорь: второй — с `gen` 9", (stare(con, kid=K2["kid"]), scrie(9), take(con, kid=K2["kid"])["copie"]["gen"]), ("prima", True, 9))
        recunoaste(K1)
        res.check("старый образ с прежним ключом видит `gen` новее своего", (take(con)["copie"]["gen"], stare(con), [voie(con, gen=g) for g in (5, 9, 10)]),
                  (9, "prima", ["stale_g", "prima", "prima"]))


def suite_take(res: Result) -> None:
    """Поле `copie` в ответе программе."""
    keys = {"on", "stare", "max", "oameni", "acord", "cur", "epoca", "gen", "peste_la", "fise"}
    with _mem() as con, on():
        ready(con)
        got = take(con)["copie"]
        res.check("до включения: ключи провода и «выключена»", (set(got), got["on"], got["stare"], got["epoca"]), (keys, True, "oprita", ""))
        stare(con)
        con.execute("UPDATE copii SET stare='la_zi', cur=7, epoca='e', gen=3")
        res.check("после: состояние, счётчик, `epoca`, `gen`", {k: take(con)["copie"][k] for k in ("stare", "cur", "epoca", "gen")},
                  {"stare": "la_zi", "cur": 7, "epoca": "e", "gen": 3})
        phones.ON = False
        res.ok("раздел выключен: поля нет", "copie" not in take(con))


def suite_pachet(res: Result) -> None:
    """Разбор пачки: кривая карточка — отказ ей, кривая пачка — отказ всей."""
    def bad(**over) -> str:
        pack, _ = copii.pachet(body({**card(1), **over}, card(2)))
        return f"{pack['refuz'][0]['code']}/{len(pack['cards'])}"
    res.check("кривое поле — отказ одной карточке", {k: bad(**{k: v}) for k, v in
              {"id": "x", "t": "abc", "g": -1, "s": 2 ** 40, "iv": b64(b"1" * 11), "fp": "", "ct": b64(b"1" * 16)}.items()},
              dict.fromkeys(("id", "t", "g", "s", "iv", "fp", "ct"), "bad_json/1"))
    res.check("не то вместо числа и строки", [bad(g=True), bad(g="1"), bad(ct=None), bad(ct=b64(b"1" * 40) + "=")], ["bad_json/1"] * 4)
    res.check("предел шифровки — 256 КиБ вместе с меткой", (copii.pachet(body(card(1, b"\x01" * 262144)))[0]["refuz"], bad(ct=b64(b"1" * 262145))), ([], "too_big/1"))
    res.check("номер поколения — секунды 2027 года и дальше, но не что угодно", [len(copii.pachet(body(card(1, g=g)))[0]["cards"]) for g in (1_800_000_000, 4_000_000_000, 4_000_000_001)], [1, 1, 0])
    many = [card(n) for n in range(201)]
    res.check("больше двухсот карточек и двух тысяч стираний — отказ всей пачке",
              [code_of(copii.pachet(b)[1]) for b in (body(*many), body(*many[:200], puls=many[200:]), body(drop=range(2001)))], ["too_big"] * 3)
    res.check("кривая пачка", [code_of(copii.pachet(b)[1]) for b in ({**body(), "cards": {}}, {**body(), "gen": None}, {**body(), "del": ["x"]}, {**body(), "puls": 1})],
              ["bad_json"] * 4)
    got = {"done": [], "full": [_id(1)], "alien": [], "cur": 4, "epoca": "e"}
    res.check("места нет ни одной — отказ пачке, хоть одна легла — квитанция",
              [(s, d.get("code"), d["refuz"]) for s, d in (copii.chitanta({"refuz": []}, got), copii.chitanta({"refuz": []}, {**got, "done": [_id(2)]}))],
              [(413, "quota", [{"id": _id(1), "code": "quota"}]), (200, None, [{"id": _id(1), "code": "quota"}])])


def suite_wire(res: Result) -> None:
    """Общие образцы: настоящие карточки и пачка программы проходят сервер байт в байт; ответы — с теми же полями."""
    cards = {c["card"]["id"]: c["card"] for c in WIRE["mea"]["carduri"]}
    if not res.ok("якорь: карточки всех ступеней в образцах есть", len(cards) > 10 and max(len(c["ct"]) for c in cards.values()) > 5000):
        return
    ask, reply = WIRE["mea"]["wire"]["put"]
    with _mem() as con, on(), folder():
        ready(con)
        loc = depozit.new_loc()
        pack = copii.pachet(ask)[0]
        got = depozit.put(loc, pack["drop"], pack["cards"], NEW, copii.COPY_MAX)
        said = copii.chitanta(pack, got)[1]
        res.check("пачка образца принята целиком", (pack["refuz"], sorted(got["done"])), ([], sorted([c["id"] for c in ask["cards"] + ask["puls"]] + ask["del"])))
        res.check("ответ на пачку — с полями образца, с `epoca`", (set(said), bool(said.get("epoca"))), (set(reply), True))
        loc = depozit.new_loc()
        pack = copii.pachet({**ask, "cards": list(cards.values()), "puls": [], "del": []})[0]
        got = depozit.put(loc, [], pack["cards"], NEW, copii.COPY_MAX)
        back = copii.raspuns(depozit.get(loc, dict.fromkeys(cards), {c["t"] for c in cards.values()}, copii.stiut(got), copii.REPLY_MAX), "la_zi")[1]
        res.check("карточка туда и обратно — байт в байт, без `fp`", {c["id"]: {k: v for k, v in c.items() if k != "rev"} for c in back["cards"]},
                  {i: {k: v for k, v in c.items() if k != "fp"} for i, c in cards.items()})
        asked, reply = WIRE["mea"]["wire"]["get"]
        res.check("запрос и ответ телефону — с полями образца", (copii.cerut(asked), set(back), set(back["cards"][0])),
                  ({asked["want"][0]: None, asked["have"][0][0]: asked["have"][0][1]}, set(reply), set(reply["cards"][0])))
        stare(con)
        res.check("поле `copie` — с полями образца", set(take(con)["copie"]), set(WIRE["mea"]["wire"]["take_copie"]))


def suite_primit(res: Result) -> None:
    """Итог пачки в базе: счётчики, опоздавшая пачка, новый файл у готовой копии."""
    with _mem() as con, on():
        ready(con)
        stare(con)
        loc = con.execute("SELECT loc FROM copii").fetchone()[0]
        look = lambda: con.execute("SELECT stare, cur, puls, epoca, gen, bytes FROM copii").fetchone()[:]      # noqa: E731
        got = {"epoca": "a", "cur": 5, "puls": 2, "bytes": 90}
        res.check("первая пачка записана", (copii.primit(con, "c1", loc, 3, got, NOW), look()), (True, ("prima", 5, 2, "a", 3, 90)))
        copii.primit(con, "c1", loc, 2, {**got, "cur": 4, "puls": 1}, NOW)
        res.check("обогнанная пачка счётчиков и `gen` назад не вернёт", look()[1:5], (5, 2, "a", 3))
        stare(con, "la_zi", n=3)
        copii.primit(con, "c1", loc, 3, {**got, "epoca": "b", "cur": 1, "puls": 0}, NOW)
        res.check("новый файл у готовой копии: не догнала, счётчики его", look()[:4], ("ramane", 1, 0, "b"))
        res.check("чужое имя файла", copii.primit(con, "c1", "1-" + "0" * 32, 3, got, NOW), False)
        stare(con, "se_sterge")
        res.check("копию погасили, пока пачка ехала: не принята", (copii.primit(con, "c1", loc, 3, got, NOW), look()[0]), (False, "se_sterge"))


def suite_telefon(res: Result) -> None:
    """Телефон: свой ли, жив ли, есть ли что отдавать; каждая причина своим словом."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        a, mine = link(con)
        b, far = link(con, cid="c2", key=K2)
        res.check("копии нет", tel(con, mine, a), "opt_off")
        stare(con)
        stare(con, cid="c2", kid=K2["kid"])
        res.check("свой телефон", (tel(con, mine, a), tel(con, far, b)), ("prima", "prima"))
        res.check("чужой телефон, чужая кука, без куки, кривой номер — одно и то же", [tel(con, mine, b), tel(con, far, a), tel(con, "", a), tel(con, mine, ""), tel(con, mine, "t_" + "0" * 16), tel(con, mine, a + "\n")],
                  ["phone_lipsa"] * 6)
        res.check("человека в списке программы нет — ни одной метки", copii.metki(con, con.execute("SELECT * FROM phones").fetchone()), frozenset())
        con.execute("UPDATE app_keys SET kinds='cerere' WHERE clinic_id='c1'")
        old = tel(con, mine, a)
        con.execute("UPDATE phones SET label=? WHERE id=?", (sorted(phones.IOS)[0], a))
        res.check("программа без броней: Android читает, закрытый iPhone — нет", (old, phones.IOS_REZ, tel(con, mine, a)), ("prima", False, "ios_off"))
        con.execute("UPDATE phones SET label='Android' WHERE id=?", (a,))
        con.execute("UPDATE app_keys SET kinds=? WHERE clinic_id='c1'", (" ".join(KINDS),))
        was, seen = phones.problem, []
        try:
            for reason in ("license_off", "key_changed", "rez_off", "rez_limit", "old_program", "ios_off"):
                phones.problem = lambda *_a, r=reason: r
                seen.append(tel(con, mine, a))
        finally:
            phones.problem = was
        res.check("причина отказа — словом копии", seen, ["license_off", "key_changed", "opt_off", "prea_multi", "prima", "ios_off"])
        res.check("каждой причине есть ответ", {c for c in seen if c != "prima"} - set(copii.HTTP), set())
        row = con.execute("INSERT INTO devices(id, clinic_id, first_seen_at, last_seen_at) VALUES(?, 'c1', ?, ?) ON CONFLICT(id) DO UPDATE SET last_seen_at=excluded.last_seen_at",
                            (PC1, phones.ts(NOW), phones.ts(NOW)))
        got = copii.cur(con, mine, a, NOW)[1]
        res.check("`cur` — всегда с телом и часом связи программы", (row.rowcount, set(got), got.get("prog_at")),
                  (1, {"ok", "cur", "puls", "chei", "epoca", "prog_at", "stare", "v"}, phones.ts(NOW)))
        res.check("месяц без захода — отключён", tel(con, mine, a, NOW + phones.IDLE_FOR), "phone_off")
        phones.drop(con, con.execute("SELECT * FROM phones WHERE id=?", (a,)).fetchone(), NOW, "test", phones.CONT)
        res.check("отключённый — 401 и без куки, соседний жив", ([copii.refuse(tel(con, s, a))[0] for s in (mine, "")], [tel(con, s, a) for s in (mine, "")], tel(con, far, b)),
                  ([401, 401], ["phone_off", "phone_off"], "prima"))
        res.check("запрос карточек: свой `rev` сильнее просьбы", copii.cerut({"have": [[_id(1), 4]], "want": [_id(1), _id(2)]}), {_id(1): 4, _id(2): None})
        res.check("кривой запрос карточек", [copii.cerut(b) for b in ({"have": 1}, {"want": ["x"]}, {"have": [[_id(1)]]}, {"have": [[_id(1), "4"]]}, {"want": {}})], [None] * 5)


def suite_rate(res: Result) -> None:
    """Чаще квоты — сколько секунд ждать."""
    hits: dict = {}
    got = [copii.wait(hits, "a", 2, 60) for _ in range(3)]
    res.ok("третий из двух ждёт, сосед — нет", got[:2] == [0, 0] and 1 <= got[2] <= 61 and copii.wait(hits, "b", 2, 60) == 0, str(got))
    hits["a"] = [time.time() - 61] * 2
    res.check("окно прошло — снова можно", copii.wait(hits, "a", 2, 60), 0)
    with _mem() as con, on():
        ready(con)
        a, mine = link(con)
        b, near = link(con)
        stare(con)
        copii._asks.clear()
        res.check("якорь: чужие куки — «такого телефона нет»", {tel(con, f"strain{n}", a) for n in range(5)}, {"phone_lipsa"})
        res.check("чужая кука в счёт не идёт и места не занимает", set(copii._asks), set())
        got = [tel(con, mine, a) for _ in range(copii.ASKS + 1)]
        res.check("узнанному телефону — шестьдесят в минуту", (copii.ASKS, set(got[:-1]), got[-1]), (60, {"prima"}, "slow_down"))
        res.check("ждать велено сколько, соседний телефон не ждёт", (0 < copii.telefon(con, mine, a, NOW)[2][1].get("peste", 0) <= 61, tel(con, near, b)), (True, "prima"))
        copii._asks.clear()


def suite_curata(res: Result) -> None:
    """Файл стирается после COMMIT, а сбой стирания доделывает ежечасная задача."""
    with base() as box, on():
        res.check("папки нет — убирать нечего", copii.curata(), 0)
        with db.connect(immediate=True) as con:
            ready(con)
            ready(con, "c2", key=K2)
            stare(con)
            stare(con, cid="c2", kid=K2["kid"])
            loc, near = (con.execute("SELECT loc FROM copii WHERE clinic_id=?", (c,)).fetchone()[0] for c in ("c1", "c2"))
        for x in (loc, near):
            depozit.put(x, [], [(depozit.CARD, _id(1), T1, 1, 0, b"1" * 12, b"2" * 40, "fp")], NEW, 10 ** 6)
        lost = depozit.new_loc()
        (box / f"{lost}.db-wal").write_bytes(b"x")
        with db.connect() as con:
            shut = dict(con.execute("SELECT * FROM copii WHERE clinic_id='c1'").fetchone())
        with db.connect(immediate=True) as con:
            stare(con, "se_sterge")
        was = depozit.erase

        def boom(x):
            raise depozit.Oprit("disk")
        heard, grab = [], logging.Handler()
        grab.emit = lambda r: heard.append(r.getMessage())
        logging.getLogger("cloud.jobs").addHandler(grab)
        push, cards = jobs._push, jobs.settle_cards
        jobs._push, jobs.settle_cards = lambda rep: None, lambda *a: None
        try:
            depozit.erase = boom
            left = copii.curata()
            with db.connect() as con:
                res.check("диск не дал стереть: помечена, не «выключена»", (left, copii.acum(con, "c1"), loc in depozit.files()), (0, "se_sterge", True))
            depozit.erase = was
            rep = jobs.cards()
            res.check("ежечасная задача доделала: погашенная и ничья стёрты, соседняя цела", (rep.copii, depozit.files()), (2, {near}))
            curata = copii.curata
            copii.curata = lambda: boom("")
            try:
                res.check("сбой уборки — словом, задача идёт дальше", ("copii", "Oprit") in jobs.cards().failed, True)
            finally:
                copii.curata = curata
        finally:
            depozit.erase, jobs._push, jobs.settle_cards = was, push, cards
            logging.getLogger("cloud.jobs").removeHandler(grab)
        with db.connect() as con:
            now = dict(con.execute("SELECT * FROM copii WHERE clinic_id='c1'").fetchone())
            res.check("стёртая строка базы затирается, а не помечается свободной", con.execute("PRAGMA secure_delete").fetchone()[0], 1)
        res.check("в базе — «выключена», имени файла нет, `gen` и ключ помнятся", (now["stare"], now["loc"], now["epoca"], now["gen"], now["kid"]),
                  ("oprita", "", "", shut["gen"], shut["kid"]))
        for path in (config.DB_PATH, Path(f"{config.DB_PATH}-wal")):
            res.ok(f"имени стёртого файла нет и в {path.name[8:] or 'базе'}", not path.exists() or loc.encode() not in path.read_bytes())
        try:
            with db.connect(immediate=True) as con:
                con.execute("UPDATE clinics SET archived_at=? WHERE id='c2'", (phones.ts(NOW),))
                said = archive.delete(con, _row(con, "c2"), "demo", archive.CONFIRM_WORD, "test")
                raise KeyError
        except KeyError:
            pass
        res.check("удаление, которое откатилось, файла не трогает", (said, depozit.files()), (archive.DELETED, {near}))


def _start(s: Server) -> tuple[Client, Client, Client, dict, str, str]:
    """Две клиники под одним и тем же ключом, у каждой — программа, телефон и копия."""
    _open(s)
    _open(s, "c2", "BCDEFG")
    optiune_srv(s)
    prog, h2 = Client(s.url), _prog(PC2, "tok-c2")
    t1, t2 = Client(s.url), Client(s.url)
    ids = []
    for h, t in ((_prog(), t1), (h2, t2)):
        _post(prog, "/v1/app/key", KEY, h)
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "prima", "n": 0, "total": 3}, h)
        ids.append(link_http(prog, t, h=h))
    return prog, t1, t2, h2, *ids


def _cur(t: Client, pid: str, head: dict | None = None) -> tuple:
    r = t.get(f"/app/api/copy/cur?tel={pid}", head)
    return r.status, json.loads(r.body)


def suite_server(res: Result) -> None:
    """Весь путь по сети: карточка байт в байт, чужая клиника, стирание, журнал."""
    with switched(more=MARKS) as env, Server(env=env, log_level="info") as s:
        prog, t1, t2, h2, a, b = _start(s)
        blobs = {1: bytes(range(256)) * 9, 2: b"\x02" * 17, 3: b"\x03" * 262144}
        cards = [card(n, ct, T2 if n == 2 else T1) for n, ct in blobs.items()]
        st, got = _post(prog, "/v1/app/copy/put", body(*cards, card(4, t=T3), puls=[card(9)]), _prog())
        res.check("пачка принята", (st, got.get("done"), got.get("refuz"), got.get("cur"), len(got.get("epoca", ""))),
                  (200, [_id(n) for n in (1, 2, 3, 4, 9)], [], 4, 32))
        st, back = _post(t1, "/app/api/copy/get", {"tel": a, "have": [], "want": [_id(n) for n in (1, 2, 3, 4, 9, 50)]})
        res.check("телефон получил те же байты; своих полей хранилища не видит", (st, {c["id"]: {k: v for k, v in c.items() if k != "rev"} for c in back["cards"]}),
                  (200, {c["id"]: {k: v for k, v in c.items() if k != "fp"} for c in [*cards, card(9)]}))
        res.check("первая отправка не кончилась: о пропавших ни слова", (back["gone"], back["cur"], back["rest"]), ([], 4, False))
        done = [_post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "la_zi", "n": 1, "total": 1}, h)[1].get("stare") for h in (_prog(), h2)]
        back = _post(t1, "/app/api/copy/get", {"tel": a, "want": [_id(4), _id(50)]})[1]
        res.check("чужая метка и несуществующая — одинаково", (done, back["gone"], back["cards"]), (["la_zi"] * 2, [_id(4), _id(50)], []))
        st, near = _post(prog, "/v1/app/copy/put", body(card(1, b"\x08" * 30)), h2)
        res.check("соседняя клиника с тем же ключом пишет в свой файл", (st, near["cur"], len(list((s.dir / "depozit").glob("*.db")))), (200, 1, 2))
        res.check("соседний телефон чужих карточек не достаёт", [(x["cards"][0]["ct"] if x.get("cards") else "", x.get("gone")) for x in
                  (_post(t2, "/app/api/copy/get", {"tel": b, "want": [_id(1), _id(2), _id(3)]})[1],)], [(b64(b"\x08" * 30), [_id(2), _id(3)])])
        res.check("чужой телефон — 401, как несуществующий", [_post(t2, "/app/api/copy/get", {"tel": x, "want": [_id(1)]}) for x in (a, "t_" + "0" * 16)] + [_cur(t2, a)],
                  [(401, {"ok": False, "code": "phone_lipsa"})] * 3)
        res.check("чужая программа списка не видит и карточку соседа не стирает",
                  (_post(prog, "/v1/app/copy/list", {"kid": K1["kid"], "dupa": ""}, h2)[1]["rand"],
                   _post(prog, "/v1/app/copy/put", body(drop=(2,)), h2)[1]["cur"], _cur(t1, a)[1]["cur"]),
                  ([[_id(1), card(1, b"\x08" * 30)["fp"], 1]], 1, 4))
        res.check("без токена и с чужим", [_post(prog, "/v1/app/copy/put", body(), h) for h in (None, _prog(token="nu"))],
                  [(401, {"ok": False, "code": "token_missing"}), (401, {"ok": False, "code": "token_unknown"})])
        st, listed = _post(prog, "/v1/app/copy/list", {"kid": K1["kid"], "dupa": _id(3)}, _prog())
        res.check("список программе", (st, listed), (200, {"ok": True, "rand": [[c["id"], c["fp"], 1] for c in (card(4), card(9))], "urm": ""}))
        got = _post(prog, "/v1/app/copy/put", body(drop=(2,), puls=[card(9, b"\x07" * 50)]), _prog())[1]
        st, seen = _cur(t1, a)
        res.check("телефон видит новый счётчик и пульс", (st, got["cur"], seen["cur"], seen["puls"], seen["stare"], bool(seen["prog_at"])), (200, 5, 5, 2, "la_zi", True))
        r = t1.get(f"/app/api/copy/cur?tel={a}")
        res.check("ответ телефону нигде не остаётся", r.headers.get("cache-control"), "no-store")
        res.check("`take` несёт копию", {k: v for k, v in _post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, _prog())[1]["copie"].items() if k in ("on", "stare", "cur", "gen")},
                  {"on": True, "stare": "la_zi", "cur": 5, "gen": 1})
        dump = _dump(s)
        res.ok("в `cloud.db` ни шифровки, ни номера карточки", _id(1) not in dump and all(x["ct"][:60] not in dump for x in cards))
        loc = _sql(s, "SELECT loc FROM copii WHERE clinic_id='c1'")[0][0]
        res.check("погасить: файл стёрт сразу", _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "se_sterge"}, _prog()), (200, {"ok": True, "stare": "oprita"}))
        res.check("от клиники не осталось ни файла, ни -wal, ни -shm", [p.name for p in (s.dir / "depozit").iterdir() if p.name.startswith(loc)], [])
        res.check("погашенную пачка не воскрешает", (_post(prog, "/v1/app/copy/put", body(card(1)), _prog()), len(list((s.dir / "depozit").glob("*.db")))),
                  ((403, {"ok": False, "code": "opt_off"}), 1))
        res.check("телефону — «клиника выключила», соседнему — как было", (_cur(t1, a), _cur(t2, b)[0]), ((403, {"ok": False, "code": "opt_off"}), 200))
        res.check("чужая страница карточек не получит", [t1.get(f"/app/api/copy/cur?tel={a}", h).status for h in ({"Sec-Fetch-Site": "same-site"}, {"Origin": "https://cloud.dentpilot.md"})], [400, 400])
        rows = [x for x in s.log().splitlines() if "HTTP/1.1" in x]
        res.check("якорь: вопросы телефона в журнале доступа есть", any("/app/api/copy/cur?<cod>" in x for x in rows), True)
        res.check("номера телефона в журнале нет", [x for x in s.log().splitlines() if a in x or b in x], [])
        res.ok("в логе сервера нет трейсбека", "Traceback" not in s.log(), s.log()[-1500:])
    head = (CLOUD / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    res.ok("Caddy: параметры `/app/api/*` закрыты и в журнале ошибок", '|^(/app/api/[^?]+[?]).+" "${1}${2}${4}<cod>${3}"' in head)
    res.check("маска: параметры закрыты, адрес виден", [logmask.mask(x) for x in ('"GET /app/api/chei?tel=t_1 HTTP/1.1"', "/app/api/porunci", "/app/clinici?q=a", "/app/api/Rez-2/x_1?tel=t_1")],
              ['"GET /app/api/chei?<cod> HTTP/1.1"', "/app/api/porunci", "/app/clinici?q=a", "/app/api/Rez-2/x_1?<cod>"])


def suite_cheie(res: Result) -> None:
    """Приём перевели на другой компьютер: копию прежнего ключа не прочтёт никто, и она стёрта."""
    with base(), on():
        with db.connect(immediate=True) as con:
            ready(con)
            ready(con, "c2", key=K2)
            stare(con)
            stare(con, cid="c2", kid=K2["kid"])
            loc, near = (con.execute("SELECT loc FROM copii WHERE clinic_id=?", (c,)).fetchone()[0] for c in ("c1", "c2"))
        for x in (loc, near):
            depozit.put(x, [], [(depozit.CARD, _id(1), T1, 1, 0, b"1" * 12, b"2" * 40, "fp")], NEW, 10 ** 6)
        res.check("якорь: ключи на месте — стирать нечего", (copii.curata(), depozit.files()), (0, {loc, near}))
        with db.connect(immediate=True) as con:
            con.execute("UPDATE app_keys SET kid='k_000000000000' WHERE clinic_id='c1'")
        res.check("копия прежнего ключа стёрта, соседняя цела", (copii.curata(), depozit.files()), (1, {near}))
        with db.connect(immediate=True) as con:
            con.execute("UPDATE app_keys SET kid=? WHERE clinic_id='c1'", (K1["kid"],))
            res.check("прежний ключ вернулся: копия не ожила", (copii.acum(con, "c1"), voie(con)), ("oprita", "opt_off"))


def suite_stricat(res: Result) -> None:
    """Файл испорчен: копия продолжается под новым именем, телефон тем временем ничего не стирает."""
    with switched(more=MARKS) as env, Server(env=env) as s:
        prog, t1, _, _, a, _ = _start(s)
        put = lambda *c: _post(prog, "/v1/app/copy/put", body(*c), _prog())      # noqa: E731
        get = lambda: _post(t1, "/app/api/copy/get", {"tel": a, "want": [_id(1)]})      # noqa: E731
        where = lambda: _sql(s, "SELECT loc FROM copii WHERE clinic_id='c1'")[0][0]      # noqa: E731
        was = put(card(1))[1]["epoca"]
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "la_zi", "n": 1, "total": 1}, _prog())
        loc, box = where(), s.dir / "depozit"
        for tail in ("-wal", "-shm"):
            (box / f"{loc}.db{tail}").unlink(missing_ok=True)
        (box / f"{loc}.db").write_bytes(b"nu este o baza de date " * 400)
        off = (503, {"ok": False, "code": "depozit_off"})
        res.check("испорчен: читать и писать нельзя", (get(), put(card(2))), (off, off))
        res.check("испорченный файл: у копии новое имя, прежнего нет", (where() != loc, [p.name for p in box.glob(f"{loc}*")]), (True, []))
        res.check("телефон до новой пачки не стирает", (get(), _cur(t1, a)[1]["epoca"] == was), (off, True))
        st, got = put(card(2))
        res.check("следующая пачка — в новый файл, и копия «догоняет»", (st, got["done"], got["epoca"] != was, _cur(t1, a)[1]["stare"], get()[1]["gone"]),
                  (200, [_id(2)], True, "ramane", []))


def suite_atarna(res: Result) -> None:
    """Хранилище клиники висит: `take` и `copy/cur` отвечают как обычно, остальное — `depozit_off`; отпустило — всё на месте."""
    with switched(more=MARKS + "app.depozit.WAIT = 3.0\n") as env, Server(env=env) as s:
        prog, t1, t2, h2, a, b = _start(s)
        _post(prog, "/v1/app/copy/put", body(card(1)), _prog())
        _post(prog, "/v1/app/copy/put", body(card(1)), h2)
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "la_zi", "n": 1, "total": 1}, _prog())
        loc = _sql(s, "SELECT loc FROM copii WHERE clinic_id='c1'")[0][0]
        con, got = sqlite3.connect(s.dir / "depozit" / f"{loc}.db", isolation_level=None, check_same_thread=False), []
        ask = lambda: got.append(_post(t1, "/app/api/copy/get", {"tel": a, "want": [_id(1)]}))      # noqa: E731
        crowd = [threading.Thread(target=ask) for _ in range(20)]
        try:
            con.execute("PRAGMA locking_mode=EXCLUSIVE")
            con.execute("BEGIN EXCLUSIVE")
            for t in crowd:
                t.start()
            time.sleep(0.5)
            at = time.monotonic()
            calm = [_post(prog, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, _prog())[0], _cur(t1, a)[0], _cur(t2, b)[0]]
            took = time.monotonic() - at
            held = sum(t.is_alive() for t in crowd)
            for t in crowd:
                t.join(30)
            res.ok("якорь: пока отвечали, хранилище висело", held > 0, str(held))
            res.ok("хранилище висит: `take` и `cur` отвечают сразу", calm == [200, 200, 200] and took < 2, f"{calm} за {took:.2f} с")
            res.check("хранилище висит: карточки — `depozit_off`", {(st, d.get("code")) for st, d in got}, {(503, "depozit_off")})
            res.check("хранилище висит: пачка и список — `depozit_off`", [_post(prog, p, x, _prog()) for p, x in
                      (("/v1/app/copy/put", body(card(2))), ("/v1/app/copy/list", {"kid": K1["kid"]}))], [(503, {"ok": False, "code": "depozit_off"})] * 2)
            slow = threading.Thread(target=lambda: _post(Client(s.url), "/v1/app/copy/put", body(card(2)), _prog()))
            slow.start()
            time.sleep(0.5)
            at = time.monotonic()
            second = _post(prog, "/v1/app/copy/put", body(drop=(1,)), _prog())
            took = time.monotonic() - at
            res.ok("якорь: первая пачка ещё висит", slow.is_alive())
            slow.join(30)
            res.check("пока одна пачка пишется, следующая не ждёт рядом с ней", (second, took < 1.5), ((503, {"ok": False, "code": "depozit_off"}), True))
            res.check("соседняя клиника работает", _post(t2, "/app/api/copy/get", {"tel": b, "want": [_id(1)]})[0], 200)
        finally:
            con.close()
        st, back = _post(t1, "/app/api/copy/get", {"tel": a, "want": [_id(1), _id(2)]})
        res.check("отпустило: карточка на месте, непринятой нет", (st, [c["id"] for c in back["cards"]], back["gone"]), (200, [_id(1)], [_id(2)]))
        res.ok("в логе сервера нет трейсбека", "Traceback" not in s.log(), s.log()[-1500:])


def suite_pool(res: Result) -> None:
    """Вызовов хранилища разом — не больше предела, и место возвращается после сбоя."""
    async def go() -> list:
        out = []
        for busy in (routes_copie.BUSY_MAX, 0):
            routes_copie._busy = busy
            try:
                out.append(await routes_copie._ask(lambda: "ok"))
            except depozit.Oprit:
                out.append("Oprit")
        try:
            await routes_copie._ask(lambda: 1 // 0)
        except ZeroDivisionError:
            out.append(routes_copie._busy)
        return out
    res.ok("предел меньше пула потоков", 0 < routes_copie.BUSY_MAX < 40, str(routes_copie.BUSY_MAX))
    res.check("лишний вызов — отказ сразу, свободному место есть, сбой место возвращает", asyncio.run(go()), ["Oprit", "ok", 0])


def suite_alone(res: Result) -> None:
    """Пачки одной клиники — по одной; уборка, которой помешала база, ответа не роняет."""
    async def go() -> list:
        out, gate = [], asyncio.Event()

        async def hold():
            await gate.wait()
            return "first"

        async def quick():
            return "ok"

        async def ask(cid, act):
            try:
                out.append(await routes_copie._alone(cid, act))
            except depozit.Oprit:
                out.append("Oprit")
        first = asyncio.create_task(ask("c1", hold))
        await asyncio.sleep(0)
        await ask("c1", quick)
        await ask("c2", quick)
        gate.set()
        await first
        await ask("c1", quick)
        return out
    res.check("вторая пачка той же клиники — отказ, соседняя идёт, после первой место есть", asyncio.run(go()), ["Oprit", "ok", "first", "ok"])
    was = copii.curata

    def locked():
        raise sqlite3.OperationalError("database is locked")
    copii.curata = locked
    try:
        asyncio.run(routes_copie._sweep())
        got = "ok"
    except sqlite3.Error as e:
        got = str(e)
    finally:
        copii.curata = was
    res.check("уборке помешала база: доделает задача, ответ прежний", got, "ok")


def suite_off(res: Result) -> None:
    """Раздел выключен, как в продукте: адреса отвечают как несуществующий, `take` прежний, на диске ничего."""
    res.ok("в продукте раздел выключен", phones.ON is False)
    with Server(env=ENV) as s:
        _open(s)
        c, none = Client(s.url), Client(s.url).get("/app/api/nimic")
        calls = [_post(c, p, body(card(1)), _prog()) for p in ("/v1/app/copy/put", "/v1/app/copy/list", "/v1/app/copy/stare", "/app/api/copy/get")]
        r = c.get("/app/api/copy/cur?tel=t_" + "0" * 16)
        res.check("выключено: как несуществующий адрес", ([*calls, (r.status, json.loads(r.body))]), [(none.status, json.loads(none.body))] * 5)
        _post(c, "/v1/app/key", KEY, _prog())
        res.ok("выключено: поля `copie` у программы нет", "copie" not in _post(c, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, _prog())[1])
        res.check("выключено: ни строки, ни папки", (_sql(s, "SELECT count(*) FROM copii")[0][0], (s.dir / "depozit").exists()), (0, False))


SUITES = [
    ("Копия: право программы", suite_voie),
    ("Копия: компьютер из старого образа", suite_imagine),
    ("Копия: поле `copie`", suite_take),
    ("Копия: разбор пачки", suite_pachet),
    ("Копия: общие образцы", suite_wire),
    ("Копия: итог пачки", suite_primit),
    ("Копия: телефон", suite_telefon),
    ("Копия: квота", suite_rate),
    ("Копия: уборка", suite_curata),
    ("Копия: весь путь по сети", suite_server),
    ("Копия: приём перевели, прежняя стёрта", suite_cheie),
    ("Копия: испорченный файл", suite_stricat),
    ("Копия: хранилище висит", suite_atarna),
    ("Копия: предел вызовов", suite_pool),
    ("Копия: по одной пачке", suite_alone),
    ("Копия: выключено", suite_off),
]

if __name__ == "__main__":
    from harness import run
    sys.exit(run(SUITES))
