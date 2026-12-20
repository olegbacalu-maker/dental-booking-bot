"""Фирменный вид клиники — секция `theme` профиля `clinic.json` (профиль, не данные пациентов)."""
from __future__ import annotations

import functools
import pathlib
import re

from .. import engine as eng

# Фирменный зелёный DentPilot. Он же значение по умолчанию: клиника, которая
# ничего не выбирала, обязана выглядеть ровно как до появления этого модуля.
DEFAULT_PRIMARY = "#0E9F8A"
# его получает и существующая установка без выбора; база :root panel.css — по-прежнему `modern`
DEFAULT_STYLE = "clar"

# Готовые цвета для экрана настроек. Ровно шесть плюс «свой»: длинная палитра
# заставляет ВЫБИРАТЬ, короткая — УЗНАВАТЬ себя.
PRESETS = [
    ("#0E9F8A", "Verde DentPilot"),
    ("#2563EB", "Albastru"),
    ("#7C3AED", "Violet"),
    ("#0891B2", "Cyan"),
    ("#EA580C", "Portocaliu"),
    ("#E11D48", "Coral"),
]

# `modern` = :root panel.css ключ в ключ, ключи у всех стилей одни: предпросмотр кладёт их
# инлайном на <html>, и ключ, которого нет у соседа, пережил бы переключение назад (test_theme)
_MODERN: dict[str, str] = {
    "--bg": "#F6FBF8", "--line": "#E7EDF5", "--line2": "#F1F6FA",
    "--text": "#162033", "--text2": "#535E6D", "--text3": "#627083",
    "--r-card": "18px", "--r-block": "14px", "--r-ctl": "12px", "--r-chip": "10px",
    "--r-s": "8px", "--r-xs": "6px", "--r-tab": "999px",
    "--sh": "0 1px 2px rgba(15,23,42,.05),0 6px 18px rgba(15,23,42,.05)",
    "--sh2": "0 2px 4px rgba(15,23,42,.05),0 10px 26px rgba(15,23,42,.07)",
    "--sh3": "0 3px 6px rgba(15,23,42,.06),0 18px 40px rgba(15,23,42,.10)",
    "--sh-t": "0 1px 2px rgba(15,23,42,.10),0 8px 20px var(--teal-glow)",
    "--sh-hover": "0 4px 12px var(--teal-ring)",
    # высота под мышью; под пальцем panel.css возвращает 44px с !important — строка темы стоит после таблицы
    "--h-ctl": "44px", "--h-ctl-s": "36px", "--h-ctl-m": "40px",
    "--h-nav": "44px", "--h-top": "72px",
    "--top-bg": "var(--panel)", "--field": "#FBFDFE", "--field-line-b": "var(--line)",
    "--layer-bg": "transparent",
    "--fs-h1": "32px", "--fw-h1": "700", "--ls-h1": "-.02em", "--h1-mark": "block",
    "--h1-fg": "var(--teal-d)", "--fs-h2": "18px",
    "--ring": "0 0 0 3px var(--teal-ring)", "--focus-line": "var(--teal)",
    "--focus-line-b": "var(--teal)",
    "--lift": "-1px", "--lift-card": "-2px", "--lift-tile": "-3px",
    # карточка повестки поднимается при любом стиле: плоские (fluent, clar) гасят --lift*,
    # а этот ключ не трогают намеренно
    "--lift-agenda": "-2px",
    "--nav-mark": "0px", "--nav-fw": "500", "--nav-fw-on": "600",
    "--sec-fs": "10.5px", "--sec-ls": ".08em", "--sec-tt": "uppercase",
    "--dur-fast": ".15s", "--dur": ".2s", "--dur-slow": ".25s",
    # ---- материал (Sticlă): у сплошных стилей — псевдонимы --bg/--panel/--line без размытия ----
    # --page-bg — фон окна; --bg не трогается: он уходит в <meta theme-color> и в __BG__ входа
    "--page-bg": "var(--bg)",
    # --surface — заливка в потоке, --surface-live — над прокруткой, и размытие только у неё;
    # --surface-sh — тень поверхностей, у которых своей нет (сетка, KPI)
    "--surface": "var(--panel)", "--surface-live": "var(--panel)", "--surface-sh": "none",
    "--glass-edge": "var(--line)", "--glass-blur": "none",
    # шапка журнала полупрозрачна у всех стилей: значения прежних литералов блока «стекло» panel.css
    "--top-live": "rgba(255,255,255,.78)", "--top-blur": "blur(12px) saturate(1.5)",
    "--backdrop": "rgba(15,23,42,.32)", "--backdrop-blur": "blur(4px)",
    "--toast-bg": "var(--text)",
    # зерно: плитка static/img/noise.png поверх фона окна (body::before) с
    # прозрачностью --noise-a; у сплошных стилей плитки нет и прозрачность 0
    "--noise": "none", "--noise-a": "0",
    # доля заливки меню (color-mix с transparent): 100% — как было
    "--side-a": "100%",
    # заливка внутри поверхности (шапка таблицы, колонка часов, вкладка): у сплошных — фон окна,
    # на стекле сплошной --bg лёг бы непрозрачной полосой
    "--fill": "var(--bg)",
}

STYLES: dict[str, dict[str, str]] = {
    "modern": dict(_MODERN),
    "elegant": {
        **_MODERN,
        # суше и строже: почти белый фон, кромка заметнее, углы меньше, тени
        # короче — «премиальность» здесь в сдержанности, а не в добавках
        "--bg": "#FAFBFC", "--line": "#E1E8F0", "--line2": "#F2F5F9",
        "--r-card": "12px", "--r-ctl": "10px",
        "--sh": "0 1px 2px rgba(15,23,42,.06),0 2px 6px rgba(15,23,42,.04)",
        "--sh2": "0 1px 3px rgba(15,23,42,.07),0 6px 14px rgba(15,23,42,.06)",
        "--sh3": "0 2px 5px rgba(15,23,42,.08),0 12px 28px rgba(15,23,42,.09)",
    },
    "calm": {
        **_MODERN,
        # мягче и спокойнее: зелёный подтон фона сильнее, углы крупные, тени
        # размытые и почти без ближнего слоя — меньше «краёв» в поле зрения
        "--bg": "#F2F7F4", "--line": "#E4EEE8", "--line2": "#EEF5F1",
        "--r-card": "22px", "--r-ctl": "14px",
        "--sh": "0 1px 2px rgba(15,23,42,.04),0 8px 24px rgba(15,23,42,.05)",
        "--sh2": "0 2px 4px rgba(15,23,42,.04),0 14px 32px rgba(15,23,42,.06)",
        "--sh3": "0 3px 8px rgba(15,23,42,.05),0 22px 48px rgba(15,23,42,.09)",
    },
    "fluent": {
        **_MODERN,
        # Windows 11 / Fluent 2: серая основа, кромка вместо тени, углы 4/8, контролы 32px под мышью;
        # фирменный цвет не назван — палитра (--teal*) приезжает поверх, как у остальных стилей
        "--bg": "#F3F3F3", "--line": "#E5E5E5", "--line2": "#F0F0F0",
        "--text": "#1F1F1F", "--text2": "#616161", "--text3": "#707070",
        "--r-card": "8px", "--r-block": "8px", "--r-ctl": "4px", "--r-chip": "4px",
        "--r-s": "4px", "--r-xs": "4px", "--r-tab": "4px",
        "--sh": "none",
        "--sh2": "0 0 2px rgba(0,0,0,.12),0 2px 4px rgba(0,0,0,.14)",
        "--sh3": "0 0 2px rgba(0,0,0,.12),0 8px 16px rgba(0,0,0,.14)",
        "--sh-t": "none", "--sh-hover": "none",
        "--h-ctl": "32px", "--h-ctl-s": "28px", "--h-ctl-m": "32px",
        "--h-nav": "36px", "--h-top": "56px",
        "--top-bg": "#F9F9F9", "--field": "#FFFFFF", "--field-line-b": "#8A8A8A",
        "--layer-bg": "#F9F9F9",
        "--fs-h1": "28px", "--fw-h1": "600", "--ls-h1": "0", "--h1-mark": "none",
        "--h1-fg": "var(--text)", "--fs-h2": "20px",
        "--ring": "inset 0 -1px 0 var(--teal-d)", "--focus-line": "var(--line)",
        "--focus-line-b": "var(--teal-d)",
        "--lift": "0px", "--lift-card": "0px", "--lift-tile": "0px",
        "--nav-mark": "3px", "--nav-fw": "400", "--nav-fw-on": "600",
        "--sec-fs": "12px", "--sec-ls": "0", "--sec-tt": "none",
        # Fluent 2: 100/150/200 мс — отклик короче, движения меньше
        "--dur-fast": ".1s", "--dur": ".15s", "--dur-slow": ".2s",
    },
    "clar": {
        **_MODERN,
        # серая основа и белые карточки с кромкой вместо теней, контролы 44px и под мышью; подписи
        # не светлее #5F6D77 — 12px обязана читаться на сером; фирменный цвет приезжает поверх
        "--bg": "#F4F6F8", "--line": "#DDE3E8", "--line2": "#EEF1F3",
        "--text": "#17242C", "--text2": "#4A5A64", "--text3": "#5F6D77",
        "--r-card": "14px", "--r-block": "9px", "--r-ctl": "9px", "--r-chip": "6px",
        "--r-s": "6px", "--r-xs": "6px", "--r-tab": "9px",
        "--sh": "none",
        "--sh2": "0 1px 2px rgba(23,36,44,.08)",
        "--sh3": "0 8px 24px rgba(23,36,44,.18)",
        "--sh-t": "none", "--sh-hover": "none",
        "--h-ctl": "44px", "--h-ctl-s": "36px", "--h-ctl-m": "44px",
        "--h-nav": "44px", "--h-top": "72px",
        "--top-bg": "var(--panel)", "--field": "#FFFFFF", "--field-line-b": "#7D8C96",
        "--layer-bg": "transparent",
        "--fs-h1": "28px", "--fw-h1": "700", "--ls-h1": "-.01em", "--h1-mark": "none",
        "--h1-fg": "var(--text)", "--fs-h2": "18px",
        # фокус — кольцо 2px фирменным цветом с белым зазором; у полей та же кромка
        "--ring": "0 0 0 2px var(--panel),0 0 0 4px var(--teal)",
        "--focus-line": "var(--teal)", "--focus-line-b": "var(--teal)",
        "--lift": "0px", "--lift-card": "0px", "--lift-tile": "0px",
        "--nav-mark": "0px", "--nav-fw": "400", "--nav-fw-on": "600",
        "--sec-fs": "12px", "--sec-ls": "0", "--sec-tt": "none",
        "--dur-fast": ".15s", "--dur": ".2s", "--dur-slow": ".25s",
    },
}

# Sticlă — матовое стекло поверх Clar: карточки без размытия (за ними ровный фон), размытие только
# над прокруткой; --text3 = --on-glass, palette() считает его против худшего фона (theme-glass.md)
_GLASS_TINT = "color-mix(in srgb, var(--teal) 7%, transparent)"
STYLES["sticla"] = {
    **STYLES["clar"],
    # сплошной средний тон фона — для <meta theme-color> и страниц входа
    "--bg": "#E8F0F2",
    "--page-bg": (
        "radial-gradient(1100px 640px at 10% -10%, color-mix(in srgb, var(--teal) 30%, transparent), transparent 70%),"
        "radial-gradient(900px 560px at 100% 100%, rgba(255,255,255,.6), transparent 70%),"
        "radial-gradient(760px 480px at 82% 6%, rgba(199,214,240,.5), transparent 70%),"
        "linear-gradient(160deg, #E1F3EE 0%, #EDF5F7 50%, #E7EDF8 100%)"),
    # плотное стекло в потоке: под мелким текстом альфа не ниже ~.80
    "--surface": f"linear-gradient(180deg, rgba(255,255,255,.88), rgba(255,255,255,.78)), {_GLASS_TINT}",
    # над прокруткой размытие даёт плотность само — заливка тоньше
    "--surface-live": f"linear-gradient(180deg, rgba(255,255,255,.80), rgba(255,255,255,.68)), {_GLASS_TINT}",
    "--glass-blur": "blur(20px) saturate(1.6)",
    "--glass-edge": "rgba(255,255,255,.8)",
    # кромка стекла: блик сверху и слева, тень снизу — одна и та же у --sh
    # (поверхности со своей тенью) и у --surface-sh (поверхности без неё)
    "--sh": ("inset 0 1px 0 #fff,inset 1px 0 0 rgba(255,255,255,.75),"
             "inset -1px 0 0 rgba(255,255,255,.35),inset 0 -1px 0 rgba(23,36,44,.08),"
             "0 1px 2px rgba(23,36,44,.06),0 10px 30px rgba(23,36,44,.10)"),
    "--surface-sh": ("inset 0 1px 0 #fff,inset 1px 0 0 rgba(255,255,255,.75),"
                     "inset -1px 0 0 rgba(255,255,255,.35),inset 0 -1px 0 rgba(23,36,44,.08),"
                     "0 1px 2px rgba(23,36,44,.06),0 14px 40px rgba(23,36,44,.12)"),
    "--sh2": "inset 0 1px 0 #fff,0 2px 6px rgba(23,36,44,.10)",
    "--sh3": "inset 0 1px 0 rgba(255,255,255,.9),0 12px 40px rgba(23,36,44,.22)",
    # тонкая заливка шапки — тоньше карточек: под ней едет содержимое, и
    # плотность даёт размытие
    "--top-live": f"linear-gradient(180deg, rgba(255,255,255,.52), rgba(255,255,255,.38)), {_GLASS_TINT}",
    "--top-blur": "blur(24px) saturate(1.6)",
    "--backdrop": "rgba(23,36,44,.22)", "--backdrop-blur": "blur(10px)",
    "--toast-bg": "rgba(23,36,44,.84)",
    "--noise": "url(/static/img/noise.png)", "--noise-a": ".12",
    "--side-a": "58%",
    # кромки внутри стекла — полупрозрачные тёмные, не светло-серые: сплошной
    # #DDE3E8 на полупрозрачной заливке читался бы светлее фона
    "--line": "rgba(23,36,44,.12)", "--line2": "rgba(23,36,44,.06)",
    "--field": "rgba(255,255,255,.72)",
    "--fill": "rgba(23,36,44,.05)",
    "--text3": "var(--on-glass)",
}

STYLE_LABEL = {
    "modern": ("Modern", "Interfață luminoasă, colțuri rotunjite, umbre moi."),
    "elegant": ("Elegant", "Sobru, contururi fine, colțuri mici."),
    "calm": ("Calm", "Tonuri blânde, forme moi, umbre difuze."),
    "fluent": ("Fluent", "Ca în Windows 11: colțuri mici, linii în loc de umbre, comenzi compacte."),
    "clar": ("Clar", "Carduri rotunjite cu contur fin, fără umbre, comenzi mari — implicit."),
    "sticla": ("Sticlă", "Panouri translucide, fundal colorat discret."),
}

# ---------- меню и шрифт: два выбора рядом со стилем ----------
# вариант меню — набор --side-* и кромки слоя; ключи одни у всех, `brand` = :root (test_theme)
DEFAULT_MENU = "soft"
MENUS: dict[str, dict[str, str]] = {
    "brand": {
        "--side-bg": "var(--teal-d)", "--side-fg": "var(--on-teal-d)",
        "--side-hover": "rgba(255,255,255,.12)", "--side-on": "rgba(255,255,255,.16)",
        "--side-on-fg": "var(--on-teal-d)", "--side-on-sh": "none",
        "--side-line": "rgba(255,255,255,.16)", "--side-off": "rgba(255,255,255,.42)",
        "--side-mark": "var(--on-teal-d)", "--side-ic": "#fff",
        "--side-tile": "rgba(255,255,255,.14)", "--side-tile-fg": "var(--on-teal-d)",
        "--layer-line": "transparent", "--layer-r": "0px",
    },
    "neutral": {
        "--side-bg": "var(--bg)", "--side-fg": "var(--text)",
        "--side-hover": "rgba(0,0,0,.04)", "--side-on": "rgba(0,0,0,.06)",
        "--side-on-fg": "var(--text)", "--side-on-sh": "none",
        "--side-line": "var(--line)", "--side-off": "var(--text3)",
        "--side-mark": "var(--teal)", "--side-ic": "var(--teal)",
        "--side-tile": "var(--teal)", "--side-tile-fg": "var(--on-teal)",
        # слой содержимого отделяется от нейтрального меню кромкой и
        # скруглённым углом — иначе две одинаковые поверхности сливаются
        "--layer-line": "var(--line)", "--layer-r": "8px",
    },
    "soft": {
        "--side-bg": "var(--teal-soft)", "--side-fg": "var(--text2)",
        "--side-hover": "rgba(255,255,255,.6)", "--side-on": "var(--panel)",
        # активный пункт — белая плашка, текст фирменным тёмным (читаем на
        # белом по построению палитры: --teal-d подобран под фон стиля)
        "--side-on-fg": "var(--teal-d)", "--side-on-sh": "var(--sh2)",
        "--side-line": "var(--teal-line)", "--side-off": "var(--text3)",
        "--side-mark": "var(--teal)", "--side-ic": "var(--teal)",
        "--side-tile": "var(--teal)", "--side-tile-fg": "var(--on-teal)",
        "--layer-line": "var(--line)", "--layer-r": "0px",
    },
}
MENU_LABEL = {
    "soft": ("Deschis, în nuanța clinicii", "Fundal deschis colorat ușor; pagina activă — pe alb. Implicit."),
    "brand": ("În culoarea clinicii", "Meniul preia culoarea principală, pe fundal închis."),
    "neutral": ("Neutru", "Fundal deschis, ca în Windows 11; culoarea rămâne la butoane și accente."),
}

# Inter вшит и одинаков везде, Segoe UI на 10 и 11 немного разный; печатные бланки выбора
# не знают и остаются на Inter — документ не зависит от настройки экрана
DEFAULT_FONT = "inter"
FONTS = {
    "inter": "'Inter','Segoe UI Variable Text','Segoe UI',system-ui,Roboto,sans-serif",
    "system": "'Segoe UI Variable Text','Segoe UI',system-ui,sans-serif",
}
FONT_LABEL = {
    "inter": ("Inter (inclus în program)", "Același pe orice calculator, Windows 10 sau 11."),
    "system": ("Segoe UI (fontul Windows)", "Fontul sistemului; pe Windows 10 și 11 arată puțin diferit."),
}

# вид карточки визита — атрибут `<html data-card>`, не переменные: у «времени впереди» другой
# порядок строк (schedule-canvas.md); умолчание «имя впереди» ближе всего к прежнему блоку
DEFAULT_CARD = "name"
CARD_LABEL = {
    "name": ("Numele întâi", "Numele pacientului mare; dedesubt ora, durata și serviciul."),
    "time": ("Ora întâi", "Intervalul orar sus, colorat; dedesubt numele și serviciul."),
}

# кнопка одонтограммы на карточке визита — атрибут `<html data-odo>` с тем же ключом
DEFAULT_ODO = "hover"
ODO_LABEL = {
    "on": ("Mereu", "Butonul se vede pe fiecare programare."),
    "hover": ("La trecerea mouse-ului", "Butonul apare când treceți cu mouse-ul peste programare. Implicit."),
    "off": ("Ascuns", "Butonul nu apare pe programări."),
}


def odo_mode(value: object) -> str | None:
    """Выбор кнопки одонтограммы: ключ `ODO_LABEL`, прежнее да/нет галочки; чужое значение — None."""
    if isinstance(value, bool):
        return DEFAULT_ODO if value else "off"
    return value if isinstance(value, str) and value in ODO_LABEL else None


# врачей в ряд на сетках — атрибут `<html data-cols>`; «auto» — по ширине экрана (`docScroll.rowOf`)
DEFAULT_COLS = "auto"
COLS_LABEL = {"auto": "Automat", "3": "3", "4": "4", "5": "5", "6": "6"}


def cols_mode(value: object) -> str | None:
    """Врачей в ряд: ключ `COLS_LABEL`, число из файла — тем же ключом; чужое значение — None."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    return value if isinstance(value, str) and value in COLS_LABEL else None


# заливка плитки визита на сетках — атрибут `<html data-fill>`; стадию визита кладёт сервер (`visits.fill_fields`)
DEFAULT_FILL = "service"
FILL_LABEL = {
    "service": ("După serviciu", "Culoarea spune ce lucrare e: tratament, chirurgie, igienă. "
                                 "Starea se vede pe programare."),
    "status": ("După stare", "Culoarea spune unde e pacientul: nesunat, confirmat, a venit, în cabinet, "
                             "finalizat. Serviciul rămâne scris pe programare."),
}


def fill_mode(value: object) -> str | None:
    """Заливка плитки: ключ `FILL_LABEL`; чужое значение — None."""
    return value if isinstance(value, str) and value in FILL_LABEL else None


# Тёмный текст интерфейса — тот же --text, что в panel.css. Нужен здесь как
# ЧИСЛО: по нему считается, чем писать на фирменной кнопке.
_TEXT_DARK = (0x16, 0x20, 0x33)
_WHITE = (0xFF, 0xFF, 0xFF)
_BLACK = (0x00, 0x00, 0x00)

_HEX_RE = re.compile(r"#?([0-9a-fA-F]{6})\Z")

# худший фон стекла: пятно фирменного цвета (доля --page-bg) под нижней альфой --top-live;
# числа повторяют рецепт STYLES["sticla"] — меняя там, менять здесь (test_theme)
_GLASS_BASE = (0xE1, 0xF3, 0xEE)
_GLASS_SPOT = 0.30
_GLASS_THIN = 0.38
# подпись Clar (--text3): от неё стекло темнит до читаемости
_GLASS_TEXT3 = (0x5F, 0x6D, 0x77)


# ---------- цвет: разбор, сборка, арифметика ----------

def parse_hex(value) -> tuple[int, int, int] | None:
    """Строка → три числа или `None`: в CSS уходит только `to_hex()` от них — вся защита от подстановки."""
    # мусор (`#fff}body{…`, `url(…)`) отвергается, а не экранируется: экранирование спасает,
    # только где угадан контекст
    if not isinstance(value, str):
        return None
    m = _HEX_RE.match(value.strip())
    if not m:
        return None
    h = m.group(1)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def to_hex(rgb: tuple[int, int, int]) -> str:
    return "#%02X%02X%02X" % rgb


def _linear(c: int) -> float:
    x = c / 255
    return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4


def luminance(rgb: tuple[int, int, int]) -> float:
    r, g, b = (_linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    """Отношение контраста по WCAG: 1 — цвета совпали, 21 — чёрное на белом."""
    la, lb = luminance(a), luminance(b)
    lo, hi = sorted((la, lb))
    return (hi + 0.05) / (lo + 0.05)


def _mix(a: tuple[int, int, int], b: tuple[int, int, int],
         k: float) -> tuple[int, int, int]:
    """`k` — доля второго цвета."""
    return tuple(round(x + (y - x) * k) for x, y in zip(a, b))   # type: ignore[return-value]


# ---------- палитра ----------

# кеш по (цвет, стиль): палитра считается на каждой отрисовке страницы
@functools.lru_cache(maxsize=32)
def palette(primary: str, style: str) -> dict[str, str]:
    """Оттенки из одного фирменного цвета: вычисленные согласованы по определению, спрошенные — нет."""
    rgb = parse_hex(primary) or parse_hex(DEFAULT_PRIMARY)
    assert rgb is not None                      # DEFAULT_PRIMARY разбирается всегда
    # стиль тоже приводится ЗДЕСЬ, а не только у вызывающего: тёмный оттенок
    # подбирается по фону, и незнакомое имя обязано дать палитру, а не KeyError
    bg = parse_hex(STYLES.get(style, STYLES[DEFAULT_STYLE])["--bg"]) or _WHITE

    # тёмный (наведение, ссылки, заголовок) — по контрасту: обязательный шаг вниз, иначе наведение
    # тёмного цвета не отличить от покоя; дальше темнее, пока текст не читается на фоне
    dark = _mix(rgb, _BLACK, 0.22)
    for _ in range(24):
        if contrast(dark, bg) >= 4.5:
            break
        dark = _mix(dark, _BLACK, 0.08)

    soft = _mix(rgb, _WHITE, 0.92)              # подложка активного пункта меню
    line = _mix(rgb, _WHITE, 0.78)              # кромка подложки

    # зелёный по умолчанию — вшитыми оттенками, байт в байт как до темы (расчёт дал бы #0B7C6C);
    # тёмный — только если читаем на фоне стиля: на #F3F3F3 Fluent даёт 4.49, там расчётный
    if to_hex(rgb) == DEFAULT_PRIMARY:
        soft, line = (0xEA, 0xFB, 0xF5), (0xCC, 0xF0, 0xE7)
        if contrast((0x0B, 0x7E, 0x6D), bg) >= 4.5:
            dark = (0x0B, 0x7E, 0x6D)

    r, g, b = rgb

    # текст на --teal (выбранная вкладка, значок): порог 3.0 — защита от нечитаемого светлого выбора;
    # фирменная кнопка — на --teal-d с --on-teal-d
    on = _WHITE if contrast(_WHITE, rgb) >= 3.0 else _TEXT_DARK

    # на тёмном фирменном — отдельно от --on-teal (на --teal-d тот врёт), порог 4.5: мелкий текст;
    # белый по построению проходит всегда, расчёт — сторож на случай смягчения подбора dark
    on_dark = _WHITE if contrast(_WHITE, dark) >= 4.5 else _TEXT_DARK

    # подпись на стекле: тот же цикл, что у --teal-d, против худшего фона — у синей клиники иначе,
    # чем у зелёной; у сплошных стилей ключ есть (один набор палитры), но его не читают
    on_glass = _GLASS_TEXT3
    worst = glass_worst(primary)
    for _ in range(24):
        if contrast(on_glass, worst) >= 4.5:
            break
        on_glass = _mix(on_glass, _BLACK, 0.08)

    return {
        "--teal": to_hex(rgb),
        "--teal-d": to_hex(dark),
        "--teal-soft": to_hex(soft),
        "--teal-line": to_hex(line),
        "--teal-ring": f"rgba({r},{g},{b},.12)",     # кольцо фокуса
        "--teal-glow": f"rgba({r},{g},{b},.26)",     # свечение фирменной кнопки
        "--on-teal": to_hex(on),
        "--on-teal-d": to_hex(on_dark),
        "--on-glass": to_hex(on_glass),
    }


def glass_worst(primary: str) -> tuple[int, int, int]:
    """Самый тёмный фон подписи в Sticlă; считается здесь, а не в тесте: тест сверяет --on-glass с ним."""
    rgb = parse_hex(primary) or parse_hex(DEFAULT_PRIMARY)
    assert rgb is not None
    spot = _mix(_GLASS_BASE, rgb, _GLASS_SPOT)
    return _mix(spot, _WHITE, _GLASS_THIN)


# ---------- что выбрала клиника ----------

def current() -> dict:
    """Тема `clinic.json`, приведённая к допустимым; не запоминается: настройки применяются на лету."""
    raw = eng.CONFIG.get("theme") or {}
    if not isinstance(raw, dict):
        raw = {}
    rgb = parse_hex(raw.get("primary"))
    style = raw.get("style")
    logo = raw.get("logo")
    menu = raw.get("menu")
    font = raw.get("font")
    card = raw.get("card")
    return {
        "primary": to_hex(rgb) if rgb else DEFAULT_PRIMARY,
        "style": style if style in STYLES else DEFAULT_STYLE,
        "menu": menu if menu in MENUS else DEFAULT_MENU,
        "font": font if font in FONTS else DEFAULT_FONT,
        "card": card if isinstance(card, str) and card in CARD_LABEL else DEFAULT_CARD,
        "logo": logo if logo in LOGO_NAMES.values() else None,
        # логотип в шапке журнала (Setări › Aspect); выключен по умолчанию — существующие
        # клиники не должны проснуться с новой шапкой
        "logo_topbar": bool(raw.get("logo_topbar")),
        "odo_btn": odo_mode(raw.get("odo_btn")) or DEFAULT_ODO,
        "cols": cols_mode(raw.get("cols")) or DEFAULT_COLS,
        "tile_fill": fill_mode(raw.get("tile_fill")) or DEFAULT_FILL,
    }


def vars_css() -> str:
    """Строка `:root{…}` для `<style>` после ссылки на panel.css: вшитую таблицу тема не переписывает."""
    th = current()
    values = dict(STYLES[th["style"]])
    values.update(MENUS[th["menu"]])
    values["--font"] = FONTS[th["font"]]
    values.update(palette(th["primary"], th["style"]))
    body = "".join(f"{k}:{v};" for k, v in values.items())
    return ":root{" + body + "}"


def font_stack() -> str:
    """Семейства для страниц со своей вёрсткой: `layout.standalone` подставляет их в __FAMILY__."""
    return FONTS[current()["font"]]


# фирменная кнопка страниц без panel.css — на тёмном оттенке (__ACCENT_D__ + __ON_D__), наведение темнее:
# та же доля чёрного, что --teal-dd
ACCENT_DD = "color-mix(in srgb,{} 84%,#000)"
# серый подписи страниц со своей вёрсткой: их карточки написаны цветами Modern (#162033, #E7EDF5)
GREY = STYLES["modern"]["--text3"]


def paint(css: str) -> str:
    """Цвет клиники в страницу без panel.css и в печатный бланк — одна подстановка на всех: цвет меняется на лету."""
    th = current()
    pal = palette(th["primary"], th["style"])
    return (css.replace("__ACCENT_DD__", ACCENT_DD.format(pal["--teal-d"]))
            .replace("__ACCENT_D__", pal["--teal-d"])
            .replace("__ACCENT__", pal["--teal"])
            .replace("__RING__", pal["--teal-ring"])
            .replace("__ON_D__", pal["--on-teal-d"])
            .replace("__ON__", pal["--on-teal"])
            .replace("__GREY__", GREY)
            .replace("__BG__", STYLES[th["style"]]["--bg"]))


def print_logo(cls: str = "clogo") -> str:
    """Логотип для шапки бланка или пусто; адрес собран logo_url() без ввода человека — вставка как есть."""
    url = logo_url()
    return f"<img class='{cls}' src='{url}' alt=''>" if url else ""


# размер на бумаге — в миллиметрах: пиксели на печати зависят от разрешения драйвера,
# и логотип вылезал бы на треть листа у одного принтера и терялся у другого
PRINT_LOGO_CSS = " .clogo{max-height:16mm;max-width:45mm;object-fit:contain}"

# поле листа сверху и снизу 0 — колонтитулам браузера некуда лечь; отступ тела с `clone` возвращает
# 1 см на каждом листе, боковые поля прежние: строки 043/e не переезжают (theme.md)
PRINT_PAGE_CSS = ("@page{margin:0 10mm}@media print{body{padding-top:10mm;padding-bottom:10mm;"
                  "box-decoration-break:clone;-webkit-box-decoration-break:clone}}")


# ---------- логотип ----------

# Pillow в сборке нет (всё лишнее уедет в exe): формат — по сигнатуре, размер — LOGO_MAX, геометрия — CSS
LOGO_NAMES = {"png": "clinic-logo.png", "jpg": "clinic-logo.jpg"}
LOGO_MAX = 2 * 1024 * 1024
_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"))
_LOGO_MIME = {"png": "image/png", "jpg": "image/jpeg"}


def sniff(data: bytes) -> str | None:
    """Формат по сигнатуре, не по расширению: браузер смотрит в содержимое (`logo.png` с `<svg>` — отказ)."""
    for sig, kind in _SIGNATURES:
        if data.startswith(sig):
            return kind
    return None


def logo_dir() -> pathlib.Path:
    """Папка профиля (рядом с `clinic.json`): переживает обновление, но в архив логотип попадает лишь поимённо."""
    # новый файл здесь, который обязан пережить переезд, — в список архива поимённо (backup._logo_files):
    # обход этой папки увёз бы dental.env под DPAPI этой машины (settings.md)
    return eng.config_path().parent


def logo_path() -> pathlib.Path | None:
    name = current()["logo"]
    if not name:
        return None
    p = logo_dir() / name
    return p if p.exists() else None


def logo_url() -> str | None:
    """Адрес с отпечатком mtime: логотип кешируется надолго, и замена иначе не дошла бы до открытых вкладок."""
    p = logo_path()
    if p is None:
        return None
    try:
        stamp = int(p.stat().st_mtime)
    except OSError:
        return None
    return f"/clinic-logo?v={stamp}"


def logo_mime(name: str) -> str:
    return _LOGO_MIME["jpg" if name.endswith(".jpg") else "png"]


def save_logo(data: bytes) -> str:
    """Записать логотип, вернуть имя файла; `ValueError` — не картинка; файл другого формата удаляется."""
    if len(data) > LOGO_MAX:
        raise ValueError("logo too big")
    kind = sniff(data)
    if kind is None:
        raise ValueError("not an image")
    name = LOGO_NAMES[kind]
    d = logo_dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(d / name)           # атомарно, как и запись профиля
    for other in LOGO_NAMES.values():
        if other != name:
            (d / other).unlink(missing_ok=True)
    return name


def clear_logo() -> None:
    for name in LOGO_NAMES.values():
        (logo_dir() / name).unlink(missing_ok=True)
