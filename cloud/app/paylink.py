"""Страница оплаты `/plata/<id>` — из кнопки программы «Plătește acum» и из писем с нотой: только оплата этой клиники."""
# ссылка — не вход в кабинет: по ней не видно и не меняется ничего, кроме оплаты (и IDNO, без него абонемента нет);
# повторный запрос в пределах TTL возвращает ту же ссылку — строки не плодятся
from __future__ import annotations

import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from . import config, db, trial

PATH = "/plata"                  # страница оплаты: /plata/<id>
API_PATH = "/v1/pay-link"        # программа → ссылка (Bearer = renew_token клиники)
TTL = timedelta(hours=24)
POSTS_PER_HOUR = 20              # отправок формы с одного адреса в час
_hits: dict[str, list[float]] = {}
_swept = [0.0]                    # когда в последний раз выметали ключи, которые больше не приходят


def url_for(pid: str) -> str:
    return config.BASE_URL.rstrip("/") + f"{PATH}/{pid}"


def create(con: sqlite3.Connection, clinic: sqlite3.Row, who: str, ttl: timedelta = TTL,
           min_left: timedelta = timedelta(0)) -> sqlite3.Row:
    """Живая ссылка клиники — прежняя, если ей осталось больше `min_left`, иначе новая на `ttl`."""
    now = datetime.now(timezone.utc)
    live = con.execute("SELECT * FROM pay_links WHERE clinic_id=? AND expires_at > ? ORDER BY expires_at DESC LIMIT 1",
                       (clinic["id"], (now + min_left).strftime(db.TS))).fetchone()
    if live is not None:
        return live
    pid = secrets.token_urlsafe(18)
    con.execute("INSERT INTO pay_links(id, clinic_id, created_at, expires_at) VALUES(?,?,?,?)",
                (pid, clinic["id"], now.strftime(db.TS), (now + ttl).strftime(db.TS)))
    db.audit(con, who, "paylink_new", clinic["id"], f"ссылка оплаты до {(now + ttl).strftime(db.TS)}")
    return con.execute("SELECT * FROM pay_links WHERE id=?", (pid,)).fetchone()


# письмо с нотой ведёт сюда, а не на ссылку maib — та живёт минуты; письма периода идут ~6 недель (нота за 14 дней
# … режим чтения), поэтому срок долгий, и ссылка обновляется, когда ей остаётся меньше двух недель
MAIL_TTL = timedelta(days=45)
MAIL_MIN_LEFT = timedelta(days=14)


def for_mail(con: sqlite3.Connection, clinic: sqlite3.Row, who: str) -> str:
    """Адрес страницы оплаты клиники для письма."""
    return url_for(create(con, clinic, who, ttl=MAIL_TTL, min_left=MAIL_MIN_LEFT)["id"])


def lookup(con: sqlite3.Connection, pid: str) -> sqlite3.Row | None:
    """Клиника живой ссылки или None: неизвестна, истекла, клиника скрыта или её лицензия отозвана
    (revoke.py: оплата сняла бы отзыв — страница отвечает «ссылка не действует»)."""
    if not pid or len(pid) > 64:
        return None
    row = con.execute("SELECT * FROM pay_links WHERE id=?", (pid,)).fetchone()
    if row is None:
        return None
    now = datetime.now(timezone.utc)
    if (db.parse_ts(row["expires_at"]) or now) <= now:
        return None
    return con.execute("SELECT * FROM clinics WHERE id=? AND declined_at IS NULL AND revoked_at IS NULL",
                       (row["clinic_id"],)).fetchone()


def limited(ip: str) -> bool:
    """Больше POSTS_PER_HOUR отправок формы с адреса за час — отказ."""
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
    return len(stamps) >= POSTS_PER_HOUR
