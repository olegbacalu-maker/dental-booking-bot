"""Стоп-кран поставщика для SMS «освободилось место» (Premium): две строки, каждая — общая и у клиники.

«SMS despre locuri» (`sms`): новые коды `offer` (`/v1/link/new` → `link_stop`) и SMS вида `offer` (`/v1/sms/send` →
`sms_stop`) отказывают. «Mutare automată» (`auto`): `inbox` говорит программе `offer.auto:false`, и нажатие «Vreau»
идёт просьбой стойке. Живые коды кран не закрывает и SMS «mutată» (вид `changed`) не трогает: пациенту, которого уже
перенесли, сообщить нужно всегда. Программа узнаёт при следующем заборе ответов или следующей волне — выпуска не нужно.

Пусто — работает (по умолчанию всё включено); остановка — время, с какого стоит: общая — строка `offer_stops`,
у клиники — колонка её счёта SMS.
"""
from __future__ import annotations

import sqlite3

from . import db

SMS, AUTO = "sms", "auto"
WHICH = (SMS, AUTO)
COLUMN = {SMS: "offer_sms_off", AUTO: "offer_auto_off"}
WORD = {SMS: "SMS о местах", AUTO: "Mutare automată"}


def common(con: sqlite3.Connection) -> dict:
    """Общий кран: {sms: время остановки | None, auto: …}."""
    got = {r["which"]: r["at"] for r in con.execute("SELECT which, at FROM offer_stops")}
    return {w: got.get(w) for w in WHICH}


def own(con: sqlite3.Connection, clinic_id: str) -> dict:
    """Кран клиники: {sms: время остановки | None, auto: …}; счёта SMS нет — оба пусты."""
    acc = con.execute("SELECT offer_sms_off, offer_auto_off FROM sms_accounts WHERE clinic_id=?", (clinic_id,)).fetchone()
    return {w: (acc[COLUMN[w]] if acc is not None else None) for w in WHICH}


def works(con: sqlite3.Connection, clinic_id: str) -> dict:
    """Что работает у клиники: {sms: bool, auto: bool} — ни общий, ни её кран не стоит."""
    c, o = common(con), own(con, clinic_id)
    return {w: not c[w] and not o[w] for w in WHICH}


def set_common(con: sqlite3.Connection, which: str, on: bool, who: str) -> bool:
    """Общий кран (в транзакции immediate вызывающего). → False, если строки такой нет."""
    if which not in WHICH:
        return False
    if on:
        con.execute("DELETE FROM offer_stops WHERE which=?", (which,))
    else:
        con.execute("INSERT INTO offer_stops(which, at) VALUES(?, ?) ON CONFLICT(which) DO NOTHING",
                    (which, db.now_iso()))
    db.audit(con, who, "offer_start" if on else "offer_stop", None, f"{WORD[which]} · все клиники")
    return True


def set_own(con: sqlite3.Connection, clinic_id: str, which: str, on: bool, who: str) -> bool:
    """Кран клиники (в транзакции immediate вызывающего; счёт SMS заводит вызывающий). → False, если строки такой
    нет. Повторная остановка время не сдвигает: «с какого времени» — от первой."""
    if which not in WHICH:
        return False
    col = COLUMN[which]
    if on:
        con.execute(f"UPDATE sms_accounts SET {col}=NULL WHERE clinic_id=?", (clinic_id,))
    else:
        con.execute(f"UPDATE sms_accounts SET {col}=COALESCE({col}, ?) WHERE clinic_id=?", (db.now_iso(), clinic_id))
    db.audit(con, who, "offer_start" if on else "offer_stop", clinic_id, WORD[which])
    return True
