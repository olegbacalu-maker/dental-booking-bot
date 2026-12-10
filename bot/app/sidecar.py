"""Движок Tauri: разговор лаунчера с оболочкой `DentPilot.exe` (`docs/dentpilot-2/tauri-contract.md` § 2).

Оболочка запускает движок с `DENTART_SHELL=tauri` и трубами на stdin/stdout:
- движок → оболочка: строки `DP1 <json>` (`hello`, `stage`, `ready`, `busy`,
  `warn`, `fatal`, `quit`, `notices`) — и больше в эту трубу НИЧЕГО;
- оболочка → движок: строка `{"v":1,"cmd":"stop"}` или закрытый stdin —
  честно остановиться (это же и «оболочка исчезла»).
"""
# предзагрузочный слой: desktop.py зовёт его до сборки приложения, импортов проекта нет
from __future__ import annotations

import json
import os
import sys
import threading

ENV = "DENTART_SHELL"
MODE = "tauri"
TOKEN_ENV = "DENTART_SHELL_TOKEN"       # § 4: заголовок /shell/notices
# Имя собранного движка (§ 1). По нему лаунчер узнаёт раскладку «оболочка +
# engine\» и считает корень программы папкой оболочки, а не своей.
ENGINE_EXE = "DentPilot-Engine.exe"

V = 1
PREFIX = "DP1 "
EXIT_STOP, EXIT_FATAL, EXIT_BUSY = 0, 2, 3
QUIT_REASONS = ("update", "restart")

# Труба этого процесса к оболочке; None — оболочки нет (серверный запуск,
# прогон). Ставит `take`, читают функции ниже.
_LINK: "Link | None" = None
_BASE = None                   # корень программы от лаунчера (`shell_exe`)

# STD_INPUT/OUTPUT/ERROR_HANDLE — (DWORD)-10/-11/-12
_STD = {0: 0xFFFFFFF6, 1: 0xFFFFFFF5, 2: 0xFFFFFFF4}


def active(environ=None) -> bool:
    """Запущен ли процесс оболочкой — по окружению до слияния `dental.env`: строка в файле режима не включает."""
    env = os.environ if environ is None else environ
    return env.get(ENV, "").strip().lower() == MODE


class Link:
    """Труба к оболочке. Падение записи (оболочка исчезла) движок не роняет:
    остановку принесёт закрытый stdin."""

    def __init__(self, out, inp=None) -> None:
        self._out = out
        self._in = inp
        self._lock = threading.Lock()
        # путь лога для `fatal`: лаунчер ставит, когда папка данных известна
        self.log = ""
        self._hello = False
        self._warns: list[str] = []

    def send(self, event: str, **fields) -> bool:
        # ASCII: диакритика уезжает экранами \\uXXXX — строке всё равно, в
        # какой кодировке её прочтут на той стороне
        line = PREFIX + json.dumps({"v": V, "event": event, **fields},
                                   separators=(",", ":"))
        with self._lock:
            try:
                self._out.write(line + "\n")
                self._out.flush()
                ok = True
            except (OSError, ValueError):
                ok = False
            if event == "hello":
                self._hello = True
        if event == "hello":
            for text in self._warns:
                self.send("warn", text=text)
            self._warns.clear()
        return ok

    def warn(self, text: str) -> None:
        """`warn` (§ 2); до `hello` копится: первым словом движка остаётся `hello`, по нему оболочка красит окно."""
        if self._hello:
            self.send("warn", text=text)
        else:
            self._warns.append(text)

    def listen(self, on_stop) -> threading.Thread | None:
        """Читать stdin в фоне: `stop` или конец трубы — `on_stop(причина)`
        («stop» / «eof»), один раз. Прочие строки пропускаются: новое слово
        оболочки, которого этот движок не знает, его не роняет."""
        if self._in is None:
            return None

        def run() -> None:
            why = "eof"
            try:
                for line in self._in:
                    if command(line) == "stop":
                        why = "stop"
                        break
            except (OSError, ValueError):
                pass                         # труба порвана = оболочки нет
            on_stop(why)

        t = threading.Thread(target=run, name="dp-shell-stdin", daemon=True)
        t.start()
        return t


def command(line: str) -> str:
    """Слово оболочки из строки stdin, иначе ""; `v` не сверяется: отказ остановке держал бы движок до снятия задания."""
    try:
        msg = json.loads(line)
    except ValueError:
        return ""
    cmd = msg.get("cmd") if isinstance(msg, dict) else None
    return cmd if isinstance(cmd, str) else ""


def take(base=None) -> Link | None:
    """stdin и stdout — оболочке, на их место пустое устройство; нет stdout — None, лаунчер идёт без протокола."""
    # print в непрочитанную трубу повесил бы движок, ребёнок с унаследованным stdin съел бы stop;
    # os.dup отдаёт ненаследуемый дескриптор — ручки трубы остаются только у нас
    global _LINK, _BASE
    _BASE = base
    out = _reopen(1, "w")
    if out is None:
        return None
    inp = _reopen(0, "r")
    _blank(0, os.O_RDONLY)
    _blank(1, os.O_WRONLY)
    sys.stdin = open(os.devnull, encoding="utf-8")            # noqa: SIM115
    sys.stdout = open(os.devnull, "w", encoding="utf-8")       # noqa: SIM115
    _LINK = Link(out, inp)
    return _LINK


def stderr_to(path) -> None:
    """stderr процесса — в файл (`dentpilot.err.log`), и на уровне Python, и
    дескриптором 2: трейсбек нативного кода и дочерний процесс без `stderr=`
    тоже уходят туда, а не в трубу оболочки, которую никто не обязан читать."""
    f = open(path, "a", encoding="utf-8")                      # noqa: SIM115
    try:
        os.dup2(f.fileno(), 2)
        _set_std(2)
    except OSError:
        pass
    sys.stderr = f


def request_quit(reason: str) -> bool:
    """Попросить оболочку закрыться сейчас, без вопроса (§ 2, `quit`): идёт установщик или сторож; оболочки нет — False."""
    if reason not in QUIT_REASONS:
        raise ValueError(f"quit: {reason!r}")
    link = _LINK
    return link.send("quit", reason=reason) if link is not None else False


def say_notices() -> bool:
    """Сказать оболочке, что набор уведомлений у часов пополнился (§ 2,
    `notices`): она спросит `/shell/notices` сейчас, а не через свои полчаса.
    Слово без полей: что показать, отвечает маршрут — с токеном и проверкой
    пира, которых у трубы нет. Оболочки нет — False, и звавший молчит."""
    link = _LINK
    return link.send("notices") if link is not None else False


def linked() -> bool:
    """Говорит ли процесс с оболочкой; спрашивать это, а не окружение: `DENTART_SHELL` бывает и без оболочки."""
    return _LINK is not None


def shell_exe():
    """`DentPilot.exe` для ссылок снаружи (значение Run, § 2); None — без оболочки или из исходников (`cargo run`)."""
    # корень знает один лаунчер и отдаёт его при take: второй вычислитель разошёлся бы с ним молча
    if _LINK is None or _BASE is None or not getattr(sys, "frozen", False):
        return None
    return _BASE / "DentPilot.exe"


def _reopen(fd: int, mode: str):
    try:
        dup = os.dup(fd)
    except OSError:
        return None                          # дескриптора нет: сборка без консоли
    try:
        if mode == "w":
            return os.fdopen(dup, "w", encoding="utf-8", newline="\n")
        return os.fdopen(dup, "r", encoding="utf-8", errors="replace")
    except OSError:
        os.close(dup)
        return None


def _blank(fd: int, flags: int) -> None:
    try:
        nul = os.open(os.devnull, flags)
    except OSError:
        return
    try:
        os.dup2(nul, fd)
        _set_std(fd)
    except OSError:
        pass
    finally:
        os.close(nul)


def _set_std(fd: int) -> None:
    """Стандартная ручка Windows — на дескриптор `fd`. `subprocess` берёт
    наследуемые ручки ребёнку ОТСЮДА (GetStdHandle), а не из дескрипторов CRT."""
    if os.name != "nt":
        return
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.SetStdHandle.argtypes = [wintypes.DWORD, wintypes.HANDLE]
        k32.SetStdHandle(_STD[fd], msvcrt.get_osfhandle(fd))
    except (OSError, AttributeError, ImportError):
        pass
