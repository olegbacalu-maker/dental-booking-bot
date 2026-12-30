"""«Vizitele mele»: код `visit` — модель визита для страницы и телефона, ответ пациента, номера телефонов, обмен с программой."""
# вопрос включает сервер, когда sms.md принял SMS с этим кодом: до SMS и после переноса без новой SMS кнопок нет
from __future__ import annotations

import hmac
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta

from . import auth, catalog, config, db, fleet, license, plicuri, plink, sms, trial

VISIT = plink.VISIT
PAGE = "/app/vizita"
EARLY, ASK, PAST = "early", "ask", "past"
LATE = {"late10": 10, "late20": 20, "late30": 30}
INTIME = "intime"
MARK = "vizita"                         # вид подписи формы (auth.form_mark)
ITEMS_MAX = 200                         # визитов в одном /v1/link/new, set и номеров в close
AHEAD_MAX = timedelta(days=400)
NR_MAX = 10                             # номеров в одном запросе телефона
NR_KEEP = timedelta(days=180)           # номер без визитов
NR_PER_DAY = 200                        # новых номеров клиники за сутки
LIST_MAX = 100
BODY_MAX = 4 * 1024
PER_HOUR = {"list": 600, "keep": 30, "drop": 120}
IOS_KEEP = False                        # хранить на iPhone: до пробы на живом телефоне закрыто
VISITS = False                          # раздел «Vizitele mele» на «Clinica mea»: включают при выкатке
KEEP_FROM: str | None = None            # версия программы, которая читает номер из заявки
DEAD = "Abonamentul clinicii nu este activ — vizitele nu se trimit pe pagină."
HTTP = {"viz_bad": 400, "origin": 403, "viz_gone": 404, "viz_off": 409, "viz_limit": 429}


def _ts(at: datetime) -> str:
    return at.strftime(db.TS)


def _marks(xs) -> str:
    return ",".join("?" * len(xs))


# ---------- модель ----------


def find(con: sqlite3.Connection, code: str, now: datetime) -> sqlite3.Row | None:
    """Визит, который ещё показывают: код этого вида и не прошло LINK_KEEP_DAYS с начала. Только чтение."""
    row = plink.lookup(con, plink.norm(code))
    return row if row is not None and row["kind"] == VISIT and _seen(row, now) else None


def _seen(row: sqlite3.Row, now: datetime) -> bool:
    until = db.parse_ts(row["until"])
    return until is not None and now < until + timedelta(days=config.LINK_KEEP_DAYS)


def _card(con: sqlite3.Connection, clinic_id: str, now: datetime) -> str:
    """Код карточки каталога, которую сейчас видят пациенты, или ''."""
    row = con.execute("SELECT c.*, x.code AS card FROM clinics c JOIN card_codes x ON x.clinic_id=c.id WHERE c.id=?",
                      (clinic_id,)).fetchone()
    return row["card"] if catalog.ON and row is not None and not catalog.hidden(con, row, now) else ""


def view(con: sqlite3.Connection, row: sqlite3.Row, now: datetime) -> dict:
    """Модель визита — одна странице и телефону, готовый JSON. Только чтение."""
    start = db.parse_ts(row["until"])
    shut, past = row["state"] == plink.CLOSED, now >= start
    can = (not shut and not past and bool(row["ask_at"]) and row["ask_at"] <= _ts(now)
           and plink.answers(con, row["clinic_id"], now))
    if shut:
        state = plink.CLOSED
    elif past:
        state = PAST
    elif row["state"] in plink.ANSWERS:
        state = row["state"]
    else:
        state = ASK if can else EARLY
    days = (sms.local(start).date() - sms.local(now).date()).days
    moved = bool(row["moved"]) and state in (EARLY, ASK)
    call = ""
    if state == EARLY:
        call = "moved" if moved else "eve" if days <= 1 else ""
    elif state == plink.YES and not can:
        call = "eve"
    card = _card(con, row["clinic_id"], now)
    return {"cod": row["code"], "lang": row["lang"] if row["lang"] in plink.LANGS else "ro",
            "name": row["label"], "tel": row["phone"], "clinic": card,
            "start": "" if shut else row["until"], "state": state,
            "at": (row["answered_at"] or "") if state in plink.ANSWERS else "",
            "can": can, "late": row["late"] if state == plink.YES else 0,
            "can_late": can and days == 0 and state != plink.NO,
            "moved": moved, "call": call, "way": bool(row["way"]) and bool(card) and not shut}


def keep(seen: dict, ua: str) -> bool:
    """Предлагать ли «Da, păstrează-le aici» этому браузеру."""
    return seen["state"] not in (plink.CLOSED, PAST) and (IOS_KEEP or not re.search(r"iPhone|iPad|iPod", ua or ""))


def keep_offer(con: sqlite3.Connection, clinic_id: str) -> bool:
    """Предлагать ли хранение в форме заявки: номер прочтёт программа того компьютера, который забирает заявки."""
    if KEEP_FROM is None:
        return False
    row = con.execute("SELECT d.version FROM app_keys k JOIN devices d ON d.id=k.device WHERE k.clinic_id=?",
                      (clinic_id,)).fetchone()
    return row is not None and bool(row["version"]) and not fleet.behind(row["version"], KEEP_FROM)


# ---------- ответ ----------


def mark(code: str, now: datetime) -> str:
    return auth.form_mark(MARK, code, int(now.timestamp() // 86400))


def mark_ok(code: str, given, now: datetime) -> bool:
    """Подпись этих суток или прошлых: страницу открыли до полуночи, нажали после."""
    return (isinstance(given, str) and given.isascii()
            and any(hmac.compare_digest(given, mark(code, now - timedelta(days=d))) for d in (0, 1)))


def respond(con: sqlite3.Connection, code: str, what: str, seen: str, now: datetime) -> tuple[sqlite3.Row | None, bool]:
    """Ответ пациента на час `seen` (в транзакции immediate вызывающего): (строка, принят ли ответ); повтор — тихий успех."""
    row = find(con, code, now)
    if row is None:
        return None, False
    v = view(con, row, now)
    if not v["can"] or seen != v["start"]:
        return row, False
    if what in plink.ANSWERS:
        state, late = what, 0
    elif what in LATE and v["can_late"]:
        state, late = plink.YES, LATE[what]
    elif what == INTIME and v["state"] == plink.YES:
        state, late = plink.YES, 0
    else:
        return row, False
    if (state, late) != (row["state"], row["late"]):
        con.execute("UPDATE links SET state=?, late=?, seq=?, answered_at=? WHERE code=?",
                    (state, late, plink.bump(con, row["clinic_id"], row["label"], now), _ts(now), row["code"]))
    return plink.lookup(con, row["code"]), True


# ---------- SMS включает вопрос ----------


def in_text(con: sqlite3.Connection, clinic_id: str, text: str) -> list[tuple[str, str]]:
    """Коды визитов этой клиники, на которые ведут ссылки в тексте SMS, — с нынешним началом. Только чтение."""
    codes = re.findall(rf"https://{re.escape(config.LINK_HOST)}/([A-HJ-NP-Z2-9]{{6}})(?![A-Za-z0-9])", text)
    if not codes:
        return []
    return [(r["code"], r["until"]) for r in
            con.execute(f"SELECT code, until FROM links WHERE clinic_id=? AND kind=? AND code IN ({_marks(codes)})",
                        (clinic_id, VISIT, *codes))]


def ask(con: sqlite3.Connection, codes: list[tuple[str, str]], now: datetime) -> None:
    """SMS с этими кодами ушла или могла уйти: включить вопрос. Начало сменилось, пока SMS шла, — она о прежнем часе."""
    for code, until in codes:
        con.execute("UPDATE links SET ask_at=? WHERE code=? AND until=? AND ask_at=''", (_ts(now), code, until))


# ---------- программа ----------


def refused(con: sqlite3.Connection, clinic_id: str, now: datetime) -> bool:
    """Визиты на странице — у любой живой подписки; ссылку в SMS режет ещё и модуль SMS."""
    sub = con.execute("SELECT valid_until, grace_days FROM subscriptions WHERE clinic_id=?", (clinic_id,)).fetchone()
    return sub is None or plink.revoked(con, clinic_id) or license.state(db.parse_ts(sub["valid_until"]), sub["grace_days"] or 0, now) not in ("active", "grace")


def _item(raw, now: datetime) -> dict | None:
    """Состояние одного визита из запроса программы или None."""
    if not isinstance(raw, dict):
        return None
    until, asked, nr = plink.ts_of(raw.get("until")), raw.get("ask_at") or "", raw.get("nr") or ""
    if until is None or until > now + AHEAD_MAX or not isinstance(raw.get("way", False), bool):
        return None
    if (asked and plink.ts_of(asked) is None) or (nr and not plicuri.id_ok(nr)):
        return None
    return {"until": _ts(until), "ask_at": min(asked, _ts(now)), "way": int(raw.get("way", False)), "nr": nr}


def _items(raw, one) -> list[dict] | None:
    if not isinstance(raw, list) or not 1 <= len(raw) <= ITEMS_MAX:
        return None
    out = [one(x) for x in raw]
    return out if all(x is not None for x in out) else None


def clean_new(body: dict, now: datetime) -> dict | None:
    """Тело `/v1/link/new` вида `visit` → {label, phone, items} или None (link_bad)."""
    def one(raw) -> dict | None:
        f = _item(raw, now)
        if f is None or f["until"] <= _ts(now) or raw.get("lang") not in plink.LANGS:
            return None
        return {**f, "lang": raw["lang"]}

    who, items = plink.clean_clinic(body), _items(body.get("items"), one)
    return {**who, "items": items} if who is not None and items is not None else None


def clean_set(body: dict, now: datetime) -> list[dict] | None:
    def one(raw) -> dict | None:
        f = _item(raw, now)
        code = plink.norm(raw.get("code")) if f is not None else ""
        return {**f, "code": code} if plink.CODE_RE.match(code) else None

    return _items(body.get("items"), one)


def clean_nr(raw, most: int) -> list[str] | None:
    """Номера телефонов из запроса без повторов; поля нет — пусто."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > most or not all(plicuri.id_ok(x) for x in raw):
        return None
    return list(dict.fromkeys(raw))


def _known(con: sqlite3.Connection, clinic_id: str, items: list[dict]) -> tuple[set[str], list[str]]:
    """Номера запроса: (живые у этой клиники, которых нет). Незнакомый номер сервер не заводит."""
    asked = list(dict.fromkeys(f["nr"] for f in items if f["nr"]))
    have = {r[0] for r in con.execute(f"SELECT nr FROM link_phones WHERE clinic_id=? AND nr IN ({_marks(asked)})",
                                      (clinic_id, *asked))}
    return have, [nr for nr in asked if nr not in have]


def issue(con: sqlite3.Connection, clinic_id: str, f: dict, now: datetime) -> tuple[str, dict]:
    """Коды визитов по порядку (в транзакции immediate вызывающего): ('', {codes, nr_gone}) или ('link_limit', {})."""
    if plink.over_daily(con, clinic_id, len(f["items"]), now):
        return "link_limit", {}
    plink.sign(con, clinic_id, f["label"], f["phone"], now)
    have, gone = _known(con, clinic_id, f["items"])
    codes = []
    for it in f["items"]:
        code, nr = plink.fresh(con), it["nr"] if it["nr"] in have else ""
        # ответ на new может потеряться: код с номером уже виден пациенту, и программа узнаёт о нём из inbox
        seq = plink.bump(con, clinic_id, f["label"], now) if nr else 0
        con.execute("INSERT INTO links(code, clinic_id, kind, lang, seq, until, created_at, ask_at, way, nr) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (code, clinic_id, VISIT, it["lang"], seq, it["until"], _ts(now), it["ask_at"], it["way"], nr))
        codes.append(code)
    return "", {"codes": codes, "nr_gone": gone}


def put(con: sqlite3.Connection, clinic_id: str, items: list[dict], now: datetime) -> dict:
    """`/v1/link/set`: нынешнее состояние визитов (в транзакции immediate вызывающего); повтор безвреден."""
    have, lost = _known(con, clinic_id, items)
    done, gone = 0, []
    for it in items:
        row = con.execute("SELECT * FROM links WHERE code=? AND clinic_id=? AND kind=?",
                          (it["code"], clinic_id, VISIT)).fetchone()
        if row is None:
            gone.append(it["code"])
            continue
        if it["until"] != row["until"]:
            # ответ был на прежний час; `ask_at` вместе с новым часом — SMS о нём уже у пациента, и плашка переноса лишняя
            con.execute("UPDATE links SET until=?, ask_at=?, moved=?, state=?, late=0, answered_at=NULL WHERE code=?",
                        (it["until"], it["ask_at"], int(not it["ask_at"]), plink.OPEN, row["code"]))
        else:
            if not row["ask_at"] and it["ask_at"]:
                con.execute("UPDATE links SET ask_at=? WHERE code=?", (it["ask_at"], row["code"]))
            if row["state"] == plink.CLOSED and it["until"] > _ts(now):
                con.execute("UPDATE links SET state=?, late=0, answered_at=NULL WHERE code=?", (plink.OPEN, row["code"]))
        # пустой номер — «программа ещё не знает»: пациент мог включить хранение только что
        con.execute("UPDATE links SET way=?, nr=? WHERE code=?",
                    (it["way"], it["nr"] if it["nr"] in have else row["nr"], row["code"]))
        done += 1
    return {"done": done, "gone": gone, "nr_gone": lost}


# ---------- телефон ----------


def refuse(code: str) -> tuple[int, dict]:
    return HTTP[code], {"ok": False, "code": code}


def listing(con: sqlite3.Connection, nrs: list[str], now: datetime) -> dict:
    """Визиты этого телефона по времени и номера, которых на сервере уже нет. Только чтение."""
    have = {r[0] for r in con.execute(f"SELECT nr FROM link_phones WHERE nr IN ({_marks(nrs)})", nrs)}
    rows = con.execute(f"SELECT code FROM links WHERE kind=? AND nr IN ({_marks(nrs)}) AND until>? ORDER BY until, code LIMIT ?",
                       (VISIT, *nrs, _ts(now - timedelta(days=config.LINK_KEEP_DAYS)), LIST_MAX)).fetchall()
    out = []
    for r in rows:
        row = plink.lookup(con, r["code"])
        v = view(con, row, now)
        out.append({**v, "nr": row["nr"], "t": mark(row["code"], now) if v["can"] else ""})
    return {"ok": True, "vizite": out, "gone": [nr for nr in nrs if nr not in have]}


def hold(con: sqlite3.Connection, body: dict, now: datetime) -> tuple[int, dict]:
    """«Păstrează»: номер этого телефона для одной клиники, прежний или новый (в транзакции immediate вызывающего)."""
    own = clean_nr(body.get("nr"), NR_MAX)
    cod, card = body.get("cod"), body.get("clinica")
    if own is None or isinstance(cod, str) == isinstance(card, str):
        return refuse("viz_bad")
    row = None
    if isinstance(cod, str):
        row = find(con, cod, now)
        if row is None or row["state"] == plink.CLOSED or _ts(now) >= row["until"]:
            return refuse("viz_gone")
        cid, name, card = row["clinic_id"], row["label"], _card(con, row["clinic_id"], now)
    else:
        shown = catalog.by_code(con, card, now) if catalog.ON else None
        if shown is None:
            return refuse("viz_gone")
        cid, name, card = catalog.row_of(con, card)["id"], shown["name"], shown["code"]
        if not keep_offer(con, cid):
            return refuse("viz_off")
    mine = con.execute(f"SELECT nr FROM link_phones WHERE clinic_id=? AND nr IN ({_marks(own)}) ORDER BY at DESC LIMIT 1",
                       (cid, *own)).fetchone()
    if mine is not None:
        nr = mine["nr"]
    else:
        made = con.execute("SELECT count(*) FROM link_phones WHERE clinic_id=? AND at>?",
                           (cid, _ts(now - timedelta(days=1)))).fetchone()[0]
        if made >= NR_PER_DAY:
            return refuse("viz_limit")
        nr = secrets.token_urlsafe(16)
        con.execute("INSERT INTO link_phones(nr, clinic_id, at, last_at) VALUES(?,?,?,?)", (nr, cid, _ts(now), _ts(now)))
    if row is not None and row["nr"] != nr:
        con.execute("UPDATE links SET nr=?, seq=? WHERE code=?", (nr, plink.bump(con, cid, name, now), row["code"]))
    return 200, {"ok": True, "nr": nr, "clinica": card, "nume": name}


def drop(con: sqlite3.Connection, nrs: list[str], clinic_id: str = "") -> None:
    """Стереть номера сразу (в транзакции immediate вызывающего); у программы — только номера своей клиники."""
    own = " AND clinic_id=?" if clinic_id else ""
    args = (*nrs, clinic_id) if clinic_id else tuple(nrs)
    con.execute(f"UPDATE links SET nr='' WHERE nr IN ({_marks(nrs)}){own}", args)
    con.execute(f"DELETE FROM link_phones WHERE nr IN ({_marks(nrs)}){own}", args)


def purge(con: sqlite3.Connection, now: datetime) -> int:
    """Стереть номера, у которых NR_KEEP не было визита. Звать до `plink.purge`: он стирает коды, по которым виден последний визит."""
    con.execute("UPDATE link_phones SET last_at=MAX(last_at, COALESCE((SELECT MAX(l.until) FROM links l "
                "WHERE l.nr=link_phones.nr AND l.state<>? AND l.until<=?), ''))", (plink.CLOSED, _ts(now)))
    n = con.execute("DELETE FROM link_phones WHERE last_at<? AND NOT EXISTS(SELECT 1 FROM links l "
                    "WHERE l.nr=link_phones.nr AND l.state<>? AND l.until>?)",
                    (_ts(now - NR_KEEP), plink.CLOSED, _ts(now))).rowcount
    con.execute("UPDATE links SET nr='' WHERE nr<>'' AND nr NOT IN (SELECT nr FROM link_phones)")
    return n


# ---------- пределы по адресу: только память процесса ----------

_hits: dict[tuple[str, str], list[float]] = {}
_swept = [0.0]


def limited(what: str, ip: str) -> bool:
    now, key = time.time(), (what, trial.bucket(ip))
    if now - _swept[0] > 60:
        for k in [k for k, v in list(_hits.items()) if now - v[-1] >= 3600]:
            _hits.pop(k, None)
        _swept[0] = now
    stamps = [t for t in _hits.get(key, ()) if now - t < 3600]
    if len(stamps) >= PER_HOUR[what]:
        return True
    _hits[key] = [*stamps, now]
    return False
