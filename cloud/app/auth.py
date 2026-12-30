"""Вход администратора — один человек, пароль из окружения, кука с подписью (тот же приём, что core/auth.py движка)."""
# куки кабинета подписаны тем же секретом в другом домене HMAC: подпись над «вид|тело|срок», и кука одного вида
# в поле другого не пройдёт
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from urllib.parse import urlsplit

from fastapi import Request

from . import config

COOKIE = "dp_admin"
SESSION_TTL = 12 * 3600
ACCOUNT_COOKIE = "dp_cont"          # кабинет клиники: сессия учётной записи
ACCOUNT_TTL = 7 * 24 * 3600         # неделя: директор заходит нечасто, а вход — лишний клик у Google
# телефон сотрудника: одна кука на все его клиники; с `__Host-` её не подложит соседний поддомен, но без https браузер такую не примет
PHONE_COOKIE = "__Host-dp_tel" if config.SECURE_COOKIES else "dp_tel"
PHONE_TTL = 30 * 24 * 3600
OAUTH_COOKIE = "dp_oauth"           # на время входа через Google: state и nonce
OAUTH_TTL = 600
KDF_ITER = 600_000
MAX_FAILS = 5
LOCK_SECONDS = 60

_SECRET = (config.SECRET or secrets.token_hex(32)).encode("utf-8")
_fails: dict[str, list[float]] = {}


# ---------- пароль ----------


def make_hash(password: str, iters: int = KDF_ITER) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), iters).hex()
    return f"pbkdf2-sha256${iters}${salt}${digest}"


def check_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt, digest = stored.split("$")
        if algo != "pbkdf2-sha256":
            return False
        got = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), int(iters)).hex()
        return hmac.compare_digest(got, digest)
    except (ValueError, AttributeError):
        return False


# ---------- попытки ----------


def locked(ip: str) -> int:
    """Сколько секунд ещё ждать после MAX_FAILS неудач; 0 — можно."""
    stamps = [t for t in _fails.get(ip, []) if time.time() - t < LOCK_SECONDS]
    _fails[ip] = stamps
    if len(stamps) >= MAX_FAILS:
        return int(LOCK_SECONDS - (time.time() - stamps[0])) + 1
    return 0


def note_fail(ip: str) -> None:
    _fails.setdefault(ip, []).append(time.time())


def note_ok(ip: str) -> None:
    _fails.pop(ip, None)


# ---------- сессия ----------


def _sign(kind: str, body: str, exp: int) -> str:
    return hmac.new(_SECRET, f"{kind}|{body}|{exp}".encode("utf-8"), hashlib.sha256).hexdigest()


def form_mark(kind: str, body: str, day: int) -> str:
    """Подпись формы страницы без входа (plink: код + сутки) тем же секретом, что куки: вид — в теле
    подписи, поэтому подпись формы куку не заменит и наоборот."""
    return _sign(kind, body, day)[:32]


def _token(kind: str, body: str, ttl: int) -> str:
    exp = int(time.time()) + ttl
    return f"{body}|{exp}|{_sign(kind, body, exp)}"


def _read(kind: str, raw: str) -> str | None:
    """Тело подписанной куки этого вида или None: срок вышел, подпись не сошлась,
    форма чужая. Тело может само содержать «|» — подпись и срок берутся с конца."""
    try:
        body, exp_s, mac = raw.rsplit("|", 2)
        exp = int(exp_s)
    except ValueError:
        return None
    # байты: на строке не из ASCII `compare_digest` бросает, и чужая кука роняла бы запрос
    if exp < time.time() or not hmac.compare_digest(mac.encode("utf-8", "replace"), _sign(kind, body, exp).encode("ascii")):
        return None
    return body


def session_cookie(user: str) -> str:
    return _token("admin", user, SESSION_TTL)


def current_user(request: Request) -> str | None:
    user = _read("admin", request.cookies.get(COOKIE, ""))
    return user if user is not None and user == config.ADMIN_USER else None


# ---------- кабинет клиники ----------


def account_cookie(aid: str, sid: str, ttl: int = ACCOUNT_TTL) -> str:
    """Кука входа в кабинет: запись и сессия на сервере (`pwa.py`). Срок подписи — срок сессии, но
    решает строка сессии: погашенная на сервере не пускает и с живой подписью."""
    return _token("account", f"{aid}|{sid}", ttl)


def current_session(request: Request) -> tuple[str, str] | None:
    """(запись, сессия) из куки кабинета — или None. Кука без сессии (выданная до сессий на сервере)
    не принимается: её не погасить ни выходом, ни «Deconectează»."""
    body = _read("account", request.cookies.get(ACCOUNT_COOKIE, ""))
    if body is None or body.count("|") != 1:
        return None
    aid, sid = body.split("|")
    return (aid, sid) if aid and sid else None


def clinic_cookie(cid: str) -> str:
    """Кука кнопки программы (contlink.py): тело — клиника, вид «clinic»; имя то же — вход и выход одни, вид другой."""
    return _token("clinic", cid, ACCOUNT_TTL)


def current_clinic_id(request: Request) -> str | None:
    return _read("clinic", request.cookies.get(ACCOUNT_COOKIE, ""))


def phone_cookie(secret: str) -> str:
    return _token("telefon", secret, PHONE_TTL)


def phone_secret(request: Request) -> str:
    """Секрет телефона брони из его куки или ''; жив ли телефон, решает строка `phones`."""
    return _read("telefon", request.cookies.get(PHONE_COOKIE, "")) or ""


def conv_cookie(aid: str, msg: str, ttl: int) -> str:
    """Одноразовая кука страницы конверсии (ads.py): чья регистрация и её исход."""
    return _token("conv", f"{aid}|{msg}", ttl)


def read_conv(raw: str) -> tuple[str, str] | None:
    body = _read("conv", raw)
    if body is None or "|" not in body:
        return None
    aid, msg = body.split("|", 1)
    return aid, msg


def oauth_cookie(body: str) -> str:
    return _token("oauth", body, OAUTH_TTL)


def read_oauth_cookie(raw: str) -> str | None:
    return _read("oauth", raw)


def same_origin_post(request: Request) -> bool:
    """POST без Origin (curl, тесты) — пропуск; с чужим Origin — отказ."""
    origin = request.headers.get("origin")
    if not origin:
        return True
    return urlsplit(origin).netloc == request.headers.get("host", "")
