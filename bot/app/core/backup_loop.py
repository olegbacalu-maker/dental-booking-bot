"""Копии картотеки по расписанию, пока программа запущена: локальная и внешняя раз в сутки, отказ — в ленту и баннер."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import pathlib
import platform
import re
from datetime import datetime, timedelta, timezone

from .. import dpapi, envfile
from .. import engine as eng
from .. import db
from . import autobackup
from . import backup as bkp
from . import license as lic
from . import restore
from .storage import _data_dir

log = logging.getLogger("backup")

TICK = 60.0                                   # секунд между проходами
TICK_ENV = "DENTART_BACKUP_TICK_S"            # стенд: секунды вместо минуты
LOCAL_EVERY = timedelta(hours=24)
EXT_EVERY = timedelta(hours=24)
RETRY = timedelta(minutes=30)                 # после отказа — не ждать сутки
EXT_WAIT = 10.0                               # секунд кнопка ждёт копию, которая уже идёт
STALE_DAYS = 3                                # внешняя копия старше — баннер
KEEP_EXT = 7                                  # архивов в папке назначения
PASS_KEY = "DENTART_BACKUP_PASS"              # dental.env, под DPAPI
AUTO_PREFIX = "dentpilot-auto-"               # ротация трогает только свои
# недописанный архив и открытый снимок базы: до переезда в папку данных он лежал рядом с архивом
_LEFTOVER = re.compile(re.escape(AUTO_PREFIX) + r"[0-9]{8}_[0-9]{4}(?:-(?P<tag>[0-9a-f]{4}))?"
                       r"(\.zip\.tmp|(\.zip)?\.db_snapshot(-journal|-wal|-shm)?)")
META_LOCAL = "backup_local_at"
META_LOCAL_ERR = "backup_local_err"
META_EXT_OK = "backup_ext_ok_at"
META_EXT_ERR = "backup_ext_err"
META_EXT_FILE = "backup_ext_file"             # путь последнего удачного архива: в какой папке копия
# штамп и метка компьютера: две программы с одной папкой не трогают архивы друг друга; без метки — версии до неё
_ARCHIVE = re.compile(re.escape(AUTO_PREFIX) + r"([0-9]{8}_[0-9]{4})(?:-(?P<tag>[0-9a-f]{4}))?\.zip")
EVENT_FAIL = "backup_fail"                    # вид события ленты (card.ACT_ICON)
EVENT_RESTORE = "restore"

_task: asyncio.Task | None = None
_wake: asyncio.Event | None = None
_lock: asyncio.Lock | None = None
_ext_lock = asyncio.Lock()                    # внешний архив пишет кто-то один: цикл или кнопка
_s: dict = {"local_at": None, "local_err": "", "ext_ok_at": None, "ext_err": "",
            "ext_try_at": None, "local_try_at": None, "ext_dir": "", "ext_name": "", "tag": ""}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: datetime | None) -> str:
    return d.isoformat(timespec="seconds") if d else ""


def _parse(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        d = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---------- настройки ----------


def _section() -> dict:
    sec = (eng.CONFIG or {}).get("backup")
    return sec if isinstance(sec, dict) else {}


def folder() -> str:
    """Папка назначения из clinic.json › backup.folder; пусто — не задана."""
    return str(_section().get("folder") or "").strip()


def enabled() -> bool:
    """Выключатель «Copie zilnică automată» (`clinic.json › backup.enabled`); ключа нет — включено."""
    v = _section().get("enabled")
    return True if v is None else bool(v)


def _env_file() -> pathlib.Path | None:
    p = os.environ.get("DENTART_ENV_FILE", "").strip()
    return pathlib.Path(p) if p else None


def password() -> str | None:
    """Пароль внешней копии: "" — не задан, None — есть, но не читается на
    этой машине (DPAPI другой учётки), иначе сам пароль."""
    raw = os.environ.get(PASS_KEY, "").strip()
    if not raw and (p := _env_file()) is not None and p.exists():
        try:
            raw = envfile.read_all(p).get(PASS_KEY, "").strip()
        except OSError:
            raw = ""
    if not raw:
        return ""
    return dpapi.unprotect(raw)


def set_password(pw: str) -> None:
    """В файл — шифротекст (dpapi), в окружение — открытый пароль: им дальше
    пользуется цикл. Без DPAPI (не Windows) — как есть, иначе у разработчика
    настройка не работала бы вовсе. OSError — файл не пишется или DPAPI отказал."""
    p = _env_file()
    if p is None:
        raise OSError("DENTART_ENV_FILE nu este setat")
    stored = dpapi.protect(pw) if pw and dpapi.available() else pw
    if stored is None:
        raise OSError("DPAPI nu a criptat parola copiei")
    envfile.set_value(p, PASS_KEY, stored)
    os.environ[PASS_KEY] = pw


def configured() -> bool:
    return bool(folder()) and bool(password())


# ---------- состояние ----------


async def startup() -> None:
    """До первого тика: что программа помнила, и отчёт лаунчера о
    восстановлении — в ленту."""
    _s["local_at"] = _parse(await db.get_meta(META_LOCAL))
    _s["local_err"] = (await db.get_meta(META_LOCAL_ERR)) or ""
    _s["ext_ok_at"] = _parse(await db.get_meta(META_EXT_OK))
    _s["ext_err"] = (await db.get_meta(META_EXT_ERR)) or ""
    last = (await db.get_meta(META_EXT_FILE)) or ""
    # прежние версии папку не помнили: считать её нынешней, пока `settle` не сверится с диском
    _s["ext_dir"], _s["ext_name"] = (str(pathlib.Path(last).parent), pathlib.Path(last).name) if last else (folder(), "")
    done = restore.take_done(_data_dir())
    if done is not None:
        await db.log_clinic_event(
            EVENT_RESTORE,
            f"Evidența a fost restaurată din copia {done.get('name') or '?'} "
            f"({done.get('patients', '?')} pacienți, {done.get('appointments', '?')} programări); "
            f"baza anterioară a rămas în folderul cu date: {done.get('aside') or '?'}")
        log.warning("restored from %s; previous db: %s", done.get("name"), done.get("aside"))


async def _remember(key: str, value: str) -> None:
    try:
        await db.set_meta(key, value)
    except Exception as e:                      # noqa: BLE001 — память не роняет цикл
        log.warning("backup: meta %s not saved: %r", key, e)


async def _fail(scope: str, text: str) -> None:
    """Отказ копии: лог, лента (одна строка на полосу одинаковых отказов),
    память — баннер живёт до первой удачи."""
    key = "local_err" if scope == "local" else "ext_err"
    log.warning("backup %s FAILED: %s", scope, text)
    if _s[key] != text:
        what = "Copia de rezervă zilnică" if scope == "local" else "Copia de rezervă externă"
        await db.log_clinic_event(EVENT_FAIL, f"{what} nu s-a făcut: {text}")
    # сперва в базу, потом в память: экран видит отказ, только когда его уже
    # помнит и перезапуск (см. run_external)
    await _remember(META_LOCAL_ERR if scope == "local" else META_EXT_ERR, text)
    _s[key] = text


def _local_last() -> datetime | None:
    """Когда была последняя локальная копия: память программы или новейший
    файл в `data\\backups` (копию при старте делает лаунчер, у него базы нет)."""
    best = _s["local_at"]
    d = _data_dir()
    if d is not None:
        for p in (d / "backups").glob(restore.LOCAL_GLOB) if (d / "backups").is_dir() else ():
            try:
                m = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
            except OSError:
                continue
            if best is None or m > best:
                best = m
    return best


def _due(last: datetime | None, every: timedelta, tried: datetime | None, now: datetime) -> bool:
    if tried is not None and now - tried < RETRY:
        return False
    return last is None or now - last >= every


async def run_local() -> str | None:
    """Локальная копия сейчас. Возвращает текст отказа или None."""
    d = _data_dir()
    if d is None:
        return None
    _s["local_try_at"] = _now()
    try:
        made = await asyncio.to_thread(autobackup.make_backup, d)
    except Exception as e:                      # noqa: BLE001 — любой драйвер, диск
        text = str(e) or repr(e)
        await _fail("local", text)
        return text
    at = _now()
    await _remember(META_LOCAL, _iso(at))     # сперва база, потом память: см. run_external
    await _remember(META_LOCAL_ERR, "")
    _s["local_at"] = at
    _s["local_err"] = ""
    if made is not None:
        log.warning("backup local: %s", made.name)
    return None


def tag() -> str:
    """Метка этого компьютера в имени архива: четыре знака от личности из лицензии."""
    if not _s["tag"]:
        # личность не завелась (папка не пишется) — имя компьютера: метка не меняется от копии к копии
        who = lic.device_id() or f"host:{platform.node()}"
        _s["tag"] = hashlib.sha256(who.encode()).hexdigest()[:4]
    return _s["tag"]


def _mine(m: re.Match | None) -> bool:
    """Наше имя: с меткой этого компьютера или без метки (прежние версии)."""
    return bool(m) and m["tag"] in (None, tag())


def _sweep(d: pathlib.Path | None, dest: str) -> None:
    """Убрать остатки копий, оборванных вместе с программой; звать только под `_ext_lock` — иначе снесёт идущую."""
    if d is not None:
        bkp.sweep(d)
    if not dest:
        return
    try:
        left = [p for p in pathlib.Path(dest).iterdir() if _mine(_LEFTOVER.fullmatch(p.name)) and p.is_file()]
    except OSError as e:
        log.warning("backup: sweep of %s: %r", dest, e)
        return
    for p in left:
        bkp.drop(p)


def _write_external(d: pathlib.Path, dest_dir: pathlib.Path, pw: str) -> pathlib.Path:
    """Архив в папку назначения: временное имя, замена по успеху, ротация
    своих. Любой сбой — исключением наверх."""
    if not dest_dir.is_dir():
        raise OSError(f"folderul nu există sau nu este accesibil: {dest_dir}")
    _sweep(d, str(dest_dir))
    stamp = datetime.now(eng.TZ).strftime("%Y%m%d_%H%M")
    final = dest_dir / f"{AUTO_PREFIX}{stamp}-{tag()}.zip"
    tmp = final.with_name(final.name + ".tmp")
    clinic = eng.config_path()
    try:
        bkp.write_encrypted(d, clinic if clinic.exists() else None, pw, tmp)
        os.replace(tmp, final)
    except BaseException:
        bkp.drop(tmp)
        raise
    # свои и без метки, старые по штампу; занятый (открыт, синхронизирует облако) —
    # не отказ этой копии: уйдёт в следующий раз
    mine = sorted(p.name for p in dest_dir.glob(f"{AUTO_PREFIX}*.zip") if _mine(_ARCHIVE.fullmatch(p.name)) and p.is_file())
    for name in mine[:-KEEP_EXT]:
        bkp.drop(dest_dir / name)
    return final


class ExtBusy(Exception):
    """Внешнюю копию уже делают, и за `EXT_WAIT` она не кончилась."""


async def run_external() -> str | None:
    """Внешняя копия сейчас: текст отказа или None; чужая не кончилась за `EXT_WAIT` — `ExtBusy`."""
    # идущую копию ждём и делаем свою: снимок той снят до просьбы, последних записей в нём может не быть
    try:
        async with asyncio.timeout(EXT_WAIT):
            await _ext_lock.acquire()
    except TimeoutError:
        raise ExtBusy from None
    try:
        return await _copy_external()
    finally:
        _ext_lock.release()


async def _copy_external() -> str | None:
    d = _data_dir()
    dest = folder()
    if d is None or not dest:
        return "folderul copiei nu este ales"
    pw = password()
    _s["ext_try_at"] = _now()
    if pw is None:
        text = "parola arhivei nu poate fi citită pe acest calculator — reintroduceți-o"
        await _fail("ext", text)
        return text
    if not pw:
        text = "parola arhivei nu este setată"
        await _fail("ext", text)
        return text
    try:
        made = await asyncio.to_thread(_write_external, d, pathlib.Path(dest), pw)
    except Exception as e:                      # noqa: BLE001 — диск, папка, драйвер
        text = str(e) or repr(e)
        await _fail("ext", text)
        return text
    # Сперва база, потом память. Наоборот экран уже говорил «отказ снят», а
    # программу, закрытую в этот миг, старт поднимал со старым отказом: следующий
    # такой же отказ считался той же полосой, и строки в ленте не было.
    await _keep_ok(_now(), str(made))
    await _remember(META_EXT_ERR, "")
    _s["ext_err"] = ""
    log.warning("backup external: %s", made)
    return None


async def _keep_ok(at: datetime | None, archive: str) -> None:
    """Запомнить последнюю удачную копию и где она лежит; путь — первым: новая дата при старом пути назвала бы чужую папку."""
    await _remember(META_EXT_FILE, archive)
    await _remember(META_EXT_OK, _iso(at))
    _s["ext_dir"], _s["ext_name"] = (str(pathlib.Path(archive).parent), pathlib.Path(archive).name) if archive else ("", "")
    _s["ext_ok_at"] = at


def _same(a: str, b: str) -> bool:
    """Одна ли папка по записи: регистр, косые черты и разделитель в конце не в счёт."""
    return bool(a and b) and os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _here() -> bool:
    """Последняя удачная внешняя копия лежит в папке, выбранной сейчас."""
    return _s["ext_ok_at"] is not None and _same(_s["ext_dir"], folder())


def _where() -> str:
    return folder() if _here() else _s["ext_dir"]


def _find(dest: str, name: str) -> str | None:
    """Наш архив в папке: названный или, без имени, новейший; "" — такого нет, None — папка недоступна."""
    try:
        names = {p.name for p in pathlib.Path(dest).iterdir() if _mine(_ARCHIVE.fullmatch(p.name)) and p.is_file()}
    except OSError:
        return None
    return (name if name in names else "") if name else max(names, default="")


def _made(name: str, ok: datetime) -> datetime:
    """Дата копии по имени архива, но не позже записанной."""
    try:
        return min(ok, datetime.strptime(_ARCHIVE.fullmatch(name)[1], "%Y%m%d_%H%M").replace(tzinfo=eng.TZ))
    except ValueError:
        return ok


async def settle() -> None:
    """Сверить с диском, в выбранной ли папке последняя копия: прежние версии папку не помнили, а одну папку пишут по-разному."""
    ok, dest, name = _s["ext_ok_at"], folder(), _s["ext_name"]
    if ok is None or not dest or (name and _here()):
        return
    found = await asyncio.to_thread(_find, dest, name)
    # недоступна (флешку вынули) — как раньше: запись остаётся, копия откажет своими словами
    if found is None or dest != folder() or ok != _s["ext_ok_at"] or _ext_lock.locked():
        return
    async with _ext_lock:
        if found:
            # у записи прежней версии дата — не позже архива, который правда лежит в папке
            await _keep_ok(ok if name else _made(found, ok), str(pathlib.Path(dest) / found))
        elif not name:
            await _keep_ok(None, "")


async def saved(was: str) -> bool:
    """Настройки копии сохранены: сверить папку и делать копию, не дожидаясь ни `RETRY`, ни минуты; лежит ли последняя в выбранной."""
    _s["ext_try_at"] = None
    if _s["ext_err"] and not _same(was, folder()):
        await _remember(META_EXT_ERR, "")       # отказ был о прежней папке
        _s["ext_err"] = ""
    await settle()
    wake()
    return _here()


async def tick() -> None:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    async with _lock:
        if not enabled():
            return
        now = _now()
        if _due(_local_last(), LOCAL_EVERY, _s["local_try_at"], now):
            await run_local()
        await settle()
        # идёт копия по кнопке — не ждать её: ожидание под `_lock` задержало бы местную
        if folder() and not _ext_lock.locked() and _due(_s["ext_ok_at"] if _here() else None,
                                                        EXT_EVERY, _s["ext_try_at"], now):
            await run_external()


def _tick_seconds() -> float:
    try:
        return max(0.05, float(os.environ.get(TICK_ENV, "") or TICK))
    except ValueError:
        return TICK


async def _loop() -> None:
    global _wake
    _wake = asyncio.Event()
    try:
        async with _ext_lock:
            await asyncio.to_thread(_sweep, _data_dir(), folder())
    except Exception as e:                      # noqa: BLE001 — уборка не роняет цикл
        log.warning("backup: sweep failed: %r", e)
    while True:
        _wake.clear()                           # до прохода: сохранённые посреди него настройки не ждут минуту
        try:
            await tick()
        except Exception as e:                  # noqa: BLE001 — фон не имеет права умереть
            log.warning("backup: tick failed: %r", e)
        try:
            await asyncio.wait_for(_wake.wait(), timeout=_tick_seconds())
        except asyncio.TimeoutError:
            pass


def start_async() -> None:
    """Из хука старта main.py, после `startup()`: цикл в фоне, как `sms_loop`."""
    global _task
    if _task is not None:
        return
    _task = asyncio.get_running_loop().create_task(_loop())


def wake() -> None:
    """Разбудить цикл: настройки сохранены — не ждать минуту."""
    if _wake is not None:
        _wake.set()


# ---------- экрану и баннеру ----------


def _fmt(d: datetime | None) -> str:
    return d.astimezone(eng.TZ).strftime("%d.%m.%Y %H:%M") if d else ""


def ext_stale(now: datetime | None = None) -> bool:
    """Внешняя копия настроена, но её нет или она старше STALE_DAYS."""
    if not folder():
        return False
    ok = _s["ext_ok_at"]
    return ok is None or ((now or _now()) - ok) >= timedelta(days=STALE_DAYS)


def alert() -> str:
    """Текст янтарного БАННЕРА директору — авария копии; пусто — всё в
    порядке. Выключенная суточная копия молчит: директор выключил её сам
    (`enabled`). Папка вне компьютера не выбрана — не авария, а настройка:
    её называет `line()` на экранах копий, не баннер."""
    if not enabled():
        return ""
    if _s["local_err"]:
        return f"Copia de rezervă zilnică nu s-a făcut: {_s['local_err']}"
    if not folder():
        return ""
    if _s["ext_err"]:
        return f"Copia de rezervă externă nu s-a făcut: {_s['ext_err']}"
    if ext_stale():
        ok = _s["ext_ok_at"]
        if ok is None:
            return "Copia de rezervă externă încă nu s-a făcut"
        days = (_now() - ok).days
        return f"Ultima copie de rezervă externă are {days} zile ({_fmt(ok)})"
    return ""


def line() -> str:
    """Строка экранов копий, не баннер: авария, нет папки вне компьютера или копии в ней; `layout` импортирует нас — импорт внутри."""
    txt = alert()
    if txt or not enabled():
        return txt
    from . import layout
    if not folder():
        return layout.msg_text("bkp_no_offsite")
    return "" if _here() else layout.msg_text("bkp_moved")


def state() -> dict:
    """Что показать: папка, пароль, даты, отказы — ФАКТЫ, не описание."""
    pw = password()
    local_last = _local_last()
    # «Ultima copie: <дата>, în <куда>» — одна строка-факт для регистратуры:
    # новейшая из двух; `where` пусто = на этом компьютере
    last_at, where = local_last, ""
    if _s["ext_ok_at"] and (last_at is None or _s["ext_ok_at"] > last_at):
        last_at, where = _s["ext_ok_at"], _where()
    return {
        "enabled": enabled(),
        "folder": folder(),
        "last": {"at": _fmt(last_at), "where": where},
        "has_pass": bool(pw),
        "pass_unreadable": pw is None,
        "local_at": _fmt(local_last),
        "local_error": _s["local_err"],
        "ext_at": _fmt(_s["ext_ok_at"]),
        "ext_where": _where(),
        "ext_error": _s["ext_err"],
        "ext_stale": ext_stale(),
        "stale_days": STALE_DAYS,
        "keep": KEEP_EXT,
        "alert": line(),
    }
