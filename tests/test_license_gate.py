"""Ворота записи в `readonly`: пишущие маршруты из карты экранов отказывают, кроме `READONLY_ALLOW`; тело пустое — 422 не опережает."""
import hashlib
import importlib.util
import json
import pathlib
import re
import shutil
import sys
import tempfile

from harness import BOT, ROOT, Client, Result, Server, _rmtree_settled

sys.path.insert(0, str(ROOT / "scripts"))
import screen_map  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "license"
CODE = "license_readonly"
KEY_ENV = {"DENTART_LICENSE_KEYS": str(FIX / "test-key.json")}


def _load(name: str, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


lst = _load("license_state", BOT / "app" / "core" / "license_state.py")


def _routes() -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(пишущие, читающие) как (метод, шаблон); неразобранные — громко."""
    rs, unresolved = screen_map.routes()
    assert not unresolved, unresolved
    write = sorted({(r["method"], r["path"]) for r in rs if r["method"] != "GET"})
    read = sorted({(r["method"], r["path"]) for r in rs if r["method"] == "GET"})
    return write, read


def _concrete(template: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", template)


def _refused(r) -> bool:
    if r.status == 423:
        try:
            return json.loads(r.body).get("code") == CODE
        except ValueError:
            return False
    return r.status == 303 and r.location == f"/admin?msg={CODE}"


def _send(c: Client, method: str, path: str):
    if path.startswith("/api/"):
        return c.post_json(path, {})
    return c.post(path)


def suite_matcher(res: Result) -> None:
    """Сопоставление шаблонов и честность белого списка."""
    for path, want in (("/api/patients/7/archive", True), ("/api/patients/7/archive/x", False),
                       ("/admin/login", True), ("/admin/login2", False),
                       ("/api/settings/users/ab-c/delete", True),
                       ("/api/settings/users//delete", False),
                       ("/api/patients/7/profile", False), ("/api/documents/12/open", True)):
        res.check(f"allowed({path})", lst.allowed(path), want)
    res.ok("ворота: POST под /api/ и /admin, не GET и не вне их",
           lst.gated("/api/x", "POST") and lst.gated("/admin", "DELETE")
           and not lst.gated("/api/x", "GET") and not lst.gated("/x", "POST"))
    write, _ = _routes()
    templates = {t for _, t in write}
    stale = sorted(t for t in lst.READONLY_ALLOW if t not in templates)
    res.check("в белом списке нет шаблона без маршрута", stale, [])
    res.ok("белый список — только под /admin и /api/",
           all(t.startswith(("/admin", "/api/")) for t in lst.READONLY_ALLOW))
    outside = sorted(t for _, t in write if not t.startswith(("/admin", "/api/")))
    # `/shell/notices/state` — дверь оболочки этого ПК под токеном запуска, не
    # человека: кладёт в память процесса, что Windows делает с уведомлением, и
    # картотеки не касается — замку лицензии там держать нечего. Поимённо, а
    # не всем `/shell/`: следующий пишущий маршрут обязан объясниться здесь же.
    res.check("пишущих маршрутов вне ворот нет, кроме двери оболочки", outside, ["/shell/notices/state"])


def suite_readonly(res: Result) -> None:
    """Просроченный файл: таблица по всем пишущим маршрутам, чтение открыто."""
    write, read = _routes()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_gate_ro_"))
    try:
        shutil.copy(FIX / "expired.json", d / "license.json")
        with Server(dir_=d, env=KEY_ENV) as s:
            res.ok("сервер в readonly", "license: state=readonly" in
                   s._log_path.read_text(encoding="utf-8", errors="replace"))
            c = Client(s.url).login()
            res.check("вход в readonly разрешён: журнал открывается", c.get("/admin").status, 200)
            for method, template in write:
                if not template.startswith(("/admin", "/api/")):
                    continue
                r = _send(c, method, _concrete(template))
                if template == "/api/auth/logout":
                    c = Client(s.url).login()   # разрешённый выход снял куку — вход заново
                if template in lst.READONLY_ALLOW:
                    res.ok(f"разрешён: {method} {template}", not _refused(r),
                           f"код {r.status}, location {r.location!r}")
                elif template.startswith("/api/"):
                    res.ok(f"отказ 423: {method} {template}",
                           r.status == 423 and _refused(r), f"код {r.status}")
                else:
                    res.ok(f"отказ 303: {method} {template}",
                           r.status == 303 and _refused(r),
                           f"код {r.status}, location {r.location!r}")
            r = c.post_json("/api/patients", {})
            body = json.loads(r.body)
            res.ok("JSON-отказ несёт текст для человека и tone err",
                   body.get("tone") == "err" and "regim de citire" in body.get("text", ""),
                   repr(body)[:160])
            page = c.get(f"/admin?msg={CODE}").body
            res.ok("страница показывает баннер отказа", "regim de citire" in page)
            for method, template in read:
                if "{" in template or not template.startswith("/api/"):
                    continue
                r = c.get(template)
                res.ok(f"чтение открыто: GET {template}", not _refused(r), f"код {r.status}")
            for method, template in read:
                if "{" in template or not template.startswith("/admin"):
                    continue
                res.ok(f"чтение открыто: GET {template}", not _refused(c.get(template)))
    finally:
        _rmtree_settled(d)
    _readonly_pin_door(res)
    _readonly_backup(res)


def _readonly_backup(res: Result) -> None:
    """Копии в readonly идут: папку выбрать и копию снять можно; восстановление картотеки закрыто."""
    d, out = (pathlib.Path(tempfile.mkdtemp(prefix=p)) for p in ("dp_gate_bkp_", "dp_gate_out_"))
    try:
        shutil.copy(FIX / "expired.json", d / "license.json")
        with Server(dir_=d, env={**KEY_ENV, "DENTART_ENV_FILE": str(d / "dental.env")}) as s:
            c = Client(s.url).login()
            r = c.post_json("/api/settings/backup/auto", {"folder": str(out), "password": "parola-lunga-10"})
            res.ok("readonly: папка копий сохранена", r.status == 200
                   and json.loads(r.body)["data"]["auto"]["folder"] == str(out), f"{r!r} {r.body[:200]}")
            r = c.post_json("/api/settings/backup/auto/run", {})
            res.ok("readonly: «Fă o copie acum» снимает копию, архив лежит в папке",
                   r.status == 200 and list(out.glob("*.zip")), f"{r!r} {r.body[:200]}")
            for step in ("stage", "confirm"):
                res.ok(f"readonly: восстановление ({step}) закрыто",
                       _refused(c.post_json(f"/api/settings/backup/restore/{step}", {})))
    finally:
        _rmtree_settled(d)
        _rmtree_settled(out)


def _readonly_pin_door(res: Result) -> None:
    """Смена человека `/api/auth/*` в readonly, ветка PIN-файла: табличный тест отказ 423 счёл бы законным."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_gate_pin_"))
    try:
        shutil.copy(FIX / "expired.json", d / "license.json")
        salt = "0123456789abcdef"
        (d / "auth.json").write_text(json.dumps(
            {"salt": salt, "hash": hashlib.sha256(f"{salt}:4321".encode()).hexdigest()}),
            encoding="utf-8")
        with Server(dir_=d, env={**KEY_ENV, "ADMIN_KEY": ""}) as s:
            res.ok("PIN-сервер в readonly", "license: state=readonly" in
                   s._log_path.read_text(encoding="utf-8", errors="replace"))
            c = Client(s.url)
            r = c.post_json("/api/auth/login", {"pin": "4321"})
            res.ok("readonly: JSON-вход по PIN пускает (200 с кукой), а не 423",
                   r.status == 200 and "admin_auth=" in r.header("Set-Cookie"),
                   f"{r!r} {r.body[:120]}")
            res.check("readonly: журнал открыт по куке JSON-входа", c.get("/admin").status, 200)
            r = c.post_json("/api/auth/logout", {})
            res.ok("readonly: JSON-выход снимает куку, а не 423", r.status == 200, f"{r!r}")
            res.ok("readonly: после выхода журнал закрыт", c.get("/admin").status == 303)
            c.post_json("/api/auth/login", {"pin": "4321"})
            res.ok("readonly: вошедший через JSON-дверь записи всё равно не получает",
                   _refused(c.post_json("/api/patients", {})))
    finally:
        _rmtree_settled(d)


def suite_active(res: Result) -> None:
    """Действующий файл: те же маршруты отказа лицензии не получают."""
    write, _ = _routes()
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_gate_ok_"))
    try:
        shutil.copy(FIX / "valid.json", d / "license.json")
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url).login()
            res.check("вход при действующем файле", c.get("/admin").status, 200)
            for method, template in write:
                if not template.startswith(("/admin", "/api/")):
                    continue
                r = _send(c, method, _concrete(template))
                if template == "/api/auth/logout":
                    c = Client(s.url).login()   # выход снял куку — вход заново
                res.ok(f"без отказа лицензии: {method} {template}", not _refused(r),
                       f"код {r.status}, location {r.location!r}")
    finally:
        _rmtree_settled(d)
