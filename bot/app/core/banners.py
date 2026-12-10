"""Сигналы оболочки: баннеры-состояния, которые `layout.shell_model` кладёт в модель, а рисует React."""
from __future__ import annotations

import html

from .. import db, relocate
from .. import engine as eng
from . import demo
from . import license as lic
from . import backup_loop, sms_loop
from .auth import PERM_SETTINGS, can, request_user, tamper_alert
from .icons import _ic
from .labels import license_term
from .messages import MSG_BANNER


def _sms_alert() -> str:
    """Подсказка у пункта меню «SMS pacienți», когда SMS мало; видит и регистратура — ей звонить пациентам."""
    # баннера на каждом экране нет намеренно: клиника вправе не продлевать пакет
    lo = sms_loop.low()
    return f"{lo['title']}. {lo['text']}" if lo else ""


def _demo_banner() -> str:
    """Полоса демо на каждом экране: по любой ссылке видно, что данные вымышленные и сколько живут."""
    if not demo.on():
        return ""
    text = DEMO_HINT[0].replace("__TTL__", html.escape(demo.ttl_text()))
    return (f"<div class='banner warn' style='margin-bottom:14px'>{_ic('info')} "
            f"{text} <a href='/demo/reset'><b>{DEMO_HINT[1]}</b></a></div>")


# текст и подпись ссылки сброса — источник один; __TTL__ — срок копии словами шлюза
DEMO_HINT = ("Versiune demonstrativă: datele sunt fictive și se șterg automat "
             "după __TTL__. Nu introduceți date reale ale pacienților.",
             "Începe din nou")


def _setup_hint() -> str:
    """Профиль — нетронутый шаблон: сказать прямо, иначе «Clinica mea» и «Medic 1» доживут до пациентов."""
    if not eng.CONFIG.get("template"):
        return ""
    return ("<div class='banner err' style='margin-bottom:14px'>"
            f"{SETUP_HINT[0]} "
            f"<a href='/admin/settings/clinic'><b>{SETUP_HINT[1]}</b></a>"
            f"{SETUP_HINT[2]}</div>")


# три куска одной фразы: баннер оборачивает средний в ссылку, JSON API отдаёт их сплошным
# текстом (экрану настроек ссылка на себя ни к чему); источник один, чтобы слова не разошлись
SETUP_HINT = ("Programul încă are datele de exemplu.",
              "Completați datele clinicii",
              " — denumire, telefon, medici, servicii și program de lucru. "
              "Ele apar în programul de lucru, în formulare și pe documentele "
              "tipărite.")


def _tamper_banner() -> str:
    """«auth.json трогали вне программы» — только директору: остальным это страшилка без кнопки действия."""
    txt = tamper_alert()
    if not txt:
        return ""
    me = request_user()
    if me is not None and not can(me, PERM_SETTINGS):
        return ""
    # тем же каналом едут события лаунчера (`orders.report_done`) со своими словами;
    # совет про PIN — только при самом сигнале auth.json
    advice = (" Dacă nu a fost o intervenție cunoscută (resetarea unui PIN uitat, "
              "tehnicianul clinicii), schimbați PIN-urile în Setări › Utilizatori "
              "și verificați jurnalul de acces." if "auth.json" in txt else "")
    return (f"<div class='banner err' style='margin-bottom:14px'>{_ic('shield')} {html.escape(txt)}."
            f"{advice}"
            "<form method='post' action='/admin/security/ack' "
            "style='display:inline;margin-left:12px'>"
            "<button style='background:none;border:1px solid currentColor;"
            "border-radius:8px;padding:4px 12px;cursor:pointer;color:inherit;"
            "font-size:13px'>Am luat la cunoștință</button></form></div>")


def _backup_banner() -> str:
    """Копия картотеки не удалась или устарела — строка директору; текст `backup_loop.alert()`, как в Stare sistem."""
    txt = backup_loop.alert()
    if not txt or demo.on():
        return ""
    me = request_user()
    if me is not None and not can(me, PERM_SETTINGS):
        return ""
    # один значок — треугольник `.banner.warn`, своего не добавлять
    return (f"<div class='banner warn' style='margin-bottom:14px'>"
            f"{html.escape(txt)}. <a href='/admin/settings/backup'><b>Copie de "
            f"rezervă</b></a></div>")


def _lic_date(d) -> str:
    return d.astimezone(eng.TZ).strftime("%d.%m.%Y")


def _license_until() -> str:
    """Срок файла лицензии для «Despre», та же дата, что на странице лицензии; пусто без файла или проверки."""
    s = lic.current()
    if s is None or not lic.applies() or s.claim is None:
        return ""
    return _lic_date(s.claim.valid_until)
# почему лицензии нет — словами про лицензию, не про файл: файла клиника не видит
_LIC_WHY = {"": "nu a fost găsită pe acest calculator",
            "license_malformed": "de pe acest calculator este deteriorată",
            "license_bad_signature": "de pe acest calculator este deteriorată",
            "license_key_unknown": "a fost emisă cu o cheie pe care această versiune a programului nu o cunoaște",
            "license_older": "de pe acest calculator este mai veche decât cea activată"}


def _lic_why(code: str) -> str:
    return _LIC_WHY.get(code or "", MSG_BANNER.get(code, ("err", code))[1].split(" — ")[0].lower())


def _license_banner() -> str:
    """Лицензия: льгота — директору, чтение — всем; без ключа выдачи (`lic.applies()`) баннера нет."""
    s = lic.current()
    if s is None or not lic.applies() or s.state not in (lic.st.GRACE, lic.st.READONLY):
        return ""
    me = request_user()
    if s.state == lic.st.GRACE and me is not None and not can(me, PERM_SETTINGS):
        return ""
    link = "<a href='/admin/license'>Licență</a>"
    # «Plătește acum» — директору, когда у файла есть свой сервер: ссылка в системный
    # браузер с ключом (`lic.pay_ticket`, см. маршрут /plata)
    pay = (s.claim is not None and lic.pay_available()
           and me is not None and can(me, PERM_SETTINGS))
    act = "achitați abonamentul" if pay else "activați abonamentul"
    if pay:
        link = (f"<a href='/plata/{lic.pay_ticket()}' target='_blank' rel='noopener'>"
                f"Plătește acum</a> · {link}")
    if s.claim is None:
        head = f"Licența {'lipsește' if not s.code else _lic_why(s.code)}."
        until = (f" Programul funcționează încă până la {_lic_date(s.grace_until)}"
                 if s.state == lic.st.GRACE else
                 f" Programul este în regim de citire din {_lic_date(s.grace_until)}")
        text = head + until + f"; pentru a continua, activați licența — {link}."
    elif s.state == lic.st.GRACE:
        text = (f"{license_term(s.claim)['name']} a expirat la {_lic_date(s.valid_until)}. Programul "
                f"funcționează încă până la {_lic_date(s.grace_until)}; pentru a continua "
                f"fără întrerupere, {act} — {link}.")
    else:
        text = (f"Programul este în regim de citire: {license_term(s.claim)['name'].lower()} a expirat la "
                f"{_lic_date(s.valid_until)}. Datele se pot consulta, tipări și exporta; "
                f"pentru a continua lucrul, {act} — {link}.")
    cls = "warn" if s.state == lic.st.GRACE else "err"
    return f"<div class='banner {cls}' style='margin-bottom:14px'>{_ic('key')} {text}</div>"


def _mail_banner() -> str:
    """E-mail клиники не подтверждён — строка директору в сигнале `license`; ничего не запирает."""
    if not lic.mail_banner_due() or demo.on():
        return ""
    me = request_user()
    if me is not None and not can(me, PERM_SETTINGS):
        return ""
    box = lic.mailbox() or {}
    return (f"<div class='banner warn' style='margin-bottom:14px'>{_ic('mail')} "
            f"Adresa de e-mail a clinicii <b>{html.escape(box.get('email') or '')}</b> nu este "
            f"confirmată: pe ea vin codurile și notele de plată. "
            f"<a href='/admin/license'><b>Confirmați în Licență</b></a>"
            f"<form method='post' action='/admin/license/email/later' "
            f"style='display:inline;margin-left:12px'>"
            f"<button style='background:none;border:1px solid currentColor;"
            f"border-radius:8px;padding:4px 12px;cursor:pointer;color:inherit;"
            f"font-size:13px'>Mai târziu</button></form></div>")


def _terms_banner() -> str:
    """Условия новее принятых — строка директору в сигнале `license`; уведомление, не замок (условия § 13)."""
    if not lic.terms_due() or demo.on():
        return ""
    me = request_user()
    if me is not None and not can(me, PERM_SETTINGS):
        return ""
    was = lic.terms_accepted()
    before = f" (versiunea acceptată de clinică: {html.escape(was)})" if was else ""
    return (f"<div class='banner warn' style='margin-bottom:14px'>{_ic('key')} "
            f"Termenii și condițiile DentPilot s-au actualizat ({html.escape(lic.TERMS_VERSION)}){before}. "
            f"<a href='{lic.TERMS_URL}' target='_blank' rel='noopener'><b>Citiți versiunea nouă</b></a>"
            f"<form method='post' action='/admin/license/terms' "
            f"style='display:inline-flex;align-items:center;gap:8px;margin-left:12px'>"
            f"<label style='display:inline-flex;align-items:center;gap:6px;cursor:pointer'>"
            f"<input type='checkbox' name='terms' value='1' required style='margin:0'> Am citit și accept</label>"
            f"<button style='background:none;border:1px solid currentColor;border-radius:8px;padding:4px 12px;"
            f"cursor:pointer;color:inherit;font-size:13px'>Accept</button></form></div>")


def _split_banner() -> str:
    """Две картотеки на машине — баннер директору, не стена; гаснет сам с ответом (migration-p2.md)."""
    if relocate.split_pending() is None:
        return ""
    me = request_user()
    # `me is not None` не лишнее: без него баннер пропадал бы у неопознанного — на каждой
    # странице до первого PIN, то есть ровно там, где раздвоение и случается
    if me is not None and not can(me, PERM_SETTINGS):
        return ""
    return (f"<div class='banner warn' style='margin-bottom:14px'>{_ic('folder')} "
            f"Pe acest calculator sunt două fișe de pacienți. Programul lucrează "
            f"în cea curentă; care este cea reală decideți dumneavoastră — "
            f"<a href='/admin/migration'>Două fișe de pacienți</a>. "
            f"Nicio fișă nu este ștearsă până atunci.</div>")


def _slot_banner() -> str:
    """Страховка от двойной брони встала не полностью — что развести; гаснет сам на старте (data-layer-slots.md)."""
    g = db.slot_guard()
    if not g.get("pending"):
        return ""
    me = request_user()
    if me is not None and not can(me, PERM_SETTINGS):
        return ""
    rows = g.get("rows") or []
    # типы — по всему списку, не по восьми показанным: совет пациенту нужен, даже когда
    # его строки не влезли в обрезку
    kinds = {"pacient" if r.get("kind") == "pacient" else "medic" for r in rows}
    items = []
    for r in rows[:8]:
        when = r.get("when")
        # час в базе UTC, читает его человек: без astimezone визит на 09:00
        # напечатался бы как 06:00 — и директор искал бы не тот слот
        if hasattr(when, "strftime"):
            if getattr(when, "tzinfo", None) is not None:
                when = when.astimezone(eng.TZ)
            stamp = when.strftime("%d.%m.%Y %H:%M")
        else:
            stamp = str(when or "")
        kind = "pacient" if r.get("kind") == "pacient" else "medic"
        # без пометки типа имя пациента в столбце врачей читается как ещё один врач
        items.append(f"<li><b>{'Pacient' if kind == 'pacient' else 'Medic'}:</b> "
                     f"{html.escape(str(r.get('who') or ''))} · "
                     f"{html.escape(stamp)} · "
                     f"{int(r.get('n') or 0)} programări</li>")
    if len(rows) > 8:
        items.append(f"<li>și încă {len(rows) - 8}</li>")
    # список может быть и пуст — тогда шаг упёрся не в данные, а во что-то ещё
    # (это записано в лог). Пустой <ul> выглядел бы как «баннер сломался»,
    # поэтому его просто нет, а сама строка остаётся: молчать нельзя.
    lst = f"<ul style='margin:8px 0 0 18px'>{''.join(items)}</ul>" if items else ""
    # совет по типу: врачу помогает и другой медик, и другой час; пациенту — только час,
    # у другого медика пара «пациент + час» остаётся
    how = ""
    if "medic" in kinds:
        how += (" La <b>medic</b>: mutați una dintre programări la alt medic "
                "sau la altă oră.")
    if "pacient" in kinds:
        how += (" La <b>pacient</b>: schimbați <b>ora</b> uneia dintre "
                "programări — mutarea la alt medic nu ajută, pacientul rămâne "
                "programat de două ori la aceeași oră.")
    # исходов три: безымянный уровень — «не знаем», не «всё на месте»; лишний вопрос
    # допустим, ложное «всё хорошо» — нет
    level = g.get("level") or db.UQ_UNKNOWN
    narrow = level == db.UQ_NARROW
    broken = level == db.UQ_BROKEN
    if broken:
        # только проверенное: каких проверок нет и сколько осталось; «защиты нет» — приговор,
        # которого код не выносил: остальные проверки целы и работают
        gone = list(g.get("gone") or [])
        left = db.UQ_SLOT_COUNT - len(gone)
        # согласование числа — не косметика: «lipsesc 1 verificări» читается машинным текстом
        if not left:
            # не «час можно занять дважды»: вторую запись отбивает прикладная проверка под
            # замком брони, индексы — второй пояс (data-layer-slots.md)
            what = (f"niciuna dintre cele {db.UQ_SLOT_COUNT} verificări nu este "
                    "în evidență — programul refuză în continuare a doua "
                    "programare la aceeași oră, dar verificarea de rezervă din "
                    "baza de date lipsește")
        else:
            miss = (f"lipsește din evidență o verificare ({db.uq_gone_ro(gone)})"
                    if len(gone) == 1 else
                    f"lipsesc din evidență {len(gone)} verificări "
                    f"({db.uq_gone_ro(gone)})")
            rest = ("cealaltă verificare lucrează" if left == 1
                    else f"celelalte {left} verificări lucrează")
            what = f"{miss}, {rest}"
        head = ("<b>Protecția împotriva programărilor duble nu este completă</b>"
                f" — {what}.")
    elif not narrow:
        # прочитать не удалось — и только: пустой ответ базы не значит «проверок нет»
        head = ("<b>Starea protecției împotriva programărilor duble nu a putut "
                "fi citită</b> — programul nu știe câte verificări sunt în "
                "evidență. Programările se fac ca de obicei.")
    else:
        # причина — та, что есть: пустой список значит, что шаг упёрся не в данные (это в логе);
        # «verificat» — ровно прочитанное в базе, не «защита та же, что была»
        head = ("Protecția împotriva programărilor duble nu a putut fi extinsă: "
                + ("în evidență există ore cu mai multe programări active"
                   if rows else "operația nu s-a încheiat") +
                ". Programul lucrează normal, iar toate cele "
                f"{db.UQ_SLOT_COUNT} verificări sunt în evidență (verificat).")
    # совет во всех состояниях: недостающая проверка не ложится из-за напечатанных часов,
    # и их разведение возвращает её на ближайшем старте само
    tail = (" Reporniți programul; dacă mesajul revine, contactați suportul "
            "astăzi." if not narrow or not rows else
            " După aceea reporniți programul — restul se face singur.")
    if narrow and not rows:
        how = ""                     # советовать нечего: разводить нечего
    elif not how:
        how = " Verificați jurnalul programului."
    return (f"<div class='banner err' style='margin-bottom:14px'>{_ic('clock')} "
            f"{head}{how}{tail}{lst}</div>")
