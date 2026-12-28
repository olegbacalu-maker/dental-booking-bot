"""Страница визита `/app/vizita/КОД` и части раздела «Vizitele mele» на «Clinica mea»: разметка и слова."""
# Карточка одна на оба места: сервер кладёт в неё нужные части, а `vizite.js` открывает их в образце по памяти телефона.
from __future__ import annotations

from datetime import datetime

from . import catalog, db, plink_page, sms, views
from .catalog_page import (CERERE_CSS, MEA_CSS, VIZITE_CSS, VIZITE_JS, _logo, _near, _page, _status, asset_url, both, esc, initials,
                           say)
from .cereri_page import _CAL, _NEXT, _TICK, MONTHS, WEEK_RU, _label, _svg

LATE = (10, 20, 30)
CODE_LEN = 6

T = {
    "title": ("Clinica mea", "Моя клиника"),
    "sc": ("Vizitele mele", "Мои визиты"),
    "og": ("Fără cont și fără parolă.", "Без аккаунта и пароля."),
    "q": ("Veniți la programare?", "Вы придёте на приём?"),
    "vin": ("Vin", "Приду"),
    "nu": ("Nu pot veni", "Не смогу прийти"),
    "rec": ("Răspunsul ajunge la recepția clinicii.", "Ответ получит регистратура клиники."),
    "mul": ("Mulțumim! Vă așteptăm.", "Спасибо! Ждём вас."),
    "plan": ("Planurile s-au schimbat?", "Планы изменились?"),
    "numai": ("Nu mai pot veni", "Не смогу прийти"),
    "gres": ("Ați apăsat din greșeală?", "Нажали по ошибке?"),
    "totusi": ("Totuși vin", "Всё-таки приду"),
    "ati_vin": ("Ați răspuns: Vin", "Ваш ответ: приду"),
    "ati_nu": ("Ați răspuns: Nu pot veni", "Ваш ответ: не смогу прийти"),
    "int": ("Întârzii", "Опаздываю"),
    "min": ("{n} min", "{n} мин"),
    "int_t": ("Ora vizitei nu se schimbă. Mai mult de 30\u00a0min? Sunați la clinică.",
              "Час приёма не меняется. Больше 30\u00a0минут? Позвоните в клинику."),
    "timp": ("Ajung la timp", "Приду вовремя"),
    "suna": ("Nu puteți veni sau întârziați? Sunați la clinică.", "Не сможете прийти или опаздываете? Позвоните в клинику."),
    "mut": ("Vizita a fost mutată", "Визит перенесён"),
    "mut_t": ("Nu puteți veni la ora nouă? Sunați la clinică.", "Не сможете прийти в новый час? Позвоните в клинику."),
    "trecut": ("Vizita a trecut", "Визит прошёл"),
    "inchis": ("Vizita a fost schimbată sau anulată. Sunați la clinică.", "Визит изменён или отменён. Позвоните в клинику."),
    "pas": ("Păstrați vizitele aici?", "Хранить визиты здесь?"),
    "pas_t": ("Pe acest telefon pot apărea și vizitele noi la {nume}. Fără cont și fără parolă.",
              "На этом телефоне могут появиться и новые визиты в {nume}. Без аккаунта и пароля."),
    "pas_da": ("Da, păstrează-le aici", "Да, хранить здесь"),
    "nup": ("Nu mai păstra vizitele aici", "Больше не хранить визиты здесь"),
    "nup_q": ("Nu mai păstrați vizitele?", "Больше не хранить визиты?"),
    "nup_t": ("Vizitele dispar de pe acest telefon. Programările la clinică rămân.",
              "Визиты исчезнут с этого телефона. Записи в клинике останутся."),
    "nup_da": ("Șterge vizitele de pe telefon", "Стереть визиты с телефона"),
    "nup_nu": ("Renunță", "Отмена"),
    "net": ("Nu este internet.", "Нет интернета."),
    "sters": ("Nu am șters nimic, încercați din nou.", "Ничего не стёрто, попробуйте ещё раз."),
    "iar": ("Încercați din nou.", "Попробуйте ещё раз."),
    "lim": ("Prea multe încercări", "Слишком много попыток"),
    "lim_t": ("Încercați din nou peste o oră sau sunați la clinică.", "Попробуйте через час или позвоните в клинику."),
    "sms": ("Aveți un SMS de la clinică?", "Есть SMS от клиники?"),
    "sms_t": ("Scrieți cele 6 semne de la sfârșitul linkului", "Введите 6 знаков в конце ссылки"),
    "sms_b": ("Arată vizita", "Показать визит"),
}
_MOVE = "<path d='M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4'/>"
_FILL = both("<i data-ro></i>", "<i data-ru></i>")


def _say(key: str) -> str:
    return say(key, words=T)


def when(ts: str, hour: bool = True) -> tuple[str, str]:
    """«miercuri, 13.01, ora 14:00» по Кишинёву; время ответа — без «ora»."""
    d = sms.local(db.parse_ts(ts))
    return (f"{plink_page.WO['ro']['days'][d.weekday()]}, {d:%d.%m}, {'ora ' if hour else ''}{d:%H:%M}",
            f"{WEEK_RU[d.weekday()]}, {d:%d.%m}, {d:%H:%M}")


def parts(view: dict, just: bool = False) -> list[str]:
    """Какие части карточки открыты; то же правило — `parts` в `vizite.js`."""
    st, can = view["state"], view["can"]
    if st == "past":
        return ["trecut"]
    if st == "closed":
        return ["inchis"]
    out = ["mut"] if view["moved"] and st in ("early", "ask") else []
    if st == "ask" and can:
        out.append("ask")
    if st == "yes" and view["late"]:
        out += ["late", "timp"] if can else ["late"]
    elif st == "yes":
        out += ["mul" if just else "vin", *(["numai"] if can else [])]
    elif st == "no":
        out += ["nu", *(["totusi"] if can else [])]
    if view["can_late"] and not view["late"]:
        out.append("int")
    if view["call"]:
        out.append({"eve": "suna", "moved": "mut_t"}[view["call"]])
    return out


# ---------- части карточки ----------


def _done(head: str, under: str) -> str:
    return f"<div class='ras'><i>{_svg(_TICK, 20)}</i><div><h3>{head}</h3><p>{under}</p></div></div>"


def _link(value: str, word: str) -> str:
    return f"<button class='lk' name='a' value='{value}'>{_say(word)}</button>"


def _pieces(at: str, late: str) -> dict[str, str]:
    """Все части середины карточки; `at` — когда ответил, `late` — «20 min»."""
    mins = "".join(f"<button class='btn' name='a' value='late{n}'>{say('min', {'n': n}, words=T)}</button>" for n in LATE)
    return {
        "trecut": f"<p class='sub'>{_say('trecut')}</p>",
        "inchis": f"<p class='sub'>{_say('inchis')}</p>",
        "ask": f"<h3>{_say('q')}</h3><div class='row2 q'><button class='btn yes' name='a' value='yes'>{_svg(_TICK)}{_say('vin')}</button>"
               f"<button class='btn nu' name='a' value='no'>{_say('nu')}</button></div><p class='sub'>{_say('rec')}</p>",
        "mul": _done(_say("mul"), _say("rec")),
        "vin": _done(_say("ati_vin"), at),
        "nu": _done(_say("ati_nu"), at),
        "late": _done(f"{_say('int')} · {late}", _say("rec")),
        "numai": f"<p class='sch'>{_say('plan')} {_link('no', 'numai')}</p>",
        "totusi": f"<p class='sch'>{_say('gres')} {_link('yes', 'totusi')}</p>",
        "timp": f"<p class='sch'>{_link('intime', 'timp')} {_link('no', 'numai')}</p>",
        "int": f"<div class='int'><h3>{views._ic('clock', 20)}{_say('int')}</h3><div class='min'>{mins}</div><p class='sub'>{_say('int_t')}</p></div>",
        "suna": f"<p class='sub'>{_say('suna')}</p>",
        "mut_t": f"<p class='sub'>{_say('mut_t')}</p>",
    }


def _moved(attrs: str = "") -> str:
    """Прежний час знает только телефон: его вписывает скрипт."""
    return f"<div class='mut' data-p='mut'{attrs}>{_svg(_MOVE, 21)}<p><b>{_say('mut')}</b><s hidden>{_FILL}</s></p></div>"


def _form(cod: str, inner: str, mark: str = "", lang: str = "ro", start: str = "") -> str:
    fields = "".join(f"<input type='hidden' name='{k}' value='{esc(v)}'>" for k, v in (("t", mark), ("l", lang), ("u", start)))
    return f"<form method='post' action='/app/vizita/{esc(cod)}'>{fields}{inner}</form>"


def _card(ava: str, name: str, near: str, chip: str, moved: str, day: str, mid: str, call: str, way: str) -> str:
    return (f"<article class='card vz'><div class='top'><span class='ava' aria-hidden='true'>{ava}</span><div class='who'>"
            f"<h2 class='nm'>{name}</h2><p class='ad'>{near}</p></div>{chip}</div>{moved}{day}{mid}"
            f"<div class='cai'><div class='row2'><a class='btn sm' data-suna{call}>{views._ic('call', 20)}{say('call')}</a>"
            f"<a class='btn sm' data-drum target='_blank' rel='noopener noreferrer'{way}>{views._ic('pin', 20)}{say('route')}</a></div></div></article>")


def _visit(view: dict, crd: dict | None, now: datetime | None, lang: str, mark: str, just: bool) -> str:
    """Карточка визита для страницы без скрипта: только открытые части."""
    open_ = parts(view, just)
    alive = view["state"] not in ("closed", "past")
    day = chip = ""
    if view["start"]:
        day = f"<p class='zi'>{_svg(_CAL, 21)}<span>{both(*when(view['start']))}</span></p>"
    if alive:
        ahead = (sms.local(db.parse_ts(view["start"])).date() - sms.local(now).date()).days
        if ahead in (0, 1):
            chip = f"<span class='chip on'>{say('tomorrow' if ahead else 'today')}</span>"
    pieces = _pieces(both(*when(view["at"], False)) if view["at"] else "", say("min", {"n": view["late"]}, words=T))
    mid = "".join(pieces[p] for p in open_ if p != "mut")
    if view["can"] and alive:
        mid = _form(view["cod"], mid, mark, lang, view["start"])
    way = f" href='{esc(catalog.map_url(crd))}'" if view["way"] and crd else " hidden"
    return _card(esc(initials(view["name"])), esc(view["name"]), _near(crd) if crd else "", chip, _moved() if "mut" in open_ else "", day, mid,
                 f" href='{esc(catalog.tel(view['tel']))}'", way)


# ---------- части для скрипта ----------


def _sheet() -> str:
    return (f"<dialog id='foaie-v' class='foaie' aria-labelledby='foaie-vt' aria-describedby='foaie-vd'><div class='fo'><div class='fo-h'>"
            f"<h2 id='foaie-vt'>{_say('nup_q')}</h2>"
            f"<button type='button' class='sq x' data-nu{_label('inchide')}>{views._ic('x', 24)}</button></div><p id='foaie-vd'>{_say('nup_t')}</p>"
            f"{failed()}<button type='button' class='btn bad' id='nup-da'>{_say('nup_da')}</button>"
            f"<button type='button' class='btn gr' data-nu>{_say('nup_nu')}</button></div></dialog>")


def failed(word: str = "sters") -> str:
    """Слова отказа; «нет интернета» скрипт открывает, только когда ответа не было."""
    return f"<p class='nemers' role='alert'><span data-net hidden>{_say('net')} </span><span data-iar hidden>{_say(word)}</span></p>"


def _model() -> str:
    """Образцы карточки и строки визита: `vizite.js` снимает копии и вписывает своё через `textContent`."""
    chip = "".join(f"<span class='chip on' data-zi-{k} hidden>{say(word)}</span>" for k, word in (("0", "today"), ("1", "tomorrow")))
    mid = "".join(f"<div data-p='{k}' hidden>{v}</div>" for k, v in _pieces(f"<span data-at>{_FILL}</span>",
                                                                          both("<i data-min></i> min", "<i data-min></i> мин")).items())
    day = f"<p class='zi'>{_svg(_CAL, 21)}<span data-zi>{_FILL}</span></p>"
    months = "".join(f" data-luni-{lng}='{'|'.join(m.rstrip('.') for m in names)}'" for lng, names in zip(("ro", "ru"), MONTHS, strict=True))
    row = (f"<a class='card urm'><span class='d'><b></b><small>{_FILL}</small></span><span class='t'><b data-zi>{_FILL}</b>"
           f"<span data-nume></span><span data-trecut hidden>{_say('trecut')}</span></span>{_svg(_NEXT)}</a>")
    return (f"<div id='model-v'{months} hidden>{_card('', '', '', chip, _moved(' hidden'), day, _form('', mid), '', '')}{row}</div>")


def _stop() -> str:
    return f"<button type='button' class='lk nup' id='nup' hidden>{_say('nup')}</button>"


def head() -> str:
    """Стили и скрипт визитов; скрипт — раньше `mea.js`: тот его зовёт."""
    return f"<link rel='stylesheet' href='{asset_url(VIZITE_CSS)}'><script src='{asset_url(VIZITE_JS)}'></script>"


def section() -> str:
    """Раздел «Vizitele mele» на «Clinica mea»: пуст, пока телефон визитов не хранит."""
    return f"<section id='vizite' hidden><h2 class='sc'>{_say('sc')}</h2><div id='viz'></div>{_stop()}</section>"


def code_form() -> str:
    """Значок на iPhone ссылку из SMS не открывает: её конец вписывают здесь."""
    return (f"<form class='card cod' id='cod' hidden><label for='semne'><b>{_say('sms')}</b><span>{_say('sms_t')}</span></label>"
            f"<div class='row2'><input class='inp' id='semne' type='text' maxlength='{CODE_LEN}' autocomplete='off' autocapitalize='characters' "
            f"spellcheck='false'><button class='btn yes'>{_say('sms_b')}</button></div></form>")


def tail() -> str:
    return _model() + _sheet()


# ---------- страницы ----------


def _html(lang: str, inner: str, data: str = "", script: bool = True) -> str:
    """Каркас «Clinica mea» на языке кода; в предпросмотре ссылки нет ни клиники, ни часа."""
    i = lang == "ru"
    og = (f"<meta property='og:type' content='website'><meta property='og:title' content='{esc(T['sc'][i])}'>"
          f"<meta property='og:description' content='{esc(T['og'][i])}'><meta name='description' content='{esc(T['og'][i])}'>"
          f"<meta property='og:image' content='{plink_page.og_url()}'>")
    css = "".join(f"<link rel='stylesheet' href='{asset_url(p)}'>" for p in (CERERE_CSS, MEA_CSS))
    css += head() if script else f"<link rel='stylesheet' href='{asset_url(VIZITE_CSS)}'>"
    page = _page(*T["sc"], _logo(), inner, "my", data, og + css)
    page = page.replace("<html lang='ro'>", f"<html lang='{lang}' data-l='{lang}'>", 1)
    # язык кода поставлен сразу, `:target` его не сменит: без скрипта — адресом
    for lng in ("ro", "ru"):
        page = page.replace(f"href='#{lng}'", f"href='?l={lng}'", 1)
    return page


def _clinic(crd: dict, now: datetime) -> str:
    """Клиника под визитом — коротко: имя, звонок и дорога уже стоят у визита."""
    from . import mea_page
    ask = (f"<a class='btn' href='/app/cerere/{esc(crd['code'])}'>{views._ic('message', 21)}{say('ask')}</a>" if crd["cereri"]
           else f"<p class='hint'>{say('phone_only')}</p>")
    return f"<section class='card cl'>{_status(crd, now, True)}{ask}</section>{mea_page._hours(crd, now).replace(' hidden>', '>', 1)}"


def _keep(name: str) -> str:
    """Предложение хранить визиты; без скрипта кнопка молчала бы, поэтому открывает его он."""
    text = both(*(esc(t).replace("{nume}", esc(name)) for t in T["pas_t"]))
    return (f"<section class='card pas' id='pas' hidden><h2>{_say('pas')}</h2><p>{text}</p>{failed('iar')}"
            f"<button type='button' class='btn yes' id='pas-da'>{views._ic('phone', 20)}{_say('pas_da')}</button></section>")


def page(view: dict, now: datetime | None, lang: str, *, mark: str, crd: dict | None = None, just: bool = False, keep: bool = False,
         ios: bool = False) -> str:
    """Страница визита; `just` — ответ только что нажат, `ios` — хранить можно и на iPhone."""
    data = f" data-vizita='{esc(view['cod'])}' data-clinica='{esc(view['clinic'] or '')}'{' data-ios' if ios else ''}"
    inner = (f"<h1 tabindex='-1'>{_say('title')}</h1><h2 class='sc'>{_say('sc')}</h2>{_visit(view, crd, now, lang, mark, just)}"
             f"<div id='viz'></div>{_stop()}{_keep(view['name']) if keep and view['state'] != 'closed' else ''}"
             f"{_clinic(crd, now) if crd else ''}{tail()}")
    return _html(lang, inner, data)


def closed(view: dict, lang: str, *, crd: dict | None = None, now: datetime | None = None) -> str:
    """Визит изменён или отменён: часа нет, есть телефон клиники; её часы — если названо, который час."""
    off = {"state": "closed", "can": False, "moved": False, "late": 0, "can_late": False, "call": "", "at": "", "start": "", "way": False}
    return page({**view, **off}, now, lang, mark="", crd=crd if now else None)


def dead(lang: str, limited: bool = False) -> str:
    """Кода нет: ни клиники, ни часа, слова прежней страницы ответа; `limited` — предел адреса: сама ссылка может быть живой."""
    ro, ru = plink_page.W["ro"], plink_page.W["ru"]
    head, sub = (T["lim"], T["lim_t"]) if limited else ((ro["x_h"], ru["x_h"]), (ro["x_sub"], ru["x_sub"]))
    return _html(lang, f"<h1>{both(*map(esc, head))}</h1><p class='card empty'>{both(*map(esc, sub))}</p>",
                 script=False)
