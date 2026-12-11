"""Кабинет из программы: кнопка «Deschide contul clinicii» — одноразовая короткая ссылка, вход только в свою клинику."""
# к IP вход не привязан: программа и браузер одной машины выходят в сеть по-разному (IPv4 и IPv6), и кнопка
# ломалась бы «иногда»; адрес только пишется в журнал
from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import Request

from . import account, auth, config, db

API_PATH = "/v1/cont-link"           # программа → ссылка (Bearer = renew_token клиники)
PATH = "/cont/intra"                 # одноразовый вход: /cont/intra/<id>
TTL = timedelta(minutes=5)
PER_HOUR = 20                        # ссылок одной клинике в час (как у оплаты)
# Маршруты кабинета, закрытые сессии кнопки целиком: все клиники кабинета и новые клиники в нём
# и вкладка телефона: приложение — вход по своему ящику, у сессии кнопки его нет; «Scoate» в «Cine are acces» — у
# кнопки нет и самой карточки: она не вход кабинета и не знает, чью почту убирает
DENY = ("/cont/clinica-noua", "/cont/nota-comuna", "/cont/telefon", "/cont/acces")
DENIED_MSG = "cont_program_only"


def _hash(lid: str) -> str:
    return hashlib.sha256(lid.encode("utf-8")).hexdigest()


def url_for(lid: str) -> str:
    return config.BASE_URL.rstrip("/") + f"{PATH}/{lid}"


def create(con: sqlite3.Connection, clinic: sqlite3.Row) -> tuple[str, str] | None:
    """Новая одноразовая ссылка клиники → (id, срок) или None: PER_HOUR за час уже выдано.
    Повтор не отдаёт прежнюю: id в базе только хешем, и каждое нажатие — своя ссылка."""
    now = datetime.now(timezone.utc)
    n = con.execute("SELECT count(*) FROM cont_links WHERE clinic_id=? AND created_at > ?",
                    (clinic["id"], (now - timedelta(hours=1)).strftime(db.TS))).fetchone()[0]
    if n >= PER_HOUR:
        return None
    lid = secrets.token_urlsafe(24)
    until = (now + TTL).strftime(db.TS)
    con.execute("INSERT INTO cont_links(id_hash, clinic_id, created_at, expires_at) VALUES(?,?,?,?)",
                (_hash(lid), clinic["id"], now.strftime(db.TS), until))
    return lid, until


def peek(con: sqlite3.Connection, lid: str) -> sqlite3.Row | None:
    """Клиника живой неоткрытой ссылки или None — только чтение (GET страницы входа)."""
    # гасит только POST: окно программы (WebView2) успевало открыть адрес раньше браузера Windows, и тот
    # получал 410; сканеры и предзагрузка форм не отправляют
    if not lid or len(lid) > 64:
        return None
    row = con.execute("SELECT clinic_id FROM cont_links WHERE id_hash=? AND used_at IS NULL AND expires_at > ?",
                      (_hash(lid), db.now_iso())).fetchone()
    if row is None:
        return None
    return con.execute("SELECT * FROM clinics WHERE id=? AND declined_at IS NULL", (row["clinic_id"],)).fetchone()


def use(con: sqlite3.Connection, lid: str, ip: str) -> sqlite3.Row | None:
    """Погасить ссылку → её клиника или None: неизвестна, истекла, уже открыта, клиника скрыта.
    Гасит условным UPDATE: два одновременных открытия — один вход."""
    if not lid or len(lid) > 64:
        return None
    h = _hash(lid)
    now = db.now_iso()
    cur = con.execute("UPDATE cont_links SET used_at=?, used_ip=? WHERE id_hash=? AND used_at IS NULL "
                      "AND expires_at > ?", (now, ip[:64], h, now))
    if cur.rowcount != 1:
        return None
    row = con.execute("SELECT clinic_id FROM cont_links WHERE id_hash=?", (h,)).fetchone()
    return con.execute("SELECT * FROM clinics WHERE id=? AND declined_at IS NULL", (row["clinic_id"],)).fetchone()


def session(con: sqlite3.Connection, request: Request) -> dict | None:
    """Сессия кнопки из куки → запись-заменитель учётной записи или None; клиника читается каждый раз — скрытая не пускает."""
    cid = auth.current_clinic_id(request)
    if not cid:
        return None
    c = con.execute("SELECT * FROM clinics WHERE id=? AND declined_at IS NULL", (cid,)).fetchone()
    if c is None:
        return None
    # ключи — как у строки accounts: кабинет читает acc[...] по месту; email — подпись в шапке и
    # «кто» в журнале и нотах (вход не по ящику — поэтому с пометкой)
    return {"id": f"{account.PROGRAM}:{c['id']}", "provider": account.PROGRAM, "subject": "",
            "email": f"{c['email'] or c['name']} · din program", "name": "", "clinic_id": c["id"],
            "created_at": c["created_at"], "last_login_at": ""}


def closed(path: str) -> bool:
    """Закрыт ли маршрут кабинета сессии кнопки (DENY): сам адрес или под ним."""
    return any(path == p or path.startswith(p + "/") for p in DENY)
