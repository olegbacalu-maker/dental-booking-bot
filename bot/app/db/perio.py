"""Пародонтограмма: осмотры и точки."""
from __future__ import annotations

from .. import db
from .conn import _execute, _fetch, _fetchval, _utcnow_iso
from .events import log_event
from .patients import patient_gone
from .slots import _slot_lock


# ---------- пародонтограмма (perio) ----------

async def perio_exams(pid: int) -> list:
    """Осмотры пациента, свежие сверху; `teeth` — счётчик измеренных зубов (как колонка экрана «28 dinți»)."""
    return await _fetch(
        """SELECT e.id, e.doctor, e.note, e.created_at,
                  COUNT(t.tooth) AS teeth
           FROM perio_exams e LEFT JOIN perio_teeth t ON t.exam_id = e.id
           WHERE e.patient_id = ?
           GROUP BY e.id, e.doctor, e.note, e.created_at
           ORDER BY e.created_at DESC, e.id DESC""", pid)


async def perio_exam(pid: int, eid: int) -> dict | None:
    """Шапка осмотра — всегда и по пациенту: id приходит из формы, иначе чужой осмотр открылся бы по адресу."""
    rows = await _fetch(
        """SELECT id, patient_id, doctor, note, created_at
           FROM perio_exams WHERE id = ? AND patient_id = ?""", eid, pid)
    return rows[0] if rows else None


async def perio_rows(eid: int) -> list:
    """Измерения одного осмотра, по порядку номеров зуба."""
    return await _fetch(
        """SELECT tooth, pd, rec, bop, mob, furc FROM perio_teeth
           WHERE exam_id = ? ORDER BY tooth""", eid)


async def perio_new(pid: int, doctor: str = "", note: str = "") -> int:
    """Новый (пустой) осмотр. Летопись пишется при СОХРАНЕНИИ измерений, а не
    здесь: пустой осмотр — это ещё не находка, а открытый лист."""
    cur = await db._CONN.execute(
        """INSERT INTO perio_exams(patient_id, doctor, note, created_at)
           VALUES(?, ?, ?, ?)""",
        (pid, doctor, note, _utcnow_iso()))
    await db._CONN.commit()
    new_id = cur.lastrowid
    await cur.close()
    return int(new_id)


async def perio_save(pid: int, eid: int, rows: list, covers: set,
                     doctor: str | None = None,
                     note: str | None = None) -> int | None:
    """Записать измерения осмотра (число зубов; None — фишу обезличили); стирается только `covers` минус присланные — разбор в perio.md."""
    from ..modules.patients.perio import ledger_words
    # сообщать нечего — ни записи, ни строки летописи: пустое сохранение — промах по кнопке
    if not rows and not covers and doctor is None and note is None:
        return 0
    keep = {int(r["tooth"]) for r in rows}
    async with _slot_lock():
        if await patient_gone(pid):
            return None
        for tooth in sorted(covers - keep):
            await _execute(
                "DELETE FROM perio_teeth WHERE exam_id = ? AND tooth = ?",
                eid, int(tooth))
        for r in rows:
            await _execute(
                """INSERT INTO perio_teeth(exam_id, tooth, pd, rec, bop, mob, furc)
                   VALUES(?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(exam_id, tooth) DO UPDATE SET
                     pd = excluded.pd, rec = excluded.rec, bop = excluded.bop,
                     mob = excluded.mob, furc = excluded.furc""",
                eid, int(r["tooth"]), r["pd_packed"], r["rec_packed"],
                r["bop"], int(r["mob"]), int(r["furc"]))
        if doctor is not None or note is not None:
            await _execute(
                """UPDATE perio_exams SET doctor = COALESCE(?, doctor),
                          note = COALESCE(?, note)
                   WHERE id = ? AND patient_id = ?""",
                doctor, note, eid, pid)
        exam = await perio_exam(pid, eid)
        when = exam["created_at"] if exam else None
        await log_event(pid, "perio", ledger_words(await perio_rows(eid), when))
    return len(rows)


async def perio_drop(pid: int, eid: int) -> bool:
    """Снять пустой осмотр; осмотр с измерениями — медзапись: его правят, а не удаляют."""
    if await _fetchval("SELECT COUNT(*) FROM perio_teeth WHERE exam_id = ?",
                       eid):
        return False
    n = await _execute(
        "DELETE FROM perio_exams WHERE id = ? AND patient_id = ?", eid, pid)
    return n == 1


async def perio_last(pid: int) -> tuple:
    """Последний осмотр с измерениями и его строки (043/e, выгрузка): пустой лист не подменяет прошлую карту."""
    for e in await perio_exams(pid):
        if e["teeth"]:
            return e, await perio_rows(e["id"])
    return None, []
