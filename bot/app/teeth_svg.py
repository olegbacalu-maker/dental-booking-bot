"""Одонтограмма из параметрических зубов: контуры по классу и челюсти, состояние — слоем, а не 32 картинками."""
from __future__ import annotations

import math

VB_W, VB_H = 44.0, 90.0
CX = VB_W / 2

# Длина корня — ОДИН параметр на всю систему. Контуры описаны в «длинной»
# сетке (шейка 42, кончик 96/100), а _ry() сжимает всё, что ниже шейки, до
# нужной длины: правится один коэффициент, а не тридцать две кривые.
NECK_Y = 42.0
ROOT_END, ROOT_END_CANINE = 82.0, 86.0
_K_ROOT = (ROOT_END - NECK_Y) / (96.0 - NECK_Y)
_K_ROOT_C = (ROOT_END_CANINE - NECK_Y) / (100.0 - NECK_Y)


def _ry(y: float, canine: bool = False) -> float:
    """Коронку не трогаем, корень сжимаем."""
    if y <= NECK_Y:
        return y
    return NECK_Y + (y - NECK_Y) * (_K_ROOT_C if canine else _K_ROOT)

# --- палитра состояний (макет «Odontogram System v1.0») ---
LINE = "#64748B"          # обводка здорового зуба
LINE_SOFT = "#94A3B8"     # внутренние детали (фиссуры, шейка)
# Эмаль тёплая при холодной обводке, переход к шейке — градиентом: две заливки дают резкую полосу.
# id градиента уникален на странице (url(#id) ищет по документу): номер + состояние, совпадут — у одинаковых зубов.
ENAMEL = ("#FFFEFC", "#F8F4EC", "#E4DDCD")   # край → тело → шейка
CROWN_GOLD = ("#FCC64A", "#F5A623", "#DE8B08")
ROOT_FILL = "#F8F5EE"     # корень темнее коронки — это дентин, не эмаль
COLORS = {
    "ok": LINE,
    "carie": "#EF4444",
    "obturatie": "#3B82F6",
    "coroana": "#F59E0B",
    "implant": "#8B5CF6",
    "implant_fc": "#A78BFA",
    "extras": "#64748B",
    "lipsa": "#CBD5E1",
}
FILLS = {          # мягкая заливка под цвет состояния
    "carie": "#FEF2F2",
    "obturatie": "#EFF6FF",
    "coroana": "#FFF7ED",
    "implant": "#F5F3FF",
    "implant_fc": "#F5F3FF",
    "extras": "#E2E8F0",
}
# Заливка МЕТКИ поверхности — тот же цвет смысла, разбавленный до 45%: метка
# размером 5-6 px, и сплошной #EF4444 на ней читается как клякса, а чистый
# контур на таком размере не читается вовсе. Значение цвета не меняется —
# меняется насыщенность, поэтому легенда остаётся верна.
MARK_FILL = {"carie": "#F6A6A3", "obturatie": "#9CBEF6"}

# Цвета отметок — цвета смысла, не темы клиники: «в работе» зелёное, «nerv extras» малиновое (гуттаперча);
# графит сливался с обводкой корня и читался вторым контуром.
MARK_COLORS = {"tratament": "#16A34A", "devital": "#BE185D"}

# --- морфология по FDI ---
_INCISOR_C = {11, 21, 31, 41}
_INCISOR_L = {12, 22, 32, 42}
_CANINE = {13, 23, 33, 43}
_PREMOLAR = {14, 15, 24, 25, 34, 35, 44, 45}

# Молочный прикус — квадранты 5-8, по 5 зубов; позиции 4 и 5 — моляры: премоляров
# в молочном прикусе нет, и «54 как 14» дало бы два бугра вместо трёх.
_MILK_QUADRANTS = (5, 6, 7, 8)


def is_milk(fdi: int) -> bool:
    return fdi // 10 in _MILK_QUADRANTS


def tooth_class(fdi: int) -> str:
    if is_milk(fdi):
        pos = fdi % 10
        if pos == 1:
            return "incisor_c"
        if pos == 2:
            return "incisor_l"
        if pos == 3:
            return "canine"
        return "molar"          # 4 и 5 — молочные моляры
    if fdi in _INCISOR_C:
        return "incisor_c"
    if fdi in _INCISOR_L:
        return "incisor_l"
    if fdi in _CANINE:
        return "canine"
    if fdi in _PREMOLAR:
        return "premolar"
    return "molar"


def is_upper(fdi: int) -> bool:
    """Верхняя дуга: постоянные 1-2 и молочные 5-6. Без молочных квадрантов
    верхний молочный ряд рисовался бы корнями вверх."""
    return fdi // 10 in (1, 2, 5, 6)


def root_count(fdi: int) -> int:
    """Корней: верхние моляры 3, нижние 2, верхний первый премоляр 2, прочие 1."""
    cls = tooth_class(fdi)
    if cls == "molar":
        return 3 if is_upper(fdi) else 2
    if fdi in (14, 24):
        return 2
    return 1


# Канон: все контуры — мезиальной стороной вправо, сторону выбирает одна обёртка (mirrored);
# ветвление по квадранту в геометрии сделало бы половины челюсти разными рисунком, а не зеркалом.
def mesial_right(fdi: int) -> bool:
    """Мезиальная сторона — ближе к средней линии. На экране квадранты 1/4
    (и молочные 5/8) лежат СЛЕВА, значит их середина справа."""
    return fdi // 10 in (1, 4, 5, 8)


def mirrored(fdi: int) -> bool:
    """Нужно ли отразить: у квадрантов 2/3/6/7 мезиальная сторона слева."""
    return not mesial_right(fdi)


def _sx(x: float, k: float) -> float:
    """Сжатие по ширине относительно центра — так один контур даёт и
    центральный резец, и боковой, и третий моляр."""
    return CX + (x - CX) * k


def _p(*pts: float) -> str:
    return " ".join(f"{v:.1f}" for v in pts)


# ---------------------------------------------------------------- коронки

def crown_path(fdi: int) -> str:
    """Замкнутый контур коронки. Низ контура = шейка зуба."""
    cls = tooth_class(fdi)
    k = _width_k(fdi)
    s = lambda x: _sx(x, k)  # noqa: E731

    # Коронка шире у жевательного края и уже у шейки, иначе зуб читается листом;
    # ошибка видна только на кадре — держит test_teeth сравнением крайних точек контура.
    if cls in ("incisor_c", "incisor_l"):
        # Режущий край прямой, но углы РАЗНЫЕ: мезиальный (справа) почти
        # прямой, дистальный заметно скруглён. Это первое, по чему на снимке
        # отличают правый резец от левого, и видно даже на 38 px
        return (f"M {_p(s(15), 46)} C {_p(s(13.4), 33, s(12.4), 20, s(12.8), 13)} "
                f"Q {_p(s(13.4), 7.8, s(18.4), 7.3)} L {_p(s(28.8), 7.2)} "
                f"Q {_p(s(31.5), 7.4, s(31.6), 11.6)} "
                f"C {_p(s(31.8), 19, s(30.8), 33, s(29), 46)} Z")
    if cls == "canine":
        # Вершина смещена мезиально: мезиальный скат короткий и крутой, дистальный пологий —
        # клык с вершиной по центру выглядит заострённым резцом
        return (f"M {_p(s(14.5), 48)} C {_p(s(12.5), 34, s(11.5), 20, s(13.5), 12)} "
                f"Q {_p(s(16.5), 6.2, s(24.5), 4.4)} "
                f"Q {_p(s(29.4), 5.6, s(30.5), 13)} "
                f"C {_p(s(32.5), 21, s(31.5), 34, s(29.5), 48)} Z")
    if cls == "premolar":
        # щёчный бугор (мезиальнее и ВЫШЕ) и язычный, выглядывающий ниже
        return (f"M {_p(s(12.5), 46)} C {_p(s(10.5), 32, s(9.5), 19, s(12), 12)} "
                f"Q {_p(s(15.2), 7.4, s(18.4), 12.4)} "
                f"Q {_p(s(21.6), 16, s(24.6), 11.6)} "
                f"Q {_p(s(28.2), 5.8, s(32), 11)} "
                f"C {_p(s(34.5), 19, s(33.5), 32, s(31.5), 46)} Z")
    # Моляр: три бугра РАЗНОЙ высоты — мезиальный самый высокий, дистальный
    # самый низкий. Ровные бугры читаются короной, а не жевательной поверхностью
    return (f"M {_p(s(9), 44)} C {_p(s(6.5), 29, s(5.5), 16, s(9.2), 11.4)} "
            f"Q {_p(s(12.4), 7.6, s(15.6), 11.8)} Q {_p(s(18.6), 15.4, s(21.6), 14.8)} "
            f"Q {_p(s(24.8), 14.2, s(27.8), 10.2)} Q {_p(s(31), 5.8, s(34.5), 10.2)} "
            f"C {_p(s(38.5), 16, s(37.5), 29, s(35), 44)} Z")


# Ширина — произведение множителей класса, челюсти и позиции; от мезио-дистальных мм (моляр 10,5 = 1; верх 8,5/6,5/7,6,
# низ 5,3/5,9/6,9). _sx жмёт коронку и корень одним k, поэтому шейка корня остаётся внутри шейки коронки.
_K_CLASS = {"incisor_c": 1.38, "incisor_l": 1.09, "canine": 1.14,
            "premolar": 1.0, "molar": 1.0}
_K_LOWER = {"incisor_c": 0.68, "incisor_l": 0.93, "canine": 0.92,
            "premolar": 1.0, "molar": 1.0}
_K_MILK = {1: 0.86, 2: 0.80, 3: 0.85, 4: 0.86, 5: 0.92}


def _width_k(fdi: int) -> float:
    """Коэффициент ширины: боковой резец уже центрального, третий моляр —
    мельче первого, нижние резцы — заметно уже верхних."""
    cls = tooth_class(fdi)
    pos = fdi % 10
    k = _K_CLASS.get(cls, 1.0)
    if not is_upper(fdi):
        k *= _K_LOWER.get(cls, 1.0)
    if is_milk(fdi):
        # молочный всегда мельче своего постоянного преемника — множителем,
        # а не своим набором чисел: иначе нижний молочный резец оказывался
        # ШИРЕ постоянного, потому что про челюсть его таблица не знала
        return k * _K_MILK.get(pos, 0.8)
    if cls == "premolar":
        return k * (0.94 if pos == 4 else 0.90)
    if cls == "molar":
        return k * {6: 1.0, 7: 0.95, 8: 0.88}.get(pos, 1.0)
    return k


# ---------------------------------------------------------------- корни

def root_paths(fdi: int) -> list[str]:
    """Контуры корней. Начинаются ВЫШЕ шейки — коронка накрывает стык."""
    n = root_count(fdi)
    cls = tooth_class(fdi)
    k = _width_k(fdi)
    can = cls == "canine"
    s = lambda x: _sx(x, k)          # noqa: E731
    y = lambda v: _ry(v, can)        # noqa: E731
    tip = 100.0 if can else 96.0

    # Шейка корня уже шейки коронки: корень шире — и стык торчит наружу двумя усами.
    if n == 1:
        neck_l, neck_r = (15, 29) if can else (15.5, 28.5)
        return [f"M {_p(s(neck_l), y(42))} "
                f"C {_p(s(neck_l + 1), y(64), s(neck_l + 4), y(84), s(20), y(tip - 4))} "
                f"Q {_p(s(22), y(tip), s(24), y(tip - 4))} "
                f"C {_p(s(neck_r - 4), y(84), s(neck_r - 1), y(64), s(neck_r), y(42))}"]
    if n == 2:
        # Корни наклонены дистально (влево в каноне): второй после коронки признак зуба на снимке,
        # и ряд перестаёт выглядеть частоколом штырей
        left = (f"M {_p(s(9.5), y(42))} C {_p(s(9.5), y(62), s(9), y(78), s(10.2), y(90))} "
                f"Q {_p(s(12), y(95), s(14), y(90))} "
                f"C {_p(s(16.6), y(76), s(19.5), y(60), s(19.5), y(42))}")
        right = (f"M {_p(s(24.5), y(42))} C {_p(s(24.5), y(60), s(24), y(76), s(25.4), y(90))} "
                 f"Q {_p(s(27.2), y(95), s(29.2), y(90))} "
                 f"C {_p(s(31.6), y(78), s(34.5), y(62), s(34.5), y(42))}")
        if cls == "premolar":       # у премоляра корни ближе друг к другу
            left = (f"M {_p(s(13), y(42))} C {_p(s(13), y(62), s(14), y(80), s(16), y(91))} "
                    f"Q {_p(s(17.8), y(96), s(19.3), y(91))} "
                    f"C {_p(s(20.6), y(76), s(21), y(60), s(21), y(42))}")
            right = (f"M {_p(s(23), y(42))} C {_p(s(23), y(60), s(23.5), y(76), s(24.7), y(91))} "
                     f"Q {_p(s(26.2), y(96), s(28), y(91))} "
                     f"C {_p(s(30), y(80), s(31), y(62), s(31), y(42))}")
        return [left, right]
    # три корня (верхние моляры): два щёчных + один нёбный по центру
    # три корня: два щёчных наклонены дистально, нёбный (средний) ДЛИННЕЕ
    return [
        f"M {_p(s(9.5), y(42))} C {_p(s(9.5), y(60), s(9.2), y(74), s(10.4), y(86))} "
        f"Q {_p(s(12), y(91), s(13.8), y(86))} "
        f"C {_p(s(15.6), y(72), s(18), y(58), s(18), y(42))}",
        f"M {_p(s(18), y(42))} C {_p(s(18), y(62), s(18.4), y(80), s(19.4), y(94))} "
        f"Q {_p(s(21), y(99), s(22.8), y(94))} "
        f"C {_p(s(24.4), y(80), s(26), y(62), s(26), y(42))}",
        f"M {_p(s(26), y(42))} C {_p(s(26), y(58), s(25.9), y(72), s(27.2), y(86))} "
        f"Q {_p(s(28.9), y(91), s(30.6), y(86))} "
        f"C {_p(s(32.6), y(74), s(34.5), y(60), s(34.5), y(42))}",
    ]


# Каналы — рисунок отметки «Nerv extras»: отметка, а не состояние, иначе вытеснила бы пломбу с фиши
# и 043/e; только там, где есть корни, — у импланта, «extras» и «lipsă» она словом в подписи.
def _canal_lines(fdi: int) -> list[str]:
    """Осевые линии корневых каналов — по числу корней, лицевой вид."""
    n = root_count(fdi)
    k = _width_k(fdi)
    can = tooth_class(fdi) == "canine"
    s = lambda x: _sx(x, k)          # noqa: E731
    y = lambda v: _ry(v, can)        # noqa: E731
    tip = 99.0 if can else 96.0
    # Начало — шейка (44): канал из коронки рисовал бы пломбированный зуб там, где пломбы нет.
    if n == 1:
        return [f"M {_p(s(22), 44)} L {_p(s(22), y(tip - 5))}"]
    if n == 2:
        if tooth_class(fdi) == "premolar":
            return [f"M {_p(s(17), 44)} L {_p(s(18), y(tip - 6))}",
                    f"M {_p(s(27), 44)} L {_p(s(26.2), y(tip - 6))}"]
        return [f"M {_p(s(14.5), 44)} L {_p(s(14.5), y(tip - 8))}",
                f"M {_p(s(29.5), 44)} L {_p(s(29.5), y(tip - 8))}"]
    return [f"M {_p(s(13.8), 44)} L {_p(s(14.2), y(tip - 12))}",
            f"M {_p(s(22), 44)} L {_p(s(22), y(tip - 3))}",
            f"M {_p(s(30.2), 44)} L {_p(s(30), y(tip - 12))}"]


def _canal_orifices(fdi: int, cx: float, cy: float, hw: float, hd: float) -> list:
    """Устья каналов в виде сверху — столько, сколько корней; у трёхкорневого
    два щёчных у вестибулярного края (в каноне — верх), нёбный — снизу."""
    n = root_count(fdi)
    if n == 1:
        return [(cx, cy)]
    if n == 2:
        return [(cx - hw * 0.42, cy), (cx + hw * 0.42, cy)]
    return [(cx - hw * 0.4, cy - hd * 0.3), (cx + hw * 0.4, cy - hd * 0.3),
            (cx, cy + hd * 0.35)]


# ---------------------------------------------------------------- детали

def _fissures(fdi: int) -> list[str]:
    """Фиссуры на жевательной поверхности — то, что делает зуб зубом,
    а не силуэтом. У резцов и клыка — одна вертикальная борозда."""
    cls = tooth_class(fdi)
    k = _width_k(fdi)
    s = lambda x: _sx(x, k)  # noqa: E731
    if cls in ("incisor_c", "incisor_l"):
        return [f"M {_p(s(22), 12)} L {_p(s(22), 26)}"]
    if cls == "canine":
        return [f"M {_p(s(22), 9)} L {_p(s(22), 26)}"]
    if cls == "premolar":
        return [f"M {_p(s(13), 15)} Q {_p(s(22), 20, s(31), 15)}"]
    return [f"M {_p(s(9), 16)} Q {_p(s(22), 23, s(35), 16)}",
            f"M {_p(s(22), 20)} L {_p(s(22), 34)}"]


# Насколько метка мезиальной/дистальной поверхности отходит от оси. Числа
# разные по классам не для красоты: у моляра коронка вдвое шире резцовой, и
# одна общая величина либо сбивала бы обе метки в кучу по центру моляра, либо
# вылезала бы за контур резца.
_MARK_DX = {"incisor_c": 5.6, "incisor_l": 5.6, "canine": 6.0,
            "premolar": 7.2, "molar": 10.0}


def _enamel_defs(gid: str, stops: tuple) -> str:
    """Градиент эмали: ось наклонная (вертикальная читается цилиндром), доли рамки коронки — годится любому зубу и дуге."""
    top, mid, low = stops
    return (f"<defs><linearGradient id='{gid}' x1='.25' y1='0' x2='.75' y2='1'>"
            f"<stop offset='0' stop-color='{top}'/>"
            f"<stop offset='.52' stop-color='{mid}'/>"
            f"<stop offset='1' stop-color='{low}'/></linearGradient></defs>")


def _surface_marks(fdi: int, sfmap: dict) -> list[str]:
    """Метка на каждой отмеченной поверхности, на своём месте; L — кольцо: в лицевой проекции её не видно."""
    cls = tooth_class(fdi)
    k = _width_k(fdi)
    dx = _MARK_DX.get(cls, 7.0)
    # мезиальная сторона в каноне ВСЕГДА справа — сторону выбирает зеркало
    # обёртки, здесь ветвления по квадранту быть не должно
    r = 3.1 * k
    # Жевательная метка у боковых зубов глубже: кромка изрезана буграми,
    # и метка на краю вылезала бы из контура пятном рядом с зубом.
    oy = 13.0 if cls in ("incisor_c", "incisor_l", "canine") else 19.0
    pos = {
        "O": (22.0, oy),
        "V": (22.0, 28.0),
        "L": (22.0, 36.0),
        "M": (22.0 + dx, 27.0),
        "D": (22.0 - dx, 27.0),
    }
    out = []
    # Цвет — у самой поверхности, не у зуба: на одном моляре бывают кариес мезиально
    # и пломба окклюзионно
    for letter in SURFACE_ORDER:
        st = sfmap.get(letter)
        if st is None or letter not in pos:
            continue
        col, fill = COLORS.get(st, LINE), MARK_FILL.get(st, LINE)
        x, yy = pos[letter]
        cx = _sx(x, k)
        if letter == "L":
            out.append(f"<circle cx='{cx:.1f}' cy='{yy:.1f}' r='{r:.1f}' "
                       f"fill='none' stroke='{col}' stroke-width='1.6'/>")
        else:
            out.append(f"<circle cx='{cx:.1f}' cy='{yy:.1f}' r='{r:.1f}' "
                       f"fill='{fill}' stroke='{col}' stroke-width='1.3'/>")
    return out


def _implant_screw(fdi: int) -> str:
    """Резьбовой имплант вместо корня: ствол + витки."""
    k = _width_k(fdi)
    s = lambda x: _sx(x, k)  # noqa: E731
    body = (f"M {_p(s(16), 40)} L {_p(s(18.5), _ry(88))} Q {_p(s(22), _ry(95), s(25.5), _ry(88))} "
            f"L {_p(s(28), 40)} Z")
    threads = []
    for i in range(6):
        yy = _ry(46 + i * 8)
        half = 5.8 - i * 0.5
        threads.append(f"M {_p(s(22 - half), yy)} L {_p(s(22 + half), yy + 1.8)}")
    return body, threads


# «Implant fără coroană» — этап до коронки: винт, формирователь (титан, как в 3D) и коронка пунктиром
# цвета состояния — без контура дуга рвалась, серый читался бы «Lipsă»; прежние implant — «с коронкой».
TITAN_FILL = "#E2E8F0"


def _healing_cap(fdi: int, col: str) -> list:
    """Формирователь десны над винтом: короткий цилиндр на уровне шейки и
    шлиц сверху (по нему он и узнаётся рядом с коронкой)."""
    k = _width_k(fdi)
    s = lambda x: _sx(x, k)  # noqa: E731
    x0, x1 = s(16.2), s(27.8)
    return [f"<rect x='{min(x0, x1):.1f}' y='31.5' width='{abs(x1 - x0):.1f}' height='9' rx='2' "
            f"fill='{TITAN_FILL}' stroke='{col}' stroke-width='1.6'/>",
            f"<path d='M {_p(s(20), 31.5)} L {_p(s(20), 34)} L {_p(s(24), 34)} L {_p(s(24), 31.5)}' "
            f"fill='none' stroke='{col}' stroke-width='1.2'/>"]


# ------------------------------------------------------- вид сверху (окклюзионный)
# Все пять поверхностей на своих местах; канон — щёчная сторона вверху, переворачивается НИЖНЯЯ дуга.

VB_O = 44.0
OCC_C = VB_O / 2

# Ширина (мезио-дистальная) — ТА ЖЕ, что в лицевом виде: один зуб не может быть
# разной ширины на двух картинках одной карточки. Отсюда база = размах контура
# коронки, а множитель — общий `_width_k`.
_MD_BASE = {"incisor_c": 19.4, "incisor_l": 19.4, "canine": 21.0,
            "premolar": 25.0, "molar": 33.0}
# Глубина к ширине. Числа — от вестибуло-язычных размеров: верхний резец ШИРЕ,
# чем глубок (0.84), верхний премоляр наоборот (1.27). Без этого весь ряд
# выходит одинаковыми кружками, и вид сверху перестаёт что-либо различать.
_BL_K = {("incisor_c", True): 0.84, ("incisor_c", False): 1.13,
         ("incisor_l", True): 0.96, ("incisor_l", False): 1.10,
         ("canine", True): 1.06, ("canine", False): 1.08,
         ("premolar", True): 1.27, ("premolar", False): 1.07,
         ("molar", True): 1.05, ("molar", False): 0.96}


# Сверху коронке не нужно место под корни, поэтому она занимает рамку плотнее,
# чем в лицевом виде. Это НЕ вторая система ширин: множитель один на все зубы,
# соотношения внутри ряда остаются те же.
OCC_ZOOM = 1.10


def occ_half(fdi: int) -> tuple:
    """Полуширина и полуглубина коронки сверху."""
    cls = tooth_class(fdi)
    hw = _MD_BASE[cls] * _width_k(fdi) * OCC_ZOOM / 2
    return hw, hw * _BL_K[(cls, is_upper(fdi))]


# Объёмный вид, мм: первый моляр 10,5 мм = 36,3 ед. вида сверху; коронка и корни — (верх, низ) по классу,
# корни — средние анатомические ×0.9. Таблиц размеров у клиента нет: он рисует то, что отдал сервер.
MM_PER_UNIT = 10.5 / 36.3
CROWN_H = {"incisor_c": (10.5, 9.0), "incisor_l": (9.0, 9.5), "canine": (10.0, 11.0),
           "premolar": (8.5, 8.0), "molar": (7.5, 7.5)}
ROOT_L = {"incisor_c": (11.7, 11.2), "incisor_l": (11.7, 11.7), "canine": (14.5, 14.0),
          "premolar": (12.5, 12.5), "molar": (11.2, 12.5)}


def tooth_geom(fdi: int) -> dict:
    """Размеры зуба для объёмного вида, мм: мезио-дистальная (`md`) и
    вестибуло-язычная (`bl`) ширина коронки — из вида сверху (`occ_half`, тот же
    источник, что у рисунка), высота коронки (`crown`) и длина корней (`root`) —
    по классу и челюсти, число корней — `root_count`. Молочные — те же формулы
    (они мельче через `_width_k`), коронка и корни ×0.8."""
    cls = tooth_class(fdi)
    up = is_upper(fdi)
    hw, hd = occ_half(fdi)
    k = 0.8 if is_milk(fdi) else 1.0
    return {"md": round(2 * hw * MM_PER_UNIT, 2), "bl": round(2 * hd * MM_PER_UNIT, 2),
            "crown": round(CROWN_H[cls][0 if up else 1] * k, 1),
            "root": round(ROOT_L[cls][0 if up else 1] * k, 1),
            "roots": root_count(fdi), "cls": cls, "upper": up}


def occ_lobes(fdi: int) -> list:
    """Бугры дольками [(x, y, rx, ry)] в каноне: борозды — зазоры между ними на тёмной подложке; число бугров — морфология."""
    cls = tooth_class(fdi)
    hw, hd = occ_half(fdi)
    cx = cy = OCC_C
    if cls == "molar":
        by, ly = cy - hd * 0.44, cy + hd * 0.42
        if is_upper(fdi):
            return [(cx + hw * 0.44, by, hw * 0.46, hd * 0.44),
                    (cx - hw * 0.44, by, hw * 0.44, hd * 0.42),
                    (cx + hw * 0.40, ly, hw * 0.48, hd * 0.46),
                    (cx - hw * 0.44, ly, hw * 0.40, hd * 0.40)]
        return [(cx + hw * 0.52, by, hw * 0.38, hd * 0.44),
                (cx, by, hw * 0.36, hd * 0.43),
                (cx - hw * 0.52, by, hw * 0.34, hd * 0.38),
                (cx + hw * 0.40, ly, hw * 0.44, hd * 0.44),
                (cx - hw * 0.42, ly, hw * 0.42, hd * 0.42)]
    if cls == "premolar":
        return [(cx, cy - hd * 0.40, hw * 0.80, hd * 0.46),
                (cx, cy + hd * 0.42, hw * 0.68, hd * 0.42)]
    if cls == "canine":
        return [(cx + hw * 0.14, cy - hd * 0.10, hw * 0.76, hd * 0.66)]
    # резец: режущий валик вдоль щёчного края + язычный бугорок
    return [(cx, cy - hd * 0.42, hw * 0.86, hd * 0.40),
            (cx, cy + hd * 0.36, hw * 0.62, hd * 0.46)]


def occ_outline(fdi: int) -> str:
    """Контур жевательной поверхности: резец — плоский режущий край и округлый
    язычный бугорок, клык — остриё в щёчную сторону, премоляр — овал, моляр —
    скруглённый прямоугольник."""
    cls = tooth_class(fdi)
    hw, hd = occ_half(fdi)
    cx = cy = OCC_C

    if cls in ("incisor_c", "incisor_l"):
        return (f"M {_p(cx - hw, cy - hd * 0.35)} "
                f"Q {_p(cx - hw, cy - hd, cx - hw * 0.62, cy - hd)} "
                f"L {_p(cx + hw * 0.62, cy - hd)} "
                f"Q {_p(cx + hw, cy - hd, cx + hw, cy - hd * 0.35)} "
                f"C {_p(cx + hw, cy + hd * 0.45, cx + hw * 0.55, cy + hd, cx, cy + hd)} "
                f"C {_p(cx - hw * 0.55, cy + hd, cx - hw, cy + hd * 0.45, cx - hw, cy - hd * 0.35)} Z")
    if cls == "canine":
        return (f"M {_p(cx - hw, cy + hd * 0.15)} "
                f"Q {_p(cx - hw * 0.85, cy - hd * 0.65, cx, cy - hd)} "
                f"Q {_p(cx + hw * 0.85, cy - hd * 0.65, cx + hw, cy + hd * 0.15)} "
                f"Q {_p(cx + hw * 0.72, cy + hd, cx, cy + hd)} "
                f"Q {_p(cx - hw * 0.72, cy + hd, cx - hw, cy + hd * 0.15)} Z")
    if cls == "premolar":
        return (f"M {_p(cx - hw, cy)} "
                f"C {_p(cx - hw, cy - hd * 0.72, cx - hw * 0.68, cy - hd, cx, cy - hd)} "
                f"C {_p(cx + hw * 0.68, cy - hd, cx + hw, cy - hd * 0.72, cx + hw, cy)} "
                f"C {_p(cx + hw * 0.92, cy + hd * 0.72, cx + hw * 0.6, cy + hd, cx, cy + hd)} "
                f"C {_p(cx - hw * 0.6, cy + hd, cx - hw * 0.92, cy + hd * 0.72, cx - hw, cy)} Z")
    # Зубчатый край отвергнут по кадру: с бороздой моляр читается раскрытой книгой,
    # а анатомии края на 41 px не видно; бугры показывают дольки (occ_lobes).
    r = min(hw, hd) * 0.36
    return (f"M {_p(cx - hw + r, cy - hd)} L {_p(cx + hw - r, cy - hd)} "
            f"Q {_p(cx + hw, cy - hd, cx + hw, cy - hd + r)} "
            f"L {_p(cx + hw, cy + hd - r)} "
            f"Q {_p(cx + hw, cy + hd, cx + hw - r, cy + hd)} "
            f"L {_p(cx - hw + r, cy + hd)} "
            f"Q {_p(cx - hw, cy + hd, cx - hw, cy + hd - r)} "
            f"L {_p(cx - hw, cy - hd + r)} "
            f"Q {_p(cx - hw, cy - hd, cx - hw + r, cy - hd)} Z")


def _occ_fissures(fdi: int) -> list:
    """Язычный бугорок резца и продольный валик клыка.

    У боковых зубов рельеф рисуют ДОЛЬКИ (occ_lobes) и зазоры между ними;
    у передних долек всего две, и зазор между ними ничего не сказал бы —
    там нужна линия."""
    cls = tooth_class(fdi)
    hw, hd = occ_half(fdi)
    cx = cy = OCC_C
    if cls in ("incisor_c", "incisor_l", "canine"):
        out = [f"M {_p(cx - hw * 0.5, cy + hd * 0.45)} "
               f"Q {_p(cx, cy + hd * 0.12, cx + hw * 0.5, cy + hd * 0.45)}"]
        if cls == "canine":
            out.append(f"M {_p(cx, cy - hd * 0.72)} L {_p(cx, cy + hd * 0.2)}")
        return out
    # Премоляру и моляру веток нет: их борозды — зазоры долек, и функция для них не зовётся;
    # расчёт «на всякий случай» был бы мёртвым кодом, похожим на действующий.
    return []


def occ_zones(fdi: int) -> dict:
    """Пять полей поверхностей с запасом за контур — их режет обтравка, и правка формы зуба не оставит щели у края."""
    hw, hd = occ_half(fdi)
    ow, oh = hw * 0.44, hd * 0.40
    c = OCC_C
    return {"V": (0.0, 0.0, VB_O, c - oh),
            "L": (0.0, c + oh, VB_O, VB_O - (c + oh)),
            "M": (c + ow, c - oh, VB_O - (c + ow), oh * 2),
            "D": (0.0, c - oh, c - ow, oh * 2),
            "O": (c - ow, c - oh, ow * 2, oh * 2)}


def _occ_wrap(fdi: int, state: str, defs: str, body: list, width: int,
              interactive: bool, extra_class: str) -> str:
    inner = "".join(body)
    if mirrored(fdi):          # мезиальная сторона слева
        inner = f"<g transform='translate({VB_O},0) scale(-1,1)'>{inner}</g>"
    if not is_upper(fdi):      # переворачивается НИЖНЯЯ дуга, см. шапку раздела
        inner = f"<g transform='translate(0,{VB_O}) scale(1,-1)'>{inner}</g>"
    cls = (f"tooth-svg tooth-occ tooth-{state}"
           + (" tooth-int" if interactive else "")
           + (f" {extra_class}" if extra_class else ""))
    return (f"<svg class='{cls}' viewBox='0 0 {VB_O:.0f} {VB_O:.0f}' width='{width}' "
            f"height='{width}' fill='none' stroke-linecap='round' "
            f"stroke-linejoin='round' aria-label='{fdi}'><defs>{defs}</defs>{inner}</svg>")


def occlusal_svg(fdi: int, state: str = "ok", *, width: int = 44,
                 interactive: bool = False, extra_class: str = "",
                 surfaces="", marks=(), hit: bool = False) -> str:
    """Готовый <svg> зуба СВЕРХУ. Рамка квадратная: жевательная поверхность
    примерно так же глубока, как широка, и вытянутая рамка лицевого вида тут
    оставила бы половину пустой."""
    state = state if state in STATE_RO else "ok"
    col = COLORS.get(state, LINE)
    gid, cid = f"dpo-{fdi}-{state}", f"dpc-{fdi}-{state}"
    outline = occ_outline(fdi)
    hw, hd = occ_half(fdi)
    cx = cy = OCC_C
    defs = f"<clipPath id='{cid}'><path d='{outline}'/></clipPath>"
    body: list = []
    # До ветки «lipsă»: она уходит своим return, и ореол у отсутствующего зуба
    # молча не нарисовался бы
    mk = mark_list(marks)
    body.extend(_mark_halo(outline, mk))

    if state == "lipsa":
        body.append(f"<path d='{outline}' fill='none' stroke='{COLORS['lipsa']}' "
                    f"stroke-width='1.6' stroke-dasharray='3 3'/>")
        if hit:
            body.append(surface_hits(fdi, occ=True, clip_id=cid))
        return _occ_wrap(fdi, state, defs, body, width, interactive, extra_class)

    # имплантат без коронки сверху — пунктир будущей коронки и формирователь
    # с шестигранником; как и «lipsă», уходит своим return (долек и полей нет)
    if state == "implant_fc":
        body.append(f"<path d='{outline}' fill='none' stroke='{col}' stroke-opacity='.45' "
                    f"stroke-width='1.4' stroke-dasharray='3 3'/>")
        r = min(hw, hd) * 0.5
        body.append(f"<circle cx='{cx:.1f}' cy='{cy:.1f}' r='{r:.1f}' "
                    f"fill='{TITAN_FILL}' stroke='{col}' stroke-width='1.6'/>")
        hx = " L ".join(_p(cx + r * 0.42 * math.cos(math.pi / 3 * i),
                           cy + r * 0.42 * math.sin(math.pi / 3 * i)) for i in range(6))
        body.append(f"<path d='M {hx} Z' fill='none' stroke='{col}' stroke-width='1.3'/>")
        if hit:
            body.append(surface_hits(fdi, occ=True, clip_id=cid))
        return _occ_wrap(fdi, state, defs, body, width, interactive, extra_class)

    if state == "coroana":
        defs += _enamel_defs(gid, CROWN_GOLD)
        fill, line = CROWN_GOLD[2], "#D97706"
    elif state == "extras":
        fill, line = FILLS["extras"], col
    else:
        defs += _enamel_defs(gid, ENAMEL)
        # Подложка — самый тёмный тон, не градиент: она видна в зазорах между дольками
        # и работает бороздой
        fill = ENAMEL[2]
        line = col if state in ("carie", "obturatie", "implant") else LINE
    body.append(f"<path d='{outline}' fill='{fill}'/>")

    # Дольки — сразу после подложки и до цветных полей: нарисованные после, они закрыли бы
    # отметку поверхности, и кариес остался бы виден только в зазорах.
    if state not in ("lipsa", "extras", "implant"):
        lobe = (f"{CROWN_GOLD[0]}" if state == "coroana" else f"url(#{gid})")
        for lx, ly, rx, ry in occ_lobes(fdi):
            body.append(f"<ellipse cx='{lx:.1f}' cy='{ly:.1f}' rx='{rx:.1f}' "
                        f"ry='{ry:.1f}' fill='{lobe}'/>")

    # Ничего не отмечено — бледный оттенок на всю коронку: «не указана» не значит «центральная».
    # Гейт — список SURFACE_STATES, не палитра (третье состояние молча не рисовалось бы); цвет — .get по поверхности.
    if state in SURFACE_STATES:
        sfmap = _as_map(state, surfaces)
        if sfmap:
            zones = occ_zones(fdi)
            cells = "".join(
                f"<rect x='{zones[ln][0]:.1f}' y='{zones[ln][1]:.1f}' "
                f"width='{zones[ln][2]:.1f}' height='{zones[ln][3]:.1f}' "
                f"fill='{MARK_FILL.get(sfmap[ln], LINE)}' fill-opacity='.82'/>"
                for ln in SURFACE_ORDER if ln in sfmap)
            body.append(f"<g clip-path='url(#{cid})'>{cells}</g>")
        else:
            body.append(f"<path d='{outline}' fill='{FILLS[state]}'/>")

    if state == "implant":
        r = min(hw, hd) * 0.72
        body.append(f"<circle cx='{cx:.1f}' cy='{cy:.1f}' r='{r:.1f}' "
                    f"fill='{FILLS['implant']}' stroke='{col}' stroke-width='1.6'/>")
        body.append(f"<circle cx='{cx:.1f}' cy='{cy:.1f}' r='{r * 0.46:.1f}' "
                    f"fill='none' stroke='{col}' stroke-width='1.4'/>")
    elif state != "coroana" and tooth_class(fdi) in ("incisor_c", "incisor_l",
                                                     "canine"):
        # У боковых зубов линий борозд нет — их рисуют зазоры долек; линии поверх долек
        # дали бы штриховку, а не поверхность
        det = col if state in ("carie", "obturatie") else LINE_SOFT
        for f in _occ_fissures(fdi):
            body.append(f"<path d='{f}' fill='none' stroke='{det}' stroke-width='1.2' "
                        f"opacity='.55'/>")

    # «nerv extras» сверху — устья каналов по числу корней: ПОСЛЕ полей
    # поверхностей и борозд (поле закрыло бы их) и только на живом зубе
    if "devital" in mk and state not in ("implant", "extras"):
        for px, py in _canal_orifices(fdi, cx, cy, hw, hd):
            body.append(f"<circle cx='{px:.1f}' cy='{py:.1f}' r='2.4' "
                        f"fill='{MARK_COLORS['devital']}'/>")

    if state == "extras":
        body.append(f"<path d='M {_p(cx - hw * 0.62, cy - hd * 0.62)} "
                    f"L {_p(cx + hw * 0.62, cy + hd * 0.62)} "
                    f"M {_p(cx + hw * 0.62, cy - hd * 0.62)} "
                    f"L {_p(cx - hw * 0.62, cy + hd * 0.62)}' "
                    f"stroke='{col}' stroke-width='3' stroke-linecap='round'/>")

    # Внутреннего канта нет намеренно: сжатая копия контура дала второй контур, и моляр
    # читался раскрытой книгой; глубину даёт градиент, край — одна обводка.
    body.append(f"<path d='{outline}' fill='none' stroke='{line}' stroke-width='1.8'/>")
    # цели поверхностей — поверх всего, внутри той же обёртки (см. surface_hits)
    if hit:
        body.append(surface_hits(fdi, occ=True, clip_id=cid))
    return _occ_wrap(fdi, state, defs, body, width, interactive, extra_class)


# ---------------------------------------------------------------- сборка

# Имена состояний зуба — один словарь на программу (карточка, летопись db.set_tooth); импортов
# проекта в модуле нет, поэтому тянуть его может кто угодно, включая db.
STATE_RO = {
    "ok": "Sănătos", "carie": "Carie", "obturatie": "Obturație",
    "coroana": "Coroană", "implant": "Implant",
    "implant_fc": "Implant fără coroană",
    "extras": "Extras", "lipsa": "Lipsă",
}

# ------------------------------------------------------------- отметки

# Отметка живёт поверх находки: состояние — «что с зубом», отметка — «что с ним делают».
# Набор, а не флаг: в базе список, новая отметка не просит колонки; незнакомое имя отбрасывается.
TOOTH_MARKS = ("tratament", "devital")
MARK_RO = {"tratament": "În tratament", "devital": "Nerv extras"}
# Рисунок отметки — по имени: ореол по контуру (`_mark_halo`) у «в работе»,
# линии каналов (`_canal_lines`) и устья в виде сверху у «nerv extras». Два
# ореола разного цвета на одной коронке были бы неразличимы, а каналы в корне
# — то, как девитальный зуб выглядит на снимке.
_HALO_MARKS = ("tratament",)


def pack_marks(marks) -> str:
    """Набор отметок → строка в каноническом порядке TOOTH_MARKS.

    Строкой по той же причине, что и поверхности (`pack_surfaces`): их единицы,
    читает их всегда сам зуб целиком, и отдельная таблица потребовала бы своей
    миграции и своего каскада удаления пациента ради одной пары."""
    got = set(marks or ())
    return ",".join(m for m in TOOTH_MARKS if m in got)


def mark_list(packed) -> list:
    """Строка (или готовый список) → отметки в каноническом порядке.

    Принимает и то, и другое НАМЕРЕННО: из базы приходит строка, из формы —
    список, а порядок и белый список должны быть одни на оба пути."""
    got = set(packed.split(",") if isinstance(packed, str) else (packed or ()))
    return [m for m in TOOTH_MARKS if m in got]


def _mark_halo(path: str, marks) -> list:
    """Ореол по контуру — рисунок отметки: первым слоем, под зубом, поэтому ничего не закрывает при любом состоянии."""
    out = []
    for m in mark_list(marks):
        if m not in _HALO_MARKS:        # у «nerv extras» свой рисунок — каналы
            continue
        out.append(f"<path d='{path}' fill='none' stroke='{MARK_COLORS[m]}' "
                   f"stroke-width='6' stroke-linejoin='round' opacity='.85'/>")
    return out

# ------------------------------------------------------------- мост (punte)

# Мост — отдельная конструкция поверх зубов (таблица bridges): состояние зуба под ним не меняется.
# Роль — у каждого зуба: опора бывает и в середине (47-43: опоры 47/45/43); незнакомая роль отбрасывается.
BRIDGE_ROLES = ("stalp", "corp")
BRIDGE_RO = {"stalp": "Stâlp", "corp": "Corp de punte"}


def pack_bridge(teeth) -> str:
    """[(fdi, роль)] → «47:stalp,46:corp» — тем порядком, каким пришло
    (нормализует порядок по дуге odontogram.bridge_norm, а не упаковка)."""
    return ",".join(f"{n}:{r}" for n, r in teeth)


def parse_bridge(packed) -> list:
    """Строка базы/формы → [(fdi, роль)]. Мусор отбрасывается по белым
    спискам: роль из BRIDGE_ROLES, номер — целое; принимает и строку, и
    готовый список — по той же причине, что mark_list."""
    if not isinstance(packed, str):
        return [(int(n), r) for n, r in (packed or ())
                if r in BRIDGE_ROLES]
    out = []
    for part in packed.split(","):
        n, _, r = part.partition(":")
        n, r = n.strip(), r.strip()
        if n.isdecimal() and r in BRIDGE_ROLES:
            out.append((int(n), r))
    return out


# -------------------------------------------------- пародонтограмма (perio)

# Шесть точек на зуб — канон пародонтальной карты: три со стороны щеки/губы и
# три со стороны языка/нёба. Порядок ЗАКРЕПЛЁН и одинаков везде: он же порядок
# диктовки вслух («мезио-вестибулярно, вестибулярно, дисто-вестибулярно…»),
# порядок колонок на печатном листе и порядок чисел в базе. Переставить его
# значит молча переписать чужие измерения: в строке «3,2,3,3,2,4» нет имён
# точек, только позиция.
PERIO_SITES = ("MV", "V", "DV", "ML", "L", "DL")
PERIO_SITE_RO = {
    "MV": "mezio-vestibular", "V": "vestibular", "DV": "disto-vestibular",
    "ML": "mezio-lingual", "L": "lingual / palatinal", "DL": "disto-lingual",
}
# Глубже 15 мм кармана не бывает: это опечатка ввода, а не находка.
PERIO_MM_MAX = 15
PERIO_MOB_MAX = 3        # подвижность по Miller: 0–3
PERIO_FURC_MAX = 3       # фуркация по Hamp: 0–3
# Полоса кармана на десне 3D: от perio.DEEP_MM — янтарная, от SEVERE_MM — красная; цвета смысла, не темы.
# Ключи — те же, что у порогов perio.layer: подпись и цвет ищутся по ключу.
PERIO_COLORS = {"deep": "#F59E0B", "severe": "#DC2626"}


def _perio_mm(part: str) -> list:
    """Шесть чисел одной строки измерений, всегда шесть: короткий список молча сдвинул бы значения на соседние точки."""
    out = []
    for chunk in str(part or "").split(","):
        chunk = chunk.strip()
        v = int(chunk) if chunk.isdecimal() else 0
        out.append(v if 0 <= v <= PERIO_MM_MAX else 0)
    return (out + [0] * 6)[:6]


def _perio_flags(part: str) -> str:
    """Кровоточивость шести точек маской «010000». Всё, что не единица, —
    ноль: спрашивать «а вдруг это да» у мусора не надо."""
    s = "".join("1" if ch == "1" else "0" for ch in str(part or "").strip())
    return (s + "0" * 6)[:6]


def _perio_small(value, top: int) -> int:
    v = str(value or "").strip()
    n = int(v) if v.isdecimal() else 0
    return n if 0 <= n <= top else 0


def pack_perio_mm(values) -> str:
    """[3,2,3,3,2,4] → «3,2,3,3,2,4» с обрезкой по диапазону."""
    vals = list(values or [])[:6] + [0] * 6
    return ",".join(str(max(0, min(PERIO_MM_MAX, int(v or 0))))
                    for v in vals[:6])


def parse_perio(packed) -> list:
    """«16:3,2,3,3,2,4/1,0,1,0,0,2/010000/1/0;17:…» → строки зубов; мусор отбрасывается здесь, а не у каждого потребителя."""
    # номер зуба проверяет perio.chart_norm: списки FDI в odontogram, а тот импортирует этот модуль
    out, seen = [], set()
    for part in str(packed or "").split(";"):
        part = part.strip()
        if not part:
            continue
        num, _, rest = part.partition(":")
        num = num.strip()
        if not num.isdecimal() or int(num) in seen:
            continue
        pieces = rest.split("/")
        pieces += [""] * (5 - len(pieces))
        seen.add(int(num))
        out.append({
            "tooth": int(num),
            "pd": _perio_mm(pieces[0]),
            "rec": _perio_mm(pieces[1]),
            "bop": _perio_flags(pieces[2]),
            "mob": _perio_small(pieces[3], PERIO_MOB_MAX),
            "furc": _perio_small(pieces[4], PERIO_FURC_MAX),
        })
    return out


def pack_perio(row: dict) -> str:
    """Одна строка зуба обратно в проволочный вид — тем же порядком точек."""
    return (f"{int(row['tooth'])}:{pack_perio_mm(row.get('pd'))}"
            f"/{pack_perio_mm(row.get('rec'))}"
            f"/{_perio_flags(row.get('bop'))}"
            f"/{_perio_small(row.get('mob'), PERIO_MOB_MAX)}"
            f"/{_perio_small(row.get('furc'), PERIO_FURC_MAX)}")


# ---------------------------------------------------------- поверхности

SURFACE_ORDER = "MODVL"

# Состояния поверхности, а не зуба целиком, в порядке тяжести: из смеси зуб называется первым.
# Новое — дописать сюда, а не заводить «всё, кроме»: такое правило молча ломается на втором исключении.
SURFACE_STATES = ("carie", "obturatie")


def pack_surfaces(sfmap: dict) -> str:
    """{поверхность: состояние} → «M:carie,O:obturatie» в каноническом порядке.

    Строкой, а не таблицей на пять строк: на зуб их максимум пять, читает их
    всегда сам зуб целиком, и отдельная таблица потребовала бы своей миграции,
    своих индексов и своего каскада удаления пациента ради пяти пар."""
    return ",".join(f"{k}:{sfmap[k]}" for k in SURFACE_ORDER
                    if sfmap.get(k) in SURFACE_STATES)


def surface_map(state: str, surfaces: str = "", packed: str = "") -> dict:
    """{поверхность: состояние} зуба; единственное место, где пустая колонка значит «все отмеченные — в состоянии зуба»."""
    if packed:
        out = {}
        for part in packed.split(","):
            k, _, v = part.partition(":")
            if k in SURFACE_ORDER and v in SURFACE_STATES:
                out[k] = v
        if out:
            return out
    if state in SURFACE_STATES:
        return {k: state for k in SURFACE_ORDER if k in (surfaces or "")}
    return {}


def tooth_fields(row) -> dict:
    """Зуб так, как его видит экран: состояние, карта поверхностей, отметки,
    врач, заметка — из строки `teeth` (None — нетронутый зуб). Одна выжимка
    на модель экрана (`odontogram.tooth_info`) и на сверку записи пачкой
    (`db.set_teeth`): «зуб не менялся» обязано значить «экран показал бы его
    так же», а вторая выжимка рядом разошлась бы с моделью молча."""
    if not row:
        return {"state": "ok", "sfst": {}, "mk": [], "doctor": "", "note": ""}
    return {"state": row["state"],
            "sfst": surface_map(row["state"], row["surfaces"] or "", row["surface_states"] or ""),
            "mk": mark_list(row["marks"] or ""),
            "doctor": row["doctor"] or "", "note": row["note"] or ""}


def tooth_state_of(sfmap: dict, fallback: str) -> str:
    """Как зуб называется целиком, когда поверхности разные: по самой тяжёлой.

    Нужно потому, что состояние зуба читают печатная 043/e, выгрузка по 195-му,
    летопись и счётчики — переучивать их на словарь поверхностей значило бы
    развезти одно знание по четырём местам."""
    vals = set(sfmap.values())
    for st in SURFACE_STATES:
        if st in vals:
            return st
    return fallback


def surface_summary(sfmap: dict) -> list:
    """[(состояние, «MO»)] по тяжести — общая основа для летописи, печатной
    формы и выгрузки: три текста об одном, собранные по-разному, разойдутся."""
    out = []
    for st in SURFACE_STATES:
        letters = "".join(k for k in SURFACE_ORDER if sfmap.get(k) == st)
        if letters:
            out.append((st, letters))
    return out


def _as_map(state: str, surfaces) -> dict:
    """Аргумент `surfaces` принимается И строкой, И словарём.

    Строка — прежний вызов «эти поверхности в состоянии зуба», словарь — новый
    «у каждой своё». Две сигнатуры вместо одной завели бы два пути отрисовки, а
    их и так уже два (лицевой и сверху)."""
    if isinstance(surfaces, dict):
        return {k: v for k, v in surfaces.items()
                if k in SURFACE_ORDER and v in SURFACE_STATES}
    return surface_map(state, surfaces or "")


def surface_hits(fdi: int, occ: bool = False, clip_id: str = "") -> str:
    """Невидимые цели поверхностей (`data-s` = M/O/D/V/L) в каноне: их вертит та же обёртка, и клиенту не нужна геометрия."""
    # transparent, а не none: none не ловит указатель; круги крупнее меток — под палец
    out = []
    if occ:
        for letter, (x, y, w, h) in occ_zones(fdi).items():
            out.append(f"<rect x='{x:.1f}' y='{y:.1f}' width='{w:.1f}' height='{h:.1f}' "
                       f"data-s='{letter}' fill='transparent' stroke='none'/>")
        clip = f" clip-path='url(#{clip_id})'" if clip_id else ""
        return f"<g class='sfz'{clip}>{''.join(out)}</g>"
    cls = tooth_class(fdi)
    k = _width_k(fdi)
    dx = _MARK_DX.get(cls, 7.0)
    oy = 13.0 if cls in ("incisor_c", "incisor_l", "canine") else 19.0
    pos = {"O": (22.0, oy), "V": (22.0, 28.0), "L": (22.0, 36.0),
           "M": (22.0 + dx, 27.0), "D": (22.0 - dx, 27.0)}
    r = 5.6 * k
    for letter in SURFACE_ORDER:
        x, yy = pos[letter]
        out.append(f"<circle cx='{_sx(x, k):.1f}' cy='{yy:.1f}' r='{r:.1f}' "
                   f"data-s='{letter}' fill='transparent' stroke='none'/>")
    return f"<g class='sfz'>{''.join(out)}</g>"


def tooth_svg(fdi: int, state: str = "ok", *, width: int = 44,
              interactive: bool = False, extra_class: str = "",
              surfaces="", marks=(), hit: bool = False) -> str:
    """Готовый <svg> одного зуба. Всё рисование — в канонической ориентации,
    верхняя челюсть переворачивается обёрткой. `hit` — дописать цели
    поверхностей (см. surface_hits); только для React-клиента."""
    state = state if state in STATE_RO else "ok"
    col = COLORS.get(state, LINE)
    fill = FILLS.get(state, "#FFFFFF")
    h = int(width * VB_H / VB_W)
    body: list[str] = []

    crown = crown_path(fdi)
    roots = root_paths(fdi)
    gid = f"dpg-{fdi}-{state}"
    defs = ""
    # Ореол — по коронке: у импланта корни заменены винтом, а коронку рисуют все состояния.
    # Первым слоем: корни и коронка закрывают внутреннюю половину ободка, наружу выходит рант.
    mk = mark_list(marks)
    body.extend(_mark_halo(crown, mk))

    if state == "lipsa":
        # «отсутствует» — только призрак контура, пунктиром
        body.append(f"<path d='{crown}' fill='none' stroke='{COLORS['lipsa']}' "
                    f"stroke-width='1.6' stroke-dasharray='3 3'/>")
        for r in roots:
            body.append(f"<path d='{r}' fill='none' stroke='{COLORS['lipsa']}' "
                        f"stroke-width='1.6' stroke-dasharray='3 3'/>")
    elif state == "implant_fc":
        screw, threads = _implant_screw(fdi)
        body.append(f"<path d='{screw}' fill='{fill}' stroke='{col}' stroke-width='1.8'/>")
        for t in threads:
            body.append(f"<path d='{t}' fill='none' stroke='{col}' stroke-width='1.4' "
                        f"opacity='.75'/>")
        body.extend(_healing_cap(fdi, col))
        body.append(f"<path d='{crown}' fill='none' stroke='{col}' stroke-opacity='.45' "
                    f"stroke-width='1.4' stroke-dasharray='3 3'/>")
    elif state == "implant":
        screw, threads = _implant_screw(fdi)
        body.append(f"<path d='{screw}' fill='{fill}' stroke='{col}' stroke-width='1.8'/>")
        for t in threads:
            body.append(f"<path d='{t}' fill='none' stroke='{col}' stroke-width='1.4' "
                        f"opacity='.75'/>")
        defs = _enamel_defs(gid, ENAMEL)
        body.append(f"<path d='{crown}' fill='url(#{gid})' stroke='{col}' "
                    f"stroke-width='1.8'/>")
        for f in _fissures(fdi):
            body.append(f"<path d='{f}' fill='none' stroke='{col}' stroke-width='1.2' opacity='.5'/>")
    else:
        root_col = col if state == "extras" else LINE
        for r in roots:
            body.append(f"<path d='{r}' fill='{fill if state == 'extras' else ROOT_FILL}' "
                        f"stroke='{root_col}' stroke-width='1.8'/>")
        crown_fill, crown_col = f"url(#{gid})", LINE
        defs = _enamel_defs(gid, ENAMEL)
        if state == "coroana":
            crown_col = "#D97706"
            defs = _enamel_defs(gid, CROWN_GOLD)
        elif state == "extras":
            # удалённый зуб — не эмаль, а след от неё: плоская серая заливка
            crown_fill, crown_col, defs = FILLS["extras"], col, ""
        elif state in ("carie", "obturatie"):
            crown_col = col
        body.append(f"<path d='{crown}' fill='{crown_fill}' stroke='{crown_col}' "
                    f"stroke-width='1.8'/>")

        if state != "coroana":
            det = crown_col if state in ("carie", "obturatie") else LINE_SOFT
            for f in _fissures(fdi):
                body.append(f"<path d='{f}' fill='none' stroke='{det}' stroke-width='1.2' "
                            f"opacity='.55'/>")
        # Поверхности отмечены — метки по ним, нет (и в легенде) — пятно по центру коронки.
        # Имя не `marks`: это аргумент с отметками зуба, и затирание прошло бы молча.
        sf_marks = _surface_marks(fdi, _as_map(state, surfaces))
        if sf_marks:
            body.extend(sf_marks)
        elif state == "carie":
            k = _width_k(fdi)
            body.append(f"<path d='M {_p(_sx(18, k), 16)} Q {_p(_sx(22, k), 10, _sx(26, k), 16)} "
                        f"Q {_p(_sx(28, k), 22, _sx(22, k), 25)} "
                        f"Q {_p(_sx(16, k), 22, _sx(18, k), 16)} Z' fill='{col}'/>")
        elif state == "obturatie":
            k = _width_k(fdi)
            body.append(f"<path d='M {_p(_sx(16.5, k), 15)} Q {_p(_sx(22, k), 11, _sx(27.5, k), 15)} "
                        f"Q {_p(_sx(29, k), 21, _sx(22, k), 23.5)} "
                        f"Q {_p(_sx(15, k), 21, _sx(16.5, k), 15)} Z' fill='{col}'/>")
        elif state == "extras":
            # крест «удалён» — по ширине КОНКРЕТНОГО зуба: у молочного бокового
            # резца (k=0.66) фиксированные 12…32 вылезали за коронку.
            # k считается ЗДЕСЬ: соседние ветки заводят его каждая себе, и
            # в этой его не было — страница фиши падала на легенде состояний
            k = _width_k(fdi)
            # крест лежит на КОРОНКЕ (15..43), а не поперёк всего зуба: поверх
            # трёх расходящихся корней он читался клубком линий, а не знаком.
            # Полуширина — от класса: на моляре крест шириной с резец теряется
            hw = _MARK_DX.get(tooth_class(fdi), 7.0) + 1.0
            body.append(f"<path d='M {_p(_sx(22 - hw, k), 15)} L {_p(_sx(22 + hw, k), 43)} "
                        f"M {_p(_sx(22 + hw, k), 15)} L {_p(_sx(22 - hw, k), 43)}' "
                        f"stroke='{col}' stroke-width='3' stroke-linecap='round'/>")

    # «nerv extras» — линии каналов по корням: ПОСЛЕ корней и коронки (корень
    # закрыл бы их) и только там, где корни есть — см. `_canal_lines`
    if "devital" in mk and state not in ("lipsa", "implant", "implant_fc", "extras"):
        for cnl in _canal_lines(fdi):
            body.append(f"<path d='{cnl}' fill='none' stroke='{MARK_COLORS['devital']}' "
                        f"stroke-width='2.2' stroke-linecap='round' opacity='.92'/>")

    # цели поверхностей — ПОСЛЕДНИМИ, поверх рисунка: клик обязан попадать в
    # них, а не в метку под ними; внутри обёртки, чтобы сторона была верной
    if hit:
        body.append(surface_hits(fdi))
    inner = "".join(body)
    if mirrored(fdi):                       # мезиальная сторона слева
        inner = f"<g transform='translate({VB_W},0) scale(-1,1)'>{inner}</g>"
    if is_upper(fdi):                       # верхняя дуга смотрит вниз
        inner = f"<g transform='translate(0,{VB_H}) scale(1,-1)'>{inner}</g>"
    # <defs> вне перевёрнутой группы: определение — не рисунок, место ему у корня тега
    inner = defs + inner

    # состояние уезжает КЛАССОМ: оформление зуба живёт в panel.css (тень,
    # наведение), и без класса CSS не отличит призрак «lipsa» от живого зуба —
    # тень под отсутствующим зубом выглядит как ошибка вёрстки
    cls = (f"tooth-svg tooth-{state}" + (" tooth-int" if interactive else "")
           + (f" {extra_class}" if extra_class else ""))
    return (f"<svg class='{cls}' viewBox='0 0 {VB_W:.0f} {VB_H:.0f}' width='{width}' "
            f"height='{h}' fill='none' stroke-linecap='round' stroke-linejoin='round' "
            f"aria-label='{fdi}'>{inner}</svg>")
