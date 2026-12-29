"""Правая колонка панели дня: повестка (с `past`, которого у канвы нет), мини-календарь, загрузка; разметки нет."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from ... import engine as eng
from ...core.layout import status_view
from ...core.visits import HOLD_NAME, hold_fields, is_hold, late_fields

# класс бейджа приезжает аргументом из `routes._AG_CLS`, рядом с цветами: второй копии здесь не заводить


def agenda_state(d: date, starts: datetime, dur_min: int,
                 now: datetime) -> str | None:
    """Где визит относительно «сейчас»: `future` / `current` / `past`; чужому дню — None."""
    # «прошло» значит что-то только сегодня: тусклый чужой день читался бы отменённым; смена
    # состояния дискретна (старт, конец) — живому каналу законна
    if d != now.date():
        return None
    if starts + timedelta(minutes=dur_min) <= now:
        return "past"
    return "current" if starts <= now else "future"


def agenda(d: date, rows: list, cards: dict | None, colors, ag_cls: dict,
           now: datetime) -> dict:
    """«Agenda de azi» данными: живые визиты дня по времени старта, без заметок стойки и отменённых."""
    items = sorted((r for r in rows
                    if r["status"] != "cancelled" and r["source"] != "note"),
                   key=lambda r: r["starts_at"])
    out = []
    for r in items:
        st = r["starts_at"].astimezone(eng.TZ)
        dur = int(r.get("duration_min") or 60)
        # «Urgent» — только до прихода: срочность — про то, что визита ждут, а не каким он был
        urgent = r["service"] in eng.URGENT_LABELS and r["status"] == "confirmed"
        # слово и класс — с учётом звонка: «Programată» до него, «Confirmată» или «Nu răspunde» после
        view, word = status_view(r["status"], r.get("call_result"))
        cls, label = (("bad", "Urgent") if urgent else
                      (ag_cls.get(view, "off"), word.capitalize()))
        # ответил сам, а не отметила стойка; отдельно от слова: в компактной строке места на него нет
        by = {"by": "pacient"} if not urgent and r.get("call_via") == "sms" and view in ("called", "cant") else {}
        _bg, bar = colors(r)
        out.append({
            "id": r["id"], "time": st.strftime("%H:%M"), "dur": dur,
            "name": r["name"] or "—", "service": r["service"],
            "status": r["status"], "badge": {"cls": cls, "label": label, **by}, **late_fields(r),
            "urgent": urgent, "bar": bar,
            "state": agenda_state(d, st, dur, now),
            "clickable": bool(cards is not None and r["id"] in cards),
            # кнопка одонтограммы — только у визита с пациентом (иначе ссылка на `/patient/None`); её клик
            # не всплывает: строка кликабельна целиком и открыла бы заодно карточку
            "patient_id": r.get("patient_id") or None,
            "wait_since": (int(r["waiting_at"].timestamp() * 1000)
                           if r["status"] == "waiting" and r.get("waiting_at")
                           else None),
            # комментарий целиком: строка повестки показывает значок, текст — в подсказке
            "comment": r.get("comment") or "",
            # ---- поток пациента: вкладки Întârzie / A venit / În cabinet ----
            "doctor": r.get("doctor") or "",
            "doctor_id": r.get("doctor_id") or "",
            # «свободен ли врач» и «кого задержит» экран считает внутри кабинета
            "room_id": eng.appt_room(r),
            "phone": r.get("phone") or "",
            "start_ms": int(st.timestamp() * 1000),
            "end_ms": int((st + timedelta(minutes=dur)).timestamp() * 1000),
            # часы — готовой строкой в поясе клиники: браузеру пояс не нужен
            "end": (st + timedelta(minutes=dur)).strftime("%H:%M"),
            "in_at": (r["arrived_at"].astimezone(eng.TZ).strftime("%H:%M")
                      if r["status"] == "arrived" and r.get("arrived_at") else ""),
        })
    # отдельно от визитов: вкладки потока и кресло считают `items` пациентами
    return {"count": len(out), "today": d == now.date(), "items": out, "holds": _agenda_holds(d, rows, now)}


def _agenda_holds(d: date, rows: list, now: datetime) -> list[dict]:
    """Брони дня без пациента строками повестки, вне её счётчика."""
    out = []
    for r in sorted((r for r in rows if r["status"] == "confirmed" and is_hold(r)),
                    key=lambda r: r["starts_at"]):
        st = r["starts_at"].astimezone(eng.TZ)
        end = st + timedelta(minutes=int(r.get("duration_min") or 60))
        out.append({"id": r["id"], "time": st.strftime("%H:%M"), "end": end.strftime("%H:%M"),
                    "dur": int(r.get("duration_min") or 60), "name": HOLD_NAME,
                    "state": agenda_state(d, st, int(r.get("duration_min") or 60), now),
                    "doctor": r.get("doctor") or "", "doctor_id": r.get("doctor_id") or "",
                    "start_ms": int(st.timestamp() * 1000), "end_ms": int(end.timestamp() * 1000),
                    **hold_fields(r)})
    return out


# ---- загрузка кресел -------------------------------------------------------

def occupancy_pct(day: date, rows: list, active_dks: list) -> int:
    """Загрузка кресел за день: занятые минуты / рабочие минуты АКТИВНЫХ врачей, не выше 100."""
    # ёмкость — та же, что у карточки врача и «Statistici»; потолок — у сводной величины («130%»
    # в подзаголовке читалось бы ошибкой), у шапки врача на канве его нет
    busy, cap = eng.day_load((r for r in rows if r["status"] != "cancelled" and r["source"] != "note"),
                             [day], active_dks)
    return min(round(100 * busy / cap), 100) if cap else 0


# ---- мини-календарь месяца --------------------------------------------------

# дни недели шапки — данные сервера: свой список в браузере был бы вторым словарём
WEEKDAYS = ("Lu", "Ma", "Mi", "Jo", "Vi", "Sâ", "Du")


def minical(sel: date, today: date, months, base: str = "/admin",
            busy: frozenset | set = frozenset()) -> dict:
    """Месяц полными неделями Пн–Вс (их пять или шесть) с метками, точками `busy` и соседними месяцами."""
    first = sel.replace(day=1)
    prev_m = (first - timedelta(days=1)).replace(day=1)
    # +32 дня, а не +1 месяц: арифметика месяца промахивается мимо короткого февраля
    next_m = (first + timedelta(days=32)).replace(day=1)
    cells: list[dict] = []
    # первая неделя — с понедельника, даже прошлого месяца: иначе числа поедут по столбцам;
    # метки «чужой», «сегодня», «выбранный» независимы — день бывает всем сразу
    cur = first - timedelta(days=first.weekday())
    while cur.month == sel.month or cur <= first or len(cells) % 7 != 0:
        cells.append({"date": cur.isoformat(), "day": cur.day,
                      "other": cur.month != sel.month,
                      "today": cur == today, "selected": cur == sel,
                      "busy": cur in busy,
                      "href": f"{base}?date={cur.isoformat()}"})
        cur += timedelta(days=1)
    return {
        "title": f"{months[sel.month - 1]} {sel.year}",
        "weekdays": list(WEEKDAYS),
        "weeks": [cells[i:i + 7] for i in range(0, len(cells), 7)],
        # соседние месяцы — на ПЕРВОЕ число: «31 февраля» не существует
        "prev": {"date": prev_m.isoformat(), "href": f"{base}?date={prev_m.isoformat()}"},
        "next": {"date": next_m.isoformat(), "href": f"{base}?date={next_m.isoformat()}"},
    }
