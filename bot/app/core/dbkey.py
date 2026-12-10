"""Ключ картотеки: случайный, под DPAPI рядом с базой, плюс лист восстановления (почему — data-layer-copies.md)."""
from __future__ import annotations

import base64
import binascii
import os
import pathlib
import secrets

from .. import dpapi
from . import orders

# storage — только внутри функций: модуль зовёт лаунчер до сборки приложения, а storage тянет db;
# отсюда и необязательная папка данных у каждой функции — лаунчер знает её сам

KEY_FILE = "db.key"
KEY_BYTES = 32                      # 256 бит — размер ключа SQLCipher

# Состояния, которые обязан различать интерфейс. «Нет» и «не читается» — разные
# беды: первое значит «шифрование выключено», второе — «база есть, ключ от неё
# остался на прошлой машине», и подсказки у них противоположные.
OFF, OK, UNREADABLE = "off", "ok", "unreadable"


def key_path(data_dir: pathlib.Path | None = None) -> pathlib.Path | None:
    """Рядом с самой базой. Без папки данных — None, и весь модуль
    превращается в «шифрование недоступно»."""
    if data_dir is None:
        from .storage import _data_dir
        data_dir = _data_dir()
    return (data_dir / KEY_FILE) if data_dir else None


def enabled(data_dir: pathlib.Path | None = None) -> bool:
    """Шифрование включено, если ключ лежит на месте. Отдельного флага в
    настройках НЕТ намеренно: флаг и файл разошлись бы, и программа полезла бы
    открывать зашифрованную базу как обычную (или наоборот)."""
    p = key_path(data_dir)
    return bool(p and p.exists())


def state(data_dir: pathlib.Path | None = None) -> str:
    if not enabled(data_dir):
        return OFF
    return OK if load(data_dir) is not None else UNREADABLE


def load(data_dir: pathlib.Path | None = None) -> bytes | None:
    """Ключ в открытом виде или None; «нет файла» от «не читается» отличает вызывающий (`state`)."""
    p = key_path(data_dir)
    if not p or not p.exists():
        return None
    try:
        stored = p.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    raw = dpapi.unprotect(stored)
    if not raw:                     # None (чужая учётка) либо "" (пустой файл)
        return None
    try:
        key = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        return None
    return key if len(key) == KEY_BYTES else None


def store(key: bytes, data_dir: pathlib.Path | None = None) -> bool:
    """Записать ключ под DPAPI. Запись атомарная — оборванная на середине
    оставила бы огрызок, а это неотличимо от «ключ не читается»."""
    p = key_path(data_dir)
    if not p or len(key) != KEY_BYTES:
        return False
    blob = dpapi.protect(base64.b64encode(key).decode())
    if not blob:
        return False               # не Windows или DPAPI отказал
    tmp = p.with_name(p.name + ".tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except OSError:
        pathlib.Path(tmp).unlink(missing_ok=True)
        return False
    return True


def generate() -> bytes:
    return secrets.token_bytes(KEY_BYTES)


# ---------- лист восстановления ----------

# Base32 без набивки. Ценно тут не отсутствие букв O и I — они как раз есть, —
# а отсутствие ЦИФР 0, 1, 8 и 9: именно поэтому «O» в коде можно прочитать
# только как букву, а «1» не с чем спутать, потому что единицы там не бывает.
# 32 байта дают 52 знака; режем по 6, как в листе BitLocker: этот вид клиника
# уже видела и знает, что его надо убрать в папку, а не в ящик стола.
_GROUP = 6


def format_recovery(key: bytes) -> str:
    s = base64.b32encode(key).decode().rstrip("=")
    return "-".join(s[i:i + _GROUP] for i in range(0, len(s), _GROUP))


def parse_recovery(text: str) -> bytes | None:
    """Код с бумаги -> ключ. None, если это вообще не код.

    Пробелы, переносы, дефисы и регистр прощаются: человек переписывает вручную
    и почти наверняка введёт иначе, чем напечатано. А вот подставлять похожие
    буквы (0→O) НЕ надо: в алфавите base32 их нет, и «исправление» превратило
    бы опечатку в другой валидный ключ, который откроет базу пустой ошибкой
    вместо честного «код неверный»."""
    cleaned = "".join(ch for ch in (text or "").upper()
                      if ch.isalnum())
    if not cleaned:
        return None
    pad = "=" * (-len(cleaned) % 8)
    try:
        key = base64.b32decode(cleaned + pad, casefold=False)
    except (ValueError, binascii.Error):
        return None
    return key if len(key) == KEY_BYTES else None


# ---------- как ключ попадает в SQLCipher ----------

def _tables(con) -> list[str]:
    return [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]


def _counts(con) -> dict[str, int]:
    return {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            for t in _tables(con)}


def convert(src: pathlib.Path, key: bytes | None,
            was: bytes | None = None) -> dict[str, int]:
    """Перевести закрытую базу на месте под ключ или обратно (None); число строк по таблицам — проверить."""
    import sqlcipher3.dbapi2 as sqlcipher

    # отдельный файл, пересчёт строк в нём, потом атомарная замена: «экспорт не упал» — ещё не «данные на месте»
    tmp = src.with_name(src.name + ".convert.tmp")
    tmp.unlink(missing_ok=True)
    con = sqlcipher.connect(str(src))
    try:
        if was is not None:
            con.execute(f"PRAGMA key = {pragma_value(was)}")
        before = _counts(con)
        target = pragma_value(key) if key is not None else "''"
        con.execute(f"ATTACH DATABASE ? AS conv KEY {target}", (str(tmp),))
        con.execute("SELECT sqlcipher_export('conv')")
        con.execute("DETACH DATABASE conv")
    finally:
        con.close()

    check = sqlcipher.connect(str(tmp))
    try:
        if key is not None:
            check.execute(f"PRAGMA key = {pragma_value(key)}")
        after = _counts(check)
    finally:
        check.close()
    if after != before:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"conversia bazei nu se confirmă: {before} -> {after}")

    # WAL прежнего файла к новому отношения не имеет: он описывает страницы,
    # которых там больше нет. Оставленный рядом, он при первом же открытии
    # «докатится» поверх и испортит базу.
    for suffix in ("-wal", "-shm"):
        src.with_name(src.name + suffix).unlink(missing_ok=True)
    os.replace(tmp, src)
    return after


PENDING_FILE = "db-key.pending"      # новый ключ ждёт применения = «включить»
DECRYPT_FILE = "db-decrypt.request"  # заказ = «выключить»
# оба заказа подписаны: папку данных пишет любая учётка Windows этого ПК (data-layer-copies.md)


def opens_with(src: pathlib.Path, key: bytes | None) -> bool:
    """Открывается ли база этим ключом (None — как обычная, без шифрования).

    Нужна не для красоты: по ней `apply_pending` понимает, ЧТО уже сделано, и
    переживает обрыв питания на любом шаге."""
    import sqlcipher3.dbapi2 as sqlcipher
    if not src.exists():
        return False
    con = sqlcipher.connect(str(src))
    try:
        if key is not None:
            con.execute(f"PRAGMA key = {pragma_value(key)}")
        con.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return True
    except Exception:                                    # noqa: BLE001
        return False
    finally:
        con.close()


def apply_pending(data_dir: pathlib.Path, db_name: str = "dental.db") -> str | None:
    """Выполнить заказанный переезд, доделывая только недостающий шаг по состоянию файла; что сделано или None."""
    src = data_dir / db_name
    pending, decrypt = data_dir / PENDING_FILE, data_dir / DECRYPT_FILE

    if pending.exists():
        order = orders.read(pending)
        if (why := orders.check(order, orders.ENCRYPT)) is not None:
            return orders.reject(data_dir, pending, orders.ENCRYPT, why)
        raw = dpapi.unprotect(str(order.get("blob") or ""))
        key = None
        if raw:
            try:
                cand = base64.b64decode(raw, validate=True)
                key = cand if len(cand) == KEY_BYTES else None
            except (ValueError, binascii.Error):
                key = None
        if key is None:
            orders.spend(order)
            pending.unlink(missing_ok=True)
            return "pending-unreadable"
        if not opens_with(src, key):          # ещё не переезжали
            convert(src, key)
        # прежние копии — картотека открытым текстом рядом с шифром: под тот же ключ, а не в корзину —
        # это откат клиники на вчера; не переехавшую оставляем и называем
        stale = []
        for old in sorted((data_dir / "backups").glob("dental_*.db")):
            if opens_with(old, key):
                continue
            try:
                convert(old, key)
            except Exception:                            # noqa: BLE001
                stale.append(old.name)
        tmp = data_dir / (KEY_FILE + ".tmp")
        tmp.write_text(str(order["blob"]), encoding="utf-8")
        os.replace(tmp, data_dir / KEY_FILE)
        pending.unlink(missing_ok=True)
        # номер расходуется ПОСЛЕ ключа на месте: обрыв раньше — следующий
        # запуск доделает тот же заказ, а не отвергнет его при шифрованной базе
        orders.spend(order)
        decrypt.unlink(missing_ok=True)
        return "encrypted" + (f" (копии не переехали: {', '.join(stale)})"
                              if stale else "")

    if decrypt.exists():
        keyfile = data_dir / KEY_FILE
        if not keyfile.exists() and opens_with(src, None):
            # уже исполнен: обрыв между снятием ключа и снятием заказа (или
            # заказ на открытой базе — расшифровывать нечего)
            decrypt.unlink(missing_ok=True)
            return None
        order = orders.read(decrypt)
        # Привязка к отпечатку db.key: новое шифрование — новый ключ, и
        # сохранённая когда-то копия заказа к нему не подходит.
        if (why := orders.check(order, orders.DECRYPT,
                                key_fp=orders.file_fp(keyfile))) is not None:
            return orders.reject(data_dir, decrypt, orders.DECRYPT, why)
        key = load(data_dir)
        if key is not None:
            # копии — первыми: ключ ниже удаляется, и откат на вчера под ним не открылся бы уже ничем;
            # копия, что не открывается ни ключом, ни открытой, — чужая, её не трогаем
            stale = []
            for old in sorted((data_dir / "backups").glob("dental_*.db")):
                if not opens_with(old, key):
                    continue
                try:
                    convert(old, None, was=key)
                except Exception:                        # noqa: BLE001
                    stale.append(old.name)
            if stale:
                # ключ обязан пережить сбой: пока хоть одна копия под ним,
                # удалить его значит потерять её. База остаётся зашифрованной,
                # состояние цельное; след уходит в лог лаунчера этой строкой.
                orders.spend(order)
                decrypt.unlink(missing_ok=True)
                return ("decrypt-failed (копии не расшифровались: "
                        + ", ".join(stale) + ")")
            if not opens_with(src, None):
                convert(src, None, was=key)
        # ключ снимать только при открытой базе: если DPAPI его не отдал, без файла ключа программа полезет
        # в шифр штатным sqlite3, а экран восстановления (его включает файл ключа) станет недостижим
        if opens_with(src, None):
            # событие — ДО снятия ключа: после него заказ уже не проверить
            orders.note(data_dir, orders.DECRYPT, "done", nonce=str(order["nonce"]))
            keyfile.unlink(missing_ok=True)
            orders.spend(order)
            decrypt.unlink(missing_ok=True)
            return "decrypted"
        orders.spend(order)
        decrypt.unlink(missing_ok=True)
        return "decrypt-failed"
    return None


def load_pending(data_dir: pathlib.Path) -> bytes | None:
    """Ключ, ждущий применения, — чтобы напечатать лист ДО переезда."""
    p = data_dir / PENDING_FILE
    if not p.exists():
        return None
    # подпись не проверяется: ключ здесь только показывается для листа, исполняет и проверяет лаунчер
    order = orders.read(p)
    raw = dpapi.unprotect(str((order or {}).get("blob") or ""))
    if not raw:
        return None
    try:
        key = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error):
        return None
    return key if len(key) == KEY_BYTES else None


def request_encrypt(data_dir: pathlib.Path, key: bytes) -> bool:
    """Положить новый ключ в ожидание. Отдельный файл, а не сразу `db.key`:
    пока база ещё открытая, живой `db.key` заставил бы программу при следующем
    старте читать её как зашифрованную — и она не открылась бы вовсе."""
    p = data_dir / PENDING_FILE
    blob = dpapi.protect(base64.b64encode(key).decode())
    if not blob:
        return False
    order = orders.sign(orders.ENCRYPT, blob=blob)
    if order is None:
        return False
    try:
        orders.write(p, order)
    except OSError:
        return False
    return True


def request_decrypt(data_dir: pathlib.Path) -> bool:
    """Заказать расшифровку подписанным файлом, привязанным к нынешнему
    `db.key`. False — подписать нечем или не записалось: заказа нет."""
    order = orders.sign(orders.DECRYPT, key_fp=orders.file_fp(data_dir / KEY_FILE))
    if order is None:
        return False
    try:
        orders.write(data_dir / DECRYPT_FILE, order)
    except OSError:
        return False
    return True


def pragma_value(key: bytes) -> str:
    """Сырой ключ для PRAGMA key и ATTACH … KEY: без PBKDF2 — он и так случаен на все 256 бит."""
    # двойные кавычки обязательны: голое x'…' — блоб-литерал SQL, и ATTACH … KEY ответит syntax error
    return '"x\'' + key.hex() + '\'"'
