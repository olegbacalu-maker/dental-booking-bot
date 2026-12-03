"""Web Push кабинета: шифрование сообщения, подпись VAPID, адрес службы, отправка.

Провод без базы: очередь и проход по ней строятся поверх `post`. Библиотек push нет —
шифрование и подпись на `cryptography`, которая уже есть у облака.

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
"""
from __future__ import annotations

import base64
import dataclasses
import hashlib
import hmac
import json
import os
import re
import struct
import time
import urllib.error
import urllib.parse
import urllib.request

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import config

# Службы, которые принимают подписки телефонов: Chrome, Edge Android, Samsung, Opera,
# Brave — FCM; Safari и все браузеры iPhone — поддомены push.apple.com (так велит Apple);
# Firefox — Mozilla. Корпоративный сервер Firefox и Edge на Windows вне списка: подписка
# бывает только у телефона.
HOSTS = ("fcm.googleapis.com", "*.push.apple.com", "updates.push.services.mozilla.com")
ENDPOINT_MAX = 1024
PAYLOAD_MAX = 2000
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
    words = " ".join(text.decode("utf-8", "replace").split())[:200]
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
