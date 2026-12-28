"""Страница заявки `/app/cerere/<код>`: форма, «отправлено» и состояние; обе версии, RO и RU, в одной странице."""
# имя, телефон и причину сервер не получает: форма никуда не отправляется, поля читает и шифрует `cerere.js`
from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta

from . import catalog, config, sms, views
from .catalog_page import CERERE_CSS, CERERE_JS, SEAL_JS, _near, _page, asset_url, both, esc, initials, install, say

DAYS = 5                        # плиток с открытыми днями
AHEAD = 14                      # дальше этого открытый день для плитки не ищем
FAR = 2                         # месяцев вперёд в календаре «Altă zi»
NOON, AFTER = "12:00", "15:00"
PARTI = ("dimineata", "pranz", "dupa_amiaza", "oricand")        # ключи содержимого заявки — app_wire.json
MOTIVE = ("consultatie", "durere", "igienizare", "control", "altceva")
NAME_MAX, PHONE_MAX = 80, 24
SHORT = (("Lu", "Ma", "Mi", "Jo", "Vi", "Sâ", "Du"), ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"))
MONTHS = (("ian.", "feb.", "mart.", "apr.", "mai", "iun.", "iul.", "aug.", "sept.", "oct.", "nov.", "dec."),
          ("янв.", "фев.", "мар.", "апр.", "мая", "июн.", "июл.", "авг.", "сен.", "окт.", "ноя.", "дек."))
WEEK_RU = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")
# «по воскресеньям закрыто»: день недели и месяц в падеже этой фразы
ON_DAYS = (("lunea", "marțea", "miercurea", "joia", "vinerea", "sâmbăta", "duminica"),
           ("понедельникам", "вторникам", "средам", "четвергам", "пятницам", "субботам", "воскресеньям"))
OF_MONTH_RU = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")

T = {
    "title": ("Cere o programare", "Заявка на приём"),
    "lead": ("Alegeți ziua și partea zilei. Ora exactă o stabilește clinica la telefon.",
             "Выберите день и время дня. Точное время клиника назначит по телефону."),
    "proba": ("Funcție nouă, în perioada de probă. Dacă nu vă sună nimeni, sunați la clinică.",
              "Новая функция, на пробном периоде. Если вам не позвонили, позвоните в клинику."),
    "zi": ("Ziua", "День"),
    "shut": ("{zi} — închis", "{zi} — закрыто"),
    "alta": ("Altă zi", "Другой день"),
    "schimba": ("Schimbă", "Изменить"),
    "inchide": ("Închide", "Закрыть"),
    "inapoi": ("Luna precedentă", "Предыдущий месяц"),
    "inainte": ("Luna următoare", "Следующий месяц"),
    "inchis": ("închis", "закрыто"),
    "inchisa": ("{zile} clinica este închisă.", "По {zile} клиника закрыта."),
    "pana": ("Puteți alege o zi până la {data}.", "Можно выбрать день до {data} включительно."),
    "scos": ("Partea zilei aleasă mai înainte nu este disponibilă în această zi. Alegeți alta.",
             "Выбранного раньше времени в этот день нет. Выберите другое."),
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
    "pastrez": ("Păstrează vizitele la această clinică pe telefon.", "Хранить визиты в этой клинике на телефоне."),
    "pastrez_t": ("Dacă clinica folosește „Vizitele mele”, ziua și ora apar la „Clinica mea” după ce vă programează.",
                  "Если клиника пользуется «Моими визитами», день и час появятся на экране «Моя клиника» после записи."),
    "e_acord": ("Fără acordul dvs. clinica nu vă poate suna.", "Без вашего согласия клиника не сможет позвонить."),
    "sent": ("Cererea a fost trimisă", "Заявка отправлена"),
    "sent_t": ("{clinica} vă va suna în programul de lucru.", "{clinica} позвонит вам в часы работы."),
    "exact": ("ora exactă — la telefon", "точное время — по телефону"),
    "first": ("prima dată la această clinică", "впервые в этой клинике"),
    "again": ("ați mai fost la această clinică", "вы уже бывали в этой клинике"),
    "state": ("Starea cererii", "Состояние заявки"),
    "silent": ("Nu v-a sunat până mâine? Sunați dvs.: {telefon}", "Не позвонили до завтра? Позвоните сами: {telefon}"),
    "pune": ("Starea cererii și telefonul clinicii, la o atingere.", "Состояние заявки и телефон клиники — в одно касание."),
    "aici": ("Starea cererii rămâne aici, în browser. O găsiți la „Clinica mea”.",
             "Состояние заявки останется здесь, в браузере. Оно на экране «Моя клиника»."),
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
_NEXT = "<path d='M9 5l7 7-7 7'/>"


def _svg(path: str, size: int = 20) -> str:
    return (f"<svg width='{size}' height='{size}' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='2' "
            f"stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>{path}</svg>")


def _say(key: str, **values) -> str:
    return say(key, values, words=T)


def _hm(a: str, b: str) -> str:
    return "–".join(t[:2] if t.endswith(":00") else t for t in (a, b))


def _parts(day: list, after: str = "") -> list[str]:
    """Часы четырёх частей дня по часам клиники; '' — в эту часть она закрыта или та уже прошла (`after`)."""
    out = []
    for lo, hi in (("", NOON), (NOON, AFTER), (AFTER, "24:00"), ("", "24:00")):
        cut = [(max(a, lo, after), min(b, hi)) for a, b in catalog.bits(day)]
        out.append(", ".join(_hm(a, b) for a, b in cut if a < b))
    return out


def until(day: date) -> date:
    """Последний день календаря: то же число через `FAR` месяцев, а где его нет — конец того месяца."""
    y, m = divmod(day.year * 12 + day.month - 1 + FAR, 12)
    return date(y, m + 1, min(day.day, monthrange(y, m + 1)[1]))


def span(hours: list, now: datetime) -> list[dict]:
    """Дни от сегодня до предела: `parts` пуст — клиника закрыта, без последней части — часы этого дня прошли."""
    at, out = sms.local(now), []
    day, end = at.date(), until(at.date())
    while day <= end:
        parts = ["*"] * 4               # часы не указаны
        if any(hours):
            open_ = hours[day.weekday()]
            # у начатого дня остались только следующие часы: заявку на прошедшее утро клиника не выполнит
            parts = _parts(open_, f"{at.hour + 1:02d}:00" if day == at.date() else "") if open_ else []
        out.append({"day": day, "parts": parts})
        day += timedelta(days=1)
    return out


def days(hours: list, now: datetime) -> tuple[list[dict], list[int]]:
    """(ближайшие открытые дни, дни недели, закрытые между ними)."""
    out, shut = [], set()
    for d in span(hours, now)[:AHEAD]:
        if not d["parts"]:
            shut.add(d["day"].weekday())
        elif d["parts"][3]:
            out.append(d)
            if len(out) == DAYS:
                break
    return out, sorted(shut)


def _radio(name: str, value: str, inner: str, attrs: str = "") -> str:
    return f"<label class='pick'><input type='radio' name='{name}' value='{value}'{attrs}><span>{inner}</span></label>"


def _err(name: str) -> str:
    return f"<p class='err' id='e-{name}' hidden>{_say('e_' + name)}</p>"


def _set(name: str, cls: str, inner: str, side: str = "", err: bool = True, under: str = "") -> str:
    said = f" aria-describedby='e-{name}'" if err else ""
    return (f"<fieldset class='fs' id='f-{name}'{said}><legend class='fh'>{_say(name)}{side}</legend>"
            f"<div class='{cls}'>{inner}</div>{under}{_err(name) if err else ''}</fieldset>")


def _label(key: str) -> str:
    """Имя кнопки без слов на ней; на языке страницы его ставит `pacient.js`."""
    ro, ru = map(esc, T[key])
    return f" aria-label='{ro}' data-label-ro='{ro}' data-label-ru='{ru}'"


def _joined(words: list[str], last: str) -> str:
    return last.join(x for x in (", ".join(words[:-1]), words[-1]) if x)


def _calendar(hours: list, now: datetime) -> str:
    """Лист «Altă zi»: дни до предела — кнопки с часами частей дня, закрытые не выбираются; водит им `cerere.js`."""
    known = {d["day"]: d for d in span(hours, now)}
    first, end = min(known), max(known)
    months = sorted({(d.year, d.month) for d in known})
    names, tables = "", ""
    # высота листа у месяцев одна: иначе стрелка месяца уходила бы из-под пальца
    tall = max((date(y, m, 1).weekday() + monthrange(y, m)[1] + 6) // 7 for y, m in months)
    for i, (y, m) in enumerate(months):
        names += (f"<b id='luna-{i}' data-luna='{i}'{' hidden' if i else ''}>"
                  f"{both(f'{views.LUNI[m - 1]} {y}', f'{views._MONTHS_RU[m - 1]} {y}')}</b>")
        cells = ["<td></td>"] * date(y, m, 1).weekday()
        for n in range(1, monthrange(y, m)[1] + 1):
            d = known.get(date(y, m, n))
            if d is None:
                cells.append(f"<td><span>{n}</span></td>")
                continue
            ok = d["parts"] and d["parts"][3]
            state = f" data-parti='{'|'.join(d['parts'])}'" if ok else " aria-disabled='true'" + ("" if d["parts"] else " class='off'")
            cells.append(f"<td><button type='button' tabindex='-1' data-zi='{d['day']}'{state}>{n}</button></td>")
        cells += ["<td></td>"] * (tall * 7 - len(cells))
        rows = "".join(f"<tr>{''.join(cells[k:k + 7])}</tr>" for k in range(0, len(cells), 7))
        head = "".join(f"<th scope='col'>{both(a, b)}</th>" for a, b in zip(*SHORT, strict=True))
        tables += (f"<table role='grid' aria-labelledby='luna-{i}' data-luna='{i}'{' hidden' if i else ''}>"
                   f"<thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>")
    shut = [k for k in range(7) if any(hours) and not hours[k]]
    why = [T["pana"][lng].format(data=f"{end.day} {names_[end.month - 1]}") for lng, names_ in enumerate((views.LUNI, OF_MONTH_RU))]
    if shut:
        for lng, last in enumerate((" și ", " и ")):
            said = T["inchisa"][lng].format(zile=_joined([ON_DAYS[lng][k] for k in shut], last))
            why[lng] = f"{said[0].upper()}{said[1:]} {why[lng]}"
    night = int(sms.day_start(first + timedelta(days=1)).timestamp() * 1000)
    closed = both(*map(esc, T["inchis"]))
    return (f"<dialog id='foaie' class='foaie' aria-labelledby='foaie-t' aria-describedby='foaie-d' data-noapte='{night}'>"
            f"<div class='fo'><div class='fo-h'><h2 id='foaie-t'>{_say('alta')}</h2>"
            f"<button type='button' class='sq x' id='inchide'{_label('inchide')}>{views._ic('x', 24)}</button></div>"
            f"<div class='fo-m'><button type='button' class='sq' id='luna-inapoi'{_label('inapoi')}>{_svg(_BACK)}</button>"
            f"<div role='status'>{names}</div>"
            f"<button type='button' class='sq' id='luna-inainte'{_label('inainte')}>{_svg(_NEXT)}</button></div>"
            f"{tables}<p id='foaie-d'>{both(*map(esc, why))}</p><span id='inchis' hidden>{closed}</span></div></dialog>")


def _keep(ios: bool) -> str:
    """Галочка «хранить визиты»: пустая, открывает её `cerere.js` там, где телефон их удержит."""
    return (f"<label class='agree' id='f-pastrez'{' data-ios' if ios else ''} hidden><input type='checkbox' id='pastrez'>"
            f"<i>{_svg(_TICK, 16)}</i><span>{_say('pastrez')}<small>{_say('pastrez_t')}</small></span></label>")


def _form(crd: dict, now: datetime, keep: str = "") -> str:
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
    # выбранный в календаре день лежит в скрытом поле: скрытая радиокнопка отняла бы у плиток клавишу Tab
    far = (f"<button type='button' class='alta' id='alta' aria-haspopup='dialog'>{_svg(_CAL)}"
           f"<span class='alta-n'>{_say('alta')}</span><span class='alta-n' id='alta-zi' hidden>{both('<i data-ro></i>', '<i data-ru></i>')}</span>"
           f"<em hidden>{_say('schimba')}</em>{_svg(_NEXT)}</button><input type='hidden' id='departe'>")
    gone = f"<div role='status'><p class='under' id='scos' hidden>{_say('scos')}</p></div>"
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
            + _set("zi", "days", tiles, side, under=far) + _set("parte", "part", parts, under=gone) + _set("motiv", "pills", why)
            + _set("fost", "yn", fost, err=False)
            + f"<label class='fh' for='nume'>{_say('nume')}</label><input class='inp' id='nume' name='nume' type='text' "
              f"autocomplete='name' maxlength='{NAME_MAX}' aria-describedby='e-nume'>{_err('nume')}"
              f"<label class='fh' for='tel'>{_say('tel')}</label><input class='inp' id='tel' name='tel' type='tel' "
              f"inputmode='tel' autocomplete='tel' maxlength='{PHONE_MAX}' aria-describedby='h-tel e-tel'>"
              f"<p class='under' id='h-tel'>{_say('tel_t')}</p>{_err('tel')}"
              "<div class='hp' aria-hidden='true'><input name='web' id='web' type='text' tabindex='-1' autocomplete='off'></div>"
              f"<label class='agree'><input type='checkbox' id='acord' aria-describedby='e-acord'>"
              f"<i>{_svg(_TICK, 16)}</i><span>{acord}</span></label>{_err('acord')}{keep}"
              f"<p class='warn'>{views._ic('clock', 20)}<span>{_say('inca')}</span></p>"
              f"<div class='refuz' id='refuz' role='alert' hidden>{refusals}</div>"
              f"<button class='btn yes send' id='trimite'>{_svg(_PLANE)}<span>{_say('send')}</span>"
              f"<span hidden>{_say('sending')}</span></button></form>"
              f"<div class='note' id='secret' hidden>{_svg(_LOCK)}<p>{_say('secret')} {privacy}</p></div>{_calendar(crd['hours'], now)}")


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
            + f"<div data-st='wait open booked' hidden>{install(_say('pune'))}"
              f"<p class='note' data-iphone hidden>{views._ic('phone', 20)}<span>{_say('aici')}</span></p></div>"
            + (f"<button type='button' class='btn yes send' id='noua' hidden>{_svg(_CAL)}{say('ask')}</button>"
               if crd["cereri"] else "")
            + f"<div class='note' data-st='wait' hidden>{_svg(_LOCK)}<p>{_say('kept')}</p></div></section>")


def page(crd: dict, to: dict | None, mark: str, src: str, now: datetime, keep: bool = False, ios: bool = False) -> str:
    """Форма клиники и состояние заявки; `to` пуст — клиника заявок не принимает: остаётся состояние и «Sună».

    `keep` — предложить хранить визиты, `ios` — и на iPhone."""
    bar = (f"<a class='back' href='/c/{esc(crd['code'])}'>{_svg(_BACK, 22)}<span>{esc(crd['name'])}</span></a>")
    head = (f"<div class='fhead'><span class='ava' aria-hidden='true'>{esc(initials(crd['name']))}</span><div>"
            f"<p class='fnm'>{esc(crd['name'])}</p><p class='ad'>{_near(crd)}</p></div></div>")
    call = (f"<a class='btn sm' href='{esc(catalog.tel(crd['phone']))}'>{views._ic('call', 20)}{say('call')}</a>")
    # без скрипта или шифрования форма осталась бы немой: слова об этом видны, пока скрипт их не спрячет
    if to:
        body = (f"<div class='card late' id='fara'><p>{both(*map(esc, _NO_CRYPTO))}</p>{call}</div>" + _form(crd, now, _keep(ios) if keep else ""))
        data = "".join(f" data-{k}='{esc(v)}'" for k, v in (
            ("clinica", crd["code"]), ("nume", crd["name"]), ("clinic", to["clinic"]), ("kid", to["kid"]), ("pk", to["pk"]), ("form", mark), ("src", src),
            # время заявки — от часов сервера: телефон со сбитой датой отправил бы «старую», программа её отвергнет
            ("now", str(int(now.timestamp() * 1000))),
            ("seal", asset_url(SEAL_JS))))
    else:
        body = f"<div class='card' id='fara'><p>{say('phone_only')}</p>{call}</div>"
        data = f" data-clinica='{esc(crd['code'])}' data-nume='{esc(crd['name'])}'"
    return _page(T["title"][0], T["title"][1], bar, f"<div id='cap'>{head}</div>{body}{_sent(crd)}", "find", data,
                 f"<link rel='stylesheet' href='{asset_url(CERERE_CSS)}'>"
                 f"<script type='module' src='{asset_url(CERERE_JS)}'></script>")
