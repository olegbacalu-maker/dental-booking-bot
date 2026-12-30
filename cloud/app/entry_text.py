"""Слова страниц до входа в кабинет (вход, код из письма, регистрация пробного) по-румынски и по-русски."""
from __future__ import annotations

from .trial import PHONE_PREFIX, PHONE_SAMPLE

# Язык едет в адресе и в скрытом поле формы, не в куке: политика конфиденциальности перечисляет куки кабинета
# поимённо. Без параметра — RO, по браузеру не угадываем.
RO, RU = "ro", "ru"
LANGS = (RO, RU)
PARAM = "lang"


def of(value: str | None) -> str:
    # константа, а не присланное значение: текст из адреса не идёт ни в страницу, ни в куку
    return RU if value == RU else RO


def q(lang: str, sep: str = "?") -> str:
    """Хвост адреса для перехода внутри входа: у румынского его нет, адреса остаются прежними."""
    return f"{sep}{PARAM}={lang}" if lang != RO else ""


def plural_ru(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    word = one if n10 == 1 and n100 != 11 else few if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else many
    return f"{n} {word}"


W = {
    RO: dict(
        lang_label="Limba", sub="Contul clinicii", site_page="",
        terms="Termeni și condiții", privacy="Politica de confidențialitate", questions="Întrebări",
        logout="Ieșire",
        login_title="Contul clinicii",
        brand_h="Începeți luna gratuită",
        brand_p="Intrați cu e-mailul sau cu contul Google — fără parolă și fără card. Apoi completați datele "
                "clinicii și primiți perioada de probă de {days}.",
        perks=["Perioada de probă — o lună gratuită, fără card și fără obligații",
               "Programul DentPilot, de descărcat oricând — se activează cu un cod trimis pe e-mailul clinicii",
               "Nota de plată pentru abonament, cu datele pentru plată",
               "Datele clinicii și calculatoarele pe care rulează programul"],
        fine="Fișele pacienților stau pe calculatorul clinicii, în program, nu în acest cont.",
        form_h="Intrați în cont",
        lead="Cu contul Google sau cu un cod primit pe e-mail — fără parolă.",
        lead_ios="Cu un cod primit pe e-mail sau cu contul Google — fără parolă.",
        lead_ios_mail="Cu un cod primit pe e-mail — fără parolă.",
        google="Continuați cu Google", or_mail="sau cu e-mail",
        email_label="E-mailul clinicii sau al dvs.",
        ios_note="Pe iPhone, în aplicație, intrarea cu codul pe e-mail merge cel mai sigur: Google poate deschide o "
                 "fereastră separată.",
        send="Trimite codul de intrare",
        send_note="Primiți pe e-mail un cod de 6 cifre, valabil {minutes} — fără parolă.",
        first="Prima dată: după intrare completați datele clinicii și primiți perioada de probă de {days}, fără "
              "plată. Clinica deja înregistrată la DentPilot cu același e-mail intră direct în cont.",
        no_google="Autentificarea cu Google nu este configurată pe acest server.",
        alt_q="Preferați formularul?", alt_a="Trimiteți cererea de probă", alt_tail=" — confirmarea vine pe e-mail.",
        pv="De la Google primim doar adresa de e-mail, numele și identificatorul contului; parola rămâne la "
           "Google. Codul de pe e-mail îl păstrăm doar ca amprentă — ",
        pv_tail=", § 5.",
        code_title="Intrarea în cont", code_h="Codul din e-mail", valid="valabil {minutes}",
        code_p="Am trimis un cod de 6 cifre pe <b>{email}</b>. Introduceți-l mai jos — intrați în cont fără parolă. "
               "Nu vedeți mesajul? Verificați și dosarul Spam.",
        code_label="Codul din e-mail", code_btn="Intră în cont",
        code_back_q="Ați greșit adresa sau codul a expirat?", code_back_a="Înapoi la intrare",
        code_back_tail=" — cereți alt cod.",
        reg_title="Înregistrarea clinicii",
        reg_lead="Completați datele clinicii: primiți perioada de probă DentPilot de {days}, fără plată și fără "
                 "obligații.",
        reg_card="Datele clinicii", reg_card_sub="Perioada de probă începe imediat după înregistrare",
        f_name="Denumirea clinicii *", f_idno="IDNO (13 cifre, opțional pentru probă)", f_phone="Telefon *",
        f_phone_hint=f"Numărul ne trebuie ca să vă ajutăm la instalarea programului. Model: {PHONE_SAMPLE}.",
        f_contact="Persoana de contact", f_email_google="E-mail (contul Google)",
        f_email_mail="E-mail (adresa de intrare)",
        consent="Am citit și accept {terms} și {privacy}.",
        consent_terms="Termenii și condițiile", consent_privacy="Politica de confidențialitate",
        reg_btn="Înregistrez clinica", aside_h="Ce urmează",
        aside=["Perioada de probă de {days} se activează imediat; confirmarea vine pe e-mail",
               "Descărcați programul din cont; la prima pornire introduceți aceleași date și codul primit pe e-mail",
               "IDNO și adresa le completați oricând — sunt necesare doar pentru abonament"],
        aside_note="Aveți deja DentPilot pe un calculator al clinicii? Completați aceleași date: trimitem un cod pe "
                   "e-mailul clinicii și contul se conectează.",
        link_title="Conectarea contului", link_h="Codul din e-mailul clinicii",
        link_p="O clinică cu acest IDNO este deja înregistrată la DentPilot. Am trimis un cod de 6 cifre pe "
               "e-mailul înregistrat al clinicii: introduceți-l mai jos și contul {who}<b>{email}</b> va fi "
               "conectat la clinică. Codul este valabil {minutes}.",
        who_google="Google ", who_mail="",
        link_btn="Conectează contul", link_back_q="Nu aveți acces la e-mailul clinicii?",
        link_back_a="Înapoi la înregistrare", link_back_tail=" sau scrieți-ne.",
    ),
    RU: dict(
        lang_label="Язык", sub="Кабинет клиники", site_page="/ru.html",
        terms="Условия использования", privacy="Политика конфиденциальности", questions="Вопросы",
        logout="Выйти",
        login_title="Кабинет клиники",
        brand_h="Начать бесплатный месяц",
        brand_p="Войдите по e-mail или через Google — без пароля и без карты. Затем заполните данные клиники "
                "и получите пробный период на {days}.",
        perks=["Пробный период — месяц бесплатно, без карты и без обязательств",
               "Программа DentPilot — скачать можно в любой момент, включается кодом, который придёт на e-mail "
               "клиники",
               "Счёт на оплату абонемента с реквизитами",
               "Данные клиники и компьютеры, на которых работает программа"],
        fine="Карточки пациентов — на компьютере клиники, в программе, а не в этом кабинете.",
        form_h="Вход в кабинет",
        lead="Через Google или кодом из письма — без пароля.",
        lead_ios="Кодом из письма или через Google — без пароля.",
        lead_ios_mail="Кодом из письма — без пароля.",
        google="Продолжить с Google", or_mail="или по e-mail",
        email_label="E-mail клиники или ваш",
        ios_note="На iPhone в приложении надёжнее входить кодом из письма: Google может открыть отдельное окно.",
        send="Получить код для входа",
        send_note="На e-mail придёт код из 6 цифр, он действует {minutes} — пароль не нужен.",
        first="Впервые? После входа заполните данные клиники и получите пробный период на {days} без оплаты. "
              "Клиника, уже зарегистрированная в DentPilot с этим e-mail, сразу попадает в кабинет.",
        no_google="Вход через Google на этом сервере не настроен.",
        alt_q="Удобнее анкета?", alt_a="Отправьте заявку на пробный период",
        alt_tail=" (форма на румынском) — подтверждение придёт на e-mail.",
        pv="От Google мы получаем только адрес e-mail, имя и идентификатор аккаунта; пароль остаётся у Google. "
           "Код из письма храним только в виде отпечатка — ",
        pv_tail=" (на румынском), § 5.",
        code_title="Вход в кабинет", code_h="Код из письма", valid="действует {minutes}",
        code_p="Мы отправили код из 6 цифр на <b>{email}</b>. Введите его ниже — и вы войдёте без пароля. "
               "Письма нет? Проверьте папку «Спам».",
        code_label="Код из письма", code_btn="Войти",
        code_back_q="Ошиблись адресом или код истёк?", code_back_a="Вернуться ко входу",
        code_back_tail=" и запросить новый код.",
        reg_title="Регистрация клиники",
        reg_lead="Заполните данные клиники — и получите пробный период DentPilot на {days}, без оплаты и без "
                 "обязательств.",
        reg_card="Данные клиники", reg_card_sub="Пробный период начинается сразу после регистрации",
        f_name="Название клиники *", f_idno="IDNO (13 цифр, для пробного периода не обязательно)",
        f_phone="Телефон *", f_phone_hint=f"Номер нужен, чтобы помочь вам с установкой программы. Образец: {PHONE_SAMPLE}.",
        f_contact="Контактное лицо", f_email_google="E-mail (аккаунт Google)",
        f_email_mail="E-mail (адрес для входа)",
        consent="Я прочитал(а) и принимаю {terms} и {privacy} (документы на румынском языке).",
        consent_terms="Условия использования", consent_privacy="Политику конфиденциальности",
        reg_btn="Зарегистрировать клинику", aside_h="Что дальше",
        aside=["Пробный период на {days} включается сразу; подтверждение придёт на e-mail",
               "Скачайте программу из кабинета; при первом запуске введите те же данные и код из письма",
               "IDNO и адрес можно заполнить в любой момент — они нужны только для абонемента"],
        aside_note="DentPilot уже стоит на компьютере клиники? Заполните те же данные: мы отправим код на e-mail "
                   "клиники, и кабинет подключится.",
        link_title="Подключение кабинета", link_h="Код из письма клинике",
        link_p="Клиника с этим IDNO уже зарегистрирована в DentPilot. Мы отправили код из 6 цифр на e-mail, "
               "указанный у клиники: введите его ниже, и {who}<b>{email}</b> будет подключён к клинике. "
               "Код действует {minutes}.",
        who_google="аккаунт Google ", who_mail="адрес ",
        link_btn="Подключить", link_back_q="Нет доступа к почте клиники?",
        link_back_a="Вернуться к регистрации", link_back_tail=" или напишите нам.",
    ),
}

# Сообщения шагов до входа; остальные коды кабинета остаются румынскими (views.CONT_MSG, TRIAL_MSG).
MSG_RU = {
    "google_off": "Кабинет клиники пока недоступен: вход через Google на этом сервере не настроен. Напишите нам.",
    "google_denied": "Вход отменён. Можно попробовать ещё раз.",
    "google_expired": "Время входа истекло или вход не совпал — попробуйте ещё раз.",
    "google_failed": "Google не подтвердил вход — попробуйте ещё раз через минуту или напишите нам.",
    "google_unverified": "Google не подтвердил адрес e-mail этого аккаунта — войдите другим аккаунтом Google "
                         "или напишите нам.",
    "logged_out": "Вы вышли из кабинета.",
    "phone_off": "Телефон отключён.",
    "bad_email": "Введите правильный адрес e-mail.",
    "login_limited": "Слишком много запросов кода — попробуйте через час или напишите нам.",
    "mail_failed": "Не удалось отправить письмо с кодом — попробуйте ещё раз через минуту или напишите нам.",
    "bad_code": "Код неверный или истёк — проверьте почту или запросите новый код.",
    "code_limited": "Слишком много попыток — попробуйте через час или напишите нам.",
    "limited": "Слишком много заявок с этого адреса — попробуйте через час или напишите нам.",
    "bad_name": "Укажите название клиники (от 2 до 120 символов).",
    "bad_idno": "IDNO указан неверно: в нём 13 цифр, последняя — контрольная; сверьте его с выпиской из "
                "Государственного регистра. Для пробного периода поле можно оставить пустым.",
    "too_long": "Контактное лицо или телефон слишком длинные.",
    "no_phone": "Укажите телефон клиники: он нужен, чтобы помочь вам с установкой программы.",
    "bad_phone": f"Проверьте номер телефона: после {PHONE_PREFIX} пишется 8 цифр. У номера другой страны "
                 "укажите её код, например +40.",
    "no_consent": "Отметьте согласие с Условиями использования и Политикой конфиденциальности.",
    "duplicate": "Клиника с этим IDNO уже зарегистрирована в DentPilot, но код подключения не удалось отправить "
                 "на её e-mail. Мы записали заявку и ответим вам по e-mail.",
}
