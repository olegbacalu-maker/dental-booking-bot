"""Номер фиши в колонке `tel_key`: ведут триггеры, чинит каждый старт, поиск по индексу отдаёт прежние фиши."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import Result, _rmtree_settled  # noqa: E402
from test_db_conn import folder, main, run_worker  # noqa: E402

# одна семья разными записями, коды 373 и 40, `00`, без нуля, короткий, пустые, буквы и лишние знаки
PHONES = ("069100200", "+373 69 100 200", "0037369100200", "37369100200", "69100200", "+373 069 100 200", "0 69 100-200",
          "022778902", "22778902", "+37322778902", "+40 721 100 200", "0040721100200", "40721100200", "0721100200",
          "079", "112", "00", "000", "373", "+", "-", "", None, "abc", "  ", "069100200 / 079300400", "tel. 069 555 111",
          "٠٦٩١٠٠٢٠٠", "069100201")


def slow(phone_key, rows, want: str) -> list[int]:
    """Прежний поиск: перебор всех фиш, сверка номера в Python."""
    key = phone_key(want)
    return [i for i, p in rows if p is not None and phone_key(p) == key] if key else []


async def _all(db) -> list[tuple]:
    return [(r["id"], r["phone"]) for r in await db._fetch("SELECT id, phone FROM patients ORDER BY id")]


async def _wrong(db) -> list:
    """Фиши, чей `tel_key` не равен номеру; пустой номер — только NULL."""
    return [[r["id"], r["phone"], r["tel_key"]] for r in await db._fetch("SELECT id, phone, tel_key FROM patients")
            if r["tel_key"] != (db.phone_key(r["phone"]) or None)]


async def _found(db) -> dict:
    """Новый поиск против прежнего перебора на каждом номере: расхождения и сколько номеров нашлось."""
    rows, bad, hits = await _all(db), [], 0
    for want in PHONES:
        old, new = slow(db.phone_key, rows, want), await db._patient_ids_by_digits(want or "")
        hits += bool(new)
        if old != new:
            bad.append([want, old, new])
    keys = sorted({db.phone_key(p) for p in PHONES} - {""})
    got = await db.patients_by_phone_keys(keys)
    for k in keys:
        if sorted(r["id"] for r in got.get(k, [])) != slow(db.phone_key, rows, k):
            bad.append(["patients_by_phone_keys", k])
    return {"bad": bad, "hits": hits}


async def _rule(db, eng, base: pathlib.Path) -> dict:
    await db.init([])
    out = {}
    for i, p in enumerate(PHONES):
        await db._upsert_patient(f"a:{i}", f"Unu {i}", p, "ro", None)
        await db._execute("INSERT INTO patients(session_key, name, phone, created_at) VALUES(?, ?, ?, '2026-01-01')",
                          f"b:{i}", f"Doi {i}", p)
    out["insert"], out["insert_found"] = await _wrong(db), await _found(db)
    out["empty"] = await db._fetchval("SELECT COUNT(*) FROM patients WHERE tel_key = ''")
    out["none"] = await db._fetchval("SELECT COUNT(*) FROM patients WHERE tel_key IS NULL")

    # каждая фиша получает чужой номер — карточкой, повторным заведением и голым SQL
    ids = [r[0] for r in await _all(db)]
    shift = PHONES[5:] + PHONES[:5]
    for n, pid in enumerate(ids):
        p = shift[n // 2]
        if n % 2:
            await db.update_patient(pid, {**dict.fromkeys(db.PATIENT_FIELDS), "name": f"Trei {n}", "phone": p})
        elif n % 4:
            await db._upsert_patient(f"a:{n // 2}", f"Patru {n}", p, "ro", None)
        else:
            await db._execute("UPDATE patients SET phone = ? WHERE id = ?", p, pid)
    out["update"], out["update_found"] = await _wrong(db), await _found(db)

    # номер строки и число строк триггер не сбивает
    new = await db._insert("INSERT INTO patients(session_key, name, phone, created_at) VALUES('n', 'N', '069777888', 'x')")
    out["rowid"] = [new, await db._fetchval("SELECT id FROM patients WHERE session_key = 'n'")]
    out["rowcount"] = await db._execute("UPDATE patients SET phone = '069777889' WHERE session_key = 'n'")
    await db.anonymize_patient(new)
    out["erased"] = await db._fetchval("SELECT tel_key FROM patients WHERE id = ?", new)
    out["plan"] = [r["detail"] for r in await db._fetch(
        "EXPLAIN QUERY PLAN SELECT id FROM patients WHERE tel_key = ? ORDER BY id", "069100200")]

    # семья с одним номером: незаписанная заявка принадлежит тому, чьё имя в ней стоит
    fam = [await db._upsert_patient(f"f:{n}", n, p, "ro", None)
           for n, p in (("Rusu Ana", "069444555"), ("Rusu Ion", "+373 69 444 555"))]
    await db._execute("INSERT INTO cereri(id, nume, tel, tel_key, at, created_at) VALUES('c1', 'Rusu Ana', '069444555', "
                      "'069444555', '2026-12-24T08:00:00+00:00', '2026-12-24T08:00:00+00:00')")
    out["family"] = [[r["id"] for r in await db.cereri_of(pid)] for pid in fam]
    return out


async def _start(db, eng, base: pathlib.Path) -> dict:
    """Старт за стартом: что чинит, чего не трогает."""
    out = {}

    async def again() -> None:
        await db.close()
        await db.init([])

    async def mark() -> list:
        return [await db._fetchval("PRAGMA schema_version"), await _wrong(db),
                [r["sql"] for r in await db._fetch("SELECT sql FROM sqlite_master WHERE type = 'trigger' "
                                                   "AND name LIKE 'tr_patients_tel_%' ORDER BY name")]]

    await db.init([])
    for i, p in enumerate(PHONES):
        await db._upsert_patient(f"a:{i}", f"Unu {i}", p, "ro", None)
    clean = await mark()
    await again()
    out["quiet"] = await mark() == clean
    out["ddl"] = clean[2] == list(db.TEL_KEY_TRIGGERS.values())

    for name, sql in (
            ("ключ испорчен", ["UPDATE patients SET tel_key = 'x' WHERE id % 2"]),
            ("ключи пропали", ["UPDATE patients SET tel_key = NULL"]),
            ("триггеров нет, номер сменили", ["DROP TRIGGER tr_patients_tel_ins", "DROP TRIGGER tr_patients_tel_upd",
                                              "UPDATE patients SET phone = '079000111' WHERE id = 1"]),
            ("триггер прежнего вида", [
                "DROP TRIGGER tr_patients_tel_ins",
                "CREATE TRIGGER tr_patients_tel_ins AFTER INSERT ON patients BEGIN UPDATE patients SET tel_key = '?' "
                "WHERE id = NEW.id; END"])):
        for q in sql:
            await db._execute(q)
        await again()
        now = await mark()
        await db._execute("INSERT INTO patients(session_key, name, phone, created_at) VALUES(?, 'N', '22778902', 'x')", name)
        await db._execute("UPDATE patients SET phone = '+373 79 000 222' WHERE id = 2")
        out[name] = [now[1], now[2] == clean[2], await _wrong(db)]

    for q in ("DROP TRIGGER tr_patients_tel_ins", "UPDATE patients SET tel_key = NULL",
              "INSERT INTO patients(session_key, name, phone, created_at) VALUES('bad', 'N', CAST(x'30ff31' AS TEXT), 'x')"):
        await db._execute(q)
    await again()
    empty = await db._fetchval("SELECT tel_key IS NULL FROM patients WHERE session_key = 'bad'")
    await db._execute("DELETE FROM patients WHERE session_key = 'bad'")
    now = await mark()
    out["номер одной фиши испорчен"] = [now[1], now[2] == clean[2], [] if empty else ["ключ у испорченной"]]
    return out


async def _cut(db, eng, base: pathlib.Path) -> dict:
    """База схемы 18 с фишами; снимок файлов перед каждым оператором шага и заполнения — это обрыв; с каждого — старт."""
    f = base / "dental.db"
    side = [f, f.with_name("dental.db-wal")]
    await db.init([])
    for i, p in enumerate(PHONES):
        await db._upsert_patient(f"a:{i}", f"Unu {i}", p, "ro", None)
    for q in (*(f"DROP TRIGGER {t}" for t in db.TEL_KEY_TRIGGERS), "DROP INDEX ix_patients_tel",
              "ALTER TABLE patients DROP COLUMN tel_key", "UPDATE schema_meta SET value = '18' WHERE key = 'version'"):
        await db._execute(q)
    names = await db._fetch("SELECT id, name, phone FROM patients ORDER BY id")
    await db.close()

    snaps: list = []
    on = [True]

    def trace(sql: str) -> None:
        if on[0] and (snaps or "tel_key" in sql) and len(snaps) < 60:
            snaps.append([sql, [p.read_bytes() if p.exists() else None for p in side]])

    real = db.schema._sqlite_driver

    def driver(path: str):
        mod, opener = real(path)

        def opened():
            con = opener()
            con.set_trace_callback(trace)
            return con
        return mod, opened

    db.schema._sqlite_driver = driver
    await db.init([])
    on[0] = False
    await db.close()
    db.schema._sqlite_driver = real
    last = max(i for i, (sql, _) in enumerate(snaps) if "tel_key" in sql)
    out: dict = {"cuts": 0, "bad": [], "half": 0, "sql": [s[:60] for s, _ in snaps[:last + 4]]}
    for sql, data in snaps[:last + 4]:
        for p, raw in zip(side, data):
            p.unlink(missing_ok=True)
            if raw is not None:
                p.write_bytes(raw)
        f.with_name("dental.db-shm").unlink(missing_ok=True)
        mod, opener = real(str(f))
        con = opener()
        ver = con.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()[0]
        cols = {r[1] for r in con.execute("PRAGMA table_info(patients)")}
        if ver == str(db.SCHEMA_VERSION) and not con.execute("SELECT COUNT(*) FROM patients WHERE tel_key IS NOT NULL").fetchone()[0]:
            out["half"] += 1
        con.close()
        out["cuts"] += 1
        try:
            await db.init([])
            idx = await db._fetchval("SELECT COUNT(*) FROM sqlite_master WHERE name = 'ix_patients_tel'")
            trg = {r["name"]: r["sql"] for r in await db._fetch("SELECT name, sql FROM sqlite_master WHERE type = 'trigger'")}
            state = [await db.get_meta("version"), idx, trg == db.TEL_KEY_TRIGGERS, await _wrong(db), (await _found(db))["bad"],
                     await db._fetch("SELECT id, name, phone FROM patients ORDER BY id") == names]
        except Exception as e:  # noqa: BLE001 — старт, который не прошёл, и есть находка
            state = [repr(e)]
        await db.close()
        if state != [str(db.SCHEMA_VERSION), 1, True, [], [], True]:
            out["bad"].append([sql[:60], ver, "tel_key" in cols, state])
    return out


def suite_rule(res: Result) -> None:
    """Набор номеров всеми дверями: `tel_key` верен, новый поиск отдаёт те же фиши, что перебор."""
    base = folder("telkey")
    try:
        got = run_worker(__file__, "rule", base)
    finally:
        _rmtree_settled(base)
    res.ok("якорь: номера находятся, пустые есть", got["insert_found"]["hits"] > 12 and got["none"] > 8, f"{got}")
    for tag, what in (("insert", "заведённые фиши"), ("update", "номер сменили")):
        res.check(f"{what}: tel_key верен у всех", got[tag], [])
        res.check(f"{what}: поиск равен прежнему перебору", got[f"{tag}_found"]["bad"], [])
    res.check("пустой номер — NULL, строки '' нет", got["empty"], 0)
    res.check("номер новой строки триггер не сбивает", got["rowid"][0], got["rowid"][1])
    res.check("число изменённых строк — одна", got["rowcount"], 1)
    res.check("обезличенная фиша номера не держит", got["erased"], None)
    res.ok("поиск идёт по индексу", any("ix_patients_tel" in d for d in got["plan"]), f"{got['plan']}")
    res.check("семья с одним номером: заявка у того, чьё имя", got["family"], [["c1"], []])


def suite_start(res: Result) -> None:
    """Каждый старт сверяет ключи и триггеры; верную базу не трогает."""
    base = folder("telstart")
    try:
        got = run_worker(__file__, "start", base)
    finally:
        _rmtree_settled(base)
    res.check("обычный старт схему и ключи не трогает", got.pop("quiet"), True)
    res.check("триггеры лежат нашим текстом", got.pop("ddl"), True)
    for name, state in got.items():
        res.check(f"{name}: старт починил, дальше номер ведётся", state, [[], True, []])


def check_cut(res: Result, tag: str, base: pathlib.Path) -> None:
    """Обрыв перед каждым оператором шага 19 и заполнения на базе в `base`."""
    got = run_worker(__file__, "cut", base)
    res.ok(f"{tag}: якорь — обрывов много, среди них «версия записана, номеров нет»",
           got["cuts"] >= 10 and got["half"] >= 1, f"{got['cuts']} {got['half']} {got['sql']}")
    res.check(f"{tag}: с каждого обрыва старт доводит схему, номера и поиск", got["bad"], [])


if __name__ == "__main__":
    main({"rule": _rule, "start": _start, "cut": _cut})
