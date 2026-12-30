"""Миграции и backfill летописи на базе, какой она бывает у клиники; фикстуры — сырым sqlite3, это сторона теста."""
import json
import pathlib
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bot"))

from app import db as appdb  # noqa: E402 — только константы схем, не соединение

from harness import (BOT, TZ, Client, Clock, Result, Server, add_appt,  # noqa: E402
                     clinic_now, clinic_today, new_patient, _rmtree_settled, shell_signal)
from test_db_conn import folder  # noqa: E402
from test_tel_key import check_cut  # noqa: E402


def _slot(c: Client) -> str:
    """Баннер страховки слота журнала — сигнал `slot` оболочки React, проза сырой (`<b>`)."""
    return shell_signal(c.get("/admin").body, "slot")["html"]

# Предикат, который шаги 2–3 ставили ДО появления 'waiting': ровно так
# выглядят индексы у реальной клиники, чья база остановилась на версии 3.
_OLD_ACT = "('confirmed','arrived')"

# Предикат, к которому ведёт шаг 4. Литерал, а не appdb._ACT_SQL, намеренно:
# фикстура описывает состояние, которое у клиники БЫЛО, и уехать вслед за
# константой она не имеет права — иначе однажды опишет то, чего не бывало.
_WIDE_ACT = "('confirmed','waiting','arrived')"

_UQ = ("uq_doc_room_slot", "uq_patient_slot", "uq_docid_room_slot")

# Имена индексов врача до кабинета в ключе: такими они лежат в базе до шага 11.
_UQ_OLD = ("uq_doctor_slot", "uq_patient_slot", "uq_doctor_slot_id")

# Куда доезжает ЛЮБАЯ база — из константы, иначе каждый новый шаг краснил бы чужой набор;
# фикстуры, СТАВЯЩИЕ version='4', — числами: они описывают то, что у клиники БЫЛО.
_VER = str(appdb.SCHEMA_VERSION)

# Сколько символов обязано ОСТАВАТЬСЯ свободными в самой длинной строке
# летописи. Не косметика: строка, влезающая впритык, обрезается посреди слова от
# первой же правки формулировки — молча и навсегда. Двадцать — это примерно
# слово со знаками препинания, то есть цена одной обычной редактуры текста.
_EVENT_RESERVE = 20

_APPT_SQL = ("INSERT INTO appointments(patient_id, service, doctor, starts_at, "
             "status, source, created_at, doctor_id) "
             "VALUES(?, 'Consultație', ?, ?, ?, 'admin', "
             "'2026-01-10T08:05:00+00:00', ?)")


def _base_db(path: pathlib.Path) -> sqlite3.Connection:
    """Пустая база по СЕГОДНЯШНИМ схемам программы + колонка doctor_id
    (в проде её добавляет init через SQLITE_EXTRA_COLS)."""
    con = sqlite3.connect(str(path))
    con.executescript(appdb.SQLITE_SCHEMA)
    con.executescript(appdb.SQLITE_CARD_SCHEMA)
    con.execute("ALTER TABLE appointments ADD COLUMN doctor_id TEXT")
    # Таблицы календаря есть только шагом миграции, а старт их читает: база,
    # помеченная нынешней версией, без них не поднялась бы.
    for sql in appdb.GCAL_DDL:
        con.execute(sql)
    # заказы лаборатории — тоже только шагом; их читают стирание и выгрузка пациента
    for sql in appdb.LAB_DDL:
        con.execute(sql)
    # склад — тоже только шагом; журнал склада читают стирание и выгрузка пациента
    for sql in appdb.STOCK_DDL:
        con.execute(sql)
    # отправленное в календари врачей — тоже только шагом; его читает сверка вскоре после старта
    for sql in appdb.GDOC_DDL:
        con.execute(sql)
    # заявки пациентов — тоже только шагом; их читает стирание пациента
    for sql in appdb.CERERI_DDL:
        con.execute(sql)
    # номер пациента для поиска — тоже только шагом; его заполняет и ведёт каждый старт
    for sql in appdb.TEL_KEY_DDL:
        con.execute(sql)
    # журнал копии для телефонов — тоже только шагом; его состояние читает каждый старт
    for sql in appdb.COPIE_DDL:
        con.execute(sql)
    # поручения с телефонов — тоже только шагом; их читают стирание пациента и карточка дня
    for sql in appdb.PORUNCI_DDL:
        con.execute(sql)
    return con


def _index_sql(dbfile: pathlib.Path) -> dict[str, str]:
    con = sqlite3.connect(str(dbfile))
    try:
        rows = con.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='index' "
            "AND name LIKE 'uq_%'").fetchall()
        return {name: sql or "" for name, sql in rows}
    finally:
        con.close()


def _meta(dbfile: pathlib.Path, key: str):
    con = sqlite3.connect(str(dbfile))
    try:
        row = con.execute("SELECT value FROM schema_meta WHERE key = ?",
                          (key,)).fetchone()
        return row[0] if row else None
    finally:
        con.close()


def _activity(dbfile: pathlib.Path, kind: str) -> list[str]:
    con = sqlite3.connect(str(dbfile))
    try:
        return [r[0] for r in con.execute(
            "SELECT text FROM activity WHERE kind = ? ORDER BY id", (kind,))]
    finally:
        con.close()


def _blocked(dbfile: pathlib.Path, *args) -> bool:
    """Отбивает ли САМА база вторую запись в слот — поведение, а не текст индекса; запись откатывается."""
    con = sqlite3.connect(str(dbfile))
    try:
        con.execute(_APPT_SQL, args)
        return False
    except sqlite3.IntegrityError:
        return True
    finally:
        con.rollback()
        con.close()


# Подмену — в модуль-ВЛАДЕЛЕЦ имени: функции ищут соседей в СВОИХ глобалах, и
# переопределение в другом файле пакета не перекрыло бы ничего.
_SCHEMA_PY = "app/db/schema.py"         # MIGRATIONS
_SLOTS_PY = "app/db/slots.py"           # _slot_conflicts, _uq_index_state


def _patched_bot(work: pathlib.Path, patch: str, rel: str) -> pathlib.Path:
    """Копия дерева `bot\\` с дописанным в конец `rel` (модуль пакета db) кодом.

    Тот же приём, что в mutate.py, и по той же причине: настоящее дерево не
    трогается. Нужен там, где проверяемое поведение снаружи не вызвать —
    исполняется ли список шага миграции; что говорит программа, когда отказал не
    CREATE, а сам подсчёт конфликтов (подделать это данными нечем).
    """
    dst = work / "bot"
    shutil.copytree(BOT, dst, ignore=shutil.ignore_patterns("__pycache__"))
    f = dst / rel
    f.write_text(f.read_text(encoding="utf-8") + patch, encoding="utf-8")
    return dst


def _patients(con: sqlite3.Connection, *names: str) -> None:
    for i, name in enumerate(names, 1):
        con.execute("INSERT INTO patients(session_key, name, phone, created_at) "
                    "VALUES(?, ?, ?, '2026-01-10T08:00:00+00:00')",
                    (f"manual:6000000{i}", name, f"06000000{i}"))


def _v2_db(dbfile: pathlib.Path) -> sqlite3.Connection:
    """База клиники, застрявшей на ВЕРСИИ 2: индексы по имени врача и по
    пациенту уже узкие, а uq_doctor_slot_id ещё НЕТ — его кладёт шаг 3."""
    con = _base_db(dbfile)
    for name in _UQ_OLD:
        con.execute(f"DROP INDEX IF EXISTS {name}")
    con.execute(f"""CREATE UNIQUE INDEX uq_doctor_slot
        ON appointments(doctor, starts_at) WHERE status IN {_OLD_ACT}""")
    con.execute(f"""CREATE UNIQUE INDEX uq_patient_slot
        ON appointments(patient_id, starts_at) WHERE status IN {_OLD_ACT}""")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '2')")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
    return con


def _v0_db(dbfile: pathlib.Path) -> sqlite3.Connection:
    """База клиники СТАРШЕ v1.7.0: schema_meta пуста (версии нет вовсе), а
    слотовые индексы — те, что клала тогдашняя базовая схема: предикат
    `status='confirmed'`, ещё уже запасного, и без uq_doctor_slot_id (его завёл
    шаг 3). Пару confirmed+arrived такой индекс пропускал — в этом и дыра."""
    con = _base_db(dbfile)
    for name in _UQ_OLD:
        con.execute(f"DROP INDEX IF EXISTS {name}")
    con.execute("""CREATE UNIQUE INDEX uq_doctor_slot
        ON appointments(doctor, starts_at) WHERE status='confirmed'""")
    con.execute("""CREATE UNIQUE INDEX uq_patient_slot
        ON appointments(patient_id, starts_at) WHERE status='confirmed'""")
    return con


def _v1200_db(dbfile: pathlib.Path) -> sqlite3.Connection:
    """База от v1.20.0 с недоделанным шагом 4: два индекса уже ШИРОКИЕ (DDL вне транзакции), третьего нет, версия 3."""
    con = _base_db(dbfile)
    for name in _UQ_OLD:
        con.execute(f"DROP INDEX IF EXISTS {name}")
    con.execute(f"""CREATE UNIQUE INDEX uq_doctor_slot
        ON appointments(doctor, starts_at) WHERE status IN {_WIDE_ACT}""")
    con.execute(f"""CREATE UNIQUE INDEX uq_patient_slot
        ON appointments(patient_id, starts_at) WHERE status IN {_WIDE_ACT}""")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '3')")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
    return con


def _v3_db(dbfile: pathlib.Path) -> sqlite3.Connection:
    """База версии 3: uq-индексы со старым предикатом, летопись уже перенесена (эти наборы не про backfill)."""
    con = _base_db(dbfile)
    for name in ("uq_doctor_slot", "uq_patient_slot", "uq_doctor_slot_id"):
        con.execute(f"DROP INDEX IF EXISTS {name}")
    con.execute(f"""CREATE UNIQUE INDEX uq_doctor_slot
        ON appointments(doctor, starts_at) WHERE status IN {_OLD_ACT}""")
    con.execute(f"""CREATE UNIQUE INDEX uq_patient_slot
        ON appointments(patient_id, starts_at) WHERE status IN {_OLD_ACT}""")
    con.execute(f"""CREATE UNIQUE INDEX uq_doctor_slot_id
        ON appointments(doctor_id, starts_at)
        WHERE status IN {_OLD_ACT} AND doctor_id IS NOT NULL""")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '3')")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
    return con


def _room_idx(con: sqlite3.Connection, act: str) -> None:
    """Слотовые индексы под нынешними именами с предикатом `act` — база после шага 11.
    Текст свой, а не из `_uq_slot_sql`: фикстура за константой не уезжает."""
    for name in (*_UQ, *_UQ_OLD):
        con.execute(f"DROP INDEX IF EXISTS {name}")
    for coldef in ("room_id TEXT", "room TEXT NOT NULL DEFAULT ''"):
        try:
            con.execute(f"ALTER TABLE appointments ADD COLUMN {coldef}")
        except sqlite3.OperationalError:
            pass                                  # колонка уже есть
    con.execute(f"""CREATE UNIQUE INDEX uq_doc_room_slot
        ON appointments(doctor, COALESCE(room_id, ''), starts_at)
        WHERE status IN {act}""")
    con.execute(f"""CREATE UNIQUE INDEX uq_patient_slot
        ON appointments(patient_id, starts_at) WHERE status IN {act}""")
    con.execute(f"""CREATE UNIQUE INDEX uq_docid_room_slot
        ON appointments(doctor_id, COALESCE(room_id, ''), starts_at)
        WHERE status IN {act} AND doctor_id IS NOT NULL""")


def suite_v4(res: Result) -> None:
    """База версии 3 доезжает шагом 4: сторож «missing migration step» видит пропавшие шаги, но не лишние."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_"))
    try:
        dbfile = work / "dental.db"
        # индексы в том виде, в каком их оставили шаги 2–3 у клиники
        con = _v3_db(dbfile)
        # индексы пересоздаются НАД данными, а не над пустой таблицей
        con.execute("INSERT INTO patients(session_key, name, phone, created_at) "
                    "VALUES('manual:60000001', 'Ion Test', '060000001', "
                    "'2026-01-10T08:00:00+00:00')")
        con.execute("INSERT INTO appointments(patient_id, service, doctor, "
                    "starts_at, status, source, created_at, doctor_id) "
                    "VALUES(1, 'Consultație', 'Dr. Activ Doi', "
                    "'2026-01-12T07:00:00+00:00', 'confirmed', 'admin', "
                    "'2026-01-10T08:05:00+00:00', 'd2')")
        con.commit()
        con.close()

        with Server(dir_=work):
            pass                              # старт = init + _migrate

        con = sqlite3.connect(str(dbfile))
        ver = con.execute(
            "SELECT value FROM schema_meta WHERE key='version'").fetchone()[0]
        con.close()
        res.check(f"база с версии 3 домигрирована до {_VER}", ver, _VER)

        idx = _index_sql(dbfile)
        for name in ("uq_doc_room_slot", "uq_patient_slot", "uq_docid_room_slot"):
            res.ok(f"{name} покрывает 'waiting'", "waiting" in idx.get(name, ""),
                   f"предикат остался старым: {idx.get(name)!r}")
        # метка незавершённости на чистой базе не имеет права остаться: она
        # заставляет КАЖДЫЙ старт заново перекладывать индексы и держит баннер
        res.check("метки незавершённости нет", _meta(dbfile, "uq_waiting_pending"),
                  None)
        # метка ставится ДО работы: событие пишется, только если она досталась от прошлого
        # старта, иначе «защита восстановлена» легла бы у каждой клиники
        res.check("обычная миграция не пишет в летопись",
                  len(_activity(dbfile, "uq_guard")), 0)

        # идемпотентность: второй старт на уже домигрированной базе
        with Server(dir_=work):
            pass
        con = sqlite3.connect(str(dbfile))
        ver = con.execute(
            "SELECT value FROM schema_meta WHERE key='version'").fetchone()[0]
        con.close()
        res.check("повторный старт ничего не ломает (версия та же)", ver, _VER)
        idx = _index_sql(dbfile)
        res.ok("повторный старт не откатывает предикат",
               all("waiting" in idx.get(n, "")
                   for n in ("uq_doc_room_slot", "uq_patient_slot",
                             "uq_docid_room_slot")),
               f"индексы после рестарта: {idx!r}")
    finally:
        _rmtree_settled(work)


def _schema_cookie(dbfile: pathlib.Path) -> int:
    """Счётчик изменений схемы SQLite. Растёт на КАЖДОМ DDL — по нему видно,
    перекладывались индексы или нет, а по тексту индекса этого не узнать."""
    con = sqlite3.connect(str(dbfile))
    try:
        return int(con.execute("PRAGMA schema_version").fetchone()[0])
    finally:
        con.close()


def suite_v4_conflict(res: Result) -> None:
    """Двойная бронь под старым предикатом — у врача и у пациента: программа ОТКРЫВАЕТСЯ, баннер их различает."""
    # 09:00 и 10:00 Кишинёва: баннер называет час КЛИНИКИ, а в базе лежит UTC
    tz = ZoneInfo("Europe/Chisinau")
    doc_at = datetime(2026, 1, 12, 9, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")
    pat_at = datetime(2026, 1, 12, 10, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_cf_"))
    try:
        dbfile = work / "dental.db"
        con = _v3_db(dbfile)
        _patients(con, "Ion Test", "Maria Test")
        # двойная бронь у ВРАЧА: тот же врач и час, confirmed + waiting
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", doc_at, "confirmed", "d2"))
        con.execute(_APPT_SQL, (2, "Dr. Activ Doi", doc_at, "waiting", "d2"))
        # двойная бронь у ПАЦИЕНТА: один человек, один час, РАЗНЫЕ врачи —
        # у медиков часы при этом свободны, и совет «перенесите к другому» тут
        # не помогает вовсе
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", pat_at, "confirmed", "d2"))
        con.execute(_APPT_SQL, (1, "Dr. Activ Trei", pat_at, "waiting", "d3"))
        con.commit()
        con.close()

        with Server(dir_=work) as s:
            # сам факт входа в блок и есть главная проверка: иначе Server бросил бы
            # «не ответил на /health»
            res.ok("программа стартует, несмотря на конфликт", True)
            body = _slot(Client(s.url).login())

        res.check(f"версия схемы всё равно поднята до {_VER}",
                  _meta(dbfile, "version"), _VER)
        res.check("метка незавершённости стоит",
                  _meta(dbfile, "uq_waiting_pending") is not None, True)

        idx = _index_sql(dbfile)
        for name in _UQ:
            sql = idx.get(name, "")
            res.ok(f"{name} существует с прежним, узким предикатом",
                   "confirmed" in sql and "waiting" not in sql,
                   f"защита слабее прежней или её нет: {sql!r}")

        res.ok("конфликт врача назван врачом",
               "<b>Medic:</b> Dr. Activ Doi · 12.01.2026 09:00 · 2 programări"
               in body,
               "директор не видит, ЧТО разводить; в ответе нет ни имени врача, "
               "ни часа (UTC был бы 07:00), либо не сказано, что это медик")
        res.ok("конфликт пациента назван пациентом",
               "<b>Pacient:</b> Ion Test · 12.01.2026 10:00 · 2 programări"
               in body,
               "имя пациента стоит в одном списке с врачами без признака — "
               "директор пойдёт искать несуществующего медика")
        res.ok("пациенту советуют менять ЧАС, а не врача",
               "schimbați <b>ora</b>" in body
               and "mutarea la alt medic nu ajută" in body,
               "совет «перенесите одну из записей» для конфликта пациента "
               "неверен: та же пара «пациент + час» остаётся")
        res.ok("баннер не обещает того, чего не проверял",
               "toate cele 3 verificări sunt în evidență (verificat)" in body,
               "текст утверждает целость прежней защиты, не спросив базу")

        # ---- ПОВЕДЕНИЕ узкой страховки, а не текст её предиката ----
        # сверка SQL была бы зелёной на индексе, который ничего не стережёт
        con = sqlite3.connect(str(dbfile))
        try:
            blocked = False
            try:
                con.execute(_APPT_SQL,
                            (1, "Dr. Altul", doc_at, "confirmed", "dX"))
            except sqlite3.IntegrityError:
                blocked = True
            res.ok("под узкой страховкой двойная бронь отбивается базой",
                   blocked,
                   "второй активный визит того же пациента на тот же час "
                   "прошёл — индекс есть, а защиты нет")
            # обратная сторона той же узости, и она ИЗВЕСТНА: 'waiting' в
            # предикат не входит, пока клиника не развела часы. Проверка стоит
            # здесь, чтобы «узкая» не превратилась однажды в «никакую» молча.
            passed = True
            try:
                con.execute(_APPT_SQL,
                            (2, "Dr. Activ Doi", doc_at, "waiting", "d2"))
            except sqlite3.IntegrityError:
                passed = False
            res.ok("узкая страховка именно узкая: waiting ещё вне предиката",
                   passed, "предикат оказался шире заявленного")
        finally:
            con.rollback()
            con.close()

        events = _activity(dbfile, "uq_guard")
        res.check("вмешательство описано в летописи один раз", len(events), 1)

        # ---- перезапуск: ни лишних строк в ленте, ни лишней перекладки ----
        cookie = _schema_cookie(dbfile)
        with Server(dir_=work):
            pass
        res.check("перезапуск не плодит строки в летописи",
                  len(_activity(dbfile, "uq_guard")), 1)
        res.check("перезапуск не перекладывает уже правильные индексы",
                  _schema_cookie(dbfile), cookie)

        # клиника развела записи руками — лишние визиты убраны
        con = sqlite3.connect(str(dbfile))
        con.execute("DELETE FROM appointments WHERE status = 'waiting'")
        con.commit()
        con.close()

        with Server(dir_=work) as s:
            body = _slot(Client(s.url).login())
        idx = _index_sql(dbfile)
        res.ok("после разведения индексы стали широкими",
               all("waiting" in idx.get(n, "") for n in _UQ),
               f"страховка так и осталась узкой: {idx!r}")
        res.check("метка снялась сама",
                  _meta(dbfile, "uq_waiting_pending"), None)
        res.ok("баннер исчез", "Dr. Activ Doi · 12.01.2026 09:00" not in body,
               "предупреждение висит после того, как разводить нечего")
        events = _activity(dbfile, "uq_guard")
        res.check("возврат защиты записан в летопись", len(events), 2)
        # пара к suite_uq_cleared_no_conflict: здесь двойные часы БЫЛИ и их развели —
        # разъединение двух событий не имеет права стереть верную половину
        res.check("летопись называет то, что случилось: часы развели",
                  events[1] if len(events) > 1 else "", appdb.UQ_CLEARED_TEXT)
    finally:
        _rmtree_settled(work)


def suite_v2_conflict(res: Result) -> None:
    """База версии 2 с переименованным врачом: пара мешает одному индексу из трёх — ступень у каждого своя."""
    local = datetime(2026, 1, 13, 9, 0, tzinfo=ZoneInfo("Europe/Chisinau"))
    starts = local.astimezone(timezone.utc).isoformat(timespec="seconds")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_v2_"))
    try:
        dbfile = work / "dental.db"
        con = _v2_db(dbfile)
        _patients(con, "Ion Test", "Maria Test", "Vasile Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", starts, "confirmed", "d2"))
        con.execute(_APPT_SQL, (2, "Dr. Doi Redenumit", starts, "waiting", "d2"))
        con.commit()
        con.close()

        with Server(dir_=work) as s:
            res.ok("клиника с версии 2 стартует, несмотря на конфликт", True)
            body = _slot(Client(s.url).login())

        res.check(f"версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)
        idx = _index_sql(dbfile)
        for name in ("uq_doc_room_slot", "uq_patient_slot"):
            sql = idx.get(name, "")
            res.ok(f"{name} лёг ШИРОКИМ: конфликт был не у него",
                   "waiting" in sql,
                   f"ступень опущена всем троим ради одного: {sql!r}")
        sql = idx.get("uq_docid_room_slot", "")
        res.ok("uq_docid_room_slot лёг узким: под широким он не ложится",
               "confirmed" in sql and "waiting" not in sql,
               f"защиты нет или она шире данных: {sql!r}")
        # и то же поведением: индекс, который ничего не стережёт, по тексту
        # неотличим от рабочего
        res.ok("широкая защита врача действительно работает",
               _blocked(dbfile, 3, "Dr. Doi Redenumit", starts, "waiting", "dX"),
               "предикат по имени врача шире только на бумаге")
        res.ok("широкая защита пациента действительно работает",
               _blocked(dbfile, 2, "Dr. Cineva", starts, "waiting", "dZ"),
               "предикат по пациенту шире только на бумаге")
        res.ok("директору названы врач и час",
               "<b>Medic:</b> Dr. Activ Doi · 13.01.2026 09:00" in body,
               "баннер не назвал переименованного врача")
    finally:
        _rmtree_settled(work)


def suite_v0_conflict(res: Result) -> None:
    """База старше v1.7.0, конфликт под ОБЕИМИ ступенями: защита, что БЫЛА, остаётся; директору — что развести."""
    tz = ZoneInfo("Europe/Chisinau")
    at = datetime(2026, 1, 16, 9, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_v0_"))
    try:
        dbfile = work / "dental.db"
        con = _v0_db(dbfile)
        _patients(con, "Ion Test", "Maria Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.execute(_APPT_SQL, (2, "Dr. Activ Doi", at, "arrived", "d2"))
        con.commit()
        con.close()

        # ЗАМЕР ДО: слот врача и слот пациента база стережёт сама
        res.ok("до обновления: занятый час врача отбит базой",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "d2"),
               "фикстура не воспроизводит рабочую защиту — набор ничего не мерит")
        res.ok("до обновления: занятый час пациента отбит базой",
               _blocked(dbfile, 1, "Dr. Altul", at, "confirmed", "dX"),
               "фикстура не воспроизводит рабочую защиту — набор ничего не мерит")

        with Server(dir_=work) as s:
            res.ok("доверсионная база стартует", True)
            body = _slot(Client(s.url).login())

        res.check(f"версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)

        # ЗАМЕР ПОСЛЕ: то же самое, тем же способом
        res.ok("обновление НЕ сняло защиту врача",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "d2"),
               "работавший индекс снесён, а новый не лёг: у клиники двойная "
               "бронь теперь проходит молча, и так будет при каждом старте")
        res.ok("обновление НЕ сняло защиту пациента",
               _blocked(dbfile, 1, "Dr. Altul", at, "confirmed", "dX"),
               "тот же слом на индексе пациента")
        idx = _index_sql(dbfile)
        res.ok("прежние индексы на месте",
               "uq_doctor_slot" in idx and "uq_patient_slot" in idx,
               f"DROP сделан до того, как выяснилось, что CREATE не ляжет: {idx!r}")

        res.check("метка незавершённости стоит",
                  _meta(dbfile, "uq_waiting_pending") is not None, True)
        res.ok("баннер говорит, что защита не полная",
               "nu este completă" in body,
               "директор не предупреждён, что часть проверок отсутствует")
        res.ok("в состоянии broken директору сказано, ЧТО делать",
               "La <b>medic</b>: mutați" in body,
               "совет собирается только в ветке narrow: директор видит список "
               "конфликтных часов и ни слова о том, как их развести")
        res.ok("конфликтный час назван",
               "<b>Medic:</b> Dr. Activ Doi · 16.01.2026 09:00" in body,
               "разводить нечего — список пуст или час не в поясе клиники")
        # «защиты нет» здесь было бы неправдой, измеренной выше: обе прежние
        # проверки на месте и отбивают двойную запись
        events = _activity(dbfile, "uq_guard")
        res.ok("летопись не объявляет защиту отсутствующей",
               events and "nu este activă" not in events[0],
               f"замер показал работающую защиту, а записано обратное: {events!r}")
        res.ok("летопись называет, чего именно не хватает",
               events and "aceeași oră la medicul redenumit" in events[0],
               f"строка не описывает проверенное: {events!r}")

        # клиника развела записи руками — лишний визит убран
        con = sqlite3.connect(str(dbfile))
        con.execute("DELETE FROM appointments WHERE status = 'arrived'")
        con.commit()
        con.close()
        with Server(dir_=work):
            pass
        idx = _index_sql(dbfile)
        res.ok("после разведения легла полная защита",
               all("waiting" in idx.get(n, "") for n in _UQ),
               f"страховка не встала сама: {idx!r}")
        res.check("метка снялась", _meta(dbfile, "uq_waiting_pending"), None)
    finally:
        _rmtree_settled(work)


def suite_from_1200(res: Result) -> None:
    """От 1.20.0 (два ШИРОКИХ, третьего нет): обновление не УМЕНЬШАЕТ работавшую защиту — «отбито» остаётся «отбито»."""
    tz = ZoneInfo("Europe/Chisinau")
    at = datetime(2026, 1, 19, 9, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_1200_"))
    try:
        dbfile = work / "dental.db"
        con = _v1200_db(dbfile)
        _patients(con, "Ion Test", "Maria Test", "Vasile Test")
        # переименованный врач: один doctor_id, два разных имени, один час.
        # Широким индексам по ИМЕНИ и по ПАЦИЕНТУ эта пара не мешает — они и
        # легли; мешает она только индексу по doctor_id, которого в базе нет.
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.execute(_APPT_SQL, (2, "Dr. Doi Redenumit", at, "waiting", "d2"))
        con.commit()
        con.close()

        # ЗАМЕР ДО: обе широкие проверки работают, и работают ИМЕННО по waiting
        doc_dup = (3, "Dr. Doi Redenumit", at, "waiting", "dX")
        pat_dup = (2, "Dr. Cineva", at, "waiting", "dZ")
        res.ok("до обновления: широкая защита врача работает",
               _blocked(dbfile, *doc_dup),
               "фикстура не воспроизводит состояние после 1.20.0 — набор "
               "ничего не мерит")
        res.ok("до обновления: широкая защита пациента работает",
               _blocked(dbfile, *pat_dup),
               "фикстура не воспроизводит состояние после 1.20.0 — набор "
               "ничего не мерит")

        with Server(dir_=work) as s:
            res.ok("база от 1.20.0 стартует", True)
            body = _slot(Client(s.url).login())

        res.check(f"версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)

        # ЗАМЕР ПОСЛЕ: тем же способом, теми же вставками
        res.ok("обновление НЕ сузило защиту врача", _blocked(dbfile, *doc_dup),
               "работавший ШИРОКИЙ индекс заменён на узкий: waiting-визит снова "
               "вне страховки, и сделали это мы сами")
        res.ok("обновление НЕ сузило защиту пациента",
               _blocked(dbfile, *pat_dup),
               "тот же слом на индексе пациента: конфликт был у соседа, а "
               "ступень опустили всем троим")
        idx = _index_sql(dbfile)
        res.ok("широкие индексы остались широкими",
               "waiting" in idx.get("uq_doc_room_slot", "")
               and "waiting" in idx.get("uq_patient_slot", ""),
               f"предикат сузился: {idx!r}")
        res.ok("третий индекс лёг тем, чем смог — узким",
               "confirmed" in idx.get("uq_docid_room_slot", "")
               and "waiting" not in idx.get("uq_docid_room_slot", ""),
               f"недостающая проверка не появилась вовсе: {idx!r}")
        res.ok("третья проверка не просто существует, а стережёт",
               _blocked(dbfile, 3, "Dr. Oarecare", at, "confirmed", "d2"),
               "индекс по doctor_id есть, а двойную запись к тому же врачу "
               "под другим именем пропускает")

        # ---- что читает директор ----
        res.check("метка незавершённости стоит",
                  _meta(dbfile, "uq_waiting_pending") is not None, True)
        res.ok("баннер не объявляет проверки пропавшими",
               "nu este completă" not in body,
               "все три проверки в базе есть, а директору сказано, что чего-то "
               "не хватает — он пойдёт в поддержку вместо того, чтобы развести час")
        res.ok("баннер называет час, который надо развести",
               "<b>Medic:</b> Dr. Activ Doi · 19.01.2026 09:00" in body,
               "директор не видит, ЧТО разводить")
        events = _activity(dbfile, "uq_guard")
        res.check("вмешательство описано в летописи один раз", len(events), 1)
        res.ok("летопись не объявляет защиту отсутствующей",
               events and "suport tehnic" not in events[0],
               f"строка хранится готовой и навсегда: {events!r}")

        # клиника развела час — полная защита встаёт сама
        con = sqlite3.connect(str(dbfile))
        con.execute("DELETE FROM appointments WHERE status = 'waiting'")
        con.commit()
        con.close()
        with Server(dir_=work):
            pass
        idx = _index_sql(dbfile)
        res.ok("после разведения легли все три широких",
               all("waiting" in idx.get(n, "") for n in _UQ),
               f"страховка не встала сама: {idx!r}")
        res.check("метка снялась", _meta(dbfile, "uq_waiting_pending"), None)
    finally:
        _rmtree_settled(work)


def suite_selfheal_narrow(res: Result) -> None:
    """Самолечение расширило УЗКИЕ индексы — и сказало об этом правду.

    Ветка та же, что у `suite_selfheal` (метки нет, состояние читается на
    старте), но событие ДРУГОЕ: ничего не пропадало, проверки стояли и
    работали — просто предикат был уже ожидаемого. Одна строка на два события
    всегда врёт про одно из них, а летопись хранит её ГОТОВОЙ и навсегда:
    директор читает «проверки отсутствовали» про базу, которая всё это время
    была под защитой.
    """
    tz = ZoneInfo("Europe/Chisinau")
    at = datetime(2026, 1, 20, 9, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_heal_n_"))
    try:
        dbfile = work / "dental.db"
        con = _v3_db(dbfile)
        _room_idx(con, _OLD_ACT)                # три УЗКИХ индекса
        con.execute("UPDATE schema_meta SET value=? WHERE key='version'", (_VER,))
        _patients(con, "Ion Test", "Maria Test", "Vasile Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.commit()
        con.close()

        res.ok("до старта узкая защита РАБОТАЕТ",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "dX"),
               "фикстура собрана неверно: индексов нет, и это уже другой случай")
        res.ok("до старта waiting вне защиты — это и есть узость",
               not _blocked(dbfile, 2, "Dr. Activ Doi", at, "waiting", "dX"),
               "предикат оказался шире заявленного, расширять нечего")

        with Server(dir_=work):
            pass

        res.ok("старт расширил защиту",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "waiting", "dX"),
               "версия схемы нынешняя, метки нет — и предикат никто не сверил")
        events = _activity(dbfile, "uq_guard")
        res.check("расширение отмечено в летописи один раз", len(events), 1)
        res.ok("летопись НЕ говорит, что проверки пропадали",
               events and "lipseau" not in events[0],
               f"проверки стояли и работали, а записано обратное: {events!r}")
        res.ok("летопись называет то, что было: предикат был уже",
               events and "mai restrânse" in events[0],
               f"событие не описано вовсе: {events!r}")

        with Server(dir_=work):
            pass
        res.check("исправная база строк в летопись не добавляет",
                  len(_activity(dbfile, "uq_guard")), 1)
    finally:
        _rmtree_settled(work)


def suite_selfheal(res: Result) -> None:
    """База нынешней версии БЕЗ слотовых индексов и БЕЗ метки.

    Пока `CREATE UNIQUE INDEX IF NOT EXISTS` стоял в базовой схеме, у страховки
    было самолечение: пропавший индекс возвращался при каждом старте. У
    единственного владельца его нет, и такая база стартовала бы молча — ни
    баннера, ни метки, ни строки в летописи, а слот не стережёт никто.
    Внутреннего пути в это состояние нет (метка ставится ДО работы), поэтому
    триггер внешний: ручная правка sqlite, подмена файла, чужая копия.
    """
    tz = ZoneInfo("Europe/Chisinau")
    at = datetime(2026, 1, 17, 9, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_heal_"))
    try:
        dbfile = work / "dental.db"
        con = _base_db(dbfile)                 # базовая схема слотовых uq не кладёт
        _patients(con, "Ion Test", "Maria Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.execute("INSERT INTO schema_meta(key, value) VALUES('version', ?)", (_VER,))
        con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
        con.commit()
        con.close()
        res.ok("до старта база слот не стережёт",
               not _blocked(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "d2"),
               "фикстура собрана неверно: индексы на месте, лечить нечего")

        with Server(dir_=work) as s:
            body = _slot(Client(s.url).login())

        res.ok("старт восстановил защиту слота",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "d2"),
               "версия схемы нынешняя, метки нет — и состояние индексов никто не "
               "спросил: картотека работает день без страховки слота")
        idx = _index_sql(dbfile)
        res.ok("легли все три индекса, широкие",
               all("waiting" in idx.get(n, "") for n in _UQ),
               f"восстановлено не всё: {idx!r}")
        res.check("метки после починки не остаётся",
                  _meta(dbfile, "uq_waiting_pending"), None)
        res.ok("баннера нет: чинить директору нечего",
               "nu este completă" not in body and "nu a putut fi extinsă" not in body,
               "директору показано предупреждение о том, что уже исправлено")
        events = _activity(dbfile, "uq_guard")
        res.check("пропажа отмечена в летописи", len(events), 1)
        # вторая половина пары — в suite_selfheal_narrow: порознь обе зелены на ОДНОЙ
        # строке на два события, а врёт она ровно про одно
        res.ok("летопись говорит именно о пропаже",
               events and "lipseau" in events[0],
               f"событие названо не тем, чем было: {events!r}")

        with Server(dir_=work):
            pass
        res.check("исправная база строк в летопись не добавляет",
                  len(_activity(dbfile, "uq_guard")), 1)
    finally:
        _rmtree_settled(work)


def suite_step4_list(res: Result) -> None:
    """Список шага 4 исполняется, а не только объявлен.

    Шаг 4 уходит в защищённый путь (_slot_guard_apply), и пока его список при
    этом не читался, он был МЁРТВЫМ: дописанный туда через месяц оператор —
    естественное место, «шаг 4 про индексы, добавлю сюда ещё один» — молча не
    выполнился бы, а версия схемы записалась бы как выполненная. Повторить его
    после этого нечем: цикл идёт range(have+1, …).
    """
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_step4_"))
    try:
        bot = _patched_bot(work, "\n# тест: оператор, дописанный в шаг 4\n"
                                 "_MUT = \"CREATE TABLE step4_mark(x INTEGER)\"\n"
                                 "MIGRATIONS[4].append(_MUT)\n",
                                 _SCHEMA_PY)
        data = work / "data"
        data.mkdir()
        with Server(dir_=data, bot=bot):
            pass                              # чистая установка: 0 → 4

        dbfile = data / "dental.db"
        res.check(f"версия схемы {_VER}", _meta(dbfile, "version"), _VER)
        con = sqlite3.connect(str(dbfile))
        try:
            got = con.execute("SELECT count(*) FROM sqlite_master "
                              "WHERE type='table' AND name='step4_mark'"
                              ).fetchone()[0]
        finally:
            con.close()
        res.ok("оператор, дописанный в шаг 4, выполнен", got == 1,
               "список шага 4 никто не исполняет: операция пропущена молча, а "
               "версия схемы говорит, что шаг сделан")
    finally:
        _rmtree_settled(work)


def suite_slot_guard_no_data(res: Result) -> None:
    """Отказал сам подсчёт конфликтов (правкой копии дерева — данными не подделать): тексты не выдумывают «0 ore»."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_nodata_"))
    try:
        bot = _patched_bot(work, "\n# тест: подсчёт конфликтов отказал\n"
                                 "async def _slot_conflicts(act_sql=_ACT_SQL):\n"
                                 "    raise RuntimeError('нет ответа')\n",
                                 _SLOTS_PY)
        data = work / "data"
        data.mkdir()
        dbfile = data / "dental.db"
        con = _v3_db(dbfile)
        _patients(con, "Ion Test")
        con.commit()
        con.close()

        with Server(dir_=data, bot=bot) as s:
            res.ok("отказ подсчёта не роняет старт", True)
            body = _slot(Client(s.url).login())

        idx = _index_sql(dbfile)
        res.ok("прежние узкие индексы остались на месте",
               all(n in idx and "waiting" not in idx[n] for n in _UQ_OLD),
               f"подделка отказа не сработала, набор ничего не проверяет: {idx!r}")
        res.ok("баннер не выдумывает конфликтных часов",
               "există ore cu mai multe programări active" not in body,
               "директору названа причина, которой код не нашёл: он пойдёт "
               "искать часы с двойной записью, а их нет")
        res.ok("баннер называет то, что есть", "operația nu s-a încheiat" in body,
               "причина не названа вовсе")
        events = _activity(dbfile, "uq_guard")
        res.check("вмешательство описано в летописи один раз", len(events), 1)
        res.ok("в летописи не осталось «0 ore»",
               events and "0 ore" not in events[0],
               f"строка хранится готовой и навсегда: {events!r}")
    finally:
        _rmtree_settled(work)


def suite_uq_apply_fails(res: Result) -> None:
    """Раскладка индексов ОТКАЗАЛА — что читает директор.

    Отказ подделан самым дешёвым способом, какой даёт SQLite: в базе лежит
    ТАБЛИЦА с именем одного из индексов, и `CREATE UNIQUE INDEX` на неё падает.
    Программе это неотличимо от настоящей причины (диск полон, база залочена,
    процесс убит в окне), а проверяется ровно то, что важно: баннер не имеет
    права утверждать, что защита цела, не спросив базу. У SQLite DDL идёт вне
    транзакции, поэтому упавший CREATE после DROP оставляет картотеку БЕЗ
    индексов — и в этот день двойная запись проходит молча.
    """
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_fail_"))
    try:
        dbfile = work / "dental.db"
        con = _v3_db(dbfile)
        con.execute("DROP INDEX uq_doctor_slot_id")
        con.execute("CREATE TABLE uq_docid_room_slot(x)")
        _patients(con, "Ion Test")
        con.commit()
        con.close()

        with Server(dir_=work) as s:
            res.ok("отказ раскладки не роняет старт", True)
            body = _slot(Client(s.url).login())

        idx = _index_sql(dbfile)
        res.ok("индексы действительно легли не все", len(idx) < 3,
               f"подделка отказа не сработала, набор ничего не проверяет: {idx!r}")
        res.ok("баннер НЕ утверждает, что защита цела",
               "rămas activă" not in body and "rămâne activă" not in body,
               "директору обещана прежняя защита, которой в базе нет")
        res.ok("баннер говорит о неполной защите и зовёт чинить сегодня",
               "nu este completă" in body and "contactați suportul astăzi" in body,
               "отказ раскладки прошёл как обычное предупреждение")
        # ровно столько, сколько проверено: два индекса из трёх легли и работают, а
        # строка летописи хранится готовой навсегда
        res.ok("баннер называет, какой проверки не хватает",
               "aceeași oră la medicul redenumit" in body,
               "директору сказано «чего-то не хватает» без единого имени: "
               "проверить это ему нечем")
        res.ok("баннер не объявляет отсутствующими все проверки",
               "niciuna dintre cele 3" not in body,
               "две проверки из трёх стоят и работают, а сказано обратное")
        res.check("метка незавершённости стоит",
                  _meta(dbfile, "uq_waiting_pending") is not None, True)
        events = _activity(dbfile, "uq_guard")
        res.check("отказ описан в летописи один раз", len(events), 1)
        res.ok("летопись НЕ объявляет защиту отсутствующей",
               events and "nu este activă" not in events[0],
               f"два индекса из трёх работают, а записано, что защиты нет: "
               f"{events!r}")
        # формулировка считает НЕДОСТАЮЩИЕ, а не оставшиеся: так короче — у колонки
        # летописи потолок (suite_uq_all_gone)
        res.ok("летопись называет, скольких проверок нет и какой именно",
               events and f"din {appdb.UQ_SLOT_COUNT}" in events[0]
               and "lipsește una" in events[0]
               and "aceeași oră la medicul redenumit" in events[0],
               f"строка не описывает проверенное: {events!r}")

        with Server(dir_=work):
            pass
        res.check("перезапуск не плодит строки об отказе",
                  len(_activity(dbfile, "uq_guard")), 1)
        res.check("метка держится до починки",
                  _meta(dbfile, "uq_waiting_pending") is not None, True)
    finally:
        _rmtree_settled(work)

    # ---- отказ на ПЕРВОМ индексе: он не имеет права уносить соседей ----
    # DDL в SQLite идёт вне транзакции. Пока раскладка шла «сначала все три
    # DROP, потом три CREATE», первая же неудача оставляла картотеку вообще без
    # защиты слота — хотя два индекса из трёх легли бы без вопросов.
    tz = ZoneInfo("Europe/Chisinau")
    at = datetime(2026, 1, 18, 9, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_fail1_"))
    try:
        dbfile = work / "dental.db"
        con = _v3_db(dbfile)
        con.execute("DROP INDEX uq_doctor_slot")
        con.execute("CREATE TABLE uq_doc_room_slot(x)")   # тот же способ подделки
        _patients(con, "Ion Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.commit()
        con.close()

        with Server(dir_=work):
            res.ok("отказ на первом индексе не роняет старт", True)

        idx = _index_sql(dbfile)
        res.ok("индексы, которых отказ не касался, остались",
               "uq_patient_slot" in idx and "uq_docid_room_slot" in idx,
               f"снесены все три ради одного, который не лёг: {idx!r}")
        res.ok("уцелевшая защита работает",
               _blocked(dbfile, 1, "Dr. Altul", at, "confirmed", "dX"),
               "второй визит того же пациента на тот же час прошёл — "
               "картотека осталась без страховки, которой отказ не касался")
    finally:
        _rmtree_settled(work)


def suite_uq_event_len(res: Result) -> None:
    """Строки летописи про страховку — во ВСЕХ состояниях чистой функцией — короче потолка `EVENT_TEXT_MAX` с запасом."""
    names = list(appdb._UQ_SLOT)
    cases: list[tuple[str, str]] = []
    for n in range(1, len(names) + 1):
        for i in range(len(names) - n + 1):
            gone = names[i:i + n]
            cases.append((f"broken {len(gone)}/{len(names)}",
                          appdb.uq_event_text(appdb.UQ_BROKEN, gone, 0)))
    cases.append(("broken все", appdb.uq_event_text(appdb.UQ_BROKEN, names, 3)))
    cases.append(("unknown", appdb.uq_event_text(appdb.UQ_UNKNOWN, [], 0)))
    for n in (0, 1, 2, 12, 999):
        cases.append((f"narrow rows={n}",
                      appdb.uq_event_text(appdb.UQ_NARROW, [], n)))
    # готовые строки — ПЕРЕБОРОМ модуля: список руками отстал бы молча; перебор
    # обязан что-то найти, иначе правило сторожит пустоту
    named = 0
    for name in sorted(dir(appdb)):
        if not (name.startswith("UQ_") and name.endswith("_TEXT")):
            continue
        val = getattr(appdb, name)
        if isinstance(val, str):
            cases.append((name, val))
            named += 1
        elif isinstance(val, dict):
            for key, text in val.items():
                if isinstance(text, str):
                    cases.append((f"{name}[{key}]", text))
                    named += 1
    res.ok("готовые строки найдены перебором", named >= 4,
           f"константы UQ_*_TEXT не нашлись ({named}) — набор мерил бы только "
           f"собранные строки, а в летопись уезжают и эти")

    limit = appdb.EVENT_TEXT_MAX
    long = [(what, len(t)) for what, t in cases if len(t) > limit]
    res.ok("ни одна строка не длиннее потолка летописи", not long,
           f"потолок {limit}, обрезка идёт посреди слова и навсегда: {long!r}")
    # не «влезла», а «с запасом»: ушёл запас — сокращать формулировку, а не поднимать
    # потолок (в колонке уже лежат строки старых клиник)
    worst, worst_len = max(cases, key=lambda c: len(c[1]))[0], max(
        len(t) for _, t in cases)
    res.ok(f"у самой длинной строки остался запас (сейчас {limit - worst_len})",
           limit - worst_len >= _EVENT_RESERVE,
           f"самая длинная — «{worst}», {worst_len} из {limit}: запас меньше "
           f"{_EVENT_RESERVE} символов значит, что следующая правка слова "
           f"обрежет строку молча; сокращайте текст, а не поднимайте потолок")
    # и «осталась самодостаточной»: где директору нужно позвать поддержку, эти
    # слова обязаны доехать до базы
    need = [what for what, t in cases
            if what.startswith(("broken", "unknown"))
            and "suport tehnic" not in t]
    res.ok("зовущие поддержку строки не теряют этих слов", not need,
           f"строка обрезана до совета: {need!r}")
    res.ok("проверено больше одного состояния", len(cases) > 8,
           f"набор сторожит пустоту: состояний {len(cases)}")


def suite_uq_all_gone(res: Result) -> None:
    """Самое тревожное состояние: в базе НЕ ОСТАЛОСЬ ни одной проверки.

    Ровно тут строка летописи и не влезала в колонку: 232 символа против
    потолка в 200, и обрезка съедала «— este nevoie de suport tehnic» — то
    единственное, ради чего в этом состоянии строка и пишется. Хранится она
    навсегда, переписать её нечем.

    Отказ подделан тем же способом, что в `suite_uq_apply_fails`, но на ВСЕХ
    трёх индексах: в базе лежат ТАБЛИЦЫ с их именами, и CREATE UNIQUE INDEX
    падает на каждом.
    """
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_allgone_"))
    try:
        dbfile = work / "dental.db"
        con = _v3_db(dbfile)
        for name in _UQ_OLD:
            con.execute(f"DROP INDEX {name}")
        for name in _UQ:
            con.execute(f"CREATE TABLE {name}(x)")
        _patients(con, "Ion Test")
        con.commit()
        con.close()

        with Server(dir_=work) as s:
            res.ok("отказ на всех трёх не роняет старт", True)
            body = _slot(Client(s.url).login())

        res.ok("подделка сработала: индексов не осталось", not _index_sql(dbfile),
               f"набор ничего не проверяет: {_index_sql(dbfile)!r}")
        res.ok("баннер называет состояние своим именем",
               f"niciuna dintre cele {appdb.UQ_SLOT_COUNT}" in body,
               "директору не сказано, что в базе нет ни одной проверки")
        events = _activity(dbfile, "uq_guard")
        res.check("состояние описано в летописи один раз", len(events), 1)
        text = events[0] if events else ""
        res.ok("строка летописи не обрезана", len(text) < appdb.EVENT_TEXT_MAX,
               f"в колонку уехало {len(text)} символов при потолке "
               f"{appdb.EVENT_TEXT_MAX} — конец строки потерян навсегда: "
               f"{text!r}")
        res.ok("летопись зовёт поддержку", "suport tehnic" in text,
               f"в самом тревожном состоянии совет не доехал до базы: {text!r}")
    finally:
        _rmtree_settled(work)


def suite_uq_state_unreadable(res: Result) -> None:
    """Состояние индексов не прочитано (правкой копии дерева) — третий исход «не знаем», а не «проверок нет»."""
    tz = ZoneInfo("Europe/Chisinau")
    at = datetime(2026, 1, 22, 9, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_unread_"))
    try:
        bot = _patched_bot(work, "\n# тест: состояние индексов не читается\n"
                                 "async def _uq_index_state():\n"
                                 "    raise RuntimeError('база не ответила')\n",
                                 _SLOTS_PY)
        data = work / "data"
        data.mkdir()
        dbfile = data / "dental.db"
        con = _v3_db(dbfile)                    # три УЗКИХ индекса, все рабочие
        _patients(con, "Ion Test", "Maria Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.commit()
        con.close()

        with Server(dir_=data, bot=bot) as s:
            res.ok("неудачное чтение не роняет старт", True)
            body = _slot(Client(s.url).login())

        idx = _index_sql(dbfile)
        res.ok("индексы на месте — подделка ничего не сломала",
               all(n in idx for n in _UQ_OLD),
               f"набор проверяет не то состояние, о котором говорит: {idx!r}")
        res.ok("защита в базе РАБОТАЕТ",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "dX"),
               "фикстура собрана неверно: слот не стережёт никто, и тогда "
               "тревожный текст был бы правдой")
        res.ok("баннер НЕ объявляет проверки отсутствующими",
               "niciuna dintre cele" not in body,
               "код не прочитал состояние, а директору сказано, что защиты "
               "нет ни одной — все три индекса при этом целы")
        res.ok("баннер НЕ обещает двойную запись",
               "poate fi ocupată de două ori" not in body,
               "директору обещано то, чего база не допускает")
        res.ok("баннер называет то, что есть: состояние не прочитано",
               "nu a putut fi citită" in body,
               "третьего исхода нет — «не знаем» слито с «сломано»")
        res.check("метка незавершённости стоит",
                  _meta(dbfile, "uq_waiting_pending") is not None, True)
        events = _activity(dbfile, "uq_guard")
        res.check("исход описан в летописи один раз", len(events), 1)
        text = events[0] if events else ""
        res.ok("летопись НЕ считает проверки отсутствующими",
               "nu este în evidență" not in text and "din 3" not in text,
               f"строка хранится навсегда, а описывает не то, что было: {text!r}")
        res.ok("летопись называет причину: состояние не прочитано",
               "nu a putut fi citită" in text,
               f"событие не описано вовсе: {text!r}")
        res.ok("строка летописи не обрезана", len(text) < appdb.EVENT_TEXT_MAX,
               f"{len(text)} символов при потолке {appdb.EVENT_TEXT_MAX}")
    finally:
        _rmtree_settled(work)


def suite_uq_cleared_no_conflict(res: Result) -> None:
    """Метка снялась без единого двойного часа (`unknown:0` из копии дерева): летопись не пишет «развели»."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_clr_"))
    try:
        bot = _patched_bot(work, "\n# тест: состояние индексов не читается\n"
                                 "async def _uq_index_state():\n"
                                 "    raise RuntimeError('база не ответила')\n",
                                 _SLOTS_PY)
        data = work / "data"
        data.mkdir()
        dbfile = data / "dental.db"
        con = _v3_db(dbfile)                     # три УЗКИХ рабочих индекса
        _patients(con, "Ion Test", "Maria Test")
        # один-единственный визит: ни одного часа с двумя активными записями — без
        # этой строки набор проверял бы пустую базу
        at = datetime(2026, 1, 20, 9, 0, tzinfo=ZoneInfo("Europe/Chisinau")
                      ).astimezone(timezone.utc).isoformat(timespec="seconds")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.commit()
        con.close()

        con = sqlite3.connect(str(dbfile))
        try:
            doubles = con.execute(
                "SELECT count(*) FROM (SELECT 1 FROM appointments "
                "WHERE status IN ('confirmed','waiting','arrived') "
                "GROUP BY doctor, starts_at HAVING count(*) > 1)").fetchone()[0]
        finally:
            con.close()
        res.check("в картотеке нет ни одного двойного часа", doubles, 0)

        with Server(dir_=data, bot=bot):
            pass                                 # старт 1: состояние не прочлось
        res.check("метка встала со счётчиком «конфликтов ноль»",
                  _meta(dbfile, "uq_waiting_pending"), "unknown:0")
        res.check("первый исход описан в летописи",
                  len(_activity(dbfile, "uq_guard")), 1)

        with Server(dir_=data) as s:             # старт 2: настоящее дерево
            body = _slot(Client(s.url).login())

        res.check("метка снялась", _meta(dbfile, "uq_waiting_pending"), None)
        idx = _index_sql(dbfile)
        res.ok("страховка стала полной",
               all("waiting" in idx.get(n, "") for n in _UQ),
               f"фикстура не дошла до снятия метки: {idx!r}")
        res.ok("баннера больше нет",
               "Protecția împotriva programărilor duble" not in body,
               "предупреждение висит после того, как всё легло")

        events = _activity(dbfile, "uq_guard")
        res.check("снятие метки описано в летописи", len(events), 2)
        text = events[1] if len(events) > 1 else ""
        res.ok("летопись НЕ объявляет разведёнными часы, которых не было",
               "Orele duble au fost separate" not in text,
               f"в картотеке без единой двойной брони навсегда записано, что "
               f"её разводили: {text!r}")
        res.check("летопись называет то, что случилось на самом деле",
                  text, appdb.UQ_COMPLETE_TEXT)
    finally:
        _rmtree_settled(work)


def suite_uq_gone_still_blocks(res: Result) -> None:
    """Индексов нет, а запись в занятый час отбивается (`_BOOK_LOCK` — первый пояс): мерим журналом, не текстом."""
    day = (clinic_today() + timedelta(days=1)).isoformat()
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_noguard_"))
    try:
        dbfile = work / "dental.db"
        con = _v3_db(dbfile)
        # тот же приём, что в suite_uq_all_gone: ТАБЛИЦЫ с именами индексов —
        # CREATE UNIQUE INDEX падает на каждой, и в базе не остаётся ни одной
        for name in _UQ_OLD:
            con.execute(f"DROP INDEX {name}")
        for name in _UQ:
            con.execute(f"CREATE TABLE {name}(x)")
        con.commit()
        con.close()

        with Server(dir_=work) as s:
            c = Client(s.url).login()
            body = _slot(c)

            def add(time: str, doctor: str, name: str, phone: str) -> str:
                return add_appt(c, day, time, name, phone, doctor).msg

            res.check("первая запись проходит",
                      add("10:00", "d2", "Ion Testescu", "022111222"), "ok")
            res.check("час занят у врача — вторая запись ОТБИТА",
                      add("10:00", "d2", "Alt Pacient", "022999888"),
                      "conflict")
            res.check("тот же пациент к другому врачу в тот же час — ОТБИТ",
                      add("10:00", "d3", "Ion Testescu", "022111222"), "dup")

        res.ok("подделка сработала: индексов в базе нет", not _index_sql(dbfile),
               f"набор проверяет не то состояние, о котором говорит: "
               f"{_index_sql(dbfile)!r}")
        res.ok("баннер НЕ обещает двойную запись",
               "poate fi ocupată de două ori" not in body,
               "директору обещано то, чего программа не допускает: обе попытки "
               "записать час дважды только что получили отказ")
        res.ok("баннер называет проверенное: отказ работает, проверки в базе нет",
               "refuză în continuare" in body
               and f"niciuna dintre cele {appdb.UQ_SLOT_COUNT}" in body,
               "состояние названо, но про первый пояс не сказано ничего — "
               "директор читает это как «записывать нельзя»")
    finally:
        _rmtree_settled(work)


def suite_slot_banner_roles(res: Result) -> None:
    """Баннер страховки — только директору; сервер без ADMIN_KEY: роли живут только в ветке PIN-файла."""
    local = datetime(2026, 1, 14, 9, 0, tzinfo=ZoneInfo("Europe/Chisinau"))
    starts = local.astimezone(timezone.utc).isoformat(timespec="seconds")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_role_"))
    try:
        dbfile = work / "dental.db"
        con = _v3_db(dbfile)
        _patients(con, "Ion Test", "Maria Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", starts, "confirmed", "d2"))
        con.execute(_APPT_SQL, (2, "Dr. Activ Doi", starts, "waiting", "d2"))
        con.commit()
        con.close()

        with Server(dir_=work, env={"ADMIN_KEY": ""}) as s:
            boss = Client(s.url)
            boss.post("/admin/setup", pin1="1111", pin2="1111")
            boss.post_json("/api/settings/users", {"uid": "ana", "name": "Ana R",
                                                  "role": "receptie", "pin": "3333"})
            boss.post_json("/api/settings/users", {"uid": "d2", "name": "Dr. Liviu",
                                                  "role": "medic", "doctor_id": "d2",
                                                  "pin": "2222"})
            mark = "<b>Medic:</b> Dr. Activ Doi"
            res.ok("директор видит, что разводить", mark in _slot(boss),
                   "тот единственный, кто может починить, ничего не узнал")
            for pin, who in (("3333", "регистратуре"), ("2222", "врачу")):
                cl = Client(s.url)
                cl.post("/admin/login", password=pin, next="/admin")
                page = cl.get("/admin").body
                res.ok(f"{who} баннер не показан",
                       'data-screen="schedule_dash"' in page
                       and not shell_signal(page, "slot")["shown"],
                       "несменяемое предупреждение висит у того, кто не может "
                       "его закрыть")
    finally:
        _rmtree_settled(work)


def suite_backfill_tz(res: Result) -> None:
    """Backfill летописи печатает час клиники, как живой путь: текст события не пересчитывается."""
    # 09:00 Кишинёва; UTC-эквивалент считается zoneinfo, а не руками — иначе
    # тест сам наступил бы на грабли летнего/зимнего времени
    local = datetime(2026, 1, 15, 9, 0, tzinfo=ZoneInfo("Europe/Chisinau"))
    starts = local.astimezone(timezone.utc).isoformat(timespec="seconds")
    utc_hhmm = local.astimezone(timezone.utc).strftime("%H:%M")

    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_bf_"))
    try:
        con = _base_db(work / "dental.db")
        con.execute("INSERT INTO patients(session_key, name, phone, created_at) "
                    "VALUES('manual:60000002', 'Ana Test', '060000002', "
                    "'2026-01-10T08:00:00+00:00')")
        con.execute("INSERT INTO appointments(patient_id, service, doctor, "
                    "starts_at, status, source, created_at, doctor_id) "
                    "VALUES(1, 'Igienizare', 'Dr. Activ Trei', ?, 'confirmed', "
                    "'admin', '2026-01-10T08:05:00+00:00', 'd3')", (starts,))
        con.commit()
        con.close()

        with Server(dir_=work):
            pass                              # старт = init + _backfill_activity

        con = sqlite3.connect(str(work / "dental.db"))
        rows = con.execute("SELECT text FROM activity "
                           "WHERE kind='appt_new'").fetchall()
        con.close()
        res.check("backfill перенёс визит в летопись", len(rows), 1)
        text = rows[0][0] if rows else ""
        res.ok("час в тексте события — час клиники, не UTC",
               "09:00" in text,
               f"визит на 09:00 Кишинёва записан как {text!r} "
               f"(UTC был бы {utc_hhmm})")
    finally:
        _rmtree_settled(work)


def suite_v5_marks(res: Result) -> None:
    """Шаг 5: state='tratament' с 1.20.x становится отметкой — иначе зуб молча «Sănătos» в фише и в 043/e."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_marks_"))
    try:
        dbfile = work / "dental.db"
        con = _base_db(dbfile)
        _patients(con, "Ion Test")
        # колонки зуба из SQLITE_EXTRA_COLS, которые на 1.20.x уже есть, — руками; `marks`
        # нет намеренно: её добавляет init при обновлении, и набор проверяет этот путь
        for coldef in ("doctor TEXT NOT NULL DEFAULT ''",
                       "surfaces TEXT NOT NULL DEFAULT ''",
                       "surface_states TEXT NOT NULL DEFAULT ''"):
            con.execute(f"ALTER TABLE teeth ADD COLUMN {coldef}")
        for tooth, state, sf in ((16, "tratament", "MO"), (26, "tratament", ""),
                                 (36, "carie", "O")):
            con.execute("INSERT INTO teeth(patient_id, tooth, state, note, "
                        "surfaces, updated_at) VALUES(1, ?, ?, 'canal', ?, ?)",
                        (tooth, state, sf, "2026-08-16T09:00:00+00:00"))
        con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '4')")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
        con.commit()
        con.close()

        with Server(dir_=work) as s:
            c = Client(s.url).login()
            odo = json.loads(c.get("/api/patients/1/odontogram").body)["data"]
            f043 = c.get("/admin/patient/1/fisa043").body

        res.check(f"версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)

        con = sqlite3.connect(str(dbfile))
        try:
            rows = {t: (st, mk, sf) for t, st, mk, sf in con.execute(
                "SELECT tooth, state, marks, surfaces FROM teeth").fetchall()}
        finally:
            con.close()
        res.check("зуб «в лечении» стал здоровым с отметкой", rows.get(16),
                  ("ok", "tratament", "MO"))
        res.check("и без поверхностей — тоже", rows.get(26),
                  ("ok", "tratament", ""))
        res.check("чужое состояние шаг не трогает", rows.get(36),
                  ("carie", "", "O"))
        # главное — записанное врачом ВИДНО: колонка, доехавшая до базы, но не до
        # экрана, — тот самый молчаливый исход
        res.check("отметка доехала до фиши (подпись зуба в модели одонтограммы)",
                  odo["teeth"]["16"]["title"], "16 · Sănătos · În tratament · canal · MO")
        # 043/e подписывают — клетка остаётся «T MO»: при «MO T» буква «O» (в легенде листа
        # ещё и obturație) сделала бы зуб без пломбы пломбированным
        res.ok("клетка бланка 043/e не изменилась от обновления",
               ">T MO</td>" in f043 and ">MO T</td>" not in f043,
               f"клетка зуба 16 на бланке выглядит иначе, чем до обновления")

        # идемпотентность: второй старт не трогает уже переведённые записи
        with Server(dir_=work):
            pass
        con = sqlite3.connect(str(dbfile))
        try:
            again = con.execute("SELECT count(*) FROM teeth "
                                "WHERE state = 'tratament'").fetchone()[0]
        finally:
            con.close()
        res.check("повторный старт ничего не переводит заново", again, 0)
    finally:
        _rmtree_settled(work)


def suite_v6_history(res: Result) -> None:
    """Шаг 6: базовый снимок карты и метка начала истории; таблицы истории снимаются — их создаёт init, как у клиники."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_hist_"))
    try:
        dbfile = work / "dental.db"
        con = _base_db(dbfile)
        con.execute("DROP TABLE teeth_history")
        con.execute("DROP TABLE bridges_removed")
        _patients(con, "Ion Test")
        for coldef in ("doctor TEXT NOT NULL DEFAULT ''", "surfaces TEXT NOT NULL DEFAULT ''",
                       "surface_states TEXT NOT NULL DEFAULT ''", "marks TEXT NOT NULL DEFAULT ''"):
            con.execute(f"ALTER TABLE teeth ADD COLUMN {coldef}")
        teeth = ((16, "obturatie", "canal", "Dr. Vechi", "MO", "M:carie,O:obturatie", ""),
                 (26, "ok", "", "", "", "", "tratament"),
                 (24, "coroana", "", "", "MOD", "", "devital"),
                 (55, "carie", "", "", "O", "", ""))
        for row in teeth:
            con.execute("INSERT INTO teeth(patient_id, tooth, state, note, doctor, surfaces, "
                        "surface_states, marks, updated_at) VALUES(1, ?, ?, ?, ?, ?, ?, ?, "
                        "'2026-09-01T09:00:00+00:00')", row)
        # строка «из будущего»: часы машины когда-то шли вперёд
        con.execute("INSERT INTO teeth(patient_id, tooth, state, note, surfaces, updated_at) "
                    "VALUES(1, 27, 'obturatie', '', 'O', '2099-01-01T09:00:00+00:00')")
        con.execute("INSERT INTO bridges(patient_id, teeth, material, doctor, created_at) "
                    "VALUES(1, '46:stalp,45:corp,44:stalp', 'zirconiu', '', '2026-09-01T09:00:00+00:00')")
        yday = datetime.combine(clinic_today() - timedelta(days=1), datetime.min.time().replace(hour=10),
                                tzinfo=TZ)
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", yday.astimezone(timezone.utc).isoformat(timespec="seconds"),
                                "done", "d2"))
        # ловушка: зуб 21 — кариес `02.09`, вылечен `10.09`; «здоров» строку из teeth УДАЛЯЕТ, и знает
        # о нём только летопись; визиты `05.09` (кариес) и `12.09` (здоров)
        for at, txt in (("2026-09-02T09:00:00+00:00", "Dinte 21: Carie (D)"),
                        ("2026-09-10T09:00:00+00:00", "Dinte 21: Sănătos")):
            con.execute("INSERT INTO activity(patient_id, at, actor, kind, tooth, text) "
                        "VALUES(1, ?, 'Dr. Vechi', 'tooth', 21, ?)", (at, txt))
        for at in ("2026-09-05T07:00:00+00:00", "2026-09-12T07:00:00+00:00"):
            con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "done", "d2"))
        con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '5')")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
        con.commit()
        con.close()

        cols = "tooth, state, note, doctor, surfaces, surface_states, marks"

        def rows(sql: str) -> list:
            c2 = sqlite3.connect(str(dbfile))
            try:
                return c2.execute(sql).fetchall()
            finally:
                c2.close()

        day0 = clinic_today()
        with Clock(clinic_now()) as clock, Server(dir_=work) as s:
            c = Client(s.url).login()
            odo = "/api/patients/1/odontogram"
            before = json.loads(c.get(odo).body)["data"]
            res.check(f"версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)
            res.check("базовый снимок = строки зубов поле в поле",
                      rows(f"SELECT {cols} FROM teeth_history ORDER BY tooth"),
                      rows(f"SELECT {cols} FROM teeth ORDER BY tooth"))
            since = _meta(dbfile, "teeth_hist_since")
            res.check("снимок помечен базовым и датирован последней записью зуба, но не позже метки",
                      rows("SELECT tooth, src, at FROM teeth_history ORDER BY tooth"),
                      [(n, "base", since if n == 27 else "2026-09-01T09:00:00+00:00")
                       for n in (16, 24, 26, 27, 55)])
            vis = before["visits"]
            res.check("визиты до обновления — в списке, но без данных",
                      [(v["date"], v["known"]) for v in vis],
                      [(yday.strftime("%d.%m.%Y"), False), ("12.09.2026", False), ("05.09.2026", False)])
            r = json.loads(c.get(f"{odo}/compare?visit={vis[0]['id']}").body)["data"]
            res.check("сравнение с ним — «нет данных», без догадки",
                      (r["known"], r["changes"], r["teeth"]), (False, [], {}))
            # «known» — с МГНОВЕНИЯ обновления (метка), а не с последней записи зуба:
            # визит, когда на 21 был кариес, — «нет данных», а не «здоров»
            r5 = json.loads(c.get(f"{odo}/compare?visit={vis[2]['id']}").body)["data"]
            res.check("зуб, вылеченный до обновления: визит, когда он был с находкой, — «нет данных», не «здоров»",
                      (r5["known"], r5["changes"], "21" in r5["teeth"]), (False, [], False))
            res.check("и вместо догадки — строка летописи о лечении, дословно",
                      [(x["n"], x["at"], x["text"]) for x in r5["records"]], [(21, "10.09.2026", "Dinte 21: Sănătos")])
            r12 = json.loads(c.get(f"{odo}/compare?visit={vis[1]['id']}").body)["data"]
            res.check("визит после лечения, но до обновления — тоже «нет данных»: история не тянется назад",
                      (r12["known"], r12["records"]), (False, []))

            # визит ПОСЛЕ обновления, потом правка: «было» = базовый снимок
            clock.set(datetime.combine(day0 + timedelta(days=1), datetime.min.time().replace(hour=10), tzinfo=TZ))
            res.check("визит после обновления записан",
                      add_appt(c, (day0 + timedelta(days=1)).isoformat(), "09:00", "Ion Test", "060000001").msg,
                      "ok")
            clock.set(datetime.combine(day0 + timedelta(days=3), datetime.min.time().replace(hour=10), tzinfo=TZ))
            c.post_json("/api/patients/1/teeth/16", {"state": "coroana", "surfaces": {}, "marks": []})
            c.post_json("/api/patients/1/teeth/55", {"state": "extras", "surfaces": {}, "marks": []})
            # после визита: мост клиники снят, поставлен новый 15–14
            res.check("мост клиники снят",
                      c.post_json(f"/api/patients/1/bridges/{before['bridges'][0]['id']}/delete", {}).msg,
                      "ok_punte_del")
            res.check("новый мост поставлен",
                      c.post_json("/api/patients/1/bridges", {"teeth": [[15, "stalp"], [14, "stalp"]]}).msg,
                      "ok_punte")
            vis = json.loads(c.get(odo).body)["data"]["visits"]
            res.check("визит после обновления — с данными", vis[0]["known"], True)
            r = json.loads(c.get(f"{odo}/compare?visit={vis[0]['id']}").body)["data"]
            # 27 «из будущего» в карте визита стоит — иначе показался бы здоровым
            res.check("изменились ровно правленые зубы и зубы обоих мостов, было — словами записи клиники",
                      [(x["n"], x["was"]) for x in r["changes"]],
                      [(16, "Carie (M), Obturație (O)"), (15, "Sănătos"), (14, "Sănătos"),
                       (46, "Sănătos · Punte: Stâlp"), (45, "Sănătos · Punte: Corp de punte"),
                       (44, "Sănătos · Punte: Stâlp"), (55, "Carie (O)")])
            res.ok("рисунок «было» = экран до правки (смесь поверхностей и молочный зуб)",
                   all(r["teeth"][k] == before["teeth"][k] for k in ("16", "55")),
                   ", ".join(k for k in ("16", "55") if r["teeth"][k] != before["teeth"][k]))
            res.check("на карте визита — мост клиники (снят ПОСЛЕ визита) и нет нового (поставлен после)",
                      r["bridges"], before["bridges"])
            n_base = rows("SELECT COUNT(*) FROM teeth_history WHERE src = 'base'")

        with Server(dir_=work):
            pass
        res.check("повторный старт снимок не дублирует",
                  rows("SELECT COUNT(*) FROM teeth_history WHERE src = 'base'"), n_base)
        res.check("и метку не переписывает", _meta(dbfile, "teeth_hist_since"), since)
    finally:
        _rmtree_settled(work)

    # база клиники БЕЗ единого зуба: снимка нет, метка есть — с неё история полная
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_hist0_"))
    try:
        dbfile = work / "dental.db"
        con = _base_db(dbfile)
        con.execute("DROP TABLE teeth_history")
        con.execute("DROP TABLE bridges_removed")
        _patients(con, "Ion Gol")
        for coldef in ("doctor TEXT NOT NULL DEFAULT ''", "surfaces TEXT NOT NULL DEFAULT ''",
                       "surface_states TEXT NOT NULL DEFAULT ''", "marks TEXT NOT NULL DEFAULT ''"):
            con.execute(f"ALTER TABLE teeth ADD COLUMN {coldef}")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '5')")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
        con.commit()
        con.close()
        with Server(dir_=work) as s:
            c = Client(s.url).login()
            res.check(f"пустая карта: версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)
            res.ok("пустая карта: метка начала истории стоит", bool(_meta(dbfile, "teeth_hist_since")),
                   "метки нет — сравнение никогда не узнало бы ни одной даты")
            c2 = sqlite3.connect(str(dbfile))
            try:
                empty = c2.execute("SELECT COUNT(*) FROM teeth_history").fetchone()[0]
            finally:
                c2.close()
            res.check("пустая карта: снимок пуст", empty, 0)
            c.post_json("/api/patients/1/teeth/11", {"state": "carie", "surfaces": {"M": "carie"}})
            c2 = sqlite3.connect(str(dbfile))
            try:
                after = c2.execute("SELECT tooth, state, src FROM teeth_history").fetchall()
            finally:
                c2.close()
            res.check("пустая карта: первая запись зуба — первый снимок", after, [(11, "carie", "")])
    finally:
        _rmtree_settled(work)


def suite_v7_ocluzie(res: Result) -> None:
    """Шаг 7: таблицы прикуса на v6 нет — после обновления она есть, запись и печать работают, повтор не падает."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_occl_"))
    try:
        dbfile = work / "dental.db"
        con = _base_db(dbfile)
        con.execute("DROP TABLE ocluzie")
        _patients(con, "Ion Ocluzie")
        for coldef in ("doctor TEXT NOT NULL DEFAULT ''", "surfaces TEXT NOT NULL DEFAULT ''",
                       "surface_states TEXT NOT NULL DEFAULT ''", "marks TEXT NOT NULL DEFAULT ''"):
            con.execute(f"ALTER TABLE teeth ADD COLUMN {coldef}")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '6')")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('teeth_hist_since', "
                    "'2026-10-25T10:00:00+00:00')")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
        con.commit()
        con.close()

        def table_sql() -> str:
            c2 = sqlite3.connect(str(dbfile))
            try:
                row = c2.execute("SELECT sql FROM sqlite_master WHERE type='table' "
                                 "AND name='ocluzie'").fetchone()
                return row[0] if row else ""
            finally:
                c2.close()

        with Server(dir_=work) as s:
            c = Client(s.url).login()
            res.check(f"версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)
            res.ok("таблица прикуса появилась", "angle_dr" in table_sql(), "таблицы нет")
            res.check("фиша открывается, прикус не записан",
                      json.loads(c.get("/api/patients/1").body)["data"]["ocluzie"]["filled"], False)
            res.check("запись прикуса проходит",
                      c.post_json("/api/patients/1/ocluzie", {"angle_dr": "I", "overjet": "3"}).msg,
                      "ok_occl")
            res.ok("и печатается в 043/e",
                   "Ocluzia: Angle dr. I · overjet 3 mm" in c.get("/admin/patient/1/fisa043").body,
                   "графа на листе пуста после миграции")
            sql = table_sql()
        with Server(dir_=work) as s:
            c = Client(s.url).login()
            res.check("повторный старт: версия та же", _meta(dbfile, "version"), _VER)
            res.check("таблица не пересоздана, запись цела",
                      (table_sql() == sql,
                       json.loads(c.get("/api/patients/1").body)["data"]["ocluzie"]["fields"]["overjet"]),
                      (True, "3"))
    finally:
        _rmtree_settled(work)


def suite_v8_recall(res: Result) -> None:
    """Шаг 8: журнала `recall_marks` на v7 нет — после обновления таблица и индекс есть, повтор не падает."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_recall_"))
    try:
        dbfile = work / "dental.db"
        con = _base_db(dbfile)
        con.execute("DROP INDEX ix_recall_pat")
        con.execute("DROP TABLE recall_marks")
        _patients(con, "Ion Recall")
        for coldef in ("doctor TEXT NOT NULL DEFAULT ''", "surfaces TEXT NOT NULL DEFAULT ''",
                       "surface_states TEXT NOT NULL DEFAULT ''", "marks TEXT NOT NULL DEFAULT ''"):
            con.execute(f"ALTER TABLE teeth ADD COLUMN {coldef}")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '7')")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('teeth_hist_since', "
                    "'2026-10-25T10:00:00+00:00')")
        con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
        con.commit()
        con.close()

        def objects() -> list:
            c2 = sqlite3.connect(str(dbfile))
            try:
                return sorted(r[0] for r in c2.execute(
                    "SELECT name FROM sqlite_master WHERE name IN ('recall_marks', 'ix_recall_pat')"))
            finally:
                c2.close()

        with Server(dir_=work) as s:
            c = Client(s.url).login()
            res.check(f"версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)
            res.check("таблица и индекс появились", objects(), ["ix_recall_pat", "recall_marks"])
            res.check("список открывается (без услуг со сроком — пусто)",
                      json.loads(c.get("/api/recall").body)["data"]["rows"], [])
            res.check("фиша открывается, строк срока нет",
                      json.loads(c.get("/api/patients/1").body)["data"]["recall"], [])
        with Server(dir_=work) as s:
            c = Client(s.url).login()
            res.check("повторный старт: версия та же, объекты на месте",
                      (_meta(dbfile, "version"), objects()), (_VER, ["ix_recall_pat", "recall_marks"]))
    finally:
        _rmtree_settled(work)


# Шаг 10: колонки «кто сделал» в журналах регистров — таблица, колонка.
_STEP10 = (("san_cycles", "doer"), ("san_cycles", "end_doer"), ("san_cleanings", "doer"),
           ("san_cleanings", "sup_by"), ("san_uv", "doer"))


def _v9_db(dbfile: pathlib.Path, have: tuple) -> None:
    """База клиники на версии 9 (таблицы регистров шага 9 есть), у которой шаг 10
    уже успел добавить колонки `have` — и оборвался до записи версии."""
    con = _base_db(dbfile)
    for coldef in ("doctor TEXT NOT NULL DEFAULT ''", "surfaces TEXT NOT NULL DEFAULT ''",
                   "surface_states TEXT NOT NULL DEFAULT ''", "marks TEXT NOT NULL DEFAULT ''"):
        con.execute(f"ALTER TABLE teeth ADD COLUMN {coldef}")
    for sql in appdb.SAN_DDL:
        con.execute(sql)
    for sql in appdb.SAN_PEOPLE_DDL:
        if any(f"ALTER TABLE {t} ADD COLUMN {c} " in sql for t, c in have):
            con.execute(sql)
    con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '9')")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('teeth_hist_since', '2026-10-25T10:00:00+00:00')")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
    con.commit()
    con.close()


def _cols(con) -> list:
    """Какие колонки шага 10 есть в базе (соединение любого драйвера)."""
    return [(t, c) for t, c in _STEP10 if c in {r[1] for r in con.execute(f"PRAGMA table_info({t})")}]


def suite_v10_retry(res: Result) -> None:
    """Шаг 10 повторяется по базе, где его колонки уже есть: все (оборвался перед
    записью версии) и одна (оборвался посередине). Старт обязан пройти."""
    res.ok("шаг 10 — только ADD COLUMN", all(" ADD COLUMN " in x for x in appdb.SAN_PEOPLE_DDL), "")
    for tag, have in (("все колонки уже есть", _STEP10), ("есть одна из пяти", _STEP10[2:3])):
        work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_step10_"))
        try:
            dbfile = work / "dental.db"
            _v9_db(dbfile, have)
            with Server(dir_=work) as s:
                c = Client(s.url).login()
                res.check(f"{tag}: старт прошёл, версия доведена до {_VER}", _meta(dbfile, "version"), _VER)
                con = sqlite3.connect(str(dbfile))
                try:
                    res.check(f"{tag}: все колонки шага 10 на месте", _cols(con), list(_STEP10))
                finally:
                    con.close()
                r = c.post_json("/api/settings/registre/item", {"kind": "room", "name": "Cabinet 1", "data": {"every": 7}})
                room = json.loads(r.body)["data"]["id"]
                res.check(f"{tag}: уборка пишется с исполнителем",
                          c.post_json("/api/registre/502", {"room_id": room, "solution": "Septodor",
                                                            "doer": "Maria Lungu"}).msg, "ok_san_clean")
            with Server(dir_=work):
                res.check(f"{tag}: повторный старт — версия та же", _meta(dbfile, "version"), _VER)
        finally:
            _rmtree_settled(work)
    # отказ, который НЕ «колонка уже есть», глотать нельзя: колонка пропала бы молча
    from app.db import schema as appschema  # noqa: E402 — только чистая функция
    res.check("не ADD COLUMN или не «duplicate column» — не глотается",
              (appschema._already_added("ALTER TABLE san_uv ADD COLUMN doer TEXT", Exception("database is locked")),
               appschema._already_added("ALTER TABLE san_uv RENAME TO x", Exception("duplicate column name: x")),
               appschema._already_added("ALTER TABLE san_uv ADD COLUMN doer TEXT", Exception("duplicate column name: doer"))),
              (False, False, True))


def suite_gcal_retry(res: Result) -> None:
    """Шаг с таблицами «Google Calendar» приходит повторно: оборвался перед записью
    версии, посередине — и обычное обновление. Номер шага берётся из словаря
    миграций: шаг переезжает при посадке соседних веток."""
    step = next(k for k, v in appdb.MIGRATIONS.items() if v is appdb.GCAL_DDL)
    res.ok("каждый оператор шага — IF NOT EXISTS",
           len(appdb.GCAL_DDL) >= 4 and all(" IF NOT EXISTS " in x for x in appdb.GCAL_DDL), "")
    drops = {"всё уже есть": (),
             "оборвался после первой таблицы": ("DROP TABLE gcal_events",),
             "обычное обновление": ("DROP TABLE gcal_events", "DROP TABLE gcal_sources")}
    for tag, todo in drops.items():
        work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_gcal_"))
        try:
            dbfile = work / "dental.db"
            with Server(dir_=work):
                pass
            con = sqlite3.connect(str(dbfile))
            try:
                for sql in todo:
                    con.execute(sql)
                con.execute("UPDATE schema_meta SET value = ? WHERE key = 'version'", (str(step - 1),))
                con.commit()
            finally:
                con.close()
            with Server(dir_=work) as s:
                res.check(f"{tag}: старт прошёл, версия доведена до {_VER}", _meta(dbfile, "version"), _VER)
                con = sqlite3.connect(str(dbfile))
                try:
                    have = sorted(r[0] for r in con.execute(
                        "SELECT name FROM sqlite_master WHERE name LIKE '%gcal%'"))
                finally:
                    con.close()
                res.check(f"{tag}: таблицы и индексы шага на месте", have,
                          ["gcal_events", "gcal_sources", "ix_gcal_appt", "ix_gcal_key", "ix_gcal_state"])
                c = Client(s.url).login()
                res.check(f"{tag}: вкладка отвечает", c.get("/api/gcal").status, 200)
            with Server(dir_=work):
                res.check(f"{tag}: повторный старт — версия та же", _meta(dbfile, "version"), _VER)
        finally:
            _rmtree_settled(work)


def _gdoc_state(con) -> tuple:
    """Таблица отправленного в календари врачей: имена шага, колонки, внешние ключи (соединение любого
    драйвера)."""
    names = sorted(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE name LIKE '%gdoc%'"))
    cols = [r[1] for r in con.execute("PRAGMA table_info(gdoc_sent)")]
    return names, cols, list(con.execute("PRAGMA foreign_key_list(gdoc_sent)"))


_GDOC_WANT = (["gdoc_sent", "ix_gdoc_sent_start", "sqlite_autoindex_gdoc_sent_1"],
              ["doctor_id", "appt_id", "event_id", "epoch", "gen", "stamp", "cal_id", "starts_at", "sent_at"], [])


def suite_cancel_cols(res: Result) -> None:
    """Колонки «кто отменил» без шага: база без них, с одной из двух и повторный старт доезжают, старые отмены — «неизвестно»."""
    cols = [c_ for t, c_ in appdb.SQLITE_EXTRA_COLS if t == "appointments" and c_.split()[0] in
            ("cancel_by", "cancelled_at")]
    res.check("обе колонки — в SQLITE_EXTRA_COLS, без значения по умолчанию", cols,
              ["cancel_by TEXT", "cancelled_at TEXT"])
    day = (clinic_today() - timedelta(days=2)).isoformat()
    for tag, drop in (("база без колонок", ("cancel_by", "cancelled_at")), ("оборвался посередине", ("cancelled_at",))):
        work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_cancel_"))
        try:
            dbfile = work / "dental.db"
            with Server(dir_=work) as s:
                c = Client(s.url).login()
                add_appt(c, day, "09:00", "Vechi Anulat", "069300901")
                aid = next(r["id"] for r in json.loads(c.get(f"/api/schedule/day?date={day}").body)["data"]["list"]
                           if r["name"] == "Vechi Anulat")
                c.post_json(f"/api/schedule/appointments/{aid}/status", {"to": "cancelled", "by": "pacient"})
            con = sqlite3.connect(str(dbfile))
            try:
                for col in drop:
                    con.execute(f"ALTER TABLE appointments DROP COLUMN {col}")
                con.commit()
            finally:
                con.close()
            for run in ("старт", "повторный старт"):
                with Server(dir_=work) as s:
                    con = sqlite3.connect(str(dbfile))
                    try:
                        row = con.execute("SELECT status, cancel_by, cancelled_at FROM appointments WHERE id = ?",
                                          (aid,)).fetchone()
                    finally:
                        con.close()
                    want = ("cancelled", "pacient" if "cancel_by" not in drop else None, None)
                    res.check(f"{tag}, {run}: колонки на месте; чего не было — NULL, «неизвестно», что было — цело",
                              tuple(row), want)
                    res.check(f"{tag}, {run}: версия схемы та же", _meta(dbfile, "version"), _VER)
        finally:
            _rmtree_settled(work)


def suite_done_col(res: Result) -> None:
    """Колонка «когда закрыли» без шага: база без неё и повторный старт доезжают, прежние завершённые — без времени."""
    res.check("колонка — в SQLITE_EXTRA_COLS, без значения по умолчанию",
              [c_ for t, c_ in appdb.SQLITE_EXTRA_COLS if t == "appointments" and c_.split()[0] == "done_at"],
              ["done_at TEXT"])
    day = (clinic_today() - timedelta(days=2)).isoformat()
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_done_"))
    try:
        dbfile = work / "dental.db"
        with Server(dir_=work) as s:
            c = Client(s.url).login()
            add_appt(c, day, "09:00", "Vechi Finalizat", "069300902")
            aid = next(r["id"] for r in json.loads(c.get(f"/api/schedule/day?date={day}").body)["data"]["list"]
                       if r["name"] == "Vechi Finalizat")
            c.post_json(f"/api/schedule/appointments/{aid}/status", {"to": "done"})
        con = sqlite3.connect(str(dbfile))
        try:
            stamped = con.execute("SELECT done_at FROM appointments WHERE id = ?", (aid,)).fetchone()[0]
            con.execute("ALTER TABLE appointments DROP COLUMN done_at")
            con.commit()
        finally:
            con.close()
        res.ok("якорь: «Finalizat» кнопкой записал время до того, как колонку сняли", bool(stamped), repr(stamped))
        for run in ("старт", "повторный старт"):
            with Server(dir_=work) as s:
                con = sqlite3.connect(str(dbfile))
                try:
                    row = con.execute("SELECT status, done_at FROM appointments WHERE id = ?", (aid,)).fetchone()
                finally:
                    con.close()
                res.check(f"база без колонки, {run}: колонка на месте, прежний завершённый — без времени",
                          tuple(row), ("done", None))
                res.check(f"база без колонки, {run}: версия схемы та же", _meta(dbfile, "version"), _VER)
    finally:
        _rmtree_settled(work)


def suite_gdoc_retry(res: Result) -> None:
    """Шаг таблицы отправленного в календари врачей приходит повторно: оборвался перед записью версии,
    посередине — и обычное обновление. Строки, легшие до обрыва, переживают повтор. Номер шага — из
    словаря миграций."""
    step = next(k for k, v in appdb.MIGRATIONS.items() if v is appdb.GDOC_DDL)
    res.ok("GDOC_DDL — шаг миграции 15, и он исполняется", step == 15 and step <= appdb.SCHEMA_VERSION,
           f"шаг {step}, версия схемы {appdb.SCHEMA_VERSION}")
    res.ok("каждый оператор шага — IF NOT EXISTS",
           len(appdb.GDOC_DDL) >= 2 and all(" IF NOT EXISTS " in x for x in appdb.GDOC_DDL), "")
    drops = {"всё уже есть": (),
             "оборвался после таблицы": ("DROP INDEX ix_gdoc_sent_start",),
             "обычное обновление": ("DROP TABLE gdoc_sent",)}
    for tag, todo in drops.items():
        work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_gdoc_"))
        try:
            dbfile = work / "dental.db"
            with Server(dir_=work):
                pass
            con = sqlite3.connect(str(dbfile))
            try:
                con.execute("INSERT INTO gdoc_sent(doctor_id, appt_id, event_id, stamp, sent_at) "
                            "VALUES('d2', 7, 'dpx', 'ab', '2026-11-23T10:00:00Z')")
                for sql in todo:
                    con.execute(sql)
                con.execute("UPDATE schema_meta SET value = ? WHERE key = 'version'", (str(step - 1),))
                con.commit()
            finally:
                con.close()
            with Server(dir_=work) as s:
                res.check(f"{tag}: старт прошёл, версия доведена до {_VER}", _meta(dbfile, "version"), _VER)
                con = sqlite3.connect(str(dbfile))
                try:
                    res.check(f"{tag}: таблица и индекс шага на месте, ключей на другие таблицы нет",
                              _gdoc_state(con), _GDOC_WANT)
                    kept = con.execute("SELECT COUNT(*) FROM gdoc_sent").fetchone()[0]
                finally:
                    con.close()
                res.check(f"{tag}: строки до обрыва целы", kept, 0 if "DROP TABLE gdoc_sent" in todo else 1)
                res.check(f"{tag}: программа отвечает", Client(s.url).login().get("/api/doctors").status, 200)
            with Server(dir_=work):
                res.check(f"{tag}: повторный старт — версия та же", _meta(dbfile, "version"), _VER)
        finally:
            _rmtree_settled(work)


def suite_gdoc_retry_crypt(res: Result) -> None:
    """Зашифрованная картотека (sqlcipher3): шаг таблицы отправленного приходит повторно и с нуля."""
    from app.core import dbkey  # noqa: E402
    import sqlcipher3.dbapi2 as sqlcipher  # noqa: E402
    step = next(k for k, v in appdb.MIGRATIONS.items() if v is appdb.GDOC_DDL)
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_gdocc_"))
    try:
        key = dbkey.generate()
        if not dbkey.store(key, tmp):
            res.failed.append(("ключ не сохранился под DPAPI", "не Windows или DPAPI отказал"))
            return
        dbfile = tmp / "dental.db"

        def crypt():
            con = sqlcipher.connect(str(dbfile))
            con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
            return con

        with Server(dir_=tmp):
            pass
        for tag, todo in (("повтор по готовой таблице", ()), ("таблицы нет", ("DROP TABLE gdoc_sent",))):
            con = crypt()
            try:
                for sql in todo:
                    con.execute(sql)
                con.execute("UPDATE schema_meta SET value = ? WHERE key = 'version'", (str(step - 1),))
                con.commit()
            finally:
                con.close()
            with Server(dir_=tmp) as s:
                res.check(f"зашифрованная, {tag}: старт прошёл",
                          Client(s.url).login().get("/api/doctors").status, 200)
            con = crypt()
            try:
                res.check(f"зашифрованная, {tag}: версия доведена, таблица на месте",
                          (con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0],
                           _gdoc_state(con)), (_VER, _GDOC_WANT))
            finally:
                con.close()
    finally:
        _rmtree_settled(tmp)


def suite_v10_retry_crypt(res: Result) -> None:
    """Зашифрованная картотека (sqlcipher3): шаг 10 приходит повторно по базе,
    где колонки уже есть. Отказ здесь — `sqlcipher3.dbapi2.OperationalError`,
    не наследник sqlite3; старт обязан пройти так же."""
    from app.core import dbkey  # noqa: E402
    import sqlcipher3.dbapi2 as sqlcipher  # noqa: E402
    res.ok("у sqlcipher3 свои классы исключений (ради этого набор)",
           not issubclass(sqlcipher.OperationalError, sqlite3.OperationalError), "")
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_step10c_"))
    try:
        key = dbkey.generate()
        if not dbkey.store(key, tmp):
            res.failed.append(("ключ не сохранился под DPAPI", "не Windows или DPAPI отказал"))
            return
        dbfile = tmp / "dental.db"

        def crypt():
            con = sqlcipher.connect(str(dbfile))
            con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
            return con

        with Server(dir_=tmp):
            pass
        con = crypt()
        try:
            res.check("свежая зашифрованная база — версия и колонки", (
                con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0], _cols(con)),
                (_VER, list(_STEP10)))
            con.execute("UPDATE schema_meta SET value = '9' WHERE key = 'version'")
            con.commit()
        finally:
            con.close()
        with Server(dir_=tmp) as s:
            res.check("повтор шага 10 на зашифрованной базе: старт прошёл", Client(s.url).login().get("/api/registre").status, 200)
        con = crypt()
        try:
            res.check("версия доведена, колонки на месте",
                      (con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0], _cols(con)),
                      (_VER, list(_STEP10)))
        finally:
            con.close()
    finally:
        _rmtree_settled(tmp)



def suite_tel_step(res: Result) -> None:
    """Шаг 19 (номер фиши): повтор по готовой колонке и обрыв перед каждым оператором, до и после записи версии."""
    res.check("шаг 19 — колонка и индекс, без данных", appdb.MIGRATIONS[19],
              ["ALTER TABLE patients ADD COLUMN tel_key TEXT",
               "CREATE INDEX IF NOT EXISTS ix_patients_tel ON patients(tel_key)"])
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_tel_"))
    try:
        dbfile = work / "dental.db"
        with Server(dir_=work) as s:
            pid = new_patient(Client(s.url).login(), "Rusu Ana", "+373 69 100 200")
        for tag, undo in (("повтор по готовой колонке", ()),
                          ("колонка есть, индекса и триггеров нет", (
                              "DROP INDEX ix_patients_tel", "DROP TRIGGER tr_patients_tel_ins",
                              "DROP TRIGGER tr_patients_tel_upd", "UPDATE patients SET tel_key = NULL"))):
            con = sqlite3.connect(str(dbfile))
            try:
                con.create_function("dp_phone", 1, appdb.phone_key, deterministic=True)
                for sql in (*undo, "UPDATE schema_meta SET value = '18' WHERE key = 'version'"):
                    con.execute(sql)
                con.commit()
            finally:
                con.close()
            with Server(dir_=work) as s:
                r = Client(s.url).login().post_json("/api/patients", {"name": "Alt Nume", "phone": "0037369100200"})
                res.check(f"{tag}: старт прошёл, номер находит ту же фишу", json.loads(r.body)["data"]["id"], pid)
            con = sqlite3.connect(str(dbfile))
            try:
                res.check(f"{tag}: версия, номер, индекс и триггеры", (
                    _meta(dbfile, "version"), con.execute("SELECT id, tel_key FROM patients").fetchall(),
                    [x[0] for x in con.execute("SELECT name FROM sqlite_master WHERE name LIKE '%patients_tel%' ORDER BY name")]),
                    (_VER, [(pid, "069100200")], ["ix_patients_tel", "tr_patients_tel_ins", "tr_patients_tel_upd"]))
            finally:
                con.close()
    finally:
        _rmtree_settled(work)
    base = folder("telcut")
    try:
        check_cut(res, "открытая", base)
    finally:
        _rmtree_settled(base)


def suite_tel_step_crypt(res: Result) -> None:
    """Зашифрованная картотека (sqlcipher3): те же обрывы шага 19."""
    from app.core import dbkey  # noqa: E402
    base = folder("telcutc")
    try:
        if not dbkey.store(dbkey.generate(), base):
            res.failed.append(("ключ не сохранился под DPAPI", "не Windows или DPAPI отказал"))
            return
        check_cut(res, "зашифрованная", base)
        res.ok("база и правда зашифрована", not (base / "dental.db").read_bytes().startswith(b"SQLite format 3"), "")
    finally:
        _rmtree_settled(base)


_APPT_ROOM_SQL = ("INSERT INTO appointments(patient_id, service, doctor, starts_at, "
                  "status, source, created_at, doctor_id, room_id) "
                  "VALUES(?, 'Consultație', ?, ?, ?, 'admin', "
                  "'2026-01-10T08:05:00+00:00', ?, ?)")


def _blocked_room(dbfile: pathlib.Path, *args) -> bool:
    """Как `_blocked`, но запись несёт кабинет."""
    con = sqlite3.connect(str(dbfile))
    try:
        con.execute(_APPT_ROOM_SQL, args)
        return False
    except sqlite3.IntegrityError:
        return True
    finally:
        con.rollback()
        con.close()


def _v10_db(dbfile: pathlib.Path) -> sqlite3.Connection:
    """База на версии 10: три ШИРОКИХ индекса под прежними именами, колонок кабинета нет."""
    con = _base_db(dbfile)
    for coldef in ("doctor TEXT NOT NULL DEFAULT ''", "surfaces TEXT NOT NULL DEFAULT ''",
                   "surface_states TEXT NOT NULL DEFAULT ''", "marks TEXT NOT NULL DEFAULT ''"):
        con.execute(f"ALTER TABLE teeth ADD COLUMN {coldef}")
    for sql in (*appdb.SAN_DDL, *appdb.SAN_PEOPLE_DDL):
        con.execute(sql)
    _old_wide_idx(con)
    con.execute("INSERT INTO schema_meta(key, value) VALUES('version', '10')")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('teeth_hist_since', '2026-10-25T10:00:00+00:00')")
    con.execute("INSERT INTO schema_meta(key, value) VALUES('act_backfill', '1')")
    return con


def _old_wide_idx(con) -> None:
    """Индексы врача до шага 11 — такими их вернёт и старая версия после отката."""
    con.execute(f"""CREATE UNIQUE INDEX uq_doctor_slot
        ON appointments(doctor, starts_at) WHERE status IN {_WIDE_ACT}""")
    con.execute(f"""CREATE UNIQUE INDEX IF NOT EXISTS uq_patient_slot
        ON appointments(patient_id, starts_at) WHERE status IN {_WIDE_ACT}""")
    con.execute(f"""CREATE UNIQUE INDEX uq_doctor_slot_id
        ON appointments(doctor_id, starts_at)
        WHERE status IN {_WIDE_ACT} AND doctor_id IS NOT NULL""")


def suite_v11_rooms(res: Result) -> None:
    """Шаг 11: индексы врача получают кабинет в ключе, прежние два снимаются.

    База версии 10 доезжает молча; шаг переживает повтор (оборван посередине; у
    врача уже пара записей на один час в двух кабинетах); прежние индексы, которые
    вернула старая версия после отката, снимаются снова без строки в летописи.
    """
    tz = ZoneInfo("Europe/Chisinau")
    at = datetime(2026, 1, 21, 9, 0, tzinfo=tz).astimezone(
        timezone.utc).isoformat(timespec="seconds")
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_v11_"))
    try:
        dbfile = work / "dental.db"
        con = _v10_db(dbfile)
        _patients(con, "Ion Test", "Maria Test", "Vasile Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.commit()
        con.close()
        res.ok("до обновления второй визит врачу на тот же час отбит базой",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "d2"),
               "фикстура не воспроизводит рабочую защиту")

        with Server(dir_=work) as s:
            body = _slot(Client(s.url).login())
        res.check(f"версия схемы доведена до {_VER}", _meta(dbfile, "version"), _VER)
        idx = _index_sql(dbfile)
        res.check("в базе ровно три слотовых индекса — под новыми именами",
                  sorted(idx), sorted(_UQ))
        res.ok("у обоих индексов врача кабинет в ключе",
               all("room_id" in idx.get(n, "") for n in ("uq_doc_room_slot", "uq_docid_room_slot")),
               f"{idx!r}")
        res.ok("индекс пациента кабинета не знает", "room_id" not in idx.get("uq_patient_slot", ""),
               f"{idx.get('uq_patient_slot')!r}")
        res.ok("все три широкие", all("waiting" in idx.get(n, "") for n in _UQ), f"{idx!r}")
        res.check("метки незавершённости нет", _meta(dbfile, "uq_waiting_pending"), None)
        res.check("обычная миграция не пишет в летопись", len(_activity(dbfile, "uq_guard")), 0)
        res.ok("баннера нет", "Protecția împotriva programărilor duble" not in body, "")

        res.ok("запись без кабинета на занятый час по-прежнему отбита базой",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "waiting", "d2"),
               "шаг 11 снял защиту у клиники, где кабинетов нет")
        res.ok("тот же кабинет на тот же час отбит базой",
               _blocked_room(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "d2", None),
               "NULL и NULL в ключе не сравнялись")
        res.ok("другой кабинет на тот же час база пропускает",
               not _blocked_room(dbfile, 2, "Dr. Activ Doi", at, "confirmed", "d2", "r-3"),
               "прежний индекс врача остался и запрещает второй кабинет")
        res.ok("пациент на тот же час в другом кабинете отбит своим индексом",
               _blocked_room(dbfile, 1, "Dr. Activ Doi", at, "confirmed", "d2", "r-3"), "")

        # оборванный шаг: новые индексы легли, прежние ещё не сняты, версия 10
        con = sqlite3.connect(str(dbfile))
        _old_wide_idx(con)
        con.execute("UPDATE schema_meta SET value='10' WHERE key='version'")
        con.commit()
        con.close()
        with Server(dir_=work):
            pass
        res.check("повтор оборванного шага: версия доведена, прежние индексы сняты",
                  (_meta(dbfile, "version"), sorted(_index_sql(dbfile))), (_VER, sorted(_UQ)))
        res.check("повтор шага в летопись не пишет", len(_activity(dbfile, "uq_guard")), 0)

        # у врача пара записей на один час в двух кабинетах
        con = sqlite3.connect(str(dbfile))
        con.execute(_APPT_ROOM_SQL, (2, "Dr. Activ Doi", at, "confirmed", "d2", "r-3"))
        con.commit()
        con.close()
        cookie = _schema_cookie(dbfile)
        with Server(dir_=work) as s:
            body = _slot(Client(s.url).login())
        res.check("база с параллельной парой: повторный старт индексы не трогает",
                  _schema_cookie(dbfile), cookie)
        res.check("метки нет, баннера нет",
                  (_meta(dbfile, "uq_waiting_pending"),
                   "Protecția împotriva programărilor duble" in body), (None, False))
        con = sqlite3.connect(str(dbfile))
        con.execute("UPDATE schema_meta SET value='10' WHERE key='version'")
        con.commit()
        con.close()
        with Server(dir_=work) as s:
            body = _slot(Client(s.url).login())
        res.check("повтор шага 11 по базе с параллельной парой: старт прошёл, пара цела",
                  (_meta(dbfile, "version"), _meta(dbfile, "uq_waiting_pending"),
                   sorted(_index_sql(dbfile)),
                   "Protecția împotriva programărilor duble" in body),
                  (_VER, None, sorted(_UQ), False))
        con = sqlite3.connect(str(dbfile))
        pair = con.execute("SELECT count(*) FROM appointments WHERE starts_at = ? "
                           "AND status = 'confirmed'", (at,)).fetchone()[0]
        con.close()
        res.check("обе записи пары на месте", pair, 2)
        res.check("летопись пуста: чинить было нечего", len(_activity(dbfile, "uq_guard")), 0)

        # след отката: старая версия вернула прежний индекс (по имени врача её
        # CREATE на паре падает; по doctor_id у легаси-пары без id — ложится)
        con = sqlite3.connect(str(dbfile))
        con.execute("DELETE FROM appointments WHERE room_id = 'r-3'")
        _old_wide_idx(con)
        con.commit()
        con.close()
        with Server(dir_=work):
            pass
        res.check("после отката и возврата прежние индексы снова сняты",
                  sorted(_index_sql(dbfile)), sorted(_UQ))
        res.check("снятие прежних индексов — не починка, строки в летописи нет",
                  len(_activity(dbfile, "uq_guard")), 0)
    finally:
        _rmtree_settled(work)

    # конфликт под НОВЫМ ключом: две записи без кабинета на один час. Новый индекс
    # ложится узким, директор видит, что развести, — как на шаге 4.
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_v11c_"))
    try:
        dbfile = work / "dental.db"
        con = _v10_db(dbfile)
        for name in _UQ_OLD:
            con.execute(f"DROP INDEX IF EXISTS {name}")
        con.execute(f"""CREATE UNIQUE INDEX uq_doctor_slot
            ON appointments(doctor, starts_at) WHERE status IN {_OLD_ACT}""")
        con.execute(f"""CREATE UNIQUE INDEX uq_patient_slot
            ON appointments(patient_id, starts_at) WHERE status IN {_OLD_ACT}""")
        con.execute(f"""CREATE UNIQUE INDEX uq_doctor_slot_id
            ON appointments(doctor_id, starts_at)
            WHERE status IN {_OLD_ACT} AND doctor_id IS NOT NULL""")
        _patients(con, "Ion Test", "Maria Test")
        con.execute(_APPT_SQL, (1, "Dr. Activ Doi", at, "confirmed", "d2"))
        con.execute(_APPT_SQL, (2, "Dr. Activ Doi", at, "waiting", "d2"))
        con.commit()
        con.close()
        with Server(dir_=work) as s:
            res.ok("шаг 11 на базе с двойным часом не роняет старт", True)
            body = _slot(Client(s.url).login())
        idx = _index_sql(dbfile)
        res.check(f"версия доведена до {_VER}", _meta(dbfile, "version"), _VER)
        res.ok("новые индексы врача легли узкими — защита не слабее прежней",
               all(n in idx and "confirmed" in idx[n] and "waiting" not in idx[n]
                   for n in ("uq_doc_room_slot", "uq_docid_room_slot")), f"{idx!r}")
        res.ok("узкая защита работает",
               _blocked(dbfile, 2, "Dr. Activ Doi", at, "arrived", "d2"), f"{idx!r}")
        res.check("метка незавершённости стоит",
                  _meta(dbfile, "uq_waiting_pending") is not None, True)
        res.ok("директору назван час, который развести",
               "<b>Medic:</b> Dr. Activ Doi · 21.01.2026 09:00 · 2 programări" in body, body[:300])
    finally:
        _rmtree_settled(work)


def suite_v11_rooms_crypt(res: Result) -> None:
    """Шаг 11 на зашифрованной картотеке (sqlcipher3): индексы с выражением в ключе."""
    from app.core import dbkey  # noqa: E402
    import sqlcipher3.dbapi2 as sqlcipher  # noqa: E402
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_mig_v11x_"))
    try:
        key = dbkey.generate()
        if not dbkey.store(key, tmp):
            res.failed.append(("ключ не сохранился под DPAPI", "не Windows или DPAPI отказал"))
            return
        dbfile = tmp / "dental.db"

        def crypt():
            con = sqlcipher.connect(str(dbfile))
            con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
            return con

        def state(con) -> tuple:
            return (con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0],
                    sorted(r[0] for r in con.execute(
                        "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'uq_%'")))

        with Server(dir_=tmp):
            pass
        con = crypt()
        try:
            res.check("свежая зашифрованная база — версия и новые имена индексов",
                      state(con), (_VER, sorted(_UQ)))
            # назад, к базе до шага 11: прежние имена, версия 10
            for name in _UQ:
                con.execute(f"DROP INDEX {name}")
            _old_wide_idx(con)
            con.execute("UPDATE schema_meta SET value = '10' WHERE key = 'version'")
            con.commit()
        finally:
            con.close()
        day = (clinic_today() + timedelta(days=1)).isoformat()
        with Server(dir_=tmp) as s:
            c = Client(s.url).login()
            res.check("шаг 11 на зашифрованной базе: старт прошёл, запись работает",
                      add_appt(c, day, "10:00", "Ion Cifrat", "022111333", "d2").msg, "ok")
            res.check("вторая запись врачу без кабинетов на тот же час — conflict",
                      add_appt(c, day, "10:00", "Alt Cifrat", "022111444", "d2").msg, "conflict")
        con = crypt()
        try:
            res.check("версия доведена, прежние индексы сняты", state(con), (_VER, sorted(_UQ)))
            res.check("повторный шаг (версия снова 10) — без отказа",
                      con.execute("UPDATE schema_meta SET value = '10' WHERE key = 'version'").rowcount, 1)
            con.commit()
        finally:
            con.close()
        with Server(dir_=tmp):
            pass
        con = crypt()
        try:
            res.check("после повтора — то же состояние", state(con), (_VER, sorted(_UQ)))
        finally:
            con.close()
    finally:
        _rmtree_settled(tmp)
