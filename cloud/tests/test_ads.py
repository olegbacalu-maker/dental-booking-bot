"""Тег Google Ads кабинета (ads.py): конверсия «регистрация пробного месяца».

Что держит набор:
- ID тега и метка конверсии — те, что прислал Олег; ремаркетинга нет;
- Google — только на странице конверсии и только с согласием (`dp_consent=granted`): ни вход, ни регистрация,
  ни кабинет его не грузят; на странице конверсии нет данных клиники;
- событие ровно одно на регистрацию: кука страницы гаснет на первом заходе, повтор, ошибка формы, повторный вход,
  повтор по IDNO и чужая кука ведут в кабинет без события;
- политика называет то, что делает код.
"""
import ast
import http.cookiejar
import re
import sys

from harness import CLOUD, Client, Result, Server

sys.path.insert(0, str(CLOUD))
from app import ads, auth  # noqa: E402
from test_branches import BANK_ENV, IDNO, _enter, _sql  # noqa: E402

ENV = {**BANK_ENV, "DP_TRIAL_MODE": "auto"}
GTM = "googletagmanager.com"
PRIVACY = CLOUD.parent / "docs" / "site" / "privacy.html"


def _form(n: int, **over) -> dict:
    return dict(dict(name=f"Clinica Ads {n}", idno="", contact_name="Ion Rusu", phone="022123456", consent="1"),
                **over)


def _consent(c: Client, value: str) -> None:
    """Выбор полосы согласия — как его оставил бы сайт: кука на хосте сервера."""
    host = c.base.split("//", 1)[1].split(":", 1)[0]
    c.jar.set_cookie(http.cookiejar.Cookie(
        0, ads.CONSENT_COOKIE, value, None, False, host, False, False, "/", True, False, None, False, None, None, {}))


def _conv(c: Client):
    return next((k for k in c.jar if k.name == ads.CONV_COOKIE), None)


def _events(body: str) -> int:
    return len(re.findall(r"gtag\('event','conversion'", body))


def _calls(fn_name: str) -> list:
    """Где в cloud/app зовут ads.<fn_name>: [(файл, объемлющая функция)]."""
    out = []
    for f in sorted((CLOUD / "app").glob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for top in ast.walk(tree):
            if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for n in ast.walk(top):
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == fn_name
                        and isinstance(n.func.value, ast.Name) and n.func.value.id == "ads"):
                    out.append((f.name, top.name))
    return sorted(set(out))


def suite_rules(res: Result) -> None:
    """Без сервера: значения тега, кука по виду, где живёт Google."""
    res.check("тег и метка конверсии — как в файле Олега",
              (ads.TAG, ads.CONVERSION, ads.VALUE, ads.CURRENCY),
              ("AW-18609293874", "AW-18609293874/dVsACMrCxMQdELKUzalF", 1.0, "USD"))
    s = ads.conversion_script("/cont?msg=registered_issued")
    res.ok("событие одно, ремаркетинга нет, до update — denied (Consent Mode v2)",
           _events(s) == 1 and "allow_ad_personalization_signals:false" in s
           and "ad_personalization:'granted'" not in s and s.index("'consent','default'") < s.index("'consent','update'")
           < s.index("'event','conversion'"), s)
    res.ok("кука конверсии своего вида: кука кабинета её не заменит, и наоборот",
           auth.read_conv(auth.account_cookie("a_1", "s_1")) is None
           and auth._read("account", auth.conv_cookie("a_1", "registered_issued", 60)) is None
           and auth.read_conv(auth.conv_cookie("a_1", "registered_issued", 60)) == ("a_1", "registered_issued"))
    files = sorted(f.name for f in (CLOUD / "app").glob("*.py"))
    res.ok("исходники нашлись: ads.py, views.py, routes_cont.py",
           all(x in files for x in ("ads.py", "views.py", "routes_cont.py")), repr(files))
    gtm = sorted(f.name for f in (CLOUD / "app").glob("*.py") if GTM in f.read_text(encoding="utf-8"))
    res.check("⛔ адрес Google-тега есть только в ads.py", gtm, ["ads.py"])
    res.check("⛔ скрипт конверсии зовёт только страница конверсии", _calls("conversion_script"),
              [("views.py", "cont_welcome_page")])
    res.check("полоса согласия — только на странице регистрации", _calls("consent_bar"),
              [("views.py", "cont_register_page")])


def suite_flow(res: Result) -> None:
    """Регистрация без согласия, с согласием, с отказом, ошибка формы, повторный вход, чужая кука."""
    with Server(env=ENV) as s:
        anon = Client(s.url)
        r = anon.get(ads.PATH)
        res.check("без входа страница конверсии — на вход", (r.status, r.location), (303, "/cont/login"))
        login = anon.get("/cont/login")
        res.ok("страница входа Google не грузит", login.status == 200 and GTM not in login.body)

        # без выбора: в кабинет, как раньше
        a = _enter(s, "a@ads.md")
        page = a.get("/cont/inregistrare")
        res.ok("страница регистрации: полоса согласия есть, Google нет",
               page.status == 200 and "dp-cc" in page.body and "data-v='granted'" in page.body and GTM not in page.body)
        r = a.post("/cont/inregistrare", **_form(1))
        res.check("без согласия — сразу в кабинет, страницы конверсии нет", (r.status, r.location),
                  (303, "/cont?msg=registered_issued"))
        res.ok("без согласия кука конверсии не ставится", _conv(a) is None)
        home = a.get("/cont")
        res.ok("кабинет Google не грузит", home.status == 200 and GTM not in home.body and "Clinica Ads 1" in home.body)
        r = a.get(ads.PATH)
        res.check("без своей куки страница конверсии — в кабинет", (r.status, r.location), (303, "/cont"))

        # с согласием: страница конверсии один раз
        b = _enter(s, "b@ads.md")
        _consent(b, ads.GRANTED)
        bad = b.post("/cont/inregistrare", **_form(2, name=""))
        res.ok("ошибка формы с согласием — та же страница, ни Google, ни куки",
               bad.status == 400 and GTM not in bad.body and _conv(b) is None, f"{bad.status}")
        r = b.post("/cont/inregistrare", **_form(2))
        res.check("с согласием — на страницу конверсии", (r.status, r.location), (303, ads.PATH))
        k = _conv(b)
        res.ok("кука конверсии: HttpOnly, только на странице конверсии, срок CONV_TTL",
               k is not None and k.path == ads.PATH and k.has_nonstandard_attr("HttpOnly")
               and k.expires is not None, repr(k))
        stolen = k.value if k else ""
        # чужая кука: вошедший A с кукой B — в кабинет, событие не уходит
        a.jar.set_cookie(http.cookiejar.Cookie(0, ads.CONV_COOKIE, stolen, None, False, k.domain, False, False,
                                               ads.PATH, True, False, None, False, None, None, {}))
        _consent(a, ads.GRANTED)
        r = a.get(ads.PATH)
        res.ok("кука чужой регистрации — в кабинет без события",
               r.status == 303 and r.location == "/cont" and GTM not in r.body, f"{r.status} {r.location}")
        w = b.get(ads.PATH)
        res.ok("страница конверсии: тег AW-18609293874, ровно одно событие, дальше — кабинет с сообщением",
               w.status == 200 and w.body.count(f"gtag/js?id={ads.TAG}") == 1 and _events(w.body) == 1
               and ads.CONVERSION in w.body and '"/cont?msg=registered_issued"' in w.body, w.body[-1500:])
        res.ok("на странице конверсии нет данных клиники и входа",
               all(x not in w.body for x in ("Clinica Ads 2", "b@ads.md", "022123456", "Ion Rusu", "Ieșire")))
        res.ok("кука конверсии погашена первым заходом", _conv(b) is None)
        again = b.get(ads.PATH)
        res.ok("второй заход (обновление, «назад») — в кабинет, без события",
               again.status == 303 and again.location == "/cont" and _events(again.body) == 0,
               f"{again.status} {again.location}")
        home = b.get("/cont")
        res.ok("кабинет после регистрации Google не грузит", home.status == 200 and GTM not in home.body)

        # повторный вход той же клиники с согласием — кабинет, без события
        b2 = _enter(s, "b@ads.md")
        _consent(b2, ads.GRANTED)
        res.ok("повторный вход с согласием — без куки конверсии", _conv(b2) is None)
        r = b2.get(ads.PATH)
        res.check("повторный вход: страница конверсии — в кабинет", (r.status, r.location), (303, "/cont"))

        # отказ: как без выбора
        c = _enter(s, "c@ads.md")
        _consent(c, ads.DENIED)
        r = c.post("/cont/inregistrare", **_form(3))
        res.ok("отказ — сразу в кабинет, без куки конверсии",
               r.status == 303 and r.location == "/cont?msg=registered_issued" and _conv(c) is None,
               f"{r.status} {r.location}")
        res.check("клиники заведены все три", _sql(s, "SELECT count(*) FROM clinics WHERE name LIKE 'Clinica Ads %'")[0][0],
                  3)


def suite_edges(res: Result) -> None:
    """Повтор по IDNO с согласием — не новая клиника; согласие снято до страницы конверсии; ручной пробный."""
    with Server(env={**BANK_ENV, "DP_TRIAL_MODE": "approve"}) as s:
        a = _enter(s, "first@ads.md")
        r = a.post("/cont/inregistrare", **_form(1, idno=IDNO))
        res.check("ручной пробный: заявка без согласия — в кабинет со своим сообщением", (r.status, r.location),
                  (303, "/cont?msg=registered_requested"))
        d = _enter(s, "dup@ads.md")
        _consent(d, ads.GRANTED)
        r = d.post("/cont/inregistrare", **_form(2, idno=IDNO))
        res.ok("повтор по IDNO с согласием — страница кода, без куки конверсии",
               r.status in (200, 409) and GTM not in r.body and _conv(d) is None, f"{r.status}")
        m = _enter(s, "mind@ads.md")
        _consent(m, ads.GRANTED)
        r = m.post("/cont/inregistrare", **_form(3))
        res.check("ручной пробный с согласием — на страницу конверсии", (r.status, r.location), (303, ads.PATH))
        _consent(m, ads.DENIED)
        r = m.get(ads.PATH)
        res.ok("согласие снято до страницы конверсии — в кабинет с сообщением, без события, кука погашена",
               r.status == 303 and r.location == "/cont?msg=registered_requested" and GTM not in r.body
               and _conv(m) is None, f"{r.status} {r.location}")


def suite_policy(res: Result) -> None:
    """Политика § 2 и § 5 называют то, что делает код."""
    flat = " ".join(PRIVACY.read_text(encoding="utf-8").split())
    res.ok("исходники нашлись: политика § 2 и § 5", 'id="cookie"' in flat and "Datele contului clinicii" in flat)
    res.ok("политика § 2: Google Ads за тем же согласием, _gcl_au/_gcl_aw 90 de zile, без remarketing",
           all(x in flat for x in ("Google Ads", 'id="reclama"', "_gcl_au", "_gcl_aw", "90 de zile",
                                   "Nu folosim reclama personalizată (remarketing)")))
    res.ok("политика § 2: выбор — кука dp_consent на домене, 12 luni; localStorage больше не обещан",
           f"<code>{ads.CONSENT_COOKIE}</code>" in flat and ads.CONSENT_DAYS == 365
           and "se ține minte 12 luni" in flat and "(localStorage), fără cookie" not in flat)
    res.ok("политика § 5: страница конверсии, кука dp_conv и её срок, Google — получатель только с согласием",
           f"<code>{ads.CONV_COOKIE}</code>" in flat and f"cel mult {ads.CONV_TTL // 60} minute" in flat
           and "a Google (Google Ads), numai cu acordul dvs." in flat
           and "Paginile contului nu încarcă nimic de la Google, cu o singură excepție" in flat)
