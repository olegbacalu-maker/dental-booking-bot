"""Cont de plată клинике после оплаты — PDF из снимка на момент оплаты (docs/dentpilot-2/cloud.md › «Шаг 3»)."""
# виды платежа здесь — строки, равные payments.LICENSE/SMS/SMS_NAME/CABINET: импорт payments отсюда замкнул бы
# круг (payments импортирует этот модуль)
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime

from . import config, db, mail, pdf, sms, tiers

NUMBER_RE = re.compile(r"^DP-\d{4}-\d{6}$")
# продавец — тот же, что в config.BANK; статус — из закона 228/2025
SELLER_FORM = "antreprenor independent (Legea nr. 228/2025)"
TEAL = (0.055, 0.624, 0.541)
GREEN = (0.09, 0.55, 0.3)
GREY = (0.42, 0.45, 0.5)
LIGHT = (0.95, 0.96, 0.97)
INK = (0.1, 0.12, 0.15)
METHOD = {"card": "plată cu cardul (maib)", "transfer": "transfer bancar"}


def filename(number: str) -> str:
    # без диакритики: почтовые программы и браузеры переносят имя как есть
    return f"Cont-de-plata-{number}.pdf"


def _d(ts: str | None) -> str:
    """Отметка UTC из базы → день по Кишинёву dd.mm.yyyy (как видит клиника)."""
    at = db.parse_ts(ts)
    return sms.local(at).strftime("%d.%m.%Y") if at else ""


def money(v: int | float) -> str:
    """5489 → «5 489,00»: разряды пробелом, копейки запятой — как в банковских документах РМ."""
    whole, frac = f"{float(v):.2f}".split(".")
    groups = []
    while whole:
        groups.insert(0, whole[-3:])
        whole = whole[:-3]
    return " ".join(groups) + "," + frac


def _titlu(tier: str, copie: int) -> str:
    """Абонемент строкой документа; с опцией — её именем и числом людей вместо перечня модулей варианта."""
    if not copie:
        return f"Abonament {tiers.NAME[tier]} ({tiers.WHAT[tier]})"
    return f"Abonament {tiers.NAME[tier]}, cu {mail.OPTIUNEA_COPIA}, {mail.persoane(copie)}"


def item_for(con: sqlite3.Connection, p: sqlite3.Row, period: tuple[datetime, datetime] | None = None, rest: tuple[str, str] | None = None) -> dict:
    """Предмет платежа строкой документа: `period` — срок абонемента (от, до), если известен; `rest` — (что куплено, за сколько) у остатка опции."""
    kind = p["kind"] if "kind" in p.keys() else "license"
    if kind == "sms":
        return {"title": "Pachet SMS DentPilot", "detail": f"{p['sms_units']} SMS — remindere pentru pacienți"}
    if kind == "sms_name":
        row = con.execute("SELECT sender FROM sms_accounts WHERE clinic_id=?", (p["clinic_id"],)).fetchone()
        name = (row["sender"] if row else "") or "—"
        return {"title": "Nume de expeditor SMS", "detail": f"«{name}» — un an"}
    if kind == "copie":
        what, left = rest or (mail.OPTIUNEA_COPIA, "")
        return {"title": what[0].upper() + what[1:],
                "detail": f"{mail.persoane(int(p['copie']))}, {left + ', ' if left else ''}până la {mail.ro_date(p['copie_to'])}"}
    # абонемент — с вариантом (tiers.py): «Abonament DentPilot Plus (cu modulul SMS)»,
    # срок и период; платежи до шага 15 миграций — Plus
    months = int(p["months"] or 0)
    tier = p["tier"] if "tier" in p.keys() and p["tier"] in tiers.TIERS else tiers.PLUS
    detail = f"{months} {'lună' if months == 1 else 'luni'}"
    if period:
        detail += (f", perioada {sms.local(period[0]).strftime('%d.%m.%Y')} – "
                   f"{sms.local(period[1]).strftime('%d.%m.%Y')}")
    return {"title": _titlu(tier, int(p["copie"])), "detail": detail}


def line_item(clinic: sqlite3.Row, line: sqlite3.Row, period: tuple[datetime, datetime] | None = None) -> dict:
    """Строка общей ноты строкой документа: вариант, клиника и адрес, срок и период, сумма."""
    tier = line["tier"] if line["tier"] in tiers.TIERS else tiers.PLUS
    months = int(line["months"] or 0)
    detail = f"{clinic['name']}" + (f", {clinic['address']}" if clinic["address"] else "")
    detail += f" — {months} {'lună' if months == 1 else 'luni'}"
    if period:
        detail += (f", perioada {sms.local(period[0]).strftime('%d.%m.%Y')} – "
                   f"{sms.local(period[1]).strftime('%d.%m.%Y')}")
    return {"title": _titlu(tier, int(line["copie"])), "detail": detail,
            "amount": int(line["amount"]), **({"copie": int(line["copie"])} if line["copie"] else {})}


def _group_items(con: sqlite3.Connection, payment_id: int) -> list[dict]:
    rows = con.execute("SELECT l.*, c.name, c.address FROM payment_lines l JOIN clinics c ON c.id = l.clinic_id "
                       "WHERE l.payment_id=? ORDER BY c.created_at, c.rowid", (payment_id,)).fetchall()
    return [line_item(r, r) for r in rows]


def summary(row: sqlite3.Row) -> str:
    """Оплата строками для письма после оплаты — из того же снимка, что PDF: № заказа,
    предмет и период, сумма и валюта, дата, способ, поставщик и сайт (требование maib к
    письму клиенту; docs.maibmerchants.md › requirements)."""
    d = json.loads(row["data"])
    s, it = d["seller"], d["item"]
    seller = ", ".join(x for x in (s.get("name"), SELLER_FORM) if x)
    site = config.SITE_URL.rstrip("/").split("//", 1)[-1]
    lines = "".join(f"    · {x['title']} — {x['detail']}: {money(x['amount'])} {d['currency']}\n"
                    for x in d.get("items") or [])
    return ("Plata a fost primită:\n"
            f"  Comanda nr.: {d['number']}\n"
            f"  Ce ați plătit: {it['title']}, {it['detail']}\n{lines}"
            f"  Suma: {money(d['amount'])} {d['currency']}\n"
            f"  Data plății: {_d(d['paid_at'])}\n"
            f"  Plătit prin: {METHOD.get(d['paid_via'], d['paid_via'])}\n"
            f"  Furnizor: {seller} · {site}\n")


def get(con: sqlite3.Connection, payment_id: int) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM receipts WHERE payment_id=?", (payment_id,)).fetchone()


def by_number(con: sqlite3.Connection, number: str) -> sqlite3.Row | None:
    if not NUMBER_RE.match(number or ""):
        return None
    return con.execute("SELECT * FROM receipts WHERE number=?", (number,)).fetchone()


def create(con: sqlite3.Connection, payment_id: int, who: str,
           period: tuple[datetime, datetime] | None = None, items: list[dict] | None = None,
           rest: tuple[str, str] | None = None) -> sqlite3.Row:
    """Снимок оплаченного платежа, один раз (`items` — строки общей ноты); неоплаченный — ValueError('not_paid')."""
    have = get(con, payment_id)
    if have is not None:
        return have
    p = con.execute("SELECT * FROM payments WHERE id=?", (payment_id,)).fetchone()
    if p is None or p["status"] != "paid":
        raise ValueError("not_paid")
    c = con.execute("SELECT * FROM clinics WHERE id=?", (p["clinic_id"],)).fetchone()
    b = config.BANK
    group = (p["kind"] if "kind" in p.keys() else "") == "cabinet"
    if group:
        items = items if items is not None else _group_items(con, payment_id)
    data = {
        "number": p["reference"], "issued_at": p["paid_at"] or db.now_iso(),
        "seller": {"name": b["beneficiary"], "form": SELLER_FORM, "idno": b["code"], "iban": b["iban"],
                   "bank": b["bank"], "address": config.SELLER_ADDRESS,
                   "email": config.SUPPORT_EMAIL, "phone": config.SUPPORT_PHONE},
        "buyer": {"name": c["name"], "idno": c["idno"], "address": c["address"], "email": c["email"]},
        "item": ({"title": "Abonament DentPilot — notă comună",
                  "detail": f"{len(items)} {'clinică' if len(items) == 1 else 'clinici'}"} if group
                 else item_for(con, p, period, rest)),
        "amount": int(p["amount"]), "currency": p["currency"] or "MDL",
        "paid_at": p["paid_at"], "paid_via": p["paid_via"] or "transfer", "reference": p["reference"],
        "kind": p["kind"] if "kind" in p.keys() else "license",
    }
    if group:
        data["items"] = items
    # без строки в журнале: документ — следствие payment_paid, а не отдельное действие
    # (test_payments держит последовательность журнала оплаты)
    con.execute("INSERT INTO receipts(payment_id, clinic_id, number, issued_at, data) VALUES(?,?,?,?,?)",
                (payment_id, p["clinic_id"], data["number"], data["issued_at"],
                 json.dumps(data, ensure_ascii=False)))
    return get(con, payment_id)


def ensure(con: sqlite3.Connection, payment: sqlite3.Row, who: str) -> sqlite3.Row | None:
    """Документ оплаченного платежа; для оплаченных до таблицы — снимок сейчас.
    None — платёж не оплачен."""
    if payment["status"] != "paid":
        return None
    return create(con, payment["id"], who)


def _split(tall: list[float], gap: float, start: float, again: float, tail: float, h: float) -> list[list[int]]:
    """Номера строк по листам: первая — на высоте `start`, на продолжении — `again`; `tail` — высота итога с примечаниями."""
    if start + sum(tall) + gap * (len(tall) - 1) + tail <= h - 12:
        return [list(range(len(tall)))]
    low = h - 48            # ниже — номер листа
    pages, y = [[]], start
    for i, t in enumerate(tall):
        # итог не уходит на новый лист один: с ним едет последняя строка
        if pages[-1] and y + t + (tail if i == len(tall) - 1 else 0) > low:
            pages.append([])
            y = again
        pages[-1].append(i)
        y += t + gap
    return pages if y - gap + tail <= low else [*pages, []]


def render(row: sqlite3.Row) -> bytes:
    """PDF из снимка на листах A4: шапка, стороны, таблица, итог, отметка об оплате, примечания."""
    d = json.loads(row["data"])
    s, b, it = d["seller"], d["buyer"], d["item"]
    doc = pdf.Document(f"Cont de plată {d['number']} — DentPilot")
    L, R = 48.0, doc.w - 48.0
    width = R - L
    # шапка: бренд слева, отметка ACHITAT справа
    doc.text(L, 64, "DentPilot", 20, bold=True, color=TEAL)
    doc.text(L, 80, "program de evidență pentru clinica stomatologică · dentpilot.md", 8.5, color=GREY)
    doc.rect(R - 96, 46, 96, 26, (0.89, 0.96, 0.92))
    doc.text(R - 48, 64, "ACHITAT", 12, bold=True, color=GREEN, align="center")
    doc.text(R, 92, f"Data: {_d(d['issued_at'])}", 9.5, color=GREY, align="right")
    doc.text(L, 122, f"Cont de plată nr. {d['number']}", 17, bold=True, color=INK)
    doc.line(L, 134, R, 134, 0.8, TEAL)
    # стороны
    col = width / 2 - 12
    y0 = 158.0
    doc.text(L, y0, "FURNIZOR", 8, bold=True, color=GREY)
    doc.text(L + col + 24, y0, "BENEFICIAR", 8, bold=True, color=GREY)
    y = y0 + 16
    y = doc.paragraph(L, y, s["name"] or "—", 11, col, bold=True, color=INK)
    for line in (s["form"], f"IDNO {s['idno']}" if s["idno"] else "",
                 f"IBAN {s['iban']}" if s["iban"] else "", f"Banca: {s['bank']}" if s["bank"] else "",
                 s["address"], f"{s['email']} · {s['phone']}"):
        if line:
            y = doc.paragraph(L, y, line, 9.5, col, color=INK)
    y_left = y
    x2, y = L + col + 24, y0 + 16
    y = doc.paragraph(x2, y, b["name"] or "—", 11, col, bold=True, color=INK)
    for line in (f"IDNO {b['idno']}" if b["idno"] else "IDNO —", b["address"], b["email"]):
        if line:
            y = doc.paragraph(x2, y, line, 9.5, col, color=INK)
    y = max(y, y_left) + 14
    # таблица
    # колонки: Nr | Denumire | Cant. | Preț | Suma — правые края числовых колонок
    # с запасом: ширина «5 489,00» (10 pt) ≈ 34 pt, шапки «Preț, MDL» (8.5 pt) ≈ 38 pt
    name_x, name_end, qty_r, price_r, sum_r = L + 28, L + 310, L + 352, L + 424, R - 4

    def heads(y: float) -> float:
        doc.rect(L, y - 12, width, 20, LIGHT)
        doc.text(L + 4, y + 2, "Nr.", 8.5, bold=True, color=GREY)
        doc.text(name_x, y + 2, "Denumirea serviciului", 8.5, bold=True, color=GREY)
        doc.text(qty_r, y + 2, "Cant.", 8.5, bold=True, color=GREY, align="right")
        doc.text(price_r, y + 2, "Preț, MDL", 8.5, bold=True, color=GREY, align="right")
        doc.text(sum_r, y + 2, "Suma, MDL", 8.5, bold=True, color=GREY, align="right")
        return y + 26

    amount = money(d["amount"])
    # строки: общая нота кабинета — по клинике на строку, иначе одна
    rows = d.get("items") or [{"title": it["title"], "detail": it["detail"], "amount": d["amount"]}]
    # имя опции удлиняет строку: мельче и плотнее, чтобы нота с ней занимала не больше места, чем без неё
    big, small, lead, gap = (8.5, 8, 1.25, 13) if len(rows) > 1 and any(x.get("copie") for x in rows) else (10, 9, 1.4, 18)
    notes = (
        "Furnizorul activează în regimul fiscal al antreprenorului independent (Legea nr. 228/2025) și nu "
        "emite factură fiscală; prezentul cont, împreună cu extrasul bancar al plății, confirmă serviciul și plata.",
        "Document generat electronic de DentPilot Cloud și valabil fără semnătură și ștampilă. Îl găsiți oricând "
        f"în contul clinicii, {config.BASE_URL.rstrip('/')}/cont.",
    )
    tall = [len(doc.wrap(x["title"], big, name_end - name_x, True)) * big * lead + len(doc.wrap(x["detail"], small, name_end - name_x)) * small * lead + 4
            for x in rows]
    # от черты последней строки до последней строки примечаний — теми же шагами, какими они рисуются ниже
    tail = 22 + 16 + 26 + 56 + sum(len(doc.wrap(n, 8.5, width)) * 8.5 * 1.4 + 4 for n in notes) - 8.5 * 1.4 - 4
    top = 92.0          # шапка таблицы на листе-продолжении
    pages = _split(tall, gap, y + 26, top + 26, tail, doc.h)
    for k, here in enumerate(pages, 1):
        if k > 1:
            doc.next_page()
            doc.text(L, 56, f"Cont de plată nr. {d['number']} — continuare", 12, bold=True, color=INK)
            doc.line(L, 66, R, 66, 0.8, TEAL)
            y = top
        if len(pages) > 1:
            doc.text(R, doc.h - 24, f"Cont de plată nr. {d['number']} · pagina {k} din {len(pages)}", 8.5, color=GREY, align="right")
        if here:
            y = heads(y)
        for i in here:
            x = rows[i]
            each = money(x["amount"])
            doc.text(L + 4, y, str(i + 1), 10, color=INK)
            doc.text(qty_r, y, "1", 10, color=INK, align="right")
            doc.text(price_r, y, each, 10, color=INK, align="right")
            doc.text(sum_r, y, each, 10, bold=True, color=INK, align="right")
            y = doc.paragraph(name_x, y, x["title"], big, name_end - name_x, bold=True, color=INK, leading=big * lead)
            y = doc.paragraph(name_x, y, x["detail"], small, name_end - name_x, color=GREY, leading=small * lead)
            y += 4
            doc.line(L, y, R, y, 0.6, (0.8, 0.82, 0.85))
            y += gap if i != here[-1] else 0
    y += 22
    total = f"{amount} {d['currency']}"
    doc.text(sum_r, y, total, 13, bold=True, color=INK, align="right")
    doc.text(sum_r - doc.width(total, 13, True) - 10, y, "Total de plată:", 11, color=INK, align="right")
    y += 16
    doc.text(R - 4, y, "Fără TVA — furnizorul nu este plătitor de TVA.", 8.5, color=GREY, align="right")
    # отметка об оплате
    y += 26
    doc.rect(L, y - 14, width, 40, (0.89, 0.96, 0.92))
    doc.text(L + 12, y + 2, f"Achitat la {_d(d['paid_at'])} prin {METHOD.get(d['paid_via'], d['paid_via'])}.",
             10.5, bold=True, color=GREEN)
    doc.text(L + 12, y + 17, f"Referința plății: {d['reference']}. Serviciul este prestat; plata a fost primită integral.",
             9, color=INK)
    # примечания
    y += 56
    for note in notes:
        y = doc.paragraph(L, y, note, 8.5, width, color=GREY) + 4
    return doc.build()


def attachment(con: sqlite3.Connection, payment: sqlite3.Row, who: str) -> tuple[str, bytes] | None:
    """(имя файла, PDF) для письма об оплате или None — платёж не оплачен."""
    row = ensure(con, payment, who)
    if row is None:
        return None
    return filename(row["number"]), render(row)
