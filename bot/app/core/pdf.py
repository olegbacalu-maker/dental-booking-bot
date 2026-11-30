"""HTML-лист → PDF печатью headless Edge (09.11.2026, подпись на экране).

Почему Edge, а не своя вёрстка PDF (разведка 09.11, сессия sign-pdf):
- лист один — тот же HTML, что идёт на принтер; PDF-библиотека потребовала
  бы ВТОРОЙ вёрстки каждого бланка, и она разошлась бы с печатью молча;
- Edge есть на любой Windows 10/11, новых зависимостей в exe нет (печать
  командной строкой `--print-to-pdf`, без CDP и websocket);
- WebView2 `PrintToPdf` через оболочку Tauri — правка оболочки и канал
  «движок просит окно», которого нет, и только при открытом окне.
Замер: ~1,1 с на лист (одноразовый профиль, file://), 56–82 КБ.

⛔ Лист с медданными и одноразовый профиль Edge живут в ПАПКЕ ДАННЫХ клиники
(`<db_dir>\\tmp\\pdf\\<случайное>`), а не в %TEMP%: у клиники с BitLocker или
SQLCipher %TEMP% может лежать вне защищённого места, а анкета — медзапись.
Папка снимается в `finally` при любом исходе (удача, падение Edge, таймаут);
хвосты прошлых падений (процесс погас посреди печати) снимает старт движка
(`sweep_on_start`, всё) и каждый следующий вызов (всё старше `_STALE_S`).

Edge не ходит в движок: лист самодостаточный (картинки — `data:`), открыт как
file://, ни порта, ни куки.

Запущенный msedge.exe — лишь пускач: лист печатает браузер Edge с десятком
детей, и сами они закрываются после листа секунды, а под нагрузкой машины —
десятки секунд, держа профиль. В профиле (`History`, `Sessions`) записан
заголовок листа, а в нём имя пациента. Поэтому все процессы печати живут в
своём задании Windows (`_Job`) и гасятся разом, как только лист прочитан:
на свободной машине дерево выходит за доли секунды. Под перегрузкой
процессора и погашенные отпускают файлы десятки секунд и дольше (разбор
процесса — тоже работа процессора): что `_drop` не снял за пару секунд,
добирает фоновый `_reap`, как только последний процесс выйдет, — ответ
подписи этого не ждёт, а папка не лежит до `sweep`.

Серверный запуск (демо в Docker, не Windows) Edge не имеет: `available()` —
нет, и клиент прячет «Semnează» (`card.forms_view` › `sign`).
"""
from __future__ import annotations

import ctypes
import logging
import os
import pathlib
import secrets
import shutil
import subprocess
import sys
import threading
import time

from . import storage

log = logging.getLogger("pdf")

# сколько ждать Edge. Лист печатается за 1–6 с, но время растёт с нагрузкой
# машины: под полным прогоном тестов замерены удачи за 10, 17, 25 и 37 с.
# После потолка — честный отказ, а не зависшее окно подписи
TIMEOUT_S = 45
# шаг ожидания листа после выхода Edge: лист — секунда, чаще смотреть незачем
_POLL_S = 0.05
# папка печати старше этого — хвост упавшего прошлого вызова
_STALE_S = 10 * 60
# потолок PDF: лист — десятки КБ; больше 10 МБ — не лист
_PDF_MAX = 10 * 1024 * 1024
# фоновая уборка ждёт, пока погашенный Edge отпустит профиль: на свободной
# машине доли секунды, под перегрузкой процессора замерено до трёх минут.
# Ждёт до порога `sweep`: дальше папка и так его
_REAP_S = _STALE_S
_REAP_STEP_S = 0.5

_CREATE_SUSPENDED = 0x00000004
_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_EXT_LIMITS = 9                       # JobObjectExtendedLimitInformation
# PROCESS_SET_QUOTA | PROCESS_TERMINATE — для задания, SUSPEND_RESUME — пустить
_PROC_RIGHTS = 0x0100 | 0x0001 | 0x0800


class PdfError(Exception):
    """`code` — ключ MSG_BANNER: `pdf_none` (Edge нет), `pdf_err` (не вышло)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class _BasicLimit(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", ctypes.c_uint32), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_uint32),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_uint32),
                ("SchedulingClass", ctypes.c_uint32)]


class _ExtLimit(ctypes.Structure):
    _fields_ = [("Basic", _BasicLimit), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


_WIN: tuple | None = None


def _win() -> tuple:
    """kernel32 и ntdll со своими прототипами: общий `ctypes.windll` не
    трогается, чужие вызовы через него остаются как были."""
    global _WIN
    if _WIN is None:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        h, u32 = ctypes.c_void_p, ctypes.c_uint32
        k.CreateJobObjectW.restype = h
        k.CreateJobObjectW.argtypes = [h, ctypes.c_wchar_p]
        k.SetInformationJobObject.argtypes = [h, ctypes.c_int, h, u32]
        k.AssignProcessToJobObject.argtypes = [h, h]
        k.TerminateJobObject.argtypes = [h, ctypes.c_uint]
        k.OpenProcess.restype = h
        k.OpenProcess.argtypes = [u32, ctypes.c_int, u32]
        k.CloseHandle.argtypes = [h]
        nt = ctypes.WinDLL("ntdll")
        nt.NtResumeProcess.restype = ctypes.c_long
        nt.NtResumeProcess.argtypes = [h]
        _WIN = (k, nt)
    return _WIN


class _Job:
    """Задание Windows на одну печать: пускач стартует приостановленным, входит
    в задание и только потом пускается — так браузер Edge и все его дети
    рождаются внутри и гаснут разом в `close`. Не завелось (не Windows, отказ
    системы) — `h` пуст, и печать идёт как без задания."""

    def __init__(self) -> None:
        self.h = None
        if sys.platform != "win32":
            return
        try:
            k = _win()[0]
            h = k.CreateJobObjectW(None, None)
            if not h:
                return
            lim = _ExtLimit()
            # движок упал посреди печати — Edge гаснет вместе с ним
            lim.Basic.LimitFlags = _KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(h, _JOB_EXT_LIMITS, ctypes.byref(lim), ctypes.sizeof(lim)):
                k.CloseHandle(h)
                return
            self.h = h
        except (OSError, AttributeError):
            self.h = None

    def start(self, pid: int) -> bool:
        """Приостановленный пускач — в задание и в работу. Не вошёл в задание —
        всё равно пускается (дерево гасит уже не задание); False — не пустился."""
        k, nt = _win()
        hp = k.OpenProcess(_PROC_RIGHTS, False, pid)
        if not hp:
            return False
        try:
            if not k.AssignProcessToJobObject(self.h, hp):
                self.close()
            return nt.NtResumeProcess(hp) == 0
        finally:
            k.CloseHandle(hp)

    def close(self) -> None:
        """Погасить все процессы печати. Счётчик живых в задании обнуляется
        сразу, а файлы процессы отпускают позже — ждёт этого `_drop`/`_reap`
        по самой папке, а не по счётчику."""
        if not self.h:
            return
        k = _win()[0]
        h, self.h = self.h, None
        try:
            k.TerminateJobObject(h, 1)
        finally:
            k.CloseHandle(h)


def edge_path() -> str | None:
    """msedge.exe этой машины или None. `$DENTART_EDGE` перевешивает поиск
    (Edge в нестандартном месте; прогон проверяет ветку «Edge нет» путём в
    никуда) — названный путь не найден = Edge нет, без угадывания дальше."""
    forced = os.environ.get("DENTART_EDGE", "").strip().strip("\"'")
    if forced:
        return forced if os.path.isfile(forced) else None
    if sys.platform != "win32":
        return None
    cands = []
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            cands.append(os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"))
    try:
        import winreg
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion"
                                          r"\App Paths\msedge.exe") as k:
                    cands.append(winreg.QueryValue(k, None))
            except OSError:
                pass
    except ImportError:                                  # pragma: no cover
        pass
    return next((c for c in cands if c and os.path.isfile(c)), None)


def available() -> bool:
    return edge_path() is not None


def _room() -> pathlib.Path:
    """Корень печати в папке данных (там же, где файлы пациентов)."""
    return (storage._data_dir() or pathlib.Path("data")) / "tmp" / "pdf"


def sweep(now: float | None = None) -> int:
    """Снять хвосты прошлых падений; живые соседи (моложе `_STALE_S`) целы."""
    root, n = _room(), 0
    now = time.time() if now is None else now
    try:
        entries = list(root.iterdir())
    except OSError:
        return 0
    for d in entries:
        try:
            if now - d.stat().st_mtime > _STALE_S:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        except OSError:
            pass
    return n


def sweep_on_start() -> None:
    """Шаг старта движка: печать сейчас не идёт ни у кого, поэтому снимается
    ВСЁ в папке печати, не только старое. Без этого хвост с медданными после
    падения пролежал бы до следующей подписи — а это недели. Старт не валит
    никогда: уборка — не причина, по которой программа не открылась."""
    try:
        n = sweep(now=float("inf"))
        if n:
            logging.getLogger("startup").warning("pdf: снято хвостов печати: %d", n)
    except Exception as e:                               # noqa: BLE001
        logging.getLogger("startup").warning("pdf: уборка хвостов не удалась: %r", e)


def leftovers() -> list[str]:
    """Что лежит в папке печати сейчас (прогон: после подписи — пусто)."""
    try:
        return sorted(p.name for p in _room().iterdir())
    except OSError:
        return []


def html_to_pdf(page: str) -> bytes:
    """Самодостаточный HTML → байты PDF. Блокирует ~1 с: звать в потоке."""
    edge = edge_path()
    if not edge:
        raise PdfError("pdf_none")
    sweep()
    work = _room() / secrets.token_hex(8)
    job = _Job()
    try:
        work.mkdir(parents=True)
        src, out = work / "sheet.html", work / "sheet.pdf"
        src.write_text(page, encoding="utf-8")
        args = [edge, "--headless", "--disable-gpu", "--no-first-run",
                "--no-default-browser-check", "--disable-extensions",
                "--disable-sync", "--no-pdf-header-footer",
                f"--user-data-dir={work / 'profile'}",
                f"--print-to-pdf={out}", src.as_uri()]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | (_CREATE_SUSPENDED if job.h else 0)
        # своё временное Edge (под нагрузкой — занятые файлы *.tmp) — тоже в
        # папке печати, а не в %TEMP% движка: его снимает та же уборка
        tmp = work / "tmp"
        tmp.mkdir()
        env = {**os.environ, "TEMP": str(tmp), "TMP": str(tmp)}
        t0 = time.monotonic()
        deadline = t0 + TIMEOUT_S
        # ⛔ Без труб: трубы stdout/stderr наследует фоновый Edge, и ожидание
        # их закрытия (`run(capture_output=…)`) длилось, пока жив ОН, — а он
        # бывает жив минутами после готового листа. Готовый PDF лежал, а
        # подпись отвечала `pdf_err` по потолку.
        try:
            p = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, creationflags=flags, env=env)
        except OSError as e:
            _say_failed(f"Edge не запустился: {e!r}", t0, out, None)
            raise PdfError("pdf_err") from None
        try:
            if job.h and not job.start(p.pid):
                _say_failed("пускач Edge не пустился из задания", t0, out, None)
                raise PdfError("pdf_err")
            # выход запущенного msedge.exe — не конец печати: он бывает лишь
            # пускачом и выходит за доли секунды, а лист дописывает фоновый
            # Edge. Поэтому готовность — целый файл, а не код возврата
            while True:
                try:
                    data = _whole_pdf(out)
                except PdfError:
                    _say_failed("лист больше потолка PDF", t0, out, p.poll())
                    raise
                if data is not None:
                    return data
                if time.monotonic() >= deadline:
                    code = p.poll()
                    _say_failed("целого листа нет к потолку" if code is not None
                                else "пускач Edge не вышел к потолку", t0, out, code)
                    raise PdfError("pdf_err")
                time.sleep(_POLL_S)
        finally:
            job.close()
            if p.poll() is None:
                p.kill()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
    finally:
        job.close()
        _drop(work)


def _say_failed(why: str, t0: float, out: pathlib.Path, code: int | None) -> None:
    """Отказ печати — строкой в журнал движка. Окно подписи говорит человеку
    только «не вышло»; без этой строки причину у клиники не восстановить:
    папка печати к этому мигу уже снимается, Edge следов не оставляет.
    Медданных в строке нет: ни листа, ни имени, только размер файла."""
    try:
        size = out.stat().st_size if out.exists() else -1
    except OSError:
        size = -1
    log.warning("pdf: %s (%.1f с из %d; код пускача %s; файл %s)",
                why, time.monotonic() - t0, TIMEOUT_S,
                "-" if code is None else code, "нет" if size < 0 else f"{size} б")


def _whole_pdf(out: pathlib.Path) -> bytes | None:
    """Байты листа, если он дописан, иначе None. Целый — по хвосту `%%EOF`,
    а не по замершему размеру: Edge пишет его последним, проверка не требует
    паузы на обычном пути и не примет за готовый лист застрявшую запись.
    Файл, занятый пишущим Edge, не читается — это тоже «ещё нет»."""
    try:
        if out.stat().st_size > _PDF_MAX:
            raise PdfError("pdf_err")
        data = out.read_bytes()
    except OSError:
        return None
    if data.startswith(b"%PDF-") and data[-64:].rstrip().endswith(b"%%EOF"):
        return data
    return None


def _drop(work: pathlib.Path) -> None:
    """Снять папку печати. Лист (`sheet.html`, `sheet.pdf`) Edge открытым не
    держит, он уходит здесь же, до ответа; профиль держат процессы Edge, пока
    не выйдут. Несколько попыток здесь, остальное — фоновый `_reap`."""
    for _ in range(10):
        shutil.rmtree(work, ignore_errors=True)
        if not work.exists():
            return
        time.sleep(0.2)
    threading.Thread(target=_reap, args=(work,), name="pdf-reap", daemon=True).start()


def _reap(work: pathlib.Path) -> None:
    """Добрать папку печати, как только её отпустит последний процесс Edge.
    Не отпустил за `_REAP_S` — строка в журнал, дальше снимет `sweep`."""
    end, step = time.monotonic() + _REAP_S, _REAP_STEP_S
    while time.monotonic() < end:
        time.sleep(step)
        shutil.rmtree(work, ignore_errors=True)
        if not work.exists():
            return
        step = min(step * 1.5, 5.0)
    log.warning("pdf: папка печати занята дольше %d с, её снимет уборка", _REAP_S)
