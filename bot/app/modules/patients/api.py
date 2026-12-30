"""JSON API пациентов: список, предпросмотр, новая фиша и сама фиша — правила в `routes`, расчёты в `card`."""
from __future__ import annotations

import asyncio
import re
import urllib.parse
from datetime import datetime, timedelta

from fastapi import APIRouter, File, Request, UploadFile

from ... import db
from ... import engine as eng
from ... import teeth_svg as tsvg
from ...core.api import api_body, api_guard, api_own_doctor, api_require
from ...core import demo, forms, pdf, plan_tpl, prices, recall
from ...core import visit_tpl as vtpl
from ...core.auth import (PERM_IMPORT, PERM_MONEY, PERM_RECALL, PERM_TEMPLATES, can, remote_notice,
                          request_user)
from ...core.labels import ORIGIN_LABEL
from ...core.layout import ALERT_KINDS, STATUS_LABEL, _initials, msg_json, msg_text
from ...core.visits import my_scope
from . import anamneza as panam
from .pimport_api import _import_view
from . import card as pcard
from . import fisa043 as pfisa
from . import ocluzie as poccl
from . import odontogram as podo
from . import perio as pperio
from . import scan as pscan
from . import sign as psign
from . import visit as pvisit
from .routes import (_PL_BADGE, _PL_PER, _PL_SORTS, _add_alert,
                     _add_bridge, _add_pay, _add_plan, _appoint, _birth_year, _del_bridge,
                     _doc_lang, _drop_doc, _edit_plan, _erase, _free_slots, _new_patient, _open_doc,
                     _p_age, _peek, _perio_absent, _perio_ctx, _perio_del,
                     _pl_dmy, _pl_money, _pl_new_foot, _pl_select,
                     _pl_status, _pl_trend, _plan_del, _plan_from_template, _plan_status,
                     _plan_to_template,
                     _save_anamneza, _save_ocluzie, _save_perio, _save_profile, _save_tooth,
                     _save_visit, _set_doctor, _sf_letters, _sf_map, _store_bytes,
                     _store_doc, _tooth_args, _visit_back, _visit_ctx)

router = APIRouter()

# подпись поля анамнеза → его ключ: `anamneza_view` отдаёт пары (подпись,
# текст), а короткая подпись для шапки живёт по ключу в TEXT_LABELS
_TEXT_KEY = {lab: k for k, lab, _ph in panam.TEXTS}


def _months(now: datetime) -> tuple[datetime, datetime, datetime]:
    """Начало прошлого, этого и следующего месяца — окно карточек над списком."""
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    prev_start = (month_start - timedelta(days=1)).replace(day=1)
    next_start = (month_start + timedelta(days=32)).replace(day=1)
    return prev_start, month_start, next_start


def _row(p: dict, now: datetime) -> dict:
    """Строка списка для клиента: даты уже в поясе клиники и в том виде, в
    каком их читает стойка; врач — медик курант, иначе врач последнего визита
    (так же его пишет книга `.xlsx`), статус — `_pl_status`."""
    row = dict(p)
    row["doctor"] = p["primary_doctor"] or p["last_doctor"] or ""
    nxt = p["next_at"]
    return {
        "id": p["id"],
        "name": p["name"] or "",
        "initials": _initials(p["name"] or "?"),
        "phone": p["phone"] or "",
        "email": p["email"] or "",
        "channel": p["origin"],
        "birth": _pl_dmy(p["birth_date"]) if p["birth_date"] else "",
        # год и номер дела — строке подсказки окна записи журнала (то же, что `/api/schedule/pick/*`)
        "year": _birth_year(p),
        "file_no": p["file_no"] or "",
        "age": _p_age(p),
        "doctor": row["doctor"],
        "doctor_own": bool(p["primary_doctor"]),
        "last": _pl_dmy(p["last_at"]) if p["last_at"] else "",
        "next": nxt.astimezone(eng.TZ).strftime("%d.%m %H:%M") if nxt else "",
        "n_visits": p["n_visits"],
        "debt": p["debt"],
        "status": _pl_status(row, now),
        "archived": bool(p["archived"]),
    }


async def _import_label(imp: int) -> dict | None:
    """Подпись отбора «только фиши этого импорта»; импорта нет — слово вместо подписи."""
    if not imp:
        return None
    run = await db.import_get(imp)
    if run is None:
        return {"id": imp, "gone": True, "text": msg_text("pi_gone")}
    v = _import_view(run)
    return {"id": imp, "gone": False, "file": v["file"], "at": v["at"],
            "left": v["created"] - v["removed"], "undone": v["undone"]}


@router.get("/api/patients")
async def api_patients(request: Request, q: str = "", med: str = "", st: str = "",
                       ch: str = "", dat: str = "", sort: str = "last",
                       page: int = 1, per: int = 20, imp: int = 0):
    """Страница списка. Неизвестные st/ch/dat/sort/per откатываются к «все» и
    «по умолчанию» (`_pl_select`); page за пределом — последняя."""
    if (deny := api_guard(request)) is not None:
        return deny
    now = datetime.now(eng.TZ)
    sort = sort if sort in _PL_SORTS else "last"
    per = per if per in _PL_PER else 20
    f = _pl_select(now, q, med, st, ch, dat, imp)
    page = max(1, page)
    rows = await db.patients_rows(f, sort, per, (page - 1) * per)
    # счёт едет в строках; пустая страница за пределом — считаем и схлопываем
    total = rows[0]["total"] if rows else (await db.patients_count(f) if page > 1 else 0)
    pages = max(1, -(-total // per))
    if page > pages:
        page = pages
        rows = await db.patients_rows(f, sort, per, (page - 1) * per)
    n_arh = await db.patients_archived()
    # архивные спрятаны намеренно, но список обязан признаться, сколько прячет
    hidden = n_arh if not f["show_archived"] else 0
    return msg_json(True, data={
        "rows": [_row(p, now) for p in rows],
        "total": total, "page": page, "pages": pages, "per": per, "sort": sort,
        "hidden_arh": hidden, "n_arh": n_arh,
        # «Exportă» (книга по отбору) — только с ПК программы (`auth.LOCAL_ONLY`)
        "remote": remote_notice(request),
        "import": await _import_label(f["imp"]),
        "can_import": ((me := request_user()) is None or can(me, PERM_IMPORT))
        and not demo.refuses("/admin/patients/import"),
    })


@router.get("/api/patients/summary")
async def api_patients_summary(request: Request):
    """То, что на экране не меняется от буквы в поиске: карточки над списком,
    варианты фильтров и подписи статусов. Один раз на открытие экрана."""
    if (deny := api_guard(request)) is not None:
        return deny
    now = datetime.now(eng.TZ)
    prev_start, month_start, next_start = _months(now)
    c = await db.patients_counts(month_start, prev_start)
    appts = [r for r in await db.day_appointments(prev_start, next_start)
             if r["source"] != "note" and r["status"] != "cancelled"]
    n_appt = sum(1 for r in appts if r["starts_at"] >= month_start)
    n_appt_prev = len(appts) - n_appt
    doctors = sorted(set(eng.DOCTORS.values()) | set(await db.patients_doctors()))
    # Каналы фильтра — ПО ДАННЫМ: путей бота и веб-самозаписи больше нет, но их
    # фиши остаются, и отобрать их можно; пункт без единой фиши продавал бы
    # несуществующий канал. «Recepție» — всегда: это канал по умолчанию.
    origins = await db.patients_origins()
    return msg_json(True, data={
        "tiles": [
            {"icon": "users", "tone": "g", "value": _pl_money(c["n_total"]),
             "foot": _pl_new_foot(c["n_new"]), "href": ""},
            {"icon": "med", "tone": "b", "value": str(c["n_new"]),
             "foot": _pl_trend(c["n_new"], c["n_new_prev"]), "href": ""},
            {"icon": "cal", "tone": "v", "value": str(n_appt),
             "foot": _pl_trend(n_appt, n_appt_prev), "href": "/admin/stats"},
        ],
        "doctors": doctors,
        "channels": [{"id": k, "label": v} for k, v in ORIGIN_LABEL.items()
                     if k == "manual" or origins.get(k)],
        "statuses": [{"id": k, "label": v[0], "cls": v[1]} for k, v in _PL_BADGE.items()],
        "per": list(_PL_PER),
        "clinic_doctors": list(eng.DOCTORS.values()),
    })


@router.get("/api/patients/{pid}/peek")
async def api_patient_peek(request: Request, pid: int):
    """Предпросмотр фиши куском разметки сервера и пациент для окна записи (см. `_peek`)."""
    if (deny := api_guard(request)) is not None:
        return deny
    peek = await _peek(pid)
    if peek is None:
        return msg_json(False, status=404)
    return msg_json(True, data=peek)


@router.post("/api/patients")
async def api_patient_new(request: Request):
    """Новая фиша из диалога списка. Ответ несёт адрес фиши — новой или той,
    что уже есть с этим телефоном (dup_pat), как редирект формы."""
    if (deny := api_guard(request)) is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_pat", field="name", status=422)

    def s(key: str) -> str:
        v = body.get(key, "")
        return v if isinstance(v, str) else ""

    code, pid = await _new_patient(s("name"), s("phone"), s("birth_date"),
                                   s("email"), s("primary_doctor"))
    if code == "bad_pat":
        return msg_json(False, code, field="name", status=422)
    if code == "bad_bd":
        return msg_json(False, code, field="birth_date", status=422)
    return msg_json(True, code, data={"id": pid, "url": f"/admin/patient/{pid}?msg={code}"})


# ======================= фиша пациента =======================

# 422 — отказ проверки, 409 — спор с состоянием; удаление чужого или выдуманного id — 404 без фиши, не тихий
# успех: фиша едет только ответом на действие со строкой летописи, иначе её читали бы мимо журнала доступа
_CONFLICT = {"pat_erased", "bad_pdel", "bad_pedit", "bad_off", "past", "dup", "conflict", "pick_gone",
             "bad_sign_plan", "bad_sign_anam", "tpl_changed"}
_GONE = {"alert_gone", "plan_gone", "doc_gone", "pay_gone", "tpl_gone"}
_OK = {"", "ok", "ok_card", "ok_stock_tc_auto", "ok_stock_tc_back", "ok_stock_tc_kept", "ok_stock_tc_pending", "ok_tel_dup", "ok_arh", "ok_unarh", "ok_anam", "ok_occl",
       "ok_pay", "pay_del", "ok_doc", "ok_anon", "ok_del", "ok_refuz", "ok_pedit", "ok_scan",
       "ok_sign", "ok_ptpl_ins", "ok_ptpl_new"}


def _reply(code: str, data=None, field: str = "", *, conflict: bool = False):
    ok = code in _OK
    status = (200 if ok else 404 if code in _GONE
              else 409 if (conflict or code in _CONFLICT) else 422)
    return msg_json(ok, code, data=data, field=field, status=status)


def _views(request: Request) -> bool:
    """?views=1 — журнал доступа НА ЭКРАНЕ: лента дополняется просмотрами.
    Действия фиши несут тот же параметр, чтобы свежая фиша в ответе была в
    том же режиме, что открытая."""
    return request.query_params.get("views") == "1"


def _when(v) -> str:
    return v.astimezone(eng.TZ).strftime("%d.%m.%Y %H:%M") if hasattr(v, "astimezone") else ""


def _visit_row(v: dict, base: str, nextv: dict | None, recs: dict, now: datetime) -> dict:
    """Строка истории визитов: как её читает стойка, дневник — по правилу
    card.consult_kind, ссылка на дневник с возвратом в фишу."""
    rec = recs.get(v["id"])
    ck = pcard.consult_kind(v, rec, now)
    return {
        "id": v["id"], "when": _when(v["starts_at"]),
        "status": v["status"], "status_label": STATUS_LABEL.get(v["status"], v["status"]),
        "service": v["service"] or "", "doctor": v["doctor"] or "",
        "is_next": nextv is not None and v["id"] == nextv["id"],
        "consult": ck, "diag": pcard.rec_diag(rec)[:60] if ck == "rec" else "",
        "url": f"/admin/visit/{v['id']}?back={urllib.parse.quote(base)}",
    }


def _plan_item(it: dict, today) -> dict:
    due, overdue = pcard.due_view(it.get("due_date"), it["status"], today)
    st = it["status"]
    return {
        "id": it["id"], "tooth": it["tooth"], "procedure": it["procedure"] or "",
        # врач — по правилу листа 043/e (у выполненной на визите — врач
        # визита); кого планировали — рядом, клиент его пока не рисует
        "doctor": pfisa.plan_doctor(it), "planned_doctor": it["doctor"] or "",
        "status": st, "service_id": it.get("service_id"), "doctor_id": it.get("doctor_id"),
        "label": pcard.PLAN_LABEL.get(st, st), "price": it["price_mdl"],
        "due": "" if due == "—" else due, "overdue": overdue,
        "done": pcard.done_view(it),
        "motiv": (it.get("refuz_motiv") or "") if st == "refuzat" else "",
        # кнопки — по таблице переходов плана (card.PLAN_NEXT / PLAN_REFUSABLE)
        "next": pcard.PLAN_NEXT.get(st, ""),
        "refusable": st in pcard.PLAN_REFUSABLE,
        "deletable": st == "planificat",
        "editable": st in pcard.PLAN_EDITABLE,
        # срок как его хранит база — форме правки (`due` — уже словами)
        "due_date": str(it.get("due_date") or "")[:10],
    }


def _agenda_options() -> list[dict]:
    """Услуги окна записи из фиши — только места агенды (`eng.in_agenda`)."""
    return prices.options(eng.WHERE_AGENDA)


def _plan_options() -> list[dict]:
    """Прайс для форм плана фиши и одонтограммы — только места плана
    (`eng.in_plan`), по категориям. С ценой услуги: одна сумма в прайсе —
    `price`, диапазон или слова — `price_hint` (`core/prices`); форма плана
    подставляет первое и показывает второе."""
    return prices.options(eng.WHERE_PLAN)


def _options() -> dict:
    """Справочники форм фиши — одни на клинику, едут с каждой фишей: виды
    предупреждений, вопросы анамнеза, категории документов, способы оплаты,
    номера зубов, врачи."""
    return {
        "alert_kinds": [{"id": k, "label": v} for k, v in ALERT_KINDS.items()],
        "anamneza_flags": [{"id": k, "label": v} for k, v in panam.FLAGS["ro"].items()],
        # «ничем из перечисленного» — последняя строка списка, не среди двенадцати
        "anamneza_none": {"id": panam.NONE_KEY, "label": panam.NONE_LABEL["card"]},
        "anamneza_texts": [{"id": k, "label": lab, "placeholder": ph}
                           for k, lab, ph in panam.TEXTS],
        # прикус: классы Энгля и стороны — те же белые списки, что у правила
        # записи; «neevaluat» = пусто
        "ocluzie": poccl.FORM,
        "doc_categories": [{"id": k, "label": v} for k, v in pcard.DOC_CATEGORIES.items()],
        "max_doc_mb": pcard.MAX_DOC_MB,
        "pay_methods": [{"id": m, "icon": pcard.PAY_ICON[m]} for m in db.PAY_METHODS],
        "plan_labels": dict(pcard.PLAN_LABEL),
        "tab_states": {k: list(v) for k, v in pcard.TAB_STATES.items()},
        "teeth": podo.FDI_UPPER + podo.FDI_LOWER,
        "milk": podo.FDI_MILK_UPPER + podo.FDI_MILK_LOWER,
        "doctors": list(eng.DOCTORS.values()),
    }


async def _card(pid: int, p: dict, *, views: bool, log_view: bool) -> dict:
    """Фиша целиком; `log_view` — открытие в журнал доступа (закон 195): экран — да, ответ действия — нет."""
    if log_view:
        await db.log_event(pid, "view", "Fișa deschisă")
    alerts = await db.patient_alerts(pid)
    tmap = await db.teeth_map(pid)
    plan = await db.plan_items(pid)
    pays = await db.payments(pid)
    fin = await db.patient_finance(pid)
    docs = await db.documents(pid)
    visits = await db.patient_appointments(pid, 1000)
    recs = await db.visit_records_map(pid)
    anam = await db.anamneza(pid)
    origin = await db.patient_origin(pid)
    occl = await db.ocluzie(pid)
    acts = await db.patient_activity(pid, 60, include_views=views)
    erasure = await db.erasure_kind(pid)
    last = await db.last_events(pid, forms.FORM_KINDS)
    now = datetime.now(eng.TZ)
    base = f"/admin/patient/{pid}"

    pv = pcard.plan_view(plan)
    vv = pcard.visits_view(visits, now)
    nextv, lastv = vv["next"], vv["last"]
    debt = pcard.debt_of(fin)
    av = pcard.anamneza_view(anam)
    ov = pcard.ocluzie_view(occl)
    sv = pcard.sold_view(fin)
    # окно записи фиши у врача — только к своему врачу
    ap = pcard.appoint_view(p, my_scope())
    created = p["created_at"].astimezone(eng.TZ)
    rc = await recall.patient_lines(pid, now.date(), can(request_user(), PERM_RECALL))
    form_rows = pcard.forms_view(last, docs, plan, anam, pdf.available())
    return {
        "id": pid, "name": p["name"] or "", "initials": _initials(p["name"] or "?"),
        "archived": bool(p.get("archived")), "erasure": erasure,
        "profile": {
            **{f: p.get(f) or "" for f in db.PATIENT_FIELDS},
            "lang": p.get("lang") or "ro",
            # «Fără remindere SMS»: отказ пациента — своим маршрутом, как врач
            "sms_off": bool(p.get("sms_off")),
            # согласие на маркетинг: ok — null «не спрашивали» / true DA /
            # false NU; at — местная дата ответа; src — ecran | manual
            "mkt": _mkt_view(p),
            # дата рождения человеку — dd.mm.yyyy, у пациента из бота только год
            "birth": (_pl_dmy(p["birth_date"]) if p.get("birth_date")
                      else str(p.get("birth_year") or "")),
            "gender_label": {"m": "M", "f": "F"}.get(p.get("gender") or "", p.get("gender") or ""),
            "age": _p_age(p), "channel": ORIGIN_LABEL.get(origin, ""),
            "created": created.strftime("%d.%m.%Y"), "year": created.strftime("%Y"),
        },
        "hero": {
            "pills": pcard.pills(p, alerts, debt, tmap),
            "last": ({"date": lastv["starts_at"].astimezone(eng.TZ).strftime("%d.%m.%Y"),
                      "service": lastv["service"] or ""} if lastv else None),
            "next": ({"date": nextv["starts_at"].astimezone(eng.TZ).strftime("%d.%m.%Y"),
                      "time": nextv["starts_at"].astimezone(eng.TZ).strftime("%H:%M"),
                      "service": nextv["service"] or "", "doctor": nextv["doctor"] or ""}
                     if nextv else None),
            "days_ago": pcard.days_ago(lastv, now),
        },
        # «Rechemări»: срок по услуге с отзывом считает тот же core/recall, что список,
        # клиент не считает; строку видит любая роль, снять «nu mai reamintim» — право
        "recall": rc,
        "kpi": {"visits": len(vv["past"]), "active": pv["n_act"],
                "done": pv["cnt"]["finalizat"], "canc": vv["canc"]},
        "alerts": [{"id": a["id"], "kind": a["kind"],
                    "label": ALERT_KINDS.get(a["kind"], ""),
                    "icon": pcard.ALERT_ICON.get(a["kind"], "info"), "text": a["text"]}
                   for a in alerts],
        "anamneza": {
            "filled": av["filled"], "state": av["state"], "n_risk": av["n_risk"],
            # заявил, что здоров: третье состояние (слово и дата — экрану)
            "denies": av["denies"],
            "flags": [k for k in (*panam.FLAGS["ro"], panam.NONE_KEY) if k in av["flags"]],
            "texts": {k: ((anam.get(k) if anam else "") or "") for k, *_ in panam.TEXTS},
            "marked": av["marked"],
            # `short` — короткая подпись поля (как на печатном листе): полоса
            # рисков в шапке фиши читается одной строкой
            "free": [{"label": lab, "text": txt,
                      "short": panam.TEXT_LABELS["ro"].get(
                          _TEXT_KEY.get(lab, ""), lab)}
                     for lab, txt in av["free"]],
            "when": av["when"].astimezone(eng.TZ).strftime("%d.%m.%Y") if av["when"] else "",
            "author": av["author"],
        },
        # прикус: поля формы как в базе + та же строка, что печатает 043/e
        # (сводка над свёрнутой формой); пусто = не записано
        "ocluzie": {**ov, "when": ov["when"].astimezone(eng.TZ).strftime("%d.%m.%Y")
                    if ov["when"] else ""},
        "plan": {
            "items": [_plan_item(it, now.date()) for it in pv["items"]],
            "counts": pv["cnt"], "n_act": pv["n_act"], "default_tab": pv["default_tab"],
            "total": pv["total"], "total_done": pv["total_done"],
            "n_track": pv["n_track"], "pct_done": pv["pct_done"],
            # «Salvează ca șablon» — право экрана шаблонов; вставить шаблон может любой
            "can_template": can(request_user(), PERM_TEMPLATES),
        },
        "finance": {
            "charged": fin["charged"], "paid": fin["paid"], "debt": debt,
            "sold": {"kind": sv[0], "amount": sv[1]} if sv else None,
            "payments": [{"id": pl["id"], "when": _when(pl["at"]), "method": pl["method"],
                          "icon": pcard.PAY_ICON.get(pl["method"], "cash"),
                          "amount": abs(pl["amount_mdl"]), "neg": pl["amount_mdl"] < 0,
                          "note": pl["note"] or "", "taken_by": pl["taken_by"] or ""}
                         for pl in pays],
            "can_delete": can(request_user(), PERM_MONEY),
        },
        "documents": [_doc_row(d) for d in docs],
        # бланки программы со статусами: вкладка «Documente» — центр бумаг;
        # `sign` — подпись на экране возможна (PDF делается на этой машине)
        "forms": form_rows,
        # «De făcut» на Rezumat — коды и числа из уже посчитанного выше
        "todo": pcard.todo_view(bool(p.get("archived")), form_rows, pv["n_act"], nextv, sv, rc),
        "visits": {
            "history": [_visit_row(v, base, nextv, recs, now) for v in visits],
            "shown": pcard.HIST_SHOWN,
            "live": [_visit_row(v, base, nextv, recs, now) for v in vv["live"]],
            "n_total": len(visits),
        },
        "activity": {
            "items": [{"id": a["id"], "kind": a["kind"],
                       "icon": pcard.ACT_ICON.get(a["kind"], ""), "text": a["text"],
                       "when": (a["at"].astimezone(eng.TZ).strftime("%d.%m.%Y")
                                if hasattr(a["at"], "astimezone") else ""),
                       "hhmm": (a["at"].astimezone(eng.TZ).strftime("%H:%M")
                                if hasattr(a["at"], "astimezone") else ""),
                       "who": pcard.who(a["actor"])} for a in acts],
            "shown": pcard.ACT_SHOWN, "views": views,
        },
        "plan_services": _plan_options(),
        "appoint": {
            "services": _agenda_options(),
            "doctors": ap["svc_docs"], "names": dict(eng.ACTIVE_DOCTORS),
            "primary": ap["prim"], "today": now.date().isoformat(),
        },
        "options": _options(),
    }


def _doc_row(d: dict) -> dict:
    """Строка списка «Documente» — одна на фишу и на ответ подписи."""
    return {"id": d["id"], "filename": d["filename"],
            "when": d["uploaded_at"].astimezone(eng.TZ).strftime("%d.%m.%Y"),
            "size": pcard.doc_size(d["size"]), "mime": d["mime"] or "",
            "category": d["category"],
            "icon": pcard.DOC_ICON.get(d["category"], "file"),
            "category_label": pcard.DOC_CATEGORIES.get(d["category"], ""),
            "view": pcard.doc_view(d["mime"])}


def _stale(now: dict, labels: dict, text: dict | None = None):
    """409: тронутое поле успел изменить другой — слова с новым значением и `now` для повторной записи."""
    return msg_json(False, "card_stale", status=409, data={"now": now},
                    text=msg_text("card_stale").format(list=pcard.stale_text(text or now, labels)))


async def _card_reply(request: Request, pid: int, code: str, field: str = "", *,
                      conflict: bool = False):
    """Ответ действия: отказ — кодом без данных, удача — свежая фиша."""
    if code not in _OK:
        return _reply(code, field=field, conflict=conflict)
    p = await db.get_patient(pid)
    if not p:
        return msg_json(False, status=404)
    return _reply(code, data=await _card(pid, p, views=_views(request), log_view=False))


async def _owned(pid: int):
    """(отказ | None, пациент | None): фиша существует. Вход каждый маршрут
    проверяет САМ (`api_guard` в теле) — так требует сторож раскладки, и так
    охрана видна там, где решается доступ, а не за помощником."""
    p = await db.get_patient(pid)
    if not p:
        return msg_json(False, status=404), None
    return None, p


async def _writable(pid: int):
    """`_owned` для двери, которая пишет в фишу: обезличенной не дописывают ничего — имя вернулось бы текстом."""
    deny, p = await _owned(pid)
    if deny is None and db.is_erased(p):
        return msg_json(False, "pat_erased", status=409), None
    return deny, p


def _s(body: dict | None, key: str) -> str:
    v = (body or {}).get(key)
    return "" if v is None else str(v)


@router.get("/api/patients/{pid}")
async def api_patient_card(request: Request, pid: int):
    """Фиша целиком. Пишет открытие в журнал доступа (закон 195: КТО
    открывал карту): поэтому действия перечитывают фишу не этим GET, а
    получают её ответом (`_card_reply`)."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    return msg_json(True, data=await _card(pid, p, views=_views(request), log_view=True))


@router.get("/api/patients/{pid}/activity")
async def api_patient_activity(request: Request, pid: int):
    """Лента отдельно — для переключения «accesările» без повторного
    открытия фиши (второй строки «Fișa deschisă» в журнале быть не должно)."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    card = await _card(pid, p, views=_views(request), log_view=False)
    return msg_json(True, data=card["activity"])


@router.post("/api/patients/{pid}/profile")
async def api_patient_profile(request: Request, pid: int):
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return _reply("bad_card", field="name")
    now = {**{f: str(p.get(f) or "") for f in db.PATIENT_FIELDS}, "lang": p.get("lang") or "ro"}
    form, stale = pcard.touched({f: _s(body, f) for f in now}, body.get("was"), now)
    if stale:
        return _stale(stale, pcard.PROFILE_LABEL)
    code = await _save_profile(pid, p, form.__getitem__)
    return await _card_reply(request, pid, code, pcard.BAD_FIELD.get(code, ""))


@router.post("/api/patients/{pid}/doctor")
async def api_patient_doctor(request: Request, pid: int):
    """{doctor: имя | ""} — медик курант из шапки фиши; своим маршрутом: `/profile` пишет все поля."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return _reply("bad_card", field="primary_doctor")
    code = await _set_doctor(pid, p, _s(body, "doctor"))
    return await _card_reply(request, pid, code, "primary_doctor" if code == "bad_card" else "")


def _mkt_view(p: dict) -> dict:
    ok = p.get("mkt_ok")
    at = p.get("mkt_at")
    return {"ok": None if ok is None else bool(ok),
            "at": at.astimezone(eng.TZ).strftime("%d.%m.%Y") if ok is not None and at else "",
            "src": (p.get("mkt_src") or "") if ok is not None else ""}


@router.post("/api/patients/{pid}/mkt")
async def api_patient_mkt(request: Request, pid: int):
    """{ok: true|false} — «Acord marketing» по бумажному листу 195; не bool — 422: «нет поля» не значит «NU»."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    ok = (await api_body(request) or {}).get("ok")
    if not isinstance(ok, bool):
        return _reply("bad_card", field="mkt")
    if await db.set_mkt(pid, ok, "manual"):
        await db.log_event(pid, "mkt", db.MKT_EVENT[(ok, "manual")])
    return await _card_reply(request, pid, "ok_card")


@router.post("/api/patients/{pid}/sms-off")
async def api_patient_sms_off(request: Request, pid: int):
    """{on: true|false} — «Fără remindere SMS» своим маршрутом (`/profile` пишет все поля); очередь SMS снимается."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    on = bool((body or {}).get("on", True))
    await db.set_sms_off(pid, on)
    await db.log_event(pid, "sms_off", db.SMS_OFF_EVENT[on])
    return await _card_reply(request, pid, "ok_card")


@router.post("/api/patients/{pid}/archive")
async def api_patient_archive(request: Request, pid: int):
    """{on: true|false} — архив = скрыть из списков; история и файлы остаются."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    on = bool((body or {}).get("on", True))
    await db.set_archived(pid, on)
    return await _card_reply(request, pid, "ok_arh" if on else "ok_unarh")


@router.post("/api/patients/{pid}/erase")
async def api_patient_erase(request: Request, pid: int):
    """{confirm: 'STERG'}. ok_del — фиши больше нет, ответ несёт адрес списка;
    ok_anon — личность стёрта, фиша осталась под номером."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    code = await _erase(pid, _s(body, "confirm"))
    if code == "ok_del":
        return _reply(code, data={"url": "/admin/search?msg=ok_del"})
    return await _card_reply(request, pid, code, "confirm" if code == "bad_erase" else "")


@router.post("/api/patients/{pid}/alerts")
async def api_patient_alert_add(request: Request, pid: int):
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    code = await _add_alert(pid, _s(body, "kind"), _s(body, "text"))
    return await _card_reply(request, pid, code, "text" if code == "bad_card" else "")


@router.post("/api/patients/{pid}/alerts/{aid}/delete")
async def api_patient_alert_del(request: Request, pid: int, aid: int):
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    return await _card_reply(request, pid, "" if await db.delete_alert(aid, pid) else "alert_gone")


@router.post("/api/patients/{pid}/anamneza")
async def api_patient_anamneza(request: Request, pid: int):
    """{flags: [...], boli, medicamente, alergii, anestezie, was?} — `was`: прежние значения тронутого."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    raw = (body or {}).get("flags")
    checked = {str(x) for x in raw} if isinstance(raw, list) else set()
    was = (body or {}).get("was")
    texts = {k: _s(body, k) for k, *_ in panam.TEXTS}
    if isinstance(was, dict):
        rec = await db.anamneza(pid) or {}
        texts, stale = pcard.touched(texts, was, {k: rec.get(k) or "" for k in texts})
        have = panam.keys(rec.get("flags"))
        mine, checked = checked, pcard.touched_flags(checked, was.get("flags"), have)
        shown = {}
        # «ничем не болею» и чужая отметка вместе не живут: решает человек, а не порядок записи
        if panam.conflict(checked) and not panam.conflict(mine):
            stale["flags"] = sorted(have)
            names = {**panam.FLAGS["ro"], panam.NONE_KEY: panam.NONE_LABEL["card"]}
            shown["flags"] = ", ".join(names.get(k, k) for k in stale["flags"])
        if stale:
            return _stale(stale, {**panam.TEXT_LABELS["ro"], "flags": "Chestionar"}, {**stale, **shown})
    code = await _save_anamneza(pid, checked, texts)
    return await _card_reply(request, pid, code)


@router.post("/api/patients/{pid}/ocluzie")
async def api_patient_ocluzie(request: Request, pid: int):
    """Прикус строками: ключа нет — не сообщали, "" — стереть; `?odo=1` — ответ моделью одонтограммы (+ `&card=1`)."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    if isinstance(body, dict) and isinstance(body.get("was"), dict):
        rec = await db.ocluzie(pid) or {}
        now = {k: rec.get(k) or "" for k in db.OCLUZIE_FIELDS}
        # миллиметры лежат в базе нормой: «3,5» и «3.5» — одно и то же, а не чужая правка
        sent = {k: (poccl.norm_mm(_s(body, k)) if k in poccl.MM else None) or _s(body, k) for k in now}
        body, stale = pcard.touched(sent, body["was"], now)
        if stale:
            return _stale(stale, poccl.LABEL)
    code, field = await _save_ocluzie(pid, body if isinstance(body, dict) else None)
    if request.query_params.get("odo") == "1":
        return await _odo_reply(pid, code, ok={"ok_occl"}, field=field,
                                card_for=request if request.query_params.get("card") == "1" else None)
    return await _card_reply(request, pid, code, field)


@router.post("/api/patients/{pid}/plan")
async def api_patient_plan_add(request: Request, pid: int):
    """Позиция плана строками, как из формы; `?odo=1` — с зуба: ответ моделью одонтограммы (+ `&card=1`)."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    code = await _add_plan(pid, _s(body, "tooth"), _s(body, "procedure"),
                           _s(body, "doctor"), _s(body, "price"), _s(body, "due_date"),
                           _s(body, "service_id"))
    field = "procedure" if code == "bad_card" else ""
    if request.query_params.get("odo") == "1":
        return await _odo_reply(pid, code, ok={"ok_card"}, field=field,
                                card_for=request if request.query_params.get("card") == "1" else None)
    return await _card_reply(request, pid, code, field)


@router.post("/api/patients/{pid}/plan/{item_id}/status")
async def api_patient_plan_status(request: Request, pid: int, item_id: int):
    """{to, motiv}. Запрещённое ребро — 409 bad_card; отказ без причины —
    422 bad_refuz с полем motiv."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    code = await _plan_status(pid, item_id, _s(body, "to"), _s(body, "motiv"))
    return await _card_reply(request, pid, code, "motiv" if code == "bad_refuz" else "",
                             conflict=code == "bad_card")


@router.post("/api/patients/{pid}/plan/{item_id}/edit")
async def api_patient_plan_edit(request: Request, pid: int, item_id: int):
    """{tooth, procedure, doctor, price, due_date, service_id} — строками и
    только тронутое: ключа нет — поле не сообщали, пустая строка — стереть.
    Позиция не «planificat» — 409 bad_pedit; непонятное значение — 422 bad_card
    с полем; пересохранение без правки — тихий успех без строки летописи."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    code, field = await _edit_plan(pid, item_id, await api_body(request))
    return await _card_reply(request, pid, code, field)


@router.get("/api/patients/{pid}/plan/templates")
async def api_patient_plan_templates(request: Request, pid: int):
    """Шаблоны плана клиники для окна «Adaugă din șablon» — строками «на
    сегодня» (`plan_tpl.catalog`). Читает любой, кто видит план: вставить
    шаблон может и врач, править шаблоны — нет. `doctor` — врач окна по
    умолчанию: медик курант пациента; у пациента без него — сам вошедший врач."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    names = set(eng.DOCTORS.values())
    own = eng.DOCTORS.get(my_scope() or "", "")
    prim = p.get("primary_doctor") or ""
    return msg_json(True, data={"templates": plan_tpl.catalog(),
                                "doctor": prim if prim in names else own})


@router.post("/api/patients/{pid}/plan/from-template")
async def api_patient_plan_from_template(request: Request, pid: int):
    """{template_id, tooth, doctor, rows: [{i, procedure, tooth, price}]} —
    отмеченные строки шаблона одним набором: все или ни одной, одна строка
    летописи. Шаблона уже нет — 404 tpl_gone; его строки успели переписать —
    409 tpl_changed; непонятный зуб или цена — 422 bad_card с полем.

    `?odo=1` — набор С ЗУБА (окно «Adaugă în plan» одонтограммы): удача несёт
    свежую модель одонтограммы, `&card=1` — рядом и фишу, как у позиции плана с
    зуба. Отказы те же и с теми же кодами HTTP."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    code, field = await _plan_from_template(pid, await api_body(request))
    if code in _OK and request.query_params.get("odo") == "1":
        return await _odo_reply(pid, code, ok={code},
                                card_for=request if request.query_params.get("card") == "1" else None)
    return await _card_reply(request, pid, code, field)


@router.post("/api/patients/{pid}/plan/save-template")
async def api_patient_plan_save_template(request: Request, pid: int):
    """{name, item_ids, keep_prices} — отмеченные позиции плана новым шаблоном
    клиники. Право — как у экрана шаблонов (директор и регистратура): врачу
    403 no_access. Отказы — как у экрана: 422 bad_ptpl с полем, dup_ptpl."""
    if (deny := api_require(request, PERM_TEMPLATES)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    code, field = await _plan_to_template(pid, await api_body(request))
    if code == "save_err":
        return msg_json(False, code, status=500)
    return await _card_reply(request, pid, code, field)


@router.post("/api/patients/{pid}/plan/{item_id}/delete")
async def api_patient_plan_del(request: Request, pid: int, item_id: int):
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    return await _card_reply(request, pid, await _plan_del(pid, item_id))


@router.post("/api/patients/{pid}/payments")
async def api_patient_pay(request: Request, pid: int):
    """{amount, method, note}: сумма строкой, минус — возврат."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    code = await _add_pay(pid, _s(body, "amount"), _s(body, "method") or "numerar",
                          _s(body, "note"))
    return await _card_reply(request, pid, code, "amount" if code == "bad_pay" else "")


@router.post("/api/patients/{pid}/payments/{pay_id}/delete")
async def api_patient_pay_del(request: Request, pid: int, pay_id: int):
    """Только директор (PERM_MONEY), как у формы: 403 no_access остальным."""
    if (deny := api_require(request, PERM_MONEY)) is not None:
        return deny
    if not (await db.get_patient(pid)):
        return msg_json(False, status=404)
    return await _card_reply(request, pid,
                             "pay_del" if await db.delete_payment(pay_id, pid) else "pay_gone")


@router.post("/api/patients/{pid}/documents")
async def api_patient_doc_upload(request: Request, pid: int, file: UploadFile = File(...)):
    """multipart: file + category. Тот же _store_doc, что у формы."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    form = await request.form()
    code = await _store_doc(pid, file, str(form.get("category") or "alt"))
    return await _card_reply(request, pid, code, "file" if code == "bad_doc" else "")


@router.post("/api/patients/{pid}/forms/{key}/sign")
async def api_patient_form_sign(request: Request, pid: int, key: str):
    """Подпись бланка на экране; права — как у «Încarcă semnat», и из сети (планшет у кресла); без PDF — 503."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    if key not in forms.SIGNABLE:
        return msg_json(False, status=404)
    body = await api_body(request)
    code, field, sign = psign.parse(key, body)
    if code:
        return _reply(code, field=field)
    code = psign.precheck(key, await db.plan_items(pid), await db.anamneza(pid))
    if code:
        return _reply(code)
    try:
        data = await psign.make_pdf(p, key, _doc_lang(p, _s(body, "lang")), sign)
    except pdf.PdfError as e:
        return msg_json(False, e.code, status=503)
    cat = forms.form(key)[4]
    code = await _store_bytes(pid, psign.file_name(key, p), data, "application/pdf", cat)
    if code != "ok_doc":
        return _reply(code)
    await db.log_event(pid, "sign", psign.event_text(key, sign, psign.sha256(data)))
    # ответ «marketing» листа 195 — в фишу: DA/NU с экрана ставит отметку,
    # без ответа (None) отметка прежняя
    mkt = (sign.get("consents") or {}).get("mkt") if key == "acord195" else None
    if isinstance(mkt, bool):
        if await db.set_mkt(pid, mkt, "ecran"):
            await db.log_event(pid, "mkt", db.MKT_EVENT[(mkt, "ecran")])
        p = await db.get_patient(pid) or p       # ответ несёт фишу уже с отметкой
    docs = await db.documents(pid)
    doc = next((d for d in docs if d["category"] == cat), None)
    out = await _card(pid, p, views=_views(request), log_view=False)
    out["doc"] = _doc_row(doc) if doc else None
    return _reply("ok_sign", data=out)


@router.post("/api/patients/{pid}/documents/{doc_id}/delete")
async def api_patient_doc_del(request: Request, pid: int, doc_id: int):
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    return await _card_reply(request, pid, "" if await _drop_doc(pid, doc_id) else "doc_gone")


# ---------- сканер: лист со сканера сразу в фишу ----------

@router.get("/api/scan/status")
async def api_scan_status(request: Request):
    """{ok, name}: есть ли сканер у ПК с программой. Ответ кэшируется в
    модуле на минуту — PowerShell холодный (секунда-две), а вкладку открывают часто."""
    if (deny := api_guard(request)) is not None:
        return deny
    return msg_json(True, data=await asyncio.to_thread(pscan.status))


@router.post("/api/patients/{pid}/scan/page")
async def api_scan_page(request: Request, pid: int):
    """Лист со сканера в сессию пациента; скан — в потоке, иначе на 10–30 с замер бы журнал у всех мест."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    try:
        data, dpi = await asyncio.to_thread(pscan.acquire)
        deny, p = await _writable(pid)       # лист шёл до полминуты: фишу могли обезличить
        if deny is not None:
            return deny
        previews = await asyncio.to_thread(pscan.add_page, pid, data, dpi)
    except pscan.ScanError as e:
        return msg_json(False, e.code, status=409 if e.code == "scan_none" else 503)
    return msg_json(True, data={"pages": len(previews), "previews": previews})


@router.post("/api/patients/{pid}/scan/cancel")
async def api_scan_cancel(request: Request, pid: int):
    if (deny := api_guard(request)) is not None:
        return deny
    pscan.cancel(pid)
    return msg_json(True, data={"pages": 0})


@router.post("/api/patients/{pid}/scan/finish")
async def api_scan_finish(request: Request, pid: int):
    """{category, title}: страницы сессии → один PDF в документы пациента, с
    именем «<бланк> — <пациент> — <дата>.pdf», и свежая фиша в ответе."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    category = _s(body, "category") or "alt"
    if category not in pcard.DOC_CATEGORIES:
        category = "alt"
    try:
        pdf = await asyncio.to_thread(pscan.finish, pid)
    except Exception:                          # noqa: BLE001 — Pillow не собрал
        pscan.cancel(pid)
        return msg_json(False, "scan_err", status=503)
    if pdf is None:
        return msg_json(False, "scan_empty", status=409)
    title = _s(body, "title").strip()[:60] or pcard.DOC_CATEGORIES[category].split(" — ")[0]
    stamp = datetime.now(eng.TZ).strftime("%d.%m.%Y")
    name = re.sub(r'[\\/:*?"<>|]+', " ", f"{title} - {p['name'] or pid} - {stamp}").strip()
    code = await _store_bytes(pid, f"{name}.pdf", pdf, "application/pdf", category)
    return await _card_reply(request, pid, "ok_scan" if code == "ok_doc" else code,
                             "file" if code == "bad_doc" else "")


@router.post("/api/documents/{doc_id}/open")
async def api_doc_open(request: Request, doc_id: int):
    """Открыть файл программой этого ПК; ответ всегда 200, `opened: false` с причиной велит клиенту скачать."""
    if (deny := api_guard(request)) is not None:
        return deny
    err = await _open_doc(request, doc_id)
    return msg_json(True, data={"opened": not err, "reason": err})


@router.get("/api/patients/{pid}/slots")
async def api_patient_slots(request: Request, pid: int, date: str = "",
                            doctor: str = "", service: str = ""):
    """Свободные старты у врача на дату — одна правда о занятости (`eng.free_starts`)."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    return msg_json(True, data={"slots": await _free_slots(date, doctor, service)})


@router.post("/api/patients/{pid}/appoint")
async def api_patient_appoint(request: Request, pid: int):
    """{date, time, doctor, service}. Кривые данные и не влезающий в часы
    клиники визит — 422; выключенный врач, прошедший час, дубль у пациента и
    занятый у врача слот — 409. Коды те же, что у формы."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    # к чужому врачу из фиши не записать — та же дверь, что у окна записи журнала
    if (deny := api_own_doctor(_s(body, "doctor"))) is not None:
        return deny
    code = await _appoint(pid, _s(body, "date"), _s(body, "time"),
                          _s(body, "doctor"), _s(body, "service"))
    return await _card_reply(request, pid, code, "time" if code in ("bad", "outside")
                             else "service" if code == "svc_not_agenda" else "")


# ======================= дневник визита =======================

async def _visit_erased(a: dict) -> bool:
    return db.is_erased(await db.get_patient(a["patient_id"]))


def _visit_payload(a: dict, rec: dict | None, items: list, back: str, erased: bool = False) -> dict:
    """Страница «Consultație» данными: визит, запись (или её нет), можно ли
    писать, графы и шаблоны (тексты сервера), позиции плана — выполненные
    на этом визите и открытые для отметки (только активные: отказ в списке
    галочек не показывается, см. visit.py)."""
    status = a.get("status") or ""
    editable = status not in pvisit.NO_FORM_STATUSES and not erased
    return {
        "appt": {"id": a["id"], "when": _when(a["starts_at"]), "patient_id": a["patient_id"],
                 "patient": a.get("name") or "", "service": a["service"] or "",
                 "doctor": a["doctor"] or "", "status": status,
                 "status_label": STATUS_LABEL.get(status, status),
                 "comment": a.get("comment") or "",
                 # шаблон дневника у услуги визита
                 "tpl": bool(vtpl.of(a.get("service_id") or ""))},
        "record": ({**{k: (rec.get(k) or "") for k in db.VISIT_FIELDS},
                    "created": _when(rec["created_at"]),
                    "updated": _when(rec["updated_at"]) if rec.get("updated_at") else "",
                    "author": rec.get("author") or ""} if rec else None),
        "editable": editable,
        "note": "" if editable else msg_text("pat_erased") if erased else pvisit.READONLY_NOTE,
        "fields": pvisit.fields(),
        "templates": pvisit.templates(),
        "plan": {
            "linked": [{"id": it["id"], "text": pvisit.item_text(it)}
                       for it in items if it.get("appointment_id") == a["id"]],
            # цена — числом: отметка финализирует, и цена входит в сольд;
            # экран спрашивает об этом так же, как «Finalizează» плана
            "open": [{"id": it["id"], "text": pvisit.item_text(it),
                      "in_lucru": it["status"] == "in_lucru",
                      "price": it["price_mdl"] or 0,
                      # у услуги позиции (по подписи прайса) есть шаблон дневника
                      "tpl": bool(vtpl.of(vtpl.match_service(it["procedure"])))}
                     for it in items if it["status"] in db.PLAN_ACTIVE],
        },
        "back": back,
    }


@router.get("/api/visits/{aid}")
async def api_visit(request: Request, aid: int, back: str = ""):
    """Дневник визита. 404 — визита нет или это заметка без пациента."""
    if (deny := api_guard(request)) is not None:
        return deny
    ctx = await _visit_ctx(aid)
    if ctx is None:
        return msg_json(False, status=404)
    a, rec, items = ctx
    return msg_json(True, data=_visit_payload(a, rec, items, _visit_back(back, a["patient_id"]),
                                              await _visit_erased(a)))


@router.get("/api/visits/{aid}/template")
async def api_visit_template(request: Request, aid: int, done: str = ""):
    """«Din șablon»: тексты шаблонов услуги визита и отмеченных активных позиций пациента; ничего не пишет."""
    if (deny := api_guard(request)) is not None:
        return deny
    ctx = await _visit_ctx(aid)
    if ctx is None:
        return msg_json(False, status=404)
    a, _rec, items = ctx
    ids = {x for x in done.split(",") if x.strip()}
    marked = [it for it in items
              if str(it["id"]) in ids and it["status"] in db.PLAN_ACTIVE]
    day = _when(a["starts_at"])[:10]
    return msg_json(True, data={"values": vtpl.compose(a.get("service_id") or "", marked, day)})


@router.post("/api/visits/{aid}")
async def api_visit_save(request: Request, aid: int):
    """Графы, `was` — их прежние значения, `done: [id…]`, `back`; отменённому визиту — 409, пустой записи — 422."""
    if (deny := api_guard(request)) is not None:
        return deny
    ctx = await _visit_ctx(aid)
    if ctx is None:
        return msg_json(False, status=404)
    a, rec, _items = ctx
    if await _visit_erased(a):
        return msg_json(False, "pat_erased", status=409)
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_visit", status=422)
    raw = body.get("done")
    done = [str(x) for x in raw] if isinstance(raw, list) else []
    fields, stale = pcard.touched({k: _s(body, k) for k in db.VISIT_FIELDS}, body.get("was"),
                                  {k: (rec or {}).get(k) or "" for k in db.VISIT_FIELDS})
    if stale and a["status"] not in pvisit.NO_FORM_STATUSES:
        return _stale(stale, {f["id"]: f["label"] for f in pvisit.fields()})
    code = await _save_visit(aid, a, fields, done)
    if code == "bad_vst":
        return msg_json(False, code, status=409)
    if code == "bad_visit":
        return msg_json(False, code, status=422)
    a, rec, items = await _visit_ctx(aid)
    return msg_json(True, code, data=_visit_payload(
        a, rec, items, _visit_back(_s(body, "back"), a["patient_id"])))


# ======================= одонтограмма =======================
# геометрия и клинические правила — сервера (odontogram.model); удача действия отдаёт свежую модель целиком

async def _odontogram(pid: int, p: dict) -> dict:
    tmap = await db.teeth_map(pid)
    tooth_acts = await db.tooth_activity(pid)
    punti = await db.bridges(pid)
    # план зуба — те же строки и порядок, что у плана фиши; не открытием фиши: её GET пишет
    # «Fișa deschisă» в журнал доступа (закон 195), а GET одонтограммы — нет
    today = datetime.now(eng.TZ).date()
    plan = [_plan_item(it, today) for it in pcard.plan_view(await db.plan_items(pid))["items"]]
    m = podo.model(tmap, tooth_acts, punti, plan=plan)
    m["patient"] = {"id": pid, "name": p["name"] or "",
                    "primary_doctor": p.get("primary_doctor") or ""}
    m["doctors"] = list(eng.DOCTORS.values())
    m["services"] = _plan_options()
    # последний замер пародонта по зубам — тот же осмотр, что печатается в 043/e
    # (`perio_last` пропускает пустые листы)
    exam, prows = await db.perio_last(pid)
    m["perio"] = pperio.tooth_lines(exam, prows)
    # тот же осмотр числами — слой пародонта в 3D: край по рецессии,
    # полоса кармана, кровоточивость, таблица точек в инспекторе
    m["perio_layer"] = pperio.layer(exam, prows)
    # прошлые визиты для «Compară»: выбор — экрана, разница — своим GET
    m["visits"] = podo.compare_visits(await db.patient_appointments(pid, 1000), today,
                                      await db.teeth_hist_since())
    m["ocluzie"] = _odo_ocluzie(await db.ocluzie(pid))
    return m


def _odo_ocluzie(rec: dict | None) -> dict:
    """Прикус для 3D — поля и строка, как у фиши; `recorded` — есть что показать (не `filled`: «запись есть»)."""
    v = pcard.ocluzie_view(rec)
    f = v["fields"]
    return {"recorded": not poccl.is_empty(rec), "fields": f, "summary": v["summary"],
            "teeth": {k: poccl.teeth_of(f.get(k)) for k in ("incrucisata", "deschisa")}}


async def _odo_reply(pid: int, code: str, *, ok: set, field: str = "",
                     conflict: set = frozenset(), card_for: Request | None = None):
    """Удача — свежая модель. `card_for` — запрос, просивший рядом с ней и
    фишу: она едет в режиме ЕГО ленты и без записи о просмотре, как у
    `_card_reply`."""
    if code not in ok:
        return msg_json(False, code, field=field, status=409 if code in conflict | {"pat_erased"} else 422)
    p = await db.get_patient(pid)
    if not p:
        return msg_json(False, status=404)
    data = await _odontogram(pid, p)
    if card_for is not None:
        data["card"] = await _card(pid, p, views=_views(card_for), log_view=False)
    return msg_json(True, code, data=data)


@router.get("/api/patients/{pid}/odontogram")
async def api_odontogram(request: Request, pid: int):
    """Одонтограмма данными: зубы с рисунками обоих видов (цели поверхностей
    внутри), история, дуги, мосты, легенда, словари."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    return msg_json(True, data=await _odontogram(pid, p))


@router.post("/api/patients/{pid}/teeth/{tooth}")
async def api_tooth_save(request: Request, pid: int, tooth: int):
    """Запись зуба; `?card=1` — рядом свежая фиша: её GET — открытие, и запись писала бы ложное «Fișa deschisă»."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_card", field="state", status=422)
    code = await _save_tooth(pid, tooth, _s(body, "state"), _s(body, "note"),
                             _s(body, "doctor"), **_tooth_body(body))
    return await _odo_reply(pid, code, ok={"ok_card"}, field="state" if code == "bad_card" else "",
                            card_for=request if request.query_params.get("card") == "1" else None)


def _tooth_body(body: dict) -> dict:
    """Поверхности, отметки и `state0` зуба из тела — один разбор на три пути; нет поля — «не сообщали», не «пусто»."""
    raw = body.get("surfaces")
    sf, sfmap = None, None
    if isinstance(raw, dict):
        sfmap = _sf_map(raw)
    elif isinstance(raw, (list, str)):
        sf = _sf_letters(raw)
    marks = body.get("marks")
    st0 = body.get("state0")
    return {"sf": sf, "sfmap": sfmap, "state0": str(st0) if isinstance(st0, str) else None,
            "marks": [str(x) for x in marks] if isinstance(marks, list) else None}


def _tooth_base(raw) -> dict | None:
    """`base` зуба из тела записи пачкой — каким экран ПОКАЗАЛ зуб, когда начал
    правку; поля — как у `teeth_svg.tooth_fields` (сверяет `db.set_teeth`)."""
    if not isinstance(raw, dict):
        return None
    sfst = raw.get("sfst")
    marks = raw.get("marks")
    if not isinstance(sfst, dict) or not isinstance(marks, list):
        return None
    return {"state": _s(raw, "state"), "sfst": _sf_map(sfst), "marks": [str(x) for x in marks],
            "doctor": _s(raw, "doctor"), "note": _s(raw, "note")}


_TEETH_MAX = 52   # все постоянные и молочные — больше зубов у пациента нет


def _teeth_items(body: dict | None, *, base: bool) -> tuple[list | None, str]:
    """Зубы пачки из тела `{teeth: [{n, state, …}]}` — по правилу записи зуба
    (`_tooth_args`). (None, поле) — пачка негодна целиком: номер зуба
    виновника или «teeth», если негодна сама пачка (пусто, повтор, сверх
    `_TEETH_MAX`). `base` — требовать ли у каждого зуба `base`."""
    raw = (body or {}).get("teeth")
    if not isinstance(raw, list) or not raw or len(raw) > _TEETH_MAX:
        return None, "teeth"
    items, seen = [], set()
    for it in raw:
        if not isinstance(it, dict):
            return None, "teeth"
        n = it.get("n")
        if not isinstance(n, int) or isinstance(n, bool) or n in seen:
            return None, "teeth"
        seen.add(n)
        a = _tooth_args(n, _s(it, "state"), _s(it, "note"), _s(it, "doctor"), **_tooth_body(it))
        b = _tooth_base(it.get("base")) if base else None
        if a is None or (base and b is None):
            return None, str(n)
        items.append({**a, "base": b} if base else a)
    return items, ""


@router.post("/api/patients/{pid}/teeth")
async def api_teeth_save(request: Request, pid: int):
    """«Salvează tot»: черновики зубов одной записью, всё или ничего; зуб правили с тех пор (`base`) — 409."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    items, bad = _teeth_items(await api_body(request), base=True)
    if items is None:
        return msg_json(False, "bad_card", field=bad, status=422)
    n = await db.set_teeth(pid, items)
    if n == "erased":
        return msg_json(False, "pat_erased", status=409)
    if n is not None:
        return msg_json(False, "odo_conflict", field=str(n), status=409,
                        text=msg_text("odo_conflict").format(n=n))
    return await _odo_reply(pid, "ok_card", ok={"ok_card"},
                            card_for=request if request.query_params.get("card") == "1" else None)


@router.post("/api/patients/{pid}/odontogram/preview")
async def api_odontogram_preview(request: Request, pid: int):
    """Черновик зубов рисунком до записи — тем же построителем, что модель; ничего не пишет."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    items, bad = _teeth_items(await api_body(request), base=False)
    if items is None:
        return msg_json(False, "bad_card", field=bad, status=422)
    tmap = await db.preview_teeth(pid, items)
    return msg_json(True, data={"teeth": podo.preview(tmap, await db.bridges(pid),
                                                      [it["tooth"] for it in items])})


@router.get("/api/patients/{pid}/odontogram/compare")
async def api_odontogram_compare(request: Request, pid: int):
    """«Compară» с визитом `?visit=ID`: разница с концом его дня; нет истории — строки летописи; ничего не пишет."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    raw = request.query_params.get("visit", "")
    aid = int(raw) if raw.isdecimal() else -1
    since = await db.teeth_hist_since()
    today = datetime.now(eng.TZ).date()
    v = next((x for x in await db.patient_appointments(pid, 1000) if x["id"] == aid), None)
    picked = podo.compare_visits([v], today, since) if v else []
    if not picked:
        return msg_json(False, status=404)
    out = {"visit": picked[0], "known": picked[0]["known"],
           "since": since.astimezone(eng.TZ).strftime("%d.%m.%Y") if since else "",
           "changes": [], "teeth": {}, "bridges": [], "milk_open": False, "records": []}
    cut = podo.visit_cutoff(v["starts_at"])
    if out["known"]:
        out.update(podo.compare(await db.teeth_map(pid), await db.bridges(pid),
                                await db.teeth_map_at(pid, cut), await db.bridges_at(pid, cut)))
    else:
        # истории на ту дату нет: дословно, что записывали ПОСЛЕ дня визита
        out["records"] = podo.records_after(await db.tooth_records_since(pid, cut))
    return msg_json(True, data=out)


@router.post("/api/patients/{pid}/bridges")
async def api_bridge_add(request: Request, pid: int):
    """{teeth: [[47,'stalp'],[46,'corp'],…], material, material_alt, doctor}.
    Порядок и правила дуги — bridge_norm (422 bad_punte); зуб уже в другом
    мосту — 409 dup_punte."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    raw = (body or {}).get("teeth")
    teeth = raw if isinstance(raw, list) else []
    code = await _add_bridge(pid, teeth, _s(body, "material"), _s(body, "material_alt"),
                             _s(body, "doctor"))
    return await _odo_reply(pid, code, ok={"ok_punte"}, field="teeth" if code == "bad_punte" else "",
                            conflict={"dup_punte"})


@router.post("/api/patients/{pid}/bridges/{bid}/delete")
async def api_bridge_del(request: Request, pid: int, bid: int):
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    code = await _del_bridge(pid, bid)
    if code != "ok_punte_del":
        return msg_json(False, status=404)
    return msg_json(True, code, data=await _odontogram(pid, p))


# ======================= пародонтограмма =======================

# единица — датированный осмотр (адрес несёт `?exam=`); сводку сохранённого считает сервер — она уходит
# в печать и 043/e, счёт клиента — только для черновика под диктовку


def _tok(value) -> str:
    """Значение в проволочный вид: нечисловое и отрицательное — «x», «не измеряли»; не обрезка: 99 мм — опечатка."""
    if isinstance(value, bool):
        return "x"
    if isinstance(value, int):
        return str(value) if value >= 0 else "x"
    if isinstance(value, str):
        t = value.strip()
        return t if t.isdecimal() else "x"
    return "x"


def _perio_rows(raw) -> list:
    """{"16": {pd, rec, bop, mob, furc}} → строки зубов единственным разбором (`tsvg.parse_perio`), не упаковкой."""
    if not isinstance(raw, dict):
        return []
    parts, sent = [], []
    for num, row in raw.items():
        if not str(num).strip().isdecimal() or not isinstance(row, dict):
            continue
        if not PERIO_ROW_KEYS <= row.keys():
            # строка зуба — единица: недостающее поле стало бы нулями и стёрло бы показания нетронутого
            # зуба, а «не сообщали» здесь не ответить — в базе строка перезаписывается целиком
            raise ValueError(f"tooth {num}: строка зуба неполная")
        bop = row.get("bop")
        if isinstance(bop, list):
            bop = "".join("1" if x else "0" for x in bop)
        # разделители проволочного вида внутри значения сломали бы строку
        # раньше разбора — гасим их нулём, остальное решает _perio_flags
        bop = "".join("0" if ch in ";/:," else ch for ch in str(bop or ""))[:6]

        def mm(key: str) -> str:
            src = row.get(key)
            return ",".join(_tok(x) for x in (src if isinstance(src, list) else [])[:6])

        sent.append(int(str(num).strip()))
        parts.append(f"{int(str(num).strip())}:{mm('pd')}/{mm('rec')}/{bop}"
                     f"/{_tok(row.get('mob'))}/{_tok(row.get('furc'))}")
    rows = tsvg.parse_perio(";".join(parts))
    got = {r["tooth"]: r for r in rows}
    for n in sent:
        if n not in pperio.PERIO_TEETH:
            continue          # молочные и чужие номера на лист не попадают
        r = got.get(n)
        if r is None or not (any(r["pd"]) or any(r["rec"]) or "1" in r["bop"]
                             or r["mob"] or r["furc"]):
            # строка без единого показания (дробные мм, слова, null) — отказ, не удаление: иначе `3.5`
            # снесло бы измеренный зуб с ответом 200; «стереть» — зуб в `covers` без строки
            raise ValueError(f"tooth {n}: ни одного показания")
    return rows


PERIO_ROW_KEYS = frozenset({"pd", "rec", "bop", "mob", "furc"})


def _perio_covers(raw) -> set:
    """Зубы, о которых запись сообщает (тронутые на экране); поля нет — не стирается ничего."""
    if not isinstance(raw, list):
        return set()
    out = set()
    for x in raw:
        if isinstance(x, bool):
            continue
        if isinstance(x, int):
            out.add(x)
        # и строкой, как в `teeth`: строгость только здесь молча съела бы «стереть»
        elif isinstance(x, str) and x.strip().isdecimal() and len(x.strip()) <= 3:
            out.add(int(x.strip()))
    return out & set(pperio.PERIO_TEETH)


def _perio_field(body: dict | None, key: str) -> str | None:
    """None — поля не было («не сообщали»), строка — значение."""
    v = (body or {}).get(key)
    return v if isinstance(v, str) else None


async def _perio_model(pid: int, p: dict, want: str) -> dict:
    exams, cur = await _perio_ctx(pid, want)
    rows = await db.perio_rows(cur["id"]) if cur else []
    tmap = await db.teeth_map(pid)
    return pperio.model(p, exams, cur, rows, tmap, _perio_absent(tmap),
                        list(eng.DOCTORS.values()))


@router.get("/api/patients/{pid}/perio")
async def api_perio(request: Request, pid: int, exam: str = ""):
    """Осмотры пациента и измерения выбранного (по умолчанию свежего); GET ничего не создаёт: пусто — `exam: null`."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    return msg_json(True, data=await _perio_model(pid, p, exam))


@router.post("/api/patients/{pid}/perio/exams")
async def api_perio_new(request: Request, pid: int):
    """Новый (пустой) осмотр. Летопись пишется при сохранении измерений."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    eid = await db.perio_new(pid)
    return msg_json(True, "ok_perio_new", data=await _perio_model(pid, p, str(eid)))


@router.post("/api/patients/{pid}/perio/{eid}")
async def api_perio_save(request: Request, pid: int, eid: int):
    """{teeth: {"16": {pd, rec, bop, mob, furc}}, covers, rev, doctor, note}; чужой осмотр — 404, удача — свежая карта."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _writable(pid)
    if deny is not None:
        return deny
    body = await api_body(request)
    if body is None:
        return msg_json(False, "bad_perio", field="teeth", status=422)
    try:
        rows = _perio_rows(body.get("teeth"))
    except ValueError:
        return msg_json(False, "bad_perio", field="teeth", status=422)
    code = await _save_perio(pid, str(eid), rows,
                             _perio_covers(body.get("covers")),
                             _perio_field(body, "doctor"),
                             _perio_field(body, "note"),
                             _perio_field(body, "rev") or "")
    if not code.startswith("ok"):
        return msg_json(False, code, status=409 if code == "pat_erased" else 404)
    return msg_json(True, code, data=await _perio_model(pid, p, str(eid)))


@router.post("/api/patients/{pid}/perio/{eid}/delete")
async def api_perio_del(request: Request, pid: int, eid: int):
    """Снять ПУСТОЙ осмотр (двойной клик по «Examen nou»). С измерениями —
    409: медицинскую запись правят, а не заставляют исчезнуть."""
    if (deny := api_guard(request)) is not None:
        return deny
    deny, p = await _owned(pid)
    if deny is not None:
        return deny
    code = await _perio_del(pid, eid)
    if code == "bad_perio":
        return msg_json(False, code, status=404)
    if code != "ok_perio_del":
        return msg_json(False, code, status=409)
    return msg_json(True, code, data=await _perio_model(pid, p, ""))
