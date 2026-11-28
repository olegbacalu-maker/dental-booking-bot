"""Следующий визит после завершённого: кому предлагать, дни-цели и место.

Окно визита у записи «finalizată» с пациентом показывает кнопки «через 1, 2,
4 недели». Здесь правила блока: когда его показывать, на какие дни ведут
кнопки и какое место подставить в окно записи.

Место — первый свободный старт ВРАЧА ЭТОГО ВИЗИТА на длительность визита, тем
же `eng.free_starts`, что «Primul loc liber» стойки. День — тот же день недели
через N недель; занят или закрыт — первый следующий день, и строка над формой
говорит почему. Это подсказка окну: занятость окончательно проверяет обычная
запись под замком брони.

Данные блока окно спрашивает само при открытии, в конверт живого канала они
не кладутся: дни-цели зависят от «сегодня», а тело канала обязано быть
неподвижным при неизменных данных.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from ... import db
from ... import engine as eng
from ...core import wa_text
from ...core.visits import mine

WEEKS = (1, 2, 4)
# на сколько дней вперёд от дня-цели искать место, прежде чем отдать выбор человеку
LOOK_DAYS = 30


def offered(r) -> bool:
    """Блок есть только у завершённого визита с пациентом: заметке стойки и
    визиту без фиши следующий визит записать некому."""
    return r["source"] != "note" and r["status"] == "done" and bool(r.get("patient_id"))


def refusal(r, scope: str | None) -> str:
    """Почему быстрых кнопок нет, кодом `MSG_BANNER`; «» — предлагать можно.
    Выключенному врачу и врачу в архиве журнал не пишет, а у легаси-строки без
    `doctor_id` врача для записи нет вовсе. `scope` — журнал вошедшего: врач
    записывает только к себе."""
    dk = r.get("doctor_id") or ""
    if dk not in eng.ACTIVE_DOCTORS:
        return "next_off"
    return "" if scope is None or scope == dk else "other_doctor"


def base_day(visit: date, today: date) -> date:
    """От какого дня считать недели: от дня визита, а у визита, закрытого
    задним числом, — от сегодня, иначе «через неделю» вело бы в прошлое."""
    return max(visit, today)


def target_day(visit: date, today: date, weeks: int) -> date:
    return base_day(visit, today) + timedelta(weeks=weeks)


def targets(visit: date, today: date) -> list[dict]:
    """Три дня-цели с подписью под кнопкой («sâ 12.12»)."""
    out = []
    for n in WEEKS:
        d = target_day(visit, today, n)
        out.append({"weeks": n, "date": d.isoformat(), "label": eng.day_label(d).lower()})
    return out


def _visit_day(r) -> date:
    return r["starts_at"].astimezone(eng.TZ).date()


def _doctor_name(r) -> str:
    return eng.DOCTORS.get(r.get("doctor_id") or "") or r["doctor"] or ""


async def booked(pid: int, now: datetime, scope: str | None) -> dict | None:
    """Ближайшая будущая активная запись пациента: с ней окно показывает её
    вместо быстрых кнопок, и вторая запись не появляется по привычке.
    `mine` — видна ли она в журнале вошедшего: врачу чужую открыть негде."""
    since = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    r = (await db.lab_next_appts([pid], since)).get(pid)
    if r is None:
        return None
    at = r["starts_at"].astimezone(eng.TZ)
    return {"id": r["id"], "date": at.date().isoformat(),
            "when": f"{wa_text.day_long('ro', at)} {at.year}, {at.strftime('%H:%M')}",
            "doctor": r["doctor"] or "", "mine": mine(r, scope)}


async def model(r, now: datetime, scope: str | None) -> dict:
    """Что окну визита нужно для блока. Визит должен быть `offered`."""
    code = refusal(r, scope)
    return {
        "doctor": {"dk": r.get("doctor_id") or "", "name": _doctor_name(r)},
        "dur": int(r["duration_min"] or 60),
        "service": r.get("service_id") or "",
        "targets": [] if code else targets(_visit_day(r), now.date()),
        "booked": await booked(r["patient_id"], now, scope),
        "blocked": code,
    }


def _weeks_word(n: int) -> str:
    return "o săptămână" if n == 1 else f"{n} săptămâni"


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _why_not(dk: str, d: date, dur: int) -> str:
    """Почему в день-цель места нет — словами строки над формой."""
    if not eng.hours_for(d):
        return "clinica este închisă"
    if not eng.doctor_hours(dk, d):
        return f"{eng.DOCTORS.get(dk, '')} nu lucrează"
    return f"{eng.DOCTORS.get(dk, '')} nu are loc liber de {dur} min"


def _lead(visit: date, today: date, weeks: int) -> str:
    seen = visit.strftime("%d.%m.%Y")
    if not weeks:
        return f"Următoarea vizită după cea din {seen}"
    if visit < today:
        return f"Următoarea vizită după cea din {seen}, peste {_weeks_word(weeks)} de azi."
    return f"Următoarea vizită, peste {_weeks_word(weeks)} după cea din {seen}."


async def place(r, weeks: int, now: datetime) -> dict:
    """Одно место для окна записи: день и час.

    Кабинета в ответе нет намеренно: у врача с несколькими запись сама ставит
    первый свободный, а названный здесь и занятый к моменту записи дал бы
    отказ там, где место есть.

    `weeks` = 0 — «altă dată…»: места не ищем, день и час выбирает человек.
    `note` — строка над формой кусками `{t, b}`: откуда запись и почему этот
    день и час; `b` — выделить. `shifted` — место нашлось не в день-цель,
    `found` — нашлось вообще (нет — день-цель без часа, выбор за человеком)."""
    dk, dur = r["doctor_id"], int(r["duration_min"] or 60)
    visit, today = _visit_day(r), now.date()
    doc = eng.DOCTORS.get(dk, "")
    lead = _lead(visit, today, weeks)
    if not weeks:
        return {"date": base_day(visit, today).isoformat(), "time": "",
                "found": False, "shifted": False,
                "note": [{"t": f"{lead} — alegeți ziua și ora.", "b": False}]}
    want = target_day(visit, today, weeks)
    d, start = want, None
    for _ in range(LOOK_DAYS + 1):
        starts = await eng.free_starts(dk, d, dur)
        if starts:
            start = starts[0].astimezone(eng.TZ)
            break
        d += timedelta(days=1)
    want_long = wa_text.day_long("ro", datetime(want.year, want.month, want.day))
    if start is None:
        return {"date": want.isoformat(), "time": "", "found": False, "shifted": False,
                "note": [{"t": f"{lead} {_cap(want_long)}, {_why_not(dk, want, dur)}, iar în următoarele "
                               f"{LOOK_DAYS} de zile nu este loc liber la {doc} — alegeți ziua și ora.",
                          "b": False}]}
    hhmm = start.strftime("%H:%M")
    if d == want:
        # первый час врача в этот день занят — сказать, почему подставлен не он
        opens = eng.doctor_bounds(dk, d)
        first = datetime(d.year, d.month, d.day, opens[0], tzinfo=eng.TZ) if opens else start
        busy = f" ({first.strftime('%H:%M')} este ocupat)" if now < first < start else ""
        note = [{"t": f"{lead} ", "b": False}, {"t": want_long, "b": True},
                {"t": f" — primul loc liber la {doc}: ", "b": False}, {"t": hhmm, "b": True},
                {"t": f"{busy}.", "b": False}]
    else:
        note = [{"t": f"{lead} {_cap(want_long)}, {_why_not(dk, want, dur)} — primul loc liber: ", "b": False},
                {"t": wa_text.day_long("ro", start), "b": True}, {"t": ", ", "b": False},
                {"t": hhmm, "b": True}, {"t": ".", "b": False}]
    return {"date": d.isoformat(), "time": hhmm, "found": True, "shifted": d != want, "note": note}
