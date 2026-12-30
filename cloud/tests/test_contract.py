"""Договор и сайт (docs/site/) говорят то же, что сервер и письма: числа и фразы — из кода сервера, не из теста."""
import ast
import re
import sqlite3
import sys
from urllib.parse import urlsplit

from harness import CLOUD, ROOT, Result

sys.path.insert(0, str(CLOUD))
from app import (  # noqa: E402
    auth, config, contracts, db, entry_text, jobs, license, maib, mail, optiune, payments, phones, plicuri, porunci, push, pwa, receipts, sms, sms_rule,
    tiers, trial, views)

SITE = ROOT / "docs" / "site"


def suite(res: Result) -> None:
    terms = (SITE / "termeni.html").read_text(encoding="utf-8")
    privacy = (SITE / "privacy.html").read_text(encoding="utf-8")
    contract = (ROOT / "docs" / "dentpilot-2" / "contract.md").read_text(encoding="utf-8")

    def num(pattern: str):
        m = re.search(pattern, terms)
        return int(m.group(1)) if m else None

    res.check("пробный период — TRIAL_DAYS", num(r"perioadă de probă de (\d+) (?:de )?zile"), license.TRIAL_DAYS)
    res.check("после пробного — TRIAL_GRACE_DAYS", num(r"încă (\d+) zile \(perioada pentru abonare\)"),
              license.TRIAL_GRACE_DAYS)
    res.check("после абонемента — GRACE_DAYS", num(r"încă (\d+)\s+zile \(perioada de plată\)"), license.GRACE_DAYS)
    res.ok("режим чтения теми же словами, что письма", " ".join(mail._READONLY.split()) in " ".join(terms.split()),
           mail._READONLY)
    res.ok("правило продления: от большей из дат", "oricare este mai târzie" in terms)
    # Сроки — месяц или год, как в карточке цены сайта. Фраза договора
    # привязана к ряду MONTHS: вернут 3 и 6 месяцев — прогон потребует слов.
    res.ok("сроки абонемента — ряд MONTHS: месяц или год",
           payments.MONTHS == (1, 12) and "pe o lună sau pe un an (12 luni)" in " ".join(terms.split()),
           str(payments.MONTHS))
    res.ok("нота за 14 дней и уведомление за 3 — как окна задачи",
           "Cu 14 zile înainte de expirare" in terms and "cu 3 zile înainte" in terms)
    host = urlsplit(config.BASE_URL).hostname
    res.ok("политика: сервер лицензий назван адресом из DP_BASE_URL", host in privacy, host)
    res.ok("политика: данные учётной записи — состав, срок, без данных пациентов",
           "Datele contului clinicii" in privacy and "IDNO" in privacy and "durata contractului" in privacy
           and "nicio informație despre pacienți" in privacy)
    # С § 16 (SMS) политика и декларация говорят «fișele»: номер и время
    # визита у клиники с пакетом через сервер проходят, карты — нет
    res.ok("договор и политика: у поставщика нет доступа к данным (политика — к картам) пациентов",
           "nu are acces la fișele pacienților" in privacy
           and "nu are acces la datele pacienților" in " ".join(terms.split()))
    res.ok("договор: поставщик не persoană împuternicită", "persoană\n    împuternicită" in terms
           or "persoană împuternicită" in " ".join(terms.split()))
    res.ok("страницы в стиле сайта: шрифт, шапка, футер, перекрёстные ссылки",
           all(x in terms for x in ("@font-face", 'class="top"', "<footer", "privacy.html"))
           and all(x in privacy for x in ("@font-face", 'class="top"', "<footer", "termeni.html")))
    res.ok("телефон и почта поддержки те же, что в письмах",
           config.SUPPORT_PHONE in terms and config.SUPPORT_EMAIL in terms)
    # Текст о законе 195 перед кнопкой «Descarcă», обе версии: контакты и форма пробного — те же, что у сервера;
    # надписи программы на нём сторожит tests/test_structure.py движка.
    for name in ("descarca.html", "descarca-ru.html"):
        page = (SITE / name).read_text(encoding="utf-8")
        res.ok(f"{name}: телефон, почта и форма пробного — как у сервера",
               config.SUPPORT_PHONE in page and config.SUPPORT_EMAIL in page
               and f"https://{host}/proba" in page)
        res.ok(f"{name}: в стиле сайта, со ссылками на условия и политику",
               all(x in page for x in ("@font-face", 'class="topbar"', "<footer", "termeni.html", "privacy.html")))
        res.ok(f"{name}: кнопка скачивания раньше текста закона, рядом с ней — ссылка на закон, текст на месте",
               0 < page.find('class="btn pri big" href="https://' + host + '/descarca"') < page.find('href="#legea-195"')
               < page.find('id="legea-195"') < page.find("<!-- legea-195 -->") < page.find("datepersonale.md"))
    # Декларация поставщика (закон 195): её подписанный PDF едет в каждое письмо о
    # лицензии (DP_DECLARATION). Говорит ровно то, что п. 9 условий и § 5 политики:
    # подписанная бумага, разошедшаяся с договором, хуже, чем никакой.
    decl = " ".join((SITE / "declaratie-195.html").read_text(encoding="utf-8").split())
    flat_terms, flat_privacy = " ".join(terms.split()), " ".join(privacy.split())
    res.ok("декларация: нет доступа к картам пациентов, как § 4 политики; не persoană împuternicită — как п. 9 условий",
           "nu are acces la fișele pacienților" in decl and "nu are acces la fișele pacienților" in flat_privacy
           and "persoană împuternicită" in decl and "persoană împuternicită" in flat_terms)
    lic_file = "fișierul de licență conține doar denumirea clinicii, idno, tipul și termenul abonamentului"
    res.ok("декларация: состав файла лицензии — словами политики § 5",
           lic_file in decl.lower() and lic_file in flat_privacy.lower())
    res.ok("декларация: предупреждение об изменениях за 30 дней — как п. 13 условий",
           "cu cel puțin 30 de zile înainte" in decl and "cu cel puțin 30 de zile înainte" in flat_terms)
    res.ok("декларация: IDNO, телефон и почта — те же, что в условиях",
           set(re.findall(r"IDNO (\d{13})", decl)) == set(re.findall(r"IDNO (\d{13})", terms))
           and config.SUPPORT_PHONE in decl and config.SUPPORT_EMAIL in decl)
    # Код на e-mail (новый компьютер той же клиники): срок в политике и в письме — CODE_TTL
    minutes = int(trial.CODE_TTL.total_seconds() // 60)
    res.ok("политика § 5 и декларация: код активации — со сроком, как у сервера",
           "codul de activare" in flat_privacy.lower() and f"valabil {minutes} minute" in flat_privacy
           and "codul primit pe e-mailul clinicii" in decl
           and f"valabil {minutes} minute" in mail.activation_code("C", "123456", minutes)[1])
    res.ok("условия п. 7: другой компьютер — кодом на e-mail (файла у клиники нет с 02.10)",
           "codul de activare trimis pe e-mailul clinicii" in flat_terms)
    # письма пробной клинике ведут в кабинет: тот же адрес, что на страницах
    res.ok("письмо «как продолжить» без ноты ведёт в кабинет и называет ноту",
           mail.CONT_URL in mail.how_to_pay(None) and "nota de plată" in mail.how_to_pay(None))
    res.ok("декларация: письмо называет её тем же именем, что страница",
           "Declarația furnizorului" in decl and "Declarația furnizorului" in mail.DECLARATION_NOTE)
    # IDNO поставщика — один и тот же номер на обеих страницах
    idnos = set(re.findall(r"IDNO (\d{13})", terms)) | set(re.findall(r"IDNO (\d{13})", privacy))
    res.ok("IDNO — один и тот же номер на обеих страницах, плейсхолдера нет",
           len(idnos) == 1 and terms.count("IDNO ") >= 2 and "[____]" not in terms + privacy, str(idnos))
    res.ok("contract.md: суть, таблица «обещание ↔ программа», вопросы юристу",
           all(h in contract for h in ("## Суть по пунктам", "## Обещание ↔ программа", "## Вопросы юристу"))
           and "docs/site/termeni.html" in contract)
    heads = re.findall(r"<h2>(\d+)\. ", terms)
    res.check("25 пунктов по порядку", heads, [str(i) for i in range(1, 26)])
    res.ok("contract.md описывает каждый пункт", all(f"| {i} |" in contract for i in range(1, 26)))
    # Модуль SMS и пакеты SMS — § 16: числа раздела — из config и правила сегментов сервера, не из теста;
    # цен на страницах нет — раздел отсылает к ноте.
    s16 = flat_terms.split("<h2>16. ", 1)[1].split("<h2>17. ", 1)[0] if "<h2>16. " in flat_terms else ""
    res.ok("§ 16 — Modulul SMS", s16.startswith("Modulul SMS"), s16[:60])
    res.ok("§ 16: сегмент — как sms_rule.SINGLE (латиница / кириллица)",
           f"până la {sms_rule.SINGLE[sms_rule.GSM7]} de caractere latine" in s16
           and f"până la {sms_rule.SINGLE[sms_rule.UCS2]} de caractere chirilice" in s16)
    res.ok("§ 16: остаток не сгорает — SMS_PACK_DAYS = 0",
           config.SMS_PACK_DAYS == 0 and "SMS-urile rămase nu expiră" in s16, str(config.SMS_PACK_DAYS))
    res.ok("§ 16: пробному — SMS_TRIAL_UNITS бесплатно, один раз",
           config.SMS_TRIAL and f"o singură dată, {config.SMS_TRIAL_UNITS} de SMS gratuit" in s16)
    res.ok("§ 16: письмо об остатке — на пороге SMS_LOW", f"rămân {config.SMS_LOW} de SMS" in s16)
    quiet_from, quiet_to = sms.quiet_window()
    res.ok("§ 16: тихие часы — quiet_window сервера",
           f"înainte de ora {quiet_to:02d}:00 sau după ora {quiet_from:02d}:00" in s16,
           f"{quiet_from}-{quiet_to}")
    res.ok("§ 16: до одобрения — общее имя SMS_COMMON; своё — годом (SMS_NAME_DAYS)",
           config.SMS_COMMON_OK and f"„{config.SMS_COMMON}”" in s16
           and config.SMS_NAME_DAYS == 365 and "se plătește pe un an" in s16)
    res.ok("§ 16: в режиме чтения не уходят — SMS_READONLY",
           not config.SMS_READONLY and "În regim de citire (secțiunea 6) memento-urile nu se trimit" in s16)
    keep = "rămân doar identificatorul mesajului, numărul de segmente, starea livrării și tipul mesajului"
    res.ok("§ 16 и декларация: на сервере остаются id, сегменты, статус и вид — одними словами",
           keep in s16 and keep in decl)
    res.ok("§ 16, политика и декларация называют субобработчика одинаково",
           all("Rock Soft S.R.L. (SMS.MD" in x for x in (s16, flat_privacy, decl)))
    res.ok("§ 16: цены нет — отсылка к ноте",
           s16.count("prețul indicat în nota de plată") == 2
           and not re.search(r"\d\s*(?:lei|MDL|bani)\b", s16, re.I))
    # Кабинет клиники: политика называет вход Google и оба cookie
    # со сроками из auth.py; страницы скачивания ведут на /descarca и /cont сервера.
    res.ok("политика § 5: суточная проверка называет версию, канал, Windows и идентификатор компьютера (флот, 02.10)",
           all(x in flat_privacy for x in ("versiunea programului", "canalul de actualizare",
                                           "identificator tehnic al calculatorului", "fără date ale pacienților")))
    # Декларация — подпись поставщика под теми же фактами: суточная проверка перечисляет то же, что § 5,
    # иначе подписанная бумага расходится с политикой.
    res.ok("декларация п. 3: суточная проверка — теми же словами, что политика § 5 (флот)",
           all(x in decl for x in ("versiunea programului", "canalul de actualizare",
                                   "identificator tehnic al calculatorului", "fără date ale pacienților")))
    # вход кодом на e-mail: политика называет его рядом с Google, срок кода — тот же CODE_TTL
    res.ok("политика § 5: вход в кабинет — Google или код на e-mail, срок кода как у сервера",
           "cod de 6 cifre" in flat_privacy and "cont Google" in flat_privacy
           and f"valabil {minutes} minute" in flat_privacy)
    res.ok("политика § 5: кабинет — вход Google, cookie dp_oauth и dp_cont со сроками auth.py",
           "cont Google" in privacy and "dp_oauth" in privacy and "dp_cont" in privacy
           and f"({auth.OAUTH_TTL // 60} minute)" in flat_privacy and f"({auth.ACCOUNT_TTL // 86400} zile" in flat_privacy
           and f"https://{host}/cont" in privacy and f"{host}/descarca" in privacy
           and "Parola nu ajunge la noi" in flat_privacy)
    # Приложение кабинета на телефоне: службы push видят адрес подписки, время и размер — политика обязана их назвать
    # до выкатки; срок входа на телефоне свой, от последнего открытия. Числа и службы — из кода, как ACCOUNT_TTL выше:
    # вход в приложении живёт pwa.APP_DAYS, очередь уведомлений — push.KEEP_DAYS, адреса подписок — push.HOSTS.
    res.ok("политика § 5: приложение на телефоне — службы push названы и что они видят, «Ieșire», «Fără internet»",
           "Aplicația pe telefon și notificările" in flat_privacy
           and "serviciului de notificări al browserului telefonului — " in flat_privacy
           and "el vede adresa abonării, ora și mărimea mesajului" in flat_privacy
           and "telefon („Ieșire”)" in flat_privacy and "pagina „Fără internet”" in flat_privacy
           and "paginile contului nu se păstrează pe telefon" in flat_privacy)
    res.ok("политика § 5: срок входа в приложении — pwa.APP_DAYS, хранение уведомлений — push.KEEP_DAYS",
           f"în aplicația de pe telefon — {mail.zile(pwa.APP_DAYS)} de la ultima deschidere" in flat_privacy
           and f"telefonul nedeschis {mail.zile(pwa.APP_DAYS)} cere din nou intrarea" in flat_privacy
           and f"se păstrează pe server cel mult {mail.zile(push.KEEP_DAYS)}" in flat_privacy,
           f"APP_DAYS={pwa.APP_DAYS} KEEP_DAYS={push.KEEP_DAYS}")
    owners = list(dict.fromkeys(push.HOSTS.values()))
    m = re.search(r"serviciului de notificări al browserului telefonului — ([^()]+?) \(([^()]+)\)", flat_privacy)
    res.check("политика § 5: службы push — владельцы из push.HOSTS, у каждого названы его браузеры",
              (re.split(r", | sau ", m.group(1)), re.findall(r"(?:^|, )(\w+) pentru", m.group(2))) if m else None,
              (owners, owners))
    # «Снять все галочки» подписку не стирает (адрес и ключи остаются, не уходит ничего) — стирает только кнопка,
    # поэтому политика называет её словами экрана
    res.ok("политика § 5: подписку стирает кнопка «Oprește pe acest telefon» — подпись из views.PWA_T",
           f"când opriți notificările pe acel telefon („{views.PWA_T['notif_stop']}”)" in flat_privacy,
           views.PWA_T["notif_stop"])
    for name in ("descarca.html", "descarca-ru.html"):
        page = (SITE / name).read_text(encoding="utf-8")
        res.ok(f"{name}: кнопка ведёт на /descarca сервера, кабинет назван, плейсхолдера нет",
               f'href="https://{host}/descarca"' in page and f"https://{host}/cont" in page
               and "[LINK-DESCARCARE]" not in page)
    # Договор при активации — общие документы docs/dentpilot-2/contract/, подписанные поставщиком: без плейсхолдеров
    # (клиника — через акт), одна версия-дата, числа и фразы — как у условий и кода; интервалы программы — test_structure.
    folder = ROOT / "docs" / "dentpilot-2" / "contract"
    docs = {name: " ".join((folder / name).read_text(encoding="utf-8").split())
            if (folder / name).exists() else ""
            for name in ("contract.html", "dpa.html", "anexa-2.html")}
    c, dpa, flows = docs["contract.html"], docs["dpa.html"], docs["anexa-2.html"]
    readme = (folder / "README.md").read_text(encoding="utf-8") if (folder / "README.md").exists() else ""
    res.ok("договор: папка на месте — три документа и README", all(docs.values()) and bool(readme))
    # Облако хранит вид каждого SMS (`sms_messages.kind`): условия § 16, политика § 5, декларация, DPA 3.2 и
    # Anexa 2 называют его среди того, что остаётся на сервере, словом на каждый вид из sms.KINDS. Новый вид
    # без слова — красное; колонки не стало — документы не обещают того, чего сервер не хранит.
    kind_words = {"day_before": "memento", "same_day": "memento", "recall": "reamintirea controlului periodic",
                  "offer": "loc eliberat", "changed": "mutare", "test": "mesaj de probă",
                  "booked": None}   # вид зарезервирован сервером, программа его не шлёт
    kind_list = "memento, reamintirea controlului periodic, loc eliberat, mutare sau mesaj de probă"
    ddl = re.search(r"CREATE TABLE IF NOT EXISTS sms_messages\((.*?)\)\"\"\"",
                    (CLOUD / "app" / "db.py").read_text(encoding="utf-8"), re.S)
    kept = bool(ddl and re.search(r"\bkind TEXT\b", ddl.group(1)))
    kind_docs = {"условия § 16": s16, "политика": flat_privacy, "декларация": decl, "DPA": dpa, "Anexa 2": flows}
    res.ok("SMS: вид сообщения на сервере — назван в пяти документах, пока его хранит sms_messages",
           set(kind_words) == set(sms.KINDS)
           and all(w in kind_list for w in kind_words.values() if w)
           and all((f"tipul mesajului: {kind_list}" in x or f"tipul mesajului ({kind_list})" in x) == kept
                   for x in kind_docs.values()),
           repr((kept, sorted(set(sms.KINDS) ^ set(kind_words)),
                 [k for k, x in kind_docs.items() if (kind_list in x) != kept])))
    res.ok("договор: документы общие — ни одного плейсхолдера {{…}}", not any("{{" in t for t in docs.values()))
    # до подписи дата — пустое место; вписанная обязана встать во все шесть мест разом
    day = r"[Vv]ersiunea (?:din|documentului:) (\d\d\.\d\d\.\d{4}|_{12})(?!\w)"
    versions = {k: re.findall(day, t) for k, t in docs.items()}
    res.ok("договор: у всех трёх документов одна «Versiunea documentului»",
           all(len(v) == 2 for v in versions.values()) and len({x for v in versions.values() for x in v}) == 1, str(versions))
    res.ok("договор и DPA: клиника — через акт акцепта, её подпись необязательна",
           "actul de acceptare" in c and "actul de acceptare" in dpa and "semnătura ei este opțională" in c)
    res.ok("договор: цена — из оферты на дату платежа, сумм нет",
           "oferta în vigoare la data plății" in c and not re.search(r"\d\s*(?:lei|MDL|bani)\b", c, re.I))
    res.ok("договор: пробный, оформление, период оплаты — числами сервера",
           f"perioadă de probă de {license.TRIAL_DAYS} de zile" in c
           and f"încă {license.TRIAL_GRACE_DAYS} zile (perioada pentru abonare)" in c
           and f"încă {license.GRACE_DAYS} zile (perioada de plată)" in c)
    res.ok("договор: режим чтения — словами условий § 6, «anumite funcții» нет",
           "regim de citire" in c and "nu se pierd și nu se blochează" in c
           and "nu se pierd și nu se blochează" in flat_terms and "anumite funcții" not in c)
    limits = ("ultimele 12 luni", "preaviz de 30 de zile", "fără penalități și fără preaviz")
    res.ok("договор: предел ответственности и расторжение — как § 11–12 условий",
           all(x in c for x in limits) and all(x in flat_terms for x in limits))
    res.ok("договор: документ оплаты — cont de plată «achitat», без factura fiscală, форма продавца как у receipts",
           "nu emite factură fiscală" in c and receipts.SELLER_FORM in c
           and "contul de plată cu mențiunea „achitat”" in c)
    res.ok("договор и DPA: удалённая помощь — Asistență rapidă, представитель присутствует, без копирования",
           all("Asistență rapidă" in t for t in (c, dpa)) and "prezent la calculator" in c
           and "nu copiază" in c and "nu copiază" in dpa)
    res.ok("договор: Anexa 1 — условия по адресу страницы; Anexa 2 и 3 названы",
           "https://dentpilot.md/termeni.html" in c and "Anexa 2" in c and "Anexa 3" in c)
    res.ok("DPA: предмет — номер и текст SMS, ответ по ссылке и сеанс помощи, «cinci și numai cinci»; медданных нет",
           "numărul de telefon mobil" in dpa and "textul memento-ului" in dpa
           and "cinci și numai cinci" in dpa and "anamnez" not in dpa.lower())
    res.ok("DPA, § 16, политика, декларация: субобработчик, «что остаётся» и 3 luni — одними словами",
           "Rock Soft S.R.L. (SMS.MD" in dpa and keep in dpa and "3 luni" in dpa and "3 luni" in s16)
    res.ok("DPA: зарубежные провайдеры — только данные учётной записи, поставщик там оператор",
           all(x in dpa for x in ("Contabo GmbH", "GitHub, Inc.", "maib", "Gmail"))
           and "operator în nume propriu" in dpa)
    res.ok("Anexa 2: тихие часы SMS — quiet_window; SMS.MD 3 luni; maib и GitHub; что остаётся на ПК",
           f"între {quiet_to:02d}:00 și {quiet_from:02d}:00" in flows and "3 luni" in flows
           and "GitHub, Inc." in flows and "maib" in flows and "Rock Soft S.R.L. (SMS.MD)" in flows
           and "Ce rămâne pe calculatorul clinicii" in flows)
    res.ok("Anexa 2: код активации — со сроком сервера", f"expiră în {minutes} minute" in flows)
    # SMS из «Rechemări»: reamintirea controlului periodic названа в § 16, DPA (инструкция — кнопка), Anexa 2,
    # декларации и политике одними словами; текст — только название и телефон клиники
    res.ok("§ 16, DPA, Anexa 2, декларация, политика: reamintirea controlului periodic из Rechemări — везде",
           all("reamintirea controlului periodic" in x and "Rechemări" in x for x in (s16, dpa, flows, decl, flat_privacy))
           and "butonului „SMS” din lista Rechemări" in s16 and "butonului „SMS” din lista Rechemări" in dpa
           and "doar denumirea și telefonul clinicii" in s16 and "doar denumirea și telefonul clinicii" in dpa)
    # автоматическая отправка по галочке: названа в § 16, DPA (инструкция),
    # Anexa 2, декларации и политике; число в день — константа программы, в текстах его нет
    res.ok("§ 16, DPA, Anexa 2, декларация, политика: trimiterea automată по настройке клиники; числа в день в тексте нет",
           all("trimiterea automată" in x or "trimiterii automate" in x for x in (s16, dpa, flows, decl, flat_privacy))
           and "un număr limitat pe zi" in s16 and not re.search(r"cel mult \d+", s16))
    res.ok("политика § 5: обновления на GitHub, кнопки оплаты/кабинета, опрос SMS, maib, внутренние уведомления",
           all(x in flat_privacy for x in ("Verificarea actualizărilor", "GitHub, Inc.", "Deschide contul clinicii",
                                           "soldul de SMS", "maib", "notificările interne ale furnizorului")))
    res.ok("декларация п. 2–3: обновления на GitHub, кнопки, опрос SMS, удалённая помощь",
           all(x in decl for x in ("GitHub, Inc.", "Deschide contul clinicii", "soldului de SMS", "Asistență rapidă")))
    res.ok("README папки договора: три файла, условия, версия = дата, DP_CONTRACT",
           all(x in readme for x in ("contract.html", "dpa.html", "anexa-2.html", "termeni.html",
                                     "DP_CONTRACT", "Versiunea documentului")))
    # Условия называют то, что договор уже обещал (§ 1, 4, 8, 9, 10, 15, 16), словами договора;
    # пересказа договора в них нет — отсылка в кабинет.
    addr = re.compile(r"MD-\d{4}, or\. [^,<]+, str\. [^,<]+? \d+")
    res.ok("условия § 1 и § 10: договор, акт и условия помощи — в кабинете клиники, раздел «Documente» как у акта",
           "secțiunea „Documente”" in flat_terms and "act de acceptare" in flat_terms
           and "contractul semnat de furnizor, în contul clinicii (clauza 7)" in flat_terms
           and "secțiunea «Documente»" in " ".join((CLOUD / "app" / "terms.py").read_text(encoding="utf-8").split()))
    res.ok("условия § 4: cont de plată «achitat», без factura fiscală и TVA — как договор 2.5",
           "nu emite factură fiscală" in flat_terms and "nu este plătitor de TVA" in flat_terms
           and "contul de plată cu mențiunea „achitat”" in flat_terms)
    res.ok("условия § 8: проверка на сервере поставщика, файлы с GitHub, Inc., IP, подпись файла",
           all(x in flat_terms for x in ("la pornire și apoi la fiecare", "GitHub (GitHub, Inc.)", "adresa IP a clinicii",
                                         "semnătura digitală a furnizorului")))
    res.ok("условия § 9.2: техданные ПК в данных учётной записи — словами политики (без данных пациентов)",
           all(x in flat_terms for x in ("datele tehnice ale calculatoarelor", "versiunea programului", "canalul de actualizare",
                                         "identificator tehnic al calculatorului", "fără date ale pacienților")))
    res.ok("условия § 10: Asistență rapidă — по просьбе, код вводит клиника, представитель присутствует, без копирования",
           all(x in flat_terms for x in ("Asistență rapidă", "codul sesiunii îl introduce clinica", "prezent la calculator",
                                         "nu copiază", "niciun mijloc de acces de la distanță")))
    res.ok("условия § 15 и договор: адрес поставщика один", bool(addr.search(flat_terms)) and bool(addr.search(c))
           and addr.search(flat_terms).group(0) == addr.search(c).group(0), repr((addr.search(flat_terms), addr.search(c))))
    res.ok("условия § 16: счёт SMS читается с сервера; идентификатор — amprentă без пациента и визита",
           "soldul de SMS al clinicii de pe serverul furnizorului" in s16 and "amprentă tehnică" in s16
           and "nu se pot afla pacientul, numărul de telefon sau vizita" in s16)
    # Программа читает счёт SMS у любой клиники с принятой лицензией, и у Basic, и при выключенном модуле
    # (sms_loop.tick зовёт refresh_account без проверки варианта); к модулю привязан только опрос доставки.
    # Документ, говорящий «пока модуль включён» о счёте, обещает тишину, которой нет.
    acc = {"условия § 16": s16, "политика": flat_privacy, "декларация": decl, "Anexa 2": flows}
    desc = {name: " ".join((SITE / name).read_text(encoding="utf-8").split()) if (SITE / name).exists() else ""
            for name in ("descarca.html", "descarca-ru.html")}
    old_acc = re.compile(r"modulul este pornit, programul citește soldul|la clinicile cu Modulul SMS, citirea "
                         r"soldului|la fiecare 10 minute cât modulul este pornit|cât timp modulul SMS este pornit — "
                         r"pentru soldul|пока включён SMS-модуль — за остатком SMS")
    res.ok("счёт SMS — у всех клиник с лицензией, и у Basic; к модулю привязан только опрос доставки",
           all("(și în DentPilot™ Basic)" in x for x in acc.values()) and all(desc.values())
           and not any(old_acc.search(x) for x in (*acc.values(), *desc.values())),
           repr([k for k, x in {**acc, **desc}.items()
                 if old_acc.search(x) or (k in acc and "(și în DentPilot™ Basic)" not in x)]))
    # Способы оплаты картой — одна фраза mail.CARD_WAYS, те же — в условиях § 4.3, политике § 5 и FAQ программы;
    # сверка в обе стороны: способ, снятый в одном месте и забытый в другом, — обещание, которого банк не держит.
    known = ("Visa", "Mastercard", "Google Pay", "Apple Pay")
    named = [b for b in known if b in mail.CARD_WAYS]
    s4 = flat_terms.split("<h2>4. ", 1)[1].split("<h2>5. ", 1)[0] if "<h2>4. " in flat_terms else ""
    faq_path = ROOT / "bot" / "app" / "modules" / "settings" / "faq.py"
    faq = faq_path.read_text(encoding="utf-8") if faq_path.exists() else ""
    res.ok("оплата картой: способы названы (карта и хотя бы Google Pay), FAQ программы нашёлся",
           all(b in named for b in ("Visa", "Mastercard", "Google Pay")) and "Cum plătesc abonamentul?" in faq,
           str(named))
    for where, text in (("условия § 4", s4), ("политика § 5", flat_privacy), ("FAQ программы", faq)):
        res.check(f"оплата картой: {where} называет те же способы, что письмо и страница оплаты",
                  [b for b in known if b in text], named)
    # MIA названа на странице, в письме и в программе; условия держат её словами «altă metodă» — без них её обещать нельзя
    res.ok("MIA: названа среди способов, а условия § 4.3 оставляют место способу со страницы банка",
           mail.CARD_WAYS.endswith(" sau MIA") and "ori cu altă metodă afișată pe pagina băncii" in s4)
    res.ok("оплата картой: FAQ программы — фразой mail.CARD_WAYS и mail.CARD_SAFE",
           mail.CARD_WAYS in faq and mail.CARD_SAFE in faq)
    res.ok("условия § 4.3: страница банка, три двери, «не получает и не хранит», оговорки «dacă pagina oferă» нет",
           all(x in s4 for x in ("pagina de plată securizată a băncii maib", "butonul „Plătește acum”",
                                 "din contul clinicii", "din e-mailul cu nota de plată",
                                 "furnizorul nu le primește și nu le păstrează",
                                 "ori cu altă metodă afișată pe pagina băncii"))
           and "dacă pagina oferă" not in flat_terms)
    # двери (программа, письмо, кабинет) у пакета не перечислены намеренно: покупка пакета из
    # кабинета появится без новой версии условий
    res.ok("условия § 16.2: пакет SMS — теми же способами, что абонемент, без перечня дверей",
           "prin aceleași metode ca abonamentul" in s16 and "pe altă cale pusă la dispoziție de furnizor" in s16
           and "cu cardul, de pe pagina de plată DentPilot, sau prin transfer bancar" in s16)
    # Пакет, оплаченный дважды: сервер зачисляет ноту сам, возврат — по просьбе, пока SMS пакета не тронуты;
    # формулировка одна, в § 12.4 (§ 16 о возврате молчит, только «остаток не сгорает»).
    s12 = flat_terms.split("<h2>12. ", 1)[1].split("<h2>13. ", 1)[0] if "<h2>12. " in flat_terms else ""
    res.ok("условия § 12.4: пакет SMS — зачёт сразу, возврат по просьбе на условиях абонемента, если SMS не тронуты",
           "Pachetele de SMS plătite nu se restituie, cu excepția unei plăți făcute din greșeală sau de două ori" in s12
           and "pachetul astfel plătit se adaugă la soldul clinicii" in s12
           and "plata lui se restituie la cererea clinicii, în aceleași condiții ca mai sus" in s12
           and "dacă SMS-urile din acest pachet nu au fost folosite" in s12
           and s12.count("în cel mult 14 zile de la cerere") == 2)
    res.ok("условия: о возврате пакета говорит только § 12.4; § 16 — «остаток не сгорает», как и § 12.4",
           "restitu" not in s16 and "SMS-urile rămase nu expiră" in s16 and "SMS-urile rămase nu expiră" in s12)
    # имя банка — как у самого банка на сайте: BC „MAIB” SA
    res.ok("условия § 4.3 и политика § 5: банк назван полным именем BC „MAIB” SA, одинаково",
           "BC „MAIB” SA" in s4 and "BC „MAIB” SA" in flat_privacy and "B.C." not in s4 + flat_privacy)
    res.ok("письмо с нотой и страница оплаты: одна фраза; без карты подсказки нет",
           mail.CARD_WAYS in mail.card_lines("https://x/plata/1", 10) and mail.CARD_SAFE in mail.card_lines("u", 1)
           and mail.CARD_WAYS in views._buttons(True) and mail.CARD_SAFE in views._buttons(True)
           and mail.CARD_WAYS not in views._buttons(False, "Transfer bancar")
           and "pe pagina băncii maib" in views._steps(True) and "chiar aici" not in views._steps(True))
    pay = _part(flat_privacy, "la plata online, a băncii maib", "se face pe pagina băncii")
    res.ok("политика § 5: MIA названа, как на странице оплаты, и оставлено место другому способу",
           "MIA" in mail.CARD_WAYS and "cu MIA sau cu altă metodă afișată acolo" in pay)
    # Что приходит обратно от банка: номер, срок и CVV — никогда; имя плательщика и номер с маской
    # могут быть в уведомлении, сервер их не хранит (routes_pay._maib_callback читает один checkoutId)
    back = ("codul CVV", "nu ajung la furnizor", "numărul mascat al cardului sau numărul contului")
    res.ok("политика § 5 и Anexa 2: номер, срок и CVV не приходят; маска, счёт и имя из уведомления банка не хранятся",
           all(x in flat_privacy for x in back) and all(x in flows for x in back))
    res.ok("DPA 6.3: maib — вся оплата онлайн, а не только карта", "maib (plata online)" in dpa and "maib (plata cu cardul)" not in dpa)
    # maib: у платежа MIA в ответе senderIban, и документация не говорит, что он скрыт
    bank = maib.ours({"id": "c", "status": "Completed", "payer": {"name": "PLATITOR", "phone": "PLATITOR"},
                      "payment": {"status": "Executed", "paymentMethod": "MiaQr", "senderName": "PLATITOR", "senderIban": "PLATITOR"}})
    res.ok("политика § 5: имя, счёт и телефон плательщика до нашей базы не доходят",
           "sau numărul contului — pe acestea nu le păstrăm" in flat_privacy and bank["status"] == maib.STATUS_OK
           and "PLATITOR" not in repr(bank))
    # Подписанные документы кошельков не называют: способ появился или снят — подпись не трогаем
    res.ok("договор, Anexa 2 и DPA: кошельки не названы — «altă metodă afișată», отсылка к Anexa 1",
           not any(b in t for b in ("Google Pay", "Apple Pay", "MIA") for t in (c, dpa, flows))
           and "altă metodă afișată" in c and "altă metodă afișată" in flows
           and "dacă pagina oferă" not in c and "dacă pagina o oferă" not in flows)
    res.ok("Anexa 2: бота Telegram и записи пациентами в программе нет — «oprite» не обещает обратного",
           "nu are bot Telegram" in flows and "sunt oprite" not in flows)
    # Связь с аккаунтом Google клиники — только чтение, с ПК клиники прямо в Google: условия § 17, две строки
    # Anexa 2, договор кл. 5.3 и 5.7, политика § 6 говорят одно и то же. «Ничего не пишет» сказано про эту
    # связь, а не про программу: в календари врачей (§ 18) программа пишет. Интервал опроса — «din N în N
    # minute», а не «la fiecare N minute»: ту фразу сторож движка ищет у счёта SMS, и вторая копия спрятала
    # бы уход его строки.
    s17 = flat_terms.split("<h2>17. ", 1)[1].split("<h2>18. ", 1)[0] if "<h2>17. " in flat_terms else ""
    readonly = "nu scrie, nu modifică și nu șterge nimic"
    res.ok("§ 17 — Conectarea la Google Calendar: только чтение, мимо сервера, поставщик не уполномоченное лицо",
           s17.startswith("Conectarea la Google Calendar") and readonly in s17
           and "fără serverul furnizorului" in s17 and "nu este persoană împuternicită pentru" in s17
           and "rămâne disponibilă în toate variantele" in s17, s17[:60])
    res.ok("условия § 4: связь с Google — в Plus, Premium и пробном, переход на Basic — как у модуля SMS",
           "există în DentPilot™ Plus, în DentPilot™ Premium și în perioada de probă" in s4
           and "se oprește apoi; la fel și citirea Google Calendar" in s4)
    res.ok("Anexa 2: две строки связи клиники; запрос без данных пациентов и без технической личности",
           "Google Calendar: conectarea contului Google al clinicii" in flows
           and "Google Calendar: citirea evenimentelor" in flows
           and "nicio cerere nu conține date ale pacienților" in flows
           and "nici identitatea tehnică de la punctul 2" in flows
           and "într-un singur sens" in flows and readonly in flows)
    res.ok("договор: Google — в исчерпывающем перечне кл. 5.3 и кл. 5.7 (аккаунт клиники, поставщик не уполномоченное лицо)",
           "citirea calendarului ei Google (clauza 5.7)" in c and "<b>Google Calendar.</b>" in c
           and "nu este persoană împuternicită pentru aceste date" in c)
    limited = ("DentPilot's use of information received from Google APIs will adhere to",
               "Google API Services User Data Policy</a>, including the Limited Use requirements",
               "The use of information received from Google Workspace scopes will adhere to the Google User "
               "Data Policy, including the Limited Use requirements")
    res.ok("политика § 6: данные Google — права, хранение, отзыв, ИИ, Limited Use дословно",
           'id="google"' in privacy and "calendar.events.readonly" in flat_privacy and readonly in flat_privacy
           and "myaccount.google.com/connections" in flat_privacy and "inteligență artificială" in flat_privacy
           and all(x in flat_privacy for x in limited))
    res.ok("условия § 17, Anexa 2, политика: опрос Google одной фразой «din N în N minute»",
           all("din 10 în 10 minute" in t for t in (s17, flows, flat_privacy)))
    # Перенос в журнал — руками или, если клиника включила, автоматом: только события с узнанными врачом и
    # пациентом. Тексты не обещают «только руками»; SMS по записи из события — выбором клиники, и английская
    # часть политики, которую читает проверка Google, называет эту передачу.
    auto = "recunoaște medicul și pacientul"
    res.ok("§ 17, политика § 6 (RO, EN), Anexa 2 § 4: автоперенос по выбору клиники; SMS по такой записи названо",
           "mutarea automată" in s17 and auto in s17 and auto in flat_privacy
           and "recognizes the doctor and the patient" in flat_privacy
           and "în setarea filei „Google Calendar”" in flat_privacy
           and "passes through the developer's server, which does not keep it" in flat_privacy
           and "programul le mută și singur din calendarul ei Google" in flows
           and "mută manual" not in s17 + flat_privacy and "by hand" not in flat_privacy)
    # Календари врачей в Google (Premium): программа ПИШЕТ приёмы врача в календарь, который сама создала в
    # его аккаунте, — с ПК клиники прямо в Google. Подробность выбирает клиника; документы обязаны называть
    # одно и то же: кто включает, что уходит на каждом уровне, чего не уходит никогда, окно и срок.
    s18 = flat_terms.split("<h2>18. ", 1)[1].split("<h2>19. ", 1)[0] if "<h2>18. " in flat_terms else ""
    res.ok("условия § 4: три варианта; Premium — формулой облака; формулы Basic и Plus не тронуты",
           "<b>DentPilot™ Basic</b>, fără modulul SMS, <b>DentPilot™ Plus</b>, cu modulul SMS (secțiunea 16)" in s4
           and "<b>DentPilot™ Premium</b>, cu modulul SMS, calendarele medicilor în Google" in s4
           and "(secțiunea 18) și răspunsul pacientului prin link (secțiunea 19) — numai în DentPilot™ Premium" in s4,
           s4[:200])
    res.ok("условия § 4.2: в Premium — с новым файлом; с Premium — до конца периода, потом убираются все приёмы",
           "calendarele medicilor, răspunsul pacientului prin link și SMS-urile despre locurile eliberate — după ce noul "
           "fișier de licență ajunge în program" in s4
           and "La trecerea de la DentPilot™ Premium la altă variantă, calendarele medicilor se actualizează "
               "până la sfârșitul perioadei în curs" in s4
           and "apoi programul scoate din ele toate programările" in s4)
    res.ok("§ 18 — Calendarele medicilor în Google: только Premium, пробный не включает, мимо сервера, "
           "поставщик не уполномоченное лицо, оператор — клиника",
           s18.startswith("Calendarele medicilor în Google") and "În DentPilot™ Premium" in s18
           and "În perioada de probă funcția nu este inclusă" in s18
           and "fără serverul furnizorului" in s18 and "nu este persoană împuternicită pentru" in s18
           and "operator este clinica" in s18, s18[:60])
    levels = ("„doar ora” (implicit)", "„inițiale”", "„nume și serviciu”")
    res.ok("§ 18, Anexa 2, политика § 6: три уровня одними словами, умолчание — «doar ora»",
           all(w in t for w in levels for t in (s18, flows, flat_privacy)))
    res.ok("§ 18, Anexa 2, договор 5.8, политика: уровень с данными пациента — после предупреждения, "
           "выбор — в летописи программы",
           all("se consemnează în jurnalul programului" in t for t in (s18, flows, c, flat_privacy))
           and all("avertizare cu bifă" in t for t in (s18, flows, flat_privacy)) and "avertizare afișată de program" in c)
    never = ("IDNP-ul", "anamneza, diagnosticul", "planul de tratament și sumele", "la niciun nivel")
    res.ok("§ 18, Anexa 2, договор 5.8, политика: телефон, IDNP, анамнез, диагноз, план и суммы не уходят "
           "ни на одном уровне",
           all(w in t for w in never for t in (s18, flows, c, flat_privacy)))
    window = "de la 30 de zile în urmă până la 90 de zile înainte"
    res.ok("§ 18, Anexa 2, политика (RO, EN): окно календаря — 30 дней назад и 90 вперёд",
           all(window in t for t in (s18, flows, flat_privacy))
           and "from 30 days back to 90 days ahead" in flat_privacy)
    soon = "în cel mult 5 minute"
    res.ok("§ 18, Anexa 2, договор 5.8, политика (RO, EN): приём доезжает до календаря врача не дольше пяти минут",
           all(soon in t for t in (s18, flows, c, flat_privacy)) and "within 5 minutes" in flat_privacy)
    res.ok("§ 18: подключает Director или Recepție с ПК программы, врач входит сам; «Deconectează» удаляет "
           "календарь, отзыва у Google нет",
           "rolul Director sau Recepție" in s18 and "medicul intră el însuși în contul lui Google" in s18
           and "șterge calendarul din contul lui Google" in s18
           and "Programul nu cere Google retragerea accesului dat aplicației" in s18)
    # Без права календарь пустеет целиком: событие с именем, оставшееся у Google, стирание пациента уже не
    # достало бы — сверка в это время не ходит.
    gone = "toate programările, și pe cele trecute, și oprește actualizarea"
    res.ok("§ 18, Anexa 2, политика (RO, EN): право кончилось или режим чтения — из календаря уходят ВСЕ приёмы, "
           "и прошлые; связь хранится; стирание пациента доходит до календарей",
           all(gone in t for t in (s18, flows, flat_privacy)) and "calendarul rămâne gol" in s18
           and "removes all appointments, past ones included, from the calendar" in flat_privacy
           and "Legătura se păstrează" in s18 and "datele lui dispar și din calendarele medicilor" in s18
           and not any(w in t for w in ("programările viitoare", "future appointments")
                       for t in (s4, s18, flows, flat_privacy)))
    res.ok("Anexa 2: две строки календарей врачей; кнопки — словами программы; что читается обратно",
           "Google Calendar: conectarea calendarului unui medic" in flows
           and "Google Calendar: programările în calendarul medicului" in flows
           and all(b in flows for b in ("„Conectează Google”", "„Sincronizează acum”", "„Deconectează”"))
           and "numai în DentPilot Premium" in flows
           and "De la Google programul citește numai despre calendarul creat de el" in flows
           and "nu cere Google retragerea accesului aplicației" in flows)
    res.ok("Anexa 2 § 4: «ни один запрос без данных пациентов» — с оговоркой о календарях врачей; программа пишет "
           "только в свой календарь",
           "În afara memento-urilor SMS, a răspunsului pacientului prin link, a SMS-urilor despre locurile eliberate "
           "și a calendarelor medicilor în Google" in flows
           and "numai în calendarul creat de el în contul medicului" in flows
           and "Programările scrise în Google nu ajung la furnizor" in flows)
    res.ok("договор: три варианта (кл. 1.3), три исключения (5.2), перечень 5.3 и кл. 5.8 — клиника оператор, "
           "поставщик не уполномоченное лицо",
           "Programul se oferă în trei variante" in c and "cu șase excepții" in c
           and "scrierea programărilor în aceste calendare (clauza 5.8)" in c
           and "<b>Calendarele medicilor în Google.</b>" in c and "clinica răspunde ca operator" in c
           and c.count("nu este persoană împuternicită pentru aceste date") == 2)
    res.ok("«ничего не пишет в Google» — только о связи клиники: безусловных обещаний нет",
           "prin această conectare programul nu scrie nimic în Google" in c
           and "prin această conectare el nu scrie" in s17 and "Prin acest canal programul nu scrie" in flows
           and "prin această conectare, nu scrie" in flat_privacy
           and "nimic în Google și nu trimite" not in s17 and "nimic în calendarul Google" not in flows
           and "never writes, changes or deletes anything in Google Calendar" not in flat_privacy)
    res.ok("DPA: календари врачей случаем обработки не стали; отправленное клиникой в Google — не предмет DPA",
           "cinci și numai cinci" in dpa and "Google" not in dpa.split("cinci și numai cinci", 1)[1].split("</ul>", 1)[0]
           and "(contractul, clauza 5.8) nu trec prin furnizor" in dpa
           and "nu fac obiectul prezentului acord" in dpa
           and "datele pacienților nu părăsesc Republica Moldova" not in dpa)
    res.ok("политика § 6: календари врачей — право поимённо (RO, EN), что пишется, что читается, где ключ, "
           "как отключить",
           'id="google-medici"' in privacy and flat_privacy.count("<code>calendar.app.created</code>") == 2
           and "Ce scrie programul în Google" in flat_privacy
           and "Ce date Google primește programul și cum le folosește" in flat_privacy
           and flat_privacy.count("inteligență artificială") == 2
           and flat_privacy.count("train AI or machine learning models") == 2
           and flat_privacy.count("myaccount.google.com/connections</a>") == 4
           and "Doctors' calendars (DentPilot Premium)" in flat_privacy
           and "Programul nu cere Google retragerea accesului dat aplicației" in flat_privacy
           and "The program does not revoke the app's grant at Google" in flat_privacy
           and "The Limited Use statements above apply to this feature as well" in flat_privacy)
    res.ok("политика: модуль SMS и связь клиники — и в Premium",
           "odulul SMS (DentPilot™ Plus)" not in flat_privacy
           and "în DentPilot™ Plus, în DentPilot™ Premium și în perioada de probă" in flat_privacy
           and "In DentPilot Plus, DentPilot Premium and during the trial" in flat_privacy)
    # Образцы клиники: реестр и информирование называют Google получателем только по галочке клиники —
    # на уровне «doar ora» данных пациента у Google нет, и «передачи за рубеж нет» остаётся верным.
    modele = {n: " ".join((CLOUD / "app" / "assets" / "modele" / n).read_text(encoding="utf-8").split())
              for n in ("registru-prelucrare.html", "informare-pacienti.html")}
    res.ok("образцы клиники: галочка «Google Calendar» открывает получателя Google и передачу за рубеж",
           all('id="gcal-toggle"' in t and "body:not(.gcal) .gcal-only{display:none}" in t
               and "din afara Republicii Moldova" in t for t in modele.values())
           and '<span class="no-gcal">nu are loc</span>' in modele["registru-prelucrare.html"]
           and "fără dezvoltatorul programului" in modele["informare-pacienti.html"])
    # Ответ пациента по ссылке (Premium) — исключение из «данные пациентов не уходят»: одни факты в каждом документе
    # клиники. Срок ссылки = начало визита, поэтому «не получает время визита» сторож запрещает везде.
    link_docs = {"договор": c, "Anexa 2": flows, "DPA": dpa, "декларация": decl, "условия": flat_terms,
                 "политика": flat_privacy}
    s19 = flat_terms.split("<h2>19. ", 1)[1].split("<h2>20. ", 1)[0] if "<h2>19. " in flat_terms else ""
    acord_src = (ROOT / "bot" / "app" / "modules" / "patients" / "acord.py").read_text(encoding="utf-8")
    acord = " ".join(re.sub(r'"\s*\n\s*"', "", acord_src).split())     # строки листа склеены, как их видит пациент
    keep_days, keep_src = config.LINK_KEEP_DAYS, "config.LINK_KEEP_DAYS"
    gift, gift_src = config.SMS_PREMIUM_UNITS, "config.SMS_PREMIUM_UNITS"
    name_max = int(m.group(1)) if (m := re.search(r"\{1,(\d+)\}", sms.SENDER_RE.pattern)) else None  # имя отправителя
    res.ok("волна 2а: § 19 — Răspunsul pacientului prin link; канал назван в договоре (5.9), Anexa 2 (три строки), "
           "DPA, декларации, политике (#pacienti), образцах и листе на стойке",
           s19.startswith("Răspunsul pacientului prin link")
           and "<b>Răspunsul pacientului prin link.</b>" in c and "(clauza 5.9)" in c
           and all(f"Răspunsul pacientului prin link: {r}" in flows
                   for r in ("codul", "pagina pacientului", "preluarea răspunsurilor"))
           and "<b>răspunsul pacientului prin link</b>" in dpa
           and "<b>Răspunsul pacientului prin link.</b>" in decl
           and 'id="pacienti"' in privacy and "v.dentpilot.md" in flat_privacy
           and all('id="link-toggle"' in t and "body:not(.link) .link-only{display:none}" in t for t in modele.values())
           and "link de răspuns" in acord and "ссылка для ответа" in acord, s19[:80])
    left = {k: sorted(set(re.findall(r"(\d+) zile după (?:începutul )?vizit", t))) for k, t in link_docs.items()}
    left["образцы"] = sorted({n for t in modele.values() for n in re.findall(r"(\d+) zile după (?:începutul )?vizit", t)})
    left["лист RO"] = re.findall(r"la (\d+) zile după vizită", acord)
    left["лист RU"] = re.findall(r"через (\d+) дн(?:я|ей) после визита", acord)
    left["политика RU"] = sorted(set(re.findall(r"через (\d+) дн(?:я|ей) после начала визита", flat_privacy)))
    res.check(f"волна 2а: срок стирания кода и ответа — одно число во всех документах = {keep_src}",
              {k: v for k, v in left.items() if v != [str(keep_days)]}, {})
    # п. 6 декларации (места) повторяет эти слова — п. 5 сверяется сам, иначе его поломку прятал бы сосед
    decl5 = decl.split("<b>Răspunsul pacientului prin link.</b>", 1)[-1].split("<b>Locurile eliberate.</b>", 1)[0]
    res.ok("волна 2а: сервер не получает имя, врача, услугу; код не связан с номером; связь — только у клиники",
           all("legătura dintre cod și" in t.lower() for t in link_docs.values())
           and all("nu primește numele pacientului, medicul sau serviciul" in t
                   for t in (c, decl5, s19))
           and all("nu este legat pe server de numărul de telefon" in t for t in (c, flows, decl5, s19))
           and "nu leagă codul de numărul de telefon" in dpa)
    said_time = re.compile(r"nu (?:primește|cunoaște|află)[^.;]{0,90}\bor(?:a|ei) (?:programării|vizitei)", re.I)
    res.ok("волна 2а: «не получает время визита» не сказано нигде — срок ссылки = начало визита, сервер его знает",
           not any(said_time.search(t) for t in (*link_docs.values(), *modele.values(), acord))
           and all("(începutul vizitei" in t for t in (c, flows, dpa, decl, s19)))
    # Программа переносит запись сама только по «Mută automat» директора и просьбе пациента по ссылке:
    # фраза одна, дословно; безусловного «сама не переносит» не осталось нигде.
    moves = ("Programul nu anulează nicio programare; o mută singur numai la cererea pacientului prin link și numai "
             "dacă directorul clinicii a pornit din program mutarea automată pentru acest caz.")
    res.ok("волна 2а: ответ — отметка, не отмена: программа сама не отменяет, переносит — только по «Mută automat»",
           all(moves in t for t in (c, flows, dpa, decl, s19))
           and not any("nu anulează și nu mută singur" in t for t in (*link_docs.values(), *modele.values(), acord))
           and "nu anulează programarea" in flat_privacy and "не отменяет запись" in acord)
    res.ok("волна 2а: только Premium, выключено до галочки клиники; пробный и Plus — нет; уход с Premium — до конца "
           "периода",
           "În perioada de probă și în DentPilot™ Plus funcția nu este inclusă" in s19
           and "Funcția este oprită până o pornește clinica" in s19
           and "funcția lucrează până la sfârșitul perioadei în curs" in s19
           and "răspunsul pacientului prin link funcționează până la sfârșitul perioadei în curs" in s4
           and "(secțiunea 19) — numai în DentPilot™ Premium" in s4)
    res.ok("волна 2а: ответ — только нажатием, не открытием (превью мессенджеров)",
           "numai la apăsarea unui buton, nu la deschiderea paginii" in s19
           and "deschiderea paginii nu înregistrează niciun răspuns" in flows
           and "nu înregistrează nimic doar pentru că a fost deschisă" in flat_privacy)
    res.ok("волна 2а: текст со ссылкой и «Detaliat» — 2 сегмента; «încapă într-un segment» нет",
           "Textul cu link are întotdeauna 2 segmente" in s19
           and "textul „Detaliat” și textul cu link (secțiunea 19) au 2 segmente" in s16
           and "un memento cu link consumă 2 SMS" in faq
           and "să încapă într-un" not in flat_terms)
    res.ok("волна 2а: субобработчик по данным ссылки — Contabo (ЕС); SMS.MD хранит текст со ссылкой",
           "numai pentru datele răspunsului pacientului prin link" in dpa and "<b>Contabo GmbH</b>" in dpa
           and "Contabo GmbH" in s19 and "Contabo GmbH" in decl
           and "textul (inclusiv linkul, dacă există)" in flows and "cu linkul" in flat_privacy)
    res.ok("число исключений в декларации и в договоре — по названным функциям",
           "Excepțiile sunt cinci" in decl and "cu șase excepții" in c)
    res.ok("волна 2а: политика не ссылается на § 19 условий (политика может выйти раньше условий)",
           "secțiunea 19" not in flat_privacy and "secțiunile 16, 18 și 19" not in flat_privacy)
    # Формула Premium — одна: сервер (ноты, квитанции, письма, кабинет), условия § 4.1 и FAQ программы
    faq_flat = " ".join(re.sub(r'"\s*f?"', "", re.sub(r'"\s*\n\s*f?"', "", faq)).split())
    premium = tiers.WHAT[tiers.PREMIUM]
    res.ok("волна 2а: формула Premium — tiers.WHAT в условиях § 4.1, FAQ программы и письме вариантов",
           "răspunsul pacientului prin link" in premium
           and f"<b>DentPilot™ Premium</b>, {premium} (secțiunile 16, 18, 19 și 20)" in s4
           and f"<b>DentPilot Premium</b> {premium}" in faq_flat
           and f"DentPilot Premium, {premium}" in mail.variants(), premium)
    res.ok(f"волна 2а: {gift} SMS один раз при первой оплате Premium ({gift_src}) — § 16 и договор 2.2; § 4.1 — "
           "исключение из «SMS не входят»",
           f"La prima plată a variantei DentPilot™ Premium clinica primește, o singură dată, {gift} de SMS gratuit" in s16
           and "la prima plată a variantei DentPilot Premium (Anexa 1, secțiunea 16)" in c
           and "cele de la prima plată a variantei DentPilot™ Premium (secțiunea 16)" in s4)
    res.ok("волна 2а: своё имя — без оплаты года только при Premium на год; помесячно — платно, как Plus",
           "În DentPilot™ Premium plătit pe un an anul numelui nu se plătește separat" in s16
           and "la DentPilot™ Premium plătit pe o lună anul numelui se plătește, ca în DentPilot™ Plus" in s16
           and "funcționează până la sfârșitul perioadei Premium plătite" in s16
           and "Cererea scrisă a clinicii este necesară în toate cazurile" in s16
           and f"numele propriu al expeditorului (până la {name_max} caractere) nu se plătește separat" in s4
           and f"Numele propriu (până la {name_max} caractere)" in s16, str(name_max))

    # SMS о свободном месте и автоперенос (Premium): каждый документ клиники говорит одно и то же — что сервер знает
    # (день и час места) и чего нет, срок стирания, кто включает автоперенос, стоп-кран, потолки SMS, кто отвечает.
    s20 = flat_terms.split("<h2>20. ", 1)[1].split("<h2>21. ", 1)[0] if "<h2>20. " in flat_terms else ""
    offer_docs = {"договор": c, "Anexa 2": flows, "DPA": dpa, "декларация": decl, "условия § 20": s20,
                  "политика": flat_privacy}
    res.ok("выпуск В: § 20 — Locurile eliberate; канал назван в договоре (5.10), Anexa 2 (три строки), DPA, "
           "декларации (п. 6), политике (#oferta), образцах (offer-toggle) и листе на стойке",
           s20.startswith("Locurile eliberate: oferta prin SMS și mutarea automată")
           and "<b class=\"n\">5.10.</b> <b>Locurile eliberate.</b>" in c and "(clauza 5.10)" in c
           and all(f"Locurile eliberate: {r}" in flows
                   for r in ("codul", "pagina pacientului", "răspunsurile și mutarea"))
           and "<b>locurile eliberate</b>" in dpa and "<b>Locurile eliberate.</b>" in decl
           and 'id="oferta"' in privacy and "Предложение освободившегося места" in flat_privacy
           and all('id="offer-toggle"' in t and "body:not(.offer) .offer-only{display:none}" in t
                   for t in modele.values())
           and "SMS despre un loc eliberat" in acord and "SMS о свободном месте" in acord, s20[:80])
    res.ok("выпуск В: условная фраза о переносе — дословно в договоре (5.9 и 5.10), Anexa 2 (обе строки забора), "
           "DPA 3.1, декларации (п. 5 и 6), условиях § 19 и § 20",
           c.count(moves) == 2 and flows.count(moves) == 2 and dpa.count(moves) == 1 and decl.count(moves) == 2
           and moves in s19 and moves in s20, str({k: t.count(moves) for k, t in offer_docs.items()}))
    after = {k: sorted(set(re.findall(r"(\d+) zile după ora locului", t))) for k, t in offer_docs.items()}
    after["образцы"] = sorted({n for t in modele.values() for n in re.findall(r"(\d+) zile după ora\s+locului", t)})
    after["лист RO"] = re.findall(r"la (\d+) zile după ora locului", acord)
    after["лист RU"] = re.findall(r"через (\d+) дн(?:я|ей) после времени места", acord)
    after["политика RU"] = re.findall(r"через (\d+) дн(?:я|ей) после времени места", flat_privacy)
    res.check(f"выпуск В: срок стирания данных места — одно число везде, от времени места, = {keep_src}",
              {k: v for k, v in after.items() if v != [str(keep_days)]}, {})
    now_time = "ora la care pacientul este programat acum nu ajunge pe server"
    res.ok("выпуск В: сервер знает день и час места, но не нынешнее время записи пациента — сказано везде",
           all("ziua și ora locului" in t for t in offer_docs.values())
           and all(now_time in t for t in (c, dpa, decl, s20))
           and "ora la care pacientul este programat acum" in flows
           and "Ora la care sunteți programat acum nu ajunge pe server" in flat_privacy
           and "Время вашей нынешней записи на сервер не попадает" in flat_privacy
           and "fără ora la care sunteți programat acum" in modele["informare-pacienti.html"]
           and "fără ora la care pacientul este programat acum" in modele["registru-prelucrare.html"])
    # Пять пунктов окна «Am citit și accept» — слово в слово, как их видит директор (тексты § 4); со словами
    # самой программы список не сверяется — кандидат в константу программы и test_structure.
    window = (
        "Linkul poate fi apăsat de altă persoană decât pacientul (de exemplu, cine are telefonul lui). "
        "Programul nu știe cine a apăsat și mută programarea.",
        "Pacientul poate apăsa „Vreau acest loc” din greșeală. Programarea se mută în câteva secunde; "
        "după aceea pacientul o poate schimba doar sunând la clinică.",
        "SMS-ul despre mutare poate să nu ajungă (telefon închis, număr schimbat, rețea). "
        "Pacientul poate veni la ora veche. Starea SMS-ului se vede în „Mutări”.",
        "Programul nu mută singur dacă până la loc rămâne mai puțin de o oră, dacă pachetul SMS s-a terminat sau "
        "dacă DentPilot a oprit temporar mutarea automată. Atunci cererea rămâne la recepție, ca fără bifă.",
        "Răspunderea pentru programări rămâne a clinicii. Verificați zilnic „Mutări” din „Locuri eliberate”: "
        "fiecare mutare făcută de program este marcată „automat”.",
    )
    ack = s20.split("Clinica ia la cunoștință că:", 1)[1] if "Clinica ia la cunoștință că:" in s20 else ""
    res.ok("выпуск В: § 20 — пять пунктов окна «Am citit și accept» дословно и по порядку после "
           "«Clinica ia la cunoștință că:»",
           all(f"<li>{w}</li>" in ack for w in window)
           and [ack.find(w) for w in window] == sorted(ack.find(w) for w in window), ack[:120])
    res.ok("выпуск В: автоперенос включает только Director через «Am citit și accept»; летопись — кто, когда, "
           "редакция",
           "numai un utilizator cu rolul Director" in s20 and "bifează „Am citit și accept”" in s20
           and "consemnează în jurnalul lui cine a pornit mutarea automată, când și ediția textului acceptat" in s20
           and all("alegerea se consemnează în jurnalul programului: cine, când și ediția textului" in t
                   for t in (c, dpa)))
    stops = ("Mutarea automată este oprită temporar de DentPilot. Cererile pacienților ajung la recepție, ca fără bifă.",
             "SMS-urile despre locuri sunt oprite temporar de DentPilot. Locurile apar la recepție, ca până acum.")
    res.ok("выпуск В: стоп-кран поставщика — мера безопасности, для всех или одной клиники, две строки словами "
           "программы; напоминания и SMS о сделанном переносе не останавливает",
           "Ca măsură de securitate, furnizorul poate opri temporar, pentru toate clinicile sau pentru o singură "
           "clinică, mutarea automată și SMS-urile despre locuri" in s20
           and all(f"„{w}”" in s20 for w in stops)
           and "Ca măsură de securitate, furnizorul poate opri temporar, pentru toate clinicile sau pentru o singură "
           "clinică" in dpa
           and all("memento-urile și SMS-ul care anunță o mutare deja făcută nu se opresc" in t for t in (s20, dpa)))
    res.ok("выпуск В: потолки SMS о месте — 10 минут, по трое, часы клиники, ≥ 3 ч, 1 в день пациенту, 3 на запись, "
           "12 в день клинике (меняется в Setări › SMS)",
           all(w in s20 for w in ("la 10 minute după eliberarea locului", "câte trei pacienți deodată",
                                  "numai în orele de lucru ale clinicii", "până la loc rămân cel puțin 3 ore",
                                  "cel mult un SMS despre locuri pe zi", "cel mult 3 oferte pentru aceeași programare",
                                  "cel mult 12 SMS despre locuri pe zi", "o poate schimba din program")))
    res.ok("выпуск В: за записи, и перенесённые программой, отвечает клиника как оператор; поставщик — за работу "
           "функции по описанию (договор 8.1)",
           "Pentru programări, inclusiv pentru cele mutate de program, răspunde clinica, ca operator" in s20
           and "rămâne a clinicii, ca operator; furnizorul răspunde pentru funcționarea mutării automate conform "
           "descrierii din Anexa 1, secțiunea 20 (clauza 8.1)" in c)
    res.ok("выпуск В: только Premium, выключено до галочки; пробный, Plus и Basic — нет; уход с Premium — до конца "
           "периода",
           "În perioada de probă, în DentPilot™ Plus și în DentPilot™ Basic funcția nu este inclusă" in s20
           and "Funcția este oprită până o pornește clinica" in s20
           and "funcția lucrează până la sfârșitul perioadei în curs" in s20
           and "SMS-urile despre locurile eliberate și mutarea automată (secțiunea 20)" in s4
           and "SMS despre locurile eliberate și mutarea automată" in premium)
    res.ok("выпуск В: SMS о месте — 1 по-румынски, 2 по-русски (§ 20 и FAQ программы); «Nu mai doresc oferte» "
           "снимает галочку только у этой записи",
           "consumă din pachet 1 SMS în limba română și 2 în limba rusă" in s20
           and "un SMS despre un loc eliberat — 1 (în rusă — 2)" in faq_flat
           and "la programarea pentru care a venit SMS-ul" in s20
           and "numai la programarea pentru care a venit SMS-ul" in flows
           and "nu vă mai trimite oferte pentru această programare" in flat_privacy)
    res.ok("выпуск В: Contabo — субобработчик и для данных места; SMS о месте и о переносе — через SMS.MD",
           "numai pentru datele răspunsului pacientului prin link, ale locurilor eliberate" in dpa
           and "Contabo GmbH" in s20 and decl.count("Contabo GmbH") >= 2
           and "al SMS-urilor despre locurile eliberate și despre mutare" in flows)
    res.ok("выпуск В: политика не ссылается на § 20 условий (политика может выйти раньше условий)",
           "secțiunea 20" not in flat_privacy and "secțiunile 19 și 20" not in flat_privacy)


def _papers() -> dict:
    """Документы и образцы клиники одной строкой каждый: переносы внутри фраз не мешают сравнению."""
    papers = ROOT / "docs" / "dentpilot-2" / "contract"
    files = {"договор": papers / "contract.html", "Anexa 2": papers / "anexa-2.html", "DPA": papers / "dpa.html",
             "условия": SITE / "termeni.html", "декларация": SITE / "declaratie-195.html",
             "политика": SITE / "privacy.html",
             **{n: CLOUD / "app" / "assets" / "modele" / f"{n}.html"
                for n in ("informare-pacienti", "registru-prelucrare")}}
    return {k: " ".join(p.read_text(encoding="utf-8").split()) for k, p in files.items()}


def _part(text: str, start: str, stop: str) -> str:
    """Кусок документа от `start` до `stop`; нет любого из якорей — пусто, и проверка краснеет."""
    rest = text.partition(start)[2]
    return rest.split(stop, 1)[0] if stop in rest else ""


SIX = ("договор", "Anexa 2", "DPA", "условия", "декларация", "политика")
# что ещё не вышло, документ называет только рядом с оговоркой о версии программы
VERSIONED = re.compile(r"versiunea instalată a programului|al căror program are această funcție|"
                       r"programul clinicii are această funcție|в программе клиники есть эта функция", re.I)


def _unversioned(text: str, mark: str) -> list:
    """Где функция `mark` названа без оговорки: её нет ни в начале абзаца, ни перед словом, ни до конца фразы."""
    rule = "Această secțiune se aplică numai dacă versiunea instalată a programului are funcția"
    rows = (r for s in re.split(r"(?=<h2>)", text) if rule not in s
            for r in re.split(r"</tr>|</p>|</li>|</label>|</ul>|<ul>|<ol>", s))
    return [r[max(0, m.start() - 80):m.end() + 40] for r in rows for m in re.finditer(mark, r)
            if not VERSIONED.search(r[:260]) and not VERSIONED.search(r[max(0, m.start() - 700):m.start()])
            and not VERSIONED.search(re.split(r"(?<=[.;]) ", r[m.start():] + " ")[0])]


def suite_app_base(res: Result) -> None:
    """Приложение кабинета, счётчики ссылок и копии сервера: договор, Anexa 2, DPA и декларация говорят то же, что политика."""
    d = _papers()
    who = d["Anexa 2"]
    owners = sorted(set(push.HOSTS.values()))
    res.ok("документы приложения: Anexa 2 называет службы push — владельцы из push.HOSTS",
           f"serviciul de notificări al browserului telefonului — {', '.join(owners[1::-1])} sau {owners[2]}" in who
           and len(owners) == 3, str(owners))
    res.ok("документы приложения: текст уведомлений в Anexa 2 хранится push.KEEP_DAYS",
           f"răspunsul serviciului — cel mult {push.KEEP_DAYS} de zile" in who, str(push.KEEP_DAYS))
    kept = "precum și momentul trimiterii și al stării livrării și numele expeditorului"
    res.check("документы приложения: что остаётся на сервере о SMS — одними словами",
              [k for k in ("DPA", "условия", "декларация") if kept not in d[k]], [])
    res.ok("документы приложения: месячные числа ответов — без кодов, дня и данных пациентов",
           "numerele lunare ale răspunsurilor prin link" in who and "aceste numere nu conțin coduri" in d["DPA"])
    res.ok("документы приложения: копии базы сервера — на сервере и у поставщика, стёртое живёт до замены копий",
           "se fac zilnic, pe server și pe un calculator al furnizorului" in who
           and "copiile vechi sunt înlocuite de cele noi" in d["DPA"]
           and "copiile de rezervă ale serverului lui pot conține datele de la punctele" in d["декларация"])
    res.ok("документы приложения: части других авторов — по их лицензиям",
           "dacă licența unei componente dă drepturi mai largi, se aplică licența" in d["договор"])


# ключ или поле в памяти телефона пациента → слова о нём по-румынски и по-русски
KEPT_KEYS = {"dp-cereri": ("ultimelor cereri trimise", "у последних отправленных заявок"),
             "dp-city": ("orașul", "город"), "dp-lang": ("limba alese", "язык"),
             "dp-clinici": ("codul și denumirea clinicilor", "код и название клиник"),
             "dp-dev": ("un număr aleatoriu al dispozitivului", "случайный номер устройства"),
             "dp-scan-": ("până la închiderea filei — și faptul că scanarea a fost numărată",
                          "до закрытия вкладки — и то, что сканирование сосчитано"),
             "dp-vizite": ("în memoria browserului", "В памяти телефона визиты остаются")}
KEPT_FIELDS = {"c": ("și clinica, numărul aleatoriu", "— клиника, случайный номер"),
               "id": ("numărul aleatoriu, momentul", "случайный номер, время"),
               "at": ("momentul trimiterii", "время отправки"), "st": ("și starea ultimelor", "и состояние"),
               "zi": ("ziua și partea zilei cerute", "день и время дня"), "parte": ("ziua și partea zilei cerute", "день и время дня")}


# открытое поле заявки на сервере → слова о нём по-румынски и по-русски
SEEN = {"id": (r"numărul aleatoriu al cererii", r"случайный номер заявки"), "clinic_id": (r"\bclinica\b", r"клинику"),
        "at": (r"primirii", r"время получения"), "taken_at": (r"preluării", r"передачи её программе"),
        "answered_at": (r"schimbării stării", r"смены состояния"), "src": (r"de unde a(?:ți ajuns| venit)", r"откуда вы пришли"),
        "dev": (r"un număr aleatoriu al dispozitivului", r"случайный номер устройства"),
        "kid": (r"numărul cheii", r"номер ключа"), "st": (r"\bstarea (?:cererii|ei)\b", r"состояние заявки")}
# шифровка, вид, версия и порядок строки; остальное заполняют только брони
UNNAMED = {"enc", "ct", "kind", "v", "seq", "phone_id", "res", "a_enc", "a_ct"}
SENT = {"clinica": "clinic_id", "dev": "dev", "id": "id", "src": "src", "...box": "kid",
        "form": "marcajul tehnic al formularului, care nu se păstrează", "web": "поле-ловушка, у человека пустое"}


def _columns(table: str) -> list:
    """Столбцы таблицы сервера после всех шагов схемы."""
    con = sqlite3.connect(":memory:")
    for sql in (s for step in db.MIGRATIONS.values() for s in step if isinstance(s, str) and f"EXISTS {table}(" in s):
        con.execute(sql)
    got = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
    con.close()
    return got


def _phone_keeps(scripts) -> tuple[list, list]:
    """Ключи, которые скрипты пациента пишут в память телефона, и поля записи о заявке; неразобранное имя остаётся как есть."""
    keys, fields = set(), set()
    for text in scripts:
        const = dict(re.findall(r'\b([A-Z][A-Z_]*) = "([^"]*)"', text))
        for arg in re.findall(r"(?:\bput|\.setItem)\(\s*([^,]+?)\s*,", text):
            if arg != "key":
                keys.add(const.get(arg) or (m := re.match(r'"([^"]*)"', arg)) and m.group(1) or arg)
        for body in re.findall(r"\{ (id: [^{}]*?at: [^{}]*?) \}", text):
            fields |= set(re.findall(r"(?:^|, )(\w+)(?=:|,|$)", body))
        fields |= set(re.findall(r"\b(?:rec|was|top|r)\.(\w+) = ", text))
    return sorted(keys), sorted(fields)


def suite_app_cereri(res: Result) -> None:
    """Карточка, QR и заявки: сроки и обещания документов — из кода сервера и программы."""
    d = _papers()
    cited = {
        "договор": _part(d["договор"], "<b>Cererile de programare.</b>", "</p>"),
        "DPA": _part(d["DPA"], "cererea criptată — până când programul", "codul, răspunsurile și celelalte"),
        "условия": _part(d["условия"], "<h2>22. Cererile de programare</h2>", "</ol>"),
        "декларация": _part(d["декларация"], "<b>Cererile de programare.</b>", "</li>"),
        "политика": _part(d["политика"], 'id="cereri"', "</ul>"),
        "политика RU": _part(d["политика"], 'id="cereri-ru"', "</p>"),
        "реестр": _part(d["registru-prelucrare"], "Cereri de programare din aplicația DentPilot</h2>", "</table>"),
        "информирование": _part(d["informare-pacienti"], "Cererea trimisă din aplicația DentPilot", "</span>")}
    wait, opened, shut, block = (t.days for t in (plicuri.WAIT_FOR, plicuri.OPEN_FOR, plicuri.SHUT_FOR, plicuri.BLOCK_FOR))
    said = {k: sorted(set(re.findall(r"(\d+) (?:de zile|zile|дней|дня)", re.sub(r"cel mult 3 zile|24 de ore", "", t))))
            for k, t in cited.items()}
    want = sorted({str(n) for n in (wait, opened, shut, block)})
    res.check("документы заявок: сроки на сервере — plicuri.WAIT_FOR, SHUT_FOR, OPEN_FOR, BLOCK_FOR",
              {k: v for k, v in said.items() if [x for x in want if x not in v]}, {})
    res.check("документы заявок: шифровка, закрытая, открытая — каждому сроку своё слово",
              [k for k, t in cited.items() if "RU" not in k
               and not (re.search(rf"cel mult (?:după )?{wait} zile|după {wait} zile", t)
                        and re.search(rf"{shut} de zile\s+după închidere", t)
                        and re.search(rf"cel mult (?:la )?{opened} de zile\s+de la primire", t))], [])
    program = (ROOT / "bot" / "app" / "core" / "cereri.py").read_text(encoding="utf-8")
    keep = (m := re.search(r"^KEEP = timedelta\(days=(\d+)\)", program, re.M)) and m.group(1)
    res.ok("документы заявок: в программе закрытые заявки живут core.cereri.KEEP",
           f"În program cererile închise se șterg după {keep} de zile" in d["условия"]
           and f"cele închise se șterg după {keep} de zile" in d["Anexa 2"], str(keep))
    res.check("документы заявок: «сервер не может прочитать сохранённое» — в каждом документе",
              [k for k in (*SIX, "informare-pacienti") if "nu poate citi datele stocate" not in cited.get(k, d[k])
               and not (k == "DPA" and "serverul lui nu poate citi datele stocate" in d[k])], [])
    res.check("документы заявок: «никто не может прочитать» не обещано нигде",
              [k for k, t in d.items() if re.search(r"nimeni nu (?:le )?poate citi|никто не (?:с)?может прочитать", t, re.I)], [])
    res.check("документы заявок: страницу, которая шифрует, присылает тот же сервер — сказано",
              [k for k in SIX if not re.search(r"[Pp]agina (?:din telefon )?care face criptarea (?:este livrată|vine) de", d[k])], [])
    res.ok("документы заявок: якорь #cereri, на который ссылается форма",
           d["политика"].count('id="cereri"') == 1
           and "privacy.html#cereri" in (CLOUD / "app" / "cereri_page.py").read_text(encoding="utf-8"))
    res.ok("документы заявок: Anexa 2 — с версии, которая забирает заявки (views.CERERI_FROM)",
           f"({views.CERERI_FROM.rsplit('.', 1)[0]} și următoarele" in d["Anexa 2"], views.CERERI_FROM)
    res.ok("документы заявок: Anexa 2 — программа спрашивает сервер и при выключенных заявках",
           "și când clinica nu primește cereri, programul întreabă dacă ele au fost pornite" in d["Anexa 2"])
    script = (CLOUD / "app" / "assets" / "app" / "cerere.js").read_text(encoding="utf-8")
    last = (m := re.search(r"KEEP = (\d+)", script)) and m.group(1)
    mine = {"Anexa 2": _part(d["Anexa 2"], "Pe telefonul pacientului care folosește", "</li>"),
            "политика § 5": _part(d["политика"], "Pe telefonul pacientului aplicația ține minte", "</li>"),
            "политика": _part(d["политика"], "Ce rămâne în telefon:", "</li>")}
    said = ("Dacă aplicația are ecranul „Clinica mea”, pe telefon rămân și codul și denumirea clinicilor (una sau mai "
            "multe), iar la fiecare cerere — ziua și partea zilei cerute; le vede oricine folosește același telefon.",
            "cu butonul „Scoate clinica de pe telefon”; cererea rămâne la clinică.",
            "serverul nu primește prin acest ecran date noi despre")
    res.check("документы заявок: «Clinica mea» — память телефона, общий телефон и кнопка одними словами",
              [f"{k}: {w[:40]}" for k, t in mine.items() for w in said if w not in t], [])
    res.ok("документы заявок: «Clinica mea» по-русски — то же",
           all(w in cited["политика RU"] for w in ("Если в приложении есть экран «Моя клиника»", "код и название клиник", "день и время дня, которые вы просили",
                                                   "любой, кто пользуется этим телефоном", "«Убрать клинику с телефона»",
                                                   "новых данных о вас сервер через этот экран не получает")))
    mine["политика RU"] = cited["политика RU"]
    res.check("документы заявок: сколько заявок помнит телефон — KEEP страницы заявки, в каждом месте",
              [k for k, t in mine.items() if f"ultimelor cereri trimise (cel mult {last})" not in t
               and f"у последних отправленных заявок (не больше {last})" not in t], [])
    scripts = {f: (CLOUD / "app" / "assets" / "app" / f).read_text(encoding="utf-8") for f in ("cerere.js", "pacient.js", "mea.js", "vizite.js")}
    keys, fields = _phone_keeps(scripts.values())
    res.check("документы заявок: ключи памяти телефона в скриптах — все описаны, лишних в списке нет", keys, sorted(KEPT_KEYS))
    res.check("документы заявок: поля записи о заявке в телефоне — все описаны, лишних в списке нет", fields, sorted(KEPT_FIELDS))
    # о визитах документы говорят в своём пункте, не в пункте о заявках
    visits = {"Anexa 2": _part(d["Anexa 2"], "<b>Pagina „Vizitele mele”</b>", "</tr>"), "политика": _part(d["политика"], 'id="vizite"', "</ul>"),
              "политика RU": _part(d["политика"], 'id="vizite-ru"', "</p>")}
    res.check("документы: сохранённые визиты в памяти телефона названы там, где описана страница",
              [k for k, t in visits.items() if KEPT_KEYS["dp-vizite"]["RU" in k] not in t], [])
    words = [w for m in (KEPT_KEYS, KEPT_FIELDS) for k, w in m.items() if k != "dp-vizite"]
    res.check("документы заявок: что хранит телефон, названо в каждом документе",
              [f"{k}: {w}" for k, t in mine.items() for ro, ru in words for w in [ru if "RU" in k else ro] if w not in t], [])
    res.check("документы заявок: открытые поля заявки на сервере — все описаны, лишних в списке нет",
              sorted(_columns("app_in")), sorted(UNNAMED | set(SEEN)))
    res.check("документы заявок: о запрещённом устройстве сервер держит клинику, номер и срок",
              _columns("app_blocks"), ["clinic_id", "dev", "until"])
    sent = re.search(r"await post\(\{ (.*?) \}\)", scripts["cerere.js"]).group(1)
    res.check("документы заявок: поля запроса с телефона — все описаны, лишних в списке нет",
              sorted(p.split(":")[0].strip() for p in sent.split(",")), sorted(SENT))
    sees = {"договор": _part(cited["договор"], "datele necriptate și", ")"),
            "DPA": _part(_part(d["DPA"], "Datele cererilor de programare.", "</p>"), "Necriptate:", "; în jurnalul"),
            "условия": _part(cited["условия"], "El vede ", ", iar în jurnalul"),
            "декларация": _part(cited["декларация"], "el vede ", ", iar în jurnalul"),
            "политика": _part(cited["политика"], "Ce vede serverul:", "Adresa IP"),
            "политика RU": _part(cited["политика RU"], "Сервер видит", "; адрес IP"),
            "Anexa 2": _part(_part(d["Anexa 2"], "trimiterea de către pacient</b>", "</tr>"), "Necriptate:", "30 de zile"),
            "реестр": _part(cited["реестр"], "necriptate, pe server", "; în jurnalul"),
            "информирование": _part(d["informare-pacienti"], "Serverul mai vede", "jurnalul tehnic")}
    res.check("документы заявок: что видит сервер, названо в каждом документе",
              [f"{k}: {f}" for k, t in sees.items() for f, w in SEEN.items() if not re.search(w["RU" in k], t)], [])
    res.check("документы заявок: срок открытых полей — тот же, что у состояния, и назван в каждом документе",
              [k for k, t in cited.items()
               if not re.search(r"Starea cererii și datele ei necriptate|(?:datele\s+(?:necriptate|pe care le vede\s+serverul)|данные, которые видит сервер,) (?:și|и) (?:starea|состояние)", t)], [])
    res.ok("документы заявок: Anexa 2 — отметка формы, ответ программы и вопрос телефона идут с номером заявки",
           all(w in d["Anexa 2"] for w in (SENT["form"], "numărul aleatoriu și starea fiecărei cereri",
                                           "numărul aleatoriu al cererii marcate", "telefonul o cere după numărul aleatoriu al cererii")))
    res.ok("документы заявок: ключ клиники в копию не едет — сказано и так и есть",
           "care nu intră în copiile de rezervă" in d["Anexa 2"]
           and "app-key" not in (ROOT / "bot" / "app" / "core" / "backup.py").read_text(encoding="utf-8"))
    s21 = _part(d["условия"], "<h2>21. ", "<h2>22. ")
    shown = {"условия": s21, "политика": _part(d["политика"], "Fișa clinicii în catalog:", "</li>"),
             "Anexa 2": _part(d["Anexa 2"], "fișa este publică: o vede oricine", "</td>")}
    res.check("документы заявок: карточку показывает приложение, каталога на dentpilot.md нет",
              [k for k, t in shown.items() if "aplicația DentPilot (cloud.dentpilot.md)" not in t or "pe dentpilot.md" in t], [])
    pages = [" ".join((SITE / f).read_text(encoding="utf-8").split()) for f in ("descarca.html", "descarca-ru.html")]
    res.ok("«Descarcă» RO и RU: заявки на сервере зашифрованы, срок plicuri.WAIT_FOR, что шлёт и забирает программа",
           f"până le preia programul, cel mult {wait} zile. Serverul nu poate citi cererile stocate." in pages[0]
           and "cheia publică a clinicii și starea cererilor și preia cererile criptate" in pages[0]
           and f"не дольше {wait} дней. Сервер не может прочитать сохранённые заявки." in pages[1]
           and "открытый ключ клиники и состояние заявок и забирает заявки" in pages[1])
    res.ok("документы заявок: каталог — проверка до показа, без отзывов и цен, место не продаётся",
           "verifică fișa înainte de prima afișare" in s21 and "locul în listă nu se cumpără" in s21
           and "nu conține recenzii, note sau prețuri" in s21 and "fără a identifica vizitatorii" in s21)
    res.check("документы заявок: образцы клиники — галочка cereri-toggle",
              [k for k in ("informare-pacienti", "registru-prelucrare") if 'id="cereri-toggle"' not in d[k]
               or "body:not(.cereri) .cereri-only{display:none}" not in d[k] or "classList.add('cereri')" not in d[k]], [])
    sheet = " ".join(re.sub(r'"\s*\n\s*"', "", (ROOT / "bot" / "app" / "modules" / "patients" / "acord.py")
                            .read_text(encoding="utf-8")).split())
    res.check("документы заявок: лист на стойке — с модулем SMS и без него, на двух языках",
              (sheet.count("ea a ajuns la clinică criptată"), sheet.count("она пришла в клинику зашифрованной"),
               sheet.count("{cerere}{rest} doar instituțiilor abilitate"), sheet.count("{cerere}{rest} переданы только уполномоченным органам"),
               sheet.count('"ro": ("Datele pot fi transmise", "În rest, datele pot fi transmise")'),
               sheet.count('"ru": ("Данные могут быть", "В остальном данные могут быть")')), (1, 1, 2, 2, 1, 1))
    res.ok("документы заявок: лист на стойке говорит о них, только когда раздел у клиники есть",
           '.replace("{cerere}", _T_CERERE[lang] if cereri.shown() else "")' in sheet)
    res.ok("документы заявок: политика не ссылается на новые разделы условий",
           not re.search(r"secțiun(?:ea|ile) 2[1-9]", d["политика"]))


def suite_app_law(res: Result) -> None:
    """Слова, без которых Закон 195/2024 договор с обработчиком (art. 28) и информирование (art. 13) не признаёт."""
    d = _papers()
    dpa = d["DPA"]
    clause = {n: _part(dpa, f'<b class="n">{n}.</b>', "</p>") for n in ("3.4", "4.1", "4.2", "4.5", "4.7", "4.8")}
    must = {"3.4": ["informează clinica imediat"],
            "4.1": ["înainte de prelucrare, cu excepția", "clauzele 6.1 și 6.2", "în scris, la confidențialitate"],
            "4.2": ["cerute de art. 32"], "4.5": ["art. 32–36", "evaluarea impactului și consultarea prealabilă"],
            "4.7": ["audituri și inspecții", "auditor mandatat de ea"],
            "4.8": ["să le șteargă de pe server", "înlocuite de altele mai noi"]}
    res.check("документы, закон 195: DPA — обязательные слова art. 28 (3) в своих пунктах",
              [f"{n}: {w}" for n, words in must.items() for w in words if w not in clause[n]], [])
    res.ok("документы, закон 195: DPA — субобработчик по договору с теми же обязанностями, отвечает поставщик (art. 28 (4))",
           "un contract scris de prelucrare a datelor, cu aceleași obligații" in (six := _part(dpa, '<b class="n">6.1.</b>', "</p>"))
           and "rămâne pe deplin răspunzător" in six and "propriile condiții de protecție" not in dpa)
    res.ok("документы, закон 195: DPA не обещает о хостинге больше, чем его договор — доступ и проверка",
           "nu prelucrează conținutul" not in dpa and "nu folosește datele în scop propriu" in dpa
           and "se face prin furnizor, în condițiile contractului lui cu fiecare" in six)
    ro, ru = _part(d["политика"], 'id="cereri"', "</ul>"), _part(d["политика"], 'id="cereri-ru"', "</p>")
    paper, reg = d["informare-pacienti"], d["registru-prelucrare"]
    rights = ("acces", "rectificare", "ștergere", "restricționare", "opoziție", "portabilitate", "plângere")
    rights_ru = ("доступ", "исправление", "удаление", "ограничение обработки", "возражение", "перенос данных", "жалоба")
    seven = _part(paper, "<h2>7. Drepturile dvs.</h2>", 'class="sign"')
    nine = _part(d["политика"], "<h2>9. Drepturile dvs.</h2>", "</p>")
    res.check("документы, закон 195: права пациента названы все — политика RO и RU, § 9, информирование",
              {"политика": [r for r in rights if r not in ro], "политика RU": [r for r in rights_ru if r not in ru],
               "§ 9": [r for r in rights if r not in nine], "информирование": [r for r in rights if r not in seven]},
              {"политика": [], "политика RU": [], "§ 9": [], "информирование": []})
    res.ok("документы, закон 195: согласие на звонок можно отозвать, заявка не обязательна — RO, RU, информирование",
           "îl puteți retrage oricând" in ro and "Nu sunteți obligat" in ro and "можно отозвать в любой момент" in ru
           and "вы не обязаны" in ru and "retragerea acordului de a fi sunat" in seven and "nu este obligatorie" in seven)
    res.ok("документы, закон 195: основание заявки и причины о здоровье — политика, информирование, реестр",
           "la solicitarea dvs., înainte de încheierea contractului" in ro and "до заключения договора" in ru
           and "îl stabilește clinica" in ro and "определяет клиника" in ru
           and all(re.search(r'<span class="fill(?: long)?">[^«<]*art\. 9 alin\. \(2\) lit\. h\)', t) for t in (paper, reg)))
    kept = "copii{} de rezervă până când sunt înlocuite de altele mai noi, iar cererile criptate rămân criptate și acolo"
    res.check("документы, закон 195: стёртое живёт в копиях сервера — одними словами",
              [k for k, t in (("политика", ro), ("информирование", paper), ("реестр", reg))
               if kept.format("le ei") not in t] + ([] if "пока их не заменят более новые" in ru else ["политика RU"]), [])
    res.ok("документы, закон 195: чьи данные, если заявку послал другой, и что видит сервер — информирование и реестр",
           "avem aceste date de la acea persoană" in paper
           and all("un număr aleatoriu al dispozitivului" in t for t in (paper, reg)))
    moved = _part(_part(reg, "Cereri de programare din aplicația DentPilot</h2>", "</table>"), "Transfer în străinătate", "</tr>")
    res.ok("документы, закон 195: реестр называет государство и откуда оно известно (art. 30 (1) e)",
           "Uniunea Europeană; centru de date Contabo France SAS, Lauterbourg, Franța, conform Anexei 3" in moved
           and "«" not in moved, moved)
    res.check("документы, закон 195: город и страна сервера — только в реестре, «данные не покинут ЕС» не обещано",
              [k for k, t in d.items() if (k != "registru-prelucrare" and re.search(r"Lauterbourg|Franța|Франци", t))
               or re.search(r"nu (?:părăsesc|ies|vor ieși|pleacă)[^.]{0,40}Uniun|(?:numai|doar|exclusiv) în Uniunea", t)], [])
    res.check("документы, закон 195: у Contabo GmbH названа страна фирмы — DPA, политика, информирование",
              [k for k in ("DPA", "политика", "informare-pacienti")
               if not re.search(r"Contabo GmbH(?:</b>)? \(Germania\)[^.]{0,60}centru de date din Uniunea Europeană", d[k])], [])
    res.ok("документы, закон 195: реестр — статья и контакты оператора",
           "conform art. 30 din Legea nr. 195/2024" in reg and "art. corespunzător" not in reg
           and all(f'data-k="{f}"' in reg for f in ("name", "idno", "address", "phone")))
    sheet = " ".join(re.sub(r'"\s*\n\s*"', "", (ROOT / "bot" / "app" / "modules" / "patients" / "acord.py")
                            .read_text(encoding="utf-8")).split())
    res.check("документы, закон 195: лист на стойке называет те же права на двух языках",
              [w for w in ("<b>restricționare</b>", "<b>portabilitate</b>", "<b>ограничение обработки</b>",
                           "<b>перенос данных</b>") if sheet.count(w) != 1], [])


# бронь часа без пациента: такой функции в программе нет, бумаги не должны её описывать
REZERVARE = (r"[Rr]ezerv\w+ (?:și orele ocupate |făcute |unei ore |orei |numai ore )?de pe (?:telefo|acel telefon)"
             r"|or(?:e|ele|elor) ocupate|pentru rezervări|[Rr]ezervă (?:o oră|ore)|брон[ьи]")


def suite_app_rezervari(res: Result) -> None:
    """Прежней брони часа с телефона нет ни в одной бумаге, а договор и DPA не ссылаются на § 23 условий: он меняется позже них."""
    d = _papers()
    old = d.pop("условия")
    d |= {n: " ".join(p.read_text(encoding="utf-8").split()) for n, p in (
        ("lista-verificare", CLOUD / "app" / "assets" / "modele" / "lista-verificare.html"),
        ("descarca", SITE / "descarca.html"), ("descarca-ru", SITE / "descarca-ru.html"))}
    res.check("документы: прежней брони часа с телефона нет ни в бумагах, ни в образцах, ни на «Descarcă»",
              {k: b for k, t in d.items() if (b := [t[max(0, m.start() - 40):m.end() + 40] for m in re.finditer(REZERVARE, t)])}, {})
    res.ok("документы: в условиях прежняя бронь — только с оговоркой о версии программы", not _unversioned(old, REZERVARE))
    res.check("документы: на § 23 условий бумаги не ссылаются, о телефонах говорит отдельное соглашение",
              [k for k in ("договор", "Anexa 2", "DPA", "декларация", "политика")
               if re.search(r"secțiun\w+ (?:\d+(?:, | și |–))*23\b", d[k])], [])
    gaps = {}
    for k in ("договор", "DPA"):
        nums = [tuple(map(int, n)) for n in re.findall(r'<b class="n">(\d+)\.(\d+)\.</b>', d[k])]
        gaps[k] = [b for a, b in zip([(0, 0), *nums], nums) if b not in ((a[0], a[1] + 1), (a[0] + 1, 1))]
    res.check("документы: пункты договора и DPA идут подряд", gaps, {"договор": [], "DPA": []})
    res.ok("документы: ссылка DPA на пункт договора о лаборатории верна",
           (m := re.search(r"secțiunea 24; contractul, clauza (\d+\.\d+)\)", d["DPA"])) is not None
           and f'<b class="n">{m[1]}.</b> <b>Răspunsul laboratorului prin link.</b>' in d["договор"])


def suite_app_laborator(res: Result) -> None:
    """Ответ лаборатории по ссылке: кода ещё нет — оговорка, числа и «пациента на сервере нет»."""
    d, mark = _papers(), r"[Ll]aborator"
    res.check("документы, лаборатория: до выхода — только с оговоркой о версии программы",
              {k: b for k, t in d.items() if (b := _unversioned(t, mark))}, {})
    res.check("документы, лаборатория: названы в договоре, анексах, условиях, декларации и политике",
              [k for k in SIX if not re.search(mark, d[k])], [])
    where = {"договор": _part(d["договор"], "<b>Răspunsul laboratorului prin link.</b>", "</p>"),
             "декларация": _part(d["декларация"], "<b>Răspunsul laboratorului prin link</b>", "</li>"),
             "условия": _part(d["условия"], "Răspunsul laboratorului prin link</h2>", "</ol>")}
    res.check("документы, лаборатория: сервер не получает пациента, врача и описания работы; стирание через 3 дня",
              [k for k, t in where.items() if not ("numele pacientului, medicul sau descrierea lucrării" in t
                                                   and "la 3 zile după închidere" in t)], [])


def suite_app_pagina(res: Result) -> None:
    """«Vizitele mele» вместо отдельной страницы ответа: видят все, отвечает Premium, начало визита сервер прочесть может."""
    d, mark = _papers(), (r"„Vizitele mele”|„Întârzii”|„Întârzie ~20|· pacient”|«Мои визиты»|"
                          r"«Опаздываю»|180 de zile|180 дней")
    res.check("документы, «Vizitele mele»: до выхода — только с оговоркой о версии программы",
              {k: b for k, t in d.items() if (b := _unversioned(t, mark))}, {})
    parts = {"договор": _part(d["договор"], "<b>Pagina „Vizitele mele”.</b>", "</p>"),
             "Anexa 2": _part(d["Anexa 2"], "<b>Pagina „Vizitele mele”</b>", "</tr>"),
             "DPA": _part(d["DPA"], '<b class="n">2.5.</b>', "</p>"),
             "условия": _part(d["условия"], "<b>Pagina „Vizitele mele”.</b>", "</ol>"),
             "декларация": _part(d["декларация"], "linkul deschide în locul ei pagina „Vizitele mele”", "</li>"),
             "политика": _part(d["политика"], 'id="vizite"', "</ul>"),
             "политика RU": _part(d["политика"], 'id="vizite-ru"', "</p>")}
    ro = {k: t for k, t in parts.items() if k != "политика RU"}
    res.check("документы, «Vizitele mele»: день и час визита названы прямо в каждом документе",
              [k for k, t in parts.items() if not re.search(r"ziua și ora|день и час", t)], [])
    res.check("документы, «Vizitele mele»: начало визита не зашифровано, сервер прочесть его может — сказано",
              [k for k, t in parts.items()
               if not re.search(r"nu (?:este|sunt) criptate?:? (?:și )?serverul (?:le|îl) poate citi|"
                                r"не зашифрованы, и сервер прочесть их может", t)], [])
    res.check("документы, «Vizitele mele»: «сервер не может прочитать» к визитам не применено",
              [k for k, t in parts.items() if re.search(r"serverul (?:lui )?nu (?:le |îl )?poate citi|сервер не может прочитать", t)], [])
    # условия живут по своей дате: их слова о кнопках и коде на экране меняются вместе с ней
    now = {k: t for k, t in parts.items() if k != "условия"}
    res.check("документы, «Vizitele mele»: отвечать — только Premium и только после SMS со ссылкой",
              [k for k, t in now.items() if "Premium" not in t or re.search(r"din ajunul|накануне", t) or not re.search(
                  r"după memento-ul SMS cu linkul vizitei|после SMS-напоминания со ссылкой на визит", t)], [])
    ways = {**now, "DPA": _part(d["DPA"], "Pentru pagina „Vizitele mele”, dacă versiunea", "Pentru cererile de programare")}
    res.check("документы, «Vizitele mele»: у стойки — талон и ссылка в сообщении, не код на экране",
              [k for k, t in ways.items() if not re.search(r"talon\w+ vizitei|талона визита", t)
               or not re.search(r"mesaj\w+ (?:pe care recepția îl trimite|cu linkul vizitei)|linkul trimis de recepție|"
                                r"по ссылке, которую прислала регистратура", t)
               or re.search(r"pe ecran|arat\w+ (?:de )?recepți|показала регистратура", t)], [])
    res.check("документы, «Vizitele mele»: визит из заявки — только если пациент при отправке выбрал хранить",
              [k for k in ("договор", "Anexa 2", "политика", "политика RU") if not re.search(
                  r"la trimitere (?:ați ales )?să păstr|a ales la trimitere să păstreze vizitele|"
                  r"при отправке вы решили хранить визиты", parts[k])], [])
    left = {"политика": _part(d["политика"], "<b>Ce rămâne în telefon:</b>", "</li>"),
            "политика § 5": _part(d["политика"], "Pe telefonul pacientului aplicația ține minte", "</li>"),
            "политика RU": _part(d["политика"], "Cookie для пациентов не используются", "</p>"),
            "Anexa 2": _part(d["Anexa 2"], "Pe telefonul pacientului care folosește aplicația rămân numai", "</li>")}
    res.check("документы, «Vizitele mele»: перечень «что остаётся в телефоне» называет хранимые визиты",
              [k for k, t in left.items() if not re.search(
                  r"rămân și ele, cu numărul aleatoriu al telefonului.*În afară de cele descrise|"
                  r"остаются и они, вместе со случайным номером телефона.*Кроме описанного там", t)], [])
    res.check("документы, «Vizitele mele»: видеть визиты — во всех вариантах",
              [k for k in ("договор", "Anexa 2", "условия", "декларация") if "toate variantele" not in parts[k]]
              + [k for k in ("DPA",) if "„Vizitele mele”, în toate variantele programului" not in d[k]], [])
    res.check("документы, «Vizitele mele»: в телефоне — только по выбору пациента",
              [k for k, t in parts.items() if not re.search(r"alege(?:ți)? singur|a ales singur|вы сами это выбрали", t)], [])
    days = str(config.LINK_KEEP_DAYS)
    terms = {**ro, "DPA": _part(d["DPA"], '<b class="n">3.2.</b>', "</p>"), "декларация": _part(d["декларация"], "<b>Răspunsul pacientului prin link.</b>", "</li>")}
    res.check("документы, «Vizitele mele»: код — LINK_KEEP_DAYS после начала визита, номер телефона — 180 дней без визитов",
              [k for k, t in terms.items() if f"la {days} zile după începutul vizitei" not in t or "180 de zile" not in t]
              + ([] if f"через {days} дня после начала визита" in parts["политика RU"] and "180 дней" in parts["политика RU"]
                 else ["политика RU"]), [])
    res.check("документы, «Vizitele mele»: прошедший визит виден в телефоне LINK_KEEP_DAYS, как код",
              [k for k, t in {**parts, "informare-pacienti": d["informare-pacienti"]}.items() if not re.search(
                  rf"mai (?:vede|văd)(?: pe telefon| acolo)? {days} zile după începutul|виден ещё {days} дня после его начала", t)], [])
    res.check("документы, «Vizitele mele»: отказ от хранения — кнопкой на странице, номер стирается сразу",
              [k for k, t in {**parts, "informare-pacienti": d["informare-pacienti"]}.items() if not re.search(
                  r"(?:buton(?:ul)? de pe pagină.{0,70}imediat de pe server|imediat,.{0,60}butonul de pe pagină)|"
                  r"кнопкой на странице: .{0,60}сразу удалится с сервера", t)]
              + [k for k in ("DPA", "registru-prelucrare") if "sau până când pacientul renunță la păstrare" not in d[k]], [])
    res.check("документы, «Vizitele mele»: клиника любого варианта выключает страницу галочкой в программе",
              [k for k in SIX if "cu o bifă din setările programului" not in d[k]]
              + ([] if "отключить страницу галочкой в настройках программы" in parts["политика RU"] else ["политика RU"]), [])
    moved = {k: parts[k] for k in ("договор", "Anexa 2", "условия", "политика", "политика RU")}
    res.check("документы, «Vizitele mele»: после переноса — новый час, прежний ответ не действует",
              [k for k, t in moved.items() if not re.search(r"ora nouă, iar răspunsul dat pentru ora veche nu mai este valabil|"
                                                            r"новый час, а ответ на прежний час больше не действует", t)], [])
    res.check("документы, «Vizitele mele»: прежней «pagina extinsă» не осталось",
              [k for k, t in d.items() if re.search(r"[Pp]agin\w+ extins", t)], [])
    res.ok("документы, «Vizitele mele»: пока её нет, у страницы ответа часа визита нет",
           "fără ora vizitei și fără numele pacientului" in d["условия"]
           and "fără ora vizitei și fără numele pacientului" in d["Anexa 2"]
           and "până atunci linkul deschide pagina descrisă la punctele 1–4" in d["условия"])
    res.check("документы, «Vizitele mele»: образцы клиники — галочка vizite-toggle",
              [k for k in ("informare-pacienti", "registru-prelucrare") if 'id="vizite-toggle"' not in d[k]
               or "body:not(.vizite) .vizite-only{display:none}" not in d[k] or "classList.add('vizite')" not in d[k]], [])


def suite_app_ora(res: Result) -> None:
    """Выбор часа по ссылке: свободные часы сервер прочесть может, и документы это говорят."""
    d, mark = _papers(), r"(?<!la )[Oo]r[aă] aleas[aă]|trei ore libere|[Ll]inkul de control|linkul din reamintirea|altă oră pe pagină|ссылке на контроль|orele libere"
    res.check("документы, выбор часа: до выхода — только с оговоркой о версии программы",
              {k: b for k, t in d.items() if (b := _unversioned(t, mark))}, {})
    res.check("документы, выбор часа: названы в договоре, анексах, условиях, декларации и политике",
              [k for k in SIX if not re.search(mark, d[k])], [])
    res.check("документы, выбор часа: часы не зашифрованы — сервер их прочесть может",
              [k for k in SIX if not re.search(r"nu sunt criptate[:;]? ?(?:și )?serverul le poate citi", d[k])], [])
    res.ok("документы, выбор часа: только Premium, выключено до галочки; в состав варианта до выхода не входит",
           "Funcția există numai în DentPilot™ Premium și este oprită până o pornește clinica" in d["условия"]
           and "ora aleasă" not in tiers.WHAT[tiers.PREMIUM])


COPIE = r"[Cc]opi[ea] pe serverul DentPilot"
# чего об устройстве обещать нельзя: страница телефона приходит с того же сервера, а место данных выбирает хостер
TOO_MUCH = (r"nimeni nu (?:le |o )?(?:poate|va putea) (?:citi|vedea)", r"nu (?:o |le )?poate citi niciodată",
            r"nu (?:părăsesc|părăsește|ies|iese|pleacă)[^.]{0,40}Uniun", r"(?:numai|doar|exclusiv) în Uniunea",
            r"(?:ștergerea|scoaterea) pictogramei[^.]{0,30} șterge (?:toate )?datele", r"никто не (?:может|сможет) прочитать",
            r"complet (?:sigur|securizat)")


def _flat(path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def suite_copie(res: Result) -> None:
    """Копия на сервере: приложение к договору, политика, декларация, страницы скачивания, образцы клиники."""
    papers, models = ROOT / "docs" / "dentpilot-2" / "contract", CLOUD / "app" / "assets" / "modele"
    act = _flat(papers / "acord-copie-server.html") if (papers / "acord-copie-server.html").is_file() else ""
    if not res.ok("копия: приложение к договору на месте", "ACORD" in act and "13.4." in act):
        return
    clause = {n: _part(act, f'<b class="n">{n}.</b>', "</p>") for n in re.findall(r'<b class="n">(\d+\.\d+)\.</b>', act)}
    res.ok("копия: дата приложения — пустое место, до подписи её нет",
           act.count("____________") == 2 and not re.search(r"\d\d\.\d\d\.20\d\d", act)
           and "PROIECT" not in act and not re.search(r"[А-Яа-яЁё]", act))
    must = {"1.2": ["persoană împuternicită"], "3.1": ["numai la instrucțiunile documentate"],
            "3.3": ["o informează imediat"], "4.1": ["în scris, la confidențialitate"],
            "7.1": ["Contabo GmbH"], "7.2": ["cu aceleași obligații", "pe deplin răspunzător"],
            "7.3": ["art. 44 alin. (2)"], "7.4": ["cel puțin 30 de zile înainte", "se poate opune"],
            "8.1": ["fără întârziere nejustificată"], "9.2": ["art. 32–36", "evaluare a impactului"],
            "10.2": ["între ștergere și returnare"], "11.1": ["audituri și inspecții", "auditor mandatat"]}
    res.check("копия: приложение — обязательные слова art. 28 в своих пунктах",
              [f"{n}: {w}" for n, words in must.items() for w in words if w not in clause.get(n, "")], [])
    res.ok("копия: приложение отступает от договора, условий, Anexa 2 и DPA только для копии и её телефонов",
           all(w in clause["1.3"] for w in ("Contractul de licență", "Anexa 3", "Termenilor și condițiilor", "Anexei 2",
                                            "numai pentru copie", "numai în cazurile din Anexa 2", "pentru clinica fără opțiune se aplică întocmai")))
    res.ok("копия: «хранится зашифрованной» — и тут же, что страницу телефона даёт тот же поставщик",
           "Copia se păstrează criptată." in clause["5.1"] and "nu poate citi copia stocată" in clause["6.2"]
           and "livrată de același furnizor" in clause["6.2"] and "ar putea ajunge la datele" in clause["6.2"])
    res.ok("копия: принимается отдельно от условий, без этого опция не включается",
           "nu se acceptă odată cu Termenii și condițiile" in clause["13.2"] and "nu se poate porni" in clause["13.2"])
    d = {**_papers(), "Descarcă": _flat(SITE / "descarca.html"), "Descarcă RU": _flat(SITE / "descarca-ru.html"),
         "lista": _flat(models / "lista-verificare.html")}
    said = {"политика": ("acceptat separat acordul", "Serverul nu poate citi datele stocate"),
            "декларация": ("acceptat separat acordul", "serverul nu poate citi datele stocate"),
            "Descarcă": ("acceptă separat acordul", "serverul nu poate citi datele stocate"),
            "Descarcă RU": ("отдельно приняла соглашение", "прочитать сохранённые данные сервер не может")}
    res.check("копия: политика, декларация и Descarcă RO/RU — после отдельного соглашения, сервер хранимое не читает",
              [f"{k}: {w}" for k, words in said.items() for w in words if w not in d[k]], [])
    res.check("копия: до выхода опция названа только с оговоркой о версии программы",
              {k: b for k in ("политика", "декларация", "Descarcă", "informare-pacienti", "registru-prelucrare")
               if (b := _unversioned(d[k], COPIE))}, {})
    pol = _part(d["политика"], '<li id="copia">', "</li>")
    res.ok("копия: политика — адрес телефонов, его кука и сроки 14 дней, 30 дней, 12 месяцев",
           all(w in pol for w in ("zi.dentpilot.md", "<code>__Host-dp_tel</code>", "strict necesar", "cel mult 14 zile",
                                  "încă cel mult 30 de zile", "cel mult 12 luni", "scoaterea pictogramei")))
    item = _part(d["декларация"], "<li><b>Copia pe serverul DentPilot</b>", "</li>")
    live, kept, off, seen = (porunci.LIVE_FOR.days, porunci.KEEP_FOR.days, phones.OFF_KEEP.days, auth.PHONE_TTL // 86400)
    res.check("копия: сроки сервера — шифровка, открытые сведения, отключённый телефон, кука: числа из кода",
              [w for t, words in ((pol, (f"criptate cel mult {live} zile", f"rezultatul) — cel mult {kept} de zile", f"cel mult {off // 30} luni după oprire",
                                         f"{seen} de zile de la ultima deschidere")),
                                  (item, (f"după cel mult {live} zile", f"după cel mult {kept} de zile")),
                                  (clause["2.5"], (f"criptată cel mult {live} zile", f"(clauza 6.1) se păstrează cel mult {kept} de zile")),
                                  (clause["6.1"], (f"cel mult {off // 30} luni după oprire",))) for w in words if w not in t], [])
    res.check("копия: сервер хранит право человека открыто — политика, декларация (оба пункта), приложение и оценка его называют",
              [k for k, t in {"политика": pol, "декларация": item, "приложение": clause["6.1"],
                              "декларация, п. 3": _part(d["декларация"], "copia pe serverul DentPilot — dacă", "</li>"),
                              "оценка": _part(_flat(models / "evaluare-impact.html"), "<h2>4.", "<h2>5.")}.items()
               if "(medic, recepție sau director)" not in t], [])
    flows = d["Anexa 2"]
    sent = {"политика": pol, "декларация, п. 3": _part(d["декларация"], "copia pe serverul DentPilot — dacă", "</li>"),
            "Anexa 2": _part(flows, "<b>Copia pe serverul DentPilot: telefoanele personalului</b>", "</tr>")}
    res.check("копия: кто сохраняет доступ при нехватке мест, сервер видит открыто — бумаги это говорят",
              [k for k, t in sent.items() if "locurile sunt mai puține decât persoanele" not in t], [])
    res.check("копия: номер ушедшего человека живёт не дольше отключённого телефона — срок назван",
              [k for k, t, w in (("политика", pol, "— tot"), ("Anexa 2", sent["Anexa 2"], "— tot"), ("декларация", item, "se păstrează"))
               if f"numărul aleatoriu al persoanei căreia i s-a închis accesul {w} cel mult {off // 30} luni" not in t], [])
    res.ok("копия: с телефона уходит и отметка заявки — Anexa 2 и политика её называют",
           "starea cererilor de programare" in _part(flows, "<b>Copia pe serverul DentPilot: modificările scrise pe telefon</b>", "</tr>")
           and "să răspundă la cererile de programare" in pol)
    res.ok("акт о принятии: имя, дата, версия и адрес IP названы — Anexa 2 и политика",
           all(w in _part(flows, "actele de acceptare a Termenilor", "; jurnalul operațiilor")
               for w in ("privind copia", "persoana care a acceptat, data, versiunea textului", "adresa IP"))
           and all(w in _part(d["политика"], "<li><b>Adresa IP:</b>", "</li>")
                   for w in ("privind copia", "în actul de acceptare", "numele persoanei care a acceptat, data și versiunea textului")))
    res.check("копия: телефон стирает своё, когда открывают приложение, а не когда поймал сеть",
              [k for k, t, w in (("политика", d["политика"], "prima încercare de a deschide aplicația"),
                                 ("приложение", clause["2.5"], "când aplicația se deschide cu internet"))
               if w not in t or re.search(r"(?:oprit|când el|când) se conectează la internet", t)], [])
    # номер пункта считается по списку: вставка пункта выше сдвинула бы ссылки молча
    body, depth, tops = d["декларация"], 0, []
    for m in re.finditer(r"<(/?)(ol|ul|li)\b[^>]*>", body[body.find("<ol"):]):
        if m[2] != "li":
            depth += -1 if m[1] else 1
        elif not m[1] and depth == 1:
            tops.append(body[body.find("<ol") + m.end():][:60])
    at = next((i for i, t in enumerate(tops, 1) if t.startswith("<b>Copia pe serverul DentPilot")), 0)
    res.ok("копия: декларация — пункт о копии, ссылки на его номер, шестое исключение",
           at > 0 and body.count(f"punctul {at})") >= 3 and "a șasea excepție" in body, str(at))
    res.check("копия: образцы — галочка со своим классом, тексты «без копии» скрываются",
              [k for k in ("informare-pacienti", "registru-prelucrare")
               if not ('id="copie-toggle"' in d[k] and "getElementById('copie-toggle')" in d[k]
                       and "body:not(.copie) .copie-only{display:none}" in d[k]
                       and "body.copie .no-copie{display:none}" in d[k])], [])
    paper, reg = d["informare-pacienti"], d["registru-prelucrare"]
    res.ok("копия: информирование — «карты не передаются» только без копии, с ней названы хранящий и хостер",
           paper.count("Fișele <b>nu sunt transmise</b>") == 1
           and '<span class="no-copie">Fișele <b>nu sunt transmise</b>' in paper
           and "o păstrează, doar în numele clinicii, dezvoltatorul programului DentPilot și Contabo GmbH" in paper)
    res.ok("копия: реестр — «nu are loc» только без копии; получатель, срок и журнал с телефона",
           '<span class="no-copie"><span class="no-gcal">nu are loc</span></span>' in reg
           and "art. 44 alin. (2) din Legea nr. 195/2024" in reg and "și de pe telefon" in reg
           and "cu chei pe care furnizorul nu le are" in reg)
    res.ok("копия: список проверки — информирование, реестр, оценка воздействия, блокировка экрана",
           all(w in _part(d["lista"], "<b>Copia pe serverul DentPilot</b>", "</label>")
               for w in ("retipărite", "evaluarea impactului", "blocarea ecranului")))
    res.check("копия: лишнего не обещано — «никто не прочтёт», «данные не покинут ЕС», «значок стирает данные»",
              {k: b for k, t in {**d, "приложение": act}.items() if (b := [r for r in TOO_MUCH if re.search(r, t, re.I)])}, {})


def suite_copie_plata(res: Result) -> None:
    """Оплата копии в приложении: дни — константы сервера, у пробного и оплаченного они разные."""
    papers = ROOT / "docs" / "dentpilot-2" / "contract"
    act, deal = _flat(papers / "acord-copie-server.html"), _flat(papers / "contract.html")
    at = {n: _part(act, f'<b class="n">{n}.</b>', "</p>") for n in ("10.3", "10.5", "10.6", "10.7", "10.8", "10.9", "13.3")}

    def num(text: str, pattern: str):
        m = re.search(pattern, text)
        return int(m.group(1)) if m else None

    if not res.check("копия, оплата: пункты 10.3, 10.5–10.9 и 13.3 на месте", [n for n, t in at.items() if not t], []):
        return
    res.check("копия, оплата: после пробного телефоны открывают копию TRIAL_GRACE_DAYS",
              num(at["10.9"], r"telefoanele mai deschid copia (\d+) zile"), license.TRIAL_GRACE_DAYS)
    res.check("копия, оплата: после оплаченного — льгота абонемента GRACE_DAYS, ссылкой на п. 3.1 договора",
              ("aceeași perioadă de plată ca la abonament (contractul, clauza 3.1)" in at["10.3"],
               num(_part(deal, '<b class="n">3.1.</b>', "</p>"), r"încă (\d+) zile \(perioada de plată\)")),
              (True, license.GRACE_DAYS))
    res.check("копия, оплата: остаток даром — в окне ноты продления, INVOICE_DAYS",
              num(at["10.6"], r"au rămas cel mult (\d+) zile"), jobs.INVOICE_DAYS)
    res.check("копия, оплата: закрытая копия лежит TINE_FOR, день стирания в письме — не раньше DUPA_SCRISOARE",
              (num(at["10.3"], r"după încă (\d+) de zile copia se șterge"), num(at["10.3"], r"cu cel puțin (\d+) zile înainte")),
              (optiune.TINE_FOR.days, optiune.DUPA_SCRISOARE.days))
    res.check("копия, оплата: копия стирается через одни и те же дни после пробного и после оплаченного",
              num(at["10.9"], r"după încă (\d+) de zile copia se șterge"),
              num(at["10.3"], r"după încă (\d+) de zile copia se șterge"))
    texts = _papers()
    res.check("копия, оплата: без оплаты копия стирается через те же дни — декларация, политика и Anexa 2",
              {k: num(texts[k], r"nu este plătită ori contractul încetează, copia se șterge după cel puțin (\d+) de zile de la "
                                 r"închiderea accesului de pe telefoane și numai după un anunț pe e-mail")
               for k in ("декларация", "политика", "Anexa 2")},
              dict.fromkeys(("декларация", "политика", "Anexa 2"), num(at["10.3"], r"după încă (\d+) de zile copia se șterge")))
    res.check("оплата картой: описание платежа — и что оплачено, а не только клиника",
              [k for k, n in (("политика", 1), ("Anexa 2", 2))
               if len(re.findall(r"descrierea plății (?:\(|cu )referința, ce se plătește și denumirea clinicii", texts[k])) != n], [])
    res.ok("копия, оплата: п. 10.3 с оговоркой о пробном — у него свои дни, п. 10.9",
           at["10.3"].strip().startswith("Cu excepția clauzei 10.9, dacă opțiunea nu este plătită"))
    res.ok("копия, оплата: возврат за оставшиеся дни — причина не в клинике или уход по 7.4 и 13.3",
           "închide opțiunea dintr-un motiv care nu ține de clinică sau clinica o oprește în condițiile clauzei 7.4 "
           "ori 13.3, furnizorul restituie" in at["10.7"])
    res.ok("копия, оплата: договор прекратил поставщик — по п. 9.3 договора, а он обещает возврат",
           "La încetarea contractului de către furnizor se aplică clauza 9.3 din contract." in at["10.7"]
           and "restituirea sumei aferente perioadei plătite" in _part(deal, '<b class="n">9.3.</b>', "</p>"))
    res.ok("копия, оплата: отказ от новой версии даёт возврат до дня из письма, срок — в п. 13.3",
           "înainte de data de la care urmează să se aplice, numită în anunț" in at["13.3"]
           and "dacă o oprește înainte de data din anunț, are dreptul la restituirea prevăzută la clauza 10.7" in at["13.3"])
    res.ok("копия, оплата: п. 10.6–10.9 действуют и при выключенной опции",
           "Clauzele 10.6–10.9 se aplică și în afara acestui timp" in act
           and "până la sfârșitul perioadei plătite și până la stingerea obligațiilor" in act)
    res.check("копия, оплата: «variantă» всегда названа — опции или абонемента",
              (len(re.findall(r"\bvariant", act, re.I)) > 3,
               re.findall(r"\bvariant\w*(?! (?:a )?(?:opțiunii|abonamentului)\b)\b[^.;]{0,40}", act, re.I)), (True, []))
    res.ok("копия, оплата: больше людей среди срока — разница за остаток, места сразу",
           "la o variantă a opțiunii cu mai multe persoane, clinica plătește numai diferența de preț pentru timpul "
           "rămas, iar locurile în plus le primește imediat după plată" in at["10.6"])
    res.check("копия, оплата: число людей названо только у пробного",
              re.findall(r"(\d+) (?:de )?persoan", act), re.findall(r"cel mult (\d+) persoane", at["10.9"]) or ["—"])
    res.check("копия, оплата: цены в приложении нет", re.findall(r"\d+\s*(?:de )?(?:lei|MDL)\b", act, re.I), [])


def suite_copie_anexe(res: Result) -> None:
    """Копия на сервере в Anexa 2 и DPA: общие документы отсылают к отдельному соглашению."""
    d = _papers()
    flows, dpa = d["Anexa 2"], d["DPA"]
    res.check("копия, Anexa 2 и DPA: опция названа только с оговоркой о версии программы",
              {k: b for k in ("Anexa 2", "DPA") if (b := _unversioned(d[k], COPIE))}, {})
    never = _part(flows, "<h2>4. Ce nu se întâmplă niciodată</h2>", "<ul>")
    res.ok("копия, Anexa 2 § 4: «никогда» начинается с отсылки к отдельному соглашению",
           "acceptat separat Acordul privind copia pe serverul DentPilot" in never and "se aplică întocmai" in never)
    res.check("копия, Anexa 2 § 3: три строки канала",
              [r for r in ("trimiterea copiei", "telefoanele personalului", "modificările scrise pe telefon")
               if f"<b>Copia pe serverul DentPilot: {r}</b>" not in flows], [])
    staff = _part(flows, "<b>Copia pe serverul DentPilot: telefoanele personalului</b>", "<b>Laboratorul: codul comenzii</b>")
    kept = (f"cel mult {porunci.LIVE_FOR.days} zile", f"înscrisă, cel mult {porunci.KEEP_FOR.days} de zile",
            f"cel mult {phones.OFF_KEEP.days // 30} luni după oprire", f"{auth.PHONE_TTL // 86400} de zile de la ultima deschidere",
            "(medic, recepție sau director)")
    res.check("копия, Anexa 2 § 3: сроки — числа из кода, право человека названо", [w for w in kept if w not in staff], [])
    res.ok("копия, Anexa 2 § 2: телефон стирает своё при попытке входа, а не когда поймал сеть",
           "prima încercare de a deschide aplicația" in flows and not re.search(r"(?:oprit|când el) se conectează la internet", flows))
    res.ok("копия, Anexa 2 § 1: «копий никуда» — о резервных; имена — только в копии по отдельному соглашению",
           "nicio copie de rezervă nicăieri" in flows
           and "acordul privind copia pe serverul DentPilot aceste nume pleacă în copia criptată" in flows)
    res.check("копия, Anexa 2 и DPA: адрес телефонов сотрудников и строго необходимая кука",
              [k for k in ("Anexa 2", "DPA") if not ("zi.dentpilot.md" in d[k] and "cookie strict necesar" in d[k])], [])
    res.ok("копия, DPA: случаев шесть, копия — по отдельному соглашению; вывоз назван",
           "nu este printre ele și se face numai în baza unui acord separat" in _part(dpa, '<b class="n">1.1.</b>', "</p>")
           and "copiei criptate din acordul separat" in _part(dpa, '<b class="n">6.2.</b>', "</p>"))
    res.check("копия, Anexa 2 и DPA: лишнего не обещано",
              {k: b for k in ("Anexa 2", "DPA") if (b := [r for r in TOO_MUCH if re.search(r, d[k], re.I)])}, {})


# Строка Anexa 2 § 3 → слова п. 5.3 договора; пусто — канал не от программы, в перечень её связи не входит.
FLOWS_IN_53 = {
    "Cererea de perioadă de probă": "cererea de probă", "Codul de activare": "activarea",
    "Verificarea licenței": "verificarea licenței", "Confirmarea adresei de e-mail": "confirmarea adresei de e-mail",
    "Pagina de plată": "deschiderea paginii de plată", "Contul clinicii": "a contului clinicii",
    "Modulul SMS: soldul": "modulul SMS (soldul, citit în orice variantă", "Modulul SMS: memento-ul": "memento-urile",
    "Modulul SMS: starea livrării": "starea livrării",
    "Modulul SMS: numele expeditorului și pachetele": "numele expeditorului și pachetele)",
    "Răspunsul pacientului prin link": "răspunsul pacientului prin link",
    "Pagina „Vizitele mele”": "în toate variantele, pagina „Vizitele mele” (clauza 5.9)",
    "Locurile eliberate": "locurile eliberate (clauza 5.10)", "Cererile de programare": "cererile de programare (clauza 5.11)",
    "Catalogul partenerilor și codul QR": "",
    "Copia pe serverul DentPilot": "numai după acordul separat al clinicii și dacă versiunea instalată a programului o are, "
                                   "copia pe serverul DentPilot și telefoanele personalului",
    "Laboratorul": "răspunsul laboratorului prin link", "Google Calendar: conectarea contului": "conectează contul Google",
    "Google Calendar: citirea": "citirea calendarului ei Google (clauza 5.7)",
    "Google Calendar: conectarea calendarului": "conectează calendarele medicilor",
    "Google Calendar: programările": "scrierea programărilor în aceste calendare (clauza 5.8)",
    "Actualizările": "verificarea și descărcarea actualizărilor"}


def suite_flows_53(res: Result) -> None:
    """П. 5.3 договора назван исчерпывающим: каждый канал таблицы Anexa 2 обязан быть в нём."""
    d = _papers()
    table = _part(d["Anexa 2"], "Cererea de perioadă de probă</b>", "<h2>4.")
    rows = ["Cererea de perioadă de probă"] + re.findall(r"<tr> ?<td> ?<b>(.+?)</b>", table)
    clause = _part(d["договор"], '<b class="n">5.3.</b>', "</p>")
    known = {r: next((w for k, w in FLOWS_IN_53.items() if r.startswith(k)), None) for r in rows}
    res.ok("договор 5.3: таблица каналов Anexa 2 прочитана", len(rows) >= 30, len(rows))
    res.check("договор 5.3: каждый канал Anexa 2 назван в перечне",
              [r for r, w in known.items() if w is None or w not in clause], [])


def suite_copie_evaluare(res: Result) -> None:
    """Образец «оценка воздействия»: что видит сервер и чего не исключить — словами приложения, выводы — за клиникой."""
    paper = CLOUD / "app" / "assets" / "modele" / "evaluare-impact.html"
    if not res.ok("копия, оценка воздействия: образец на месте", paper.is_file()):
        return
    page = _flat(paper)
    risks = _part(page, "<h2>5. Riscurile: cine ce poate citi</h2>", "</table>")
    res.check("копия, оценка воздействия: риски, которые устройство не снимает, названы",
              [r for r in ("schimbă pagina de pe telefon", "în același timp datele serverului și telefonul",
                           "Telefon furat cu aplicația deschisă", "Angajat care a plecat", "Furnizorul și Contabo")
               if r not in risks], [])
    res.ok("копия, оценка воздействия: вывод и основание — жёлтые поля клиники, не наши слова",
           all(f'<span class="fill">«{w}»</span>' in page
               for w in ("scăzut / mediu / ridicat", "pornește / nu pornește", "confirmați sau completați")))
    act = _part(page, '<div class="act-only">', "</ol>")
    res.ok("копия, оценка воздействия: акт «не нужна» — Приказ № 27/2022 и причина словами клиники",
           "Ordinul CNPDCP nr. 27/2022" in act and act.count('class="fill"') >= 4
           and "body.act .no-act{display:none}" in page and "getElementById('act-toggle')" in page)
    res.ok("копия, оценка воздействия: оценка — правило, акт — исключение: критерии, порог, причины",
           all(w in act for w in ("5 000 de persoane", "subpct. 4", "subpct. 7", "(pct. 3)", "(pct. 4)"))
           and "De regulă se face evaluarea" in page and "nu este necesară" not in page)
    res.check("копия, оценка воздействия: лишнего не обещано, площадка не названа",
              [r for r in (*TOO_MUCH, "Lauterbourg", "Franța") if re.search(r, page, re.I)], [])


# «данные пациентов» целиком: заявка, бронь и номер SMS через сервер проходят, на компьютере остаются карточки
_ALL_DATA = re.compile(
    r"\bdatele (?:personale ale )?pacienților (?:nu |rămân|stau|se păstrează)|pacien[^.]{0,60}niciodată|"
    r"niciodată[^.]{0,60}pacien|данные пациентов[^.]{0,40}(?:никогда|не |остаются|хранятся)|"
    r"никогда[^.]{0,60}пациент", re.I)


def _said(path) -> list[str]:
    """Строки исходника без docstring: склеенные литералы и f-строки — одной фразой."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.JoinedStr):
            skip.update(id(v) for v in n.values)
            out.append("".join(v.value if isinstance(v, ast.Constant) else "…" for v in n.values))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip:
            out.append(n.value)
    return [" ".join(s.split()) for s in out]


def suite_cloud_words(res: Result) -> None:
    """Страницы и письма облака обещают то же, что декларация: на компьютере остаются карточки пациентов."""
    ro, ru = "Fișele pacienților stau pe calculatorul clinicii, în program, nu în acest cont.", "Карточки пациентов — на компьютере клиники, в программе, а не в этом кабинете."
    write = lambda: [mail.license_letter("C", "2026-12-29T21:00:00Z", p)[1] for p in ("trial", "standard")]      # noqa: E731
    closed = write()
    phones.ON = True
    try:
        opened = write()
    finally:
        phones.ON = False
    places = {
        "вход RO": ro in views.cont_login_page(lang=entry_text.RO),
        "вход RU": ru in views.cont_login_page(lang=entry_text.RU),
        "форма пробного": "acolo stau și fișele pacienților" in views.trial_page(),
        "письмо о лицензии": all("Fișele pacienților rămân pe calculatorul clinicii; noi nu avem acces la ele." in b for b in closed),
        "письмо, когда копию предлагают": all("la noi ajunge o copie, criptată, numai dacă alegeți separat opțiunea" in b and "nu avem acces" not in b for b in opened),
        "раздел документов": "unde stau fișele pacienților și ce ajunge la furnizor" in contracts.DOCS[contracts.DECLARATION]["what"]}
    res.check("слова облака: вход, форма пробного, письмо и раздел документов говорят о карточках пациентов",
              [k for k, ok in places.items() if not ok], [])
    old = ("Datele pacienților nu ajung aici niciodată: ele rămân pe calculatorul clinicii.",
           "Данные пациентов сюда никогда не попадают: они остаются на компьютере клиники.",
           "Datele pacienților rămân pe calculatorul clinicii; noi nu avem acces la ele.")
    code = sorted((CLOUD / "app").glob("**/*.py"))
    pages = [p for p in sorted((CLOUD / "app").glob("**/*")) if p.suffix in (".html", ".js")]
    res.ok("слова облака: исходники нашлись, прежние фразы сторож узнаёт",
           len(code) > 40 and len(pages) > 3 and all(_ALL_DATA.search(s) for s in old), f"{len(code)}, {len(pages)}")
    said = {p: _said(p) for p in code} | {p: [" ".join(p.read_text(encoding="utf-8").split())] for p in pages}
    res.check("слова облака: нигде не обещано, что на сервер не попадает ничего о пациентах",
              [f"{p.name}: {m.group(0)}" for p, texts in said.items() for s in texts if (m := _ALL_DATA.search(s))], [])
