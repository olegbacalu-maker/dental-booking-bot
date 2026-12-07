"""Лицензия в программе: обвязка машины состояний (L3).

`license.json` и память `license.state` лежат в папке `clinic.json` — там же,
где логотип (`theme.logo_dir`) и будущий `device.json` (P7): переживают
переустановку, в архив не уезжают (белый список бэкапа их не знает). Зеркало
памяти — в `schema_meta`: файл памяти стереть проще, чем базу, а архив,
восстановленный на новой машине, приносит с собой и то, что программа уже
приняла.

Только настольное издание: у облака и демо без ключа файла нет и ворот (L4)
нет. `current()` там отвечает None, и вызывающий обязан читать это как
«лицензия не применяется», а не как «лицензии нет».

⚠️ Пустота картотеки берётся на старте и при `refresh()`, не на каждом
вопросе: стена активации (L5) держит пустую картотеку пустой, а импорт файла
идёт через `refresh()`.

Автообновление (L13): если в принятом файле есть `renew`, программа раз в
сутки спрашивает `renew.url` (провод — license_renew.py) и заменяет файл
ТОЛЬКО на тот, чей `seq` выше принятого, проверив его тем же `open_envelope`,
что и файл из письма. Сервера нет — программа живёт как жила: по файлу на
диске и по памяти. Кнопка «Verifică acum» на странице лицензии делает тот же
запрос сейчас.

Активация без файла (26.09): на странице активации директор заполняет заявку
на пробный, программа шлёт её на сервер (`/v1/trial`), получает токен своей
новой клиники и кладёт его в `license.pending` рядом с `license.json`. Дальше
тот же запрос `renew`, только по токену заявки и часто (`PENDING_EVERY`),
пока сервер не выдаст файл: в режиме auto — сразу, в approve — когда Олег
нажмёт «Выдать». Файл проходит тот же `open_envelope`, заявка стирается, и
программа живёт дальше обычным суточным автообновлением. 401 по токену
заявки — её скрыли в админке: заявка стирается, страница говорит об этом.
Новый компьютер клиники, которая уже есть у DentPilot: сервер не заводит её
второй раз, а шлёт код на e-mail, записанный у неё, и отвечает `verify_id`;
директор вводит код, `/v1/verify` отдаёт токен клиники — и дальше то же:
`license.pending`, запрос файла. Файл из письма — запасной путь без интернета.

Оплата из программы (02.10): «Plătește acum» в баннере и на странице лицензии —
ссылка в системный браузер на `/plata/<ключ>` программы; та спрашивает у сервера,
выдавшего файл, страницу оплаты (`/v1/pay-link`), переводит туда браузер и на
два часа учащает запрос файла, чтобы оплата картой дошла до программы за минуты.

E-mail клиники (27.10, план В): сервер включает программу сразу, а ящик просит
подтвердить ссылкой или кодом из письма. Подтверждён ли он, программа узнаёт из
ответа суточного запроса (заголовки рядом с файлом, `rn.mailbox`) и из ответов
трёх действий директора на странице лицензии — код, «Retrimite», «Schimbă
adresa» (`email_action`, `/v1/email/*` у сервера, выдавшего файл). Состояние —
только в памяти процесса: суточный запрос идёт на старте. ⛔ Неподтверждённый
ящик ничего не запирает — строка плитки и блок страницы лицензии, и только.

Акт акцепта условий (29.10, план § 3.2 A/C; сервер — cloud/app/terms.py): галочка
условий при активации уходит серверу ВЕРСИЕЙ (`terms` = TERMS_VERSION) и именем
(`actor`), сервер пишет акт и отвечает квитанцией `{id, version, at}`; программа кладёт
квитанцию в `contract\\acceptare-<версия>.json` папки данных (`paths.contract_dir`) —
вне `dental.db` и её шифра, это бумага клиники к договору. Импорт файла (без сервера)
даёт квитанцию без id, и первый удачный `renew_once` досылает её (`/v1/terms/accept`),
как `license.pending`. Суточный ответ несёт `X-DentPilot-Terms` — старшую принятую
версию клиники с любого её компьютера. Версия новее принятой (или квитанций нет у
клиники с лицензией — активированные до 29.10) — баннер «Termenii și condițiile s-au
actualizat» директору с галочкой и «Accept» (`accept_terms`): ⛔ уведомление, не замок
(условия § 13), в режиме чтения не показывается — там и принимать нечем.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone

from .. import db, paths
from . import license_renew as rn
from . import license_state as st
from . import rsa_verify

log = logging.getLogger("license")

FILE_NAME = "license.json"
STATE_NAME = "license.state"
# Личность машины (P7, 02.10): `device.json` рядом с clinic.json — переживает
# переустановку, в бэкап не едет (белый список backup.py), на другой машине
# заводится свой. Уходит серверу заголовком при каждом его запросе: по нему
# сервер ведёт флот — какой компьютер на какой версии (cloud.md › «Флот»).
DEVICE_NAME = "device.json"
ENV_KEYS = "DENTART_LICENSE_KEYS"
META_FIRST, META_SEEN, META_ACCEPTED = "lic_first", "lic_seen", "lic_accepted"
STATE_WRITE_EVERY = timedelta(days=1)      # last_seen пишется на старте и раз в сутки
READONLY_CODE = "license_readonly"         # код отказа: в MSG_BANNER, в ?msg= и в JSON
READONLY_TRIAL_CODE = "license_readonly_trial"   # тот же отказ словами пробного: у него кончился не абонемент
MISSING_CODE = "license_missing"           # то же для стены: файла нет, картотека пуста
TERMS_CODE = "license_terms"               # импорт без галочки «accept Termenii»
# Договор с клиникой — публичные условия сайта (п. 1: действуют с активации
# первого файла). Директор принимает их галочкой на странице активации, и
# летопись пишет, КТО принял и КАКУЮ версию: версия — дата «Ultima
# actualizare» страницы. `test_structure` сверяет оба значения с
# docs/site/termeni.html — поменялись условия, меняется и дата здесь.
TERMS_URL = "https://dentpilot.md/termeni.html"
TERMS_VERSION = "03.12.2026"        # новая дата — клиника принимает условия заново (баннер повторного акцепта)
# Активация без файла (26.09): заявка на пробный уходит на сервер лицензий.
# Боевой адрес — здесь (тот же, что умолчание DP_BASE_URL сервера, сверяет
# cloud/tests/test_renew.py); окружение — только для стенда тестов и только
# https или loopback, как renew.url.
SERVER_URL = "https://cloud.dentpilot.md"
SERVER_ENV = "DENTART_LICENSE_SERVER"
TRIAL_PATH = "/v1/trial"
VERIFY_PATH = "/v1/verify"                  # код из письма (новый компьютер) → токен
PENDING_NAME = "license.pending"            # токен заявки, пока файл не выдан
PENDING_EVERY = timedelta(minutes=1)        # пока заявка ждёт — спрашивать часто
PENDING_EVERY_ENV = "DENTART_LICENSE_PENDING_S"   # стенд: секунды вместо минуты
# Исходы заявки — коды для ?msg= (MSG_BANNER в layout)
REQUEST_SENT, REQUEST_REFUSED = "license_requested", "license_request_refused"
REQUEST_OFFLINE, REQUEST_DECLINED = "license_request_offline", "license_request_declined"
REQUEST_CODE, CODE_BAD = "license_request_code", "license_code_bad"
# Адреса, открытые и за стеной: сама активация и всё, что нужно, чтобы до неё дойти
WALL_FREE = ("/admin/license", "/admin/login", "/admin/logout", "/admin/setup",
             "/admin/recover")
RENEW_EVERY = timedelta(days=1)            # суточный запрос к renew.url (L13)
RENEW_TIMEOUT = rn.TIMEOUT
# Исходы запроса — и коды баннера кнопки «Verifică acum» (MSG_BANNER в layout)
RENEWED, RENEW_SAME, RENEW_OFFLINE, RENEW_REFUSED, RENEW_BAD, RENEW_NONE = (
    "renewed", "same", "offline", "refused", "bad", "none")
RENEW_CODES = {RENEWED: "license_renewed", RENEW_SAME: "license_renew_same",
               RENEW_OFFLINE: "license_renew_offline", RENEW_REFUSED: "license_renew_refused",
               RENEW_BAD: "license_renew_bad", RENEW_NONE: "license_renew_none"}
# «Plătește acum» (02.10): страница оплаты у ТОГО ЖЕ сервера, что выдал файл
# (origin `renew.url` + PAY_PATH), — токен не уходит туда, куда не уходит
# суточный запрос. Ответ принимается, только если ведёт на его же PAY_PAGE:
# иначе программа отправила бы браузер клиники по любому адресу из ответа.
PAY_PATH = "/v1/pay-link"
PAY_PAGE = "/plata/"
PAY_WATCH = timedelta(hours=2)        # после нажатия спрашивать файл каждые PENDING_EVERY
PAY_TICKET_TTL = timedelta(hours=2)   # ключ ссылки «Plătește acum» в странице программы
PAY_OK, PAY_NONE, PAY_OFFLINE, PAY_REFUSED = "ok", "none", "offline", "refused"
# Подтверждение e-mail клиники (27.10): пути у ТОГО ЖЕ сервера, что выдал файл (как PAY_PATH),
# и коды ответа для ?msg= (MSG_BANNER в layout); отказ сервера страница дописывает его словами
EMAIL_PATHS = {"code": "/v1/email/code", "confirm": "/v1/email/confirm", "change": "/v1/email/change"}
EMAIL_SENT, EMAIL_CONFIRMED, EMAIL_CHANGED = "license_email_sent", "license_email_confirmed", "license_email_changed"
EMAIL_REFUSED, EMAIL_OFFLINE = "license_email_refused", "license_email_offline"
# Баннер «e-mail neconfirmat» (Олег 27.10, через координатора): «Mai târziu» прячет его на неделю
# для всей клиники — метка в schema_meta (переживает перезапуск), читается при первом запросе файла
META_MAIL_LATER = "lic_mail_later"
MAIL_LATER = timedelta(days=7)
# «Deschide contul clinicii» (27.10, сервер — cloud/app/contlink.py): вход в кабинет СВОЕЙ
# клиники без кода — тот же путь, что у «Plătește acum», и те же исходы PAY_*: origin
# `renew.url` + CONT_PATH, Bearer файла, ответ — только CONT_PAGE того же сервера (одноразовая
# ссылка на 5 минут); ключ в странице — тот же pay_ticket, его рисуют только директору.
CONT_PATH = "/v1/cont-link"
CONT_PAGE = "/cont/intra/"
# Акт акцепта условий (29.10): путь у ТОГО ЖЕ сервера, что выдал файл (как PAY_PATH), имя файла
# квитанции в папке contract и код ответа «принято» (MSG_BANNER в layout)
TERMS_PATH = "/v1/terms/accept"
RECEIPT_PREFIX = "acceptare-"
TERMS_OK = "license_terms_ok"

_dir: pathlib.Path | None = None
_result: tuple[str, object | None] | None = None
_mem = st.Memory()
_status: st.Status | None = None
_patients = False
_written: datetime | None = None
_keys_present = False
_renew: dict = {"at": None, "outcome": "", "seq": 0}   # последняя попытка этого процесса
_renew_task: asyncio.Task | None = None
_renew_lock: asyncio.Lock | None = None
_wake: asyncio.Event | None = None          # будит суточный цикл, когда появилась заявка
# Последняя заявка этого процесса — для страницы: что написал сервер при отказе,
# что вписал директор (форма заполняется заново), скрыта ли ждавшая заявка
_request: dict = {"text": "", "fields": {}, "declined": False, "verify_id": ""}
_pay: dict = {"until": None}           # частый опрос после «Plătește acum» — до этого момента
_tickets: dict[str, datetime] = {}     # ключи ссылки «Plătește acum» → срок
# Ящик клиники, как его назвал сервер последним ответом: email, confirmed (None — не знаем:
# сервер не сказал или не спрашивали); text — отказ последнего действия словами сервера
_mailbox: dict = {"email": "", "confirmed": None, "text": ""}
_mail_later: dict = {"until": None, "loaded": False}   # «Mai târziu» баннера: до какого момента молчать
# Старшая принятая версия условий по словам сервера (заголовок X-DentPilot-Terms суточного ответа):
# второй компьютер клиники не держит квитанций первого, а сервер помнит акты всех
_terms: dict = {"server": ""}


def folder() -> pathlib.Path | None:
    """Папка `clinic.json`. Считает `eng.config_path()` — единственный
    вычислитель этого места, второй запрещён его же докстрингом."""
    from .. import engine as eng   # на уровне модуля замкнул бы круг engine -> core
    try:
        return eng.config_path().parent
    except (RuntimeError, KeyError, OSError):
        return None


def keys() -> dict:
    return st.keys_from(rsa_verify.KEYS, os.environ.get(ENV_KEYS, ""), paths.is_frozen())


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _read_file(p: pathlib.Path) -> str | None:
    """None — файла нет; '' — есть, но не читается (это «не годен», не «нет»)."""
    try:
        return p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        log.warning("лицензия: %s не читается: %r", p.name, e)
        return ""


async def _meta_memory() -> st.Memory:
    d = {"first_start": await db.get_meta(META_FIRST),
         "last_seen": await db.get_meta(META_SEEN)}
    try:
        d.update(json.loads(await db.get_meta(META_ACCEPTED) or "{}"))
    except ValueError:
        pass
    return st.from_dict(d)


async def _meta_save(mem: st.Memory) -> None:
    d = st.to_dict(mem)
    if d["first_start"]:
        await db.set_meta(META_FIRST, d["first_start"])
    if d["last_seen"]:
        await db.set_meta(META_SEEN, d["last_seen"])
    if mem.accepted_seq:
        await db.set_meta(META_ACCEPTED, json.dumps(
            {k: d[k] for k in ("accepted_seq", "valid_until", "grace_until")}))


def _log(s: st.Status) -> None:
    say = log.info if s.state == st.ACTIVE else log.warning
    # ⚠️ Строка ASCII намеренно: stderr сервера на Windows пишет в файл в кодовой
    # странице консоли, и кириллица в нём превращается в \uXXXX — тест, ищущий
    # состояние в логе, не нашёл бы его на раннере CI.
    say("license: state=%s code=%s seq=%d valid_until=%s grace_until=%s",
        s.state, s.code or "-", _mem.accepted_seq,
        st.fmt(s.valid_until) if s.valid_until else "-",
        st.fmt(s.grace_until) if s.grace_until else "-")


async def startup() -> None:
    """Из хука старта main.py, после db.init."""
    await refresh()


async def refresh() -> st.Status | None:
    """Перечитать файл и память, пересчитать, записать память. Старт и импорт (L5)."""
    global _dir, _result, _mem, _status, _patients, _written, _keys_present
    d = folder()
    if d is None:
        log.warning("лицензия: папка клиники не определена, проверка не ведётся")
        return None
    text = _read_file(d / FILE_NAME)
    table = keys()
    _keys_present = bool(table)
    result = None if text is None else rsa_verify.open_envelope(text, table)
    mem = st.merge(st.load(d / STATE_NAME), await _meta_memory())
    patients = (await db.patients_total()) > 0
    status, mem = st.evaluate(result, _now(), mem, patients)
    st.save(d / STATE_NAME, mem)
    await _meta_save(mem)
    _dir, _result, _mem, _status, _patients, _written = d, result, mem, status, patients, status.now
    _log(status)
    return status


def applies() -> bool:
    """Применяется ли лицензия вообще: только когда есть хоть один ключ выдачи.

    ⭐ Без единого ключа нет ни стены, ни баннера, ни отказов. Ключи есть у
    собранного exe (константа `rsa_verify.KEYS`, с 02.10 — `2026a`) и у
    запуска из исходников с `DENTART_LICENSE_KEYS`; прогон, песочница `dev up`,
    демо-контейнер и облако ключей не имеют (`license_state.keys_from`) — иначе
    стена заперла бы каждый тестовый сервер и каждую копию демо без двери.
    Проверять поведение можно всегда — тесты подкладывают ключ окружением."""
    return _keys_present


def refuses(path: str, method: str) -> str:
    """Ворота записи (L4): код отказа для ЭТОГО запроса, '' — пропустить.
    Зовёт шлюз в main.py до маршрутизации — иначе 422 разбора тела опередил бы
    отказ, и клиника читала бы «неверные данные» там, где кончился абонемент.

    Чтение открыто всегда; облако, демо без ключа и запуск без ключей выдачи
    (`applies()`) ворот не видят; белый список — `license_state.READONLY_ALLOW`.
    За стеной (L5) запись отказывает тем же списком, но своим кодом: у свежей
    установки не «кончился абонемент», у неё нет файла."""
    if not st.gated(path, method):
        return ""
    s = current()
    if s is None or not applies() or st.allowed(path):
        return ""
    if s.wall:
        return MISSING_CODE
    if s.state != st.READONLY:
        return ""
    return READONLY_TRIAL_CODE if s.claim is not None and s.claim.plan == "trial" else READONLY_CODE


def walled(path: str, method: str = "GET") -> bool:
    """Стена активации (L5): пустая картотека без годного файла — каждый адрес
    журнала ведёт на /admin/license, кроме тех, без которых до неё не дойти.
    Класс экрана — как у режима восстановления (`main.py`, `_recovery_gate`).
    ⚠️ Только чтение: запись за стеной отвечает `refuses()` своим кодом, чтобы
    форма не уезжала на активацию без объяснения."""
    if (method not in st.READ_METHODS or not path.startswith("/admin")
            or path.startswith(WALL_FREE)):
        return False
    s = current()
    return s is not None and applies() and s.wall


async def _put(text: str) -> st.Status | None:
    """Записать файл рядом с clinic.json атомарно и перечитать. None — не записан.
    Одна запись на оба пути — импорт со страницы и файл с сервера (L13)."""
    d = folder()
    if d is None:
        return None
    p = d / FILE_NAME
    tmp = p.with_name(p.name + ".tmp")
    try:
        tmp.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        os.replace(tmp, p)
    except OSError as e:
        log.warning("лицензия: %s не записан: %r", p.name, e)
        return None
    return await refresh()


async def install(text: str, actor: str = "sistem") -> str:
    """Импорт файла со страницы активации: проверить, записать, перечитать.
    Возвращает код отказа или '' — файл лежит и принят.

    `actor` — имя директора, поставившего галочку условий: строка летописи и
    есть след принятия договора (кто, когда, какая версия). Файл, пришедший
    автообновлением, сюда не идёт — там договор уже принят."""
    if folder() is None:
        return rsa_verify.MALFORMED
    code, claim = rsa_verify.open_envelope(text, keys())
    if code:
        return code
    if _mem.accepted_seq and claim.seq < _mem.accepted_seq:
        return st.OLDER
    s = await _put(text)
    if s is None:
        return rsa_verify.MALFORMED
    if s.claim is not None:
        _pending_drop()                 # файл из письма опередил сервер — ждать больше нечего
        await db.log_clinic_event(
            "license", f"Licența a fost activată: valabilă până la "
                       f"{s.claim.valid_until.strftime('%d.%m.%Y')} (fișier {s.claim.seq}); "
                       f"acceptați Termenii și condițiile din {TERMS_VERSION}", actor=actor)
        # квитанция акцепта без сервера (29.10): досылается первым удачным renew_once
        _receipt_write(TERMS_VERSION, actor, s.claim.clinic, None)
    return ""


# ---------- автообновление (L13) ----------


# ---------- активация без файла: заявка на пробный (26.09) ----------


def server_url() -> str:
    """Сервер лицензий для заявки: боевой или стенд из окружения — только https
    или loopback (`rsa_verify.renew_url_ok`), иначе боевой."""
    u = os.environ.get(SERVER_ENV, "").strip().rstrip("/")
    return u if u and rsa_verify.renew_url_ok(u + "/") else SERVER_URL


def pending() -> dict | None:
    """Заявка, по которой программа ждёт файл: {url, token, at, actor, terms,
    clinic, email} — или None. Негодная запись (чужой адрес, короткий токен) —
    None: слать токен туда программа не станет."""
    d = folder()
    raw = _read_file(d / PENDING_NAME) if d is not None else None
    if not raw:
        return None
    try:
        p = json.loads(raw)
    except ValueError:
        return None
    if (not isinstance(p, dict) or not rsa_verify.renew_url_ok(p.get("url"))
            or not isinstance(p.get("token"), str) or len(p["token"]) < 32):
        return None
    return p


def _pending_write(p: dict) -> bool:
    d = folder()
    if d is None:
        return False
    f = d / PENDING_NAME
    tmp = f.with_name(f.name + ".tmp")
    try:
        tmp.write_text(json.dumps(p, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, f)
        return True
    except OSError as e:
        log.warning("лицензия: %s не записан: %r", f.name, e)
        return False


def _pending_drop() -> None:
    d = folder()
    if d is not None:
        try:
            (d / PENDING_NAME).unlink(missing_ok=True)
        except OSError as e:
            log.warning("лицензия: %s не удалён: %r", PENDING_NAME, e)


def last_request() -> dict:
    """Последняя заявка этого процесса: текст отказа сервера, поля формы, скрыта ли."""
    return {"text": _request["text"], "fields": dict(_request["fields"]),
            "declined": _request["declined"], "verify_id": _request["verify_id"]}


async def request_trial(fields: dict, actor: str) -> str:
    """Заявка на пробный со страницы активации → код для ?msg=.

    Сервер заводит клинику по правилам формы /proba и отдаёт её токен; токен
    ложится в `license.pending`, и сразу же — первый запрос файла: в режиме
    auto файл уже выдан, и программа активируется в этом же запросе
    (`license_ok`). Иначе — `license_requested`, и дальше цикл спрашивает
    сервер каждые PENDING_EVERY. Галочку условий проверил маршрут: серверу
    уходит согласие («consent»), в летопись — кто его дал."""
    if folder() is None or not applies():
        return REQUEST_OFFLINE
    body = {k: " ".join(str(fields.get(k) or "").split())
            for k in ("name", "idno", "contact_name", "email", "phone")}
    body["consent"] = "1"
    _request.update(text="", fields=body, declined=False, verify_id="")
    # акт акцепта (29.10): серверу — версия условий и кто принял; старый сервер лишние поля не читает
    payload = dict(body, terms=TERMS_VERSION, actor=actor[:60])
    outcome, data = await asyncio.to_thread(rn.request_trial, server_url() + TRIAL_PATH, payload,
                                            RENEW_TIMEOUT, _agent(), identity())
    if outcome == rn.REJECTED:
        _request["text"] = str(data.get("text"))[:300]
        vid = data.get("verify_id")
        if isinstance(vid, str) and 16 <= len(vid) <= 64:
            # клиника уже есть: код ушёл на её e-mail — страница спросит его
            _request["verify_id"] = vid
            return REQUEST_CODE
        return REQUEST_REFUSED
    url, token = data.get("url"), data.get("token")
    if (outcome != rn.ACCEPTED or not rsa_verify.renew_url_ok(url)
            or not isinstance(token, str) or len(token) < 32):
        return REQUEST_OFFLINE
    _receipt_write(TERMS_VERSION, actor, body["name"], _server_receipt(data.get("terms")))
    if not _pending_write({"v": 1, "url": url, "token": token, "at": st.fmt(_now()),
                           "actor": actor, "terms": TERMS_VERSION,
                           "clinic": body["name"], "email": body["email"]}):
        return REQUEST_OFFLINE
    await db.log_clinic_event("license", f"Cerere de perioadă de probă trimisă la DentPilot: "
                                         f"{body['name'][:60]}", actor=actor)
    result = await renew_once()
    wake()
    return "license_ok" if result == RENEWED else REQUEST_SENT


async def verify_code(code: str, actor: str) -> str:
    """Код из письма — новый компьютер той же клиники → код для ?msg=.

    Сервер меняет верный код на токен клиники, тот же, что в её файле; дальше —
    как у заявки: `license.pending`, запрос файла сразу. У клиники файл уже
    выдан, поэтому обычно это `license_ok` в этом же запросе."""
    vid = _request["verify_id"]
    if folder() is None or not applies():
        return REQUEST_OFFLINE
    if not vid:
        _request["text"] = ""                    # кода нет (перезапуск): слова страницы
        return CODE_BAD
    outcome, data = await asyncio.to_thread(rn.verify_code, server_url() + VERIFY_PATH, vid,
                                            "".join(str(code).split())[:12], RENEW_TIMEOUT, _agent(),
                                            identity(), {"terms": TERMS_VERSION, "actor": actor[:60]})
    if outcome == rn.REJECTED:
        _request["text"] = str(data.get("text"))[:300]
        return CODE_BAD
    url, token = data.get("url"), data.get("token")
    if (outcome != rn.ACCEPTED or not rsa_verify.renew_url_ok(url)
            or not isinstance(token, str) or len(token) < 32):
        return REQUEST_OFFLINE
    f = _request["fields"]
    _receipt_write(TERMS_VERSION, actor, f.get("name", ""), _server_receipt(data.get("terms")))
    if not _pending_write({"v": 1, "url": url, "token": token, "at": st.fmt(_now()),
                           "actor": actor, "terms": TERMS_VERSION,
                           "clinic": f.get("name", ""), "email": f.get("email", "")}):
        return REQUEST_OFFLINE
    _request.update(verify_id="", text="")
    await db.log_clinic_event("license", "Activare pe acest calculator cu codul trimis pe "
                                         "e-mailul clinicii", actor=actor)
    result = await renew_once()
    wake()
    return "license_ok" if result == RENEWED else REQUEST_SENT


def wake() -> None:
    """Разбудить цикл автообновления: появилась заявка — спрашивать часто, а не через сутки."""
    if _wake is not None:
        _wake.set()


def renew_target() -> tuple[str, str] | None:
    """(url, token) из файла на диске или None: файла нет, или в нём нет `renew`.

    Берётся из результата проверки, а не из состояния: файл, отвергнутый как
    старее принятого, всё равно знает адрес, по которому лежит новый."""
    claim = _result[1] if _result is not None else None
    if claim is None or claim.renew is None:
        return None
    return claim.renew["url"], claim.renew["token"]


def last_renew() -> dict:
    """Последняя попытка автообновления в этом процессе: страница и /api/license."""
    return dict(_renew)


# ---------- оплата из программы (02.10) ----------


def pay_endpoint() -> tuple[str, str] | None:
    """(адрес /v1/pay-link, токен) у сервера, выдавшего файл, или None: файла с
    `renew` нет. Адрес — origin `renew.url`: подпись файла заверяет его так же,
    как адрес суточного запроса."""
    t = renew_target()
    if t is None:
        return None
    u = urllib.parse.urlsplit(t[0])
    url = f"{u.scheme}://{u.netloc}{PAY_PATH}"
    return (url, t[1]) if rsa_verify.renew_url_ok(url) else None


def pay_available() -> bool:
    """Есть ли кому платить: лицензия применяется, и файл знает свой сервер."""
    return applies() and pay_endpoint() is not None


def pay_ticket() -> str:
    """Ключ ссылки «Plătește acum» для страницы, которую рисуют директору.

    ⭐ Зачем ключ: ссылка уходит в СИСТЕМНЫЙ браузер (target=_blank — окно
    программы отдаёт ему новые окна), а у того нет куки входа: вход в окне
    программы и в браузере разный. Маршрут `/plata/<ключ>` поэтому без входа,
    и пропуском служит ключ — его видит только тот, кому нарисовали кнопку.
    Один живой ключ на процесс: страница рисуется часто, копить ключи незачем;
    отдаётся ключ, у которого впереди больше половины срока, чтобы открытая
    страница не держала почти истёкший."""
    now = _now()
    for k in [k for k, until in _tickets.items() if until <= now]:
        del _tickets[k]
    for k, until in _tickets.items():
        if until - now > PAY_TICKET_TTL / 2:
            return k
    k = secrets.token_urlsafe(18)
    _tickets[k] = now + PAY_TICKET_TTL
    return k


def pay_ticket_ok(key: str) -> bool:
    until = _tickets.get(key or "")
    return until is not None and until > _now()


def _pay_page_ok(page, endpoint: str) -> bool:
    """Адрес из ответа сервера — его же страница оплаты, и ничего другого."""
    if not isinstance(page, str) or len(page) > 300:
        return False
    a, b = urllib.parse.urlsplit(page), urllib.parse.urlsplit(endpoint)
    return ((a.scheme, a.netloc) == (b.scheme, b.netloc) and a.path.startswith(PAY_PAGE)
            and len(a.path) > len(PAY_PAGE) and not a.query and not a.fragment)


# то же правило — адресу оплаты ноты SMS (sms_loop): страница оплаты того же сервера, и только она
pay_page_ok = _pay_page_ok


def paying() -> datetime | None:
    """До какого момента программа спрашивает файл часто после «Plătește acum»;
    None — не спрашивает (не нажимали, срок вышел или новый файл уже пришёл)."""
    u = _pay["until"]
    return u if u is not None and _now() < u else None


async def pay_link() -> tuple[str, str]:
    """«Plătește acum»: страница оплаты у сервера лицензий → (PAY_*, адрес или '').

    Удача заводит частый опрос на PAY_WATCH: оплата картой продлевает срок за
    минуты, и программа подхватывает новый файл сама, не дожидаясь суточного
    запроса (тот же приём, что у заявки, — PENDING_EVERY). Перевод идёт дольше:
    его подхватит суточный запрос или «Verifică acum»."""
    ep = pay_endpoint()
    if ep is None or not applies():
        return PAY_NONE, ""
    url, token = ep
    outcome, data = await asyncio.to_thread(rn.pay_link, url, token, RENEW_TIMEOUT, _agent(),
                                            identity())
    if outcome == rn.REFUSED:
        result, page = PAY_REFUSED, ""
    elif outcome == rn.ACCEPTED and _pay_page_ok(data.get("url"), url):
        result, page = PAY_OK, data["url"]
        _pay["until"] = _now() + PAY_WATCH
        wake()
    else:
        result, page = PAY_OFFLINE, ""
    # ⚠️ ASCII, как в _log: строку ищет тест в логе сервера на Windows
    log.warning("license: pay=%s", result)
    return result, page


# ---------- e-mail клиники (27.10) ----------


def _email_endpoint(kind: str) -> tuple[str, str] | None:
    """(адрес /v1/email/<…>, токен) у сервера, выдавшего файл, — как `pay_endpoint`."""
    t = renew_target()
    if t is None:
        return None
    u = urllib.parse.urlsplit(t[0])
    url = f"{u.scheme}://{u.netloc}{EMAIL_PATHS[kind]}"
    return (url, t[1]) if rsa_verify.renew_url_ok(url) else None


def mailbox() -> dict | None:
    """Ящик клиники для страницы, плитки и /api/license: {email, confirmed, text} или None —
    лицензия не применяется, у файла нет сервера или сервер о ящике ещё не сказал."""
    if not applies() or renew_target() is None or _mailbox["confirmed"] is None:
        return None
    return dict(_mailbox)


def mail_banner_due() -> bool:
    """Показывать ли баннер «e-mail neconfirmat»: ящик не подтверждён и «Mai târziu» не действует."""
    u = _mail_later["until"]
    return email_unconfirmed() and (u is None or _now() >= u)


async def mail_later() -> None:
    """«Mai târziu» баннера: молчать MAIL_LATER — в памяти и в schema_meta."""
    until = _now() + MAIL_LATER
    _mail_later.update(until=until, loaded=True)
    await db.set_meta(META_MAIL_LATER, st.fmt(until))


async def _mail_later_load() -> None:
    if _mail_later["loaded"]:
        return
    _mail_later.update(until=st.parse(await db.get_meta(META_MAIL_LATER)), loaded=True)


def email_unconfirmed() -> bool:
    """Напоминать ли директору: сервер сказал, что ящик не подтверждён."""
    box = mailbox()
    return box is not None and box["confirmed"] is False


async def email_action(kind: str, value: str = "", actor: str = "director") -> str:
    """Действие директора на странице лицензии → код для ?msg=: `code` — «Retrimite», `confirm` —
    код из письма (`value`), `change` — «Schimbă adresa» (`value` — новый ящик)."""
    ep = _email_endpoint(kind) if kind in EMAIL_PATHS and applies() else None
    if ep is None:
        return EMAIL_OFFLINE
    url, token = ep
    payload = {"code": "".join(value.split())[:12]} if kind == "confirm" else (
        {"email": "".join(value.split())[:200]} if kind == "change" else {})
    outcome, data = await asyncio.to_thread(rn.email_call, url, token, payload, RENEW_TIMEOUT, _agent(),
                                            identity())
    _mailbox["text"] = ""
    if outcome == rn.REJECTED:
        _mailbox["text"] = str(data.get("text"))[:300]
        return EMAIL_REFUSED
    email, ok = data.get("email"), data.get("confirmed")
    if outcome != rn.ACCEPTED or not isinstance(email, str) or "@" not in email or not isinstance(ok, bool):
        return EMAIL_OFFLINE
    was = dict(_mailbox)
    _mailbox.update(email=email[:200], confirmed=ok)
    log.warning("license: email=%s confirmed=%s", kind, ok)   # ⚠️ ASCII, как в _log
    if kind == "change":
        await db.log_clinic_event("license", f"Adresa de e-mail a clinicii la DentPilot a fost schimbată în "
                                             f"{email[:120]} (era {was['email'] or '—'})", actor=actor)
        return EMAIL_CHANGED
    if ok and was["confirmed"] is not True:
        await db.log_clinic_event("license", f"Adresa de e-mail a clinicii la DentPilot a fost confirmată: "
                                             f"{email[:120]}", actor=actor)
        return EMAIL_CONFIRMED
    return EMAIL_CONFIRMED if ok else EMAIL_SENT


def cont_endpoint() -> tuple[str, str] | None:
    """(адрес /v1/cont-link, токен) у сервера, выдавшего файл, или None — как pay_endpoint."""
    t = renew_target()
    if t is None:
        return None
    u = urllib.parse.urlsplit(t[0])
    url = f"{u.scheme}://{u.netloc}{CONT_PATH}"
    return (url, t[1]) if rsa_verify.renew_url_ok(url) else None


def cont_available() -> bool:
    """Есть ли кабинет, куда войти кнопкой: лицензия применяется, и файл знает свой сервер."""
    return applies() and cont_endpoint() is not None


def _cont_page_ok(page, endpoint: str) -> bool:
    """Адрес из ответа сервера — его же одноразовый вход в кабинет, и ничего другого."""
    if not isinstance(page, str) or len(page) > 300:
        return False
    a, b = urllib.parse.urlsplit(page), urllib.parse.urlsplit(endpoint)
    return ((a.scheme, a.netloc) == (b.scheme, b.netloc) and a.path.startswith(CONT_PAGE)
            and len(a.path) > len(CONT_PAGE) and "/" not in a.path[len(CONT_PAGE):]
            and not a.query and not a.fragment)


async def cont_link() -> tuple[str, str]:
    """«Deschide contul clinicii»: одноразовый вход в кабинет у сервера лицензий →
    (PAY_*, адрес или ''). Провод — тот же POST с Bearer, что у оплаты (rn.pay_link): сервер
    отвечает {url, expires_at}. Частого запроса файла не заводит — в кабинете не платят сразу."""
    ep = cont_endpoint()
    if ep is None or not applies():
        return PAY_NONE, ""
    url, token = ep
    outcome, data = await asyncio.to_thread(rn.pay_link, url, token, RENEW_TIMEOUT, _agent(),
                                            identity())
    if outcome == rn.REFUSED:
        result, page = PAY_REFUSED, ""
    elif outcome == rn.ACCEPTED and _cont_page_ok(data.get("url"), url):
        result, page = PAY_OK, data["url"]
    else:
        result, page = PAY_OFFLINE, ""
    # ⚠️ ASCII, как в _log: строку ищет тест в логе сервера на Windows
    log.warning("license: cont=%s", result)
    return result, page


# ---------- акт акцепта условий (29.10) ----------


def contract_dir() -> pathlib.Path | None:
    """Папка документов договора клиники: `paths.contract_dir` от папки данных, без неё — от папки
    `clinic.json` (прогон, исходники). None — писать некуда, квитанции не будет."""
    return paths.contract_dir(folder())


def _tv(v) -> tuple:
    """Порядок версий условий — по дате dd.mm.yyyy; пусто или не дата — раньше всех."""
    parts = str(v or "").split(".")
    if len(parts) == 3 and all(x.isdigit() for x in parts) and len(parts[2]) == 4:
        return int(parts[2]), int(parts[1]), int(parts[0])
    return (0, 0, 0)


def _server_receipt(data) -> dict | None:
    """Квитанция сервера из ответа заявки/кода: {id, version, at} или None (старый сервер)."""
    if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not data.get("at"):
        return None
    return {"id": data["id"][:40], "version": str(data.get("version") or "")[:10], "at": str(data["at"])[:20]}


def _receipt_path(version: str) -> pathlib.Path | None:
    d = contract_dir()
    return d / f"{RECEIPT_PREFIX}{version}.json" if d is not None else None


def receipts() -> list[dict]:
    """Квитанции акцепта на этом компьютере, по версии: негодный файл пропускается."""
    d = contract_dir()
    if d is None or not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob(f"{RECEIPT_PREFIX}*.json")):
        try:
            r = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(r, dict) and _tv(r.get("terms")) != (0, 0, 0):
            out.append(r)
    return out


def _receipt_write(version: str, actor: str, clinic: str, server: dict | None) -> bool:
    """Квитанция `contract\\acceptare-<версия>.json`: версия, кто, когда, клиника, ответ сервера
    (id, at) — или `server: null`, пока сервера не было (досылка — `_receipts_flush`). Квитанция
    той же версии, уже подтверждённая сервером, новой без сервера не затирается."""
    p = _receipt_path(version)
    if p is None:
        return False
    old = next((r for r in receipts() if r.get("terms") == version), None)
    if old is not None and old.get("server") and not server:
        return True
    rec = {"v": 1, "terms": version, "url": TERMS_URL, "actor": actor[:60], "at": st.fmt(_now()),
           "clinic": clinic[:120], "program": _agent(), "server": server}
    tmp = p.with_name(p.name + ".tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, p)
        return True
    except OSError as e:
        log.warning("лицензия: квитанция %s не записана: %r", p.name, e)
        return False


async def _receipts_flush(renew_url: str, token: str) -> None:
    """Квитанции без ответа сервера → POST /v1/terms/accept у сервера, выдавшего файл (origin
    `renew.url`, как PAY_PATH); удача — ответ ложится в квитанцию, отказ словами (версия не дата) —
    тоже, чтобы не слать вечно; сеть молчит — следующий раз."""
    todo = [r for r in receipts() if not r.get("server")]
    if not todo:
        return
    u = urllib.parse.urlsplit(renew_url)
    url = f"{u.scheme}://{u.netloc}{TERMS_PATH}"
    if not rsa_verify.renew_url_ok(url):
        return
    for r in todo:
        outcome, data = await asyncio.to_thread(rn.terms_accept, url, token,
                                                {"terms": r["terms"], "actor": r.get("actor") or ""},
                                                RENEW_TIMEOUT, _agent(), identity())
        if outcome == rn.ACCEPTED and (got := _server_receipt(data)) is not None:
            _receipt_write(r["terms"], r.get("actor") or "", r.get("clinic") or "", got)
            _terms["server"] = max(_terms["server"], r["terms"], key=_tv)
            log.warning("license: terms=sent version=%s", r["terms"])        # ⚠️ ASCII, как в _log
        elif outcome == rn.REJECTED:
            _receipt_write(r["terms"], r.get("actor") or "", r.get("clinic") or "",
                           {"error": str(data.get("text"))[:200], "at": st.fmt(_now())})
            log.warning("license: terms=rejected version=%s", r["terms"])


def terms_accepted() -> str:
    """Старшая принятая версия: квитанции этого компьютера и слово сервера; '' — ничего не известно."""
    return max([r["terms"] for r in receipts()] + [_terms["server"]], key=_tv, default="")


def terms_due() -> bool:
    """Просить ли принять условия заново: лицензия есть и действует (активна или льгота), а
    TERMS_VERSION новее всего, что принято. ⛔ Не замок: только баннер и блок страницы лицензии;
    в режиме чтения не просим — ворота всё равно не пропустят ответ."""
    s = current()
    if s is None or not applies() or s.claim is None or s.state not in (st.ACTIVE, st.GRACE):
        return False
    return _tv(TERMS_VERSION) > _tv(terms_accepted())


def terms_state() -> dict:
    """Для /api/license и страницы: версия программы, что принято, нужен ли повторный акцепт,
    есть ли квитанция текущей версии и подтверждена ли она сервером."""
    rec = next((r for r in receipts() if r.get("terms") == TERMS_VERSION), None)
    srv = rec.get("server") if rec else None
    return {"version": TERMS_VERSION, "accepted": terms_accepted() or None, "due": terms_due(),
            "receipt": rec is not None, "receipt_id": (srv or {}).get("id") if isinstance(srv, dict) else None}


async def accept_terms(actor: str) -> str:
    """«Accept» баннера или страницы лицензии: квитанция текущей версии (без сервера), летопись,
    и сразу попытка дослать серверу, выдавшему файл; сервера нет — дошлёт суточный запрос."""
    s = current()
    clinic = s.claim.clinic if s is not None and s.claim is not None else ""
    _receipt_write(TERMS_VERSION, actor, clinic, None)
    await db.log_clinic_event("license", f"Acceptați Termenii și condițiile DentPilot din {TERMS_VERSION} "
                                         f"(versiune actualizată)", actor=actor[:60])
    t = renew_target()
    if t is not None and applies():
        await _receipts_flush(t[0], t[1])
    return TERMS_OK


def _agent() -> str:
    from .. import engine as eng   # как в folder(): на уровне модуля замкнул бы круг
    return f"DentPilot/{eng.APP_VERSION}"


def device_id() -> str:
    """Идентификатор этой машины из `device.json` (P7); нет — завести. Пустая
    строка — папки нет или не пишется: запрос уходит без личности, и сервер
    считает компьютер неизвестным, а не падает."""
    d = folder()
    if d is None:
        return ""
    p = d / DEVICE_NAME
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        did = str(data.get("id") or "") if isinstance(data, dict) else ""
        if len(did) == 14 and did.startswith("d_") and all(c in "0123456789abcdef" for c in did[2:]):
            return did
    except (OSError, ValueError):
        pass
    import secrets
    did = "d_" + secrets.token_hex(6)
    tmp = p.with_name(p.name + ".tmp")
    try:
        tmp.write_text(json.dumps({"id": did, "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
                                  ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, p)
    except OSError as e:
        log.warning("лицензия: %s не записан: %r", DEVICE_NAME, e)
        return ""
    return did


def identity() -> dict:
    """Заголовки личности машины для сервера лицензий (флот, 02.10): компьютер,
    канал обновления, Windows. Версия программы — в User-Agent (`_agent`). Без
    имени пользователя и без данных пациентов — политика сайта § 5."""
    import platform
    from .. import update as upd   # отложенный импорт, как engine в folder()
    return {"X-DentPilot-Device": device_id(), "X-DentPilot-Channel": upd.channel(),
            "X-DentPilot-OS": " ".join(f"{platform.system()} {platform.release()} "
                                       f"({platform.version()})".split())[:60]}


async def renew_once() -> str:
    """Один запрос к renew.url: исход из RENEW_*; RENEW_NONE — спрашивать некого.

    Файл заменяется ТОЛЬКО на seq выше принятого: ответ сервера проходит тот
    же `open_envelope` и то же правило, что файл из письма. Всё, что не «новый
    годный файл», оставляет диск и состояние как были — программа живёт по
    файлу, который у неё есть, и без сервера (cloud.md › «Пять запретов»).
    Сеть — в потоке, чтобы не держать цикл событий; замок — чтобы суточный
    запрос и кнопка не писали файл наперегонки."""
    global _renew_lock
    await _mail_later_load()
    target = renew_target()
    # Файла ещё нет, но заявка отправлена: тот же запрос по токену заявки
    pend = pending() if target is None else None
    if pend is not None:
        target = (pend["url"], pend["token"])
    if target is None or not applies():
        return RENEW_NONE
    if _renew_lock is None:
        _renew_lock = asyncio.Lock()
    async with _renew_lock:
        url, token = target
        had = _mem.accepted_seq
        meta: dict = {}
        outcome, text = await asyncio.to_thread(rn.fetch, url, token, had, RENEW_TIMEOUT, _agent(),
                                                identity(), meta)
        if "mailbox" in meta:
            _mailbox.update(email=meta["mailbox"]["email"], confirmed=meta["mailbox"]["confirmed"])
        if "terms" in meta:
            _terms["server"] = meta["terms"]      # старшая принятая версия с любого ПК клиники (29.10)
        if (srv := st.server_time(meta.get("date"))) is not None:
            await _server_clock(srv)          # до _put: refresh() сольёт уже опущенные копии
        result = {rn.SAME: RENEW_SAME, rn.REFUSED: RENEW_REFUSED}.get(outcome, RENEW_OFFLINE)
        if outcome == rn.NEWER:
            code, claim = rsa_verify.open_envelope(text, keys())
            if code:
                result = RENEW_BAD
            elif claim.seq <= had:
                result = RENEW_SAME          # сервер прислал не новее: диск не трогаем
            else:
                s = await _put(text)
                if s is None or s.claim is None:
                    result = RENEW_BAD
                else:
                    result = RENEWED
                    _pay["until"] = None     # оплата дошла: частый опрос своё отработал
                    until = s.claim.valid_until.strftime('%d.%m.%Y')
                    if pend is not None:
                        # первая активация по заявке: договор принял тот, кто её отправил
                        _pending_drop()
                        await db.log_clinic_event(
                            "license", f"Licența a fost activată: valabilă până la {until} "
                                       f"(fișier {s.claim.seq}); acceptați Termenii și condițiile "
                                       f"din {pend.get('terms') or TERMS_VERSION}",
                            actor=str(pend.get("actor") or "director")[:60])
                    else:
                        await db.log_clinic_event(
                            "license", f"Licența a fost reînnoită automat: valabilă până la "
                                       f"{until} (fișier {s.claim.seq})")
        elif outcome == rn.REFUSED and pend is not None:
            # заявку скрыли в админке — токен отозван: ждать больше нечего
            _pending_drop()
            _request["declined"] = True
            await db.log_clinic_event("license", "Cererea de perioadă de probă nu mai este activă "
                                                 "(respinsă sau anulată de DentPilot)")
        if result in (RENEW_SAME, RENEWED):
            # сервер отвечает по этому токену — квитанции, записанные без сервера, досылаются
            await _receipts_flush(url, token)
        _renew.update(at=_now(), outcome=result, seq=_mem.accepted_seq)
        # ⚠️ ASCII, как в _log: строку ищет тест в логе сервера на Windows.
        # «Новее нет» — суточная рутина, info; замена файла и всякий отказ —
        # warning, как состояния кроме active: сервер пишет лог с warning.
        (log.info if result == RENEW_SAME else log.warning)(
            "license: renew=%s seq=%d had=%d", result, _mem.accepted_seq, had)
        return result


async def _server_clock(server_now: datetime) -> None:
    """Время облака из удачного ответа: пол часов не выше него (02.11).

    Часы, однажды убежавшие вперёд, подняли `last_seen`, и без этого клиника
    после исправления часов жила бы в readonly до файла дальше той даты.
    Опускаются ОБЕ копии памяти — файл и зеркало в базе: `merge` берёт
    позднейшую, и неопущенная вернула бы пол на следующем старте."""
    global _mem
    wall = _now()
    if abs(wall - server_now) > st.SKEW_LOG:
        # ⚠️ ASCII, как в _log
        log.warning("license: clock skew local=%s server=%s", st.fmt(wall), st.fmt(server_now))
    if _dir is None:
        return
    mem = st.cut_seen(_mem, server_now)
    if mem == _mem:
        return
    log.warning("license: last_seen %s -> %s (server time)",
                st.fmt(_mem.last_seen) if _mem.last_seen else "-", st.fmt(server_now))
    _mem = mem
    st.save(_dir / STATE_NAME, mem)
    await _meta_save(mem)


def _pending_every() -> float:
    try:
        s = float(os.environ.get(PENDING_EVERY_ENV, "") or 0)
    except ValueError:
        s = 0
    return s if s > 0 else PENDING_EVERY.total_seconds()


async def _renew_loop() -> None:
    """Раз в сутки — или каждые PENDING_EVERY, пока заявка ждёт файла или идёт
    оплата (`paying`). `wake()` прерывает сон: заявка, отправленная посреди
    суток, и нажатая «Plătește acum» не ждут следующих."""
    global _wake
    _wake = asyncio.Event()
    while True:
        try:
            await renew_once()
        except Exception as e:  # noqa: BLE001 — фон не имеет права умереть
            log.warning("license: renew failed: %r", e)
        _wake.clear()
        # часто — пока заявка ждёт файла или после «Plătește acum» (PAY_WATCH)
        often = (renew_target() is None and pending() is not None) or paying() is not None
        wait = _pending_every() if often else RENEW_EVERY.total_seconds()
        try:
            await asyncio.wait_for(_wake.wait(), timeout=wait)
        except asyncio.TimeoutError:
            pass


def renew_async() -> None:
    """Из хука старта main.py, после startup(): суточный запрос в фоне — тот же
    приём, что update.check_async: старт не ждёт, таймаут есть, отказ молчит
    (строкой в лог)."""
    global _renew_task
    if _renew_task is not None:
        return
    _renew_task = asyncio.get_running_loop().create_task(_renew_loop())


def feature_until(name: str) -> datetime | None:
    """До какого момента действует право `name` из принятого файла (`features` claim, сейчас
    `gcal`); None — права нет. Нет его и тогда, когда лицензия не применяется (демо, сервер),
    файл не принят, режим чтения, стена: вариант абонемента программа не знает, право несёт
    только подписанная дата. Часы — те же, что у состояния лицензии (с полом)."""
    s = current()
    if s is None or not applies() or s.wall or s.state not in (st.ACTIVE, st.GRACE) or s.claim is None:
        return None
    until = s.claim.features.get(name)
    return until if until is not None and until > s.now else None


def as_json() -> dict:
    """Состояние для /api/license: клиенту и тестам."""
    s = current()
    if s is None or not applies():
        return {"applies": False}
    c = s.claim
    renew = None
    if renew_target() is not None:
        renew = {"at": st.fmt(_renew["at"]) if _renew["at"] else None,
                 "outcome": _renew["outcome"], "seq": _renew["seq"]}
    watch = paying()
    rights = {n: feature_until(n) for n in (c.features if c else {})}
    return {"applies": True, "state": s.state, "code": s.code, "wall": s.wall,
            "valid_until": st.fmt(s.valid_until) if s.valid_until else None,
            "grace_until": st.fmt(s.grace_until) if s.grace_until else None,
            "clinic": c.clinic if c else "", "plan": c.plan if c else "",
            "seq": _mem.accepted_seq, "renew": renew,
            "pay": pay_available(), "paying_until": st.fmt(watch) if watch else None,
            "mailbox": mailbox(), "terms": terms_state(),
            "features": {n: st.fmt(t) for n, t in rights.items() if t is not None}}


def current() -> st.Status | None:
    """Состояние в момент вопроса — для ворот (L4) и баннера (L5).

    Считается от кэша старта и НАСТОЯЩИХ часов, без диска: полночь, на
    которой кончился срок, видна первому же запросу. Память на диск уходит
    раз в сутки, чтобы пол часов рос и без перезапуска."""
    global _mem, _status, _written
    if _status is None or _dir is None:
        return None
    status, mem = st.evaluate(_result, _now(), _mem, _patients)
    _mem, _status = mem, status
    if _written is None or status.now - _written >= STATE_WRITE_EVERY:
        st.save(_dir / STATE_NAME, mem)
        _written = status.now
    return status
