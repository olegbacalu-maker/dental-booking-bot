"""Печатный «Informare și acord» по закону 195: информирование под подпись, не согласие на обработку."""
from __future__ import annotations

import html
from datetime import datetime
from urllib.parse import quote

from ... import engine as eng
from ...core import app_copy, cereri, sms_loop, theme
from ...core.layout import _ic, dmy

_CSS = """
 *{box-sizing:border-box}
 body{font-family:Georgia,'Times New Roman',serif;max-width:760px;margin:18px auto;
      padding:0 16px;color:#111;line-height:1.5;font-size:13px}
 h1{font-size:17px;text-align:center;margin:6px 0 2px}
 .sub{text-align:center;color:#555;font-size:12px;margin:0 0 14px}
 h2{font-size:13.5px;margin:12px 0 4px}
 .fill{background:#FFF3B0;padding:0 6px;white-space:nowrap}
 ul{margin:4px 0;padding-left:20px}
 li{margin:2px 0}
 .pbox{border:1px solid #999;padding:8px 12px;margin:10px 0;font-size:13px}
 .pbox b{font-size:14px}
 .decl{margin:14px 0 4px;font-size:13px}
 .sign{margin:10px 0 0;display:flex;justify-content:space-between;font-size:13px}
 .cons{border:1px solid #999;padding:8px 12px;margin:12px 0}
 .cons .row{margin:6px 0}
 /* Квадратик согласия рисуется РАМКОЙ, а не знаком U+2610 (08-11). Прежде тут
    стоял U+2610 и просил 'Segoe UI Symbol' — то есть печатный бланк,
    который клиника отдаёт пациенту, зависел от шрифта чужой машины: нет
    шрифта или другая его версия — и квадратик уезжает в размере или
    подменяется. Рамка печатается одинаково всегда. */
 .chk{display:inline-block;width:11px;height:11px;border:1.2px solid #111;
      vertical-align:-1px;margin-right:2px}
 .small{font-size:11px;color:#444}
 .foot{margin-top:14px;font-size:10px;color:#777;text-align:center}
 .noprint{display:flex;gap:10px;justify-content:center;margin:0 0 14px}
 .noprint button{background:__ACCENT_D__;color:__ON_D__;border:none;border-radius:8px;
      padding:9px 20px;font-size:14px;cursor:pointer;font-family:system-ui,sans-serif}
 .noprint button:hover{background:__ACCENT_DD__}
 .noprint a{align-self:center;color:__ACCENT_D__;font-family:system-ui,sans-serif;font-size:14px}
 .clogo{display:block;max-height:16mm;max-width:45mm;object-fit:contain;margin-bottom:2mm}
 .clogo.c{margin:0 auto 3mm}
 @media print{.noprint{display:none}body{margin:0 auto}
   .semnat{break-inside:avoid}
   /* две строки внизу (длинное имя) не выше прежней одной: иначе лист уходит на вторую страницу */
   .cons,.semnat~.small{margin-bottom:6px}.foot{margin-top:6px;line-height:1.1}}
"""

# Двуязычные тексты листа — один словарь, ключи
# одинаковые в обоих языках. Правишь смысл — правь ОБА, иначе лист начнёт
# обещать разное разным людям.
_T = {
    "ro": {
        "title": "Informare și acord",
        "print": _ic("print") + " Printează",
        "back": _ic("chev-l") + " Fișa pacientului",
        "other": "Русская версия",
        "h1": ("Informare privind prelucrarea datelor cu caracter personal<br>"
               "și acordul pacientului"),
        "sub": "conform Legii nr. 195/2024 a Republicii Moldova",
        "name_blank": "nume, prenume: ____________________________",
        "birth": "Data nașterii", "phone": "Telefon", "addr": "Adresa",
        "h_op": "1. Operatorul de date",
        "op": "Clinica stomatologică",
        "op_tel": "telefon",
        "h_data": "2. Ce date prelucrăm și în ce temei",
        "li1": ("<b>date de identificare și contact</b> (nume, data nașterii, "
                "IDNP, telefon, adresă) și <b>date despre sănătate</b> — "
                "categorie specială: istoricul tratamentelor, planul de "
                "tratament, radiografii, alergii;"),
        "li2": ("programarea și evidența vizitelor — pentru încheierea și "
                "executarea <b>contractului de servicii medicale</b>;"),
        "li3": ("întocmirea și păstrarea documentației medicale — "
                "<b>obligație legală</b> a instituției medicale;"),
        "li4": ("remindere despre vizita programată și reamintirea controlului "
                "periodic (telefon sau e-mail) — <b>interesul legitim</b> "
                "al clinicii; puteți renunța oricând, la recepție."),
        "h_store": "3. Unde se păstrează și cui se pot transmite",
        "store": ("{unde} {cerere}{rest} doar "
                  "instituțiilor abilitate, la cererea legală a acestora, sau "
                  "altei instituții medicale, la solicitarea dvs. Documentația "
                  "medicală se păstrează pe durata prevăzută de legislație."),
        "h_rights": "4. Drepturile dvs.",
        "rights": ("Aveți dreptul la <b>acces</b> și la o copie completă a "
                   "datelor, la <b>rectificare</b>, la <b>ștergere</b> (în "
                   "măsura în care păstrarea nu este o obligație legală), la "
                   "<b>restricționare</b>, la <b>portabilitate</b>, la "
                   "<b>opoziție</b> față de remindere, precum și dreptul de a "
                   "depune <b>plângere</b> la CNPDCP (datepersonale.md). "
                   "Adresați-vă la recepție — răspundem în cel mult o lună."),
        "decl": "Declar că am primit și am înțeles informarea de mai sus.",
        "date": "Data", "sign": "Semnătura pacientului",
        "minor": ("Pentru pacient minor — reprezentantul legal: nume "
                  "______________________ semnătura ______________"),
        "minor_signed": ("Pentru pacient minor — reprezentantul legal: nume "
                         "<b>{name}</b> semnătura {sig}"),
        "opt_h": "Acorduri opționale",
        "opt_sub": ("nu condiționează tratamentul și pot fi retrase oricând, "
                    "la recepție:"),
        "opt_mkt": ("sunt de acord să primesc mesaje despre ofertele și "
                    "noutățile clinicii (marketing);"),
        "opt_photo": ("sunt de acord ca fotografiile tratamentului meu "
                      "(înainte/după) să fie folosite în materialele clinicii, "
                      "<b>fără nume</b> și fără alte date de identificare."),
        "foot": ("Fișa nr. {no}{name} · formular generat de DentPilot la {date} · "
                 "exemplarul semnat se păstrează la clinică"),
        "ref": "",
    },
    "ru": {
        "title": "Информирование и согласие",
        "print": _ic("print") + " Печать",
        "back": _ic("chev-l") + " Карта пациента",
        "other": "Versiunea română",
        "h1": ("Информирование об обработке персональных данных<br>"
               "и согласие пациента"),
        "sub": "согласно Закону РМ № 195/2024 (Legea nr. 195/2024)",
        "name_blank": "фамилия, имя: ____________________________",
        "birth": "Дата рождения", "phone": "Телефон", "addr": "Адрес",
        "h_op": "1. Оператор данных",
        "op": "Стоматологическая клиника",
        "op_tel": "телефон",
        "h_data": "2. Какие данные обрабатываем и на каком основании",
        "li1": ("<b>данные для идентификации и связи</b> (имя, дата рождения, "
                "IDNP, телефон, адрес) и <b>данные о здоровье</b> — особая "
                "категория: история лечения, план лечения, рентгеновские "
                "снимки, аллергии;"),
        "li2": ("запись на приём и учёт визитов — для заключения и исполнения "
                "<b>договора об оказании медицинских услуг</b>;"),
        "li3": ("ведение и хранение медицинской документации — "
                "<b>обязанность по закону</b> для медицинского учреждения;"),
        "li4": ("напоминания о назначенном визите и о плановом контроле "
                "(по телефону или e-mail) — <b>законный интерес</b> "
                "клиники; вы можете отказаться в любой момент на стойке."),
        "h_store": "3. Где хранятся и кому могут быть переданы",
        "store": ("{unde} {cerere}{rest} переданы только "
                  "уполномоченным органам по их законному запросу либо другому "
                  "медицинскому учреждению по вашей просьбе. Медицинская "
                  "документация хранится в течение срока, установленного "
                  "законодательством."),
        "h_rights": "4. Ваши права",
        "rights": ("Вы имеете право на <b>доступ</b> и полную копию данных, на "
                   "<b>исправление</b>, на <b>удаление</b> (в той мере, в "
                   "какой хранение не является обязанностью по закону), на "
                   "<b>ограничение обработки</b>, на <b>перенос данных</b>, на "
                   "<b>возражение</b> против напоминаний, а также право подать "
                   "<b>жалобу</b> в CNPDCP (datepersonale.md). Обратитесь на "
                   "стойку — отвечаем не позднее одного месяца."),
        "decl": "Заявляю, что получил(а) и понял(а) изложенное выше.",
        "date": "Дата", "sign": "Подпись пациента",
        "minor": ("Для несовершеннолетнего пациента — законный представитель: "
                  "имя ______________________ подпись ______________"),
        "minor_signed": ("Для несовершеннолетнего пациента — законный представитель: "
                         "имя <b>{name}</b> подпись {sig}"),
        "opt_h": "Необязательные согласия",
        "opt_sub": ("не влияют на лечение и могут быть отозваны в любой "
                    "момент на стойке:"),
        "opt_mkt": ("согласен(на) получать сообщения о предложениях и новостях "
                    "клиники (маркетинг);"),
        "opt_photo": ("согласен(на), чтобы фотографии моего лечения (до/после) "
                      "использовались в материалах клиники <b>без имени</b> и "
                      "без иных данных, позволяющих меня опознать."),
        "foot": ("Карта № {no}{name} · бланк сформирован программой DentPilot "
                 "{date} · подписанный экземпляр хранится в клинике"),
        # опорная — румынская версия (лист на стойке, гос.язык): без строки перевод выдал бы себя за оригинал
        "ref": ("Перевод для удобства пациента. Юридически опорной является "
                "версия на румынском языке (versiunea în limba română)."),
    },
}

LANGS = ("ro", "ru")


# при работающем SMS-пакете лист называет передачу номера оператору SMS.MD — по тому же состоянию, что
# решает отправку; ответ ссылкой — условием «если в SMS есть ссылка», не вторым состоянием листа
_T_SMS = {
    "ro": {
        "li4": ("remindere despre vizita programată (prin SMS) și reamintirea "
                "controlului periodic (telefon, e-mail sau SMS) — <b>interesul legitim</b> "
                "al clinicii; puteți renunța oricând, la recepție."),
        "store": ("{unde} Pentru memento-urile SMS se transmit "
                  "doar numărul de telefon și textul mesajului (data și ora vizitei sau, "
                  "la reamintirea controlului periodic, denumirea și telefonul "
                  "clinicii), prin serverul "
                  "dezvoltatorului (care nu le păstrează), operatorului SMS.MD "
                  "(Rock Soft S.R.L.), care le păstrează 3 luni. Dacă memento-ul "
                  "conține un link de răspuns, răspunsul dat pe pagina "
                  "dezvoltatorului („Vin” / „Nu pot veni”) ajunge la clinică prin "
                  "serverul lui, care păstrează doar un cod aleatoriu, răspunsul și "
                  "momentul lui, fără nume și fără numărul de telefon, și le șterge "
                  "la 3 zile după vizită; răspunsul nu anulează programarea. "
                  "Dacă primiți un SMS despre un loc eliberat, cu link, răspunsul "
                  "dat pe pagina dezvoltatorului („Vreau acest loc” / „Nu” / „Nu mai "
                  "doresc oferte”) ajunge la clinică prin serverul lui, care păstrează "
                  "doar un cod aleatoriu, ziua și ora locului și răspunsul, fără nume "
                  "și fără numărul de telefon, și le șterge la 3 zile după ora "
                  "locului; programarea se mută pe acel loc numai dacă îl cereți prin "
                  "link. {cerere}"
                  "{rest} "
                  "doar instituțiilor abilitate, la cererea legală a acestora, sau "
                  "altei instituții medicale, la solicitarea dvs. Documentația "
                  "medicală se păstrează pe durata prevăzută de legislație."),
    },
    "ru": {
        "li4": ("напоминания о назначенном визите (по SMS) и о плановом контроле "
                "(по телефону, e-mail или SMS) — <b>законный интерес</b> "
                "клиники; вы можете отказаться в любой момент на стойке."),
        "store": ("{unde} Для SMS-напоминаний передаются только "
                  "номер телефона и текст сообщения (дата и время визита или, при "
                  "напоминании о плановом контроле, название и телефон клиники) — "
                  "через сервер разработчика "
                  "(он их не хранит) оператору SMS.MD (Rock Soft S.R.L.), который "
                  "хранит их 3 месяца. Если в напоминании есть ссылка для ответа, "
                  "ответ на странице разработчика («Приду» / «Не смогу прийти») "
                  "доходит до клиники через его сервер, который хранит только "
                  "случайный код, ответ и время ответа, без имени и номера "
                  "телефона, и удаляет их через 3 дня после визита; ответ не "
                  "отменяет запись. Если вы получите SMS о свободном месте со "
                  "ссылкой, ответ на странице разработчика («Хочу это место» / «Нет» "
                  "/ «Больше не присылать») доходит до клиники через его сервер, "
                  "который хранит только случайный код, день и час места и ответ, "
                  "без имени и номера телефона, и удаляет их через 3 дня после "
                  "времени места; запись переносится на это место, только если вы "
                  "попросите его по ссылке. {cerere}"
                  "{rest} переданы только "
                  "уполномоченным органам по их законному запросу либо другому "
                  "медицинскому учреждению по вашей просьбе. Медицинская "
                  "документация хранится в течение срока, установленного "
                  "законодательством."),
    },
}

# место в `store` — {cerere}: без раздела заявок лист об их приложении молчит
_T_CERERE = {
    "ro": ("Dacă ați trimis o cerere din aplicația DentPilot, ea a ajuns la "
           "clinică criptată: serverul dezvoltatorului nu poate citi "
           "cererile stocate. "),
    "ru": ("Если вы отправили заявку из приложения DentPilot, она пришла в "
           "клинику зашифрованной: сервер разработчика не может прочитать "
           "сохранённые заявки. "),
}


# где лежат фиши: (копии на сервере нет, копия там лежит) — места {unde} и {rest} в `store`
_T_UNDE = {
    "ro": ("Fișele electronice se păstrează <b>local, pe calculatorul "
           "clinicii</b> (programul DentPilot) și nu sunt transmise "
           "dezvoltatorului programului.",
           "Fișele electronice se păstrează pe calculatorul clinicii (programul DentPilot). O copie criptată a "
           "{copiat}, pentru telefoanele personalului, se păstrează pe serverul dezvoltatorului "
           "programului (Oleg Bacalu, antreprenor independent), găzduit de Contabo GmbH într-un centru de date din "
           "Uniunea Europeană; serverul nu poate citi copia stocată."),
    "ru": ("Электронные карты хранятся <b>локально, на компьютере "
           "клиники</b> (программа DentPilot) и не передаются "
           "разработчику программы.",
           "Электронные карты хранятся на компьютере клиники (программа DentPilot). Зашифрованная копия "
           "{copiat} — для телефонов сотрудников — хранится на сервере разработчика программы (Oleg Bacalu, antreprenor "
           "independent), который размещён у Contabo GmbH в центре данных в Европейском союзе; прочитать хранимую "
           "копию сервер не может."),
}
# что лежит в копии — место {copiat}: (раздела заявок нет, раздел есть)
_T_COPIAT = {
    "ro": ("programărilor, a fișelor și a plăților", "programărilor, a fișelor, a plăților și a cererilor de programare"),
    "ru": ("записей, карт и платежей", "записей, карт, платежей и заявок на приём"),
}
_T_REST = {"ro": ("Datele pot fi transmise", "În rest, datele pot fi transmise"),
           "ru": ("Данные могут быть", "В остальном данные могут быть")}


def texts(lang: str) -> dict:
    """Словарь листа по состоянию SMS-пакета, раздела заявок и копии на сервере — одно место на страницу и проверки."""
    lang = lang if lang in LANGS else "ro"
    t = dict(_T[lang])
    if sms_loop.active():
        t.update(_T_SMS[lang])
    copy = app_copy.la_server()
    unde = _T_UNDE[lang][copy].replace("{copiat}", _T_COPIAT[lang][cereri.shown()])
    t["store"] = (t["store"].replace("{unde}", unde).replace("{rest}", _T_REST[lang][copy])
                  .replace("{cerere}", _T_CERERE[lang] if cereri.shown() else ""))
    return t


def _fill(value: str | None, blank: str = "________________") -> str:
    """Значение из фиши или жёлтый пропуск — на бумаге видно, что вписать."""
    v = (value or "").strip()
    return html.escape(v) if v else f"<span class='fill'>{blank}</span>"


def sheet_nav(pid: int, path: str, lang: str, back: str) -> tuple[str, str]:
    """Адреса кнопок листа: «другой язык» (тот же `back` едет дальше) и
    «назад» — вкладка фиши, с которой лист открыли; пусто = сама фиша.
    Один на четыре листа: acord, plan-acord, 043/e, анкета."""
    back = back or f"/admin/patient/{pid}"
    other = f"/admin/patient/{pid}/{path}?lang={lang}&back={quote(back, safe='')}"
    return html.escape(other), html.escape(back)


# режим «с подписями» дописывает, а не меняет: при `sign=None` лист байт в байт прежний;
# `sign={}` — предпросмотр окна подписи (мест подписи ещё нет); бумага A4 — Edge без `size` печатает Letter
SIGN_CSS = (" .sig{height:14mm;max-width:62mm;vertical-align:middle;object-fit:contain}"
            " .chk.on{background:#111} .sign{align-items:flex-end}"
            " @page{size:A4}")
LINE = "______________________"


def sig_img(uri: str | None) -> str:
    """Картинка подписи или прежняя линия (места подписи ещё нет)."""
    return f"<img class='sig' src='{html.escape(uri)}' alt=''>" if uri else LINE


def sig_patient(sign: dict | None) -> str:
    """Место подписи пациента: без режима — линия; подписал пациент — его
    подпись; подписал представитель — прочерк: строку пациента под чужой
    рукой не оставляем пустой, иначе в распечатке PDF её подпишут потом."""
    if not sign or not sign.get("signer"):
        return LINE
    return sig_img(sign.get("patient")) if sign["signer"] == "pacient" else "—"


def minor_line(t: dict, sign: dict | None) -> str:
    """Строка представителя: подписал он — имя и подпись, иначе как на бумаге."""
    if sign and sign.get("signer") == "reprezentant":
        return t["minor_signed"].format(name=html.escape(sign.get("name") or ""),
                                        sig=sig_img(sign.get("patient")))
    return t["minor"]


def chk(on: bool | None = None) -> str:
    """Квадратик: закрашен — отмечено на экране; пусто — не отвечено."""
    return "<span class='chk on'></span>" if on else "<span class='chk'></span>"


def render(p: dict, lang: str = "ro", back: str = "", sign: dict | None = None) -> str:
    e = html.escape
    lang = lang if lang in LANGS else "ro"
    t = texts(lang)
    other = "ru" if lang == "ro" else "ro"
    other_href, back_href = sheet_nav(p["id"], "acord", other, back)
    # оператор — юрлицо; вывесочное имя рядом в скобках, если отличается
    clinic = e(eng.CLINIC_LEGAL) + (
        f" ({e(eng.CLINIC_NAME)})" if eng.CLINIC_LEGAL != eng.CLINIC_NAME else "")
    idno = _fill(eng.CLINIC_IDNO, "«IDNO»")
    phone = e(eng.CLINIC_PHONE)
    addr = e((eng.CONFIG or {}).get("address", {}).get(lang, "")
             or (eng.CONFIG or {}).get("address", {}).get("ro", ""))
    file_no = (p.get("file_no") or "").strip() or str(p["id"])
    name = (p.get("name") or "").strip()
    today = datetime.now(eng.TZ).strftime("%d.%m.%Y")
    cons = (sign or {}).get("consents") or {}
    ref = f"<p class='small' style='text-align:center'>{t['ref']}</p>" if t["ref"] else ""
    return f"""<!doctype html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{t["title"]} — {e(p.get("name") or "pacient")}</title>
<style>{theme.paint(_CSS)}{theme.PRINT_PAGE_CSS}{SIGN_CSS if sign is not None else ""}</style></head><body>
{"" if sign is not None else f"""
<div class="noprint">
  <button onclick="window.print()">{t["print"]}</button>
  <a href="{other_href}">{t["other"]}</a>
  <a href="{back_href}">{t["back"]}</a>
</div>
"""}
{theme.print_logo("clogo c")}
<h1>{t["h1"]}</h1>
<p class="sub">{t["sub"]}</p>

<div class="pbox">
<b>{_fill(p.get("name"), t["name_blank"])}</b><br>
{t["birth"]}: {_fill(dmy(p.get("birth_date")))} · IDNP: {_fill(p.get("idnp"))} ·
{t["phone"]}: {_fill(p.get("phone"))}<br>
{t["addr"]}: {_fill(p.get("address"), "________________________________________")}
</div>

<h2>{t["h_op"]}</h2>
<p>{t["op"]} <b>{clinic}</b>,
IDNO {idno}, {addr or "<span class='fill'>«adresa»</span>"},
{t["op_tel"]} {phone}.</p>

<h2>{t["h_data"]}</h2>
<ul>
<li>{t["li1"]}</li>
<li>{t["li2"]}</li>
<li>{t["li3"]}</li>
<li>{t["li4"]}</li>
</ul>

<h2>{t["h_store"]}</h2>
<p>{t["store"]}</p>

<h2>{t["h_rights"]}</h2>
<p>{t["rights"]}</p>

<div class="semnat">
<p class="decl"><b>{t["decl"]}</b></p>
<div class="sign">
<span>{t["date"]}: <b>{today}</b></span>
<span>{t["sign"]}: {sig_patient(sign)}</span>
</div>
<p class="small" style="margin-top:8px">{minor_line(t, sign)}</p>

<div class="cons">
<b>{t["opt_h"]}</b> — {t["opt_sub"]}
<div class="row">{chk(cons.get("mkt") is True)} DA &nbsp; {chk(cons.get("mkt") is False)} NU — {t["opt_mkt"]}</div>
<div class="row">{chk(cons.get("photo") is True)} DA &nbsp; {chk(cons.get("photo") is False)} NU — {t["opt_photo"]}</div>
</div>
</div>
{ref}
<p class="foot">{t["foot"].format(no=e(file_no), name=f" · {e(name)}" if name else "", date=today)}</p>

</body></html>"""
