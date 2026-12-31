"""Документы поставщика в кабинете и экземпляр клиники (contracts.py): версия, загрузка, чужая — 404, письмо, check."""
import pathlib
import re
import sqlite3
import sys
import tempfile

import subprocess

from harness import CLOUD, Client, Result, Server, cid_from
from test_deploy import _tools
from test_receipts import _letters, _raw
from test_sms_paper import _cabinet

sys.path.insert(0, str(CLOUD))
from app import contracts, db, mail, pdf, terms, views  # noqa: E402 — чистые функции сервера

DEPLOY = CLOUD / "deploy"


def _q(s: Server, sql: str, *args):
    con = sqlite3.connect(s.dir / "cloud.db")
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def _one(s: Server, sql: str, *args):
    rows = _q(s, sql, *args)
    return rows[0][0] if rows else None


def _msg(reply) -> str:
    m = re.search(r"msg=([a-z_]+)", reply.location or "")
    return m.group(1) if m else f"{reply.status} {reply.location}"


def _pdf(title: str) -> bytes:
    doc = pdf.Document(title)
    doc.text(48, 64, title, 14, bold=True)
    return doc.build()


def _multipart(data: bytes, doc: str, name: str = "semnat.pdf") -> tuple[bytes, str]:
    """Форма раздела: поле `doc` и файл — как её шлёт браузер."""
    b = "----dpDocBoundary29x"
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"doc\"\r\n\r\n{doc}\r\n"
            f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n").encode() + data + f"\r\n--{b}--\r\n".encode()
    return body, f"multipart/form-data; boundary={b}"


def _upload(c: Client, data: bytes, doc: str = "contract", q: str = ""):
    body, ctype = _multipart(data, doc)
    return c._do("/cont/documente/incarca" + q, body, {"Content-Type": ctype})


def _clinic(admin: Client, name: str, email: str, idno: str = "1234567890122") -> str:
    return cid_from(admin.post("/admin/clinics", name=name, idno=idno, contact_name="Ion", email=email,
                               phone="").location)


def suite_rules(res: Result) -> None:
    """Без сервера: версия из имени файла, имена для скачивания, письмо, вывоз, пример окружения."""
    P = pathlib.Path
    res.check("версия из имени: ГГГГ-ММ-ДД → дд.мм.гггг", contracts.version_of(P("x/contract-licenta-2026-10-29.pdf")),
              "29.10.2026")
    res.check("версия из имени: дд.мм.гггг как есть", contracts.version_of(P("acord 29.10.2026.pdf")), "29.10.2026")
    res.check("версия из имени: ГГГГММДД", contracts.version_of(P("dpa_20261029_semnat.pdf")), "29.10.2026")
    res.check("файла нет и даты в имени нет — пусто", contracts.version_of(P("nu-exista/contract.pdf")), "")
    with tempfile.TemporaryDirectory() as d:
        f = P(d) / "contract.pdf"
        f.write_bytes(b"%PDF-1.4\n")
        res.ok("без даты в имени — день изменения файла, дд.мм.гггг",
               re.fullmatch(r"\d{2}\.\d{2}\.20\d{2}", contracts.version_of(f)) is not None, contracts.version_of(f))
    res.check("три документа раздела по порядку: договор, соглашение, декларация",
              list(contracts.DOCS), [contracts.CONTRACT, contracts.DPA, contracts.DECLARATION, contracts.COPIE])
    res.check("загрузить со своей подписью можно договор и соглашение, декларацию — нет",
              contracts.UPLOAD_DOCS, (contracts.CONTRACT, contracts.DPA, contracts.COPIE))
    res.ok("PDF — по сигнатуре в первом КБ, не по имени",
           contracts.is_pdf(b"%PDF-1.7 x") and contracts.is_pdf(b"\xef\xbb\xbf junk %PDF-1.4")
           and not contracts.is_pdf(b"<html>%PDF") and not contracts.is_pdf(b"PK\x03\x04"))
    # строка о документах — только когда договор на сервере есть: письмо не обещает
    # документ, которого в кабинете нет; config читается при каждом письме — подменяется прямо здесь
    with tempfile.TemporaryDirectory() as d:
        f = pathlib.Path(d) / "contract-2026-10-29.pdf"
        f.write_bytes(b"%PDF-1.4\n")
        keep = mail.config.CONTRACT
        try:
            mail.config.CONTRACT = str(f)
            with_doc = mail.license_letter("C", "2026-12-01", "standard")[1]
            mail.config.CONTRACT = ""
            without = mail.license_letter("C", "2026-12-01", "standard")[1]
            mail.config.CONTRACT = str(pathlib.Path(d) / "nu-exista.pdf")
            gone = mail.license_letter("C", "2026-12-01", "standard")[1]
        finally:
            mail.config.CONTRACT = keep
    res.ok("письмо о лицензии ведёт в раздел документов, когда договор на сервере есть",
           mail.DOCUMENTS_URL.endswith("/cont/documente") and mail.DOCUMENTS_URL in with_doc
           and with_doc.index(mail.DOCUMENTS_URL) < with_doc.index(mail.FOOTER))
    res.ok("без DP_CONTRACT или без файла — строки о документах нет, подвал на месте",
           mail.DOCUMENTS_URL not in without and mail.DOCUMENTS_URL not in gone
           and "\n\n\n" not in without and without.endswith(mail.FOOTER))
    res.ok("закон о персональных данных в описании соглашения — 195/2024, не 133/2011",
           "195/2024" in contracts.DOCS[contracts.DPA]["what"] and "133/2011" not in contracts.DOCS[contracts.DPA]["what"])
    res.ok("письмо без DP_DECLARATION не называет декларацию и после строки о документах",
           "Declarația furnizorului" not in mail.license_letter("C", "2026-12-01", "standard")[1])
    pull = (DEPLOY / "pull-backups.ps1").read_bytes()
    res.ok("pull-backups.ps1: папка contracts вывозится вместе с базой, BOM на месте",
           pull.startswith(b"\xef\xbb\xbf") and b"ContractsDir" in pull and b"/srv/dentpilot/data/contracts" in pull
           and b'"${Server}:${ContractsDir}/."' in pull)
    example = (DEPLOY / "cloud.env.example").read_text(encoding="utf-8")
    res.ok("cloud.env.example: DP_CONTRACT и DP_DPA с датой в имени файла",
           re.search(r"^DP_CONTRACT=.*20\d{2}-\d{2}-\d{2}\.pdf$", example, re.M) is not None
           and re.search(r"^DP_DPA=.*20\d{2}-\d{2}-\d{2}\.pdf$", example, re.M) is not None)
    res.ok("имена файлов без диакритики",
           all(re.fullmatch(r"[A-Za-z0-9.-]+", contracts.DOCS[d]["file"] + ".pdf") for d in contracts.DOCS))
    res.ok("экземпляры клиник — папка contracts рядом с базой (её увозит pull-backups.ps1)",
           contracts.folder().name == "contracts")


def _lines(page: str) -> dict[str, list[tuple[str, str]]]:
    """Прежние версии на странице: документ → (день в адресе, дата словами) по порядку."""
    out: dict = {}
    for doc, day, said in re.findall(r"/cont/documente/([a-z]+)\.pdf\?(?:c=\w+&amp;)?v=([\d-]+)'[^>]*>([^<]+)</a>", page):
        out.setdefault(doc, []).append((day, said))
    return out


def _versions(res: Result) -> None:
    """Прежние версии: бумаги в одной папке с базой и экземплярами клиник, как на сервере."""
    from test_phones import switched  # noqa: PLC0415 — test_phones сам зовёт этот набор через test_optiune
    row = {"key": "contract", "title": "T", "what": "W", "version": "31.12.2026", "ok": True, "previous": []}
    bare = views._doc_line(row)
    res.ok("прежних нет — строка документа прежняя до буквы", bare.startswith("<li><b>T</b> <span class='muted'>· versiunea 31.12.2026</span> — ")
           and bare.endswith(" PDF</a><br><span class='muted'>W</span></li>") and "?v=" not in bare, bare)
    one = views._doc_line({**row, "previous": [("2026-12-27", "27.12.2026")]}, "?c=c_1")
    res.ok("прежняя одна — в единственном числе, клиника в адресе цела", "Versiunea anterioară: <a href='/cont/documente/contract.pdf?c=c_1&amp;v=2026-12-27'" in one, one)
    with switched() as on:
        for phones_on in (False, True):
            s = Server(env=on if phones_on else {})
            names = {"contract": "contract-licenta-%s.pdf", "dpa": "acord-prelucrare-%s.pdf", "declaratie": "declaratie-195-%s.pdf", "copie": "acord-copie-%s.pdf"}
            body = {(k, day): _pdf(f"{k} {day}") for k in names for day in ("2026-12-03", "2026-12-27", "2026-12-31", "2027-01-15")}
            for (k, day), b in body.items():
                (s.dir / (names[k] % day)).write_bytes(b)
            (s.dir / "declaratie-195-2026-12-03.pdf").write_bytes(b"SQLite format 3\0 secret")
            for name in ("contract-licenta-2026-12-01-nesemnat.pdf", "contract-licenta-2026-12-02.pdf.bak", "ciorna-contract-licenta-2026-12-02.pdf"):
                (s.dir / name).write_bytes(_pdf("CIORNA"))
            (s.dir / "contract-licenta-2026-11-01.pdf").mkdir()
            s.extra_env.update({v: str(s.dir / (names[k] % "2026-12-31")) for k, v in
                                (("contract", "DP_CONTRACT"), ("dpa", "DP_DPA"), ("declaratie", "DP_DECLARATION"), ("copie", "DP_ACORD_COPIE"))})
            with s:
                cid = _clinic(Client(s.url).login(), "Clinica Versii", "versii@example.md")
                cab = _cabinet(s, "versii@example.md")
                both, last = [("2026-12-27", "27.12.2026"), ("2026-12-03", "03.12.2026")], [("2026-12-27", "27.12.2026")]
                want = {"contract": both, "dpa": both, "declaratie": last, **({"copie": both} if phones_on else {})}
                page = cab.get("/cont/documente").body
                tag = "телефоны открыты" if phones_on else "телефоны закрыты"
                res.check(f"{tag}: под каждым документом прежние версии, новые сверху; ни будущей, ни черновика, ни битой", _lines(page), want)
                got = {(k, day): _raw(cab, f"/cont/documente/{k}.pdf?v={day}") for k in names for day in ("2026-12-27", "2026-12-03")}
                res.check(f"{tag}: открываются ровно они, байт в байт", {x: r[2] == body[x] for x, r in got.items() if r[0] == 200},
                          {(k, day): True for k, v in want.items() for day, _ in v})
                if phones_on:
                    continue
                h = got["contract", "2026-12-27"][1]
                res.check("имя при сохранении — со своей датой, в окно", h.get("content-disposition"), 'inline; filename="Contract-licenta-DentPilot-27-12-2026.pdf"')
                res.check("без версии в адресе — нынешняя", _raw(cab, "/cont/documente/contract.pdf")[2] == body["contract", "2026-12-31"], True)
                res.check("без входа прежняя — на вход", Client(s.url).get("/cont/documente/contract.pdf?v=2026-12-27").location, "/cont/login")
                res.check("якорь: экземпляр клиники лежит рядом", (_msg(_upload(cab, body["contract", "2026-12-31"])), (s.dir / "contracts" / cid / "1.pdf").exists()), ("doc_ok", True))
                alien = ("../cloud.db", "..%2Fcloud.db", "..%5Ccloud.db", "cloud.db", "2026-12-27/../cloud.db", "2026-12-27/../../cloud.db", f"contracts/{cid}/1", f"contracts/{cid}/1.pdf", f"../contracts/{cid}/1.pdf", "contract-licenta-2026-12-01-nesemnat.pdf",
                         f"2026-12-27%2F..%2Fcontracts%2F{cid}%2F1.pdf", "2026-12-27.pdf", "27.12.2026", "2026-12-2%3F", "*", "%00", "2026-12-27%00", "2026-12-01", "2026-12-02",
                         "2026-11-01", "2027-01-15", "2026-12-31", str(s.dir / "cloud.db").replace("\\", "%5C"), "C:%5CWindows%5Cwin.ini")
                res.check("чужое имя вместо версии — 404", {x: st for x in alien if (st := _raw(cab, f"/cont/documente/contract.pdf?v={x}")[0]) != 404}, {})
                paths = ("..%2Fcloud.db%3F", "contract-licenta-2026-12-27", "contracts%2F1", f"contracts%2F{cid}%2F1", "%2e%2e%2fcloud", "2026-12-27")
                res.check("и вместо документа — 404", {x: st for x in paths for v in ("", "?v=2026-12-27") if (st := _raw(cab, f"/cont/documente/{x}.pdf{v}")[0]) != 404}, {})
                rc, out = _tools(s, "check")
                res.ok("check: прежние названы, битая — предупреждением, а не препятствием", rc == 0 and "Contract de licență DentPilot, прежние версии: 27.12.2026, 03.12.2026" in out
                       and re.search(r"⚠.*Declarația furnizorului.*прежняя версия .*declaratie-195-2026-12-03\.pdf: не читается или не PDF", out) is not None
                       and re.search(r"прежняя версия .*contract-licenta-2026-11-01\.pdf: не читается", out) is not None, out)
                env = {**s.env, "DP_DECLARATION": str(s.dir / "declaratie-195.pdf")}
                res.ok("check: нынешний файл без даты в имени — прежних не покажет", "в имени нет даты — прежние версии «Declarația furnizorului" in _tools(s, "check", env=env)[1])
                other = s.dir / "contract-licenta-2026-12-31-semnat.pdf"
                other.write_bytes(_pdf("ALT NUME"))
                res.ok("check: имя сменилось не только датой — сказано, что прежних нет", "Contract de licență DentPilot, прежние версии: нет" in _tools(s, "check", env={**s.env, "DP_CONTRACT": str(other)})[1])
                (s.dir / (names["contract"] % "2026-12-31")).unlink()
                res.ok("нынешний файл пропал — прежние остаются", _lines(cab.get("/cont/documente").body)["contract"] == both)
                res.ok("в логе ни трейсбека", "Traceback" not in s.log(), s.log()[-2000:])


def suite_cabinet(res: Result) -> None:
    """С файлами: раздел, три PDF и прежние версии, загрузка экземпляра, своя/чужая клиника, админка, письмо, check."""
    _versions(res)
    with tempfile.TemporaryDirectory(prefix="dp_docs_") as d:
        docs = pathlib.Path(d)
        files = {"contract": docs / "contract-licenta-2026-10-29.pdf", "dpa": docs / "acord-prelucrare-29.10.2026.pdf",
                 "declaratie": docs / "declaratie-195.pdf"}
        data = {k: _pdf(k.upper()) for k in files}
        for k, p in files.items():
            p.write_bytes(data[k])
        env = {"DP_CONTRACT": str(files["contract"]), "DP_DPA": str(files["dpa"]),
               "DP_DECLARATION": str(files["declaratie"])}
        with Server(env=env) as s:
            admin = Client(s.url).login()
            cid = _clinic(admin, "Clinica Docs", "docs@example.md")
            cid2 = _clinic(admin, "Clinica Alta", "alta@example.md", idno="2234567890129")
            res.check("миграция 20: таблица clinic_contracts",
                      _one(s, "SELECT count(*) FROM sqlite_master WHERE name='clinic_contracts'"), 1)
            anon = Client(s.url)
            res.check("без входа: раздел — на вход", (anon.get("/cont/documente").status, anon.get("/cont/documente").location),
                      (303, "/cont/login"))
            res.check("без входа: PDF поставщика — на вход", anon.get("/cont/documente/contract.pdf").location, "/cont/login")
            up = anon.head_only("/cont/documente/incarca", _multipart(b"", "contract")[1])
            res.check("без входа: загрузка — на вход, тело не читается", (up.status, up.location), (303, "/cont/login"))

            cab = _cabinet(s, "docs@example.md")
            home = cab.get("/cont").body
            res.ok("дашборд: вкладка «Documente» с тремя PDF и версиями (29.10: вкладка, не карточка-дверь)",
                   "data-pane='documente'" in home and "/cont/documente/contract.pdf" in home
                   and "/cont/documente/dpa.pdf" in home and "/cont/documente/declaratie.pdf" in home
                   and "versiunea 29.10.2026" in home and "data-tab='documente'" in home, home[-4000:])
            page = cab.get("/cont/documente").body
            res.ok("/cont/documente — кабинет, открытый на вкладке «Documente» (адрес из писем и акта)",
                   "data-default='documente'" in page and "data-tab='licenta'" in page, page[:3000])
            res.ok("раздел: три документа, блок актов — фрагмент terms (актов нет: совет из программы), форма загрузки",
                   all((contracts.DOCS[k]["title"] in page) == (k != contracts.COPIE) for k in contracts.DOCS)
                   and "Acceptarea termenilor" in page and "Acceptarea a fost înregistrată local" in page
                   and f"href='/cont/acceptari'>Toate actele</a>" in page
                   and "înregistrată la activarea programului" not in page
                   and "action='/cont/documente/incarca'" in page and "enctype='multipart/form-data'" in page
                   and "<option value='contract'>" in page and "<option value='dpa'>" in page
                   and "<option value='declaratie'>" not in page, page[-5000:])
            res.ok("раздел: ещё нет загруженных — таблицы нет", "/clinica.pdf" not in page)
            # акт акцепта (terms.py) — та же страница показывает его строкой с ссылкой на печатный акт
            aid = "a_" + "ab" * 8
            _sql_w(s, "INSERT INTO terms_acceptances(id, clinic_id, version, actor, at, ip, source) VALUES(?,?,?,?,?,?,?)",
                   aid, cid, terms.CURRENT, "Ion Popescu", db.now_iso(), "203.0.113.5", terms.SRC_PAY)
            page = cab.get("/cont/documente").body
            res.ok("акт акцепта виден в разделе: версия, кто, ссылка на печатный акт своей клиники",
                   terms.CURRENT in page and "Ion Popescu" in page and f"href='/cont/acceptari/{aid}'" in page
                   and "Acceptarea a fost înregistrată local" not in page, page[-4000:])
            res.check("печатный акт из раздела открывается", cab.get(f"/cont/acceptari/{aid}").status, 200)
            for k in ("contract", "dpa", "declaratie"):
                st, h, body = _raw(cab, f"/cont/documente/{k}.pdf")
                res.ok(f"PDF поставщика «{k}»: 200, байт в байт, в окно, имя с версией",
                       st == 200 and body == data[k] and h.get("content-type") == "application/pdf"
                       and h.get("content-disposition", "").startswith("inline;")
                       and (k == "declaratie" or "29-10-2026" in h.get("content-disposition", "")),
                       f"{st} {h.get('content-disposition')}")
            res.check("неизвестный документ — 404", _raw(cab, "/cont/documente/altceva.pdf")[0], 404)

            res.check("не PDF — doc_pdf", _msg(_upload(cab, b"<html>semnat</html>")), "doc_pdf")
            res.check("пустой файл — doc_empty", _msg(_upload(cab, b"")), "doc_empty")
            res.check("не тот документ — doc_kind", _msg(_upload(cab, data["contract"], doc="declaratie")), "doc_kind")
            res.check("больше потолка — doc_big", _msg(_upload(cab, b"%PDF-" + b"0" * contracts.MAX_BYTES)), "doc_big")
            res.check("пока ни строки", _one(s, "SELECT count(*) FROM clinic_contracts"), 0)
            signed = data["contract"] + b"\n% semnat de clinica\n"
            res.check("подписанный договор принят — doc_ok", _msg(_upload(cab, signed)), "doc_ok")
            row = _q(s, "SELECT id, clinic_id, doc, version, file, sha256, size, who FROM clinic_contracts")[0]
            import hashlib
            res.check("строка: клиника, документ, версия из имени файла поставщика, имя файла, sha256, размер, кто",
                      tuple(row), (1, cid, "contract", "29.10.2026", "1.pdf", hashlib.sha256(signed).hexdigest(),
                                   len(signed), "docs@example.md"))
            on_disk = s.dir / "contracts" / cid / "1.pdf"
            res.ok("файл — на диске рядом с базой, data/contracts/<clinic>/<id>.pdf, байт в байт",
                   on_disk.exists() and on_disk.read_bytes() == signed, str(on_disk))
            res.check("журнал: doc_signed", _one(s, "SELECT count(*) FROM audit WHERE what='doc_signed' AND clinic_id=?", cid), 1)
            res.check("и соглашение принято — вторая строка", _msg(_upload(cab, data["dpa"] + b"\n%x", doc="dpa")), "doc_ok")
            res.check("строки не перезаписываются: две", _one(s, "SELECT count(*) FROM clinic_contracts WHERE clinic_id=?", cid), 2)
            page = cab.get("/cont/documente").body
            res.ok("раздел: таблица загруженных с ссылками на оба экземпляра",
                   "/cont/documente/1/clinica.pdf" in page and "/cont/documente/2/clinica.pdf" in page
                   and page.index("/cont/documente/2/clinica.pdf") < page.index("/cont/documente/1/clinica.pdf"))
            st, h, body = _raw(cab, "/cont/documente/1/clinica.pdf")
            res.ok("свой экземпляр: 200, вложением с nosniff, байт в байт",
                   st == 200 and body == signed and h.get("content-disposition", "").startswith("attachment;")
                   and "semnat-1234567890122-1.pdf" in h.get("content-disposition", "")
                   and h.get("x-content-type-options") == "nosniff", f"{st} {h}")
            res.check("несуществующая строка — 404", _raw(cab, "/cont/documente/99/clinica.pdf")[0], 404)

            cab2 = _cabinet(s, "alta@example.md")
            res.check("чужая клиника: экземпляр — 404", _raw(cab2, "/cont/documente/1/clinica.pdf")[0], 404)
            res.ok("чужая клиника: в её разделе загруженных нет, PDF поставщика — есть",
                   "/clinica.pdf" not in cab2.get("/cont/documente").body
                   and _raw(cab2, "/cont/documente/contract.pdf")[0] == 200)

            card = admin.get(f"/admin/clinics/{cid}").body
            lic = card[card.index("data-pane='lic'"):card.index("data-pane='sms'")]
            res.ok("админка: во вкладке «Лицензия» блок «Документы» — версии выложенных и ссылки на экземпляры",
                   "Документы" in lic and "версия 29.10.2026" in lic
                   and f"/admin/clinics/{cid}/documente/1.pdf" in lic and f"/admin/clinics/{cid}/documente/2.pdf" in lic
                   and "не выложен" not in lic, lic[-3000:])
            st, h, body = _raw(admin, f"/admin/clinics/{cid}/documente/1.pdf")
            res.ok("админка: экземпляр клиники вложением с nosniff",
                   st == 200 and body == signed and h.get("content-disposition", "").startswith("attachment;")
                   and h.get("x-content-type-options") == "nosniff")
            res.check("админка: строка не этой клиники — 404", _raw(admin, f"/admin/clinics/{cid2}/documente/1.pdf")[0], 404)
            res.check("админка без входа — на вход", anon.get(f"/admin/clinics/{cid}/documente/1.pdf").status, 303)
            res.ok("журнал словами: doc_signed в карточке", "экземпляр документа, подписанный клиникой" in card)

            before = len(_letters(s))
            admin.post(f"/admin/clinics/{cid}/issue", kind="trial", send="1")
            letters = _letters(s)
            res.ok("письмо о лицензии: строка о документах в кабинете, декларация во вложении",
                   len(letters) == before + 1 and mail.DOCUMENTS_URL in letters[-1][2]
                   and mail.DECLARATION_NAME in letters[-1][3], letters[-1][2] if letters else "")

            rc, out = _tools(s, "check")
            res.ok("check с файлами: договор и соглашение названы с версией, папка экземпляров пишется",
                   "Contract de licență DentPilot 29.10.2026" in out and "Acord de prelucrare a datelor 29.10.2026" in out
                   and "папка экземпляров клиник" in out and "пишется" in out and "DP_CONTRACT пуст" not in out, out)

            on_disk.unlink()
            res.check("файл с диска пропал — 404, а не 500", _raw(cab, "/cont/documente/1/clinica.pdf")[0], 404)
            files["contract"].write_bytes(b"not a pdf at all")
            res.check("файл поставщика подменён не-PDF — 404 (без перезапуска)", _raw(cab, "/cont/documente/contract.pdf")[0], 404)


def _sql_w(s: Server, sql: str, *args) -> None:
    con = sqlite3.connect(s.dir / "cloud.db")
    try:
        con.execute(sql, args)
        con.commit()         # без commit UPDATE откатился бы при close (cloud.md)
    finally:
        con.close()


def suite_migration(res: Result) -> None:
    """Схема 18 → 20 одним init: шаг 19 (terms_acceptances + хеш idem функцией) и шаг 20 (clinic_contracts)
    на базе с живой sms_messages; повтор init ничего не ломает; загрузка после миграции работает."""
    with Server() as s:
        admin = Client(s.url).login()
        cid = _clinic(admin, "Clinica Veche", "veche@example.md")
        raw = "appt:17:day_before:2026-11-03T08:00:00Z"
        _sql_w(s, "INSERT INTO sms_messages(clinic_id, idem, kind, sender, segments, state, sent_at, state_at) "
                  "VALUES(?,?,?,?,?,?,?,?)", cid, raw, "day_before", "DentPilot", 1, "sent", db.now_iso(), db.now_iso())
        # как база до шага 19: обеих таблиц нет, версия 18
        _sql_w(s, "DROP TABLE clinic_contracts")
        _sql_w(s, "DROP TABLE terms_acceptances")
        _sql_w(s, "UPDATE schema_meta SET value='18' WHERE key='version'")
        p = subprocess.run([sys.executable, "-c", "from app import db; db.init(); db.init(); print('twice')"],
                           cwd=str(CLOUD), env=s.env, capture_output=True, text=True, encoding="utf-8", timeout=60)
        res.ok("init дважды с версии 18: шаги 19 и 20 через apply_step, без ошибки",
               p.returncode == 0 and "twice" in p.stdout, p.stdout + p.stderr)
        res.check("версия схемы — последняя (20 и всё, что после)",
                  _one(s, "SELECT value FROM schema_meta WHERE key='version'"), str(db.SCHEMA_VERSION))
        res.check("обе таблицы на месте", _one(s, "SELECT count(*) FROM sqlite_master WHERE name IN "
                                                "('terms_acceptances', 'clinic_contracts')"), 2)
        import hashlib
        res.check("шаг 19 захешировал idem один раз", _one(s, "SELECT idem FROM sms_messages"),
                  hashlib.sha256(raw.encode()).hexdigest())
        res.check("db.SCHEMA_VERSION ≥ 20 и шаг 19 держит функцию",
                  (db.SCHEMA_VERSION >= 20, any(callable(x) for x in db.MIGRATIONS[19])), (True, True))
        cab = _cabinet(s, "veche@example.md")
        res.check("после миграции экземпляр загружается", _msg(_upload(cab, b"%PDF-1.4\n%%EOF\n")), "doc_ok")


def suite_without(res: Result) -> None:
    """Без DP_CONTRACT / DP_DPA: раздел говорит «ещё не выложен», PDF — 404, check предупреждает."""
    with Server() as s:
        admin = Client(s.url).login()
        cid = _clinic(admin, "Clinica Gol", "gol@example.md")
        cab = _cabinet(s, "gol@example.md")
        page = cab.get("/cont/documente").body
        res.ok("раздел: три документа «încă nepublicat», форма загрузки всё равно есть",
               page.count("încă nepublicat") == 3 and "action='/cont/documente/incarca'" in page, page[-3000:])
        res.check("PDF поставщика — 404", _raw(cab, "/cont/documente/contract.pdf")[0], 404)
        res.check("загрузка экземпляра работает и без документов поставщика",
                  _msg(_upload(cab, b"%PDF-1.4\n%%EOF\n")), "doc_ok")
        res.check("версия строки — пусто: документа поставщика не было",
                  _one(s, "SELECT version FROM clinic_contracts WHERE clinic_id=?", cid), "")
        card = admin.get(f"/admin/clinics/{cid}").body
        res.ok("админка: документы помечены «не выложен» с именем переменной",
               card.count("не выложен") == 3 and "DP_CONTRACT" in card and "DP_DPA" in card)
        before = len(_letters(s))
        admin.post(f"/admin/clinics/{cid}/issue", kind="trial", send="1")
        letters = _letters(s)
        res.ok("письмо о лицензии без договора на сервере — без строки о документах",
               len(letters) == before + 1 and mail.DOCUMENTS_URL not in letters[-1][2], letters[-1][2] if letters else "")
        rc, out = _tools(s, "check")
        res.ok("check: DP_CONTRACT и DP_DPA пусты — предупреждения, не препятствия",
               rc == 0 and "DP_CONTRACT пуст" in out and "DP_DPA пуст" in out, out)
        env = dict(s.env)
        env["DP_CONTRACT"] = str(s.dir / "nu-exista.pdf")
        rc, out = _tools(s, "check", env=env)
        res.ok("check: путь задан, файла нет — предупреждение", "файла нет или это не PDF" in out, out)
