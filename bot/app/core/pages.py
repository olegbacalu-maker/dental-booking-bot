"""Страницы со своей вёрсткой (открываются и без статики) — `standalone()`; чтение static/ и метка версии."""
from __future__ import annotations

import html
import logging
import re

from .. import brand, paths
from .. import engine as eng
from . import theme


STATIC = paths.resource("static")


_CSS_CACHE: dict[str, str] = {}


def _asset(*parts: str) -> str:
    """Текст файла из static/; из исходников читается каждый раз — правка стилей видна по F5."""
    key = "/".join(parts)
    if paths.is_frozen() and key in _CSS_CACHE:
        return _CSS_CACHE[key]
    text = (STATIC.joinpath(*parts)).read_text(encoding="utf-8")
    _CSS_CACHE[key] = text
    return text


def fonts_css() -> str:
    """Правила @font-face из fonts.css — внутрь `<style>` страницы со своей вёрсткой; пропажа файла вход не роняет."""
    # только правила: пояснения шапки файла — три четверти веса, и заполнитель, помянутый
    # в них, остался бы в странице — проверка на забытую подстановку ослепла бы
    try:
        return re.sub(r"/\*.*?\*/", "", _asset("css", "fonts.css"),
                      flags=re.S).strip()
    except OSError:
        logging.getLogger("layout").error(
            "не читается fonts.css — страница останется на системном шрифте")
        return ""


def _asset_ver(*parts: str) -> str:
    """Метка версии в адресе статики: у сборки — версия программы, из исходников — время правки файла."""
    if paths.is_frozen():
        return eng.APP_VERSION
    try:
        return str(int(STATIC.joinpath(*parts).stat().st_mtime))
    except OSError:
        return eng.APP_VERSION


_PWA_ANCHOR = '<meta charset="utf-8">'


def pwa_head() -> str:
    """Теги «приложения» на телефоне; что они дают на iPhone, Android и в браузере — network.md."""
    name = html.escape(eng.CLINIC_NAME)
    return ('<link rel="manifest" href="/manifest.webmanifest">'
            '<link rel="apple-touch-icon" href="/icon-180.png">'
            '<meta name="apple-mobile-web-app-capable" content="yes">'
            '<meta name="apple-mobile-web-app-status-bar-style" content="default">'
            f'<meta name="apple-mobile-web-app-title" content="{name}">')


_BACKDROP_JOIN = "</style></head><body>"


def _backdrop(tmpl: str, color: str) -> str:
    """Фон заставки цветом клиники за страницей со своей вёрсткой, внизу «DentPilot v…»; разбор — brand.md."""
    if _BACKDROP_JOIN not in tmpl:
        return tmpl
    css = (f"body{{--dp-c:{color};background:{brand.tint(color, .06)}!important}}"
           f"{brand.BACKDROP_CSS}"
           # подпись — внизу документа, под своё место: у окна высотой 768 она ложилась на текст карточки
           "body{position:relative;box-sizing:border-box!important;height:auto!important;min-height:100vh!important;"
           "padding-top:58px!important;padding-bottom:58px!important}"
           "body>:not(.dp-bg){position:relative;z-index:1}"
           ".dp-by{position:absolute!important;left:0;right:0;bottom:18px;display:flex;"
           "justify-content:center;align-items:center;gap:8px;font-size:12.5px;color:#6B7C85}"
           ".dp-by svg{width:30px;height:auto}")
    by = (f'<div class="dp-by">{brand.mark_svg(30, "dpby", flat=True)}'
          f"<span>DentPilot v{eng.APP_VERSION}</span></div>")
    return (tmpl.replace(_BACKDROP_JOIN, css + _BACKDROP_JOIN + brand.backdrop_svg(), 1)
                .replace("</body>", by + "</body>", 1))


def standalone(tmpl: str) -> str:
    """Имя, цвет, логотип и шрифт клиники в страницу со своей вёрсткой — одна точка на все такие экраны."""
    th = theme.current()
    logo = theme.logo_url()
    # цвета — до имени клиники и тегов приложения: заполнитель в имени не истолкуется
    tmpl = theme.paint(tmpl)
    # теги приложения — после объявления кодировки: в них едет имя клиники, а кодировку
    # браузер обязан узнать до первой не-ASCII буквы
    tmpl = tmpl.replace(_PWA_ANCHOR, _PWA_ANCHOR + pwa_head(), 1)
    tmpl = _backdrop(tmpl, theme.palette(th["primary"], th["style"])["--teal"])
    return (tmpl.replace("__CLINIC__", html.escape(eng.CLINIC_NAME))
            .replace("__LOGO__",
                     f"<img class='clogo' src='{logo}' alt=''>" if logo else "")
            # шрифт клиники — те же семейства, что `--font` журнала
            .replace("__FAMILY__", theme.font_stack())
            # последним: текст файла стилей чужой, заполнитель в нём не должен истолковаться
            .replace("__FONTS__", fonts_css()))
