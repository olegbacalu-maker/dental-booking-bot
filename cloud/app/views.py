"""Страницы админки: серверная разметка, без React и без шаблонизатора.

Инструмент одного человека (cloud.md › «Админка»): списки, карточка, формы.
Всё, что пришло из базы или формы, проходит через html.escape — здесь и только
здесь строится разметка.
"""
from __future__ import annotations

import html
import json
from datetime import datetime, timedelta, timezone

from . import ads, catalog, config, contracts, db, license, maib, mail, modele, payways, phones, push, pwa, renounce, sms, sms_guide, terms, tiers, trial
from . import entry_text as et
from . import emailconf
from . import payments as pay  # не `payments`: так зовётся параметр карточки клиники

esc = html.escape

MSG = {
    "clinic_ok": ("ok", "Клиника заведена"),
    # клиника в кабинет: «Добавить клинику в кабинет» в карточке
    "sibling_added": ("ok", "Клиника добавлена в кабинет — пробный выдаётся кнопкой во вкладке «Лицензия» её карточки"),
    "sibling_duplicate": ("err", "IDNO или e-mail чужой клиники (не этого кабинета) — клиника не заведена"),
    "sibling_no_cabinet": ("err", "В кабинет этой клиники ещё никто не входил — добавлять некуда"),
    "need_address": ("err", "Адрес обязателен: по нему клиники кабинета различают в списке"),
    "saved": ("ok", "Сохранено"),
    # карточка клиники в каталоге (catalog.py)
    "card_approved": ("ok", "Карточка одобрена: клиника видна в каталоге"),
    "card_returned": ("ok", "Карточка возвращена: причина видна клинике в кабинете"),
    "card_removed": ("ok", "Карточка снята с показа. QR клиники открывает страницу «недоступна»"),
    "card_reason": ("err", "Впишите причину — клиника увидит её в кабинете"),
    # отзыв лицензии (revoke.py)
    "revoked": ("ok", "Лицензия отозвана: файл со сроком «сейчас» выдан — программа уйдёт в «только чтение» при "
                      "следующей связи (старт, раз в сутки, «Verifică acum»); SMS выключены сразу"),
    "revoked_mailed": ("ok", "Лицензия отозвана, письмо клинике отправлено"),
    "restored": ("ok", "Лицензия возвращена: выдан файл с прежним сроком — программа заберёт его сама"),
    "restored_expired": ("ok", "Отзыв снят, но срок до отзыва уже прошёл — файл не выдан: оплата или «Выдать вручную»"),
    "revoke_reason": ("err", "Впишите причину отзыва — она остаётся в журнале"),
    "revoke_word": ("err", "Для отзыва впишите слово ОТОЗВАТЬ"),
    "revoke_no_file": ("err", "Файла лицензии у клиники нет — отзывать нечего; заявку без файла — «Скрыть»"),
    "revoke_already": ("err", "Лицензия уже отозвана"),
    "revoke_not": ("err", "Лицензия не отозвана — возвращать нечего"),
    "revoke_issue": ("err", "Лицензия отозвана: файл выдаёт только «Вернуть лицензию»"),
    "revoke_pay": ("err", "Лицензия отозвана: ноту абонемента не выставить — сперва «Вернуть лицензию»"),
    "revoke_add": ("err", "В кабинете есть клиника с отозванной лицензией — новую клинику не завести"),
    "renounced": ("ok", "Отмечено «клиника отказалась»: письма, нота и уведомления о сроке больше не уходят. "
                        "Лицензия, файл, SMS и кабинет не тронуты"),
    "renounce_undone": ("ok", "Напоминания о сроке снова идут — с ближайшего окна ежедневной задачи"),
    "renounce_already": ("err", "Клиника уже отмечена «отказалась»"),
    "renounce_not": ("err", "Отметки «отказалась» нет — возвращать нечего"),
    "renounce_no_term": ("err", "Файла лицензии у клиники нет — напоминать не о чем"),
    # архив клиник (archive.py)
    "archived": ("ok", "Клиника в архиве: вне списка, фильтров и писем о сроке. Файл программы архив не отзывает"),
    "unarchived": ("ok", "Клиника возвращена из архива"),
    "deleted": ("ok", "Клиника удалена навсегда: IDNO, e-mail и компьютер освобождены; в журнале — строка об удалении"),
    "archive_already": ("err", "Клиника уже в архиве"),
    "archive_not": ("err", "Клиника не в архиве — удалить навсегда можно только из архива"),
    "delete_reason": ("err", "Впишите причину удаления — она остаётся в журнале"),
    "delete_word": ("err", "Для удаления впишите слово УДАЛИТЬ"),
    "delete_blocked": ("err", "Удалить нельзя: на клинике держатся деньги, отправленные SMS или подписанные бумаги — "
                              "она остаётся в архиве (что именно — во вкладке «Архив»)"),
    "delete_gone": ("err", "Такой клиники уже нет"),
    "issued": ("ok", "Файл выдан"),
    "issued_mailed": ("ok", "Файл выдан, письмо о лицензии отправлено (без файла: программа забирает его сама)"),
    "mailed": ("ok", "Письмо о лицензии отправлено"),
    "bad_name": ("err", "Название клиники обязательно"),
    "bad_idno": ("err", "IDNO — ровно 13 цифр (для пробного файла можно оставить пустым)"),
    "bad_email": ("err", "У клиники нет e-mail — письмо отправить некуда"),
    "bad_date": ("err", "Дата окончания должна быть в будущем, в формате ГГГГ-ММ-ДД"),
    "no_key": ("err", "Ключ выдачи не настроен (DP_LICENSE_KEY) — выдавать нечем"),
    "mail_failed": ("err", "Письмо не отправлено — смотрите лог сервера"),
    "no_issue": ("err", "Файла ещё не выдавали"),
    "payment_created": ("ok", "Нота выставлена — reference в карточке; ждём перевод"),
    "payment_created_mailed": ("ok", "Нота выставлена, письмо с реквизитами отправлено; ждём перевод"),
    "payment_confirmed": ("ok", "Платёж подтверждён, срок продлён, файл выдан"),
    "payment_confirmed_name": ("ok", "Платёж подтверждён: год имени отправителя оплачен (отсчёт — с одобрения имени "
                                     "или от конца оплаченного года). Письмо клинике НЕ ушло — смотрите лог сервера"),
    "payment_confirmed_name_mailed": ("ok", "Платёж подтверждён: год имени отправителя оплачен (отсчёт — с одобрения "
                                            "имени или от конца оплаченного года), письмо клинике отправлено"),
    "payment_confirmed_pack": ("ok", "Платёж подтверждён: пакет SMS начислен. Письмо клинике НЕ ушло — смотрите лог сервера"),
    "payment_confirmed_pack_mailed": ("ok", "Платёж подтверждён: пакет SMS начислен, письмо клинике отправлено"),
    # вторая ожидающая нота не выставляется: у бухгалтера клиники был бы выбор из двух номеров
    "note_pending": ("err", "У клиники уже есть ожидающая нота — вторую не выставляем (номер в таблице ниже). "
                            "Переотправить её письмом — кнопка «Письмо»; другая сумма или срок — сначала «Отклонить» ожидающую"),
    "note_pending_mailed": ("ok", "У клиники уже есть ожидающая нота — вторую не выставляем; письмо с ней отправлено ещё раз"),
    "payment_mailed": ("ok", "Письмо с нотой отправлено ещё раз"),
    "payment_confirmed_mailed": ("ok", "Платёж подтверждён, срок продлён, файл выдан и отправлен"),
    "payment_rejected": ("ok", "Платёж отклонён"),
    # повторный платёж по одной ноте: зачёт следующим периодом, payments.credit_again
    "payment_repeat": ("ok", "Повторный перевод зачтён следующим периодом: новая строка, срок продлён, файл выдан"),
    "payment_repeat_mailed": ("ok", "Повторный перевод зачтён следующим периодом: срок продлён, файл выдан, письмо отправлено"),
    "payment_is_pending": ("err", "Нота ещё ожидает — её закрывает «Подтвердить», а не зачёт повторного перевода"),
    "repeat_unsure": ("err", "Отметьте «перевод пришёл» — зачёт продлевает срок и выдаёт файл"),
    "payment_not_pending": ("err", "Этот платёж уже подтверждён или отклонён — второго продления не будет"),
    "bad_months": ("err", "Срок оплаты — 1, 3, 6 или 12 месяцев"),
    "bad_amount": ("err", "Сумма — целое число лей больше нуля"),
    "no_bank": ("err", "Нота выставлена, но реквизиты (DP_BANK_*) не заполнены — письмо не отправлено"),
    "card_created": ("ok", "Платёж картой создан — ссылка maib в карточке"),
    "card_created_mailed": ("ok", "Платёж картой создан, письмо со ссылкой отправлено"),
    "no_maib": ("err", "Оплата картой не настроена (DP_MAIB_*) — платёж не создан"),
    "maib_failed": ("err", "maib не ответил — ссылки на карту нет, смотрите лог сервера; выставленная нота "
                           "осталась переводом, ссылку к ней — позже кнопкой «Ссылка на карту»"),
    "card_paid": ("ok", "maib подтвердил оплату: срок продлён, файл выдан и отправлен"),
    "card_waiting": ("ok", "maib: платёж ещё не оплачен"),
    "card_failed": ("err", "maib: платёж не прошёл — его слова в карточке; можно выслать новую ссылку"),
    "card_none": ("err", "У этого платежа нет ссылки maib — сначала «Ссылка на карту»"),
    "card_link": ("ok", "Ссылка maib создана — у клиники нет e-mail, передайте её сами"),
    "card_link_mailed": ("ok", "Ссылка maib создана и отправлена письмом"),
    "trial_declined": ("ok", "Заявка скрыта — пробный не выдан; клиника остаётся в списке"),
    "account_detached": ("ok", "Учётная запись отвязана — следующий вход этого аккаунта Google начнётся с регистрации"),
    "daily_done": ("ok", "Ежедневная задача выполнена — итог строкой в журнале"),
    "daily_failed": ("err", "Ежедневная задача: часть писем не ушла — смотрите журнал и лог сервера"),
    "login_bad": ("err", "Неверный логин или пароль"),
    "login_locked": ("err", "Слишком много попыток — подождите минуту"),
    # модуль «SMS» (S4)
    "sms_saved": ("ok", "Сохранено"),
    "sms_custom_ro": ("err", "Текст RO не принят: подстановки только {clinica} {ziua} {data} {ora} {telefon} "
                             "(обязательны clinica, data, ora), латиница без диакритики, один сегмент"),
    "sms_custom_ru": ("err", "Текст RU не принят: подстановки только {clinica} {ziua} {data} {ora} {telefon} "
                             "(обязательны clinica, data, ora), один сегмент — 70 знаков с названием клиники"),
    "sms_custom_empty": ("err", "Личный текст включён, а текста нет — впишите хотя бы RO"),
    "sms_credited": ("ok", "Начислено — строка в журнале SMS с причиной"),
    "credit_no_note": ("err", "Начисление без причины не делается — впишите, за что"),
    "credit_amount": ("err", "Начисление: целое число сегментов, не ноль"),
    "credit_reason": ("err", "Начисление: вид — bonus или fix"),
    "cap_bad": ("err", "Потолок — целое число сегментов в сутки от 0 до 100000"),
    "sender_not_requested": ("err", "У клиники нет заявки на имя в этом состоянии"),
    "sender_no_paper": ("err", "Сначала отметка «Заявление получено»: без подписанного заявления имя в sms.md не подаётся"),
    "sender_no_reason": ("err", "Отказ — только с причиной: её увидит клиника"),
    "sms_name": ("err", "Имя: до 11 знаков латиницы, цифр, пробел, точка или тире, хоть одна буква"),
    "sms_name_taken": ("err", "Имя занято: его держит или просит другая клиника, либо это общее DentPilot. "
                              "Регистр, пробел, точка и тире имя не меняют. Заявка не принята"),
    "sms_synced": ("ok", "Имена сверены с sms.md — изменения в журнале"),
    "sms_sync_failed": ("err", "sms.md не ответил на запрос имён — смотрите лог сервера"),
    "sms_test_sent": ("ok", "Тестовая SMS принята sms.md — от общего имени, мимо пакетов клиник"),
    "sms_test_failed": ("err", "sms.md не принял тестовую SMS — причина в журнале"),
    "sms_test_phone": ("err", "Номер — мобильный Молдовы (8 цифр, 6x/7x)"),
    "sms_unconfigured": ("err", "DP_SMSMD_TOKEN пуст — к sms.md не обратиться"),
    "sms_action": ("err", "Неизвестное действие"),
    # варианты абонемента (tiers.py)
    "tier_set": ("ok", "Вариант изменён — строка в журнале; модуль SMS и календари врачей следуют за вариантом сразу"),
    "tier_bad": ("err", "Вариант — " + ", ".join(tiers.NAME[t] for t in tiers.TIERS[:-1])
                 + " или " + tiers.NAME[tiers.TIERS[-1]]),
    "tier_trial": ("err", "Пробный — всегда Plus: вариант клиника выберет при оплате"),
    "tier_no_sub": ("err", "У клиники нет подписки — сперва выдайте файл"),
    "copie_set": ("ok", "Доступ с телефона изменён — строка в журнале; программа узнает при ближайшей связи"),
    "copie_trial": ("err", "Пробный — доступ с телефона уже входит, до трёх человек: число выберут при оплате"),
    "copie_pair": ("err", "Такого числа людей у этого варианта нет"),
    "copie_reason": ("err", "Снять доступ с телефона — только с причиной: она остаётся в журнале"),
    "copie_platit": ("err", "Доплачивать не за что: срок клиники кончился или эти места уже оплачены до его конца. Нота не выставлена"),
    "copie_none": ("err", "Доступа с телефона у клиники нет — снимать нечего"),
    "tier_not_sold": ("err", "У варианта нет цены (DP_PRICE_* в cloud.env) — впишите сумму руками или выберите другой"),
    # нота с доступом с телефона (payments.OPT_CODES)
    "opt_alege": ("err", "Доступ с телефона: выберите, с ним нота или без — молчание здесь ничего не значит. Нота не выставлена"),
    "opt_nu": ("err", "Доступ с телефона: такого числа людей с этим вариантом в продаже нет. Нота не выставлена"),
    "opt_acord": ("err", "Доступ с телефона: директор ещё не принял приложение о копии в кабинете. Нота не выставлена"),
    "opt_proba": ("err", "Приложение о копии не принято. Пока раздел закрыт, ноту без него — только с галочкой «без приложения, проба». Нота не выставлена"),
    "opt_rest": ("err", "Больше людей, а до конца срока больше 14 дней: сперва клиника доплачивает за остаток в кабинете, потом продление. "
                        "Нота не выставлена"),
    "payment_confirmed_copie": ("ok", "Оплата записана: доступ с телефона действует, что именно — строкой в журнале"),
    "payment_confirmed_copie_mailed": ("ok", "Оплата записана: доступ с телефона действует, письмо клинике ушло"),
    "payment_confirmed_inapoi": ("err", "Деньги записаны, но прав не прибавили (причина — в журнале): вернуть клинике, строка — в «Ждёт вас»"),
    "payment_returned": ("ok", "Отмечено: деньги клинике вернули"),
    "payment_not_owed": ("err", "По этой ноте возвращать нечего"),
}

STATE_RU = {"active": ("ok", "действует"), "grace": ("warn", "льгота"),
            "readonly": ("bad", "только чтение"), "none": ("mute", "нет файла"),
            "revoked": ("bad", "отозвана")}
PAY_RU = {"pending": ("warn", "ожидает"), "paid": ("ok", "оплачен"), "rejected": ("bad", "отклонён")}
KIND_RU = {"invoice": "счёт за 14 дней до конца срока", "expiring": "за 3 дня до конца срока",
           "expired": "срок истёк, идёт льгота", "last_warning": "завтра — только чтение",
           "readonly": "режим только чтения"}

# Шрифт сайта — с dentpilot.md (Pages отдаёт woff2 с CORS *): одна гарнитура на
# сайт, кабинет и админку; без него страницы рисовались системным Segoe UI.
_FONTS = (
    "@font-face{font-family:'Inter';font-style:normal;font-weight:100 900;font-display:swap;"
    "src:url('https://dentpilot.md/fonts/inter-latin-ext.woff2') format('woff2');"
    "unicode-range:U+0100-02BA,U+02BD-02C5,U+02C7-02CC,U+02CE-02D7,U+02DD-02FF,U+0304,U+0308,U+0329,"
    "U+1D00-1DBF,U+1E00-1E9F,U+1EF2-1EFF,U+2020,U+20A0-20AB,U+20AD-20C0,U+2113,U+2C60-2C7F,U+A720-A7FF}"
    "@font-face{font-family:'Inter';font-style:normal;font-weight:100 900;font-display:swap;"
    "src:url('https://dentpilot.md/fonts/inter-cyrillic.woff2') format('woff2');"
    "unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}"
    "@font-face{font-family:'Inter';font-style:normal;font-weight:100 900;font-display:swap;"
    "src:url('https://dentpilot.md/fonts/inter-latin.woff2') format('woff2');"
    "unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,"
    "U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}"
)
# Админка по-русски, в токенах сайта и кабинета; тексты страниц держат cloud/tests —
# слова не менять
_CSS = _FONTS + """
:root{--ink:#16232B;--muted:#5B6B72;--line:#E6EDEB;--teal:#0E9F8A;--teal-d:#0B7F70;--teal-soft:#E9F6F3;--bg:#F4F8F7;--dark:#0B2B26;--shadow:0 1px 2px rgba(11,43,38,.04),0 14px 36px -20px rgba(11,43,38,.18)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:'Inter',system-ui,-apple-system,'Segoe UI',sans-serif;-webkit-font-smoothing:antialiased;line-height:1.45;font-size:14.5px}
a{color:var(--teal-d)}
.top{position:sticky;top:0;z-index:5;background:var(--dark);color:#fff}
.top-in{max-width:1180px;margin:0 auto;padding:0 24px;height:56px;display:flex;align-items:center;gap:4px}
.brand{display:flex;align-items:center;gap:10px;color:#fff;text-decoration:none;font-weight:700;font-size:15px;margin-right:16px;white-space:nowrap}
.brand .ic{width:34px;display:inline-flex;flex:none;color:#fff}.brand .ic svg{width:34px;height:auto;display:block}
.brand .sub{color:#8FCFC3;font-weight:500;font-size:13px}
.nav{display:flex;gap:2px;flex-wrap:wrap}
.nav a{color:#CDEDE6;text-decoration:none;font-weight:600;font-size:14px;padding:7px 12px;border-radius:9px;white-space:nowrap}
.nav a:hover{background:rgba(255,255,255,.08);color:#fff}
.nav a.on{background:rgba(255,255,255,.14);color:#fff}
.top form{margin-left:auto;margin-bottom:0}
.top form button{background:transparent;border:1px solid rgba(255,255,255,.35);color:#E6F4F1;border-radius:9px;padding:6px 12px;font:inherit;font-size:13px;font-weight:600;cursor:pointer;white-space:nowrap}
.top form button:hover{border-color:#fff;color:#fff;background:rgba(255,255,255,.08)}
.wrap{max-width:1180px;margin:0 auto;padding:28px 24px 64px}
.ph{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:0 0 18px}
h1{font-size:24px;letter-spacing:-.02em;margin:0;line-height:1.2}
.ph .lead{color:var(--muted);font-size:14px;margin:0;flex-basis:100%}
h2{font-size:16px;margin:0;letter-spacing:-.01em}
.card{background:#fff;border:1px solid var(--line);border-radius:16px;padding:18px 20px;margin-bottom:16px;box-shadow:var(--shadow);overflow-x:auto}
.card.alert{border-color:#F1D79E;background:linear-gradient(180deg,#FFFDF6,#fff 60%)}
.chead{display:flex;align-items:center;gap:12px;margin:0 0 12px;flex-wrap:wrap}
.chead .ico{width:34px;height:34px;border-radius:10px;background:var(--teal-soft);color:var(--teal-d);display:inline-flex;align-items:center;justify-content:center;flex:none}
.card.alert .chead .ico{background:#FFF3D6;color:#B45309}
.chead h2{font-size:15.5px}.chead .sub{font-size:12.5px;color:var(--muted);margin:1px 0 0}
.chead>div{flex:1;min-width:0}.chead .right{margin-left:auto;flex:none}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{text-align:left;padding:9px 10px;border-bottom:1px solid #EEF2F1;vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:11.5px;text-transform:uppercase;letter-spacing:.05em;white-space:nowrap}
tr:hover td{background:#F8FBFA}tr:last-child td{border-bottom:0}
input,select,textarea{font:inherit;font-size:14px;padding:9px 11px;border:1px solid #D8E2DF;border-radius:9px;width:100%;background:#fff;color:var(--ink)}
input:focus,select:focus,textarea:focus{outline:none;border-color:var(--teal);box-shadow:0 0 0 3px rgba(14,159,138,.18)}
label{display:block;font-size:12.5px;color:var(--muted);margin:8px 0 4px;font-weight:500}
label.chk{display:flex;gap:8px;align-items:center;color:var(--ink);font-size:14px;font-weight:400;margin:12px 0 4px}
label.chk input{width:auto;margin:0}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px 18px}
.kv label{margin:0 0 2px}.kv .v{font-size:14.5px;line-height:1.4}
button{font:inherit;cursor:pointer}
button.primary,a.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;background:var(--teal);color:#fff;border:1px solid var(--teal);border-radius:9px;padding:9px 16px;font-size:14px;font-weight:600;text-decoration:none;white-space:nowrap}
button.primary:hover,a.btn:hover{background:var(--teal-d);border-color:var(--teal-d);color:#fff}
button:not(.primary){background:#fff;border:1px solid #D8E2DF;color:var(--ink);border-radius:9px;padding:8px 13px;font-size:13.5px;font-weight:500;white-space:nowrap}
button:not(.primary):hover{border-color:var(--teal);color:var(--teal-d)}
button.bad:not(.primary){background:#B91C1C;border-color:#B91C1C;color:#fff;font-weight:600}button.bad:not(.primary):hover{background:#991B1B;border-color:#991B1B;color:#fff}
.card.revoked{border-color:#FCA5A5;background:linear-gradient(180deg,#FEF2F2,#fff 70%)}.card.revoked h2{color:#991B1B}
.card.revoked .chead .ico{background:#FEE2E2;color:#B91C1C}
.warnbox{background:#FFFBEB;border:1px solid #F1D79E;color:#92400E;border-radius:10px;padding:10px 12px;margin:0 0 10px;font-size:13.5px}
a.btn.bad{background:#B91C1C;border-color:#B91C1C}a.btn.bad:hover{background:#991B1B;border-color:#991B1B}
.actions{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
.actions form{display:inline-flex;gap:6px;align-items:center;margin:0}
.actions input{width:150px;padding:7px 10px;font-size:13px}
.actions input[type=checkbox]{width:auto;padding:0}td.mono{white-space:nowrap}
details summary{cursor:pointer;color:var(--teal-d);font-weight:600;font-size:14px;margin:-4px 0 14px;list-style:none;display:inline-flex;align-items:center;gap:8px}
details summary::-webkit-details-marker{display:none}
details summary:before{content:'';width:0;height:0;border:5px solid transparent;border-left-color:currentColor;margin-left:4px;transition:transform .15s}
details[open] summary:before{transform:rotate(90deg)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:0 18px}
.banner{padding:11px 14px;border-radius:11px;margin:0 0 16px;font-size:14px}
.banner.ok{background:#ECFDF5;color:#065F46}.banner.err{background:#FEF2F2;color:#B91C1C}
.tag{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap;vertical-align:middle}
.tag.ok{background:#ECFDF5;color:#065F46}.tag.warn{background:#FFFBEB;color:#B45309}
.tag.bad{background:#FEF2F2;color:#B91C1C}.tag.mute{background:#EEF2F1;color:#5B6B72}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:12.5px}.muted{color:#7C8B91;font-size:13px}
.tabs{display:flex;gap:2px;border-bottom:1px solid var(--line);margin:0 0 18px;overflow-x:auto;overflow-y:hidden}
.tabs a{display:inline-flex;align-items:center;gap:7px;padding:10px 14px;margin-bottom:-1px;border-bottom:2px solid transparent;color:var(--muted);text-decoration:none;font-weight:600;font-size:14px;white-space:nowrap}
.tabs a:hover{color:var(--ink)}.tabs a.on{color:var(--teal-d);border-bottom-color:var(--teal)}
.tabs .n{min-width:20px;height:20px;padding:0 6px;border-radius:999px;background:#FFF3D6;color:#B45309;font-size:12px;display:inline-flex;align-items:center;justify-content:center}
.tabbed:not(.js) .tabs{display:none}.tabbed.js .pane{display:none}.tabbed.js .pane.on{display:block}
.todo{list-style:none;margin:0;padding:0}
.todo li{display:flex;align-items:center;gap:10px 16px;flex-wrap:wrap;padding:10px 0;border-top:1px solid #F3E6C4}
.todo li:first-child{border-top:0;padding-top:2px}.todo .what{flex:1;min-width:260px}
.todo .actions a{font-weight:600;font-size:13.5px;text-decoration:none}
.calm{padding:11px 14px;border-radius:11px;margin:0 0 16px;font-size:14px;background:#ECFDF5;color:#065F46}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px;margin:0 0 16px}
a.tile,div.tile{display:flex;flex-direction:column;gap:6px;background:#fff;border:1px solid var(--line);border-radius:16px;padding:16px 18px;box-shadow:var(--shadow);color:var(--ink);text-decoration:none}
a.tile:hover{border-color:var(--teal)}
.tile .k{display:flex;align-items:center;gap:8px;font-size:11.5px;font-weight:600;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
.tile .ico{width:26px;height:26px;border-radius:8px;background:var(--teal-soft);color:var(--teal-d);display:inline-flex;align-items:center;justify-content:center}
.tile .big{font-size:19px;font-weight:700;letter-spacing:-.01em;line-height:1.25;overflow-wrap:anywhere}
.tile .s{font-size:13px;color:var(--muted);line-height:1.5}
.tabs .c{color:var(--muted);font-weight:500}
.acts{display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap;margin:0 0 16px}
.acts>form{margin:0}
details.drop{display:block}details.drop[open]{flex-basis:100%}
details.drop>summary{display:inline-flex;align-items:center;gap:8px;margin:0;padding:9px 16px;border:1px solid #D8E2DF;border-radius:9px;background:#fff;color:var(--ink);font-size:14px;font-weight:600;white-space:nowrap}
details.drop>summary:before{content:none}
details.drop>summary:after{content:'';border:4px solid transparent;border-top-color:currentColor;margin-top:4px}
details.drop.p>summary{background:var(--teal);border-color:var(--teal);color:#fff}
details.drop>summary:hover{border-color:var(--teal)}details.drop.p>summary:hover{background:var(--teal-d)}
.drop .open{margin:10px 0 0;padding:14px 16px;border:1px dashed var(--teal);background:var(--teal-soft);border-radius:12px}
.drop .open .muted{margin:0 0 6px}
.chips{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:0 0 14px}
.chips a{padding:5px 12px;border-radius:999px;border:1px solid #D8E2DF;background:#fff;font-size:13px;font-weight:600;color:var(--muted);text-decoration:none;white-space:nowrap}
.chips a:hover{border-color:var(--teal);color:var(--teal-d)}.chips a.on{background:var(--teal);border-color:var(--teal);color:#fff}
.flow{display:flex;align-items:center;flex-wrap:wrap;gap:8px 0;margin:2px 0 14px;padding:0;list-style:none}
.flow li{display:flex;align-items:center;gap:7px;font-weight:600;font-size:13.5px;color:var(--muted)}
.flow li+li:before{content:'';width:28px;height:2px;background:#D5E0DD;margin:0 10px}
.flow i{width:16px;height:16px;border-radius:50%;border:2px solid #C9D6D2;flex:none}
.flow .done{color:var(--teal-d)}.flow .done i{background:var(--teal);border-color:var(--teal)}
.flow .cur{color:#B45309}.flow .cur i{border-color:#E0A33B;background:#FFF3D6}
table.set td{vertical-align:middle}table.set td:first-child{font-weight:600;width:24%;white-space:nowrap}
table.set .actions{gap:8px}
.tot{margin:0 0 12px}
.login{max-width:400px;margin:40px auto 0}
.login .mark{width:46px;height:46px;display:inline-flex;margin-bottom:12px}.login .mark svg{display:block}
.login h1{font-size:22px;margin:0 0 4px}
@media (max-width:760px){.top-in{padding:8px 14px;height:auto;flex-wrap:wrap}.top form{margin-left:auto}.wrap{padding:18px 14px 48px}.card{padding:14px;border-radius:14px}.nav a{padding:6px 9px}.chead .right{margin-left:0;flex-basis:100%}}
"""


def page(title: str, body: str, user: str | None = None, msg: str = "", pending: int = 0,
         active: str = "", lead: str = "", plain: bool = False, names: int = 0) -> str:
    """Каркас админки: тёмная шапка с разделами (активный подсвечен), выход;
    заголовок с подписью; баннер сообщения; тело. Без входа — только бренд.
    `names` — имена отправителей, ждущие подачи: счётчик у раздела «SMS»."""
    banner = ""
    if msg in MSG:
        cls, text = MSG[msg]
        banner = f"<div class='banner {cls}'>{esc(text)}</div>"
    pend = f" ({pending})" if pending else ""
    nm = f" ({names})" if names else ""

    def item(href: str, text: str, key: str) -> str:
        # порядок атрибутов: class, потом href — тест ищет «href='/admin/fleet'>Флот</a>»
        return f"<a class='on' href='{href}'>{text}</a>" if active == key else f"<a href='{href}'>{text}</a>"

    nav = (f"<div class='top'><div class='top-in'><a class='brand' href='/admin'><span class='ic'>{_mark(_MARK_WHITE, 'dpab')}</span>"
           f"DentPilot Cloud <span class='sub'>· админка</span></a>"
           + ((f"<nav class='nav'>{item('/admin', 'Клиники', 'clinics')}"
               f"{item('/admin/payments', 'Платежи' + pend, 'payments')}{item('/admin/fleet', 'Флот', 'fleet')}"
               f"{item('/admin/sms', 'SMS' + nm, 'sms')}"
               f"{item('/admin/audit', 'Журнал', 'audit')}</nav>"
               f"<form method='post' action='/admin/logout'><button>Выход · {esc(user)}</button></form>")
              if user else "") + "</div></div>")
    head = "" if plain else f"<div class='ph'><h1>{esc(title)}</h1>{('<p class=' + chr(39) + 'lead' + chr(39) + '>' + lead + '</p>') if lead else ''}</div>"
    return (f"<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<meta name='robots' content='noindex'>"
            f"<title>{esc(title)} — DentPilot Cloud</title><style>{_CSS}</style></head>"
            f"<body>{nav}<div class='wrap'>{head}{banner}{body}</div></body></html>")


def login_page(msg: str = "") -> str:
    body = (f"<div class='card login'><span class='mark'>{_mark(_MARK_ICON, 'dpal')}</span>"
            f"<h1>Вход в админку</h1><p class='muted' style='margin:0 0 14px'>DentPilot Cloud — сервер лицензий.</p>"
            f"<form method='post' action='/admin/login'>"
            f"<label>Логин</label><input name='user' autocomplete='username' required autofocus>"
            f"<label>Пароль</label><input name='password' type='password' autocomplete='current-password' required>"
            f"<p style='margin:16px 0 0'><button class='primary' style='width:100%'>Войти</button></p></form></div>")
    return page("Вход", body, msg=msg, plain=True)


def _tag(state: str) -> str:
    cls, text = STATE_RU.get(state, ("mute", state))
    return f"<span class='tag {cls}'>{esc(text)}</span>"


def _revoked(c) -> str:
    """Когда отозвана лицензия клиники (revoke.py) — или '': метка «отозвана» вместо состояния по датам."""
    return (c["revoked_at"] or "") if "revoked_at" in c.keys() else ""


def _renew_info(c, latest_seq: int) -> str:
    """Когда программа клиники спрашивала файл последний раз и какой у неё был: дошёл ли выданный."""
    at = c["renew_at"] if "renew_at" in c.keys() else None
    if not at:
        return "<span class='tag mute'>программа ещё не обращалась</span>"
    have = c["renew_seq"] or 0
    tag = ("<span class='tag ok'>файл у программы</span>" if have >= latest_seq
           else f"<span class='tag warn'>у программы файл {have}, выдан {latest_seq}</span>")
    return f"{esc(at[:16].replace('T', ' '))} UTC {tag}"


def _d(s: str | None) -> str:
    return esc(s[:10]) if s else "—"


def _renew_short(r) -> str:
    """В списке: файл ещё не дошёл до программы — заметно; дошёл или не спрашивала — тихо."""
    if not r["renew_at"] or (r["renew_seq"] or 0) >= (r["seq"] or 0):
        return ""
    return f" <span class='tag warn' title='программа спрашивала {esc(r['renew_at'][:16])}'>у программы {r['renew_seq'] or 0}</span>"


ORIGIN_RU = {"form": ("форма", "заявка с формы"), "program": ("программа", "заявка из программы"),
             "cont": ("кабинет", "заявка из кабинета"),
             "cont_add": ("кабинет +", "клиника, добавленная в кабинете")}


def _requests_block(requests: list) -> str:
    """Заявки с формы /proba, из программы и из кабинета, ещё без файла и не скрытые."""
    if not requests:
        return ""
    trs = "".join(
        f"<tr><td><a href='/admin/clinics/{esc(r['id'])}'>{esc(r['name'])}</a> "
        f"<span class='tag mute'>{ORIGIN_RU.get(r['origin'], ORIGIN_RU['form'])[0]}</span></td>"
        f"<td class='mono'>{esc(r['idno'] or '—')}</td><td>{esc(r['contact_name'] or '—')}</td>"
        f"<td>{esc(r['email'])}<br><span class='muted'>{esc(r['phone'] or '')}</span></td>"
        f"<td>{esc((r['requested_at'] or '')[:16].replace('T', ' '))}</td>"
        f"<td><div class='actions'><form method='post' action='/admin/clinics/{esc(r['id'])}/issue'>"
        f"<input type='hidden' name='kind' value='trial'><input type='hidden' name='send' value='1'>"
        f"<input type='hidden' name='reason' value='{ORIGIN_RU.get(r['origin'], ORIGIN_RU['form'])[1]}'>"
        f"<button class='primary'>Выдать пробный и отправить</button></form>"
        f"<form method='post' action='/admin/clinics/{esc(r['id'])}/decline'>"
        f"<button>Скрыть</button></form></div></td></tr>"
        for r in requests)
    return (f"<div class='card alert'>{_chead('inbox', f'Заявки на пробный период ({len(requests)})', 'ждут кнопки «Выдать»: программа клиники заберёт файл сама, в кабинете он появится тут же')}"
            f"<table><tr><th>Клиника</th><th>IDNO</th><th>Контакт</th><th>E-mail · телефон</th>"
            f"<th>Подана</th><th></th></tr>{trs}</table></div>")


def _email_tag(c) -> str:
    """Метка «e-mail neconfirmat» (emailconf.py); нет ящика — метки нет, об этом своя строка «Ждёт вас»."""
    if not c["email"] or c["email_confirmed_at"]:
        return ""
    return " <span class='tag warn' title='ящик не подтверждён ни ссылкой, ни кодом, ни входом в кабинет'>e-mail neconfirmat</span>"


RENOUNCED_TAG = "<span class='tag mute' title='письма и уведомления о сроке не уходят'>отказалась</span>"


def clinics_page(rows: list, user: str, msg: str = "", requests: list = (), state: str = "",
                 pending: int = 0, names: int = 0, archived: list = (), lives: dict | None = None,
                 cards: list = (), cereri: dict | None = None) -> str:
    """Клиники, заявки, архив [(клиника, что не даёт удалить, до какой даты работает программа)]; `lives` — то же «до»."""
    lives = lives or {}
    now = datetime.now(timezone.utc)
    requests = list(requests)
    states = {r["id"]: "revoked" if _revoked(r) else license.state(_ts(r["valid_until"]), r["grace_days"] or 0, now)
              for r in rows}
    counts = {k: 0 for k in STATE_RU}
    for st in states.values():
        counts[st] += 1
    state = state if state in STATE_RU else ""
    shown = [r for r in rows if not state or states[r["id"]] == state]
    trs = "".join(
        f"<tr><td><a href='/admin/clinics/{esc(r['id'])}'>{esc(r['name'])}</a>{_email_tag(r)}</td>"
        f"<td class='mono'>{esc(r['idno'] or '—')}</td><td>{esc(r['plan'] or '—')}</td>"
        f"<td>{_d(r['valid_until'])}</td><td>{_tag(states[r['id']])}"
        f"{' ' + RENOUNCED_TAG if renounce.since(r) else ''}</td>"
        f"<td>{r['seq'] or 0}{_renew_short(r)}</td><td>{_archive_form(r, lives.get(r['id'], ''))}</td></tr>"
        for r in shown) or (f"<tr><td colspan='7' class='muted'>{'Пока ни одной клиники' if not rows else 'Клиник в этом состоянии нет'}</td></tr>")
    chips = _chips([("", f"Все {len(rows)}", "/admin")]
                   + [(k, f"{STATE_RU[k][1]} {n}", f"/admin?state={k}") for k, n in counts.items()], state)
    chips = chips.replace("<div class='chips'>", "<div class='chips'><span class='muted'>Состояния:</span>", 1)
    daily = ("<form method='post' action='/admin/jobs/daily' style='margin:0'>"
             "<button title='Напоминания по таблице cloud.md за сегодня; cron делает то же раз в сутки'>"
             "Запустить ежедневную задачу</button></form>")
    form = ("<p class='muted'>Заводится вручную — файл выдаётся из карточки клиники.</p>"
            "<form method='post' action='/admin/clinics'>"
            "<div class='grid'><div><label>Название *</label><input name='name' required maxlength='120'></div>"
            "<div><label>IDNO (13 цифр)</label><input name='idno' maxlength='13' pattern='[0-9]{13}'></div>"
            "<div><label>Контактное лицо</label><input name='contact_name'></div>"
            "<div><label>E-mail</label><input name='email' type='email'></div>"
            "<div><label>Телефон</label><input name='phone'></div>"
            "<div><label>Адрес</label><input name='address'></div></div>"
            "<p style='margin:14px 0 0'><button class='primary'>Завести</button></p></form>")
    table = (f"<div class='acts'>{_drop('+ Новая клиника', form, primary=True)}</div>{chips}"
             f"<div class='card'>{_chead('list', f'Все клиники ({len(rows)})', 'нажмите на состояние выше, чтобы оставить только такие', daily)}"
             "<table><tr><th>Клиника</th><th>IDNO</th><th>Тариф</th>"
             f"<th>Срок до</th><th>Состояние</th><th>Файлов</th><th></th></tr>{trs}</table></div>")
    reqs = _requests_block(requests) or "<div class='calm'>Новых заявок на пробный период нет</div>"
    archived = list(archived)
    body = _tabbed([("list", f"Клиники <span class='c'>{len(rows)}</span>", table, 0),
                    ("requests", "Заявки на пробный", reqs, len(requests)),
                    ("archive", f"Архив <span class='c'>{len(archived)}</span>", _archive_pane(archived), 0)])
    return page("Клиники", _cards_waiting(cards) + body + _cereri_board(cereri), user, msg, pending=pending, active="clinics", names=names,
                lead="Клиники, их файлы лицензии и заявки на пробный период.")


def _archive_form(c, live: str) -> str:
    """«В архив» в строке списка (archive.py): действующий файл — предупреждение и «Сначала отозвать»."""
    cid = esc(c["id"])
    warn = (f"<p class='warnbox'><b>Лицензия действует</b> — программа работает до {esc(live)}. Архив её НЕ отзывает: "
            f"программа клиники работает как работала.</p>" if live else "")
    revoke_link = (f"<a class='btn bad' href='/admin/clinics/{cid}#lic'>Сначала отозвать лицензию</a> " if live else "")
    form = (f"<form method='post' action='/admin/clinics/{cid}/archive'>{warn}"
            f"<p class='muted' style='margin:0 0 8px'>Клиника уходит во вкладку «Архив»: вне списка, фильтров и цифр, писем "
            f"о сроке нет; IDNO, e-mail и компьютер остаются за ней. «Вернуть из архива» — в любой момент.</p>"
            f"<label>Причина (для журнала)</label><input name='reason' maxlength='300'>"
            f"<p style='margin:12px 0 0;display:flex;gap:8px;flex-wrap:wrap'>{revoke_link}"
            f"<button class='primary'>{'Всё равно в архив' if live else 'В архив'}</button></p></form>")
    return _drop("В архив", form)


def _archive_pane(archived: list) -> str:
    """Вкладка «Архив»: дата, причина, «Вернуть из архива», «Удалить навсегда» — или почему нельзя."""
    if not archived:
        return "<div class='calm'>В архиве пусто</div>"
    trs = []
    for c, stop, live in archived:
        cid = esc(c["id"])
        back = (f"<form method='post' action='/admin/clinics/{cid}/unarchive' style='margin:0'>"
                f"<button>Вернуть из архива</button></form>")
        if stop:
            why = ", ".join(f"{esc(label)}: {n}" for label, n in stop)
            gone = (f"<span class='tag bad' title='денежные документы, SMS и подписанные бумаги хранятся'>"
                    f"удалить нельзя — {why}</span>")
        else:
            warn = (f"<p class='warnbox'>Лицензия действует до {esc(live)}: после удаления отозвать её уже нельзя, "
                    f"программа доработает до срока + льготы. Нужно раньше — сначала «Вернуть из архива» и «Отозвать».</p>"
                    if live else "")
            form = (f"<form method='post' action='/admin/clinics/{cid}/delete'>{warn}"
                    f"<p class='muted' style='margin:0 0 8px'>Стирается клиника и всё, что на ней держится: файлы "
                    f"лицензии, компьютеры, привязки кабинета, заявки, коды, ссылки, напоминания, SMS-настройки, акты "
                    f"акцепта. IDNO <span class='mono'>{esc(c['idno'] or '—')}</span>, e-mail и компьютер освобождаются. "
                    f"Учётная запись кабинета остаётся. В журнале — строка «клиника удалена».</p>"
                    f"<label>Причина (обязательно)</label><input name='reason' maxlength='300' required>"
                    f"<label>Впишите <b>УДАЛИТЬ</b>, чтобы подтвердить</label>"
                    f"<input name='confirm' autocomplete='off' required placeholder='УДАЛИТЬ'>"
                    f"<p style='margin:12px 0 0'><button class='bad'>Удалить навсегда</button></p></form>")
            gone = _drop("Удалить навсегда…", form)
        trs.append(f"<tr><td><a href='/admin/clinics/{cid}'>{esc(c['name'])}</a></td>"
                   f"<td class='mono'>{esc(c['idno'] or '—')}</td><td>{esc(c['plan'] or '—')}</td>"
                   f"<td>{_d(c['archived_at'])}</td><td>{esc(c['archived_reason'] or '—')}</td>"
                   f"<td><div class='acts' style='margin:0'>{back}{gone}</div></td></tr>")
    return (f"<div class='card'>{_chead('list', f'Архив ({len(archived)})', 'клиники вне списка, фильтров и цифр; удалить навсегда — только отсюда')}"
            f"<table><tr><th>Клиника</th><th>IDNO</th><th>Тариф</th><th>В архиве с</th><th>Причина</th><th></th></tr>"
            f"{''.join(trs)}</table></div>")


# ---------- форма пробного периода: публичные страницы, по-румынски ----------

TRIAL_MSG = {
    "bad_terms": "Versiunea termenilor lipsește sau nu este o dată (zz.ll.aaaa).",
    "bad_name": "Indicați denumirea clinicii (2–120 de caractere).",
    "bad_idno": ("IDNO-ul nu este corect: are 13 cifre, iar ultima este cifra de control — verificați-l în "
                 "extrasul din Registrul de stat. Pentru perioada de probă câmpul se poate lăsa gol."),
    # лицензия отозвана (revoke.py): программе на «Plătește acum», кабинету — на ноту
    "revoked": "Licența clinicii a fost retrasă de DentPilot — plata abonamentului nu este disponibilă. "
               f"Pentru detalii scrieți-ne la {config.SUPPORT_EMAIL}.",
    "bad_email": "Indicați o adresă de e-mail valabilă: pe ea primiți confirmarea și codurile de activare.",
    "too_long": "Persoana de contact sau telefonul sunt prea lungi.",
    trial.NO_PHONE: "Indicați numărul de telefon al clinicii: ne trebuie ca să vă ajutăm la instalarea programului.",
    trial.BAD_PHONE: f"Verificați numărul de telefon: după {trial.PHONE_PREFIX} se scriu 8 cifre. "
                     "La un număr din altă țară scrieți prefixul ei, de exemplu +40.",
    "no_consent": "Bifați acordul cu Termenii și condițiile și Politica de confidențialitate.",
    "limited": "Prea multe cereri de la această adresă — încercați peste o oră sau scrieți-ne.",
    # Только заявке из программы (JSON, trial.API_PATH): там повтор объявляется
    "duplicate": "Clinica este deja înregistrată la DentPilot (după IDNO sau e-mail), dar codul de activare "
                 "nu a putut fi trimis pe e-mailul ei. Scrieți-ne și activăm programul împreună.",
    "duplicate_code": "Clinica este deja înregistrată la DentPilot. Am trimis un cod de activare pe "
                      "adresa de e-mail a clinicii — introduceți-l mai jos (este valabil "
                      f"{int(trial.CODE_TTL.total_seconds() // 60)} minute).",
    # компьютер уже у другой клиники (trial.DEVICE_TAKEN); ту клинику не называем
    "device_taken": "Acest calculator este deja legat de o clinică înregistrată la DentPilot. Dacă este clinica "
                    "dvs., introduceți mai jos IDNO-ul sau e-mailul ei — vă trimitem un cod de activare. "
                    "Altfel, scrieți-ne.",
    # код открыл неоплаченный пробный, а компьютер — у другой клиники (trial.device_kept);
    # на экране кода подсказка «introduceți IDNO» не к месту — только контакт
    "device_kept": "Acest calculator este deja legat de o clinică înregistrată la DentPilot, iar perioada de "
                   f"probă a altei clinici nu se poate activa pe el. Scrieți-ne: {config.SUPPORT_EMAIL}, "
                   f"{config.SUPPORT_PHONE}.",
    "bad_code": "Codul nu este corect sau a expirat — verificați e-mailul sau trimiteți din nou "
                "cererea pentru un cod nou.",
    "code_limited": "Prea multe încercări — încercați peste o oră sau scrieți-ne.",
    "bad_json": "Cererea nu a putut fi citită — actualizați programul sau scrieți-ne.",
    "no_renew": "Activarea automată nu este disponibilă acum — încercați mai târziu sau scrieți-ne.",
    # подтверждение ящика из программы (emailconf.py)
    "email_bad_code": "Codul nu este corect sau a expirat — verificați e-mailul sau apăsați „Retrimite” "
                      "pentru un cod nou.",
    "email_limited": "Am trimis deja mai multe e-mailuri în ultima oră — verificați și dosarul Spam sau "
                     "încercați peste o oră.",
    "email_locked": "Adresa de e-mail a clinicii este deja confirmată: o schimbați din contul clinicii "
                    "sau scriindu-ne.",
    "email_same": "Aceasta este deja adresa clinicii — apăsați „Retrimite” pentru un cod nou.",
    "email_taken": "Adresa aparține altei clinici înregistrate la DentPilot — indicați adresa clinicii "
                   "dvs. sau scrieți-ne.",
    "email_mail_failed": "E-mailul nu a putut fi trimis acum — încercați mai târziu sau scrieți-ne.",
}


def _public(title: str, inner: str) -> str:
    return (f"<!doctype html><html lang='ro'><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1'>"
            f"<title>{esc(title)} — DentPilot</title><style>{_CSS}"
            f".box{{max-width:560px;margin:32px auto;padding:0 16px}}.hp{{position:absolute;left:-9999px}}"
            f"label.chk{{display:flex;gap:8px;align-items:flex-start;color:#16232B;font-size:14px}}"
            f"label.chk input{{width:auto;margin-top:3px}}</style></head>"
            f"<body><div class='box'>{inner}"
            f"<p class='muted'>Întrebări: {esc(config.SUPPORT_EMAIL)} · {esc(config.SUPPORT_PHONE)}</p>"
            f"</div></body></html>")


def _phone_field(value: str, extra: str = "") -> str:
    """Поле телефона клиники: пустое открывается с кодом страны; `value` — уже экранирован."""
    return (f"<input name='phone' type='tel' value='{value or trial.PHONE_PREFIX + ' '}' "
            f"placeholder='{trial.PHONE_SAMPLE}' maxlength='{trial.PHONE_MAX}'{extra}>")


def _phone_input(value: str, lang: str) -> str:
    """Телефон новой клиники: поле и строка, зачем он; `value` — уже экранирован."""
    return (f"{_phone_field(value, ' required aria-describedby=h-phone')}<span class='muted' id='h-phone'>{et.W[lang]['f_phone_hint']}</span>")


def trial_page(msg: str = "", values: dict | None = None) -> str:
    v = {k: esc((values or {}).get(k, "")) for k in ("name", "idno", "contact_name", "email", "phone")}
    err = f"<div class='banner err'>{esc(TRIAL_MSG.get(msg, msg))}</div>" if msg else ""
    site = config.SITE_URL.rstrip("/")
    inner = (f"<h1>Perioadă de probă DentPilot — {mail.zile(license.TRIAL_DAYS)}</h1>"
             f"<div class='card'><p>Completați formularul: perioada de probă de {mail.zile(license.TRIAL_DAYS)} "
             f"se activează fără plată și fără obligații. Descărcați programul de pe "
             f"<a href='{esc(site)}/descarca.html'>dentpilot.md</a> și, la prima pornire, introduceți aceleași "
             f"date și codul pe care îl trimitem pe acest e-mail — așa se activează programul. "
             f"Instalăm împreună, la telefon, dacă doriți. Programul lucrează pe calculatorul clinicii; acolo stau și fișele pacienților.</p>"
             f"{err}<form method='post' action='/proba'>"
             f"<label>Denumirea clinicii *</label><input name='name' value='{v['name']}' required maxlength='{trial.NAME_MAX}'>"
             f"<label>IDNO (13 cifre, opțional pentru probă)</label><input name='idno' value='{v['idno']}' maxlength='13' inputmode='numeric'>"
             f"<label>Persoana de contact</label><input name='contact_name' value='{v['contact_name']}' maxlength='{trial.CONTACT_MAX}'>"
             f"<label>E-mail *</label><input name='email' type='email' value='{v['email']}' required maxlength='{trial.EMAIL_MAX}'>"
             f"<label>{et.W[et.RO]['f_phone']}</label>{_phone_input(v['phone'], et.RO)}"
             f"<div class='hp' aria-hidden='true'><label>Website</label>"
             f"<input name='{trial.HONEYPOT}' tabindex='-1' autocomplete='off'></div>"
             f"<p><label class='chk'><input type='checkbox' name='consent' value='1'> Am citit și accept "
             f"<a href='{esc(site)}/termeni.html' target='_blank' rel='noopener'>Termenii și condițiile</a> și "
             f"<a href='{esc(site)}/privacy.html' target='_blank' rel='noopener'>Politica de confidențialitate</a>."
             f"</label></p><p><button class='primary'>Solicit perioada de probă</button></p></form></div>")
    return _public("Perioadă de probă", inner)


def trial_done_page(outcome: str, email: str) -> str:
    """«Отправлено» или «принято»: повтор и файл без письма — «принято», форма не оракул о том, кто уже клиент."""
    site = config.SITE_URL.rstrip("/")
    if outcome == trial.ISSUED:
        title, text = ("Perioada de probă este activă",
                       f"Perioada de probă de {mail.zile(license.TRIAL_DAYS)} pentru {email} este activă, iar "
                       f"confirmarea a plecat pe e-mail. Descărcați programul de pe {site}/descarca.html; la "
                       f"prima pornire introduceți aceleași date, iar programul se activează cu codul pe care "
                       f"îl trimitem pe e-mailul clinicii. Dacă nu "
                       f"găsiți e-mailul în câteva minute, verificați dosarul Spam sau scrieți-ne.")
    else:
        title, text = ("Cererea a fost primită", f"Vă răspundem la {email} în cel mult o zi lucrătoare — "
                       f"cu confirmarea perioadei de probă de {mail.zile(license.TRIAL_DAYS)} și pașii de "
                       f"instalare.")
    return _public(title, f"<div class='card'><h1>{esc(title)}</h1><p>{esc(text)}</p></div>")


# ---------- подтверждение ящика клиники (emailconf.py): публичная страница ссылки ----------

CONFIRM_STATES = {
    "ask": ("Confirmați adresa de e-mail", ""),
    "done": ("Adresa de e-mail este confirmată",
             "Mulțumim. Pe această adresă vin codurile pentru un calculator nou, intrarea în contul clinicii și "
             "notele de plată. Programul afișează confirmarea în cel mult o zi; pe pagina Setări › Licența "
             "o vedeți imediat după „Verifică acum”."),
    "already": ("Adresa este deja confirmată", "Nu mai trebuie făcut nimic. Puteți închide această filă."),
    "dead": ("Linkul nu mai este valabil",
             "Linkul a expirat, a fost deja folosit sau adresa clinicii s-a schimbat între timp. Cereți un "
             "link nou din program: Setări › Licența › „Retrimite”."),
}


def confirm_page(state: str, clinic: str = "", email: str = "", token: str = "") -> str:
    """`ask` — кнопка POST (GET ничего не пишет: почтовые сканеры открывают ссылки сами);
    остальные — итог словами. Ключ ссылки — только в action формы."""
    title, text = CONFIRM_STATES.get(state, CONFIRM_STATES["dead"])
    if state == "ask":
        inner = (f"<div class='card'><h1>{esc(title)}</h1>"
                 f"<p>Confirmați că <b>{esc(email)}</b> este adresa de e-mail a clinicii <b>{esc(clinic)}</b> "
                 f"la DentPilot.</p><p>{esc(mail.CONFIRM_WHY)}</p>"
                 f"<form method='post' action='{emailconf.PAGE}/{esc(token)}'>"
                 f"<button class='primary'>Confirmă adresa</button></form></div>")
    else:
        inner = f"<div class='card'><h1>{esc(title)}</h1><p>{esc(text)}</p></div>"
    return _public(title, inner)


def _ts(s):
    from . import db
    return db.parse_ts(s)


def _pay_tag(status: str) -> str:
    cls, text = PAY_RU.get(status, ("mute", status))
    return f"<span class='tag {cls}'>{esc(text)}</span>"


def _card_cell(p) -> str:
    """Карта (L12): ссылка maib и последние слова maib о платеже."""
    if not p["provider_id"]:
        return ""
    words = esc(p["provider_status"] or "ссылка выслана, ответа maib ещё нет")
    return (f"<br><a href='{esc(p['pay_url'] or '#')}' target='_blank' rel='noopener'>ссылка maib</a>"
            f" <span class='muted'>{words}</span>")


def _term(p) -> str:
    """Предмет ноты: срок абонемента, пакет SMS или год имени (payments.kind, S3)."""
    kind = p["kind"] if "kind" in p.keys() else "license"
    if kind == "sms":
        return f"SMS ×{p['sms_units']}"
    if kind == "sms_name":
        return "имя SMS, год"
    if kind == "cabinet":
        return "абонементы клиник кабинета (общая нота)"
    tier = p["tier"] if "tier" in p.keys() else None
    if kind == "copie":
        return f"телефоны до {p['copie']} чел., {_short(tier)}, остаток до {_d(p['copie_to'])}"
    more = f" + телефоны до {p['copie']} чел." if "copie" in p.keys() and p["copie"] else ""
    return f"{p['months']} мес.{(' · ' + tiers.NAME[tier].split()[-1]) if tier in tiers.TIERS else ''}{more}"


def _receipt_link(p) -> str:
    """Cont de plată оплаченного платежа: ссылка в новое окно; у неоплаченного ничего."""
    if p["status"] != "paid":
        return ""
    return (f" · <a href='/admin/payments/{p['id']}/cont.pdf' target='_blank' rel='noopener' "
            f"title='Cont de plată с отметкой achitat — то, что ушло клинике вложением'>cont PDF</a>")


def _payment_rows(rows: list, with_clinic: bool = False) -> str:
    out = []
    for p in rows:
        actions = ""
        if p["status"] == "pending":
            actions = (f"<form method='post' action='/admin/payments/{p['id']}/confirm'>"
                       f"<button class='primary'>Подтвердить</button></form>"
                       f"<form method='post' action='/admin/payments/{p['id']}/mail'>"
                       f"<button title='Письмо с нотой и реквизитами ещё раз — та же нота, тот же reference'>Письмо</button></form>")
            if p["provider_id"]:
                actions += (f"<form method='post' action='/admin/payments/{p['id']}/check'>"
                            f"<button title='Спросить maib о статусе'>Проверить</button></form>")
            if maib.enabled():
                actions += (f"<form method='post' action='/admin/payments/{p['id']}/link'>"
                            f"<button title='Ссылка на оплату картой к этому же reference'>"
                            f"{'Новая ссылка' if p['provider_id'] else 'Ссылка на карту'}</button></form>")
            # отказ — с причиной, за кнопкой и последним: раскрывшись, он не сдвигает соседние кнопки
            actions += _drop("Отклонить", f"<form method='post' action='/admin/payments/{p['id']}/reject' class='actions'>"
                                          f"<input name='reason' placeholder='причина'>"
                                          f"<button>Отклонить ноту</button></form>")
            actions = f"<div class='actions'>{actions}</div>"
        elif p["status"] in ("paid", "rejected"):
            # второй перевод по той же ноте не теряем — следующий период; за кнопкой: строка
            # истории не держит открытую форму
            again = ("записать его. Срока у такой ноты нет: если эти дни уже оплачены или прошли, появится строка «вернуть»."
                     if (p["kind"] or "license") == "copie" else "зачесть его следующим периодом, с новым reference, файлом и письмом.")
            actions = _drop("Пришёл ещё перевод",
                            f"<p class='muted'>По этой ноте пришёл ещё один перевод: {again}</p>"
                            f"<form method='post' action='/admin/payments/{p['id']}/repeat' class='actions'>"
                            f"<label class='chk' style='margin:0'><input type='checkbox' name='sure' value='1' required> "
                            f"перевод пришёл</label> <button>Зачесть повторный перевод</button></form>")
        clinic_td = (f"<td><a href='/admin/clinics/{esc(p['clinic_id'])}'>{esc(p['clinic'])}</a></td>"
                     if with_clinic else "")
        out.append(f"<tr><td class='mono'>{esc(p['reference'])}</td>{clinic_td}"
                   f"<td>{p['amount']} {esc(p['currency'])}</td><td>{_term(p)}</td>"
                   f"<td>{esc(p['created_at'][:10])}</td><td>{_pay_tag(p['status'])}"
                   f"{(' · ' + esc(p['paid_at'][:10])) if p['paid_at'] else ''}"
                   f"{(' · ' + esc(p['confirmed_by'])) if p['confirmed_by'] and p['status'] == 'paid' else ''}"
                   f"{(' · ' + ('картой' if p['paid_via'] == 'card' else 'переводом')) if p['status'] == 'paid' and p['paid_via'] else ''}"
                   f"{_receipt_link(p)}{_card_cell(p)}</td><td>{actions}</td></tr>")
    return "".join(out)


def pay_page(ok: bool, p=None, opt: str = "") -> str:
    """Возврат из maib: редирект не истина о платеже — «plătită», только если сервер уже закрыл ноту; `opt` — routes_pay._optiunea."""
    # после оплаты — по виду ноты: у пакета SMS и у имени срока нет, «termenul se prelungește» им неправда
    kind = (p["kind"] or "license") if p is not None else "license"
    if kind in mail.SMS_DONE:
        after = (mail.SMS_DONE[kind] + (", programul DentPilot preia singur noul sold când are acces la internet"
                                         if kind == "sms" else ""))
        again = ("din contul clinicii (fila „Abonament și plăți”)" if kind == "copie" else
                 "din contul clinicii (fila SMS), din program (Setări › SMS)")
    else:
        after = "termenul se prelungește automat, programul DentPilot îl preia singur când are acces la internet"
        again = "din program („Plătește acum”)"
    if ok:
        title, sub, text = ("Mulțumim!", "plata a fost transmisă către bancă",
                            f"Banca ne confirmă plata de obicei în câteva minute. După confirmare {after}, "
                            f"iar confirmarea și contul de plată (PDF) vin pe e-mailul clinicii.")
    else:
        title, sub, text = ("Plata nu a reușit", "banca nu a confirmat plata",
                            f"Banca nu a confirmat plata, banii nu au fost retrași. Puteți încerca din nou {again} "
                            f"sau din e-mailul cu nota de plată, ori plăti prin transfer bancar cu "
                            f"referința din aceeași notă.")
    details = ""
    if p is not None:
        # № заказа, что оплачивается, сумма, дата, поставщик и сайт — требование maib к странице возврата
        paid = p["status"] == "paid"
        when = _ro(p["paid_at"]) if paid else sms.local(datetime.now(timezone.utc)).strftime("%d.%m.%Y")
        state = ("<span class='tag ok'>plătită — confirmată de bancă</span>" if paid
                 else "<span class='tag warn'>în curs de confirmare</span>" if ok
                 else "<span class='tag bad'>neplătită</span>")
        seller = ", ".join(x for x in (config.BANK["beneficiary"], "antreprenor independent") if x)
        what = pay.subject(p)
        details = (f"<dl class='ok-list'><dt>Comanda nr.</dt><dd class='mono'>{esc(p['reference'])}</dd>"
                   f"<dt>Ce plătiți</dt><dd>{esc(what[:1].upper() + what[1:])}</dd>"
                   f"<dt>Suma</dt><dd>{_mdl(p['amount'])} {esc(p['currency'] or 'MDL')}</dd>"
                   f"<dt>Data</dt><dd>{when}</dd><dt>Starea</dt><dd>{state}</dd>"
                   f"<dt>Furnizor</dt><dd class='plain'>{esc(seller)} · "
                   f"{esc(config.SITE_URL.rstrip('/').split('//', 1)[-1])}</dd></dl>"
                   f"<p class='muted' style='margin:0'>Păstrați numărul comenzii: după el găsim plata la orice "
                   f"întrebare.</p>")
        if paid and ok:
            text = (f"Plata a fost confirmată de bancă: {after}, iar confirmarea și contul de plată (PDF) vin pe "
                    f"e-mailul clinicii.")
        if opt == "inapoi":
            text = ("Plata a fost confirmată de bancă, dar nu a adăugat nimic: perioada era deja plătită sau s-a încheiat. "
                    "Vă întoarcem toată suma în cel mult 14 zile.")
        elif opt:
            text = (f"Opțiunea este plătită până la {_ro(p['copie_to'])}.{' ' + mail.OPT_PORNITI if opt == 'off' else ''} "
                    f"Confirmarea și contul de plată (PDF) vin pe e-mailul clinicii.")
    inner = (f"<div class='card narrow'>{_chead('shield' if ok else 'clock', esc(title), esc(sub))}"
             f"<p style='margin:0'>{esc(text)}</p>{details}</div>")
    return _cont_shell("Plata cu cardul", inner, eyebrow="DentPilot · plata online")


_MONTHS_RU = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь",
              "октябрь", "ноябрь", "декабрь")
_MONTHS_IN = ("январе", "феврале", "марте", "апреле", "мае", "июне", "июле", "августе", "сентябре",
              "октябре", "ноябре", "декабре")


def _month_ru(ym: str, where: bool = False) -> str:
    """'2026-10' → «Октябрь 2026», с where — «октябре 2026» (после «в»)."""
    y, m = ym.split("-")
    return f"{_MONTHS_IN[int(m) - 1]} {y}" if where else f"{_MONTHS_RU[int(m) - 1].capitalize()} {y}"


def _plural(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return one
    return few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def payments_page(rows: list, user: str, msg: str = "", paid: list = (), month: str = "", months: list = (),
                  rejected: list = (), names: int = 0) -> str:
    """Платежи: ждут подтверждения, оплачены по месяцам с суммой, отклонены с причиной из журнала."""
    rows, paid, rejected = list(rows), list(paid), list(rejected)
    trs = _payment_rows(rows, with_clinic=True) or "<tr><td colspan='7' class='muted'>Ожидающих платежей нет</td></tr>"
    wait = (f"<div class='card'>{_chead('card', f'В ожидании: {len(rows)}', 'подтверждение продлевает срок и выдаёт файл; письмо клинике уходит само')}"
            f"<table><tr><th>Reference</th><th>Клиника</th><th>Сумма</th><th>Срок</th>"
            f"<th>Создан</th><th>Состояние</th><th></th></tr>{trs}</table></div>")
    sums: dict[str, int] = {}
    for p in paid:
        sums[p["currency"]] = sums.get(p["currency"], 0) + p["amount"]
    total = " + ".join(f"{v} {esc(k)}" for k, v in sums.items()) or "0 MDL"
    prows = "".join(
        f"<tr><td class='mono'>{esc(p['reference'])}</td>"
        f"<td><a href='/admin/clinics/{esc(p['clinic_id'])}'>{esc(p['clinic'])}</a></td>"
        f"<td>{_term(p)}</td><td>{p['amount']} {esc(p['currency'])}</td><td>{_d(p['paid_at'])}</td>"
        f"<td>{'картой' if p['paid_via'] == 'card' else 'переводом'}</td>"
        f"<td>{_receipt_link(p).removeprefix(' · ')}</td></tr>" for p in paid)
    paid_html = ""
    if month:
        chips = _chips([(m, _month_ru(m), f"/admin/payments?month={m}#paid") for m in months], month)
        paid_html = (f"{chips}<p class='tot'>Пришло в {_month_ru(month, where=True)}: <b>{total}</b> · "
                     f"{len(paid)} {_plural(len(paid), 'платёж', 'платежа', 'платежей')}</p>"
                     f"<div class='card'><table><tr><th>Reference</th><th>Клиника</th><th>За что</th><th>Сумма</th>"
                     f"<th>Оплачено</th><th>Как</th><th>Документ</th></tr>"
                     f"{prows or '<tr><td colspan=7 class=muted>В этом месяце оплат не было</td></tr>'}</table></div>")
    rrows = "".join(
        f"<tr><td class='mono'>{esc(p['reference'])}</td>"
        f"<td><a href='/admin/clinics/{esc(p['clinic_id'])}'>{esc(p['clinic'])}</a></td>"
        f"<td>{_term(p)}</td><td>{p['amount']} {esc(p['currency'])}</td><td>{_d(p['created_at'])}</td>"
        f"<td>{esc((p['why'] or '').split(': ', 1)[-1] or '—')}</td></tr>" for p in rejected)
    rej_html = (f"<div class='card'><table><tr><th>Reference</th><th>Клиника</th><th>За что</th><th>Сумма</th>"
                f"<th>Выставлена</th><th>Причина</th></tr>"
                f"{rrows or '<tr><td colspan=6 class=muted>Отклонённых нот нет</td></tr>'}</table></div>")
    body = _tabbed([("wait", "Ждут подтверждения", wait, len(rows)), ("paid", "Оплачены", paid_html, 0),
                    ("rejected", f"Отклонены <span class='c'>{len(rejected)}</span>", rej_html, 0)])
    return page("Платежи", body, user, msg, pending=len(rows), active="payments", names=names,
                lead="Ноты, которые ждут перевода, и всё, что уже оплачено.")


def _reminder_rows(rows: list) -> str:
    return "".join(f"<tr><td>{esc(KIND_RU.get(r['kind'], r['kind']))}</td><td>{_d(r['period'])}</td>"
                   f"<td>{esc(r['sent_at'][:16].replace('T', ' '))}</td></tr>" for r in rows)


def audit_page(rows: list, user: str, msg: str = "", pending: int = 0, kind: str = "",
               by_what: dict | None = None, names: int = 0) -> str:
    """Журнал: события словами, фильтры по разделам (?kind=pay) с числами по всему журналу."""
    out = []
    for a in rows:
        who = (f"<a href='/admin/clinics/{esc(a['clinic_id'])}'>{esc(a['clinic'] or a['clinic_id'])}</a>"
               if a["clinic_id"] else "—")
        out.append(f"<tr><td class='mono'>{esc(a['at'][:16].replace('T', ' '))}</td><td>{esc(a['who'])}</td>"
                   f"<td>{_what(a['what'])}</td><td style='min-width:150px'>{who}</td><td>{esc(a['detail'])}</td></tr>")
    trs = "".join(out)
    chips = _journal_chips(by_what or {}, kind, lambda k: f"/admin/audit?kind={k}" if k else "/admin/audit")
    body = (f"{chips}<div class='card'>{_chead('clock', 'Последние события', 'кто что сделал — выдачи, платежи, входы, коды; последние 200')}"
            f"<table><tr><th>Когда (UTC)</th><th>Кто</th><th>Что</th><th>Клиника</th>"
            f"<th>Подробности</th></tr>{trs or '<tr><td colspan=5 class=muted>пусто</td></tr>'}</table></div>")
    return page("Журнал", body, user, msg, pending=pending, active="audit", names=names)


def _device_rows(devices: list, latest: str = "") -> str:
    from . import fleet
    out = []
    for d in devices:
        tags = ""
        if d["version"] and latest and fleet.behind(d["version"], latest):
            tags += " <span class='tag warn'>отстаёт</span>"
        out.append(f"<tr><td class='mono'>{esc(d['id'])}</td><td>{esc(d['version'] or '—')}{tags}</td>"
                   f"<td>{esc(d['channel'] or '—')}</td><td>{esc(d['os'] or '—')}</td>"
                   f"<td>{esc((d['first_seen_at'] or '')[:10])}</td>"
                   f"<td>{esc((d['last_seen_at'] or '')[:16].replace('T', ' '))}</td>"
                   f"<td>{d['last_seq'] if d['last_seq'] is not None else '—'}</td></tr>")
    return "".join(out)


def _multi_tag(n: int) -> str:
    """Подсказка флота: у клиники больше одного активного компьютера за 30 дней."""
    if n < 2:
        return ""
    return (f" <span class='tag warn' title='возможно, второй пункт на одной лицензии: у одного места работы "
            f"обычно один компьютер с программой, остальные ходят к нему по сети'>{n} активных за 30 дн.</span>")


def fleet_page(rep: dict, user: str, msg: str = "", pending: int = 0, names: int = 0) -> str:
    """Флот: все компьютеры, кто отстал от выпуска, кто молчит неделю."""
    c = rep["counts"]
    latest = rep["latest"]
    head = (f"<p style='margin:0 0 4px'>Последний выпуск: <b>{esc(latest) or 'API GitHub не ответил'}</b>"
            f" · компьютеров {c['devices']} у {c['clinics']} клиник · отстают {c['behind']}"
            f" · молчат дольше недели {c['silent']}"
            f" · клиник с 2+ активными за 30 дн.: {c.get('multi_clinics', 0)}</p>"
            f"<p class='muted' style='margin:0 0 16px'>Программа называет себя при каждом запросе файла (раз в сутки) "
            f"и при активации; сервер только слушает. JSON того же: <a href='/admin/api/fleet'>/admin/api/fleet</a>.</p>")

    def table(devices: list, empty: str) -> str:
        rows = []
        for d in devices:
            tags = (" <span class='tag warn'>отстаёт</span>" if d["behind"] else "") + \
                   (" <span class='tag bad'>молчит</span>" if d["silent"] else "")
            rows.append(f"<tr><td><a href='/admin/clinics/{esc(d['clinic_id'])}'>{esc(d['clinic'])}</a> {_tag(d['state'])}"
                        f"{_multi_tag(d.get('clinic_active', 0))}</td>"
                        f"<td class='mono'>{esc(d['device'])}</td><td>{esc(d['version'] or '—')}{tags}</td>"
                        f"<td>{esc(d['channel'] or '—')}</td><td>{esc(d['os'] or '—')}</td>"
                        f"<td>{esc((d['last_seen_at'] or '')[:16].replace('T', ' '))}"
                        f"{(' <span class=muted>(' + str(d['silent_days']) + ' дн.)</span>') if d['silent_days'] else ''}</td>"
                        f"<td>{d['last_seq'] if d['last_seq'] is not None else '—'}</td></tr>")
        return (f"<div class='card'><table><tr><th>Клиника</th><th>Компьютер</th><th>Версия</th><th>Канал</th>"
                f"<th>Windows</th><th>Последняя связь (UTC)</th><th>Файл у программы</th></tr>"
                f"{''.join(rows) or '<tr><td colspan=7 class=muted>' + empty + '</td></tr>'}</table></div>")
    devs = rep["devices"]
    behind = [d for d in devs if d["behind"]]
    silent = [d for d in devs if d["silent"]]
    multi = [d for d in devs if d.get("multi")]
    why = ("<p class='muted' style='margin:0 0 12px'>У одного места работы обычно один компьютер с программой — "
           "остальные ходят к нему по сети. Два и больше активных за 30 дней у одной клиники — повод спросить, "
           "не второй ли это пункт на одной лицензии (филиал — своя клиника в кабинете). Только подсказка: "
           "ничего не запрещается.</p>")
    body = head + _tabbed([
        ("all", f"Все компьютеры <span class='c'>{len(devs)}</span>",
         table(devs, "Ни один компьютер ещё не выходил на связь"), 0),
        ("behind", "Отстают от выпуска", table(behind, "Все на последнем выпуске"), len(behind)),
        ("silent", "Молчат больше недели", table(silent, "Все выходили на связь за последнюю неделю"), len(silent)),
        ("multi", "Несколько компьютеров", why + table(multi, "Ни у одной клиники нет двух активных компьютеров"),
         rep["counts"].get("multi_clinics", 0))])
    return page("Флот", body, user, msg, pending=pending, active="fleet", names=names,
                lead="Кто на какой версии и когда программа выходила на связь в последний раз.")


SENDER_RU = {"none": ("mute", "имени нет"), "requested": ("warn", "заявка"), "submitted": ("warn", "подано в sms.md"),
             "active": ("ok", "одобрено"), "rejected": ("bad", "отказ")}
SMS_STATE_RU = {"delivered": "доставлено", "undelivered": "не доставлено", "failed": "отказ оператора (10)",
                "rejected": "отказ оператора (11)", "refused": "отказ sms.md", "retry": "sms.md: не сейчас",
                "unanswered": "sms.md не ответил", "queued": "в очереди", "sent": "у оператора", "unknown": "неизвестно"}
LEDGER_RU = {"pack": "пакет", "send": "отправка", "refund": "возврат", "bonus": "бонус", "fix": "правка", "expire": "сгорело"}


# год одобренного имени, от которого SMS не идут (sms.name_year)
YEAR_RU = {sms.Y_UNPAID: "год имени не оплачен", sms.Y_OVER: "год имени кончился"}


def _sender_tag(state: str) -> str:
    cls, text = SENDER_RU.get(state, ("mute", state))
    return f"<span class='tag {cls}'>{esc(text)}</span>"


def _year_tag(i: dict) -> str:
    """Метка года имени у заявки и одобренного имени: оплачен вперёд — спокойно, не оплачен или
    кончился — заметно: одобренное имя без года не работает, SMS идут от общего."""
    if i["sender_state"] not in ("requested", "submitted", "active"):
        return ""
    year = i["name_year"]
    if year == sms.Y_FREE:
        return f" · имя (до 11 знаков) входит в Premium на год до {esc((i.get('name_free') or '')[:10])}"
    if year == sms.Y_PREPAID:
        return f" · оплачено лет: {i['sender_prepaid']}"
    if year == sms.Y_ON:
        return f" · год оплачен до {esc((i['sender_until'] or '')[:10])}"
    when = f" {esc((i['sender_until'] or '')[:10])}" if year == sms.Y_OVER else ""
    return f" <span class='tag bad'>{YEAR_RU[year]}{when}</span>"


def _period_links(rep: dict) -> str:
    """Период — кнопки одного вида: сегодня / 7 дней / месяц; свой — за кнопкой (форма GET)."""
    p = rep["period"]
    form = (f"<form method='get' action='/admin/sms' class='actions'>"
            f"<input type='hidden' name='period' value='custom'>"
            f"<input type='date' name='from' value='{esc(p['from'])}' style='width:160px'>"
            f"<input type='date' name='to' value='{esc(p['to'])}' style='width:160px'>"
            f"<button>Показать</button></form>")
    chips = _chips([(k, t, f"/admin/sms?period={k}") for k, t in
                    (("today", "Сегодня"), ("week", "7 дней"), ("month", "Месяц"))], p["kind"])
    return chips[:-len("</div>")] + _drop("Свой период", form, primary=p["kind"] == "custom") + "</div>"


def _sender_actions(i: dict) -> str:
    """Шаги администратора по имени (очередь раздела SMS): заявление → подано → отказ."""
    cid = esc(i["clinic_id"])
    out = []
    if i.get("sender_paper_file"):
        out.append(f"<a class='btn' href='/admin/clinics/{cid}/sms/cerere.pdf' "
                   f"title='Подписанное заявление, загруженное клиникой в кабинете'>Заявление клиники (PDF)</a>")
    if i["sender_state"] == "requested":
        if not i["sender_paper"]:
            out.append(f"<form method='post' action='/admin/clinics/{cid}/sms'><input type='hidden' name='action' value='paper'>"
                       f"<button title='Подписанное заявление клиники у меня'>Заявление получено</button></form>")
        else:
            out.append(f"<form method='post' action='/admin/clinics/{cid}/sms'><input type='hidden' name='action' value='submitted'>"
                       f"<button class='primary' title='Имя подано в кабинете sms.md'>Подано в sms.md</button></form>")
    if i["sender_state"] in ("requested", "submitted", "active"):
        out.append(_drop("Отказ", f"<form method='post' action='/admin/clinics/{cid}/sms' class='actions'>"
                                  f"<input type='hidden' name='action' value='rejected'>"
                                  f"<input name='note' placeholder='причина отказа' required><button>Записать отказ</button></form>"))
    return f"<div class='actions'>{''.join(out)}</div>" if out else ""


def sms_page(rep: dict, user: str, msg: str = "", pending: int = 0) -> str:
    """Модуль «SMS»: сводка за период, имена на подачу, сбои, выгрузка и тестовая SMS."""
    t, c = rep["totals"], rep["counts"]
    p = rep["period"]
    bal = (f"<b>{esc(rep['smsmd_balance'])} MDL</b>" if rep["smsmd_balance"] is not None else
           ("<span class='tag bad'>баланс не получен</span>" if rep["configured"] else "<span class='tag mute'>DP_SMSMD_TOKEN пуст</span>"))
    offered = ("всем клиникам (DP_SMS_OFFERED=1)" if rep["offered_all"] else
               f"только пилотам ({sum(1 for i in rep['clinics'] if i['pilot'])}) — DP_SMS_OFFERED пуст")
    tiles = ("<div class='tiles'>"
             + _stat("Отправлено", str(t["sent"]),
                     f"доставлено {t['delivered']} · не доставлено {t['undelivered']} · отказ {t['refused']} · в пути {t['pending']}")
             + _stat("Потрачено", f"<b>{t['spent']}</b> сегм.", f"куплено {t['packs']} пакетов на {t['pack_units']} SMS")
             + _stat("Должны клиникам", f"<b>{rep['owed']}</b> сегм.",
                     f"продано и не потрачено ≈ {esc(rep['owed_mdl'])} MDL по {esc(rep['segment_cost'])}")
             + _stat("Баланс sms.md", bal, "сколько у нас осталось в sms.md")
             + "</div>")
    rows = []
    for i in rep["clinics"]:
        flags = ("" if i["enabled"] else " <span class='tag bad'>выкл.</span>") + \
                (" <span class='tag ok'>пилот</span>" if i["pilot"] and not rep["offered_all"] else "")
        rows.append(f"<tr><td><a href='/admin/clinics/{esc(i['clinic_id'])}'>{esc(i['clinic'])}</a> {_tag(i['state'])}{flags}</td>"
                    f"<td>{esc(i['from'] or '—')}{(' ' + _sender_tag(i['sender_state'])) if i['sender'] else ''}"
                    f"{_year_tag(i) if i['sender_state'] == 'active' and i['name_year'] in YEAR_RU else ''}</td>"
                    f"<td><b>{i['balance']}</b></td><td>{i['sent']}</td><td>{i['delivered']}</td>"
                    f"<td>{i['undelivered'] + i['refused']}</td><td>{i['spent']}</td>"
                    f"<td>{i['used_today']} / {i['daily_cap']}</td></tr>")
    total = (f"<tr><td><b>Итого</b></td><td></td><td><b>{t['balance']}</b></td><td><b>{t['sent']}</b></td><td>{t['delivered']}</td>"
             f"<td>{t['undelivered'] + t['refused']}</td><td><b>{t['spent']}</b></td><td></td></tr>") if rows else ""
    period = f"период {esc(p['from'])} — {esc(p['to'])}, сутки по Кишинёву; сортировка по расходу; пакеты, «в пути» и последняя отправка — в Excel"
    table = (f"<div class='card'>{_chead('message', 'По клиникам', period)}"
             f"<table><tr><th>Клиника</th><th>От имени</th><th>Остаток</th><th>Отправлено</th>"
             f"<th>Доставлено</th><th>Сбои</th><th>Потрачено, сегм.</th><th>Сегодня / потолок</th></tr>"
             f"{''.join(rows) or '<tr><td colspan=8 class=muted>Ни одна клиника ещё не спрашивала про SMS</td></tr>'}{total}</table></div>")
    note = (f"<p class='muted' style='margin:0'>Счетов {c['clinics']}, включено {c['enabled']}; пакет предложен {esc(offered)}. "
            f"Номеров пациентов и текстов SMS на сервере нет — видно, сколько, а не кому. "
            f"JSON того же: <a href='/admin/api/sms?period={esc(p['kind'])}&from={esc(p['from'])}&to={esc(p['to'])}'>/admin/api/sms</a>.</p>")
    summary = _period_links(rep) + tiles + offer_stop_card(rep["offer_stop"]) + table + note
    if rep["queue"]:
        qrows = "".join(
            f"<tr><td><a href='/admin/clinics/{esc(i['clinic_id'])}'>{esc(i['clinic'])}</a></td>"
            f"<td><b>{esc(i['sender'])}</b> {_sender_tag(i['sender_state'])}"
            + (" <span class='tag'>заявление есть</span>" if i["sender_paper"] else " <span class='tag mute'>без заявления</span>")
            + _year_tag(i)
            + f"</td><td>{_sender_actions(i)}</td></tr>" for i in rep["queue"])
        queue = (f"<div class='card alert'>{_chead('inbox', f'Имена на подачу ({len(rep[chr(113) + chr(117) + chr(101) + chr(117) + chr(101)])})', 'заявка → заявление получено → подано в кабинете sms.md → одобрение читает сервер сам (ежедневная задача или кнопка «Сверить»)', _sync_btn(rep))}"
                 f"<table><tr><th>Клиника</th><th>Имя</th><th></th></tr>{qrows}</table></div>")
    else:
        sync = _sync_btn(rep)
        queue = "<div class='calm'>Имён на подачу нет</div>" + (f"<div class='acts'>{sync}</div>" if sync else "")
    if rep["idle"]:
        irows = "".join(
            f"<tr><td><a href='/admin/clinics/{esc(i['clinic_id'])}#sms'>{esc(i['clinic'])}</a></td>"
            f"<td><b>{esc(i['sender'])}</b> {_sender_tag(i['sender_state'])}{_year_tag(i)}</td>"
            f"<td>SMS идут от «{esc(i['from'] or '—')}»</td></tr>" for i in rep["idle"])
        queue += (f"<div class='card'>{_chead('bell', f'Одобрено, но не работает ({len(rep[chr(105) + chr(100) + chr(108) + chr(101)])})', 'имя одобрено у sms.md, а год не оплачен или кончился: SMS клиники уходят от общего имени; клинике об этом ушло письмо')}"
                  f"<table><tr><th>Клиника</th><th>Имя</th><th></th></tr>{irows}</table></div>")
    frows = "".join(f"<tr><td>{esc(SMS_STATE_RU.get(f['reason'].split(':')[0], f['reason'].split(':')[0]))}"
                    f"{esc(f['reason'][len(f['reason'].split(':')[0]):])}</td><td>{f['count']}</td><td>{f['clinics']}</td></tr>"
                    for f in rep["failures"])
    fail = (f"<div class='card'>{_chead('bell', 'Сбои за период', f'по причинам: статус оператора или код отказа sms.md; период {esc(p[chr(102) + chr(114) + chr(111) + chr(109)])} — {esc(p[chr(116) + chr(111)])} (выбирается на «Сводке»)')}"
            f"<table><tr><th>Причина</th><th>SMS</th><th>Клиник</th></tr>"
            f"{frows or '<tr><td colspan=3 class=muted>Сбоев нет</td></tr>'}</table></div>")
    month = p["from"][:7]
    tools = (f"<div class='card'>{_chead('file', 'Excel за месяц', 'для сверки с фактурой sms.md: по клиникам, без номеров и текстов')}"
             f"<form method='get' action='/admin/sms/export.xlsx' class='actions'>"
             f"<input type='month' name='month' value='{esc(month)}' style='width:170px'><button>Скачать Excel</button></form></div>"
             f"<div class='card'>{_chead('message', 'Тестовая SMS себе', 'одна SMS от общего имени DentPilot, мимо пакетов клиник; номер на диск не пишется')}"
             f"<form method='post' action='/admin/sms/test' class='actions'><input name='to' placeholder='069 123 456' required>"
             f"<button>Тестовая SMS себе</button></form></div>")
    nfail = sum(f["count"] for f in rep["failures"])
    body = _tabbed([("summary", "Сводка", summary, 0), ("names", "Имена на подачу", queue, c["queue"]),
                    ("failures", f"Сбои <span class='c'>{nfail}</span>", fail, 0),
                    ("tools", "Выгрузка и тест", tools, 0)])
    return page("SMS", body, user, msg, pending=pending, active="sms",
                names=c["queue"], lead="Кто сколько отправил, остатки, имена отправителей и сбои — по всем клиникам.")


def _sync_btn(rep: dict) -> str:
    return (f"<form method='post' action='/admin/sms/sync' style='margin:0'>"
            f"<button title='GET /v3/sender-aliases: подано → одобрено или отказ'>Сверить имена с sms.md</button></form>"
            if rep["configured"] else "")


def _sender_card(c, det: dict) -> str:
    """Имя отправителя шагами и кнопка следующего; имя общее на кабинет — у филиала ссылка на главную."""
    if det.get("name_from"):
        return (f"<div class='card'>{_chead('message', 'Имя отправителя', 'общее на клиники кабинета')}"
                f"<p style='margin:0'>SMS этой клиники уходят от «{esc(det['from'] or '—')}» — имени главной клиники "
                f"кабинета, <a href='/admin/clinics/{esc(det['name_from'])}#sms'>{esc(det['name_from_name'])}</a>: "
                f"заявка, заявление и оплаченный год — там.</p></div>")
    cid = esc(c["id"])
    act = f"/admin/clinics/{cid}/sms"
    state, name = det["sender_state"], det["sender"]
    other = _drop("Другое имя" if name else "Заявка на имя",
                  f"<p class='muted'>Латиница и цифры, до 11 знаков; заявка ставит имя в очередь на подачу.</p>"
                  f"<form method='post' action='{act}' class='actions'><input type='hidden' name='action' value='request'>"
                  f"<input name='name' value='{esc(name or det['suggest'])}' maxlength='11'><button>Заявка на имя</button></form>",
                  primary=state in ("none", "rejected"))
    if state in ("none", "rejected") or not name:
        why = (f"«{esc(name)}» — {_sender_tag(state)}{(' · ' + esc(det['sender_note'])) if det['sender_note'] else ''}. "
               if state == "rejected" else "")
        sender_now = esc(det["from"] or "—")
        return (f"<div class='card'>{_chead('message', 'Имя отправителя', why + 'Своего имени нет: SMS идут от «' + sender_now + '»')}"
                f"<div class='acts' style='margin:0'>{other}</div></div>")
    paper, sub_ok, active = det["sender_paper"], state in ("submitted", "active"), state == "active"
    steps = (("Заявка", "done"), ("Заявление клиники", "done" if paper or sub_ok else "cur"),
             ("Подано в sms.md", "done" if sub_ok else ("cur" if paper else "")),
             ("Одобрено", "done" if active else ("cur" if state == "submitted" else "")))
    flow = "<ol class='flow'>" + "".join(f"<li class='{k}'><i></i>{t}</li>" for t, k in steps) + "</ol>"
    info = []
    if det["sender_paper_file"]:
        info.append("заявление загружено клиникой")
    elif paper:
        info.append("заявление получено")
    year = _year_tag(det)
    if det["sender_note"]:
        info.append(esc(det["sender_note"]))
    nxt = ""
    if state == "requested" and not paper:
        nxt = (f"<form method='post' action='{act}'><input type='hidden' name='action' value='paper'>"
               f"<button class='primary' title='Подписанное заявление клиники у меня'>Заявление получено</button></form>")
    elif state == "requested":
        nxt = (f"<form method='post' action='{act}'><input type='hidden' name='action' value='submitted'>"
               f"<button class='primary' title='Имя подано в кабинете sms.md'>Подано в sms.md</button></form>")
    pdf = (f"<a class='btn' href='/admin/clinics/{cid}/sms/cerere.pdf' "
           f"title='Подписанное заявление, загруженное клиникой в кабинете'>Заявление клиники (PDF)</a>"
           if det["sender_paper_file"] else "")
    refuse = _drop("Отказ", f"<form method='post' action='{act}' class='actions'><input type='hidden' name='action' value='rejected'>"
                            f"<input name='note' placeholder='причина отказа' required><button>Записать отказ</button></form>")
    waiting = state in ("requested", "submitted")
    sub = (f"{_sender_tag(state)}{year}{(' · ' + ' · '.join(info)) if info else ''}"
           + (" · одобрение читает сервер сам (ежедневная задача или «Сверить» в разделе SMS)" if state == "submitted" else "")
           + (f" · SMS идут от «{esc(det['from'] or '—')}»" if active and det["name_year"] in YEAR_RU else ""))
    return (f"<div class='card{' alert' if waiting else ''}'>{_chead('message', f'Имя отправителя «{esc(name)}»', sub)}"
            f"{flow}<div class='acts' style='margin:0'>{nxt}{pdf}{refuse}{other}</div></div>")


# Стоп-кран Premium (offerstop.py): подсказка кнопки «Остановить» — что сделает программа
OFFER_ROWS = (("sms", "SMS о местах", "Premium · «освободилось место»"),
              ("auto", "Mutare automată", "Premium · перенос по нажатию пациента"))
OFFER_TIP = {
    "sms": "Новых SMS о месте нет (link_stop / sms_stop); живые ссылки доживают до своих итогов; места идут стойке "
           "строкой. Программа узнаёт за ≤ 20 с, выпуска не нужно",
    "auto": "Нажатие «Vreau acest loc» не переносит само — просьба идёт стойке строкой «Mută», как без галочки. "
            "Программа узнаёт за ≤ 20 с",
}


def _offer_rows(stops: dict, act: str, common: dict | None = None) -> str:
    """Строки стоп-крана: `stops` — время остановки по строке (None — работает); `common` — общий кран, если
    строки рисуются в карточке клиники (видно, откуда остановка, и своё состояние)."""
    out = []
    for key, label, sub in OFFER_ROWS:
        at = stops.get(key)
        if common is not None and common.get(key):
            state = ("<span class='tag bad'>остановлено для всех клиник</span> <a href='/admin/sms'>SMS › Сводка</a> "
                     f"<span class='muted'>· своё: {'остановлено' if at else 'работает'}</span>")
        elif at:
            since = sms.local(datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc))
            state = f"<span class='tag bad'>остановлено</span> <span class='muted'>с {since:%d.%m, %H:%M}</span>"
        else:
            state = "работает"
        btn = (f"<form method='post' action='{act}'><input type='hidden' name='action' "
               f"value='offer_{key}_{'on' if at else 'off'}'><button title='{esc('Снять остановку' if at else OFFER_TIP[key])}'>"
               f"{'Включить' if at else 'Остановить'}</button></form>")
        out.append(f"<tr data-offer='{key}'><td>{label}<div class='muted' style='font-weight:400;font-size:12.5px;"
                   f"white-space:normal'>{esc(sub)}</div></td><td><div class='actions'>{state}{btn}</div></td></tr>")
    return "".join(out)


def offer_stop_card(stops: dict) -> str:
    """«SMS › Сводка»: стоп-кран Premium на все клиники; остановлено — рамка тревоги."""
    alert = any(stops.get(k) for k, _, _ in OFFER_ROWS)
    return (f"<div class='card{' alert' if alert else ''}'>"
            + _chead("message", "Стоп-кран Premium — все клиники", "для одной клиники — её карточка › SMS › «Настройки "
                     "пакета»; клиника видит «oprite temporar de DentPilot»")
            + f"<table class='set'>{_offer_rows(stops, '/admin/sms/offer')}</table></div>")


def sms_block(c, det: dict | None, module: str = "") -> str:
    """Карточка клиники › SMS; `module` — модуль по варианту абонемента: «включено» ещё не значит, что SMS уходят."""
    cid = esc(c["id"])
    act = f"/admin/clinics/{cid}/sms"
    if det is None:
        return (f"<div class='card'>{_chead('message', 'SMS', 'счёта ещё нет: программа не спрашивала, пакет не трогали')}"
                f"<table class='set'>"
                f"<tr><td>Пакет SMS</td><td><div class='actions'><span class='muted'>не предложен</span>"
                f"<form method='post' action='{act}'><input type='hidden' name='action' value='pilot_on'>"
                f"<button>Предложить пакет (пилот)</button></form></div></td></tr>"
                f"<tr><td>Имя отправителя</td><td><div class='actions'>"
                f"<form method='post' action='{act}'><input type='hidden' name='action' value='request'>"
                f"<input name='name' value='{esc(sms_suggest(c['name']))}' maxlength='11'><button>Заявка на имя</button></form>"
                f"</div></td></tr></table></div>")
    state_txt = "включено" if det["enabled"] else "выключено"
    state_sub = " · ".join(x for x in (
        esc(module), "пилот" if det["pilot"] else "", "" if det["offered"] else "программе не предложено",
        f"в {esc(det['month'])} отправлено {det['sent']}") if x)
    tiles = (f"<div class='tiles'>"
             f"{_stat('Остаток', '<b>' + str(det['balance']) + '</b> сегм.', 'потрачено за месяц: ' + str(det['spent']) + ' сегм.')}"
             f"{_stat('Сегодня', str(det['used_today']) + ' из ' + str(det['daily_cap']), 'потолок в сутки')}"
             f"{_stat('Имя отправителя', esc(det['sender'] or '—'), _sender_tag(det['sender_state']) + ' · SMS идут от ' + esc(det['from'] or '—'))}"
             f"{_stat('Состояние', state_txt, state_sub)}</div>")
    on = det["enabled"]
    on_txt = "включена" if on else "<span class='tag bad'>выключена</span>"
    settings = (
        f"<div class='card'>{_chead('message', 'Настройки пакета', 'остаток — сумма журнала; номеров и текстов на сервере нет')}"
        f"<table class='set'>"
        f"<tr><td>Отправка SMS</td><td><div class='actions'>"
        f"{on_txt}"
        f"<form method='post' action='{act}'><input type='hidden' name='action' value='{'off' if on else 'on'}'>"
        f"<button title='{'Исключение: программа покажет «Modulul SMS este oprit» и наши контакты (код sms_off). Вариант Basic гасит модуль сам (sms_basic) — тумблер для этого не нужен' if on else 'Снять исключение: отправка возобновится, если вариант это позволяет'}'>"
        f"{'Выключить' if on else 'Включить'}</button></form></div></td></tr>"
        f"{_offer_rows(det['offer_own'], act, det['offer_common'])}"
        f"<tr><td>Пилот</td><td><div class='actions'>"
        f"{'пакет предложен этой клинике' if det['pilot'] else ('предложен всем клиникам' if det['offered'] else 'программе не предложено')}"
        f"<form method='post' action='{act}'><input type='hidden' name='action' value='{'pilot_off' if det['pilot'] else 'pilot_on'}'>"
        f"<button title='Пакет предложен этой клинике, пока DP_SMS_OFFERED пуст'>{'Снять пилот' if det['pilot'] else 'Пилот'}</button></form>"
        f"</div></td></tr>"
        f"<tr><td>Потолок в сутки</td><td><div class='actions'>"
        f"<form method='post' action='{act}'><input type='hidden' name='action' value='cap'>"
        f"<input name='value' type='number' value='{det['daily_cap']}' min='0' max='100000' style='width:100px'>"
        f"<span class='muted'>сегм.</span><button>Сохранить</button></form></div></td></tr>"
        f"<tr><td>Начислить или списать</td><td><div class='actions'>"
        f"<form method='post' action='{act}'><input type='hidden' name='action' value='credit'>"
        f"<input name='value' type='number' placeholder='± сегм.' style='width:100px' required>"
        f"<select name='reason' style='width:auto;padding:7px'><option value='bonus'>бонус</option><option value='fix'>правка</option></select>"
        f"<input name='note' placeholder='причина (обязательно)' style='width:220px' required><button>Начислить</button></form>"
        f"</div></td></tr></table>")
    # Личный текст клиники (S6, «Свой текст — по заявке»): программа предложит
    # вариант «Textul clinicii». Подстановки — белый список sms_rule; тексты
    # клиники — не данные пациентов, их показывать можно.
    custom = (f"<details{' open' if det['custom_on'] else ''} style='margin:16px 0 0'><summary>Свой текст клиники (по заявке)"
              f"{' · включён' if det['custom_on'] else ''}</summary>"
              f"<form method='post' action='{act}'><input type='hidden' name='action' value='custom'>"
              f"<p class='muted'>Подстановки только {{clinica}} {{ziua}} {{data}} {{ora}} {{telefon}}; обязательны "
              f"clinica, data, ora. RO — латиница без диакритики, один сегмент GSM-7; RU — один сегмент (70 знаков). "
              f"Без врача, услуги и имени пациента.</p>"
              f"<label>RO<br><textarea name='custom_ro' rows='3' maxlength='400' style='width:100%'>"
              f"{esc(det['custom_ro'])}</textarea></label>"
              f"<label>RU<br><textarea name='custom_ru' rows='3' maxlength='400' style='width:100%'>"
              f"{esc(det['custom_ru'])}</textarea></label>"
              f"<label><input type='checkbox' name='custom_on' value='1'{' checked' if det['custom_on'] else ''}> "
              f"включить — программа клиники получит вариант «Textul clinicii»</label> "
              f"<button>Сохранить текст</button></form></details>")
    drows = "".join(f"<tr><td>{esc(d['day'])}</td><td>{d['sent']}</td><td>{d['delivered']}</td><td>{d['undelivered']}</td>"
                    f"<td>{d['refused']}</td><td>{d['pending']}</td><td>{d['segments']}</td></tr>" for d in det["by_day"])
    days = (f"<details><summary>Расход по дням за {esc(det['month'])}</summary>"
            f"<p class='muted' style='margin:0 0 8px'>за месяц: отправлено {det['sent']}, доставлено {det['delivered']}, "
            f"не доставлено {det['undelivered']}, отказ {det['refused']}; потрачено {det['spent']} сегм.</p>"
            f"<table><tr><th>День</th><th>Отправлено</th><th>Доставлено</th>"
            f"<th>Не доставлено</th><th>Отказ</th><th>В пути</th><th>Сегментов</th></tr>"
            f"{drows or '<tr><td colspan=7 class=muted>В этом месяце SMS не было</td></tr>'}</table></details>")
    lrows = "".join(f"<tr><td class='mono'>{esc(l['at'][:16].replace('T', ' '))}</td><td>{l['delta']:+d}</td>"
                    f"<td>{esc(LEDGER_RU.get(l['reason'], l['reason']))}</td><td>{esc(l['who'])}</td>"
                    f"<td>{esc(l['note'] or '')}{(' · ' + esc(l['reference'])) if l.get('reference') else ''}"
                    f"{(' · SMS #' + str(l['message_id'])) if l.get('message_id') else ''}</td></tr>" for l in det["ledger"])
    ledger = (f"<details><summary>Журнал SMS (последние {len(det['ledger'])})</summary><table><tr><th>Когда (UTC)</th><th>±</th><th>Что</th>"
              f"<th>Кто</th><th>Примечание</th></tr>{lrows or '<tr><td colspan=5 class=muted>пусто</td></tr>'}</table></details>")
    return f"{tiles}{_sender_card(c, det)}{settings}{custom}{days}{ledger}</div>"


def sms_suggest(name: str) -> str:
    from . import sms
    return sms.suggest(name)


# Карточка клиники: обзор «что ждёт» и вкладки в одной странице, переключает метка адреса;
# устройство и запреты — cloud-admin.md › «Карточка клиники — вкладки по метке адреса»
CLINIC_TABS = (("overview", "Обзор"), ("pay", "Оплата"), ("lic", "Лицензия"), ("sms", "SMS"),
               ("access", "Компьютеры и кабинет"), ("profile", "Реквизиты"), ("log", "Журнал"))
_TABS_JS = ("(function(){var r=document.querySelector('.tabbed');if(!r)return;"
            "var tabs=r.querySelectorAll('[data-tab]'),panes=r.querySelectorAll('[data-pane]');"
            "function show(){var k=location.hash.slice(1),ok=false;"
            "panes.forEach(function(p){if(p.getAttribute('data-pane')===k)ok=true});"
            "if(!ok)k=r.getAttribute('data-default')||panes[0].getAttribute('data-pane');"
            "panes.forEach(function(p){p.classList.toggle('on',p.getAttribute('data-pane')===k)});"
            "tabs.forEach(function(t){var on=t.getAttribute('data-tab')===k;t.classList.toggle('on',on);"
            "t.setAttribute('aria-selected',on?'true':'false')})}"
            "r.classList.add('js');window.addEventListener('hashchange',show);"
            "r.addEventListener('submit',function(e){var p=e.target.closest('[data-pane]');if(!p)return;"
            "var a=e.target.getAttribute('action')||'';"
            "e.target.setAttribute('action',a.split('#')[0]+'#'+p.getAttribute('data-pane'))});show()})();")


def _n(n: int) -> str:
    """Счётчик «ждёт вас» у вкладки (янтарный); ноль не рисуется."""
    return f"<span class='n'>{n}</span>" if n else ""


def _tabbed(panes: list) -> str:
    """Вкладки в одной странице: [(ключ, подпись, разметка, счётчик)]; ключ — не id элемента: иначе прокрутит к нему."""
    tabs = "".join(f"<a href='#{k}' data-tab='{k}' role='tab'>{t}{_n(n)}</a>" for k, t, _, n in panes)
    return (f"<div class='tabbed'><nav class='tabs' role='tablist'>{tabs}</nav>"
            + "".join(f"<section class='pane' data-pane='{k}'>{h}</section>" for k, _, h, _ in panes)
            + f"</div><script>{_TABS_JS}</script>")


def _drop(label: str, inner: str, primary: bool = False) -> str:
    """Кнопка, под которой раскрывается форма: пока не нужна, места не занимает."""
    return (f"<details class='drop{' p' if primary else ''}'><summary>{label}</summary>"
            f"<div class='open'>{inner}</div></details>")


def _stat(label: str, big: str, sub: str = "") -> str:
    """Плитка «что сейчас» внутри вкладки (не ссылка — в отличие от плиток обзора)."""
    return f"<div class='tile'><span class='k'>{label}</span><span class='big'>{big}</span><span class='s'>{sub}</span></div>"


def _chips(items: list, on: str) -> str:
    """Кнопки-фильтры: [(ключ, подпись, ссылка)]; ключ `on` подсвечен."""
    return "<div class='chips'>" + "".join(
        f"<a class='on' href='{href}'>{text}</a>" if k == on else f"<a href='{href}'>{text}</a>"
        for k, text, href in items) + "</div>"


# Журнал словами: в базе — код (его читают тесты, ежедневная задача и SQL), на странице — слово
# и раздел, код в подсказке; код без строки здесь виден как есть и только во «Все»
AUDIT_RU = {
    "payment_new": ("нота выставлена", "pay"), "payment_paid": ("оплата подтверждена", "pay"),
    "payment_rejected": ("нота отклонена", "pay"), "payment_repeat": ("повторный перевод", "pay"),
    "card_link": ("ссылка на карту", "pay"), "card_failed": ("карта: отказ", "pay"),
    "card_mismatch": ("карта: сумма или валюта не те — не подтверждено", "pay"),
    "paylink_new": ("ссылка оплаты из программы", "pay"), "reminder": ("напоминание о сроке", "pay"),
    "tier_set": ("вариант вручную", "pay"), "copie_set": ("телефон сотрудника вручную", "pay"),
    "copie_rest": ("телефон сотрудника: больше мест без доплаты", "pay"),
    "copie_inapoi": ("телефон сотрудника: деньги пришли, прав не прибавили — вернуть", "pay"),
    "copie_intors": ("телефон сотрудника: деньги вернули клинике", "pay"),
    "copie_stearsa": ("копия на сервере стёрта по сроку", "adm"),
    "issue": ("файл выдан", "lic"), "trial_request": ("заявка на пробный", "lic"),
    "trial_declined": ("заявка скрыта", "lic"), "trial_duplicate": ("повторная заявка", "lic"),
    "trial_no_key": ("пробный не выдан", "lic"), "add_no_key": ("файл новой клинике не выдан", "lic"),
    "revoke": ("лицензия отозвана", "lic"), "restore": ("лицензия возвращена", "lic"),
    "renounce": ("клиника отказалась — напоминаний о сроке нет", "pay"),
    "renounce_undo": ("напоминания о сроке возвращены", "pay"),
    "archive": ("клиника в архиве", "adm"), "unarchive": ("клиника из архива", "adm"),
    "clinic_deleted": ("клиника удалена навсегда", "adm"), "delete_refused": ("удаление запрещено", "adm"),
    "payment_revoked": ("оплата при отозванной лицензии — срок не продлён", "pay"),
    "sms_sender": ("имя SMS", "sms"), "sms_toggle": ("SMS вкл./выкл.", "sms"), "sms_cap": ("потолок SMS", "sms"),
    "sms_credit": ("SMS начислены", "sms"), "sms_custom": ("свой текст SMS", "sms"), "sms_pack": ("пакет SMS", "sms"),
    "sms_name": ("год имени SMS", "sms"), "sms_test": ("тестовая SMS", "sms"), "sms_export": ("выгрузка SMS", "sms"),
    "offer_stop": ("стоп-кран Premium: остановлено", "sms"), "offer_start": ("стоп-кран Premium: включено", "sms"),
    "mail": ("письмо", "mail"), "mail_failed": ("письмо не ушло", "mail"),
    "renew": ("программа забрала файл", "prog"), "code_sent": ("код активации отправлен", "prog"),
    "code_ok": ("код активации принят", "prog"), "code_bad": ("код активации неверный", "prog"),
    "code_limit": ("коды активации: лимит", "prog"), "code_repeat": ("повтор просьбы кода — прежний код", "prog"), "download": ("скачивание программы", "prog"),
    "account_new": ("кабинет: новая запись", "cab"), "account_login": ("вход в кабинет", "cab"),
    "cont_program": ("вход в кабинет из программы", "cab"),
    "clinic_added": ("клиника добавлена в кабинет", "cab"),
    "cont_code": ("код кабинета выдан", "prog"), "cont_code_ok": ("код кабинета принят", "prog"),
    "device_moved": ("компьютер перешёл от другой клиники", "prog"),
    "account_link": ("кабинет привязан", "cab"), "account_detach": ("кабинет отвязан", "cab"),
    "account_unlink": ("вход убран из кабинета клиникой («Scoate»)", "cab"),
    "login_code_sent": ("код входа отправлен", "cab"), "login_code_ok": ("вход по коду", "cab"),
    "login_code_bad": ("код входа неверный", "cab"), "login_code_limit": ("коды входа: лимит", "cab"),
    "login_ok": ("вход в админку", "adm"), "login_fail": ("неудачный вход в админку", "adm"),
    "clinic_new": ("клиника заведена", "adm"), "clinic_edit": ("реквизиты изменены", "adm"),
    "daily": ("ежедневная задача", "adm"),
    # подтверждение ящика клиники (emailconf.py)
    "email_confirmed": ("e-mail подтверждён", "cab"), "email_code_sent": ("код подтверждения e-mail", "mail"),
    "email_code_bad": ("код подтверждения неверный", "prog"), "email_change": ("e-mail сменён из программы", "prog"),
    "email_reset": ("e-mail сменён — снова не подтверждён", "adm"),
    "terms_accept": ("условия приняты (акт)", "lic"),       # акт акцепта условий (terms.py)
    # карточка клиники в каталоге (catalog.py)
    "card_saved": ("карточка каталога сохранена", "cab"), "card_approved": ("карточка каталога одобрена", "adm"),
    "card_returned": ("карточка каталога возвращена", "adm"), "card_removed": ("карточка каталога снята с показа", "adm"),
    # заявки пациентов (cereri.py)
    "cereri_on": ("заявки пациентов включены", "cab"), "cereri_off": ("заявки пациентов выключены", "cab"),
    "cereri_stop": ("стоп-кран заявок: остановлено", "adm"), "cereri_start": ("стоп-кран заявок: включено", "adm"),
    "app_key": ("ключ заявок сменил компьютер", "prog"),
    "rez_phone_on": ("телефон брони подключён", "prog"), "rez_phone_off": ("телефон брони отключён", "prog"),
    # документы поставщика в кабинете (contracts.py)
    "doc_signed": ("экземпляр документа, подписанный клиникой", "lic"),
}
AUDIT_CATS = (("pay", "Оплата"), ("lic", "Лицензия"), ("sms", "SMS"), ("mail", "Письма"),
              ("prog", "Программа"), ("cab", "Кабинет"), ("adm", "Админка"))


def audit_codes(cat: str) -> list[str]:
    """Коды раздела журнала — для отбора в SQL; неизвестный раздел — пусто (значит «все»)."""
    return [w for w, (_, c) in AUDIT_RU.items() if c == cat]


def _what(code: str) -> str:
    cls = {"payment_paid": "ok", "payment_rejected": "bad", "card_failed": "bad", "card_mismatch": "bad", "mail_failed": "bad",
           "login_fail": "bad", "trial_no_key": "bad", "add_no_key": "bad"}.get(code, "mute")
    return f"<span class='tag {cls}' title='{esc(code)}'>{esc(AUDIT_RU.get(code, (code, ''))[0])}</span>"


def _journal_chips(by_what: dict, on: str, href) -> str:
    """Фильтры журнала с числами: «Все» и разделы, где что-то есть. `href(раздел)` — ссылка."""
    cats: dict[str, int] = {}
    for w, n in by_what.items():
        k = AUDIT_RU.get(w, ("", ""))[1]
        cats[k] = cats.get(k, 0) + n
    items = [("", f"Все {sum(by_what.values())}", href(""))]
    items += [(k, f"{t} {cats[k]}", href(k)) for k, t in AUDIT_CATS if cats.get(k)]
    return _chips(items, on if on in dict(AUDIT_CATS) else "")


def _todo_li(what: str, act: str = "") -> str:
    acts = f"<div class='actions'>{act}</div>" if act else ""
    return f"<li><div class='what'>{what}</div>{acts}</li>"


CARD_WHY_RU = {"archived": "в архиве", "revoked": "лицензия отозвана", "trial": "пробный период",
               "license": "режим чтения", "off": "выключена клиникой"}


CERERI_SILENT_DAYS = 2      # выходные: программа, выключенная на сутки, — ещё не тревога
CERERI_MOVES = 2            # один переезд за неделю — новый компьютер, два — спор двух программ


def _card_wait_li(name: str, act: str) -> str:
    return _todo_li(f"Карточка клиники «{esc(name)}» ждёт проверки", act)


def _cards_waiting(cards: list) -> str:
    """Список клиник: карточки каталога, ждущие проверки, — чтобы не искать их по клиникам."""
    if not cards:
        return ""
    lis = "".join(_card_wait_li(name, f"<a href='/admin/clinics/{esc(cid)}#catalog'>Каталог</a>") for cid, name in cards)
    return f"<div class='card alert'>{_chead('bell', 'Ждёт вас')}<ul class='todo'>{lis}</ul></div>"


def _card_state_ru(v: dict, st: str) -> tuple[str, str]:
    """(цвет, слова) состояния карточки в админке."""
    crd, why = v["card"], v["why"]
    if crd is None:
        return "mute", "не заполнена"
    if why in ("archived", "revoked"):
        return "mute", f"скрыта: {CARD_WHY_RU[why]}"
    if crd["review"] == catalog.BACK:
        return "bad", f"возвращена: {crd['review_reason']}"
    if crd["review"] == catalog.OFF:
        return "bad", "скрыта: снята вами"
    if not v["complete"]:
        return "mute", "не заполнена"
    if v["waits"]:
        return "warn", "ждёт проверки"
    if not why:
        return "ok", f"показывается с {v['since'][:10]}"
    return "mute", f"скрыта: {STATE_RU['none'][1] if why == 'license' and st == 'none' else CARD_WHY_RU[why]}"


def _catalog_pane(c, v: dict, st: str) -> str:
    """Вкладка «Каталог»: состояние карточки, её поля, «Одобрить», «Вернуть с причиной», «Снять с показа»."""
    crd = v["card"]
    cls, words = _card_state_ru(v, st)
    tag = f"<span class='tag {cls}'>{esc(words)}</span>"
    if crd is None:
        return f"<div class='card'>{_chead('search', 'Каталог', '', tag)}</div>"
    if crd["review"] == catalog.OK and crd["changed"]:
        tag += " <span class='tag warn'>изменена после одобрения</span>"
    if crd["review"] == catalog.OFF:
        tag += f" <span class='muted'>{esc(crd['review_reason'])}</span>"
    action = f"/admin/clinics/{esc(c['id'])}/card"
    acts = ""
    if v["complete"] and (crd["review"] != catalog.OK or crd["changed"]):
        acts += (f"<form method='post' action='{action}'><input type='hidden' name='action' value='approve'>"
                 f"<input type='hidden' name='seen' value='{esc(crd['edited_at'])}'>"
                 f"<button class='primary'>Одобрить</button></form>")
    if crd["review"] == catalog.OK or (crd["review"] == catalog.NEW and v["complete"]):
        verb = "Снять с показа" if crd["review"] == catalog.OK else "Вернуть с причиной"
        acts += _drop(verb, f"<form method='post' action='{action}'><input type='hidden' name='action' value='refuse'>"
                            f"<label>Причина — клиника увидит её в кабинете, по-румынски<input name='reason' required "
                            f"maxlength='{catalog.REASON_MAX}'></label>"
                            f"<p style='margin:12px 0 0'><button class='primary'>{verb}</button></p></form>")
    shown = {k: crd[k] for k in ("name", "city", "sector", "addr_ro", "addr_ru", "way", "phone")}
    shown["langs"] = " · ".join(catalog.LANGS[k] for k in crd["langs"])
    shown["dirs"] = " · ".join(catalog.DIRS[k] for k in crd["dirs"])
    shown["hours"] = ("; ".join(f"{d} {catalog.day_text(h) or 'închis'}" for d, h in zip(catalog.DAYS, catalog.week(crd)))
                      if any(crd["hours"]) else "")
    rows = "".join(f"<div><label>{CARD_LABELS[k]}</label><div class='v'>{esc(shown[k]) or '—'}</div></div>"
                   for k in CARD_LABELS)
    link = (f"<a href='{esc(catalog.map_url(crd))}' target='_blank' rel='noopener noreferrer'>Google Maps</a>"
            if crd["addr_ro"] else "")
    return (f"<div class='card'>{_chead('search', 'Каталог', link, tag)}<div class='kv'>{rows}</div>"
            + (f"<div class='acts' style='margin:16px 0 0'>{acts}</div>" if acts else "") + "</div>"
            + _cereri_block(c["id"], v["cereri"]))


def _cereri_stop_row(at: str | None, cid: str = "", common: str | None = None) -> str:
    """Стоп-кран заявок: состояние и кнопка; `common` — общий кран, если строка в карточке клиники."""
    state = "работает"
    if at:
        since = sms.local(datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc))
        state = f"<span class='tag bad'>остановлено</span> <span class='muted'>с {since:%d.%m, %H:%M}</span>"
    if common:
        state = (f"<span class='tag bad'>остановлено для всех клиник</span> <a href='/admin'>Клиники</a> "
                 f"<span class='muted'>· своё: {'остановлено' if at else 'работает'}</span>")
    own = f"<input type='hidden' name='cid' value='{esc(cid)}'>" if cid else ""
    return (f"<tr data-stop='cereri'><td>Стоп-кран заявок</td><td><div class='actions'>{state}"
            f"<form method='post' action='/admin/cereri'>{own}<input type='hidden' name='action' "
            f"value='{'start' if at else 'stop'}'><button>{'Включить' if at else 'Остановить'}</button></form></div></td></tr>")


def _cereri_block(cid: str, v: dict) -> str:
    """Заявки клиники в админке: только числа, тревоги и стоп-кран."""
    n = (v["nums"] or [{"today": 0, "month": 0, "waits": 0, "days": 0}])[0]
    warn = ""
    if n["waits"] and n["days"] >= CERERI_SILENT_DAYS:
        warn += f"<p class='warnbox'>Заявки ждут {n['days']} дней: программа клиники не выходит на связь</p>"
    if v["moves"] >= CERERI_MOVES:
        warn += "<p class='warnbox'>Ключ заявок меняет компьютер — похоже на две программы или две учётки Windows</p>"
    tag = "<span class='tag ok'>включены</span>" if v["on"] else "<span class='tag mute'>выключены</span>"
    if v["on"] and not v["key"]:
        tag += " <span class='tag warn'>ключа программы нет</span>"
    return (f"<div class='card{' alert' if v['own'] or v['common'] else ''}'>{_chead('inbox', 'Заявки', '', tag)}{warn}"
            f"<p>Заявки: сегодня {n['today']}, за 30 дней {n['month']}, ждут программу {n['waits']}</p>"
            f"<table class='set'>{_cereri_stop_row(v['own'], cid, v['common'])}</table></div>")


def _cereri_board(b: dict | None) -> str:
    """Список клиник: общий стоп-кран заявок и числа по клиникам; раздел закрыт — ничего."""
    if b is None:
        return ""
    trs = "".join(f"<tr><td><a href='/admin/clinics/{esc(r['clinic_id'])}#catalog'>{esc(r['name'])}</a></td>"
                  f"<td>{r['today']}</td><td>{r['month']}</td><td>{r['waits']}</td></tr>" for r in b["rows"])
    table = (f"<table><tr><th>Клиника</th><th>Сегодня</th><th>За 30 дней</th><th>Ждут программу</th></tr>{trs}</table>"
             if trs else "")
    head = _chead("inbox", "Стоп-кран заявок — все клиники", "У клиники в кабинете: «oprite temporar de DentPilot»")
    return (f"<div class='card{' alert' if b['stop'] else ''}'>{head}"
            f"<table class='set'>{_cereri_stop_row(b['stop'])}</table>{table}</div>")


def _suma_ru(n: int) -> str:
    return f"(по нынешней цене {n} MDL) " if n else ""


def _clinic_todo(c, sub, st: str, issues: list, payments: list, smsinfo: dict | None, now: datetime,
                 crd: dict | None = None, copie: dict | None = None) -> list[str]:
    """Обзор › «Ждёт вас»: то, что требует администратора или говорит, что что-то не так. Пусто — всё спокойно."""
    out = []
    pending = [p for p in payments if p["status"] == "pending"]
    for p in pending:
        out.append(_todo_li(
            f"Нота <span class='mono'>{esc(p['reference'])}</span> ждёт перевода: {p['amount']} {esc(p['currency'])} "
            f"за {_term(p)}, выставлена {esc(p['created_at'][:10])}",
            f"<form method='post' action='/admin/payments/{p['id']}/confirm'><button class='primary'>Подтвердить</button></form>"
            f"<a href='#pay'>Отклонить, письмо, карта</a>"))
    for p in payments:
        if p["inapoi"]:
            out.append(_todo_li(
                f"Оплата доступа с телефона <span class='mono'>{esc(p['reference'])}</span> клиники {esc(c['name'])} "
                f"от {_d(p['paid_at'])} прав не прибавила (причина — в журнале): вернуть клинике всю сумму, {p['amount']} {esc(p['currency'])}",
                f"<form method='post' action='/admin/payments/{p['id']}/inapoi'><button>Деньги вернул</button></form><a href='#pay'>Оплата</a>"))
    vu = _ts(sub["valid_until"]) if sub else None
    note = "" if pending else "<a href='#pay'>Выставить ноту</a>"
    # подсказка к возврату: за сколько платили в последний раз — от этого зависит цена месяца
    last = max((p for p in payments if p["status"] == "paid" and (p["kind"] or "license") in ("license", "cabinet")),
               key=lambda p: (p["paid_at"] or "", p["id"]), default=None)
    year = last is not None and int(last["luni_c"]) == 12
    if (rv := _revoked(c)):
        # отозвана (revoke.py): срок и ноты не про неё; деньги, пришедшие после отзыва, — решает администратор
        for p in payments:
            if p["status"] == "paid" and (p["paid_at"] or "") >= rv and (p["kind"] or "license") in ("license", "cabinet"):
                out.append(_todo_li(
                    f"Оплата <span class='mono'>{esc(p['reference'])}</span> ({p['amount']} {esc(p['currency'])}) "
                    f"пришла при отозванной лицензии: срок не продлён — вернуть деньги или «Вернуть лицензию»",
                    "<a href='#lic'>Лицензия</a>"))
        paid = max((i for i in issues if i["seq"] < (c["revoked_seq"] or 0)), key=lambda i: i["seq"], default=None)
        if copie is not None and paid is not None and license.claim_of(paid)["plan"] != "trial" and paid["valid_until"] > rv:
            hint = pay.de_intors(sub, _ts(rv), _ts(paid["valid_until"]), year, True)
            out.append(_todo_li(f"Лицензия отозвана среди срока: оплачено до {_d(paid['valid_until'])} — вернуть деньги за остаток "
                                f"{_suma_ru(hint)}или «Вернуть лицензию»", "<a href='#lic'>Лицензия</a>"))
    elif st == "none":
        out.append(_todo_li("Файл лицензии не выдан: программа клиники не активирована", "<a href='#lic'>Выдать</a>"))
    elif renounce.since(sub):
        pass                            # отказалась: «Выставить ноту» у конца срока здесь — шум, а не дело
    elif st == "grace":
        out.append(_todo_li(f"Срок кончился {_d(sub['valid_until'])}, идёт льгота до "
                            f"{(vu + timedelta(days=sub['grace_days'])):%Y-%m-%d}", note))
    elif st == "readonly":
        out.append(_todo_li("Льгота кончилась: программа клиники в режиме только чтения", note))
    elif vu is not None and (vu - now).days < 14 and not pending:
        out.append(_todo_li(f"Срок кончается через {(vu - now).days} дн. ({_d(sub['valid_until'])})", note))
    latest = max((i["seq"] for i in issues), default=0)
    if c["renew_at"] and (c["renew_seq"] or 0) < latest:
        out.append(_todo_li(f"Программа ещё не забрала новый файл: у неё {c['renew_seq'] or 0}, выдан {latest}",
                            "<a href='#access'>Компьютеры</a>"))
    if smsinfo:
        name = f"Имя SMS «{esc(smsinfo['sender'] or '')}»"
        if smsinfo["sender_state"] == "requested":
            out.append(_todo_li(f"{name}: заявление получено, подать в sms.md" if smsinfo["sender_paper"]
                                else f"{name}: ждём подписанное заявление клиники", "<a href='#sms'>SMS</a>"))
        elif smsinfo["sender_state"] == "submitted":
            out.append(_todo_li(f"{name} подано в sms.md, ждём одобрения", "<a href='#sms'>SMS</a>"))
        elif smsinfo["sender_state"] == "active" and smsinfo["name_year"] in YEAR_RU and not smsinfo.get("name_from"):
            out.append(_todo_li(f"{name} одобрено, но {YEAR_RU[smsinfo['name_year']]}: SMS идут от "
                                f"«{esc(smsinfo['from'] or '—')}»", "<a href='#sms'>SMS</a>"))
        if (smsinfo["sender_state"] in ("requested", "submitted") and smsinfo["name_year"] == sms.Y_UNPAID
                and not smsinfo.get("name_from")):
            out.append(_todo_li(f"{name}: {YEAR_RU[sms.Y_UNPAID]} — одобренное без оплаты имя не работает",
                                "<a href='#sms'>SMS</a>"))
    if copie is not None and copie["scoasa"] and not _revoked(c) and vu is not None and vu > now:
        hint = pay.de_intors(sub, tiers.copie_rest(sub)[-1][1], vu, year, False)
        out.append(_todo_li(f"Доступ с телефона снят вами, а оплачен до {_d(sub['valid_until'])}: вернуть деньги за остаток {_suma_ru(hint)}, если "
                            f"причина не в клинике (причина — в журнале)", "<a href='#pay'>Оплата</a>"))
    if copie is not None and copie["fara_adresa"]:
        out.append(_todo_li("Копию на сервере пора стирать, а письмо о дне стирания послать некуда: e-mail у клиники нет. Без письма "
                            "копия не стирается", "<a href='#profile'>Вписать</a>"))
    if crd is not None and crd["waits"]:
        out.append(_card_wait_li(crd["card"]["name"], "<a href='#catalog'>Каталог</a>"))
    if not c["email"]:
        out.append(_todo_li("У клиники нет e-mail: ноты и письма о лицензии некуда отправлять",
                            "<a href='#profile'>Вписать</a>"))
    elif not c["email_confirmed_at"]:
        out.append(_todo_li(f"E-mail <span class='mono'>{esc(c['email'])}</span> не подтверждён: опечатка — и код "
                            f"второго компьютера, вход в кабинет и ноты уйдут в пустоту. Директор видит "
                            f"напоминание в программе", "<a href='#profile'>Реквизиты</a>"))
    return out


_SMS_REVOKED = " · <span class='tag bad'>не уходят: лицензия отозвана</span>"


def _tile(tab: str, icon: str, label: str, big: str, sub: str) -> str:
    return (f"<a class='tile' href='#{tab}'><span class='k'><span class='ico'>{_ic(icon, 16)}</span>{label}</span>"
            f"<span class='big'>{big}</span><span class='s'>{sub}</span></a>")


def _ver_key(v: str) -> list:
    return [int(x) if x.isdigit() else 0 for x in v.split(".")]


def _clinic_tiles(c, sub, st: str, issues: list, devices: list, accounts: list, smsinfo: dict | None,
                  now: datetime, cabinet: list = (), active: int = 0) -> str:
    """Обзор › четыре плитки: лицензия, программа, SMS, кабинет; каждая ведёт в свою вкладку."""
    vu = _ts(sub["valid_until"]) if sub else None
    left = f" · осталось {(vu - now).days} дн." if st == "active" and vu else ""
    lic = _tile("lic", "key", "Лицензия", f"до {_d(sub['valid_until'])}" if sub else "файла нет",
                f"{_tag('revoked' if _revoked(c) else st)} {esc(sub['plan']) if sub else ''}"
                f"{(' · льгота ' + str(sub['grace_days']) + ' дн.') if sub else ''}{left}")
    vers = sorted({d["version"] for d in devices if d["version"]}, key=_ver_key, reverse=True)
    many = f" · компьютеров: {len(devices)}" if devices else ""
    prog = _tile("access", "monitor", "Программа", esc(", ".join(vers)) if vers else "не выходила на связь",
                 f"Программа спрашивала {_renew_info(c, max((i['seq'] for i in issues), default=0))}{many}"
                 f"{('<br>' + _multi_tag(active).strip()) if active > 1 else ''}")
    if smsinfo is None:
        sms_t = _tile("sms", "message", "SMS", "не подключено", "счёта нет: программа не спрашивала, пакет не трогали")
    else:
        sms_t = _tile("sms", "message", "SMS", f"{smsinfo['balance']} сегм.",
                      f"имя {esc(smsinfo['sender'] or '—')} {_sender_tag(smsinfo['sender_state'])} · "
                      f"{'включено' if smsinfo['enabled'] else 'выключено'}{' · пилот' if smsinfo['pilot'] else ''}"
                      f"{_SMS_REVOKED if _revoked(c) else ''}")
    last = max(((a["last_login_at"] or "") for a in accounts), default="")
    who = (esc(accounts[0]["email"]) if len(accounts) == 1
           else (f"записей: {len(accounts)}" if accounts else "никто не входил"))
    many_c = f"клиник в кабинете: {len(cabinet)} · " if len(cabinet) > 1 else ""
    cab = _tile("access", "user", "Кабинет", who,
                many_c + (f"последний вход {esc(last[:16].replace('T', ' '))} UTC" if last
                          else "вход через Google или кодом на e-mail"))
    return f"<div class='tiles'>{lic}{prog}{sms_t}{cab}</div>"


COPIE_RU = {"nu_e": ("mute", "нет"), "platita": ("ok", "действует"), "gratie": ("warn", "льгота"),
            "suspendata": ("bad", "закрыт, копия лежит"), "stearsa": ("mute", "кончился, копия стёрта")}


def _copie_ru(v: dict) -> str:
    """Плитка «Доступ с телефона»: сколько людей, срок, копия."""
    tone, word = COPIE_RU[v["st"]]
    sub = f"<span class='tag {tone}'>{word}</span>"
    if v["st"] in ("platita", "gratie"):
        sub += f" · оплачен до {v['pana_la']:%Y-%m-%d}" if v["pana_la"] else ""
        sub += f" · закроется {v['inchis_la']:%Y-%m-%d}"
        sub += "" if v["acord"] is not None else " · приложение не принято"
    if v["st"] == "suspendata":
        sub += f" · копию стереть не раньше {v['sterge_la']:%Y-%m-%d}"
    if v["pornita"]:
        sub += f" · копия {v['bytes'] / 1024 / 1024:.1f} МБ"
    elif v["st"] in ("platita", "gratie"):
        sub += " · копия не включена"
    return _stat("Доступ с телефона", f"до {v['n']} чел." if v["n"] and v["st"] in ("platita", "gratie") else "нет", sub)


def _copie_forms(cid: str, v: dict, tier: str) -> str:
    """Поставить или снять опцию вручную — у оплаченного абонемента: пробному её даёт пробный."""
    nums = "".join(f"<option value='{n}'{' selected' if n == v['copie'] else ''}>до {n} чел.</option>" for n in tiers.LOCURI[tier])
    put = (f"<form method='post' action='/admin/clinics/{cid}/copie' class='actions'><select name='n' style='width:auto'>{nums}</select>"
           f"<button>Поставить</button></form>") if phones.ON else ""
    off = (f"<form method='post' action='/admin/clinics/{cid}/copie' class='actions' style='margin-top:10px'><input type='hidden' name='n' value='0'>"
           f"<input name='why' placeholder='причина' required maxlength='200'><button class='danger'>Снять сейчас</button></form>"
           if v["st"] in ("platita", "gratie") else "")
    return _drop("Доступ с телефона вручную",
                 f"<p class='muted'>Без ноты и оплаты, строкой в журнале. Число действует сразу, прежний остаток стирается. Приложение о копии "
                 f"принимает директор в кабинете: без него копию не включить. Снять — телефоны закроются сразу, копия сотрётся через месяц, "
                 f"после письма.</p>{put}{off}")


def _pay_pane(c, sub, st: str, payments: list, reminders: list, now: datetime, copie: dict | None = None) -> str:
    """Вкладка «Оплата»: срок, что ждёт оплаты, тариф; «Выставить ноту» за кнопкой; ноты; напоминания."""
    cid = esc(c["id"])
    cur = tiers.current(sub)
    vu = _ts(sub["valid_until"]) if sub else None
    if vu is None:
        term = _stat("Срок", "файла нет", "лицензия не выдана: вкладка «Лицензия»")
    else:
        gu = vu + timedelta(days=sub["grace_days"])
        left = {"active": f" · осталось {(vu - now).days} дн., льгота {sub['grace_days']} дн.",
                "grace": f" · льгота до {gu:%Y-%m-%d}", "readonly": f" · только чтение с {gu:%Y-%m-%d}"}.get(st, "")
        term = _stat("Срок", f"до {_d(sub['valid_until'])}", f"{_tag(st)} {esc(sub['plan'] or '')}{left}")
    pending = [p for p in payments if p["status"] == "pending"]
    if pending:
        p = pending[0]
        wait = _stat("Ждёт оплаты", f"{p['amount']} {esc(p['currency'])}",
                     f"нота <span class='mono'>{esc(p['reference'])}</span> от {esc(p['created_at'][:10])}, {_term(p)}")
    else:
        wait = _stat("Ждёт оплаты", "ничего", "ожидающих нот нет")
    tariff = _stat("Вариант", f"{esc(tiers.NAME[cur])}", _tier_sub(sub, now))
    tsel = "".join(f"<option value='{t}'{' selected' if t == cur else ''}{'' if tiers.price(sub, t) else ' disabled'}>"
                   f"{esc(tiers.NAME[t])} — "
                   f"{(str(tiers.price(sub, t)) + ' MDL / мес.') if tiers.price(sub, t) else 'не продаётся'}</option>"
                   for t in tiers.TIERS)
    opts = "".join(f"<option value='{m}'>{'месяц' if m == 1 else 'год (цена 11 месяцев)'}</option>"
                   for m in pay.MONTHS)
    tel = ""
    if copie is not None:
        opts += f"<option value='{pay.COPIE}'>до конца оплаченного срока — только доступ с телефона</option>"
        price = {(t, n): f"{tiers.copie_price(t, n)} MDL / мес." if tiers.copie_price(t, n) else "без цены" for t in tiers.TIERS for n in tiers.LOCURI[t]}
        rows = "".join(f"<option value='{n}'>до {n} чел. — {'; '.join(f'{_short(t)} {word}' for (t, k), word in price.items() if k == n)}</option>"
                       for n in sorted({n for _, n in price}))
        tel = (f"<div><label>Доступ с телефона</label><select name='copie'>{'<option value="">как в подписке; у пробного с копией — выберите</option>' if phones.ON else ''}"
               f"<option value='0'>без него</option>{rows}</select>"
               + ("" if phones.ON else "<div class='muted'>раздел закрыт: клиника его не видит, ноту с ним выставляете только вы</div>"
                  + ("<label class='chk'><input type='checkbox' name='proba' value='1'> без приложения, проба</label>" if copie["acord"] is None else "")) + "</div>")
    if maib.enabled():
        method = ("<div><label>Как платит клиника</label><select name='method'>"
                  "<option value='transfer'>Переводом — реквизиты и reference в письме</option>"
                  f"<option value='card'>Картой — ссылка maib сразу, в таблице (живёт {maib.PAY_TTL // 60} минут); "
                  "в письме — "
                  "страница оплаты с галочкой</option>"
                  "</select></div>")
    else:
        method = ("<div><label>Как платит клиника</label><div class='muted' style='padding:9px 0'>только переводом: "
                  "DP_MAIB_* не заданы, ссылки на карту нет</div></div>")
    form = (f"<p class='muted'>Нота — счёт клинике с reference. «Подтвердить» у ноты = перевод пришёл: "
            f"срок продлится, файл выдастся сам.</p>"
            f"<form method='post' action='/admin/clinics/{cid}/payments'>"
            f"<div class='grid'><div><label>Вариант</label><select name='tier'>{tsel}</select></div>"
            f"<div><label>Срок</label><select name='months'>{opts}</select></div>{tel}"
            f"<div><label>Сумма, MDL (пусто = по тарифу)</label><input name='amount' inputmode='numeric'></div>"
            f"{method}</div>"
            f"<label class='chk'><input type='checkbox' name='send' value='1' checked> отправить письмо с нотой "
            f"на {esc(c['email'] or '— e-mail не указан')}</label>"
            f"<p style='margin:12px 0 0'><button class='primary'>Выставить</button></p></form>")
    rems = list(reminders)
    table = (f"<div class='card'>{_chead('card', 'Ноты и платежи', 'ожидающую ноту можно подтвердить, отклонить или отправить ещё раз')}"
             f"<table><tr><th>Reference</th><th>Сумма</th><th>Срок</th><th>Создан</th><th>Состояние</th><th></th></tr>"
             f"{_payment_rows(payments) or '<tr><td colspan=6 class=muted>Платежей ещё нет</td></tr>'}</table>"
             f"<details style='margin:16px 0 0'><summary>Напоминания о сроке ({len(rems)})</summary>"
             f"<p class='muted' style='margin:0 0 8px'>письма ежедневной задачи этой клинике</p>"
             f"<table><tr><th>Письмо</th><th>Период до</th><th>Отправлено</th></tr>"
             f"{_reminder_rows(rems) or '<tr><td colspan=3 class=muted>Напоминаний ещё не было</td></tr>'}"
             f"</table></details></div>")
    if sub is None or sub["plan"] == "trial":
        manual = ""
    else:
        other = next(t for t in tiers.TIERS if t != cur)
        msel = "".join(f"<option value='{t}'{' selected' if t == other else ''}>{esc(tiers.NAME[t])}"
                       f"{'' if tiers.price(sub, t) else ' (без прайса)'}</option>" for t in tiers.TIERS)
        rows = "; ".join(f"{tiers.NAME[t].split()[-1]} — модуль SMS {'работает' if t in tiers.SMS_TIERS else 'гаснет'}, "
                         f"календари врачей {'работают' if t in tiers.GDOC_TIERS else 'гаснут'}" for t in tiers.TIERS)
        manual = _drop("Вариант вручную",
                       f"<p class='muted'>Исключение: вариант меняется сразу, без оплаты, строкой в журнале. "
                       f"Сразу: {rows}. Вариант без прайса ставится тоже — проверка до продажи; клиника его не "
                       f"видит, пока прайса нет. Обычный путь — выбор клиники при оплате (уход с модуля SMS или "
                       f"календарей — с конца оплаченного периода).</p>"
                       f"<form method='post' action='/admin/clinics/{cid}/tier' class='actions'>"
                       f"<select name='tier' style='width:auto'>{msel}</select>"
                       f"<button>Сменить вариант</button></form>"
                       f"<p class='muted' style='margin:8px 0 0'>Цена — прайс варианта; разовая скидка — суммой "
                       f"ноты в «Выставить ноту».</p>")
        if copie is not None and (phones.ON or copie["st"] in ("platita", "gratie")):
            manual += _copie_forms(cid, copie, cur)
    quiet = renounce.since(sub)
    return (f"<div class='tiles'>{term}{wait}{tariff}{_copie_ru(copie) if copie is not None and (phones.ON or copie['st'] != 'nu_e') else ''}</div>"
            f"<div class='acts'>{_drop('Выставить ноту', form, primary=True)}{manual}"
            f"{_renounce_form(c) if sub is not None and sub['valid_until'] and not quiet else ''}</div>"
            f"{_renounced_card(c, quiet) if quiet else ''}{table}")


def _renounce_form(c) -> str:
    """«Клиника отказалась» за кнопкой: что замолкает и что остаётся."""
    form = (f"<form method='post' action='/admin/clinics/{esc(c['id'])}/renounce'>"
            f"<p class='muted' style='margin:0 0 8px'>Клиника сказала, что не продолжает. Ежедневная задача перестанет "
            f"ей писать — без отзыва и без архива:</p>"
            f"<ul class='muted' style='margin:0 0 10px 18px;padding:0'>"
            f"<li>не уходят: письма о сроке, нота перед концом срока, уведомления на телефоны (о сроке, технические, о новых "
            f"условиях)</li>"
            f"<li>не тронуты: лицензия и файл (срок, льгота, потом «только чтение» — как без отметки), SMS, кабинет, "
            f"данные</li>"
            f"<li>заплатит или «Выдать вручную» — отметка снимется сама; вернуть руками — кнопкой здесь же</li></ul>"
            f"<label>Почему (необязательно, остаётся в журнале)</label>"
            f"<input name='reason' maxlength='300'>"
            f"<p style='margin:12px 0 0'><button>Остановить напоминания</button></p></form>")
    return _drop("Клиника отказалась", form)


def _renounced_card(c, at: str) -> str:
    """Плашка отметки «клиника отказалась» во вкладке «Оплата» с кнопкой «Вернуть напоминания»."""
    return (f"<div class='card'>{_chead('bell', 'Клиника отказалась', esc(at[:16].replace('T', ' ')) + ' UTC')}"
            f"<p class='muted' style='margin:0 0 10px'>Письма, нота и уведомления о сроке этой клинике не уходят. "
            f"Лицензия, файл, SMS и кабинет — как были; заплатит — отметка снимется сама. Кто и почему — в журнале.</p>"
            f"<form method='post' action='/admin/clinics/{esc(c['id'])}/renounce/undo' style='margin:0'>"
            f"<button>Вернуть напоминания</button></form></div>")


def _tier_sub(sub, now: datetime) -> str:
    """Подпись плитки «Вариант»: цена и что с модулем SMS (tiers.module_on)."""
    if sub is None or sub["plan"] == "trial":
        sold = ", ".join(f"{tiers.NAME[t].split()[-1]} {tiers.list_price(t)}" for t in tiers.offered(sub))
        return f"пробный = Plus; при оплате клиника выберет сама · прайс: {esc(sold or 'нет')} MDL / мес."
    p = tiers.price(sub, tiers.current(sub))
    cost = f"{p} MDL / мес. · {pay.amount(12, p)} за год" if p > 0 else "прайса нет — не продаётся"
    return f"{cost} · {_module_word(sub, now)}"


def _module_word(sub, now: datetime) -> str:
    """Модуль SMS и календари врачей по варианту — словами админки (tiers.module_on, tiers.gdoc_left)."""
    if sub is None:
        return ""
    cur = tiers.current(sub)
    short = tiers.NAME[cur].split()[-1]
    if cur in tiers.SMS_TIERS:
        sms = "по варианту модуль SMS работает"
    elif tiers.module_on(sub, now):
        sms = f"{short}: модуль SMS до {_d(sub['sms_until'])}, потом sms_basic"
    else:
        sms = f"{short}: модуль SMS выключен (sms_basic)"
    left = tiers.gdoc_left(sub)
    if cur in tiers.GDOC_TIERS:
        doc = "; календари врачей работают"
    elif left is not None and left > now:
        doc = f"; календари врачей до {_d(sub['gdoc_until'])}"
    else:
        doc = ""
    return sms + doc


def _cabinet_card(c, cabinet: list, accounts: list) -> str:
    """Обзор › «Клиники того же кабинета»: `cabinet` — [(клиника, подписка, число компьютеров)] без этой."""
    cid = esc(c["id"])
    now = datetime.now(timezone.utc)
    trs = []
    for r, sub, n in cabinet:
        st = license.state(_ts(sub["valid_until"]) if sub else None, sub["grace_days"] if sub else 0, now)
        plan = ((("пробный · " if sub["plan"] == "trial" else "") + esc(tiers.NAME[tiers.current(sub)]))
                if sub else "без файла")
        trs.append(f"<tr><td><a href='/admin/clinics/{esc(r['id'])}'>{esc(r['name'])}</a> {_tag(st)}"
                   f"<div class='muted'>{esc(r['address'] or '—')}</div></td><td class='mono'>{esc(r['idno'] or '—')}</td>"
                   f"<td>{plan}</td><td>{_d(sub['valid_until']) if sub else '—'}</td><td>{n or '—'}</td>"
                   f"<td>{esc((r['created_at'] or '')[:10])}</td></tr>")
    who = ", ".join(esc(a["email"]) for a in accounts) or "—"
    form = (f"<p class='muted'>новая клиника получит те же входы кабинета, что у этой ({who}); пробный — кнопкой "
            f"«Выдать вручную» в её карточке, код активации компьютера — в кабинете клиники</p>"
            f"<form method='post' action='/admin/clinics/{cid}/sibling'><div class='grid'>"
            f"<div><label>Название *</label><input name='name' required maxlength='{trial.NAME_MAX}'></div>"
            f"<div><label>Адрес *</label><input name='address' required maxlength='200'></div>"
            f"<div><label>Телефон</label><input name='phone' maxlength='{trial.PHONE_MAX}'></div>"
            f"<div><label>E-mail</label><input name='email' value='{esc(c['email'])}' maxlength='{trial.EMAIL_MAX}'></div>"
            f"<div><label>IDNO</label><input name='idno' value='{esc(c['idno'])}' maxlength='13'></div>"
            f"<div><label>Контакт</label><input name='contact_name' value='{esc(c['contact_name'])}' maxlength='{trial.CONTACT_MAX}'></div></div>"
            f"<p style='margin:12px 0 0'><button class='primary'>Добавить в кабинет</button></p></form>")
    table = (f"<table><tr><th>Клиника</th><th>IDNO</th><th>Вариант</th><th>Срок до</th><th>Компьютеры</th>"
             f"<th>Добавлена</th></tr>{''.join(trs)}</table>" if trs else
             "<p class='muted' style='margin:0'>Других клиник в кабинете нет.</p>")
    add = (_drop("Добавить клинику в кабинет", form) if accounts else
           "<p class='muted' style='margin:0'>В кабинет этой клиники ещё никто не входил — добавлять некуда.</p>")
    return (f"<div class='card'>{_chead('building', 'Клиники того же кабинета', 'один вход — несколько клиник; у каждой своя лицензия, пробный и оплата')}"
            f"{table}<div class='acts' style='margin:14px 0 0'>{add}</div></div>")


def _lic_pane(c, issues: list, devices: list) -> str:
    """Вкладка «Лицензия»: какой файл действует и какой у программы; письмо; выдача вручную; файлы."""
    cid = esc(c["id"])
    latest = max((i["seq"] for i in issues), default=0)
    cur = max(issues, key=lambda i: i["seq"], default=None)
    if cur is not None:
        now_file = _stat("Действующий файл", f"№ {cur['seq']} · до {_d(cur['valid_until'])}",
                         f"льгота до {_d(cur['grace_until'])} · {esc(cur['reason'] or '—')}")
    else:
        now_file = _stat("Действующий файл", "файла нет", "программа клиники не активирована")
    many = f" · компьютеров: {len(devices)}" if devices else ""
    if c["renew_at"]:
        prog = _stat("У программы", f"№ {c['renew_seq'] or 0}", f"спрашивала {_renew_info(c, latest)}{many}")
    else:
        prog = _stat("У программы", "не спрашивала", "программа ещё не обращалась за файлом")
    mail_btn = (f"<form method='post' action='/admin/clinics/{cid}/email'>"
                f"<button class='primary' title='Письмо о сроке лицензии; файла в письме нет (02.10) — программа "
                f"забирает его сама'>Отправить письмо о лицензии</button></form>" if issues else "")
    form = (f"<h2>Лицензия вручную (без оплаты)</h2>"
            f"<p class='muted'>пробный, демонстрация, договорённость; оплаченный срок выдаётся САМ при подтверждении "
            f"платежа — программа клиники заберёт файл сама</p>"
            f"<form method='post' action='/admin/clinics/{cid}/issue'>"
            f"<div class='grid'><div><label>Что выдать</label><select name='kind'>"
            f"<option value='trial'>Пробный: {license.TRIAL_DAYS} дней + {license.TRIAL_GRACE_DAYS} льготы</option>"
            f"<option value='dates'>Абонемент до даты</option></select></div>"
            f"<div><label>Срок до (для абонемента)</label><input name='valid_until' type='date'></div>"
            f"<div><label>Льгота, дней</label><input name='grace_days' type='number' value='{license.GRACE_DAYS}' min='0' max='60'></div>"
            f"<div><label>Основание</label><input name='reason' placeholder='платёж DP-2026-000001, демонстрация…'></div></div>"
            f"<label class='chk'><input type='checkbox' name='send' value='1'> сразу отправить письмом на {esc(c['email'] or '— e-mail не указан')}</label>"
            f"<p style='margin:12px 0 0'><button class='primary'>Выдать</button></p></form>")
    trs = "".join(
        f"<tr><td>{i['seq']}</td><td class='mono'>{esc(i['issued_at'][:16].replace('T', ' '))}</td>"
        f"<td>{_d(i['valid_until'])}</td><td>{_d(i['grace_until'])}</td><td>{esc(i['reason'])}</td>"
        f"<td><a href='/admin/clinics/{cid}/issues/{i['seq']}/license.json'>license.json</a></td></tr>"
        for i in issues) or "<tr><td colspan='6' class='muted'>Файлов ещё не выдавали</td></tr>"
    files = (f"<div class='card'>{_chead('file', 'Выданные файлы', 'каждый следующий — с номером выше; программа берёт только новее принятого')}"
             f"<table><tr><th>№</th><th>Выдан (UTC)</th>"
             f"<th>Срок до</th><th>Льгота до</th><th>Основание</th><th>Файл</th></tr>{trs}</table></div>")
    if _revoked(c):
        # поверх отзыва — только «Вернуть» (revoke.py): ручная выдача сняла бы отзыв молча
        return f"{_revoked_card(c, issues)}<div class='tiles'>{now_file}{prog}</div>{files}"
    return (f"<div class='tiles'>{now_file}{prog}</div>"
            f"<div class='acts'>{mail_btn}{_drop('Выдать вручную', form, primary=not issues)}"
            f"{_revoke_form(c) if issues else ''}</div>{files}")


def _revoke_form(c) -> str:
    """«Отозвать лицензию» (revoke.py): причина, вписанное слово; письмо клинике — галочкой, по умолчанию снята."""
    cid = esc(c["id"])
    form = (f"<form method='post' action='/admin/clinics/{cid}/revoke'>"
            f"<p class='muted' style='margin:0 0 8px'>Облако выдаст файл со сроком «сейчас», без льготы. Программа клиники "
            f"уйдёт в «только чтение» при следующей связи — старт, раз в сутки или «Verifică acum»; без интернета "
            f"не узнает. Как при неуплате: картотека видна, печать, экспорт и бэкап открыты.</p>"
            f"<ul class='muted' style='margin:0 0 10px 18px;padding:0'>"
            f"<li>SMS перестают уходить сразу; остаток не сгорает</li>"
            f"<li>закрыты: нота и оплата абонемента, «Adaugă clinică», «Выдать вручную», письма о сроке</li>"
            f"<li>IDNO, e-mail и компьютер остаются за этой клиникой — нового пробного на них нет</li>"
            f"<li>«Вернуть лицензию» выдаст файл с прежним сроком</li></ul>"
            f"<label>Причина (обязательно, остаётся в журнале)</label>"
            f"<textarea name='reason' rows='2' maxlength='300' required style='width:100%'></textarea>"
            f"<label>Впишите <b>ОТОЗВАТЬ</b>, чтобы подтвердить</label>"
            f"<input name='confirm' autocomplete='off' required placeholder='ОТОЗВАТЬ'>"
            f"<label class='chk'><input type='checkbox' name='send' value='1'> написать клинике письмо на "
            f"{esc(c['email'] or '— e-mail не указан')} и уведомление на её телефоны</label>"
            f"<p style='margin:12px 0 0'><button class='bad'>Отозвать лицензию</button></p></form>")
    return _drop("Отозвать лицензию", form)


def _revoked_card(c, issues: list) -> str:
    """Плашка отозванной лицензии (обзор и «Лицензия»): кто, когда, почему, дошёл ли файл, «Вернуть»."""
    rv = _revoked(c)
    if not rv:
        return ""
    cid = esc(c["id"])
    seq = c["revoked_seq"] or 0
    if not c["renew_at"]:
        prog = "программа ещё не обращалась"
    elif (c["renew_seq"] or 0) >= seq:
        prog = f"у программы файл № {c['renew_seq']} — отзыв у неё"
    else:
        prog = f"у программы файл № {c['renew_seq'] or 0} — отзыв заберёт при следующей связи"
    prior = max((i for i in issues if i["seq"] < seq), key=lambda i: i["seq"], default=None)
    back = (f"файл с прежним сроком: до {_d(prior['valid_until'])}, льгота до {_d(prior['grace_until'])}; "
            f"если он уже прошёл — только снимет отзыв" if prior is not None else "только снимет отзыв")
    form = (f"<form method='post' action='/admin/clinics/{cid}/restore'>"
            f"<p class='muted' style='margin:0 0 8px'>Выдаст {back}. Письма клинике нет.</p>"
            f"<label>Почему возвращаем</label><input name='reason' maxlength='300'>"
            f"<label class='chk'><input type='checkbox' name='send' value='1'> уведомление на телефоны клиники "
            f"«Licența a fost restabilită»</label>"
            f"<p style='margin:12px 0 0'><button class='primary'>Вернуть лицензию</button></p></form>")
    when = esc(rv[:16].replace("T", " ")) + " UTC · " + esc(c["revoked_by"] or "—")
    return (f"<div class='card revoked'>{_chead('key', 'Лицензия отозвана', when)}"
            f"<p style='margin:0 0 6px'><b>Причина:</b> {esc(c['revoked_reason'] or '—')}</p>"
            f"<p class='muted' style='margin:0 0 10px'>Файл отзыва № {seq}, срок кончился сразу; {prog}. SMS не уходят. "
            f"Закрыты оплата абонемента, «Adaugă clinică», «Выдать вручную» и новый пробный на этот IDNO, e-mail и "
            f"компьютер.</p><div class='acts' style='margin:0'>{_drop('Вернуть лицензию', form)}</div></div>")


def documents_block(c, rows: list) -> str:
    """«Лицензия» › «Документы» (contracts.py): какие PDF поставщика выложены и что клиника загрузила подписанным."""
    cid = esc(c["id"])
    docs = "".join(
        f"<li>{esc(d['title'])}: " + (f"версия {esc(d['version'])}" if d["ok"] else
                                      "<span class='tag warn'>не выложен</span> — путь в cloud.env (DP_"
                                      f"{esc(contracts.DOCS[d['key']]['env'])})") + "</li>" for d in contracts.statuses(phones.ON))
    trs = "".join(
        f"<tr><td>{esc(contracts.DOCS[r['doc']]['title'])}</td><td class='mono'>{esc(r['version'] or '—')}</td>"
        f"<td>{esc(r['uploaded_at'][:16].replace('T', ' '))}</td><td>{esc(r['who'])}</td>"
        f"<td>{max(1, (r['size'] or 0) // 1024)} КБ</td>"
        f"<td><a href='/admin/clinics/{cid}/documente/{r['id']}.pdf'>PDF</a></td></tr>" for r in rows)
    table = (f"<table><tr><th>Документ</th><th>Версия</th><th>Загружен (UTC)</th><th>Кто</th><th>Размер</th><th></th></tr>"
             f"{trs}</table>" if rows else
             "<p class='muted' style='margin:0'>Клиника своих подписанных экземпляров не загружала — это не обязательно: "
             "документы подписаны поставщиком, акцепт условий фиксируется при активации.</p>")
    return (f"<div class='card'>{_chead('file', 'Документы', 'подписанные поставщиком PDF в кабинете клиники и экземпляры, подписанные клиникой')}"
            f"<ul class='muted' style='margin:0 0 12px 18px;padding:0'>{docs}</ul>{table}</div>")


def _log_pane(cid: str, audit: list, log: str, by_what: dict) -> str:
    """Вкладка «Журнал»: события клиники словами, фильтры по разделам (ссылкой, страница отбирает сама)."""
    href = (lambda k: f"/admin/clinics/{cid}?log={k}#log" if k else f"/admin/clinics/{cid}#log")
    rows = "".join(f"<tr><td class='mono'>{esc(a['at'][:16].replace('T', ' '))}</td><td>{esc(a['who'])}</td>"
                   f"<td>{_what(a['what'])}</td><td>{esc(a['detail'])}</td></tr>" for a in audit)
    return (f"{_journal_chips(by_what, log, href)}"
            f"<div class='card'>{_chead('clock', 'Журнал', 'события этой клиники, последние 50')}"
            f"<table><tr><th>Когда (UTC)</th><th>Кто</th><th>Что</th>"
            f"<th>Подробности</th></tr>{rows or '<tr><td colspan=4 class=muted>пусто</td></tr>'}</table></div>")


def clinic_page(c, sub, issues: list, audit: list, user: str, msg: str = "",
                payments: list = (), pending: int = 0, reminders: list = (), accounts: list = (),
                devices: list = (), smsinfo: dict | None = None, names: int = 0,
                log: str = "", log_counts: dict | None = None, cabinet: list = (), active: int = 0,
                terms_html: str = "", docs: list = (), crd: dict | None = None, copie: dict | None = None) -> str:
    """`terms_html` — акты акцепта под вкладкой «Лицензия»; `docs` — экземпляры, подписанные клиникой, там же."""
    now = datetime.now(timezone.utc)
    issues, payments, accounts, devices, audit = list(issues), list(payments), list(accounts), list(devices), list(audit)
    st = license.state(_ts(sub["valid_until"]) if sub else None, sub["grace_days"] if sub else 0, now)
    cid = esc(c["id"])
    todo = _clinic_todo(c, sub, st, issues, payments, smsinfo, now, crd, copie)
    todo_html = (f"<div class='card alert'>{_chead('bell', 'Ждёт вас', 'ожидающие ноты, заявки и то, что не так')}"
                 f"<ul class='todo'>{''.join(todo)}</ul></div>" if todo
                 else "<div class='calm'>Ничего не ждёт: ожидающих нот, заявок и тревог нет</div>")
    contacts = (f"<div class='card'>{_chead('building', 'Клиника', '', '<a href=' + chr(39) + '#profile' + chr(39) + '>Изменить реквизиты</a>')}"
                f"<div class='kv'>"
                f"<div><label>Контакт</label><div class='v'>{esc(c['contact_name'] or '—')}</div></div>"
                f"<div><label>Телефон</label><div class='v'>{esc(c['phone'] or '—')}</div></div>"
                f"<div><label>E-mail</label><div class='v'>{esc(c['email'] or '—')}{_email_tag(c)}</div></div>"
                f"<div><label>Адрес</label><div class='v'>{esc(c['address'] or '—')}</div></div>"
                f"<div><label>IDNO</label><div class='v mono'>{esc(c['idno'] or '—')}</div></div>"
                f"<div><label>Идентификатор</label><div class='v mono'>{cid}</div></div>"
                f"</div></div>")
    overview = (_revoked_card(c, issues) + todo_html + _clinic_tiles(c, sub, st, issues, devices, accounts, smsinfo, now,
                                          cabinet=[c, *cabinet], active=active)
                + (_cabinet_card(c, list(cabinet), accounts) if cabinet or accounts else "") + contacts)
    edit = (f"<div class='card'>{_chead('building', 'Реквизиты', 'название, IDNO и контакты: на них уходят ноты и письма')}"
            f"<form method='post' action='/admin/clinics/{cid}/edit'><div class='grid'>"
            f"<div><label>Название *</label><input name='name' value='{esc(c['name'])}' required></div>"
            f"<div><label>IDNO</label><input name='idno' value='{esc(c['idno'])}' maxlength='13'></div>"
            f"<div><label>Контакт</label><input name='contact_name' value='{esc(c['contact_name'])}'></div>"
            f"<div><label>E-mail</label><input name='email' value='{esc(c['email'])}'></div>"
            f"<div><label>Телефон</label><input name='phone' value='{esc(c['phone'])}'></div>"
            f"<div><label>Адрес</label><input name='address' value='{esc(c['address'])}'></div></div>"
            f"<p style='margin:14px 0 0'><button class='primary'>Сохранить</button></p></form></div>")
    acc_rows = "".join(
        f"<tr><td>{esc(a['email'])}</td><td>{esc(a['provider'] if 'provider' in a.keys() else 'google')}</td>"
        f"<td>{esc(a['name'] or '—')}</td><td>{esc((a['created_at'] or '')[:10])}</td>"
        f"<td>{esc((a['last_login_at'] or '')[:16].replace('T', ' '))}</td>"
        f"<td><form method='post' action='/admin/accounts/{esc(a['id'])}/detach' style='margin:0'>"
        f"<button title='Запись удаляется; следующий вход этого аккаунта начнётся с регистрации'>"
        f"Отвязать</button></form></td></tr>" for a in accounts)
    acc_html = (f"<div class='card'>{_chead('user', 'Кабинет клиники', f'кто входит в кабинет {esc(config.BASE_URL.rstrip(chr(47)))}/cont — через Google или кодом на e-mail')}"
                f"<p class='muted' style='margin:0 0 10px'>Сменился директор: новый e-mail — во вкладке «Реквизиты», "
                f"старую запись — «Отвязать»; новый вход привяжется к клинике по ящику.</p>"
                f"<table><tr><th>E-mail</th><th>Вход</th><th>Имя</th><th>С</th><th>Последний вход</th><th></th></tr>"
                f"{acc_rows or '<tr><td colspan=6 class=muted>В кабинет ещё никто не входил</td></tr>'}</table></div>")
    dev_html = (f"<div class='card'>{_chead('monitor', 'Компьютеры', 'как программа этой клиники назвалась серверу')}"
                f"<table><tr><th>Компьютер</th><th>Версия</th><th>Канал</th>"
                f"<th>Windows</th><th>С</th><th>Последняя связь (UTC)</th><th>Файл у программы</th></tr>"
                f"{_device_rows(devices) or '<tr><td colspan=7 class=muted>Программа этой клиники ещё не выходила на связь</td></tr>'}"
                f"</table></div>")
    if log_counts is None:
        log_counts = {}
        for a in audit:
            log_counts[a["what"]] = log_counts.get(a["what"], 0) + 1
    count = {"overview": len(todo), "pay": sum(1 for p in payments if p["status"] == "pending"),
             "sms": 1 if smsinfo and smsinfo["sender_state"] in ("requested", "submitted") else 0}
    panes = {"overview": overview, "pay": _pay_pane(c, sub, st, payments, list(reminders), now, copie),
             "lic": _lic_pane(c, issues, devices) + terms_html + documents_block(c, list(docs)),
             "sms": sms_block(c, smsinfo, _module_word(sub, now)), "access": dev_html + acc_html,
             "profile": edit, "log": _log_pane(cid, audit, log, log_counts)}
    tabs = CLINIC_TABS
    if crd is not None:
        panes["catalog"] = _catalog_pane(c, crd, st)
        count["catalog"] = 1 if crd["waits"] else 0
        tabs = (*CLINIC_TABS[:-1], ("catalog", "Каталог"), CLINIC_TABS[-1])
    body = _tabbed([(k, t, panes[k], count.get(k, 0)) for k, t in tabs])
    plan_txt = (esc(sub["plan"]) + ("" if sub["plan"] == "trial" else " · " + esc(tiers.NAME[tiers.current(sub)]))
                if sub else "без файла")
    arch = ""
    if "archived_at" in c.keys() and c["archived_at"]:
        arch = (f"<div class='card'>{_chead('list', 'Клиника в архиве', esc(c['archived_at'][:16].replace('T', ' ')) + ' UTC · ' + esc(c['archived_by'] or '—'))}"
                f"<p style='margin:0 0 10px'><b>Причина:</b> {esc(c['archived_reason'] or '—')}</p>"
                f"<form method='post' action='/admin/clinics/{cid}/unarchive' style='margin:0'>"
                f"<button>Вернуть из архива</button></form></div>")
        body = body.replace("<section class='pane' data-pane='overview'>", "<section class='pane' data-pane='overview'>" + arch, 1)
    lead = (("<span class='tag mute'>в архиве</span> " if arch else "")
            + (RENOUNCED_TAG + " " if renounce.since(sub) else "")
            + f"{_tag('revoked' if _revoked(c) else st)} <span class='muted'>{plan_txt} · срок до {_d(sub['valid_until']) if sub else '—'} · IDNO {esc(c['idno'] or '—')}</span>")
    return page(c["name"], body, user, msg, pending=pending, active="clinics", lead=lead, names=names)


# ---------- кабинет клиники: страницы по-румынски ----------

CONT_MSG = {
    "google_off": "Contul clinicii nu este disponibil încă: autentificarea cu Google nu este configurată pe "
                  "acest server. Scrieți-ne.",
    "google_denied": "Autentificarea a fost anulată. Puteți încerca din nou.",
    "google_expired": "Sesiunea de autentificare a expirat sau nu s-a potrivit — încercați din nou.",
    "google_failed": "Google nu a confirmat autentificarea — încercați din nou peste un minut sau scrieți-ne.",
    "google_unverified": "Adresa de e-mail a contului Google nu este confirmată de Google — folosiți alt cont "
                         "Google sau scrieți-ne.",
    "logged_out": "Ați ieșit din cont.",
    "phone_off": "Telefonul a fost deconectat.",
    "access_removed": "Adresa a fost scoasă din contul clinicii.",
    "access_self": "Pe dvs. nu vă puteți scoate din cont: pentru a ieși, apăsați „Ieșire”.",
    "access_mailbox": "E-mailul clinicii nu se scoate din cont: prin el intră ceilalți. Pentru a-l schimba, "
                      "scrieți-ne.",
    "push_on": "Notificările au fost pornite.",
    "push_off": "Notificările au fost oprite pe acest telefon.",
    "push_saved": "Alegerile au fost salvate.",
    "push_test": "Notificarea de probă a plecat; dacă nu apare într-un minut, verificați setările telefonului.",
    "push_test_many": f"Ați trimis deja {push.TEST_PER_HOUR} notificări de probă în ultima oră. Încercați mai târziu.",
    "push_fail": "Notificarea nu a putut fi trimisă. Încercați din nou sau scrieți-ne.",
    "push_none": "Notificările nu sunt pornite pe acest telefon.",
    "registered_issued": "Clinica a fost înregistrată, perioada de probă este activă. Descărcați programul: "
                         "la prima pornire introduceți aceleași date, iar programul se activează cu codul pe "
                         "care îl trimitem pe e-mailul clinicii.",
    "registered_requested": "Clinica a fost înregistrată. Cererea de probă a fost primită — vă răspundem pe "
                            "e-mail în cel mult o zi lucrătoare.",
    "duplicate": "O clinică cu acest IDNO este deja înregistrată la DentPilot, dar codul de conectare nu a "
                 "putut fi trimis pe e-mailul ei. Am notat cererea și vă răspundem pe e-mail.",
    "linked": "Contul Google a fost conectat la clinică.",
    "saved": "Datele clinicii au fost salvate.",
    # fișa clinicii în aplicație (catalog.py)
    "card_saved": "Fișa clinicii a fost salvată.",
    "card_missing": "Completați numele, orașul, adresa și telefonul — fără ele fișa nu se afișează.",
    "card_phone": "Verificați telefonul pentru pacienți: numai cifre, spații și semnul +.",
    "card_terms": "Pentru afișare bifați „Am citit și accept Termenii și condițiile”.",
    "card_hours": "Verificați programul: ora de închidere trebuie să fie după ora de deschidere.",
    catalog.BAD_PAUSE: "Verificați pauza: completați ambele ore, iar sfârșitul trebuie să fie după început.",
    catalog.PAUSE_DAYS: "Alegeți zilele pauzei sau ștergeți pauza.",
    **{f"{catalog.PAUSE_OUT}{i}": f"{d.capitalize()}: pauza trebuie să înceapă după deschidere și să se termine înainte de "
                                  "închidere." for i, d in enumerate(catalog.DAYS)},
    **{f"{catalog.PAUSE_TWICE}{i}": f"{d.capitalize()}: ziua este în două pauze. Lăsați-o în una singură."
       for i, d in enumerate(catalog.DAYS)},
    "cereri_on": "Primiți cereri de programare. Verificați că recepția vede „Cereri” în program. Telefoanele cu "
                 "notificări pornite vor anunța și cererile noi.",
    "cereri_off": "Nu mai primiți cereri noi. Cele deja trimise ajung în program.",
    "idno_taken": "Acest IDNO este deja înregistrat la altă clinică — scrieți-ne.",
    "note_created": "Nota de plată a fost creată: datele pentru plată sunt mai jos și pe e-mail.",
    "note_exists": "Aveți deja o notă de plată în așteptare — datele pentru plată sunt mai jos.",
    "note_replaced": "Nota de plată a fost înlocuită: datele noii note sunt mai jos și pe e-mail — nota veche nu "
                     "se mai plătește.",
    "need_terms": "Pentru plată bifați „Am citit și accept Termenii și condițiile”.",
    "card_paid": "Banca a confirmat deja plata cu cardul: termenul se prelungește automat, iar confirmarea vine "
                 "pe e-mail.",
    "note_gone": "Această notă de plată nu mai așteaptă plata — reîncărcați pagina.",
    "no_card": "Plata cu cardul nu este disponibilă acum — plătiți prin transfer bancar, cu referința din notă.",
    "tier_not_sold": "Varianta aleasă nu se poate plăti acum online — alegeți altă variantă sau scrieți-ne.",
    # accesul de pe telefon la plată (payments.OPT_CODES)
    "opt_alege": "Alegeți mai întâi: cu sau fără acces de pe telefon.",
    "opt_nu": "Acest număr de persoane nu se poate plăti acum cu varianta aleasă — alegeți din nou.",
    "opt_acord": "Mai întâi acceptați acordul privind copia pe server.",
    "opt_rest": "Pentru mai multe persoane plătiți mai întâi diferența pentru restul perioadei, în secțiunea „Acces de pe telefon”; "
                "apoi prelungiți abonamentul.",
    "opt_add": "Opțiunea „Acces de pe telefon” se adaugă din contul clinicii, după intrarea cu Google sau cu codul pe e-mail.",
    "opt_nou": "Suma s-a calculat din nou, la ziua de azi: verificați nota nouă, apoi plătiți. Nota veche nu se mai plătește.",
    "opt_gratis": "Gata: accesul de pe telefon este mărit, fără plată până la sfârșitul perioadei. "
                  "Dacă aveați o notă pentru perioada următoare, am înlocuit-o: nota nouă vine pe e-mail, cea veche nu se mai plătește.",
    "copie_paid": "Banca a confirmat deja plata cu cardul: opțiunea se activează în câteva minute, iar confirmarea vine pe e-mail.",
    "need_idno": "Pentru abonament completați mai întâi IDNO-ul clinicii (13 cifre), în datele clinicii.",
    "maib_failed": "Pagina de plată cu cardul nu a putut fi creată acum — încercați din nou sau alegeți "
                   "transferul bancar.",
    "bad_months": "Alegeți o lună sau un an.",
    "closed": "Cererea clinicii a fost închisă — scrieți-ne.",
    # вход кодом на e-mail
    "bad_email": "Introduceți o adresă de e-mail validă.",
    "login_limited": "Prea multe coduri cerute — încercați peste o oră sau scrieți-ne.",
    # страница оплаты из программы
    "pay_need_idno": "Pentru abonament indicați IDNO-ul clinicii (13 cifre) — îl puteți completa chiar aici.",
    "idno_locked": "IDNO-ul clinicii este deja înregistrat și nu se schimbă de aici — îl puteți modifica în "
                   "contul clinicii.",
    "mail_failed": "Nu am putut trimite e-mailul cu codul — încercați din nou peste un minut sau scrieți-ne.",
    # SMS › numele expeditorului și cererea (sms_paper.py)
    "sms_requested": "Cererea pentru numele expeditorului a fost înregistrată. Descărcați cererea completată, "
                     "semnați-o și încărcați-o mai jos.",
    "sms_requested_data": "Cererea pentru numele expeditorului a fost înregistrată. Completați mai întâi datele "
                          "clinicii, în fila „Clinica” — apoi descărcați cererea de aici.",
    "sms_name": "Numele expeditorului: până la 11 caractere — litere latine, cifre, spațiu, punct sau cratimă, "
                "cel puțin o literă.",
    "sms_name_taken": "Acest nume de expeditor este deja folosit sau cerut de altă clinică — alegeți alt nume.",
    "sms_not_offered": "Modulul SMS nu este disponibil acum pentru clinica dvs.",
    # SMS › pachete din cont: коды отказа — те же, что у программы (sms.CODES), слова — кабинета
    "sms_note_created": "Nota de plată pentru pachetul SMS a fost creată: datele pentru plată sunt mai jos și pe "
                        "e-mail.",
    "sms_note_exists": "Aveți deja o notă de plată pentru un pachet SMS în așteptare — datele pentru plată sunt "
                       "mai jos.",
    "sms_note_replaced": "Nota de plată pentru pachetul SMS a fost înlocuită: datele noii note sunt mai jos și pe "
                         "e-mail — nota veche nu se mai plătește.",
    "sms_card_paid": "Banca a confirmat deja plata cu cardul: SMS-urile se adaugă automat, iar confirmarea vine "
                     "pe e-mail.",
    "sms_name_note_created": "Nota de plată pentru numele de expeditor a fost creată: datele pentru plată sunt mai "
                             "jos și pe e-mail.",
    "sms_name_note_exists": "Aveți deja o notă de plată pentru numele de expeditor în așteptare — datele pentru "
                            "plată sunt mai jos.",
    "sms_no_name": "Numele propriu de expeditor nu este disponibil încă.",
    "sms_name_none": "Cereți mai întâi numele de expeditor al clinicii.",
    "sms_name_paid": "Anul numelui este deja plătit; se numără din ziua aprobării.",
    "sms_name_free": "Numele expeditorului (până la 11 caractere) este inclus în DentPilot Premium plătit pe un an "
                     "— anul numelui nu se plătește acum.",
    "sms_pack": "Alegeți un pachet din listă.",
    "sms_no_packs": "Pachetele SMS nu sunt disponibile încă.",
    "sms_need_idno": "Pentru nota de plată completați mai întâi IDNO-ul clinicii (13 cifre), în datele clinicii.",
    "sms_unconfigured": "Modulul SMS nu este disponibil încă pe server.",
    "sms_off": "Modulul SMS este oprit. Pentru reluare, contactați-ne.",
    "sms_basic": "Modulul SMS face parte din DentPilot Plus și Premium: îl porniți plătind varianta Plus sau Premium, în "
                 "fila „Abonament și plăți”. SMS-urile rămase nu se pierd.",
    "sms_plan": "Pachetele SMS se cumpără cu abonament activ — prelungiți mai întâi abonamentul, în fila "
                "„Abonament și plăți”.",
    "sms_paper_state": "Cererea se descarcă și se încarcă doar pentru un nume cerut și încă nedepus la SMS.MD.",
    "sms_paper_data": "Pentru cerere completați mai întâi datele clinicii: IDNO, adresa, telefonul.",
    "sms_paper_rep": "Scrieți numele și prenumele reprezentantului legal care semnează cererea.",
    "sms_paper_ok": "Cererea semnată a fost primită. O depunem la SMS.MD; aprobarea durează 1–2 zile lucrătoare.",
    "sms_paper_pay": "Cererea semnată a fost primită. Mai rămâne plata anului numelui — mai jos, cu cardul sau prin "
                     "transfer: fără plată, numele aprobat nu se folosește și SMS-urile pleacă de la «DentPilot».",
    "sms_paper_big": "Fișierul este prea mare: cererea semnată se încarcă PDF, până la 5 MB.",
    "sms_paper_pdf": "Fișierul nu este PDF. Încărcați cererea semnată ca PDF (scanată sau semnată electronic).",
    "sms_paper_empty": "Alegeți fișierul PDF al cererii semnate.",
    # clinicile contului (filiale)
    "clinic_added": "Clinica a fost adăugată în cont și licența ei este activă. Instalați programul cu codul de mai "
                    "jos; nota de plată pentru prima perioadă este în contul clinicii și pe e-mailul ei.",
    "clinic_added_wait": "Clinica a fost adăugată în cont, iar nota de plată pentru prima perioadă este gata. "
                         "Licența o activăm noi, de obicei în aceeași zi lucrătoare; între timp puteți instala "
                         "programul cu codul de mai jos.",
    "add_unpaid": "Achitați mai întâi nota clinicii {name} ({ref}), apoi puteți adăuga o clinică nouă.",
    "add_need_idno": "Indicați IDNO-ul clinicii noi (13 cifre) — fără el nu se emite licența abonamentului. Poate fi "
                     "același ca la celelalte clinici din cont.",
    "need_address": "Indicați adresa clinicii — după ea deosebiți clinicile în listă.",
    "clinics_max": "În cont sunt deja prea multe clinici — scrieți-ne.",
    "add_duplicate": "O clinică cu acest IDNO sau e-mail este deja înregistrată la DentPilot și nu este în contul "
                     "dvs. — scrieți-ne.",
    "pick_clinic": "Pagina era deschisă pentru altă clinică — reîncărcați pagina și încercați din nou.",
    "code_limit": "Prea multe coduri cerute pentru această clinică — încercați peste o oră.",
    "in_group": "Abonamentul acestei clinici este în nota comună — plătiți nota comună sau anulați-o, apoi faceți "
                "o notă separată.",
    "group_created": "Nota comună a fost creată: datele pentru plată sunt mai jos și pe e-mail.",
    "group_replaced": "Nota comună a fost creată și înlocuiește notele în așteptare ale clinicilor incluse — pe "
                      "acelea nu le mai plătiți.",
    "group_cancelled": "Nota comună a fost anulată — clinicile se pot plăti separat sau într-o notă comună nouă.",
    "group_empty": "Alegeți varianta pentru cel puțin o clinică.",
    "group_too_many": f"Într-o notă comună intră cel mult {pay.GROUP_MAX} clinici.",
    "need_idno_payer": "Pentru nota comună completați IDNO-ul primei clinici din notă (13 cifre): ea apare ca "
                       "beneficiar în contul de plată.",
    "group_gone": "Nota comună nu mai așteaptă plata — reîncărcați pagina.",
    # intrarea din program (contlink.py): doar clinica acestui program
    "cont_program_only": "Ați intrat din programul clinicii: vedeți doar această clinică. Celelalte clinici ale "
                         "contului, nota comună și adăugarea unei clinici — după intrarea cu Google sau cu codul "
                         "pe e-mail.",
    # documente (contracts.py)
    "doc_ok": "Exemplarul semnat de clinică a fost primit și păstrat în contul clinicii.",
    "doc_kind": "Alegeți documentul: contractul de licență sau acordul de prelucrare a datelor.",
    # accesul de pe telefon (optiune.py)
    "acord_ok": "Acordul privind copia pe server este acceptat. Actul rămâne în fila „Documente”.",
    "acord_vechi": "Acordul a fost actualizat între timp. Citiți versiunea nouă și acceptați-o.",
    "acord_lipsa": "Acordul privind copia pe server nu este încă publicat — reveniți mai târziu sau scrieți-ne.",
    "acord_bifa": "Bifați că ați citit și acceptați acordul privind copia pe server.",
    "doc_empty": "Alegeți fișierul PDF al exemplarului semnat.",
    "doc_pdf": "Fișierul nu este PDF. Încărcați exemplarul semnat ca PDF (semnat electronic sau scanat).",
    "doc_big": f"Fișierul este prea mare: exemplarul semnat se încarcă PDF, până la {contracts.MAX_BYTES // (1024 * 1024)} MB.",
    "doc_missing": "Acest document nu este încă publicat de furnizor — reveniți mai târziu sau scrieți-ne.",
}
# вкладка «Abonament și plăți» отозванной клиники: ни формы ноты, ни карты (revoke.py)
_CONT_REVOKED_PAY = ("<p class='lic' style='margin:0'>Licența clinicii a fost retrasă de DentPilot — plata abonamentului "
                     f"nu este disponibilă. Pentru detalii scrieți-ne la {esc(config.SUPPORT_EMAIL)}.</p>")
_CONT_OK = {"opt_nou", "opt_gratis", "copie_paid", "acord_ok", "logged_out", "phone_off", "access_removed", "push_on", "push_off", "push_saved", "push_test", "registered_issued", "registered_requested", "saved", "card_saved", "cereri_on", "cereri_off", "note_created", "note_exists",
            "note_replaced", "card_paid", "clinic_added", "clinic_added_wait", "group_created",
            "group_replaced", "group_cancelled",
            "linked", "sms_requested", "sms_requested_data", "sms_paper_ok", "sms_paper_pay", "doc_ok", "sms_note_created", "sms_note_exists",
            "sms_note_replaced", "sms_card_paid", "sms_name_note_created", "sms_name_note_exists"}
SENDER_RO = {"none": ("mute", "fără nume propriu"), "requested": ("warn", "cerere în lucru"),
             "submitted": ("warn", "la operatori"), "active": ("ok", "aprobat"), "rejected": ("bad", "respinsă")}
# одобренное имя, от которого SMS не идут (sms.name_year): вместо зелёного «aprobat»
YEAR_RO = {sms.Y_UNPAID: ("warn", "aprobat, anul neplătit"), sms.Y_OVER: ("warn", "anul s-a încheiat")}
# Слова карточки имени отправителя — одни на карточку и на гид (`sms_guide.py`): гид называет
# кнопки и шаги так, как они написаны в кабинете
NAME_CARD = "SMS · numele expeditorului"
NAME_FIELD = "Numele expeditorului"
NAME_ASK, NAME_ASK_OTHER, NAME_OTHER = "Cere numele", "Cere alt nume", "Alt nume"
NAME_RULE = "Maximum 11 caractere: litere latine, cifre, spațiu, punct sau cratimă"
NAME_REP = "Reprezentantul legal care semnează (nume, prenume)"
NAME_DOWNLOAD = "Descarcă cererea (PDF)"
NAME_UPLOAD = "Încarcă cererea semnată"
NAME_TRANSFER = "Transfer bancar — primesc nota de plată"
NAME_RENEW = "Prelungește numele cu încă un an"
NAME_PAID = "plătit"
NAME_PAID_WAIT = "Anul este plătit; se numără din ziua aprobării."
NAME_FREE = "inclus în Premium anual"       # подарок Premium на год: год имени не платится (sms.Y_FREE)


def name_free_line(until) -> str:
    """Одна фраза кабинета о подарке годового Premium: имя без оплаты года до конца оплаченного года Premium."""
    return (f"Numele expeditorului (până la 11 caractere) este inclus în DentPilot Premium plătit pe un an, până la "
            f"{_ro(until)}: anul numelui nu se plătește. După această dată, dacă Premium nu este plătit din nou pe un "
            f"an, anul numelui se plătește.")
NAME_UNPAID = "Fără plată, numele aprobat nu se folosește: SMS-urile pleacă de la «DentPilot»."
NAME_MISSING = "Pentru cerere lipsesc datele clinicii"
DATA_CARD, DATA_SAVE = "Datele clinicii", "Salvează"
# шаги карточки по порядку: (заголовок, слова после двоеточия); у «pay» слова — для неоплаченного года
NAME_STEPS = {
    "download": ("Descărcați cererea completată", "formularul SMS.MD cu datele clinicii și numele cerut."),
    "sign": ("Semnați-o", "de mână, apoi scanați-o, sau cu semnătura electronică (MSign)."),
    "upload": ("Încărcați cererea semnată", "PDF, până la 5 MB."),
    "pay": ("Plătiți anul numelui", "numele propriu se plătește pe un an — comandați nota de plată mai jos, cu "
                                    "cardul sau prin transfer. " + NAME_UNPAID),
    "submit": ("O depunem la SMS.MD", "aprobarea operatorilor durează 1–2 zile lucrătoare."),
}
STATE_RO = {"active": ("ok", "activă"), "grace": ("warn", "expirată — perioada de plată"),
            "readonly": ("bad", "regim de citire"), "none": ("mute", "neactivată"),
            "revoked": ("bad", "licență retrasă")}
# срок на оплату первой ноты клиники из кабинета (payments.ADVANCE): активна, но не оплачена
ADVANCE_TAG = ("warn", "nota de plată")
PAY_RO = {"pending": ("warn", "în așteptare"), "paid": ("ok", "plătită"), "rejected": ("bad", "respinsă")}
# Кабинет — свой стиль по токенам сайта (Inter с сайта: шрифты Pages отдаются с CORS *); тексты
# страниц — поведение, их держат cloud/tests: правя раскладку, слова не менять
_CONT_CSS = _FONTS + """
:root{--ink:#16232B;--muted:#5B6B72;--line:#E6EDEB;--teal:#0E9F8A;--teal-d:#0B7F70;--teal-soft:#E9F6F3;--bg:#F4F8F7;--shadow:0 1px 2px rgba(11,43,38,.04),0 18px 44px -22px rgba(11,43,38,.18)}
*{box-sizing:border-box}
html{background:var(--bg)}
body{margin:0;background:var(--bg);color:var(--ink);font-family:'Inter',system-ui,-apple-system,'Segoe UI',sans-serif;-webkit-font-smoothing:antialiased;line-height:1.5}
a{color:var(--teal-d)}
.top{position:sticky;top:0;z-index:5;background:rgba(255,255,255,.88);backdrop-filter:blur(14px) saturate(1.2);border-bottom:1px solid var(--line)}
.top-in{max-width:1120px;margin:0 auto;padding:0 24px;height:64px;display:flex;align-items:center;gap:14px}
.logo{display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--ink);font-weight:700;font-size:16px}
.logo .ic{width:42px;display:inline-flex;flex:none}.logo .ic svg{width:42px;height:auto;display:block}.logo .wm{font-weight:800;letter-spacing:-.03em;color:var(--teal)}.logo .wm .d{color:#1E3A8A}
.logo .sub{font-weight:500;color:var(--muted);font-size:14px}
.acc{margin-left:auto;display:flex;align-items:center;gap:8px;background:#fff;border:1px solid var(--line);border-radius:999px;padding:4px 6px 4px 4px}
.acc .av{width:30px;height:30px;border-radius:50%;background:var(--teal-soft);color:var(--teal-d);display:inline-flex;align-items:center;justify-content:center;font-weight:700;font-size:12.5px;flex:none}
.acc .em{font-size:13.5px;color:var(--ink);max-width:28vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.acc form{margin:0}.acc button{background:transparent;border:0;border-left:1px solid var(--line);border-radius:0;color:var(--muted);padding:4px 8px 4px 10px;font:inherit;font-size:13.5px;font-weight:600;cursor:pointer}
.acc button:hover{color:var(--teal-d)}
.site{margin-left:auto;text-decoration:none;color:var(--muted);font-size:14px;font-weight:500}
.lng{margin-left:auto;display:flex;gap:2px;padding:2px;border:1px solid var(--line);border-radius:999px;background:#fff;font-size:13px;font-weight:600}
.lng a,.lng b{padding:4px 10px;border-radius:999px;text-decoration:none;color:var(--muted);line-height:1.4}
.lng b{background:var(--teal-soft);color:var(--teal-d)}.lng a:hover{color:var(--teal-d)}
.lng~.site,.lng~.acc{margin-left:0}
.wrap{max-width:1120px;margin:0 auto;padding:32px 24px 72px}
.eyebrow{display:inline-flex;align-items:center;gap:8px;font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:var(--teal-d);margin:0 0 10px}
.eyebrow:before{content:'';width:6px;height:6px;border-radius:50%;background:var(--teal)}
h1{font-size:clamp(26px,3.6vw,34px);letter-spacing:-.025em;margin:0 0 8px;line-height:1.15}
.lead{color:var(--muted);font-size:16px;line-height:1.55;margin:0 0 22px;max-width:48em}
.card{background:#fff;border:1px solid var(--line);border-radius:18px;padding:22px 24px;box-shadow:var(--shadow);margin:0 0 18px}
.chead{display:flex;align-items:center;gap:12px;margin:0 0 14px;flex-wrap:wrap}
.chead .ico{width:38px;height:38px;border-radius:11px;background:var(--teal-soft);color:var(--teal-d);display:inline-flex;align-items:center;justify-content:center;flex:none}
.chead h2{font-size:16.5px;margin:0;letter-spacing:-.01em}.chead .sub{font-size:13px;color:var(--muted);margin:2px 0 0}
.chead .right{margin-left:auto}
.grid2{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:18px;margin:0 0 18px}
.grid2 .card{margin:0;display:flex;flex-direction:column}
.hero{display:grid;grid-template-columns:minmax(0,1fr) 340px;padding:0;overflow:hidden}
.hero .main{padding:26px 28px}
.hero .side{background:linear-gradient(160deg,#0E9F8A 0%,#0B7F70 100%);color:#fff;padding:26px 24px;display:flex;flex-direction:column;gap:10px}
.hero .side .eyebrow{color:rgba(255,255,255,.78)}.hero .side .eyebrow:before{background:rgba(255,255,255,.6)}
.hero .side .big{font-size:27px;font-weight:700;letter-spacing:-.02em;line-height:1.1}
.hero .side .small{font-size:13.5px;color:rgba(255,255,255,.82);line-height:1.5}
.hero .side .small a{color:#fff}
.hero .side .actions{margin-top:auto;display:flex;flex-direction:column;gap:8px;padding-top:8px}
.hero .side a.btn{background:#fff;color:var(--teal-d);border-color:#fff;width:100%}
.hero .side a.btn:hover{background:var(--teal-soft);border-color:var(--teal-soft);color:var(--teal-d)}
.hero .side a.btn.ghost{background:transparent;color:#fff;border-color:rgba(255,255,255,.55)}
.hero .side a.btn.ghost:hover{background:rgba(255,255,255,.12);border-color:#fff;color:#fff}
.lic{font-size:18px;line-height:1.45;margin:0 0 6px}
.bar{height:8px;border-radius:999px;background:#E6EFEC;overflow:hidden;margin:16px 0 8px}
.bar>span{display:block;height:100%;border-radius:999px;background:var(--teal)}
.bar.warn>span{background:#D97706}.bar.bad>span{background:#DC2626}
.days{display:flex;justify-content:space-between;gap:12px;font-size:13px;color:var(--muted)}.days span:first-child{white-space:nowrap}
.dev{list-style:none;padding:0;margin:0}
.dev li{display:flex;align-items:flex-start;gap:12px;padding:10px 0;border-top:1px solid #EEF2F1;font-size:14px;line-height:1.45}
.dev li:first-child{border-top:0;padding-top:0}
.dev .dot{width:8px;height:8px;border-radius:50%;background:var(--teal);margin-top:7px;flex:none}
.dev .dot.old{background:#D97706}
.dev .when{color:var(--muted);font-size:13px}
.empty{color:var(--muted);font-size:14px;line-height:1.5;padding:12px 14px;background:var(--bg);border-radius:12px}
label{display:block;font-size:13px;color:var(--muted);margin:10px 0 5px;font-weight:500}
input,select{font:inherit;font-size:15px;padding:11px 13px;border:1px solid #D8E2DF;border-radius:10px;width:100%;background:#fff;color:var(--ink)}
input:focus,select:focus{outline:none;border-color:var(--teal);box-shadow:0 0 0 3px rgba(14,159,138,.18)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:0 20px}
button.primary,a.btn{display:inline-flex;align-items:center;justify-content:center;gap:10px;background:var(--teal);color:#fff;border:1px solid var(--teal);border-radius:10px;padding:12px 22px;font:inherit;font-size:15px;font-weight:600;cursor:pointer;text-decoration:none;transition:background .15s,border-color .15s,color .15s}
button.primary:hover,a.btn:hover{background:var(--teal-d);border-color:var(--teal-d);color:#fff}
a.btn.second{background:#fff;color:var(--ink);border-color:#D8E2DF}a.btn.second:hover{background:var(--teal-soft);color:var(--teal-d);border-color:var(--teal)}
button:not(.primary){background:#fff;border:1px solid #D8E2DF;color:var(--ink);border-radius:10px;padding:10px 16px;font:inherit;font-size:14.5px;font-weight:500;cursor:pointer}
a.gbtn{display:inline-flex;align-items:center;justify-content:center;gap:12px;background:#fff;color:var(--ink);border:1px solid #D8E2DF;border-radius:12px;padding:14px 24px;font-size:15.5px;font-weight:600;text-decoration:none;width:100%;box-shadow:0 1px 2px rgba(11,43,38,.06)}
a.gbtn:hover{border-color:var(--teal);color:var(--teal-d)}
.banner{padding:12px 16px;border-radius:12px;margin:0 0 18px;font-size:14.5px}
.banner.ok{background:#ECFDF5;color:#065F46}.banner.err{background:#FEF2F2;color:#B91C1C}
.tag{display:inline-block;padding:3px 10px;border-radius:999px;font-size:12.5px;font-weight:600;vertical-align:middle}
.tag.ok{background:#ECFDF5;color:#065F46}.tag.warn{background:#FFFBEB;color:#B45309}.tag.bad{background:#FEF2F2;color:#B91C1C}.tag.mute{background:#EEF2F1;color:#5B6B72}
.mono{font-family:ui-monospace,Consolas,monospace;font-size:13px}.muted{color:var(--muted);font-size:14px;line-height:1.5}
table{border-collapse:collapse;width:100%;font-size:14px}th,td{text-align:left;padding:10px;border-bottom:1px solid #EEF2F1;vertical-align:top}
th{color:var(--muted);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.05em}
tr:last-child td{border-bottom:0}
.tscroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
pre.pay{background:var(--bg);border:1px solid var(--line);border-radius:14px;padding:16px 18px;font:inherit;font-size:14.5px;white-space:pre-wrap;margin:12px 0;line-height:1.55}
.price{display:inline-flex;gap:6px;align-items:baseline;background:var(--teal-soft);color:var(--teal-d);border-radius:10px;padding:6px 12px;font-size:13.5px;font-weight:600;white-space:nowrap}
.steps{margin:0 0 16px;padding:0 0 0 22px;color:var(--muted);font-size:14px;line-height:1.5}.steps li{margin:0 0 6px}.steps b{color:var(--ink)}
label.chk{display:flex;gap:10px;align-items:flex-start;color:var(--ink);font-size:14.5px;font-weight:400;margin:14px 0 4px}
label.chk input{width:auto;margin-top:3px}
.foot{font-size:13px;color:#7C8B91;margin-top:36px;border-top:1px solid var(--line);padding-top:16px;line-height:1.6}
.split{display:grid;grid-template-columns:minmax(0,1fr) 380px;gap:18px;align-items:start}
.split .card{margin:0}
.perks{list-style:none;padding:0;margin:0}.perks li{display:flex;gap:10px;align-items:flex-start;font-size:14.5px;line-height:1.45;margin:0 0 10px}
.perks svg{flex:none;margin-top:2px}.chip{display:inline-block;background:var(--teal-soft);color:var(--teal-d);border-radius:999px;padding:5px 12px;font-size:13.5px;font-weight:600}
.narrow{max-width:560px;margin:0 auto}
.auth{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);border-radius:22px;overflow:hidden;box-shadow:var(--shadow);border:1px solid var(--line);background:#fff;margin-top:6px}
.auth .brand{background:linear-gradient(160deg,#0E9F8A 0%,#0B7F70 100%);color:#fff;padding:40px 36px;display:flex;flex-direction:column;gap:18px}
.auth .brand .mark{width:64px;display:inline-flex;color:#fff}.auth .brand .mark svg{width:64px;height:auto;display:block}
.auth .brand h2{font-size:clamp(24px,3vw,30px);margin:0;letter-spacing:-.02em;line-height:1.15}
.auth .brand p{margin:0;color:rgba(255,255,255,.85);font-size:15px;line-height:1.55}
.auth .brand .perks li{color:#fff}.auth .brand .perks svg path{stroke:#fff}
.auth .brand .fine{margin-top:auto;font-size:13px;color:rgba(255,255,255,.72);line-height:1.5}
.auth .form{padding:40px 36px}
.auth .form h2{margin:0 0 6px;font-size:22px;letter-spacing:-.015em}
.or{display:flex;align-items:center;gap:12px;color:var(--muted);font-size:13px;margin:4px 0 14px}
.or:before,.or:after{content:'';flex:1;height:1px;background:var(--line)}
/* выбор варианта абонемента (23.10): карточки Basic / Plus, срок, сумма, галочка условий */
.tiers{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin:4px 0 18px}
label.tier{position:relative;display:flex;flex-direction:column;gap:6px;border:1.5px solid #D8E2DF;border-radius:16px;padding:16px 18px;margin:0;cursor:pointer;background:#fff;color:var(--ink);font-size:14.5px;font-weight:400}
label.tier:has(input:checked){border-color:var(--teal);box-shadow:0 0 0 3px rgba(14,159,138,.14);background:linear-gradient(180deg,#F2FBF8,#fff 60%)}
label.tier input{position:absolute;top:16px;right:16px;width:18px;height:18px;margin:0;accent-color:var(--teal)}
.tier .nm{font-weight:700;font-size:17px;letter-spacing:-.01em;padding-right:26px}.tier .what{font-size:13px;color:var(--muted);margin-top:-4px}
.tier .pr{font-size:28px;font-weight:800;letter-spacing:-.02em;line-height:1.1;margin-top:6px}.tier .pr small{font-size:14px;font-weight:600;color:var(--muted)}
.tier .yr{font-size:13px;color:var(--muted)}
.tier ul{list-style:none;padding:0;margin:8px 0 0}.tier li{display:flex;gap:8px;align-items:flex-start;margin:0 0 6px;font-size:14px;line-height:1.4}
.tier li svg{flex:none;margin-top:1px}.tier li.no{color:var(--muted)}.tier .fine{font-size:12.5px;color:var(--muted);margin-top:auto;padding-top:6px}
.seg{display:inline-flex;background:#EEF2F1;border-radius:12px;padding:4px;gap:4px;flex-wrap:wrap}
.seg label{margin:0;padding:8px 14px;border-radius:9px;cursor:pointer;font-size:14.5px;color:var(--ink);font-weight:600;display:flex;gap:8px;align-items:center}
.seg label input{width:auto;margin:0;accent-color:var(--teal)}.seg label:has(input:checked){background:#fff;box-shadow:0 1px 2px rgba(11,43,38,.12)}
.gift{font-weight:600;font-size:12px;color:var(--teal-d);background:var(--teal-soft);border-radius:999px;padding:2px 8px}
.total{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap;background:var(--bg);border:1px solid var(--line);border-radius:14px;padding:14px 16px;margin:16px 0 4px}
.total .t{font-size:14px;color:var(--muted)}.total .t b{color:var(--ink)}.total .s{font-size:22px;font-weight:800;letter-spacing:-.02em}
.note{font-size:13px;color:var(--muted);line-height:1.5;margin:10px 0 0}.terms{border-top:1px solid var(--line);margin-top:18px;padding-top:6px}
.btns{margin:14px 0 0;display:flex;gap:10px;flex-wrap:wrap}
.pay-ways{display:flex;flex-wrap:wrap;align-items:center;gap:12px 16px;margin:14px 0 0}.pay-ways img{display:block;flex:none}
.lbl{display:block;font-size:13px;color:var(--muted);margin:16px 0 8px;font-weight:500}
details.more summary{cursor:pointer;color:var(--teal-d);font-size:14px;font-weight:600}details.more{margin:16px 0 0}
.ok-list{display:grid;grid-template-columns:auto 1fr;gap:6px 16px;font-size:14.5px;margin:14px 0}.ok-list dt{color:var(--muted)}.ok-list dd{margin:0;font-weight:600}.ok-list dd.plain{font-weight:400}
/* clinicile contului (26.10, filiale): rând = clinică, cea deschisă — cu bara turcoaz */
.clist{border:1px solid var(--line);border-radius:14px;overflow:hidden}
.crow{display:grid;grid-template-columns:minmax(0,1fr) 190px 200px 100px 236px;gap:14px;align-items:center;padding:14px 16px;border-top:1px solid #EEF2F1;background:#fff}
.crow:first-child{border-top:0}
.crow.on{background:linear-gradient(90deg,#F2FBF8,#fff 70%);box-shadow:inset 3px 0 0 var(--teal)}
.crow .nm{font-weight:700;font-size:15px;color:var(--ink);text-decoration:none}.crow a.nm:hover{color:var(--teal-d)}
.crow .ad{display:block;font-size:13px;color:var(--muted);margin-top:2px}
.crow .k{display:block;font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;font-weight:600;margin:0 0 2px}
.crow .v{font-size:14px;line-height:1.4}.crow .v .tag{margin-left:4px}
.crow .act{display:flex;gap:8px;justify-content:flex-end;flex-wrap:wrap}.crow .act form{margin:0}
.crow .here{font-size:12.5px;font-weight:600;color:var(--teal-d);background:var(--teal-soft);border-radius:999px;padding:4px 10px;white-space:nowrap}
a.btn.sm,button.sm{padding:8px 14px;font-size:14px;border-radius:9px}
.addline{display:flex;gap:14px;align-items:center;justify-content:space-between;flex-wrap:wrap;border-top:1px solid var(--line);margin-top:16px;padding-top:14px}
.addline p{margin:0;font-size:14px;color:var(--muted);line-height:1.5;max-width:38em}.addline b{color:var(--ink)}
.code{display:flex;gap:8px;justify-content:center;margin:20px 0 8px}
.code span{width:52px;height:64px;border:1.5px solid var(--teal);border-radius:12px;display:inline-flex;align-items:center;justify-content:center;font:700 32px/1 ui-monospace,Consolas,monospace;color:var(--ink);background:#F2FBF8}
.code-sub{text-align:center;font-size:14px;color:var(--muted);margin:0 0 18px}
.warnbox{background:#FFFBEB;border:1px solid #FDE68A;color:#78350F;border-radius:12px;padding:12px 14px;font-size:14px;line-height:1.5;margin:16px 0 0}
.hint{font-size:13px;color:var(--muted);margin:4px 0 0}
.side-code{margin:0}.side-code button{width:100%;background:transparent;color:#fff;border-color:rgba(255,255,255,.55);font-weight:600}
.side-code button:hover{background:rgba(255,255,255,.12);border-color:#fff}
.gsel{width:100%;font-size:14px;padding:9px 10px}
@media (max-width:720px){.crow{grid-template-columns:1fr 1fr;gap:10px 14px}.crow .who{grid-column:1/-1}.crow .act{grid-column:1/-1;justify-content:stretch}.crow .act>*{flex:1}.crow .act a.btn,.crow .act button{width:100%}.code{gap:5px}.code span{width:40px;height:52px;font-size:26px}}
@media (max-width:900px){.hero{grid-template-columns:1fr}.grid2{grid-template-columns:1fr}.split{grid-template-columns:1fr}.auth{grid-template-columns:1fr}.auth .brand{padding:28px 22px}.auth .form{padding:26px 22px}}
@media (max-width:720px){.auth .brand .mark,.auth .brand .perks{display:none}.auth .brand{gap:12px}.lng a,.lng b{padding:4px 8px}.top-in:has(.lng){gap:8px}}
/* вкладки кабинета (29.10, вариант 1 Олега): полоса под заголовком, метка адреса, без перезагрузки */
.ctabs{display:flex;gap:2px;border-bottom:1px solid var(--line);margin:0 0 20px;overflow-x:auto;overflow-y:hidden;scrollbar-width:none}
.ctabs a{display:inline-flex;align-items:center;gap:8px;padding:11px 16px;margin-bottom:-1px;border-bottom:2px solid transparent;color:var(--muted);text-decoration:none;font-weight:600;font-size:14.5px;white-space:nowrap}
.ctabs a svg{opacity:.75}.ctabs a:hover{color:var(--ink)}.ctabs a.on{color:var(--teal-d);border-bottom-color:var(--teal)}.ctabs a.on svg{opacity:1}
.ctabs .n{min-width:20px;height:20px;padding:0 6px;border-radius:999px;background:#FFF3D6;color:#B45309;font-size:12px;display:inline-flex;align-items:center;justify-content:center}
.tabbed:not(.js) .ctabs{display:none}.tabbed.js .pane{display:none}.tabbed.js .pane.on{display:block}
.pane>.card:last-child,.pane>.grid2:last-child{margin-bottom:0}
/* клиники кабинета под заголовком: чипы, на телефоне — список */
.cpick{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:-6px 0 18px}
.cpick a{display:inline-flex;align-items:center;gap:8px;padding:7px 12px 7px 10px;border-radius:999px;border:1px solid #D8E2DF;background:#fff;color:var(--ink);text-decoration:none;font-size:14px;font-weight:600}
.cpick a .tag{font-size:11.5px;padding:2px 8px}.cpick a.on{border-color:var(--teal);background:var(--teal-soft);color:var(--teal-d)}
.cpick a.add{color:var(--teal-d);border-style:dashed}.cpick .k{font-size:13px;color:var(--muted);margin-right:4px}
.cpick-sel{display:none;margin:-6px 0 18px}
@media (max-width:720px){.ctabs{margin:0 -16px 18px;padding:0 16px}.ctabs a{padding:10px 12px;font-size:14px}.cpick{display:none}.cpick-sel{display:block}}
@media (max-width:720px){.seg{display:grid;grid-template-columns:1fr}.seg label{padding:10px 12px}.total .s{font-size:20px}.chead .right{margin-left:0;flex-basis:100%}.price{white-space:normal}.wrap{padding:22px 16px 48px}.top-in{padding:0 16px;height:60px}.logo .sub{display:none}.acc .em{display:none}.card{padding:18px 16px;border-radius:16px}.hero .main{padding:20px 18px}.hero .side{padding:20px 18px}button.primary,a.btn,a.gbtn{width:100%}}
"""
# Знак — SVG-строки с bot/app/brand.py (mark_svg(flat=True), mark_svg(46), color_mark_svg): облако не
# импортирует bot/, сменился знак там — пересобрать здесь; id масок на странице разводит _mark
_MARK_WHITE = '<svg class="x" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="DentPilot" viewBox="0 0 284 220"><defs><mask id="dpxk" maskUnits="userSpaceOnUse" x="0" y="0" width="284" height="220"><rect width="284" height="220" fill="#fff"/><path d="M4.0 160.0 L6.6 160.0 L9.1 159.9 L11.7 159.7 L14.3 159.5 L16.9 159.3 L19.5 159.0 L22.2 158.8 L24.8 158.5 L27.5 158.1 L30.1 157.8 L32.8 157.4 L35.5 157.1 L38.1 156.6 L40.8 156.2 L43.5 155.8 L46.3 155.3 L49.0 154.8 L51.7 154.3 L54.4 153.8 L57.2 153.2 L59.9 152.7 L62.6 152.1 L65.4 151.5 L68.2 150.9 L70.9 150.2 L73.7 149.6 L76.5 148.9 L79.2 148.2 L82.0 147.4 L84.8 146.7 L87.6 145.9 L90.4 145.2 L93.2 144.4 L95.9 143.6 L98.7 142.7 L101.5 141.9 L104.3 141.0 L107.1 140.1 L109.9 139.2 L112.7 138.3 L115.5 137.3 L118.3 136.4 L121.1 135.4 L123.9 134.4 L126.6 133.4 L129.4 132.4 L132.2 131.3 L135.0 130.2 L137.8 129.2 L140.5 128.1 L143.3 126.9 L146.1 125.8 L148.8 124.6 L151.6 123.5 L154.3 122.3 L157.1 121.1 L159.8 119.8 L162.5 118.6 L165.3 117.3 L168.0 116.1 L170.7 114.8 L173.4 113.4 L176.1 112.1 L178.8 110.8 L181.4 109.4 L184.1 108.0 L186.8 106.6 L189.4 105.2 L192.1 103.8 L194.7 102.3 L197.3 100.9 L199.9 99.4 L202.5 97.9 L205.1 96.4 L207.7 94.8 L210.2 93.3 L212.8 91.7 L215.3 90.1 L217.8 88.5 L220.4 86.9 L222.9 85.3 L225.3 83.7 L227.8 82.0 L230.3 80.3 L232.7 78.6 L235.1 76.9 L237.5 75.2 L239.9 73.4 L242.3 71.7 L244.7 69.9 L235.3 58.1 L233.1 59.9 L230.9 61.7 L228.7 63.5 L226.5 65.3 L224.2 67.0 L221.9 68.8 L219.6 70.5 L217.3 72.2 L215.0 73.9 L212.6 75.6 L210.3 77.2 L207.9 78.9 L205.5 80.5 L203.1 82.2 L200.7 83.8 L198.3 85.4 L195.8 86.9 L193.4 88.5 L190.9 90.1 L188.4 91.6 L185.9 93.1 L183.4 94.6 L180.9 96.1 L178.4 97.6 L175.8 99.1 L173.3 100.5 L170.7 102.0 L168.2 103.4 L165.6 104.8 L163.0 106.2 L160.4 107.5 L157.8 108.9 L155.2 110.2 L152.6 111.6 L149.9 112.9 L147.3 114.2 L144.7 115.4 L142.0 116.7 L139.4 118.0 L136.7 119.2 L134.1 120.4 L131.4 121.6 L128.7 122.8 L126.0 124.0 L123.4 125.1 L120.7 126.2 L118.0 127.4 L115.3 128.5 L112.6 129.5 L109.9 130.6 L107.2 131.7 L104.5 132.7 L101.8 133.7 L99.1 134.7 L96.4 135.7 L93.7 136.7 L91.0 137.6 L88.3 138.6 L85.6 139.5 L82.9 140.4 L80.2 141.3 L77.5 142.2 L74.8 143.0 L72.1 143.9 L69.4 144.7 L66.7 145.5 L64.1 146.3 L61.4 147.0 L58.7 147.8 L56.0 148.5 L53.4 149.2 L50.7 149.9 L48.1 150.6 L45.4 151.3 L42.8 151.9 L40.1 152.6 L37.5 153.2 L34.9 153.8 L32.2 154.4 L29.6 155.0 L27.0 155.5 L24.4 156.0 L21.8 156.6 L19.3 157.1 L16.7 157.6 L14.1 158.1 L11.6 158.5 L9.0 159.0 L6.5 159.5 L4.0 160.0Z" fill="#000" stroke="#000" stroke-width="14.0" stroke-linejoin="round"/></mask></defs><g mask="url(#dpxk)"><path d="M8.2 3.8C5.9 3.8 4 5.7 4 8.2c0 1.9.8 3.2 1.4 4.7.7 1.7 1 4.4 1.8 6.6.3.9 1.5.9 1.8 0 .6-1.9.8-4 1.6-5.2.6-.9 1.7-.9 2.3 0 .8 1.2 1 3.3 1.6 5.2.3.9 1.5.9 1.8 0 .8-2.2 1.1-4.9 1.8-6.6.6-1.5 1.4-2.8 1.4-4.7 0-2.5-1.9-4.4-4.2-4.4-1.1 0-1.9.5-3.1.5s-2-.5-3.2-.5z" transform="translate(4.0 6.0) scale(9.6)" fill="none" stroke="currentColor" stroke-width="2.25" stroke-linecap="round" stroke-linejoin="round"/></g><path d="M4.0 160.0 L6.6 160.0 L9.1 159.9 L11.7 159.7 L14.3 159.5 L16.9 159.3 L19.5 159.0 L22.2 158.8 L24.8 158.5 L27.5 158.1 L30.1 157.8 L32.8 157.4 L35.5 157.1 L38.1 156.6 L40.8 156.2 L43.5 155.8 L46.3 155.3 L49.0 154.8 L51.7 154.3 L54.4 153.8 L57.2 153.2 L59.9 152.7 L62.6 152.1 L65.4 151.5 L68.2 150.9 L70.9 150.2 L73.7 149.6 L76.5 148.9 L79.2 148.2 L82.0 147.4 L84.8 146.7 L87.6 145.9 L90.4 145.2 L93.2 144.4 L95.9 143.6 L98.7 142.7 L101.5 141.9 L104.3 141.0 L107.1 140.1 L109.9 139.2 L112.7 138.3 L115.5 137.3 L118.3 136.4 L121.1 135.4 L123.9 134.4 L126.6 133.4 L129.4 132.4 L132.2 131.3 L135.0 130.2 L137.8 129.2 L140.5 128.1 L143.3 126.9 L146.1 125.8 L148.8 124.6 L151.6 123.5 L154.3 122.3 L157.1 121.1 L159.8 119.8 L162.5 118.6 L165.3 117.3 L168.0 116.1 L170.7 114.8 L173.4 113.4 L176.1 112.1 L178.8 110.8 L181.4 109.4 L184.1 108.0 L186.8 106.6 L189.4 105.2 L192.1 103.8 L194.7 102.3 L197.3 100.9 L199.9 99.4 L202.5 97.9 L205.1 96.4 L207.7 94.8 L210.2 93.3 L212.8 91.7 L215.3 90.1 L217.8 88.5 L220.4 86.9 L222.9 85.3 L225.3 83.7 L227.8 82.0 L230.3 80.3 L232.7 78.6 L235.1 76.9 L237.5 75.2 L239.9 73.4 L242.3 71.7 L244.7 69.9 L235.3 58.1 L233.1 59.9 L230.9 61.7 L228.7 63.5 L226.5 65.3 L224.2 67.0 L221.9 68.8 L219.6 70.5 L217.3 72.2 L215.0 73.9 L212.6 75.6 L210.3 77.2 L207.9 78.9 L205.5 80.5 L203.1 82.2 L200.7 83.8 L198.3 85.4 L195.8 86.9 L193.4 88.5 L190.9 90.1 L188.4 91.6 L185.9 93.1 L183.4 94.6 L180.9 96.1 L178.4 97.6 L175.8 99.1 L173.3 100.5 L170.7 102.0 L168.2 103.4 L165.6 104.8 L163.0 106.2 L160.4 107.5 L157.8 108.9 L155.2 110.2 L152.6 111.6 L149.9 112.9 L147.3 114.2 L144.7 115.4 L142.0 116.7 L139.4 118.0 L136.7 119.2 L134.1 120.4 L131.4 121.6 L128.7 122.8 L126.0 124.0 L123.4 125.1 L120.7 126.2 L118.0 127.4 L115.3 128.5 L112.6 129.5 L109.9 130.6 L107.2 131.7 L104.5 132.7 L101.8 133.7 L99.1 134.7 L96.4 135.7 L93.7 136.7 L91.0 137.6 L88.3 138.6 L85.6 139.5 L82.9 140.4 L80.2 141.3 L77.5 142.2 L74.8 143.0 L72.1 143.9 L69.4 144.7 L66.7 145.5 L64.1 146.3 L61.4 147.0 L58.7 147.8 L56.0 148.5 L53.4 149.2 L50.7 149.9 L48.1 150.6 L45.4 151.3 L42.8 151.9 L40.1 152.6 L37.5 153.2 L34.9 153.8 L32.2 154.4 L29.6 155.0 L27.0 155.5 L24.4 156.0 L21.8 156.6 L19.3 157.1 L16.7 157.6 L14.1 158.1 L11.6 158.5 L9.0 159.0 L6.5 159.5 L4.0 160.0Z" fill="currentColor"/><path d="M210.7 52.8 L272.9 37.9 L244.3 95.1 L240.0 64.0Z" fill="currentColor"/></svg>'
_MARK_ICON = '<svg class="y" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="DentPilot" viewBox="0 0 256 256" width="46" height="46"><defs><linearGradient id="dpyp" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#14B8A3"/><stop offset="1" stop-color="#0A7C80"/></linearGradient></defs><rect width="256" height="256" rx="68" fill="url(#dpyp)"/><g transform="translate(32.5 44.4) scale(0.6901)"><defs><mask id="dpyk" maskUnits="userSpaceOnUse" x="0" y="0" width="284" height="220"><rect width="284" height="220" fill="#fff"/><path d="M4.0 160.0 L6.6 160.0 L9.1 159.9 L11.7 159.7 L14.3 159.5 L16.9 159.3 L19.5 159.0 L22.2 158.8 L24.8 158.5 L27.5 158.1 L30.1 157.8 L32.8 157.4 L35.5 157.1 L38.1 156.6 L40.8 156.2 L43.5 155.8 L46.3 155.3 L49.0 154.8 L51.7 154.3 L54.4 153.8 L57.2 153.2 L59.9 152.7 L62.6 152.1 L65.4 151.5 L68.2 150.9 L70.9 150.2 L73.7 149.6 L76.5 148.9 L79.2 148.2 L82.0 147.4 L84.8 146.7 L87.6 145.9 L90.4 145.2 L93.2 144.4 L95.9 143.6 L98.7 142.7 L101.5 141.9 L104.3 141.0 L107.1 140.1 L109.9 139.2 L112.7 138.3 L115.5 137.3 L118.3 136.4 L121.1 135.4 L123.9 134.4 L126.6 133.4 L129.4 132.4 L132.2 131.3 L135.0 130.2 L137.8 129.2 L140.5 128.1 L143.3 126.9 L146.1 125.8 L148.8 124.6 L151.6 123.5 L154.3 122.3 L157.1 121.1 L159.8 119.8 L162.5 118.6 L165.3 117.3 L168.0 116.1 L170.7 114.8 L173.4 113.4 L176.1 112.1 L178.8 110.8 L181.4 109.4 L184.1 108.0 L186.8 106.6 L189.4 105.2 L192.1 103.8 L194.7 102.3 L197.3 100.9 L199.9 99.4 L202.5 97.9 L205.1 96.4 L207.7 94.8 L210.2 93.3 L212.8 91.7 L215.3 90.1 L217.8 88.5 L220.4 86.9 L222.9 85.3 L225.3 83.7 L227.8 82.0 L230.3 80.3 L232.7 78.6 L235.1 76.9 L237.5 75.2 L239.9 73.4 L242.3 71.7 L244.7 69.9 L235.3 58.1 L233.1 59.9 L230.9 61.7 L228.7 63.5 L226.5 65.3 L224.2 67.0 L221.9 68.8 L219.6 70.5 L217.3 72.2 L215.0 73.9 L212.6 75.6 L210.3 77.2 L207.9 78.9 L205.5 80.5 L203.1 82.2 L200.7 83.8 L198.3 85.4 L195.8 86.9 L193.4 88.5 L190.9 90.1 L188.4 91.6 L185.9 93.1 L183.4 94.6 L180.9 96.1 L178.4 97.6 L175.8 99.1 L173.3 100.5 L170.7 102.0 L168.2 103.4 L165.6 104.8 L163.0 106.2 L160.4 107.5 L157.8 108.9 L155.2 110.2 L152.6 111.6 L149.9 112.9 L147.3 114.2 L144.7 115.4 L142.0 116.7 L139.4 118.0 L136.7 119.2 L134.1 120.4 L131.4 121.6 L128.7 122.8 L126.0 124.0 L123.4 125.1 L120.7 126.2 L118.0 127.4 L115.3 128.5 L112.6 129.5 L109.9 130.6 L107.2 131.7 L104.5 132.7 L101.8 133.7 L99.1 134.7 L96.4 135.7 L93.7 136.7 L91.0 137.6 L88.3 138.6 L85.6 139.5 L82.9 140.4 L80.2 141.3 L77.5 142.2 L74.8 143.0 L72.1 143.9 L69.4 144.7 L66.7 145.5 L64.1 146.3 L61.4 147.0 L58.7 147.8 L56.0 148.5 L53.4 149.2 L50.7 149.9 L48.1 150.6 L45.4 151.3 L42.8 151.9 L40.1 152.6 L37.5 153.2 L34.9 153.8 L32.2 154.4 L29.6 155.0 L27.0 155.5 L24.4 156.0 L21.8 156.6 L19.3 157.1 L16.7 157.6 L14.1 158.1 L11.6 158.5 L9.0 159.0 L6.5 159.5 L4.0 160.0Z" fill="#000" stroke="#000" stroke-width="14.0" stroke-linejoin="round"/></mask></defs><g mask="url(#dpyk)"><path d="M8.2 3.8C5.9 3.8 4 5.7 4 8.2c0 1.9.8 3.2 1.4 4.7.7 1.7 1 4.4 1.8 6.6.3.9 1.5.9 1.8 0 .6-1.9.8-4 1.6-5.2.6-.9 1.7-.9 2.3 0 .8 1.2 1 3.3 1.6 5.2.3.9 1.5.9 1.8 0 .8-2.2 1.1-4.9 1.8-6.6.6-1.5 1.4-2.8 1.4-4.7 0-2.5-1.9-4.4-4.2-4.4-1.1 0-1.9.5-3.1.5s-2-.5-3.2-.5z" transform="translate(4.0 6.0) scale(9.6)" fill="none" stroke="#FFFFFF" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></g><path d="M4.0 160.0 L6.6 160.0 L9.1 159.9 L11.7 159.7 L14.3 159.5 L16.9 159.3 L19.5 159.0 L22.2 158.8 L24.8 158.5 L27.5 158.1 L30.1 157.8 L32.8 157.4 L35.5 157.1 L38.1 156.6 L40.8 156.2 L43.5 155.8 L46.3 155.3 L49.0 154.8 L51.7 154.3 L54.4 153.8 L57.2 153.2 L59.9 152.7 L62.6 152.1 L65.4 151.5 L68.2 150.9 L70.9 150.2 L73.7 149.6 L76.5 148.9 L79.2 148.2 L82.0 147.4 L84.8 146.7 L87.6 145.9 L90.4 145.2 L93.2 144.4 L95.9 143.6 L98.7 142.7 L101.5 141.9 L104.3 141.0 L107.1 140.1 L109.9 139.2 L112.7 138.3 L115.5 137.3 L118.3 136.4 L121.1 135.4 L123.9 134.4 L126.6 133.4 L129.4 132.4 L132.2 131.3 L135.0 130.2 L137.8 129.2 L140.5 128.1 L143.3 126.9 L146.1 125.8 L148.8 124.6 L151.6 123.5 L154.3 122.3 L157.1 121.1 L159.8 119.8 L162.5 118.6 L165.3 117.3 L168.0 116.1 L170.7 114.8 L173.4 113.4 L176.1 112.1 L178.8 110.8 L181.4 109.4 L184.1 108.0 L186.8 106.6 L189.4 105.2 L192.1 103.8 L194.7 102.3 L197.3 100.9 L199.9 99.4 L202.5 97.9 L205.1 96.4 L207.7 94.8 L210.2 93.3 L212.8 91.7 L215.3 90.1 L217.8 88.5 L220.4 86.9 L222.9 85.3 L225.3 83.7 L227.8 82.0 L230.3 80.3 L232.7 78.6 L235.1 76.9 L237.5 75.2 L239.9 73.4 L242.3 71.7 L244.7 69.9 L235.3 58.1 L233.1 59.9 L230.9 61.7 L228.7 63.5 L226.5 65.3 L224.2 67.0 L221.9 68.8 L219.6 70.5 L217.3 72.2 L215.0 73.9 L212.6 75.6 L210.3 77.2 L207.9 78.9 L205.5 80.5 L203.1 82.2 L200.7 83.8 L198.3 85.4 L195.8 86.9 L193.4 88.5 L190.9 90.1 L188.4 91.6 L185.9 93.1 L183.4 94.6 L180.9 96.1 L178.4 97.6 L175.8 99.1 L173.3 100.5 L170.7 102.0 L168.2 103.4 L165.6 104.8 L163.0 106.2 L160.4 107.5 L157.8 108.9 L155.2 110.2 L152.6 111.6 L149.9 112.9 L147.3 114.2 L144.7 115.4 L142.0 116.7 L139.4 118.0 L136.7 119.2 L134.1 120.4 L131.4 121.6 L128.7 122.8 L126.0 124.0 L123.4 125.1 L120.7 126.2 L118.0 127.4 L115.3 128.5 L112.6 129.5 L109.9 130.6 L107.2 131.7 L104.5 132.7 L101.8 133.7 L99.1 134.7 L96.4 135.7 L93.7 136.7 L91.0 137.6 L88.3 138.6 L85.6 139.5 L82.9 140.4 L80.2 141.3 L77.5 142.2 L74.8 143.0 L72.1 143.9 L69.4 144.7 L66.7 145.5 L64.1 146.3 L61.4 147.0 L58.7 147.8 L56.0 148.5 L53.4 149.2 L50.7 149.9 L48.1 150.6 L45.4 151.3 L42.8 151.9 L40.1 152.6 L37.5 153.2 L34.9 153.8 L32.2 154.4 L29.6 155.0 L27.0 155.5 L24.4 156.0 L21.8 156.6 L19.3 157.1 L16.7 157.6 L14.1 158.1 L11.6 158.5 L9.0 159.0 L6.5 159.5 L4.0 160.0Z" fill="#FFFFFF"/><path d="M210.7 52.8 L272.9 37.9 L244.3 95.1 L240.0 64.0Z" fill="#FFFFFF"/></g></svg>'
_MARK_COLOR = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 284 220" role="img" aria-label="DentPilot"><defs><mask id="zk" maskUnits="userSpaceOnUse" x="0" y="0" width="284" height="220"><rect width="284" height="220" fill="#fff"/><path d="M4.0 160.0 L6.6 160.0 L9.1 159.9 L11.7 159.7 L14.3 159.5 L16.9 159.3 L19.5 159.0 L22.2 158.8 L24.8 158.5 L27.5 158.1 L30.1 157.8 L32.8 157.4 L35.5 157.1 L38.1 156.6 L40.8 156.2 L43.5 155.8 L46.3 155.3 L49.0 154.8 L51.7 154.3 L54.4 153.8 L57.2 153.2 L59.9 152.7 L62.6 152.1 L65.4 151.5 L68.2 150.9 L70.9 150.2 L73.7 149.6 L76.5 148.9 L79.2 148.2 L82.0 147.4 L84.8 146.7 L87.6 145.9 L90.4 145.2 L93.2 144.4 L95.9 143.6 L98.7 142.7 L101.5 141.9 L104.3 141.0 L107.1 140.1 L109.9 139.2 L112.7 138.3 L115.5 137.3 L118.3 136.4 L121.1 135.4 L123.9 134.4 L126.6 133.4 L129.4 132.4 L132.2 131.3 L135.0 130.2 L137.8 129.2 L140.5 128.1 L143.3 126.9 L146.1 125.8 L148.8 124.6 L151.6 123.5 L154.3 122.3 L157.1 121.1 L159.8 119.8 L162.5 118.6 L165.3 117.3 L168.0 116.1 L170.7 114.8 L173.4 113.4 L176.1 112.1 L178.8 110.8 L181.4 109.4 L184.1 108.0 L186.8 106.6 L189.4 105.2 L192.1 103.8 L194.7 102.3 L197.3 100.9 L199.9 99.4 L202.5 97.9 L205.1 96.4 L207.7 94.8 L210.2 93.3 L212.8 91.7 L215.3 90.1 L217.8 88.5 L220.4 86.9 L222.9 85.3 L225.3 83.7 L227.8 82.0 L230.3 80.3 L232.7 78.6 L235.1 76.9 L237.5 75.2 L239.9 73.4 L242.3 71.7 L244.7 69.9 L235.3 58.1 L233.1 59.9 L230.9 61.7 L228.7 63.5 L226.5 65.3 L224.2 67.0 L221.9 68.8 L219.6 70.5 L217.3 72.2 L215.0 73.9 L212.6 75.6 L210.3 77.2 L207.9 78.9 L205.5 80.5 L203.1 82.2 L200.7 83.8 L198.3 85.4 L195.8 86.9 L193.4 88.5 L190.9 90.1 L188.4 91.6 L185.9 93.1 L183.4 94.6 L180.9 96.1 L178.4 97.6 L175.8 99.1 L173.3 100.5 L170.7 102.0 L168.2 103.4 L165.6 104.8 L163.0 106.2 L160.4 107.5 L157.8 108.9 L155.2 110.2 L152.6 111.6 L149.9 112.9 L147.3 114.2 L144.7 115.4 L142.0 116.7 L139.4 118.0 L136.7 119.2 L134.1 120.4 L131.4 121.6 L128.7 122.8 L126.0 124.0 L123.4 125.1 L120.7 126.2 L118.0 127.4 L115.3 128.5 L112.6 129.5 L109.9 130.6 L107.2 131.7 L104.5 132.7 L101.8 133.7 L99.1 134.7 L96.4 135.7 L93.7 136.7 L91.0 137.6 L88.3 138.6 L85.6 139.5 L82.9 140.4 L80.2 141.3 L77.5 142.2 L74.8 143.0 L72.1 143.9 L69.4 144.7 L66.7 145.5 L64.1 146.3 L61.4 147.0 L58.7 147.8 L56.0 148.5 L53.4 149.2 L50.7 149.9 L48.1 150.6 L45.4 151.3 L42.8 151.9 L40.1 152.6 L37.5 153.2 L34.9 153.8 L32.2 154.4 L29.6 155.0 L27.0 155.5 L24.4 156.0 L21.8 156.6 L19.3 157.1 L16.7 157.6 L14.1 158.1 L11.6 158.5 L9.0 159.0 L6.5 159.5 L4.0 160.0Z" fill="#000" stroke="#000" stroke-width="14.0" stroke-linejoin="round"/></mask><linearGradient id="zt" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2ED3BF"/><stop offset=".55" stop-color="#0E9F8A"/><stop offset="1" stop-color="#0A7480"/></linearGradient><linearGradient id="zs" gradientUnits="userSpaceOnUse" x1="4" y1="160" x2="272.9" y2="37.9"><stop offset="0" stop-color="#0A7480"/><stop offset=".6" stop-color="#0E9F8A"/><stop offset="1" stop-color="#2ED3BF"/></linearGradient></defs><g mask="url(#zk)"><path d="M8.2 3.8C5.9 3.8 4 5.7 4 8.2c0 1.9.8 3.2 1.4 4.7.7 1.7 1 4.4 1.8 6.6.3.9 1.5.9 1.8 0 .6-1.9.8-4 1.6-5.2.6-.9 1.7-.9 2.3 0 .8 1.2 1 3.3 1.6 5.2.3.9 1.5.9 1.8 0 .8-2.2 1.1-4.9 1.8-6.6.6-1.5 1.4-2.8 1.4-4.7 0-2.5-1.9-4.4-4.2-4.4-1.1 0-1.9.5-3.1.5s-2-.5-3.2-.5z" transform="translate(4.0 6.0) scale(9.6)" fill="none" stroke="url(#zt)" stroke-width="2.25" stroke-linecap="round" stroke-linejoin="round"/></g><path d="M4.0 160.0 L6.6 160.0 L9.1 159.9 L11.7 159.7 L14.3 159.5 L16.9 159.3 L19.5 159.0 L22.2 158.8 L24.8 158.5 L27.5 158.1 L30.1 157.8 L32.8 157.4 L35.5 157.1 L38.1 156.6 L40.8 156.2 L43.5 155.8 L46.3 155.3 L49.0 154.8 L51.7 154.3 L54.4 153.8 L57.2 153.2 L59.9 152.7 L62.6 152.1 L65.4 151.5 L68.2 150.9 L70.9 150.2 L73.7 149.6 L76.5 148.9 L79.2 148.2 L82.0 147.4 L84.8 146.7 L87.6 145.9 L90.4 145.2 L93.2 144.4 L95.9 143.6 L98.7 142.7 L101.5 141.9 L104.3 141.0 L107.1 140.1 L109.9 139.2 L112.7 138.3 L115.5 137.3 L118.3 136.4 L121.1 135.4 L123.9 134.4 L126.6 133.4 L129.4 132.4 L132.2 131.3 L135.0 130.2 L137.8 129.2 L140.5 128.1 L143.3 126.9 L146.1 125.8 L148.8 124.6 L151.6 123.5 L154.3 122.3 L157.1 121.1 L159.8 119.8 L162.5 118.6 L165.3 117.3 L168.0 116.1 L170.7 114.8 L173.4 113.4 L176.1 112.1 L178.8 110.8 L181.4 109.4 L184.1 108.0 L186.8 106.6 L189.4 105.2 L192.1 103.8 L194.7 102.3 L197.3 100.9 L199.9 99.4 L202.5 97.9 L205.1 96.4 L207.7 94.8 L210.2 93.3 L212.8 91.7 L215.3 90.1 L217.8 88.5 L220.4 86.9 L222.9 85.3 L225.3 83.7 L227.8 82.0 L230.3 80.3 L232.7 78.6 L235.1 76.9 L237.5 75.2 L239.9 73.4 L242.3 71.7 L244.7 69.9 L235.3 58.1 L233.1 59.9 L230.9 61.7 L228.7 63.5 L226.5 65.3 L224.2 67.0 L221.9 68.8 L219.6 70.5 L217.3 72.2 L215.0 73.9 L212.6 75.6 L210.3 77.2 L207.9 78.9 L205.5 80.5 L203.1 82.2 L200.7 83.8 L198.3 85.4 L195.8 86.9 L193.4 88.5 L190.9 90.1 L188.4 91.6 L185.9 93.1 L183.4 94.6 L180.9 96.1 L178.4 97.6 L175.8 99.1 L173.3 100.5 L170.7 102.0 L168.2 103.4 L165.6 104.8 L163.0 106.2 L160.4 107.5 L157.8 108.9 L155.2 110.2 L152.6 111.6 L149.9 112.9 L147.3 114.2 L144.7 115.4 L142.0 116.7 L139.4 118.0 L136.7 119.2 L134.1 120.4 L131.4 121.6 L128.7 122.8 L126.0 124.0 L123.4 125.1 L120.7 126.2 L118.0 127.4 L115.3 128.5 L112.6 129.5 L109.9 130.6 L107.2 131.7 L104.5 132.7 L101.8 133.7 L99.1 134.7 L96.4 135.7 L93.7 136.7 L91.0 137.6 L88.3 138.6 L85.6 139.5 L82.9 140.4 L80.2 141.3 L77.5 142.2 L74.8 143.0 L72.1 143.9 L69.4 144.7 L66.7 145.5 L64.1 146.3 L61.4 147.0 L58.7 147.8 L56.0 148.5 L53.4 149.2 L50.7 149.9 L48.1 150.6 L45.4 151.3 L42.8 151.9 L40.1 152.6 L37.5 153.2 L34.9 153.8 L32.2 154.4 L29.6 155.0 L27.0 155.5 L24.4 156.0 L21.8 156.6 L19.3 157.1 L16.7 157.6 L14.1 158.1 L11.6 158.5 L9.0 159.0 L6.5 159.5 L4.0 160.0Z" fill="url(#zs)"/><path d="M210.7 52.8 L272.9 37.9 L240.0 64.0Z" fill="#2ED3BF"/><path d="M240.0 64.0 L272.9 37.9 L244.3 95.1Z" fill="#0A7480"/></svg>'


def _mark(svg: str, uid: str) -> str:
    """Знак со своими id: два знака на одной странице не делят маску."""
    return svg.replace('id="dpx', f'id="{uid}').replace('#dpx', f'#{uid}') \
              .replace('id="dpy', f'id="{uid}').replace('#dpy', f'#{uid}') \
              .replace('id="dpz', f'id="{uid}').replace('#dpz', f'#{uid}')


_CHECK = ("<svg width='18' height='18' viewBox='0 0 24 24' fill='none' stroke='#0E9F8A' stroke-width='2.2' "
          "stroke-linecap='round' stroke-linejoin='round'><path d='M5 12.5l4.5 4.5L19 7'/></svg>")
# Значки карточек — currentColor, как на сайте: цвет берут у .chead .ico
_ICO = {
    "shield": "<path d='M12 3l7 3v5c0 5-3.5 8.6-7 10-3.5-1.4-7-5-7-10V6z'/><path d='M9 12l2 2 4-4'/>",
    "download": "<path d='M12 4v11'/><path d='M7 10l5 5 5-5'/><path d='M4 20h16'/>",
    "monitor": "<rect x='3' y='4' width='18' height='12' rx='2'/><path d='M8 20h8M12 16v4'/>",
    "card": "<rect x='3' y='5' width='18' height='14' rx='2'/><path d='M3 10h18'/><path d='M7 15h4'/>",
    "building": "<path d='M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16'/><path d='M16 9h2a2 2 0 0 1 2 2v10'/>"
                "<path d='M8 7h4M8 11h4M8 15h4'/><path d='M3 21h18'/>",
    "user": "<circle cx='12' cy='8' r='4'/><path d='M4 20c0-3.3 3.6-5.5 8-5.5s8 2.2 8 5.5'/>",
    "key": "<circle cx='8' cy='15' r='4'/><path d='M10.8 12.2L20 3'/><path d='M16 7l2 2M13 10l2 2'/>",
    # админка
    "inbox": "<path d='M4 13l2.5-7h11L20 13'/><path d='M4 13v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5h-5l-1.5 2h-3L9 13z'/>",
    "list": "<path d='M8 6h12M8 12h12M8 18h12'/><circle cx='4' cy='6' r='1'/><circle cx='4' cy='12' r='1'/><circle cx='4' cy='18' r='1'/>",
    "plus": "<path d='M12 5v14M5 12h14'/>",
    "file": "<path d='M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z'/><path d='M14 3v5h5'/>",
    "bell": "<path d='M6 9a6 6 0 0 1 12 0v4l2 3H4l2-3z'/><path d='M10 20a2 2 0 0 0 4 0'/>",
    "clock": "<circle cx='12' cy='12' r='9'/><path d='M12 7v5l3 2'/>",
    "message": "<path d='M4 5h16a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H9l-5 4V6a1 1 0 0 1 1-1z'/><path d='M8 10h8M8 13h5'/>",
    # карточка клиники для пациентов
    "search": "<circle cx='11' cy='11' r='6.5'/><path d='M20 20l-4.3-4.3'/>",
    "pin": "<path d='M12 21s-6.5-5.6-6.5-11a6.5 6.5 0 0 1 13 0c0 5.4-6.5 11-6.5 11z'/><circle cx='12' cy='10' r='2.4'/>",
    "map": "<path d='M9 4.5 3.5 6.5v13l5.5-2 6 2 5.5-2v-13l-5.5 2-6-2z'/><path d='M9 4.5v13M15 6.5v13'/>",
    "call": "<path d='M6.6 3.8h2.6l1.4 4.1-2 1.3a12 12 0 0 0 6.2 6.2l1.3-2 4.1 1.4v2.6a2 2 0 0 1-2.1 2A16.3 16.3 0 0 1 4.6 5.9a2 2 0 0 1 2-2.1z'/>",
    "qr": "<rect x='4' y='4' width='6' height='6' rx='1'/><rect x='14' y='4' width='6' height='6' rx='1'/>"
          "<rect x='4' y='14' width='6' height='6' rx='1'/><path d='M14 14h2v2h-2zM18 18h2v2h-2zM14 18v2M18 14h2'/>",
    "globe": "<circle cx='12' cy='12' r='8.5'/><path d='M3.5 12h17M12 3.5c2.4 2.5 3.4 5.3 3.4 8.5s-1 6-3.4 8.5c-2.4-2.5-3.4-5.3-3.4-8.5s1-6 3.4-8.5z'/>",
    # кабинет на телефоне
    "phone": "<rect x='6.5' y='2.5' width='11' height='19' rx='2.4'/><path d='M10.5 18.5h3'/>",
    "addsq": "<rect x='4' y='4' width='16' height='16' rx='4'/><path d='M12 8.5v7M8.5 12h7'/>",
    "dots": "<circle cx='5.5' cy='12' r='1.3'/><circle cx='12' cy='12' r='1.3'/><circle cx='18.5' cy='12' r='1.3'/>",
    "toggle": "<rect x='3' y='7' width='18' height='10' rx='5'/><circle cx='16' cy='12' r='3'/>",
    "x": "<path d='M6 6l12 12M18 6L6 18'/>",
    "wifi-off": "<path d='M3 3l18 18'/><path d='M8.5 16.5a5 5 0 0 1 7 0'/><path d='M5 13a10 10 0 0 1 4.2-2.5'/>"
                "<path d='M14.8 10.5A10 10 0 0 1 19 13'/><path d='M2 9.5a15 15 0 0 1 4.3-2.8'/>"
                "<path d='M11 5.6A15 15 0 0 1 22 9.5'/><circle cx='12' cy='20' r='.8'/>",
}


def _ic(name: str, size: int = 18) -> str:
    return (f"<svg width='{size}' height='{size}' viewBox='0 0 24 24' fill='none' stroke='currentColor' "
            f"stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round' aria-hidden='true'>{_ICO[name]}</svg>")


def _chead(icon: str, title: str, sub: str = "", right: str = "") -> str:
    return (f"<div class='chead'><span class='ico'>{_ic(icon)}</span><div><h2>{title}</h2>"
            f"{('<p class=' + chr(39) + 'sub' + chr(39) + '>' + sub + '</p>') if sub else ''}</div>"
            f"{('<div class=' + chr(39) + 'right' + chr(39) + '>' + right + '</div>') if right else ''}</div>")


def _perks(items: list[str]) -> str:
    return "<ul class='perks'>" + "".join(f"<li>{_CHECK}<span>{t}</span></li>" for t in items) + "</ul>"
_G = ("<svg width='18' height='18' viewBox='0 0 48 48' aria-hidden='true'>"
      "<path fill='#EA4335' d='M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.3l7.9 6.1C12.4 13.7 17.7 9.5 24 9.5z'/>"
      "<path fill='#4285F4' d='M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 2.9-2.2 5.4-4.7 7.1l7.6 5.9c4.4-4.1 6.9-10.1 6.9-17.5z'/>"
      "<path fill='#FBBC05' d='M10.5 28.6c-.5-1.4-.8-3-.8-4.6s.3-3.2.8-4.6l-7.9-6.1C.9 16.5 0 20.1 0 24s.9 7.5 2.6 10.7l7.9-6.1z'/>"
      "<path fill='#34A853' d='M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.6-5.9c-2.1 1.4-4.9 2.3-8.3 2.3-6.3 0-11.6-4.2-13.5-10l-7.9 6.1C6.5 42.6 14.6 48 24 48z'/></svg>")


def cont_text(code: str, lang: str = et.RO) -> str:
    """Слова кабинета по коду; кода нет — пусто: `msg` приходит из адреса, и чужая фраза говорила бы от нашего имени."""
    return (lang == et.RU and et.MSG_RU.get(code)) or CONT_MSG.get(code) or TRIAL_MSG.get(code) or ""


def _cont_banner(msg: str, lang: str = et.RO, said: str = "") -> str:
    words = said or cont_text(msg, lang)
    return f"<div class='banner {'ok' if msg in _CONT_OK else 'err'}'>{esc(words)}</div>" if words else ""


def _ro(s: str | None) -> str:
    """ISO-дата сервера → как пишут в Молдове: `17.10.2026` (тот же формат, что в письмах)."""
    return mail.ro_date(s)


def _ro_time(s: str | None) -> str:
    """Отметка сервера → «30.10.2026 08:12» (UTC, как хранится; пояс пишет вызывающий)."""
    return f"{_ro(s)} {s[11:16]}" if s and len(s) >= 16 else _ro(s)


def _initials(acc) -> str:
    """Две буквы для аватара: из имени Google, иначе первая буква ящика."""
    # acc — строка sqlite (Row): доступ по ключу, метода .get у неё нет
    name = (acc["name"] or "").strip()
    parts = [p for p in name.replace("-", " ").split() if p]
    if len(parts) >= 2:
        return (parts[0][0] + parts[-1][0]).upper()
    if parts:
        return parts[0][:2].upper()
    return (acc["email"] or "?")[:1].upper()


def _lang_nav(lang: str, path: str) -> str:
    """Переключатель RO/RU страницы до входа: ссылка на тот же адрес GET с другим языком."""
    cells = "".join(f"<b aria-current='true'>{x.upper()}</b>" if x == lang else
                    f"<a href='{path}?{et.PARAM}={x}' hreflang='{x}' lang='{x}'>{x.upper()}</a>" for x in et.LANGS)
    return f"<nav class='lng' aria-label='{et.W[lang]['lang_label']}'>{cells}</nav>"


def _cont_shell(title: str, inner: str, acc=None, msg: str = "", lead: str = "",
                eyebrow: str = "Contul clinicii", plain: bool = False, attrs: str = "", said: str = "",
                lang: str = et.RO, switch: str = "") -> str:
    """Каркас кабинета: липкая шапка (логотип, чип аккаунта с выходом), заголовок
    с надстрочником, баннер сообщения, тело, подвал. `plain` — без заголовка
    (вход: его роль играет панель бренда). `attrs` — атрибуты `<html>` страницы кабинета
    (`data-app`, `data-badge`: их читает скрипт приложения на телефоне). `said` — слова баннера вместо слов кода
    `msg` (у кода остаётся цвет)."""
    w = et.W[lang]
    site = config.SITE_URL.rstrip("/")
    banner = _cont_banner(msg, lang, said)
    if acc is not None:
        who = (f"<div class='acc'><span class='av'>{esc(_initials(acc))}</span>"
               f"<span class='em' title='{esc(acc['email'])}'>{esc(acc['email'])}</span>"
               f"<form method='post' action='/cont/iesire'>{_keep(lang)}<button title='{esc(acc['email'])}'>{w['logout']}</button>"
               f"</form></div>")
    else:
        who = f"<a class='site' href='{esc(site + w['site_page'])}'>dentpilot.md</a>"
    # без входа /cont лишь вернул бы на вход: логотип ведёт на сайт
    home = "/cont" if acc is not None else esc(site + w['site_page'])
    nav = _lang_nav(lang, switch) if switch else ""
    bar = (f"<div class='top'><div class='top-in'><a class='logo' href='{home}'><span class='ic'>{_mark(_MARK_COLOR, 'dpcb')}</span>"
           f"<span class='wm'><span class='d'>Dent</span>Pilot</span> <span class='sub'>· {w['sub']}</span></a>{nav}{who}</div></div>")
    head = "" if plain else (
        f"{('<p class=' + chr(39) + 'eyebrow' + chr(39) + '>' + esc(eyebrow) + '</p>') if eyebrow else ''}"
        f"<h1>{esc(title)}</h1>"
        f"{('<p class=' + chr(39) + 'lead' + chr(39) + '>' + lead + '</p>') if lead else ''}")
    foot = (f"<p class='foot'><a href='{esc(site)}/termeni.html'>{w['terms']}</a> · "
            f"<a href='{esc(site)}/privacy.html'>{w['privacy']}</a> · "
            f"{w['questions']}: <a href='mailto:{esc(config.SUPPORT_EMAIL)}'>{esc(config.SUPPORT_EMAIL)}</a> · "
            f"{esc(config.SUPPORT_PHONE)}</p>")
    return (f"<!doctype html><html lang='{lang}'{attrs}><head><meta charset='utf-8'>"
            f"<meta name='viewport' content='width=device-width, initial-scale=1, viewport-fit=cover'>"
            f"<meta name='robots' content='noindex'>{PWA_HEAD}"
            f"<title>{esc(title)} — DentPilot</title><style>{_CONT_CSS}{_PWA_CSS}{_STATS_CSS}{_REZ_CSS if phones.ON else ''}</style>"
            f"<script>{_PWA_JS}</script></head>"
            f"<body>{bar}<div class='wrap'>{head}{banner}{inner}{foot}</div><script>{_late_js()}</script></body></html>")


def _days(lang: str) -> str:
    n = license.TRIAL_DAYS
    return mail.zile(n) if lang == et.RO else et.plural_ru(n, "день", "дня", "дней")


def _minutes(lang: str) -> str:
    n = int(trial.CODE_TTL.total_seconds() // 60)
    return f"{n} minute" if lang == et.RO else et.plural_ru(n, "минуту", "минуты", "минут")


def _keep(lang: str) -> str:
    """Язык страницы входа — дальше, в ответ формы."""
    return f"<input type='hidden' name='{et.PARAM}' value='{lang}'>" if lang != et.RO else ""


def cont_login_page(msg: str = "", enabled: bool = True, values: dict | None = None, lang: str = et.RO) -> str:
    """Вход: Google (если настроен) и код на e-mail; `values` — ящик, введённый перед отказом."""
    w = et.W[lang]
    site = config.SITE_URL.rstrip("/")
    typed = esc((values or {}).get("email", ""))
    days = _days(lang)
    ios_note = (f"<p class='only o-ios-app note' style='margin:10px 0 0'>{w['ios_note']}</p>"
                if enabled and pwa.IOS_GOOGLE else "")
    by_mail = (f"<form method='post' action='/cont/login/email' style='margin-top:4px'>{_keep(lang)}"
               f"<label for='l-email'>{w['email_label']}</label>"
               f"<input id='l-email' type='email' name='email' value='{typed}' required maxlength='{trial.EMAIL_MAX}' "
               f"autocomplete='email' placeholder='nume@clinica.md'>{ios_note}"
               f"<p style='margin:12px 0 0'><button class='primary' style='width:100%'>{w['send']}</button></p>"
               f"</form><p class='muted' style='margin:10px 0 0'>{w['send_note'].format(minutes=_minutes(lang))}</p>")
    first = f"<p class='muted' style='margin-top:18px'>{w['first'].format(days=days)}</p>"
    if enabled:
        # окно приложения на iPhone: Google может увести вход в отдельное окно Safari, где кука окна не видна, —
        # код на e-mail первым (порядок меняет CSS по классам скрипта головы; без скрипта — как в браузере)
        entry = (f"<div class='entry{'' if pwa.IOS_GOOGLE else ' no-ios-g'}'>"
                 f"<p class='e-g' style='margin:18px 0 14px'><a class='gbtn' href='/auth/google{et.q(lang)}'>{_G} {w['google']}</a></p>"
                 f"<div class='or e-or'><span>{w['or_mail']}</span></div><div class='e-mail'>{by_mail}</div></div>{first}")
    else:
        entry = f"<div style='margin-top:18px'>{by_mail}</div>{first}<p class='muted'>{w['no_google']}</p>"
    lead = w["lead"]
    if enabled:
        # окно приложения на iPhone ставит код первым — подзаголовок называет способы в том же порядке
        ios_lead = w["lead_ios"] if pwa.IOS_GOOGLE else w["lead_ios_mail"]
        lead = f"<span class='not-ios-app'>{lead}</span><span class='only o-ios-app'>{ios_lead}</span>"
    brand = (f"<div class='brand'><span class='mark'>{_mark(_MARK_WHITE, 'dpca')}</span>"
             f"<h2>{w['brand_h']}</h2><p>{w['brand_p'].format(days=days)}</p>{_perks(w['perks'])}"
             f"<p class='fine'>{w['fine']}</p></div>")
    # баннер — над разворотом, в карточке формы, где глаз ищет ответ на свой клик
    form = (f"<div class='form'>{_cont_banner(msg, lang)}<h2>{w['form_h']}</h2>"
            f"<p class='muted' style='margin:0'>{lead}</p>{entry}{_rez_entry(lang)}"
            f"<p class='muted'>{w['alt_q']} <a href='/proba'>{w['alt_a']}</a>{w['alt_tail']}</p>"
            f"<p class='muted' style='margin-bottom:0'>{w['pv']}"
            f"<a href='{esc(site)}/privacy.html'>{w['privacy']}</a>{w['pv_tail']}</p></div>")
    return _cont_shell(w["login_title"], f"<div class='auth'>{brand}{form}</div>", plain=True, lang=lang, switch="/cont/login")


def cont_email_code_page(vid: str, email: str, msg: str = "", lang: str = et.RO) -> str:
    """Поле кода входа; ящик показан — его ввёл сам человек, оракулом страница не становится."""
    w = et.W[lang]
    inner = (f"<div class='card narrow'>{_chead('key', w['code_h'], w['valid'].format(minutes=_minutes(lang)))}"
             f"<p>{w['code_p'].format(email=esc(email))}</p>"
             f"<form method='post' action='/cont/login/cod'>{_keep(lang)}"
             f"<input type='hidden' name='verify_id' value='{esc(vid)}'>"
             f"<input type='hidden' name='email' value='{esc(email)}'>"
             f"<label for='l-code'>{w['code_label']}</label><input id='l-code' name='code' inputmode='numeric' maxlength='12' "
             f"autocomplete='one-time-code' required autofocus style='font-size:22px;letter-spacing:.2em;max-width:240px'>"
             f"<p><button class='primary'>{w['code_btn']}</button></p></form>"
             f"<p class='muted' style='margin-bottom:0'>{w['code_back_q']} <a href='/cont/login{et.q(lang)}'>"
             f"{w['code_back_a']}</a>{w['code_back_tail']}</p></div>")
    return _cont_shell(w["code_title"], inner, msg=msg, eyebrow=w["sub"], lang=lang)


def cont_register_page(acc, msg: str = "", values: dict | None = None, lang: str = et.RO) -> str:
    w = et.W[lang]
    days = _days(lang)
    v = {k: esc((values or {}).get(k, "")) for k in ("name", "idno", "contact_name", "phone")}
    if not values:
        v["contact_name"] = esc(acc["name"] or "")
    site = config.SITE_URL.rstrip("/")
    terms = f"<a href='{esc(site)}/termeni.html' target='_blank' rel='noopener'>{w['consent_terms']}</a>"
    privacy = f"<a href='{esc(site)}/privacy.html' target='_blank' rel='noopener'>{w['consent_privacy']}</a>"
    form = (f"<div class='card'>{_chead('building', w['reg_card'], w['reg_card_sub'])}"
            f"<form method='post' action='/cont/inregistrare'>{_keep(lang)}"
            f"<label>{w['f_name']}</label><input name='name' value='{v['name']}' required maxlength='{trial.NAME_MAX}' autofocus>"
            f"<div class='grid'><div>"
            f"<label>{w['f_idno']}</label><input name='idno' value='{v['idno']}' maxlength='13' inputmode='numeric'></div>"
            f"<div><label>{w['f_phone']}</label>{_phone_input(v['phone'], lang)}</div></div>"
            f"<div class='grid'><div>"
            f"<label>{w['f_contact']}</label><input name='contact_name' value='{v['contact_name']}' maxlength='{trial.CONTACT_MAX}'></div>"
            f"<div><label>{w['f_email_google'] if acc['provider'] == 'google' else w['f_email_mail']}</label>"
            f"<div style='padding:11px 0'><span class='chip'>{esc(acc['email'])}</span></div></div></div>"
            f"<label class='chk'><input type='checkbox' name='consent' value='1'> <span>"
            f"{w['consent'].format(terms=terms, privacy=privacy)}"
            f"</span></label><p style='margin:14px 0 0'><button class='primary'>{w['reg_btn']}</button></p></form></div>")
    aside = (f"<div class='card'>{_chead('shield', w['aside_h'])}{_perks([x.format(days=days) for x in w['aside']])}"
             f"<p class='muted' style='margin-bottom:0'>{w['aside_note']}</p></div>")
    return _cont_shell(w["reg_title"],
                       f"<div class='split'>{form}{aside}</div>{ads.consent_bar(site + '/privacy.html', lang)}", acc, msg,
                       lead=w["reg_lead"].format(days=days), eyebrow=w["sub"], lang=lang, switch="/cont/inregistrare")


def cont_welcome_page(msg: str) -> str:
    """Между регистрацией и кабинетом (ads.py): единственная страница кабинета с тегом Google — без
    реквизитов, нот и форм. Сообщение о регистрации кабинет покажет сам, `msg` едет в адресе."""
    nxt = f"/cont?msg={msg}"
    inner = (f"<div class='card narrow'>{_chead('building', 'Clinica a fost înregistrată', 'se deschide contul clinicii')}"
             f"<p>Contul clinicii se deschide în câteva secunde. Nu se deschide? "
             f"<a href='{esc(nxt)}'>Deschideți contul clinicii</a>.</p></div>{ads.conversion_script(nxt)}")
    return _cont_shell("Clinica a fost înregistrată", inner, eyebrow="Contul clinicii")


def cont_code_page(acc, vid: str, msg: str = "", lang: str = et.RO) -> str:
    """Повтор по IDNO: код ушёл на ящик клиники; ящик не называется — страница не оракул о чужом e-mail."""
    w = et.W[lang]
    minutes = _minutes(lang)
    who = w["who_google"] if acc["provider"] == "google" else w["who_mail"]
    inner = (f"<div class='card narrow'>{_chead('key', w['link_h'], w['valid'].format(minutes=minutes))}"
             f"<p>{w['link_p'].format(who=who, email=esc(acc['email']), minutes=minutes)}</p>"
             f"<form method='post' action='/cont/inregistrare/cod'>{_keep(lang)}"
             f"<input type='hidden' name='verify_id' value='{esc(vid)}'>"
             f"<label>{w['code_label']}</label><input name='code' inputmode='numeric' maxlength='12' "
             f"autocomplete='one-time-code' required autofocus style='font-size:22px;letter-spacing:.2em;max-width:240px'>"
             f"<p><button class='primary'>{w['link_btn']}</button></p></form>"
             f"<p class='muted' style='margin-bottom:0'>{w['link_back_q']} <a href='/cont/inregistrare{et.q(lang)}'>"
             f"{w['link_back_a']}</a>{w['link_back_tail']}</p></div>")
    return _cont_shell(w["link_title"], inner, acc, msg, eyebrow=w["sub"], lang=lang)


def _pay_tag_ro(status: str) -> str:
    cls, text = PAY_RO.get(status, ("mute", status))
    return f"<span class='tag {cls}'>{esc(text)}</span>"


def _lic_parts(c, sub, issue, st: str, now: datetime) -> dict:
    """Состояние лицензии словами: `text` (с тегом), `check` (последняя проверка
    программой), `bar` (полоса дней — только при выданном файле)."""
    if issue is None:
        if c["declined_at"]:
            return {"text": esc(CONT_MSG["closed"]), "check": "", "bar": ""}
        if c["origin"] == "cont_add":
            # клиника, добавленная в кабинете, — без пробного, сразу на абонементе: файла нет только без
            # ключа выдачи на сервере — нота есть, лицензию выдаёт администратор
            return {"text": (f"Clinica a fost adăugată în cont la {_ro(c['requested_at'] or c['created_at'])}. "
                             f"Licența ei o activăm noi, de obicei în aceeași zi lucrătoare, și vă anunțăm pe "
                             f"e-mail. Programul îl puteți instala chiar acum: pe calculatorul clinicii se "
                             f"activează cu codul din acest cont și pornește singur după activare."),
                    "check": "", "bar": ""}
        return {"text": (f"Cererea de probă a fost primită la {_ro(c['requested_at'] or c['created_at'])}. "
                         f"O aprobăm de obicei în aceeași zi lucrătoare și vă anunțăm pe e-mail. Programul de pe "
                         f"calculatorul din care ați trimis cererea se activează singur; pe alt calculator — cu "
                         f"codul trimis pe e-mail."), "check": "", "bar": ""}
    plan = sub["plan"] if sub else "trial"
    what = "Perioada de probă" if plan == "trial" else f"Abonamentul {tiers.NAME[tiers.current(sub)]}"
    if _revoked(c):
        # отозвана (revoke.py): не «după plată revine» — оплата её не вернёт
        cls, tag = STATE_RO["revoked"]
        return {"text": (f"Licența clinicii a fost retrasă de DentPilot la {_ro(c['revoked_at'])}. Programul este în "
                         f"regim de citire: {esc(mail._READONLY)} Pentru detalii scrieți-ne la "
                         f"{esc(config.SUPPORT_EMAIL)}. <span class='tag {cls}'>{esc(tag)}</span>"),
                "check": "", "bar": "<div class='bar bad'><span style='width:100%'></span></div>"}
    d, g = _ro(issue["valid_until"]), _ro(issue["grace_until"])
    cls, tag = STATE_RO.get(st, ("mute", st))
    advance = st == "active" and issue["reason"] == pay.ADVANCE
    if advance:
        # срок на оплату первой ноты клиники из кабинета — не оплаченный период
        cls, tag = ADVANCE_TAG
        text = (f"{what} este activ — achitați nota de plată până la <b>{d}</b>; perioada plătită se numără din "
                f"ziua adăugării clinicii.")
    elif st == "active":
        text = f"{what} {'este valabilă' if plan == 'trial' else 'este valabil'} până la <b>{d}</b>."
    elif st == "grace":
        text = (f"{what} a expirat la {d}. Programul funcționează complet până la <b>{g}</b>, apoi trece în "
                f"regim de citire.")
    else:
        text = (f"Din {g} programul este în regim de citire: {esc(mail._READONLY)} După plată programul "
                f"revine singur la lucru complet.")
    text += f" <span class='tag {cls}'>{esc(tag)}</span>"
    if c["renew_at"]:
        behind = (c["renew_seq"] or 0) < issue["seq"]
        check = (f"Programul a verificat licența ultima dată la {_ro_time(c['renew_at'])} UTC"
                 + (" — noul termen ajunge la următoarea verificare (o dată pe zi)." if behind else "."))
    else:
        check = ("Programul instalat nu a verificat încă licența; activat și cu acces la internet, o face o "
                 "dată pe zi.")
    # полоса дней: от выдачи до конца срока; при льготе и чтении — полная, своим цветом
    start, end = _ts(issue["issued_at"]), _ts(issue["valid_until"])
    bar = ""
    if start and end and end > start:
        total = max(1, (end - start).days)
        if st == "active":
            passed = min(total, max(0, (now - start).days))
            left = max(0, -(-(end - now).total_seconds() // 86400))      # дни до конца, вверх
            pct = round(passed / total * 100)
            l_text = "Începută azi" if passed == 0 else f"Au trecut {mail.zile(passed)}"
            r_text = f"Mai sunt {mail.zile(int(left))}{' pentru plată' if advance else ''} — până la {d}"
            bar = (f"<div class='bar'><span style='width:{pct}%'></span></div>"
                   f"<div class='days'><span>{l_text}</span><span>{r_text}</span></div>")
        elif st == "grace":
            bar = (f"<div class='bar warn'><span style='width:100%'></span></div>"
                   f"<div class='days'><span>A expirat la {d}</span><span>Funcționează complet până la {g}</span></div>")
        else:
            bar = (f"<div class='bar bad'><span style='width:100%'></span></div>"
                   f"<div class='days'><span>Regim de citire din {g}</span><span>Revine la lucru după plată</span></div>")
    return {"text": text, "check": check, "bar": bar}


def _subscribe_label(sub) -> str:
    """Кнопка по цели, не по средству: нота de plată остаётся средством."""
    return "Treci la abonament" if (sub is None or sub["plan"] == "trial") else "Prelungește abonamentul"


def _steps(card_on: bool) -> str:
    """Три шага оплаты; срок перевода — словами условий § 4.6: перевод подтверждают руками, «в тот же день» не обещать."""
    pay_ = ("<li><b>Plătiți</b> cu cardul, pe pagina băncii maib, sau prin transfer bancar, cu referința din "
            "notă în destinația plății.</li>" if card_on else
            "<li><b>Plătiți</b> prin transfer bancar, cu referința din notă în destinația plății.</li>")
    when = ("plata cu cardul — în câteva minute, transferul — după ce banii ajung în contul furnizorului"
            if card_on else "transferul după ce banii ajung în contul furnizorului")
    return ("<ol class='steps'>"
            f"<li><b>Alegeți</b> varianta — {_names_short(tiers.offered(None) or tiers.TIERS)} — și termenul, o lună "
            "sau un an; "
            "nota de plată o primiți și pe e-mail, cu referința.</li>"
            f"{pay_}<li><b>Confirmăm</b> {when}: termenul se prelungește, iar programul preia "
            "singur noul termen — o dată pe zi sau cu «Verifică acum».</li></ol>")


def _receipt_link_ro(p) -> str:
    """Cont de plată (PDF) оплаченной ноты в кабинете; у неоплаченной — тире."""
    if p["status"] != "paid":
        return "<span class='muted'>—</span>"
    return (f"<a href='/cont/plati/{esc(p['reference'])}.pdf' target='_blank' rel='noopener'>"
            f"cont de plată (PDF)</a>")


def _mdl(n) -> str:
    """12345 → «12 345» (неразрывный пробел между разрядами): суммы на страницах оплаты."""
    return f"{int(n):,}".replace(",", "\u00a0")


_DASH = ("<svg width='16' height='16' viewBox='0 0 24 24' fill='none' stroke='#9AA8AD' stroke-width='2.4' "
         "stroke-linecap='round' aria-hidden='true'><path d='M6 12h12'/></svg>")
# Что даёт вариант — словами условий (§ 4.1, § 10, § 16): телефон — у вариантов с модулем SMS.
# Ключ на каждый вариант TIERS: без строки карточка падает 500 в день, когда у варианта появится прайс
_TIER_PERKS = {
    tiers.BASIC: ((True, "Programări, fișe, odontogramă, statistică"), (True, "Actualizări incluse"),
                  (True, "Suport pe e-mail"), (False, "Fără modulul SMS")),
    tiers.PLUS: ((True, "Tot ce are Basic"), (True, "Modulul SMS: memento-uri automate pentru pacienți"),
                 (True, "Contul Google al clinicii: programările vin singure"),
                 (True, "Suport pe e-mail și la telefon")),
    tiers.PREMIUM: ((True, "Tot ce are Plus"),
                    (True, "Calendarele medicilor în Google: fiecare își vede programările în telefon"),
                    (True, "Clinica alege ce se vede: implicit doar ora")),
}
# Сумма под выбором считается в браузере из data-атрибутов карточек; без скрипта — сумма
# выбора при открытии (сервер всё равно считает сам: payments.choose)
_TOTAL_JS = ("(function(){document.querySelectorAll('form.pick').forEach(function(f){"
             "function up(){var t=f.querySelector('[name=tier]:checked'),m=f.querySelector('[name=months]:checked');"
             "if(!t||!m)return;var y=m.value=='12';"
             "f.querySelector('.total .t').innerHTML='<b>'+t.dataset.name+'</b> · '+(y?'un an (12 luni)':'o lună');"
             "f.querySelector('.total .s').textContent=(y?t.dataset.y:t.dataset.m)+' MDL'}"
             "f.addEventListener('change',up);up()})})()")


def _online(card_on: bool) -> list[tuple[str, str]]:
    """Способы оплаты онлайн кнопками: [(value поля `method`, надпись)]; кошелёк выбирают на странице банка."""
    return [("card", "Plătește cu cardul")] if card_on else []


def _card_hint() -> str:
    """Строка под кнопками оплаты онлайн: где проходит оплата и чем."""
    return f"<p class='muted' style='margin:8px 0 0'>{esc(mail.CARD_LINE)}</p>"


def _buttons(card_on: bool, transfer: str = "", online_prefix: str = "") -> str:
    """Ряд кнопок формы: онлайн-способы (первый — главный) под знаками оплаты и, если назван, перевод."""
    online = _online(card_on)
    out = "".join(f"<button class='{'primary' if i == 0 else ''}' name='method' value='{v}'>"
                  f"{esc(online_prefix + (label[0].lower() + label[1:] if online_prefix else label))}</button>"
                  for i, (v, label) in enumerate(online))
    if transfer:
        out += (f"<button class='{'' if online else 'primary'}' name='method' value='transfer'>"
                f"{esc(transfer)}</button>")
    return f"{payways.row() if online else ''}<p class='btns'>{out}</p>{_card_hint() if online else ''}"


def _terms_box() -> str:
    """Галочка условий перед оплатой (требование maib): обязательна в браузере и на сервере."""
    site = config.SITE_URL.rstrip("/")
    return (f"<div class='terms'><label class='chk'><input type='checkbox' name='terms' value='1' required> "
            f"<span>Am citit și accept <a href='{esc(site)}/termeni.html' target='_blank' rel='noopener'>"
            f"Termenii și condițiile</a> DentPilot.</span></label></div>")


def _names_or(ts) -> str:
    """«DentPilot Basic sau DentPilot Plus», «DentPilot Plus, DentPilot Premium sau …»."""
    names = [tiers.NAME[t] for t in ts]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " sau " + names[-1]


def _short(t: str) -> str:
    return tiers.NAME[t].split()[-1]


def _names_short(ts) -> str:
    """«DentPilot Basic, Plus sau Premium», «DentPilot Plus sau Basic» — имя марки один раз."""
    short = [_short(t) for t in ts]
    return "DentPilot " + (short[0] if len(short) == 1 else ", ".join(short[:-1]) + " sau " + short[-1])


def _module_note(sub, now: datetime) -> str:
    """Что будет с модулем SMS и календарями врачей при выборе (условия `§ 4.2`, `§ 16.10`) — по состоянию подписки."""
    cur = tiers.current(sub)
    vu = _ts(sub["valid_until"]) if sub else None
    running = vu is not None and vu > now
    until = tiers.sms_until(sub)
    sold = tiers.offered(sub)
    no_sms = [t for t in sold if t not in tiers.SMS_TIERS]
    with_sms = [t for t in sold if t in tiers.SMS_TIERS]
    no_doc = [t for t in sold if t not in tiers.GDOC_TIERS]
    with_doc = [t for t in sold if t in tiers.GDOC_TIERS]
    sms_only = [t for t in with_sms if t not in tiers.GDOC_TIERS]
    said = ["Varianta o alegeți la fiecare plată."]
    if sms_only:
        said.append(f"{_names_or(sms_only)} pornește modulul SMS imediat după confirmarea plății"
                    + (f", {_names_or(with_doc)} — și calendarele medicilor în Google." if with_doc else "."))
    elif with_doc:
        said.append(f"{_names_or(with_doc)} pornește modulul SMS și calendarele medicilor în Google imediat după "
                    f"confirmarea plății.")
    if cur in tiers.SMS_TIERS and no_sms and running:
        said.append(f"Cu {_names_or(no_sms)} modulul SMS rămâne pornit până la sfârșitul perioadei în curs "
                    f"(<b>{_ro(sub['valid_until'])}</b>) și se oprește apoi; SMS-urile rămase nu se pierd.")
    elif cur in tiers.SMS_TIERS and no_sms:
        said.append(f"Cu {_names_or(no_sms)} modulul SMS se oprește; SMS-urile rămase nu se pierd.")
    elif cur not in tiers.SMS_TIERS and until is not None and until > now:
        said.append(f"Acum clinica are {tiers.NAME[cur]}: modulul SMS mai funcționează până la "
                    f"<b>{_ro(sub['sms_until'])}</b>.")
    elif cur not in tiers.SMS_TIERS:
        said.append(f"Acum clinica are {tiers.NAME[cur]}: modulul SMS este oprit, SMS-urile rămase așteaptă.")
    back = f"legătura medicilor rămâne și pornește din nou la plata {' sau '.join(map(_short, with_doc or [cur]))}."
    if cur in tiers.GDOC_TIERS and no_doc and running:
        said.append(f"Cu {_names_short(no_doc[::-1])} calendarele medicilor mai funcționează până la sfârșitul "
                    f"perioadei în curs (<b>{_ro(sub['valid_until'])}</b>), apoi programul scoate din "
                    f"ele toate programările, și pe cele trecute; {back}")
    elif cur in tiers.GDOC_TIERS and no_doc:
        said.append(f"Cu {_names_short(no_doc[::-1])} calendarele medicilor se opresc, iar programul scoate "
                    f"din ele toate programările, și pe cele trecute; {back}")
    said.append("SMS-urile se plătesc separat, în pachete — în nicio variantă nu intră în abonament.")
    return f"<p class='note'>{' '.join(said)}</p>"


def _tier_card(sub, t: str, checked: bool) -> str:
    m1 = pay.amount_for(sub, t, 1)
    y = pay.amount_for(sub, t, 12)
    lis = "".join(f"<li class='{'' if ok else 'no'}'>{_CHECK if ok else _DASH}<span>{esc(x)}</span></li>"
                  for ok, x in _TIER_PERKS[t])
    fine = "<span class='fine'>SMS-urile — în pachete, separat de abonament</span>" if t in tiers.SMS_TIERS else ""
    return (f"<label class='tier'><input type='radio' name='tier' value='{t}'{' checked' if checked else ''} required "
            f"data-name='{esc(tiers.NAME[t])}' data-m='{_mdl(m1)}' data-y='{_mdl(y)}'>"
            f"<span class='nm'>{esc(tiers.NAME[t])}</span><span class='what'>{esc(tiers.WHAT[t])}</span>"
            f"<span class='pr'>{_mdl(m1)} MDL <small>/ lună</small></span>"
            f"<span class='yr'>sau {_mdl(y)} MDL pe an — o lună gratuită</span><ul>{lis}</ul>{fine}</label>")


def _pe_luna(t: str, n: int) -> str:
    return f"{mail.persoane(n)} · {_mdl(tiers.copie_price(t, n))} MDL pe lună"


def _opt_hint(t: str, n: str, on: bool, text: str) -> str:
    return f"<p class='note' data-t='{t}' data-n='{n}'{'' if on else ' style=display:none'}>{text}</p>"


def _fara(opt: dict) -> str:
    """Что будет с телефонами пробной клиники без опции."""
    return (f"Fără acces: telefoanele merg până la {_ro(_iso(opt['end']))} și încă {mail.zile(opt['grace'])}, apoi se închid, iar peste "
            f"30 de zile copia se șterge de pe server")


def _opt_ales(opt: dict | None, t: str) -> int | None:
    """Что отмечено при открытии формы: 0 — без опции, None — ничего, клиника выбирает сама."""
    if opt is None or not opt["trepte"].get(t):
        return None if opt is not None and opt["must"] else 0
    n = opt["ales"]
    return n if n is None or not n or n in opt["trepte"][t] else None


def _opt_pick(opt: dict | None, sub, t: str, now: datetime) -> str:
    """Выбор опции в форме продления: ступени каждого варианта (чужие скрыты) и слова о том, что изменится."""
    if opt is None:
        return ""
    title = "Telefoanele echipei după perioada de probă" if opt["must"] else "Acces de pe telefon"
    head = f"<span class='lbl'>{title}</span>"
    end, have = _ro(_iso(opt["end"])), opt["have"]
    gone = f"<p class='note'>Opțiunea este plătită până la {end}. Pentru perioada următoare nu se mai oferă.</p>"
    if not any(opt["trepte"].values()):
        if have:
            return head + gone if not opt["sold"] else ""
        if not opt["sold"] or opt["early"]:
            return ""
        if opt["public"]:
            return head + f"<p class='note'>{cont_text('opt_add')}</p>"
        return "" if opt["acord"] else (
            head + f"<label class='chk'><input type='checkbox' disabled> <span>Cu acces de pe telefon (Copia pe serverul DentPilot)</span></label>"
                   f"<p class='note'>{cont_text('opt_acord')}</p>")
    ales = _opt_ales(opt, t)
    zero = _fara(opt) if opt["must"] else "Fără acces de pe telefon"
    boxes = f"<label><input type='radio' name='copie' value='0' data-m='0' data-y='0'{' checked' if ales == 0 else ''} required> {zero}</label>"
    hints = [_opt_hint("", "0", ales == 0, f"Fără opțiune telefoanele merg până la {end} și încă {mail.zile(opt['grace'])}. După aceea se închid, "
                                          f"iar peste 30 de zile copia se șterge de pe server.")] if have and opt["end"] and opt["end"] > now else []
    for x, ns in opt["trepte"].items():
        if have and not ns:
            hints.append(_opt_hint(x, "", x == t, f"Cu {tiers.NAME[x]} opțiunea nu se oferă pentru perioada următoare."))
        for n in ns:
            p, on = tiers.copie_price(x, n), x == t and ales == n
            boxes += (f"<label data-t='{x}'{'' if x == t else ' style=display:none'}><input type='radio' name='copie' value='{n}' data-m='{pay.amount(1, p)}' "
                      f"data-y='{pay.amount(12, p)}'{' checked' if on else ''}{'' if x == t else ' disabled'} required> "
                      f"{'Cu acces de pe telefon: ' if opt['must'] else ''}{_pe_luna(x, n)}</label>")
            if opt["trial"] and opt["end"]:
                left = "rămâne o persoană" if n == 1 else "pot intra până la 10 persoane" if n == 10 else f"rămân {n} persoane"
                hints.append(_opt_hint(x, str(n), on, f"Accesul de pe telefon este inclus în perioada de probă, până la {end}, pentru cel mult "
                                                      f"{tiers.PROBA_LOCURI} persoane. Cu opțiunea plătită, în {tiers.NAME[x]} {left}."))
            elif opt["end"] and opt["end"] > now and n < have:
                hints.append(_opt_hint(x, str(n), on, f"Până la {end} pot intra {_pers(have)}, după aceea — {_pers(n)}. Dacă sunt mai multe, "
                                                      f"directorul alege cine rămâne, în program."))
            elif opt["end"] and opt["end"] > now and n > have:
                what = "Numărul nou de persoane" if have else "Opțiunea"
                hints.append(_opt_hint(x, str(n), on, f"Abonamentul se încheie la {end}. {what} intră în nota pentru perioada următoare și merge "
                                                      f"imediat după plată; zilele până la {end} nu se plătesc."))
    early = ("<p class='note'>Mai multe persoane — în secțiunea „Acces de pe telefon”: diferența se plătește numai pentru restul perioadei.</p>"
             if opt["early"] and not opt["public"] else "")
    return f"{head}<div class='tel'><div class='seg'>{boxes}</div>{''.join(hints)}</div>{early}"


# Ступени — у каждого варианта свои: при смене варианта остаётся то же число, меньшее переходит в ближайшее большее,
# а когда и большего нет, не отмечено ничего — выбирает клиника. Слушатель стоит после _TOTAL_JS и дописывает его итог.
_OPT_JS = ("(function(){document.querySelectorAll('form.pick').forEach(function(f){var b=f.querySelector('.tel');if(!b)return;"
           "function up(){var t=f.querySelector('[name=tier]:checked'),m=f.querySelector('[name=months]:checked');if(!t||!m)return;"
           "var was=b.querySelector('input:checked'),on=[];b.querySelectorAll('label[data-t]').forEach(function(l){"
           "var i=l.querySelector('input'),ok=l.dataset.t==t.value;l.style.display=ok?'':'none';i.disabled=!ok;if(ok)on.push(i)});"
           "if(was&&was.disabled){was.checked=false;on.some(function(i){return +i.value>=+was.value?(i.checked=true):false})}"
           "var c=b.querySelector('input:checked'),n=c?c.value:'-',y=m.value=='12';"
           "b.querySelectorAll('[data-n]').forEach(function(h){h.style.display=(!h.dataset.t||h.dataset.t==t.value)&&(!h.dataset.n||h.dataset.n==n)?'':'none'});"
           "var s=+(y?t.dataset.y:t.dataset.m).replace(/\\D/g,'')+(c?+c.getAttribute(y?'data-y':'data-m'):0);"
           "f.querySelector('.total .s').textContent=String(s).replace(/\\B(?=(\\d{3})+(?!\\d))/g,'\\u00a0')+' MDL';"
           "if(c&&+n)f.querySelector('.total .t').innerHTML+=' · cu acces de pe telefon'}"
           "f.addEventListener('change',up);up()})})()")


def tier_form(sub, action: str, card_on: bool, now: datetime, tier: str = "", months: int = 1,
              extra: str = "", replace: str = "", opt: dict | None = None) -> str:
    """Форма варианта и срока для /plata и кабинета; `extra` — поля перед галочкой, `replace` — заменяемая нота, `opt` — payments.forma."""
    sold = tiers.offered(sub)
    if not sold:
        return ("<p class='empty'>Abonamentul nu se poate plăti acum online. Scrieți-ne — vă trimitem nota de "
                "plată noi.</p>")
    t = tiers.pick(sub, tier)
    cards = "".join(_tier_card(sub, x, x == t) for x in sold)
    # срок — только из ряда, иначе месяц: нота SMS (months = 0), принятая за ноту абонемента, дала бы
    # форму без отмеченного срока и «0 MDL»
    months = months if months in pay.MONTHS else 1

    def seg(m: int, text: str, gift: str = "") -> str:
        return (f"<label><input type='radio' name='months' value='{m}'{' checked' if m == months else ''} required> {text}"
                f"{(' <span class=gift>' + gift + '</span>') if gift else ''}</label>")
    when = "un an (12 luni)" if months == 12 else "o lună"
    tel, n = _opt_pick(opt, sub, t, now), _opt_ales(opt, t) or 0
    total = (f"<div class='total'><span class='t'><b>{esc(tiers.NAME[t])}</b> · {when}{' · cu acces de pe telefon' if n else ''}</span>"
             f"<span class='s'>{_mdl(pay.amount_for(sub, t, months, n))} MDL</span></div>")
    if replace:
        note = (f"<p class='note'>Nota {esc(replace)} se anulează și primiți una nouă, cu altă referință — nu mai "
                f"plătiți nota veche.</p>")
        buttons = _buttons(card_on, "Înlocuiește nota de plată", online_prefix="Înlocuiește și ")
    else:
        note = _module_note(sub, now)
        buttons = _buttons(card_on, "Transfer bancar — primesc nota de plată")
    return (f"<form method='post' action='{action}' class='pick'><span class='lbl'>Varianta</span>"
            f"<div class='tiers'>{cards}</div><span class='lbl'>Termen</span><div class='seg'>"
            f"{seg(1, 'O lună')}{seg(12, 'Un an (12 luni)', 'o lună gratuită')}</div>{tel}{total}{note}{extra}"
            f"{_terms_box()}{buttons}</form><script>{_TOTAL_JS}</script>{f'<script>{_OPT_JS}</script>' if tel else ''}")


def pending_note(p, sub, action: str, card_on: bool, now: datetime, opt: dict | None = None) -> str:
    """Ожидающая нота на /plata и в кабинете: вариант и срок в строке ноты, карта — ТОЖЕ за
    галочкой условий (прямой ссылки maib на странице нет: та пускала бы мимо галочки),
    реквизиты перевода, «Altă variantă sau alt termen?» — замена ноты (payments.choose)."""
    tier = p["tier"] if p["tier"] in tiers.TIERS else tiers.PLUS
    try:
        ways = f"<pre class='pay'>{esc(mail.ways_to_pay(p['reference'], p['amount'], None))}</pre>"
    except RuntimeError:
        ways = "<p>Datele pentru transfer bancar le primiți pe e-mail.</p>"
    card = ""
    if _online(card_on):
        card = (f"<form method='post' action='{action}'><input type='hidden' name='tier' value='{tier}'>"
                f"<input type='hidden' name='months' value='{p['months']}'>{_terms_box()}"
                f"{_buttons(card_on)}</form>")
    change = (f"<details class='more'><summary>Altă variantă sau alt termen?</summary>"
              f"{tier_form(sub, action, card_on, now, tier, int(p['months']), replace=p['reference'], opt=opt)}</details>")
    more = f", cu acces de pe telefon ({mail.persoane(int(p['copie']))})" if p["copie"] else ""
    if opt is not None and opt["must"] and not p["copie"]:
        change = f"<p class='warnbox' style='margin:12px 0 0'>{_fara(opt)}.</p>" + change
    return (f"<p><b>Nota de plată {esc(p['reference'])}</b> — <b>{esc(tiers.NAME[tier])}</b>{more}, "
            f"{mail.luni(p['months'])}: <b>{_mdl(p['amount'])} MDL</b> <span class='tag warn'>în așteptare</span></p>"
            f"{card}{ways}"
            f"<p class='muted' style='margin:0'>După confirmarea plății termenul se prelungește automat — programul "
            f"îl preia singur, o dată pe zi sau cu «Verifică acum»; primiți și confirmarea pe e-mail.</p>{change}")


def _sms_note_pay(p, action: str, card_on: bool) -> str:
    """Как заплатить ожидающую ноту SMS (пакет, год имени) — одна разметка на страницу оплаты и
    кабинет: карта за галочкой условий (поле `ref`, когда maib настроен) и реквизиты перевода.
    Слова после оплаты — по виду ноты (mail.SMS_DONE): срока у пакета нет."""
    try:
        ways = (f"<pre class='pay'>"
                f"{esc(mail.ways_to_pay(p['reference'], p['amount'], None, kind=p['kind']))}</pre>")
    except RuntimeError:
        ways = "<p>Datele pentru transfer bancar le primiți pe e-mail.</p>"
    card = (f"<form method='post' action='{action}'><input type='hidden' name='ref' value='{esc(p['reference'])}'>"
            f"{_terms_box()}{_buttons(card_on)}</form>") if _online(card_on) else ""
    return card + ways


def sms_notes_block(notes: list, action: str, card_on: bool) -> str:
    """Ожидающие ноты SMS и остатка опции на странице оплаты: заголовок — что оплачивается, номер ноты — подписью."""
    out = []
    for p in notes:
        what = pay.subject(p)
        out.append(f"<div class='card narrow' style='max-width:760px'>"
                   f"{_chead('phone' if p['kind'] == 'copie' else 'message', esc(what[:1].upper() + what[1:]), 'nota de plată ' + esc(p['reference']))}"
                   f"<p><b>{_mdl(p['amount'])} MDL</b> <span class='tag warn'>în așteptare</span></p>"
                   f"{_sms_note_pay(p, action, card_on)}</div>")
    return "".join(out)


def _cont_payments(c, sub, payments: list, q: str = "", group=None, group_link: bool = True,
                   sms_tab: bool = False, opt: dict | None = None) -> str:
    """Абонемент и ноты клиники в кабинете; `group` — общая нота с ней (своя не выставляется), `sms_tab` — есть вкладка SMS."""
    now = datetime.now(timezone.utc)
    # нота абонемента — только вида license: нота SMS (months = 0), принятая за неё, дала бы
    # «Altă variantă» без срока и «0 MDL»; ноты SMS — своими строками (_cont_sms_due)
    pending = [p for p in payments if p["status"] == "pending" and p["clinic_id"] == c["id"]
               and (p["kind"] or "license") == "license"]
    sms_due = [p for p in payments if p["status"] == "pending" and p["clinic_id"] == c["id"]
               and (p["kind"] or "license") in ("sms", "sms_name")]
    if group is not None:
        top = (f"<p>Abonamentul acestei clinici este în <b>nota comună {esc(group['reference'])}</b> — "
               f"<b>{_mdl(group['amount'])} MDL</b> pentru toate clinicile din ea "
               f"<span class='tag warn'>în așteptare</span>.</p>"
               + ("<p class='btns'><a class='btn' href='/cont/nota-comuna'>Vezi nota comună</a></p>"
                  "<p class='muted'>Altă variantă sau o notă separată pentru această clinică — după anularea notei "
                  "comune, pe pagina ei.</p>" if group_link else
                  "<p class='muted'>Nota comună se vede și se plătește după intrarea în cont cu Google sau cu codul "
                  "pe e-mail.</p>"))
    elif pending:
        top = pending_note(pending[0], sub, f"/cont/nota{q}", maib.enabled(), now, opt)
    elif len(c["idno"] or "") == 13:
        top = (f"{_steps(maib.enabled())}{tier_form(sub, '/cont/nota' + q, maib.enabled(), now, opt=opt)}"
               f"<p class='muted'>Nota de plată cu referința și datele pentru plată apare aici și vine pe e-mail; "
               f"după confirmarea plății termenul se prelungește, iar programul îl preia singur.</p>")
    else:
        offer = "; ".join(f"{tiers.NAME[t]} — {_mdl(tiers.price(sub, t))} MDL pe lună sau "
                          f"{_mdl(pay.amount_for(sub, t, 12))} MDL pe an" for t in tiers.offered(sub))
        top = (f"{_steps(maib.enabled())}<p>Pentru abonament ({offer or 'prețul din oferta de pe dentpilot.md'}) completați "
               f"IDNO-ul clinicii în datele de mai jos, apoi {_subscribe_label(sub).lower()[0] + _subscribe_label(sub)[1:]} "
               f"— nota de plată apare aici.</p>")
    rows = "".join(
        f"<tr><td class='mono'>{esc(p['reference'])}</td><td>{p['amount']} MDL</td>"
        f"<td>{_cont_term(p)}</td>"
        f"<td>{_ro(p['created_at'])}</td>"
        f"<td>{_pay_tag_ro(p['status'])}{(' · ' + _ro(p['paid_at'])) if p['paid_at'] else ''}"
        f"</td><td>{_receipt_link_ro(p)}</td></tr>" for p in payments)
    # шесть столбцов не входят в 390 px телефона: без обёртки таблица раздвигает всю страницу вбок
    table = (f"<div class='tscroll'><table><tr><th>Referința</th><th>Suma</th><th>Termen</th><th>Data</th><th>Stare</th>"
             f"<th>Document</th></tr>"
             f"{rows or '<tr><td colspan=6 class=muted>Nu sunt note de plată</td></tr>'}</table></div>") if payments else ""
    return top + _cont_sms_due(sms_due, f"/cont/sms/nota{q}", maib.enabled(), pointer=sms_tab) + table


def _cont_sms_due(notes: list, action: str, card_on: bool, pointer: bool = False) -> str:
    """Ожидающие ноты SMS в кабинете; `pointer` — нота платится во вкладке SMS: здесь строка-ссылка, без второй формы."""
    out = []
    for p in notes:
        what = pay.subject(p)
        line = (f"<p><b>Nota de plată {esc(p['reference'])}</b> — {esc(what)}: "
                f"<b>{_mdl(p['amount'])} MDL</b> <span class='tag warn'>în așteptare</span></p>")
        how = ("<p class='muted' style='margin:0'>O plătiți în fila <a href='#sms'>SMS</a> — cu cardul sau prin "
               "transfer bancar.</p>" if pointer else _sms_note_pay(p, action, card_on))
        out.append(f"<div class='terms'>{line}{how}</div>")
    return "".join(out)


def _cont_sms_shop(c, shop: dict, notes: list, q: str, card_on: bool) -> str:
    """Кабинет › SMS: остаток своей клиники, пакеты — прайс сервера; другой пакет заменяет ожидающую ноту (нота вида одна)."""
    action = f"/cont/sms/nota{q}"
    chip = f"<span class='price'>sold: {_mdl(shop['balance'])} SMS</span>"
    keep = " SMS-urile rămase nu expiră." if not config.SMS_PACK_DAYS else ""
    top = (f"<p class='lic'>Clinica are <b>{_mdl(shop['balance'])} SMS</b>.</p>"
           f"<p class='muted' style='margin:0 0 4px'>SMS-urile se cumpără în pachete, plătite în avans.{keep} "
           f"Soldul îl vedeți și în program, în Setări › SMS.</p>")
    due = "".join(
        f"<div class='terms'><p><b>Nota de plată {esc(p['reference'])}</b> — {esc(pay.subject(p))}: "
        f"<b>{_mdl(p['amount'])} MDL</b> <span class='tag warn'>în așteptare</span></p>"
        f"{_sms_note_pay(p, action, card_on)}</div>" for p in notes)
    open_pack = next((p for p in notes if (p["kind"] or "") == "sms"), None)
    sold = not shop["closed"] and bool(shop["packs"]) and len(c["idno"] or "") == 13
    opts = "".join(f"<label><input type='radio' name='pack' value='{int(x['units'])}' required> "
                   f"{_mdl(x['units'])} SMS — {_mdl(x['price'])} MDL</label>" for x in shop["packs"])
    if open_pack is not None:
        buy = ("<p class='muted' style='margin:14px 0 0'>După confirmarea plății SMS-urile se adaugă automat, iar "
               "programul preia singur noul sold.</p>")
        if sold:
            # другой пакет — замена ноты: та же форма, кнопки и предупреждение — как у ноты абонемента
            buy += (f"<details class='more'><summary>Alt pachet?</summary>"
                    f"<form method='post' action='{action}'><div class='seg' style='margin-top:12px'>{opts}</div>"
                    f"<p class='note'>Nota {esc(open_pack['reference'])} se anulează și primiți una nouă, cu altă "
                    f"referință — nu mai plătiți nota veche.</p>{_terms_box()}"
                    f"{_buttons(card_on, 'Înlocuiește nota de plată', online_prefix='Înlocuiește și ')}</form></details>")
    elif shop["closed"]:
        buy = f"<p class='empty' style='margin-top:14px'>{esc(cont_text(shop['closed']))}</p>"
    elif not shop["packs"]:
        buy = f"<p class='empty' style='margin-top:14px'>{esc(cont_text('sms_no_packs'))}</p>"
    elif len(c["idno"] or "") != 13:
        buy = ("<p class='empty' style='margin-top:14px'>Pentru un pachet SMS completați mai întâi IDNO-ul clinicii "
               "(13 cifre), în <a href='#clinica'>datele clinicii</a> — nota de plată se emite pe el.</p>")
    else:
        buy = (f"<form method='post' action='{action}'><span class='lbl'>Pachet nou</span>"
               f"<div class='seg'>{opts}</div>{_terms_box()}"
               f"{_buttons(card_on, 'Transfer bancar — primesc nota de plată')}</form>"
               f"<p class='muted' style='margin:12px 0 0'>Nota de plată vine și pe e-mail. După confirmarea plății "
               f"SMS-urile se adaugă automat, iar programul preia singur noul sold. Pachetul se poate comanda și "
               f"din program, Setări › SMS.</p>")
    return (f"<div class='card'>{_chead('message', 'SMS · sold și pachete', 'pachete plătite în avans', chip)}"
            f"{top}{due}{buy}</div>")


def _cont_term(p) -> str:
    """Что за нота в таблице кабинета: вариант и срок; общая — «notă comună»; нота SMS — её предмет
    (пакет, год имени): срока у неё нет, и ячейка «0 luni» была неправдой."""
    if (p["kind"] or "license") == "cabinet":
        return "notă comună (mai multe clinici)"
    if (p["kind"] or "license") in ("sms", "sms_name", "copie"):
        return esc(pay.subject(p))
    more = f"cu acces de pe telefon ({mail.persoane(int(p['copie']))}), " if p["copie"] else ""
    return esc((tiers.NAME[p['tier']] + ', ') if p['tier'] in tiers.TIERS else '') + more + esc(mail.luni(p['months']))


def _cont_devices(devices: list, latest: str) -> str:
    """Calculatoare cu DentPilot: версия, Windows, последняя проверка; пусто — объяснение, не тишина."""
    if not devices:
        return ("<div class='empty'>Niciun calculator nu a verificat încă licența. După activare, programul "
                "o face o dată pe zi — atunci apare aici, cu versiunea și data ultimei verificări.</div>")
    from . import fleet
    rows = "".join(
        f"<li><span class='dot{' old' if (d['version'] and latest and fleet.behind(d['version'], latest)) else ''}'></span>"
        f"<div><div>{esc(d['os'] or 'Windows')} — DentPilot {esc(d['version'] or '?')}"
        f"{' <span class=tag warn>versiune veche</span>' if d['version'] and latest and fleet.behind(d['version'], latest) else ''}"
        f"</div><div class='when'>ultima verificare {_ro_time(d['last_seen_at'])} UTC</div></div></li>"
        for d in devices)
    return f"<ul class='dev'>{rows}</ul>"


def _ln_tel(ln) -> str:
    return f"<div class='muted'>cu acces de pe telefon: {mail.persoane(int(ln['copie']))}</div>" if ln["copie"] else ""


def group_note(p, lines: list, action: str, card_on: bool) -> str:
    """Открытая общая нота кабинета на /plata клиники-строки; сменить выбор или отменить — в кабинете."""
    trs = "".join(f"<tr><td><b>{esc(ln['name'])}</b><div class='muted'>{esc(ln['address'] or '—')}</div></td>"
                  f"<td>{esc(tiers.NAME.get(ln['tier'], ln['tier']))}{_ln_tel(ln)}</td><td>{esc(mail.luni(int(ln['months'])))}</td>"
                  f"<td>{_mdl(ln['amount'])} MDL</td></tr>" for ln in lines)
    try:
        ways = f"<pre class='pay'>{esc(mail.ways_to_pay(p['reference'], p['amount'], None))}</pre>"
    except RuntimeError:
        ways = "<p>Datele pentru transfer bancar le primiți pe e-mail.</p>"
    card = (f"<form method='post' action='{action}'><input type='hidden' name='ref' value='{esc(p['reference'])}'>"
            f"{_terms_box()}{_buttons(card_on)}</form>") if _online(card_on) else ""
    return (f"<p>Abonamentul acestei clinici este în <b>nota comună {esc(p['reference'])}</b>: "
            f"<b>{_mdl(p['amount'])} MDL</b> <span class='tag warn'>în așteptare</span></p>"
            f"<div class='tscroll'><table><tr><th>Clinica</th><th>Varianta</th><th>Termen</th><th>Suma</th></tr>"
            f"{trs}</table></div>{card}{ways}"
            f"<p class='muted' style='margin:0'>Altă alegere sau anularea notei comune — din contul clinicii, "
            f"{esc(config.BASE_URL.rstrip('/'))}/cont/nota-comuna.</p>")


def pay_link_page(c, sub, pending, pid: str, msg: str = "", card_on: bool = False, sms_notes: list = (),
                  lines: list = (), opt: dict | None = None) -> str:
    """Оплата по ссылке без входа (paylink.py): ссылка неугадываема и недолговечна — кроме оплаты и IDNO здесь ничего."""
    now = datetime.now(timezone.utc)
    st = license.state(_ts(sub["valid_until"]) if sub else None, sub["grace_days"] if sub else 0, now)
    plan = sub["plan"] if sub else "trial"
    action = f"/plata/{esc(pid)}"
    if sub is not None and sub["valid_until"]:
        what = "Perioada de probă" if plan == "trial" else f"Abonamentul {tiers.NAME[tiers.current(sub)]}"
        cls, tag = STATE_RO.get(st, ("mute", st))
        term = (f"{what} {'este valabilă' if plan == 'trial' else 'este valabil'} până la "
                f"<b>{_ro(sub['valid_until'])}</b> <span class='tag {cls}'>{esc(tag)}</span>")
    else:
        term = "Licența nu este încă activată."
    if pending is not None and pending["kind"] == "cabinet":
        head = _chead("card", esc(c["name"]), f"notă comună pentru {len(lines)} clinici")
        body = f"<p class='lic'>{term}</p>{group_note(pending, list(lines), action, card_on)}"
    elif pending is not None:
        tier = pending["tier"] if pending["tier"] in tiers.TIERS else tiers.PLUS
        head = _chead("card", esc(c["name"]), f"{esc(tiers.NAME[tier])} · "
                                              f"{'un an (12 luni)' if int(pending['months']) == 12 else 'o lună'}")
        body = f"<p class='lic'>{term}</p>{pending_note(pending, sub, action, card_on, now, opt)}"
    else:
        head = _chead("card", esc(c["name"]), "abonament DentPilot · varianta și termenul le alegeți mai jos")
        idno = "" if len(c["idno"] or "") == 13 else (
            "<label for='p-idno'>IDNO-ul clinicii (13 cifre) — necesar pentru abonament</label>"
            "<input id='p-idno' name='idno' maxlength='16' inputmode='numeric' required>")
        body = f"<p class='lic'>{term}</p>{_steps(card_on)}{tier_form(sub, action, card_on, now, extra=idno, opt=opt)}"
    card = f"<div class='card narrow' style='max-width:760px'>{head}{body}</div>"
    if not sms_notes:
        return _cont_shell("Plata abonamentului", card, msg=msg, eyebrow="DentPilot · plata online",
                           lead="Linkul din program sau din e-mailul cu nota de plată: aici plătiți abonamentul "
                                "clinicii — fără parolă, fără cont.")
    # ожидающая нота SMS — первой: иначе пришедший по ссылке ноты пакета видит сверху форму
    # абонемента с её кнопкой карты, а свою ноту — ниже края экрана
    what = ("opțiunea „Acces de pe telefon”" if all(p["kind"] == "copie" for p in sms_notes) else
            "pachetul SMS, opțiunea „Acces de pe telefon”" if any(p["kind"] == "copie" for p in sms_notes) else "pachetul SMS")
    return _cont_shell("Plata online", sms_notes_block(list(sms_notes), action, card_on) + card, msg=msg,
                       eyebrow="DentPilot · plata online",
                       lead="Linkul din program sau din e-mailul cu nota de plată: aici plătiți notele de plată ale "
                            f"clinicii — {what} și, mai jos, abonamentul — fără parolă, fără cont.")


def pay_link_expired_page() -> str:
    sub = "linkul din program este valabil o zi, cel din e-mail — 45 de zile"
    inner = (f"<div class='card narrow'>{_chead('clock', 'Linkul de plată a expirat', sub)}"
             f"<p>Deschideți din nou «Plătește acum» în program — primiți un link nou — sau linkul din cel mai nou "
             f"e-mail cu nota de plată. Sau intrați în "
             f"<a href='/cont'>contul clinicii</a>: acolo comandați nota de plată oricând.</p></div>")
    return _cont_shell("Linkul a expirat", inner, eyebrow="DentPilot · plata din program")


def cont_link_enter_page(clinic: str, action: str) -> str:
    """Живая ссылка /cont/intra/<id>: входит кнопка POST; GET не гасит — его открывают окно программы и предзагрузка."""
    sub = "linkul din program se deschide o singură dată, în 5 minute"
    inner = (f"<div class='card narrow'>{_chead('user', 'Contul clinicii ' + esc(clinic), sub)}"
             f"<p>Intrați în contul clinicii DentPilot din programul clinicii: vedeți abonamentul, notele și "
             f"contul de plată, calculatoarele și datele acestei clinici.</p>"
             f"<form method='post' action='{esc(action)}'><p style='margin:16px 0 0'>"
             f"<button class='primary'>Intră în contul clinicii</button></p></form></div>")
    return _cont_shell("Contul clinicii", inner, eyebrow="DentPilot · intrarea din program")


def cont_link_expired_page() -> str:
    """Ответ /cont/intra/<id> на погашенную или истёкшую ссылку (contlink.py)."""
    sub = "linkul din program se deschide o singură dată, în 5 minute"
    inner = (f"<div class='card narrow'>{_chead('clock', 'Linkul de intrare a expirat', sub)}"
             f"<p>Apăsați din nou «Deschide contul clinicii» în program (pagina Licență) — primiți un link nou. "
             f"Sau <a href='/cont/login'>intrați în contul clinicii</a> cu Google sau cu codul pe e-mail.</p></div>")
    return _cont_shell("Linkul a expirat", inner, eyebrow="DentPilot · intrarea din program")


def _cont_sms(c, info: dict, q: str = "") -> str:
    """Кабинет › SMS: имя отправителя и заявление (бланк sms.md); имя общее на кабинет — `c` и счёт главной клиники."""
    sa = info["acc"]
    shared = info.get("shared") or ""
    state = sa["sender_state"] if sa is not None else "none"
    year = info.get("year") or sms.Y_UNPAID
    price = info.get("name_price") or 0
    note_due = info.get("name_note")
    idle = state == "active" and year in YEAR_RO
    name = sa["sender"] if sa is not None else ""
    cls, word = YEAR_RO[year] if idle else SENDER_RO.get(state, ("mute", state))
    tag = f"<span class='tag {cls}'>{esc(word)}</span>"
    sub = f"acum SMS-urile pleacă de la «{esc(info['from'] or 'DentPilot')}»"
    guide = f"<a class='btn second sm' href='{sms_guide.PATH}{q}'>{_ic('file', 15)} {sms_guide.LINK}</a>"
    if shared:
        # филиал: имя общее, заявка и оплата — в кабинете главной клиники; здесь — только состояние
        has = (f"Cererea pentru <b>{esc(name)}</b> {tag}" if name and state == "rejected" else
               f"Numele <b>{esc(name)}</b> {tag}" if name and state != "none" else
               "Clinica principală nu a cerut încă un nume propriu de expeditor.")
        return (f"<div class='card'>{_chead('message', NAME_CARD, sub, guide)}"
                f"<p style='margin:0 0 8px'>Numele expeditorului este comun pentru clinicile din acest cont: "
                f"cererea și plata se fac la clinica principală, "
                f"<a href='{esc(info.get('owner_href') or '/cont')}'><b>{esc(shared)}</b></a>.</p>"
                f"<p class='muted' style='margin:0'>{has}</p></div>")
    rule = NAME_RULE
    hint = (f"<p class='muted' style='margin:8px 0 0'>{rule} — denumirea juridică sau marca clinicii. "
            "Până la aprobare memento-urile pleacă de la "
            "«DentPilot». Anul numelui propriu se plătește după cerere — aici sau din program, Setări › SMS.</p>")
    # правило сервера — и браузеру: недопустимое имя останавливается до заявки, словами подсказки
    check = f"pattern='{esc(sms.SENDER_RE.pattern.strip('^$'))}' title='{esc(rule)}'"

    def ask(label: str) -> str:
        return (f"<form method='post' action='/cont/sms/nume{q}'><label>{NAME_FIELD}</label>"
                f"<input name='name' value='{esc(name or info['suggest'])}' maxlength='11' {check} required style='max-width:320px'>"
                f"{hint}<p style='margin:14px 0 0'><button class='primary'>{label}</button></p></form>")

    if state == "requested":
        paper = info["paper"]
        miss = info["missing"]
        step1 = (f"<form method='post' action='/cont/sms/cerere.pdf{q}' style='margin:6px 0 0'>"
                 f"<label>{NAME_REP}</label>"
                 f"<input name='rep' value='{esc(c['contact_name'])}' maxlength='80' required style='max-width:420px'>"
                 f"<p style='margin:10px 0 0'><button class='primary'>{_ic('download')} {NAME_DOWNLOAD}</button></p></form>")
        have = (f"<p class='muted' style='margin:6px 0 0'>Primită la {_ro(paper['uploaded_at'])}, "
                f"{max(1, paper['size'] // 1024)} KB. O puteți înlocui cu alt fișier.</p>") if paper else ""
        step3 = (f"<form method='post' action='/cont/sms/cerere{q}' enctype='multipart/form-data' style='margin:6px 0 0'>"
                 f"<input type='file' name='file' accept='application/pdf,.pdf' required style='max-width:420px'>"
                 f"<p style='margin:10px 0 0'><button>{NAME_UPLOAD}</button></p></form>{have}")
        if note_due is not None:
            pay_step = (f"nota de plată {esc(note_due['reference'])} este în așteptare — datele pentru plată sunt "
                        f"mai jos.")
        elif year == sms.Y_FREE:
            pay_step = f"<span class='tag ok'>{NAME_FREE}</span> {name_free_line(info.get('name_free'))}"
        elif year == sms.Y_PREPAID:
            pay_step = f"<span class='tag ok'>{NAME_PAID}</span> {NAME_PAID_WAIT}"
        elif year == sms.Y_ON:
            pay_step = f"<span class='tag ok'>{NAME_PAID}</span> Anul este plătit până la {_ro(sa['sender_until'])}."
        else:
            pay_step = NAME_STEPS["pay"][1]
        pay_li = (f"<li><b>{NAME_STEPS['pay'][0]}</b>: {pay_step}</li>"
                  if price or note_due is not None or year == sms.Y_FREE else "")
        head = f"<p style='margin:0 0 12px'>Numele cerut: <b>{esc(name)}</b> {tag}</p>"
        if miss:
            # заявление без реквизитов не скачать: сначала чего нет, шаги и поле загрузки — после
            body = (f"{head}<p class='empty' style='margin:0 0 14px'><b>{NAME_MISSING}: "
                    f"{esc(', '.join(miss))}.</b> Completați-le în fila "
                    f"<a href='{esc(info.get('data_href') or '#clinica')}'>Clinica</a> («{DATA_CARD}») — apoi "
                    f"aici apar pașii: descărcați cererea, o semnați și o încărcați.</p>"
                    f"<details><summary>{NAME_OTHER}</summary>{ask(NAME_ASK_OTHER)}</details>")
        else:
            def li(key: str, more: str = "") -> str:
                return f"<li><b>{NAME_STEPS[key][0]}</b>: {NAME_STEPS[key][1]}{more}</li>"

            body = (f"{head}<ol class='steps'>{li('download', step1)}{li('sign')}{li('upload', step3)}"
                    f"{pay_li}{li('submit')}</ol>"
                    f"<details><summary>{NAME_OTHER}</summary>{ask(NAME_ASK_OTHER)}</details>")
    elif state == "submitted":
        unpaid = (" Anul numelui nu este încă plătit — plătiți-l mai jos: fără plată, numele aprobat nu se folosește "
                  "și SMS-urile pleacă de la «DentPilot»." if price and year == sms.Y_UNPAID and note_due is None else "")
        body = (f"<p style='margin:0'>Numele <b>{esc(name)}</b> {tag}: cererea semnată a fost depusă la SMS.MD, "
                f"aprobarea durează 1–2 zile lucrătoare. Starea se actualizează aici.{unpaid}</p>")
    elif state == "active":
        if year == sms.Y_OVER:
            said = (f": anul plătit s-a încheiat la {_ro(sa['sender_until'])}, SMS-urile pleacă de la «DentPilot». "
                    f"Numele rămâne aprobat — prelungiți-l mai jos.")
        elif year == sms.Y_UNPAID:
            said = (": operatorii l-au aprobat, dar anul numelui nu este plătit — SMS-urile pleacă de la "
                    "«DentPilot». Plătiți anul mai jos.")
        elif year == sms.Y_FREE:
            said = f", {NAME_FREE} până la {_ro(info.get('name_free'))}."
        else:
            said = f", achitat până la {_ro(sa['sender_until'])}."
        body = (f"<p style='margin:0 0 12px'>Numele <b>{esc(name)}</b> {tag}{said}</p>"
                f"<details><summary>{NAME_OTHER}</summary><p class='muted'>Numele aprobat rămâne până la aprobarea "
                f"celui nou.</p>{ask(NAME_ASK_OTHER)}</details>")
    else:
        note = (f"<p style='margin:0 0 12px'>Cererea pentru <b>{esc(name)}</b> {tag}"
                f"{(': ' + esc(sa['sender_note'])) if sa is not None and sa['sender_note'] else ''}.</p>"
                if state == "rejected" else
                "<p style='margin:0 0 4px'>Clinica nu are încă nume propriu de expeditor: pacienții primesc "
                "memento-urile de la «DentPilot».</p>")
        body = note + ask(NAME_ASK)
    return f"<div class='card'>{_chead('message', NAME_CARD, sub, guide)}{body}{_cont_sms_year(info, state, q)}</div>"


def name_price(price: int) -> str:
    """Цена года имени одной фразой — и форме оплаты, и гиду: число только из прайса сервера."""
    return f"Numele propriu se plătește pe un an: {_mdl(price)} MDL."


def _cont_sms_year(info: dict, state: str, q: str) -> str:
    """Год своего имени: ожидающая нота или заказ той же дверью, что пакет; нет цены в прайсе — блока нет."""
    action, card_on = f"/cont/sms/nota{q}", maib.enabled()
    note = info.get("name_note")
    if note is not None:
        return (f"<div class='terms'><p><b>Nota de plată {esc(note['reference'])}</b> — {esc(pay.subject(note))}: "
                f"<b>{_mdl(note['amount'])} MDL</b> <span class='tag warn'>în așteptare</span></p>"
                f"{_sms_note_pay(note, action, card_on)}</div>")
    price = info.get("name_price") or 0
    year, sa = info.get("year") or sms.Y_UNPAID, info["acc"]
    if year == sms.Y_FREE and state in ("requested", "submitted", "active"):
        # годовой Premium: формы оплаты года нет — сервер её и не примет (sms_name_free)
        return f"<div class='terms'><p><b>{name_free_line(info.get('name_free'))}</b></p></div>"
    if not price or state not in ("requested", "submitted", "active"):
        return ""
    waiting = state in ("requested", "submitted")
    if waiting and year == sms.Y_PREPAID:
        # оплаченный год ждёт одобрения: форма оплаты здесь была бы второй оплатой по ошибке
        return f"<div class='terms'><p><b>{NAME_PAID_WAIT}</b></p></div>"
    if waiting and year == sms.Y_ON:
        return (f"<div class='terms'><p><b>Anul numelui este plătit până la {_ro(sa['sender_until'])}.</b> Numele nou "
                f"îl preia după aprobare.</p></div>")
    if year == sms.Y_OVER:
        what = (f"<p><b>Prelungiți numele cu un an: {_mdl(price)} MDL.</b> Anul nou se numără din "
                f"ziua plății; după confirmare SMS-urile pleacă din nou de la numele clinicii.</p>")
    else:
        what = (f"<p><b>{name_price(price)}</b> Anul se numără "
                f"din ziua în care operatorii aprobă numele; pentru un nume deja aprobat — de la sfârșitul anului plătit.</p>")
    if info.get("name_closed"):
        return f"<div class='terms'>{what}<p class='empty'>{esc(cont_text(info['name_closed']))}</p></div>"
    if not info.get("idno"):
        return (f"<div class='terms'>{what}<p class='empty'>Completați mai întâi IDNO-ul clinicii (13 cifre), în "
                f"<a href='#clinica'>datele clinicii</a> — nota de plată se emite pe el.</p></div>")
    form = (f"<form method='post' action='{action}'><input type='hidden' name='name' value='1'>"
            f"{_terms_box()}{_buttons(card_on, NAME_TRANSFER)}</form>")
    until = _ts(sa["sender_until"]) if sa is not None else None
    if year == sms.Y_ON and until is not None and until - datetime.now(timezone.utc) > timedelta(days=sms.NAME_SOON_DAYS):
        # год идёт и до конца далеко: продление — за кнопкой, а не открытой формой оплаты
        return (f"<div class='terms'><details><summary>{NAME_RENEW}</summary>"
                f"{what}{form}</details></div>")
    return f"<div class='terms'>{what}{form}</div>"


def _crow(x: dict, on: bool, now: datetime) -> str:
    """Строка списка «Clinicile mele»: название и адрес, вариант и цена, срок с состоянием,
    компьютеры, действия (открыть, оплатить, код для компьютера)."""
    c, sub, issue, n = x["c"], x["sub"], x["issue"], x["devices"]
    cid = esc(c["id"])
    if issue is None:
        tier, until = "—", "—"
        tag = ("<span class='tag bad'>închisă</span>" if c["declined_at"]
               else "<span class='tag mute'>cerere de probă în lucru</span>")
    else:
        st = license.state(_ts(sub["valid_until"]) if sub else None, sub["grace_days"] if sub else 0, now)
        cur = tiers.current(sub)
        tier = (f"{tiers.NAME[cur]} · probă" if sub is None or sub["plan"] == "trial"
                else f"{tiers.NAME[cur]} · {_mdl(tiers.price(sub, cur))} MDL / lună")
        until = _ro(sub["valid_until"]) if sub else "—"
        cls, word = STATE_RO.get(st, ("mute", st))
        if st == "active" and issue["reason"] == pay.ADVANCE:
            # срок на оплату первой ноты: не «valabil», а «achitați nota până la»
            until, (cls, word) = f"Activă — achitați nota până la {until}", ADVANCE_TAG
        tag = f"<span class='tag {cls}'>{esc(word)}</span>"
    opn = f"<a class='btn second sm' href='/cont?c={cid}'>Deschide</a>"
    if on:
        act = "<span class='here'>deschisă acum</span>"
    elif not n and not c["declined_at"]:
        act = (f"<form method='post' action='/cont/cod?c={cid}'><button class='primary sm'>Cod de activare</button>"
               f"</form>{opn}")
    elif x["group"] is not None:
        act = f"<a class='btn second sm' href='/cont/nota-comuna'>În nota comună</a>{opn}"
    else:
        act = f"<a class='btn second sm' href='/cont?c={cid}#plati'>Plătește</a>{opn}"
    return (f"<div class='crow{' on' if on else ''}'>"
            f"<div class='who'><a class='nm' href='/cont?c={cid}'>{esc(c['name'])}</a>"
            f"<span class='ad'>{esc(c['address'] or '—')}</span></div>"
            f"<div><span class='k'>Varianta</span><span class='v'>{esc(tier)}</span></div>"
            f"<div><span class='k'>Valabil până la</span><span class='v'>{until} {tag}</span></div>"
            f"<div><span class='k'>Calculatoare</span><span class='v'>{n or 'niciunul'}</span></div>"
            f"<div class='act'>{act}</div></div>")


def _clinics_card(cab: list, cur: str, now: datetime) -> str:
    """«Clinicile mele»: клиники кабинета над дашбордом открытой."""
    add = f"<a class='btn sm' href='/cont/clinica-noua?c={esc(cur)}'>{_ic('plus')} Adaugă clinică</a>"
    common = "<a class='btn second sm' href='/cont/nota-comuna'>Notă comună</a>"
    sub = f"{len(cab)} clinici în acest cont · fiecare are licența și abonamentul ei"
    return (f"<div class='card'>{_chead('building', 'Clinicile mele', sub, common + ' ' + add)}"
            f"<div class='clist'>{''.join(_crow(x, x['c']['id'] == cur, now) for x in cab)}</div></div>")


def _doc_line(d: dict, q: str = "") -> str:
    """Строка документа поставщика: название, версия, ссылка на PDF или «ещё не выложен»."""
    if d["ok"]:
        link = f"<a href='/cont/documente/{d['key']}.pdf{q}'>{_ic('download', 14)} PDF</a>"
        ver = f" <span class='muted'>· versiunea {esc(d['version'])}</span>" if d["version"] else ""
    else:
        link, ver = "<span class='tag mute'>încă nepublicat</span>", ""
    return f"<li><b>{esc(d['title'])}</b>{ver} — {link}<br><span class='muted'>{esc(d['what'])}</span>{_doc_before(d, q)}</li>"


def _doc_before(d: dict, q: str) -> str:
    """Прежние версии документа датами-ссылками; нет — ''."""
    if not d["previous"]:
        return ""
    links = " · ".join(f"<a href='/cont/documente/{d['key']}.pdf{q + '&amp;' if q else '?'}v={day}' style='display:inline-block;padding:4px 0'>{ver}</a>"
                       for day, ver in d["previous"])
    return f"<br><span class='muted'>{'Versiunea anterioară' if len(d['previous']) == 1 else 'Versiunile anterioare'}: {links}</span>"


def _cont_modele(q: str = "", with_sms: bool = False) -> str:
    """Образцы закона 195 (modele.py) в новой вкладке; без `id` у карточки: метка адреса — имя вкладки."""
    rows = "".join(
        f"<li><b>{esc(m['title'])}</b> <span class='muted'>· modelul din {esc(m['version'])}</span> — "
        f"<a href='/cont/modele/{k}{q}' target='_blank' rel='noopener'>{_ic('file', 14)} Deschide</a>"
        f"<br><span class='muted'>{esc(m['what'])}</span></li>" for k, m in modele.MODELE.items()
        if phones.ON or k != "impact")
    about = ("<p class='muted' style='margin:0 0 12px'>Se deschid în browser cu <b>denumirea, IDNO, adresa și "
             "telefonul clinicii</b> deja completate. Câmpurile galbene rămase le completați direct în pagină, apoi "
             "<b>Ctrl+P</b> — tipăriți sau salvați ca PDF. Pagina nu păstrează nimic din ce scrieți. Hârtiile semnate "
             "stau în mapa „Legea 195” a clinicii, împreună cu documentele furnizorului de mai sus.</p>")
    sms_line = ("<p class='muted' style='margin:12px 0 0'>Clinica folosește <b>Pachetul SMS</b>: modelele se deschid "
                "cu secțiunile despre memento-uri incluse (bifa din capul paginii le poate scoate).</p>") if with_sms else ""
    return (f"<div class='card'>{_chead('list', 'Modele pentru clinică', 'Legea 195/2024 · de completat și de tipărit')}"
            f"{about}<ul class='steps' style='margin:0'>{rows}</ul>{sms_line}</div>")


def _pers(n: int) -> str:
    return "o persoană" if n == 1 else f"{n} persoane"


# (цвет, слово) у состояния опции; фразу рядом с ним даёт `_copie_stare`
_COPIE_ST = {"oprit": "mute", "pornit": "ok", "neplătit": "warn", "suspendat": "bad"}


def _copie_stare(v: dict) -> tuple[str, str, str]:
    """Состояние опции → (слово, фраза рядом с ним, что сказать ниже)."""
    pana, start = _ro(_iso(v["pana_la"])), "Porniți copia în program: Setări › Acces de pe telefon."
    if v["st"] == "suspendata":
        why = ("Accesul de pe telefon s-a închis împreună cu licența, iar telefoanele nu mai deschid copia." if v["inchisa"] else
               "Opțiunea nu este plătită, iar telefoanele nu mai deschid copia. Dacă plătiți până atunci, telefoanele merg din nou, "
               "fără să fie legate din nou.")
        return "suspendat", f"Copia se șterge la {_ro(_iso(v['sterge_la']))}", f"{why} Datele clinicii rămân întregi în program."
    if v["st"] in ("nu_e", "stearsa"):
        return "oprit", "", "" if v["acord"] is not None else "Mai întâi acceptați acordul privind copia pe server."
    if v["st"] == "gratie" and v["pornita"]:
        return "neplătit", f"Telefoanele merg până la {_ro(_iso(v['inchis_la']))}", ""
    if v["st"] == "gratie":
        return "neplătit", "", ""
    said = [f"Inclus în perioada de probă, până la {pana}, pentru cel mult {tiers.PROBA_LOCURI} persoane."] if v["proba"] else []
    if not v["proba"] and not v["copie"]:
        said.append(f"Opțiunea este plătită până la {pana}. Pentru perioada următoare nu se mai oferă.")
    if v["pornita"]:
        return "pornit", "", " ".join(said)
    if v["acord"] is None:
        said.append("Acceptați acordul, apoi porniți copia în program." if v["proba"] else "Mai întâi acceptați acordul privind copia pe server.")
    elif v["proba"]:
        said.append(start)
    elif v["a_fost"]:
        return "oprit", "", f"Plătit până la {pana}: până atunci o puteți porni din nou fără altă plată."
    elif v["copie"]:
        return "oprit", f"Plătit până la {pana}, dar nepornit", start
    else:
        said.append(start)
    return "oprit", "", " ".join(said)


def _iso(at: datetime | None) -> str:
    return at.strftime(db.TS) if at is not None else ""


def _copie_plata(opt: dict | None, v: dict, tier: str, q: str, scoped: bool, card_on: bool) -> str:
    """Сколько стоит опция и как её взять: нота остатка, доплата среди срока или строка о форме продления."""
    if opt is None:
        return ""
    action = f"/cont/telefon/nota{q}"
    if scoped and (opt["nota"] is not None or opt["oferte"] or opt["sold"] and not opt["have"]):
        return "<p class='muted' style='margin:14px 0 0'>Opțiunea se plătește după <a href='/cont/login'>intrarea cu Google sau cu codul pe e-mail</a>.</p>"
    if opt["nota"] is not None:
        p = opt["nota"]
        other = (f"<details class='more'><summary>Altă alegere?</summary>{_copie_oferte(opt, tier, action, card_on, p['reference'])}</details>"
                 if opt["oferte"] and opt["acord"] else "")
        return (f"<div class='terms'><p><b>Nota de plată {esc(p['reference'])}</b> — {esc(pay.subject(p))}: <b>{_mdl(p['amount'])} MDL</b> "
                f"<span class='tag warn'>în așteptare</span></p>{_sms_note_pay(p, action, card_on)}{other}</div>")
    if opt["oferte"]:
        # цену видно и до приложения, а платить без него нельзя
        if opt["acord"]:
            return _copie_oferte(opt, tier, action, card_on)
        return "<ul class='steps' style='margin:14px 0 0'>" + "".join(f"<li>{_oferta(r, tier)}</li>" for r in opt["oferte"]) + "</ul>"
    if opt["have"] or opt["early"] or not opt["sold"]:
        return ""
    lis = "".join(f"<li>{esc(tiers.NAME[t])}: {_pe_luna(t, n)}</li>" for t in tiers.offered(None) for n in tiers.copie_sold(t))
    return (f"<ul class='steps' style='margin:14px 0 8px'>{lis}</ul><p class='muted' style='margin:0'>Se alege în nota de plată a abonamentului, mai sus. "
            f"După plată, porniți copia în program: Setări › Acces de pe telefon.</p>")


def _oferta(r, tier: str) -> str:
    name = "" if r.tier == tier else f"{tiers.NAME[r.tier]}, "
    return f"{name}{mail.persoane(r.copie)} · {_mdl(r.amount)} MDL"


def _copie_oferte(opt: dict, tier: str, action: str, card_on: bool, replace: str = "") -> str:
    """Доплата за остаток срока: ступени с суммой, слова о выбранной, условия и кнопки."""
    end, first = _ro(_iso(opt["end"])), opt["oferte"][0]
    boxes = "".join(f"<label><input type='radio' name='ce' value='{r.tier}:{r.copie}'{' checked' if r is first else ''} required> {_oferta(r, tier)}</label>"
                    for r in opt["oferte"])
    hints = ""
    for r in opt["oferte"]:
        left = mail.rest(r.months, r.days)
        if r.tier != tier:
            said = (f"Treceți la {tiers.NAME[r.tier]}, cu opțiunea pentru {mail.persoane(r.copie)}. Până la {end} plătiți numai diferența față de ce ați "
                    f"plătit deja, {left}: {_mdl(r.amount)} MDL. După {end} nota abonamentului este pentru {tiers.NAME[r.tier]}, cu opțiunea.")
        elif opt["have"]:
            said = (f"Acum pot intra {_pers(opt['have'])}. Pentru {_pers(r.copie)} plătiți acum numai diferența pentru rest, {left}: {_mdl(r.amount)} MDL. "
                    f"După {end} ea intră în nota abonamentului.")
        else:
            said = (f"Abonamentul este plătit până la {end}. Pentru opțiune plătiți acum numai restul, {left}: {_mdl(r.amount)} MDL. "
                    f"După {end} ea intră în nota abonamentului.")
        hints += f"<p class='note' data-ce='{r.tier}:{r.copie}'{'' if r is first else ' style=display:none'}>{said}</p>"
    note = f"<p class='note'>Nota {esc(replace)} se anulează și primiți una nouă, cu altă referință — nu mai plătiți nota veche.</p>" if replace else ""
    buttons = _buttons(card_on, "Înlocuiește nota de plată" if replace else "Transfer bancar — primesc nota de plată",
                       online_prefix="Înlocuiește și " if replace else "")
    return (f"<form method='post' action='{action}' class='rest'><span class='lbl'>{'Mai multe persoane' if opt['have'] else 'Adaugă opțiunea'}</span>"
            f"<div class='seg'>{boxes}</div>{hints}{note}{_terms_box()}{buttons}</form><script>{_REST_JS}</script>")


_REST_JS = ("document.querySelectorAll('form.rest').forEach(function(f){f.addEventListener('change',function(){"
            "var c=f.querySelector('[name=ce]:checked');f.querySelectorAll('[data-ce]').forEach(function(h){"
            "h.style.display=c&&h.dataset.ce==c.value?'':'none'})})})")


def _cont_copie(v: dict, tier: str, q: str, scoped: bool, opt: dict | None = None, card_on: bool = False) -> str:
    """Раздел «Acces de pe telefon» во вкладке «Abonament și plăți»: состояние, люди, оплата, приложение о копии."""
    word, till, said = _copie_stare(v)
    locuri = f"<p style='margin:0 0 4px'><b>{'1 persoană' if v['n'] == 1 else 'până la ' + _pers(v['n'])}</b></p>" if v["n"] else ""
    if v["jos"] and v["st"] == "platita":
        day, after = v["jos"]
        locuri += (f"<p style='margin:0 0 4px'>Până la {_ro(_iso(day))} pot intra {_pers(v['n'])}, după aceea — {_pers(after)}. "
                   f"Dacă sunt mai multe, directorul alege cine rămâne, în program.</p>")
    if v["peste_la"] is not None and v["st"] in ("platita", "gratie"):
        locuri += (f"<p class='warnbox' style='margin:8px 0'>Alegeți în program cine rămâne cu acces de pe telefon: "
                   f"sunt mai multe persoane decât locuri.</p>")
    locuri += ("<p class='muted' style='margin:0'>Se numără oamenii care intră de pe telefon. În programul din clinică nu există limită."
               + (f" Pentru mai mult de {max(tiers.LOCURI[tier])} persoane este nevoie de Premium." if max(tiers.LOCURI[tier]) < max(map(max, tiers.LOCURI.values())) else "") + "</p>")
    state = (f"<p style='margin:0 0 8px'><span class='tag {_COPIE_ST[word]}'>{word}</span>{' ' + till if till else ''}</p>"
             + (f"<p style='margin:0 0 12px'>{said}</p>" if said else ""))
    return (f"<div class='card'>{_chead('phone', 'Acces de pe telefon', 'opțiune la abonament: programările și fișele pe telefonul echipei')}"
            f"{state}{locuri}{_copie_acord(v, q, scoped) if v['st'] in ('platita', 'gratie') or v['acord'] is not None or opt is not None and opt['sold'] else ''}"
            f"{_copie_plata(opt, v, tier, q, scoped, card_on)}</div>")


def _copie_acord(v: dict, q: str, scoped: bool) -> str:
    """Приложение о копии: принятое — строкой с актом, иначе — что сделать до включения и форма."""
    act, doc = v["acord"], v["doc"]
    after = ("<p class='steps' style='margin:12px 0;padding:0'>După pornire, la următoarea vizită, clinica dă foaia nouă „Informare și acord” "
             "pacienților care au semnat-o pe cea veche.</p>")
    if act is not None:
        return (f"<p class='okline' style='margin:14px 0 0'>{_CHECK}<span>Acordul privind copia pe server, versiunea {esc(act['version'])}, este "
                f"acceptat la {_ro(act['at'])}. <a href='/cont/acceptari/{esc(act['id'])}{q}'>Actul</a></span></p>"
                f"{after if v['st'] in ('platita', 'gratie') else ''}")
    before = ("<p style='margin:16px 0 6px'><b>Înainte de pornire, clinica:</b></p><ul class='steps' style='margin:0 0 12px'>"
              "<li>Spune pacienților că o copie criptată a fișelor stă pe server: afișează la recepție modelul nou "
              "„Informarea pacienților”, cu bifa despre copie.</li>"
              "<li>Trece copia în registrul de prelucrare și notează evaluarea riscurilor.</li>"
              "<li>Modelele sunt în fila <a href='#documente'>„Documente”</a>.</li></ul>" + after)
    if not doc["ok"]:
        return before + "<p class='muted' style='margin:0'>Acordul privind copia pe server nu este încă publicat de furnizor.</p>"
    pdf = f"<a href='/cont/documente/{contracts.COPIE}.pdf{q}' target='_blank' rel='noopener'>PDF</a>"
    if scoped:
        return (before + f"<p class='muted' style='margin:0'>Acordul privind copia pe server ({pdf}) îl acceptă directorul, după "
                f"<a href='/cont/login'>intrarea cu Google sau cu codul pe e-mail</a>.</p>")
    return (before + f"<form method='post' action='/cont/telefon/acord{q}'><input type='hidden' name='versiune' value='{esc(doc['version'])}'>"
            f"<label class='chk'><input type='checkbox' name='acord' value='1' required> <span>{terms.COPIE_TICK} ({pdf}).</span></label>"
            f"<p class='hint' style='margin:4px 0 12px'>Îl acceptă directorul. Actul de acceptare rămâne în fila „Documente”.</p>"
            f"<button class='primary'>Acceptă acordul</button></form>")


def _cont_docs_body(c, docs: list, mine: list, fragment: str = "", q: str = "", with_sms: bool = False) -> str:
    """Вкладка «Documente»: PDF поставщика, образцы закона 195, акты акцепта (`fragment`), экземпляры клиники."""
    mine = list(mine)
    items = "".join(_doc_line(d, q) for d in docs)
    about = ("<p class='muted' style='margin:0 0 12px'>Documentele sunt semnate electronic de furnizor (semnătură "
             "calificată, MoldSign) și sunt aceleași pentru toate clinicile; clinica este identificată prin acceptarea "
             "Termenilor și condițiilor la activarea programului și la plată. Prețurile sunt cele din "
             f"<a href='{esc(config.SITE_URL.rstrip('/'))}/termeni.html'>Termeni și condiții</a>.</p>")
    prov = (f"<div class='card'>{_chead('file', 'Documentele furnizorului', 'de descărcat și păstrat în evidența clinicii')}"
            f"{about}<ul class='steps' style='margin:0'>{items}</ul></div>")
    acts = fragment or ("<p class='muted' style='margin:0'>Acceptarea Termenilor și condițiilor este înregistrată la "
                        "activarea programului și la fiecare plată; istoricul acceptărilor va apărea aici.</p>")
    all_acts = f"<a class='btn second sm' href='/cont/acceptari{q}'>Toate actele</a>" if fragment else ""
    accept = f"<div class='card'>{_chead('shield', 'Acceptarea termenilor', 'cine și când a acceptat condițiile, în numele clinicii', all_acts)}{acts}</div>"
    opts = "".join(f"<option value='{k}'>{esc(contracts.DOCS[k]['title'])}</option>" for k in contracts.UPLOAD_DOCS
                   if phones.ON or k != contracts.COPIE)
    form = (f"<form method='post' action='/cont/documente/incarca{q}' enctype='multipart/form-data' style='margin:6px 0 0'>"
            f"<div class='grid'><div><label>Documentul</label><select name='doc'>{opts}</select></div>"
            f"<div><label>Fișierul PDF (până la {contracts.MAX_BYTES // (1024 * 1024)} MB)</label>"
            f"<input type='file' name='file' accept='application/pdf,.pdf' required></div></div>"
            f"<p style='margin:12px 0 0'><button class='primary'>Încarcă exemplarul semnat de clinică</button></p></form>")
    trs = "".join(
        f"<tr><td>{esc(contracts.DOCS[r['doc']]['title'])}</td><td class='mono'>{esc(r['version'] or '—')}</td>"
        f"<td>{_ro(r['uploaded_at'])}</td><td>{max(1, (r['size'] or 0) // 1024)} KB</td>"
        f"<td><a href='/cont/documente/{r['id']}/clinica.pdf'>{_ic('download', 14)} PDF</a></td></tr>" for r in mine)
    have = (f"<table style='margin-top:14px'><tr><th>Documentul</th><th>Versiunea</th><th>Încărcat</th><th>Mărime</th><th></th></tr>"
            f"{trs}</table>" if mine else "")
    upload = (f"<div class='card'>{_chead('user', 'Exemplarul semnat de clinică', 'opțional: același document, semnat și de clinică')}"
              f"<p class='muted' style='margin:0 0 6px'>Dacă contabilitatea clinicii are nevoie de un exemplar semnat de ambele "
              f"părți: descărcați PDF-ul de mai sus, semnați-l cu semnătura electronică a clinicii (MSign) sau tipăriți-l, "
              f"semnați-l și scanați-l, apoi încărcați-l aici. Rămâne în contul clinicii; furnizorul îl vede în fișa clinicii.</p>"
              f"{form}{have}</div>")
    return prov + _cont_modele(q, with_sms) + accept + upload


# То же окно описывают `descarca.html` сайта и гид: файл скачан из интернета, издатель — подпись
SMARTSCREEN_NOTE = ("La instalare, Windows poate afișa un ecran albastru SmartScreen: instalatorul este semnat, "
                    "dar programul este încă nou pentru Windows. Deschideți detaliile, verificați că editorul "
                    "este Oleg Bacalu și porniți instalarea.")

# Вкладки кабинета: ключ — не id элемента страницы, иначе метка адреса прокрутит к нему; старые якоря
# #plati и #date ведут на вкладку (data_href → #clinica) — держит test_cont_tabs
CONT_TABS = (("licenta", "shield", "Licență și program"), ("plati", "card", "Abonament și plăți"),
             ("clinica", "building", "Clinica"), ("sms", "message", "SMS"), ("documente", "file", "Documente"),
             ("telefon", "phone", "Telefon"))


# ---------- кабинет на телефоне (pwa.py): голова, вкладка «Telefon», полоса установки, «Fără internet» ----------
# Android или iPhone, вкладка браузера или окно приложения — это знает только телефон. Сервер кладёт в страницу все
# варианты, скрипт головы ставит классы на <html> до первой отрисовки, CSS показывает один. Без скрипта — вариант ПК.

PWA_HEAD = (f"<link rel='manifest' href='{pwa.MANIFEST_PATH}'>"
            f"<meta name='theme-color' content='{pwa.COLOR}'>"
            f"<link rel='icon' type='image/png' sizes='32x32' href='{pwa.ICON_PATH.format(key='32')}'>"
            f"<link rel='apple-touch-icon' href='{pwa.ICON_PATH.format(key='180')}'>"
            "<meta name='apple-mobile-web-app-title' content='DentPilot'>")

# iPad с видом компьютера называет себя «Macintosh» — выдаёт его касание
_PWA_JS = ("(function(){var h=document.documentElement,ua=navigator.userAgent,t=navigator.maxTouchPoints||0;"
           "var ios=/iPhone|iPad|iPod/.test(ua)||(/Macintosh/.test(ua)&&t>1),and=/Android/.test(ua),app=false;"
           "try{app=matchMedia('(display-mode: standalone)').matches||navigator.standalone===true}catch(e){}"
           "h.classList.add('js-pwa',ios?'pwa-ios':and?'pwa-android':'pwa-desktop',app?'pwa-app':'pwa-web',"
           "ios||and?'pwa-phone':'pwa-pc');"
           "if(ios&&/CriOS|FxiOS|EdgiOS|OPiOS/.test(ua))h.classList.add('pwa-ios-other')})();")

# Уведомления на телефоне (push.py). Выход, «Oprește» и отключение своего телефона сперва снимают подписку
# браузера: сервер свою стирает сам, а живая подписка в браузере при новом входе вернулась бы сверкой.
# Сверка при каждом открытии: подписку iPhone система может снять молча, события об этом нет; Android с
# разрешением подписывается заново сам, iPhone — только нажатием (так велит Apple), ему карточка «s-au oprit».
# Разрешение и подписка — в одном обработчике нажатия: iPhone иначе откажет.
_PUSH_JS = (
    "(function(){var h=document.documentElement,c=document.getElementById('dp-push');"
    "function q(s){return document.querySelectorAll(s)}"
    "function pm(){return 'serviceWorker' in navigator&&'PushManager' in window}"
    "function st(s){[].slice.call(h.classList).forEach(function(k){if(k.indexOf('push-')===0)h.classList.remove(k)});"
    "h.classList.add('push-'+s)}"
    "function drop(cb){var done=false;function go(){if(!done){done=true;cb()}}setTimeout(go,2000);"
    "if(!pm())return go();navigator.serviceWorker.getRegistration('/').then(function(r){"
    "return r&&r.pushManager?r.pushManager.getSubscription():null}).then(function(s){return s&&s.unsubscribe()})"
    ".then(go,go)}"
    "window.dpPushOff=drop;"
    "q(\"form[action='/cont/iesire'],form[data-push-stop]\").forEach(function(f){f.addEventListener('submit',"
    "function(e){e.preventDefault();drop(function(){f.submit()})})});"
    "if(!c)return;var key=c.getAttribute('data-key'),on=c.getAttribute('data-on')==='1',"
    "ios=h.classList.contains('pwa-ios');"
    "if(!h.classList.contains('pwa-phone'))return st('pc');if(!h.classList.contains('pwa-app'))return st(ios?'iostab':'tab');"
    "if(!pm()||!('Notification' in window))return st(ios?'old':'none');"
    "if(Notification.permission==='denied')return st('denied');st(on?'on':'off');"
    "var b=atob(key.replace(/-/g,'+').replace(/_/g,'/')+'==='.slice((key.length+3)%4)),K=new Uint8Array(b.length),R=null;"
    "for(var i=0;i<b.length;i++)K[i]=b.charCodeAt(i);"
    "function same(s){var k=s.options&&s.options.applicationServerKey;if(!k)return true;k=new Uint8Array(k);"
    "if(k.length!==K.length)return false;for(var i=0;i<k.length;i++)if(k[i]!==K[i])return false;return true}"
    "function send(s,auto){var j=s.toJSON();return fetch('/cont/telefon/push',{method:'POST',credentials:'same-origin',"
    "headers:{'Content-Type':'application/json'},body:JSON.stringify({endpoint:j.endpoint,keys:j.keys,auto:auto})})}"
    "function sub(r){return r.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:K})}"
    "function back(code){var u=c.getAttribute('data-back')+code+'#telefon';"
    "if(location.pathname+location.search===u.split('#')[0])location.reload();else location.href=u}"
    "navigator.serviceWorker.register('" + pwa.SW_PATH + "').then(function(){return navigator.serviceWorker.ready})"
    ".then(function(r){R=r;return r.pushManager.getSubscription()})"
    ".then(function(s){return s&&!same(s)?s.unsubscribe().then(function(){return null}):s})"
    ".then(function(s){if(s)return send(s,true).then(function(x){st(x.ok?'on':'off')});if(!on)return;"
    "if(Notification.permission==='granted'&&!ios)return sub(R).then(function(n){return send(n,true)})"
    ".then(function(x){st(x.ok?'on':'lost')});st('lost')}).catch(function(){});"
    "q('[data-push-on]').forEach(function(btn){btn.addEventListener('click',function(){btn.disabled=true;"
    "Notification.requestPermission().then(function(v){if(v!=='granted'){btn.disabled=false;"
    "return st(v==='denied'?'denied':'off')}"
    "return (R?Promise.resolve(R):navigator.serviceWorker.ready).then(sub).then(function(n){return send(n,false)})"
    ".then(function(x){back(x.ok?'push_on':'push_fail')})}).catch(function(){btn.disabled=false;back('push_fail')})"
    "})})})();")

# Кнопка установки Android — только когда браузер прислал beforeinstallprompt (Samsung Internet, Firefox его не
# шлют: там строка про меню браузера). Метка приложения — один раз за вкладку: если кука не встала, страница не
# уходит в круг перезагрузок. Возврат в окно приложения после минуты — свежая страница (нот и срока лицензии в
# окне без адресной строки иначе не обновить), но не поверх начатой формы.
_PWA_LATE_JS = (
    "(function(){var h=document.documentElement,ev=null;function q(s){return document.querySelectorAll(s)}"
    "window.addEventListener('beforeinstallprompt',function(e){e.preventDefault();ev=e;h.classList.add('pwa-bip')});"
    "window.addEventListener('appinstalled',function(){ev=null;h.classList.remove('pwa-bip');h.classList.add('pwa-installed')});"
    "q('[data-pwa-install]').forEach(function(b){b.addEventListener('click',function(e){if(!ev)return;e.preventDefault();"
    "ev.prompt();ev.userChoice.then(function(){ev=null;h.classList.remove('pwa-bip')})})});"
    "if('serviceWorker' in navigator)navigator.serviceWorker.register('" + pwa.SW_PATH + "').catch(function(){});"
    "var K='dp-pwa-strip';try{if(localStorage.getItem(K))h.classList.add('pwa-strip-off')}catch(e){}"
    "q('[data-strip-close]').forEach(function(b){b.addEventListener('click',function(){h.classList.add('pwa-strip-off');"
    "try{localStorage.setItem(K,'1')}catch(e){}})});"
    "var d=document.getElementById('dlg-phone'),f=null;"
    "if(d){q('form[data-phone]').forEach(function(x){x.addEventListener('submit',function(e){e.preventDefault();f=x;"
    "d.querySelector('.q').textContent=x.hasAttribute('data-own')?d.getAttribute('data-own')"
    ":d.getAttribute('data-other').replace('{}',x.getAttribute('data-phone'));d.hidden=false})});"
    "d.querySelector('[data-dlg-yes]').addEventListener('click',function(){if(!f)return;"
    "if(f.hasAttribute('data-own')&&window.dpPushOff)window.dpPushOff(function(){f.submit()});else f.submit()});"
    "q('[data-dlg-close]').forEach(function(b){b.addEventListener('click',function(){d.hidden=true;f=null})})}"
    "var g=document.getElementById('dlg-acc'),fa=null;"
    "if(g){q('form[data-acc]').forEach(function(x){x.addEventListener('submit',function(e){e.preventDefault();fa=x;"
    "g.querySelector('.q').textContent=g.getAttribute('data-q').replace('{}',x.getAttribute('data-acc'));g.hidden=false})});"
    "g.querySelector('[data-dlg-yes]').addEventListener('click',function(){if(fa)fa.submit()});"
    "g.querySelectorAll('[data-dlg-close]').forEach(function(b){b.addEventListener('click',function(){g.hidden=true;fa=null})})}"
    "function seen(){var a=document.querySelector('.ctabs a.on');if(a)a.parentNode.scrollLeft="
    "Math.max(0,a.offsetLeft-a.parentNode.offsetWidth/2+a.offsetWidth/2)}"
    "function tel(){h.classList.toggle('on-telefon',location.hash==='#telefon')}"
    "seen();tel();window.addEventListener('hashchange',function(){tel();setTimeout(seen,0)});"
    "var app=h.classList.contains('pwa-app'),mark=h.getAttribute('data-app');if(!app||mark===null)return;"
    "if(mark==='0'&&h.classList.contains('pwa-phone')){var once=true;"
    "try{once=!sessionStorage.getItem('dp-app-mark');sessionStorage.setItem('dp-app-mark','1')}catch(e){}"
    "if(once){var b=new URLSearchParams();b.set('touch',String(navigator.maxTouchPoints||0));"
    "fetch('/cont/telefon/aplicatie',{method:'POST',body:b,credentials:'same-origin'})"
    ".then(function(r){if(r.status===201)location.reload()}).catch(function(){})}}"
    "if('setAppBadge' in navigator){var n=+h.getAttribute('data-badge')||0;"
    "(n?navigator.setAppBadge(n):navigator.clearAppBadge()).catch(function(){})}"
    "var hid=0,dirty=false;document.addEventListener('input',function(){dirty=true});"
    "document.addEventListener('visibilitychange',function(){if(document.hidden){hid=Date.now();return}"
    "if(hid&&!dirty&&Date.now()-hid>=60000)location.reload()})})();" + _PUSH_JS)

_ASK = "x.getAttribute('data-phone'));d.hidden=false"
_ASK_REZ = "x.getAttribute('data-phone'));if(x.hasAttribute('data-ask'))d.querySelector('.q').textContent=x.getAttribute('data-ask');d.hidden=false"


def _late_js() -> str:
    return _PWA_LATE_JS.replace(_ASK, _ASK_REZ) if phones.ON else _PWA_LATE_JS


_PWA_CSS = """
.only,.oi-ios,.oi-android,.o-phone{display:none}
html:not(.js-pwa) .o-desktop,html.pwa-desktop .o-desktop,html.pwa-phone.pwa-web.pwa-android .o-android,
html.pwa-phone.pwa-web.pwa-ios .o-ios,html.pwa-ios.pwa-app .o-ios-app,html.pwa-ios-other .o-ios-other,
html.pwa-phone .o-phone{display:block}
html.pwa-ios .oi-ios,html.pwa-android .oi-android{display:inline}
html.pwa-ios-other .ios-safari,html.pwa-phone .no-phone,html.pwa-app .not-app{display:none!important}
.bip{display:none}html.pwa-bip .bip{display:block}
.is-inst{display:none!important}html.pwa-installed .is-inst{display:flex!important}html.pwa-installed .not-inst{display:none}
.entry{display:flex;flex-direction:column}
html.pwa-ios.pwa-app .entry .e-mail{order:-1;margin-top:18px}
html.pwa-ios.pwa-app .entry .e-g{margin:14px 0 0!important}
html.pwa-ios.pwa-app .entry .e-or,html.pwa-ios.pwa-app .entry.no-ios-g .e-g{display:none}
html.pwa-ios.pwa-app .not-ios-app{display:none}
.pwa-inst .qrrow{display:grid;grid-template-columns:132px minmax(0,1fr);gap:20px;align-items:center}
.pwa-inst .qr{display:block;width:132px;height:132px;border:1px solid var(--line);border-radius:14px;padding:8px;background:#fff}
.pwa-inst .qr svg{display:block;width:100%;height:100%}
.pwa-inst .lead2{font-size:15px;line-height:1.5;margin:0 0 10px}
.isteps{list-style:none;padding:0;margin:12px 0 4px;display:grid;gap:10px}
.isteps li{display:flex;align-items:center;gap:12px;font-size:14.5px;line-height:1.4;background:var(--bg);border-radius:12px;padding:10px 12px}
.isteps .ib{width:34px;height:34px;border-radius:10px;background:#fff;border:1px solid var(--line);color:#1D6FE0;display:inline-flex;align-items:center;justify-content:center;flex:none}
.isteps .nr{font-weight:700;color:var(--teal-d);min-width:14px}
.okline{display:flex;align-items:center;gap:10px;font-size:14.5px;margin:0;line-height:1.45}
.okline svg{flex:none}
.pwa-strip{display:none;align-items:center;gap:12px;background:#fff;border:1px solid var(--line);border-left:3px solid var(--teal);border-radius:14px;padding:10px 10px 10px 12px;margin:-4px 0 16px;box-shadow:var(--shadow)}
html.pwa-phone.pwa-web .pwa-strip{display:flex}
html.on-telefon .pwa-strip,html.pwa-strip-off .pwa-strip{display:none!important}
.pwa-strip .ico{width:34px;height:34px;border-radius:10px;background:var(--teal-soft);color:var(--teal-d);display:inline-flex;align-items:center;justify-content:center;flex:none}
.pwa-strip .t{flex:1;min-width:0;font-size:13.5px;line-height:1.35;color:var(--muted)}.pwa-strip .t b{display:block;font-size:14.5px;color:var(--ink)}
.pwa-strip .btn.sm{width:auto;padding:8px 12px;flex:none;display:inline-flex}
.pwa-strip button.x{background:transparent;border:0;padding:4px;color:var(--muted);flex:none;display:inline-flex;cursor:pointer}
.phones{list-style:none;margin:0;padding:0}
.phones li{display:grid;grid-template-columns:34px minmax(0,1fr) auto;gap:10px;align-items:center;padding:10px 0;border-top:1px solid #EEF2F1;font-size:14px;line-height:1.4}
.phones li:first-child{border-top:0;padding-top:2px}
.phones .pico{width:34px;height:34px;border-radius:10px;background:var(--bg);color:var(--ink);display:inline-flex;align-items:center;justify-content:center}
.phones .when{color:var(--muted);font-size:12.5px}.phones .nm{font-weight:600}.phones .em{font-size:13px;color:var(--ink)}
.phones form{margin:0}.phones button.sm{padding:7px 11px;font-size:13.5px}
.phones .tag{margin-left:6px;font-size:11.5px;padding:2px 8px}
.pwa-dlg{position:fixed;inset:0;z-index:20;background:rgba(14,30,36,.42);display:flex;align-items:flex-end;justify-content:center;padding:16px}
.pwa-dlg[hidden]{display:none}
.pwa-dlg .box{background:#fff;border-radius:20px;max-width:440px;width:100%;padding:22px 20px 18px;box-shadow:0 20px 60px -20px rgba(0,0,0,.4)}
.pwa-dlg p.q{margin:0 0 6px;font-size:16px;line-height:1.5;font-weight:500}
.pwa-dlg .btns{display:grid;gap:8px;margin-top:16px}.pwa-dlg .btns button{width:100%;padding:12px 16px;font-weight:600}
button.danger{background:#B91C1C!important;border-color:#B91C1C!important;color:#fff!important}
@media (min-width:721px){.pwa-dlg{align-items:center}}
@media (max-width:720px){.pwa-inst .qrrow{grid-template-columns:1fr}.phones li{grid-template-columns:34px minmax(0,1fr)}.phones li form{grid-column:2;justify-self:start}}
.phones.access .nm{overflow-wrap:anywhere}
html.pwa-app .top{padding-top:env(safe-area-inset-top)}
.pu{display:none}
html:not(.js-pwa) .pu-pc,html.push-pc .pu-pc,html.push-tab .pu-tab,html.push-iostab .pu-iostab,html.push-old .pu-old,
html.push-none .pu-none,html.push-denied .pu-denied,html.push-off .pu-off,html.push-lost .pu-lost,html.push-on .pu-on{display:block}
.pwa-push .pbtns{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 16px}.pwa-push .pbtns form{margin:0}
.pwa-push h4.lh{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;margin:0 0 8px}
.nset{margin:6px 0 0}.nset .grp{border:1px solid var(--line);border-radius:12px;padding:4px 12px 8px;margin:0 0 10px}
.nset .grp .gh{font-size:11.5px;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;font-weight:700;margin:8px 0 2px}
.nset label.chk{display:flex;gap:10px;align-items:flex-start;margin:8px 0 0;font-size:14px;line-height:1.35;font-weight:500}
.nset label.chk input{accent-color:var(--teal);width:18px;height:18px;margin:1px 0 0;flex:none}
.nset .when{display:block;font-size:12.5px;color:var(--muted);font-weight:400}
"""

PWA_T = {
    "inst_title": "DentPilot pe telefon",
    "inst_sub": "contul clinicii ca aplicație",
    "inst_text": "Pictogramă pe ecran, fără browser, și notificări despre plăți, termenul licenței și calculatoare noi. "
                 "Fără Google Play și fără App Store.",
    "inst_pc": "<b>DentPilot pe telefon:</b> deschideți cloud.dentpilot.md/cont pe telefon și apăsați "
               "„Instalează pe telefon”. Sau scanați codul cu camera telefonului.",
    "inst_android_btn": "Instalează pe telefon",
    "inst_android_hint": "Din meniul browserului (cele trei puncte) alegeți „Instalați aplicația” sau "
                         "„Adăugați pe ecranul de pornire”.",
    "inst_android_done": "Gata: DentPilot este pe ecranul telefonului. Deschideți-l de acolo.",
    "inst_ios": "<b>Pe iPhone, în Safari:</b>",
    "inst_ios_steps": ("Apăsați „Mai multe” (cele trei puncte), apoi „Partajați”. Dacă vedeți direct „Partajați”, "
                       "apăsați-l pe el.",
                       "Alegeți „Adăugați la ecranul principal” (mai jos în listă).",
                       "Dacă apare „Deschideți ca aplicație web”, lăsați-l pornit și apăsați „Adăugați”.",
                       "Deschideți DentPilot de pe ecranul principal și intrați în cont."),
    "inst_ios_other": "Pe iPhone aplicația se pune din Safari: deschideți cloud.dentpilot.md/cont în Safari și "
                      "urmați pașii.",
    "strip_text": "pictogramă pe ecran și notificări",
    "strip_btn": "Instalează",
    "strip_steps": "Pașii",
    "phones_title": "Telefoane conectate",
    "phones_sub": "unde acest cont este deschis ca aplicație",
    "phones_here": "acest telefon",
    "phones_rez": "acces de pe telefon",
    "phones_row": "conectat la {} · ultima deschidere {}",
    "phones_off": "Deconectează",
    "phones_empty": "Niciun telefon conectat. Puneți DentPilot pe telefon — mai sus.",
    "rez_empty": "Niciun telefon al echipei. Se leagă din program: Setări › Acces de pe telefon.",
    "rez_dlg": "Opriți telefonul „{}”? Se oprește imediat; programul schimbă cheile când are legătură.",
    "phones_foot": f"Pe telefon contul rămâne deschis {pwa.APP_DAYS} de zile de la ultima deschidere; apoi cere din "
                   f"nou intrarea. Ați pierdut telefonul? Deconectați-l de aici.",
    "dlg_other": "Deconectați telefonul „{}”? Contul se închide pe el, iar notificările nu mai vin acolo.",
    "dlg_own": "Deconectați acest telefon? Contul se închide aici, iar notificările nu mai vin. Pentru a reveni — "
               "intrați din nou.",
    "dlg_no": "Renunță",
    "off_app": ("Nu aveți conexiune la internet. Verificați conexiunea și încercați din nou.",
                "Нет подключения к интернету. Проверьте связь и попробуйте ещё раз."),
    "off_app_btn": ("Încearcă din nou", "Повторить"),
    "off_title": "Fără internet",
    "off_text": "Contul clinicii se deschide doar cu internet: nota de plată și termenul licenței trebuie să fie la zi. "
                "Verificați conexiunea și încercați din nou.",
    "off_btn": "Încearcă din nou",
    "off_small": "Notificările vin și când aplicația este închisă.",
    "notif_title": "Notificări pe acest telefon",
    "notif_text": "Notificările vin pe ecranul telefonului, și cu aplicația închisă. Textul se vede și pe ecranul "
                  "blocat, de aceea conține doar clinica, evenimentul și o dată sau un număr — fără date ale "
                  "pacienților și fără sume. E-mailurile către clinică pleacă în continuare.",
    "notif_each": "Notificările le alege fiecare persoană pe telefonul ei: cine are acces la contul clinicii își "
                  "pornește singur notificările.",
    "notif_na": "Notificările nu sunt disponibile deocamdată.",
    "access_title": "Cine are acces la cont",
    "access_sub": "adresele de e-mail care pot intra în contul clinicii",
    "access_row": "{} · din {}",
    "access_how": {"google": "Google", "email": "cod pe e-mail"},
    "access_foot": "Oricine are acces poate scoate pe altcineva, în afară de sine și de e-mailul clinicii. Cine citește "
                   "e-mailul clinicii poate intra din nou — dacă e nevoie, schimbați parola e-mailului.",
    "access_btn": "Scoate",
    "access_me": "dvs.",
    "access_mailbox": "e-mailul clinicii",
    "access_dlg": "Scoateți {} din contul clinicii? Nu va mai putea intra, iar telefoanele ei se deconectează. "
                  "Trimitem un e-mail clinicii și acestei adrese.",
    "access_done": "{} a fost scoasă din contul clinicii.",
    "notif_pc": "Notificările vin pe telefon: puneți DentPilot pe telefon (codul de mai sus) și porniți-le acolo.",
    "notif_tab": "Notificările vin din aplicația de pe ecranul telefonului. Puneți întâi DentPilot pe ecran (mai sus) "
                 "și deschideți-l de acolo.",
    "notif_iostab": "Pe iPhone notificările vin doar din aplicația de pe ecranul principal. Puneți întâi DentPilot pe "
                    "ecranul principal (pașii de mai sus) și deschideți-l de acolo.",
    "notif_old": "Notificările pe iPhone cer iOS 16.4 sau mai nou. Actualizați telefonul: Configurări › General › "
                 "Actualizare software.",
    "notif_none": "Acest browser nu primește notificări. Pe Android folosiți Chrome; pe iPhone — aplicația de pe "
                  "ecranul principal.",
    "notif_denied_android": "Notificările sunt blocate în setările telefonului. Porniți-le: Setări › Aplicații › "
                            "DentPilot › Notificări, apoi reveniți aici.",
    "notif_denied_ios": "Notificările sunt blocate în setările telefonului. Porniți-le: Configurări › Notificări › "
                        "DentPilot › Permiteți notificările.",
    "notif_btn": "Activează notificările",
    "notif_lost": "Notificările s-au oprit pe acest telefon.",
    "notif_again": "Activează din nou",
    "notif_on": "Notificările sunt pornite pe acest telefon.",
    "notif_test": "Trimite o notificare de probă",
    "notif_stop": "Oprește pe acest telefon",
    "notif_list": "Ce primiți pe acest telefon",
    "notif_foot": "Alegerile sunt doar pentru acest telefon.",
    "notif_save": "Salvează",
    "phones_push": ("notificări oprite", "notificări pornite"),
    "pc_only": "DentPilot se instalează pe calculatorul clinicii — deschideți contul pe calculator.",
}

_QR = None


def _qr() -> str:
    """Код QR адреса кабинета — разметкой в странице, без своего адреса: файл из репозитория, данных клиники нет."""
    global _QR
    if _QR is None:
        _QR = (pwa.ASSETS / "qr-cont.svg").read_text(encoding="utf-8")
    return _QR


def _pwa_install() -> str:
    """Карточка «DentPilot pe telefon»: ПК — код QR, Android — кнопка браузера (или его меню), после установки —
    «Gata», iPhone — шаги Safari. В окне приложения карточки нет."""
    pc = (f"<div class='only o-desktop'><div class='qrrow'><span class='qr' role='img' aria-label='cloud.dentpilot.md/cont'>"
          f"{_qr()}</span><div><p class='lead2'>{PWA_T['inst_pc']}</p>"
          f"<p class='muted' style='margin:0'>{PWA_T['inst_text']}</p></div></div></div>")
    android = (f"<div class='only o-android'><p class='lead2'>{PWA_T['inst_text']}</p>"
               f"<div class='not-inst'><p class='bip' style='margin:12px 0 0'><a class='btn' href='#telefon' "
               f"data-pwa-install>{_ic('download')} {PWA_T['inst_android_btn']}</a></p>"
               f"<p class='muted' style='margin:10px 0 0'>{PWA_T['inst_android_hint']}</p></div>"
               f"<p class='okline is-inst'>{_CHECK}<span>{PWA_T['inst_android_done']}</span></p></div>")
    icons = ("dots", "addsq", "toggle", "phone")
    steps = "".join(f"<li><span class='ib'>{_ic(i, 20)}</span><span class='nr'>{n}</span><span>{t}</span></li>"
                    for n, (i, t) in enumerate(zip(icons, PWA_T["inst_ios_steps"]), 1))
    ios = (f"<div class='only o-ios'><p class='lead2'>{PWA_T['inst_text']}</p>"
           f"<div class='ios-safari'><p class='lead2' style='margin:12px 0 0'>{PWA_T['inst_ios']}</p>"
           f"<ol class='isteps'>{steps}</ol></div>"
           f"<p class='only o-ios-other warnbox' style='margin:12px 0 0'>{PWA_T['inst_ios_other']}</p></div>")
    return (f"<div class='card pwa-inst not-app'>{_chead('phone', PWA_T['inst_title'], PWA_T['inst_sub'])}"
            f"{pc}{android}{ios}</div>")


def _pwa_strip() -> str:
    """Полоса над вкладками — только на телефоне во вкладке браузера; ведёт во вкладку «Telefon» (на Android
    кнопка сразу открывает окно установки, если браузер его дал). Закрытую телефон помнит."""
    return (f"<div class='pwa-strip'><span class='ico'>{_ic('phone')}</span><span class='t'>"
            f"<b>{PWA_T['inst_title']}</b>{PWA_T['strip_text']}</span>"
            f"<a class='btn sm' href='#telefon' data-pwa-install><span class='oi-android'>{PWA_T['strip_btn']}</span>"
            f"<span class='oi-ios'>{PWA_T['strip_steps']}</span></a>"
            f"<button class='x' type='button' aria-label='Închide' data-strip-close>{_ic('x', 18)}</button></div>")


def _rez_none(rows: list) -> str:
    if not phones.ON or any(p.get("rez") for p in rows):
        return ""
    return f"<p class='muted' style='margin:12px 0 0'>{PWA_T['rez_empty']}</p>"


def _pwa_phones(phones: list, q: str = "") -> str:
    """«Telefoane conectate»: телефоны всех входов клиники, с почтой входа. «acest telefon» — у своей строки (она
    бывает только в окне приложения на самом телефоне)."""
    rows = ""
    for p in phones:
        rez = p.get("rez")          # подключён кодом с компьютера: почты у него нет, а вход в кабинет он не держит
        tag = ((f"<span class='tag mute'>{PWA_T['phones_rez']}</span>" if rez else "")
               + (f"<span class='tag ok'>{PWA_T['phones_here']}</span>" if p["own"] else ""))
        ask = f" data-ask='{esc(PWA_T['rez_dlg'].format(p['label']))}'" if rez else ""
        mail = "" if rez else f"<div class='em'>{esc(p['email'])}</div>"
        rows += (f"<li><span class='pico'>{_ic('phone', 18)}</span><div><div class='nm'>{esc(p['label'])}{tag}</div>"
                 f"{mail}"
                 f"<div class='when'>{PWA_T['phones_row'].format(_ro(p['created_at']), _ro(p['seen_at']))} · "
                 f"{PWA_T['phones_push'][bool(p.get('push'))]}</div></div>"
                 f"<form method='post' action='/cont/telefon/{esc(p['key'])}/deconecteaza{q}' "
                 f"data-phone='{esc(p['label'])}'{' data-own' if p['own'] and not rez else ''}{ask}>"
                 f"<button class='sm'>{PWA_T['phones_off']}</button></form></li>")
    body = f"<ul class='phones'>{rows}</ul>" if rows else f"<p class='muted' style='margin:0'>{PWA_T['phones_empty']}</p>"
    return (f"<div class='card'>{_chead('phone', PWA_T['phones_title'], PWA_T['phones_sub'])}{body}{_rez_none(phones)}"
            f"<p class='note'>{PWA_T['phones_foot']}</p></div>")


_REZ_CSS = """
.rez-tile{display:none;align-items:center;gap:12px;min-height:60px;background:var(--teal-d);color:#fff;border-radius:14px;padding:10px 16px;margin:0 0 16px;text-decoration:none}
html.pwa-phone .rez-tile{display:flex}.rez-tile svg{flex:none}.rez-tile b{display:block;font-size:17px}.rez-tile span{font-size:14px;line-height:1.35}
html.pwa-ios .rez-tile.no-ios,html.pwa-ios .rez-in.no-ios{display:none}
.rez-in{border-top:1px solid var(--line);margin:18px 0 0;padding-top:8px}.rez-in a{display:inline-flex;align-items:center;min-height:44px}"""


_REZ_IN = {et.RO: ("Acces de pe telefon?", "Leagă telefonul cu codul din program"),
           et.RU: ("Доступ с телефона?", "Подключите телефон кодом из программы")}


def _rez_entry(lang: str) -> str:
    """Под входом в кабинет: телефону сотрудника кабинет не нужен, у него свой адрес."""
    if not phones.ON:
        return ""
    ask, link = _REZ_IN[lang]
    return f"<p class='rez-in{'' if phones.IOS_REZ else ' no-ios'}'>{ask} <a href='{esc(config.TEL_URL)}'>{link}</a></p>"


def _rez_tile() -> str:
    """Дверь к приложению сотрудника. Подключён ли этот телефон, кабинет не знает: у того адреса своё хранилище."""
    if not phones.ON:
        return ""
    return (f"<a class='rez-tile{'' if phones.IOS_REZ else ' no-ios'}' href='{esc(config.TEL_URL)}'>{_ic('phone', 24)}"
            "<span><b>Acces de pe telefon</b>programările și fișele pe telefonul echipei</span></a>")


def _cont_access(rows: list, me: str, q: str) -> str:
    """«Cine are acces la cont»: чья почта входит в кабинет клиники, как и с какого дня — по ней директор узнаёт, о ком
    уведомление «Acces la cont». «Scoate» — у каждой строки, кроме своей (выход — «Ieșire») и почты клиники
    (`account.kept`: через её ящик убранный вернулся бы кодом, кнопка обещала бы то, чего не делает) — у них бирка."""
    items = ""
    for r in rows:
        tags = ((f" <span class='tag ok'>{PWA_T['access_me']}</span>" if r["id"] == me else "")
                + (f" <span class='tag mute'>{PWA_T['access_mailbox']}</span>" if r["mailbox"] else ""))
        btn = "" if tags else (f"<form method='post' action='/cont/acces/{esc(r['id'])}/scoate{q}' "
                               f"data-acc='{esc(r['email'])}'><button class='sm'>{PWA_T['access_btn']}</button></form>")
        how = esc(PWA_T['access_how'].get(r['provider'], r['provider']))
        items += (f"<li><span class='pico'>{_ic('user', 18)}</span><div><div class='nm'>{esc(r['email'])}{tags}</div>"
                  f"<div class='when'>{PWA_T['access_row'].format(how, _ro(r['since']))}</div></div>{btn}</li>")
    return (f"<div class='card' data-k='acces'>{_chead('key', PWA_T['access_title'], PWA_T['access_sub'])}"
            f"<ul class='phones access'>{items}</ul><p class='note'>{PWA_T['access_foot']}</p></div>")


def _access_dialog() -> str:
    """Подтверждение «Scoate»: почту в вопрос ставит скрипт из `data-acc` формы."""
    return (f"<div class='pwa-dlg' id='dlg-acc' hidden data-q='{esc(PWA_T['access_dlg'])}'><div class='box' "
            f"role='dialog' aria-modal='true'><p class='q'></p><div class='btns'>"
            f"<button class='danger' type='button' data-dlg-yes>{PWA_T['access_btn']}</button>"
            f"<button type='button' data-dlg-close>{PWA_T['dlg_no']}</button></div></div></div>")


def _pwa_notif(p: dict, q: str) -> str:
    """«Notificări pe acest telefon». Сервер знает ключ VAPID и подписку этой сессии; разрешение телефона,
    подписку браузера и окно приложения знает только телефон — скрипт ставит класс `push-…` на <html>,
    CSS показывает один вариант. Галочки — только у включённых; группа и галочка SMS — если пакет предложен."""
    head = (f"{_chead('bell', PWA_T['notif_title'])}<p class='lead2'>{PWA_T['notif_text']}</p>"
            f"<p class='muted' style='margin:0 0 12px;font-size:13.5px'>{PWA_T['notif_each']}</p>")
    if not p["key"]:
        return f"<div class='card pwa-push'>{head}<div class='warnbox' style='margin:0'>{PWA_T['notif_na']}</div></div>"
    back = f"/cont{q}{'&' if q else '?'}msg="
    groups = ""
    for g in push.CHOICES:
        if (g.sms and not p["sms"]) or (g.app and not catalog.ON):
            continue
        rows = "".join(f"<label class='chk'><input type='checkbox' name='ev' value='{c.key}'"
                       f"{' checked' if c.key in p['events'] else ''}><input type='hidden' name='shown' value='{c.key}'>"
                       f"<span>{esc(c.label)}<span class='when'>{esc(c.hint)}</span></span></label>" for c in g.choices
                       if not c.sms or p["sms"])
        hint = (f"<span class='when' style='text-transform:none;letter-spacing:0;margin:2px 0 0'>{esc(g.hint)}</span>"
                if g.hint else "")
        groups += f"<div class='grp'><div class='gh'>{esc(g.title)}{hint}</div>{rows}</div>"
    t = p.get("test")
    failed = (f"<div class='warnbox' style='margin:0 0 12px'>{cont_text('push_fail')}</div>"
              if t is not None and not t["sent_at"] and t["tries"] >= push.TRIES else "")
    on = (f"<div class='pu pu-on'><p class='okline' style='margin:0 0 12px'>{_CHECK}<span>{PWA_T['notif_on']}</span></p>"
          f"{failed}<div class='pbtns'><form method='post' action='/cont/telefon/test{q}'>"
          f"<button>{PWA_T['notif_test']}</button></form>"
          f"<form method='post' action='/cont/telefon/push/sterge{q}' data-push-stop>"
          f"<button>{PWA_T['notif_stop']}</button></form></div>"
          f"<h4 class='lh'>{PWA_T['notif_list']}</h4>"
          f"<form class='nset' method='post' action='/cont/telefon/notificari{q}'>{groups}"
          f"<p class='muted' style='margin:4px 0 10px'>{PWA_T['notif_foot']}</p>"
          f"<button class='primary'>{PWA_T['notif_save']}</button></form></div>")
    box = "<div class='pu pu-{}'><div class='warnbox' style='margin:0'>{}</div></div>".format
    return (f"<div class='card pwa-push' id='dp-push' data-key='{esc(p['key'])}' data-on='{1 if p['on'] else 0}' "
            f"data-back='{esc(back)}'>{head}"
            f"<div class='pu pu-pc'><p class='muted' style='margin:0'>{PWA_T['notif_pc']}</p></div>"
            + box("tab", PWA_T["notif_tab"]) + box("iostab", PWA_T["notif_iostab"]) + box("old", PWA_T["notif_old"])
            + box("none", PWA_T["notif_none"])
            + box("denied", f"<span class='oi-android'>{PWA_T['notif_denied_android']}</span>"
                            f"<span class='oi-ios'>{PWA_T['notif_denied_ios']}</span>")
            + f"<div class='pu pu-off'><p style='margin:0'><button class='primary' type='button' data-push-on>"
              f"{_ic('bell')} {PWA_T['notif_btn']}</button></p></div>"
              f"<div class='pu pu-lost'><div class='warnbox' style='margin:0 0 12px'>{PWA_T['notif_lost']}</div>"
              f"<p style='margin:0'><button class='primary' type='button' data-push-on>{_ic('bell')} "
              f"{PWA_T['notif_again']}</button></p></div>{on}</div>")


def _pwa_dialog() -> str:
    """Подтверждение «Deconectează»: у своего и чужого телефона разные слова; текст ставит скрипт."""
    return (f"<div class='pwa-dlg' id='dlg-phone' hidden data-other='{esc(PWA_T['dlg_other'])}' "
            f"data-own='{esc(PWA_T['dlg_own'])}'><div class='box' role='dialog' aria-modal='true'>"
            f"<p class='q'></p><div class='btns'>"
            f"<button class='danger' type='button' data-dlg-yes>{PWA_T['phones_off']}</button>"
            f"<button type='button' data-dlg-close>{PWA_T['dlg_no']}</button></div></div></div>")


_OFF_JS = """(function(){if(!/^\\/app(\\/|$)/.test(location.pathname))return;var l='ro';
try{if(location.hash==='#ru'||localStorage.getItem('dp-lang')==='ru')l='ru'}catch(e){}
document.documentElement.lang=l;var s=document.querySelector('.top .sub'),f=document.querySelector('.foot'),
b=document.querySelector('.top .logo');if(s)s.hidden=true;if(f)f.hidden=true;if(b)b.href='%s';
[].forEach.call(document.querySelectorAll('[data-off]'),function(x){x.hidden=x.getAttribute('data-off')!==l})})()""" % pwa.DOORS


def offline_page() -> str:
    """«Fără internet» — её отдаёт `sw.js`, когда сети нет; единственная страница в кэше телефона."""
    inner = (f"<div class='card narrow' style='text-align:center;padding:34px 24px'>"
             f"<div style='width:64px;height:64px;border-radius:18px;background:var(--teal-soft);color:var(--teal-d);"
             f"display:inline-flex;align-items:center;justify-content:center;margin:0 auto 14px'>{_ic('wifi-off', 30)}</div>"
             f"<h2 style='margin:0 0 8px;font-size:22px;letter-spacing:-.02em'>{PWA_T['off_title']}</h2>"
             f"<p style='margin:0 0 18px;font-size:15px;line-height:1.55'>{PWA_T['off_text']}</p>"
             f"<p style='margin:0'><button class='primary' onclick='location.reload()'>{PWA_T['off_btn']}</button></p>"
             f"<p class='muted' style='margin:14px 0 0;font-size:13px'>{PWA_T['off_small']}</p></div>")
    if not catalog.ON:
        return _cont_shell(PWA_T["off_title"], inner, plain=True)
    # страница в кэше одна на кабинет и страницы пациента: чьи слова показать, видно только по адресу
    own = "".join(f"<div class='card narrow' lang='{lang}' data-off='{lang}' hidden style='text-align:center;padding:34px 24px'>"
                  f"<div style='color:var(--teal-d);margin:0 0 14px'>{_ic('wifi-off', 40)}</div>"
                  f"<p style='margin:0 0 18px;font-size:16px;line-height:1.55'>{esc(text)}</p><p style='margin:0'>"
                  f"<button class='primary' onclick='location.reload()'>{esc(btn)}</button></p></div>"
                  for lang, text, btn in zip(("ro", "ru"), PWA_T["off_app"], PWA_T["off_app_btn"], strict=True))
    return _cont_shell(PWA_T["off_title"], f"<div data-off='cont'>{inner}</div>{own}<script>{_OFF_JS}</script>", plain=True)


def _cpick(cab: list, cur: str, now: datetime) -> str:
    """Клиники кабинета под заголовком: чипы с состоянием (открытая — бирюзой) и «Adaugă clinică»;
    на телефоне вместо чипов — список `<select>` (переход — страницей, вкладка остаётся меткой)."""
    chips, opts = ["<span class='k'>Clinicile contului:</span>"], []
    for x in cab:
        c, sub, issue = x["c"], x["sub"], x["issue"]
        if issue is None:
            cls, word = ("bad", "închisă") if c["declined_at"] else ("mute", "în lucru")
        else:
            st = license.state(_ts(sub["valid_until"]) if sub else None, sub["grace_days"] if sub else 0, now)
            cls, word = STATE_RO.get(st, ("mute", st))
            if st == "active" and issue["reason"] == pay.ADVANCE:
                cls, word = ADVANCE_TAG
        on = c["id"] == cur
        chips.append(f"<a class='{'on' if on else ''}' href='/cont?c={esc(c['id'])}'>{esc(c['name'])} "
                     f"<span class='tag {cls}'>{esc(word)}</span></a>")
        opts.append(f"<option value='/cont?c={esc(c['id'])}'{' selected' if on else ''}>{esc(c['name'])} · {esc(word)}</option>")
    chips.append(f"<a class='add' href='/cont/clinica-noua?c={esc(cur)}'>{_ic('plus', 15)} Adaugă clinică</a>")
    opts.append(f"<option value='/cont/clinica-noua?c={esc(cur)}'>+ Adaugă clinică</option>")
    return (f"<div class='cpick'>{''.join(chips)}</div>"
            f"<div class='cpick-sel'><label>Clinica</label><select class='gsel' onchange='location.href=this.value'>"
            f"{''.join(opts)}</select></div>")


# ---------- кабинет: сводка над вкладками, SMS за месяц, итоги ответов по ссылке ----------

LUNI = ("ianuarie", "februarie", "martie", "aprilie", "mai", "iunie", "iulie", "august", "septembrie",
        "octombrie", "noiembrie", "decembrie")
# вид SMS (sms.KINDS) → строка таблицы «SMS în …», в порядке показа; `booked` программа сейчас не шлёт
SMS_KIND_RO = (("day_before", "Cu o zi înainte"), ("same_day", "În ziua vizitei"), ("booked", "Programare nouă"),
               ("recall", "Rechemări"), ("offer", "Loc liber"), ("changed", "Programare mutată"), ("test", "Test"))
LINKS_RO = {
    "title": "Răspunsuri prin link și locuri libere",
    "yes": "Au confirmat prin link că vin",
    "no": "Au anunțat prin link că nu vin",
    "no_sub": "locul s-a aflat din timp",
    "offer": "SMS despre locuri libere",
    "moved": "Programări mutate pe un loc liber",
    "foot": "Doar numere: serverul nu știe cine a răspuns. Cine a venit la vizită — în programul clinicii.",
}

_STATS_CSS = """
.sumar{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:0 0 16px}
.sumar .it{background:#fff;border:1px solid var(--line);border-radius:14px;padding:11px 13px;text-decoration:none;color:var(--ink);
display:flex;flex-direction:column;gap:3px;min-width:0;box-shadow:var(--shadow)}
.sumar .l{font-size:12.5px;color:var(--muted);display:flex;align-items:center;gap:6px;font-weight:600}
.sumar .l i{width:8px;height:8px;border-radius:50%;background:#9AA8AE;flex:none}
.sumar .ok .l i{background:var(--teal)}.sumar .warn .l i{background:#D97706}.sumar .bad .l i{background:#B91C1C}
.sumar .v{font-size:14.5px;font-weight:600;line-height:1.3}.sumar .v u{color:var(--teal-d);text-underline-offset:2px}
.sumar .v .tag{font-size:11.5px;padding:1px 7px;margin-left:2px}
.sumar .warn{border-color:#F5D08A;background:#FFF9EC}.sumar .bad{border-color:#F4B4B4;background:#FEF3F3}
@media (max-width:720px){.sumar{grid-template-columns:1fr;gap:0;background:#fff;border:1px solid var(--line);border-radius:14px;
overflow:hidden}.sumar .it{flex-direction:row;justify-content:space-between;align-items:baseline;gap:10px;border:0;border-radius:0;
box-shadow:none;padding:10px 14px}.sumar .it+.it{border-top:1px solid #EEF2F1}.sumar .l{font-size:13px;flex:none}
.sumar .v{font-size:14px;text-align:right}}
.luna{display:flex;gap:6px;margin:12px 0 0;flex-wrap:wrap}.luna a{padding:5px 12px;border-radius:999px;border:1px solid var(--line);
color:var(--muted);text-decoration:none;font-size:13.5px}
table.smsm{width:100%;border-collapse:collapse;font-size:14px}
.smsm th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);text-align:right;padding:6px 0 6px 8px;font-weight:600}
.smsm th:first-child,.smsm td:first-child{text-align:left;padding-left:0}
.smsm td{text-align:right;padding:9px 0 9px 8px;border-top:1px solid #EEF2F1;font-variant-numeric:tabular-nums;vertical-align:top}
.smsm .when{font-size:12.5px;color:var(--muted);font-weight:400;line-height:1.35}
.smsm td.nl{color:#B45309;font-weight:600}.smsm tr.tot td{font-weight:700}
@media (max-width:520px){.smsm th{font-size:10px;letter-spacing:0;white-space:nowrap;padding-left:6px}.smsm td{padding-left:6px}.smsm{font-size:13.5px}}
.linkm{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.linkm .r{display:flex;gap:12px;align-items:flex-start;background:var(--bg);border-radius:14px;padding:12px 14px}
.linkm .r b{font-size:30px;line-height:1;color:var(--teal-d);letter-spacing:-.02em;min-width:42px}
.linkm .t{font-weight:600;font-size:14.5px;line-height:1.3}.linkm .when{font-size:13px;color:var(--muted);line-height:1.4;margin-top:3px}
@media (max-width:720px){.linkm{grid-template-columns:1fr}}
"""


def _ro_n(n: int, one: str, many: str) -> str:
    """«1 notă», «2 note», «20 de note»: от двадцати румынский ставит «de» (то же правило, что mail.zile)."""
    if n == 1:
        return f"1 {one}"
    return f"{n} de {many}" if n >= 20 and (n % 100 == 0 or n % 100 >= 20) else f"{n} {many}"


def month_ro(first) -> str:
    return f"{LUNI[first.month - 1]} {first.year}"


def _cont_summary(c, sub, issue, st: str, now: datetime, devices: list, latest: str, due: bool, group: bool,
                  sms_notes: int) -> str:
    """Полоса над вкладками — лицензия, нота, компьютеры: те же данные, что во вкладках, видна на любой из них.
    Плитка ноты — то, что считает счётчик вкладки «Abonament și plăți» (`due`), плюс ноты SMS; заявление на имя
    SMS — действие, а не нота, оно остаётся счётчиком вкладки SMS. Молчащий компьютер и старая версия в число на
    значке не входят: выброшенный компьютер держал бы его вечно."""
    from . import fleet
    if _revoked(c):
        lic = ("bad", "retrasă · scrieți-ne")
    elif issue is None:
        lic = ("bad", "închisă") if c["declined_at"] else ("mute", "cererea este în lucru")
    else:
        d, g = _ro(issue["valid_until"]), _ro(issue["grace_until"])
        if st == "active" and issue["reason"] == pay.ADVANCE:
            lic = ("warn", f"{ADVANCE_TAG[1]} până la {d}")
        elif st == "active":
            lic = ("ok", f"{'perioada de probă' if (sub['plan'] if sub else 'trial') == 'trial' else 'activă'} până la {d}")
        elif st == "grace":
            lic = ("warn", f"expirată · lucru complet până la {g}")
        elif st == "readonly":
            lic = ("bad", f"regim de citire din {g}")
        else:
            lic = STATE_RO["none"]
    more = f" și {_ro_n(sms_notes, 'notă', 'note')} SMS" if sms_notes else ""
    if due:
        note = ("warn", f"{'în nota comună' if group else 'de achitat'}{more}", "#plati")
    elif sms_notes:
        note = ("warn", f"de achitat: {_ro_n(sms_notes, 'notă', 'note')} SMS", "#sms")
    else:
        note = ("ok", "nimic de achitat", "#plati")
    seen = [(_ts(d["last_seen_at"]), d) for d in devices if d["last_seen_at"]]
    old = False
    if not seen:
        pcs = ("mute", "niciun calculator încă")
    else:
        last = max(t for t, _ in seen)
        idle = (now - last).days
        if idle >= fleet.CLINIC_SILENT_DAYS:
            pcs = ("warn", f"niciun calculator de {mail.zile(idle)}")
        else:
            # «versiune veche» — у живого компьютера (выходил за fleet.ACTIVE_DAYS), как бирка в карточке
            live = [d for t, d in seen if (now - t).days <= fleet.ACTIVE_DAYS]
            ld, td = sms.local(last).date(), sms.local(now).date()
            when = "azi" if ld == td else ("ieri" if (td - ld).days == 1 else ld.strftime("%d.%m.%Y"))
            old = bool(latest) and any(d["version"] and fleet.behind(d["version"], latest) for d in live)
            pcs = ("ok", f"{_ro_n(len(live), 'calculator', 'calculatoare')} · ultima verificare {when}")

    def tile(key: str, label: str, href: str, cls: str, value: str, tail: str = "") -> str:
        return (f"<a class='it {cls}' href='{href}' data-s='{key}'><span class='l'><i></i>{label}</span>"
                f"<span class='v'>{esc(value)}{tail}</span></a>")
    return (f"<div class='sumar' data-k='sumar'>"
            + tile("lic", "Licența", "#licenta", *lic)
            + tile("nota", "Nota de plată", note[2], note[0], note[1], " · <u>Vezi nota</u>" if note[0] == "warn" else "")
            + tile("pc", "Calculatoare", "#licenta", *pcs, " <span class='tag warn'>versiune veche</span>" if old else "")
            + "</div>")


def _cont_ask_phone(c) -> str:
    """Клиника без телефона: одна строка над вкладками со ссылкой на реквизиты; записали номер — строки нет."""
    if (c["phone"] or "").strip() or c["declined_at"] or _revoked(c):
        return ""
    return ("<p class='muted' data-k='fara-telefon' style='margin:0 0 14px'>Nu avem numărul de telefon al clinicii. "
            "Cu el vă ajutăm mai repede la instalarea programului. <a href='#clinica'>Adăugați telefonul</a></p>")


def _luna_nav(m: dict, cid: str, multi: bool) -> str:
    """«Luna trecută ›» — на прошлый месяц; на прошлом месяце — ещё раньше и «Luna curentă ›»."""
    base = f"/cont?c={esc(cid)}&" if multi else "/cont?"
    first = m["first"]
    prev = (first - timedelta(days=1)).replace(day=1)
    if m["month"] == m["current"]:
        links = f"<a href='{base}luna={prev:%Y-%m}#sms'>Luna trecută ›</a>"
    else:
        links = (f"<a href='{base}luna={prev:%Y-%m}#sms'>‹ {month_ro(prev)}</a>"
                 f"<a href='{base.rstrip('?&')}#sms'>Luna curentă ›</a>")
    return f"<p class='luna'>{links}</p>"


def _cont_sms_month(m: dict, nav: str, basic: bool = False) -> str:
    """SMS выбранной клиники за календарный месяц по Кишинёву (smsreport.clinic_month), по видам: строка вида —
    только с отправленными; не принятые оператором — строкой под таблицей, только если были. Basic SMS не шлёт:
    пустой месяц ему не показывается, месяцы с SMS (до перехода на Basic) — видны."""
    if basic and not m["rows"] and not m["dropped"]:
        return ""
    head = _chead("message", f"SMS în {month_ro(m['first'])}", "câte SMS a trimis programul clinicii, pe tipuri")
    d, one = m["dropped"], m["dropped"] == 1
    dropped = (f"<p class='note'>{d} SMS {'nu a plecat: operatorul nu l-a' if one else 'nu au plecat: operatorul nu le-a'} "
               f"primit (de exemplu, numărul nu este un mobil din Moldova). Nu {'s-a' if one else 's-au'} scăzut din "
               f"sold.</p>") if d > 0 else ""
    if not m["rows"]:
        body = f"<p style='margin:0 0 6px'>În {LUNI[m['first'].month - 1]} programul nu a trimis SMS.</p>"
        return f"<div class='card' data-k='smsluna'>{head}{body}{dropped}{nav}</div>"
    words = dict(SMS_KIND_RO)
    order = [k for k, _ in SMS_KIND_RO] + sorted(k for k, _ in m["rows"] if k not in words)
    rows = dict(m["rows"])

    def tr(word: str, x: dict, cls: str = "") -> str:
        return (f"<tr{cls}><td>{word}</td><td>{x['sent']}</td><td>{x['delivered']}</td>"
                f"<td{' class=nl' if x['lost'] else ''}>{x['lost']}</td><td>{x['pending']}</td></tr>")
    body = "".join(tr(f"<b>{esc(words.get(k, k))}</b>" + (" <span class='when'>(Premium)</span>" if k == "offer" else ""),
                      rows[k]) for k in order if k in rows)
    body += tr("Total", m["total"], " class='tot'")
    return (f"<div class='card' data-k='smsluna'>{head}<table class='smsm'><thead><tr><th>Tip</th><th>Trimise</th>"
            f"<th>Livrate</th><th>Nelivrate</th><th>În curs</th></tr></thead><tbody>{body}</tbody></table>"
            f"<p class='note'>Din sold s-au scăzut {max(0, m['spent'])} SMS. Un SMS lung se numără ca 2–3.</p>"
            f"{dropped}{nav}</div>")


def _cont_links(stats: dict, nav: str) -> str:
    """Premium: что облако знает честно — ответы по ссылке, SMS о местах, перенесённые на место записи; только
    числа. «Vin» ≠ пришёл, «mutată» ≠ пришёл: кто пришёл, знает программа. Отчёт клинике, не реклама Premium:
    без права ссылки карточка видна, только пока у месяца есть числа (прошлые месяцы после ухода с Premium)."""
    m, links = stats["sms"], stats["links"]
    offer = dict(m["rows"]).get("offer", {}).get("sent", 0)
    nums = ((LINKS_RO["yes"], links.get(("confirm", "yes"), 0), ""),
            (LINKS_RO["no"], links.get(("confirm", "no"), 0), LINKS_RO["no_sub"]),
            (LINKS_RO["offer"], offer, ""),
            (LINKS_RO["moved"], links.get(("offer", "moved"), 0), ""))
    if not stats["premium"] and not any(n for _, n, _ in nums):
        return ""
    body = "".join(f"<div class='r'><b>{n}</b><div><div class='t'>{t}</div>"
                   f"{('<div class=' + chr(39) + 'when' + chr(39) + '>' + w + '</div>') if w else ''}</div></div>"
                   for t, n, w in nums)
    return (f"<div class='card' data-k='linkuri'>{_chead('message', LINKS_RO['title'], month_ro(m['first']))}"
            f"<div class='linkm'>{body}</div><p class='note'>{LINKS_RO['foot']}</p>{nav}</div>")


# ---------- карточка клиники в приложении для пациентов (catalog.py) ----------
# стили и скрипт едут внутри самой карточки: пока раздел закрыт (catalog.ON), страницы кабинета прежние до байта
CARD_LABELS = {"name": "Numele afișat", "city": "Orașul", "sector": "Sectorul sau zona", "addr_ro": "Adresa",
               "addr_ru": "Adresa în rusă", "way": "Cum ajung: etaj, intrare, parcare",
               "phone": "Telefonul pentru pacienți", "langs": "Limbi", "hours": "Program", "dirs": "Direcții"}
_CARD_CSS = """
.kf-g{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:28px;align-items:start}
.kf .tg{display:flex;align-items:center;gap:14px;padding:14px 16px;border-radius:14px;background:var(--teal-soft);border:1px solid #C9E8E1;margin:0;color:var(--ink);cursor:pointer}
.kf .tg .t{flex:1;font-size:15px;font-weight:700}.kf .tg .st{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.kf .tg .tag{background:#fff;border:1px solid #C9E8E1}
.kf .tg input{appearance:none;-webkit-appearance:none;flex:none;width:46px;height:26px;border-radius:13px;border:0;padding:0;background:#AEBBB7;position:relative;cursor:pointer;transition:background .15s}
.kf .tg input:after{content:'';position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.25);transition:left .15s}
.kf .tg input:checked{background:var(--teal)}.kf .tg input:checked:after{left:23px}
.kf .tg input:focus-visible{outline:2px solid var(--teal-d);outline-offset:2px}
.kf .terms{border:0;margin:8px 0 0;padding:0}.kf .terms[hidden]{display:none}.kf .say{margin:10px 0 0;font-size:14px;color:var(--muted)}.kf .say.bad{color:#B91C1C}
.kf .fr{display:grid;grid-template-columns:1fr 1fr;gap:0 16px;margin-top:6px}.kf .full{grid-column:1/-1}
.kf .fr input,.kf .fr select{margin-top:5px}.kf .cks input,.kf .dirs input,.kf .wkg input{accent-color:var(--teal)}
.kf h3{font-size:14px;margin:20px 0 8px}
.kf .cks{display:flex;flex-wrap:wrap;gap:4px 18px}.kf .cks label.chk{margin:4px 0}.kf .cks label.chk input{margin-top:3px}
.kf .dirs{display:grid;grid-template-columns:repeat(3,1fr);gap:0 14px}.kf .dirs label.chk{margin:5px 0}
.kf .wkg{display:grid;grid-template-columns:96px minmax(0,1fr) minmax(0,1fr) 84px;gap:6px 10px;align-items:center;font-size:14px}
.kf .wkg input[type=time]{padding:7px 10px;font-size:14px;min-width:0}.kf .wkg label.chk{margin:0;font-size:13.5px;color:var(--muted);align-items:center}
.kf .wkg label.chk input{margin:0}.kf .wkg .shut input[type=time]{opacity:.45}.kf .wkg .day{display:contents}
.kf .pz{margin-top:14px;padding:13px 14px;border:1px solid var(--line);border-radius:12px}.kf .pz[hidden],.kf .pz [hidden],.kf .pzm[hidden]{display:none}
.kf .pz .r{display:flex;align-items:center;gap:8px;font-size:14px}.kf .pz b{margin-right:auto}
.kf .pz input[type=time]{width:104px;min-width:0;padding:7px 10px;font-size:14px;margin:0}
.kf .pz .d{display:flex;flex-wrap:wrap;gap:6px;margin-top:11px}.kf .pz .d label{position:relative;margin:0;cursor:pointer}
.kf .pz .d input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:inherit}
.kf .pz .d span{display:flex;align-items:center;justify-content:center;min-width:42px;height:38px;border:1px solid var(--line);border-radius:10px;font-size:14px;font-weight:600;color:var(--muted);background:#fff}
.kf .pz .d :checked+span{background:var(--teal-soft);border-color:var(--teal);color:var(--teal-d)}.kf .pz .d :focus-visible+span{outline:2px solid var(--teal-d);outline-offset:2px}
.kf .pz .d :disabled+span{background:#fff;border-color:var(--line);color:var(--muted);opacity:.45;text-decoration:line-through;cursor:default}
.kf .lk{border:0;background:none;padding:6px 0;margin:6px 0 0;font:inherit;font-size:14px;font-weight:600;color:var(--teal-d);text-decoration:underline;cursor:pointer;min-height:0;box-shadow:none}.kf .lk:hover{background:none;color:var(--teal-d)}
.kpv h3{font-size:14px;margin:0 0 10px}
.kpv .ph{border:9px solid #17191C;border-radius:38px;background:#F4F6F7;height:680px;overflow:auto;padding:14px 12px 22px;color:#16202A;font-size:14.5px;line-height:1.4;scrollbar-width:none}
.kpv .ph::-webkit-scrollbar{display:none}
.kpv .c{background:#fff;border:1px solid #DFE4E6;border-radius:18px;padding:15px;margin:0 0 11px;overflow-wrap:anywhere}
.kpv .c h4{display:flex;align-items:center;gap:8px;margin:0 0 8px;font-size:14.5px;font-weight:650;color:#4F5B66}.kpv .c h4 svg{color:var(--teal-d)}
.kpv .h{text-align:center;padding:20px 14px 15px}
.kpv .av{width:58px;height:58px;border-radius:17px;background:var(--teal-soft);color:var(--teal-d);font-size:20px;font-weight:800;display:flex;align-items:center;justify-content:center;margin:0 auto 10px}
.kpv .nm{font-size:20.5px;font-weight:750;letter-spacing:-.02em;line-height:1.2}.kpv .sm{color:#4F5B66;font-size:14px}
.kpv .pd{display:inline-block;margin-top:9px;padding:3px 11px;border-radius:999px;background:var(--teal-soft);color:var(--teal-d);font-size:12.5px;font-weight:700}
.kpv .op{margin-top:8px;font-weight:600;color:var(--teal-d)}.kpv .op.off{color:#6B7780}
.kpv .op:before{content:'';display:inline-block;width:8px;height:8px;border-radius:50%;background:currentColor;margin-right:6px;vertical-align:1px}
.kpv .b2{display:grid;grid-template-columns:1fr 1fr;gap:9px;margin-top:12px}
.kpv .b{display:flex;align-items:center;justify-content:center;gap:7px;min-height:42px;border:2px solid var(--teal-d);border-radius:13px;color:var(--teal-d);font-weight:650;font-size:14.5px;text-decoration:none;text-align:center;line-height:1.2;padding:4px 6px}
.kpv .b svg{flex:none}.kpv .big{font-size:16px;font-weight:650}
.kpv .wk div{display:flex;justify-content:space-between;padding:4px 0}.kpv .wk .td{font-weight:700;color:var(--teal-d)}
.kpv .tg2{display:flex;flex-wrap:wrap;gap:6px}.kpv .tg2 span{border:1px solid #DFE4E6;border-radius:999px;padding:3px 10px;font-size:13px}
.kpv .ft{text-align:center;color:#6B7780;font-size:12.5px;margin:12px 6px 0}.kpv [hidden]{display:none}
@media (max-width:900px){.kf-g{grid-template-columns:minmax(0,1fr)}.kpv{max-width:360px;margin:0 auto;width:100%}}
@media (max-width:560px){.kf .fr{grid-template-columns:1fr}.kf .dirs{grid-template-columns:1fr 1fr}.kf .wkg{grid-template-columns:74px minmax(0,1fr) minmax(0,1fr) 74px;gap:6px}.kf .wkg input[type=time]{padding:9px 6px;font-size:14px;text-align:center}.kf .wkg input::-webkit-calendar-picker-indicator,.kf .pz input::-webkit-calendar-picker-indicator{display:none}
.kf .pz .r{flex-wrap:wrap}.kf .pz b{width:100%}.kf .pz input[type=time]{flex:1;width:auto;text-align:center}.kf .pz .d{gap:5px}.kf .pz .d label{flex:1}.kf .pz .d span{min-width:0;height:44px}.kf .lk{min-height:44px}.kpv .b{font-size:13.5px;gap:5px;white-space:nowrap}}
"""
CERERI_FROM = "2.34.2"      # с какой версии программа забирает заявки
# предпросмотр рисует один скрипт — и сохранённое, и набираемое; значения полей кладутся только textContent
_CARD_JS = """(function(){var f=document.querySelector('form.kf'),p=document.querySelector('.kpv');if(!f||!p)return;
var T=JSON.parse(p.getAttribute('data-t')),E=f.elements,A=[].slice;
function el(k){return p.querySelector('[data-k="'+k+'"]')}
function val(n){return E[n].value.replace(/\\s+/g,' ').trim()}
function put(k,s){var e=el(k);e.textContent=s;e.hidden=!s}
function sec(k,on){p.querySelector('[data-s="'+k+'"]').hidden=!on}
function all(n){return A.call(f.querySelectorAll('[name="'+n+'"]'))}
function on(n){return all(n).filter(function(x){return x.checked}).map(function(x){return x.parentNode.textContent.trim()})}
function clock(){var o={};new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Chisinau',weekday:'short',hour:'2-digit',minute:'2-digit',hourCycle:'h23'})
.formatToParts(new Date()).forEach(function(x){o[x.type]=x.value});
return{d:['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].indexOf(o.weekday),t:o.hour+':'+o.minute}}
function week(){var a=all('opens'),b=all('closes'),s=all('shut');return a.map(function(x,i){var y=b[i],off=s[i].checked;
x.closest('.day').classList.toggle('shut',off);
y.setCustomValidity(!off&&(x.value||y.value)&&!(x.value&&y.value&&x.value<y.value)?T.hours:'');
return off||!x.value||!y.value?null:[x.value,y.value]})}
var P=A.call(f.querySelectorAll('.pz')),more=f.querySelector('.pzm');
function zi(b){return A.call(b.querySelectorAll('[type=checkbox]'))}function ore(b){return A.call(b.querySelectorAll('[type=time]'))}
function inside(d,a,b){return d&&d[0]<a&&b<d[1]}
function pauses(h){var w=h.slice();P.forEach(function(b){zi(b).forEach(function(x,i){
x.disabled=!h[i]||P.some(function(o){return o!==b&&zi(o)[i].checked})})});
P.forEach(function(b){var t=ore(b),x=t[0].value,y=t[1].value,ok=x&&y&&x<y,set=zi(b).map(function(e){return e.checked&&!e.disabled}),any=set.some(Boolean);
var out=ok?set.findIndex(function(s,i){return s&&!inside(h[i],x,y)}):-1;
t[1].setCustomValidity((x||y||any)&&!ok?T.pause:ok&&!any?T.pdays:out>=0?T.pout[out]:'');
b.querySelector('.pzx').hidden=!(x||y||any);
if(ok)set.forEach(function(s,i){if(s&&inside(h[i],x,y))w[i]=[h[i][0],x,y,h[i][1]]})});
more.hidden=P.every(function(b){return!b.hidden});return w}
function bits(d){var o=[];for(var i=0;d&&i<d.length;i+=2)o.push([d[i],d[i+1]]);return o}
function draw(){var name=val('name'),w=name.split(' ').filter(function(x){return/^[\\p{L}\\d]/u.test(x)});
put('av',w.length>1?(Array.from(w[0])[0]+Array.from(w[w.length-1])[0]).toUpperCase():Array.from(name).slice(0,2).join('').toUpperCase());
put('nm',name);put('place',[val('sector'),val('city')].filter(Boolean).join(', '));
var ad=val('addr_ro'),ph=val('phone'),n=ph.replace(/\\D/g,'').length;
E.phone.setCustomValidity(ph&&(n<8||n>15)?T.phone:'');
put('addr',ad?[ad,val('city')].filter(Boolean).join(', '):'');put('way',val('way'));put('phone',ph);
sec('addr',ad);sec('phone',ph);el('go').hidden=!ad;el('call').hidden=!ph;el('b2').hidden=!ad&&!ph;
var m=el('map');m.hidden=!m.getAttribute('href')||ad!==E.addr_ro.defaultValue||E.city.value!==m.getAttribute('data-city');
var l=on('langs'),d=on('dirs');put('langs',l.join(' \\u00b7 '));sec('langs',l.length);sec('dirs',d.length);
var box=el('dirs');box.textContent='';d.forEach(function(x){var s=document.createElement('span');s.textContent=x;box.appendChild(s)});
var h=pauses(week()),known=h.some(Boolean),c=clock(),q=h[c.d],open=bits(q).filter(function(b){return b[0]<=c.t&&c.t<b[1]})[0],say='',from='';sec('hours',known);
if(open)say=T.open.replace('{ora}',open[1]);
else if(known)for(var j=0;j<8&&!from;j++){var i=(c.d+j)%7,r=bits(h[i]).filter(function(b){return j||c.t<b[0]})[0];if(r){from=r[0];
say=(!j&&c.t>=h[i][0]?T.inpause:T.shut).replace('{zi}',j?j===1?T.tomorrow:T.days[i]:T.today).replace('{ora}',from)}}
el('cere').hidden=!E.cereri.checked;el('sun').hidden=E.cereri.checked;
put('op',say);el('op').classList.toggle('off',!open);
el('callt').textContent=from?T.callat.replace('{ora}',from):T.call;
A.call(el('week').children).forEach(function(x,i){x.classList.toggle('td',i===c.d);
x.children[0].textContent=T.cap[i]+(i===c.d?' \\u00b7 '+T.today:'');x.children[1].textContent=h[i]?bits(h[i]).map(function(b){return b.join('\\u2013')}).join(', '):T.closed});
if(E.terms){E.terms.required=E.shown.checked;f.querySelector('.terms').hidden=!E.shown.checked}}
// дни нового перерыва отмечаются сами: все открытые, в чьи часы он входит; стёртые часы их отпускают
P.forEach(function(b){b.addEventListener('input',function(e){if(e.target.type!=='time')return;
var t=ore(b),x=t[0].value,y=t[1].value,h=week(),d=zi(b);
if(!x&&!y)d.forEach(function(k){k.checked=false});
else if(x&&y&&x<y&&!d.some(function(k){return k.checked}))d.forEach(function(k,i){k.checked=!k.disabled&&inside(h[i],x,y)})});
b.querySelector('.pzx').addEventListener('click',function(){ore(b).forEach(function(k){k.value=''});zi(b).forEach(function(k){k.checked=false});
if(b!==P[0])b.hidden=true;draw();(b.hidden?more:ore(b)[0]).focus()})});
more.addEventListener('click',function(){var b=P.filter(function(o){return o.hidden})[0];b.hidden=false;draw();ore(b)[0].focus()});
f.addEventListener('input',draw);f.addEventListener('change',draw);
f.addEventListener('reset',function(){setTimeout(function(){P.forEach(function(b){b.hidden=b.hasAttribute('data-gol')});draw()})});draw()})();"""


def _card_say(v: dict, st: str) -> tuple[str, str]:
    """(метки у переключателя, строки под ним): что с карточкой сейчас. Отозванной и архивной — ничего."""
    crd, why = v["card"], v["why"]
    if why in ("archived", "revoked"):
        return "", ""
    tags, say = [], []
    if crd is not None and crd["review"] in (catalog.BACK, catalog.OFF):
        what = "Fișa nu a fost aprobată" if crd["review"] == catalog.BACK else "Fișa a fost scoasă de la afișare"
        say.append(("bad", f"{what}: {esc(crd['review_reason'].rstrip('. '))}. Corectați și salvați — o verificăm din nou."))
    elif v["waits"]:
        tags.append("așteaptă verificarea DentPilot")
        say.append(("", "Verificăm fișa o singură dată, înainte de prima afișare. Până atunci pacienții nu o văd."))
    elif crd is not None and crd["review"] == catalog.OK:
        if not why:
            tags.append(f"vizibilă din {_ro(v['since'])}")
        tags.append("verificată de DentPilot")
        if crd["shown"] and why == "license" and st == "readonly":
            say.append(("", "Fișa este ascunsă: programul este în regim de citire. Reapare singură după plata "
                            "abonamentului."))
    if crd is not None and crd["shown"] and not v["complete"]:
        say.append(("bad", CONT_MSG[catalog.MISSING]))
    if why == "trial":
        say.append(("", "În perioada de probă pregătiți fișa. Pacienții o văd după plata abonamentului."))
    return ("".join(f"<span class='tag ok'>{t}</span>" for t in tags),
            "".join(f"<p class='say {cls}'>{t}</p>" for cls, t in say))


def _cereri_toggle(v: dict) -> str:
    """«Primiți cereri de programare» и строка о том, почему кнопки на карточке пока нет."""
    note, cls = "", " bad" if v["on"] else ""
    if v["on"] and (v["common"] or v["own"]):
        note = "Cererile sunt oprite temporar de DentPilot. Pacienții văd telefonul clinicii."
    elif not v["key"]:
        note = (f"Pacienții văd butonul după ce programul clinicii se actualizează la versiunea {CERERI_FROM} și se "
                "conectează la internet.")
    return (f"<label class='tg' style='margin-top:12px'><span class='t'>Primiți cereri de programare</span>"
            f"<input type='checkbox' role='switch' name='cereri' value='1'{' checked' if v['on'] else ''}></label>"
            f"<input type='hidden' name='cereri_seen' value='1'>"
            + (f"<p class='say{cls}'>{note}</p>" if note else
               "<p class='say'>Butonul „Cere o programare” apare pe fișă. Cererile vin criptate în program, la „Cereri”.</p>"))


def _pauses(pauses: list) -> str:
    """Перерыв вводят один раз и отмечают дни; разные перерывы — своими строками, запасные скрыты до кнопки."""
    kept: dict = {}
    for i, p in enumerate(pauses):
        if p:
            kept.setdefault(tuple(p), set()).add(i)
    rows, out = list(kept.items()), ""
    # семь строк: больше разных перерывов, чем дней, не бывает
    for n in range(7):
        (a, b), days = rows[n] if n < len(rows) else (("", ""), set())
        times = "<span>–</span>".join(f"<input type='time' name='{k}' value='{v}' aria-label='{w}'>" for k, v, w in (
            ("pauza_de", a, "Pauză de la"), ("pauza_la", b, "Pauză până la")))
        picks = "".join(f"<label><input type='checkbox' name='pauza_zi' value='{n}:{i}' aria-label='{d}'"
                        f"{' checked' if i in days else ''}><span>{d[:2].capitalize()}</span></label>"
                        for i, d in enumerate(catalog.DAYS))
        out += (f"<div class='pz' role='group' aria-label='Pauză'{' hidden data-gol' if n and n >= len(rows) else ''}>"
                f"<div class='r'><b>{'Altă pauză' if n else 'Pauză de masă (opțional)'}</b>{times}</div>"
                f"<div class='d'>{picks}</div><button type='button' class='lk pzx' hidden>Șterge pauza</button></div>")
    return out + "<button type='button' class='lk pzm' hidden>+ Altă pauză, pentru alte zile</button>"


def _cont_card(c, v: dict, st: str, q: str) -> str:
    """Вкладка «Clinica»: карточка клиники для пациентов — поля, состояние и предпросмотр телефона."""
    crd = v["card"] or {"name": c["name"][:catalog.NAME_MAX], "city": "", "sector": "", "way": "", "phone": "",
                        "addr_ro": "", "addr_ru": "", "langs": [], "dirs": [], "hours": [[]] * 7, "pauza": [[]] * 7, "shown": 0}
    # часы не указаны вовсе — «închis» не стоит ни у одного дня
    known = any(crd["hours"])
    tags, say = _card_say(v, st)

    def field(name: str, cap: int, extra: str = "", note: str = "", cls: str = "") -> str:
        return (f"<div{cls}><label>{CARD_LABELS[name]}{note}<input name='{name}' value='{esc(crd[name])}' "
                f"maxlength='{cap}'{extra}></label></div>")

    def checks(name: str, words: dict) -> str:
        return "".join(f"<label class='chk'><input type='checkbox' name='{name}' value='{k}'"
                       f"{' checked' if k in crd[name] else ''}><span>{t}</span></label>" for k, t in words.items())

    cities = "".join(f"<option{' selected' if x == crd['city'] else ''}>{x}</option>" for x in catalog.CITIES)
    days = "".join(
        f"<div class='day'><span>{d.capitalize()}</span>"
        + "".join(f"<input type='time' name='{n}' value='{h[i] if h else ''}' aria-label='{d.capitalize()}'>"
                  for i, n in enumerate(("opens", "closes")))
        + f"<label class='chk'><input type='checkbox' name='shut' value='{at}'{' checked' if known and not h else ''}>"
          f"<span>închis</span></label></div>"
        for at, (d, h) in enumerate(zip(catalog.DAYS, crd["hours"])))
    form = (f"<form class='kf' method='post' action='/cont/fisa{q}'>"
            f"<label class='tg'><span class='t'>Afișează clinica în aplicație<span class='st'>{tags}</span></span>"
            f"<input type='checkbox' role='switch' name='shown' value='1'{' checked' if crd['shown'] else ''}></label>{say}{_terms_box() if v['terms'] else ''}"
            f"{_cereri_toggle(v['cereri'])}"
            f"<div class='fr'>{field('name', catalog.NAME_MAX, cls=' class=full')}"
            f"<div><label>{CARD_LABELS['city']}<select name='city'><option value=''></option>{cities}</select></label></div>"
            f"{field('sector', catalog.SECTOR_MAX)}{field('addr_ro', catalog.ADDR_MAX)}"
            f"{field('addr_ru', catalog.ADDR_MAX, note=' (opțional)')}"
            f"<div class='full'><label>{CARD_LABELS['way']}<input name='way' value='{esc(crd['way'])}' "
            f"maxlength='{catalog.WAY_MAX}'></label></div>"
            f"{field('phone', catalog.PHONE_MAX, extra=PHONE_ATTRS)}"
            f"<div><span class='lbl' style='margin:10px 0 5px'>{CARD_LABELS['langs']}</span>"
            f"<div class='cks'>{checks('langs', catalog.LANGS)}</div></div></div>"
            f"<h3>{CARD_LABELS['hours']}</h3><div class='wkg'>{days}</div>{_pauses(crd['pauza'])}"
            f"<h3>{CARD_LABELS['dirs']}</h3><div class='dirs'>{checks('dirs', catalog.DIRS)}</div>"
            f"<div class='warnbox'>Datele de aici sunt publice, iar clinica răspunde de exactitatea lor. Nu scrieți nimic "
            f"despre pacienți. Fără abonament activ, fișa se ascunde singură.</div>"
            f"<p class='btns'><button class='primary'>Salvează</button><button type='reset'>Renunță</button></p></form>")
    return (f"<div class='card'><style>{_CARD_CSS}</style>"
            f"{_chead('search', 'Clinica în aplicația DentPilot', 'pacienții vă găsesc printre clinicile partenere din aplicație')}"
            f"<div class='kf-g'>{form}{_card_preview(crd)}</div><script>{_CARD_JS}</script></div>")


_QR_CSS = """
.qk{display:grid;grid-template-columns:195px minmax(0,1fr) 270px;gap:28px;align-items:start}
.qk .im{border:1px solid var(--line);border-radius:14px;padding:4px;background:#fff}.qk .im img{display:block;width:185px;height:185px;image-rendering:pixelated}
.qk .lbl{display:block;margin:0 0 6px;font-size:13.5px;font-weight:600}.qk fieldset{border:0;margin:0 0 16px;padding:0;min-width:0}
.qk .btns{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 18px}.qk .btns button{display:inline-flex;align-items:center;justify-content:center;gap:10px;border-radius:10px;padding:12px 18px;font-size:15px;font-weight:600}.qk .warnbox{margin:0 0 16px}
.qk .btns .png{background:#fff;color:var(--ink);border:1px solid #D8E2DF}.qk .btns .png:hover{background:var(--teal-soft);color:var(--teal-d);border-color:var(--teal)}
.qk:has([value=card]:checked) .sheet.sheet.sheet{display:none}.qk .perks li{font-size:14px;margin:0 0 8px}
.qk .seg label:has(input:focus-visible){outline:2px solid var(--teal-d);outline-offset:1px}
.qn{border:1px solid var(--line);border-radius:14px;padding:16px}.qn h3{font-size:15px;margin:0}.qn .s{color:var(--muted);font-size:13px;margin:2px 0 12px}
.qn .big{display:flex;gap:10px}.qn .big div{flex:1;border:1px solid var(--line);border-radius:12px;padding:10px 12px;font-size:13.5px;color:var(--muted)}
.qn .big b{display:block;font-size:26px;line-height:1.2;color:var(--teal-d)}.qn table{width:100%;margin:12px 0 0;font-size:14px}
.qn th:not(:first-child),.qn td:not(:first-child){text-align:right}.qn .note{margin:12px 0 0;font-size:13px;color:var(--muted)}
@media (max-width:1080px){.qk{grid-template-columns:195px minmax(0,1fr)}.qn{grid-column:1/-1}}
@media (max-width:640px){.qk{grid-template-columns:minmax(0,1fr)}.qk .im{width:195px;margin:0 auto}.qk .btns button{width:100%}}
"""


def _qr_stats(qr: dict) -> str:
    """Сканы за текущий месяц и прошлые; заявки — если клиника их принимает или уже получала."""
    asks = qr["takes"] or any(r[2] for r in qr["stats"])
    scans, cereri = next((r[1:] for r in qr["stats"] if r[0] == qr["month"]), (0, 0))
    past = [r for r in qr["stats"] if r[0] < qr["month"]]
    name = lambda ym: month_ro(datetime.strptime(ym, "%Y-%m"))  # noqa: E731
    table = "" if not past else (
        f"<table><tr><th>Luna</th><th>Scanări</th>{'<th>Cereri</th>' if asks else ''}</tr>"
        + "".join(f"<tr><td>{name(m)}</td><td>{s}</td>{f'<td>{n}</td>' if asks else ''}</tr>" for m, s, n in past)
        + "</table>")
    return (f"<div class='qn'><h3>Cât lucrează codul</h3><p class='s'>{name(qr['month'])}, până azi</p>"
            f"<div class='big'><div><b>{scans}</b>scanări</div>"
            f"{f'<div><b>{cereri}</b>cereri după scanare</div>' if asks else ''}</div>{table}"
            f"<p class='note'>Numărăm doar scanările și cererile. Nu identificăm cine a scanat.</p></div>")


def _cont_qr(c, v: dict, qr: dict, st: str, multi: bool) -> str:
    """Вкладка «Clinica»: код клиники — наклейка, PNG, советы и счёт сканов; скрытой карточке — причина вместо файлов."""
    if v["why"] in ("archived", "revoked"):
        return ""
    sub = "duce la fișa clinicii: " + ("cerere de programare, " if qr["takes"] else "") + "telefon, adresă"
    head = (f"<div class='card'><style>{_QR_CSS}</style>{_chead('qr', 'QR-ul clinicii', sub)}"
            f"<p class='muted' style='margin:0 0 16px'>Codul rămâne același, chiar dacă schimbați numele sau adresa.</p>")
    if v["why"]:
        say = _card_say(v, st)[1] or "<p class='say'>Codul se descarcă după ce fișa devine vizibilă.</p>"
        return f"{head}<div class='kf'>{say}</div></div>"

    def seg(name: str, title: str, items: tuple, cls: str = "") -> str:
        return (f"<fieldset{cls}><legend class='lbl'>{title}</legend><div class='seg'>"
                + "".join(f"<label><input type='radio' name='{name}' value='{k}'{'' if at else ' checked'}> {t}</label>"
                          for at, (k, t) in enumerate(items)) + "</div></fieldset>")
    cid = f"<input type='hidden' name='c' value='{esc(c['id'])}'>" if multi else ""
    form = (f"<form method='get' action='/cont/qr.pdf'>{cid}"
            + seg("f", "Format", (("a6", "A6 · recepție"), ("a5", "A5 · ușă, vitrină"), ("card", "Carte de vizită")))
            + seg("limba", "Limba", (("ro", "Română"), ("ru", "Русский")), " class='sheet'")
            + ("" if qr["takes"] else "<div class='warnbox sheet'>Autocolantul se descarcă fără rândul „Cereți o programare”: "
                                      "clinica nu primește cereri acum.</div>")
            + f"<p class='btns'><button class='primary sheet'>{_ic('download')} Descarcă PDF</button>"
              f"<button class='png' formaction='/cont/qr.png'>{_ic('download')} Doar codul QR (PNG)</button></p></form>")
    tips = _perks(["Recepție: A6 într-un suport — pacientul scanează cât așteaptă.",
                   "Ușă sau vitrină: A5 la nivelul ochilor, lipit din interior, cu fața spre stradă.",
                   "Cărți de vizită: același cod, de cel puțin 2 cm."]).removesuffix("</ul>")
    tips += f"<li class='no'>{_ic('x', 18)}<span>Nu puneți codul pe fișa 043/e și nici pe acordul informat.</span></li></ul>"
    src = "/cont/qr.png" + (f"?c={esc(c['id'])}" if multi else "")
    return (f"{head}<div class='qk'><div class='im'><img src='{src}' width='1184' height='1184' alt='QR-ul clinicii'></div>"
            f"<div>{form}{tips}</div>{_qr_stats(qr)}</div></div>")


PHONE_ATTRS = " type='tel' inputmode='tel' pattern='[+]?[0-9 \\(\\)\\-]+'"


def _card_preview(crd: dict) -> str:
    """Телефон пациента: пустые места, их заполняет _CARD_JS из полей формы. Ссылка карты — только у сохранённого адреса."""
    words = {"open": "Deschis acum · până la {ora}", "shut": "Închis acum · se deschide {zi} la {ora}",
             "call": "Sună", "callat": "Sună de la {ora}", "today": "azi", "tomorrow": "mâine", "closed": "închis",
             "days": catalog.DAYS, "cap": [d.capitalize() for d in catalog.DAYS],
             "phone": CONT_MSG[catalog.BAD_PHONE], "hours": CONT_MSG[catalog.BAD_HOURS],
             "inpause": "Închis acum · pauză până la {ora}", "pause": CONT_MSG[catalog.BAD_PAUSE], "pdays": CONT_MSG[catalog.PAUSE_DAYS],
             "pout": [CONT_MSG[f"{catalog.PAUSE_OUT}{i}"] for i in range(7)]}
    href = f" href='{esc(catalog.map_url(crd))}'" if crd["addr_ro"] else ""

    def sec(key: str, icon: str, title: str, inner: str) -> str:
        return f"<div class='c' data-s='{key}'><h4>{_ic(icon)}{title}</h4>{inner}</div>"

    edited = f" · {_ro(crd['edited_at'])}" if "edited_at" in crd else ""
    return (f"<div class='kpv' data-t='{esc(json.dumps(words, ensure_ascii=False))}'><h3>Așa o văd pacienții</h3><div class='ph' tabindex='0'>"
            f"<div class='c h'><div class='av' data-k='av'></div><div class='nm' data-k='nm'></div>"
            f"<div class='sm' data-k='place'></div><span class='pd'>Partener DentPilot</span><div class='op' data-k='op'></div>"
            f"<p class='sm' style='margin:12px 0 0' data-k='sun'>Pentru programare, sunați la clinică.</p>"
            f"<div data-k='cere' hidden><span class='b' style='margin-top:12px;background:var(--teal-d);color:#fff'>"
            f"{_ic('message')}Cere o programare</span><p class='sm' style='margin:8px 0 0'>Clinica vă sună și stabilește ora.</p></div>"
            f"<div class='b2' data-k='b2'><span class='b' data-k='call'>{_ic('call')}<span data-k='callt'></span></span>"
            f"<span class='b' data-k='go'>{_ic('pin')}Cum ajung</span></div></div>"
            + sec("addr", "pin", "Adresa", f"<div class='big' data-k='addr'></div><div class='sm' data-k='way'></div>"
                  f"<a class='b' style='margin-top:11px' data-k='map' data-city='{esc(crd['city'])}' target='_blank' "
                  f"rel='noopener noreferrer'{href}>{_ic('map')}Deschide în Google Maps</a>")
            + sec("hours", "clock", "Program", "<div class='wk' data-k='week'>" + "<div><span></span><span></span></div>" * 7
                  + "</div>")
            + sec("dirs", "list", "Direcții", "<div class='tg2' data-k='dirs'></div>")
            + sec("langs", "globe", "Limbi", "<div data-k='langs'></div>")
            + sec("phone", "call", "Telefon", "<div class='big' data-k='phone'></div>")
            + f"<p class='ft'>Datele sunt completate și actualizate de clinică{edited}</p></div></div>")


def cont_page(acc, c, sub, issue, payments: list, release, msg: str = "", devices: list = (),
              smsinfo: dict | None = None, cab: list = (), group=None, scoped: bool = False,
              branch: bool = False, docs: list = (), docs_mine: list = (), docs_fragment: str = "",
              tab: str = "", modele_sms: bool = False, smsshop: dict | None = None,
              phone: dict | None = None, access: list = (), stats: dict | None = None, gone: str = "",
              crd: dict | None = None, qr: dict | None = None, copie: dict | None = None, opt: dict | None = None) -> str:
    """Дашборд клиники в кабинете по вкладкам; что видит вход кнопкой программы (`scoped`) — cloud-entry.md."""
    now = datetime.now(timezone.utc)
    st = license.state(_ts(sub["valid_until"]) if sub else None, sub["grace_days"] if sub else 0, now)
    site = config.SITE_URL.rstrip("/")
    lic = _lic_parts(c, sub, issue, st, now)
    ver = f" {esc(release.version)}" if release else ""
    setup = f"DentPilot-Setup{('-' + esc(release.version)) if release else ''}.exe"
    payments = list(payments)
    cab = list(cab)
    multi = len(cab) > 1
    q = f"?c={esc(c['id'])}" if multi else ""
    pending = any(p["status"] == "pending" and p["clinic_id"] == c["id"] and (p["kind"] or "license") == "license"
                  for p in payments)
    # действие по оплате на панели программы — те же условия, что у формы ноты ниже
    if _revoked(c):
        act = ""                        # лицензия отозвана: оплатой её не вернуть (revoke.py)
    elif group is not None:
        act = "" if scoped else "<a class='btn ghost' href='/cont/nota-comuna'>Vezi nota comună</a>"
    elif pending:
        act = "<a class='btn ghost' href='#plati'>Vezi nota de plată</a>"
    elif len(c["idno"] or "") == 13 and issue is not None:
        act = f"<a class='btn ghost' href='#plati'>{_subscribe_label(sub)}</a>"
    else:
        act = ""
    # клиника кабинета уже на сервере: программа на любом её компьютере активируется кодом на
    # e-mail (заявка с теми же данными — «повтор», routes_program._trial_program), а не «сама»
    how = (f"<p class='muted' style='margin:14px 0 0'>La prima pornire programul cere datele clinicii și "
           f"codul pe care îl trimitem pe e-mailul clinicii — așa se activează pe orice calculator al ei. "
           f"Înainte de instalare citiți <a href='{esc(site)}/descarca.html'>ce cere Legea 195</a>.</p>")
    code_btn = ""
    if multi:
        # клиник несколько: код из письма привязывает к главной (её находит заявка) —
        # компьютер ЭТОЙ клиники активируется кодом из кабинета
        how = (f"<p class='muted' style='margin:14px 0 0'>Pe un calculator nou al acestei clinici: la prima pornire "
               f"programul cere datele clinicii, apoi un cod — introduceți codul din acest cont («Cod de activare», "
               f"în panoul Programul). Codul de 6 cifre din e-mail leagă calculatorul de prima clinică a contului, "
               f"{esc(cab[0]['c']['name'])}. Înainte de instalare citiți "
               f"<a href='{esc(site)}/descarca.html'>ce cere Legea 195</a>.</p>")
        code_btn = (f"<form class='side-code' method='post' action='/cont/cod{q}'>"
                    f"<button>Cod de activare pentru un calculator</button></form>")
    elif branch:
        how = (f"<p class='muted' style='margin:14px 0 0'>Pe un calculator nou al acestei clinici: la prima pornire "
               f"programul cere datele clinicii, apoi un cod — introduceți codul din acest cont («Cod de activare», "
               f"în panoul Programul). Codul de 6 cifre din e-mail leagă calculatorul de prima clinică a contului. "
               f"Înainte de instalare citiți <a href='{esc(site)}/descarca.html'>ce cere Legea 195</a>.</p>")
        code_btn = ("<form class='side-code' method='post' action='/cont/cod'>"
                    "<button>Cod de activare pentru un calculator</button></form>")
    hero = (f"<div class='card hero'><div class='main'><p class='eyebrow'>Licența</p>"
            f"<p class='lic'>{lic['text']}</p>{lic['bar']}"
            f"{('<p class=' + chr(39) + 'muted' + chr(39) + ' style=' + chr(39) + 'margin:14px 0 0' + chr(39) + '>' + lic['check'] + '</p>') if lic['check'] else ''}"
            f"{how}</div><div class='side'><p class='eyebrow'>Programul</p>"
            f"<div class='big'>DentPilot{ver}</div>"
            # установщик — для Windows: на телефоне вместо него строка, код компьютера остаётся (его читают с
            # телефона и вводят на компьютере)
            f"<p class='small no-phone'>Instalator semnat digital — arhivă zip cu {setup}.</p>"
            f"<p class='small no-phone'>{SMARTSCREEN_NOTE}</p>"
            f"<p class='small o-phone'>{PWA_T['pc_only']}</p>"
            f"<div class='actions'><a class='btn no-phone' href='/descarca'>{_ic('download')} Descarcă DentPilot{ver}</a>{code_btn}{act}</div>"
            f"</div></div>")
    devs = (f"<div class='card'>{_chead('monitor', 'Calculatoare cu DentPilot', 'versiunea programului și ultima verificare a licenței')}"
            f"{_cont_devices(list(devices), release.version if release else '')}</div>")
    if scoped:
        who = ("<p style='margin:0 0 6px'>Ați intrat din <b>programul DentPilot al acestei clinici</b>, fără cod.</p>"
               "<p class='muted' style='margin:0 0 14px'>Vedeți doar această clinică. Celelalte clinici ale contului, "
               "nota comună și adăugarea unei clinici — după <a href='/cont/login'>intrarea cu Google sau cu codul pe "
               "e-mail</a>.</p>")
    elif acc["provider"] == "google":
        who = (f"<p style='margin:0 0 6px'>Autentificat cu Google: <b>{esc(acc['email'])}</b>"
               f"{(' (' + esc(acc['name']) + ')') if acc['name'] else ''}.</p>"
               f"<p class='muted' style='margin:0 0 14px'>De la Google avem doar e-mailul, numele și identificatorul "
               f"contului — <a href='{esc(site)}/privacy.html'>Politica de confidențialitate</a>, § 5.</p>")
    else:
        who = (f"<p style='margin:0 0 6px'>Autentificat prin e-mail: <b>{esc(acc['email'])}</b>.</p>"
               f"<p class='muted' style='margin:0 0 14px'>Intrarea se face cu un cod trimis pe acest e-mail; parolă "
               f"nu există — <a href='{esc(site)}/privacy.html'>Politica de confidențialitate</a>, § 5.</p>")
    acct = (f"<div class='card'>{_chead('user', 'Contul')}{who}"
            f"<form method='post' action='/cont/iesire' style='margin-top:auto'><button>Ieșire</button></form></div>")
    # одна клиника: «Adaugă clinică» — карточкой «Filiale» во вкладке Clinica (у кабинета с несколькими —
    # список «Clinicile mele» там же, кнопка в нём и в чипах под заголовком)
    branches = "" if multi or scoped or _revoked(c) else (
        f"<div class='card'>{_chead('building', 'Filiale', 'fiecare sediu — o clinică în acest cont')}"
        f"<div class='addline' style='border-top:0;margin-top:0;padding-top:0'><p><b>Clinica are și alte sedii?</b> "
        f"Adăugați fiecare filială ca o clinică nouă în acest cont: cu licența și abonamentul ei, aceeași intrare.</p>"
        f"<a class='btn second sm' href='/cont/clinica-noua'>{_ic('plus')} Adaugă clinică</a></div></div>")
    cur = tiers.current(sub)
    chip = (f"<span class='price'>perioada de probă · {tiers.NAME[cur]}</span>" if sub is None or sub["plan"] == "trial"
            else f"<span class='price'>{tiers.NAME[cur]} · {_mdl(tiers.price(sub, cur))} MDL / lună</span>")
    pays = (f"<div class='card'>{_chead('card', 'Abonament și plăți', 'abonamentul acestei clinici' if multi else 'un singur abonament pentru toată clinica', chip)}"
            f"{_CONT_REVOKED_PAY if _revoked(c) else _cont_payments(c, sub, payments, q, group, group_link=not scoped, sms_tab=smsshop is not None, opt=opt)}</div>"
            f"{_cont_copie(copie, tiers.current(sub), q, scoped, opt, maib.enabled()) if copie is not None else ''}")
    data = (f"<div class='card'>{_chead('building', DATA_CARD, 'apar în nota de plată și în licență')}"
            f"<form method='post' action='/cont/date{q}'><div class='grid'>"
            f"<div><label>Denumirea clinicii *</label><input name='name' value='{esc(c['name'])}' required maxlength='{trial.NAME_MAX}'></div>"
            f"<div><label>IDNO (13 cifre)</label><input name='idno' value='{esc(c['idno'])}' maxlength='13' inputmode='numeric'></div>"
            f"<div><label>Persoana de contact</label><input name='contact_name' value='{esc(c['contact_name'])}' maxlength='{trial.CONTACT_MAX}'></div>"
            f"<div><label>Telefon</label>{_phone_field(esc(c['phone']))}</div>"
            f"<div><label>Adresa</label><input name='address' value='{esc(c['address'])}' maxlength='200'></div>"
            f"<div><label>E-mail</label><div class='mono' style='padding:8px 0'>{esc(c['email'] or '—')}</div>"
            f"<span class='muted'>pentru schimbare scrieți-ne</span></div></div>"
            f"<p style='margin:16px 0 0'><button class='primary'>{DATA_SAVE}</button></p></form></div>")
    sms_card = _cont_sms(smsinfo.get("clinic") or c, smsinfo, q) if smsinfo is not None else ""
    # ожидающие ноты SMS — платятся во вкладке SMS: пакет этой клиники — в карточке пакетов, год
    # имени (нота хозяйки имени, у филиала — главной клиники) — в карточке имени
    name_note = smsinfo.get("name_note") if smsinfo is not None and not smsinfo.get("shared") else None
    sms_due = [p for p in payments if p["status"] == "pending" and p["clinic_id"] == c["id"]
               and (p["kind"] or "license") == "sms"]
    shop_card = _cont_sms_shop(c, smsshop, sms_due, q, maib.enabled()) if smsshop is not None else ""
    access_card = _cont_access(list(access), acc["id"], q) if access else ""
    month_cards = ""
    if stats is not None:
        nav = _luna_nav(stats["sms"], c["id"], multi)
        month_cards = _cont_sms_month(stats["sms"], nav, stats.get("basic", False)) + _cont_links(stats, nav)
    panes = {"licenta": hero + f"<div class='grid2'>{devs}{acct}</div>" + access_card, "plati": pays,
             "clinica": data + (_cont_card(c, crd, st, q) + _cont_qr(c, crd, qr, st, multi) if crd is not None else "") + (_clinics_card(cab, c["id"], now) if multi else "") + branches,
             "sms": shop_card + month_cards + sms_card,
             "documente": _cont_docs_body(c, list(docs), docs_mine, docs_fragment, q, modele_sms),
             "telefon": (_pwa_install() + _pwa_notif(phone["push"], q) + _pwa_phones(phone["phones"], q))
             if phone is not None else ""}
    # счётчик «ждёт вас» у вкладки: открытая нота (своя или общая); у SMS — ожидающие ноты SMS и имя,
    # запрошенное без загруженного заявления
    due = pending or group is not None or opt is not None and opt["nota"] is not None
    sms_notes = (len(sms_due) if smsshop is not None else 0) + (1 if name_note is not None else 0)
    counts = {"plati": 1 if due else 0,
              "sms": sms_notes
              + (1 if (smsinfo is not None and smsinfo["acc"] is not None and not smsinfo.get("shared")
                       and smsinfo["acc"]["sender_state"] == "requested" and not smsinfo.get("paper")) else 0)}
    tabs = [(k, i, t) for k, i, t in CONT_TABS if panes[k]]
    nav = "".join(f"<a href='#{k}' data-tab='{k}' role='tab'>{_ic(i, 17)}<span>{t}</span>{_n(counts.get(k, 0))}</a>"
                  for k, i, t in tabs)
    body = "".join(f"<section class='pane' data-pane='{k}'>{panes[k]}</section>" for k, _, _ in tabs)
    default = f" data-default='{tab}'" if tab in panes and panes[tab] else ""
    inner = (f"<div class='tabbed'{default}><nav class='ctabs' role='tablist'>{nav}</nav>{body}</div>"
             f"<script>{_TABS_JS}</script>")
    top = _cpick(cab, c["id"], now) if multi else ""
    summary = _cont_summary(c, sub, issue, st, now, list(devices), release.version if release else "", due=due,
                            group=group is not None, sms_notes=sms_notes) + _cont_ask_phone(c)
    eyebrow = f"Contul clinicii · {len(cab)} clinici" if multi else "Contul clinicii"
    said = PWA_T["access_done"].format(gone) if gone else ""
    if phone is None:
        return _cont_shell(c["name"], top + summary + inner, acc, msg, eyebrow=eyebrow, said=said)
    # число на значке приложения — то же «ждёт вас», что у вкладок
    attrs = f" data-app='{1 if phone['app'] else 0}' data-badge='{sum(counts.values())}'"
    dialogs = _pwa_dialog() + (_access_dialog() if access_card else "")
    return _cont_shell(c["name"], top + _pwa_strip() + summary + _rez_tile() + inner + dialogs, acc, msg, eyebrow=eyebrow,
                       attrs=attrs, said=said)


# ---------- кабинет: клиника в кабинет, код компьютера, общая нота ----------


ADD_PAY_DAYS = 14         # = jobs.INVOICE_DAYS: срок на оплату первой ноты клиники из кабинета (jobs сюда не импортируется)


def _add_tier_pick(tier: str, months: str) -> str:
    """Вариант и срок абонемента новой клиники кабинета — карточки и сегмент той же формы, что у
    ноты (tier_form), с итогом; цена — прайс варианта (у новой клиники подписки нет)."""
    sold = tiers.offered(None)
    if not sold:
        return ("<p class='empty'>Abonamentul nu se poate plăti acum online — scrieți-ne și adăugăm clinica "
                "noi.</p>")
    t = tiers.pick(None, tier)
    m = 12 if months == "12" else 1

    def seg(n: int, text: str, gift: str = "") -> str:
        return (f"<label><input type='radio' name='months' value='{n}'{' checked' if n == m else ''} required> {text}"
                f"{(' <span class=gift>' + gift + '</span>') if gift else ''}</label>")
    return (f"<span class='lbl'>Abonamentul clinicii noi</span>"
            f"<div class='tiers'>{''.join(_tier_card(None, x, x == t) for x in sold)}</div>"
            f"<span class='lbl'>Termen</span><div class='seg'>{seg(1, 'O lună')}"
            f"{seg(12, 'Un an (12 luni)', 'o lună gratuită')}</div>"
            f"<div class='total'><span class='t'><b>{esc(tiers.NAME[t])}</b> · {'un an (12 luni)' if m == 12 else 'o lună'}"
            f"</span><span class='s'>{_mdl(pay.amount_for(None, t, m))} MDL</span></div>"
            f"<p class='note'>Nota de plată vine pe e-mailul clinicii noi imediat după adăugare. Varianta și termenul "
            f"le puteți schimba până la plată.</p>")


def cont_add_page(acc, cur, msg: str = "", values: dict | None = None, said: str = "") -> str:
    """«Adaugă o clinică»: новая клиника кабинета сразу платная (пробный только у главной), нота — по выбору здесь."""
    v = values or {}
    site = config.SITE_URL.rstrip("/")

    def val(k: str, default: str = "") -> str:
        return esc(v.get(k, default) or "")
    perks = _perks([
        "<b>Licența ei</b>: programul de pe calculatorul filialei are baza lui de date, separată de celelalte "
        "clinici.",
        "<b>Pornește imediat</b>, fără să aștepte aprobarea noastră. Luna gratuită de probă este doar pentru "
        "prima clinică din cont — clinica nouă intră direct pe abonament.",
        f"<b>Nota pentru prima perioadă</b> vine imediat, cu {ADD_PAY_DAYS} zile pentru plată; perioada plătită se "
        f"numără din ziua adăugării. Apoi fiecare clinică se plătește din lista «Clinicile mele» sau toate odată, "
        f"cu o notă comună.",
        "<b>Aceeași intrare</b> în cont pentru toate clinicile — Google sau codul pe e-mail.",
        f"<b>Activarea</b> pe calculatorul filialei — cu un cod din acest cont, din {CODE_DIGITS} cifre.",
    ])
    form = (f"<div class='card'>{_chead('building', 'Datele clinicii noi', 'apar în licența ei, în notele de plată și în scrisori')}"
            f"<form method='post' action='/cont/clinica-noua?c={esc(cur['id'])}' class='pick'><div class='grid'>"
            f"<div><label>Denumirea clinicii *</label><input name='name' value='{val('name')}' "
            f"placeholder='ex.: {esc(cur['name'][:60])} — filiala Centru' required maxlength='{trial.NAME_MAX}'></div>"
            f"<div><label>Adresa *</label><input name='address' value='{val('address')}' placeholder='strada, numărul, orașul' "
            f"required maxlength='200'></div>"
            f"<div><label>Telefon</label>{_phone_field(val('phone'))}</div>"
            f"<div><label>Persoana de contact</label><input name='contact_name' value='{val('contact_name', cur['contact_name'])}' "
            f"maxlength='{trial.CONTACT_MAX}'></div>"
            f"<div><label>E-mail *</label><input name='email' value='{val('email', cur['email'])}' required "
            f"maxlength='{trial.EMAIL_MAX}'><p class='hint'>Poate fi același ca la {esc(cur['name'])}. Pe el vin notele "
            f"de plată și scrisorile acestei clinici.</p></div>"
            f"<div><label>IDNO (13 cifre) *</label><input name='idno' value='{val('idno', cur['idno'])}' maxlength='13' "
            f"inputmode='numeric' required><p class='hint'>Același IDNO este permis pentru clinicile din contul dvs.</p>"
            f"</div></div>{_add_tier_pick(v.get('tier', ''), v.get('months', ''))}"
            f"<label class='chk'><input type='checkbox' name='consent' value='1' required> <span>Am citit și accept "
            f"<a href='{esc(site)}/termeni.html' target='_blank' rel='noopener'>Termenii și condițiile</a> și "
            f"<a href='{esc(site)}/privacy.html' target='_blank' rel='noopener'>Politica de confidențialitate</a> "
            f"pentru clinica nouă.</span></label>"
            f"<p style='margin:18px 0 0'><button class='primary'>Adaugă clinica și primește codul</button></p></form>"
            f"<script>{_TOTAL_JS}</script></div>")
    side = f"<div class='card'>{_chead('list', 'Ce primește clinica nouă')}{perks}</div>"
    return _cont_shell("Adaugă o clinică", f"<div class='split'>{form}{side}</div>", acc, msg, said=said,
                       eyebrow="Contul clinicii · clinică nouă",
                       lead=f"Filiala sau al doilea sediu se adaugă aici, ca o clinică nouă în același cont. "
                            f"<a href='/cont?c={esc(cur['id'])}'>Înapoi la clinicile mele</a>")


CODE_DIGITS = 7           # = account.CODE_DIGITS (account не импортируется сюда: views — только разметка)


def cont_activation_page(acc, c, code: str, until: str, main, release, msg: str = "") -> str:
    """Код компьютера клиники из кабинета — показывается один раз: цифры клетками (без пробела:
    поле программы — 7 знаков), срок, три шага, предупреждение о коде из письма."""
    boxes = "".join(f"<span>{esc(ch)}</span>" for ch in code)
    ver = f" {esc(release.version)}" if release else ""
    idno = f"IDNO <b>{esc(c['idno'])}</b> și " if c["idno"] else ""
    steps = ("<ol class='steps'>"
             "<li><b>Instalați DentPilot</b> pe calculatorul clinicii — butonul de mai jos.</li>"
             f"<li><b>La prima pornire</b> completați datele clinicii cu {idno}e-mailul <b>{esc(c['email'])}</b>. "
             "Programul răspunde că clinica este deja înregistrată și arată câmpul pentru cod.</li>"
             f"<li><b>Introduceți codul de mai sus</b>, cele {len(code)} cifre, în câmpul «Codul din e-mail» și apăsați "
             f"«Activează programul». Calculatorul se leagă de <b>{esc(c['name'])}</b>, cu licența ei.</li></ol>")
    warn = ""
    if main is not None and main["id"] != c["id"]:
        warn = (f"<div class='warnbox'>În același timp pe e-mailul <b>{esc(main['email'] or '—')}</b> vine un cod de 6 "
                f"cifre — acela activează calculatorul pentru prima clinică a contului, {esc(main['name'])}. Pentru "
                f"această clinică folosiți codul de aici.</div>")
    card = (f"<div class='card narrow' style='max-width:640px'>"
            f"{_chead('key', esc(c['name']), 'codul de activare pentru un calculator al acestei clinici')}"
            f"<div class='code' aria-label='Codul de activare'>{boxes}</div>"
            f"<p class='code-sub'>Valabil până la <b style='color:var(--ink)'>{_ro(until)}</b> · o singură dată · "
            f"un singur calculator</p>{steps}{warn}"
            f"<div class='btns' style='margin-top:18px'><a class='btn' href='/descarca'>{_ic('download')} Descarcă "
            f"DentPilot{ver}</a><a class='btn second' href='/cont?c={esc(c['id'])}'>Înapoi la clinicile mele</a></div>"
            f"<p class='note'>{SMARTSCREEN_NOTE}</p>"
            f"<p class='note'>Codul nu se mai poate vedea după ce închideți pagina. Pentru încă un calculator sau dacă "
            f"l-ați pierdut — «Cod de activare» din nou; codul vechi nefolosit nu mai este valabil.</p></div>")
    return _cont_shell("Codul de activare", card, acc, msg, eyebrow="Contul clinicii · cod de activare")


_GROUP_JS = ("(function(){var f=document.querySelector('form.group');if(!f)return;"
             "function sp(v){return String(v).replace(/\\B(?=(\\d{3})+(?!\\d))/g,' ')}"
             "function up(){var s=0,n=0;f.querySelectorAll('tr[data-c]').forEach(function(r){"
             "var t=r.querySelector('select.t'),m=r.querySelector('select.m');var o=t.options[t.selectedIndex];"
             "if(!o||!o.value)return;n++;s+=+o.getAttribute(m.value=='12'?'data-y':'data-m')});"
             "/*tel*/"
             "document.getElementById('gs').textContent=sp(s)+' MDL';"
             "document.getElementById('gn').textContent=n+(n==1?' clinică':' clinici')}"
             "f.addEventListener('change',up);up()})();")


# Телефоны в строке общей ноты: ступени чужого варианта закрыты, и сумма строки — с ценой выбранной
_GROUP_TEL_JS = (
    "f.querySelectorAll('select.p').forEach(function(p){var r=p.closest('tr'),t=r.querySelector('select.t').value,m=r.querySelector('select.m');"
    "var was=p.options[p.selectedIndex];[].forEach.call(p.options,function(o){var k=o.getAttribute('data-t');if(k){o.hidden=o.disabled=k!=t}});"
    "if(was&&was.disabled){p.value='';[].some.call(p.options,function(o){return !o.disabled&&+o.value>=+was.value?(o.selected=true):false})}"
    "var c=p.options[p.selectedIndex];if(t&&c)s+=+(c.getAttribute(m.value=='12'?'data-y':'data-m')||0)});")


def _group_tel(cid: str, opt: dict | None, t: str) -> str:
    """Ячейка опции в строке общей ноты; выбор не сделан — пустое значение, и сервер спросит."""
    if opt is None or not any(opt["trepte"].values()):
        lock = opt is not None and opt["sold"] and not opt["early"] and not opt["acord"]
        return (f"<td><select class='gsel' disabled><option>fără acces</option></select><div class='muted'>{cont_text('opt_acord')}</div></td>"
                if lock else "<td class='muted'>—</td>")
    ales = _opt_ales(opt, t)
    rows = "".join(f"<option value='{n}' data-t='{x}' data-m='{pay.amount(1, tiers.copie_price(x, n))}' data-y='{pay.amount(12, tiers.copie_price(x, n))}'"
                   f"{' selected' if x == t and n == ales else ''}{'' if x == t else ' hidden disabled'}>{_pe_luna(x, n)}</option>"
                   for x, ns in opt["trepte"].items() for n in ns)
    return (f"<td><select class='gsel p' name='p_{cid}'><option value=''{' selected' if ales is None else ''}>— alegeți —</option>"
            f"<option value='0'{' selected' if ales == 0 else ''}>fără acces</option>{rows}</select></td>")


def group_form(rows: list, card_on: bool, replace: str = "") -> str:
    """Выбор общей ноты: у каждой клиники вариант (или «nu se include») и срок; `rows` — [(клиника, подписка, payments.forma)]."""
    trs = []
    total, picked = 0, 0
    tel = any(opt is not None and (any(opt["trepte"].values()) or opt["must"] or opt["sold"] and not opt["early"]) for _, _, opt in rows)
    for c, sub, opt in rows:
        cid = esc(c["id"])
        sold = tiers.offered(sub)
        if tiers.pick(sub) in sold:            # выбор по умолчанию: вариант клиники, месяц
            total, picked = total + pay.amount_for(sub, tiers.pick(sub), 1, _opt_ales(opt, tiers.pick(sub)) or 0), picked + 1
        opts = "<option value=''>— nu se include —</option>" + "".join(
            f"<option value='{t}'{' selected' if t == tiers.pick(sub) else ''} "
            f"data-m='{pay.amount_for(sub, t, 1)}' data-y='{pay.amount_for(sub, t, 12)}'>"
            f"{esc(tiers.NAME[t])} — {_mdl(pay.amount_for(sub, t, 1))} MDL / lună</option>" for t in sold)
        months = ("<option value='1'>o lună</option><option value='12'>un an (12 luni) — o lună gratuită</option>")
        trs.append(f"<tr data-c='{cid}'><td><b>{esc(c['name'])}</b><div class='muted'>{esc(c['address'] or '—')}</div></td>"
                   f"<td><select class='gsel t' name='t_{cid}'>{opts}</select></td>"
                   f"<td><select class='gsel m' name='m_{cid}'>{months}</select></td>{_group_tel(cid, opt, tiers.pick(sub)) if tel else ''}</tr>")
    note = (f"<p class='note'>Nota {esc(replace)} se anulează și primiți una nouă, cu altă referință — nu mai plătiți "
            f"nota veche.</p>" if replace else
            "<p class='note'>Notele în așteptare ale clinicilor incluse se înlocuiesc cu nota comună: datoria fiecărei "
            "clinici rămâne una. Varianta o alegeți la fiecare plată; SMS-urile se plătesc separat, în pachete.</p>")
    buttons = _buttons(card_on, "Înlocuiește nota comună" if replace else "Transfer bancar — primesc nota comună",
                       online_prefix="Înlocuiește și " if replace else "")
    return (f"<form method='post' action='/cont/nota-comuna' class='group'><div class='tscroll'><table>"
            f"<tr><th>Clinica</th><th>Varianta</th><th>Termen</th>{'<th>Acces de pe telefon</th>' if tel else ''}</tr>{''.join(trs)}</table></div>"
            # итог — сразу сервером (без скрипта тоже верный), скрипт пересчитывает при выборе
            f"<div class='total'><span class='t'><b>Notă comună</b> · <span id='gn'>{picked} "
            f"{'clinică' if picked == 1 else 'clinici'}</span></span>"
            f"<span class='s' id='gs'>{_mdl(total)} MDL</span></div>{note}{_terms_box()}{buttons}</form>"
            f"<script>{_GROUP_JS.replace('/*tel*/', _GROUP_TEL_JS if tel else '')}</script>")


def cont_group_page(acc, rows: list, pending, lines: list, msg: str = "", card_on: bool = False) -> str:
    """Общая нота на клиники кабинета: один reference, после оплаты каждая клиника — своим файлом; нет ноты — выбор."""
    if pending is not None:
        trs = "".join(f"<tr><td><b>{esc(ln['name'])}</b><div class='muted'>{esc(ln['address'] or '—')}</div></td>"
                      f"<td>{esc(tiers.NAME.get(ln['tier'], ln['tier']))}{_ln_tel(ln)}</td><td>{esc(mail.luni(int(ln['months'])))}</td>"
                      f"<td>{_mdl(ln['amount'])} MDL</td></tr>" for ln in lines)
        try:
            ways = f"<pre class='pay'>{esc(mail.ways_to_pay(pending['reference'], pending['amount'], None))}</pre>"
        except RuntimeError:
            ways = "<p>Datele pentru transfer bancar le primiți pe e-mail.</p>"
        card = (f"<form method='post' action='/cont/nota-comuna'><input type='hidden' name='ref' "
                f"value='{esc(pending['reference'])}'>{_terms_box()}{_buttons(card_on)}</form>") if _online(card_on) else ""
        cancel = (f"<form method='post' action='/cont/nota-comuna/anuleaza' style='margin:0'>"
                  f"<input type='hidden' name='ref' value='{esc(pending['reference'])}'>"
                  f"<button>Anulează nota comună</button></form>")
        body = (f"<p><b>Nota comună {esc(pending['reference'])}</b>: <b>{_mdl(pending['amount'])} MDL</b> "
                f"<span class='tag warn'>în așteptare</span></p>"
                f"<div class='tscroll'><table><tr><th>Clinica</th><th>Varianta</th><th>Termen</th><th>Suma</th></tr>"
                f"{trs}</table></div>{card}{ways}"
                f"<p class='muted' style='margin:0'>După confirmarea plății fiecare clinică primește termenul ei — "
                f"programul fiecăreia îl preia singur; contul de plată este unul, cu un rând pentru fiecare clinică.</p>"
                f"<details class='more'><summary>Altă alegere?</summary>"
                f"{group_form(rows, card_on, replace=pending['reference'])}</details>"
                f"<p class='btns'>{cancel}</p>")
    else:
        body = ("<p class='muted' style='margin:0 0 12px'>O singură notă și o singură plată pentru mai multe clinici "
                "din cont: alegeți varianta și termenul fiecăreia. După plată fiecare clinică primește termenul ei.</p>"
                + group_form(rows, card_on))
    card_html = f"<div class='card'>{_chead('card', 'Nota comună', 'pentru clinicile din acest cont')}{body}</div>"
    return _cont_shell("Notă comună de plată", card_html, acc, msg, eyebrow="Contul clinicii · notă comună",
                       lead="<a href='/cont'>Înapoi la clinicile mele</a>")
