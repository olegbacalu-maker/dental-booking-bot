r"""Рутина разработки одной командой. Звать через `dev.ps1` из корня `app`.

    .\dev test [-j N] [фильтр]  прогон частями разом (-j 1 — по очереди; фильтр —
                          кусок имени набора); --retry-failed — один повтор упавших
    .\dev mutate [-j N]   проверка сторожей test_structure на слом, частями разом
                          (-j 1 — по очереди)
    .\dev cloud [-j N] [фильтр]  прогон облака частями разом, его окружением (cloud\.venv)
    .\dev cloud-mutate [-j N]  мутационные пары облака, частями разом
    .\dev up [порт]       песочница из исходников на своей базе (по умолчанию 8099)
    .\dev check           готов ли к релизу: дерево, пуш, версия, тег
    .\dev bench [фильтр]  стенды в живом Edge: переходы, сдвиги, ожидание, F5, монтаж, права,
                          карточка визита; --lanes — spa_shift рядом с лёгкими, --logs папка
    .\dev vitest [арг]    vitest клиента, --maxWorkers=4; без фильтра — под замком
    .\dev motion [арг]    motion_check с аргументами стенда; --clock ЧЧ:ММ — поддельный час;
                          --together [папка] — днём (--day, по умолчанию 11:40; now — настоящий
                          час), вечером и стили разом, как на посадке
    .\dev comments [осн]  комментарии добавленных строк с основания (origin/main):
                          знаки, имена, даты, коды этапов, многословие (комментарий подряд
                          длиннее 2 строк, docstring длиннее 1, комментариев больше 20 %
                          добавленных строк файла от 20 строк); код 1 — есть находки;
                          --all [путь…] — по всем строкам, таблица по модулям (--files — список)
    .\dev licenses        тексты лицензий всего чужого, что едет клинике: собрать заново то, что сменилось
                          (пакет, шрифт, версия Rust или Inno); --force — всё. Сборка зовёт это сама
    .\dev same [осн | A..B] только ли проза изменилась: Python — дерево без docstring'ов,
                          TS — токены TypeScript, CSS/Rust/JS/PS1 — текст без комментариев;
                          код 1 — тронут код (ветки cmt/… land сверяет сам и стенды пропускает)
    .\dev port [имя]      свободный порт песочницы (8100–8199) за этим именем; --edge —
                          порт отладки Edge (9400–9499); --free <порт|имя>; --list
    .\dev wt add <имя> <ветка> [от] | rm <имя> | ls
                          worktree sandbox\<имя>\wt с junction'ами окружений
    .\dev land <ветка>…   свести ветки в land/<имя> (sandbox\land-<имя>\wt) и прогнать
                          ворота по порядку под замком, между шагами пропуская ждущих;
                          таблица — там же, report.md;
                          --resume [--from шаг], --again, --skip a,b, --name N;
                          -j N — частей у мутаций и прогонов (программа и облако);
                          --keep-going — после красного шага гнать остальные; --again --affected —
                          после починки в ветке повторить только задетое (строка «повтор задетого»);
                          --no-stands "причина" — без стендов экрана, если правка их не задевает;
                          стенды и мутация — по тронутому, bench — дорожками; --full — весь набор
    .\dev full           весь набор перед сборкой: мутация целиком, движение разом, bench дорожками —
                          только части, которых нет в отметке коммита (посадка пишет туда
                          пройденные целиком); без всех частей Build-Installer не собирает;
                          --verify [коммит] — все ли части есть (код 0 / 1)
    .\dev ci [коммит]     прогоны CI коммита (по умолчанию origin/main) и итог, без перезапуска
    .\dev heavy <команда> любая команда под замком тяжёлых прогонов (пробник, свой стенд);
                          лёгкий стенд (`LIGHT_STANDS`) пускает рядом ещё один лёгкий; стенд экрана
                          сверяет бандл и свои условия (`--ready`) до очереди, отказ — сразу
                          --alone — замер: коротким (`quick`) рядом с ним нельзя
    .\dev quick <команда> короткое (до 3 минут, один процесс, без Edge) без очереди тяжёлых: до трёх на машину,
                          по одному на рабочую копию, пониженным приоритетом; при посадке, стендах, полном
                          наборе, сборке и замере ждёт
    .\dev memory          сколько памяти грузится в КАЖДУЮ сессию и не пора ли резать
    .\dev ci-mutate [база] (для CI) гнать ли мутацию: тронуты ли сторожа с базы

Тяжёлые (test без фильтра или с мутацией, mutate, bench, vitest целиком, motion)
ждут друг друга через замок машины по очереди и раз в минуту пишут, кого ждут;
--no-wait — не ждать, а отказать кодом 3 (занято или уже есть очередь).
test <фильтр> --no-mutate — свой набор без мутации.

Зачем скрипт, если команды и так известны. Инструкция «в такой ситуации запусти
это, в такой другое» — спецификация программы, а не документ для человека:
про изменённый `test_structure.py` знает git, а не память. Здесь эти правила
исполняются, а не запоминаются.

Логика в Python, а не в .ps1, намеренно: в PowerShell 5.1 stderr нативной
команды становится ошибкой (при `$ErrorActionPreference = "Stop"` —
терминирующей), нет оператора `&&`, а `$_` внутри `-Command "…"` съедается
внешней оболочкой. Каждая из трёх грабель записана в CLAUDE.md, и все три
обходятся тем, что `git` зовётся из Python.

Только стандартная библиотека — как и тесты.
"""
import ast
import bisect
import collections
import contextlib
import errno
import io
import os
import pathlib
import re
import shutil
import subprocess
import sys
import threading
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]      # …\app
BOT = ROOT / "bot"
PYTHON = ROOT / ".venv-desktop" / "Scripts" / "python.exe"
TESTS = ROOT / "tests"
VERSION_PY = BOT / "app" / "version.py"

# порт установленной программы: `up` гасит занявшего порт, а на 8088 — клиника с настоящей картотекой
INSTALLED_PORT = 8088

OK, NO = "  [ок]  ", "  [!!]  "


def say(good: bool, text: str) -> bool:
    print((OK if good else NO) + text)
    return good


def git(*args: str) -> str:
    """git без ловушек PowerShell: stderr не превращается в исключение."""
    # только хвостовые переводы строк: у `status --porcelain` строка начинается пробелом статуса (« M»),
    # и strip сдвинул бы разрез имени файла — подхват мутации молчал бы
    return (git_run(*args).stdout or "").rstrip("\n")


def git_run(*args: str, cwd: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    """git с кодом возврата — там, где отказ git значит другое, чем пустой ответ."""
    return subprocess.run(["git", *args], cwd=str(cwd or ROOT), capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def temp_dir() -> pathlib.Path:
    """Временное запусков dev — `sandbox\\temp` у главного репозитория: на C нет места, внутри `check` увидел бы грязь."""
    if os.environ.get("DP_TEMP"):
        return pathlib.Path(os.environ["DP_TEMP"])
    return _main_parent() / "sandbox" / "temp"


def sandbox_dir() -> pathlib.Path:
    """Песочница `up` — `sandbox\\dev-up` у главного репозитория: в %LOCALAPPDATA% MSIX развёл бы базы окна и сессии."""
    if os.environ.get("DP_SANDBOX"):
        return pathlib.Path(os.environ["DP_SANDBOX"])
    return _main_parent() / "sandbox" / "dev-up"


def _main_parent() -> pathlib.Path:
    """Папка ГЛАВНОГО репозитория (`D:\\DentProject`) — и из worktree тоже: у
    него свой корень, но общий `.git`."""
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    return (pathlib.Path(common).parent if common else ROOT).parent


def child_env(env: dict | None = None, tmp: pathlib.Path | None = None) -> dict:
    """Окружение ребёнка: TEMP/TMP/TMPDIR — в `temp_dir()`; дальше харнесс сам ведёт детей в папку прогона."""
    out = dict(env or os.environ)
    tmp = tmp or temp_dir()
    tmp.mkdir(parents=True, exist_ok=True)
    for key in ("TEMP", "TMP", "TMPDIR"):
        out[key] = str(tmp)
    return out


def run(cmd: list, cwd: pathlib.Path = ROOT, env: dict | None = None, tmp: pathlib.Path | None = None) -> int:
    print(f"$ {' '.join(str(c) for c in cmd)}\n", flush=True)
    return subprocess.run([str(c) for c in cmd], cwd=str(cwd),
                          env=child_env(env, tmp)).returncode


def _pop_flag(argv: list, flag: str) -> tuple[bool, list]:
    """(был ли флаг, аргументы без него)."""
    rest = [a for a in argv if str(a) != flag]
    return len(rest) != len(argv), rest


def _pop_opt(argv: list, opt: str) -> tuple[str | None, list]:
    """Значение `opt X` / `opt=X` и аргументы без него."""
    rest, val, i = [], None, 0
    while i < len(argv):
        a = str(argv[i])
        if a == opt and i + 1 < len(argv):
            val, i = str(argv[i + 1]), i + 2
            continue
        if a.startswith(opt + "="):
            val = a.split("=", 1)[1]
        else:
            rest.append(a)
        i += 1
    return val, rest


# ---------- замок тяжёлых прогонов ----------
#
# Полный прогон, мутация, vitest целиком и стенды в Edge занимают все ядра, и два
# таких разом дают ложное красное: таймауты подписи PDF, 5 с vitest в тяжёлых
# 3D-сценах, сбитые замеры движения. Сессии одной машины ждут друг друга сами.
# Замок — именованный мьютекс Windows: умер держатель — мьютекс отдаётся
# следующему (WAIT_ABANDONED), и убирать руками нечего. Файл `heavy.json` рядом —
# только подпись «кто держит» для ждущих: замком он не служит, и протухший файл
# ничего не держит.

LOCK_TICK = 60       # раз в столько секунд ждущий говорит, кого ждёт
BUSY = 3             # код `--no-wait`: занято, а не сломано
PLACE_STALE = 60     # место, которое столько секунд не подтверждали, очередь не держит


def locks_dir() -> pathlib.Path:
    """Папка замков и реестра портов — одна на все worktree машины. `DP_LOCKS`
    перевешивает: наборы прогона берут свою, иначе ждали бы живой прогон соседа.
    Имя мьютекса выводится из этой папки, так что своя папка — и свой замок."""
    if os.environ.get("DP_LOCKS"):
        return pathlib.Path(os.environ["DP_LOCKS"])
    return _main_parent() / "sandbox" / "locks"


class _Mutex:
    """Именованный мьютекс на машину; не на Windows — flock файла (там dev.py
    зовёт только CI, и соседей у него нет)."""

    def __init__(self, kind: str):
        import hashlib
        d = locks_dir()
        d.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha1(str(d.resolve()).lower().encode("utf-8")).hexdigest()[:12]
        self.name = f"Local\\DentPilot{kind}-{key}"
        self._h = self._fd = None
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateMutexW.restype = wintypes.HANDLE
            k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            k.WaitForSingleObject.restype = wintypes.DWORD
            k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            k.ReleaseMutex.argtypes = [wintypes.HANDLE]
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            self._k = k
            self._h = k.CreateMutexW(None, False, self.name)
            if not self._h:
                raise OSError(ctypes.get_last_error(), f"мьютекс {self.name} не завёлся")
        else:
            self._path = d / f"{kind}.flock"

    def acquire(self, timeout: float) -> str | None:
        """'ok', 'abandoned' (прошлый держатель умер, не отпустив) или None — занято."""
        if self._h is not None:
            rc = self._k.WaitForSingleObject(self._h, int(timeout * 1000))
            if rc == 0xFFFFFFFF:
                raise OSError(f"ожидание мьютекса {self.name} не удалось")
            return {0: "ok", 0x80: "abandoned"}.get(rc)
        import fcntl
        if self._fd is None:
            self._fd = open(self._path, "a")
        end = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return "ok"
            except OSError:
                if time.monotonic() >= end:
                    return None
                time.sleep(0.2)

    def release(self) -> None:
        if self._h is not None:
            self._k.ReleaseMutex(self._h)
        elif self._fd is not None:
            import fcntl
            fcntl.flock(self._fd, fcntl.LOCK_UN)

    def close(self) -> None:
        if self._h is not None:
            self._k.CloseHandle(self._h)
            self._h = None
        if self._fd is not None:
            self._fd.close()
            self._fd = None

    def openers(self) -> int | None:
        """Сколько описателей мьютекса открыто на машине; None — система не сказала."""
        if self._h is None:
            return None
        import ctypes
        from ctypes import wintypes
        ask = ctypes.WinDLL("ntdll").NtQueryObject
        ask.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p]
        said = (wintypes.ULONG * 14)()         # PUBLIC_OBJECT_BASIC_INFORMATION: права, доступ, описатели, ссылки
        return said[2] if ask(self._h, 0, said, ctypes.sizeof(said), None) == 0 else None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.OpenProcess(0x00100000 | 0x1000, False, pid)   # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5                # ERROR_ACCESS_DENIED: жив, но чужой
    try:
        return k.WaitForSingleObject(h, 0) == 0x102        # WAIT_TIMEOUT: ещё не завершился
    finally:
        k.CloseHandle(h)


def _who() -> str:
    """Как держателя узнает соседняя сессия: имя папки `sandbox\\<имя>\\wt`, иначе путь.
    `DP_SESSION` перевешивает."""
    if os.environ.get("DP_SESSION"):
        return os.environ["DP_SESSION"]
    p = ROOT.resolve()
    if p.name == "wt" and p.parent.parent.name == "sandbox":
        return p.parent.name
    return str(p)


def _sign_file(kind: str = "Heavy") -> pathlib.Path:
    return locks_dir() / f"{kind.lower()}.json"


def _read_sign(path: pathlib.Path) -> dict | None:
    import json
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _insist(do, secs: float = 2.0) -> None:
    """Повторять, пока файл замка открыт у соседа на чтение: Windows его тогда ни заменит, ни удалит."""
    end = time.monotonic() + secs
    while True:
        try:
            return do()
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(0.01)


def _write_sign(path: pathlib.Path, what: str, **more) -> None:
    _put_sign(path, {"pid": os.getpid(), "who": _who(), "cwd": str(ROOT), "what": what,
                     "since": time.strftime("%H:%M %d.%m"), "t": time.time(), **more})


def _put_sign(path: pathlib.Path, sign: dict) -> None:
    import json
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(sign, ensure_ascii=False), encoding="utf-8")
    _insist(lambda: os.replace(tmp, path))


def heavy_holder(kind: str = "Heavy") -> dict | None:
    return _read_sign(_sign_file(kind))


def _beside() -> dict | None:
    """Кто сейчас на втором месте лёгких стендов. Ушедший подпись не снимает: по ней первый узнаёт, с кем шёл."""
    info = heavy_holder("Beside")
    return info if info and not info.get("left") and _pid_alive(int(info.get("pid") or 0)) else None


def holder_text(info: dict | None) -> str:
    if not info:
        return "держатель не подписался"
    pid = int(info.get("pid") or 0)
    dead = "" if _pid_alive(pid) else " — процесс уже умер, замок снимется сам"
    return (f"{info.get('who')} ({info.get('cwd')}) — `.\\dev {info.get('what')}` "
            f"с {info.get('since')}, PID {pid}{dead}")


class _Place:
    """Место ждущего в очереди замка: порядок — в имени файла, подтверждение — время файла."""

    def __init__(self, kind: str, what: str):
        self._what = what
        box = _queue_dir(kind)
        box.mkdir(parents=True, exist_ok=True)
        self.path = box / f"{time.time_ns():020d}-{os.getpid()}.json"
        _write_sign(self.path, what)

    def confirm(self) -> None:
        try:
            os.utime(self.path)
        except FileNotFoundError:
            _write_sign(self.path, self._what)
        except OSError:
            pass

    def leave(self) -> None:
        with contextlib.suppress(OSError):
            _insist(lambda: self.path.unlink(missing_ok=True))


def _queue_dir(kind: str) -> pathlib.Path:
    return locks_dir() / f"queue-{kind.lower()}"


def lock_queue(kind: str = "Heavy") -> list[pathlib.Path]:
    """Места живых ждущих по порядку; место умершего убирается, зависшего — пропускается."""
    alive = []
    for p in sorted(_queue_dir(kind).glob("*-*.json")):
        pid = p.stem.rsplit("-", 1)[1]
        try:
            if not pid.isdigit() or not _pid_alive(int(pid)):
                p.unlink(missing_ok=True)
            elif time.time() - p.stat().st_mtime <= PLACE_STALE:
                alive.append(p)
        except OSError:
            continue
    return alive


def _place_text(p: pathlib.Path) -> str:
    info = _read_sign(p) or {}
    return f"{info.get('who', '?')} — `.\\dev {info.get('what', '?')}` с {info.get('since', '?')}"


class _Got:
    """Взятый мьютекс: сколько секунд ждали, чьи прогоны за это время прошли и кто (`mate`) шёл рядом."""

    def __init__(self, mutex: "_Mutex", kind: str, waited: float, passed: list, mate: dict | None = None):
        self._m, self._kind = mutex, kind
        self.waited, self.passed, self.mate = waited, passed, mate

    def release(self) -> None:
        info = heavy_holder(self._kind)
        if info and info.get("pid") == os.getpid():
            with contextlib.suppress(OSError):
                self._unsign()
        self._m.release()
        self._m.close()

    def _unsign(self) -> None:
        _insist(lambda: _sign_file(self._kind).unlink(missing_ok=True))


class _Heavy(_Got):
    def __init__(self, got: _Got, prev_env: str | None):
        super().__init__(got._m, got._kind, got.waited, got.passed, got.mate)
        self._prev = prev_env

    def release(self) -> None:
        global _HELD
        super().release()
        _HELD = None
        if self._prev is None:
            os.environ.pop("DP_HEAVY_HELD", None)
        else:
            os.environ["DP_HEAVY_HELD"] = self._prev


class _Light(_Heavy):
    """Замок у лёгкого стенда: рядом пускают второй лёгкий, и отдать замок раньше, чем тот уйдёт, нельзя."""

    def release(self) -> None:
        seat = _Mutex("Beside")
        try:
            self._see_off(seat)
        finally:
            super().release()
            seat.release()
            seat.close()

    def _see_off(self, seat: _Mutex) -> None:
        mine, said = heavy_holder() or {}, None
        with contextlib.suppress(OSError):
            _put_sign(_sign_file(), {**mine, "closed": True})
        while not seat.acquire(1.0):
            if said is None or time.monotonic() - said >= LOCK_TICK:
                print(f"Свой стенд закончен; замок отдам, когда закончит сосед: {holder_text(_beside())}", flush=True)
                said = time.monotonic()
        last = heavy_holder("Beside") or {}
        self.mate = last if last.get("owner") == mine.get("t") else None


class _Second(_Heavy):
    """Второе место: замок держит лёгкий стенд соседа (`mate`), он и ждёт, пока этот уйдёт."""

    def _unsign(self) -> None:
        _put_sign(_sign_file(self._kind), {**(heavy_holder(self._kind) or {}), "left": True})


class _Nested:
    """Замок уже у этого процесса или у родителя: `test` зовёт мутацию, `land` — ворота."""
    waited, passed, mate = 0.0, (), None

    def release(self) -> None:
        pass


_HELD: _Heavy | None = None
_LOCK_SAYS = {
    "Heavy": ("Тяжёлый прогон уже идёт", "Жду замок тяжёлых прогонов",
              "Прошлый держатель замка умер, не отпустив его, — замок снят сам."),
    "Land": ("Посадка уже идёт", "Жду, пока закончится другая посадка",
             "Прошлая посадка умерла, не закончив, — её место свободно."),
}


# Порядка мьютекс не обещает: отпустивший взял бы его снова первым. Поэтому к нему
# подходят по местам, а не наперегонки.
def _take(kind: str, what: str, wait: bool, tick: float, patience: float | None, light: bool = False) -> _Got | None:
    """Взять мьютекс в свою очередь: пока впереди есть живые места, к нему не подходить."""
    busy, waiting, died = _LOCK_SAYS[kind]
    m, seat = _Mutex(kind), _Mutex("Beside") if kind == "Heavy" else None
    place = _Place(kind, what) if wait else None
    t0, said, passed, got, kept = time.monotonic(), None, {}, None, None
    try:
        while True:
            ahead = [p for p in lock_queue(kind) if place is None or p.name < place.path.name]
            info, second = heavy_holder(kind), _beside() if seat else None
            for went in (info, second):
                if went and _pid_alive(int(went.get("pid") or 0)):
                    passed[(went.get("pid"), went.get("t"))] = went
            if light and not ahead and _sits_beside(m, seat, info):
                _write_sign(_sign_file("Beside"), what, owner=info["t"])
                kept = seat
                return _Got(seat, "Beside", time.monotonic() - t0, list(passed.values()), info)
            got = got or (None if ahead else m.acquire(1.0 if wait else 0))
            # сосед держателя, убитого посреди стенда, ещё идёт — его ждут уже с замком в руках
            if got and (seat is None or seat.acquire(1.0 if wait else 0)):
                break
            now = time.monotonic()
            who = holder_text(info) if info or not ahead else "замок переходит следующему"
            if second:
                who += f"; рядом {holder_text(second)}"
            if ahead:
                who += f". В очереди впереди {len(ahead)}: {'; '.join(_place_text(p) for p in ahead)}"
            if not wait or (patience is not None and now - t0 >= patience):
                print(f"{busy}: {who}." + (" С --no-wait не жду." if not wait else ""), flush=True)
                return None
            if said is None or now - said >= tick:
                print(f"{waiting} ({int((now - t0) // 60)} мин): {who}", flush=True)
                said = now
            if ahead:
                time.sleep(0.5)
            place.confirm()
        # Мьютекс без единого открытого описателя Windows уничтожает, и тогда смерть
        # держателя видна не по WAIT_ABANDONED, а только по его оставшейся подписи.
        old = heavy_holder(kind)
        if got == "abandoned" or (old and old.get("pid") != os.getpid()
                                  and not _pid_alive(int(old.get("pid") or 0))):
            print(died)
        _write_sign(_sign_file(kind), what, **({"light": True} if light else {}))
        kept = m
    finally:
        # место — раньше описателя: `_sits_beside` узнаёт ждущего без места по лишнему описателю
        if place:
            place.leave()
        for x in (seat, m):
            if x and x is not kept:
                x.release()
                x.close()
    return _Got(m, kind, time.monotonic() - t0, list(passed.values()))


def _sits_beside(m: _Mutex, seat: _Mutex, info: dict | None) -> bool:
    """Сесть вторым к лёгкому стенду `info`. Ждёт кто-то без места в очереди (старый dev.py) — нельзя: обошли бы его."""
    if not info or not info.get("light") or not _pid_alive(int(info.get("pid") or 0)) or not seat.acquire(0):
        return False
    now = heavy_holder() or {}
    known = {int(info["pid"]), os.getpid(), *(int(p.stem.rsplit("-", 1)[1]) for p in lock_queue())}
    if now.get("t") == info["t"] and not now.get("closed") and m.openers() == len(known):
        return True
    seat.release()
    return False


def _heavy_is_ours() -> bool:
    """Замок держит этот процесс или его родитель (`DP_HEAVY_HELD` + подпись замка)."""
    if _HELD is not None:
        return True
    held = os.environ.get("DP_HEAVY_HELD")
    return bool(held and held.isdigit() and _pid_alive(int(held))
                and any(info and str(info.get("pid")) == held for info in (heavy_holder(), _beside())))


def take_heavy(what: str, wait: bool = True, tick: float = LOCK_TICK,
               patience: float | None = None, light: bool = False):
    """Взять замок тяжёлых прогонов (`light` — место лёгкого стенда): держатель с `release()` или None — занято."""
    global _HELD
    # Ребёнок держателя второй раз не ждёт — иначе ждал бы сам себя.
    if _heavy_is_ours():
        return _Nested()
    got = _take("Heavy", what, wait, tick, patience, light)
    if got is None:
        return None
    _HELD = (_Second if got.mate else _Light if light else _Heavy)(got, os.environ.get("DP_HEAVY_HELD"))
    os.environ["DP_HEAVY_HELD"] = str(os.getpid())
    return _HELD


def pass_heavy(lock, what: str, tick: float = LOCK_TICK):
    """Пропустить вперёд тех, кто уже ждёт: отпустить замок и взять его снова с конца очереди."""
    if isinstance(lock, _Nested):
        return lock
    lock.release()
    return take_heavy(what, tick=tick)


def take_landing(what: str, wait: bool = True, tick: float = LOCK_TICK):
    """Посадки идут по одной: замок прогонов посадка между шагами отпускает, и вторая вклинилась бы."""
    return _Nested() if _heavy_is_ours() else _take("Land", what, wait, tick, None)


def heavy_run(what: str, wait: bool, fn, alone: bool = False) -> int:
    """`fn()` под замком тяжёлых прогонов; занято при `--no-wait` — код BUSY; `alone` — и коротким рядом нельзя."""
    lock = take_heavy(what, wait)
    if lock is None:
        return BUSY
    if alone and not isinstance(lock, _Nested):
        _put_sign(_sign_file(), {**(heavy_holder() or {}), "alone": True})
    try:
        if alone:
            _wait_quick()
        return fn()
    finally:
        lock.release()


# ---------- короткие прогоны ----------

QUICK_SEATS = 3
QUICK_SECS = 180     # дольше — уже тяжёлый прогон, и место ему у `heavy`
# при ком короткое ждёт: стенды и замеры меряют время, а красное посадки и сборки стоит повтора целиком
QUICK_WAITS = re.compile(r"(heavy\b.*\bdev(\.py|\.ps1)?\s+)?(land|full|bench|motion)\b"
                         r"|heavy\b.*\b(Build-(Installer|Engine)|motion_check)", re.IGNORECASE)


def quick_blocker() -> dict | None:
    """Держатель замка, рядом с которым короткое не начинают; None — можно."""
    info = heavy_holder()
    if not info or not _pid_alive(int(info.get("pid") or 0)):
        return None
    return info if info.get("alone") or QUICK_WAITS.match(str(info.get("what") or "")) else None


def _quick_is_ours() -> bool:
    held = os.environ.get("DP_QUICK_HELD", "")
    return held.isdigit() and _pid_alive(int(held))


def _wait_quick() -> None:
    """Дождаться ухода коротких, севших до подписи замера: новых она уже не пускает."""
    if _quick_is_ours():
        return              # своё же место: ждал бы сам себя
    for kind in (f"Quick{k}" for k in range(1, QUICK_SEATS + 1)):
        seat = _Mutex(kind)
        try:
            while not seat.acquire(LOCK_TICK):
                print(f"Замер ждёт, когда уйдёт короткий прогон: {holder_text(heavy_holder(kind))}", flush=True)
            seat.release()
        finally:
            seat.close()


class _Quick:
    """Место короткого прогона: мьютекс рабочей копии и один из `QUICK_SEATS` мьютексов машины."""

    def __init__(self, tree: _Mutex, seat: _Mutex, kind: str):
        self._mutexes, self.kind = (seat, tree), kind
        os.environ["DP_QUICK_HELD"] = str(os.getpid())

    def release(self) -> None:
        os.environ.pop("DP_QUICK_HELD", None)
        with contextlib.suppress(OSError):
            _insist(lambda: _sign_file(self.kind).unlink(missing_ok=True))
        for m in self._mutexes:
            m.release()
            m.close()


def take_quick(what: str, wait: bool = True, tick: float = LOCK_TICK, patience: float | None = None):
    """Место короткого прогона или None — занято."""
    if _heavy_is_ours() or _quick_is_ours():
        return _Nested()
    import hashlib
    # сперва своя копия, потом очередь: второй прогон той же копии не задерживал бы в ней чужие
    tree = _Mutex("QuickTree" + hashlib.sha1(str(ROOT.resolve()).lower().encode("utf-8")).hexdigest()[:8])
    kinds = [f"Quick{k}" for k in range(1, QUICK_SEATS + 1)]
    seats = {kind: _Mutex(kind) for kind in kinds}
    t0, said, place, mine, took = time.monotonic(), None, None, None, None
    try:
        while True:
            mine = mine or tree.acquire(0)
            if mine and wait and place is None:
                place = _Place("Quick", what)
            blocker = quick_blocker()
            first = not [p for p in lock_queue("Quick") if place is None or p.name < place.path.name]
            if mine and first and not blocker:
                took = next((kind for kind in kinds if seats[kind].acquire(0)), None)
            if took:
                break
            busy = [i for i in map(heavy_holder, kinds) if i and _pid_alive(int(i.get("pid") or 0))]
            why = (f"рядом с этим прогоном короткие не идут: {holder_text(blocker)}" if blocker else
                   f"места заняты: {'; '.join(map(holder_text, busy)) or 'в очереди есть кто-то раньше'}" if mine else
                   "в этой рабочей копии уже идёт короткий прогон")
            now = time.monotonic()
            if not wait or (patience is not None and now - t0 >= patience):
                print(f"Короткому прогону места нет — {why}.", flush=True)
                return None
            if said is None or now - said >= tick:
                print(f"Жду место короткого прогона ({int((now - t0) // 60)} мин) — {why}", flush=True)
                said = now
            if place:
                place.confirm()
            time.sleep(0.5)
        _write_sign(_sign_file(took), what)
        return _Quick(tree, seats[took], took)
    finally:
        if place:
            place.leave()
        for kind, m in seats.items():
            if kind != took:
                m.close()
        if not took:
            if mine:
                tree.release()
            tree.close()


def cmd_quick(argv: list) -> int:
    """`quick [--no-wait] <команда…>` — короткий прогон (один процесс, до 3 минут, без Edge) без замка тяжёлых."""
    nowait = bool(argv) and argv[0] == "--no-wait"
    argv = argv[1:] if nowait else argv
    if not argv:
        print(cmd_quick.__doc__)
        return 2
    seat = take_quick(" ".join(["quick", *map(str, argv)]), not nowait)
    if seat is None:
        return BUSY
    t0 = time.monotonic()
    try:
        print(f"$ {' '.join(map(str, argv))}\n", flush=True)
        # BELOW_NORMAL наследуют и дети: без своего класса ребёнок берёт класс родителя, если тот ниже обычного
        p = subprocess.Popen([str(c) for c in argv], cwd=str(pathlib.Path.cwd()), env=child_env(),
                             creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        try:
            return p.wait(QUICK_SECS)
        except subprocess.TimeoutExpired:
            print(f"\nКороткий прогон идёт дольше {QUICK_SECS / 60:g} мин и держит место: "
                  f"в следующий раз — .\\dev heavy <команда>\n", flush=True)
            return p.wait()
        finally:
            if time.monotonic() - t0 > QUICK_SECS:
                print(f"\nШёл {(time.monotonic() - t0) / 60:.1f} мин — это тяжёлый прогон, ему место под .\\dev heavy")
    finally:
        seat.release()


# ---------- test ----------

# Сторожа: тронут любой из них — мутация обязательна. Правило ОДНО на две
# двери: `test` здесь и работа CI «Мутация сторожей» (`ci-mutate`).
GUARD_FILES = ("test_structure.py", "mutate.py")

# С чем `test` сравнивает коммиты. Без fetch: прогон не ходит в сеть, а
# локальная ссылка — то, что уже ушло на CI и что CI ещё увидит своей разницей.
TEST_BASE = "origin/main"


def guards_in(paths) -> list[str]:
    """Пути сторожей среди `paths` (как их пишет git: от корня `app`)."""
    return [f for f in paths
            if f.replace("\\", "/").startswith("tests/")
            and pathlib.Path(f).name in GUARD_FILES]


def tree_paths() -> list[str]:
    """Пути рабочего дерева, отличные от HEAD: правка, индекс, неотслеживаемые.

    `-z` — без него переименование приходит строкой «старый -> новый», а
    необычный путь — в кавычках; `--untracked-files=all` — иначе новая папка
    приходит одной строкой, без своих файлов."""
    items = (git_run("status", "--porcelain", "-z", "--untracked-files=all").stdout
             or "").split("\0")
    out, i = [], 0
    while i < len(items):
        entry = items[i]
        i += 1
        if len(entry) < 4:
            continue
        out.append(entry[3:])
        if entry[0] in "RC" and i < len(items):
            out.append(items[i])     # исходный путь переименования тоже тронут
            i += 1
    return out


def test_mutation_needed(base: str = TEST_BASE) -> tuple[bool, list[str]]:
    """(гнать ли мутацию, «почему»): сторожа тронуты от точки расхождения с `base` или в дереве; неясно — гнать."""
    why: list[str] = []
    need = False
    if git_run("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode != 0:
        why.append(f"{base} нет — коммиты не сравниваю, смотрю только рабочее дерево")
    else:
        mb = git_run("merge-base", "HEAD", base)
        point = (mb.stdout or "").strip()
        diff = git_run("diff", "--name-only", point, "HEAD") if point else None
        if mb.returncode != 0 or diff is None or diff.returncode != 0:
            need = True
            why.append(f"разница HEAD с {base} не считается — мутация обязательна")
        else:
            committed = guards_in(diff.stdout.splitlines())
            where = f"в коммитах с {base} (расхождение {point[:8]})"
            if committed:
                need = True
                why.append(f"{where}: {', '.join(committed)}")
            else:
                why.append(f"{where} сторожа не тронуты")
    tree = guards_in(tree_paths())
    if tree:
        need = True
        why.append(f"в рабочем дереве: {', '.join(tree)}")
    else:
        why.append("в рабочем дереве сторожа не тронуты")
    return need, why


def cmd_test(argv: list) -> int:
    """Прогон. Если тронуты сторожа — сперва мутация: их правит не тот, кто
    помнит правило из инструкции, а тот, кто правит код.

    `-j N` — сколько частей гнать разом (по умолчанию `default_jobs()`);
    `-j 1` — по-старому, одним процессом и живым выводом.

    Весь прогон и прогон с мутацией идут под замком тяжёлых прогонов;
    `--no-wait` — не ждать соседа, а отказать кодом BUSY. Точечный прогон
    (фильтр) без мутации лёгкий и замка не берёт. `--no-mutate` — только с
    фильтром: свой набор без мутации, пока сторожа тронуты; полный прогон без
    мутации не идёт."""
    nowait, argv = _pop_flag(argv, "--no-wait")
    skip_mut, argv = _pop_flag(argv, "--no-mutate")
    retry, argv = _pop_flag(argv, "--retry-failed")
    what = " ".join(["test", *map(str, argv)])
    try:
        jobs, argv = _parse_jobs(argv)
    except ValueError as e:
        print(e)
        return 2
    jobs = default_jobs() if jobs is None else jobs
    filtered = any(not str(a).startswith("-") for a in argv)
    need, why = test_mutation_needed()
    done = os.environ.get("DP_MUTATION_DONE", "")
    if need and done and done == git("rev-parse", "HEAD") and not tree_paths():
        # `land` гонит мутацию отдельным воротом прямо перед прогоном того же коммита
        need = False
        why.append(f"мутация уже прошла на этом коммите ({done[:8]}) — второй раз не гоню")
    skipped = False
    if need and skip_mut:
        if not filtered:
            print("--no-mutate — только с фильтром: полный прогон без мутации сторожей не идёт.")
            return 2
        need, skipped = False, True
    print("Тронуты сторожа — сперва мутация:" if need else
          "Тронуты сторожа, но мутация пропущена (--no-mutate):" if skipped else
          "Мутация не нужна:")
    print("\n".join(f"  {w}" for w in why) + "\n")
    if skipped:
        print("  Мутация ПРОПУЩЕНА: зелёный точечный прогон не говорит, что сторожа ловят "
              "нарушения. Перед посадкой — полный `.\\dev test`.\n")
    if need:
        print(MUTATION_BANNER)
    if filtered and not need:
        return _test_body(jobs, argv, need, retry)
    return heavy_run(what, not nowait, lambda: _test_body(jobs, argv, need, retry))


# Строка ДО старта: сессии запускали полную мутацию, сами того не желая, — правкой
# test_structure.py ради одного своего правила.
MUTATION_BANNER = """\
  ========================================================================
  Сейчас пойдёт ПОЛНАЯ мутация сторожей (минуты при -j 10, около 16 мин
  по очереди) и только потом прогон: тронуты test_structure.py / mutate.py
  (почему — строки выше). Тяжёлый прогон: замок машины занят до конца.
  Нужен только свой набор?  .\\dev test <фильтр> --no-mutate
  ========================================================================
"""


def _test_body(jobs: int, argv: list, need: bool, retry: bool = False) -> int:
    if need:
        # теми же частями, что и прогон: `-j 1` — и мутация по очереди
        if cmd_mutate(["-j", str(jobs)]) != 0:
            print("\nМутация не прошла: правило не ловит нарушения. "
                  "Прогон не запускаю — чинить надо сторожа.")
            return 1
        print()
    if jobs == 1:
        if retry:
            print("--retry-failed — только частями (-j больше 1); прогон по очереди без повтора.")
        return run([PYTHON, TESTS / "run_tests.py", *argv])
    return run_parts(jobs, argv, retry=retry) if retry else run_parts(jobs, argv)


# ---------- test: части разом ----------
#
# Наборы независимы (у каждого свой сервер, своя база, своя папка), и прогон
# по очереди держит занятым одно ядро из двенадцати. Части идут разом через тот
# же `run_tests.py --part k/N`, что и в CI, только без наборов «только по
# одному» (`run_tests.SERIAL`): те идут после, своей частью, одна за другой.
# Порт сервера у частей не совпадает по построению (`harness.free_port`).
# Число частей по умолчанию — от числа ядер, с запасом на сами серверы:
# старт uvicorn — секунды CPU, и часть держит его вместе с проверками.
JOBS_MAX = 10
JOBS_SPARE = 2
# Сколько суток хранить папки прогонов частями: логи нужны прочитать после.
KEEP_DAYS = 2


def default_jobs() -> int:
    if _quick_is_ours():
        return 1
    return max(1, min(JOBS_MAX, (os.cpu_count() or 2) - JOBS_SPARE))


def _parse_jobs(argv: list) -> tuple[int | None, list]:
    """`-j N` / `-jN` / `--jobs N` / `--jobs=N` из аргументов `test`; прочее —
    дальше в run_tests.py как было."""
    jobs, rest, i = None, [], 0
    while i < len(argv):
        a = str(argv[i])
        if a in ("-j", "--jobs") and i + 1 < len(argv):
            jobs, i = str(argv[i + 1]), i + 2
            continue
        if a.startswith("-j") and a[2:].isdigit():
            jobs = a[2:]
        elif a.startswith("--jobs="):
            jobs = a.split("=", 1)[1]
        else:
            rest.append(a)
        i += 1
    if jobs is None:
        return None, rest
    if not jobs.isdigit() or int(jobs) < 1:
        raise ValueError(f"-j {jobs!r}: нужно целое число от 1")
    return int(jobs), rest


def _list_suites(argv: list, *flags: str, part: "type[_Part] | None" = None) -> list[str] | None:
    """Имена наборов (у мутации — ключи), которые выберет скрипт частей с этими аргументами."""
    part = part or _Part
    r = subprocess.run([*part.command(), "--list", *flags, *argv],
                       cwd=str(part.cwd), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=part.env())
    if r.returncode != 0:
        print((r.stdout + r.stderr).strip())
        return None
    import json
    return json.loads(r.stdout.strip().splitlines()[-1])


def _runs_dir(kind: str = "dev-test") -> pathlib.Path:
    """Папка этого прогона частями: логи, отчёты и TEMP частей.

    Папка `temp_dir()` общая у всех worktree, и соседняя сессия может гнать
    свой прогон прямо сейчас: сносятся только папки старше `KEEP_DAYS` суток,
    а не «все, кроме последних», — чужой живой прогон так не задеть."""
    base = temp_dir() / kind
    base.mkdir(parents=True, exist_ok=True)
    stale = time.time() - KEEP_DAYS * 86400
    for p in base.iterdir():
        try:
            if p.is_dir() and p.stat().st_mtime < stale:
                shutil.rmtree(p, ignore_errors=True)   # только логи: песочниц там нет
        except OSError:
            pass
    d = base / f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    d.mkdir()
    return d


class _Part:
    """Одна часть: свой процесс, свой лог, свой отчёт, свой TEMP."""

    script = "run_tests.py"
    cwd = ROOT

    @classmethod
    def command(cls) -> list[str]:
        return [str(PYTHON), str(TESTS / cls.script)]

    @classmethod
    def env(cls) -> dict:
        return child_env()

    def __init__(self, label: str, args: list, run_dir: pathlib.Path, tag: str):
        self.label = label
        self.log = run_dir / f"{tag}.log"
        self.report = run_dir / f"{tag}.json"
        tmp = run_dir / f"{tag}-tmp"
        tmp.mkdir()
        self.tmp = tmp
        env = self.env()
        for key in ("TEMP", "TMP", "TMPDIR"):
            env[key] = str(tmp)
        self._out = self.log.open("wb")
        self.t0 = time.monotonic()
        self.secs = 0.0
        self.proc = subprocess.Popen(
            [*self.command(), *args, "--report", str(self.report)],
            cwd=str(self.cwd), env=env, stdout=self._out, stderr=subprocess.STDOUT)

    def done(self) -> bool:
        if self.proc.poll() is None:
            return False
        if not self._out.closed:
            self._out.close()
            self.secs = time.monotonic() - self.t0
            shutil.rmtree(self.tmp, ignore_errors=True)   # пусто: харнесс прибрал своё
        return True

    def result(self) -> dict | None:
        import json
        try:
            return json.loads(self.report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def line(self) -> str:
        r = self.result()
        if r is None:
            return (f"{self.label}: УПАЛА без отчёта (код {self.proc.returncode}) "
                    f"за {self.secs:.0f} с — {self.log}")
        mark = "ок" if not r["failed"] and self.proc.returncode == 0 else "КРАСНАЯ"
        return (f"{self.label}: {mark} {r['passed']}/{r['total']} за {self.secs:.0f} с, "
                f"наборов {len(r['suites'])}")

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()       # серверы части гаснут с ней: их задание KILL_ON_JOB_CLOSE
        self.done()


def _wait(parts: list) -> None:
    left = list(parts)
    while left:
        for p in list(left):
            if p.done():
                left.remove(p)
                print("  " + p.line())
        time.sleep(0.5)


# Сколько упавших наборов повторять при `--retry-failed`. Больше — это уже поломка,
# а не шаткость под нагрузкой, и повтор только спрятал бы её за временем.
RETRY_MAX = 5


def run_parts(jobs: int, argv: list, retry: bool = False) -> int:
    """Прогон частями разом. Красный, если красна любая часть, упала без
    отчёта или если в отчётах не оказалось хоть одного набора, который
    обязан был пройти (сверка по `run_tests.py --list`).

    `retry` — упавшие наборы (не больше RETRY_MAX) повторяются по одному, на
    свободной машине: шаткие под нагрузкой (таймауты подписи PDF) зеленеют, а в
    итоге всё равно сказано, сколько упало и сколько прошло повтором."""
    par = _list_suites(argv, "--no-serial")
    ser = _list_suites(argv, "--serial")
    if par is None or ser is None:
        return 2
    if not par and not ser:
        return run([PYTHON, TESTS / "run_tests.py", *argv])   # скажет «нет наборов» сам
    n = max(1, min(jobs, len(par)))
    run_dir = _runs_dir()
    print(f"Наборов {len(par) + len(ser)}: {len(par)} — в {n} частях разом, "
          f"{len(ser)} после — по одному. Логи: {run_dir}\n")
    t0 = time.monotonic()
    parts: list = []
    try:
        parts = [_Part(f"часть {k}/{n}", ["--no-serial", "--part", f"{k}/{n}", *argv],
                       run_dir, f"part{k}") for k in range(1, n + 1)] if par else []
        _wait(parts)
        if ser:
            alone = _Part("по одному", ["--serial", *argv], run_dir, "serial")
            parts.append(alone)
            _wait([alone])
        retried = _retry_failed(parts, run_dir) if retry else {}
    except KeyboardInterrupt:
        for p in parts:
            p.kill()
        print("\nПрервано.")
        return 130
    wall = time.monotonic() - t0
    return _summary(parts, par + ser, wall, retried)


def _red_suites(parts: list) -> list[str]:
    out: list[str] = []
    for p in parts:
        r = p.result()
        for s in (r or {}).get("suites", []):
            if s.get("red") and s["name"] not in out:
                out.append(s["name"])
    return out


def _retry_failed(parts: list, run_dir: pathlib.Path) -> dict:
    """{набор: зелёный ли повтор}. Пусто — повторять нечего или упало слишком много."""
    reds = _red_suites(parts)
    if not reds:
        return {}
    if len(reds) > RETRY_MAX:
        print(f"\nУпало наборов {len(reds)} — больше {RETRY_MAX}, это не шаткость: без повтора.")
        return {}
    print(f"\nУпало наборов {len(reds)} — один повтор каждого по одному:")
    done: dict = {}
    for k, name in enumerate(reds, 1):
        rp = _Part(f"повтор {k}/{len(reds)} «{name}»", [name], run_dir, f"retry{k}")
        _wait([rp])
        r = rp.result()
        done[name] = bool(r) and rp.proc.returncode == 0 and not r["failed"] and any(
            s["name"] == name for s in r["suites"])
    return done


def _summary(parts: list, expected: list[str], wall: float, retried: dict | None = None) -> int:
    """Итог частей. Часть, все красные наборы которой зеленеют повтором, итог не
    красит, но её находки печатаются, а в последней строке — сколько упало и
    сколько прошло повтором."""
    retried = retried or {}
    print("\n" + "=" * 60)
    passed = total = 0
    seen: list[str] = []
    rows: list[dict] = []
    bad = 0
    for p in parts:
        r = p.result()
        if r is None or p.proc.returncode not in (0, 1):
            bad += 1
            print(f"  ✗ {p.label}: упала, отчёта нет или он неполон — {p.log}")
            if r is None:
                continue
        passed += r["passed"]
        total += r["total"]
        seen += [s["name"] for s in r["suites"]]
        rows += r["suites"]
        if r["failed"]:
            reds = [s["name"] for s in r["suites"] if s.get("red")]
            healed = bool(reds) and all(retried.get(n) for n in reds)
            bad += not healed
            print(f"  {'~' if healed else '✗'} {p.label} — лог {p.log}"
                  + (" (упавшие прошли повтором):" if healed else ":"))
            for label, why in r["failed"]:
                print(f"      ✗ {label}: {why}")
    lost = sorted(set(expected) - set(seen))
    twice = sorted({s for s in seen if seen.count(s) > 1})
    if lost or twice:
        bad += 1
        for s in lost:
            print(f"  ✗ набор не прошёл ни в одной части: {s}")
        for s in twice:
            print(f"  ✗ набор прошёл дважды: {s}")
    slow = sorted(rows, key=lambda s: -s["secs"])[:5]
    if slow:
        print("\nСамые долгие наборы:")
        for s in slow:
            print(f"  {s['secs']:>6.1f} с  {s['name']}")
    work = sum(s["secs"] for s in rows)
    again = (f"; упало наборов {len(retried)}, повтор {sum(retried.values())}/{len(retried)}"
             if retried else "")
    print(f"\n{passed}/{total} прошло, наборов {len(seen)} из {len(expected)}; "
          f"за {wall:.0f} с (по очереди было бы около {work:.0f} с){again}")
    return 1 if bad else 0


def touched_since(base: str, cwd: pathlib.Path | None = None, dots: str = "...") -> list[str] | None:
    """Файлы, тронутые с точки расхождения с `base` (`".."` — с него самого) и в дереве; None — не считается."""
    r = git_run("diff", "--name-only", "--no-renames", f"{base}{dots}HEAD", cwd=cwd)
    if r.returncode != 0:
        return None
    tree = tree_paths() if cwd is None else []
    return sorted({p.replace("\\", "/") for p in (*r.stdout.splitlines(), *tree) if p})


def _mutation_targets(root: pathlib.Path = ROOT) -> tuple[list[str], list] | None:
    """(входы всей мутации, [ключ, кусок названия, мишень]) из `mutate.py --list --targets` дерева `root`."""
    py = root / ".venv-desktop" / "Scripts" / "python.exe"
    r = subprocess.run([str(py if py.is_file() else PYTHON), str(root / "tests" / "mutate.py"), "--list", "--targets"],
                       cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", env=child_env())
    if r.returncode != 0:
        print((r.stdout + r.stderr).strip())
        return None
    import json
    got = json.loads(r.stdout.strip().splitlines()[-1])
    return list(got["inputs"]), got["jobs"]


def mutation_pick(base: str, dots: str = "...") -> tuple[list[str] | None, str]:
    """Прогоны мутации правки с `base`: те, чья мишень тронута (None — все), и почему."""
    files = touched_since(base, dots=dots)
    if files is None:
        return None, f"разница с {base} не считается — мутация целиком"
    got = _mutation_targets()
    if got is None:
        return None, "мишени мутации не прочитаны — мутация целиком"
    inputs, jobs = got
    hit = [f for f in files if f in inputs]
    if hit:
        return None, f"тронуты входы мутации ({', '.join(hit)}) — мутация целиком"
    # прогон без мишени — пустое дерево: сторож «исходники нашлись» гонится всегда
    keys = [key for key, _e, f in jobs if f is None or f in files]
    by = collections.Counter(f for _k, _e, f in jobs if f in files)
    where = ", ".join(f"{f} ({n})" for f, n in by.most_common())
    return keys, (f"{len(keys)} из {len(jobs)}: мишени тронуты — {where}" if by else
                  f"{len(keys)} из {len(jobs)}: мишени не тронуты, только дерево без правок и сверка списков")


def cmd_mutate(argv: list) -> int:
    """Мутация сторожей. `-j N` — сколько частей гнать разом (по умолчанию
    `default_jobs()`); `-j 1` — по-старому, одним процессом и живым выводом.
    Прочие аргументы (`--part k/N`) уходят в mutate.py как есть, одним процессом.
    Всегда под замком тяжёлых прогонов (`--no-wait` — не ждать)."""
    nowait, argv = _pop_flag(argv, "--no-wait")
    since, argv = _pop_opt(argv, "--since")
    # с коммита, на котором мутация прошла: точка расхождения двух вершин посадки — не он
    changed, argv = _pop_opt(argv, "--changed")
    if since and changed:
        print("--since и --changed вместе не бывают: точка отсчёта одна.")
        return 2
    what = " ".join(["mutate", *([f"--since {since}"] if since else []),
                     *([f"--changed {changed}"] if changed else []), *map(str, argv)])
    try:
        jobs, argv = _parse_jobs(argv)
    except ValueError as e:
        print(e)
        return 2
    jobs = default_jobs() if jobs is None else jobs
    keys = None
    if since or changed:
        keys, why = mutation_pick(since or changed, "..." if since else "..")
        print(f"Мутация по тронутому с {since or changed}: {why}\n")
    if jobs == 1 or argv:
        pick = ["--keys", ",".join(keys)] if keys is not None else []
        return heavy_run(what, not nowait, lambda: run([PYTHON, TESTS / "mutate.py", *pick, *argv]))
    return heavy_run(what, not nowait, lambda: run_mutate_parts(jobs, keys))


# ---------- mutate: части разом ----------
#
# Каждый прогон мутации — полный `test_structure.suite` по своей копии дерева,
# все они независимы, а по очереди держали одно ядро около часа. Части — тот же
# `mutate.py --part k/N`, что и в CI: по кругу индекса, у каждой части свой
# процесс, лог, отчёт и TEMP (там её копии дерева). «Дерево без правок» и сверку
# списка мутаций с проверками каждая часть делает сама (`mutate.main`).


class _MutPart(_Part):
    script = "mutate.py"
    whole = ""          # приписка к итогу всей мутации: `_land_whole` узнаёт полную мутацию программы по её отсутствию

    def line(self) -> str:
        r = self.result()
        if r is None:
            return (f"{self.label}: УПАЛА без отчёта (код {self.proc.returncode}) "
                    f"за {self.secs:.0f} с — {self.log}")
        mark = "ок" if not r["bad"] and self.proc.returncode == 0 else "КРАСНАЯ"
        return f"{self.label}: {mark}, прогонов {len(r['ran'])} за {self.secs:.0f} с"


def run_mutate_parts(jobs: int, keys: list[str] | None = None, part: type[_Part] = _MutPart,
                     kind: str = "dev-mutate") -> int:
    """Мутация частями разом. Красная, если красна любая часть, упала без
    отчёта или если хоть одна мутация не прошла ни в одной части или прошла
    дважды (сверка по `mutate.py --list`)."""
    every = _list_suites([], part=part)
    if every is None:
        return 2
    if unknown := sorted(set(keys or ()) - set(every)):
        print(f"--keys: нет прогонов {', '.join(unknown)}")
        return 2
    expected = every if keys is None else [k for k in every if k in set(keys)]
    pick = [] if keys is None else ["--keys", ",".join(expected)]
    n = max(1, min(jobs, len(expected)))
    run_dir = _runs_dir(kind)
    print(f"Мутация: {len(expected)} прогонов из {len(every)} в {n} частях разом. Логи: {run_dir}\n")
    t0 = time.monotonic()
    parts: list = []
    try:
        parts = [part(f"часть {k}/{n}", [*pick, "--part", f"{k}/{n}"], run_dir, f"part{k}")
                 for k in range(1, n + 1)]
        _wait(parts)
    except KeyboardInterrupt:
        for p in parts:
            p.kill()
        print("\nПрервано.")
        return 130
    return _mutate_summary(parts, expected, time.monotonic() - t0,
                           part.whole.format(n=len(expected)) if keys is None else
                           f" (по тронутому: {len(expected)} из {len(every)})")


def _mutate_summary(parts: list, expected: list[str], wall: float, chosen: str = "") -> int:
    """Итог частей. Молчание — красное: упавшая часть и потерянная мутация не
    присылают ничего, и «красного нет» в сумме отчётов значило бы лишь «не
    прислали». Одинаковые находки частей (сверка списков у каждой своя)
    печатаются один раз."""
    print("\n" + "=" * 60)
    bad = 0
    seen: list[str] = []
    problems: list[str] = []
    work = 0.0
    for p in parts:
        r = p.result()
        if r is None or p.proc.returncode not in (0, 1):
            bad += 1
            print(f"  ✗ {p.label}: упала, отчёта нет или он неполон — {p.log}")
            if r is None:
                continue
        seen += r["ran"]
        work += r.get("secs") or 0
        if r["bad"] or p.proc.returncode != 0:
            bad += 1
            if not r["bad"]:
                problems.append(f"{p.label} красная без находок — {p.log}")
        for line in r["bad"]:
            if line not in problems:
                problems.append(line)
    lost = [k for k in expected if k not in seen]
    twice = sorted({k for k in seen if seen.count(k) > 1})
    extra = sorted(set(seen) - set(expected))
    if lost or twice or extra:
        bad += 1
        if lost:
            problems.append(f"не прошли ни в одной части: {', '.join(lost)}")
        if twice:
            problems.append(f"прошли дважды: {', '.join(twice)}")
        if extra:
            problems.append(f"не из списка мутаций: {', '.join(extra)}")
    for line in problems:
        print(f"  ✗ {line}")
    print(f"\nпрогонов {len(set(seen))} из {len(expected)} в {len(parts)} частях; "
          f"за {wall:.0f} с (по очереди было бы около {work:.0f} с)")
    print(f"все сторожа краснеют{chosen}" if not bad else f"красных частей и пропусков: {bad}{chosen}")
    return 1 if bad else 0


# ---------- cloud ----------


class _CloudPart(_Part):
    """Часть прогона облака: своё окружение и папка запуска, остальное — как у программы."""

    python = PYTHON
    cwd = ROOT / "cloud"

    @classmethod
    def command(cls) -> list[str]:
        return [str(cls.python), str(cls.cwd / "tests" / cls.script)]

    @classmethod
    def env(cls) -> dict:
        return child_env({**os.environ, "PYTHONUTF8": "1"})


class _CloudMutPart(_CloudPart, _MutPart):
    script = "mutate.py"
    whole = " (пар: {n})"


def run_cloud_parts(jobs: int, argv: list) -> int:
    """Прогон облака частями разом; красный — по правилам `_summary`: часть, пропажа или повтор набора."""
    expected = _list_suites(argv, part=_CloudPart)
    if expected is None:
        return 2
    if not expected:
        print(f"Нет наборов облака по фильтру {argv!r}.")
        return 2
    n = max(1, min(jobs, len(expected)))
    run_dir = _runs_dir("dev-cloud")
    print(f"Наборов облака {len(expected)} в {n} частях разом. Логи: {run_dir}\n")
    t0 = time.monotonic()
    parts: list = []
    try:
        for k in range(1, n + 1):
            parts.append(_CloudPart(f"часть {k}/{n}", ["--part", f"{k}/{n}", *argv], run_dir, f"part{k}"))
        _wait(parts)
    except KeyboardInterrupt:
        for p in parts:
            p.kill()
        print("\nПрервано.")
        return 130
    return _summary(parts, expected, time.monotonic() - t0)


# Часть мутации облака — своя копия дерева и свой сервер, около 300 МБ: десять разом заняли бы всю свободную память.
CLOUD_JOBS = 4


def _cloud_command(name: str, argv: list, python: pathlib.Path | None, script: str, parts, light: bool = False) -> int:
    """Общее `cloud` и `cloud-mutate`: ключи `test`, окружение облака, замок; `-j 1` — одним процессом."""
    nowait, argv = _pop_flag(argv, "--no-wait")
    try:
        jobs, argv = _parse_jobs(argv)
    except ValueError as e:
        print(e)
        return 2
    py = python or cloud_python(ROOT)
    if py is None:
        print(cloud_env_missing())
        return 2
    _CloudPart.python = py
    jobs = min(CLOUD_JOBS, default_jobs()) if jobs is None else jobs
    alone = jobs == 1 or any(a in ("--part", "--list", "--report") for a in argv)
    what = " ".join([name, "-j", str(jobs), *map(str, argv)])

    def go() -> int:
        return run([py, _CloudPart.cwd / "tests" / script, *argv], cwd=_CloudPart.cwd) if alone else parts(jobs, argv)

    # список и один набор одним процессом — не тяжёлое, как точечный `test`
    if "--list" in argv or light and jobs == 1 and argv and not str(argv[0]).startswith("-"):
        return go()
    return heavy_run(what, not nowait, go)


def cmd_cloud(argv: list, python: pathlib.Path | None = None) -> int:
    """`cloud [-j N] [фильтр]` — прогон облака частями разом, под замком (без ключа — до `CLOUD_JOBS`); `-j 1` — одним процессом, с фильтром без замка."""
    return _cloud_command("cloud", argv, python, "run_tests.py", run_cloud_parts, light=True)


def cmd_cloud_mutate(argv: list, python: pathlib.Path | None = None) -> int:
    """`cloud-mutate [-j N] [--keys M1,…]` — пары облака частями разом, под замком (без ключа — до `CLOUD_JOBS`); `-j 1` — одним процессом."""
    def parts(jobs: int, rest: list) -> int:
        keys, rest = _pop_opt(rest, "--keys")
        if rest:
            print(f"cloud-mutate: не знаю {' '.join(rest)}")
            return 2
        return run_mutate_parts(jobs, keys.split(",") if keys is not None else None, _CloudMutPart, "dev-cloud-mutate")
    return _cloud_command("cloud-mutate", argv, python, "mutate.py", parts)


# ---------- ci-mutate ----------

# Мутация в CI — если сторожа тронуты (правило `test`), и ночью целиком; неясно — гнать: пропущенная
# нужная мутация молчит, лишняя стоит только времени.

ZERO_SHA = "0" * 40


def ci_base(event_name: str, event: dict) -> str | None:
    """С чем сравнивать коммит прогона; `None` — сравнивать не с чем, гнать.

    push — `before` события (весь пуш, а не последний коммит; нули — новая
    ветка); pull_request — база PR; workflow_dispatch — родитель (`HEAD^`), а
    флаг `mutation` формы — гнать без вопросов; schedule и всё прочее — гнать."""
    if event_name == "push":
        before = event.get("before") or ""
        return None if not before or before == ZERO_SHA else before
    if event_name == "pull_request":
        return ((event.get("pull_request") or {}).get("base") or {}).get("sha") or None
    if event_name == "workflow_dispatch":
        flag = str((event.get("inputs") or {}).get("mutation", "")).lower()
        return None if flag == "true" else "HEAD^"
    return None


def mutation_needed(base: str | None, head: str = "HEAD") -> tuple[bool, str]:
    """(гнать ли, почему). Решает `guards_in` по `git diff base head`."""
    if base is None:
        return True, "сравнивать не с чем — мутация целиком"
    r = subprocess.run(["git", "diff", "--name-only", base, head], cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        why = (r.stderr or "").strip().splitlines()[:1]
        return True, f"разница с {base} не считается ({'; '.join(why)}) — гоню"
    guards = guards_in(r.stdout.splitlines())
    if guards:
        return True, f"тронуты сторожа с {base}: {', '.join(guards)}"
    return False, f"сторожа с {base} не тронуты — мутация не нужна"


def cmd_ci_mutate(argv: list) -> int:
    """Для работы CI: печатает решение и пишет `mutate=true|false` в
    $GITHUB_OUTPUT. База — аргументом или из события ($GITHUB_EVENT_NAME,
    $GITHUB_EVENT_PATH)."""
    if argv:
        base = None if argv[0] in ("", "full") else argv[0]
    else:
        import json
        event = {}
        path = os.environ.get("GITHUB_EVENT_PATH")
        if path and pathlib.Path(path).is_file():
            event = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
        base = ci_base(os.environ.get("GITHUB_EVENT_NAME", ""), event)
    need, why = mutation_needed(base)
    print(why)
    line = f"mutate={'true' if need else 'false'}"
    print(line)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    return 0


# ---------- up ----------

def _listener_pids(port: int) -> list[str]:
    """PID слушателей порта классом TCP_TABLE_OWNER_PID_LISTENER: поле состояния здесь врёт, netstat слушателя теряет."""
    if sys.platform != "win32":
        return []
    import ctypes
    import ctypes.wintypes as w
    import socket
    import struct
    get = ctypes.windll.iphlpapi.GetExtendedTcpTable
    LISTENER = 3                                # TCP_TABLE_OWNER_PID_LISTENER
    # Смещения в строке таблицы: (локальный порт, PID, длина строки).
    # MIB_TCPROW_OWNER_PID: state, laddr, lport, raddr, rport, pid.
    # MIB_TCP6ROW_OWNER_PID: laddr[16], scope, lport, raddr[16], scope,
    # rport, state, pid.
    layout = {socket.AF_INET: (8, 20, 24), socket.AF_INET6: (20, 52, 56)}
    pids = set()
    for family, (o_port, o_pid, row) in layout.items():
        size = w.DWORD(0)
        get(None, ctypes.byref(size), False, family, LISTENER, 0)
        for _ in range(3):                      # таблица могла подрасти
            buf = ctypes.create_string_buffer(size.value + 1024)
            size = w.DWORD(len(buf))
            rc = get(buf, ctypes.byref(size), False, family, LISTENER, 0)
            if rc != 122:                       # ERROR_INSUFFICIENT_BUFFER
                break
        if rc != 0:
            continue
        n = struct.unpack_from("<I", buf.raw, 0)[0]
        for i in range(n):
            base = 4 + i * row
            lport = struct.unpack_from("!H", buf.raw, base + o_port)[0]
            pid = struct.unpack_from("<I", buf.raw, base + o_pid)[0]
            if lport == port and pid:
                pids.add(str(pid))
    return sorted(pids, key=int)


def _free_port(port: int, wait: float = 10.0) -> list[str]:
    """Погасить всех слушателей порта и дождаться, пока порт освободится.
    Возвращает PID, которые остались живы (пусто — порт свободен)."""
    for pid in _listener_pids(port):
        r = subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True)
        if r.returncode == 0:
            print(f"Прошлый сервер на {port} погашен (PID {pid}).")
    deadline = time.monotonic() + wait
    left = _listener_pids(port)
    while left and time.monotonic() < deadline:
        time.sleep(0.2)
        left = _listener_pids(port)
    return left


def cmd_up(argv: list) -> int:
    """Песочница из исходников. Прошлый сервер гасится ОБЯЗАТЕЛЬНО: Windows
    разрешает второй bind на занятый порт, запросы уходят СТАРОМУ процессу, и
    это выглядит как «правка не применилась» (грабля из CLAUDE.md)."""
    port = int(argv[0]) if argv and argv[0].isdigit() else 8099
    if port == INSTALLED_PORT:
        print(f"На {INSTALLED_PORT} работает УСТАНОВЛЕННАЯ программа "
              f"(C:\\Program Files\\DentPilot, данные — C:\\ProgramData\\DentPilot). "
              f"Песочница её не занимает и не "
              f"гасит — возьми другой порт, например `.\\dev up 8099`.")
        return 2
    left = _free_port(port)
    if left:
        # Громко, а не дальше: молча запущенный второй сервер — это ровно
        # «правка не применилась», от которой `up` и гасит прошлый.
        print(f"Порт {port} держит PID {', '.join(left)} — погасить не вышло "
              f"(чужой процесс или нет прав). Погаси его из Диспетчера задач "
              f"или возьми другой порт.")
        return 2

    box = sandbox_dir()
    box.mkdir(parents=True, exist_ok=True)
    # демо-профиль — копией в песочнице: настройки писались бы в файл репозитория и пачкали дерево у `check`;
    # копия — только пока своей нет, песочница помнит выбор
    profile = box / "clinic.json"
    if not profile.exists():
        profile.write_bytes((BOT / "app" / "clinic.json").read_bytes())
    env = os.environ.copy()
    env.update({
        "CLINIC_CONFIG": str(profile),
        "DATABASE_URL": f"sqlite:///{box / 'dental.db'}",
        "ADMIN_KEY": "test1234",   # иначе SQLite потребует экран установки PIN
    })
    print(f"База песочницы: {box / 'dental.db'}")
    print(f"Журнал:         http://127.0.0.1:{port}/admin   (пароль test1234)")
    print("Гасить: Ctrl+C\n")
    return run([PYTHON, "-m", "uvicorn", "app.main:app", "--port", str(port)],
               cwd=BOT, env=env)


# ---------- port ----------
#
# Порты песочниц раздавались руками, и две сессии получали один: второй bind на
# Windows проходит, запросы уходят старому процессу. Реестр помнит, за кем порт,
# даже пока сервер не поднят; живость проверяется слушателем, а не записью.

PORT_RANGE = (8100, 8199)       # песочницы сессий
EDGE_RANGE = (9400, 9499)       # порты отладки Edge для стендов без своей брони
DEV_UP_PORT = 8099              # `up` по умолчанию
PORT_TTL = 24 * 3600            # запись без слушателя старше суток — протухла


def _ports_file() -> pathlib.Path:
    return locks_dir() / "ports.json"


def _bind_free(port: int) -> bool:
    import socket
    s = socket.socket()
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _port_busy(port: int) -> bool:
    return bool(_listener_pids(port)) or not _bind_free(port)


def _ports_edit(fn):
    """`fn(реестр) -> ответ` под мьютексом реестра; реестр пишется целиком заново."""
    import json
    m = _Mutex("Ports")
    if not m.acquire(15):
        m.close()
        raise OSError("реестр портов занят дольше 15 с")
    try:
        try:
            reg = json.loads(_ports_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            reg = {}
        out = fn(reg)
        tmp = _ports_file().with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _ports_file())
        return out
    finally:
        m.release()
        m.close()


def _drop_stale(reg: dict, now: float) -> list[str]:
    gone = [p for p, e in reg.items()
            if now - float(e.get("t") or 0) > PORT_TTL and not _listener_pids(int(p))]
    for p in gone:
        del reg[p]
    return gone


def take_port(name: str, edge: bool = False, rng: tuple | None = None) -> tuple[int | None, str]:
    """(порт, пояснение). Тот же `name` того же вида получает свой прежний порт;
    новому — первый, которого нет в реестре и который никто не слушает. None — свободных нет."""
    kind = "edge" if edge else "sandbox"
    lo, hi = rng or (EDGE_RANGE if edge else PORT_RANGE)

    def pick(reg: dict):
        now = time.time()
        gone = _drop_stale(reg, now)
        note = f"; протухшие сняты: {', '.join(gone)}" if gone else ""
        for p, e in reg.items():
            if e.get("name") == name and e.get("kind") == kind:
                e["t"] = now
                return int(p), f"порт {p} уже за «{name}»{note}"
        for port in range(lo, hi + 1):
            if str(port) in reg or port in (INSTALLED_PORT, DEV_UP_PORT) or _port_busy(port):
                continue
            reg[str(port)] = {"name": name, "kind": kind, "who": _who(), "cwd": str(ROOT),
                              "since": time.strftime("%H:%M %d.%m"), "t": now}
            return port, f"порт {port} теперь за «{name}»{note}"
        return None, f"свободного порта в {lo}–{hi} нет{note}"

    return _ports_edit(pick)


def free_port_entry(key: str) -> list[str]:
    """Снять записи по номеру порта или по имени; что снято."""
    def drop(reg: dict):
        gone = [p for p, e in reg.items() if key in (p, e.get("name"))]
        for p in gone:
            del reg[p]
        return gone
    return _ports_edit(drop)


def cmd_port(argv: list) -> int:
    """`port [имя]` — свободный порт песочницы (номер — в stdout, пояснение — в stderr);
    `--edge` — порт отладки Edge; `--free <порт|имя>` — вернуть; `--list` — реестр."""
    edge, argv = _pop_flag(argv, "--edge")
    listing, argv = _pop_flag(argv, "--list")
    key, argv = _pop_opt(argv, "--free")
    if key:
        gone = free_port_entry(key)
        print(f"сняты: {', '.join(gone)}" if gone else f"записей «{key}» нет")
        return 0 if gone else 1
    if listing:
        reg = _ports_edit(lambda r: (_drop_stale(r, time.time()), dict(r))[1])
        for p, e in sorted(reg.items()):
            live = "слушается" if _listener_pids(int(p)) else "не слушается"
            print(f"{p}  {e.get('kind'):<7} {e.get('name'):<20} {e.get('who')}  с {e.get('since')}  {live}")
        if not reg:
            print("реестр пуст")
        return 0
    name = argv[0] if argv else _who()
    port, why = take_port(name, edge)
    print(why, file=sys.stderr)
    if port is None:
        return 1
    print(port)
    return 0


# ---------- wt ----------
#
# Worktree сессии: `sandbox\<имя>\wt` с junction'ами на окружения главного дерева
# (ставить их в каждую копию — гигабайты и минуты) и своей папкой временного.
# Снимать junction'ы надо ДО `git worktree remove`: иначе удаление идёт сквозь
# них и стирает окружение главного дерева.

JUNCTIONS = (".venv-desktop", "frontend/node_modules")


def main_repo() -> pathlib.Path:
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir")
    return pathlib.Path(common).parent if common else ROOT


def wt_path(name: str) -> pathlib.Path:
    return _main_parent() / "sandbox" / name / "wt"


def _make_junction(target: pathlib.Path, link: pathlib.Path) -> bool:
    link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                           capture_output=True)
        return r.returncode == 0
    os.symlink(target, link, target_is_directory=True)
    return True


def _drop_junction(link: pathlib.Path) -> bool:
    """Снять сам junction, не трогая, куда он ведёт: `rmdir` без `/s`."""
    if sys.platform == "win32":
        subprocess.run(["cmd", "/c", "rmdir", str(link)], capture_output=True)
    else:
        link.unlink()
    return not os.path.lexists(link)


def _links_in(root: pathlib.Path) -> list[pathlib.Path]:
    """Junction'ы и ссылки на папки внутри дерева, без захода в них."""
    found, stack = [], [root]
    while stack:
        d = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            if e.name == ".git":
                continue
            if e.is_symlink() or (hasattr(e, "is_junction") and e.is_junction()):
                found.append(pathlib.Path(e.path))
            elif e.is_dir(follow_symlinks=False):
                stack.append(pathlib.Path(e.path))
    return found


def wt_add(name: str, branch: str, start: str | None = None) -> int:
    if not re.fullmatch(r"[\w.-]+", name):
        print(f"Имя {name!r}: только буквы, цифры, точка, дефис, подчёркивание.")
        return 2
    path = wt_path(name)
    if path.exists():
        print(f"{path} уже есть — `.\\dev wt ls`.")
        return 2
    exists = git_run("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").returncode == 0
    if exists and start:
        print(f"Ветка {branch} уже есть — «от чего» ей не нужно.")
        return 2
    args = (["worktree", "add", str(path), branch] if exists else
            ["worktree", "add", "-b", branch, str(path), start or "main"])
    r = git_run(*args)
    if r.returncode != 0:
        print((r.stderr or r.stdout).strip())
        return 1
    main = main_repo()
    for rel in JUNCTIONS:
        target, link = main / rel, path / rel
        if not target.is_dir():
            print(f"  нет {target} — junction {rel} не заведён")
        elif os.path.lexists(link):
            print(f"  {rel} в дереве уже есть — junction не заведён")
        elif _make_junction(target, link):
            print(f"  junction {rel} → {target}")
        else:
            print(f"  junction {rel} не завёлся")
    tmp = path.parent / "temp"
    tmp.mkdir(parents=True, exist_ok=True)
    print(f"Worktree {path}, ветка {branch}" + ("" if exists else f" от {start or 'main'}") + ".")
    print(f"Временное этой сессии: {tmp}  ($env:DP_TEMP = \"{tmp}\"; $env:TEMP = \"{tmp}\")")
    print(f"Снять: .\\dev wt rm {name}")
    return 0


def _worktrees() -> list[dict]:
    out, cur = [], {}
    for row in git("worktree", "list", "--porcelain").splitlines() + [""]:
        if not row:
            if cur:
                out.append(cur)
            cur = {}
        elif row.startswith("worktree "):
            cur["path"] = pathlib.Path(row[9:])
        elif row.startswith("branch "):
            cur["branch"] = row[7:].removeprefix("refs/heads/")
        elif row == "detached":
            cur["branch"] = "(без ветки)"
        elif row.startswith("prunable"):
            cur["prunable"] = True
    return out


def _same(a: pathlib.Path, b: pathlib.Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def wt_rm(name: str) -> int:
    path = wt_path(name)
    if not path.is_dir():
        print(f"{path} нет.")
        return 2
    if not any(_same(w["path"], path) for w in _worktrees()):
        print(f"{path} — не worktree этого репозитория; не трогаю.")
        return 2
    st = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=str(path),
                        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if st.returncode != 0 or st.stdout.strip():
        print(f"В {path} незакоммиченное — не снимаю:")
        print("\n".join("  " + l for l in (st.stdout or st.stderr).splitlines()[:20]))
        return 1
    links = _links_in(path)
    known = [path / rel for rel in JUNCTIONS]
    odd = [l for l in links if not any(_same(l, k) for k in known)]
    if odd:
        print("В дереве ссылки, которых `wt add` не заводил, — не снимаю (удаление пошло бы сквозь них):")
        print("\n".join(f"  {l}" for l in odd))
        return 1
    for link in links:
        if not _drop_junction(link):
            print(f"junction {link} не снялся — не снимаю дерево.")
            return 1
    r = git_run("worktree", "remove", str(path))
    if r.returncode != 0:
        print((r.stderr or r.stdout).strip())
        return 1
    print(f"Снят {path}. Ветка осталась; папка {path.parent} (временное, заметки) — не тронута.")
    return 0


def cmd_wt(argv: list) -> int:
    """`wt add <имя> <ветка> [от]` · `wt rm <имя>` · `wt ls`."""
    sub, rest = (argv[0], argv[1:]) if argv else ("ls", [])
    if sub == "add" and len(rest) in (2, 3):
        return wt_add(*rest)
    if sub == "rm" and len(rest) == 1:
        return wt_rm(rest[0])
    if sub == "ls" and not rest:
        for w in _worktrees():
            p = w["path"]
            if w.get("prunable") or not p.is_dir():
                state = "папки нет (git worktree prune)"
            else:
                st = subprocess.run(["git", "status", "--porcelain"], cwd=str(p),
                                    capture_output=True, text=True, encoding="utf-8",
                                    errors="replace")
                n = len(st.stdout.splitlines())
                state = "чисто" if st.returncode == 0 and not n else f"правок {n}"
            print(f"{str(p):<45} {w.get('branch', '?'):<32} {state}")
        return 0
    print(cmd_wt.__doc__)
    return 2


# ---------- land ----------
#
# Посадка — одна и та же цепочка каждый раз: свести ветки, пересобрать карту
# экранов, прогнать ворота по одному на свободной машине и сверить числа. Руками
# её проходили по разу на выпуск, с пропусками и с отчётом словами. Здесь ворота
# идут по порядку под замком тяжёлых прогонов, каждый шаг — строка таблицы с
# журналом, красный шаг — стоп. Main не переводится: это решение человека.

LAND_STEPS = ("comments", "same", "mutate", "test", "vitest", "typecheck", "lint", "build", "cargo",
              "ruff", "cloud", "cloud-mutate", "motion", "bench")
# Стенды экрана — больше половины времени посадки, а правку сервера мимо экрана они не
# проверяют. `--no-stands "<причина>"` пропускает их строкой отчёта, а не зелёным «ок».
LAND_STANDS = ("motion", "bench")
LAND_EVENING = "22:30"
# «Днём» по настоящему часу итог посадки зависел от того, когда она дошла до шага; 11:40 — час снимков сетки
# (`look_sweep.GRID_CLOCK`): засев с 07:00 позади, до закрытия в 21:00 далеко. `NOW` — настоящий час, руками.
LAND_DAY = "11:40"
NOW = "now"
# Ветки чистки комментариев узнаются по имени: у них шаг `same` обязан сказать «только проза»,
# и тогда стенды экрана не нужны — комментарий не рисуется.
PROSE_BRANCH = "cmt/"
PROSE_STANDS = "только проза (dev same)"


def prose_branch(branch: str) -> bool:
    return branch.removeprefix("refs/heads/").startswith(PROSE_BRANCH)


def motion_hour_error(hour: str | None, key: str = "--day") -> str | None:
    """Почему час прогона не годится (None — годится или не задан): «ЧЧ:ММ» сегодня или `now`."""
    if hour is None or hour == NOW or re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hour):
        return None
    return f"{key} {hour!r}: нужен час вида {LAND_DAY} или {NOW} (настоящий час)"


def cloud_python(tree: pathlib.Path) -> pathlib.Path | None:
    """Python облака дерева или главного репозитория: `.venv` вне git, в дереве посадки его нет."""
    for base in (tree, main_repo()):
        for rel in (("Scripts", "python.exe"), ("bin", "python")):
            p = base.joinpath("cloud", ".venv", *rel)
            if p.is_file():
                return p
    return None


def _log_tail(log: pathlib.Path) -> str:
    """Последняя непустая строка журнала: итог скрипта, который сам пишет его последним."""
    try:
        rows = [r.strip() for r in log.read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return "журнала нет"
    return ([r for r in rows if r] or ["(пусто)"])[-1][:140]


def cloud_env_missing() -> str:
    return (f"нет окружения облака {main_repo() / 'cloud' / '.venv'}: в cloud\\ — "
            f"py -3.13 -m venv .venv и .venv\\Scripts\\python.exe -m pip install -r requirements.txt")


def _land_stands(ranges: list[str], cwd: pathlib.Path | None, no_stands: str | None,
                 prose: bool = False) -> bool:
    """Идти ли посадке. С `--no-stands` — нет, если правка задевает то, что видят стенды
    (или сравнить не с чем); без ключа — да, и подсказка, если не задевает. У посадки
    одних веток чистки стенды решает шаг `same`, ключ ей не нужен."""
    if prose:
        print(f"Ветки {PROSE_BRANCH}…: стенды экрана пропустятся строкой отчёта, если шаг same скажет "
              f"«только проза»; тронутый код остановит посадку на нём."
              + (" Ключ --no-stands здесь не нужен." if no_stands is not None else "") + "\n")
        return True
    files, err = stand_files(ranges, cwd)
    if no_stands is None:
        if not files and not err:
            print(f"Правка не трогает того, что видят стенды экрана ({', '.join(STAND_SEEN)}): "
                  f"шаги {', '.join(LAND_STANDS)} можно пропустить — "
                  f"`--no-stands \"<причина>\"`. Идёт полный набор.\n")
        return True
    if err:
        print(f"--no-stands: не сравнить с main ({err}) — без стендов посадка не начнётся.")
        return False
    if files:
        more = f" и ещё {len(files) - 5}" if len(files) > 5 else ""
        print(f"--no-stands: правка трогает то, что видят стенды экрана: "
              f"{', '.join(files[:5])}{more}. Посадка — только полным набором, без ключа.")
        return False
    return True


PICK_ROW = "выбор стендов"


def _land_pick(wt: pathlib.Path, base: str, full: bool, home: pathlib.Path) -> tuple[list | None, tuple]:
    """Стенды посадки по тронутому с основания (None — все) и строка отчёта: (итог, 0 с, журнал)."""
    names = [n for n, _ in BENCHES]
    log = home / "logs" / "stands-pick.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    if full:
        log.write_text("--full: весь набор и мутация целиком\n", encoding="utf-8")
        return None, ("--full: весь набор стендов, мутация целиком", 0, log)
    r = _git_in(wt, "diff", "--name-only", "--no-renames", f"{base}..HEAD")
    if r.returncode != 0:
        log.write_text(f"git diff {base[:8]}..HEAD: {r.stderr.strip()}\n", encoding="utf-8")
        return None, ("разница с основанием не считается — весь набор", 0, log)
    files = [f for f in r.stdout.splitlines() if f]
    gone = _git_in(wt, "diff", "--name-only", "--no-renames", "--diff-filter=D", f"{base}..HEAD").stdout.splitlines()
    # удалённый модуль замыкание дерева уже не видит, а стенд мог его импортировать
    gone = [f for f in gone if f.endswith(".py") and f.count("/") == 1 and f.split("/")[0] in ("scripts", "tests")]
    pick, why = (([n for n, _ in BENCHES], [f"{gone[0]} удалён — весь набор"]) if gone else stand_pick(files, wt))
    log.write_text("\n".join([f"файлов {len(files)}; стенды: {', '.join(pick) or 'ни одного'}", *why]) + "\n",
                   encoding="utf-8")
    if len(pick) == len(names):
        return None, (f"весь набор: {why[0] if why else '—'}", 0, log)
    rest = [n for n in names if n not in pick]
    return pick, (f"{len(pick)} из {len(names)}: {', '.join(pick) or 'ни одного'}; мимо правки: {', '.join(rest)}"
                  f" — весь набор перед сборкой (.\\dev full)", 0, log)


def land_no_stands_reason(reason: str | None, argv: list) -> str | None:
    """Почему причина `--no-stands` не годится (None — годится или ключа нет). Голый ключ
    `_pop_opt` оставляет в аргументах, а ключ перед веткой взял бы её имя за причину."""
    if "--no-stands" in argv:
        return "--no-stands без причины: нужна причина словами — --no-stands \"<причина>\""
    if reason is None:
        return None
    if not reason.strip() or reason.startswith("-"):
        return f"--no-stands {reason!r}: нужна причина словами — --no-stands \"<причина>\""
    if git_run("rev-parse", "--verify", "--quiet", reason).returncode == 0:
        return (f"--no-stands {reason}: это ветка, а не причина — "
                f"--no-stands \"<причина>\" и ветки отдельно")
    return None


def land_home(name: str) -> pathlib.Path:
    """Папка посадки: дерево `wt`, таблица `report.md`, журналы `logs\\`."""
    return _main_parent() / "sandbox" / f"land-{name}"


def ci_ruff(root: pathlib.Path) -> str | None:
    """Версия ruff, которую ставит CI: локальный ruff старее и правил видит меньше,
    а своя зашитая версия разошлась бы с CI при первом же подъёме."""
    for wf in sorted((root / ".github" / "workflows").glob("*.yml")):
        m = re.search(r"ruff==(\d+(?:\.\d+)+)", wf.read_text(encoding="utf-8", errors="replace"))
        if m:
            return m.group(1)
    return None


def land_precheck() -> str | None:
    """Почему посадку не начинать (None — можно): main должен совпадать с origin/main,
    иначе посадка ляжет не на то, что увидит CI, а в главном дереве не должно быть
    правок отслеживаемых файлов, иначе перевод main не пройдёт."""
    main = git("rev-parse", "--verify", "--quiet", "main")
    origin = git("rev-parse", "--verify", "--quiet", "origin/main")
    if not main:
        return "ветки main нет"
    if not origin:
        return "origin/main нет — сравнить main не с чем"
    if main != origin:
        ahead = git("rev-list", "--count", "origin/main..main")
        behind = git("rev-list", "--count", "main..origin/main")
        return (f"main {main[:8]} не равен origin/main {origin[:8]} (впереди {ahead}, позади "
                f"{behind}) — сначала запушить или подтянуть main")
    repo = main_repo()
    br = _git_in(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if br != "main":
        return f"в {repo} стоит {br}, а не main — перевести main там было бы нельзя"
    dirty = _git_in(repo, "status", "--porcelain", "--untracked-files=no").stdout.strip()
    if dirty:
        return f"в {repo} правки отслеживаемых файлов: {' '.join(dirty.split())[:120]}"
    return None


class _LandReport:
    """`report.md` посадки: шапка и строка на шаг, переписывается после каждого шага."""

    def __init__(self, home: pathlib.Path, title: str, head: str, branches: list | None = None):
        self.path = home / "report.md"
        self.title, self.head, self.rows = title, head, []
        self.branches = list(branches or [])
        # {шаг: {sha, t, hours}} — где и когда шаг прошёл зелёным: повтор задетого считает правку от него
        self.green: dict = {}
        self.tip = self.base = ""
        self.hours: list = []

    def add(self, step: str, mark: str, summary: str, secs: float, log: pathlib.Path | str | None,
            carried: dict | None = None, extra: dict | None = None) -> None:
        self.rows.append((step, mark, summary.replace("|", "/"), f"{secs:.0f} с",
                          str(log) if log else ""))
        if mark == "ок" and self.tip:
            self.green[step] = {"sha": self.tip, "t": time.time(), "hours": self.hours, "log": str(log or ""),
                                "said": summary, **(extra or {})}
        elif carried:
            self.green[step] = carried
        else:
            self.green.pop(step, None)
        print(f"  {mark:<8} {step:<22} {secs:>5.0f} с  {summary}")
        self.write()

    def write(self, tail: str = "") -> None:
        lines = [f"# {self.title}", "", self.head, "",
                 "| Шаг | Итог | Что | Время | Журнал |", "|---|---|---|---|---|"]
        lines += [f"| {s} | {m} | {w} | {t} | {lg} |" for s, m, w, t, lg in self.rows]
        if tail:
            lines += ["", tail]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        import json
        self.path.with_suffix(".json").write_text(
            json.dumps({"head": self.head, "rows": self.rows, "branches": self.branches, "tip": self.tip,
                        "base": self.base, "green": self.green}, ensure_ascii=False),
            encoding="utf-8")

    def carry(self, keep) -> None:
        """Строки прошлого запуска, которые `keep(шаг)` оставляет: продолжение посадки
        дописывает таблицу, а не начинает её заново."""
        old = _land_prev(self.path.parent)
        if not old:
            return
        self.head = old.get("head") or self.head
        self.rows = [tuple(r) for r in old.get("rows", []) if keep(r[0])]
        green = old.get("green") if isinstance(old.get("green"), dict) else {}
        self.green = {k: v for k, v in green.items() if keep(k)}


def _land_prev(home: pathlib.Path) -> dict | None:
    """`report.json` прошлого запуска посадки или None."""
    import json
    try:
        got = json.loads((home / "report.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _land_saved_branches(home: pathlib.Path) -> list:
    """Ветки прошлого запуска посадки: продолжению их не называют, а шагу same они нужны."""
    import json
    try:
        got = json.loads((home / "report.json").read_text(encoding="utf-8")).get("branches")
    except (OSError, ValueError, AttributeError):
        return []
    return [b for b in got if isinstance(b, str)] if isinstance(got, list) else []


_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_VERDICT = re.compile(r"прошло|зелёные|краснеют|красных|passed|failed|(?-i:Tests\s+\d+)|error"
                      r"|All checks|test result|Found \d+|\d+/\d+|built in", re.IGNORECASE)


def _log_verdict(log: pathlib.Path) -> str:
    """Строка итога из журнала: последняя похожая на итог, иначе последняя."""
    try:
        rows = [_ANSI.sub("", r).strip() for r in
                log.read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return "журнала нет"
    rows = [r for r in rows if r]
    hit = [r for r in rows if _VERDICT.search(r)]
    return ((hit or rows or ["(пусто)"])[-1])[:140]


def _run_logged(cmd: list, cwd: pathlib.Path, log: pathlib.Path, env: dict | None = None) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    e = child_env(env)
    e.update({"NO_COLOR": "1", "FORCE_COLOR": "0", "PYTHONIOENCODING": "utf-8"})
    with log.open("wb") as out:
        out.write(f"$ {' '.join(str(c) for c in cmd)}\n(в {cwd})\n\n".encode("utf-8"))
        out.flush()
        try:
            return subprocess.run([str(c) for c in cmd], cwd=str(cwd), env=e, stdout=out,
                                  stderr=subprocess.STDOUT).returncode
        except OSError as err:
            out.write(f"не запустилось: {err}\n".encode("utf-8"))
            return 127


def _land_gates(wt: pathlib.Path, base: str, evening: str, home: pathlib.Path,
                branches: list | tuple = (), stands: list | None = None, full: bool = True,
                day: str = LAND_DAY, mutate_from: str | None = None, mutated_at: str | None = None,
                jobs: int | None = None) -> list:
    """Ворота посадки: (ключ, функция(log) -> (ок | None — пропуск, итог)); `stands` — выбор стендов (None — все)."""
    py = wt / ".venv-desktop" / "Scripts" / "python.exe"
    if not py.is_file():
        py = pathlib.Path(sys.executable)
    devpy = wt / "scripts" / "dev.py"
    node, npm = shutil.which("node"), shutil.which("npm")
    front = wt / "frontend"
    many = ["-j", str(jobs)] if jobs else []

    def wtgit(*args: str) -> str:
        return _git_in(wt, *args).stdout.strip()

    def knows(flag: str) -> bool:
        # dev.py сводимого кода может быть старше этих ключей
        try:
            return flag in devpy.read_text(encoding="utf-8")
        except OSError:
            return False

    def sh(cmd: list, cwd: pathlib.Path = wt, env: dict | None = None):
        def gate(log: pathlib.Path):
            code = _run_logged(cmd, cwd, log, env)
            said = _log_verdict(log)
            if code == 0:
                # tsc и eslint на чистом коде молчат: последней строкой была бы команда npm
                return True, said if _VERDICT.search(said) else "чисто"
            return False, f"код {code}: {said}"
        return gate

    def comments(log: pathlib.Path):
        hits = comment_findings(base, wt)
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("\n".join(f"{p}:{ln}: {t}   [{w}]" for p, ln, t, w in hits or [])
                       + "\n", encoding="utf-8")
        if hits is None:
            return False, f"основания {base[:8]} нет"
        return not hits, f"находок {len(hits)}" if hits else "комментарии — только «почему»"

    def same(log: pathlib.Path):
        # Сверяется каждая ветка чистки от своей точки расхождения, а не сведённое целиком:
        # карта экранов, которую посадка пересобирает, несёт номера строк и после чистки
        # меняется законно. Слияние правок одной прозы без конфликта код не меняет.
        prose = [b for b in branches if prose_branch(b)]
        if not prose:
            return None, f"веток {PROSE_BRANCH}… нет"
        got: list = []
        for old, new in [(wtgit("merge-base", base, b), b) for b in prose]:
            part = prose_only(old, new, wt) if old else None
            if part is None:
                return False, f"не сравнить {old[:8] or '?'}..{new}"
            got += part
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("\n".join(f"{'проза' if ok else 'КОД':<6} {p}" + ("" if ok else f" — {w}")
                                 for p, ok, w in got) + "\n", encoding="utf-8")
        bad = [(p, w) for p, ok, w in got if not ok]
        if bad:
            return False, f"тронут код в {len(bad)} из {len(got)}: {bad[0][0]} — {bad[0][1]}"
        return True, f"только проза: файлов {len(got)}"

    def head() -> str:
        return wtgit("rev-parse", "HEAD")

    # мутация, не задетая правкой с её зелёного прогона, верна и здесь: прогон второй раз её не гонит
    mutated: dict = {"at": mutated_at} if mutated_at else {}

    def mutate(log: pathlib.Path):
        since = [] if full or not knows('_pop_opt(argv, "--since")') else ["--since", base]
        if mutate_from and knows('_pop_opt(argv, "--changed")'):
            since = ["--changed", mutate_from]
        ok, why = sh([py, devpy, "mutate", *many, *since])(log)
        if ok:
            mutated["at"] = head()
        return ok, why

    def test(log: pathlib.Path):
        # мутацию этого коммита прогон второй раз не гонит, только если она прошла здесь же;
        # упавшие наборы повторяются один раз, и итог говорит, сколько и как
        env = dict(os.environ)
        env.pop("DP_MUTATION_DONE", None)
        if mutated.get("at") == head():
            env["DP_MUTATION_DONE"] = mutated["at"]
        retry = ["--retry-failed"] if knows("--retry-failed") else []
        return sh([py, devpy, "test", *many, *retry], env=env)(log)

    def cargo(log: pathlib.Path):
        if not wtgit("diff", "--name-only", f"{base}..HEAD", "--", "shell/"):
            return None, "shell/ не тронут"
        cargo_exe = shutil.which("cargo")
        if not cargo_exe:
            return False, "cargo не найден"
        env = {**os.environ, "CARGO_TARGET_DIR": str(home / "cargo-target")}
        return sh([cargo_exe, "test"], cwd=wt / "shell", env=env)(log)

    def ruff(log: pathlib.Path):
        files = [f for f in wtgit("diff", "--name-only", "--diff-filter=d", f"{base}..HEAD",
                                  "--", "*.py").splitlines() if f]
        if not files:
            return None, "правленых .py нет"
        ver = ci_ruff(wt)
        if not ver:
            return False, "версия ruff в .github/workflows не найдена"
        uvx = shutil.which("uvx")
        if not uvx:
            return False, "uvx не найден"
        env = {**os.environ, "UV_CACHE_DIR": str(_main_parent() / "sandbox" / "uv-cache")}
        ok, why = sh([uvx, f"ruff@{ver}", "check", *files], env=env)(log)
        return ok, f"ruff {ver}, {len(files)} файлов: {why}"

    def cloud(command: str, script: str, said):
        # У облака свой прогон и своя мутация: прогон движка их не видит, а мутация облака находит
        # проверку по куску её подписи, и переименованная подпись иначе краснеет только в CI.
        def gate(log: pathlib.Path):
            if not wtgit("diff", "--name-only", f"{base}..HEAD", "--", "cloud/"):
                return None, "cloud/ не тронут"
            cpy = cloud_python(wt)
            if cpy is None:
                return False, cloud_env_missing()
            if knows("def cmd_cloud("):
                code = _run_logged([py, devpy, command, *many], wt, log)
            else:
                code = _run_logged([cpy, script], wt / "cloud", log, {**os.environ, "PYTHONUTF8": "1"})
            return code == 0, said(log) if code == 0 else f"код {code}: {said(log)}"
        return gate

    def npm_run(script: str):
        def gate(log: pathlib.Path):
            if not npm:
                return False, "npm не найден"
            return sh([npm, "run", script], cwd=front)(log)
        return gate

    def build(log: pathlib.Path):
        # стенды ниже гоняют собранный клиент, а в свежем дереве посадки его нет
        ok, why = npm_run("build")(log)
        if ok:
            fresh, said = bundle_state(wt)
            if not fresh:
                return False, f"сборка прошла, но {said}"
        return ok, why

    def vitest(log: pathlib.Path):
        entry = front / "node_modules" / "vitest" / "vitest.mjs"
        if not node or not entry.is_file():
            return False, f"нет node или {entry}"
        return sh([node, entry, "run", f"--maxWorkers={VITEST_WORKERS}"], cwd=front)(log)

    def motion(log: pathlib.Path):
        if stands is not None and "motion_check" not in stands:
            return None, "правка мимо того, что видит motion_check (выбор по файлам)"
        python = shutil.which("python") or shutil.which("py")
        if not python:
            return False, "системный Python не найден"
        logs = {key: log.with_name(f"{log.stem}-{key}.log") for key, *_ in MOTION_RUNS}
        got = motion_together(wt, python, logs, evening, day)
        log.write_text("\n".join(f"{key}: код {code}, {secs:.0f} с — {said} ({logs[key]})"
                                 for key, code, said, secs in got) + "\n", encoding="utf-8")
        hours = {"day": day, "evening": evening}
        words = {key: f"{word} ({hours[clock]})" for key, word, _a, clock in MOTION_RUNS}
        said = " · ".join(f"{words[key]} {'ок' if code == 0 else 'КРАСНОЕ'}: {said}" for key, code, said, _s in got)
        return all(code == 0 for _k, code, *_ in got), f"разом — {said}"

    def bench(log: pathlib.Path):
        names = [n for n, _ in BENCHES if n != "motion_check"]
        todo = names if stands is None else [n for n in names if n in stands]
        if not todo:
            return None, "правка мимо того, что видят стенды bench (выбор по файлам)"
        # motion_check уже прошёл своими воротами
        skip = ["motion_check", *(n for n in names if n not in todo)]
        lanes = ["--lanes"] if knows("--lanes") else []
        ok, why = sh([py, devpy, "bench", *lanes, "--skip", ",".join(skip)] if knows("--skip")
                     else [py, devpy, "bench"])(log)
        return ok, why if len(todo) == len(names) else f"{why} (по файлам: {', '.join(todo)})"

    return [
        ("comments", comments),
        ("same", same),
        ("mutate", mutate),
        ("test", test),
        ("vitest", vitest),
        ("typecheck", npm_run("typecheck")),
        ("lint", npm_run("lint")),
        ("build", build),
        ("cargo", cargo),
        ("ruff", ruff),
        ("cloud", cloud("cloud", "tests/run_tests.py", _log_verdict)),
        # итог мутации — её последняя строка: строки пар тоже похожи на итог («красных 3»)
        ("cloud-mutate", cloud("cloud-mutate", "tests/mutate.py", _log_tail)),
        ("motion", motion),
        ("bench", bench),
    ]


# Что видит шаг, кроме всего дерева: правка мимо этих путей его итог не меняет. Прогон движка, сборка,
# комментарии и ruff читают всё дерево и повторяются всегда; мутация и стенды — по своим выборам.
LAND_SEES = {"vitest": ("frontend/**",), "typecheck": ("frontend/**",), "lint": ("frontend/**",),
             "cargo": ("shell/**",), **dict.fromkeys(("cloud", "cloud-mutate"), ("cloud/**", "scripts/dev.py"))}
AFFECTED_ROW = "повтор задетого"


def _land_affected(prev: dict | None, wt: pathlib.Path, base: str, head: str, hours: list,
                   stands: list | None) -> tuple[dict | None, str, list[str]]:
    """План повтора задетого (None — весь набор), итог строкой и «почему» по шагам."""
    if not prev or not isinstance(prev.get("green"), dict) or not prev.get("tip"):
        return None, "в прошлом отчёте нет зелёных шагов с вершиной — весь набор", []
    if prev.get("base") != base:
        return None, f"main ушёл с {str(prev.get('base'))[:8]} на {base[:8]} — весь набор", []
    today, names = time.strftime("%Y-%m-%d"), [n for n, _ in BENCHES if n != "motion_check"]
    plan: dict = {"skip": {}, "mutate_from": None, "mutated_at": None, "bench": None, "cover": None}
    lines: list[str] = []
    deltas: dict = {}
    for key in LAND_STEPS:
        g = prev["green"].get(key)
        if not isinstance(g, dict) or not g.get("sha"):
            lines.append(f"{key}: повтор — в прошлый раз не зелёный")
            continue
        # наборы и стенды читают «сегодня»: зелёное вчерашнего дня сегодня ничего не доказывает
        if time.strftime("%Y-%m-%d", time.localtime(g.get("t", 0))) != today:
            lines.append(f"{key}: повтор — зелёный не сегодня")
            continue
        sha = g["sha"]
        if sha not in deltas:
            r = _git_in(wt, "diff", "--name-only", "--no-renames", f"{sha}..{head}")
            deltas[sha] = [f for f in r.stdout.splitlines() if f] if r.returncode == 0 else None
        files, since = deltas[sha], f"с {sha[:8]}"
        if files is None:
            lines.append(f"{key}: повтор — разница {since} не считается")
            continue
        why, again = None, ""
        if key in LAND_SEES:
            hit = [f for f in files if any(pathlib.PurePosixPath(f).full_match(p) for p in LAND_SEES[key])]
            why = None if hit else f"не задет {since}: правка мимо {', '.join(LAND_SEES[key])}"
            again = f"тронут {hit[0]}" if hit else ""
        elif key == "mutate":
            got = _mutation_targets(wt)
            hit_in = [f for f in files if got and f in got[0]]
            hit_t = sorted({t for _k, _e, t in (got[1] if got else []) if t and t in files})
            if got is None:
                again = "мишени мутации не прочитаны"
            elif hit_in:
                again = f"тронуты входы мутации ({', '.join(hit_in)})"
            elif hit_t:
                plan["mutate_from"], again = sha, f"мишени тронуты {since}: {', '.join(hit_t)} — `mutate --changed`"
            else:
                why, plan["mutated_at"] = f"не задет {since}: ни входов, ни мишеней мутации", head
        elif key == "motion":
            if g.get("hours") != hours:
                again = f"часы другие: было {g.get('hours')}, сейчас {hours}"
            elif "motion_check" in stand_pick(files, wt)[0]:
                again = "правка задевает то, что видит motion_check"
            else:
                why = f"не задет {since}: правка мимо того, что видит motion_check"
        elif key == "bench":
            need = names if stands is None else [n for n in names if n in stands]
            cover, pick = g.get("stands") or names, set(stand_pick(files, wt)[0])
            todo = [n for n in need if n in pick or n not in cover]
            if todo:
                plan["bench"], plan["cover"] = todo, sorted({*cover, *todo})
                again = f"задеты или не пройдены там: {', '.join(todo)}"
            else:
                why = f"не задет {since}: стенды {', '.join(need) or '—'} мимо правки"
        else:
            again = "видит всё дерево"
        if why:
            plan["skip"][key] = (why, g)
        lines.append(f"{key}: {why or 'повтор — ' + again}")
    kept = [k for k in LAND_STEPS if k in plan["skip"]]
    said = (f"с {str(prev['tip'])[:8]}: не повторяются {', '.join(kept) or 'ни одного'}; "
            f"повторяются {', '.join(k for k in LAND_STEPS if k not in plan['skip'])}")
    return plan, said, lines


def _git_in(wt: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(wt), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def _ensure_junctions(wt: pathlib.Path) -> None:
    main = main_repo()
    for rel in JUNCTIONS:
        if (main / rel).is_dir() and not os.path.lexists(wt / rel):
            _make_junction(main / rel, wt / rel)


def _land_prepare(branches: list, name: str, again: bool, report_rows: list) -> tuple:
    """Дерево посадки и сведение. (дерево, основание | None — стоп)."""
    wt = land_home(name) / "wt"
    target = f"land/{name}"
    exists = git_run("rev-parse", "--verify", "--quiet", f"refs/heads/{target}").returncode == 0
    if exists and not again:
        print(f"Ветка {target} уже есть: --again — заново от main, --resume — ворота на ней.")
        return wt, None
    if not wt.is_dir():
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = wt_add(f"land-{name}", target, None if exists else "main")
        if code != 0:
            print(out.getvalue())
            return wt, None
    else:
        st = _git_in(wt, "status", "--porcelain")
        if st.stdout.strip():
            print(f"В {wt} незакоммиченное — посадка не начнётся:\n{st.stdout}")
            return wt, None
        _ensure_junctions(wt)
    r = _git_in(wt, "checkout", "-q", "-B", target, "main")
    if r.returncode != 0:
        print((r.stderr or r.stdout).strip())
        return wt, None
    base = _git_in(wt, "rev-parse", "HEAD").stdout.strip()
    for b in branches:
        t0 = time.monotonic()
        r = _git_in(wt, "merge", "--no-ff", "--no-edit", b)
        if r.returncode != 0:
            clash = _git_in(wt, "diff", "--name-only", "--diff-filter=U").stdout.split()
            _git_in(wt, "merge", "--abort")
            why = (f"конфликт в {', '.join(clash)}" if clash else
                   ((r.stderr or r.stdout).strip().splitlines() or ["не слилось"])[-1])
            report_rows.append((f"сведение {b}", False, why + " — слияние отменено",
                                time.monotonic() - t0))
            return wt, None
        report_rows.append((f"сведение {b}", True,
                            _git_in(wt, "rev-parse", "--short", "HEAD").stdout.strip(),
                            time.monotonic() - t0))
    return wt, base


def _land_screen_map(wt: pathlib.Path, branches: list, home: pathlib.Path) -> tuple:
    """Пересборка карты экранов; изменения одних концов строк возвращаются."""
    script = wt / "scripts" / "screen_map.py"
    if not script.is_file():
        return None, "scripts/screen_map.py нет"
    log = home / "logs" / "screen-map.log"
    code = _run_logged([sys.executable, script], wt, log)
    if code != 0:
        return False, f"код {code}: {_log_verdict(log)}"
    # Изменённые — по status, не по diff: при core.autocrlf файл с одними другими
    # концами строк diff не показывает, а status держит грязным, и следующая
    # посадка отказала бы на «незакоммиченном».
    status = _git_in(wt, "status", "--porcelain", "-z").stdout.split("\0")
    changed = {e[3:] for e in status if len(e) > 3 and e[:2] != "??"}
    real = set(_git_in(wt, "diff", "--ignore-cr-at-eol", "--name-only").stdout.split())
    for f in sorted(changed - real):
        _git_in(wt, "checkout", "-q", "--", f)
    if real:
        _git_in(wt, "add", "--", *sorted(real))
        msg = home / "screen-map-msg.txt"
        msg.write_text(f"chore(map): rebuild the screen test map after merging "
                       f"{', '.join(branches)}\n", encoding="utf-8")
        r = _git_in(wt, "commit", "-q", "-F", str(msg))
        if r.returncode != 0:
            return False, (r.stderr or r.stdout).strip()[:140]
    left = _git_in(wt, "status", "--porcelain").stdout.strip()
    if left:
        return False, f"после пересборки дерево грязное: {' '.join(left.split())[:120]}"
    chk = _run_logged([sys.executable, script, "--check"], wt, log.with_name("screen-map-check.log"))
    return chk == 0, (f"пересобрана: {', '.join(sorted(real))}" if real else "карта свежая") + (
        "" if chk == 0 else " — но --check красный")


def _land_names() -> list[str]:
    box = _main_parent() / "sandbox"
    return sorted(p.parent.name.removeprefix("land-") for p in box.glob("land-*/wt") if p.is_dir())


LAND_PAUSED = 5        # код паузы `--stop-before`: не зелёное и не красное


def _land_shifted(wt: pathlib.Path, head: str, base: str) -> str | None:
    """Что сменилось, пока посадка ждала: main или её дерево; None — проверяется то же самое."""
    main_now = git("rev-parse", "main")
    if main_now != base:
        return f"main ушёл с {base[:8]} на {main_now[:8]}"
    tip = _git_in(wt, "rev-parse", "HEAD").stdout.strip()
    if tip != head:
        return f"вершина дерева посадки сменилась с {head[:8]} на {tip[:8]}"
    dirty = _git_in(wt, "diff", "--ignore-cr-at-eol", "--name-only", "HEAD").stdout.split()
    if dirty:
        return f"в дереве посадки незакоммиченное: {', '.join(dirty[:5])}"
    return None


def _passed_text(passed: list) -> str:
    return "; ".join(f"{i.get('who')} — `.\\dev {i.get('what')}`" for i in passed)[:300]


def land(branches: list, name: str, *, again: bool = False, resume: bool = False,
         skip: set | None = None, start: str | None = None, evening: str = LAND_EVENING,
         wait: bool = True, gates: list | None = None, stop_before: str | None = None,
         no_stands: str | None = None, full: bool = False, day: str = LAND_DAY, affected: bool = False,
         keep_going: bool = False, jobs: int | None = None) -> int:
    skip = skip or set()
    t_start = time.strftime("%H:%M %d.%m")
    rows: list = []
    home = land_home(name)
    prev = _land_prev(home) if affected else None
    branches = list(branches) or (_land_saved_branches(home) if resume or affected else [])
    if affected and not branches:
        print(f"--affected: в прошлом отчёте {home / 'report.json'} нет веток — назови их.")
        return 2
    prose = bool(branches) and all(prose_branch(b) for b in branches)
    if resume:
        wt = home / "wt"
        if not wt.is_dir():
            print(f"{wt} нет — нечего продолжать.")
            return 2
        base = _git_in(wt, "merge-base", "HEAD", "main").stdout.strip()
        if not _land_stands([f"{base}..HEAD"], wt, no_stands, prose):
            return 2
    else:
        why = land_precheck()
        if why:
            print(f"Посадка не начнётся: {why}.")
            return 2
        if not _land_stands([f"main...{b}" for b in branches], None, no_stands, prose):
            return 2
        wt, base = _land_prepare(branches, name, again, rows)

    keep = ((f' --no-stands "{no_stands}"' if no_stands else "") + (" --full" if full else "")
            + (f" --day {day}" if day != LAND_DAY else "") + (f" --evening {evening}" if evening != LAND_EVENING else "")
            + (" --keep-going" if keep_going else "") + (f" -j {jobs}" if jobs else ""))

    def again_cmd(key: str) -> str:
        # продолжение без тех же ключей погнало бы не тот набор стендов
        return f".\\dev land --resume --name {name} --from {key}{keep}"

    redo_cmd = f".\\dev land --again {' '.join(branches)} --name {name}{keep}"
    # починка в ветке: свести заново и повторить только то, что она могла задеть
    fix_cmd = f".\\dev land --again --affected --name {name}{keep.replace(' --full', '')}"

    rep = _LandReport(home, f"Посадка land/{name}",
                      f"Ветки: {', '.join(branches) or '(продолжение)'} · основание main "
                      f"{(base or '?')[:8]} · начато {t_start} · дерево {wt}", branches)
    for step, ok, why, secs in rows:
        rep.add(step, "ок" if ok else "КРАСНОЕ", why, secs, None)
    if base is None:
        rep.write("Стоп до ворот.")
        print(f"\nСтоп до ворот. Отчёт: {rep.path}")
        return 1
    if not resume:
        t0 = time.monotonic()
        ok, why = _land_screen_map(wt, branches, home)
        rep.add("карта экранов", "—" if ok is None else "ок" if ok else "КРАСНОЕ", why,
                time.monotonic() - t0, None)
        if ok is False:
            rep.write("Стоп: карта экранов.")
            return 1
    head = _git_in(wt, "rev-parse", "HEAD").stdout.strip()
    rep.tip, rep.base, rep.hours = head, base, [day, evening]
    stands, picked = _land_pick(wt, base, full, home)
    plan, planned, why_steps = (_land_affected(prev, wt, base, head, rep.hours, stands) if affected
                                else (None, "", []))
    bench_names = [n for n, _ in BENCHES if n != "motion_check"]
    if plan and plan["bench"] is not None:
        gate_stands, cover = [*plan["bench"], "motion_check"], plan["cover"]
    else:
        gate_stands, cover = stands, None if stands is None else [n for n in bench_names if n in stands]
    cover = None if cover is not None and set(cover) >= set(bench_names) else cover
    if gates is None:
        gates = _land_gates(wt, base, evening, home, branches, gate_stands, full, day,
                            plan["mutate_from"] if plan else None, plan["mutated_at"] if plan else None, jobs)
    keys = [k for k, _ in gates]
    for opt, key in (("--from", start), ("--stop-before", stop_before)):
        if key and key not in keys:
            print(f"{opt} {key}: нет такого шага. Есть: {', '.join(keys)}")
            return 2
    if resume:
        rerun = set(keys[keys.index(start):]) if start else set(keys)
        rep.carry(lambda step: step not in rerun and step != PICK_ROW)
    else:
        rep.head += f" · вершина {head[:8]}"
    rep.add(PICK_ROW, "—", *picked)
    if affected:
        alog = home / "logs" / "affected.log"
        alog.parent.mkdir(parents=True, exist_ok=True)
        alog.write_text("\n".join([planned, *why_steps]) + "\n", encoding="utf-8")
        rep.add(AFFECTED_ROW, "—", planned, 0, alog)
    logs = home / "logs" / time.strftime("%Y%m%d-%H%M%S")
    what = f"land {name}"
    landing = take_landing(what, wait)
    lock = take_heavy(what, wait) if landing else None
    if lock is None:
        if landing:
            landing.release()
        rep.write("Стоп: замок тяжёлых прогонов занят (--no-wait).")
        return BUSY

    def queued(got) -> float:
        if got.passed:
            rep.add("очередь", "—", f"прошли вперёд: {_passed_text(got.passed)}", got.waited, None)
        return got.waited

    # Стенды у посадки одних веток чистки пропускает только зелёный шаг same — в этом запуске
    # или в прошлом, если продолжение его не повторяет; пропущен он сам — стенды идут.
    stands_off = f"--no-stands: {no_stands}" if no_stands is not None and not prose else None
    failed: list[str] = []
    try:
        queued(landing)
        queued(lock)
        worked = yielded = 0.0
        started = start is None
        for n, (key, fn) in enumerate(gates, 1):
            started = started or key == start
            if key == stop_before and started:
                tail = f"Пауза перед «{key}» (--stop-before). Продолжить: `{again_cmd(key)}`."
                rep.write(tail)
                print(f"\n{tail}\nОтчёт: {rep.path}")
                return LAND_PAUSED
            if not started and any(r[0] == key for r in rep.rows):
                continue                                # итог прошлого запуска уже в таблице
            if not started or key in skip:
                rep.add(key, "—", "пропущено (--from)" if not started else "пропущено (--skip)",
                        0, None)
                continue
            if key in LAND_STANDS and prose and any(r[0] == "same" and r[1] == "ок" for r in rep.rows):
                stands_off = PROSE_STANDS
                rep.add(key, "—", f"пропущено: {PROSE_STANDS}", 0, None)
                continue
            if no_stands is not None and not prose and key in LAND_STANDS:
                rep.add(key, "—", f"пропущено: {no_stands}", 0, None)
                continue
            if plan and key in plan["skip"]:
                why, g = plan["skip"][key]
                rep.add(key, "—", f"{why}; там ок — {g.get('said', '')}"[:300], 0, g.get("log"), carried=g)
                continue
            if key in LAND_STANDS and "build" in failed:
                rep.add(key, "—", "не запускался: build красный, а стенды смотрят собранный клиент", 0, None)
                continue
            # уступает, пока чужого прошло не больше своего: иначе при полной очереди посадка не кончится
            if worked and yielded <= worked:
                lock = pass_heavy(lock, what)
                yielded += queued(lock)
            moved = _land_shifted(wt, head, base)
            if moved:
                cmd = redo_cmd if moved.startswith("main") else again_cmd(key)
                rep.add(key, "КРАСНОЕ", f"не запускался: {moved}", 0, None)
                rep.write(f"Стоп перед «{key}»: {moved}. Заново: `{cmd}`.")
                print(f"\nСтоп перед «{key}»: {moved}. Заново: `{cmd}`.\nОтчёт: {rep.path}")
                return 1
            log = logs / f"{n:02d}-{key}.log"
            print(f"> {key} …", flush=True)
            t0 = time.monotonic()
            try:
                ok, why = fn(log)
            except Exception as e:                      # шаг упал сам — тоже красное
                ok, why = False, f"шаг упал: {e!r}"[:140]
            worked += time.monotonic() - t0
            rep.add(key, "—" if ok is None else "ок" if ok else "КРАСНОЕ", why,
                    time.monotonic() - t0, log if log.exists() else None,
                    extra={"stands": cover} if key == "bench" else None)
            if ok is False and keep_going:
                failed.append(key)
                continue
            if ok is False:
                rep.write(f"Стоп на «{key}». Журнал: {log}. После починки в ветке — только задетое: `{fix_cmd}`; "
                          f"в дереве посадки: `{again_cmd(key)}`.")
                print(f"\nКРАСНОЕ на «{key}». Журнал: {log}\nПосле починки в ветке: {fix_cmd}\nОтчёт: {rep.path}")
                return 1
    except KeyboardInterrupt:
        rep.write("Прервано.")
        print("\nПрервано.")
        return 130
    finally:
        lock.release()
        landing.release()
    if failed:
        tail = (f"КРАСНОЕ: {', '.join(failed)}; остальные шаги прогнаны (--keep-going). После починки в ветке — "
                f"только задетое: `{fix_cmd}`; всё заново: `{redo_cmd}`.")
        rep.write(tail)
        print(f"\n{tail}\nОтчёт: {rep.path}")
        return 1
    main_now = git("rev-parse", "main")
    summary = _land_summary(name, head, base, branches, rep.rows)
    if main_now != base:
        tail = (f"Ворота зелёные, но main ушёл вперёд с {base[:8]} на {main_now[:8]} — "
                f"свести заново: `{redo_cmd}`.")
    else:
        # Перевод main и пуш — отдельными строками и руками: их решает человек, а режим
        # прав сессии режет их — обходить его изнутри посадки нельзя.
        green = ("Ворота зелёные" if stands_off is None else
                 f"Ворота зелёные без стендов экрана ({stands_off})")
        whole = _land_whole(rep.rows)
        if whole:
            full_mark_write(head, f"land {name}", whole)
            green += f"; целиком пройдены {', '.join(whole)} — в отметку для сборки"
        tail = "\n".join([
            f"{green}. Дальше — руками, по строке (main и пуш решает человек):", "",
            f"    cd {main_repo()}",
            f"    git merge --ff-only land/{name}",
            "    git push origin main",
            f"    .\\dev ci {head[:8]}",
            f"    .\\dev wt rm land-{name}"])
    rep.write(tail + "\n\n" + summary)
    print(f"\n{tail}\n\n{summary}\nОтчёт: {rep.path}")
    return 0


def _land_summary(name: str, head: str, base: str, branches: list, rows: list) -> str:
    """Готовый текст для отчёта: хеш, числа шагов, что с CI."""
    lines = ["Сводка для отчёта:",
             f"- land/{name} = `{head[:8]}` от main `{base[:8]}`; ветки: {', '.join(branches) or '—'}"]
    for step, mark, what, secs, _log in rows:
        lines.append(f"- {step}: {mark}, {what} ({secs})")
    lines.append(f"- CI: после пуша — `.\\dev ci {head[:8]}` (номер прогона и итог; перезапуск — "
                 f"только после разбора журнала)")
    return "\n".join(lines)


def cmd_land(argv: list) -> int:
    """`land <ветка> [ветка…]` — свести в `land/<имя>` от main (дерево `sandbox\\land-<имя>\\wt`)
    и прогнать ворота. `--name N` (по умолчанию — хвост первой ветки), `--again` —
    пересвести существующую, `--resume [--from шаг]` — ворота на том, что уже сведено
    (`--name`, если посадок несколько), `--skip a,b`,
    `-j N` (частей у мутаций и прогонов программы и облака; без ключа — `default_jobs()`, у облака до `CLOUD_JOBS`),
    `--stop-before шаг` (пауза: код 5), `--day ЧЧ:ММ` (`now` — настоящий час; по умолчанию `LAND_DAY`),
    `--evening ЧЧ:ММ`, `--no-wait`, `--keep-going` — после красного шага гнать остальные (стенды — если
    сборка зелёная), `--again --affected` — после починки в ветке свести заново и повторить только шаги,
    которые правка с их зелёного прогона могла задеть (`LAND_SEES`, выборы мутации и стендов; main ушёл,
    отчёта нет или он не сегодняшний — весь набор),
    `--no-stands "<причина>"` — без стендов экрана, если правка не трогает того, что они видят
    (`STAND_SEEN`); иначе отказ. Между шагами замок отпускается: кто ждал — проходит вперёд, пока
    чужого времени ушло не больше, чем своего; вторая посадка ждёт конца первой. Ветки чистки
    комментариев `cmt/…` проходят шаг same: «только проза» пропускает стенды строкой отчёта,
    тронутый код останавливает посадку.
    Правка в `cloud/` — шаги cloud и cloud-mutate: прогон и мутация облака его окружением
    (`cloud\\.venv` дерева или главного репозитория; нет его — красное).
    Стенды и мутация — по тронутому с main: стенд гонится, если правка задевает то, что он видит
    (`stand_pick`, незнакомый файл — весь набор), мутация — прогоны с тронутой мишенью; движение — днём,
    вечером и стили разом. `--full` — весь набор и мутация целиком; зелёный полный набор пишет отметку
    для сборки (`.\\dev full --verify`)."""
    no_stands, argv = _pop_opt(argv, "--no-stands")
    bad_reason = land_no_stands_reason(no_stands, argv)
    if bad_reason:
        print(bad_reason)
        return 2
    no_stands = no_stands.strip() if no_stands is not None else None
    nowait, argv = _pop_flag(argv, "--no-wait")
    full, argv = _pop_flag(argv, "--full")
    again, argv = _pop_flag(argv, "--again")
    resume, argv = _pop_flag(argv, "--resume")
    name, argv = _pop_opt(argv, "--name")
    skip, argv = _pop_opt(argv, "--skip")
    start, argv = _pop_opt(argv, "--from")
    evening, argv = _pop_opt(argv, "--evening")
    day, argv = _pop_opt(argv, "--day")
    affected, argv = _pop_flag(argv, "--affected")
    keep_going, argv = _pop_flag(argv, "--keep-going")
    stop_before, argv = _pop_opt(argv, "--stop-before")
    try:
        jobs, argv = _parse_jobs(argv)
    except ValueError as e:
        print(e)
        return 2
    for bad_hour in (motion_hour_error(day), motion_hour_error(evening, "--evening")):
        if bad_hour:
            print(bad_hour)
            return 2
    if affected and (resume or start or full):
        print("--affected сводит ветки заново и повторяет задетое: с --resume, --from и --full не бывает.")
        return 2
    again = again or affected
    old = {k: "motion" for k in ("motion-day", "motion-evening", "motion-styles")}
    if {start, stop_before, *(skip or "").split(",")} & set(old):
        print("Шаги motion-day, motion-evening и motion-styles теперь один шаг motion (тройка разом).")
    start, stop_before = old.get(start, start), old.get(stop_before, stop_before)
    skip_set = {old.get(s.strip(), s.strip()) for s in (skip or "").split(",") if s.strip()}
    bad = skip_set - set(LAND_STEPS)
    if bad:
        print(f"--skip: нет шагов {', '.join(sorted(bad))}. Есть: {', '.join(LAND_STEPS)}")
        return 2
    if start and not resume:
        resume = True
    if not argv and not resume and not (affected and name):
        print(cmd_land.__doc__)
        return 2
    if resume and argv:
        print("--resume не сводит ветки — их не нужно называть.")
        return 2
    if resume and not name:
        have = _land_names()
        if len(have) != 1:
            print(f"--resume: какую посадку? --name {' | '.join(have) or '(посадок нет)'}")
            return 2
        name = have[0]
    name = name or argv[0].rsplit("/", 1)[-1]
    if not re.fullmatch(r"[\w.-]+", name):
        print(f"Имя посадки {name!r} не годится — задай --name.")
        return 2
    if stop_before and stop_before not in LAND_STEPS:
        print(f"--stop-before: нет шага {stop_before}. Есть: {', '.join(LAND_STEPS)}")
        return 2
    return land(argv, name, again=again, resume=resume, skip=skip_set, start=start,
                evening=evening or LAND_EVENING, wait=not nowait, stop_before=stop_before,
                no_stands=no_stands, full=full, day=day or LAND_DAY, affected=affected, keep_going=keep_going,
                jobs=jobs)


# ---------- ci ----------
#
# После пуша: номер прогона CI этого коммита и его итог. Перезапуска здесь нет
# намеренно: красное, перезапущенное вслепую, зеленеет случайно и прячет поломку.

def _gh(*args: str) -> subprocess.CompletedProcess:
    gh = shutil.which("gh")
    if not gh:
        return subprocess.CompletedProcess(["gh"], 127, "", "gh не найден")
    return subprocess.run([gh, *args], cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


CI_GREEN = ("success", "skipped", "neutral")


def cmd_ci(argv: list) -> int:
    """`ci [коммит]` (по умолчанию origin/main) — прогоны CI этого коммита и их итог.
    Код 0 — зелёные, 1 — есть красный, 4 — ещё идут, 2 — сказать нечего."""
    import json
    ref = argv[0] if argv else "origin/main"
    sha = git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}") or ref
    r = _gh("run", "list", "--commit", sha, "--limit", "30",
            "--json", "databaseId,workflowName,status,conclusion,url,event")
    if r.returncode != 0:
        print(f"gh run list не ответил: {(r.stderr or r.stdout).strip()[:200]}")
        return 2
    runs = json.loads(r.stdout or "[]")
    if not runs:
        print(f"Прогонов CI для {sha[:8]} нет — пуш дошёл до GitHub?")
        return 2
    red = going = 0
    for run in runs:
        rid, st, c = run["databaseId"], run.get("status"), run.get("conclusion") or ""
        mark = "идёт" if st != "completed" else "зелёный" if c in CI_GREEN else f"КРАСНЫЙ ({c})"
        print(f"#{rid} {run.get('workflowName')}: {mark} — {run.get('url')}")
        if st != "completed":
            going += 1
        elif c not in CI_GREEN:
            red += 1
            v = _gh("run", "view", str(rid), "--json", "jobs")
            try:
                jobs = json.loads(v.stdout or "{}").get("jobs", [])
            except ValueError:
                jobs = []
            for j in jobs:
                if (j.get("conclusion") or "") not in (*CI_GREEN, ""):
                    print(f"    ✗ {j.get('name')}: {j.get('conclusion')}")
            print(f"    журнал упавшего: gh run view {rid} --log-failed")
    if red:
        print("\nКрасный CI: сперва журнал и причина; перезапуск вслепую не чинит.")
        return 1
    if going:
        print(f"\nЕщё идут: {going}. Итог — тем же `.\\dev ci {sha[:8]}` позже.")
        return 4
    print(f"\nCI {sha[:8]}: все прогоны зелёные.")
    return 0


# ---------- heavy ----------

# Стенды, которые пускают рядом друг с другом: каждый прогнан в паре без ложного красного. Что меряет время
# и плавность (bench, motion_check, loader_hold), идёт одно; не названное здесь — тоже.
LIGHT_STANDS = ("card_fit", "dash_shots", "look_sweep", "mount_sweep", "profile_save_stand", "shift_sweep",
                "spa_nav", "url_state_f5")
NOT_RUN = 2          # код стенда «не начинал»: отказ или ошибка в ключах, повторять нечего


def _script_at(words: list[str]) -> int | None:
    """Место скрипта в команде `python [-u] [-X …] <скрипт> …`; не такая команда — None."""
    if not words or not re.fullmatch(r"py(thon)?[\d.]*(\.exe)?", pathlib.Path(words[0]).name.lower()):
        return None
    at = 1
    while at < len(words) and words[at] in ("-u", "-X"):
        at += 2 if words[at] == "-X" else 1
    return at if at < len(words) and not words[at].startswith("-") else None


def light_stand(cmd: list, cwd: pathlib.Path) -> str | None:
    """Имя лёгкого стенда ЭТОГО дерева, если команда — он и ничего больше; всё неузнанное — тяжёлое."""
    words = [str(c) for c in cmd]
    at = _script_at(words)
    # `--pair` ломает копию программы и ждёт красного: в паре со вторым стендом это не проверено
    if at is None or "--pair" in words:
        return None
    script = (cwd / words[at]).resolve()
    known = script.stem in LIGHT_STANDS and script == (ROOT / "scripts" / f"{script.stem}.py").resolve()
    return script.stem if known else None


# Стенд с этим ключом сверяет свои условия (ключи, паспорт «до», засев, правила пар) и выходит, не поднимая Edge:
# отказ, известный заранее, приходит до очереди, а не после часа ожидания.
READY = "--ready"


def stand_ready(cmd: list, cwd: pathlib.Path) -> int | None:
    """Код отказа стенда экрана до очереди (клиент, условия `--ready`); None — готов или это не стенд."""
    words = [str(c) for c in cmd]
    at = _script_at(words)
    if at is None:
        return None
    script = (cwd / words[at]).resolve()
    if script.parent.name != "scripts" or script.stem not in {*(n for n, _ in BENCHES), *LIGHT_STANDS}:
        return None
    if not _need_bundle(script.parents[1]):
        return NOT_RUN
    try:
        own = f'"{READY}"' in script.read_text(encoding="utf-8")
    except OSError:
        return None
    if not own:
        return None
    t0 = time.monotonic()
    r = subprocess.run([*words, READY], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=child_env({**os.environ, "PYTHONIOENCODING": "utf-8"}))
    secs = time.monotonic() - t0
    if r.returncode != 0:
        print(f"Стенд {script.stem} не встаёт в очередь — условия не сошлись (код {r.returncode}, {secs:.0f} с):")
        print((r.stdout + r.stderr).rstrip())
        return r.returncode
    print(f"Условия стенда {script.stem} сошлись ({secs:.0f} с).")
    return None


def light_run(what: str, wait: bool, fn) -> int:
    """`fn(попытка)` на месте лёгкого стенда. Красное в паре повторяется один раз в одиночку, и сказаны оба итога."""
    lock = take_heavy(what, wait, light=True)
    if lock is None:
        return BUSY
    try:
        code = fn(1)
    finally:
        lock.release()
    if not lock.mate:
        return code
    mate = f"{lock.mate.get('who')} — `.\\dev {lock.mate.get('what')}`"
    if code in (0, NOT_RUN):
        print(f"Шёл в паре: {mate}.")
        return code
    print(f"\nКРАСНОЕ В ПАРЕ, код {code}. Рядом шёл: {mate}. Повторяю один раз в одиночку.", flush=True)
    alone = take_heavy(f"{what} (повтор в одиночку)", wait)
    if alone is None:
        print("Повтора не было: замок занят, а ждать не велено (--no-wait). Итог — красное в паре.")
        return code
    try:
        again = fn(2)
    finally:
        alone.release()
    print(f"\nИТОГ: в паре — красное (код {code}), повтор в одиночку — "
          + ("зелёный. Красное первого прогона напечатано выше: либо помешал сосед, либо стенд шаток."
             if again == 0 else f"тоже красный (код {again})."))
    return again


def cmd_heavy(argv: list) -> int:
    """`heavy [--no-wait] [--alone] <команда…>` — любая команда под замком тяжёлых прогонов
    (пробник нагрузки, свой стенд headless-Edge), в текущей папке. Лёгкий стенд этого дерева
    (`LIGHT_STANDS`) делит замок с одним таким же; красное в паре повторяется один раз в одиночку.
    `--alone` — замер: никого рядом, ни лёгкого стенда, ни коротких (`quick`)."""
    keys = set()
    while argv and argv[0] in ("--no-wait", "--alone"):
        keys.add(argv[0])
        argv = argv[1:]
    nowait, alone = "--no-wait" in keys, "--alone" in keys
    if not argv:
        print(cmd_heavy.__doc__)
        return 2
    what, cwd = " ".join(["heavy", *map(str, argv)]), pathlib.Path.cwd()
    refused = stand_ready(argv, cwd)
    if refused is not None:
        return refused
    if alone or not light_stand(argv, cwd):
        return heavy_run(what, not nowait, lambda: run(list(argv), cwd=cwd), alone)
    # имя профиля Edge у стенда постоянное: два одинаковых в одном TEMP вели бы один браузер
    box = _runs_dir("dev-light")
    code = light_run(what, not nowait, lambda n: run(list(argv), cwd=cwd, tmp=box / str(n)))
    if code == 0:
        shutil.rmtree(box, ignore_errors=True)
    return code


# ---------- check ----------

# Что едет в exe: бандл, который сборка собирает из frontend/src, модели зубов рядом с ним, оболочка Tauri
# и мастер установки.
SHIPPED = ("bot/", "frontend/src/", "frontend/models/", "frontend/package.json", "frontend/vite.config.ts",
           "shell/", "installer/")

# …кроме тестов клиента: лежат в frontend/src, но в бандл не едут. Шаблоны — с glob-магией pathspec:
# без неё `**/` значит «хоть одна папка», и тест прямо в src/ молча ушёл бы в счёт.
CLIENT_TESTS = ("frontend/src/**/*.test.*", "frontend/src/test/**")
# …и кроме стендов оболочки: shell/dev/ — подставной движок, запуск из
# исходников, стенд сторожа; cargo их не собирает, в выпуск они не едут.
SHELL_STANDS = ("shell/dev/**",)

# Что видят стенды экрана: клиент, его статика, голова каркаса React (`layout.react_shell`) с соседями,
# которые доезжают до экрана (тема, шрифты и голова страницы, баннеры, значки, тексты, подписи), и
# оболочка — окно, в котором клиника видит экраны, ближе стендов к нему проверки нет. Лишний прогон
# стендов дешевле пропущенного прыжка экрана. Посадка пропускает стенды (`--no-stands`) только у правки
# мимо этих путей. Шаблоны — pathspec git.
STAND_SEEN = ("frontend/", "shell/", "bot/app/static/", "bot/app/core/layout*", "bot/app/core/theme.py",
              "bot/app/core/pages.py", "bot/app/core/banners.py", "bot/app/core/icons.py",
              "bot/app/core/messages.py", "bot/app/core/labels.py")


# Стенд видит то, что импортирует из `scripts/` и `tests/` (`stand_closure`); мимо всех — `STAND_BLIND`; прочее —
# весь набор: лишний прогон дешевле пропущенного прыжка. Других скриптов стенды не запускают.
STAND_BLIND = ("cloud/**", "docs/**", ".github/**", "*.md", *CLIENT_TESTS, "tests/*.py", "scripts/*.py")
# Запускает стенды сам: его правка проверяется полным набором.
STAND_RUNNER = ("scripts/dev.py",)


_CLOSURES: dict = {}


def stand_closure(root: pathlib.Path = ROOT) -> dict[str, set[str]]:
    """{стенд `BENCHES`: файлы `scripts/` и `tests/`, которые он импортирует, с ним самим}."""
    paths = sorted(p for d in ("tests", "scripts") for p in (root / d).glob("*.py"))
    # разбор всех файлов — секунды; ключ — имена, время и размер, правка файла его меняет
    key = (str(root), tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in paths))
    if key not in _CLOSURES:
        _CLOSURES.clear()
        _CLOSURES[key] = _closure(root, paths)
    return {k: set(v) for k, v in _CLOSURES[key].items()}


def _closure(root: pathlib.Path, paths: list) -> dict[str, set[str]]:
    local = {p.stem: f"{p.parent.name}/{p.name}" for p in paths}
    edges: dict[str, set[str]] = {}
    for rel in local.values():
        try:
            tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, ValueError):
            edges[rel] = set(local.values())            # не разобрать — видит всё
            continue
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
                names.add(n.module.split(".")[0])
        edges[rel] = {local[x] for x in names if x in local}
    out = {}
    for name, _ in BENCHES:
        seen, todo = set(), [f"scripts/{name}.py"]
        while todo:
            rel = todo.pop()
            if rel not in seen:
                seen.add(rel)
                todo += edges.get(rel, ())
        out[name] = seen
    return out


def stand_pick(files: list[str], root: pathlib.Path = ROOT) -> tuple[list[str], list[str]]:
    """Стенды `BENCHES`, которые видят `files`, и строки «почему»; незнакомый файл — весь набор."""
    names = [n for n, _ in BENCHES]
    seen = stand_closure(root)
    pick, why = set(), []
    for f in files:
        own = [n for n in names if f in seen[n]]
        if f in STAND_RUNNER or not own and not any(pathlib.PurePosixPath(f).full_match(p) for p in STAND_BLIND):
            return names, [f"{f} — весь набор"]
        if own:
            pick.update(own)
            why.append(f"{f} — {', '.join(own)}")
    return [n for n in names if n in pick], why


def stand_files(ranges: list[str], cwd: pathlib.Path | None = None) -> tuple[list[str], str]:
    """Файлы диапазонов git, которые видят стенды экрана, и ошибка git ("" — её нет)."""
    seen: list[str] = []
    for rng in ranges:
        r = git_run("diff", "--name-only", rng, "--", *STAND_SEEN, cwd=cwd)
        if r.returncode != 0:
            return seen, f"{rng}: {(r.stderr or r.stdout).strip()[:140]}"
        seen += [f for f in r.stdout.splitlines() if f and f not in seen]
    return seen, ""


def shipped_areas() -> str:
    """Папки содержания выпуска — для строки проверки, из SHIPPED (не описанием)."""
    return ", ".join(dict.fromkeys(p.split("/")[0] + "/" for p in SHIPPED))


def shipped_pathspecs() -> list[str]:
    """Pathspec содержания выпуска: SHIPPED без тестов клиента и стендов оболочки."""
    return [*SHIPPED, *(f":(exclude,glob){p}" for p in (*CLIENT_TESTS, *SHELL_STANDS))]


NOTES_JSON = "bot/app/noutati.json"


def shipped_change(base: str, head: str = "HEAD") -> tuple[list[str], int, set, bool]:
    """Что едет в exe с `base`: строки `numstat`, сколько тестов вычтено, файлы подъёма
    версии и «только проза» — правка одних комментариев выпуска не просит, код тот же."""
    stat, tests = shipped_since(base, head)
    bumped = {l.split("\t")[2].replace("\\", "/") for l in stat
              if l.split("\t")[2].replace("\\", "/") in BUMP_FILES and l.split("\t")[:2] == ["1", "1"]}
    # запись «Ce e nou» пишется к каждому выпуску вместе с номером: повода выпускать она не даёт
    bumped |= {NOTES_JSON for l in stat if l.split("\t")[2].replace("\\", "/") == NOTES_JSON}
    prose = False
    if len(bumped) < len(stat):
        verdicts = prose_only(base, head, paths=shipped_pathspecs(), skip=frozenset(bumped), stop=True)
        prose = bool(verdicts) and all(ok for _p, ok, _w in verdicts)
    return stat, tests, bumped, prose


# Подъём версии — строка в version.py и её эхо в package.json (sync_version): сам по себе он не содержание.
BUMP_FILES = ("bot/app/version.py", "frontend/package.json")


def shipped_since(base: str, head: str = "HEAD") -> tuple[list[str], int]:
    """Строки `numstat` того, что едет в exe, между base и head — и сколько
    файлов тестов клиента и стендов оболочки изменилось там же мимо счёта."""
    skip = (*CLIENT_TESTS, *SHELL_STANDS)
    stat = git("diff", "--numstat", f"{base}..{head}", "--", *shipped_pathspecs())
    tests = git("diff", "--name-only", f"{base}..{head}", "--",
                *(f":(glob){p}" for p in skip))
    return [l for l in stat.splitlines() if l.strip()], len(tests.splitlines())


# ---------- full ----------

# Посадка гонит стенды и мутацию по тронутому, весь набор — перед сборкой: отметка коммита помнит, какие части
# прошли целиком (посадка, которой выбор дал всё, или `full`), и `Build-Installer.ps1` без всех частей не собирает.

FULL_PARTS = ("mutate", "motion", "bench")


def full_marks() -> pathlib.Path:
    return _main_parent() / "sandbox" / "full-gates"


def _full_mark(path: pathlib.Path) -> dict:
    import json
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) and isinstance(got.get("parts"), dict) else {}


def full_mark_write(commit: str, by: str, parts: list) -> pathlib.Path:
    """Дописать коммиту части, прошедшие целиком; прежние части отметки остаются."""
    import json
    path = full_marks() / f"{commit}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    got = _full_mark(path).get("parts", {})
    got.update({k: f"{by}, {time.strftime('%Y-%m-%d %H:%M')}" for k in parts})
    path.write_text(json.dumps({"commit": commit, "parts": got}, ensure_ascii=False, indent=1), encoding="utf-8")
    return path


def _land_whole(rows: list) -> list[str]:
    """Части `FULL_PARTS`, которые посадка прошла целиком: зелёные и без выбора по тронутому."""
    got = {r[0]: r for r in rows}
    part = {"mutate": "по тронутому", "motion": "", "bench": "по файлам"}
    return [k for k in FULL_PARTS if k in got and got[k][1] == "ок" and not (part[k] and part[k] in got[k][2])]


def bump_only(old: str, new: str) -> bool:
    """Между коммитами — только подъём версии (строка в каждом из `BUMP_FILES`) и запись «Ce e nou»."""
    stat = [l.split("\t") for l in git("diff", "--numstat", old, new).splitlines() if l.strip()]
    # запись идёт тем же коммитом, что номер (RELEASE.md, шаг 2), а сторожей и стендов текст не меняет
    return bool(stat) and all(s[2].replace("\\", "/") == NOTES_JSON
                              or s[:2] == ["1", "1"] and s[2].replace("\\", "/") in BUMP_FILES for s in stat)


def full_done(ref: str = "HEAD") -> tuple[dict, str]:
    """{часть: кто и когда} для коммита `ref` — его отметки и отметки предков, от которых только подъём версии."""
    sha = git("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if not sha:
        return {}, ""
    done: dict = {}
    marks = sorted(full_marks().glob("*.json"), key=lambda m: (m.stem != sha, -m.stat().st_mtime))
    for mark in marks:
        old = mark.stem
        if old != sha and (git_run("merge-base", "--is-ancestor", old, sha).returncode != 0
                           or not bump_only(old, sha)):
            continue
        for k, v in _full_mark(mark).get("parts", {}).items():
            done.setdefault(k, f"{v} на {old[:8]}")
    return done, sha


def full_covers(ref: str = "HEAD") -> tuple[bool, str]:
    """Прошёл ли коммит `ref` весь набор: каждая часть `FULL_PARTS` — на нём или на предке до подъёма версии."""
    done, sha = full_done(ref)
    if not sha:
        return False, f"коммита {ref} нет"
    miss = [k for k in FULL_PARTS if k not in done]
    if not miss:
        return True, "весь набор пройден: " + "; ".join(f"{k} — {done[k]}" for k in FULL_PARTS)
    return False, (f"на {sha[:8]} целиком не пройдены: {', '.join(miss)} — `.\\dev full` "
                   f"(гонит только их; посадка гонит только тронутое)")


def _full_tools() -> tuple[str | None, str | None]:
    return system_python(), shutil.which("npm")


def cmd_full(argv: list) -> int:
    """Весь набор перед сборкой: недостающие части отметки, каждая под замком; зелёная — в отметку коммита."""
    verify, argv = _pop_flag(argv, "--verify")
    if verify:
        ok, why = full_covers(argv[0] if argv else "HEAD")
        print(why)
        return 0 if ok else 1
    nowait, argv = _pop_flag(argv, "--no-wait")
    if git("status", "--porcelain", "--untracked-files=no"):
        print("Дерево грязное: отметка ставится коммиту, а проверялось бы не то, что в нём.")
        return 2
    done, head = full_done()
    todo = [k for k in FULL_PARTS if k not in done]
    python, npm = _full_tools()
    if {"motion", "bench"} & set(todo) and (not python or not npm):
        print("Стендам нужны системный Python и npm (сборка клиента).")
        return 2
    for k in FULL_PARTS:
        print(f"  {k}: " + (f"пройдено — {done[k]}" if k in done else "гнать"))
    if not todo:
        print("Весь набор уже пройден на этом коммите.")
        return 0
    folder = full_marks() / "logs" / f"{head[:8]}-{time.strftime('%Y%m%d-%H%M%S')}"
    names = [n for n, _ in BENCHES if n != "motion_check"]
    logs = {key: folder / f"motion-{key}.log" for key, *_ in MOTION_RUNS}

    def motion() -> int:
        got = motion_together(ROOT, python, logs, LAND_EVENING)
        for key, code, said, secs in got:
            print(f"  {'OK ' if code == 0 else 'RED'} {key:<8} {secs:>5.0f} с  {said}")
        return 0 if all(code == 0 for _k, code, *_ in got) else 1

    steps = {"build": lambda: run([npm, "run", "build"], cwd=ROOT / "frontend"),
             "mutate": lambda: run_mutate_parts(default_jobs()),
             "motion": motion,
             "bench": lambda: _bench_body(python, [(n, d) for n, d in BENCHES if n in names], True)}
    # стенды смотрят собранный клиент: сборка — перед ними, сама в отметку не идёт
    plan = (["build"] if {"motion", "bench"} & set(todo) else []) + todo
    secs = []
    for key in plan:
        print(f"\n> {key} …", flush=True)
        t0 = time.monotonic()
        code = heavy_run(f"full {key} {head[:8]}", not nowait, steps[key])
        secs.append(f"{key} {time.monotonic() - t0:.0f} с")
        if code != 0:
            print(f"\nКРАСНОЕ на «{key}» (код {code}) — в отметку не идёт.")
            return 1
        if key == "build":
            continue
        if git("rev-parse", "HEAD") != head or git("status", "--porcelain", "--untracked-files=no"):
            print("Пока шёл набор, коммит или дерево сменились — отметки нет.")
            return 1
        full_mark_write(head, "dev full", [key])
    print("\n" + "; ".join(secs) + f"\nВесь набор зелёный: отметка {full_marks() / (head + '.json')}")
    return 0


def notes_entry(ver: str) -> tuple[bool, str]:
    """Есть ли в файле описаний запись версии с главным и пунктами — и строка для `say`."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from bot.app.core import noutati
    try:
        e = noutati.entry(ver, noutati.read())
    except (OSError, ValueError) as err:
        return False, f"{NOTES_JSON} не читается: {err}"
    if e and e["main"] and e["items"]:
        return True, f"«Ce e nou» {ver}: главное и пунктов {len(e['items'])}"
    return False, (f"в {NOTES_JSON} нет записи {ver} с главным и пунктами — окно «Ce e nou» "
                   f"и описание выпуска берутся оттуда (RELEASE.md, шаг 2)")


def cmd_check(argv: list) -> int:
    """Предполётная проверка релизной лестницы. Отвечает «чего не хватает»
    ДО сборки, а не на третьем её шаге."""
    print("Готовность к релизу\n")
    ok = True

    dirty = git("status", "--porcelain")
    ok &= say(not dirty, "дерево чистое" if not dirty else
              f"дерево грязное — Build-Installer откажет:\n"
              + "\n".join("          " + l for l in dirty.splitlines()))

    ahead = git("rev-list", "--count", "origin/main..main").strip()
    ok &= say(ahead == "0", "всё запушено" if ahead == "0" else
              f"не запушено коммитов: {ahead} — тег повиснет на origin/main "
              f"и опишет НЕ ТОТ код")

    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', VERSION_PY.read_text(encoding="utf-8"))
    ver = m.group(1) if m else ""
    three = bool(re.fullmatch(r"\d+\.\d+\.\d+", ver))
    ok &= say(three, f"APP_VERSION = {ver}" if three else
              f"APP_VERSION = {ver!r} — нужны ровно три числа")

    covered, said = full_covers()
    ok &= say(covered, said + ("" if covered else " — Build-Installer откажет"))

    # версию дублируют package.json и ресурс свойств exe: разъезд не мешает ни сборке, ни прогону,
    # он виден только в свойствах файла
    from sync_version import check as _ver_check
    drift = _ver_check()
    ok &= say(not drift, "версия одна у движка, клиента и свойств exe"
              if not drift else "версии разошлись:\n"
              + "\n".join("          " + x for x in drift))

    # запись пишется вместе с номером (RELEASE.md, шаг 2): из неё окно «Ce e nou» и описание выпуска
    if three:
        ok &= say(*notes_entry(ver))

    # теги без «v» безобидны, пока `git push --tags` не утащит их на origin; [ок] с оговоркой, а не [!!]:
    # красное на необязательном перестают читать
    stray = [t for t in git("tag", "--list").split()
             if re.fullmatch(r"\d+\.\d+\.\d+", t)]
    if stray:
        say(True, f"локальные теги без «v»: {', '.join(sorted(stray))} — "
                  f"отправлять тег ПОИМЁННО (git push origin vX.Y.Z), "
                  f"«--tags» утащит и их")

    # тег позади HEAD — норма между релизами: [!!] горел бы каждый день, и его перестали бы читать;
    # красное — только тег на ветке, которой в HEAD нет
    bump = False
    if three:
        tag = f"v{ver}"
        at = git("rev-list", "-n", "1", tag).strip()
        head = git("rev-parse", "HEAD").strip()
        if not at:
            say(True, f"тега {tag} ещё нет — создать после сборки, "
                      f"на тот коммит, из которого собрано")
        elif at == head:
            say(True, f"тег {tag} на HEAD — собрано будет ровно это")
        elif git("rev-list", "--count", f"HEAD..{tag}").strip() == "0":
            n = git("rev-list", "--count", f"{tag}..HEAD").strip()
            bump = True
            say(True, f"{ver} уже выпущена, сверху коммитов: {n}")
        else:
            ok &= say(False, f"тег {tag} стоит на {at[:7]}, и этого коммита нет "
                             f"в HEAD {head[:7]} — тег описывает другую ветку")

    # что едет — SHIPPED выше; «пусто» сразу после релиза — норма, поэтому [ок], а вычтенные тесты — числом.
    # Только теги версий: голый `describe --tags` назвал бы выпуском архивный тег.
    base = git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*").strip()
    empty = False
    if base:
        stat, tests, bumped, prose = shipped_change(base)
        only_bump = bool(stat) and len(bumped) == len(stat)
        empty = not stat or only_bump or prose
        skipped = f" (тесты клиента и стенды оболочки не в счёт: {tests})" if tests else ""
        areas = shipped_areas()
        say(True, (f"в содержании выпуска ({areas}) с {base} изменений нет" if not stat else
                   f"с {base} только подъём версии"
                   + (" и запись «Ce e nou»" if NOTES_JSON in bumped else "") if only_bump else
                   f"в содержании выпуска ({areas}) с {base} изменено файлов: {len(stat)} — "
                   f"только проза, код тот же (`.\\dev same {base}..HEAD`)" if prose else
                   f"в содержании выпуска ({areas}) с {base} изменено файлов: {len(stat)}")
            + skipped)

    # Комментарии того, что войдёт в выпуск: с последнего тега, вместе с рабочим деревом.
    if base:
        hits = comment_findings(base)
        if hits:
            ok &= say(False, f"комментарии с {base}: находок {len(hits)} (знаки, имена, даты, "
                             f"коды этапов, многословие) — `.\\dev comments {base}`")
        elif hits is not None:
            say(True, f"комментарии с {base} — только «почему»")

    print()
    if not ok:
        print("Сначала закрыть отмеченное [!!] — иначе лестница сломается "
              "на середине.")
    elif empty:
        print(f"⛔ Выпускать нечего: программа не менялась с {base}. Такой релиз "
              f"повёз бы\n   клинике 30 МБ ради новой строки версии, канарейке "
              f"нечего было бы\n   проверять руками, а откатить нельзя — релизы "
              f"только вперёд.")
    elif bump:
        print(f"К работе готов. Перед РЕЛИЗОМ поднять APP_VERSION: {ver} уже "
              f"выпущена, и сборка из этого кода назвалась бы её именем.")
    else:
        print("Можно собирать:  powershell -File Build-Installer.ps1")
        print("Прогон перед этим:  .\\dev test")
    return 0 if ok else 1


# ---------- comments ----------
#
# Правило комментариев (только «почему»: без знаков, имён, дат и кодов этапов)
# в новом коде нарушалось, а проверка была ручным grep по всей строке, и он
# путал дату в данных теста с датой истории. Здесь смотрится
# только то, что читают как прозу: комментарии, docstring'и и имена тестов.

COMMENT_DIRS = ("bot", "shell/src", "frontend/src", "scripts", "tests", "cloud")
COMMENT_BASE = "origin/main"

_COMMENT_RULES = (
    ("знак", re.compile("⛔|⚠|⭐")),
    ("имя", re.compile(r"Олег|\bOleg\b|координатор", re.IGNORECASE)),
    ("дата", re.compile(r"(?<![\w.])(?:0?[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])"
                        r"(?:\.(?:20)?\d\d)?(?![\w]|\.\d)"
                        r"|\(20\d\d\)|(?<![\w.])20\d\d-[01]\d-[0-3]\d(?!\d)")),
    ("код этапа", re.compile(r"(?:[Вв]ыпуск\w*|[Вв]олн\w*|[Лл]ини[яиюей]\w*)\s+"
                             r"(?:[А-Я]|[A-Z]\d?|\d+[а-яa-z]?)(?![\w.])")),
)

# Дата образцом вывода («marți 08.12, 10:00») или днём засева («суббота 28.11.2026»)
# — данные, а не история: в кавычках или после дня недели она не находка.
_QUOTED = re.compile(r"«[^»\n]*»|`[^`\n]*`|\"[^\"\n]*\"|'[^'\n]*'")
_WEEKDAY_DATE = re.compile(
    r"(?:понедельник|вторник|сред[аеу]|четверг|пятниц[аеу]|суббот[аеу]|воскресенье"
    r"|luni|marți|miercuri|joi|vineri|sâmbătă|duminică|\b(?:lu|ma|mi|jo|vi|sâ|du)\b)"
    r",?\s+\d{1,2}\.\d{2}(?:\.\d{2,4})?", re.IGNORECASE)


def _rule_hits(seg: str) -> list[str]:
    out = []
    for name, rule in _COMMENT_RULES:
        probe = _WEEKDAY_DATE.sub("", _QUOTED.sub("", seg)) if name == "дата" else seg
        if rule.search(probe):
            out.append(name)
    return out


_C_LIKE = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".rs", ".css"}
_HASH = {".ps1", ".psm1", ".yml", ".yaml", ".toml", ".sh", ".cfg", ".ini"}
# обратная косая — только началом пары `\\.`: иначе её съедают обе ветви, и строка без закрывающей кавычки
# разбирается экспонентой (CodeQL py/redos)
_JS_TEST = re.compile(r"\b(?:it|test|describe)(?:\.\w+)*\s*\(\s*(['\"`])((?:\\.|(?!\1)[^\\\n])*)\1")


def _py_text(node) -> bool:
    return isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str))


def _py_prose_nodes(tree):
    """Проза дерева Python по порядку обхода: ("doc", тело, Expr) — docstring модуля, класса
    или функции; ("label", узел, строка) — метка `res.ok/check("…")` и имя набора `("…", suite_x)`."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and _py_text(first.value):
                yield "doc", node, first
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr in ("ok", "check") and node.args and _py_text(node.args[0])):
            yield "label", node, node.args[0]
        elif (isinstance(node, ast.Tuple) and len(node.elts) == 2 and _py_text(node.elts[0])
              and isinstance(node.elts[1], (ast.Attribute, ast.Name))
              and (getattr(node.elts[1], "attr", None) or getattr(node.elts[1], "id", ""))
              .startswith("suite")):
            yield "label", node, node.elts[0]


def _scan_py(text: str) -> tuple[dict, set, set]:
    """Куски прозы по строкам (комментарии, docstring'и, метки проверок, имена наборов),
    строки комментариев и строки кода."""
    import tokenize
    out: dict = {}
    lines = text.splitlines()
    cmt: set = set()

    def add(ln: int, seg: str) -> None:
        out.setdefault(ln, []).append(seg)

    def code(skip: set) -> set:
        return {i for i, l in enumerate(lines, 1)
                if l.strip() and i not in skip and not l.lstrip().startswith("#")}

    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type == tokenize.COMMENT:
                add(tok.start[0], tok.string)
                cmt.add(tok.start[0])
    except (tokenize.TokenError, SyntaxError):
        return {i: [l] for i, l in enumerate(lines, 1)}, set(), code(set())
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return out, cmt, code(set())

    def add_node(node) -> None:
        # сам литерал, а не строка целиком: рядом с меткой проверки стоят её данные;
        # и без своих кавычек — иначе он весь читался бы цитатой
        if isinstance(node, ast.Constant):
            body = node.value
        else:
            body = ast.get_source_segment(text, node) or ""
            body = re.sub(r"^[A-Za-z]*(\"\"\"|'''|\"|')|(\"\"\"|'''|\"|')$", "", body)
        for k, part in enumerate(body.split("\n")):
            add(node.lineno + k, part)

    doc: set = set()
    for kind, _owner, node in _py_prose_nodes(tree):
        add_node(node)
        if kind == "doc":
            doc.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return out, cmt | doc, code(doc)


_RUST_RAW = re.compile(r'[bc]?r(#*)"')


def _c_spans(text: str, ext: str) -> list:
    """Куски C-подобного текста: ("c", начало, конец) — комментарий, ("s", …) — строка, regexp, символ Rust."""
    spans: list = []
    _c_lex(text, 0, ext, spans)
    return spans


def _c_lex(text: str, i: int, ext: str, spans: list, inner: bool = False) -> int:
    """Разбор с позиции `i`; `inner` — код подстановки `${…}`: → позиция её закрывающей `}`."""
    n = len(text)
    rust, css = ext == ".rs", ext == ".css"
    js = not rust and not css
    prev = "{" if inner else ""
    depth = 0
    while i < n:
        c = text[i]
        two = text[i:i + 2]
        if two == "//" and not css:
            j = text.find("\n", i)
            j = n if j < 0 else j
            spans.append(("c", i, j))
            i = j
            continue
        if two == "/*":
            j = _block_end(text, i, rust)
            spans.append(("c", i, j))
            i = j
            continue
        # `//` в сырой строке Rust, прочитанный комментарием, пустил бы правку строки как прозу
        if rust and c in "rbc" and not (i and (text[i - 1].isalnum() or text[i - 1] == "_")):
            m = _RUST_RAW.match(text, i)
            if m:
                j = text.find('"' + m.group(1), m.end())
                end = n if j < 0 else j + 1 + len(m.group(1))
                spans.append(("s", i, end))
                i, prev = end, '"'
                continue
        if rust and c == "'":
            m = re.match(r"'(?:\\.[^']*|[^\\'\n])'", text[i:i + 12])
            if m:
                spans.append(("s", i, i + len(m.group(0))))
            i += len(m.group(0)) if m else 1
            prev = "'"
            continue
        if js and c == "`":
            i, prev = _template(text, i, ext, spans), "`"
            continue
        if c in "\"'`":
            j = i + 1
            while j < n and text[j] != c:
                if text[j] == "\\":
                    j += 1
                elif text[j] == "\n" and c != "`" and not rust:     # у Rust строка многострочна
                    break
                j += 1
            end = j + 1 if j < n and text[j] == c else j      # оборванная строка: перевод строки — дальше
            spans.append(("s", i, end))
            i = end
            prev = c
            continue
        # regexp JS узнаётся по тому, что стоит перед `/`: иначе `/\/\//` читался бы комментарием
        if js and c == "/" and (not prev or prev in "(,=:[!&|?{};+-*%<>~^"):
            j, in_class = i + 1, False
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    j += 1
                elif text[j] == "[":
                    in_class = True
                elif text[j] == "]":
                    in_class = False
                elif text[j] == "/" and not in_class:
                    break
                j += 1
            end = j + 1 if j < n and text[j] == "/" else j
            spans.append(("s", i, end))
            i = end
            prev = "/"
            continue
        if inner and c in "{}":
            if c == "}" and not depth:
                return i
            depth += 1 if c == "{" else -1
        if not c.isspace():
            prev = c
        i += 1
    return n


def _block_end(text: str, i: int, nested: bool) -> int:
    """Конец комментария `/* */`, начатого в `i`; у Rust такие комментарии вкладываются."""
    if not nested:
        j = text.find("*/", i + 2)
        return len(text) if j < 0 else j + 2
    depth, j = 0, i
    while j < len(text):
        if text.startswith("/*", j):
            depth, j = depth + 1, j + 2
        elif text.startswith("*/", j):
            depth, j = depth - 1, j + 2
            if not depth:
                return j
        else:
            j += 1
    return len(text)


def _template(text: str, i: int, ext: str, spans: list) -> int:
    """Шаблон JS с открывающей кавычки: текст — строкой, `${…}` — кодом; → позиция за кавычкой."""
    n, start, j = len(text), i, i + 1
    while j < n and text[j] != "`":
        if text[j] == "\\":
            j += 2
        elif text.startswith("${", j):
            spans.append(("s", start, j + 2))
            j = start = _c_lex(text, j + 2, ext, spans, inner=True)
        else:
            j += 1
    end = min(j + 1, n)
    if start < end:
        spans.append(("s", start, end))
    return end


_HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"]?)([A-Za-z_]\w*)\2")
_YAML_BLOCK = re.compile(r"(?:^|[\s:?-])[|>][-+0-9]*[ \t]*$")


def _hash_spans(text: str, ext: str) -> list:
    """То же для языков с `#`: here-string, here-документ и блок YAML — текст, `<# #>` PowerShell — комментарий."""
    spans: list = []
    n, i = len(text), 0
    ps, sh, yaml = ext in (".ps1", ".psm1"), ext == ".sh", ext in (".yml", ".yaml")
    docs: list = []                  # here-документы этой строки: (метка, с табуляцией ли)
    cmt = -1                         # начало комментария текущей строки
    while i < n:
        c = text[i]
        if c == "\n" and (docs or yaml):
            j = _heredocs(text, i + 1, docs, spans) if docs else _yaml_block(text, i, cmt, spans)
            docs, cmt, i = [], -1, max(j, i + 1)
            continue
        if ps and text.startswith("<#", i):
            j = text.find("#>", i + 2)
            j = n if j < 0 else j + 2
            spans.append(("c", i, j))
            i = j
            continue
        m = re.compile(r"@([\"'])[ \t]*\r?\n").match(text, i) if ps and c == "@" else None
        if m:
            close = re.compile(r"^[ \t]*" + m.group(1) + "@", re.M).search(text, m.end())
            j = n if close is None else close.end()
            spans.append(("s", i, j))
            i = j
            continue
        if sh and text.startswith("<<<", i):
            i += 3
            continue
        m = _HEREDOC.match(text, i) if sh and c == "<" else None
        if m:
            docs.append((m.group(3), bool(m.group(1))))
            i = m.end()
            continue
        # кавычка YAML открывает строку только в начале значения: апостроф в слове — не строка
        if c in "\"'" and not (yaml and _yaml_inside(text, i)):
            esc = "`" if ps and c == '"' else "\\" if (sh or yaml) and c == '"' else ""
            j = i + 1
            while j < n and text[j] != c and (ps or sh or yaml or text[j] != "\n"):
                j += 2 if esc and text[j] == esc else 1
            end = j + 1 if j < n and text[j] == c else min(j, n)
            spans.append(("s", i, end))
            i = end
            continue
        if sh and c == "\\":
            i += 2
            continue
        if c == "#" and _hash_opens(text, i, ext):
            j = text.find("\n", i)
            j = n if j < 0 else j
            spans.append(("c", i, j))
            cmt, i = i, j
            continue
        i += 1
    return spans


def _heredocs(text: str, j: int, docs: list, spans: list) -> int:
    """Тела here-документов shell со строки `j` — строками; → конец строки последней метки."""
    for tag, tabs in docs:
        m = re.compile(("^\\t*" if tabs else "^") + re.escape(tag) + "[ \\t]*\\r?$", re.M).search(text, j)
        # строки-метки нет — это сдвиг `a << b`, а не here-документ
        if m is not None:
            spans.append(("s", j, m.end()))
            j = m.end()
    return j


_HASH_AFTER = {".sh": ";|&(", ".ps1": ";|&({", ".psm1": ";|&({"}


def _hash_opens(text: str, i: int, ext: str) -> bool:
    """Открывает ли `#` в `i` комментарий: TOML — везде вне строки, INI — первым знаком, прочие — с начала слова."""
    if not i or ext == ".toml":
        return True
    if ext in (".cfg", ".ini"):
        return not text[text.rfind("\n", 0, i) + 1:i].strip(" \t\r\ufeff")
    return text[i - 1] in " \t\r\n\ufeff" + _HASH_AFTER.get(ext, "")


def _yaml_inside(text: str, i: int) -> bool:
    """Кавычка в `i` стоит внутри простого значения YAML (`it's`), а не открывает строку."""
    k = i - 1
    while k >= 0 and text[k] in " \t":
        k -= 1
    return k >= 0 and text[k] not in "\n:-[{,?"


def _yaml_block(text: str, i: int, cmt: int, spans: list) -> int:
    """Блок YAML (`key: |`) за строкой до `i`: строки глубже её отступа — текстом; → где продолжать."""
    ls = text.rfind("\n", 0, i) + 1
    line = text[ls:cmt if cmt >= ls else i]
    if not _YAML_BLOCK.search(line.rstrip("\r")):
        return i + 1
    # глубина узла, чей это блок: у `- key: |` — столбец ключа, у `- |` — столбец дефиса
    lead = re.match(r"[ \t]*(?:-[ \t]+)*", line).group(0)
    own = len(lead.rstrip(" \t")) - 1 if line[len(lead):][:1] in ("|", ">") else len(lead)
    j, last = i + 1, i + 1
    while j < len(text):
        e = text.find("\n", j)
        e = len(text) if e < 0 else e
        row = text[j:e].rstrip("\r")
        if row.strip() and len(row) - len(row.lstrip(" ")) <= own:
            break
        if row.strip():
            last = e
        j = e + 1
    if last > i + 1:
        spans.append(("s", i + 1, last))
    return last + 1 if last > i + 1 else i + 1


_HTML_TAG = re.compile(r"<([A-Za-z][\w:-]*)(?:\"[^\"]*\"|'[^']*'|[^'\">])*>")


def _html_spans(text: str) -> list:
    """Куски HTML: `<!-- -->`, значения атрибутов (пробелы в них значимы), CSS и JS внутри `<style>`, `<script>`."""
    spans: list = []
    n, i, low = len(text), 0, ""
    while i < n:
        if text.startswith("<!--", i):
            j = text.find("-->", i + 4)
            j = n if j < 0 else j + 3
            spans.append(("c", i, j))
            i = j
            continue
        m = _HTML_TAG.match(text, i) if text[i] == "<" else None
        if m is None:
            i += 1
            continue
        spans += [("s", i + q.start(), i + q.end()) for q in re.finditer(r"\"[^\"]*\"|'[^']*'", m.group(0))]
        i, name = m.end(), m.group(1).lower()
        if name in ("style", "script"):
            low = low or text.lower()
            j = low.find("</" + name, i)
            j = n if j < 0 else j
            spans += [(k, i + a, i + b) for k, a, b in _c_spans(text[i:j], ".css" if name == "style" else ".js")]
            i = j
    return spans


_HTML = {".html", ".htm"}


def _spans(text: str, ext: str) -> list:
    """Куски текста по типу файла: C-подобные, HTML, языки с `#`."""
    if ext in _C_LIKE:
        return _c_spans(text, ext)
    if ext in _HTML:
        return _html_spans(text)
    return _hash_spans(text, ext)


def _scan_spans(text: str, spans: list) -> tuple[dict, set, set]:
    """Куски комментариев по строкам, строки комментариев и строки кода (там, где вне
    комментария есть хоть что-то)."""
    nl = [m.start() for m in re.finditer("\n", text)]
    out: dict = {}
    cmt: set = set()
    rest, pos = [], 0
    for kind, i, j in spans:
        if kind != "c":
            continue
        ln = bisect.bisect_left(nl, i) + 1
        for k, part in enumerate(text[i:j].split("\n")):
            out.setdefault(ln + k, []).append(part)
            if part.strip():
                cmt.add(ln + k)
        rest += [text[pos:i], "\n" * text.count("\n", i, j)]
        pos = j
    rest.append(text[pos:])
    code = {k for k, l in enumerate("".join(rest).split("\n"), 1) if l.strip()}
    return out, cmt, code


def _scan(path: str, text: str) -> tuple[dict, set, set] | None:
    """(строка → куски прозы, строки комментариев, строки кода); None — тип файла не смотрим."""
    ext = pathlib.Path(path).suffix.lower()
    if ext == ".py":
        return _scan_py(text)
    if ext not in _C_LIKE and ext not in _HASH and ext not in _HTML:
        return None
    got = _scan_spans(text, _spans(text, ext))
    if ext in _C_LIKE and ext not in (".rs", ".css"):
        for ln, src in enumerate(text.splitlines(), 1):
            for m in _JS_TEST.finditer(src):
                got[0].setdefault(ln, []).append(m.group(2))
    return got


def prose_lines(path: str, text: str) -> dict | None:
    """Номер строки → куски прозы в ней; None — тип файла не смотрим (данные)."""
    got = _scan(path, text)
    return None if got is None else got[0]


# Многословие новых строк: длинный комментарий пересказывает код или историю, а знание модуля
# живёт в его правиле карты. Доля меньше VERBOSE_MIN строк шумит: два комментария в правке из пяти.
VERBOSE_BLOCK = 2
VERBOSE_DOC = 1
VERBOSE_SHARE = 0.20
VERBOSE_MIN = 20

# Docstring, который программа печатает справкой (`__doc__`), — текст справки, а не комментарий.
DOC_READ = {
    "bot/app/sidecar.py": ("",),
    "cloud/app/jobs.py": ("",),
    "cloud/app/tools.py": ("",),
    "cloud/tests/parts.py": ("parse",),
    "scripts/dev.py": ("", "cmd_heavy", "cmd_land", "cmd_quick", "cmd_wt"),
    "scripts/license_fixtures.py": ("",),
    "scripts/odo_shots.py": ("",),
    "scripts/perio_shots.py": ("",),
    "scripts/release.py": ("",),
    "scripts/sync_version.py": ("",),
    "scripts/tablet_shots.py": ("",),
}

# Строки, которые не проза: лицензия чужого кода, кодировка, shebang, директивы инструментов.
_NOT_PROSE = re.compile(r"\bMIT\b|SPDX-License|©|[Cc]opyright|^\s*#!|coding[:=]")
_GENERATED = re.compile(r"Сгенерировано|[Gg]enerated by|autogenerated|DO NOT EDIT")


def _jsx_braced(text: str, spans: list) -> list:
    """`{/* … */}` в JSX — комментарий целиком: скобки вокруг него кода не несут."""
    out = []
    for kind, i, j in spans:
        if kind == "c" and text.startswith("/*", i):
            a = len(text[:i].rstrip(" \t"))
            b = j + len(text[j:]) - len(text[j:].lstrip(" \t"))
            if a and text[a - 1] == "{" and text[b:b + 1] == "}":
                i, j = a - 1, b + 1
        out.append((kind, i, j))
    return out


def _layout(path: str, text: str) -> tuple[set, list] | None:
    """Строки только с комментарием и docstring'и [(владелец, первая, последняя)]; None — не смотрим."""
    ext = pathlib.Path(path).suffix.lower()
    if _GENERATED.search("\n".join(text.splitlines()[:3])):
        return None
    lines = text.splitlines()
    if ext == ".py":
        import tokenize
        alone: set = set()
        try:
            for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                row = tok.start[0]
                if tok.type == tokenize.COMMENT and row <= len(lines) and not lines[row - 1][:tok.start[1]].strip():
                    alone.add(tok.start[0])
            tree = ast.parse(text)
        except (tokenize.TokenError, SyntaxError, ValueError):
            return set(), []
        docs = [("" if isinstance(owner, ast.Module) else owner.name, node.lineno,
                 node.end_lineno or node.lineno)
                for kind, owner, node in _py_prose_nodes(tree) if kind == "doc"]
    elif ext in _C_LIKE or ext in _HASH or ext in _HTML:
        spans = _spans(text, ext)
        if ext in (".tsx", ".jsx"):
            spans = _jsx_braced(text, spans)
        _prose, cmt, code = _scan_spans(text, spans)
        alone, docs = cmt - code, []
    else:
        return None
    alone = {ln for ln in alone if ln <= len(lines) and not _NOT_PROSE.search(lines[ln - 1])
             and not _DIRECTIVE.search(lines[ln - 1])}
    return alone, docs


def verbose_hits(path: str, text: str, nums) -> list:
    """[(строка, вид, что)] многословия добавленных строк `nums` (None — все); вид — блок, docstring, доля."""
    got = _layout(path, text)
    if got is None:
        return []
    alone, docs = got
    lines = text.splitlines()
    added = set(range(1, len(lines) + 1)) if nums is None else set(nums)
    out = []
    run: list = []
    for ln in [*sorted(alone), None]:
        if run and (ln is None or ln != run[-1] + 1):
            if len(run) > VERBOSE_BLOCK and added & set(run):
                out.append((run[0], "блок", f"многословие: комментарий подряд, строк {len(run)}"))
            run = []
        if ln is not None:
            run.append(ln)
    read = DOC_READ.get(path, ())
    doc_lines: set = set()
    for owner, a, b in docs:
        if owner in read:
            continue
        doc_lines.update(range(a, b + 1))
        if b - a + 1 > VERBOSE_DOC and added & set(range(a, b + 1)):
            out.append((a, "docstring", f"многословие: docstring, строк {b - a + 1}"))
    body = [ln for ln in added if ln <= len(lines) and lines[ln - 1].strip()]
    prose = sorted(ln for ln in body if ln in alone or ln in doc_lines)
    if len(body) >= VERBOSE_MIN and len(prose) > VERBOSE_SHARE * len(body):
        out.append((prose[0], "доля", f"многословие: комментарии {len(prose) * 100 // len(body)} % "
                                      f"добавленных строк ({len(prose)} из {len(body)})"))
    return sorted(out)


def _added_lines(base: str, root: pathlib.Path) -> dict | None:
    """Путь → номера добавленных строк с `base` (рабочее дерево, вместе с
    неотслеживаемыми файлами); None — основания нет."""
    if git_run("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}", cwd=root).returncode != 0:
        return None
    r = git_run("-c", "core.quotepath=false", "diff", base, "-U0", "--no-color", "--no-ext-diff",
                "--diff-filter=AMR", "--", *COMMENT_DIRS, ":(exclude,glob)**/*.md", cwd=root)
    added: dict = {}
    path, ln = None, 0
    for row in (r.stdout or "").splitlines():
        if row.startswith("+++ "):
            path = row[6:] if row.startswith("+++ b/") else None
            continue
        if row.startswith("@@"):
            m = re.match(r"@@ -\S+ \+(\d+)", row)
            ln = int(m.group(1)) if m else 0
            continue
        if path and row.startswith("+"):
            added.setdefault(path, []).append(ln)
            ln += 1
    others = git_run("-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard",
                     "--", *COMMENT_DIRS, cwd=root).stdout or ""
    for p in others.splitlines():
        if p and not p.lower().endswith(".md"):
            added[p] = None                  # новый файл: все строки добавлены
    return added


def comment_findings(base: str, root: pathlib.Path | None = None) -> list | None:
    """[(путь, строка, текст, что нашлось)] в добавленных строках дерева `root`
    (по умолчанию своего); None — основания нет."""
    root = root or ROOT
    added = _added_lines(base, root)
    if added is None:
        return None
    found: dict = {}
    dense: dict = {}
    rows: dict = {}
    for path, nums in sorted(added.items()):
        try:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        prose = prose_lines(path, text)
        if prose is None:
            continue
        src = rows[path] = text.splitlines()
        for ln in (nums if nums is not None else range(1, len(src) + 1)):
            what = list(dict.fromkeys(w for seg in prose.get(ln, ()) for w in _rule_hits(seg)))
            if what and ln <= len(src):
                found.setdefault((path, ln), []).extend(what)
        for ln, kind, what in verbose_hits(path, text, nums):
            if kind == "доля":
                dense[path] = (ln, what)
            elif ln <= len(src):
                found.setdefault((path, ln), []).append(what)
    # В чистке комментариев почти каждая добавленная строка — переписанный комментарий: доля там ни о чём.
    if dense and not prose_branch(git_run("rev-parse", "--abbrev-ref", "HEAD", cwd=root).stdout.strip()):
        same = {p for p, ok, _why in prose_only(base, None, root, paths=tuple(dense)) or [] if ok}
        for path, (ln, what) in dense.items():
            if path not in same:
                found.setdefault((path, ln), []).append(what)
    return [(path, ln, rows[path][ln - 1].strip(), ", ".join(what)) for (path, ln), what in sorted(found.items())]


def _comment_module(path: str) -> str:
    """Строка таблицы `comments --all`: раздел программы, папка клиента, набор, скрипт."""
    parts = path.split("/")
    name = parts[-1]
    if path == "bot/desktop.py":
        return path
    if path.startswith("bot/app/"):
        r = parts[2:]
        if len(r) == 1:
            return "bot/app (корень)"
        if r[0] == "modules" and len(r) > 2:
            return "bot/modules/" + r[1]
        return "bot/app/" + r[0]
    if path.startswith("frontend/src/"):
        r = parts[2:]
        where = ("features/" + r[1] if r[0] == "features" and len(r) > 2 else
                 "src (корень)" if len(r) == 1 else r[0])
        return ("vitest/" if ".test." in name or r[0] == "test" else "front/") + where
    if parts[0] in ("tests", "scripts"):
        return parts[0] + "/" + (name if len(parts) == 2 else parts[1] + "/")
    if len(parts) > 2:
        return "/".join(parts[:2])
    return parts[0] + " (корень)"


# Части таблицы `comments --all`: модуль относится к первой, чей префикс совпал.
_COMMENT_PARTS = (("продукт", ("bot", "front/", "shell")), ("тесты клиента", ("vitest/",)),
                  ("tests", ("tests/",)), ("scripts", ("scripts/",)), ("облако", ("cloud",)))


def _comment_part(module: str) -> str:
    return next((name for name, pre in _COMMENT_PARTS if module.startswith(pre)), "прочее")


def comment_census(paths: list, root: pathlib.Path | None = None) -> tuple[list, dict] | None:
    """Находки по ВСЕМ строкам файлов путей (git и неотслеживаемые) и счёт по модулям:
    ([(путь, строка, текст, что нашлось)], {модуль: Counter}); None — файлов по путям нет.
    `.md` отсеивается здесь, а не pathspec'ом: исключение рядом с подпапкой git
    понимает как пустой список."""
    root = root or ROOT
    r = git_run("-c", "core.quotepath=false", "ls-files", "--cached", "--others",
                "--exclude-standard", "--", *paths, cwd=root)
    names = [f for f in dict.fromkeys((r.stdout or "").splitlines())
             if f and not f.lower().endswith(".md")]
    if r.returncode != 0 or not names:
        return None
    hits: list = []
    mods: dict = {}
    for path in sorted(names):
        try:
            text = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        got = _scan(path, text)
        if got is None:
            continue
        prose, cmt, code = got
        c = mods.setdefault(_comment_module(path), collections.Counter())
        c.update({"файлов": 1, "комм": len(cmt), "код": len(code),
                  "многословие": len(verbose_hits(path, text, None))})
        src = text.splitlines()
        for ln in sorted(prose):
            what = list(dict.fromkeys(w for seg in prose[ln] for w in _rule_hits(seg)))
            if what and ln <= len(src):
                hits.append((path, ln, src[ln - 1].strip(), ", ".join(what)))
                c.update(["находок", *what])
    return hits, mods


def _comments_all(paths: list, show: bool) -> int:
    paths = paths or list(COMMENT_DIRS)
    got = comment_census(paths)
    if got is None:
        print(f"По путям {' '.join(paths)} файлов нет — опечатка в пути?")
        return 2
    hits, mods = got
    if show:
        for path, ln, text, what in hits:
            print(f"{path}:{ln}: {text}   [{what}]")
        print()
    kinds = [name for name, _ in _COMMENT_RULES]
    print("| модуль | файлов | находок | " + " | ".join(kinds) + " | многословие | строк комм. | доля |")
    print("|---|" + "---:|" * (len(kinds) + 5))

    def row(name: str, c) -> None:
        share = c["комм"] / max(1, c["комм"] + c["код"])
        print(f"| {name} | {c['файлов']} | {c['находок']} | "
              + " | ".join(str(c[k]) for k in kinds)
              + f" | {c['многословие']} | {c['комм']} | {share:.0%} |")

    parts: dict = {}
    for m in sorted(mods):
        row(m, mods[m])
        parts.setdefault(_comment_part(m), collections.Counter()).update(mods[m])
    print()
    for name, _ in (*_COMMENT_PARTS, ("прочее", ())):
        if name in parts:
            row(name, parts[name])
    row("ИТОГО", sum(parts.values(), collections.Counter()))
    if hits:
        print(f"\nНаходок: {len(hits)} по {' '.join(paths)}. Комментарий — только «почему»: история — "
              f"в сообщение коммита, решение о модуле — в его правило карты.")
        return 1
    print(f"\nНаходок по {' '.join(paths)} нет.")
    return 0


def cmd_comments(argv: list) -> int:
    """Комментарии добавленных строк с основания (по умолчанию origin/main): знаки,
    имена, даты, коды этапов. Код 1 — есть находки, 2 — основания нет.
    `--all [путь…]` — все строки путей (по умолчанию COMMENT_DIRS), таблица по модулям;
    `--files` — и сами находки. Код 1 — находки есть, 2 — по путям нет файлов."""
    every, argv = _pop_flag(argv, "--all")
    show, argv = _pop_flag(argv, "--files")
    if every:
        return _comments_all(argv, show)
    if show:
        print("--files — только вместе с --all.")
        return 2
    base = argv[0] if argv else COMMENT_BASE
    hits = comment_findings(base)
    if hits is None:
        print(f"Основания {base!r} нет.")
        return 2
    for path, ln, text, what in hits:
        print(f"{path}:{ln}: {text}   [{what}]")
    if hits:
        print(f"\nНаходок: {len(hits)}. Комментарий — только «почему»: история — в сообщение "
              f"коммита, решение о модуле — в его правило карты.")
        return 1
    print(f"Комментарии добавленных строк с {base} чистые.")
    return 0


# ---------- same ----------

# Лексер тот же, что ищет прозу у `comments`: всё, где `comments` требует чистить, `same` обязан
# сверить; Python — дерево без docstring'ов, TS — токены, прочие файлы — целиком.
_LEXED = {".rs", ".css", ".js", ".mjs", ".cjs", *_HASH, *_HTML}
_INDENTED = {".yml", ".yaml"}
_TS_KINDS = {".ts", ".tsx", ".jsx"}
# Комментарий, который читает инструмент (линтер, компилятор, сборщик): его правка меняет проверку.
_DIRECTIVE = re.compile(r"noqa(?::\s*[A-Z]+\d+(?:\s*,\s*[A-Z]+\d+)*)?|type:\s*ignore|pragma"
                        r"|@ts-[\w-]+|eslint-(?:disable|enable)[\w-]*|@vite-ignore|prettier-ignore"
                        r"|c8 ignore|istanbul ignore")

# Пустое `{}` в JSX остаётся от снятого `{/* … */}` и не значит ничего; текст JSX сравнивается
# по правилам JSX: строки обрезаются, пустые выпадают. Имя `it/test/describe('…')` в файле
# теста — проза. Двойных кавычек в скрипте нет: он едет в командную строку Windows.
_TS_SHAPE = r"""
const ts = require(process.argv[1]);
const K = ts.SyntaxKind;
const jsx = (t) => t.split('\n').map((l, i, a) => {
  if (i > 0) l = l.replace(/^[ \t]+/, '');
  if (i < a.length - 1) l = l.replace(/[ \t]+$/, '');
  return l;
}).filter(Boolean).join(' ');
const shape = ([name, text, tests]) => {
  const kind = /\.(tsx|jsx)$/.test(name) ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
  const sf = ts.createSourceFile(name, text, ts.ScriptTarget.Latest, true, kind);
  const toks = [], names = new Set();
  const at = (n) => sf.getLineAndCharacterOfPosition(n.getStart(sf)).line + 1;
  const walk = (n) => {
    if (n.kind >= K.FirstJSDocNode && n.kind <= K.LastJSDocNode) return;
    if (n.kind === K.JsxExpression && !n.expression && !n.dotDotDotToken) return;
    if (n.kind === K.JsxText) {
      const t = jsx(n.text);
      if (t) toks.push([n.kind + ':' + t, at(n)]);
      return;
    }
    if (tests && ts.isCallExpression(n) && n.arguments.length
        && /^(it|test|describe)(\.\w+)*$/.test(n.expression.getText(sf))
        && (ts.isStringLiteral(n.arguments[0]) || ts.isNoSubstitutionTemplateLiteral(n.arguments[0])))
      names.add(n.arguments[0]);
    if (n.kind < K.FirstNode || n.getChildCount(sf) === 0) {
      toks.push([n.kind + ':' + (names.has(n) ? '' : n.getText(sf)), at(n)]);
      return;
    }
    n.getChildren(sf).forEach(walk);
  };
  walk(sf);
  return toks;
};
let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', (d) => { input += d; });
process.stdin.on('end', () => process.stdout.write(JSON.stringify(JSON.parse(input).map(shape))));
"""


def _test_file(path: str) -> bool:
    """Файл тестов: метки проверок и имена тестов в нём — проза."""
    p = "/" + path.replace("\\", "/")
    name = p.rsplit("/", 1)[-1]
    return "/tests/" in p or "/src/test/" in p or name.startswith("test_") or ".test." in name


def _py_shape(text: str, labels: bool) -> ast.Module:
    """Дерево Python без docstring'ов; с `labels` метки проверок и имена наборов — пустые."""
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")               # SyntaxWarning старых строк — не вердикт
        tree = ast.parse(text)
    for kind, owner, node in list(_py_prose_nodes(tree)):
        if kind == "doc" and isinstance(node.value, ast.Constant):
            owner.body = owner.body[1:] or [ast.Pass()]
        elif kind == "doc" or labels:
            # у f-строки остаются только подстановки: снятый кусок текста убирает и сам узел
            target = node.value if kind == "doc" else node
            if isinstance(target, ast.JoinedStr):
                target.values = [v for v in target.values if not isinstance(v, ast.Constant)]
            else:
                target.value = ""
    tree.body = tree.body or [ast.Pass()]
    return tree


def _lex_shape(text: str, ext: str) -> list:
    """Код без комментариев: [(слово, строка)] — строки целиком, прочее по пробелам."""
    spans = _spans(text, ext)
    nl = [m.start() for m in re.finditer("\n", text)]
    out: list = []
    indent = ext in _INDENTED

    def put(word: str, at: int) -> None:
        # перевод строки — слово: у PowerShell, shell и JS он разделяет команды
        if word == "\n" and (not out or out[-1][0] == "\n"):
            return
        ln = bisect.bisect_left(nl, at) + 1
        # у YAML отступ перед первым словом строки и есть вложенность
        if indent and word != "\n" and (not out or out[-1][0] == "\n"):
            out.append((f"(отступ {at - text.rfind(chr(10), 0, at) - 1})", ln))
        out.append((word, ln))

    def code(i: int, j: int) -> None:
        for m in re.finditer(r"\n|\S+", text[i:j]):
            put(m.group(), i + m.start())

    pos = 0
    for kind, i, j in spans:
        code(pos, i)
        if kind == "s":
            put(text[i:j], i)
        pos = j
    code(pos, len(text))
    while out and out[-1][0] == "\n":
        out.pop()
    return out


def _first_diff(a: list, b: list) -> str:
    """Где разошлись два ряда [(слово, строка)]: строка нового файла и оба слова."""
    k = next((k for k, (x, y) in enumerate(zip(a, b)) if x[0] != y[0]), min(len(a), len(b)))
    was, now = (a[k] if k < len(a) else ("(конец)", 0)), (b[k] if k < len(b) else ("(конец)", 0))

    def show(w: str) -> str:
        w = re.sub(r"^\d+:", "", w) if re.match(r"^\d+:", w) else w
        return "перевод строки" if w == "\n" else w.replace("\n", " ")[:50]

    return f"строка {now[1] or was[1]}: «{show(was[0])}» → «{show(now[0])}»"


def _ts_lib(root: pathlib.Path) -> pathlib.Path | None:
    for base in (root, pathlib.Path(__file__).resolve().parents[1]):
        lib = base / "frontend" / "node_modules" / "typescript" / "lib" / "typescript.js"
        if lib.is_file():
            return lib
    return None


def _ts_shapes(items: list, root: pathlib.Path) -> list | None:
    """Токены TypeScript для [(имя, текст, файл теста?)] одним запуском node; None — не сверить."""
    import json
    if not items:
        return []
    node, lib = shutil.which("node"), _ts_lib(root)
    if not node or not lib:
        return None
    try:
        r = subprocess.run([node, "-e", _TS_SHAPE, str(lib)], input=json.dumps(items),
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        return json.loads(r.stdout) if r.returncode == 0 else None
    except (OSError, ValueError):
        return None


def _git_blobs(specs: list, root: pathlib.Path) -> dict:
    """`ревизия:путь` → байты (None — такого нет), одним `git cat-file --batch`."""
    if not specs:
        return {}
    r = subprocess.run(["git", "cat-file", "--batch"], cwd=str(root), capture_output=True,
                       input=("\n".join(specs) + "\n").encode("utf-8"))
    out, pos, got = r.stdout, 0, {}
    for spec in specs:
        end = out.find(b"\n", pos)
        if end < 0:
            break
        head, pos = out[pos:end].split(), end + 1
        if len(head) != 3 or head[1] != b"blob":      # missing, ambiguous, папка
            got[spec] = None
            continue
        size = int(head[2])
        got[spec], pos = out[pos:pos + size], pos + size + 1
    return got


def _same_prep(was: bytes | None, now: bytes | None):
    """Обе стороны текстом без CR — (было, стало) — или готовый вердикт (проза?, почему)."""
    if was is None or now is None:
        return False, "файла нет на одной из сторон"
    try:
        a, b = was.decode("utf-8"), now.decode("utf-8")
    except UnicodeDecodeError:
        return was == now, "не текст: сверяется целиком"
    a, b = a.replace("\r\n", "\n"), b.replace("\r\n", "\n")
    if a == b:
        return True, "текст тот же (концы строк)"
    if a.count("\ufeff") != b.count("\ufeff"):
        return False, "знак BOM (U+FEFF) появился или пропал"
    return a, b


def _directive_verdict(a: str, b: str, ok: bool, why: str) -> tuple[bool, str]:
    """Проза по разбору ещё не проза, если в комментариях сменилась директива инструмента;
    смотрится после разбора, чтобы правка кода называлась своей строкой."""
    if ok and sorted(_DIRECTIVE.findall(a)) != sorted(_DIRECTIVE.findall(b)):
        return False, "директива инструмента в комментарии изменилась (noqa, @ts-…, eslint-…)"
    return ok, why


def _same_shape(path: str, a: str, b: str) -> tuple[bool, str] | None:
    """(только проза?, почему) по типу файла; None — нужен разбор TypeScript."""
    ext = pathlib.Path(path).suffix.lower()
    if ext == ".py":
        labels = _test_file(path)
        try:
            ta, tb = _py_shape(a, labels), _py_shape(b, labels)
        except SyntaxError as e:
            return False, f"не разбирается: {e.msg} (строка {e.lineno})"
        if ast.dump(ta) == ast.dump(tb):
            return True, "только проза"
        ua, ub = ast.unparse(ta).splitlines(), ast.unparse(tb).splitlines()
        if ua == ub:
            return False, "код другой: разбор различается, а текст кода тот же"
        k = next((k for k, (x, y) in enumerate(zip(ua, ub)) if x != y), min(len(ua), len(ub)))
        return False, (f"код другой: «{(ua[k] if k < len(ua) else '(конец)').strip()[:50]}» → "
                       f"«{(ub[k] if k < len(ub) else '(конец)').strip()[:50]}»")
    if ext in _LEXED:
        la, lb = _lex_shape(a, ext), _lex_shape(b, ext)
        if [w for w, _ in la] == [w for w, _ in lb]:
            return True, "только проза"
        return False, "код другой: " + _first_diff(la, lb)
    if ext in _TS_KINDS:
        return None
    return False, "этот тип файла не сверяется — любое изменение считается кодом"


def prose_only(old: str, new: str | None = None, root: pathlib.Path | None = None,
               paths: tuple = (), skip: frozenset = frozenset(), stop: bool = False) -> list | None:
    """[(путь, только проза?, почему)] файлов, изменённых между `old` и `new` (None — рабочее
    дерево вместе с неотслеживаемыми), без путей `skip`; None — git не сравнил. `stop` — до
    первого тронутого кода: дешёвые сверки идут первыми."""
    root = root or ROOT
    spec = ["--", *paths] if paths else []
    r = git_run("-c", "core.quotepath=false", "diff", "--name-status", "--no-renames", "-z",
                old, *([new] if new else []), *spec, cwd=root)
    if r.returncode != 0:
        return None
    f = (r.stdout or "").split("\0")
    changed = [(f[k], f[k + 1]) for k in range(0, len(f) - 1, 2)]
    if new is None:
        o = git_run("-c", "core.quotepath=false", "ls-files", "--others", "--exclude-standard",
                    "-z", *spec, cwd=root)
        changed += [("A", p) for p in (o.stdout or "").split("\0") if p]
    changed = sorted(((s, p) for s, p in changed if p not in skip),
                     key=lambda sp: (sp[0] == "M", pathlib.Path(sp[1]).suffix.lower() in _TS_KINDS, sp[1]))
    mod = [p for s, p in changed if s == "M"]
    blobs = _git_blobs([f"{old}:{p}" for p in mod] + [f"{new}:{p}" for p in mod if new], root)
    out: list = []
    ts_items: list = []
    for st, path in changed:
        if st != "M":
            out.append((path, False, {"A": "новый файл", "D": "файл удалён"}.get(st[:1], f"изменение {st}")))
        else:
            if new:
                now = blobs.get(f"{new}:{path}")
            else:
                try:
                    now = (root / path).read_bytes()
                except OSError:
                    now = None
            got = _same_prep(blobs.get(f"{old}:{path}"), now)
            if not isinstance(got[0], bool):
                shape = _same_shape(path, *got)
                got = got if shape is None else _directive_verdict(*got, *shape)
            if isinstance(got[0], bool):
                out.append((path, *got))
            else:
                ts_items.append((path, *got))
        if stop and out and not out[-1][1]:
            return out
    shapes = _ts_shapes([[p, x, _test_file(p)] for p, a, b in ts_items for x in (a, b)], root)
    for k, (path, a, b) in enumerate(ts_items):
        if shapes is None:
            out.append((path, False, "не сверить: нет node или typescript в frontend\\node_modules"))
            continue
        sa, sb = shapes[2 * k], shapes[2 * k + 1]
        same = [t for t, _ in sa] == [t for t, _ in sb]
        out.append((path, *_directive_verdict(a, b, same, "только проза" if same
                                              else "код другой: " + _first_diff(sa, sb))))
    return sorted(out)


def same_range(arg: str, root: pathlib.Path | None = None) -> tuple[str, str | None] | None:
    """Что с чем сверять: `осн` — точка расхождения с HEAD и рабочее дерево (None); `A..B` —
    два коммита; `A...B` — B и его точка расхождения с A. None — ревизии нет."""
    def rev(x: str) -> str | None:
        r = git_run("rev-parse", "--verify", "--quiet", f"{x or 'HEAD'}^{{commit}}", cwd=root)
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None

    def fork(a: str | None, b: str | None) -> str | None:
        if not a or not b:
            return None
        r = git_run("merge-base", a, b, cwd=root)
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None

    if "..." in arg:
        a, b = (rev(x) for x in arg.split("...", 1))
        base = fork(a, b)
        return (base, b) if base else None
    if ".." in arg:
        a, b = (rev(x) for x in arg.split("..", 1))
        return (a, b) if a and b else None
    base = fork(rev(arg), rev("HEAD"))
    return (base, None) if base else None


def cmd_same(argv: list) -> int:
    """`same [осн | A..B | A...B]` — изменилась ли только проза. Без аргумента — рабочее дерево
    против точки расхождения с origin/main; `осн` — с ним; `A..B` — два коммита. Код 1 — тронут
    код, 2 — сравнить не с чем."""
    arg = argv[0] if argv else COMMENT_BASE
    rng = same_range(arg)
    got = None if rng is None else prose_only(*rng)
    if got is None:
        print(f"Не сравнить: ревизии {arg!r} нет или у неё нет общей точки с HEAD.")
        return 2
    old, new = rng
    where = f"{old[:8]} → {new[:8] if new else 'рабочее дерево'}"
    if not got:
        print(f"Изменений нет ({where}).")
        return 0
    for path, ok, why in got:
        print(f"  {'проза' if ok else 'КОД':<6} {path}" + ("" if why == "только проза" else f" — {why}"))
    bad = sum(not ok for _p, ok, _w in got)
    print(f"\nФайлов: {len(got)}; только проза — {len(got) - bad}, тронут код — {bad} ({where}).")
    if bad:
        print("Тронут код: такой правке место в своей ветке, а не в чистке комментариев.")
        return 1
    print("Изменилась только проза: код тот же.")
    return 0


# ---------- memory ----------

# Потолок того, что грузится в каждую сессию: столько человек прочтёт за один заход (~600–700 строк);
# упёрлись — резать, а не поднимать потолок.
MEMORY_BUDGET = 15_000

# Потолок одного правила модуля: без него избыток утекал в карту, которую никто не считал; основание —
# совет держать файл инструкций в ~200 строк (~25 токенов на строку).
RULE_BUDGET = 5_000

# Кириллица — примерно 2.6 символа на токен. Оценка грубая и точной быть не
# обязана: решение принимается по порядку величины, а не по сотням.
_CHARS_PER_TOKEN = 2.6

# Факты, которые сегодня уже протухали в памяти. Все до одного — вычислимые:
# их знает команда, и записанные руками они расходятся с реальностью в тот же
# день. Проверка СОВЕТУЕТ, а не запрещает: у исторической записи о выпущенной
# версии свои основания.
_DERIVABLE = (
    (r"latest\s*=\s*v?\d+\.\d+", "версию latest знает `release.py check`"),
    (r"впереди origin на \d+", "счётчик коммитов знает `dev check`"),
    # одно число по обе стороны, а не «\d+/\d+»: иначе попадают номера законов, и подсказка тонет в шуме
    (r"\b(\d{3,4})/\1\b", "число проверок знает `dev test`"),
    (r"тег\s+v?\d+\.\d+\.\d+\s+(на|стоит)", "положение тега знает `dev check`"),
)


def _tok(text: str) -> int:
    return int(len(text) / _CHARS_PER_TOKEN)


def _memory_dir() -> pathlib.Path | None:
    """Папка памяти сессии. Имя проекта — путь, где всё не буквенно-цифровое
    заменено дефисом: `D:\\DentProject` → `D--DentProject`. Если раскладка
    однажды поменяется, ищем по индексу, а не гадаем дальше."""
    base = pathlib.Path.home() / ".claude" / "projects"
    d = base / re.sub(r"[^A-Za-z0-9]", "-", str(ROOT.parent)) / "memory"
    if d.is_dir():
        return d
    hits = list(base.glob("*/memory/MEMORY.md"))
    return hits[0].parent if len(hits) == 1 else None


def cmd_memory(argv: list) -> int:
    mem = _memory_dir()
    if mem is None:
        return say(False, "папка памяти не найдена — раскладка изменилась?") or 2

    card, index = ROOT.parent / "CLAUDE.md", mem / "MEMORY.md"
    always = _tok(card.read_text(encoding="utf-8")) + _tok(
        index.read_text(encoding="utf-8"))

    rest = sorted(((_tok(p.read_text(encoding="utf-8")), p.name)
                   for p in mem.glob("*.md") if p.name != "MEMORY.md"),
                  reverse=True)
    grep = [(t, n) for t, n in rest if "chronicle" in n or "archive" in n]
    recall = [(t, n) for t, n in rest if (t, n) not in grep]

    def _size(name: str) -> int:
        p = ROOT.parent / name
        return _tok(p.read_text(encoding="utf-8")) if p.exists() else 0

    # правило без `paths:` или с битой шапкой Claude Code молча грузит в каждую сессию — шапку проверяем здесь
    rules, unscoped = [], []
    for p in sorted((ROOT.parent / ".claude" / "rules").rglob("*.md")):
        text = p.read_text(encoding="utf-8")
        t = _tok(text)
        if re.match(r"---\r?\npaths:\r?\n(\s+- \"[^\"\n]+\"\r?\n)+---\r?\n", text):
            rules.append((t, p.name))
        else:
            unscoped.append((t, p.name))
    always += sum(t for t, _ in unscoped)

    print("Что сколько стоит (оценка, ~2.6 симв./токен)\n")
    print(f"  ГРУЗИТСЯ ВСЕГДА                    ~{always:6}"
          f"   потолок {MEMORY_BUDGET}")
    print(f"    CLAUDE.md                        ~{_tok(card.read_text('utf-8')):6}")
    print(f"    MEMORY.md (индекс)               ~{_tok(index.read_text('utf-8')):6}")
    for t, n in unscoped:
        print(f"    правило без paths: {n:<17}~{t:6}   ⛔ должно грузиться по путям")
    print(f"  по путям: правила модулей ({len(rules)}){'':4}~{sum(t for t, _ in rules):6}"
          f"   потолок {RULE_BUDGET} на файл")
    print(f"  по релевантности ({len(recall)} файлов){'':7}~{sum(t for t, _ in recall):6}")
    print(f"  по ссылке: map-modules (оглавление) ~{_size('map-modules.md'):5}")
    print(f"  только грепом ({len(grep) + 1}){'':18}"
          f"~{sum(t for t, _ in grep) + _size('map-archive.md'):6}   бюджет не тратит")
    print()

    # Полоса, а не порог. Настоящая беда здесь — дрейф за месяцы, а не два
    # процента сверху сегодня: красное на 10 194 против 10 000 горело бы почти
    # всегда, и его перестали бы читать (ровно как с тегом позади HEAD).
    hard = int(MEMORY_BUDGET * 1.25)
    ok = always <= hard and not unscoped
    if unscoped:
        say(False, f"правил без `paths:` — {len(unscoped)}: они едут в каждую "
                   f"сессию. Шапка — `---`, `paths:`, строки `  - \"glob\"`, `---`")
    if always <= MEMORY_BUDGET:
        say(True, f"всегда-загружаемое в бюджете: {always} ≤ {MEMORY_BUDGET}")
    elif always <= hard:
        say(True, f"всегда-загружаемое {always} — у потолка ({MEMORY_BUDGET}). "
                  f"Не срочно: прайор одного модуля — в его правило "
                  f"(.claude\\rules\\map\\), историю — в сообщение коммита")
    else:
        say(False, f"всегда-загружаемое {always} > {hard}: пора резать. Прайор "
                   f"одного модуля — в его правило, историю — в архив")

    # у правил та же полоса и тот же запрет поднимать потолок: перерос — делить по файлам кода,
    # рассказ «как чинили» — в map-archive.md
    over = [(t, n) for t, n in rules if t > RULE_BUDGET]
    if over:
        big = [(t, n) for t, n in over if t > int(RULE_BUDGET * 1.25)]
        say(not big, f"правил выше потолка {RULE_BUDGET}: {len(over)}"
                     + (f", из них за полосой {len(big)}" if big else ""))
        for t, n in sorted(over, reverse=True):
            print(f"          {n:<22}~{t:6}")
        ok = ok and not big
    elif rules:
        say(True, f"правила модулей в потолке ({RULE_BUDGET} на файл)")

    # Индекс — таблица маршрутизации, а не конспект: дорожает он от длины
    # строк, а не от числа файлов. Сорок файлов по одному хуку дешевле
    # тринадцати по три предложения.
    lines = [l for l in index.read_text(encoding="utf-8").splitlines()
             if l.startswith("- [")]
    idx_tok = _tok(index.read_text(encoding="utf-8"))
    if lines and idx_tok > MEMORY_BUDGET // 4:
        say(False, f"индекс раздулся до {idx_tok} на {len(lines)} строк — "
                   f"строка должна быть хуком, а не конспектом. Самые длинные:")
        for l in sorted(lines, key=len, reverse=True)[:3]:
            print(f"          {l[:96]}…")

    # Подсказка, а не приговор: см. комментарий к _DERIVABLE
    hints = []
    for p in sorted(mem.glob("*.md")):
        if "chronicle" in p.name or "archive" in p.name:
            continue        # архив — снимок дня, устаревшее там уместно
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for pat, why in _DERIVABLE:
                if re.search(pat, line):
                    hints.append(f"{p.name}:{i} — {why}")
                    break
    if hints:
        print(f"\n  Похоже на вычислимое ({len(hints)}) — такие записи протухают "
              f"в тот же день:")
        for h in hints[:8]:
            print(f"    · {h}")
        if len(hints) > 8:
            print(f"    · … ещё {len(hints) - 8}")

    return 0 if ok else 1


# ---------- bench ----------

# Стенды в живом Edge, от дешёвого к дорогому; не в `.\dev test` и не в CI: нужны Edge и websocket-client
# в системном Python (`.venv-desktop` — окружение сборки, туда ничего не ставить).
BENCHES = [
    ("spa_nav", "переходы без перезагрузки: оболочка на месте, пара"),
    ("shift_sweep", "сдвиги раскладки после первого кадра на всех экранах"),
    ("spa_shift", "переход роутером в раздел с меню слева: первый кадр уже с данными, без сдвигов после"),
    ("loader_hold", "оболочка видна, пока загрузчик ждёт"),
    ("url_state_f5", "F5 на адресе роутера даёт тот же экран"),
    ("back_stale", "«назад» с отдельной страницы после обновления — экран новой версии, второй ПК хранит набранное"),
    ("mount_sweep", "все экраны монтируются"),
    ("perm_gate", "отказ в праве посреди сеанса уводит, как сервер"),
    ("card_fit", "карточка визита влезает в блок, пол блока держится, оба вида"),
    ("profile_save_stand", "«Salvează profilul» фиши не прыгает: низ карточки на месте, оба окна"),
    ("motion_check", "движение: покой канала без анимаций, окно, статус без мигания, меню, ответ, reduced-motion"),
    # стенда окна нет: собранную пару «оболочка + движок» гоняет `scripts/shell_check.py --prog` на каждой сборке
]

# Сколько красных блоков печатать сверх хвоста: у стенда, покрасневшего
# целиком (не поднялся Edge), их по числу адресов, и итог утонул бы в них.
RED_BLOCKS = 10


def red_report(lines: list, tail: int = 15) -> list:
    """Строки красного стенда: каждый блок «RED …» с подробностями и хвост — одним хвостом адрес из середины терялся."""
    start = max(0, len(lines) - tail)
    keep, blocks = set(range(start, len(lines))), 0
    for i, ln in enumerate(lines[:start]):
        if not ln.startswith("RED"):
            continue
        blocks += 1
        if blocks > RED_BLOCKS:
            continue
        keep.add(i)
        j = i + 1
        while j < len(lines) and lines[j][:1].isspace():
            keep.add(j)
            j += 1
    out = [f"(красных блоков {blocks}, здесь первые {RED_BLOCKS})"] if blocks > RED_BLOCKS else []
    prev = None
    for i in sorted(keep):
        if prev is not None and i != prev + 1:
            out.append("…")
        out.append(lines[i])
        prev = i
    return out


def cmd_bench(argv: list) -> int:
    """Стенды под замком: `--lanes` — дорожками, `--skip a,b`, `--logs папка` — весь вывод, `--no-wait`."""
    nowait, argv = _pop_flag(argv, "--no-wait")
    lanes, argv = _pop_flag(argv, "--lanes")
    logs, argv = _pop_opt(argv, "--logs")
    skip, argv = _pop_opt(argv, "--skip")
    skip_set = {s.strip() for s in (skip or "").split(",") if s.strip()}
    unknown = skip_set - {n for n, _ in BENCHES}
    if unknown:
        print(f"--skip: нет стендов {', '.join(sorted(unknown))}")
        return 2
    only = argv[0] if argv else ""
    todo = [(n, d) for n, d in BENCHES if only in n and n not in skip_set]
    if not todo:
        print(f"Нет стенда по фильтру {only!r}. Есть: {', '.join(n for n, _ in BENCHES)}")
        return 2
    python = system_python()
    if not python or not _need_bundle():
        return 2
    for n, _d in todo:
        refused = stand_ready([python, ROOT / "scripts" / f"{n}.py"], ROOT)
        if refused is not None:
            return refused
    return heavy_run(" ".join(["bench", *(["--lanes"] if lanes else []), *map(str, argv)]), not nowait,
                     lambda: _bench_body(python, todo, lanes, pathlib.Path(logs) if logs else None))


def bundle_state(root: pathlib.Path | None = None) -> tuple[bool | None, str]:
    """(True — бандл клиента свежий, None — старше исходников, False — его нет; пояснение).

    Бандл (`bot/app/static/js/bundle.js`) в git не лежит: в свежем worktree его нет, и
    стенды гоняли страницы без клиента — красное, которого в коде нет."""
    root = root or ROOT
    bundle = root / "bot" / "app" / "static" / "js" / "bundle.js"
    if not bundle.is_file():
        return False, f"нет {bundle} — собрать: cd {root / 'frontend'}; npm run build"
    src = root / "frontend" / "src"
    # тесты клиента в бандл не едут (вход сборки — main.tsx): их правка старым бандл не делает
    newest = max((f.stat().st_mtime for f in src.rglob("*") if f.is_file() and not client_test(f, root)), default=0)
    if newest > bundle.stat().st_mtime:
        return None, "бандл старше исходников frontend/src — стенд проверит старый клиент: npm run build"
    return True, "бандл свежий"


def client_test(path: pathlib.Path, root: pathlib.Path) -> bool:
    """Файл `path` дерева `root` — тест клиента (`CLIENT_TESTS`)."""
    try:
        rel = pathlib.PurePosixPath(path.relative_to(root).as_posix())
    except ValueError:
        return False
    return any(rel.full_match(p) for p in CLIENT_TESTS)


def _need_bundle(root: pathlib.Path | None = None) -> bool:
    """Свежий ли клиент у стенда: нет или старше исходников — отказ до очереди, а не после."""
    ok, why = bundle_state(root)
    if not ok:
        print(f"Стенд не встаёт в очередь: {why}.")
    return bool(ok)


def system_python() -> str | None:
    """Python для стендов: системный, не `.venv-desktop`."""
    python = shutil.which("python") or shutil.which("py")
    if not python:
        print("Системный Python не найден: стенды зовут Edge через websocket-client, "
              "которого в .venv-desktop нет намеренно.")
    return python


# spa_shift считает сдвиги кадров, а не время: своя дорожка рядом с лёгкими стендами; прочие — после, по одному.
BENCH_LANE = "spa_shift"


def _bench_run(python: str, name: str, log: pathlib.Path | None = None) -> tuple:
    """(код, строки вывода, stderr, секунды) одного стенда; `log` — весь вывод в файл."""
    t0 = time.time()
    r = subprocess.run([python, str(ROOT / "scripts" / f"{name}.py")], cwd=str(ROOT),
                       capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=child_env())     # профили Edge — туда же, не на C
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text((r.stdout or "") + (r.stderr or ""), encoding="utf-8")
    return r.returncode, [ln for ln in (r.stdout or "").splitlines() if ln.strip()], r.stderr or "", time.time() - t0


def _bench_say(name: str, got: tuple, tag: str = "") -> bool:
    code, lines, err, secs = got
    last = lines[-1] if lines else (err.strip().splitlines()[-1:] or ["(пусто)"])[0]
    print(f"{'OK ' if code == 0 else 'RED'} {name:<13} {int(secs):>4} с  {tag}{last}")
    if code != 0:
        for ln in red_report(lines):
            print("      " + ln)
        if err.strip():
            print("      stderr: " + err.strip().splitlines()[-1])
    return code == 0


def _bench_body(python: str, todo: list, lanes: bool = False, logs: pathlib.Path | None = None) -> int:
    names = [n for n, _ in todo]
    side = [n for n in names if n in LIGHT_STANDS]

    def go(n: str, tail: str = "") -> tuple:
        return _bench_run(python, n, logs / f"{n}{tail}.log" if logs else None)
    if not (lanes and BENCH_LANE in names and side):
        bad = sum(not _bench_say(n, go(n)) for n in names)
        print(f"\n{len(todo) - bad}/{len(todo)} стендов зелёные")
        return 1 if bad else 0
    box: dict = {}
    t0 = time.time()

    def lane_run() -> None:
        try:
            box["got"] = go(BENCH_LANE)
        except Exception as e:
            # исключение потока до сводки не доходит: без итога дорожки вместо причины был бы KeyError
            box["got"] = (1, [], f"{type(e).__name__}: {e}", time.time() - t0)
    lane = threading.Thread(target=lane_run)
    lane.start()
    got = {n: go(n) for n in side}
    lane.join()
    got[BENCH_LANE] = box["got"]
    print(f"дорожки: {BENCH_LANE} рядом с {', '.join(side)} — {int(time.time() - t0)} с")
    bad = 0
    for n in [BENCH_LANE, *side]:
        if _bench_say(n, got[n], "дорожкой: ") or got[n][0] == NOT_RUN:
            bad += got[n][0] != 0
            continue
        # сосед делит машину, и красное рядом с ним может быть от него: решает прогон в одиночку после дорожек
        bad += not _bench_say(n, go(n, "-alone"), "в одиночку: ")
    rest = [n for n in names if n != BENCH_LANE and n not in side]
    bad += sum(not _bench_say(n, go(n)) for n in rest)
    print(f"\n{len(todo) - bad}/{len(todo)} стендов зелёные")
    return 1 if bad else 0


# ---------- vitest, motion ----------

FRONTEND = ROOT / "frontend"
# Потоков у полного vitest: со всеми ядрами тяжёлые 3D-сцены `features/clinical`
# не укладываются в 5 с, а четыре проходят и рядом с другой работой машины.
VITEST_WORKERS = 4


def cmd_vitest(argv: list) -> int:
    """vitest клиента: `vitest run --maxWorkers=4` и аргументы как есть. Без
    фильтра (весь набор) — под замком тяжёлых прогонов; с файлом или `-t` — лёгкий."""
    nowait, argv = _pop_flag(argv, "--no-wait")
    if not any(str(a).startswith("--maxWorkers") for a in argv):
        argv = [f"--maxWorkers={VITEST_WORKERS}", *argv]
    node = shutil.which("node")
    entry = FRONTEND / "node_modules" / "vitest" / "vitest.mjs"
    if not node or not entry.is_file():
        print(f"Нет node или {entry} — `npm ci` в frontend (в worktree — junction node_modules).")
        return 2
    cmd = [node, entry, "run", *argv]
    if any(not str(a).startswith("-") for a in argv):
        return run(cmd, cwd=FRONTEND)
    return heavy_run(" ".join(["vitest", *map(str, argv)]), not nowait,
                     lambda: run(cmd, cwd=FRONTEND))


def mc_knows_clock(root: pathlib.Path) -> bool:
    """Знает ли motion_check этого дерева свой `--clock` (тогда обёртка не нужна)."""
    try:
        text = (root / "scripts" / "motion_check.py").read_text(encoding="utf-8")
    except OSError:
        return False
    return 'add_argument("--clock"' in text


def mc_clock_path() -> pathlib.Path:
    """Обёртка поддельного часа для motion_check — пока она живёт вне репозитория.
    `DP_MC_CLOCK` перевешивает."""
    if os.environ.get("DP_MC_CLOCK"):
        return pathlib.Path(os.environ["DP_MC_CLOCK"])
    return _main_parent() / "sandbox" / "fix-mc-stand" / "mc_clock.py"


def motion_cmd(root: pathlib.Path, python: str, args: tuple = (), clock: str | None = None) -> list | str:
    """Команда motion_check дерева `root` (с часом — ключом стенда или обёрткой) или почему её нет."""
    stand = root / "scripts" / "motion_check.py"
    if clock and mc_knows_clock(root):
        return [python, stand, "--clock", clock, *args]
    if clock:
        wrap = mc_clock_path()
        if not wrap.is_file():
            return f"нет обёртки часа {wrap}"
        return [python, wrap, root, clock, *args]
    return [python, stand, *args]


# Свои у каждого прогона Edge, порт, профиль, серверы и файл часов, а время уходит на паузы и кадры, не на ядра.
MOTION_RUNS = (("day", "днём", (), "day"), ("evening", "вечером", (), "evening"),
               ("styles", "стили", ("--styles", "clar,sticla"), "day"))
def motion_together(root: pathlib.Path, python: str, logs: dict, evening: str, day: str = LAND_DAY) -> list:
    """Прогоны `MOTION_RUNS` разом; красный повторяется один раз в одиночку. [(ключ, код, итог, секунды)]."""
    procs, out = [], []
    for key, _word, args, clock in MOTION_RUNS:
        hour = {"day": day, "evening": evening}[clock]
        cmd = motion_cmd(root, python, args, None if hour == NOW else hour)
        if isinstance(cmd, str):
            out.append((key, 2, cmd, 0.0))
            continue
        log = logs[key]
        log.parent.mkdir(parents=True, exist_ok=True)
        f = log.open("wb")
        f.write(f"$ {' '.join(map(str, cmd))}\n(в {root}, разом с {len(MOTION_RUNS) - 1} другими)\n\n".encode())
        f.flush()
        procs.append((key, cmd, log, f, time.monotonic(), subprocess.Popen(
            [str(c) for c in cmd], cwd=str(root), stdout=f, stderr=subprocess.STDOUT,
            env=child_env({**os.environ, "NO_COLOR": "1", "PYTHONIOENCODING": "utf-8"}))))
    done: dict = {}
    while len(done) < len(procs):
        for key, _cmd, _log, f, t0, p in procs:
            if key not in done and p.poll() is not None:
                f.close()
                done[key] = (p.returncode, time.monotonic() - t0)
        time.sleep(0.2)
    # повтор — после всех: «в одиночку» значит без соседей
    for key, cmd, log, _f, _t0, _p in procs:
        code, secs = done[key]
        said = _log_tail(log)
        if code not in (0, NOT_RUN):
            again = log.with_name(log.stem + "-alone.log")
            code2 = _run_logged(cmd, root, again)
            said = (f"разом красное ({said}); в одиночку — "
                    + ("зелёное: красное разом в журнале, сосед или шаткость" if code2 == 0
                       else f"тоже красное ({_log_tail(again)})"))
            code = code2
        out.append((key, code, said, secs))
    return out


def cmd_motion(argv: list) -> int:
    """motion_check с аргументами стенда (`--styles`, `--only`, `--pair`…) под
    замком тяжёлых прогонов: стенд меряет время, и чужая нагрузка красит его зря.
    `--clock ЧЧ:ММ` — под поддельным часом сегодня: ключом самого стенда, а у стенда
    без него — обёрткой `mc_clock_path()`."""
    nowait, argv = _pop_flag(argv, "--no-wait")
    together, argv = _pop_flag(argv, "--together")
    clock, argv = _pop_opt(argv, "--clock")
    day, argv = _pop_opt(argv, "--day")
    python = system_python()
    if not python or not _need_bundle():
        return 2
    if day and not together:
        print("--day — час дневных прогонов тройки (--together); один прогон — --clock ЧЧ:ММ.")
        return 2
    if together:
        bad = motion_hour_error(day)
        if bad:
            print(bad)
            return 2
        refused = stand_ready([python, ROOT / "scripts" / "motion_check.py"], ROOT)
        if refused is not None:
            return refused
        folder = pathlib.Path(argv[0]) if argv else _runs_dir("dev-motion")
        logs = {key: folder / f"motion-{key}.log" for key, *_ in MOTION_RUNS}

        def trio() -> int:
            t0 = time.monotonic()
            got = motion_together(ROOT, python, logs, clock or LAND_EVENING, day or LAND_DAY)
            for key, code, said, secs in got:
                print(f"{'OK ' if code == 0 else 'RED'} {key:<8} {secs:>5.0f} с  {said}")
            print(f"\nразом за {time.monotonic() - t0:.0f} с; журналы: {folder}")
            return 0 if all(code == 0 for _k, code, *_ in got) else 1
        return heavy_run(f"motion --together {folder}", not nowait, trio)
    if clock and mc_knows_clock(ROOT):
        cmd = [python, ROOT / "scripts" / "motion_check.py", "--clock", clock, *argv]
    elif clock:
        wrap = mc_clock_path()
        if not wrap.is_file():
            print(f"Нет обёртки часа {wrap} — задай DP_MC_CLOCK или гони без --clock.")
            return 2
        cmd = [python, wrap, ROOT, clock, *argv]
    else:
        cmd = [python, ROOT / "scripts" / "motion_check.py", *argv]
    stand = [python, ROOT / "scripts" / "motion_check.py", *(["--clock", clock] if clock else []), *argv]
    refused = stand_ready(stand, ROOT)
    if refused is not None:
        return refused
    what = " ".join(["motion", *([f"--clock {clock}"] if clock else []), *map(str, argv)])
    return heavy_run(what, not nowait, lambda: run(cmd))


# ---------- точка входа ----------

def cmd_licenses(argv: list) -> int:
    """Опись и тексты `static/licenses`: состав — из окружения сборки, поэтому Python тоже оттуда."""
    return run([PYTHON, "-X", "utf8", ROOT / "scripts" / "licenses.py", *argv])


COMMANDS = {"test": cmd_test, "mutate": cmd_mutate, "up": cmd_up,
            "check": cmd_check, "memory": cmd_memory, "bench": cmd_bench,
            "vitest": cmd_vitest, "motion": cmd_motion, "comments": cmd_comments,
            "port": cmd_port, "wt": cmd_wt, "land": cmd_land, "full": cmd_full,
            "ci": cmd_ci, "heavy": cmd_heavy, "ci-mutate": cmd_ci_mutate, "same": cmd_same,
            "licenses": cmd_licenses, "quick": cmd_quick, "cloud": cmd_cloud, "cloud-mutate": cmd_cloud_mutate}


def main(argv: list) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.split("Зачем скрипт")[0].rstrip())
        return 0 if argv else 2
    cmd = COMMANDS.get(argv[0])
    if cmd is None:
        print(f"Нет команды {argv[0]!r}. Есть: {', '.join(COMMANDS)}")
        return 2
    return cmd(argv[1:])


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except BrokenPipeError:
        os._exit(0)
    except OSError as e:
        # `dev check | head -4` закрывает трубу, не дочитав, и Windows отвечает
        # на запись EINVAL вместо BrokenPipeError. Инструмент при этом исправен,
        # а трейсбек читается как его поломка — гасим ровно этот случай.
        # os._exit, а не sys.exit: обычный выход снова попробует слить stdout
        # в ту же закрытую трубу и напечатает вторую ошибку поверх первой.
        if e.errno != errno.EINVAL:
            raise
        os._exit(0)
