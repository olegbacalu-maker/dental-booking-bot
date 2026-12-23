"""Интерфейс и статистика: дефекты, которых не видно на машине разработчика."""
import re
from datetime import timedelta

from harness import BOT, Client, Result, Server, clinic_today, day_model

CSS = BOT / "app" / "static" / "css" / "panel.css"
SERVICES_TSX = (BOT.parent / "frontend" / "src" / "features" / "settings"
                / "ServicesSettingsScreen.tsx")
APP_CSS = BOT.parent / "frontend" / "src" / "app" / "app.css"

# Знаки, которые рисует система: те же диапазоны, что стережёт
# test_structure._SYSGLYPH в питоновских литералах. Вшитый Inter их не
# покрывает, поэтому в CSS-свойстве content им тоже не место.
_SYSGLYPH = re.compile("[\U0001F000-\U0001FAFF\u2190-\u21FF\u2200-\u22FF"
                       "\u2300-\u23FF\u25A0-\u27BF\u2B00-\u2BFF]")

_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def _d(offset: int) -> str:
    return (clinic_today() + timedelta(days=offset)).isoformat()


def _rules() -> list[tuple[str, str]]:
    """(селектор, объявления) для каждого правила panel.css."""
    return [(m.group(1).strip(), m.group(2))
            for m in _RULE.finditer(CSS.read_text(encoding="utf-8"))]


# ---------- 1. фирменный цвет: у текста есть СВОЙ фон ----------

def suite_css(res: Result) -> None:
    """panel.css: --teal-d как фон обязан называть --on-teal-d как текст (`theme.md`)."""
    by_sel: dict[str, list[str]] = {}
    for sel, body in _rules():
        if "--teal-d" in body or "--on-teal" in body:
            by_sel.setdefault(sel, []).append(body)
    bad = [sel for sel, bodies in by_sel.items()
           if any("background:var(--teal-d)" in b for b in bodies)
           and not any("color:var(--on-teal-d)" in b for b in bodies)]
    res.ok("фон --teal-d всегда называет свой цвет текста", not bad,
           "правила красят фон тёмным фирменным, а текст берут чужой "
           f"(--on-teal посчитан под светлый --teal): {bad}")

    # знаки в content: их рисует Windows, а не вшитый Inter
    bad = []
    for sel, body in _rules():
        for m in re.finditer(r"content\s*:\s*(['\"])(.*?)\1", body):
            found = "".join(dict.fromkeys(_SYSGLYPH.findall(m.group(2))))
            if found:
                bad.append(f"{sel} -> {found}")
    res.ok("оформление не просит знаки у Windows", not bad,
           "content со знаком вне подмножеств Inter (нужен чистый CSS или "
           f"иконка): {bad}")

    # слово, покрашенное <b> в подписи <small>, берёт крупный кегль значения плитки и
    # вылезает из карточки; комментарий CSS перед правилом попадает в селектор — режем по «*/»
    def _sel(raw: str) -> str:
        return raw.split("*/")[-1].strip().replace(" ", "")

    big = [body for sel, body in _rules()
           if _sel(sel) == ".pl-tvb" and "font-size:30px" in body]
    calm = [body for sel, body in _rules() if _sel(sel) == ".pl-tvsmallb"]
    res.ok("крупное значение плитки не подменяет собой подпись",
           not big or (calm and any("font-size:inherit" in b for b in calm)),
           "у .pl-tv b крупный кегль, а .pl-tv small b его не гасит — "
           "покрашенное слово в подписи вылезет из карточки")


# ---------- 3. услуги врача ----------

def suite_doc_services(res: Result) -> None:
    """Гейт svc_empty стережёт ТОЛЬКО услуги, которых касается эта отправка.

    В clinic_test.json «orphan» закреплена за одним d1, а он в архиве. Раньше
    любая правка услуг у d2/d3/d4 упиралась в неё: цикл доходил до чужой
    услуги, видел «активных исполнителей нет» и отбивал всю форму целиком.
    """
    with Server() as s:
        c = Client(s.url).login()
        r = c.post_json("/api/doctors/d3/services", {"services": ["hygiene"]})
        res.check("чужая осиротевшая услуга не мешает сохранить свои",
                  r.msg, "ok_svc_med")

        # обратная сторона: СВОЮ последнюю услугу так не осиротить
        r = c.post_json("/api/doctors/d3/services", {"services": ["consult"]})
        res.check("снять себя с услуги, где ты последний активный, нельзя",
                  r.msg, "svc_empty")


# ---------- 4. границы периода в аналитике ----------

def suite_stats_period(res: Result) -> None:
    """Опечатка в годе получает внятный отказ, а не молчание.

    `<input type=date>` отдаёт «0012-08-15» как законную ISO-дату; период
    выходил в 735 000 дней, и вычитание такого срока падало OverflowError —
    маршрут его не ловил, а BaseHTTPMiddleware не отдаёт ответ вовсе.
    """
    with Server() as s:
        c = Client(s.url).login()
        today = clinic_today().isoformat()
        r = c.get(f"/admin/stats?from=0012-08-15&to={today}")
        res.check("промах по сегменту года — отказ, а не падение",
                  (r.status, r.msg), (303, "bad_period"))
        r = c.get(f"/admin/stats?from=1900-01-01&to={today}")
        res.check("век вместо недели — тот же отказ",
                  (r.status, r.msg), (303, "bad_period"))
        res.ok("отказ показывается словами",
               "Perioada" in c.get("/admin/stats?msg=bad_period").body,
               "страница не показывает баннер bad_period")
        r = c.get(f"/admin/stats?from={_d(-30)}&to={today}")
        res.check("обычный период по-прежнему открывается", r.status, 200)


# ---------- 5. форма журнала и график врача ----------

def suite_form_hours(res: Result) -> None:
    """Окно записи журнала предлагает часы ВЫБРАННОГО врача.

    Сервер отказывает outside_doc по личному графику (work_from/work_to), а
    список строился по часам клиники — форма предлагала 15:00 утреннему врачу
    и получала отказ на то, что сама же и подсказала. Часы по врачам едут
    моделью дня (`form.times`), окно меняет список вместе с врачом.
    """
    with Server(clinic="clinic_split.json") as s:
        c = Client(s.url).login()
        day = _d(1)

        times = day_model(c, day, "da")["form"]["times"]["da"]
        res.ok("день утреннего врача: только его часы (9-13)",
               times and times[0] == "09:00" and times[-1] == "12:00",
               f"предложено {times[:4]}…{times[-2:]} при окне 9-13")
        times = day_model(c, day, "db")["form"]["times"]["db"]
        res.ok("день вечернего врача: только его часы (14-18)",
               times and times[0] == "14:00" and times[-1] == "17:00",
               f"предложено {times[:4]}…{times[-2:]} при окне 14-18")
        allt = day_model(c, day)["form"]["times"]
        res.ok("общий журнал: у каждого врача формы свой список",
               allt.get("da", [None])[0] == "09:00" and allt.get("db", [None])[0] == "14:00",
               f"часы формы: { {k: v[:2] for k, v in allt.items()} }")


# ---------- 6. ширина: страница во всё окно, строка — нет ----------

# носители сплошного текста; список включающий — ниже проверка, что имена живут в разметке
_PROSE = (".hint", ".banner")

# Ниже этого числа потолок страницы означает пустое поле справа: на 2560 старые
# 1500px оставляли 844px пустоты одним куском. 2000 — граница «это ещё ширина
# окна, а не колонка чтения», а не сама величина потолка (она 2200).
_PAGE_MIN = 2000

# сетки, которым auto-fill верен: миниатюры и флажки анамнеза — предметы своего размера;
# список включающий — ниже проверка, что каждое имя ещё объявлено с auto-fill
_FILL_OK = (".docgrid", ".anbox")

# сеток в файле заведомо больше: проверка «нарушителей нет» позеленела бы разом,
# если бы разбор перестал их находить
_GRIDS_MIN = 4

# «Preț» в таблице услуг: 150px — 126px текста при отступах ячейки; длиннее всех пятизначная вилка
# «10000–15000 MDL», 115px (Inter 13px). На прежних 120px вилка резалась и на 2560, и на рабочем 1366.
_PRET_MIN = 150

# Разрыв слова посреди в сводке услуг — только у названия и врачей: цене он сломал бы вилку посреди числа
_WRAP_OK = ("sv-name", "sv-docs")
_BREAK = re.compile(r"overflow-wrap:\s*(?:anywhere|break-word)|word-break:\s*break-all|word-wrap:\s*break-word")


def _sel(raw: str) -> str:
    """Селектор правила: комментарий CSS перед правилом попадает в него, берём хвост после «*/»."""
    return raw.split("*/")[-1].strip().replace(" ", "")


def _py_sources() -> str:
    return "\n".join(p.read_text(encoding="utf-8")
                     for p in (BOT / "app").rglob("*.py"))


def _tsx_sources() -> str:
    """Разметка экранов React без проверок клиента: классы сеток фиши живут в `className`."""
    return "\n".join(p.read_text(encoding="utf-8")
                     for p in (BOT.parent / "frontend" / "src").rglob("*.tsx")
                     if not p.name.endswith(".test.tsx"))


def suite_width(res: Result) -> None:
    """Ширина окна — всем разделам, потолок — у текста: оба конца ломаются молча и по-разному (`theme-screens.md`)."""
    rules = _rules()
    css = CSS.read_text(encoding="utf-8")

    base = [b for s, b in rules if _sel(s) == ".content"]
    res.ok("страница тянется во всю ширину окна",
           any("width:100%" in b and "margin-inline:auto" in b for b in base),
           "у .content нет width:100% с центрированием: без ширины flex-элемент "
           "с авто-полями схлопывается по содержимому, без центрирования весь "
           "остаток окна уходит пустым полем СПРАВА")

    # Потолок страницы: он есть (иначе колонка врача расплывётся на 4K), но не
    # тот, из-за которого жаловались. Числа берём у ЛЮБОГО правила .content* —
    # так же вернулся бы и узкий вариант вроде .content.narrow.
    tight = []
    for s, b in rules:
        if not _sel(s).startswith(".content"):
            continue
        for m in re.finditer(r"max-width:\s*(\d+)px", b):
            if int(m.group(1)) < _PAGE_MIN:
                tight.append(f"{_sel(s)} -> {m.group(1)}px")
    res.ok("страница не заперта в колонку чтения", not tight,
           f"у .content потолок ниже {_PAGE_MIN}px — это снова пустое поле "
           f"справа на широком мониторе: {tight}")
    res.ok("свой потолок у страницы всё-таки есть",
           any("max-width:" in b and "none" not in b for b in base),
           "потолок снят совсем: на 4K колонка врача уходит в 801px, и часовой "
           "визит раздувается в блок под три строки текста")

    # ---- потолок СТРОКИ ----
    root = [b for s, b in rules if _sel(s) == ":root"]
    res.ok("потолок текста назван один раз (--measure в :root)",
           any("--measure:" in b for b in root),
           "переменной --measure нет — значит число стоит по месту, и следующий "
           "абзац заведёт своё")
    for cls in _PROSE:
        bodies = [b for s, b in rules if _sel(s) == cls]
        res.ok(f"{cls}: у сплошного текста свой потолок",
               any("max-width:var(--measure)" in b for b in bodies),
               f"{cls} растягивается вместе со страницей — на 2560 это строка "
               f"в 2152px, и глаз не находит начало следующей")

    # полярность: без этого правило выше зеленеет от переименования класса
    src = _py_sources()
    for cls in _PROSE:
        name = cls.lstrip(".")
        used = re.search(rf"class=['\"][^'\"]*\b{name}\b", src)
        res.ok(f"класс {cls} ещё живёт в разметке", bool(used),
               f"в исходниках нет ни одного class='{name}' — правило про его "
               f"потолок ищет несуществующее имя и зеленеет вхолостую")

    # ---- ряд формы: подпись + поле ----
    setb = [b for s, b in rules if _sel(s) == "table.set"]
    res.ok("ряд формы не растягивается на весь монитор",
           any("max-width:var(--measure-form)" in b for b in setb),
           "table.set без потолка: на 2560 поле «Telefon» становится 1500px, а "
           "шесть списков программы работы разъезжаются по 350px каждый")
    res.ok("потолок формы снимается модификатором, а не наоборот",
           "table.set.set-wide" in css
           and "set-wide" in SERVICES_TSX.read_text(encoding="utf-8"),
           "нет пары «потолок по умолчанию + set-wide на таблице данных»: либо "
           "правило пропало, либо таблица услуг (восемь колонок) потеряла класс")

    # Фиша таблицей не размечена, поэтому свой потолок ей нужен отдельно: на
    # 2560 её главная колонка 1812px, и «Notă (opțional…)» становилось полем в
    # 1780px, а «+ Adaugă în plan» — зелёной полосой во всю ширину.
    fform = [b for s, b in rules if _sel(s) == ".fform"]
    res.ok("формы фиши держат тот же потолок ряда, что и настройки",
           any("max-width:var(--measure-form)" in b for b in fform),
           "у .fform нет потолка --measure-form: поля и кнопки фиши "
           "растягиваются на всю ширину главной колонки")
    res.ok("потолок ряда формы назван ОДНИМ числом",
           len([b for s, b in rules
                if "max-width:" in b and "--measure-form" not in b
                and _sel(s) in (".fform", "table.set")]) == 0,
           "у .fform или table.set потолок вписан числом мимо --measure-form: "
           "поле платежа в фише разойдётся с полем настроек, хотя это одна и "
           "та же строка «подпись + ввод»")

    # Панель формы обнимает содержимое: все её поля заданы шириной в разметке,
    # поэтому растянутая панель дорисовывает белое справа от кнопки («Medic
    # nou» на 2560 — 2152px панели при 643px контролов).
    addf = [b for s, b in rules if _sel(s) == "form.add"]
    res.ok("панель формы обнимает свои поля, а не окно",
           any("width:fit-content" in b for b in addf),
           "form.add тянется во всю ширину: поля заданы числами в разметке, и "
           "остаток панели — просто белое поле справа от последней кнопки")
    res.ok("на узком экране панель по-прежнему переносит поля",
           any("max-width:100%" in b for b in addf),
           "fit-content без max-width:100% на 1366 вылезет за страницу: "
           "содержимое формы журнала шире экрана и обязано переноситься")


def suite_grids(res: Result) -> None:
    """Сетка карточек не оставляет мёртвую колонку, а сетка предметов — своё (`theme-screens.md`)."""
    grids = [(_sel(s), b) for s, b in _rules()
             if "grid-template-columns:repeat(auto-f" in b]
    res.ok("разбор нашёл сетки", len(grids) >= _GRIDS_MIN,
           f"найдено {len(grids)} сеток при ожидаемых {_GRIDS_MIN}+ — разбор "
           "перестал их видеть, и все проверки ниже зеленеют вхолостую")

    bad = sorted({sel for sel, b in grids
                  if "repeat(auto-fill" in b and sel not in _FILL_OK})
    res.ok("сетка карточек делит ряд, а не оставляет пустые колонки", not bad,
           f"auto-fill там, где карточки делят ряд: {bad}. Лишние колонки "
           "держат остаток ширины пустым — на 2560 это мёртвый столбец справа, "
           "и на экране разработчика (1366) его не видно")

    # полярность: исключение обязано описывать живую сетку с живым auto-fill
    fills = {sel for sel, b in grids if "repeat(auto-fill" in b}
    stale = [x for x in _FILL_OK if x not in fills]
    res.ok("список исключений не протух", not stale,
           f"в списке имена, которых уже нет среди сеток на auto-fill: {stale}. "
           "Такой список молча разрешает чужой промах — сетку перевели или "
           "переименовали, а исключение осталось")
    src = _py_sources() + "\n" + _tsx_sources()
    gone = [x for x in _FILL_OK
            if not re.search(rf"class(?:Name)?=['\"][^'\"]*\b{x.lstrip('.')}\b", src)]
    res.ok("сетки-исключения ещё живут в разметке", not gone,
           f"классов нет ни в одном class=/className=: {gone} — правило про "
           "них ищет несуществующее имя")


def suite_tarif_price(res: Result) -> None:
    """Прайс: вилка цен помещается в колонку, цена длиннее переносится, а не обрезается многоточием."""
    css = re.sub(r"/\*.*?\*/", "", APP_CSS.read_text(encoding="utf-8"), flags=re.S)
    m = re.search(r"\.tf-tbl\.ed th:nth-child\(3\)\s*\{\s*width:\s*(\d+)px", css)
    res.ok("вилка цен помещается в свою колонку", bool(m) and int(m.group(1)) >= _PRET_MIN, m and m.group(0))
    own = [m.group(2) for m in _RULE.finditer(css) if m.group(1).strip() == ".tf .tf-val.num"]
    res.ok("длинная цена растит строку", any("white-space: normal" in b and "height: auto" in b for b in own), own)


def suite_svc_table(res: Result) -> None:
    """Колонка «Preț» держит вилку цен одной строкой: ширина — классом колонки в app.css, перенос — только по пробелу."""
    src = SERVICES_TSX.read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", APP_CSS.read_text(encoding="utf-8"), flags=re.S)
    th = (re.search(r'<th className="([\w-]+)">\{T\.cols\.price\}', src)
          if "price: 'Preț'" in src else None)
    widths = [int(x) for x in re.findall(r"\." + re.escape(th.group(1)) + r"\s*\{\s*width:\s*(\d+)px", css)] if th else []
    res.ok("колонка «Preț» вообще размечена шириной", bool(widths),
           "в таблице услуг не нашлось <th> «Preț» с классом, которому app.css даёт "
           "ширину, — либо колонку переименовали, либо ширину сняли, и проверка ниже "
           "зеленеет вхолостую")
    if widths:
        res.ok("вилка цен помещается в свою колонку", min(widths) >= _PRET_MIN,
               f"«Preț» шириной {min(widths)}px при нужных {_PRET_MIN}px: "
               "«10000–15000 MDL» обрежется или переломится на любом экране, включая "
               "рабочий 1366 — ширина таблицы тут ни при чём")

    cell = re.search(r'<td className="([\w-]+)"><span[^>]*>\{s\.price\b', src)
    res.ok("ячейка цены сводки нашлась", bool(cell),
           "в строке-сводке нет <td> с ценой — проверки переноса ниже зеленеют вхолостую")
    if not cell:
        return
    pd = cell.group(1)
    rules = [(m.group(1).strip(), m.group(2)) for m in _RULE.finditer(css)]
    own = [body for sel, body in rules if re.search(rf"td\.{pd}$", sel)]
    res.ok("цена переносится только по пробелу",
           any("overflow-wrap: normal" in b for b in own) and any("word-break: normal" in b for b in own),
           f"у td.{pd} нет своих overflow-wrap: normal и word-break: normal — разрыв "
           "слова, объявленный строке или таблице, наследуется, и вилка цен ломается "
           "посреди числа")
    loose = [sel for sel, body in rules if "sv-tbl" in sel and _BREAK.search(body)
             and (pd in sel or not any(k in sel.split()[-1] for k in _WRAP_OK))]
    res.ok("разрыв слова в сводке — только у названия и врачей", not loose,
           f"разрыв слова посреди объявлен шире названия и врачей: {loose} — он "
           "доходит до ячейки цены")
