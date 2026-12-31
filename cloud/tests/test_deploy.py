"""Прод: копия базы и учение по DEPLOY.md (файл лицензии из копии — байт в байт), окружение, файлы развёртывания."""
import ast
import contextlib
import importlib
import io
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from harness import CLOUD, FIX, ROOT, Client, Result, Server, cid_from, free_port

sys.path.insert(0, str(CLOUD))
from app.auth import make_hash  # noqa: E402
from app.config import TEL_URL  # noqa: E402
from app import config, push, tools  # noqa: E402 — пара ключей из вывода `tools vapid`

DEPLOY = CLOUD / "deploy"


def _tools(s: Server, *args, env: dict | None = None) -> tuple[int, str]:
    p = subprocess.run([sys.executable, "-m", "app.tools", *args], cwd=str(CLOUD), env=env or s.env,
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    return p.returncode, p.stdout + p.stderr


_SIZE_UNITS = {"B": 1, "KB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3, "KIB": 1024, "MIB": 1024 ** 2, "GIB": 1024 ** 3}


def _caddy_bytes(value: str) -> int:
    """Размер так, как его читает Caddy (go-humanize): KB и MB десятичные, KiB и MiB двоичные."""
    m = re.fullmatch(r"(\d+)([A-Za-z]*)", value)
    return int(m.group(1)) * _SIZE_UNITS[(m.group(2) or "B").upper()]


def _caddy_limits(caddy: str) -> tuple[dict, int | None]:
    """→ ({адрес: предел тела} по блокам handle с именованным matcher'ом пути, предел остальных адресов)."""
    paths = {name: rest.split() for name, rest in re.findall(r"^\s*@(\w+)\s+path\s+(.+)$", caddy, re.M)}
    named, rest = {}, None
    for _indent, matcher, body in re.findall(r"^([ \t]+)handle(?: @(\w+))? \{\n(.*?)^\1\}", caddy, re.M | re.S):
        size = re.search(r"^\s*max_size\s+(\S+)", body, re.M)
        if size is None:
            continue
        if matcher:
            named.update(dict.fromkeys(paths.get(matcher, []), _caddy_bytes(size.group(1))))
        else:
            rest = _caddy_bytes(size.group(1))
    return named, rest


def _app_uploads() -> dict:
    """Маршруты, читающие тело сами (`request.stream()` — у себя или в помощнике модуля), по исходникам:
    → {адрес: сколько байт тела приложение дочитывает, прежде чем ответить «файл велик»}."""
    found = {}
    for src in sorted((CLOUD / "app").glob("routes_*.py")):
        tree = ast.parse(src.read_text(encoding="utf-8"))
        funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

        def reads(fn) -> list:
            """Функции, чьё чтение тела исполняет fn: она сама и помощники модуля, которых она зовёт."""
            calls = {c.func.id for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
            chain = [fn] + [funcs[name] for name in sorted(calls & set(funcs))]
            return [f for f in chain if any(isinstance(c, ast.Attribute) and c.attr == "stream" for c in ast.walk(f))]

        def drains(fn) -> list:
            out = []
            for node in ast.walk(fn):
                if not isinstance(node, ast.Assign):
                    continue
                target, value = node.targets[0], node.value
                pairs = zip(target.elts, value.elts) if isinstance(target, ast.Tuple) else [(target, value)]
                out += [eval(compile(ast.Expression(v), "<drain>", "eval"), {"__builtins__": {}})
                        for t, v in pairs if isinstance(t, ast.Name) and t.id == "drain"]
            return out

        for fn in funcs.values():
            for dec in fn.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr == "post"):
                    continue
                readers = reads(fn)
                if readers:
                    found[dec.args[0].value] = max(d for f in readers for d in drains(f))
    return found


def suite_backup(res: Result) -> None:
    keep = pathlib.Path(tempfile.mkdtemp(prefix="dp_restore_"))
    try:
        with Server() as s:
            c = Client(s.url).login()
            cid = cid_from(c.post("/admin/clinics", name="Clinica Backup", idno="1234567890122",
                                  email="backup@example.md").location)
            c.post(f"/admin/clinics/{cid}/issue", kind="trial")
            original = c.get(f"/admin/clinics/{cid}/issues/1/license.json").body
            bdir = s.dir / "backups"
            rc, out = _tools(s, "backup", "--dir", str(bdir), "--keep", "30")
            res.ok("копия живой базы под работающим сервером: код 0", rc == 0 and "копия:" in out, out[-300:])
            files = sorted(bdir.glob("cloud-*.db"))
            res.check("одна копия, один файл — без -wal/-shm рядом", [p.suffix for p in bdir.iterdir()], [".db"])
            rc, out = _tools(s, "verify-backup", str(files[0]))
            res.ok("проверка копии: целостность, схема, счётчики, подпись выдачи",
                   rc == 0 and "целостность: ok" in out and "клиник 1, выдач 1, платежей 0" in out
                   and "ok 1, битых 0" in out and "копия годится" in out, out)
            bad = s.dir / "bad.db"
            shutil.copyfile(files[0], bad)
            con = sqlite3.connect(bad)
            con.execute("UPDATE issues SET sig = substr(sig, 1, 10) || 'AAAA' || substr(sig, 15)")
            con.commit()
            con.close()
            rc, out = _tools(s, "verify-backup", str(bad))
            res.ok("подпись выдачи подменена — копия не годится", rc == 1 and "битых 1" in out and "НЕ годится" in out, out)
            trunc = s.dir / "trunc.db"
            trunc.write_bytes(files[0].read_bytes()[:1000])
            rc, out = _tools(s, "verify-backup", str(trunc))
            res.ok("обрезанный файл — не годится", rc == 1 and "НЕ годится" in out, out)
            rc, out = _tools(s, "verify-backup", str(s.dir / "нет-такого.db"))
            res.check("нет файла — код 1", rc, 1)
            day = lambda n: f"cloud-{datetime.now(timezone.utc) - timedelta(days=n):%Y%m%d}-053500.db"      # noqa: E731
            for n in (29, 32, 60):
                shutil.copyfile(files[0], bdir / day(n))
            for _ in range(3):
                _tools(s, "backup", "--dir", str(bdir), "--keep", "30")
            left = {p.name for p in bdir.glob("cloud-*.db")}
            res.check("строка из cron: старше 30 дней удалены, прочие целы", ([day(n) in left for n in (29, 32, 60)], len(left)), ([True, False, False], 5))
            last = sorted(bdir.glob("cloud-*.db"))[-1]
            rc, out = _tools(s, "drill", str(last))
            res.ok("учение командой: сервер поднялся на копии, /health и вход",
                   rc == 0 and "учение: OK" in out and "/health 200" in out and "страница входа 200" in out, out)
            rc, out = _tools(s, "drill", str(bad))
            res.ok("учение на негодной копии — провал словами", rc == 1 and "не годится" in out, out)
            shutil.copyfile(last, keep / "cloud.db")
        # «чистая машина»: новый сервер, другая папка, та же копия
        with Server(env={"DP_CLOUD_DB": str(keep / "cloud.db")}) as s2:
            c2 = Client(s2.url).login()
            res.ok("восстановленный сервер: клиника на месте", "Clinica Backup" in c2.get("/admin").body)
            res.check("файл лицензии из копии — байт в байт",
                      c2.get(f"/admin/clinics/{cid}/issues/1/license.json").body, original)
            r = c2.post(f"/admin/clinics/{cid}/issue", kind="trial", reason="после восстановления")
            res.check("выдача продолжается с seq 2", r.location, f"/admin/clinics/{cid}?msg=issued")
            res.check("второй файл на месте", c2.get(f"/admin/clinics/{cid}/issues/2/license.json").status, 200)
    finally:
        shutil.rmtree(keep, ignore_errors=True)


def suite_check(res: Result) -> None:
    with Server() as s:
        rc, out = _tools(s, "check")
        res.ok("тестовое окружение: готово; ключ JSON и сухой прогон — предупреждениями",
               rc == 0 and "готово к работе" in out and "ключ в JSON" in out and "сухой прогон" in out
               and "целостность ok" in out, out)
        env = dict(s.env)
        env.update({"DP_ADMIN_HASH": "", "DP_LICENSE_KEY": "", "DP_MAIL_OUTBOX": "", "DP_SECRET": ""})
        rc, out = _tools(s, "check", env=env)
        res.ok("пустое окружение: три препятствия названы, секрет — предупреждением",
               rc == 1 and "не готово: 3" in out and "DP_LICENSE_KEY пуст" in out
               and "DP_ADMIN_HASH пуст" in out and "отправлять некуда" in out and "DP_SECRET пуст" in out, out)
        env = dict(s.env)
        env["DP_ADMIN_HASH"] = make_hash("", iters=1000)
        rc, out = _tools(s, "check", env=env)
        res.ok("хеш пустого пароля — препятствие", rc == 1 and "ПУСТОГО" in out, out)
        env = dict(s.env)
        env["DP_ADMIN_HASH"] = "md5$abc"
        rc, out = _tools(s, "check", env=env)
        res.ok("чужой формат хеша — препятствие", rc == 1 and "не похож" in out, out)
        env = dict(s.env)
        env.update({"DP_SMTP_HOST": "127.0.0.1", "DP_SMTP_PORT": str(free_port())})
        rc, out = _tools(s, "check", env=env)
        res.ok("SMTP не отвечает — препятствие", rc == 1 and "не отвечает" in out, out)
        env = dict(s.env)
        env.update({"DP_BASE_URL": "https://cloud.dentpilot.md", "DP_SECURE_COOKIES": "0"})
        rc, out = _tools(s, "check", env=env)
        res.ok("https без secure-куки — предупреждение, не препятствие", rc == 0 and "DP_SECURE_COOKIES" in out, out)
        env = dict(s.env)
        env["DP_LICENSE_KEY"] = str(s.dir / "нет.pem")
        rc, out = _tools(s, "check", env=env)
        res.ok("ключ не читается — препятствие", rc == 1 and "не прочитан" in out, out)
        # отметка вывоза копий: нет — предупреждение; свежая — ok; старая — предупреждение
        rc, out = _tools(s, "check")
        res.ok("без отметки вывоза — предупреждение про pull-backups.ps1",
               rc == 0 and "ни разу не вывозили" in out and "pull-backups.ps1" in out, out)
        marker = s.dir / "last-pull"
        from datetime import datetime, timedelta, timezone
        marker.write_text(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), encoding="utf-8")
        rc, out = _tools(s, "check")
        res.ok("свежая отметка — ok", rc == 0 and "ok копии вывезены с сервера 0 дн." in out, out)
        marker.write_text((datetime.now(timezone.utc) - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                          encoding="utf-8")
        rc, out = _tools(s, "check")
        res.ok("отметке 5 дней — предупреждение, не препятствие",
               rc == 0 and "5 дн. назад" in out and "не выходил на связь" in out, out)
        marker.write_text("вчера", encoding="utf-8")
        rc, out = _tools(s, "check")
        res.ok("отметка не дата — предупреждение словами", rc == 0 and "не читается" in out, out)
        marker.unlink()
        # pubkey: строка для программы по ключу сервера — и ни одного числа приватной части
        key = json.loads((FIX / "test-key.json").read_text(encoding="utf-8"))
        rc, out = _tools(s, "pubkey")
        m = re.search(r'"([a-z0-9-]+)": \(int\("([0-9a-f]+)", 16\), (\d+)\),', out)
        res.ok("pubkey: строка KEYS того же ключа, приватного в выводе нет",
               rc == 0 and bool(m) and m.group(1) == key["kid"] and int(m.group(2), 16) == int(key["n"], 16)
               and int(m.group(3)) == int(key["e"])
               and all(f"{int(key[x], 16):x}" not in out for x in ("d", "p", "q")), out)
        env = dict(s.env)
        env["DP_LICENSE_KEY"] = ""
        rc, out = _tools(s, "pubkey", env=env)
        res.ok("pubkey без ключа — код 1 и совет keygen", rc == 1 and "keygen" in out, out)
        _check_push(res, s)


def _vapid_line(out: str) -> str:
    m = re.search(r"^DP_VAPID_PRIVATE=([A-Za-z0-9_-]+)$", out, re.M)
    return m.group(1) if m else ""


def _check_push(res: Result, s: Server) -> None:
    """Уведомления на телефон: `check` о ключе и стенде, `vapid` — пара один раз, при живом ключе отказ."""
    rc, out = _tools(s, "check")
    res.ok("check без ключа VAPID: «push выключен» — предупреждение, не препятствие",
           rc == 0 and any(ln.strip().startswith("⚠") and "push выключен" in ln for ln in out.splitlines()), out)
    rc, out = _tools(s, "vapid")
    private = _vapid_line(out)
    public = re.search(r"открытый ключ \(его видят браузеры\): ([A-Za-z0-9_-]+)$", out, re.M)
    res.ok("vapid без ключа: строка для cloud.env и открытый ключ той же пары",
           rc == 0 and len(private) == 43 and public is not None
           and push.public_of(push.load_key(private)) == public.group(1) and len(public.group(1)) == 87, out)
    env = dict(s.env)
    env["DP_VAPID_PRIVATE"] = private
    rc, out = _tools(s, "check", env=env)
    res.ok("check с ключом: ok и первые 8 знаков открытого",
           rc == 0 and public is not None and f"ok push: ключ VAPID есть, открытый {public.group(1)[:8]}…" in out, out)
    rc, out = _tools(s, "vapid", env=env)
    res.ok("vapid при живом ключе — отказ (код 1), новой пары нет: она погасила бы подписки телефонов",
           rc == 1 and not _vapid_line(out) and "гасит подписки" in out and "--force" in out, out)
    rc, out = _tools(s, "vapid", "--force", env=env)
    res.ok("vapid --force — новая пара с тем же предупреждением",
           rc == 0 and _vapid_line(out) not in ("", private) and "гасит подписки" in out, out)
    env["DP_VAPID_PRIVATE"] = "не-ключ"
    rc, out = _tools(s, "check", env=env)
    res.ok("ключ VAPID не читается — препятствие", rc == 1 and "DP_VAPID_PRIVATE не читается" in out, out)
    env = dict(s.env)
    env.update({"DP_PUSH_STAND": "http://127.0.0.1:9", "DP_BASE_URL": "https://cloud.dentpilot.md"})
    rc, out = _tools(s, "check", env=env)
    res.ok("стенд push при боевом адресе — предупреждение, не «ok»",
           any(ln.strip().startswith("⚠") and "DP_PUSH_STAND" in ln and "боевом" in ln for ln in out.splitlines())
           and not any(ln.strip().startswith("ok") and "DP_PUSH_STAND" in ln for ln in out.splitlines()), out)
    env["DP_BASE_URL"] = s.env.get("DP_BASE_URL", "http://127.0.0.1:8090")
    rc, out = _tools(s, "check", env=env)
    res.ok("стенд push у машины разработчика — без этого предупреждения", "DP_PUSH_STAND" not in out, out)


def suite_vechi(res: Result, pull: str) -> None:
    """Срок копий базы на ПК — 30 дней по дате в имени; половины PIN и карточки с сервера не увозит никто."""
    res.check("pull-backups.ps1: срок — 30 дней, и считается он по обоим спискам", (re.search(r"\$KeepDays\s*=\s*(\d+)", pull).group(1), pull.count("([datetime]::UtcNow) $KeepDays")), ("30", 2))
    takes = [ln for ln in (pull + (DEPLOY / "backup.sh").read_text(encoding="utf-8")).splitlines() if re.match(r"\s*(scp|rclone|if \[.*|elif \[.*)\b", ln)]
    res.ok("якорь: строки вывоза нашлись", len(takes) >= 4, str(takes))
    res.check("jumatati.db и папка depozit с сервера не уезжают", [ln for ln in pull.splitlines() if re.search(r"jumatati|depozit", ln)]
              + [ln for ln in takes if re.search(r"/data/?\s|/data/\*|\*\.db(?!\")", ln)], [])
    body = re.search(r"^function Get-OldCopies.*?^\}\n", pull.replace("\r\n", "\n"), re.M | re.S)
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if not res.ok("якорь: функция срока нашлась", body is not None) or shell is None:
        print("    ПРОПУСК: PowerShell нет — срок копий не исполнен")
        return

    def old(*names: str) -> list[str]:
        with tempfile.TemporaryDirectory(prefix="dp_pull_") as d:
            f = pathlib.Path(d, "old.ps1")
            f.write_text(body.group(0) + "$now = [datetime]::SpecifyKind([datetime]'2026-12-31T12:00:00', 'Utc')\nGet-OldCopies @("
                         + ",".join(f"'{n}'" for n in names) + ") $now 30\n", encoding="utf-8-sig")
            p = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(f)], capture_output=True, text=True, timeout=60)
            return (p.stdout + p.stderr).split()
    many = [f"cloud-20261231-05350{n}.db" for n in range(10)] * 1
    res.check("старше 30 дней — удалить, ровно в срок и моложе — оставить, сколько бы их ни было",
              old("cloud-20261122-053500.db", "cloud-20261201-115959.db", "cloud-20261201-120000.db", *many), ["cloud-20261122-053500.db", "cloud-20261201-115959.db"])
    res.check("вторая копия той же секунды — по той же дате, чужое имя не трогать", old("cloud-20261122-053500-1.db", "cloud-vechi.db", "cloud-20261231-053500.db"), ["cloud-20261122-053500-1.db"])
    res.check("самая свежая остаётся, даже просроченная", old("cloud-20261001-053500.db", "cloud-20261002-053500.db"), ["cloud-20261001-053500.db"])


# вместо сервера: каждый вызов считается, вызов номер {n} отвечает как оборванная связь
_PULL_STAND = """
$global:calls = 0; $global:fara = 0
function Reply($all) {{
    $global:calls++
    if (($all -join ' ') -notmatch 'ConnectTimeout=\\d+ .*ServerAliveInterval=\\d+ .*ServerAliveCountMax=\\d+') {{ $global:fara++ }}
    $global:LASTEXITCODE = if ($global:calls -eq {n}) {{ 255 }} else {{ 0 }}
    $global:LASTEXITCODE -eq 0
}}
function ssh {{ if (Reply $args) {{ switch -Wildcard ($args[-1]) {{ 'ls *' {{ '/x/cloud-20991231-053500.db' }} 'stat *' {{ '/x/cloud-20991231-053500.db 3' }} }} }} }}
function scp {{ if ((Reply $args) -and $args[-1] -notlike '*contracts') {{ [IO.File]::WriteAllText($args[-1], 'abc') }} }}
$out = & '{script}' -Destination '{box}' -CloudDir '{box}' -Server 'stand.invalid'
"$out|calls=$global:calls|fara=$global:fara"
"""


def suite_pull(res: Result) -> None:
    """Вывоз на ПК: связь оборвалась на любом вызове — строка «ОШИБКА», а не молчание и не «готово»."""
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if shell is None:
        print("    ПРОПУСК: PowerShell нет — вывоз не исполнен")
        return

    def go(n: int) -> str:
        with tempfile.TemporaryDirectory(prefix="dp_vyvoz_") as d:
            box, f = pathlib.Path(d, "copii"), pathlib.Path(d, "stand.ps1")
            f.write_text(_PULL_STAND.format(n=n, script=DEPLOY / "pull-backups.ps1", box=box), encoding="utf-8-sig")
            subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", f"& '{f}' | Out-File -Encoding utf8 '{pathlib.Path(d, 'out')}'"],
                           capture_output=True, timeout=60)
            return (box / "pull.log").read_text(encoding="utf-8-sig") + pathlib.Path(d, "out").read_text(encoding="utf-8-sig")
    good = go(0)
    if not res.ok("якорь: без обрыва вывоз доходит до «готово», вызовов восемь", "готово: новых 1" in good and "ОШИБКА" not in good and "calls=8|" in good, good):
        return
    res.ok("срок стоит у каждого вызова", "fara=0" in good, good)
    said = [go(n) for n in range(1, 9)]
    res.check("обрыв на любом из восьми вызовов — «ОШИБКА» и конец", [n for n, x in enumerate(said, 1) if x.count("ОШИБКА") < 1 or "готово" in x], [])


def suite_termen(res: Result) -> None:
    """Срок копий базы на сервере считается по дате в имени, не по штукам."""
    now = datetime(2026, 12, 31, 12, tzinfo=timezone.utc)
    old = lambda *names: tools.vechi(list(names), now, 30)      # noqa: E731
    many = [f"cloud-20261231-05{n:02}00.db" for n in range(40)]
    res.check("ровно в срок и моложе — оставить, сколько бы их ни было", old("cloud-20261122-053500.db", "cloud-20261201-115959.db", "cloud-20261201-120000.db", *many),
              ["cloud-20261122-053500.db", "cloud-20261201-115959.db"])
    res.check("самая свежая остаётся, даже просроченная", old("cloud-20261002-053500.db", "cloud-20261001-053500.db"), ["cloud-20261001-053500.db"])
    res.check("чужое имя не трогать, вторая копия той же секунды — по той же дате",
              old("cloud-vechi.db", "cloud-20269999-000000.db", "cloud.db", "cloud-20261122-053500.db-wal", "cloud-20261122-053500-1.db", many[0]), ["cloud-20261122-053500-1.db"])


def suite_disc(res: Result) -> None:
    """Сервер вернули: из образа диска — отключённый телефон закрыт; из копии базы — оставшийся журнал её не портит."""
    from app import db, jumatati
    from test_oameni import NOW, T1, _real, _row, _with, om_row, phones, send, tel
    with _real() as ((_, a, sa), (ob, b, sb)):
        ask = lambda: (_with(lambda con: tel(con, sa, a)), _with(lambda con: tel(con, sb, b)))      # noqa: E731
        both = [pathlib.Path(config.DB_PATH), pathlib.Path(jumatati._path())]
        disc = {p: p.read_bytes() for p in both}
        _with(lambda con: phones.phone_off(con, _row(con), {"id": a}, NOW))
        res.check("якорь: телефон отключён", ask(), ("phone_off", "prima"))
        for p, raw in disc.items():
            for tail in ("-wal", "-shm"):
                pathlib.Path(f"{p}{tail}").unlink(missing_ok=True)
            p.write_bytes(raw)
        db.init()
        res.check("якорь: диск вернули целиком — отключённый снова открыт", ask(), ("prima", "prima"))
        with contextlib.redirect_stdout(io.StringIO()) as said:
            code = tools.main(["telefoane-verifica"])
        res.check("telefoane-verifica: закрыты все, стирать никому не велено", (code, "клиник: 1" in said.getvalue(), ask()), (0, True, ("se_verifica", "se_verifica")))
        db.init()
        res.check("и после старта сервера закрыты", ask(), ("se_verifica", "se_verifica"))
        _with(lambda con: send(con, om_row(ob, [T1], [b])))
        res.check("программа прислала список: живой открыт, отключённый отключён", ask(), ("phone_off", "prima"))

    doc = (CLOUD / "DEPLOY.md").read_text(encoding="utf-8")
    block = re.search(r"```\ndocker compose down\n(.*?)```", doc, re.S)
    steps = block.group(1).splitlines() if block else []
    if not res.ok("якорь: шаги восстановления нашлись", any(x.startswith("cp ") for x in steps), str(steps)):
        return
    at = lambda what: next((i for i, x in enumerate(steps) if what in x), 99)      # noqa: E731
    head, rest = doc.split("```\ndocker compose down\n", 1)
    res.ok("DEPLOY.md: уборку карточек останавливают раньше первой команды, на вернувшейся машине тоже",
           "`crontab -e`, `#` перед строкой `app.jobs cards`" in head.split("**Учение на чистой машине**")[-1] and "`app.jobs cards` и:\n\n```\ndocker compose stop cloud" in rest)
    res.ok("DEPLOY.md: о копии, которая молча не вернулась, сказано", "копия молча не вернулась" in rest.split("⚠️ **Машину вернули")[0])
    res.ok("DEPLOY.md: телефоны закрывают до запуска сервера", at("telefoane-verifica") < at("up -d") < 99, str(steps))
    with tempfile.TemporaryDirectory(prefix="dp_wal_", ignore_cleanup_errors=True) as d:
        data = pathlib.Path(d)
        live, copy = data / "cloud.db", data / "copie.db"

        def fill(con, start: int, n: int) -> None:
            con.executemany("INSERT INTO t VALUES(?, ?)", [(f"k{i:05}", "x" * 200) for i in range(start, start + n)])
            con.commit()
        with contextlib.closing(sqlite3.connect(live)) as con:
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("CREATE TABLE t(k TEXT PRIMARY KEY, v TEXT)")
            fill(con, 0, 50)
        shutil.copyfile(live, copy)
        with contextlib.closing(sqlite3.connect(live)) as con:
            fill(con, 50, 500)
        with contextlib.closing(sqlite3.connect(live)) as con:
            fill(con, 550, 300)
            tails = {t: pathlib.Path(f"{live}{t}").read_bytes() for t in ("-wal", "-shm")}
        res.ok("якорь: сервер упал посреди запроса, журнал остался", len(tails["-wal"]) > 0)
        for t, raw in tails.items():
            pathlib.Path(f"{live}{t}").write_bytes(raw)
        for step in steps:
            words = step.split()
            if words[:2] == ["rm", "-f"]:
                for w in words[2:]:
                    (data / pathlib.PurePosixPath(w).name).unlink(missing_ok=True)
            elif words[:1] == ["cp"]:
                shutil.copyfile(copy, data / pathlib.PurePosixPath(words[2]).name)
        try:
            with contextlib.closing(sqlite3.connect(live)) as con:
                got = con.execute("PRAGMA integrity_check").fetchone()[0], con.execute("SELECT count(*) FROM t").fetchone()[0]
        except sqlite3.DatabaseError as e:
            got = type(e).__name__, 0
        res.check("шаги DEPLOY.md поверх упавшего сервера дают ровно копию", got, ("ok", 50))


def suite_depozit(res: Result) -> None:
    """Второй сервер: снаружи — только подписанные двери и только с адреса первого; `check` называет, чего ему не хватает."""
    net = importlib.import_module("app.depozit_net")
    compose, caddy, readme = ((DEPLOY / "depozit" / n).read_text(encoding="utf-8") for n in ("docker-compose.yml", "Caddyfile", "README.md"))
    site = re.search(r"^\{\$DP_DEPOZIT_HOST\} \{\n(.*?)^\}", caddy, re.M | re.S)
    site = site.group(1) if site else ""
    res.ok("Caddyfile: к службе — только с адреса первого сервера и только в её двери",
           f"\t@cloud {{\n\t\tremote_ip {{$DP_CLOUD_IP}}\n\t\tpath {net.PREFIX}*\n\t}}\n\thandle @cloud {{" in site and caddy.count("reverse_proxy") == 1
           and re.search(r'^\thandle \{\n\t\trespond "" 404\n\t\}', site, re.M) is not None, site)
    res.check("Caddyfile: предел тела — тот, что читает служба", [_caddy_bytes(x) for x in re.findall(r"max_size (\S+)", caddy)], [net.BODY_MAX])
    res.check("Caddyfile: подпись и имя копии в журнал ошибок не идут", [f"request>headers>{h} delete" in caddy for h in (net.SEMN, net.LOC)], [True] * 2)
    srv = compose.split("  caddy:")[0]
    port = re.search(r'"--port", "(\d+)"', srv).group(1)
    res.ok("compose: порт службы наружу не публикуется, Caddy ходит на него", "ports:" not in srv and f"reverse_proxy depozit:{port}" in caddy, srv)
    res.ok("compose: процесс один — принятые числа помнит он", "app.depozit_srv:app" in srv and "--workers" not in srv and "WEB_CONCURRENCY" not in srv)
    limits = {}
    for name, text in (("первый", (DEPLOY / "docker-compose.yml").read_text(encoding="utf-8")), ("второй", compose)):
        for svc in re.split(r"^  (?=[a-z]+:\n)", text.split("\nservices:\n")[1].split("\nvolumes:\n")[0], flags=re.M)[1:]:
            got = re.search(r'^    logging:\n      driver: json-file\n      options:\n        max-size: "(\d+m)"\n        max-file: "(\d+)"$', svc, re.M)
            limits[name, svc.split(":")[0]] = got.groups() if got else None
    res.check("compose: предел журнала у каждой службы, у Caddy — как у соседа", limits,
              {("первый", "cloud"): ("50m", "5"), ("первый", "caddy"): ("50m", "5"), ("второй", "depozit"): ("10m", "3"), ("второй", "caddy"): ("10m", "3")})
    asked = set(re.findall(r"\$\{(DP_[A-Z_]+):\?", compose))
    res.check("compose: без имени, адреса и секрета не стартует, README их называет", (asked, {n for n in asked if n + "=" in readme}),
              ({"DP_DEPOZIT_HOST", "DP_CLOUD_IP", "DP_DEPOZIT_SECRET"},) * 2)
    res.ok("compose: секрета облака и его ключей на втором сервере нет", not re.search(r"cloud\.env|/srv/keys|DP_LICENSE|DP_SECRET\b|env_file", re.sub(r"#.*", "", compose)))
    res.ok("адресов серверов в файлах нет", not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b", re.sub(r"127\.0\.0\.1|0\.0\.0\.0", "", compose + caddy + readme)))
    res.ok("README: DNS раньше Caddy, часы, проверка Caddyfile, `check`", all(x in readme for x in ("DNS only", "timedatectl", "caddy validate", "app.tools check", "semn")))
    res.ok("README: что второй сервер может и как сменить базу", "Стереть карточки с телефонов он может" in readme and "depozit-baza --apply" in readme and net.ALTA in readme)
    deploy_md = (CLOUD / "DEPLOY.md").read_text(encoding="utf-8")
    res.ok("DEPLOY.md: проба на копии стирает карточки, порядок второго сервера", "deploy/depozit/README.md" in deploy_md and "заведённые после снимка" in deploy_md.split("## 6.")[1].split("## 7.")[0])
    from test_depozit_srv import SECRET, Depozit
    with Server() as s:
        res.ok("check: второго сервера нет — ни слова о нём", "второй сервер" not in _tools(s, "check")[1])
        with sqlite3.connect(s.dir / "cloud.db") as con:
            con.execute("PRAGMA foreign_keys=OFF")
            con.execute("INSERT INTO copii(clinic_id, loc, kid, stare) VALUES('c_x', '2-" + "a" * 32 + "', 'k', 'la_zi')")
        con.close()
        rc, out = _tools(s, "backup", "--dir", str(s.dir / "copie"))
        made = next((s.dir / "copie").glob("cloud-*.db"), None)
        seen = (
            "import json, pathlib, sys\nfrom app import tools\n"
            "def stop(*a, env, **kw):\n    print('ENV', json.dumps([env.get(x) for x in ('DP_DEPOZIT', 'DP_DEPOZIT_URL', 'DP_DEPOZIT_SECRET')]))\n    raise SystemExit(0)\n"
            "tools.subprocess.Popen = stop\ntools.drill(pathlib.Path(sys.argv[1]))")
        p = subprocess.run([sys.executable, "-c", seen, str(made)], cwd=str(CLOUD), capture_output=True, text=True, encoding="utf-8", timeout=120,
                           env={**s.env, "DP_DEPOZIT": str(s.dir / "viu"), "DP_DEPOZIT_URL": "https://depozit.exemplu.md", "DP_DEPOZIT_SECRET": "z" * 40})
        res.ok("drill: живых карточек не видит — ни рядом, ни на втором сервере", 'ENV ["", "", ""]' in p.stdout, out[-500:] + p.stdout[-500:] + p.stderr[-800:])
        rc, out = _tools(s, "check")
        res.ok("check: адрес пуст, а копии на втором — препятствие", rc == 1 and "копий на втором сервере 1" in out, out)
        dep = Depozit(s.dir / "dep" / "carduri")
        dep.box.parent.mkdir()
        say = lambda **over: next((ln.strip() for ln in _tools(s, "check", env={**s.env, **dep.env, **over})[1].splitlines() if "второй сервер" in ln or "DP_DEPOZIT_URL" in ln), "")      # noqa: E731
        try:
            silent = say()
            res.ok("check: служба не поднята — «не отвечает»", silent.startswith("✗") and "не отвечает" in silent, silent)
            dep.start()
            good = say()
            res.ok("check: отвечает — сколько копий там и в базе", good.startswith("ok") and "копий на нём 0, в базе 1" in good, good)
            bad = [say(DP_DEPOZIT_SECRET="x" * 40), say(DP_DEPOZIT_SECRET="scurt"), say(DP_DEPOZIT_URL="http://depozit.exemplu.md")]
            with sqlite3.connect(s.dir / "cloud.db") as con:
                con.execute("INSERT INTO copii(clinic_id, loc, kid, stare) VALUES('c_y', '1-" + "b" * 32 + "', 'k', 'la_zi')")
            con.close()
            left = next((ln.strip() for ln in _tools(s, "check", env={**s.env, **dep.env})[1].splitlines() if "на первом сервере" in ln), "")
            res.ok("check: копии, оставшиеся на первом сервере, названы", "на первом сервере: 1 " in left and "на первом сервере" not in good, left)
            res.check("check: секреты разные, секрет короток, адрес не https", [x[:1] + "/" + str(w in x) for x, w in zip(bad, ("секреты двух серверов разные", "короче", "не https"))], ["✗/True"] * 3)
            res.ok("check секрета не печатает", not any(SECRET in x or "x" * 40 in x for x in (silent, good, *bad)))
        finally:
            dep.close()


def suite_files(res: Result) -> None:
    config = (CLOUD / "app" / "config.py").read_text(encoding="utf-8")
    example = (DEPLOY / "cloud.env.example").read_text(encoding="utf-8")
    compose = (DEPLOY / "docker-compose.yml").read_text(encoding="utf-8")
    caddy = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
    unit = (DEPLOY / "dentpilot-cloud.service").read_text(encoding="utf-8")
    cron = (DEPLOY / "cron.example").read_text(encoding="utf-8")
    dockerfile = (CLOUD / "Dockerfile").read_text(encoding="utf-8")
    deploy_md = (CLOUD / "DEPLOY.md").read_text(encoding="utf-8")
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    ps1 = (DEPLOY / "run-windows.ps1").read_text(encoding="utf-8")

    in_config = set(re.findall(r'env\("(DP_[A-Z_]+)"', config))
    in_example = set(re.findall(r"^(DP_[A-Z_]+)=", example, re.M))
    res.check("cloud.env.example: каждая переменная config.py и ничего лишнего", in_example, in_config)
    res.ok("пример без значений секретов",
           all(re.search(rf"^{n}=\s*$", example, re.M)
               for n in ("DP_ADMIN_HASH", "DP_SECRET", "DP_SMTP_PASS", "DP_VAPID_PRIVATE")))
    res.ok("пример: стенд push пуст — на боевом сервере его нет",
           bool(re.search(r"^DP_PUSH_STAND=\s*$", example, re.M)))
    res.ok("пример без комментариев после значения (env_file их не срезает)",
           not re.search(r"^DP_[A-Z_]+=.*#", example, re.M))
    res.ok("compose: секреты только через env_file",
           "env_file: cloud.env" in compose and not re.search(r"DP_(ADMIN_HASH|SECRET|SMTP_PASS)", compose))
    res.ok("compose: порт сервера не публикуется, ключ только для чтения",
           not re.search(r'"?8090:8090"?', compose) and ":/srv/keys:ro" in compose)
    port = re.search(r'"--port", "(\d+)"', dockerfile).group(1)
    res.ok("Dockerfile, compose и Caddyfile — один порт",
           f'"--port", "{port}"' in compose and f"reverse_proxy cloud:{port}" in caddy
           and f"127.0.0.1:{port}" in unit)
    pips = re.findall(r"pip install[^\n]*", dockerfile)
    res.ok("Dockerfile ставит lock с хешами — версии, которые проверяет CI, а не свежие на день сборки",
           "COPY requirements.lock ." in dockerfile and bool(pips)
           and all("--require-hashes" in p and re.findall(r"-r (\S+)", p) == ["requirements.lock"] and "&&" not in p
                   for p in pips), str(pips))
    host = re.search(r'"DP_BASE_URL", "https://([^"]+)"', config).group(1)
    res.ok("Caddyfile: домен из умолчания DP_BASE_URL", host in caddy and host in example)
    # Referrer-Policy no-referrer шлёт Origin: null в POST обычной формы — 403 на каждую форму за Caddy (fetch() и
    # curl этого не воспроизводят); а Origin: null сервер обязан по-прежнему отвергать.
    policy = re.search(r"^\s*Referrer-Policy\s+(\S+)", caddy, re.M)
    res.ok("Caddyfile: Referrer-Policy не no-referrer (иначе Origin: null в формах → 403)",
           policy is not None and policy.group(1) != "no-referrer", policy.group(0) if policy else "нет строки")
    # Тесты идут без Caddy: предел тела в нём ниже того, что читает приложение, виден только клинике —
    # голой страницей 413 вместо слов кабинета «файл велик».
    uploads = _app_uploads()
    named, rest = _caddy_limits(caddy)
    res.ok("маршруты загрузки файла в исходниках нашлись", len(uploads) >= 2, str(uploads))
    res.check("Caddyfile: у пачки шифровок предел тела — ровно тот, что читает приложение",
              named.pop("/v1/app/copy/put", None), importlib.import_module("app.copii").PUT_BODY)
    res.check("Caddyfile: свой предел тела ровно у маршрутов загрузки файла", sorted(named), sorted(uploads))
    low = {path: (named.get(path), need) for path, need in uploads.items() if (named.get(path) or 0) < need}
    res.ok("Caddyfile: предел тела у загрузки не ниже того, что дочитывает приложение", not low, str(low))
    ceilings = {name: importlib.import_module(f"app.{name}").MAX_BYTES for name in ("sms_paper", "contracts")}
    res.ok("Caddyfile: предел тела у загрузки выше потолка файла с запасом на обёртку формы",
           bool(named) and min(named.values()) > max(ceilings.values()) + 64 * 1024, f"{named} / {ceilings}")
    res.ok("Caddyfile: у остальных адресов предел тела остался малым",
           rest is not None and rest <= 1024 * 1024, str(rest))
    tel = re.search(r"^" + re.escape(urlsplit(TEL_URL).hostname) + r" \{\n(.*?)^\}", caddy, re.M | re.S)
    tel = tel.group(1) if tel else ""
    res.check("Caddyfile: адрес телефона — своим блоком, с малым пределом тела до всякого handle",
              [_caddy_bytes(m) for m in re.findall(r"^\trequest_body \{\n\t\tmax_size (\S+)", tel, re.M)], [rest])
    res.ok("Caddyfile: на адресе телефона — приложение и значки, прочее закрыто голым handle",
           "\t@app path / /app/* /aplicatie/icon-*\n\thandle @app {\n\t\treverse_proxy " in tel
           and re.search(r'^\thandle \{\n\t\trespond "" 404\n\t\}', tel, re.M) is not None and tel.count("reverse_proxy") == 1, tel)
    res.check("Caddyfile: каждый reverse_proxy — на один и тот же порт",
              set(re.findall(r"^\s*reverse_proxy\s+(\S+)", caddy, re.M)), {f"cloud:{port}"})
    res.ok("Caddy: X-Forwarded-For принимается только за прокси",
           '"--proxy-headers", "--forwarded-allow-ips", "*"' in compose and "8090" not in compose.split("ports:")[1].split("volumes:")[0])
    res.ok("контейнер назван так, как зовёт cron",
           "container_name: dentpilot-cloud" in compose and "docker exec dentpilot-cloud" in cron)
    res.ok("cron: задача, копия и вывоз копии", "app.jobs daily" in cron and "app.tools backup" in cron and "backup.sh" in cron)
    res.ok("cron: ежечасные оплаты картой (02.11) — и в Docker, и без него",
           "docker exec dentpilot-cloud python -m app.jobs cards" in cron and ".venv/bin/python -m app.jobs cards" in cron)
    res.ok("unit systemd: окружение из файла, не в юните", "EnvironmentFile=" in unit and "DP_ADMIN_HASH" not in unit)
    res.ok(".gitignore: cloud.env и backups", "cloud/deploy/cloud.env" in gitignore and "cloud/backups/" in gitignore)
    res.ok("DEPLOY.md называет каждую команду",
           all(cmd in deploy_md for cmd in ("keygen", "hash-password", "app.tools check", "app.tools backup",
                                            "verify-backup", "drill", "app.jobs daily", "app.jobs cards",
                                            "app.tools vapid")))
    res.ok("DEPLOY.md: три вещи для восстановления и вариант на Windows",
           "Три вещи" in deploy_md and "run-windows.ps1" in deploy_md and "Планировщик" in deploy_md)
    res.ok("run-windows.ps1: те же команды", all(x in ps1 for x in ("app.tools check", "app.tools backup", "app.jobs", "uvicorn")))
    # Вывоз копий на ПК: скрипт с BOM (PowerShell 5.1 читает без него cp1251), ставит отметку,
    # которую читает check, и проверяет копию ключом.
    pull_raw = (DEPLOY / "pull-backups.ps1").read_bytes()
    pull = pull_raw.decode("utf-8-sig")
    res.ok("pull-backups.ps1: UTF-8 с BOM, отметка last-pull, verify-backup, cloud.env и ключ",
           pull_raw.startswith(b"\xef\xbb\xbf") and "last-pull" in pull and "verify-backup" in pull
           and "cloud.env" in pull and "2026a.pem" in pull and "DP_LICENSE_KEY" in pull)
    res.ok("DEPLOY.md и cron.example знают про вывоз на ПК",
           "pull-backups.ps1" in deploy_md and "pull-backups.ps1" in cron and "last-pull" in deploy_md)
    readme = (CLOUD / "README.md").read_text(encoding="utf-8")
    res.ok("DEPLOY.md и README: кабинет — OAuth-клиент Google, redirect URI, /descarca",
           all(x in deploy_md for x in ("DP_GOOGLE_CLIENT_ID", "/auth/google/callback", "redirect_uri_mismatch"))
           and all(x in readme for x in ("DP_GOOGLE_CLIENT_ID", "/descarca", "/cont")))
    installs = {name: re.findall(r"pip install[^\n`]*", text)
                for name, text in (("DEPLOY.md", deploy_md), ("README.md", readme))}
    res.ok("DEPLOY.md и README ставят пакеты из lock с хешами, как образ",
           all(found and all("--require-hashes -r" in p and "requirements.lock" in p and "requirements.txt" not in p for p in found)
               for found in installs.values()),
           str(installs))
    suite_vechi(res, pull)
    suite_pull(res)
    host = [(DEPLOY / "depozit" / "README.md").read_text(encoding="utf-8"), deploy_md.split("## 1. ")[0]]
    res.ok("снимков диска нет: Auto Backup отменяют на обоих серверах, перед обновлением — копия базы",
           all("последний снимок остаётся" in x for x in host) and "ни Auto Backup Contabo, ни ручных снимков диска" in host[1] and "ручной снимок в панели" not in deploy_md)
    # Бит исполняемости живёт в git (100755) — его и получает VPS при clone. У
    # Windows прав на исполнение в файловой системе нет вовсе, поэтому там
    # спрашиваем индекс git, а не диск.
    if os.name == "nt":
        mode = subprocess.run(["git", "ls-files", "-s", "deploy/backup.sh"], cwd=str(CLOUD),
                              capture_output=True, text=True).stdout.split(" ")[0]
        res.check("backup.sh исполняемый (режим в git)", mode, "100755")
    else:
        res.ok("backup.sh исполняемый", (DEPLOY / "backup.sh").stat().st_mode & 0o111 != 0)
