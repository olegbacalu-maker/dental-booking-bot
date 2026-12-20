"""Слова и форматы, общие для экранов: статусы, предупреждения, дни недели, дата, контакты, часы."""
from __future__ import annotations

import re
from datetime import date, datetime

from .. import db
from .. import engine as eng


# адрес на домене сайта: Cloudflare пересылает его в рабочий ящик, и ящик меняется
# без правки установленных копий
FEEDBACK_EMAIL = "contact@dentpilot.md"
SUPPORT_PHONE = "+373 60 508 048"     # страница активации лицензии; менять вместе с сайтом
SITE_URL = "https://dentpilot.md"     # знак в уголке ведёт сюда — в системном браузере

# один диапазон часов на все выпадающие списки (часы клиники, обед, окно врача);
# 21:00 выше вечерних 19–20 — чтобы кабинет с поздним приёмом мог себя настроить
HOUR_MIN, HOUR_MAX = 7, 21

# Планы файла — cloud license.PLANS; письма, кабинет и push пробному говорят «perioada de probă», и программа тоже
LICENSE_TERM = {
    "trial": {"label": "Tip licență", "plan": "perioadă de probă", "name": "Perioada de probă",
              "after": "perioada pentru abonare", "active": "Perioada de probă este activă."},
    "standard": {"label": "Abonament", "plan": "standard", "name": "Abonamentul", "after": "perioada de plată",
                 "active": "Abonamentul este activ."},
}


def license_term(claim) -> dict:
    """Слова срока лицензии по плану файла; незнакомый план — словами абонемента."""
    plan = claim.plan if claim is not None else ""
    return LICENSE_TERM.get(plan, LICENSE_TERM["standard"])


def _initials(name: str) -> str:
    words = [w for w in re.split(r"[\s.]+", name) if w and w.lower() not in ("dr", "dr.")]
    return "".join(w[0].upper() for w in words[:2]) or "?"


# плашка называет статус тем же словом, что и кнопка, которая его ставит
STATUS_LABEL = {
    # до звонка запись «programată»: «confirmată» даёт только звонок (status_view ниже)
    "confirmed": "programată",
    # пришёл (waiting) → в кабинете (arrived); «a venit» и «nu a venit» — близнецы,
    # слово нигде не выводится без цвета или иконки
    "waiting": "a venit",
    "arrived": "în cabinet",
    "done": "finalizată",
    "noshow": "nu a venit",
    "cancelled": "anulată",
}

# кто отменил визит, ключи — `db.CANCEL_BY`: слово летописи и выгрузки и кнопка выбора в вопросе отмены
CANCEL_BY_LABEL = {"pacient": "de pacient", "clinica": "de clinică"}
CANCEL_BY_ASK = {"pacient": "A anulat pacientul", "clinica": "A anulat clinica"}

# звонок поверх «programată» меняет вид и слово, а не статус в базе; «cant» — пациент
# нажал «Nu pot veni» в ссылке из SMS, сама программа ничего не отменяет
CALL_LABEL = {"ok": "confirmată", "noanswer": "nu răspunde", "cant": "nu poate veni"}
_CALL_VIEW = {"ok": "called", "noanswer": "noanswer", "cant": "cant"}


def status_view(status: str, call: str | None = "") -> tuple[str, str]:
    """(ключ вида, слово) статуса с учётом звонка; одно место на все экраны, второе разошлось бы."""
    if status == "confirmed" and call in _CALL_VIEW:
        return _CALL_VIEW[call], CALL_LABEL[call]
    return status, STATUS_LABEL.get(status, status)


# заливка плитки «După stare»: стадия по ключу вида; «nu răspunde» и «nu poate veni» — одна стадия
# «требует звонка», иначе янтарный значил бы две разные вещи
FILL_OF_VIEW = {"confirmed": "nec", "noanswer": "pb", "cant": "pb", "called": "conf",
                "waiting": "ven", "arrived": "cab", "done": "fin", "noshow": "nu"}
FILL_LEGEND = [
    {"key": "nec", "label": STATUS_LABEL["confirmed"]},
    {"key": "pb", "label": f'{CALL_LABEL["noanswer"]} / {CALL_LABEL["cant"]}'},
    {"key": "conf", "label": CALL_LABEL["ok"]},
    {"key": "ven", "label": STATUS_LABEL["waiting"]},
    {"key": "cab", "label": STATUS_LABEL["arrived"]},
    {"key": "fin", "label": STATUS_LABEL["done"]},
    {"key": "nu", "label": STATUS_LABEL["noshow"]},
]


# Заказ в лабораторию: статус, событие истории, причина переделки, кто за неё
# платит, как снят оттиск. Экран берёт слова из ответов сервера, своих не держит.
LAB_STATUS_LABEL = {
    "trimis": "Trimis la laborator",
    "gata": "Gata la laborator",
    "primit": "Primit în clinică",
    "proba": "La probă",
    "finalizat": "Finalizat",
    "anulat": "Anulat",
}
LAB_EVENT_LABEL = {
    **LAB_STATUS_LABEL,
    "etapa": "Etapa următoare",
    "refacere": "Refacere",
    "anulat": "Comandă anulată",
    "anulare_pas": "Pas anulat",
    "termen": "Termen schimbat",
    "pret": "Preț schimbat",
    "laborator": "Laborator schimbat",
    "tiparit": "Fișa de comandă tipărită",
    "editat": "Comandă modificată",
}
LAB_CAUSE = {"culoare": "Culoare", "adaptare": "Adaptare / prindere", "ocluzie": "Ocluzie",
             "fractura": "Fractură / ciob", "alta": "Altă cauză"}
LAB_PAYER = {"laborator": "Laboratorul (garanție)", "clinica": "Clinica", "pacient": "Pacientul"}
LAB_IMPRESSION = {"amprenta": "Amprentă", "scanare": "Scanare intraorală", "model": "Model"}

# Склад материалов: вид движения, причина, документ и его статус, единицы.
# Коды перечислены в `db/stock.py`; слова — только здесь.
STOCK_KIND_LABEL = {"intrare": "Intrare", "consum": "Pe pacient", "casare": "Scoatere",
                    "inventar": "Inventariere", "corectie": "Corecție"}
STOCK_REASON_LABEL = {"pacient": "Pe pacient", "deschis": "Pachet deschis", "expirat": "Expirat",
                      "defect": "Defect / deteriorat", "pierdut": "Pierdut", "altul": "Alt motiv",
                      "anulare": "Mișcare anulată", "storno": "Factură anulată", "suma": "Sumă completată",
                      "import_anulat": "Import anulat"}
STOCK_DOC_KIND_LABEL = {"factura": "Factură", "inventar": "Inventariere", "import": "Import din fișier"}
STOCK_DOC_STATUS_LABEL = {"ciorna": "Ciornă", "inchis": "Înregistrat", "anulat": "Anulat"}
STOCK_UNITS = ("buc", "g", "ml", "cm", "cutie", "pachet")
# списание по техкарте при «finalizat» позиции плана
TC_MODE_LABEL = {"fara": "Fără scădere din stoc", "confirmare": "Cu confirmare (fereastra materialelor)",
                 "automat": "Automat, fără fereastră"}

# статусы, при которых слот занят — единый источник правды в db/slots.py
LIVE_STATUSES = db.ACTIVE_STATUSES


# слова прочих кодов, которые видит человек: выгрузка по 195-му берёт те же слова,
# а импортировать patients/routes.py не может — тот импортирует её
ALERT_KINDS = {"allergy": "Alergie", "medication": "Medicație",
               "warning": "Atenție", "info": "Info"}
# источник визита: рецепция завела руками или пациент записался сам
SOURCE_LABEL = {"manual": "recepție", "bot": "online", "note": "notă"}
# откуда пациент (фильтр «Canal», шапка фиши, Excel): ключи — ветки `db.ORIGIN_SQL`,
# порядок — пунктов фильтра; SOURCE_LABEL — про запись журнала, не про фишу
ORIGIN_LABEL = {"manual": "Recepție", "excel": "Import din fișier",
                "google": "Google Calendar", "tg": "Telegram", "web": "Online (site)"}


def dmy(value) -> str:
    """Дата человеку — dd.mm.yyyy; пустое остаётся пустым: пропуск или прочерк рисует вызывающий."""
    if not value:
        return ""
    if isinstance(value, datetime):
        # голой дате (birth_date, due_date) astimezone подставил бы пояс машины и сдвинул день
        if value.tzinfo is not None:
            value = value.astimezone(eng.TZ)
        return value.strftime("%d.%m.%Y")
    try:
        return date.fromisoformat(str(value)[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return str(value)


def _age(birth_year) -> int | None:
    if not birth_year:
        return None
    return datetime.now(eng.TZ).year - int(birth_year)


_DOW_ORDER = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


_DOW_FULL = {"mon": "Luni", "tue": "Marți", "wed": "Miercuri", "thu": "Joi",
             "fri": "Vineri", "sat": "Sâmbătă", "sun": "Duminică"}


_DOC_STATE_RO = {"activ": "Activ", "concediu": "În concediu", "arhivat": "Arhivat"}


def _doc_hours_text(dk: str) -> str:
    meta = eng.DOCTOR_META.get(dk, {})
    wf, wt = meta.get("work_from"), meta.get("work_to")
    if wf is None and wt is None:
        return "ca clinica"
    a = f"{int(wf):02d}:00" if wf is not None else "deschidere"
    b = f"{int(wt):02d}:00" if wt is not None else "închidere"
    return f"{a}–{b}"
