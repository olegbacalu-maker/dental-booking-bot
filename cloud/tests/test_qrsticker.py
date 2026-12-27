"""QR клиники (qrsticker.py): код из готовых PDF и PNG прочитан, лист в миллиметрах, кабинет, чужая клиника, выключатель."""
import json
import pathlib
import re
import struct
import sys
import unicodedata
import urllib.parse
import zlib
from datetime import datetime, timezone

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import catalog, pdf, qrsticker, sms  # noqa: E402
from test_branches import DIRECTOR, _add, _enter, _register, _sql, _token_of  # noqa: E402
from test_catalog import FORM, _msg, _paid, _pane, _switched  # noqa: E402
from test_contlink import _link, _open  # noqa: E402
from test_receipts import _content, _xref_ok  # noqa: E402
from test_sms_paper import _has  # noqa: E402

CODE = "K7Q2MX"
CARD = {"name": "Exemplu Dent", "sector": "Centru", "addr_ro": "bd. Model 12", "addr_ru": "бул. Модел, 12",
        "phone": "+373 22 000 012"}
LONG = {"name": "Clinica Stomatologică „Înțelepciunea și Zâmbetul” Щёкино, Ștefan-Vodă, str. Țărnă"[:catalog.NAME_MAX],
        "sector": "Sectorul Buiucani, lângă Parcul Dendrologic și Moldexpo, 2 km",
        "addr_ro": "strada Academicianului Ștefan Țărnă-Însurăței nr. 128/4, blocul B, scara a treia, etajul doi, biroul 214, "
                   "intrarea din curte, lângă poștă"[:catalog.ADDR_MAX],
        "addr_ru": "улица Академика Щербакова-Ёлкина, дом 128/4, корпус Б, третий подъезд, второй этаж, кабинет 214, вход "
                   "со двора, рядом с аптекой"[:catalog.ADDR_MAX],
        "phone": "+373 (22) 000-000-012-34"}
WIDE = {"name": "Щ" * catalog.NAME_MAX, "sector": "W" * catalog.SECTOR_MAX, "addr_ro": "Ș" * catalog.ADDR_MAX,
        "addr_ru": "Щ" * catalog.ADDR_MAX, "phone": "+373 (22) 000-000-012-34"}
ASK = ("Cereți o programare — și când suntem închiși", "Оставьте заявку — даже когда мы закрыты")
WORDS = (("Scanați cu camera telefonului", "Sunați-ne", "Vedeți cum ajungeți la noi", "Vedeți programul de lucru",
          "Fără aplicație de instalat și fără cont.", "Clinică parteneră", "Dent", "Pilot"),
         ("Наведите камеру телефона", "Позвоните нам", "Узнайте, как к нам добраться", "Посмотрите часы работы",
          "Без установки и без регистрации.", "Клиника-партнёр", "Dent", "Pilot"))


def _read(m: list) -> str:
    """Прочитать QR версии 3-Q без исправления ошибок: напечатано без помех, и чужой адрес не спрятать."""
    n = len(m)
    assert n == 29, n
    fmt = [m[8][x] for x in (0, 1, 2, 3, 4, 5, 7, 8)] + [m[y][8] for y in (7, 5, 4, 3, 2, 1, 0)]
    bits = int("".join("01"[b] for b in fmt), 2) ^ 0b101010000010010
    level, mask = bits >> 13, bits >> 10 & 7
    assert level == 0b11, f"коррекция {level:02b}, а не Q"
    flip = (lambda x, y: (x + y) % 2, lambda x, y: y % 2, lambda x, y: x % 3, lambda x, y: (x + y) % 3,
            lambda x, y: (y // 2 + x // 3) % 2, lambda x, y: x * y % 2 + x * y % 3,
            lambda x, y: (x * y % 2 + x * y % 3) % 2, lambda x, y: ((x + y) % 2 + x * y % 3) % 2)[mask]

    def busy(x: int, y: int) -> bool:
        return (x < 9 and y < 9 or x > 20 and y < 9 or x < 9 and y > 20 or x == 6 or y == 6 or 20 <= x <= 24 and 20 <= y <= 24)
    out, up = [], True
    for right in (28, 26, 24, 22, 20, 18, 16, 14, 12, 10, 8, 5, 3, 1):
        for y in (range(28, -1, -1) if up else range(29)):
            out += [m[y][x] ^ (flip(x, y) == 0) for x in (right, right - 1) if not busy(x, y)]
        up = not up
    words = [int("".join("01"[b] for b in out[i:i + 8]), 2) for i in range(0, 34 * 8, 8)]
    data = "".join(f"{w:08b}" for w in words[::2] + words[1::2])
    assert data[:4] == "0100", "не байтовый режим"
    size = int(data[4:12], 2)
    return bytes(int(data[12 + 8 * i:20 + 8 * i], 2) for i in range(size)).decode("ascii")


def _png(b: bytes) -> tuple[int, int, list, bool]:
    """(точек в стороне, точек на метр, модули без полей, поля шириной 4 модуля чистые)."""
    w, h, depth, kind = struct.unpack(">IIBB", b[16:26])
    dpm = struct.unpack(">I", b[b.index(b"pHYs") + 4:][:4])[0]
    i = b.index(b"IDAT")
    raw = zlib.decompress(b[i + 4:i + 4 + struct.unpack(">I", b[i - 4:i])[0]])
    assert (w, depth, kind, len(raw)) == (h, 1, 0, h * (w // 8 + 1)), (w, h, depth, kind, len(raw))
    rows = [f"{int.from_bytes(raw[y * (w // 8 + 1) + 1:(y + 1) * (w // 8 + 1)], 'big'):0{w}b}" for y in range(h)]
    step = w // 37
    grid = [[rows[y * step + step // 2][x * step + step // 2] == "0" for x in range(37)] for y in range(37)]
    clean = not any(any(r) for r in grid[:4] + grid[-4:]) and not any(any(r[:4] + r[-4:]) for r in grid)
    return w, dpm, [r[4:-4] for r in grid[4:-4]], clean


def _qr(b: bytes) -> tuple[list, float, tuple]:
    """(модули кода, сторона модуля в мм, левый верхний угол в пунктах от низа листа) из потока PDF."""
    k, x, y, ops = re.search(r"q ([\d.]+) 0 0 -\S+ (\S+) (\S+) cm 0 0 0 rg ([\d re]+) f Q", _content(b).decode("latin-1")).groups()
    m = [[False] * 29 for _ in range(29)]
    for x0, y0, w, h in re.findall(r"(\d+) (\d+) (\d+) (\d+) re", ops):
        for i in range(int(w)):
            assert h == "1" and not m[int(y0)][int(x0) + i]
            m[int(y0)][int(x0) + i] = True
    return m, float(k) / qrsticker.MM, (float(x), float(y))


def _texts(b: bytes) -> list[tuple[float, float, float, float]]:
    """(x, y от низа, ширина, кегль) каждой строки листа."""
    fonts = dict(zip(("F1", "F2"), pdf.fonts()))
    return [(float(x), float(y), sum(fonts[f]._adv(int(h[i:i + 4], 16)) for i in range(0, len(h), 4)) * float(s) / 1000, float(s))
            for f, s, x, y, h in re.findall(r"BT /(F\d) (\S+) Tf \S+ \S+ \S+ rg 1 0 0 1 (\S+) (\S+) Tm <([0-9A-F]+)> Tj",
                                            _content(b).decode("latin-1"))]


def _all(card: dict, takes: bool = False) -> dict:
    return {(s, g): qrsticker.sticker(card, CODE, s, g, takes) for s in qrsticker.SIZES for g in qrsticker.LANGS}


def suite_code(res: Result) -> None:
    url = "https://v.dentpilot.md/c/" + CODE
    side, dpm, m, clean = _png(qrsticker.png(CODE))
    res.check("PNG: из точек файла прочитан вечный адрес", _read(m), url)
    res.ok("PNG: поля 4 модуля со всех сторон чистые", clean)
    res.ok("PNG: при печати без пересчёта код не меньше 2 см", side * 29 / 37 / dpm * 1000 >= 20, f"{side} / {dpm}")
    for what, card in (("обычная", CARD), ("длинная", LONG), ("без единого пробела", WIDE)):
        for takes in (False, True):
            sheets = _all(card, takes)
            res.check(f"PDF, клиника {what}, заявки {takes}: с каждого листа прочитан тот же адрес",
                      {k: _read(_qr(b)[0]) for k, b in sheets.items()}, dict.fromkeys(sheets, url))
            sizes = {k: _qr(b)[1] * 29 for k, b in sheets.items()}
            res.ok(f"PDF, клиника {what}, заявки {takes}: код от 3 см", min(sizes.values()) >= 30, str(sizes))
    res.ok("обычная клиника: код на A6 от 4 см, на A5 от 6 см",
           all(_qr(b)[1] * 29 >= {"a6": 40, "a5": 60}[s] for (s, _), b in _all(CARD, True).items()))
    res.check("у каждой клиники в адресе её код", _read(qrsticker.matrix("ABCDEF")), "https://v.dentpilot.md/c/ABCDEF")


def suite_sheet(res: Result) -> None:
    want = {"a6": "297.64 419.53", "a5": "419.53 595.28"}
    for (size, lang), b in _all(CARD).items():
        res.ok(f"{size} {lang}: один лист точного размера, печать без подгонки",
               f"/MediaBox [0 0 {want[size]}]".encode() in b and b.count(b"/Type /Page ") == 1
               and b"/PrintScaling /None" in b and _xref_ok(b) == "")
    for i, lang in enumerate(qrsticker.LANGS):
        off, on = (qrsticker.sticker(CARD, CODE, "a6", lang, t) for t in (False, True))
        res.check(f"{lang}: слова наклейки на месте", _has(off, *WORDS[i], CARD["name"], CARD["sector"], CARD["phone"]), [])
        res.check(f"{lang}: строка о заявке — только у принимающей заявки", (_has(off, ASK[i]), _has(on, ASK[i])), ([ASK[i]], []))
    ru = qrsticker.sticker(CARD, CODE, "a6", "ru", False)
    res.check("ru: адрес русский, румынского нет", _has(ru, CARD["addr_ru"], CARD["addr_ro"]), [CARD["addr_ro"]])
    res.check("ru: русского адреса нет — стоит румынский",
              _has(qrsticker.sticker({**CARD, "addr_ru": ""}, CODE, "a6", "ru", False), CARD["addr_ro"]), [])
    apart = {f: unicodedata.normalize("NFD", v) for f, v in LONG.items()}
    res.ok("буквы, набранные с отдельными знаками, печатаются слитными", apart != LONG and all(
        _content(qrsticker.sticker(apart, CODE, "a6", g, False)) == _content(qrsticker.sticker(LONG, CODE, "a6", g, False))
        for g in qrsticker.LANGS))
    smile = {**CARD, "name": "Exemplu \U0001f9b7 Dent \U0001f601"}
    res.check("эмодзи в имени: знака вопроса на листе нет", _content(qrsticker.sticker(smile, CODE, "a6", "ro", False)),
              _content(qrsticker.sticker(CARD, CODE, "a6", "ro", False)))
    for what, card in (("длинная", LONG), ("без единого пробела", WIDE)):
        for (size, lang), b in _all(card, True).items():
            w, h = (v * qrsticker.MM for v in qrsticker.SIZES[size])
            lines, (_, mm, (_x, top)) = _texts(b), _qr(b)
            edge = 5 * qrsticker.MM
            low = top - 33 * mm * qrsticker.MM
            res.ok(f"{what} {size} {lang}: строки не выходят за белое поле",
                   all(x >= edge and x + lw <= w - edge and edge <= y <= h - edge for x, y, lw, _ in lines), str(lines[:3]))
            res.ok(f"{what} {size} {lang}: код с полями не накрывает строк",
                   not any(low < y + s * 0.7 and y - s * 0.2 < top + 4 * mm * qrsticker.MM for _, y, _, s in lines), f"{top} {low}")
            res.check(f"{what} {size} {lang}: имя, адрес и телефон напечатаны целиком",
                      _has(b, card["name"], card["addr_ru" if lang == "ru" else "addr_ro"], card["phone"]), [])
    a4 = pdf.Document("A4")
    a4.text(48, 60, "x")
    b = a4.build()
    res.ok("прочие документы облака — прежний A4 без настроек печати",
           b"/MediaBox [0 0 595.28 841.89]" in b and b"ViewerPreferences" not in b)
    res.check("имена файлов", [qrsticker.filename(CODE, "a6", "ro"), qrsticker.filename(CODE)],
              ["DentPilot-QR-K7Q2MX-A6-ro.pdf", "DentPilot-QR-K7Q2MX.png"])


def _bytes(c: Client, path: str) -> bytes:
    with c.opener.open(c.base + path, timeout=30) as r:
        return r.read()


def _visible(s: Server, c: Client, cid: str, q: str = "") -> str:
    """Оплаченная клиника с одобренной карточкой; её код."""
    c.post(f"/cont/fisa{q}", **FORM)
    _paid(s, cid)
    _sql(s, "UPDATE clinic_cards SET review='ok', approved_at=edited_at WHERE clinic_id=?", cid)
    return _sql(s, "SELECT code FROM card_codes WHERE clinic_id=?", cid)[0][0]


def _block(c: Client, q: str = "") -> str:
    pane = _pane(c.get("/cont" + q).body, "clinica")
    i = pane.find("QR-ul clinicii</h2>")
    return pane[i:] if i >= 0 else ""


def suite_cabinet(res: Result) -> None:
    with _switched(True) as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        files = ("/cont/qr.pdf", "/cont/qr.png")
        off = lambda: [(r.status, r.location) for r in map(c.get, files)]  # noqa: E731
        back = [(303, "/cont#clinica")] * 2
        res.ok("пробный: причина вместо файлов", "În perioada de probă pregătiți fișa." in _block(c)
               and "/cont/qr." not in _block(c) and off() == back, str(off()))
        soon = "Codul se descarcă după ce fișa devine vizibilă."
        _paid(s, cid)
        b = _block(c)
        res.ok("оплачена, карточки ещё нет: сказано, когда появится код, файлов нет",
               soon in b and "/cont/qr." not in b and off() == back, f"{off()} {b[:400]}")
        code = _visible(s, c, cid)
        b = _block(c)
        res.ok("видна: форматы, языки, обе кнопки, картинка кода", all(x in b for x in (
            "action='/cont/qr.pdf'", "formaction='/cont/qr.png'", "src='/cont/qr.png'", "value='a6' checked", "value='a5'",
            "value='card'", "value='ro' checked", "value='ru'", "Descarcă PDF", "Doar codul QR (PNG)")))
        res.ok("видна: советы и запрет", all(x in b for x in (
            "Recepție: A6 într-un suport", "Ușă sau vitrină: A5", "de cel puțin 2 cm.", "Nu puneți codul pe fișa 043/e",
            "Codul rămâne același, chiar dacă schimbați numele sau adresa.")))
        res.ok("заявок нет: предупреждение есть, о заявке не обещано ни в блоке, ни на листе",
               "Autocolantul se descarcă fără rândul" in b and "cerere de programare" not in b
               and _has(_bytes(c, files[0]), ASK[0]) == [ASK[0]])
        res.check("сканов ещё нет: ноль за месяц, таблицы и заявок нет",
                  (re.findall(r"<b>(\d+)</b>(\w+)", b), "<table>" in b), ([("0", "scanări")], False))
        for path, kind in zip((f"{files[0]}?f=a5&limba=ru", files[1], f"{files[0]}?f=card"), ("application/pdf", "image/png", "image/png")):
            r = c.get(path)
            res.ok(f"{path}: файл вложением, не хранится", r.status == 200 and r.headers["content-type"] == kind
                   and r.headers["content-disposition"].startswith(f'attachment; filename="DentPilot-QR-{code}')
                   and r.headers["cache-control"] == "no-store")
        url = f"https://v.dentpilot.md/c/{code}"
        res.check("в скачанных файлах — код этой клиники",
                  (_read(_qr(_bytes(c, files[0]))[0]), _read(_png(_bytes(c, files[1]))[2])), (url, url))
        res.check("неизвестный формат и язык — 404", [c.get(f"{files[0]}?{q}").status for q in ("f=a4", "limba=en")], [404, 404])
        c.post("/cont/fisa", **{**FORM, "name": "Alt Nume", "addr_ro": "str. Nouă 5"})
        res.check("имя и адрес сменились — код прежний", _read(_png(_bytes(c, files[1]))[2]), url)
        month = sms.local(datetime.now(timezone.utc)).strftime("%Y-%m")
        for m, n in ((month, 46), ("2020-11", 38), ("2020-10", 12)):
            _sql(s, "INSERT INTO qr_stats(clinic_id, month, scans) VALUES(?,?,?)", cid, m, n)
        b = _block(c)
        res.check("счёт: месяц и прошлые, новые первыми, заявок нет в таблице",
                  (re.findall(r"<b>(\d+)</b>(\w+)", b), re.findall(r"<tr><td>([^<]+)</td><td>(\d+)</td></tr>", b), "Cereri</th>" in b),
                  ([("46", "scanări")], [("noiembrie 2020", "38"), ("octombrie 2020", "12")], False))
        _sql(s, "UPDATE qr_stats SET cereri=5 WHERE month='2020-11'")
        res.ok("заявки уже были — их число видно", "<td>38</td><td>5</td>" in _block(c) and "<b>0</b>cereri după scanare" in _block(c))
        for what, sql, undo, words in (
                ("показ выключен", "UPDATE clinic_cards SET shown=0", "UPDATE clinic_cards SET shown=1", soon),
                ("ждёт проверки", "UPDATE clinic_cards SET review='new'", "UPDATE clinic_cards SET review='ok'",
                 "Verificăm fișa o singură dată"),
                ("возвращена", "UPDATE clinic_cards SET review='back', review_reason='adresa'",
                 "UPDATE clinic_cards SET review='ok', review_reason=''", "Fișa nu a fost aprobată: adresa."),
                ("снята с показа", "UPDATE clinic_cards SET review='off', review_reason='adresa'",
                 "UPDATE clinic_cards SET review='ok', review_reason=''", "Fișa a fost scoasă de la afișare: adresa."),
                ("режим чтения", "UPDATE subscriptions SET valid_until='2026-01-01T00:00:00Z'", None,
                 "programul este în regim de citire")):
            _sql(s, sql)
            b = _block(c)
            res.ok(f"{what}: причина словами, файлов нет, код не выдаётся", words in b and "/cont/qr." not in b and off() == back,
                   f"{off()} {b[:400]}")
            if undo:
                _sql(s, undo)
        _sql(s, "UPDATE clinics SET revoked_at='2026-12-01T00:00:00Z' WHERE id=?", cid)
        res.ok("отозвана: блока нет, файлов нет", not _block(c) and off() == back)
        res.ok("в журнале сервера ни трейсбека", "Traceback" not in s.log(), s.log()[-1500:])


def suite_foreign(res: Result) -> None:
    """Код и наклейка — только своей клиники: чужой кабинет, без входа, филиал, вход кнопкой программы."""
    with _switched(True) as env, Server(env=env) as s:
        a, b = _enter(s, DIRECTOR), _enter(s, "altul@example.md")
        main = _register(s, a)
        b.post("/cont/inregistrare", name="Alta Clinica", idno="1002600000803", contact_name="Ana", phone="022000000", consent="1")
        code = _visible(s, a, main)
        pages = [f"/cont/qr.{k}?c={main}" for k in ("pdf", "png")]
        res.check("чужая клиника: отказ словами, файла нет", [(r.status, _msg(r)) for r in map(b.get, pages)], [(303, "pick_clinic")] * 2)
        res.check("без входа — на вход", [(r.status, r.location.split("?")[0]) for r in map(Client(s.url).get, pages)],
                  [(303, "/cont/login")] * 2)
        _add(a, main)
        branch = _sql(s, "SELECT id FROM clinics WHERE name='Zambet Botanica'")[0][0]
        mine = _visible(s, a, branch, f"?c={branch}")
        res.check("две клиники, адрес не назвал свою — отказ", _msg(a.get("/cont/qr.png")), "pick_clinic")
        got = [_read(_png(_bytes(a, f"/cont/qr.png?c={x}"))[2])[-6:] for x in (main, branch)]
        res.check("у филиала свой код", (got, code != mine), ([code, mine], True))
        res.ok("блок филиала ведёт к файлам филиала",
               f"src='/cont/qr.png?c={branch}'" in (page := _block(a, f"?c={branch}")) and f"name='c' value='{branch}'" in page)
        button = Client(s.url)
        _open(button, _link(Client(s.url), _token_of(s, branch))[1])
        res.check("вход кнопкой программы филиала: главной — отказ, своя — файл",
                  (_msg(button.get(pages[1])), button.get("/cont/qr.png").status), ("pick_clinic", 200))


def suite_way(res: Result) -> None:
    """От наклейки до счёта: код с листа, правило Caddy, страница, скан; адрес скана — из скрипта страницы."""
    text = (CLOUD / "deploy" / "Caddyfile").read_text(encoding="utf-8").replace("\r\n", "\n")
    block = text[text.index("\nv.dentpilot.md {"):]
    rule = re.search(r"@card path_regexp card (\S+)\n\thandle @card \{\n\t\tredir (\S+) 302\n", block)
    beacon = re.search(r'sendBeacon\("([^"]+)", new URLSearchParams\(\{ c: code \}\)',
                       (CLOUD / "app/assets/app/pacient.js").read_text(encoding="utf-8"))
    if not res.ok("правило Caddy и адрес скана нашлись", rule is not None and beacon is not None):
        return
    with _switched(True) as env, Server(env=env) as s:
        c, anon = _enter(s, DIRECTOR), Client(s.url)
        cid = _register(s, c)
        _visible(s, c, cid)
        _sql(s, "INSERT INTO clinics(id, name, created_at) VALUES('alta','Alta','2026-01-01T00:00:00Z')")
        _sql(s, "INSERT INTO card_codes(code, clinic_id, created_at) VALUES('ABCDEF','alta','2026-01-01T00:00:00Z')")
        for size, lang in (("a6", "ro"), ("a5", "ru")):
            printed = urllib.parse.urlsplit(_read(_qr(_bytes(c, f"/cont/qr.pdf?f={size}&limba={lang}"))[0]))
            hit = re.search(rule[1], printed.path)
            to = urllib.parse.urlsplit(rule[2].replace("{re.card.1}", hit[1] if hit else "-"))
            page = anon.get(f"{to.path}?{to.query}")
            seen = re.search(r"data-scan='([^']*)'", page.body)
            res.ok(f"{size} {lang}: адрес с наклейки ведёт на страницу этой клиники",
                   (printed.netloc, to.netloc, to.query, page.status) == ("v.dentpilot.md", "cloud.dentpilot.md", "s=qr", 200)
                   and FORM["name"] in page.body and FORM["addr_ro"] in page.body and seen is not None,
                   f"{printed} {to} {page.status}")
            was = re.findall(r"<b>(\d+)</b>scanări", _block(c))
            r = anon.post(beacon[1], headers={"Origin": s.url}, c=seen[1] if seen else "")
            res.check(f"{size} {lang}: скан прибавил один в блоке кабинета",
                      (r.status, [int(n) + 1 for n in was]), (204, [int(n) for n in re.findall(r"<b>(\d+)</b>scanări", _block(c))]))
        res.check("счёт — только у этой клиники", _sql(s, "SELECT clinic_id, scans FROM qr_stats"), [(cid, 2)])


def suite_takes(res: Result) -> None:
    """Приём заявок включён в одном месте: каталог, лист и кабинет отвечают одинаково."""
    with _switched(True) as env:
        for says in (False, True):
            with pathlib.Path(env["PYTHONPATH"], "sitecustomize.py").open("a", encoding="utf-8") as f:
                f.write(f"app.catalog.takes = lambda con, clinic, now: {says}\n")
            with Server(env=env) as s:
                c = _enter(s, DIRECTOR)
                _visible(s, c, _register(s, c))
                b = _block(c)
                res.check(f"заявки {says}: каталог", [x["cereri"] for x in json.loads(c.get("/v1/catalog").body)["clinics"]], [says])
                res.check(f"заявки {says}: строка о заявке на листе", _has(_bytes(c, "/cont/qr.pdf"), ASK[0]) == [], says)
                res.check(f"заявки {says}: кабинет — обещание, предупреждение, счёт заявок",
                          ("cerere de programare" in b, "Autocolantul se descarcă fără rândul" in b, "cereri după scanare" in b),
                          (says, not says, says))


def suite_off(res: Result) -> None:
    with _switched(False) as env, Server(env=env) as s:
        c = _enter(s, DIRECTOR)
        cid = _register(s, c)
        c.get("/cont")
        before = c.get("/cont").body
        _sql(s, "INSERT INTO clinic_cards(clinic_id, name, city, addr_ro, phone, shown, review, edited_at) "
                "VALUES(?,'Ascunsa','Chișinău','str. X','022000012',1,'ok','2026-12-24T00:00:00Z')", cid)
        _sql(s, "INSERT INTO card_codes(code, clinic_id, created_at) VALUES('ABCDEF',?,'2026-12-24T00:00:00Z')", cid)
        _sql(s, "INSERT INTO qr_stats(clinic_id, month, scans) VALUES(?,'2026-12',3)", cid)
        res.ok("раздел выключен: кабинет байт в байт прежний, о QR ни слова",
               c.get("/cont").body == before and "QR-ul clinicii" not in before and "/cont/qr." not in before)
        res.check("раздел выключен: адреса файлов — 404, со входом и без",
                  [x.get(p).status for x in (c, Client(s.url)) for p in ("/cont/qr.pdf", "/cont/qr.png", "/cont/qr.pdf?f=card")], [404] * 6)
