"""Фирменный вид клиники: арифметика палитры и отказы, цвет на страницах, логотип, сверка «Modern» с :root."""
import json
import pathlib
import re
import subprocess

from harness import BOT, PYTHON, ROOT, Client, Result, Server, new_patient, shell_model

CSS = BOT / "app" / "static" / "css" / "panel.css"

# Заголовки настоящих файлов. Программа смотрит только сигнатуру (разбирать
# картинку нечем — Pillow в сборку не едет), поэтому для проверки достаточно
# правильного начала и любого хвоста: проверяется РОВНО то, что проверяет код.
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 128
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 128
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><rect/></svg>'
EXE = b"MZ\x90\x00\x03" + b"\x00" * 128


def _theme_of(clinic: pathlib.Path) -> dict:
    return json.loads(clinic.read_text(encoding="utf-8")).get("theme") or {}


def _root_block() -> str:
    """Кусок `:root{…}` из panel.css — до первой закрывающей скобки правила."""
    text = CSS.read_text(encoding="utf-8")
    start = text.index(":root{")
    return text[start:text.index("}", start)]


def _css_var(block: str, name: str) -> str:
    m = re.search(re.escape(name) + r":([^;]+);", block)
    return m.group(1).strip() if m else ""


# ---------- 1. арифметика и отказы ----------

_PURE = r"""
import json, sys
sys.path.insert(0, r"{bot}")
from app.core import theme as t
from app import engine as eng

out = {{}}

# мусор в цвете: ни одна из этих строк не имеет права доехать до CSS
out["junk"] = {{s: t.parse_hex(s) for s in [
    "red", "#fff", "#GGGGGG", "", "url(http://x)",
    "#0E9F8A;}}body{{display:none", "#0E9F8A /*", "rgb(1,2,3)"]}}
out["good"] = [t.parse_hex("#0e9f8a"), t.parse_hex("0E9F8A"), t.parse_hex("  #0E9F8A  ")]

# установка без выбора обязана дать РОВНО те оттенки, что вшиты в panel.css
d = t.palette(t.DEFAULT_PRIMARY, "modern")
out["default"] = [d["--teal"], d["--teal-d"], d["--teal-soft"], d["--teal-line"],
                  d["--on-teal"]]

# тёмный оттенок читаем на фоне СВОЕГО стиля — для каждого цвета и стиля
weak = []
for hexv, _name in t.PRESETS:
    for st in t.STYLES:
        pal = t.palette(hexv, st)
        bg = t.parse_hex(t.STYLES[st]["--bg"])
        c = t.contrast(t.parse_hex(pal["--teal-d"]), bg)
        if c < 4.5:
            weak.append([hexv, st, round(c, 2)])
out["weak"] = weak

# текст ШАПКИ сайдбара лежит на --teal-d, и цвет ему даёт --on-teal-d.
# Проверяются и предустановки, и крайние светлые выборы: именно на них
# --on-teal (подобранный под светлый --teal) даёт тёмный текст, который на
# тёмной шапке нечитаем. Порог 4.5 — в шапке мелкий текст, не кнопка.
weak_head = []
for hexv in [h for h, _n in t.PRESETS] + ["#FFFFFF", "#F5D90A", "#A3E635", "#22D3EE"]:
    for st in t.STYLES:
        pal = t.palette(hexv, st)
        c = t.contrast(t.parse_hex(pal["--on-teal-d"]), t.parse_hex(pal["--teal-d"]))
        if c < 4.5:
            weak_head.append([hexv, st, round(c, 2)])
out["weak_head"] = weak_head

# Заголовок экрана входа — имя клиники, и красит его тот же --teal-d. Но лежит
# он не на фоне страницы, а на БЕЛОЙ карточке формы, поэтому меряется отдельно:
# фоны стилей светлее белого всего на 4-8%, запас тонкий, и достаточно однажды
# осветлить фон, чтобы вывод «раз читаем на --bg, то читаем и на белом» отпал.
# Порог 4.5 — это обычный текст. Светлые крайние выборы те же, что у шапки.
weak_h1 = []
for hexv in [h for h, _n in t.PRESETS] + ["#FFFFFF", "#F5D90A", "#A3E635", "#22D3EE"]:
    for st in t.STYLES:
        c = t.contrast(t.parse_hex(t.palette(hexv, st)["--teal-d"]), (255, 255, 255))
        if c < 4.5:
            weak_h1.append([hexv, st, round(c, 2)])
out["weak_h1"] = weak_h1

# Подпись на стекле (Sticlă, 16.10): --text3 стиля берётся от --on-glass, а тот
# считается против ХУДШЕГО фона — тонкая заливка шапки поверх пятна фирменного
# цвета (t.glass_worst). Фон зависит от цвета клиники, поэтому все наборы и
# крайние светлые. Порог 4.5: это подпись 12px, не кнопка.
weak_glass = []
for hexv in [h for h, _n in t.PRESETS] + ["#FFFFFF", "#F5D90A", "#A3E635", "#22D3EE", "#111111"]:
    pal = t.palette(hexv, "sticla")
    c = t.contrast(t.parse_hex(pal["--on-glass"]), t.glass_worst(hexv))
    if c < 4.5:
        weak_glass.append([hexv, round(c, 2)])
out["weak_glass"] = weak_glass
out["glass_text3"] = t.STYLES["sticla"]["--text3"]
# худший фон стекла и впрямь темнее сплошной основы Clar — иначе расчёт
# сторожил бы не то место, и подпись Clar прошла бы его даром
out["glass_darker"] = [t.luminance(t.glass_worst(h)) < t.luminance(t.parse_hex(t.STYLES["clar"]["--bg"]))
                       for h, _n in t.PRESETS]

# наведение обязано ОТЛИЧАТЬСЯ от покоя, иначе кнопка не отзывается на мышь
out["same_hover"] = [h for h, _ in t.PRESETS
                     if t.palette(h, "modern")["--teal-d"] == h]

# светлый фирменный цвет -> тёмный текст на кнопке; тёмный -> белый
out["on_light"] = t.palette("#F5D90A", "modern")["--on-teal"]
out["on_dark"] = t.palette("#111111", "modern")["--on-teal"]

# сигнатуры файлов
out["sniff"] = [t.sniff(b"\x89PNG\r\n\x1a\n123"), t.sniff(b"\xff\xd8\xff\xe0"),
                t.sniff(b'<svg onload=x>'), t.sniff(b"MZ\x90\x00"), t.sniff(b"")]

# битая тема в clinic.json не роняет страницу и не попадает в CSS
eng.CONFIG["theme"] = {{"primary": "#fff}}body{{display:none", "style": "нет такого"}}
css = t.vars_css()
out["fallback_css"] = css
out["fallback"] = t.current()

# сами стили — сверить с :root panel.css ключ в ключ и между собой
out["styles"] = t.STYLES
out["labels"] = sorted(t.STYLE_LABEL)

# меню и шрифт (B5): наборы, подписи, читаемость нейтрального меню в каждом
# стиле (текст интерфейса на основе окна), откат битых значений
out["menus"] = t.MENUS
out["menu_labels"] = sorted(t.MENU_LABEL)
out["fonts"] = t.FONTS
out["font_labels"] = sorted(t.FONT_LABEL)
out["weak_menu"] = [[st, round(t.contrast(t.parse_hex(v["--text"]), t.parse_hex(v["--bg"])), 2)]
                    for st, v in t.STYLES.items()
                    if t.contrast(t.parse_hex(v["--text"]), t.parse_hex(v["--bg"])) < 4.5]
eng.CONFIG["theme"] = {{"menu": "розовое", "font": "Comic Sans"}}
out["fallback2"] = [t.current()["menu"], t.current()["font"]]
out["family"] = t.font_stack()

# вид карточки визита (03.10): два вида, «имя впереди» по умолчанию, битое
# значение — любого типа: из рук правленый clinic.json не роняет страницу
out["cards"] = sorted(t.CARD_LABEL)
out["card_default"] = t.DEFAULT_CARD
out["card_fallback"] = []
for junk in ("zigzag", ["time"], None, 7):
    eng.CONFIG["theme"] = {{"card": junk}}
    out["card_fallback"].append(t.current()["card"])
eng.CONFIG["theme"] = {{"card": "time"}}
out["card_kept"] = t.current()["card"]

print("@@" + json.dumps(out))
"""


def suite_palette(res: Result) -> None:
    """Без сервера: разбор цвета, вывод оттенков, сигнатуры файлов."""
    code = _PURE.format(bot=str(BOT))
    p = subprocess.run([str(PYTHON), "-c", code], capture_output=True, text=True,
                       encoding="utf-8", cwd=str(BOT))
    if "@@" not in p.stdout:
        res.failed.append(("набор палитры не запустился", p.stderr[-1500:]))
        return
    out = json.loads(p.stdout.split("@@", 1)[1].strip())

    for s, got in out["junk"].items():
        res.ok(f"мусор в цвете отвергнут: {s!r}", got is None,
               f"разобрался как {got!r} — это уехало бы в таблицу стилей")
    res.check("три записи одного цвета читаются одинаково",
              out["good"], [[14, 159, 138]] * 3)

    teal, dark, soft, line, on = out["default"]
    res.check("цвет по умолчанию — фирменный зелёный", teal, "#0E9F8A")
    res.check("оттенок наведения совпадает с вшитым в panel.css", dark, "#0B7E6D")
    res.check("подложка совпадает с вшитой", soft, "#EAFBF5")
    res.check("кромка совпадает с вшитой", line, "#CCF0E7")
    res.check("текст на фирменной кнопке остался белым", on, "#FFFFFF")

    res.ok("текст шапки читаем на тёмном фирменном при любом выборе",
           not out["weak_head"], f"слабый контраст: {out['weak_head']}")
    res.ok("тёмный оттенок читаем при любом выборе и стиле", not out["weak"],
           f"контраст ниже 4.5: {out['weak']}")
    res.ok("заголовок входа читаем на белой карточке при любом выборе",
           not out["weak_h1"], f"контраст ниже 4.5: {out['weak_h1']}")
    res.ok("подпись на стекле читаема на худшем фоне при любом цвете",
           not out["weak_glass"], f"контраст --on-glass ниже 4.5: {out['weak_glass']}")
    res.check("у Sticlă подпись берётся от --on-glass", out["glass_text3"], "var(--on-glass)")
    res.ok("худший фон стекла темнее основы Clar — расчёт смотрит в нужное место",
           all(out["glass_darker"]), f"{out['glass_darker']}")
    res.ok("наведение отличается от покоя", not out["same_hover"],
           f"совпало у {out['same_hover']}")
    res.check("на светлом фирменном цвете текст тёмный", out["on_light"], "#162033")
    res.check("на тёмном фирменном цвете текст белый", out["on_dark"], "#FFFFFF")

    png, jpg, svg, exe, empty = out["sniff"]
    res.check("PNG опознан", png, "png")
    res.check("JPEG опознан", jpg, "jpg")
    res.ok("SVG не считается картинкой", svg is None,
           "SVG — документ со скриптами, отдавать его как логотип нельзя")
    res.ok("исполняемый файл не считается картинкой", exe is None, f"опознан как {exe!r}")
    res.ok("пустой файл не считается картинкой", empty is None, f"опознан как {empty!r}")

    res.check("битая тема откатывается к фирменной и к стилю по умолчанию",
              [out["fallback"]["primary"], out["fallback"]["style"]],
              ["#0E9F8A", "clar"])
    res.ok("подстановка в CSS невозможна",
           "display:none" not in out["fallback_css"]
           and "}" not in out["fallback_css"][:-1],
           f"в таблицу стилей уехало: {out['fallback_css'][:200]!r}")

    # Шапка сайдбара залита фирменным цветом, и её текст обязан брать цвет,
    # посчитанный ПОД ЭТОТ фон. Проверка смотрит в сам panel.css: расчёт выше
    # останется верным, даже если правило вернут на --on-teal, и тогда жёлтая
    # клиника получит тёмный текст на тёмной шапке, а тесты промолчат.
    css = CSS.read_text(encoding="utf-8")
    # оба звена: правило панели берёт группу --side-*, а группа по умолчанию — тёмный фирменный
    # и текст под него; одно звено без другого зелено и на сломанном
    m = re.search(r"\.side\{([^}]*)\}", css)
    head = m.group(1) if m else ""
    res.ok("боковая панель красится через группу меню",
           "background:var(--side-bg)" in head and "color:var(--side-fg)" in head,
           f"правило: {head!r}")
    block = _root_block()
    res.check("по умолчанию меню фирменное: заливка --teal-d",
              _css_var(block, "--side-bg"), "var(--teal-d)")
    res.check("текст меню берёт цвет, посчитанный под тёмный фон",
              _css_var(block, "--side-fg"), "var(--on-teal-d)")

    # серые тексты интерфейса на фирменной заливке ~2:1 — нечитаемы, а на экране остаются;
    # полярность: правил .side обязано найтись несколько, иначе сторожится пустота
    side_rules = re.findall(r"(\.side[^{}]*)\{([^}]*)\}", css)
    grey = [sel.strip() for sel, body in side_rules
            if re.search(r"color:var\(--text[23]?\)", body)]
    res.ok("в боковой панели нет серых текстов интерфейса",
           not grey and len(side_rules) >= 5,
           f"правил .side найдено {len(side_rules)}; красят серым: {grey} — "
           f"на фирменной заливке такой текст нечитаем, а на экране остаётся")
    # и наоборот: цвет прямо от --on-teal-d остался бы белым на нейтральном меню —
    # внутри .side цвет только от --side-fg
    direct = [sel.strip() for sel, body in side_rules
              if re.search(r"var\(--on-teal(-d)?\)", body)]
    res.ok("в боковой панели цвет идёт только через группу меню",
           not direct, f"минуют --side-fg: {direct}")

    # «Modern» = то, что клиника видит сегодня: сверка с panel.css по ВСЕМ ключам стиля,
    # не по избранным — забытый ключ разошёлся бы молча
    block = _root_block()
    modern = out["styles"]["modern"]
    drift = [f"{k}: {modern[k]!r} в STYLES, {_css_var(block, k)!r} в :root"
             for k in modern if _css_var(block, k) != modern[k]]
    res.ok("стиль «Modern» повторяет :root в panel.css", not drift,
           f"разошлись: {drift}")
    # и с третьей записью здесь — иначе код сверялся бы сам с собой
    third = [k for k, v in _MODERN.items() if modern.get(k) != v]
    res.ok("«Modern» — те значения, что записаны в тесте", not third,
           f"разошлись с записью теста: {third}")
    # Один набор ключей у всех: предпросмотр кладёт переменные стиля инлайном
    # на <html>, и ключ без пары у соседа пережил бы переключение назад.
    keysets = {st: tuple(sorted(v)) for st, v in out["styles"].items()}
    odd = [st for st, ks in keysets.items() if ks != keysets["modern"]]
    res.ok("все стили задают один и тот же набор переменных", not odd,
           f"набор ключей отличается у: {odd}")
    res.check("стилей шесть, у каждого подпись",
              [sorted(out["styles"]), out["labels"]],
              [["calm", "clar", "elegant", "fluent", "modern", "sticla"]] * 2)
    # --panel сплошной у всех (`theme-glass.md`)
    res.ok("--panel не отдан ни одному стилю",
           not any("--panel" in v for v in out["styles"].values()),
           "стиль переопределил --panel — стекло ставится через --surface")
    # Выключенные «Эффекты прозрачности» Windows гасят материал у любого стиля:
    # блок @media в panel.css обязан перебить строку темы (она печатается
    # ПОЗЖЕ) — значит :root:root, и назвать каждый ключ, который делает стекло
    # стеклом. Новый ключ материала — сюда и в блок.
    m = re.search(r"@media \(prefers-reduced-transparency:reduce\)\{\s*:root:root\{([^}]*)\}", css)
    solid = m.group(1) if m else ""
    need = ["--page-bg:var(--bg)", "--surface:var(--panel)", "--surface-live:var(--panel)",
            "--glass-blur:none", "--top-blur:none", "--noise-a:0", "--side-a:100%"]
    res.ok("выключенная прозрачность Windows гасит стекло у любого стиля",
           bool(m) and all(k in solid for k in need),
           f"в блоке prefers-reduced-transparency нет :root:root или ключей: {solid!r}")

    # меню и шрифт — те же два инварианта, что у стилей: умолчание повторяет :root,
    # у вариантов один набор ключей
    menus = out["menus"]
    drift = [k for k, v in menus["brand"].items() if _css_var(block, k) != v]
    res.ok("меню по умолчанию повторяет :root в panel.css", not drift,
           f"разошлись: {drift}")
    res.ok("все варианты меню задают один набор переменных",
           all(sorted(v) == sorted(menus["brand"]) for v in menus.values()),
           f"{ {k: sorted(v) for k, v in menus.items()} }")
    res.check("вариантов меню три, у каждого подпись",
              [sorted(menus), out["menu_labels"]], [["brand", "neutral", "soft"]] * 2)
    res.ok("нейтральное меню читаемо в каждом стиле", not out["weak_menu"],
           f"контраст текста на основе окна ниже 4.5: {out['weak_menu']}")
    res.check("шрифт по умолчанию — вшитый Inter, как в :root",
              _css_var(block, "--font"), out["fonts"]["inter"])
    res.check("шрифтов два, у каждого подпись",
              [sorted(out["fonts"]), out["font_labels"]], [["inter", "system"]] * 2)
    res.check("битые меню и шрифт откатываются к умолчаниям",
              out["fallback2"], ["soft", "inter"])
    res.check("страницам со своей вёрсткой уходит тот же набор семейств",
              out["family"], out["fonts"]["inter"])
    res.check("видов карточки два, по умолчанию «имя впереди»",
              [out["cards"], out["card_default"]], [["name", "time"], "name"])
    res.check("битый вид карточки любого типа откатывается к умолчанию",
              out["card_fallback"], ["name"] * 4)
    res.check("выбранный вид карточки читается как есть", out["card_kept"], "time")


# значения modern — третья запись рядом с проверкой, иначе тест сверяет код сам с собой;
# здесь не все ключи стиля, а по нескольку из каждой группы
_MODERN = {
    "--r-block": "14px", "--h-ctl": "44px", "--lift": "-1px", "--h1-mark": "block",
    "--bg": "#F6FBF8", "--line": "#E7EDF5", "--line2": "#F1F6FA",
    "--text2": "#535E6D", "--text3": "#627083",
    "--r-card": "18px", "--r-ctl": "12px",
    "--sh": "0 1px 2px rgba(15,23,42,.05),0 6px 18px rgba(15,23,42,.05)",
    "--sh2": "0 2px 4px rgba(15,23,42,.05),0 10px 26px rgba(15,23,42,.07)",
    "--sh3": "0 3px 6px rgba(15,23,42,.06),0 18px 40px rgba(15,23,42,.10)",
    # материал: у сплошного стиля — псевдонимы, размытия нет
    "--page-bg": "var(--bg)", "--surface": "var(--panel)", "--surface-live": "var(--panel)",
    "--glass-blur": "none", "--noise-a": "0", "--side-a": "100%", "--fill": "var(--bg)",
}


# ---------- 1б. контраст: фирменная кнопка и серый текст ----------

APP_CSS = ROOT / "frontend" / "src" / "app" / "app.css"

_CONTRAST = r"""
import json, sys
sys.path.insert(0, r"{bot}")
from app.core import theme as t

k = {k}
# «свой» цвет клиники — любой: куб 6x6x6 вместо одного-двух крайних
cube = ["#%02X%02X%02X" % (r, g, b) for r in range(0, 256, 51)
        for g in range(0, 256, 51) for b in range(0, 256, 51)]
colors = [h for h, _n in t.PRESETS] + cube
weak, same = [], []
for hexv in colors:
    for st in t.STYLES:
        pal = t.palette(hexv, st)
        fg, rest = t.parse_hex(pal["--on-teal-d"]), t.parse_hex(pal["--teal-d"])
        hover = t._mix(rest, (0, 0, 0), k)
        for name, bg in (("покой", rest), ("наведение", hover)):
            c = t.contrast(fg, bg)
            if c < 4.5:
                weak.append([hexv, st, name, round(c, 2)])
        if hover == rest and rest != (0, 0, 0):     # чёрный темнее не станет
            same.append([hexv, st])
greys = []
for st, v in t.STYLES.items():
    for key in ("--text2", "--text3"):
        fg = t.parse_hex(v[key])
        if fg is None:
            continue
        for where, bg in (("фон", t.parse_hex(v["--bg"])), ("панель", (255, 255, 255))):
            greys.append([st, key, v[key], where, round(t.contrast(fg, bg), 2)])
print("@@" + json.dumps({{
    "n_colors": len(colors), "n_styles": len(t.STYLES), "weak": weak, "same": same, "greys": greys,
    "glass_text3": t.to_hex(t._GLASS_TEXT3), "clar_text3": t.STYLES["clar"]["--text3"],
}}))
"""

# белый на светлом --teal (3:1) остаётся только у выбранных состояний и значков; фирменная кнопка — на --teal-d
_ON_TEAL_OK = {
    ".gdrop::before", ".mcal td a.seld", ".halfpick .hp.on", ".tabbtn.on",
    ".dlg-form .br-chip.stalp,.dlg-form .br-chip.stalp:hover", ".pbadge.in_lucru",
    ".plan-row .pact .pgo:hover", ".hero-av", ".tabs button.on", ".pl-pg.on",
    ".dp-lan-btn.on",
    ".dp-react-root .dlg-form .dp-minpick .mp.on,.dp-react-root .dlg-form .dp-minpick .mp.on:hover",
    ".dp-qf-list button.on", ".stx-seg-s .on", ".dp-seg a.on", ".vf-tn.work",
    ".dp-react-root .dp-seg > button.on", ".dp-react-root .dp-lay.on .box", ".dp-react-root .dp-pl-av",
    ".dp-react-root .hero-bar-av", ".dp-react-root .dp-sms-tag", ".side nav a .nav-count",
    ".dp-react-root .dp-sfl-r.on:not(.has) .l", ".dp-react-root .rc-n.hot", ".dp-react-root .gdl-sb.on",
    ".dp-sign .dp-seg button.on", ".pi .pi-steps .on span", ".lb-t.on", ".lb-go:hover", ".dp-bell-n",
    ".th-seg input:checked + span",
}

# серый ниже 4.5 — только здесь, со значением: правка значения снимает исключение
_GREY_OK = {("fluent", "--text3", "#707070", "фон")}


def _rules(path: pathlib.Path) -> list[tuple[str, str]]:
    """Правила таблицы: селектор без лишних пробелов и тело без пробелов вовсе."""
    text = re.sub(r"/\*.*?\*/", "", path.read_text(encoding="utf-8"), flags=re.S)
    return [(re.sub(r"\s*,\s*", ",", " ".join(m.group(1).split())), re.sub(r"\s+", "", m.group(2)))
            for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text)]


def _paints(body: str, bg: str, fg: str) -> bool:
    return (re.search(r"(?<![-\w])background:var\(" + re.escape(bg) + r"\)", body) is not None
            and re.search(r"(?<![-\w])color:var\(" + re.escape(fg) + r"\)", body) is not None)


def suite_contrast(res: Result) -> None:
    """Фирменная кнопка 4.5:1 во всех стилях и при любом цвете клиники; серый текст стилей — AA."""
    block = _root_block()
    m = re.fullmatch(r"color-mix\(in srgb,var\(--teal-d\) (\d+)%,#000\)", _css_var(block, "--teal-dd"))
    if not res.ok("якорь: наведение кнопки --teal-dd — --teal-d с долей чёрного", bool(m),
                  f"--teal-dd в :root: {_css_var(block, '--teal-dd')!r}"):
        return
    pm = re.search(r'^ACCENT_DD = "color-mix\(in srgb,\{\} (\d+)%,#000\)"',
                   (BOT / "app" / "core" / "theme.py").read_text(encoding="utf-8"), re.M)
    res.check("наведение кнопки страниц без panel.css — та же доля чёрного, что --teal-dd",
              pm and pm.group(1), m.group(1))
    code = _CONTRAST.format(bot=str(BOT), k=(100 - int(m.group(1))) / 100)
    p = subprocess.run([str(PYTHON), "-c", code], capture_output=True, text=True,
                       encoding="utf-8", cwd=str(BOT))
    if "@@" not in p.stdout:
        res.failed.append(("набор контраста не запустился", p.stderr[-1500:]))
        return
    out = json.loads(p.stdout.split("@@", 1)[1].strip())
    if not res.check("якорь: шесть стилей и шесть готовых цветов плюс куб «своих»",
                     [out["n_styles"], out["n_colors"]], [6, 6 + 216]):
        return
    res.ok("текст фирменной кнопки ≥ 4.5 в покое и при наведении — все стили, любой цвет",
           not out["weak"], f"слабый контраст (цвет, стиль, состояние, отношение): {out['weak'][:12]}")
    res.ok("наведение кнопки отличается от покоя", not out["same"], f"совпало у {out['same'][:12]}")

    sheets = {"panel.css": _rules(CSS), "app.css": _rules(APP_CSS)}
    rest_b = [b for s, b in sheets["panel.css"] if s.startswith(".savebtn,form.add button,")]
    hover_b = [b for s, b in sheets["panel.css"] if s.startswith(".savebtn:hover,")]
    res.check("якорь: рецепт фирменной кнопки — покой на --teal-d, наведение на --teal-dd",
              [[_paints(b, "--teal-d", "--on-teal-d") for b in rest_b],
               [_paints(b, "--teal-dd", "--on-teal-d") for b in hover_b]], [[True], [True]])
    on_d = [s for rules in sheets.values() for s, b in rules if _paints(b, "--teal-d", "--on-teal-d")]
    res.ok("фирменные кнопки обеих таблиц — на --teal-d с текстом --on-teal-d", len(on_d) >= 16,
           f"правил с этой парой {len(on_d)}: {on_d}")
    light = [f"{f}: {s}" for f, rules in sheets.items() for s, b in rules
             if _paints(b, "--teal", "--on-teal") and s not in _ON_TEAL_OK]
    res.ok("белый на светлом --teal — только у выбранных состояний и значков", not light,
           f"кнопка — на --teal-d и --on-teal-d (4.5:1); выбранное состояние или значок — в _ON_TEAL_OK: {light}")
    wrong = [f"{f}: {s}" for f, rules in sheets.items() for s, b in rules
             if _paints(b, "--teal-d", "--on-teal") or _paints(b, "--teal-dd", "--on-teal")]
    res.ok("на тёмной фирменной заливке текст --on-teal-d, не --on-teal", not wrong,
           f"--on-teal посчитан под светлый --teal и на тёмном врёт: {wrong}")
    rest = {sel for rules in sheets.values() for s, b in rules if _paints(b, "--teal-d", "--on-teal-d")
            for sel in s.split(",") if ":" not in sel}
    flat = [f"{f}: {s}" for f, rules in sheets.items() for s, b in rules
            if "background:var(--teal-d)" in b
            and any(sel.endswith(":hover") and sel[:-6] in rest for sel in s.split(","))]
    res.ok("наведение фирменной кнопки не повторяет покой", not flat, f"наведение = покой: {flat}")

    greys = out["greys"]
    # у Sticlă подпись — --on-glass (набор палитры), числом только --text2
    res.ok("якорь: серые стилей найдены", len(greys) == 22, f"{len(greys)}: {greys}")
    weak = [g for g in greys if g[4] < 4.5 and tuple(g[:4]) not in _GREY_OK]
    res.ok("серый текст стилей ≥ 4.5 на фоне и на панели", not weak, f"ниже AA: {weak}")
    stale = [k for k in _GREY_OK if not any(tuple(g[:4]) == k and g[4] < 4.5 for g in greys)]
    res.ok("исключения серого не устарели", not stale, f"значение сменилось или уже AA: {stale}")
    res.check("подпись стекла считается от подписи Clar", out["glass_text3"], out["clar_text3"])

    want = {"--violet-t": "#6D28D9", "--blue-t": "#1F4F99", "--grey": "#64748B", "--r-pill": "999px",
            "--sp-1": "4px", "--sp-2": "8px", "--sp-3": "12px", "--sp-4": "16px", "--sp-5": "24px",
            "--sp-6": "32px"}
    res.check("новые имена в :root", {k: _css_var(block, k) for k in want}, want)
    pads = {k: _css_var(block, k) for k in ("--pad-card", "--pad-block", "--pad-tile")}
    res.ok("отступы карточек берут ступени --sp-*", all("var(--sp-" in v for v in pads.values()), f"{pads}")


# ---------- 2. цвет доехал до страниц ----------

def suite_pages(res: Result) -> None:
    with Server() as s:
        c = Client(s.url).login()
        anon = Client(s.url)

        page = c.get("/admin").body
        res.ok("журнал открывается со стилем по умолчанию — Clar (08.10)",
               'data-style="clar"' in page, "нет data-style=clar на <html>")
        res.ok("переопределение переменных приехало в шапку",
               "<style>:root{" in page and "--teal:#0E9F8A" in page,
               "нет блока темы")

        head = page.split("<style>:root{", 1)[1].split("</style>", 1)[0]
        painted = [v for v in ("--red", "--green:", "--amber", "--blue")
                   if v in head]
        res.ok("цвета смысла тема не трогает", not painted,
               f"в теме оказались {painted} — «Urgențe» сменили бы цвет")

        # плитка зерна Sticlă: маршрут статики отдаёт img/*.png байтами
        tile = c.get("/static/img/noise.png")
        res.ok("плитка зерна отдаётся как PNG",
               tile.status == 200 and "image/png" in tile.header("Content-Type")
               and tile.raw[:8] == b"\x89PNG\r\n\x1a\n",
               f"код {tile.status}, {tile.header('Content-Type')!r}")
        res.ok("из img/ отдаётся только png", c.get("/static/img/noise.svg").status == 404,
               "отдал не png")

        hub = json.loads(c.get("/api/settings/hub").body)["data"]["tiles"]
        res.ok("вид клиники есть в хабе настроек",
               any(t["href"] == "/admin/settings/theme" for t in hub), "нет плитки")

        # набор стилей, цветов, меню, шрифтов и видов карточки держит
        # test_settings_api.suite_theme; здесь — что экран живой
        form = c.get("/admin/settings/theme")
        res.ok("экран вида открывается — узел React",
               form.status == 200 and 'data-screen="settings_theme"' in form.body,
               f"код {form.status}")
        opts = json.loads(c.get("/api/settings/theme").body)["data"]
        res.ok("на экран приезжают стили, шесть цветов и свой цвет",
               {"modern", "elegant", "calm", "fluent"} <= {x["key"] for x in opts["styles"]}
               and len(opts["presets"]) == 6 and "custom" in opts,
               "варианты не приехали")

        r = c.post_json("/api/settings/theme", {"style": "calm", "primary": "#7C3AED",
                                                "custom": "#000000"})
        res.check("тема сохраняется", r.msg, "ok_theme")

        page = c.get("/admin").body
        res.ok("выбранный стиль применился", 'data-style="calm"' in page,
               "стиль не доехал")
        res.ok("выбранный цвет применился", "--teal:#7C3AED" in page,
               "цвет не доехал")
        res.ok("полоса браузера перекрасилась вместе со стилем",
               'content="#F2F7F4"' in page, "theme-color остался прежним")

        # меню и шрифт — тем же путём, что стиль и цвет
        r = c.post_json("/api/settings/theme", {"style": "calm", "primary": "#7C3AED",
                                                "custom": "#000000", "menu": "neutral",
                                                "font": "system"})
        res.check("меню и шрифт сохраняются", r.msg, "ok_theme")
        head = c.get("/admin").body.split("<style>:root{", 1)[1].split("</style>", 1)[0]
        res.ok("нейтральное меню приехало в шапку", "--side-bg:var(--bg)" in head,
               "меню осталось фирменным")
        res.ok("системный шрифт приехал в шапку",
               "--font:'Segoe UI Variable Text'" in head, "шрифт остался Inter")
        # пара к «голова заранее просит шрифт» в test_admin: файлы Inter
        # системному шрифту не нужны, и качать их на каждой странице незачем
        res.ok("системному шрифту голова файлов Inter не просит",
               'rel="preload"' not in c.get("/admin").body, "предзагрузка осталась")
        login_f = anon.get("/admin/login").body
        res.ok("экран входа взял тот же шрифт",
               "font-family:'Segoe UI Variable Text'" in login_f
               and "__FAMILY__" not in login_f,
               "у входа своя вёрстка — заполнитель не подставился")
        c.post_json("/api/settings/theme", {"style": "calm", "primary": "#7C3AED",
                                            "custom": ""})
        res.check("без полей меню и шрифта прежний выбор цел",
                  [_theme_of(s.clinic).get("menu"), _theme_of(s.clinic).get("font")],
                  ["neutral", "system"])
        r = c.post_json("/api/settings/theme", {"style": "calm", "primary": "#7C3AED",
                                                "custom": "", "menu": "розовое"})
        res.check("незнакомое меню не сохраняется", r.msg, "bad_set")
        r = c.post_json("/api/settings/theme", {"style": "calm", "primary": "#7C3AED",
                                                "custom": "", "font": "Comic Sans"})
        res.check("незнакомый шрифт не сохраняется", r.msg, "bad_set")

        # вид карточки — тем же путём; едет атрибутом документа, а не переменной:
        # у «времени впереди» другой порядок строк
        res.ok("по умолчанию документ несёт «имя впереди»",
               'data-card="name"' in c.get("/admin").body, "атрибута нет")
        r = c.post_json("/api/settings/theme", {"style": "calm", "primary": "#7C3AED",
                                                "custom": "", "card": "time"})
        res.check("вид карточки сохраняется", r.msg, "ok_theme")
        # голова одна на старую страницу и на React (`layout._doc_head`)
        res.ok("вид карточки приехал атрибутом документа",
               'data-card="time"' in c.get("/admin").body, "атрибут не сменился")
        c.post_json("/api/settings/theme", {"style": "calm", "primary": "#7C3AED",
                                            "custom": ""})
        res.check("без поля вида прежний выбор цел",
                  _theme_of(s.clinic).get("card"), "time")
        r = c.post_json("/api/settings/theme", {"style": "calm", "primary": "#7C3AED",
                                                "custom": "", "card": "zigzag"})
        res.check("незнакомый вид карточки не сохраняется", r.msg, "bad_set")
        res.check("экрану вида приезжает выбранный вид карточки",
                  json.loads(c.get("/api/settings/theme").body)["data"]["card"], "time")

        login = anon.get("/admin/login").body
        res.ok("экран входа перекрашен", "#7C3AED" in login,
               "вход остался зелёным — у него своя вёрстка, и её легко забыть")
        # значение в правиле заголовка, а не цвет на странице: чистым акцентом покрашена кнопка;
        # чистый акцент в заголовке на светлом выборе — 1.6:1, а на зелёном незаметен
        h1 = re.search(r"h1\{[^}]*\}", login)
        color = re.search(r"color:(#[0-9A-Fa-f]{6})", h1.group(0)) if h1 else None
        res.check("заголовок входа взял тёмный оттенок, а не чистый акцент",
                  color.group(1) if color else f"не нашлось: {h1 and h1.group(0)}",
                  "#612DB9")

        cfg = json.loads(s.clinic.read_text(encoding="utf-8"))
        res.ok("сохранение темы не тронуло остальной профиль",
               bool(cfg.get("doctors")) and bool(cfg.get("services"))
               and bool(cfg.get("hours")),
               "секции профиля пропали при сохранении вида")
        res.check("тема легла в clinic.json",
                  [cfg["theme"]["style"], cfg["theme"]["primary"]],
                  ["calm", "#7C3AED"])

        r = c.post_json("/api/settings/theme", {"style": "calm",
                                                "primary": "#fff}body{display:none",
                                                "custom": ""})
        res.check("мусорный цвет не сохраняется", r.msg, "bad_set")
        r = c.post_json("/api/settings/theme", {"style": "хакер", "primary": "#7C3AED",
                                                "custom": ""})
        res.check("незнакомый стиль не сохраняется", r.msg, "bad_set")
        res.check("после отказа тема прежняя",
                  _theme_of(s.clinic)["primary"], "#7C3AED")

        r = c.post_json("/api/settings/theme", {"style": "modern", "primary": "custom",
                                                "custom": "#123456"})
        res.check("свой цвет сохраняется", r.msg, "ok_theme")
        res.check("свой цвет лёг в профиль",
                  _theme_of(s.clinic)["primary"], "#123456")

        r = c.get("/api/settings/theme/palette?c=%23123456&style=modern")
        res.ok("предпросмотр своего цвета считает сервер",
               r.status == 200 and json.loads(r.body)["data"]["--teal"] == "#123456",
               f"ответ {r.status}: {r.body[:120]}")
        res.check("мусор в предпросмотре отвергается",
                  c.get("/api/settings/theme/palette?c=red").status, 422)

        # заполнитель, которого не знает подстановка, уезжает в стили строкой — правило молча не применяется
        pid = new_patient(c, "Pacient Culoare", "+37360111222")
        sheets = {"/admin/login": anon, "/admin/casa": c,
                  **{f"/admin/patient/{pid}/{p}": c
                     for p in ("acord", "plan-acord", "deviz", "fisa043", "anamneza/print")}}
        left = {}
        for path, who in sheets.items():
            r = who.get(path)
            if r.status == 200:
                left[path] = sorted(set(re.findall(r"__[A-Z][A-Z_]*__", r.body)))
        if res.ok("якорь: печатные листы и вход открылись", len(left) == len(sheets),
                  f"открылись только {sorted(left)}"):
            res.ok("в листах и на входе не осталось __ЗАПОЛНИТЕЛЕЙ__",
                   not any(left.values()), f"{ {k: v for k, v in left.items() if v} }")

        res.ok("без входа экран вида не отдаётся",
               anon.get("/admin/settings/theme").status == 303, "отдался")
        res.ok("без входа тему не сохранить",
               anon.post_json("/api/settings/theme",
                              {"style": "calm", "primary": "#000000"}).status == 401,
               "сохранилось")


# ---------- 3. логотип ----------

def suite_logo(res: Result) -> None:
    with Server() as s:
        c = Client(s.url).login()
        anon = Client(s.url)

        res.check("без логотипа адрес пустой", anon.get("/clinic-logo").status, 404)

        r = c.post_file("/api/settings/theme/logo", "file", "logo.png", PNG)
        res.check("PNG принимается", r.msg, "ok_logo")

        got = anon.get("/clinic-logo")
        res.ok("логотип отдаётся БЕЗ входа — он нужен экрану входа",
               got.status == 200, f"код {got.status}")
        res.check("отдаётся с типом картинки", got.header("Content-Type"), "image/png")
        res.check("отдаётся ровно то, что загрузили", got.raw, PNG)

        res.ok("логотип виден на экране входа",
               "/clinic-logo" in anon.get("/admin/login").body, "нет на входе")
        res.ok("логотип встал в печатный бланк",
               "clogo" in c.get("/admin/casa").body, "нет в отчёте кассы")

        # главная проверка загрузки: имя файла ничего не значит
        r = c.post_file("/api/settings/theme/logo", "file", "logo.png", EXE)
        res.check("исполняемый файл под видом PNG отвергнут", r.msg, "bad_logo")
        r = c.post_file("/api/settings/theme/logo", "file", "logo.png", SVG)
        res.check("SVG под видом PNG отвергнут", r.msg, "bad_logo")
        r = c.post_file("/api/settings/theme/logo", "file", "big.png",
                        PNG + b"\x00" * (3 * 1024 * 1024))
        res.check("слишком большой файл отвергнут", r.msg, "bad_logo")
        res.check("после отказов прежний логотип цел",
                  anon.get("/clinic-logo").raw, PNG)

        # смена цвета не имеет права уронить логотип: тема пишется секцией
        # целиком, и забытое поле стёрло бы картинку
        c.post_json("/api/settings/theme", {"style": "elegant", "primary": "#EA580C",
                                            "custom": ""})
        res.ok("логотип пережил смену цвета",
               anon.get("/clinic-logo").status == 200 and
               _theme_of(s.clinic).get("logo") == "clinic-logo.png",
               f"в профиле {_theme_of(s.clinic)}")

        # логотип в шапке журнала выключен по умолчанию: существующая клиника не должна
        # проснуться с новой шапкой; галочка рисуется только при живом логотипе
        def topbar_logo() -> str:
            return shell_model(c.get("/admin").body)["clinic"]["logo_topbar"]

        res.ok("по умолчанию шапка без логотипа", topbar_logo() == "",
               "логотип встал в шапку без галочки")
        # галочку рисует React при живом логотипе — ему нужен адрес логотипа
        res.ok("экрану вида приезжает живой логотип (условие галочки)",
               json.loads(c.get("/api/settings/theme").body)["data"]["logo"] is not None,
               "логотипа в данных экрана нет")
        r = c.post_json("/api/settings/theme", {"style": "elegant", "primary": "#EA580C",
                                                "custom": "", "logo_topbar": True})
        res.check("галочка сохраняется", r.msg, "ok_theme")
        res.ok("логотип встал в шапку журнала",
               topbar_logo().startswith("/clinic-logo"), "в шапке пусто")

        r = c.post_file("/api/settings/theme/logo", "file", "logo.jpg", JPG)
        res.check("JPEG принимается", r.msg, "ok_logo")
        res.check("тип отдачи сменился вместе с файлом",
                  anon.get("/clinic-logo").header("Content-Type"), "image/jpeg")
        # тот же класс, что «смена цвета роняла логотип»: маршрут логотипа
        # пишет секцию темы целиком, и забытая галочка снималась бы молча
        res.ok("галочка пережила замену файла логотипа",
               topbar_logo().startswith("/clinic-logo"),
               "замена файла молча сняла логотип с шапки")
        c.post_json("/api/settings/theme", {"style": "elegant", "primary": "#EA580C",
                                            "custom": ""})
        res.ok("снятая галочка убирает логотип из шапки", topbar_logo() == "",
               "логотип остался в шапке без галочки")
        c.post_json("/api/settings/theme", {"style": "elegant", "primary": "#EA580C",
                                            "custom": "", "logo_topbar": True})
        res.ok("прежний PNG не остался мусором на диске",
               not (s.dir / "clinic-logo.png").exists(),
               "старый файл лежит рядом и не используется")

        r = c.post_json("/api/settings/theme/logo/delete", {})
        res.check("логотип удаляется", r.msg, "no_logo")
        res.check("после удаления адрес пустой", anon.get("/clinic-logo").status, 404)
        res.ok("удалённый логотип исчез и из шапки при живой галочке", topbar_logo() == "",
               "шапка ссылается на пропавший файл")
        res.ok("после удаления цвет и стиль на месте",
               _theme_of(s.clinic)["primary"] == "#EA580C"
               and _theme_of(s.clinic)["style"] == "elegant",
               f"в профиле {_theme_of(s.clinic)}")

        res.ok("без входа логотип не подменить",
               anon.post_file("/api/settings/theme/logo", "file", "x.png",
                              PNG).status == 401, "подменился")


def suite_odo_button(res: Result) -> None:
    """Кнопка одонтограммы на карточке: on | hover | off в профиле, документе и ответе экрана; прежнее да/нет читается."""
    with Server() as s:
        c = Client(s.url).login()

        def odo_attr() -> str:
            m = re.search(r'<html[^>]* data-odo="([a-z]*)"', c.get("/admin").body)
            return m.group(1) if m else "нет атрибута"

        def screen():
            return json.loads(c.get("/api/settings/theme").body)["data"]

        # апгрейд ≠ чистая установка: профиль из версии до настройки поля не несёт
        res.check("в профиле поля нет (засев проверки честный)", "odo_btn" in _theme_of(s.clinic), False)
        res.check("без поля — при наведении: документ", odo_attr(), "hover")
        res.check("без поля — при наведении: экран вида", screen()["odo_btn"], "hover")
        res.check("экран вида получает три варианта по порядку, с подписью и подсказкой",
                  [(o["key"], o["label"], bool(o["hint"])) for o in screen()["odo_modes"]],
                  [("on", "Mereu", True), ("hover", "La trecerea mouse-ului", True), ("off", "Ascuns", True)])

        base = {"style": "calm", "primary": "#7C3AED", "custom": ""}
        for sent, kept in (("on", "on"), ("hover", "hover"), ("off", "off"), (True, "hover"), (False, "off")):
            r = c.post_json("/api/settings/theme", {**base, "card": "time", "menu": "neutral", "odo_btn": sent})
            res.check(f"сохранено {sent!r}: ответ, профиль, документ",
                      (r.msg, json.loads(r.body)["data"]["odo_btn"], _theme_of(s.clinic).get("odo_btn"), odo_attr()),
                      ("ok_theme", kept, kept, kept))

        c.post_json("/api/settings/theme", base)
        res.check("без поля в теле прежний выбор цел", _theme_of(s.clinic).get("odo_btn"), "off")
        for alien in ("nu", "", 1, 0, ["on"], {"on": 1}):
            r = c.post_json("/api/settings/theme", {**base, "odo_btn": alien})
            res.check(f"чужое значение {alien!r} — отказ с полем", (r.msg, json.loads(r.body).get("field")),
                      ("bad_set", "odo_btn"))
        res.check("после отказа выбор цел", _theme_of(s.clinic).get("odo_btn"), "off")

        # маршрут логотипа пишет секцию темы целиком: забытое поле молча сбросило бы выбор
        for mode in ("off", "on"):
            c.post_json("/api/settings/theme", {**base, "odo_btn": mode})
            r = c.post_file("/api/settings/theme/logo", "file", "logo.png", PNG)
            th = _theme_of(s.clinic)
            res.check(f"замена логотипа не трогает выбор «{mode}», меню и вид карточки",
                      (r.msg, th.get("odo_btn"), th.get("menu"), th.get("card")), ("ok_logo", mode, "neutral", "time"))
            c.post_json("/api/settings/theme/logo/delete", {})
            res.check(f"удаление логотипа не трогает выбор «{mode}»", _theme_of(s.clinic).get("odo_btn"), mode)

    # профиль прошлых версий: галочка лежит да/нет, и после обновления выбор клиники обязан остаться её выбором
    for old, want in ((True, "hover"), (False, "off"), ("чужое", "hover")):
        srv = Server()
        cfg = json.loads(srv.clinic.read_text(encoding="utf-8"))
        cfg["theme"] = {**(cfg.get("theme") or {}), "odo_btn": old}
        srv.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        with srv as s:
            html = Client(s.url).login().get("/admin").body
            res.check(f"профиль с odo_btn={old!r}: документ", f'data-odo="{want}"' in html, True)


def suite_row_cols(res: Result) -> None:
    """Врачей в ряд на сетках: auto | 3–6 в профиле, документе и ответе экрана; число из файла читается."""
    with Server() as s:
        c = Client(s.url).login()

        def cols_attr() -> str:
            m = re.search(r'<html[^>]* data-cols="([a-z0-9]*)"', c.get("/admin").body)
            return m.group(1) if m else "нет атрибута"

        def screen():
            return json.loads(c.get("/api/settings/theme").body)["data"]

        res.check("в профиле поля нет (засев проверки честный)", "cols" in _theme_of(s.clinic), False)
        res.check("без поля — по ширине экрана: документ и экран вида", (cols_attr(), screen()["cols"]), ("auto", "auto"))
        res.check("экран вида получает выбор по порядку, с подписью",
                  [(o["key"], o["label"]) for o in screen()["cols_modes"]],
                  [("auto", "Automat"), ("3", "3"), ("4", "4"), ("5", "5"), ("6", "6")])

        base = {"style": "calm", "primary": "#7C3AED", "custom": "", "card": "time", "odo_btn": "off"}
        for sent, kept in (("3", "3"), ("6", "6"), (4, "4"), ("auto", "auto"), ("5", "5")):
            r = c.post_json("/api/settings/theme", {**base, "cols": sent})
            res.check(f"сохранено {sent!r}: ответ, профиль, документ",
                      (r.msg, json.loads(r.body)["data"]["cols"], _theme_of(s.clinic).get("cols"), cols_attr()),
                      ("ok_theme", kept, kept, kept))

        c.post_json("/api/settings/theme", base)
        res.check("без поля в теле прежний выбор цел", _theme_of(s.clinic).get("cols"), "5")
        for alien in ("2", "7", 7, "", True, ["4"], "Automat"):
            r = c.post_json("/api/settings/theme", {**base, "cols": alien})
            res.check(f"чужое значение {alien!r} — отказ с полем", (r.msg, json.loads(r.body).get("field")),
                      ("bad_set", "cols"))
        res.check("после отказа выбор цел", _theme_of(s.clinic).get("cols"), "5")

        # маршрут логотипа пишет секцию темы целиком: забытое поле молча сбросило бы выбор
        r = c.post_file("/api/settings/theme/logo", "file", "logo.png", PNG)
        res.check("замена логотипа не трогает выбор врачей в ряд", (r.msg, _theme_of(s.clinic).get("cols")), ("ok_logo", "5"))
        c.post_json("/api/settings/theme/logo/delete", {})
        res.check("удаление логотипа не трогает выбор врачей в ряд", _theme_of(s.clinic).get("cols"), "5")

    # профиль, поправленный руками: число вместо строки читается, чужое — по ширине экрана
    for old, want in ((4, "4"), ("6", "6"), (9, "auto"), ("multi", "auto")):
        srv = Server()
        cfg = json.loads(srv.clinic.read_text(encoding="utf-8"))
        cfg["theme"] = {**(cfg.get("theme") or {}), "cols": old}
        srv.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        with srv as s:
            html = Client(s.url).login().get("/admin").body
            res.check(f"профиль с cols={old!r}: документ", f'data-cols="{want}"' in html, True)


def suite_tile_fill(res: Result) -> None:
    """Заливка плитки на сетках: service | status в профиле, документе и ответе экрана; обновление — «по услуге»."""
    with Server() as s:
        c = Client(s.url).login()

        def fill_attr() -> str:
            m = re.search(r'<html[^>]* data-fill="([a-z]*)"', c.get("/admin").body)
            return m.group(1) if m else "нет атрибута"

        def screen():
            return json.loads(c.get("/api/settings/theme").body)["data"]

        res.check("в профиле поля нет (засев проверки честный)", "tile_fill" in _theme_of(s.clinic), False)
        res.check("без поля — по услуге: документ и экран вида", (fill_attr(), screen()["tile_fill"]),
                  ("service", "service"))
        res.check("экран вида получает выбор по порядку, с подписью и пояснением",
                  [(o["key"], o["label"], bool(o["hint"])) for o in screen()["fill_modes"]],
                  [("service", "După serviciu", True), ("status", "După stare", True)])

        base = {"style": "calm", "primary": "#7C3AED", "custom": "", "card": "time", "odo_btn": "off", "cols": "4"}
        for sent in ("status", "service", "status"):
            r = c.post_json("/api/settings/theme", {**base, "tile_fill": sent})
            res.check(f"сохранено {sent!r}: ответ, профиль, документ",
                      (r.msg, json.loads(r.body)["data"]["tile_fill"], _theme_of(s.clinic).get("tile_fill"), fill_attr()),
                      ("ok_theme", sent, sent, sent))

        c.post_json("/api/settings/theme", base)
        res.check("без поля в теле прежний выбор цел", _theme_of(s.clinic).get("tile_fill"), "status")
        r = c.post_json("/api/settings/theme", {**{k: v for k, v in base.items() if k != "cols"}, "tile_fill": "service"})
        res.check("выбор заливки без поля врачей в ряд: тот цел", (r.msg, _theme_of(s.clinic).get("cols")), ("ok_theme", "4"))
        c.post_json("/api/settings/theme", {**base, "tile_fill": "status"})
        for alien in ("", "Status", "După stare", True, ["status"], 1):
            r = c.post_json("/api/settings/theme", {**base, "tile_fill": alien})
            res.check(f"чужое значение {alien!r} — отказ с полем", (r.msg, json.loads(r.body).get("field")),
                      ("bad_set", "tile_fill"))
        res.check("после отказа выбор цел", _theme_of(s.clinic).get("tile_fill"), "status")

        r = c.post_file("/api/settings/theme/logo", "file", "logo.png", PNG)
        res.check("замена логотипа не трогает заливку", (r.msg, _theme_of(s.clinic).get("tile_fill")), ("ok_logo", "status"))
        c.post_json("/api/settings/theme/logo/delete", {})
        res.check("удаление логотипа не трогает заливку", _theme_of(s.clinic).get("tile_fill"), "status")

    for old, want in (("status", "status"), (True, "service"), ("culoare", "service")):
        srv = Server()
        cfg = json.loads(srv.clinic.read_text(encoding="utf-8"))
        cfg["theme"] = {**(cfg.get("theme") or {}), "tile_fill": old}
        srv.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        with srv as s:
            html = Client(s.url).login().get("/admin").body
            res.check(f"профиль с tile_fill={old!r}: документ", f'data-fill="{want}"' in html, True)


_STAGES = r"""
import json, sys
sys.path.insert(0, r"{bot}")
from app.core.labels import CALL_LABEL, FILL_OF_VIEW, STATUS_LABEL, status_view
views = {{status_view(s, c)[0] for s in STATUS_LABEL for c in ("", *CALL_LABEL)}}
print("@@" + json.dumps({{"views": sorted(views), "stages": FILL_OF_VIEW}}))
"""


def suite_tile_stage(res: Result) -> None:
    """Стадия плитки «După stare»: ключ блока канвы и строки дня — по слову статуса и звонку; легенда — словами сервера."""
    from datetime import timedelta

    from harness import add_appt, appt_id, clinic_today, day_model, panel_live

    p = subprocess.run([str(PYTHON), "-c", _STAGES.format(bot=str(BOT))], capture_output=True, text=True,
                       encoding="utf-8", cwd=str(BOT))
    if "@@" not in p.stdout:
        res.failed.append(("набор стадий не запустился", p.stderr[-1500:]))
        return
    got = json.loads(p.stdout.split("@@", 1)[1])
    res.check("у каждого вида живого визита есть стадия; у отменённого — нет",
              sorted(v for v in got["views"] if v not in got["stages"]), ["cancelled"])
    res.check("«nu răspunde» и «nu poate veni» — одна стадия «требует звонка»",
              (got["stages"]["noanswer"], got["stages"]["cant"]), ("pb", "pb"))

    day = clinic_today() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    day = day.isoformat()
    # имя, врач, час, шаги статуса по рёбрам матрицы, отметка звонка стойкой, ожидаемая стадия
    plan = [("Stadiu Nesunat", "d2", "10:00", (), "", "nec"),
            ("Stadiu Nuraspunde", "d2", "11:00", (), "noanswer", "pb"),
            ("Stadiu Confirmat", "d2", "12:00", (), "ok", "conf"),
            ("Stadiu Venit", "d2", "13:00", ("waiting",), "", "ven"),
            ("Stadiu Cabinet", "d3", "10:00", ("waiting", "arrived"), "", "cab"),
            ("Stadiu Final", "d3", "11:00", ("waiting", "arrived", "done"), "", "fin"),
            ("Stadiu Absent", "d3", "12:00", ("noshow",), "", "nu"),
            ("Stadiu Anulat", "d3", "13:00", ("cancelled",), "", "")]
    with Server() as s:
        c = Client(s.url).login()
        for i, (name, dk, hh, steps, call, _) in enumerate(plan):
            r = add_appt(c, day, hh, name, f"06970{i:04d}", doctor=dk)
            if not res.check(f"якорь: «{name}» записан", r.msg, "ok"):
                return
            aid = appt_id(c, day, name)
            for to in steps:
                res.check(f"«{name}» → {to}", c.post_json(f"/api/schedule/appointments/{aid}/status", {"to": to}).status, 200)
            if call:
                c.post_json(f"/api/schedule/desk/call/{aid}?screen=panel", {"result": call})

        m = day_model(c, day)
        res.check("якорь: отменённая есть в списке дня",
                  any(r["name"] == "Stadiu Anulat" and r["status"] == "cancelled" for r in m["list"]), True)
        blocks = {b["name"]: b.get("fill") for col in m["canvas"]["columns"] for b in col["blocks"] if b["kind"] == "appt"}
        res.check("блок канвы «Programări» — та же стадия; отменённой на канве нет",
                  {n: blocks.get(n) for n, *_ in plan}, {n: (want or None) for n, *_, want in plan})
        live = panel_live(c, day)["canvas"]
        res.check("канва живой главной того же дня — те же стадии и та же легенда",
                  ({b["name"]: b.get("fill") for col in live["columns"] for b in col["blocks"] if b["kind"] == "appt"},
                   live.get("fill")), (blocks, m["canvas"].get("fill")))
        res.check("легенда — семь стадий по порядку, слова — из словаря статусов и звонка",
                  [(f["key"], f["label"]) for f in m["canvas"].get("fill") or []],
                  [("nec", "programată"), ("pb", "nu răspunde / nu poate veni"), ("conf", "confirmată"),
                   ("ven", "a venit"), ("cab", "în cabinet"), ("fin", "finalizată"), ("nu", "nu a venit")])
