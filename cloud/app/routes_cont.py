"""Кабинет клиники `/cont*` (03.11, из main.py): вход Google и кодом на e-mail, вход кнопкой
программы, регистрация, данные, нота и общая нота, SMS-имя и заявление, документы и образцы 195,
«Adaugă clinică», код компьютера, акты акцепта. Каждый маршрут /cont… разобран в
`tests/test_contlink.py::ROUTES`."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import (account, ads, auth, cabinet, config, contlink, contracts, db, download, emailconf, entry_text, fleet, jobs,
               maib, mail,
               modele, payments, paylink, plink, push, pwa, receipts, revoke, sms, sms_guide, sms_paper, smsreport, terms, tiers,
               trial, views, web)
from . import login as elogin  # ⚠️ не `login`: так зовётся маршрут входа админки (routes_admin)

log = logging.getLogger("cloud")
router = APIRouter()


# ---------- кабинет клиники (шаг 3, 01.10): вход через Google, /cont ----------
#
# Публичная часть сервера по-румынски, своя кука (dp_cont), без админки.
# Поток входа — account.py; здесь только маршруты: что показать и куда вести.


def _cookie_args() -> dict:
    return {"httponly": True, "samesite": "lax", "secure": config.SECURE_COOKIES}


def _current_account(con, request: Request):
    """Учётная запись живой сессии кабинета — строкой из базы с `sid` и `app` (pwa.py): вышедшая, отключённая
    с другого устройства и отвязанная не пускают. Иначе — сессия кнопки программы."""
    got = auth.current_session(request)
    if got:
        return pwa.session(con, *got)
    return contlink.session(con, request)          # вход кнопкой программы (27.10): одна клиника


def _set_login(resp: Response, aid: str, sid: str, ttl: int) -> None:
    resp.set_cookie(auth.ACCOUNT_COOKIE, auth.account_cookie(aid, sid, ttl), max_age=ttl, path="/",
                    **_cookie_args())


def _full_account(con, request: Request) -> bool:
    """Вошёл ли в кабинет целиком (Google или код на e-mail), а не кнопкой программы."""
    acc = _current_account(con, request)
    return acc is not None and not account.scoped(acc)


def _cont_login_redirect(lang: str = entry_text.RO) -> Response:
    return RedirectResponse("/cont/login" + entry_text.q(lang), status_code=303)


def _cont_to(con, acc, cid: str, msg: str = "") -> str:
    """Адрес возврата в кабинет: у записи с несколькими клиниками — с открытой (?c=), у
    одной — прежний «/cont?msg=…»."""
    parts = [f"c={cid}"] if len(account.clinics(con, acc)) > 1 else []
    if msg:
        parts.append(f"msg={msg}")
    return "/cont" + ("?" + "&".join(parts) if parts else "")


def _cont_deny(acc) -> Response:
    """Формы без своей клиники: без входа — на вход; клиник несколько, а форма не назвала
    свою (вкладка до обновления) — назад, словами «reîncărcați»."""
    if acc is None:
        return _cont_login_redirect()
    return RedirectResponse("/cont?msg=pick_clinic", status_code=303)


def _cont_row(con, c) -> dict:
    """Клиника для списка «Clinicile mele»: подписка, файл, компьютеры, общая нота."""
    return {"c": c, "sub": con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (c["id"],)).fetchone(),
            "issue": con.execute("SELECT * FROM issues WHERE clinic_id=? ORDER BY seq DESC LIMIT 1",
                                 (c["id"],)).fetchone(),
            "devices": con.execute("SELECT count(*) FROM devices WHERE clinic_id=?", (c["id"],)).fetchone()[0],
            "group": payments.group_of(con, c["id"])}


def _cont_dashboard(request: Request, msg: str, c: str, tab: str = "") -> Response:
    """Кабинет: дашборд открытой клиники по вкладкам (`?c=` — какой; без него — открытой последней),
    у записи с несколькими клиниками — чипы клиник под заголовком (26.10, 29.10). `tab` — вкладка
    по умолчанию (/cont/documente)."""
    # замок записи с начала (06.11): переход на другую клинику кабинета пишет `accounts.clinic_id`
    # после чтения — отложенная транзакция отвечала бы 500, если сосед успел записать (test_tx)
    lang = entry_text.of(request.query_params.get(entry_text.PARAM))
    with db.connect(immediate=True) as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect(lang)
        # приложение на телефоне: открытие продлевает вход — сессию здесь, куку в ответе
        ttl = pwa.slide(con, acc["sid"]) if pwa.is_app(acc) else 0
        mine = account.clinics(con, acc)
        if not mine:
            return RedirectResponse("/cont/inregistrare" + entry_text.q(lang), status_code=303)
        cl = account.pick(con, acc, c)
        if cl is None:
            return RedirectResponse("/cont", status_code=303)        # чужая или нет такой — на открытую
        if cl["id"] != acc["clinic_id"]:
            con.execute("UPDATE accounts SET clinic_id=? WHERE id=?", (cl["id"], acc["id"]))
        sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (cl["id"],)).fetchone()
        issue = con.execute("SELECT * FROM issues WHERE clinic_id=? ORDER BY seq DESC LIMIT 1",
                            (cl["id"],)).fetchone()
        pays = payments.of_clinic(con, cl["id"])
        devices = fleet.of_clinic(con, cl["id"])
        group = payments.group_of(con, cl["id"])
        cab = [_cont_row(con, r) for r in mine] if len(mine) > 1 else []
        q = f"?c={cl['id']}" if len(mine) > 1 else ""
        sa = con.execute("SELECT * FROM sms_accounts WHERE clinic_id=?", (cl["id"],)).fetchone()
        smsinfo = None
        # пакеты SMS (05.11) — у СВОЕЙ клиники, и у филиала из кнопки программы тоже: остаток,
        # прайс, кому не продаётся (те же коды, что программе — web.SMS_CLOSED). Только чтение:
        # счёт не заводится просмотром
        smsshop = None
        if sms.offered(sa):
            why = sms.blocked(con, cl["id"], sa, datetime.now(timezone.utc))
            smsshop = {"balance": sms.balance(con, cl["id"]), "packs": sms.packs(),
                       "closed": why if why in web.SMS_CLOSED else ""}
        # счёт SMS месяца по видам и итоги ответов по ссылке — во вкладке SMS; `?luna=ГГГГ-ММ` — прошлый месяц
        stats = None
        if smsshop is not None:
            now = datetime.now(timezone.utc)
            month = smsreport.clinic_month(con, cl["id"], request.query_params.get("luna", ""), now)
            stats = {"sms": month, "links": plink.month_stats(con, cl["id"], month["start"], month["end"]),
                     "premium": plink.right(con, cl["id"], now) is not None, "basic": why == "sms_basic"}
        # вход кнопкой программы (27.10): одна клиника; в кабинете ли она с другими — только для
        # текста о коде компьютера, без их имён
        scoped = account.scoped(acc)
        branch = scoped and len(cabinet.of(con, cl["id"])) > 1
        if sms.offered(sa) and not (scoped and sms.name_owner(con, cl["id"]) != cl["id"]):
            # ⛔ имя SMS филиала — у главной клиники: сессии кнопки филиала оно не открывается
            # имя общее на кабинет (26.10): заявка, заявление и год — у главной клиники; строка счёта
            # не заводится просмотром: без неё — «имени нет»
            owner = web.clinic(con, sms.name_owner(con, cl["id"]))
            osa = con.execute("SELECT * FROM sms_accounts WHERE clinic_id=?", (owner["id"],)).fetchone()
            mine_name = owner["id"] == cl["id"]
            smsinfo = {"acc": osa, "from": sms.sender_for(con, cl["id"]), "suggest": sms.suggest(owner["name"]),
                       "paper": sms_paper.current(con, owner["id"]), "missing": sms_paper.missing(owner),
                       # год имени (05.11): цена прайса, ожидающая нота хозяйки имени, продаётся ли
                       "name_price": config.SMS_NAME_PRICE, "name_closed": smsshop["closed"],
                       "name_note": payments.open_of(con, owner["id"], payments.SMS_NAME),
                       "year": sms.year_of(con, owner["id"]),
                       "name_free": sms.name_free_ts(con, owner["id"]), "owner_href": f"/cont?c={owner['id']}#sms",
                       "idno": len(cl["idno"] or "") == 13,
                       "clinic": owner, "shared": "" if mine_name else owner["name"],
                       "data_href": "#clinica" if mine_name else f"/cont?c={owner['id']}#clinica"}
        # вкладка «Documente» (29.10, contracts.py): экземпляры клиники и акты акцепта (terms.py)
        docs_mine = contracts.of_clinic(con, cl["id"])
        docs_fragment = contracts.terms_fragment(con, cl, q)
        modele_sms = modele.sms_on(sa)
        # вкладка «Telefon»: у сессии кнопки программы её нет (contlink.DENY)
        phone = None
        access = [] if scoped else account.access_of(con, cl["id"])
        # почта убранного — из журнала, не из адреса: адрес возврата несёт только id записи
        gone = (account.unlinked_email(con, cl["id"], request.query_params.get("scos", "")[:40], acc["email"])
                if msg == "access_removed" and not scoped else "")
        if not scoped:
            ps = push.own(con, acc["sid"])
            # группа SMS в галочках — если пакет предложен хоть одной клинике записи: галочки одни на все её клиники
            sms_any = any(sms.offered(con.execute("SELECT * FROM sms_accounts WHERE clinic_id=?",
                                                  (m["id"],)).fetchone()) for m in mine)
            phone = {"app": pwa.is_app(acc), "phones": pwa.phones(con, cl["id"], acc["sid"]),
                     "push": {"key": push.public_key(), "on": ps is not None, "sms": sms_any,
                              "events": push.choices_of(ps["events"] if ps else push.DEFAULT),
                              "test": push.last_test(con, ps["id"]) if ps else None}}
    # последний выпуск — из памяти или одним запросом к API; вне транзакции
    resp = HTMLResponse(views.cont_page(acc, cl, sub, issue, pays, download.latest(), msg, devices=devices,
                                        smsinfo=smsinfo, smsshop=smsshop, cab=cab, group=group, scoped=scoped,
                                        branch=branch,
                                        docs=contracts.statuses(), docs_mine=docs_mine, docs_fragment=docs_fragment,
                                        tab=tab, modele_sms=modele_sms, phone=phone, access=access, stats=stats,
                                        gone=gone))
    if ttl:
        _set_login(resp, acc["id"], acc["sid"], ttl)
    return resp


@router.get("/", response_class=HTMLResponse)
def root() -> Response:
    """Корень облака — кабинет клиники (09.11): гость на /cont уходит ко входу (Google или код на
    e-mail), вошедший видит свой кабинет. До 09.11 корень вёл на /admin, и первая посторонняя
    клиника, открыв адрес облака, вписала свой e-mail во вход администратора. Админка — только
    прямым адресом /admin; ссылок на неё с публичных страниц нет (test_robots.suite_root)."""
    return RedirectResponse("/cont", status_code=303)


@router.get("/cont", response_class=HTMLResponse)
def cont_home(request: Request, msg: str = "", c: str = "") -> Response:
    return _cont_dashboard(request, msg, c)


@router.get(contlink.PATH + "/{lid}", response_class=HTMLResponse)
def cont_from_program_page(lid: str) -> Response:
    """Вход из программы, шаг 1: страница с кнопкой «Intră în contul clinicii» (POST сюда же).
    ⛔ GET ничего не гасит (канарейка 2.3.0, 27.10): окно программы открывало адрес само, прежде
    чем отдать его браузеру Windows, — и тот получал 410. Мёртвая или истёкшая — 410 словами."""
    with db.connect() as con:
        c = contlink.peek(con, lid)
    if c is None:
        return HTMLResponse(views.cont_link_expired_page(), status_code=410)
    return HTMLResponse(views.cont_link_enter_page(c["name"], f"{contlink.PATH}/{lid}"))


@router.post(contlink.PATH + "/{lid}", response_class=HTMLResponse)
def cont_from_program(request: Request, lid: str) -> Response:
    """Одноразовый вход из программы, шаг 2 (27.10, contlink.py): ссылка жива и не открыта — гаснет,
    кука кабинета «только эта клиника» → /cont. Уже вошедший во весь кабинет с этой клиникой —
    остаётся при своём входе (ссылка всё равно гаснет). Иначе — 410 словами: нажать кнопку снова.
    В журнал — адрес и браузер (User-Agent): кто вошёл, разбирается без гаданий."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    ip = web.ip(request)
    ua = " ".join((request.headers.get("user-agent") or "?").split())[:160]
    with db.connect(immediate=True) as con:
        c = contlink.use(con, lid, ip)
        if c is None:
            return HTMLResponse(views.cont_link_expired_page(), status_code=410)
        db.audit(con, "program", "cont_program", c["id"], f"вход кнопкой программы, {ip}, {ua}")
        acc = _current_account(con, request)
        keep = acc is not None and not account.scoped(acc) and any(
            r["id"] == c["id"] for r in account.clinics(con, acc))
    if keep:
        return RedirectResponse(f"/cont?c={c['id']}", status_code=303)
    resp = RedirectResponse("/cont", status_code=303)
    resp.set_cookie(auth.ACCOUNT_COOKIE, auth.clinic_cookie(c["id"]), max_age=auth.ACCOUNT_TTL, path="/",
                    **_cookie_args())
    return resp


@router.get("/cont/login", response_class=HTMLResponse)
def cont_login(request: Request, msg: str = "", lang: str = "") -> Response:
    lang = entry_text.of(lang)
    with db.connect() as con:
        # вошедший кнопкой программы (одна клиника) может войти во весь кабинет — страница входа ему открыта
        if _full_account(con, request):
            return RedirectResponse("/cont" + entry_text.q(lang), status_code=303)
    return HTMLResponse(views.cont_login_page(msg, enabled=account.enabled(), lang=lang))


@router.post("/cont/login/email", response_class=HTMLResponse)
def cont_login_email(request: Request, email: str = Form(""), lang: str = Form("")) -> Response:
    """Вход без Google (02.10): код на введённый ящик. Ответ одинаков для любого
    годного ящика; лимиты — login.py; письмо — после транзакции."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect() as con:
        if _full_account(con, request):
            return RedirectResponse("/cont", status_code=303)
    email = "".join(email.split()).lower()
    on = account.enabled()
    lang = entry_text.of(lang)
    if not elogin.email_ok(email):
        return HTMLResponse(views.cont_login_page("bad_email", enabled=on, values={"email": email}, lang=lang), status_code=400)
    ip = web.ip(request)
    if elogin.request_limited(ip):
        return HTMLResponse(views.cont_login_page("login_limited", enabled=on, values={"email": email}, lang=lang),
                            status_code=429)
    with db.connect(immediate=True) as con:
        vid, code = elogin.new_code(con, email, ip)
    if not vid:
        return HTMLResponse(views.cont_login_page("login_limited", enabled=on, values={"email": email}, lang=lang),
                            status_code=429)
    subject, body = mail.login_code(code, int(elogin.CODE_TTL.total_seconds() // 60))
    try:
        mail.send(email, subject, body)
    except (RuntimeError, OSError, ValueError) as e:
        log.error("код входа на %s не отправлен: %r", email, e)
        return HTMLResponse(views.cont_login_page("mail_failed", enabled=on, values={"email": email}, lang=lang),
                            status_code=502)
    return HTMLResponse(views.cont_email_code_page(vid, email, lang=lang))


@router.post("/cont/login/cod", response_class=HTMLResponse)
def cont_login_code(request: Request, verify_id: str = Form(""), code: str = Form(""),
                    email: str = Form(""), lang: str = Form("")) -> Response:
    """Код из письма → учётная запись e-mail и кука кабинета; клиника с этим
    ящиком есть → кабинет, нет → регистрация. Одноразовый, CODE_TTL,
    CODE_ATTEMPTS ошибок на код, VERIFY_PER_HOUR проверок с адреса."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    ip = web.ip(request)
    vid = verify_id.strip()[:64]
    code = "".join(code.split())[:12]
    email = "".join(email.split())[:trial.EMAIL_MAX].lower()
    lang = entry_text.of(lang)
    if trial.verify_limited(ip):
        return HTMLResponse(views.cont_email_code_page(vid, email, "code_limited", lang), status_code=429)
    acc = None
    with db.connect(immediate=True) as con:
        found = elogin.check_code(con, vid, code, ip) if vid and code else None
        if found:
            acc = account.login_email(con, found, ip)
            sid, ttl = pwa.open_session(con, acc["id"])
    if acc is None:
        return HTMLResponse(views.cont_email_code_page(vid, email, "bad_code", lang), status_code=400)
    resp = RedirectResponse("/cont" if acc["clinic_id"] else "/cont/inregistrare" + entry_text.q(lang), status_code=303)
    _set_login(resp, acc["id"], sid, ttl)
    return resp


@router.get("/auth/google")
def google_start(request: Request, lang: str = "") -> Response:
    """К Google: state и nonce — в подписанной куке на время входа."""
    lang = entry_text.of(lang)
    if not account.enabled():
        return HTMLResponse(views.cont_login_page(account.OFF, enabled=False, lang=lang), status_code=503)
    url, cookie = account.begin(lang)
    resp = RedirectResponse(url, status_code=302)
    resp.set_cookie(auth.OAUTH_COOKIE, cookie, max_age=auth.OAUTH_TTL, path="/auth/google", **_cookie_args())
    return resp


def _google_login(ident: account.Identity, ip: str):
    with db.connect(immediate=True) as con:
        acc = account.login(con, ident, ip)
        return (acc, *pwa.open_session(con, acc["id"]))


@router.get(account.CALLBACK_PATH)
async def google_callback(request: Request, code: str = "", state: str = "", error: str = "") -> Response:
    """От Google: state против куки, код → id_token (в потоке: сеть), проверка
    claim'ов, учётная запись. Клиника по ящику уже есть → кабинет; нет → регистрация."""
    lang = account.oauth_lang(request.cookies.get(auth.OAUTH_COOKIE, ""))
    if not account.enabled():
        return HTMLResponse(views.cont_login_page(account.OFF, enabled=False, lang=lang), status_code=503)
    if error:
        return RedirectResponse(f"/cont/login?msg={account.DENIED}" + entry_text.q(lang, "&"), status_code=303)
    ident, why = await run_in_threadpool(account.finish, code, state,
                                         request.cookies.get(auth.OAUTH_COOKIE, ""))
    if ident is None:
        resp = RedirectResponse(f"/cont/login?msg={why}" + entry_text.q(lang, "&"), status_code=303)
        resp.delete_cookie(auth.OAUTH_COOKIE, path="/auth/google")
        return resp
    acc, sid, ttl = await run_in_threadpool(_google_login, ident, web.ip(request))
    resp = RedirectResponse("/cont" if acc["clinic_id"] else "/cont/inregistrare" + entry_text.q(lang), status_code=303)
    _set_login(resp, acc["id"], sid, ttl)
    resp.delete_cookie(auth.OAUTH_COOKIE, path="/auth/google")
    return resp


@router.post("/cont/iesire")
def cont_logout(request: Request, lang: str = Form("")) -> Response:
    """Выход гасит сессию на сервере (и подписки уведомлений этого входа), а не только куку: копия куки
    в другом окне того же телефона тоже перестаёт пускать."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    got = auth.current_session(request)
    if got:
        with db.connect(immediate=True) as con:
            pwa.close(con, *got)
    resp = RedirectResponse("/cont/login?msg=logged_out" + entry_text.q(entry_text.of(lang), "&"), status_code=303)
    resp.delete_cookie(auth.ACCOUNT_COOKIE, path="/")
    return resp


# ---------- кабинет на телефоне (pwa.py): манифест, sw.js, значки, «нет сети», метка приложения ----------
# Манифест, sw.js, значки и «нет сети» — без входа: браузер берёт их без куки.


@router.get("/manifest.webmanifest")     # = pwa.MANIFEST_PATH
def app_manifest() -> Response:
    return Response(pwa.manifest_json(), media_type="application/manifest+json",
                    headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})


@router.get("/sw.js")     # = pwa.SW_PATH; в корне: служба видит навигации всего сайта, перехватывает только /cont
def app_sw() -> Response:
    return Response(pwa.sw_js(views.offline_page()), media_type="text/javascript",
                    headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})


@router.get("/aplicatie/icon-{key}.png")     # = pwa.ICON_PATH
def app_icon(key: str) -> Response:
    data = pwa.icon(key)
    if data is None:
        return Response(status_code=404)
    return Response(data, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff"})


@router.get("/aplicatie/fara-internet", response_class=HTMLResponse)     # = pwa.OFFLINE_PATH
def app_offline() -> Response:
    return HTMLResponse(views.offline_page(), headers={"Cache-Control": "no-cache"})


def _touch(v: str) -> int:
    return int(v) if v.isdigit() and len(v) <= 3 else 0


@router.post("/cont/telefon/aplicatie")
def cont_phone_app(request: Request, touch: str = Form("0")) -> Response:
    """Кабинет открыт в окне установленного приложения (JS страницы, один раз): на телефоне или планшете —
    новая сессия `app=1` и кука на `pwa.APP_DAYS` → 201, страница перезагружается. Компьютер, уже
    приложение, сессия кнопки программы — 204, ничего не меняется."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    ua = request.headers.get("user-agent", "")
    n = _touch(touch)
    with db.connect(immediate=True) as con:
        acc = _current_account(con, request)
        if acc is None:
            return Response(status_code=401)
        if account.scoped(acc) or pwa.is_app(acc) or not pwa.phone_ua(ua, n):
            return Response(status_code=204)
        sid, ttl = pwa.mark_app(con, acc, pwa.label(ua, n))
    resp = Response(status_code=201)
    _set_login(resp, acc["id"], sid, ttl)
    return resp


@router.post("/cont/telefon/{key}/deconecteaza")
def cont_phone_off(request: Request, key: str, c: str = "") -> Response:
    """«Deconectează» в списке «Telefoane conectate»: телефон записи с входом в ЭТУ клинику — сессия и
    подписки уведомлений. Чужой или неизвестный — 404. Свой — выход здесь же, на страницу входа."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect(immediate=True) as con:
        acc = _current_account(con, request)
        cl = account.pick(con, acc, c, post=True) if acc is not None else None
        if cl is None:
            return _cont_deny(acc)
        sid = pwa.disconnect(con, cl["id"], key[:40])
        back = _cont_to(con, acc, cl["id"], "phone_off") + "#telefon"
    if sid is None:
        return Response(status_code=404)
    if sid == acc["sid"]:
        resp = RedirectResponse("/cont/login?msg=phone_off", status_code=303)
        resp.delete_cookie(auth.ACCOUNT_COOKIE, path="/")
        return resp
    return RedirectResponse(back, status_code=303)


@router.post("/cont/acces/{aid}/scoate")
def cont_access_remove(request: Request, aid: str, c: str = "") -> Response:
    """«Scoate» в карточке «Cine are acces la cont»: вход другой записи уходит из всех клиник кабинета
    (`account.unlink`), письма клинике и убранному — после commit, уведомление остальным — после ответа
    (`main._push_after`). Себя и вход с почтой клиники — отказ словами; чужая клиника или нет такого входа — 404."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with payments.outbox() as box, db.connect(immediate=True) as con:
        acc = _current_account(con, request)
        cl = account.pick(con, acc, c, post=True) if acc is not None else None
        if cl is None:
            return _cont_deny(acc)
        if account.scoped(acc):
            return Response(status_code=403)
        done = account.unlink(con, acc, cl, aid[:40])
        if done == account.UNLINK_NONE:
            return Response(status_code=404)
        if isinstance(done, str):
            back = _cont_to(con, acc, cl["id"], done)
        else:
            box.add(account.unlink_letters(done, acc["email"]))
            back = _cont_to(con, acc, cl["id"], "access_removed") + f"&scos={done.aid}"
    return RedirectResponse(back + "#licenta", status_code=303)


# ---------- уведомления на телефоне (push.py): подписка, галочки, проба ----------
# Подписку принимают только от сессии приложения на телефоне (`app=1`): вкладка браузера и компьютер
# уведомлений не получают, а iPhone вне окна приложения push не умеет.

PUSH_BODY_MAX = 4 * 1024


async def _push_body(request: Request) -> dict | None:
    # тело целиком, а не потоком с потолком, как у загрузок: подписка — сотни байт, а больше общего
    # предела Caddy (256 КБ) до приложения не доходит; свой предел в Caddyfile ей не нужен
    data = await request.body()
    if len(data) > PUSH_BODY_MAX:
        return None
    try:
        got = json.loads(data or b"{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


@router.post("/cont/telefon/push")
async def cont_push_subscribe(request: Request) -> Response:
    """Подписка телефона из окна приложения: нажатие «Activează notificările» или сверка при каждом
    открытии кабинета (`auto`) — подписка iPhone может пропасть молча, события об этом нет. 200 — записана,
    404 — сверке нечего обновлять (телефон выключил уведомления), 400 — адрес не службы push или ключи
    не те, 403 — не приложение на телефоне, 409 — уведомления на сервере выключены."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    if not await run_in_threadpool(_full_known, request):       # вход — до чтения тела
        return Response(status_code=401)
    data = await _push_body(request)
    if data is None:
        return Response(status_code=413)
    return await run_in_threadpool(_push_save, request, data)


def _full_known(request: Request) -> bool:
    with db.connect() as con:
        return _full_account(con, request)


def _push_save(request: Request, data: dict) -> Response:
    endpoint, keys = data.get("endpoint"), data.get("keys")
    keys = keys if isinstance(keys, dict) else {}
    p256dh, secret = keys.get("p256dh"), keys.get("auth")
    if not (isinstance(endpoint, str) and isinstance(p256dh, str) and isinstance(secret, str)
            and push.allowed(endpoint) and push.keys_ok(p256dh, secret)):
        return JSONResponse({"on": False}, status_code=400)
    with db.connect(immediate=True) as con:
        acc = _current_account(con, request)
        if acc is None:
            return Response(status_code=401)
        if account.scoped(acc) or not pwa.is_app(acc):
            return Response(status_code=403)
        if not push.enabled():
            return JSONResponse({"on": False}, status_code=409)
        row = con.execute("SELECT label FROM cont_sessions WHERE id=?", (acc["sid"],)).fetchone()
        on = push.subscribe(con, acc["id"], acc["sid"], endpoint, p256dh, secret, row["label"] if row else "",
                            auto=data.get("auto") is True)
    return JSONResponse({"on": on}, status_code=200 if on else 404)


def _push_form(request: Request, c: str, act) -> Response:
    """Формы карточки «Notificări»: своя клиника для возврата, сессия телефона → действие → код сообщения."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect(immediate=True) as con:
        acc = _current_account(con, request)
        cl = account.pick(con, acc, c, post=True) if acc is not None else None
        if cl is None:
            return _cont_deny(acc)
        if account.scoped(acc):
            return Response(status_code=403)
        code = act(con, acc, cl)
        back = _cont_to(con, acc, cl["id"], code) + "#telefon"
    return RedirectResponse(back, status_code=303)


@router.post("/cont/telefon/push/sterge")
def cont_push_stop(request: Request, c: str = "") -> Response:
    """«Oprește pe acest telefon»: подписка этого телефона стирается (браузер снимает свою сам, до формы)."""
    return _push_form(request, c, lambda con, acc, cl: "push_off" if push.stop(con, acc["sid"]) else "push_none")


@router.post("/cont/telefon/notificari")
async def cont_push_choose(request: Request, c: str = "") -> Response:
    """Галочки «Ce primiți pe acest telefon». Меняются только показанные (`shown`), без подписки — ничего."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    if not await run_in_threadpool(_full_known, request):
        return _cont_login_redirect()
    form = await request.form()
    picked, shown = form.getlist("ev"), form.getlist("shown")
    return await run_in_threadpool(
        _push_form, request, c,
        lambda con, acc, cl: "push_saved" if push.choose(con, acc["sid"], picked, shown) else "push_none")


@router.post("/cont/telefon/test")
def cont_push_test(request: Request, c: str = "") -> Response:
    """«Trimite o notificare de probă»: строка очереди только этому телефону; уходит после ответа
    (посредник `main._push_after`), служба не держит страницу. TEST_PER_HOUR в час."""
    def act(con, acc, cl) -> str:
        sub = push.own(con, acc["sid"])
        if sub is None:
            return "push_none"
        return "push_test" if push.test(con, sub, cl["id"]) is not None else "push_test_many"
    return _push_form(request, c, act)


@router.get("/cont/inregistrare", response_class=HTMLResponse)
def cont_register(request: Request, msg: str = "", lang: str = "") -> Response:
    lang = entry_text.of(lang)
    with db.connect() as con:
        acc = _current_account(con, request)
    if acc is None:
        return _cont_login_redirect(lang)
    if acc["clinic_id"]:
        return RedirectResponse("/cont", status_code=303)
    return HTMLResponse(views.cont_register_page(acc, msg, lang=lang))


@router.post("/cont/inregistrare", response_class=HTMLResponse)
def cont_register_submit(request: Request, name: str = Form(""), idno: str = Form(""),
                         contact_name: str = Form(""), phone: str = Form(""), consent: str = Form(""),
                         lang: str = Form("")) -> Response:
    """Регистрация = заявка на пробный теми же правилами, что /proba (лимит с адреса,
    trial.clean, одна клиника на IDNO/e-mail); e-mail — ящик Google. Повтор по IDNO
    (директор входит личным Gmail, а клиника заведена с другим ящиком) — код на
    ящик клиники, как у программы на новом компьютере: страница кода, письмо
    Олегу. Ящика у клиники нет или лимит — 409 словами."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect() as con:
        acc = _current_account(con, request)
    lang = entry_text.of(lang)
    if acc is None:
        return _cont_login_redirect(lang)
    if acc["clinic_id"]:
        return RedirectResponse("/cont", status_code=303)
    ip = web.ip(request)
    if trial.limited(ip):
        return HTMLResponse(views.cont_register_page(acc, "limited", lang=lang), status_code=429)
    f, code = trial.clean({"name": name, "idno": idno, "contact_name": contact_name, "email": acc["email"],
                           "phone": phone, "consent": consent})
    if code:
        return HTMLResponse(views.cont_register_page(acc, code, f, lang), status_code=400)
    trial.note(ip)
    vid = link_code = ""
    with payments.outbox() as box, db.connect(immediate=True) as con:      # письмо о пробном — после commit
        outcome, clinic = account.register(con, acc, f, ip)
        box.add(trial.letter(con, outcome, clinic, acc["email"]))
        if outcome == trial.DUPLICATE:
            vid, link_code = account.request_link(con, acc, clinic, ip)
    outcome = trial.mailed(outcome, clinic, box.code, acc["email"])
    if vid and link_code:
        subject, body = mail.link_code(clinic["name"], link_code, int(trial.CODE_TTL.total_seconds() // 60),
                                       acc["email"], via="Google" if acc["provider"] == "google" else "e-mail")
        try:
            mail.send(clinic["email"], subject, body)
        except (RuntimeError, OSError, ValueError) as e:
            log.error("код подключения клинике %s не отправлен: %r", clinic["id"], e)
            trial.unsent(vid)
            vid = ""                   # кода у клиники нет — и вводить нечего
    elif vid:
        # повтор той же просьбы (trial.CODE_REPEAT): тот же verify_id, письма уже ушли
        return HTMLResponse(views.cont_code_page(acc, vid, lang=lang))
    trial.notify(clinic, outcome, ip, f, trial.ORIGIN_CONT)
    if outcome == trial.DUPLICATE:
        if vid:
            return HTMLResponse(views.cont_code_page(acc, vid, lang=lang))
        return HTMLResponse(views.cont_register_page(acc, "duplicate", f, lang), status_code=409)
    if outcome == trial.REQUESTED:
        trial.acknowledge(clinic)
    issued = outcome in (trial.ISSUED, trial.ISSUED_UNMAILED)
    msg = "registered_issued" if issued else "registered_requested"
    if not ads.granted(request):
        return RedirectResponse(f"/cont?msg={msg}", status_code=303)
    resp = RedirectResponse(ads.PATH, status_code=303)
    resp.set_cookie(ads.CONV_COOKIE, auth.conv_cookie(acc["id"], msg, ads.CONV_TTL), max_age=ads.CONV_TTL,
                    path=ads.PATH, **_cookie_args())
    return resp


@router.get("/cont/bun-venit", response_class=HTMLResponse)     # = ads.PATH; литерал — его читает test_contlink.ROUTES
def cont_welcome(request: Request) -> Response:
    """Страница конверсии Google Ads после регистрации (ads.py): один раз на регистрацию — кука гаснет
    здесь же, повтор и чужой вход уходят в кабинет без события."""
    with db.connect() as con:
        acc = _current_account(con, request)
    got = auth.read_conv(request.cookies.get(ads.CONV_COOKIE, ""))
    if acc is None:
        resp = _cont_login_redirect()
    elif got is None or got[0] != acc["id"] or got[1] not in ads.MSGS:
        resp = RedirectResponse("/cont", status_code=303)
    elif not ads.granted(request):
        resp = RedirectResponse(f"/cont?msg={got[1]}", status_code=303)
    else:
        resp = HTMLResponse(views.cont_welcome_page(got[1]))
    resp.delete_cookie(ads.CONV_COOKIE, path=ads.PATH)
    return resp


@router.post("/cont/inregistrare/cod", response_class=HTMLResponse)
def cont_register_code(request: Request, verify_id: str = Form(""), code: str = Form(""),
                       lang: str = Form("")) -> Response:
    """Код с ящика клиники → Google-аккаунт привязан к клинике с этим IDNO. Тот же
    activation_codes, что у программы на новом компьютере: одноразовый, CODE_TTL,
    CODE_ATTEMPTS ошибок на код, VERIFY_PER_HOUR проверок с адреса."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    lang = entry_text.of(lang)
    with db.connect() as con:
        acc = _current_account(con, request)
    if acc is None:
        return _cont_login_redirect(lang)
    if acc["clinic_id"]:
        return RedirectResponse("/cont", status_code=303)
    ip = web.ip(request)
    vid = verify_id.strip()[:64]
    code = "".join(code.split())[:12]
    if trial.verify_limited(ip):
        return HTMLResponse(views.cont_code_page(acc, vid, "code_limited", lang), status_code=429)
    with db.connect(immediate=True) as con:
        clinic = account.confirm_link(con, acc, vid, code, ip) if vid and code else None
    if clinic is None:
        return HTMLResponse(views.cont_code_page(acc, vid, "bad_code", lang), status_code=400)
    return RedirectResponse("/cont?msg=linked", status_code=303)


def _cont_clinic(request: Request, con, c: str = "", post: bool = True):
    """(учётная запись, клиника) запроса кабинета. Клиника — названная формой (`?c=`) и своя;
    форма без неё — только у записи с ОДНОЙ клиникой (account.pick). (None, None) — без входа;
    (запись, None) — клиника не своя или форма её не назвала."""
    acc = _current_account(con, request)
    if acc is None:
        return None, None
    return acc, account.pick(con, acc, c, post=post)


@router.post("/cont/date")
def cont_edit(request: Request, name: str = Form(""), idno: str = Form(""), contact_name: str = Form(""),
              phone: str = Form(""), address: str = Form(""), c: str = "") -> Response:
    """Реквизиты клиники из кабинета. E-mail здесь не правится: по нему привязан
    вход. IDNO другой живой клиники не присвоить (своего кабинета — можно)."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    f, code = account.clean_edit({"name": name, "idno": idno, "contact_name": contact_name, "phone": phone,
                                  "address": address})
    with db.connect(immediate=True) as con:
        acc, cl = _cont_clinic(request, con, c)
        if cl is None:
            return _cont_deny(acc)
        if code:
            return RedirectResponse(_cont_to(con, acc, cl["id"], code), status_code=303)
        if account.idno_taken(con, f["idno"], cl["id"]):
            return RedirectResponse(_cont_to(con, acc, cl["id"], "idno_taken"), status_code=303)
        con.execute("UPDATE clinics SET name=?, idno=?, contact_name=?, phone=?, address=? WHERE id=?",
                    (f["name"], f["idno"], f["contact_name"], f["phone"], f["address"], cl["id"]))
        db.audit(con, acc["email"], "clinic_edit", cl["id"], f"{f['name']} (din cont)")
        back = _cont_to(con, acc, cl["id"], "saved")
    return RedirectResponse(back, status_code=303)


@router.post("/cont/nota")
def cont_note(request: Request, months: str = Form("1"), method: str = Form(payments.TRANSFER),
              tier: str = Form(""), terms: str = Form(""), c: str = "") -> Response:
    """Нота на абонемент из кабинета: тот же выбор, что на странице оплаты
    (payments.choose — вариант и срок, другой заменяет открытую ноту, долг один); карта —
    только при настроенном maib; ⛔ без галочки условий — нет (требование maib). Письмо с
    нотой — как из админки, после commit ноты; maib — вне транзакции (`web.card_go`)."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    m = web.months(months)
    card = method == payments.CARD and maib.enabled()
    plan = None
    with payments.outbox() as box, db.connect(immediate=True) as con:
        acc, cl = _cont_clinic(request, con, c)
        if cl is None:
            return _cont_deny(acc)
        if m not in payments.MONTHS:
            return RedirectResponse(_cont_to(con, acc, cl["id"], "bad_months"), status_code=303)
        if terms != "1":
            return RedirectResponse(_cont_to(con, acc, cl["id"], "need_terms"), status_code=303)
        if revoke.is_revoked(cl):
            return RedirectResponse(_cont_to(con, acc, cl["id"], "revoked"), status_code=303)
        if len(cl["idno"] or "") != 13:
            return RedirectResponse(_cont_to(con, acc, cl["id"], "need_idno"), status_code=303)
        sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (cl["id"],)).fetchone()
        prior = payments.open_of(con, cl["id"])   # нота, которую choose вернёт той же (EXISTS): была ли галочка
        try:
            p, outcome = payments.choose(con, cl, tier or tiers.pick(sub), m, acc["email"])
        except ValueError as e:
            # клиника в открытой общей ноте кабинета (26.10) — своя нота не выставляется
            why = "in_group" if str(e) == payments.HELD else "tier_not_sold"
            return RedirectResponse(_cont_to(con, acc, cl["id"], why), status_code=303)
        # акт акцепта (07.11): choose сам ставит terms_at и новой ноте, и той же без отметки — новизну
        # галочки говорит `prior`, снятый до него
        web.cont_terms(con, p, outcome != payments.EXISTS or not prior["terms_at"], acc["email"], web.ip(request))
        if outcome != payments.EXISTS:
            box.add([(True, web.payment_letter(con, cl, p, acc["email"]))])
        if card:
            plan = payments.card_plan(con, p, cl, web.ip(request))
            back = _cont_to(con, acc, cl["id"])
        elif outcome == payments.EXISTS:
            back = _cont_to(con, acc, cl["id"], "note_exists")
        else:
            back = _cont_to(con, acc, cl["id"], "note_replaced" if outcome == payments.REPLACED else "note_created")
    if plan is not None:
        return web.card_go(plan, acc["email"], back)
    return RedirectResponse(back, status_code=303)


@router.get("/cont/plati/{number}.pdf")
def cont_receipt(request: Request, number: str) -> Response:
    """Cont de plată из кабинета — только документ СВОИХ клиник (своя нота или общая, где
    своя клиника строкой); чужой номер или неоплаченная нота — 404, без входа — на вход."""
    with db.connect(immediate=True) as con:      # снимок оплаченного до receipts заводится здесь (ensure)
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        own = {r["id"] for r in account.clinics(con, acc)}
        p = con.execute("SELECT * FROM payments WHERE reference=?", (number,)).fetchone()
        if p is not None and p["clinic_id"] not in own and (account.scoped(acc) or not any(
                ln["clinic_id"] in own for ln in payments.lines_of(con, p["id"]))):
            p = None                  # общая нота называет все клиники кабинета: кнопке программы — нет
        row = receipts.ensure(con, p, acc["email"]) if p is not None else None
    if row is None:
        return Response(status_code=404)
    return web.pdf(row)


# ---------- кабинет › SMS: пакеты и оплата нот SMS (05.11) ----------
#
# Слово Олега 05.11: «в админке клиники во вкладке SMS добавить и там эти пакеты» — покупка пакета
# из кабинета, вторая дверь рядом с программой (Setări › SMS, она остаётся). Логика заказа одна
# (web.sms_pack_note), путь денег — тот же, что у абонемента (payments, maib, receipts): своего
# провода нет. Остаток и пакет — у СВОЕЙ клиники (у филиала свои); имя отправителя — у главной.


@router.post("/cont/sms/nota")
def cont_sms_note(request: Request, pack: str = Form(""), ref: str = Form(""), name: str = Form(""),
                  method: str = Form(payments.TRANSFER), terms: str = Form(""), c: str = "") -> Response:
    """Нота SMS из кабинета. `pack` — заказ пакета: нота (уже открытая на тот же пакет — она же, на
    другой — заменяется, у клиники она одна), письмо с ней; картой — сразу на страницу банка.
    `name` — год своего имени отправителя: имя общее на кабинет, нота — главной клинике
    (web.sms_name_note); сессии кнопки филиала имя не открыто. `ref` — карта к ОЖИДАЮЩЕЙ ноте SMS:
    пакет этой клиники или год имени её кабинета, как на странице оплаты. ⛔ Без галочки условий — нет (требование
    maib); цена — из прайса сервера, не из формы. Письмо с нотой — после commit, maib — вне
    транзакции (`web.card_go`)."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    card = method == payments.CARD and maib.enabled()
    plan = None
    with payments.outbox() as box, db.connect(immediate=True) as con:
        acc, cl = _cont_clinic(request, con, c)
        if cl is None:
            return _cont_deny(acc)
        if terms != "1":
            return RedirectResponse(_cont_to(con, acc, cl["id"], "need_terms"), status_code=303)
        # имя отправителя — у главной клиники кабинета; филиалу из кнопки программы оно не открыто
        owner_id = sms.name_owner(con, cl["id"])
        named = not (account.scoped(acc) and owner_id != cl["id"])
        buyer = cl                                  # чья нота: клиника пакета или хозяйка имени
        if ref:
            note = con.execute("SELECT * FROM payments WHERE reference=? AND status=? AND "
                               "((kind=? AND clinic_id=?) OR (kind=? AND clinic_id=?))",
                               (ref, payments.PENDING, payments.SMS, cl["id"], payments.SMS_NAME,
                                owner_id if named else cl["id"])).fetchone()
            if note is None:
                return RedirectResponse(_cont_to(con, acc, cl["id"], "note_gone"), status_code=303)
            if not card:
                return RedirectResponse(_cont_to(con, acc, cl["id"], "no_card"), status_code=303)
            buyer = web.clinic(con, note["clinic_id"])
            said, fresh = "", False
        elif name:
            if not named:
                return RedirectResponse(_cont_to(con, acc, cl["id"], "sms_not_offered"), status_code=303)
            code, buyer, note, created = web.sms_name_note(con, cl, acc["email"], terms=True)
            if code:
                return RedirectResponse(_cont_to(con, acc, cl["id"], code), status_code=303)
            if created:
                box.add([(True, web.sms_note_letter(con, buyer, note, acc["email"]))])
            said, fresh = ("sms_name_note_created" if created else "sms_name_note_exists"), created
        else:
            code, note, outcome = web.sms_pack_note(con, cl, web.months(pack), acc["email"], terms=True)
            if code:
                return RedirectResponse(_cont_to(con, acc, cl["id"], code), status_code=303)
            if outcome != payments.EXISTS:
                # новая нота — письмом и при карте: не дойдёт клиника до оплаты — реквизиты у неё есть
                box.add([(True, web.sms_note_letter(con, cl, note, acc["email"]))])
            said = {payments.CREATED: "sms_note_created", payments.REPLACED: "sms_note_replaced"}.get(
                outcome, "sms_note_exists")
            fresh = outcome != payments.EXISTS
        # галочка — в terms_at ноты и акт акцепта (07.11), один раз на ноту (web.cont_terms)
        web.cont_terms(con, note, fresh, acc["email"], web.ip(request))
        if card:
            plan = payments.card_plan(con, note, buyer, web.ip(request))
        back = _cont_to(con, acc, cl["id"], "" if card else said)
    if plan is not None:
        return web.card_go(plan, acc["email"], back, paid="sms_card_paid")
    return RedirectResponse(back, status_code=303)


# ---------- кабинет › SMS: имя отправителя и заявление (17.10, sms_paper.py) ----------
#
# Раздел виден, только когда пакет предложен клинике (sms.offered): клиника без
# пакета про SMS в кабинете не видит ничего, как и в программе.


def _cont_sms(request: Request, con):
    """(учётная запись, открытая клиника, хозяйка имени, её счёт SMS) кабинета; счёт None —
    пакет открытой клинике не предложен. Имя общее на кабинет (26.10): заявка, заявление и год —
    у главной клиники (sms.name_owner). Клиника — из адреса формы (?c=)."""
    acc, cl = _cont_clinic(request, con, request.query_params.get("c", ""))
    if cl is None:
        return acc, None, None, None
    sa = con.execute("SELECT * FROM sms_accounts WHERE clinic_id=?", (cl["id"],)).fetchone()
    if not sms.offered(sa):
        return acc, cl, cl, None
    if account.scoped(acc) and sms.name_owner(con, cl["id"]) != cl["id"]:
        return acc, cl, cl, None          # вход кнопкой программы филиала: имя кабинета не его (27.10)
    owner = web.clinic(con, sms.name_owner(con, cl["id"]))
    return acc, cl, owner, sms.ensure(con, owner["id"])


@router.post("/cont/sms/nume")
def cont_sms_name(request: Request, name: str = Form("")) -> Response:
    """Заявка на имя из кабинета — та же sms.request_sender, что у программы и
    админки (с отказом на чужое имя); имя — кабинета (главной клиники)."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with payments.outbox() as box, db.connect(immediate=True) as con:
        acc, cl, owner, sa = _cont_sms(request, con)
        if cl is None:
            return _cont_deny(acc)
        if sa is None:
            return RedirectResponse(_cont_to(con, acc, cl["id"], "sms_not_offered"), status_code=303)
        code = sms.request_sender(con, owner["id"], name, acc["email"], box)
        # без реквизитов заявление не скачать: слова о следующем шаге — про данные клиники
        done = "sms_requested_data" if sms_paper.missing(owner) else "sms_requested"
        back = _cont_to(con, acc, cl["id"], code or done)
    return RedirectResponse(back, status_code=303)


@router.post("/cont/sms/cerere.pdf")
def cont_sms_form(request: Request, rep: str = Form("")) -> Response:
    """Заявление на имя, уже заполненное (PDF): реквизиты клиники-хозяйки имени, имя заявки,
    представитель с формы. Без заявки или без реквизитов — назад с причиной."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect(immediate=True) as con:      # счёт SMS хозяйки имени заводится здесь (sms.ensure)
        acc, cl, c, sa = _cont_sms(request, con)
        if cl is None:
            return _cont_deny(acc)
        if sa is None:
            return RedirectResponse(_cont_to(con, acc, cl["id"], "sms_not_offered"), status_code=303)
        if sa["sender_state"] != sms.S_REQUESTED or not sa["sender"]:
            return RedirectResponse(_cont_to(con, acc, cl["id"], "sms_paper_state"), status_code=303)
        if sms_paper.missing(c):
            return RedirectResponse(_cont_to(con, acc, cl["id"], "sms_paper_data"), status_code=303)
        who = sms_paper.clean_rep(rep)
        if not who:
            return RedirectResponse(_cont_to(con, acc, cl["id"], "sms_paper_rep"), status_code=303)
        body = sms_paper.render(c, sa["sender"], who)
    return Response(body, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{sms_paper.filename(sa["sender"])}"'})


def _cont_known(request: Request) -> bool:
    """Вошла ли клиника в кабинет и назвала ли форма свою клинику (только чтение)."""
    with db.connect() as con:
        return _cont_clinic(request, con, request.query_params.get("c", ""))[1] is not None


def _cont_paper_back(request: Request, code: str) -> str:
    with db.connect() as con:
        acc, cl = _cont_clinic(request, con, request.query_params.get("c", ""))
        return _cont_to(con, acc, cl["id"], code) if cl is not None else "/cont/login"


def _cont_paper_save(request: Request, body: bytes, name: str) -> str:
    with payments.outbox() as box, db.connect(immediate=True) as con:
        acc, cl, owner, sa = _cont_sms(request, con)
        if cl is None:
            return "login"
        if sa is None:
            return "sms_not_offered"
        code = sms_paper.attach(con, owner["id"], body, name, acc["email"], box)
        if code:
            return code
        # заявление принято, а год имени не оплачен — баннер называет оплату
        unpaid = config.SMS_NAME_PRICE and sms.year_of(con, owner["id"]) == sms.Y_UNPAID
        return "sms_paper_pay" if unpaid else "sms_paper_ok"


@router.post("/cont/sms/cerere")
async def cont_sms_upload(request: Request) -> Response:
    """Подписанное заявление (PDF) в базу; ставит «Заявление получено».
    ⛔ Тело читается здесь, с потолком, а не штатным разбором формы: тот кладёт
    файл на диск целиком, и потолок после него ничего не сберёг бы. Лишнее сверх
    потолка дочитывается вхолостую (до DRAIN), чтобы браузер получил ответ «файл
    велик», а не обрыв: ранний ответ при непрочитанном теле Windows рвёт RST."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    # вход — ДО чтения тела: без него аноним заставлял бы сервер читать до 32 МБ
    if not await run_in_threadpool(_cont_known, request):
        return _cont_login_redirect()

    async def back(code: str) -> Response:
        return RedirectResponse(await run_in_threadpool(_cont_paper_back, request, code), status_code=303)
    limit, drain = sms_paper.MAX_BYTES + 64 * 1024, 32 * 1024 * 1024
    try:
        declared = int(request.headers.get("content-length") or "0")
    except ValueError:
        declared = 0
    if declared > drain:
        return await back("sms_paper_big")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > drain:
            break
        if size <= limit:
            chunks.append(chunk)
    if size > limit:
        return await back("sms_paper_big")
    raw = b"".join(chunks)

    async def replay() -> dict:
        return {"type": "http.request", "body": raw, "more_body": False}

    try:
        form = await Request(request.scope, replay).form(max_files=1, max_fields=4)
    except Exception:                         # кривой multipart: тот же ответ, что пустой файл
        return await back("sms_paper_empty")
    up = form.get("file")
    if up is None or not hasattr(up, "read"):
        return await back("sms_paper_empty")
    body = await up.read(sms_paper.MAX_BYTES + 1)
    code = await run_in_threadpool(_cont_paper_save, request, body, getattr(up, "filename", "") or "")
    if code == "login":
        return _cont_login_redirect()
    return await back(code)


# ---------- кабинет › документы (29.10, contracts.py): подписанные поставщиком PDF, экземпляр клиники ----------
#
# Документы поставщика общие: нужен только вход; экземпляр клиники — только СВОИХ клиник (как cont de
# plată). Сессии кнопки программы (contlink) раздел открыт в пределах её клиники.


async def _read_upload(request: Request, limit: int) -> tuple[str, bytes, dict]:
    """Файл формы multipart с потолком — тем же приёмом, что cont_sms_upload: тело читает сам маршрут,
    лишнее сверх потолка дочитывается вхолостую (до DRAIN), чтобы браузер получил ответ, а не RST.
    → ('', байты файла, остальные поля формы) или ('big' | 'empty', b'', {})."""
    drain = 32 * 1024 * 1024
    try:
        declared = int(request.headers.get("content-length") or "0")
    except ValueError:
        declared = 0
    if declared > drain:
        return "big", b"", {}
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > drain:
            break
        if size <= limit + 64 * 1024:
            chunks.append(chunk)
    if size > limit + 64 * 1024:
        return "big", b"", {}
    raw = b"".join(chunks)

    async def replay() -> dict:
        return {"type": "http.request", "body": raw, "more_body": False}

    try:
        form = await Request(request.scope, replay).form(max_files=1, max_fields=8)
    except Exception:                         # кривой multipart: тот же ответ, что пустой файл
        return "empty", b"", {}
    up = form.get("file")
    if up is None or not hasattr(up, "read"):
        return "empty", b"", {}
    body = await up.read(limit + 1)
    return "", body, {k: v for k, v in form.multi_items() if isinstance(v, str)}


@router.get("/cont/sms/ghid", response_class=HTMLResponse)     # = sms_guide.PATH; литерал — его читает test_contlink.ROUTES
def cont_sms_guide(request: Request, c: str = "") -> Response:
    """Гид «своё имя отправителя» (sms_guide.py): страница за входом, без данных клиники; `?c=` —
    в какую клинику кабинета ведут её ссылки. Клинике без пакета SMS раздел не показан — гид тоже."""
    with db.connect() as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        cl = account.pick(con, acc, c)
        if cl is None:
            return RedirectResponse("/cont", status_code=303)
        sa = con.execute("SELECT * FROM sms_accounts WHERE clinic_id=?", (cl["id"],)).fetchone()
        if not sms.offered(sa):
            return RedirectResponse("/cont", status_code=303)
        multi = len(account.clinics(con, acc)) > 1
    return HTMLResponse(sms_guide.page(acc, config.SMS_NAME_PRICE, f"?c={cl['id']}" if multi else ""))


@router.get("/cont/sms/ghid/cadru/{key}")
def cont_sms_guide_frame(request: Request, key: str) -> Response:
    """Кадр гида — файл репозитория по ключу словаря (`sms_guide.FRAMES`), только вошедшему; неизвестный
    ключ — 404. Кадр у всех один, без данных клиники: браузеру можно его помнить."""
    with db.connect() as con:
        if _current_account(con, request) is None:
            return _cont_login_redirect()
    data = sms_guide.frame(key)
    if data is None:
        return Response(status_code=404)
    return Response(data, media_type="image/webp",
                    headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"})


def _cont_docs_back(request: Request, code: str) -> str:
    c = request.query_params.get("c", "")
    return f"/cont/documente?msg={code}" + (f"&c={c}" if c else "")


@router.get("/cont/documente", response_class=HTMLResponse)
def cont_documents(request: Request, msg: str = "", c: str = "") -> Response:
    """Раздел «Documente» — кабинет, открытый на этой вкладке (29.10): адрес живёт в письмах и в акте."""
    return _cont_dashboard(request, msg, c, tab="documente")


@router.get("/cont/documente/{doc}.pdf")
def cont_document_pdf(request: Request, doc: str) -> Response:
    """Подписанный поставщиком PDF — в окно браузера; документ общий, нужен только вход в кабинет."""
    with db.connect() as con:
        if _current_account(con, request) is None:
            return _cont_login_redirect()
    data = contracts.provider_pdf(doc) if doc in contracts.DOCS else None
    if data is None:
        return Response(status_code=404)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{contracts.filename(doc)}"'})


@router.get("/cont/modele/{key}", response_class=HTMLResponse)
def cont_model(request: Request, key: str, c: str = "") -> Response:
    """Образец закона 195 с реквизитами клиники (31.10, modele.py) — страницей, для печати. Только своя
    клиника (`?c=` филиала; чужая или неизвестная — на кабинет, без данных); неизвестный образец — 404.
    `no-store`: в странице реквизиты клиники."""
    with db.connect() as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        cl = account.pick(con, acc, c)
        if cl is None:
            return RedirectResponse("/cont", status_code=303)
        sa = con.execute("SELECT * FROM sms_accounts WHERE clinic_id=?", (cl["id"],)).fetchone()
    page = modele.render(key, cl, modele.sms_on(sa))
    if page is None:
        return Response(status_code=404)
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


@router.get("/cont/documente/{rid}/clinica.pdf")
def cont_document_mine(request: Request, rid: int) -> Response:
    """Экземпляр клиники — только своих клиник; чужой или без файла — 404, без входа — на вход."""
    with db.connect() as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        own = {r["id"] for r in account.clinics(con, acc)}
        r = contracts.get(con, rid)
        if r is None or r["clinic_id"] not in own:
            return Response(status_code=404)
        cl = web.clinic(con, r["clinic_id"])
    data = contracts.read_file(r)
    if data is None:
        return Response(status_code=404)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{contracts.clinic_filename(cl, r)}"',
                             "X-Content-Type-Options": "nosniff"})


def _cont_docs_save(request: Request, doc: str, body: bytes) -> str:
    with db.connect(immediate=True) as con:
        acc, cl = _cont_clinic(request, con, request.query_params.get("c", ""))
        if acc is None:
            return "login"
        if cl is None:
            return "pick_clinic"
        return contracts.attach(con, cl["id"], doc, body, acc["email"]) or "doc_ok"


@router.post("/cont/documente/incarca")
async def cont_document_upload(request: Request) -> Response:
    """Экземпляр, подписанный клиникой (PDF) → файл и строка. Вход — ДО чтения тела (как у заявления SMS)."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    if not await run_in_threadpool(_cont_known, request):
        return _cont_login_redirect()
    kind, body, fields = await _read_upload(request, contracts.MAX_BYTES)
    if kind:
        code = "doc_" + kind
    else:
        code = await run_in_threadpool(_cont_docs_save, request, fields.get("doc", ""), body)
    if code == "login":
        return _cont_login_redirect()
    if code == "pick_clinic":
        return RedirectResponse("/cont?msg=pick_clinic", status_code=303)
    return RedirectResponse(await run_in_threadpool(_cont_docs_back, request, code), status_code=303)


# ---------- кабинет › клиники кабинета (26.10): «Adaugă clinică», код компьютера, общая нота ----------
#
# Филиал = ещё одна клиника в том же кабинете (Олег 26.10, cabinet.py): своя лицензия, пробный,
# подписка и база; общие — вход, общая нота и имя отправителя SMS.


@router.get("/cont/clinica-noua", response_class=HTMLResponse)
def cont_add_form(request: Request, c: str = "", msg: str = "") -> Response:
    with db.connect() as con:
        acc, cl = _cont_clinic(request, con, c, post=False)
        if acc is None:
            return _cont_login_redirect()
        if cl is None:
            return RedirectResponse("/cont/inregistrare" if not account.clinics(con, acc) else "/cont",
                                    status_code=303)
        msg = msg or _add_unpaid(con, cl)      # сразу на форме: не заполнять её зря
    return HTMLResponse(views.cont_add_page(acc, cl, msg))


@router.post("/cont/clinica-noua", response_class=HTMLResponse)
def cont_add_submit(request: Request, c: str = "", name: str = Form(""), address: str = Form(""),
                    phone: str = Form(""), contact_name: str = Form(""), email: str = Form(""),
                    idno: str = Form(""), consent: str = Form(""), tier: str = Form(""),
                    months: str = Form("")) -> Response:
    """Ещё одна клиника кабинета теми же правилами и лимитом, что регистрация, но без пробного и
    без одобрения Олега (Олег 27.10, trial.NO_TRIAL): сразу на абонементе выбранного варианта и
    срока — нота за первый период и файл на срок её оплаты (account.start_paid); нота — письмом
    на ящик новой клиники. Тот же IDNO и ящик разрешены внутри кабинета, чужой клинике —
    «add_duplicate» и письмо Олегу. Ответ — страница с кодом компьютера новой клиники (виден один
    раз; программа активируется им и сразу получает файл), вход в неё — у всех записей кабинета;
    она же открыта."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect() as con:
        acc, cl = _cont_clinic(request, con, c)
    if cl is None:
        return _cont_deny(acc)
    ip = web.ip(request)
    f, code = account.clean_new({"name": name, "address": address, "phone": phone, "contact_name": contact_name,
                                 "email": email, "idno": idno, "consent": consent})
    f.update(tier=tier, months=months)          # выбор возвращается в форму вместе с полями
    if code:
        return HTMLResponse(views.cont_add_page(acc, cl, code, f), status_code=400)
    if months not in ("1", "12") or tiers.list_price(tier) <= 0:
        return HTMLResponse(views.cont_add_page(acc, cl, "tier_not_sold" if tiers.list_price(tier) <= 0 else "bad_months",
                                                f), status_code=400)
    with db.connect() as con:
        if (late := _add_unpaid(con, cl)):
            return HTMLResponse(views.cont_add_page(acc, cl, late, f), status_code=409)
    if trial.limited(ip):
        return HTMLResponse(views.cont_add_page(acc, cl, "limited", f), status_code=429)
    trial.note(ip)
    act = until = ""
    main = nota = None
    with payments.outbox() as box, db.connect(immediate=True) as con:      # письмо новой клинике — после commit
        if len(account.clinics(con, acc)) >= account.CLINICS_MAX:
            return HTMLResponse(views.cont_add_page(acc, cl, "clinics_max", f), status_code=409)
        outcome, new = account.add_clinic(con, cl, f, ip, acc["email"], tier, int(months))
        if outcome != trial.DUPLICATE:
            con.execute("UPDATE accounts SET clinic_id=? WHERE id=?", (new["id"], acc["id"]))
            act, until = account.new_code(con, new, acc["email"])
            main = cabinet.main_of(con, new["id"])
            nota = payments.debt_of(con, new["id"])
            if outcome == trial.ADDED:
                box.add(_added_letter(con, new, nota, acc["email"]))
    trial.notify(new, outcome, ip, dict(f, cabinet=f"{cl['name']} ({cl['id']})",
                                        nota=f"{nota['reference']}, {nota['amount']} MDL" if nota else ""),
                 trial.ORIGIN_CONT_ADD)
    if outcome == trial.DUPLICATE:
        return HTMLResponse(views.cont_add_page(acc, cl, "add_duplicate", f), status_code=409)
    return HTMLResponse(views.cont_activation_page(acc, new, act, until, main, download.latest(),
                                                   "clinic_added" if outcome == trial.ADDED else "clinic_added_wait"))


def _add_unpaid(con, cl) -> str:
    """Текст отказа «Adaugă clinică», пока у клиники кабинета просрочена первая нота
    (account.overdue_first), или ''. Заявкой не считается: лимит заявок не тратит."""
    if revoke.in_cabinet(con, cl["id"]):
        # лицензия клиники кабинета отозвана (11.11): новая клиника получила бы файл на срок оплаты
        # первой ноты — в обход отзыва
        return views.cont_text("revoked")
    late = account.overdue_first(con, cl["id"])
    if late is None:
        return ""
    clinic, nota = late
    return views.cont_text("add_unpaid").format(name=clinic["name"], ref=nota["reference"] if nota else "—")


def _added_letter(con, c, p, who: str) -> list:
    """Клинике из «Adaugă clinică» — одно письмо: включена, срок на оплату, нота первого периода с
    реквизитами. СОБРАТЬ в транзакции (ссылка страницы оплаты, код подтверждения ящика — записи в
    базу), отправить после её commit (06.11; раньше SMTP шёл под её замком записи) → список для
    `box.add`: пуст или одно письмо. Ушло — напоминание «нота» за этот срок задача уже не шлёт
    (отметка jobs.INVOICE — `remind` письма, пишется после удачной отправки: у срока на оплату её
    окно открыто с первого дня); не ушло — пришлёт задача. Ящик не подтверждён (не совпал со входом
    кабинета, emailconf.on_new_clinic) — в том же письме «Confirmă adresa» и код, как в письме о
    лицензии (license.letter_latest): одно письмо, не два."""
    sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (c["id"],)).fetchone()
    if p is None or sub is None or not c["email"]:
        return []
    page = paylink.for_mail(con, c, who)
    valid = db.parse_ts(sub["valid_until"])
    try:
        subject, body = mail.clinic_added_letter(c["name"], valid, valid + timedelta(days=int(sub["grace_days"])),
                                                 p["reference"], p["amount"], p["months"], p["tier"],
                                                 pay_url=page if maib.enabled() else None, page=page)
        confirm = emailconf.for_letter(con, c, who)
        if confirm:
            body = mail.with_confirm(body, *confirm, emailconf.LINK_TTL.days)
    except (RuntimeError, ValueError) as e:
        log.error("письмо новой клинике кабинета %s не отправлено: %r", c["id"], e)
        return []
    return [(True, mail.Letter(c["email"], subject, body, c["id"], who, f"клиника добавлена, нота {p['reference']}",
                               f"письмо новой клинике кабинета {c['id']}",
                               remind=(c["id"], jobs.INVOICE, sub["valid_until"])))]


@router.post("/cont/cod", response_class=HTMLResponse)
def cont_code_new(request: Request, c: str = "") -> Response:
    """Код компьютера клиники кабинета (7 цифр, 7 дней, один раз): прежний неиспользованный
    гаснет. Страница с кодом — ответ формы, код виден один раз."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect(immediate=True) as con:
        acc, cl = _cont_clinic(request, con, c)
        if cl is None:
            return _cont_deny(acc)
        if cl["declined_at"]:
            return RedirectResponse(_cont_to(con, acc, cl["id"], "closed"), status_code=303)
        code, until = account.new_code(con, cl, acc["email"])
        if not code:
            return RedirectResponse(_cont_to(con, acc, cl["id"], "code_limit"), status_code=303)
        main = cabinet.main_of(con, cl["id"])
    return HTMLResponse(views.cont_activation_page(acc, cl, code, until, main, download.latest()))


def _group_state(con, acc):
    """(клиники записи для выбора, открытая общая нота, её строки)."""
    mine = [r for r in account.clinics(con, acc) if r["declined_at"] is None]
    rows = [(r, con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (r["id"],)).fetchone(), None)
            for r in mine]
    pending = next((g for g in (payments.group_of(con, r["id"]) for r in mine) if g is not None), None)
    return rows, pending, (payments.lines_of(con, pending["id"]) if pending is not None else [])


@router.get("/cont/nota-comuna", response_class=HTMLResponse)
def cont_group(request: Request, msg: str = "") -> Response:
    """Общая нота на клиники кабинета (Олег 26.10: «Нужен и общий счёт на все клиники кабинета»)."""
    with db.connect() as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        if not account.clinics(con, acc):
            return RedirectResponse("/cont/inregistrare", status_code=303)
        rows, pending, lines = _group_state(con, acc)
    return HTMLResponse(views.cont_group_page(acc, rows, pending, lines, msg, card_on=maib.enabled()))


def _group_submit(request: Request, form: dict, ip: str) -> Response:
    back = "/cont/nota-comuna"
    card = form.get("method") == payments.CARD and maib.enabled()
    plan = None
    with payments.outbox() as box, db.connect(immediate=True) as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        rows, pending, _ = _group_state(con, acc)
        if form.get("terms") != "1":
            return RedirectResponse(f"{back}?msg=need_terms", status_code=303)
        ref = form.get("ref") or ""
        if ref:
            # карта к открытой общей ноте — за галочкой условий, ссылка maib по клику
            if pending is None or pending["reference"] != ref:
                return RedirectResponse(f"{back}?msg=group_gone", status_code=303)
            if not card:
                return RedirectResponse(f"{back}?msg=no_card", status_code=303)
            web.cont_terms(con, pending, False, acc["email"], ip)   # terms_at и акт — один раз на ноту (07.11)
            plan = payments.card_plan(con, pending, web.clinic(con, pending["clinic_id"]), ip)
        else:
            picks = []
            for r, _, _ in rows:
                t = form.get(f"t_{r['id']}") or ""
                if t:
                    picks.append((r, t, web.months(form.get(f"m_{r['id']}") or "1")))
            if not picks:
                return RedirectResponse(f"{back}?msg=group_empty", status_code=303)
            if any(revoke.is_revoked(r) for r, _, _ in picks):
                return RedirectResponse(f"{back}?msg=revoked", status_code=303)
            payer = picks[0][0]
            if len(payer["idno"] or "") != 13:
                return RedirectResponse(f"{back}?msg=need_idno_payer", status_code=303)
            try:
                p, replaced = payments.create_group(con, payer, picks, acc["email"])
            except ValueError as e:
                why = {"too_many": "group_too_many", "months": "bad_months"}.get(str(e), "tier_not_sold")
                return RedirectResponse(f"{back}?msg={why}", status_code=303)
            web.cont_terms(con, p, True, acc["email"], ip)          # акт каждой клиники строк (07.11)
            box.add([(True, web.payment_letter(con, payer, p, acc["email"]))])
            if card:
                plan = payments.card_plan(con, p, payer, ip)
    if plan is not None:
        return web.card_go(plan, acc["email"], back, gone="group_gone")
    return RedirectResponse(f"{back}?msg={'group_replaced' if replaced else 'group_created'}", status_code=303)


@router.post("/cont/nota-comuna")
async def cont_group_submit(request: Request) -> Response:
    """Общая нота: у каждой клиники вариант (`t_<id>`, пусто — не входит) и срок (`m_<id>`),
    одна галочка условий; заменяет открытые ноты своих клиник и прежнюю общую (payments.
    create_group); переводом — нота здесь и письмом плательщику, картой — сразу к maib. `ref` —
    карта к открытой общей ноте."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    form = await request.form(max_fields=2 * (account.CLINICS_MAX + 4))
    data = {k: str(v) for k, v in form.items() if isinstance(v, str)}
    return await run_in_threadpool(_group_submit, request, data, web.ip(request))


@router.post("/cont/nota-comuna/anuleaza")
def cont_group_cancel(request: Request, ref: str = Form("")) -> Response:
    """Отменить открытую общую ноту: клиники свободны — своя нота или новая общая. Деньги,
    пришедшие по отменённой, не теряются (зачёт повторного платежа)."""
    if not auth.same_origin_post(request):
        return Response(status_code=403)
    with db.connect(immediate=True) as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        _, pending, _ = _group_state(con, acc)
        if pending is None or pending["reference"] != ref:
            return RedirectResponse("/cont/nota-comuna?msg=group_gone", status_code=303)
        payments.reject(con, pending, "отменена в кабинете", acc["email"])
    return RedirectResponse("/cont/nota-comuna?msg=group_cancelled", status_code=303)


@router.get("/cont/acceptari", response_class=HTMLResponse)     # = terms.PAGE; литерал — его читает test_contlink.ROUTES
def cont_terms_list(request: Request, msg: str = "", c: str = "") -> Response:
    """Кабинет: акты акцепта открытой клиники (`?c=` — какой). Сессии кнопки программы — своя."""
    with db.connect() as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        cl = account.pick(con, acc, c)
        if cl is None:
            return RedirectResponse("/cont", status_code=303)
        multi = len(account.clinics(con, acc)) > 1
        return HTMLResponse(terms.cont_list_page(acc, cl, con, msg, multi=multi))


@router.get("/cont/acceptari/{aid}", response_class=HTMLResponse)
def cont_terms_act(request: Request, aid: str, c: str = "") -> Response:
    """Печатная страница акта — только СВОЕЙ клиники: чужой id — 404 словами, без разницы с несуществующим."""
    with db.connect() as con:
        acc = _current_account(con, request)
        if acc is None:
            return _cont_login_redirect()
        cl = account.pick(con, acc, c)
        if cl is None:
            return RedirectResponse("/cont", status_code=303)
        row = terms.get(con, cl["id"], aid)
        if row is None:
            return HTMLResponse(views._cont_shell("Actul nu există", "<div class='card'><p>Actul cerut nu există "
                                                  "sau nu aparține acestei clinici.</p></div>", acc,
                                                  lead=f"<a href='{terms.PAGE}'>Toate actele</a>"), status_code=404)
        multi = len(account.clinics(con, acc)) > 1
        return HTMLResponse(terms.cont_act_page(acc, cl, row, multi=multi))
