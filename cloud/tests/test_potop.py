"""Поток чужих запросов: отказ до замка записи, пределы частоты, память списков; живой клинике и её программам предел не мешает."""
import asyncio
import io
import json
import select
import socket
import sqlite3
import sys
import threading
import time
import urllib.error
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

from harness import CLOUD, ROOT, Client, Result, Server, load_by_path

sys.path.insert(0, str(CLOUD))
from app import copii, db, depozit, main, phones, poarta, push, routes_copie, routes_tel_pages, routes_telefon, tel_page  # noqa: E402
from test_catalog import NOW, _clinic, _mem  # noqa: E402
from test_cereri import K1, KINDS, _id, _open, _post, _prog  # noqa: E402
from test_copii import base  # noqa: E402
from test_lock import Neighbour, _sql, held, waits  # noqa: E402
from test_maib import BANK_ENV, D, FakeMaib, _pay_page, _payment  # noqa: E402
from test_maib import _clinic as _platitor  # noqa: E402
from test_porunci import parcel  # noqa: E402
from test_phones import link, link_http, new, on, optiune_srv, pin, ready, switched  # noqa: E402

LISTE = ("_strain", "_net", "_lid", "_lid_net", "_cod_net", "_all", "_link", "_phone", "_half", "_token", "_stiuti")
IP, FAR = "203.0.113.7", "198.51.100.9"
TAKE = {"kid": K1["kid"], "kinds": KINDS}
NIMENI = "t_" + "0" * 16


class Ceas:
    """Часы пределов: минуты проходят без ожидания."""

    def __init__(self):
        self.now = 1_000_000.0

    def time(self) -> float:
        return self.now


@contextmanager
def ceas():
    was, poarta.time = poarta.time, Ceas()
    _curat()
    try:
        yield poarta.time
    finally:
        poarta.time = was
        _curat()


def _curat() -> None:
    for hits in (*(getattr(poarta, n) for n in LISTE), copii._asks, phones._misses, routes_telefon._links):
        hits.clear()
        hits.swept = 0.0


def suite_liste(res: Result) -> None:
    """Списки в памяти: забытые уходят раз в минуту, имён не больше потолка."""
    lists = [getattr(poarta, n) for n in LISTE] + [phones._misses, copii._asks, copii._puts, routes_telefon._links]
    res.check("каждый список пределов — с уборкой", [type(x).__name__ for x in lists if not isinstance(x, poarta.Lista)], [])
    with ceas() as c:
        hits = poarta.Lista()
        got = [poarta.wait(hits, "a", 2, 60) for _ in range(3)]
        res.check("третий из двух ждёт минуту, спросить — не посчитать", (got[:2], 60 <= got[2] <= 61, poarta.left(hits, "b", 1, 60), "b" in hits), ([0, 0], True, 0, False))
        c.now += 61
        res.check("минута прошла — снова можно", poarta.wait(hits, "a", 2, 60), 0)
        c.now += 59
        poarta.note(hits, "c", 60)
        c.now += 2
        poarta.note(hits, "d", 60)
        res.check("вымели две секунды назад — список ещё раз не перебирают", "a" in hits, True)
        c.now += 59
        poarta.note(hits, "e", 60)
        res.check("через минуту забытые ушли, свежие остались", sorted(hits), ["d", "e"])
        for n in range(poarta.KEYS_MAX + 5000):
            poarta.note(hits, f"x{n}", 60)
        res.ok("имён не больше потолка, последнее на месте", len(hits) <= poarta.KEYS_MAX and f"x{poarta.KEYS_MAX + 4999}" in hits, str(len(hits)))


def _bate(con, secret: str, tel: str, ip: str, n: int) -> list:
    """`n` входов подряд дверью половины: причина отказа или `ok`."""
    out = []
    for _ in range(n):
        no = phones.prag(con, secret, tel, ip, NOW) or phones.strain(con, secret, tel, NOW)
        out.append(no[1]["code"] if no else "ok")
    return out


def _cod(no) -> str:
    return no[1]["code"] if no else "ok"


def _json(text: str):
    """Ответ сервера; не JSON — сам текст: проверка краснеет, а не падает."""
    try:
        return json.loads(text)
    except ValueError:
        return text


def suite_adresa(res: Result) -> None:
    """Предел чужого — по адресу; живой телефон за тем же адресом его не замечает; отключённый не путается с ожиданием."""
    with _mem() as con, on(), ceas() as c:
        ready(con)
        a, mine = link(con)
        b, dead = link(con)
        phones.phone_off(con, con.execute("SELECT * FROM clinics WHERE id='c1'").fetchone(), {"id": b}, NOW)
        res.check("якорь: живой телефон узнан", _bate(con, mine, a, IP, 1), ["ok"])
        got = _bate(con, dead, b, IP, poarta.STRAIN + 1)
        res.check("отключённый слышит «отключён», сверх предела — «подождите», и никогда наоборот", (set(got[:-1]), got[-1]), ({"phone_off"}, "slow_down"))
        res.check("сколько ждать — сказано", 0 < phones.oprit(IP, dead, b)[1].get("peste", 0) <= 61, True)
        res.check("живой за тем же адресом работает", _bate(con, mine, a, IP, 3), ["ok"] * 3)
        c.now += 3 * 86400
        for _ in range(poarta.STRAIN):
            poarta.gresit(IP)
        res.check("после выходных живой узнан и за занятым адресом", _bate(con, mine, a, IP, 1), ["ok"])
        res.check("с другого адреса отключённый узнаёт правду", _bate(con, dead, b, FAR, 1), ["phone_off"])
        poarta._stiuti.clear()
        res.check("сервер перезапустили, адрес занят чужим: живому — «подождите», не «отключён»", _bate(con, mine, a, IP, 1), ["slow_down"])
        c.now += 61
        res.check("минута прошла — живой узнан снова, отключённый слышит правду", (_bate(con, mine, a, IP, 1), _bate(con, dead, b, IP, 1)), (["ok"], ["phone_off"]))
        poarta._strain.clear()
        got = _bate(con, mine, NIMENI, IP, poarta.STRAIN + 1)
        res.check("живая кука с чужими номерами — тот же предел чужого", (set(got[:-1]), got[-1]), ({"phone_lipsa"}, "slow_down"))
        got = _bate(con, "", a, "2001:db8:1:1::5", poarta.STRAIN) + _bate(con, "", a, "2001:db8:1:1:ffff::6", 1) + _bate(con, "", a, "2001:db8:1:2::5", 1)
        res.check("IPv6: сеть /64 — один адрес, соседняя ещё может", got[-2:], ["slow_down", "phone_lipsa"])
        got = [_bate(con, "", a, f"2001:db8:9:{n % 50:x}::1", 1)[0] for n in range(poarta.STRAIN_NET + 1)]
        res.check("IPv6: соседние сети вместе — свой предел", (set(got[:-1]), got[-1], _bate(con, "", a, "2001:db8:a:1::1", 1)), ({"phone_lipsa"}, "slow_down", ["phone_lipsa"]))
        c.now += 61
        got = _bate(con, mine, a, IP, poarta.PHONE + 1)
        res.check("один телефон, все двери", (set(got[:-1]), got[-1]), ({"ok"}, "slow_down"))
        c.now += 61
        got = [phones.prag(con, mine, a, IP, NOW, half=True) for _ in range(poarta.HALF + 1)]
        res.check("двери PIN — свой предел, прочие двери открыты", (got[:-1], _cod(got[-1]), _bate(con, mine, a, IP, 1)), ([None] * poarta.HALF, "slow_down", ["ok"]))
        res.check("чужому и занятому телефону не досталось слова «стереть»", {phones.oprit(IP, "", a) and phones.oprit(IP, "", a)[1]["code"]} & {"phone_off", "opt_off"}, set())


def suite_dimineata(res: Result) -> None:
    """Утро клиники: 30 телефонов за одним адресом, подключения рядом, филиалы — ни одного «подождите»."""
    with _mem() as con, on(), ceas() as c:
        ready(con)
        row = con.execute("SELECT * FROM clinics WHERE id='c1'").fetchone()
        tels = []
        for _ in range(30):                    # мест по тарифу меньше, а пределам важны только куки
            tels.append(_telefon(con, len(tels)))
        phones.phone_off(con, row, {"id": tels[0][0]}, NOW)
        got, off = set(), 0
        for step in range(30):                 # десять минут, спрашивают все разом; дверей у прохода четыре, на экране дня — ещё одна
            for n, (pid, secret) in enumerate(tels):
                if n == 0 and off:
                    continue                    # услышал «отключён» — больше не спрашивает
                codes = _bate(con, secret, pid, IP, 5)
                if n == 0:
                    off = codes.count("phone_off")
                else:
                    got |= set(codes)
            c.now += 20
        res.check("тридцать телефонов за одним адресом десять минут: ни одного отказа, отключённый узнал сразу", (got, off), ({"ok"}, 5))
        poarta._stiuti.clear()
        res.check("сервер перезапустили: все разом узнаны снова", {x for pid, s in tels[1:] for x in _bate(con, s, pid, IP, 5)}, {"ok"})
        c.now += 61
        got = set()
        for n in range(400):                   # три директора подключают рядом, опрос раз в полторы секунды
            for lid in ("l1", "l2", "l3"):
                got.add(routes_telefon._incearca(IP, lid) and "slow_down")
                routes_telefon._a_lui(lid, IP, None)
            c.now += 1.5
        res.check("три подключения за одним адресом по десять минут", got, {None})
        c.now += 61
        got = [bool(routes_telefon._incearca(IP, "l1")) for _ in range(poarta.LINK_ONE + 1)]
        res.check("у начатой попытки свой предел, соседней он не касается", (sum(got), got[-1], routes_telefon._incearca(IP, "l2")), (1, True, None))
        c.now += 61
        for _ in range(poarta.LINK_ALL):
            poarta.legatura_straina(FAR)
        res.check("общий предел занят чужим: незнакомой попытке подождать, начатой, новому коду и живым телефонам — нет",
                  (_cod(routes_telefon._incearca(IP, "x")), routes_telefon._incearca(IP, "l1"), poarta.cod(IP, "nou"), _bate(con, tels[1][1], tels[1][0], IP, 1)), ("slow_down", None, 0, ["ok"]))
        c.now += 61
        for _ in range(poarta.LID):
            poarta.legatura_straina(IP)
        c.now += 61
        res.check("чужие попытки с адреса: этому подождать, соседнему нет", (_cod(routes_telefon._incearca(IP, "x")), routes_telefon._incearca(FAR, "x")), ("slow_down", None))


def suite_cota(res: Result) -> None:
    """Доли подключений: выдуманное не трогает общий предел, сеть не выбирает больше своего."""
    with ceas() as c:
        for n in range(poarta.LID_NET):
            poarta.legatura_straina(f"2001:db8:1:{n % 100:x}::1")
        res.check("набрать код они не мешают никому, и своей сети тоже", [poarta.cod(ip, "x") for ip in ("2001:db8:1:1::1", IP, FAR)], [0, 0, 0])
        c.now += 61
        straina = lambda ip: routes_telefon._incearca(ip, "x")      # noqa: E731
        res.check("выдуманные попытки: своя сеть IPv6 ждёт, соседняя и IPv4 — нет",
                  (_cod(straina("2001:db8:1:ffff::1")), straina("2001:db8:2:1::1"), straina(IP)), ("slow_down", None, None))
        for n in range(poarta.LINK_NET):
            poarta.cod(f"2001:db8:3:{n:x}::1", "x")
        res.check("коды из одной сети /48: сеть ждёт минуту, соседняя и IPv4 — нет",
                  (0 < poarta.cod("2001:db8:3:ffff::1", "x") <= 61, poarta.cod("2001:db8:4:1::1", "x"), poarta.cod(IP, "x")), (True, 0, 0))
        c.now += 61
        res.check("минута прошла — сеть снова может", poarta.cod("2001:db8:3:ffff::1", "x"), 0)
        c.now += 61
        poarta.tine("dat", 600)
        for _ in range(poarta.LINK_ALL):
            poarta.cod(IP, "x")
        res.check("незнакомые коды заняли общий предел: незнакомому подождать, выданному — нет", (0 < poarta.cod(FAR, "x") <= 61, poarta.cod(FAR, "dat")), (True, 0))
        got = [poarta.cod(f"2001:db8:5:{n:x}::1", "x") > 0 for n in range(poarta.LINK_NET)]
        res.check("отказ по общему пределу своей сети посчитан: дальше ей не ответят и о выданном", (all(got), poarta.cod("2001:db8:5:ffff::1", "dat") > 0, poarta.cod("2001:db8:6::1", "dat")), (True, True, 0))
        c.now += 599
        got = poarta.stiut("dat")
        c.now += 2
        res.check("имя кода помнится десять минут, дальше он незнаком", (got, poarta.stiut("dat")), (True, False))


def suite_nou(res: Result) -> None:
    """Новый телефон, пока чужой шумит: код принят, и первый PIN проходит за занятым адресом."""
    with switched(more="import app.poarta as p\np.LINK_ALL = 5\np.STRAIN = 5\n") as env, Server(env=env) as s:
        _open(s)
        optiune_srv(s)
        prog = Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        ask = lambda path, body, ip: _json(_bat(Client(s.url), "/app/api/" + path, body, ip).body).get("code")      # noqa: E731
        got = {ask("link/key", {"lid": f"x{n}", "key": "y"}, FAR) for n in range(20)}, {ask("link/start", {"code": "AAAAAAAA"}, f"198.51.100.{n + 20}") for n in range(20)}
        res.check("якорь: выдуманным попыткам и неверным кодам общий предел занят", got, ({"gone", "slow_down"}, {"bad_code", "slow_down"}))
        res.check("сколько бы выдумок ни было, новый телефон подключается", _leaga(prog, Client(s.url)), "ok")
        got = [ask("half/open", {"tel": NIMENI, "ce": "pin", "dovada": pin(1)}, "127.0.0.1") for _ in range(6)]
        res.check("якорь: адрес занят чужим", got[-1], "slow_down")
        res.check("только что подключённый заводит PIN за занятым адресом", _leaga(prog, Client(s.url)), "ok")


def suite_termen(res: Result) -> None:
    """Выданный код сервер помнит столько, сколько живёт сам код."""
    with _mem() as con, on(), ceas() as c:
        ready(con)
        who = poarta.nume("cod", new(con)["code"])
        c.now += phones.LINK_FOR.total_seconds() - 1
        got = poarta.stiut(who)
        c.now += 2
        res.check("имя выданного кода уходит вместе с кодом", (got, poarta.stiut(who)), (True, False))


def suite_cod(res: Result) -> None:
    """Набравший код посчитан раньше, чем ему ответили: и с задержанным телом, и с отказом по общему пределу."""
    with switched(more="import app.poarta as p, app.routes_telefon as r\np.LINK_ALL = 2\nr.LINK_PER_HOUR = 5\n") as env, Server(env=env) as s:
        _open(s)
        optiune_srv(s)
        prog = Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        raw = json.dumps({"code": "AAAAAAAA", "touch": 5}).encode()
        head = f"POST /app/api/link/start HTTP/1.1\r\nHost: 127.0.0.1:{s.port}\r\nX-Forwarded-For: {FAR}\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}\r\nConnection: close\r\n\r\n"
        cons = [socket.create_connection(("127.0.0.1", s.port), timeout=30) for _ in range(12)]
        for con in cons:
            con.sendall(head.encode())
        time.sleep(1)
        # отказанным ответ пришёл раньше тела
        got, gata = [], select.select(cons, [], [], 0)[0]
        for con in cons:
            if con not in gata:
                con.sendall(raw)
        for con in cons:
            with con, con.makefile("rb") as f:
                got.append(_json(f.read().partition(b"\r\n\r\n")[2].decode()))
        # отказ по адресу срока не называет, общий предел — называет
        trecut = sum(x.get("code") == "bad_code" or "peste" in x for x in got)
        res.check("двенадцать тел отпущены разом: предел адреса прошли пять", (len(got), trecut, sum(x.get("code") == "bad_code" for x in got)), (12, 5, 2))
        ask = lambda: _json(_bat(Client(s.url), "/app/api/link/start", {"code": "BBBBBBBB"}, IP).body)      # noqa: E731
        res.check("общий предел занят: выдуманный код отказан и посчитан, шестой останавливает адрес",
                  [(x.get("code"), "peste" in x) for x in (ask() for _ in range(6))], [("slow_down", True)] * 5 + [("slow_down", False)])
        res.check("выданный код проходит", _leaga(prog, Client(s.url)), "ok")


def _leaga(prog: Client, tel: Client) -> str:
    """Подключение целиком, до первого PIN: `ok` или на чём остановилось."""
    try:
        return "ok" if link_http(prog, tel) else ""
    except (AssertionError, KeyError) as e:
        return repr(e)


def _telefon(con, n: int) -> tuple[str, str]:
    pid, secret = f"t_{n:016x}", f"secret{n}"
    con.execute("INSERT INTO phones(id, clinic_id, secret_hash, role, label, kid, pk, created_at, seen_at, om) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (pid, "c1", phones._hash(secret), "medic", "Android", K1["kid"], "", phones.ts(NOW), phones.ts(NOW), f"o_{n:012d}"))
    return pid, secret


def _xff(ip: str, **h) -> dict:
    return {"X-Forwarded-For": ip, "Content-Type": "application/json", **h}


def _bat(c: Client, path: str, body: dict, ip: str = IP, **h):
    return c._do(path, json.dumps(body).encode(), _xff(ip, **h))


def suite_zamok(res: Result) -> None:
    """Чужой запрос отвечает, пока замок записи держит сосед; свой, которому есть что писать, — ждёт."""
    more = "import app.porunci\napp.porunci.QUOTA = {'p': (60, 1), 'v': (12, 1)}\n"
    with switched(more=more) as env, Server(env=env) as s:
        _open(s)
        optiune_srv(s)
        prog, tel, gone = Client(s.url), Client(s.url), Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        pid, off = link_http(prog, tel), link_http(prog, gone)
        _post(prog, "/v1/app/phone/off", {"id": off}, _prog())
        anon, push_on = Client(s.url), {"endpoint": "https://fcm.googleapis.com/x", "keys": {"p256dh": "x", "auth": "y"}}
        js = {"Content-Type": "application/json"}
        strain = [(f"/app/api/{p}", b, who, want) for who, want, b0 in ((anon, "phone_lipsa", NIMENI), (tel, "phone_lipsa", NIMENI), (gone, "phone_off", off))
                  for p, b in (("half/open", {"tel": b0, "ce": "pin", "dovada": pin(1)}), ("half/set", {"tel": b0, "ce": "pin", "dovada": pin(1)}), ("half/drop", {"tel": b0, "ce": "amprenta"}),
                               ("porunci", {"tel": b0}), ("porunci/seen", {"tel": b0, "id": _id(1)}), ("porunci/stare", {"tel": b0, "am": []}), ("phone/off", {"phone": b0}))]
        strain += [("/app/api/link/start", {"code": "AAAAAAAA"}, anon, "bad_code"), ("/app/api/phone/push", push_on, anon, "phone_lipsa"),
                   *((f"/app/api/link/{p}", {"lid": "x", "key": "y"}, anon, "gone") for p in ("key", "open", "yes"))]
        bad = []
        for path, body, who, want in strain:
            r, early, _ = held(s, lambda path=path, body=body, who=who: who._do(path, json.dumps(body).encode(), js))
            if not early or json.loads(r.body).get("code") != want:
                bad.append((path, want, early, getattr(r, "body", r)))
        res.check("телефону-чужому отказ сразу: замка записи он не ждёт", bad, [])
        bad = []
        for path in ("/v1/app/take", "/v1/app/copy/put", "/v1/app/copy/list", "/v1/app/copy/stare", "/v1/sms/send", "/v1/link/new", "/v1/pay-link", "/v1/cont-link", "/v1/email/code", "/v1/email/confirm", "/v1/terms/accept"):
            r, early, _ = held(s, lambda path=path: prog._do(path, b'{"code":"1"}', {**js, **_prog(token="nu")}))
            if not early or r.status != 401 or json.loads(r.body).get("code") != "token_unknown":
                bad.append((path, early, getattr(r, "status", r)))
        r, early, _ = held(s, lambda: prog.get("/v1/license", headers=_prog(token="nu")))
        res.check("программе с чужим токеном — прежние 401 сразу", (bad, early, r.status), ([], True, 401))
        go = lambda path, body: tel._do(path, json.dumps(body).encode(), js)      # noqa: E731
        waits(res, s, "/app/api/half/open", lambda: go("/app/api/half/open", {"tel": pid, "ce": "pin", "dovada": pin(1)}), 200)
        _sql(s, "UPDATE phones SET pin_at=created_at")
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "prima", "n": 0, "total": 0}, _prog())
        one, two = ({"tel": pid, **parcel(n)} for n in (1, 2))
        res.check("поручение принято", json.loads(go("/app/api/porunci", one).body).get("st"), "trimis")
        r, early, _ = held(s, lambda: go("/app/api/porunci", two))
        res.check("очередь поручений полна — «подождите» сразу, без замка", (json.loads(r.body)["code"], early), ("slow_down", True))
        res.check("повтор принятого и сверх квоты отвечает прежнее", json.loads(go("/app/api/porunci", one).body).get("st"), "trimis")
        _sql(s, "UPDATE copii SET stare='oprita'")
        res.check("копию выключили: и сверх квоты — «отключено», а не «подождите»", json.loads(go("/app/api/porunci", two).body)["code"], "opt_off")
        r = _in_timp(s, lambda: go("/app/api/half/open", {"tel": pid, "ce": "pin", "dovada": pin(1)}), "UPDATE phones SET off_at=created_at WHERE id=?", pid)
        res.check("телефон отключили, пока он ждал замка, — «отключён»", (r.status, json.loads(r.body)["code"]), (401, "phone_off"))
        r = _in_timp(s, lambda: prog._do("/v1/app/take", json.dumps(TAKE).encode(), {**js, **_prog()}), "UPDATE clinics SET renew_token='' WHERE id='c1'")
        res.check("токен сняли, пока программа ждала замка, — прежние 401", (r.status, json.loads(r.body)["code"]), (401, "token_unknown"))
        res.ok("в логе сервера нет трейсбека", "Traceback" not in s.log(), s.log()[-1500:])


def _in_timp(s: Server, call, sql: str, *args):
    """Ответ запросу, который ждал замка, пока сосед менял то, что запрос уже прочёл."""
    out, n = [], Neighbour(s)
    try:
        n.take()
        n.con.execute(sql, args)
        t = threading.Thread(target=lambda: out.append(call()), daemon=True)
        t.start()
        t.join(0.7)
        n.release()
        t.join(30)
    finally:
        n.close()
    return out[0]


def suite_ocupat(res: Result) -> None:
    """Замка не дождались: 503 «повторить» каждому на его языке, строка в журнале без трассы, повтор проходит."""
    with switched(more="import app.db\napp.db.WAIT = 0.3\n") as env, Server(env=env) as s:
        _open(s)
        optiune_srv(s)
        prog, tel = Client(s.url), Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        pid = link_http(prog, tel)
        _sql(s, "UPDATE phones SET pin_at=created_at")
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "prima", "n": 0, "total": 0}, _prog())
        js = {"Content-Type": "application/json"}
        send = lambda: tel._do("/app/api/porunci", json.dumps({"tel": pid, **parcel(1)}).encode(), js)      # noqa: E731
        take = lambda: prog._do("/v1/app/take", json.dumps(TAKE).encode(), {**js, **_prog()})      # noqa: E731
        lic = lambda: prog.get("/v1/license?seq=0", headers=_prog())      # noqa: E731
        form = lambda: Client(s.url)._do("/cont/login/email", b"email=lacat%40example.md", {"Accept": "text/html,*/*", "Content-Type": "application/x-www-form-urlencoded"})      # noqa: E731
        got = [held(s, call, hold=5)[0] for call in (send, take, lic)]
        res.check("телефону — «хранилище занято», программе — код без слов для человека", [(r.status, _json(r.body)) for r in got],
                  [(503, {"ok": False, "code": "depozit_off"}), *[(503, {"ok": False, "code": "busy"})] * 2])
        res.check("сказано, когда повторить", {r.headers.get("retry-after") for r in got}, {"30"})
        r = held(s, form, hold=5)[0]
        res.ok("человеку — страница по-румынски", r.status == 503 and main.BUSY[0] in r.body and main.BUSY[1] in r.body and "<!doctype html>" in r.body, f"{r.status} {r.body[:200]}")
        log_ = s.log()
        res.check("в журнале — по строке на отказ, без трассы и текста базы", (log_.count("база занята: 503"), "Traceback" in log_, "locked" in log_), (4, False, False))
        res.check("отменённое поручение не записано, повтор принят один раз", (_sql(s, "SELECT count(*) FROM porunci"), json.loads(send().body).get("st"), _sql(s, "SELECT count(*) FROM porunci")), ([(0,)], "trimis", [(1,)]))
        res.check("программа повторила и получила своё", take().status, 200)
    with base():
        keep, db.WAIT = db.WAIT, 0.1
        other = sqlite3.connect(db.config.DB_PATH, isolation_level=None)
        try:
            other.execute("BEGIN IMMEDIATE")
            said = _greseala(lambda con: None)
            other.execute("ROLLBACK")
            res.check("соединение говорит «занято», а не «откатывать нечего»", (db.ocupata(said), "rollback" in str(said)), (True, False))
            fel = _greseala(lambda con: con.execute("SELECT * FROM nimic"))
            req = SimpleNamespace(url=SimpleNamespace(path="/v1/license"), headers={})
            try:
                asyncio.run(main._ocupat(req, fel))
                res.ok("другая ошибка базы остаётся ошибкой", False, "ответ 503")
            except sqlite3.OperationalError as e:
                res.ok("другая ошибка базы остаётся ошибкой", e is fel, repr(e))
        finally:
            other.close()
            db.WAIT = keep


def _greseala(act) -> BaseException | None:
    try:
        with db.connect(immediate=True) as con:
            act(con)
    except sqlite3.OperationalError as e:
        return e
    return None


def suite_banca(res: Result) -> None:
    """Сигнал банка при занятой базе: 503, повтор банка зачисляет ровно раз."""
    fake = FakeMaib()
    try:
        with switched(more="import app.db\napp.db.WAIT = 0.3\n") as env, Server(env={**BANK_ENV, **fake.env, **env}) as s:
            c = Client(s.url).login()
            cid = _platitor(c)
            v = datetime.now(timezone.utc).date() + 60 * D
            c.post(f"/admin/clinics/{cid}/issue", kind="dates", valid_until=f"{v:%Y-%m-%d}", grace_days="14")
            c.post(f"/admin/clinics/{cid}/payments", months="1", amount="", send="", method="card")
            p = _payment(s, cid)
            fake.set_status(p["provider_id"], "Completed")
            issues = _sql(s, "SELECT count(*) FROM issues WHERE clinic_id=?", cid)[0][0]
            seen = lambda: (_payment(s, cid)["status"], _sql(s, "SELECT count(*) FROM issues WHERE clinic_id=?", cid)[0][0] - issues, _sql(s, "SELECT count(*) FROM receipts WHERE payment_id=?", p["id"])[0][0])      # noqa: E731
            r = held(s, lambda: fake.post(Client(s.url), p["provider_id"]), hold=5)[0]
            res.check("банку — 503, ничего не зачислено", (r.status, seen()), (503, ("pending", 0, 0)))
            got = [json.loads(fake.post(Client(s.url), p["provider_id"]).body)["outcome"] for _ in range(2)]
            res.check("повторы банка: зачислено раз", (got, seen()), (["paid", "already"], ("paid", 1, 1)))
    finally:
        fake.close()


def suite_intors(res: Result) -> None:
    """Клиника заплатила, а база занята: «în curs de confirmare», второй раз банк её не ждёт."""
    fake = FakeMaib()
    try:
        with switched(more="import app.db\napp.db.WAIT = 0.3\n") as env, Server(env={**BANK_ENV, **fake.env, **env}) as s:
            c, om = Client(s.url).login(), Client(s.url)
            cid = _platitor(c)
            v = datetime.now(timezone.utc).date() + 60 * D
            c.post(f"/admin/clinics/{cid}/issue", kind="dates", valid_until=f"{v:%Y-%m-%d}", grace_days="14")
            path = _pay_page(s, c, cid)
            apasa = lambda: om.post(path, tier="plus", months="1", method="card", terms="1")      # noqa: E731
            res.check("якорь: первое нажатие ведёт в банк", (apasa().status, fake.calls["pay"]), (303, 1))
            pay = _payment(s, cid)["provider_id"]
            fake.set_status(pay, "Completed")
            issues = _sql(s, "SELECT count(*) FROM issues WHERE clinic_id=?", cid)[0][0]
            seen = lambda: (_payment(s, cid)["status"], _sql(s, "SELECT count(*) FROM issues WHERE clinic_id=?", cid)[0][0] - issues, _sql(s, "SELECT count(*) FROM payments WHERE clinic_id=?", cid)[0][0], fake.calls["pay"])      # noqa: E731
            html = {"Accept": "text/html,*/*"}
            vede = lambda r: (r.status, "în curs de confirmare" in r.body, "nu a fost finalizată" in r.body or "nu au fost retrași" in r.body)      # noqa: E731
            for where in ("ok", "fail"):
                r = held(s, lambda where=where: om.get(f"/pay/{where}?checkoutId={pay}", html), hold=5)[0]
                res.check(f"вернулся на /pay/{where}, база занята: «în curs de confirmare», заплатить ещё раз не зовут", (vede(r), seen()), ((200, True, False), ("pending", 0, 1, 1)))
            was, lock = fake.checkout, sqlite3.connect(s.dir / "cloud.db", isolation_level=None, check_same_thread=False, timeout=10)

            def checkout(pid: str) -> dict:
                if not lock.in_transaction:
                    lock.execute("BEGIN IMMEDIATE")
                return was(pid)
            fake.checkout = checkout
            try:
                r = om.post(path, html, tier="plus", months="1", method="card", terms="1")
                res.check("нажал «оплатить» ещё раз, и базу заняли, пока банк отвечал: на страницу возврата, не в банк", (r.status, r.location), (303, f"/pay/ok?checkoutId={pay}"))
                res.check("там — «în curs de confirmare»", vede(om.get(f"/pay/ok?checkoutId={pay}", html)), (200, True, False))
            finally:
                fake.checkout = was
                lock.close()
            r = apasa()
            res.check("база свободна, нажал снова: зачтено раз, новой ссылки банк не давал", (r.location, seen()), (f"{path}?msg=card_paid", ("paid", 1, 1, 1)))
            got = json.loads(fake.post(Client(s.url), pay).body)["outcome"]
            res.check("повтор банка ничего не прибавил", (got, seen()), ("already", ("paid", 1, 1, 1)))
            r = om.get(f"/pay/fail?checkoutId={pay}", html)
            res.ok("оплаченной ноте и /pay/fail не говорит «не прошла»", "plătită" in r.body and "nu au fost retrași" not in r.body, r.body[-600:])
            log_ = s.log()
            res.check("в журнале ни трассы, ни текста базы", ("Traceback" in log_, "locked" in log_), (False, False))
    finally:
        fake.close()


def suite_pagina(res: Result) -> None:
    """Страница телефона собирается раз на процесс, новая выкатка даёт новую."""
    built, was, rez = [], tel_page.page, phones.IOS_REZ
    tel_page.page = lambda: built.append(1) or was()
    routes_tel_pages._gata.clear()
    try:
        first = [routes_tel_pages._pagina() for _ in range(3)]
        n = len(built)
        phones.IOS_REZ = not rez
        res.check("три запроса — одна сборка; сменилась настройка — собрана заново",
                  (len(set(first)), n <= 2, routes_tel_pages._pagina() != first[0], len(built) > n), (1, True, True, True))
    finally:
        tel_page.page, phones.IOS_REZ = was, rez
        routes_tel_pages._gata.clear()
    got = []
    for more in ("", "import app.tel_text\napp.tel_text.T['L14'] = 'Altceva'\n"):
        with switched(more=more) as env, Server(env=env) as s:
            c = Client(s.url)
            got.append([c.get(p) for p in (tel_page.HOME, tel_page.HOME, tel_page.LEAGA, tel_page.SW_PATH, tel_page.SW_PATH)])
    old, new = got
    res.check("страница и файл те же на каждый запрос, заголовки прежние",
              (len({r.body for r in old[:3]}), len({r.body for r in old[3:]}), {(r.status, r.headers.get("cache-control"), r.headers.get("content-security-policy")) for r in old[:3]}, old[0].headers.get("content-type"), old[3].headers.get("cache-control")),
              (1, 1, {(200, "no-store", tel_page.HEADERS["Content-Security-Policy"])}, "text/html; charset=utf-8", "no-cache"))
    res.ok("новый процесс с новым словом — новая страница и новый sw-zi.js", "Altceva" in new[0].body and old[0].body != new[0].body and old[3].body != new[3].body)


def suite_pachet(res: Result) -> None:
    """Пачка копии: токен сняли, пока ехало тело, — к хранилищу не идут."""
    with base(), ceas():
        with db.connect(immediate=True) as con:
            _clinic(con)
            con.execute("UPDATE clinics SET renew_token='tok'")
        got = [asyncio.run(routes_copie._write("c1", token, K1["kid"], {"gen": 1}))[1]["code"] for token in ("vechi", "tok")]
        res.check("прежний токен — 401, свой — дальше, к состоянию копии", (got[0], got[1] != "token_unknown"), ("token_unknown", True))


def suite_drum(res: Result) -> None:
    """Пачка копии в пути: копию погасили — к хранилищу не идут; пока хранилище пишет, замок записи свободен."""
    calls, was = [], (depozit.put, routes_copie._now)

    def put(*_args):
        other = sqlite3.connect(db.config.DB_PATH, isolation_level=None, timeout=0)
        try:
            other.execute("BEGIN IMMEDIATE")
            other.execute("ROLLBACK")
            calls.append("liber")
        except sqlite3.OperationalError:
            calls.append("ocupat")
        finally:
            other.close()
        raise depozit.Oprit("proba")

    def scrie() -> str:
        try:
            return asyncio.run(routes_copie._write("c1", "tok", K1["kid"], {"gen": 1, "drop": [], "cards": []}))[1]["code"]
        except depozit.Oprit:
            return "oprit"
    with base(), on(), ceas():
        with db.connect(immediate=True) as con:
            ready(con)
            con.execute("UPDATE clinics SET renew_token='tok'")
            copii.stare(con, con.execute("SELECT * FROM clinics").fetchone(), {"kid": K1["kid"], "stare": "prima", "n": 0, "total": 0}, NOW)
        depozit.put, routes_copie._now = put, lambda: NOW
        try:
            res.check("живая копия: хранилище зовут при свободном замке записи", (scrie(), calls), ("oprit", ["liber"]))
            with db.connect(immediate=True) as con:
                con.execute("UPDATE copii SET stare='oprita'")
            res.check("копию погасили, пока ехала пачка: «отключено», хранилище не тронуто", (scrie(), len(calls)), ("opt_off", 1))
        finally:
            depozit.put, routes_copie._now = was


def suite_razom(res: Result) -> None:
    """Поручения разом: все прошли чтение до замка, и всё решает проверка под ним."""
    more = "import app.porunci\napp.porunci.QUOTA = {'p': (60, 3), 'v': (12, 1)}\n"
    with switched(more=more) as env, Server(env=env) as s:
        _open(s)
        optiune_srv(s)
        prog, tel = Client(s.url), Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        pid = link_http(prog, tel)
        _sql(s, "UPDATE phones SET pin_at=created_at")
        _post(prog, "/v1/app/copy/stare", {"kid": K1["kid"], "stare": "prima", "n": 0, "total": 0}, _prog())
        go = lambda n: tel._do("/app/api/porunci", json.dumps({"tel": pid, **parcel(n)}).encode(), {"Content-Type": "application/json"})      # noqa: E731
        got, waited = _razom(s, go, [1] * 6)
        res.check("шесть одинаковых разом: ждали замка все, ответ один и тот же, поручение одно",
                  (waited, {r.status for r in got}, len({r.body for r in got}), _sql(s, "SELECT count(*) FROM porunci")), (6, {200}, 1, [(1,)]))
        first = got[0].body
        got, waited = _razom(s, go, range(2, 8))
        res.check("шесть разных разом при двух свободных местах: принято два, прочим «подождите»",
                  (waited, sorted((r.status, _json(r.body).get("code")) for r in got if r.status != 200), _sql(s, "SELECT count(*) FROM porunci")), (6, [(429, "slow_down")] * 4, [(3,)]))
        r = go(1)
        res.check("повтор принятого сверх квоты — тот же ответ до знака", (r.status, r.body), (200, first))


def _razom(s: Server, call, args) -> tuple[list, int]:
    """Запросы разом при занятом замке записи → (ответы, сколько из них ждало замка)."""
    out, n = [], Neighbour(s)
    threads = [threading.Thread(target=lambda a=a: out.append(call(a)), daemon=True) for a in args]
    try:
        n.take()
        for t in threads:
            t.start()
        time.sleep(1.5)
        waited = sum(t.is_alive() for t in threads)
        n.release()
        for t in threads:
            t.join(30)
    finally:
        n.close()
    return out, waited


def suite_usi(res: Result) -> None:
    """Каждая дверь телефона: чужой с одного адреса слышит правду, сверх предела — «подождите»; у каждой двери свой адрес."""
    more = "import app.poarta as p\np.STRAIN = p.LID = 3\n"
    with switched(more=more) as env, Server(env=env) as s:
        c, codes = Client(s.url), {}
        t = {"tel": NIMENI}
        doors = [("half/set", t), ("half/open", t), ("half/drop", t), ("porunci", t), ("porunci/seen", t), ("porunci/stare", {**t, "am": []}), ("phone/off", {"phone": NIMENI}),
                 ("copy/get", {**t, "have": [], "want": [_id(1)]}), ("copy/get", {"tel": 5}), ("half/open", []), (f"copy/cur?tel={NIMENI}", None), (f"chei?tel={NIMENI}", None),
                 ("link/key", {"lid": "x", "key": "y"}), ("link/open", {"lid": "x", "key": "y"}), ("link/yes", {"lid": "x", "key": "y"}), ("link/x", None), ("link/key", []), ("porunci/stare", [])]
        for n, (path, body) in enumerate(doors):
            ip = f"198.51.100.{n + 1}"
            got = [c.get("/app/api/" + path, headers=_xff(ip)) if body is None else _bat(c, "/app/api/" + path, body, ip) for _ in range(5)]
            codes[n, path] = [json.loads(r.body).get("code") for r in got]
        res.check("четвёртый и пятый ждут, первые три услышали причину", [k for k, v in codes.items() if v[3:] != ["slow_down"] * 2 or "slow_down" in v[:3]], [])
        got = [_bat(c, "/app/api/phone/push/off", {}, "192.0.2.1").status for _ in range(5)]
        res.check("«снять подписку» без телефона — тот же предел", got, [401] * 3 + [429] * 2)


def suite_provod(res: Result) -> None:
    """Пределы по сети: PIN не тратится, программа с чужим токеном ждёт, свои за тем же адресом работают."""
    more = "import app.poarta as p\np.HALF = 3\np.MINUTE = 3\np.TOKEN = 4\n"
    with switched(more=more) as env, Server(env=env) as s:
        _open(s)
        optiune_srv(s)
        prog, tel = Client(s.url), Client(s.url)
        _post(prog, "/v1/app/key", {"kid": K1["kid"], "pk": K1["pk"], "kinds": KINDS}, _prog())
        pid = link_http(prog, tel)
        time.sleep(3.1)
        ask = lambda n: _bat(tel, "/app/api/half/open", {"tel": pid, "ce": "pin", "dovada": pin(n)})      # noqa: E731
        got = [json.loads(ask(9).body) for _ in range(5)]
        res.check("неверный PIN: три ответа, дальше «подождите»", [(x["code"], x.get("ramase")) for x in got], [("pin_gresit", 9), ("pin_gresit", 8), ("pin_gresit", 7), ("slow_down", None), ("slow_down", None)])
        time.sleep(3.1)
        res.check("отказ по частоте попытку не потратил", json.loads(ask(9).body).get("ramase"), 6)
        take = lambda token, ip=IP: _bat(prog, "/v1/app/take", TAKE, ip, **_prog(token=token))      # noqa: E731
        res.check("якорь: программа клиники узнана", take("tok-c1").status, 200)
        got = [take("nu") for _ in range(6)]
        res.check("чужой токен: прежние 401, сверх предела — 429 без слова `code`", [(r.status, _json(r.body)) for r in got],
                  [(401, {"ok": False, "code": "token_unknown"})] * 4 + [(429, {"ok": False})] * 2)
        res.check("программы клиники за тем же адресом работают, сколько бы их ни было", {take("tok-c1").status for _ in range(20)}, {200})
        res.check("с другого адреса чужому — прежние 401", take("nu", FAR).status, 401)


def suite_program(res: Result) -> None:
    """Филиалы за одним адресом: годные токены предела не знают, негодные слышат прежние 401."""
    with base(), ceas() as c:
        with db.connect(immediate=True) as con:
            for n in range(3):
                _clinic(con, f"c{n}")
                con.execute("UPDATE clinics SET renew_token=? WHERE id=?", (f"tok{n}", f"c{n}"))
        got = set()
        for step in range(40):              # десять минут: семь компьютеров с негодным токеном, четыре вопроса в минуту с каждого
            got |= {(poarta.program(f"vechi{n}", IP) or (0,))[0] for n in range(7)}
            got |= {(poarta.program(f"tok{n % 3}", IP) or (200,))[0] for n in range(12)}
            c.now += 15
        res.check("семь компьютеров с негодным токеном и двенадцать годных за одним адресом", got, {401, 200})
        poarta._stiuti.clear()
        for n in range(poarta.TOKEN + 1):
            last = poarta.program(f"strain{n}", IP)
        res.check("сервер перезапустили, адрес занят чужим: годной программе — «повторю позже», не «лицензия не принята»", (last, poarta.program("tok0", IP)), ((429, {"ok": False}),) * 2)
        res.check("с другого адреса она узнана, и предел прежнего ей больше не мешает", (poarta.program("tok0", FAR), poarta.program("tok0", IP)), (None, None))
        with db.connect(immediate=True) as con:
            con.execute("UPDATE clinics SET renew_token='' WHERE id='c0'")
        res.check("токен сняли: прежний — чужой, и место узнанного потерял", (poarta.program("tok0", FAR), poarta.stiut(poarta.nume("program", "tok0"))), ((401, {"ok": False, "code": "token_unknown"}), False))
        aw = load_by_path("dp_app_wire_potop", ROOT / "bot" / "app" / "core" / "app_wire.py")
        res.check("программа понимает 429 как «повторить», а не как отказ клинике", _aude(aw, 429, {"ok": False}), aw.OFFLINE)
        res.check("якорь: 401 чужому токену — «не принято», занятая база — «повторить»", (_aude(aw, 401, {"ok": False, "code": "token_unknown"}), _aude(aw, 503, {"ok": False, "code": "busy"})), (aw.REFUSED, aw.OFFLINE))


def _aude(aw, status: int, body: dict) -> str:
    """Что программа поймёт из такого ответа."""
    class Raspuns:
        def open(self, req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, status, "", {}, io.BytesIO(json.dumps(body).encode()))
    was, aw._opener = aw._opener, Raspuns()
    try:
        return aw.call("http://127.0.0.1/", "take", "t", {})[0]
    finally:
        aw._opener = was


def suite_push(res: Result) -> None:
    """Чужой ответ службы — в журнал коротко и без управляющих знаков."""
    res.check("код и шестьдесят печатных знаков", push._note(403, b"Bad\x1b[31m\r\nJwt\x00 " + b"z" * 500), "HTTP 403 " + ("Bad[31m Jwt " + "z" * 500)[:60])
    res.check("пустой ответ — только код", push._note(410, b"\x00\n"), "HTTP 410")


SUITES = [
    ("Поток: списки в памяти", suite_liste),
    ("Поток: предел чужого и телефона", suite_adresa),
    ("Поток: утро клиники", suite_dimineata),
    ("Поток: доли подключений", suite_cota),
    ("Поток: новый телефон рядом с чужим", suite_nou),
    ("Поток: срок имени кода", suite_termen),
    ("Поток: набравший код посчитан", suite_cod),
    ("Поток: отказ до замка записи", suite_zamok),
    ("Поток: база занята", suite_ocupat),
    ("Поток: банк и занятая база", suite_banca),
    ("Поток: заплатил, а база занята", suite_intors),
    ("Поток: страница один раз", suite_pagina),
    ("Поток: токен сняли в пути", suite_pachet),
    ("Поток: пачка копии в пути", suite_drum),
    ("Поток: поручения разом", suite_razom),
    ("Поток: каждая дверь телефона", suite_usi),
    ("Поток: пределы по сети", suite_provod),
    ("Поток: программа с негодным токеном", suite_program),
    ("Поток: ответ службы уведомлений", suite_push),
]
