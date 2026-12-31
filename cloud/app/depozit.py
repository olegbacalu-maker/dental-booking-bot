"""Хранилище шифровок, рядом или на втором сервере: файл SQLite на копию клиники; положить, отдать, перечислить, стереть. Прочесть карточку нечем."""
# «done» обещает «на диске», поэтому synchronous=FULL; имя файла после стирания второй раз не выдают: SQLite портит
# базу, если её файл подменили под чужим открытым соединением
from __future__ import annotations

import contextlib
import logging
import re
import secrets
import sqlite3
import time

from . import config, db, depozit_net

log = logging.getLogger("cloud.depozit")

V = 1                           # версия файла клиники, своя: в шаги облачной базы она не входит
WAIT = 3.0                      # секунд ждать чужой замок
WORK = 10.0                     # секунд на весь вызов
AICI, DEPARTE = "1", depozit_net.DEPARTE     # где лежит файл: первая часть `copii.loc`; второй сервер включили — прежние копии остаются рядом
CARD, PULS = "c", "u"
ROW = 160                       # байт на строку сверх шифровки: мелкие карточки тоже занимают место
EXT, TAILS = ".db", ("", "-wal", "-shm", "-journal")
_LOC = re.compile(r"[0-9]{1,3}-[0-9a-f]{32}")
_BROKEN = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
_TABLES = (
    "CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v NOT NULL) WITHOUT ROWID",
    """CREATE TABLE IF NOT EXISTS carduri(
        id TEXT PRIMARY KEY, t TEXT NOT NULL, g INTEGER NOT NULL, s INTEGER NOT NULL, fel TEXT NOT NULL,
        iv BLOB NOT NULL, ct BLOB NOT NULL, fp TEXT NOT NULL, rev INTEGER NOT NULL, at TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS ix_carduri_rev ON carduri(rev)",
    "CREATE INDEX IF NOT EXISTS ix_carduri_t ON carduri(t)",
)


class Oprit(Exception):
    """Хранилище не ответило."""


class Lipsa(Oprit):
    """Файла клиники нет: ещё не писали, потерян или стёрт."""


class Stricat(Oprit):
    """Файл испорчен и не лечится: копии нужен новый, под новым именем."""


def new_loc() -> str:
    return f"{DEPARTE if config.DEPOZIT_URL else AICI}-{secrets.token_hex(16)}"


def _nr(*xs) -> bool:
    return all(type(x) is int and 0 <= x < 2 ** 53 for x in xs)


def _text(*xs) -> bool:
    return all(isinstance(x, str) and x.isascii() and len(x) <= 200 for x in xs)


def _din(got, asked) -> bool:
    """Список номеров, и только из спрошенных."""
    return isinstance(got, list) and _text(*got) and set(got) <= set(asked)


def _forma_put(got, drop, cards, seen, most) -> bool:
    sent = {*drop, *(c[1] for c in cards)}
    return (isinstance(got, dict) and all(_din(got.get(k), sent) for k in ("done", "full", "alien")) and _text(got.get("epoca"))
            and _nr(*(got.get(k) for k in ("cur", "puls", "bytes"))))


def _forma_get(got, asked, marks, seen, most) -> bool:
    return (isinstance(got, dict) and _din(got.get("gone"), asked) and _nr(got.get("cur")) and isinstance(got.get("rest"), bool)
            and isinstance(got.get("cards"), list) and all(
                isinstance(c, dict) and _text(c.get("id"), c.get("t"), c.get("fel"), c.get("fp"), c.get("at")) and c["id"] in asked and c["t"] in marks
                and _nr(c.get("g"), c.get("s"), c.get("rev")) and isinstance(c.get("iv"), bytes) and isinstance(c.get("ct"), bytes) for c in got["cards"]))


def _forma_rows(got, after, most) -> bool:
    return (isinstance(got, list) and len(got) == 2 and isinstance(got[0], list) and len(got[0]) <= most
            and all(isinstance(r, list) and len(r) == 3 and _text(*r[:2]) and _nr(r[2]) for r in got[0])
            # не двинувшийся номер крутил бы программу по кругу
            and (got[1] == "" or bool(got[0]) and got[1] == got[0][-1][0] and got[1] > after))


# чужой ответ доходит досюда целым: дальше он стал бы 500 с трассой или словом «стёрто» о карточке, которую не спрашивали
_FORMA = {"put": _forma_put, "get": _forma_get, "rows": _forma_rows, "erase": lambda got: got is None,
          "files": lambda got: isinstance(got, list) and _text(*got)}


def _retea(op: str, *args):
    """Дверь второго сервера; его молчание — такой же сбой, как сбой своего диска."""
    try:
        got = depozit_net.cere(op, *args)
    except depozit_net.Tacere as e:
        raise {"lipsa": Lipsa, "stricat": Stricat}.get(e.code, Oprit)(e.code or "net") from e
    if not _FORMA[op](got, *args[1:]):
        log.error("depozit: second server answered in another form")
        raise Oprit("forma")
    return got


def _usa(act):
    """Дверь копии: файл рядом — сама функция, на втором сервере — тот же вызов по сети; `aici` зовёт служба хранилища."""
    def door(loc: str, *args):
        if not _LOC.fullmatch(loc):
            raise Lipsa("loc")
        return _retea(act.__name__, loc, *args) if loc.startswith(DEPARTE + "-") else act(loc, *args)
    door.aici = act
    return door


def _path(loc: str):
    if not _LOC.fullmatch(loc):
        raise Lipsa("loc")
    return config.DEPOZIT / (loc + EXT)


@contextlib.contextmanager
def _file(loc: str, make: bool = False):
    """Соединение с файлом клиники; любой сбой диска или SQLite и слишком долгая работа — `Oprit`."""
    path, con = _path(loc), None
    try:
        if make:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif not path.exists():
            raise Lipsa("file")
        # обычное открытие завело бы пустой файл на месте только что стёртого
        con = sqlite3.connect(f"{path.absolute().as_uri()}?mode={'rwc' if make else 'rw'}", uri=True, isolation_level=None, timeout=WAIT)
        con.row_factory = sqlite3.Row
        until = time.monotonic() + WORK
        con.set_progress_handler(lambda: time.monotonic() > until, 1000)
        for pragma in ("secure_delete=ON", "synchronous=FULL", *(("journal_mode=WAL",) if make else ())):
            con.execute(f"PRAGMA {pragma}")
        if not make and con.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone() is None:
            raise Lipsa("empty")
        yield con
    except (sqlite3.Error, OSError) as e:
        broken = (getattr(e, "sqlite_errorcode", None) or 0) & 0xFF in _BROKEN
        log.error("depozit: %s", type(e).__name__)
        raise (Stricat if broken else Oprit)(type(e).__name__) from e
    finally:
        if con is not None:
            con.close()


def _meta(con: sqlite3.Connection) -> dict:
    m = dict(con.execute("SELECT k, v FROM meta").fetchall())
    if m.get("V") != V:
        raise Oprit("version")
    return m


def _behind(m: dict, seen: tuple[str, int, int]) -> bool:
    """Файл вернули из снимка диска: он тот же, а счётчики меньше тех, что помнит облако."""
    epoca, cur, puls = seen
    return m["epoca"] == epoca and (m["cur"] < cur or m["puls"] < puls)


def _start(con: sqlite3.Connection) -> None:
    for sql in _TABLES:
        con.execute(sql)
    if con.execute("SELECT 1 FROM meta").fetchone() is None:
        con.executemany("INSERT INTO meta(k, v) VALUES(?,?)",
                        [("V", V), ("epoca", secrets.token_hex(16)), ("cur", 0), ("puls", 0), ("bytes", 0)])


@_usa
def put(loc: str, drop: list[str], cards: list[tuple], seen: tuple[str, int, int], most: int) -> dict:
    """Одна пачка одной транзакцией; `cards` — (fel, id, t, g, s, iv, ct, fp), `seen` — (epoca, cur, puls), как помнит облако."""
    done, full, alien, wiped = [], [], [], False
    with _file(loc, make=True) as con:
        con.execute("BEGIN IMMEDIATE")
        _start(con)
        m = _meta(con)
        if _behind(m, seen):                            # прежние `rev` уже розданы
            m.update(epoca=secrets.token_hex(16), cur=max(m["cur"], seen[1]), puls=max(m["puls"], seen[2]))
        for id in drop:
            old = con.execute("SELECT fel, length(ct) AS n FROM carduri WHERE id=?", (id,)).fetchone()
            if old is not None:
                con.execute("DELETE FROM carduri WHERE id=?", (id,))
                m["bytes"] -= old["n"] + ROW
                m["puls" if old["fel"] == PULS else "cur"] += 1
                wiped = True
            done.append(id)
        for fel, id, t, g, s, iv, ct, fp in cards:
            old = con.execute("SELECT fel, fp, g, length(ct) AS n FROM carduri WHERE id=?", (id,)).fetchone()
            if old is not None and old["fel"] != fel:
                alien.append(id)
                continue
            if old is not None and (old["fp"], old["g"]) == (fp, g):
                done.append(id)
                continue
            grow = len(ct) + ROW - (old["n"] + ROW if old is not None else 0)
            if grow > 0 and m["bytes"] + grow > most:
                full.append(id)
                continue
            count = "puls" if fel == PULS else "cur"
            m[count] += 1
            m["bytes"] += grow
            con.execute("INSERT OR REPLACE INTO carduri(id, t, g, s, fel, iv, ct, fp, rev, at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (id, t, g, s, fel, iv, ct, fp, m[count], db.now_iso()))
            wiped = wiped or old is not None
            done.append(id)
        con.executemany("UPDATE meta SET v=? WHERE k=?", [(m[k], k) for k in ("epoca", "cur", "puls", "bytes")])
        con.execute("COMMIT")
        if wiped:
            with contextlib.suppress(sqlite3.Error):
                con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    return {"done": done, "full": full, "alien": alien, **{k: m[k] for k in ("epoca", "cur", "puls", "bytes")}}


@_usa
def get(loc: str, asked: dict[str, int | None], marks, seen: tuple[str, int, int], most: int) -> dict:
    """Карточки из `asked` ({номер: `rev`, который уже есть}) с метками `marks`; прочие номера — `gone`, чьи бы они ни были."""
    cards, gone, size, rest = [], [], 0, False
    with _file(loc) as con:
        con.execute("BEGIN")
        m = _meta(con)
        # по `gone` телефон стирает, а в новом или откатанном файле нет карточек, которые у клиники есть
        if m["epoca"] != seen[0] or _behind(m, seen):
            log.error("depozit: not the file cloud.db remembers")
            raise Oprit("epoca")
        for id, rev in asked.items():
            row = con.execute("SELECT * FROM carduri WHERE id=?", (id,)).fetchone()
            if row is None or row["t"] not in marks:
                gone.append(id)
                continue
            if row["rev"] == rev:
                continue
            size += len(row["ct"]) * 4 // 3 + ROW
            if cards and size > most:
                rest = True
                break
            cards.append(dict(row))
    return {"cards": cards, "gone": gone, "cur": m["cur"], "rest": rest}


@_usa
def rows(loc: str, after: str, most: int) -> tuple[list[tuple], str]:
    """([(id, fp, g)], номер, после которого спрашивать дальше; '' — всё)."""
    with _file(loc) as con:
        got = [tuple(r) for r in con.execute("SELECT id, fp, g FROM carduri WHERE id>? ORDER BY id LIMIT ?", (after, most + 1))]
    return got[:most], got[most - 1][0] if len(got) > most else ""


@_usa
def erase(loc: str) -> None:
    """Файл клиники и всё, что SQLite кладёт рядом; нет их — уже стёрто."""
    path = _path(loc)
    try:
        for tail in TAILS:
            path.with_name(path.name + tail).unlink(missing_ok=True)
    except OSError as e:
        log.error("depozit: %s", type(e).__name__)
        raise Oprit(type(e).__name__) from e


def _lista() -> set[str]:
    """Имена всех копий, от которых в папке осталось хоть что-то."""
    try:
        names = [p.name.split(EXT)[0] for p in config.DEPOZIT.iterdir()] if config.DEPOZIT.is_dir() else []
    except OSError as e:
        raise Oprit(type(e).__name__) from e
    return {n for n in names if _LOC.fullmatch(n)}


def files() -> set[str]:
    """Имена копий рядом и на втором сервере; он молчит — сбой, а не «там пусто»."""
    return _lista() | ({n for n in _retea("files", "") if _LOC.fullmatch(n)} if config.DEPOZIT_URL else set())


files.aici = _lista
