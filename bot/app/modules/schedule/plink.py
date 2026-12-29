"""Ответ пациента ссылкой → отметка визита: единственный писатель журнала, ничего не отменяет и не переносит."""
from __future__ import annotations

from datetime import datetime

from ... import db
from ... import engine as eng
from ...core import plink_loop
from ...core.auth import request_user, set_request_user

PATIENT = {"id": "pacient", "role": "", "name": "pacient", "doctor_id": ""}
VIA = "sms"
RESULT = {db.LINK_YES: "ok", db.LINK_NO: "cant"}
WORD = {db.LINK_YES: "confirmat", db.LINK_NO: "nu poate veni"}


async def apply(link: dict, state: str, at: datetime, late: int = 0) -> bool:
    """Поставить отметку по ответу пациента; False — не ставилась. `late` — минуты «Întârzii»."""
    if not plink_loop.allowed():
        return False
    if state not in RESULT:
        return False
    prev = request_user()
    set_request_user(PATIENT)
    try:
        aid = int(link["appt_id"])
        a = await db.appointment_brief(aid)
        if (not a or a["status"] != "confirmed" or not a.get("patient_id")
                or plink_loop.starts_key(a["starts_at"]) != link["starts_key"]):
            return False
        cur = (await db.appt_calls([aid])).get(aid)
        if cur is not None and cur["at"] > at:
            return False
        await db.set_appt_call(aid, RESULT[state], via=VIA, actor=PATIENT["name"], at=at)
        when = a["starts_at"].astimezone(eng.TZ).strftime("%d.%m %H:%M")
        word = "Confirmare prin SMS"
        if link["kind"] == db.LINK_VISIT:
            await db.visit_late_set(aid, a["patient_id"], link["starts_key"], late, at)
            word = "Răspunsul pacientului"  # ответить можно и со значка на телефоне, без SMS
        await db.log_event(a["patient_id"], "call", f"{word} ({when}): {WORD[state]}" + (f", întârzie {late} min" if late else ""),
                           actor=PATIENT["name"])
        return True
    finally:
        set_request_user(prev)
