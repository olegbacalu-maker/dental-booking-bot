"""Копии картотеки (`data-layer-copies.md`): копия распаковывается и программа стартует на ней; кнопка, расписание."""
# `desktop.py` тестами неимпортируем: что он зовёт `restore` в нужном порядке,
# проверяет `test_launcher.suite_autobackup` текстом
import ast
import io
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from datetime import datetime, time as dtime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bot"))

from app.core import autobackup, dbkey, restore  # noqa: E402

from harness import (BOT, FIXTURES, TZ, Client, Clock, Result, Server, _rmtree_settled,  # noqa: E402
                     add_appt, clinic_now, clinic_today, link_or_copy, new_patient, rewrite_copy,
                     shell_signal)
from test_api import NO_KEY  # noqa: E402

PW = "parola-de-rezerva-2026"
TICK = {"DENTART_BACKUP_TICK_S": "0.3"}
NAMES = ("Restaurare Unu", "Restaurare Doi", "Restaurare Trei")


def _j(r) -> dict:
    return json.loads(r.body)


def _auto(c: Client) -> dict:
    return _j(c.get("/api/settings/backup"))["data"]["auto"]


def _auto_if(c: Client, failed: bool) -> dict | None:
    """Состояние внешней копии, когда отказ есть (failed) или снят."""
    a = _auto(c)
    return a if bool(a["ext_error"]) == failed else None


def _wait(cond, timeout: float = 15.0, every: float = 0.2):
    deadline = time.time() + timeout
    while time.time() < deadline:
        got = cond()
        if got:
            return got
        time.sleep(every)
    return cond()


def _seed(c: Client) -> int:
    """Три пациента, визит, документ у первого. Возвращает id первого."""
    pids = [new_patient(c, n, phone=f"0690000{i:02d}") for i, n in enumerate(NAMES)]
    add_appt(c, (clinic_today() + timedelta(days=1)).isoformat(), "10:00", NAMES[0], "069000000")
    c.post_file(f"/api/patients/{pids[0]}/documents", "file", "radiografie.png",
                b"\x89PNG\r\n\x1a\n" + b"x" * 64, mime="image/png", category="radiografie")
    return pids[0]


def _names(c: Client) -> set:
    r = c.get("/api/patients?q=Restaurare&per=50")
    rows = _j(r)["data"]["rows"] if r.status == 200 else []
    return {row["name"] for row in rows}


def _docs(c: Client, pid: int) -> list:
    r = c.get(f"/api/patients/{pid}")
    return (_j(r)["data"].get("documents") or []) if r.status == 200 else []


def _feed(c: Client, kind_word: str) -> list:
    """Строки ленты «Activitate recentă» (аналитика) с нужным словом."""
    r = c.get("/api/stats")
    if r.status != 200:
        return []
    return [a for a in _j(r)["data"].get("activity", []) if kind_word in a["text"]]


def _export(c: Client, dest: pathlib.Path) -> pathlib.Path:
    r = c.post("/admin/backup/export", parola=PW)
    assert r.status == 200 and r.raw[:2] == b"PK", f"экспорт: {r.status} {r.body[:200]}"
    dest.write_bytes(r.raw)
    return dest


def _count(db_path: pathlib.Path, key: bytes | None = None) -> int:
    if key is None:
        con = sqlite3.connect(str(db_path))
    else:
        import sqlcipher3.dbapi2 as sqlcipher
        con = sqlcipher.connect(str(db_path))
        con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
    try:
        return con.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
    finally:
        con.close()


# ---------- 1. архив → пустая папка → те же пациенты ----------

def suite_roundtrip(res: Result) -> None:
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_rt_"))
    try:
        with Server() as s:
            c = Client(s.url).login()
            pid = _seed(c)
            res.check("логотип клиники загружен", c.post_file(
                "/api/settings/theme/logo", "file", "logo.png",
                b"\x89PNG\r\n\x1a\n" + b"x" * 64).msg, "ok_logo")
            archive = _export(c, work / "clinica.zip")

        # пустая папка данных: ни базы, ни clinic.json — так выглядит новый ПК
        empty = work / "nou"
        empty.mkdir()
        summary = restore.stage_archive(empty, archive, PW)
        res.check("приёмка видит трёх пациентов", summary["patients"], 3)
        res.check("приёмка видит документ", summary["documents"], 1)
        res.check("приёмка видит визит", summary["appointments"], 1)
        res.ok("приёмка называет клинику из архива", summary["clinic"],
               f"сводка: {summary}")
        res.ok("до подтверждения живого ничего нет: базы в папке нет",
               not (empty / "dental.db").exists() and restore.summary(empty) is not None,
               "приёмка тронула место живой базы")
        res.ok("заказ ложится файлом", restore.request(empty) and restore.pending(empty))
        out = restore.apply_pending(empty, empty)
        res.ok("лаунчер исполнил заказ", (out or "").startswith("restored"), f"ответ {out!r}")
        res.ok("заказа и приёмки больше нет",
               not restore.pending(empty) and not restore.stage_dir(empty).exists())
        res.ok("база, документы, профиль и логотип на месте",
               (empty / "dental.db").exists() and (empty / "clinic.json").exists()
               and (empty / "clinic-logo.png").exists()
               and any((empty / "files").rglob("*")),
               f"в папке: {sorted(p.name for p in empty.iterdir())}")
        res.ok("старой базы не было — и в сторону откладывать нечего",
               not list(empty.glob("dental.before-restore-*")))

        with Server(dir_=empty) as s2:
            c2 = Client(s2.url).login()
            res.check("сервер на восстановленной папке видит тех же пациентов",
                      _names(c2), set(NAMES))
            docs = _docs(c2, pid)
            res.ok("документ пациента открывается после восстановления",
                   any(d.get("filename") == "radiografie.png" for d in docs)
                   and c2.get(f"/admin/doc/{docs[0]['id']}").status == 200 if docs else False,
                   f"документы: {docs}")
            res.check("профиль клиники — из архива",
                      _j(c2.get("/api/settings/system"))["data"]["version"] != "", True)
            res.ok("запись о восстановлении — в ленте клиники",
                   _wait(lambda: _feed(c2, "restaurată")),
                   "лаунчер исполнил, а программа о нём не сказала")
            # канал tamper несёт и баннер «восстановлено» (`orders.report_done`) —
            # тревога auth.json узнаётся по словам
            sig = shell_signal(c2.get("/admin").body, "tamper")
            res.ok("ложной тревоги auth.json после восстановления нет",
                   "auth.json" not in (sig.get("html") or ""),
                   "восстановленная база помнила чужой отпечаток файла доступа")
            res.ok("баннер директору: база восстановлена из копии",
                   "restaurată din copie" in (sig.get("html") or ""), repr(sig)[:300])
    finally:
        _rmtree_settled(work)


# ---------- 2. кнопка: заказ со страницы, старая база в стороне ----------

def suite_restore_button(res: Result) -> None:
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_btn_"))
    try:
        shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
        with Server(dir_=d) as s:
            c = Client(s.url).login()
            _seed(c)
            made = autobackup.make_backup(d)       # копия «при старте» — как у лаунчера
            res.ok("локальная копия есть", made is not None and made.exists())
            # четвёртый пациент ПОСЛЕ копии: по нему видно, что вернулось старое
            new_patient(c, "Restaurare Patru", phone="069000099")

            data = _j(c.get("/api/settings/backup"))["data"]
            # копий может быть две: свою первую делает и цикл приложения
            res.ok("экран перечисляет локальные копии",
                   made.name in [x["name"] for x in data["restore"]["local"]],
                   f"список: {data['restore']['local']}")
            res.ok("заказа ещё нет", not data["restore"]["pending"] and data["restore"]["staged"] is None)

            res.check("подтверждать нечего — отказ", c.post_json(
                "/api/settings/backup/restore/confirm", {}).msg, "bad_rst_none")
            res.check("чужое имя копии отбито", c.post_json(
                "/api/settings/backup/restore/stage",
                {"kind": "local", "name": "../dental.db"}).msg, "bad_rst_src")

            r = c.post_json("/api/settings/backup/restore/stage",
                            {"kind": "local", "name": made.name})
            res.check("копия принята", r.msg, "ok_rst_staged")
            st = _j(r)["data"]["restore"]["staged"]
            res.ok("перед подтверждением видно, что внутри: 3 пациента (не 4)",
                   st and st["patients"] == 3 and st["kind"] == "local", f"сводка: {st}")
            res.check("отказ снимает приёмку", _j(c.post_json(
                "/api/settings/backup/restore/cancel", {}))["data"]["restore"]["staged"], None)

            c.post_json("/api/settings/backup/restore/stage", {"kind": "local", "name": made.name})
            r = c.post_json("/api/settings/backup/restore/confirm", {})
            res.check("восстановление заказано", r.msg, "ok_rst_ordered")
            res.ok("заказ лежит рядом с базой", restore.pending(d))
            res.ok("живая база НЕ тронута, пока программа работает",
                   _names(c) == set(NAMES) | {"Restaurare Patru"},
                   "подмена под открытым соединением")

        # «следующий старт»: лаунчер исполняет заказ до старта приложения
        out = restore.apply_pending(d, d)
        res.ok("лаунчер исполнил заказ", (out or "").startswith("restored"), f"ответ {out!r}")
        aside = sorted(d.glob("dental.before-restore-*.db"))
        res.ok("старая база ушла в сторону с датой, не удалена", len(aside) == 1,
               f"найдено: {[p.name for p in aside]}")
        res.check("в отложенной базе — все четверо", _count(aside[0]) if aside else -1, 4)
        res.ok("-wal/-shm старой базы не остались под новой",
               not (d / "dental.db-wal").exists() and not (d / "dental.db-shm").exists())
        res.ok("повторный старт ничего не делает", restore.apply_pending(d, d) is None)

        with Server(dir_=d) as s:
            c = Client(s.url).login()
            res.check("после перезапуска — трое, четвёртого нет", _names(c), set(NAMES))
            res.ok("лента: восстановлено из копии, старая база названа",
                   any("before-restore" in a["text"] for a in _wait(lambda: _feed(c, "restaurată")) or []),
                   "строки о восстановлении нет или она не называет отложенную базу")
            sig = shell_signal(c.get("/admin").body, "tamper")
            res.ok("тревоги auth.json нет", "auth.json" not in (sig.get("html") or ""),
                   repr(sig)[:300])
    finally:
        _rmtree_settled(d)


# ---------- 3. края: шифрование, чужой пароль, чужой файл, zip-slip ----------

def suite_restore_edges(res: Result) -> None:
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_edge_"))
    try:
        with Server() as s:
            c = Client(s.url).login()
            _seed(c)
            archive = _export(c, work / "clinica.zip")

        # -- чужой пароль / чужой файл / нет файла --
        empty = work / "a"
        empty.mkdir()
        for label, src, pw, code in (
                ("неверный пароль", archive, "parola-gresita!!", "bad_rst_pass"),
                ("не архив", work / "clinica.zip", None, None),
                ("файла нет", work / "lipsa.zip", PW, "bad_rst_src")):
            if code is None:
                continue
            try:
                restore.stage_archive(empty, src, pw)
                got = "ok"
            except restore.RestoreError as e:
                got = e.code
            res.check(f"{label} — {code}", got, code)
        plain = work / "plain.zip"
        with zipfile.ZipFile(plain, "w") as z:
            z.writestr("data/dental.db", b"not a database at all")
        try:
            restore.stage_archive(empty, plain, PW)
            got = "ok"
        except restore.RestoreError as e:
            got = e.code
        res.check("не наша база внутри — bad_rst_file", got, "bad_rst_file")
        res.ok("после отказа приёмка пуста", restore.summary(empty) is None
               and not restore.stage_dir(empty).exists())

        # -- zip-slip: имя записи не выводит за приёмку --
        import pyzipper
        evil = work / "evil.zip"
        src_db = work / "src.db"
        con = sqlite3.connect(str(src_db))
        con.executescript("CREATE TABLE patients(id INTEGER PRIMARY KEY); "
                          "CREATE TABLE appointments(id INTEGER PRIMARY KEY); "
                          "CREATE TABLE documents(id INTEGER PRIMARY KEY); "
                          "CREATE TABLE schema_meta(key TEXT PRIMARY KEY, value TEXT);")
        con.commit()
        con.close()
        with pyzipper.AESZipFile(evil, "w", encryption=pyzipper.WZ_AES) as z:
            z.setpassword(PW.encode())
            z.write(src_db, "data/dental.db")
            z.writestr("../evil.txt", "x")
            z.writestr("data/files/../../evil2.txt", "x")
            z.writestr("dental.env", "TELEGRAM_TOKEN=stolen")
        restore.stage_archive(empty, evil, PW)
        res.ok("записи с `..` и чужие файлы не распакованы",
               not (work / "evil.txt").exists() and not (empty / "evil.txt").exists()
               and not (empty / "evil2.txt").exists()
               and not (restore.stage_dir(empty) / "dental.env").exists(),
               f"в work: {sorted(p.name for p in work.iterdir())}")
        restore.cancel(empty)

        # -- архив в ЗАШИФРОВАННУЮ картотеку: база переезжает под ключ --
        enc = work / "enc"
        enc.mkdir()
        key = dbkey.generate()
        if not dbkey.store(key, enc):
            res.ok("DPAPI доступен для ключа", False, "не Windows — ветка шифрования не проверена")
            return
        restore.stage_archive(enc, archive, PW)
        restore.request(enc)
        out = restore.apply_pending(enc, enc)
        res.ok("заказ исполнен и на шифре", (out or "").startswith("restored"), f"{out!r}")
        res.ok("восстановленная база лежит ПОД КЛЮЧОМ клиники",
               dbkey.opens_with(enc / "dental.db", key) and not dbkey.opens_with(enc / "dental.db", None),
               "база из архива осталась открытой рядом с db.key")
        with Server(dir_=enc) as s:
            c = Client(s.url).login()
            res.check("программа на шифре видит восстановленных пациентов", _names(c), set(NAMES))
            # локальная копия ПОД КЛЮЧОМ принимается; «чужая» (открытая) — тоже,
            # как копия до включения шифрования; мусор — нет
            made = autobackup.make_backup(enc)
            r = c.post_json("/api/settings/backup/restore/stage", {"kind": "local", "name": made.name})
            res.ok("копия под ключом принята и посчитана", r.msg == "ok_rst_staged"
                   and _j(r)["data"]["restore"]["staged"]["patients"] == 3
                   and _j(r)["data"]["restore"]["staged"]["encrypted"], r.body[:300])
            (enc / "backups" / "dental_20200101_000000_1.db").write_bytes(b"garbage" * 10)
            r = c.post_json("/api/settings/backup/restore/stage",
                            {"kind": "local", "name": "dental_20200101_000000_1.db"})
            res.check("мусор под именем копии — bad_rst_file", r.msg, "bad_rst_file")
    finally:
        _rmtree_settled(work)


# ---------- 4. расписание ----------

def _env_server(d: pathlib.Path, dest: pathlib.Path | None = None, **extra) -> Server:
    env_path = d / "dental.env"
    if not env_path.exists():
        env_path.write_text("", encoding="utf-8")
    return Server(dir_=d, env={**TICK, "DENTART_ENV_FILE": str(env_path), **extra})


def _local(d: pathlib.Path) -> list:
    return sorted((d / "backups").glob("dental_*.db")) if (d / "backups").is_dir() else []


def _ext(dest: pathlib.Path) -> list:
    return sorted(dest.glob("dentpilot-auto-*.zip"))


def _own(dest: pathlib.Path) -> list:
    """Архивы, которые пишет программа: `dentpilot-auto-<дата>_<время>[-<метка>].zip`, файлы."""
    return [p for p in _ext(dest) if re.fullmatch(r"dentpilot-auto-[0-9]{8}_[0-9]{4}(-[0-9a-f]{4})?\.zip", p.name)
            and p.is_file()]


def _ext_shown(c: Client) -> str:
    """Дата внешней копии на экране: архив ложится раньше, чем цикл запомнит дату."""
    return _wait(lambda: _auto(c)["ext_at"])


def suite_schedule(res: Result) -> None:
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_sch_"))
    dest = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_dest_"))
    shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
    try:
        start = clinic_now()               # не позади настоящих: см. suite_switch
        with Clock(start) as clock:
            with _env_server(d) as s:
                c = Client(s.url).login()
                _seed(c)
                res.ok("без лаунчера локальная копия всё равно появляется",
                       _wait(lambda: _local(d)), "цикл не сделал первую копию")
                n_local = len(_local(d))

                # -- настройка внешней копии --
                res.check("папка внутри папки данных отбита", c.post_json(
                    "/api/settings/backup/auto", {"folder": str(d), "password": PW}).msg, "bad_bkp_inside")
                res.check("несуществующая папка отбита", c.post_json(
                    "/api/settings/backup/auto", {"folder": str(dest / "nu-exista"), "password": PW}).msg,
                    "bad_bkp_folder")
                res.check("короткий пароль отбит", c.post_json(
                    "/api/settings/backup/auto", {"folder": str(dest), "password": "scurt"}).msg,
                    "bad_bkp_pass")
                res.check("папка без пароля отбита", c.post_json(
                    "/api/settings/backup/auto", {"folder": str(dest), "password": ""}).msg,
                    "bad_bkp_pass")
                res.check("«сделать сейчас» до настройки — отказ", c.post_json(
                    "/api/settings/backup/auto/run", {}).msg, "bad_bkp_unset")
                r = c.post_json("/api/settings/backup/auto", {"folder": str(dest), "password": PW})
                res.check("внешняя копия настроена", r.msg, "ok_bkp_auto")
                res.ok("первый архив — сразу после настройки", _wait(lambda: _ext(dest)),
                       "цикл не проснулся по wake()")
                _ext_shown(c)
                env_text = (d / "dental.env").read_text(encoding="utf-8")
                res.ok("пароль — в dental.env и не открытым текстом",
                       "DENTART_BACKUP_PASS=" in env_text and PW not in env_text,
                       env_text[:200])
                data = _j(c.get("/api/settings/backup"))["data"]
                res.ok("экран показывает дату внешней копии фактом",
                       data["auto"]["ext_at"] and data["auto"]["has_pass"] and not data["auto"]["alert"],
                       repr(data["auto"]))
                sysd = _j(c.get("/api/settings/system"))["data"]["backup"]
                res.ok("Stare sistem называет папку и дату", str(dest) in sysd["external"]
                       and sysd["tone"] == "ok" and sysd["local"] not in ("", "încă nu s-a făcut"), repr(sysd))
                res.ok("архивы перечислены для восстановления",
                       [a["name"] for a in data["restore"]["archives"]] == [p.name for p in _ext(dest)][::-1],
                       repr(data["restore"]["archives"]))

                # -- архив открывается тем же паролем, тем же форматом --
                import pyzipper
                z = pyzipper.AESZipFile(io.BytesIO(_ext(dest)[0].read_bytes()))
                z.setpassword(PW.encode())
                res.ok("архив — тот же формат, что у ручного экспорта",
                       {"CITESTE-MA.txt", "data/dental.db", "clinic.json"} <= set(z.namelist())
                       and z.read("data/dental.db")[:15] == b"SQLite format 3", str(z.namelist()))

                # -- через два часа ничего нового --
                n_ext = len(_ext(dest))
                clock.set(start + timedelta(hours=2))
                time.sleep(1.2)
                res.ok("через два часа копий не прибавилось",
                       len(_local(d)) == n_local and len(_ext(dest)) == n_ext,
                       f"local {len(_local(d))}/{n_local}, ext {len(_ext(dest))}/{n_ext}")
                # -- через сутки с небольшим — обе снова --
                clock.set(start + timedelta(hours=25))
                res.ok("через сутки — новая локальная копия",
                       _wait(lambda: len(_local(d)) > n_local), f"{len(_local(d))}")
                res.ok("через сутки — новый внешний архив",
                       _wait(lambda: len(_ext(dest)) > n_ext), f"{len(_ext(dest))}")
                # -- ротация своих: лишние уходят, чужой zip не трогается --
                for i in range(10):
                    (dest / f"dentpilot-auto-2020010{i}_0000.zip").write_bytes(b"old")
                (dest / "dentpilot-backup-manual.zip").write_bytes(b"manual")
                # файлы человека, облака или Windows с тем же началом имени: и старые, и «новее» своих
                alike = ("dentpilot-auto-vechi.zip", "dentpilot-auto-20200101_0000 (1).zip",
                         "dentpilot-auto-20200101_0000 - Copie.zip", "dentpilot-auto-2019 decembrie.zip",
                         "dentpilot-auto-0-important.zip", "dentpilot-auto-20200101_0000.zip.zip")
                for n in alike:
                    (dest / n).write_bytes(b"al meu")
                (dest / "dentpilot-auto-20991231_2359.zip").mkdir()
                before = {p.name for p in _own(dest)}
                clock.set(start + timedelta(hours=50))
                # ждать ТОГО, что проверяется: ротация удаляет лишние по одному, и ожидание ухода
                # самого старого попадало в её середину; число — один раз
                def _rotated() -> int:
                    n = len(_own(dest))        # меньше 7 не бывает: 0 = «ещё идёт»
                    return n if n <= 7 else 0
                n_rot = _wait(_rotated) or len(_own(dest))
                res.check("ротация держит ровно KEEP_EXT своих архивов: чужое места не занимает", n_rot, 7)
                res.ok("ручной архив в той же папке ротация не трогает",
                       (dest / "dentpilot-backup-manual.zip").exists())
                res.check("чужое с тем же началом имени ротация не трогает",
                          [n for n in alike if not (dest / n).is_file()], [])
                kept = {p.name for p in _own(dest)}
                res.ok("ушли самые старые по штампу", max(before - kept) < min(kept), f"ушли {sorted(before - kept)}, остались {sorted(kept)}")
                (dest / "dentpilot-auto-20991231_2359.zip").rmdir()
                # -- выключение --
                res.check("выключить — пустая папка", c.post_json(
                    "/api/settings/backup/auto", {"folder": "", "password": ""}).msg, "ok_bkp_off")
                r = c.post_json("/api/settings/backup/auto", {"folder": str(dest), "password": ""})
                # последняя копия уже в этой папке — плашка не обещает новой
                res.check("включить снова без пароля — сохранённый остаётся", r.msg, "ok_bkp_kept")

            # память переживает перезапуск: дата и пароль
            with _env_server(d) as s:
                c = Client(s.url).login()
                data = _j(c.get("/api/settings/backup"))["data"]
                res.ok("после перезапуска: папка, пароль и дата помнятся",
                       data["auto"]["folder"] == str(dest) and data["auto"]["has_pass"]
                       and data["auto"]["ext_at"], repr(data["auto"]))
    finally:
        _rmtree_settled(d)
        _rmtree_settled(dest)


# ---------- 4b. выключатель директора ----------

def suite_switch(res: Result) -> None:
    """«Copie zilnică automată» вкл/выкл: выключено — ни копий, ни баннера, папка и пароль целы; снова — догоняет."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_sw_"))
    dest = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_swdest_"))
    shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
    try:
        # без `replace(microsecond=0)`: локальную копию датирует mtime (настоящие часы), внешнюю — часы
        # программы, и отставшие на долю секунды часы делали локальную «новее»; прыжок вперёд законен
        start = clinic_now()
        with Clock(start) as clock:
            with _env_server(d) as s:
                c = Client(s.url).login()
                _seed(c)
                data = _j(c.get("/api/settings/backup"))["data"]
                res.ok("без ключа в clinic.json — включено", data["auto"]["enabled"] is True, repr(data["auto"]))
                res.ok("модель несёт строку-факт «ultima copie» и день у копий",
                       "last" in data["auto"] and all("day" in x for x in data["restore"]["local"]),
                       repr(data["auto"].get("last")))
                res.ok("локальная копия появилась", _wait(lambda: _local(d)))
                r = c.post_json("/api/settings/backup/auto", {"folder": str(dest), "password": PW})
                res.check("папка задана", r.msg, "ok_bkp_auto")
                res.ok("первый архив сделан", _wait(lambda: _ext(dest)))
                _ext_shown(c)
                data = _j(c.get("/api/settings/backup"))["data"]
                res.ok("факт: последняя копия → папка",
                       data["auto"]["last"]["where"] == str(dest) and data["auto"]["last"]["at"],
                       repr(data["auto"]["last"]))
                hub = _j(c.get("/api/settings/hub"))["data"]["tiles"]
                tile = next(t for t in hub if t["href"] == "/admin/settings/backup")
                res.ok("плитка хаба — факт «ultima copie», не AES",
                       "ultima copie" in tile["hint"][0]["t"] and "AES" not in tile["hint"][0]["t"], repr(tile["hint"]))
                n_local = len(_local(d))

                # -- выключить: только {enabled} --
                r = c.post_json("/api/settings/backup/auto", {"enabled": False})
                res.check("выключено — ok_bkp_stop", r.msg, "ok_bkp_stop")
                data = _j(r)["data"]
                res.ok("папка и пароль НЕ тронуты выключателем",
                       data["auto"]["folder"] == str(dest) and data["auto"]["has_pass"]
                       and data["auto"]["enabled"] is False, repr(data["auto"]))
                res.check("в clinic.json — backup.enabled false",
                          json.loads((d / "clinic.json").read_text(encoding="utf-8"))["backup"]["enabled"], False)
                shutil.rmtree(dest)                # флешку вынули — выключенному всё равно
                clock.set(start + timedelta(hours=25))
                time.sleep(1.5)
                res.ok("через сутки выключенный цикл копий не делает",
                       len(_local(d)) == n_local and not dest.exists(), f"{len(_local(d))}/{n_local}")
                data = _j(c.get("/api/settings/backup"))["data"]
                res.ok("выключенное молчит: ни alert, ни ошибки внешней",
                       data["auto"]["alert"] == "" and data["auto"]["ext_error"] == "", repr(data["auto"]))
                res.ok("баннера директору нет",
                       not shell_signal(c.get("/admin").body, "backup")["shown"])
                sysd = _j(c.get("/api/settings/system"))["data"]["backup"]
                res.ok("Stare sistem называет выключенное словами, тон warn",
                       sysd["daily"].startswith("oprită") and sysd["tone"] == "warn" and not sysd["alert"], repr(sysd))
                hub = _j(c.get("/api/settings/hub"))["data"]["tiles"]
                tile = next(t for t in hub if t["href"] == "/admin/settings/backup")
                res.check("плитка хаба — «copia zilnică oprită»", tile["hint"][0]["t"], "copia zilnică oprită")
                res.check("ручной экспорт работает и выключенным",
                          c.post("/admin/backup/export", parola=PW).status, 200)

                # -- включить снова: догоняет --
                dest.mkdir()
                r = c.post_json("/api/settings/backup/auto", {"enabled": True})
                res.check("включено — ok_bkp_on", r.msg, "ok_bkp_on")
                res.ok("цикл проснулся: локальная копия", _wait(lambda: len(_local(d)) > n_local))
                res.ok("и внешняя — в прежнюю папку с прежним паролем", _wait(lambda: _ext(dest)))

            # выключенное переживает перезапуск
            with _env_server(d) as s:
                c = Client(s.url).login()
                c.post_json("/api/settings/backup/auto", {"enabled": False})
            with _env_server(d) as s:
                c = Client(s.url).login()
                data = _j(c.get("/api/settings/backup"))["data"]
                res.ok("после перезапуска — всё ещё выключено, папка помнится",
                       data["auto"]["enabled"] is False and data["auto"]["folder"] == str(dest), repr(data["auto"]))
    finally:
        _rmtree_settled(d)
        if dest.exists():
            _rmtree_settled(dest)


# ---------- 5. неудача: лента и баннер ----------

def suite_failure(res: Result) -> None:
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_fail_"))
    dest = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_fdest_"))
    shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
    try:
        start = clinic_now()               # не позади настоящих: см. suite_switch
        with Clock(start) as clock:
            with _env_server(d) as s:
                c = Client(s.url).login()
                _seed(c)
                c.post_json("/api/settings/backup/auto", {"folder": str(dest), "password": PW})
                res.ok("первый архив сделан", _wait(lambda: _ext(dest)))
                _ext_shown(c)
                res.ok("баннера нет, пока всё в порядке",
                       not shell_signal(c.get("/admin").body, "backup")["shown"])

                # папка исчезла (флешку вынули) — следующая суточная копия падает
                shutil.rmtree(dest)
                clock.set(start + timedelta(hours=25))
                data = _wait(lambda: _auto_if(c, True))
                res.ok("отказ виден на экране словами", bool(data and data["ext_error"]), repr(data))
                rows = _wait(lambda: _feed(c, "externă nu s-a făcut"))
                res.check("в ленте клиники — одна строка об отказе", len(rows or []), 1)
                sig = shell_signal(c.get("/admin").body, "backup")
                res.ok("директор видит янтарный баннер на главной",
                       sig["shown"] and "nu s-a făcut" in sig["html"] and "/admin/settings/backup" in sig["html"],
                       repr(sig))
                # один значок (треугольник `.banner.warn`), и на
                # экранах со своей строкой копий баннер её не дублирует
                res.ok("у баннера один значок — своего svg нет", "<svg" not in sig["html"], sig["html"][:200])
                for path in ("/admin/settings/system", "/admin/settings/backup"):
                    res.ok(f"отказ: {path} — строка экрана без баннера каркаса",
                           not shell_signal(c.get(path).body, "backup")["shown"])
                res.check("Stare sistem — тон warn", _j(c.get("/api/settings/system"))["data"]["backup"]["tone"],
                          "warn")
                r = c.post_json("/api/settings/backup/auto/run", {})
                res.ok("«сделать сейчас» отвечает отказом с причиной",
                       r.msg == "bad_bkp_auto" and r.status == 500, r.body[:200])

                # полоса одинаковых отказов — по-прежнему одна строка
                clock.set(start + timedelta(hours=26))
                time.sleep(1.5)
                res.check("повторный отказ строку не дублирует",
                          len(_feed(c, "externă nu s-a făcut")), 1)

                # папка вернулась — копия удаётся, баннер гаснет
                dest.mkdir()
                clock.set(start + timedelta(hours=27))
                res.ok("после возвращения папки копия удалась", _wait(lambda: _ext(dest)))
                data = _wait(lambda: _auto_if(c, False))
                res.ok("отказ снят", bool(data) and data["ext_error"] == "", repr(data))
                res.ok("баннер погас", not shell_signal(c.get("/admin").body, "backup")["shown"])

            # отказ помнится через перезапуск, пока копия не удастся
            shutil.rmtree(dest)
            with Clock(start + timedelta(hours=52)) as clock:
                with _env_server(d) as s:
                    c = Client(s.url).login()
                    data = _wait(lambda: _auto_if(c, True))
                    res.ok("после перезапуска отказ снова виден", bool(data), "память отказа не пережила старт")
                    # удача между отказами закрыла прежнюю полосу: новая полоса —
                    # новая строка (вторая), а её повторы — нет
                    res.check("новая полоса отказов — вторая строка, не третья",
                              len(_feed(c, "externă nu s-a făcut")), 2)
                    clock.set(start + timedelta(hours=53))
                    time.sleep(1.5)
                    res.check("повтор в той же полосе после перезапуска строку не дублирует",
                              len(_feed(c, "externă nu s-a făcut")), 2)
    finally:
        _rmtree_settled(d)
        if dest.exists():
            _rmtree_settled(dest)


# ---------- 5b. две копии разом: пишет одна ----------

# Писателя архива держит проба: сколько их внутри разом, решает она, а не скорость машины.
_WRITERS_CODE = """
import asyncio, json, os, pathlib, sys, threading
from app import db, engine as eng
from app.core import backup, backup_loop as bl

dest = pathlib.Path(sys.argv[1])
eng.CONFIG = {**(eng.CONFIG or {}), "backup": {"folder": str(dest)}}
os.environ[bl.PASS_KEY] = sys.argv[2]
real, out = backup.write_encrypted, {}
seen = {"live": 0, "peak": 0, "n": 0, "fail": False}
entered, gate = threading.Event(), threading.Event()

def writer(*a):
    seen["live"] += 1
    seen["n"] += 1
    seen["peak"] = max(seen["peak"], seen["live"])
    entered.set()
    try:
        gate.wait(20)
        n = real(*a)
        if seen["fail"]:
            raise OSError("disc plin")
        return n
    finally:
        seen["live"] -= 1

async def inside():
    while not entered.is_set():
        await asyncio.sleep(0.01)

async def press(limit=30):
    try:
        return await asyncio.wait_for(bl.run_external(), limit) or "ok"
    except asyncio.TimeoutError:
        return "silent"
    except getattr(bl, "ExtBusy", ()):
        return "busy"

def files():
    return {p.name: p.read_bytes().hex() for p in dest.iterdir()}

async def main():
    await db.init([])
    try:
        await probe()
    finally:
        await db.close()

async def probe():
    backup.write_encrypted = writer
    bl._s["local_at"] = bl._now()
    cycle = asyncio.create_task(bl.tick())
    await inside()
    button = asyncio.create_task(press())
    await asyncio.sleep(0.5)
    out["inside"] = seen["live"]
    gate.set()
    await asyncio.wait_for(asyncio.gather(cycle, button), 30)
    out["follow"] = [button.result(), seen["n"], seen["peak"]]

    entered.clear(); gate.clear()
    bl.EXT_WAIT = 0.3
    first = asyncio.create_task(press())
    await inside()
    out["busy"] = await press(10)
    bl._s["ext_ok_at"] = bl._s["ext_try_at"] = None
    n = seen["n"]
    bl.EXT_WAIT = 30
    cycle = asyncio.create_task(bl.tick())
    await asyncio.wait([cycle], timeout=5)
    out["cycle"] = [cycle.done(), seen["n"] - n]
    gate.set()
    await asyncio.wait_for(asyncio.gather(first, cycle), 30)
    out["after"] = [first.result(), await press()]

    before = files()
    seen["fail"] = True
    out["failed"] = await press()
    left = files()
    out["kept"] = bool(before) and all(left.get(k) == v for k, v in before.items())
    out["extra"] = sorted(set(left) - set(before))
    out["err"] = bl._s["ext_err"]
    eng.CONFIG["backup"]["folder"] = ""
    out["unset"] = await press()
    print(json.dumps(out))

asyncio.run(main())
"""


def _probe_env(d: pathlib.Path) -> dict:
    (temp := d / "temp").mkdir(exist_ok=True)
    return {**os.environ, "PYTHONIOENCODING": "utf-8", "CLINIC_CONFIG": str(d / "clinic.json"),
            "TEMP": str(temp), "TMP": str(temp), "TMPDIR": str(temp),
            "DATABASE_URL": f"sqlite:///{d / 'dental.db'}", "DENTART_ENV_FILE": str(d / "dental.env")}


def _probe(code: str, d: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    """Проба отдельным процессом на данных папки `d`, со своим %TEMP%: имена модуля подменяются там, не в прогоне."""
    return subprocess.run([sys.executable, "-c", code, *args], cwd=BOT, env=_probe_env(d),
                          capture_output=True, text=True, encoding="utf-8", timeout=120)


def suite_one_writer(res: Result) -> None:
    """Внешний архив пишет кто-то один; кнопка ждёт цикл и делает свою копию, цикл кнопку не ждёт."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_one_"))
    dest = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_onedest_"))
    shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
    try:
        p = _probe(_WRITERS_CODE, d, str(dest), PW)
        if not res.ok("якорь: проба дошла до конца", p.returncode == 0 and p.stdout.strip(),
                      f"код {p.returncode}: {p.stderr[-600:]}"):
            return
        got = json.loads(p.stdout.strip().splitlines()[-1])
        res.check("цикл пишет — кнопка ждёт снаружи", got["inside"], 1)
        res.check("потом делает свою копию: удача, копий две, разом — одна", got["follow"], ["ok", 2, 1])
        res.check("чужая копия дольше предела — ответ «занято», а не молчание", got["busy"], "busy")
        res.check("цикл кнопку не ждёт и второй копии не начинает", got["cycle"], [True, 0])
        res.check("после «занято» замок свободен", got["after"], ["ok", "ok"])
        res.ok("неудачная копия называет причину", got["failed"] == got["err"] == "disc plin", repr(got["failed"]))
        res.ok("и прежние архивы не тронуты", got["kept"], "архив пропал или переписан")
        res.check("огрызков от неё нет", got["extra"], [])
        res.ok("папку сняли, пока ждали, — не «готово»", got["unset"] not in ("ok", "busy"), got["unset"])
    finally:
        _rmtree_settled(d)
        _rmtree_settled(dest)


def _wrong(path: pathlib.Path, want: int) -> str:
    """Чем плох архив; пусто — открывается, все записи целы, пациентов `want`."""
    import pyzipper
    tmp = path.with_suffix(".probe.db")
    try:
        with pyzipper.AESZipFile(path) as z:
            z.setpassword(PW.encode())
            if (bad := z.testzip()) is not None:
                return f"запись {bad}"
            tmp.write_bytes(z.read("data/dental.db"))
        n = _count(tmp)
        return "" if n == want else f"пациентов {n}, а не {want}"
    except Exception as e:                      # noqa: BLE001 — битый архив падает чем угодно
        return repr(e)
    finally:
        tmp.unlink(missing_ok=True)


def suite_two_at_once(res: Result) -> None:
    """Живыми запросами: кнопка посреди копии цикла и две проверки копии разом — обе просьбы исполнены."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_two_"))
    dest = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_twodest_"))
    shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
    # несжимаемый снимок растягивает копию на секунды: вторая просьба заведомо попадает в её середину
    big = d / "files" / "1" / "radiografie.bin"
    big.parent.mkdir(parents=True)
    big.write_bytes(os.urandom(30 * 1024 * 1024))
    try:
        with _env_server(d) as s:
            c = Client(s.url, timeout=90).login()
            _seed(c)
            res.ok("локальная копия появилась", _wait(lambda: _local(d)))
            c.post_json("/api/settings/backup/auto", {"folder": str(dest), "password": PW})
            res.ok("якорь: цикл пишет архив", _wait(lambda: list(dest.glob("*.zip.tmp")), every=0.02)
                   and not _ext(dest), f"{[p.name for p in dest.iterdir()]}")
            new_patient(c, "Restaurare Patru", phone="069000009")
            for _ in range(6):                  # под нагрузкой копия цикла длиннее предела: нажать ещё раз
                r = c.post_json("/api/settings/backup/auto/run", {})
                if r.msg != "bkp_busy":
                    break
            res.check("кнопка посреди копии цикла — удача", r.msg, "ok_bkp_run")
            _wait(lambda: not list(dest.glob("*.tmp")))
            arcs = _ext(dest)
            res.check("архив цел, и пациент, записанный до нажатия, в нём",
                      _wrong(arcs[-1], 4) if arcs else "архива нет", "")
            res.check("отказа на экране нет", _auto(c)["ext_error"], "")

            # -- две проверки копии разом: принятое — одна копия целиком --
            got: list = []
            full = threading.Thread(target=lambda: got.append(Client(s.url, timeout=90).login().post_json(
                "/api/settings/backup/restore/stage",
                {"kind": "archive", "name": arcs[-1].name, "password": PW}).msg))
            stage = d / "restore-staging"
            full.start()
            res.ok("якорь: архив распаковывается", _wait(lambda: (stage / "data" / "files").is_dir(), every=0.02))
            r = c.post_json("/api/settings/backup/restore/stage", {"kind": "local", "name": _local(d)[-1].name})
            full.join(90)
            res.check("обе проверки удались", [*got, r.msg], ["ok_rst_staged", "ok_rst_staged"])
            sm = restore.summary(d) or {}
            res.ok("принята последняя, без чужих файлов", sm.get("kind") == "local"
                   and _count(stage / "data" / "dental.db") == sm.get("patients")
                   and not (stage / "data" / "files").exists() and not (stage / "clinic.json").exists(), repr(sm))
    finally:
        _rmtree_settled(d)
        _rmtree_settled(dest)


_TRACE_CODE = """
import asyncio, json, os, pathlib, sqlite3, sys, tempfile, threading, time
from app import db, engine as eng
from app.core import backup, backup_loop as bl

data, dest = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
conf = {"folder": str(dest), "enabled": False}
eng.CONFIG = {**(eng.CONFIG or {}), "backup": conf}
os.environ[bl.PASS_KEY] = sys.argv[3]
temp, out = pathlib.Path(tempfile.gettempdir()), {"seen": []}
manifest, snapshot = backup._manifest, backup._db_snapshot

def bare(folder):
    return sorted(p.name for p in folder.rglob("*") if p.is_file() and b"Restaurare Unu" in p.read_bytes())

def extra():
    return [n for n in bare(data / "backups") if not n.startswith("dental_")]

def look(snap, files):
    text = manifest(snap, files)
    if sys.argv[4] == "die":
        os._exit(9)
    getattr(backup, "sweep", id)(data)
    out["seen"].append([bare(dest), bare(temp), len(extra()), snap.exists()])
    return text

def half(src, dst):
    snapshot(src, dst)
    raise OSError("disc plin")

def spill(n=20000):
    big = sqlite3.connect(data / "mare.db")
    big.executescript('''CREATE TABLE patients(id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE appointments(id INTEGER PRIMARY KEY);
        CREATE TABLE documents(id INTEGER PRIMARY KEY, patient_id INT, stored_path TEXT, filename TEXT);''')
    big.executemany("INSERT INTO patients VALUES(?, ?)", ((i, f"Restaurare Unu {i}") for i in range(n)))
    big.executemany("INSERT INTO documents VALUES(?, ?, ?, ?)",
                    ((i, i * 7919 % n, "C:/DentPilot/data/files/1/" + "x" * 40, "radiografie.jpg") for i in range(n)))
    big.commit()
    big.close()
    files, stop = set(), threading.Event()
    def watch():
        while not stop.is_set():
            files.update(p.name for p in temp.iterdir())
            time.sleep(0.001)
    eye = threading.Thread(target=watch)
    eye.start()
    rows = manifest(data / "mare.db", []).count("Restaurare Unu")
    stop.set()
    eye.join()
    return [rows, sorted(files)]

async def probe():
    if sys.argv[4] == "look":
        out["spill"] = spill()
    backup._manifest = look
    out["made"] = await bl.run_external() or "ok"
    backup.write_encrypted(data, None, sys.argv[3], temp / "backup.zip")
    out["left"] = extra() + bare(dest) + bare(temp)
    backup._db_snapshot = half
    out["failed"] = await bl.run_external()
    out["left_failed"] = extra() + bare(dest) + [p.name for p in dest.glob("*.tmp")]
    old = dest / "dentpilot-auto-20260101_1000.zip.db_snapshot"
    old.write_bytes(b"Restaurare Unu")
    async with bl._ext_lock:
        loop = asyncio.create_task(bl._loop())
        await asyncio.sleep(0.5)
        out["locked"] = old.exists()
    for _ in range(200):
        if not old.exists():
            break
        await asyncio.sleep(0.05)
    out["free"] = old.exists()
    loop.cancel()
    print(json.dumps(out))

async def main():
    await db.init([])
    try:
        await probe()
    finally:
        await db.close()

asyncio.run(main())
"""

_OURS = ("dentpilot-auto-20260101_1000.zip.db_snapshot", "dentpilot-auto-20260101_1000.zip.db_snapshot-journal",
         "dentpilot-auto-20260101_1000.zip.db_snapshot-wal", "dentpilot-auto-20260101_1000.zip.db_snapshot-shm",
         "dentpilot-auto-20260102_1000.db_snapshot", "dentpilot-auto-20260102_1000.zip.tmp")
_THEIRS = ("dentpilot-auto-20260101_1000.zip.db_snapshot.bak", "Copie dentpilot-auto-20260101_1000.zip.db_snapshot",
           "dentpilot-auto-20260101_1000 (1).zip.tmp", "dentpilot-auto-2026_1000.zip.tmp",
           "dentpilot-auto-20260101_1000.tmp", "dentpilot-auto-clinica.db_snapshot", "dentpilot-auto-20260101_1000.zip",
           "dentpilot-backup-20260101_1000.zip", "backup.db_snapshot", "raport.zip.tmp",
           "arhiva/dentpilot-auto-20260101_1000.zip.tmp", "dentpilot-auto-20260103_1000.zip.tmp/nota.txt")


def suite_bare_snapshot(res: Result) -> None:
    """Снимок без пароля живёт только в папке данных и не переживает ни сбоя, ни гибели программы."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_bare_"))
    dest = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_baredest_"))
    cfg = json.loads((FIXTURES / "clinic_test.json").read_text(encoding="utf-8"))
    (d / "clinic.json").write_text(json.dumps(
        {**cfg, "backup": {"folder": str(dest), "enabled": False}}, ensure_ascii=False), encoding="utf-8")
    try:
        with _env_server(d) as s:
            _seed(Client(s.url).login())
        p = _probe(_TRACE_CODE, d, str(d), str(dest), PW, "look")
        if not res.ok("якорь: проба дошла до конца", p.returncode == 0 and p.stdout.strip(),
                      f"код {p.returncode}: {p.stderr[-600:]}"):
            return
        got = json.loads(p.stdout.strip().splitlines()[-1])
        res.check("якорь: внешняя копия и ручной экспорт сделаны", (got["made"], len(got["seen"])), ("ok", 2))
        res.check("посреди копии имени пациента нет ни в папке назначения, ни у ручного архива",
                  [x[:2] for x in got["seen"]], [[[], []], [[], []]])
        res.check("снимок — в папке данных, и уборка не трогает тот, что в работе",
                  [x[2:] for x in got["seen"]], [[1, True], [1, True]])
        res.check("после копий открытого снимка нет", got["left"], [])
        res.check("опись большой картотеки не сортирует имена через файл в %TEMP%", got["spill"], [20000, []])
        res.check("сбой самого снимка следа не оставляет", (got["failed"], got["left_failed"]), ("disc plin", []))
        res.check("старт ждёт идущую копию, потом убирает", (got["locked"], got["free"]), (True, False))

        # -- программу погасили посреди копии; рядом — остатки прежних версий и чужие файлы --
        for f in dest.iterdir():
            f.unlink()
        p = _probe(_TRACE_CODE, d, str(d), str(dest), PW, "die")
        res.check("якорь: процесс погиб посреди копии, остатки есть",
                  (p.returncode, len(list((d / "backups").glob("*.db_snapshot"))), len(list(dest.iterdir()))), (9, 1, 1))
        res.ok("в папке назначения имени пациента нет и после гибели",
               not any(NAMES[0].encode() in f.read_bytes() for f in dest.iterdir()), f"{[f.name for f in dest.iterdir()]}")
        for n in (*_OURS, *_THEIRS):
            (dest / n).parent.mkdir(exist_ok=True)
            (dest / n).write_text(NAMES[0], encoding="utf-8")
        ours = lambda: sorted(n for n in _OURS if (dest / n).exists())     # noqa: E731
        with open(dest / _OURS[0], "rb") as busy, _env_server(d) as s:
            c = Client(s.url).login()
            _wait(lambda: ours() == [_OURS[0]] and not list((d / "backups").glob("*.db_snapshot")))
            res.check("старт убрал свои остатки, кроме занятого", ours(), [_OURS[0]])
            res.check("и снимок погибшего процесса", [f.name for f in (d / "backups").glob("export_*")], [])
            res.check("недописанный архив тоже", sorted(f.name for f in dest.glob("*.zip.tmp") if f.is_file()),
                      sorted(n for n in _THEIRS if n.endswith(".zip.tmp") and "/" not in n))
            res.check("чужое с похожими именами цело",
                      [n for n in _THEIRS if not (dest / n).is_file()], [])
            c.post_json("/api/settings/backup/auto", {"password": PW})
            res.check("занятый остаток копию не роняет",
                      c.post_json("/api/settings/backup/auto/run", {}).msg, "ok_bkp_run")
            busy.close()
            temp = s.tmp / "dp_backup_abcd1234" / "backup.db_snapshot"
            temp.parent.mkdir()
            temp.write_text(NAMES[0], encoding="utf-8")
            c.post_json("/api/settings/backup/auto/run", {})
            res.check("следующая копия убрала освободившийся", ours(), [])
            res.ok("и снимок ручного экспорта прежних версий в %TEMP%", not temp.exists(), "остался")
            res.check("чужое цело и после копий", [n for n in _THEIRS if not (dest / n).is_file()], [])

            # -- старый архив открыт другой программой: ротация его пропускает, копия удачна --
            for f in _ext(dest):
                if f.name not in _THEIRS:
                    f.unlink()
            old = [dest / f"dentpilot-auto-2025010{i}_1000.zip" for i in range(1, 9)]
            for f in old:
                f.write_bytes(b"PK")
            with open(old[0], "rb"):
                r = c.post_json("/api/settings/backup/auto/run", {})
                res.check("занятый старый архив — копия всё равно удачна", (r.msg, _auto(c)["ext_error"]), ("ok_bkp_run", ""))
                # 8 старых, чужой «dentpilot-auto-…zip» с тем же началом имени и новый: лишних три
                res.check("остальные лишние сняты, занятый ждёт", [f.name for f in old if f.exists()],
                          [f.name for f in old[:1] + old[3:]])
            c.post_json("/api/settings/backup/auto/run", {})
            res.ok("освободился — снят следующей копией", not old[0].exists(), "занятый остался навсегда")
    finally:
        _rmtree_settled(d)
        _rmtree_settled(dest)


_MOVED_CODE = """
import asyncio, json, os, pathlib, shutil, sys
from datetime import timedelta
from app import db, engine as eng
from app.core import backup_loop as bl

root = pathlib.Path(sys.argv[1])
os.environ[bl.PASS_KEY] = sys.argv[2]
conf = {"folder": "", "enabled": True}
eng.CONFIG = {**(eng.CONFIG or {}), "backup": conf}
out = {}
FILE = getattr(bl, "META_EXT_FILE", "backup_ext_file")

def zips(name):
    return sorted(p.name for p in (root / name).glob("dentpilot-auto-*.zip"))

def seen():
    st = bl.state()
    return [st["last"]["where"], st.get("ext_where"), bl.line(), bl.alert()]

async def choose(path):
    was, conf["folder"] = conf["folder"], str(path)
    if not hasattr(bl, "saved"):
        bl.wake()
        return None
    return await bl.saved(was)

async def settle():
    if hasattr(bl, "settle"):
        await getattr(bl, "settle")()

async def tick():
    bl._s["local_at"] = bl._now() - timedelta(hours=1)
    await bl.tick()

async def restart():
    bl._s.update({"ext_ok_at": None, "ext_dir": "", "ext_name": "", "ext_err": "", "ext_try_at": None})
    await bl.startup()

async def probe():
    a, b = root / "A", root / "B"
    await choose(a)
    await tick()
    out["a"] = [zips("A"), seen()]
    (a / zips("A")[0]).rename(a / "dentpilot-auto-20250101_1000.zip")
    out["to_b"] = [await choose(b), seen()]
    from app.modules.settings import system
    out["sys_moved"] = system.backup_state()["external"]
    await tick()
    out["b"] = [zips("B"), seen()]
    out["b_spelled"] = [await choose(str(b).upper().replace(os.sep, "/") + "/"), seen()]
    await tick()
    out["b_spelled_tick"] = zips("B")
    (root / "C").mkdir()
    for z in zips("B")[-1:]:
        shutil.copy(b / z, root / "C")
    out["c_same_archive"] = [await choose(root / "C"), seen()]
    await tick()
    out["c_tick"] = zips("C")
    out["back_a"] = [await choose(a), seen()]
    await tick()
    out["back_a_tick"] = [len(zips("A")), seen()]

    # -- запись прежней версии: папки в памяти нет --
    await db.set_meta(FILE, "")
    await restart()
    out["old_guess"] = seen()
    await settle()
    out["old_found"] = [seen(), bl._s["ext_name"] == zips("A")[-1]]
    (root / "D").mkdir()
    conf["folder"] = str(root / "D")
    await db.set_meta(FILE, "")
    await restart()
    await settle()
    out["old_empty"] = [bl._s["ext_ok_at"] is None, seen()]
    from app.core import notices
    out["bell"] = (notices._backup_bell(bl._now()) or {}).get("title")
    await tick()
    out["old_empty_tick"] = [len(zips("D")), seen()]
    (root / "E").mkdir()
    shutil.copy(a / zips("A")[0], root / "E" / "dentpilot-auto-20200101_1000.zip")
    conf["folder"] = str(root / "E")
    await db.set_meta(FILE, "")
    await restart()
    await settle()
    out["old_stale"] = [bl._s["ext_name"], bl.ext_stale()]

    # -- флешку вынули: запись остаётся, отказ своими словами, как прежде --
    conf["folder"] = str(root / "F")
    await db.set_meta(FILE, "")
    await db.set_meta(bl.META_EXT_OK, bl._iso(bl._now()))
    await restart()
    at = bl._s["ext_ok_at"]
    await settle()
    out["gone"] = [bl._s["ext_ok_at"] == at, seen()]
    bl._s["ext_ok_at"] = at - timedelta(days=2)
    await tick()
    out["gone_tick"] = bl._s["ext_err"].startswith("folderul nu există")
    out["gone_back"] = [await choose(a), bl._s["ext_err"], seen()[2:]]
    conf["folder"] = str(root / "F")
    await tick()
    failed = bool(bl._s["ext_err"])
    (root / "K").mkdir()
    await choose(root / "K")
    await tick()
    out["after_fail"] = [failed, len(zips("K"))]
    print(json.dumps(out))

async def main():
    await db.init([])
    try:
        await probe()
    finally:
        await db.close()

asyncio.run(main())
"""


def suite_moved(res: Result) -> None:
    """Папку копии сменили: «последняя копия» говорит, где она правда лежит, а цикл сразу делает новую."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_mv_"))
    root = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_mvdest_"))
    shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
    moved = _banner_text("bkp_moved")
    res.ok("текст строки — в MSG_BANNER (bkp_moved)", bool(moved), "кода нет в словаре")
    a, b = str(root / "A"), str(root / "B")
    for n in "AB":
        (root / n).mkdir()
    try:
        p = _probe(_MOVED_CODE, d, str(root), PW)
        if not res.ok("якорь: проба дошла до конца", p.returncode == 0 and p.stdout.strip(),
                      f"код {p.returncode}: {p.stderr[-600:]}"):
            return
        got = json.loads(p.stdout.strip().splitlines()[-1])
        res.ok("якорь: копия в первой папке, строки чистые",
               len(got["a"][0]) == 1 and got["a"][1] == [a, a, "", ""], repr(got["a"]))
        res.check("сменили папку: копия названа там, где лежит; строка — правда, баннера нет",
                  got["to_b"], [False, [a, a, moved, ""]])
        res.ok("Stare sistem — тоже", got["sys_moved"].endswith(f" în {a}"), got["sys_moved"])
        res.ok("цикл сделал её сразу, и строки чистые", len(got["b"][0]) == 1 and got["b"][1] == [b, b, "", ""],
               repr(got["b"]))
        spelled = str(root / "B").upper().replace(os.sep, "/") + "/"
        res.check("та же папка записана иначе — копия уже там, тревоги нет",
                  got["b_spelled"], [True, [spelled, spelled, "", ""]])
        res.check("и лишней копии не делается", got["b_spelled_tick"], got["b"][0])
        c = str(root / "C")
        res.check("папка с последним архивом (другая буква флешки) — копия там же",
                  got["c_same_archive"], [True, [c, c, "", ""]])
        res.check("и лишней копии нет", len(got["c_tick"]), 1)
        res.check("вернулись к прежней папке после копии в другой — сказано честно",
                  got["back_a"], [False, [c, c, moved, ""]])
        res.check("и копия в ней сделана сразу", got["back_a_tick"], [2, [a, a, "", ""]])
        res.check("запись прежней версии без папки: не пугать, папка — выбранная", got["old_guess"], [a, a, "", ""])
        res.check("архив в папке есть — копия признана своей", got["old_found"], [[a, a, "", ""], True])
        res.check("архива нет — записи нет, копия нужна", got["old_empty"][0], True)
        res.check("колокольчик не говорит «3 дня» о копии, которой не было",
                  got["bell"], "Copia de rezervă externă încă nu s-a făcut")
        dd = str(root / "D")
        res.check("и цикл её сделал", got["old_empty_tick"], [1, [dd, dd, "", ""]])
        res.check("архив прежних лет — дата по архиву, а не по записи",
                  got["old_stale"], ["dentpilot-auto-20200101_1000.zip", True])
        f = str(root / "F")
        res.check("флешку вынули: запись старой версии та же, тревоги нет", got["gone"], [True, [f, f, "", ""]])
        res.ok("копия на вынутую флешку отказывает своими словами", got["gone_tick"], "отказа нет")
        res.check("после отказа выбрали другую папку — копия сразу, без получаса ожидания", got["after_fail"], [True, 1])
        res.check("вернулись к папке с архивами: отказ о вынутой флешке снят", got["gone_back"][:2], [True, ""])

        # -- живые ответы: плашка, Stare sistem, справка --
        with _env_server(d) as s:
            c_ = Client(s.url).login()
            first, new_b = root / "G", root / "H"
            first.mkdir()
            new_b.mkdir()
            r = c_.post_json("/api/settings/backup/auto", {"folder": str(first), "password": PW})
            res.check("якорь: папка сохранена", r.msg, "ok_bkp_auto")
            res.ok("якорь: копия в ней легла", _wait(lambda: _auto(c_)["ext_where"] == str(first)))
            r = c_.post_json("/api/settings/backup/auto", {"folder": str(new_b)})
            where = _j(r)["data"]["auto"]["last"]["where"]
            res.ok("ответ на смену папки не приписывает ей копию, которой там нет",
                   r.msg == "ok_bkp_auto" and (where != str(new_b) or _ext(new_b)), f"{r.msg} {where!r}")
            res.ok("копия в новой папке легла сама", _wait(lambda: _ext(new_b)))
            _wait(lambda: _auto(c_)["last"]["where"] == str(new_b))
            r = c_.post_json("/api/settings/backup/auto", {"folder": str(new_b).lower()})
            res.check("та же папка иначе — плашка не обещает новой копии", r.msg, "ok_bkp_kept")
            sysm = json.loads(c_.get("/api/settings/system").body)["data"]
            res.ok("Stare sistem называет папку копии", sysm["backup"]["external"].endswith(f" în {str(new_b).lower()}"),
                   repr(sysm["backup"]))
            faq = json.loads(c_.get("/api/settings/faq").body)["data"]["items"]
            seg = next((it["answer"] for it in faq if "copii de rezervă" in it["question"]), "")
            res.ok("справка говорит, что после смены папки", "alegeți alt folder" in seg, "ответ о копиях молчит")
            res.ok("и что архивы прежнего компьютера удаляют рукой", "schimbați calculatorul" in seg, "молчит")
    finally:
        _rmtree_settled(d)
        _rmtree_settled(root)



# ---------- 5b. две программы пишут копии в одну папку ----------

_TWO_CODE = """
import asyncio, json, pathlib, sys, time
from datetime import datetime as _dt
from app import db, engine as eng
from app.core import backup, backup_loop as bl, license as lic

d, dest, at, pw, gate, mode = (pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), _dt.fromisoformat(sys.argv[3]),
                               sys.argv[4], sys.argv[5], sys.argv[6])
tag = getattr(bl, "tag", lambda: "")


class Fixed(_dt):
    @classmethod
    def now(cls, tz=None):
        return at.replace(tzinfo=tz)


bl.datetime = Fixed
if mode == "nodev":
    lic.device_id = lambda: ""
if gate:
    real = backup.write_encrypted

    def held(*a):
        n = real(*a)
        pathlib.Path(gate + ".in").write_text("1")
        while not pathlib.Path(gate).exists():
            time.sleep(0.05)
        return n
    backup.write_encrypted = held


async def main():
    await db.init([])
    try:
        if mode == "settle":
            eng.CONFIG = {**(eng.CONFIG or {}), "backup": {"folder": str(dest)}}
            await db.set_meta(bl.META_EXT_OK, "2030-01-01T00:00:00+00:00")
            await bl.startup()
            await bl.settle()
            print(json.dumps(["ok", bl._s["ext_name"], tag()]))
        elif mode == "nodev":
            print(json.dumps(["ok", "", tag()]))
        else:
            print(json.dumps(["ok", bl._write_external(d, dest, pw).name, tag()]))
    except Exception as e:
        print(json.dumps(["err", repr(e), tag()]))
    finally:
        await db.close()

asyncio.run(main())
"""


def suite_two_computers(res: Result) -> None:
    """Две программы пишут копии в одну папку: у каждой свои 7, чужие архивы и недописанное не трогаются."""
    import pyzipper

    root = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_two_"))
    dest = root / "dest"
    dest.mkdir()
    pcs = {}
    for who in ("A", "B"):
        pcs[who] = root / who
        pcs[who].mkdir()
        cfg = json.loads((FIXTURES / "clinic_test.json").read_text(encoding="utf-8"))
        cfg["name"] = f"Clinica {who}"
        (pcs[who] / "clinic.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    def args(who: str, at: datetime, gate: str, mode: str) -> tuple:
        return str(pcs[who]), str(dest), at.isoformat(), PW, gate, mode

    def answer(code: int, out: str, err: str) -> list:
        lines = out.strip().splitlines()
        return json.loads(lines[-1]) if code == 0 and lines else ["crash", err[-400:], ""]

    def copy(who: str, at: datetime, mode: str = "") -> list:
        p = _probe(_TWO_CODE, pcs[who], *args(who, at, "", mode))
        return answer(p.returncode, p.stdout, p.stderr)

    def whose(name: str) -> str:
        try:
            with pyzipper.AESZipFile(dest / name) as f:
                f.setpassword(PW.encode())
                return json.loads(f.read("clinic.json"))["name"]
        except Exception as e:                    # noqa: BLE001
            return repr(e)[:80]

    def tagged(t: str) -> list:
        return sorted(p.name for p in dest.iterdir() if re.fullmatch(rf"dentpilot-auto-[0-9]{{8}}_[0-9]{{4}}-{t}\.zip", p.name))

    try:
        t0 = datetime(2026, 12, 1, 9, 0)
        ra, rb = copy("A", t0), copy("B", t0)
        if not res.ok("якорь: обе копии легли", ra[0] == rb[0] == "ok", f"{ra} {rb}"):
            return
        ta, tb = ra[2], rb[2]
        res.ok("у каждого компьютера своя метка из четырёх знаков",
               ta != tb and all(re.fullmatch("[0-9a-f]{4}", t) for t in (ta, tb)), f"{ta!r} {tb!r}")
        res.check("одна минута — два архива, каждый со своей картотекой",
                  [ra[1] != rb[1], whose(ra[1]), whose(rb[1])], [True, "Clinica A", "Clinica B"])

        # -- в папке: по 9 старых у каждого, архивы прежних версий без метки, чужое, оборванное --
        for day in range(20, 29):
            for t in (ta, tb):
                (dest / f"dentpilot-auto-202611{day}_0900-{t}.zip").write_bytes(b"PK")
        legacy = [f"dentpilot-auto-2026100{day}_0900.zip" for day in range(1, 6)]
        third = next(t for t in ("0000", "0001", "0002") if t not in (ta, tb))
        theirs = [f"dentpilot-auto-20251201_0900-{third}.zip", f"dentpilot-auto-20261130_0900-{third}.zip.tmp",
                  "dentpilot-auto-vechi.zip", f"dentpilot-auto-20251201_0900-{ta}.zip.bak"]
        crashed, old_tmp = f"dentpilot-auto-20261130_0900-{ta}.zip.tmp", "dentpilot-auto-20261001_0800.zip.tmp"
        for n in (*legacy, *theirs, crashed, old_tmp):
            (dest / n).write_bytes(b"PK")

        rb2 = copy("B", t0 + timedelta(days=1))
        res.check("B держит свои 7, архивы без метки ушли вместе с его старыми",
                  [rb2[0], len(tagged(tb)), [n for n in legacy if (dest / n).exists()]], ["ok", 7, []])
        res.check("архивы A при этом целы", len(tagged(ta)), 10)
        res.check("оборванный архив A и чужое целы, оборванный без метки убран",
                  [(dest / crashed).exists(), [n for n in theirs if not (dest / n).exists()], (dest / old_tmp).exists()],
                  [True, [], False])

        # -- одна минута разом: A дописал архив и ещё не переименовал, B копирует --
        t2 = t0 + timedelta(days=2)
        gate = root / "gate"
        pa = subprocess.Popen([sys.executable, "-c", _TWO_CODE, *args("A", t2, str(gate), "")], cwd=BOT,
                              env=_probe_env(pcs["A"]), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8")
        try:
            _wait(lambda: pathlib.Path(f"{gate}.in").exists(), timeout=60)
            rb3 = copy("B", t2)
            unfinished = [p.name for p in dest.glob("*.zip.tmp") if p.name != f"dentpilot-auto-20261130_0900-{third}.zip.tmp"]
        finally:
            gate.write_text("go")
            out, err = pa.communicate(timeout=120)
        ra3 = answer(pa.returncode, out, err)
        res.check("B копирует, пока A дописывает архив той же минуты: недописанное A цело",
                  [rb3[0], unfinished], ["ok", [f"dentpilot-auto-{t2:%Y%m%d_%H%M}-{ta}.zip.tmp"]])
        res.check("A дописал: оба архива той минуты целы, каждый со своей картотекой",
                  [ra3[0], whose(ra3[1]), whose(rb3[1])], ["ok", "Clinica A", "Clinica B"])
        res.check("метка A та же от копии к копии", ra3[2], ta)
        res.check("A убрал свой оборванный и держит свои 7, B — свои 7",
                  [(dest / crashed).exists(), len(tagged(ta)), len(tagged(tb))], [False, 7, 7])

        # -- запись прежней версии без пути сверяется по своим архивам, не по чужому, который новее --
        rb4 = copy("B", t0 + timedelta(days=3))
        rs = copy("A", t0, "settle")
        res.check("«Ultima copie» у A — его новейший архив, а не более свежий архив B",
                  [rb4[0], rs[1]], ["ok", ra3[1]])

        # -- лицензия личность не завела: метка всё равно одна и та же --
        n1, n2 = copy("A", t0, "nodev"), copy("A", t0, "nodev")
        res.ok("без личности компьютера метка стабильна", n1[2] == n2[2] and re.fullmatch("[0-9a-f]{4}", n1[2] or ""),
               f"{n1} {n2}")
    finally:
        _rmtree_settled(root)

# ---------- 6. папки вне компьютера нет: строка директору ----------

def _banner_text(code: str) -> str:
    """Слова кода из `MSG_BANNER` — разбором исходника: импорт `core/messages` в
    процессе прогона потянул бы `db` с чужим DATABASE_URL."""
    tree = ast.parse((BOT / "app" / "core" / "messages.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "MSG_BANNER" for t in node.targets):
            for k, v in zip(node.value.keys, node.value.values):
                if isinstance(k, ast.Constant) and k.value == code:
                    return ast.literal_eval(v)[1]
    return ""


def suite_offsite(res: Result) -> None:
    """Нет папки вне компьютера — копии на одном диске с картотекой: строка экранов копий, баннера нет ни у кого."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_off_"))
    dest = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_odest_"))
    shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
    want = _banner_text("bkp_no_offsite")
    res.ok("текст строки — в MSG_BANNER (bkp_no_offsite)", bool(want), "кода нет в словаре")
    try:
        with _env_server(d, **NO_KEY) as s:
            boss = Client(s.url)
            boss.post("/admin/setup", pin1="1111", pin2="1111")
            for body in ({"uid": "d3", "name": "Dr. Activ Trei", "role": "medic", "doctor_id": "d3", "pin": "2222"},
                         {"uid": "ana", "name": "Ana R", "role": "receptie", "pin": "4444"}):
                boss.post_json("/api/settings/users", body)

            def login(pin):
                x = Client(s.url)
                x.post("/admin/login", password=pin, next="/admin")
                return x

            sysd = _j(boss.get("/api/settings/system"))["data"]["backup"]
            res.ok("без папки Stare sistem — тон warn и строка словами", sysd["tone"] == "warn"
                   and sysd["alert"] == want and sysd["external"] == "nealeasă", repr(sysd))
            res.check("экран копий — та же строка", _auto(boss)["alert"], want)
            for who, c in (("директор", boss), ("врач", login("2222")), ("регистратура", login("4444"))):
                res.ok(f"{who}: на главной баннера нет — это настройка, не авария",
                       not shell_signal(c.get("/admin").body, "backup")["shown"])
            for path in ("/admin/settings/system", "/admin/settings/backup"):
                res.ok(f"{path}: баннер каркаса строку экрана не дублирует",
                       not shell_signal(boss.get(path).body, "backup")["shown"])

            r = boss.post_json("/api/settings/backup/auto", {"folder": str(dest), "password": PW})
            res.check("папка выбрана", r.msg, "ok_bkp_auto")
            res.ok("первый архив сделан", _wait(lambda: _ext(dest)))
            sysd = _wait(lambda: (lambda b: b if b["tone"] == "ok" else None)(
                _j(boss.get("/api/settings/system"))["data"]["backup"]))
            res.ok("с папкой строка гаснет, Stare sistem — снова ok", bool(sysd) and not sysd["alert"],
                   repr(sysd))
            res.check("экран копий — строки нет", _auto(boss)["alert"], "")

            r = boss.post_json("/api/settings/backup/auto", {"folder": "", "password": ""})
            res.check("папку сняли", r.msg, "ok_bkp_off")
            sysd = _j(boss.get("/api/settings/system"))["data"]["backup"]
            res.ok("без папки строка вернулась", sysd["tone"] == "warn" and sysd["alert"] == want, repr(sysd))
            res.ok("и баннера на главной по-прежнему нет",
                   not shell_signal(boss.get("/admin").body, "backup")["shown"])
            r = boss.post_json("/api/settings/backup/auto", {"enabled": False})
            res.ok("выключенная суточная копия без папки строку не пишет",
                   r.msg == "ok_bkp_stop" and _auto(boss)["alert"] == "", r.msg)
    finally:
        _rmtree_settled(d)
        _rmtree_settled(dest)


# ---------- 7. локальные копии — по дням, под поддельными часами ----------

def suite_rotation_days(res: Result) -> None:
    """Локальные копии — новейшая каждого из `KEEP_DAYS` дней и `KEEP_RECENT` новейших; копию делает цикл под часами."""
    days, recent = autobackup.KEEP_DAYS, autobackup.KEEP_RECENT
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_rot_"))
    shutil.copy(FIXTURES / "clinic_test.json", d / "clinic.json")
    # полдень — чтобы день по Кишинёву и по часам машины (CI — UTC) совпал; двое суток вперёд — чтобы
    # mtime подложенных файлов был позади часов больше суток и цикл сделал копию сразу
    start = datetime.combine(clinic_today() + timedelta(days=2), dtime(12, 0), tzinfo=TZ)
    day0 = start.date()

    def nm(day, hms):
        return f"dental_{day:%Y%m%d}_{hms}_1.db"

    def names():
        return {p.name for p in _local(d)}

    bdir = d / "backups"
    bdir.mkdir()
    # по ОДНОЙ копии за days+1 прошлых дней и пять запусков сегодня утром:
    # старая ротация «14 новейших» оставила бы сегодняшние и 8 прошлых дней
    for k in range(1, days + 2):
        (bdir / nm(day0 - timedelta(days=k), "100000")).write_bytes(b"vechi")
    for i in range(5):
        (bdir / nm(day0, f"08000{i}")).write_bytes(b"vechi")
    (bdir / "dental_manual.db").write_bytes(b"pus de mana")
    noon = f"dental_{day0:%Y%m%d}_1"          # копия цикла — после полудня
    try:
        with Clock(start) as clock:
            with _env_server(d) as s:
                Client(s.url).login()
                # прошлые дни окна (days-1) + три новейших + чужое имя
                got = _wait(lambda: any(n.startswith(noon) for n in names())
                            and len(names()) == days - 1 + recent + 1, timeout=30)
                now = names()
                res.ok("цикл сделал копию дня по часам программы", bool(got), f"{sorted(now)}")
                res.ok("единственная копия каждого из прошлых дней окна цела",
                       all(nm(day0 - timedelta(days=k), "100000") in now for k in range(1, days)),
                       f"{sorted(now)}")
                res.ok("дни старше окна ушли",
                       not any(nm(day0 - timedelta(days=k), "100000") in now for k in (days, days + 1)),
                       f"{sorted(now)}")
                res.ok("сегодня — новейшие запуски, утренние старше ушли",
                       {nm(day0, "080003"), nm(day0, "080004")} <= now
                       and not {nm(day0, f"08000{i}") for i in range(3)} & now, f"{sorted(now)}")
                res.ok("чужое имя по маске ротация не трогает", "dental_manual.db" in now)
                mine = next((n for n in now if n.startswith(noon)), "")

                # назавтра: окно сдвигается на день, вчерашний день держит одну копию
                clock.set(start + timedelta(hours=25))
                tomorrow = f"dental_{day0 + timedelta(days=1):%Y%m%d}_"
                gone = nm(day0 - timedelta(days=days - 1), "100000")
                got = _wait(lambda: any(n.startswith(tomorrow) for n in names()) and gone not in names(),
                            timeout=30)
                now = names()
                res.ok("назавтра — новая копия, окно сдвинулось на день", bool(got), f"{sorted(now)}")
                res.ok("следующий за ушедшим день цел",
                       nm(day0 - timedelta(days=days - 2), "100000") in now, f"{sorted(now)}")
                res.check("вчера — новейшая копия дня и одна из трёх новейших",
                          sorted(n for n in now if n.startswith(f"dental_{day0:%Y%m%d}_")),
                          sorted([nm(day0, "080004"), mine]))
    finally:
        _rmtree_settled(d)


def suite_available(res: Result) -> None:
    """`backup.available()` — «нет», а не исключение, когда pycryptodome не нашёл `.pyd`: плитка клала хаб пятисотой."""
    from app.core import backup

    real = backup._load
    try:
        res.ok("с pyzipper — доступно", backup.available(), "pyzipper в .venv-desktop нет")

        def no_pyd():
            raise OSError("Cannot load native module 'Cryptodome.Hash._SHA1'")
        backup._load = no_pyd
        res.check("битый .pyd — «недоступно», а не исключение", backup.available(), False)

        def no_module():
            raise ImportError("No module named 'pyzipper'")
        backup._load = no_module
        res.check("нет модуля — «недоступно»", backup.available(), False)
    finally:
        backup._load = real


# ---------- 8. DPAPI отказал ----------

# Одна копия дерева на обе ветки: «есть ли DPAPI» решает переменная стенда.
_NO_DPAPI = '''

def available() -> bool:
    import os
    return os.environ.get("DP_TEST_DPAPI") != "absent"


def protect(text):
    return None
'''


def suite_dpapi_refused(res: Result) -> None:
    """Отказ DPAPI на Windows — `bad_env` и ничего в dental.env; без DPAPI вовсе — пароль как есть."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_dpapi_"))
    dest = pathlib.Path(tempfile.mkdtemp(prefix="dp_bk_dest_"))
    try:
        bot = work / "bot"
        shutil.copytree(BOT, bot, ignore=shutil.ignore_patterns("__pycache__"), copy_function=link_or_copy)
        f = bot / "app" / "dpapi.py"
        rewrite_copy(f, f.read_text(encoding="utf-8") + _NO_DPAPI)
        for mode in ("refused", "absent"):
            d = work / mode
            d.mkdir()
            env_path = d / "dental.env"
            env_path.write_text("# Parola jurnalului /admin (gol = deschis):\nADMIN_KEY=\n", encoding="utf-8")
            with Server(dir_=d, bot=bot, env={"DENTART_ENV_FILE": str(env_path), "DP_TEST_DPAPI": mode}) as s:
                c = Client(s.url).login()
                r = c.post_json("/api/settings/backup/auto", {"folder": str(dest), "password": PW})
                auto = _auto(c)
            env_text = env_path.read_text(encoding="utf-8")
            if mode == "refused":
                res.check("DPAPI отказал — bad_env, а не «сохранено»", r.msg, "bad_env")
                res.ok("DPAPI отказал — пароля в dental.env нет, прочие строки целы",
                       PW not in env_text and "DENTART_BACKUP_PASS" not in env_text and "ADMIN_KEY=" in env_text,
                       env_text[:200])
                res.ok("DPAPI отказал — ни пароль, ни папка не запомнились",
                       not auto["has_pass"] and not auto["folder"], repr(auto))
            else:
                res.check("без DPAPI (не Windows) — сохранено", r.msg, "ok_bkp_auto")
                res.ok("без DPAPI пароль лежит как есть", f"DENTART_BACKUP_PASS={PW}" in env_text, env_text[:200])
    finally:
        _rmtree_settled(work)
        _rmtree_settled(dest)
