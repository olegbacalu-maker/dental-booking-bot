"""Защита слотов от двойной записи: замок брони, проверка пересечений, бронь, страховочные индексы."""
from __future__ import annotations

import asyncio
import contextlib
import re
from datetime import datetime

from .. import db
from .conn import _execute, _fetch, _iso, _utcnow_iso, del_meta, get_meta, log, order_now, set_meta
from .events import _actor_now, _log_booking, EVENT_TEXT_MAX, log_clinic_event
from .patients import ERASED_SQL


# Записи, которые занимают слот врача: 'waiting' (в приёмной) и 'arrived' (в кабинете) — человек
# уже в клинике; без них отметка «пришёл» освобождала бы час для второго пациента.
ACTIVE_STATUSES = ("confirmed", "waiting", "arrived")
_ACT_SQL = "('confirmed','waiting','arrived')"

# Пересечение интервалов уникальный индекс не ловит (только одинаковые старты), поэтому проверка
# и INSERT идут под замком; процесс один (single-instance guard в desktop.py) — процессного хватает.
_BOOK_LOCK = asyncio.Lock()


@contextlib.asynccontextmanager
async def _slot_lock():
    """Замок всех записей, занимающих слот; вставка коммитится до выхода — следующий её уже видит."""
    if order_now() is not None:         # поручение взяло его раньше транзакции
        yield
        return
    async with _BOOK_LOCK:
        yield

# Предикат шагов 2–3 — запасная ступень шага 4: если двойную бронь может развести только человек,
# защита остаётся прежней, а не исчезает.
_OLD_ACT_SQL = "('confirmed','arrived')"

# Ступень — по каждому индексу: первая, под которой у него нет конфликтов; нет такой — индекс не
# трогается. Сначала выяснить, ляжет ли, потом сносить: снесённое не вернул бы ни один старт.
_UQ_LADDER = (_ACT_SQL, _OLD_ACT_SQL)

# Шаг миграции, который кладёт страховочные индексы: единственный, кому нельзя ронять старт.
UQ_GUARD_STEP = 4
# Шаг, на котором индексы врача получают кабинет в ключе; старт не роняет.
UQ_ROOM_STEP = 11
# Метка незавершённости в schema_meta: широкие индексы не легли, стоит узкая
# страховка. Пока метка есть, КАЖДЫЙ старт пробует доложить широкие заново.
UQ_PENDING_KEY = "uq_waiting_pending"
# Почему сработало самолечение: индексов не было вовсе / были, но с более узким предикатом.
UQ_REPAIR_GONE = "gone"
UQ_REPAIR_NARROW = "narrow"

UQ_NARROW = "narrow"      # все проверки в базе ЕСТЬ, но предикат уже нужного
UQ_BROKEN = "broken"      # каких-то проверок в базе НЕТ — прочитано
UQ_UNKNOWN = "unknown"    # состояние прочитать НЕ УДАЛОСЬ — не знаем ничего


def _uq_slot_sql(act_sql: str, names: tuple = ()) -> list[str]:
    """Пересоздание слотовых индексов под предикат: DROP и сразу CREATE по одному — DDL SQLite вне транзакции."""
    # COALESCE обязателен: NULL в уникальном индексе не равен NULL, и две
    # записи без кабинета на один час индекс пропустил бы.
    body = {
        "uq_doc_room_slot":
            f"""CREATE UNIQUE INDEX uq_doc_room_slot
                ON appointments(doctor, COALESCE(room_id, ''), starts_at)
                WHERE status IN {act_sql}""",
        "uq_patient_slot":
            f"""CREATE UNIQUE INDEX uq_patient_slot ON appointments(patient_id, starts_at)
                WHERE status IN {act_sql}""",
        "uq_docid_room_slot":
            f"""CREATE UNIQUE INDEX uq_docid_room_slot
                ON appointments(doctor_id, COALESCE(room_id, ''), starts_at)
                WHERE status IN {act_sql} AND doctor_id IS NOT NULL""",
    }
    out: list[str] = []
    for name in (names or tuple(body)):
        out.append(f"DROP INDEX IF EXISTS {name}")
        out.append(body[name])
    return out


# ---------- страховочные индексы слота ----------

# Кладёт их только _slot_guard_apply: CREATE UNIQUE INDEX у клиники с двойной бронью падает, а в базовой
# схеме или обычном шаге это «после обновления программа не открывается».
_UQ_SLOT = ("uq_doc_room_slot", "uq_patient_slot", "uq_docid_room_slot")

# Прежние индексы врача и их преемники. Снимаются, только когда преемник уже
# лежит; старая версия после отката кладёт их снова — отсюда сверка на каждом старте.
_UQ_RETIRED = {"uq_doctor_slot": "uq_doc_room_slot",
               "uq_doctor_slot_id": "uq_docid_room_slot"}

# Число, а не литерал «3» в текстах: четвёртый индекс разошёлся бы с ним молча, и неверная строка
# летописи осталась бы навсегда.
UQ_SLOT_COUNT = len(_UQ_SLOT)

# Состояние страховки в этом процессе: баннер рисует layout синхронно и базу спросить не может.
# level — исход вердикта; gone — каких проверок нет; rows — что развести; ran — шаг 4 уже был.
_SLOT_GUARD: dict = {"pending": False, "level": "", "rows": [], "gone": [],
                     "ran": False}


def slot_guard() -> dict:
    """Состояние страховки от двойной брони — для баннера директору."""
    return _SLOT_GUARD


# Слоты, где под предикатом ступени больше одной живой записи, — то, обо что разбился бы CREATE:
# спрашиваем данные заранее. Тип пары едет из запроса: совет директору у врача и пациента разный.
def _slot_conflict_sql(act_sql: str) -> tuple[tuple[str, str, str], ...]:
    return (
        ("uq_doc_room_slot", "medic",
         f"""SELECT a.doctor AS who, a.starts_at AS starts_at, count(*) AS n
               FROM appointments a
              WHERE a.status IN {act_sql}
              GROUP BY a.doctor, COALESCE(a.room_id, ''), a.starts_at
             HAVING count(*) > 1"""),
        ("uq_docid_room_slot", "medic",
         f"""SELECT min(a.doctor) AS who, a.starts_at AS starts_at, count(*) AS n
               FROM appointments a
              WHERE a.status IN {act_sql} AND a.doctor_id IS NOT NULL
              GROUP BY a.doctor_id, COALESCE(a.room_id, ''), a.starts_at
             HAVING count(*) > 1"""),
        ("uq_patient_slot", "pacient",
         f"""SELECT min(p.name) AS who, a.starts_at AS starts_at, count(*) AS n
               FROM appointments a JOIN patients p ON p.id = a.patient_id
              WHERE a.status IN {act_sql} AND a.patient_id IS NOT NULL
              GROUP BY a.patient_id, a.starts_at HAVING count(*) > 1"""),
    )

# Что реально лежит в базе: спрашивать СУБД, а не помнить, что сделали, — иначе баннер обещал бы
# директору непроверенное.
_UQ_STATE = ("SELECT name AS name, COALESCE(sql,'') AS sql "
             "FROM sqlite_master WHERE type='index' AND name IN ("
             + ",".join(f"'{n}'" for n in (*_UQ_SLOT, *_UQ_RETIRED)) + ")")


async def _slot_conflicts(act_sql: str = _ACT_SQL) -> dict[str, list[dict]]:
    """Конфликтующие слоты под предикатом, по каждому индексу: ступень у каждого своя."""
    out: dict[str, list[dict]] = {}
    for name, kind, sql in _slot_conflict_sql(act_sql):
        out[name] = [{"kind": kind, "who": r.get("who") or "",
                      "when": r["starts_at"], "n": int(r["n"])}
                     for r in await _fetch(sql)]
    return out


def _slot_rows(by_index: dict[str, list[dict]]) -> list[dict]:
    """Один список для директора: врач по имени и по id схлопываются, пациент с врачом — нет."""
    seen: dict[tuple, dict] = {}
    for rows in by_index.values():
        for r in rows:
            key = (r["kind"], r["who"], r["when"])
            prev = seen.get(key)
            if prev is None or r["n"] > prev["n"]:
                seen[key] = dict(r)
    return sorted(seen.values(),
                  key=lambda x: (str(x["when"]), x["kind"], x["who"]))


async def _uq_index_state() -> dict[str, str]:
    """Имя слотового индекса → текст его определения, ПО ФАКТУ в базе. Вместе
    с действующими сюда попадают и снятые с вооружения (`_UQ_RETIRED`)."""
    return {r["name"]: str(r["sql"] or "")
            for r in await _fetch(_UQ_STATE)}


# Статусы предиката: сверяется набор, а не слово-различитель — при третьей ступени слово перестало бы
# различать предикаты, и индексы молча перекладывались бы на каждом старте.
_UQ_WORD = re.compile(r"'([a-z_]+)'")


def _uq_statuses(sql: str) -> frozenset:
    return frozenset(_UQ_WORD.findall(sql or ""))


def _uq_matches(state: dict[str, str], act_sql: str) -> bool:
    """Все три индекса на месте и ровно с тем предикатом, который заказан.

    Сверять побайтово нельзя: SQLite хранит текст CREATE таким, каким его
    прислала версия программы, клавшая индекс, а отступы и перенос строк у
    версий разные. Поэтому сверяется набор статусов: в определении слотового
    индекса других строк в кавычках нет.
    """
    want = _uq_statuses(act_sql)
    return all(name in state and _uq_statuses(state[name]) == want
               for name in _UQ_SLOT)


# Как назвать проверку директору; рядом с _UQ_SLOT: разъедься они, баннер назвал бы не ту проверку.
_UQ_RO = {
    "uq_doc_room_slot": "aceeași oră la același medic",
    "uq_patient_slot": "aceeași oră la același pacient",
    "uq_docid_room_slot": "aceeași oră la medicul redenumit",
}

_UQ_WAS = {new: old for old, new in _UQ_RETIRED.items()}


def _uq_stale(state: dict[str, str]) -> list[str]:
    return [name for name in _UQ_RETIRED if name in state]


def _uq_gone(state: dict[str, str]) -> list[str]:
    """Слотовые индексы, которых в базе нет вовсе: узкий предикат — не «защиты нет»."""
    # пока преемник не лёг, его работу делает прежний индекс — он строже
    return [name for name in _UQ_SLOT
            if name not in state and _UQ_WAS.get(name) not in state]


def uq_gone_ro(gone: list[str]) -> str:
    """Пропавшие проверки словами, для летописи и баннера."""
    return ", ".join(_UQ_RO.get(name, name) for name in gone)


# Числительные словами: «lipsesc 2 verificări» читается как машинный текст ровно
# там, где от строки требуется доверие директора.
_RO_COUNT = {1: "una", 2: "două", 3: "trei", 4: "patru", 5: "cinci"}


def uq_event_text(level: str, gone: list[str], rows_n: int) -> str:
    """Строка летописи о страховке на три исхода: собирается короткой, а не режется по `EVENT_TEXT_MAX`."""
    tail = " — este nevoie de suport tehnic"
    if level == UQ_UNKNOWN:
        # о самих проверках ни слова — состояние не прочитано; поддержка не первый совет:
        # причина бывает разовой (база занята, диск), следующий старт скажет сам
        return ("Actualizare: starea verificărilor împotriva programărilor "
                "duble nu a putut fi citită — reporniți programul, iar dacă "
                "mesajul revine, este nevoie de suport tehnic")
    if level == UQ_BROKEN:
        n = len(gone)
        if n >= UQ_SLOT_COUNT:
            # Единственный случай, где имена не нужны: не хватает ВСЕХ.
            return (f"Actualizare: niciuna dintre cele {UQ_SLOT_COUNT} "
                    f"verificări împotriva programărilor duble nu este în "
                    f"evidență{tail}")
        head = (f"Actualizare: din {UQ_SLOT_COUNT} verificări împotriva "
                f"programărilor duble "
                f"{'lipsește' if n == 1 else 'lipsesc'} "
                f"{_RO_COUNT.get(n, n)}")
        full = f"{head}: {uq_gone_ro(gone)}{tail}"
        # не мёртвая ветка: четвёртая проверка или длинное имя сделают перечисление длиннее потолка
        return full if len(full) <= EVENT_TEXT_MAX else head + tail
    if not rows_n:
        # конфликтных часов нет — шаг упёрся не в данные (это в логе); «0 ore» осталось бы в летописи
        # навсегда враньём про картотеку
        return ("Actualizare: protecția extinsă nu a putut fi aplicată — "
                "protecția de dinainte a rămas activă")
    what = f"{rows_n} ore au" if rows_n != 1 else "O oră are"
    return (f"Actualizare: {what} mai multe programări active — "
            f"protecția extinsă nu a putut fi aplicată")


# Строки самолечения и снятия метки — рядом с `uq_event_text` и по той же
# причине: у них общий потолок длины, и мерить их нужно всем списком сразу.
UQ_REPAIR_TEXT = {
    UQ_REPAIR_GONE: "Verificările împotriva programărilor duble lipseau din "
                    "evidență și au fost restabilite",
    UQ_REPAIR_NARROW: "Verificările împotriva programărilor duble erau mai "
                      "restrânse decât trebuie și au fost extinse",
}
UQ_CLEARED_TEXT = ("Orele duble au fost separate — protecția programărilor "
                   "este completă din nou")
# Метка снимается и после исходов без конфликтных часов: одна строка на оба случая записала бы
# клинике разведение, которого не было. Сколько часов было, знает сама метка (`level:rows`).
UQ_COMPLETE_TEXT = ("Protecția programărilor împotriva orelor duble este "
                    "completă din nou")


def _uq_mark_rows(mark: str | None) -> int:
    """Сколько конфликтных часов насчитал прошлый старт; -1 — метка «1» без вердикта, это не ноль."""
    text = str(mark or "")
    if ":" not in text:
        return -1
    try:
        return int(text.rsplit(":", 1)[1])
    except ValueError:
        return -1


def _uq_at_least(state: dict[str, str], name: str, act_sql: str) -> bool:
    """Индекс в базе не уже предиката: более широкий своими данными доказал, что широкий выполним."""
    return name in state and _uq_statuses(state[name]) >= _uq_statuses(act_sql)


async def _apply_uq_indexes(plan: dict[str, str]) -> None:
    """Переложить индексы по одному, каждый своим try: отказ одного не уносит соседей и старт."""
    for name, act_sql in plan.items():
        steps = _uq_slot_sql(act_sql, (name,))
        try:
            for sql in steps:
                await db._CONN.execute(sql)
            await db._CONN.commit()
        except Exception as e:  # noqa: BLE001 — соседей это не касается
            log.error("uq-индекс %s (%s) не лёг: %r", name, act_sql, e)


async def _retire_old_uq() -> None:
    """Снять прежние индексы врача там, где преемник уже лежит и не уже.
    Каждый своим try: отказ не трогает ни соседа, ни старт."""
    state = await _uq_index_state()
    for old, new in _UQ_RETIRED.items():
        if old not in state or new not in state:
            continue
        if not _uq_statuses(state[new]) >= _uq_statuses(state[old]):
            continue
        try:
            await db._CONN.execute(f"DROP INDEX IF EXISTS {old}")
            await db._CONN.commit()
        except Exception as e:  # noqa: BLE001 — старт важнее
            log.error("прежний uq-индекс %s не снят: %r", old, e)


async def _slot_guard_apply(repair: str = "") -> None:
    """Положить страховочные индексы лестницей, не рискуя стартом; визиты сами не разводятся и не удаляются."""
    _SLOT_GUARD["ran"] = True
    try:
        # едет значение метки, а не «была ли»: в нём счётчик конфликтных часов прошлого старта
        mark = await get_meta(UQ_PENDING_KEY)
    except Exception as e:  # noqa: BLE001 — база не отвечает; старт важнее
        log.error("метка %s не прочитана: %r", UQ_PENDING_KEY, e)
        mark = None
    # метка — до работы, снятие — после проверенного успеха: падение где угодно (и убитый процесс
    # между DROP и CREATE) оставляет её, и следующий старт доделает
    try:
        await set_meta(UQ_PENDING_KEY, "1")
    except Exception as e:  # noqa: BLE001
        log.error("метка %s не поставлена: %r", UQ_PENDING_KEY, e)
    rows: list[dict] = []
    try:
        state = await _uq_index_state()
        choice: dict[str, str] = {}
        left = list(_UQ_SLOT)
        for i, step in enumerate(_UQ_LADDER):
            if not left:
                break                # всем троим ступень нашлась на верхних
            conflicts = await _slot_conflicts(step)
            if i == 0:
                # Директору показываем конфликты ШИРОКОЙ ступени: их разведение
                # возвращает полную защиту, и они включают в себя конфликты всех
                # ступеней ниже. Список того, что чинить, обязан быть один.
                rows = _slot_rows(conflicts)
            for name in list(left):
                if not conflicts.get(name):
                    choice[name] = step
                    left.remove(name)
        if left:
            # без DROP: выполнимость CREATE не установлена ни на одной ступени, а снесённое не вернётся
            log.error("не кладутся ни на одной ступени: %s (%d конфликтных "
                      "слотов) — прежние оставлены как есть", ", ".join(left),
                      len(rows))
        # правильные и более широкие не трогаем: DROP+CREATE — окно, в котором защиты нет
        plan = {name: act for name, act in choice.items()
                if not _uq_at_least(state, name, act)}
        if plan:
            await _apply_uq_indexes(plan)
        await _retire_old_uq()
    except Exception as e:  # noqa: BLE001 — этот шаг НИКОГДА не роняет старт
        log.exception("страховочные uq-индексы: шаг не выполнен (%r)", e)
    await _slot_guard_verdict(rows, mark, repair)


async def _slot_guard_verdict(rows: list[dict], mark: str | None,
                              repair: str = "") -> None:
    """Сказать о страховке только проверенное — спросив базу, а не поверив своему CREATE."""
    unknown = False
    try:
        state = await _uq_index_state()
    except Exception as e:  # noqa: BLE001 — не знаем состояния = говорим об этом
        log.error("состояние uq-индексов не прочитано: %r", e)
        state, unknown = {}, True
    # «не прочитали» не бывает и успехом (снятая метка, погашенный баннер); условие явное,
    # хотя пустое состояние и так не совпадёт
    if (not unknown and not rows and _uq_matches(state, _ACT_SQL)
            and not _uq_stale(state)):
        await _slot_guard_clear(mark, repair)
        return
    gone = [] if unknown else _uq_gone(state)
    level = UQ_UNKNOWN if unknown else (UQ_BROKEN if gone else UQ_NARROW)
    _SLOT_GUARD.update(pending=True, level=level, rows=rows, gone=gone)
    if level == UQ_NARROW:
        log.error("полная защита слота не встала: конфликтных слотов %d", len(rows))
    elif level == UQ_BROKEN:
        log.error("СЛОТОВЫХ ИНДЕКСОВ НЕТ В БАЗЕ: %r (на месте: %r)",
                  gone, sorted(state))
    else:
        log.error("состояние слотовых индексов НЕИЗВЕСТНО: база не ответила")
    try:
        await set_meta(UQ_PENDING_KEY, f"{level}:{len(rows)}")
    except Exception as e:  # noqa: BLE001 — метка уже стоит с «1», это уточнение
        log.error("метка %s не уточнена: %r", UQ_PENDING_KEY, e)
    if mark is not None:
        # строка в летопись — один раз на вмешательство: баннер висит и так
        return
    # Текст — в `uq_event_text`, одним куском на все исходы: он же и единственное
    # место, где видно, что строка обязана уместиться в потолок летописи.
    await log_clinic_event("uq_guard", uq_event_text(level, gone, len(rows)))


async def _slot_guard_clear(mark: str | None, repair: str = "") -> None:
    """Широкие индексы легли и проверены; что было, говорит счётчик в значении метки."""
    _SLOT_GUARD.update(pending=False, level="", rows=[], gone=[])
    try:
        await del_meta(UQ_PENDING_KEY)
    except Exception as e:  # noqa: BLE001 — метка переживёт до следующего старта
        log.error("метка %s не снята: %r", UQ_PENDING_KEY, e)
        return
    if repair:
        # самолечение без метки (внешняя правка базы, чужая копия): баннер не нужен, но след обязан быть;
        # причину знает тот, кто читал состояние до работы
        log.warning("слотовые индексы восстановлены на старте (%s)", repair)
        await log_clinic_event("uq_guard", UQ_REPAIR_TEXT[repair])
        return
    if mark is None:
        return                       # обычная миграция, рассказывать нечего
    # «часы разведены» — только там, где часы были; ноль и метка без счётчика — разводить было нечего
    n = _uq_mark_rows(mark)
    log.warning("полная защита слота восстановлена (конфликтных часов было: %s)",
                n if n >= 0 else "неизвестно")
    await log_clinic_event("uq_guard",
                           UQ_CLEARED_TEXT if n > 0 else UQ_COMPLETE_TEXT)


async def _slot_guard_startup() -> None:
    """Страховка сверяется на каждом старте, не только по метке: база без индексов и метки молчала бы."""
    if _SLOT_GUARD["ran"]:
        return                       # шаг 4 уже отработал в этом запуске
    if await get_meta(UQ_PENDING_KEY) is not None:
        # Метка с прошлого старта: клиника могла развести записи руками, и тогда
        # широкие индексы встанут сами.
        await _slot_guard_apply()
        return
    try:
        state = await _uq_index_state()
    except Exception as e:  # noqa: BLE001 — состояние не прочиталось; старт важнее
        log.error("состояние uq-индексов на старте не прочитано: %r", e)
        return
    if _uq_matches(state, _ACT_SQL):
        if _uq_stale(state):
            # прежние индексы вернула старая версия после отката: снять их — не починка, без летописи
            await _slot_guard_apply()
        return                       # всё на месте — обычный старт
    # причина — отсюда: только до работы видно, пропали индексы или были уже ожидаемого
    why = UQ_REPAIR_GONE if _uq_gone(state) else UQ_REPAIR_NARROW
    log.error("слотовые индексы не на месте (%r, %s) — восстанавливаю",
              sorted(state), why)
    await _slot_guard_apply(repair=why)


async def _book(pid: int, service: str, doctor: str, starts_at: datetime,
                source: str, doctor_id: str | None, service_id: str | None,
                duration_min: int, rooms: dict | None = None,
                room: str | None = None, hold: int | None = None, was: dict | None = None) -> int | str | None:
    """Визит пациенту, уже известному по id; ответы — как у create_appointment."""
    async with _slot_lock():
        return await _book_locked(pid, service, doctor, starts_at, source,
                                  doctor_id, service_id, duration_min,
                                  rooms=rooms, room=room, hold=hold, was=was)


# вписать пациента в бронь нельзя: её уже заполнили, сняли или перенесли
HOLD_REFUSALS = ("hold_taken", "hold_gone", "appt_moved")
_HOLD_LIVE = "source = 'note' AND rez_id IS NOT NULL AND status = 'confirmed'"


async def hold_row(appt_id: int) -> dict | None:
    """Строка журнала с полями брони; бронь ли это — `core.visits.is_hold`."""
    rows = await _fetch(
        """SELECT id, patient_id, doctor, doctor_id, starts_at, duration_min, status, source,
                  room_id, cancel_by, rez_id, rez_by, rez_name
           FROM appointments WHERE id = ?""", appt_id)
    return rows[0] if rows else None


async def _hold_refusal(appt_id: int, was: dict | None = None) -> str:
    """Почему в бронь уже не вписать пациента: код из HOLD_REFUSALS, «» — можно; `was` — какой её видели. Под _slot_lock."""
    from ..core.visits import is_hold
    r = await hold_row(appt_id)
    if r and r["rez_id"] and r["source"] != "note":
        return "hold_taken"
    if not (r and is_hold(r) and r["status"] == "confirmed"):
        return "hold_gone"
    return "appt_moved" if db.appt_changed(r, was) == "moved" else ""


async def _book_locked(pid: int, service: str, doctor: str, starts_at: datetime,
                       source: str, doctor_id: str | None,
                       service_id: str | None,
                       duration_min: int, rooms: dict | None = None,
                       room: str | None = None, hold: int | None = None, was: dict | None = None) -> int | str | None:
    """Тело записи, только под _slot_lock (не реентерабелен); `hold` — бронь, в строку которой ложится визит."""
    if hold is not None and (code := await _hold_refusal(hold, was)):
        return code
    # окно записи, импорт и Google приносят номер фиши, найденный раньше: её могли успеть обезличить
    if await _fetch(f"SELECT 1 FROM patients WHERE id = ? AND {ERASED_SQL}", pid):
        return "pick_gone"
    # занятость пациента — заранее и первой: она точнее конфликта врача, а под замком надёжна, как индекс
    if await _patient_busy(pid, doctor_id, doctor, starts_at, duration_min, exclude_id=hold):
        return "dup"
    # интервальная проверка: uq-индексы ловят только одинаковые старты,
    # пересечение 10:00(60') с 10:30(60') обязано отсекаться здесь
    lane = await _pick_room(doctor_id, doctor, starts_at, duration_min,
                            rooms, room, exclude_id=hold)
    if lane is None:
        return None
    if hold is not None:
        return await _fill_hold(hold, pid, service, doctor, starts_at, source, doctor_id,
                                service_id, duration_min, rooms, lane)
    try:
        cur = await db._CONN.execute(
            """INSERT INTO appointments(patient_id, service, doctor, starts_at,
                                        source, doctor_id, service_id,
                                        duration_min, room_id, room, created_at)
               VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (pid, service, doctor, _iso(starts_at), source,
             doctor_id, service_id, duration_min, lane or None,
             _room_label(rooms, lane), _utcnow_iso()),
        )
        await db._CONN.commit()
        appt_id = cur.lastrowid
        await cur.close()
        await _log_booking(pid, service, doctor, starts_at, source,
                           CONTROL_NAME if lane == CONTROL_LANE else "")
        return appt_id
    except db._SQ.IntegrityError as e:
        await db._CONN.rollback()
        # страховка на случай гонки мимо замка. Текст SQLite —
        # «UNIQUE constraint failed: appointments.patient_id,
        # appointments.starts_at», имени индекса в нём НЕТ.
        return "dup" if "patient_id" in str(e) else None


async def _fill_hold(hold: int, pid: int, service: str, doctor: str, starts_at: datetime,
                     source: str, doctor_id: str | None, service_id: str | None,
                     duration_min: int, rooms: dict | None, lane: str) -> int | str | None:
    """Бронь становится визитом той же строкой: час ни на миг не свободен. Под _slot_lock."""
    from ..core.visits import hold_place
    try:
        # created_at — время записи пациента, не брони: по нему SMS решает, поздно ли напоминать
        n = await _execute(
            f"""UPDATE appointments SET patient_id = ?, service = ?, doctor = ?, starts_at = ?,
                       source = ?, doctor_id = ?, service_id = ?, duration_min = ?, room_id = ?, room = ?,
                       created_at = ?
                 WHERE id = ? AND {_HOLD_LIVE}""",
            pid, service, doctor, _iso(starts_at), source, doctor_id, service_id, duration_min,
            lane or None, _room_label(rooms, lane), _utcnow_iso(), hold)
    except db._SQ.IntegrityError as e:
        await db._CONN.rollback()
        return "dup" if "patient_id" in str(e) else None
    if not n:
        return await _hold_refusal(hold) or "hold_gone"
    await _log_booking(pid, service, doctor, starts_at, source,
                       CONTROL_NAME if lane == CONTROL_LANE else "")
    # без имени пациента: оно в летописи фиши
    await log_clinic_event("rezervare", "Rezervare completată cu pacient: "
                           + hold_place(doctor, starts_at, duration_min), _actor_now())
    return hold


async def _patient_busy_at(pid: int, starts_at: datetime,
                           exclude_id: int | None = None) -> bool:
    """Запись пациента ровно на этот старт, под _slot_lock; при переносе `exclude_id` — иначе найдёт себя."""
    rows = await _fetch(
        f"""SELECT id FROM appointments
           WHERE patient_id = ? AND starts_at = ? AND status IN {_ACT_SQL}
           LIMIT 2""",
        pid, (_iso(starts_at)),
    )
    return any(r["id"] != exclude_id for r in rows)


async def _patient_busy(pid: int, doctor_id: str | None, doctor: str,
                        starts_at: datetime, duration_min: int,
                        exclude_id: int | None = None) -> bool:
    """Тот же старт у кого угодно либо пересечение по минутам у ЭТОГО врача (у разных не ищем)."""
    if await _patient_busy_at(pid, starts_at, exclude_id):
        return True
    return any(r["patient_id"] == pid for r in await _doctor_overlaps(
        doctor_id, doctor, starts_at, duration_min, exclude_id))


async def _doctor_overlaps(doctor_id: str | None, doctor: str,
                           starts_at: datetime, duration_min: int,
                           exclude_id: int | None = None) -> list:
    from datetime import timedelta
    pad = timedelta(minutes=240)
    rows = await _fetch(
        f"""SELECT id, patient_id, starts_at, duration_min, room_id, source
           FROM appointments
           WHERE (doctor_id = ? OR (doctor_id IS NULL AND doctor = ?))
             AND status IN {_ACT_SQL} AND starts_at >= ? AND starts_at < ?""",
        doctor_id or "", doctor, _iso(starts_at - pad), _iso(starts_at + pad),
    )
    end = starts_at + timedelta(minutes=duration_min)
    return [r for r in rows
            if r["id"] != exclude_id and r["starts_at"] < end
            and starts_at < r["starts_at"] + timedelta(
                minutes=int(r["duration_min"] or 60))]


# Дорожка Control врача (галочка «Programări paralele»): не кабинет, а место для
# короткого приёма параллельно основному. Значение не может совпасть с `r-…`
# из `eng.room_key`, в справочник `rooms` не попадает; колонка `room_id` та же,
# индексы те же. Старая версия читает его первым кабинетом врача.
CONTROL_LANE = "~control"
CONTROL_NAME = "Control"
# Имя основной дорожки у врача без кабинетов, когда рядом есть Control.
MAIN_NAME = "Principal"


def _lane(room_id: str | None, own: tuple) -> str:
    """Кабинет, который запись занимает: свой, пока числится за врачом, иначе первый.
    Дорожка Control — всегда своя: запись в ней не ложится поверх основной."""
    if room_id == CONTROL_LANE:
        return CONTROL_LANE
    return room_id if room_id in own else (own[0] if own else "")


def _room_label(rooms: dict | None, lane: str | None) -> str:
    if lane == CONTROL_LANE:
        return CONTROL_NAME
    return str(((rooms or {}).get("names") or {}).get(lane, "")) if lane else ""


def _plan_now(rooms: dict | None) -> tuple[tuple, bool]:
    """Кабинеты врача и его галочка Control на этот момент (`eng.room_plan`): под замком
    брони — нынешние, а не снятые до замка."""
    plan = rooms or {}
    own = plan["own_now"]() if callable(plan.get("own_now")) else plan.get("own")
    ctl = plan["control_now"]() if callable(plan.get("control_now")) else plan.get("control")
    return tuple(own or ()), bool(ctl)


async def _pick_room(doctor_id: str | None, doctor: str, starts_at: datetime,
                     duration_min: int, rooms: dict | None = None,
                     room: str | None = None, prefer: str | None = None,
                     exclude_id: int | None = None,
                     note: bool = False) -> str | None:
    """В какой кабинет врача ложится интервал; None — некуда. Назначенный `room` другим
    не подменяется. Под _slot_lock, когда за ответом следует запись.
    Кабинеты и галочка Control — нынешние (`own_now`, `control_now`), а не снятые до
    замка: смена кабинетов врача, прошедшая, пока запись ждала замка, иначе дала бы
    ей убранный кабинет."""
    own, ctl = _plan_now(rooms)
    if room == CONTROL_LANE:
        if not ctl:
            return None
    elif room and room not in own:
        return None
    busy = await _doctor_overlaps(doctor_id, doctor, starts_at, duration_min,
                                  exclude_id)
    if busy and (note or any(r["source"] == "note" for r in busy)):
        return None
    taken = {_lane(r["room_id"], own) for r in busy}
    if room:
        return None if room in taken else room
    # Автовыбор дорожку Control не видит: в неё кладёт только явный выбор
    # человека (`room`), иначе запись на занятый час молча уехала бы в Control
    # вместо отказа. Исключение — `prefer`: запись, которая УЖЕ стоит в Control
    # (перенос у того же врача, возврат статуса), держит свою дорожку.
    keep = prefer and (prefer in own or (prefer == CONTROL_LANE and ctl))
    order = ([prefer] if keep else []) + list(own or ("",))
    return next((x for x in order if x not in taken), None)


async def _conflicts(doctor_id: str | None, doctor: str, starts_at: datetime,
                     duration_min: int, exclude_id: int | None = None,
                     rooms: dict | None = None, room: str | None = None,
                     note: bool = False) -> bool:
    """Некуда ли поставить интервал у этого врача. Вызывать ПОД _slot_lock —
    уникальные индексы ловят только совпадающие старты."""
    return await _pick_room(doctor_id, doctor, starts_at, duration_min, rooms,
                            room, exclude_id=exclude_id, note=note) is None


async def room_busy(room_id: str | None, starts_at: datetime, duration_min: int,
                    doctor_id: str | None, rooms: dict | None,
                    exclude_id: int | None = None) -> bool:
    """Запись ДРУГОГО врача в этом кабинете в это время: повод предупредить, не отказать."""
    from datetime import timedelta
    if not room_id or room_id == CONTROL_LANE:
        return False
    by_doctor = (rooms or {}).get("by_doctor") or {}
    pad = timedelta(minutes=240)
    rows = await _fetch(
        f"""SELECT id, doctor_id, starts_at, duration_min, room_id
           FROM appointments
           WHERE doctor_id IS NOT NULL AND doctor_id != ? AND source != 'note'
             AND status IN {_ACT_SQL} AND starts_at >= ? AND starts_at < ?""",
        doctor_id or "", _iso(starts_at - pad), _iso(starts_at + pad),
    )
    end = starts_at + timedelta(minutes=duration_min)
    return any(
        r["id"] != exclude_id and r["starts_at"] < end
        and starts_at < r["starts_at"] + timedelta(
            minutes=int(r["duration_min"] or 60))
        and _lane(r["room_id"],
                  tuple(by_doctor.get(r["doctor_id"]) or ())) == room_id
        for r in rows)


async def appt_room_busy(appt_id: int, rooms: dict | None) -> bool:
    """`room_busy` для уже стоящей записи."""
    rows = await _fetch(
        """SELECT doctor_id, starts_at, duration_min, room_id
           FROM appointments WHERE id = ?""", appt_id)
    if not rows or not rows[0]["room_id"]:
        return False
    r = rows[0]
    return await room_busy(r["room_id"], r["starts_at"],
                           int(r["duration_min"] or 60), r["doctor_id"], rooms,
                           exclude_id=appt_id)


async def slot_probe(doctor_id: str | None, doctor: str, starts_at: datetime,
                     duration_min: int, rooms: dict | None = None,
                     room: str | None = None, exclude_id: int | None = None,
                     pid: int | None = None) -> dict:
    """Занятость «на сухую», без замка и без записи: для предпросмотра."""
    lane = await _pick_room(doctor_id, doctor, starts_at, duration_min, rooms,
                            room, exclude_id=exclude_id)
    return {
        "free": lane is not None, "room": lane,
        "room_busy": bool(lane) and await room_busy(
            lane, starts_at, duration_min, doctor_id, rooms, exclude_id),
        "dup": pid is not None and await _patient_busy(
            pid, doctor_id, doctor, starts_at, duration_min, exclude_id),
    }
