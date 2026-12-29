"""Кто пускается в журнал: PIN-файл клиники или ADMIN_KEY сервера, права ролей, сессии, подбор."""
from __future__ import annotations

import asyncio
import contextvars
import hashlib
import hmac
import ipaddress
import json
import os
import pathlib
import secrets
import threading
import time
import urllib.parse

from fastapi import Request
from fastapi.responses import RedirectResponse
from starlette.routing import Match

from .. import db, privileged, relocate
from .. import engine as eng
from .storage import _data_dir

# --- защита журнала ---
# без PIN-файла (прогон, песочница, демо) вход — по ADMIN_KEY из окружения
ADMIN_KEY = os.environ.get("ADMIN_KEY", "").strip()

# auth.json v1 {salt, hash} — sha256 в одну итерацию, читается только ради переезда в v2;
# v2 {v, cookie_key, users[…]}: cookie_key свой — подпись сессии не привязана к человеку
KDF = "pbkdf2-sha256"
# auth.json лежит рядом с базой: стойкий хеш бережёт не картотеку, а PIN, повторённый где-то ещё
KDF_ITER = 600_000
KDF_LEGACY = "sha256-1"

# 4 — регистратура набирает PIN десятки раз в день; длина проверяется только при установке
PIN_MIN, PIN_MAX = 4, 8
# в сети форма входа открыта всему Wi-Fi: 4 цифры — 10 000 вариантов, перебор с телефонов за вечер
PIN_MIN_LAN = 6


def lan_on() -> bool:
    """DENTART_LAN=1: единственное чтение флага (`lan.enabled()` берёт его отсюда)."""
    return os.environ.get("DENTART_LAN", "").strip() == "1"


def pin_min() -> int:
    """Нижняя граница длины PIN — ПО СОСТОЯНИЮ СЕТИ, функцией, а не константой:
    переключатель сети меняет её на лету, и импорт заморозил бы старое."""
    return PIN_MIN_LAN if lan_on() else PIN_MIN


def pin_range_text() -> str:
    """Диапазон длины PIN словами для экранов: зависит от сети, числами в тексте его не писать."""
    return f"{pin_min()}–{PIN_MAX} cifre"


def pin_len_ok(pin: str) -> bool:
    return pin.isdigit() and pin_min() <= len(pin) <= PIN_MAX

# --- роли ---
ROLE_DIRECTOR = "director"
ROLE_RECEPTIE = "receptie"
ROLE_MEDIC = "medic"

ROLE_LABEL = {ROLE_DIRECTOR: "Director", ROLE_RECEPTIE: "Recepție",
              ROLE_MEDIC: "Medic"}

# Что роль умеет. Всё, чего в наборе НЕТ, закрыто — список разрешает, а не
# запрещает: забытое право означает «нельзя», а не «можно всем».
PERM_MONEY = "money"        # выручка, статистика, отчёты
PERM_SETTINGS = "settings"  # директорское: ключ картотеки, копии, сеть, лицензия
PERM_USERS = "users"        # учётные записи сотрудников
PERM_DOCTORS = "doctors"    # каталог врачей: карточки, фото, услуги, часы
PERM_SMS = "sms"            # согласие пациента на SMS в окне записи
# журнал всех врачей; без него — только визиты своего врача (`schedule_scope`),
# картотека («Pacienți») правом не режется
PERM_SCHEDULE_ALL = "schedule_all"
# «Rechemări»: обзвон — работа стойки, как согласие на SMS; врачу нет.
# Строку срока в фише видит любая роль: картотека врачу открыта вся.
PERM_RECALL = "recall"
# врачу нет: импорт одним действием меняет всю картотеку
PERM_IMPORT = "pimport"
# каталог зуботехнических лабораторий — как каталог врачей: стойка и директор.
# Заказы создаёт и видит любой вошедший, цену лаборатории — только PERM_MONEY.
PERM_LABS = "labs"
# склад материалов: стойка и директор; врачу нет. Цены и суммы склада — PERM_MONEY.
PERM_STOCK = "stock"
# шаблоны клиники — консультации и плана лечения: стойка и директор; врачу нет.
# Вставить готовый шаблон может любой, кто видит план, — это не правка каталога.
PERM_TEMPLATES = "templates"
# прайс: стойка и директор (директора может не быть на месте); врачу нет.
# Смотреть прайс может любой вошедший — цены плана и так видны всем.
PERM_PRICES = "prices"
# настройки свободных мест SMS-ом (Premium): SMS о месте, потолок дня, длина цепочки —
# стойка и директор; врачу нет. Своё право, а не `PERM_SMS`: его можно будет дать или снять
# отдельно от экрана SMS. Автоперенос и окно «Am citit și accept» — только `PERM_SETTINGS`.
PERM_PLACES = "places"
# поставить новую версию программы: директору всегда; регистратуре — только когда так
# выбрал директор (`update_by`), врачу — никогда. Своё право, а не `PERM_SETTINGS`:
# регистратура с этим правом не получает остальных настроек.
PERM_UPDATE = "update"
# настройки клиники, которые директор может отдать регистратуре (`clinic_by`): данные и
# вид клиники, часы, услуги, настройки лабораторий, склада и регистров, справка. Выделено
# из `PERM_SETTINGS`, а не отдаётся оно целиком: под ним остаются ключ картотеки, копии и
# восстановление, сеть, лицензия, учётки и тревога `auth.json` — кто их получил, тот
# снимает с себя след или выносит картотеку. Врачу — никогда.
PERM_CLINIC = "clinic"
# заявки пациентов из приложения: имя, телефон и причина тех, кого ещё нет в журнале; врачу нет
PERM_CERERI = "cereri"
PERM_REZ = "rez"

PERMS = {
    ROLE_DIRECTOR: {PERM_MONEY, PERM_SETTINGS, PERM_USERS, PERM_DOCTORS, PERM_SMS,
                    PERM_SCHEDULE_ALL, PERM_RECALL, PERM_IMPORT, PERM_LABS, PERM_STOCK,
                    PERM_TEMPLATES, PERM_PRICES, PERM_PLACES, PERM_UPDATE, PERM_CLINIC,
                    PERM_CERERI, PERM_REZ},
    # Регистратуре каталог врачей НУЖЕН: отметить отпуск, сузить часы приёма,
    # поправить услуги — операционка стойки, иначе любой чих требует директора.
    # SMS — тоже стойка: согласие пациента спрашивает тот, кто его записывает.
    ROLE_RECEPTIE: {PERM_DOCTORS, PERM_SMS, PERM_SCHEDULE_ALL, PERM_RECALL, PERM_IMPORT,
                    PERM_LABS, PERM_STOCK, PERM_TEMPLATES, PERM_PRICES, PERM_PLACES, PERM_CERERI},
    # врачу каталога нет: из сети он открывал бы чужие карточки; SMS — дело стойки;
    # журнал — только свои визиты (`schedule_scope`)
    ROLE_MEDIC: set(),
}


# «Cine actualizează programul» — выбор директора, кому кроме него открыто
# `PERM_UPDATE`. Значение — имя режима, а не список ролей: вписать в файл руками можно
# только режим из этой таблицы, и врача нет ни в одном (держит `test_structure`).
# Режим, которого таблица не знает (файл из будущей версии, правка руками), читается
# как «только директор»: незнакомое закрывает, а не открывает.
# Следующий режим («с одобрением директора») — новая строка здесь и условие в `can`;
# записанные режимы при этом остаются верными, переписывать файл не нужно.
UPD_KEY = "update_by"
UPD_DIRECTOR = "director"
UPD_RECEPTIE = "receptie"
UPD_ROLES = {UPD_DIRECTOR: frozenset(), UPD_RECEPTIE: frozenset({ROLE_RECEPTIE})}
UPD_LABEL = {UPD_DIRECTOR: "Doar directorul", UPD_RECEPTIE: "Recepția, fără aprobare"}

# «Setările clinicii le schimbă» — выбор директора, кому кроме него открыто `PERM_CLINIC`.
# Устроен как выбор «кто обновляет»: режим, а не список ролей, врача нет ни в одном
# режиме (держит `test_structure`), незнакомое значение закрывает.
CLINIC_KEY = "clinic_by"
CLINIC_DIRECTOR = "director"
CLINIC_RECEPTIE = "receptie"
CLINIC_ROLES = {CLINIC_DIRECTOR: frozenset(), CLINIC_RECEPTIE: frozenset({ROLE_RECEPTIE})}
CLINIC_LABEL = {CLINIC_DIRECTOR: "Doar directorul", CLINIC_RECEPTIE: "Directorul și recepția"}

REZ_KEY = "rez_by"
REZ_DIRECTOR = "director"
REZ_RECEPTIE = "receptie"
REZ_ROLES = {REZ_DIRECTOR: frozenset(), REZ_RECEPTIE: frozenset({ROLE_RECEPTIE})}
REZ_LABEL = {REZ_DIRECTOR: "Doar directorul", REZ_RECEPTIE: "Directorul și recepția"}


def _chosen(key: str, table: dict, default: str) -> str:
    rec = _pin_rec()
    mode = rec.get(key) if isinstance(rec, dict) else None
    return mode if mode in table else default


def update_by() -> str:
    """Режим «кто обновляет» из auth.json; нет файла или значения — только директор."""
    return _chosen(UPD_KEY, UPD_ROLES, UPD_DIRECTOR)


def clinic_by() -> str:
    """Режим «кто меняет настройки клиники»; нет файла или значения — только директор."""
    return _chosen(CLINIC_KEY, CLINIC_ROLES, CLINIC_DIRECTOR)


def rez_by() -> str:
    """Режим «кто бронирует с телефона»: не выбирали — и регистратура, файл не читается или режим незнаком — только директор."""
    # умолчание открытое: телефон регистратуры и так подключает сам директор
    return _rez_mode(_pin_rec())


def _rez_mode(rec) -> str:
    mode = rec.get(REZ_KEY, REZ_RECEPTIE) if isinstance(rec, dict) else None
    return mode if isinstance(mode, str) and mode in REZ_ROLES else REZ_DIRECTOR


# Права сверх роли — только по выбору директора: право → (чей выбор, таблица режимов).
_GRANTED = {PERM_UPDATE: (update_by, UPD_ROLES), PERM_CLINIC: (clinic_by, CLINIC_ROLES),
            PERM_REZ: (rez_by, REZ_ROLES)}


def can(user: dict | None, perm: str) -> bool:
    """Разрешено ли. Неизвестная роль не получает НИЧЕГО — если однажды в файле
    окажется роль из будущей версии, она не должна открыть деньги по умолчанию.
    Право сверх роли даёт только выбор директора (`_GRANTED`): шов здесь, поэтому
    меню, хаб, колокольчик и маршруты узнают о нём без правок."""
    if not user:
        return False
    role = user.get("role", "")
    if perm in PERMS.get(role, set()):
        return True
    if perm not in _GRANTED:
        return False
    chosen, table = _GRANTED[perm]
    # роль, которой не открывает ни один режим (врач), файл не читает
    if not any(role in roles for roles in table.values()):
        return False
    return role in table.get(chosen(), frozenset())


# Хаб «Setări» открыт тому, у кого есть право хотя бы на одну его плитку: право
# плитки — `PERM_SETTINGS`, кроме перечисленных в `settings.routes.HUB_TILE_PERM`.
# Список здесь, а не в модуле настроек: пункт меню рисует `layout`, а он модулей
# не знает.
HUB_PERMS = (PERM_SETTINGS, PERM_TEMPLATES, PERM_SCHEDULE_ALL, PERM_UPDATE, PERM_CLINIC)


def schedule_scope(user: dict | None, known) -> str | None:
    """Кого показывать в журнале (не «пускать ли»): None — всех, ключ врача — его, "" — ничей."""
    if can(user, PERM_SCHEDULE_ALL):
        return None
    if not user or user.get("role") not in PERMS:
        return ""
    dk = str(user.get("doctor_id") or "")
    return dk if dk in known else ""


# Имя файла — константой, потому что спрашивают его ДВА раза и про РАЗНЫЕ
# корни: свой (_auth_path) и чужой (source_auth_file, экран раздвоения).
AUTH_NAME = "auth.json"


def _auth_path() -> pathlib.Path | None:
    d = _data_dir()
    return d / AUTH_NAME if d else None


def _pin_rec() -> dict | None:
    """Сырое содержимое auth.json любой версии — «PIN вообще установлен?»."""
    p = _auth_path()
    if p and p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
    return None


def _auth_broken() -> bool:
    """Файл ЕСТЬ, но не читается, — это состояние ошибки, а не «PIN не
    установлен». Различие принципиально: усечённый обрывом записи auth.json
    иначе неотличим от отсутствующего, и программа предложила бы ПЕРВИЧНУЮ
    установку PIN поверх живых учёток — любой за компьютером стал бы
    единственным директором, а сотрудники клиники молча пропали бы.
    Битый файл не перезаписываем и не удаляем: учётки восстановимы только из
    копии, и след для сигнализации auth_fp обязан остаться на диске."""
    p = _auth_path()
    if not p or not p.exists():
        return False
    try:
        json.loads(p.read_text(encoding="utf-8"))
        return False
    except (OSError, json.JSONDecodeError):
        return True


def auth_blocked() -> bool:
    """Битый auth.json закрывает вход только там, где войти иначе нечем."""
    # условие одно на программу: при заполненном ADMIN_KEY вход по ключу исправен,
    # и безусловный отказ запер бы такую установку наглухо
    return not _secret() and _auth_broken()


def _derive(pin: str, salt: str, kdf: str = KDF, iters: int = KDF_ITER) -> str:
    if kdf == KDF_LEGACY:
        return hashlib.sha256(f"{salt}:{pin}".encode()).hexdigest()
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), iters).hex()


def _users(rec: dict | None) -> list[dict]:
    """Пользователи в форме v2, каким бы ни был файл на диске."""
    if not rec:
        return []
    if rec.get("v") == 2:
        return rec.get("users") or []
    if rec.get("hash"):                                   # v1
        return [{"id": "clinic", "role": ROLE_DIRECTOR, "kdf": KDF_LEGACY,
                 "iter": 1, "salt": rec.get("salt", ""), "hash": rec["hash"]}]
    return []


def _secret() -> str:
    rec = _pin_rec()
    if rec:
        if rec.get("v") == 2:
            return rec.get("cookie_key", "")
        return rec.get("hash", "")                        # v1: подпись = хеш PIN
    return ADMIN_KEY


def _cookie_sig(uid: str = "", role: str = "", sid: str = "", tok: str = "") -> str:
    """Подпись сессии: именная с меткой `tok`; без аргументов — старая общая, только принимаем."""
    msg = f"{uid}|{role}|{sid}".encode() if uid else b"dentart-admin-v1"
    if tok:
        msg += f"|{tok}".encode()
    return hmac.new(_secret().encode(), msg, hashlib.sha256).hexdigest()


# срок сессии считает сервер по метке `tok`: в сети канал — http, подсмотренную в Wi-Fi куку
# браузерным max_age не ограничить; выход метку отзывает (`revoke_cookie`)
COOKIE_TTL = 60 * 60 * 24 * 30
COOKIE_TTL_LAN = 60 * 60 * 12
_TOK_NONCE = 8                      # hex-знаков случайности после времени


def cookie_ttl() -> int:
    return COOKIE_TTL_LAN if lan_on() else COOKIE_TTL


def _new_tok() -> str:
    return f"{int(time.time()):x}{secrets.token_hex(_TOK_NONCE // 2)}"


def _tok_issued(tok: str) -> int | None:
    """Время выдачи из метки; None — метка не нашей формы."""
    head = tok[:-_TOK_NONCE]
    try:
        return int(head, 16) if head else None
    except ValueError:
        return None


def _set_auth_cookie(resp: RedirectResponse,
                     user: dict | None = None) -> RedirectResponse:
    u = user or {}
    uid = str(u.get("id") or "clinic")
    role = str(u.get("role") or ROLE_DIRECTOR)
    sid = str(u.get("sid") or "")
    tok = _new_tok()
    resp.set_cookie("admin_auth",
                    f"{uid}.{role}.{sid}.{tok}.{_cookie_sig(uid, role, sid, tok)}",
                    max_age=cookie_ttl(), httponly=True, samesite="lax")
    return resp


_revoked_mem: dict = {}        # без папки данных — в ОЗУ, как _fail_mem


def _revoked_path() -> pathlib.Path | None:
    d = _data_dir()
    return d / "auth_revoked.json" if d else None


def _revoked() -> dict:
    p = _revoked_path()
    return dict(_revoked_mem) if p is None else _state_read(p)


def revoke_cookie(request: Request) -> None:
    """Выход: метка сессии из куки запроса перестаёт приниматься — до конца
    своего срока, дальше хранить незачем. Подпись сверяется: чужую строку в
    список не кладём (он рос бы от любого мусора в куке)."""
    parts = request.cookies.get("admin_auth", "").split(".")
    if len(parts) != 5:
        return                          # старой куке отзывать нечего
    uid, role, sid, tok, sig = parts
    if not (_secret() and hmac.compare_digest(sig, _cookie_sig(uid, role, sid, tok))):
        return
    now = time.time()
    st = {k: v for k, v in _revoked().items()
          if isinstance(v, (int, float)) and v > now}
    st[tok] = (_tok_issued(tok) or int(now)) + COOKIE_TTL
    p = _revoked_path()
    if p is None:
        _revoked_mem.clear()
        _revoked_mem.update(st)
    else:
        _state_write(p, st)


def _session_alive(tok: str) -> bool:
    """Метка в сроке и не отозвана."""
    issued = _tok_issued(tok)
    if issued is None or time.time() - issued > cookie_ttl():
        return False
    return tok not in _revoked()


def current_user(request: Request) -> dict | None:
    """Кто в этой сессии; None — не вошёл."""
    if not _secret():
        return None                    # проверять нечем — решение за _guard
    raw = request.cookies.get("admin_auth", "")
    if not raw:
        return None
    rec = _pin_rec()
    users = _users(rec)
    parts = raw.split(".")
    if len(parts) == 5:
        uid, role, sid, tok, sig = parts
        if not hmac.compare_digest(sig, _cookie_sig(uid, role, sid, tok)):
            return None
        if not _session_alive(tok):
            return None            # срок вышел или человек вышел сам
        parts = [uid, role, sid, sig]
    elif lan_on():
        # старая кука без метки сессии: в сети у неё нет ни срока, ни отзыва
        return None
    if len(parts) == 4:
        uid, role, sid, sig = parts
        if len(raw.split(".")) == 4 and not hmac.compare_digest(
                sig, _cookie_sig(uid, role, sid)):
            return None
        if rec is None:
            return _as_user({"id": uid, "role": role})   # облако: людей нет
        found = next((u for u in users if u.get("id") == uid), None)
        if found is None or str(found.get("sid") or "") != sid:
            return None            # учётку удалили или сменили ей пароль
        return _as_user(found)
    # старая кука без имени: она могла появиться только у того, кто знал PIN
    # единственного тогда пользователя. Как только их стало больше, она уже не
    # говорит, КТО это, и перестаёт годиться — человек перевойдёт один раз.
    if hmac.compare_digest(raw, _cookie_sig()):
        if rec is None:
            return _as_user({"id": "admin", "role": ROLE_DIRECTOR})
        if len(users) == 1:
            return _as_user(users[0])
    return None


# кто в этом запросе — только для показа (меню, летопись): протащить его через все вызовы
# значило бы, что забытый покажет врачу чужое меню; пускать ли — решает require()
_REQ_USER: contextvars.ContextVar = contextvars.ContextVar("dp_user", default=None)


def set_request_user(u: dict | None) -> None:
    _REQ_USER.set(u)


def request_user() -> dict | None:
    return _REQ_USER.get()


def _as_user(u: dict) -> dict:
    role = u.get("role") or ROLE_DIRECTOR
    return {"id": u.get("id", "clinic"), "role": role,
            "name": u.get("name") or ROLE_LABEL.get(role, u.get("id", "")),
            "doctor_id": u.get("doctor_id", "")}


def _back_page(request: Request) -> str:
    def full(u) -> str:
        return str(u.path) + (f"?{u.query}" if u.query else "")

    if request.method in ("GET", "HEAD"):
        return full(request.url)
    # GET по адресу действия — «Method Not Allowed» на белой странице; Referer бывает таким же
    ref = urllib.parse.urlsplit(request.headers.get("referer", ""))
    if (ref.netloc.lower() == request.headers.get("host", "").lower()
            and ref.path.startswith("/admin") and _opens(request, ref.path)):
        return full(ref)
    return "/admin"


def _opens(request: Request, path: str) -> bool:
    """Есть ли у адреса страница (маршрут GET)."""
    scope = {"type": "http", "method": "GET", "path": path, "root_path": "", "headers": []}
    return any(r.matches(scope)[0] is Match.FULL for r in request.app.routes)


def _guard(request: Request) -> RedirectResponse | None:
    sec = _secret()
    if not sec:
        if auth_blocked():
            # файл есть, но битый: НЕ первичная установка (она бы молча
            # стёрла учётки) — экран входа объяснит, что делать
            return RedirectResponse("/admin/login?err=broken", status_code=303)
        # без PIN — принудительная первичная установка
        return RedirectResponse("/admin/setup", status_code=303)
    if current_user(request) is not None:
        return None
    q = _back_page(request)
    return RedirectResponse(
        f"/admin/login?next={urllib.parse.quote(q, safe='')}", status_code=303)


def require(request: Request, *perms: str) -> RedirectResponse | None:
    """Охрана раздела: сперва вход, потом любое из прав; звать в каждом маршруте, включая POST."""
    if (deny := _guard(request)) is not None:
        return deny
    me = current_user(request)
    if any(can(me, p) for p in perms):
        return None
    return RedirectResponse("/admin?msg=no_access", status_code=303)


def _secret_fields(pin: str) -> dict:
    """Хеш PIN, новая метка сессий `sid` и длина `plen` (её по хешу не узнать)."""
    # длина унёсшему файл почти ничего не даёт: он и так начинает с коротких,
    # а 8-значных вдесятеро больше, чем всех остальных вместе
    salt = secrets.token_hex(16)
    return {"kdf": KDF, "iter": KDF_ITER, "salt": salt,
            "hash": _derive(pin, salt), "sid": secrets.token_hex(8),
            "plen": len(pin)}


def pin_readiness() -> tuple[list[dict], list[dict]]:
    """Готовы ли учётки к сети: (PIN короче `PIN_MIN_LAN`, длина неизвестна — ещё не входили)."""
    short, unknown = [], []
    for u in _users(_pin_rec()):
        n = u.get("plen")
        if n is None:
            unknown.append(_as_user(u))
        elif int(n) < PIN_MIN_LAN:
            short.append(_as_user(u))
    return short, unknown


def _note_plen(uid: str, n: int) -> None:
    """Долить длину PIN в запись без вращения ключа: это не смена пароля, выкидывать всех нельзя."""
    users = _users(_pin_rec())
    for u in users:
        if u.get("id") == uid:
            u["plen"] = n
    _save_users(users, rotate=False)


# Ключи верхнего уровня, кроме учёток, которые каждая перезапись файла переносит как
# есть: файл пишется целиком, и забытый ключ молча пропал бы при первом же входе с
# переездом, смене PIN или правке учётки.
_KEEP_TOP = (UPD_KEY, CLINIC_KEY, REZ_KEY)


def _save_users(users: list[dict], *, rotate: bool, top: dict | None = None) -> None:
    rec = _pin_rec() or {}
    key = rec.get("cookie_key") or ""
    if rotate or not key:
        key = secrets.token_hex(32)
    # атомарно, как dbkey.store: обрыв прямой записи оставил бы усечённый auth.json;
    # tmp — в той же папке: os.replace атомарен только в пределах тома
    p = _auth_path()
    tmp = p.with_name(p.name + ".tmp")
    try:
        body = {"v": 2, "cookie_key": key, "users": users}
        body.update({k: rec[k] for k in _KEEP_TOP if k in rec})
        body.update(top or {})
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(body, indent=1))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def all_users() -> list[dict]:
    return [_as_user(u) for u in _users(_pin_rec())]


def rez_people() -> list[dict] | None:
    """Учётки, которым можно бронировать с телефона; None — файла нет или он сейчас не читается."""
    # одним чтением: занятый на миг файл между списком и выбором директора навсегда снял бы телефоны регистратуры
    rec = _pin_rec()
    if not isinstance(rec, dict):
        return None
    extra = REZ_ROLES[_rez_mode(rec)]
    return [u for u in (_as_user(x) for x in _users(rec)) if PERM_REZ in PERMS.get(u["role"], ()) or u["role"] in extra]


def phone_people() -> list[dict] | None:
    """Кому можно телефон: директор, регистратура, врач со своей карточкой врача; None — файла нет или он сейчас не читается."""
    rec = _pin_rec()
    if not isinstance(rec, dict):
        return None
    return [u for u in map(_as_user, _users(rec)) if u["role"] in (ROLE_DIRECTOR, ROLE_RECEPTIE)
            or u["role"] == ROLE_MEDIC and schedule_scope(u, eng.DOCTORS)]


def login_people() -> list[dict]:
    """Кого выбирать при входе из сети: id и имя, без роли и секретов."""
    return sorted(({"id": u["id"], "name": u["name"]} for u in all_users()),
                  key=lambda u: u["name"].casefold())


def find_user(uid: str) -> dict | None:
    """СЫРАЯ запись сотрудника — вместе с `sid`, который нужен _set_auth_cookie.
    Наружу для показа берут all_users(): там уже без секретов."""
    return next((u for u in _users(_pin_rec()) if u.get("id") == uid), None)


def n_directors(excluding: str = "") -> int:
    """Сколько директоров останется, если не считать этого. Клиника обязана
    сохранить хотя бы одного: иначе настройки и деньги закроются НАВСЕГДА —
    некому будет выдать право обратно."""
    return sum(1 for u in _users(_pin_rec())
               if (u.get("role") or ROLE_DIRECTOR) == ROLE_DIRECTOR
               and u.get("id") != excluding)


def pin_free(pin: str, except_uid: str = "") -> bool:
    """Не занят ли пароль другим сотрудником; тяжёлая — из async через `asyncio.to_thread`."""
    with _PIN_LOCK:
        for u in _users(_pin_rec()):
            if u.get("id") == except_uid:
                continue
            got = _derive(pin, u.get("salt", ""), u.get("kdf", KDF),
                          int(u.get("iter") or KDF_ITER))
            if u.get("hash") and hmac.compare_digest(got, u["hash"]):
                return False
    return True


def save_user(uid: str, *, name: str, role: str, doctor_id: str = "",
              pin: str | None = None) -> None:
    """Завести или поправить сотрудника. Ключ подписи НЕ вращаем: правка одной
    учётки не должна выкидывать из журнала всех остальных посреди приёма."""
    rec = _pin_rec()
    old = next((u for u in _users(rec) if u.get("id") == uid), {})
    rest = [u for u in _users(rec) if u.get("id") != uid]
    u = {**old, "id": uid, "role": role, "name": name, "doctor_id": doctor_id}
    if pin:
        u.update(_secret_fields(pin))
    _save_users(rest + [u], rotate=False)


def set_update_by(mode: str) -> None:
    """Записать выбор директора «кто обновляет»; учётки и ключ подписи не трогаются."""
    if mode not in UPD_ROLES:
        raise ValueError(mode)
    _save_users(_users(_pin_rec()), rotate=False, top={UPD_KEY: mode})


def set_clinic_by(mode: str) -> None:
    """Записать выбор директора «кто меняет настройки клиники» — как `set_update_by`."""
    if mode not in CLINIC_ROLES:
        raise ValueError(mode)
    _save_users(_users(_pin_rec()), rotate=False, top={CLINIC_KEY: mode})


def set_rez_by(mode: str) -> None:
    """Записать выбор директора «кто бронирует с телефона» — как `set_update_by`."""
    if mode not in REZ_ROLES:
        raise ValueError(mode)
    _save_users(_users(_pin_rec()), rotate=False, top={REZ_KEY: mode})


def delete_user(uid: str) -> bool:
    rest = [u for u in _users(_pin_rec()) if u.get("id") != uid]
    if len(rest) == len(_users(_pin_rec())):
        return False
    _save_users(rest, rotate=False)
    return True


# одна проверка PIN за раз: удачная пишет auth.json, а подбор с телефонов не займёт больше ядра
_PIN_LOCK = threading.RLock()


def verify_pin(pin: str, uid: str = "") -> dict | None:
    """Запись вошедшего или None; удачная пишет auth.json — чужому корню `verify_source_pin`."""
    with _PIN_LOCK:
        rec = _pin_rec()
        for u in _users(rec):
            if uid and u.get("id") != uid:
                continue          # логин указан явно — сверяем только с ним
            want = u.get("hash", "")
            got = _derive(pin, u.get("salt", ""), u.get("kdf", KDF),
                          int(u.get("iter") or KDF_ITER))
            if want and hmac.compare_digest(got, want):
                if u.get("kdf") != KDF or not u.get("sid"):
                    # заодно чиним запись без sid: до ролей его не было, а без него
                    # именная кука не отличит «пароль сменили» от «не меняли»
                    _write_pin(pin, role=u.get("role", ROLE_DIRECTOR),
                               uid=u.get("id", "clinic"))
                    return next((x for x in _users(_pin_rec())
                                 if x.get("id") == u.get("id", "clinic")), u)
                if u.get("plen") != len(pin):
                    # запись без длины: она нужна включению сети (pin_readiness),
                    # а PIN в руках только сейчас
                    _note_plen(u.get("id", "clinic"), len(pin))
                    return {**u, "plen": len(pin)}
                return u
        return None


async def change_pin(old_pin: str, new1: str, new2: str,
                     peer: str = "", uid: str = "") -> tuple[str, dict | None]:
    """Смена своего PIN: (lock_pin / bad_pin / pin_diff / pin_len / dup_user / ok_pin, запись для свежей куки)."""
    if not _pin_rec():
        return "bad_pin", None
    # своё сообщение, а не bad_pin: «старый PIN неверен» при блокировке — ровно
    # тот случай, когда экран врёт, и человек начинает перебирать верный PIN
    if lock_left(peer) > 0:
        return "lock_pin", None
    # форма смены — второй оракул для того же PIN, поэтому считает те же неудачи
    who = await asyncio.to_thread(lambda: verify_pin(old_pin.strip(), uid=uid))
    if who is None:
        note_fail(peer)
        await asyncio.sleep(FAIL_DELAY)
        return "bad_pin", None
    note_ok(peer)
    n1, n2 = new1.strip(), new2.strip()
    if n1 != n2:
        return "pin_diff", None
    if not pin_len_ok(n1):
        return "pin_len", None
    # verify_pin отдаёт первого совпавшего, а сменивший пароль ложится в конец списка:
    # директор со следующего входа получил бы куку регистратуры
    if not await asyncio.to_thread(pin_free, n1, who.get("id", "clinic")):
        return "dup_user", None
    # роль и id берутся у вошедшего: смена своего PIN не должна никого повышать
    _write_pin(n1, role=who.get("role", ROLE_DIRECTOR), uid=who.get("id", "clinic"))
    await remember_auth_file()
    return "ok_pin", find_user(who.get("id", "clinic"))


def _write_pin(pin: str, role: str = ROLE_DIRECTOR, uid: str = "clinic") -> None:
    """Смена СВОЕГО пароля: пишет хеш и ВРАЩАЕТ ключ подписи, то есть закрывает
    все открытые сессии клиники. Для смены PIN это правильно — его меняют
    тогда, когда он утёк. Заведение и правку чужих учёток делает save_user,
    она чужую работу не прерывает."""
    rec = _pin_rec()
    old = next((u for u in _users(rec) if u.get("id") == uid), {})
    rest = [u for u in _users(rec) if u.get("id") != uid]
    # {**old, ...} — чтобы смена пароля не стирала имя, роль и привязку к врачу
    _save_users(rest + [{**old, **_secret_fields(pin), "id": uid, "role": role}],
                rotate=True)


def _setup_allowed() -> bool:
    # _auth_broken отдельно: для _pin_rec битый файл тоже None, но предлагать
    # первичную установку поверх него нельзя — она бы стёрла живые учётки
    return _pin_rec() is None and not ADMIN_KEY and not _auth_broken()


def reset_grant(used: str) -> tuple[str, str]:
    """Разрешение админа Windows на новый первый PIN поверх исчезнувшего auth.json: (метка, кто)."""
    stamp, who = privileged.auth_reset_mark()
    if not stamp.isdigit() or stamp == used:
        return "", ""
    if time.time() - int(stamp) > privileged.RESET_WINDOW:
        return "", ""
    return stamp, who


def same_origin_post(request: Request) -> bool:
    """POST пришёл со СВОЕЙ страницы, а не с чужого сайта в браузере клиники.

    Все аутентифицированные формы от CSRF закрыты кукой: она SameSite=Lax, и
    на чужой POST браузер её не шлёт — маршрут отвечает редиректом на вход.
    Но три маршрута живут ДО куки — setup, login, recover, — и страница
    злоумышленника, открытая в браузере на машине клиники, могла бы отправить
    их сама: поставить первый PIN (пока auth.json нет) или накрутить счётчик
    подбора до блокировки. Браузер шлёт Origin на каждый POST; сравниваем его
    хост с Host запроса. Запрос БЕЗ Origin пропускается: это не браузер
    (тесты, curl), и CSRF там не существует. «null» (file://, sandbox) —
    отказ: непрозрачный origin неотличим от чужого.
    """
    origin = request.headers.get("origin", "")
    if not origin:
        return True
    if origin == "null":
        return False
    host = urllib.parse.urlsplit(origin).netloc
    return bool(host) and host.lower() == request.headers.get("host", "").lower()


# Имена сервера сверх своих: `DENTART_HOSTS=registru.clinica.md,…` в dental.env
# (клиника, которая завела своё DNS-имя, или шлюз перед сервером). Читается
# один раз — это настройка запуска, как ADMIN_KEY.
_EXTRA_HOSTS = frozenset(
    h.strip().lower() for h in os.environ.get("DENTART_HOSTS", "").split(",") if h.strip())


def host_allowed(request: Request) -> bool:
    """Host называет этот сервер, а не чужое DNS-имя: заслон от DNS rebinding."""
    raw = request.headers.get("host", "").strip().lower()
    if not raw:
        return True                     # не браузер: rebinding приходит с Host
    if raw.startswith("["):                      # [::1]:8088
        host = raw[1:raw.find("]")] if "]" in raw else raw
    else:
        host = raw.rsplit(":", 1)[0] if raw.count(":") == 1 else raw
    # имя без точки разрешает сама сеть клиники, снаружи его не завести; число в DNS не подменить
    if host == "localhost" or host.endswith(".localhost") or "." not in host:
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    return host in _EXTRA_HOSTS


def client_is_local(request: Request) -> bool:
    """Запрос пришёл с ЭТОГО компьютера, а не из сети клиники.

    Нужна первичной установке PIN: пока auth.json нет, журнал не защищён ничем,
    и при включённом «Acces din rețea» (bind 0.0.0.0, флаг переживает
    переустановку) любой компьютер сети мог бы назначить себе первый PIN и
    стать единственным директором. Спрашиваем ПИРА соединения, а не заголовки:
    X-Forwarded-* пишет кто угодно, а uvicorn без --proxy-headers их и не
    разбирает. Пустой адрес — отказ: неоткуда не значит «отсюда».
    """
    host = (request.client.host or "") if request.client else ""
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    # dual-stack отдаёт loopback как ::ffff:127.0.0.1, а у ipaddress такой
    # адрес НЕ is_loopback — разворачиваем в честный IPv4
    mapped = getattr(addr, "ipv4_mapped", None)
    return (mapped or addr).is_loopback


# только с этого ПК: подсмотренная в Wi-Fi кука директора давала бы с телефона то, что не
# возвращается; смены своего PIN тут нет намеренно — нужен старый PIN, врачу с телефона нужна
LOCAL_ONLY = frozenset({
    "/admin/settings/crypt/sheet",              # лист с ключом картотеки
    "/admin/settings/crypt/confirm",            # включить шифрование
    "/api/settings/crypt/prepare",
    "/api/settings/crypt/off",                  # расшифровать картотеку
    "/admin/backup/export",                     # вся картотека архивом
    "/api/settings/backup/auto",                # куда уходят копии (и пароль)
    "/api/settings/backup/restore/stage",       # чужая копия вместо картотеки
    "/api/settings/backup/restore/confirm",
    "/api/settings/users",                      # завести/поправить учётку
    "/api/settings/users/{uid}/delete",
    # кто ставит новую версию и кто меняет настройки клиники: выдача права живёт рядом с учётками
    "/api/settings/system/updaters",
    "/api/settings/security/clinic-by",
    # телефоны для броней: чужой телефон, подключённый из сети, ставил бы брони в журнал клиники
    "/api/settings/phones/link",
    "/api/settings/phones/link/end",
    "/api/settings/phones/{pid}/off",
    "/api/settings/phones/rez-by",
    "/api/settings/app-here",
    # само обновление: программа закрывается посреди приёма у всей клиники
    "/admin/update/run",
    # выгрузки картотеки и журнала файлом: книга пациентов по отбору и журнал за период
    # (он же «Excel» дня и кнопка Statistici)
    "/admin/patients.xlsx",
    "/admin/export.xlsx",
    # список пациентов файлом В программу и его отмена: зеркало выгрузки
    "/api/pimport/check",
    "/api/pimport/run",
    "/api/pimport/report",
    "/api/pimport/undo",
    # склад: каталог файлом в программу и его отмена, движения месяца файлом
    "/api/stock/import/check",
    "/api/stock/import/run",
    "/api/stock/import/{doc_id}/undo",
    "/admin/stoc/miscari.xlsx",
    # прайс файлом в программу: одним действием меняются цены всей клиники
    "/api/tarife/import/check",
    "/api/tarife/import/run",
    # связь с аккаунтом Google клиники: откуда события приходят во вкладку и где лежит ключ к ним;
    # возврат из Google (`/google/back`) проверяет пира сам — куки там нет
    "/api/gcal/google/connect",
    "/api/gcal/google/calendar",
    "/api/gcal/google/disconnect",
    # перенос из Google в журнал пачкой, его отмена и настройки автопереноса — зеркало импорта Excel
    "/api/gcal/batch/check",
    "/api/gcal/batch/run",
    "/api/gcal/moves/undo",
    "/api/gcal/auto",
    "/api/gcal/sms",
    # календарь врача в его Google: где лежит ключ к календарю врача и что видно в событиях
    "/api/gdoc/{dk}/connect",
    "/api/gdoc/{dk}/disconnect",
    "/api/gdoc/level",
})


def remote_notice(request: Request, code: str = "only_local") -> dict | None:
    """Экран открыт НЕ с этого ПК: подсказка словами сервера (`only_local`)
    для модели экрана — её рисуют вместо кнопок маршрутов из `LOCAL_ONLY`
    (кнопка, которая заведомо упадёт, хуже строки «это делается на главном
    компьютере»). None — с этого ПК."""
    if client_is_local(request):
        return None
    from .layout import msg_view       # отложенный: layout сам импортирует auth
    return msg_view(code)


def local_only(request: Request, *, page: bool = False, words: str = "only_local"):
    """Отказ из сети маршруту `LOCAL_ONLY` (None — с этого ПК): JSON 403 или страница (`page`); `words` — чьими словами."""
    if client_is_local(request):
        return None
    # отложенный импорт: layout сам импортирует auth
    from fastapi.responses import HTMLResponse
    from .layout import msg_json, msg_text
    if not page:
        return msg_json(False, "only_local", status=403, text=msg_text(words))
    import html as _html
    return HTMLResponse(
        "<!doctype html><html lang='ro'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<title>DentPilot</title></head><body style='font-family:system-ui,"
        "sans-serif;max-width:560px;margin:12vh auto;padding:0 16px;"
        "line-height:1.6;color:#162033'>"
        f"<p>{_html.escape(msg_text('only_local'))}</p>"
        "<p><a href='/admin/settings'>Setări</a></p></body></html>",
        status_code=403)


# --- сигнализация auth.json: след, а не замок (у кого файл, у того и база рядом) ---

TAMPER_ALERT = ""          # текст непогашенного предупреждения (один процесс)


def set_tamper_alert(text: str) -> None:
    global TAMPER_ALERT
    TAMPER_ALERT = text


def tamper_alert() -> str:
    return TAMPER_ALERT


def auth_file_fp() -> str:
    """Отпечаток auth.json как БАЙТОВ на диске; '' — файла нет. Именно байты, а
    не разобранный JSON: переформатирование файла руками — тоже вмешательство."""
    p = _auth_path()
    try:
        return (hashlib.sha256(p.read_bytes()).hexdigest()
                if p and p.exists() else "")
    except OSError:
        return ""


# Отпечаток в базе, когда файл был и пропал: пустой значил бы «PIN не ставили никогда»
# и открывал бы первую установку любому, кто удалил файл и перезапустил программу.
AUTH_GONE = "gone"


async def remember_auth_file() -> None:
    """Запомнить отпечаток после своей записи auth.json."""
    await db.set_meta("auth_fp", auth_file_fp() or AUTH_GONE)


# --- защита от подбора через форму ---
# Ступени от строгой к мягкой: сколько неудач подряд -> на сколько секунд закрыть.
_LOCK_STEPS = ((12, 900), (8, 300), (5, 30))
# Пороги лестницы — наружу для журнала: всплеск подбора пишется в ленту на
# СТУПЕНЯХ, а не на каждой неудаче. Считать от _LOCK_STEPS, не копией: копия
# разъехалась бы при первой правке лестницы.
LOCK_STEP_COUNTS = tuple(cnt for cnt, _sec in _LOCK_STEPS)
# Пауза на КАЖДОЙ неудаче, ещё до блокировки: превращает «10 000 попыток за
# минуту» в часы, а живому человеку стоит одного мгновения.
FAIL_DELAY = 0.7
_fail_mem: dict = {}          # без папки данных (нет DATABASE_URL) — помним в ОЗУ


def _fail_path() -> pathlib.Path | None:
    d = _data_dir()
    return d / "auth_fail.json" if d else None


def _state_read(p: pathlib.Path) -> dict:
    """Состояние счётчика с диска. Нечитаемое — это ПУСТО, а не отказ во входе:
    иначе повреждённый файл запирал бы клинику наглухо."""
    if p.exists():
        try:
            got = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return got if isinstance(got, dict) else {}
    return {}


def _state_write(p: pathlib.Path, st: dict) -> None:
    """Атомарно, как auth.json: усечённый файл читается пустым — счётчик обнулился бы подборщику."""
    tmp = p.with_name(p.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(st))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except OSError:
        # сбой записи не должен превращаться в отказ во входе; прежнее
        # состояние файла при этом цело — replace до него не дошёл
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _fail_state() -> dict:
    p = _fail_path()
    return dict(_fail_mem) if p is None else _state_read(p)


def _fail_save(st: dict) -> None:
    p = _fail_path()
    if p is None:
        _fail_mem.clear()
        _fail_mem.update(st)
        return
    _state_write(p, st)


def _lock_for(n: int) -> int:
    """Секунды блокировки после n неудач; одна лестница на все формы PIN — копия разъехалась бы."""
    return next((sec for cnt, sec in _LOCK_STEPS if n >= cnt), 0)


# --- счётчик на устройство и общий заслон по сети, оба в auth_fail.json ---
# пустой peer (шлюз демо, нет адреса) — один общий счётчик, его обнуляет удачный вход
PEER_LOCAL = "local"
_NET_FACTOR = 3
# Ступени общего заслона — для ленты (как LOCK_STEP_COUNTS у устройства)
NET_STEP_COUNTS = tuple(cnt * _NET_FACTOR for cnt in LOCK_STEP_COUNTS)
_QUIET = max(sec for _n, sec in _LOCK_STEPS)      # распад общего счётчика
_PEER_KEEP = 24 * 3600                              # забытые устройства уходят
_PEER_CAP = 500                                     # потолок записей в файле


def client_peer(request: Request) -> str:
    """Ключ устройства для счётчика неудач по ПИРУ соединения (не по
    заголовкам: X-Forwarded-* пишет кто угодно). '' — считать по-старому."""
    from . import demo                 # core → core; у demo импортов auth нет
    if demo.on():
        return ""
    host = (request.client.host or "") if request.client else ""
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return ""
    addr = getattr(addr, "ipv4_mapped", None) or addr
    return PEER_LOCAL if addr.is_loopback else str(addr)


def peer_label(peer: str) -> str:
    """Как назвать устройство в ленте клиники."""
    return "acest calculator" if peer == PEER_LOCAL else peer


def _peer_of(st: dict, peer: str) -> dict:
    p = (st.get("peers") or {}).get(peer)
    return p if isinstance(p, dict) else {}


def _global_fails(st: dict, now: float, decays: bool) -> int:
    """Общий счётчик с распадом после тишины — только у слоя на устройство."""
    if decays and now - float(st.get("at") or 0) > _QUIET:
        return 0
    return int(st.get("fails", 0))


def lock_left(peer: str = "") -> int:
    """Сколько секунд вход закрыт для этого устройства (0 — открыт):
    своя блокировка и, кроме стойки, общая по сети."""
    st, now = _fail_state(), time.time()
    left = 0
    if peer != PEER_LOCAL:
        left = max(left, int(float(st.get("until") or 0) - now))
    if peer:
        left = max(left, int(float(_peer_of(st, peer).get("until") or 0) - now))
    return max(0, left)


def note_fail(peer: str = "") -> int:
    """Записать неудачу, вернуть срок блокировки для ЭТОГО устройства в
    секундах (0 — ещё пускаем).

    Счётчик после снятия блокировки НЕ обнуляется намеренно: иначе перебор
    продолжается пачками по пять, а так каждая следующая ошибка снова стоит
    полминуты. Обнуляет только удачный вход (с того же устройства).
    """
    st, now = _fail_state(), time.time()
    if peer != PEER_LOCAL:
        n = _global_fails(st, now, decays=bool(peer)) + 1
        # с устройством общий слой — заслон, ступени втрое выше; без него
        # (старый режим) — прежняя лестница как есть
        lock = _lock_for(n // _NET_FACTOR if peer else n)
        st.update({"fails": n, "until": now + lock if lock else 0, "at": now})
    if peer:
        peers = {k: v for k, v in (st.get("peers") or {}).items()
                 if isinstance(v, dict) and now - float(v.get("at") or 0) <= _PEER_KEEP}
        m = int(_peer_of(st, peer).get("fails", 0)) + 1
        lock = _lock_for(m)
        peers[peer] = {"fails": m, "until": now + lock if lock else 0, "at": now}
        if len(peers) > _PEER_CAP:          # подборщик со сменой адресов не
            for k in sorted(peers, key=lambda k: peers[k]["at"])[:-_PEER_CAP]:
                peers.pop(k)                # раздует файл до бесконечности
        st["peers"] = peers
    _fail_save(st)
    return lock_left(peer)


def note_ok(peer: str = "") -> None:
    """Удачный вход прощает своё устройство; общий счётчик — только без устройства."""
    # иначе каждый вход сотрудника с телефона давал бы подборщику новые попытки
    st = _fail_state()
    if peer:
        peers = dict(st.get("peers") or {})
        peers.pop(peer, None)
        st["peers"] = peers
    else:
        st.update({"fails": 0, "until": 0})
    _fail_save(st)


def fail_count(peer: str = "") -> int:
    """Сколько неудач подряд накоплено — у устройства (peer) или общих по сети.
    Для журнала входов: сам счётчик обнуляется удачным входом, и серия подбора
    иначе исчезала бы без следа."""
    st = _fail_state()
    if peer:
        return int(_peer_of(st, peer).get("fails", 0))
    # распад здесь безвреден и для старого режима: ленту спрашивают сразу
    # после note_fail, когда `at` — только что
    return _global_fails(st, time.time(), decays=True)


# --- подтверждение ЧУЖОГО корня (экран раздвоения; почему не verify_pin — migration-p2.md) ---
# auth.json лежит рядом с базой, не внутри: читается, не открывая базу ни одним драйвером

SRC_OK = "ok"              # PIN подошёл — источник подтверждён
SRC_BAD = "bad"            # не подошёл: попытка засчитана в НАЗНАЧЕНИИ
SRC_LOCKED = "locked"      # подбор: закрыто на N секунд, оракул не спрошен
SRC_NO_AUTH = "no-auth"    # в источнике нет auth.json — подтверждать нечем
SRC_BROKEN = "broken"      # auth.json есть, но не читается
SRC_NO_USERS = "no-users"  # читается, но учётных записей в нём нет

# исходы, на которых миграция останавливается: пропуск значил бы, что картотеку выбирает любой
# за машиной; три, а не один — «PIN не ставили» и «файл повреждён» ведут в разные стороны
SRC_STOP = (SRC_NO_AUTH, SRC_BROKEN, SRC_NO_USERS)

# свой файл, не auth_fail.json: секреты разные, общий счётчик связал бы вход в журнал и миграцию
SRC_FAIL_NAME = "srcpin_fail.json"


def source_auth_file(source_root: pathlib.Path | str) -> pathlib.Path:
    """Где в чужом корне лежит auth.json: раскладка у `relocate` — у чужого корня `db_dir()` нет."""
    return pathlib.Path(source_root) / relocate.DATA_REL / AUTH_NAME


class SourcePinAttempts:
    """Счётчик подтверждения источника: живёт в назначении, папку называет вызывающий."""

    def __init__(self, dest_dir: pathlib.Path | str):
        if dest_dir is None:
            raise ValueError("счётчику попыток нужна папка назначения")
        self.dir = pathlib.Path(dest_dir)
        self.path = self.dir / SRC_FAIL_NAME

    def closed_for(self) -> int:
        """Сколько секунд подтверждение закрыто (0 — открыто)."""
        return max(0, int(_state_read(self.path).get("until", 0) - time.time()))

    def fails(self) -> int:
        return int(_state_read(self.path).get("fails", 0))

    def count_fail(self) -> int:
        """Записать неудачу, вернуть срок блокировки. Лестница общая
        (`_lock_for`), счётчик свой."""
        n = self.fails() + 1
        lock = _lock_for(n)
        _state_write(self.path,
                     {"fails": n, "until": time.time() + lock if lock else 0})
        return lock

    def clear(self) -> None:
        _state_write(self.path, {"fails": 0, "until": 0})


def destination_attempts() -> SourcePinAttempts:
    """Счётчик там, где программа работает СЕЙЧАС, — то есть в назначении."""
    d = _data_dir()
    if d is None:
        raise RuntimeError("папка данных не названа — подтверждать негде")
    return SourcePinAttempts(d)


def _src(outcome: str, why: str, attempts: SourcePinAttempts,
         lock: int = 0) -> dict:
    return {"outcome": outcome, "ok": outcome == SRC_OK, "lock_left": lock,
            "fails": attempts.fails(), "stop": outcome in SRC_STOP, "why": why}


async def verify_source_pin(source_root: pathlib.Path | str, pin: str,
                            attempts: SourcePinAttempts) -> dict:
    """Подтвердить чужой корень его PIN — чистое чтение; вердикт `SRC_*` без записи вошедшего."""
    src = pathlib.Path(source_root)
    # счётчик внутри источника — громкая ошибка: тихо это была бы исправная с виду миграция,
    # оставившая в источнике лишний файл
    try:
        inside = (attempts.path.resolve().is_relative_to(src.resolve())
                  if src.exists() else False)
    except OSError:
        inside = False
    if inside:
        raise ValueError(
            f"счётчик попыток внутри источника ({attempts.path}) — "
            f"подтверждение обязано оставить {src} нетронутым")

    # Блокировка спрашивается ДО источника: закрытое подтверждение не читает
    # чужой файл вовсе, и перебор упирается в ту же лестницу, что вход.
    if (lock := attempts.closed_for()) > 0:
        return _src(SRC_LOCKED, "подбор: подтверждение закрыто", attempts, lock)

    p = source_auth_file(src)
    if not p.exists():
        return _src(SRC_NO_AUTH, f"в источнике нет {p.name}", attempts)
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _src(SRC_BROKEN, f"{p.name} не читается", attempts)
    users = _users(rec) if isinstance(rec, dict) else []
    if not users:
        return _src(SRC_NO_USERS, f"в {p.name} нет учётных записей", attempts)

    for u in users:
        want = u.get("hash", "")
        try:
            got = _derive(pin, u.get("salt", ""), u.get("kdf", KDF),
                          int(u.get("iter") or KDF_ITER))
        except (TypeError, ValueError):
            continue        # запись из будущей версии: не наше дело её чинить
        if want and hmac.compare_digest(got, want):
            # здесь verify_pin переписал бы файл v1→v2; источник остаётся байт в байт
            attempts.clear()
            return _src(SRC_OK, "источник подтверждён", attempts)

    lock = attempts.count_fail()
    await asyncio.sleep(FAIL_DELAY)
    return _src(SRC_BAD, "PIN не подошёл", attempts, lock)


# --- то, что зовёт экран, и больше ничего: правда о PIN, хешах и лестнице живёт здесь ---


async def confirm_source(source_root: pathlib.Path | str, pin: str) -> dict:
    """Подтвердить выбранный корень его PIN. Счётчик — там, где писать можно."""
    return await verify_source_pin(source_root, pin, destination_attempts())


def source_pin_closed_for() -> int:
    """На сколько секунд подтверждение закрыто подбором (0 — открыто)."""
    return destination_attempts().closed_for()
