"""Недельный календарь без разметки: какие дни показаны, что в них и чем красится; выборка одна на неделю."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from ... import engine as eng
from ...core.visits import HOLD_WORD, hold_fields, is_hold


def monday_of(d: date) -> date:
    """Понедельник недели, в которую попал день. Неделя ключуется им, а не
    самой датой: любой день недели обязан открыть ОДНУ И ТУ ЖЕ неделю."""
    return d - timedelta(days=d.weekday())


def week_span(monday: date) -> tuple[datetime, datetime]:
    """Границы недели для одного запроса к базе, в зоне клиники."""
    start = datetime(monday.year, monday.month, monday.day, tzinfo=eng.TZ)
    return start, start + timedelta(days=7)


def by_day(rows) -> dict:
    """Записи недели по дням в зоне клиники: в базе UTC, и запись на 00:30 уехала бы во вчера."""
    out: dict = {}
    for r in rows or ():
        out.setdefault(r["starts_at"].astimezone(eng.TZ).date(), []).append(r)
    return out


def day_rows(rows) -> list:
    """Живые записи дня по времени: отменённые не показываются вовсе."""
    return sorted((r for r in rows or () if r["status"] != "cancelled"),
                  key=lambda r: r["starts_at"])


def is_note(r) -> bool:
    """Заметка стойки, а не пациент: считается отдельно и рисуется иначе."""
    return r["source"] == "note"


def day_count(rows) -> int:
    """Сколько ПАЦИЕНТОВ в дне — заметки стойки в «programări» не входят."""
    return sum(1 for r in rows if not is_note(r))


def shown_days(monday: date, grouped: dict, today: date, colors) -> list[dict]:
    """Колонки недели по порядку — СПИСКОМ, а не семью позициями.

    `colors` — `routes._svc_colors`: цвет живёт рядом с днём и агендой, второй
    копии правила быть не должно. Передаётся аргументом, потому что импорт из
    `routes` замкнул бы круг.
    """
    out = []
    for i in range(7):
        day = monday + timedelta(days=i)
        rows = day_rows(grouped.get(day, []))
        # выходной прячется, только если в нём нет живых записей: колонок 5–7, индекс ≠ weekday()
        if not eng.hours_for(day) and not rows:
            continue
        out.append({
            # дата — ISO-строкой на экран, JSON и адрес ссылки; `dm` — она же глазами человека
            "date": day.isoformat(),
            "dm": day.strftime("%d.%m"),
            "label": eng.day_label(day).split()[0],
            "count": day_count(rows),
            "today": day == today,
            "open": bool(eng.hours_for(day)),
            "items": [_item(r, colors) for r in rows],
        })
    return out


def _item(r, colors) -> dict:
    """Одна запись глазами недели: час, кто, что и чем красить."""
    hh = r["starts_at"].astimezone(eng.TZ).strftime("%H:%M")
    if is_note(r):
        # чип показывает обрезок, и имя это говорит; полного нет — у недели нет окна правки
        return {"kind": "note", "time": hh, "text_cut": HOLD_WORD if is_hold(r) else r["service"][:30],
                **hold_fields(r)}
    bg, bar = colors(r)
    return {"kind": "appt", "id": r["id"], "time": hh,
            "name": r["name"] or "—", "service": r["service"],
            "noshow": r["status"] == "noshow", "bg": bg, "bar": bar}


def model(monday: date, grouped: dict, today: date, colors) -> dict:
    """Неделя данными: колонки, итог — пациенты показанных дней, границы и соседние недели."""
    days = shown_days(monday, grouped, today, colors)
    sunday = monday + timedelta(days=6)
    return {
        "monday": monday.isoformat(),
        "sunday": sunday.isoformat(),
        "prev": (monday - timedelta(days=7)).isoformat(),
        "next": (monday + timedelta(days=7)).isoformat(),
        "span": f"{monday.strftime('%d.%m')} – {sunday.strftime('%d.%m.%Y')}",
        "total": sum(d["count"] for d in days),
        "days": days,
    }
