"""День экрана «Programări»: правила, из которых собирается его модель.

Здесь нет ни одной строки разметки: шапка дня, форма записи, «Lista zilei»,
карточки и кнопки исхода — функциями, их отдаёт JSON API (`/api/schedule/day`).
Сетку дня с 06.10 рисует канва (`canvas.py`, та же, что у панели); таблица
старой страницы с её ячейками снята 13.10 вместе со страницей. Её правила —
ряды непрерывным диапазоном, обед рядом, ключ записи `doctor_id` или снимок
имени, «занято» и «не принимает» порознь — живут в канве.
"""
from __future__ import annotations

from datetime import date, datetime

from ... import db
from ... import engine as eng
from ...core import sms_loop
from ...core.auth import PERM_SMS, can, request_user
from ...core.layout import _DOW_FULL, _DOW_ORDER, STATUS_LABEL
from ...core.visits import (_age, all_status_actions, call_fields, earlier_fields, list_rows,
                            room_fields, service_fields)


def day_title(d: date) -> str:
    """Подпись дня в шапке: «Jo 24.09.2026».

    ⚠️ Дата ОДИН раз. До 08-11 шапка печатала `{lbl} {d.isoformat()}`, то есть
    «Ma 11.08 2026-08-11» — один и тот же день двумя записями подряд и без
    разделителя. Год берётся из `d.year`, а не из ISO: day_label даёт только
    день с месяцем, и без года шапка не сказала бы, какой это август.
    ⛔ Сборка ОДНА на живой канал панели (`_panel_live` › `day_label`) и
    модель дня (`model` › `day_label`, экран «Programări»): сокращения дней
    недели румынские, и вторая сборка разошлась бы с первой молча — у панели и
    у «Programări» один и тот же день назывался бы по-разному. Живёт здесь, а не
    в routes: модель дня routes не импортирует.
    """
    return f"{eng.day_label(d)}.{d.year}"


# Месяцы словами — ОДИН список на мини-календарь панели и дату словами:
# второго списка румынских названий в программе не заводится.
RO_MONTHS = ["Ianuarie", "Februarie", "Martie", "Aprilie", "Mai", "Iunie", "Iulie",
             "August", "Septembrie", "Octombrie", "Noiembrie", "Decembrie"]


def day_long(d: date, months=None) -> str:
    """Дата словами под заголовком панели и дня (08.10, макет): «Joi, 8
    octombrie 2026». Дни недели — тот же словарь, что у графика работы в
    настройках (`layout._DOW_FULL`), месяцы — `RO_MONTHS`."""
    m = months or RO_MONTHS
    return (f"{_DOW_FULL[_DOW_ORDER[d.weekday()]]}, {d.day} "
            f"{m[d.month - 1].lower()} {d.year}")


def column_spec(dk: str) -> str:
    """Подпись колонки под именем врача; выключенный помечается прямо здесь."""
    spec = eng.DOCTOR_SPEC.get(dk, "")
    if not eng.DOCTOR_META.get(dk, {}).get("active", True):
        spec = (spec + " · inactiv").strip(" ·")
    return spec


# Отбор «Lista zilei» по адресу `/admin/all?f=…` (до 01.10 туда вели плитки
# «Azi» панели). Фильтруется СПИСОК, не канва: «сколько с рецепции» —
# вопрос к списку, а канва в этот момент отвечает на другой («что стоит в
# дне»), и прореживать её значило бы соврать про занятость.
# ⚠️ Отменённые в первых двух фильтрах не считаются: «записи с рецепции» —
# это живые записи, а не след отменённых. (Фильтр «prin bot» ушёл с ботом
# 03.11.2026.)
TILE_FILTERS = {
    "rec": ("recepție",
            lambda r: r["source"] == "manual" and r["status"] != "cancelled"),
    "urg": ("urgențe",
            lambda r: r["service"] in eng.URGENT_LABELS
            and r["source"] != "note" and r["status"] != "cancelled"),
    "noshow": ("neprezentări", lambda r: r["status"] == "noshow"),
}


def note_ends(d: date) -> list[int]:
    """Часы, которыми МОЖЕТ КОНЧИТЬСЯ блокировка слота: открытый час плюс один.

    ⚠️ Обеденный час выпадает из `day_slots`, а значит и отсюда: при обеде
    13–14 закончить блокировку в 14:00 нельзя, ближайшие концы — 13:00 и
    15:00. Это не оплошность: заметка блокирует ЧАСЫ ПРИЁМА, а обеденного
    часа среди них нет.
    """
    return [x.hour + 1 for x in eng.day_slots(d)]


def form_spec(d: date, items: list, sel_doctor: str = "",
              sel_time: str = "") -> dict:
    """Что предлагает форма записи: врачи, ИХ часы, услуги и предвыбор.

    ⚠️ Часы здесь СВОИ, а не из канвы. Канва рисует непрерывный диапазон, и
    обеденный час в ней есть (заштрихованным); форма предлагает только те
    часы, в которых есть хоть один старт, куда влезает приём.
    Едут ЧАСЫ («HH:00»), минуту окно выбирает само с шагом `step`.
    Влезает — это всегда шаг старта, а не длительность выбранной услуги:
    список один на все услуги, длинный визит на поздний час отобьёт `outside`.
    ⛔ Пустое окно врача подменяется часами клиники (`or hours`): пустой выбор
    часа не отправил бы время вовсе, и вместо честного отказа «Medicul nu
    lucrează la ora aleasă» вышел бы отказ разбора.
    ⚠️ `items` — НЕ колонки канвы: сюда идут активные врачи справочника,
    потому что выключенному запись ответит `bad_off`, а колонка у него на
    канве остаётся, пока есть записи дня.
    """
    step = eng.START_STEP

    def _starts(fits) -> list[str]:
        return [x.strftime("%H:%M") for x in eng.day_slots(d)
                if any(fits(x.replace(minute=m)) for m in range(0, 60, step))]

    hours = _starts(lambda st: eng.fits_clinic(st, step))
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
    """Потолок поля «дата рождения» — СЕГОДНЯ В ЧАСАХ КЛИНИКИ.

    ⛔ Не `date.today()`. Поле уехало в живой конверт (`slotform`), а значит в
    отпечаток: считанное по часам машины, оно переворачивало бы отпечаток в
    полночь по чужому поясу и расходилось бы в прогоне под `TZ=UTC0` с
    остальной моделью, которая вся живёт в `eng.TZ`.
    ⚠️ Одна функция на форму модели дня и конверт панели: два «сегодня» в
    двух местах разошлись бы ровно в полночь и ровно на сутки.
    """
    return datetime.now(eng.TZ).date().isoformat()


def sms_box() -> bool:
    """Показывать ли в окне записи галочку «SMS reminder» (Олег 19.10).

    Два условия, оба нужны: пакет РАБОТАЕТ (`sms_loop.active()` — то же
    состояние, что решает лист acord и отправку: без него галочка обещала бы
    напоминание, которого не будет) и у вошедшего есть право `PERM_SMS` (врач
    SMS не видит вовсе, Олег 22.10). ⚠️ Ответ зависит от вошедшего — как и
    касса «La recepție» (`desk.collect` по `PERM_MONEY`) в том же живом
    конверте: конверт строится на каждый запрос, отпечаток — от отправленного,
    и у одного человека он детерминирован, как и было.
    """
    return sms_loop.active() and can(request_user(), PERM_SMS)


def slot_form(d: date) -> dict:
    """Что нужно диалогу пустого часа на ПАНЕЛИ — и только это.

    ⛔ Имя `slotform`, а не `form`: у модели дня `form` несёт ещё врачей, их
    часы и предвыбор, и ключ с тем же именем, но меньшим составом — ловушка
    для следующего, кто скопирует форму записи. Панели врачи и часы не нужны:
    врач приходит из колонки, час — из ячейки, минута — кнопками окна.
    """
    del d  # день приходит параметром ради симметрии с `form_spec`
    return {"services": services_list(), **dur_choice(), "step": eng.START_STEP,
            "birth_max": birth_max(), "sms": sms_box()}


def services_list() -> list[dict]:
    """Услуги окна записи — ключ, подпись и длительность услуги (10.11: окно
    показывает минуты и подставляет их в «Durată», пока её не тронули).
    ⚠️ Одна сборка на форму дня и на `slotform` панели."""
    return [{"id": k, "label": v["ro"], "dur": eng.svc_duration(k)}
            for k, v in eng.SERVICES.items() if eng.in_agenda(k)]

# --------------------------------------------------------------- модель 2.0
# ⚠️ Здесь НЕ появляется ни одного нового правила: всё, что ниже, собирает уже
# вынесенные функции в один ответ.

def appt_view(r, dk: str, cards: dict | None, colors) -> dict:
    """Одна запись глазами канвы (`canvas.blocks` поверх этого добавляет
    геометрию): то же, что показывает карточка.

    `colors` и `cards` передаются аргументами по той же причине, что и у
    недели: они живут в `routes`/`core.visits`, а импорт оттуда замкнул бы
    круг. ⛔ Перетаскивание описывается ОДНИМИ полями на оба экрана дня:
    минуты от полуночи, длительность и признаки «занимает интервал» и «можно
    тащить». Разойдись они — перенос на одном из экранов молча перестал бы
    работать, а поймать это можно только руками.
    """
    st = r["starts_at"].astimezone(eng.TZ)
    dur = int(r.get("duration_min") or 60)
    live = r["status"] in db.ACTIVE_STATUSES
    if r["source"] == "note":
        # ⛔ `status` у заметки — не для показа, а чтобы по нему СПРОСИТЬ кнопку
        # в `note_actions` (C26.5.3-d). Без него клиенту пришлось бы считать
        # заметку «confirmed» по умолчанию — то есть завести в браузере ВТОРОЕ
        # знание о состоянии, а эта пара расходилась молча уже дважды (08-12,
        # 08-16). ⚠️ Матрица заметки знает два состояния из шести, и это не
        # оплошность: у неё нет прихода и исхода, есть «убрать» и «вернуть».
        # Заметка, уведённая в чужой статус, честно останется без кнопок.
        return {"kind": "note", "id": r["id"], "time": st.strftime("%H:%M"),
                "text": r["service"], "status": r["status"],
                "min": st.hour * 60 + st.minute,
                "dur": dur, "busy": live, "movable": bool(dk) and live}
    bg, bar = colors(r)
    return {
        "kind": "appt", "id": r["id"], "time": st.strftime("%H:%M"),
        "name": r["name"] or "—", "service": r["service"],
        "phone": r["phone"] or "", "status": r["status"],
        "urgent": r["service"] in eng.URGENT_LABELS,
        "source": r["source"], "dur": dur,
        # ⛔ ДВА имени, и это не дублирование. Полное значение носит имя БЕЗ
        # суффикса — из него правят; обрезок носит имя, по которому его нельзя
        # взять по ошибке (у обоих тип `str`, и типы не возразят). Обрезает
        # по-прежнему СЕРВЕР: длина — данные, а не оформление, обрежь её в
        # браузере — и пересохранение через диалог укоротит текст в базе
        # (08-16). ⭐ Этим же ПОСТРОЕНИЕМ закрыта дыра живого канала: полное
        # значение лежит в отпечатке, поэтому правка 61-го знака приезжает
        # вторым рабочим местом, а не тонет в проекции (опыт 19.09,
        # live-contract › 6c).
        "comment": r["comment"] or "",
        "comment_cut": (r["comment"] or "")[:60],
        # ⛔ Слово статуса и возраст приезжают ГОТОВЫМИ: второй словарь статусов
        # в браузере — это «Finalizat» в одном месте и «a venit» в другом
        # (ломалось дважды, 08-12 и 08-16), а свой счёт возраста разойдётся с
        # серверным в день, когда появится месяц рождения.
        "status_label": STATUS_LABEL.get(r["status"], r["status"]),
        "age": _age(r.get("birth_year")),
        # ⛔ Три поля ниже — ровно то, чего диалогу карточки не хватало в
        # блоке, и НИ ОДНИМ больше (C26.5.3-a). Вторая структура «карточка»
        # на живой поверхности не заводится: она несёт ОТМЕНЁННЫЕ записи,
        # которых на канве негде нажать, а всё, что попало в конверт, попало
        # в отпечаток — правка у невидимой записи гнала бы перерисовку, в
        # которой на экране не меняется ничего (разбор — interaction-contract).
        # ⚠️ `doctor` — СНИМОК имени из самой записи, а не имя колонки: визит
        # показывается под тем врачом, под которым записан, и после
        # переименования шапка колонки и диалог говорят РАЗНОЕ. Так и надо.
        "doctor": r["doctor"] or "",
        "pid": r.get("patient_id"),
        "rec": bool(r.get("has_rec")),
        # отметка звонка и «можно ли её ставить» — тем же правилом, что у
        # карточки дня (`core.visits.call_fields`, 12.10)
        **call_fields(r),
        # «Vrea mai devreme»: будильник у имени на плитке, строка окна визита
        **earlier_fields(r),
        # процедура и на что её сменить (22.10) — тем же правилом, что у
        # карточки дня: окно визита у панели и дня одно
        **service_fields(r),
        **room_fields(r),
        "clickable": bool(cards is not None and r["id"] in cards),
        "bg": bg, "bar": bar,
        # перетаскивание — одними полями на панель и «Programări». `busy` —
        # статусы, которые считает `db._conflicts` (по ним браузер
        # предупреждает о столкновении ДО отправки); ⛔ тащить можно только
        # активный визит из колонки НАСТОЯЩЕГО врача: у колонки-сироты
        # (легаси-имя без id) `dk` пуст — переносить оттуда некуда
        "min": st.hour * 60 + st.minute, "busy": live,
        "movable": bool(dk) and live,
    }


def model(d, items: list, cards: dict | None, form_items: list | None = None,
          rows: list | None = None, f: str = "") -> dict:
    """День экрана «Programări» данными: шапка, врачи, форма, «Lista zilei» —
    и всё, чем живут диалоги: концы блокировки, карточки, кнопки исхода. Канву
    кладёт вызывающий (`routes._day_model`) — тем же `canvas.model`, что у
    панели.

    ⚠️ `items` — врачи дня (выбор врача в шапке «Toți medicii»): активные плюс
    выключенный, пока у него есть записи этого дня.
    ⛔ `form_items` — врачи ФОРМЫ, и это НЕ `items`: записать в выключенного
    врача нельзя (`bad_off`). Возьми клиент врачей из `doctors` — регистратура
    выбрала бы выключенного и получила отказ на ровном месте, а у разработчика
    оба списка совпадают. `None` — формы нет вовсе (день выключенного врача).
    ⚠️ Карточки приезжают ЦЕЛИКОМ, включая отменённые, которых на канве нет:
    отменённую запись открывают из «Lista zilei», чтобы вернуть. И комментарий
    в них ПОЛНЫЙ, а в блоке канвы обрезан до 60 — диалог обязан править
    полный, иначе пересохранение без единой правки укоротит текст (прайор
    08-16).
    """
    return {
        "date": d.isoformat(), "day_label": day_title(d),
        # дата словами — подзаголовок экрана «Programări» (08.10, макет)
        "day_long": day_long(d),
        "doctors": [{"id": dk, "name": name, "spec": column_spec(dk)}
                    for dk, name in items],
        "form": form_spec(d, form_items) if form_items is not None else None,
        "note_ends": note_ends(d),
        # ключи строками: так они приезжают из JSON, и клиент ищет карточку
        # строкой (`cards[String(id)]`)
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
