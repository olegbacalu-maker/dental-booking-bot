"""Шифрование картотеки: код восстановления, переезд базы (ошибка тихо теряет картотеку), работа на шифре."""
# «в файле нет открытого имени» — по сырым байтам: без `PRAGMA key` первой операцией библиотека
# молча пишет обычный SQLite, и набор зеленел бы при выключенном шифровании
import json
import os
import pathlib
import re
import shutil
import stat
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bot"))

from app.core import dbkey, orders  # noqa: E402

from harness import FIXTURES, Client, Result, Server, _rmtree_settled, new_patient  # noqa: E402

MARK = "Ionescu-Test-Criptare"


def _plain_db(path: pathlib.Path, rows: int = 3) -> None:
    import sqlite3
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE patients(id INTEGER PRIMARY KEY, name TEXT)")
    con.execute("CREATE TABLE appointments(id INTEGER PRIMARY KEY, note TEXT)")
    for i in range(rows):
        con.execute("INSERT INTO patients(name) VALUES (?)", (f"{MARK}-{i}",))
    con.commit()
    con.close()


# ---------- 1. код восстановления ----------

def _unspend(order_text: str) -> None:
    """Обрыв питания ДО расхода номера: убрать номер заказа из израсходованных."""
    nonce = json.loads(order_text)["nonce"]
    p = orders._used_path()
    used = [n for n in orders._used() if n != nonce]
    p.write_text(json.dumps(used), encoding="utf-8")


def suite_key(res: Result) -> None:
    key = dbkey.generate()
    res.check("ключ ровно 256 бит", len(key), 32)

    code = dbkey.format_recovery(key)
    res.ok("код разбит на группы по 6", all(len(g) == 6 for g in code.split("-")[:-1]),
           f"код: {code}")
    # ценно не отсутствие букв O и I (они есть), а отсутствие ЦИФР 0/1/8/9:
    # тогда «O» читается только как буква, а единицу не с чем спутать
    res.ok("в коде нет цифр, которые путают с буквами",
           not (set("0189") & set(code.replace("-", ""))),
           f"в коде встретились 0/1/8/9: {code}")
    res.check("код возвращает тот же ключ", dbkey.parse_recovery(code), key)

    # человек перепишет иначе, чем напечатано, — это норма, а не ошибка
    for label, text in (("нижним регистром", code.lower()),
                        ("без дефисов", code.replace("-", "")),
                        ("с пробелами", code.replace("-", " ")),
                        ("с переносом строки", code.replace("-", "\n", 1))):
        res.check(f"код читается {label}", dbkey.parse_recovery(text), key)

    for label, bad in (("пустой", ""), ("мусор", "не-код-вовсе"),
                       ("обрезанный", code[:12]), ("None", None)):
        res.ok(f"{label} код отвергнут", dbkey.parse_recovery(bad) is None,
               "принят как ключ")

    # «исправлять» знак вне base32 нельзя: опечатка стала бы ДРУГИМ ключом; подменяем ПЕРВЫЙ знак —
    # цифры 0 в алфавите нет, и проверка одна при любом случайном коде (счёт прогона не гуляет)
    res.ok("знак вне алфавита не подменяется молча",
           dbkey.parse_recovery("0" + code[1:]) != key,
           "принял чужой код как верный — опечатка стала бы другим ключом")

    # SQLCipher импортируется ВНУТРИ функции, PyInstaller такое замечает не всегда: без --hidden-import
    # exe соберётся и пройдёт дымовой тест, а шифрование откажет у клиники, которая его включит
    build = (pathlib.Path(__file__).resolve().parents[1] / "Build-Engine.ps1"
             ).read_text(encoding="utf-8", errors="replace")
    res.ok("sqlcipher3 явно назван сборке hidden-import'ом",
           "--hidden-import sqlcipher3" in build,
           "PyInstaller может не положить модуль в движок")
    # и его обязан СТАВИТЬ файл зависимостей: `--hidden-import` отсутствующего модуля PyInstaller
    # ошибкой не считает, и чистая машина собрала бы программу без шифрования
    reqs = (pathlib.Path(__file__).resolve().parents[1] / "bot"
            / "requirements-desktop.txt").read_text(encoding="utf-8")
    res.ok("sqlcipher3 стоит в requirements-desktop.txt", "sqlcipher3" in reqs,
           "чистое окружение сборки соберёт exe БЕЗ шифрования")

    val = dbkey.pragma_value(key)
    # двойные кавычки снаружи — не украшение: без них ATTACH … KEY падает с
    # syntax error, и переезд базы обрывается на середине
    res.ok("ключ уходит в SQL строкой с сырым ключом внутри",
           val.startswith('"x\'') and val.endswith('\'"')
           and all(c in "0123456789abcdef" for c in val[3:-2]),
           f"в запрос попало: {val!r}")


# ---------- 2. переезд базы ----------

def suite_convert(res: Result) -> None:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_"))
    try:
        db = tmp / "dental.db"
        _plain_db(db, rows=5)
        raw = db.read_bytes()
        res.ok("до переезда имя пациента лежит в файле открыто",
               MARK.encode() in raw, "проверка бессмысленна: имени нет и так")

        key = dbkey.generate()
        counts = dbkey.convert(db, key)
        res.check("переезд сохранил все строки", counts.get("patients"), 5)
        res.ok("после переезда имени в файле нет",
               MARK.encode() not in db.read_bytes(), "данные остались открытыми")

        # соединение закрываем ЯВНО, даже когда запрос упал: на Windows оно доживает в traceback
        # и держит файл — следующий шаг получил бы «Отказано в доступе»
        import sqlite3
        con = sqlite3.connect(str(db))
        try:
            con.execute("SELECT 1 FROM patients").fetchone()
            opened = True
        except sqlite3.DatabaseError:
            opened = False
        finally:
            con.close()
        res.ok("штатный sqlite3 зашифрованную базу не открывает", not opened,
               "открыл — значит шифрования нет")

        import sqlcipher3.dbapi2 as sq
        con = sq.connect(str(db))
        con.execute(f"PRAGMA key = {dbkey.pragma_value(dbkey.generate())}")
        try:
            con.execute("SELECT 1 FROM patients").fetchone()
            wrong_ok = True
        except sq.DatabaseError:
            wrong_ok = False
        con.close()
        res.ok("чужой ключ не открывает", not wrong_ok, "открылось чужим ключом")

        con = sq.connect(str(db))
        con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
        got = con.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
        con.close()
        res.check("верный ключ отдаёт все записи", got, 5)

        # обратный ход обязан существовать: клиника вправе передумать, и это же
        # аварийный выход, если ключ решат вынести на другой носитель
        back = dbkey.convert(db, None, was=key)
        res.check("обратный переезд сохранил строки", back.get("patients"), 5)
        res.ok("после расшифровки файл снова читается штатным sqlite3",
               MARK.encode() in db.read_bytes(), "данные не вернулись")

        # WAL прежнего файла рядом с новым — порча при первом открытии
        db.with_name(db.name + "-wal").write_bytes(b"gunoi")
        dbkey.convert(db, dbkey.generate())
        res.ok("хвост -wal от прежнего файла удалён",
               not db.with_name(db.name + "-wal").exists(),
               "старый WAL остался и докатится поверх новой базы")
    finally:
        _rmtree_settled(tmp)


# ---------- 3. программа на зашифрованной базе ----------

def suite_live(res: Result) -> None:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_live_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", tmp / "clinic.json")
        key = dbkey.generate()
        if not dbkey.store(key, tmp):
            res.failed.append(("ключ не сохранился под DPAPI",
                               "не Windows или DPAPI отказал"))
            return
        res.check("состояние ключа читается", dbkey.state(tmp), dbkey.OK)

        with Server(dir_=tmp) as s:
            c = Client(s.url).login()
            r = c.post_json("/api/patients", {"name": MARK, "phone": "069555444"})
            res.ok("пациент заводится на зашифрованной базе",
                   r.status in (200, 303), f"код {r.status}")
            found = json.loads(c.get(f"/api/patients?q={MARK}").body)["data"]["rows"]
            res.ok("и находится поиском", [x["name"] for x in found] == [MARK],
                   "поиск не нашёл только что созданного пациента")

            # «Pregătește criptarea» из забытой вкладки при живом шифровании не заводит ВТОРОЙ ключ: переезд
            # под него невозможен, экран застрял бы на «подготовлено», а лист — с ключом, что не открывает ничего
            again = c.post_json("/api/settings/crypt/prepare", {})
            res.check("повторная подготовка при живом шифровании отклонена",
                      again.msg, "crypt_on")
            res.ok("второй ключ не заведён",
                   not (tmp / dbkey.PENDING_FILE).exists(),
                   "ожидающий ключ создан поверх рабочего — лист станет ложным")
            res.check("рабочий ключ не тронут", dbkey.state(tmp), dbkey.OK)

            # FAQ версионируется вместе с поведением: ответ про переезд на другой ПК без слова о листе —
            # и директор увёз бы папку без него, ценой картотеки
            items = json.loads(c.get("/api/settings/faq").body)["data"]["items"]
            move = next((it["answer"] for it in items
                         if "Mutăm programul" in it["question"]), "")
            res.ok("FAQ про переезд называет лист восстановления",
                   "foaia de recuperare" in move,
                   "ответ про новый ПК молчит про лист — папку увезут без него")

        raw = (tmp / "dental.db").read_bytes()
        res.ok("имя пациента в файле базы не лежит открытым",
               MARK.encode() not in raw,
               "программа записала данные мимо шифрования")
        res.ok("файл начинается не как обычный SQLite",
               not raw.startswith(b"SQLite format 3"),
               f"заголовок: {raw[:16]!r}")

        # ключ унесли — база обязана честно не открыться, а не притвориться битой
        (tmp / dbkey.KEY_FILE).write_text("dpapi:мусор", encoding="utf-8")
        res.check("испорченный ключ виден как «не читается»",
                  dbkey.state(tmp), dbkey.UNREADABLE)
    finally:
        _rmtree_settled(tmp)


# ---------- 4. отложенный переезд (его делает лаунчер) ----------

def suite_pending(res: Result) -> None:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_pend_"))
    try:
        db = tmp / "dental.db"
        _plain_db(db, rows=4)
        key = dbkey.generate()
        res.ok("заказ на шифрование принят", dbkey.request_encrypt(tmp, key),
               "ключ не удалось положить в ожидание")
        res.ok("до перезапуска шифрование ещё выключено", not dbkey.enabled(tmp),
               "ключ встал на место рано — программа не откроет открытую базу")
        res.check("лист печатается из ожидающего ключа",
                  dbkey.load_pending(tmp), key)

        # прежние ежедневные копии — полная картотека открытым текстом рядом с зашифрованной базой:
        # шифрование свелось бы к нулю, а экран настроек соврал бы, что копии зашифрованы
        (tmp / "backups").mkdir()
        old_copy = tmp / "backups" / "dental_20260101_1.db"
        _plain_db(old_copy, rows=2)
        res.ok("до переезда старая копия лежит открытой",
               MARK.encode() in old_copy.read_bytes(), "копия и так не читается")

        saved = (tmp / dbkey.PENDING_FILE).read_text(encoding="utf-8")
        res.ok("лаунчер выполнил переезд",
               (dbkey.apply_pending(tmp) or "").startswith("encrypted"),
               "переезд не выполнен")
        res.ok("прежние ежедневные копии переехали под ключ",
               MARK.encode() not in old_copy.read_bytes(),
               "полная картотека осталась открытой рядом с зашифрованной базой")
        res.check("ключ встал на место", dbkey.state(tmp), dbkey.OK)
        res.ok("данных в открытом виде нет", MARK.encode() not in db.read_bytes(),
               "база осталась открытой")
        res.ok("повторный проход ничего не делает", dbkey.apply_pending(tmp) is None,
               "лаунчер пытается переехать второй раз")

        # обрыв питания МЕЖДУ переездом и укладкой ключа (заказ и номер те же): второй проход «в лоб»
        # зашифровал бы шифр — поэтому apply_pending смотрит на состояние файла
        (tmp / dbkey.PENDING_FILE).write_text(saved, encoding="utf-8")
        (tmp / dbkey.KEY_FILE).unlink()
        _unspend(saved)
        res.check("недоделанный переезд доводится до конца",
                  dbkey.apply_pending(tmp), "encrypted")
        res.check("после доводки ключ читается", dbkey.state(tmp), dbkey.OK)
        import sqlcipher3.dbapi2 as sq
        con = sq.connect(str(db))
        con.execute(f"PRAGMA key = {dbkey.pragma_value(dbkey.load(tmp))}")
        got = con.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
        con.close()
        res.check("картотека цела после доводки", got, 4)

        # выключение при нечитаемом ключе (сброс пароля Windows, другой ПК): стёртый db.key при зашифрованной
        # базе закрыл бы экран восстановления; ключ исчезает, только когда база открылась без него
        good = (tmp / dbkey.KEY_FILE).read_text(encoding="utf-8")
        (tmp / dbkey.KEY_FILE).write_text("dpapi:AAAA", encoding="utf-8")
        dbkey.request_decrypt(tmp)
        res.check("нечитаемый ключ не даёт соврать про расшифровку",
                  dbkey.apply_pending(tmp), "decrypt-failed")
        res.ok("файл ключа на месте — путь в восстановление сохранён",
               (tmp / dbkey.KEY_FILE).exists(),
               "ключ стёрт: база зашифрована, а войти нечем")
        res.check("состояние честное", dbkey.state(tmp), dbkey.UNREADABLE)
        (tmp / dbkey.KEY_FILE).write_text(good, encoding="utf-8")

        dbkey.request_decrypt(tmp)
        res.check("обратный заказ выполнен", dbkey.apply_pending(tmp), "decrypted")
        res.check("после расшифровки шифрование выключено", dbkey.state(tmp), dbkey.OFF)
        res.ok("данные вернулись в открытый вид", MARK.encode() in db.read_bytes(),
               "база не расшифровалась")
    finally:
        _rmtree_settled(tmp)


# ---------- 5. режим восстановления ----------

def suite_recover(res: Result) -> None:
    """Ключ не читается (новый ПК). Программа обязана подняться и дать экран."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_rec_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", tmp / "clinic.json")
        key = dbkey.generate()
        dbkey.store(key, tmp)
        with Server(dir_=tmp) as s:          # обычный старт: база создаётся
            Client(s.url).login().get("/admin")

        # ключ «остался на прошлой машине»
        (tmp / dbkey.KEY_FILE).write_text("dpapi:AAAA", encoding="utf-8")
        with Server(dir_=tmp) as s:
            c = Client(s.url)
            r = c.get("/admin")
            res.ok("журнал уводит на экран восстановления",
                   r.status == 303 and "/admin/recover" in r.location,
                   f"код {r.status}, location {r.location!r}")
            page = c.get("/admin/recover")
            res.ok("экран восстановления открывается",
                   page.status == 200 and "recuperare" in page.body.lower(),
                   f"код {page.status}")
            bad = c.post("/admin/recover", code="XXXXXX-YYYYYY")
            res.ok("неверный код отвергнут",
                   bad.status == 303 and "err=1" in bad.location,
                   f"ответ {bad!r}")
            res.check("после отказа ключ всё ещё не читается",
                      dbkey.state(tmp), dbkey.UNREADABLE)
            ok = c.post("/admin/recover", code=dbkey.format_recovery(key))
            res.ok("верный код принят", ok.status == 200 and "restabil" in ok.body,
                   f"ответ {ok!r}")
            res.check("ключ снова читается на этой машине",
                      dbkey.state(tmp), dbkey.OK)

        with Server(dir_=tmp) as s:          # после перезапуска — обычная работа
            res.check("после перезапуска журнал открывается",
                      Client(s.url).login().get("/admin").status, 200)
    finally:
        _rmtree_settled(tmp)


# ---------- 6. выключение шифрования и ежедневные копии ----------

def suite_off_backups(res: Result) -> None:
    """Выключение зеркалит включение: копии `data/backups` возвращаются в открытый вид ДО того, как исчезнет db.key."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_off_"))
    try:
        db = tmp / "dental.db"
        _plain_db(db, rows=3)
        (tmp / "backups").mkdir()
        c1 = tmp / "backups" / "dental_20260101_1.db"
        c2 = tmp / "backups" / "dental_20260102_1.db"
        _plain_db(c1, rows=2)
        _plain_db(c2, rows=1)

        key = dbkey.generate()
        dbkey.request_encrypt(tmp, key)
        res.ok("включение переехало вместе с копиями",
               (dbkey.apply_pending(tmp) or "").startswith("encrypted")
               and MARK.encode() not in c1.read_bytes(),
               "включение не прошло — проверять выключение не на чем")

        dbkey.request_decrypt(tmp)
        res.check("выключение выполнено", dbkey.apply_pending(tmp), "decrypted")
        res.ok("основная база открыта", MARK.encode() in db.read_bytes(),
               "dental.db не расшифровалась")
        for copy in (c1, c2):
            res.ok(f"копия {copy.name} расшифрована",
                   MARK.encode() in copy.read_bytes(),
                   "копия осталась под SQLCipher, а единственный ключ удалён — "
                   "откат на вчера станет «file is not a database»")
        res.ok("ключ удалён после расшифровки всего", not dbkey.enabled(tmp),
               "db.key остался при открытой базе")

        # -- копия, которую расшифровать не вышло: ключ обязан уцелеть --
        dbkey.request_encrypt(tmp, key)
        dbkey.apply_pending(tmp)
        os.chmod(c1, stat.S_IREAD)           # замена файла откажет (Windows)
        try:
            dbkey.request_decrypt(tmp)
            out = dbkey.apply_pending(tmp)
            res.ok("операция не завершена при застрявшей копии",
                   out != "decrypted", f"вернулось {out!r}")
            res.ok("ключ на месте — копию ещё можно спасти",
                   (tmp / dbkey.KEY_FILE).exists(),
                   "db.key удалён, а копия осталась под ключом")
            res.ok("основная база не расшифрована раньше копий",
                   MARK.encode() not in db.read_bytes(),
                   "dental.db открыта, ключ жив — но копии под ключом: "
                   "полудоделанное состояние")
        finally:
            os.chmod(c1, stat.S_IREAD | stat.S_IWRITE)
        dbkey.request_decrypt(tmp)
        res.check("после снятия помехи выключение доводится до конца",
                  dbkey.apply_pending(tmp), "decrypted")
        res.ok("и застрявшая копия расшифрована",
               MARK.encode() in c1.read_bytes(), "копия так и не вернулась")
    finally:
        _rmtree_settled(tmp)


# ---------- 7. заказ на шифрование — только после подтверждения листа ----------

def suite_confirm(res: Result) -> None:
    """Заказ на шифрование — только на галочке «Am tipărit foaia»: без листа на бумаге смена ПК теряет базу."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_conf_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", tmp / "clinic.json")
        with Server(dir_=tmp) as s:
            c = Client(s.url).login()
            r = c.post_json("/api/settings/crypt/prepare", {})
            res.ok("подготовка ведёт на лист",
                   r.status == 200
                   and json.loads(r.body)["data"]["sheet"] == "/admin/settings/crypt/sheet",
                   f"{r!r}")
            res.ok("закрытая страница листа не оставляет заказа",
                   not (tmp / dbkey.PENDING_FILE).exists(),
                   "pending создан ДО подтверждения — следующий старт "
                   "зашифрует без листа на бумаге")
            if not (tmp / dbkey.PENDING_FILE).exists():
                res.ok("лаунчеру нечего применять",
                       dbkey.apply_pending(tmp) is None,
                       "переезд заказан без галочки")

            sheet = c.get("/admin/settings/crypt/sheet")
            res.check("лист открывается", sheet.status, 200)
            m = re.search(r'class="code">([A-Z2-7\-]+)<', sheet.body)
            code = m.group(1) if m else ""
            res.ok("на листе напечатан код", bool(m), "кода нет в разметке")

            c.post("/admin/settings/crypt/confirm", ack="")
            res.ok("без галочки заказа по-прежнему нет",
                   not (tmp / dbkey.PENDING_FILE).exists(),
                   "заказ создан без подтверждения")

            c.post("/admin/settings/crypt/confirm", ack="1")
            res.ok("после подтверждения заказ лежит",
                   (tmp / dbkey.PENDING_FILE).exists(),
                   "галочка не создала заказ — шифрование не включится")
            res.check("заказан ровно тот ключ, что на листе",
                      dbkey.load_pending(tmp), dbkey.parse_recovery(code))

            # повторная подготовка не перевыпускает ключ
            c.post_json("/api/settings/crypt/prepare", {})
            sheet2 = c.get("/admin/settings/crypt/sheet")
            res.ok("код на листе не изменился от второго нажатия",
                   code in sheet2.body,
                   "второй ключ поверх — напечатанный лист стал ложным")
    finally:
        _rmtree_settled(tmp)


# ---------- 8. экспорт бэкапа при нечитаемом ключе + инструкции про db.key ----

def suite_export_err(res: Result) -> None:
    """Отказ экспорта — баннером, без снимка базы в %TEMP%; обе инструкции восстановления называют db.key."""
    from app.core import backup as bkp_mod

    res.ok("CITESTE-MA.txt называет db.key", "db.key" in bkp_mod._readme(),
           "восстановление из архива при включённом шифровании даст "
           "«file is not a database» без единой подсказки")

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_exp_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", tmp / "clinic.json")
        key = dbkey.generate()
        if not dbkey.store(key, tmp):
            res.failed.append(("ключ не сохранился под DPAPI",
                               "не Windows или DPAPI отказал"))
            return
        with Server(dir_=tmp) as s:
            c = Client(s.url).login()

            items = json.loads(c.get("/api/settings/faq").body)["data"]["items"]
            seg = next((it["answer"] for it in items
                        if "Cum deschid arhiva" in it["question"]), "")
            res.ok("FAQ про восстановление архива называет db.key",
                   "db.key" in seg,
                   "инструкция молчит про ключ — восстановленная база "
                   "выглядит битой")

            # ключ «унесли» посреди работы (переезд учётки) — база живёт на
            # соединении, открытом при старте, а экспорт читает ключ заново
            (tmp / dbkey.KEY_FILE).write_text("dpapi:мусор", encoding="utf-8")
            # %TEMP% СЕРВЕРА, а не свой (`harness.Server.tmp`): в своём снимок не появился бы
            # никогда — проверка зеленела бы и на утечке
            troot = s.tmp
            before = {p.name for p in troot.glob("dp_backup_*")}
            r = c.post("/admin/backup/export", parola="parola-foarte-buna")
            res.check("отказ показан баннером, а не 500", r.msg, "bad_bkp")
            after = {p.name for p in troot.glob("dp_backup_*")}
            res.ok("снимок базы не остался в %TEMP%", after == before,
                   f"остались: {sorted(after - before)}")
    finally:
        _rmtree_settled(tmp)


# ---------- 9. номер фиши (триггеры со своей функцией) через весь круг шифрования ----------

def _tel_state(path: pathlib.Path, key: bytes | None) -> list:
    """Номера, индекс и триггеры базы глазами соединения БЕЗ функций программы — так её читают копия и переезд."""
    import sqlcipher3.dbapi2 as sq
    con = sq.connect(str(path))
    try:
        if key is not None:
            con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
        return [[tuple(r) for r in con.execute("SELECT phone, tel_key FROM patients ORDER BY id")],
                [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE name LIKE '%patients_tel%' ORDER BY name")],
                [r[0] for r in con.execute("PRAGMA integrity_check")]]
    finally:
        con.close()


def suite_tel_key(res: Result) -> None:
    """Картотека с номером в колонке: включили шифрование, сняли копию и архив, восстановили, выключили."""
    from app.core import autobackup, restore
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_tel_"))
    other = pathlib.Path(tempfile.mkdtemp(prefix="dbcrypt_tel2_"))
    parts = ["ix_patients_tel", "tr_patients_tel_ins", "tr_patients_tel_upd"]
    rows = [("+373 69 100 200", "069100200"), (None, None)]

    def same(folder: pathlib.Path) -> int:
        """Живая программа по этой папке: номер другой записью находит прежнюю фишу."""
        with Server(dir_=folder) as s:
            r = Client(s.url).login().post_json("/api/patients", {"name": "Alt Nume", "phone": "0037369100200"})
            return json.loads(r.body)["data"]["id"]
    try:
        shutil.copy(FIXTURES / "clinic_test.json", tmp / "clinic.json")
        with Server(dir_=tmp) as s:
            c = Client(s.url).login()
            pid = new_patient(c, "Rusu Ana", "+373 69 100 200")
            new_patient(c, "Ceban Ion")
        db = tmp / "dental.db"
        copy = autobackup.make_backup(tmp)
        res.check("копия открытой базы", _tel_state(copy, None), [rows, parts, ["ok"]])

        key = dbkey.generate()
        dbkey.request_encrypt(tmp, key)
        res.ok("шифрование включено", (dbkey.apply_pending(tmp) or "").startswith("encrypted"), "переезд не прошёл")
        res.check("после переезда под ключ", _tel_state(db, key), [rows, parts, ["ok"]])
        res.check("зашифрованная: номер находит ту же фишу", same(tmp), pid)
        copy = autobackup.make_backup(tmp)
        res.check("копия зашифрованной базы", _tel_state(copy, key), [rows, parts, ["ok"]])

        with Server(dir_=tmp) as s:
            (other / "arhiva.zip").write_bytes(
                Client(s.url).login().post("/admin/backup/export", parola="parola-foarte-buna").raw)

        restore.stage_archive(other, other / "arhiva.zip", "parola-foarte-buna")
        restore.request(other)
        res.ok("архив зашифрованной восстановлен в пустую папку",
               (restore.apply_pending(other, other) or "").startswith("restored"), "заказ не исполнен")
        res.check("восстановленная из архива", _tel_state(other / "dental.db", None), [rows, parts, ["ok"]])
        res.check("восстановленная: номер находит ту же фишу", same(other), pid)

        restore.stage_local(tmp, copy.name, key)
        restore.request(tmp)
        res.ok("копия возвращена на место зашифрованной",
               (restore.apply_pending(tmp, tmp) or "").startswith("restored"), "заказ не исполнен")
        res.check("после возврата копии", _tel_state(db, key), [rows, parts, ["ok"]])

        dbkey.request_decrypt(tmp)
        res.check("шифрование выключено", dbkey.apply_pending(tmp), "decrypted")
        res.check("после возврата", _tel_state(db, None), [rows, parts, ["ok"]])
        res.check("расшифрованная: номер находит ту же фишу", same(tmp), pid)
    finally:
        _rmtree_settled(tmp)
        _rmtree_settled(other)
