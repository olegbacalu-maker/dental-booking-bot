"""Провод к серверу обновлений DentPilot (`GET /v1/update`): какая версия свежая для канала; решение — у `update.py`."""
# без состояния и импортов проекта: облачный прогон грузит файл по пути (`cloud/tests/test_update.py`);
# ответу не верим — ссылка не на наш выпуск, sha256, размер или старая версия: как будто сервера нет
from __future__ import annotations

import http.client
import json
import re
import urllib.error
import urllib.parse
import urllib.request

PATH = "/v1/update"
TIMEOUT = 10.0
MAX_BODY = 64 * 1024
# Сколько может весить файл обновления — те же границы, что у операции за UAC
# (`privileged.MIN_EXE/MAX_EXE`): обрубок и мусор не проходят и здесь.
MIN_SIZE, MAX_SIZE = 5_000_000, 300_000_000
EXE_NAME = "DentPilot.exe"
# потолок описания выпуска — `noutati.BODY_MAX`: длиннее программа его всё равно не читает
MAX_NOTES = 16 * 1024

NEWER = "newer"       # 200: выпуск новее, ответ прошёл проверку
SAME = "same"         # 204: новее нет
OFFLINE = "offline"   # сервер молчит, ответил не то или ответ не прошёл проверку

_TAG = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
_SHA = re.compile(r"^[0-9a-f]{64}$")


# редиректам не следуем: ответ обязан прийти от самого сервера
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def ver(text: str) -> tuple[int, int, int] | None:
    """`v1.2.3` или `1.2.3` → (1, 2, 3); всё остальное — None."""
    m = _TAG.match("v" + str(text).lstrip("vV"))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def _asset(a: object, prefix: str, name: str) -> dict | None:
    if not isinstance(a, dict):
        return None
    url = str(a.get("url") or "")
    sha = str(a.get("sha256") or "").lower()
    size = a.get("size")
    if (a.get("name") != name or url != prefix + urllib.parse.quote(name)
            or not _SHA.match(sha) or not isinstance(size, int) or isinstance(size, bool)
            or not MIN_SIZE <= size <= MAX_SIZE):
        return None
    return {"name": name, "url": url, "size": size, "sha256": sha}


def check(data: object, repo: str, current: str) -> dict | None:
    """Проверенный ответ сервера → {tag, version, prerelease, page, exe, setup[, notes]}; чужое, старое или без файла — None."""
    if not isinstance(data, dict) or data.get("ok") is not True:
        return None
    tag = str(data.get("tag") or "")
    v = ver(tag)
    if v is None or not tag.startswith("v") or v <= (ver(current) or (0, 0, 0)):
        return None
    version = "%d.%d.%d" % v
    prefix = f"https://github.com/{repo}/releases/download/{tag}/"
    exe = _asset(data.get("exe"), prefix, EXE_NAME)
    setup = _asset(data.get("setup"), prefix, f"DentPilot-Setup-{version}.zip")
    if exe is None and setup is None:
        return None
    page = str(data.get("page") or "")
    if not page.startswith(f"https://github.com/{repo}/releases/"):
        page = f"https://github.com/{repo}/releases/tag/{tag}"
    rel = {"tag": tag, "version": version, "prerelease": bool(data.get("prerelease")),
           "page": page, "exe": exe, "setup": setup}
    # описание выпуска необязательно и едет как есть: разбор и чистка — `noutati.parse_body`, как у описания GitHub
    notes = data.get("notes")
    if isinstance(notes, str) and len(notes) <= MAX_NOTES:
        rel["notes"] = notes
    return rel


def ask(server: str, channel: str, current: str, repo: str, timeout: float = TIMEOUT,
        agent: str = "DentPilot", extra: dict | None = None) -> tuple[str, dict]:
    """Один вопрос серверу. Возвращает (исход, проверенный выпуск или {}) и не бросает."""
    url = f"{server.rstrip('/')}{PATH}?" + urllib.parse.urlencode(
        {"channel": channel, "current": current})
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json",
                                                   "User-Agent": agent, **(extra or {})})
        with _opener.open(req, timeout=timeout) as r:
            if r.status == 204:
                return SAME, {}
            if r.status != 200:
                return OFFLINE, {}
            body = r.read(MAX_BODY + 1)
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError):
        return OFFLINE, {}
    if len(body) > MAX_BODY:
        return OFFLINE, {}
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        return OFFLINE, {}
    rel = check(data, repo, current)
    return (NEWER, rel) if rel else (OFFLINE, {})
