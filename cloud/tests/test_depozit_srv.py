"""Второй сервер: чья подпись и к чему подходит, повтор, опоздавшая пачка, молчание, копии здесь и там; прежний путь копии — через живую службу."""
import http.client
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from harness import CLOUD, Client, Result, Server, _health, free_port, release_port

sys.path.insert(0, str(CLOUD))
from app import config, depozit  # noqa: E402
from app import depozit_net as net  # noqa: E402
import test_copii  # noqa: E402
import test_depozit  # noqa: E402
from test_branches import _sql  # noqa: E402
from test_cereri import K1, _id, _post, _prog  # noqa: E402
from test_copii import MARKS, _cur, _start, body, card  # noqa: E402
from test_depozit import BIG, SECRET, folder, get, known, nor, put, row, service, why  # noqa: E402
from test_phones import switched  # noqa: E402


class Depozit:
    """Служба хранилища своим процессом — так она и стоит на втором сервере."""

    def __init__(self, box: Path, secret: str = SECRET):
        self.box, self.secret, self.port, self.proc = box, secret, free_port(), None
        self.env = {"DP_DEPOZIT_URL": f"http://127.0.0.1:{self.port}", "DP_DEPOZIT_SECRET": secret}

    def start(self) -> "Depozit":
        self.log = (self.box.parent / "depozit.log").open("ab")
        env = {**os.environ, "PYTHONUTF8": "1", "DP_DEPOZIT": str(self.box), "DP_DEPOZIT_SECRET": self.secret, "DP_DEPOZIT_URL": "",
               "DP_CLOUD_DB": str(self.box.parent / "nu-exista.db")}
        self.proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.depozit_srv:app", "--port", str(self.port), "--log-level", "info"],
                                     cwd=str(CLOUD), env=env, stdout=self.log, stderr=subprocess.STDOUT)
        until = time.time() + 40
        while time.time() < until and self.proc.poll() is None:
            if _health(self.port, until):
                return self
            time.sleep(0.1)
        raise RuntimeError("служба хранилища не поднялась:\n" + self.said()[-2000:])

    def said(self) -> str:
        return (self.box.parent / "depozit.log").read_text(encoding="utf-8", errors="replace")

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(20)
        self.log.close()

    def close(self) -> None:
        self.stop()
        release_port(self.port)


class CuDepozit(Server):
    """Облако, у которого карточки лежат на втором сервере; папка его стоит там же, где стояла бы своя."""

    def __init__(self, env: dict | None = None, **kw):
        super().__init__(env=env, **kw)
        self.dep = Depozit(self.dir / "depozit")
        self.extra_env = {**self.extra_env, **self.dep.env, "DP_DEPOZIT": str(self.dir / "aici")}

    def __enter__(self) -> "CuDepozit":
        self.dep.start()
        try:
            return super().__enter__()
        except BaseException:
            self.dep.close()
            raise

    def __exit__(self, *exc) -> None:
        self.dep.close()
        super().__exit__(*exc)


def pe_retea(suite):
    """Набор `test_copii`, где облако ходит за карточками к живой службе."""
    def run(res: Result) -> None:
        was, test_copii.Server = test_copii.Server, CuDepozit
        try:
            suite(res)
        finally:
            test_copii.Server = was
    return test_depozit.prin_srv(run)


def _ask(op: str, loc: str, /, *args, method: str = "POST", secret: str = SECRET, ora: int = 0, unic: str = "", baza: str = "", **over) -> tuple[int, str]:
    """Запрос, подписанный как положено; `over` подменяет часть уже после подписи (`alt` — число)."""
    path, raw = net.PREFIX + op, net.impacheteaza(args)
    when, once, nr = str(ora or time.time_ns() // 1000), unic or os.urandom(16).hex(), baza or net.baza()
    mark = net.semn(secret, method, path, loc, nr, when, once, raw)
    sent = {"path": path, "loc": loc, "nr": nr, "ora": when, "unic": once, "raw": raw, "method": method, "mark": mark, **over}
    sent["unic"] = sent.get("alt", sent["unic"])
    con = http.client.HTTPConnection(config.DEPOZIT_URL.removeprefix("http://"), timeout=20)
    try:
        con.request(sent["method"], sent["path"], sent["raw"], {net.LOC: sent["loc"], net.BAZA: sent["nr"], net.ORA: sent["ora"], net.UNIC: sent["unic"], net.SEMN: sent["mark"]})
        r = con.getresponse()
        return r.status, json.loads(r.read() or b"{}").get("code", "ok")
    finally:
        con.close()


def _head(loc: str, at: int, once: str) -> dict:
    nr = "e" * 32
    return {net.LOC: loc, net.BAZA: nr, net.ORA: str(at), net.UNIC: once, net.SEMN: net.semn(SECRET, "POST", "/p", loc, nr, str(at), once, b"")}


def suite_ceas(res: Result) -> None:
    """Часы второго сервера прыгнули вперёд и вернулись: принятое однажды второй раз не принимается."""
    with service() as srv:
        real, sec = time.time_ns() // 1000, 1_000_000
        paza = srv.Paza(SECRET, real - 600 * sec)
        go = lambda at, once, now: paza.refuz("POST", "/p", _head("l", at, once * 32), b"", now)      # noqa: E731
        res.check("якорь: две записи приняты по порядку", (go(real - 9 * sec, "1", real), paza.intra("l", real - 9 * sec), paza.iesi("l"), go(real - 8 * sec, "2", real), paza.intra("l", real - 8 * sec), paza.iesi("l")),
                  ("", True, None, "", True, None))
        res.check("часы вперёд на 55 секунд: свежий запрос проходит", go(real, "3", real + 55 * sec), "")
        res.check("часы вернулись: прежние два не проходят", [go(real - n * sec, once, real + sec) for n, once in ((9, "1"), (8, "2"))], ["ora"] * 2)
        res.ok("и забытая очередь копии прежнюю запись не пускает", not paza.intra("l", real - 9 * sec))
        res.check("новые запросы при этом идут", (go(real + sec, "4", real + sec), paza.intra("l", real + sec)), ("", True))
        res.check("и после нового запроса прежние не проходят", [go(real - n * sec, once, real + sec) for n, once in ((9, "1"), (8, "2"))], ["ora"] * 2)
        res.check("принятое помнится столько, сколько ещё годится", (go(real + sec, "4", real + 60 * sec), go(real + 2 * sec, "4", real + 60 * sec)), ("repetat", "repetat"))


def suite_forma(res: Result) -> None:
    """Второй сервер отвечает подписанному запросу, но не по форме: сбой, а не 500 и не «стёрто»."""
    loc = f"{depozit.DEPARTE}-{'a' * 32}"
    n1, t1 = _id(1), test_depozit.T1
    say = lambda got: _answers(200, net.impacheteaza({"got": got}))      # noqa: E731
    one = {"id": n1, "t": t1, "g": 1, "s": 0, "fel": "c", "iv": b"i", "ct": b"c", "fp": "f", "rev": 1, "at": "x"}
    cards = lambda **kw: {"cards": [], "gone": [], "cur": 1, "rest": False, **kw}      # noqa: E731
    wrote = lambda **kw: {"done": [n1], "full": [], "alien": [], "epoca": "e", "cur": 1, "puls": 0, "bytes": 9, **kw}      # noqa: E731
    doors = {
        "get": (lambda: why(get, loc, 1, seen=("", 0, 0)), [cards(gone=[n1]), cards(cards=[one]), cards()],
                [5, None, {}, [], "x", cards(gone="x"), cards(gone=[_id(2)]), cards(gone=[[]]), cards(cur="y"), cards(cur=-1), cards(cur=2 ** 70), cards(cur=True), cards(rest=1), cards(cards=[{}]),
                 cards(cards=[5]), cards(cards={}), *(cards(cards=[{**one, k: v}]) for k, v in (("id", _id(2)), ("id", []), ("t", "DDDDDDDD"), ("iv", 5), ("ct", None), ("ct", "x"), ("rev", "1"),
                                                                                                ("g", 1.5), ("s", None), ("fp", "\ud800"), ("at", 5), ("fel", None)))]),
        "put": (lambda: why(put, loc, row(1)), [wrote(), wrote(done=[], full=[n1])],
                [5, None, {}, [], wrote(done=5), wrote(done=[_id(2)]), wrote(full=[{}]), wrote(alien=None), wrote(epoca=None), wrote(epoca="\ud800"), wrote(epoca="e" * 201), wrote(cur="1"), wrote(puls=None), wrote(bytes=2 ** 70)]),
        "rows": (lambda: why(depozit.rows, loc, "b", 2), [[[], ""], [[["c", "f", 1]], ""], [[["c", "f", 1], ["d", "f", 1]], "d"]],
                 [5, None, {}, [], [[]], [5, ""], [[[1, 2]], ""], [[5], ""], [[["c", "f", "1"]], ""], [[["c", 5, 1]], ""], [[], "c"], [[["c", "f", 1]], "d"], [[["a", "f", 1]], "a"], [[["c", "f", 1]], None],
                  [[["c", "f", 1]] * 3, ""]]),
        "erase": (lambda: why(depozit.erase, loc), [None], [5, {}, "ok", True]),
        "files": (lambda: why(depozit.files), [[], [loc]], [5, None, {}, "x", [5], [None], [["a"]]]),
    }
    with folder(), nor():
        for op, (ask, good, bad) in doors.items():
            for name, answers, want in (("по форме — принят", good, "ok"), ("чужая форма — сбой", bad, "Oprit")):
                got = []
                for x in answers:
                    with say(x):
                        got.append(ask())
                res.check(f"{op}: {name}", [(a, g) for a, g in zip(answers, got) if g != want], [])
        with _answers(200, b"[" * 200_000):
            res.check("вложенность без дна — сбой", why(depozit.rows, loc, "", 5), "Oprit")
        with _answers(403, b'{"code":"x\\ny"}'):
            res.check("слово отказа — только слово: в журнал чужая строка не идёт", _cod_of(loc), "")


def _cod_of(loc: str) -> str:
    try:
        net.cere("rows", loc, "", 5)
    except net.Tacere as e:
        return e.code
    return "ok"


def suite_baza(res: Result) -> None:
    """Второй сервер служит одной базе облака: чужая не читает и не стирает, восстановленная из копии — та же."""
    from app import tools
    with switched(more=MARKS) as env, CuDepozit(env=env) as s, tempfile.TemporaryDirectory(prefix="dp_baza_", ignore_cleanup_errors=True) as d:
        prog, t1, _, _, a, _ = _start(s)
        res.check("якорь: карточка принята", _post(prog, "/v1/app/copy/put", body(card(1)), _prog())[0], 200)
        copy = tools.backup(s.dir / "cloud.db", Path(d) / "copii")
        run = lambda base, *cmd: subprocess.run([sys.executable, "-m", *cmd], cwd=str(CLOUD), capture_output=True, text=True, encoding="utf-8", timeout=120,      # noqa: E731
                                                env={**s.env, "DP_CLOUD_DB": str(base), "DP_DEPOZIT": str(Path(d) / "aici")})
        left = lambda: len(list(s.dep.box.glob("2-*.db")))      # noqa: E731
        alt = Path(d) / "stand" / "cloud.db"
        got = run(alt, "app.jobs", "cards")
        res.check("чужая база с настоящим адресом: ежечасная задача чужого не стёрла и сказала о сбое", (left(), "ошибка copii: Oprit" in got.stdout), (1, True))
        ask = lambda: _post(t1, "/app/api/copy/get", {"tel": a, "want": [_id(1)]})      # noqa: E731
        res.check("своя работает по-прежнему", (ask()[0], len(ask()[1]["cards"])), (200, 1))
        said = run(alt, "app.tools", "check").stdout
        res.ok("check на чужой называет причину и команду", "другой базы" in said and "depozit-baza" in said, said[-600:])
        said = run(alt, "app.tools", "depozit-baza")
        res.check("команда без --apply только говорит", (said.returncode, "другой базе" in said.stdout, "копий на нём 1, в этой базе 0" in said.stdout, ask()[0]), (1, True, True, 200))
        old = Path(d) / "restaurat" / "cloud.db"
        old.parent.mkdir()
        old.write_bytes(copy.read_bytes())
        got = run(old, "app.jobs", "cards")
        said = run(old, "app.tools", "depozit-baza")
        res.check("та же база из копии проходит без команды, живое не стёрто", (left(), "ошибка" in got.stdout, said.returncode, "служит этой базе" in said.stdout), (1, False, 0, True))
        s.dep.stop()
        s.dep.start()
        res.check("номер переживает перезапуск службы", (ask()[0], run(alt, "app.tools", "depozit-baza").returncode), (200, 1))
        moved = run(alt, "app.tools", "depozit-baza", "--apply")
        res.check("с --apply хранилище у новой базы, прежней — `depozit_off`", (moved.returncode, ask()), (0, (503, {"ok": False, "code": "depozit_off"})))
        run(alt, "app.jobs", "cards")
        res.check("и уборка новой базы чужие копии стирает", (left(), sorted(p.name for p in s.dep.box.iterdir())), (0, ["baza"]))
        res.ok("номера базы в журнале службы нет", (s.dep.box / "baza").read_text() not in s.dep.said())
    with folder(), service() as srv:
        nr = [c * 32 for c in "ab"]
        res.check("первой пришла одна из двух — вторая ей не становится", (srv._a_noastra(nr[0]), srv._a_noastra(nr[1]), srv._a_noastra(nr[0])), (True, False, True))
        srv._pune_baza(nr[1], False)
        res.check("обе пришли разом: номер остаётся у первой, лишнего файла нет", (srv._baza(), [p.name for p in config.DEPOZIT.iterdir()]), (nr[0], ["baza"]))


def suite_semn(res: Result) -> None:
    """Подпись подходит ровно к тому запросу, под которым стоит, минуту и один раз."""
    with folder(), service() as srv:
        loc, near = depozit.new_loc(), depozit.new_loc()
        mine = known(put(loc, row(1)))
        put(near, row(1))
        asked = ({_id(1): None}, [test_depozit.T1], mine, BIG)
        res.check("якорь: подписанный запрос принят", (_ask("rows", loc, "", 5), _ask("get", loc, *asked)), ((200, "ok"),) * 2)
        now, once = time.time_ns() // 1000, "a" * 32
        res.check("подпись списка не подходит к выдаче карточек", _ask("rows", loc, *asked, path=net.PREFIX + "get"), (403, "semn"))
        res.check("подпись не подходит к другой копии, часу, числу, телу, базе", [_ask("rows", loc, "", 5, **x) for x in
                  ({"loc": near}, {"ora": str(now + 1), "mark": net.semn(SECRET, "POST", net.PREFIX + "rows", loc, net.baza(), str(now), once, b'["",5]'), "unic": once},
                   {"alt": "b" * 32}, {"raw": b'["",6]'}, {"nr": "d" * 32})], [(403, "semn")] * 5)
        said = [net.semn(SECRET, m, "/p", "l", "b", "1", "u", b"") for m in ("POST", "GET")]
        res.ok("способ запроса — часть подписи", said[0] != said[1])
        res.check("чужой секрет, пустая и кривая подпись", [_ask("rows", loc, "", 5, secret="x" * 40), _ask("rows", loc, "", 5, mark=""), _ask("rows", loc, "", 5, unic="Z" * 32),
                  _ask("rows", loc, "", 5, ora=5)], [(403, "semn")] * 4)
        res.check("подпись старше минуты и из будущего — нет, полминуты — да", [_ask("rows", loc, "", 5, ora=time.time_ns() // 1000 + d * 1_000_000) for d in (-61, 63)], [(403, "ora")] * 2)
        srv.paza.born -= 60_000_000
        res.check("полминуты назад — ещё годна", _ask("rows", loc, "", 5, ora=time.time_ns() // 1000 - 30_000_000), (200, "ok"))
        srv.paza.born += 60_000_000
        res.check("тот же запрос второй раз", [_ask("rows", loc, "", 5, unic="c" * 32, ora=now) for _ in range(2)], [(200, "ok"), (409, "repetat")])
        later = srv.Paza(SECRET, time.time_ns() // 1000)
        head = _head(loc, now, once)
        res.check("служба перезапущена и чисел не помнит: подписанное до старта не проходит", later.refuz("POST", "/p", head, b"", now + 1000), "ora")
        res.check("неизвестная дверь и кривые аргументы — отказ, а не сбой", [_ask("aici", loc), _ask("rows", loc, 1, 2, 3, 4), _ask("put", loc, 5, [], ["", 0, 0], 1)],
                  [(400, "cerere")] * 3)
        res.check("тело больше предела", _ask("rows", loc, "x" * net.BODY_MAX), (413, "prea_mare"))
        res.check("после отказов служба цела", why(get, loc, 1, seen=mine), "ok")


def suite_ordine(res: Result) -> None:
    """Пачка, застрявшая в сети, после следующей не пишет: стёртая карточка не возвращается."""
    with folder() as box, service() as srv:
        loc, near = depozit.new_loc(), depozit.new_loc()
        old = time.time_ns() // 1000
        pack = ([], [list(row(1))], ["", 0, 0], BIG)
        res.check("за записью идёт следующая", [why(put, loc, row(1)) for _ in range(2)], ["ok"] * 2)
        seen = known(put(loc, drop=(1,)))
        res.check("опоздавшая пачка отвергнута, стёртая карточка не вернулась", (_ask("put", loc, *pack, ora=old), get(loc, 1, seen=seen)["gone"]), ((503, "ocupat"), [_id(1)]))
        res.check("у соседней копии своя очередь", _ask("put", near, *pack, ora=time.time_ns() // 1000), (200, "ok"))
        late = time.time_ns() // 1000
        depozit.erase(loc)
        res.check("пачка, посланная до стирания, файла не заводит", (_ask("put", loc, *pack, ora=late), list(box.glob(f"{loc}*"))), ((503, "ocupat"), []))
        srv.paza._busy.add(near)
        res.check("пока одна запись идёт, второй и стиранию — отказ, чтение отвечает", (why(put, near, row(2)), why(depozit.erase, near), why(depozit.rows, near, "", 5)), ("Oprit", "Oprit", "ok"))
        srv.paza._busy.discard(near)
        res.check("запись кончилась — следующая идёт", why(put, near, row(2)), "ok")


@contextmanager
def _answers(status: int, raw: bytes, **head):
    """Чужой сервер на адресе хранилища: на всё отвечает одним и тем же."""
    calls = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"] or 0))
            calls.append(self.path)
            self.send_response(status)
            for k, v in {"Content-Length": str(len(raw)), **head}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)
        do_GET = do_POST

        def log_message(self, *a):
            pass
    port = free_port()
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    was = config.DEPOZIT_URL, config.DEPOZIT_SECRET
    config.DEPOZIT_URL, config.DEPOZIT_SECRET = f"http://127.0.0.1:{port}", SECRET
    try:
        yield calls
    finally:
        config.DEPOZIT_URL, config.DEPOZIT_SECRET = was
        srv.shutdown()
        srv.server_close()
        release_port(port)


def suite_tacere(res: Result) -> None:
    """Второй сервер молчит, врёт или отказывает — сбой, а не «копии нет»."""
    loc = f"{depozit.DEPARTE}-{'a' * 32}"
    asks = lambda: [why(depozit.rows, loc, "", 5), why(get, loc, 1, seen=("", 0, 0)), why(put, loc, row(1)), why(depozit.erase, loc), why(depozit.files)]      # noqa: E731
    with folder(), nor():
        for name, status, raw, head in (
                ("страница 404 посредника", 404, b"<h1>Not Found</h1>", {}), ("200 не наш", 200, b"<html></html>", {}), ("200 без ответа", 200, b"{}", {}),
                ("оборванный ответ", 200, b'{"got":[[]', {"Content-Length": "900"}), ("отказ без слова", 502, b"", {})):
            with _answers(status, raw, **head) as calls:
                res.check(f"{name}: сбой у каждой двери", (asks(), len(calls)), (["Oprit"] * 5, 5))
        with _answers(302, b"", Location="/depozit/alt") as calls:
            res.check("переход на другой адрес не исполняется", (why(depozit.rows, loc, "", 5), calls), ("Oprit", ["/depozit/rows"]))
        with _answers(404, b'{"code":"lipsa"}'):
            res.check("слово службы доходит своим именем", why(depozit.rows, loc, "", 5), "Lipsa")
        with service():
            put(loc, row(1))
            config.DEPOZIT_SECRET = "alt-secret-" + "1" * 30
            res.check("секреты разошлись — сбой", asks(), ["Oprit"] * 5)
            config.DEPOZIT_SECRET = SECRET
            config.DEPOZIT_URL, was = "http://depozit.invalid", config.DEPOZIT_URL
            res.check("адрес не https — запрос не уходит", asks(), ["Oprit"] * 5)
            config.DEPOZIT_URL = was
            res.check("всё вернулось — карточка на месте", why(depozit.rows, loc, "", 5), "ok")
        res.check("сервер выключен — сбой", [why(depozit.rows, loc, "", 5)], ["Oprit"])
    res.check("чем негодны адрес и секрет", [bool(net.neajuns(u, k)) for u, k in (
        ("https://depozit.exemplu.md", SECRET), ("https://depozit.exemplu.md/", SECRET), ("http://127.0.0.1:9", SECRET), ("http://depozit.exemplu.md", SECRET), ("https://a/b", SECRET),
        ("https://u:p@a", SECRET), ("depozit.exemplu.md", SECRET), ("https://a", "scurt"), ("https://[a", SECRET))], [False] * 3 + [True] * 6)


def suite_doua(res: Result) -> None:
    """Второй сервер включили при живых копиях: прежние остаются здесь, новые заводятся там; выключили — о тех ни слова."""
    with folder() as box, nor(), tempfile.TemporaryDirectory(prefix="dp_doua_", ignore_cleanup_errors=True) as d:
        here = depozit.new_loc()
        put(here, row(1))
        dep = Depozit(Path(d) / "depozit")
        was = config.DEPOZIT_URL, config.DEPOZIT_SECRET
        try:
            dep.start()
            config.DEPOZIT_URL, config.DEPOZIT_SECRET = dep.env["DP_DEPOZIT_URL"], SECRET
            there = depozit.new_loc()
            res.check("место видно по имени", (here[:2], there[:2]), ("1-", "2-"))
            seen = known(put(there, row(2)))
            res.check("файл каждой — на своём сервере", [sorted(p.stem for p in x.glob("*.db")) for x in (box, dep.box)], [[here], [there]])
            res.check("прежняя копия читается рядом, список — с обоих", (why(depozit.rows, here, "", 5), depozit.files()), ("ok", {here, there}))
            dep.stop()
            res.check("второй сервер молчит: прежние копии работают, а списка нет", (why(depozit.rows, here, "", 5), why(depozit.files)), ("ok", "Oprit"))
            dep.start()
            res.check("стереть стёртое — удача на обоих", [why(depozit.erase, x) for x in (here, there, here, there)], ["ok"] * 4)
        finally:
            config.DEPOZIT_URL, config.DEPOZIT_SECRET = was
            dep.close()
        res.check("адрес убрали: копия с того сервера — сбой, а не «нет её»", [why(depozit.rows, there, "", 5), why(get, there, 2, seen=seen), why(depozit.erase, there)], ["Oprit"] * 3)


def suite_pornire(res: Result) -> None:
    """Служба без секрета не поднимается, лишних адресов у неё нет, в журнал имя копии не идёт."""
    with nor(), tempfile.TemporaryDirectory(prefix="dp_srv_", ignore_cleanup_errors=True) as d:
        env = {**os.environ, "PYTHONUTF8": "1", "DP_DEPOZIT_SECRET": "scurt", "DP_DEPOZIT": d}
        got = subprocess.run([sys.executable, "-c", "import app.depozit_srv"], cwd=str(CLOUD), env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
        res.ok("короткий секрет — отказ старта словами", got.returncode != 0 and "DP_DEPOZIT_SECRET" in got.stderr, got.stderr[-300:])
        dep = Depozit(Path(d) / "depozit")
        was = config.DEPOZIT_URL, config.DEPOZIT_SECRET
        try:
            dep.start()
            config.DEPOZIT_URL, config.DEPOZIT_SECRET = dep.env["DP_DEPOZIT_URL"], SECRET
            loc = depozit.new_loc()
            put(loc, row(1))
            c = Client(config.DEPOZIT_URL)
            res.check("кроме подписанных дверей — только /health", [c.get(p).status for p in ("/health", "/", "/docs", "/openapi.json", "/admin", "/cont", "/depozit/rows")], [200, 404, 404, 404, 404, 404, 405])
            dep.stop()
            res.check("служба упала — сбой", why(depozit.rows, loc, "", 5), "Oprit")
            dep.start()
            res.check("поднялась — карточка на месте", get(loc, 1, seen=known_of(dep.box, loc))["cards"][0]["ct"], b"\x01" * 40)
            said = dep.said()
            res.ok("в журнале службы ни имени копии, ни трейсбека", loc not in said and loc[2:] not in said and "Traceback" not in said and "/depozit/put" in said, said[-800:])
            res.check("базы облака служба не заводит", [p.name for p in Path(d).iterdir() if p.name.startswith("nu-exista")], [])
        finally:
            config.DEPOZIT_URL, config.DEPOZIT_SECRET = was
            dep.close()


def known_of(box: Path, loc: str) -> tuple:
    """Что облако помнило бы о файле, лежащем в папке `box`."""
    was, config.DEPOZIT = config.DEPOZIT, box
    try:
        return test_depozit.now(loc)
    finally:
        config.DEPOZIT = was


def suite_pana(res: Result) -> None:
    """Второй сервер пропал и вернулся, потом вернулся пустым: телефон ничего не стирает, программа шлёт всё заново."""
    with switched(more=MARKS) as env, CuDepozit(env=env) as s:
        prog, t1, _, _, a, _ = _start(s)
        kid = {"kid": K1["kid"]}
        send = lambda *c: _post(prog, "/v1/app/copy/put", body(*c), _prog())      # noqa: E731
        ask = lambda *n: _post(t1, "/app/api/copy/get", {"tel": a, "want": [_id(x) for x in n]})      # noqa: E731
        lista = lambda: _post(prog, "/v1/app/copy/list", kid, _prog())      # noqa: E731
        was = send(card(1), card(2))[1]["epoca"]
        _post(prog, "/v1/app/copy/stare", {**kid, "stare": "la_zi", "n": 2, "total": 2}, _prog())
        off = (503, {"ok": False, "code": "depozit_off"})
        s.dep.stop()
        res.check("хранилище молчит: телефону и программе — `depozit_off`", (ask(1), send(card(3)), lista()), (off,) * 3)
        res.check("счётчики телефон при этом получает", (_cur(t1, a)[0], _cur(t1, a)[1]["stare"]), (200, "la_zi"))
        s.dep.start()
        res.check("вернулось: карточки на месте, непринятой нет", ([c["id"] for c in ask(1, 2)[1]["cards"]], ask(3)[1]["gone"]), ([_id(1), _id(2)], [_id(3)]))
        s.dep.stop()
        for p in s.dep.box.iterdir():
            p.unlink()
        s.dep.start()
        res.check("вернулось пустым: телефон не стирает, программе список пуст", (ask(1), lista()[1]["rand"]), (off, []))
        got = send(card(1))[1]
        res.check("первая пачка заводит файл заново, копия «догоняет»", (got["epoca"] != was, _cur(t1, a)[1]["stare"], ask(1, 2)[1]["gone"]), (True, "ramane", []))
        s.dep.stop()
        said = _post(prog, "/v1/app/copy/stare", {**kid, "stare": "se_sterge"}, _prog())[1]["stare"]
        ora = lambda *code: subprocess.run([sys.executable, *(code or ("-m", "app.jobs", "cards"))], cwd=str(CLOUD), env=s.env, capture_output=True, text=True, encoding="utf-8", timeout=120)      # noqa: E731
        stare = lambda: _sql(s, "SELECT stare, loc FROM copii")[0]      # noqa: E731
        got = ora("-c", "from app import jobs\njobs._push = lambda rep: print('PUSH', [k for k, _ in rep.failed])\njobs.cards()")
        res.check("ежечасная задача при молчащем хранилище доходит до уведомлений, копия ждёт", (got.returncode, got.stdout.split("PUSH")[-1].strip(), stare()[0]), (0, "['copii']", "se_sterge"))
        s.dep.start()
        ora()
        res.check("стереть при молчащем: помечено, доделала ежечасная задача", (said, len(list(s.dep.box.glob("*.db"))), tuple(stare())), ("se_sterge", 0, ("oprita", "")))
        _post(prog, "/v1/app/copy/stare", {**kid, "stare": "prima", "n": 0, "total": 1}, _prog())
        back = send(card(1))[0]
        s.dep.stop()
        _post(prog, "/v1/app/copy/stare", {**kid, "stare": "se_sterge"}, _prog())
        for p in s.dep.box.iterdir():
            p.unlink()
        s.dep.start()
        ora()
        res.check("ответ на стирание потерялся: повтор по стёртому файлу — удача", (back, tuple(stare())), (200, ("oprita", "")))
        ramas = s.dir / "aici" / f"{depozit.AICI}-{'b' * 32}.db"
        ramas.parent.mkdir()
        ramas.write_bytes(b"x")
        ora()
        res.check("ничей файл, оставшийся на первом сервере, задача тоже убирает", ramas.exists(), False)

        def stinsa() -> str:
            _post(prog, "/v1/app/copy/stare", {**kid, "stare": "prima", "n": 0, "total": 1}, _prog())
            send(card(1))
            s.dep.stop()
            _post(prog, "/v1/app/copy/stare", {**kid, "stare": "se_sterge"}, _prog())
            return stare()[1]
        loc = stinsa()
        ramas.write_bytes(b"x")
        aproape = ramas.with_name(f"{depozit.AICI}-{'c' * 32}.db")
        aproape.write_bytes(b"x")
        _sql(s, "UPDATE copii SET loc=? WHERE loc=?", aproape.stem, loc)
        got = ora()
        res.check("второй молчит: погашенное и ничьё на первом стёрты в тот же проход, сбой назван", (ramas.exists(), aproape.exists(), tuple(stare()), "ошибка copii: Oprit" in got.stdout),
                  (False, False, ("oprita", ""), True))
        _sql(s, "UPDATE copii SET stare='se_sterge', loc=? WHERE stare='oprita'", loc)
        t = ora("-c", "from app import copii, depozit\ncalls = []\nreal = depozit.erase\ndepozit.erase = lambda x: (calls.append(x), real(x))\n"
                "try:\n    copii.curata()\nexcept depozit.Oprit:\n    print('СБОЙ', calls)")
        res.check("погашенная на втором ждёт; уборка каждую копию у него не спрашивает", (t.stdout.split("СБОЙ")[-1].strip(), stare()[0]), ("[]", "se_sterge"))
        res.ok("в логе облака ни адреса службы, ни трейсбека", "Traceback" not in s.log() and str(s.dep.port) not in s.log(), s.log()[-1500:])


SUITES = [
    ("Второй сервер: подпись", suite_semn),
    ("Второй сервер: порядок записей", suite_ordine),
    ("Второй сервер: часы прыгнули", suite_ceas),
    ("Второй сервер: форма ответа", suite_forma),
    ("Второй сервер: чья база", suite_baza),
    ("Второй сервер: молчание", suite_tacere),
    ("Второй сервер: копии здесь и там", suite_doua),
    ("Второй сервер: старт службы", suite_pornire),
    ("Второй сервер: пропал и вернулся", suite_pana),
    ("Копия через службу: уборка", pe_retea(test_copii.suite_curata)),
    ("Копия через службу: весь путь по сети", pe_retea(test_copii.suite_server)),
    ("Копия через службу: приём перевели, прежняя стёрта", pe_retea(test_copii.suite_cheie)),
    ("Копия через службу: испорченный файл", pe_retea(test_copii.suite_stricat)),
    ("Копия через службу: хранилище висит", pe_retea(test_copii.suite_atarna)),
]

if __name__ == "__main__":
    from harness import run
    sys.exit(run(SUITES))
