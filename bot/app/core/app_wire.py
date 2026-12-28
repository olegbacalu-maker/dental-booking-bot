"""Провод приложения `/v1/app/*`: заявки пациентов и брони с телефона клиники; пишет не в лог, а в ответ."""
from __future__ import annotations

import http.client
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

TIMEOUT = 10.0
MAX_REPLY = 128 * 1024
BODY_MAX = 64 * 1024            # предел сервера на тело запроса
PATH = "/v1/app/"
V = 1                           # версия содержимого посылки
CERERE, REZERVARE = "cerere", "rezervare"
KINDS = (CERERE, REZERVARE)
CT_CAP = {CERERE: 1536, REZERVARE: 1024}    # байт шифровки с меткой
ENC_LEN = 65
TAKE_MAX = 20                   # посылок за один забор
ANSWER_MAX = 50
PHONES_MAX = 50

ID_RE = re.compile(r"[A-Za-z0-9_-]{22}")
KID_RE = re.compile(r"k_[0-9a-f]{12}")
_NAME = re.compile(r"[A-Za-z0-9_-]{1,64}")
_WORD = re.compile(r"[a-z_]{1,32}")
_B64 = re.compile(r"[A-Za-z0-9_-]+")

OK = "ok"
DENIED = "denied"
REFUSED = "refused"
OFFLINE = "offline"
ABSENT = "absent"               # сервер прежнего выпуска: такого адреса у него нет

ST_OPEN, ST_BOOKED, ST_CLOSED, ST_UNREAD = "open", "booked", "closed", "unread"
CERERE_ST = (ST_OPEN, ST_BOOKED, ST_CLOSED, ST_UNREAD)

# содержимое заявки: ключи словаря формы, не слова
PARTI = ("dimineata", "pranz", "dupa_amiaza", "oricand")
MOTIVE = ("consultatie", "durere", "igienizare", "control", "altceva")
SURSE = ("app", "qr", "site")
LIMBI = ("ro", "ru")
NUME_MAX = 80
TEL_MIN, TEL_MAX = 6, 15        # цифр в номере
CERERE_AGE = timedelta(days=14)
_TEL = re.compile(r"[0-9 +()./-]{1,40}")
_ZI = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


# редиректам не следуем: заголовок с токеном не должен уехать на чужой адрес
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def base_of(renew_url: str) -> str:
    """`https://cloud.dentpilot.md/v1/app/` из `renew.url` файла лицензии — тот же сервер."""
    u = urllib.parse.urlsplit(renew_url or "")
    return f"{u.scheme}://{u.netloc}{PATH}" if u.scheme and u.netloc else ""


def word(raw) -> str:
    """Слово сервера для лога и экрана: только код; всё прочее — `other`."""
    return raw if isinstance(raw, str) and _WORD.fullmatch(raw) else "other"


def _json(raw: bytes) -> dict:
    if len(raw) > MAX_REPLY:
        return {}
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _pack(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _cereri(raw) -> dict | None:
    """Раздел заявок у клиники: {visible, on}; кривое поле — «сервер не сказал», а не «выключено»."""
    if not isinstance(raw, dict) or not all(isinstance(raw.get(k), bool) for k in ("visible", "on")):
        return None
    return {k: raw[k] for k in ("visible", "on")}


def call(base: str, op: str, token: str, payload: dict | None, timeout: float = TIMEOUT,
         agent: str = "DentPilot", extra: dict | None = None) -> tuple[str, dict]:
    """Один запрос: (исход, тело). У DENIED в теле `code` словом и, если присланы, `cereri` и `rez`; без `ok: true` — OFFLINE."""
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": agent, **(extra or {})}
    data = None
    if payload is not None:
        data = _pack(payload)
        headers["Content-Type"] = "application/json"
    try:
        req = urllib.request.Request(base + op, data=data, headers=headers, method="GET" if payload is None else "POST")
        with _opener.open(req, timeout=timeout) as r:
            body = _json(r.read(MAX_REPLY + 1))
            return (OK, body) if r.status == 200 and body.get("ok") is True else (OFFLINE, {})
    except urllib.error.HTTPError as e:
        try:
            body = _json(e.read(MAX_REPLY + 1))
        except (OSError, http.client.HTTPException):
            body = {}
        code = body.get("code")
        if e.code == 404 and code is None:
            return ABSENT, {}
        if e.code in (401, 403) and code in ("token_missing", "token_unknown", None):
            return REFUSED, {}
        if e.code < 500 and code is not None:
            cer = _cereri(body.get("cereri"))
            rez = {"rez": _rez(body["rez"])} if isinstance(body.get("rez"), dict) else {}
            seq = {"seq": body["seq"]} if type(body.get("seq")) is int else {}
            return DENIED, {"code": word(code), **({"cereri": cer} if cer else {}), **rez, **seq}
        return OFFLINE, {}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return OFFLINE, {}


def _count(raw) -> int:
    return raw if type(raw) is int and 0 <= raw <= 1_000_000 else 0


def _rez(raw) -> dict:
    rez = raw if isinstance(raw, dict) else {}
    roles = rez.get("roles") if isinstance(rez.get("roles"), list) else []
    return {"on": rez.get("on") is True, "roles": [r for r in roles[:10] if word(r) == r], "max": _count(rez.get("max"))}


def key(base: str, token: str, kid: str, pk: str, kinds, take_over: bool = False, **net) -> tuple[str, dict]:
    """Объявить ключ клиники: {lost} — сколько посылок осталось под прежним."""
    outcome, body = call(base, "key", token, {"kid": kid, "pk": pk, "kinds": list(kinds),
                                              "take_over": take_over is True}, **net)
    return (OK, {"lost": _count(body.get("lost"))}) if outcome == OK else (outcome, body)


def _sealed(raw, cap: int) -> bool:
    return isinstance(raw, str) and len(raw) <= (cap * 4 + 2) // 3 and bool(_B64.fullmatch(raw))


def _item(it, kinds) -> tuple[dict | None, str]:
    """Конверт из ответа: (посылка, "") или (None, чем не подошёл). Поля — поимённо: лишнее от сервера не едет."""
    if not isinstance(it, dict):
        return None, "shape"
    kind = it.get("kind")
    if kind not in kinds:
        return None, "kind"
    if not (isinstance(it.get("id"), str) and ID_RE.fullmatch(it["id"])):
        return None, "id"
    phone = it.get("phone") or ""
    if (type(it.get("v")) is not int or not 1 <= it["v"] <= 1000
            or not (isinstance(it.get("kid"), str) and KID_RE.fullmatch(it["kid"]))
            or not _sealed(it.get("enc"), ENC_LEN) or not _sealed(it.get("ct"), CT_CAP[kind])
            or not (isinstance(phone, str) and (not phone or _NAME.fullmatch(phone)))):
        return None, "shape"
    return {"id": it["id"], "kind": kind, "v": it["v"], "kid": it["kid"], "enc": it["enc"], "ct": it["ct"],
            "phone": phone, "at": when(it.get("at")), "src": it.get("src") if it.get("src") in SURSE else ""}, ""


def _phones(raw) -> list[dict]:
    out = []
    for p in raw[:PHONES_MAX] if isinstance(raw, list) else ():
        if isinstance(p, dict) and isinstance(p.get("id"), str) and _NAME.fullmatch(p["id"]):
            out.append({"id": p["id"], "state": word(p.get("state")), "want": p.get("want") is True})
    return out


def take(base: str, token: str, kid: str, kinds, **net) -> tuple[str, dict]:
    """Забор: {items, odd, more, phones, rez, cereri}. Пустой `kid` — посылок нет, `odd` — неподошедшие строки."""
    outcome, body = call(base, "take", token, {"kid": kid, "kinds": list(kinds)}, **net)
    if outcome != OK:
        return outcome, body
    items, odd = {}, []
    raw = body.get("items")
    for it in raw[:TAKE_MAX] if isinstance(raw, list) and kid else ():
        good, why = _item(it, kinds)
        if good is None:
            odd.append({"why": why, "kind": word(it.get("kind")) if isinstance(it, dict) else "other",
                        # с годным номером на кривую посылку ещё можно ответить
                        "id": it["id"] if why == "shape" and isinstance(it, dict) else ""})
        else:
            items.setdefault(good["id"], good)
    return OK, {"items": list(items.values()), "odd": odd, "more": body.get("more") is True,
                "phones": _phones(body.get("phones")), "rez": _rez(body.get("rez")),
                "cereri": _cereri(body.get("cereri"))}


def batches(answers: list[dict]) -> list[list[dict]]:
    """Ответы пачками, которые сервер примет: и по числу, и по размеру тела."""
    out: list[list[dict]] = []
    size = 0
    for a in answers:
        n = len(_pack(a)) + 1
        if not out or len(out[-1]) >= ANSWER_MAX or size + n > BODY_MAX - 256:
            out.append([])
            size = 0
        out[-1].append(a)
        size += n
    return out


def answer(base: str, token: str, items: list[dict], **net) -> tuple[str, dict]:
    """Ответы на посылки одной пачки: {done, gone}; `gone` — сервер строку уже стёр, ответ доставлен."""
    outcome, body = call(base, "answer", token, {"items": items}, **net)
    if outcome != OK:
        return outcome, body
    sent = {a["id"] for a in items}
    return OK, {k: {i for i in (body.get(k) if isinstance(body.get(k), list) else ()) if isinstance(i, str)} & sent
                for k in ("done", "gone")}


def block(base: str, token: str, id: str, **net) -> tuple[str, dict]:
    """«Fals»: устройство этой заявки закрыто для клиники."""
    return call(base, "block", token, {"id": id}, **net)


# ---------- содержимое ----------


def when(raw) -> datetime | None:
    """Время UTC с провода; без пояса или кривое — None."""
    if not isinstance(raw, str) or len(raw) > 40:
        return None
    try:
        at = datetime.fromisoformat(raw)
        return at.astimezone(timezone.utc) if at.tzinfo is not None else None
    except (ValueError, OverflowError):
        return None


def _line(raw, most: int) -> str:
    """Чужая строка одной строкой: управляющие и невидимые знаки (и разворот текста) — пробелом."""
    if not isinstance(raw, str):
        return ""
    clean = "".join(" " if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") else c
                    for c in unicodedata.normalize("NFC", raw[:most * 4]))
    return " ".join(clean.split())[:most].strip()


def _tel(raw) -> str:
    # скопированный из контактов номер несёт невидимые знаки направления; то же правило — у формы (`cerere.js`)
    kinds = {"Cf": "", "Zs": " ", "Pd": "-"}
    text = "".join(kinds.get(unicodedata.category(c), "-" if ord(c) == 0x2212 else c) for c in raw).strip() if isinstance(raw, str) else ""
    if not _TEL.fullmatch(text):
        return ""
    digits = "".join(c for c in text if c.isdigit())
    return ("+" if text.startswith("+") else "") + digits if TEL_MIN <= len(digits) <= TEL_MAX else ""


def _zi(raw, now: datetime) -> str:
    if not (isinstance(raw, str) and _ZI.fullmatch(raw)):
        return ""
    try:
        far = date.fromisoformat(raw) - now.date()
    except ValueError:
        return ""
    return raw if timedelta(days=-30) <= far <= timedelta(days=400) else ""


def cerere(body: dict, now: datetime) -> tuple[dict | None, str]:
    """Содержимое заявки → (поля, "") или (None, чем не годится); незнакомый день или причина — пусто."""
    if type(body.get("v")) is not int or body["v"] != V:
        return None, "v"
    if body.get("acord") is not True:
        return None, "acord"
    t = when(body.get("t"))
    if t is None:
        return None, "t"
    if now - t > CERERE_AGE:
        return None, "old"
    nume, tel = _line(body.get("nume"), NUME_MAX), _tel(body.get("tel"))
    if not any(c.isalnum() for c in nume):
        return None, "nume"
    if not tel:
        return None, "tel"

    def one(name: str, known: tuple) -> str:
        return body[name] if isinstance(body.get(name), str) and body[name] in known else ""

    fost = body.get("a_mai_fost")
    return {"nume": nume, "tel": tel, "zi": _zi(body.get("zi"), now), "parte": one("parte", PARTI),
            "motiv": one("motiv", MOTIVE), "a_mai_fost": fost if isinstance(fost, bool) else None,
            "limba": one("limba", LIMBI) or "ro"}, ""
