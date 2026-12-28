"""Ответ пациента ссылкой из SMS (Premium): коды `confirm` и `offer`, ответы, забор ответов программой."""
# код ↔ визит знает только программа: через сервер идут коды, ответы и подпись с телефоном КЛИНИКИ; `stop`
# окончателен — ни итог, ни закрытие не покажут отказавшемуся «rămâneți pe listă» (docs/dentpilot-2/cloud.md)
from __future__ import annotations

import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from . import config, db, license, offerstop, sms, tiers

UTC = timezone.utc
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LEN = 6
CODE_RE = re.compile(r"^[A-HJ-NP-Z2-9]{6}$")    # двойник в программе: bot/app/core/plink.py (test_plink.suite_wire_twin)
CONFIRM, OFFER, VISIT = "confirm", "offer", "visit"     # visit — vizite.py
KINDS = (CONFIRM, OFFER)
OPEN, YES, NO, CLOSED = "open", "yes", "no", "closed"
WANT, STOP, MOVED, TAKEN = "want", "stop", "moved", "taken"
STATES = (OPEN, YES, NO, WANT, STOP, MOVED, TAKEN, CLOSED)
ANSWERS = (YES, NO)
OFFER_ANSWERS = (WANT, NO, STOP)    # двойник в программе: bot/app/core/plink.py (test_plink.suite_wire_twin)
OFFER_RESULTS = (MOVED, TAKEN)      # то же
REPLIES = {CONFIRM: ANSWERS, OFFER: OFFER_ANSWERS}
# после этих состояний пациент ответить не может; страница печатает итог
SHUT = {CONFIRM: (CLOSED,), OFFER: (STOP, MOVED, TAKEN, CLOSED)}
# что программа забирает в inbox: только ответы пациента — итоги и закрытие она ставит сама
INBOX_STATES = (YES, NO, WANT, STOP)
LANGS = ("ro", "ru")
BATCH_MAX = 200          # кодов в одном /v1/link/new
CLOSE_MAX = 200          # кодов в одном /v1/link/close
RESULT_MAX = 200         # итогов в одном /v1/link/result
INBOX_MAX = 500          # перемен в одном ответе /v1/link/inbox (дальше — `more`)
UNTIL_MAX = timedelta(days=45)   # граница ответа не дальше: напоминание уходит накануне, не за месяцы
LABEL_MAX = 60
PHONE_MAX = 32
_PHONE_RE = re.compile(r"^[0-9+()\- ]*$")
CLINIC_COLUMNS = ("clinic_id", "label", "phone", "seq", "updated_at")
LINK_COLUMNS = ("code", "clinic_id", "kind", "lang", "state", "seq", "until", "created_at", "answered_at", "slot_at",
                "ask_at", "way", "late", "nr", "moved")

CODES = {
    "link_plan": (423, "Răspunsul pacientului prin link face parte din DentPilot Premium."),
    "link_off": (423, "Modulul SMS este oprit — linkurile de răspuns nu se emit."),
    "link_limit": (429, "Prea multe linkuri de răspuns azi — încercăm din nou mai târziu."),
    "link_bad": (400, "Cererea de linkuri nu este completă — actualizați programul."),
    "link_stop": (423, "SMS-urile despre locuri sunt oprite temporar de DentPilot."),
    "bad_json": (400, "Cererea nu a putut fi citită — actualizați programul."),
}


def answer(code: str, **extra) -> tuple[int, dict]:
    http, text = CODES[code]
    return http, {"ok": False, "code": code, "text": text, **extra}


def norm(code) -> str:
    """Код из адреса или запроса: строчные принимаются (пациент мог перепечатать ссылку)."""
    return code.strip().upper() if isinstance(code, str) else ""


# ---------- право ----------


def right(con: sqlite3.Connection, clinic_id: str, now: datetime) -> datetime | None:
    """До какого момента у клиники право sms_link — тем же правилом, что в её файле: срок и льгота подписки,
    вариант (tiers.link_until). Нет подписки, срок и льгота прошли, пробный, не Premium — None."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()
    if sub is None:
        return None
    valid = db.parse_ts(sub["valid_until"])
    if license.state(valid, sub["grace_days"] or 0, now) not in ("active", "grace"):
        return None
    return tiers.link_until(sub, valid + timedelta(days=sub["grace_days"] or 0), now)


def refused(con: sqlite3.Connection, clinic_id: str, now: datetime, kind: str = CONFIRM) -> str:
    """Почему новых кодов нет ('' — можно): без права — link_plan; модуль SMS выключен (тумблер, отзыв, токена
    sms.md нет, пакет не предложен) — link_off: SMS со ссылкой всё равно не ушла бы; код о месте при стоп-кране
    «SMS despre locuri» — link_stop (подтверждения визитов кран не трогает)."""
    if right(con, clinic_id, now) is None:
        return "link_plan"
    if sms.blocked(con, clinic_id, sms.account(con, clinic_id), now) in sms.CLOSED:
        return "link_off"
    if kind == OFFER and not offerstop.works(con, clinic_id)[offerstop.SMS]:
        return "link_stop"
    return ""


# ---------- выдача ----------


def _label(raw) -> str:
    return " ".join(raw.split())[:LABEL_MAX] if isinstance(raw, str) else ""


def ts_of(raw) -> datetime | None:
    return db.parse_ts(raw) if isinstance(raw, str) else None


def kind_of(body: dict) -> str:
    """Вид кода из запроса: нет поля — `confirm`; чужое слово — как есть, clean_new ответит link_bad."""
    kind = body.get("kind", CONFIRM)
    return kind if isinstance(kind, str) else ""


def clean_clinic(body: dict) -> dict | None:
    """Подпись и телефон КЛИНИКИ из запроса или None: 1..LABEL_MAX знаков; цифры, пробел, «+», скобки, дефис."""
    label, phone = _label(body.get("label")), body.get("phone", "")
    if not label or not isinstance(phone, str) or len(phone.strip()) > PHONE_MAX or not _PHONE_RE.match(phone):
        return None
    return {"label": label, "phone": " ".join(phone.split())}


def clean_new(body: dict, now: datetime) -> dict | None:
    """Поля `/v1/link/new` → {kind, until, slot, langs, label, phone} или None (link_bad). `until` — UTC с «Z», в
    будущем и не дальше UNTIL_MAX; у `offer` ещё `slot` — начало места, не раньше `until` и не дальше UNTIL_MAX
    (у `confirm` поле не читается); языки — только ro/ru, от 1 до BATCH_MAX; подпись — 1..LABEL_MAX знаков;
    телефон клиники — цифры, пробел, «+», скобки, дефис. Прочие поля запроса не читаются и не хранятся."""
    kind = kind_of(body)
    until = ts_of(body.get("until"))
    slot = ts_of(body.get("slot")) if kind == OFFER else None
    langs = body.get("langs")
    who = clean_clinic(body)
    if kind not in KINDS or until is None or not now < until <= now + UNTIL_MAX:
        return None
    if kind == OFFER and (slot is None or not until <= slot <= now + UNTIL_MAX):
        return None
    if not isinstance(langs, list) or not 1 <= len(langs) <= BATCH_MAX or any(x not in LANGS for x in langs):
        return None
    return {"kind": kind, "until": until, "slot": slot, "langs": langs, **who} if who is not None else None


def fresh(con: sqlite3.Connection) -> str:
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
        if con.execute("SELECT 1 FROM links WHERE code=?", (code,)).fetchone() is None:
            return code


def over_daily(con: sqlite3.Connection, clinic_id: str, n: int, now: datetime) -> bool:
    """Перейдёт ли клиника с `n` новыми кодами суточный потолок — общий на все виды."""
    day_ago = (now - timedelta(days=1)).strftime(db.TS)
    made = con.execute("SELECT count(*) FROM links WHERE clinic_id=? AND created_at>?", (clinic_id, day_ago)).fetchone()[0]
    return made + n > config.LINK_DAILY


def sign(con: sqlite3.Connection, clinic_id: str, label: str, phone: str, now: datetime) -> None:
    """Подпись и телефон клиники — последние присланные."""
    con.execute("INSERT INTO link_clinics(clinic_id, label, phone, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(clinic_id) DO UPDATE SET label=excluded.label, phone=excluded.phone, "
                "updated_at=excluded.updated_at", (clinic_id, label, phone, now.strftime(db.TS)))


def bump(con: sqlite3.Connection, clinic_id: str, label: str, now: datetime) -> int:
    """Номер новой перемены клиники — по нему программа забирает её из inbox."""
    con.execute("INSERT INTO link_clinics(clinic_id, label, phone, updated_at) VALUES(?, ?, '', ?) "
                "ON CONFLICT(clinic_id) DO NOTHING", (clinic_id, label, now.strftime(db.TS)))
    con.execute("UPDATE link_clinics SET seq=seq+1 WHERE clinic_id=?", (clinic_id,))
    return con.execute("SELECT seq FROM link_clinics WHERE clinic_id=?", (clinic_id,)).fetchone()[0]


def issue(con: sqlite3.Connection, clinic_id: str, f: dict, now: datetime) -> tuple[str, list[str]]:
    """Коды на напоминания (в транзакции immediate вызывающего): ('', коды по порядку языков) или
    ('link_limit', []). Подпись и телефон клиники — последние присланные: страница называет клинику так же,
    как SMS."""
    if over_daily(con, clinic_id, len(f["langs"]), now):
        return "link_limit", []
    at = now.strftime(db.TS)
    sign(con, clinic_id, f["label"], f["phone"], now)
    codes = []
    for lang in f["langs"]:
        code = fresh(con)
        con.execute("INSERT INTO links(code, clinic_id, kind, lang, until, created_at, slot_at) VALUES(?,?,?,?,?,?,?)",
                    (code, clinic_id, f["kind"], lang, f["until"].strftime(db.TS), at,
                     f["slot"].strftime(db.TS) if f["slot"] is not None else None))
        codes.append(code)
    return "", codes


# ---------- забор ответов и закрытие ----------


def inbox(con: sqlite3.Connection, clinic_id: str, after: int) -> dict:
    """Перемены клиники после `after`: последний ответ пациента каждого кода (yes / no у `confirm`, want / no /
    stop у `offer`) с номером перемены и временем; итоги и закрытие программа ставит сама — их здесь нет.
    `seq` — до какого номера программа может считать себя дочитавшей; `more` — есть ещё (взять с `after=seq`).
    Повторная доставка безвредна: ответ кода — состояние, не событие. `offer` — стоп-кран поставщика у этой
    клиники: программа переносит сама только при `auto: true`. У визита ещё час, на который ответили, минуты
    опоздания и номер телефона, и он бывает `open` — пациент только включил хранение."""
    marks = ",".join("?" * len(INBOX_STATES))
    rows = con.execute(f"SELECT * FROM links WHERE clinic_id=? AND seq>? "
                       f"AND (state IN ({marks}) OR (kind=? AND state=?)) ORDER BY seq LIMIT ?",
                       (clinic_id, max(0, after), *INBOX_STATES, VISIT, OPEN, INBOX_MAX + 1)).fetchall()
    more = len(rows) > INBOX_MAX
    rows = rows[:INBOX_MAX]
    if more:
        top = rows[-1]["seq"]
    else:
        lc = con.execute("SELECT seq FROM link_clinics WHERE clinic_id=?", (clinic_id,)).fetchone()
        top = max(after, lc["seq"] if lc is not None else 0)
    return {"ok": True, "seq": top, "more": more,
            "items": [{"code": r["code"], "seq": r["seq"], "state": r["state"], "at": r["answered_at"],
                       **({"until": r["until"], "late": r["late"], "nr": r["nr"]} if r["kind"] == VISIT else {})}
                      for r in rows],
            "offer": offerstop.works(con, clinic_id)}


def clean_codes(raw) -> list[str] | None:
    if not isinstance(raw, list) or len(raw) > CLOSE_MAX:
        return None
    codes = [norm(x) for x in raw]
    return codes if all(CODE_RE.match(x) for x in codes) else None


def close(con: sqlite3.Connection, clinic_id: str, codes: list[str]) -> int:
    """Программа закрыла коды (перенос, отмена, «Fără SMS», стирание пациента; у места — запись изменилась, право
    кончилось, место закрыто стойкой): страница скажет «изменено» / «Oferta nu mai este valabilă». Только свои
    коды; уже закрытые и `stop` не считаются."""
    if not codes:
        return 0
    marks = ",".join("?" * len(codes))
    return con.execute(f"UPDATE links SET state=? WHERE clinic_id=? AND state NOT IN (?, ?) AND code IN ({marks})",
                       (CLOSED, clinic_id, CLOSED, STOP, *codes)).rowcount


def clean_results(raw) -> list[tuple[str, str]] | None:
    """Тело `/v1/link/result` → [(код, moved | taken)] по порядку или None (link_bad)."""
    if not isinstance(raw, list) or len(raw) > RESULT_MAX:
        return None
    out = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        code, state = norm(item.get("code")), item.get("state")
        if not CODE_RE.match(code) or state not in OFFER_RESULTS:
            return None
        out.append((code, state))
    return out


def result(con: sqlite3.Connection, clinic_id: str, items: list[tuple[str, str]]) -> int:
    """Итог программы по кодам места (в транзакции immediate вызывающего). Ставится своему коду `offer` в open /
    want / no; чужой, другого вида, уже с итогом, закрытый, в `stop` или стёртый — молча мимо. Первый итог
    окончательный (в том числе внутри одного запроса); перемены `seq` нет — это не ответ пациента. → сколько
    поставлено."""
    done = 0
    for code, state in items:
        done += con.execute("UPDATE links SET state=? WHERE clinic_id=? AND kind=? AND code=? AND state IN (?, ?, ?)",
                            (state, clinic_id, OFFER, code, OPEN, WANT, NO)).rowcount
    return done


# ---------- страница пациента ----------


def lookup(con: sqlite3.Connection, code: str) -> sqlite3.Row | None:
    """Код с подписью и телефоном клиники — для страницы. Только чтение."""
    if not CODE_RE.match(code):
        return None
    return con.execute("SELECT l.*, COALESCE(lc.label, c.name) AS label, COALESCE(lc.phone, '') AS phone "
                       "FROM links l JOIN clinics c ON c.id = l.clinic_id "
                       "LEFT JOIN link_clinics lc ON lc.clinic_id = l.clinic_id WHERE l.code=?", (code,)).fetchone()


def alive(row: sqlite3.Row | None, now: datetime) -> bool:
    """Код отвечает: есть и визит ещё не начался. Закрытый — тоже «жив» (страница «изменено» с телефоном)."""
    until = db.parse_ts(row["until"]) if row is not None else None
    return until is not None and now < until


def accepts(row: sqlite3.Row, what: str) -> bool:
    """Примет ли код этот ответ: слово своего вида, код не в итоге; `stop` — только после «Nu» (страница
    показывает его там); тот же ответ ещё раз — не перемена."""
    kind, state = row["kind"], row["state"]
    if what not in REPLIES.get(kind, ()) or state in SHUT.get(kind, (CLOSED,)) or state == what:
        return False
    return not (what == STOP and state != NO)


def allowed(con: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> bool:
    """Есть ли у клиники право на ответ: ушла с Premium — программа ответов подтверждения уже не забирает."""
    return row["kind"] != CONFIRM or right(con, row["clinic_id"], now) is not None


def respond(con: sqlite3.Connection, code: str, what: str, now: datetime) -> tuple[sqlite3.Row | None, bool]:
    """Ответ пациента (в транзакции immediate вызывающего): (строка после ответа, сменился ли ответ). Тот же
    ответ ещё раз — тихий успех без новой перемены; закрытый, с итогом, прошедший код и чужое слово (`want` коду
    подтверждения, `yes` коду места) ответа не принимают."""
    row = lookup(con, code)
    if not alive(row, now) or not accepts(row, what) or not allowed(con, row, now):
        return row, False
    seq = bump(con, row["clinic_id"], row["label"], now)
    con.execute("UPDATE links SET state=?, seq=?, answered_at=? WHERE code=? AND state=?",
                (what, seq, now.strftime(db.TS), code, row["state"]))
    return lookup(con, code), True


# ---------- уборка ----------


def month_of(at: datetime) -> str:
    """«ГГГГ-ММ» по Кишинёву — тем же календарным месяцем, что считает SMS кабинет и админка."""
    return sms.local(at).strftime("%Y-%m")


def purge(con: sqlite3.Connection, now: datetime) -> int:
    """Ежедневная задача (в транзакции immediate вызывающего): стереть коды, чей визит начался больше
    LINK_KEEP_DAYS назад, — с ответами. Перед стиранием коды ложатся в месячные счётчики `link_stats` (клиника,
    месяц от `until`, вид, состояние): итог месяца в кабинете переживает коды, а кода, дня и часа в нём нет.
    → сколько стёрто."""
    edge = (now - timedelta(days=config.LINK_KEEP_DAYS)).strftime(db.TS)
    tally: dict[tuple[str, str, str, str], int] = {}
    for cid, kind, state, until in con.execute("SELECT clinic_id, kind, state, until FROM links WHERE until<?",
                                               (edge,)).fetchall():
        if kind == VISIT and state not in ANSWERS:
            continue
        key = (cid, month_of(db.parse_ts(until) or now), kind, state)
        tally[key] = tally.get(key, 0) + 1
    for (cid, month, kind, state), n in tally.items():
        con.execute("INSERT INTO link_stats(clinic_id, month, kind, state, n) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(clinic_id, month, kind, state) DO UPDATE SET n = n + excluded.n",
                    (cid, month, kind, state, n))
    return con.execute("DELETE FROM links WHERE until<?", (edge,)).rowcount


def month_stats(con: sqlite3.Connection, clinic_id: str, start: datetime, end: datetime) -> dict[tuple[str, str], int]:
    """Итог месяца клиники {(вид, состояние): число}: `start`/`end` — границы календарного месяца по Кишинёву
    (smsreport.month_bounds). Счётчики стёртых кодов плюс живые коды того же месяца: код либо ещё живой, либо уже
    в счётчике — двойного счёта нет, а итог виден без ожидания уборки. Ответ на странице визита — такое же
    подтверждение. Только чтение."""
    out: dict[tuple[str, str], int] = {}

    def add(kind: str, state: str, n: int) -> None:
        if kind == VISIT and state not in ANSWERS:
            return
        key = (CONFIRM if kind == VISIT else kind, state)
        out[key] = out.get(key, 0) + n

    for kind, state, n in con.execute("SELECT kind, state, n FROM link_stats WHERE clinic_id=? AND month=?",
                                      (clinic_id, month_of(start))).fetchall():
        add(kind, state, n)
    for kind, state, n in con.execute("SELECT kind, state, count(*) FROM links WHERE clinic_id=? AND until>=? "
                                      "AND until<? GROUP BY kind, state",
                                      (clinic_id, start.strftime(db.TS), end.strftime(db.TS))).fetchall():
        add(kind, state, n)
    return out
