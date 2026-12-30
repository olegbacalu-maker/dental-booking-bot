"""JSON API журнала: неделя, день и его действия, живой канал панели, кресло; правил здесь нет — их зовут из `routes.py`."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Query, Request

from ... import db
from ... import engine as eng
from ...core.api import (api_body, api_guard, api_own_appt, api_own_doctor, api_require,
                         live_envelope, live_reply)
from ...core.auth import PERM_CERERI, PERM_PLACES, PERM_SMS, remote_notice, request_user
from ...core.layout import msg_json, msg_view
from ...core import cereri
from ...core import lab as clab
from ...core import license as lic
from ...core import plink_loop
from ...core.messages import appt_future_text, busy_doctor_text, hold_busy_text, lab_move_text
from ...core.visits import (_collect_cards, _parse_date, all_status_actions, hold_interval, mine, my_scope,
                            of_doctor, service_options, wa_late, wa_message)
from . import cerere as pcerere
from . import chair as pchair
from . import day as pday
from . import inbox as pinbox
from . import next_visit as pnext
from . import offer as poffer
from . import panel as ppanel
from . import talon as ptalon
from . import waitlist as pwait
from .routes import (MOVE_OK, _AG_CLS, _book_appt, _book_pick, _add_note, _canvas_model, _chair_doctor,
                     _day_model, _move_appt, _notice, _panel_live, _patient_marks, _set_comment, _set_earlier,
                     _set_duration, _set_room, _set_service, _set_status,
                     _svc_colors, _tray_ids, _tray_state, _week_model)

router = APIRouter()

# коды удачи и спора — как у фиши пациента, чтобы клиент разбирал ответы одинаково;
# пустой код — удача: так отвечает смена статуса, у которой баннера нет
_OK = {"", "ok", "ok_note", "part_note", "ok_comment", "ok_past",
       "ok_past_done", "ok_other", "ok_svc", "ok_dur", "ok_room", "room_busy",
       "hold_freed", "hold_back", cereri.BOOKED, *MOVE_OK}
_CONFLICT = {"conflict", "dup", "bad_off", "mv_gone", "mv_closed", "past", "bad_step", "comment_stale", "pat_erased",
             "appt_stale", "appt_moved", "appt_cancelled", "appt_came", "appt_closed", "appt_future",
             "svc_closed", "svc_doc", "dur_closed", "room_closed", "pick_gone",
             "hold_taken", "hold_gone", "hold_lost",
             cereri.STALE_BOOK, cereri.GONE, cereri.VISIT,
             "wl_not", "wl_closed", "wl_past", "wl_taken", "wl_fit", "wl_dup", "wl_gone"}
# какое поле формы подсветить при 422; отказ без поля оставляет его пустым
_FIELD = {"bad": "time", "bad_time": "time", "outside": "time",
          "outside_doc": "time", "bad_name": "name", "bad_phone": "phone",
          "bad_bd": "birth", "bad_dur": "duration", "bad_room": "room",
          "svc_not_agenda": "service"}


# поверхности со своей моделью — состояния им не отдаётся; перечислением: незнакомый
# `screen` получает день, как лишний параметр адреса (разбор — schedule-card.md)
_NO_STATE = {"panel", "med", "new_appt"}


def _s(body: dict | None, key: str) -> str:
    v = (body or {}).get(key)
    return "" if v is None else str(v)


def _was(body: dict) -> dict | None:
    """`was: {date, time, doctor?, status?}` — каким визит стоял на экране; нет или не разобрать — сверять не с чем."""
    raw = body.get("was")
    if not isinstance(raw, dict):
        return None
    out = {k: v for k, v in (("doctor_id", _s(raw, "doctor")), ("status", _s(raw, "status"))) if v}
    try:
        out["starts_at"] = datetime.combine(date.fromisoformat(_s(raw, "date")),
                                            time.fromisoformat(_s(raw, "time")).replace(tzinfo=eng.TZ))
    except ValueError:
        pass
    return out


def _screen(date_q: str) -> date:
    """День, на который смотрят. Кривая дата молча открывает сегодняшний: адрес
    журнала набирают руками, и отказ вместо дня здесь бесполезен."""
    return _parse_date(date_q) if date_q else datetime.now(eng.TZ).date()


async def _done(code: str, d: date, doctor: str, field: str | None = None,
                f: str = "", screen: str = "", text: str = ""):
    """Ответ действия: отказ — кодом без данных, удача — свежим днём экрана в его отборе (`f`); `text` — слово вместо общего."""
    if code not in _OK:
        return msg_json(False, code, text=text,
                        field=_FIELD.get(code, "") if field is None else field,
                        status=409 if code in _CONFLICT else 422)
    if screen in _NO_STATE:
        return msg_json(True, code, text=text)
    data = await _day_model(d, doctor, f, my_scope())
    if data is None:
        return msg_json(False, status=404)
    return msg_json(True, code, data=data, text=text)


@router.post("/api/schedule/desk/call/{aid}")
async def api_desk_call(request: Request, aid: int,
                        date_q: str = Query("", alias="date"),
                        doctor: str = Query(""), f: str = Query(""),
                        screen: str = Query("")):
    """Отметка звонка-подтверждения {result: ok | noanswer | ""}: «De confirmat», карточка визита и меню."""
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


@router.post("/api/schedule/appointments/{aid}/late/seen")
async def api_late_seen(request: Request, aid: int,
                        date_q: str = Query("", alias="date"),
                        doctor: str = Query(""), f: str = Query(""),
                        screen: str = Query("")):
    """Крестик «Am văzut» на опоздании {minutes — что было на экране}; уже закрыто или названо другое — не ошибка."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(aid)) is not None:
        return deny
    body = await api_body(request)
    minutes = body.get("minutes") if isinstance(body, dict) else None
    if type(minutes) is not int or minutes <= 0:
        return msg_json(False, "bad", field="minutes", status=422)
    await db.visit_late_shut(aid, minutes)
    return await _done("", _screen(date_q), doctor, field="", f=f, screen=screen)


@router.get("/api/schedule/week")
async def api_week(request: Request, date_q: str = Query("", alias="date")):
    """Неделя, в которую попал день: колонки, чипы, итог, соседние недели; кривая дата — текущая неделя."""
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
                  doctor: str = Query(""), f: str = Query(""), screen: str = Query("")):
    """День «Programări»: все врачи или один (`?doctor=dk`); окну записи вне журнала (`new_appt`) без даты — `open_day`."""
    if (deny := api_guard(request)) is not None:
        return deny
    scope = my_scope()
    if doctor and scope is not None and doctor != scope:
        # права врача: день чужого врача — отказ, а не пустой день
        return msg_json(False, "other_doctor", status=403)
    d = _screen(date_q)
    if screen == "new_appt" and not date_q:
        # врач — тот, с которым откроется форма: названный, свой или первый активный
        d = eng.open_day(doctor or scope or next(iter(eng.ACTIVE_DOCTORS), ""))
    data = await _day_model(d, doctor, f, scope)
    if data is None:
        return msg_json(False, status=404)
    # «Excel» дня — только с ПК программы (`auth.LOCAL_ONLY`); в ответе, а не в
    # построителе: модель дня одна на всех, а это — про того, кто смотрит
    return msg_json(True, data={**data, "remote": remote_notice(request)})


# экраны живого канала: имя → построитель состояния; словарь отвечает «какой экран»,
# а не «какой клиент»
_LIVE_SCREENS = {"panel": _panel_live}


@router.get("/api/schedule/live")
async def api_live(request: Request, screen: str = Query("panel"),
                   date_q: str = Query("", alias="date")):
    """Живое состояние экрана данными: 204 «прежнее» или 200 со снимком (разбор — schedule-card.md)."""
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
    """Канва панели дня: свой ключ колонки, не день в другой раскладке; `?doctor=` нет — день целиком."""
    if (deny := api_guard(request)) is not None:
        return deny
    return msg_json(True, data=await _canvas_model(_screen(date_q), my_scope()))


@router.get("/api/schedule/tray")
async def api_tray(request: Request, ids: str = Query("")):
    """Лоток «De mutat»: нынешнее состояние визитов `ids=1,2,3`; только чтение — работает и без права записи."""
    if (deny := api_guard(request)) is not None:
        return deny
    # те же ворота, что закрыли бы перенос: слово — заранее, чтобы в лоток не клали то, что не поставить
    code = lic.refuses("/api/schedule/appointments/0/move", "POST")
    return msg_json(True, data={**await _tray_state(_tray_ids(ids), my_scope()), "locked": msg_view(code)["text"] if code else ""})


@router.post("/api/schedule/appointments")
async def api_add(request: Request, date_q: str = Query("", alias="date"),
                  doctor: str = Query(""), f: str = Query(""),
                  screen: str = Query("")):
    """Ручная запись {date, time, doctor, service, name, phone, nophone, birth, done?, sms?, duration?, room?, pid?, earlier?, hold?, was?, cerere?, por?}."""
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", status=422)
    if (deny := api_own_doctor(_s(body, "doctor"))) is not None:
        return deny
    hold = body.get("hold")
    if hold is not None:
        if not isinstance(hold, int) or isinstance(hold, bool) or not 0 < hold < 2**63:
            return msg_json(False, "bad", status=422)
        if (deny := await api_own_appt(hold)) is not None:
            return deny
    async with pinbox.answering(body) as ask:
        if ask.deny is not None:
            return ask.deny
        nota = await ask.nota()
        if "cerere" in body:
            if (deny := api_require(request, PERM_CERERI)) is not None:
                return deny
            code, stands = await _record_cerere(body, hold, nota)
            if stands:
                return msg_json(False, code, data={"visit": stands}, status=409, text=stands["text"])
        else:
            code, _ = await _record(body, hold, nota)
        if code in _OK:
            await ask.done()
    held = await _hold_in_way(body, hold) if code == "conflict" else ""
    if held and not eng.doctor_parallel(_s(body, "doctor")):
        return msg_json(False, code, field=_FIELD.get(code, ""), status=409, text=held)
    if code == "conflict" and eng.doctor_parallel(_s(body, "doctor")):
        # врач с колонкой Control: отказ называет, кто занимает, и ближайшее
        # свободное время основной колонки — окно предлагает «ca control» или его
        info = await _busy_info(body, hold)
        if info:
            return msg_json(False, code, data=info, status=409,
                            text=held or busy_doctor_text(info["who"], info["from"], info["to"]))
    return await _done(code, _screen(date_q), doctor, f=f, screen=screen)


@router.get("/api/schedule/cerere/{cid}")
async def api_cerere(request: Request, cid: str):
    """Окно записи из заявки: она сама, `preset`, фиши с её номером и уже стоящий `visit`; закрытой или стёртой — отказ до окна."""
    if (deny := api_require(request, PERM_CERERI)) is not None:
        return deny
    r = await cereri.una(cid)
    if r is None or not r["open"]:
        return msg_json(False, cereri.STALE_BOOK if r else cereri.GONE, status=409)
    people = await db.pick_rows([p["id"] for p in r["in_fisa"]])
    return msg_json(True, data={"cerere": r, "preset": await pcerere.preset(r), "people": [_pick_view(p) for p in people],
                                "visit": await cereri.visit(cid)})


@router.get("/api/schedule/inbox/{id}")
async def api_inbox(request: Request, id: str):
    """Окно «Alege altă oră» невошедшей записи: ближайший свободный час взамен занятого, фиша и заявка."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await pinbox.refusal(id)) is not None:
        return deny
    w = await pinbox.window(id)
    if w is None:
        return msg_json(False, "pick_gone", status=409)
    return msg_json(True, data={**w, "people": [_pick_view(p) for p in w["people"]]})


@router.post("/api/schedule/inbox/{id}/close")
async def api_inbox_close(request: Request, id: str):
    """«Renunță», «Rămâne» и «Am înțeles»: журнал не меняется, вопрос закрыт у всех; состояния не возвращает."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await pinbox.refusal(id)) is not None:
        return deny
    if not await pinbox.give_up(id):
        return await pinbox.refusal(id) or msg_json(True)
    return msg_json(True)


async def _record(body: dict, hold: int | None, nota: str = "") -> tuple[str, int | None]:
    """Визит из тела окна записи: (код, id записи или None); `nota` — заметка поручения, взамен которого пишут."""
    code, aid = await _record_visit(body, hold)
    if nota and aid is not None:
        await _set_comment(aid, nota, "")
    return code, aid


async def _record_visit(body: dict, hold: int | None) -> tuple[str, int | None]:
    # `was` — какой стояла бронь `hold`
    sms, was = body.get("sms"), _was(body)
    if body.get("pid") is not None:
        return await _book_pick(body["pid"], _s(body, "date"), _s(body, "time"), _s(body, "doctor"),
                                _s(body, "service"), sms if isinstance(sms, bool) else None,
                                body.get("done") is True, _s(body, "duration"), _s(body, "room"),
                                aearly=body.get("earlier") is True, hold=hold, was=was)
    return await _book_appt(_s(body, "date"), _s(body, "time"), _s(body, "doctor"),
                            _s(body, "service"), _s(body, "name"), _s(body, "phone"),
                            "1" if body.get("nophone") else "", _s(body, "birth"),
                            sms if isinstance(sms, bool) else None,
                            body.get("done") is True, _s(body, "duration"),
                            aroom=_s(body, "room"), aearly=body.get("earlier") is True, hold=hold, was=was)


async def _record_cerere(body: dict, hold: int | None, nota: str = "") -> tuple[str, dict | None]:
    """Визит из заявки `cerere: {id, rev, visit?}`: (код, None) или (отказ, уже стоящий визит) — `visit` называет его согласием."""
    c = body["cerere"]
    if not isinstance(c, dict) or not isinstance(c.get("id"), str) or type(c.get("rev")) is not int:
        return "bad", None
    async with cereri.booking(c["id"], c["rev"]) as b:
        if b.code:
            return b.code, None
        stands = await cereri.visit(c["id"])
        if stands and c.get("visit") != stands["id"]:
            return cereri.VISIT, stands
        code, appt_id = await _record(body, hold, nota)
        if appt_id is None:
            return code, None
        done = await b.booked(await db.appt_patient_id(appt_id), appt_id, (request_user() or {}).get("name", ""))
    # предупреждение журнала важнее слова о заявке: час в прошлом или чужая фиша поправимы только сейчас
    return done if code == "ok" else code, None


def _asked(body: dict) -> tuple[datetime, int] | None:
    try:
        d = date.fromisoformat(_s(body, "date"))
        hh, mm = _s(body, "time").split(":")
        dt = datetime(d.year, d.month, d.day, int(hh), int(mm), tzinfo=eng.TZ)
    except (ValueError, AttributeError):
        return None
    dur_s = _s(body, "duration")
    return dt, int(dur_s) if dur_s.isdigit() else eng.svc_duration(_s(body, "service"))


async def _hold_in_way(body: dict, hold: int | None) -> str:
    """Слова отказа, если час держит бронь (не та, что заполняют); «» — держит не бронь."""
    asked = _asked(body)
    r = await db.hold_in_way(_s(body, "doctor"), *asked, exclude_id=hold) if asked else None
    return hold_busy_text(hold_interval(r["starts_at"], r["duration_min"])) if r else ""


async def _busy_info(body: dict, hold: int | None = None) -> dict | None:
    """Кто занимает врача на присланный интервал и с какого времени свободно."""
    asked = _asked(body)
    if asked is None:
        return None
    dt, dur = asked
    dk, d = _s(body, "doctor"), dt.date()
    rows = [r for r in await db.busy_with(dk, dt, dur) if r["id"] != hold]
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
    """{phone} → `{sms}` галочки «SMS reminder»: согласие пациента, новому — `true`; номер — телом, не адресом."""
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
    """Заметка стойки {date, time, doctor, text, until}: `until` — голый час (18), граница открытая."""
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", field="text", status=422)
    if (deny := api_own_doctor(_s(body, "doctor"))) is not None:
        return deny
    code = await _add_note(_s(body, "date"), _s(body, "time"), _s(body, "doctor"),
                           _s(body, "text"), _s(body, "until"))
    # поле отказа всегда text: врач и час приходят из ячейки, человек правит только текст
    return await _done(code, _screen(date_q), doctor, field="text", f=f,
                       screen=screen)


@router.post("/api/schedule/appointments/{appt_id}/comment")
async def api_comment(request: Request, appt_id: int,
                      date_q: str = Query("", alias="date"),
                      doctor: str = Query(""), f: str = Query(""),
                      screen: str = Query("")):
    """Комментарий ресепшена: {comment, was?}; пустая строка стирает его, `was` — текст, с которого правили."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", field="comment", status=422)
    was = body.get("was")
    return await _done(await _set_comment(appt_id, _s(body, "comment"), was if isinstance(was, str) else None),
                       _screen(date_q), doctor, f=f, screen=screen)


@router.get("/api/schedule/appointments/{appt_id}/service")
async def api_service_options(request: Request, appt_id: int):
    """Подсказка окна визита при открытии: на какие услуги сменить процедуру и длительности; правду говорит POST."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return msg_json(False, "mv_gone", status=409)
    # длительность визита и список длительностей — той же подсказкой окна:
    # карандаш длительности стоит по тому же флагу `service_edit`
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
    """Смена процедуры у стоящей записи {service_id}; отказ окно печатает у себя — плашку под окном не видно."""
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
    """Длительность визита руками (окно визита): {minutes}; ответ — как у смены процедуры."""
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
async def api_wa(request: Request, appt_id: int, late: str = Query("")):
    """Текст напоминания без ссылки: {text, lang, page}; `page` — просить ли ссылку, когда нажмут. `late` — текст опоздания."""
    if (deny := api_guard(request)) is not None:
        return deny
    lag = int(late) if late.isascii() and late.isdigit() else -1
    # задержка — та же мера, что длительность визита: шаг и потолок у них одни
    if late and not eng.dur_ok(lag):
        return msg_json(False, "bad", field="late", status=422)
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return msg_json(False, "mv_gone", status=409)
    p = await db.get_patient(cur["patient_id"]) if cur["patient_id"] else None
    lang = p["lang"] if p else ""
    msg = wa_late(cur, lang, lag) if late else wa_message(cur, lang)
    if msg is None:
        return msg_json(False, "wa_closed", status=409)
    return msg_json(True, data={"text": msg["text"], "lang": msg["lang"], "page": plink_loop.page_on()})


@router.post("/api/schedule/appointments/{appt_id}/link")
async def api_visit_link(request: Request, appt_id: int, ticket: str = ""):
    """Нажали «Copiază pentru WhatsApp» или «Tipărește talonul» — родить код: {link, why, text, lang}, без ссылки `text` прежний."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    closed = ptalon.CLOSED if ticket else ""
    cur = await db.appointment_brief(appt_id)
    if cur is None:
        return msg_json(False, "mv_gone", status=409)
    if wa_message(cur, "") is None:
        return msg_json(False, "wa_closed", text=closed, status=409)
    url, why = await plink_loop.visit_url(appt_id)
    # пока ждали сеть, визит могли перенести или отменить
    cur = await db.appointment_brief(appt_id) or cur
    p = await db.get_patient(cur["patient_id"]) if cur["patient_id"] else None
    msg = wa_message(cur, p["lang"] if p else "", url)
    if msg is None:
        return msg_json(False, "wa_closed", text=closed, status=409)
    return msg_json(True, data={"link": bool(url), "why": why, "text": msg["text"], "lang": msg["lang"]})


@router.get("/api/chair")
async def api_chair(request: Request, doctor: str = Query(""),
                    date_q: str = Query("", alias="date")):
    """Экран «у кресла» (`docs/dentpilot-2/chair-mode.md`): кресло, незавершённые, очередь — сборкой повестки панели."""
    if (deny := api_guard(request)) is not None:
        return deny
    d = _screen(date_q)
    scope = my_scope()
    # права врача: врачу — своё кресло и только оно в списке, чужой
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


@router.get("/api/schedule/patient/{pid}/marks")
async def api_patient_marks(request: Request, pid: int, date_q: str = Query("", alias="date"),
                            doctor: str = Query("")):
    """Окну «Programare nouă» при выбранной фише: неявки, поздние отмены и лаборатория на день записи к врачу."""
    if (deny := api_guard(request)) is not None:
        return deny
    return msg_json(True, data=await _patient_marks(pid, _screen(date_q), doctor))


@router.post("/api/schedule/appointments/{appt_id}/status")
async def api_status(request: Request, appt_id: int,
                     date_q: str = Query("", alias="date"),
                     doctor: str = Query(""), f: str = Query(""),
                     screen: str = Query("")):
    """Исход визита {to, by?, hold?, was?, por?}: удача — пустым кодом; слово не из конвейера — 422, вкладка обязана услышать отказ."""
    if (deny := api_guard(request)) is not None:
        return deny
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", status=422)
    async with pinbox.answering(body) as ask:
        if ask.deny is not None:
            return ask.deny
        code = await _set_status(appt_id, _s(body, "to"), _s(body, "by"), body.get("hold") is True, was=_was(body))
        if code in _OK:
            await ask.done()
    text = ""
    if code == "appt_future" and (a := await db.appointment_brief(appt_id)):
        text = appt_future_text(f"{a['starts_at'].astimezone(eng.TZ):%d.%m.%Y}")
    return await _done(code, _screen(date_q), doctor, field="", f=f, screen=screen, text=text)


@router.post("/api/schedule/appointments/{appt_id}/move")
async def api_move(request: Request, appt_id: int,
                   date_q: str = Query("", alias="date"),
                   doctor: str = Query(""), f: str = Query(""),
                   screen: str = Query("")):
    """Перенос {date, time, doctor, room?, was?, por?} — один маршрут у перетаскивания и «Mută»; проверки все на сервере."""
    if (deny := api_guard(request)) is not None:
        return deny
    # свой ли визит — и к своему ли врачу: обе двери правила
    if (deny := await api_own_appt(appt_id)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad", status=422)
    if (deny := api_own_doctor(_s(body, "doctor"))) is not None:
        return deny
    async with pinbox.answering(body) as ask:
        if ask.deny is not None:
            return ask.deny
        code = await _move_appt(appt_id, _s(body, "date"), _s(body, "time"),
                                _s(body, "doctor"), _s(body, "room"), warn_past=True, was=_was(body))
        if code in _OK:
            await ask.done()
    text = ""
    if code == "ok_move_lab" and (a := await db.appointment_brief(appt_id)):
        # тот же ответ `move_vine`, что выбрал код, — уже по визиту на новом месте
        mark = await clab.move_vine(appt_id, a["patient_id"], a["starts_at"].astimezone(eng.TZ).date())
        text = lab_move_text(mark["due"], mark["nr"]) if mark else ""
    return await _done(code, _screen(date_q), doctor, f=f, screen=screen, text=text)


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
