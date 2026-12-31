"""Документы поставщика в кабинете (договор, DPA, декларация 195) и экземпляр, подписанный клиникой."""
# один PDF на версию текста, подписанный поставщиком вне системы: клиника в нём не названа, акцепт доказывает
# акт (terms.py); подпись клиники на её экземпляре сервер не проверяет — это документ сторон
from __future__ import annotations

import hashlib
import logging
import pathlib
import re
import sqlite3
from datetime import datetime, timezone

from . import config, db, sms

log = logging.getLogger("cloud.contracts")

MAX_BYTES = 10 * 1024 * 1024
CONTRACT, DPA, DECLARATION, COPIE = "contract", "dpa", "declaratie", "copie"
# документы раздела по порядку показа; env — имя переменной, по которой находится файл (значение
# читается из config при каждом запросе — тесты и поставщик меняют его без перезапуска)
DOCS = {
    CONTRACT: {"title": "Contract de licență DentPilot", "env": "CONTRACT", "file": "Contract-licenta-DentPilot",
               "what": "condițiile de utilizare a programului, semnat de furnizor"},
    DPA: {"title": "Acord de prelucrare a datelor", "env": "DPA", "file": "Acord-prelucrare-date-DentPilot",
          "what": "ce date ajung la furnizor și în ce scop (Legea 195/2024), semnat de furnizor"},
    DECLARATION: {"title": "Declarația furnizorului (Legea 195/2024)", "env": "DECLARATION",
                  "file": "Declaratie-furnizor-DentPilot-Legea-195",
                  "what": "unde stau fișele pacienților și ce ajunge la furnizor, semnată de furnizor"},
    COPIE: {"title": "Acord privind copia pe server", "env": "ACORD_COPIE", "file": "Acord-copie-server-DentPilot",
            "what": "pentru programările și fișele pe telefonul echipei: ce stă pe server, cum este criptat și când se "
                    "șterge, semnat de furnizor"},
}
UPLOAD_DOCS = (CONTRACT, DPA, COPIE)        # что клиника может загрузить со своей подписью
# вид даты в имени файла и какие группы в нём — год, месяц, день
_DATE = ((re.compile(r"(20\d{2})-(\d{2})-(\d{2})"), (1, 2, 3)), (re.compile(r"(20\d{2})(\d{2})(\d{2})"), (1, 2, 3)),
         (re.compile(r"(\d{2})\.(\d{2})\.(20\d{2})"), (3, 2, 1)))


# ---------- документы поставщика ----------


def path(doc: str) -> pathlib.Path | None:
    raw = getattr(config, DOCS[doc]["env"], "") if doc in DOCS else ""
    return pathlib.Path(raw) if raw else None


def version(doc: str) -> str:
    """Версия словами клиники: dd.mm.yyyy из имени файла (`2026-10-29`, `29.10.2026`, `20261029`) или его изменения."""
    return version_of(path(doc))


def _dated(name: str) -> tuple[str, re.Pattern] | None:
    """Дата в имени файла: (ГГГГ-ММ-ДД, образец того же имени с любой датой) или None."""
    for rx, ymd in _DATE:
        if m := rx.search(name):
            return "-".join(m.group(*ymd)), re.compile(re.escape(name[:m.start()]) + rx.pattern + re.escape(name[m.end():]))
    return None


def _ro(day: str) -> str:
    """ГГГГ-ММ-ДД → дд.мм.гггг."""
    return ".".join(reversed(day.split("-")))


def version_of(p: pathlib.Path | None) -> str:
    if p is None:
        return ""
    if hit := _dated(p.name):
        return _ro(hit[0])
    try:
        at = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
    except OSError:
        return ""
    return sms.local(at).strftime("%d.%m.%Y")


def _before(doc: str) -> dict[str, pathlib.Path]:
    """Соседи нынешнего файла с тем же именем и более ранней датой: {ГГГГ-ММ-ДД: файл}, новые сверху."""
    p = path(doc)
    hit = _dated(p.name) if p else None
    if hit is None:
        return {}
    now, same = hit
    try:
        old = [(_dated(f.name)[0], f) for f in p.parent.iterdir() if same.fullmatch(f.name)]
    except OSError as e:
        log.warning("папка документа %s не прочитана: %r", doc, e)
        return {}
    return {day: f for day, f in sorted(old, reverse=True) if day < now}


def _opens(p: pathlib.Path) -> bool:
    try:
        with p.open("rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


def previous(doc: str) -> list[tuple[str, str]]:
    """Прежние версии, которые откроются: (ключ адреса ГГГГ-ММ-ДД, дд.мм.гггг), новые сверху."""
    return [(day, _ro(day)) for day, f in _before(doc).items() if _opens(f)]


def provider_pdf(doc: str, day: str = "") -> bytes | None:
    """Подписанный поставщиком PDF или None (не настроен, не читается, не PDF); `day` — ключ прежней версии."""
    # в папке лежат и база, и бумаги клиник: `day` ищется в списке найденного и в путь не попадает
    p = _before(doc).get(day) if day else path(doc)
    if p is None:
        return None
    try:
        data = p.read_bytes()
    except OSError as e:
        log.warning("документ %s (%s) не прочитан: %r", doc, p, e)
        return None
    if not data.startswith(b"%PDF-"):
        log.warning("документ %s (%s) — не PDF", doc, p)
        return None
    return data


def filename(doc: str, day: str = "") -> str:
    """Имя для «Сохранить как» — без диакритики, с версией."""
    v = (_ro(day) if day else version(doc)).replace(".", "-")
    return f"{DOCS[doc]['file']}{('-' + v) if v else ''}.pdf"


def status(doc: str) -> dict:
    """Строка раздела: {key, title, what, version, ok, filename}; ok — файл есть и это PDF."""
    return {"key": doc, "title": DOCS[doc]["title"], "what": DOCS[doc]["what"], "version": version(doc),
            "ok": provider_pdf(doc) is not None, "filename": filename(doc)}


def statuses(copie: bool = False) -> list[dict]:
    """Строки раздела с прежними версиями; `copie` — показывать ли приложение о копии: пока телефоны закрыты, о нём ни слова."""
    return [{**status(d), "previous": previous(d)} for d in DOCS if copie or d != COPIE]


def check_lines() -> list[tuple[bool, str]]:
    """Для `tools check`: (всё ли в порядке, строка) по договору и соглашению — как у декларации; прежние версии — у всех."""
    out = []
    for doc in UPLOAD_DOCS:
        var = "DP_" + DOCS[doc]["env"]
        p = path(doc)
        if p is None:
            out.append((False, f"{var} пуст: в кабинете «{DOCS[doc]['title']}» показан как ещё не выложенный"))
        elif provider_pdf(doc) is None:
            out.append((False, f"{var}={p}: файла нет или это не PDF — в кабинете документ ещё не выложен"))
        else:
            out.append((True, f"{DOCS[doc]['title']} {version(doc)}: {p} — в кабинете клиник"))
    for doc in DOCS:
        p, title = path(doc), DOCS[doc]["title"]
        if p is None:
            continue
        if _dated(p.name) is None:
            out.append((False, f"DP_{DOCS[doc]['env']}={p}: в имени нет даты — прежние версии «{title}» кабинет не покажет"))
        out.append((True, f"{title}, прежние версии: {', '.join(v for _, v in previous(doc)) or 'нет'}"))
        out += [(False, f"{title}, прежняя версия {f}: не читается или не PDF — в кабинете её нет")
                for f in _before(doc).values() if not _opens(f)]
    return out


# ---------- экземпляр клиники ----------


# экземпляры — файлами, не в базе: подписанный КЭП PDF весит мегабайты, а копия базы — килобайты; папку увозит
# deploy/pull-backups.ps1 вместе с базой, строки clinic_contracts не удаляются — это бумага клиники
def folder() -> pathlib.Path:
    """Папка экземпляров клиник — рядом с базой (/srv/dentpilot/data/contracts на боевом)."""
    return config.DB_PATH.parent / "contracts"


def folder_ok() -> str:
    """'' — папка есть и пишется; иначе почему нет (для `tools check`)."""
    try:
        folder().mkdir(parents=True, exist_ok=True)
        probe = folder() / ".dp_write_probe"
        probe.write_bytes(b"1")
        probe.unlink()
        return ""
    except OSError as e:
        return repr(e)


def is_pdf(body: bytes) -> bool:
    """PDF по сигнатуре, не по имени (спецификация разрешает мусор до неё в первом КБ)."""
    return b"%PDF-" in body[:1024]


def file_path(row: sqlite3.Row) -> pathlib.Path:
    return folder() / row["clinic_id"] / row["file"]


def attach(con: sqlite3.Connection, clinic_id: str, doc: str, body: bytes, who: str) -> str:
    """Экземпляр, подписанный клиникой → строка clinic_contracts и файл. '' или код отказа
    (doc_kind, doc_empty, doc_big, doc_pdf). Повтор — новая строка, прежняя остаётся."""
    if doc not in UPLOAD_DOCS:
        return "doc_kind"
    if not body:
        return "doc_empty"
    if len(body) > MAX_BYTES:
        return "doc_big"
    if not is_pdf(body):
        return "doc_pdf"
    now = db.now_iso()
    ver = version(doc)
    cur = con.execute("INSERT INTO clinic_contracts(clinic_id, doc, version, file, sha256, size, uploaded_at, who) "
                      "VALUES(?,?,?,?,?,?,?,?)",
                      (clinic_id, doc, ver, "", hashlib.sha256(body).hexdigest(), len(body), now, who[:120]))
    name = f"{cur.lastrowid}.pdf"
    con.execute("UPDATE clinic_contracts SET file=? WHERE id=?", (name, cur.lastrowid))
    p = folder() / clinic_id / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)          # OSError — наружу: транзакция откатится, строки без файла не будет
    db.audit(con, who, "doc_signed", clinic_id,
             f"{DOCS[doc]['title']} v{ver or '—'}: экземпляр клиники загружен, {max(1, len(body) // 1024)} КБ, {name}")
    return ""


def get(con: sqlite3.Connection, row_id: int) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM clinic_contracts WHERE id=?", (row_id,)).fetchone()


def of_clinic(con: sqlite3.Connection, clinic_id: str) -> list:
    return con.execute("SELECT * FROM clinic_contracts WHERE clinic_id=? ORDER BY id DESC", (clinic_id,)).fetchall()


def read_file(row: sqlite3.Row) -> bytes | None:
    """Байты экземпляра клиники или None — файла на диске нет (переезд без папки contracts)."""
    try:
        return file_path(row).read_bytes()
    except OSError as e:
        log.warning("экземпляр клиники %s не прочитан: %r", row["id"], e)
        return None


def clinic_filename(c: sqlite3.Row, row: sqlite3.Row) -> str:
    """Имя экземпляра клиники для скачивания — без диакритики."""
    who = re.sub(r"[^A-Za-z0-9]+", "", c["idno"] or c["id"]) or "clinica"
    return f"{DOCS[row['doc']]['file']}-semnat-{who}-{row['id']}.pdf"


def terms_fragment(con: sqlite3.Connection, c: sqlite3.Row, q: str = "") -> str:
    """Акты акцепта условий в том же разделе — фрагмент сессии terms-evidence (`terms.cont_fragment`),
    когда модуль есть; иначе '' (кабинет показывает общую строку). `q` — `?c=<id>` у записи с несколькими клиниками."""
    try:
        from . import terms  # noqa: PLC0415 — модуль другой сессии, его может ещё не быть
    except ImportError:
        return ""
    fn = getattr(terms, "cont_fragment", None)
    return fn(con, c, q) if callable(fn) else ""
