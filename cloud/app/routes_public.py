"""Публичные страницы без входа: robots.txt, /proba, /confirma/<ключ>, /descarca, ответ пациента /r/<код>."""
from __future__ import annotations

import logging
import pathlib
from datetime import datetime, timezone

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from . import (auth, config, db, download, emailconf, payments, plink, plink_page, proba_page, robots, trial, views,
               vizite, web)

log = logging.getLogger("cloud")
router = APIRouter()
router.include_router(proba_page.router)


@router.get("/robots.txt")
def robots_txt() -> Response:
    """Обход открыт намеренно: запрет индексации едет заголовком с каждым ответом,
    и поисковик обязан до него дойти (robots.py). Без этого маршрута — 404 JSON."""
    return Response(robots.TXT, media_type="text/plain; charset=utf-8")


# ---------- форма пробного периода: публичная, без куки ----------


@router.get("/proba", response_class=HTMLResponse)
def trial_form() -> Response:
    return HTMLResponse(views.trial_page())


@router.post("/proba", response_class=HTMLResponse)
def trial_submit(request: Request, name: str = Form(""), idno: str = Form(""), contact_name: str = Form(""),
                 email: str = Form(""), phone: str = Form(""), consent: str = Form(""),
                 website: str = Form("")) -> Response:
    """Заявка: лимит, скрытое поле, чистые поля, одна клиника на IDNO/e-mail; approve — «принято», auto — файл."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    ip = web.ip(request)
    if trial.limited(ip):
        return HTMLResponse(views.trial_page("limited"), status_code=429)
    fields = {"name": name, "idno": idno, "contact_name": contact_name, "email": email, "phone": phone,
              "consent": consent}
    f, code = trial.clean(fields)
    # до заявки, а не из submit: там телефон спрашивают только у новой, и ответ выдал бы знакомую клинику
    code = code or trial.phone(f["phone"])[1]
    if code:
        return HTMLResponse(views.trial_page(code, f), status_code=400)
    trial.note(ip)
    if website.strip():
        # бот заполнил поле, которого человек не видит: ему «принято», нам — строка в лог
        log.warning("форма пробного: скрытое поле заполнено, %s, %s", ip, f["email"])
        return HTMLResponse(views.trial_done_page(trial.REQUESTED, f["email"]))
    with payments.outbox() as box, db.connect(immediate=True) as con:      # письмо — после commit
        outcome, clinic = trial.submit(con, f, ip)
        box.add(trial.letter(con, outcome, clinic, "form"))
    outcome = trial.mailed(outcome, clinic, box.code, "form")
    trial.notify(clinic, outcome, ip, f)
    if outcome == trial.REQUESTED:
        trial.acknowledge(clinic)
    return HTMLResponse(views.trial_done_page(outcome, f["email"]))


@router.get(emailconf.PAGE + "/{key}", response_class=HTMLResponse)
def email_confirm_page(key: str) -> Response:
    """Ссылка из письма: страница с кнопкой; GET ничего не пишет — подтверждал бы почтовый сканер, не человек."""
    with db.connect() as con:
        _, c = emailconf.by_link(con, key)
    if c is None:
        return HTMLResponse(views.confirm_page("dead"), status_code=404)
    if emailconf.confirmed(c):
        return HTMLResponse(views.confirm_page("already"))
    return HTMLResponse(views.confirm_page("ask", c["name"], c["email"], key))


@router.post(emailconf.PAGE + "/{key}", response_class=HTMLResponse)
def email_confirm_submit(request: Request, key: str) -> Response:
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect(immediate=True) as con:
        _, c = emailconf.by_link(con, key)
        if c is None:
            return HTMLResponse(views.confirm_page("dead"), status_code=404)
        if not emailconf.mark(con, c["id"], emailconf.VIA_LINK, c["email"]):
            return HTMLResponse(views.confirm_page("already"))
    return HTMLResponse(views.confirm_page("done"))

# ---------- скачивание с сайта: /descarca ----------


@router.get("/descarca")
def descarca(request: Request) -> Response:
    """302 на подписанный установщик последнего выпуска (GitHub Releases); API
    молчит — на страницу выпусков. Кто скачивал — строкой в журнале."""
    url, rel = download.target()
    with db.connect(immediate=True) as con:
        db.audit(con, "site", "download", None, f"{rel.asset if rel else 'pagina GitHub'} {web.ip(request)}")
    return RedirectResponse(url, status_code=302)


# ---------- ответ пациента по ссылке из SMS (Premium): /r/<код> ----------

ASSETS = pathlib.Path(__file__).resolve().parent / "assets"


def _page(body: str, status: int = 200) -> Response:
    return HTMLResponse(body, status_code=status, headers=plink_page.HEADERS)


def _dead(request: Request, lang: str) -> Response:
    """Кода нет (промах): безликая 404, сверх предела промахов с адреса — 429."""
    if plink_page.missed(web.ip(request), request.headers.get("user-agent", "")):
        return _page(plink_page.dead(lang, limited=True), 429)
    return _page(plink_page.dead(lang), 404)


def _visit(row, status: int) -> Response:
    """Визит живёт на странице пациента: короткий адрес только ведёт на неё."""
    return RedirectResponse(f"{config.BASE_URL}{vizite.PAGE}/{row['code']}", status_code=status,
                            headers={"Cache-Control": "no-store"})


@router.get(plink_page.PATH + "/{code}", response_class=HTMLResponse)
def link_page(request: Request, code: str, l: str = "") -> Response:  # noqa: E741 — имя параметра в адресе
    """Страница по ссылке из SMS; ничего не пишет — её открывают роботы превью раньше человека."""
    if plink_page.blocked(web.ip(request)):
        return _page(plink_page.dead(l, limited=True), 429)
    now = datetime.now(timezone.utc)
    with db.connect() as con:
        row = plink.lookup(con, plink.norm(code))
        can = row is not None and plink.allowed(con, row, now)
    if row is None:
        return _dead(request, l)
    if row["kind"] == plink.VISIT:
        return _visit(row, 302)
    lang = plink_page.lang_of(l, row)
    if not plink.alive(row, now):
        return _page(plink_page.dead(lang), 404)
    return _page(plink_page.render(row, lang, now, can=can))


@router.post(plink_page.PATH + "/{code}", response_class=HTMLResponse)
def link_answer(request: Request, code: str, a: str = Form(""), t: str = Form(""), l: str = Form("")) -> Response:  # noqa: E741
    """Нажатие кнопки страницы: «Vin» / «Nu pot veni» у подтверждения, «Vreau» / «Nu» / «Nu mai doresc oferte» у
    кода места (и смена ответа строкой ниже). Какое слово какой код принимает — `plink.accepts`. Чужой Origin — 403
    без записи; подпись формы не та (слепой POST, страница старше суток) — 403 и та же страница с новой подписью,
    ответ не записан."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    if plink_page.blocked(web.ip(request)) or plink_page.post_limited(web.ip(request)):
        return _page(plink_page.dead(l, limited=True), 429)
    now = datetime.now(timezone.utc)
    code = plink.norm(code)
    with db.connect() as con:
        row = plink.lookup(con, code)
        can = row is not None and plink.allowed(con, row, now)
    if row is None:
        return _dead(request, l)
    if row["kind"] == plink.VISIT:
        return _visit(row, 303)
    lang = plink_page.lang_of(l, row)
    if not plink.alive(row, now):
        return _page(plink_page.dead(lang), 404)
    if not plink_page.mark_ok(code, t, now):
        return _page(plink_page.render(row, lang, now, can=can), 403)
    with db.connect(immediate=True) as con:
        row, _ = plink.respond(con, code, a, now)
        can = row is not None and plink.allowed(con, row, now)
    if row is None:                              # стёрт между чтением и записью (уборка задачей)
        return _page(plink_page.dead(lang), 404)
    return _page(plink_page.render(row, lang, now, just=can and row["state"] == a, can=can))


def _og(name: str) -> Response:
    return Response((ASSETS / name).read_bytes(), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@router.get(plink_page.OG_PATH)
def link_og() -> Response:
    """Картинка карточки превью страницы ответа: оба языка, вне пути кода, без cookie."""
    return _og("og-confirm.png")


@router.get(plink_page.OG_VISIT_PATH)
def visit_og() -> Response:
    """Картинка карточки превью страницы визита: календарь, а не галочка — визит ещё никто не подтвердил."""
    return _og("og-vizita.png")
