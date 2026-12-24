"""Карточка клиники в каталоге приложения: поля и их проверка, код клиники, одобрение, одно правило видимости."""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
import unicodedata
from datetime import datetime
from urllib.parse import quote

from . import archive, db, license, plicuri, plink, revoke, sms, terms

# раздел закрыт до выпуска: условия о публикации карточки клиника ещё не приняла, а облако выкатывают раньше
ON = False

NAME_MAX, SECTOR_MAX, ADDR_MAX, WAY_MAX, PHONE_MAX, REASON_MAX = 80, 60, 140, 200, 24, 300
DAYS = ("luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică")
LANGS = {"ro": "Română", "ru": "Русский", "en": "English"}
DIRS = {"terapie": "Terapie", "endodontie": "Endodonție", "ortodontie": "Ortodonție",
        "implantologie": "Implantologie", "chirurgie": "Chirurgie", "igienizare": "Igienizare",
        "pediatrica": "Stomatologie pediatrică", "protetica": "Protetică", "estetica": "Estetică",
        "parodontologie": "Parodontologie"}
# пригороды Кишинёва — это город «Chișinău» и своё «Sectorul sau zona»: иначе фильтр каталога разорвал бы столицу
CITIES = ("Chișinău", "Bălți", "Anenii Noi", "Basarabeasca", "Briceni", "Cahul", "Cantemir", "Călărași", "Căușeni",
          "Ceadîr-Lunga", "Cimișlia", "Comrat", "Criuleni", "Dondușeni", "Drochia", "Dubăsari", "Edineț", "Fălești",
          "Florești", "Glodeni", "Hîncești", "Ialoveni", "Leova", "Nisporeni", "Ocnița", "Orhei", "Rezina", "Rîșcani",
          "Sîngerei", "Soroca", "Strășeni", "Șoldănești", "Ștefan Vodă", "Taraclia", "Telenești", "Ungheni",
          "Vulcănești")
FIELDS = ("name", "city", "sector", "addr_ro", "addr_ru", "way", "phone", "langs", "hours", "dirs")
REQUIRED = ("name", "city", "addr_ro", "phone")
_LISTS = ("langs", "hours", "dirs")
_MAX = {"name": NAME_MAX, "sector": SECTOR_MAX, "addr_ro": ADDR_MAX, "addr_ru": ADDR_MAX, "way": WAY_MAX}
_PHONE = re.compile(r"\+?[0-9 ()\-]+")
_TIME = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")

NEW, OK, BACK, OFF = "new", "ok", "back", "off"      # clinic_cards.review
SAVED, MISSING, BAD_PHONE, BAD_HOURS = "card_saved", "card_missing", "card_phone", "card_hours"
NEED_TERMS = "card_terms"
APPROVED, RETURNED, REMOVED, NEED_REASON = "card_approved", "card_returned", "card_removed", "card_reason"


def clean_text(raw, limit: int) -> str:
    """Одна строка без управляющих и невидимых знаков: знак смены направления переставил бы соседний текст страницы."""
    s = "".join(" " if ch.isspace() else ch for ch in str(raw or "")
                if ch.isspace() or not unicodedata.category(ch).startswith("C"))
    return " ".join(s.split())[:limit].rstrip()


def clean_phone(raw) -> str | None:
    """Телефон для пациентов; '' — не указан, None — не телефон."""
    s = clean_text(raw, 200)
    if not s:
        return ""
    digits = sum(ch.isdigit() for ch in s)
    return s if len(s) <= PHONE_MAX and _PHONE.fullmatch(s) and 8 <= digits <= 15 else None


def clean_hours(opens, closes, shut) -> list | None:
    """Семь дней: `["09:00", "19:00"]` или `[]` — закрыто; None — время не разобрано или закрытие не позже открытия."""
    out = []
    for i in range(7):
        a, b = ((v[i] or "").strip() if i < len(v) else "" for v in (opens, closes))
        if str(i) in shut or not (a or b):
            out.append([])
        elif _TIME.fullmatch(a) and _TIME.fullmatch(b) and a < b:
            out.append([a, b])
        else:
            return None
    return out


def clean(form: dict) -> tuple[dict, str]:
    """Поля карточки из формы и код отказа ('' — годятся); списки — только из известных значений, в своём порядке."""
    f = {k: clean_text(form.get(k), n) for k, n in _MAX.items()}
    f["city"] = form.get("city") if form.get("city") in CITIES else ""
    f["langs"] = [k for k in LANGS if k in (form.get("langs") or ())]
    f["dirs"] = [k for k in DIRS if k in (form.get("dirs") or ())]
    phone = clean_phone(form.get("phone"))
    hours = clean_hours(form.get("opens") or (), form.get("closes") or (), form.get("shut") or ())
    f["phone"], f["hours"] = phone or "", hours or [[]] * 7
    return f, BAD_PHONE if phone is None else BAD_HOURS if hours is None else ""


def card(con: sqlite3.Connection, clinic_id: str) -> dict | None:
    row = con.execute("SELECT * FROM clinic_cards WHERE clinic_id=?", (clinic_id,)).fetchone()
    if row is None:
        return None
    return {**dict(row), **{k: json.loads(row[k]) for k in _LISTS}}


def complete(crd: dict | None) -> bool:
    return crd is not None and all(crd[k] for k in REQUIRED)


def code(con: sqlite3.Connection, clinic_id: str) -> str:
    """Постоянный код клиники; первый зов выдаёт его. Код удалённой клиники остаётся строкой и второй раз не выпадет."""
    row = con.execute("SELECT code FROM card_codes WHERE clinic_id=?", (clinic_id,)).fetchone()
    if row is not None:
        return row["code"]
    while True:
        new = "".join(secrets.choice(plink.ALPHABET) for _ in range(plink.CODE_LEN))
        if con.execute("INSERT INTO card_codes(code, clinic_id, created_at) VALUES(?,?,?) ON CONFLICT(code) DO NOTHING",
                       (new, clinic_id, db.now_iso())).rowcount:
            return new


def save(con: sqlite3.Connection, clinic_id: str, f: dict, shown: bool, who: str) -> str:
    """Записать поля и переключатель. Одобрение правка не снимает; возвращённая после сохранения снова ждёт проверки."""
    now, old = db.now_iso(), card(con, clinic_id)
    if old is None:
        con.execute("INSERT INTO clinic_cards(clinic_id, edited_at, edited_by) VALUES(?,?,?)", (clinic_id, now, who))
        code(con, clinic_id)
        old = card(con, clinic_id)
    edited = [k for k in FIELDS if f[k] != old[k]]
    if edited:
        con.execute(f"UPDATE clinic_cards SET {', '.join(k + '=?' for k in FIELDS)}, edited_at=?, edited_by=? "
                    "WHERE clinic_id=?",
                    (*(json.dumps(f[k], ensure_ascii=False) if k in _LISTS else f[k] for k in FIELDS), now, who,
                     clinic_id))
        if old["review"] == OK:
            con.execute("UPDATE clinic_cards SET changed=1 WHERE clinic_id=?", (clinic_id,))
    if shown and old["review"] in (BACK, OFF):
        con.execute("UPDATE clinic_cards SET review='new', review_reason='' WHERE clinic_id=?", (clinic_id,))
    if shown != bool(old["shown"]):
        con.execute("UPDATE clinic_cards SET shown=?, shown_at=? WHERE clinic_id=?",
                    (int(shown), now if shown else None, clinic_id))
    if edited or shown != bool(old["shown"]):
        db.audit(con, who, "card_saved", clinic_id,
                 ("показ включён" if shown else "показ выключен") + (f"; поля: {', '.join(edited)}" if edited else ""))
    return MISSING if shown and not complete(card(con, clinic_id)) else SAVED


def needs_terms(con: sqlite3.Connection, clinic_id: str) -> bool:
    """Просить ли галочку условий: показ ещё выключен, а действующей версии клиника не принимала."""
    crd = card(con, clinic_id)
    return not (crd and crd["shown"]) and (terms.version_key(terms.latest(con, clinic_id))
                                           < terms.version_key(terms.CURRENT))


def approve(con: sqlite3.Connection, clinic_id: str, seen: str, who: str) -> str:
    """Одобрить; `seen` — отметка правки на странице админа: карточка изменилась после неё — метка правки остаётся."""
    crd = card(con, clinic_id)
    now = db.now_iso()
    con.execute("UPDATE clinic_cards SET review='ok', review_at=?, review_by=?, review_reason='', changed=?, "
                "approved_at=? WHERE clinic_id=?",
                (now, who, int(seen != crd["edited_at"]), crd["approved_at"] if crd["review"] == OK else now, clinic_id))
    db.audit(con, who, "card_approved", clinic_id, crd["name"])
    return APPROVED


def refuse(con: sqlite3.Connection, clinic_id: str, reason: str, who: str) -> str:
    """Не одобрить с причиной: одобренная снимается с показа, ждущая возвращается клинике."""
    reason = clean_text(reason, REASON_MAX)
    if not reason:
        return NEED_REASON
    removed = card(con, clinic_id)["review"] == OK
    con.execute("UPDATE clinic_cards SET review=?, review_at=?, review_by=?, review_reason=?, changed=0 WHERE clinic_id=?",
                (OFF if removed else BACK, db.now_iso(), who, reason, clinic_id))
    if removed:
        db.audit(con, who, "card_removed", clinic_id, reason)
        return REMOVED
    db.audit(con, who, "card_returned", clinic_id, reason)
    return RETURNED


def hidden(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> str:
    """Почему карточка не видна пациентам — первая причина по порядку; '' — видна."""
    if archive.is_archived(clinic):
        return "archived"
    if revoke.is_revoked(clinic):
        return "revoked"
    sub = con.execute("SELECT plan, valid_until, grace_days FROM subscriptions WHERE clinic_id=?",
                      (clinic["id"],)).fetchone()
    if sub is not None and sub["plan"] == "trial":
        return "trial"
    if sub is None or license.state(db.parse_ts(sub["valid_until"]), sub["grace_days"] or 0, now) not in ("active", "grace"):
        return "license"
    crd = card(con, clinic["id"])
    if crd is None or not crd["shown"]:
        return "off"
    if crd["review"] != OK:
        return "not_approved"
    return "" if complete(crd) else "incomplete"


def waits(clinic: sqlite3.Row, crd: dict | None) -> bool:
    """Ждёт ли карточка проверки; пробный и режим чтения не мешают: одобренная покажется сама после оплаты."""
    return (complete(crd) and bool(crd["shown"]) and crd["review"] == NEW
            and not archive.is_archived(clinic) and not revoke.is_revoked(clinic))


def view(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict | None:
    """Состояние карточки для кабинета и админки; None — раздел закрыт (ON)."""
    if not ON:
        return None
    crd = card(con, clinic["id"])
    since = max(crd["approved_at"] or "", crd["shown_at"] or "") if crd else ""
    common, own = plicuri.stops(con, clinic["id"])
    return {"card": crd, "why": hidden(con, clinic, now), "waits": waits(clinic, crd), "since": since,
            "complete": complete(crd), "terms": needs_terms(con, clinic["id"]),
            "cereri": {"on": crd is not None and bool(crd["cereri_on"]), "key": plicuri.key_of(con, clinic["id"]) is not None,
                       "common": common, "own": own}}


def waiting(con: sqlite3.Connection) -> list:
    """Клиники, чья карточка ждёт проверки: [(id, имя на карточке)]; раздел закрыт — пусто."""
    if not ON:
        return []
    rows = con.execute("SELECT c.* FROM clinics c JOIN clinic_cards k ON k.clinic_id=c.id "
                       "WHERE k.shown=1 AND k.review='new' ORDER BY k.edited_at").fetchall()
    cards = [(r, card(con, r["id"])) for r in rows]
    return [(r["id"], crd["name"]) for r, crd in cards if waits(r, crd)]


def map_url(crd: dict) -> str:
    """Адрес карты собирает сервер из адреса клиники: своей ссылки клиника не вставляет."""
    return "https://www.google.com/maps/search/?api=1&query=" + quote(
        ", ".join(x for x in (crd["addr_ro"], crd["city"], "Moldova") if x), safe="")


def tel(phone: str) -> str:
    """Адрес звонка собирает сервер: цифры телефона клиники и первый «+»."""
    return "tel:" + ("+" if phone.startswith("+") else "") + re.sub(r"[^0-9]", "", phone)


# ---------- что видит пациент ----------


def takes(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> bool:
    """Принимает ли клиника заявки: карточка видна, приём включён, программа объявила ключ, стоп-кран не стоит."""
    if hidden(con, clinic, now) or not card(con, clinic["id"])["cereri_on"]:
        return False
    return plicuri.key_of(con, clinic["id"]) is not None and not any(plicuri.stops(con, clinic["id"]))


def _shown(con: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> dict | None:
    """Открытая часть карточки или None; остальные колонки (кто правил, причины отказа) наружу не идут."""
    if hidden(con, row, now):
        return None
    crd = card(con, row["id"])
    return {"code": row["code"], **{k: crd[k] for k in FIELDS}, "edited_at": crd["edited_at"],
            "cereri": takes(con, row, now)}


# код читается, а не выдаётся (`code`): просмотр в базу не пишет
_ROWS = "SELECT c.*, x.code FROM clinics c JOIN card_codes x ON x.clinic_id=c.id"


def fold(s: str) -> str:
    """Имя для порядка по алфавиту: без регистра и диакритики, «Ș» рядом с «S»."""
    return "".join(ch for ch in unicodedata.normalize("NFD", s) if not unicodedata.combining(ch)).casefold()


def visible(con: sqlite3.Connection, now: datetime) -> list[dict]:
    """Карточки каталога по алфавиту."""
    found = [_shown(con, r, now) for r in con.execute(_ROWS).fetchall()]
    return sorted((c for c in found if c), key=lambda c: (fold(c["name"]), c["code"]))


def row_of(con: sqlite3.Connection, raw: str) -> sqlite3.Row | None:
    return con.execute(_ROWS + " WHERE x.code=?", (plink.norm(raw),)).fetchone()


def by_code(con: sqlite3.Connection, raw: str, now: datetime) -> dict | None:
    """Карточка по коду с наклейки; скрытая клиника и свободный код — одно и то же None."""
    row = row_of(con, raw)
    return _shown(con, row, now) if row is not None else None


def scan(con: sqlite3.Connection, raw: str, now: datetime) -> bool:
    """Скан QR видимой клиники: +1 за месяц по Кишинёву, больше ничего."""
    row = row_of(con, raw)
    if row is None or hidden(con, row, now):
        return False
    con.execute("INSERT INTO qr_stats(clinic_id, month, scans) VALUES(?,?,1) "
                "ON CONFLICT(clinic_id, month) DO UPDATE SET scans=scans+1", (row["id"], f"{sms.local(now):%Y-%m}"))
    return True


def opening(hours: list, now: datetime) -> tuple[bool, int, str] | None:
    """Часы Кишинёва: (True, 0, до скольких) или (False, через сколько дней откроется, во сколько); None — часов нет."""
    if not any(hours):
        return None
    at = sms.local(now)
    today, clock = at.weekday(), f"{at:%H:%M}"
    if hours[today] and hours[today][0] <= clock < hours[today][1]:
        return True, 0, hours[today][1]
    # восьмой день — тот же день недели: клиника, открытая раз в неделю, после закрытия ждёт следующего
    ahead = next(n for n in range(8) if hours[(today + n) % 7] and (n or clock < hours[today][0]))
    return False, ahead, hours[(today + ahead) % 7][0]


def feed(cards: list[dict], now: datetime) -> dict:
    """Ответ `/v1/catalog`: снимок для сайта, без тарифа, сроков, почты и IDNO."""
    return {"v": 1, "at": now.strftime(db.TS), "clinics": [
        {"code": c["code"], "name": c["name"], "city": c["city"], "sector": c["sector"],
         "addr": {"ro": c["addr_ro"], "ru": c["addr_ru"]}, "phone": c["phone"], "langs": c["langs"],
         "dirs": c["dirs"], "hours": c["hours"], "cereri": c["cereri"]} for c in cards]}
