"""Заявка на пробный: форма /proba, программа (/v1/trial), код нового компьютера; docs/dentpilot-2/cloud.md › L14–L17."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from . import config, db, license, mail, payments

MODE_AUTO, MODE_APPROVE = "auto", "approve"
# clinics.origin: откуда заявка — форма /proba, программа, кабинет, «Adaugă clinică» (филиал)
ORIGIN_FORM, ORIGIN_PROGRAM, ORIGIN_CONT, ORIGIN_CONT_ADD = "form", "program", "cont", "cont_add"
ORIGINS = (ORIGIN_FORM, ORIGIN_PROGRAM, ORIGIN_CONT, ORIGIN_CONT_ADD)
# основание выдачи пробного — словами того входа, откуда заявка
REASON = {ORIGIN_FORM: "formular de probă", ORIGIN_PROGRAM: "cerere din program",
          ORIGIN_CONT: "cerere din contul clinicii", ORIGIN_CONT_ADD: "clinică nouă în contul clinicii"}
# клиника, добавленная в кабинет, при любом DP_TRIAL_MODE сразу на абонементе (account.start_paid):
# иначе каждый «филиал» был бы ещё месяцем бесплатно
NO_TRIAL = (ORIGIN_CONT_ADD,)
API_PATH = "/v1/trial"           # заявка из программы (JSON), ответ — токен для /v1/license
VERIFY_PATH = "/v1/verify"       # код из письма → токен клиники (новый компьютер)
CODE_TTL = timedelta(minutes=15)
CODE_ATTEMPTS = 5                # ошибок на один код; дальше код сгорает
CODES_PER_HOUR = 3               # кодов одной клинике в час: письма не станут спамом
# повтор той же просьбы (`asker`) в это окно — прежний живой код без письма; окно короче CODE_TTL:
# «пришлите ещё раз» через пару минут обязана дать новый код — открытым текстом прежнего нет
CODE_REPEAT = timedelta(minutes=2)
VERIFY_PER_HOUR = 20             # проверок кода с одного адреса в час
_verify_hits: dict[str, list[float]] = {}
MAX_PER_HOUR = 5                 # заявок с одного адреса (IPv6 — с одной /64) в час
MAX_TOTAL_PER_HOUR = 60          # заявок со всех адресов в час: потолок на случай ротации адресов
_hits: dict[str, list[float]] = {}
_all: list[float] = []
_swept = [0.0]                    # когда в последний раз выметали ключи, которые больше не приходят
HONEYPOT = "website"             # поле, которого нет для человека
ISSUED, ISSUED_UNMAILED, REQUESTED, DUPLICATE = "issued", "issued_unmailed", "requested", "duplicate"
ADDED = "added"                  # заведена без пробного (NO_TRIAL): абонемент ставит вызывающий
# телефона нет или в нём мало цифр: новая клиника не заводится (коды — ключи views.TRIAL_MSG)
NO_PHONE, BAD_PHONE = "no_phone", "bad_phone"
ASK_PHONE = (NO_PHONE, BAD_PHONE)
PHONE_PREFIX = "+373"            # вписан в поле заранее: сам по себе — не номер, на код другой страны заменяется
PHONE_SAMPLE = f"{PHONE_PREFIX} 00 000 000"
_BARE_PREFIX = re.compile(r"(?:\+|(?:\+|00)?373)[\s().-]*")
# код страны и 0 перед ним могли вписать ещё раз — в поле, где он уже стоит
_LOCAL = re.compile(r"(?:(?:00)?373)*0?([1-9][0-9]{7})")
DEVICE_TAKEN = "device_taken"    # компьютер заявки уже у другой клиники (флот): новой не заводится
NAME_MAX, EMAIL_MAX, CONTACT_MAX, PHONE_MAX = 120, 120, 80, 40
# Голый адрес: одна «@», без пробелов и знаков, которыми в заголовке письма
# отделяют имя от адреса или один адрес от другого.
_EMAIL = re.compile(r"^[^@\s<>\"(),;:\[\]]+@[^@\s<>\"(),;:\[\]]+\.[A-Za-z0-9-]{2,}$")
IDNO_RE = re.compile(r"^[0-9]{13}$")
_IDNO_WEIGHTS = (7, 3, 1) * 4


def idno_ok(idno: str) -> bool:
    """IDNO заявки: 13 цифр, контрольная 7-3-1 mod 10 и не все одинаковые (у 0000000000000 она сходится)."""
    if not IDNO_RE.match(idno) or len(set(idno)) == 1:
        return False
    return sum(int(d) * w for d, w in zip(idno[:12], _IDNO_WEIGHTS)) % 10 == int(idno[12])
_DOT_BLIND = ("gmail.com", "googlemail.com")   # точки в имени ящика ничего не значат


def mode() -> str:
    return MODE_AUTO if config.TRIAL_MODE.lower() == MODE_AUTO else MODE_APPROVE


# ---------- спам ----------


def bucket(ip: str) -> str:
    """Ключ лимита: IPv4 — адрес, IPv6 — сеть /64 (у любого клиента их не меньше)."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if addr.version == 6:
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return ip


def _sweep(now: float) -> None:
    """Ключ чистится только своим адресом — адреса, что больше не приходят, копились бы
    навсегда (ротация IPv6 /64; заявок под общим потолком — до 60 новых ключей в час):
    раз в минуту выметаем из обоих лимитов всех, чья последняя отметка старше часа."""
    if now - _swept[0] < 60:
        return
    for hits in (_hits, _verify_hits):
        for k in [k for k, v in hits.items() if not v or now - v[-1] >= 3600]:
            del hits[k]
    _swept[0] = now


def limited(ip: str) -> bool:
    """Больше MAX_PER_HOUR заявок с адреса за час, или больше MAX_TOTAL_PER_HOUR со
    всех, — отказ, тем же приёмом, что лимит входа. Считаются и принятые, и
    отказанные после проверки полей: перебор адресов тоже заявки."""
    now = time.time()
    _sweep(now)
    key = bucket(ip)
    stamps = [t for t in _hits.get(key, []) if now - t < 3600]
    if stamps:
        _hits[key] = stamps
    else:
        _hits.pop(key, None)
    _all[:] = [t for t in _all if now - t < 3600]
    return len(stamps) >= MAX_PER_HOUR or len(_all) >= MAX_TOTAL_PER_HOUR


def note(ip: str) -> None:
    now = time.time()
    _hits.setdefault(bucket(ip), []).append(now)
    _all.append(now)


# ---------- поля ----------


def clean(fields: dict) -> tuple[dict, str]:
    """(чистые поля, код ошибки или ''). Коды — ключи views.TRIAL_MSG.
    Пробелы и переводы строк внутри полей схлопываются в один пробел: поле
    уходит в заголовок письма, а перевод строки там — второй заголовок."""
    f = {k: " ".join((fields.get(k) or "").split()) for k in ("name", "idno", "contact_name", "email", "phone")}
    f["idno"] = f["idno"].replace(" ", "")
    f["email"] = f["email"].replace(" ", "")
    if not 2 <= len(f["name"]) <= NAME_MAX:
        return f, "bad_name"
    if f["idno"] and not idno_ok(f["idno"]):
        return f, "bad_idno"
    if not f["email"] or len(f["email"]) > EMAIL_MAX or not _EMAIL.match(f["email"]):
        return f, "bad_email"
    if len(f["contact_name"]) > CONTACT_MAX or len(f["phone"]) > PHONE_MAX:
        return f, "too_long"
    f["phone"] = phone(f["phone"])[0]
    if (fields.get("consent") or "") != "1":
        return f, "no_consent"
    return f, ""


def phone(raw: str | None) -> tuple[str, str]:
    """(номер, как он хранится, '' или код из ASK_PHONE): молдавский — +373XXXXXXXX, прочее — как написано."""
    text = " ".join((raw or "").split())
    if not text or _BARE_PREFIX.fullmatch(text):
        return "", NO_PHONE
    pasted = text.removeprefix(PHONE_PREFIX).lstrip()
    if pasted != text and pasted.startswith("+"):
        value, code = phone(pasted)
        return (text if code == BAD_PHONE else value), code
    digits = re.sub(r"[^0-9]", "", text)
    abroad = digits[2:] if digits.startswith("00") else digits if text.lstrip("( ").startswith("+") else ""
    if abroad and not abroad.startswith("373"):
        # первые три цифры — код страны: одинаковость смотрим у самого номера; 15 — потолок E.164
        known = 8 <= len(abroad) <= 15 and abroad[0] != "0" and len(set(abroad[3:])) > 1
        return text, "" if known else BAD_PHONE
    local = _LOCAL.fullmatch(abroad[3:] if abroad else digits)
    if local is None or len(set(local[1])) == 1:
        return text, BAD_PHONE
    return PHONE_PREFIX + local[1], ""


def canonical(email: str) -> str:
    """Один ящик — одна форма: регистр не важен, `+метка` в имени ящика отбрасывается,
    у gmail точки в имени ничего не значат. Хранится и в письмо идёт адрес, как
    его написали; сравнивается — эта форма."""
    local, _, domain = email.lower().partition("@")
    local = local.split("+", 1)[0]
    if domain in _DOT_BLIND:
        local = local.replace(".", "")
    return f"{local}@{domain}"


# повтор форме /proba не объявляется (иначе она оракул «уже клиент»), программе — 409: законный
# повтор там — переустановка на новом компьютере, ей нужен код, а перебор держит лимит с адреса
def existing(con: sqlite3.Connection, idno: str, email: str, allow: set | frozenset = frozenset()) -> sqlite3.Row | None:
    """Клиника с тем же IDNO или ящиком, кроме скрытых и `allow` (свой кабинет добавляет филиал)."""
    want = canonical(email)
    domain = want.partition("@")[2]
    rows = con.execute("SELECT * FROM clinics WHERE declined_at IS NULL AND ((? <> '' AND idno = ?) "
                       "OR lower(email) LIKE ?) ORDER BY created_at, rowid", (idno, idno, "%@" + domain)).fetchall()
    for r in rows:
        if r["id"] not in allow and ((idno and r["idno"] == idno) or canonical(r["email"]) == want):
            return r
    return None


def device_owner(con: sqlite3.Connection, device: dict | None) -> sqlite3.Row | None:
    """Клиника, у которой этот компьютер уже записан во флоте (fleet.touch), — или None.
    Скрытая заявка не держит компьютер, как не держит IDNO и ящик (existing)."""
    if not device or not device.get("id"):
        return None
    return con.execute("SELECT c.* FROM devices d JOIN clinics c ON c.id = d.clinic_id "
                       "WHERE d.id=? AND c.declined_at IS NULL", (device["id"],)).fetchone()


def unpaid_trial(con: sqlite3.Connection, clinic_id: str) -> bool:
    """Пробный (или заявка без подписки), за который не заплачено ни разу — ни своей нотой, ни
    строкой общей ноты кабинета. Филиал из «Adaugă clinică» (plan не trial) сюда не входит."""
    sub = con.execute("SELECT plan FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()
    if sub is not None and sub["plan"] != "trial":
        return False
    return con.execute("SELECT 1 FROM payments WHERE status=? AND (clinic_id=? OR id IN "
                       "(SELECT payment_id FROM payment_lines WHERE clinic_id=?)) LIMIT 1",
                       (payments.PAID, clinic_id, clinic_id)).fetchone() is None


def device_kept(con: sqlite3.Connection, clinic: sqlite3.Row, device: dict | None, ip: str,
                who: str = "program") -> sqlite3.Row | None:
    """Код открыл неоплаченный пробный, а компьютер у ДРУГОЙ клиники → та клиника (перенос закрыт), иначе None."""
    owner = device_owner(con, device)
    if owner is None or owner["id"] == clinic["id"] or not unpaid_trial(con, clinic["id"]):
        return None
    db.audit(con, who, "trial_duplicate", None,
             f"reason=device: код к пробному {clinic['id']} ({clinic['name']}), {ip} — компьютер {device['id']} "
             f"уже у {owner['id']} ({owner['name']}), перенос отказан")
    return owner


# ---------- заявка ----------


def submit(con: sqlite3.Connection, f: dict, ip: str, who: str = "form",
           origin: str = ORIGIN_FORM, allow: set | frozenset = frozenset(),
           device: dict | None = None) -> tuple[str, sqlite3.Row | None]:
    """Заявка → (исход, клиника). Исход: DUPLICATE — уже есть, ничего не сделано;
    DEVICE_TAKEN — компьютер `device` уже у другой клиники, ничего не сделано (клиника — та);
    REQUESTED — заведена, ждёт админа; ISSUED — пробный выдан (письмо — `letter`); ADDED — заведена
    без пробного (NO_TRIAL), абонемент ставит вызывающий (account.start_paid).
    `origin` — форма сайта или программа: заявки из обеих ждут в одном списке.
    `allow` — клиники своего кабинета (existing); адрес — `f['address']`, если есть.
    `device` — личность машины из заголовков (fleet.from_request), только у программы."""
    old = existing(con, f["idno"], f["email"], allow)
    if old is not None:
        # без clinic_id: чужой текст не должен ложиться в карточку клиники
        db.audit(con, who, "trial_duplicate", None,
                 f"{f['name']}, IDNO {f['idno'] or '—'}, {f['email']}, {ip} — уже есть {old['id']} ({old['name']})")
        return DUPLICATE, old
    # компьютер чужой клиники второго пробного на новый ящик не получает; свою клинику он нашёл
    # выше (IDNO или ящик), сюда доходит только заявка, которая завела бы ДРУГУЮ
    owner = device_owner(con, device)
    if owner is not None and owner["id"] not in allow:
        db.audit(con, who, "trial_duplicate", None,
                 f"reason=device: {f['name']}, IDNO {f['idno'] or '—'}, {f['email']}, {ip} — компьютер "
                 f"{device['id']} уже у {owner['id']} ({owner['name']}), новой клинике отказано")
        return DEVICE_TAKEN, owner
    # телефон — только у новой: переустановка знакомой клиники выше уже получила свой код и без него
    if origin not in NO_TRIAL and (ask := phone(f["phone"])[1]):
        return ask, None
    cid = "c_" + secrets.token_hex(6)
    now = db.now_iso()
    con.execute("INSERT INTO clinics(id, name, idno, contact_name, email, phone, address, created_at, "
                "origin, requested_at, consent_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (cid, f["name"], f["idno"], f["contact_name"], f["email"], f["phone"], f.get("address", ""), now,
                 origin, now, now))
    db.audit(con, who, "trial_request", cid, f"{f['name']}, IDNO {f['idno'] or '—'}, {f['email']}, {ip}")
    # из кабинета на ящик вошедшего — ящик доказан входом: письмо о пробном не просит подтверждать
    from . import emailconf   # emailconf → trial: на уровне модуля замкнул бы круг
    emailconf.on_new_clinic(con, cid, who)
    clinic = con.execute("SELECT * FROM clinics WHERE id=?", (cid,)).fetchone()
    if origin in NO_TRIAL:
        return ADDED, clinic
    if mode() != MODE_AUTO:
        return REQUESTED, clinic
    valid, grace = license.trial_dates()
    try:
        license.issue(con, clinic, "trial", valid, grace, REASON.get(origin, REASON[ORIGIN_FORM]), who)
    except RuntimeError as e:
        # ключа выдачи нет: заявка остаётся заявкой, а не откатывается пятисотой
        db.audit(con, who, "trial_no_key", cid, str(e)[:200])
        return REQUESTED, clinic
    # письмо о пробном собирает вызывающий (`letter`), отправляет после commit и узнаёт исход у `mailed`
    return ISSUED, clinic


def letter(con: sqlite3.Connection, outcome: str, clinic: sqlite3.Row | None, who: str) -> list:
    """Письмо о выданном пробном → список для `box.add`; собрать в транзакции заявки: код ящика — запись."""
    return [(True, license.letter_latest(con, clinic, who))] if outcome == ISSUED else []


def mailed(outcome: str, clinic: sqlite3.Row, code: str, who: str) -> str:
    """Исход заявки после отправки письма (`code` — `box.code` из payments.outbox): пробный выдан,
    а письмо не ушло → ISSUED_UNMAILED и строка `mail_failed` в журнале — как раньше, только своей
    короткой транзакцией: заявка и файл уже закоммичены и отказом почты не откатываются."""
    if outcome != ISSUED or not code:
        return outcome
    try:
        with db.connect(immediate=True) as con:
            db.audit(con, who, "mail_failed", clinic["id"], f"пробный из формы не ушёл: {code}")
    except sqlite3.Error:
        pass                # строка журнала — не причина отвечать заявке ошибкой
    return ISSUED_UNMAILED


def notify(clinic: sqlite3.Row, outcome: str, ip: str, fields: dict | None = None,
           origin: str = ORIGIN_FORM) -> str:
    """Письмо на DP_TRIAL_NOTIFY о заявке — как вышло; отказ почты не ломает заявку."""
    subject, body = mail.trial_notice(clinic, outcome, ip, fields, origin)
    try:
        return mail.send(config.TRIAL_NOTIFY, subject, body)
    except (RuntimeError, OSError, ValueError):
        return ""


def acknowledge(clinic: sqlite3.Row) -> str:
    """Клинике в режиме approve: заявка принята, файл придёт (из программы — программа
    активируется сама). Отказ почты — молча."""
    subject, body = mail.trial_received(clinic["name"], license.TRIAL_DAYS, origin=clinic["origin"])
    try:
        return mail.send(clinic["email"], subject, body)
    except (RuntimeError, OSError, ValueError):
        return ""


# ---------- код на e-mail: новый компьютер той же клиники ----------


def _code_hash(vid: str, code: str) -> str:
    return hashlib.sha256(f"{vid}:{code}".encode("utf-8")).hexdigest()


def asker(who: str, ip: str) -> str:
    """Кто просит код: `who` и сеть адреса (bucket). Повтор узнаётся только у того же просителя:
    код, который попросила программа, не достаётся Google-аккаунту кабинета (его ошибки жгли бы
    чужой код), и второй компьютер клиники с другого адреса получает свой."""
    return f"{who}|{bucket(ip)}"


def new_code(con: sqlite3.Connection, clinic: sqlite3.Row, ip: str, who: str = "program") -> tuple[str, str]:
    """Код → (verify_id, код); (verify_id, '') — повтор в CODE_REPEAT, письма нет; ('', '') — нет ящика или лимит."""
    now = datetime.now(timezone.utc)
    by = asker(who, ip)
    again = con.execute("SELECT id FROM activation_codes WHERE clinic_id=? AND asked_by=? AND created_at >= ? "
                        "AND used_at IS NULL AND attempts < ? AND expires_at > ? ORDER BY created_at DESC LIMIT 1",
                        (clinic["id"], by, (now - CODE_REPEAT).strftime(db.TS), CODE_ATTEMPTS,
                         now.strftime(db.TS))).fetchone()
    if again is not None and clinic["email"]:
        db.audit(con, who, "code_repeat", clinic["id"], f"повтор за {int(CODE_REPEAT.total_seconds())} с: "
                                                        f"прежний код, без письма, {ip}")
        return again["id"], ""
    hour_ago = (now - timedelta(hours=1)).strftime(db.TS)
    recent = con.execute("SELECT count(*) FROM activation_codes WHERE clinic_id=? AND created_at > ?",
                         (clinic["id"], hour_ago)).fetchone()[0]
    if not clinic["email"] or recent >= CODES_PER_HOUR:
        db.audit(con, who, "code_limit", clinic["id"], ip)
        return "", ""
    vid = secrets.token_urlsafe(18)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    con.execute("INSERT INTO activation_codes(id, clinic_id, code_hash, created_at, expires_at, asked_by) "
                "VALUES(?,?,?,?,?,?)", (vid, clinic["id"], _code_hash(vid, code), now.strftime(db.TS),
                                        (now + CODE_TTL).strftime(db.TS), by))
    db.audit(con, who, "code_sent", clinic["id"], f"на {clinic['email']}, {ip}")
    return vid, code


def unsent(vid: str) -> None:
    """Письмо с кодом не ушло → код сжечь (своей короткой транзакцией, после почты): иначе повтор
    в CODE_REPEAT отдал бы verify_id кода, которого никто не получил, — и без письма."""
    try:
        with db.connect(immediate=True) as con:
            con.execute("UPDATE activation_codes SET attempts=? WHERE id=?", (CODE_ATTEMPTS, vid))
    except sqlite3.Error:
        pass                # не сожгли — повтор за окном всё равно получит новый


def verify_limited(ip: str) -> bool:
    """Больше VERIFY_PER_HOUR проверок кода с адреса за час — отказ (перебор кодов)."""
    now = time.time()
    _sweep(now)
    key = bucket(ip)
    stamps = [t for t in _verify_hits.get(key, []) if now - t < 3600]
    _verify_hits[key] = stamps + [now]
    return len(stamps) >= VERIFY_PER_HOUR


def check_code(con: sqlite3.Connection, vid: str, code: str, ip: str,
               who: str = "program") -> sqlite3.Row | None:
    """Верный живой код → клиника (код погашен); иначе None, и ошибка засчитана коду."""
    row = con.execute("SELECT * FROM activation_codes WHERE id=?", (vid,)).fetchone()
    now = datetime.now(timezone.utc)
    if (row is None or row["used_at"] or row["attempts"] >= CODE_ATTEMPTS
            or (db.parse_ts(row["expires_at"]) or now) <= now):
        return None
    if not hmac.compare_digest(row["code_hash"], _code_hash(vid, code)):
        con.execute("UPDATE activation_codes SET attempts = attempts + 1 WHERE id=?", (vid,))
        db.audit(con, who, "code_bad", row["clinic_id"], ip)
        return None
    con.execute("UPDATE activation_codes SET used_at=? WHERE id=?", (now.strftime(db.TS), vid))
    db.audit(con, who, "code_ok", row["clinic_id"], ip)
    # заявку скрыли, пока код шёл: токена скрытой клинике не будет (её IDNO и ящик свободны)
    return con.execute("SELECT * FROM clinics WHERE id=? AND declined_at IS NULL",
                       (row["clinic_id"],)).fetchone()

