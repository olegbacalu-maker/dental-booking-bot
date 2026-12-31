# Развёртывание DentPilot Cloud

Сервер лицензий — одна программа (`cloud/`), одна база SQLite, один
администратор. Живёт на VPS за Caddy по адресу `cloud.dentpilot.md` (L10 плана,
[docs/dentpilot-2/cloud.md](../docs/dentpilot-2/cloud.md)). Всё, что здесь
описано, лежит в `deploy/`; секреты — только в `deploy/cloud.env`, которого в
репозитории нет.

**Три вещи восстанавливают сервис целиком** на любой чистой машине: файл
`cloud.env`, приватный ключ `2026a.pem` и последняя копия базы. Их хранить в
двух местах вне VPS. Потеря ключа означает новый ключ и пересборку программы
у всех клиник; потеря базы — потерю истории выдач и платежей.

## Что нужно

- VPS: 1 vCPU, 1 ГБ, Ubuntu 24.04, публичный IPv4. Десятки клиник для него — ничто.
- Домен: A-запись `cloud.dentpilot.md` → IP VPS **до** первого запуска: Caddy
  получает сертификат при первом обращении и без DNS его не получит.
- Ящик с паролем приложения (Gmail: «Пароли приложений» при включённой
  двухэтапной защите) и реквизиты банка для писем о переводе.

## 0. Боевой сервер (с 26.09.2026)

Contabo Cloud VPS 4, отдельная машина (не общая с другими проектами: ключ
выдачи не должен быть досягаем чужим CI или чужим `docker`), Ubuntu 24.04,
`79.143.180.16`, A-запись `cloud.dentpilot.md` в Cloudflare. Шаг 1 на нём уже
сделан 26.09 — ниже он записан так, как делался, чтобы повторить на новой
машине. Грабли, которых в первой версии этого файла не было, — все с живого
сервера (своего и соседнего проекта на том же Contabo):

- ⛔ **Вход по паролю образ Contabo включает сам**: `sshd_config.d/50-cloud-init.conf`
  с `PasswordAuthentication yes`, а sshd берёт ПЕРВОЕ значение ключа. Правка
  `sshd_config` поэтому ничего не выключает; выключает файл с именем `00-…`.
  Проверять `sshd -T`, не `sshd -t` (второй только синтаксис).
- ⛔ **Облако Cloudflare у `cloud` — серое (DNS only).** Оранжевое поставило бы
  адреса Cloudflare перед Caddy: сертификат не выпустится, а лимит попыток
  входа и формы `/proba` видел бы всех посетителей одним адресом.
- ⛔ **AAAA-запись для `cloud` не заводить.** Сеть compose — только IPv4, и
  соединение по IPv6 Docker проводит через свой прокси, подменяя адрес
  клиента адресом моста: те же лимиты снова видят всех одним человеком.
- **A-запись `zi`** — приложение сотрудника на телефоне, `https://zi.dentpilot.md`: тот же сервер, что у `cloud` и `v`,
  «DNS only», AAAA не заводить. Нужна **до** выкатки блока `zi.dentpilot.md` в `Caddyfile`: без неё Caddy раз за разом
  просит сертификат и упирается в предел Let's Encrypt.
- ⚠️ **Порты, опубликованные Docker, обходят ufw.** Наружу публикуется только
  Caddy (80/443); сервер на 8090 — никогда (так и стоит в `docker-compose.yml`).
- ⚠️ **Часовой пояс образа — Europe/Berlin.** Даты сервера и строки
  `cron.example` — UTC, поэтому машина переводится на UTC; `/etc/timezone`
  `timedatectl` не трогает — править отдельно.
- ⚠️ **Скрипт, отданный по `ssh host "bash -s"`, может съесть сам себя**: первая
  команда, читающая stdin (`docker compose exec -T`, `apt` без `< /dev/null`),
  проглатывает остаток, и bash выходит с кодом 0. Команды — аргументом ssh
  или файлом с `< /dev/null`.
- ⚠️ **Docker обновляет только `apt upgrade`** — unattended-upgrades берут
  лишь пакеты безопасности Ubuntu. Раз в месяц-два руками, с копией базы до.
- ⛔ **С опцией телефона сотрудника — ни Auto Backup Contabo, ни ручных снимков диска**, на обоих серверах. Снимок берёт
  диск целиком, вместе с половинами PIN (`jumatati.db`), а соглашение с клиникой (п. 5.6 и 6.3) обещает, что в копиях
  их нет. Услугу отменить до первой клиники с опцией: только выключить мало, последний снимок остаётся.
- **Вместо снимка перед обновлением** — копия базы (`app.tools backup`, шаг 6) и её вывоз на ПК
  (`deploy/pull-backups.ps1`, шаг 5). До отмены Auto Backup на первом сервере — учение `drill` на свежей копии: дальше
  сервер восстанавливается только из неё, ключа и `cloud.env`.

## 1. Машина

```
ssh root@VPS                      # ключом: ключ кладётся при заказе или сразу после
# вход только по ключу (см. «Боевой сервер»: 00- читается раньше 50-cloud-init.conf)
printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin prohibit-password\n' \
    > /etc/ssh/sshd_config.d/00-hardening.conf
sshd -t && systemctl reload ssh && sshd -T | grep -E '^(passwordauthentication|permitrootlogin) '
# ⚠️ новым окном проверить вход по ключу, и только потом закрывать это
timedatectl set-timezone Etc/UTC && echo Etc/UTC > /etc/timezone && systemctl restart cron
apt update && apt install -y git ufw fail2ban < /dev/null
ufw default deny incoming && ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp && ufw --force enable
# Docker — из репозитория Docker (docs.docker.com › Install on Ubuntu), не скриптом
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
gpg --show-keys --with-fingerprint /etc/apt/keyrings/docker.asc   # сверить: 9DC8 5822 9FC7 DD38 854A E2D8 8D81 803C 0EBF CD88
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
    > /etc/apt/sources.list.d/docker.list
apt update < /dev/null && apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin < /dev/null
printf '{ "log-driver": "json-file", "log-opts": { "max-size": "10m", "max-file": "3" } }\n' \
    > /etc/docker/daemon.json && systemctl restart docker      # иначе логи контейнеров растут без края
mkdir -p /srv/dentpilot/data /srv/dentpilot/keys /var/log/dentpilot
git clone https://github.com/olegbacalu-maker/dental-booking-bot.git /srv/dentpilot/src
cd /srv/dentpilot/src/cloud/deploy
docker compose build
```

## 2. Ключ выдачи — один раз и навсегда

```
docker run --rm -v /srv/dentpilot/keys:/srv/keys dentpilot-cloud \
    python -m app.tools keygen --kid 2026a --out /srv/keys/2026a.pem
```

Команда пишет PEM с правами 0600 и печатает **одну строку** для таблицы
`KEYS` в `bot/app/core/rsa_verify.py`. Строку — в программу и пересобрать
её; PEM — скопировать на носитель вне VPS и больше никуда. Строка потерялась —
`docker compose exec cloud python -m app.tools pubkey` печатает её снова по
ключу из `DP_LICENSE_KEY` (только публичную часть).

⚠️ Строка в программе и есть включатель лицензии: пока таблица `KEYS` пуста,
exe лицензию не проверяет вовсе (`license.applies()`). Первая версия с ключом
у новой установки открывает страницу активации, а у клиники, которая уже
работает, — 14 дней льготы с баннером, потом режим чтения, пока программа не
активирована (заявкой со страницы активации, кодом или файлом). ⛔ Ключ не
кладут в репозиторий, в образ, в письмо и в чат.

## 3. Секреты

```
cp cloud.env.example cloud.env && chmod 600 cloud.env
docker run --rm -it dentpilot-cloud python -m app.tools hash-password   # → DP_ADMIN_HASH
openssl rand -hex 32                                                     # → DP_SECRET
docker run --rm --env-file cloud.env dentpilot-cloud python -m app.tools vapid   # → DP_VAPID_PRIVATE (один раз)
```

Заполнить в `cloud.env`: хеш, секрет, `DP_SMTP_PASS`, `DP_BANK_*`.
Комментарии в этом файле — только отдельными строками (см. шапку примера).

Декларация поставщика (закон 195): подписанный PDF — в `/srv/dentpilot/data/declaratie-195-ГГГГ-ММ-ДД.pdf`
(в контейнере `/srv/data/…`, `DP_DECLARATION`; дата в имени — дата документа). Как
его сделать и подписать — `docs/site/README.md` › «Договор и декларация». Файл читается
при каждом письме: положить можно в любой момент, без перезапуска; пока его нет,
письма с файлом лицензии уходят без декларации, и `check` об этом предупреждает.

Новая версия договора, соглашения, декларации или приложения о копии:
1. новый PDF — в `/srv/dentpilot/data/` под прежним именем с новой датой: `contract-licenta-2026-12-27.pdf` →
   `contract-licenta-2026-12-31.pdf`. Прежний файл не удалять, не переименовывать и не перезаписывать: договор обещает
   клинике, что прежняя версия остаётся в её кабинете;
2. новый путь — в `DP_CONTRACT`, `DP_DPA`, `DP_DECLARATION` или `DP_ACORD_COPIE`, затем `docker compose up -d`;
3. `python -m app.tools check` называет нынешнюю версию и все прежние («нет» — имя отличается не только датой); строка «не читается или не PDF» — файл положить заново.

Прежними кабинет («Documente») считает файлы той же папки, чьё имя отличается от нынешнего только датой, более ранней.
Черновику и неподписанному PDF в этой папке не место: под таким же именем с датой клиники увидели бы и его.

Заявки на пробный (L14 и из программы, `/v1/trial`): `DP_TRIAL_MODE=auto` —
решение Олега 26.09, так стоит в `cloud.env.example`: файл выдаётся сразу, и
программа клиники включается в момент отправки заявки. `approve` — заявка
ждёт кнопки «Выдать» в админке, программа включается сама через минуту после
неё. Режим меняется строкой в `cloud.env` и `docker compose up -d`. Новый
компьютер той же клиники активируется кодом, который сервер шлёт на её e-mail
(`/v1/verify`) — нужна работающая почта (`DP_SMTP_*`): без неё программа
предложит файл из письма. Пробный — месяц
(`TRIAL_DAYS = 30`, как «Prima lună — gratuită» на сайте). Ссылка на
`https://cloud.dentpilot.md/proba` в карточке цены сайта готова в ветке
`draft/cloud-legal` репозитория сайта и публикуется в день запуска
сервера (`docs/site/README.md`); письма о заявках приходят на `DP_TRIAL_NOTIFY`.

Карты (L12, maib e-Commerce Checkout, API v2): ключи проекта от банка —
`ClientId`, `ClientSecret`, `SignatureKey` → `DP_MAIB_CLIENT_ID`,
`DP_MAIB_CLIENT_SECRET`, `DP_MAIB_SIGNATURE_KEY`; `DP_MAIB_BASE_URL` — адрес без
пути: тестовые ключи живут с `https://sandbox.maibmerchants.md`, боевые — с
`https://api.maibmerchants.md` (адрес и ключи меняются вместе). Адреса возврата
и callback — `https://cloud.dentpilot.md/pay/ok`, `/pay/fail`,
`/v1/maib/callback` — сервер шлёт в каждом checkout. Пока три ключа пусты,
платежи идут только переводом, и это не ошибка; `python -m app.tools check`
говорит «токен получен… (Checkout v2, песочница|боевой …)». Провод сверен с
документацией 30.10.2026; ⚠️ maib может закрыть доступ не с IP проекта
(`79.143.180.16`, 403), поэтому тестовый платёж и `check` — с сервера. Callback
подписан HMAC в заголовках `X-Signature` / `X-Signature-Timestamp`: метка
дальше 10 минут от часов сервера отклоняется — часы сервера должны идти верно
(NTP). Документация — docs.maibmerchants.md/checkout.

Уведомления на телефон (приложение кабинета): ключ VAPID создаётся ОДИН раз —
`python -m app.tools vapid` печатает строку `DP_VAPID_PRIVATE=…` и открытый ключ; строку —
в `cloud.env`, она уезжает на ПК вместе с ним (`pull-backups.ps1`). Новая пара молча гасит
подписки всех телефонов, поэтому при заданном ключе команда отказывает (`--force` — только
если ключ потерян или раскрыт). Команда читает ключ из окружения: `--env-file cloud.env`
выше даёт ей увидеть уже заданный. Пусто — push выключен, и это не ошибка: `check` говорит
«push выключен», кабинет уведомлений не предлагает. `DP_PUSH_STAND` на боевом сервере
пуст — это адрес стенда тестов, `check` предупреждает о нём при боевом `DP_BASE_URL`.

### Кабинет клиники (шаг 3, 01.10): OAuth-клиент Google

Кабинет `/cont` входит через Google (OpenID Connect). Нужны две строки в
`cloud.env` — `DP_GOOGLE_CLIENT_ID` и `DP_GOOGLE_CLIENT_SECRET`; их выдаёт
консоль Google Cloud один раз на проект. Пока они пусты, сервер работает без
кабинета: `/cont` говорит «не настроен», `/auth/google` отвечает 503, всё
остальное как прежде. Паролей клиник на сервере нет: вход держит Google, у
нас — e-mail, имя и идентификатор аккаунта (политика § 5). Scopes только
`openid`, `email`, `profile` — они «non-sensitive», проверку приложения
Google для них не требует, лимита на число пользователей нет.

1. Войти в <https://console.cloud.google.com> ящиком `dentpilotpro@gmail.com`
   (проект живёт под этим аккаунтом; личный ящик — тоже годится, но потом
   переносить). Вверху «Select a project › New project»: имя `DentPilot`,
   без организации → Create, выбрать его.
2. Слева «APIs & Services › OAuth consent screen» — с 2025 это страница
   «Google Auth Platform». Кнопка «Get started»: App name `DentPilot`,
   User support email — `dentpilotpro@gmail.com`; Audience — **External**
   (Internal есть только у Workspace); Contact information — тот же ящик;
   согласиться с политикой → Create.
3. «Branding»: App domain — Home page `https://dentpilot.md`, Privacy
   policy `https://dentpilot.md/privacy.html`, Terms of service
   `https://dentpilot.md/termeni.html`; Authorized domains —
   `dentpilot.md`. Логотип НЕ загружать: с логотипом Google требует
   проверку бренда, без него — нет. Save.
4. «Data Access › Add or remove scopes»: отметить `.../auth/userinfo.email`,
   `.../auth/userinfo.profile` и `openid` (все три в блоке non-sensitive)
   → Update → Save. Больше ничего не добавлять: любой другой scope
   включает проверку приложения.
5. «Audience»: Publishing status → **Publish app** → Confirm. Пока статус
   «Testing», входить могут только ящики из списка Test users, клиника
   получила бы «Access blocked». Проверки Google после публикации для этих
   scopes не будет.
6. «Clients › + Create client»: Application type **Web application**, Name
   `DentPilot Cloud`; Authorized JavaScript origins — можно не заполнять;
   Authorized redirect URIs → `+ Add URI` →
   `https://cloud.dentpilot.md/auth/google/callback` — ровно так: https,
   без слеша в конце, без www. Create. Окно показывает **Client ID**
   (`…apps.googleusercontent.com`) и **Client secret** (`GOCSPX-…`): секрет
   виден один раз — скопировать сразу (или «Download JSON» и хранить его
   там же, где `cloud.env` и ключ выдачи). Потом секрет можно только
   пересоздать (Reset secret), старый перестанет работать.
7. На сервере вписать оба значения в `/srv/dentpilot/src/cloud/deploy/cloud.env`
   (`chmod 600`, не через чат и не в git), затем `docker compose up -d` и
   `docker compose exec cloud python -m app.tools check` — строка
   «кабинет клиники …: вход через Google, redirect URI
   https://cloud.dentpilot.md/auth/google/callback» обязана совпасть с п. 6
   символ в символ: расхождение даёт у Google `redirect_uri_mismatch`.
8. Проверка сквозняком: открыть `https://cloud.dentpilot.md/cont`, нажать
   «Continuați cu Google», выбрать свой ящик — должна открыться
   регистрация; зарегистрировать тестовую клинику, в админке её «Скрыть» и
   «Отвязать» запись. Ошибка «Access blocked: … has not completed the Google
   verification process» означает, что п. 5 не сделан; «invalid_client» —
   опечатка в id или секрете.

⚠️ Секрет клиента и `cloud.env` — те же правила, что у ключа выдачи: копия
вне сервера, в репозиторий и образ не попадает. Смена домена кабинета =
новая строка redirect URI в п. 6 и `DP_BASE_URL` — иначе вход ломается
молча для всех клиник.

## 4. Первый запуск и проверка

```
docker compose up -d
docker compose exec cloud python -m app.tools check     # каждая строка ok или ⚠; ✗ — не запускаемся
curl -s https://cloud.dentpilot.md/health               # {"ok": true, ...}
```

Открыть `https://cloud.dentpilot.md/admin`, войти, завести первую клинику,
выдать пробный файл и отправить письмом на свой адрес. Письмо с вложением
`license.json`, которое принимает программа, — и есть проверка сквозняком.

Кабинет (шаг 3): открыть `https://cloud.dentpilot.md/cont`, войти своим
Google-ящиком, зарегистрировать тестовую клинику — в кабинете должен
появиться тот же `license.json`, что в её карточке в админке, а кнопка
«Descarcă DentPilot» (`/descarca`) — вести на zip последнего выпуска с
GitHub. Потом в карточке «Скрыть» заявку и «Отвязать» запись.

Автообновление (L13) проверяется той же клиникой: активировать файл в
программе, выдать ей второй файл в админке — и в течение суток (или сразу
кнопкой «Verifică acum» на странице Licență) в карточке появится «файл у
программы», а в журнале — строка `renew`. Программа ходит на
`https://cloud.dentpilot.md/v1/license` — Caddy проксирует его вместе со всем
остальным, отдельной настройки нет.

## 5. Раз в сутки: напоминания и копия

`crontab -e` под тем пользователем, что запускает Docker; строки — в
`cron.example`: в 05:35 копия базы, в 06:05 ежедневная задача с письмами, каждый
час в :20 — оплаты картой (ниже).
Копию с машины **забирает ПК Олега** (решение 02.10, как у Cahul):
`deploy/pull-backups.ps1` в Планировщике заданий Windows («DentPilot Cloud
backup pull», ежедневно в 06:45 UTC — 09:45 Кишинёв летом / 08:45 зимой:
триггер задан со смещением, `StartBoundary …T08:45:00+02:00`, и за переводом
часов не идёт; копия сервера в 05:35 UTC к нему готова круглый год) копирует
новые `cloud-*.db`, `cloud.env` и ключ выдачи в `D:\DentProject\backups\cloud\`, проверяет последнюю копию
`verify-backup` ключом, удаляет локальные старше 30 дней (срок — по дате в имени; самая свежая
остаётся всегда) и ставит на сервере отметку `/srv/dentpilot/data/last-pull`; оборвалась связь — через минуту
в `pull.log` строка «ОШИБКА», последняя строка удачного вывоза — «готово»;
`app.tools check` предупреждает, когда отметке больше трёх дней — выключенный
ПК виден заранее. Вариант «сервер сам увозит» (`backup.sh` с `BACKUP_SCP`
или `BACKUP_RCLONE`, строка 05:50 в `cron.example`) остаётся для машины без
ПК; на боевом сервере эта строка снята. Ту же задачу можно запустить кнопкой
в списке клиник или рукой; второй запуск в тот же день ничего не шлёт:

```
docker compose exec cloud python -m app.jobs daily
docker compose exec cloud python -m app.jobs daily --at 2026-10-17T06:00:00Z   # разбор: что ушло бы в этот день
```

**Раз в час: оплаты картой** (02.11). Оплату картой засчитывает callback maib
или возврат браузера на `/pay/ok`; не дошли оба (вкладку закрыли, callback
опоздал дальше 10 минут свежести подписи) — без этой строки лицензия ждала бы
утренней задачи. `app.jobs cards` спрашивает maib только про попытки моложе
суток (старше — забота `daily`), в журнал строки «прошёл» не пишет; при пустых
`DP_MAIB_*` ничего не делает. Строка — в `cron.example` и тот же `crontab -e`
(минута 20 — мимо 05:35 и 06:05):

```
20 * * * *  docker exec dentpilot-cloud python -m app.jobs cards                       >> /var/log/dentpilot/jobs.log 2>&1
# без Docker: 20 * * * *  cd /srv/cloud && set -a && . /srv/dentpilot/cloud.env && set +a && .venv/bin/python -m app.jobs cards
```

## 6. Копии и учение по восстановлению

```
docker compose exec cloud python -m app.tools backup --dir /srv/data/backups --keep 30
docker compose exec cloud python -m app.tools verify-backup /srv/data/backups/cloud-20260924-053500.db
docker compose exec cloud python -m app.tools drill         /srv/data/backups/cloud-20260924-053500.db
```

`backup` снимает согласованную копию живой базы (сервер останавливать не
нужно), проверяет её и удаляет те, которым больше `--keep` дней (дата — в имени; самая свежая остаётся всегда);
`verify-backup` — целостность, версия схемы, счётчики
и подпись каждого выданного файла ключом; `drill` разворачивает копию в
чистой временной папке и поднимает на ней сервер: «учение: OK» значит, что
из этой копии сервис восстанавливается.

**Учение на чистой машине** — до первого клиента, потом раз в квартал: новая
машина по шагам 1 и 3 (ключ и `cloud.env` — с носителя, не новые), копия базы
в `/srv/dentpilot/data/backups/`, `drill` по ней, затем настоящее
восстановление.

⚠️ **Первым шагом, до любой из команд ниже, остановить ежечасную уборку карточек**: `crontab -e`, `#` перед строкой `app.jobs cards`. Карточки
телефонов в копию базы не входят, а уборка сверяет хранилище (`DP_DEPOZIT` или второй сервер) с таблицей `copii` этой базы и стирает файлы,
которых в ней нет: с чужой или пустой `cloud.db` — все. Вернуть строку, когда база проверена: в `/admin` те же клиники, `app.tools check` без `✗`.
Копии, заведённые после снимка базы, она сотрёт — их программы пришлют всё заново, а до того новое на телефоны не приходит.

```
docker compose down
rm -f /srv/dentpilot/data/cloud.db-wal /srv/dentpilot/data/cloud.db-shm
cp /srv/dentpilot/data/backups/cloud-….db /srv/dentpilot/data/cloud.db
docker compose run --rm --no-deps cloud python -m app.tools telefoane-verifica
docker compose up -d && docker compose exec cloud python -m app.tools check
```

⚠️ **`rm` перед `cp` не пропускать.** Сервер, упавший посреди запроса, оставляет рядом `cloud.db-wal`; положенная под него
копия открывается с чужим журналом. В опытах база не открылась вовсе, разошлась с индексами или — опаснее всего — **копия молча не вернулась**:
открылась прежняя база, а `integrity_check` сказал `ok`. Убрать один `-shm` мало. После `docker compose down`
живого сервера этих файлов обычно нет, и `rm` ничего не делает.

⚠️ **Машину вернули целиком (образ диска, Auto Backup Contabo) — сразу `telefoane-verifica`.** База и половины PIN
вернулись вместе, сервер расхождения не видит, и телефон, отключённый после снимка, снова открывает карточки. Команда
закрывает телефоны всех клиник, пока программа каждой не пришлёт полный список людей; живые открываются сами. Docker после
загрузки поднимает сервер без спроса, поэтому на вернувшейся машине первым делом — та же `#` перед `app.jobs cards` и:

```
docker compose stop cloud
docker compose run --rm --no-deps cloud python -m app.tools telefoane-verifica
docker compose up -d
```

⚠️ **Восстановление откатывает номера выдач.** Копия — до суток назад, и файлы,
выданные после неё, сервер забывает; следующая выдача получит номер, который
у клиники УЖЕ стоит, и программа такой файл не примет (берёт только номер
выше). После любого восстановления — хоть из копии базы, хоть из Auto Backup
Contabo — сверить выдачи последних суток с отправленными письмами в Gmail и
выдать недостающим клиникам файл заново: номер у сервера пойдёт дальше.

⚠️ **Второй сервер служит одной базе облака и другой отказывает** (`alta_baza`; `check` называет). Восстановленная из копии проходит сама: номер
едет в ней. Отказал настоящей — завели заново или копия снята до его включения: `app.tools depozit-baza`, потом с `--apply`
(`deploy/depozit/README.md`).

⛔ Проба на копии настоящей базы — для него та же база: с настоящим адресом она сотрёт на нём копии, заведённые после снимка.
На пробу восстановленную базу поднимать только с пустыми `DP_DEPOZIT`, `DP_DEPOZIT_URL` и `DP_DEPOZIT_SECRET` (`drill` так и делает сам).
Телефоны сотрудников после восстановления закрыты, пока программа клиники не пришлёт полный список людей; это задумано:
отключённый после снимка телефон в старой базе ещё живой.

В админке должны быть те же клиники и те же файлы выдач. То же учение делает
`cloud/tests/test_deploy.py` на каждом прогоне CI: копия живой базы, проверка,
сервер на копии, файл лицензии из копии байт в байт.

## 7. Обновление сервера

```
cd /srv/dentpilot/src && git pull
cd cloud/deploy && docker compose up -d --build
docker compose exec cloud python -m app.tools check
```

Миграции базы идут при старте (`db.py`, `SCHEMA_VERSION`). Перед обновлением
— копия (шаг 6) и её вывоз на ПК (шаг 5): откат = старый образ плюс старая копия.

⚠️ **Изменился `Caddyfile` — пересоздать контейнер Caddy**, `up -d` его не
трогает, а `caddy reload` перечитывает СТАРЫЙ файл: `Caddyfile` подключён
в контейнер одиночным файлом, и `git pull` кладёт на его место новый inode,
который контейнер не видит (01.10: политика Referrer осталась прежней после
reload). Правильно: `docker compose up -d --force-recreate caddy` —
сертификаты живут в томе, простой секунды. Проверить:
`curl -sI https://cloud.dentpilot.md/health | grep -i referrer-policy`.
До пересоздания — прочесть новый файл тем же Caddy:
`docker compose run --rm --no-deps caddy caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile`.

**Второй сервер (карточки телефонов)** — `deploy/depozit/README.md`: установка с чистой машины, проверка, обновление.
Коротко о порядке: имя в DNS → машина и служба → её проверка снаружи → две строки `DP_DEPOZIT_*` в `cloud.env` первого →
`docker compose up -d` → `app.tools check`. Копии, оставшиеся на первом сервере, `check` считает отдельно: они работают там
же, ежечасная задача чистит обе стороны, переезжает та, которую клиника выключит и включит снова. Папку рядом с базой
руками не удалять, пока `check` о ней говорит. Обновлять сперва второй, потом первый.

## 8. Без Docker

Тот же сервер под systemd: код в `/srv/cloud`, venv на том же Python, что в
образе (`python3.13 -m venv /srv/cloud/.venv`: lock собран под 3.13), пакеты из lock:
`/srv/cloud/.venv/bin/pip install --require-hashes -r /srv/cloud/requirements.lock`,
секреты в `/srv/dentpilot/cloud.env`,
юнит `dentpilot-cloud.service` в `/etc/systemd/system/`, Caddy из пакета
(`apt install caddy`) с `Caddyfile`, где upstream `127.0.0.1:8090`. Строки
cron для этого варианта — внизу `cron.example`.

## 9. На ПК с Windows

Для шага 1 сервер может стоять на твоём компьютере: клиника с сервером не
связывается, файл идёт по почте. Что не работает без публичного адреса:
приём карт (L12), автообновление файла из программы (L13), форма пробного
периода (L14).

```
cd cloud
py -3.13 -m venv .venv && .venv\Scripts\pip install --require-hashes -r requirements.lock
copy deploy\cloud.env.example deploy\cloud.env       # заполнить: пути Windows, DP_SECURE_COOKIES=0, DP_BASE_URL=http://127.0.0.1:8090
.venv\Scripts\python -m app.tools keygen --kid 2026a --out C:\dentpilot\keys\2026a.pem
.\deploy\run-windows.ps1 -Check
.\deploy\run-windows.ps1                              # админка: http://127.0.0.1:8090/admin
```

`run-windows.ps1` включает UTF-8 режим Python (`PYTHONUTF8=1`): без него вывод
в файл или трубу идёт в cp1251, и первая румынская буква роняет задачу —
в консоли этого не видно (так краснели 11 проверок `cloud/tests` на ПК 25.09).

В Планировщике заданий два задания раз в сутки: `run-windows.ps1 -Job daily`
и `run-windows.ps1 -Backup` (копии в `cloud\backups`, увозить на флешку или в
облачный диск). Папку с ключом и базой — вне OneDrive и прочей синхронизации.
Если компьютер был выключен несколько дней, задача при следующем запуске
шлёт письмо той строки таблицы, чьё окно сегодня, а не все пропущенные.
