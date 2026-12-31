"""Служебные команды сервера — всё, что делается руками на машине, а не в админке.

    python -m app.tools hash-password                 # спросит пароль, напечатает DP_ADMIN_HASH
    python -m app.tools keygen --kid 2026a --out /srv/dentpilot/keys/2026a.pem
    python -m app.tools pubkey                        # ключ уже есть: его строка для KEYS ещё раз
    python -m app.tools check                         # окружение готово к работе? (код 1, если нет)
    python -m app.tools backup --dir /srv/data/backups --keep 30
    python -m app.tools verify-backup /srv/data/backups/cloud-20260924-060500.db
    python -m app.tools drill /srv/data/backups/cloud-20260924-060500.db   # учение по восстановлению
    python -m app.tools reissue [--apply]             # файлы, чьи права (features) устарели: список / выдать
    python -m app.tools telefoane-verifica            # сервер вернули из образа диска: телефоны ждут списка людей
    python -m app.tools depozit-baza [--apply]        # второй сервер служит другой базе: отдать его этой
    python -m app.tools vapid [--force]               # ключ уведомлений на телефон: строка DP_VAPID_PRIVATE

`reissue` — после выкатки, меняющей правило прав в файле (`features`, license.features):
клиникам с живым файлом, чей последний файл несёт иные права, чем дала бы выдача сейчас, —
новый файл seq+1 с тем же сроком (payments.reissue); программа берёт его суточным запросом.
Без `--apply` только список; повтор после выдачи ничего не находит.

`keygen` пишет приватный ключ с правами 0600 и печатает строку для таблицы
KEYS в bot/app/core/rsa_verify.py — единственное, что уезжает в программу.
`pubkey` печатает ту же строку по ключу из DP_LICENSE_KEY — если ключ сделан
раньше, а строка не сохранилась; приватная часть файл не покидает.
Приватный ключ в репозиторий, в образ и в письмо не попадает никогда.

`vapid` печатает новую строку `DP_VAPID_PRIVATE=…` и открытый ключ. Ключ уже задан — отказ:
новая пара молча гасит подписки всех телефонов (им придётся подписаться заново, каждому
своим нажатием на iPhone). `--force` делает пару и при живом ключе — с тем же словом.

`backup` снимает согласованную копию живой базы (sqlite3 backup API, WAL не
мешает), проверяет её целостность и удаляет те, которым больше `--keep` дней
(дата — в имени; самая свежая остаётся всегда).
`verify-backup` открывает копию только для чтения: целостность, версия
схемы, счётчики и подпись каждого выданного файла ключом из DP_LICENSE_KEY.
`drill` — учение: копия разворачивается в чистой временной папке, на ней
поднимается сервер на свободном порту, отвечает /health и страница входа.
То, что учение делает на сервере, тест cloud/tests/test_deploy.py делает
в CI на каждом прогоне.
"""
from __future__ import annotations

import argparse
import contextlib
import getpass
import os
import pathlib
import re
import shutil
import smtplib
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from . import account, auth, config, contracts, db, depozit_net, jumatati, keys, license, mail, maib, payments, pdf, phones, push, revoke, smsmd, tiers, trial

OK, WARN, BAD = "ok", "⚠", "✗"
PULL_MAX_DAYS = 3        # отметка вывоза копий старше — предупреждение (ПК выключен)
LIVE_HOST = "cloud.dentpilot.md"           # боевой DP_BASE_URL: сюда приходят настоящие клиники
MAIB_SANDBOX_HOST = "sandbox.maibmerchants.md"


# ---------- бэкап ----------


_COPY = re.compile(r"cloud-(\d{8}-\d{6})(?:-\d+)?\.db")


def vechi(names: list[str], now: datetime, days: int) -> list[str]:
    """Копии старше `days` дней по дате в имени; самая свежая остаётся всегда, чужие имена не в счёт."""
    dated = []
    for n in names:
        with contextlib.suppress(ValueError):       # цифры, но не дата
            if m := _COPY.fullmatch(n):
                dated.append((datetime.strptime(m[1], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc), n))
    return [n for at, n in sorted(dated)[:-1] if at < now - timedelta(days=days)]


def backup(db_path: pathlib.Path, out_dir: pathlib.Path, keep: int = 30) -> pathlib.Path:
    """Согласованная копия живой базы в out_dir/cloud-ГГГГММДД-ЧЧММСС.db; те, что старше keep дней, удаляются."""
    if not db_path.exists():
        raise FileNotFoundError(f"базы нет: {db_path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    dst_path = out_dir / f"cloud-{stamp}.db"
    n = 1
    while dst_path.exists():                       # два бэкапа в одну секунду — редкость, но не ошибка
        dst_path = out_dir / f"cloud-{stamp}-{n}.db"
        n += 1
    src = sqlite3.connect(db_path, timeout=10)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")   # копия — один файл, без -wal/-shm рядом
    finally:
        dst.close()
        src.close()
    rep = verify_backup(dst_path, key=None)
    if rep["integrity"] != "ok":
        dst_path.unlink(missing_ok=True)
        raise RuntimeError(f"копия не прошла проверку целостности: {rep['integrity']}")
    if keep > 0:
        for name in vechi([p.name for p in out_dir.iterdir()], datetime.now(timezone.utc), keep):
            (out_dir / name).unlink()
    return dst_path


def _public(key: keys.Key | None):
    return rsa.RSAPublicNumbers(key.e, key.n).public_key() if key else None


def verify_backup(path: pathlib.Path, key: keys.Key | None) -> dict:
    """Отчёт о копии: integrity, version, счётчики, подписи (ok/bad/skipped)."""
    rep = {"integrity": "", "version": 0, "clinics": 0, "issues": 0, "payments": 0,
           "sig_ok": 0, "sig_bad": 0, "sig_skipped": 0}
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rep["integrity"] = con.execute("PRAGMA integrity_check").fetchone()[0]
        if rep["integrity"] != "ok":
            return rep
        row = con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()
        rep["version"] = int(row[0]) if row else 0
        for t in ("clinics", "issues", "payments"):
            rep[t] = con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        pub = _public(key)
        for kid, payload, sig in con.execute("SELECT kid, payload, sig FROM issues"):
            if pub is None or key.kid != kid:
                rep["sig_skipped"] += 1
                continue
            try:
                pub.verify(_unb64u(sig), _unb64u(payload), padding.PKCS1v15(), hashes.SHA256())
                rep["sig_ok"] += 1
            except (InvalidSignature, ValueError):
                rep["sig_bad"] += 1
    except sqlite3.DatabaseError as e:
        rep["integrity"] = f"не база: {e}"
    finally:
        con.close()
    return rep


def _unb64u(s: str) -> bytes:
    import base64
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _key_or_none() -> keys.Key | None:
    if not config.LICENSE_KEY:
        return None
    return keys.load(config.LICENSE_KEY, config.LICENSE_KID)


def report_lines(rep: dict) -> list[str]:
    out = [f"целостность: {rep['integrity']}"]
    if rep["integrity"] == "ok":
        out.append(f"схема: версия {rep['version']} (у сервера {db.SCHEMA_VERSION})")
        out.append(f"клиник {rep['clinics']}, выдач {rep['issues']}, платежей {rep['payments']}")
        out.append(f"подписи выдач: ok {rep['sig_ok']}, битых {rep['sig_bad']}, без ключа {rep['sig_skipped']}")
    return out


def backup_ok(rep: dict) -> bool:
    return rep["integrity"] == "ok" and rep["sig_bad"] == 0 and rep["version"] <= db.SCHEMA_VERSION


# ---------- учение по восстановлению ----------


def _port_of(log: pathlib.Path) -> int:
    """Порт, который занял сам сервер, — из его журнала; 0 — ещё не занял."""
    m = re.search(r"Uvicorn running on http://127\.0\.0\.1:(\d+)", log.read_text(encoding="utf-8", errors="replace"))
    return int(m.group(1)) if m else 0


def drill(backup_path: pathlib.Path, timeout: float = 40.0) -> tuple[bool, list[str]]:
    """Копия → чистая папка → сервер на свободном порту → /health и страница входа."""
    lines: list[str] = []
    rep = verify_backup(backup_path, _key_or_none())
    lines += report_lines(rep)
    if not backup_ok(rep):
        return False, lines + ["копия не годится — сервер на ней не поднимаем"]
    work = pathlib.Path(tempfile.mkdtemp(prefix="dp_drill_"))
    try:
        target = work / "cloud.db"
        shutil.copyfile(backup_path, target)
        env = dict(os.environ)
        # живых карточек учение не касается: ни рядом, ни на втором сервере
        env.update({"DP_CLOUD_DB": str(target), "DP_SMTP_HOST": "", "DP_MAIL_OUTBOX": str(work / "outbox"),
                    "DP_DEPOZIT": "", "DP_DEPOZIT_URL": "", "DP_DEPOZIT_SECRET": ""})
        said = work / "server.log"
        log = said.open("wb")
        # порт выбирает сам сервер: найденный заранее успевает занять сосед, и на /health ответил бы он
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", "0", "--log-level", "info"],
                                cwd=str(pathlib.Path(__file__).resolve().parents[1]), env=env,
                                stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.time() + timeout
            health = None
            while time.time() < deadline and health is None:
                if proc.poll() is not None:
                    return False, lines + ["сервер упал при старте на копии:", said.read_text(encoding="utf-8", errors="replace")[-1500:]]
                if not (port := _port_of(said)):
                    time.sleep(0.2)
                    continue
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1) as r:
                        health = r.status
                except Exception:  # noqa: BLE001 — ещё не поднялся
                    time.sleep(0.2)
            if health != 200:
                return False, lines + [f"сервер на копии не ответил на /health за {timeout:.0f} с"]
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/admin/login", timeout=5) as r:
                login = r.status
            lines.append(f"сервер поднялся на копии: /health {health}, страница входа {login}")
            return login == 200, lines
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
            log.close()
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------- проверка окружения ----------


def check() -> list[tuple[str, str]]:
    """Готовность окружения: (уровень, строка); BAD — работать нельзя, WARN — можно, но с оговоркой."""
    out: list[tuple[str, str]] = []
    dbp = config.DB_PATH
    try:
        dbp.parent.mkdir(parents=True, exist_ok=True)
        probe = dbp.parent / ".dp_write_probe"
        probe.write_bytes(b"1")
        probe.unlink()
        if dbp.exists():
            integrity = _integrity(dbp)
            out.append((OK if integrity == "ok" else BAD, f"база {dbp}: целостность {integrity}"))
        else:
            out.append((OK, f"базы {dbp} ещё нет — создастся при старте"))
        free = shutil.disk_usage(dbp.parent).free // (1024 * 1024)
        out.append((OK if free >= 500 else WARN, f"свободно на диске: {free} МБ"))
    except OSError as e:
        out.append((BAD, f"папка базы {dbp.parent} недоступна для записи: {e}"))
    if not config.LICENSE_KEY:
        out.append((BAD, "DP_LICENSE_KEY пуст: файлы выдавать нечем (python -m app.tools keygen)"))
    else:
        try:
            k = keys.load(config.LICENSE_KEY, config.LICENSE_KID)
            mode = ""
            if os.name == "posix":
                bits = os.stat(config.LICENSE_KEY).st_mode & 0o777
                mode = f", права {bits:o}" + ("" if bits & 0o077 == 0 else " — должны быть 0600")
            out.append((OK if "должны" not in mode else WARN,
                        f"ключ выдачи kid={k.kid}, {k.n.bit_length()} бит{mode}"))
            if pathlib.Path(config.LICENSE_KEY).suffix == ".json":
                out.append((WARN, "ключ в JSON — это тестовый формат; боевой ключ делает keygen в PEM"))
        except (OSError, ValueError, KeyError) as e:
            out.append((BAD, f"ключ выдачи не прочитан: {e!r}"))
    if not config.ADMIN_HASH:
        out.append((BAD, "DP_ADMIN_HASH пуст: вход невозможен (python -m app.tools hash-password)"))
    elif config.ADMIN_HASH.count("$") != 3 or not config.ADMIN_HASH.startswith("pbkdf2-sha256$"):
        out.append((BAD, "DP_ADMIN_HASH не похож на pbkdf2-sha256$iters$salt$hex"))
    elif auth.check_password("", config.ADMIN_HASH):
        out.append((BAD, "DP_ADMIN_HASH — хеш ПУСТОГО пароля"))
    else:
        out.append((OK, f"администратор {config.ADMIN_USER}, хеш pbkdf2-sha256"))
    out.append((OK, "DP_SECRET задан: сессии переживут рестарт") if config.SECRET
               else (WARN, "DP_SECRET пуст: после рестарта сервера всех разлогинит"))
    if config.BASE_URL.startswith("https://") and not config.SECURE_COOKIES:
        out.append((WARN, "DP_SECURE_COOKIES не 1, а адрес https — кука пойдёт и по http"))
    if line := tel_line(config.BASE_URL, config.TEL_URL):
        out.append((BAD, line))
    out.extend(depozit_lines())
    if license.renew_offered():
        out.append((OK, f"автообновление: программы спрашивают {license.renew_url()}"))
    else:
        out.append((WARN, f"DP_BASE_URL={config.BASE_URL}: не https и не loopback — поле renew в файлы "
                          "не пишется, программы клиник не обновятся сами"))
    # прайс абонемента (tiers.py): пустой вариант не продаётся — страница оплаты его не предлагает
    for t in tiers.TIERS:
        if tiers.list_price(t):
            out.append((OK, f"{tiers.NAME[t]}: {tiers.list_price(t)} MDL / мес., год {payments.amount(12, tiers.list_price(t))} MDL"))
        else:
            out.append((WARN, f"DP_PRICE_{t.upper()} пуст: {tiers.NAME[t]} не продаётся (страница оплаты его не "
                              f"предлагает и ноту за 14 дней в нём не выставить)"))
    for t in tiers.TIERS:
        for n in tiers.LOCURI[t]:
            if (p := tiers.copie_price(t, n)):
                out.append((OK, f"телефон сотрудника, {tiers.NAME[t]}, до {n} чел.: {p} MDL / мес., год {payments.amount(12, p)} MDL"))
            else:
                out.append((WARN, f"DP_PRICE_COPIE_{t.upper()}_{n} пуст: телефон сотрудника на {n} чел. с {tiers.NAME[t]} не "
                                  f"продаётся; оплаченное работает до конца срока"))
    if maib.enabled():
        pairing = maib_pairing(config.MAIB_BASE_URL, config.BASE_URL)
        try:
            maib.token()
            where = "песочница" if _host(config.MAIB_BASE_URL) == MAIB_SANDBOX_HOST else "боевой"
            out.append((WARN if pairing else OK,
                        f"maib: токен получен, оплата картой включена (Checkout v2, {where} "
                        f"{config.MAIB_BASE_URL}); callback {config.BASE_URL.rstrip('/')}{maib.CALLBACK_PATH}"))
        except maib.MaibError as e:
            out.append((BAD, f"maib не отвечает: {e}"))
        if pairing:
            out.append((WARN, pairing))
        if urllib.parse.urlsplit(config.MAIB_BASE_URL).path.strip("/"):
            out.append((WARN, f"DP_MAIB_BASE_URL={config.MAIB_BASE_URL}: адрес с путём — провод сам дописывает "
                              "/v2/…; нужен адрес без пути (https://api.maibmerchants.md или песочница)"))
    else:
        out.append((WARN, "DP_MAIB_* пусты: оплата картой выключена, платежи только переводом"))
    stale = [n for n in ("DP_MAIB_PROJECT_ID", "DP_MAIB_PROJECT_SECRET") if os.environ.get(n)]
    if stale:
        out.append((WARN, f"{', '.join(stale)}: имена e-Commerce v1, провод их не читает — ключи Checkout "
                          "в DP_MAIB_CLIENT_ID / DP_MAIB_CLIENT_SECRET"))
    # SMS-пакет (S3): токен sms.md живёт только здесь; баланс — проверка, что токен принят и с правом account:read
    if smsmd.enabled():
        try:
            bal = smsmd.balance()
            dlr = (f"уведомления {config.BASE_URL.rstrip('/')}/v1/smsmd/dlr/<секрет>" if config.SMSMD_DLR_SECRET
                   else "DP_SMSMD_DLR_SECRET пуст — уведомлений нет, статусы собирает опрос")
            out.append((OK, f"sms.md: токен принят, баланс {bal} MDL ({config.SMSMD_BASE_URL}); {dlr}"))
        except (smsmd.Unanswered, smsmd.Refused) as e:
            out.append((BAD, f"sms.md не отвечает или отказывает: {e}"))
        out.append((OK, "пакет предложен всем клиникам (DP_SMS_OFFERED=1)") if config.SMS_OFFERED
                   else (WARN, "DP_SMS_OFFERED пуст: пакет видят только клиники с отметкой «пилот» в карточке"))
        if not config.SMS_PACKS:
            out.append((WARN, "DP_SMS_PACKS пуст: пакеты SMS из программы не заказать (sms_no_packs)"))
        else:
            out.append((OK, "пакеты SMS: " + ", ".join(f"{u} за {p} MDL" for u, p in config.SMS_PACKS.items())))
    else:
        out.append((WARN, "DP_SMSMD_TOKEN пуст: SMS-пакет выключен, программы получают sms_unconfigured"))
    out.extend(push_lines(config.VAPID_PRIVATE, config.PUSH_STAND, config.BASE_URL))
    # оба режима — законный выбор: предупреждать не о чем
    out.append((OK,
                f"форма пробного {config.BASE_URL.rstrip('/')}/proba: режим {trial.mode()} "
                f"({'заявка ждёт админа' if trial.mode() == trial.MODE_APPROVE else 'файл уходит сразу'}), "
                f"уведомления на {config.TRIAL_NOTIFY}"))
    if account.enabled():
        out.append((OK, f"кабинет клиники {config.BASE_URL.rstrip('/')}/cont: вход через Google, "
                        f"redirect URI {account.callback_url()}"))
    else:
        out.append((WARN, "DP_GOOGLE_CLIENT_ID / DP_GOOGLE_CLIENT_SECRET пусты: кабинет клиники (/cont) "
                          "закрыт, страница говорит об этом словами"))
    if config.SMTP_HOST:
        try:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=10) as s:
                s.starttls()
            out.append((OK, f"почта: {config.SMTP_HOST}:{config.SMTP_PORT}, STARTTLS отвечает"))
        except (OSError, smtplib.SMTPException) as e:
            out.append((BAD, f"почта {config.SMTP_HOST}:{config.SMTP_PORT} не отвечает: {e!r}"))
    elif config.MAIL_OUTBOX:
        out.append((WARN, f"почта: сухой прогон, письма ложатся в {config.MAIL_OUTBOX}"))
    else:
        out.append((BAD, "ни DP_SMTP_HOST, ни DP_MAIL_OUTBOX: письма отправлять некуда"))
    b = config.BANK
    out.append((OK, f"реквизиты: {b['beneficiary']}, IBAN {b['iban']}") if b["iban"] and b["beneficiary"]
               else (WARN, "DP_BANK_* пусты: письма о платеже уйдут без реквизитов"))
    # pull-backups.ps1 на ПК ставит отметку рядом с базой; залежавшаяся отметка — выключенный ПК,
    # и об этом говорит check, а не день аварии
    marker = config.DB_PATH.parent / "last-pull"
    try:
        pulled = datetime.strptime(marker.read_text(encoding="utf-8").strip(), "%Y-%m-%dT%H:%M:%SZ")
        age = (datetime.now(timezone.utc) - pulled.replace(tzinfo=timezone.utc)).days
        out.append((OK if age <= PULL_MAX_DAYS else WARN,
                    f"копии вывезены с сервера {age} дн. назад ({marker})"
                    + ("" if age <= PULL_MAX_DAYS else " — ПК с pull-backups.ps1 не выходил на связь")))
    except OSError:
        out.append((WARN, f"копии ещё ни разу не вывозили с сервера (нет {marker}): "
                          "deploy/pull-backups.ps1 на ПК"))
    except ValueError:
        out.append((WARN, f"отметка вывоза {marker} не читается — pull-backups.ps1 пишет дату UTC"))
    if not config.DECLARATION:
        out.append((WARN, "DP_DECLARATION пуст: письма с файлом лицензии уйдут без декларации "
                          "поставщика (Legea 195)"))
    elif mail.declaration() is None:
        out.append((WARN, f"DP_DECLARATION={config.DECLARATION}: файла нет или это не PDF — "
                          "письма с файлом лицензии уйдут без декларации"))
    else:
        out.append((OK, f"декларация поставщика {config.DECLARATION} едет в каждое письмо с файлом"))
    # документы поставщика в кабинете (contracts.py): договор и соглашение — как декларация;
    # папка экземпляров клиник — рядом с базой, её увозит pull-backups.ps1
    for ok, line in contracts.check_lines():
        out.append((OK if ok else WARN, line))
    why = contracts.folder_ok()
    out.append((OK, f"папка экземпляров клиник {contracts.folder()} пишется") if not why
               else (WARN, f"папка экземпляров клиник {contracts.folder()} недоступна: {why} — загрузка в кабинете упадёт"))
    # cont de plată: без шрифта документ уходит без диакритики — молча, потому здесь
    embedded, line = pdf.font_status()
    out.append((OK if embedded else WARN, line))
    if not config.SELLER_ADDRESS:
        out.append((WARN, "DP_SELLER_ADDRESS пуст: cont de plată без адреса продавца"))
    return out


def tel_line(base_url: str, tel_url: str) -> str:
    """Чем негоден адрес телефона при боевом адресе облака; '' — годен."""
    if not base_url.startswith("https://"):
        return ""
    if not tel_url.startswith("https://") or not _host(tel_url):
        return f"DP_TEL_URL={tel_url}: не https — кука телефона не встанет, QR программа не примет"
    return f"DP_TEL_URL={tel_url}: тот же адрес, что у кабинета, — чужой код в кабинете достанет до телефона" if _host(tel_url) == _host(base_url) else ""


DEPOZIT_WHY = {"semn": "секреты двух серверов разные или запрос изменён по дороге",
               "ora": "часы двух серверов расходятся больше чем на минуту или служба только что запущена — повторите",
               depozit_net.ALTA: "хранит карточки другой базы облака; эта — настоящая после восстановления? тогда `app.tools depozit-baza`, "
                                 "а стенду и пробе его адрес не давать",
               "fara_baza": "база облака не читается",
               "": "не отвечает; ответ 404 — служба или её Caddy не знают адреса этого сервера"}


def depozit_lines() -> list[tuple[str, str]]:
    """Где лежат шифровки карточек и отвечает ли второй сервер."""
    url, here, there = config.DEPOZIT_URL, 0, 0
    if config.DB_PATH.exists():
        try:
            with db.connect() as con:
                there = con.execute("SELECT count(*) FROM copii WHERE loc LIKE ?", (depozit_net.DEPARTE + "-%",)).fetchone()[0]
                here = con.execute("SELECT count(*) FROM copii WHERE loc<>''").fetchone()[0] - there
        except sqlite3.Error:
            pass                    # база прежней версии: таблицы ещё нет
    if not url:
        return [(BAD, f"DP_DEPOZIT_URL пуст, а копий на втором сервере {there}: телефоны этих клиник карточек не получают")] if there else []
    if why := depozit_net.neajuns(url, config.DEPOZIT_SECRET):
        return [(BAD, f"DP_DEPOZIT_URL / DP_DEPOZIT_SECRET: {why}")]
    try:
        got = depozit_net.cere("files", "")
    except depozit_net.Tacere as e:
        return [(BAD, f"второй сервер {url}: {DEPOZIT_WHY.get(e.code, 'отказ «' + e.code + '»')}")]
    if not isinstance(got, list):
        return [(BAD, f"второй сервер {url}: отвечает не по форме — там не служба хранилища или другая её версия")]
    out = [(OK, f"второй сервер {url} отвечает: копий на нём {len(got)}, в базе {there}")]
    if here:
        out.append((WARN, f"копий, оставшихся на первом сервере: {here} — переедет та, которую клиника выключит и включит снова"))
    return out


def depozit_baza(apply: bool) -> tuple[int, list[str]]:
    """Второй сервер служит одной базе облака; `apply` — отдать его этой (код выхода, строки)."""
    if not config.DEPOZIT_URL:
        return 1, ["DP_DEPOZIT_URL пуст: второго сервера нет"]
    try:
        got = depozit_net.cere("baza", "", apply)
        with db.connect() as con:
            mine = con.execute("SELECT count(*) FROM copii WHERE loc LIKE ?", (depozit_net.DEPARTE + "-%",)).fetchone()[0]
    except depozit_net.Tacere as e:
        return 1, [f"второй сервер: {DEPOZIT_WHY.get(e.code, 'отказ «' + e.code + '»')}"]
    if not (isinstance(got, dict) and isinstance(got.get("a_ta"), bool) and type(got.get("copii")) is int):
        return 1, ["второй сервер отвечает не по форме"]
    n = f"копий на нём {got['copii']}, в этой базе {mine}"
    if got["a_ta"]:
        return 0, [f"второй сервер служит этой базе: {n}"]
    return 1, [f"второй сервер служит другой базе: {n}",
               "с --apply он перейдёт к этой, и ежечасная задача сотрёт на нём копии, которых в ней нет; прежняя база получит отказ"]


def _host(url: str) -> str:
    return (urllib.parse.urlsplit(url).hostname or "").lower()


def maib_pairing(maib_url: str, base_url: str) -> str:
    """Песочница maib на боевом сервере → предупреждение: тестовой картой продлилась бы НАСТОЯЩАЯ лицензия."""
    if _host(maib_url) != MAIB_SANDBOX_HOST or _host(base_url) != LIVE_HOST:
        return ""
    return (f"maib: песочница {maib_url} при боевом DP_BASE_URL={base_url} — тестовой картой можно получить "
            "настоящую лицензию; адрес и ключи меняются только вместе: DP_MAIB_BASE_URL=https://api.maibmerchants.md "
            "и боевые DP_MAIB_CLIENT_ID / DP_MAIB_CLIENT_SECRET / DP_MAIB_SIGNATURE_KEY")


def push_lines(raw: str, stand: str, base_url: str) -> list[tuple[str, str]]:
    """Строки check про уведомления на телефон. Пустой ключ — не ошибка: кабинет просто не
    предлагает уведомлений. Стенд при боевом адресе пропускал бы подписки на свой адрес мимо списка служб."""
    out: list[tuple[str, str]] = []
    if not raw:
        out.append((WARN, "DP_VAPID_PRIVATE пуст: push выключен, кабинет уведомлений не предлагает "
                          "(python -m app.tools vapid)"))
    else:
        try:
            public = push.public_of(push.load_key(raw))
            out.append((OK, f"push: ключ VAPID есть, открытый {public[:8]}…"))
        except ValueError as e:
            out.append((BAD, f"DP_VAPID_PRIVATE не читается ({e}): push не уйдёт ни одному телефону"))
    if stand and _host(base_url) == LIVE_HOST:
        out.append((WARN, f"DP_PUSH_STAND={stand} при боевом DP_BASE_URL={base_url}: стенд push только для "
                          "тестов — подписка на его адрес прошла бы мимо списка служб; строка должна быть пустой"))
    return out


def vapid_new(current: str, force: bool) -> tuple[int, list[str]]:
    """(код выхода, строки) команды `vapid`: при живом ключе без --force — отказ, пары нет."""
    warn = ("новая пара ключей молча гасит подписки всех телефонов: каждому придётся включить "
            "уведомления заново")
    if current and not force:
        return 1, [f"DP_VAPID_PRIVATE уже задан — новой пары нет: {warn}.",
                   "Если ключ потерян или раскрыт: python -m app.tools vapid --force"]
    private, public = push.generate()
    lines = [f"Внимание: {warn}."] if current else []
    lines += ["строка для cloud.env (закрытый ключ, в репозиторий и письма не попадает):",
              f"DP_VAPID_PRIVATE={private}",
              f"открытый ключ (его видят браузеры): {public}"]
    return 0, lines


def _integrity(dbp: pathlib.Path) -> str:
    """integrity_check живой базы обычным соединением: WAL и открытый сервер не мешают."""
    try:
        con = sqlite3.connect(dbp, timeout=10)
        try:
            return con.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        return f"не база: {e}"


# ---------- перевыдача файлов ----------


REISSUE_WHY = "перевыдача: права в файле"
REISSUE_WHO = "tools"


def reissue_due(con: sqlite3.Connection, now: datetime) -> list[tuple[sqlite3.Row, dict, dict]]:
    """(клиника, права последнего файла, права выдачи сейчас) — где они разошлись. Отозванные,
    архивные и скрытые заявки — мимо; файл с прошедшей льготой — мимо: перевыдачи ему нет."""
    soon = now + timedelta(seconds=revoke.REVOKE_SECONDS)
    out = []
    for c in con.execute("SELECT * FROM clinics WHERE revoked_at IS NULL AND archived_at IS NULL "
                         "AND declined_at IS NULL ORDER BY created_at, rowid").fetchall():
        last = con.execute("SELECT * FROM issues WHERE clinic_id=? ORDER BY seq DESC LIMIT 1", (c["id"],)).fetchone()
        if last is None or db.parse_ts(last["grace_until"]) <= soon:
            continue
        claim = license.claim_of(last)
        sub = con.execute("SELECT * FROM subscriptions WHERE clinic_id=?", (c["id"],)).fetchone()
        # выдача считает по подписке с планом выдаваемого файла — здесь им станет план последнего
        will = license.features({**(dict(sub) if sub else {}), "plan": claim["plan"]},
                                db.parse_ts(last["grace_until"]), now)
        was = claim.get("features") or {}
        if was != will:
            out.append((c, was, will))
    return out


def reissue(apply: bool, now: datetime | None = None) -> list[str]:
    """Строки отчёта команды `reissue`; с `apply` — и выдача, одной транзакцией."""
    now = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    lines = []
    with db.connect(immediate=True) as con:
        due = reissue_due(con, now)
        for c, was, will in due:
            seq = payments.reissue(con, c, REISSUE_WHY, REISSUE_WHO) if apply else 0
            lines.append(f"{c['id']} {c['name']}: {license.rights(was)} → {license.rights(will)}"
                         + (f" — файл {seq}" if seq else (" — файл не выдан" if apply else "")))
    lines.append(f"{'выдано' if apply else 'к перевыдаче'}: {len(due)}"
                 + ("" if apply or not due else " (выдать — с --apply)"))
    return lines


def telefoane_verifica() -> int:
    """Базу и половины PIN вернули вместе, расхождения не видно: закрыть телефоны до полного списка людей → у скольких клиник."""
    db.init()
    with db.connect(immediate=True) as con:
        jumatati.verifica(con)
        con.execute("UPDATE copii_meta SET pas=pas+1")
        jumatati.verifica(con)
        return con.execute("SELECT count(*) FROM copii WHERE verif=1").fetchone()[0]


# ---------- командная строка ----------


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hash-password")
    h.add_argument("password", nargs="?")
    g = sub.add_parser("keygen")
    g.add_argument("--kid", required=True, help="имя ключа, например 2026a")
    g.add_argument("--out", required=True, help="куда положить PEM")
    g.add_argument("--bits", type=int, default=3072)
    sub.add_parser("pubkey", help="строка для KEYS программы — по ключу DP_LICENSE_KEY")
    sub.add_parser("check", help="окружение готово к работе?")
    b = sub.add_parser("backup", help="согласованная копия базы")
    b.add_argument("--dir", required=True, help="папка копий")
    b.add_argument("--keep", type=int, default=30, help="сколько дней хранить копии (0 — все)")
    v = sub.add_parser("verify-backup", help="проверить копию: целостность, схема, подписи")
    v.add_argument("file")
    d = sub.add_parser("drill", help="учение: поднять сервер на копии в чистой папке")
    d.add_argument("file")
    r = sub.add_parser("reissue", help="файлы с устаревшими правами (features): список, с --apply — выдать")
    r.add_argument("--apply", action="store_true", help="выдать новые файлы (без него — только список)")
    w = sub.add_parser("vapid", help="ключ уведомлений на телефон: строка DP_VAPID_PRIVATE для cloud.env")
    w.add_argument("--force", action="store_true", help="новая пара и при живом ключе (гасит все подписки)")
    p = sub.add_parser("phones-off", help="отключить телефоны сотрудников (взлом сервера): одной клиники или всех; без --apply — только счёт")
    who = p.add_mutually_exclusive_group(required=True)
    who.add_argument("--clinic", help="номер клиники")
    who.add_argument("--all", action="store_true", help="у всех клиник")
    p.add_argument("--apply", action="store_true", help="отключить: подключать придётся заново, программы сменят ключи")
    sub.add_parser("telefoane-verifica", help="сервер вернули из образа диска: телефоны закрыты, пока программа не пришлёт список людей")
    z = sub.add_parser("depozit-baza", help="чьей базе служит второй сервер; с --apply — отдать его этой")
    z.add_argument("--apply", action="store_true", help="перейти к этой базе: копии, которых в ней нет, ежечасная задача сотрёт")
    a = ap.parse_args(argv)

    if a.cmd == "hash-password":
        pw = a.password or getpass.getpass("Пароль администратора: ")
        print(auth.make_hash(pw))
        return 0
    if a.cmd == "keygen":
        pem, n, e = keys.generate(a.bits)
        out = pathlib.Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(pem)
        print(f"приватный ключ: {out} (0600)")
        print("строка для KEYS в bot/app/core/rsa_verify.py:")
        print(keys.public_snippet(a.kid, n, e))
        return 0
    if a.cmd == "pubkey":
        if not config.LICENSE_KEY:
            print("DP_LICENSE_KEY пуст: ключа нет (python -m app.tools keygen)")
            return 1
        try:
            k = keys.load(config.LICENSE_KEY, config.LICENSE_KID)
        except (OSError, ValueError, KeyError) as e:
            print(f"ключ выдачи не прочитан: {e!r}")
            return 1
        print("строка для KEYS в bot/app/core/rsa_verify.py:")
        print(keys.public_snippet(k.kid, k.n, k.e))
        return 0
    if a.cmd == "check":
        rows = check()
        for level, line in rows:
            print(f"{level:>2} {line}")
        bad = sum(1 for level, _ in rows if level == BAD)
        print("готово к работе" if not bad else f"не готово: {bad} препятств.")
        return 1 if bad else 0
    if a.cmd == "backup":
        try:
            p = backup(config.DB_PATH, pathlib.Path(a.dir), a.keep)
        except (OSError, RuntimeError, sqlite3.Error) as e:
            print(f"бэкап не сделан: {e}")
            return 1
        print(f"копия: {p} ({p.stat().st_size} байт)")
        return 0
    if a.cmd == "verify-backup":
        rep = verify_backup(pathlib.Path(a.file), _key_or_none())
        for line in report_lines(rep):
            print(line)
        ok = backup_ok(rep)
        print("копия годится" if ok else "копия НЕ годится")
        return 0 if ok else 1
    if a.cmd == "drill":
        ok, lines = drill(pathlib.Path(a.file))
        for line in lines:
            print(line)
        print("учение: OK" if ok else "учение: ПРОВАЛ")
        return 0 if ok else 1
    if a.cmd == "vapid":
        code, lines = vapid_new(config.VAPID_PRIVATE, a.force)
        for line in lines:
            print(line)
        return code
    if a.cmd == "reissue":
        if a.apply and license.key() is None:
            print("DP_LICENSE_KEY пуст: подписать нечем")
            return 1
        db.init()
        for line in reissue(a.apply):
            print(line)
        return 0
    if a.cmd == "depozit-baza":
        code, lines = depozit_baza(a.apply)
        for line in lines:
            print(line)
        return code
    if a.cmd == "telefoane-verifica":
        print(f"телефоны закрыты до списка из программы, клиник: {telefoane_verifica()}")
        return 0
    if a.cmd == "phones-off":
        db.init()
        with db.connect(immediate=True) as con:
            if a.clinic and con.execute("SELECT 1 FROM clinics WHERE id=?", (a.clinic,)).fetchone() is None:
                print("клиники нет")
                return 1
            n = (phones.opreste_tot(con, a.clinic, datetime.now(timezone.utc)) if a.apply else
                 con.execute("SELECT count(*) FROM phones WHERE off_at IS NULL AND (?1 IS NULL OR clinic_id=?1)", (a.clinic,)).fetchone()[0])
        print(f"телефонов отключено: {n}" if a.apply else f"телефонов подключено: {n}; отключить — с --apply")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
