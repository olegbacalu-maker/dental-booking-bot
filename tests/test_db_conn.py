"""Соединение картотеки рядом со вторым: запрос, выборка и подтверждение — одно задание потока базы."""
import asyncio
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, time, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import BOT, FIXTURES, PYTHON, Result, _rmtree_settled  # noqa: E402


def run_worker(file: str, name: str, base: pathlib.Path) -> dict:
    """Функция `name` файла набора отдельным интерпретатором на базе `base`; ответ — последняя строка JSON."""
    env = {**os.environ, "CLINIC_CONFIG": str(base / "clinic.json"), "ADMIN_KEY": "", "PYTHONIOENCODING": "utf-8",
           "DATABASE_URL": f"sqlite:///{base / 'dental.db'}"}
    p = subprocess.run([str(PYTHON), str(pathlib.Path(file).resolve()), name, str(base)], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=180, env=env)
    if p.returncode:
        raise AssertionError(f"{name}: код {p.returncode}\n{p.stderr[-2500:]}")
    return json.loads(p.stdout.strip().splitlines()[-1])


def folder(tag: str) -> pathlib.Path:
    base = pathlib.Path(tempfile.mkdtemp(prefix=f"dp_{tag}_"))
    shutil.copy(FIXTURES / "clinic_test.json", base / "clinic.json")
    return base


def _hook(con, after):
    """После каждого задания потока базы зовёт `after()` — там, где вклинилось бы второе соединение; снять — вызовом ответа."""
    real = con._execute

    def job(fn, *args, **kw):
        try:
            return fn(*args, **kw)
        finally:
            after()

    async def hooked(fn, *args, **kw):
        return await real(job, fn, *args, **kw)
    con._execute = hooked
    return lambda: setattr(con, "_execute", real)


async def _desk(db, eng) -> dict:
    """Действия стойки по одному: имя → корутина. Каждая пишет, часть — вслед за чтением."""
    from app.core import book
    day = datetime.now(eng.TZ).date() + timedelta(days=3)
    while day.weekday() > 4:
        day += timedelta(days=1)

    def at(h: int, m: int = 0):
        return book.wall(day, time(h, m))

    pid = await db.create_patient("manual:069100200", "Rusu Ana", "069100200")
    base = {f: None for f in db.PATIENT_FIELDS}
    item = {c: 0 for c in db.stock._ST_ITEM_COLS} | {"name": "Ac", "category": "", "unit": "buc", "note": "",
                                                     "pack_name": "", "supplier_id": None, "active": 1}
    one, two, three = [await db.stock_item_save({**item, "name": n}) for n in ("Ac", "Ac lung", "Ac scurt")]
    for svc in ("consult", "hygiene"):
        await db.stock_tc_put(svc, [{"item_id": one, "qty_milli": 1000, "optional": 0}])
    await db.stock_tc_put("filling", [{"item_id": n, "qty_milli": 1000, "optional": 0} for n in (one, two)])
    await db.add_plan_item(pid, 16, "Consultație", "Dr. X", 100)
    plan = await db._fetchval("SELECT MAX(id) FROM plan_items")
    move = {"kind": "consum", "item_id": one, "item_name": "Ac", "qty_milli": -1000, "plan_item_id": plan,
            "patient_id": pid, "source": "tehcard"}
    got: dict = {}

    async def new_visit():
        got["aid"] = await db.admin_add("Ceban Ion", "+373 69 300 400", "Consultație", eng.DOCTORS["d2"], at(10),
                                        doctor_id="d2", service_id="consult", duration_min=30, duration_set=True,
                                        birth_date="1990-02-03", birth_year=1990)
        assert isinstance(got["aid"], int), got["aid"]

    async def moved():
        assert await db.move_appointment(got["aid"], "d3", eng.DOCTORS["d3"], at(12)) in ("ok", "", True, None)

    async def offer():
        got["oid"] = await db.offer_add("d2", eng.DOCTORS["d2"], None, at(10), 30, "cancel", got["aid"])
        await db.invite_add(got["oid"], got["aid"], pid, at(12), db.INVITE_SENT)
        await db.offer_close(got["oid"], "dropped")

    async def bridge():
        bid = await db.add_bridge(pid, [(14, "stalp"), (15, "corp"), (16, "stalp")], "zirconiu", "Dr. X")
        assert await db.delete_bridge(bid, pid)

    async def tehcards():
        assert await db.stock_tc_replace(one, two) == 3
        assert await db.stock_tc_replace(two, three) == 3

    async def undo_import():
        head = {"nr": "", "doc_date": None, "supplier_id": None, "supplier": "", "note": "", "cur": "", "rate": ""}
        did, _items, sups = await db.stock_import_write(
            head, [{"key": "a", "name": "Dentstore", "active": 1, "idno": "", "phone": "", "email": "", "note": ""}], [], [])
        assert await db.stock_doc_undo(did, [], by="x", why="y", suppliers=sups)
        assert not await db.stock_supplier(sups[0])

    async def tooth():
        assert await db.set_tooth(pid, 16, "carie", "adâncă", "Dr. X")
        assert await db.set_tooth(pid, 16, "ok", "", "Dr. X")

    async def lab():
        lid = await db.lab_save({"name": "Lab", "phone": "", "email": "", "contact": "", "days": 5, "workdays": 1,
                                 "active": 1, "sort": 0})
        head = {c: None for c in db.lab._ORDER_COLS + db.lab._HEAD_COLS} | {
            "patient_id": pid, "doctor_id": "d2", "lab_id": lid, "lab": "Lab", "doctor": "Dr. X", "status": "trimis", "urgent": 0,
            "impression": "", "note": "", "stage": ""}
        await db.lab_order_create(head, [], {"kind": "trimis"})

    async def calendar():
        await db.gcal_source_put("ics", "Agenda", "x")
        await db.gcal_source_put("ics", "Agenda", "x")

    async def perio():
        await db.perio_new(pid, "Dr. X")

    async def erase():
        await db.anonymize_patient(pid)

    async def erase_all():
        await db.delete_patient_fully(await db.create_patient("manual:x9", "De Șters", "069100200"))

    return {"визит с новым именем": new_visit, "перенос": moved,
            "звонок": lambda: db.set_appt_call(got["aid"], "ok"),
            "статус": lambda: db.set_status(got["aid"], "cancelled", by="clinica"),
            "место и приглашение": offer, "заметка": lambda: db.add_note(eng.DOCTORS["d2"], at(15), "pauză", "d2"),
            "фиша": lambda: db.update_patient(pid, {**base, "name": "Rusu Ana", "phone": "0037369100200"}),
            "оплата": lambda: db.add_payment(pid, 100, "cash", ""), "зуб": tooth, "мост": bridge, "пародонт": perio,
            "лаборатория": lab, "календарь": calendar, "импорт": lambda: db.import_open("x.xlsx", 1),
            "регистр": lambda: db.san_item_save({"kind": "room", "name": "Cabinet"}),
            "техкарты": tehcards, "списание": lambda: db.stock_plan_consume(plan, [move]), "отмена импорта": undo_import,
            "обезличить": erase, "стереть": erase_all}


async def _beside(db, eng, base: pathlib.Path) -> dict:
    await db.init([])
    other = sqlite3.connect(str(base / "dental.db"), timeout=0, isolation_level=None, check_same_thread=False)
    other.execute("CREATE TABLE beside(n INTEGER)")
    desk = await _desk(db, eng)
    count = {"in": 0, "wait": 0}

    def poke() -> None:
        try:
            other.execute("INSERT INTO beside VALUES(1)")
            count["in"] += 1
        except sqlite3.OperationalError as e:
            # замок держит шаг транзакции стойки — второе соединение ждёт её конца; прочий отказ — находка
            if e.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                raise
            count["wait"] += 1

    unhook = _hook(db._CONN, poke)
    bad = {}
    stop = False

    async def reader() -> None:
        """Соседняя страница: читает всё время, пока стойка пишет."""
        while not stop:
            await db._fetch("SELECT key, value FROM schema_meta")

    readers = [asyncio.ensure_future(reader()) for _ in range(2)]
    for name, go in desk.items():
        try:
            await go()
        except Exception as e:  # noqa: BLE001 — отказ и есть ответ проверки
            bad[name] = f"{getattr(e, 'sqlite_errorname', '')} {e!r}"
            await db._CONN.rollback()
        if db._CONN.in_transaction:
            bad.setdefault(name, "осталась открытая транзакция")
            await db._CONN.rollback()
    stop = True
    for r in await asyncio.gather(*readers, return_exceptions=True):
        if r is not None:
            bad["чтение"] = repr(r)
    unhook()
    out = {"bad": bad, "n": len(desk), **count, "left": other.execute("SELECT COUNT(*) FROM beside").fetchone()[0]}
    other.close()
    return out


async def _jobs(db, eng, base: pathlib.Path) -> dict:
    """Сколько заданий потока у каждого помощника; что остаётся после отказа; кто подтверждает чужое."""
    await db.init([])
    con, raw = db._CONN, db._CONN._conn
    other = sqlite3.connect(str(base / "dental.db"), timeout=0, isolation_level=None)
    await con.executescript("CREATE TABLE t(x INTEGER UNIQUE);"
                            "CREATE TABLE kid(x INTEGER REFERENCES t(x) DEFERRABLE INITIALLY DEFERRED);")
    await db._execute("INSERT INTO t VALUES(1)")
    out: dict = {"jobs": {}}
    jobs = [0]

    def one() -> None:
        jobs[0] += 1

    def seen(x: int) -> bool:
        return other.execute("SELECT COUNT(*) FROM t WHERE x = ?", (x,)).fetchone()[0] > 0

    def enters() -> bool:
        """Второе соединение берёт замок записи сразу, без ожидания."""
        try:
            other.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            return False
        other.execute("ROLLBACK")
        return True

    async def refused(fn, sql: str, *args) -> bool:
        try:
            await fn(sql, *args)
        except db._SQ.IntegrityError:
            return True
        return False

    unhook = _hook(con, one)
    for fn, sql in ((db._fetch, "SELECT x FROM t"), (db._fetchval, "SELECT x FROM t"),
                    (db._execute, "UPDATE t SET x = x"), (db._insert, "INSERT INTO t VALUES(2)")):
        jobs[0] = 0
        await fn(sql)
        out["jobs"][fn.__name__] = jobs[0]
    unhook()

    out["insert"] = [await db._insert("INSERT INTO t VALUES(3)"), await db._fetchval("SELECT rowid FROM t WHERE x = 3")]
    out["none"] = [await db._fetchval("SELECT x FROM t WHERE x = 99"), await db._fetch("SELECT x FROM t WHERE x = 99")]

    out["own"] = {}
    for name, fn, sql in (("_execute", db._execute, "INSERT INTO t VALUES(1)"),
                          ("_insert", db._insert, "INSERT INTO t VALUES(1)"),
                          ("_fetchval", db._fetchval, "INSERT INTO t VALUES(1) RETURNING x"),
                          ("подтверждение", db._execute, "INSERT INTO kid VALUES(77)")):
        out["own"][name] = [await refused(fn, sql), raw.in_transaction, enters()]
        await con.rollback()

    # чужая открытая транзакция: отказ её не трогает, `_fetch` не подтверждает, `_execute` — подтверждает, как прежде
    await con.execute("BEGIN IMMEDIATE")
    await con.execute("INSERT INTO t VALUES(10)")
    out["foreign"] = [await refused(db._execute, "INSERT INTO t VALUES(1)"), raw.in_transaction]
    await db._fetch("SELECT x FROM t")
    out["foreign"] += [raw.in_transaction, seen(10)]
    await db._execute("INSERT INTO t VALUES(11)")
    out["foreign"] += [raw.in_transaction, seen(10), seen(11)]

    class Own:
        own_tx = True

        def __getattr__(self, name):
            return getattr(con, name)

    await con.execute("BEGIN IMMEDIATE")
    db._CONN = Own()
    await db._execute("INSERT INTO t VALUES(20)")
    new = await db._insert("INSERT INTO t VALUES(21)")
    inside = await db._fetchval("SELECT COUNT(*) FROM t WHERE x IN (20, 21)")
    out["own_tx"] = [inside, new > 0, await refused(db._insert, "INSERT INTO t VALUES(20)"), raw.in_transaction,
                     seen(20)]
    db._CONN = con
    await con.rollback()
    out["own_tx"] += [seen(20), seen(21)]

    # ожидание сняли, задание уже в потоке: оно доходит целиком и не бросает транзакцию открытой
    task = asyncio.ensure_future(db._execute("INSERT INTO t VALUES(30)"))
    await asyncio.sleep(0)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    await db._fetch("SELECT 1")
    out["cancelled"] = [raw.in_transaction, seen(30)]
    other.close()
    return out


def suite_beside(res: Result) -> None:
    """Второе соединение подтверждает своё после каждого задания базы: действия стойки не падают."""
    base = folder("beside")
    try:
        got = run_worker(__file__, "beside", base)
    finally:
        _rmtree_settled(base)
    if not res.ok("якорь: второе соединение вклинивалось и писало", got["in"] > 100 and got["n"] >= 20, got):
        return
    res.check("ни одного отказа и ни одной брошенной транзакции", got["bad"], {})
    res.check("всё, что второе соединение подтвердило, в базе", got["left"], got["in"])


def suite_jobs(res: Result) -> None:
    """Один запрос — одно задание; своя неудачная запись откатывается, чужая транзакция цела."""
    base = folder("jobs")
    try:
        got = run_worker(__file__, "jobs", base)
    finally:
        _rmtree_settled(base)
    res.check("запрос, выборка и подтверждение — одно задание", got["jobs"],
              {"_fetch": 1, "_fetchval": 1, "_execute": 1, "_insert": 1})
    res.check("_insert отдаёт номер своей строки", got["insert"][0], got["insert"][1])
    res.check("строк нет — None и пустой список", got["none"], [None, []])
    for name, state in got["own"].items():
        res.check(f"отказ ({name}): транзакция закрыта, второе соединение входит сразу", state, [True, False, True])
    res.check("отказ внутри чужой транзакции её не откатывает", got["foreign"][:2], [True, True])
    res.check("_fetch чужую транзакцию не подтверждает", got["foreign"][2:4], [True, False])
    res.check("_execute подтверждает, как прежде: чужое и своё в базе", got["foreign"][4:], [False, True, True])
    res.check("own_tx: внутри видно всё, снаружи ничего, отказ не закрыл транзакцию", got["own_tx"][:5],
              [2, True, True, True, False])
    res.check("own_tx: вызывающий откатил — не осталось ничего", got["own_tx"][5:], [False, False])
    res.check("ожидание сняли — запись дошла целиком, транзакция закрыта", got["cancelled"], [False, True])


def main(workers: dict) -> None:
    """Запуск рабочего: `<имя> <папка>`; корутина получает пакет db, движок и папку."""
    sys.path.insert(0, str(BOT))
    from app import db
    from app import engine as eng

    async def go() -> dict:
        try:
            return await workers[sys.argv[1]](db, eng, pathlib.Path(sys.argv[2]))
        finally:
            await db.close()
    print(json.dumps(asyncio.run(go()), ensure_ascii=False))


if __name__ == "__main__":
    main({"beside": _beside, "jobs": _jobs})
