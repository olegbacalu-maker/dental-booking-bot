"""Письма клинике: SMTP с STARTTLS или, без DP_SMTP_HOST, сухой прогон в папку.

Сухой прогон — не заглушка «для тестов», а честный режим: письмо целиком
ложится .eml-файлом в DP_MAIL_OUTBOX, и его можно открыть почтовой программой.
Без хоста и без папки отправка отказывает словами, а не молча.

Тексты — румынские, теми же словами, что баннеры программы (core/banners.py):
«regim de citire», «datele se pot consulta, tipări și exporta». Русская
версия — когда появится клиника, которая попросит.
"""
from __future__ import annotations

import logging
import pathlib
import smtplib
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage

from . import config, db, tiers

log = logging.getLogger("cloud.mail")

# Тип вложения — по расширению имени: файл лицензии и PDF декларации
_MIME = {".json": ("application", "json"), ".pdf": ("application", "pdf")}


def send(to: str, subject: str, body: str, *attachments: tuple[str, bytes]) -> str:
    """Возвращает 'smtp' или путь файла в outbox. Бросает RuntimeError, когда некуда."""
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.MAIL_FROM, to, subject
    msg.set_content(body)
    for name, data in attachments:
        maintype, subtype = _MIME.get(pathlib.PurePath(name).suffix.lower(),
                                      ("application", "octet-stream"))
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    if config.SMTP_HOST:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as s:
            s.starttls()
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASS)
            s.send_message(msg)
        return "smtp"
    if config.MAIL_OUTBOX:
        out = pathlib.Path(config.MAIL_OUTBOX)
        out.mkdir(parents=True, exist_ok=True)
        p = out / f"{int(time.time() * 1000)}-{to.replace('@', '_at_')}.eml"
        p.write_bytes(bytes(msg))
        return str(p)
    raise RuntimeError("ни DP_SMTP_HOST, ни DP_MAIL_OUTBOX: письмо отправить некуда")


@dataclass
class Letter:
    """Собранное письмо: запись в базу — в транзакции сборки, отправка — `deliver` после commit (SMTP не под замком)."""
    to: str
    subject: str
    body: str
    clinic_id: str
    who: str
    detail: str                 # строка журнала `mail` до « на <ящик> (<куда>)»
    what: str                   # о чём письмо — для лога, если SMTP отказал
    files: list[tuple[str, bytes]] = field(default_factory=list)
    code: str = "mail"          # код строки журнала об отправке; '' — строки нет (тревога поставщику)
    # отметка «отправлено» в reminders (подписка, вид, период): пишется ПОСЛЕ удачной отправки,
    # той же короткой транзакцией, что строка журнала, — по ней задача не шлёт письмо второй раз
    remind: tuple[str, str, str] | None = None
    error: str = ""             # repr отказа почты — ставит deliver (отчёту ежедневной задачи)


def deliver(letter: Letter, via=None) -> str:
    """Отправить вне транзакции, затем отметить (`remind`, строка `code`) → '' или 'mail_failed' для ?msg=."""
    # «отправить → отметить», не наоборот: так письмо о сроке не теряется, дважды — лишь при смерти процесса
    # между ответом почты и отметкой (cloud.md › «Транзакции и письма»)
    try:
        where = (via or send)(letter.to, letter.subject, letter.body, *letter.files)
    except (RuntimeError, OSError, ValueError) as e:
        log.error("%s не отправлено: %r", letter.what, e)
        letter.error = repr(e)
        return "mail_failed"
    line = f"{letter.detail} на {letter.to} ({where})"
    try:
        with db.connect(immediate=True) as own:
            _sent(own, letter, line)
    except sqlite3.Error as e:
        # письмо ушло, запись, ради которой оно, закоммичена — ответ не должен стать 500
        log.error("письмо ушло, строка журнала не записана (%s): %r", line, e)
    return ""


def _sent(con: sqlite3.Connection, letter: Letter, line: str) -> None:
    if letter.remind is not None:
        con.execute("INSERT OR IGNORE INTO reminders(subscription_id, kind, period, sent_at) VALUES(?,?,?,?)",
                    (*letter.remind, db.now_iso()))
    if letter.code:
        db.audit(con, letter.who, letter.code, letter.clinic_id, line)


FOOTER = f"Întrebări: {config.SUPPORT_EMAIL} · {config.SUPPORT_PHONE}\n\nDentPilot"


def luni(months: int) -> str:
    return f"{months} {'lună' if months == 1 else 'luni'}"


def rest(months: int, days: int) -> str:
    """Остаток срока: «6 luni și 10 zile», «23 de zile»."""
    return " și ".join(x for x in (luni(months) if months else "", zile(days) if days or not months else "") if x)


def persoane(n: int) -> str:
    return "1 persoană" if n == 1 else f"până la {n} persoane"


def ro_date(s: str | None) -> str:
    """ISO-дата сервера → как пишут в Молдове, `ДД.ММ.ГГГГ`: один формат на письма и кабинет."""
    if not s or len(s) < 10:
        return "—"
    return f"{s[8:10]}.{s[5:7]}.{s[0:4]}"


def zile(n: int) -> str:
    """«3 zile», но «30 de zile»: от двадцати румынский ставит «de» между числом
    и словом (и снова после ста — 120, но не 115). Пробный месяц (30) это и
    выявил: «pentru 30 zile» на странице /proba читалось бы с ошибкой."""
    if n == 1:
        return "1 zi"
    return f"{n} de zile" if n >= 20 and (n % 100 == 0 or n % 100 >= 20) else f"{n} zile"


def bank_lines(reference: str, amount: int) -> str:
    """Реквизиты перевода строками. Требует заполненных DP_BANK_* — иначе RuntimeError."""
    b = config.BANK
    if not (b["iban"] and b["beneficiary"]):
        raise RuntimeError("DP_BANK_IBAN / DP_BANK_BENEFICIARY пусты: реквизитов для письма нет")
    return (f"  Suma: {amount} MDL\n"
            f"  Beneficiar: {b['beneficiary']}\n"
            f"  IBAN: {b['iban']}\n"
            + (f"  Banca: {b['bank']}\n" if b['bank'] else "")
            + (f"  Cod fiscal: {b['code']}\n" if b['code'] else "")
            + f"  Destinația plății: {reference}\n")


_REFERENCE_NOTE = ("Important: indicați neapărat referința {reference} în destinația plății — după ea "
                   "recunoaștem plata dumneavoastră. După confirmare {after}")
# после оплаты — по виду ноты: у ноты SMS срока нет, «termenul se prelungește» было бы неправдой; AFTER_* —
# концовки абонемента и умолчание, письмо абонемента от параметра не меняется (держит test_sms_cabinet)
AFTER_CARD = "noul termen ajunge singur în program în câteva minute, iar confirmarea — pe e-mail."
AFTER_TRANSFER = "termenul se prelungește automat în program; primiți confirmarea pe e-mail."
SMS_DONE = {"sms": "SMS-urile se adaugă automat în contul clinicii",
            "sms_name": "plata numelui de expeditor se înregistrează automat",
            "copie": "opțiunea se activează"}
# опция «телефон сотрудника»: имя одно на письма, ноту и cont de plată
OPTIUNEA = "opțiunea „Acces de pe telefon”"
OPTIUNEA_COPIA = OPTIUNEA + " (Copia pe serverul DentPilot)"
OPT_SCOATE = f"Nota cuprinde și {OPTIUNEA}. O puteți scoate până la plată, pe pagina de plată sau în contul clinicii."
OPT_PORNITI = "Porniți copia în program: Setări › Acces de pe telefon."


def after_paid(kind: str = "license") -> tuple[str, str]:
    """Концовки двух фраз способов оплаты — (после оплаты картой, после подтверждения перевода)."""
    if kind in SMS_DONE:
        return (f"{SMS_DONE[kind]} în câteva minute, iar confirmarea vine pe e-mail.",
                f"{SMS_DONE[kind]}; primiți confirmarea pe e-mail.")
    return AFTER_CARD, AFTER_TRANSFER


# ссылки maib в письме нет: она живёт минуты и рождается по кнопке после галочки условий; способы оплаты —
# одна фраза на письмо и страницу, словами условий § 4.3 (держит test_contract)
CARD_WAYS = "card Visa sau Mastercard, Google Pay, Apple Pay sau MIA"
CARD_SAFE = "Datele cardului nu ajung la DentPilot."
CARD_LINE = f"Plata online se face pe pagina securizată a băncii maib: {CARD_WAYS}. {CARD_SAFE}"
CARD_NOTE = "Plata cu cardul — pe pagina de plată DentPilot (bifați Termenii și condițiile, apoi „Plătește cu cardul”):"


def card_lines(pay_url: str, amount: int, after: str = AFTER_CARD) -> str:
    """Карта: `pay_url` — страница оплаты клиники, не ссылка maib; `after` — что будет после (`after_paid`)."""
    return (f"{CARD_NOTE}\n  {pay_url}\n  Suma: {amount} MDL\n"
            f"  Plata se face pe pagina securizată a băncii maib: {CARD_WAYS}. {CARD_SAFE}\n"
            f"  După plata cu cardul nu trebuie să faceți nimic: {after}\n")


def ways_to_pay(reference: str, amount: int, pay_url: str | None, kind: str = "license") -> str:
    """Способы оплаты по порядку: карта (если есть страница оплаты с картой), перевод (если
    есть реквизиты). Ни того ни другого — RuntimeError, как у bank_lines. `kind` — вид ноты:
    способы одни на все виды, от вида зависит только, что будет после оплаты (`after_paid`)."""
    after_card, after_transfer = after_paid(kind)
    parts = []
    if pay_url:
        parts.append(card_lines(pay_url, amount, after_card))
    try:
        lines = bank_lines(reference, amount)
        parts.append(("Sau prin transfer bancar:\n" if pay_url else "") + lines
                     + "\n" + _REFERENCE_NOTE.format(reference=reference, after=after_transfer))
    except RuntimeError:
        if not parts:
            raise
    return "\n".join(parts)


def tier_line(tier: str | None) -> str:
    """«DentPilot Plus (cu modulul SMS)» — вариант ноты словами условий § 4.1."""
    t = tier if tier in tiers.TIERS else tiers.PLUS
    return f"{tiers.NAME[t]} ({tiers.WHAT[t]})"


def variants() -> str:
    """Продаваемые варианты словами условий § 4.1: «DentPilot Basic, fără modulul SMS, sau DentPilot
    Plus, cu modulul SMS» — третий встаёт перед «sau» только когда у него есть прайс: письмо не зовёт
    на вариант, которого клиника не найдёт на странице оплаты."""
    ts = [t for t in tiers.TIERS if tiers.list_price(t) > 0] or list(tiers.TIERS)
    names = [f"{tiers.NAME[t]}, {tiers.WHAT[t]}" for t in ts]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + ", sau " + names[-1]


def change_note(page: str | None = None) -> str:
    """Как сменить вариант или срок до оплаты (условия § 4.2: «varianta o alege clinica la
    fiecare plată»): на странице оплаты из письма (`page`), в программе или в кабинете;
    нота там заменяется, а не плодится вторая."""
    where = f"pe pagina de plată, {page}, " if page else ""
    return (f"Varianta ({variants()}) și termenul "
            f"le puteți schimba până la plată: {where}din program, butonul „Plătește acum” (Setări › Licența), "
            f"sau din contul clinicii, {CONT_URL} — nota de plată se înlocuiește cu una nouă.")


def payment_letter(clinic: str, reference: str, amount: int, months: int,
                   pay_url: str | None = None, tier: str | None = None,
                   page: str | None = None, copie: int = 0) -> tuple[str, str]:
    """Письмо с нотой: `pay_url` — страница оплаты, когда карта включена; `page` — она же для смены варианта; `copie` — людей с опцией."""
    ways = ways_to_pay(reference, amount, pay_url)
    subject = f"DentPilot: nota de plată {reference} pentru {clinic}"
    body = (f"Bună ziua,\n\n"
            f"Pentru abonamentul {tier_line(tier)}{cu_optiune(copie)} — {clinic}, {luni(months)} — "
            f"vă rugăm să achitați {amount} MDL:\n\n"
            f"{ways}\n\n"
            + (f"{OPT_SCOATE}\n\n" if copie else "") +
            f"{change_note(page)}\n\n"
            f"{FOOTER}")
    return subject, body


def cu_optiune(copie: int) -> str:
    """Хвост строки варианта в ноте с опцией; без неё — ничего."""
    return f", cu {OPTIUNEA_COPIA}, {persoane(copie)}" if copie else ""


def copie_note_letter(clinic: str, reference: str, amount: int, what: str, copie: int, rest_: str, until: str,
                      pay_url: str | None = None) -> tuple[str, str]:
    """Нота остатка опции среди срока; `what` — опция или переход на вариант выше вместе с ней."""
    ways = ways_to_pay(reference, amount, pay_url, kind="copie")
    return (f"DentPilot: nota de plată {reference} — {OPTIUNEA} pentru {clinic}",
            f"Bună ziua,\n\nPentru {what}, {persoane(copie)} — {clinic}, {rest_}, până la {ro_date(until)} — vă rugăm să achitați "
            f"{amount} MDL:\n\n{ways}\n\n{FOOTER}")


def copie_paid_letter(clinic: str, until: str, new_ref: str, wasted: bool, on: bool) -> tuple[str, str]:
    """Остаток опции оплачен: до какого дня, что включить, новый номер ноты продления; `wasted` — дать было нечего, деньги вернутся."""
    if wasted:
        text = (f"Am primit plata pentru {OPTIUNEA}, dar ea nu a adăugat nimic: perioada era deja plătită sau s-a încheiat. "
                f"Vă întoarcem toată suma în cel mult 14 zile.")
    else:
        text = (f"{OPTIUNEA[0].upper()}{OPTIUNEA[1:]} este plătită până la {ro_date(until)}."
                + ("" if on else " Copia nu pornește singură: directorul o pornește în program, Setări › Acces de pe telefon.")
                + (f"\n\nNota pentru perioada următoare s-a înlocuit cu {new_ref}, cu opțiunea inclusă." if new_ref else ""))
    return f"DentPilot: {OPTIUNEA} pentru {clinic}", f"Bună ziua,\n\nClinica {clinic}.\n\n{text}\n\n{FOOTER}"


def with_copie(body: str, until: str, on: bool) -> str:
    """Письмо о продлённой лицензии, когда в ноте была и опция: абзац о ней — сразу после срока."""
    parts = body.split("\n\n", 2)
    return "\n\n".join([*parts[:2], f"Opțiunea „Acces de pe telefon” este plătită până la {ro_date(until)}.{'' if on else ' ' + OPT_PORNITI}", *parts[2:]])


def sms_pack_note_letter(clinic: str, reference: str, amount: int, units: int,
                         pay_url: str | None = None) -> tuple[str, str]:
    """Нота за пакет SMS (S3): та же форма, что у абонемента, другой предмет."""
    ways = ways_to_pay(reference, amount, pay_url, kind="sms")
    subject = f"DentPilot: nota de plată {reference} — pachet {units} SMS pentru {clinic}"
    body = (f"Bună ziua,\n\n"
            f"Pentru pachetul de {units} SMS (DentPilot, {clinic}) vă rugăm să achitați {amount} MDL:\n\n"
            f"{ways}\n\n"
            f"După confirmarea plății pachetul se activează automat și soldul apare în program, "
            f"în Setări › SMS.\n\n{FOOTER}")
    return subject, body


def sms_name_note_letter(clinic: str, reference: str, amount: int, name: str,
                         pay_url: str | None = None) -> tuple[str, str]:
    """Нота за год своего имени отправителя."""
    ways = ways_to_pay(reference, amount, pay_url, kind="sms_name")
    subject = f"DentPilot: nota de plată {reference} — numele de expeditor «{name}» pentru {clinic}"
    body = (f"Bună ziua,\n\n"
            f"Pentru numele propriu de expeditor «{name}» (un an, DentPilot, {clinic}) vă rugăm să "
            f"achitați {amount} MDL:\n\n{ways}\n\n"
            f"Anul se numără din ziua în care operatorii aprobă numele; până atunci SMS-urile pleacă de la "
            f"«DentPilot».\n\n{FOOTER}")
    return subject, body


def sms_name_letter(clinic: str, name: str, until: str | None, reference: str) -> tuple[str, str]:
    """Клинике: год имени оплачен — с датой, если имя уже одобрено, иначе «от одобрения»."""
    subject = f"DentPilot: numele de expeditor «{name}» este plătit ({clinic})"
    when = (f"SMS-urile pleacă de la «{name}» până la {ro_date(until)}." if until else
            f"Anul începe din ziua în care operatorii aprobă numele «{name}» (1–2 zile lucrătoare după "
            f"depunerea cererii); până atunci SMS-urile pleacă de la «DentPilot».")
    body = (f"Bună ziua,\n\n"
            f"Plata pentru numele de expeditor «{name}» (nota {reference}) a fost confirmată. {when}\n\n{FOOTER}")
    return subject, body


SMS_TAB = "contul clinicii, fila „SMS”"


def sms_name_approved_letter(clinic: str, name: str, until: str | None) -> tuple[str, str]:
    """Клинике: операторы одобрили имя. `until` — конец оплаченного года; None — год не оплачен,
    и письмо говорит это прямо: одобренное без оплаты имя не работает."""
    subject = f"DentPilot: numele de expeditor «{name}» a fost aprobat ({clinic})"
    if until:
        rest = (f"De acum SMS-urile clinicii pleacă de la «{name}». Anul plătit este valabil până la "
                f"{ro_date(until)}; cu două săptămâni înainte vă scriem pentru prelungire.")
    else:
        rest = (f"Anul numelui nu este încă plătit, de aceea SMS-urile pleacă în continuare de la «DentPilot». "
                f"Plătiți anul numelui în {SMS_TAB} ({CONT_URL}), sau din program, Setări › SMS — după "
                f"confirmarea plății SMS-urile pleacă de la «{name}».")
    body = (f"Bună ziua,\n\n"
            f"Operatorii de telefonie au aprobat numele de expeditor «{name}» pentru {clinic}. {rest}\n\n{FOOTER}")
    return subject, body


def sms_name_rejected_letter(clinic: str, name: str, why: str, sender: str, prepaid: bool) -> tuple[str, str]:
    """Клинике: в имени отказано — причина дословно, от какого имени SMS идут теперь (`sender`) и что
    оплаченный вперёд год (`prepaid`) остаётся за следующим именем."""
    subject = f"DentPilot: cererea pentru numele de expeditor «{name}» a fost respinsă ({clinic})"
    paid = " Anul deja plătit rămâne valabil pentru numele următor." if prepaid else ""
    body = (f"Bună ziua,\n\n"
            f"Cererea pentru numele de expeditor «{name}» ({clinic}) a fost respinsă.\n\n"
            f"Motivul: {why}\n\n"
            f"SMS-urile clinicii pleacă de la «{sender}». Puteți cere alt nume în {SMS_TAB} ({CONT_URL}), "
            f"sau din program, Setări › SMS.{paid}\n\n{FOOTER}")
    return subject, body


NAME_FREE_WHAT = "abonamentul DentPilot Premium plătit pe un an"   # подарок Premium: имя без plata anului


def sms_name_year_letter(kind: str, clinic: str, name: str, until: str) -> tuple[str, str]:
    """Клинике о конце оплаченного года имени: `soon` — за две недели, `over` — год кончился; `free_soon` /
    `free_over` — то же о конце годового периода Premium, в котором имя идёт без оплаты года."""
    how = (f"Pentru încă un an plătiți numele în {SMS_TAB} ({CONT_URL}), sau din program, Setări › SMS.")
    if kind == "soon":
        subject = f"DentPilot: anul numelui de expeditor «{name}» se încheie la {ro_date(until)} ({clinic})"
        text = (f"Anul plătit pentru numele de expeditor «{name}» ({clinic}) se încheie la {ro_date(until)}. "
                f"După această dată SMS-urile clinicii pleacă de la «DentPilot» — fără întrerupere, dar fără "
                f"numele clinicii. {how} Anul nou se numără de la sfârșitul celui plătit.")
    elif kind == "free_soon":
        # подарок Premium на год: имя без оплаты года — до конца оплаченного годового периода
        subject = (f"DentPilot: numele de expeditor «{name}» este inclus în Premium anual până la {ro_date(until)} "
                   f"({clinic})")
        text = (f"Numele expeditorului (până la 11 caractere) «{name}» ({clinic}) este inclus în {NAME_FREE_WHAT} până la "
                f"{ro_date(until)}. Dacă plătiți din nou DentPilot Premium pe un an, numele rămâne inclus. Altfel, "
                f"după această dată SMS-urile clinicii pleacă de la «DentPilot», până plătiți anul numelui. {how}")
    elif kind == "free_over":
        subject = f"DentPilot: numele de expeditor «{name}» nu mai este inclus în abonament ({clinic})"
        text = (f"Perioada DentPilot Premium plătită pe un an s-a încheiat la {ro_date(until)}, iar numele "
                f"expeditorului (până la 11 caractere) «{name}» ({clinic}) nu mai este inclus: SMS-urile clinicii pleacă "
                f"acum de la «DentPilot». "
                f"Numele rămâne aprobat. {how} Numele este inclus din nou la plata DentPilot Premium pe un an.")
    elif kind == "over":
        subject = f"DentPilot: anul numelui de expeditor «{name}» s-a încheiat ({clinic})"
        text = (f"Anul plătit pentru numele de expeditor «{name}» ({clinic}) s-a încheiat la {ro_date(until)}: "
                f"SMS-urile clinicii pleacă acum de la «DentPilot». Numele rămâne aprobat. {how} După "
                f"confirmarea plății SMS-urile pleacă din nou de la «{name}».")
    else:
        raise ValueError(f"kind: {kind}")
    return subject, f"Bună ziua,\n\n{text}\n\n{FOOTER}"


def sms_name_notice(event: str, clinic, name: str, paid: bool) -> tuple[str, str]:
    """Поставщику: клиника попросила имя (`request`) или загрузила подписанное заявление (`paper`).
    По-русски, как письмо о заявке на пробный: письмо своё."""
    what = {"request": "заявка на имя SMS", "paper": "заявление на имя SMS загружено"}[event]
    nxt = {"request": "Клиника скачивает заявление в кабинете, подписывает и загружает; о загрузке придёт "
                      "отдельное письмо.",
           "paper": "Скачать заявление: карточка › SMS › «Заявление клиники (PDF)». Дальше — подать имя в "
                    "кабинете sms.md и нажать «Подано в sms.md»."}[event]
    year = "оплачен, начнётся с одобрения" if paid else "НЕ оплачен — без оплаты одобренное имя не работает"
    subject = f"DentPilot Cloud: {what} «{name}» — {clinic['name']}"
    body = (f"{what[0].upper() + what[1:]}:\n\n"
            f"  Клиника: {clinic['name']}\n  IDNO: {clinic['idno'] or '—'}\n  Имя: {name}\n"
            f"  E-mail: {clinic['email'] or '—'}\n  Телефон: {clinic['phone'] or '—'}\n"
            f"  Год имени: {year}\n\n"
            f"{nxt}\nКарточка: {config.BASE_URL.rstrip('/')}/admin/clinics/{clinic['id']}#sms\n")
    return subject, body


def sms_pack_letter(clinic: str, units: int, balance: int, reference: str) -> tuple[str, str]:
    """Клинике: пакет начислен (после подтверждения платежа kind=sms)."""
    subject = f"DentPilot: pachetul de {units} SMS a fost activat ({clinic})"
    body = (f"Bună ziua,\n\n"
            f"Pachetul de {units} SMS pentru {clinic} a fost activat (nota {reference}): SMS-urile au intrat "
            f"în contul clinicii. "
            f"Soldul actual: {balance} SMS. Programul îl preia singur — îl vedeți în Setări › SMS.\n\n"
            f"{FOOTER}")
    return subject, body


def sms_low_letter(clinic: str, balance: int) -> tuple[str, str]:
    """Клинике: остаток SMS на пороге (раз за пакет, jobs)."""
    subject = f"DentPilot: au rămas {balance} SMS ({clinic})"
    body = (f"Bună ziua,\n\n"
            f"Clinica {clinic} mai are {balance} SMS. Când soldul ajunge la zero, "
            f"reminderele SMS nu se mai trimit. Un pachet nou comandați din program, Setări › SMS "
            f"(nota de plată vine pe e-mail), sau scrieți-ne.\n\n{FOOTER}")
    return subject, body


def group_letter(payer: str, reference: str, amount: int, lines: list, pay_url: str | None = None,
                 page: str | None = None) -> tuple[str, str]:
    """Письмо с общей нотой кабинета плательщику: строки клиник, одна сумма и один reference."""
    ways = ways_to_pay(reference, amount, pay_url)
    rows = "\n".join(f"  · {ln['name']} — {tier_line(ln['tier'])}{cu_optiune(int(ln['copie']))}, {luni(int(ln['months']))}: {ln['amount']} MDL"
                     for ln in lines)
    subject = f"DentPilot: nota comună de plată {reference} ({len(lines)} clinici)"
    body = (f"Bună ziua,\n\n"
            f"Nota comună de plată pentru abonamentele clinicilor din contul {payer}:\n\n{rows}\n\n"
            f"Total de achitat: {amount} MDL\n\n"
            f"{ways}\n\n"
            f"După confirmarea plății fiecare clinică primește termenul ei, iar programul fiecăreia îl preia "
            f"singur. Altă alegere sau anularea notei — din contul clinicii, {CONT_URL}.\n\n"
            f"{FOOTER}")
    return subject, body


def offer_line() -> str:
    """Варианты, которые продаются, с ценой месяца — для пробной клиники (прайс из cloud.env)."""
    sold = [f"{tiers.NAME[t]}, {tiers.WHAT[t]} — {tiers.list_price(t)} MDL pe lună"
            for t in tiers.TIERS if tiers.list_price(t) > 0]
    return "; ".join(sold) if sold else "prețul din oferta publicată pe dentpilot.md"


def how_to_pay(pay: dict | None, card_on: bool = False) -> str:
    """Абзац «как продолжить»: нота абонемента (`pay`) или, пробному, варианты с ценой; карта — при `card_on`."""
    if pay is None:
        # пробной клинике: сперва программа и кабинет (сама выбирает вариант и платит), потом «напишите нам»
        ways = (f"o plătiți cu cardul sau prin transfer bancar cu referința din notă. {CARD_LINE} Termenul se prelungește singur în "
                f"program: după plata cu cardul — în câteva minute, după transfer — când banii ajung în contul "
                f"furnizorului." if card_on else
                "o plătiți prin transfer bancar cu referința din notă, iar după confirmare termenul se "
                "prelungește automat în program.")
        return (f"Pentru a continua alegeți abonamentul ({offer_line()}): din program, butonul „Plătește "
                f"acum” (Setări › Licența), sau din contul clinicii ({CONT_URL}), unde comandați nota de plată: "
                f"{ways} Sau răspundeți la acest e-mail / sunați la "
                f"{config.SUPPORT_PHONE}, indicând IDNO-ul clinicii și varianta — vă trimitem nota de plată noi.")
    what = f"{tier_line(pay.get('tier'))}{cu_optiune(pay.get('copie', 0))}, {luni(pay['months'])}"
    if pay.get("clinics"):
        # общая нота кабинета: одна сумма за все клиники строки
        what = f"nota comună pentru {len(pay['clinics'])} clinici ({', '.join(pay['clinics'])})"
    try:
        ways = ways_to_pay(pay["reference"], pay["amount"], pay.get("url"))
        text = (f"Pentru a continua — {what}, {pay['amount']} MDL:\n\n{ways} "
                f"Dacă ați plătit deja, ignorați acest mesaj.")
    except RuntimeError:
        text = (f"Nota de plată {pay['reference']} ({what}, {pay['amount']} MDL) "
                f"o primiți separat; întrebări — {config.SUPPORT_EMAIL}.")
    return f"{text}\n\n{OPT_SCOATE + chr(10) * 2 if pay.get('copie') else ''}{change_note(pay.get('page'))}"


_READONLY = ("Datele pacienților se pot consulta, tipări și exporta, iar copia de rezervă rămâne "
             "disponibilă; programări noi și modificări — nu.")


def reminder_letter(kind: str, clinic: str, plan: str, valid_until: datetime, grace_until: datetime,
                    grace_days: int, pay: dict | None, card_on: bool = False, phones: bool = False) -> tuple[str, str]:
    """Письмо строки таблицы cloud.md › «Напоминания»; у пробного «perioada de probă» и своя льгота, `phones` — его телефоны подключены."""
    trial = plan == "trial"
    what = "perioada de probă" if trial else "abonamentul"
    what_cap = what[0].upper() + what[1:]
    for_ = "abonare" if trial else "plată"
    d, g = valid_until.strftime("%d.%m.%Y"), grace_until.strftime("%d.%m.%Y")
    if kind == "invoice":
        subject = f"DentPilot: nota de plată {pay['reference']} — abonamentul expiră la {d}"
        # условия § 4.5: нота за 14 дней — «în varianta în curs»; сменить — change_note в how_to_pay
        intro = (f"Abonamentul DentPilot pentru {clinic} expiră la {d}. După această dată programul "
                 f"funcționează complet încă {zile(grace_days)}, apoi trece în regim de citire. Nota de plată "
                 f"pentru perioada următoare este în varianta în curs, {tier_line(pay.get('tier'))}.")
    elif kind == "expiring":
        subject = f"DentPilot: {what} expiră în 3 zile ({clinic})"
        intro = (f"{what_cap} DentPilot pentru {clinic} expiră la {d}. După această dată programul "
                 f"funcționează complet încă {zile(grace_days)} (până la {g}), apoi trece în regim de citire.")
    elif kind == "expired":
        subject = f"DentPilot: {what} a expirat — {zile(grace_days)} pentru {for_} ({clinic})"
        intro = (f"{what_cap} DentPilot pentru {clinic} a expirat la {d}. Programul funcționează complet "
                 f"până la {g}; după această dată trece în regim de citire. {_READONLY}")
    elif kind == "last_warning":
        subject = f"DentPilot: de mâine programul trece în regim de citire ({clinic})"
        intro = (f"Mâine, {g}, programul DentPilot pentru {clinic} trece în regim de citire: {what} "
                 f"a expirat la {d}. {_READONLY}")
    elif kind == "readonly":
        subject = f"DentPilot: programul este în regim de citire ({clinic})"
        intro = (f"Din {g} programul DentPilot pentru {clinic} este în regim de citire: {what} a expirat "
                 f"la {d}, iar perioada de {zile(grace_days)} pentru {for_} s-a încheiat. {_READONLY} "
                 f"După plată programul revine singur la lucru complet.")
    else:
        raise ValueError(f"kind: {kind}")
    if trial and phones and kind != "readonly":
        intro += (f"\n\nTelefoanele echipei merg până la {d} și încă {zile(grace_days)}. Ca să meargă mai departe, alegeți la plată și "
                  f"{OPTIUNEA}.")
    return subject, f"Bună ziua,\n\n{intro}\n\n{how_to_pay(pay, card_on)}\n\n{FOOTER}"


def clinic_added_letter(clinic: str, valid_until: datetime, grace_until: datetime, reference: str,
                        amount: int, months: int, tier: str | None, pay_url: str | None = None,
                        page: str | None = None) -> tuple[str, str]:
    """Клинике из «Adaugă clinică» (сразу платной): включена, до какого дня без оплаты и нота — одним письмом."""
    d, g = valid_until.strftime("%d.%m.%Y"), grace_until.strftime("%d.%m.%Y")
    subject = f"DentPilot: {clinic} a fost adăugată în cont — nota de plată {reference}"
    intro = (f"Clinica {clinic} a fost adăugată în contul clinicii și licența ei este activă: programul se "
             f"activează pe calculatorul clinicii cu codul de activare din cont ({CONT_URL}, 7 cifre) și "
             f"pornește imediat. Perioada gratuită de probă este doar pentru prima clinică din cont, așa că "
             f"abonamentul acestei clinici începe de azi.\n\n"
             f"Nota de plată pentru prima perioadă este mai jos — vă rugăm s-o achitați până la {d}. Fără "
             f"plată programul funcționează complet până la {g}, apoi trece în regim de citire. {_READONLY} "
             f"Perioada plătită se numără de azi, nu de la {d}.")
    pay = {"reference": reference, "amount": int(amount), "months": int(months), "tier": tier, "url": pay_url,
           "page": page}
    return subject, f"Bună ziua,\n\n{intro}\n\n{how_to_pay(pay)}\n\n{FOOTER}"


# файла в письме нет — клиник без интернета нет: письмо говорит про СРОК, файл программа забирает сама
# суточным запросом или при активации; в админке файл остаётся — для поддержки
RENEW_NOTE = ("Programul DentPilot preia singur noul termen când are acces la internet, în cel mult o zi "
              "— nu trebuie să faceți nimic.")


CONT_URL = config.BASE_URL.rstrip("/") + "/cont"

# cont de plată: фраза в письме об оплате, когда документ приложен (receipts.py)
RECEIPT_NOTE = ("Contul de plată nr. {number}, cu mențiunea „achitat”, este în atașament (PDF) — pentru "
                "contabilitatea clinicii; îl găsiți oricând și în contul clinicii, {cont}.")


def with_receipt(body: str, number: str, summary: str = "") -> str:
    """Письмо с фразой о приложенном cont de plată — перед подписью. `summary` — строки
    оплаты из того же снимка, что PDF (receipts.summary: № заказа, что, сумма, дата,
    поставщик и сайт — требование maib к письму после оплаты)."""
    note = (summary.rstrip() + "\n\n" if summary else "") + RECEIPT_NOTE.format(number=number, cont=CONT_URL)
    tail = "\n\n" + FOOTER
    if body.endswith(tail):
        return body[:-len(tail)] + "\n\n" + note + tail
    return body + "\n\n" + note


def trial_received(clinic: str, days: int, origin: str = "form") -> tuple[str, str]:
    """Клинике: заявка принята (режим approve) — слова по `origin`; «Adaugă clinică» пишет clinic_added_letter."""
    subject = f"DentPilot: cererea de probă pentru {clinic} a fost primită"
    if origin == "program":
        rest = (f"Programul DentPilot se activează singur pentru {zile(days)} imediat ce aprobăm "
                f"cererea — de obicei în aceeași zi lucrătoare; nu trebuie să faceți nimic. Confirmarea "
                f"vine pe acest e-mail.")
    elif origin == "cont":
        rest = (f"Perioada de probă de {zile(days)} se activează în cel mult o zi lucrătoare — vă "
                f"confirmăm pe acest e-mail. Programul îl descărcați din contul clinicii, {CONT_URL}; la "
                f"prima pornire introduceți aceleași date și codul pe care îl trimitem pe acest e-mail.")
    else:
        rest = (f"Perioada de probă de {zile(days)} se activează în cel mult o zi lucrătoare — vă "
                f"confirmăm pe acest e-mail. Programul îl descărcați de pe {config.SITE_URL.rstrip('/')}/descarca.html; "
                f"la prima pornire introduceți aceleași date și codul pe care îl trimitem pe acest e-mail. "
                f"Instalăm împreună, la "
                f"telefon, dacă doriți.")
    body = (f"Bună ziua,\n\n"
            f"Am primit cererea de perioadă de probă DentPilot pentru {clinic}. {rest}\n\n{FOOTER}")
    return subject, body


def trial_notice(clinic, outcome: str, ip: str, fields: dict | None = None,
                 origin: str = "form") -> tuple[str, str]:
    """Поставщику, по-русски: заявка — кто, что вышло, ссылка на карточку; при повторе `fields` — что написали."""
    program, cont = origin == "program", origin in ("cont", "cont_add")
    if origin == "cont_add":
        dup = ("ПОВТОР из кабинета: «Adaugă clinică» с IDNO или e-mail ЧУЖОЙ клиники (не этого кабинета) — "
               "ничего не заведено, кабинету ответили «scrieți-ne»; ответьте клинике сами")
    elif cont:
        dup = ("ПОВТОР из кабинета: клиника с этим IDNO уже есть, а вошедший Google-ящик — другой; "
               "на ящик клиники ушёл код для подключения этого аккаунта (как у программы на новом "
               "компьютере) — верный код привязывает его к клинике. Кода в журнале нет (у клиники "
               "нет e-mail или лимит) — регистрации отказано словами «scrieți-ne»: ответьте клинике "
               "сами (новый e-mail в карточке, старую запись отвязать)")
    elif program:
        dup = ("ПОВТОР из программы: клиника с этим IDNO или e-mail уже есть — на её e-mail ушёл "
               "код активации (новый компьютер?); если кода нет в журнале, ответьте клинике сами")
    else:
        dup = "ПОВТОР: клиника с этим IDNO или e-mail уже есть, форме отвечено «принято» — ответьте клинике сами"
    what = {"issued": "пробный файл выдан и отправлен клинике"
                      + (" — программа забирает его сама" if program else "")
                      + (" — файл и программа ждут в кабинете" if cont else ""),
            "issued_unmailed": "файл выдан, но письмо клинике НЕ ушло — в карточке «Отправить последний файл письмом»",
            "requested": ("файл НЕ выдан: нет ключа выдачи — клиника кабинета без пробного, нота за первый "
                          "период выставлена; выдайте «standard» до срока оплаты ноты кнопкой в карточке"
                          if origin == "cont_add" else "ждёт решения: выдать пробный кнопкой в админке"
                          + (" — программа активируется сама, как только файл выдан" if program else "")),
            "added": ("включена сама, без пробного и без вашего одобрения (Олег 27.10): файл «standard» на "
                      "срок оплаты ноты, нота за первый период — письмом клинике; делать ничего не нужно"),
            "duplicate": dup}.get(outcome, outcome)
    f = fields or {}
    source = {"program": "из программы", "cont": "из кабинета (вход через Google)",
              "cont_add": "из кабинета: ещё одна клиника кабинета (филиал)"}.get(origin, "с формы /proba")
    subject = (f"DentPilot Cloud: {'новая клиника в кабинете' if origin == 'cont_add' else 'заявка на пробный'} — "
               f"{f.get('name') or clinic['name']}")
    cab = f"  Кабинет: {f['cabinet']}\n" if f.get("cabinet") else ""
    cab += f"  Нота: {f['nota']}\n" if f.get("nota") else ""
    body = (f"Заявка {source} ({ip}):\n\n{cab}"
            f"  Клиника: {f.get('name') or clinic['name']}\n  IDNO: {f.get('idno') or clinic['idno'] or '—'}\n"
            f"  Контакт: {f.get('contact_name') or clinic['contact_name'] or '—'}\n"
            f"  E-mail: {f.get('email') or clinic['email']}\n"
            f"  Телефон: {f.get('phone') or clinic['phone'] or '—'}\n\n"
            f"Итог: {what}.\nКарточка: {config.BASE_URL.rstrip('/')}/admin/clinics/{clinic['id']}"
            f"{' (' + clinic['name'] + ', ' + (clinic['email'] or '—') + ')' if outcome == 'duplicate' else ''}\n")
    return subject, body


# Имя вложения — без диакритики: почтовые программы клиник переносят его как есть
DECLARATION_NAME = "Declaratie-furnizor-DentPilot-Legea-195.pdf"
DECLARATION_NOTE = ("Tot în atașament este Declarația furnizorului privind datele pacienților "
                    "(Legea nr. 195/2024), care confirmă acest lucru: păstrați-o în mapa "
                    "„Legea 195” a clinicii.")


def declaration() -> tuple[str, bytes] | None:
    """Подписанная декларация поставщика вложением: (имя, байты) или None."""
    # читается при каждом письме: PDF кладут на сервер без перезапуска; не PDF — письмо уйдёт без
    # декларации, а не с мусором от имени поставщика
    if not config.DECLARATION:
        return None
    try:
        data = pathlib.Path(config.DECLARATION).read_bytes()
    except OSError as e:
        log.warning("декларация %s не прочитана: %r", config.DECLARATION, e)
        return None
    if not data.startswith(b"%PDF-"):
        log.warning("декларация %s — не PDF, письмо уйдёт без неё", config.DECLARATION)
        return None
    return DECLARATION_NAME, data


FISE = "Fișele pacienților rămân pe calculatorul clinicii; noi nu avem acces la ele."
# пока копию для телефонов не предлагают, письмо о ней молчит
FISE_COPIE = ("Fișele pacienților stau pe calculatorul clinicii; la noi ajunge o copie, criptată, numai dacă alegeți separat opțiunea "
              "pentru telefoanele personalului.")


def license_letter(clinic: str, valid_until: str, plan: str, renew: bool = False,
                   declaration: bool = False, tier: str | None = None, sms_until: str | None = None,
                   gdoc_until: str | None = None) -> tuple[str, str]:
    """Письмо о лицензии по-румынски; файла в нём нет, `*_until` — до какого дня работает ушедшее с варианта."""
    from . import phones     # phones импортирует mail через trial — наверху файла импорт замкнул бы круг
    trial = plan == "trial"
    what = "Perioada de probă DentPilot" if trial else f"Abonamentul {tiers.NAME.get(tier or '', 'DentPilot')}"
    valid = "este valabilă" if trial else "este valabil"
    module = (f" Modulul SMS rămâne pornit până la {ro_date(sms_until)} și se oprește apoi "
              f"({tiers.NAME.get(tier or '', 'DentPilot')}); SMS-urile rămase nu se pierd."
              if sms_until and not trial and tier not in tiers.SMS_TIERS else "")
    module += (f" Calendarele medicilor în Google se actualizează până la {ro_date(gdoc_until)}; apoi programul "
               f"scoate din ele toate programările, și pe cele trecute." if gdoc_until and not trial and tier not in tiers.GDOC_TIERS
               else "")
    site = config.SITE_URL.rstrip("/")
    subject = f"DentPilot: licența pentru {clinic}"
    body = (f"Bună ziua,\n\n"
            f"{what} pentru {clinic} {valid} până la {ro_date(valid_until)}.{module}\n\n"
            + (f"{RENEW_NOTE}\n\n" if renew else "") +
            f"Programul îl descărcați de pe {site}/descarca.html sau din contul clinicii ({CONT_URL}). "
            f"Pe un calculator nou, la prima pornire, introduceți datele clinicii: primiți un cod pe "
            f"acest e-mail și programul se activează.\n\n"
            f"Licența este emisă pentru clinica dumneavoastră și nu se transmite altora. "
            f"{FISE_COPIE if phones.ON else FISE}"
            + (f" {DECLARATION_NOTE}" if declaration else "") + "\n\n"
            + (f"{note}\n\n" if (note := documents_note()) else "")
            + f"{FOOTER}")
    return subject, body


def copie_letter(clinic: str, day: str, closed: bool = False) -> tuple[str, str]:
    """За неделю до стирания копии; `closed` — лицензия отозвана или клиника ушла: оплатой доступ не вернуть."""
    what = ("Accesul de pe telefon s-a închis împreună cu licența, iar telefoanele nu mai deschid copia." if closed else
            "Opțiunea „Acces de pe telefon” nu este plătită, iar telefoanele nu mai deschid copia.")
    back = "" if closed else (" Dacă plătiți până atunci, telefoanele merg din nou, fără să fie legate din nou. "
                              f"Opțiunea se găsește în contul clinicii, fila „Abonament și plăți”: {CONT_URL}.")
    return (f"Copia de pe server se șterge la {day}",
            f"Bună ziua,\n\nClinica {clinic}.\n\n{what} La {day} o ștergem de pe server. "
            f"Datele clinicii rămân întregi în program.{back}\n\n{FOOTER}")


def link_code(clinic: str, code: str, minutes: int, google_email: str, via: str = "Google") -> tuple[str, str]:
    """Код подключения к кабинету — на ящик клиники: кто его читает, тот и решает; проситель и `via` названы."""
    subject = f"DentPilot: codul pentru conectarea contului clinicii {clinic}"
    who = f"Contul Google {google_email}" if via == "Google" else f"Contul {google_email} (intrare prin e-mail)"
    body = (f"Bună ziua,\n\n"
            f"{who} cere acces la contul clinicii {clinic} pe {CONT_URL}. "
            f"Dacă sunteți dvs. sau o persoană din clinică, introduceți în pagina de înregistrare "
            f"codul: {code}\n\n"
            f"Codul este valabil {minutes} minute și se folosește o singură dată.\n\n"
            f"Dacă nu ați cerut acest cod, ignorați mesajul: fără el nimeni nu poate intra în contul "
            f"clinicii.\n\n{FOOTER}")
    return subject, body


def _of_clinics(names: list[str]) -> str:
    """«contul clinicii Zâmbet» / «contul clinicilor Zâmbet și Zâmbet Botanica» — вход убирается из всех клиник
    кабинета разом."""
    if len(names) == 1:
        return f"contul clinicii {names[0]}"
    return f"contul clinicilor {', '.join(names[:-1])} și {names[-1]}"


def unlink_clinic_letter(clinics: list[str], who: str, email: str, when: str) -> tuple[str, str]:
    """На ящик клиники: кто-то из входов кабинета убрал чужой вход («Scoate»). Ящик клиники — ключ входа: письмо
    говорит, как убранному вернуться, и кому писать, если о смене никто не знает."""
    where = _of_clinics(clinics)
    subject = f"DentPilot: acces retras la {where}"
    body = (f"Bună ziua,\n\n"
            f"{who} a scos adresa {email} din {where} la {when}. Adresa nu mai poate intra în cont. "
            f"Pentru a reveni, persoana intră din nou cu codul trimis pe acest e-mail.\n\n"
            f"Dacă nu știți de această schimbare, scrieți-ne la {config.SUPPORT_EMAIL}.\n\n{FOOTER}")
    return subject, body


def unlink_person_letter(clinics: list[str], who: str, day: str) -> tuple[str, str]:
    """Самому убранному: кто и когда; вернуться — тем же кодом на ящик клиники, что и в первый раз."""
    where = _of_clinics(clinics)
    subject = f"DentPilot: accesul la {where}"
    body = (f"Bună ziua,\n\n"
            f"{who} v-a scos din {where} la {day}. Dacă este o greșeală, cereți clinicii codul de pe "
            f"e-mailul ei și intrați din nou.\n\n{FOOTER}")
    return subject, body


def login_code(code: str, minutes: int) -> tuple[str, str]:
    """Код входа в кабинет без Google на введённый ящик; клиника не называется — ящик может быть ничей."""
    subject = "DentPilot: codul de intrare în contul clinicii"
    body = (f"Bună ziua,\n\n"
            f"Codul pentru intrarea în contul clinicii pe {CONT_URL}: {code}\n\n"
            f"Introduceți-l în pagina de intrare. Codul este valabil {minutes} minute și se folosește o "
            f"singură dată.\n\n"
            f"Dacă nu ați cerut acest cod, ignorați mesajul: fără el nimeni nu poate intra în cont cu "
            f"adresa dvs. de e-mail.\n\n{FOOTER}")
    return subject, body


def activation_code(clinic: str, code: str, minutes: int) -> tuple[str, str]:
    """Код активации на новом компьютере — на записанный ящик клиники: код и доказывает, что активирует она."""
    subject = f"DentPilot: codul de activare pentru {clinic}"
    body = (f"Bună ziua,\n\n"
            f"Codul pentru activarea programului DentPilot pe un calculator al clinicii {clinic}: "
            f"{code}\n\n"
            f"Introduceți-l pe pagina de activare a programului. Codul este valabil {minutes} minute "
            f"și se folosește o singură dată.\n\n"
            f"Dacă activați o clinică nouă (filială), folosiți codul din contul clinicii, {CONT_URL} — "
            f"acela leagă calculatorul de filială; acest cod îl leagă de {clinic}.\n\n"
            f"Dacă nu ați cerut acest cod, ignorați mesajul: fără el nimeni nu poate activa "
            f"programul în numele clinicii.\n\n{FOOTER}")
    return subject, body



# ---------- подтверждение ящика клиники (emailconf.py) ----------

# Зачем подтверждать — словами клиники: на этот ящик идут коды и ноты. Один текст на письмо о
# лицензии и на отдельное письмо «Retrimite» из программы.
CONFIRM_WHY = ("Pe această adresă trimitem codurile pentru un calculator nou, codul de intrare în contul "
               "clinicii, notele de plată și înștiințările despre termenul licenței.")


def confirm_lines(url: str, code: str, days: int) -> str:
    return (f"Confirmați adresa de e-mail a clinicii: deschideți linkul și apăsați „Confirmă adresa”:\n"
            f"{url}\n"
            f"sau introduceți în program, la Setări › Licența, codul: {code}\n"
            f"Linkul și codul sunt valabile {zile(days)}. {CONFIRM_WHY}")


def with_confirm(body: str, url: str, code: str, days: int) -> str:
    """Письмо о лицензии неподтверждённой клинике: просьба подтвердить ящик — сразу после первого
    абзаца (срок), до остального: письмо о пробном и есть то, которое клиника откроет первым."""
    parts = body.split("\n\n", 2)
    if len(parts) < 3:
        return body + "\n\n" + confirm_lines(url, code, days)
    return "\n\n".join([parts[0], parts[1], confirm_lines(url, code, days), parts[2]])


def confirm_letter(clinic: str, url: str, code: str, days: int) -> tuple[str, str]:
    """«Retrimite» и «Schimbă adresa» из программы: только подтверждение ящика."""
    subject = f"DentPilot: confirmați adresa de e-mail pentru {clinic}"
    body = (f"Bună ziua,\n\n"
            f"Programul DentPilot pentru {clinic} a cerut confirmarea acestei adrese de e-mail.\n\n"
            f"{confirm_lines(url, code, days)}\n\n"
            f"Dacă nu lucrați cu DentPilot, ignorați mesajul: adresa nu se confirmă fără linkul sau "
            f"codul de mai sus.\n\n{FOOTER}")
    return subject, body


# ---------- документы поставщика в кабинете (contracts.py) ----------

DOCUMENTS_URL = CONT_URL + "/documente"


def documents_note() -> str:
    """Строка о договоре в кабинете; '' — пока DP_CONTRACT не файл: документа, которого нет, письмо не обещает."""
    if not config.CONTRACT or not pathlib.Path(config.CONTRACT).is_file():
        return ""
    return (f"Contractul de licență și Acordul de prelucrare a datelor, semnate de furnizor, le găsiți în contul "
            f"clinicii: {DOCUMENTS_URL} — de descărcat pentru contabilitatea clinicii; acolo puteți încărca și "
            f"exemplarul semnat de clinică. Tot acolo sunt modelele de documente pentru Legea 195 (informarea "
            f"pacienților, registrul de evidență, criptarea calculatorului, lista de verificare) — se completează "
            f"în browser și se tipăresc.")

