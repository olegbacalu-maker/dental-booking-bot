"""Web Push кабинета: шифрование сообщения, подпись VAPID, адрес службы, отправка, очередь.

Библиотек push нет — шифрование и подпись на `cryptography`, которая уже есть у облака.

- Шифрование — RFC 8291 (aes128gcm поверх RFC 8188): одна запись, разделитель 0x02,
  в заголовке открытый ключ сервера на этот запрос. `encrypt` с подставленными солью и
  ключом даёт пример RFC 8291 Appendix A байт в байт — так держит `test_push`.
- Подпись — RFC 8292 (VAPID): `aud` — origin службы, `exp` — 12 ч, `sub` — адрес сайта.
  Apple отвергает (403 BadJwtToken) `exp` дальше суток и `sub` не URL, и просит не
  подписывать заново чаще раза в час: JWT живёт в памяти процесса на `aud` и выдаётся
  заново, только когда до конца осталось меньше часа.
- Адрес подписки присылает браузер. Без списка служб сервер слал бы POST куда угодно,
  поэтому `post` ходит только на `allowed` адреса и не идёт за редиректом (обычный
  urllib пошёл бы — это обход списка).
- `TTL` всегда больше нуля: без него служба отвечает 400, ноль Apple отвергает.

Тело — открытый JSON до PAYLOAD_MAX: у Mozilla на мостовых соединениях предел 2 744 байта,
у RFC 8291 — 3 993; данных пациентов, сумм и времени визитов в нём нет (виден на
заблокированном экране телефона).

Очередь (`push_out`) пишется в транзакции события (`queue`): строка на подписку, повтор
того же события (`kind`, `key`) ничего не добавляет. Шлёт её `flush` — вне транзакций:
после ответа на запрос (посредник `main._push_after`) и в конце задач `jobs`. Адресаты —
подписки записей с входом в клинику события; связь записи с клиникой `flush` сверяет ещё
раз перед отправкой: отвязанная запись уведомлений этой клиники не получает, а подписки
записи без клиник стираются. Галочки «Notificări» — у каждой подписки свои (`CHOICES`).
"""
from __future__ import annotations

import base64
import contextvars
import dataclasses
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config, db

log = logging.getLogger("cloud")

# Службы, которые принимают подписки телефонов: Chrome, Edge Android, Samsung, Opera,
# Brave — FCM; Safari и все браузеры iPhone — поддомены push.apple.com (так велит Apple);
# Firefox — Mozilla. Корпоративный сервер Firefox и Edge на Windows вне списка: подписка
# бывает только у телефона. Имя — владелец службы: он видит адрес подписки, время и размер,
# поэтому политика § 5 называет каждого (test_contract).
HOSTS = {"fcm.googleapis.com": "Google", "*.push.apple.com": "Apple", "updates.push.services.mozilla.com": "Mozilla"}
ENDPOINT_MAX = 1024
PAYLOAD_MAX = 2000
NOTE_MAX = 60               # знаков ответа службы в журнале: текст чужой
PLAIN_MAX = 3993            # RFC 8291 § 4: тело с заголовком не длиннее 4 096 байт
RECORD_SIZE = 4096
TIMEOUT = 10
VAPID_EXP = 12 * 3600
VAPID_FRESH = 3600          # до exp осталось меньше — JWT подписывается заново
TTL_LONG = 3 * 86400        # деньги и срок: непринятое за выходные ещё имеет смысл
TTL_SHORT = 86400
URGENCY = ("very-low", "low", "normal", "high")
_TOPIC = re.compile(r"[A-Za-z0-9_-]{1,32}")
_B64U = re.compile(r"[A-Za-z0-9_-]*")


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    """base64url без дополнения; чужой знак — ValueError (обычный декодер его молча выбросил бы)."""
    if not isinstance(text, str) or not _B64U.fullmatch(text) or len(text) % 4 == 1:
        raise ValueError("не base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


# ---------- ключ VAPID ----------

_loaded: dict = {"raw": None, "key": None}


def load_key(raw: str) -> ec.EllipticCurvePrivateKey:
    """Закрытый ключ P-256 из строки окружения (32 байта base64url); кривой — ValueError."""
    secret = _unb64(raw)
    if len(secret) != 32:
        raise ValueError(f"ключ — {len(secret)} байт, нужно 32")
    return ec.derive_private_key(int.from_bytes(secret, "big"), ec.SECP256R1())


def _key() -> ec.EllipticCurvePrivateKey | None:
    raw = config.VAPID_PRIVATE
    if not raw:
        return None
    if _loaded["raw"] != raw:
        try:
            _loaded["key"] = load_key(raw)
        except ValueError:
            _loaded["key"] = None
        _loaded["raw"] = raw
    return _loaded["key"]


def enabled() -> bool:
    """Ключ задан и читается; иначе кабинет уведомлений не предлагает."""
    return _key() is not None


def public_of(key: ec.EllipticCurvePrivateKey) -> str:
    return _b64(_point(key.public_key()))


def public_key() -> str:
    """Открытый ключ (65 байт, base64url) — `applicationServerKey` подписки; без ключа — ""."""
    key = _key()
    return public_of(key) if key else ""


def generate() -> tuple[str, str]:
    """Новая пара: (закрытый 32 байта, открытый 65 байт), обе строки base64url."""
    key = ec.generate_private_key(ec.SECP256R1())
    return _b64(key.private_numbers().private_value.to_bytes(32, "big")), _b64(_point(key.public_key()))


# ---------- адрес службы ----------


def _stand(parts: urllib.parse.SplitResult) -> bool:
    """Адрес стенда тестов: та же схема, хост и порт, что у DP_PUSH_STAND."""
    if not config.PUSH_STAND:
        return False
    stand = urllib.parse.urlsplit(config.PUSH_STAND)
    return bool(stand.scheme and stand.netloc) and (parts.scheme, parts.netloc) == (stand.scheme, stand.netloc)


def _host_ok(host: str) -> bool:
    for pattern in HOSTS:
        if pattern.startswith("*."):
            if host.endswith(pattern[1:]) and len(host) > len(pattern) - 1:
                return True
        elif host == pattern:
            return True
    return False


def allowed(endpoint: str) -> bool:
    """Адрес подписки ведёт на службу из списка: https, порт 443, без логина в адресе.
    Только печатный ASCII: службы так и выдают адреса, а на остальном urllib падал бы при каждой попытке."""
    if not isinstance(endpoint, str) or not endpoint or len(endpoint) > ENDPOINT_MAX:
        return False
    if any(not 0x20 < ord(ch) < 0x7F for ch in endpoint):
        return False
    try:
        parts = urllib.parse.urlsplit(endpoint)
        port = parts.port
    except ValueError:
        return False
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        return False
    if _stand(parts):
        return True
    return parts.scheme == "https" and port in (None, 443) and _host_ok(parts.hostname or "")


def _origin(endpoint: str) -> str:
    parts = urllib.parse.urlsplit(endpoint)
    default = {"https": 443, "http": 80}.get(parts.scheme)
    port = f":{parts.port}" if parts.port and parts.port != default else ""
    return f"{parts.scheme}://{parts.hostname}{port}"


# ---------- шифрование (RFC 8291) ----------


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def encrypt(plain: bytes, p256dh: str, auth: str, salt: bytes | None = None,
            server_key: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """Тело запроса aes128gcm для подписки (`p256dh`, `auth` — base64url, как их дал браузер).
    `salt` и `server_key` подставляет только тест по примеру RFC; в работе — новые на каждый запрос."""
    if len(plain) > PLAIN_MAX:
        raise ValueError(f"сообщение {len(plain)} байт, предел RFC 8291 — {PLAIN_MAX}")
    ua_public, secret = _unb64(p256dh), _unb64(auth)
    if len(secret) != 16:
        raise ValueError("auth подписки — не 16 байт")
    peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    key = server_key or ec.generate_private_key(ec.SECP256R1())
    salt = salt if salt is not None else os.urandom(16)
    as_public = _point(key.public_key())
    shared = key.exchange(ec.ECDH(), peer)
    ikm = _hkdf(secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    record = AESGCM(cek).encrypt(nonce, plain + b"\x02", None)
    return salt + struct.pack("!IB", RECORD_SIZE, len(as_public)) + as_public + record


# ---------- подпись (RFC 8292) ----------

_jwt: dict[tuple[str, str], tuple[str, int]] = {}


def vapid(endpoint: str, now: float | None = None) -> str:
    """Заголовок Authorization для службы этого адреса: `vapid t=<JWT ES256>, k=<открытый ключ>`."""
    key = _key()
    if key is None:
        raise ValueError("DP_VAPID_PRIVATE пуст или не читается")
    now = int(time.time() if now is None else now)
    aud, k = _origin(endpoint), _b64(_point(key.public_key()))
    cached = _jwt.get((aud, k))
    if cached and cached[1] - now >= VAPID_FRESH:
        return f"vapid t={cached[0]}, k={k}"
    exp = now + VAPID_EXP
    head = _b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = _b64(json.dumps({"aud": aud, "exp": exp, "sub": config.SITE_URL}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(f"{head}.{claims}".encode("ascii"), ec.ECDSA(hashes.SHA256())))
    token = f"{head}.{claims}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    _jwt[(aud, k)] = (token, exp)
    return f"vapid t={token}, k={k}"


# ---------- отправка ----------


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Ответ 30x остаётся ответом: адрес после редиректа список служб не проходил."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


@dataclasses.dataclass(frozen=True)
class Reply:
    """Ответ службы. `kind`: ok — принято; gone — подписки больше нет (удалить);
    retry — не ответила или занята (повторить позже); refused — запрос не годится
    (повтор не поможет). `note` — без адреса подписки: он сам по себе ключ к телефону."""
    status: int
    kind: str
    note: str


def _kind(status: int) -> str:
    if 200 <= status < 300:
        return "ok"
    if status in (404, 410):
        return "gone"
    if status == 0 or status == 429 or 500 <= status < 600:
        return "retry"
    return "refused"


def _note(status: int, text: bytes) -> str:
    words = "".join(c for c in " ".join(text.decode("utf-8", "replace").split()) if c.isprintable())[:NOTE_MAX]
    return f"HTTP {status}" + (f" {words}" if words else "")


def post(sub, body: bytes | str, ttl: int, urgency: str = "normal", topic: str | None = None,
         now: float | None = None) -> Reply:
    """Одно сообщение на одну подписку (`endpoint`, `p256dh`, `auth` — строка базы или dict).
    Сеть — до TIMEOUT секунд: звать только вне транзакции."""
    plain = body.encode("utf-8") if isinstance(body, str) else bytes(body)
    if len(plain) > PAYLOAD_MAX:
        raise ValueError(f"сообщение {len(plain)} байт, предел {PAYLOAD_MAX}")
    if not isinstance(ttl, int) or isinstance(ttl, bool) or ttl < 1:
        raise ValueError(f"TTL {ttl!r}: нужно целое больше нуля")
    if urgency not in URGENCY:
        raise ValueError(f"Urgency {urgency!r}")
    if topic is not None and not _TOPIC.fullmatch(topic):
        raise ValueError(f"Topic {topic!r}: до 32 знаков base64url")
    endpoint = sub["endpoint"]
    if not allowed(endpoint):
        return Reply(0, "refused", "адрес службы не из списка")
    headers = {"Content-Type": "application/octet-stream", "Content-Encoding": "aes128gcm",
               "TTL": str(ttl), "Urgency": urgency, "Authorization": vapid(endpoint, now)}
    if topic:
        headers["Topic"] = topic
    data = encrypt(plain, sub["p256dh"], sub["auth"])
    req = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    return _send(req)


def _send(req: urllib.request.Request) -> Reply:
    try:
        with _OPENER.open(req, timeout=TIMEOUT) as r:
            status, text = r.status, r.read(2048)
    except urllib.error.HTTPError as e:
        try:
            text = e.read(512)
        except Exception:  # noqa: BLE001 — тело отказа только для журнала
            text = b""
        return Reply(e.code, _kind(e.code), _note(e.code, text))
    except Exception as e:  # noqa: BLE001 — любой сбой провода: служба не ответила, повтор позже
        return Reply(0, "retry", f"нет ответа: {e.__class__.__name__}")
    return Reply(status, _kind(status), _note(status, text))


# ---------- галочки «Notificări» ----------


@dataclasses.dataclass(frozen=True)
class Choice:
    """Галочка телефона: какие события она пропускает. `long` — деньги и срок: служба держит
    непринятое дольше (TTL_LONG). `on` — включена у новой подписки."""
    key: str
    label: str
    hint: str
    events: tuple[str, ...]
    on: bool = True
    long: bool = False
    sms: bool = False           # видна, только если пакет SMS предложен хоть одной клинике записи


@dataclasses.dataclass(frozen=True)
class Group:
    title: str
    choices: tuple[Choice, ...]
    sms: bool = False           # видна, только если пакет SMS предложен хоть одной клинике записи
    hint: str = ""              # для кого группа — строкой под заголовком
    app: bool = False           # видна, только когда открыт раздел пациентов (catalog.ON)


# Подписка хранит ключи галочек, а не событий: новое событие под прежней галочкой у старых
# подписок включено так же, как его соседи; новая галочка с `on=False` у них выключена.
CHOICES = (
    Group("Abonament și plăți", (
        Choice("invoice", "Nota de plată", "cu 14 zile înainte de expirare", ("invoice",), long=True),
        Choice("term", "Termenul abonamentului", "cu 3 zile înainte, la expirare și înainte de regimul de citire",
               ("expiring", "expired"), long=True),
        Choice("paid", "Plata confirmată", "abonamentul, nota comună", ("paid",), long=True),
    )),
    Group("SMS", (
        Choice("sms_pack", "Pachetele de SMS", "pachet activat, au rămas puține SMS", ("sms_pack", "sms_low")),
        Choice("sms_name", "Numele de expeditor", "aprobat sau respins, anul numelui", ("sms_name", "sms_year")),
    ), sms=True),
    Group("Programări", (
        Choice("cereri", "Cereri noi", "un pacient a cerut o programare; fără nume", ("cerere",)),
    ), app=True),
    Group("Contul clinicii", (
        Choice("device", "Calculator nou", "un calculator nou folosește licența", ("device",)),
        Choice("access", "Acces la cont", "o adresă nouă sau scoasă", ("access", "unlink")),
        Choice("license", "Licența și termenii", "termeni noi de acceptat, licența retrasă sau restabilită",
               ("terms", "revoke")),
    )),
    # тревоги того, кто занимается компьютером, а не директора: у новой и у старой подписки выключены
    Group("Tehnice", (
        Choice("silent", "Programul nu se conectează", "niciun calculator nu a contactat serverul de 3 zile",
               ("silent",), on=False),
        Choice("sms_lost", "SMS nelivrate", "cel puțin 3 SMS nelivrate într-o zi (Plus, Premium)", ("sms_lost",),
               on=False, sms=True),
        Choice("outdated", "Versiune veche", "actualizarea nu a fost instalată 14 zile", ("outdated",), on=False),
    ), hint="pentru cine se ocupă de calculator; oprite la început"),
)
CHOICE = {c.key: c for g in CHOICES for c in g.choices}
EVENTS = {e: c.key for c in CHOICE.values() for e in c.events}
DEFAULT = " " + " ".join(c.key for g in CHOICES for c in g.choices if c.on and not g.app) + " "
TEST = "test"                   # проба по кнопке телефона: галочки не смотрит, уходит одному телефону
TEST_TTL = 3600
TEST_PER_HOUR = 5
# вкладки кабинета, куда ведёт нажатие (views.CONT_TABS)
TABS = ("licenta", "plati", "clinica", "sms", "documente", "telefon")
PHONES_MAX = 10                 # подписок на запись: от ошибки и спама, не тариф
FRESH = 86400                   # строка старше суток не уходит: письмо о том же у клиники уже есть
TRIES = 3
CLAIM = 300                     # помеченная строка свободна снова через 5 мин: проход, который её взял, умер
BATCH = 200
KEEP_DAYS = 30
NAME_MAX = 40


def choices_of(events: str) -> set[str]:
    return {k for k in (events or "").split() if k in CHOICE}


def fresh() -> str:
    """Галочки нового телефона; раздел пациентов добавляет свою, только когда открыт."""
    from . import catalog           # на уровне модуля замкнул бы круг
    return events_text(choices_of(DEFAULT) | {c.key for g in CHOICES for c in g.choices if c.on and g.app and catalog.ON})


def events_text(keys) -> str:
    return " " + " ".join(k for k in CHOICE if k in set(keys)) + " "


def keys_ok(p256dh: str, auth: str) -> bool:
    """Ключи подписки от браузера: точка P-256 (65 байт) и секрет 16 байт; иначе шифровать нечем."""
    try:
        point, secret = _unb64(p256dh), _unb64(auth)
        if len(point) != 65 or len(secret) != 16:
            return False
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except ValueError:
        return False
    return True


# ---------- тело уведомления ----------


def payload(title: str, body: str, navigate: str, tag: str) -> str:
    """JSON по форме Declarative Web Push: iOS 18.4+ и Firefox показывают его сами, Chrome отдаёт в `sw.js`,
    который показывает то же. Без `mutable`: иначе iOS ждала бы показа от `sw.js`."""
    text = json.dumps({"web_push": 8030, "notification": {
        "title": title, "body": body, "navigate": navigate, "lang": "ro", "tag": tag}},
        ensure_ascii=False, separators=(",", ":"))
    if not title or len(text.encode("utf-8")) > PAYLOAD_MAX:
        raise ValueError(f"уведомление пустое или длиннее {PAYLOAD_MAX} байт")
    return text


def _short(name: str) -> str:
    name = " ".join((name or "").split())
    if len(name) <= NAME_MAX:
        return name
    cut = name[:NAME_MAX].rsplit(" ", 1)[0] or name[:NAME_MAX]
    return cut.rstrip(" ,.;:-") + "…"


def _lead(name: str, body: str) -> str:
    """У записи с несколькими клиниками текст начинается именем клиники: «Zâmbet Centru: abonamentul …»."""
    return f"{_short(name)}: {body[:1].lower()}{body[1:]}"


def navigate(clinic_id: str, tab: str, many: bool) -> str:
    """Куда ведёт нажатие: только кабинет, `?c=` — когда клиник у записи несколько."""
    return f"{config.BASE_URL.rstrip('/')}/cont" + (f"?c={clinic_id}" if many else "") + f"#{tab}"


# ---------- тексты событий ----------

# Текст виден на заблокированном экране: только событие, дата, число, имя отправителя SMS и версия
# условий — ни пациентов, ни сумм, ни номера ноты, ни e-mail. Подстановка — только из этого списка,
# и значение обязано иметь свою форму: сумма или имя человека туда не пройдут.
_DATE = re.compile(r"\d{2}\.\d{2}\.\d{4}")
_NUMBER = re.compile(r"\d{1,6}")
_SENDER = re.compile(r"[A-Za-z0-9 .\-]{1,11}")
_DAYS = re.compile(r"\d{1,4} (?:de )?zile")
_VERSION = re.compile(r"\d{1,3}\.\d{1,3}\.\d{1,3}")
FIELDS = {"d": _DATE, "g": _DATE, "v": _DATE, "n": _NUMBER, "u": _NUMBER, "b": _NUMBER, "s": _SENDER,
          "z": _DAYS, "o": _VERSION, "r": _VERSION}
TEXTS = {
    "invoice": ("Nota de plată pentru abonament", "Abonamentul expiră la {d}. Nota de plată este în cont și pe e-mail."),
    "invoice_n": ("Nota de plată pentru abonament", "{n} clinici au nota de plată în cont și pe e-mail."),
    "expiring": ("Abonamentul expiră în 3 zile", "Expiră la {d}. Apoi programul funcționează complet până la {g}."),
    "expiring_trial": ("Perioada de probă: încă 3 zile", "Expiră la {d}. Abonamentul îl alegeți în cont."),
    "expiring_nograce": ("Abonamentul expiră în 3 zile", "Expiră la {d}, apoi programul trece în regim de citire."),
    "expired": ("Abonamentul a expirat",
                "Programul funcționează complet până la {g}, apoi trece în regim de citire."),
    "expired_trial": ("Perioada de probă a expirat",
                      "Programul funcționează complet până la {g}, apoi trece în regim de citire."),
    "last_warning": ("De mâine: regim de citire",
                     "Mâine, {g}, programul trece în regim de citire: fără programări noi până la plată."),
    "readonly": ("Programul: regim de citire",
                 "Din {g} programul este în regim de citire. După plată revine singur la lucru complet."),
    "paid": ("Plata a fost confirmată", "Abonamentul este valabil până la {d}. Programul preia singur noul termen."),
    "paid_n": ("Plata a fost confirmată", "Nota comună: termenul a fost prelungit pentru {n} clinici."),
    "name_paid": ("Plata a fost confirmată", "Anul numelui «{s}» este plătit, până la {d}."),
    "name_paid_wait": ("Plata a fost confirmată", "Anul numelui «{s}» este plătit; începe când operatorii aprobă numele."),
    "sms_pack": ("Pachetul de SMS a fost activat", "{u} SMS au intrat în contul clinicii. Sold: {b} SMS."),
    "sms_low": ("Au rămas {n} SMS",
                "Când soldul ajunge la zero, memento-urile SMS nu mai pleacă. Pachet nou — în fila „SMS”."),
    "name_ok": ("Numele de expeditor aprobat", "De acum SMS-urile clinicii pleacă de la «{s}»."),
    "name_ok_unpaid": ("Numele de expeditor aprobat",
                       "Anul numelui «{s}» nu este plătit: SMS-urile pleacă încă de la «DentPilot»."),
    "name_no": ("Numele de expeditor respins",
                "Cererea pentru «{s}» a fost respinsă. Motivul și alt nume — în fila „SMS”."),
    "year_soon": ("Anul numelui se încheie",
                  "Anul numelui «{s}» se încheie la {d}. Apoi SMS-urile pleacă de la «DentPilot»."),
    "year_over": ("Anul numelui s-a încheiat",
                  "SMS-urile clinicii pleacă acum de la «DentPilot». Numele «{s}» rămâne aprobat."),
    "year_free_soon": ("Numele inclus în Premium",
                       "«{s}» este inclus până la {d}. Plătiți din nou Premium anual și rămâne inclus."),
    "year_free_over": ("Numele nu mai este inclus",
                       "Premium anual s-a încheiat: SMS-urile pleacă de la «DentPilot». «{s}» rămâne aprobat."),
    "device": ("Calculator nou cu DentPilot",
               "Un calculator nou folosește licența clinicii. Dacă nu este al clinicii, scrieți-ne."),
    "access": ("Acces nou la contul clinicii",
               "O adresă de e-mail nouă are acces la contul clinicii. Dacă nu știți a cui, scrieți-ne."),
    # «Scoate» в «Cine are acces»: почты нет — текст виден на экране блокировки
    "unlink": ("Acces retras la cont",
               "O adresă de e-mail nu mai poate intra în contul clinicii. Detalii — la „Cine are acces”."),
    "unlink_n": ("Acces retras la cont",
                 "O adresă de e-mail nu mai poate intra în {n} clinici din cont. Detalii — la „Cine are acces”."),
    "terms": ("Termenii s-au actualizat", "Versiunea din {v}. Acceptați-o în programul DentPilot, în bannerul de sus."),
    "terms_n": ("Termenii s-au actualizat", "Versiunea din {v}: acceptați-o în programul fiecărei clinici ({n})."),
    "revoked": ("Licența a fost retrasă",
                "La următoarea verificare programul trece în regim de citire. SMS-urile nu se mai trimit."),
    "restored": ("Licența a fost restabilită", "La următoarea verificare programul revine la lucru complet."),
    "restored_late": ("Licența a fost restabilită",
                      "Termenul licenței a trecut: programul rămâne în regim de citire până la plată."),
    # серверу «выключен» и «нет интернета» неотличимы — текст называет оба
    "silent": ("Programul nu s-a conectat",
               "De {z} serverul nu vede niciun calculator al clinicii: oprit sau fără internet."),
    "silent_sms": ("Programul nu s-a conectat",
                   "De {z} serverul nu vede niciun calculator al clinicii. Memento-urile SMS nu pleacă."),
    "sms_lost": ("SMS-uri nelivrate ieri",
                 "Ieri {n} din {u} SMS nu au ajuns la pacienți. Care anume — în fișele lor, în program."),
    "outdated": ("Versiune veche a programului",
                 "Un calculator are DentPilot {o}; {r} a ieșit de {z}. Actualizați din program."),
    "outdated_n": ("Versiune veche a programului",
                   "{n} calculatoare au o versiune veche; {r} a ieșit de {z}. Actualizați din program."),
    "cerere": ("Cerere nouă de programare", "Numele și telefonul sunt în programul clinicii, la „Cereri”."),
    "por_nu": ("Nu a intrat în jurnal", "O modificare făcută de pe telefon nu s-a înscris. Deschideți DentPilot ca să o rezolvați."),
    "por_tarziu": ("Nu a ajuns la clinică", "O modificare făcută de pe telefon nu a fost primită. Deschideți DentPilot."),
    "cerere_n": ("Cereri noi de programare", "Cereri noi: {n}. Numele și telefoanele sunt în programul clinicii."),
}
_SLOT = re.compile(r"\{(\w*)\}")


def slots(case: str) -> set[str]:
    """Подстановки заголовка и текста случая."""
    title, body = TEXTS[case]
    return set(_SLOT.findall(title + body))


def text(case: str, **values) -> tuple[str, str]:
    """(заголовок, текст) случая. Подстановка не из FIELDS, лишняя, недостающая или не своей формы —
    ValueError: на экран блокировки не попадёт то, чего там быть не должно (`event` тогда уведомления не ставит)."""
    title, body = TEXTS[case]
    if set(values) != slots(case):
        raise ValueError(f"{case}: подстановки {sorted(values)}, нужно {sorted(slots(case))}")
    out = {k: str(v) for k, v in values.items()}
    for k, v in out.items():
        if k not in FIELDS or not FIELDS[k].fullmatch(v):
            raise ValueError(f"{case}: {k}={v!r} не своей формы")
    return title.format(**out), body.format(**out)


def day(value) -> str:
    """Дата текста — dd.mm.yyyy из даты, datetime или строки базы."""
    if isinstance(value, str):
        value = db.parse_ts(value)
    return value.strftime("%d.%m.%Y")


def days(n: int) -> str:
    """Число дней текста (n ≥ 2): «3 zile», «14 zile», «44 de zile» — румынский ставит «de», когда две последние
    цифры 00 или 20–99."""
    return f"{n} de zile" if n % 100 == 0 or n % 100 >= 20 else f"{n} zile"


@dataclasses.dataclass(frozen=True)
class Many:
    """Одно событие у нескольких клиник записи за один проход (нота, новые условия, общая нота) — одно
    уведомление с числом клиник `n`. Склеиваются неотправленные строки того же вида у той же подписки,
    моложе MERGE_WINDOW, чей ключ начинается с `prefix` (пусто — любой ключ вида)."""
    case: str
    values: tuple[tuple[str, str], ...] = ()
    prefix: str = ""


MERGE_WINDOW = 3600             # один проход задачи или одна транзакция оплаты
# отметки уведомлений, которым мало UNIQUE очереди (она живёт KEEP_DAYS): reminders с этим началом
# subscription_id и id клиники — мимо списка писем клиники в админке
MARK = "push:"


# ---------- очередь ----------

# Отметка «запрос что-то поставил в очередь» — на запрос, не на модуль: при двух запросах разом
# флаг модуля сбросил бы чужой проход до commit соседа, и его строка ждала бы задачи по часам.
_MARK: contextvars.ContextVar[list | None] = contextvars.ContextVar("dp_push_mark", default=None)


def watch() -> list:
    """Посредник: пустая отметка на этот запрос; потоки маршрута получают её же."""
    mark: list = []
    _MARK.set(mark)
    return mark


def _marked() -> None:
    mark = _MARK.get()
    if mark is not None:
        mark.append(1)


def queue(con: sqlite3.Connection, clinic_id: str, kind: str, key: str, title: str, body: str, tab: str,
          skip: str = "", many: Many | None = None) -> int:
    """Событие клиники → строка очереди на каждую подписку записей с входом в клинику и с галочкой
    события (в транзакции события) → сколько добавлено. `skip` — запись, которая сама вызвала событие.
    `many` — то же событие другой клиники записи уже ждёт отправки: строка этой клиники ложится
    отправленной (ключ запомнен), а ждущая становится одним уведомлением с числом клиник."""
    choice = EVENTS.get(kind)
    if choice is None or tab not in TABS:
        raise ValueError(f"событие {kind!r} или вкладка {tab!r} неизвестны")
    clinic = con.execute("SELECT name FROM clinics WHERE id=?", (clinic_id,)).fetchone()
    if clinic is None:
        return 0
    rows = con.execute("SELECT s.id, s.account_id, (SELECT count(*) FROM account_clinics y "
                       "WHERE y.account_id = s.account_id) AS n FROM push_subs s "
                       "JOIN account_clinics x ON x.account_id = s.account_id "
                       "WHERE x.clinic_id=? AND instr(s.events, ?) > 0",
                       (clinic_id, f" {choice} ")).fetchall()
    added = 0
    now = db.now_iso()
    for r in rows:
        if skip and r["account_id"] == skip:
            continue
        multi = r["n"] > 1
        data = payload(title, _lead(clinic["name"], body) if multi else body,
                       navigate(clinic_id, tab, multi), f"{choice}.{clinic_id}")
        head = _head(con, r["id"], kind, clinic_id, many) if many is not None and multi else None
        if head is None:
            added += con.execute("INSERT OR IGNORE INTO push_out(sub_id, clinic_id, kind, key, payload, created_at) "
                                 "VALUES(?,?,?,?,?,?)", (r["id"], clinic_id, kind, key, data, now)).rowcount
            continue
        mark = f"merged {head}"
        if not con.execute("INSERT OR IGNORE INTO push_out(sub_id, clinic_id, kind, key, payload, created_at, "
                           "sent_at, result) VALUES(?,?,?,?,?,?,?,?)",
                           (r["id"], clinic_id, kind, key, data, now, now, mark)).rowcount:
            continue
        n = 1 + con.execute("SELECT count(*) FROM push_out WHERE sub_id=? AND result=?", (r["id"], mark)).fetchone()[0]
        t, b = text(many.case, n=n, **dict(many.values))
        con.execute("UPDATE push_out SET payload=? WHERE id=?", (payload(t, b, navigate("", tab, False), choice), head))
        added += 1
    if added:
        _marked()
    return added


def _head(con: sqlite3.Connection, sub_id: str, kind: str, clinic_id: str, many: Many) -> int | None:
    """Ждущая отправки строка того же события другой клиники у этой подписки — к ней склеивается новая."""
    edge = (datetime.now(timezone.utc) - timedelta(seconds=MERGE_WINDOW)).strftime(db.TS)
    row = con.execute("SELECT id FROM push_out WHERE sub_id=? AND kind=? AND clinic_id<>? AND sent_at IS NULL "
                      "AND claimed_at IS NULL AND tries=0 AND created_at > ? AND substr(key, 1, ?) = ? "
                      "ORDER BY id LIMIT 1", (sub_id, kind, clinic_id, edge, len(many.prefix), many.prefix)).fetchone()
    return row["id"] if row is not None else None


def event(con: sqlite3.Connection, clinic_id: str, kind: str, key: str, case: str, tab: str, skip: str = "",
          many: Many | None = None, **values) -> int:
    """`queue` с текстом случая из TEXTS — так событие не пишет слов мимо белого списка подстановок. Значение
    не своей формы — уведомления нет, а не исключение: событие едет в транзакции оплаты или отказа, и откат
    из-за слов телефону потерял бы саму запись."""
    try:
        title, body = text(case, **values)
    except ValueError as e:
        log.warning("push %s %s: %s", kind, key, e)
        return 0
    return queue(con, clinic_id, kind, key, title, body, tab, skip=skip, many=many)


RINGS = ("por_nu", "por_tarziu")
RING_PATH = "/app/zi"


def ring(con: sqlite3.Connection, phone: sqlite3.Row, case: str, key: str) -> int:
    """Уведомление одному телефону сотрудника (в транзакции события); подписки нет — 0."""
    if case not in RINGS:
        raise ValueError(f"событие {case!r} не для телефона сотрудника")
    if not phone["endpoint"] or phone["off_at"]:
        return 0
    title, body = text(case)
    if con.execute("SELECT count(*) FROM phones WHERE secret_hash=? AND off_at IS NULL", (phone["secret_hash"],)).fetchone()[0] > 1:
        body = _lead(con.execute("SELECT name FROM clinics WHERE id=?", (phone["clinic_id"],)).fetchone()["name"], body)
    n = con.execute("INSERT OR IGNORE INTO phone_out(phone_id, clinic_id, kind, key, payload, created_at) VALUES(?,?,?,?,?,?)",
                    (phone["id"], phone["clinic_id"], case, key,
                     payload(title, body, config.TEL_URL.rstrip("/") + RING_PATH, f"por.{key}"), db.now_iso())).rowcount
    if n:
        _marked()
    return n


def unring(con: sqlite3.Connection, phone_id: str, key: str) -> None:
    """Человек уже видел исход: уведомление, которого ещё не слали, не нужно."""
    con.execute("DELETE FROM phone_out WHERE phone_id=? AND key=? AND sent_at IS NULL AND claimed_at IS NULL", (phone_id, key))


def orphans(con: sqlite3.Connection) -> int:
    """В транзакции отвязки записи от клиники (удаление клиники): подписки записей, у которых не осталось
    клиник, стираются сразу — политика § 5 обещает это при отвязке, а не следующим проходом."""
    return _orphans(con)


TEST_TITLE = "Notificările funcționează"
TEST_BODY = "Așa vor arăta notificările DentPilot pe acest telefon."


def test(con: sqlite3.Connection, sub: sqlite3.Row, clinic_id: str) -> int | None:
    """Проба по кнопке — одному этому телефону → id строки; None — уже TEST_PER_HOUR за час."""
    edge = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime(db.TS)
    n = con.execute("SELECT count(*) FROM push_out WHERE sub_id=? AND kind=? AND created_at > ?",
                    (sub["id"], TEST, edge)).fetchone()[0]
    if n >= TEST_PER_HOUR:
        return None
    data = payload(TEST_TITLE, TEST_BODY, navigate(clinic_id, "telefon", True), TEST)
    cur = con.execute("INSERT INTO push_out(sub_id, clinic_id, kind, key, payload, created_at) VALUES(?,?,?,?,?,?)",
                      (sub["id"], clinic_id, TEST, secrets.token_hex(8), data, db.now_iso()))
    _marked()
    return cur.lastrowid


def last_test(con: sqlite3.Connection, sub_id: str) -> sqlite3.Row | None:
    """Последняя проба телефона за час — карточка говорит, если служба её не приняла."""
    edge = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime(db.TS)
    return con.execute("SELECT sent_at, tries, result FROM push_out WHERE sub_id=? AND kind=? AND created_at > ? "
                       "ORDER BY id DESC LIMIT 1", (sub_id, TEST, edge)).fetchone()


# ---------- подписка телефона ----------


def own(con: sqlite3.Connection, sid: str) -> sqlite3.Row | None:
    """Подписка телефона этой сессии."""
    return con.execute("SELECT * FROM push_subs WHERE session_id=? ORDER BY seen_at DESC LIMIT 1",
                       (sid,)).fetchone()


def subscribe(con: sqlite3.Connection, aid: str, sid: str, endpoint: str, p256dh: str, auth: str,
              label: str, auto: bool) -> bool:
    """Подписка телефона → записана ли. Нажатие (`auto` ложно) заводит или обновляет. Сверка при
    открытии кабинета (`auto`) только обновляет уже известную подписку этой записи — новый адрес
    той же сессии или старый адрес после нового входа; выключенные «Oprește», «Ieșire» и
    «Deconectează» она не включает обратно."""
    now = db.now_iso()
    known = con.execute("SELECT * FROM push_subs WHERE endpoint=?", (endpoint,)).fetchone()
    mine = known is not None and known["account_id"] == aid
    if auto and not mine and own(con, sid) is None:
        return False
    if known is not None:
        con.execute("UPDATE push_subs SET account_id=?, session_id=?, p256dh=?, auth=?, label=?, seen_at=?, "
                    "events=? WHERE id=?", (aid, sid, p256dh, auth, label[:60], now,
                                            known["events"] if mine else fresh(), known["id"]))
    else:
        was = own(con, sid)
        con.execute("INSERT INTO push_subs(id, account_id, session_id, endpoint, p256dh, auth, label, events, "
                    "created_at, seen_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (secrets.token_urlsafe(12), aid, sid, endpoint, p256dh, auth, label[:60],
                     was["events"] if was is not None else fresh(), now, now))
    # у телефона одна подписка; сверх PHONES_MAX уходят самые давно не открытые
    con.execute("DELETE FROM push_subs WHERE session_id=? AND endpoint<>?", (sid, endpoint))
    con.execute("DELETE FROM push_subs WHERE id IN (SELECT id FROM push_subs WHERE account_id=? "
                "ORDER BY seen_at DESC, created_at DESC LIMIT -1 OFFSET ?)", (aid, PHONES_MAX))
    return True


def fields(data: dict) -> tuple[str, str, str] | None:
    """Подписка из тела браузера: (адрес, p256dh, auth); None — не служба из списка или ключи не те."""
    endpoint, keys = data.get("endpoint"), data.get("keys")
    keys = keys if isinstance(keys, dict) else {}
    p256dh, secret = keys.get("p256dh"), keys.get("auth")
    good = (isinstance(endpoint, str) and isinstance(p256dh, str) and isinstance(secret, str)
            and allowed(endpoint) and keys_ok(p256dh, secret))
    return (endpoint, p256dh, secret) if good else None


def resync(con: sqlite3.Connection, aid: str, sid: str, endpoint: str, p256dh: str, auth: str) -> None:
    """Новый адрес, который прислала страница брони, — и подписке кабинета этой сессии, если она есть."""
    sub = own(con, sid)
    if sub is not None and sub["account_id"] == aid:
        subscribe(con, aid, sid, endpoint, p256dh, auth, sub["label"], auto=True)


def shared(con: sqlite3.Connection, endpoint: str, session: tuple[str, str] | None) -> bool:
    """Нужна ли подписка этого браузера кабинету: по её адресу или по сессии кабинета рядом."""
    # бронь, где уведомлений не включали, адреса не знает, а страница снимает подписку браузера, одну на двоих
    sub = own(con, session[1]) if session else None
    return (sub is not None and sub["account_id"] == session[0]
            or bool(endpoint) and con.execute("SELECT 1 FROM push_subs WHERE endpoint=?", (endpoint,)).fetchone() is not None)


def stop(con: sqlite3.Connection, sid: str) -> int:
    """«Oprește pe acest telefon»."""
    return con.execute("DELETE FROM push_subs WHERE session_id=?", (sid,)).rowcount


def choose(con: sqlite3.Connection, sid: str, picked, shown) -> bool:
    """Галочки телефона. Меняются только показанные (`shown`): скрытая группа SMS остаётся как была."""
    sub = own(con, sid)
    if sub is None:
        return False
    shown = {k for k in shown if k in CHOICE}
    keep = choices_of(sub["events"]) - shown
    con.execute("UPDATE push_subs SET events=? WHERE id=?",
                (events_text(keep | ({k for k in picked if k in CHOICE} & shown)), sub["id"]))
    return True


def add_choice(con: sqlite3.Connection, clinic_id: str, key: str) -> None:
    """Включить галочку подпискам всех записей с входом в клинику."""
    for r in con.execute("SELECT DISTINCT s.id, s.events FROM push_subs s JOIN account_clinics x "
                         "ON x.account_id = s.account_id WHERE x.clinic_id=?", (clinic_id,)).fetchall():
        con.execute("UPDATE push_subs SET events=? WHERE id=?", (events_text(choices_of(r["events"]) | {key}), r["id"]))


def purge(con: sqlite3.Connection, now: datetime) -> int:
    """Ежедневная задача (в транзакции immediate вызывающего): очередь старше KEEP_DAYS и подписки
    записей без клиник → сколько строк очереди стёрто."""
    _orphans(con)
    edge = (now - timedelta(days=KEEP_DAYS)).strftime(db.TS)
    return sum(con.execute(f"DELETE FROM {t} WHERE created_at < ?", (edge,)).rowcount for t in ("push_out", "phone_out"))


def _orphans(con: sqlite3.Connection) -> int:
    """Запись осталась без клиник (клинику удалили) — её подписки стираются; строка очереди клиники, от
    которой запись отвязана, не уходит."""
    n = con.execute("DELETE FROM push_subs WHERE NOT EXISTS (SELECT 1 FROM account_clinics x "
                    "WHERE x.account_id = push_subs.account_id)").rowcount
    return n + con.execute("DELETE FROM push_out WHERE sent_at IS NULL AND NOT EXISTS (SELECT 1 FROM push_subs s "
                           "JOIN account_clinics x ON x.account_id = s.account_id "
                           "WHERE s.id = push_out.sub_id AND x.clinic_id = push_out.clinic_id)").rowcount


# ---------- отправка очереди ----------


@dataclasses.dataclass
class Flushed:
    sent: int = 0
    gone: int = 0
    retry: int = 0
    refused: int = 0
    dropped: int = 0

    def line(self) -> str:
        return (f"отправлено {self.sent}, подписок снято {self.gone}, повтор {self.retry}, отказ {self.refused}"
                + (f", без адресата {self.dropped}" if self.dropped else ""))


def _ttl(kind: str) -> int:
    if kind == TEST:
        return TEST_TTL
    choice = CHOICE.get(EVENTS.get(kind, ""))
    return TTL_LONG if choice is not None and choice.long else TTL_SHORT


def flush(ids=None) -> Flushed:
    """Отправить очередь (вне транзакций: сеть до TIMEOUT на строку). Строку помечает короткая транзакция
    — два прохода разом одну строку не шлют; итог пишет вторая. `ids` — только эти строки. Без ключа
    VAPID — ничего: строки ждут, пока ключ появится, и через сутки стареют."""
    out = Flushed()
    if not enabled():
        return out
    now = datetime.now(timezone.utc)
    only = [int(i) for i in ids] if ids is not None else None
    if only == []:
        return out
    with db.connect(immediate=True) as con:
        out.dropped = _orphans(con)
        where = " AND o.id IN (%s)" % ",".join("?" * len(only)) if only else ""
        rows = con.execute(
            "SELECT o.id, o.sub_id, o.kind, o.payload, s.endpoint, s.p256dh, s.auth FROM push_out o "
            "JOIN push_subs s ON s.id = o.sub_id WHERE o.sent_at IS NULL AND o.tries < ? AND o.created_at > ? "
            "AND (o.claimed_at IS NULL OR o.claimed_at < ?)" + where + " ORDER BY o.id LIMIT ?",
            (TRIES, (now - timedelta(seconds=FRESH)).strftime(db.TS),
             (now - timedelta(seconds=CLAIM)).strftime(db.TS), *(only or ()), BATCH)).fetchall()
        for r in rows:
            con.execute("UPDATE push_out SET claimed_at=? WHERE id=?", (now.strftime(db.TS), r["id"]))
    done, gone = [], set()
    for r in rows:
        if r["sub_id"] in gone:
            continue
        try:
            rep = post(r, r["payload"], _ttl(r["kind"]), "high" if r["kind"] == TEST else "normal")
        except ValueError as e:
            rep = Reply(0, "refused", str(e)[:200])
        if rep.kind == "gone":
            gone.add(r["sub_id"])
        elif rep.kind == "refused":
            log.error("push: служба не приняла уведомление %s (%s): %s", r["id"], r["kind"], rep.note)
        done.append((r, rep))
    stamp = datetime.now(timezone.utc).strftime(db.TS)
    with db.connect(immediate=True) as con:
        for r, rep in done:
            result = f"{rep.kind} {rep.note}"[:300]
            if rep.kind == "ok":
                con.execute("UPDATE push_out SET sent_at=?, result=? WHERE id=?", (stamp, result, r["id"]))
                con.execute("UPDATE push_subs SET ok_at=?, fails=0 WHERE id=?", (stamp, r["sub_id"]))
                out.sent += 1
            elif rep.kind == "gone":
                _forget(con, r["endpoint"])
                out.gone += 1
            elif rep.kind == "retry":
                con.execute("UPDATE push_out SET tries=tries+1, claimed_at=NULL, result=? WHERE id=?",
                            (result, r["id"]))
                out.retry += 1
            else:
                con.execute("UPDATE push_out SET tries=?, claimed_at=NULL, result=? WHERE id=?",
                            (TRIES, result, r["id"]))
                con.execute("UPDATE push_subs SET fails=fails+1 WHERE id=?", (r["sub_id"],))
                out.refused += 1
    if only is None:
        _flush_rings(out)
    return out


def _forget(con: sqlite3.Connection, endpoint: str) -> None:
    """Служба сказала «подписки нет»: у кабинета и брони она одна, снимается у обоих."""
    con.execute("DELETE FROM push_subs WHERE endpoint=?", (endpoint,))
    con.execute("UPDATE phones SET endpoint=NULL, p256dh=NULL, auth=NULL WHERE endpoint=?", (endpoint,))


def _flush_rings(out: Flushed) -> None:
    """Очередь телефонов брони: те же три шага, что у `flush` — пометить, послать вне транзакции, записать итог."""
    now = datetime.now(timezone.utc)
    with db.connect(immediate=True) as con:
        rows = con.execute(
            "SELECT o.id, o.phone_id, o.kind, o.payload, p.endpoint, p.p256dh, p.auth FROM phone_out o JOIN phones p ON p.id = o.phone_id "
            "WHERE o.sent_at IS NULL AND o.tries < ? AND o.created_at > ? AND (o.claimed_at IS NULL OR o.claimed_at < ?) "
            "AND p.off_at IS NULL AND p.endpoint IS NOT NULL ORDER BY o.id LIMIT ?",
            (TRIES, (now - timedelta(seconds=FRESH)).strftime(db.TS), (now - timedelta(seconds=CLAIM)).strftime(db.TS), BATCH)).fetchall()
        con.executemany("UPDATE phone_out SET claimed_at=? WHERE id=?", [(now.strftime(db.TS), r["id"]) for r in rows])
    done, gone = [], set()
    for r in rows:
        if r["endpoint"] in gone:
            continue
        try:
            rep = post(r, r["payload"], TTL_SHORT)
        except ValueError as e:
            rep = Reply(0, "refused", str(e)[:200])
        if rep.kind == "gone":
            gone.add(r["endpoint"])
        elif rep.kind == "refused":
            log.error("push: служба не приняла уведомление брони %s (%s): %s", r["id"], r["kind"], rep.note)
        done.append((r, rep))
    if not done:
        return
    stamp = datetime.now(timezone.utc).strftime(db.TS)
    with db.connect(immediate=True) as con:
        for r, rep in done:
            result = f"{rep.kind} {rep.note}"[:300]
            if rep.kind == "ok":
                con.execute("UPDATE phone_out SET sent_at=?, result=? WHERE id=?", (stamp, result, r["id"]))
                con.execute("UPDATE phones SET ok_at=?, fails=0 WHERE id=?", (stamp, r["phone_id"]))
                out.sent += 1
                continue
            con.execute("UPDATE phone_out SET tries=CASE WHEN ? THEN tries+1 ELSE ? END, claimed_at=NULL, result=? WHERE id=?",
                        (rep.kind == "retry", TRIES, result, r["id"]))
            if rep.kind == "gone":
                _forget(con, r["endpoint"])
                out.gone += 1
            elif rep.kind == "retry":
                out.retry += 1
            else:
                con.execute("UPDATE phones SET fails=fails+1 WHERE id=?", (r["phone_id"],))
                out.refused += 1


def flush_after() -> None:
    """После ответа на запрос: сбой отправки не должен ронять ответ, который уже ушёл."""
    try:
        flush()
    except Exception:  # noqa: BLE001 — очередь досылает задача по часам
        log.exception("push: проход очереди после запроса")
