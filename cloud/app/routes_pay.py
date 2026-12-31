"""Оплата клиники: страница /plata/<ключ> (без входа), callback maib Checkout и возврат браузера /pay/ok|fail."""
from __future__ import annotations

import json
import logging
import sqlite3

from fastapi import APIRouter, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import account, auth, db, maib, payments, paylink, payways, tiers, trial, views, web
from . import terms as terms_mod  # `terms` здесь — поле формы (галочка условий)

log = logging.getLogger("cloud")
router = APIRouter()


@router.get(payways.PATH + "/{key}")
def pay_mark(key: str) -> Response:
    """Знак способа оплаты; адрес несёт отпечаток файла, прежний можно хранить."""
    if key not in payways.MARKS:
        return Response(status_code=404)
    return Response(payways.data(key), media_type=payways.MEDIA[payways.MARKS[key][0][-4:]],
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@router.get(paylink.PATH + "/{pid}", response_class=HTMLResponse)
def pay_link_page(pid: str, msg: str = "") -> Response:
    with db.connect() as con:
        c = paylink.lookup(con, pid)
        if c is None:
            return HTMLResponse(views.pay_link_expired_page(), status_code=410)
        sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (c["id"],)).fetchone()
        # долг клиники за абонемент: своя нота или общая нота кабинета, где она строкой
        pending = payments.debt_of(con, c["id"])
        lines = payments.lines_of(con, pending["id"]) if pending is not None and pending["kind"] == payments.CABINET else []
        opt = payments.forma(con, c, (pending["tier"] if pending is not None else "") or tiers.pick(sub), public=True)
        extra = [x for x in (payments.open_of(con, c["id"], payments.COPIE), payments.open_of(con, c["id"], payments.SMS),
                             payments.open_of(con, c["id"], payments.SMS_NAME)) if x is not None]
    return HTMLResponse(views.pay_link_page(c, sub, pending, pid, msg, card_on=maib.enabled(), sms_notes=extra,
                                            lines=lines, opt=opt))


@router.post(paylink.PATH + "/{pid}", response_class=HTMLResponse)
def pay_link_submit(request: Request, pid: str, months: str = Form("1"), method: str = Form(payments.TRANSFER),
                    idno: str = Form(""), tier: str = Form(""), terms: str = Form(""), copie: str = Form(""),
                    ref: str = Form("")) -> Response:
    """Нота на вариант и срок (картой — сразу к maib) или карта ноты SMS (`ref`); без галочки условий — ничего."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    ip = web.ip(request)
    back = f"{paylink.PATH}/{pid}"
    if paylink.limited(ip):
        return RedirectResponse(f"{back}?msg=limited", status_code=303)
    m = web.months(months)
    idno = "".join(idno.split())
    card = method == payments.CARD and maib.enabled()
    plan, paid = None, "card_paid"
    with payments.outbox() as box, db.connect(immediate=True) as con:
        c = paylink.lookup(con, pid)
        if c is None:
            return HTMLResponse(views.pay_link_expired_page(), status_code=410)
        if m not in payments.MONTHS:
            return RedirectResponse(f"{back}?msg=bad_months", status_code=303)
        if terms != "1":
            return RedirectResponse(f"{back}?msg=need_terms", status_code=303)
        # акт акцепта: галочка страницы оплаты — строка с версией CURRENT; кто — контакт клиники
        # (страница имени не спрашивает); `payments.terms_at` остаётся как был
        terms_mod.record(con, c["id"], terms_mod.CURRENT, c["contact_name"] or "", terms_mod.SRC_PAY, ip)
        if ref:
            note = con.execute("SELECT * FROM payments WHERE reference=? AND clinic_id=? AND status=? AND kind IN (?,?,?)",
                               (ref, c["id"], payments.PENDING, payments.SMS, payments.SMS_NAME, payments.COPIE)).fetchone()
            group = payments.group_of(con, c["id"])
            if note is None and group is not None and group["reference"] == ref:
                note = group                       # общая нота кабинета, где эта клиника
            if note is None:
                return RedirectResponse(f"{back}?msg=note_gone", status_code=303)
            if not card:
                return RedirectResponse(f"{back}?msg=no_card", status_code=303)
            if note["kind"] in (payments.SMS, payments.SMS_NAME):
                paid = "sms_card_paid"             # у ноты SMS срока нет — свои слова «уже оплачено»
            if note["kind"] == payments.COPIE:
                paid, debt = "copie_paid", payments.debt_of(con, c["id"])
                note, outcome = payments.rest_de_platit(con, c, note, "program")
                if outcome != payments.EXISTS:
                    # сумма другая: клиника сперва её видит, потом платит
                    if note is not None:
                        box.add([(True, web.payment_letter(con, c, note, "program"))])
                    if outcome == payments.GRATIS:
                        box.add(web.nota_inlocuita(con, c, debt, "program"))
                    said = {payments.REPLACED: "opt_nou", payments.GRATIS: "opt_gratis"}.get(outcome, "note_gone")
                    return RedirectResponse(f"{back}?msg={said}", status_code=303)
            # галочка стоит перед оплатой ЭТОЙ ноты: время — и в её terms_at (нота SMS из программы
            # заведена без галочки)
            payments.mark_terms(con, note)
            plan = payments.card_plan(con, note, c, ip)
        else:
            if idno and idno != (c["idno"] or ""):
                # ссылку оплаты открывает любой, у кого она есть: IDNO здесь только ЗАПОЛНЯЕТСЯ;
                # записанный меняет кабинет клиники (cont_edit) — за входом
                if c["idno"]:
                    return RedirectResponse(f"{back}?msg=idno_locked", status_code=303)
                if not trial.IDNO_RE.match(idno):
                    return RedirectResponse(f"{back}?msg=bad_idno", status_code=303)
                if account.idno_taken(con, idno, c["id"]):
                    return RedirectResponse(f"{back}?msg=idno_taken", status_code=303)
                con.execute("UPDATE clinics SET idno=? WHERE id=?", (idno, c["id"]))
                db.audit(con, "program", "clinic_edit", c["id"], f"IDNO {idno} (pagina de plată)")
                c = web.clinic(con, c["id"])
            if len(c["idno"] or "") != 13:
                return RedirectResponse(f"{back}?msg=pay_need_idno", status_code=303)
            sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (c["id"],)).fetchone()
            tier, n = tier or tiers.pick(sub), web.oameni(copie)
            try:
                if n and tier in tiers.TIERS and n not in payments.trepte(con, c, tier, public=True):
                    raise ValueError(payments.OPT_ADD)
                p, outcome = payments.choose(con, c, tier, m, "program", copie=n)
            except ValueError as e:
                return RedirectResponse(f"{back}?msg={web.nota_refuz(e)}", status_code=303)
            if outcome != payments.EXISTS:
                # новая нота — письмом и при карте: не дойдёт клиника до оплаты — реквизиты у неё есть
                box.add([(True, web.payment_letter(con, c, p, "program"))])
            if card:
                plan = payments.card_plan(con, p, c, ip)
    if plan is not None:
        return web.card_go(plan, "program", back, paid=paid)
    code = {payments.CREATED: "note_created", payments.REPLACED: "note_replaced"}.get(outcome, "note_exists")
    return RedirectResponse(f"{back}?msg={code}", status_code=303)


def _maib_callback(raw: bytes, signature: str, timestamp: str) -> Response:
    """Сигнал от maib после оплаты. Подпись (заголовки X-Signature и
    X-Signature-Timestamp над СЫРЫМ телом) — фильтр от чужих; истина — статус
    checkout у maib (инвариант 2); второй callback того же платежа ничего не делает (3).
    Ответы: 400 подпись не сошлась или тело не по форме, 404 платёж не наш, 503 maib
    не ответил про статус (пусть повторит), 200 — принято, с исходом."""
    if not maib.verify(raw, signature, timestamp):
        log.warning("maib callback: подпись не сошлась или метка не свежая")
        return JSONResponse({"ok": False, "code": "bad_signature"}, status_code=400)
    try:
        result = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JSONResponse({"ok": False, "code": "bad_json"}, status_code=400)
    if not isinstance(result, dict):
        return JSONResponse({"ok": False, "code": "bad_json"}, status_code=400)
    pay_id = result.get("checkoutId")
    with db.connect() as con:
        p = payments.by_pay_id(con, pay_id) if isinstance(pay_id, str) and pay_id else None
    if p is None:
        log.warning("maib callback: платёж %r не наш", pay_id)
        return JSONResponse({"ok": False, "code": "unknown_payment"}, status_code=404)
    try:
        truth = maib.info(pay_id)
    except maib.MaibError as e:
        log.error("maib callback: статус %s не получен: %s", p["reference"], e)
        return JSONResponse({"ok": False, "code": "maib_unavailable"}, status_code=503)
    # замок записи с начала: возврат браузера (/pay/ok) приходит почти тем же мигом, и
    # отложенная транзакция, прочитавшая до его коммита, при записи сразу «database is locked»
    with payments.outbox() as box, db.connect(immediate=True) as con:     # письмо — после commit
        p = web.payment(con, p["id"])
        outcome = payments.settle(con, p, truth, "maib")
        if outcome == payments.SETTLED_PAID:
            box.add(payments.notify_paid(con, p, "maib"))
    log.info("maib callback: %s → %s", p["reference"], outcome)
    return JSONResponse({"ok": True, "outcome": outcome})


@router.post(maib.CALLBACK_PATH)
async def maib_callback(request: Request) -> Response:
    return await run_in_threadpool(_maib_callback, await request.body(),
                                   request.headers.get("x-signature", ""),
                                   request.headers.get("x-signature-timestamp", ""))


def _returned(pay_id: str) -> tuple[sqlite3.Row | None, bool]:
    """(платёж возврата браузера по checkoutId, взял ли банк деньги); нота ждёт — спросить maib и применить (settle), как callback."""
    # не по orderId (= наш reference): он порядковый, и страница по нему показывала бы чужие ноты
    if not pay_id or len(pay_id) > 64:
        return None, False
    with db.connect() as con:
        p = payments.by_pay_id(con, pay_id)
    if p is None or p["status"] != payments.PENDING or not maib.enabled():
        return p, p is not None and p["status"] == payments.PAID
    try:
        truth = maib.info(pay_id)
    except maib.MaibError as e:
        log.warning("maib о возврате %s не ответил: %s", p["reference"], e)
        return p, False
    # callback того же платежа — в тот же миг; письмо — после commit
    try:
        with payments.outbox() as box, db.connect(immediate=True) as con:
            fresh = web.payment(con, p["id"])
            if payments.settle(con, fresh, truth, "maib") == payments.SETTLED_PAID:
                box.add(payments.notify_paid(con, fresh, "maib"))
    except sqlite3.OperationalError as e:
        if not db.ocupata(e):
            raise
        # человеку — «în curs de confirmare», а не «запрос не удался»; зачислят повтор банка или jobs.settle_cards
        log.warning("возврат %s: база занята, нота ждёт повтора банка", p["reference"])
    with db.connect() as con:
        return payments.by_pay_id(con, pay_id), payments.luat(truth)


def _optiunea(p) -> str:
    """Что сказать об оплаченном остатке опции: '' — не он или ещё не оплачен, `on` | `off` — включена ли копия, `inapoi` — деньги вернутся."""
    if p is None or p["kind"] != payments.COPIE or p["status"] != payments.PAID:
        return ""
    with db.connect() as con:
        return "inapoi" if payments.fara_drept(con, p) else "on" if payments.pornita(con, p["clinic_id"]) else "off"


@router.get(maib.OK_PATH, response_class=HTMLResponse)
def pay_ok(checkoutId: str = "", checkoutStatus: str = "", orderId: str = "") -> Response:  # noqa: N803 — имена maib
    """Куда maib возвращает браузер после оплаты (Checkout дописывает checkoutId,
    checkoutStatus — Completed или Failed — и orderId). Редирект — не истина, и
    checkoutStatus тоже: «plătită» страница говорит только о ноте, которую сервер уже
    закрыл по ответу maib (settle); иначе — «în curs de confirmare». № заказа, что
    оплачивается, сумма и дата — требование maib."""
    p, _ = _returned(checkoutId)
    return HTMLResponse(views.pay_page(True, p, _optiunea(p)))


@router.get(maib.FAIL_PATH, response_class=HTMLResponse)
def pay_fail(checkoutId: str = "", checkoutStatus: str = "", orderId: str = "") -> Response:  # noqa: N803
    # деньги взяты — «banii nu au fost retrași» было бы неправдой, кто бы сюда ни привёл
    p, luat = _returned(checkoutId)
    return HTMLResponse(views.pay_page(luat, p, _optiunea(p)))
