"""Клиники одного кабинета: кабинет — связи входов (`account_clinics`), а не своя сущность; у клиники всё своё."""
# только чтение базы: модуль зовут account, sms и оплата — импорт любого из них отсюда замкнул бы круг
from __future__ import annotations

import sqlite3

# главная — первая по дате, при равной секунде по rowid (порядок вставки, его сохраняют VACUUM и backup API),
# не по id: тот случаен; один шаг по связям, а не замыкание — у администратора с входом в главную она та же
_OF = """SELECT DISTINCT c.* FROM clinics c
         WHERE c.id = ? OR c.id IN (SELECT b.clinic_id FROM account_clinics a
                                    JOIN account_clinics b ON b.account_id = a.account_id
                                    WHERE a.clinic_id = ? AND a.account_id <> ?)
         ORDER BY c.created_at, c.rowid"""


def of(con: sqlite3.Connection, clinic_id: str, without: str = "") -> list:
    """Клиники кабинета этой клиники (она сама — тоже), главная первой. `without` — запись, чьи связи не в счёт:
    кабинет глазами остальных входов. Столько клиник даёт ей код на ящик клиники (account.confirm_link) и столько
    же забирает «Scoate» (account.unlink); её связи с другими, чужими кабинету клиниками остаются."""
    return con.execute(_OF, (clinic_id, clinic_id, without)).fetchall()


def ids(con: sqlite3.Connection, clinic_id: str) -> set[str]:
    return {r["id"] for r in of(con, clinic_id)}


def main_of(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    """Главная клиника кабинета: заведённая первой. Без кабинета — она сама."""
    rows = of(con, clinic_id)
    return rows[0] if rows else None


def of_account(con: sqlite3.Connection, account_id: str) -> list:
    """Клиники, к которым у учётной записи вход, по дате заведения."""
    return con.execute("SELECT c.* FROM account_clinics a JOIN clinics c ON c.id = a.clinic_id "
                       "WHERE a.account_id=? ORDER BY c.created_at, c.rowid", (account_id,)).fetchall()


def accounts_of(con: sqlite3.Connection, clinic_id: str) -> list:
    """Учётные записи с входом в клинику, по дате заведения."""
    return con.execute("SELECT a.* FROM account_clinics x JOIN accounts a ON a.id = x.account_id "
                       "WHERE x.clinic_id=? ORDER BY a.created_at", (clinic_id,)).fetchall()
