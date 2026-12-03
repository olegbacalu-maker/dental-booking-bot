"""JSON API журнала (DentPilot 2.0): неделя (C24), день и его действия (C25),
живой канал панели (C27), кресло.

Правила живут в `week.py` / `day.py` / `canvas.py` / `panel.py` и в
`routes.py`: состав колонок, счётчики, цвет чипа, список часов формы и все
пять правил записи считает сервер, клиент их только раскладывает.

⛔ Ни одного правила ЗДЕСЬ нет. Маршрут зовёт правило из `routes.py` и
возвращает его код (`MSG_BANNER`). Появись здесь своя проверка — окно записи
на «Programări» и диалог часа на панели приняли бы визит по-разному, и
увидела бы это клиника.

⚠️ Действие отвечает СВЕЖИМ ДНЁМ ЭКРАНА: `?date=&doctor=` — это «где я
стою», тело запроса — «что я делаю». Поэтому запись на другую дату (поле даты
в форме редактируемое) возвращает день, на который смотрят, а не тот, куда
уехал визит.

⛔ Маршруты под `/api/` зовут `api_guard`, никогда `_guard`: тот отвечает
редиректом 303 на экран входа, и `fetch` сходил бы по нему сам, вернув 200 с
формой входа — экран показал бы пустой журнал как «успех».

⚠️ Дни приезжают СПИСКОМ показанных, а не семью позициями. Закрытый день
исчезает, если в нём нет записей, поэтому колонок 5, 6 или 7, и раскладка по
`weekday()` поставила бы субботу под воскресенье — правдоподобно и неверно.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Query, Request

from ... import db
from ... import engine as eng
from ...core.api import (api_body, api_guard, api_own_appt, api_own_doctor, api_require,
                         live_envelope, live_reply)
from ...core.auth import PERM_PLACES, PERM_SMS, remote_notice
from ...core.layout import msg_json, msg_view
from ...core.messages import busy_doctor_text
from ...core.visits import (_collect_cards, _parse_date, all_status_actions, mine, my_scope,
                            of_doctor, service_options, wa_message)
from . import chair as pchair
from . import day as pday
from . import next_visit as pnext
from . import offer as poffer
from . import panel as ppanel
from . import waitlist as pwait
from .routes import (_AG_CLS, _add_appt, _book_pick, _add_note, _canvas_model, _chair_doctor,
                     _day_model, _move_appt, _notice, _panel_live, _set_comment, _set_earlier,
                     _set_duration, _set_room, _set_service, _set_status,
                     _svc_colors, _week_model)

router = APIRouter()

# Коды удачи и коды спора с состоянием — как у фиши пациента (`patients/api`),
# чтобы клиент разбирал ответы журнала и фиши одинаково.
# ⚠️ Пустой код — это удача: так отвечает смена статуса, у которой баннера нет.
_OK = {"", "ok", "ok_note", "part_note", "ok_move", "ok_move_past", "ok_comment", "ok_past",
       "ok_past_done", "ok_other", "ok_svc", "ok_dur", "ok_room", "room_busy"}
_CONFLICT = {"conflict", "dup", "bad_off", "mv_gone", "mv_closed", "past", "bad_step",
             "svc_closed", "svc_doc", "dur_closed", "room_closed", "pick_gone",
             "wl_not", "wl_closed", "wl_past", "wl_taken", "wl_fit", "wl_dup", "wl_gone"}
# какое поле формы подсветить при 422; отказ без поля оставляет его пустым
_FIELD = {"bad": "time", "bad_time": "time", "outside": "time",
          "outside_doc": "time", "bad_name": "name", "bad_phone": "phone",
          "bad_bd": "birth", "bad_dur": "duration", "bad_room": "room",
          "svc_not_agenda": "service"}


# Поверхности, которым состояния НЕ отдаётся вовсе. ⛔ Это ПЕРЕЧИСЛЕНИЕ, а не
# «всё, кроме дня»: правило вида «всё, кроме X» живёт ровно до появления
# второго X (08-11, PLAN_ACTIVE), и вот он — фиша врача. Неизвестное значение
# `screen` по-прежнему получает день, и это нарочно: так ведёт себя и адрес
# страницы, у которого лишний параметр ничего не значит.
# `panel` — живая панель (C26.5.3): у неё ДРУГОЙ ключ колонки, и модель дня
# слила бы легаси-строку без `doctor_id` в колонку живого врача.
# `med` — фиша врача (C14+): у неё своя модель, и день журнала ей не подходит;
# свежие данные она берёт своим перечитыванием.
# `new_appt` — окно «Programare nouă» шапки вне дня журнала (22.10): дня
# экрана у него нет, после записи — плашка со ссылкой в журнал.
_NO_STATE = {"panel", "med", "new_appt"}


def _s(body: dict | None, key: str) -> str:
    v = (body or {}).get(key)
    return "" if v is None else str(v)


def _screen(date_q: str) -> date:
    """День, на который смотрят. Кривая дата молча открывает сегодняшний: адрес
    журнала набирают руками, и отказ вместо дня здесь бесполезен."""
    return _parse_date(date_q) if date_q else datetime.now(eng.TZ).date()


async def _done(code: str, d: date, doctor: str, field: str | None = None,
                f: str = "", screen: str = ""):
    """Ответ действия: отказ — кодом без данных, удача — свежим днём экрана.

    ⚠️ Свежий день приезжает В ТОМ ЖЕ ОТБОРЕ, в котором на него смотрят: с
    плиткой-фильтром ответ без `f` подменил бы отфильтрованный список полным,
    и запись «исчезла бы» из фильтра прямо на глазах.

    ⛔ А ПОВЕРХНОСТИ СО СВОЕЙ МОДЕЛЬЮ (`_NO_STATE`) состояния не отдаётся вовсе —
    ни на удаче, ни на отказе (C26.5.3). Причин две, и обе стреляют у клиники.
    Первая: здесь строится модель ДНЯ, у которой ДРУГОЙ ключ колонки, чем у
    канвы, — легаси-строка без `doctor_id` слилась бы в колонку живого врача,
    визит исчез бы с панели, час выглядел бы свободным, и в него записали бы
    второго (разбор — `admin-contract.md` › 2). Вторая шире: состояние на
    живой поверхности выпускается ровно одной дверью — `live_reply` вместе со
    своим отпечатком. Ответ действия отпечатка не несёт, значит любое
    состояние в нём — второй источник истины, не участвующий в протоколе.
    Клиент после команды просто спрашивает канал (`refresh()`).
    """
    if code not in _OK:
        return msg_json(False, code,
                        field=_FIELD.get(code, "") if field is None else field,
                        status=409 if code in _CONFLICT else 422)
    if screen in _NO_STATE:
        return msg_json(True, code)
    data = await _day_model(d, doctor, f, my_scope())
    if data is None:
        return msg_json(False, status=404)
    return msg_json(True, code, data=data)


@router.post("/api/schedule/desk/call/{aid}")
async def api_desk_call(request: Request, aid: int,
                        date_q: str = Query("", alias="date"),
                        doctor: str = Query(""), f: str = Query(""),
                        screen: str = Query("")):
    """Отметка звонка-подтверждения («De confirmat» на главной, 01.10; с 12.10
    и из карточки визита и меню на «Programări»): {result: ok | noanswer | ""}.
    Панели состояния не возвращает — как остальные её команды: экран спрашивает
    живой канал, и отметка доезжает до всех рабочих мест тем же конвертом.
    Дню журнала — свежий день в его отборе (`_done`), как после смены статуса."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(aid)) is not None:
        return deny
    body = await api_body(request)
    result = _s(body, "result")
    if result not in ("ok", "noanswer", ""):
        return msg_json(False, "bad", status=422)
    a = await db.appointment_brief(aid)
    if not a:
        return msg_json(False, "mv_gone", status=409)
    await db.set_appt_call(aid, result)
    if a.get("patient_id") and result:
        when = a["starts_at"].astimezone(eng.TZ).strftime("%d.%m %H:%M")
        await db.log_event(a["patient_id"], "call",
                           f"Confirmare telefonică ({when}): "
                           + ("confirmat" if result == "ok" else "nu răspunde"))
    return await _done("", _screen(date_q), doctor, field="", f=f, screen=screen)


@router.get("/api/schedule/week")
async def api_week(request: Request, date_q: str = Query("", alias="date")):
    """Неделя, в которую попал день: колонки, чипы, итог, соседние недели.

    ⚠️ Кривая дата молча открывает текущую неделю: адрес журнала набирают
    руками, и отказ вместо календаря здесь бесполезен.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    d = _screen(date_q)
    data = await _week_model(d, my_scope())
    # день, от которого открыли неделю: ссылки «Zi» и «Săptămâna» ведут на
    # него, а не на понедельник
    data["day"] = d.isoformat()
    return msg_json(True, data=data)

@router.get("/api/schedule/day")
async def api_day(request: Request, date_q: str = Query("", alias="date"),
                  doctor: str = Query(""), f: str = Query("")):
    """День «Programări»: все врачи или один (`?doctor=dk`) — тот же построитель.

    ⚠️ Врачи и колонки канвы приезжают СПИСКОМ: врачей бывает ноль, один или
    все, и раскладка по фиксированным местам сломалась бы на первом
    выключенном.
    ⛔ Поля перетаскивания (`min`, `dur`, `busy`, `movable`) у блока канвы те
    же, что у панели: канва одна на оба экрана дня (06.10).
    """
    if (deny := api_guard(request)) is not None:
        return deny
    scope = my_scope()
    if doctor and scope is not None and doctor != scope:
        # права врача (22.10): день чужого врача — отказ, а не пустой день
        return msg_json(False, "other_doctor", status=403)
    d = _screen(date_q)
    data = await _day_model(d, doctor, f, scope)
    if data is None:
        return msg_json(False, status=404)
    # «Excel» дня — только с ПК программы (`auth.LOCAL_ONLY`, 02.11); в ответе,
    # а не в построителе: модель дня одна на всех, а это — про того, кто смотрит
    return msg_json(True, data={**data, "remote": remote_notice(request)})


# Экраны живого канала: имя → построитель состояния.
# ⚠️ Словарь отвечает «КАКОЙ ЭКРАН», а не «какой клиент»: построитель решает,
# есть ли у экрана живое состояние вообще.
# ⛔ Ключа раскладки старых страниц (`LIVE_RELOAD`) здесь НЕТ и не было: свяжи
# с ним канал — и со снятием старой панели (13.10) React-панель у клиники
# молча перестала бы получать состояние, отвечая «я не живая» сама себе.
_LIVE_SCREENS = {"panel": _panel_live}


@router.get("/api/schedule/live")
async def api_live(request: Request, screen: str = Query("panel"),
                   date_q: str = Query("", alias="date")):
    """Живое состояние экрана ДАННЫМИ: 204 «прежнее» или 200 со снимком.

    ⛔ Это не «ещё один способ получить канву». Живой журнал держится ровно на
    том, что сервер умеет сказать «не менялось», и цена ошибки тут не в лишнем
    запросе: отпечаток, считающийся не от того, что отправлено, заставит React
    перерисовывать панель каждые 12 секунд — на неизменном дне, молча, и
    увидеть это можно, только простояв на странице полминуты.

    ⛔ Канал НЕ СПРАШИВАЕТ, кто рисует экран: состояние одного и того же дня
    у одного человека всегда одно и то же. До 19.09 он отвечал `live:false` и
    пустотой, увидев флаг React, — то есть отнимал состояние ровно у того
    клиента, ради которого делался. (С 13.10 старой панели нет, и спрашивать
    стало нечего: заголовок поверхности `X-DP-Surface` снят вместе с ней.)
    ⚠️ КТО смотрит — спрашивается (22.10, права врача): врач получает панель
    своих визитов. Отпечаток клиент сравнивает со СВОИМ прошлым ответом, и у
    одного человека он так же неподвижен на неизменном дне.
    ⚠️ Версии в состоянии НЕТ намеренно: она едет заголовком `X-DP-V`. Положи
    её в данные — и отпечаток менялся бы при каждом обновлении exe, хотя день
    тот же; клиент и так перезагружается по заголовку.
    ⏳ `updated` (максимум отметок данных дня) тоже нет: отпечаток уже
    отвечает «менялось или нет», а поле, посчитанное неосторожно от
    `datetime.now()`, вернуло бы ровно ту болезнь, от которой ушли 08-20.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    build = _LIVE_SCREENS.get(screen)
    if build is None:
        return msg_json(False, status=422, field="screen")
    d = _screen(date_q)
    return live_reply(request,
                      live_envelope(screen, d,
                                    await build(d, datetime.now(eng.TZ), my_scope())))


@router.get("/api/schedule/canvas")
async def api_canvas(request: Request, date_q: str = Query("", alias="date")):
    """Канва панели дня: ряды, колонки, блоки с геометрией.

    ⛔ Это НЕ `/api/schedule/day` в другой раскладке. Ключ колонки у канвы
    свой: легаси-строка без `doctor_id`, но с именем живого врача, получает
    здесь ОТДЕЛЬНУЮ колонку с формой relink, а день сливает её в колонку
    врача. Возьми клиент панели данные дня — визит выпавшего из справочника
    врача исчез бы с экрана, а час выглядел бы свободным.
    ⚠️ `?doctor=` здесь нет намеренно: панель показывает день целиком.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    return msg_json(True, data=await _canvas_model(_screen(date_q), my_scope()))


@router.post("/api/schedule/appointments")
async def api_add(request: Request, date_q: str = Query("", alias="date"),
                  doctor: str = Query(""), f: str = Query(""),
                  screen: str = Query("")):
    """Ручная запись: {date, time, doctor, service, name, phone, nophone, birth, sms?, duration?, room?, pid?,
    earlier?}.

    `earlier` — галочка «Vrea mai devreme»: только `true` ставит просьбу; нет ключа — без неё.

    `pid` — фиша, выбранная в окне: визит ей по номеру (`_book_pick`), имя и телефон не читаются.

    `room` — нет ключа: сервер ставит первый свободный кабинет врача.

    ⚠️ `duration` — длительность, выбранная в окне РУКАМИ (10.11): нет ключа —
    длительность услуги, как было; есть — визит с признаком `duration_set`.

    ⚠️ `nophone` — намерение ИЗ ФОРМЫ, а не «телефон пустой» (прайор 08-16):
    пустой номер без галочки остаётся отказом `bad_phone`.
    ⚠️ `sms` — галочка «SMS reminder»: только `true`/`false` считается ответом
    пациента; нет ключа или не bool — «не сообщали», `sms_off` не тронут.
    ⚠️ `screen` — «я поверхность со своей моделью, состояния мне не давай»
    (`panel`, `med`, `new_appt`; разбор в `_done`). ⛔ Параметр обязан быть ОБЪЯВЛЕН, а не
    просто послан: неизвестный параметр строки запроса FastAPI молча
    игнорирует, и маршрут
    ответил бы полной моделью дня, не сказав об этом ничем.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", status=422)
    if (deny := api_own_doctor(_s(body, "doctor"))) is not None:
        return deny
    sms = body.get("sms")
    if body.get("pid") is not None:
        code = await _book_pick(body["pid"], _s(body, "date"), _s(body, "time"), _s(body, "doctor"),
                                _s(body, "service"), sms if isinstance(sms, bool) else None,
                                body.get("done") is True, _s(body, "duration"), _s(body, "room"),
                                aearly=body.get("earlier") is True)
    else:
        code = await _add_appt(_s(body, "date"), _s(body, "time"), _s(body, "doctor"),
                               _s(body, "service"), _s(body, "name"), _s(body, "phone"),
                               "1" if body.get("nophone") else "", _s(body, "birth"),
                               sms if isinstance(sms, bool) else None,
                               body.get("done") is True, _s(body, "duration"),
                               aroom=_s(body, "room"), aearly=body.get("earlier") is True)
    if code == "conflict" and eng.doctor_parallel(_s(body, "doctor")):
        # врач с колонкой Control: отказ называет, кто занимает, и ближайшее
        # свободное время основной колонки — окно предлагает «ca control» или его
        info = await _busy_info(body)
        if info:
            return msg_json(False, code, data=info, status=409,
                            text=busy_doctor_text(info["who"], info["from"], info["to"]))
    return await _done(code, _screen(date_q), doctor, f=f, screen=screen)


async def _busy_info(body: dict) -> dict | None:
    """Кто занимает врача на присланный интервал и с какого времени свободно."""
    try:
        d = date.fromisoformat(_s(body, "date"))
        hh, mm = _s(body, "time").split(":")
        dt = datetime(d.year, d.month, d.day, int(hh), int(mm), tzinfo=eng.TZ)
    except (ValueError, AttributeError):
        return None
    dk = _s(body, "doctor")
    dur_s = _s(body, "duration")
    dur = int(dur_s) if dur_s.isdigit() else eng.svc_duration(_s(body, "service"))
    rows = await db.busy_with(dk, dt, dur)
    if not rows:
        return None
    first = min(rows, key=lambda r: r["starts_at"])
    end = max(r["starts_at"] + timedelta(minutes=int(r["duration_min"] or 60)) for r in rows)
    nxt = next((t for t in await eng.free_starts(dk, d, dur) if t >= dt), None)
    return {"who": first["name"] or "",
            "from": first["starts_at"].astimezone(eng.TZ).strftime("%H:%M"),
            "to": end.astimezone(eng.TZ).strftime("%H:%M"),
            "next": nxt.strftime("%H:%M") if nxt else None}


@router.post("/api/schedule/pick/recent")
async def api_pick_recent(request: Request):
    """{here?} → недавние фиши для пустого поля «Nume pacient» окна записи: сверху фиша, поверх
    которой открыто окно (`here`), ниже последние записанные в журнал вошедшего (врачу — свои).
    Только подсказка: окно ничего не подставляет само — записывают часто другого, выбирает человек."""
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request) or {}
    here = body.get("here")
    ids: list[int] = [here] if isinstance(here, int) and not isinstance(here, bool) else []
    scope, want = my_scope(), len(ids) + PICK_RECENT
    for r in await db.recent_booked():
        if len(ids) >= want:
            break
        if r["patient_id"] not in ids and mine(r, scope):
            ids.append(r["patient_id"])
    return msg_json(True, data={"rows": [_pick_view(p) for p in await db.pick_rows(ids)]})


@router.post("/api/schedule/pick/match")
async def api_pick_match(request: Request):
    """{phone, name} → чья фиша совпала, пока ни одна не выбрана: `phone` — та единственная фиша,
    куда запись журнала сама положит визит по номеру (`db._patient_ids_by_digits`, правило
    `admin_add`), `name` — фиши с тем же именем (`db.patients_named`).
    POST: номер пациента не едет строкой адреса."""
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", status=422)
    by_phone = await db._patient_ids_by_digits(_s(body, "phone"))
    phone = await db.pick_rows(by_phone) if len(by_phone) == 1 else []
    named = await db.pick_rows(await db.patients_named(_s(body, "name")[:80]))
    return msg_json(True, data={"phone": _pick_view(phone[0]) if phone else None,
                                "name": [_pick_view(p) for p in named]})


# сколько недавних под фишей экрана: окно не прокручивает список на 1366
PICK_RECENT = 4


def _pick_view(p: dict) -> dict:
    """Строка подсказки окна записи — те же поля, что строка списка `/api/patients`."""
    bd = p["birth_date"]
    year = str(p["birth_year"] or "") or (str(bd)[:4] if bd else "")
    last = p["last_at"]
    return {"id": p["id"], "name": p["name"] or "", "phone": p["phone"] or "", "year": year,
            "file_no": p["file_no"] or "",
            "last": last.astimezone(eng.TZ).strftime("%d.%m.%Y") if last else ""}


@router.post("/api/schedule/sms-of")
async def api_sms_of(request: Request):
    """{phone} → `{sms}`: с чем стоит галочка «SMS reminder» окна записи для
    этого номера. Пациент есть — его нынешнее согласие (НЕ `sms_off`), нет —
    `true`: новый пациент напоминания получает (Олег 22.10).

    ⚠️ POST, а не `?phone=` в адресе: номер пациента не едет строкой запроса.
    Только читает. Под `PERM_SMS` — тому, кому галочку не рисуют, и ответ
    про чужое согласие не нужен.
    """
    if (deny := api_require(request, PERM_SMS)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", status=422)
    off = await db.manual_patient_sms_off(_s(body, "phone"))
    return msg_json(True, data={"sms": not off})


@router.post("/api/schedule/notes")
async def api_note(request: Request, date_q: str = Query("", alias="date"),
                   doctor: str = Query(""), f: str = Query(""),
                   screen: str = Query("")):
    """Заметка стойки: {date, time, doctor, text, until}. `until` — ГОЛЫЙ час
    (18, не «18:00»), верхняя граница открытая.

    ⚠️ Поле отказа всегда «text»: `bad` здесь означает и пустой текст, и
    границы задом наперёд, и неизвестного врача, а правит человек в этом
    диалоге ровно одно поле — текст. Врач и час приходят из ячейки.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", field="text", status=422)
    if (deny := api_own_doctor(_s(body, "doctor"))) is not None:
        return deny
    code = await _add_note(_s(body, "date"), _s(body, "time"), _s(body, "doctor"),
                           _s(body, "text"), _s(body, "until"))
    return await _done(code, _screen(date_q), doctor, field="text", f=f,
                       screen=screen)


@router.post("/api/schedule/appointments/{appt_id}/comment")
async def api_comment(request: Request, appt_id: int,
                      date_q: str = Query("", alias="date"),
                      doctor: str = Query(""), f: str = Query(""),
                      screen: str = Query("")):
    """Комментарий ресепшена: {comment}. Пустая строка стирает его.

    ⚠️ `screen` — «я поверхность со своей моделью, состояния мне не давай»
    (`panel`, `med`; разбор в `_done`).
    """
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", field="comment", status=422)
    return await _done(await _set_comment(appt_id, _s(body, "comment")),
                       _screen(date_q), doctor, f=f, screen=screen)


@router.get("/api/schedule/appointments/{appt_id}/service")
async def api_service_options(request: Request, appt_id: int):
    """На какие услуги можно сменить процедуру визита (22.10): {service_id,
    options: [{id, label}]}. Окно визита спрашивает при открытии.

    ⛔ Это НЕ состояние живой поверхности, а подсказка окна, как часы другой
    даты у окна записи: список у всех визитов одного врача одинаков, и в
    каждом блоке конверта он раздул бы каждый опрос главной. Правду при
    смене говорит POST под `_slot_lock`.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return msg_json(False, "mv_gone", status=409)
    # длительность визита и список длительностей (10.11) — той же подсказкой
    # окна: карандаш длительности стоит по тому же флагу `service_edit`
    return msg_json(True, data={"service_id": cur["service_id"] or "",
                                "options": service_options(cur),
                                "dur": int(cur["duration_min"] or 60),
                                "dur_set": bool(cur["duration_set"]),
                                **pday.dur_choice()})


@router.post("/api/schedule/appointments/{appt_id}/service")
async def api_service(request: Request, appt_id: int,
                      date_q: str = Query("", alias="date"),
                      doctor: str = Query(""), f: str = Query(""),
                      screen: str = Query("")):
    """Смена процедуры у стоящей записи (окно визита, 22.10): {service_id}.

    Ответ — как у комментария: дню журнала свежий день в его отборе, панели
    (`screen=panel`) — код без состояния, она спрашивает канал. Отказ
    называет причину (`svc_closed`, `svc_doc`, `outside`, `conflict`…), и окно
    печатает её у себя: плашку экрана под открытым окном не видно.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", field="service", status=422)
    return await _done(await _set_service(appt_id, _s(body, "service_id")),
                       _screen(date_q), doctor, field="service", f=f, screen=screen)


@router.post("/api/schedule/appointments/{appt_id}/duration")
async def api_duration(request: Request, appt_id: int,
                       date_q: str = Query("", alias="date"),
                       doctor: str = Query(""), f: str = Query(""),
                       screen: str = Query("")):
    """Длительность визита руками (окно визита, 10.11.2026): {minutes}.

    Ответ — как у смены процедуры: дню журнала свежий день, панели код без
    состояния. Отказ называет причину (`dur_closed`, `bad_dur`, `outside`,
    `conflict`…), окно печатает её у себя.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", field="duration", status=422)
    return await _done(await _set_duration(appt_id, _s(body, "minutes")),
                       _screen(date_q), doctor, field="duration", f=f, screen=screen)


@router.post("/api/schedule/appointments/{appt_id}/room")
async def api_room(request: Request, appt_id: int,
                   date_q: str = Query("", alias="date"),
                   doctor: str = Query(""), f: str = Query(""),
                   screen: str = Query("")):
    """Кабинет стоящей записи (окно визита): {room} — ключ кабинета её врача."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", field="room", status=422)
    return await _done(await _set_room(appt_id, _s(body, "room")),
                       _screen(date_q), doctor, field="room", f=f, screen=screen)


@router.get("/api/schedule/appointments/{appt_id}/next")
async def api_next(request: Request, appt_id: int):
    """Блок «Următoarea vizită» окна завершённого визита: врач, длительность и
    услуга визита, три дня-цели, фиша пациента для окна записи, ближайшая
    будущая запись пациента (`booked`) и почему быстрых кнопок нет (`blocked`).

    Подсказка окна, как список услуг: спрашивается при открытии, в конверт
    живого канала не кладётся — дни-цели считаются от «сегодня».
    """
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return msg_json(False, "mv_gone", status=409)
    # обезличенной фише следующий визит не предлагают: `pick_rows` её не отдаёт
    people = await db.pick_rows([cur["patient_id"]]) if pnext.offered(cur) else []
    if not people:
        return msg_json(False, "next_closed", status=409)
    data = await pnext.model(cur, datetime.now(eng.TZ), my_scope())
    return msg_json(True, data={**data, "person": _pick_view(people[0]),
                                "blocked": msg_view(data["blocked"]) if data["blocked"] else None})


@router.get("/api/schedule/appointments/{appt_id}/next/place")
async def api_next_place(request: Request, appt_id: int, weeks: str = Query("")):
    """Место для следующего визита по кнопке блока: `?weeks=` 1, 2 или 4 —
    первый свободный старт врача визита в день-цель или первый следующий;
    0 — «altă dată…», места не ищем. Ответ — день, час и строка над формой
    окна записи. Только читает: записывает обычный `POST …/appointments`.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return msg_json(False, "mv_gone", status=409)
    if not pnext.offered(cur):
        return msg_json(False, "next_closed", status=409)
    if (code := pnext.refusal(cur, my_scope())):
        return msg_json(False, code, status=409)
    if weeks not in {"0", *map(str, pnext.WEEKS)}:
        return msg_json(False, "bad", status=422, field="weeks")
    return msg_json(True, data=await pnext.place(cur, int(weeks), datetime.now(eng.TZ)))


@router.get("/api/schedule/appointments/{appt_id}/wa")
async def api_wa(request: Request, appt_id: int):
    """Текст напоминания для WhatsApp: {text, lang, warn}. Окно визита
    спрашивает его при открытии, чтобы по щелчку копировать готовую строку:
    запись в буфер после ожидания сети браузер может не пустить.
    Что у клиники нет адреса, окно знает раньше, из карточки визита
    (`call_fields` › `wa_warn`): слово, пришедшее отсюда, двигало бы окно.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return msg_json(False, "mv_gone", status=409)
    p = await db.get_patient(cur["patient_id"]) if cur["patient_id"] else None
    msg = wa_message(cur, p["lang"] if p else "")
    if msg is None:
        return msg_json(False, "wa_closed", status=409)
    return msg_json(True, data={"text": msg["text"], "lang": msg["lang"]})


@router.get("/api/chair")
async def api_chair(request: Request, doctor: str = Query(""),
                    date_q: str = Query("", alias="date")):
    """Экран «у кресла» (контракт `docs/dentpilot-2/chair-mode.md`): кто у
    врача в кресле, кто не завершён, кто в очереди, и матрица кнопок исхода.

    Чей экран — `chair.resolve_doctor`: `?doctor=`, иначе врач учётки;
    никого — `doctor: null` и список врачей для выбора. `?date=` — для
    проверок и «посмотреть вчера»; экран живёт сегодняшним днём.
    ⚠️ Строки берутся тем же `of_doctor`, что у сетки врача, а слово статуса
    и форма строки — той же `panel.agenda`, что у панели: второй сборки нет.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    d = _screen(date_q)
    scope = my_scope()
    # права врача (22.10): врачу — своё кресло и только оно в списке, чужой
    # `?doctor=` молча заменяется своим; учётке без врача — ничьё и подсказка
    dk = _chair_doctor(doctor)
    shown = (eng.ACTIVE_DOCTORS.items() if scope is None
             else [(scope, eng.DOCTORS[scope])] if scope else [])
    data = {"date": d.isoformat(),
            "doctors": [{"dk": k, "name": n} for k, n in shown],
            "doctor": None, "chair": None, "chairs": [], "stale": [], "queue": [],
            "rooms": [],
            "actions": all_status_actions(), "notice": _notice(scope)}
    if not dk:
        return msg_json(True, data=data)
    start = datetime(d.year, d.month, d.day, tzinfo=eng.TZ)
    rows = [r for r in await db.day_appointments(start, start + timedelta(days=1))
            if of_doctor(r, dk)]
    agenda = ppanel.agenda(d, rows, _collect_cards(rows), _svc_colors, _AG_CLS,
                           datetime.now(eng.TZ))
    data.update(pchair.model(rows, agenda["items"]),
                doctor={"dk": dk, "name": eng.DOCTORS[dk]}, today=agenda["today"],
                rooms=eng.lane_list(dk))
    return msg_json(True, data=data)


@router.post("/api/schedule/appointments/{appt_id}/status")
async def api_status(request: Request, appt_id: int,
                     date_q: str = Query("", alias="date"),
                     doctor: str = Query(""), f: str = Query(""),
                     screen: str = Query("")):
    """Исход визита: {to}. Удача отвечает ПУСТЫМ кодом — баннера у неё нет;
    отказ называет, ЧТО занято (conflict / dup).

    ⚠️ Слово не из конвейера — 422: вкладка, приславшая небывалый статус,
    обязана услышать отказ, иначе покажет пациента «в кресле», когда он туда
    не переходил.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", status=422)
    return await _done(await _set_status(appt_id, _s(body, "to")),
                       _screen(date_q), doctor, field="", f=f, screen=screen)


@router.post("/api/schedule/appointments/{appt_id}/move")
async def api_move(request: Request, appt_id: int,
                   date_q: str = Query("", alias="date"),
                   doctor: str = Query(""), f: str = Query(""),
                   screen: str = Query("")):
    """Перенос: {date, time, doctor, room?} — один маршрут у перетаскивания и окна «Mută».

    ⚠️ Проверки серверные и в полном составе: браузер не кладёт блок в
    закрытую ячейку, но верить ему нельзя — часы клиники и график врача
    меняются на другом экране, а вкладка живёт долго.
    """
    if (deny := api_guard(request)) is not None:
        return deny
    # свой ли визит — и к своему ли врачу: обе двери правила (22.10)
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", status=422)
    if (deny := api_own_doctor(_s(body, "doctor"))) is not None:
        return deny
    code = await _move_appt(appt_id, _s(body, "date"), _s(body, "time"),
                            _s(body, "doctor"), _s(body, "room"), warn_past=True)
    return await _done(code, _screen(date_q), doctor, f=f, screen=screen)


# ---- «Vrea mai devreme» и места, которые освободились ----

@router.post("/api/schedule/appointments/{appt_id}/earlier")
async def api_earlier(request: Request, appt_id: int,
                      date_q: str = Query("", alias="date"),
                      doctor: str = Query(""), f: str = Query(""),
                      screen: str = Query("")):
    """Галочка «Vrea mai devreme» окна визита: {on: true | false}. Панели — без состояния
    (экран спрашивает канал), дню журнала — свежий день, как после отметки звонка."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None or not isinstance(body.get("on"), bool):
        return msg_json(False, "bad", status=422)
    return await _done(await _set_earlier(appt_id, body["on"]), _screen(date_q), doctor,
                       field="", f=f, screen=screen)


async def _own_place(offer_id: int):
    """Место из журнала вошедшего: врачу — только своего врача. None — можно или места нет
    (тогда «нет такого» скажет правило)."""
    o = await db.offer_get(offer_id)
    if o is not None and not pwait.own_offer(o, my_scope()):
        return msg_json(False, "other_doctor", status=403)
    return None


async def _place_cmd(request: Request, offer_id: int):
    """Общая охрана команд места после входа: своё место, тело {appt} и своя запись."""
    if (deny := await _own_place(offer_id)) is not None:
        return deny, None
    body = await api_body(request)
    appt = (body or {}).get("appt")
    if not isinstance(appt, int) or isinstance(appt, bool):
        return msg_json(False, "bad", status=422), None
    if (deny := await api_own_appt(appt)) is not None:
        return deny, None
    return None, appt


@router.post("/api/schedule/places/{offer_id}/probe")
async def api_place_probe(request: Request, offer_id: int):
    """Первое нажатие «Mută»: можно ли перенести запись {appt} на место сейчас. Ничего не
    пишет; удача — `wl_ok`, и строка просит второе нажатие «Confirmă: …»."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, appt = await _place_cmd(request, offer_id)
    if deny is not None:
        return deny
    code = await pwait.probe(offer_id, appt)
    return msg_json(True, "wl_ok") if not code else msg_json(False, code, status=409)


@router.post("/api/schedule/places/{offer_id}/move")
async def api_place_move(request: Request, offer_id: int):
    """Второе нажатие «Mută»: перенос записи {appt} на место — общим швом `_move_appt`.
    Состояния не возвращает: экран спрашивает живой канал."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, appt = await _place_cmd(request, offer_id)
    if deny is not None:
        return deny
    code = await pwait.move(offer_id, appt)
    return msg_json(True, code) if code == "ok_wl_move" else msg_json(False, code, status=409)


@router.post("/api/schedule/places/{offer_id}/drop")
async def api_place_drop(request: Request, offer_id: int):
    """Крестик «Nu mai arăta acest loc»: место уходит с главной, на экране — «închis de recepție»."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await _own_place(offer_id)) is not None:
        return deny
    code = await pwait.drop(offer_id)
    return msg_json(True, code) if code == "ok_wl_drop" else msg_json(False, code, status=409)


@router.post("/api/schedule/places/{offer_id}/send")
async def api_place_send(request: Request, offer_id: int):
    """«Trimite acum» стойки: первая волна SMS о месте — без паузы. Право мест (`PERM_PLACES`):
    SMS тратят пакет клиники. Состояния не возвращает: экран спрашивает живой канал."""
    if (deny := api_require(request, PERM_PLACES)) is not None:
        return deny
    if (deny := await _own_place(offer_id)) is not None:
        return deny
    code = await poffer.send_now(offer_id)
    return msg_json(True, code) if code == "ok_wl_send" else msg_json(False, code, status=409)


@router.get("/api/schedule/places")
async def api_places(request: Request, days: str = Query("30"), doctor: str = Query(""),
                     kind: str = Query("all")):
    """Экран «Locuri eliberate» (все тарифы): места за 7/30/90 дней с исходами и переносы.
    Директор и регистратура — всё, врач — только свои места (`scope` журнала). Чужой врач в
    отборе у врача — 403, как у дня журнала."""
    if (deny := api_guard(request)) is not None:
        return deny
    scope = my_scope()
    if doctor and scope is not None and doctor != scope:
        return msg_json(False, "other_doctor", status=403)
    if kind not in pwait.LIST_KINDS:
        return msg_json(False, "bad", field="kind", status=422)
    return msg_json(True, data=await pwait.places_list(datetime.now(eng.TZ), pwait.parse_days(days),
                                                        doctor, kind, scope))
