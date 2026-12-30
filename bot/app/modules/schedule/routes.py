"""Журнал клиники: оболочки экранов React, модели дня, недели и панели, правила действий для `api.py`, Excel дня."""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ... import db
from ... import engine as eng
from ...core.auth import _guard, local_only, request_user
from ...core import book, forms, pdf
from ...core import doctor_groups as dgroups
from ...core import lab as clab
from ...core import plink_loop
from ...core import stock as cstock
from ...core import waitlist as cwait
from ...core import xlsx
from ...core.layout import msg_view, react_shell, shell_model
from ...core.risks import denied_since, merge as merge_risks
from ...core.visits import (SVC_PALETTE, _collect_cards, _parse_date,
                            all_status_actions, call_fields, duration_refusal, earlier_able, is_hold, mine, my_scope,
                            of_doctor, room_fields, service_refusal, status_actions, with_late)
from . import canvas as pcanvas
from . import chair as pchair
from . import day as pday
from . import desk as pdesk
from . import inbox as pinbox
from . import panel as ppanel
from . import talon as ptalon
from . import waitlist as pwait
from . import week as pweek

router = APIRouter()
log = logging.getLogger("waitlist")


_SVC_CAT = [
    (re.compile(r"urgent|sos|durere|acut", re.I), ("var(--red-soft)", "var(--red)")),
    (re.compile(r"implant|extract|chirur|sinus", re.I), ("var(--blue-soft)", "var(--blue)")),
    (re.compile(r"hyg|igien|airflow|detartraj|fluor", re.I), ("var(--amber-soft)", "var(--amber)")),
    (re.compile(r"whiten|albire|estet|fatet|venir", re.I), ("var(--violet-soft)", "var(--violet)")),
]


def _svc_colors(r) -> tuple[str, str]:
    """(фон, полоса) записи: статус важнее типа; тип — по service_id (v1.7.1),
    для легаси-строк без id — по подписи; явный цвет из конфига важнее эвристики."""
    if r["status"] == "noshow":
        return "var(--red-soft)", "var(--red)"
    label = r["service"]
    if label in eng.URGENT_LABELS:
        return "var(--red-soft)", "var(--red)"
    sid = r.get("service_id")
    if not sid or sid not in eng.SERVICES:
        sid = next((k for k, v in eng.SERVICES.items()
                    if v.get("ro") == label or v.get("ru") == label), None)
    if sid:
        color = eng.SERVICE_COLOR.get(sid)
        if color in SVC_PALETTE:
            return SVC_PALETTE[color]
        key = sid + " " + label
    else:
        key = label
    for rx, colors in _SVC_CAT:
        if rx.search(key):
            return colors
    return "var(--green-soft)", "var(--green)"


# месяцы словами — список модели дня (`day.RO_MONTHS`): мини-календарь панели
# и дата словами
_RO_MONTHS = pday.RO_MONTHS
# удачи `_move_appt`: перенос состоялся, слово может предупреждать; кто ветвится по удаче переноса — этим именем
MOVE_OK = frozenset({"ok_move", "ok_move_past", "ok_move_lab", "room_busy"})


# цвет плашки повестки (бейдж .pl-badge, слово — из STATUS_LABEL) совпадает с .stat статуса на сетке;
# ключи — layout.status_view, а не коды базы: звонок статуса не меняет
_AG_CLS = {"confirmed": "pln", "called": "act", "noanswer": "att", "cant": "att",
           "waiting": "wai", "arrived": "trt", "done": "act", "noshow": "bad"}


@router.get("/admin", response_class=HTMLResponse)
async def admin_home(request: Request, date_q: str = Query("", alias="date"), msg: str = ""):
    if (deny := _guard(request)) is not None:
        return deny
    # `msg` — моделью оболочки, не каналом: сюда приземляется `no_access` со всей программы, и баннер нужен в первом кадре.
    # Дня в узле нет: узел застывает на моменте загрузки — день берётся из адреса, шапка из эха канала.
    return react_shell("schedule_dash", "/admin",
                       shell_model("dash", "", msg=msg))


def _notice(scope: str | None) -> dict | None:
    """Подсказка `notice` дня, панели, недели и кресла: у учётки врача без привязки (`scope == ""`), иначе None."""
    return msg_view("no_doctor_link") if scope == "" else None


def _only(scope: str | None, doctor: str = "") -> str:
    """Чья колонка на канве: день врача `doctor`, иначе по журналу вошедшего — все (пусто), свой врач или никто."""
    # "" и None — разные ответы: пустая строка в `only` значила бы «все колонки», а учётке без врача — ни одной
    if scope == "":
        return pcanvas.NOBODY
    return doctor or scope or ""


async def _week_model(d: date, scope: str | None = None) -> dict:
    """Неделя данными по журналу вошедшего (`scope`): один запрос к базе на всю неделю, а не семь."""
    monday = pweek.monday_of(d)
    start, end = pweek.week_span(monday)
    rows = [r for r in await db.day_appointments(start, end) if mine(r, scope)]
    today = datetime.now(eng.TZ).date()
    # цвет — функцией: он общий с днём и повесткой, а импорт routes из week замкнул бы круг
    m = pweek.model(monday, pweek.by_day(rows), today, _svc_colors)
    m["notice"] = _notice(scope)
    # точки — по журналу вошедшего; учётке без врача — ни одной
    busy = set() if scope == "" else await _busy_days(d, scope or "")
    m["minical"] = ppanel.minical(d, today, _RO_MONTHS, base="/admin/week", busy=busy)
    return m


@router.get("/admin/week", response_class=HTMLResponse)
async def admin_week(request: Request, date_q: str = Query("", alias="date")):
    """Недельный календарь: колонки рабочих дней, компактные чипы записей."""
    if (deny := _guard(request)) is not None:
        return deny
    d = _parse_date(date_q) if date_q else datetime.now(eng.TZ).date()
    return react_shell("schedule_week", "/admin/week",
                       shell_model("prog",
                                   "calendar săptămânal · culori după tipul procedurii"),
                       {"date": d.isoformat()})


# книга Excel с типами, а не CSV: по CSV Excel роняет ведущий ноль телефона (в Молдове все номера с нуля)
# и не вмещает дату в колонку (`########`)
@router.get("/admin/export.xlsx")
async def admin_export_xlsx(
    request: Request,
    from_q: str = Query("", alias="from"),
    to_q: str = Query("", alias="to"),
):
    # журнал файлом — только с ПК программы (`auth.LOCAL_ONLY`)
    if (deny := _guard(request)) is not None:
        return deny
    if (deny := local_only(request, page=True)) is not None:
        return deny
    d1 = _parse_date(from_q) if from_q else datetime.now(eng.TZ).date()
    d2 = _parse_date(to_q) if to_q else d1
    if d2 < d1:
        d1, d2 = d2, d1
    start = datetime(d1.year, d1.month, d1.day, tzinfo=eng.TZ)
    end = datetime(d2.year, d2.month, d2.day, tzinfo=eng.TZ) + timedelta(days=1)
    # в выгрузке — те же строки, что в журнале вошедшего
    rows = [r for r in await db.day_appointments(start, end) if mine(r, my_scope())]

    data = []
    for r in rows:
        dt = r["starts_at"].astimezone(eng.TZ)
        data.append([
            dt.date(), dt.strftime("%H:%M"),
            r["name"] or ("— rezervat de pe telefon —" if is_hold(r) else "— notiță —" if r["source"] == "note" else ""),
            int(r["birth_year"]) if r["birth_year"] else "",
            r["phone"] or "", r["service"], r["doctor"],
            "" if r["source"] == "note" else eng.room_name(eng.appt_room(r)),
            r["source"], r["status"],
            "da" if r["reminded_day"] or r.get("sms_sent") else "", r["comment"] or "",
        ])
    blob = xlsx.book(
        ["Data", "Ora", "Pacient", "An naștere", "Telefon", "Serviciu",
         "Medic", "Cabinet", "Sursă", "Status", "Reminder", "Comentariu"],
        data,
        # ширины в знаках — под самое длинное, что в колонке реально бывает:
        # это и есть вторая половина ответа на «дата не влезает»
        widths=[11, 7, 22, 11, 14, 26, 22, 12, 9, 12, 10, 34],
    )
    fname = f"programari_{d1.isoformat()}_{d2.isoformat()}.xlsx"
    return Response(
        blob,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


async def _day_model(d: date, doctor: str = "", f: str = "",
                     scope: str | None = None) -> dict | None:
    """День «Programări»: все врачи или один `doctor` (с легаси-строками по снимку имени); None — врача нет."""
    day_start = datetime(d.year, d.month, d.day, tzinfo=eng.TZ)
    rows = pinbox.mark(await with_late([r for r in await db.day_appointments(day_start, day_start + timedelta(days=1))
                                        if mine(r, scope)]), await pinbox.today(datetime.now(eng.TZ)))
    one = _only(scope, doctor)      # чей это день: ключ врача или никого
    if scope == "":
        # учётка врача без привязки: ни колонок, ни формы — на экране `notice`
        items, form_items = [], None
    elif doctor or scope:
        if one not in eng.DOCTORS:
            return None
        name = eng.DOCTORS[one]
        rows = [r for r in rows if of_doctor(r, one)]
        items = [(one, name)]
        # у выключенного врача формы нет вовсе — как на его странице
        form_items = (items if eng.DOCTOR_META.get(one, {}).get("active", True)
                      else None)
    else:
        # неактивный врач остаётся колонкой, пока у него есть записи этого дня
        busy_keys = {r.get("doctor_id") for r in rows if r["status"] != "cancelled"}
        busy_names = {r["doctor"] for r in rows if r["status"] != "cancelled"}
        items = [(dk, n) for dk, n in eng.DOCTORS.items()
                 if eng.DOCTOR_META.get(dk, {}).get("active", True)
                 or dk in busy_keys or n in busy_names]
        # форме — активные справочника: выключенному запись ответит bad_off
        form_items = list(eng.ACTIVE_DOCTORS.items()) or items
    orders = await _day_orders(rows)
    docs = await _visit_docs(rows)
    # отбор «Lista zilei» — только у общего дня: день врача его не читает
    cards = _collect_cards(rows, _visit_labs(d, rows, orders, one), docs)
    m = pday.model(d, items, cards, form_items, rows, "" if doctor else f)
    # та же канва, что у панели этого дня: у общего дня они обязаны совпадать (suite_day_parity)
    m["canvas"] = pcanvas.model(d, rows, cards, _svc_colors, only=one)
    if one and one in eng.DOCTORS:
        # факты — только у дня одного врача, не в блоках канвы: те едут в каждом конверте живого канала
        m["extras"] = await _visit_facts(d, rows, one, orders, docs)
    m["lab"] = await clab.day_line(d, [
        {"id": r["id"], "pid": r["patient_id"], "doctor_id": one or r.get("doctor_id") or "",
         "time": r["starts_at"].astimezone(eng.TZ).strftime("%H:%M"), "patient": r["name"] or ""}
        for r in _seen_visits(rows)])
    m["minical"] = ppanel.minical(d, datetime.now(eng.TZ).date(), _RO_MONTHS,
                                  base=f"/admin/doctor/{doctor}" if doctor else "/admin/all",
                                  busy=await _busy_days(d, one))
    m["notice"] = _notice(scope)
    # группы выбирает тот, кто видит весь журнал: врачу выбирать не из кого
    m["groups"] = dgroups.live() if scope is None else []
    return m


async def _busy_days(d: date, doctor: str = "") -> set:
    """Точки мини-календаря: дни шести недель `panel.minical` с живой записью (без отмен и заметок), врача — его."""
    first = d.replace(day=1)
    m_start = first - timedelta(days=first.weekday())
    m0 = datetime(m_start.year, m_start.month, m_start.day, tzinfo=eng.TZ)
    return {r["starts_at"].astimezone(eng.TZ).date()
            for r in await db.appointment_days(m0, m0 + timedelta(days=42))
            if r["status"] != "cancelled" and r["source"] != "note"
            and (not doctor or of_doctor(r, doctor))}


def _seen_visits(rows: list) -> list:
    """Визиты дня, о пациентах которых говорят факты и строка лаборатории: с пациентом, не заметки, не отменённые."""
    return [r for r in rows if r.get("patient_id") and r["source"] != "note" and r["status"] != "cancelled"]


async def _day_orders(rows: list) -> dict:
    """Заказы лаборатории пациентов дня (`core/lab.day_orders`) — одна выборка на день: факты и окна визита берут её."""
    pids = sorted({r["patient_id"] for r in _seen_visits(rows)})
    return await clab.day_orders(pids) if pids else {}


def _visit_labs(d: date, rows: list, orders: dict, one: str | None) -> dict:
    """Метки лаборатории окна визита по id — правилом фактов дня врача; врач — дня или самого визита."""
    out = {}
    for r in _seen_visits(rows):
        marks = clab.visit_marks(orders.get(r["patient_id"], []), r["id"], one or r.get("doctor_id") or "", d)
        if marks:
            out[r["id"]] = marks
    return out


async def _visit_docs(rows: list) -> dict:
    """Неподписанные бланки по id визита (`core/forms.marks`) — одна выборка на день: блок, карточка и факты берут её."""
    own = _seen_visits(rows)
    pids = sorted({r["patient_id"] for r in own})
    if not pids:
        return {}
    f = await db.day_patient_forms(pids, forms.DAY_CATS)
    pdf_ok = pdf.available()
    by_pid = {pid: forms.marks(f["docs"].get(pid, []), f["plan"].get(pid, []), f["anam"].get(pid), pdf_ok)
              for pid in pids}
    return {r["id"]: by_pid[r["patient_id"]] for r in own if by_pid[r["patient_id"]]}


async def _visit_facts(d: date, rows: list, dk: str, orders: dict, docs: dict) -> dict:
    """Факты карточки визита дня врача `dk` по id визита: риски, анамнез, план, визиты, бланки, неявки, лаборатория."""
    own = _seen_visits(rows)
    if not own:
        return {}
    day_start = datetime(d.year, d.month, d.day, tzinfo=eng.TZ)
    pids = sorted({r["patient_id"] for r in own})
    f = await db.day_patient_facts(pids, day_start, day_start + timedelta(days=1))
    out: dict[str, dict] = {}
    for r in own:
        pid = r["patient_id"]
        prior = [v for v in f["visits"].get(pid, [])
                 if v["starts_at"] < r["starts_at"] and v["id"] != r["id"]]
        nxt = next((v for v in f["ahead"].get(pid, []) if v["starts_at"] > r["starts_at"]), None)
        nxt_at = nxt["starts_at"].astimezone(eng.TZ) if nxt else None
        anam = f["anam"].get(pid)
        risks = merge_risks(f["alerts"].get(pid, []), anam)
        out[str(r["id"])] = {
            "nth": len(prior) + 1,
            # последний первым; первый — «ultima», за ним ранние визиты
            "last": [{"date": v["starts_at"].astimezone(eng.TZ).date().isoformat(),
                      "what": (v.get("tratament") or "").strip() or v["service"] or ""}
                     for v in prior[::-1][:3]],
            "next": ({"date": nxt_at.date().isoformat(), "time": nxt_at.strftime("%H:%M"),
                      "what": nxt["service"] or ""} if nxt and nxt_at else None),
            "risks": risks,
            # собран ли анамнез: нет — экран ставит серое «Anamneză necompletată»
            "anam": anam is not None,
            # заявил, что здоров (`anamneza.NONE_KEY`): ISO-дата последнего сохранения опросника
            "denies": (since.astimezone(eng.TZ).date().isoformat()
                       if (since := denied_since(anam)) else None),
            "plan": [{"tooth": it["tooth"], "proc": it["procedure"],
                      "work": it["status"] == "in_lucru"}
                     for it in f["plan"].get(pid, [])],
            # то же правило, что у вкладки «Documente»: [{key, state none|stale, sign}], всё подписано — []
            "docs": docs.get(r["id"], []),
            # неявка позже этого визита — и в тот же день — ему счёт не портит
            "noshow": _iso_days(v for v in f["noshow"].get(pid, []) if v["starts_at"] < r["starts_at"]),
            "late_cancel": _iso_days(v for v in f["late"].get(pid, []) if v["starts_at"] < r["starts_at"]),
            # статус заказа — сегодняшний: на прошлом дне метка значит «до сих пор не в клинике»
            "lab": clab.visit_marks(orders.get(pid, []), r["id"], dk, d),
        }
    return out


def _iso_days(rows) -> list[str]:
    return [v["starts_at"].astimezone(eng.TZ).date().isoformat() for v in rows]


async def _patient_marks(pid: int, d: date, dk: str = "") -> dict:
    """Окну записи на день `d` к врачу `dk`: неявки, поздние отмены и заказы без связи с визитом — правила дня врача."""
    day_start = datetime(d.year, d.month, d.day, tzinfo=eng.TZ)
    m = await db.patient_misses(pid, day_start, day_start + timedelta(days=1))
    orders = await clab.day_orders([pid])
    return {"noshow": _iso_days(m["noshow"]), "late_cancel": _iso_days(m["late"]),
            "lab": clab.visit_marks(orders.get(pid, []), None, dk, d)}


async def _panel_live(d: date, now: datetime, scope: str | None = None) -> dict:
    """Живое состояние панели по журналу вошедшего (`scope`); `now` — аргументом, чтобы проверка назвала момент."""
    day_start = datetime(d.year, d.month, d.day, tzinfo=eng.TZ)
    # выборка одна не ради скорости: два запроса подряд — два разных дня, если между ними записались
    # со второго места, и канал отдал бы состояние, которого не было ни на одном экране
    entered = await pinbox.today(now)
    rows = pinbox.mark(await with_late([r for r in await db.day_appointments(day_start, day_start + timedelta(days=1))
                                        if mine(r, scope)]), entered)
    inbox = await pinbox.model(now, scope, entered)
    cards = _collect_cards(rows, _visit_labs(d, rows, await _day_orders(rows), _only(scope)), await _visit_docs(rows))
    # ёмкость загрузки — кресла, которые человек видит: все активные, своё
    # или ни одного (иначе врач видел бы «3% ocupare» на свой полный день)
    active_dks = ([dk for dk in eng.DOCTORS
                   if eng.DOCTOR_META.get(dk, {}).get("active", True)] if scope is None
                  else [scope] if scope else [])
    busy_days = await _busy_days(d, scope or "") if scope != "" else set()
    return {
        # подпись дня — в конверте рядом с эхом `date`: в полночь дата, подпись и данные приходят одним ответом
        "day_label": pday.day_title(d),
        "day_long": pday.day_long(d, _RO_MONTHS),
        "canvas": pcanvas.model(d, rows, cards, _svc_colors, only=_only(scope)),
        "agenda": ppanel.agenda(d, rows, cards, _svc_colors, _AG_CLS, now),
        # `now.date()`, а не `d`: с днём листания метка «сегодня» (tdy) ехала бы за листанием
        "minical": ppanel.minical(d, now.date(), _RO_MONTHS, busy=busy_days),
        # загрузка кресел дня — подзаголовок панели («N programări · X% grad
        # de ocupare»); та же формула, что у «Statistici» и карточки врача
        "occupancy": {"value": ppanel.occupancy_pct(d, rows, active_dks)},
        # диалогам — матрица и списки в конверте, как у модели дня: постоянны и отпечаток не двигают, а второй
        # канал — второе место, где можно забыть (диалог без кнопок на одном экране из двух); ~1 КБ на ответ 200
        "actions": all_status_actions(),
        "note_actions": all_status_actions(is_note=True),
        "note_ends": pday.note_ends(d),
        "slotform": pday.slot_form(d),
        # «La recepție» — про сегодня (`now`), не про день листания; в конверте — чтобы отметка звонка
        # со второго места доехала каналом, как запись
        "desk": {**await pdesk.desk_model(now, scope),
                 # места с желающими и переносы на них сегодня — тем же конвертом и тем же
                 # `scope`: место со второго ПК доезжает каналом, как запись
                 "earlier": await pwait.desk(now, scope)},
        # заказы в лабораторию (просрочено, gata de ridicat, визит без работы) —
        # про СЕГОДНЯ и только по дню, как desk; цен в плашке нет
        "lab": await clab.dash_model(request_user(), now.date(), scope),
        # склад: ниже порога и сроки — про СЕГОДНЯ, только по дню; врачу — null
        "stock": await cstock.dash_model(request_user(), now.date()),
        # подсказка учётки без врача — состоянием, в том же конверте
        "notice": _notice(scope),
        # пришедшее с телефонов сотрудников; не приходило ничего — нет и ключа
        **({"inbox": inbox} if inbox else {}),
    }


async def _canvas_model(d: date, scope: str | None = None) -> dict:
    """Канва панели (весь день, отбор только по праву) тем же путём, что живой канал: своя сборка разошлась бы молча."""
    return (await _panel_live(d, datetime.now(eng.TZ), scope))["canvas"]


@router.get("/admin/locuri", response_class=HTMLResponse)
async def admin_places(request: Request):
    """Экран «Locuri eliberate»: свой, а не блок экрана SMS — у Basic модуля SMS нет, а врачу
    экран SMS закрыт. Данные — `GET /api/schedule/places`."""
    if (deny := _guard(request)) is not None:
        return deny
    return react_shell("schedule_places", request.url.path,
                       shell_model("dash", "", title="Locuri eliberate"))


@router.get("/admin/all", response_class=HTMLResponse)
async def admin_all(request: Request, date_q: str = Query("", alias="date"),
                    f: str = ""):
    if (deny := _guard(request)) is not None:
        return deny
    d = _parse_date(date_q) if date_q else datetime.now(eng.TZ).date()
    # в узел — только известный отбор «Lista zilei»: чужое `?f=` сервер молча игнорирует
    params = {"date": d.isoformat()}
    if f in pday.TILE_FILTERS:
        params["f"] = f
    return react_shell("schedule_all", "/admin/all",
                       # подзаголовок печатает экран: дата словами и сводка дня
                       shell_model("prog", ""), params)


@router.get("/admin/cabinet", response_class=HTMLResponse)
async def admin_cabinet(request: Request, doctor: str = ""):
    """Экран «у кресла» (контракт docs/dentpilot-2/chair-mode.md): планшет
    врача над креслом. Кто в кресле — `GET /api/chair`, здесь только оболочка.
    Старой страницы у кресла не было никогда.
    """
    if (deny := _guard(request)) is not None:
        return deny
    dk = _chair_doctor(doctor)
    return react_shell("chair", "/admin/cabinet", shell_model("prog", "cabinet"),
                       {"doctor": dk} if dk else None)


def _chair_doctor(asked: str) -> str:
    """Чьё кресло (страница и `GET /api/chair`): при полном праве — по адресу, у врача — только своё, без врача — ничьё."""
    scope = my_scope()
    if scope is None:
        return pchair.resolve_doctor(asked, request_user(), eng.DOCTORS)
    return scope


# «Înapoi» ведёт только в журнал: чужой адрес в `back` был бы открытым редиректом
_BACK = re.compile(r"^/admin(?:/all|/doctor/[\w-]+)?(?:\?[^\s\"'<>]*)?$")


@router.get("/admin/visit/{appt_id}/talon", response_class=HTMLResponse)
async def admin_visit_ticket(request: Request, appt_id: int, back: str = "", fara: str = ""):
    """Талон визита. Лист только читает: код рождает нажатие (`/link`), `fara` — просили без кода."""
    if (deny := _guard(request)) is not None:
        return deny
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return HTMLResponse(msg_view("mv_gone")["text"], status_code=404)
    if not mine(cur, my_scope()):
        return HTMLResponse(msg_view("other_doctor")["text"], status_code=403)
    if not call_fields(cur)["callable"]:
        return HTMLResponse(ptalon.CLOSED, status_code=409)
    p = await db.get_patient(cur["patient_id"])
    link = "" if fara else await plink_loop.visit_known(appt_id)
    data = {"clinic": eng.CLINIC_NAME, "address": (eng.CONFIG or {}).get("address"), "phone": eng.CLINIC_PHONE,
            "start": cur["starts_at"].astimezone(eng.TZ), "link": link}
    return HTMLResponse(ptalon.render(p["lang"] if p else "", data, back if _BACK.match(back or "") else "/admin",
                                      missed=not link and not fara and plink_loop.page_on()))


@router.get("/admin/doctor/{dk}", response_class=HTMLResponse)
async def admin_doctor(request: Request, dk: str,
                       date_q: str = Query("", alias="date")):
    if (deny := _guard(request)) is not None:
        return deny
    if dk not in eng.DOCTORS:
        return RedirectResponse("/admin")
    scope = my_scope()
    if scope is not None and dk != scope:
        # день чужого врача не открывается — на свой журнал
        return RedirectResponse("/admin/all")
    d = _parse_date(date_q) if date_q else datetime.now(eng.TZ).date()
    return react_shell("schedule_doctor", f"/admin/doctor/{dk}",
                       # подзаголовок печатает экран: врач, дата словами, сводка
                       shell_model("prog", ""),
                       {"date": d.isoformat(), "dk": dk})


async def _book_appt(adate: str, atime: str, adoctor: str, aservice: str,
                     aname: str, aphone: str = "", anophone: str = "",
                     abirth: str = "", asms: bool | None = None,
                     adone: bool = False, adur: str = "",
                     aroom: str = "", origin: str = "appt",
                     aearly: bool = False, hold: int | None = None,
                     was: dict | None = None) -> tuple[str, int | None]:
    """Ручная запись (окно «Programare nouă», диалог часа панели): (код из `MSG_BANNER`, id записи или None)."""
    try:
        d = date.fromisoformat(adate)
        hh, mm = atime.split(":")
        dt = datetime(d.year, d.month, d.day, int(hh), int(mm), tzinfo=eng.TZ)
    except (ValueError, AttributeError):
        return "bad", None
    doctor = eng.DOCTORS.get(adoctor)
    svc = eng.SERVICES.get(aservice)
    name = aname.strip()[:80]
    phone = aphone.strip()[:25]
    # «fără telefon» — галочкой, не пустым полем: пустой без галочки — bad_phone; с галочкой набранный
    # номер отбрасывается — галочка, поставленная руками, весит больше забытого в поле текста
    if anophone:
        phone = ""
    digits = "".join(ch for ch in phone if ch.isdigit())
    # каждая причина отказа называет себя: по общему «Date invalide» не видно, какое поле чинить
    if not doctor or not svc:
        return "bad", None
    if not eng.in_agenda(aservice):
        return "svc_not_agenda", None   # строка только прайса плана — не тип записи
    dur = eng.svc_duration(aservice)
    if adur:
        if not adur.isdigit() or not eng.dur_ok(int(adur)):
            return "bad_dur", None
        dur = int(adur)
    if not name:
        return "bad_name", None
    # 6–15 цифр: от 6 национальных цифр до максимума E.164; молдавский формат отверг бы иностранца у стойки
    if not anophone and not 6 <= len(digits) <= 15:
        return "bad_phone", None
    if code := eng.place_refusal(adoctor, dt, dur):
        return code, None
    year, bdate = None, None
    if abirth.strip():
        try:
            parsed = date.fromisoformat(abirth.strip()[:10])
        except ValueError:
            return "bad_bd", None
        if not (1900 <= parsed.year and parsed <= date.today()):
            return "bad_bd", None
        year, bdate = parsed.year, parsed.isoformat()
    if aroom and not eng.room_allowed(adoctor, aroom):
        return "bad_room", None
    plan = eng.room_plan(adoctor)
    # спрашиваем до записи: после неё карточку может создать эта же запись, и «существующий» не отличить от нового
    existing = await db.patient_name_by_phone(phone)
    r = await db.admin_add(name, phone, svc["ro"], doctor, dt, birth_year=year,
                           birth_date=bdate,
                           doctor_id=adoctor, service_id=aservice,
                           duration_min=dur, duration_set=bool(adur),
                           rooms=plan, room=aroom or None, origin=origin, hold=hold, was=was)
    msg = "ok" if isinstance(r, int) else (r or "conflict")
    if isinstance(r, int) and not anophone:
        await _apply_sms(r, asms)
        if aearly:
            await _set_earlier(r, True)
    # визит лёг в чужую карточку (чаще ребёнок на телефоне родителя): запись проходит, но названа вслух —
    # иначе ошибку найдут на бланке 043/e; сравниваем личное имя: «Ion» и «Ion Popescu» — один человек
    if msg == "ok" and existing and name.strip():
        was, now = existing.strip().lower().split(), name.strip().lower().split()
        if was and now and was[0] != now[0]:
            msg = "ok_other"
    # прошлое не запрещаем, но закрытый день называем (граница — schedule.md › «Запись в прошлое»)
    if msg == "ok" and eng.is_past_day(dt.date()):
        msg = "ok_past"
        # визит с бумаги: сразу «finalizată», той же сменой статуса, что
        # кнопка (летопись получает строку статуса)
        if adone and isinstance(r, int) and not await db.set_status(r, "done"):
            msg = "ok_past_done"
    # последним: предупреждения о чужой карточке и о прошедшем дне важнее
    if msg == "ok" and await db.appt_room_busy(r, plan):
        msg = "room_busy"
    return msg, (r if isinstance(r, int) else None)


async def _book_pick(pid, adate: str, atime: str, adoctor: str, aservice: str,
                     asms: bool | None = None, adone: bool = False, adur: str = "",
                     aroom: str = "", aearly: bool = False, hold: int | None = None,
                     was: dict | None = None) -> tuple[str, int | None]:
    """Запись окна журнала в ВЫБРАННУЮ фишу: повторного пациента не вписывают заново и не плодят
    двойника. Фиша известна по номеру — визит ставит `book.book_visit`, как перенос из Google;
    имя и телефон окна не читаются, и фиша не переписывается. Номер из тела — догадке не верим:
    не число, нет такой фиши, обезличенная — `pick_gone`, а не новая фиша по имени."""
    if not isinstance(pid, int) or isinstance(pid, bool):
        return "pick_gone", None
    p = await db.get_patient(pid)
    if p is None or db.is_erased(p):
        return "pick_gone", None
    try:
        d = date.fromisoformat(adate)
        hh, mm = atime.split(":")
        start = datetime(d.year, d.month, d.day, int(hh), int(mm), tzinfo=eng.TZ)
    except (ValueError, AttributeError):
        return "bad", None
    # не число — заведомо недопустимая длина: `bad_dur` в своём месте порядка проверок
    minutes = (int(adur) if adur.isdigit() else 0) if adur else None
    b = await book.book_visit(pid, adoctor, start, aservice, minutes=minutes, room=aroom, done=adone,
                              hold=hold, was=was)
    if b.ok:
        await _apply_sms(b.appt_id, asms)
        if aearly:
            await _set_earlier(b.appt_id, True)
    return b.code, b.appt_id


async def _set_earlier(appt_id: int, on: bool) -> str:
    """Галочка «Vrea mai devreme» (окно записи и окно визита): «» — сделано или уже так,
    `wl_not` — записи она не положена (не «programată», без пациента, в прошлом: визит
    задним числом раньше не станет). Строка летописи — только на перемене: это запись
    просьбы пациента словом вошедшего."""
    r = await db.earlier_appt(appt_id)
    if r is None:
        return "mv_gone"
    if not earlier_able(r):
        return "wl_not"
    if await db.earlier_set(appt_id, on):
        await db.log_event(r["patient_id"], "earlier", db.EARLIER_EVENT[on])
    return ""

async def _apply_sms(appt_id: int, want: bool | None) -> None:
    """Галочка «SMS reminder» окна записи → `patients.sms_off` пациента записи; нет поля — согласие не трогаем."""
    # поле читается только там, где окно его рисует (`day.sms_box()`), а не по доверию браузеру:
    # врач без `PERM_SMS` присланным полем согласие не тронет
    if want is None or not pday.sms_box():
        return
    pid = await db.appt_patient_id(appt_id)
    if pid is None:
        return
    off = not want
    # летопись — только на перемене: иначе строка множилась бы на каждой записи постоянного пациента
    if await db.set_sms_off(pid, off):
        await db.log_event(pid, "sms_off", db.SMS_OFF_EVENT[off])


async def _add_note(ndate: str, ntime: str, ndoctor: str, ntext: str,
                    nuntil: str = "") -> str:
    """Заметка стойки (вкладка «Notiță»): блокировка часов приёма, «с 15 до 18» — 15, 16 и 17; код — из `MSG_BANNER`."""
    try:
        d = date.fromisoformat(ndate)
        start_h = int(ntime.split(":")[0])
        until_h = int(nuntil) if nuntil.strip() else start_h + 1
    except (ValueError, AttributeError):
        return "bad"
    doctor = eng.DOCTORS.get(ndoctor)
    text = ntext.strip()[:120]
    # часы — из day_slots: обед внутри диапазона перепрыгивается, а не блокируется
    day_hours = [x.hour for x in eng.day_slots(d)]
    hours = [h for h in day_hours if start_h <= h < until_h]
    if not doctor or not text or not hours or until_h <= start_h:
        return "bad"
    # выключенному — «bad», а не «bad_off», как у записи: расхождение старое, менять — отдельным решением
    if not eng.DOCTOR_META.get(ndoctor, {}).get("active", True):
        return "bad"
    ok_cnt = fail_cnt = 0
    for h in hours:
        dt = datetime(d.year, d.month, d.day, h, 0, tzinfo=eng.TZ)
        if await db.add_note(doctor, dt, text, doctor_id=ndoctor) is not None:
            ok_cnt += 1
        else:
            fail_cnt += 1
    if fail_cnt == 0:
        msg = "ok_note"
    elif ok_cnt:
        msg = "part_note"
    else:
        msg = "conflict"
    return msg


TRAY_MAX = 50
_ROWID_MAX = 2 ** 63 - 1


def _tray_ids(raw: str) -> list[int]:
    """Номера визитов лотка из адреса: что не номер строки базы — отброшено, повторы сняты, не больше потолка."""
    # номера приходят из памяти браузера: `isdigit` верен и для «²», а число длиннее целого базы драйвер не примет
    nums = (int(x) for x in raw.split(",") if x.isascii() and x.isdigit() and len(x) <= 19)
    return list(dict.fromkeys(n for n in nums if n <= _ROWID_MAX))[:TRAY_MAX]


async def _tray_state(ids: list[int], scope: str | None) -> dict:
    """Что сейчас с визитами лотка «De mutat»: чужие вошедшему не называются, исчезнувшие и заметки — в `gone`."""
    rows = [r for r in await db.appointments_by_ids(ids) if r["source"] != "note"]
    found = {r["id"] for r in rows}
    items = []
    for r in rows:
        if not mine(r, scope):
            continue
        st = r["starts_at"].astimezone(eng.TZ)
        dk = r["doctor_id"] if r["doctor_id"] in eng.DOCTORS else ""
        items.append({
            "id": r["id"], "date": st.date().isoformat(), "time": st.strftime("%H:%M"),
            "min": st.hour * 60 + st.minute, "dur": int(r["duration_min"] or 60),
            "dk": dk, "doctor": r["doctor"] or "", "name": r["name"] or "—",
            "service": r["service"] or "", "service_id": r["service_id"] or "",
            # дверь записи берёт только услугу журнала: копии иного визита услугу выбирают в окне
            "svc_ok": eng.in_agenda(r["service_id"] or ""),
            "comment": r["comment"] or "", "pid": r["patient_id"], "status": r["status"],
            # то же правило, что у блока канвы (`day.appt_view`): активный визит из колонки врача
            "movable": bool(dk) and r["status"] in db.ACTIVE_STATUSES,
            "bar": _svc_colors(r)[1],
            **room_fields(r),
        })
    return {"items": items, "gone": [i for i in ids if i not in found]}


async def _set_comment(appt_id: int, comment: str, was: str | None = None) -> str:
    """Комментарий ресепшена. 300 знаков режет СЕРВЕР, а не только поле:
    `maxlength` у устаревшей вкладки может быть другим, а в фишу и в 043/e
    уезжает то, что легло в базу."""
    code = await db.set_comment(appt_id, comment.strip()[:300], was)
    return {"": "ok_comment", "stale": "comment_stale", "erased": "pat_erased"}[code]


# визит уже не такой, каким его видели (`db.appt_changed`): стойке слово одно, телефону важно, чем именно
_STALE = {"erased": "pat_erased", "stale": "appt_stale", "moved": "appt_moved", "cancelled": "appt_cancelled", "came": "appt_came"}


async def _move_appt(appt_id: int, mdate: str, mtime: str, mdoctor: str,
                     mroom: str = "", keep_sms_skip: bool = False,
                     warn_past: bool = False, chain: int | None = None, minutes: int | None = None,
                     was: dict | None = None, won: dict | None = None) -> str:
    """Перенос визита (перетаскивание и окно «Mută»); `chain` — место «Mută», `was` и `won` — как у `db.move_appointment`."""
    try:
        d = date.fromisoformat(mdate)
        hh, mm = mtime.split(":")
        dt = datetime(d.year, d.month, d.day, int(hh), int(mm), tzinfo=eng.TZ)
    except (ValueError, AttributeError):
        return "bad"
    doctor = eng.DOCTORS.get(mdoctor)
    if not doctor:
        return "bad"
    # визита нет — отказ скажет сам перенос
    cur = await db.appointment_brief(appt_id)
    dur = int((cur or {}).get("duration_min") or 60)
    # проверяет сервер: браузер не кладёт блок в закрытую ячейку, но вкладка живёт долго, а часы меняют на другом экране
    if minutes is not None and minutes != dur:
        if not eng.dur_ok(minutes):
            return "bad_dur"
        if cur is not None and (code := duration_refusal(cur)):
            return code
        # длиннее — влезает целиком, как у `_set_duration`; короче — правило переноса
        if code := eng.place_refusal(mdoctor, dt, minutes, moving=minutes < dur):
            return code
    elif code := eng.place_refusal(mdoctor, dt, dur, moving=True):
        return code
    if mroom and not eng.room_allowed(mdoctor, mroom):
        return "bad_room"
    plan = eng.room_plan(mdoctor)
    # летопись читают без журнала под рукой: другой день назван датой, а не одним часом
    other_day = cur is not None and cur["starts_at"].astimezone(eng.TZ).date() != d
    code = await db.move_appointment(appt_id, mdoctor, doctor, dt,
                                     when=dt.strftime("%d.%m.%Y %H:%M" if other_day else "%H:%M"),
                                     rooms=plan, room=mroom or None,
                                     keep_sms_skip=keep_sms_skip, minutes=minutes, won=won,
                                     # проверки выше — про визит, прочитанный без замка
                                     was=was or cur and {k: cur[k] for k in ("starts_at", "doctor_id")})
    if code == "same":
        return "ok_move"
    if not code and cur is not None and cur["source"] != "note" and (
            cur["starts_at"] != dt or cur["doctor_id"] != mdoctor):
        await _freed(cur, "chain" if chain else "move", chain)
    # предупреждение о прошедшем дне важнее занятого кабинета — как у записи
    if not code and warn_past and other_day and eng.is_past_day(d):
        return "ok_move_past"
    # работа лаборатории, привязанная к визиту, придёт позже нового дня; слово с датой — у маршрута `/move`
    if not code and other_day and cur.get("patient_id") and await clab.move_vine(appt_id, cur["patient_id"], d):
        return "ok_move_lab"
    if not code and await db.appt_room_busy(appt_id, plan):
        return "room_busy"
    return {"": "ok_move", "gone": "mv_gone", "closed": "mv_closed", **_STALE}.get(code, code)


async def _freed(cur: dict, cause: str, chain: int | None = None) -> None:
    """Время визита `cur` освободилось — место для желающих того же врача. Правку журнала,
    которая уже сделана, сбой списка мест не отменяет: ошибка — в лог."""
    try:
        await cwait.freed(cur.get("doctor_id"), cur.get("doctor") or "", cur["starts_at"],
                          int(cur.get("duration_min") or 60), cur.get("room_id"), cause,
                          appt_id=cur.get("id"), parent_id=chain)
    except Exception:                                    # noqa: BLE001
        log.exception("waitlist: freed failed for appt %s", cur.get("id"))


async def _set_room(appt_id: int, room: str) -> str:
    """Перевод записи в другой кабинет её врача; код — из `MSG_BANNER`."""
    cur = await db.appointment_brief(appt_id)
    if cur is None or cur["source"] == "note":
        return "mv_gone"
    plan = eng.room_plan(cur["doctor_id"])
    code = await db.set_appt_room(appt_id, room, plan)
    if code:
        return {"gone": "mv_gone", "closed": "room_closed"}.get(code, code)
    return "room_busy" if await db.appt_room_busy(appt_id, plan) else "ok_room"


async def _set_service(appt_id: int, sid: str) -> str:
    """Смена процедуры у стоящей записи (окно визита); кто и на что вправе — `visits.service_refusal`."""
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return "mv_gone"
    if code := service_refusal(cur, sid):
        return code
    if cur["service_id"] == sid:
        return ""
    dk = cur["doctor_id"]
    # ручная длительность (`duration_set`) процедурой не перебивается — интервал тот же, часы проверять нечего
    dur = (int(cur["duration_min"] or 60) if cur.get("duration_set")
           else eng.svc_duration(sid))
    # часы — только при удлинении: короче визит лежит в своём интервале, и отказ не дал бы сократить визит
    # внахлёст с закрытием; график врача — только у будущего старта: идущему визиту обещать нечего
    if dur > int(cur["duration_min"] or 60):
        start = cur["starts_at"].astimezone(eng.TZ)
        if not eng.fits_clinic(start, dur):
            return "outside"
        if not eng.is_past(start) and not eng.fits_doctor(dk, start, dur):
            return "outside_doc"
    code = await db.set_appt_service(appt_id, sid, eng.SERVICES[sid]["ro"], dur,
                                     rooms=eng.room_plan(dk))
    return {"": "ok_svc", "gone": "mv_gone",
            "closed": "svc_closed"}.get(code, code)


async def _set_duration(appt_id: int, minutes: str) -> str:
    """Длительность визита руками (окно визита): проверки — как у `_set_service`, кто вправе — `duration_refusal`."""
    if not minutes.isdigit() or not eng.dur_ok(int(minutes)):
        return "bad_dur"
    dur = int(minutes)
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return "mv_gone"
    if code := duration_refusal(cur):
        return code
    if dur > int(cur["duration_min"] or 60):
        start = cur["starts_at"].astimezone(eng.TZ)
        if not eng.fits_clinic(start, dur):
            return "outside"
        if not eng.is_past(start) and not eng.fits_doctor(cur["doctor_id"], start, dur):
            return "outside_doc"
    code = await db.set_appt_duration(appt_id, dur,
                                      rooms=eng.room_plan(cur["doctor_id"]))
    return {"": "ok_dur", "gone": "mv_gone",
            "closed": "dur_closed"}.get(code, code)


async def _set_status(appt_id: int, to: str, by: str = "", hold: bool = False, was: dict | None = None,
                      at: datetime | None = None) -> str:
    """Смена исхода по ребру матрицы кнопок: «» — сделано (и повтор); визит уже не такой, как в `was`, — код из `_STALE`."""
    if to not in {"waiting", "arrived", "done", "noshow", "cancelled", "confirmed"}:
        return "bad"
    # нет `by` — «не сообщали» (старая вкладка, заметка): отмена остаётся неизвестно чьей и в счёт не идёт
    if by and by not in db.CANCEL_BY:
        return "bad"
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return "mv_gone"
    # без этого «Eliberează ora» старого экрана отменила бы визит уже вписанного пациента
    if hold and cur["source"] != "note":
        return "hold_taken"
    if cur["status"] == to:
        return ""
    held = cur["source"] == "note" and is_hold(await db.hold_row(appt_id) or cur)
    said = {**_STALE, "closed": "appt_closed", "future": "appt_future"}
    if changed := db.appt_changed(cur, was, to):
        return said[changed]
    # возврат в «programată» — из любого состояния: это исправление промаха, db.set_status стирает оба штампа
    # ожидания (иначе мусорная пара попала бы в среднее); кнопки живых состояний его не рисуют
    allowed = {a["to"] for a in status_actions(cur["status"], cur["source"] == "note")}
    if to != "confirmed" and to not in allowed:
        return "bad_step"
    # код отказа, а не «не получилось»: «занято у медика» и «у пациента уже
    # есть запись на этот час» чинятся по-разному, и регистратуре нужно
    # знать, ЧТО именно занято (см. db.set_status)
    day_end = datetime.combine(datetime.now(eng.TZ).date() + timedelta(days=1), datetime.min.time(), tzinfo=eng.TZ)
    code = await db.set_status(appt_id, to, rooms=eng.room_plan(cur["doctor_id"]), day_end=day_end,
                               by=(None if to != "cancelled" else db.CANCEL_CLINIC if held
                                   else by or None if cur["source"] != "note" else None),
                               stamp=True, hold=held, at=at,
                               # ребро проверено по этому статусу: под замком он обязан быть тем же
                               was={**(was or {}), "status": cur["status"]})
    if code == "same":
        return ""
    if code in said:
        return said[code]
    if not code:
        # отмена живого визита освобождает его время; «не пришёл» — нет (место в прошлом)
        if to == "cancelled" and cur["status"] in db.ACTIVE_STATUSES and (cur["source"] != "note" or held):
            await _freed(cur, "cancel")
        return "" if not held else "hold_freed" if to == "cancelled" else "hold_back"
    if held:
        return code if code == "hold_taken" else "hold_lost"
    return code if code in {"conflict", "dup"} else "conflict"

