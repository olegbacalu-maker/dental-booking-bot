"""Хранилище шифровок, рядом и через службу: байт в байт, счётчики, новый и откатанный файл, предел, стирание без следа, сбой диска; чем оно не умеет читать."""
import ast
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from contextlib import contextmanager, nullcontext
from pathlib import Path

import uvicorn

from harness import CLOUD, Result, free_port, release_port

sys.path.insert(0, str(CLOUD))
from app import config, db, depozit  # noqa: E402
from test_cereri import _id  # noqa: E402
from test_tx import _closure, _connect, _funcs, _inject, _inside, _trees  # noqa: E402

T1, T2, T3 = "AAAAAAAA", "BBBBBBBB", "CCCCCCCC"
BIG = 10 ** 9
IV = bytes(range(12))
SECRET = "secret-de-stand-" + "0" * 24
_prin_srv = False


@contextmanager
def nor():
    """База облака, чей номер едет с запросом ко второму серверу."""
    was = config.DB_PATH
    with tempfile.TemporaryDirectory(prefix="dp_nor_", ignore_cleanup_errors=True) as d:
        config.DB_PATH = Path(d) / "cloud.db"
        try:
            db.init()
            yield
        finally:
            config.DB_PATH = was


@contextmanager
def service():
    """Служба хранилища в этом же процессе: папка и сроки у неё те, что ставит набор."""
    with nor(), _service() as srv:
        yield srv


@contextmanager
def _service():
    was = config.DEPOZIT_URL, config.DEPOZIT_SECRET
    config.DEPOZIT_SECRET = SECRET
    from app import depozit_srv
    port = free_port()
    config.DEPOZIT_URL = f"http://127.0.0.1:{port}"
    uv = uvicorn.Server(uvicorn.Config(depozit_srv.app, host="127.0.0.1", port=port, log_level="error"))
    at = threading.Thread(target=uv.run, daemon=True)
    at.start()
    try:
        until = time.monotonic() + 20
        while not uv.started and at.is_alive() and time.monotonic() < until:
            time.sleep(0.02)
        if not uv.started:
            raise RuntimeError("служба хранилища не поднялась")
        yield depozit_srv
    finally:
        uv.should_exit = True
        at.join(20)
        release_port(port)
        config.DEPOZIT_URL, config.DEPOZIT_SECRET = was


@contextmanager
def folder():
    """Своя папка хранилища этому процессу."""
    was = config.DEPOZIT, depozit.WAIT, depozit.WORK
    with tempfile.TemporaryDirectory(prefix="dp_depozit_", ignore_cleanup_errors=True) as d:
        config.DEPOZIT, depozit.WAIT = Path(d) / "depozit", 0.3
        try:
            with service() if _prin_srv else nullcontext():
                yield config.DEPOZIT
        finally:
            config.DEPOZIT, depozit.WAIT, depozit.WORK = was


def row(n: int, ct: bytes = b"\x01" * 40, t: str = T1, fel: str = depozit.CARD, g: int = 1, fp: str = "") -> tuple:
    return fel, _id(n), t, g, 0, IV, ct, fp or f"fp{n}-{ct[:4].hex()}"


def put(loc: str, *cards, drop=(), seen: tuple = ("", 0, 0), most: int = BIG) -> dict:
    return depozit.put(loc, [_id(n) for n in drop], list(cards), seen, most)


def known(got: dict) -> tuple:
    return got["epoca"], got["cur"], got["puls"]


def now(loc: str) -> tuple:
    """Что облако помнит, когда всё в порядке: то, что стоит в файле."""
    with depozit._file(loc) as con:
        return known(depozit._meta(con))


def get(loc: str, *ns, have=None, marks=(T1, T2), seen=None, most: int = BIG) -> dict:
    return depozit.get(loc, {**{_id(n): None for n in ns}, **{_id(n): r for n, r in (have or {}).items()}}, frozenset(marks), seen or now(loc), most)


def revs(got: dict) -> dict:
    return {int(c["id"]): c["rev"] for c in got["cards"]}


def why(act, *args, **kw) -> str:
    try:
        act(*args, **kw)
    except depozit.Oprit as e:
        return type(e).__name__
    return "ok"


def pages(loc: str, after: str, most: int) -> tuple:
    """Страница списка; по сети кортежи приезжают списками."""
    got, urm = depozit.rows(loc, after, most)
    return [tuple(r) for r in got], urm


def raw(box: Path, loc: str) -> bytes:
    return b"".join(p.read_bytes() for p in sorted(box.glob(f"{loc}*")))


def suite_round(res: Result) -> None:
    """Туда и обратно, повтор, замена, стирание, метки, предел ответа."""
    with folder():
        loc, near = depozit.new_loc(), depozit.new_loc()
        blobs = {1: bytes(range(256)) * 4, 2: b"\x00" * 17, 3: b"\xff" * 65536}
        first = put(loc, *(row(n, ct) for n, ct in blobs.items()))
        res.check("пачка: каждая на диске, счётчик — по карточке", (first["done"], first["cur"], first["full"], first["alien"]),
                  ([_id(1), _id(2), _id(3)], 3, [], []))
        got = get(loc, 1, 2, 3)
        res.check("карточка туда и обратно — байт в байт", {int(c["id"]): (c["iv"], c["ct"]) for c in got["cards"]},
                  {n: (IV, ct) for n, ct in blobs.items()})
        again = put(loc, *(row(n, ct) for n, ct in blobs.items()))
        res.check("повтор той же пачки: принята, счётчик на месте", (again["done"], again["cur"], again["epoca"]), (first["done"], 3, first["epoca"]))
        res.check("другой отпечаток и другой ключ — новая `rev`", (put(loc, row(1, b"\x05" * 30))["cur"], put(loc, row(2, blobs[2], g=2))["cur"]), (4, 5))
        res.check("знакомая `rev` не едет, прочие едут", revs(get(loc, have={1: 4, 2: 2, 3: 3})), {2: 5})
        gone = put(loc, drop=(3, 77))
        res.check("стирание двигает счётчик, стереть несуществующее — уже сделано", (gone["done"], gone["cur"]), ([_id(3), _id(77)], 6))
        put(loc, row(4, t=T3))
        res.check("стёртая, неизвестная и с чужой меткой — одинаково `gone`", (get(loc, 3, 78, 4)["gone"], get(loc, 3, 78, 4)["cards"]),
                  ([_id(3), _id(78), _id(4)], []))
        put(near, row(1, b"\x08" * 20))
        res.check("файл соседней клиники — свой", [get(x, 1)["cards"][0]["ct"][:1] for x in (loc, near)], [b"\x05", b"\x08"])
        part = get(loc, 1, 2, most=1)
        res.check("предел ответа: хотя бы одна карточка и знак, что есть ещё", (revs(part), part["rest"], get(loc, 1, 2)["rest"]), ({1: 4}, True, False))
        res.check("список: по номеру, страницами", (pages(loc, "", 2), pages(loc, _id(2), 2)),
                  (([(_id(1), "fp1-05050505", 1), (_id(2), "fp2-00000000", 2)], _id(2)), ([(_id(4), "fp4-01010101", 1)], "")))


def suite_puls(res: Result) -> None:
    """Пульс: свой счётчик, своя карточка."""
    with folder():
        loc = depozit.new_loc()
        put(loc, row(1))
        got = put(loc, row(9, fel=depozit.PULS))
        res.check("`puls` счётчика карточек не двигает", (got["done"], got["cur"], got["puls"]), ([_id(9)], 1, 1))
        got = put(loc, row(9), row(1, b"\x02" * 20, fel=depozit.PULS))
        res.check("номер пульса карточкой не занять, и наоборот", (got["alien"], got["done"], got["cur"], got["puls"]), ([_id(9), _id(1)], [], 1, 1))
        got = put(loc, drop=(9,))
        res.check("стёртый пульс двигает только свой счётчик", (got["cur"], got["puls"]), (1, 2))


def suite_epoca(res: Result) -> None:
    """Новый файл — новая `epoca`; файл из снимка диска не раздаёт розданные `rev` второй раз."""
    with folder() as box:
        loc = depozit.new_loc()
        a = put(loc, row(1), row(2))
        depozit.erase(loc)
        b = put(loc, row(1), seen=known(a))
        res.check("файл новый, а облако помнит прежний: сбой, а не «карточки стёрты»", (why(get, loc, 2, seen=known(a)), why(get, loc, 2, seen=known(b))), ("Oprit", "ok"))
        res.check("новый файл: новая `epoca`, счётчик с начала", (a["epoca"] != b["epoca"], len(b["epoca"]), b["cur"]), (True, 32, 1))
        shutil.copyfile(box / f"{loc}.db", box / "keep")
        far = put(loc, row(2), row(3), row(4), seen=known(b))
        depozit.erase(loc)
        shutil.copyfile(box / "keep", box / f"{loc}.db")
        res.check("якорь: файл вернули, в нём прежний счётчик", get(loc, 1)["cur"], 1)
        res.check("откатанный файл не читается: карточек, принятых после снимка, в нём нет", why(get, loc, 2, seen=known(far)), "Oprit")
        c = put(loc, row(5), seen=known(far))
        res.check("откатанный файл: новая `epoca`, счётчик дальше розданного", (c["epoca"] not in (a["epoca"], b["epoca"]), c["cur"]), (True, far["cur"] + 1))
        shutil.copyfile(box / f"{loc}.db", box / "keep")
        far = put(loc, row(9, fel=depozit.PULS), seen=known(c))
        depozit.erase(loc)
        shutil.copyfile(box / "keep", box / f"{loc}.db")
        res.check("откат, который задел один пульс, тоже виден", why(get, loc, 1, seen=known(far)), "Oprit")
        d = put(loc, row(9, b"\x07" * 30, fel=depozit.PULS), seen=known(far))
        res.check("и пульс получает нерозданную `rev`", (d["epoca"] != c["epoca"], d["cur"], d["puls"]), (True, c["cur"], far["puls"] + 1))
        res.check("прочитать файл, которого нет, — сбой, а не «карточки стёрты»", why(get, depozit.new_loc(), 1, seen=("", 0, 0)), "Lipsa")


def suite_quota(res: Result) -> None:
    """Предел клиники: лишняя карточка не принята, прежняя цела, место возвращается."""
    with folder():
        loc, one = depozit.new_loc(), 40 + depozit.ROW
        got = put(loc, row(1), row(2), row(3), most=2 * one)
        res.check("сверх предела — отказ карточке, остальные приняты", (got["done"], got["full"], got["bytes"]), ([_id(1), _id(2)], [_id(3)], 2 * one))
        got = put(loc, row(1, b"\x02" * 41), most=2 * one)
        res.check("замена, которая не влезла, прежнюю не стирает", (got["full"], get(loc, 1)["cards"][0]["ct"]), ([_id(1)], b"\x01" * 40))
        got = put(loc, row(1, b"\x02" * 30), row(3), drop=(2,), most=2 * one)
        res.check("стирание и замена меньшей возвращают место", (got["full"], got["bytes"]), ([], 2 * one - 10))


def suite_erase(res: Result) -> None:
    """Стёртая карточка не лежит в файле, стёртая клиника — в папке."""
    with folder() as box:
        loc, near = depozit.new_loc(), depozit.new_loc()
        res.check("папки ещё нет: копий нет", depozit.files(), set())
        old, new = b"STERS-PRIMA" * 40, b"STERS-A-DOUA" * 40
        put(loc, row(1, old), row(2, new), row(3, b"RAMANE" * 9))
        put(near, row(1))
        res.ok("якорь: шифровки лежат в файле как есть", old in raw(box, loc) and new in raw(box, loc))
        put(loc, row(1, b"\x03" * 20), drop=(2,))
        left = raw(box, loc)
        res.check("заменённой и стёртой в файле и журнале нет, соседняя карточка цела", (old in left, new in left, b"RAMANE" in left), (False, False, True))
        for tail in depozit.TAILS[1:]:
            (box / f"{loc}.db{tail}").write_bytes(b"x")
        depozit.erase(loc)
        res.check("клиника стёрта: ни файла, ни -wal, ни -shm; соседняя цела", sorted({p.name.split(".")[0] for p in box.iterdir() if p.name != "baza"}), [near])
        res.check("стереть ещё раз — уже сделано", why(depozit.erase, loc), "ok")
        was, Path.exists = Path.exists, lambda self, **_: True
        try:
            got = why(get, loc, 1, seen=("", 0, 0))
        finally:
            Path.exists = was
        res.check("стёрли, пока телефон читал: сбой, и пустого файла не осталось", (got, depozit.files()), ("Oprit", {near}))
        (box / f"{loc}.db-wal").write_bytes(b"x")
        (box / "strain.db").write_bytes(b"x")
        res.check("обрывок без файла виден уборке, чужое имя — нет", depozit.files(), {loc, near})
        res.check("имя файла — только своё", [why(depozit.erase, x) for x in ("", "../cloud", loc + "/..", loc.upper(), "1-" + "a" * 31)], ["Lipsa"] * 5)


def suite_sbor(res: Result) -> None:
    """Сбой: занятый файл отвечает отказом за отведённое время, испорченный назван своим словом."""
    with folder() as box:
        loc, near = depozit.new_loc(), depozit.new_loc()
        mine, other = known(put(loc, row(1))), known(put(near, row(1)))
        con = sqlite3.connect(box / f"{loc}.db", isolation_level=None)
        try:
            con.execute("PRAGMA locking_mode=EXCLUSIVE")
            con.execute("BEGIN EXCLUSIVE")
            at = time.monotonic()
            got = [why(put, loc, row(2)), why(get, loc, 1, seen=mine), why(depozit.rows, loc, "", 5)]
            took = time.monotonic() - at
            res.check("файл занят: сбой у каждого вызова, соседний файл отвечает", (got, why(get, near, 1)), (["Oprit"] * 3, "ok"))
            res.ok("файл занят: ждёт не дольше отведённого", took < 3 * depozit.WAIT + 5, f"{took:.1f} с")
        finally:
            con.close()
        res.check("файл отпустили — карточка на месте", revs(get(loc, 1)), {1: 1})
        depozit.WORK = -1.0
        res.check("работа дольше отведённого обрывается", why(put, near, *(row(n, bytes([n]) * 50) for n in range(2, 200))), "Oprit")
        depozit.WORK = 10.0
        res.check("оборванная пачка не оставила ни одной карточки", get(near, 2)["gone"], [_id(2)])
        for tail in depozit.TAILS:
            (box / f"{loc}.db{tail}").unlink(missing_ok=True)
        (box / f"{loc}.db").write_bytes(b"nu este o baza de date" * 400)
        res.check("испорченный файл назван своим словом и лежит, пока у копии нет нового имени", ([why(get, loc, 1, seen=mine), why(put, loc, row(1))], (box / f"{loc}.db").exists()),
                  (["Stricat"] * 2, True))
        with sqlite3.connect(box / f"{near}.db") as con:
            con.execute("UPDATE meta SET v=2 WHERE k='V'")
        con.close()
        res.check("файл новее сервера не читается и не стирается", (why(put, near, row(1)), why(get, near, 1, seen=other), (box / f"{near}.db").exists()), ("Oprit", "Oprit", True))


READS = {"json", "base64", "hashlib", "hmac", "zlib", "cryptography", "plicuri", "push", "copii"}


def _imports(tree: ast.Module) -> set[str]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            out |= {node.module.split(".")[0]} if node.module else {a.name for a in node.names}
    return out


TOUCH = {"put", "get", "rows", "erase", "files"}


def _named(trees: dict) -> list[str]:
    """Хранилище внутри `with db.connect` не вызовом, а именем (`_ask(depozit.put, …)`) или через `await`."""
    bad = []
    for fname, tree in trees.items():
        for w in ast.walk(tree):
            if not isinstance(w, ast.With) or _connect(w) is None:
                continue
            for n in (n for stmt in w.body for n in ast.walk(stmt)):
                if isinstance(n, ast.Await) or (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                                                and (n.value.id, n.attr) in {("depozit", x) for x in TOUCH} | {("copii", "curata")}):
                    bad.append(f"{fname}:{n.lineno}")
    return bad


def _held(trees: dict) -> list[str]:
    funcs = _funcs(trees)[1]
    return _inside(funcs, _closure(funcs, {f"depozit.{x}" for x in TOUCH}))


def suite_sursa(res: Result) -> None:
    """Исходник: читать шифровку хранилищу нечем, и под замком `cloud.db` его не зовут."""
    trees = _trees()
    if not res.ok("якорь: хранилище, правила и двери нашлись", {"depozit.py", "depozit_net.py", "depozit_srv.py", "copii.py", "routes_copie.py"} <= set(trees)):
        return
    names = {n.name for n in trees["depozit.py"].body if isinstance(n, ast.FunctionDef)}
    res.check("якорь: двери хранилища названы как есть", TOUCH - names, set())
    res.check("сервер шифровку не читает: ни шифра, ни разбора в хранилище", _imports(trees["depozit.py"]) & READS, set())
    users = sorted(f for f, tree in trees.items() if "depozit" in _imports(tree))
    res.check("хранилище зовут только правила копии, её двери и служба второго сервера", users, ["copii.py", "depozit_srv.py", "routes_copie.py"])
    res.check("провод и служба шифровку не читают: ни шифра, ни правил", [_imports(trees[f"depozit_{x}.py"]) & (READS - {"json", "base64", "hmac"}) for x in ("net", "srv")], [set()] * 2)
    res.check("хранилище зовут вне замка `cloud.db`", _held(trees) + _named(trees), [])
    res.ok("пара: вызов внутри транзакции виден", bool(_held(_inject(trees, "copii.py", "curata", "depozit.erase('x')"))))
    res.ok("пара: передача именем внутри транзакции видна", bool(_named(_inject(trees, "copii.py", "curata", "_ask(depozit.put, 1)"))))


def prin_srv(suite):
    """Тот же набор, но копии лежат на втором сервере."""
    def run(res: Result) -> None:
        global _prin_srv
        _prin_srv = True
        try:
            suite(res)
        finally:
            _prin_srv = False
    return run


SUITES = [
    ("Хранилище: туда и обратно", suite_round),
    ("Хранилище: пульс", suite_puls),
    ("Хранилище: новый и откатанный файл", suite_epoca),
    ("Хранилище: предел", suite_quota),
    ("Хранилище: стирание", suite_erase),
    ("Хранилище: сбой", suite_sbor),
    ("Хранилище: исходник", suite_sursa),
    ("Хранилище через службу: туда и обратно", prin_srv(suite_round)),
    ("Хранилище через службу: пульс", prin_srv(suite_puls)),
    ("Хранилище через службу: новый и откатанный файл", prin_srv(suite_epoca)),
    ("Хранилище через службу: предел", prin_srv(suite_quota)),
    ("Хранилище через службу: стирание", prin_srv(suite_erase)),
    ("Хранилище через службу: сбой", prin_srv(suite_sbor)),
]

if __name__ == "__main__":
    from harness import run
    sys.exit(run(SUITES))
