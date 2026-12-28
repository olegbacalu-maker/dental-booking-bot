"""Провод ссылок ответа пациента (Premium): серверу — коды, подпись и телефон клиники, о пациенте ничего."""
from __future__ import annotations

import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 10.0
MAX_BODY = 256 * 1024             # забор до 500 перемен
PATH = "/v1/link/"
NEW_MAX = 200                   # кодов за один запрос (и закрытий)
CONFIRM = "confirm"
OFFER = "offer"
VISIT = "visit"
OFFER_ANSWERS = ("want", "no", "stop")
OFFER_RESULTS = ("moved", "taken")
STATES = ("yes", "no", "closed")  # что сервер сообщает о коде подтверждения

# Двойник правила облака (`cloud/app/plink.py::CODE_RE`): 32 знака без I O 0 1, длина 6.
# Держит прогон облака: он грузит этот файл по пути и сравнивает строки.
CODE_RE = re.compile(r"^[A-HJ-NP-Z2-9]{6}$")
HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
CONFIRM_ANSWERS = ("yes", "no")
OPEN = "open"                             # только у визита: ответа нет, пациент выбрал хранить визиты на телефоне
LATE = (10, 20, 30)
_NR_RE = re.compile(r"^[A-Za-z0-9_-]{22}$")
_TS_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
INBOX_STATES = STATES + ("want", "stop")  # забор отдаёт и ответы о месте

OK = "ok"
DENIED = "denied"
REFUSED = "refused"
OFFLINE = "offline"
OLD = "old"                     # сервер такой двери ещё не знает


# редиректам не следуем: заголовок с токеном не должен уехать на чужой адрес
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def base_of(renew_url: str) -> str:
    """`https://cloud.dentpilot.md/v1/link/` из `renew.url` файла лицензии — тот же сервер."""
    u = urllib.parse.urlsplit(renew_url or "")
    return f"{u.scheme}://{u.netloc}{PATH}" if u.scheme and u.netloc else ""


def url(host: str, code: str) -> str:
    """Адрес в SMS — со схемой (`https://v.dentpilot.md/K7Q2MX`): без неё подсветка ссылки
    зависит от настроек телефона. Пусто, если хост или код кривые."""
    return f"https://{host}/{code}" if isinstance(host, str) and HOST_RE.match(host) and code_ok(code) else ""


PHONE_MAX = 32                  # правило сервера для телефона клиники на странице
LABEL_MAX = 60                  # правило сервера для подписи клиники
_PHONE_OK = re.compile(r"[0-9 +()\-]")


def page_phone(raw) -> str:
    """Телефон клиники для кнопки звонка на странице — по правилу сервера (цифры, пробел,
    `+ ( ) -`, до PHONE_MAX). В профиле бывает «022 123 456, 069 123 456» или «022/123»:
    берётся первый номер, прочие знаки выбрасываются; без цифр — пусто (кнопки нет).
    Кривой телефон сервер отверг бы `link_bad`, и все напоминания ушли бы без ссылки."""
    first = re.split(r"[,;/]", raw if isinstance(raw, str) else "", maxsplit=1)[0]
    out = " ".join("".join(c for c in first if _PHONE_OK.match(c)).split())[:PHONE_MAX].strip()
    return out if any(c.isdigit() for c in out) else ""


def page_label(raw) -> str:
    """Подпись клиники для страницы — 1–LABEL_MAX знаков, иначе сервер отказал бы `link_bad`."""
    out = " ".join((raw if isinstance(raw, str) else "").split())[:LABEL_MAX].strip()
    return out or "Clinica"


def code_ok(code) -> bool:
    return isinstance(code, str) and bool(CODE_RE.match(code))


def nr_ok(nr) -> bool:
    """Номер телефона пациента: рождает его только сервер, имени и настоящего номера в нём нет."""
    return isinstance(nr, str) and bool(_NR_RE.match(nr))


def _json(raw: bytes) -> dict:
    if len(raw) > MAX_BODY:
        return {}
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _call(base: str, op: str, token: str, payload: dict | None, timeout: float,
          agent: str, extra: dict | None) -> tuple[str, dict]:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json",
               "User-Agent": agent, **(extra or {})}
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    try:
        req = urllib.request.Request(base + op, data=data, headers=headers,
                                     method="GET" if payload is None else "POST")
        with _opener.open(req, timeout=timeout) as r:
            body = _json(r.read(MAX_BODY + 1))
            return (OK, body) if r.status == 200 and body.get("ok") is True else (OFFLINE, {})
    except urllib.error.HTTPError as e:
        try:
            body = _json(e.read(MAX_BODY + 1))
        except (OSError, http.client.HTTPException):
            body = {}
        code = body.get("code")
        if e.code in (401, 403) and code in ("token_missing", "token_unknown", None):
            return REFUSED, {}
        if isinstance(code, str) and (code.startswith("link_") or code == "bad_json"):
            return DENIED, body
        return OFFLINE, {"http": e.code}
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return OFFLINE, {}


def new(base: str, token: str, until: str, langs: list[str], label: str, phone: str,
        timeout: float = TIMEOUT, agent: str = "DentPilot",
        extra: dict | None = None, *, kind: str = CONFIRM, slot: str = "") -> tuple[str, dict]:
    """Коды вида `kind`, по одному на язык из `langs`, в том же порядке: {host, codes}.
    `slot` — только у `offer`. Ответ, где кодов не столько, сколько просили, или код/хост
    кривые, — OFFLINE."""
    payload = {"kind": kind, "until": until, "langs": list(langs), "label": label, "phone": phone}
    if kind == OFFER:
        payload["slot"] = slot
    outcome, body = _call(base, "new", token, payload, timeout, agent, extra)
    return _issued(body, len(langs)) if outcome == OK else (outcome, body)


def _issued(body: dict, n: int) -> tuple[str, dict]:
    codes, host = body.get("codes"), body.get("host")
    if (not isinstance(codes, list) or len(codes) != n or not all(code_ok(c) for c in codes)
            or len(set(codes)) != len(codes) or not isinstance(host, str) or not HOST_RE.match(host)):
        return OFFLINE, {}
    return OK, {"host": host, "codes": list(codes)}


def _list(raw, ok) -> list[str]:
    return [x for x in raw if ok(x)] if isinstance(raw, list) else []


def visits_new(base: str, token: str, label: str, phone: str, items: list[dict], timeout: float = TIMEOUT,
               agent: str = "DentPilot", extra: dict | None = None) -> tuple[str, dict]:
    """Коды визитов по порядку `items` {until, lang, way, nr}: {host, codes, nr_gone}. Вопрос пациенту включает сама SMS."""
    outcome, body = _call(base, "new", token, {"kind": VISIT, "label": label, "phone": phone, "items": [
        {"until": x["until"], "lang": x["lang"], "ask_at": "", "way": x["way"], "nr": x["nr"]} for x in items]},
        timeout, agent, extra)
    if outcome != OK:
        return outcome, body
    out, got = _issued(body, len(items))
    return out, {**got, "nr_gone": _list(body.get("nr_gone"), nr_ok)} if out == OK else got


def visits_set(base: str, token: str, items: list[dict], timeout: float = TIMEOUT, agent: str = "DentPilot",
               extra: dict | None = None) -> tuple[str, dict]:
    """Нынешнее состояние визитов {code, until, ask_at, way, nr}: {gone, nr_gone}. Сервер без этой двери — OLD."""
    outcome, body = _call(base, "set", token, {"items": [
        {k: x[k] for k in ("code", "until", "ask_at", "way", "nr")} for x in items]}, timeout, agent, extra)
    if outcome != OK:
        return (OLD, {}) if outcome == OFFLINE and body.get("http") == 404 else (outcome, body)
    return OK, {"gone": _list(body.get("gone"), code_ok), "nr_gone": _list(body.get("nr_gone"), nr_ok)}


def _visit(it: dict) -> dict | None:
    """Строка забора о визите: час, к которому дан ответ, минуты опоздания и номер телефона."""
    at, late, nr = it.get("at"), it.get("late"), it.get("nr")
    if it.get("state") not in (*STATES, OPEN) or not isinstance(it["until"], str) or not _TS_RE.match(it["until"]):
        return None
    if not (isinstance(at, str) and len(at) <= 40 or at is None and it["state"] not in CONFIRM_ANSWERS):
        return None
    return {"at": at or "", "until": it["until"], "late": late if late in LATE and not isinstance(late, bool) else 0,
            "nr": nr if nr_ok(nr) else ""}


def inbox(base: str, token: str, after: int, timeout: float = TIMEOUT, agent: str = "DentPilot",
          extra: dict | None = None) -> tuple[str, dict]:
    """Перемены после номера `after`: {seq, items:[{code, seq, state, at}]}, у визита ещё until, late, nr; кривые строки отброшены."""
    outcome, body = _call(base, f"inbox?after={max(0, int(after))}", token, None, timeout, agent, extra)
    if outcome != OK:
        return outcome, body
    seq = body.get("seq")
    raw = body.get("items")
    if not isinstance(seq, int) or isinstance(seq, bool) or not isinstance(raw, list):
        return OFFLINE, {}
    items = []
    for it in raw[:1000]:
        if not isinstance(it, dict):
            continue
        s = it.get("seq")
        if not code_ok(it.get("code")) or not isinstance(s, int) or isinstance(s, bool):
            continue
        if "until" in it:
            if (more := _visit(it)) is not None:
                items.append({"code": it["code"], "seq": s, "state": it["state"], **more})
            continue
        if it.get("state") not in INBOX_STATES or not isinstance(it.get("at"), str) or len(it["at"]) > 40:
            continue
        items.append({"code": it["code"], "seq": s, "state": it["state"], "at": it["at"]})
    items.sort(key=lambda x: x["seq"])
    top = max([seq] + [x["seq"] for x in items])
    flags = body.get("offer") if isinstance(body.get("offer"), dict) else {}
    offer = {"sms": flags.get("sms") is not False, "auto": flags.get("auto") is True}
    return OK, {"seq": top, "items": items, "more": body.get("more") is True, "offer": offer}


def close(base: str, token: str, codes: list[str], timeout: float = TIMEOUT,
          agent: str = "DentPilot", extra: dict | None = None, *, nr: list[str] | None = None) -> tuple[str, dict]:
    """Закрыть коды: страница больше не принимает ответ; `nr` — номера телефонов стёртых пациентов."""
    payload: dict = {"codes": [c for c in codes if code_ok(c)][:NEW_MAX]}
    if nr:
        payload["nr"] = [x for x in nr if nr_ok(x)][:NEW_MAX]
    return _call(base, "close", token, payload, timeout, agent, extra)


def result(base: str, token: str, items: list[tuple[str, str]], timeout: float = TIMEOUT,
           agent: str = "DentPilot", extra: dict | None = None) -> tuple[str, dict]:
    """Итог программы по кодам предложения места (`moved` / `taken`): страница проигравшего
    говорит честно «ocupat», победителя — «mutată». Первый итог окончательный; код в `stop`
    сервер не трогает."""
    good = [{"code": c, "state": st} for c, st in items if code_ok(c) and st in OFFER_RESULTS][:NEW_MAX]
    return _call(base, "result", token, {"items": good}, timeout, agent, extra)
