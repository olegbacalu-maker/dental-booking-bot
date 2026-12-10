"""Провод к серверу лицензий без импортов проекта (облако грузит его по пути); контракт — docs/dentpilot-2/cloud.md."""
from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 10.0                  # секунд на весь запрос; старт программы его не ждёт
MAX_BODY = 64 * 1024            # потолок тела: файл — ~1.5 КБ

NEWER = "newer"                 # 200: в теле файл, который сервер считает новее seq
SAME = "same"                   # 204: новее нет
REFUSED = "refused"             # 401/403: токен не признан
OFFLINE = "offline"             # сети нет, таймаут, 5xx, редирект, чужой ответ
ACCEPTED = "accepted"           # заявка: 200 {"ok": true, "token", "url", "state"}
REJECTED = "rejected"           # заявка: 4xx/503 с `text` — отказ словами сервера
# Заголовки ответа /v1/license о ящике клиники: «1»/«0» и адрес в %-кодировке
H_EMAIL_CONFIRMED, H_EMAIL = "X-DentPilot-Email-Confirmed", "X-DentPilot-Email"
# Заголовок ответа /v1/license: последняя принятая клиникой версия условий — дата dd.mm.yyyy
H_TERMS = "X-DentPilot-Terms"


# за редиректом заголовок с токеном уехал бы на чужой адрес
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def request_url(url: str, seq: int) -> str:
    """`renew.url` с `?seq=N`: по нему сервер отвечает 204, когда новее нет."""
    return f"{url}{'&' if '?' in url else '?'}seq={int(seq)}"


def mailbox(headers) -> dict | None:
    """Ящик клиники из заголовков /v1/license: {email, confirmed} или None, если сервер о нём не сказал."""
    flag, raw = headers.get(H_EMAIL_CONFIRMED), headers.get(H_EMAIL)
    if flag not in ("0", "1") or not raw:
        return None
    email = urllib.parse.unquote(raw)[:200]
    return {"email": email, "confirmed": flag == "1"} if "@" in email else None


def terms_version(headers) -> str:
    """Версия условий из заголовка /v1/license: дата dd.mm.yyyy или '' — сервер не сказал или прислал не дату."""
    raw = (headers.get(H_TERMS) or "").strip()
    parts = raw.split(".")
    ok = (len(raw) == 10 and len(parts) == 3 and all(x.isdigit() for x in parts)
          and len(parts[0]) == 2 and len(parts[1]) == 2 and len(parts[2]) == 4)
    return raw if ok else ""


def fetch(url: str, token: str, seq: int, timeout: float = TIMEOUT,
          agent: str = "DentPilot", extra: dict | None = None,
          meta: dict | None = None) -> tuple[str, str]:
    """Один запрос: (исход, текст файла или ''), не бросает; ящик, условия и дату из заголовков — в meta."""
    try:
        req = urllib.request.Request(request_url(url, seq), headers={
            "Authorization": f"Bearer {token}", "Accept": "application/json",
            "User-Agent": agent, **(extra or {})})
        with _opener.open(req, timeout=timeout) as r:
            if meta is not None and r.status in (200, 204) and (box := mailbox(r.headers)) is not None:
                meta["mailbox"] = box
            if meta is not None and r.status in (200, 204) and (tv := terms_version(r.headers)):
                meta["terms"] = tv
            if meta is not None and r.status in (200, 204) and r.headers.get("Date"):
                meta["date"] = r.headers.get("Date")
            if r.status == 204:
                return SAME, ""
            if r.status != 200:
                return OFFLINE, ""
            body = r.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                return OFFLINE, ""
            return NEWER, body.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return (REFUSED if e.code in (401, 403) else OFFLINE), ""
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return OFFLINE, ""


def _json(raw: bytes) -> dict:
    """Тело ответа как словарь; чужое (не JSON, не объект, сверх потолка) — пусто."""
    if len(raw) > MAX_BODY:
        return {}
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def request_trial(url: str, fields: dict, timeout: float = TIMEOUT,
                  agent: str = "DentPilot", extra: dict | None = None) -> tuple[str, dict]:
    """Заявка на пробный: POST JSON на `url`. Возвращает (исход, ответ) и не бросает.

    ACCEPTED — ответ сервера с `token` и `url` (проверяет их вызывающий);
    REJECTED — отказ со словами сервера в `text` (у повтора — и `verify_id`);
    OFFLINE — всё остальное, включая 404 у сервера без этого входа."""
    return _post_json(url, fields, timeout, agent, extra)


def verify_code(url: str, verify_id: str, code: str, timeout: float = TIMEOUT,
                agent: str = "DentPilot", extra: dict | None = None, more: dict | None = None) -> tuple[str, dict]:
    """Код из письма: POST JSON на /v1/verify, исходы — как у заявки; в теле и акт акцепта условий."""
    return _post_json(url, {"verify_id": verify_id, "code": code, **(more or {})}, timeout, agent, extra)


def pay_link(url: str, token: str, timeout: float = TIMEOUT, agent: str = "DentPilot",
             extra: dict | None = None) -> tuple[str, dict]:
    """Ссылка на оплату: POST на /v1/pay-link с токеном файла, не бросает; адрес из ответа проверяет вызывающий."""
    try:
        req = urllib.request.Request(url, data=b"{}", method="POST", headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            "Accept": "application/json", "User-Agent": agent, **(extra or {})})
        with _opener.open(req, timeout=timeout) as r:
            data = _json(r.read(MAX_BODY + 1))
            return (ACCEPTED, data) if r.status == 200 and data.get("ok") is True else (OFFLINE, {})
    except urllib.error.HTTPError as e:
        return (REFUSED if e.code in (401, 403) else OFFLINE), {}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return OFFLINE, {}


def email_call(url: str, token: str, payload: dict, timeout: float = TIMEOUT, agent: str = "DentPilot",
               extra: dict | None = None) -> tuple[str, dict]:
    """Подтверждение ящика клиники: POST JSON на /v1/email/… с токеном файла, не бросает; отказ — словами сервера."""
    try:
        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                     "Accept": "application/json", "User-Agent": agent, **(extra or {})})
        with _opener.open(req, timeout=timeout) as r:
            data = _json(r.read(MAX_BODY + 1))
            return (ACCEPTED, data) if r.status == 200 and data.get("ok") is True else (OFFLINE, {})
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return REFUSED, {}
        if e.code in (400, 409, 429, 502, 503):
            data = _json(e.read(MAX_BODY + 1))
            if isinstance(data.get("text"), str) and data["text"]:
                return REJECTED, data
        return OFFLINE, {}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return OFFLINE, {}


def terms_accept(url: str, token: str, payload: dict, timeout: float = TIMEOUT, agent: str = "DentPilot",
                 extra: dict | None = None) -> tuple[str, dict]:
    """Акт акцепта условий: POST JSON на /v1/terms/accept с токеном файла — тот же провод, что у e-mail."""
    return email_call(url, token, payload, timeout, agent, extra)


def _post_json(url: str, payload: dict, timeout: float, agent: str,
               extra: dict | None = None) -> tuple[str, dict]:
    try:
        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json",
                     "User-Agent": agent, **(extra or {})})
        with _opener.open(req, timeout=timeout) as r:
            data = _json(r.read(MAX_BODY + 1))
            return (ACCEPTED, data) if r.status == 200 and data.get("ok") is True else (OFFLINE, {})
    except urllib.error.HTTPError as e:
        if e.code in (400, 409, 429, 503):
            data = _json(e.read(MAX_BODY + 1))
            if isinstance(data.get("text"), str) and data["text"]:
                return REJECTED, data
        return OFFLINE, {}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return OFFLINE, {}
