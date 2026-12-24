"""Что окно записи знает из заявки пациента: день, час, врач и услуга — предложение, решает человек."""
from __future__ import annotations

from datetime import date, datetime

from ... import engine as eng
from ...core import book, cereri, gimport


def service_of(motiv: str) -> str:
    """Услуга агенды по причине заявки; подходящей нет — услуга по умолчанию."""
    mine = [k for k in eng.SERVICES if eng.in_agenda(k)]
    if motiv == "durere":
        hit = [k for k in mine if eng.SERVICES[k].get("urgent")]
    else:
        word = {"igienizare": "igieniz", "control": "control"}.get(motiv)
        hit = [k for k in mine if word and gimport.fold(eng.SERVICES[k]["ro"]).startswith(word)]
    return hit[0] if hit else book.default_service()


async def preset(r: dict) -> dict:
    """{date, service, doctor?, time?}: первый свободный час нужной части дня у врача, который делает услугу."""
    sid = service_of(r["motiv"])
    docs = [k for k, _n in eng.allowed_doc_items(sid)] or list(eng.ACTIVE_DOCTORS)
    today = datetime.now(eng.TZ).date()
    try:
        d = date.fromisoformat(r["zi"])
    except ValueError:
        d = today
    if not r["zi"] or d < today:
        d = eng.open_day(docs[0]) if docs else today
    out = {"date": d.isoformat(), "service": sid}
    lo, hi = cereri.ORE.get(r["parte"], (0, 24))
    for dk in docs:
        free = await eng.free_starts(dk, d, eng.svc_duration(sid))
        if at := next((t for t in free if lo <= t.astimezone(eng.TZ).hour < hi), None):
            return {**out, "doctor": dk, "time": at.astimezone(eng.TZ).strftime("%H:%M")}
    return out
