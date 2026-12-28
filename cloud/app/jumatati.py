"""Половины PIN телефонов: положить, сверить доказательство, посчитать ошибки, стереть; и счётчик `pas`, по которому виден возврат базы."""
# свой файл, а не cloud.db: в резервной копии половина жила бы ещё 30 дней после «Oprește»
from __future__ import annotations

import contextlib
import hashlib
import hmac
import logging
import pathlib
import secrets
import sqlite3

from . import config

log = logging.getLogger("cloud.jumatati")

V = 1
PIN, PIN_NOU, AMPRENTA = "pin", "pin_nou", "amprenta"
CE = (PIN, AMPRENTA)            # что называет телефон; `pin_nou` — внутреннее: новый PIN, которым ещё не входили
TRIES = 10
SIZE = 32

OK, GRESIT, GONE, LIPSA = "ok", "pin_gresit", "half_gone", "phone_lipsa"


def _path() -> pathlib.Path:
    return config.DB_PATH.with_name(config.JUMATATI)


@contextlib.contextmanager
def _file():
    """Одна транзакция с замком записи: счёт ошибок и сравнение не разделить чужим запросом."""
    con = sqlite3.connect(_path(), isolation_level=None, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA secure_delete=ON")
        if con.execute("PRAGMA user_version").fetchone()[0] < V:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE IF NOT EXISTS jumatati(tel TEXT NOT NULL, ce TEXT NOT NULL, half BLOB, proof BLOB, "
                        "tries INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(tel, ce))")
            con.execute("CREATE TABLE IF NOT EXISTS meta(id INTEGER PRIMARY KEY CHECK(id=1), pas INTEGER NOT NULL)")
            con.execute("INSERT OR IGNORE INTO meta(id, pas) VALUES(1, 0)")
            con.execute(f"PRAGMA user_version={V}")
        con.execute("BEGIN IMMEDIATE")
        try:
            yield con
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise
    finally:
        con.close()


def _wipe() -> None:
    """Стёртое не должно ждать следующей записи в журнале WAL."""
    con = sqlite3.connect(_path(), isolation_level=None, timeout=2)
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    finally:
        con.close()


def _proof(dovada: bytes) -> bytes:
    return hashlib.sha256(dovada).digest()


def _get(con: sqlite3.Connection, tel: str, ce: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM jumatati WHERE tel=? AND ce=?", (tel, ce)).fetchone()


def _put(con: sqlite3.Connection, tel: str, ce: str, dovada: bytes) -> bytes:
    half = secrets.token_bytes(SIZE)
    con.execute("INSERT INTO jumatati(tel, ce, half, proof) VALUES(?,?,?,?) ON CONFLICT(tel, ce) DO UPDATE SET half=excluded.half, "
                "proof=excluded.proof, tries=0", (tel, ce, half, _proof(dovada)))
    return half


def _same(row: sqlite3.Row | None, dovada: bytes) -> bool:
    return row is not None and row["proof"] is not None and hmac.compare_digest(bytes(row["proof"]), _proof(dovada))


def _check(con: sqlite3.Connection, tel: str, ce: str, dovada: bytes) -> tuple[str, sqlite3.Row | None, int]:
    """(исход, совпавшая строка, сколько попыток осталось). Попытка записана раньше, чем сверена."""
    con.execute("UPDATE jumatati SET tries=tries+1 WHERE tel=? AND ce=?", (tel, ce))
    row = _get(con, tel, ce)
    if row is None:
        return LIPSA, None, 0
    if row["half"] is None or row["tries"] > TRIES:
        return GONE, None, 0
    for r in (row, _get(con, tel, PIN_NOU) if ce == PIN else None):
        if _same(r, dovada):
            return OK, r, TRIES - row["tries"] + 1
    if row["tries"] < TRIES:
        return GRESIT, None, TRIES - row["tries"]
    # строка со счётом остаётся: упади сервер до отключения телефона, следующий вход его доделает
    con.execute("UPDATE jumatati SET half=NULL, proof=NULL WHERE tel=? AND (ce=? OR ?=? AND ce=?)", (tel, ce, ce, PIN, PIN_NOU))
    return GONE, None, 0


def _promote(con: sqlite3.Connection, tel: str) -> None:
    """Новым PIN вошли: прежняя половина больше не нужна."""
    con.execute("DELETE FROM jumatati WHERE tel=? AND ce=?", (tel, PIN))
    con.execute("UPDATE jumatati SET ce=? WHERE tel=? AND ce=?", (PIN, tel, PIN_NOU))


def deschide(tel: str, ce: str, dovada: bytes) -> tuple[str, bytes | None, int]:
    """Вход: (исход, половина, сколько попыток осталось); верный обнуляет счёт."""
    with _file() as con:
        code, row, left = _check(con, tel, ce, dovada)
        if code == OK:
            half = bytes(row["half"])
            if row["ce"] == PIN_NOU:
                _promote(con, tel)
            con.execute("UPDATE jumatati SET tries=0 WHERE tel=? AND ce=?", (tel, ce))
            return OK, half, TRIES
    if code == GONE:
        _wipe()
    return code, None, left


def pune(tel: str, ce: str, dovada: bytes, vechi: bytes | None) -> tuple[str, bytes | None, int]:
    """Новая половина. Есть прежняя — нужно её доказательство `vechi`; ошибка в нём идёт в общий счёт, верное счёта не обнуляет."""
    with _file() as con:
        was = _get(con, tel, ce)
        # палец, погашенный десятью ошибками, включают заново после входа по PIN; погашенный PIN — нет
        if was is None or ce == AMPRENTA and was["half"] is None:
            return OK, _put(con, tel, ce, dovada), TRIES
        # без `vechi` — повтор того же запроса: ответ потерялся, телефон спрашивает свою же половину
        code, row, left = _check(con, tel, ce, dovada if vechi is None else vechi)
        if code == OK:
            con.execute("UPDATE jumatati SET tries=tries-1 WHERE tel=? AND ce=?", (tel, ce))
            if vechi is None:
                return OK, bytes(row["half"]), left
            if ce == AMPRENTA:
                return OK, _put(con, tel, ce, dovada), left
            if row["ce"] == PIN_NOU:
                tries = _get(con, tel, PIN)["tries"]
                _promote(con, tel)
                con.execute("UPDATE jumatati SET tries=? WHERE tel=? AND ce=?", (tries, tel, PIN))
            # рядом с прежней: обрыв до смены обёртки на телефоне оставляет прежний PIN рабочим
            return OK, _put(con, tel, PIN_NOU, dovada), left
    if code == GONE:
        _wipe()
    return code, None, left


def are(tel: str, ce: str = PIN) -> bool:
    """Лежит ли половина."""
    with _file() as con:
        row = _get(con, tel, ce)
    return row is not None and row["half"] is not None


def stins(tel: str) -> bool:
    """Половину стёрли десять ошибок, а телефон отключить не успели."""
    with _file() as con:
        row = _get(con, tel, PIN)
    return row is not None and row["half"] is None


def sterge(tels: list[str], ce: str = "") -> None:
    """Стереть половины телефонов: все или только `ce`."""
    if not tels:
        return
    with _file() as con:
        con.executemany("DELETE FROM jumatati WHERE tel=? AND (?='' OR ce=?)", [(t, ce, ce) for t in tels])
    _wipe()


# ---------- возврат базы ----------


def _pas(con: sqlite3.Connection) -> int:
    return con.execute("SELECT pas FROM meta").fetchone()[0]


def verifica(con: sqlite3.Connection) -> bool:
    """База сервера и этот файл разошлись — её вернули из копии: телефоны всех клиник ждут полного списка людей. `con` — с замком записи."""
    here = con.execute("SELECT pas FROM copii_meta").fetchone()[0]
    with _file() as f:
        pas = _pas(f)
        if pas == here:
            return False
        pas = max(pas, here)
        f.execute("UPDATE meta SET pas=?", (pas,))
    log.warning("cloud.db was restored: phones wait for the full list")
    con.execute("INSERT OR IGNORE INTO copii(clinic_id, kid, stare) SELECT clinic_id, max(kid), 'oprita' FROM phones GROUP BY clinic_id")
    con.execute("UPDATE copii SET verif=1 WHERE clinic_id IN (SELECT clinic_id FROM phones)")
    con.execute("UPDATE copii_meta SET pas=?", (pas,))
    return True


def creste(con: sqlite3.Connection) -> None:
    """Подключили, отключили, сменили половину: счётчик растёт сперва здесь, потом в cloud.db (`con` — с замком записи)."""
    verifica(con)
    with _file() as f:
        f.execute("UPDATE meta SET pas=pas+1")
        pas = _pas(f)
    con.execute("UPDATE copii_meta SET pas=?", (pas,))
