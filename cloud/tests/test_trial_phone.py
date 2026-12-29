"""Телефон клиники в заявке на пробный: программа, /proba, кабинет; переустановка без него и строка в кабинете."""
import re
import sys

from harness import CLOUD, ROOT, Client, Result, Server, load_by_path

sys.path.insert(0, str(CLOUD))
from app import entry_text, trial, views  # noqa: E402
from test_branches import BANK_ENV, _add, _enter, _letters, _sql, _token_of  # noqa: E402

rn = load_by_path("license_renew", ROOT / "bot" / "app" / "core" / "license_renew.py")
IDNO = "1003600012344"
BOX = "clinica@example.md"
FORM = dict(name="Clinica Telefon", idno="", contact_name="Ana", email=BOX, phone="", consent="1")
CABINET = {k: v for k, v in dict(FORM, idno=IDNO).items() if k != "email"}
ASK, BAD = views.TRIAL_MSG[trial.NO_PHONE], views.TRIAL_MSG[trial.BAD_PHONE]
ENV = {"DP_TRIAL_MODE": "auto", "DP_TRIAL_NOTIFY": "oleg@example.md"}
LINE = "data-k='fara-telefon'"


def _count(s: Server) -> int:
    return _sql(s, "SELECT count(*) FROM clinics")[0][0]


def _program(s: Server, **over) -> tuple[str, dict]:
    """Заявка проводом программы (license_renew.request_trial)."""
    return rn.request_trial(s.url + trial.API_PATH, dict(FORM, **over), agent="DentPilot/2.34.2")


def _code(s: Server, to: str) -> str:
    got = [b for t, sub, b, _ in _letters(s) if t == to and "codul de activare" in sub]
    return re.search(r"\b(\d{6})\b", got[-1]).group(1) if got else ""


def suite_rule(res: Result) -> None:
    """Правило номера: молдавский хранится одним видом, номер другой страны — как написан."""
    for raw in ("069123456", "69 12 34 56", "+373 69 123 456", "+37369123456", "00373 69123456", "373 69123456",
                "069.123.456", "+373 (69) 123-456", " 0 69 123456 ", "+373 069123456", "+373 +37369123456",
                "+373 37369123456", "+373 0037369123456", "+373 +373 69123456"):
        res.check(f"молдавский — одним видом: {raw}", trial.phone(raw), ("+37369123456", ""))
    for raw in ("+40 721 234 567", "+49 (30) 123456", "0040 721 234 567", "+380 44 123 4567"):
        res.check(f"другая страна — как написан: {raw}", trial.phone(raw), (raw, ""))
    res.check("номер другой страны вставлен после +373", trial.phone("+373 +40 721 234 567"), ("+40 721 234 567", ""))
    for raw in ("123", "+373 6912345", "+373 06912345", "+373 691234567", "+37312345", "0691234", "06912345", "00000000", "11111111",
                "+373 00000000", "+373 00 000 000", "+373 +40 721", "+069123456", "+40 000 000 000", "+40 721", "40721234567", "nu am",
                "+40 721 234 567 890 123", "022 222 333 / 069 123 456"):
        res.check(f"не номер: {raw}", trial.phone(raw), (raw, trial.BAD_PHONE))
    for raw in ("", None, " ", "+373", "+373 ", "+", "373", "+373 (", "00373", "+373 +373 ", "+373 +"):
        res.check(f"номера нет: {raw!r}", trial.phone(raw), ("", trial.NO_PHONE))
    res.check("хранимый номер через правило проходит без изменений", trial.phone(trial.phone("069123456")[0]),
              ("+37369123456", ""))
    res.ok("слова отказа есть на румынском и русском, программа их не обрежет (300 знаков)",
           all(0 < len(views.TRIAL_MSG[c]) <= 300 and views.cont_text(c, entry_text.RU) == entry_text.MSG_RU[c]
               for c in trial.ASK_PHONE))


def suite_program(res: Result) -> None:
    """Программа: новой клинике без номера — отказ словами, с номером — пробный; знакомой номер не нужен."""
    with Server(env=ENV) as s:
        out, d = _program(s)
        res.check("новая клиника без телефона: отказ словами сервера", (out, d.get("code"), d.get("text")),
                  (rn.REJECTED, trial.NO_PHONE, ASK))
        out, d = _program(s, phone="+373 ")
        res.check("нетронутый префикс — то же, что пусто", (out, d.get("code")), (rn.REJECTED, trial.NO_PHONE))
        out, d = _program(s, phone="123")
        res.check("новая клиника с «123»: отказ словами сервера", (out, d.get("code"), d.get("text")),
                  (rn.REJECTED, trial.BAD_PHONE, BAD))
        res.check("отказ ничего не завёл и писем не послал", (_count(s), len(_letters(s))), (0, 0))
        out, d = _program(s, phone="+40 721 234 567")
        res.ok("повтор с номером другой страны: пробный выдан сразу",
               out == rn.ACCEPTED and d.get("state") == "issued" and len(d.get("token", "")) >= 32, repr((out, d)))
        res.check("номер другой страны хранится, как его написали", _sql(s, "SELECT phone FROM clinics"), [("+40 721 234 567",)])
        res.check("отказанные заявки в счёт лимита идут: ответ не бесплатная проверка, знаком ли ящик",
                  [_program(s, email=f"x{i}@example.md")[1].get("code") for i in range(2)],
                  [trial.NO_PHONE, "limited"])

    with Server(env=ENV) as s:
        admin = Client(s.url).login()
        admin.post("/admin/clinics", name="Clinica Veche", idno=IDNO, contact_name="", email=BOX, phone="", address="")
        cid = _sql(s, "SELECT id FROM clinics")[0][0]
        admin.post(f"/admin/clinics/{cid}/issue", kind="trial")
        res.check("якорь: клиника без телефона заведена админкой", _sql(s, "SELECT phone FROM clinics"), [("",)])
        out, d = _program(s, idno=IDNO, email="alt@example.md")
        res.ok("переустановка по IDNO без телефона: код на почту, а не отказ",
               out == rn.REJECTED and d.get("code") == "duplicate" and d.get("verify_id") and _code(s, BOX), repr(d))
        out, got = rn.verify_code(s.url + trial.VERIFY_PATH, d.get("verify_id", ""), _code(s, BOX))
        res.check("код из письма — токен этой клиники", (out, got.get("token")), (rn.ACCEPTED, _token_of(s, cid)))
        out, d = _program(s, phone="123")
        res.ok("переустановка по ящику с непохожим номером: тоже код",
               out == rn.REJECTED and d.get("code") == "duplicate" and d.get("verify_id"), repr(d))
        out, d = _program(s, phone="+373 ")
        res.ok("переустановка с нетронутым префиксом (форма новой программы): тоже код",
               out == rn.REJECTED and d.get("code") == "duplicate" and d.get("verify_id"), repr(d))
        res.check("клиника одна, телефон никто не вписал", _sql(s, "SELECT phone FROM clinics"), [("",)])


def suite_proba(res: Result) -> None:
    """/proba: без номера — форма с отказом и вписанным; знакомая клиника отвечает так же, как новая."""
    with Server(env=ENV) as s:
        c = Client(s.url)
        page = c.get("/proba").body
        res.ok("форма: телефон обязателен, строка — зачем он",
               re.search(r"<label>Telefon \*</label><input name='phone' type='tel' value='\+373 '[^>]* required ", page)
               and entry_text.W["ro"]["f_phone_hint"] in page, page[-1500:])
        new = c.post("/proba", **dict(FORM, idno=IDNO))
        res.ok("без телефона: 400 со словами, вписанное на месте, клиники нет",
               new.status == 400 and ASK in new.body and "value='Clinica Telefon'" in new.body
               and f"value='{BOX}'" in new.body and _count(s) == 0, f"{new.status} {new.body[-600:]}")
        r = c.post("/proba", **dict(FORM, phone="123"))
        res.ok("«123»: 400, номер остался в поле", r.status == 400 and BAD in r.body and "value='123'" in r.body)
        r = c.post("/proba", **dict(FORM, idno=IDNO, phone="069123456"))
        res.ok("с номером: пробный активен", r.status == 200 and "este activă" in r.body and _count(s) == 1, r.status)
        res.check("номер 0XXXXXXXX лёг как +373XXXXXXXX", _sql(s, "SELECT phone FROM clinics"), [("+37369123456",)])
        again = c.post("/proba", **dict(FORM, idno=IDNO))
        res.check("знакомая клиника без телефона: ответ тот же, что новой", (again.status, again.body == new.body),
                  (400, True))


def suite_cabinet(res: Result) -> None:
    """Регистрация в кабинете: без номера — отказ RO и RU, запись не привязана; знакомый IDNO — код."""
    with Server(env=ENV) as s:
        c = _enter(s, "director@example.md")
        for lang in entry_text.LANGS:
            page = c.get(f"/cont/inregistrare?lang={lang}").body
            res.ok(f"форма ({lang}): поле обязательно и открывается с +373, строка — зачем номер",
                   re.search(r"<input name='phone' type='tel' value='\+373 '[^>]* required ", page)
                   and entry_text.W[lang]["f_phone"].endswith("*") and entry_text.W[lang]["f_phone_hint"] in page)
            r = c.post("/cont/inregistrare", **CABINET, lang=lang)
            res.ok(f"без телефона ({lang}): 400 со словами, вписанное на месте",
                   r.status == 400 and views.cont_text(trial.NO_PHONE, lang) in r.body
                   and "value='Clinica Telefon'" in r.body and f"value='{IDNO}'" in r.body, f"{r.status}")
        res.check("отказ клинику не завёл и запись не привязал",
                  (_count(s), _sql(s, "SELECT clinic_id FROM accounts")[0][0] or ""), (0, ""))
        r = c.post("/cont/inregistrare", **dict(CABINET, phone="069123456"))
        res.ok("с номером: клиника заведена", r.status == 303 and "registered_issued" in r.location and _count(s) == 1,
               f"{r.status} {r.location}")
        r = _enter(s, "alt@example.md").post("/cont/inregistrare", **CABINET)
        res.ok("знакомый IDNO без телефона: страница кода", r.status == 200 and "name='verify_id'" in r.body, r.status)


def suite_offer(res: Result) -> None:
    """Кабинет клиники без номера: строка со ссылкой на реквизиты; ничего не закрыто, записали — строки нет."""
    with Server(env={**BANK_ENV, **ENV}) as s:
        c = _enter(s, BOX)
        c.post("/cont/inregistrare", **dict(CABINET, phone="069123456"))
        cid = _sql(s, "SELECT id FROM clinics")[0][0]
        n = len(_letters(s))
        res.ok("телефон есть — строки нет", LINE not in c.get("/cont").body)
        data = dict(name="Clinica Telefon", idno=IDNO, contact_name="Ana", address="str. Test 1")
        r = c.post("/cont/date", **data, phone="")
        res.check("реквизиты сохраняются и без телефона", (r.location, _sql(s, "SELECT phone, address FROM clinics")),
                  ("/cont?msg=saved", [("", "str. Test 1")]))
        page = c.get("/cont").body
        res.ok("телефона нет — одна строка, ссылка на реквизиты, вкладки и скачивание на месте",
               page.count(LINE) == 1 and "<a href='#clinica'>Adăugați telefonul</a>" in page
               and "data-pane='clinica'" in page and "href='/descarca'" in page, page[:400])
        res.ok("пустое поле реквизитов открывается с +373", "<input name='phone' type='tel' value='+373 '" in page)
        r = c.post("/cont/date", **data, phone="+373 ")
        res.check("нетронутый префикс в реквизитах — пусто, без ошибки", (r.location, _sql(s, "SELECT phone FROM clinics")),
                  ("/cont?msg=saved", [("",)]))
        for old in ("022 11-22-33", "069123456 / 022111222"):
            _sql(s, "UPDATE clinics SET phone=?", old)
            c.post("/cont/date", **dict(data, address="str. Test 2"), phone=old)
            res.check(f"прежний номер сохранением не переписан: {old}", _sql(s, "SELECT phone, address FROM clinics"),
                      [(old, "str. Test 2")])
        _sql(s, "UPDATE clinics SET phone=''")
        res.ok("«Adaugă clinică»: поле открывается с +373, не обязательно",
               re.search(r"<input name='phone' type='tel' value='\+373 '[^>]*>", c.get(f"/cont/clinica-noua?c={cid}").body)
               and " required" not in re.search(r"<input name='phone'[^>]*>", c.get(f"/cont/clinica-noua?c={cid}").body).group(0))
        r, code = _add(c, cid, phone="+373 ")
        res.ok("«Adaugă clinică» без телефона — как раньше: клиника заведена, код показан",
               r.status == 200 and len(code) == 7 and _count(s) == 2, f"{r.status} {code}")
        c.post(f"/cont/date?c={cid}", **data, phone="022 22 33 44")
        res.check("новый номер реквизитов — одним видом, у филиала пусто",
                  _sql(s, "SELECT phone FROM clinics ORDER BY rowid"), [("+37322223344",), ("",)])
        res.ok("номер записан — строки нет", LINE not in c.get(f"/cont?c={cid}").body)
        res.ok("писем про телефон нет", not any("telefonul" in sub.lower() for _t, sub, _b, _a in _letters(s)[n:]))


SUITES = [("Телефон в заявке: правило номера", suite_rule),
          ("Телефон в заявке: программа — отказ, повтор, переустановка без него", suite_program),
          ("Телефон в заявке: /proba — отказ и один ответ знакомой и новой", suite_proba),
          ("Телефон в заявке: регистрация в кабинете RO и RU", suite_cabinet),
          ("Телефон в заявке: кабинет без номера — строка, ничего не закрыто", suite_offer)]
