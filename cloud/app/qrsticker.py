"""QR клиники: наклейка A6 и A5 в PDF (RO, RU), PNG одного кода и числа для кабинета."""
from __future__ import annotations

import sqlite3
import struct
import unicodedata
import zlib
from datetime import datetime

import qrcodegen

from . import catalog, pdf, sms

# не config.LINK_HOST: описка в окружении напечаталась бы на наклейках, а напечатанное не исправить
URL = "https://v.dentpilot.md/c/"
QUIET = 4                       # поле вокруг кода в модулях, ISO/IEC 18004
MM = 72 / 25.4
SIZES = {"a6": (105, 148), "a5": (148, 210)}
LANGS = ("ro", "ru")
PNG_SCALE, PNG_DPM = 32, 23622  # точек на модуль и на метр (600 dpi): без пересчёта код печатается около 4 см
MONTHS = 6
# (кегль для A6, предел строк): шапка растёт за счёт кода, поэтому длинный текст сперва мельчает
NAME_STEPS = ((20, 2), (18, 2), (16, 2), (14, 2), (13, 3), (11, 3), (10, 3), (9, 4))
LINE_STEPS = ((10, 2), (9, 2), (8, 2), (7.5, 4), (6.5, 4), (5.5, 5))
ROW_STEPS = ((10.5, 1), (10, 1), (9.5, 1), (9, 1), (8.5, 1))

T = {"scan": ("Scanați cu camera telefonului", "Наведите камеру телефона"),
     "ask": ("Cereți o programare — și când suntem închiși", "Оставьте заявку — даже когда мы закрыты"),
     "call": ("Sunați-ne", "Позвоните нам"),
     "way": ("Vedeți cum ajungeți la noi", "Узнайте, как к нам добраться"),
     "hours": ("Vedeți programul de lucru", "Посмотрите часы работы"),
     "free": ("Fără aplicație de instalat și fără cont.", "Без установки и без регистрации."),
     "sign": ("Clinică parteneră", "Клиника-партнёр")}

# значки 24x24 и знак 256x256 операторами PDF: контуры те же, что в кабинете и программе
_ICON = {
    "scan": "5 4 m 9 4 l 9.55 4 10 4.45 10 5 c 10 9 l 10 9.55 9.55 10 9 10 c 5 10 l 4.45 10 4 9.55 4 9 c 4 5 l "
            "4 4.45 4.45 4 5 4 c h 15 4 m 19 4 l 19.55 4 20 4.45 20 5 c 20 9 l 20 9.55 19.55 10 19 10 c 15 10 l "
            "14.45 10 14 9.55 14 9 c 14 5 l 14 4.45 14.45 4 15 4 c h 5 14 m 9 14 l 9.55 14 10 14.45 10 15 c 10 19 l "
            "10 19.55 9.55 20 9 20 c 5 20 l 4.45 20 4 19.55 4 19 c 4 15 l 4 14.45 4.45 14 5 14 c h "
            "14 14 m 16 14 l 16 16 l 14 16 l h 18 18 m 20 18 l 20 20 l 18 20 l h 14 18 m 14 20 l 18 14 m 20 14 l",
    "ask": "6 5 m 18 5 l 19.38 5 20.5 6.12 20.5 7.5 c 20.5 18 l 20.5 19.38 19.38 20.5 18 20.5 c 6 20.5 l "
           "4.62 20.5 3.5 19.38 3.5 18 c 3.5 7.5 l 3.5 6.12 4.62 5 6 5 c h 3.5 10 m 20.5 10 l 8.5 3 m 8.5 7 l "
           "15.5 3 m 15.5 7 l",
    "call": "6.6 3.8 m 9.2 3.8 l 10.6 7.9 l 8.6 9.2 l 9.81 11.97 12.03 14.19 14.8 15.4 c 16.1 13.4 l 20.2 14.8 l "
            "20.2 17.4 l 20.2 17.95 19.98 18.47 19.58 18.85 c 19.18 19.23 18.65 19.43 18.1 19.4 c "
            "11.16 18.28 5.72 12.84 4.6 5.9 c 4.57 5.35 4.77 4.82 5.15 4.42 c 5.53 4.02 6.05 3.8 6.6 3.8 c h",
    "way": "12 21 m 12 21 5.5 15.4 5.5 10 c 5.5 6.41 8.41 3.5 12 3.5 c 15.59 3.5 18.5 6.41 18.5 10 c "
           "18.5 15.4 12 21 12 21 c h 9.6 10 m 9.6 8.67 10.67 7.6 12 7.6 c 13.33 7.6 14.4 8.67 14.4 10 c "
           "14.4 11.33 13.33 12.4 12 12.4 c 10.67 12.4 9.6 11.33 9.6 10 c h",
    "hours": "3.5 12 m 3.5 7.31 7.31 3.5 12 3.5 c 16.69 3.5 20.5 7.31 20.5 12 c 20.5 16.69 16.69 20.5 12 20.5 c "
             "7.31 20.5 3.5 16.69 3.5 12 c h 12 7.5 m 12 12 l 15 14 l"}
_TOOTH = ("82.72 42.48 m 60.64 42.48 42.4 60.72 42.4 84.72 c 42.4 102.96 50.08 115.44 55.84 129.84 c "
          "62.56 146.16 65.44 172.08 73.12 193.2 c 76 201.84 87.52 201.84 90.4 193.2 c 96.16 174.96 98.08 154.8 105.76 143.28 c "
          "111.52 134.64 122.08 134.64 127.84 143.28 c 135.52 154.8 137.44 174.96 143.2 193.2 c "
          "146.08 201.84 157.6 201.84 160.48 193.2 c 168.16 172.08 171.04 146.16 177.76 129.84 c "
          "183.52 115.44 191.2 102.96 191.2 84.72 c 191.2 60.72 172.96 42.48 150.88 42.48 c "
          "140.32 42.48 132.64 47.28 121.12 47.28 c 109.6 47.28 101.92 42.48 90.4 42.48 c h")
_SWOOSH = ("4 160 m 22.2 158.8 l 40.8 156.2 l 59.9 152.7 l 79.2 148.2 l 98.7 142.7 l 118.3 136.4 l 137.8 129.2 l "
           "157.1 121.1 l 176.1 112.1 l 194.7 102.3 l 212.8 91.7 l 230.3 80.3 l 244.7 69.9 l 235.3 58.1 l 221.9 68.8 l "
           "205.5 80.5 l 188.4 91.6 l 170.7 102 l 152.6 111.6 l 134.1 120.4 l 115.3 128.5 l 96.4 135.7 l 77.5 142.2 l "
           "58.7 147.8 l 40.1 152.6 l 21.8 156.6 l 4 160 l h")
_HEAD = "210.7 52.8 m 272.9 37.9 l 244.3 95.1 l 240 64 l h"


def _hex(s: str) -> tuple:
    return tuple(int(s[i:i + 2], 16) / 255 for i in (0, 2, 4))


INK, GREY, WHITE, BLACK = _hex("16232B"), _hex("4A5A63"), (1, 1, 1), (0, 0, 0)
BAND, TEAL, NAVY, FOOT, RULE = _hex("0B7F6F"), _hex("0E9F8A"), _hex("1E3A8A"), _hex("F1F5F4"), _hex("DCE3E6")


def matrix(code: str) -> list[list[bool]]:
    """Модули кода адреса клиники без полей; коррекция Q — наклейку на двери царапают и моют."""
    q = qrcodegen.QrCode.encode_text(URL + code, qrcodegen.QrCode.Ecc.QUARTILE)
    side = range(q.get_size())
    return [[q.get_module(x, y) for x in side] for y in side]


def png(code: str) -> bytes:
    """Один код с полями: чёрное на белом, бит на точку."""
    m = matrix(code)
    n = len(m) + 2 * QUIET
    blank = [False] * n
    side = [False] * QUIET
    rows = [blank] * QUIET + [side + r + side for r in m] + [blank] * QUIET
    raw = b"".join(
        (b"\0" + int("".join(("0" if dark else "1") * PNG_SCALE for dark in r), 2).to_bytes(n * PNG_SCALE // 8, "big"))
        * PNG_SCALE for r in rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n * PNG_SCALE, n * PNG_SCALE, 1, 0, 0, 0, 0))
            + chunk(b"pHYs", struct.pack(">IIB", PNG_DPM, PNG_DPM, 1)) + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def _runs(m: list[list[bool]]) -> str:
    """Модули одним контуром, подряд идущие в строке — одним прямоугольником: между отдельными видны щели."""
    out = []
    for y, row in enumerate(m):
        x = 0
        while x < len(row):
            end = x
            while end < len(row) and row[end]:
                end += 1
            if end > x:
                out.append(f"{x} {y} {end - x} 1 re")
            x = end + 1
    return " ".join(out)


def _box(w: float, h: float, r: float, top: bool = True, bottom: bool = True) -> str:
    """Прямоугольник w x h со скруглением r сверху и снизу."""
    a, b, c = r if top else 0, r if bottom else 0, 0.4477
    return (f"{a:.3f} 0 m {w - a:.3f} 0 l {w - a * c:.3f} 0 {w:.3f} {a * c:.3f} {w:.3f} {a:.3f} c "
            f"{w:.3f} {h - b:.3f} l {w:.3f} {h - b * c:.3f} {w - b * c:.3f} {h:.3f} {w - b:.3f} {h:.3f} c "
            f"{b:.3f} {h:.3f} l {b * c:.3f} {h:.3f} 0 {h - b * c:.3f} 0 {h - b:.3f} c "
            f"0 {a:.3f} l 0 {a * c:.3f} {a * c:.3f} 0 {a:.3f} 0 c h")


def _lines(d: pdf.Document, s: str, size: float, w: float, bold: bool) -> list[str]:
    """Перенос по обычным пробелам (неразрывный держит); слово шире строки режется по знакам."""
    out, cur = [], ""
    for word in s.split(" "):
        cand = f"{cur} {word}" if cur else word
        if d.width(cand, size, bold) <= w:
            cur = cand
            continue
        if cur:
            out.append(cur)
        cur = ""
        for ch in word:
            if cur and d.width(cur + ch, size, bold) > w:
                out.append(cur)
                cur = ""
            cur += ch
    return out + [cur] if cur else out


def _fit(d: pdf.Document, s: str, w: float, steps: tuple, k: float, bold: bool = False) -> tuple[float, list[str]]:
    """Первая ступень (кегль, предел строк), в которую входит текст; ни одна — последний кегль, строк сколько есть."""
    size, lines = 0.0, []
    for pt, rows in steps:
        size = pt * k
        lines = _lines(d, s, size, w, bold)
        if len(lines) <= rows:
            break
    return size, lines


def sticker(crd: dict, code: str, size: str, lang: str, takes: bool) -> bytes:
    """Наклейка одним листом PDF; `takes` — принимает ли клиника заявки: без них строки о заявке нет."""
    i = LANGS.index(lang)
    w, h = (v * MM for v in SIZES[size])
    k = SIZES[size][0] / SIZES["a6"][0]
    d = pdf.Document(f"QR {crd['name']} — {size.upper()}", size=(w, h))
    # буква с отдельным знаком («s» и запятая) встала бы криво: pdf.py кладёт знаки подряд
    crd = {f: d.known(unicodedata.normalize("NFC", crd[f])) for f in ("name", "sector", "addr_ro", "addr_ru", "phone")}
    # белое поле 5 мм: офисный принтер не печатает до края листа
    m, r, pad = 5 * MM, 10 * k, 15 * k
    x, inner = m + pad, w - 2 * (m + pad)

    addr = crd["addr_ru"] if lang == "ru" and crd["addr_ru"] else crd["addr_ro"]
    line = "\u00a0· ".join(v for v in (crd["sector"], addr, crd["phone"].replace(" ", "\u00a0")) if v)
    ns, name = _fit(d, crd["name"], inner, NAME_STEPS, k, bold=True)
    ss, sub = _fit(d, line, inner, LINE_STEPS, k)
    head = 13 * k + len(name) * ns * 1.15 + 4 * k + len(sub) * ss * 1.35 + 9 * k
    d.path(_box(w - 2 * m, head, r, bottom=False), m, m, fill=BAND)
    y = m + 13 * k + ns * 0.88
    for s in name:
        d.text(x, y, s, ns, True, WHITE)
        y += ns * 1.15
    y += 4 * k - ns * 0.88 + ss * 0.95
    for s in sub:
        d.text(x, y, s, ss, False, WHITE)
        y += ss * 1.35

    foot = 38 * k
    fy = h - m - foot
    d.path(_box(w - 2 * m, foot, r, top=False), m, fy, fill=FOOT)
    d.line(m, fy, w - m, fy, 0.6 * k, RULE)
    icon = 25 * k
    d.path(_box(256, 256, 68), x, fy + (foot - icon) / 2, icon / 256, fill=TEAL)
    mx, my, mk = x + 32.5 * icon / 256, fy + (foot - icon) / 2 + 44.4 * icon / 256, 0.6901 * icon / 256
    d.path(_TOOTH, mx, my, mk, stroke=WHITE, width=25)
    d.path(_SWOOSH, mx, my, mk, fill=TEAL, stroke=TEAL, width=14)
    d.path(_SWOOSH, mx, my, mk, fill=WHITE)
    d.path(_HEAD, mx, my, mk, fill=WHITE)
    tx = x + icon + 8 * k
    d.text(tx, fy + 15.5 * k, T["sign"][i], 8.5 * k, False, GREY)
    dent = d.text(tx, fy + 28.5 * k, "Dent", 13 * k, True, NAVY)
    d.text(tx + dent, fy + 28.5 * k, "Pilot", 13 * k, True, TEAL)

    rows = [n for n in ("ask", "call", "way", "hours") if takes or n != "ask"]
    step, icon, gap = 17 * k, 14 * k, 21 * k
    rs = min(_fit(d, T[n][i], inner - gap, ROW_STEPS, k, bold=True)[0] for n in rows)
    y = fy - 9 * k
    d.text(x, y, T["free"][i], 8.5 * k, False, GREY)
    y -= 12 * k + len(rows) * step
    qr_bottom = y - 6 * k
    for n in rows:
        d.path(_ICON[n], x, y + (step - icon) / 2, icon / 24, stroke=BAND, width=1.8)
        d.text(x + gap, y + step / 2 + rs * 0.36, T[n][i], rs, True, INK)
        y += step

    y = m + head + 10 * k
    tw = d.width(T["scan"][i], 10.5 * k, True)
    sx = (w - tw - 19 * k) / 2
    d.path(_ICON["scan"], sx, y, icon / 24, stroke=BAND, width=1.8)
    d.text(sx + 19 * k, y + icon / 2 + 3.8 * k, T["scan"][i], 10.5 * k, True, INK)
    y += icon + 7 * k

    cells = matrix(code)
    box = min(qr_bottom - y, inner)
    mod = box / (len(cells) + 2 * QUIET)
    y += (qr_bottom - y - box) / 2
    d.path(_box(box, box, 2.5 * mod), (w - box) / 2, y, fill=WHITE, stroke=BAND, width=1.5 * k)
    d.path(_runs(cells), (w - box) / 2 + QUIET * mod, y + QUIET * mod, mod, fill=BLACK)
    return d.build()


def view(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> dict:
    """Блок кабинета: принимает ли клиника заявки, месяц по Кишинёву и счётчики по месяцам, новые первыми."""
    rows = con.execute("SELECT month, scans, cereri FROM qr_stats WHERE clinic_id=? ORDER BY month DESC LIMIT ?",
                       (clinic["id"], MONTHS)).fetchall()
    return {"takes": catalog.takes(con, clinic, now), "month": sms.local(now).strftime("%Y-%m"), "stats": [tuple(r) for r in rows]}


def filename(code: str, size: str = "", lang: str = "") -> str:
    return "-".join(p for p in ("DentPilot-QR", code, size.upper(), lang) if p) + (".pdf" if size else ".png")


def ready(con: sqlite3.Connection, clinic: sqlite3.Row, now: datetime) -> tuple[dict, str, bool] | None:
    """(карточка, код, принимает ли заявки) для печати; None — карточка не видна пациентам: код открывал бы «недоступна»."""
    if catalog.hidden(con, clinic, now):
        return None
    return catalog.card(con, clinic["id"]), catalog.code(con, clinic["id"]), catalog.takes(con, clinic, now)
