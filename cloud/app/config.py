"""Настройки сервера — только из окружения, секретов в коде и в дереве нет (docs/dentpilot-2/cloud.md › «Сервер»)."""
import os
import pathlib


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


DB_PATH = pathlib.Path(env("DP_CLOUD_DB", "cloud.db"))
# Шифровки карточек для телефонов (depozit.py), файл на клинику; пусто — рядом с базой. В копии сервера папка не входит.
DEPOZIT = pathlib.Path(env("DP_DEPOZIT") or DB_PATH.parent / "depozit")
# Второй сервер для них (depozit_srv.py): адрес https без пути и общий секрет; адреса нет — шифровки лежат здесь.
DEPOZIT_URL = env("DP_DEPOZIT_URL")
DEPOZIT_SECRET = env("DP_DEPOZIT_SECRET")
JUMATATI = "jumatati.db"                      # половины PIN (jumatati.py): файл рядом с базой, в копии сервера не входит
LICENSE_KEY = env("DP_LICENSE_KEY")          # .pem (боевой) или .json с числами (тесты)
LICENSE_KID = env("DP_LICENSE_KID")          # kid для .pem; у .json берётся из файла
ADMIN_USER = env("DP_ADMIN_USER", "admin")
ADMIN_HASH = env("DP_ADMIN_HASH")            # pbkdf2-sha256$iters$salt$hex — python -m app.tools hash-password
SECRET = env("DP_SECRET")                    # подпись куки; пусто — случайный на процесс
SECURE_COOKIES = env("DP_SECURE_COOKIES") == "1"
BASE_URL = env("DP_BASE_URL", "https://cloud.dentpilot.md")
# адрес приложения на телефоне сотрудника; что отвечает на нём, а что здесь, делит adresa.py
TEL_URL = (env("DP_TEL_URL") or "https://zi.dentpilot.md").rstrip("/")
SMTP_HOST = env("DP_SMTP_HOST")
SMTP_PORT = int(env("DP_SMTP_PORT", "587") or "587")
SMTP_USER = env("DP_SMTP_USER")
SMTP_PASS = env("DP_SMTP_PASS")
MAIL_FROM = env("DP_MAIL_FROM", SMTP_USER or "dentpilotpro@gmail.com")
MAIL_OUTBOX = env("DP_MAIL_OUTBOX")          # папка сухого прогона: письма ложатся файлами
SUPPORT_EMAIL = "dentpilotpro@gmail.com"
SITE_URL = "https://dentpilot.md"           # сайт: условия и политика, на которые ссылается форма
# Реквизиты для перевода — в письме клинике. Пусто = письмо с реквизитами не
# отправляется (платёж при этом создаётся), пока окружение не заполнено.
BANK = {"beneficiary": env("DP_BANK_BENEFICIARY"), "iban": env("DP_BANK_IBAN"),
        "bank": env("DP_BANK_NAME"), "code": env("DP_BANK_CODE")}
# Адрес продавца на cont de plată (receipts.py); имя, IDNO и IBAN — те же DP_BANK_*.
# Пусто = строки адреса в документе нет.
SELLER_ADDRESS = env("DP_SELLER_ADDRESS")
# Оплата картой — maib e-Commerce Checkout v2: ключи проекта от банка, все три пусты = только перевод.
# Адрес без пути (/v2/… дописывает провод); песочница https://sandbox.maibmerchants.md — со своими ключами.
MAIB_BASE_URL = env("DP_MAIB_BASE_URL", "https://api.maibmerchants.md")
MAIB_CLIENT_ID = env("DP_MAIB_CLIENT_ID")
MAIB_CLIENT_SECRET = env("DP_MAIB_CLIENT_SECRET")
MAIB_SIGNATURE_KEY = env("DP_MAIB_SIGNATURE_KEY")   # подпись callback
# Форма пробного периода: approve — заявка ждёт админа, auto — файл сразу.
# Уведомление о заявке — на этот ящик; пусто = SUPPORT_EMAIL.
TRIAL_MODE = env("DP_TRIAL_MODE", "approve")
TRIAL_NOTIFY = env("DP_TRIAL_NOTIFY") or SUPPORT_EMAIL
# Декларация поставщика по закону 195 — подписанный PDF (текст — docs/site/declaratie-195.html), вложение
# каждого письма с файлом лицензии; пусто или не PDF — письма без неё, и `tools check` это говорит.
DECLARATION = env("DP_DECLARATION")
# Договор лицензии и DPA (contracts.py): PDF с КЭП поставщика, один на версию текста; версия — дата в имени
# файла, иначе дата изменения. Пусто или не PDF — «документ ещё не выложен», и `tools check` предупреждает.
CONTRACT = env("DP_CONTRACT")
DPA = env("DP_DPA")
ACORD_COPIE = env("DP_ACORD_COPIE")
# Кабинет клиники: вход через Google, OAuth-клиент «Web application», redirect URI = DP_BASE_URL/auth/google/callback
# (DEPLOY.md § 3). Оба пусты = кабинет закрыт: /cont говорит об этом словами.
GOOGLE_CLIENT_ID = env("DP_GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = env("DP_GOOGLE_CLIENT_SECRET")
# адреса Google OpenID Connect; меняют только тесты (стенд Google в процессе теста)
GOOGLE_AUTH_URL = env("DP_GOOGLE_AUTH_URL", "https://accounts.google.com/o/oauth2/v2/auth")
GOOGLE_TOKEN_URL = env("DP_GOOGLE_TOKEN_URL", "https://oauth2.googleapis.com/token")
# /descarca ведёт на установщик последнего выпуска (API GitHub); репозиторий — тот же, что REPO в bot/app/repo.py
# (импорта из bot/ нет, равенство держит cloud/tests). API меняют только тесты; страница выпусков — когда API молчит.
RELEASES_API = env("DP_RELEASES_API",
                   "https://api.github.com/repos/olegbacalu-maker/dental-booking-bot/releases/latest")
RELEASES_PAGE = "https://github.com/olegbacalu-maker/dental-booking-bot/releases/latest"
# Сервер обновлений (updates.py): выпуск по тегу и атом-фид для канала beta, меняют только тесты.
# RELEASES_DOWNLOAD — единственный префикс ссылок на файлы, который сервер отдаёт программам (и программа примет).
RELEASES_TAG_API = env("DP_RELEASES_TAG_API",
                       "https://api.github.com/repos/olegbacalu-maker/dental-booking-bot/releases/tags/{tag}")
RELEASES_ATOM = env("DP_RELEASES_ATOM", "https://github.com/olegbacalu-maker/dental-booking-bot/releases.atom")
RELEASES_DOWNLOAD = "https://github.com/olegbacalu-maker/dental-booking-bot/releases/download/"
UPDATE_CACHE_S = int(env("DP_UPDATE_CACHE_S", "300"))   # как часто сервер обновлений спрашивает GitHub
# SMS-пакет (docs/dentpilot-2/sms.md › «Сервер»): провод знает один smsmd.py; токен только на VPS, пусто = SMS
# выключены (503 sms_unconfigured). Секрет — часть адреса уведомлений о доставке; пусто = статусы только опросом.
SMSMD_TOKEN = env("DP_SMSMD_TOKEN")
SMSMD_BASE_URL = env("DP_SMSMD_BASE_URL", "https://api.sms.md/v3")
SMSMD_DLR_SECRET = env("DP_SMSMD_DLR_SECRET")
# тихие часы «с-до» по Кишинёву, страховка поверх программы; одинаковые числа = выключены (только стенд)
SMS_QUIET = env("DP_SMS_QUIET", "21-8")
# Выключатель показа: токен нужен раньше, чем пакет увидят все. Пусто = предложен только клиникам
# с `sms_accounts.pilot` (отметка в карточке), 1 = всем.
SMS_OFFERED = env("DP_SMS_OFFERED") == "1"
SUPPORT_PHONE = "+373 60 508 048"
# Прайс абонемента по вариантам (tiers.py), лей за месяц: репозиторий публичный, числа — в cloud.env, меняются вместе
# с сайтом. Пусто или 0 = не продаётся; цена варианта — всегда этот прайс, subscriptions.price — запись, не источник.
def _lei(raw: str) -> int:
    """Целые лей; кривое значение — 0 («не продаётся»), а не падение старта."""
    return int(raw) if raw.isdigit() else 0


PRICES = {"basic": _lei(env("DP_PRICE_BASIC")), "plus": _lei(env("DP_PRICE_PLUS")),
          "premium": _lei(env("DP_PRICE_PREMIUM"))}
# прежнее имя одной цены = цена Plus, его читают тесты облака; новый код берёт tiers.price / tiers.list_price
PRICE_MONTH = PRICES["plus"]
# Опция «телефон сотрудника», лей за месяц: у каждой пары «вариант и число людей» (tiers.LOCURI) цена своя;
# пусто или 0 = эта ступень не продаётся, остальные продаются
PRICES_COPIE = {("basic", 1): _lei(env("DP_PRICE_COPIE_BASIC_1")), ("basic", 5): _lei(env("DP_PRICE_COPIE_BASIC_5")),
                ("plus", 1): _lei(env("DP_PRICE_COPIE_PLUS_1")), ("plus", 5): _lei(env("DP_PRICE_COPIE_PLUS_5")),
                ("premium", 10): _lei(env("DP_PRICE_COPIE_PREMIUM_10"))}


def _packs(raw: str) -> dict[int, int]:
    """«сегментов:лей,…» → {сегментов: лей}. Кривая пара пропускается, а не роняет старт."""
    out: dict[int, int] = {}
    for part in raw.replace(";", ",").split(","):
        units, _, price = part.strip().partition(":")
        if units.strip().isdigit() and price.strip().isdigit() and int(units) > 0 and int(price) > 0:
            out[int(units)] = int(price)
    return dict(sorted(out.items()))


# Условия SMS-пакета (docs/dentpilot-2/sms.md) — константами, правка вместе с сайтом. Цены — только в cloud.env:
# пополнения «штук:лей» и имя за год; пусто = не продаётся (sms_no_packs / sms_no_name), программа скажет словами.
SMS_PACKS = _packs(env("DP_SMS_PACKS"))
SMS_NAME_PRICE = int(env("DP_SMS_NAME_PRICE", "0") or "0")
SMS_NAME_DAYS = 365        # своё имя оплачивается ГОДОМ, отсчёт — с одобрения sms.md
SMS_PACK_DAYS = 0          # остаток бессрочный: 0 = не сгорает
SMS_TRIAL = True           # пробный период: SMS есть…
SMS_TRIAL_UNITS = 30       # …30 штук бесплатно, один раз
SMS_PREMIUM_UNITS = 80     # подарок Premium: один раз на клинику, при первой оплате Premium
SMS_READONLY = False       # в режиме чтения по оплаченному остатку SMS нет (423 sms_plan)
SMS_COMMON_OK = True       # пока имя клиники не одобрено (или год не оплачен) — от общего имени
SMS_COMMON = "DentPilot"   # общее имя отправителя на нашем аккаунте sms.md
SMS_DAILY_CAP = 300        # потолок сегментов в сутки у новой клиники; меняется в карточке
SMS_LOW = 50               # «Au rămas N SMS» — письмо клинике, когда остаток опустился до порога
# Себестоимость сегмента у sms.md (с НДС) — только для сверки
# «продано и не потрачено» против их баланса в админке; это не наша цена.
SMSMD_SEGMENT_COST = "0.30"

# Ответ пациента ссылкой из SMS (plink.py): короткий адрес — второй хост Caddy, программа берёт его из /v1/link/new
# и кладёт в SMS без схемы. Меняют только тесты; запасной путь cloud.dentpilot.md/r/<код> отвечает всегда.
LINK_HOST = env("DP_LINK_HOST", "v.dentpilot.md")
LINK_DAILY = 1000          # кодов клинике за сутки — потолок от ошибки цикла программы, не от жизни
LINK_KEEP_DAYS = 3         # код и ответ стираются через столько дней после начала визита (jobs.daily)

# Уведомления на телефон (push.py): закрытый ключ VAPID P-256, 32 байта base64url — python -m app.tools vapid.
# Новая пара ключей молча гасит все подписки телефонов, поэтому ключ создаётся один раз и едет в копиях cloud.env.
# Пусто = push выключен: кабинет уведомлений не предлагает.
VAPID_PRIVATE = env("DP_VAPID_PRIVATE")
# Стенд службы push (http://127.0.0.1:<порт>) — только тесты: адрес подписки на нём проходит push.allowed.
PUSH_STAND = env("DP_PUSH_STAND")

# Сроки хранения (политика § 5 обещает автоудаление журналов): `audit` с IP старше AUDIT_KEEP_DAYS снимает
# jobs.purge_audit, журнал контейнера режет Docker — compose повторяет LOG_MAX_SIZE и LOG_MAX_FILE (держит test_terms).
AUDIT_KEEP_DAYS = 365
LOG_MAX_SIZE = "50m"
LOG_MAX_FILE = 5
