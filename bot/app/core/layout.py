"""Каркас страницы журнала: модель оболочки для React и голова документа; соседи и `__all__` — layout.md."""
from __future__ import annotations

import html
import json
import urllib.parse
from datetime import datetime

from .. import brand, db, paths
from .. import engine as eng
from . import cereri, notices, sms_loop
from . import theme
from .auth import (HUB_PERMS, PERM_CERERI, PERM_CLINIC, PERM_DOCTORS, PERM_LABS, PERM_MONEY, PERM_STOCK, PERM_RECALL, PERM_SCHEDULE_ALL,
                   PERM_PRICES, PERM_SETTINGS, PERM_SMS, PERM_TEMPLATES,
                   PIN_MAX, ROLE_LABEL, _pin_rec, can, request_user, schedule_scope)
from .icons import _ic
from .messages import msg_banner, msg_json, msg_state, msg_text, msg_view
from .labels import (_age, _doc_hours_text, _DOC_STATE_RO, _DOW_FULL, _DOW_ORDER, _initials, ALERT_KINDS,
                     dmy, FEEDBACK_EMAIL, HOUR_MAX, HOUR_MIN, LIVE_STATUSES, SITE_URL, SOURCE_LABEL,
                     STATUS_LABEL, status_view, SUPPORT_PHONE)
from .pages import _asset, _asset_ver, fonts_css, pwa_head, standalone, STATIC
from .banners import (_backup_banner, _demo_banner, _license_banner, _license_until, _mail_banner,
                      _setup_hint, _slot_banner, _sms_alert, _split_banner, _tamper_banner, _terms_banner,
                      SETUP_HINT)
from .license_pages import license_cont_page, license_page, license_pay_page


__all__ = (
    "_age", "_asset", "_doc_hours_text", "_DOC_STATE_RO", "_DOW_FULL",
    "_DOW_ORDER", "_ic", "_initials", "ALERT_KINDS", "cereri_item", "data_folder",
    "dmy", "FEEDBACK_EMAIL", "fonts_css", "HOUR_MAX", "HOUR_MIN",
    "license_cont_page", "license_page", "license_pay_page", "LIVE_STATUSES", "msg_json",
    "msg_state", "msg_text", "msg_view", "react_shell", "SECTION_TITLE",
    "SETUP_HINT", "shell_model", "SOURCE_LABEL", "standalone", "STATIC",
    "STATUS_LABEL", "status_view", "SUPPORT_PHONE",
)


def data_folder() -> str:
    """Папка клиники строкой для человека — форматтер над `paths.data_root()`, не второй расчёт; пусто без раскладки."""
    root = paths.data_root()
    return str(root) if root is not None else ""


# экраны, которые сами печатают строку копий (`backup_loop.line()`): баннер её не дублирует
BACKUP_LINE_SCREENS = ("settings_system", "settings_backup")


# ---- React-экраны ----
# список реализованных поверхностей, а не механизм выката: флагов включения нет (react.md)
REACT_SCREENS = frozenset({"cereri", "recall", "schedule_places", "settings_clinic", "doctors_list", "doctor_card",
                           "settings_hub", "settings_lan", "settings_faq",
                           "settings_hours", "settings_services", "settings_templates",
                           "settings_theme",
                           "settings_security", "settings_backup",
                           "settings_crypt", "settings_system", "settings_sms", "settings_phones", "stats",
                           "patients_search", "patient_card", "visit", "odontogram",
                           "perio", "schedule_week", "schedule_all",
                           "schedule_doctor",
                           "schedule_dash",
                           # экран «у кресла»
                           "chair",
                           # санитарные регистры 257/e, 502/e, 501/e и каталог оборудования
                           "registre", "settings_registre",
                           "gcal", "patients_import",
                           # заказы в лабораторию и каталог лабораторий
                           "lab", "settings_lab",
                           # склад материалов и его настройки
                           "stock", "settings_stock",
                           # прайс клиники для плана лечения
                           "tarife"})


# Метка узла React в готовой странице (её печатает `react_shell`).
REACT_MOUNT_MARK = '<div id="root" data-screen="'


# подмножества Inter, без которых не обходится ни один экран; кириллицу браузер просит сам,
# когда на экране есть русские имена
FONT_PRELOAD = ("latin", "latin-ext")


def _doc_head() -> str:
    """<head> страницы журнала; порядок panel.css → стиль темы и скрипт anim в шапке ломаются молча."""
    th = theme.current()
    th_css = theme.vars_css()
    th_bg = theme.STYLES[th["style"]]["--bg"]
    # шрифт — вместе со стилями, иначе быстрый экран раскладывался запасным; crossorigin
    # обязателен: без него предзагрузка не совпала бы с @font-face (react.md)
    pre = "".join(f'\n<link rel="preload" href="/static/fonts/inter-{s}.woff2" '
                  'as="font" type="font/woff2" crossorigin>'
                  for s in FONT_PRELOAD) if th["font"] == "inter" else ""
    return f"""<!doctype html><html lang="ro" data-style="{th['style']}" data-card="{th['card']}" data-odo="{th['odo_btn']}" data-cols="{th['cols']}" data-fill="{th['tile_fill']}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="{th_bg}">
<link rel="icon" type="image/svg+xml" href="/favicon.ico">{pwa_head()}
<title>{html.escape(eng.CLINIC_NAME)} — registru</title>
<link rel="stylesheet" href="/static/css/fonts.css?v={_asset_ver('css', 'fonts.css')}">{pre}
<link rel="stylesheet" href="/static/css/panel.css?v={_asset_ver('css', 'panel.css')}">
<style>{th_css}</style>
<script>/* Класс `anim` — входные анимации цифр и полос при открытии страницы.
ВАЖНО: скрипт обязан стоять В ШАПКЕ — класс нужен ДО первой отрисовки, иначе виден
кадр с конечным состоянием, и анимация выглядит рывком назад. Всё оформление
привязано к `.anim`, поэтому без JS страница просто статична — не пуста.
(Флаг `dp_auto`, которым panel.js гасил анимацию на 303-повторе, ушёл вместе с
panel.js 03.11.2026: React-экраны перезагрузок не делают.) */
document.documentElement.classList.add('anim');
</script></head>"""


# подписи разделов — один словарь для меню и заголовка страницы, иначе слова разошлись бы;
# ключи — значения `active`, страница вне меню получает имя программы
SECTION_TITLE = {"dash": "Panoul principal", "prog": "Programări", "pat": "Pacienți",
                 "med": "Medici", "stat": "Statistici", "set": "Setări",
                 "cer": "Cereri",
                 # список отзыва пациентов, сразу после «Pacienți»
                 "rec": "Rechemări",
                 # санитарные регистры — у всех вошедших
                 "reg": "Registre",
                 "lab": "Laborator",
                 "stoc": "Stoc",
                 # прайс клиники для плана лечения — у всех вошедших
                 "tarife": "Servicii și tarife",
                 # пункты секции «Sincronizări»; SMS — когда сервер предлагает пакет
                 "gcal": "Google Calendar",
                 "sms": "SMS pacienți"}


def section_title(active: str) -> str:
    return SECTION_TITLE.get(active, "DentPilot")


def cereri_item(me: dict | None) -> dict | None:
    """Пункт «Cereri» с числом новых — одна сборка на модель оболочки и опрос колокольчика; None — пункта нет."""
    n = cereri.menu() if me is None or can(me, PERM_CERERI) else None
    return None if n is None else {"key": "cer", "href": notices.OPEN_CERERI, "icon": "nav-cer",
                                   "label": SECTION_TITLE["cer"], "count": n}


def shell_model(active: str, sub: str, rail: bool = False,
                msg: str = "",
                crumbs: list | None = None, title: str = "", tag: str = "") -> dict:
    """Модель каркаса для React; права едут готовыми ответами (`can.*`), а не таблицей — клиент их не вычисляет."""
    # скрытый пункт меню — удобство, не защита: отказ даёт маршрут, адрес набирают руками
    me = request_user()
    show_money = can(me, PERM_MONEY) or me is None
    show_set = can(me, PERM_SETTINGS) or me is None
    # настройки клиники (выбор директора `clinic_by`): по нему клиент решает о справке
    show_clinic = can(me, PERM_CLINIC) or me is None
    # пункт «Setări» — у кого в хабе есть хоть одна плитка; `can.settings` при этом
    # остаётся правом настроек: по нему клиент решает о справке, копии и обновлении
    show_hub = me is None or any(can(me, p) for p in HUB_PERMS)
    show_tpl = can(me, PERM_TEMPLATES) or me is None
    show_docs = can(me, PERM_DOCTORS) or me is None
    # журнал всех врачей и SMS — по праву; врачу клиент узнаёт своего врача (`doctor`),
    # чтобы не рисовать «Programare nouă» учётке, которой записывать некуда
    show_sched = can(me, PERM_SCHEDULE_ALL) or me is None
    show_sms = can(me, PERM_SMS) or me is None
    # «Rechemări»: стойка и директор; врачу пункта нет
    show_recall = can(me, PERM_RECALL) or me is None
    # каталог лабораторий: стойка и директор, врачу — нет
    show_labs = can(me, PERM_LABS) or me is None
    # склад ведут стойка и директор; врач материалы своего визита увидит в фише, не здесь
    show_stock = can(me, PERM_STOCK) or me is None
    # прайс смотрят все вошедшие; править — стойка и директор
    show_prices = can(me, PERM_PRICES) or me is None
    th = theme.current()

    items = [{"key": "dash", "href": "/admin", "icon": "nav-dash", "label": SECTION_TITLE["dash"]},
             {"key": "prog", "href": "/admin/all", "icon": "nav-prog", "label": SECTION_TITLE["prog"]},
             {"key": "pat", "href": "/admin/search", "icon": "nav-pat", "label": SECTION_TITLE["pat"]}]
    if (cer := cereri_item(me)) is not None:
        items.insert(2, cer)
    # заказы технику ведут и врач, и стойка — пункт у всех вошедших
    items.append({"key": "lab", "href": "/admin/lab", "icon": "nav-lab", "label": SECTION_TITLE["lab"]})
    if show_recall:
        items.append({"key": "rec", "href": "/admin/rechemari", "icon": "nav-rec",
                      "label": SECTION_TITLE["rec"]})
    # «Registre» пишут все вошедшие — ассистентка у кресла тоже
    items.append({"key": "reg", "href": "/admin/registre", "icon": "nav-reg",
                  "label": SECTION_TITLE["reg"]})
    if show_stock:
        items.append({"key": "stoc", "href": "/admin/stoc", "icon": "nav-stoc", "label": SECTION_TITLE["stoc"]})
    # прайс смотрят все вошедшие; без `PERM_PRICES` экран только для чтения
    items.append({"key": "tarife", "href": "/admin/tarife", "icon": "nav-tarife", "label": SECTION_TITLE["tarife"]})
    if show_docs:
        items.append({"key": "med", "href": "/admin/medici", "icon": "nav-med",
                      "label": SECTION_TITLE["med"]})
    if show_money:
        items.append({"key": "stat", "href": "/admin/stats", "icon": "nav-stat",
                      "label": SECTION_TITLE["stat"]})
    if show_hub:
        items.append({"key": "set", "href": "/admin/settings", "icon": "nav-set",
                      "label": SECTION_TITLE["set"]})
    # секция «Sincronizări»: пустой список — секции нет вовсе
    sync = []
    # SMS-пакет — когда сервер его предлагает; врачу пункта нет (то же право, что у страницы SMS);
    # кто что меняет и платит, решает API, а не меню
    if sms_loop.offered() and show_sms:
        item = {"key": "sms", "href": "/admin/settings/sms", "icon": "nav-sms",
                "label": SECTION_TITLE["sms"], "dot": "ok" if sms_loop.active() else "off"}
        # остаток на считанные дни — треугольник с подсказкой вместо точки
        if (alert := _sms_alert()):
            item["alert"] = alert
        sync.append(item)
    # Врачу пункта нет: в общем календаре пациенты всех врачей.
    gc = db.gcal_menu()
    if gc["on"] and show_sched and me is not None:
        sync.append({"key": "gcal", "href": "/admin/google", "icon": "nav-gcal",
                     "label": SECTION_TITLE["gcal"], "count": gc["todo"]})

    def _sig(html_: str) -> dict:
        return {"shown": bool(html_), "html": html_}

    return {
        "identity": ({"name": me["name"], "role": me["role"],
                      "role_label": ROLE_LABEL.get(me["role"], me["role"]),
                      "initials": _initials(me["name"]),
                      "can": {"money": show_money, "settings": show_set,
                              "doctors": show_docs, "schedule_all": show_sched,
                              "recall": show_recall, "labs": show_labs,
                              "stock": show_stock, "templates": show_tpl,
                              "prices": show_prices, "clinic": show_clinic},
                      # ключ СВОЕГО врача у журнала, суженного до него
                      # (`auth.schedule_scope`); пусто — журнал всех или ничей
                      "doctor": schedule_scope(me, eng.DOCTORS) or ""} if me else None),
        # знак и адрес обратной связи — строками сервера: знак, нарисованный ещё и в TSX,
        # завёл бы второго владельца одной картинки
        "clinic": {"name": eng.CLINIC_NAME,
                   "mark": brand.mark_svg(28, "logo", flat=True),
                   "logo_topbar": (theme.logo_url() or "") if th.get("logo_topbar") else "",
                   # логотип карточки входа (экран PIN клиента) — как у страницы входа:
                   # если клиника его загрузила, без галочки
                   "logo": theme.logo_url() or ""},
        "runtime": {"version": eng.APP_VERSION, "tz": eng.TZ.key},
        # окно «Despre DentPilot» — факты: папка оттуда, куда программа пишет, срок — как на
        # странице лицензии; пусто — не рисуется
        "about": {"data": data_folder(), "license_until": _license_until()},
        # человек меняется без перезагрузки только при входе по PIN-файлу; иначе выход — ссылкой
        # `/admin/logout`: шлюз демо на этом адресе возвращает слот посетителя
        "entry": {"pin": _pin_rec() is not None, "pin_max": PIN_MAX,
                  "backdrop": brand.backdrop_svg()},
        "nav": {"active": active, "items": items, "sync": sync},
        # оболочка рисует ровно этот список: баннер, забытый здесь, не виден нигде
        "signals": {"license": _sig(_license_banner() + _mail_banner() + _terms_banner()),
                    "tamper": _sig(_tamper_banner()), "split": _sig(_split_banner()),
                    "slot": _sig(_slot_banner()), "setup": _sig(_setup_hint()),
                    "demo": _sig(_demo_banner()), "backup": _sig(_backup_banner())},
        # Число непрочитанных на колокольчике шапки — с первого кадра, до опроса
        # `/api/notices`. Не в `signals`: там только полосы, и клиент рисует их все.
        "notices_unread": notices.unread(me),
        # `title` — страница с собственным именем (фиша — имя пациента); пустой — имя раздела
        "frame": {"title": title or section_title(active), "tag": tag, "sub": sub, "rail": rail,
                  "msg": msg_banner(msg) if msg else "",
                  # навигация раздела — структурой, не разметкой: условие «когда показывать»
                  # остаётся на сервере, React только рисует
                  "crumbs": crumbs or [],
                  # Уголок: знак со словом «DentPilot» — ссылка на сайт. Знак
                  # строкой сервера, как `clinic.mark`, и с СВОЕЙ приставкой id
                  # (`bcmark`): два знака на странице не делят маску.
                  "site": {"href": SITE_URL,
                           "mark": brand.mark_svg(18, "bcmark", flat=True)},
                  "feedback": {
                      "email": FEEDBACK_EMAIL,
                      "href": (f"mailto:{FEEDBACK_EMAIL}?subject="
                               + urllib.parse.quote(f"Feedback DentPilot — "
                                                    f"{eng.CLINIC_NAME} (v{eng.APP_VERSION})")
                               + "&body="
                               + urllib.parse.quote("Ideea / problema mea:\n\n"))},
                  "today": datetime.now(eng.TZ).date().isoformat()},
    }


def react_shell(screen: str, path: str, model: dict,
                params: dict | None = None) -> str:
    """Документ под React: только голова и узел монтирования; модель — атрибутом, чтобы первый кадр не был пуст."""
    e = html.escape
    if screen in BACKUP_LINE_SCREENS and "signals" in model:
        model = {**model, "signals": {**model["signals"], "backup": {"shown": False, "html": ""}}}
    attrs = (f' data-params="{e(json.dumps(params, ensure_ascii=False), quote=True)}"'
             if params else "")
    return _doc_head() + f'''<body data-v="{eng.APP_VERSION}">
<link rel="stylesheet" href="/static/css/bundle.css?v={_asset_ver("css", "bundle.css")}">
{REACT_MOUNT_MARK}{e(screen)}"{attrs}
 data-shell="{e(json.dumps(model, ensure_ascii=False), quote=True)}">
<p class="hint">Interfața nu s-a încărcat.
<a href="{e(path)}">Reîncărcați pagina</a>.</p></div>
<script type="module" src="/static/js/bundle.js?v={_asset_ver("js", "bundle.js")}"></script>
</body></html>'''
