"""Стена активации, страница `/admin/license`, баннер и `/api/license` (L5).

Всё на живом сервере с ключом из окружения: без ключа выдачи лицензия не
применяется вовсе (`license.applies()`), и это тоже проверяется — так живут
песочница и все прочие наборы прогона. Льготное состояние подписывается
прямо здесь тем же генератором, что собрал фикстуры: фиксированных дат для
«срок прошёл, льгота идёт» в фикстурах нет и быть не может.
"""
import importlib.util
import json
import pathlib
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone

from harness import ROOT, Client, Result, Server, _rmtree_settled, shell_model, shell_signal

FIX = ROOT / "tests" / "fixtures" / "license"
KEY_ENV = {"DENTART_LICENSE_KEYS": str(FIX / "test-key.json")}
NO_KEY_ENV = {"DENTART_LICENSE_KEYS": ""}


def _load(name: str, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


gen = _load("license_fixtures", ROOT / "scripts" / "license_fixtures.py")


def _api(c: Client) -> dict:
    r = c.get("/api/license")
    return json.loads(r.body).get("data", {}) if r.status == 200 else {"status": r.status}


def _grace_file(days_ago: int = 3, grace_days: int = 14, base: str = "valid") -> str:
    """Срок прошёл `days_ago` дней назад, льгота ещё идёт — подписано тестовым ключом."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    claim = dict(gen.CLAIMS[base], seq=4,
                 issued_at=(now - timedelta(days=40)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 valid_until=(now - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 grace_until=(now - timedelta(days=days_ago) + timedelta(days=grace_days))
                 .strftime("%Y-%m-%dT%H:%M:%SZ"))
    payload = gen.claim_bytes(claim)
    return gen.envelope(payload, gen.sign(payload, gen.load_key()))


def suite_wall(res: Result) -> None:
    """Пустая картотека без файла: стена, импорт, четыре отказа импорта."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_wall_"))
    try:
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url)
            r = c.get("/admin")
            res.ok("без входа: стена не мешает дойти до входа",
                   r.status == 303 and r.location.startswith(("/admin/license", "/admin/login")),
                   f"{r.status} {r.location!r}")
            res.check("экран входа открыт за стеной", c.get("/admin/login").status, 200)
            c.login()
            r = c.get("/admin")
            res.ok("журнал ведёт на активацию", r.status == 303 and r.location == "/admin/license",
                   f"{r.status} {r.location!r}")
            r = c.get("/admin/patients")
            res.ok("любой адрес журнала ведёт на активацию",
                   r.status == 303 and r.location == "/admin/license", f"{r.status} {r.location!r}")
            page = c.get("/admin/license")
            res.check("страница активации открывается", page.status, 200)
            res.ok("страница: заголовок, контакты, заявка директору — без формы файла (02.10)",
                   "Activarea programului" in page.body and "contact@dentpilot.md" in page.body
                   and "+373 60 508 048" in page.body and 'name="file"' not in page.body
                   and "action='/admin/license/request'" in page.body
                   and "@font-face{" in page.body and "__FONTS__" not in page.body,
                   page.body[:200])
            res.ok("страница: галочка условий — обязательная, со ссылкой на termeni.html",
                   "name='terms'" in page.body and "required" in page.body
                   and "https://dentpilot.md/termeni.html" in page.body, page.body[-600:])
            res.ok("за стеной ссылки «назад в журнал» нет", "Înapoi la registru" not in page.body)
            # 09.11: двойной клик по кнопке заявки ушёл двумя запросами — у клиники два кода.
            # Страница проверяется ответом, поэтому сторож — сам обработчик в разметке:
            # второй submit гасится, кнопки disabled до ответа, pageshow (возврат назад) их открывает
            body = page.body
            script = body[body.rfind("<script>"):body.rfind("</script>")]
            res.ok("страница: одна отправка формы — submit гасит повтор, disabled, pageshow снимает",
                   "addEventListener('submit'" in script and "e.preventDefault()" in script
                   and "disabled = true" in script and "addEventListener('pageshow', unlock)" in script
                   and "disabled = false" in script and "button:disabled" in body
                   and body.rfind("<script>") > body.rfind("</form>"), script[:300])
            r = c.post_json("/api/patients", {})
            res.ok("за стеной запись отказывает кодом license_missing",
                   r.status == 423 and json.loads(r.body).get("code") == "license_missing",
                   f"{r.status} {r.body[:120]}")
            # живая пишущая форма (её шлёт React); формы старых страниц сняты 12.10
            r = c.post("/admin/relink", old_name="Dr. X", dk="d1")
            res.ok("за стеной форма ведёт на активацию с кодом",
                   r.status == 303 and r.location == "/admin/license?msg=license_missing",
                   f"{r.status} {r.location!r}")
            a = _api(c)
            res.ok("/api/license: missing, стена", a.get("state") == "missing" and a.get("wall") is True
                   and a.get("applies") is True, repr(a))

            # отказы импорта — каждый своим кодом, файл не появляется
            for name, want in (("bad-sig", "license_bad_signature"),
                               ("unknown-kid", "license_key_unknown"),
                               ("tampered", "license_bad_signature")):
                r = c.post_file("/admin/license", "file", "license.json",
                                (FIX / f"{name}.json").read_bytes(), mime="application/json",
                                terms="1")
                res.ok(f"импорт {name}: {want}",
                       r.status == 303 and r.location == f"/admin/license?msg={want}",
                       f"{r.status} {r.location!r}")
            r = c.post("/admin/license", text="{ not a licence", terms="1")
            res.ok("импорт мусора текстом: license_malformed",
                   r.status == 303 and r.location == "/admin/license?msg=license_malformed",
                   f"{r.status} {r.location!r}")
            res.ok("после отказов файла на диске нет", not (d / "license.json").exists())
            page = c.get("/admin/license?msg=license_bad_signature").body
            res.ok("страница показывает причину отказа", "Semnătura fișierului" in page)

            # годный файл без галочки условий: договор не принят — файла нет
            r = c.post_file("/admin/license", "file", "license.json",
                            (FIX / "valid.json").read_bytes(), mime="application/json")
            res.ok("импорт без галочки условий: license_terms",
                   r.status == 303 and r.location == "/admin/license?msg=license_terms",
                   f"{r.status} {r.location!r}")
            res.ok("без галочки файла на диске нет", not (d / "license.json").exists())
            res.ok("страница называет причину: галочка условий",
                   "Bifați acceptarea Termenilor" in c.get("/admin/license?msg=license_terms").body)

            # импорт годного: файл на диске, стена снята, состояние active
            r = c.post_file("/admin/license", "file", "license.json",
                            (FIX / "valid.json").read_bytes(), mime="application/json", terms="1")
            res.ok("импорт valid: 303 в журнал с license_ok",
                   r.status == 303 and r.location == "/admin?msg=license_ok", f"{r.status} {r.location!r}")
            res.ok("файл записан рядом с clinic.json", (d / "license.json").exists())
            res.check("память: принят seq 3",
                      json.loads((d / "license.state").read_text(encoding="utf-8")).get("accepted_seq"), 3)
            res.check("журнал открыт", c.get("/admin").status, 200)
            a = _api(c)
            res.ok("/api/license: active, seq 3, до 2099",
                   a.get("state") == "active" and a.get("seq") == 3
                   and a.get("valid_until") == "2099-01-01T00:00:00Z", repr(a))
            page = c.get("/admin/license").body
            res.ok("страница при active: абонемент активен, ссылка назад",
                   "Abonamentul este activ" in page and "Înapoi la registru" in page)
            r = c.post_file("/admin/license", "file", "license.json",
                            (FIX / "expired.json").read_bytes(), mime="application/json", terms="1")
            res.ok("импорт файла старее принятого: license_older",
                   r.status == 303 and r.location == "/admin/license?msg=license_older",
                   f"{r.status} {r.location!r}")
            res.ok("файл на диске остался прежним",
                   json.loads((d / "license.json").read_text(encoding="utf-8"))["sig"]
                   == json.loads((FIX / "valid.json").read_text(encoding="utf-8"))["sig"])
        con = sqlite3.connect(d / "dental.db")
        try:
            rows = con.execute("SELECT text, actor FROM activity WHERE kind = 'license'").fetchall()
        finally:
            con.close()
        res.ok("летопись клиники: «Licența a fost activată … (fișier 3)»",
               any("Licența a fost activată" in r[0] and "(fișier 3)" in r[0] for r in rows), repr(rows))
        # Принятие договора — строкой летописи: версия условий и ИМЯ вошедшего
        # (у директора харнесса имени нет — вместо него подпись роли), не «sistem»
        res.ok("летопись: условия приняты — версия и кто",
               any("acceptați Termenii și condițiile din" in t and a == "Director" for t, a in rows),
               repr(rows))
    finally:
        _rmtree_settled(d)


def suite_banner(res: Result) -> None:
    """Баннер: льгота, режим чтения, отсутствие при active; /api/license."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_banner_"))
    try:
        (d / "license.json").write_text(_grace_file(), encoding="utf-8")
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url).login()
            page = c.get("/admin")
            res.check("льгота: журнал открыт", page.status, 200)
            sig = shell_signal(page.body, "license")
            res.ok("льгота: баннер warn со ссылкой на лицензию",
                   sig["shown"] and "Abonamentul a expirat la" in sig["html"]
                   and "banner warn" in sig["html"] and "href='/admin/license'" in sig["html"],
                   "баннера нет")
            res.ok("льгота: запись работает", c.post_json("/api/patients", {}).status != 423)
            a = _api(c)
            res.ok("/api/license: grace, seq 4", a.get("state") == "grace" and a.get("seq") == 4, repr(a))
            page = c.get("/admin/license").body
            res.ok("страница при льготе: срок и дата режима чтения",
                   "Abonamentul a expirat" in page and "regim de citire" in page)
        # файл подменён на более старый (seq 2 < принятого 4), память стёрта —
        # зеркало в базе помнит принятый: состояние по его датам, с кодом
        shutil.copy(FIX / "expired.json", d / "license.json")
        (d / "license.state").unlink()
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url).login()
            sig = shell_signal(c.get("/admin").body, "license")["html"]
            res.ok("файл старее принятого: льгота по памяти, баннер о лицензии (без слова «fișier» — 02.10)",
                   "banner warn" in sig and "Licența" in sig and "fișier" not in sig,
                   "баннера нет")
            a = _api(c)
            res.ok("/api/license: grace с кодом license_older",
                   a.get("state") == "grace" and a.get("code") == "license_older", repr(a))
    finally:
        _rmtree_settled(d)

    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_banner2_"))
    try:
        shutil.copy(FIX / "expired.json", d / "license.json")
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url).login()
            sig = shell_signal(c.get("/admin").body, "license")["html"]
            res.ok("режим чтения: баннер err всем", "banner err" in sig and "regim de citire" in sig)
            res.ok("режим чтения: страница без стены", c.get("/admin/license").status == 200)
        shutil.copy(FIX / "valid.json", d / "license.json")
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url).login()
            sig = shell_signal(c.get("/admin").body, "license")["html"]
            res.ok("active: баннера лицензии нет",
                   "Abonamentul" not in sig and "regim de citire" not in sig and "Licența" not in sig, sig[-600:])
            # условия (29.10): файл есть, а принятой версии — ни квитанции, ни слова сервера:
            # клиника, активированная до акта, — баннер «s-au actualizat» в том же сигнале
            res.ok("active без квитанций: в сигнале только баннер условий", "s-au actualizat" in sig, sig[-600:])
            # «Despre DentPilot» окна Tauri (Т7) — та же дата, что «Valabil până
            # la» страницы лицензии: срок ФАЙЛА, в поясе клиники
            res.check("active: срок файла в модели оболочки (Despre)",
                      shell_model(c.get("/admin").body)["about"]["license_until"], "01.01.2099")
            res.check("/api/license без входа: 401", Client(s.url).get("/api/license").status, 401)
    finally:
        _rmtree_settled(d)


def suite_trial_words(res: Result) -> None:
    """Пробный: баннер, страница и отказ записи говорят «perioada de probă», как письма и кабинет облака."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_trial_words_"))
    try:
        (d / "license.json").write_text(_grace_file(1, 3, base="trial"), encoding="utf-8")
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url).login()
            sig = shell_signal(c.get("/admin").body, "license")
            res.ok("пробный, льгота: баннер «Perioada de probă a expirat», не «Abonamentul»",
                   sig["shown"] and "Perioada de probă a expirat la" in sig["html"]
                   and "Abonamentul" not in sig["html"] and "banner warn" in sig["html"], sig["html"][-600:])
            page = c.get("/admin/license").body
            res.ok("пробный, льгота: заголовок и текст страницы — «Perioada de probă a expirat»",
                   page.count("Perioada de probă a expirat") >= 2 and "Abonamentul a expirat" not in page)
    finally:
        _rmtree_settled(d)
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_trial_ro_"))
    try:
        shutil.copy(FIX / "trial.json", d / "license.json")
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url).login()
            a = _api(c)
            res.check("пробный после льготы: readonly", a.get("state"), "readonly")
            sig = shell_signal(c.get("/admin").body, "license")["html"]
            res.ok("пробный, чтение: баннер «perioada de probă a expirat»",
                   "banner err" in sig and "regim de citire: perioada de probă a expirat la" in sig
                   and "abonamentul a expirat" not in sig, sig[-600:])
            page = c.get("/admin/license").body
            res.ok("пробный, чтение: страница — «perioada pentru abonare s-a încheiat», план словами, не «trial»",
                   "Perioada de probă a expirat la" in page and "perioada pentru abonare s-a încheiat" in page
                   and "perioada de plată" not in page
                   and "<dt>Tip licență</dt><dd>perioadă de probă</dd>" in page and "<dd>trial</dd>" not in page
                   and "<dt>Abonament</dt>" not in page)
            r = c.post_json("/api/patients", {})
            body = json.loads(r.body) if r.status == 423 else {}
            res.ok("пробный, чтение: запись — 423 license_readonly_trial словами пробного",
                   body.get("code") == "license_readonly_trial"
                   and "perioada de probă a expirat" in body.get("text", "")
                   and "Datele se pot consulta, tipări și exporta" in body.get("text", ""), f"{r.status} {r.body[:300]}")
    finally:
        _rmtree_settled(d)
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_paid_words_"))
    try:
        shutil.copy(FIX / "expired.json", d / "license.json")
        with Server(dir_=d, env=KEY_ENV) as s:
            c = Client(s.url).login()
            sig = shell_signal(c.get("/admin").body, "license")["html"]
            page = c.get("/admin/license").body
            r = c.post_json("/api/patients", {})
            res.ok("абонемент, чтение: прежние слова — баннер, страница, отказ license_readonly",
                   "regim de citire: abonamentul a expirat la" in sig and "perioada de plată s-a încheiat" in page
                   and "<dt>Abonament</dt>" in page and r.status == 423 and json.loads(r.body).get("code") == "license_readonly"
                   and "probă" not in sig, sig[-400:])
    finally:
        _rmtree_settled(d)


def suite_no_keys(res: Result) -> None:
    """Без ключа выдачи лицензия не применяется: ни стены, ни баннера, ни отказов."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="dp_nokey_"))
    try:
        with Server(dir_=d, env=NO_KEY_ENV) as s:
            c = Client(s.url).login()
            res.check("без ключей: журнал открыт", c.get("/admin").status, 200)
            res.ok("без ключей: запись не отказывает лицензией",
                   c.post_json("/api/patients", {}).status != 423)
            res.check("/api/license: applies false", _api(c), {"applies": False})
            page = c.get("/admin/license").body
            res.ok("страница без ключей объясняет, что проверки нет",
                   "nu verifică licența" in page, page[:200])
            res.ok("без ключей баннера нет",
                   not shell_signal(c.get("/admin").body, "license")["shown"])
            res.check("без ключей срока в «Despre» нет",
                      shell_model(c.get("/admin").body)["about"]["license_until"], "")
    finally:
        _rmtree_settled(d)
