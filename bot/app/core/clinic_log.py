"""Летопись правок профиля клиники: шапка (имя, юрлицо, IDNO, телефон, адрес), часы работы
и услуги — кто и что поменял, «было — стало» словами экранов.

Строки сравнивают значения так, как их показывает экран, а не байты профиля: у старого
профиля цена бывает двуязычной, длительность 60 лежит без ключа, у врачей услуги порядок
не значит ничего. Поэтому пересохранение без правки строк не даёт. Летопись хранит готовую
строку: слова здесь — это и есть запись, переписывать их задним числом нельзя.

Зовёт каждый, кто кладёт в профиль шапку, часы или услуги (`chronicle` после удачной
записи, со снимком профиля до неё) — держит `test_structure`.

Отсюда же список директора «Modificări în setări» (`changes`): лента «Activitate recentă»
показывает последние события всей клиники, и строка правки тонет в ней за минуты."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .. import db
from .. import engine as eng
from .auth import ROLE_LABEL
from .labels import _DOW_FULL, _DOW_ORDER
from .visits import SVC_PALETTE

KIND = "settings"
# выборы директора «кто что меняет» и учётки людей (`user_lines`) — пишет `settings/api`
# этим именем, а не строкой: список ниже ищет по нему
ACCESS = "access"
KINDS = (KIND, ACCESS)
DAYS = 90
LIST_MAX = 500        # больше — список говорит, что старые не показаны, а не теряет их молча
EMPTY = "necompletat"
VAL_MAX = 50          # значение длиннее — с многоточием: строка летописи не длиннее EVENT_TEXT_MAX
BULK = 8              # больше строк услуг за одно сохранение — одна строка-итог (импорт прайса)

HEADER = (("name", "Nume"), ("legal_name", "Denumirea juridică"), ("idno", "IDNO"),
          ("phone", "Telefon"), ("address.ro", "Adresa (RO)"), ("address.ru", "Adresa (RU)"))

WHERE_WORDS = {"agenda": "doar la programare", "plan": "doar în plan", "both": "la programare și în plan"}

# поле услуги → подпись в строке (как колонка экрана, строчными)
SVC_FIELDS = (("ro", "denumire"), ("ru", "denumire RU"), ("price", "preț"), ("dur", "durată"),
              ("color", "culoare"), ("urgent", "urgent"), ("docs", "medici"), ("recall", "rechemare"),
              ("where", "loc"), ("cat", "categorie"))


def _q(v) -> str:
    v = str(v or "").strip()
    if not v:
        return EMPTY
    return f"„{v if len(v) <= VAL_MAX else v[:VAL_MAX - 1] + '…'}”"


def _was(new: str, old: str) -> str:
    return f"{new} (înainte: {old})"


def _get(cfg: dict | None, path: str) -> str:
    cur = cfg or {}
    for k in path.split("."):
        cur = cur.get(k) if isinstance(cur, dict) else None
    return str(cur or "").strip()


def header_lines(old: dict | None, new: dict | None) -> list[str]:
    return [f"Clinica, {label}: {_was(_q(_get(new, k)), _q(_get(old, k)))}"
            for k, label in HEADER if _get(old, k) != _get(new, k)]


def _day(h) -> tuple | None:
    if not h:
        return None
    try:
        return tuple(int(x) for x in h)
    except (TypeError, ValueError):
        return tuple(str(x) for x in h)


def _span(h: tuple | None) -> str:
    if not h:
        return "închis"
    if len(h) not in (2, 4):
        return " ".join(str(x) for x in h)
    text = f"{h[0]}:00–{h[1]}:00"
    return text + (f", pauză {h[2]}:00–{h[3]}:00" if len(h) == 4 else "")


def hours_lines(old: dict | None, new: dict | None) -> list[str]:
    oh, nh = (old or {}).get("hours") or {}, (new or {}).get("hours") or {}
    out = []
    for d in _DOW_ORDER:
        a, b = _day(oh.get(d)), _day(nh.get(d))
        if a != b:
            out.append(f"Program de lucru, {_DOW_FULL[d]}: {_was(_span(b), _span(a))}")
    return out


def _svc(s: dict, cfg: dict) -> dict:
    """Услуга так, как её видит экран. Врачи и категория — только те, что есть в профиле:
    запись выбрасывает удалённых, и пересохранение иначе «меняло» бы список."""
    docs = {d.get("id") for d in cfg.get("doctors") or [] if isinstance(d, dict)}
    cats = {c.get("id") for c in cfg.get("service_cats") or [] if isinstance(c, dict)}
    price = s.get("price")
    if isinstance(price, dict):
        price = price.get("ro", "")
    ro = str(s.get("ro") or "").strip()
    where = s.get("where")
    return {"ro": ro, "ru": str(s.get("ru") or "").strip() or ro, "price": str(price or "").strip(),
            "dur": int(s.get("duration") or 60),
            "color": s.get("color") if s.get("color") in SVC_PALETTE else "",
            "urgent": bool(s.get("urgent")), "docs": tuple(sorted(k for k in s.get("docs") or () if k in docs)),
            "recall": int((s.get("recall") or {}).get("months") or 0),
            "where": where if where in ("agenda", "plan") else "both",
            "cat": s.get("cat") if s.get("cat") in cats else ""}


def _words(field: str, v, cfg: dict) -> str:
    if field in ("ro", "ru", "price"):
        return _q(v)
    if field == "dur":
        return f"{v} min"
    if field == "urgent":
        return "da" if v else "nu"
    if field == "docs":
        names = {d.get("id"): d.get("name") or d.get("id") for d in cfg.get("doctors") or []}
        return ", ".join(names.get(k, k) for k in v) if v else "toți"
    if field == "recall":
        return f"{v} luni" if v else "fără"
    if field == "where":
        return WHERE_WORDS[v]
    if field == "cat":
        cats = {c.get("id"): c.get("name") for c in cfg.get("service_cats") or [] if isinstance(c, dict)}
        return _q(cats.get(v) or v) if v else "Fără categorie"
    return str(v)


def services_lines(old: dict | None, new: dict | None) -> list[str]:
    old, new = old or {}, new or {}
    before = {s.get("id"): _svc(s, old) for s in old.get("services") or [] if isinstance(s, dict)}
    after = {s.get("id"): _svc(s, new) for s in new.get("services") or [] if isinstance(s, dict)}
    added = [sid for sid in after if sid not in before]
    gone = [sid for sid in before if sid not in after]
    changed = [sid for sid in after if sid in before and after[sid] != before[sid]]
    if len(added) + len(gone) + len(changed) > BULK:
        parts = [f"{word}: {n}" for word, n in (("adăugate", len(added)), ("șterse", len(gone)),
                                                 ("modificate", len(changed))) if n]
        return ["Servicii: " + ", ".join(parts)]
    out = []
    for sid in added:
        s = after[sid]
        out.append(f"Servicii: adăugat {_q(s['ro'])}"
                   + (f", preț: {_q(s['price'])}" if s["price"] else "") + f", durată: {s['dur']} min")
    for sid in gone:
        out.append(f"Servicii: șters {_q(before[sid]['ro'])}")
    for sid in changed:
        a, b = before[sid], after[sid]
        fields = [(f, label) for f, label in SVC_FIELDS if a[f] != b[f]]
        parts = [f"{label}: schimbată" if f == "color"
                 else f"{label}: {_was(_words(f, b[f], new), _words(f, a[f], old))}" for f, label in fields]
        line = f"Servicii, {_q(b['ro'])}: " + "; ".join(parts)
        if len(line) > db.EVENT_TEXT_MAX:
            line = f"Servicii, {_q(b['ro'])}: modificat " + ", ".join(label for _f, label in fields)
        out.append(line)
    return out


def lines(old: dict | None, new: dict | None) -> list[str]:
    return header_lines(old, new) + hours_lines(old, new) + services_lines(old, new)


async def chronicle(old: dict | None, new: dict | None) -> list[str]:
    """Строки правки профиля в ленту клиники от имени вошедшего; разделы, которых запись не
    тронула, строк не дают — звать можно после любого сохранения шапки, часов или услуг."""
    out = lines(old, new)
    actor = db._actor_now()
    for line in out:
        await db.log_clinic_event(KIND, line, actor)
    return out


def user_lines(old: dict | None, new: dict | None, pin: bool = False) -> list[str]:
    """Учётка сотрудника: завели, удалили, сменили роль, врача или PIN; без правки — пусто."""
    def role(u: dict) -> str:
        return ROLE_LABEL.get(u["role"], u["role"])

    def doctor(u: dict) -> str:
        return _q(eng.DOCTORS.get(u["doctor_id"], u["doctor_id"]))

    if new is None:
        return [f"Utilizator șters: {_q(old['name'])}, rol: {role(old)}"] if old else []
    if old is None:
        tail = f", medic: {doctor(new)}" if new["doctor_id"] else ""
        return [f"Utilizator nou: {_q(new['name'])}, rol: {role(new)}{tail}"]
    who = f"Utilizator {_q(new['name'])}"
    out = []
    if old["role"] != new["role"]:
        out.append(f"{who}, rol: {_was(role(new), role(old))}")
    if old["doctor_id"] != new["doctor_id"]:
        out.append(f"{who}, medic: {_was(doctor(new), doctor(old))}")
    return out + ([f"{who}: PIN schimbat"] if pin else [])


async def changes() -> dict:
    """«Modificări în setări»: правки профиля и выборы директора за `DAYS` дней, свежие
    первыми. Данных пациентов в строках нет по построению: их пишут только `chronicle` и
    выборы директора, а строки фиш выборка отсекает."""
    since = datetime.now(timezone.utc) - timedelta(days=DAYS)
    rows = await db.clinic_events(KINDS, since, LIST_MAX + 1)
    return {"days": DAYS, "cut": len(rows) > LIST_MAX,
            "rows": [{"id": r["id"], "who": r["actor"] or "", "text": r["text"],
                      "at": r["at"].astimezone(eng.TZ).strftime("%d.%m.%Y %H:%M") if r["at"] else ""}
                     for r in rows[:LIST_MAX]]}
