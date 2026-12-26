"""Страница заявки `/app/cerere/<код>`: форма, «отправлено» и состояние; обе версии, RO и RU, в одной странице."""
# имя, телефон и причину сервер не получает: форма никуда не отправляется, поля читает и шифрует `cerere.js`
from __future__ import annotations

from datetime import datetime, timedelta

from . import catalog, config, sms, views
from .catalog_page import CERERE_CSS, CERERE_JS, SEAL_JS, _near, _page, asset_url, both, esc, initials, say

DAYS = 5                        # плиток с открытыми днями
AHEAD = 14                      # дальше этого открытый день не ищем
NOON, AFTER = "12:00", "15:00"
PARTI = ("dimineata", "pranz", "dupa_amiaza", "oricand")        # ключи содержимого заявки — app_wire.json
MOTIVE = ("consultatie", "durere", "igienizare", "control", "altceva")
NAME_MAX, PHONE_MAX = 80, 24
SHORT = (("Lu", "Ma", "Mi", "Jo", "Vi", "Sâ", "Du"), ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"))
MONTHS = (("ian.", "feb.", "mart.", "apr.", "mai", "iun.", "iul.", "aug.", "sept.", "oct.", "nov.", "dec."),
          ("янв.", "фев.", "мар.", "апр.", "мая", "июн.", "июл.", "авг.", "сен.", "окт.", "ноя.", "дек."))
WEEK_RU = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")

T = {
    "title": ("Cere o programare", "Заявка на приём"),
    "lead": ("Alegeți ziua și partea zilei. Ora exactă o stabilește clinica la telefon.",
             "Выберите день и время дня. Точное время клиника назначит по телефону."),
    "proba": ("Funcție nouă, în perioada de probă. Dacă nu vă sună nimeni, sunați la clinică.",
              "Новая функция, на пробном периоде. Если вам не позвонили, позвоните в клинику."),
    "zi": ("Ziua", "День"),
    "shut": ("{zi} — închis", "{zi} — закрыто"),
    "parte": ("Partea zilei", "Время дня"),
    "dimineata": ("Dimineața", "Утром"),
    "pranz": ("La prânz", "Днём"),
    "dupa_amiaza": ("După-amiaza", "После обеда"),
    "oricand": ("Oricând", "В любое время"),
    "motiv": ("Motivul", "Причина"),
    "consultatie": ("Consultație", "Консультация"),
    "durere": ("Durere", "Боль"),
    "igienizare": ("Igienizare", "Гигиена"),
    "control": ("Control", "Осмотр"),
    "altceva": ("Altceva", "Другое"),
    "fost": ("Ați mai fost la această clinică?", "Вы уже бывали в этой клинике?"),
    "da": ("Da", "Да"),
    "nu": ("Nu", "Нет"),
    "nume": ("Numele și prenumele", "Имя и фамилия"),
    "tel": ("Telefonul", "Телефон"),
    "tel_t": ("Clinica sună la acest număr.", "На этот номер позвонит клиника."),
    "acord": ("Sunt de acord ca {clinica} să mă sune pentru programare.",
              "Разрешаю клинике {clinica} позвонить мне по поводу записи."),
    "inca": ("Cererea nu este încă o programare. Clinica vă sună și stabiliți împreună ora.",
             "Заявка — ещё не запись. Клиника позвонит, и вы вместе выберете время."),
    "send": ("Trimite cererea", "Отправить заявку"),
    "sending": ("Se trimite…", "Отправляется…"),
    "secret": ("Cererea se criptează în telefon. Serverul DentPilot nu poate citi cererile stocate. "
               "Fără cont și fără cod prin SMS.",
               "Заявка шифруется в телефоне. Сервер DentPilot не может прочитать сохранённые заявки. "
               "Без регистрации и кода по SMS."),
    "privacy": ("Cum folosim datele", "Как мы используем данные"),
    "e_zi": ("Alegeți ziua.", "Выберите день."),
    "e_parte": ("Alegeți partea zilei.", "Выберите время дня."),
    "e_motiv": ("Alegeți motivul.", "Выберите причину."),
    "e_nume": ("Scrieți numele și prenumele.", "Напишите имя и фамилию."),
    "e_tel": ("Numărul pare incomplet — verificați-l.", "Номер неполный — проверьте."),
    "e_acord": ("Fără acordul dvs. clinica nu vă poate suna.", "Без вашего согласия клиника не сможет позвонить."),
    "sent": ("Cererea a fost trimisă", "Заявка отправлена"),
    "sent_t": ("{clinica} vă va suna în programul de lucru.", "{clinica} позвонит вам в часы работы."),
    "exact": ("ora exactă — la telefon", "точное время — по телефону"),
    "first": ("prima dată la această clinică", "впервые в этой клинике"),
    "again": ("ați mai fost la această clinică", "вы уже бывали в этой клинике"),
    "state": ("Starea cererii", "Состояние заявки"),
    "silent": ("Nu v-a sunat până mâine? Sunați dvs.: {telefon}", "Не позвонили до завтра? Позвоните сами: {telefon}"),
    "kept": ("Serverul DentPilot păstrează cererea criptată până o preia clinica, cel mult 14 zile, apoi o șterge.",
             "Сервер DentPilot хранит зашифрованную заявку, пока её не заберёт клиника, но не больше 14 дней, "
             "потом стирает."),
}
_NOT_YET = ("Cererea nu este încă o programare.", "Заявка — ещё не запись.")
# состояние → (метка, строка под ней)
STATES = {
    "wait": (("Trimisă · clinica o vede când pornește calculatorul",
              "Отправлена · клиника увидит, когда включит компьютер"), _NOT_YET),
    "open": (("Primită de clinică · așteptați apelul", "Клиника получила · ждите звонка"), _NOT_YET),
    "booked": (("Programată · ora stabilită la telefon", "Вы записаны · время назначено по телефону"), None),
    "closed": (("Închisă", "Закрыта"),
               ("Clinica a închis cererea. Dacă mai aveți nevoie de o programare, sunați la clinică.",
                "Клиника закрыла заявку. Если приём ещё нужен, позвоните в клинику.")),
    "unread": (("Nu poate fi citită", "Не удалось прочитать"),
               ("Clinica nu a putut deschide cererea. Sunați la clinică sau trimiteți o cerere nouă.",
                "Клиника не смогла открыть заявку. Позвоните или отправьте новую.")),
    "expired": (("Nu a ajuns", "Не дошла"),
                ("Clinica nu a preluat cererea și am șters-o de pe server. Sunați la clinică.",
                 "Клиника не забрала заявку, мы стёрли её с сервера. Позвоните в клинику.")),
    "gone": (("Nu se mai păstrează", "Больше не хранится"),
             ("Serverul DentPilot nu mai are date despre această cerere. Dacă mai aveți nevoie de o programare, "
              "sunați la clinică.",
              "На сервере DentPilot больше нет данных об этой заявке. Если приём ещё нужен, позвоните в клинику.")),
}
_LATER = ("Cererea nu s-a trimis. Încercați mai târziu sau sunați la clinică.",
          "Заявка не отправлена. Попробуйте позже или позвоните в клинику.")
_NO_CRYPTO = ("Acest browser nu poate cripta cererea. Deschideți pagina în Chrome sau Safari ori sunați la clinică.",
              "Этот браузер не может зашифровать заявку. Откройте страницу в Chrome или Safari либо позвоните в клинику.")
# код отказа → слова: `unsent` и `unsure` ставит сам телефон, незнакомый код показывается как `unknown`
REFUSALS = {
    "unsent": ("Cererea nu s-a trimis: telefonul nu are internet. Încercați din nou — datele au rămas în formular.",
               "Заявка не отправлена: нет интернета. Попробуйте ещё раз — данные остались в форме."),
    "unsure": ("Nu știm dacă cererea a ajuns. Apăsați din nou „Trimite cererea”: clinica nu o primește de două ori.",
               "Неизвестно, дошла ли заявка. Нажмите «Отправить заявку» ещё раз: дважды она не придёт."),
    "one_a_day": ("Ați trimis deja o cerere acestei clinici în ultimele 24 de ore. Dacă nu v-a sunat nimeni, sunați la clinică.",
                  "Вы уже отправили заявку в эту клинику за последние сутки. Если вам не позвонили — позвоните сами."),
    "blocked": ("Cererea nu s-a trimis. De aici nu se poate trimite acum o cerere acestei clinici. "
                "Pentru programare, sunați la clinică.",
                "Заявка не отправлена. Отсюда сейчас нельзя отправить заявку в эту клинику. "
                "Чтобы записаться, позвоните в клинику."),
    "day_limit": ("Ați trimis deja mai multe cereri azi. Încercați mâine sau sunați la clinică.",
                  "Сегодня вы уже отправили несколько заявок. Попробуйте завтра или позвоните в клинику."),
    "slow_down": ("Prea multe încercări. Încercați din nou peste câteva minute.",
                  "Слишком много попыток. Попробуйте через несколько минут."),
    "cereri_off": ("Clinica nu mai primește cereri prin aplicație. Cererea nu s-a trimis — sunați la clinică.",
                   "Клиника больше не принимает заявки через приложение. Заявка не отправлена — позвоните в клинику."),
    "no_crypto": _NO_CRYPTO,
    "form_old": ("Pagina a stat deschisă prea mult. Cererea nu s-a trimis — reîncărcați pagina.",
                 "Страница открыта слишком давно. Заявка не отправлена — обновите страницу."),
    "unknown": _LATER,
}
_CAL = "<rect x='3.5' y='5' width='17' height='15.5' rx='2.5'/><path d='M3.5 10h17M8.5 3v4M15.5 3v4'/>"
_LOCK = "<rect x='5' y='10.5' width='14' height='10' rx='2.2'/><path d='M8.5 10.5V7.8a3.5 3.5 0 0 1 7 0v2.7'/>"
_PLANE = "<path d='M20.5 3.5 10 14'/><path d='M20.5 3.5 14 20.5l-4-6.5-6.5-4z'/>"
_TICK = "<path d='M20 6 9 17l-5-5'/>"
_BACK = "<path d='M15 5l-7 7 7 7'/>"


def _svg(path: str, size: int = 20) -> str:
    return (f"<svg width='{size}' height='{size}' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='2' "
            f"stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>{path}</svg>")


def _say(key: str, **values) -> str:
    return say(key, values, words=T)


def _hm(a: str, b: str) -> str:
    return "–".join(t[:2] if t.endswith(":00") else t for t in (a, b))


def _parts(opens: str, closes: str, after: str = "") -> list[str]:
    """Часы четырёх частей дня по часам клиники; '' — в эту часть она закрыта или та уже прошла (`after`)."""
    opens = max(opens, after)
    spans = ((opens, min(closes, NOON)), (max(opens, NOON), min(closes, AFTER)), (max(opens, AFTER), closes), (opens, closes))
    return [_hm(a, b) if a < b else "" for a, b in spans]


def days(hours: list, now: datetime) -> tuple[list[dict], list[int]]:
    """(ближайшие открытые дни, дни недели, закрытые между ними); часы не указаны — дни подряд, часов у частей нет."""
    at, out, shut = sms.local(now), [], []
    for n in range(AHEAD):
        day = at.date() + timedelta(days=n)
        if any(hours):
            span = hours[day.weekday()]
            # у начатого дня остались только следующие часы: заявку на прошедшее утро клиника не выполнит
            parts = _parts(*span, f"{at.hour + 1:02d}:00" if not n else "") if span else []
            if not span:
                shut.append(day.weekday())
            if not span or not parts[3]:
                continue
        else:
            parts = ["*"] * 4
        out.append({"day": day, "parts": parts})
        if len(out) == DAYS:
            break
    return out, sorted(set(shut))


def _radio(name: str, value: str, inner: str, attrs: str = "") -> str:
    return f"<label class='pick'><input type='radio' name='{name}' value='{value}'{attrs}><span>{inner}</span></label>"


def _err(name: str) -> str:
    return f"<p class='err' id='e-{name}' hidden>{_say('e_' + name)}</p>"


def _set(name: str, cls: str, inner: str, side: str = "", err: bool = True) -> str:
    said = f" aria-describedby='e-{name}'" if err else ""
    return (f"<fieldset class='fs' id='f-{name}'{said}><legend class='fh'>{_say(name)}{side}</legend>"
            f"<div class='{cls}'>{inner}</div>{_err(name) if err else ''}</fieldset>")


def _form(crd: dict, now: datetime) -> str:
    open_days, shut = days(crd["hours"], now)
    tiles = ""
    for d in open_days:
        day, wd = d["day"], d["day"].weekday()
        tiles += _radio("zi", f"{day}", f"<small>{both(SHORT[0][wd], SHORT[1][wd])}</small><b>{day:%d}</b>"
                                        f"<small>{both(MONTHS[0][day.month - 1], MONTHS[1][day.month - 1])}</small>",
                        f" data-parti='{'|'.join(d['parts'])}'")
    side = ""
    if shut:
        ro, ru = (", ".join(names[i] for i in shut) for names in (catalog.DAYS, WEEK_RU))
        side = f" <span class='side'>{say('shut', {'zi': ro}, {'zi': ru}, words=T)}</span>"
    parts = "".join(_radio("parte", k, f"{_say(k)}<small data-ore></small>") for k in PARTI)
    why = "".join(_radio("motiv", k, _say(k)) for k in MOTIVE)
    fost = _radio("fost", "da", _say("da")) + _radio("fost", "nu", _say("nu"))
    name = f"<b>{esc(crd['name'])}</b>"
    acord = both(*(esc(t).replace("{clinica}", name) for t in T["acord"]))
    privacy = (f"<a href='{esc(config.SITE_URL.rstrip('/'))}/privacy.html#cereri' target='_blank' rel='noopener'>"
               f"{_say('privacy')}</a>")
    refusals = "".join(f"<span data-cod='{k}' hidden>{both(esc(ro), esc(ru))}</span>" for k, (ro, ru) in REFUSALS.items())
    return (f"<form id='forma' novalidate hidden><h1>{_say('title')} <span class='beta'>Beta</span></h1><p class='lead'>{_say('lead')}</p>"
            f"<p class='proba'>{_say('proba')}</p>"
            + _set("zi", "days", tiles, side) + _set("parte", "part", parts) + _set("motiv", "pills", why)
            + _set("fost", "yn", fost, err=False)
            + f"<label class='fh' for='nume'>{_say('nume')}</label><input class='inp' id='nume' name='nume' type='text' "
              f"autocomplete='name' maxlength='{NAME_MAX}' aria-describedby='e-nume'>{_err('nume')}"
              f"<label class='fh' for='tel'>{_say('tel')}</label><input class='inp' id='tel' name='tel' type='tel' "
              f"inputmode='tel' autocomplete='tel' maxlength='{PHONE_MAX}' aria-describedby='h-tel e-tel'>"
              f"<p class='under' id='h-tel'>{_say('tel_t')}</p>{_err('tel')}"
              "<div class='hp' aria-hidden='true'><input name='web' id='web' type='text' tabindex='-1' autocomplete='off'></div>"
              f"<label class='agree'><input type='checkbox' id='acord' aria-describedby='e-acord'>"
              f"<i>{_svg(_TICK, 16)}</i><span>{acord}</span></label>{_err('acord')}"
              f"<p class='warn'>{views._ic('clock', 20)}<span>{_say('inca')}</span></p>"
              f"<div class='refuz' id='refuz' role='alert' hidden>{refusals}</div>"
              f"<button class='btn yes send' id='trimite'>{_svg(_PLANE)}<span>{_say('send')}</span>"
              f"<span hidden>{_say('sending')}</span></button></form>"
              f"<div class='note' id='secret' hidden>{_svg(_LOCK)}<p>{_say('secret')} {privacy}</p></div>")


def _row(icon: str, head: str, under: str, attrs: str = "") -> str:
    return f"<div class='r'{attrs}>{icon}<div><b>{head}</b><span>{under}</span></div></div>"


def _sent(crd: dict) -> str:
    """Экран «отправлено»: день, причину, имя и телефон вписывает скрипт, пока страница открыта."""
    name, tel = esc(crd["name"]), f"<a href='{esc(catalog.tel(crd['phone']))}'>{esc(crd['phone'])}</a>"
    chips = "".join(f"<span class='chip s{'' if k in ('wait', 'open', 'booked') else ' off'}' data-st='{k}' hidden>"
                    f"{both(esc(ro), esc(ru))}</span>" for k, ((ro, ru), _) in STATES.items())
    under = "".join(f"<p class='note' data-st='{k}' hidden>{views._ic('clock', 20)}<span>{both(*map(esc, t))}</span></p>"
                    for k, (_, t) in STATES.items() if t)
    silent = both(*(esc(t).replace("{telefon}", tel) for t in T["silent"]))
    fill = both("<i data-ro></i>", "<i data-ru></i>")
    rows = (_row(views._ic("building", 20), name, _near(crd))
            + _row(_svg(_CAL), f"<span id='s-zi'>{fill}</span>", _say("exact"), " data-now")
            + _row(views._ic("list", 20), f"<span id='s-motiv'>{fill}</span>",
                   f"<span data-fost='nu' hidden>{_say('first')}</span><span data-fost='da' hidden>{_say('again')}</span>",
                   " data-now")
            + _row(views._ic("user", 20), "<span id='s-nume'></span>", "<span id='s-tel'></span>", " data-now"))
    return (f"<section id='stare' hidden><div class='done' data-st='wait open' hidden><p class='okc'>{_svg(_TICK, 34)}</p>"
            f"<h1 tabindex='-1'>{_say('sent')}</h1><p>{say('sent_t', {'clinica': crd['name']}, words=T)}</p></div>"
            f"<h1 tabindex='-1' data-st='booked closed unread expired gone' hidden>{_say('state')}</h1>"
            f"<div class='card sum'>{rows}</div>"
            f"<div class='stline' role='status'><span>{_say('state')}</span>{chips}</div>{under}"
            f"<p class='silent' data-st='wait open' hidden>{silent}</p>"
            f"<div class='row2'><a class='btn sm' href='{esc(catalog.tel(crd['phone']))}'>{views._ic('call', 20)}{say('call')}</a></div>"
            + (f"<button type='button' class='btn yes send' id='noua' hidden>{_svg(_CAL)}{say('ask')}</button>"
               if crd["cereri"] else "")
            + f"<div class='note' data-st='wait' hidden>{_svg(_LOCK)}<p>{_say('kept')}</p></div></section>")


def page(crd: dict, to: dict | None, mark: str, src: str, now: datetime) -> str:
    """Форма клиники и состояние заявки; `to` пуст — клиника заявок не принимает: остаётся состояние и «Sună»."""
    bar = (f"<a class='back' href='/c/{esc(crd['code'])}'>{_svg(_BACK, 22)}<span>{esc(crd['name'])}</span></a>")
    head = (f"<div class='fhead'><span class='ava' aria-hidden='true'>{esc(initials(crd['name']))}</span><div>"
            f"<p class='fnm'>{esc(crd['name'])}</p><p class='ad'>{_near(crd)}</p></div></div>")
    call = (f"<a class='btn sm' href='{esc(catalog.tel(crd['phone']))}'>{views._ic('call', 20)}{say('call')}</a>")
    # без скрипта или шифрования форма осталась бы немой: слова об этом видны, пока скрипт их не спрячет
    if to:
        body = (f"<div class='card late' id='fara'><p>{both(*map(esc, _NO_CRYPTO))}</p>{call}</div>" + _form(crd, now))
        data = "".join(f" data-{k}='{esc(v)}'" for k, v in (
            ("clinica", crd["code"]), ("clinic", to["clinic"]), ("kid", to["kid"]), ("pk", to["pk"]), ("form", mark), ("src", src),
            # время заявки — от часов сервера: телефон со сбитой датой отправил бы «старую», программа её отвергнет
            ("now", str(int(now.timestamp() * 1000))),
            ("seal", asset_url(SEAL_JS))))
    else:
        body = f"<div class='card' id='fara'><p>{say('phone_only')}</p>{call}</div>"
        data = f" data-clinica='{esc(crd['code'])}'"
    return _page(T["title"][0], T["title"][1], bar, f"<div id='cap'>{head}</div>{body}{_sent(crd)}", "find", data,
                 f"<link rel='stylesheet' href='{asset_url(CERERE_CSS)}'>"
                 f"<script type='module' src='{asset_url(CERERE_JS)}'></script>")
