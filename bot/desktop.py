"""Лаунчер движка оболочки Tauri: папка клиники, окружение, сервер под словом оболочки (контракт § 2)."""
# префикс DENTART_ у переменных не менять: его несут dental.env установленных клиник
from __future__ import annotations

import logging
import os
import pathlib
import shutil
import sys
import threading
import time
import urllib.request

from app import logrotate, sidecar  # предзагрузочный слой: без проекта и без побочных действий


def exe_dir() -> pathlib.Path:
    if getattr(sys, "frozen", False):  # PyInstaller
        exe = pathlib.Path(sys.executable).resolve()
        # корень движка — папка оболочки над engine (install.json, demo.flag); по имени файла,
        # а не по окружению: запуск за UAC окружения оболочки не получает
        if exe.name.lower() == sidecar.ENGINE_EXE.lower():
            return exe.parent.parent
        return exe.parent
    return pathlib.Path(__file__).resolve().parent


def bundle_dir() -> pathlib.Path:
    return pathlib.Path(getattr(sys, "_MEIPASS",
                                pathlib.Path(__file__).resolve().parent))


def _fatal_dir(path: pathlib.Path, err: Exception) -> None:
    """Папка клиники недоступна: `fatal` оболочке с путём (лога ещё нет), иначе — «ярлык не работает»."""
    text = (f"DentPilot nu poate folosi dosarul cu datele clinicii:\n\n{path}\n\n"
            f"{err.__class__.__name__}: {err}\n\n"
            "Verificați drepturile pe acest dosar sau porniți instalarea din nou.")
    SHELL.send("fatal", text=text, log="")      # лога ещё нет: папки нет
    raise SystemExit(sidecar.EXIT_FATAL)


def _box(msg: str) -> None:
    """Предупредить: оболочке — `warn`; собранному без оболочки — окно Windows; из исходников — stderr."""
    if SHELL is not None:
        logging.warning("(motor Tauri: warn) %s", msg)
        SHELL.warn(msg)
        return
    if getattr(sys, "frozen", False):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, "DentPilot", 0x10)
            return
        except Exception:                  # noqa: BLE001 — не на Windows / нет user32
            pass
    print(msg, file=sys.__stderr__ or sys.stdout)


def data_root() -> pathlib.Path:
    """Куда положено: `$DENTART_DATA_DIR` процесса, иначе `%ProgramData%\\DentPilot`; не от положения exe."""
    raw = os.environ.get("DENTART_DATA_DIR", "").strip().strip("\"'")
    if raw and pathlib.Path(raw).is_absolute():
        return pathlib.Path(raw)
    return pathlib.Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "DentPilot"


BASE = exe_dir()
SHELL: sidecar.Link | None = None     # труба к оболочке Tauri; ставится ниже

# первое дело лаунчера: запуск за UAC делает одну операцию и выходит до mkdir и лога — папки
# клиники достались бы администратору (что бывает за UAC — `app/privileged.py`)
from app import privileged  # noqa: E402 — предзагрузочный слой, без проекта

# раскладка — своей функцией (второй вычислитель разошёлся бы молча), окружение за UAC не
# доезжает; корень — свой: у движка это папка оболочки, туда ляжет копия мастера
if (_code := privileged.handle_argv(sys.argv[1:], data_root, BASE)) is not None:
    raise SystemExit(_code)

# проверка сборки: выходит до папки клиники, лога, базы и оболочки
if sys.argv[1:] == ["--check-seal"]:
    from app.core import app_key
    _said = app_key.self_check()
    print(_said)
    raise SystemExit(0 if _said == "ok" else 1)


def _internal_text() -> str:
    return ("DentPilot nu a putut porni din cauza unei erori interne.\n"
            "Detalii: data\\dentpilot.log (ultimele linii).\n"
            "Trimiteti fisierul la contact@dentpilot.md — va ajutam.")


def _port_text() -> str:
    return (f"DentPilot nu a putut porni: portul {PORT} este ocupat de alt program.\n"
            f"Inchideti programul care ocupa portul sau setati DENTART_PORT in dental.env.")


def _engine_crash(kind, value, tb) -> None:
    """Исключение, долетевшее до верха модуля у движка: трейсбек — в stderr
    (файл после подмены ниже), оболочке — `fatal`, выход с кодом 2, а не 1 —
    кодов у контракта три: 0, 2, 3."""
    import traceback
    try:
        traceback.print_exception(kind, value, tb)
        sys.stderr.flush()
        logging.error("UNCAUGHT", exc_info=(kind, value, tb))
    except Exception:  # noqa: BLE001 — сказать оболочке важнее
        pass
    SHELL.send("fatal", text=_internal_text(), log=SHELL.log)
    os._exit(sidecar.EXIT_FATAL)


# режим — по окружению процесса и до слияния dental.env (строка в файле его не включит); трубы
# забираются здесь, до первого print и подмены stdout: чужая строка не попадёт оболочке
_SHELL_TOKEN = os.environ.get(sidecar.TOKEN_ENV, "")
if sidecar.active():
    SHELL = sidecar.take(BASE)
# без оболочки не запускаемся: сервер без окна нечем ни увидеть, ни закрыть; отказ — до
# вычисления корня, чтобы не заводить папку клиники и не трогать картотеку
if SHELL is None:
    _box("DentPilot-Engine.exe este motorul programului și nu pornește singur.\n"
         "Porniți DentPilot din meniul Start sau cu DentPilot.exe.")
    raise SystemExit(sidecar.EXIT_FATAL)
sys.excepthook = _engine_crash
# из исходников без явной папки данных движок ушёл бы в настоящую картотеку машины
# (%ProgramData%\DentPilot); стенды папку называют сами
if not getattr(sys, "frozen", False) and not os.environ.get("DENTART_DATA_DIR", "").strip():
    SHELL.send("fatal", log="", text=(
        "Motorul DentPilot pornit din surse fără DENTART_DATA_DIR: ar folosi "
        "datele reale ale acestui calculator (%ProgramData%\\DentPilot).\n"
        "Setați DENTART_DATA_DIR spre un dosar de test."))
    raise SystemExit(sidecar.EXIT_FATAL)

ROOT = data_root()

# где картотека лежит — до mkdir и первого открытия базы: позже журнал назначения уже заведён и
# любой ответ — «картотека в обоих корнях»; ветки — `app/relocate.py`
from app import relocate  # noqa: E402 — предзагрузочный слой, без проекта

ROOT, _verdict = relocate.root_for(ROOT)
data_dir = ROOT / "data"

# жёстко, до слияния dental.env: строка в файле, лежащем в этой же папке, развела бы корни
# приложения и лаунчера (база одна, профиль другой — видно со второго запуска)
os.environ["DENTART_DATA_DIR"] = str(ROOT)


def profile_dir() -> pathlib.Path:
    """Профиль WebView2 окна — у учётки Windows, не в ProgramData: кука входа досталась бы другому."""
    raw = os.environ.get("DENTART_PROFILE_DIR", "").strip().strip("\"'")
    if raw and pathlib.Path(raw).is_absolute():
        return pathlib.Path(raw)
    local = os.environ.get("LOCALAPPDATA") or str(pathlib.Path.home() / "AppData" / "Local")
    return pathlib.Path(local) / "DentPilot" / "webview"


PROFILE_DIR = profile_dir()

# вердикт — жёстко, обеими ветками: строка в dental.env рисовала бы экран раздвоения на здоровой
# машине; едет путь источника — факты о нём страница снимает в момент показа
if _verdict["outcome"] == "split" and _verdict["source"]:
    os.environ[relocate.SPLIT_ENV] = str(_verdict["source"]["root"])
else:
    os.environ.pop(relocate.SPLIT_ENV, None)

# первое, что может отказать беззвучно (права на ProgramData): лога и stderr ещё нет — жалоба вслух
try:
    data_dir.mkdir(parents=True, exist_ok=True)
except OSError as e:
    _fatal_dir(data_dir, e)

# stderr — в файл и дескриптором: трейсбек нативного кода не уйдёт в непрочитанную трубу; выше
# первого чтения dental.env — падение на его разборе останется в логе
_err_log = data_dir / "dentpilot.err.log"
logrotate.roll_if_big(_err_log)         # открывается раз на запуск — и сдвигается тогда же
sidecar.stderr_to(_err_log)

# лог — обработчиком ротации, он открывает файл в utf-8: в ANSI клиники (cp1250) logging выбросил
# бы русскую запись целиком, а у разработчика (cp1251) дефекта не видно
logging.basicConfig(
    handlers=[logrotate.handler(data_dir / "dentpilot.log")], level=logging.WARNING,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
SHELL.log = str(data_dir / "dentpilot.log")

# вердикт — в лог здесь, где лог уже есть; WARNING: поддержка узнаёт без расспросов; окна нет ни
# на одной ветке — `unconfirmed` норма здоровой установки
if _verdict["outcome"] != "no-origin":
    logging.warning("раскладка: %s (%s); корень запуска %s; блокировки: %s",
                    _verdict["outcome"], _verdict["why"], ROOT,
                    _verdict["blockers"] or "нет")

cfg_path = ROOT / "clinic.json"
if not cfg_path.exists():
    # первый запуск: показ — профиль с врачами и прайсом, клиника — пустой шаблон; выдуманный
    # врач в боевом журнале опаснее демо-пациента: на него запишут живого человека
    src = "clinic.json" if (BASE / "demo.flag").exists() else "clinic_new.json"
    shutil.copy(bundle_dir() / "app" / src, cfg_path)

from app import install_info  # noqa: E402 — предзагрузочный слой, без проекта

env_path = ROOT / "dental.env"
if not env_path.exists():
    # канал — только при первом создании файла, из намерения установщика: иначе чистая установка
    # молча возвращала канарейку на stable; дальше файлом владеет клиника
    try:
        _info = install_info.read(BASE)
    except install_info.InstallInfoError as e:
        # молча подставить stable нельзя, а держать клинику из-за битого файла программы
        # несоразмерно — громко и дальше
        logging.error("install.json не читается: %s", e)
        _box(f"install.json:\n{e}\n\nProgramul pornește pe canalul obișnuit.")
        _info = None
    env_path.write_text(
        "# Parola jurnalului /admin (gol = deschis):\nADMIN_KEY=\n"
        + install_info.channel_line(_info),
        encoding="utf-8",
    )
from app import envfile  # noqa: E402 — путь к env вычислен строкой выше

for k, v in envfile.read_all(env_path).items():
    os.environ.setdefault(k, v)

os.environ.setdefault("CLINIC_CONFIG", str(cfg_path))
os.environ.setdefault("DATABASE_URL", f"sqlite:///{data_dir / 'dental.db'}")

# путь к env-файлу — для страниц настроек (сеть, пароль внешней копии)
os.environ["DENTART_ENV_FILE"] = str(env_path)

# профиль заставки сторожа — рядом с профилем окна: в папке данных его обходил icacls установщика,
# пока писал WebView2 («Nu am putut acorda drepturi»); после слияния dental.env — файл не перебьёт
os.environ["DENTART_WATCH_PROFILE"] = str(PROFILE_DIR.with_name(PROFILE_DIR.name + "-watch"))

# режим и токен — жёстко, обеими ветками, после слияния dental.env: строка в файле открыла бы
# адрес оболочки токеном, которого она не давала; приложение спрашивает оболочку, не окружение
os.environ[sidecar.ENV] = sidecar.MODE
if _SHELL_TOKEN:
    os.environ[sidecar.TOKEN_ENV] = _SHELL_TOKEN
else:
    os.environ.pop(sidecar.TOKEN_ENV, None)


def _auto_backup() -> None:
    """Копия базы на старте; логика — в `app.core.autobackup`: тело лаунчера тестами неимпортируемо."""
    try:
        from app.core import autobackup
        done = autobackup.make_backup(data_dir)
        if done is not None:
            logging.warning("Auto-backup: %s", done.name)
    except Exception as e:  # noqa: BLE001 — бэкап не должен блокировать старт
        logging.warning("Auto-backup FAILED: %r", e)


# порт правит клиника (так советует «portul este ocupat»): мусор ожидаем, а падение здесь, до
# excepthook и любого окна, — ярлык «не делает ничего»
_port_raw = os.environ.get("DENTART_PORT", "").strip()
PORT = envfile.parse_port(_port_raw) or 8088
if _port_raw and envfile.parse_port(_port_raw) is None:
    logging.error("DENTART_PORT invalid: %r - folosim 8088", _port_raw)
    _port_warn = (f'DENTART_PORT invalid: "{_port_raw}" — se folosește portul '
                  f"8088.\nCorectați valoarea în dental.env "
                  f"(un număr între 1 și 65535).")
    SHELL.warn(_port_warn)          # у движка окон нет: покажет оболочка
# Доступ с телефона (Setări → Acces de pe telefon): 0.0.0.0 ТОЛЬКО по явному
# DENTART_LAN=1 из dental.env. По умолчанию — 127.0.0.1, сетевого доступа НЕТ.
# Окно оболочки и проверка второго экземпляра ходят через loopback в обоих режимах.
HOST = "0.0.0.0" if os.environ.get("DENTART_LAN", "").strip() == "1" else "127.0.0.1"
URL = f"http://127.0.0.1:{PORT}/admin"


def _install_mode() -> str:
    """Режим установки (deployment-modes.md): `install.json` рядом с программой;
    без файла (исходники, стенд) — `DENTART_MODE`, и только у несобранной."""
    try:
        info = install_info.read(BASE)
    except install_info.InstallInfoError:
        info = None
    if info:
        return info["mode"]
    if not getattr(sys, "frozen", False):
        m = os.environ.get("DENTART_MODE", "").strip()
        if m in install_info.MODES:
            return m
    return install_info.MODE_DEFAULT


def _session_policy(mode: str) -> str:
    """Переживает ли вход перезапуск окна (`session` в `ready`): на общем ПК — нет, профиль при этом постоянный."""
    raw = os.environ.get("DENTART_SESSION", "").strip().lower()
    if raw in ("keep", "clear"):
        return raw
    return "clear" if mode == "shared_pc" else "keep"


_MUTEX = None


def _claim_instance() -> bool:
    """Первый ли экземпляр на порту: мьютекс Windows видно до сервера первого; не Windows — первый."""
    global _MUTEX
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        _MUTEX = k32.CreateMutexW(None, False, f"Local\\DentPilot-{PORT}")
        return k32.GetLastError() != 183          # ERROR_ALREADY_EXISTS
    except Exception:  # noqa: BLE001 — не Windows / нет kernel32
        return True


def _already_running() -> bool:
    """Слушает ли наш порт первый экземпляр: двойной клик по ярлыку в клинике — норма."""
    try:
        with urllib.request.urlopen(
                f"http://127.0.0.1:{PORT}/health", timeout=1.5) as r:
            return b'"dentpilot"' in r.read(200)  # отпечаток, не общий {"ok":true}
    except Exception:  # noqa: BLE001 — порт свободен или занят не нами
        return False


def _port_free_probe() -> bool:
    """Порт реально свободен? EXCLUSIVE-бинд пробой: uvicorn на Windows ставит
    SO_REUSEADDR и «успешно» биндится ПОВЕРХ чужого reuse-сервера — коннекты
    продолжают идти чужому (split-brain без единой ошибки, проверено тестом)."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", PORT))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _make_server(**extra):
    import uvicorn

    from app.main import app  # noqa: E402 — env уже настроен

    config = uvicorn.Config(app, host=HOST, port=PORT,
                            log_level="warning", log_config=None, **extra)
    return uvicorn.Server(config)


def _wait_ready(timeout: float = 25.0, alive=None) -> bool:
    """`alive` — жив ли ещё поток сервера: упавший сервер не ждём до срока."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if alive is not None and not alive():
            return False
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{PORT}/health", timeout=1):
                return True
        except Exception:  # noqa: BLE001
            time.sleep(0.4)
    return False


def _prepare(stage=lambda *a: None) -> None:
    """База до старта приложения, пока её никто не держит: восстановление, затем ключ, копия последней."""
    try:
        from app.core import restore
        if (done := restore.apply_pending(data_dir, ROOT)):
            logging.warning("DB restore: %s", done)
    except Exception as e:  # noqa: BLE001 — восстановление не должно блокировать старт
        logging.error("DB restore FAILED: %r", e)
    try:
        from app.core import dbkey
        if (done := dbkey.apply_pending(data_dir)):
            logging.warning("DB crypt: %s", done)
    except Exception as e:  # noqa: BLE001 — переезд не должен блокировать старт
        logging.error("DB crypt FAILED: %r", e)
    stage("Se face copia de rezervă…", 38)
    _auto_backup()


def _start_failed() -> str:
    """Сервер не поднялся: порт перехватили после пробы или сервер упал сам — сказать, что из двух."""
    port_taken = not _port_free_probe() and not _already_running()
    logging.error("Server did not start on port %s (port_taken=%s)", PORT, port_taken)
    return _port_text() if port_taken else _internal_text()


# Остановка движка (контракт § 2: выход не дольше 10 с после слова оболочки,
# потом она снимает задание). Запросам на лету — STOP_GRACE_S, всей остановке
# — STOP_BUDGET_S; остаток — на закрытие базы и выход.
STOP_GRACE_S = 4
STOP_BUDGET_S = 8.0


def _engine_main(link: sidecar.Link, version: str) -> None:
    """Движок оболочки Tauri: запуск под заставкой оболочки, разговор строками
    `DP1` и честная остановка по её слову. Код выхода — контракт: 0
    остановлен, 2 `fatal`, 3 `busy`."""
    try:
        code = _engine(link, version)
    except Exception:  # noqa: BLE001 — что угодно = `fatal`, а не код 1 без слова
        logging.error("motor: UNCAUGHT", exc_info=True)
        link.send("fatal", text=_internal_text(), log=link.log)
        code = sidecar.EXIT_FATAL
    logging.warning("DentPilot exit code=%s pid=%s", code, os.getpid())
    logging.shutdown()
    # сервер, фоновые циклы и база к этой строке закрыты; чужой поток (`to_thread` внешней копии,
    # не-фоновый поток библиотеки) не держит процесс сверх срока контракта
    os._exit(code)


def _engine(link: sidecar.Link, version: str) -> int:
    from app import brand
    try:
        from app.core import theme
        primary = theme.current()["primary"]
    except Exception as e:  # noqa: BLE001 — тема украшает, запуск важнее
        logging.warning("тема для заставки не прочиталась: %r", e)
        primary = brand.hexc(brand.TEAL)
    link.send("hello", version=version, color=primary, pid=os.getpid())

    # слово оболочки слушаем сразу: окно закрыли под заставкой — сервер не поднимаем; подготовку
    # базы не обрываем — проверка после неё
    stop = threading.Event()
    why = {"v": ""}

    def on_stop(reason: str) -> None:
        why["v"] = reason
        stop.set()
    link.listen(on_stop)

    # Второй экземпляр (вторая учётка Windows, стенд): первой отвечает
    # оболочка, мьютекс — страховка (§ 2 «Второй запуск»). Своего сервера нет —
    # `busy` с адресом первого, оболочка покажет его.
    first = _claim_instance()
    if not first or _already_running():
        if _already_running() or (_wait_ready(10.0) and _already_running()):
            logging.warning("Already running on port %s - busy for the shell", PORT)
            link.send("busy", url=URL)
            return sidecar.EXIT_BUSY
        logging.warning("instance mutex held but no server - starting anyway")
    if not _port_free_probe():
        logging.error("Port %s is occupied by a foreign program - not starting", PORT)
        link.send("fatal", text=_port_text(), log=link.log)
        return sidecar.EXIT_FATAL

    def stage(text: str, pct: int, upto: int = 0) -> None:
        link.send("stage", text=text, pct=pct, upto=upto)

    t0 = time.monotonic()
    stage("Se pornește DentPilot…", 6)        # этапы — на заставку оболочки
    stage("Se pregătește baza de date…", 16)
    _prepare(stage)
    t1 = time.monotonic()
    if stop.is_set():
        logging.warning("остановка до старта сервера (%s)", why["v"])
        return sidecar.EXIT_STOP
    stage("Se pornește registrul…", 55, 92)
    server = _make_server(timeout_graceful_shutdown=STOP_GRACE_S)
    # не фоновый и не основной: остановка — `should_exit` отсюда с честным ожиданием; сигналов
    # uvicorn вне основного потока не ставит
    th = threading.Thread(target=server.run, name="uvicorn")
    th.start()
    if not (_wait_ready(alive=th.is_alive) and _already_running()):
        link.send("fatal", text=_start_failed(), log=link.log)
        server.should_exit = True
        th.join(STOP_BUDGET_S)
        return sidecar.EXIT_FATAL
    logging.warning("запуск: журнал готов за %.1f с (база и копия %.1f, сервер %.1f)",
                    time.monotonic() - t0, t1 - t0, time.monotonic() - t1)
    mode = _install_mode()
    link.send("ready", url=URL, port=PORT, session=_session_policy(mode),
              data=str(ROOT), lan=HOST == "0.0.0.0")

    while th.is_alive() and not stop.wait(0.5):
        pass
    if not stop.is_set():
        logging.error("сервер остановился сам, без слова оболочки")
        link.send("fatal", text=_internal_text(), log=link.log)
        return sidecar.EXIT_FATAL
    t2 = time.monotonic()
    logging.warning("остановка по слову оболочки (%s)", why["v"])
    server.should_exit = True
    th.join(STOP_BUDGET_S)
    if th.is_alive():
        logging.error("сервер не остановился за %.0f с — выходим", STOP_BUDGET_S)
    else:
        logging.warning("сервер остановлен за %.1f с", time.monotonic() - t2)
    return sidecar.EXIT_STOP


def main() -> None:
    from app.engine import APP_VERSION
    logging.warning("DentPilot start v%s port=%s mode=tauri pid=%s", APP_VERSION, PORT,
                    os.getpid())
    _engine_main(SHELL, APP_VERSION)    # выходит сам, с кодом контракта


if __name__ == "__main__":
    main()
