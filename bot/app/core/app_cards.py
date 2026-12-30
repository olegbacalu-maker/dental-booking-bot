"""Карточки для телефонов сотрудников: какие есть, что какая пометка задевает и как их собрать; отправляет `app_copy`."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone

from .. import db
from .. import engine as eng
from . import doctor_groups, risks, visits

FISE, ZI = "fise", "zi:"            # имена ключей — те же, что у app_keys
AZI, MULT, INDEX = "azi", "mult", "index"      # зависит от дня и профиля; по одной на пациента; указатель картотеки
PROFIL = "profil"                   # пометка без строки в журнале: сменился профиль клиники или день
BACK = 31                           # дней назад у телефона
ALERTS = 6

Item = tuple[str, str, str]         # (имя ключа, вид, предмет)


@dataclass(frozen=True)
class Kind:
    """Вид карточек. `plan(con, пометка, значение)` — что пересобрать, `build(con, имя ключа, предмет)` — содержимое или None: предмета нет."""
    name: str
    build: Callable[[object, str, str], dict | None]
    plan: Callable[[object, str, str], Iterable[Item]]
    tables: tuple[str, ...]
    rank: Callable[[str], int]      # меньше — раньше в очереди
    fel: str


KINDS: dict[str, Kind] = {}


def kind(name: str, build, tables: tuple[str, ...], plan, rank=lambda _p: 9, fel: str = AZI) -> None:
    """Завести вид. `tables` — всё, что читает `build`; без триггеров копии таблицу брать нельзя."""
    if lost := set(tables) - set(db.COPY_MARKS):
        raise ValueError(f"{name}: {sorted(lost)}")
    KINDS[name] = Kind(name, build, plan, tables, rank, fel)


def plan(con, k: str, v: str) -> set[Item]:
    """Карточки, которые задевает одна пометка."""
    return {it for x in KINDS.values() for it in x.plan(con, k, v)}


def fel(item: Item) -> str:
    return KINDS[item[1]].fel


def rank(item: Item) -> tuple:
    return KINDS[item[1]].rank(item[2]), item[2], item[0]


def build(con, item: Item) -> dict | None:
    return KINDS[item[1]].build(con, item[0], item[2])


def puls(at: int, gata: bool, rows: Iterable[tuple[str, str, int]]) -> dict:
    """Оглавление ключа: что у сервера уже лежит и с каким номером сборки."""
    return {"at": at, "gata": gata, "r": sorted([f"{vid}|{predmet}", n] for vid, predmet, n in rows)}


# ---------- общее ----------


def today() -> date:
    return datetime.now(eng.TZ).date()


def created(raw) -> str:
    """Отпечаток строки: после возврата базы из копии тот же номер мог достаться другому."""
    return hashlib.sha256(str(raw).encode()).hexdigest()[:8]


def full(d: dict) -> dict:
    """Пустых полей в карточке нет; ноль и False — не пустые."""
    return {k: v for k, v in d.items() if v is not None and v != "" and v != [] and v != {}}


def utc(d: date) -> str:
    """Полночь клиники в том виде, в каком база хранит время."""
    return datetime.combine(d, time(), eng.TZ).astimezone(timezone.utc).isoformat(timespec="seconds")


def local(raw: str) -> datetime:
    return datetime.fromisoformat(raw).astimezone(eng.TZ)


def ms(raw: str | None) -> int | None:
    return int(datetime.fromisoformat(raw).timestamp() * 1000) if raw else None


# ---------- clinica ----------


def _short(names: dict[str, str]) -> dict[str, str]:
    """«E. Rusu»; совпавшие короткие имена остаются полными — как в настройках услуг."""
    bare = {dk: re.sub(r"(?i)^dr\.?\s+", "", n).strip() for dk, n in names.items()}
    cut = {}
    for dk, n in bare.items():
        *first, last = n.split() or [""]
        cut[dk] = " ".join([*(f"{w[0]}." for w in first), last])
    seen = list(cut.values())
    return {dk: bare[dk] if seen.count(s) > 1 else s for dk, s in cut.items()}


def _clinica(_con, _imya: str, _predmet: str) -> dict:
    short, groups = _short(eng.DOCTORS), doctor_groups.live()
    med = [full({"id": dk, "nume": n, "scurt": short[dk], "activ": eng.DOCTOR_META[dk]["active"],
                  "cab": list(eng.doctor_rooms(dk)), "gr": next((g["name"] for g in groups if dk in g["doctors"]), "")})
           for dk, n in eng.DOCTORS.items()]
    serv = [full({"id": k, "nume": s["ro"], "dur": eng.svc_duration(k), "med": [dk for dk, _n in eng.allowed_doc_items(k)]})
            for k, s in eng.SERVICES.items() if eng.in_agenda(k)]
    return full({"nume": eng.CLINIC_NAME, "tel": eng.CLINIC_PHONE, **eng.locale_view(), "med": med, "orar": eng.orar_view(today()),
                  "cab": [{"id": k, "nume": n} for k, n in eng.ROOMS.items()], "serv": serv,
                  "pas": eng.START_STEP, "oferta": eng.OFFER_STEP})


def _clinica_plan(_con, k: str, _v: str) -> list[Item]:
    return [(FISE, "clinica", "")] if k in (db.COPY_ALL, PROFIL) else []


# ---------- zi ----------

ZI_TABLES = ("appointments", "patients", "appt_calls", "patient_alerts", "anamneza")

_VIZ = ("id", "created_at", "starts_at", "duration_min", "service_id", "service", "status", "result", "via", "called_at", "waiting_at",
        "arrived_at", "cancel_by", "x", "room_id", "comment", "source", "rez_id", "doctor_id", "doctor", "pid", "pcreated", "name",
        "phone", "birth_date", "birth_year")
_VIZ_SQL = ("SELECT a.id, a.created_at, a.starts_at, a.duration_min, a.service_id, a.service, a.status, c.result, c.via, c.at, "
            "a.waiting_at, a.arrived_at, a.cancel_by, "
            "(SELECT o.id FROM phone_orders o WHERE o.viz = a.id AND o.op = 'programeaza' ORDER BY o.n DESC LIMIT 1), "
            "a.room_id, a.comment, a.source, a.rez_id, a.doctor_id, a.doctor, p.id, p.created_at, "
            "p.name, p.phone, p.birth_date, p.birth_year FROM appointments a LEFT JOIN patients p ON p.id = a.patient_id "
            "LEFT JOIN appt_calls c ON c.appointment_id = a.id WHERE a.starts_at >= ? AND a.starts_at < ? ORDER BY a.starts_at, a.id")
_ANAM = ("flags", "boli", "medicamente", "alergii", "anestezie")


def first_day() -> date:
    return today() - timedelta(days=BACK)


def _day_of(raw: str, dk: str) -> list[Item]:
    """Карточки дня визита; врач в старой строке не назван — день пересобирают всем."""
    try:
        day = local(raw).date()
    except ValueError:
        return []           # одна кривая строка не вправе остановить копию остальных дней
    if day < first_day():
        return []
    return [(ZI + d, "zi", day.isoformat()) for d in ([dk] if dk in eng.DOCTORS else [] if dk else eng.DOCTORS)]


def _zi_plan(con, k: str, v: str) -> list[Item]:
    if k == "a":
        return _day_of(*v.split("|", 1))
    if k == "p":
        rows = con.execute("SELECT DISTINCT starts_at, COALESCE(doctor_id, '') FROM appointments WHERE patient_id = ? AND starts_at >= ?",
                           (int(v), utc(first_day())))
    elif k in (db.COPY_ALL, PROFIL):
        rows = con.execute("SELECT DISTINCT starts_at, COALESCE(doctor_id, '') FROM appointments WHERE starts_at >= ?",
                           (utc(first_day()),))
    else:
        return []
    return [it for raw, dk in rows for it in _day_of(raw, dk)]


def warnings(con, pid: int, most: int | None = None) -> list[dict]:
    """Предупреждения пациента тем же списком, что в программе."""
    alerts = [{"kind": k, "text": t} for k, t in
              con.execute("SELECT kind, text FROM patient_alerts WHERE patient_id = ? ORDER BY id", (pid,))]
    anam = next((dict(zip(_ANAM, r, strict=True)) for r in
                 con.execute("SELECT flags, boli, medicamente, alergii, anestezie FROM anamneza WHERE patient_id = ?", (pid,))), None)
    return [{"ton": a["tone"], "text": a["text"]} for a in risks.merge(alerts, anam)[:most]]


def _visit(con, r: dict) -> dict:
    at = local(r["starts_at"])
    note = r["source"] == "note"
    who = r["pid"] and full({"id": r["pid"], "c": created(r["pcreated"]), "n": r["name"], "t": r["phone"], "dn": r["birth_date"],
                              "an": None if r["birth_date"] else r["birth_year"], "al": warnings(con, r["pid"], ALERTS)})
    came = full({"waiting": ms(r["waiting_at"]), "arrived": ms(r["arrived_at"])})
    call = full({"r": r["result"], "v": r["via"], "at": ms(r["called_at"])})
    return full({"id": r["id"], "c": created(r["created_at"]), "m": at.hour * 60 + at.minute, "d": int(r["duration_min"] or 60),
                  "s": r["service_id"], "sn": r["service"], "st": r["status"],
                  "cine": r["cancel_by"] if r["status"] == "cancelled" else None, "x": r["x"],
                  "ap": call if r["result"] else None, "in": came,
                  "cab": visits.room_fields(r)["room_id"], "nota": r["comment"],
                  "tip": "rez" if visits.is_hold(r) else "nota" if note else None, "p": who})


def _zi(con, imya: str, predmet: str) -> dict | None:
    """День врача; None — визитов в нём нет."""
    dk, day = imya.removeprefix(ZI), date.fromisoformat(predmet)
    if dk not in eng.DOCTORS or day < first_day():
        return None
    rows = [dict(zip(_VIZ, r, strict=True)) for r in con.execute(_VIZ_SQL, (utc(day), utc(day + timedelta(days=1))))]
    viz = [_visit(con, r) for r in rows if visits.of_doctor(r, dk)]
    return {"zi": predmet, "med": dk, "viz": viz} if viz else None


def _zi_rank(predmet: str) -> int:
    return 1 if 0 <= (date.fromisoformat(predmet) - today()).days <= 1 else 2


kind("clinica", _clinica, (), _clinica_plan, lambda _p: 0)
kind("zi", _zi, ZI_TABLES, _zi_plan, _zi_rank)

from . import app_cards_cereri  # noqa: E402, F401 — вид заводит себя сам и берёт отсюда `kind`
