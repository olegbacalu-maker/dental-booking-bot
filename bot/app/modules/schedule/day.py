"""День экрана «Programări»: правила его модели без разметки; сетку дня рисует канва (`canvas.py`)."""
from __future__ import annotations

from datetime import date, datetime

from ... import db
from ... import engine as eng
from ...core import sms_loop
from ...core.auth import PERM_SMS, can, request_user
from ...core.layout import _DOW_FULL, _DOW_ORDER, STATUS_LABEL
from ...core.visits import (HOLD_TEXT, _age, all_status_actions, call_fields, docs_fields, earlier_fields,
                            fill_fields, hold_fields, is_hold, lab_fields, late_fields, list_rows, room_fields, service_fields,
                            step_fields)


def day_title(d: date) -> str:
    """Подпись дня в шапке, `Jo 24.09.2026`: год дописывается — `eng.day_label` даёт день с месяцем."""
    return f"{eng.day_label(d)}.{d.year}"


# Месяцы словами — ОДИН список на мини-календарь панели и дату словами:
# второго списка румынских названий в программе не заводится.
RO_MONTHS = ["Ianuarie", "Februarie", "Martie", "Aprilie", "Mai", "Iunie", "Iulie",
             "August", "Septembrie", "Octombrie", "Noiembrie", "Decembrie"]


def day_long(d: date, months=None) -> str:
    """Дата словами под заголовком панели и дня: «Joi, 8 octombrie 2026»."""
    m = months or RO_MONTHS
    return (f"{_DOW_FULL[_DOW_ORDER[d.weekday()]]}, {d.day} "
            f"{m[d.month - 1].lower()} {d.year}")


def column_spec(dk: str) -> str:
    """Подпись колонки под именем врача; выключенный помечается прямо здесь."""
    spec = eng.DOCTOR_SPEC.get(dk, "")
    if not eng.DOCTOR_META.get(dk, {}).get("active", True):
        spec = (spec + " · inactiv").strip(" ·")
    return spec


# Отбор «Lista zilei» по адресу `/admin/all?f=…`; отменённые в первых двух не считаются:
# «записи с рецепции» — живые записи, а не след отменённых.
TILE_FILTERS = {
    "rec": ("recepție",
            lambda r: r["source"] == "manual" and r["status"] != "cancelled"),
    "urg": ("urgențe",
            lambda r: r["service"] in eng.URGENT_LABELS
            and r["source"] != "note" and r["status"] != "cancelled"),
    "noshow": ("neprezentări", lambda r: r["status"] == "noshow"),
}


def note_ends(d: date) -> list[int]:
    """Концы блокировки слота: открытый час плюс один; обеда нет — заметка блокирует только часы приёма."""
    return [x.hour + 1 for x in eng.day_slots(d)]


def form_spec(d: date, items: list, sel_doctor: str = "",
              sel_time: str = "") -> dict:
    """Форма записи: врачи, их часы (влезает шаг старта, не услуга), услуги и предвыбор."""
    step = eng.START_STEP

    def _starts(fits) -> list[str]:
        return [x.strftime("%H:%M") for x in eng.day_slots(d)
                if any(fits(x.replace(minute=m)) for m in range(0, 60, step))]

    hours = _starts(lambda st: eng.fits_clinic(st, step))
    # пустое окно врача — часами клиники: пустой выбор часа не отправил бы время, и вместо
    # «Medicul nu lucrează la ora aleasă» вышел бы отказ разбора
    times = {dk: _starts(lambda st, k=dk: eng.fits_doctor(k, st, step)) or hours
             for dk, _n in items}
    cur = sel_doctor if sel_doctor in times else (items[0][0] if items else "")
    return {
        "doctors": [{"id": dk, "name": name, "rooms": eng.lane_list(dk),
                     **({"parallel": True} if eng.doctor_parallel(dk) else {})}
                    for dk, name in items],
        "control_dur": eng.CONTROL_DUR,
        "times": times,
        # часы клиники: ими подменяется пустое окно врача, ими же живёт форма,
        # когда активных врачей нет вовсе
        "hours": hours,
        "step": step,
        "services": services_list(),
        **dur_choice(),
        "doctor": cur,
        "time": sel_time if _hour_of(sel_time) in times.get(cur, hours) else "",
        "birth_max": birth_max(),
        # только здесь: `slot_form` едет в живом канале, и время меняло бы его отпечаток на каждом опросе
        "now": datetime.now(eng.TZ).strftime("%Y-%m-%dT%H:%M:%S"),
        "sms": sms_box(),
    }


def _hour_of(hhmm: str) -> str:
    hh, _, mm = hhmm.partition(":")
    ok = mm.isdigit() and int(mm) < 60 and int(mm) % eng.START_STEP == 0
    return f"{hh}:00" if ok else ""


def dur_choice() -> dict:
    """Выбор длительности — одна сборка на окно записи и окно визита."""
    return {"durations": list(eng.DURATIONS), "dur_step": eng.DUR_STEP,
            "dur_max": eng.DUR_MAX}


def birth_max() -> str:
    """Потолок поля «дата рождения» — сегодня в часах клиники, не машины: поле едет в отпечаток конверта."""
    return datetime.now(eng.TZ).date().isoformat()


def sms_box() -> bool:
    """Галочка «SMS reminder» окна записи: пакет работает (иначе пустое обещание) и у вошедшего право SMS."""
    return sms_loop.active() and can(request_user(), PERM_SMS)


def slot_form(d: date) -> dict:
    """Окно пустого часа панели: врач — из колонки, час — из ячейки; не `form` — у дня тот шире."""
    del d  # день приходит параметром ради симметрии с `form_spec`
    return {"services": services_list(), **dur_choice(), "step": eng.START_STEP,
            "birth_max": birth_max(), "sms": sms_box()}


def services_list() -> list[dict]:
    """Услуги окна записи: ключ, подпись и минуты для «Durată»; одна сборка на форму дня и панель."""
    return [{"id": k, "label": v["ro"], "dur": eng.svc_duration(k)}
            for k, v in eng.SERVICES.items() if eng.in_agenda(k)]

# ниже своих правил нет — только сборка ответа из вынесенных функций

def tel_fields(r) -> dict:
    """`tel` — визит сегодня поставили с телефона сотрудника: кто и когда нажал; прочим ключа нет."""
    o = r.get("tel")
    return {"tel": {"by": o["by_name"] or "", "at": (o["apasat"] or o["done_at"]).astimezone(eng.TZ).strftime("%Y-%m-%dT%H:%M")}} if o else {}


def appt_view(r, dk: str, cards: dict | None, colors) -> dict:
    """Одна запись глазами канвы (геометрию добавляет `canvas.blocks`): то же, что показывает карточка."""
    st = r["starts_at"].astimezone(eng.TZ)
    dur = int(r.get("duration_min") or 60)
    live = r["status"] in db.ACTIVE_STATUSES
    if r["source"] == "note":
        # `status` заметки — спросить кнопку в `note_actions`, иначе браузер завёл бы второе знание
        # о состоянии; у матрицы заметки два состояния из шести — «убрать» и «вернуть»
        return {"kind": "note", "id": r["id"], "time": st.strftime("%H:%M"),
                "text": HOLD_TEXT if is_hold(r) else r["service"], "status": r["status"],
                "min": st.hour * 60 + st.minute,
                "dur": dur, "busy": live, "movable": bool(dk) and live, **hold_fields(r)}
    bg, bar = colors(r)
    return {
        "kind": "appt", "id": r["id"], "time": st.strftime("%H:%M"),
        "name": r["name"] or "—", "service": r["service"],
        "phone": r["phone"] or "", "status": r["status"],
        "urgent": r["service"] in eng.URGENT_LABELS,
        "source": r["source"], "dur": dur,
        # полное — без суффикса (из него правят), обрезок режет сервер: в браузере пересохранение
        # укоротило бы текст в базе; полное в отпечатке — правка 61-го знака доедет до второго места
        "comment": r["comment"] or "",
        "comment_cut": (r["comment"] or "")[:60],
        # возраст — готовым: свой счёт браузера разойдётся с серверным, когда появится месяц рождения
        "status_label": STATUS_LABEL.get(r["status"], r["status"]),
        "age": _age(r.get("birth_year")),
        # окну визита — эти три поля, не карточка: та несёт отменённые, и их правка двигала бы отпечаток;
        # `doctor` — снимок имени из записи: после переименования он законно не равен шапке колонки
        "doctor": r["doctor"] or "",
        "pid": r.get("patient_id"),
        "rec": bool(r.get("has_rec")),
        # отметка звонка и «можно ли её ставить» — тем же правилом, что у карточки дня
        **call_fields(r),
        **late_fields(r),
        **tel_fields(r),
        **fill_fields(r),
        # «Vrea mai devreme»: будильник у имени на плитке, строка окна визита
        **earlier_fields(r),
        # процедура и на что её сменить — тем же правилом, что у карточки дня: окно визита одно
        **service_fields(r),
        **room_fields(r),
        # шкала шагов и строка исхода окна визита — тем же правилом, что у карточки дня
        **step_fields(r),
        # метки лаборатории считает день одной выборкой; блок берёт их у своей карточки
        **lab_fields((cards or {}).get(r["id"], {}).get("lab")),
        # карандаш бланков — тем же правилом, что у фактов дня врача: блок берёт его у своей карточки
        **docs_fields((cards or {}).get(r["id"], {}).get("docs")),
        "clickable": bool(cards is not None and r["id"] in cards),
        "bg": bg, "bar": bar,
        # перетаскивание — одними полями на панель и «Programări»: разойдутся — перенос молча умрёт;
        # `busy` — статусы `db._conflicts`; тащить — активный визит из колонки врача (у сироты `dk` пуст)
        "min": st.hour * 60 + st.minute, "busy": live,
        "movable": bool(dk) and live,
    }


def model(d, items: list, cards: dict | None, form_items: list | None = None,
          rows: list | None = None, f: str = "") -> dict:
    """День «Programări» данными: шапка, врачи, форма, «Lista zilei» и всё для окон; канва — у вызывающего."""
    return {
        "date": d.isoformat(), "day_label": day_title(d),
        # дата словами — подзаголовок экрана «Programări»
        "day_long": day_long(d),
        "doctors": [{"id": dk, "name": name, "spec": column_spec(dk)}
                    for dk, name in items],
        "form": form_spec(d, form_items) if form_items is not None else None,
        "note_ends": note_ends(d),
        # карточки целиком: с отменёнными (их возвращают из «Lista zilei») и полным комментарием;
        # ключи строками — так они приезжают из JSON
        "cards": {str(k): v for k, v in (cards or {}).items()},
        "actions": all_status_actions(),
        "note_actions": all_status_actions(is_note=True),
        **_list_part(rows or [], f),
    }


def _list_part(rows: list, f: str) -> dict:
    """«Lista zilei» и её отбор. Отбор режет ТОЛЬКО список: канва в этот
    момент отвечает на другой вопрос — что стоит в дне, — и прореживать её
    значило бы соврать про занятость."""
    flt = TILE_FILTERS.get(f)
    if not flt:
        return {"list": list_rows(rows), "filter": None}
    label, pred = flt
    hits = [r for r in rows if pred(r)]
    return {"list": list_rows(hits),
            "filter": {"key": f, "label": label, "count": len(hits)}}
