"""Страницы телефона брони: `/app/leaga` (подключение кодом) и `/app/rezervare` («День врача»); только румынский."""
# Разметку строит скрипт: день, час и врач бывают только внутри шифровки, серверу их вписать нечем. Слова — здесь.
from __future__ import annotations

import json

from . import catalog_page, phones, pwa, views

LEAGA, REZERVARE = "/app/leaga", "/app/rezervare"
CSS_PATH = "/app/rezervare.css"
STORE_JS, UI_JS, LEAGA_JS, REZ_JS = "/app/store.js", "/app/rez-ui.js", "/app/leaga.js", "/app/rezervare.js"
MEDIA = {CSS_PATH: "text/css; charset=utf-8",
         **dict.fromkeys((STORE_JS, UI_JS, LEAGA_JS, REZ_JS), "text/javascript; charset=utf-8")}
HEADERS = catalog_page.HEADERS

# ключ — номер строки в списке текстов; `/` в номере — вторая половина той же строки
T = {
    "T1": "Rezervă o oră",
    "T2": "Mai întâi legați telefonul de programul clinicii.",
    "T4": "Rezervările mele",
    "T5": "Azi",
    "T6": "Durata",
    "T7": "Altă durată",
    "T8": "Din 5 în 5 minute, cel mult 240 de minute.",
    "T9": "ore actualizate la {ora}",
    "T10": "actualizate {zi}, {ora}",
    "T11": "se actualizează…",
    "T12": "ocupat",
    "T13": "ocupat până la {ora}",
    "T14": "Cu 5 minute mai devreme",
    "T14/": "Cu 5 minute mai târziu",
    "T17": "Rezervă ora",
    "T18": "Se trimite…",
    "T19": "Alegeți clinica",
    "T20": "Nicio oră liberă de {min} min în această zi. Alegeți o durată mai scurtă, altă zi sau alt medic.",
    "T21": "Prima liberă: {zi}, {ora}",
    "T22": "Nicio oră liberă de {min} min în următoarele 10 zile.",
    "T23": "Zi liberă — clinica este închisă",
    "T24": "Medicul nu lucrează în această zi.",
    "T25": "Orele sunt de {zi}, la {ora}: de atunci calculatorul clinicii nu a mai trimis nimic. Programul verifică ora "
           "înainte să o rezerve.",
    "T26": "Pe telefon nu sunt ore recente ale clinicii. Le trimite programul când calculatorul clinicii este pornit și are "
           "internet.",
    "T30": "Rezervarea",
    "T31": "Trimis — așteaptă calculatorul clinicii",
    "T32": "Ora nu este încă rezervată.",
    "T32/": "Programul o verifică și o rezervă când calculatorul clinicii este pornit și are internet.",
    "T33": "Trimis de pe telefon",
    "T34": "Calculatorul clinicii verifică ora",
    "T35": "Calculatorul clinicii nu răspunde",
    "T35/": "ultima legătură: {zi}, {ora}",
    "T36": "Rezervat în jurnal",
    "T36/": "primiți o notificare",
    "T37/": "răspunsul apare aici",
    "T37a": "Vreți să aflați imediat răspunsul?",
    "T38": "Fără răspuns până {zi}, {ora}, nu se rezervă nimic.",
    "T39": "Rezervat",
    "T40": "Ora este păstrată în jurnalul clinicii, din {ora}.",
    "T41": "Fără pacient deocamdată.",
    "T41/": "Numele îl scrie recepția, în program. Spuneți-i pentru cine este ora.",
    "T42": "Sună la recepție",
    "T43": "Rezervă altă oră",
    "T44": "Se poate anula de pe telefon până când recepția scrie pacientul.",
    "T45": "Ora este ocupată",
    "T46": "{zi}, {interval} la {medic} s-a ocupat între timp.",
    "T46/": "Nu s-a rezervat nimic.",
    "T46//": "Alegeți altă oră.",
    "T47": "Cele mai apropiate ore libere · {min} min",
    "T48": "Rezervă",
    "T49": "„Rezervă” trimite direct ora aleasă, la același medic.",
    "T50": "Nicio altă oră liberă de {min} min la acest medic în următoarele 10 zile. Alegeți alt medic sau sunați la recepție.",
    "T51": "Vezi toată ziua",
    "T52": "Nu s-a rezervat",
    "T53": "Ora aleasă a trecut până a ajuns la program. Alegeți altă oră.",
    "T54": "Ora nu mai este în programul clinicii sau al medicului. Alegeți altă oră.",
    "T55": "Medicul nu primește programări acum. Alegeți alt medic.",
    "T56": "Programul clinicii este în regim de citire. Ora nu s-a rezervat, iar rezervările vechi rămân în jurnal. Vedeți starea "
           "abonamentului în contul clinicii.",
    "T57": "Vezi abonamentul",
    "T59": "Abonamentul permite mai puține telefoane, iar acesta nu mai poate rezerva. Rezervările vechi rămân în jurnal. "
           "Telefoanele se aleg în program: Setări › Telefoane pentru rezervări.",
    "T60": "De pe acest telefon nu se mai pot rezerva ore. Ora nu s-a rezervat, iar rezervările vechi rămân în jurnal. "
           "Întrebați-l pe director.",
    "T61": "Programul clinicii trebuie actualizat. Actualizați DentPilot pe calculatorul clinicii. Nu s-a rezervat nimic.",
    "T61a": "Programul nu acceptă această durată. Alegeți din 5 în 5 minute, cel mult 240 de minute.",
    "T61b": "Aveți deja {n} fără pacient. Rugați recepția să scrie pacienții sau anulați o rezervare.",
    "T61c": "Prea multe încercări. Nu s-a rezervat nimic. Încercați din nou peste câteva minute.",
    "T61d": "Nu s-a putut. Verificați în „Rezervările mele” sau sunați la recepție.",
    "T61e": "Rezervarea de pe iPhone și iPad nu este încă disponibilă. Folosiți un telefon Android sau sunați la recepție.",
    "T62": "Nu a ajuns",
    "T63": "Calculatorul clinicii nu a răspuns la timp. Nu s-a rezervat nimic. Sunați la recepție sau alegeți altă oră.",
    "T64": "Nu s-a trimis",
    "T65": "Telefonul nu are internet. Nu s-a rezervat nimic. Verificați conexiunea și încercați din nou.",
    "T66": "Nu știm dacă a ajuns",
    "T66a": "Programul a preluat rezervarea, dar nu a răspuns. Ora poate fi deja în jurnal. Sunați la recepție.",
    "T67": "Conexiunea s-a întrerupt la trimitere. Apăsați „Încearcă din nou”: ora nu se rezervă de două ori.",
    "T68": "Încearcă din nou",
    "T69": "Serverul DentPilot nu a răspuns — încercați mai târziu",
    "T70": "Telefonul nu mai este legat",
    "T71": "Telefonul a fost scos din program sau legătura a expirat. Rezervările făcute rămân în jurnal. Pentru rezervări noi, "
           "legați-l din nou.",
    "T72": "Legătura s-a pierdut pe acest telefon. Rezervările făcute rămân în jurnal. Legați-l din nou.",
    "T73": "Programul clinicii a fost mutat sau reinstalat. Rezervările făcute rămân în jurnal. Legați telefonul din nou.",
    "T74": "Leagă telefonul",
    "T80": "Anulează rezervarea",
    "T81": "Anulați rezervarea: {zi}, {interval}?",
    "T82": "Nu, păstrează ora",
    "T83": "Anulat",
    "T84": "Programul nu a preluat rezervarea. Nu s-a rezervat nimic.",
    "T85": "Ora este din nou liberă în jurnal.",
    "T86": "Anularea este trimisă și așteaptă calculatorul clinicii.",
    "T86/": "Până atunci ora rămâne ocupată.",
    "T87": "Recepția a scris deja pacientul. Ora rămâne ocupată; programarea se anulează doar la clinică.",
    "T88": "Anularea nu s-a făcut.",
    "T88/": "Ora rămâne ocupată. Sunați la recepție.",
    "T91": "Urmează",
    "T92": "Trecute",
    "T93/wait": "Trimis",
    "T93/refused": "Nerezervat",
    "T93/moved": "Mutat la clinică",
    "T93/freed": "Eliberat la clinică",
    "T93/filled": "Cu pacient",
    "T94": "Nicio rezervare. Aici apar orele rezervate de pe acest telefon.",
    "T95": "Recepția a scris pacientul. Numele se vede doar în program.",
    "T96": "Ora a fost eliberată din program. Pentru detalii, sunați la recepție.",
    "T97": "Recepția a mutat rezervarea. Ora nouă: {zi}, {interval}, {medic}.",
    "L2": "Pe calculatorul clinicii, în DentPilot, deschideți Setări › Telefoane pentru rezervări și apăsați „Adaugă un telefon”. "
          "Scanați codul QR sau scrieți codul aici.",
    "L3": "Codul de pe calculator",
    "L3/": "Continuă",
    "L4": "Codul este greșit, a expirat sau a fost deja folosit. Faceți un cod nou pe calculator.",
    "L5": "Comparați cele șase cifre",
    "L6": "Pe calculatorul clinicii trebuie să apară aceleași cifre.",
    "L7": "Cifrele diferă",
    "L7/": "Da, sunt aceleași",
    "L8": "Cifrele nu se trimit și nu se spun nimănui — doar se compară.",
    "L9": "Renunță",
    "L10": "Confirmați și pe calculator.",
    "L10/": "Telefonul se leagă după ce directorul confirmă aceleași cifre în DentPilot.",
    "L11": "Telefonul este legat.",
    "L11/": "De acum puteți rezerva ore de pe el.",
    "L12": "Telefonul nu a fost legat.",
    "L12/": "Dacă cifrele au fost diferite, spuneți directorului și începeți din nou cu un cod nou.",
    "L13": "Timpul a expirat.",
    "L13/": "Telefonul nu a fost legat. Faceți un cod nou pe calculator.",
    "L14": "Acest browser nu poate păstra legătura cu clinica. Deschideți pagina în Chrome sau Safari, nu din mesagerie.",
    "L25a": "Pe iPhone: puneți întâi DentPilot pe ecranul principal, deschideți-l de acolo și scrieți codul în aplicație.",
    "A7": "Telefon pentru rezervări. De pe el rezervați ore în jurnalul clinicii. Nu aveți nevoie de cont sau parolă.",
    "A8": "Programul este în regim de citire. Ora nu s-a rezervat, iar rezervările vechi rămân în jurnal. Anunțați directorul.",
    "A9": "De pe acest telefon nu se mai pot rezerva ore: abonamentul clinicii s-a schimbat. Rezervările făcute rămân în jurnal. "
          "Întrebați-l pe director.",
    "A9a": "Rezervarea de pe acest telefon nu mai este disponibilă. Rezervările făcute rămân în jurnal. Întrebați-l pe director.",
    "A9b": "Rezervarea de pe telefon este oprită momentan. Rezervările făcute rămân în jurnal.",
    "A10": "Scoate acest telefon",
    "A11": "Scoateți acest telefon? Nu veți mai putea rezerva ore de pe el. Rezervările făcute rămân în jurnal.",
    "P8": "Mai mult",
    "P9a": "Leagă și altă clinică",
    **{k: views.PWA_T[k] for k in ("notif_btn", "notif_on", "notif_stop", "notif_none", "notif_denied_android", "notif_denied_ios",
                                   "notif_iostab")},
    "off_app": views.PWA_T["off_app"][0],
}
_LINES = {
    "back": "<path d='M14.5 5.5L8 12l6.5 6.5'/>",
    "check": "<path d='M5 12.5l4.5 4.5L19 7'/>",
    "refresh": "<path d='M19.5 12a7.5 7.5 0 1 1-2.2-5.3'/><path d='M19.5 4v4h-4'/>",
    **{k: views._ICO[k] for k in ("list", "dots", "clock", "x", "call", "user", "bell")},
}
_SPRITE = ("<svg hidden aria-hidden='true'>" + "".join(f"<symbol id='i-{k}' viewBox='0 0 24 24'>{v}</symbol>" for k, v in _LINES.items())
           + "</svg>")


def _page(title: str, script: str, data: dict[str, str]) -> str:
    esc, url = catalog_page.esc, catalog_page.asset_url
    data = {"t": json.dumps(T, ensure_ascii=False, separators=(",", ":")), "ios": "1" if phones.IOS_REZ else "0",
            "sw": pwa.SW_PATH, "store": url(STORE_JS), "ui": url(UI_JS), "seal": url(catalog_page.SEAL_JS), "leaga": LEAGA, "rez": REZERVARE, **data}
    return ("<!doctype html><html lang='ro'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1,viewport-fit=cover'>"
            f"<title>{esc(title)}</title>{views.PWA_HEAD}<link rel='stylesheet' href='{url(CSS_PATH)}'>"
            f"<script type='module' src='{url(script)}'></script></head>"
            f"<body{''.join(f' data-{k}={chr(39)}{esc(v)}{chr(39)}' for k, v in data.items())}>{_SPRITE}<div id='app'>"
            f"<main class='pg late'><p>{esc(T['L14'])}</p></main></div></body></html>")


def leaga() -> str:
    return _page(T["T74"], LEAGA_JS, {})


def rezervare(cont: bool) -> str:
    """`cont` — на этом телефоне открыт кабинет: в шапке есть куда вернуться."""
    return _page(T["T1"], REZ_JS, {"cont": "/cont" if cont else ""})
