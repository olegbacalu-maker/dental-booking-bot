"""Маршруты лицензии со своей вёрсткой: активация, заявка и код, «Verifică acum», переход к оплате."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ...core import license as lic
from ...core.auth import PERM_SETTINGS, _guard, can, current_user, require
from ...core.layout import license_cont_page, license_page, license_pay_page

router = APIRouter()


@router.get("/admin/license", response_class=HTMLResponse)
async def license_view(request: Request, msg: str = "") -> Response:
    """Страница активации: вход нужен, право директора — только на импорт, иначе регистратура кружила бы no_access → стена."""
    if (deny := _guard(request)) is not None:
        return deny
    me = current_user(request)
    return HTMLResponse(license_page(msg, director=me is not None and can(me, PERM_SETTINGS),
                                     walled=lic.walled("/admin", "GET")))


@router.post("/admin/license")
async def license_install(request: Request, file: UploadFile | None = File(None),
                          text: str = Form(""), terms: str = Form("")) -> Response:
    """Файл из поля или вставленный текст → проверка → license.json → перечитать.

    Без галочки условий файл не принимается: активация и есть заключение
    договора (п. 1 условий), и летопись пишет имя того, кто её поставил.
    `required` у галочки держит браузер; этот отказ — для всего остального."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if terms != "1":
        return RedirectResponse(f"/admin/license?msg={lic.TERMS_CODE}", status_code=303)
    raw = b""
    if file is not None and file.filename:
        raw = await file.read()
    if not raw.strip():
        raw = text.encode("utf-8")
    me = current_user(request)
    code = await lic.install(raw.decode("utf-8", "replace"),
                             actor=(me or {}).get("name") or "director")
    if code:
        return RedirectResponse(f"/admin/license?msg={code}", status_code=303)
    return RedirectResponse("/admin?msg=license_ok", status_code=303)


@router.post("/admin/license/request")
async def license_request(request: Request, name: str = Form(""), idno: str = Form(""),
                          contact_name: str = Form(""), email: str = Form(""),
                          phone: str = Form(""), terms: str = Form("")) -> Response:
    """Активация без файла: заявка на пробный — серверу лицензий; галочка условий — как у импорта, отказ — словами сервера."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    if terms != "1":
        return RedirectResponse(f"/admin/license?msg={lic.TERMS_CODE}", status_code=303)
    me = current_user(request)
    code = await lic.request_trial(
        {"name": name, "idno": idno, "contact_name": contact_name, "email": email, "phone": phone},
        actor=(me or {}).get("name") or "director")
    if code == "license_ok":
        return RedirectResponse("/admin?msg=license_ok", status_code=303)
    return RedirectResponse(f"/admin/license?msg={code}", status_code=303)


@router.post("/admin/license/verify")
async def license_verify(request: Request, code: str = Form("")) -> Response:
    """Новый компьютер той же клиники: код из письма сервера; галочки нет — код бывает только у заявки, принятой с ней."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    me = current_user(request)
    result = await lic.verify_code(code, actor=(me or {}).get("name") or "director")
    if result == "license_ok":
        return RedirectResponse("/admin?msg=license_ok", status_code=303)
    return RedirectResponse(f"/admin/license?msg={result}", status_code=303)


@router.post("/admin/license/renew")
async def license_renew(request: Request) -> Response:
    """«Verifică acum»: тот же запрос, что суточный, но сейчас и со словами; в белом списке ворот — файл нужен и в чтении."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    outcome = await lic.renew_once()
    if outcome == lic.RENEWED:
        return RedirectResponse("/admin?msg=license_renewed", status_code=303)
    return RedirectResponse(f"/admin/license?msg={lic.RENEW_CODES[outcome]}", status_code=303)


async def _email(request: Request, kind: str, value: str = "") -> Response:
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    me = current_user(request)
    code = await lic.email_action(kind, value, actor=(me or {}).get("name") or "director")
    return RedirectResponse(f"/admin/license?msg={code}", status_code=303)


@router.post("/admin/license/email/code")
async def license_email_code(request: Request) -> Response:
    """«Retrimite»: письмо со ссылкой и кодом на ящик клиники; в белом списке ворот — на ящик идут и ноты."""
    return await _email(request, "code")


@router.post("/admin/license/email/confirm")
async def license_email_confirm(request: Request, code: str = Form("")) -> Response:
    """Код из письма → ящик клиники подтверждён (сервер решает, страница говорит его словами)."""
    return await _email(request, "confirm", code)


@router.post("/admin/license/email/change")
async def license_email_change(request: Request, email: str = Form("")) -> Response:
    """«Schimbă adresa»: лечение опечатки — сервер меняет ящик, только пока он не подтверждён, и шлёт код на новый."""
    return await _email(request, "change", email)


@router.post("/admin/license/email/later")
async def license_email_later(request: Request) -> Response:
    """«Mai târziu» баннера «e-mail neconfirmat»: неделя тишины; только директору — ему одному баннер и показывается."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    await lic.mail_later()
    return RedirectResponse("/admin", status_code=303)


@router.post("/admin/license/terms")
async def license_terms(request: Request, terms: str = Form(""), back: str = Form("")) -> Response:
    """«Accept» новых условий: квитанция в папку contract, летопись, акт на сервер; только директору."""
    if (deny := require(request, PERM_SETTINGS)) is not None:
        return deny
    dest = "/admin/license" if back == "license" else "/admin"
    if terms != "1":
        return RedirectResponse(f"/admin/license?msg={lic.TERMS_CODE}", status_code=303)
    me = current_user(request)
    code = await lic.accept_terms((me or {}).get("name") or "director")
    return RedirectResponse(f"{dest}?msg={code}", status_code=303)


@router.get("/plata/{ticket}")
async def license_pay(ticket: str) -> Response:
    """«Plătește acum» в системном браузере: куки входа там нет, пропуск — ключ в адресе (cloud-pay.md)."""
    if not lic.applies() or not lic.pay_ticket_ok(ticket):
        return HTMLResponse(license_pay_page("ticket"), status_code=404)
    # GET безопасен: частый запрос файла и ссылка сервера на сутки — ни денег, ни данных клиники
    outcome, url = await lic.pay_link()
    if outcome == lic.PAY_OK:
        return RedirectResponse(url, status_code=303)
    return HTMLResponse(license_pay_page(outcome), status_code=503)


@router.get("/cont/{ticket}")
async def license_cont(ticket: str) -> Response:
    """«Deschide contul clinicii»: кабинет своей клиники без кода; пропуск — тот же ключ, что у /plata (cloud-entry.md)."""
    if not lic.applies() or not lic.pay_ticket_ok(ticket):
        return HTMLResponse(license_cont_page("ticket"), status_code=404)
    # GET в программе ничего не меняет; у сервера — одноразовая ссылка на 5 минут
    outcome, url = await lic.cont_link()
    if outcome == lic.PAY_OK:
        return RedirectResponse(url, status_code=303)
    return HTMLResponse(license_cont_page(outcome), status_code=503)
