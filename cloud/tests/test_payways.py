"""Знаки способов оплаты: официальные файлы своего сервера, ряд у каждой оплаты картой и только при включённой карте."""
import ast
import re
import sys

from harness import CLOUD, Client, Result

sys.path.insert(0, str(CLOUD))
from app import mail, payways, views  # noqa: E402
from test_branches import DIRECTOR, _add, _enter, _letters, _register  # noqa: E402
from test_maib import FakeMaib  # noqa: E402
from test_plata_copie import _pe, _srv  # noqa: E402

NAMES = ["maib", "Visa", "Mastercard", "Google Pay", "Apple Pay", "MIA"]
CARD = "name='method' value='card'"
ROW = "class='pay-ways'"
SIGN = {"google-pay": 400}      # высота самого знака, когда вокруг него в файле пустое поле
SHOP = {"DP_SMS_OFFERED": "1", "DP_SMSMD_TOKEN": "t", "DP_SMSMD_BASE_URL": "http://127.0.0.1:9", "DP_SMS_PACKS": "100:50,500:200",
        "DP_SMS_NAME_PRICE": "77"}


def _canvas(name: str, raw: bytes) -> tuple:
    if name.endswith(".png"):
        return int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
    box = re.search(rb'viewBox="0 0 ([\d.]+) ([\d.]+)"', raw)
    return tuple(round(float(x), 2) for x in box.groups())


def _strays(sources: dict) -> list:
    """Поле `method` или слова «cu cardul» на кнопке мимо `_online` и `_buttons`: такая кнопка осталась бы без ряда."""
    bad = []
    for name, text in sources.items():
        spans = [(n.name, n.lineno, n.end_lineno) for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef)]
        for no, line in enumerate(text.splitlines(), 1):
            if (re.search(r"<button[^>]*name=['\"]method['\"]", line) or '"Plătește cu cardul"' in line) and not any(
                    name == "views.py" and f in ("_online", "_buttons") and a <= no <= b for f, a, b in spans):
                bad.append(f"{name}:{no}")
    return bad


def suite_files(res: Result) -> None:
    """Знаки без сервера: файлы, холсты, размер на экране, названия; кнопка оплаты картой рождается в одном месте."""
    raw = {key: payways.data(key) for key in payways.MARKS}
    res.check("в папке знаков — только те, что в ряду", sorted(p.name for p in payways.ASSETS.iterdir()),
              sorted(m[0] for m in payways.MARKS.values()))
    res.check("холст каждого знака — тот, по которому считан его размер", {k: _canvas(m[0], raw[k]) for k, m in payways.MARKS.items()},
              {k: m[2] for k, m in payways.MARKS.items()})
    res.ok("в файлах SVG нет скриптов и чужих адресов", not [k for k, b in raw.items() if re.search(rb"<script|\son\w+=|href=", b)])
    row = payways.row()
    res.check("ряд: шесть знаков по порядку, у каждого название", re.findall(r"alt='([^']+)'", row), NAMES)
    res.ok("знаки — со своего сервера", len(re.findall(rf"src='{payways.PATH}/[\w-]+\?v=\w+'", row)) == 6 and "://" not in row, row)
    drawn = {}
    for key, tall in zip(payways.MARKS, re.findall(r"height:([\d.]+)px", row), strict=True):
        h = payways.MARKS[key][2][1]
        drawn[key] = round(float(tall) * SIGN.get(key, h) / h)
    res.check("на экране все знаки одной высоты, MIA — не ниже 24 px", drawn, dict.fromkeys(payways.MARKS, 24))
    res.ok("ряд — не кнопки и не ссылки", not re.search(r"<(a|button|input)\b|onclick|tabindex", row))
    res.ok("карта включена — ряд один, выключена — ряда нет",
           views._buttons(True, "Transfer bancar").count(ROW) == 1 and ROW not in views._buttons(False, "Transfer bancar"))
    parts = [views._buttons(True, "Transfer bancar").find(x) for x in (ROW, CARD, "value='transfer'", mail.CARD_LINE)]
    res.ok("порядок: знаки, кнопка карты, перевод, строка о странице банка", -1 not in parts and parts == sorted(parts), repr(parts))
    res.check("строка о странице банка называет каждый знак ряда", [n for n in NAMES if n not in mail.CARD_LINE], [])
    src = {p.name: p.read_text(encoding="utf-8") for p in (CLOUD / "app").glob("*.py")}
    res.ok("якорь: кнопка оплаты картой в исходниках нашлась", '"Plătește cu cardul"' in src["views.py"] and "<button class=" in src["views.py"])
    res.check("кнопки оплаты картой рисует только views._buttons", _strays(src), [])


def _forms(page: str) -> list:
    """[(адрес формы, рядов в ней до кнопки карты)] у форм с оплатой картой."""
    return [(re.search(r"action='([^']*)'", f).group(1), f.split(CARD)[0].count(ROW)) for f in re.findall(r"<form\b.*?</form>", page, re.S) if CARD in f]


def _doors(s, cab, anon) -> dict:
    """Все страницы с оплатой картой: до нот и с ожидающими нотами; каждой — её формы."""
    main = _register(s, cab)
    cab.post("/cont/telefon/acord", acord="1", versiune="27.12.2026")
    _pe(s, main, 75)
    cab.post("/cont/sms/nume", name="Zambet")
    pages = {"кабинет до нот": cab.get("/cont").body}
    cab.post("/cont/telefon/nota", copie="5", terms="1")
    cab.post("/cont/sms/nota", pack="100", terms="1")
    cab.post("/cont/sms/nota", name="1", terms="1")
    _pe(s, main, 10, copie=5)
    cab.post("/cont/nota", months="1", tier="plus", terms="1", copie="5")
    pages["кабинет с нотами"] = cab.get("/cont").body
    urls = [re.search(r"/plata/[\w.\-]+", x[2]) for x in _letters(s)]
    pages["/plata"] = anon.get([u for u in urls if u][-1].group(0)).body
    _add(cab, main)
    pages["общая нота: выбор"] = cab.get("/cont/nota-comuna").body
    cab.post("/cont/nota-comuna", terms="1", **{f"t_{main}": "plus", f"m_{main}": "1"})
    pages["общая нота: ждёт"] = cab.get("/cont/nota-comuna").body
    return pages


def suite_pages(res: Result) -> None:
    """По сети: у каждой формы с оплатой картой — ровно один ряд; карта выключена — ни кнопки, ни ряда."""
    fake = FakeMaib()
    try:
        with _srv(**SHOP, **fake.env) as s:
            anon = Client(s.url)
            pages = _doors(s, _enter(s, DIRECTOR), anon)
            forms = {k: _forms(v) for k, v in pages.items()}
            ways = {a for v in forms.values() for a, _ in v}
            res.ok("якорь: оплата картой есть на каждой странице — абонемент, опция, SMS, общая нота, /plata",
                   all(forms.values()) and {"/cont/nota", "/cont/telefon/nota", "/cont/sms/nota", "/cont/nota-comuna"} <= ways, repr(forms))
            res.check("у каждой оплаты картой — ровно один ряд знаков, над кнопкой", [(k, f) for k, v in forms.items() for f in v if f[1] != 1], [])
            res.check("рядов на странице столько же, сколько оплат картой", {k: v.count(ROW) for k, v in pages.items()},
                      {k: len(v) for k, v in forms.items()})
            got = {src: anon.get(src) for src in re.findall(rf"src='({payways.PATH}/[^']+)'", payways.row())}
            res.check("знаки отдаются без входа, своим типом", [(r.status, r.headers.get("Content-Type")) for r in map(_low, got.values())],
                      [(200, payways.MEDIA[m[0][-4:]]) for m in payways.MARKS.values()])
            res.check("незнакомый знак — 404", anon.get(payways.PATH + "/amex").status, 404)
        with _srv(**SHOP) as s:
            pages = _doors(s, _enter(s, DIRECTOR), Client(s.url))
            res.ok("якорь: без карты страницы те же — оплата переводом", all("value='transfer'" in pages[k] for k in ("кабинет до нот", "/plata")))
            res.check("карта выключена — ни кнопки, ни ряда", [k for k, v in pages.items() if CARD in v or ROW in v], [])
    finally:
        fake.close()


def _low(r):
    r.headers = {"Content-Type": next((v for k, v in r.headers.items() if k.lower() == "content-type"), None)}
    return r
