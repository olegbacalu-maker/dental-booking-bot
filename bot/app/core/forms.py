"""Бланки клиники и подписан ли бланк — одно правило фиши и дня врача."""
from __future__ import annotations

from .. import db

# Ключ → (заголовок, адрес листа, вид события печати, категория скана). Вид события опросника — не `anamneza`:
# так пишется и его сохранение, и «tipărit» показал бы дату заполнения.
FORMS = (
    ("acord195", "Informare și acord (Legea 195)", "acord", "acord", "acord195"),
    ("acord_plan", "Acord informat la planul de tratament", "plan-acord", "plan_acord", "acord_plan"),
    ("deviz", "Deviz — plan de tratament", "deviz", "deviz", "deviz"),
    ("chestionar", "Chestionar anamneză", "anamneza/print", "anamneza_print", "chestionar"),
    ("fisa043", "Fișa 043/e", "fisa043", "fisa043", "fisa043"),
)
FORM_KINDS = tuple(f[3] for f in FORMS)
SIGNABLE = ("acord195", "acord_plan", "deviz", "chestionar")
# подпись устаревает от активной позиции, появившейся или изменённой позже
PLAN_FORMS = ("acord_plan", "deviz")
# смета — про цену, а не согласие: дню врача её не ждут
DAY_FORMS = ("acord195", "acord_plan", "chestionar")
DAY_CATS = tuple(f[4] for f in FORMS if f[0] in DAY_FORMS)


def form(key: str) -> tuple | None:
    return next((f for f in FORMS if f[0] == key), None)


def active(plan: list) -> list:
    return [it for it in plan if it["status"] in db.PLAN_ACTIVE]


def can_sign(key: str, plan: list, anam: dict | None) -> bool:
    """Есть ли что подписывать на экране, без вопроса «есть ли PDF»."""
    # согласие без позиций ни на что не соглашается; лист анкеты несёт ответы из фиши
    if key in PLAN_FORMS:
        return bool(active(plan))
    if key == "chestionar":
        return bool(anam)
    return key in SIGNABLE


def sign_ok(key: str, plan: list, anam: dict | None, pdf_ok: bool) -> bool:
    return bool(pdf_ok and key in SIGNABLE and can_sign(key, plan, anam))


def signed(docs: list, cat: str) -> dict | None:
    """Последний документ категории бланка (`docs` идут id DESC): скан и подпись на экране равны."""
    return next((d for d in docs if d.get("category") == cat), None)


def state(key: str, doc: dict | None, plan: list) -> str:
    """`none` — подписанного нет, `stale` — план изменён после подписи, `ok`."""
    if doc is None:
        return "none"
    at = doc.get("uploaded_at")
    if key not in PLAN_FORMS or not hasattr(at, "astimezone"):
        return "ok"
    # `>=`: даты в секундах, позиция той же секунды уже после подписи; лист называет позиции, какими они были
    late = any(hasattr(it.get(k), "astimezone") and it[k] >= at
               for it in active(plan) for k in ("created_at", "edited_at"))
    return "stale" if late else "ok"


def needed(key: str, plan: list) -> bool:
    if key in PLAN_FORMS:
        return key in DAY_FORMS and bool(active(plan))
    return key in DAY_FORMS


def marks(docs: list, plan: list, anam: dict | None, pdf_ok: bool = False) -> list[dict]:
    """Неподписанные бланки дня врача в порядке `FORMS`: [{key, state, sign}]."""
    out = []
    for key, _title, _sheet, _kind, cat in FORMS:
        if not needed(key, plan):
            continue
        st = state(key, signed(docs, cat), plan)
        if st != "ok":
            out.append({"key": key, "state": st, "sign": sign_ok(key, plan, anam, pdf_ok)})
    return out
