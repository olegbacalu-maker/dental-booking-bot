"""«Клиника отказалась»: метка `subscriptions.cancelled_at` молчит задачей `jobs.daily`, лицензию и данные не трогает."""
from __future__ import annotations

import sqlite3

from . import db

REASON_MAX = 300
DONE, UNDONE, ALREADY, NOT_SET, NO_TERM = (
    "renounced", "renounce_undone", "renounce_already", "renounce_not", "renounce_no_term")


def since(sub: sqlite3.Row | None) -> str:
    """Когда клиника отказалась — или ''."""
    return (sub["cancelled_at"] or "") if sub is not None else ""


def mark(con: sqlite3.Connection, clinic_id: str, reason: str, who: str) -> str:
    """Отметить отказ → исход для ?msg= админки."""
    sub = con.execute("SELECT valid_until, cancelled_at FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()
    if sub is None or not sub["valid_until"]:
        return NO_TERM
    if since(sub):
        return ALREADY
    reason = " ".join((reason or "").split())[:REASON_MAX] or "без причины"
    con.execute("UPDATE subscriptions SET cancelled_at=? WHERE clinic_id=?", (db.now_iso(), clinic_id))
    db.audit(con, who, "renounce", clinic_id, f"срок до {sub['valid_until'][:10]}: {reason}")
    return DONE


def lift(con: sqlite3.Connection, clinic_id: str, who: str, why: str) -> str:
    """Снять отметку (кнопкой или новым сроком) → исход для ?msg= админки."""
    cur = con.execute("UPDATE subscriptions SET cancelled_at=NULL WHERE clinic_id=? AND cancelled_at IS NOT NULL",
                      (clinic_id,))
    if not cur.rowcount:
        return NOT_SET
    db.audit(con, who, "renounce_undo", clinic_id, why)
    return UNDONE
