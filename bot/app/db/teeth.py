"""Одонтограмма: зубы, история зубов по состояниям, мосты."""
from __future__ import annotations

from datetime import datetime, timezone

from .. import db
from .conn import _fetch, _iso, _parse_dt, _utcnow_iso, get_meta, log
from .events import log_event
from .patients import patient_gone
from .slots import _slot_lock


# Ключ schema_meta: с какого мгновения `teeth_history` полная (ставит шаг 6).
TEETH_HIST_SINCE = "teeth_hist_since"


async def teeth_map(pid: int) -> dict:
    rows = await _fetch(
        """SELECT tooth, state, note, doctor, surfaces, surface_states, marks,
                  updated_at FROM teeth WHERE patient_id = ?""",
        pid)
    return {r["tooth"]: r for r in rows}


async def teeth_hist_since() -> datetime | None:
    """Начало истории зубов (UTC); None — метки нет, и тогда карту на дату не
    знаем НИКОГДА: «нет данных» честнее догадки."""
    v = await get_meta(TEETH_HIST_SINCE)
    try:
        return _parse_dt(v) if v else None
    except ValueError:
        log.warning("%s unreadable: %r", TEETH_HIST_SINCE, v)
        return None


async def teeth_map_at(pid: int, before: datetime) -> dict:
    """Карта зубов (вид `teeth_map`) до мгновения `before`; верна с `teeth_hist_since()` — сверяет вызывающий."""
    # последний снимок — по id, а не по `at`: id растёт и там, где часы машины шагнули назад
    rows = await _fetch(
        """SELECT tooth, state, note, doctor, surfaces, surface_states, marks,
                  at AS updated_at FROM teeth_history
           WHERE id IN (SELECT MAX(id) FROM teeth_history
                        WHERE patient_id = ? AND at < ? GROUP BY tooth)
             AND state IS NOT NULL""", pid, _iso(before))
    return {r["tooth"]: r for r in rows}


async def teeth_history_rows(pid: int) -> list:
    """История зубов пациента целиком, по порядку записи — выгрузка по 195-му
    (состав выгрузки = состав удаления, `_PATIENT_CHILD_TABLES`). `state`
    None — строки зуба не было (здоров); `src` 'base' — снимок шага 6."""
    return await _fetch(
        """SELECT tooth, at, state, note, doctor, surfaces, surface_states, marks, src
           FROM teeth_history WHERE patient_id = ? ORDER BY id""", pid)


async def bridges_removed_rows(pid: int) -> list:
    """Снятые мосты пациента — выгрузка по 195-му, как `teeth_history_rows`."""
    return await _fetch(
        """SELECT bridge_id, teeth, material, doctor, created_at, removed_at
           FROM bridges_removed WHERE patient_id = ? ORDER BY id""", pid)


async def bridges_at(pid: int, before: datetime) -> list:
    """Мосты (вид `bridges`), стоявшие до мгновения `before`: поставленные
    раньше и ещё стоящие плюс снятые позже. Мост, снятый до начала истории,
    к такому мгновению уже не стоял — для дат после `teeth_hist_since()`
    ответ полный."""
    b = _iso(before)
    return await _fetch(
        """SELECT id, teeth, material, doctor, created_at FROM bridges
           WHERE patient_id = ? AND created_at < ?
           UNION ALL
           SELECT bridge_id AS id, teeth, material, doctor, created_at
           FROM bridges_removed
           WHERE patient_id = ? AND created_at < ? AND removed_at >= ?
           ORDER BY id""", pid, b, pid, b, b)


async def set_tooth(pid: int, tooth: int, state: str, note: str,
                    doctor: str = "", surfaces: str | None = None,
                    sfmap: dict | None = None, state0: str | None = None,
                    marks: list | None = None) -> bool:
    """Запись одного зуба под замком пачки (`set_teeth`); False — фишу обезличили, пока запись его ждала."""
    async with _slot_lock():
        if await patient_gone(pid):
            return False
        rows = await _fetch(
            """SELECT state, note, doctor, surfaces, surface_states, marks FROM teeth
               WHERE patient_id = ? AND tooth = ?""", pid, tooth)
        row, txt = _tooth_next(rows[0] if rows else None, tooth, state, note, doctor,
                               surfaces, sfmap, state0, marks)
        await _put_tooth(pid, tooth, row, _utcnow_iso())
        await db._CONN.commit()
        await log_event(pid, "tooth", txt, tooth=tooth)
    return True


async def _put_tooth(pid: int, tooth: int, row: dict | None, at: str) -> None:
    """Строка зуба и снимок в `teeth_history` одной транзакцией, без commit (его делает вызывающий)."""
    v = (row["state"], row["note"], row["doctor"], row["surfaces"],
         row["surface_states"], row["marks"]) if row else (None, "", "", "", "", "")
    await db._CONN.execute(
        """INSERT INTO teeth_history(patient_id, tooth, at, state, note, doctor,
                                     surfaces, surface_states, marks)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)""", (pid, tooth, at, *v))
    if row is None:
        await db._CONN.execute("DELETE FROM teeth WHERE patient_id = ? AND tooth = ?",
                            (pid, tooth))
        return
    await db._CONN.execute(
        """INSERT INTO teeth(patient_id, tooth, state, note, doctor, surfaces,
                             surface_states, marks, updated_at)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(patient_id, tooth) DO UPDATE
             SET state = excluded.state, note = excluded.note,
                 doctor = excluded.doctor, surfaces = excluded.surfaces,
                 surface_states = excluded.surface_states,
                 marks = excluded.marks,
                 updated_at = excluded.updated_at""",
        (pid, tooth, row["state"], row["note"], row["doctor"], row["surfaces"],
         row["surface_states"], row["marks"], at))


async def set_teeth(pid: int, items: list[dict]) -> int | str | None:
    """Запись зубов пачкой: None — записаны все; 'erased' — фишу обезличили; номер — зуб, изменившийся после `base`, и не записано ничего."""
    from ..teeth_svg import tooth_fields
    nums = [it["tooth"] for it in items]
    async with _slot_lock():
        if await patient_gone(pid):
            return "erased"
        rows = await _fetch(
            f"""SELECT tooth, state, note, doctor, surfaces, surface_states, marks
                FROM teeth WHERE patient_id = ? AND tooth IN ({','.join('?' * len(nums))})""",
            pid, *nums)
        prev = {r["tooth"]: r for r in rows}
        for it in items:
            if not _same_tooth(tooth_fields(prev.get(it["tooth"])), it["base"]):
                return it["tooth"]
        plan = [(it["tooth"], *_tooth_next(prev.get(it["tooth"]), it["tooth"], it["state"],
                                           it["note"], it["doctor"], it["surfaces"], it["sfmap"],
                                           it["state0"], it["marks"]))
                for it in items]
        at = _utcnow_iso()
        # соединение общее: чужой commit между нашими await запишет часть пачки раньше — разорвёт её
        # только ошибка диска посреди записи; риск принят, своего соединения ради этого окна нет
        try:
            for tooth, row, _txt in plan:
                await _put_tooth(pid, tooth, row, at)
            await db._CONN.commit()
        except Exception:
            await db._CONN.rollback()
            raise
        for tooth, _row, txt in plan:
            await log_event(pid, "tooth", txt, tooth=tooth)
    return None


def _same_tooth(cur: dict, base: dict) -> bool:
    """Выжимка строки (`tooth_fields`) против того, что экран прислал как
    `base`: отметки — набором, поверхности — без пустых значений."""
    return (cur["state"] == base["state"] and cur["note"] == base["note"]
            and cur["doctor"] == base["doctor"]
            and sorted(cur["mk"]) == sorted(base["marks"])
            and {k: v for k, v in cur["sfst"].items() if v}
            == {k: v for k, v in base["sfst"].items() if v})


async def preview_teeth(pid: int, items: list[dict]) -> dict:
    """Карта зубов (`teeth_map`) такой, какой её сделала бы запись `items`, —
    БЕЗ записи: ни строки зуба, ни летописи. Решает тот же `_tooth_next`, что
    у записи, поэтому предпросмотр экрана и записанное не расходятся."""
    tmap = await teeth_map(pid)
    now = datetime.now(timezone.utc)
    for it in items:
        n = it["tooth"]
        row, _txt = _tooth_next(tmap.get(n), n, it["state"], it["note"], it["doctor"],
                                it["surfaces"], it["sfmap"], it["state0"], it["marks"])
        if row is None:
            tmap.pop(n, None)
        else:
            tmap[n] = {"tooth": n, **row, "updated_at": now}
    return tmap


def _tooth_next(prev: dict | None, tooth: int, state: str, note: str, doctor: str,
                surfaces: str | None, sfmap: dict | None, state0: str | None,
                marks: list | None) -> tuple[dict | None, str]:
    """Решение записи зуба по прежней строке: (строка | None — удалить, строка летописи); None в поле — «не сообщали»."""
    # состояние в летопись — СЛОВОМ (см. log_event): «obturatie» и «lipsa» это
    # ключи одонтограммы, а строку читают регистратура и пациент в выгрузке
    from ..teeth_svg import (MARK_RO, STATE_RO, SURFACE_ORDER, SURFACE_STATES,
                            mark_list, pack_marks, pack_surfaces, surface_map,
                            surface_summary, tooth_state_of)
    if surfaces is None:
        surfaces = (prev["surfaces"] or "") if prev else ""
    # marks=None — экран не сообщал: отметка сохраняется (иначе сохранение фиши снимало бы «в лечении»);
    # снять все — пустой список
    marks = mark_list(marks if marks is not None
                      else (prev["marks"] or "") if prev else "")
    if sfmap is None:
        # буквы без карты: новая буква берёт состояние зуба, прежние держат свои, пока форма не сменила
        # состояние; «сменила» — факт формы (`state0`, что она показала), без него — сверка с записью
        was = state0 if state0 is not None else (prev["state"] if prev else "")
        keep = (surface_map(prev["state"], prev["surfaces"] or "",
                            prev["surface_states"] or "")
                if prev is not None and state == was else {})
        sfmap = {k: keep.get(k, state) for k in SURFACE_ORDER if k in surfaces}
    sfmap = {k: v for k, v in sfmap.items()
             if k in SURFACE_ORDER and v in SURFACE_STATES}
    # «ok» при карте — значение списка по умолчанию, не «зуб здоров»: «ok + M:carie» — кариес мезиально;
    # коронка, имплант, удаление сказаны про весь зуб и карту отменяют
    if state not in SURFACE_STATES and state != "ok":
        # поверхностей у состояния зуба нет, но буквы остаются (их печатает 043/e); карта формы
        # их назначает — так задают «поверхности под коронкой»
        if sfmap:
            surfaces = "".join(k for k in SURFACE_ORDER if k in sfmap)
        sfmap = {}
    elif (state in SURFACE_STATES and not sfmap and surfaces
            and prev is not None and prev["state"] not in SURFACE_STATES):
        # обратный переход: у состояния зуба карты нет по замыслу, и её молчание — не стирание:
        # новое состояние ложится на прежние буквы, иначе 043/e потеряла бы поражённые поверхности
        sfmap = {k: state for k in SURFACE_ORDER if k in surfaces}
    if sfmap:
        # до ветки удаления: иначе отмеченная поверхность пропала бы со строкой, а экран ответил «сохранено»
        state = tooth_state_of(sfmap, state)
    # отметка держит строку, как заметка и врач: «здоров, но в работе» — законная запись
    if state == "ok" and not note and not doctor and not marks:
        return None, f"Dinte {tooth}: {STATE_RO['ok']}"
    if state in SURFACE_STATES:
        # у поверхностного состояния буквы и карта — одно знание, поэтому буквы
        # ВЫЧИСЛЯЮТСЯ: сняли поражение с поверхности — ушла и буква
        surfaces = "".join(k for k in SURFACE_ORDER if k in sfmap)
    row = {"state": state, "note": note, "doctor": doctor, "surfaces": surfaces,
           "surface_states": pack_surfaces(sfmap), "marks": pack_marks(marks)}
    txt = f"Dinte {tooth}: {STATE_RO.get(state, state)}"
    # смесь — словами сейчас: «Carie (M), Obturație (OD)»; однородный зуб — прежний вид «Carie (MO)»
    parts = surface_summary(sfmap)
    if len(parts) > 1:
        txt = (f"Dinte {tooth}: "
               + ", ".join(f"{STATE_RO[st]} ({ls})" for st, ls in parts))
    elif surfaces:
        txt += f" ({surfaces})"
    # отметка — словом после находки: «Carie (MO) · În tratament»; записи без отметок не меняют вида
    for m in marks:
        txt += f" · {MARK_RO[m]}"
    if doctor:
        txt += f" · {doctor}"
    if note:
        txt += f" · {note}"
    return row, txt


# ---------- мосты (punte) ----------
# мост поверх зубов: состояние зуба не меняется — кариес под опорой и «lipsă» под промежутком остаются

async def bridges(pid: int) -> list:
    return await _fetch(
        """SELECT id, teeth, material, doctor, created_at
           FROM bridges WHERE patient_id = ? ORDER BY id""", pid)


def _bridge_words(teeth: list, material: str) -> str:
    """Мост словами для летописи: «Punte dentară 47–43 din zirconiu; stâlpi:
    47, 45, 43; intermediari: 46, 44». Летопись хранит ГОТОВУЮ строку навсегда
    (см. log_event), поэтому роли разворачиваются в слова здесь и сейчас."""
    span = f"{teeth[0][0]}–{teeth[-1][0]}"
    stalpi = ", ".join(str(n) for n, r in teeth if r == "stalp")
    corp = ", ".join(str(n) for n, r in teeth if r == "corp")
    out = f"Punte dentară {span}"
    if material:
        out += f" din {material}"
    out += f"; stâlpi: {stalpi}"
    if corp:
        out += f"; intermediari: {corp}"
    return out


async def add_bridge(pid: int, teeth: list, material: str,
                     doctor: str = "") -> int | str | None:
    """id — записан; 'dup' — зуб уже в другом мосту; 'erased' — фишу обезличили; `teeth` уже нормализован (`odontogram.bridge_norm`)."""
    from ..teeth_svg import pack_bridge, parse_bridge
    mine = {n for n, _r in teeth}
    # «зуб в одном мосту» держит только проверка+вставка (зубы — строкой, индекса нет):
    # без замка два сохранения оба увидели бы «свободно»
    async with _slot_lock():
        if await patient_gone(pid):
            return "erased"
        for row in await bridges(pid):
            if mine & {n for n, _r in parse_bridge(row["teeth"])}:
                return "dup"
        packed = pack_bridge(teeth)
        cur = await db._CONN.execute(
            """INSERT INTO bridges(patient_id, teeth, material, doctor,
                                   created_at) VALUES(?, ?, ?, ?, ?)""",
            (pid, packed, material, doctor, _utcnow_iso()))
        await db._CONN.commit()
        new_id = cur.lastrowid
        await cur.close()
        txt = _bridge_words(teeth, material)
        if doctor:
            txt += f" · {doctor}"
        await log_event(pid, "bridge", txt)
    return new_id


async def delete_bridge(bid: int, pid: int) -> bool:
    """Снять мост; строка летописи — после, и только если DELETE снял строку: log_event коммитится отдельно."""
    from ..teeth_svg import parse_bridge
    async with _slot_lock():
        rows = await _fetch(
            "SELECT teeth, material, doctor, created_at FROM bridges "
            "WHERE id = ? AND patient_id = ?", bid, pid)
        if not rows:
            return False
        # снятый мост — в bridges_removed той же транзакцией: карта на дату, когда он стоял, его рисует
        b = rows[0]
        try:
            await db._CONN.execute(
                """INSERT INTO bridges_removed(bridge_id, patient_id, teeth, material,
                                               doctor, created_at, removed_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?)""",
                (bid, pid, b["teeth"], b["material"], b["doctor"], _iso(b["created_at"]),
                 _utcnow_iso()))
            cur = await db._CONN.execute(
                "DELETE FROM bridges WHERE id = ? AND patient_id = ?", (bid, pid))
            n = cur.rowcount
            await cur.close()
            if n != 1:
                await db._CONN.rollback()
                return False
            await db._CONN.commit()
        except Exception:
            await db._CONN.rollback()
            raise
    t = parse_bridge(rows[0]["teeth"])
    span = f"{t[0][0]}–{t[-1][0]}" if t else "?"
    await log_event(pid, "bridge", f"Punte dentară {span} ștearsă")
    return True
