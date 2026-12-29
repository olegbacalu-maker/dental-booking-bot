"""Ответ пациента ссылкой из SMS (Premium): коды, страница, забор ответов, право sms_link, подарки Premium; код
свободного места `offer` и стоп-кран поставщика.

Без сервера: шаги схемы 25–26 (состав колонок — ни телефона, ни имени пациента, ни времени его визита; повтор шагов),
алфавит кода, поля /v1/link/new, право sms_link от множества Premium, мета-теги страницы (одни на все состояния вида,
без клиники), кто какой ответ принимает, день недели места словами, GET страницы ничего не пишет (разбор `ast`).
Через живой сервер: /v1/link/new · inbox · close · result с отказами, страница обоих видов RO/RU с подписью формы и
Origin, `stop` окончателен, перебор с адреса и роботы превью, уборка задачей, стоп-кран (общий и клиники) — только
код и SMS места, 80 SMS один раз при первой оплате Premium, имя отправителя без оплаты года только при Premium на год.
"""
import ast
import json
import re
import sqlite3
import struct
import subprocess
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone

from harness import CLOUD, ROOT, Client, Result, Server, cid_from, load_by_path

sys.path.insert(0, str(CLOUD))
from app import config, db, license, logmask, mail, plink, plink_page, sms, tiers  # noqa: E402
from test_account import BANK_ENV, _letters, _sql  # noqa: E402
from test_paylink import HDR, _link, _token  # noqa: E402
from test_sms import FakeSmsMd, Program  # noqa: E402

UTC = timezone.utc
P, PR = tiers.PLUS, tiers.PREMIUM
SMS_ENV = {"DP_SMSMD_TOKEN": "test-token", "DP_SMSMD_BASE_URL": "http://127.0.0.1:9", "DP_SMS_OFFERED": "1",
           "DP_SMS_PACKS": "100:50", "DP_SMS_NAME_PRICE": "90", "DP_LINK_HOST": "v.test.md"}
BOT = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
HUMAN = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/131 Mobile Safari/537.36"
# слова, которых не должно быть в названиях колонок таблиц ссылок: данные пациента и визита
PATIENT_WORDS = ("phone", "tel", "name", "text", "patient", "appt", "visit", "doctor", "start", "slot", "idnp")
# одно названное исключение: начало СВОБОДНОГО места (расписание клиники, без имён), не время записи пациента;
# второе слово из списка краснеет
SLOT_COLUMN = "slot_at"


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _sub(tier: str = PR, plan: str = "standard", gdoc_until: datetime | None = None) -> dict:
    return {"plan": plan, "tier": tier, "price": 0, "grace_days": 14, "valid_until": None, "sms_until": None,
            "gdoc_until": gdoc_until.strftime(db.TS) if gdoc_until else None}


def _row(state: str = plink.OPEN, lang: str = "ro", answered: str | None = None, kind: str = plink.CONFIRM,
         slot: str | None = None) -> dict:
    return {"code": "K7Q2MX", "lang": lang, "state": state, "label": "Clinica Zâmbet Dent", "phone": "+373 79 123 456",
            "answered_at": answered, "until": slot or "2099-01-01T08:00:00Z", "kind": kind, "slot_at": slot}


def _head(page: str) -> str:
    """Мета-теги страницы: от <head> до стилей (язык тела — в <html lang>, он от переключателя)."""
    return page.split("<head>", 1)[1].split("<style>", 1)[0]


def suite_schema(res: Result) -> None:
    """В таблицах ссылок — только код, ответ, время ответа, подпись и телефон клиники."""
    con = sqlite3.connect(":memory:")
    try:
        con.execute("CREATE TABLE schema_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        for step in range(1, db.SCHEMA_VERSION + 1):
            db.apply_step(con, step)
        try:
            db.apply_step(con, 25)
            again = ""
        except sqlite3.OperationalError as e:
            again = str(e)
        res.ok("шаг 25: повтор шага без ошибки", db.SCHEMA_VERSION >= 25 and not again, again)
        try:
            db.apply_step(con, 26)
            again26 = ""
        except sqlite3.OperationalError as e:
            again26 = str(e)
        res.ok("шаг 26: повтор шага без ошибки", db.SCHEMA_VERSION >= 26 and not again26, again26)
        accs = {r[1] for r in con.execute("PRAGMA table_info(sms_accounts)")}
        stops = [r[1] for r in con.execute("PRAGMA table_info(offer_stops)")]
        res.ok("стоп-кран: две колонки у счёта SMS клиники, общий — своя таблица (что и с какого времени)",
               {"offer_sms_off", "offer_auto_off"} <= accs and stops == ["which", "at"], (sorted(accs), stops))
        links = [r[1] for r in con.execute("PRAGMA table_info(links)")]
        clinics = [r[1] for r in con.execute("PRAGMA table_info(link_clinics)")]
        res.check("links: состав колонок перечислен — код, клиника, вид, язык, ответ, перемена, граница, время",
                  links, list(plink.LINK_COLUMNS))
        res.check("link_clinics: подпись и телефон клиники, счётчик перемен — и только", clinics, list(plink.CLINIC_COLUMNS))
        bad = [c for c in links if c != SLOT_COLUMN and any(w in c for w in PATIENT_WORDS)]
        res.check("links: ни телефона, ни имени, ни текста, ни времени визита", bad, [])
        res.ok("links: начало свободного места — одной колонкой slot_at, в составе перечислен",
               SLOT_COLUMN in links and SLOT_COLUMN in plink.LINK_COLUMNS)
        res.ok("subscriptions.name_free_until — конец годового Premium (подарок имени)",
               "name_free_until" in {r[1] for r in con.execute("PRAGMA table_info(subscriptions)")})
        fks = {t: {r[2] for r in con.execute(f"PRAGMA foreign_key_list({t})")} for t in ("links", "link_clinics")}
        res.check("обе таблицы ссылаются только на clinics", fks, {"links": {"clinics"}, "link_clinics": {"clinics"}})
    finally:
        con.close()


def suite_rules(res: Result) -> None:
    now = _now()
    end = now + timedelta(days=40)
    res.check("алфавит кода: 32 знака без I O 0 1", (len(plink.ALPHABET), set("IO01") & set(plink.ALPHABET)), (32, set()))
    res.ok("CODE_RE: 6 знаков алфавита, строчные — после norm",
           bool(plink.CODE_RE.match("K7Q2MX")) and not plink.CODE_RE.match("K7Q2M0") and not plink.CODE_RE.match("K7Q2M")
           and bool(plink.CODE_RE.match(plink.norm(" k7q2mx "))))
    res.check("право: LINK_TIERS — только Premium", sorted(tiers.LINK_TIERS), [PR])
    lu = (lambda x: tiers.link_until(x, end, now))
    res.check("sms_link: Premium — до конца файла; Plus, пробный — нет; ушедшая с Premium — до gdoc_until, не дальше",
              [lu(_sub(PR)), lu(_sub(P)), lu(_sub(PR, "trial")), lu(None), lu(_sub(P, gdoc_until=now + timedelta(days=3))),
               lu(_sub(P, gdoc_until=end + timedelta(days=9))), lu(_sub(P, gdoc_until=now - timedelta(seconds=1)))],
              [end, None, None, None, now + timedelta(days=3), end, None])
    ts = end.strftime(db.TS)
    res.check("права файла Premium: gcal, gcal_doctor и sms_link одной датой; у Plus sms_link нет",
              [license.features(_sub(PR), end, now), license.features(_sub(P), end, now)],
              [{"gcal": ts, "gcal_doctor": ts, "sms_link": ts}, {"gcal": ts}])
    res.check("слова прав: три права по порядку", license.rights({"gcal": "A", "gcal_doctor": "B", "sms_link": "C"}),
              "gcal до A, gcal_doctor до B, sms_link до C")
    until = (now + timedelta(days=1)).strftime(db.TS)
    ok = {"kind": "confirm", "until": until, "langs": ["ro", "ru"], "label": " Clinica  Zambet ", "phone": "022 123 456"}
    f = plink.clean_new(ok, now)
    res.ok("поля /v1/link/new: годные — подпись без лишних пробелов, языки по порядку",
           f is not None and f["label"] == "Clinica Zambet" and f["langs"] == ["ro", "ru"], repr(f))
    bad = [{**ok, "kind": "visit"}, {**ok, "until": now.strftime(db.TS)}, {**ok, "until": "2026-11-28 07:00"},
           {**ok, "until": (now + plink.UNTIL_MAX + timedelta(hours=1)).strftime(db.TS)}, {**ok, "langs": []},
           {**ok, "langs": ["de"]}, {**ok, "langs": ["ro"] * (plink.BATCH_MAX + 1)}, {**ok, "label": "  "},
           {**ok, "phone": "<script>"}, {**ok, "phone": 22}]
    res.check("поля /v1/link/new: чужой вид, граница в прошлом или далеко, языки, подпись, телефон — link_bad",
              [plink.clean_new(b, now) for b in bad], [None] * len(bad))
    res.check("закрытие: только список кодов алфавита, не больше CLOSE_MAX",
              [plink.clean_codes(["k7q2mx"]), plink.clean_codes(["K7Q2M0"]), plink.clean_codes("K7Q2MX"),
               plink.clean_codes(["K7Q2MX"] * (plink.CLOSE_MAX + 1))], [["K7Q2MX"], None, None, None])
    # мета-теги: одни на все состояния живого кода, язык — кода, без клиники; у мёртвой страницы og:* нет
    rows = [_row(), _row(plink.YES, answered="2026-11-27T08:04:00Z"), _row(plink.NO, answered="2026-11-27T08:04:00Z"),
            _row(plink.CLOSED)]
    heads = {_head(plink_page.render(r, lang, now, just)) for r in rows for lang in ("ro", "ru") for just in (False, True)}
    res.check("мета-теги одни на все состояния и оба языка страницы (язык — кода)", len(heads), 1)
    head = heads.pop()
    res.ok("мета-теги V1 (w2-look § 4): заголовок, описание, картинка, locale, noindex; без og:url и og:site_name",
           "<title>Confirmați programarea</title>" in head
           and "content='Apăsați pentru a răspunde: Vin sau Nu pot veni'" in head
           and f"content='https://{config.LINK_HOST}/og/confirm.png'" in head and "og:locale' content='ro_RO'" in head
           and "noindex, nofollow" in head and "og:url" not in head and "og:site_name" not in head, head)
    res.ok("мета-теги: ни клиники, ни кода, ни телефона", all(x not in head for x in ("Zâmbet", "Clinica", "K7Q2MX", "123")))
    ru = _head(plink_page.render(_row(lang="ru"), "ro", now))
    res.ok("код русского пациента: «Подтвердите запись», ru_RU", "<title>Подтвердите запись</title>" in ru
           and "ru_RU" in ru and "Нажмите, чтобы ответить: приду или не смогу прийти" in ru, ru)
    dead = plink_page.dead("ro")
    res.ok("безликая страница: без og:*, без клиники", "og:" not in dead and "Zâmbet" not in dead
           and "Linkul nu mai este valabil" in dead and "<title>Programare</title>" in dead)
    res.ok("безликая страница — общая фраза обоих видов кода: «истёк или неполная», без «визит прошёл»",
           "Linkul a expirat sau nu este complet. Pentru întrebări, sunați la clinica dvs." in dead
           and "Срок ссылки истёк или ссылка неполная. Если есть вопросы, позвоните в свою клинику." in plink_page.dead("ru")
           and "Programarea a trecut" not in dead and "Приём уже прошёл" not in plink_page.dead("ru"))
    yes = plink_page.render(_row(plink.YES, answered="2026-11-27T08:04:00Z"), "ro", now, just=True)
    res.ok("«Vin»: анимация CSS, при «уменьшить движение» — готовой; без JavaScript",
           "class='anim'" in yes and "prefers-reduced-motion:reduce" in yes and "<script" not in yes.lower()
           and "Mulțumim! Vă așteptăm." in yes)
    again = plink_page.render(_row(plink.NO, answered="2026-11-27T08:04:00Z"), "ru", now)
    res.ok("«уже не придёт» по-русски: время ответа по Кишинёву, звонок клинике tel:, «Всё-таки приду»",
           "Вы сообщили, что не придёте" in again and "Ваш ответ: Не смогу прийти · 27.11, 10:04" in again
           and "href='tel:+37379123456'" in again and "Всё-таки приду" in again, again[-1500:])
    res.ok("подпись формы: эти и прошлые сутки — да, позавчера и чужой код — нет",
           plink_page.mark_ok("K7Q2MX", plink_page.mark("K7Q2MX", now - timedelta(days=1)), now)
           and not plink_page.mark_ok("K7Q2MX", plink_page.mark("K7Q2MX", now - timedelta(days=2)), now)
           and not plink_page.mark_ok("K7Q2MX", plink_page.mark("ABCDEF", now), now)
           and not plink_page.mark_ok("K7Q2MX", "", now))
    res.ok("роботы превью узнаются по User-Agent", plink_page.is_bot(BOT) and plink_page.is_bot("WhatsApp/2.23")
           and plink_page.is_bot("facebookexternalhit/1.1") and not plink_page.is_bot(HUMAN))
    # подарки Premium без сервера
    free = now + timedelta(days=100)
    acc = {"sender_live": "Zambet", "sender_until": None, "sender_prepaid": 0, "sender_state": sms.S_ACTIVE}
    res.check("имя при годовом Premium: от своего имени без оплаты года; после — от общего",
              [sms.sender_now(acc, now, free), sms.sender_now(acc, now, None), sms.sender_now(acc, now, now)],
              ["Zambet", config.SMS_COMMON, config.SMS_COMMON])
    res.check("год имени: годовой Premium — free, иначе прежние состояния",
              [sms.name_year(acc, now, free), sms.name_year(acc, now), sms.name_year(None, now, free)],
              [sms.Y_FREE, sms.Y_UNPAID, sms.Y_FREE])
    res.check("подарок 80 — константа рядом с пробными 30", (config.SMS_PREMIUM_UNITS, config.SMS_TRIAL_UNITS), (80, 30))
    s1, b1 = mail.sms_name_year_letter("free_soon", "Clinica T", "Zambet", free.strftime(db.TS))
    _, b2 = mail.sms_name_year_letter("free_over", "Clinica T", "Zambet", free.strftime(db.TS))
    res.ok("письма о конце годового Premium: имя включено до даты / больше не включено, путь оплаты года",
           f"inclus în Premium anual până la {mail.ro_date(free.strftime(db.TS))}" in s1
           and "plătiți din nou DentPilot Premium pe un an" in b1 and "nu mai este inclus" in b2
           and all("Numele expeditorului (până la 11 caractere)" in b or "numele expeditorului (până la 11 caractere)" in b
                   for b in (b1, b2))
           and "Setări › SMS" in b1 and "Setări › SMS" in b2, b1 + b2)


# дни недели места словами — свой список прогона, не страницы: сторож видит подмену дня
DAYS_RO = ("luni", "marți", "miercuri", "joi", "vineri", "sâmbătă", "duminică")


def _slot_ro(slot: str) -> str:
    at = sms.local(db.parse_ts(slot))
    return f"{DAYS_RO[at.weekday()]}, {at:%d.%m}, ora {at:%H:%M}"


def suite_offer_rules(res: Result) -> None:
    """Код места без сервера: поля /v1/link/new, кто какой ответ принимает, день и час места словами, мета-теги
    одни на все семь состояний вида, слова состояний RO/RU."""
    now = _now()
    slot = (now + timedelta(hours=5)).replace(second=0).strftime(db.TS)
    early = (now + timedelta(hours=4)).replace(second=0).strftime(db.TS)
    ok = {"kind": "offer", "until": slot, "slot": slot, "langs": ["ro", "ro", "ru"], "label": "Clinica Zambet",
          "phone": "022 123 456"}
    f = plink.clean_new(ok, now)
    res.ok("поля кода места: вид offer, начало места, граница ответа, языки по порядку",
           f is not None and f["kind"] == plink.OFFER and f["slot"] == db.parse_ts(slot) and f["until"] == f["slot"]
           and f["langs"] == ["ro", "ro", "ru"], repr(f))
    res.ok("граница ответа раньше места — можно (until ≤ slot)", plink.clean_new({**ok, "until": early}, now) is not None)
    no_slot = {k: v for k, v in ok.items() if k != "slot"}
    bad = [no_slot, {**ok, "until": slot, "slot": early}, {**ok, "slot": "mâine"}, {**ok, "slot": 5},
           {**ok, "slot": "2026-12-04 12:00"}, {**ok, "until": now.strftime(db.TS), "slot": now.strftime(db.TS)},
           {**ok, "until": early, "slot": (now + plink.UNTIL_MAX + timedelta(hours=1)).strftime(db.TS)},
           {**ok, "kind": ["offer"]}]
    res.check("код места: без начала, место раньше границы ответа, кривое, в прошлом, дальше UNTIL_MAX — link_bad",
              [plink.clean_new(b, now) for b in bad], [None] * len(bad))
    conf = plink.clean_new({**ok, "kind": "confirm", "slot": "mâine"}, now)
    res.ok("у подтверждения поле slot не читается", conf is not None and conf["slot"] is None, repr(conf))
    res.check("вид кода: нет поля — confirm", plink.kind_of({}), plink.CONFIRM)
    C, O = plink.CONFIRM, plink.OFFER
    cases = [(C, "open", "yes"), (C, "open", "no"), (C, "open", "want"), (C, "open", "stop"), (C, "yes", "no"),
             (C, "closed", "yes"), (O, "open", "want"), (O, "open", "no"), (O, "open", "yes"), (O, "open", "stop"),
             (O, "want", "no"), (O, "want", "stop"), (O, "want", "want"), (O, "no", "want"), (O, "no", "stop"),
             (O, "stop", "want"), (O, "stop", "no"), (O, "moved", "want"), (O, "taken", "no"), (O, "closed", "want")]
    res.check("кто какой ответ принимает: подтверждение — yes/no; место — want/no, stop только после no; "
              "после stop, итога и закрытия — ничего",
              [plink.accepts({"kind": k, "state": st}, a) for k, st, a in cases],
              [True, True, False, False, True, False, True, True, False, False,
               True, False, False, True, True, False, False, False, False, False])
    words = [plink_page.slot_words(lang, {"slot_at": t, "until": t}) for t, lang in (
        ("2026-12-04T12:00:00Z", "ro"), ("2026-12-05T08:30:00Z", "ro"), ("2026-12-08T12:00:00Z", "ru"),
        ("2026-12-06T10:00:00Z", "ru"), ("2027-06-01T09:00:00Z", "ro"), ("2026-12-03T22:30:00Z", "ro"))]
    res.check("день и час места по Кишинёву: свои дни недели с диакритикой, предлог по-русски, летнее время, полночь",
              words, [("vineri,", "04.12, ora 14:00"), ("sâmbătă,", "05.12, ora 10:30"), ("во вторник,", "08.12, в 14:00"),
                      ("в воскресенье,", "06.12, в 12:00"), ("marți,", "01.06, ora 12:00"), ("vineri,", "04.12, ora 00:30")])
    slot = "2026-12-04T12:00:00Z"
    ans = "2026-12-03T12:32:00Z"
    rows = {st: _row(st, kind=O, slot=slot, answered=None if st == "open" else ans)
            for st in ("open", "want", "no", "stop", "moved", "taken", "closed")}
    heads = {_head(plink_page.render(r, lang, now, just)) for r in rows.values() for lang in ("ro", "ru")
             for just in (False, True)}
    res.check("код места: мета-теги одни на все семь состояний, оба языка страницы и сразу после нажатия", len(heads), 1)
    head = heads.pop()
    res.ok("мета места: свои слова вида, та же картинка, без клиники, времени и кода",
           "<title>Un loc mai devreme</title>" in head
           and "content='Apăsați pentru a răspunde: vreți locul sau rămâneți la programarea dvs.'" in head
           and f"content='https://{config.LINK_HOST}/og/confirm.png'" in head and "ro_RO" in head
           and all(x not in head for x in ("Zâmbet", "K7Q2MX", "14:00", "04.12", "vineri", "123")), head)
    res.ok("мета места не та, что у подтверждения визита", head != _head(plink_page.render(_row(), "ro", now)))
    ru = _head(plink_page.render(_row(kind=O, slot=slot, lang="ru"), "ro", now))
    res.ok("код места русского пациента: «Место раньше», ru_RU", "<title>Место раньше</title>" in ru and "ru_RU" in ru
           and "хотите это место или остаётесь на своей записи" in ru, ru)
    page = {st: plink_page.render(r, "ro", now) for st, r in rows.items()}
    just = {st: plink_page.render(r, "ro", now, just=True) for st, r in rows.items()}
    res.ok("open: «Loc liber», вопрос днём и часом места (неразрывно), плашка «are prioritate», «Vreau» / «Nu, rămân»",
           "<span>Loc liber</span>" in page["open"]
           and "Vreți locul de <span class='nw'>vineri,</span> <span class='nw'>04.12, ora 14:00</span>?" in page["open"]
           and "are prioritate cine răspunde primul" in page["open"] and "value='want'" in page["open"]
           and "value='no'" in page["open"] and "value='stop'" not in page["open"] and "Vreau acest loc" in page["open"]
           and "Nu, rămân la programarea mea" in page["open"] and "Răspunsul ajunge la clinică." in page["open"],
           page["open"][-1500:])
    res.ok("want: «Am transmis clinicii»; сразу после нажатия без метки времени, при повторном — «Vreau acest loc · 03.12, 14:32»",
           "Am transmis clinicii" in just["want"] and "Răspunsul dvs." not in just["want"]
           and "Răspunsul dvs.: Vreau acest loc · 03.12, 14:32" in page["want"] and "Nu mai vreau acest loc" in page["want"]
           and "value='no'" in page["want"] and "value='stop'" not in page["want"])
    res.ok("no: «Am înțeles», «Vreau acest loc» и под чертой «Nu mai doresc oferte» одним нажатием",
           "Am înțeles" in page["no"] and "Răspunsul dvs.: Nu · 03.12, 14:32" in page["no"]
           and "value='want'" in page["no"] and "value='stop'" in page["no"] and "Nu mai doresc oferte" in page["no"])
    res.ok("stop: «Am anunțat clinica», без кнопок, «V-ați răzgândit? Sunați la clinică.» и звонок",
           "Am anunțat clinica" in page["stop"] and "<form" not in page["stop"]
           and "Răspunsul dvs.: Nu mai doresc oferte · 03.12, 14:32" in page["stop"]
           and "V-ați răzgândit? Sunați la clinică." in page["stop"] and "href='tel:+37379123456'" in page["stop"])
    res.ok("moved: «Programarea dvs. a fost mutată», день и час места, звонок, без кнопок",
           "Programarea dvs. a fost mutată" in page["moved"] and "<div class='slot'>vineri, 04.12, ora 14:00</div>" in page["moved"]
           and "tel:" in page["moved"] and "<form" not in page["moved"])
    res.ok("taken: «Locul a fost ocupat», честно «vă poate anunța», без кнопок",
           "Locul a fost ocupat" in page["taken"] and "clinica vă poate anunța din nou" in page["taken"]
           and "<form" not in page["taken"])
    res.ok("closed: «Oferta nu mai este valabilă» без «neschimbată» — запись могла изменить клиника",
           "Oferta nu mai este valabilă" in page["closed"] and "neschimbată" not in page["closed"]
           and "<form" not in page["closed"] and "tel:" in page["closed"])
    ru_open = plink_page.render(rows["open"], "ru", now)
    ru_stop = plink_page.render(rows["stop"], "ru", now)
    res.ok("RU: «Свободное место», «Хотите место в пятницу, 04.12, в 14:00?», преимущество первому; stop — «Больше не присылать»",
           "<span>Свободное место</span>" in ru_open
           and "Хотите место <span class='nw'>в пятницу,</span> <span class='nw'>04.12, в 14:00</span>?" in ru_open
           and "преимущество у того, кто ответит первым" in ru_open and "Хочу это место" in ru_open
           and "Ваш ответ: Больше не присылать · 03.12, 14:32" in ru_stop and "Передумали? Позвоните в клинику." in ru_stop)
    res.ok("страница места без JavaScript", all("<script" not in x.lower() for x in page.values()))


def _defs(path) -> dict:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


_WRITES = re.compile(r"\b(UPDATE|INSERT|DELETE|REPLACE)\b", re.I)


def _writes(fn: ast.FunctionDef) -> list[str]:
    """Что в теле функции похоже на запись в базу: immediate=True, SQL записи, запись ответа и журнала."""
    out = []
    for n in ast.walk(fn):
        if isinstance(n, ast.keyword) and n.arg == "immediate":
            out.append(f"{fn.name}: immediate")
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and _WRITES.search(n.value):
            out.append(f"{fn.name}: SQL записи")
        if isinstance(n, ast.Attribute) and n.attr in ("respond", "issue", "close", "audit", "purge", "ledger"):
            out.append(f"{fn.name}: {n.attr}")
    return out


def suite_get_readonly(res: Result) -> None:
    """GET страницы ничего не пишет: превью Google Messages открывает ссылку раньше человека."""
    pub = _defs(CLOUD / "app" / "routes_public.py")
    pl = _defs(CLOUD / "app" / "plink.py")
    page = _defs(CLOUD / "app" / "plink_page.py")
    names = ("link_page", "_dead", "_page", "_og", "link_og", "visit_og")
    res.ok("исходники нашлись: обработчики страницы и её помощники",
           all(n in pub for n in names) and {"lookup", "alive", "norm"} <= set(pl) and {"render", "dead"} <= set(page))
    bad = [w for n in names for w in _writes(pub[n])]
    bad += [w for n in ("lookup", "alive", "norm") for w in _writes(pl[n])]
    bad += [w for n in page.values() for w in _writes(n)]
    res.check("GET страницы: ни immediate, ни SQL записи, ни записи ответа — в обработчике и во всём, что он зовёт", bad, [])
    res.ok("POST записывает ответ — сторож видит запись там, где она есть", bool(_writes(pub["link_answer"])))


def _api(c: Client, method: str, path: str, tok: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    hdr = {**HDR, "Authorization": f"Bearer {tok}"}
    if data is not None:
        hdr["Content-Type"] = "application/json"
    r = c._do(path, data, hdr) if method == "POST" else c.get(path, headers=hdr)
    return r.status, (json.loads(r.body) if r.body.startswith("{") else {})


def _premium(s: Server, admin: Client, name: str, idno: str) -> tuple[str, str]:
    today = datetime.now(UTC).date()
    cid = cid_from(admin.post("/admin/clinics", name=name, idno=idno, email=f"{idno}@example.md").location)
    admin.post(f"/admin/clinics/{cid}/issue", kind="dates", valid_until=f"{today + timedelta(days=30):%Y-%m-%d}",
               grace_days="14")
    admin.post(f"/admin/clinics/{cid}/tier", tier="premium")
    return cid, _token(s, cid)


def _until(hours: int = 24) -> str:
    return (_now() + timedelta(hours=hours)).strftime(db.TS)


def _t(page: str, a: str) -> str:
    """Подпись формы с кнопкой `a` со страницы (её отдаёт только GET)."""
    m = re.search(r"name='t' value='([0-9a-f]+)'><input type='hidden' name='l' value='\w+'><input type='hidden' "
                  rf"name='a' value='{a}'>", page)
    return m.group(1) if m else ""


def _state(s: Server, code: str):
    return _sql(s, "SELECT state, seq FROM links WHERE code=?", code)[0]


def suite_api(res: Result) -> None:
    with Server(env={**BANK_ENV, **SMS_ENV}) as s:
        admin = Client(s.url).login()
        cid, tok = _premium(s, admin, "Clinica Zâmbet Dent", "7777777777791")
        anon = Client(s.url)
        claim = json.loads(__import__("harness").unb64u(_sql(s, "SELECT payload FROM issues WHERE clinic_id=? "
                                                                "ORDER BY seq DESC LIMIT 1", cid)[0][0]))
        res.ok("файл Premium несёт право sms_link (перевыдача при «Вариант вручную»)",
               (claim.get("features") or {}).get("sms_link") == claim["grace_until"], claim.get("features"))
        new = {"kind": "confirm", "until": _until(), "langs": ["ro", "ru", "ro"], "label": "Clinica Zâmbet Dent",
               "phone": "+373 79 123 456"}
        st, data = _api(anon, "POST", "/v1/link/new", tok, new)
        codes = data.get("codes") or []
        res.ok("/v1/link/new: хост из DP_LINK_HOST, три кода алфавита, разные",
               st == 200 and data.get("host") == "v.test.md" and len(set(codes)) == 3
               and all(plink.CODE_RE.match(x) for x in codes), (st, data))
        res.check("языки кодов — по порядку запроса", [_sql(s, "SELECT lang FROM links WHERE code=?", x)[0][0] for x in codes],
                  ["ro", "ru", "ro"])
        res.check("link_clinics: подпись и телефон клиники", _sql(s, "SELECT label, phone, seq FROM link_clinics WHERE "
                                                                     "clinic_id=?", cid), [("Clinica Zâmbet Dent", "+373 79 123 456", 0)])
        res.check("без токена — 401", anon._do("/v1/link/new", b"{}", {"Content-Type": "application/json"}).status, 401)
        res.check("кривой JSON — bad_json", anon._do("/v1/link/new", b"{", {**HDR, "Authorization": f"Bearer {tok}"}).status,
                  400)
        st, data = _api(anon, "POST", "/v1/link/new", tok, {**new, "until": "вчера"})
        res.check("кривые поля — 400 link_bad с текстом", (st, data.get("code"), bool(data.get("text"))), (400, "link_bad", True))
        st, data = _api(anon, "GET", "/v1/link/inbox?after=0", tok)
        res.check("inbox пуст: seq 0", (st, data.get("seq"), data.get("items"), data.get("more")), (200, 0, [], False))

        # страница: GET не пишет
        code, ru_code = codes[0], codes[1]
        before = _sql(s, "SELECT * FROM links ORDER BY code")
        r = anon.get(f"/r/{code}", headers={"User-Agent": BOT})
        res.ok("страница кода: клиника, вопрос, обе кнопки, мета V1; без cookie; no-store и CSP",
               r.status == 200 and "Clinica Zâmbet Dent" in r.body and "Veniți la programare?" in r.body
               and "value='yes'" in r.body and "value='no'" in r.body and "<title>Confirmați programarea</title>" in r.body
               and "set-cookie" not in r.headers and r.headers.get("cache-control") == "no-store"
               and "default-src 'none'" in r.headers.get("content-security-policy", "")
               and "form-action 'self'" in r.headers.get("content-security-policy", ""), (r.status, r.headers))
        anon.get(f"/r/{code.lower()}?l=ru")
        res.check("⛔ GET (робот превью, строчные, ?l=ru) ничего не записал", _sql(s, "SELECT * FROM links ORDER BY code"), before)
        res.check("time-of-visit на странице нет: ни даты, ни часа", re.findall(r"\b\d{1,2}:\d{2}\b", r.body), [])
        t_yes = _t(r.body, "yes")
        res.ok("подпись формы есть у обеих кнопок", bool(t_yes) and bool(_t(r.body, "no")))
        # POST: Origin и подпись
        res.check("POST с чужим Origin — 403, ответ не записан",
                  (anon.post(f"/r/{code}", headers={"Origin": "https://evil.example"}, a="yes", t=t_yes).status,
                   _state(s, code)), (403, ("open", 0)))
        r = anon.post(f"/r/{code}", a="yes", t="")
        res.check("⛔ POST без подписи формы — 403, ответ не записан, страница с вопросом",
                  (r.status, _state(s, code), "Veniți la programare?" in r.body), (403, ("open", 0), True))
        r = anon.post(f"/r/{code}", a="yes", t=_t(anon.get(f"/r/{ru_code}").body, "yes"))
        res.check("подпись чужого кода — 403", (r.status, _state(s, code)), (403, ("open", 0)))
        r = anon.post(f"/r/{code}", headers={"Origin": s.url}, a="yes", t=t_yes)
        res.ok("«Vin» (свой Origin): галочка с анимацией, ответ записан переменой 1",
               r.status == 200 and "Mulțumim! Vă așteptăm." in r.body and "class='anim'" in r.body
               and _state(s, code) == ("yes", 1), (r.status, _state(s, code)))
        anon.post(f"/r/{code}", a="yes", t=t_yes)
        res.check("то же нажатие ещё раз — тихий успех без новой перемены", _state(s, code), ("yes", 1))
        st, data = _api(anon, "GET", "/v1/link/inbox?after=0", tok)
        items = data.get("items") or []
        res.ok("inbox: код, перемена 1, yes, время ответа; seq 1",
               data.get("seq") == 1 and len(items) == 1 and items[0]["code"] == code and items[0]["state"] == "yes"
               and items[0]["seq"] == 1 and bool(db.parse_ts(items[0]["at"])), data)
        r = anon.get(f"/r/{code}")
        res.ok("открыл снова: «Ați confirmat deja», время ответа, без анимации, «Nu mai pot veni»",
               "Ați confirmat deja" in r.body and "Răspunsul dvs.: Vin · " in r.body and "class='anim'" not in r.body
               and "Nu mai pot veni" in r.body)
        r = anon.post(f"/r/{code}", a="no", t=_t(r.body, "no"))
        res.ok("передумал → «Nu pot veni»: «Am anunțat clinica», звонок клинике, «Totuși vin»; перемена 2",
               "Am anunțat clinica" in r.body and "href='tel:+37379123456'" in r.body and "Totuși vin" in r.body
               and _state(s, code) == ("no", 2), _state(s, code))
        st, data = _api(anon, "GET", "/v1/link/inbox?after=1", tok)
        res.check("inbox after=1: только последнее слово кода — no", [(i["code"], i["state"], i["seq"]) for i in data["items"]],
                  [(code, "no", 2)])
        r = anon.get(f"/r/{ru_code}")
        res.ok("код русского пациента: страница и мета по-русски", "Вы придёте на приём?" in r.body
               and "<title>Подтвердите запись</title>" in r.body and "Приду" in r.body)
        r = anon.get(f"/r/{ru_code}?l=ro")
        res.ok("переключатель RO: тело по-румынски, мета — языка кода", "Veniți la programare?" in r.body
               and "<title>Подтвердите запись</title>" in r.body)
        r = anon.post(f"/r/{ru_code}", a="yes", l="ro", t=_t(r.body, "yes"))
        res.ok("ответ со страницы RO русского кода: язык формы держится", "Mulțumim! Vă așteptăm." in r.body
               and _state(s, ru_code) == ("yes", 3), _state(s, ru_code))
        # другая клиника не видит и не закрывает чужих кодов
        cid2, tok2 = _premium(s, admin, "Clinica Alta", "7777777777792")
        res.check("чужая клиника: inbox пуст, close — 0", (_api(anon, "GET", "/v1/link/inbox?after=0", tok2)[1]["items"],
                                                          _api(anon, "POST", "/v1/link/close", tok2, {"codes": [code]})[1]["closed"]),
                  ([], 0))
        res.check("close: кривой список — link_bad", _api(anon, "POST", "/v1/link/close", tok, {"codes": ["X"]})[1].get("code"),
                  "link_bad")
        res.check("close своих: 1; повтор — 0", [_api(anon, "POST", "/v1/link/close", tok, {"codes": [code.lower()]})[1]["closed"],
                                                _api(anon, "POST", "/v1/link/close", tok, {"codes": [code]})[1]["closed"]], [1, 0])
        r = anon.get(f"/r/{code}")
        res.ok("закрытый: «Linkul nu mai este valabil» + «modificată sau anulată de clinică», клиника и звонок",
               r.status == 200 and "modificată sau anulată de clinică" in r.body and "Clinica Zâmbet Dent" in r.body
               and "tel:+37379123456" in r.body and "value='yes'" not in r.body)
        res.check("закрытому коду ответ не принимается", (anon.post(f"/r/{code}", a="yes", t=t_yes).status, _state(s, code)),
                  (200, ("closed", 2)))
        # срок прошёл = кода нет
        _sql(s, "UPDATE links SET until=? WHERE code=?", (_now() - timedelta(minutes=1)).strftime(db.TS), codes[2])
        gone, nope = anon.get(f"/r/{codes[2]}"), anon.get("/r/ZZZZZZ")
        res.ok("визит начался: 404, безликая страница без клиники и og:*; «нет такого» — то же самое",
               gone.status == 404 and nope.status == 404 and gone.body == nope.body and "Zâmbet" not in gone.body
               and "og:" not in gone.body and "Linkul a expirat sau nu este complet" in gone.body)
        res.check("прошедшему коду ответ не принимается", anon.post(f"/r/{codes[2]}", a="yes", t=t_yes).status, 404)
        for path, name in ((plink_page.OG_PATH, "og-confirm.png"), (plink_page.OG_VISIT_PATH, "og-vizita.png")):
            with urllib.request.urlopen(s.url + path, timeout=10) as og:
                raw, hdr = og.read(), og.headers
            res.ok(f"картинка превью {path}: PNG, кэш на сутки, без cookie", hdr.get("Content-Type") == "image/png"
                   and "max-age=86400" in hdr.get("Cache-Control", "") and "Set-Cookie" not in hdr, dict(hdr))
            res.check(f"картинка превью {path}: свой файл, размер — как в мета-тегах",
                      (raw == (CLOUD / "app" / "assets" / name).read_bytes(), raw[:8], struct.unpack(">II", raw[16:24])),
                      (True, b"\x89PNG\r\n\x1a\n", (1200, 630)))
        # право и модуль
        cid3 = cid_from(admin.post("/admin/clinics", name="Clinica Plus", idno="7777777777793",
                                   email="plus@example.md").location)
        admin.post(f"/admin/clinics/{cid3}/issue", kind="dates",
                   valid_until=f"{date.today() + timedelta(days=30):%Y-%m-%d}", grace_days="14")
        st, data = _api(anon, "POST", "/v1/link/new", _token(s, cid3), new)
        res.check("Plus — 423 link_plan, кодов нет", (st, data.get("code"), _sql(s, "SELECT count(*) FROM links WHERE "
                                                                                   "clinic_id=?", cid3)[0][0]),
                  (423, "link_plan", 0))
        _account(anon, tok)                  # счёт SMS заводится первым обращением программы
        _sql(s, "UPDATE sms_accounts SET enabled=0 WHERE clinic_id=?", cid)
        st, data = _api(anon, "POST", "/v1/link/new", tok, new)
        res.check("модуль SMS выключен тумблером — 423 link_off", (st, data.get("code")), (423, "link_off"))
        _sql(s, "UPDATE sms_accounts SET enabled=1 WHERE clinic_id=?", cid)
        admin.post(f"/admin/clinics/{cid}/tier", tier="plus")
        res.check("вручную Premium → Plus: право снято сразу — link_plan", _api(anon, "POST", "/v1/link/new", tok, new)[1].get("code"),
                  "link_plan")
        res.check("ответы после ухода с Premium программа по-прежнему забирает", len(_api(anon, "GET", "/v1/link/inbox?after=0",
                                                                                         tok)[1]["items"]), 1)
        admin.post(f"/admin/clinics/{cid}/tier", tier="premium")
        now = _now().strftime(db.TS)
        con = sqlite3.connect(s.dir / "cloud.db")
        try:
            con.executemany("INSERT INTO links(code, clinic_id, kind, lang, until, created_at) VALUES(?,?,?,?,?,?)",
                            [(f"Q{i:05d}", cid2, "confirm", "ro", _until(), now) for i in range(config.LINK_DAILY - 1)])
            con.commit()
        finally:
            con.close()
        st, data = _api(anon, "POST", "/v1/link/new", tok2, {**new, "langs": ["ro", "ro"]})
        res.check("потолок кодов за сутки — 429 link_limit, ни одного кода сверх", (st, data.get("code")), (429, "link_limit"))
        res.check("до потолка — выдаётся", _api(anon, "POST", "/v1/link/new", tok2, {**new, "langs": ["ro"]})[0], 200)


def _slot(hours: int = 5) -> str:
    return (_now() + timedelta(hours=hours)).replace(second=0).strftime(db.TS)


def _offer_new(c: Client, tok: str, until: str, langs=("ro",), **extra):
    """Коды места; начало места по умолчанию = граница ответа, `slot=` в `extra` — своё."""
    return _api(c, "POST", "/v1/link/new", tok, {"kind": "offer", "until": until, "slot": until, "langs": list(langs),
                                                   "label": "Clinica Loc", "phone": "+373 79 123 456", **extra})


def _press(c: Client, code: str, a: str, origin: str = ""):
    """Нажатие кнопки `a` на странице кода: подпись формы — со страницы (одна на код и сутки)."""
    page = c.get(f"/r/{code}").body
    t = _t(page, a) or next((x for x in re.findall(r"name='t' value='([0-9a-f]+)'", page)), "")
    return c.post(f"/r/{code}", headers={"Origin": origin} if origin else None, a=a, t=t)


def _inbox(c: Client, tok: str, after: int = 0) -> dict:
    return _api(c, "GET", f"/v1/link/inbox?after={after}", tok)[1]


def _dump(s: Server) -> str:
    con = sqlite3.connect(s.dir / "cloud.db")
    try:
        return "\n".join(con.iterdump())
    finally:
        con.close()


def suite_offer(res: Result) -> None:
    """Код места живым сервером: выдача, want ↔ no → stop (окончателен), чужой ответ, итог программы, inbox, 404."""
    with Server(env={**BANK_ENV, **SMS_ENV}) as s:
        admin = Client(s.url).login()
        cid, tok = _premium(s, admin, "Clinica Loc", "7777777777798")
        anon = Client(s.url)
        slot = _slot()
        visit = "2031-02-03T04:05:06Z"           # время нынешней записи пациента — серверу не нужно
        st, data = _offer_new(anon, tok, slot, ["ro", "ro", "ru"], patient="Popescu Ana", patient_phone="069111222",
                              start=visit, appt_start=visit, doctor="Dr. Rusu Elena")
        codes = data.get("codes") or []
        res.ok("/v1/link/new offer: три кода алфавита, хост облака", st == 200 and len(set(codes)) == 3
               and all(plink.CODE_RE.match(x) for x in codes) and data.get("host") == "v.test.md", (st, data))
        if len(codes) != 3:
            return
        res.check("коды места: вид offer, начало места = граница ответа, языки по порядку",
                  [tuple(_sql(s, "SELECT kind, lang, slot_at, until FROM links WHERE code=?", x)[0]) for x in codes],
                  [("offer", "ro", slot, slot), ("offer", "ro", slot, slot), ("offer", "ru", slot, slot)])
        dump = _dump(s)
        res.ok("⛔ на сервере нет ни имени, ни телефона, ни врача, ни времени нынешней записи пациента",
               all(x not in dump for x in ("Popescu", "069111222", "69111222", "Rusu", visit[:16])),
               [x for x in ("Popescu", "069111222", "Rusu", visit[:16]) if x in dump])
        st, data = _offer_new(anon, tok, slot, slot=_slot(4))
        res.check("место раньше границы ответа — 400 link_bad", (st, data.get("code")), (400, "link_bad"))
        st, data = _api(anon, "POST", "/v1/link/new", tok, {"kind": "offer", "until": slot, "langs": ["ro"],
                                                             "label": "Clinica Loc", "phone": ""})
        res.check("код места без начала места — 400 link_bad", (st, data.get("code")), (400, "link_bad"))
        c0, c1, c2 = codes
        before = _sql(s, "SELECT * FROM links ORDER BY code")
        r = anon.get(f"/r/{c0}", headers={"User-Agent": BOT})
        t0 = _t(r.body, "want")
        res.ok("страница места: клиника, вопрос днём и часом места, плашка, «Vreau» / «Nu», мета вида",
               r.status == 200 and "Clinica Loc" in r.body and _slot_ro(slot).split(", ", 1)[1] in r.body
               and "are prioritate cine răspunde primul" in r.body and "value='want'" in r.body
               and "<title>Un loc mai devreme</title>" in r.body, r.body[-1200:])
        anon.get(f"/r/{c0.lower()}?l=ru")
        res.check("⛔ GET кода места ничего не записал", _sql(s, "SELECT * FROM links ORDER BY code"), before)
        r = _press(anon, c0, "yes")
        res.check("⛔ чужой ответ (yes) коду места не пишется: та же страница с вопросом",
                  (r.status, _state(s, c0), "Vreți locul" in r.body), (200, ("open", 0), True))
        _press(anon, c0, "stop")
        res.check("«Nu mai doresc oferte» до «Nu» не принимается", _state(s, c0), ("open", 0))
        r = _press(anon, c0, "want", origin=s.url)
        res.ok("«Vreau acest loc»: «Am transmis clinicii», перемена 1, без метки времени сразу после нажатия",
               r.status == 200 and "Am transmis clinicii" in r.body and "Răspunsul dvs." not in r.body
               and _state(s, c0) == ("want", 1), (r.status, _state(s, c0)))
        _press(anon, c0, "want")
        res.check("то же нажатие ещё раз — тихий успех без новой перемены", _state(s, c0), ("want", 1))
        _press(anon, c0, "stop")
        res.check("«Nu mai doresc oferte» из «Vreau» не принимается", _state(s, c0), ("want", 1))
        r = anon.get(f"/r/{c0}")
        res.ok("открыл снова: время ответа, «Nu mai vreau acest loc»", "Răspunsul dvs.: Vreau acest loc · " in r.body
               and "Nu mai vreau acest loc" in r.body)
        r = _press(anon, c0, "no")
        res.ok("передумал → «Nu»: «Am înțeles», «Nu mai doresc oferte»; перемена 2", "Am înțeles" in r.body
               and "Nu mai doresc oferte" in r.body and _state(s, c0) == ("no", 2), _state(s, c0))
        r = _press(anon, c0, "stop")
        res.ok("«Nu mai doresc oferte»: «Am anunțat clinica», без кнопок, звонок; перемена 3",
               "Am anunțat clinica" in r.body and "<form" not in r.body and "tel:+37379123456" in r.body
               and _state(s, c0) == ("stop", 3), _state(s, c0))
        res.check("⛔ после stop ответ не принимается (страницы с кнопкой нет — слепой POST с подписью тоже мимо)",
                  (anon.post(f"/r/{c0}", a="want", t=t0).status, _state(s, c0)), (200, ("stop", 3)))
        _press(anon, c1, "want")
        _press(anon, c2, "no")
        conf = _api(anon, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": _until(), "langs": ["ro"],
                                                         "label": "Clinica Loc", "phone": "+373 79 123 456"})[1]["codes"][0]
        _press(anon, conf, "want")
        res.check("⛔ чужой ответ (want) коду подтверждения не пишется", _state(s, conf), ("open", 0))
        data = _inbox(anon, tok)
        res.check("inbox: последние ответы пациентов — stop, want, no по номерам перемен",
                  [(i["code"], i["state"], i["seq"]) for i in data.get("items", [])],
                  [(c0, "stop", 3), (c1, "want", 4), (c2, "no", 5)])
        res.check("inbox: стоп-кран по умолчанию открыт — offer {sms, auto}", data.get("offer"), {"sms": True, "auto": True})
        bads = [{"items": "x"}, {"items": [{"code": c1, "state": "won"}]}, {"items": [{"code": "X", "state": "moved"}]},
                {"items": [{"code": c1, "state": "moved"}] * (plink.RESULT_MAX + 1)}, {"items": [c1]}, {}]
        res.check("result: кривое тело — 400 link_bad",
                  [_api(anon, "POST", "/v1/link/result", tok, b)[1].get("code") for b in bads], ["link_bad"] * len(bads))
        st, data = _api(anon, "POST", "/v1/link/result", tok, {"items": [
            {"code": c1.lower(), "state": "moved"}, {"code": c1, "state": "taken"}, {"code": c0, "state": "moved"},
            {"code": conf, "state": "moved"}, {"code": "ZZZZZZ", "state": "taken"}]})
        res.check("result: свой код места — да; второй итог того же кода, stop, подтверждение, несуществующий — мимо",
                  (st, data.get("ok"), data.get("done")), (200, True, 1))
        res.check("после итога: moved без новой перемены; ⛔ stop не тронут итогом; подтверждение — open",
                  [_state(s, c1), _state(s, c0), _state(s, conf)], [("moved", 4), ("stop", 3), ("open", 0)])
        res.check("первый итог окончательный: taken после moved — 0",
                  (_api(anon, "POST", "/v1/link/result", tok, {"items": [{"code": c1, "state": "taken"}]})[1].get("done"),
                   _state(s, c1)), (0, ("moved", 4)))
        _, tok2 = _premium(s, admin, "Clinica Vecina", "7777777777799")
        res.check("чужая клиника: result и close по чужим кодам — 0",
                  (_api(anon, "POST", "/v1/link/result", tok2, {"items": [{"code": c2, "state": "taken"}]})[1].get("done"),
                   _api(anon, "POST", "/v1/link/close", tok2, {"codes": [c2]})[1].get("closed")), (0, 0))
        res.check("⛔ close не меняет stop: закрыто 0, состояние stop",
                  (_api(anon, "POST", "/v1/link/close", tok, {"codes": [c0]})[1].get("closed"), _state(s, c0)),
                  (0, ("stop", 3)))
        res.check("taken на код с ответом «Nu» — 1", _api(anon, "POST", "/v1/link/result", tok,
                                                       {"items": [{"code": c2, "state": "taken"}]})[1].get("done"), 1)
        data = _inbox(anon, tok)
        res.check("⛔ inbox не отдаёт итогов и закрытия: после moved / taken остался только ответ пациента stop",
                  [(i["code"], i["state"]) for i in data.get("items", [])], [(c0, "stop")])
        r = anon.get(f"/r/{c1}")
        res.ok("moved: «Programarea dvs. a fost mutată», день и час места, звонок, без кнопок",
               "Programarea dvs. a fost mutată" in r.body and f"<div class='slot'>{_slot_ro(slot)}</div>" in r.body
               and "tel:+37379123456" in r.body and "<form" not in r.body, r.body[-900:])
        _press(anon, c1, "want")
        res.check("после итога ответ не принимается", _state(s, c1), ("moved", 4))
        r = anon.get(f"/r/{c2}")
        res.ok("taken по-русски (язык кода): «Место уже занято», «может сообщить вам снова»",
               "Место уже занято" in r.body and "клиника может сообщить вам снова" in r.body and "<form" not in r.body)
        c3 = _offer_new(anon, tok, slot)[1]["codes"][0]
        res.check("close открытого кода места — 1", _api(anon, "POST", "/v1/link/close", tok, {"codes": [c3]})[1].get("closed"), 1)
        r = anon.get(f"/r/{c3}")
        res.ok("closed: «Oferta nu mai este valabilă», без «neschimbată», звонок", "Oferta nu mai este valabilă" in r.body
               and "neschimbată" not in r.body and "tel:" in r.body and "<form" not in r.body)
        _sql(s, "UPDATE links SET until=?, slot_at=? WHERE code=?", (_now() - timedelta(minutes=1)).strftime(db.TS),
             (_now() - timedelta(minutes=1)).strftime(db.TS), c1)
        gone, nope = anon.get(f"/r/{c1}"), anon.get("/r/ZZZZZY")
        res.ok("место прошло: 404, безликая страница — та же, что «нет такого», общая фраза обоих видов",
               gone.status == 404 and nope.status == 404 and gone.body == nope.body and "Loc liber" not in gone.body
               and "Clinica Loc" not in gone.body and "og:" not in gone.body
               and "Linkul a expirat sau nu este complet" in gone.body)


def suite_offer_stop(res: Result) -> None:
    """Стоп-кран Premium: две строки × общий и у клиники. По умолчанию всё работает; «SMS о местах» отказывает только
    коду и SMS места (link_stop, sms_stop) — подтверждение и «mutată» (changed) идут; «Mutare automată» — inbox
    offer.auto:false; живые коды доживают; админка показывает, откуда остановка; журнал словами."""
    fake = FakeSmsMd()
    try:
        with Server(env=fake.env(DP_LINK_HOST="v.test.md")) as s:
            admin = Client(s.url).login()
            cid, tok = _premium(s, admin, "Clinica Kran", "7777777777781")
            cid2, tok2 = _premium(s, admin, "Clinica Vecina", "7777777777782")
            anon = Client(s.url)
            prog = Program(s.url, tok)
            prog.get("/v1/sms/account")
            Program(s.url, tok2).get("/v1/sms/account")
            _sql(s, "INSERT INTO sms_ledger(clinic_id, delta, reason, at, who) VALUES(?, 50, 'bonus', "
                    "'2026-10-01T00:00:00Z', 't')", cid)
            res.check("по умолчанию всё включено: inbox offer {sms, auto} — true",
                      (_inbox(anon, tok).get("offer"), _inbox(anon, tok2).get("offer")),
                      ({"sms": True, "auto": True}, {"sms": True, "auto": True}))
            slot = _slot()
            live = _offer_new(anon, tok, slot)[1]["codes"][0]
            st, data = prog.send("offer:12:34", kind="offer")
            res.ok("SMS вида offer принят, ключ offer:<место>:<запись> проходит правило ключа",
                   st == 200 and data.get("ok") is True, (st, data))
            r = admin.post("/admin/sms/offer", action="offer_sms_off")
            res.ok("общий кран «SMS о местах» остановлен: 303 «Сохранено», строка журнала offer_stop",
                   r.status == 303 and "msg=sms_saved" in (r.location or "")
                   and _sql(s, "SELECT what, clinic_id, detail FROM audit WHERE what LIKE 'offer_%'")
                   == [("offer_stop", None, "SMS о местах · все клиники")], r.location)
            st, data = _offer_new(anon, tok, slot)
            res.check("код места при общем кране — 423 link_stop с текстом",
                      (st, data.get("code"), data.get("text")), (423, "link_stop", plink.CODES["link_stop"][1]))
            res.check("⛔ подтверждение визита кран не трогает — 200",
                      _api(anon, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": _until(), "langs": ["ro"],
                                                               "label": "Clinica Kran", "phone": ""})[0], 200)
            st, data = prog.send("offer:12:35", kind="offer")
            res.check("SMS вида offer при кране — 423 sms_stop, без списания", (st, data.get("code")), (423, "sms_stop"))
            st, data = prog.send("moved:77", kind="changed")
            res.ok("⛔ SMS «mutată» (changed) кран не трогает — уходит", st == 200 and data.get("ok") is True, (st, data))
            res.check("inbox: offer.sms false у обеих клиник, auto — true",
                      (_inbox(anon, tok).get("offer"), _inbox(anon, tok2).get("offer")),
                      ({"sms": False, "auto": True}, {"sms": False, "auto": True}))
            _press(anon, live, "want")
            res.check("живой код при кране доживает: ответ записан, итог ставится",
                      (_state(s, live)[0], _api(anon, "POST", "/v1/link/result", tok,
                                                {"items": [{"code": live, "state": "moved"}]})[1].get("done")), ("want", 1))
            page = admin.get("/admin/sms").body
            card = page.split("Стоп-кран Premium — все клиники", 1)[-1].split("</table>", 1)[0]
            res.ok("«SMS › Сводка»: карточка стоп-крана с рамкой, «SMS о местах» остановлено с …, «Mutare automată» работает",
                   "Стоп-кран Premium — все клиники" in page and "<div class='card alert'><div class='chead'>" in page
                   and "остановлено</span> <span class='muted'>с " in card and "value='offer_sms_on'" in card
                   and "value='offer_auto_off'" in card, card[:1500])
            card = admin.get(f"/admin/clinics/{cid}").body
            res.ok("карточка клиники: строки под «Отправка SMS», «остановлено для всех клиник» со ссылкой на Сводку",
                   card.index("Отправка SMS") < card.index("SMS о местах") < card.index("Mutare automată") < card.index("Пилот")
                   and "остановлено для всех клиник</span> <a href='/admin/sms'>" in card and "· своё: работает" in card)
            admin.post("/admin/sms/offer", action="offer_sms_on")
            admin.post(f"/admin/clinics/{cid}/sms", action="offer_auto_off")
            res.check("кран клиники «Mutare automată»: auto false только у неё",
                      (_inbox(anon, tok).get("offer"), _inbox(anon, tok2).get("offer")),
                      ({"sms": True, "auto": False}, {"sms": True, "auto": True}))
            admin.post(f"/admin/clinics/{cid}/sms", action="offer_sms_off")
            res.check("кран клиники «SMS о местах»: link_stop только у неё",
                      (_offer_new(anon, tok, slot)[1].get("code"), _offer_new(anon, tok2, slot)[0]), ("link_stop", 200))
            card = admin.get(f"/admin/clinics/{cid}").body
            res.ok("карточка клиники: свои строки «остановлено с …» и «Включить»",
                   card.count("остановлено</span> <span class='muted'>с ") == 2 and "value='offer_sms_on'" in card
                   and "value='offer_auto_on'" in card)
            admin.post(f"/admin/clinics/{cid}/sms", action="offer_sms_on")
            admin.post(f"/admin/clinics/{cid}/sms", action="offer_auto_on")
            admin.post("/admin/sms/offer", action="offer_auto_off")
            res.check("общий «Mutare automată»: auto false у обеих; клиники свои краны сняли",
                      (_inbox(anon, tok).get("offer"), _inbox(anon, tok2).get("offer")),
                      ({"sms": True, "auto": False}, {"sms": True, "auto": False}))
            admin.post("/admin/sms/offer", action="offer_auto_on")
            res.check("всё снова включено", _inbox(anon, tok).get("offer"), {"sms": True, "auto": True})
            r = admin.post("/admin/sms/offer", action="offer_all_off")
            res.ok("чужое действие крана — «Неизвестное действие», ничего не записано",
                   "msg=sms_action" in (r.location or "") and _sql(s, "SELECT count(*) FROM offer_stops")[0][0] == 0)
            log = admin.get("/admin/audit").body
            res.ok("журнал словами: «стоп-кран Premium: остановлено / включено»",
                   "стоп-кран Premium: остановлено" in log and "стоп-кран Premium: включено" in log)
    finally:
        fake.close()


def suite_limit(res: Result) -> None:
    """Перебор: 11-й промах с адреса — 429; живой код с того же адреса отвечает; робот превью промахов не копит."""
    with Server(env={**BANK_ENV, **SMS_ENV}) as s:
        admin = Client(s.url).login()
        _, tok = _premium(s, admin, "Clinica Limit", "7777777777794")
        c = Client(s.url)
        code = _api(c, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": _until(), "langs": ["ro"],
                                                     "label": "Clinica Limit", "phone": ""})[1]["codes"][0]
        bots = [c.get(f"/r/AAAA{plink.ALPHABET[i]}A", headers={"User-Agent": BOT}).status
                for i in range(15)]
        res.check("робот превью: 15 промахов — все 404, не 429", set(bots), {404})
        people = [c.get(f"/r/BBBB{chr(65 + i)}C", headers={"User-Agent": HUMAN}).status
                  for i in range(10)]                # предел — 10 в час, числом, не константой
        res.check("человек: 10 промахов — 404", set(people), {404})
        r = c.get("/r/CCCCCD", headers={"User-Agent": HUMAN})
        res.ok("11-й промах с адреса — 429, безликая страница «Prea multe încercări»", r.status == 429
               and "Prea multe încercări" in r.body and "og:" not in r.body, (r.status, r.body[-300:]))
        r = c.get(f"/r/{code}", headers={"User-Agent": HUMAN})
        res.ok("живой код с того же адреса отвечает", r.status == 200 and "Veniți la programare?" in r.body
               and "Nu pot veni" in r.body and "Clinica Limit" in r.body, r.status)
        res.check("без кнопки звонка, когда телефона клиники нет", "tel:" in r.body, False)


def suite_hard_limit(res: Result) -> None:
    """Жёсткий предел: 100 промахов в час с адреса — и живой код 429, на показ и на ответ; робот считается тоже."""
    with Server(env={**BANK_ENV, **SMS_ENV}) as s:
        admin = Client(s.url).login()
        _, tok = _premium(s, admin, "Clinica Limit", "7777777777794")
        c = Client(s.url)
        code = _api(c, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": _until(), "langs": ["ro"], "label": "Clinica Limit", "phone": ""})[1]["codes"][0]

        def miss(n: int, ip: str, ua: str) -> set:
            return {c.get(f"/r/ZZZZZZ?x={i}", headers={"X-Forwarded-For": ip, "User-Agent": ua}).status for i in range(n)}

        def live(ip: str) -> tuple:
            h = {"X-Forwarded-For": ip, "User-Agent": HUMAN}
            page = c.get(f"/r/{code}", headers=h)
            mark = re.search(r"name=.t. value=.([^'\"]+)", page.body)
            return page.status, c.post(f"/r/{code}", headers=h, a="yes", t=mark[1] if mark else "").status

        res.check("человек: сверх мягкого предела промахи идут в жёсткий счёт", miss(99, "203.0.113.7", HUMAN), {404, 429})
        res.check("99 промахов — живой код отвечает", live("203.0.113.7"), (200, 200))
        miss(1, "203.0.113.7", HUMAN)
        _sql(s, "UPDATE links SET state='open' WHERE code=?", code)
        res.check("100 промахов — живой код 429, показ и ответ", live("203.0.113.7"), (429, 429))
        res.check("ответ сверх предела не записан", _sql(s, "SELECT state FROM links WHERE code=?", code), [("open",)])
        res.check("другой адрес не задет", live("203.0.113.8"), (200, 200))
        miss(100, "203.0.113.9", BOT)
        res.check("подпись робота предела не обходит", live("203.0.113.9"), (429, 429))


def suite_jobs(res: Result) -> None:
    """Уборка: код стирается через LINK_KEEP_DAYS после начала визита; удаление клиники стирает её коды."""
    with Server(env={**BANK_ENV, **SMS_ENV}) as s:
        admin = Client(s.url).login()
        cid, tok = _premium(s, admin, "Clinica Jobs", "7777777777795")
        anon = Client(s.url)
        codes = _api(anon, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": _until(), "langs": ["ro", "ro"],
                                                         "label": "Clinica Jobs", "phone": ""})[1]["codes"]
        now = _now()
        _sql(s, "UPDATE links SET until=? WHERE code=?",
             (now - timedelta(days=config.LINK_KEEP_DAYS, hours=1)).strftime(db.TS), codes[0])
        _sql(s, "UPDATE links SET until=? WHERE code=?",
             (now - timedelta(days=config.LINK_KEEP_DAYS) + timedelta(hours=2)).strftime(db.TS), codes[1])
        p = subprocess.run([sys.executable, "-m", "app.jobs", "daily"], cwd=str(CLOUD), env=s.env, capture_output=True,
                           text=True, encoding="utf-8", timeout=120)
        res.check("ежедневная задача: старше срока — стёрт, моложе — остался",
                  (p.returncode, [x for (x,) in _sql(s, "SELECT code FROM links ORDER BY code")]), (0, [codes[1]]))
        res.ok("журнал задачи называет стёртые ссылки", any("ссылки ответа: стёрто 1" in d for (d,) in
                                                            _sql(s, "SELECT detail FROM audit WHERE what='daily'")), p.stdout[-500:])


def _pay(s: Server, admin: Client, anon: Client, path: str, cid: str, tier: str, months: int) -> None:
    anon.post(path, tier=tier, months=str(months), method="transfer", terms="1")
    pid = _sql(s, "SELECT id FROM payments WHERE clinic_id=? AND status='pending' AND kind='license'", cid)[0][0]
    admin.post(f"/admin/payments/{pid}/confirm")


def _account(anon: Client, tok: str) -> dict:
    return _api(anon, "GET", "/v1/sms/account", tok)[1]


def suite_gifts(res: Result) -> None:
    """Подарки Premium: 80 SMS при первой оплате; имя без оплаты года — до конца годового Premium, год тогда не продаётся."""
    with Server(env={**BANK_ENV, **SMS_ENV}) as s:
        admin = Client(s.url).login()
        cid = cid_from(admin.post("/admin/clinics", name="Clinica Cadou", idno="7777777777796",
                                  email="cadou@example.md").location)
        admin.post(f"/admin/clinics/{cid}/issue", kind="trial")
        tok = _token(s, cid)
        anon = Client(s.url)
        path = "/plata/" + _link(anon, tok)[1].rsplit("/", 1)[1]
        acc = _account(anon, tok)
        res.ok("пробный: 30 SMS, подарка Premium нет; поля gifts и name_year добавочные",
               acc.get("balance") == config.SMS_TRIAL_UNITS and acc.get("gifts") == {
                   "bonus_units": 80, "bonus_at": None, "name_free_until": None} and acc.get("name_year") == sms.Y_UNPAID,
               acc)
        _pay(s, admin, anon, path, cid, "plus", 1)
        res.check("оплата Plus — подарка нет", _account(anon, tok)["balance"], config.SMS_TRIAL_UNITS)
        _pay(s, admin, anon, path, cid, "premium", 1)
        acc = _account(anon, tok)
        res.ok("первая оплата Premium: +80 одной строкой bonus «cadou DentPilot Premium», дата в gifts",
               acc["balance"] == config.SMS_TRIAL_UNITS + 80 and bool(acc["gifts"]["bonus_at"])
               and _sql(s, "SELECT delta, note FROM sms_ledger WHERE clinic_id=? AND reason='bonus' ORDER BY id", cid)
               == [(30, sms.TRIAL_NOTE), (80, sms.PREMIUM_NOTE)], acc)
        res.ok("помесячный Premium: имя не бесплатно", acc["gifts"]["name_free_until"] is None and acc["name_year"] != sms.Y_FREE)
        _sql(s, "UPDATE sms_accounts SET sender='Cadou', sender_state='requested' WHERE clinic_id=?", cid)
        st, data = _api(anon, "POST", "/v1/sms/order", tok, {"name": 1})
        res.ok("помесячный Premium: год имени платный, как у Plus — нота", st == 200 and data.get("kind") == "sms_name", data)
        _sql(s, "UPDATE payments SET status='rejected' WHERE clinic_id=? AND kind='sms_name'", cid)
        _pay(s, admin, anon, path, cid, "plus", 1)
        _pay(s, admin, anon, path, cid, "premium", 12)
        valid = _sql(s, "SELECT valid_until FROM subscriptions WHERE clinic_id=?", cid)[0][0]
        acc = _account(anon, tok)
        res.ok("уход и возврат на Premium: подарок 80 не повторяется", acc["balance"] == config.SMS_TRIAL_UNITS + 80
               and _sql(s, "SELECT count(*) FROM sms_ledger WHERE clinic_id=? AND note=?", cid, sms.PREMIUM_NOTE)[0][0] == 1, acc)
        res.ok("Premium на год: имя включено до конца оплаченного года (name_free_until = срок), name_year free",
               acc["gifts"]["name_free_until"] == valid and acc["name_year"] == sms.Y_FREE
               and _sql(s, "SELECT name_free_until FROM subscriptions WHERE clinic_id=?", cid)[0][0] == valid, (acc, valid))
        st, data = _api(anon, "POST", "/v1/sms/order", tok, {"name": 1})
        res.check("⛔ год имени при годовом Premium не продаётся — 409 sms_name_free", (st, data.get("code")), (409, "sms_name_free"))
        res.ok("текст отказа называет лимит имени", "(până la 11 caractere)" in data.get("text", ""), data)
        _sql(s, "UPDATE sms_accounts SET sender_live='Cadou', sender_state='active' WHERE clinic_id=?", cid)
        res.check("одобренное имя без оплаченного года работает: SMS от «Cadou»", _account(anon, tok)["from"], "Cadou")
        card = admin.get(f"/admin/clinics/{cid}").body
        res.ok("админка: метка «имя (до 11 знаков) входит в Premium на год до …»",
               f"имя (до 11 знаков) входит в Premium на год до {valid[:10]}" in card)
        _pay(s, admin, anon, path, cid, "plus", 1)
        acc = _account(anon, tok)
        res.ok("ушла с Premium на Plus: имя работает до конца оплаченного года Premium", acc["from"] == "Cadou"
               and acc["gifts"]["name_free_until"] == valid, acc)
        # письмо заранее: за NAME_SOON_DAYS до конца годового Premium
        at = db.parse_ts(valid) - timedelta(days=sms.NAME_SOON_DAYS - 2)
        before = len(_letters(s))
        p = subprocess.run([sys.executable, "-m", "app.jobs", "daily", "--at", at.strftime(db.TS)], cwd=str(CLOUD),
                           env=s.env, capture_output=True, text=True, encoding="utf-8", timeout=120)
        mails = _letters(s)[before:]
        res.ok("письмо заранее: имя включено в Premium на год до даты, путь оплаты года",
               p.returncode == 0 and any("inclus în Premium anual" in subj for _, subj, _, _ in mails)
               and _sql(s, "SELECT count(*) FROM reminders WHERE subscription_id=? AND kind='sms_name_free_soon'", cid)[0][0] == 1,
               (p.stdout[-400:], [m[1] for m in mails]))
        _sql(s, "UPDATE subscriptions SET name_free_until=? WHERE clinic_id=?",
             (_now() - timedelta(minutes=1)).strftime(db.TS), cid)
        acc = _account(anon, tok)
        res.check("год Premium кончился: SMS от общего имени, год имени снова платный",
                  (acc["from"], acc["name_year"], acc["gifts"]["name_free_until"]), (config.SMS_COMMON, sms.Y_UNPAID, None))


def suite_log(res: Result) -> None:
    """Код ссылки — мимо журнала доступа (в журнале рядом с IP он связал бы адрес пациента с визитом клиники;
    документы называют в журнале только IP и браузер), IP промахов — только в памяти процесса, не в базе."""
    res.check("маска: код в пути страницы", logmask.mask('1.2.3.4:0 - "GET /r/K7Q2MX?l=ru HTTP/1.1" 200'),
              '1.2.3.4:0 - "GET /r/<cod>?l=ru HTTP/1.1" 200')
    res.check("маска: секрет уведомлений по-прежнему", logmask.mask("/v1/smsmd/dlr/abc"), "/v1/smsmd/dlr/<секрет>")
    res.check("маска: чужие пути не трогает", logmask.mask("/v1/link/inbox?after=3 /og/confirm.png /robots.txt"),
              "/v1/link/inbox?after=3 /og/confirm.png /robots.txt")
    src = "\n".join((CLOUD / "app" / f).read_text(encoding="utf-8") for f in ("plink.py", "plink_page.py"))
    pub = _defs(CLOUD / "app" / "routes_public.py")
    audit = [n for n in ("link_page", "link_answer", "_dead") if any(
        isinstance(x, ast.Attribute) and x.attr == "audit" for x in ast.walk(pub[n]))]
    res.ok("IP промахов — только в памяти: модули ссылок не пишут журнал сервера и не держат IP в SQL",
           "db.audit" not in src and not re.search(r"(?i)\bip\b[^\n]*(INSERT|UPDATE)|(INSERT|UPDATE)[^\n]*\bip\b", src)
           and not audit, audit)
    with Server(env={**BANK_ENV, **SMS_ENV}, log_level="info") as s:
        admin = Client(s.url).login()
        _, tok = _premium(s, admin, "Clinica Jurnal", "7777777777797")
        c = Client(s.url)
        code = _api(c, "POST", "/v1/link/new", tok, {"kind": "confirm", "until": _until(), "langs": ["ro"],
                                                     "label": "Clinica Jurnal", "phone": ""})[1]["codes"][0]
        page = c.get(f"/r/{code}?l=ru").body
        c.post(f"/r/{code}", a="yes", t=_t(page, "yes"), l="ru")
        c.get("/r/ZZZZZZ")
        time.sleep(0.3)                  # журнал доступа пишется после ответа
        log = s.log()
        lines = [x for x in log.splitlines() if " /r/" in x]
        res.ok("журнал доступа пишет запросы страницы (GET, POST, промах)", len(lines) == 3, log[-800:])
        res.ok("в журнале — метка вместо кода, кода нет ни в одной строке",
               all("/r/<cod>" in x for x in lines) and code not in log and "ZZZZZZ" not in log, "\n".join(lines))


def suite_caddy(res: Result) -> None:
    """Второй хост Caddy: только страница кода (переписана на /r/<код>) и картинка превью, прочее — 404; та же
    Referrer-Policy, что у основного (no-referrer = Origin: null в форме → 403 на «Vin»)."""
    caddy = (CLOUD / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    m = re.search(r"^" + re.escape(config.LINK_HOST) + r" \{\n(.*?)^\}", caddy, re.M | re.S)
    res.ok("Caddyfile: блок короткого хоста — тот же, что умолчание DP_LINK_HOST", m is not None, config.LINK_HOST)
    block = m.group(1) if m else ""
    res.ok("короткий хост: код из 6 знаков переписывается на /r/<код> приложения, ?l= не трогается",
           "path_regexp code ^/([A-Za-z0-9]{6})$" in block and f"rewrite * {plink_page.PATH}/{{re.code.1}}" in block, block)
    opened = re.search(r"^\t@og path (.+)\n\thandle @og \{\n\t\treverse_proxy cloud:8090\n\t\}", block, re.M)
    res.check("короткий хост: картинки превью — ровно адреса из мета-тегов", opened[1].split() if opened else None,
              [plink_page.OG_PATH, plink_page.OG_VISIT_PATH])
    res.ok("короткий хост: всё прочее — 404 (кабинет, админка и API только на cloud.)",
           re.search(r"^\thandle \{\n\t\trespond 404\n\t\}", block, re.M) is not None, block)
    sites = re.findall(r"^\S+ \{$", caddy, re.M)
    policies = re.findall(r"^\s*Referrer-Policy\s+(\S+)", caddy, re.M)
    res.ok("Referrer-Policy в каждом блоке хоста и нигде не no-referrer",
           len(policies) == len(sites) >= 2 and "no-referrer" not in policies, f"{sites} {policies}")


# провод программы (`bot/app/core/plink.py`) — без импортов проекта, грузится по пути: двойник правила кода и
# контракт `/v1/link/*` проверяются настоящим клиентом программы против настоящего сервера
wire = load_by_path("plink_bot", ROOT / "bot" / "app" / "core" / "plink.py")


def suite_wire_twin(res: Result) -> None:
    res.check("двойник CODE_RE: правило программы = правило облака", wire.CODE_RE.pattern, plink.CODE_RE.pattern)
    res.ok("каждый знак алфавита облака проходит правило программы; I, O, 0, 1 — нет",
           all(wire.code_ok(ch * plink.CODE_LEN) for ch in plink.ALPHABET)
           and not any(wire.code_ok(ch * plink.CODE_LEN) for ch in "IO01"))
    res.ok("хост ссылки облака по умолчанию проходит правило программы",
           wire.url(config.LINK_HOST, "K7Q2MX") == f"https://{config.LINK_HOST}/K7Q2MX", config.LINK_HOST)
    res.ok("подпись и телефон, которые шлёт программа, проходят правило облака",
           plink.LABEL_MAX == wire.LABEL_MAX and plink.PHONE_MAX == wire.PHONE_MAX,
           (plink.LABEL_MAX, wire.LABEL_MAX, plink.PHONE_MAX, wire.PHONE_MAX))
    res.check("двойник вида места: слово вида, ответы пациента и итоги — программа = облако",
              tuple(getattr(wire, n, None) for n in ("OFFER", "OFFER_ANSWERS", "OFFER_RESULTS")),
              (plink.OFFER, plink.OFFER_ANSWERS, plink.OFFER_RESULTS))


def suite_wire_live(res: Result) -> None:
    extra = {k: v for k, v in HDR.items() if k != "User-Agent"}
    agent = HDR["User-Agent"]
    with Server(env={**BANK_ENV, **SMS_ENV}) as s:
        admin = Client(s.url).login()
        cid, tok = _premium(s, admin, "Clinica Provod", "7777777777795")
        base = wire.base_of(f"{s.url}/v1/license/renew")
        anon = Client(s.url)
        out, data = wire.new(base, tok, _until(), ["ro", "ru"], wire.page_label("  Clinica   Provod "),
                             wire.page_phone("022 123 456, 069 000 000"), agent=agent, extra=extra)
        codes = data.get("codes") or []
        res.ok("программа → /v1/link/new: OK, два кода, хост облака", out == wire.OK and len(codes) == 2
               and data.get("host") == "v.test.md", (out, data))
        res.check("подпись и первый телефон клиники дошли до облака по его правилу",
                  _sql(s, "SELECT label, phone FROM link_clinics WHERE clinic_id=?", cid), [("Clinica Provod", "022 123 456")])
        res.ok("адрес в SMS — со схемой, на хосте облака", wire.url(data.get("host", ""), codes[0] if codes else "")
               == f"https://v.test.md/{codes[0] if codes else ''}")
        if len(codes) != 2:
            return
        page = anon.get(f"/r/{codes[0]}").body
        anon.post(f"/r/{codes[0]}", headers={"Origin": s.url}, a="no", t=_t(page, "no"))
        out, data = wire.inbox(base, tok, 0, agent=agent, extra=extra)
        items = data.get("items") or []
        res.ok("программа ← inbox: ответ «Nu pot veni» принят проводом (код, no, время, seq)",
               out == wire.OK and [(x["code"], x["state"]) for x in items] == [(codes[0], "no")]
               and bool(db.parse_ts(items[0]["at"])) and data.get("seq") == items[0]["seq"] and data.get("more") is False,
               (out, data))
        seq = data.get("seq", 0)
        out, data = wire.close(base, tok, [codes[1]], agent=agent, extra=extra)
        res.check("программа → close: закрыт один код", (out, data.get("closed")), (wire.OK, 1))
        page = anon.get(f"/r/{codes[1]}").body
        anon.post(f"/r/{codes[1]}", headers={"Origin": s.url}, a="yes", t=_t(page, "yes"))
        out, data = wire.inbox(base, tok, seq, agent=agent, extra=extra)
        res.check("после закрытия ответ по коду не приходит", (out, data.get("items")), (wire.OK, []))
        out, data = wire.new(base, tok, "2020-01-01T00:00:00Z", ["ro"], "Clinica Provod", "", agent=agent, extra=extra)
        res.check("прошедший срок — отказ словами link_bad (DENIED)", (out, data.get("code")), (wire.DENIED, "link_bad"))
        out, _ = wire.new(base, "nu-e-token", _until(), ["ro"], "Clinica Provod", "", agent=agent, extra=extra)
        res.check("чужой токен — REFUSED", out, wire.REFUSED)
        admin.post(f"/admin/clinics/{cid}/tier", tier="plus")
        out, data = wire.new(base, tok, _until(), ["ro"], "Clinica Provod", "", agent=agent, extra=extra)
        res.check("без Premium — DENIED link_plan (программа шлёт обычный текст)", (out, data.get("code")),
                  (wire.DENIED, "link_plan"))


SUITES = [
    ("Ссылки ответа: шаги 25–26 — в таблицах ни телефона, ни имени, ни времени визита; повтор шагов", suite_schema),
    ("Ссылки ответа: код, поля, право sms_link, мета-теги страницы, подарки Premium — без сервера", suite_rules),
    ("Код места: поля, кто какой ответ принимает, день и час места, мета и слова семи состояний", suite_offer_rules),
    ("Ссылки ответа: GET страницы ничего не пишет (разбор ast)", suite_get_readonly),
    ("Ссылки ответа: /v1/link/new · inbox · close, страница RO/RU, подпись формы и Origin, право, потолок", suite_api),
    ("Код места: выдача, want ↔ no → stop, чужой ответ, итог, stop окончателен, inbox без итогов, страницы", suite_offer),
    ("Стоп-кран Premium: общий и у клиники — только код и SMS места, автоперенос в inbox, админка, журнал",
     suite_offer_stop),
    ("Ссылки ответа: перебор с адреса — 429, живой код отвечает, робот превью не копит промахов", suite_limit),
    ("Ссылки ответа: 100 промахов с адреса — живой код молчит, соседний адрес не задет", suite_hard_limit),
    ("Ссылки ответа: уборка ежедневной задачей", suite_jobs),
    ("Ссылки ответа: код — мимо журнала доступа, IP промахов — только в памяти", suite_log),
    ("Ссылки ответа: второй хост в Caddyfile — страница кода и картинка, прочее 404", suite_caddy),
    ("Ссылки ответа: двойник правила кода — программа и облако", suite_wire_twin),
    ("Ссылки ответа: провод программы против живого сервера — new · inbox · close и отказы", suite_wire_live),
    ("Подарки Premium: 80 SMS один раз при первой оплате, имя без оплаты года только при Premium на год", suite_gifts),
]
