"""Телефоны брони: подключение двойниками обеих сторон, тариф, снимок часов, кука, сроки, кабинет, закрытый раздел."""
import base64
import hashlib
import itertools
import json
import re
import secrets
import sqlite3
import sys
import tempfile
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path

from harness import CLOUD, ROOT, Client, Result, Server, load_by_path

sys.path.insert(0, str(CLOUD))
from app import archive, auth, catalog, config, db, logmask, phones, plicuri, rezervari, views  # noqa: E402
from test_branches import DIRECTOR, _enter, _register, _sql  # noqa: E402
from test_catalog import ENV, NOW, _clinic, _mem, _row  # noqa: E402
from test_cereri import CT, ENC, K1, K2, KINDS, PC1, WIRE, _open, _post, _prog  # noqa: E402
from test_patient import _dump, _node  # noqa: E402
from test_pwa import ANDROID, IPHONE  # noqa: E402

IP = "203.0.113.9"
MACBOOK = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
PKT = WIRE["keys"]["phone"]["pk"]
STEPS, SHAPE = WIRE["link_server"], WIRE["link"]


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _digest(tag: str, lid: str, *parts: str) -> bytes:
    raws = [tag.encode(), lid.encode(), *(base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)) for p in parts)]
    return hashlib.sha256(b"".join(len(b).to_bytes(2, "big") + b for b in raws)).digest()


def promise(lid: str, pkc: str, pkt: str, nt: str) -> str:
    return b64(_digest("DentPilot legare v1", lid, pkc, pkt, nt))


def digits(lid: str, pkc: str, pkt: str, nc: str, nt: str) -> str:
    return f"{int.from_bytes(_digest('DentPilot cod v1', lid, pkc, pkt, nc, nt)[:4], 'big') % 10 ** 6:06d}"


@contextmanager
def on(ios: bool = False, cereri: bool = True):
    """Раздел включён в этом процессе."""
    was = phones.ON, phones.IOS_REZ, catalog.ON
    phones.ON, phones.IOS_REZ, catalog.ON = True, ios, cereri
    for hits in (phones._misses, rezervari._sent):
        hits.clear()
    try:
        yield
    finally:
        phones.ON, phones.IOS_REZ, catalog.ON = was


@contextmanager
def switched(cereri: bool = True, more: str = ""):
    """Окружение сервера, где брони открыты."""
    with tempfile.TemporaryDirectory(prefix="dp_rez_on_") as d:
        Path(d, "sitecustomize.py").write_text(
            f"import sys\nsys.path.insert(0, {str(CLOUD)!r})\nimport app.catalog, app.phones\n"
            f"app.catalog.ON = {cereri}\napp.phones.ON = True\n{more}", encoding="utf-8")
        yield {**ENV, "PYTHONPATH": d}


def ready(con, cid: str = "c1", tier: str = "premium", days: int = 400, key: dict = K1, kinds=KINDS):
    """Клиника с тарифом и ключом программы."""
    _clinic(con, cid, days=days)
    con.execute("UPDATE subscriptions SET tier=? WHERE clinic_id=?", (tier, cid))
    rezervari.put_key(con, _row(con, cid), PC1, {"kid": key["kid"], "pk": key["pk"], "kinds": kinds}, NOW, {})


_OM = itertools.count(1)


def om_nou() -> str:
    """Номер ещё одного выдуманного человека."""
    return f"o_{next(_OM):012d}"


def pin(n: int) -> str:
    """Доказательство PIN, каким его шлёт телефон."""
    return b64(hashlib.sha256(f"pin {n}".encode()).digest())


def half(con, secret: str, tel: str, n: int = 1, op: str = "set", ce: str = "pin", now=NOW, **over) -> dict:
    """Дверь половины PIN без сети; удача — `ok`."""
    return {"code": "ok", **getattr(phones, f"half_{op}")(con, secret, {"tel": tel, "ce": ce, "dovada": pin(n), **over}, now)[1]}


def new(con, role: str = "director", cid: str = "c1", key: dict = K1, now=NOW, om: str = "") -> dict:
    return phones.link_new(con, _row(con, cid), {"kid": key["kid"], "role": role, "om": om or om_nou()}, now)[1]


def start(con, code: str, ua: str = ANDROID, touch: int = 5, cookie: str = "", now=NOW, ip: str = IP) -> dict:
    return {"code": "ok", **phones.link_start(con, {"code": code, "touch": touch}, ua, cookie, ip, now)[1]}


def link(con, role: str = "director", cid: str = "c1", cookie: str = "", ua: str = ANDROID, now=NOW, key: dict = K1,
         pk: str = PKT, om: str = "", with_pin: bool = True) -> tuple[str, str]:
    """Весь порядок § 3.2 двумя двойниками и PIN → (номер телефона, секрет куки)."""
    c = _row(con, cid)
    n = new(con, role, cid, key, now, om)
    t = start(con, n["code"], ua, cookie=cookie, now=now)
    me = {"lid": t["lid"], "key": t["key"]}
    nt, nc = b64(secrets.token_bytes(16)), b64(secrets.token_bytes(16))
    phones.link_key(con, {**me, "pk": pk, "com": promise(t["lid"], t["pk"], pk, nt)}, now)
    phones.link_step(con, c, {"lid": n["lid"], "nc": nc}, now)
    phones.link_open(con, {**me, "nt": nt}, now)
    phones.link_yes(con, {**me, "yes": True}, now)
    phones.link_end(con, c, {"lid": n["lid"], "yes": True}, now)
    http, got, secret = phones.link_wait(con, t["lid"], t["key"], cookie, now)
    assert http == 200 and got["step"] == "done", got
    if with_pin:
        assert half(con, secret, got["phone"], now=now)["code"] == "ok"
    return got["phone"], secret


def take(con, now=NOW, cid: str = "c1", kid: str = K1["kid"], device: str = PC1) -> dict:
    return rezervari.take(con, _row(con, cid), device, {"kid": kid, "kinds": KINDS}, now, {})[1]


def states(con, now=NOW, cid: str = "c1", kid: str = K1["kid"]) -> dict:
    return {p["id"]: p["state"] for p in take(con, now, cid, kid)["phones"]}


def code_of(got: tuple) -> str:
    return got[1].get("code", "ok")


def suite_wire(res: Result) -> None:
    """Общий файл и сторона программы: пределы, шаги, коды; двойники считают те же цифры."""
    aw = load_by_path("dp_app_wire_rez", ROOT / "bot" / "app" / "core" / "app_wire.py")
    res.check("пределы шифровок — из общего файла", plicuri.CT_CAP, {k: v["cap"] for k, v in WIRE["kinds"].items()})
    res.check("предел брони — как у программы", plicuri.CT_CAP["rezervare"], aw.CT_CAP["rezervare"])
    res.check("шаги, состояния, страница, срок и вид кода — из общего файла",
              ([phones.WAIT, phones.SENT, phones.NONCE, phones.COMPARE, phones.DONE, phones.REFUSED],
               [phones.PHONE_ON, phones.PHONE_OVER, phones.PHONE_OFF], phones.PAGE, phones.LINK_FOR.total_seconds(),
               f"^[{phones.ALPHABET}]{{{phones.CODE_LEN}}}$"),
              (STEPS["step"], STEPS["phone_state"], STEPS["page"], STEPS["ttl_s"], STEPS["code"]))
    known = set(WIRE["codes"]["rez_server"])
    res.check("отказы телефону — все из общего файла, кроме шагов подключения и снимка",
              (known - set(phones.HTTP), set(phones.HTTP) - known), (set(), {"bad_code", "bad_step", "seq_old", "gone", "prea_multi", "prea_multe_telefoane", "phone_lipsa", "se_verifica", "half_gone", "pin_gresit"}))
    res.check("состояния посылки — слова общего файла", {rezervari.WAIT, rezervari.TAKEN, rezervari.DROPPED, rezervari.LATE}
              - set(WIRE["codes"]["rez_state"]), set())
    res.check("двойники считают обязательство и цифры, как программа и телефон",
              (promise(SHAPE["lid"], K1["pk"], PKT, SHAPE["nt"]), digits(SHAPE["lid"], K1["pk"], PKT, SHAPE["nc"], SHAPE["nt"])),
              (SHAPE["com"], SHAPE["cod"]))


def suite_step(res: Result) -> None:
    """Сервер, уже стоящий на схеме 31, получает телефоны при следующем старте."""
    tables = ["phone_links", "phone_out", "phone_snaps", "phones"]
    keep = config.DB_PATH, db.SCHEMA_VERSION
    with tempfile.TemporaryDirectory(prefix="dp_step32_") as d:
        config.DB_PATH = Path(d, "c.db")

        def start(last: int) -> list:
            db.SCHEMA_VERSION = last
            db.init()
            with closing(sqlite3.connect(config.DB_PATH)) as con:
                return [con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0],
                        [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'phone%' ORDER BY 1")],
                        "pauza" in {r[1] for r in con.execute("PRAGMA table_info(clinic_cards)")}]
        try:
            res.check("схема 31: перерыв есть, телефонов ещё нет", start(31), ["31", [], True])
            res.check("следующий старт ставит телефоны", start(32), ["32", tables, True])
            with closing(sqlite3.connect(config.DB_PATH)) as con, con:
                con.execute("UPDATE schema_meta SET value='31' WHERE key='version'")
            res.check("повтор шага 32 безвреден", start(32), ["32", tables, True])
        finally:
            config.DB_PATH, db.SCHEMA_VERSION = keep


def suite_schema(res: Result) -> None:
    with _mem(31) as con:
        _clinic(con)
        db.MIGRATIONS[32][3], whole = "CREATE TABLE phones(", db.MIGRATIONS[32][3]
        try:
            db.apply_step(con, 32)
            torn = False
        except sqlite3.OperationalError:
            torn = True
        finally:
            db.MIGRATIONS[32][3] = whole
        db.apply_step(con, 32)
        db.apply_step(con, 32)
        res.ok("шаг 32 после обрыва и повтора: таблицы на месте и пусты",
               torn and all(con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] == 0
                            for t in ("phones", "phone_links", "phone_snaps", "phone_out")))
    cols = lambda t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")}      # noqa: E731
    with _mem() as con:
        res.check("таблица телефонов: ни имени, ни почты, ни номера, секрет — только хешем",
                  cols("phones") & {"name", "email", "phone", "secret", "user", "account_id"}, set())
        order = [archive.CLEARED.index(t) for t in ("phone_out", "phone_snaps", "app_in", "phone_links", "phones", "app_keys")]
        res.check("удаление клиники: дети раньше родителей", order, sorted(order))


def suite_link(res: Result) -> None:
    """Порядок подключения: каждый шаг в свой черёд и один раз; повторы, обрывы, подмена, чужое и протухшее — отказ."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        c1, c2 = _row(con), _row(con, "c2")
        n = new(con)
        res.ok("код: восемь знаков, адрес с кодом после «#», срок десять минут, iPhone закрыт",
               re.fullmatch(STEPS["code"], n["code"]) and n["url"].endswith("/app/leaga#" + n["code"]) and n["ios"] is False
               and db.parse_ts(n["until"]) == NOW + timedelta(minutes=10), n)
        res.ok("адрес кода — телефонный, не адрес кабинета", n["url"].startswith(config.TEL_URL + "/app/") and config.TEL_URL != config.BASE_URL, n["url"])
        dump = "\n".join(con.iterdump())
        res.ok("кода в базе нет, только хеш", n["code"] not in dump)
        res.check("программа до телефона: ждём; число программы рано",
                  (phones.link_look(con, c1, n["lid"], NOW)[1]["step"], code_of(phones.link_step(con, c1, {"lid": n["lid"], "nc": SHAPE["nc"]}, NOW))),
                  ("wait", "bad_step"))
        res.check("чужая клиника попытку не видит и не двигает",
                  [code_of(x) for x in (phones.link_look(con, c2, n["lid"], NOW), phones.link_step(con, c2, {"lid": n["lid"], "nc": SHAPE["nc"]}, NOW),
                                        phones.link_end(con, c2, {"lid": n["lid"], "yes": True}, NOW))], ["gone"] * 3)
        t = start(con, n["code"][:4].lower() + "-" + n["code"][4:])
        res.check("телефон получает клинику и её ключ", (t["clinic"], t["name"], t["kid"], t["pk"], t["lid"]),
                  ("c1", "Clinica", K1["kid"], K1["pk"], n["lid"]))
        res.check("тот же код второй раз не годится", start(con, n["code"])["code"], "bad_code")
        res.ok("секрета попытки в базе нет", t["key"] not in "\n".join(con.iterdump()))
        me, nt = {"lid": t["lid"], "key": t["key"]}, SHAPE["nt"]
        com = promise(t["lid"], t["pk"], PKT, nt)
        res.check("без секрета попытки и с чужим — отказ",
                  [code_of(phones.link_key(con, {**me, "key": k, "pk": PKT, "com": com}, NOW)) for k in ("", "x", None)], ["gone"] * 3)
        off = b64(b"\x04" + b"\x01" * 64)
        res.check("ключ вне кривой и короткое обязательство — отказ",
                  [code_of(phones.link_key(con, {**me, "pk": p, "com": c}, NOW)) for p, c in ((off, com), (PKT, com[:-3]), (PKT, None))],
                  ["unknown"] * 3)
        res.check("раскрыть число или сказать «да» рано", [code_of(phones.link_open(con, {**me, "nt": nt}, NOW)),
                                                          code_of(phones.link_yes(con, {**me, "yes": True}, NOW))], ["bad_step"] * 2)
        good = {**me, "pk": PKT, "com": com}
        res.check("ключ и обязательство: приняты, повтор — успех, другие — отказ",
                  [code_of(phones.link_key(con, b, NOW)) for b in (good, good, {**good, "pk": K2["pk"]}, {**good, "com": promise(t["lid"], t["pk"], PKT, SHAPE["nc"])})],
                  ["ok", "ok", "bad_step", "bad_step"])
        look = phones.link_look(con, c1, n["lid"], NOW)[1]
        res.check("программа видит ключ, обязательство и подпись телефона; числа телефона ещё нет",
                  look, {"ok": True, "step": "sent", "label": "Android · Chrome", "pk": PKT, "com": com, "nt": ""})
        res.check("раскрыть число раньше числа программы нельзя", code_of(phones.link_open(con, {**me, "nt": nt}, NOW)), "bad_step")
        nc = SHAPE["nc"]
        res.check("число программы: одно; повтор — успех, другое — отказ",
                  [code_of(phones.link_step(con, c1, {"lid": n["lid"], "nc": x}, NOW)) for x in (nc, nc, SHAPE["nt"], "коротко")],
                  ["ok", "ok", "bad_step", "bad_json"])
        res.check("«да» программы раньше сравнения — отказ", code_of(phones.link_end(con, c1, {"lid": n["lid"], "yes": True}, NOW)), "bad_step")
        res.check("телефон видит число программы", phones.link_wait(con, t["lid"], t["key"], "", NOW)[1]["nc"], nc)
        res.check("число телефона: одно", [code_of(phones.link_open(con, {**me, "nt": x}, NOW)) for x in (nt, nt, nc)], ["ok", "ok", "bad_step"])
        end = phones.link_end(con, c1, {"lid": n["lid"], "yes": True}, NOW)[1]
        res.check("«да» программы одно: телефона ещё нет ни в списке, ни с кукой",
                  (states(con), phones.link_wait(con, t["lid"], t["key"], "", NOW)[2]), ({}, ""))
        phones.link_yes(con, {**me, "yes": True}, NOW)
        res.check("«да» с обеих сторон: телефон в списке, кука — секрет попытки",
                  (states(con), phones.link_wait(con, t["lid"], t["key"], "", NOW)[2]), ({end["phone"]: "on"}, t["key"]))
        res.check("повтор «да» программы — тот же номер", phones.link_end(con, c1, {"lid": n["lid"], "yes": True}, NOW)[1], end)
        res.check("куку без секрета попытки не взять", phones.link_wait(con, t["lid"], "x", "", NOW)[1:], ({"ok": False, "code": "gone"}, ""))
        res.check("ключ телефона лежит под прежней точкой", con.execute("SELECT pk, kid, role FROM phones").fetchone()[:], (PKT, K1["kid"], "director"))
        res.check("протухло: программа, телефон и повтор «да» — нет такой попытки",
                  [code_of(phones.link_look(con, c1, n["lid"], NOW + phones.LINK_FOR)),
                   code_of(phones.link_wait(con, t["lid"], t["key"], "", NOW + phones.LINK_FOR)),
                   code_of(phones.link_end(con, c1, {"lid": n["lid"], "yes": True}, NOW + phones.LINK_FOR))], ["gone"] * 3)
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        c1 = _row(con)
        n = new(con)
        res.check("код протух — отказ тем же словом, что неверный",
                  [start(con, n["code"], now=NOW + phones.LINK_FOR)["code"], start(con, "AAAAAAAA")["code"], start(con, "")["code"]], ["bad_code"] * 3)
        again = new(con)
        res.check("новый код клиники сжигает прежний", (start(con, n["code"])["code"], start(con, again["code"])["ok"]), ("bad_code", True))
        for who in ("программа", "телефон"):
            n = new(con)
            t = start(con, n["code"])
            me = {"lid": t["lid"], "key": t["key"]}
            phones.link_key(con, {**me, "pk": PKT, "com": promise(t["lid"], t["pk"], PKT, nt)}, NOW)
            phones.link_step(con, c1, {"lid": n["lid"], "nc": nc}, NOW)
            phones.link_open(con, {**me, "nt": nt}, NOW)
            if who == "программа":
                phones.link_end(con, c1, {"lid": n["lid"], "yes": False}, NOW)
            else:
                phones.link_yes(con, {**me, "yes": False}, NOW)
            res.check(f"«нет» — {who}: попытка сгорела для обеих сторон",
                      (phones.link_look(con, c1, n["lid"], NOW)[1]["step"], phones.link_wait(con, t["lid"], t["key"], "", NOW)[1]["step"],
                       code_of(phones.link_end(con, c1, {"lid": n["lid"], "yes": True}, NOW)), code_of(phones.link_yes(con, {**me, "yes": True}, NOW)),
                       states(con)), ("refused", "refused", "bad_step", "bad_step", {}))
        n = new(con)
        t = start(con, n["code"])
        rezervari.put_key(con, c1, PC1, {"kid": WIRE["keys"]["stranger"]["kid"], "pk": WIRE["keys"]["stranger"]["pk"], "kinds": KINDS}, NOW, {})
        res.check("ключ клиники сменился посреди подключения — попытка сгорела", phones.link_look(con, c1, n["lid"], NOW)[1]["step"], "refused")
        res.check("подключать под ключом, которого сервер не знает, нельзя", code_of(phones.link_new(con, c1, {"kid": K1["kid"], "role": "director", "om": om_nou()}, NOW)), "bad_key")
        phones._misses.clear()
        res.check("двадцать неверных кодов с адреса — дальше нельзя и верным",
                  ([start(con, "BBBBBBBB")["code"] for _ in range(20)][-1], start(con, new(con, cid="c2", key=K2)["code"])["code"]), ("bad_code", "slow_down"))
        for _ in range(phones.LINKS_MAX):
            last = new(con, cid="c2", key=K2)
        res.check("попыток клиники за десять минут — не без счёта", last["code"], "slow_down")


def suite_ios(res: Result) -> None:
    """Выключатель iPhone: код не гаснет, Android и компьютер проходят; открыли — проходит и iPhone."""
    with _mem() as con, on():
        ready(con)
        code = new(con)["code"]
        res.check("iPhone и iPad под видом Mac — закрыто", [start(con, code, ua, touch)["code"] for ua, touch in ((IPHONE, 5), (MACBOOK, 5))], ["ios_off"] * 2)
        res.ok("код жив: им подключается Android", start(con, code)["ok"])
        res.ok("компьютер Mac без касания проходит", start(con, new(con)["code"], MACBOOK, 0)["ok"])
    with _mem() as con, on(ios=True):
        ready(con)
        n = new(con)
        res.check("выключатель открыт: программа знает, iPhone проходит", (n["ios"], start(con, n["code"], IPHONE)["ok"]), (True, True))


def suite_tariff(res: Result) -> None:
    """Место занимает человек, а не телефон; третье слово роли есть у всех вариантов; не оплачено — закрыто всем."""
    subs = {"basic": ("standard", "basic"), "plus": ("standard", "plus"), "premium": ("standard", "premium"), "trial": ("trial", "basic")}
    with _mem() as con, on():
        ready(con)
        sub = lambda p, t: con.execute("UPDATE subscriptions SET plan=?, tier=?", (p, t))      # noqa: E731
        got = {}
        for name, both in subs.items():
            sub(*both)
            got[name] = take(con)["rez"]
        res.check("слова ролей — одни у всех, людей — по варианту", got,
                  {k: {"on": True, "roles": ["director", "receptie", "medic"], "max": n} for k, n in {"basic": 1, "plus": 3, "premium": 10, "trial": 3}.items()})
        sub("standard", "basic")
        me = om_nou()
        a = link(con, om=me)[0]
        res.ok("два телефона одного человека — место одно", "lid" in new(con, "receptie", om=me))
        b = link(con, "receptie", om=me)[0]
        res.check("оба работают, второму человеку места нет", (states(con), new(con)["code"], "lid" in new(con, om=me)), ({a: "on", b: "on"}, "prea_multi", True))
        link(con, om=me)
        res.check("четвёртого телефона у человека нет", new(con, om=me)["code"], "prea_multe_telefoane")
        res.check("без номера человека и с кривым — отказ", [code_of(phones.link_new(con, _row(con), {"kid": K1["kid"], "role": "director", "om": x}, NOW))
                                                          for x in (None, "", "o_", "o_0000000000001", ["o_000000000001"], "o_00000000000\n")], ["bad_json"] * 6)
        res.check("чужое слово вместо роли", [new(con, r)["code"] for r in ("asistent", None, ["director"])], ["rez_off"] * 3)
        con.execute("UPDATE subscriptions SET valid_until=?", (phones.ts(NOW - timedelta(days=15)),))
        res.check("льгота кончилась — закрыто и код не выдаётся", (take(con)["rez"], new(con)["code"]),
                  ({"on": False, "roles": [], "max": 0}, "rez_off"))
        con.execute("UPDATE subscriptions SET valid_until=?", (phones.ts(NOW - timedelta(days=13)),))
        res.ok("в льготе работают", take(con)["rez"]["on"])
    with _mem() as con, on():
        ready(con, tier="basic")
        two = [new(con), new(con)]
        n = two[1]
        t = start(con, n["code"])
        link(con)
        res.check("место заняли, пока сравнивали цифры: попытка сгорела с новым кодом",
                  (phones.link_look(con, _row(con), n["lid"], NOW)[1]["step"], bool(t["ok"])), ("refused", True))


def suite_login(res: Result) -> None:
    """Кука: одна на все клиники, свой вид подписи; чужое не видно; месяц без открытия, отключение, смена ключа."""
    raw = auth.phone_cookie("секрет")
    res.check("кука телефона — своего вида: ни кабинет, ни админка её не читают",
              {k: auth._read(k, raw) for k in ("telefon", "account", "clinic", "admin", "conv", "oauth")},
              {"telefon": "секрет", **dict.fromkeys(("account", "clinic", "admin", "conv", "oauth"))})
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        a, s1 = link(con)
        b, s2 = link(con, cid="c2", cookie=s1, key=K2)
        other, s3 = link(con, "receptie")
        res.check("вторая клиника — та же кука, своя строка", (s1 == s2, [r["id"] for r in phones.mine(con, s1, NOW)]), (True, [a, b]))
        res.check("чужой телефон чужой кукой не взять", (phones.pick(phones.mine(con, s3, NOW), a), phones.pick(phones.mine(con, s1, NOW), other)), (None, None))
        res.check("клиник две — без выбора ни одна", phones.pick(phones.mine(con, s1, NOW), None), None)
        res.check("чужая клиника телефон не отключит, ответ тот же", (phones.phone_off(con, _row(con, "c2"), {"id": a}, NOW), states(con)[a]), (phones.OK, "on"))
        redo, s4 = link(con, cookie=s1)
        res.check("подключили снова: прежняя строка погасла, кука прежняя", (s4 == s1, states(con)[a], states(con)[redo]), (True, "off", "on"))
        late = NOW + phones.IDLE_FOR
        res.check("месяц без открытия — вход кончился, программе — отключён", (phones.mine(con, s3, late), states(con, late)[other]), ([], "off"))
        phones.look(con, s1, redo, NOW + timedelta(days=20))
        res.check("открытие продлевает вход во всех клиниках", len(phones.mine(con, s1, late)), 2)
        want = lambda t: {p["id"]: p["want"] for p in take(con, t)["phones"]}      # noqa: E731
        phones.look(con, s1, redo, NOW)
        res.check("экран открыт — свежие часы просят десять минут и только этому", (want(NOW), want(NOW + phones.LOOK_FOR)[redo]),
                  ({redo: True, other: False, a: False}, False))
        rezervari.put_key(con, _row(con), PC1, {"kid": WIRE["keys"]["stranger"]["kid"], "pk": WIRE["keys"]["stranger"]["pk"], "kinds": KINDS}, NOW, {})
        res.check("новый ключ клиники: телефон прежнего ключа просят подключить заново, программе он не виден",
                  (phones.problem(con, phones.mine(con, s1, NOW)[1], NOW), take(con, kid=WIRE["keys"]["stranger"]["kid"])["phones"]), ("key_changed", []))
        res.check("отключить сам: осталась одна клиника, потом ни одной",
                  [phones.leave(con, s1, p, NOW)[1].get("left") for p in (redo, b)] + [code_of(phones.leave(con, s1, b, NOW))], [1, 0, "phone_off"])
        gone = con.execute("SELECT secret_hash, pk, endpoint FROM phones WHERE id=?", (redo,)).fetchone()
        res.check("отключённый: ни входа, ни ключа, ни подписки", gone[:], ("", "", None))
        res.check("в журнале — подпись и вид доступа, без номера телефона",
                  con.execute("SELECT DISTINCT detail FROM audit WHERE what IN ('rez_phone_on','rez_phone_off') ORDER BY 1").fetchall()[0][0],
                  "Android · Chrome, director")
    res.ok("слова журнала есть", {"rez_phone_on", "rez_phone_off"} <= set(views.AUDIT_RU))


def suite_snap(res: Result) -> None:
    """Снимок часов: только своему и живому телефону, номером вперёд, сутки без подтверждения, предел размера."""
    with _mem() as con, on():
        ready(con)
        ready(con, "c2", key=K2)
        p, secret = link(con)
        far, other = link(con, cid="c2", key=K2)
        put = lambda now=NOW, cid="c1", **b: code_of(phones.snap_put(con, _row(con, cid), {"phone": p, **b}, now))      # noqa: E731
        full = {"enc": ENC, "ct": CT}
        res.check("«не изменилось» без снимка — прислать целиком", put(seq=1), "seq_old")
        res.check("снимок принят, повтор — успех, тот же номер с другим — отказ, старый номер — отказ",
                  [put(seq=5, **full), put(seq=5, **full), put(seq=5, enc=ENC, ct=CT[:-4]), put(seq=4, **full), put(seq=4)],
                  ["ok", "ok", "seq_old", "seq_old", "seq_old"])
        res.check("чужая клиника этому телефону снимка не положит", put(cid="c2", seq=9, **full), "gone")
        res.check("кривое — отказ", [put(seq=s, **full) for s in ("6", -1, True, None, 2 ** 60)] + [put(seq=6, enc=ENC), put(seq=6, enc="x", ct=CT)], ["bad_json"] * 7)
        most = b64(b"\x05" * 65536)
        res.check("64 КиБ проходят, байт сверх — нет", [put(seq=6, enc=ENC, ct=most), put(seq=7, enc=ENC, ct=b64(b"\x05" * 65537)), put(seq=7, enc=ENC, ct=b64(b"\x05" * 90000))],
                  ["ok", "too_big", "too_big"])
        cur = lambda s, have=-1, now=NOW: rezervari.view(con, s, "", have, now)[1]["cur"]["ore"]      # noqa: E731
        res.check("телефон получает свой снимок; тот же номер — без шифровки", (cur(secret)["ct"] == most, sorted(cur(secret, 6))), (True, ["ok_at", "seq"]))
        res.check("чужой телефон его не видит", cur(other), None)
        day = NOW + timedelta(hours=23)
        put(day, seq=6)
        res.check("подтверждение продлевает сутки; без него снимка нет", (cur(secret, 6, NOW + timedelta(hours=40)) is not None,
                                                                       cur(secret, 6, day + timedelta(hours=24))), (True, None))
        res.check("программа начала номера заново — после суток можно", put(day + timedelta(hours=24), seq=1, **full), "ok")
        con.execute("UPDATE subscriptions SET tier='basic' WHERE clinic_id='c1'")
        who = con.execute("SELECT om FROM phones WHERE id=?", (p,)).fetchone()[0]
        con.execute("UPDATE phones SET om='' WHERE id=?", (p,))
        res.check("лишнему — ни положить, ни показать", (put(seq=2, **full), cur(secret, now=day + timedelta(hours=24))), ("rez_off", None))
        con.execute("UPDATE phones SET om=? WHERE id=?", (who, p))
        phones.phone_off(con, _row(con), {"id": p}, NOW)
        res.check("отключённому — ни положить, ни показать, снимок стёрт",
                  (put(seq=3, **full), rezervari.view(con, secret, p, -1, NOW)[1]["code"], con.execute("SELECT count(*) FROM phone_snaps").fetchone()[0]),
                  ("gone", "phone_off", 0))
        assert far


def suite_purge(res: Result) -> None:
    """Сроки: на границах чистка стирает ровно то, чего уже не отдаёт чтение."""
    with _mem() as con, on():
        ready(con)
        count = lambda t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]      # noqa: E731
        p, secret = link(con)
        phones.snap_put(con, _row(con), {"phone": p, "seq": 1, "enc": ENC, "ct": CT}, NOW)
        tick = timedelta(seconds=1)
        rows = []
        for t in (phones.LINK_FOR - tick, phones.LINK_FOR, phones.SNAP_FOR - tick, phones.SNAP_FOR, phones.IDLE_FOR - tick, phones.IDLE_FOR,
                  phones.IDLE_FOR + phones.OFF_KEEP - tick, phones.IDLE_FOR + phones.OFF_KEEP):
            rezervari.purge(con, NOW + t)
            rows.append((count("phone_links"), count("phone_snaps"), count("phones"), len(phones.mine(con, secret, NOW + t))))
        res.check("попытка 10 минут, снимок сутки, вход 30 дней, строка отключённого ещё 30", rows,
                  [(1, 1, 1, 1), (0, 1, 1, 1), (0, 1, 1, 1), (0, 0, 1, 1), (0, 0, 1, 1), (0, 0, 1, 0), (0, 0, 1, 0), (0, 0, 0, 0)])


ADDR = (("GET", "/app/api/link/x"), ("GET", "/app/api/chei"), ("POST", "/v1/app/people"), *(("POST", f"/app/api/half/{x}") for x in ("set", "open", "drop")), ("GET", "/app/api/rez"), ("GET", "/app/api/phone/keep"), ("GET", "/v1/app/link/x"),
        *(("POST", "/app/api/" + p) for p in ("link/start", "link/key", "link/open", "link/yes", "rez", "rez/look", "rez/drop", "rez/seen",
                                              "phone/push", "phone/push/off", "phone/off")),
        *(("POST", "/v1/app/" + p) for p in ("snap", "link/new", "link/step", "link/end", "phone/off")))


def suite_off(res: Result) -> None:
    """Константа выключена: новые адреса — как несуществующие, забор прежний, кабинет байт в байт прежний."""
    from test_routes import SNAPSHOT
    mine = {(m, re.sub(r"\{\w+\}", "x", p)) for m, p, f in SNAPSHOT if f.startswith("tel_") and p.startswith("/app/api/") or p.startswith(("/v1/app/link", "/v1/app/snap", "/v1/app/phone", "/v1/app/people"))}
    res.check("проверка знает каждый новый адрес", set(ADDR), mine)
    res.ok("в исходниках брони и iPhone выключены", (phones.ON, phones.IOS_REZ) == (False, False))
    from test_catalog import _switched
    with _switched(True) as env, Server(env=env) as s:
        _open(s)
        anon = Client(s.url)
        nowhere, before = anon.get("/nu-exista"), _dump(s)
        got = {(m, p): anon._do(p, b"{}" if m == "POST" else None, _prog()) for m, p in ADDR}
        res.check("выключено: адреса отвечают как несуществующий", {k for k, r in got.items() if (r.status, r.body) != (404, nowhere.body)}, set())
        res.ok("выключено: в базу ничего не пишется", _dump(s) == before)
        _post(anon, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        got = _post(anon, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, _prog())[1]
        res.check("выключено: программе — броней нет, телефонов нет, заявки как были",
                  (got["rez"], got["phones"], got["cereri"]), ({"on": False, "roles": [], "max": 0}, [], {"visible": True, "on": True}))
    res.ok("выключено: скрипт кабинета прежний", views._late_js() is views._PWA_LATE_JS)
    with switched(cereri=False) as env, Server(env=env) as s:
        _open(s)
        anon = Client(s.url)
        _post(anon, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        got = _post(anon, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, _prog())[1]
        res.check("брони открыты, заявки закрыты: раздела заявок программа не видит", (got["cereri"], got["rez"]["on"]), ({"visible": False, "on": False}, True))


_KEEP_RUN = r"""
const src = require("fs").readFileSync("late.js", "utf8"), out = {};
(async () => {
  for (const [name, answer] of [["нужна", {keep: true}], ["не нужна", {keep: false}], ["адреса нет", null]]) {
    let off = 0, sent = 0;
    const doc = {documentElement: {classList: {contains: () => false, add() {}, remove() {}}}, getElementById: () => null, querySelectorAll: () => []};
    const nav = {serviceWorker: {getRegistration: () => Promise.resolve({pushManager: {getSubscription: () => Promise.resolve({unsubscribe: () => { off++; }})}})}};
    const win = {PushManager: 1};
    const cut = src.slice(src.lastIndexOf("(function(){var h=document.documentElement,c="));
    new Function("document", "navigator", "window", "fetch", "setTimeout", "atob", cut)(
      doc, nav, win, () => answer ? Promise.resolve({json: () => Promise.resolve(answer)}) : Promise.reject(new Error()), () => 0, () => "");
    await new Promise((r) => { win.dpPushOff(() => { sent++; r(); }); });
    out[name] = [off, sent];
  }
  console.log(JSON.stringify(out));
})();
"""


def suite_cabinet(res: Result) -> None:
    """Кабинет: строка телефона брони без почты, «Deconectează», куки двух видов не подменяют друг друга."""
    with switched() as env, Server(env=env, log_level="info") as s:
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        _sql(s, "UPDATE subscriptions SET tier='premium'")
        _sql(s, "UPDATE clinics SET renew_token='tok-c1'")
        anon, tel = Client(s.url), Client(s.url)
        _post(anon, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        none = c.get("/cont").body
        res.check("телефонов брони нет: сказано, где подключить; слова кабинета прежние",
                  [views.PWA_T[k] in none for k in ("rez_empty", "phones_empty", "phones_foot")], [True] * 3)
        pid = link_http(anon, tel)
        page = c.get("/cont").body
        ask = f"data-ask='{views.PWA_T['rez_dlg']}'"
        res.check("телефон брони есть: свой вопрос у строки, «ни одного» нет", (page.count(ask), views.PWA_T["rez_empty"] in page), (1, False))
        row = re.search(r"<li>(?:(?!</li>).)*pentru rezervări.*?</li>", page, re.S)
        res.ok("строка с меткой, без почты и без «acest telefon»", row is not None and "class='em'" not in row.group(0)
               and "Android · Chrome" in row.group(0) and views.PWA_T["phones_here"] not in row.group(0).replace(ask, ""), page[-2500:])
        jar = lambda cl: {k.name for k in cl.jar}      # noqa: E731
        res.check("куки: у телефона только своя, у кабинета только своя", (jar(tel), jar(c)), ({auth.PHONE_COOKIE}, {auth.ACCOUNT_COOKIE}))
        value = next(k.value for k in tel.jar)
        res.check("кука телефона кабинет не открывает — ни своим именем, ни чужим",
                  [Client(s.url).get("/cont", {"Cookie": f"{n}={value}"}).location for n in (auth.PHONE_COOKIE, auth.ACCOUNT_COOKIE)], ["/cont/login"] * 2)
        acc = next(k.value for k in c.jar)
        res.check("кука кабинета не бронирует — ни своим именем, ни чужим",
                  [json.loads(Client(s.url).get("/app/api/rez", {"Cookie": f"{n}={acc}"}).body)["code"] for n in (auth.ACCOUNT_COOKIE, auth.PHONE_COOKIE)],
                  ["phone_lipsa"] * 2)
        second = Client(s.url)
        link_http(anon, second)
        both = lambda v: {"Cookie": f"{auth.PHONE_COOKIE}={v}; {auth.ACCOUNT_COOKIE}={acc}"}      # noqa: E731
        ask = lambda path, v: _post(Client(s.url), f"/app/api/phone/{path}", {}, both(v))[1]["keep"]      # noqa: E731
        lone = ask("push/off", value)
        _sql(s, "INSERT INTO push_subs(id, account_id, session_id, endpoint, p256dh, auth, events, created_at, seen_at) SELECT 'p1', account_id, id, "
                "'https://fcm.googleapis.com/fcm/send/x', 'p', 'a', '', created_at, created_at FROM cont_sessions")
        res.check("бронь без уведомлений подписку, нужную кабинету, снимать не велит", (lone, ask("push/off", value), ask("off", next(k.value for k in second.jar))),
                  (False, True, True))
        odd = anon._do("/v1/app/phone/off", b'{"id":"\\ud800"}', _prog())
        res.check("номер телефона с оборванным знаком — отказ, а не сбой", odd.status, 400)
        res.check("чужой телефон кабинет не отключит", c.post("/cont/telefon/t_0000000000000000/deconecteaza").status, 404)
        r = c.post(f"/cont/telefon/{pid}/deconecteaza")
        res.check("«Deconectează»: телефон отключён, кабинет открыт", (r.status, r.location, json.loads(tel.get(f"/app/api/rez?tel={pid}").body)["code"], c.get("/cont").status),
                  (303, "/cont?msg=phone_off#telefon", "phone_off", 200))
        told = _post(anon, "/v1/app/take", {"kid": K1["kid"], "kinds": KINDS}, _prog())[1]["phones"]
        res.check("программа узнаёт об этом забором", [p for p in told if p["id"] == pid],
                  [{"id": pid, "state": "off", "want": False, "why": "cont"}])
        res.ok("скрипт страницы спрашивает, нужна ли подписка брони", "/app/api/phone/keep" in c.get("/cont").body)
        assert cid
    with on():
        late = views._late_js()
    res.ok("вопрос строки телефона брони доходит до окна", "if(x.hasAttribute('data-ask'))d.querySelector('.q').textContent=" in late)
    out = _node(res, _KEEP_RUN, {"late.js": late})
    res.check("«Oprește» и «Ieșire»: нужную брони подписку не снимают, остальные — как раньше", out,
              {"нужна": [0, 1], "не нужна": [1, 1], "адреса нет": [1, 1]})


def link_http(prog: Client, tel: Client, role: str = "director", h: dict | None = None, om: str = "") -> str:
    """Подключение по сети двумя двойниками → номер телефона; кука остаётся в банке `tel`."""
    h, ua = h or _prog(), {"User-Agent": ANDROID}
    n = _post(prog, "/v1/app/link/new", {"kid": K1["kid"], "role": role, "om": om or om_nou()}, h)[1]
    t = _post(tel, "/app/api/link/start", {"code": n["code"], "touch": 5}, ua)[1]
    me = {"lid": t["lid"], "key": t["key"]}
    nt = b64(secrets.token_bytes(16))
    _post(tel, "/app/api/link/key", {**me, "pk": PKT, "com": promise(t["lid"], t["pk"], PKT, nt)}, ua)
    assert json.loads(prog.get(f"/v1/app/link/{n['lid']}", h).body)["step"] == "sent"
    _post(prog, "/v1/app/link/step", {"lid": n["lid"], "nc": b64(secrets.token_bytes(16))}, h)
    _post(tel, "/app/api/link/open", {**me, "nt": nt}, ua)
    _post(tel, "/app/api/link/yes", {**me, "yes": True}, ua)
    end = _post(prog, "/v1/app/link/end", {"lid": n["lid"], "yes": True}, h)[1]
    r = tel.get(f"/app/api/link/{t['lid']}", {"X-Link-Key": t["key"]})
    assert json.loads(r.body)["phone"] == end["phone"], r.body
    got = _post(tel, "/app/api/half/set", {"tel": end["phone"], "ce": "pin", "dovada": pin(1)})
    assert got[0] == 200, got
    return end["phone"]


def suite_mask(res: Result) -> None:
    """Настоящий журнал доступа: подключение не оставляет в нём ни номера, ни кода, ни секрета попытки; прежние метки целы."""
    with switched() as env, Server(env=env, log_level="info") as s:
        _open(s)
        _sql(s, "UPDATE subscriptions SET tier='premium'")
        prog, tel = Client(s.url), Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        n = _post(prog, "/v1/app/link/new", {"kid": K1["kid"], "role": "director", "om": om_nou()}, _prog())[1]
        t = _post(tel, "/app/api/link/start", {"code": n["code"], "touch": 5}, {"User-Agent": ANDROID})[1]
        seen = [prog.get(f"/v1/app/link/{n['lid']}", _prog()).status, tel.get(f"/app/api/link/{t['lid']}", {"X-Link-Key": t["key"]}).status]
        old = {"/r/": "KODKOD", "/app/api/cerere/": "z" * 22, "/v1/smsmd/dlr/": "taina-sms"}
        for path, secret in old.items():
            tel.get(path + secret)
        rows = [x for x in s.log().splitlines() if "HTTP/1.1" in x]
    lines = {p: [x for x in rows if f" {p}<" in x or f'"GET {p}<' in x] for p in ("/v1/app/link/", "/app/api/link/", *old)}
    res.check("якорь: оба вопроса о попытке отвечены, строка каждого адреса в журнале есть", (seen, [bool(x) for x in lines.values()]), ([200, 200], [True] * 5))
    res.check("номера попытки в журнале нет", [x for x in rows if n["lid"] in x or t["lid"] in x], [])
    res.check("кода и секрета попытки в журнале нет", [x for x in rows if n["code"] in x or t["key"] in x], [])
    res.check("прежние секреты закрыты, как были", [p for p, secret in old.items() if any(secret in x for x in rows)], [])
    head = (CLOUD / "deploy" / "Caddyfile").read_text(encoding="utf-8").split("\ncloud.dentpilot.md {\n", 1)[0]
    rule = re.search(r'^\t\t\trequest>uri regexp "(.+)" "(.+)"$', head, re.M)
    put = re.sub(r"\$\{(\d)\}", r"\\g<\1>", rule[2])
    masks = {"uvicorn": logmask.mask, "Caddy": lambda path: re.sub(rule[1], put, path)}
    lid, tails = SHAPE["lid"], ("", "/", "/x", "?l=ru", "/x?a=1&b=2")
    paths = [(p, tail) for p in ("/app/api/link/", "/v1/app/link/") for tail in tails]
    near = ["/app/api/link", "/v1/app/link", "/app/api/rez", "/app/api/rez/look", "/app/api/phone/off", "/v1/app/phone/off",
            "/v1/app/take", "/v1/link/inbox?after=3", "/app/leaga", "/app/rezervare?z=1"]
    for name, mask in masks.items():
        res.check(f"{name}: номер подключения скрыт и с хвостом, и с параметрами", [mask(p + lid + tail) for p, tail in paths],
                  [p + "<cod>" + tail for p, tail in paths])
        res.check(f"{name}: соседние адреса видны целиком", [mask(p) for p in near], near)
    res.ok("Caddy: секрета подключения из заголовка в журнале нет", "\n\t\t\trequest>headers>X-Link-Key delete\n" in head)


SUITES = [
    ("Телефоны брони: провод", suite_wire),
    ("Телефоны брони: сервер со схемы 31", suite_step),
    ("Телефоны брони: шаг 32 и удаление", suite_schema),
    ("Телефоны брони: подключение", suite_link),
    ("Телефоны брони: iPhone", suite_ios),
    ("Телефоны брони: тариф", suite_tariff),
    ("Телефоны брони: вход", suite_login),
    ("Телефоны брони: снимок часов", suite_snap),
    ("Телефоны брони: сроки", suite_purge),
    ("Телефоны брони: журнал", suite_mask),
    ("Телефоны брони: кабинет", suite_cabinet),
    ("Телефоны брони: выключено", suite_off),
]
