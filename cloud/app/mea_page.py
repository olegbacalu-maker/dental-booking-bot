"""Экран «Clinica mea»: клиника, свои заявки, часы и «Scoate clinica de pe telefon»."""
# Страница одна для всех: карточки видимых клиник приходят скрытыми, свою открывает `mea.js` по памяти телефона.
from __future__ import annotations

from datetime import datetime

from . import catalog, sms, views, vizite_page
from .catalog_page import (_QR, _INSTALL, CERERE_CSS, MEA_CSS, MEA_JS, _buttons, _logo, _near, _page, _status, _table, asset_url, both,
                           esc, initials, install, say)
from .cereri_page import _NOT_YET, PARTI, STATES, _label, _svg
from .cereri_page import T as CERERE

T = {
    "title": ("Clinica mea", "Моя клиника"),
    "all": ("Clinicile mele", "Мои клиники"),
    "reqs": ("Cererile mele", "Мои заявки"),
    "req": ("Cerere de programare", "Заявка на приём"),
    "sent": ("trimisă {cand}", "отправлена: {cand}"),
    "next": ("O cerere nouă — de {cand}.", "Новую можно отправить {cand}."),
    "today": ("Azi {ore}", "Сегодня {ore}"),
    "shut": ("Azi închis", "Сегодня закрыто"),
    "hours": ("program", "часы работы"),
    "gone": ("Clinica nu mai apare în aplicație. Pentru programare, sunați la clinică.",
             "Клиника больше не показывается в приложении. Чтобы записаться, позвоните в клинику."),
    "nameless": ("Clinica dvs.", "Ваша клиника"),
    "nameless_q": ("clinica", "клинику"),
    "out": ("Scoate clinica de pe telefon", "Убрать клинику с телефона"),
    "out_q": ("Scoateți {nume}?", "Убрать {nume}?"),
    "out_t": ("Clinica și cererile trimise ei dispar de pe acest telefon. Cererea rămâne la clinică: dacă nu mai aveți nevoie "
              "de ea, sunați. Numărul aleatoriu al dispozitivului rămâne, pentru limita de cereri.",
              "Клиника и отправленные ей заявки исчезнут с этого телефона. Сама заявка останется в клинике: если она больше "
              "не нужна, позвоните. Случайный номер устройства остаётся: по нему считается предел заявок."),
    "out_e": ("Clinica dispare de pe acest telefon. O puteți păstra din nou de pe pagina ei.",
              "Клиника исчезнет с этого телефона. Сохранить её снова можно на её странице."),
    "out_yes": ("Scoate de pe telefon", "Убрать с телефона"),
    "out_no": ("Renunță", "Отмена"),
    "out_done": ("Clinica a fost scoasă de pe telefon.", "Клиника убрана с телефона."),
    "empty": ("Aici va fi clinica dvs.", "Здесь будет ваша клиника"),
    "empty_t": ("Telefonul, programul și cererile trimise, la un loc. Fără cont și fără parolă.",
                "Телефон, часы работы и отправленные заявки в одном месте. Без регистрации и пароля."),
    "empty_qr": ("Aveți codul QR al clinicii? Scanați-l cu camera telefonului: clinica se deschide și rămâne aici.",
                 "Есть QR-код клиники? Наведите на него камеру телефона: клиника откроется и останется здесь."),
    "ios_q": ("Ați trimis o cerere din Safari?", "Отправляли заявку из Safari?"),
    "ios_t": ("Pictograma de pe ecran nu o vede. Deschideți din nou pagina în Safari sau sunați la clinică.",
              "Значок на экране её не видит. Откройте страницу снова в Safari или позвоните в клинику."),
    "pune": ("Clinica și cererile, la o atingere. Fără magazin de aplicații.", "Клиника и заявки — в одно касание. Без магазина приложений."),
    "iphone": ("Puneți DentPilot pe ecranul principal", "Добавьте DentPilot на экран «Домой»"),
    "uita": ("Browserul poate uita clinica după șapte zile în care nu deschideți pagina.",
             "Браузер может забыть клинику, если не открывать страницу семь дней."),
    "pas1": ("În Safari, apăsați {b}. Dacă nu se vede, deschideți întâi meniul paginii.",
             "В Safari нажмите {b}. Если кнопки не видно, сначала откройте меню страницы."),
    "pas2": ("Alegeți {b}.", "Выберите {b}."),
    "gol": ("Pictograma pornește goală: alegeți clinica încă o dată în ea. Cererile deja trimise rămân în browser.",
            "Значок сначала пуст: выберите в нём клинику ещё раз. Уже отправленные заявки останутся в браузере."),
}
UNSURE = (("Nu știm dacă a ajuns", "Неизвестно, дошла ли"),
          ("Trimiteți-o din nou: clinica nu o primește de două ori.", "Отправьте её ещё раз: дважды она не придёт."))
# подпись под остальными состояниями повторила бы плашку
_UNDER = {"wait open": _NOT_YET, "unread": STATES["unread"][1], "expired": STATES["expired"][1], "unsure": UNSURE[1]}
# названия кнопок — как в руководстве Apple на каждом языке
_STEPS = (("pas1", "<path d='M12 3v12M8 7l4-4 4 4M7 11H5v10h14V11h-2'/>", ("<b>Partajați</b>", "<b>Поделиться</b>")),
          ("pas2", "<rect x='4' y='4' width='16' height='16' rx='4'/><path d='M12 8.5v7M8.5 12h7'/>",
           ("<b>Adăugați la ecranul principal</b>, apoi <b>Adăugați</b>", "<b>На экран «Домой»</b>, затем <b>Добавить</b>")))
_BIN = "<path d='M5 7h14M10 7V4.5h4V7M7 7l1 13h8l1-13'/>"
_DOWN = "<path d='M6 9l6 6 6-6'/>"
_FILL = "<i data-ro></i>", "<i data-ru></i>"


def _say(key: str, **values) -> str:
    return say(key, values, words=T)


def _nameless(key: str) -> str:
    """Чем назвать клинику, имени которой телефон не знает: прежние записи хранили только код."""
    return "".join(f" data-fara-{lng}='{esc(t)}'" for t, lng in zip(T[key], ("ro", "ru"), strict=True))


def _into(key: str, mark: str, slot: str) -> str:
    """Фраза, в которую скрипт вписывает своё для каждого языка."""
    return both(*(esc(t).replace(mark, f"<i data-{slot}-{lng}></i>") for t, lng in zip(T[key], ("ro", "ru"), strict=True)))


def _clinic(crd: dict, now: datetime) -> str:
    code = esc(crd["code"])
    ask = (f"<a class='btn yes ask' href='/app/cerere/{code}'>{views._ic('message', 21)}{say('ask')}</a>" if crd["cereri"]
           else f"<p class='hint'>{say('phone_only')}</p>")
    return (f"<section class='card' data-cod='{code}' data-nume='{esc(crd['name'])}' data-loc='{esc(crd['sector'] or crd['addr_ro'])}' "
            f"hidden><div class='top'><span class='ava' aria-hidden='true'>{esc(initials(crd['name']))}</span><div class='who'>"
            f"<h2 class='nm'>{esc(crd['name'])}</h2><p class='ad'>{_near(crd)}</p>{_status(crd, now, True)}</div></div>"
            f"{_buttons(crd, now, True)}{ask}</section>")


def _hours(crd: dict, now: datetime) -> str:
    table = _table(crd["hours"], now)
    if not table:
        return ""
    today = crd["hours"][sms.local(now).weekday()]
    head = _say("today", ore=catalog.day_text(today)) if today else _say("shut")
    return (f"<details class='card ph' data-cod='{esc(crd['code'])}' hidden><summary>{views._ic('clock', 20)}"
            f"<span><b>{head}</b> · {_say('hours')}</span>{_svg(_DOWN)}</summary>{table}</details>")


def _request() -> str:
    """Образец строки заявки: `mea.js` снимает с него копию и открывает нужные слова."""
    parts = "".join(f"<span data-parte='{k}' hidden> · {both(*(esc(t.lower()) for t in CERERE[k]))}</span>" for k in PARTI)
    chips = "".join(f"<span class='chip s{'' if k in ('wait', 'open', 'booked') else ' off'}' data-st='{k}' hidden>"
                    f"{both(*map(esc, words))}</span>" for k, words in (*((k, v[0]) for k, v in STATES.items()), ("unsure", UNSURE[0])))
    under = "".join(f"<span data-st='{k}' hidden>{both(*map(esc, t))} </span>" for k, t in _UNDER.items())
    return (f"<div id='model' hidden><article class='card rq'><h3><span data-zi>{both(*_FILL)}{parts}</span>"
            f"<span data-fara>{_say('req')}</span></h3><p data-at>{_into('sent', '{cand}', 'at')}</p>"
            f"<div role='status'>{chips}</div><p>{under}<span data-noua hidden>{_into('next', '{cand}', 'noua')}</span></p>"
            "</article><button type='button' class='chip'></button></div>")


def _sheet(visits: bool) -> str:
    """Вопрос перед «убрать»: «назад» телефона закрывает его, как лист дня у заявки."""
    return (f"<dialog id='foaie' class='foaie'{_nameless('nameless_q')} aria-labelledby='foaie-t' aria-describedby='foaie-d'><div class='fo'><div class='fo-h'>"
            f"<h2 id='foaie-t'>{_into('out_q', '{nume}', 'nume')}</h2>"
            f"<button type='button' class='sq x' id='inchide'{_label('inchide')}>{views._ic('x', 24)}</button></div>"
            f"<p id='foaie-d'><span id='cu'>{_say('out_t')}</span><span id='fara'>{_say('out_e')}</span>"
            f"{f" <span id='cu-vizite'>{say('nup_t', words=vizite_page.T)}</span></p>{vizite_page.failed()}" if visits else '</p>'}"
            f"<button type='button' class='btn bad' id='da'>{_say('out_yes')}</button>"
            f"<button type='button' class='btn gr' id='nu'>{_say('out_no')}</button></div></dialog>")


def _iphone() -> str:
    """Шаги для iPhone: своей кнопки установки у него нет; показывает `mea.js` во вкладке браузера."""
    steps = "".join(f"<li>{_svg(icon)}<span>{both(*(esc(t).replace('{b}', b) for t, b in zip(T[key], names, strict=True)))}</span></li>"
                    for key, icon, names in _STEPS)
    return (f"<section class='card ins' id='safari' hidden><i>{_INSTALL}</i><div><h2>{_say('iphone')}</h2><p>{_say('uita')}</p>"
            f"<ol>{steps}</ol><p class='gol'>{_say('gol')}</p></div></section>")


def page(cards: list[dict], now: datetime, visits: bool = False) -> str:
    """Экран; `visits` — с разделом «Vizitele mele» и вводом конца ссылки из SMS."""
    find = f"<a class='btn yes' href='/app/clinici'>{views._ic('search', 21)}{say('find')}</a>"
    empty = (f"<div id='gol'><section class='card emp'><span class='ico'>{views._ic('building', 26)}</span><h2>{_say('empty')}</h2>"
             f"<p>{_say('empty_t')}</p>{find}</section><p class='note' id='qr'>{_QR}<span>{_say('empty_qr')}</span></p>"
             f"<p class='note' id='ios' hidden>{views._ic('phone', 20)}<span><b>{_say('ios_q')}</b> {_say('ios_t')}</span></p></div>")
    lost = f"<section class='card' id='lipsa'{_nameless('nameless')} hidden><h2 class='nm'>{both(*_FILL)}</h2><p class='ad'>{_say('gone')}</p></section>"
    ro, ru = map(esc, T["all"])
    inner = (f"<h1 tabindex='-1'>{_say('title')}</h1><p class='veste' id='veste' role='status'><span hidden>{_say('out_done')}</span></p>"
             f"<div class='chips' id='alege' role='group' aria-label='{ro}' data-label-ro='{ro}' data-label-ru='{ru}' hidden></div>"
             f"{vizite_page.section() + vizite_page.code_form() if visits else ''}"
             f"{''.join(_clinic(c, now) for c in cards)}{lost}{empty}"
             f"<section id='cereri' hidden><h2 class='sc'>{_say('reqs')}</h2><div id='lista'></div></section>"
             f"{''.join(_hours(c, now) for c in cards)}"
             f"<div id='pune' hidden>{install(_say('pune'))}</div>{_iphone()}"
             f"<button type='button' class='rm' id='scoate' hidden>{_svg(_BIN, 19)}<span>{_say('out')}</span></button>{_request()}{_sheet(visits)}{vizite_page.tail() if visits else ''}")
    return _page(T["title"][0], T["title"][1], _logo(), inner, "my",
                 head=f"<link rel='stylesheet' href='{asset_url(CERERE_CSS)}'><link rel='stylesheet' href='{asset_url(MEA_CSS)}'>"
                      f"{vizite_page.head() if visits else ''}<script src='{asset_url(MEA_JS)}'></script>")
