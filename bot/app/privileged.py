"""Операции за UAC: закрытый список, не запуск команды (устройство — правило карты `updates.md`)."""
# предзагрузочный слой: лаунчер зовёт модуль первой строкой, и импорт проекта поднял бы за UAC
# ещё и сервер — из проекта здесь только такие же модули слоя
from __future__ import annotations

import pathlib
import re
import shutil
import sys
import time

# Метка привилегированного запуска. Своя, а не позиционная: случайный аргумент
# (путь к файлу из «Открыть с помощью») не должен попадать в эту ветку.
FLAG = "--privileged"

# ключ записи установщика (AppId из DentPilot.iss, `_is1` дописывает Inno); создаёт его только
# установщик — выдуманная запись в «Программах и компонентах» ничего не удаляла бы
UNINST_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
              r"\{B8836ACC-EA41-4B1C-9FEB-DC61ADD35754}_is1")

# ровно три числа: значение уходит в реестр машины
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


class Refused(Exception):
    """Операция отклонена ДО всякого действия: имя не из списка или аргумент
    не прошёл проверку. Отдельный тип, чтобы отказ не путался со сбоем."""


def _set_uninstall_version(args: list[str], data_root=None, base=None) -> str:
    """`DisplayVersion` (и версия в `DisplayName`) записи установщика; нет записи — править нечего."""
    if len(args) != 1 or not VERSION_RE.match(args[0]):
        raise Refused(f"версия должна быть ровно тремя числами, получено {args!r}")
    version = args[0]
    import winreg

    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, UNINST_KEY, 0,
                                winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                cur = str(winreg.QueryValueEx(k, "DisplayVersion")[0])
                if cur == version:
                    return f"уже {version}"
                winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
                try:
                    name = str(winreg.QueryValueEx(k, "DisplayName")[0])
                    if cur and cur in name:
                        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ,
                                          name.replace(cur, version))
                except OSError:
                    pass
                return f"{cur} -> {version}"
        except FileNotFoundError:
            continue
    return "записи установщика нет — править нечего"


# имена в рабочей папке обновления знают обе стороны, путь не передаётся: путь в аргументах
# был бы той дырой, ради которой список операций закрыт
WORK_SUBDIR = "updates"
REQUEST_NAME = "install.request"
RESULT_NAME = "install.result"

# Сколько может весить установщик. Нижняя граница — от оборванной закачки
# (urllib не считает обрыв ошибкой), верхняя — чтобы не класть в Program Files
# что попало.
MIN_EXE, MAX_EXE = 5_000_000, 300_000_000


def _self_exe() -> "pathlib.Path":
    """Свой файл — у процесса, не из аргументов; своя функция — шов для проверок (прогон идёт на python.exe)."""
    return pathlib.Path(sys.executable).resolve()


def _layout(base=None) -> tuple:
    """(корень, файл программы, движок ли): корень даёт лаунчер; без него — по имени своего файла."""

    from .sidecar import ENGINE_EXE            # константа предзагрузочного слоя
    exe = _self_exe()
    engine = exe.name.lower() == ENGINE_EXE.lower()
    if base is not None:
        root = pathlib.Path(base)
    else:
        root = exe.parent.parent if engine else exe.parent
    return root, (root / "DentPilot.exe" if engine else exe), engine


# ---------- обновление установщиком ----------

# Имена (как у описания и итога выше): обе стороны их знают, путей никто не передаёт.
SETUP_NEW = "DentPilot-Setup.new.exe"     # в папке клиники: кладёт обычный процесс
SETUP_DIR = "updates"                     # в папке программы: пишет только администратор
SETUP_NAME = "DentPilot-Setup.exe"
SETUP_LOG = "setup.log"
SETUP_LOG_PREV = "setup.prev.log"         # журнал прошлой попытки: /LOG= перезаписывает
STARTED = "started"                       # итог «мастер УЖЕ запущен»: программа гасит себя сама
# Как запускается мастер: отдельно, без консоли — и ВНЕ «задания» оболочки
# (`_spawn_setup`). Числа из WinBase.h: в `subprocess` их нет.
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
# верим только этим отпечаткам: действительную подпись купит кто угодно; перед продлением
# сертификата — выпуск с двумя отпечатками, иначе стоящие программы отвергнут новый установщик
SIGNERS = frozenset({"07D3BC7B7B63F6F0A54553034A2E27019D3A9C2C"})
# Тихая установка поверх: без окон и вопросов, без перезагрузки; программу
# установщик закроет сам (Restart Manager), если она ещё открыта.
SETUP_FLAGS = ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
               "/FORCECLOSEAPPLICATIONS", "/SP-")


def _current_version(exe) -> tuple | None:
    """Версия стоящей программы — из свойств её файла. Шов для проверок: из
    исходников `sys.executable` — это python.exe со своей версией."""
    from . import authenticode
    return authenticode.file_version(exe)


def _spawn_setup(setup, result, log) -> None:
    """Мастер — отдельно, без ожидания, списком аргументов; с выходом из задания оболочки, иначе погиб бы с ней."""
    import subprocess
    subprocess.Popen([str(setup), *SETUP_FLAGS, f"/LOG={log}", f"/RESULT={result}"],
                     creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
                     | CREATE_BREAKAWAY_FROM_JOB,
                     close_fds=True)


def _install_setup(args: list[str], data_root=None, base=None) -> str:
    """Новая версия подписанным установщиком, без аргументов: проверки над копией, «started» — последним."""
    if args:
        raise Refused(f"операция не принимает аргументов, получено {args!r}")
    import hashlib
    import json
    from . import authenticode

    prog_root, exe, _engine = _layout(base)
    root = data_root() if callable(data_root) else data_root
    if root is None:
        raise Refused("папка клиники не найдена — источник обновления неизвестен")
    work = pathlib.Path(root) / WORK_SUBDIR
    src = work / SETUP_NEW
    result = work / RESULT_NAME

    def done(text: str) -> str:
        try:
            result.write_text(text, encoding="utf-8")
        except OSError:
            pass
        return text

    if not src.exists():
        return done("нет установщика")
    try:
        want = json.loads((work / REQUEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return done("нет описания обновления")
    # дальше — только копия: исходник в папке клиники мог смениться после проверки
    dst = prog_root / SETUP_DIR / SETUP_NAME
    try:
        dst.parent.mkdir(exist_ok=True)
        dst.unlink(missing_ok=True)
        shutil.copyfile(src, dst)
    except OSError as e:
        return done(f"установщик не скопирован: {e}")
    # исходник убрать сразу: при «started» программа гасится, и ~38 МБ лежали бы в папке клиники
    # до следующего обновления
    try:
        src.unlink()
    except OSError:
        pass
    size = dst.stat().st_size
    if not MIN_EXE <= size <= MAX_EXE:
        return done(f"размер не годится: {size}")
    with open(dst, "rb") as f:
        if f.read(2) != b"MZ":
            return done("это не программа Windows")
    if str(want.get("size")) != str(size):
        return done("размер разошёлся с описанием")
    h = hashlib.sha256()
    with open(dst, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != str(want.get("sha256", "")).lower():
        return done("отпечаток разошёлся с описанием")
    signer = authenticode.signer_thumbprint(dst)
    if signer not in SIGNERS:
        return done("установщик подписан не DentPilot" if signer
                    else "у установщика нет действительной подписи")
    # не новее — отказ: настоящий, но старый установщик откатил бы программу поверх мигрированной базы
    new = authenticode.file_version(dst)
    cur = _current_version(exe)
    if new is None or (cur is not None and tuple(new[:3]) <= tuple(cur[:3])):
        return done("установщик не новее стоящей программы")
    # журнал прошлой попытки — в сторону: /LOG= перезаписывает файл, и при «встало со второго раза»
    # причина первой неудачи пропала бы
    try:
        if (work / SETUP_LOG).exists():
            (work / SETUP_LOG).replace(work / SETUP_LOG_PREV)
        result.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        _spawn_setup(dst, result, work / SETUP_LOG)
    except OSError as e:
        # Программа ещё жива — она ждёт «started» — и уберёт за собой сама
        # («cancelled» сторожу). Поэтому отказ словами, как у проверок выше, а
        # НЕ «fail»: «fail» сторож понял бы как «запускай» при живой программе.
        return done(f"установщик не запустился: {e}")
    try:
        # «x»: мастер мог успеть написать свой итог раньше — его слово главнее
        with open(result, "x", encoding="utf-8") as f:
            f.write(STARTED)
    except FileExistsError:
        try:
            return result.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    except OSError:
        pass
    return STARTED


# --- новый первый PIN поверх исчезнувшего auth.json: метка администратора в HKLM (roles-login.md) ---
# из исходников — HKCU (у прогона нет повышения); собранная HKCU не читает: учётка выписала бы метку себе
RESET_KEY = r"Software\DentPilot"
RESET_VALUE = "AuthResetAt"
RESET_BY = "AuthResetBy"        # учётка Windows, подтвердившая, — для ленты
RESET_WINDOW = 15 * 60


def _reset_hive():
    import winreg
    return (winreg.HKEY_LOCAL_MACHINE if getattr(sys, "frozen", False)
            else winreg.HKEY_CURRENT_USER)


def _auth_reset(args: list[str], data_root=None, base=None) -> str:
    if args:
        raise Refused(f"у операции нет аргументов, получено {args!r}")
    import getpass
    import winreg
    with winreg.CreateKeyEx(_reset_hive(), RESET_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, RESET_VALUE, 0, winreg.REG_SZ, str(int(time.time())))
        # кто подтвердил: процесс идёт от учётки, назвавшей себя в UAC
        winreg.SetValueEx(k, RESET_BY, 0, winreg.REG_SZ, getpass.getuser()[:64])
    return "un PIN nou se poate seta în următoarele 15 minute"


def auth_reset_mark() -> tuple[str, str]:
    """(метка времени как записана, учётка подтвердившего); ('', '') — нет.
    Срок и однократность судит `core/auth.reset_grant`; здесь только чтение
    — и только из улья, куда обычной учётке не записать (см. `_reset_hive`)."""
    try:
        import winreg
        with winreg.OpenKey(_reset_hive(), RESET_KEY) as k:
            stamp = str(winreg.QueryValueEx(k, RESET_VALUE)[0])
            try:
                who = str(winreg.QueryValueEx(k, RESET_BY)[0])
            except OSError:
                who = ""
            return stamp, who
    except (OSError, ImportError):
        return "", ""


# закрытый список: ни getattr, ни импорта по имени — словарь и есть граница того, что бывает за UAC
OPS = {"uninstall-version": _set_uninstall_version,
       "install-setup": _install_setup,
       "auth-reset": _auth_reset}


def run_op(name: str, args: list[str], data_root=None, base=None) -> str:
    """Исполнить операцию в привилегированном процессе; `data_root` и `base` — от лаунчера, не из argv."""
    op = OPS.get(name)
    if op is None:
        raise Refused(f"операции {name!r} не существует; известны {sorted(OPS)}")
    # без запасного вызова по TypeError: он ловил бы и ошибку внутри операции и звал бы её второй
    # раз с другими аргументами — за UAC
    return op(list(args), data_root, base)


def handle_argv(argv: list[str], data_root=None, base=None) -> int | None:
    """`None` — обычный запуск; число — код привилегированного: одно дело и выход, без сервера."""
    if len(argv) < 2 or argv[0] != FLAG:
        return None
    try:
        print(run_op(argv[1], argv[2:], data_root, base))
        return 0
    except Refused as e:
        print(f"отклонено: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"не удалось: {e}", file=sys.stderr)
        return 1


def _owner_window(pid: int | None = None) -> int | None:
    """Окно оболочки — хозяин окна UAC: без хозяина запрос мигает на панели и через ~2 мин отменяется сам."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        import os
        want = os.getppid() if pid is None else pid
        user32 = ctypes.windll.user32
        found: list[int] = []
        proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def each(hwnd, _lp):
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if (owner.value == want and user32.IsWindowVisible(hwnd)
                    and not user32.GetWindow(hwnd, 4)):          # 4 = GW_OWNER
                found.append(hwnd)
                return False
            return True
        user32.EnumWindows(proc(each), 0)
        return found[0] if found else None
    except Exception:  # noqa: BLE001 — хозяин окна украшает; без него UAC как было
        return None


def request(name: str, *args: str, _shell=None, _owner=None) -> bool:
    """Запросить UAC; `True` — показан, не «сделано»; аргументы и здесь — не показывать окно ради отказа."""
    if name not in OPS:
        raise Refused(f"операции {name!r} не существует")
    run_op_args = list(args)
    if name == "uninstall-version" and (len(run_op_args) != 1
                                        or not VERSION_RE.match(run_op_args[0])):
        raise Refused(f"аргументы не годятся: {run_op_args!r}")
    if name == "auth-reset" and run_op_args:
        raise Refused(f"аргументы не годятся: {run_op_args!r}")
    if not getattr(sys, "frozen", False):
        # Из исходников поднимать нечего: `sys.executable` — это python.exe,
        # и UAC показал бы клинике окно про интерпретатор.
        return False
    # кавычки вокруг каждого аргумента и никакой оболочки: запускается только наш exe
    line = " ".join(f'"{a}"' for a in [FLAG, name, *run_op_args])
    shell = _shell
    if shell is None:                       # шов для проверок: настоящий UAC
        import ctypes                       # в прогоне не показать
        raw = ctypes.windll.shell32.ShellExecuteW

        def shell(h, *rest):                # хозяин — указателем: число вне int не пролезло бы
            return raw(ctypes.c_void_p(h) if h else None, *rest)
    owner = _owner_window() if _owner is None else (_owner or None)   # шов: 0 = без хозяина
    try:
        return shell(owner, "runas", sys.executable, line, None, 0) > 32
    except (OSError, AttributeError):
        return False
