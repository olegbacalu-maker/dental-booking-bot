"""Талон визита: клиника, день, час и QR на страницу визита; A4 или чековая лента."""
from __future__ import annotations

import html
from datetime import datetime

import qrcode
from qrcode.constants import ERROR_CORRECT_M

from ...core import theme
from ...core.pages import fonts_css
from ...core.wa_text import MONTH, address_of, clinic_label, lang_of

# бумагу теряют и находят чужие: о визите на ней только его время, список включающий
FIELDS = ("clinic", "address", "phone", "start", "link")

TEXTS = {
    "ro": {"wait": "Vă așteptăm", "hour": "ora", "phone": "Telefon",
           "qr": "Scanați cu camera telefonului: vizita se deschide pe telefon."},
    "ru": {"wait": "Ждём вас", "hour": "в", "phone": "Телефон",
           "qr": "Наведите камеру телефона: визит откроется на телефоне."},
}
# именительный падеж: `wa_text.WEEKDAY` по-русски отвечает на «когда»
WEEKDAY = {
    "ro": ("Luni", "Marți", "Miercuri", "Joi", "Vineri", "Sâmbătă", "Duminică"),
    "ru": ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"),
}
CLOSED = "Talonul se tipărește doar pentru o programare viitoare, cu pacient"
NO_CODE = "Codul QR nu s-a putut pregăti"

# поля листа нулевые и по бокам: линия отреза идёт во всю ширину, а лента 58 мм не теряет 20 мм
_CSS = """__FONTS__
@page{margin:0}
*{box-sizing:border-box}
body{margin:0;background:#fff;color:#000;font-family:Inter,'Segoe UI',Arial,sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.noprint{display:flex;gap:8px;align-items:center;padding:10px 12mm;font-size:10.5pt}
.noprint button,.noprint a{font:inherit;padding:6px 12px;border:1px solid #999;border-radius:6px;background:#fff;color:#000;text-decoration:none;cursor:pointer}
.t{display:grid;grid-template-columns:1fr 1fr;width:210mm;max-width:100%;min-height:74mm;padding:9mm 0 7mm;border-bottom:.35mm dashed #000}
.a{padding:0 8mm 0 12mm;display:flex;flex-direction:column;min-width:0;overflow-wrap:anywhere}
.c{font-size:13pt;font-weight:700}
.w{font-size:10pt;margin-top:3.5mm}
.d{font-size:16pt;font-weight:700;line-height:1.2}
.h{font-size:27pt;font-weight:800;line-height:1.15;letter-spacing:-.01em}
.p{margin-top:auto;padding-top:3mm;font-size:10.5pt;line-height:1.4}
.q{padding:0 12mm 0 8mm;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}
.q svg{width:37mm;height:37mm;display:block}
.q p{margin:1mm 0 0;font-size:9.5pt;line-height:1.35;max-width:64mm}
.q b{font-size:9.5pt;font-weight:600;margin-top:.8mm}
.t.none{grid-template-columns:1fr}
@media (max-width:120mm){
.t{display:block;min-height:0;padding:5mm 4mm 6mm;border:0;text-align:center}
.a{display:block;padding:0}
.w{margin-top:3mm;font-size:10.5pt}
.d{font-size:14.5pt}
.p{margin-top:2.5mm;padding-top:0}
.q{padding:0;margin-top:3mm}
.q svg{width:46.25mm;height:46.25mm}
.q p,.q b{font-size:10pt}
}
/* последним: выше него `.noprint{display:flex}` вернул бы кнопки на бумагу */
@media print{body{padding:0}.noprint{display:none}}
"""


def qr_svg(link: str) -> str:
    """QR вектором: принтер печатает модули в свою точку, а не растянутую картинку."""
    q = qrcode.QRCode(error_correction=ERROR_CORRECT_M, border=4)
    q.add_data(link)
    m = q.get_matrix()
    path = "".join(f"M{x} {y}h1v1h-1z" for y, row in enumerate(m) for x, on in enumerate(row) if on)
    return f"<svg viewBox='0 0 {len(m)} {len(m)}' shape-rendering='crispEdges'><path d='{path}'/></svg>"


def day_line(lang: str, start: datetime) -> str:
    return f"{WEEKDAY[lang][start.weekday()]}, {start.day} {MONTH[lang][start.month - 1]} {start.year}"


def render(lang, data: dict, back: str, missed: bool = False) -> str:
    """Страница талона; `data` — ровно `FIELDS`, `missed` — код ждали, а его нет: слово на экране, не на бумаге."""
    if set(data) != set(FIELDS):
        raise ValueError(sorted(data))
    lang = lang_of(lang)
    w, e = TEXTS[lang], html.escape
    start, link = data["start"], data["link"]
    phone = " ".join((data["phone"] or "").split())
    foot = [x for x in (address_of(data["address"], lang), f"{w['phone']}: {phone}" if phone else "") if x]
    code = (f"<div class='q'>{qr_svg(link)}<p>{w['qr']}</p><b>{e(link.removeprefix('https://'))}</b></div>" if link else "")
    return (
        f"<!doctype html><html lang='{lang}'><head><meta charset='utf-8'><title>Talon</title>"
        f"<style>{theme.PRINT_PAGE_CSS}{_CSS.replace('__FONTS__', fonts_css())}</style></head><body>"
        "<div class='noprint'><button onclick=\"window.print()\">Tipărește</button>"
        f"<a href=\"{e(back)}\">Înapoi</a>{f'<span>{NO_CODE}</span>' if missed else ''}</div>"
        f"<div class='t{'' if link else ' none'}'><div class='a'><div class='c'>{e(clinic_label(data['clinic'], lang))}</div>"
        f"<div class='w'>{w['wait']}</div><div class='d'>{day_line(lang, start)}</div>"
        f"<div class='h'>{w['hour']} {start:%H:%M}</div><div class='p'>{'<br>'.join(e(x) for x in foot)}</div></div>{code}</div>"
        "</body></html>")
