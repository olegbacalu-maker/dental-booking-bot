"""Состояния лицензии: чистые функции и память, время — аргументом (устройство — docs/dentpilot-2/cloud.md)."""
from __future__ import annotations

import email.utils
import json
import os
import pathlib
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

ACTIVE = "active"
GRACE = "grace"
READONLY = "readonly"
MISSING = "missing"
INVALID = "invalid"
OLDER = "license_older"                 # файл старее принятого ранее (seq)
NO_FILE_GRACE = timedelta(days=14)      # обновившаяся клиника без файла
SKEW_LOG = timedelta(minutes=10)        # часы дальше облака — строка в лог
_TS = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Memory:
    """Что программа помнит между запусками. Все даты — aware, UTC."""
    first_start: datetime | None = None   # первый запуск версии с лицензией
    last_seen: datetime | None = None     # последнее виденное время — пол часов
    accepted_seq: int = 0                 # seq последнего принятого файла; 0 — не было
    valid_until: datetime | None = None   # даты последнего принятого файла
    grace_until: datetime | None = None


@dataclass(frozen=True)
class Status:
    """Состояние в момент вопроса."""
    state: str                    # active | grace | readonly | missing | invalid
    code: str                     # почему файл не годен; '' — годен или его нет
    claim: object | None          # rsa_verify.Claim принятого файла
    valid_until: datetime | None  # действующие даты: файла, памяти или отсчёта
    grace_until: datetime | None
    now: datetime                 # часы после пола
    wall: bool                    # стена активации: файла нет и картотека пуста


# ---------- время ----------


def fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(_TS)


def parse(s: object) -> datetime | None:
    if not isinstance(s, str) or len(s) != 20:
        return None
    try:
        return datetime.strptime(s, _TS).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def clock(now_wall: datetime, mem: Memory, claim: object | None) -> datetime:
    """Часы с полом: не раньше виденного и не раньше выдачи файла."""
    floor = [now_wall]
    if mem.last_seen is not None:
        floor.append(mem.last_seen)
    if claim is not None:
        floor.append(claim.issued_at)
    return max(floor)


def server_time(header: object) -> datetime | None:
    """Заголовок `Date` ответа облака — aware UTC; None — нет, мусор или без пояса."""
    if not isinstance(header, str) or not header.strip():
        return None
    try:
        dt = email.utils.parsedate_to_datetime(header)
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if dt is None or dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def cut_seen(mem: Memory, server_now: datetime) -> Memory:
    """Память не позже времени облака: ни виденное, ни первый запуск не могли
    случиться после его «сейчас». Только вниз и только до облака — пол часов
    от перевода назад остаётся."""
    seen, first = mem.last_seen, mem.first_start
    if seen is not None and seen > server_now:
        seen = server_now
    if first is not None and first > server_now:
        first = server_now
    return replace(mem, last_seen=seen, first_start=first)


def by_dates(now: datetime, valid_until: datetime, grace_until: datetime) -> str:
    if now < valid_until:
        return ACTIVE
    return GRACE if now < grace_until else READONLY


# ---------- состояние ----------


def evaluate(result: tuple[str, object | None] | None, now_wall: datetime,
             mem: Memory, has_patients: bool) -> tuple[Status, Memory]:
    """`result` — ответ rsa_verify.open_envelope или None, когда файла нет.

    Возвращает состояние и ОБНОВЛЁННУЮ память: вызывающий её сохраняет.
    """
    code, claim = ("", None) if result is None else result
    if claim is not None and mem.accepted_seq and claim.seq < mem.accepted_seq:
        # чужой или старый файл поверх принятого: replay не проходит
        code, claim = OLDER, None
    now = clock(now_wall, mem, claim)
    first = now if mem.first_start is None else min(mem.first_start, now)
    new = replace(mem, first_start=first, last_seen=now)

    if claim is not None:
        vu, gu = claim.valid_until, claim.grace_until
        new = replace(new, accepted_seq=claim.seq, valid_until=vu, grace_until=gu)
        return Status(by_dates(now, vu, gu), "", claim, vu, gu, now, False), new

    if mem.valid_until is not None and mem.grace_until is not None:
        # файл уже принимался: живём по его датам, но без файла ACTIVE не бывает
        state = GRACE if now < mem.grace_until else READONLY
        return Status(state, code, None, mem.valid_until, mem.grace_until, now, False), new

    if has_patients:
        # картотека есть, файла не было никогда: 14 дней от первого запуска
        until = first + NO_FILE_GRACE
        state = GRACE if now < until else READONLY
        return Status(state, code, None, first, until, now, False), new

    return Status(MISSING if result is None else INVALID, code, None, None, None, now, True), new


# ---------- память: файл и слияние ----------


def merge(a: Memory, b: Memory) -> Memory:
    """Две памяти — файл и зеркало в базе — в одну, строгую по каждому полю."""
    firsts = [x for x in (a.first_start, b.first_start) if x is not None]
    seens = [x for x in (a.last_seen, b.last_seen) if x is not None]
    acc = b if b.accepted_seq > a.accepted_seq else a
    return Memory(min(firsts) if firsts else None, max(seens) if seens else None,
                  acc.accepted_seq, acc.valid_until, acc.grace_until)


def to_dict(mem: Memory) -> dict:
    return {"first_start": fmt(mem.first_start) if mem.first_start else None,
            "last_seen": fmt(mem.last_seen) if mem.last_seen else None,
            "accepted_seq": mem.accepted_seq,
            "valid_until": fmt(mem.valid_until) if mem.valid_until else None,
            "grace_until": fmt(mem.grace_until) if mem.grace_until else None}


def from_dict(d: object) -> Memory:
    """Терпимо к мусору: битая память = пустая память, а не отказ старта."""
    if not isinstance(d, dict):
        return Memory()
    seq = d.get("accepted_seq")
    seq = seq if type(seq) is int and seq >= 0 else 0
    vu, gu = parse(d.get("valid_until")), parse(d.get("grace_until"))
    if vu is None or gu is None:
        vu = gu = None
    return Memory(parse(d.get("first_start")), parse(d.get("last_seen")), seq, vu, gu)


def load(path: pathlib.Path) -> Memory:
    try:
        return from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, UnicodeDecodeError):
        return Memory()


def save(path: pathlib.Path, mem: Memory) -> None:
    """Атомарно, тем же приёмом, что auth.json: tmp рядом и os.replace.
    Сбой записи не роняет старт — прежняя память при этом цела."""
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(to_dict(mem)))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        pass


# ---------- ворота записи ----------

# запись, открытая и в readonly, — шаблонами как в декораторах: доступ, права клиники на свои данные,
# обслуживание программы; картотека, расписание, врачи и прайс сюда не входят — потому отказывают
READONLY_ALLOW = (
    "/admin/login", "/admin/setup", "/admin/license", "/admin/recover",
    "/api/auth/login", "/api/auth/logout",
    "/admin/license/renew", "/admin/license/request", "/admin/license/verify",
    # подтверждение e-mail клиники: ящик чинят и в режиме чтения — на него идут ноты
    "/admin/license/email/code", "/admin/license/email/confirm", "/admin/license/email/change",
    "/admin/license/email/later",
    "/admin/security/ack",
    "/admin/backup/export",
    # папка копий и копия сейчас: данные остаются клинике и в режиме чтения; восстановление — нет
    "/api/settings/backup/auto", "/api/settings/backup/auto/run",
    "/admin/settings/crypt/confirm",
    "/admin/update/run",
    "/admin/migration/confirm",
    "/api/settings/pin", "/api/settings/users", "/api/settings/users/{uid}/delete",
    "/api/settings/crypt/prepare", "/api/settings/crypt/off",
    "/api/settings/system/check", "/api/settings/system/uninstall-sync",
    # кто ставит новую версию и кто меняет настройки клиники — права людей, как учётки выше
    "/api/settings/system/updaters", "/api/settings/security/clinic-by",
    "/api/settings/lan", "/api/settings/lan/firewall", "/api/settings/autostart",
    # проверка уведомлений Windows: о конце абонемента программа говорит и у часов
    "/api/settings/notices/test",
    # «прочитано» в колокольчике и «Am înțeles» окна «Ce e nou» — отметки человека, не данные клиники
    "/api/notices/read", "/api/noutati/seen",
    "/api/patients/{pid}/archive", "/api/patients/{pid}/erase",
    "/api/documents/{doc_id}/open",
    # отключить аккаунт Google клиника вправе всегда: это её доступ к её календарю
    "/api/gcal/google/disconnect",
    # и выключить автоперенос из него (включить маршрут не даёт: только предпросмотром)
    "/api/gcal/auto",
    # и снять календарь врача из его Google — тоже
    "/api/gdoc/{dk}/disconnect",
    # закрыть доступ с телефона и выключить копию клиника вправе всегда: это её данные
    "/api/settings/phones/copy", "/api/settings/phones/all-off", "/api/settings/phones/person/{om}/off",
    "/api/settings/phones/{pid}/off", "/api/settings/phones/{pid}/lost",
)
GATED_PREFIXES = ("/admin", "/api/")           # где ворота вообще стоят
READ_METHODS = ("GET", "HEAD", "OPTIONS")
_ALLOW_RX: dict[tuple, list] = {}


def _rx(template: str):
    return re.compile("^" + re.sub(r"\{[^}/]+\}", "[^/]+", re.escape(template)
                                   .replace("\\{", "{").replace("\\}", "}")) + "$")


def allowed(path: str, templates: tuple = READONLY_ALLOW) -> bool:
    """Подходит ли путь под один из шаблонов белого списка."""
    rxs = _ALLOW_RX.get(templates)
    if rxs is None:
        rxs = _ALLOW_RX[templates] = [_rx(t) for t in templates]
    return any(r.match(path) for r in rxs)


def gated(path: str, method: str) -> bool:
    """Стоят ли ворота на этом запросе вообще: пишущий метод под /admin или /api/."""
    return method not in READ_METHODS and path.startswith(GATED_PREFIXES)


# ---------- таблица ключей ----------


def keys_from(base: dict, env_value: str, frozen: bool) -> dict:
    """Ключи выдачи: в exe — только вшитая константа, вне exe — только файл из переменной (cloud-program.md)."""
    # выбор — по признаку сборки: его ставит PyInstaller, и из dental.env его не снять
    if frozen:
        return dict(base)
    table: dict = {}
    path = (env_value or "").strip().strip("\"'")
    if not path:
        return table
    # битый файл — молча пустая таблица: набору, которому нужен ключ, это видно первой же проверкой
    try:
        raw = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return table
    for item in raw if isinstance(raw, list) else [raw]:
        try:
            kid, n, e = item["kid"], int(item["n"], 16), int(item["e"])
        except (KeyError, TypeError, ValueError):
            continue
        if isinstance(kid, str) and n > 0 and e > 0:
            table[kid] = (n, e)
    return table
