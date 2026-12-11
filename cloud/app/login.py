"""Вход в кабинет без Google: код на e-mail, без пароля; дальше — как у Google-входа (account.login_email)."""
# ответ на запрос кода одинаков для любого годного ящика — страница не оракул о том, кто зарегистрирован; таблица
# своя, не activation_codes: тот код привязан к клинике, а ящика у клиники при входе может ещё не быть
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from . import db, trial

PROVIDER = "email"
CODE_TTL = trial.CODE_TTL
CODE_ATTEMPTS = trial.CODE_ATTEMPTS
CODES_PER_HOUR = 3               # кодов на один ящик в час
REQUESTS_PER_HOUR = 10           # запросов кода с одного адреса (IPv6 — /64) в час
_hits: dict[str, list[float]] = {}
_swept = [0.0]                    # когда в последний раз выметали ключи, которые больше не приходят


def email_ok(email: str) -> bool:
    return bool(email) and len(email) <= trial.EMAIL_MAX and bool(trial._EMAIL.match(email))


def request_limited(ip: str) -> bool:
    """Больше REQUESTS_PER_HOUR запросов кода с адреса за час — отказ (перебор ящиков)."""
    now = time.time()
    key = trial.bucket(ip)
    if now - _swept[0] >= 60:
        # ключ чистится только своим адресом — адреса, что больше не приходят, копились бы
        # навсегда (ротация IPv6 /64): раз в минуту выметаем всех, чья последняя отметка старше часа
        for k in [k for k, v in _hits.items() if not v or now - v[-1] >= 3600]:
            del _hits[k]
        _swept[0] = now
    stamps = [t for t in _hits.get(key, []) if now - t < 3600]
    _hits[key] = stamps + [now]
    return len(stamps) >= REQUESTS_PER_HOUR


def _code_hash(vid: str, code: str) -> str:
    return hashlib.sha256(f"login:{vid}:{code}".encode("utf-8")).hexdigest()


def new_code(con: sqlite3.Connection, email: str, ip: str) -> tuple[str, str]:
    """Код для ящика → (verify_id, код) или ('', ''): лимит кодов на ящик за час.
    Письмо шлёт вызывающий — после транзакции."""
    canon = trial.canonical(email)
    now = datetime.now(timezone.utc)
    hour_ago = (now - timedelta(hours=1)).strftime(db.TS)
    recent = con.execute("SELECT count(*) FROM login_codes WHERE canon=? AND created_at > ?",
                         (canon, hour_ago)).fetchone()[0]
    if recent >= CODES_PER_HOUR:
        db.audit(con, email, "login_code_limit", None, ip)
        return "", ""
    vid = secrets.token_urlsafe(18)
    code = f"{secrets.randbelow(10 ** 6):06d}"
    con.execute("INSERT INTO login_codes(id, email, canon, code_hash, created_at, expires_at) "
                "VALUES(?,?,?,?,?,?)", (vid, email, canon, _code_hash(vid, code), now.strftime(db.TS),
                                        (now + CODE_TTL).strftime(db.TS)))
    db.audit(con, email, "login_code_sent", None, ip)
    return vid, code


def check_code(con: sqlite3.Connection, vid: str, code: str, ip: str) -> str | None:
    """Верный живой код → ящик, на который он ушёл (код погашен); иначе None, и
    ошибка засчитана коду."""
    row = con.execute("SELECT * FROM login_codes WHERE id=?", (vid,)).fetchone()
    now = datetime.now(timezone.utc)
    if (row is None or row["used_at"] or row["attempts"] >= CODE_ATTEMPTS
            or (db.parse_ts(row["expires_at"]) or now) <= now):
        return None
    if not hmac.compare_digest(row["code_hash"], _code_hash(vid, code)):
        con.execute("UPDATE login_codes SET attempts = attempts + 1 WHERE id=?", (vid,))
        db.audit(con, row["email"], "login_code_bad", None, ip)
        return None
    con.execute("UPDATE login_codes SET used_at=? WHERE id=?", (now.strftime(db.TS), vid))
    db.audit(con, row["email"], "login_code_ok", None, ip)
    return row["email"]
