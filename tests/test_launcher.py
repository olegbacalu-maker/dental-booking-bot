"""Лаунчер: dental.env, каким его правит Блокнот, порт, автокопия, движок; desktop.py — текстом."""
import ast
import codecs
import ctypes
import os
import pathlib
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bot"))

from app import envfile  # noqa: E402

from harness import BOT, Result, _rmtree_settled  # noqa: E402

_GENERIC_READ = 0x80000000
_FILE_SHARE_WRITE = 0x2
_OPEN_EXISTING = 3


def _hold_no_read(path: pathlib.Path) -> int:
    """Открыть файл, как его держит антивирус или бэкап-агент: другим можно писать, но не читать."""
    return ctypes.windll.kernel32.CreateFileW(
        str(path), _GENERIC_READ, _FILE_SHARE_WRITE, None, _OPEN_EXISTING, 0, None)


# ---------- 1. dental.env: чтение и запись ----------

def suite_envfile(res: Result) -> None:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_env_"))
    try:
        # -- кодировки Блокнота: ANSI, UTF-16, UTF-8 c BOM --
        f = tmp / "ansi.env"
        # cp1251-комментарий «пароль» — не-UTF-8 байты в первой же строке
        f.write_bytes(b"# \xef\xe0\xf0\xee\xeb\xfc\nADMIN_KEY=secret\n"
                      b"DENTART_PORT=9010\n")
        try:
            got, err = envfile.read_all(f), None
        except Exception as e:  # noqa: BLE001 — падение и есть проверяемый дефект
            got, err = {}, e
        res.ok("ANSI-файл из Блокнота читается без падения",
               err is None and got.get("ADMIN_KEY") == "secret",
               f"err={err!r}, got={got}")

        f = tmp / "utf16.env"
        f.write_bytes("# parolă\nADMIN_KEY=secret16\n".encode("utf-16"))
        try:
            got, err = envfile.read_all(f), None
        except Exception as e:  # noqa: BLE001
            got, err = {}, e
        res.ok("UTF-16-файл из Блокнота читается",
               err is None and got.get("ADMIN_KEY") == "secret16",
               f"err={err!r}, got={got}")

        f = tmp / "bom.env"
        f.write_bytes(codecs.BOM_UTF8 + b"DENTART_CHANNEL=abc\n")
        got = {}
        try:
            got = envfile.read_all(f)
        except Exception:  # noqa: BLE001
            pass
        res.ok("BOM не въезжает в имя первого ключа",
               got.get("DENTART_CHANNEL") == "abc",
               f"ключи: {list(got)}")

        # -- ошибка чтения СУЩЕСТВУЮЩЕГО файла = отказ, а не запись --
        f = tmp / "dental.env"
        body = "# comentariu\nDENTART_CHANNEL=tok\nADMIN_KEY=key\nDENTART_PORT=8090\n"
        f.write_text(body, encoding="utf-8")
        h = _hold_no_read(f)
        if h in (0, -1):
            res.ok("файл удалось придержать чужим хэндлом", False,
                   "CreateFileW не дал хэндл — окружение не Windows?")
        else:
            try:
                try:
                    envfile.set_value(f, "DENTART_CHANNEL", "nou")
                    raised = None
                except OSError as e:
                    raised = e
            finally:
                ctypes.windll.kernel32.CloseHandle(h)
            res.ok("set_value на нечитаемом файле бросает OSError",
                   isinstance(raised, OSError),
                   "ошибка чтения проглочена — файл будет переписан")
            res.check("файл не тронут: все ключи на месте",
                      f.read_text(encoding="utf-8"), body)

        # -- файл в неопознаваемой кодировке: отказ той же OSError --
        f = tmp / "garbage.env"
        garbage = codecs.BOM_UTF16_LE + b"\x00\xd8"      # одинокий суррогат
        f.write_bytes(garbage)
        try:
            envfile.set_value(f, "X", "1")
            raised = None
        except Exception as e:  # noqa: BLE001
            raised = e
        res.ok("нечитаемая кодировка = OSError, который ловят вызывающие",
               isinstance(raised, OSError),
               f"вылетело {type(raised).__name__ if raised else 'ничего'} — "
               f"настройки ответят голым 500")
        res.check("и файл не переписан", f.read_bytes(), garbage)

        # -- обычная работа не сломана --
        f = tmp / "ok.env"
        f.write_text("# pastreaza-ma\nA=1\nB=2\n", encoding="utf-8")
        envfile.set_value(f, "B", "3")
        envfile.set_value(f, "C", "4")
        lines = f.read_text(encoding="utf-8").splitlines()
        res.check("замена и добавление сохраняют комментарий и порядок",
                  lines, ["# pastreaza-ma", "A=1", "B=3", "C=4"])
        res.ok("временных огрызков после записи нет",
               not list(tmp.glob("*.tmp")),
               f"остались: {[p.name for p in tmp.glob('*.tmp')]}")

        # -- отсутствие файла — законный первый случай --
        f = tmp / "new.env"
        envfile.set_value(f, "A", "1")
        res.check("новый файл создаётся", envfile.read_all(f), {"A": "1"})

        # обрыв питания убийством процесса не проверить — смотрим в сам приём:
        # временный файл с fsync и атомарный os.replace
        src = (BOT / "app" / "envfile.py").read_text(encoding="utf-8")
        res.ok("запись dental.env атомарная (tmp + fsync + os.replace)",
               "os.replace" in src and "fsync" in src,
               "truncate+write: обрыв питания оставляет усечённый dental.env")
    finally:
        _rmtree_settled(tmp)


# ---------- 2. DENTART_PORT ----------

def suite_port(res: Result) -> None:
    """Порт правит сама клиника (так советует диалог «portul e ocupat»): мусор в нём — ожидаемый ввод."""
    parse = getattr(envfile, "parse_port", None)
    if parse is None:
        res.ok("envfile.parse_port существует", False,
               "валидации порта нет — лаунчер умирает на int() без окна")
        return
    res.check("обычный порт", parse("8088"), 8088)
    res.check("порт с пробелами по краям", parse(" 8099 "), 8099)
    for label, bad in (("пустое значение", ""), ("None", None),
                      ("кириллическая О", "8О88"), ("пробел внутри", "80 88"),
                      ("не число", "abc"), ("ноль", "0"),
                      ("за пределом", "65536"), ("минус", "-1"),
                      ("восточные цифры", "٨٠٨٨")):
        res.ok(f"отвергнуто: {label}", parse(bad) is None,
               f"parse_port({bad!r}) = {parse(bad)!r}")

    desk = (BOT / "desktop.py").read_text(encoding="utf-8")
    res.ok("лаунчер берёт порт через parse_port", "parse_port" in desk,
           "голый int(DENTART_PORT) упадёт до excepthook — ярлык молча мёртв")
    res.ok("голого int() вокруг DENTART_PORT больше нет",
           'int(os.environ.get("DENTART_PORT"' not in desk,
           "опечатка клиники в dental.env валит запуск без окна")
    # env читается ДО подмены stderr — падение на нём умирало без следа.
    # Порядок в файле: настройка лога обязана стоять выше первого read_all.
    res.ok("лог и stderr настраиваются раньше чтения dental.env",
           desk.find("logging.basicConfig") < desk.find("envfile.read_all"),
           "разбор dental.env идёт до подмены stderr — краш без следа в логе")

    # лог открывает обработчик с ротацией, в utf-8: в ANSI клиники (cp1250) logging выбросил бы
    # русскую запись целиком; скобку вызова ищем счётом — внутри вызова есть свои скобки
    head = desk.find("logging.basicConfig(")
    i, depth = head + len("logging.basicConfig("), 1
    while i < len(desk) and depth:
        depth += {"(": 1, ")": -1}.get(desk[i], 0)
        i += 1
    cfg = desk[head:i]
    res.ok("лог открывает обработчик с ротацией (logrotate.handler)",
           head > 0 and 'handlers=[logrotate.handler(data_dir / "dentpilot.log")]' in cfg
           and "filename=" not in cfg,
           "basicConfig снова открывает файл сам — без ротации и мимо utf-8 обработчика")
    from app import logrotate
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_logenc_"))
    try:
        h = logrotate.handler(tmp / "dentpilot.log")
        try:
            res.check("лог пишется в utf-8, а не в ANSI машины",
                      (h.encoding or "").lower().replace("-", ""), "utf8")
        finally:
            h.close()
    finally:
        _rmtree_settled(tmp)

    # находка корня — до объявления корня и до папки данных, иначе раздвоение заведёт сама
    # проверка; ищем вызов, а не имя модуля — голое имя стоит в комментарии рядом
    call = desk.find("relocate.root_for(")
    res.ok("лаунчер спрашивает находку корня", call > 0,
           "root_for исчез — обновление на месте снова заведёт пустой журнал "
           "рядом с настоящей картотекой")
    res.ok("и спрашивает ДО объявления корня приложению",
           0 < call < desk.find('os.environ["DENTART_DATA_DIR"] = str(ROOT)'),
           "корень объявлен раньше находки — приложение получит не тот путь")
    res.ok("и ДО создания папки данных",
           0 < call < desk.find("data_dir.mkdir("),
           "папка назначения создана раньше находки — раздвоение делает сама "
           "проверка")

    # привилегированный запуск — первым и с выходом: папку клиники, созданную администратором,
    # обычный запуск не открыл бы; ищем вызов, а не строку целиком — аргументы дописывают
    priv = desk.find("privileged.handle_argv(")
    res.ok("лаунчер спрашивает привилегированный запуск", priv > 0,
           "вызова нет — операция за UAC никогда не исполнится")
    res.ok("и спрашивает ДО вычисления корня",
           0 < priv < desk.find("ROOT = data_root()"),
           "корень считается раньше — привилегированный процесс уже потрогал "
           "раскладку клиники")
    res.ok("и ДО создания папки данных",
           0 < priv < desk.find("data_dir.mkdir("),
           "папку клиники создаст процесс администратора — обычный запуск "
           "потеряет к ней доступ")

    # вердикт раздвоения ставится и снимается обеими ветками выше слияния dental.env
    # (`migration-p2.md`); ищем сами операции, а не имя переменной
    set_at = desk.find("os.environ[relocate.SPLIT_ENV] = str(")
    pop_at = desk.find("os.environ.pop(relocate.SPLIT_ENV, None)")
    merge = desk.find("envfile.read_all(env_path)")
    res.ok("вердикт объявляется приложению", set_at > 0,
           "экран раздвоения не откроется: приложение о находке не узнает")
    res.ok("и СНИМАЕТСЯ во всех прочих ветках", pop_at > 0,
           "переменная только ставится — строка в dental.env нарисует "
           "раздвоение на здоровой машине")
    res.ok("слияние dental.env на месте", merge > 0,
           "точка слияния переехала — правило ниже проверяет несуществующее")
    res.ok("обе правки ВЫШЕ слияния dental.env",
           0 < set_at < merge and 0 < pop_at < merge,
           f"set={set_at}, pop={pop_at}, слияние={merge} — клиника сможет "
           "подделать вердикт строкой в своём же файле")

    # стенд собранного exe назначает себя корнем данных, иначе молча гоняет настоящую
    # картотеку (`migration-p2.md`); ищем присваивание, а не имя — голое имя стоит в комментарии
    BENCHES = {"scripts/shell_check.py": '"DENTART_DATA_DIR": str(self.data)',
               "scripts/check_slot_guard.py": '"DENTART_DATA_DIR": str(lab)',
               # у этого стенда назначение и есть изолируемая папка: он
               # проверяет, что программа туда НЕ пошла. Поэтому имя другое.
               "scripts/check_relocate_live.py": '"DENTART_DATA_DIR": str(anchor)',
               # и у этого назначение — изолируемая папка: он проверяет, что
               # подтверждение в неё почти ничего не пишет.
               "scripts/check_split_live.py": '"DENTART_DATA_DIR": str(anchor)',
               # движок Tauri под оболочкой-харнессом: и собранный тоже
               "scripts/engine_check.py": '"DENTART_DATA_DIR": str(lab)'}
    for rel, want in BENCHES.items():
        f = BOT.parent / rel
        # сторож за сторожом: переименуют файл — правило обязано упасть, а не
        # позеленеть на пустом месте
        if not res.ok(f"стенд {rel} на месте", f.exists(),
                      "файл переехал — правило ниже проверяет несуществующее"):
            continue
        res.ok(f"стенд {rel} назначает себя корнем данных",
               want in f.read_text(encoding="utf-8", errors="replace"),
               f"нет строки {want!r} — лаборатория запустит exe поверх "
               "настоящей картотеки машины")

    # и TEMP программы — в лаборатории: после taskkill /F распаковка onefile (_MEI*, 52 МБ)
    # остаётся в %TEMP%; список обязан совпадать с BENCHES
    TEMP_IN_LAB = {"scripts/shell_check.py": '"TEMP": str(self.tmp)',
                   "scripts/check_slot_guard.py": '"TEMP": str(tmp)',
                   "scripts/check_relocate_live.py": '"TEMP": str(tmp)',
                   "scripts/check_split_live.py": '"TEMP": str(tmp)',
                   "scripts/engine_check.py": '"TEMP": str(tmp)'}
    res.ok("у каждого стенда есть правило про TEMP", set(TEMP_IN_LAB) == set(BENCHES),
           f"списки разошлись: {sorted(set(TEMP_IN_LAB) ^ set(BENCHES))}")
    for rel, want in TEMP_IN_LAB.items():
        f = BOT.parent / rel
        if f.exists():
            res.ok(f"стенд {rel} распаковывает exe внутри лаборатории",
                   want in f.read_text(encoding="utf-8", errors="replace"),
                   f"нет строки {want!r} — после taskkill в %TEMP% останется "
                   "распаковка _MEI* на 52 МБ")

    # список выше — включающий: ищем и нарушителей, кто запускает собранный exe мимо списка;
    # правило намеренно жадное — ложная тревога громкая, а пропуск тихий
    root = BOT.parent
    # файл самого правила исключён: в нём написаны искомые литералы
    skip = set(BENCHES) | {"tests/test_launcher.py"}
    cand = [p for p in list(root.glob("*.ps1")) + list((root / "scripts").glob("*.py"))
            + list((root / "tests").glob("*.py"))
            if str(p.relative_to(root)).replace("\\", "/") not in skip]
    rogue = []
    # и собранный движок Tauri: тот же exe программы, только папкой.
    # Запуск — и через задание харнесса, а не только голым Popen.
    for p in cand:
        txt = p.read_text(encoding="utf-8", errors="replace")
        if "DentPilot.exe" not in txt and "DentPilot-Engine" not in txt:
            continue
        if any(s in txt for s in ("Start-Process", "subprocess.Popen(", "os.startfile(",
                                  "_start_in_own_job(")):
            rogue.append(str(p.relative_to(root)).replace("\\", "/"))
    res.ok("собранный exe запускают только известные стенды", not rogue,
           "стенд вне списка — изолируй ему DENTART_DATA_DIR или впиши "
           "в BENCHES с причиной: " + ", ".join(rogue))

    root = BOT.parent
    res.ok("сборки окна pywebview больше нет (Build-Desktop.ps1)",
           not (root / "Build-Desktop.ps1").exists(),
           "сборка одним файлом с окном вернулась — у неё нет оболочки, а движок без "
           "оболочки не запускается")

    # сборка выпуска запускает собранную пару и читает код: окно — 400 знаков после строки
    # вызова (в файле несколько проверок `$LASTEXITCODE`), не расширять
    build = root / "Build-Installer.ps1"
    if res.ok("Build-Installer.ps1 на месте", build.exists(),
              "сборки выпуска нет — правило ниже проверяет несуществующий файл"):
        txt = build.read_text(encoding="utf-8", errors="replace")
        res.ok("стенд scripts/shell_check.py существует", (root / "scripts" / "shell_check.py").exists(),
               "стенд переехал — строка ниже ищет несуществующее имя")
        i = txt.find('"scripts\\shell_check.py"')
        res.ok("сборка выпуска зовёт стенд оболочки и движка", i >= 0,
               "shell_check.py выпал из Build-Installer.ps1 — мастер упакует непроверенную пару")
        res.ok("и читает код возврата стенда",
               i >= 0 and "$LASTEXITCODE -ne 0" in txt[i:i + 400],
               "вызов есть, а проверки нет — красный стенд не остановит выпуск")

    # канал засевается при ПЕРВОМ создании dental.env, а не сверяется на каждом старте: иначе
    # клиника не переключила бы его руками, а у файла появился бы второй писатель
    tree = ast.parse(desk)
    guarded, total = 0, 0
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "write_text"
                and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "env_path"):
            continue
        total += 1
    for n in ast.walk(tree):
        if not isinstance(n, ast.If):
            continue
        src = ast.dump(n.test)
        if "env_path" not in src or "exists" not in src or "Not" not in src:
            continue
        for m in ast.walk(n):
            if (isinstance(m, ast.Call) and isinstance(m.func, ast.Attribute)
                    and m.func.attr == "write_text"
                    and isinstance(m.func.value, ast.Name)
                    and m.func.value.id == "env_path"):
                guarded += 1
    res.ok("dental.env пишется только при ПЕРВОМ создании",
           total > 0 and guarded == total,
           f"записей всего {total}, под охраной «файла ещё нет» — {guarded}")
    res.ok("канал берётся из install.json одной функцией",
           "install_info.channel_line(" in desk,
           "засев переписан на месте — знание о канале раздвоилось")


# ---------- 3. автокопия базы при старте ----------

def suite_profile(res: Result) -> None:
    """Только движок: путь профиля, политика входа для `ready`, замок «один экземпляр»; окна — у оболочки."""
    desk = (BOT / "desktop.py").read_text(encoding="utf-8")
    res.ok("профиль — своя папка учётки Windows, не папка клиники",
           '/ "DentPilot" / "webview"' in desk and 'LOCALAPPDATA' in desk,
           "профиль ушёл из %LOCALAPPDATA%: в ProgramData кука входа одного "
           "человека досталась бы другому, и сторож писал бы заставку не туда")
    res.ok("профиль читается ДО слияния dental.env",
           0 < desk.index("PROFILE_DIR = profile_dir()") < desk.index("envfile.read_all(env_path)"),
           "строка DENTART_PROFILE_DIR в dental.env уводила бы профиль")
    # профиль заставки сторожа в папке данных ронял выдачу прав установщиком;
    # путь даёт лаунчер, ПОСЛЕ слияния dental.env
    watch = 'os.environ["DENTART_WATCH_PROFILE"] = str(PROFILE_DIR.with_name('
    res.ok("профиль сторожа — рядом с профилем окна, ставится после dental.env",
           watch in desk
           and desk.index(watch) > desk.index("envfile.read_all(env_path)"),
           "приложение вернётся к папке данных, или строка в dental.env перебьёт путь")
    res.ok("общий ПК — вход не переживает перезапуск (политика уходит оболочке в ready)",
           '"clear" if mode == "shared_pc" else "keep"' in desk
           and "session=_session_policy(mode)" in desk,
           "политика режима пропала — на общем ПК учётка останется открытой "
           "следующему человеку")
    res.ok("второй экземпляр: мьютекс на порт",
           'CreateMutexW(None, False, f"Local\\\\DentPilot-{PORT}")' in desk,
           "второй движок на том же порту поднял бы второй сервер")
    # ни окна, ни браузера, ни сторожа у движка: всё это — оболочка. Ищем
    # ВЫЗОВЫ и импорты, а не слова: в комментариях история названа по имени.
    for what, needle in (("окна pywebview", "import webview"),
                         ("окна pywebview", "create_window("),
                         ("системного браузера", "import webbrowser"),
                         ("браузерного режима", 'os.environ.get("DENTART_BROWSER_MODE")'),
                         ("сторожа --watch", "_watch_mode("),
                         ("флешки portable.flag", '"portable.flag").exists()')):
        res.ok(f"у движка нет {what}", needle not in desk, f"в desktop.py снова {needle!r}")
    rs = (BOT.parent / "shell" / "src" / "paths.rs").read_text(encoding="utf-8")
    res.ok("у оболочки нет флешки portable.flag (профиль окна — тот же, что у движка)",
           'join("portable.flag")' not in rs and 'join("webview")' in rs,
           "профиль окна оболочки и профиль заставки сторожа разошлись бы")
    # без оболочки — отказ, и ДО вычисления корня: такой запуск не должен ни
    # заводить папку клиники, ни трогать картотеку.
    take = desk.find("SHELL = sidecar.take(BASE)")
    refuse = desk.find("if SHELL is None:")
    res.ok("движок без оболочки отказывает — после take и до вычисления корня",
           0 < take < refuse < desk.find("ROOT = data_root()")
           and "raise SystemExit(sidecar.EXIT_FATAL)" in desk[refuse:refuse + 400],
           "двойной клик по engine\\DentPilot-Engine.exe поднял бы сервер без окна, "
           "который нечем закрыть")
    # процесс за UAC создаёт служба UAC, окружения оболочки у него нет: отказ раньше
    # исполнителя убил бы обновление и сброс PIN
    res.ok("привилегированный запуск исполняется ДО отказа без оболочки",
           0 < desk.find("privileged.handle_argv(") < refuse,
           "операция за UAC упрётся в «движок не запускается сам» — обновление и "
           "сброс PIN встанут")
    i = desk.find("def main(")
    main_body = desk[i:]
    res.ok("main — только движок",
           i > 0 and "_engine_main(SHELL, APP_VERSION)" in main_body
           and "webview" not in main_body and "_claim_instance" not in main_body,
           "в main снова ветка окна")


# ---------- 4. движок оболочки Tauri ----------

def suite_sidecar(res: Result) -> None:
    """Протокол движка: строка `DP1`, слово оболочки, трубы, `quit` для обновления (tauri-contract.md § 2)."""
    from app import sidecar
    import io
    import json as _json

    out = io.StringIO()
    link = sidecar.Link(out)
    link.send("stage", text="Se pornește registrul…", pct=55, upto=92)
    line = out.getvalue()
    res.ok("строка протокола: «DP1 » + JSON одной строкой", line.startswith("DP1 ")
           and line.endswith("\n") and line.count("\n") == 1, repr(line))
    res.check("JSON несёт версию контракта и событие",
              _json.loads(line[4:]), {"v": 1, "event": "stage",
                                      "text": "Se pornește registrul…", "pct": 55, "upto": 92})
    res.ok("строка ASCII: диакритика экранами, кодировка трубы не важна",
           line.isascii(), repr(line))
    res.check("слово stop опознаётся", sidecar.command('{"v":1,"cmd":"stop"}'), "stop")
    res.check("stop без сверки версии (остановка безопасна при любой)",
              sidecar.command('{"v":7,"cmd":"stop"}\r\n'), "stop")
    for junk in ("", "stop", "[1,2]", '{"cmd":5}', "{не json"):
        res.check(f"мусор не команда: {junk!r}", sidecar.command(junk), "")

    # слушатель: строка stop и конец трубы
    for label, feed, want in (("строка stop", '{"x":1}\n{"v":1,"cmd":"stop"}\n', "stop"),
                              ("закрытый stdin", '{"v":1,"cmd":"zoom"}\n', "eof")):
        r, w = os.pipe()
        got: list = []
        lk = sidecar.Link(io.StringIO(), os.fdopen(r, "r", encoding="utf-8"))
        with os.fdopen(w, "w", encoding="utf-8") as wf:
            t = lk.listen(got.append)
            wf.write(feed)
        t.join(5)
        res.check(f"слушатель: {label}", got, [want])

    # warn (§ 2): беды верха модуля находятся раньше hello — копятся до него
    out = io.StringIO()
    lk = sidecar.Link(out)
    lk.warn("install.json: stricat")
    res.check("warn до hello не пишется", out.getvalue(), "")
    lk.send("hello", version="1", color="#000000", pid=1)
    lk.warn("DENTART_PORT invalid")
    got = [_json.loads(ln[4:]) for ln in out.getvalue().splitlines()]
    res.check("hello первым, затем накопленный warn, затем новый",
              [(g["event"], g.get("text")) for g in got],
              [("hello", None), ("warn", "install.json: stricat"),
               ("warn", "DENTART_PORT invalid")])

    res.check("quit без оболочки — False, прежний путь", sidecar.request_quit("update"), False)
    res.check("путь оболочки без оболочки — None (галочки «вместе с Windows» нет)",
              sidecar.shell_exe(), None)
    try:
        sidecar.request_quit("bye")
        raised = False
    except ValueError:
        raised = True
    res.ok("quit знает только update и restart", raised, "чужая причина ушла бы оболочке")

    # notices (§ 2): «спроси /shell/notices сейчас» — слово без полей
    res.check("notices без оболочки — False, движок молчит", sidecar.say_notices(), False)
    keep = sidecar._LINK
    out = io.StringIO()
    try:
        sidecar._LINK = sidecar.Link(out)
        sent = sidecar.say_notices()
    finally:
        sidecar._LINK = keep
    res.ok("notices с оболочкой — одна строка DP1, только версия и событие",
           sent is True and out.getvalue() == 'DP1 {"v":1,"event":"notices"}\n', repr(out.getvalue()))
    # Слово живёт в двух программах на двух языках. Разойдутся — ошибки не
    # будет: оболочка пропустит незнакомое и останется на опросе раз в полчаса.
    shell_src = BOT.parent / "shell" / "src"
    engine_rs = (shell_src / "engine.rs").read_text(encoding="utf-8")
    main_rs = (shell_src / "main.rs").read_text(encoding="utf-8")
    known = set(re.findall(r'^\s*"([a-z]+)" => Event::', engine_rs, flags=re.M))
    res.ok("слова оболочки нашлись в engine.rs", {"hello", "ready", "quit"} <= known, repr(sorted(known)))
    doc = sidecar.__doc__ or ""
    listed = set(re.findall(r"`([a-z]+)`", doc[doc.find("строки `DP1 <json>`"):doc.find("НИЧЕГО")]))
    res.check("оболочка разбирает ровно те слова, что называет движок", sorted(known), sorted(listed))
    res.ok("слово notices оболочка опознаёт и по нему будит опрос",
           '"notices" => Event::Notices' in engine_rs and "Event::Notices => notices::poke()" in main_rs,
           "движок говорил бы слово в пустоту")
    res.ok("незнакомое слово оболочка пропускает (поэтому версия контракта прежняя)",
           re.search(r"_ => return None,\s*\}\)\s*\}", engine_rs) is not None, "")
    # Состояние Windows оболочка сообщает движку КОДАМИ (контракт § 4), слова —
    # у движка. Код, которого движок не знает, он честно читает как «не знаем» —
    # то есть разошедшиеся словари дали бы вечное «necunoscut» без ошибки.
    from app.core import notices
    notices_rs = (shell_src / "notices.rs").read_text(encoding="utf-8")
    res.ok("оболочка шлёт состояние той же дверью, которую держит движок",
           '"/shell/notices/state"' in notices_rs
           and '@router.post("/shell/notices/state")' in
           (BOT / "app" / "modules" / "settings" / "api.py").read_text(encoding="utf-8"), "")
    pairs = set(re.findall(r'h\("([a-z_]+)", "([a-z_]*)"\)', notices_rs))
    res.ok("пары «состояние, причина» оболочки нашлись", len(pairs) >= 8, repr(sorted(pairs)))
    res.check("каждую пару оболочки движок знает (иначе — вечное «не знаем»)",
              sorted(p for p in pairs if notices._pair(*p) != p), [])
    want = {(s, w) for s, ws in notices.WHY.items() for w in ws} | {("on", ""), ("unknown", "")}
    res.check("и каждую пару движка оболочка умеет назвать", sorted(want - pairs), [])
    results = set(re.findall(r'"(banner|quiet|off|failed|lost)"', notices_rs))
    res.check("исходы показа: слова оболочки = слова движка", sorted(results), sorted(notices.RESULTS))
    res.ok("поле «напомнить» оболочка читает тем же именем, каким его пишет движок",
           'it["again"]' in notices_rs and '"again": True' in
           (BOT / "app" / "core" / "notices.py").read_text(encoding="utf-8"), "")
    res.ok("команду «Параметры Windows» страницы оболочка знает",
           '"notifications" => crate::notices::open_settings()' in (shell_src / "win.rs").read_text(encoding="utf-8")
           and "'win/notifications'" in (BOT.parent / "frontend" / "src" / "features" / "settings"
                                         / "SystemSettingsScreen.tsx").read_text(encoding="utf-8"), "")
    main_py = (BOT / "app" / "main.py").read_text(encoding="utf-8")
    watch, check = main_py.find("notices.watch_async()"), main_py.find("_watch_releases()")
    res.ok("сторож набора заведён до первой проверки версии: её конец — первый повод для слова",
           0 < watch < check, f"{watch} {check}")
    res.ok("режим решает только DENTART_SHELL=tauri",
           sidecar.active({"DENTART_SHELL": "tauri"}) and not sidecar.active({})
           and not sidecar.active({"DENTART_SHELL": "1"}), "")


def suite_logrotate(res: Result) -> None:
    """Ротация `dentpilot.log` (sidecar.md › «Лог»): по размеру и без потери
    записей, когда файл держит другой процесс — Windows такой не переименует."""
    import logging as _logging

    from app import logrotate
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_logrot_"))
    try:
        path = tmp / "dentpilot.log"
        h = logrotate.Handler(str(path), limit=400, keep=2)
        h.setFormatter(_logging.Formatter("%(message)s"))
        lg = _logging.getLogger("dp_test_logrotate")
        lg.propagate = False
        lg.addHandler(h)
        try:
            for i in range(30):
                lg.warning("строка %02d — кириллица и diacritice ăîșț", i)
            names = sorted(p.name for p in tmp.iterdir())
            res.check("ротация: лог и два прежних, не больше",
                      names, ["dentpilot.log", "dentpilot.log.1", "dentpilot.log.2"])
            res.ok("текущий лог не больше предела с записью",
                   path.stat().st_size < 400 + 120, f"{path.stat().st_size} байт")
            last = path.read_text(encoding="utf-8").splitlines()[-1]
            res.check("последняя запись — в текущем логе, в utf-8",
                      last, "строка 29 — кириллица и diacritice ăîșț")

            # файл держит «второй запуск»: читать и писать даёт, удалять — нет
            hold = ctypes.windll.kernel32.CreateFileW(
                str(path), _GENERIC_READ, 0x1 | _FILE_SHARE_WRITE, None, _OPEN_EXISTING, 0, None)
            if not res.ok("лог удалось придержать чужим хэндлом", hold not in (0, -1), ""):
                return
            try:
                before = path.stat().st_size
                h.retry_s = 3600.0
                for i in range(30, 45):
                    lg.warning("занято %02d", i)
                text = path.read_text(encoding="utf-8")
                res.ok("лог занят: ни одна запись не потеряна",
                       all(f"занято {i:02d}" in text for i in range(30, 45)),
                       text[-300:])
                res.ok("и ротация не повторяется на каждой записи",
                       path.stat().st_size > before and not (tmp / "dentpilot.log.rolling").exists(),
                       f"{before} → {path.stat().st_size}")
            finally:
                ctypes.windll.kernel32.CloseHandle(hold)
            h._next_try = 0.0              # срок вышел: файл свободен — сдвиг идёт
            lg.warning("после освобождения")
            res.ok("освобождённый лог снова сдвигается",
                   path.read_text(encoding="utf-8").strip() == "после освобождения",
                   path.read_text(encoding="utf-8")[-200:])
        finally:
            lg.removeHandler(h)
            h.close()
        big = tmp / "dentpilot.err.log"
        big.write_bytes(b"x" * 64)
        res.check("err.log меньше предела не трогается", logrotate.roll_if_big(big, 100), False)
        res.ok("err.log больше предела сдвигается", logrotate.roll_if_big(big, 10)
               and not big.exists() and (tmp / "dentpilot.err.log.1").exists(), "")
    finally:
        _rmtree_settled(tmp)


def suite_engine_text(res: Result) -> None:
    """Режим движка текстом desktop.py и сборка папкой — то, чего живой `suite_engine` не видит."""
    from app import sidecar
    desk = (BOT / "desktop.py").read_text(encoding="utf-8")
    take = desk.find("SHELL = sidecar.take(BASE)")
    res.ok("трубы забираются у процесса", take > 0, "вызова take нет — протокола нет")
    res.ok("и ПОСЛЕ привилегированного запуска",
           0 < desk.find("privileged.handle_argv(") < take,
           "запуск за UAC заговорил бы протоколом без оболочки")
    res.ok("и ДО первого вычисления корня и подмены stderr",
           0 < take < desk.find("ROOT = data_root()") < desk.find("sidecar.stderr_to(_err_log)"),
           "строки до take ушли бы в трубу оболочки или потерялись")
    merge = desk.find("envfile.read_all(env_path)")
    sets = [desk.find("os.environ[sidecar.ENV] = sidecar.MODE"),
            desk.find("os.environ[sidecar.TOKEN_ENV] = _SHELL_TOKEN"),
            desk.find("os.environ.pop(sidecar.TOKEN_ENV, None)")]
    res.ok("режим и токен оболочки ставятся/снимаются ПОСЛЕ слияния dental.env",
           0 < merge < min(sets),
           "строка в dental.env включала бы /shell/notices токеном, которого оболочка не давала")
    res.ok("режим решается до слияния dental.env",
           0 < desk.find("if sidecar.active():") < merge, "файл клиники включал бы режим движка")
    i, j = desk.find("def _engine_main("), desk.find("def main(")
    body = desk[i:j] if 0 < i < j else ""
    res.ok("ветка движка нашлась", bool(body), "имена поменялись — правила ниже слепы")
    res.ok("у движка нет окон: ни webview, ни MessageBox, ни браузера",
           body and "webview" not in body and "MessageBox" not in body
           and "webbrowser" not in body and "_box(" not in body,
           "контракт § 2: беда уходит событием fatal")
    for ev in ("hello", "stage", "ready", "busy", "fatal"):
        res.ok(f"движок говорит {ev}", f'"{ev}"' in body, "")
    res.ok("предупреждения верха модуля уходят оболочке (warn), а не в окно",
           desk.count("SHELL.warn(") == 2 and "SHELL.warn(msg)" in desk
           and "SHELL.warn(_port_warn)" in desk,
           "install.json или DENTART_PORT снова молчат у движка или рисуют окно")
    res.ok("коды выхода — из sidecar (0/2/3)",
           (sidecar.EXIT_STOP, sidecar.EXIT_FATAL, sidecar.EXIT_BUSY) == (0, 2, 3)
           and "sidecar.EXIT_BUSY" in body and "sidecar.EXIT_FATAL" in body, "")
    res.ok("корень собранного движка — папка над engine\\ (по имени exe)",
           "exe.name.lower() == sidecar.ENGINE_EXE.lower()" in desk
           and "return exe.parent.parent" in desk,
           "install.json и demo.flag искались бы в engine\\")
    main_src = (BOT / "app" / "main.py").read_text(encoding="utf-8")
    k = main_src.find('@app.on_event("shutdown")')
    stop_src = main_src[k:main_src.find("@app.get", k)] if k > 0 else ""
    res.ok("гашение приложения закрывает базу через модуль db (db.close)",
           "await db.close()" in stop_src and "_CONN" not in stop_src,
           "поток aiosqlite не фоновый: без закрытия процесс не выйдет; "
           "соединение — только через db (драйвер может быть sqlcipher3)")
    res.ok("и снимает фоновые задачи РАНЬШЕ базы",
           0 < stop_src.find("t.cancel()") < stop_src.find("await db.close()"), "")

    # сборка движка папкой
    build = BOT.parent / "Build-Engine.ps1"
    if not res.ok("Build-Engine.ps1 на месте", build.exists(), "сборки движка нет"):
        return
    txt = build.read_text(encoding="utf-8", errors="replace")
    # флаги — из САМОЙ команды PyInstaller (строки с переносом «`»), а не
    # из файла: в комментариях сборки эти же слова стоят объяснением.
    lines = txt.splitlines()
    at = next((n for n, ln in enumerate(lines) if "-m PyInstaller" in ln), -1)
    cmd = []
    for ln in lines[at:] if at >= 0 else []:
        cmd.append(ln)
        if not ln.rstrip().endswith("`"):
            break
    cmd = " ".join(cmd)
    name = sidecar.ENGINE_EXE.removesuffix(".exe")
    res.ok("команда PyInstaller нашлась", bool(cmd), "правила ниже проверяли бы пустое")
    res.ok("сборка называет движок так, как его ищут лаунчер и оболочка",
           f"--name {name}" in cmd, f"нет --name {name}")
    res.ok("onedir и консольная подсистема",
           "--onedir" in cmd and "--console" in cmd
           and "--onefile" not in cmd and "--noconsole" not in cmd and "--windowed" not in cmd,
           "onefile порождает внука (sidecar.md), а оконный загрузчик рисует окно ошибки")
    res.ok("pywebview в движок не едет", "--exclude-module webview" in cmd, "")
    back = [m for m in ("cffi", "setuptools", "packaging", "pycparser") if f"--exclude-module {m} " not in cmd]
    res.ok("cffi и инструменты сборки в движок не едут", not back, f"не исключены: {', '.join(back)}")
    i = txt.find("engine_check.py")
    res.ok("сборка гоняет стенд протокола на собранном и читает код",
           i >= 0 and "$LASTEXITCODE -ne 0" in txt[i:i + 400],
           "«сборка зелёная» снова означала бы «файл существует»")


def suite_engine(res: Result) -> None:
    """Живой движок из исходников под оболочкой-харнессом (`scripts/
    engine_check.py`): hello/stage/ready, stop и закрытый stdin → код 0 не
    дольше 10 с, второй экземпляр → busy и код 3, чужой порт → fatal и код 2."""
    sys.path.insert(0, str(BOT.parent / "scripts"))
    try:
        import engine_check
    finally:
        sys.path.remove(str(BOT.parent / "scripts"))
    timing = engine_check.run(res)
    print("    замеры: " + ", ".join(f"{k} {v:.1f} с" for k, v in timing.items()))


def suite_autobackup(res: Result) -> None:
    try:
        from app.core import autobackup
    except ImportError as e:
        res.ok("модуль автокопии импортируется", False,
               f"логика живёт только в desktop.py и тестом недостижима: {e!r}")
        return

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="dp_ab_"))
    try:
        src = tmp / "dental.db"
        con = sqlite3.connect(str(src))
        con.execute("CREATE TABLE patients(id INTEGER PRIMARY KEY, name TEXT)")
        con.executemany("INSERT INTO patients(name) VALUES (?)",
                        [("Ionescu",), ("Popescu",), ("Rusu",)])
        con.commit()
        con.close()

        made = autobackup.make_backup(tmp)
        res.ok("копия создана", made is not None and made.exists(),
               f"вернулось {made!r}")
        res.ok("копия лежит в data/backups по маске dental_*.db",
               made is not None and made.parent == tmp / "backups"
               and made.match("dental_*.db"), f"путь {made!r}")
        if made is not None and made.exists():
            con = sqlite3.connect(str(made))
            got = con.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
            con.close()
            res.check("в копии все строки", got, 3)
        res.ok("временных огрызков после успеха нет",
               not list((tmp / "backups").glob("*.tmp")),
               "остался .tmp — при следующем сбое он собьёт с толку")

        # -- сбой посреди копирования: битый файл НЕ выдаёт себя за бэкап --
        bad_dir = pathlib.Path(tempfile.mkdtemp(prefix="dp_ab_bad_"))
        try:
            (bad_dir / "dental.db").write_bytes(
                b"SQLite format 3\x00" + b"\x07" * 200)
            try:
                autobackup.make_backup(bad_dir)
                failed = False
            except Exception:  # noqa: BLE001 — сбой и должен быть громким
                failed = True
            res.ok("сбой копирования виден исключением", failed,
                   "битый источник скопировался «успешно»")
            leftovers = list((bad_dir / "backups").glob("dental_*.db"))
            res.ok("после сбоя файла-обманки нет", not leftovers,
                   f"битый {[p.name for p in leftovers]} неотличим от бэкапа "
                   f"и вытеснит исправные копии из ротации")
        finally:
            _rmtree_settled(bad_dir)

        # -- ротация по дням: новейшая копия каждого из KEEP_DAYS
        # дней + KEEP_RECENT новейших; видит только финальные имена --
        for f in (tmp / "backups").glob("dental_*.db"):
            f.unlink()               # первая копия теста: две за секунду — одно имя
        for day in range(1, 21):
            for hms in ("080000", "180000"):
                (tmp / "backups" / f"dental_202501{day:02d}_{hms}_1.db").write_bytes(b"vechi")
        autobackup.make_backup(tmp)
        left = {p.name for p in (tmp / "backups").glob("dental_*.db")}
        # сегодняшняя + 13 прошлых дней (20..08) по новейшей + 20-го утренняя
        # среди трёх новейших
        res.check("ротация по дням: 14 дней + три новейших",
                  len(left), autobackup.KEEP_DAYS + 1)
        res.ok("новейшая копия последнего дня окна цела, день за окном ушёл",
               "dental_20250108_180000_1.db" in left and "dental_20250107_180000_1.db" not in left
               and "dental_20250108_080000_1.db" not in left, f"{sorted(left)}")

        desk = (BOT / "desktop.py").read_text(encoding="utf-8")
        res.ok("лаунчер делает копию через autobackup", "autobackup" in desk,
               "desktop.py копирует сам — логика раздвоится и уйдёт из-под тестов")
        # заказ восстановления исполняет лаунчер до старта, до ключа и автокопии; ищем внутри
        # `_prepare`: объявленный выше `_auto_backup` содержит тот же вызов текстом
        start = desk.find("def _prepare(")
        body = desk[start:] if start >= 0 else ""
        i_r, i_k, i_b = (body.find("restore.apply_pending"), body.find("dbkey.apply_pending"),
                         body.find("    _auto_backup()"))
        res.ok("лаунчер исполняет заказ восстановления до ключа и до автокопии",
               start >= 0 and 0 <= i_r < i_k < i_b,
               f"prepare={start}, restore={i_r}, dbkey={i_k}, autobackup={i_b}: "
               f"восстановление не зовётся или идёт не первым")
    finally:
        _rmtree_settled(tmp)
