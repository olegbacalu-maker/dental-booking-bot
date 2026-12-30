"""Каркас тестов сервера лицензий — тот же приём, что tests/harness.py движка.

Сервер поднимается на свободном порту со своей временной базой, тестовым
ключом из tests/fixtures/license/ (тем же, что знают тесты движка), сухим
прогоном почты в папку и коротким pbkdf2 у администратора. Стандартная
библиотека плюс `app.auth` самого сервера для хеша — второй формулы хеша
здесь нет намеренно.
"""
from __future__ import annotations

import http.client
import http.cookiejar
import json
import os
import pathlib
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
CLOUD = ROOT / "cloud"
FIX = ROOT / "tests" / "fixtures" / "license"
ADMIN_USER, ADMIN_PASS = "oleg", "test-parola-123"

# Прайс прогона — ДО импорта app: config читает окружение при импорте, серверы наследуют os.environ.
# Числа заметно не настоящие (настоящих в репозитории нет); «вариант не продаётся» — пустым env набора.
os.environ.setdefault("DP_PRICE_BASIC", "310")
os.environ.setdefault("DP_PRICE_PLUS", "520")
os.environ.setdefault("DP_PRICE_PREMIUM", "730")
# опция «телефон сотрудника»: Premium нарочно дешевле ступени «до 5», иначе «доплата меньше нуля» не проверить
for _pair, _lei in (("BASIC_1", "60"), ("BASIC_5", "170"), ("PLUS_1", "70"), ("PLUS_5", "190"), ("PREMIUM_10", "150")):
    os.environ.setdefault(f"DP_PRICE_COPIE_{_pair}", _lei)

sys.path.insert(0, str(CLOUD))
from app.auth import make_hash  # noqa: E402

ADMIN_HASH = make_hash(ADMIN_PASS, iters=1000)


# Части прогона идут разом, поэтому номер бронируется, как в `tests/harness.py` движка: мьютекс с тем же
# именем — прогон движка рядом того же номера не возьмёт.
PORT_LO = 20000


def port_hi(dynamic: str) -> int:
    """Верх диапазона: динамический порт исходящее соединение займёт и между пробой и стартом. `dynamic` — `ip_local_port_range` Linux, пусто — Windows."""
    low = int(dynamic.split()[0]) if dynamic.strip() else 49152
    return min(47000, low) if low > PORT_LO else 47000


def dynamic_ports() -> str:
    try:
        return pathlib.Path("/proc/sys/net/ipv4/ip_local_port_range").read_text(encoding="ascii")
    except OSError:
        return ""


PORT_HI = port_hi(dynamic_ports())
_LEASES: dict[int, object] = {}
_port_next = secrets.randbelow(PORT_HI - PORT_LO)


def _lease(port: int):
    """Бронь номера на машине: дескриптор или None (держит другой процесс); умер владелец — бронь снята."""
    if os.name != "nt":
        return True
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k32.CreateMutexW(None, False, f"Local\\DentPilotTestPort-{port}")
    if h and ctypes.get_last_error() == 183:    # ERROR_ALREADY_EXISTS
        k32.CloseHandle(h)
        return None
    return h or None


def release_port(port: int) -> None:
    h = _LEASES.pop(port, None)
    if h is not None and os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32")
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle(h)


def _bind_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def free_port() -> int:
    """Свободный порт, забронированный за этим процессом до `release_port`; по кругу — погашенный не вернётся сразу."""
    global _port_next
    for _ in range(PORT_HI - PORT_LO):
        port, _port_next = PORT_LO + _port_next, (_port_next + 1) % (PORT_HI - PORT_LO)
        if port in _LEASES or (h := _lease(port)) is None:
            continue
        _LEASES[port] = h
        if _bind_free(port):
            return port
        release_port(port)
    raise RuntimeError(f"нет свободного порта в {PORT_LO}–{PORT_HI}")


def _health(port: int, deadline: float) -> bool:
    """Один опрос `/health` на старте; ответ дочитывается до конца — иначе RST и трейсбек 10054 в логе сервера."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        conn.connect()
        # принятый запрос через секунду не бросается: брошенный с ответом в пути — тот же обрыв
        conn.sock.settimeout(max(1.0, deadline - time.time()))
        conn.request("GET", "/health", headers={"Connection": "close"})
        r = conn.getresponse()
        r.read()
        return r.status < 400
    # не Exception: ошибка самого харнесса не должна выглядеть сервером, который 40 с не отвечает
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


class Server:
    def __init__(self, env: dict | None = None, log_level: str = "warning"):
        # `info` — только набору, который читает журнал доступа (маска секрета
        # уведомлений): у остальных строка на каждый запрос лишь раздувает лог
        self.log_level = log_level
        self.port = free_port()
        self.dir = pathlib.Path(tempfile.mkdtemp(prefix="dp_cloud_"))
        self.outbox = self.dir / "outbox"
        self.extra_env = env or {}
        self.env: dict = {}
        self.proc = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> "Server":
        env = dict(os.environ)
        env.update({"DP_CLOUD_DB": str(self.dir / "cloud.db"),
                    "DP_LICENSE_KEY": str(FIX / "test-key.json"),
                    "DP_ADMIN_USER": ADMIN_USER, "DP_ADMIN_HASH": ADMIN_HASH,
                    "DP_SECRET": "test-secret", "DP_MAIL_OUTBOX": str(self.outbox),
                    "DP_SMTP_HOST": ""})
        # Как run-windows.ps1: без UTF-8 режима вывод в лог на Windows идёт в cp1251 —
        # румынские ă/ț роняют печать, кириллица приходит тесту не в той кодировке.
        env["PYTHONUTF8"] = "1"
        env.update(self.extra_env)
        self.env = env      # то же окружение — для запуска задач как из cron
        self._log = (self.dir / "server.log").open("wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(self.port),
             "--log-level", self.log_level],
            cwd=str(CLOUD), env=env, stdout=self._log, stderr=subprocess.STDOUT)
        deadline = time.time() + 40
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("сервер упал при старте:\n" + self.log()[-2000:])
            if _health(self.port, deadline):
                return self
            time.sleep(0.2)                 # ещё не поднялся
        raise RuntimeError("сервер не ответил на /health за 40 секунд")

    def log(self) -> str:
        try:
            self._log.flush()
            return (self.dir / "server.log").read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def __exit__(self, *exc) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        release_port(self.port)
        self._log.close()
        for _ in range(10):
            try:
                shutil.rmtree(self.dir)
                break
            except OSError:
                time.sleep(0.3)


def _lower(headers) -> dict:
    """uvicorn шлёт имена заголовков строчными; тестам всё равно, в каком регистре."""
    return {k.lower(): v for k, v in headers.items()}


class Reply:
    def __init__(self, status: int, location: str, body: str, headers: dict):
        self.status, self.location, self.body, self.headers = status, location, body, headers


class _OneWrite(http.client.HTTPConnection):
    """Запрос до `MERGE_MAX` — одной записью (как в прогоне движка): отказ до чтения тела не рвёт тело, идущее вдогонку."""

    # С запасом меньше и сегмента петли, и одного чтения сервера (по 64 КБ): запрос не дробится ни там, ни там.
    MERGE_MAX = 32 * 1024

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pending = b""

    def send(self, data):
        # Подключение — сразу: отказ соединения остаётся внутри request(), и urllib заворачивает его в URLError.
        if self.sock is None:
            self.connect()
        data = bytes(data)
        if len(self._pending) + len(data) <= self.MERGE_MAX:
            self._pending += data
            return
        self._flush()
        super().send(data)

    def _flush(self):
        data, self._pending = self._pending, b""
        if data:
            super().send(data)

    def getresponse(self):
        self._flush()
        return super().getresponse()


class _OneWriteHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_OneWrite, req)


class Client:
    def __init__(self, base: str):
        self.base = base
        self.jar = http.cookiejar.CookieJar()

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **kw):
                return None

        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), _NoRedirect, _OneWriteHandler)

    def _do(self, path: str, data: bytes | None = None, headers: dict | None = None) -> Reply:
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        try:
            with self.opener.open(req, timeout=30) as r:
                return Reply(r.status, r.headers.get("Location", ""),
                             r.read().decode("utf-8", "replace"), _lower(r.headers))
        except urllib.error.HTTPError as e:
            return Reply(e.code, e.headers.get("Location", ""),
                         e.read().decode("utf-8", "replace"), _lower(e.headers))

    def get(self, path: str, headers: dict | None = None) -> Reply:
        return self._do(path, headers=headers)

    def post(self, path: str, headers: dict | None = None, **fields) -> Reply:
        return self._do(path, urllib.parse.urlencode(fields, doseq=True).encode(), headers)

    def post_raw(self, path: str, data: bytes, content_type: str = "application/json") -> Reply:
        """Тело как есть — так стучится провайдер (callback maib), не форма админки."""
        return self._do(path, data, {"Content-Type": content_type})

    def head_only(self, path: str, content_type: str, length: int = 400_000) -> Reply:
        """POST без тела при объявленной длине: ответ пришёл — тела сервер не ждал. Для тела крупнее `_OneWrite.MERGE_MAX`."""
        conn = http.client.HTTPConnection(self.base.removeprefix("http://"), timeout=30)
        try:
            conn.putrequest("POST", path)
            for name, value in (("Content-Type", content_type), ("Content-Length", str(length)), ("Connection", "close")):
                conn.putheader(name, value)
            conn.endheaders()
            r = conn.getresponse()
            return Reply(r.status, r.getheader("Location", ""), r.read().decode("utf-8", "replace"), _lower(r.headers))
        finally:
            conn.close()

    def login(self, user: str = ADMIN_USER, password: str = ADMIN_PASS) -> "Client":
        self.post("/admin/login", user=user, password=password)
        return self


class Result:
    def __init__(self):
        self.passed: list[str] = []
        self.failed: list[tuple[str, str]] = []

    def check(self, label: str, got, want) -> bool:
        if got == want:
            self.passed.append(label)
            return True
        self.failed.append((label, f"получено {got!r}, ожидалось {want!r}"))
        return False

    def ok(self, label: str, condition: bool, detail: str = "") -> bool:
        if condition:
            self.passed.append(label)
            return True
        self.failed.append((label, detail or "условие не выполнено"))
        return False


def run(suites: list, report: str | None = None) -> int:
    """Код выхода; `report` — путь JSON-отчёта той же формы, что у движка: по нему части сводит `scripts/dev.py`."""
    res = Result()
    t0 = time.time()
    rows = []
    for name, fn in suites:
        print(f"\n=== {name} ===")
        before, red, t_suite = len(res.passed) + len(res.failed), len(res.failed), time.time()
        try:
            fn(res)
        except Exception as e:  # noqa: BLE001 — падение набора не должно съесть отчёт
            tb = traceback.extract_tb(e.__traceback__)
            where = f" — {pathlib.Path(tb[-1].filename).name}:{tb[-1].lineno}" if tb else ""
            res.failed.append((f"{name}: набор упал", repr(e) + where))
        rows.append({"name": name, "checks": len(res.passed) + len(res.failed) - before,
                     "secs": round(time.time() - t_suite, 1), "red": len(res.failed) - red})
        print(f"    проверок: {rows[-1]['checks']} · {rows[-1]['secs']} с")
    print("\n" + "=" * 60)
    for label, why in res.failed:
        print(f"  ✗ {label}: {why}")
    total = len(res.passed) + len(res.failed)
    print(f"\n{len(res.passed)}/{total} прошло за {time.time() - t0:.1f} с")
    if report:
        pathlib.Path(report).write_text(json.dumps(
            {"passed": len(res.passed), "total": total, "secs": round(time.time() - t0, 1),
             "failed": res.failed, "suites": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if res.failed else 0


def unb64u(s: str) -> bytes:
    import base64
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def load_by_path(name: str, path: pathlib.Path):
    """Модуль движка без импортов проекта — как tests/test_license_verify.py."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def cid_from(location: str) -> str:
    return location.split("/admin/clinics/", 1)[1].split("?", 1)[0]


def read_json(reply: Reply) -> dict:
    return json.loads(reply.body)
