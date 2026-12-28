"""Открытые страницы для пациента: экран `/app`, каталог, страница клиники и вид после сканирования QR."""
# Обе версии, RO и RU, приходят в одной странице, и выбор языка остаётся в телефоне: серверу он не нужен. Без скрипта
# язык переключает `:target`, каталог виден целиком. CSP запрещает строковые стили и скрипты — только файлы.
from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime

from . import catalog, mail, plink_page, push, pwa, sms, views

CSS_PATH, JS_PATH = "/app/pacient.css", "/app/pacient.js"
CERERE_CSS, CERERE_JS, SEAL_JS = "/app/cerere.css", "/app/cerere.js", "/app/seal.js"
MEA_CSS, MEA_JS = "/app/mea.css", "/app/mea.js"
VIZITE_CSS, VIZITE_JS = "/app/vizite.css", "/app/vizite.js"
ASSETS = pwa.ASSETS
MEDIA = {**dict.fromkeys((CSS_PATH, CERERE_CSS, MEA_CSS, VIZITE_CSS), "text/css; charset=utf-8"),
         **dict.fromkeys((JS_PATH, CERERE_JS, SEAL_JS, MEA_JS, VIZITE_JS), "text/javascript; charset=utf-8")}
HEADERS = {"Cache-Control": "no-store",
           "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
                                      "connect-src 'self'; manifest-src 'self'; worker-src 'self'; form-action 'self'; "
                                      "base-uri 'none'; frame-ancestors 'none'"}

T = {
    "about": ("O aplicație pentru pacienți și pentru clinicile partenere.",
              "Одно приложение для пациентов и клиник-партнёров."),
    "patient": ("Sunt pacient", "Я пациент"),
    "patient_t": ("Alegeți clinica și trimiteți o cerere de programare. Fără cont și fără parolă.",
                  "Выберите клинику и оставьте заявку на приём. Без регистрации и пароля."),
    "find": ("Găsește o clinică", "Найти клинику"),
    "staff": ("Lucrez într-o clinică", "Я работаю в клинике"),
    "more": ("Mai mult", "Ещё"),
    "my": ("Clinica mea", "Моя клиника"),
    "keep": ("Păstrează clinica pe telefon", "Сохранить клинику в телефоне"),
    "kept": ("Salvată în „Clinica mea”", "Сохранена в «Моей клинике»"),
    "partners": ("Clinici partenere DentPilot", "Клиники-партнёры DentPilot"),
    "city": ("Orașul", "Город"),
    "search": ("Nume sau stradă", "Название или улица"),
    "all": ("Toate", "Все"),
    "one": ("o clinică · în ordine alfabetică", "Клиник: {n} · по алфавиту"),
    "count": ("{n} clinici · în ordine alfabetică", "Клиник: {n} · по алфавиту"),
    "count_de": ("{n} de clinici · în ordine alfabetică", "Клиник: {n} · по алфавиту"),
    "mine": ("Clinica dvs.", "Ваша клиника"),
    "open": ("Deschis · până la {ora}", "Открыто · до {ora}"),
    "shut_today": ("Închis · se deschide la {ora}", "Закрыто · откроется в {ora}"),
    "break": ("Închis · pauză până la {ora}", "Закрыто · перерыв до {ora}"),
    "shut": ("Închis · se deschide {zi} la {ora}", "Закрыто · откроется {zi} в {ora}"),
    "fair": ("Aici sunt doar clinicile care lucrează cu DentPilot și au ales să apară. Locul în listă nu se cumpără.",
             "Здесь только клиники, которые работают с DentPilot и сами решили появиться. Место в списке не продаётся."),
    "no_city": ("În {oras} nu sunt încă clinici partenere. Alegeți alt oraș.",
                "В городе {oras} пока нет клиник-партнёров. Выберите другой город."),
    "no_match": ("Nicio clinică găsită. Verificați numele sau alegeți „Toate”.",
                 "Ничего не найдено. Проверьте название или выберите «Все»."),
    "partner": ("Partener DentPilot", "Партнёр DentPilot"),
    "scanned": ("Codul QR al clinicii", "QR-код клиники"),
    "open_now": ("Deschis acum · până la {ora}", "Открыто сейчас · до {ora}"),
    "shut_now": ("Închis acum · se deschide {zi} la {ora}", "Сейчас закрыто · откроется {zi} в {ora}"),
    "break_now": ("Închis acum · pauză până la {ora}", "Сейчас закрыто · перерыв до {ora}"),
    "ask": ("Cere o programare", "Оставить заявку"),
    "ask_t": ("Clinica vă sună și stabilește ora.", "Клиника позвонит и назначит время."),
    "ask_shut": ("Închis acum — lăsați o cerere, vă sunăm", "Сейчас закрыто — оставьте заявку, мы позвоним"),
    "ask_shut_t": ("Alegeți ziua și partea zilei. Clinica vă sună în programul de lucru.",
                   "Выберите день и время дня. Клиника позвонит в часы работы."),
    "phone_only": ("Pentru programare, sunați la clinică.", "Чтобы записаться, позвоните в клинику."),
    "call": ("Sună", "Позвонить"),
    "call_at": ("Sună de la {ora}", "Звонки с {ora}"),
    "route": ("Cum ajung", "Маршрут"),
    "addr": ("Adresa", "Адрес"),
    "hours": ("Program", "Часы работы"),
    "dirs": ("Direcții", "Направления"),
    "langs": ("Limbi", "Языки"),
    "phone": ("Telefon", "Телефон"),
    "maps": ("Deschide în Google Maps", "Открыть в Google Maps"),
    "today": ("azi", "сегодня"),
    "tomorrow": ("mâine", "завтра"),
    "closed": ("închis", "закрыто"),
    "data": ("Datele sunt completate și actualizate de clinică · {data}",
             "Сведения заполняет и обновляет клиника · {data}"),
    "pune": ("Puneți DentPilot pe ecranul telefonului", "Добавьте DentPilot на экран телефона"),
    "pune_b": ("Adaugă pe ecran", "Добавить на экран"),
    "gone": ("Fișa clinicii nu este disponibilă acum. Pentru programare, sunați la clinică.",
             "Карточка клиники сейчас недоступна. Чтобы записаться, позвоните в клинику."),
}
DIRS_RU = {"terapie": "Терапия", "endodontie": "Эндодонтия", "ortodontie": "Ортодонтия",
           "implantologie": "Имплантология", "chirurgie": "Хирургия", "igienizare": "Гигиена",
           "pediatrica": "Детская стоматология", "protetica": "Протезирование", "estetica": "Эстетика",
           "parodontologie": "Пародонтология"}
DAYS_RU = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")
_WORD = re.compile(r"[^\W_]")
_QR = ("<svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='1.8' "
       "stroke-linejoin='round' stroke-linecap='round' aria-hidden='true'><rect x='4' y='4' width='6' height='6' rx='1'/>"
       "<rect x='14' y='4' width='6' height='6' rx='1'/><rect x='4' y='14' width='6' height='6' rx='1'/>"
       "<path d='M14 14h2v2M20 14v2M14 20h2M20 19v1h-1'/></svg>")
_TICK = ("<svg width='20' height='20' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='2' "
         "stroke-linejoin='round' stroke-linecap='round' aria-hidden='true'><path d='M20 6 9 17l-5-5'/></svg>")

_INSTALL = ("<svg width='22' height='22' viewBox='0 0 24 24' fill='none' stroke='currentColor' stroke-width='1.9' stroke-linecap='round' "
            "stroke-linejoin='round' aria-hidden='true'><rect x='6' y='2.5' width='12' height='19' rx='3'/>"
            "<path d='M12 8v6M9.5 11.5 12 14l2.5-2.5'/></svg>")

esc = html.escape


def both(ro: str, ru: str) -> str:
    """Готовая разметка на двух языках: видна одна, вторую прячет `pacient.css`."""
    return f"<span class='ro'>{ro}</span><span class='ru' lang='ru'>{ru}</span>"


def say(key: str, ro: dict | None = None, ru: dict | None = None, words: dict = T) -> str:
    a, b = (t.replace(" {ora}", "\u00a0{ora}") for t in words[key])      # час не отрывается от «la» и «в» на узком экране
    return both(esc(a.format(**(ro or {}))), esc(b.format(**(ru or ro or {}))))


def _attrs(name: str, key: str) -> str:
    """Слова, которые подставляет скрипт: в атрибутах на обоих языках."""
    return f" data-{name}-ro='{esc(T[key][0])}' data-{name}-ru='{esc(T[key][1])}'"


def install(why: str) -> str:
    """Предложение поставить значок; открывает его `pacient.js`, когда браузер Android сам готов установить."""
    return (f"<section class='card ins' data-pune hidden><i>{_INSTALL}</i><div><h2>{say('pune')}</h2><p>{why}</p>"
            f"<button type='button' class='btn sm'>{say('pune_b')}</button></div></section>")


def initials(name: str) -> str:
    """Правило предпросмотра карточки в кабинете: первые буквы первого и последнего слова."""
    words = [w for w in name.split() if _WORD.match(w)]
    return (words[0][0] + words[-1][0] if len(words) > 1 else name[:2]).upper()


def version(path: str) -> str:
    return hashlib.sha256(asset(path)).hexdigest()[:12]


def asset(path: str) -> bytes:
    return (ASSETS / path.rsplit("/", 1)[1]).read_bytes()


def asset_url(path: str) -> str:
    return f"{path}?v={version(path)}"


def _page(title: str, title_ru: str, bar: str, inner: str, tab: str = "", data: str = "", head: str = "") -> str:
    tabs = "".join(f"<a href='{href}'{' class=on' if key == tab else ''}><i>{views._ic(icon, 22)}</i>{say(word)}</a>"
                   for key, href, icon, word in (("my", "/app/mea", "building", "my"),
                                                 ("find", "/app/clinici", "search", "find"),
                                                 # без `mai` телефон со своей клиникой ушёл бы с этого экрана
                                                 ("more", pwa.DOORS, "dots", "more")))
    return ("<!doctype html><html lang='ro'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title data-ru='{esc(title_ru)}'>{esc(title)}</title>{views.PWA_HEAD}"
            f"<link rel='stylesheet' href='{asset_url(CSS_PATH)}'>"
            f"<script src='{asset_url(JS_PATH)}'></script>{head}</head><body{data}><span id='ru'></span>"
            f"<header class='bar'>{bar}<span class='grow'></span><nav class='lang'>"
            "<a href='#ro' data-lang='ro' lang='ro'>RO</a><a href='#ru' data-lang='ru' lang='ru'>RU</a></nav></header>"
            f"<main class='pg'>{inner}</main><nav class='tabs'>{tabs}</nav></body></html>")


_WORDMARK = "<span class='wm'><span class='d'>Dent</span><span class='p'>Pilot</span></span>"


def _logo() -> str:
    return f"<a class='home' href='{pwa.DOORS}'><span class='mk'>{views._MARK_COLOR}</span>{_WORDMARK}</a>"


def welcome(stay: bool = False) -> str:
    """Экран `/app`: пациенту — каталог, клинике — ссылка внизу; `stay` — не уводить телефон, который помнит клинику."""
    staff = both(*(f"<a href='{href}'>{esc(word)}</a>"
                   for href, word in zip(("/cont", "/cont?lang=ru"), T["staff"], strict=True)))
    # знак на странице второй раз: маски и заливки одинаковых id браузер взял бы у первого
    mark = re.sub(r'(id="|#)z([kst])\b', r"\1w\2", views._MARK_COLOR)
    inner = (f"<div class='wel'><span class='mk'>{mark}</span><h1>{_WORDMARK}</h1><p>{say('about')}</p></div>"
             f"<section class='card door'><span class='ico'>{views._ic('user', 26)}</span><h2>{say('patient')}</h2>"
             f"<p>{say('patient_t')}</p><a class='btn yes' href='/app/clinici'>{views._ic('search', 21)}{say('find')}</a></section>"
             f"<div class='staff'><p>{staff}</p></div>")
    return _page("DentPilot", "DentPilot", _logo(), inner, "more", head="" if stay else f"<script src='{asset_url(MEA_JS)}'></script>")


def _status(crd: dict, now: datetime, wide: bool) -> str:
    """Строка «открыто / закрыто»; `wide` — слова страницы клиники, иначе каталога."""
    got = catalog.opening(crd["hours"], now)
    if got is None:
        return ""
    is_open, ahead, ora = got
    if is_open:
        text = say("open_now" if wide else "open", {"ora": ora})
    elif catalog.paused(crd["hours"], now):
        text = say("break_now" if wide else "break", {"ora": ora})
    elif not ahead and not wide:
        text = say("shut_today", {"ora": ora})
    else:
        ro, ru = T["tomorrow" if ahead == 1 else "today"] if ahead < 2 else (
            plink_page.WO[lng]["days"][(sms.local(now).weekday() + ahead) % 7] for lng in ("ro", "ru"))
        text = say("shut_now" if wide else "shut", {"zi": ro, "ora": ora}, {"zi": ru, "ora": ora})
    return f"<p class='op{'' if is_open else ' off'}'><i></i>{text}</p>"


def _buttons(crd: dict, now: datetime, wide: bool) -> str:
    got = catalog.opening(crd["hours"], now) if wide else None
    call = say("call_at", {"ora": got[2]}) if got and not got[0] else say("call")
    return (f"<div class='row2'><a class='btn sm' href='{esc(catalog.tel(crd['phone']))}'>{views._ic('call', 20)}{call}</a>"
            f"<a class='btn sm' href='{esc(catalog.map_url(crd))}' target='_blank' rel='noopener noreferrer'>"
            f"{views._ic('pin', 20)}{say('route')}</a></div>")


def _addr(crd: dict, line: str) -> str:
    """Адрес на языке страницы (русский клиника могла не вписать) на своём месте в строке."""
    return both(*(esc(line.replace("{addr}", a)) for a in (crd["addr_ro"], crd["addr_ru"] or crd["addr_ro"])))


def _near(crd: dict) -> str:
    return _addr(crd, f"{crd['sector']} · {{addr}}" if crd["sector"] else "{addr}")


def _dirs(keys: list) -> list[str]:
    return [both(esc(catalog.DIRS[k]), esc(DIRS_RU[k])) for k in keys]


def _entry(crd: dict, now: datetime) -> str:
    """Клиника в списке; по каким словам её ищут, знает только страница."""
    words = " ".join((crd["name"], crd["sector"], crd["addr_ro"], crd["addr_ru"]))
    tags = "".join(f"<span class='chip'>{d}</span>" for d in _dirs(crd["dirs"]))
    langs = " · ".join(catalog.LANGS[k] for k in crd["langs"])
    return (f"<li class='card cc' data-code='{esc(crd['code'])}' data-city='{esc(crd['city'])}' "
            f"data-dirs='{' '.join(crd['dirs'])}' data-find='{esc(catalog.fold(words))}'>"
            f"<div class='top'><span class='ava' aria-hidden='true'>{esc(initials(crd['name']))}</span><div class='who'>"
            f"<a class='nm' href='/c/{esc(crd['code'])}'>{esc(crd['name'])}</a>"
            f"<p class='ad'>{_near(crd)}<span class='nojs'> · {esc(crd['city'])}</span></p>"
            f"{_status(crd, now, False)}</div></div>"
            f"<div class='tags'><span class='chip s mine' hidden>{say('mine')}</span>{tags}</div>"
            + (f"<p class='lg'>{langs}</p>" if langs else "")
            + _buttons(crd, now, False) + "</li>")


def count(n: int) -> str:
    """Счёт списка — слова обоих языков; румынское «de» — как в `push.days`."""
    return say("one" if n == 1 else "count_de" if " de " in push.days(n) else "count", {"n": n})


def listing(cards: list[dict], now: datetime) -> str:
    used = [k for k in catalog.DIRS if any(k in c["dirs"] for c in cards)]
    cities = "".join(f"<option>{esc(c)}</option>" for c in catalog.CITIES)
    chips = "".join(f"<button type='button' class='chip' data-dir='{k}' aria-pressed='false'>{d}</button>"
                    for k, d in zip(used, _dirs(used), strict=True))
    tools = (f"<div class='tools js'><label class='city'>{views._ic('pin', 19)}<select id='city'"
             f" aria-label='{esc(T['city'][0])}'{_attrs('label', 'city')}>{cities}</select></label>"
             f"<label class='fld'>{views._ic('search', 20)}<input id='q' type='search' autocomplete='off' maxlength='60'"
             f" placeholder='{esc(T['search'][0])}' aria-label='{esc(T['search'][0])}'"
             f"{_attrs('label', 'search')}></label></div>"
             + (f"<div class='chips js'><button type='button' class='chip on' data-dir='' aria-pressed='true'>{say('all')}"
                f"</button>{chips}</div>" if used else ""))
    words = "".join(_attrs(name, key) for name, key in (("one", "one"), ("count", "count"), ("many", "count_de"),
                                                        ("nocity", "no_city")))
    # без скрипта в пустом каталоге города не выбрать: слова называют первый
    empty = f"<p class='card empty' id='nocity'{'' if not cards else ' hidden'}>" \
            f"{say('no_city', {'oras': catalog.CITIES[0]})}</p>"
    inner = (f"<h1>{say('find')}</h1><p class='lead'>{say('partners')}</p>{tools}"
             f"<p class='cnt' id='cnt' role='status'{words}{'' if cards else ' hidden'}>{count(len(cards))}</p>"
             f"<ul class='list' id='list'>{''.join(_entry(c, now) for c in cards)}</ul>{empty}"
             f"<p class='card empty' id='nomatch' hidden>{say('no_match')}</p>"
             f"<p class='note'>{views._ic('shield', 20)}<span>{say('fair')}</span></p>")
    return _page(T["find"][0], T["find"][1], _logo(), inner, "find")


def _sec(icon: str, head: str, inner: str) -> str:
    return f"<section class='card sec'><h2>{views._ic(icon, 20)}{say(head)}</h2>{inner}</section>"


def _ask(crd: dict, now: datetime, scanned: bool) -> tuple[str, str]:
    """Кнопка заявки: (в шапке клиники, отдельным блоком); закрытая сейчас клиника зовёт оставить заявку блоком."""
    if not crd.get("cereri"):
        return f"<p class='hint'>{say('phone_only')}</p>{_buttons(crd, now, True)}", ""
    btn = (f"<a class='btn yes ask' href='/app/cerere/{esc(crd['code'])}{'?s=qr' if scanned else ''}'>"
           f"{views._ic('message', 21)}{say('ask')}</a>")
    got = catalog.opening(crd["hours"], now)
    if got is None or got[0]:
        return f"{btn}<p class='hint'>{say('ask_t')}</p>{_buttons(crd, now, True)}", ""
    return "", (f"<section class='card shut'><h2>{views._ic('clock', 21)}<span>{say('ask_shut')}</span></h2>"
                f"<p>{say('ask_shut_t')}</p>{btn}{_buttons(crd, now, True)}</section>")


def _day(day: list) -> str:
    """Часы дня; на узком экране строка рвётся между отрезками, а не внутри."""
    return ", ".join(f"<span class='nb'>{'–'.join(b)}</span>" for b in catalog.bits(day)) if len(day) > 2 else "–".join(day)


def _table(hours: list, now: datetime) -> str:
    """Часы недели; помечен сегодняшний день, а когда ждать до завтра — завтрашний."""
    if not any(hours):
        return ""
    today = sms.local(now).weekday()
    is_open, ahead, _ = catalog.opening(hours, now)
    mark, word = ((today + 1) % 7, "tomorrow") if not is_open and ahead == 1 else (today, "today")
    rows = ""
    for i, day in enumerate(hours):
        ro, ru = catalog.DAYS[i].capitalize(), DAYS_RU[i]
        if i == mark:
            ro, ru = f"{ro} · {T[word][0]}", f"{ru} · {T[word][1]}"
        cls = " ".join(x for x in ("near" if i == mark else "", "" if day else "off") if x)
        rows += (f"<tr{f' class="{cls}"' if cls else ''}><td>{both(ro, ru)}</td>"
                 f"<td>{_day(day) if day else say('closed')}</td></tr>")
    return f"<table class='wk'>{rows}</table>"


def _week(hours: list, now: datetime) -> str:
    table = _table(hours, now)
    return _sec("clock", "hours", table) if table else ""


def _keep(crd: dict) -> str:
    """Клиника остаётся в телефоне кнопкой; отсканированную `pacient.js` запоминает сам и сразу показывает ссылку."""
    return (f"<div class='pastr js' id='pastr' role='status' data-cod='{esc(crd['code'])}' data-nume='{esc(crd['name'])}'>"
            f"<button type='button' id='pastreaza'>{views._ic('building', 20)}<span>{say('keep')}</span></button>"
            f"<a href='/app/mea' id='pastrata' hidden>{_TICK}<span>{say('kept')}</span></a></div>")


def clinic(crd: dict, now: datetime, scanned: bool) -> str:
    """Страница клиники; `scanned` — короткий вид после наклейки, он же сообщает о скане."""
    name, city = crd["name"], crd["city"]
    ask, block = _ask(crd, now, scanned)
    place = _near(crd) if scanned else esc(", ".join(x for x in (crd["sector"], city) if x))
    head = (f"<section class='card hero'><span class='ava' aria-hidden='true'>{esc(initials(name))}</span><h1>{esc(name)}</h1>"
            f"<p class='ad'>{place}</p><p class='pd'>{views._ic('shield', 17)}{say('partner')}</p>"
            f"{_status(crd, now, True)}{ask}</section>{block}{_keep(crd)}")
    foot = f"<p class='foot'>{say('data', {'data': mail.ro_date(crd['edited_at'])})}</p>"
    week = _week(crd["hours"], now)
    css = f"<link rel='stylesheet' href='{asset_url(CERERE_CSS)}'>" if crd.get("cereri") else ""
    if scanned:
        return _page(name, name, _logo(), f"<p class='scan'>{_QR}{say('scanned')}</p>{head}{week}{foot}",
                     "find", f" data-scan='{esc(crd['code'])}'", css)
    way = f"<p class='dir'>{esc(crd['way'])}</p>" if crd["way"] else ""
    body = _sec("pin", "addr", f"<p class='adr'>{_addr(crd, '{addr}, ' + city)}</p>{way}<a class='btn sm' "
                               f"href='{esc(catalog.map_url(crd))}' target='_blank' rel='noopener noreferrer'>"
                               f"{views._ic('map', 20)}{say('maps')}</a>") + week
    if crd["dirs"]:
        body += _sec("list", "dirs", "<div class='tags'>" + "".join(f"<span class='chip'>{d}</span>"
                                                                   for d in _dirs(crd["dirs"])) + "</div>")
    if crd["langs"]:
        body += _sec("globe", "langs", f"<p>{' · '.join(catalog.LANGS[k] for k in crd['langs'])}</p>")
    body += _sec("call", "phone", f"<p class='adr'><a href='{esc(catalog.tel(crd['phone']))}'>{esc(crd['phone'])}</a></p>")
    return _page(name, name, _logo(), head + body + foot, "find", head=css)


def gone() -> str:
    """Один ответ на скрытую клинику, свободный код и мусор: по нему не узнать, есть ли такая клиника."""
    return _page("DentPilot", "DentPilot", _logo(),
                 f"<section class='card empty'>{views._ic('building', 30)}<p>{say('gone')}</p></section>", "find")
