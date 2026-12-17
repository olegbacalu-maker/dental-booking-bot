"""Зашифрованный AES-ZIP всей клиники — то, что уезжает с машины; открывается 7-Zip'ом без DentPilot."""
from __future__ import annotations

import logging
import os
import pathlib
import re
import secrets
import sqlite3
import tempfile
from contextlib import contextmanager
from datetime import datetime

from .. import paths

log = logging.getLogger("backup")

MIN_PASS = 10   # 4–8 цифр PIN здесь не годятся: архив уезжает с машины,
                # то есть попадает ровно туда, где офлайн-перебор возможен


def _load() -> None:
    """Шов для проверок: сам импорт."""
    import pyzipper  # noqa: F401


def available() -> bool:
    """Есть ли чем шифровать (pyzipper — только в настольном); OSError тоже: битый `.pyd` клал бы настройки 500."""
    try:
        _load()
        return True
    except (ImportError, OSError) as e:
        log.warning("pyzipper недоступен: %r", e)
        return False


_SIDES = ("", "-journal", "-wal", "-shm")       # сам файл базы и то, что SQLite кладёт рядом
_SNAP = re.compile(r"(export_[0-9]+_[0-9a-f]{8}\.db_snapshot)(-journal|-wal|-shm)?")
_live: set[str] = set()                         # снимки, которые этот процесс пишет прямо сейчас


def drop(path: pathlib.Path) -> None:
    """Удалить файл; занятый — в лог и оставить до следующего раза: из-за уборки копия не отказывает."""
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        log.warning("backup: %s stays: %r", path.name, e)


@contextmanager
def _snapshot(data_dir: pathlib.Path):
    """Имя открытого снимка базы на время одного архива."""
    # снимок — вся картотека без пароля: рядом с местными копиями, а не у архива — та папка уходит
    # в облако и на флешку; имя не по маске местных копий, чтобы его не предложило восстановление
    snap = data_dir / "backups" / f"export_{os.getpid()}_{secrets.token_hex(4)}.db_snapshot"
    _live.add(snap.name)
    try:
        yield snap
    finally:
        for tail in _SIDES:
            drop(snap.with_name(snap.name + tail))
        _live.discard(snap.name)


def sweep(data_dir: pathlib.Path) -> None:
    """Снимки, пережившие свой процесс: в папке данных и там, где их клали прежние версии, — в %TEMP%."""
    bdir = data_dir / "backups"
    try:
        left = [p for p in (bdir.iterdir() if bdir.is_dir() else ())
                if (m := _SNAP.fullmatch(p.name)) and m[1] not in _live]
        left += pathlib.Path(tempfile.gettempdir()).glob("dp_backup_*/backup.db_snapshot*")
    except OSError as e:
        log.warning("backup: sweep: %r", e)
        return
    for p in left:
        drop(p)


def _db_snapshot(src: pathlib.Path, dst: pathlib.Path) -> None:
    """Снимок базы backup API, не copyfile (у живой WAL); зашифрованная ложится открытой — архив заперт паролем."""
    from . import dbkey

    if not dbkey.enabled():
        a = sqlite3.connect(str(src))
        b = sqlite3.connect(str(dst))
        try:
            with b:
                a.backup(b)
        finally:
            a.close()
            b.close()
        return

    key = dbkey.load()
    if key is None:
        # ключ есть, но не читается — молча сделать пустой архив нельзя:
        # клиника узнала бы об этом в день, когда архив понадобился
        raise RuntimeError("cheia bazei de date nu poate fi citită — "
                           "copia de rezervă nu a fost creată")
    import sqlcipher3.dbapi2 as sqlcipher
    con = sqlcipher.connect(str(src))
    try:
        con.execute(f"PRAGMA key = {dbkey.pragma_value(key)}")
        # KEY '' = приёмник без шифрования; sqlcipher_export переписывает в него
        # всю базу постранично — это штатный способ снять шифр, а не backup(),
        # который между разными состояниями шифрования не определён
        con.execute("ATTACH DATABASE ? AS plain KEY ''", (str(dst),))
        con.execute("SELECT sqlcipher_export('plain')")
        con.execute("DETACH DATABASE plain")
    finally:
        con.close()


def _logo_files() -> list[tuple[pathlib.Path, str]]:
    """Логотип — единственный файл профиля вне `data/`: папку знает `theme`, файл ищется на диске, не в профиле."""
    from . import theme

    d = theme.logo_dir()
    out = []
    for name in sorted(theme.LOGO_NAMES.values()):
        if (p := d / name).is_file():
            out.append((p, name))
    return out


def write_encrypted(data_dir: pathlib.Path, clinic_json: pathlib.Path | None,
                    password: str, dest: pathlib.Path) -> int:
    """Собрать архив клиники по белому списку (обход каталога — один, `data/files/`); вернуть число файлов."""
    with _snapshot(data_dir) as snap:
        return _pack(data_dir, clinic_json, password, dest, snap)


def _pack(data_dir: pathlib.Path, clinic_json: pathlib.Path | None, password: str,
          dest: pathlib.Path, snap: pathlib.Path) -> int:
    import pyzipper

    files: list[tuple[pathlib.Path, str]] = []
    db_file = data_dir / "dental.db"
    if db_file.exists():
        snap.parent.mkdir(exist_ok=True)
        _db_snapshot(db_file, snap)
        files.append((snap, "data/dental.db"))
    if clinic_json and clinic_json.exists():
        files.append((clinic_json, "clinic.json"))
        files += _logo_files()
    auth = data_dir / "auth.json"
    if auth.exists():                     # хеши PIN, не сам PIN — можно
        files.append((auth, "data/auth.json"))
    # квитанции акцепта условий (license.receipts): бумага клиники к договору — поимённо
    # по маске, из папки рядом с clinic.json; секретов в них нет (версия, имя, дата, id акта)
    cdir = paths.contract_dir(clinic_json.parent) if clinic_json else None
    if cdir is not None and cdir.is_dir():
        for f in sorted(cdir.glob("acceptare-*.json")):
            if f.is_file():
                files.append((f, f"contract/{f.name}"))
    fdir = data_dir / "files"
    if fdir.is_dir():
        for f in sorted(fdir.rglob("*")):
            if f.is_file() and not f.name.endswith(".thumb.jpg"):
                files.append((f, f"data/files/{f.relative_to(fdir).as_posix()}"))

    # два захода: CITESTE-MA.txt — без шифра (Проводник не умеет WinZip-AES, запертая инструкция
    # не существует), а AESZipFile с WZ_AES требует пароль на каждую запись
    with pyzipper.AESZipFile(dest, "w",
                             compression=pyzipper.ZIP_DEFLATED) as z:
        z.writestr("CITESTE-MA.txt", _readme())
    with pyzipper.AESZipFile(dest, "a", compression=pyzipper.ZIP_DEFLATED,
                             encryption=pyzipper.WZ_AES) as z:
        z.setpassword(password.encode("utf-8"))
        # опись — в ШИФРОВАННУЮ часть: в ней имена пациентов
        z.writestr("CONTINUT.txt", _manifest(snap, files))
        for src, arc in files:
            z.write(src, arc)
    return len(files)


def _manifest(snap: pathlib.Path, files: list[tuple[pathlib.Path, str]]) -> str:
    """Опись архива человеческим языком: бэкапу, который не проверить глазами, не верят; её ошибка архив не валит."""
    from . import theme

    logo_arcs = set(theme.LOGO_NAMES.values())
    arc_by_name = {src.name: arc for src, arc in files}
    pat, appt, docs, rows = "?", "?", "?", []
    if snap.exists():
        try:
            c = sqlite3.connect(str(snap))
            try:
                # сортировка большой картотеки иначе пишет имена пациентов открытым файлом в %TEMP%
                c.execute("PRAGMA temp_store = MEMORY")
                pat = c.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
                appt = c.execute("SELECT COUNT(*) FROM appointments").fetchone()[0]
                docs = c.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
                rows = c.execute(
                    """SELECT d.stored_path, d.filename, COALESCE(p.name, '')
                       FROM documents d LEFT JOIN patients p ON p.id = d.patient_id
                       ORDER BY d.patient_id, d.id""").fetchall()
            finally:
                c.close()
        except sqlite3.Error:
            pass
    lines = [
        "CE CONTINE ACEASTA ARHIVA",
        "=========================",
        "",
        f"Pacienti: {pat} · Programari: {appt} · Documente: {docs}",
        "",
        "data/dental.db - TOATA evidenta clinicii: pacientii cu fisele lor,",
        "    programarile, planurile de tratament, istoricul. Fisierul se",
        "    citeste DOAR prin programul DentPilot (restaurarea - in",
        "    CITESTE-MA.txt). Numele pacientilor sunt inauntru, nu in numele",
        "    fisierelor.",
        "clinic.json - profilul clinicii: medici, servicii, program de lucru.",
    ]
    # логотип называем ТОЛЬКО когда он правда внутри: опись отвечает на вопрос
    # «мои данные тут?», и строка про файл, которого в архиве нет, отвечает на
    # него ложью — а это хуже молчания
    for _, arc in files:
        if arc in logo_arcs:
            lines.append(f"{arc} - logo-ul clinicii (apare pe documentele")
            lines.append("    tiparite - 043/e, acord - si la intrare).")
    lines += [
        "data/auth.json - PIN-ul jurnalului (pastrat ca hash).",
        "data/files/doctors/ - fotografiile medicilor.",
        "data/files/<nr>/ - documentele pacientilor. Numele de pe disc sunt",
        "    tehnice (asa le leaga baza de date); corespondenta reala:",
        "",
    ]
    for stored, fname, pname in rows:
        arc = arc_by_name.get(pathlib.PurePath(stored).name)
        who = f" ({pname})" if pname else ""
        mark = "" if arc else "  [!] lipseste pe disc"
        lines.append(f"  {arc or '—':42} <- {fname}{who}{mark}")
    if not rows:
        lines.append("  — nu exista documente incarcate —")
    lines += [
        "",
        "Pentru o copie LIZIBILA a unui singur pacient (HTML + documentele",
        "lui cu nume reale) folositi butonul «Descarca datele pacientului»",
        "din fisa pacientului, in program.",
        "",
    ]
    return "\r\n".join(lines)


def _readme() -> str:
    """Инструкция восстановления — единственный файл архива без шифра; три правила текста — `settings.md` карты."""
    # Путь спрашиваем у того же делегата, что и экран «Stare sistem»
    # (`layout.data_folder`): второй вычислитель папки — ровно тот класс
    # ошибки, который там и описан.
    root = paths.data_root()
    where = ("\r\n"
             "  Pe calculatorul de unde s-a luat aceasta copie, folderul cu\r\n"
             "  date era:\r\n"
             "    " + str(root) + "\r\n") if root is not None else ""
    return (
        "COPIE DE REZERVA DENTPILOT (criptata AES-256)\r\n"
        "=============================================\r\n\r\n"
        "ACEST fisier se deschide fara parola - restul fisierelor sunt criptate.\r\n\r\n"
        "IMPORTANT: Windows (Explorer) NU poate extrage aceasta arhiva -\r\n"
        "va afisa o eroare. Folositi un program gratuit:\r\n"
        "  * 7-Zip  (www.7-zip.org)  - click dreapta -> 7-Zip -> Extract...\r\n"
        "  * WinRAR - click dreapta -> Extract...\r\n"
        "La extragere introduceti parola arhivei: cea aleasa la export sau,\r\n"
        "pentru copiile zilnice din folderul ales, parola copiei din folder.\r\n"
        "Parola nu poate fi recuperata de nimeni - fara ea datele nu pot fi\r\n"
        "citite.\r\n\r\n"
        "Ce este inauntru - vezi CONTINUT.txt dupa dezarhivare: cati pacienti,\r\n"
        "cate programari si care fisier tehnic este care document real.\r\n\r\n"
        "CEL MAI SIMPLU - din program: instalati DentPilot si porniti-l.\r\n"
        "Programul cere intai un PIN (puneti unul provizoriu) si activarea,\r\n"
        "cu codul primit pe e-mailul clinicii. Apoi Setari > Copie de rezerva\r\n"
        "> Restaurare din copie: scrieti calea acestei arhive si parola si\r\n"
        "apasati \"Verifica copia\". Programul arata cati pacienti contine\r\n"
        "copia; dupa \"Restaureaza la urmatoarea pornire\" inchideti programul\r\n"
        "si porniti-l din nou - totul revine la loc, inclusiv legaturile catre\r\n"
        "documentele pacientilor si criptarea evidentei, daca este activata.\r\n"
        "La intrare folositi PIN-urile vechi, cele din copie. Pasii de mai jos\r\n"
        "sunt pentru cazul in care programul nu poate fi instalat si arhiva\r\n"
        "se desface cu 7-Zip.\r\n\r\n"
        "Restaurare manuala pe un calculator nou:\r\n\r\n"
        "  FOLDERUL CU DATE - acolo se restaureaza totul.\r\n"
        "  ATENTIE: NU este folderul in care se instaleaza DentPilot.exe.\r\n"
        "  Datele clinicii stau separat de program, de obicei in\r\n"
        "  C:\\ProgramData\\DentPilot.\r\n"
        "  Calea exacta o arata programul DE PE CALCULATORUL NOU:\r\n"
        "  Setari > Stare sistem, randul \"Folderul cu date\". Verificati\r\n"
        "  acolo, nu ghiciti: dezarhivata in alt folder, arhiva nu ajunge la\r\n"
        "  program - el porneste cu evidenta goala, ca si cum copia ar fi\r\n"
        "  fost goala, si nu apare nicio eroare.\r\n"
        + where +
        "  Mai jos, \"folderul cu date\" inseamna acest folder.\r\n\r\n"
        "  1. Instalati DentPilot si porniti-l o data (se creeaza folderul).\r\n"
        "  2. Inchideti programul.\r\n"
        "  3. In folderul cu date STERGETI fisierele data\\dental.db-wal si\r\n"
        "     data\\dental.db-shm, daca exista. ACEST PAS NU SE SARE: ele\r\n"
        "     apartin bazei create la pasul 1, iar daca raman, Windows le\r\n"
        "     aplica peste baza restaurata si evidenta revine goala - fara\r\n"
        "     nicio eroare, ca si cum arhiva ar fi fost goala.\r\n"
        "  4. Dezarhivati TOT continutul arhivei PESTE folderul cu date,\r\n"
        "     pastrand structura din arhiva: folderul data\\ din arhiva se\r\n"
        "     suprapune peste data\\, iar celelalte fisiere ajung direct in\r\n"
        "     folderul cu date, unul langa altul.\r\n"
        "  5. DACA exista fisierul data\\db.key (criptarea evidentei era\r\n"
        "     activata pe acest calculator) - STERGETI data\\db.key. Baza din\r\n"
        "     arhiva NU este criptata, iar cu cheia ramasa pe loc programul ar\r\n"
        "     deschide-o ca pe una criptata si ar da eroare la pornire\r\n"
        "     (\"file is not a database\"). Dupa restaurare criptarea se\r\n"
        "     activeaza din nou din Setari - Criptarea evidentei. Este singura\r\n"
        "     situatie in care acest fisier se sterge.\r\n"
        "  6. Porniti programul - pacientii si programarile sunt la loc.\r\n"
        "     ATENTIE: documentele pacientilor sunt legate in baza de date prin\r\n"
        "     calea de pe calculatorul vechi. Daca folderul cu date de aici este\r\n"
        "     altul, fisele vor arata \"lipseste pe disc\" desi fisierele sunt in\r\n"
        "     data\\files - calea se reface doar prin restaurarea din program\r\n"
        "     (butonul de mai sus), nu prin dezarhivare.\r\n"
        "  7. In Setari porniti din nou parola copiei din folder (Copie de\r\n"
        "     rezerva) si accesul din retea, daca il folositi: ele tin de\r\n"
        "     calculator si nu se copiaza intre calculatoare, din motive de\r\n"
        "     securitate.\r\n\r\n"
        "ACELASI PAS 3 se aplica si cand copiati o singura copie zilnica din\r\n"
        "data\\backups peste data\\dental.db: stergeti intai -wal si -shm.\r\n"
        "(Pasul 5 NU se aplica la copiile zilnice: ele sunt criptate cu aceeasi\r\n"
        "cheie ca baza, deci db.key ramane pe loc.)\r\n\r\n"
        "Arhiva contine date despre sanatate. Pastrati-o intr-un loc sigur.\r\n")


def archive_name() -> str:
    return f"dentpilot-backup-{datetime.now().strftime('%Y%m%d_%H%M')}.zip"
