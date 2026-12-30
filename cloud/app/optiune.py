"""Опция «телефон сотрудника»: кому положена копия на сервере и до какого дня, принято ли приложение, письмо и стирание по сроку."""
# право не хранится, а считается из подписки при каждом обращении: записанное разошлось бы с оплатой, отзывом и «Вернуть»
from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timedelta

from . import contracts, db, mail, terms, tiers

NU_E, PLATITA, GRATIE, SUSPENDATA, STEARSA = "nu_e", "platita", "gratie", "suspendata", "stearsa"
DESCHISE = (PLATITA, GRATIE)
TINE_FOR = timedelta(days=30)       # закрытая копия лежит столько: приложение, п. 10.3
SCRIE_LA = timedelta(days=23)       # письмо — через столько после закрытия
DUPA_SCRISOARE = timedelta(days=7)  # раньше этого после письма не стирать
ACORD_DIN = "27.12.2026"            # самая ранняя версия приложения, которой достаточно; новые данные в копии — поднять
WHO = "daily"

ACCEPTAT, ACORD_VECHI, ACORD_LIPSA = "acord_ok", "acord_vechi", "acord_lipsa"


def _ts(at: datetime) -> str:
    return at.strftime(db.TS)


def rand(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM copie_opt WHERE clinic_id=?", (clinic_id,)).fetchone()


def _pune(con: sqlite3.Connection, clinic_id: str, col: str, value: str) -> None:
    con.execute(f"INSERT INTO copie_opt(clinic_id, {col}) VALUES(?,?) ON CONFLICT(clinic_id) DO UPDATE SET {col}=excluded.{col}",
                (clinic_id, value))


# ---------- право ----------


def _are_copie(con: sqlite3.Connection, clinic_id: str) -> bool:
    return con.execute("SELECT 1 FROM copii WHERE clinic_id=? AND loc<>'' AND stare<>'se_sterge'", (clinic_id,)).fetchone() is not None


def stinsa(con: sqlite3.Connection, clinic_id: str) -> bool:
    """Копию включали, а сейчас её нет: клиника закрыла телефоны все разом."""
    opt = rand(con, clinic_id)
    return opt is not None and opt["on_at"] is not None and not _are_copie(con, clinic_id)


def drept(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict:
    """{st, pana_la, inchis_la, sterge_la}: оплачено до, телефоны закрыты с, копию сотрут не раньше."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    opt, lies, pana = rand(con, clinic["id"]), _are_copie(con, clinic["id"]), tiers.copie_pana(sub)
    started = db.parse_ts(opt["on_at"]) if opt is not None else None
    if pana is not None:
        inchis = pana + timedelta(days=int(sub["grace_days" if tiers.copie(sub) else "copie_gratie"] or 0))
    elif lies:
        # дня включения нет у копии, которая старше таблицы опции; считать от «сейчас» — месяц не кончился бы никогда
        inchis = started or db.parse_ts(clinic["created_at"]) or now
    else:
        return {"st": NU_E, "pana_la": None, "inchis_la": None, "sterge_la": None}
    # отозвана или в архиве — закрыта в тот же день, без льготы; вернули — счёт прежний
    inchis = min([inchis, *(at for k in ("revoked_at", "archived_at") if (at := db.parse_ts(clinic[k])) is not None)])
    wrote = scris(opt, inchis)
    sterge = max(inchis + TINE_FOR, (wrote or now) + DUPA_SCRISOARE)
    if now < inchis:
        st = PLATITA if pana is not None and now < pana else GRATIE
    else:
        st = SUSPENDATA if lies else STEARSA if started is not None else NU_E
    return {"st": st, "pana_la": pana, "inchis_la": inchis, "sterge_la": sterge}


def scris(opt: sqlite3.Row | None, inchis: datetime) -> datetime | None:
    """Когда ушло письмо об этом закрытии; письмо о прошлом, после которого заплатили, не в счёт."""
    at = db.parse_ts(opt["warned_at"]) if opt is not None else None
    return at if at is not None and at >= inchis else None


def refuz(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> str:
    """Почему телефонам закрыто: '' — открыто; `opt_off` — только когда копии уже нет: по нему стирают и телефон, и программа."""
    st = drept(con, clinic, now)["st"]
    return "" if st in DESCHISE else "opt_neplatit" if st == SUSPENDATA else "opt_off"


def pornita(con: sqlite3.Connection, clinic_id: str, now: datetime) -> None:
    """Копию включили: день первого включения остаётся навсегда."""
    con.execute("INSERT INTO copie_opt(clinic_id, on_at) VALUES(?,?) ON CONFLICT(clinic_id) DO UPDATE SET on_at=COALESCE(on_at, excluded.on_at)",
                (clinic_id, _ts(now)))


# ---------- приложение «Acord privind copia pe server» ----------


def acord(con: sqlite3.Connection, clinic_id: str) -> sqlite3.Row | None:
    """Акт клиники о приложении, если принятой версии достаточно; иначе None."""
    opt = rand(con, clinic_id)
    row = terms.get(con, clinic_id, opt["acord_id"]) if opt is not None else None
    good = row is not None and row["source"] == terms.SRC_COPIE and terms.version_key(row["version"]) >= terms.version_key(ACORD_DIN)
    return row if good else None


def accepta(con: sqlite3.Connection, clinic: sqlite3.Row, version: str, actor: str, ip: str, who: str) -> str:
    """Директор принял приложение в кабинете; `version` — та, что стояла на странице: принять можно только прочитанную."""
    pdf = contracts.provider_pdf(contracts.COPIE)
    now_v = contracts.version(contracts.COPIE)
    if pdf is None or terms.version_key(now_v) < terms.version_key(ACORD_DIN):
        return ACORD_LIPSA
    if version != now_v:
        return ACORD_VECHI
    have = acord(con, clinic["id"])
    if have is None or have["version"] != now_v:
        row = terms.record(con, clinic["id"], now_v, actor, terms.SRC_COPIE, ip, sha256=hashlib.sha256(pdf).hexdigest(), who=who)
        _pune(con, clinic["id"], "acord_id", row["id"])
    return ACCEPTAT


# ---------- письмо и стирание ----------


def expirate(con: sqlite3.Connection, now: datetime) -> list[str]:
    """Клиники, чья копия лежит, а право кончилось."""
    rows = con.execute("SELECT c.* FROM clinics c JOIN copii k ON k.clinic_id=c.id WHERE k.loc<>'' ORDER BY c.created_at, c.id").fetchall()
    return [c["id"] for c in rows if drept(con, c, now)["st"] == SUSPENDATA]


def _de_scris(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict | None:
    d = drept(con, clinic, now)
    due = d["st"] == SUSPENDATA and now >= d["inchis_la"] + SCRIE_LA and scris(rand(con, clinic["id"]), d["inchis_la"]) is None
    return d if due else None


def fara_adresa(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> bool:
    """Письму пора, а писать некуда: без письма копия не стирается, решает администратор."""
    return not clinic["email"] and _de_scris(con, clinic, now) is not None


def scrisoare(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime, who: str = WHO) -> mail.Letter | None:
    """Письмо о дне стирания — когда пора и ещё не ушло; `con` только читает, отметку ставит `anuntat`."""
    d = _de_scris(con, clinic, now)
    if d is None or not clinic["email"]:
        return None
    day = mail.ro_date(_ts(d["sterge_la"]))
    closed = bool(clinic["revoked_at"] or clinic["archived_at"])
    subject, body = mail.copie_letter(clinic["name"], day, closed)
    return mail.Letter(clinic["email"], subject, body, clinic["id"], who, f"копия на сервере: стирание {_ts(d['sterge_la'])[:10]},",
                       f"письмо о стирании копии клиники {clinic['id']}")


def anuntat(con: sqlite3.Connection, clinic_id: str, now: datetime) -> None:
    _pune(con, clinic_id, "warned_at", _ts(now))


def e_timpul(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> bool:
    """Пора ли стирать: месяц закрыта и неделя после письма; без письма — никогда."""
    d = drept(con, clinic, now)
    return d["st"] == SUSPENDATA and scris(rand(con, clinic["id"]), d["inchis_la"]) is not None and now >= d["sterge_la"]


def sterge(con: sqlite3.Connection, clinic_id: str, now: datetime, who: str = WHO) -> None:
    """Погасить копию и все телефоны клиники вместе с половинами PIN; файл уходит после COMMIT."""
    from . import copii, phones     # phones и copii спрашивают право здесь: наверху файла импорт замкнул бы круг
    copii.sterge(con, clinic_id)
    phones.opreste_tot(con, clinic_id, now, who, phones.VECHI)
    _pune(con, clinic_id, "sters_at", _ts(now))
    db.audit(con, who, "copie_stearsa", clinic_id, "право кончилось: копия и телефоны стёрты")
    db.after_commit(con, copii.curata)


# ---------- кабинет и админка ----------


def _platit(con: sqlite3.Connection, clinic_id: str) -> bool:
    """Платила ли клиника за опцию: своей нотой или строкой общей."""
    return con.execute("SELECT 1 FROM payments WHERE clinic_id=? AND status='paid' AND copie>0 UNION ALL SELECT 1 FROM payment_lines l "
                       "JOIN payments p ON p.id=l.payment_id WHERE l.clinic_id=? AND p.status='paid' AND l.copie>0 LIMIT 1",
                       (clinic_id, clinic_id)).fetchone() is not None


def _scoasa(con: sqlite3.Connection, clinic_id: str, sub: sqlite3.Row | None) -> bool:
    """Снята вручную среди оплаченного срока, и абонемент с тех пор не продлевали."""
    # снятое вручную закрыто без льготы — по ней и отличается от ушедшего своим сроком
    if sub is None or sub["copie"] or sub["copie_gratie"] or not (rest := tiers.copie_rest(sub)) or not _platit(con, clinic_id):
        return False
    return con.execute("SELECT 1 FROM payments p WHERE p.status='paid' AND p.paid_at>? AND p.kind IN ('license','cabinet') AND (p.clinic_id=? OR "
                       "EXISTS(SELECT 1 FROM payment_lines l WHERE l.payment_id=p.id AND l.clinic_id=?)) LIMIT 1",
                       (_ts(rest[-1][1]), clinic_id, clinic_id)).fetchone() is None


def vedere(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict:
    """Опция клиники для страниц: право и сроки, приложение, включена ли копия, сколько людей и сколько станет."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (clinic["id"],)).fetchone()
    k, opt = con.execute("SELECT * FROM copii WHERE clinic_id=?", (clinic["id"],)).fetchone(), rand(con, clinic["id"])
    n = tiers.persoane(sub, now)
    # ближайший день, после которого людей меньше; опция, ушедшая целиком, — не «меньше», а конец
    jos = next(((day, m) for q, day in tiers.copie_rest(sub) if q == n and day > now and 0 < (m := tiers.persoane(sub, day)) < n), None) \
        if tiers.copie(sub) else None
    doc = contracts.status(contracts.COPIE)
    lies = _are_copie(con, clinic["id"])
    return {**drept(con, clinic, now), "copie": tiers.copie(sub), "n": n, "jos": jos, "proba": sub is not None and sub["plan"] == "trial",
            "inchisa": bool(clinic["revoked_at"] or clinic["archived_at"]), "pornita": lies, "a_fost": opt is not None and opt["on_at"] is not None,
            "acord": acord(con, clinic["id"]), "doc": {**doc, "ok": doc["ok"] and terms.version_key(doc["version"]) >= terms.version_key(ACORD_DIN)},
            "bytes": k["bytes"] if lies else 0, "peste_la": db.parse_ts(k["peste_la"]) if lies else None,
            "fara_adresa": fara_adresa(con, clinic, now),
            "scoasa": _scoasa(con, clinic["id"], sub)}
