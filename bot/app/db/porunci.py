"""Поручения с телефонов сотрудников: номер, ответ, что ждёт человека; одно поручение — одна транзакция (`order_tx`)."""
from __future__ import annotations

import contextlib
import json
from datetime import datetime, timedelta

from .. import db
from .cereri import cerere_name
from .conn import _ORDER, _execute, _fetch, _fetchval, _insert, _iso, _script, _utcnow_iso, Order
from .patients import patient_gone, phone_key
from .slots import _slot_lock

# cerut, acum, rasp — слова людей и живут PORUNCI_TEXT; номер остаётся навсегда: по нему повтор узнают.
# sters: пациент стёрт — 1 сказать серверу, 2 сказано, 3 сказать через PORUNCI_RASPUNS: вместе с шифровкой он сотрёт и ответ
PORUNCI_DDL = [
    """CREATE TABLE IF NOT EXISTS phone_orders(
  n INTEGER PRIMARY KEY AUTOINCREMENT,
  id TEXT NOT NULL UNIQUE,
  tel TEXT, om TEXT, nr INTEGER, op TEXT, cod TEXT, st TEXT,
  viz INTEGER, patient_id INTEGER,
  cerut TEXT, acum TEXT, rasp TEXT, in_loc TEXT,
  at TEXT, apasat TEXT, done_at TEXT,
  sent INTEGER NOT NULL DEFAULT 0,
  inchis_de TEXT, inchis_la TEXT,
  sters INTEGER NOT NULL DEFAULT 0
)""",
    "CREATE INDEX IF NOT EXISTS ix_phone_orders_viz ON phone_orders(viz) WHERE viz IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_phone_orders_st ON phone_orders(st, sent)",
]
POR_INTRAT, POR_ASTEAPTA, POR_INCHIS, POR_RENUNTAT = "intrat", "nerezolvat", "inchis", "renuntat"
DESPRE_VIU, DESPRE_STERS, DESPRE_NESTIUT = "viu", "sters", "nestiut"
PORUNCI_TEXT = timedelta(days=30)
PORUNCI_RASPUNS = timedelta(days=1)         # столько отказ о стёртом лежит на сервере, чтобы телефон его забрал
PORUNCI_ASTEAPTA = timedelta(days=14)       # столько невошедшее ждёт человека
_POR_COLS = ("id", "tel", "om", "nr", "op", "cod", "st", "viz", "patient_id", "cerut", "acum", "rasp", "in_loc", "at", "apasat",
             "done_at", "sent", "sters")


class OrderBusy(Exception):
    """База занята стойкой: поручение не начато и исполнится в следующий проход."""


@contextlib.asynccontextmanager
async def order_tx():
    """Транзакция одного поручения; порядок замков — заявки (их берёт зовущий), часы, база, как у стойки."""
    async with _slot_lock():
        own = await db._CONN.own()
        order = Order(own)
        token = _ORDER.set(order)
        try:
            try:
                await own._execute(own._conn.execute, "BEGIN IMMEDIATE")
            except db._SQ.OperationalError as e:
                raise OrderBusy from e
            await own._execute(own._conn.execute, f"SAVEPOINT {order.POINT}")
            yield order
            await own._execute(own._conn.execute, "COMMIT")
        except BaseException:
            # и после отмены задачи: команда, которую она не дождалась, в потоке базы всё равно выполнена
            await own._execute(_undo, own._conn)
            raise
        finally:
            order.open = False
            _ORDER.reset(token)


def _undo(raw) -> None:
    if raw.in_transaction:
        raw.execute("ROLLBACK")


def _porunca(r: dict) -> dict:
    return {**r, **{k: json.loads(r[k]) if r[k] else None for k in ("cerut", "acum", "rasp")}}


async def porunca_get(id: str) -> dict | None:
    rows = await _fetch("SELECT * FROM phone_orders WHERE id = ?", id)
    return _porunca(rows[0]) if rows else None


async def porunca_pune(id: str, **f) -> int:
    """Отметка о поручении — в той же транзакции, что и дело; ответ — номер строки."""
    row = {"id": id, "done_at": _utcnow_iso(), "sent": 0, "sters": 0, **f}
    for k in ("cerut", "acum", "rasp"):
        row[k] = json.dumps(row[k], ensure_ascii=False, separators=(",", ":")) if row.get(k) else None
    for k in ("at", "apasat"):
        row[k] = _iso(row[k]) if row.get(k) else None
    return await _insert(f"INSERT INTO phone_orders({', '.join(_POR_COLS)}) VALUES({', '.join('?' * len(_POR_COLS))})",
                         *(row.get(k) for k in _POR_COLS))


async def porunca_iar(id: str) -> None:
    """Сервер прислал снова: прошлый ответ до него не дошёл; о стёртом — и шифровка там опять лежит."""
    await _execute("UPDATE phone_orders SET sent = 0, sters = CASE sters WHEN 2 THEN 1 ELSE sters END WHERE id = ?", id)


async def porunca_inchide(id: str, by: str) -> bool:
    """Решено; False — решили раньше или решать нечего."""
    return await _execute("UPDATE phone_orders SET st = ?, inchis_de = ?, inchis_la = ? WHERE id = ? AND st = ?",
                          POR_INCHIS, by, _utcnow_iso(), id, POR_ASTEAPTA) > 0


async def porunci_lista(since: datetime | None = None) -> list[dict]:
    """Что пришло с телефонов с `since` (без него — за срок ожидания), новые первыми; просмотры сюда не входят."""
    at = since or datetime.fromisoformat(_utcnow_iso()) - PORUNCI_ASTEAPTA
    return [_porunca(r) for r in await _fetch(
        "SELECT * FROM phone_orders WHERE done_at >= ? AND st <> ? AND COALESCE(op, '') <> 'vazut' ORDER BY n DESC",
        _iso(at), POR_RENUNTAT)]


async def porunci_datorate(most: int = 200) -> list[dict]:
    """Ответы, которых сервер ещё не подтвердил, по порядку исполнения."""
    return [_porunca(r) for r in await _fetch("SELECT * FROM phone_orders WHERE sent = 0 ORDER BY n LIMIT ?", most)]


async def porunci_trimise(ids) -> None:
    await _script([("UPDATE phone_orders SET sent = 1 WHERE id = ?", (i,)) for i in ids])


async def porunci_max() -> int:
    return int(await _fetchval("SELECT MAX(n) FROM phone_orders") or 0)


async def porunci_ids(since: datetime) -> list[str]:
    return [r["id"] for r in await _fetch("SELECT id FROM phone_orders WHERE done_at >= ? ORDER BY n", _iso(since))]


async def porunci_curata(now: datetime) -> int:
    """Слова поручений старше срока стереть; номер и визит остаются."""
    return await _execute("UPDATE phone_orders SET cerut = NULL, acum = NULL, rasp = NULL, sent = 1 "
                          "WHERE done_at < ? AND COALESCE(cerut, acum, rasp) IS NOT NULL", _iso(now - PORUNCI_TEXT))


# ---------- предмет поручения ----------


async def viz_semn(appt_id: int) -> dict | None:
    """Визит, каким его сверяет поручение; `creat` — время создания словом базы: по нему считан знак `c` карточки."""
    rows = await _fetch("""SELECT id, created_at AS creat, patient_id, doctor_id, doctor, starts_at, duration_min, status, comment, source
                           FROM appointments WHERE id = ?""", appt_id)
    return rows[0] if rows else None


async def pac_semn(pid: int) -> str | None:
    return await _fetchval("SELECT created_at FROM patients WHERE id = ?", pid)


async def vazut_pune(rows: list[tuple[int, datetime]], by: str) -> None:
    """Просмотры фиш в журнал доступа — временем просмотра, а не прихода пачки."""
    await _script([("INSERT INTO activity(patient_id, at, actor, kind, text) VALUES(?, ?, ?, 'view', 'Fișa deschisă')",
                    (pid, _iso(at), by)) for pid, at in rows])


# ---------- стирание пациента ----------


async def porunci_ale(pid: int) -> list[str]:
    """Поручения о пациенте; отказанное раньше, чем нашли фишу, узнаётся по содержимому: фиша, визит, прежнее поручение, телефон."""
    own = [r["id"] for r in await _fetch("SELECT id FROM phone_orders WHERE patient_id = ?", pid)]
    who = await _fetch("SELECT name, phone FROM patients WHERE id = ?", pid)
    phone, name = (phone_key(who[0]["phone"] or ""), cerere_name(who[0]["name"] or "")) if who else ("", ())
    visits = {r["id"] for r in await _fetch("SELECT id FROM appointments WHERE patient_id = ?", pid)}
    got = set(own)
    for r in await _fetch("SELECT id, cerut FROM phone_orders WHERE patient_id IS NULL AND cerut IS NOT NULL ORDER BY n"):
        ob = json.loads(r["cerut"]).get("ob")
        por = ob.get("por") if isinstance(ob, dict) else None
        tel, nume = str(_in(ob, "nou_pac", "tel") or "").strip(), str(_in(ob, "nou_pac", "nume") or "")
        # без телефона новый пациент узнаётся только по имени
        same = phone and phone_key(tel) == phone if tel else name and cerere_name(nume) == name
        if _in(ob, "pac", "id") == pid or _in(ob, "viz", "id") in visits or isinstance(por, str) and por in got or same:
            got.add(r["id"])
            own.append(r["id"])
    return own


def _in(ob, key: str, name: str):
    # непонятое поручение хранится как пришло: вложенность и виды в нём любые
    sub = ob.get(key) if isinstance(ob, dict) else None
    got = sub.get(name) if isinstance(sub, dict) else None
    return got if type(got) in (int, str) else None


async def porunca_despre(ob) -> tuple[str, int | None]:
    """О ком неисполненное поручение: `DESPRE_VIU`, `DESPRE_STERS` (и его номер) или `DESPRE_NESTIUT` — визита нет, и чей он был, не узнать."""
    por = ob.get("por") if isinstance(ob, dict) else None
    last = await porunca_get(por) if isinstance(por, str) else None
    pid, aid = _in(ob, "pac", "id"), _in(ob, "viz", "id")
    if last is not None:
        if last["sters"]:
            return DESPRE_STERS, last["patient_id"]
        if last["cod"] == "disparut" and last["cerut"] is None and last["patient_id"] is None:
            return DESPRE_NESTIUT, None
        pid, aid = pid or last["patient_id"], aid or last["viz"]
    if pid is None and type(aid) is int and 0 < aid < 2 ** 53:
        r = await viz_semn(aid)
        if r is None:
            return DESPRE_NESTIUT, None     # визит удаляет и отмена импорта: это ещё не стирание человека
        pid = r["patient_id"]
    if type(pid) is int and 0 < pid < 2 ** 53 and await patient_gone(pid):
        return DESPRE_STERS, pid
    return DESPRE_VIU, None


def _porunci_forget_sql(ids: list[str]) -> list[str]:
    # номера проверены при приёме: в них только буквы, цифры, «-» и «_»
    some = ", ".join(f"'{i}'" for i in ids)
    return [f"""UPDATE phone_orders SET cerut = NULL, acum = NULL, rasp = NULL, sters = 1,
                st = CASE st WHEN '{POR_ASTEAPTA}' THEN '{POR_INCHIS}' ELSE st END WHERE id IN ({some})"""] if ids else []


async def porunci_forget(pid: int) -> None:
    for sql in _porunci_forget_sql(await porunci_ale(pid)):
        await _execute(sql)


async def porunci_de_sters(now: datetime) -> list[str]:
    """Стёртые, о которых серверу пора сказать."""
    return [r["id"] for r in await _fetch("SELECT id FROM phone_orders WHERE sters = 1 OR sters = 3 AND done_at < ? ORDER BY n",
                                          _iso(now - PORUNCI_RASPUNS))]


async def porunci_sterse_dus(ids) -> None:
    await _script([("UPDATE phone_orders SET sters = 2 WHERE id = ?", (i,)) for i in ids])
