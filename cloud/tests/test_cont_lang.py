"""Вход в кабинет по-русски: страницы до входа на языке ссылки (RO без неё), кабинет после входа — румынский."""
import ast
import http.cookiejar
import re
import sys
import urllib.parse

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import account, auth, entry_text, trial, views  # noqa: E402
from test_account import FakeGoogle, _jwt  # noqa: E402
from test_ads import _consent, _conv  # noqa: E402
from test_branches import BANK_ENV, IDNO, _letters  # noqa: E402

ENV = {**BANK_ENV, "DP_TRIAL_MODE": "auto"}
ROUTES = CLOUD / "app" / "routes_cont.py"
ENTRY_VIEWS = ("cont_login_page", "cont_email_code_page", "cont_register_page", "cont_code_page")
RO_LETTERS = re.compile("[ăâîșțşţĂÂÎȘȚŞŢ]")
CYRILLIC = re.compile("[Ѐ-ӿ]")


def _visible(body: str) -> str:
    """Текст, который видит человек: без скриптов и стилей, плюс подсказки атрибутов."""
    body = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", body)
    attrs = " ".join(re.findall(r"(?:placeholder|aria-label|title|alt)='([^']*)'", body))
    return re.sub(r"<[^>]+>", " ", body) + " " + attrs


def _ro_words(body: str) -> list[str]:
    return sorted({m.group(0) for m in re.finditer(r"\S*[ăâîșțşţĂÂÎȘȚŞŢ]\S*", _visible(body))})


def _lang(body: str) -> str:
    m = re.search(r"<html lang='([a-z]+)'", body)
    return m.group(1) if m else ""


def _entry_codes() -> set[str]:
    """Коды сообщений, которые могут показать страницы до входа: из маршрутов, отказов Google и формы пробного."""
    codes = {account.DENIED, account.EXPIRED, account.FAILED, account.UNVERIFIED, account.OFF, *trial.ASK_PHONE}
    src = ROUTES.read_text(encoding="utf-8")
    codes |= set(re.findall(r"/cont/login\?msg=([a-z_]+)", src))
    for n in ast.walk(ast.parse(src)):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ENTRY_VIEWS
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "views"):
            codes |= {a.value for a in n.args if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value}
    clean = next(n for n in ast.walk(ast.parse((CLOUD / "app" / "trial.py").read_text(encoding="utf-8")))
                 if isinstance(n, ast.FunctionDef) and n.name == "clean")
    for n in ast.walk(clean):
        if isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple) and len(n.value.elts) == 2:
            code = n.value.elts[1]
            if isinstance(code, ast.Constant) and code.value:
                codes.add(code.value)
    return codes


def _fields(s: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", s))


def suite_texts(res: Result) -> None:
    """Без сервера: словари двух языков сходятся, у каждого сообщения шагов входа есть русский текст."""
    src = ROUTES.read_text(encoding="utf-8") if ROUTES.exists() else ""
    res.ok("исходники нашлись: routes_cont.py с вызовами страниц входа",
           all(f"views.{v}(" in src for v in ENTRY_VIEWS), str(ROUTES))
    ro, ru = entry_text.W[entry_text.RO], entry_text.W[entry_text.RU]
    res.check("ключи слов RO и RU одни", sorted(set(ro) ^ set(ru)), [])
    bad = []
    for k in ro.keys() & ru.keys():
        a, b = ro[k], ru[k]
        if isinstance(a, list):
            if not isinstance(b, list) or len(a) != len(b) or any(_fields(x) != _fields(y) for x, y in zip(a, b)):
                bad.append(k)
        elif _fields(a) != _fields(b):
            bad.append(k)
    res.check("подстановки {…} в словах RO и RU одни", sorted(bad), [])
    codes = _entry_codes()
    res.ok("коды шагов входа нашлись: из маршрутов, Google и формы пробного",
           {"bad_email", "bad_code", "logged_out", "google_denied", "bad_idno", "no_consent", "duplicate"} <= codes,
           repr(sorted(codes)))
    res.check("у каждого сообщения шагов входа есть русский текст", sorted(codes - set(entry_text.MSG_RU)), [])
    res.check("у русского сообщения есть румынское (опорное)",
              sorted(c for c in entry_text.MSG_RU if c not in views.CONT_MSG and c not in views.TRIAL_MSG), [])
    res.check("в русских словах нет румынских букв",
              sorted(k for k, v in [*ru.items(), *entry_text.MSG_RU.items()]
                     if RO_LETTERS.search(v if isinstance(v, str) else " ".join(v))), [])
    res.check("сообщение по коду: RU — русское, RO и без языка — прежнее румынское",
              (views.cont_text("bad_code", "ru"), views.cont_text("bad_code", "ro"), views.cont_text("bad_code")),
              (entry_text.MSG_RU["bad_code"], views.TRIAL_MSG["bad_code"], views.TRIAL_MSG["bad_code"]))
    res.check("код без русского текста на русской странице — румынский, не пустой",
              views.cont_text("saved", "ru"), views.CONT_MSG["saved"])
    res.check("язык: только ro/ru, иначе ro",
              [entry_text.of(x) for x in ("ru", "ro", "RU", "en", "", None, "ru'><x>")],
              ["ru", "ro", "ro", "ro", "ro", "ro", "ro"])
    res.check("числа по-русски: дни и минуты",
              [entry_text.plural_ru(n, "день", "дня", "дней") for n in (1, 2, 5, 11, 21, 30)],
              ["1 день", "2 дня", "5 дней", "11 дней", "21 день", "30 дней"])


def suite_oauth(res: Result) -> None:
    """Без сервера: язык в куке входа Google — подписан; кука прежнего вида (без языка) годна и даёт RO."""
    state, nonce = "st-1", "nc-1"
    res.check("язык из куки входа: ru, прежняя кука без языка — ro, чужое значение — ro",
              [account.oauth_lang(auth.oauth_cookie(b)) for b in (f"{state}|{nonce}|ru", f"{state}|{nonce}",
                                                                  f"{state}|{nonce}|en")],
              ["ru", "ro", "ro"])
    forged = auth.oauth_cookie(f"{state}|{nonce}|ro").replace("|ro|", "|ru|")
    res.check("подменённый язык в куке ломает подпись — ro", account.oauth_lang(forged), "ro")
    seen = {}

    def exchange(code):
        seen["code"] = code
        return {"id_token": _jwt({"iss": "https://accounts.google.com", "aud": account.config.GOOGLE_CLIENT_ID,
                                  "exp": 4102444800, "nonce": nonce, "sub": "g-1", "email": "a@b.md",
                                  "email_verified": True, "name": "A"})}
    real = account.exchange
    account.exchange = exchange
    try:
        got = [account.finish("c", state, auth.oauth_cookie(b))[1] for b in
               (f"{state}|{nonce}|ru", f"{state}|{nonce}|ro", f"{state}|{nonce}")]
    finally:
        account.exchange = real
    res.check("nonce из куки с языком и из прежней — сходится с id_token", got, ["", "", ""])


def suite_pages(res: Result) -> None:
    """Вход по e-mail до регистрации: по-русски по ссылке, по-румынски без неё; кабинет — румынский."""
    with Server(env=ENV) as s:
        anon = Client(s.url)
        ro = anon.get("/cont/login")
        res.ok("без параметра — румынский: новичку «Începeți luna gratuită», переключатель на RU",
               ro.status == 200 and _lang(ro.body) == "ro" and "Începeți luna gratuită" in ro.body
               and "href='/cont/login?lang=ru'" in ro.body and "href='/auth/google'" not in ro.body
               and not CYRILLIC.search(_visible(ro.body)), ro.body[-300:])
        ru = anon.get("/cont/login?lang=ru")
        res.ok("?lang=ru — русский: «Начать бесплатный месяц», что дальше, переключатель на RO, сайт — ru.html",
               ru.status == 200 and _lang(ru.body) == "ru" and "Начать бесплатный месяц" in ru.body
               and "без карты" in ru.body and "href='/cont/login?lang=ro'" in ru.body
               and "https://dentpilot.md/ru.html" in ru.body and "name='lang' value='ru'" in ru.body,
               ru.body[-300:])
        res.check("на русской странице входа нет румынских слов", _ro_words(ru.body), [])
        guess = anon.get("/cont/login", headers={"Accept-Language": "ru-RU,ru;q=0.9"})
        res.check("Accept-Language: ru — всё равно румынский (не угадываем по браузеру)", _lang(guess.body), "ro")
        res.check("чужое значение lang — румынский и не попадает в страницу",
                  [(_lang(r.body), "<x>" in r.body) for r in (anon.get("/cont/login?lang=en"),
                                                              anon.get("/cont/login?lang=%3Cx%3E"))],
                  [("ro", False), ("ro", False)])
        res.check("/cont без входа: без параметра — на вход, ?lang=ru — на русский вход, чужой — на вход",
                  [(r.status, r.location) for r in (anon.get("/cont"), anon.get("/cont?lang=ru"),
                                                    anon.get("/cont?lang=xx"))],
                  [(303, "/cont/login"), (303, "/cont/login?lang=ru"), (303, "/cont/login")])

        c = Client(s.url)
        r = c.post("/cont/login/email", email="не адрес", lang="ru")
        res.ok("плохой e-mail по-русски: 400, русский баннер, страница русская",
               r.status == 400 and entry_text.MSG_RU["bad_email"] in r.body and _lang(r.body) == "ru", r.body[-300:])
        mail_to = "ru@clinica-ru.md"
        r = c.post("/cont/login/email", email=mail_to, lang="ru")
        vid = (re.search(r"name='verify_id' value='([^']+)'", r.body) or [None, ""])[1]
        res.ok("код из письма — страница по-русски, язык едет в форме",
               r.status == 200 and _lang(r.body) == "ru" and "Код из письма" in r.body
               and "name='lang' value='ru'" in r.body and not _ro_words(r.body), repr(_ro_words(r.body)))
        bad = c.post("/cont/login/cod", verify_id=vid, code="000000", email=mail_to, lang="ru")
        res.ok("неверный код — русский баннер", bad.status == 400 and entry_text.MSG_RU["bad_code"] in bad.body,
               bad.body[-300:])
        code = re.search(r": (\d{6})\n", [x for x in _letters(s) if x[0] == mail_to][-1][2]).group(1)
        r = c.post("/cont/login/cod", verify_id=vid, code=code, email=mail_to, lang="ru")
        res.check("верный код новичка — регистрация по-русски", (r.status, r.location),
                  (303, "/cont/inregistrare?lang=ru"))
        reg = c.get("/cont/inregistrare?lang=ru")
        res.ok("регистрация по-русски: поля, согласие, полоса cookie, переключатель, «Выйти» с языком",
               reg.status == 200 and _lang(reg.body) == "ru" and "Название клиники" in reg.body
               and "Принять" in reg.body and "data-v='granted'" in reg.body
               and "href='/cont/inregistrare?lang=ro'" in reg.body and "Выйти" in reg.body, reg.body[-300:])
        res.check("на русской регистрации нет румынских слов", _ro_words(reg.body), [])
        res.check("/cont записи без клиники с ?lang=ru — на русскую регистрацию", c.get("/cont?lang=ru").location,
                  "/cont/inregistrare?lang=ru")
        res.check("вошедший без клиники открыл /cont/login?lang=ru — язык не теряется",
                  c.get("/cont/login?lang=ru").location, "/cont?lang=ru")
        r = c.post("/cont/inregistrare", name="Clinica RU", idno="", contact_name="Ion", phone="022123456", lang="ru")
        res.ok("без согласия — русский баннер, введённое не потеряно",
               r.status == 400 and entry_text.MSG_RU["no_consent"] in r.body and "value='Clinica RU'" in r.body,
               r.body[-300:])
        r = c.post("/cont/inregistrare", name="Clinica RU", idno="123", contact_name="Ion", phone="022123456",
                   consent="1", lang="ru")
        res.ok("плохой IDNO — русский баннер", r.status == 400 and entry_text.MSG_RU["bad_idno"] in r.body,
               r.body[-300:])
        r = c.post("/cont/iesire", lang="ru")
        res.check("выход с русской страницы — на русский вход", (r.status, r.location),
                  (303, "/cont/login?msg=logged_out&lang=ru"))
        out = c.get(r.location)
        res.ok("«Вы вышли из кабинета.» по-русски", entry_text.MSG_RU["logged_out"] in out.body, out.body[-300:])

        # вернулись: тот же ящик, регистрация до конца — дальше кабинет румынский
        r = c.post("/cont/login/email", email=mail_to, lang="ru")
        vid = re.search(r"name='verify_id' value='([^']+)'", r.body).group(1)
        code = re.search(r": (\d{6})\n", [x for x in _letters(s) if x[0] == mail_to][-1][2]).group(1)
        c.post("/cont/login/cod", verify_id=vid, code=code, email=mail_to, lang="ru")
        r = c.post("/cont/inregistrare", name="Clinica RU", idno="", contact_name="Ion", phone="022123456",
                   consent="1", lang="ru")
        res.ok("регистрация по-русски без согласия на cookie — в кабинет, как прежде",
               r.status == 303 and r.location.startswith("/cont?msg=registered"), f"{r.status} {r.location}")
        home = c.get("/cont")
        res.ok("кабинет после входа — румынский", home.status == 200 and _lang(home.body) == "ro"
               and "Кабинет" not in home.body, home.body[:300])

        # румынский путь прежний: ни поля языка, ни хвоста в адресах
        d = Client(s.url)
        r = d.post("/cont/login/email", email="ro@clinica-ro.md")
        vid = re.search(r"name='verify_id' value='([^']+)'", r.body).group(1)
        res.ok("румынский код из письма — без поля языка и без русских слов",
               _lang(r.body) == "ro" and "name='lang'" not in r.body and not CYRILLIC.search(_visible(r.body)))
        code = re.search(r": (\d{6})\n", [x for x in _letters(s) if x[0] == "ro@clinica-ro.md"][-1][2]).group(1)
        r = d.post("/cont/login/cod", verify_id=vid, code=code, email="ro@clinica-ro.md")
        res.check("румынский верный код — прежний адрес регистрации", r.location, "/cont/inregistrare")
        reg = d.get("/cont/inregistrare")
        res.ok("румынская регистрация: прежние слова, без русских, полоса cookie румынская",
               _lang(reg.body) == "ro" and "Denumirea clinicii" in reg.body and "Accept" in reg.body
               and not CYRILLIC.search(_visible(reg.body)), reg.body[-300:])


def suite_duplicate(res: Result) -> None:
    """Повтор по IDNO по-русски: код на ящик клиники — страница и отказ кода по-русски."""
    with Server(env=ENV) as s:
        first = Client(s.url)
        r = first.post("/cont/login/email", email="main@zambet-ru.md")
        vid = re.search(r"name='verify_id' value='([^']+)'", r.body).group(1)
        code = re.search(r": (\d{6})\n", _letters(s)[-1][2]).group(1)
        first.post("/cont/login/cod", verify_id=vid, code=code, email="main@zambet-ru.md")
        r = first.post("/cont/inregistrare", name="Clinica Zambet RU", idno=IDNO, contact_name="Ion",
                       phone="022123456", consent="1")
        res.ok("первая клиника заведена", r.status == 303, f"{r.status} {r.location}")
        c = Client(s.url)
        r = c.post("/cont/login/email", email="director@gmail-ru.md", lang="ru")
        vid = re.search(r"name='verify_id' value='([^']+)'", r.body).group(1)
        code = re.search(r": (\d{6})\n", [x for x in _letters(s) if x[0] == "director@gmail-ru.md"][-1][2]).group(1)
        c.post("/cont/login/cod", verify_id=vid, code=code, email="director@gmail-ru.md", lang="ru")
        r = c.post("/cont/inregistrare", name="Zambet", idno=IDNO, contact_name="Ion", phone="022123456",
                   consent="1", lang="ru")
        res.ok("тот же IDNO — страница кода по-русски, язык в форме, без румынских слов",
               r.status == 200 and _lang(r.body) == "ru" and "Подключение кабинета" in r.body
               and "name='lang' value='ru'" in r.body and not _ro_words(r.body),
               repr(_ro_words(r.body)) + r.body[-200:])
        vid = re.search(r"name='verify_id' value='([^']+)'", r.body).group(1)
        r = c.post("/cont/inregistrare/cod", verify_id=vid, code="000000", lang="ru")
        res.ok("неверный код подключения — русский баннер",
               r.status == 400 and entry_text.MSG_RU["bad_code"] in r.body and _lang(r.body) == "ru", r.body[-300:])


def _google(c: Client, fake: FakeGoogle, start: str) -> tuple:
    r = c.get(start)
    loc = fake.visit(r.location)
    return r, c.get("/auth/google/callback?" + urllib.parse.urlsplit(loc).query)


def suite_google(res: Result) -> None:
    """Вход Google по-русски: язык переживает поход к Google; отказы — на русский вход; румынский путь прежний."""
    g = FakeGoogle()
    with Server(env={**ENV, **g.env}) as s:
        page = Client(s.url).get("/cont/login?lang=ru")
        res.ok("кнопка Google на русской странице несёт язык",
               "href='/auth/google?lang=ru'" in page.body and "Продолжить с Google" in page.body, page.body[-300:])
        c = Client(s.url)
        start, back = _google(c, g, "/auth/google?lang=ru")
        res.check("Google по-русски: новая запись — на русскую регистрацию", (start.status, back.status, back.location),
                  (302, 303, "/cont/inregistrare?lang=ru"))
        d = Client(s.url)
        d.get("/auth/google?lang=ru")
        r = d.get("/auth/google/callback?error=access_denied")
        res.check("отказ у Google — на русский вход со словами отказа", r.location,
                  f"/cont/login?msg={account.DENIED}&lang=ru")
        res.ok("слова отказа Google по-русски", entry_text.MSG_RU[account.DENIED] in d.get(r.location).body)
        r = d.get("/auth/google/callback?code=x&state=not-ours")
        res.check("state не сошёлся — на русский вход", r.location, f"/cont/login?msg={account.EXPIRED}&lang=ru")
        g.identity = dict(sub="g-ro-1", email="ro@google-ro.md", name="Ana", email_verified=True)
        e = Client(s.url)
        start, back = _google(e, g, "/auth/google")
        res.check("Google по-румынски — прежний адрес регистрации", back.location, "/cont/inregistrare")
        f = Client(s.url)
        f.jar.set_cookie(http.cookiejar.Cookie(
            0, auth.OAUTH_COOKIE, "x", None, False, s.url.split("//")[1].split(":")[0], False, False, "/auth/google",
            True, False, None, False, None, None, {}))
        res.check("битая кука входа — румынский вход (язык не угадываем)",
                  f.get("/auth/google/callback?code=x&state=y").location, f"/cont/login?msg={account.EXPIRED}")


def suite_ads(res: Result) -> None:
    """Конверсия Google Ads после русской регистрации — как после румынской: страница, кука, одно событие."""
    with Server(env=ENV) as s:
        c = Client(s.url)
        _consent(c, "granted")
        r = c.post("/cont/login/email", email="ads@clinica-ru.md", lang="ru")
        vid = re.search(r"name='verify_id' value='([^']+)'", r.body).group(1)
        code = re.search(r": (\d{6})\n", _letters(s)[-1][2]).group(1)
        c.post("/cont/login/cod", verify_id=vid, code=code, email="ads@clinica-ru.md", lang="ru")
        r = c.post("/cont/inregistrare", name="Clinica Ads RU", idno="", contact_name="Ion", phone="022123456",
                   consent="1", lang="ru")
        res.ok("русская регистрация с согласием — на страницу конверсии с одноразовой кукой",
               r.status == 303 and r.location == "/cont/bun-venit" and _conv(c) is not None, f"{r.status} {r.location}")
        page = c.get(r.location)
        res.ok("страница конверсии — одно событие, дальше кабинет",
               page.status == 200 and page.body.count("gtag('event','conversion'") == 1
               and "/cont?msg=registered" in page.body, page.body[-300:])


if __name__ == "__main__":
    from harness import run
    sys.exit(run([("Вход по-русски: слова", suite_texts), ("Вход по-русски: Google-кука", suite_oauth),
                  ("Вход по-русски: страницы", suite_pages), ("Вход по-русски: повтор IDNO", suite_duplicate),
                  ("Вход по-русски: Google", suite_google), ("Вход по-русски: конверсия", suite_ads)]))
