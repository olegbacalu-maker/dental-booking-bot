"""Модель фиши: расчёты над строками базы для JSON API и печатных листов; считает, не рисует — тексты сырые."""
from __future__ import annotations

from datetime import date, datetime

from ... import db
from ... import engine as eng
from ...core.layout import LIVE_STATUSES, _age
from ...core.risks import ALERT_ICON, ALERT_TONE  # noqa: F401 — api.py берёт pcard.ALERT_ICON
from . import anamneza as panam
from . import ocluzie as poccl

# ---------- словари фиши (в routes.py — псевдонимы) ----------

# Переходы направленные, не по кругу: из финала — только «Redeschide» в работу. Отказ — боковой выход (ст.13(5)
# Legea 263/2005: остаётся в медзаписи), из «Finalizat» его нет, назад — только в «Planificat», новым решением.
PLAN_EDGES = {("planificat", "in_lucru"), ("in_lucru", "finalizat"),
              ("finalizat", "in_lucru"),
              ("planificat", "refuzat"), ("in_lucru", "refuzat"),
              ("refuzat", "planificat")}

# переход, у которого причина ОБЯЗАТЕЛЬНА: «отказался» без «от чего именно
# предупредили» — это не запись по ст.13(5), а пустая отметка
PLAN_NEEDS_MOTIV = ("refuzat",)

PLAN_LABEL = {"planificat": "Planificat", "in_lucru": "În lucru",
              "finalizat": "Finalizat", "refuzat": "Refuzat"}

# Кнопка «следующий шаг» у позиции — ОДНА на статус, и это ребро из
# PLAN_EDGES (Începe / Finalizează / Redeschide / Reia). Отказ — боковой
# выход, он есть только у незакрытых; удалять можно только нетронутое
# (см. routes._plan_del).
PLAN_NEXT = {"planificat": "in_lucru", "in_lucru": "finalizat",
             "finalizat": "in_lucru", "refuzat": "planificat"}
PLAN_REFUSABLE = ("planificat", "in_lucru")
# Править позицию можно, только пока её не начали: с «Începe» она медзапись,
# и удалить её тоже уже нельзя (routes._plan_del). Перечень один — у базы, там
# же он стоит условием записи.
PLAN_EDITABLE = db.PLAN_EDITABLE


def plan_edit_text(old: dict, new: dict) -> str:
    """Строка летописи правки позиции: что было и что стало, по каждому
    изменённому полю. `old` — позиция из базы, `new` — те же поля после правки.
    Короткие поля идут первыми, новая процедура — последней: строку летописи
    режет общий потолок, и под нож попадает хвост названия, а не цена."""
    def due(v) -> str:
        try:
            return date.fromisoformat(str(v or "")[:10]).strftime("%d.%m.%Y")
        except ValueError:
            return "—"

    def val(v) -> str:
        return str(v) if v not in (None, "") else "—"

    def mdl(v) -> str:
        return f"{v} MDL" if v is not None else "—"

    parts = []
    if old["tooth"] != new["tooth"]:
        parts.append(f"dinte {val(old['tooth'])} › {val(new['tooth'])}")
    if old["price_mdl"] != new["price_mdl"]:
        parts.append(f"preț {mdl(old['price_mdl'])} › {mdl(new['price_mdl'])}")
    if (old["due_date"] or "") != (new["due_date"] or ""):
        parts.append(f"termen {due(old['due_date'])} › {due(new['due_date'])}")
    if (old["doctor"] or "") != (new["doctor"] or ""):
        parts.append(f"medic {val(old['doctor'])} › {val(new['doctor'])}")
    if old["procedure"] != new["procedure"]:
        parts.append(f"procedură › {new['procedure']}")
    same_tooth = old["tooth"] if old["tooth"] == new["tooth"] else None
    head = f"Plan: {old['procedure']}" + (f" (dinte {same_tooth})" if same_tooth else "")
    return f"{head} — modificat: " + "; ".join(parts)

# какие статусы показывает каждая вкладка плана — ОДИН словарь на сервер и
# на браузер; пока правило жило выражением «не finalizat», отказ попадал в
# «Active» молча
TAB_STATES = {"act": db.PLAN_ACTIVE, "finalizat": ("finalizat",),
              "refuzat": ("refuzat",)}

# «— semnat» — подписанные экземпляры бланков программы: отметки «подписан» в базе нет, подпись — это скан;
# «acord» — общая категория для чужих бумаг.
DOC_CATEGORIES = {"radiografie": "Radiografie",
                  "acord195": "Informare și acord (195) — semnat",
                  "acord_plan": "Acord informat la plan — semnat",
                  "deviz": "Deviz — semnat",
                  "chestionar": "Chestionar anamneză — semnat",
                  "fisa043": "Fișa 043/e — semnată",
                  "acord": "Acord / contract", "trimitere": "Trimitere",
                  "alt": "Alt document"}
MAX_DOC_MB = 25

# Ключ → (заголовок, адрес листа, вид события печати, категория скана). Вид события — тот, что пишет маршрут листа:
# у опросника не `anamneza` — так пишется и его сохранение, «tipărit» показал бы дату заполнения.
FORMS = (
    ("acord195", "Informare și acord (Legea 195)", "acord", "acord", "acord195"),
    ("acord_plan", "Acord informat la planul de tratament", "plan-acord", "plan_acord", "acord_plan"),
    ("deviz", "Deviz — plan de tratament", "deviz", "deviz", "deviz"),
    ("chestionar", "Chestionar anamneză", "anamneza/print", "anamneza_print", "chestionar"),
    ("fisa043", "Fișa 043/e", "fisa043", "fisa043", "fisa043"),
)
FORM_KINDS = tuple(f[3] for f in FORMS)
# бланки с подписью на экране (`sign.py`) — все с «Încarcă semnat»;
# 043/e нет (лист живёт ручкой после печати)
SIGNABLE = ("acord195", "acord_plan", "deviz", "chestionar")
# бланки, которые покрывают АКТИВНЫЕ позиции плана: подписывать их есть что
# только при активных, и подпись устаревает от позиции, появившейся позже
PLAN_FORMS = ("acord_plan", "deviz")


def can_sign(key: str, plan: list, anam: dict | None) -> bool:
    """Есть ли что подписывать на экране (без вопроса «есть ли PDF»):
    согласие к плану — только при активных позициях (согласие дают ДО, и
    пустое ни на что не соглашается), анкета — только введённая в фишу (лист
    несёт ответы ИЗ ФИШИ, пустой подписывать нечем)."""
    if key in PLAN_FORMS:
        return any(it["status"] in db.PLAN_ACTIVE for it in plan)
    if key == "chestionar":
        return bool(anam)
    return key in SIGNABLE

# растр, безопасный inline (превью в фише); SVG и HTML нельзя: файл с того же origin, показанный inline, —
# чужой скрипт в нашем журнале
INLINE_MIME = {"image/png", "image/jpeg", "image/webp", "image/gif"}
# PDF смотрим внутри программы (в WebView2 свой просмотрщик), но множество
# отдельное: миниатюры и <img> остаются только у растра.
PDF_MIME = {"application/pdf"}

# отказ сохранения профиля ПОКАЗЫВАЕТ виноватое поле: форма раскрыта, поле
# красное. Баннер «Date invalide» без этого заставлял искать ошибку перебором
BAD_FIELD = {"bad_card": "name", "bad_bd": "birth_date", "bad_idnp": "idnp"}

# Значки и тона atenționări — в core/risks: их берёт и журнал, у карточки визита дня врача.
DOC_ICON = {"radiografie": "xray", "acord": "note", "trimitere": "mail", "alt": "file",
            "acord195": "clipboard", "acord_plan": "clipboard", "deviz": "clipboard",
            "chestionar": "note",
            "fisa043": "print"}
PAY_ICON = {"numerar": "cash", "card": "card", "transfer": "bank"}
ACT_ICON = {"appt_new": "cal", "appt_status": "check", "appt_cancel": "ban",
            "tooth": "tooth", "plan_add": "plus", "plan_status": "refresh",
            "plan_del": "minus", "plan_edit": "pen", "doc_add": "clip", "doc_del": "trash",
            "alert_add": "sos", "alert_del": "trash", "profile": "pen", "archive": "box",
            "created": "plus", "import_fill": "pen",
            # выдача копии данных — событие, о котором спросят на проверке;
            # в общей ленте оно обязано быть заметным, а не точкой по умолчанию
            "export": "download", "acord": "clipboard", "plan_acord": "clipboard",
            "deviz": "print",
            "consult": "med", "fisa043": "print", "anamneza": "note",
            "anamneza_print": "print",
            # прикус — запись объективного осмотра
            "ocluzie": "tooth",
            # звонок-подтверждение с главной
            "call": "phone",
            # отметка обзвона «Rechemări»
            "recall": "refresh",
            # заказ в лабораторию и печать наряда — передача данных лаборатории
            "lab": "box", "lab_print": "print",
            # материал со склада, списанный на пациента (лот импланта)
            "stock": "box",
            # SMS-напоминание: ушло / доставлено / не дошло или не ушло;
            # отказ пациента от SMS — отметка фиши
            "sms": "chat", "sms_ok": "check", "sms_fail": "ban", "sms_off": "phone-off",
            # платёж — своим значком: точка у «Plată 2000 MDL» ничего не говорит
            "pay": "money", "pay_del": "minus",
            # копии картотеки: отказ копии — заметно; восстановление
            "backup_fail": "sos", "restore": "save",
            "view": "eye", "doc_view": "eye", "erase": "erase",
            # подпись бланка на экране: строка с отпечатком PDF
            "sign": "pen",
            # согласие на маркетинг: DA/NU с листа 195 — экран или бумага
            "mkt": "clipboard"}

# сколько строк летописи фиша показывает сразу; остальные — за кнопкой
ACT_SHOWN = 10
# сколько визитов рисует история в правой колонке
HIST_SHOWN = 8


# ---------- профиль ----------

def age_of(p: dict) -> int | None:
    """Возраст: по полной дате рождения, иначе по году (пациент из бота)."""
    if p.get("birth_date"):
        try:
            bd = date.fromisoformat(p["birth_date"])
            t = datetime.now(eng.TZ).date()
            return t.year - bd.year - ((t.month, t.day) < (bd.month, bd.day))
        except ValueError:
            pass
    return _age(p.get("birth_year"))


def money(n: int) -> str:
    """1200 → «1 200»: тысячи пробелом, как всюду в фише."""
    return f"{n:,}".replace(",", " ")


# ---------- план лечения ----------

def plan_key(it: dict) -> tuple:
    """Порядок осмысленный, а не «как добавляли»: работа сверху,
    запланированное по сроку, законченное свежим вперёд, отказы последними."""
    st = it["status"]
    if st == "in_lucru":
        return (0, 0.0, it["id"])
    if st == "planificat":
        return (1, str(it.get("due_date") or "9999-99-99"), it["id"])
    da = it.get("done_at")
    return (2 if st == "finalizat" else 3,
            -(da.timestamp() if hasattr(da, "timestamp") else 0.0),
            -it["id"])


def plan_view(plan: list) -> dict:
    """Сводка плана: позиции в порядке показа, счёт по статусам, вкладка по умолчанию, суммы и прогресс."""
    cnt = {k: sum(1 for it in plan if it["status"] == k)
           for k in ("planificat", "in_lucru", "finalizat", "refuzat")}
    n_act = cnt["planificat"] + cnt["in_lucru"]
    # без активных — первая непустая вкладка: иначе план из одних отказов открылся бы пустым
    default_tab = ("act" if n_act or not plan
                   else "finalizat" if cnt["finalizat"] else "refuzat")
    total = sum(it["price_mdl"] for it in plan
                if it["price_mdl"] and it["status"] in db.PLAN_ACTIVE)
    total_done = sum(it["price_mdl"] for it in plan
                     if it["price_mdl"] and it["status"] == "finalizat")
    # отказ — ни в суммах, ни в знаменателе: иначе план с одним отказом навсегда застрял бы на «66 % выполнено»
    n_track = len(plan) - cnt["refuzat"]
    return {
        "items": sorted(plan, key=plan_key),
        "cnt": cnt, "n_act": n_act, "default_tab": default_tab,
        "total": total, "total_done": total_done,
        "n_track": n_track,
        "pct_done": round(100 * cnt["finalizat"] / n_track) if n_track else 0,
    }


def due_view(due, status: str, today: date) -> tuple[str, bool]:
    """Срок позиции: («dd.mm.yyyy» | «—», просрочен ли). Просроченное
    незавершённое подсвечивается — иначе дата в таблице ничем не отличается
    от любой другой даты."""
    if not due:
        return "—", False
    try:
        d = date.fromisoformat(str(due)[:10])
    except ValueError:
        return "—", False
    return d.strftime("%d.%m.%Y"), status != "finalizat" and d < today


def done_view(it: dict) -> str:
    """Дата закрытия позиции (финал или отказ) в поясе клиники; пусто у
    открытой и у записи без даты."""
    da = it.get("done_at")
    if it["status"] in db.PLAN_CLOSED and hasattr(da, "astimezone"):
        return da.astimezone(eng.TZ).strftime("%d.%m.%Y")
    return ""


# ---------- визиты ----------

def visits_view(visits: list, now: datetime) -> dict:
    """Следующий (ближайший живой в будущем), последний (прошлый, не
    отменённый), живые (все, кроме отменённых) и число отменённых."""
    future = [v for v in visits if v["status"] in LIVE_STATUSES and v["starts_at"] > now]
    past = [v for v in visits if v["starts_at"] <= now and v["status"] != "cancelled"]
    live = [v for v in visits if v["status"] != "cancelled"]
    return {
        "next": min(future, key=lambda v: v["starts_at"]) if future else None,
        "last": max(past, key=lambda v: v["starts_at"]) if past else None,
        "live": live, "canc": len(visits) - len(live),
    }


def days_ago(lastv: dict | None, now: datetime) -> int | None:
    if not lastv:
        return None
    return (now.date() - lastv["starts_at"].astimezone(eng.TZ).date()).days


def consult_kind(v: dict, rec: dict | None, now: datetime) -> str:
    """Дневник приёма у строки истории: «rec» — заполнен (диагноз и ссылка),
    «invite» — состоявшийся пустой (приглашение заполнить), «» — будущие не
    зовём: писать «лечение» вперёд — ошибка данных."""
    if rec:
        return "rec"
    if (v["status"] in ("done", "arrived", "waiting")
            or (v["status"] == "confirmed" and v["starts_at"] <= now)):
        return "invite"
    return ""


def rec_diag(rec: dict | None) -> str:
    """Чем подписать ссылку на дневник: диагноз, иначе лечение, иначе жалобы."""
    if not rec:
        return ""
    return (rec["diagnostic"] or rec["tratament"] or rec["acuze"] or "").strip()


# ---------- документы ----------

def doc_view(mime: str | None) -> str:
    """Чем открывать файл: свой просмотрщик (растр, PDF) или программа
    Windows; всё чужое — «ext», и клик уводит в скачивание/программу Windows."""
    m = mime or ""
    return "img" if m in INLINE_MIME else "pdf" if m in PDF_MIME else "ext"


def doc_size(size: int) -> str:
    kb = (size or 0) // 1024
    return f"{kb} KB" if kb < 1024 else f"{kb / 1024:.1f} MB"


def _dmy(v) -> str:
    return v.astimezone(eng.TZ).strftime("%d.%m.%Y") if hasattr(v, "astimezone") else ""


def forms_view(last: dict, docs: list, plan: list, anam: dict | None,
               pdf_ok: bool = False) -> list[dict]:
    """Статусы бланков для вкладки «Documente» и полосы согласия в плане; скан с экрана — такой же документ."""
    def signed(cat: str) -> dict | None:
        # документы идут id DESC: первый подходящий и есть последний скан
        for d in docs:
            if d.get("category") == cat:
                return {"doc_id": d["id"], "when": _dmy(d.get("uploaded_at")),
                        "at": d.get("uploaded_at")}
        return None

    out = []
    active = [it for it in plan if it["status"] in db.PLAN_ACTIVE]
    for key, title, sheet, kind, cat in FORMS:
        s = signed(cat)
        f = {"key": key, "title": title, "sheet": sheet, "category": cat,
             "printed": _dmy(last.get(kind)),
             "signed": {"doc_id": s["doc_id"], "when": s["when"]} if s else None,
             "sign": bool(pdf_ok and key in SIGNABLE and can_sign(key, plan, anam))}
        if key in PLAN_FORMS:
            f["n_active"] = len(active)
            f["total"] = sum(it["price_mdl"] or 0 for it in active)
            # `>=`: даты в секундах, позиция той же секунды, что скан, — уже после подписи; правка позиции после
            # подписи — то же: лист называет зуб, процедуру и цену, какими они были
            f["stale"] = bool(s and any(
                hasattr(it.get(k), "astimezone") and it[k] >= s["at"]
                for it in active for k in ("created_at", "edited_at")))
        if key == "chestionar":
            f["filled"] = _dmy((anam.get("updated_at") or anam.get("created_at"))
                               if anam else None)
        out.append(f)
    return out


# ---------- анамнез ----------

def anamneza_view(anam: dict | None) -> dict:
    """Что фиша показывает над опросником: `state` none | ok | risk; `denies` — «ничем из списка не болею»."""
    flags = panam.keys(anam.get("flags")) if anam else set()
    marked = [v for k, v in panam.FLAGS["ro"].items() if k in flags]
    free = [(lab, (anam.get(k) or "").strip()) for k, lab, _ph in panam.TEXTS
            if anam and (anam.get(k) or "").strip()]
    # свободный текст — тоже риск: там чаще всего аллергия, и по одним галочкам вышло бы «fără riscuri» над ней
    n_risk = len(marked) + len(free)
    when = (anam.get("updated_at") or anam.get("created_at")) if anam else None
    return {
        "filled": bool(anam), "flags": flags, "marked": marked, "free": free,
        "n_risk": n_risk,
        "state": "none" if not anam else ("risk" if n_risk else "ok"),
        "denies": panam.NONE_KEY in flags,
        "when": when, "author": (anam.get("author") or "") if anam else "",
    }


def ocluzie_view(rec: dict | None) -> dict:
    """Прикус над формой: поля, строка 043/e, дата и автор; `filled` — запись есть, даже снятая до пустой."""
    fields = {k: ((rec.get(k) if rec else "") or "") for k in db.OCLUZIE_FIELDS}
    when = (rec.get("updated_at") or rec.get("created_at")) if rec else None
    return {"filled": bool(rec), "fields": fields,
            "summary": poccl.line(rec) if rec else "",
            "when": when, "author": (rec.get("author") or "") if rec else ""}


# ---------- шапка, деньги, летопись, запись ----------

def implants(tmap: dict) -> int:
    return sum(1 for t in tmap.values() if t["state"] in ("implant", "implant_fc"))


def debt_of(fin: dict) -> int:
    """Долг = завершённые позиции плана с ценой − платежи; минус — аванс.
    Долг видит и рецепция — ей его и взыскивать; сводные суммы по клинике
    остаются за директором (PERM_MONEY в статистике)."""
    return fin["charged"] - fin["paid"]


def sold_view(fin: dict) -> tuple[str, int] | None:
    """Плашка сальдо: («bad», долг) / («plus», аванс) / («ok», 0) при
    рассчитавшемся с начислениями / None, когда начислений не было."""
    debt = debt_of(fin)
    if debt > 0:
        return "bad", debt
    if debt < 0:
        return "plus", -debt
    if fin["charged"]:
        return "ok", 0
    return None


def pills(p: dict, alerts: list, debt: int, tmap: dict) -> list[dict]:
    """Бейджи шапки «кто перед врачом, одним взглядом» — из УЖЕ имеющихся
    данных: архив/активен, первые три предупреждения, страховка, долг или
    аванс, импланты. Текст сырой — экранирует тот, кто рисует."""
    out = []
    if p.get("archived"):
        out.append({"tone": "grey", "icon": "box", "text": "Arhivat"})
    else:
        out.append({"tone": "green", "icon": "check", "text": "Pacient activ"})
    for a in alerts[:3]:
        out.append({"tone": ALERT_TONE.get(a["kind"], "grey"),
                    "icon": ALERT_ICON.get(a["kind"], "info"),
                    "text": a["text"][:38]})
    if p.get("insurance"):
        out.append({"tone": "green", "icon": "shield", "text": p["insurance"][:28]})
    if debt > 0:
        out.append({"tone": "red", "icon": "money", "text": f"De achitat: {money(debt)} MDL"})
    elif debt < 0:
        out.append({"tone": "green", "icon": "money", "text": f"Avans: {money(-debt)} MDL"})
    n_impl = implants(tmap)
    if n_impl:
        out.append({"tone": "purple", "icon": "set",
                    "text": f"{n_impl} implant{'e' if n_impl > 1 else ''}"})
    return out


def todo_view(archived: bool, forms: list[dict], n_act: int, nextv: dict | None,
              sold: tuple[str, int] | None, recall_lines: list[dict]) -> list[dict]:
    """«De făcut» на Rezumat: что по пациенту ждёт человека. Только из того, что
    фиша уже посчитала (бланки, план, ближайший визит, сальдо, отзыв), — новых
    выборок нет, и строка не может разойтись с вкладкой, где её закрывают.
    Сервер отдаёт код и числа, слова и кнопку подбирает экран. Порядок: деньги
    (красное) первыми, потом согласие, запись, отзыв. Анамнеза здесь нет: о нём
    говорит плашка под шапкой на всех разделах. В архиве ждать нечего."""
    if archived:
        return []
    out: list[dict] = []
    if sold and sold[0] == "bad":
        out.append({"code": "debt", "tone": "bad", "amount": sold[1]})
    ap = next((f for f in forms if f["key"] == "acord_plan"), None)
    if ap and ap.get("n_active"):
        if ap.get("signed") is None:
            out.append({"code": "plan_unsigned", "tone": "warn", "n": ap["n_active"], "amount": ap["total"]})
        elif ap.get("stale"):
            out.append({"code": "plan_stale", "tone": "warn", "n": ap["n_active"], "amount": ap["total"]})
    if nextv is None:
        if n_act:
            out.append({"code": "no_next", "tone": "warn", "n": n_act})
        else:
            late = next((r for r in recall_lines if not r.get("stop") and r.get("late_days", 0) > 0), None)
            if late:
                out.append({"code": "recall_late", "tone": "warn", "service": late["service"],
                            "date": late["next"], "late": late.get("late", "")})
    return out


def who(actor: str | None) -> str:
    """Подпись события: с ролями это ИМЯ вошедшего; «recepție» осталось у
    событий, записанных до учёток, и у фоновых задач, где человека нет."""
    return "bot" if actor == "bot" else (actor or "recepție")


def appoint_view(p: dict, scope: str | None = None) -> dict:
    """Окно записи пациента: врачи по услуге, медик курант предвыбран; `scope` — врачу только он сам."""
    ok = (lambda dk: True) if scope is None else (lambda dk: dk == scope)
    prim = next((dk for dk, n in eng.ACTIVE_DOCTORS.items()
                 if n == (p.get("primary_doctor") or "")), "")
    return {
        "svc_docs": {k: [dk for dk, _n in eng.allowed_doc_items(k) if ok(dk)]
                     for k in eng.SERVICES if eng.in_agenda(k)},
        "prim": prim if ok(prim) else "",
    }
