"""Визит на экране, данными для API: кнопки исхода, «Lista zilei», карточки дня, цвет и фото врача."""
from __future__ import annotations

import json
import pathlib
import urllib.parse
from datetime import date, datetime, timedelta

from .. import db
from .. import engine as eng
from . import wa_text
from .auth import request_user, schedule_scope
from .labels import CANCEL_BY_ASK, CANCEL_BY_LABEL, FILL_OF_VIEW, STATUS_LABEL
from .layout import _age, msg_text, status_view
from .messages import earlier_moved_text
from .storage import _data_dir


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return datetime.now(eng.TZ).date()


def of_doctor(r: dict, dk: str) -> bool:
    """Строка дня — врача `dk`: по `doctor_id`, у легаси-строки — по снимку имени; одно правило на все экраны."""
    return (r.get("doctor_id") == dk
            or (not r.get("doctor_id") and r["doctor"] == eng.DOCTORS.get(dk)))


def my_scope() -> str | None:
    """Чей журнал видит вошедший: None — всех, ключ — только этого врача, "" — ничей (врач без привязки)."""
    return schedule_scope(request_user(), eng.DOCTORS)


def mine(r: dict, scope: str | None) -> bool:
    """Строка дня — из журнала вошедшего; пустой `scope` — «никого», а не «всех»."""
    return scope is None or (scope != "" and of_doctor(r, scope))


# кнопки — по состоянию записи, у закрытой одна: возврат в «programată». Статусы поимённо:
# «всё, что не живое, — переоткрыть» молча раздало бы свои кнопки новому статусу
_REOPEN = ("confirmed", "b-reopen", "Redeschide")
# «În cabinet» необязателен: «Finalizat» и из waiting, и из confirmed — иначе статусы прокликивали бы
# ради галочки. Пришедшему «Nu a venit» не предлагается: кнопка предлагала бы записать неправду
_ACT_BUTTONS = {
    "confirmed": (("waiting", "b-waiting", "A venit"),
                  ("arrived", "b-arrived", "În cabinet"),
                  ("done", "b-done", "Finalizat"),
                  ("noshow", "b-noshow", "Nu a venit"),
                  ("cancelled", "b-cancel", "Anulează")),
    "waiting": (("arrived", "b-arrived", "În cabinet"),
                ("done", "b-done", "Finalizat"),
                ("cancelled", "b-cancel", "Anulează")),
    "arrived": (("done", "b-done", "Finalizat"),
                ("cancelled", "b-cancel", "Anulează")),
    "done": (_REOPEN,), "noshow": (_REOPEN,), "cancelled": (_REOPEN,),
}
# заметка — не визит: прихода и исхода у неё нет, есть «убрать» и «вернуть»
# (блокировка слота снимается и ставится обратно тем же статусом)
_NOTE_BUTTONS = {
    "confirmed": (("cancelled", "b-cancel", "Șterge"),),
    "cancelled": (("confirmed", "b-reopen", "Restabilește"),),
}
# бронь часа — те же два ребра, что у заметки, своими словами
_HOLD_BUTTONS = {
    "confirmed": ("cancelled", "b-cancel", "Eliberează ora"),
    "cancelled": ("confirmed", "b-reopen", "Restabilește"),
}
_ASK_HOLD = {
    "cancelled": ("Eliberați ora {interval}? Rezervarea dispare din grila zilei, "
                  "iar pe telefon apare „Eliberat la clinică”."),
    "confirmed": "Restabiliți rezervarea?",
}
HOLD_NAME = "Rezervat, fără pacient"
HOLD_TEXT = "Rezervat de pe telefon, fără pacient"
HOLD_WORD = "Rezervat"
_HOLD_STATUS = {"confirmed": HOLD_WORD.lower(), "cancelled": "eliberată"}
# возврат спрашивают подтверждением: это отмена уже записанного факта, а не
# следующий шаг приёма (так же ведёт себя «Redeschide» в плане лечения)
_ASK_APPT = "Redeschideți programarea (înapoi la «programată»)?"
_ASK_NOTE = "Restabiliți notița?"
# отмену спрашивают: пункт стоит в меню вплотную к соседним, а вернуть визит можно только из
# «Lista zilei» — вопрос это и говорит. «Șterge» у заметки стойки не спрашивает
_ASK_CANCEL = ("Anulați programarea? Ea dispare din grila zilei; "
               "o puteți redeschide din «Lista zilei».")


def status_actions(status: str, is_note: bool = False) -> list[dict]:
    """Кнопки исхода для этого состояния — ОДНА матрица на всех.

    «Lista zilei», карточка визита, меню правой кнопки, повестка и экран у
    кресла спрашивают ЭТУ матрицу (через `all_status_actions` в ответе API).
    Это одно правило во многих видах, и расхождение молчит: закрытая запись
    теряла бы кнопку возврата в одном месте и сохраняла в другом, а увидеть
    это можно, только открыв оба.
    """
    src = (_NOTE_BUTTONS if is_note else _ACT_BUTTONS).get(status, ())
    ask = _ASK_NOTE if is_note else _ASK_APPT
    out = [{"to": to, "cls": cls, "label": label,
            "confirm": (ask if cls == "b-reopen"
                        else _ASK_CANCEL if cls == "b-cancel" and not is_note else "")}
           for to, cls, label in src]
    # отмену визита вопрос задаёт выбором «кто отменил»: отмена клиникой пациенту счёт не портит
    for a in out:
        if a["to"] == "cancelled" and not is_note:
            a["by"] = [{"key": k, "label": CANCEL_BY_ASK[k]} for k in db.CANCEL_BY]
    return out


def all_status_actions(is_note: bool = False) -> dict:
    """Вся матрица — {состояние: кнопки}; состояния перечисляет сама матрица, иначе новое осталось бы без кнопок."""
    return {st: status_actions(st, is_note)
            for st in (_NOTE_BUTTONS if is_note else _ACT_BUTTONS)}


def is_hold(r) -> bool:
    """Бронь часа с телефона, пациента ещё нет; вписан — это уже обычный визит."""
    return r["source"] == "note" and bool(r.get("rez_id"))


def hold_interval(starts_at: datetime, minutes) -> str:
    st = starts_at.astimezone(eng.TZ)
    return f"{st:%H:%M}–{st + timedelta(minutes=int(minutes or 60)):%H:%M}"


def hold_place(doctor: str, starts_at: datetime, minutes) -> str:
    """Врач, день и часы брони строкой летописи."""
    return f"{doctor} · {starts_at.astimezone(eng.TZ):%d.%m.%Y} {hold_interval(starts_at, minutes)}"


def hold_fields(r) -> dict:
    """Ключ `hold` строки журнала: номер, кто забронировал, часы и кнопки со своими вопросами; не бронь — пусто."""
    if not is_hold(r):
        return {}
    interval = hold_interval(r["starts_at"], r["duration_min"])
    step = _HOLD_BUTTONS.get(r["status"])
    put = r.get("created_at")
    return {"hold": {
        "id": r["id"], "by": r["rez_name"] or "", "interval": interval,
        "at": f"{put.astimezone(eng.TZ):%d.%m, %H:%M}" if put else "",
        "actions": [{"to": step[0], "cls": step[1], "label": step[2],
                     "confirm": _ASK_HOLD[step[0]].format(interval=interval)}] if step else [],
    }}


def hold_status(r) -> str:
    return _HOLD_STATUS.get(r["status"], r["status"])


def list_rows(rows: list) -> list[dict]:
    """«Lista zilei» данными: в отличие от сетки — с отменёнными и заметками, врач — снимок имени из строки."""
    out = []
    for r in rows:
        is_note = r["source"] == "note"
        st = r["status"]
        # вид — с учётом звонка-подтверждения: «programată» до звонка,
        # «confirmată» после ✓; `status` остаётся кодом — по нему кнопки
        view, word = status_view(st, r.get("call_result"))
        hold = is_hold(r)
        if hold:
            word = hold_status(r)
        out.append({
            "id": r["id"], "is_note": is_note,
            "time": r["starts_at"].astimezone(eng.TZ).strftime("%H:%M"),
            "name": HOLD_NAME if hold else "" if is_note else (r["name"] or ""),
            "age": None if is_note else _age(r.get("birth_year")),
            "phone": "" if is_note else (r["phone"] or ""),
            "service": r["service"] or "",
            "urgent": not is_note and r["service"] in eng.URGENT_LABELS,
            # полное значение — источник правки, обрезок — то, что
            # печатает строка списка; имена разные намеренно
            "comment": r["comment"] or "",
            "comment_cut": (r["comment"] or "")[:80],
            "doctor": r["doctor"] or "",
            "source": "note" if is_note else r["source"],
            "source_label": "de pe telefon" if hold else "notiță" if is_note else (
                "bot" if r["source"] == "bot" else "manual"),
            "status": st, "status_view": view, "status_label": word,
            # «напомнили» — флаг бота у старых визитов или строка SMS; `reminded_sms` — каким
            # каналом, чтобы подсказка колокольчика его назвала
            "reminded": bool(r.get("reminded_day")) or bool(r.get("sms_sent")),
            "reminded_sms": bool(r.get("sms_sent")),
            "rec": bool(r.get("has_rec")),
            **hold_fields(r),
        })
    return out


def fill_fields(r) -> dict:
    """Стадия визита для заливки «După stare» — по ключу вида, как слово статуса; закрытой стадии у отменённой нет."""
    return {"fill": FILL_OF_VIEW.get(status_view(r["status"], r.get("call_result"))[0], "")}


def call_fields(r) -> dict:
    """Отметка звонка на карточке визита: `call` — как есть, `callable` — можно ли ставить; браузер дат не считает."""
    st = r["starts_at"].astimezone(eng.TZ)
    call = r.get("call_result") or ""
    via = (r.get("call_via") or "") if call else ""
    at = r.get("call_at") if via else None
    can = (r["status"] == "confirmed" and bool(r.get("patient_id"))
           and st.date() >= datetime.now(eng.TZ).date())
    out = {"call": call,
           # отметку поставил сам пациент: канал и когда нажал — из сохранённого, живое тело неподвижно
           "call_via": via,
           "call_at": at.astimezone(eng.TZ).strftime("%d.%m, %H:%M") if hasattr(at, "astimezone") else "",
           "callable": can}
    # «Сообщение для WhatsApp уйдёт без адреса» окно визита обязано знать В МОМЕНТ
    # открытия: придя вместе с текстом, кадром позже, строка подращивала окно под
    # рукой. Слово едет здесь, а не признаком: высота строки тогда известна сразу
    # при любой ширине окна. Только у записи с кнопкой и только у клиники без
    # адреса — остальным ключа нет вовсе; от профиля клиники, не от «сейчас».
    if can and not wa_text.has_address((eng.CONFIG or {}).get("address")):
        out["wa_warn"] = msg_text("wa_no_address")
    return out


async def with_late(rows: list) -> list:
    """К строкам визитов — `late`: пациент предупредил, что опоздает к нынешнему часу, и стойка это не закрыла."""
    got = await db.visit_late_open([r["id"] for r in rows if r["status"] == "confirmed" and r.get("patient_id")])
    for r in rows:
        if r["id"] in got:
            r["late"] = got[r["id"]]
    return rows


def late_fields(r) -> dict:
    """`late` — минуты и когда пациент нажал «Întârzii»; без предупреждения ключа нет."""
    x = r.get("late")
    return {"late": {"min": int(x["minutes"]), "at": x["at"].astimezone(eng.TZ).strftime("%d.%m, %H:%M")}} if x else {}


_WD_FULL = ("luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică")


def when_words(v) -> str:
    """Начало словами в поясе клиники — «marți 08.12, 10:00»: строки мест и переносов,
    слово окна визита. День недели и дата, не «azi»: тело живого канала не меняется в
    полночь из-за слова."""
    t = v.astimezone(eng.TZ)
    return f"{_WD_FULL[t.weekday()]} {t.strftime('%d.%m, %H:%M')}"


def earlier_able(r) -> bool:
    """Кому ставится «Vrea mai devreme» — тем же правилом, что отметка звонка: запись
    «programată» с пациентом, сегодня или позже. Одно правило на окно и на сервер."""
    return (r["status"] == "confirmed" and bool(r.get("patient_id")) and r.get("source") != "note"
            and r["starts_at"].astimezone(eng.TZ).date() >= datetime.now(eng.TZ).date())


_EARLIER_PAUSED = {"done": "earlier_done", "noshow": "earlier_noshow",
                   "cancelled": "earlier_cancelled"}


def earlier_fields(r) -> dict:
    """Галочка «Vrea mai devreme» на карточке визита и на блоке канвы.

    `earlier` — `{on, since, by}` у записи, которой галочка положена (`earlier_able`),
    иначе None: окно рисует строку под «Confirmare telefonică» только при ней. `since` —
    день постановки, `by` — кто поставил. `earlier_gone` — слово сервера, если галочка
    больше не действует: перенесли раньше (снялась сама, с какого начала и кто), визит
    закрыт или отменён (в паузе до «Redeschide»). Только из сохранённого: ни одного
    «сейчас», кроме дня, как у `callable`."""
    on = r.get("earlier_at") is not None
    able = earlier_able(r)
    out: dict = {"earlier": None, "earlier_gone": None}
    if able:
        at = r.get("earlier_at")
        out["earlier"] = {"on": on,
                          "since": at.astimezone(eng.TZ).strftime("%d.%m") if on and hasattr(at, "astimezone") else "",
                          "by": (r.get("earlier_by") or "") if on else ""}
    if able and not on and r.get("earlier_gone"):
        try:
            g = json.loads(r["earlier_gone"])
            out["earlier_gone"] = {"kind": "moved", "text": earlier_moved_text(
                when_words(datetime.fromisoformat(g["from"])), g.get("by") or "",
                datetime.fromisoformat(g["at"]).astimezone(eng.TZ).strftime("%d.%m, %H:%M"))}
        except (ValueError, KeyError, TypeError):
            pass
    elif on and r["status"] in _EARLIER_PAUSED:
        out["earlier_gone"] = {"kind": "cancelled" if r["status"] == "cancelled" else "done",
                               "text": msg_text(_EARLIER_PAUSED[r["status"]])}
    return out


def wa_message(r, lang, link: str = "") -> dict | None:
    """Сообщение о визите для WhatsApp (`wa_text.message`) на языке фиши `lang`;
    None — визиту кнопка не положена. Кому она положена — то же `callable`, что
    у отметки звонка: «programată», с пациентом, сегодня или позже. Завершённому,
    отменённому и прошедшему визиту напоминать не о чем."""
    if not call_fields(r)["callable"]:
        return None
    return wa_text.message(lang, eng.CLINIC_NAME, (eng.CONFIG or {}).get("address"),
                           eng.CLINIC_PHONE, r["starts_at"].astimezone(eng.TZ), link)


def wa_late(r, lang, late: int) -> dict | None:
    """Сообщение «визит начнётся около …» (`wa_text.late_message`); None — кнопка не положена или визит не сегодня."""
    st = r["starts_at"].astimezone(eng.TZ)
    if not call_fields(r)["callable"] or st.date() != datetime.now(eng.TZ).date():
        return None
    return wa_text.late_message(lang, eng.CLINIC_NAME, eng.CLINIC_PHONE, st, late)


def _visit_refusal(r) -> str:
    """Можно ли менять процедуру этого визита вообще («» — да, иначе код `MSG_BANNER`); общее с `service_fields`."""
    if r["source"] == "note":
        return "bad"
    # у состоявшегося приёма процедура — уже факт (дневник, 043/e, статистика)
    if r["status"] not in db.ACTIVE_STATUSES:
        return "svc_closed"
    if (r.get("doctor_id") or "") not in eng.ACTIVE_DOCTORS:
        return "bad_off"
    return ""


def service_refusal(r, sid: str) -> str:
    """Можно ли сменить процедуру визита `r` на услугу `sid` («» — да, иначе код `MSG_BANNER`): одно правило окна и сервера."""
    if code := _visit_refusal(r):
        return code
    if sid not in eng.SERVICES:
        return "bad"
    if not eng.in_agenda(sid):
        return "svc_not_agenda"
    if all(k != r["doctor_id"] for k, _n in eng.allowed_doc_items(sid)):
        return "svc_doc"
    return ""


def duration_refusal(r) -> str:
    """Можно ли менять длительность руками — правило процедуры; у закрытого своё слово (в `svc_closed` — «procedura»)."""
    code = _visit_refusal(r)
    return "dur_closed" if code == "svc_closed" else code


_STEP_COLS = (("waiting", "waiting_at"), ("arrived", "arrived_at"), ("done", "done_at"))


def _stamp(v, day: date) -> str:
    """Штамп в поясе клиники: «чч:мм» в день визита, иначе «дд.мм, чч:мм»."""
    t = v.astimezone(eng.TZ)
    return t.strftime("%H:%M" if t.date() == day else "%d.%m, %H:%M")


def step_fields(r) -> dict:
    """Время шагов шкалы окна визита (`step_at`) и строка закрытого исхода (`closed`) — только из сохранённого."""
    day = r["starts_at"].astimezone(eng.TZ).date()
    steps = {k: _stamp(r[c], day) for k, c in _STEP_COLS if hasattr(r.get(c), "astimezone")}
    closed = None
    if r["status"] == "noshow":
        closed = {"word": STATUS_LABEL["noshow"], "at": None}
    elif r["status"] == "cancelled":
        at = r.get("cancelled_at")
        closed = {"word": " ".join(x for x in (STATUS_LABEL["cancelled"],
                                               CANCEL_BY_LABEL.get(r.get("cancel_by") or "")) if x),
                  "at": _stamp(at, day) if hasattr(at, "astimezone") else None}
    return {"step_at": steps, "closed": closed}


def lab_fields(marks: list | None) -> dict:
    """Метки лаборатории окна визита (`core/lab.visit_marks`); пустых нет — ключа нет."""
    return {"lab": marks} if marks else {}


def docs_fields(marks: list | None) -> dict:
    """Неподписанные бланки визита (`core/forms.marks`) — карандаш на плитке; всё подписано — ключа нет."""
    return {"docs": marks} if marks else {}


def room_fields(r) -> dict:
    """Кабинет, который запись занимает сейчас; показывать ли — решает экран."""
    rid = eng.appt_room(r)
    return {"room_id": rid, "room": eng.room_name(rid)}


def service_fields(r) -> dict:
    """Ключ услуги визита и можно ли её менять — карточке дня и блоку канвы; списка нет: блок едет в каждом конверте."""
    return {"service_id": r.get("service_id") or "",
            "service_edit": not _visit_refusal(r)}


def service_options(r) -> list[dict]:
    """На какие услуги можно сменить процедуру: ключ, подпись, минуты в порядке clinic.json — тем же `service_refusal`."""
    return [{"id": k, "label": v["ro"], "dur": eng.svc_duration(k)}
            for k, v in eng.SERVICES.items() if not service_refusal(r, k)]


def _collect_cards(rows: list, labs: dict | None = None, docs: dict | None = None) -> dict:
    """Карточки окна визита по всем записям дня, кроме заметок (отменённые возвращают из «Lista zilei»); `labs`, `docs` — по id."""
    cards: dict = {}
    for r in rows:
        if r["source"] == "note":
            continue
        cards[r["id"]] = {
            "name": r["name"] or "—", "phone": r["phone"] or "",
            "service": r["service"], "doctor": r["doctor"],
            "time": r["starts_at"].astimezone(eng.TZ).strftime("%H:%M"),
            # длительность визита в минутах: окно показывает её рядом с
            # процедурой и правит карандашом; NULL легаси-строки = 60
            "dur": int(r.get("duration_min") or 60),
            "comment": r["comment"] or "",
            "age": _age(r["birth_year"]),
            # состояние, а не «можно ли действовать»: кнопки зависят от статуса. Имя — как в блоке
            # сетки: два имени одного состояния в двух словарях расходятся молча
            "status": r["status"],
            "pid": r.get("patient_id"),
            # .get: не всякий вызывающий тянет флаг дневника из day_appointments
            "rec": bool(r.get("has_rec")),
            **call_fields(r),
            **late_fields(r),
            # «Vrea mai devreme» — строкой под «Confirmare telefonică» окна визита
            **earlier_fields(r),
            # процедура и на что её можно сменить — тем же правилом,
            # что у блока канвы панели
            **service_fields(r),
            **room_fields(r),
            **step_fields(r),
            **lab_fields((labs or {}).get(r["id"])),
            **docs_fields((docs or {}).get(r["id"])),
        }
    return cards


# палитра врачей без цвета: ни красного, ни жёлтого — на сетке они значат «срочно» и «внимание»;
# цвет меняется только на своём месте: у врача без выбранного цвета сменился бы цвет
_DOC_HUES = ["#10B981", "#3B82F6", "#8B5CF6", "#65A30D", "#C026D3", "#0891B2",
             "#6366F1", "#DB2777"]


# палитра для явного цвета услуги в Setări (значение → фон/полоса)
SVC_PALETTE = {
    "green": ("var(--green-soft)", "var(--green)"),
    "blue": ("var(--blue-soft)", "var(--blue)"),
    "amber": ("var(--amber-soft)", "var(--amber)"),
    "violet": ("var(--violet-soft)", "var(--violet)"),
    "red": ("var(--red-soft)", "var(--red)"),
    "teal": ("var(--teal-soft)", "var(--teal)"),
}


def _doctors_dir() -> pathlib.Path:
    base = _data_dir() or pathlib.Path("data")
    d = base / "files" / "doctors"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _photo_path(dk: str) -> pathlib.Path | None:
    """Файл фото врача. Имя приходит из clinic.json — а его правят и руками,
    поэтому проверяем, что путь действительно внутри папки фотографий."""
    fn = str(eng.DOCTOR_META.get(dk, {}).get("photo") or "")
    if not fn or fn != pathlib.Path(fn).name:
        return None
    base = _doctors_dir()
    p = base / fn
    try:
        if p.resolve().parent != base.resolve() or not p.is_file():
            return None
    except OSError:
        return None
    return p


def photo_url(dk: str) -> str:
    """Адрес фото врача — один на канву и экраны врачей; `?v=` — имя файла: кэш сбросится сам при замене."""
    p = _photo_path(dk)
    if not p:
        return ""
    return (f"/admin/doctor-photo/{urllib.parse.quote(dk)}"
            f"?v={urllib.parse.quote(p.name)}")


def _doc_hue(dk: str) -> str:
    meta = eng.DOCTOR_META.get(dk, {})
    if meta.get("color"):
        return meta["color"]
    keys = list(eng.DOCTORS)
    idx = keys.index(dk) if dk in keys else 0
    return _DOC_HUES[idx % len(_DOC_HUES)]

