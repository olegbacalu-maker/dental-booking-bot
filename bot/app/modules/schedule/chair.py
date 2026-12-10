"""Экран «у кресла»: кто у врача в кресле и кто следующий; без импортов проекта — правило зовёт прогон."""
from __future__ import annotations

# «în cabinet» (`layout.STATUS_LABEL`): регистратура переводит правой кнопкой
# на панели (v1.31.0), врач — с экрана кресла.
CHAIR = "arrived"
# Очередь: сперва уже пришедшие («a venit», в приёмной), затем записанные.
QUEUE = ("waiting", "confirmed")


def resolve_doctor(asked: str, user: dict | None, known) -> str:
    """Чей экран: `?doctor=` из адреса, если такой врач есть; иначе врач,
    к которому привязана учётка вошедшего (`doctor_id`, 08-06); иначе пусто —
    экран предложит выбрать. Директору и регистратуре кресло любого врача
    открывается адресом, врачу — своё без единого касания."""
    if asked and asked in known:
        return asked
    mine = str((user or {}).get("doctor_id") or "")
    return mine if mine in known else ""


def model(rows: list, items: list) -> dict:
    """Кресла врача из строк его дня (`rows`) и их же повесткой (`items`): сидящие, «не завершён», очередь."""
    by_id = {it["id"]: it for it in items}

    def when(r: dict):
        at = r.get("arrived_at")
        # (есть штамп, штамп или время приёма, время приёма, id): кортеж не
        # сравнивает None с датой, а тай-брейк id — чтобы порядок не зависел
        # от того, в каком порядке база отдала ничью
        return (at is not None, at or r["starts_at"], r["starts_at"], r["id"])

    arrived = sorted((r for r in rows if r["status"] == CHAIR and r["id"] in by_id),
                     key=when)
    # позже в списке — позже вошёл: остаётся последний каждого кабинета
    last = {by_id[r["id"]].get("room_id") or "": r["id"] for r in arrived}
    seated = set(last.values())
    chairs = [by_id[r["id"]] for r in arrived if r["id"] in seated]
    chair = chairs[-1] if chairs else None
    stale = [by_id[r["id"]] for r in arrived if r["id"] not in seated]
    waiting = sorted((it for it in items if it["status"] == QUEUE[0]),
                     key=lambda it: (it.get("wait_since") is None,
                                     it.get("wait_since") or 0))
    later = [it for it in items if it["status"] == QUEUE[1]]
    return {"chair": chair, "chairs": chairs, "stale": stale,
            "queue": waiting + later}
