"""Тег Google Ads кабинета: конверсия «регистрация пробного месяца».

Google загружается в кабинете ровно на одной странице — `PATH`, между успешной регистрацией и
кабинетом: на ней нет ни реквизитов, ни нот, ни форм, а чужой скрипт видит всю страницу, на
которой стоит. И только с согласием посетителя: выбор пишет полоса согласия сайта или страницы
регистрации в `CONSENT_COOKIE` на домене dentpilot.md — сайт и кабинет на поддоменах одного
домена, localStorage у них разный. Без «granted» Google не грузится вовсе (как GA на сайте),
поэтому сигналы Consent Mode v2 объявляются уже при загрузке. Ремаркетинга нет:
`ad_personalization` не разрешается.
"""
from __future__ import annotations

import html
import json

from fastapi import Request

TAG = "AW-18609293874"
CONVERSION = TAG + "/dVsACMrCxMQdELKUzalF"
VALUE, CURRENCY = 1.0, "USD"
PATH = "/cont/bun-venit"

CONSENT_COOKIE = "dp_consent"
GRANTED, DENIED = "granted", "denied"
CONSENT_DAYS = 365
# одноразовая кука «только что зарегистрировались»: живёт до страницы PATH, там гасится
CONV_COOKIE = "dp_conv"
CONV_TTL = 600
# исходы регистрации, после которых клиника заведена; повтор по IDNO (код на ящик) — не новая клиника
MSGS = ("registered_issued", "registered_requested")


def granted(request: Request) -> bool:
    return request.cookies.get(CONSENT_COOKIE, "") == GRANTED


def conversion_script(next_url: str) -> str:
    """Загрузка тега и одно событие конверсии, потом — в кабинет. `location.replace`: страницы
    конверсии нет в истории, «назад» в неё не вернёт; без ответа Google (блокировщик) — через 2 с."""
    nxt = json.dumps(next_url)
    return (
        "<script>(function(){"
        f"var next={nxt},gone=false;"
        "function go(){if(gone)return;gone=true;location.replace(next);}"
        "window.dataLayer=window.dataLayer||[];"
        "function gtag(){dataLayer.push(arguments);}"
        "gtag('consent','default',{ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied',"
        "analytics_storage:'denied'});"
        "gtag('consent','update',{ad_storage:'granted',ad_user_data:'granted'});"
        "gtag('js',new Date());"
        f"gtag('config',{json.dumps(TAG)},{{allow_ad_personalization_signals:false}});"
        f"gtag('event','conversion',{{send_to:{json.dumps(CONVERSION)},value:{VALUE},currency:{json.dumps(CURRENCY)},"
        "event_callback:go});"
        "setTimeout(go,2000);"
        "})();</script>"
        f"<script async src='https://www.googletagmanager.com/gtag/js?id={TAG}'></script>")


# Полоса согласия страницы регистрации: тот же выбор и те же слова, что у сайта (analytics.js).
# Только пишет выбор — Google на этой странице не грузится ни при каком ответе.
CONSENT_TEXT = ("Folosim Google Analytics, ca să vedem câți vizitatori are site-ul, și Google Ads, ca să aflăm "
                "ce reclame ne aduc clinici înregistrate. Cookie-urile lor se pun doar cu acordul dvs.")
CONSENT_WORDS = {
    "ro": (CONSENT_TEXT, "Detalii", "Refuz", "Accept"),
    "ru": ("Мы используем Google Analytics, чтобы видеть, сколько посетителей у сайта, и Google Ads, чтобы знать, "
           "какая реклама приводит клиники к регистрации. Их cookie ставятся только с вашего согласия.",
           "Подробнее", "Отказаться", "Принять"),
}


def consent_bar(privacy_url: str, lang: str = "ro") -> str:
    text, more, no, yes = CONSENT_WORDS.get(lang, CONSENT_WORDS["ro"])
    return (
        "<style>"
        ".dp-cc{position:fixed;left:16px;right:16px;bottom:16px;z-index:1000;max-width:520px;box-sizing:border-box;"
        "background:#fff;border:1px solid #E6EDEB;border-radius:14px;box-shadow:0 2px 6px rgba(11,43,38,.06),"
        "0 24px 60px -16px rgba(11,43,38,.28);padding:18px 20px;color:#16232B}"
        ".dp-cc[hidden]{display:none}.dp-cc p{margin:0;font-size:14.5px;line-height:1.55;color:#384850}"
        ".dp-cc a{color:#0B7F70}.dp-cc div{display:flex;gap:10px;margin-top:14px}"
        # отказ не труднее согласия: кнопки одного размера
        ".dp-cc button{flex:1;font:inherit;font-size:15px;font-weight:600;padding:11px 16px;border-radius:10px;"
        "cursor:pointer;border:1px solid #0E9F8A;width:auto}"
        ".dp-cc button[data-v=denied]{background:#fff;color:#0B7F70}"
        ".dp-cc button[data-v=granted]{background:#0E9F8A;color:#fff}"
        "@media print{.dp-cc{display:none}}"
        "</style>"
        "<div class='dp-cc' role='dialog' aria-label='Cookie' hidden>"
        f"<p>{text} <a href='{html.escape(privacy_url)}#cookie' target='_blank' rel='noopener'>{more}</a></p>"
        f"<div><button type='button' data-v='denied'>{no}</button>"
        f"<button type='button' data-v='granted'>{yes}</button></div></div>"
        "<script>(function(){"
        f"var K={json.dumps(CONSENT_COOKIE)};"
        "var m=document.cookie.match(new RegExp('(?:^|;\\\\s*)'+K+'=(granted|denied)'));"
        "if(m)return;"
        "var h=location.hostname,d=/(^|\\.)dentpilot\\.md$/.test(h)?'; domain=dentpilot.md':'';"
        "var box=document.querySelector('.dp-cc');"
        "function wipe(){document.cookie.split(';').forEach(function(c){var n=c.split('=')[0].trim();"
        "if(n.indexOf('_ga')!==0&&n.indexOf('_gcl')!==0)return;"
        "['',h,'.dentpilot.md'].forEach(function(x){document.cookie=n+'=; Max-Age=0; path=/'+(x?'; domain='+x:'');});});}"
        "box.hidden=false;document.body.style.paddingBottom=(box.offsetHeight+32)+'px';"
        "box.addEventListener('click',function(e){var v=e.target.getAttribute&&e.target.getAttribute('data-v');"
        "if(!v)return;"
        f"document.cookie=K+'='+v+'; path=/; max-age={CONSENT_DAYS * 86400}; samesite=lax'+d+"
        "(location.protocol==='https:'?'; secure':'');"
        "if(v==='denied')wipe();box.hidden=true;document.body.style.paddingBottom='';});"
        "})();</script>")
