"""Знаки способов оплаты над кнопкой «Plătește cu cardul»: файлы владельцев знаков без правки, со своего сервера."""
from __future__ import annotations

import hashlib
import pathlib

ASSETS = pathlib.Path(__file__).resolve().parent / "assets" / "pay"
PATH = "/pay/semne"
HEIGHT = 24      # меньше гид MIA не разрешает
# ключ адреса → (файл, название, холст, место знака на холсте: x, y, ширина, высота)
MARKS = {
    "maib": ("maib.png", "maib", (156, 44), None),
    "visa": ("visa.png", "Visa", (80, 26), None),
    "mastercard": ("mastercard.png", "Mastercard", (74, 46), None),
    # вокруг знака Google в файле вшито поле: файл высотой ряда показал бы знак вдвое мельче соседей
    "google-pay": ("google-pay.svg", "Google Pay", (1094, 742), (170.7, 170, 752, 400)),
    "apple-pay": ("apple-pay.svg", "Apple Pay", (165.52, 105.97), None),
    "mia": ("mia.svg", "MIA", (1123, 281.15), None),
}
MEDIA = {".png": "image/png", ".svg": "image/svg+xml"}


def data(key: str) -> bytes:
    return (ASSETS / MARKS[key][0]).read_bytes()


_MARK = {key: hashlib.sha256(data(key)).hexdigest()[:10] for key in MARKS}


def _img(key: str) -> str:
    _, name, (w, h), art = MARKS[key]
    x, y, aw, ah = art or (0, 0, w, h)
    k = HEIGHT / ah
    pull = (f";margin:{-y * k:.2f}px {-(w - x - aw) * k:.2f}px {-(h - y - ah) * k:.2f}px {-x * k:.2f}px" if art else "")
    return (f"<img src='{PATH}/{key}?v={_MARK[key]}' alt='{name}' "
            f"style='width:{w * k:.2f}px;height:{h * k:.2f}px{pull}'>")


def row() -> str:
    return f"<p class='pay-ways'>{''.join(_img(key) for key in MARKS)}</p>"
