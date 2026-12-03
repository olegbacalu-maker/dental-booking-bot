"""`scripts/dev.py` — рутина разработки: то, что в ней решает за человека.

`.\\dev check` отвечает, есть ли что выпускать, и ошибка в обе стороны стоит
дорого: ложное «нечего» прячет готовую правку от клиник, ложное «изменено»
зовёт выпустить релиз, который не откатить и который везёт клиникам 30 МБ.
"""
from __future__ import annotations

import contextlib
import importlib
import io
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import ROOT, Result  # noqa: E402


def suite_release_content(res: Result) -> None:
    """Тесты клиента лежат в frontend/src, но содержанием выпуска не считаются.

    ⛔ 07.10: коммит из одних тестов клиента `dev check` назвал «изменено
    файлов: 2». История здесь своя, во временном репозитории: раннер CI
    забирает исходники без истории и тегов.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    with tempfile.TemporaryDirectory() as tmp:
        repo = pathlib.Path(tmp) / "repo"
        repo.mkdir()
        empty = pathlib.Path(tmp) / "empty.gitconfig"
        empty.write_text("", encoding="utf-8")
        # Конфиг машины фикстуре не нужен (подпись, хуки, autocrlf — у каждой
        # свои), а имени автора на раннере нет вовсе: без него commit откажет.
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty),
               "GIT_AUTHOR_NAME": "dp", "GIT_AUTHOR_EMAIL": "dp@example.invalid",
               "GIT_COMMITTER_NAME": "dp", "GIT_COMMITTER_EMAIL": "dp@example.invalid"}

        def git(*args: str) -> str:
            return subprocess.run(["git", *args], cwd=repo, env=env, check=True,
                                  capture_output=True, text=True).stdout.strip()

        def commit(files: dict) -> str:
            for rel, text in files.items():
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text(text, encoding="utf-8")
            git("add", "-A")
            git("commit", "-q", "-m", "x")
            return git("rev-parse", "HEAD")

        git("init", "-q")
        commit({"bot/app/version.py": 'APP_VERSION = "1.0.0"\n',
                "frontend/src/main.tsx": "1\n",
                "frontend/src/features/Day.tsx": "1\n",
                "frontend/src/features/Day.test.tsx": "1\n",
                "frontend/src/test/setup.ts": "1\n",
                "frontend/src/utils/latest.ts": "1\n",
                "shell/src/main.rs": "1\n",
                "shell/dev/run.ps1": "1\n",
                "installer/DentPilot.iss": "1\n"})
        git("tag", "v1.0.0")
        # тест рядом с экраном, помощник и тест прямо в src: `**/` — это и
        # ноль папок
        tests_only = commit({"frontend/src/features/Day.test.tsx": "2\n",
                             "frontend/src/test/setup.ts": "2\n",
                             "frontend/src/main.test.ts": "1\n"})
        # правка экрана — и файл с «test» в имени, который не тест
        client = commit({"frontend/src/features/Day.tsx": "2\n",
                         "frontend/src/utils/latest.ts": "2\n"})
        # ⛔ 18.10: с Tauri клинике едут оболочка и мастер — а стенды оболочки нет
        stands = commit({"shell/dev/run.ps1": "2\n"})
        native = commit({"shell/src/main.rs": "2\n", "installer/DentPilot.iss": "2\n"})

        real = dev.ROOT
        dev.ROOT = repo
        try:
            stat, tests = dev.shipped_since("v1.0.0", tests_only)
            res.check("коммит из одних тестов клиента — не содержание выпуска", stat, [])
            res.check("вычтенные тесты названы числом", tests, 3)
            # ⚠️ Пара: БЕЗ вычета те же тесты обязаны посчитаться — иначе
            # пустой счёт выше значил бы «git их не увидел», а не «вычтены».
            keep = dev.CLIENT_TESTS
            dev.CLIENT_TESTS = ()
            try:
                bare = dev.shipped_since("v1.0.0", tests_only)[0]
            finally:
                dev.CLIENT_TESTS = keep
            res.check("без вычета те же тесты посчитались бы", len(bare), 3)

            stat, tests = dev.shipped_since(tests_only, client)
            res.check("правка экрана считается, latest.ts — не тест",
                      [l.split("\t")[2] for l in stat],
                      ["frontend/src/features/Day.tsx", "frontend/src/utils/latest.ts"])
            res.check("в правке экрана тестов нет", tests, 0)

            stat, tests = dev.shipped_since(client, stands)
            res.check("правка стенда оболочки (shell/dev) — не содержание выпуска", stat, [])
            res.check("вычтенный стенд назван числом", tests, 1)
            keep = dev.SHELL_STANDS
            dev.SHELL_STANDS = ()
            try:
                bare = dev.shipped_since(client, stands)[0]
            finally:
                dev.SHELL_STANDS = keep
            res.check("без вычета стенд посчитался бы", len(bare), 1)
            stat, _ = dev.shipped_since(stands, native)
            res.check("правка оболочки и мастера установки — содержание выпуска",
                      [l.split("\t")[2] for l in stat],
                      ["installer/DentPilot.iss", "shell/src/main.rs"])
        finally:
            dev.ROOT = real
        # список ВКЛЮЧАЕТ требование — гниёт молча: переедет папка, и счёт
        # станет нулём навсегда (CLAUDE.md, тесты)
        missing = [p for p in dev.SHIPPED if not (ROOT / p).exists()]
        res.check("пути содержания выпуска есть в дереве", missing, [])
        res.check("строка проверки называет папки из SHIPPED", dev.shipped_areas(),
                  "bot/, frontend/, shell/, installer/")


def suite_child_temp(res: Result) -> None:
    """Временное запусков dev — на диске проекта, а не в %TEMP% (14.10).

    Диск C у Олега на 100 ГБ и вечно полон, а мутация держит до конца около 110
    копий дерева, прогон — сотни песочниц серверов. Вернись TEMP детей на C —
    заметно было бы только по заполняющемуся диску, а не по красному.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    was = os.environ.pop("DP_TEMP", None)
    try:
        default = dev.temp_dir()
        res.ok("по умолчанию — sandbox/temp рядом с главным репозиторием",
               default.parts[-2:] == ("sandbox", "temp"), str(default))
        # внутри репозитория `check` увидел бы грязное дерево и отказал выпуску
        res.ok("по умолчанию — вне репозитория",
               not default.resolve().is_relative_to(ROOT.resolve()), str(default))
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["DP_TEMP"] = str(pathlib.Path(tmp) / "t")
            env = dev.child_env({**os.environ, "DP_MARK": "1", "TEMP": r"C:\elsewhere"})
            res.ok("TEMP, TMP и TMPDIR детей — в папке dev",
                   all(env[k] == os.environ["DP_TEMP"] for k in ("TEMP", "TMP", "TMPDIR")),
                   repr({k: env.get(k) for k in ("TEMP", "TMP", "TMPDIR")}))
            res.ok("остальное окружение не тронуто", env.get("DP_MARK") == "1")
            out = subprocess.run(
                [sys.executable, "-c", "import tempfile; print(tempfile.gettempdir())"],
                env=dev.child_env(), capture_output=True, text=True).stdout.strip()
            res.ok("ребёнок видит её как tempfile.gettempdir()",
                   pathlib.Path(out) == pathlib.Path(os.environ["DP_TEMP"]), out)
    finally:
        os.environ.pop("DP_TEMP", None)
        if was is not None:
            os.environ["DP_TEMP"] = was


def suite_sandbox_dir(res: Result) -> None:
    """Песочница `up` — на диске проекта, а не в %LOCALAPPDATA% (17.10).

    Claude Desktop (пакет MSIX) уводит запись своих процессов в AppData в свою
    LocalCache: у окна Олега и у сессии Claude были РАЗНЫЕ `dental.db` при
    общих `-wal`/`-shm`, и база ломалась то одной стороне («malformed»), то
    другой («locked»). Вернись песочница туда — красного не будет нигде, только
    «у меня не запускается» у человека в обычном окне.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    was = os.environ.pop("DP_SANDBOX", None)
    try:
        default = dev.sandbox_dir()
        res.ok("по умолчанию — sandbox/dev-up рядом с главным репозиторием",
               default.parts[-2:] == ("sandbox", "dev-up"), str(default))
        res.ok("по умолчанию — вне репозитория",
               not default.resolve().is_relative_to(ROOT.resolve()), str(default))
        local = os.environ.get("LOCALAPPDATA")
        res.ok("по умолчанию — не в %LOCALAPPDATA%",
               not local or not default.resolve().is_relative_to(pathlib.Path(local).resolve()),
               f"{default} / {local}")
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["DP_SANDBOX"] = str(pathlib.Path(tmp) / "box")
            res.ok("DP_SANDBOX перевешивает",
                   dev.sandbox_dir() == pathlib.Path(os.environ["DP_SANDBOX"]),
                   str(dev.sandbox_dir()))
    finally:
        os.environ.pop("DP_SANDBOX", None)
        if was is not None:
            os.environ["DP_SANDBOX"] = was


def suite_up_listener(res: Result) -> None:
    """`up` находит прошлый сервер на порту (09.11.2026).

    На Windows 11 26300 у слушающего сокета поле состояния — мусор (`CLOSED`,
    `FIN_WAIT_1`, а с числом 0 netstat строку не печатает вовсе), и разбор
    netstat по `LISTENING` молча не находил прошлый сервер: второй `up` падал
    10048, а запросы продолжал получать старый процесс. Проверка — живым
    сокетом этого же прогона: слушатель обязан найтись с первого раза и при
    IPv4, и при IPv6, а привязанный, но не слушающий сокет — нет.
    """
    if sys.platform != "win32":
        res.ok("слушатели порта — только на Windows (пропуск)", True)
        return
    import socket
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    me = str(os.getpid())
    for family, host, name in ((socket.AF_INET, "127.0.0.1", "IPv4"),
                               (socket.AF_INET6, "::1", "IPv6")):
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
            s.bind((host, 0))
        except OSError as e:
            res.ok(f"{name}: сокет не завёлся — пропуск", True, str(e))
            continue
        with s:
            port = s.getsockname()[1]
            res.ok(f"{name}: привязанный без listen — не слушатель",
                   me not in dev._listener_pids(port), f"порт {port}")
            s.listen()
            hits = sum(me in dev._listener_pids(port) for _ in range(10))
            res.ok(f"{name}: слушатель находится каждый раз (10 из 10)",
                   hits == 10, f"порт {port}: {hits} из 10")
        res.ok(f"{name}: закрытый сокет — не слушатель",
               me not in dev._listener_pids(port), f"порт {port}")


def _workflow() -> str:
    return (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")


def suite_ci_parts(res: Result) -> None:
    """Части прогона CI — все наборы ровно по разу (10.11).

    Движок в CI идёт N работами, каждая — `run_tests.py --part k/N`. Потерянный
    набор не краснеет нигде: его просто никто не гонит. Поэтому здесь — что
    деление покрывает всё при любом N, и что список частей в workflow — ровно
    1..N, а N в команде — число работ, а не второе число, которое можно забыть
    поднять.
    """
    rt = sys.modules.get("run_tests") or importlib.import_module("run_tests")
    suites = rt.SUITES
    res.ok("наборы нашлись", len(suites) > 100, f"наборов {len(suites)}")
    for n in (1, 2, 3, 4, 6, 7, 10):
        parts = [rt.part(suites, k, n) for k in range(1, n + 1)]
        ids = [id(s) for p in parts for s in p]
        res.ok(f"n={n}: каждый набор ровно в одной части",
               sorted(ids) == sorted(id(s) for s in suites),
               f"в частях {len(ids)}, наборов {len(suites)}")
        sizes = [len(p) for p in parts]
        res.ok(f"n={n}: части ровные (разница не больше одного)",
               max(sizes) - min(sizes) <= 1, str(sizes))
    for bad in ((0, 3), (4, 3), (1, 0)):
        try:
            rt.part(suites, *bad)
            res.ok(f"часть {bad[0]}/{bad[1]} отвергнута", False, "прошла")
        except ValueError:
            res.ok(f"часть {bad[0]}/{bad[1]} отвергнута", True)

    wf = _workflow()
    for label, bad in _ci_parts_problems(wf):
        res.ok(label, not bad, bad)
    got = _ci_parts_list(_job_block(wf, "engine"))
    res.ok("частей движка шесть или больше: три шли по 5–6.5 мин",
           len(got) >= 6, str(got))
    # Сам сторож — на сломанных workflow: каждый обязан краснеть. Иначе
    # потерянная часть прошла бы мимо так же молча, как мимо прогона.
    line = re.search(r"^\s*part:\s*\[[^\]]*\]", wf, re.M)
    run = r"--part ${{ matrix.part }}/${{ strategy.job-total }}"
    broken = {
        "часть потерялась (1, 2, 3, 5, 6)": wf.replace(line.group(0), "part: [1, 2, 3, 5, 6]")
        if line else "",
        "часть дважды (1, 2, 2, 3)": wf.replace(line.group(0), "part: [1, 2, 2, 3]")
        if line else "",
        "N в команде числом, а не числом работ": wf.replace(run, "--part ${{ matrix.part }}/6"),
        "одна часть": wf.replace(line.group(0), "part: [1]") if line else "",
        "списка частей нет": wf.replace(line.group(0), "") if line else "",
    }
    for what, text in broken.items():
        red = [lb for lb, bad in _ci_parts_problems(text) if bad]
        res.ok(f"сторож частей краснеет: {what}", bool(red), "зелёный на сломанном workflow")


def _ci_parts_list(wf: str) -> list[int]:
    m = re.search(r"^\s*part:\s*\[([^\]]*)\]", wf, re.M)
    try:
        return [int(x) for x in m.group(1).split(",")] if m else []
    except ValueError:
        return []


def _ci_parts_problems(wf: str) -> list[tuple[str, str]]:
    """(проверка, что не так) по тексту workflow; пустое «что не так» — зелёная."""
    got = _ci_parts_list(_job_block(wf, "engine"))
    run = r"tests\run_tests.py --part ${{ matrix.part }}/${{ strategy.job-total }}"
    return [
        ("в workflow есть список частей движка", "" if got else "нет `part: [...]`"),
        ("список частей — ровно 1..N подряд",
         "" if got == list(range(1, len(got) + 1)) else f"{got}"),
        ("частей больше одной", "" if len(got) > 1 else str(got)),
        ("часть гонится с N = числом работ", "" if run in wf else f"нет строки {run!r}"),
        # облако зовёт свой tests/run_tests.py через «/», движок — через «\»
        ("полного прогона движка без --part нет",
         "есть" if re.search(r"tests\\run_tests\.py\s*$", wf, re.M) else ""),
    ]


def suite_parts_summary(res: Result) -> None:
    """Сводка `.\\dev test` частями красная, если красна хоть одна часть, часть
    упала без отчёта или в отчётах нет набора, который обязан был пройти.

    Итог по частям — сумма чужих отчётов, и «всё зелёное» в ней значит лишь
    «красного не прислали»: упавшая часть и потерянный набор не присылают
    ничего. Поэтому каждое такое молчание здесь — красное."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")

    class _Proc:
        def __init__(self, code):
            self.returncode = code

    class _Fake:
        def __init__(self, label, code, rep):
            self.label, self.proc, self._rep, self.log = label, _Proc(code), rep, "log"

        def result(self):
            return self._rep

    def rep(*names, failed=()):
        return {"passed": len(names), "total": len(names) + len(failed),
                "failed": [list(f) for f in failed],
                "suites": [{"name": n, "checks": 1, "secs": 1.0, "red": 0} for n in names]}

    def code(parts, expected):
        with contextlib.redirect_stdout(io.StringIO()):
            return dev._summary(parts, expected, 1.0)

    good = [_Fake("часть 1/2", 0, rep("a", "b")), _Fake("часть 2/2", 0, rep("c"))]
    res.check("все части зелёные, все наборы на месте — зелёный", code(good, ["a", "b", "c"]), 0)
    res.check("красная проверка в части — красный",
              code([good[0], _Fake("часть 2/2", 1, rep("c", failed=[("x", "y")]))],
                   ["a", "b", "c"]), 1)
    res.check("часть упала без отчёта — красный",
              code([good[0], _Fake("часть 2/2", 3221225786, None)], ["a", "b", "c"]), 1)
    res.check("часть с отчётом, но кодом аварии — красный",
              code([good[0], _Fake("часть 2/2", 3221225786, rep("c"))], ["a", "b", "c"]), 1)
    res.check("набор не прошёл ни в одной части — красный", code(good, ["a", "b", "c", "d"]), 1)
    res.check("набор прошёл дважды — красный",
              code([good[0], _Fake("часть 2/2", 0, rep("c", "a"))], ["a", "b", "c"]), 1)
    res.check("-j: число и формы записи",
              [dev._parse_jobs(a)[0] for a in (["-j", "3"], ["-j4"], ["--jobs=2"], ["x"])],
              [3, 4, 2, None])
    res.check("-j: фильтр проходит дальше как был", dev._parse_jobs(["-j", "3", "рутина"])[1],
              ["рутина"])
    for bad in (["-j", "0"], ["-j", "x"]):
        try:
            dev._parse_jobs(bad)
            res.ok(f"-j отвергает {bad[1]!r}", False, "принял")
        except ValueError:
            res.ok(f"-j отвергает {bad[1]!r}", True)
    res.ok("частей по умолчанию — хотя бы одна и не больше потолка",
           1 <= dev.default_jobs() <= dev.JOBS_MAX, str(dev.default_jobs()))


def suite_serial(res: Result) -> None:
    """Наборы «только по одному» (`run_tests.SERIAL`) — в списке наборов.

    `.\\dev test` гонит части разом, а эти наборы — после, по одному. Список
    ВКЛЮЧАЮЩИЙ: набор, убранный из SUITES, но оставшийся здесь, значит, что
    список не читали при правке, — а рядом мог появиться новый общий ресурс
    без пометки. И деление: «разом» и «по одному» вместе — все наборы по разу."""
    rt = sys.modules.get("run_tests") or importlib.import_module("run_tests")
    res.ok("SERIAL не пуст", len(rt.SERIAL) > 0, "")
    res.check("каждый набор SERIAL есть в SUITES", rt.serial_unknown(), [])
    alone = {id(f) for f in rt.SERIAL}
    par, _ = rt.select(["--no-serial"])
    ser, _ = rt.select(["--serial"])
    res.check("--serial берёт ровно SERIAL", sorted(id(f) for _, f in ser), sorted(alone))
    res.ok("--no-serial не берёт ни одного из SERIAL",
           not any(id(f) in alone for _, f in par), "")
    res.check("вместе — все наборы ровно по разу",
              sorted(id(f) for _, f in par + ser), sorted(id(f) for _, f in rt.SUITES))
    # части параллельного прогона: фильтр до деления, объединение — всё
    for n in (1, 5, 8, 12):
        parts = [rt.select(["--no-serial", "--part", f"{k}/{n}"])[0] for k in range(1, n + 1)]
        res.check(f"части разом n={n}: объединение = всё, кроме SERIAL",
                  sorted(id(f) for p in parts for _, f in p), sorted(id(f) for _, f in par))
    flt, _ = rt.select(["рутина"])
    parts = [rt.select(["рутина", "--part", f"{k}/4"])[0] for k in range(1, 5)]
    res.ok("фильтр — до деления: ни одна из 4 частей не пуста",
           len(flt) >= 4 and all(parts), f"наборов по фильтру {len(flt)}, "
           f"части {[len(p) for p in parts]}")


def suite_ci_mutation(res: Result) -> None:
    """Мутация в CI — только когда тронуты сторожа, правило одно с `dev test` (10.11).

    ⛔ Ошибка в сторону «не гнать» молчит: сторож сломан, мутации нет, всё
    зелёное. Поэтому каждый неясный случай обязан давать «гнать», и пары ниже
    это держат так же, как случай «не нужно».
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    res.check("сторожа в рабочем дереве (как пишет git status на Windows)",
              dev.guards_in([r"tests\mutate.py", "tests/test_structure.py",
                             "scripts/mutate.py", "tests/test_dev.py"]),
              [r"tests\mutate.py", "tests/test_structure.py"])
    # событие → база
    sha = "a" * 40
    res.check("push — before события", dev.ci_base("push", {"before": sha}), sha)
    res.check("push новой ветки (нули) — гнать", dev.ci_base("push", {"before": "0" * 40}), None)
    res.check("push без before — гнать", dev.ci_base("push", {}), None)
    res.check("PR — база PR",
              dev.ci_base("pull_request", {"pull_request": {"base": {"sha": sha}}}), sha)
    res.check("ручной запуск — родитель", dev.ci_base("workflow_dispatch", {"inputs": {}}), "HEAD^")
    res.check("ручной с галкой — гнать",
              dev.ci_base("workflow_dispatch", {"inputs": {"mutation": "true"}}), None)
    res.check("ручной с галкой булевой — гнать",
              dev.ci_base("workflow_dispatch", {"inputs": {"mutation": True}}), None)
    res.check("ночь — гнать", dev.ci_base("schedule", {}), None)
    res.check("неизвестное событие — гнать", dev.ci_base("merge_group", {}), None)

    with tempfile.TemporaryDirectory() as tmp:
        repo = pathlib.Path(tmp) / "repo"
        repo.mkdir()
        empty = pathlib.Path(tmp) / "empty.gitconfig"
        empty.write_text("", encoding="utf-8")
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty),
               "GIT_AUTHOR_NAME": "dp", "GIT_AUTHOR_EMAIL": "dp@example.invalid",
               "GIT_COMMITTER_NAME": "dp", "GIT_COMMITTER_EMAIL": "dp@example.invalid"}

        def git(*args: str) -> str:
            return subprocess.run(["git", *args], cwd=repo, env=env, check=True,
                                  capture_output=True, text=True).stdout.strip()

        def commit(files: dict) -> str:
            for rel, text in files.items():
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text(text, encoding="utf-8")
            git("add", "-A")
            git("commit", "-q", "-m", "x")
            return git("rev-parse", "HEAD")

        git("init", "-q")
        base = commit({"tests/mutate.py": "1\n", "tests/test_structure.py": "1\n",
                       "tests/test_dev.py": "1\n", "scripts/mutate.py": "1\n"})
        other = commit({"tests/test_dev.py": "2\n", "scripts/mutate.py": "2\n"})
        guard = commit({"tests/mutate.py": "2\n"})
        real = dev.ROOT
        dev.ROOT = repo
        old_env = {k: os.environ.get(k) for k in ("GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL")}
        os.environ.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty)})
        try:
            res.check("правка не сторожей (и mutate.py вне tests/) — не гнать",
                      dev.mutation_needed(base, other)[0], False)
            res.check("правка mutate.py — гнать", dev.mutation_needed(other, guard)[0], True)
            res.check("пуш из нескольких коммитов: сторож в середине — гнать",
                      dev.mutation_needed(base, guard)[0], True)
            res.check("ручной запуск: HEAD^ видит последний коммит (сторож) — гнать",
                      dev.mutation_needed("HEAD^")[0], True)
            res.check("неизвестная база (force-push, мелкий клон) — гнать",
                      dev.mutation_needed("f" * 40)[0], True)
            res.check("базы нет — гнать", dev.mutation_needed(None)[0], True)
        finally:
            dev.ROOT = real
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    wf = _workflow()
    res.ok("работа мутации ждёт решения `dev.py ci-mutate`",
           "scripts/dev.py ci-mutate" in wf
           and "if: needs.guards.outputs.mutate == 'true'" in wf, "")
    res.ok("ночное расписание есть", re.search(r"^\s*schedule:\s*$", wf, re.M) is not None, "")


def suite_test_mutation(res: Result) -> None:
    """`dev test` зовёт мутацию и тогда, когда сторожа тронуты В КОММИТАХ.

    Ветка, принёсшая правило в `test_structure.py` коммитами, на посадке в
    локальный main мутацию не звала: смотрелось только рабочее дерево, а в
    нём было чисто. База — точка расхождения HEAD с `origin/main`, без fetch.
    ⛔ Ошибка в сторону «не гнать» молчит, поэтому неясное — «гнать».
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    res.check("база — origin/main", dev.TEST_BASE, "origin/main")
    with tempfile.TemporaryDirectory() as tmp:
        repo = pathlib.Path(tmp) / "repo"
        repo.mkdir()
        empty = pathlib.Path(tmp) / "empty.gitconfig"
        empty.write_text("", encoding="utf-8")
        env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty),
               "GIT_AUTHOR_NAME": "dp", "GIT_AUTHOR_EMAIL": "dp@example.invalid",
               "GIT_COMMITTER_NAME": "dp", "GIT_COMMITTER_EMAIL": "dp@example.invalid"}

        def git(*args: str, cwd: pathlib.Path = repo) -> str:
            return subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                                  capture_output=True, text=True).stdout.strip()

        def write(files: dict, cwd: pathlib.Path = repo) -> None:
            for rel, text in files.items():
                (cwd / rel).parent.mkdir(parents=True, exist_ok=True)
                (cwd / rel).write_text(text, encoding="utf-8")

        def commit(files: dict, cwd: pathlib.Path = repo) -> str:
            write(files, cwd)
            git("add", "-A", cwd=cwd)
            git("commit", "-q", "-m", "x", cwd=cwd)
            return git("rev-parse", "HEAD", cwd=cwd)

        def need() -> bool:
            return dev.test_mutation_needed()[0]

        def why() -> str:
            return " | ".join(dev.test_mutation_needed()[1])

        git("init", "-q", "-b", "main")
        base = commit({"tests/mutate.py": "1\n", "tests/test_structure.py": "1\n",
                       "tests/test_dev.py": "1\n", "scripts/mutate.py": "1\n"})
        real = dev.ROOT
        dev.ROOT = repo
        old_env = {k: os.environ.get(k) for k in ("GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL")}
        os.environ.update({"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty)})
        try:
            # ссылки нет: как раньше — только рабочее дерево, и вслух
            res.check("нет origin/main, чисто — не гнать", need(), False)
            res.ok("нет origin/main — сказано строкой", "origin/main нет" in why(), why())
            write({"tests/mutate.py": "dirty\n"})
            res.check("нет origin/main, правка сторожа в дереве — гнать", need(), True)
            git("checkout", "-q", "--", "tests/mutate.py")

            git("update-ref", "refs/remotes/origin/main", base)
            res.check("main = origin/main, чисто — не гнать", need(), False)
            res.ok("причина называет базу и точку расхождения",
                   "origin/main" in why() and base[:8] in why(), why())
            other = commit({"tests/test_dev.py": "2\n", "scripts/mutate.py": "2\n"})
            res.check("main впереди коммитом не сторожей (и mutate.py вне tests/) — не гнать",
                      need(), False)
            guard = commit({"tests/test_structure.py": "2\n"})
            res.check("main впереди коммитом в test_structure.py (посадка) — гнать", need(), True)
            res.ok("причина называет файл из коммитов", "tests/test_structure.py" in why(), why())
            commit({"tests/test_dev.py": "3\n"})
            res.check("сторож в середине незапушенных коммитов — гнать", need(), True)

            git("update-ref", "refs/remotes/origin/main", guard)
            res.check("всё запушено, чисто — не гнать", need(), False)
            write({"tests/test_structure.py": "dirty\n"})
            res.check("незакоммиченная правка сторожа — гнать", need(), True)
            res.ok("причина называет рабочее дерево", "в рабочем дереве: tests/test_structure.py"
                   in why(), why())
            git("checkout", "-q", "--", "tests/test_structure.py")
            write({"tests/test_structure.py": "staged\n"})
            git("add", "tests/test_structure.py")
            res.check("сторож только в индексе — гнать", need(), True)
            git("reset", "-q", "--hard")
            write({"tests/new/mutate.py": "1\n"})
            res.check("новый неотслеживаемый сторож в новой папке — гнать", need(), True)
            (repo / "tests/new/mutate.py").unlink()
            git("mv", "tests/mutate.py", "tests/mutate_old.py")
            res.check("сторож переименован (уходит старое имя) — гнать", need(), True)
            git("reset", "-q", "--hard")
            res.check("после отката чисто — не гнать", need(), False)

            # origin/main ушёл вперёд чужим сторожем: наше дерево он не трогает
            head = git("rev-parse", "HEAD")
            git("checkout", "-q", "-b", "elsewhere")
            ahead = commit({"tests/mutate.py": "remote\n"})
            git("checkout", "-q", "main")
            git("update-ref", "refs/remotes/origin/main", ahead)
            res.check("origin/main впереди сторожем, которого у нас нет — не гнать",
                      need(), False)
            git("update-ref", "refs/remotes/origin/main", head)

            git("checkout", "-q", "--detach", other)
            git("update-ref", "refs/remotes/origin/main", base)
            res.check("detached HEAD без сторожей — не гнать", need(), False)
            git("checkout", "-q", "--detach", guard)
            res.check("detached HEAD с коммитом сторожа — гнать", need(), True)
            git("checkout", "-q", "main")

            git("checkout", "-q", "--orphan", "lonely")
            orphan = commit({"x.txt": "1\n"})
            git("checkout", "-q", "-f", "main")
            git("clean", "-qfd")
            git("update-ref", "refs/remotes/origin/main", orphan)
            res.check("нет общей истории с origin/main — гнать", need(), True)
            git("update-ref", "refs/remotes/origin/main", head)

            wt = pathlib.Path(tmp) / "wt"
            git("worktree", "add", "-q", "-b", "feature", str(wt), "main")
            dev.ROOT = wt
            res.check("worktree, ветка без правок — не гнать", need(), False)
            commit({"tests/mutate.py": "wt\n"}, cwd=wt)
            res.check("worktree, коммит сторожа в ветке — гнать", need(), True)
        finally:
            dev.ROOT = real
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v



def _mutate_cli(*args: str) -> subprocess.CompletedProcess:
    """`mutate.py` подпроцессом: он импортирует `app.db` с деревом программы, а
    в процессе прогона это чужой модуль (как у `test_layout_names`)."""
    return subprocess.run([sys.executable, str(ROOT / "tests" / "mutate.py"), *args],
                          cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                          errors="replace")


def _job_block(wf: str, job: str) -> str:
    """Текст работы `job:` в workflow — до следующей работы. Частями идут две
    работы, и список `part:` надо брать у своей: первый в файле — чужой."""
    m = re.search(rf"^  {job}:\s*$", wf, re.M)
    if not m:
        return ""
    rest = wf[m.end():]
    nxt = re.search(r"^  \S", rest, re.M)
    return rest[:nxt.start()] if nxt else rest


def _ci_mutation_problems(wf: str) -> list[tuple[str, str]]:
    """(проверка, что не так) по работе мутации в workflow; пусто — зелёная."""
    block = _job_block(wf, "mutation")
    got = _ci_parts_list(block)
    run = r"tests\mutate.py --part ${{ matrix.part }}/${{ strategy.job-total }}"
    return [
        ("в workflow есть работа мутации", "" if block else "нет `mutation:`"),
        ("у мутации есть список частей", "" if got else "нет `part: [...]`"),
        ("части мутации — ровно 1..N подряд",
         "" if got == list(range(1, len(got) + 1)) else f"{got}"),
        ("частей мутации больше одной", "" if len(got) > 1 else str(got)),
        ("часть мутации гонится с N = числом работ", "" if run in block else f"нет {run!r}"),
        ("имя работы — «<имя> k/N» (его читает release.ci_verdict)",
         "" if re.search(r"^\s*name:.*\$\{\{ matrix\.part \}\}/\$\{\{ strategy\.job-total \}\}\s*$",
                         block, re.M) else "имя без k/N"),
        # облако зовёт свой tests/mutate.py через «/», движок — через «\»
        ("мутации целиком без --part нет",
         "есть" if re.search(r"tests\\mutate\.py\s*$", block, re.M) else ""),
    ]


def _cover_problems(every: list, parts: list) -> list[str]:
    """Что не так с делением: потерянные, двойные и чужие ключи."""
    flat = [k for p in parts for k in p]
    return ([f"нет {k}" for k in every if k not in flat]
            + [f"дважды {k}" for k in sorted(set(flat)) if flat.count(k) > 1]
            + [f"чужой {k}" for k in sorted(set(flat) - set(every))])


def suite_mutate_parts(res: Result) -> None:
    """Части мутации — каждая правка ровно по разу, итог частями молчанием не зеленеет.

    Мутация идёт частями (`mutate.py --part k/N`): `.\\dev mutate -j N` разом и
    CI матрицей. Потерянная мутация не краснеет нигде — её просто никто не
    гонит, и сломанный сторож остаётся незамеченным. Поэтому здесь — что
    деление тем же кодом, что у прогона, покрывает всё при любом N; что работа
    CI — ровно 1..N частей; что сводка `dev mutate` красна при любом молчании;
    и сами эти проверки — на сломанных вариантах, каждый обязан краснеть.
    """
    import json
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")

    r = _mutate_cli("--list")
    every = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else []
    res.ok("мутации нашлись", len(every) > 100, f"код {r.returncode}, ключей {len(every)}")
    res.check("ключи не повторяются", len(set(every)), len(every))
    for n in (1, 2, 3, 4, 6, 10):
        r = _mutate_cli("--list", "--parts", str(n))
        parts = json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else []
        res.check(f"n={n}: частей {n}", len(parts), n)
        res.check(f"n={n}: каждая правка ровно в одной части", _cover_problems(every, parts), [])
        sizes = [len(p) for p in parts] or [0]
        res.ok(f"n={n}: части ровные (разница не больше одного)",
               max(sizes) - min(sizes) <= 1, str(sizes))
    # сторож деления сам краснеет на сломанном делении
    halves = [every[::2], every[1::2]]
    for what, broken in {"правка потерялась": [halves[0], halves[1][:-1]],
                         "правка дважды": [halves[0] + halves[1][:1], halves[1]],
                         "чужой ключ": [halves[0], halves[1] + ["M99999"]]}.items():
        res.ok(f"сторож деления краснеет: {what}", bool(_cover_problems(every, broken)),
               "зелёный на сломанном делении")
    for bad in ("0/3", "4/3", "x"):
        r = _mutate_cli("--part", bad)
        res.check(f"часть {bad} отвергнута до работы", r.returncode, 2)

    wf = _workflow()
    for label, why in _ci_mutation_problems(wf):
        res.ok(label, not why, why)
    block = _job_block(wf, "mutation")
    line = re.search(r"^\s*part:\s*\[[^\]]*\]", block, re.M)
    run = r"tests\mutate.py --part ${{ matrix.part }}/${{ strategy.job-total }}"

    def swap(old: str, new: str) -> str:
        return wf.replace(block, block.replace(old, new)) if old else ""

    lst = line.group(0) if line else ""
    broken = {
        "часть потерялась (1, 2, 4)": swap(lst, "part: [1, 2, 4]"),
        "часть дважды (1, 2, 2)": swap(lst, "part: [1, 2, 2]"),
        "одна часть": swap(lst, "part: [1]"),
        "списка частей нет": swap(lst, ""),
        "N в команде числом": swap(run, r"tests\mutate.py --part ${{ matrix.part }}/4"),
        "мутация целиком": swap(run, r"tests\mutate.py"),
        "имя без k/N": swap("Мутация сторожей ${{ matrix.part }}/${{ strategy.job-total }}",
                            "Мутация сторожей"),
    }
    for what, text in broken.items():
        red = [lb for lb, why in _ci_mutation_problems(text) if why]
        res.ok(f"сторож CI мутации краснеет: {what}", bool(red), "зелёный на сломанном workflow")

    # сводка `dev mutate -j`
    class _Proc:
        def __init__(self, code):
            self.returncode = code

    class _Fake:
        def __init__(self, label, code, rep):
            self.label, self.proc, self._rep, self.log = label, _Proc(code), rep, "log"

        def result(self):
            return self._rep

    def rep(*keys, bad=()):
        return {"part": None, "ran": list(keys), "bad": list(bad), "clean": [], "secs": 1.0}

    def code(parts, expected):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = dev._mutate_summary(parts, expected, 1.0)
        return got, out.getvalue()

    exp = ["M0", "M1", "L0"]
    good = [_Fake("часть 1/2", 0, rep("M0", "L0")), _Fake("часть 2/2", 0, rep("M1"))]
    res.check("все части зелёные, все правки на месте — зелёный", code(good, exp)[0], 0)
    res.check("сторож молчит в части — красный",
              code([good[0], _Fake("часть 2/2", 1, rep("M1", bad=["правило «x» молчит"]))],
                   exp)[0], 1)
    res.check("часть упала без отчёта — красный",
              code([good[0], _Fake("часть 2/2", 3221225786, None)], exp)[0], 1)
    res.check("часть с отчётом, но кодом аварии — красный",
              code([good[0], _Fake("часть 2/2", 3221225786, rep("M1"))], exp)[0], 1)
    res.check("часть с кодом 1 без находок — красный",
              code([good[0], _Fake("часть 2/2", 1, rep("M1"))], exp)[0], 1)
    res.check("правка не прошла ни в одной части — красный", code(good, exp + ["M2"])[0], 1)
    res.check("правка прошла дважды — красный",
              code([good[0], _Fake("часть 2/2", 0, rep("M1", "M0"))], exp)[0], 1)
    twin = ["набор красный ДО мутаций — сначала почини правило"]
    _, text = code([_Fake("часть 1/2", 1, rep("M0", "L0", bad=twin)),
                    _Fake("часть 2/2", 1, rep("M1", bad=twin))], exp)
    res.check("одинаковая находка двух частей — одной строкой", text.count(twin[0]), 1)

    # кто куда зовёт: -j 1 — по-старому, -j N — частями, `dev test` — теми же частями
    calls: list = []
    saved = dev.run, dev.run_mutate_parts, dev.cmd_mutate, dev.test_mutation_needed
    locks = _own_locks()
    locks.__enter__()
    try:
        dev.run = lambda cmd, *a, **k: calls.append(("run", [str(c) for c in cmd])) or 0
        dev.run_mutate_parts = lambda jobs: calls.append(("parts", jobs)) or 0
        with contextlib.redirect_stdout(io.StringIO()):
            dev.cmd_mutate(["-j", "1"])
            dev.cmd_mutate(["-j", "4"])
            dev.cmd_mutate(["--part", "2/3"])
        res.check("dev mutate -j 1 — одним процессом, без частей",
                  [c[0] for c in calls], ["run", "parts", "run"])
        res.ok("dev mutate -j 1 зовёт mutate.py без аргументов",
               calls[0][1][-1].endswith("mutate.py"), str(calls[0][1]))
        res.check("dev mutate -j 4 — четыре части", calls[1][1], 4)
        res.check("dev mutate --part 2/3 — уходит в mutate.py как есть",
                  calls[2][1][-2:], ["--part", "2/3"])
        got: list = []
        dev.test_mutation_needed = lambda *a, **k: (True, ["тронуты"])
        dev.cmd_mutate = lambda argv: got.append(list(argv)) or 1
        with contextlib.redirect_stdout(io.StringIO()):
            stop = [dev.cmd_test(["-j", "3"]), dev.cmd_test(["-j", "1"])]
        res.check("dev test зовёт мутацию теми же частями", got, [["-j", "3"], ["-j", "1"]])
        res.check("красная мутация останавливает прогон", stop, [1, 1])
    finally:
        dev.run, dev.run_mutate_parts, dev.cmd_mutate, dev.test_mutation_needed = saved
        locks.__exit__(None, None, None)


@contextlib.contextmanager
def _own_locks():
    """Своя папка замков на время набора: живой прогон соседа (или тот `dev test`,
    что гонит этот набор) держит настоящий замок машины, и набор ждал бы его.
    Подписи держателя-родителя и «мутация уже прошла» из окружения тоже убираются."""
    keys = ("DP_LOCKS", "DP_HEAVY_HELD", "DP_MUTATION_DONE", "DP_SESSION")
    was = {k: os.environ.pop(k, None) for k in keys}
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["DP_LOCKS"] = str(pathlib.Path(tmp) / "locks")
        try:
            yield pathlib.Path(tmp)
        finally:
            for k in keys:
                os.environ.pop(k, None)
            for k, v in was.items():
                if v is not None:
                    os.environ[k] = v


_HOLDER = ("import sys, time; sys.path.insert(0, sys.argv[1]); import dev; "
           "lock = dev.take_heavy('test -j 10'); print('held', flush=True); time.sleep(120)")
# Настоящий интерпретатор, а не обёртка venv: у обёртки свой процесс, и её смерть
# держателя не убивает — замок жил бы дальше у ребёнка.
_PY = getattr(sys, "_base_executable", None) or sys.executable
_PROBE = ("import sys; sys.path.insert(0, sys.argv[1]); import dev; "
          "print(type(dev.take_heavy('probe', wait=False)).__name__)")


def suite_heavy_lock(res: Result) -> None:
    """Тяжёлые прогоны машины ждут друг друга через один замок.

    Два тяжёлых прогона разом давали ложное красное (таймауты подписи PDF,
    vitest, замеры движения), а «можно» раздавалось руками. Замок — мьютекс
    Windows: держатель умер — следующий берёт его сам, без уборки файла.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    scripts = str(ROOT / "scripts")
    with _own_locks():
        p = subprocess.Popen([_PY, "-c", _HOLDER, scripts],
                             env={**os.environ, "DP_SESSION": "сосед"},
                             stdout=subprocess.PIPE, text=True, encoding="utf-8")
        mine = None
        try:
            res.check("держатель взял замок", p.stdout.readline().strip(), "held")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                got = dev.take_heavy("mutate", wait=False)
            res.ok("--no-wait при чужом замке — отказ", got is None)
            res.ok("отказ называет держателя: сессию, команду, PID",
                   all(s in out.getvalue() for s in ("сосед", "test -j 10", str(p.pid))),
                   out.getvalue())
            saved = dev.run_mutate_parts
            dev.run_mutate_parts = lambda jobs: 0
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = dev.cmd_mutate(["--no-wait", "-j", "2"])
            finally:
                dev.run_mutate_parts = saved
            res.check("dev mutate --no-wait при чужом замке — код занятости", code, dev.BUSY)
            out = io.StringIO()
            t0 = time.monotonic()
            with contextlib.redirect_stdout(out):
                got = dev.take_heavy("mutate", wait=True, tick=1, patience=4.5)
            waited = time.monotonic() - t0
            res.ok("второй ждёт, пока держатель жив", got is None and waited >= 4,
                   f"{waited:.1f} с")
            res.ok("ждущий раз в тик пишет, кого ждёт",
                   out.getvalue().count("Жду замок") >= 2 and "сосед" in out.getvalue(),
                   out.getvalue())

            p.kill()                       # смерть без release: так умирает упавшая сессия
            p.wait(10)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                mine = dev.take_heavy("mutate", wait=False)
            res.ok("держатель умер — замок снят сам, без уборки", mine is not None, out.getvalue())
            if sys.platform == "win32":
                res.ok("…и сказано, что прошлый умер", "умер" in out.getvalue(), out.getvalue())
            info = dev.heavy_holder() or {}
            res.check("подпись — у нового держателя", info.get("pid"), os.getpid())
            res.check("подпись называет команду", info.get("what"), "mutate")

            inner = dev.take_heavy("inner", wait=False)
            res.ok("вложенный вызов того же процесса замок не ждёт",
                   inner is not None and inner is not mine)
            inner.release()
            res.ok("…и, отпуская, не снимает внешний", dev._HELD is mine)

            def probe(env: dict, want: str) -> bool:
                return subprocess.run([_PY, "-c", _PROBE, scripts], env=env,
                                      capture_output=True, text=True, encoding="utf-8",
                                      timeout=60).stdout.strip().splitlines()[-1:] == [want]

            res.ok("ребёнок держателя второй раз не ждёт", probe(dict(os.environ), "_Nested"))
            stranger = {k: v for k, v in os.environ.items() if k != "DP_HEAVY_HELD"}
            res.ok("чужой процесс при живом держателе — занято", probe(stranger, "NoneType"))
            forged = {**stranger, "DP_HEAVY_HELD": "4"}
            res.ok("чужой с выдуманным DP_HEAVY_HELD — занято", probe(forged, "NoneType"))
            mine.release()
            mine = None
            res.ok("отпущенный замок — подписи нет", dev.heavy_holder() is None)
            res.ok("DP_HEAVY_HELD снят", "DP_HEAVY_HELD" not in os.environ)
            res.ok("после отпускания замок берёт следующий", probe(stranger, "_Heavy"))
        finally:
            if p.poll() is None:
                p.kill()
                p.wait(10)
            if dev._HELD is not None:
                dev._HELD.release()


def suite_heavy_who(res: Result) -> None:
    """Кто берёт замок: весь прогон, мутация, bench, vitest целиком, motion_check.

    Точечный `dev test <фильтр>` без мутации и vitest одного файла — лёгкие:
    замок на них остановил бы сессию, чинящую свой набор, на весь чужой прогон.
    Мутация, которую `test` зовёт сам, предупреждается строкой ДО старта.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    seen: list = []
    names = ("run", "run_parts", "run_mutate_parts", "_bench_body", "system_python",
             "test_mutation_needed", "tree_paths", "bundle_state")
    saved = {n: getattr(dev, n) for n in names}

    def mark(*a, **k):
        seen.append(dev._HELD is not None)
        return 0

    def call(fn, argv, mutation=False) -> tuple[int, str]:
        seen.clear()
        dev.test_mutation_needed = lambda *a, **k: (mutation, ["тронуты" if mutation else "нет"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = fn(argv)
        return code, out.getvalue()

    with _own_locks():
        try:
            dev.run = dev.run_parts = dev.run_mutate_parts = dev._bench_body = mark
            dev.system_python = lambda: "python"
            dev.bundle_state = lambda *a: (True, "бандл свежий")
            for label, fn, argv, heavy in (
                    ("test без фильтра", dev.cmd_test, ["-j", "2"], [True]),
                    ("test с фильтром, сторожа не тронуты", dev.cmd_test, ["-j", "2", "Рутина"],
                     [False]),
                    ("mutate", dev.cmd_mutate, ["-j", "2"], [True]),
                    ("bench", dev.cmd_bench, [], [True]),
                    ("motion", dev.cmd_motion, ["--only", "menu"], [True])):
                call(fn, argv)
                res.check(f"{label}: {'под замком' if heavy[0] else 'без замка'}", seen, heavy)
            if (dev.FRONTEND / "node_modules" / "vitest" / "vitest.mjs").is_file():
                call(dev.cmd_vitest, [])
                res.check("vitest целиком — под замком", seen, [True])
                call(dev.cmd_vitest, ["src/x.test.ts"])
                res.check("vitest одним файлом — без замка", seen, [False])
            else:
                res.ok("vitest: нет node_modules — пропуск", True)

            code, out = call(dev.cmd_test, ["-j", "2", "Рутина"], mutation=True)
            res.check("фильтр, но сторожа тронуты: мутация и прогон — под замком", seen,
                      [True, True])
            res.ok("предупреждение о полной мутации — до старта, с подсказкой --no-mutate",
                   "ПОЛНАЯ мутация" in out and "--no-mutate" in out, out)
            code, out = call(dev.cmd_test, ["-j", "2", "Рутина", "--no-mutate"], mutation=True)
            res.check("--no-mutate с фильтром: без мутации и без замка", seen, [False])
            res.ok("…и громко сказано, что мутация пропущена", "ПРОПУЩЕНА" in out, out)
            code, out = call(dev.cmd_test, ["-j", "2", "--no-mutate"], mutation=True)
            res.check("--no-mutate без фильтра — отказ", (code, seen), (2, []))

            dev.tree_paths = lambda: []
            os.environ["DP_MUTATION_DONE"] = dev.git("rev-parse", "HEAD")
            code, out = call(dev.cmd_test, ["-j", "2"], mutation=True)
            res.check("мутация уже прошла на этом коммите — второй раз не гонится", seen, [True])
            res.ok("…и это сказано строкой", "уже прошла" in out, out)
            os.environ["DP_MUTATION_DONE"] = "0" * 40
            call(dev.cmd_test, ["-j", "2"], mutation=True)
            res.check("отметка о мутации другого коммита не в счёт", seen, [True, True])
            dev.bundle_state = lambda *a: (False, "нет бандла")
            for label, fn in (("motion", dev.cmd_motion), ("bench", dev.cmd_bench)):
                code, out = call(fn, [])
                res.check(f"{label} без собранного клиента — отказ, стенд не идёт", (code, seen),
                          (2, []))
                res.ok(f"…{label} говорит, что собрать", "нет бандла" in out, out)
        finally:
            for n, v in saved.items():
                setattr(dev, n, v)


@contextlib.contextmanager
def _git_repo(dev):
    """Временный репозиторий без глобального конфига git, и `dev.ROOT` смотрит в него."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = pathlib.Path(tmp) / "repo"
        repo.mkdir()
        empty = pathlib.Path(tmp) / "empty.gitconfig"
        empty.write_text("", encoding="utf-8")
        genv = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty),
                "GIT_AUTHOR_NAME": "dp", "GIT_AUTHOR_EMAIL": "dp@example.invalid",
                "GIT_COMMITTER_NAME": "dp", "GIT_COMMITTER_EMAIL": "dp@example.invalid"}
        was = {k: os.environ.get(k) for k in genv}
        os.environ.update(genv)
        real = dev.ROOT

        def git(*args: str, cwd: pathlib.Path = repo) -> str:
            return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                                  text=True, encoding="utf-8").stdout.strip()

        def write(files: dict, cwd: pathlib.Path = repo) -> None:
            for rel, text in files.items():
                (cwd / rel).parent.mkdir(parents=True, exist_ok=True)
                (cwd / rel).write_bytes(text.encode("utf-8"))

        def commit(files: dict, cwd: pathlib.Path = repo) -> str:
            write(files, cwd)
            git("add", "-A", cwd=cwd)
            git("commit", "-q", "-m", "x", cwd=cwd)
            return git("rev-parse", "HEAD", cwd=cwd)

        git("init", "-q", "-b", "main")
        dev.ROOT = repo
        try:
            yield pathlib.Path(tmp), repo, git, write, commit
        finally:
            dev.ROOT = real
            for k, v in was.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


_OLD_PY = "# \u26d4 старое правило\nx = 1\n"
_NEW_PY = _OLD_PY + (
    'y = "28.11.2026"          # данные засева\n'
    "# \u26d4 новое правило\n"
    "def f():\n"
    '    """Почему так: решили 28.11."""\n'
    '    return "\u26d4 строка-данные"\n')
_TEST_PY = (
    "def suite_x(res):\n"
    '    res.ok("сегодня 28.11 открыто", True)\n'
    '    res.check("ответ", reply, ["vineri 04.12, 09:00"])\n'
    '    clock = "суббота 28.11.2026"\n'
    "    # суббота 28.11.2026 — день засева\n"
    'SUITES = [("Набор волна 2б", suite_x)]\n')
_TSX = (
    "const last = '28.11.2026' // засев\n"
    'const url = "http://x \u26d4"\n'
    "const re = /\\/\\/ \u26d4/\n"
    "// Олег просил\n"
    "it('\u2b50 имя теста', () => {})\n"
    "describe(`версия 2.10.2 и 1.20.0`, () => {})\n"
    "const t = `многострочная\n"
    "\u26d4 строка`\n"
    "/* 28.11 — блок */\n")
_RS = ("let c = '\"'; // \u26a0\ufe0f почему\n"
       'let s = "// \u26d4";\n'
       "fn a<'a>(x: &'a str) {} // выпуск Б\n")
_CSS = '.a { content: "\u26d4"; }\n.b { color: red; } /* \u26a0 */\n'
_PS1 = '$a = "# \u26d4"  # координатор\n<#\n \u2b50 блок\n#>\n$b = 1\n'


def suite_comments(res: Result) -> None:
    """`dev comments` — знаки, имена, даты и коды этапов в комментариях добавленных строк.

    Ручной grep по всей строке путал тестовые данные с историей; здесь
    смотрятся только комментарии, docstring'и и имена тестов, а дата в данных,
    образце вывода или после дня недели находкой не считается.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    with _git_repo(dev) as (_tmp, repo, git, write, commit):
        base = commit({"bot/old.py": _OLD_PY, "bot/notes.md": "x\n"})
        commit({"tests/test_x.py": _TEST_PY, "shell/src/main.rs": _RS})
        write({"bot/old.py": _NEW_PY, "bot/notes.md": "\u26d4 заметка\n",
               "frontend/src/a.test.tsx": _TSX, "frontend/src/s.css": _CSS,
               "scripts/x.ps1": _PS1, "docs/out.py": "# \u26d4 вне папок\n"})
        hits = dev.comment_findings(base)
        got = {(p, ln) for p, ln, _t, _w in hits}
        want = {("bot/old.py", 4), ("bot/old.py", 6),
                ("tests/test_x.py", 2), ("tests/test_x.py", 6),
                ("frontend/src/a.test.tsx", 4), ("frontend/src/a.test.tsx", 5),
                ("frontend/src/a.test.tsx", 9),
                ("shell/src/main.rs", 1), ("shell/src/main.rs", 3),
                ("frontend/src/s.css", 2),
                ("scripts/x.ps1", 1), ("scripts/x.ps1", 3)}
        res.ok("исходники нашлись: находки есть", bool(hits))
        for p, ln in sorted(want):
            res.ok(f"находка: {p}:{ln}", (p, ln) in got, repr(sorted(got)))
        res.check("лишних находок нет (данные, образцы, старые строки, .md, чужие папки)",
                  sorted(got - want), [])
        kinds = {(p, ln): w for p, ln, _t, w in hits}
        res.check("что нашлось — названо", [kinds.get(("tests/test_x.py", 6)),
                                            kinds.get(("frontend/src/a.test.tsx", 4)),
                                            kinds.get(("bot/old.py", 6))],
                  ["код этапа", "имя", "дата"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.cmd_comments([base])
        res.check("есть находки — код 1", code, 1)
        res.ok("печать — файл:строка: текст",
               "bot/old.py:4: # \u26d4 новое правило" in out.getvalue(), out.getvalue())
        git("add", "-A")
        git("commit", "-q", "-m", "y")
        with contextlib.redirect_stdout(io.StringIO()):
            res.check("с основанием HEAD при чистом дереве — код 0", dev.cmd_comments(["HEAD"]), 0)
            res.check("основания нет — код 2", dev.cmd_comments(["no-such-ref"]), 2)


def suite_ports(res: Result) -> None:
    """`dev port` — порт песочницы за именем сессии; занятый не выдаётся, протухшая запись снимается.

    Порты раздавались руками, и две сессии получали один: второй bind на
    Windows проходит, и запросы уходят старому процессу.
    """
    import json
    import socket
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    with _own_locks():
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        rng = (port, port)
        try:
            s.listen()
            res.check("слушаемый порт не выдаётся", dev.take_port("a", rng=rng)[0], None)
        finally:
            s.close()
        res.check("свободный — выдаётся", dev.take_port("a", rng=rng)[0], port)
        res.check("тому же имени — тот же порт", dev.take_port("a", rng=rng)[0], port)
        res.check("порт за другим именем не выдаётся, хоть сервер и не поднят",
                  dev.take_port("b", rng=rng)[0], None)
        res.check("порт Edge — свой вид записи: имя «a» его не получает",
                  dev.take_port("a", edge=True, rng=rng)[0], None)
        reg_file = dev._ports_file()
        reg = json.loads(reg_file.read_text(encoding="utf-8"))
        reg[str(port)]["t"] -= 2 * dev.PORT_TTL
        reg_file.write_text(json.dumps(reg), encoding="utf-8")
        got, why = dev.take_port("b", rng=rng)
        res.check("протухшая запись без слушателя снимается — порт достаётся другому", got, port)
        res.ok("…и это сказано", "протухшие сняты" in why, why)
        reg = json.loads(reg_file.read_text(encoding="utf-8"))
        reg[str(port)]["t"] -= 2 * dev.PORT_TTL
        reg_file.write_text(json.dumps(reg), encoding="utf-8")
        s = socket.socket()
        s.bind(("127.0.0.1", port))
        try:
            s.listen()
            res.check("старая запись, но порт слушается — не снимается", dev.take_port("c", rng=rng)[0],
                      None)
        finally:
            s.close()
        res.check("--free по имени снимает запись", dev.free_port_entry("b"), [str(port)])
        res.check("после --free порт свободен", dev.take_port("c", rng=rng)[0], port)
        lo, hi = dev.PORT_RANGE
        res.ok("диапазон песочниц не задевает 8088 и порт `up` по умолчанию",
               not (lo <= dev.INSTALLED_PORT <= hi) and not (lo <= dev.DEV_UP_PORT <= hi),
               f"{lo}–{hi}")
        res.ok("диапазоны песочниц и Edge не пересекаются",
               dev.PORT_RANGE[1] < dev.EDGE_RANGE[0] or dev.EDGE_RANGE[1] < dev.PORT_RANGE[0])


def suite_worktrees(res: Result) -> None:
    """`dev wt` — worktree сессии с junction'ами окружений; снятие не трогает их цель.

    Junction'ы `.venv-desktop` и `frontend\node_modules` надо снимать ДО
    `git worktree remove`, иначе удаление идёт сквозь них в главное дерево.
    Дерево с незакоммиченным не снимается.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    with _git_repo(dev) as (tmp, repo, git, write, commit):
        commit({".gitignore": ".venv-desktop/\nfrontend/node_modules/\n", "frontend/a.ts": "x\n"})
        write({".venv-desktop/marker.txt": "venv\n", "frontend/node_modules/m/index.js": "m\n"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.wt_add("s1", "feat/x")
        path = tmp / "sandbox" / "s1" / "wt"
        res.check("wt add — код 0", code, 0)
        res.ok("дерево — sandbox/<имя>/wt", path.is_dir(), out.getvalue())
        venv, mods = path / ".venv-desktop", path / "frontend" / "node_modules"
        res.ok("junction'ы заведены", os.path.isjunction(venv) and os.path.isjunction(mods)
               if sys.platform == "win32" else venv.is_symlink() and mods.is_symlink())
        res.ok("junction ведёт в главное дерево", (venv / "marker.txt").is_file())
        res.ok("своя папка временного рядом", (tmp / "sandbox" / "s1" / "temp").is_dir())
        st = subprocess.run(["git", "status", "--porcelain"], cwd=path, capture_output=True,
                            text=True).stdout.strip()
        res.check("junction'ы не делают дерево грязным", st, "")
        with contextlib.redirect_stdout(io.StringIO()):
            res.check("то же имя второй раз — отказ", dev.wt_add("s1", "feat/y"), 2)
            res.check("есть ветка и «от чего» — отказ", dev.wt_add("s2", "feat/x", "main"), 2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dev.cmd_wt(["ls"])
        res.ok("wt ls называет дерево, ветку и чистоту",
               "feat/x" in out.getvalue() and "чисто" in out.getvalue(), out.getvalue())

        write({"new.txt": "черновик\n"}, cwd=path)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.wt_rm("s1")
        res.check("незакоммиченное — отказ", code, 1)
        res.ok("…дерево и junction'ы на месте", path.is_dir() and os.path.lexists(venv)
               and (path / "new.txt").is_file(), out.getvalue())
        (path / "new.txt").unlink()

        extra = path / "frontend" / "extra"
        dev._make_junction(repo / "frontend", extra)
        with contextlib.redirect_stdout(io.StringIO()):
            code = dev.wt_rm("s1")
        res.check("чужая ссылка в дереве — отказ", code, 1)
        res.ok("…и цель чужой ссылки цела", (repo / "frontend" / "a.ts").is_file())
        dev._drop_junction(extra)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.wt_rm("s1")
        res.check("чистое дерево снимается", code, 0)
        res.ok("дерева нет", not path.exists(), out.getvalue())
        res.ok("окружения главного дерева целы",
               (repo / ".venv-desktop" / "marker.txt").is_file()
               and (repo / "frontend" / "node_modules" / "m" / "index.js").is_file())
        res.ok("ветка осталась", bool(git("branch", "--list", "feat/x")))
        res.ok("папка сессии осталась", (tmp / "sandbox" / "s1" / "temp").is_dir())
        with contextlib.redirect_stdout(io.StringIO()):
            res.check("снять несуществующее — отказ", dev.wt_rm("s1"), 2)


# Подставная пересборка карты: таблицу клиента пишет теми же строками с другими
# концами, саму карту — с настоящей правкой.
_FAKE_MAP = (
    "import pathlib, sys\n"
    "root = pathlib.Path(__file__).resolve().parents[1]\n"
    "if '--check' not in sys.argv:\n"
    "    (root / 'frontend/src/app/routes.ts').write_bytes(b'a\\nb\\n')\n"
    "    p = root / 'docs/map.md'\n"
    "    p.write_text(p.read_text() + 'new\\n')\n")


def suite_land(res: Result) -> None:
    """`dev land` — ветки сводятся --no-ff, ворота идут по порядку, красный шаг — стоп.

    Посадку проходили руками одной и той же цепочкой, с пропусками и отчётом
    словами. Здесь на шаг — строка таблицы с журналом; main не переводится.
    Ворота в наборе подставные: настоящие гоняет сама посадка.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    ran: list = []

    def gate(key: str, ok):
        def fn(log: pathlib.Path):
            ran.append(key)
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(f"{key}: журнал\n", encoding="utf-8")
            return ok, f"{key} итог"
        return key, fn

    def land(*args, **kw) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.land(*args, **kw)
        return code, out.getvalue()

    with _own_locks(), _git_repo(dev) as (tmp, repo, git, write, commit):
        base = commit({"a.txt": "1\n", "b.txt": "1\n"})
        for br, files in (("feat/a", {"a.txt": "2\n"}), ("feat/b", {"b.txt": "2\n"}),
                          ("feat/c", {"a.txt": "3\n"})):
            git("checkout", "-q", "-b", br, "main")
            commit(files)
        git("checkout", "-q", "main")

        code, out = land(["feat/a"], "ab", gates=[])
        res.ok("origin/main нет — посадка не начинается", code == 2 and "origin/main" in out, out)
        git("update-ref", "refs/remotes/origin/main", base)
        write({"a.txt": "грязно\n"})
        code, out = land(["feat/a"], "ab", gates=[])
        res.ok("правка отслеживаемого в главном дереве — не начинается",
               code == 2 and "отслеживаемых" in out, out)
        git("checkout", "-q", "--", "a.txt")
        write({"untracked.txt": "можно\n"})
        git("checkout", "-q", "-b", "ahead", "main")
        ahead = commit({"z.txt": "1\n"})
        git("checkout", "-q", "main")
        git("update-ref", "refs/remotes/origin/main", ahead)
        code, out = land(["feat/a"], "ab", gates=[])
        res.ok("main не равен origin/main — не начинается, сказано насколько",
               code == 2 and "позади 1" in out, out)
        git("update-ref", "refs/remotes/origin/main", base)

        home = tmp / "sandbox" / "land-ab"
        report, wt = home / "report.md", home / "wt"
        code, out = land(["feat/a", "feat/b"], "ab",
                         gates=[gate("g1", True), gate("g0", None), gate("g2", False),
                                gate("g3", True)])
        rep = report.read_text(encoding="utf-8")
        res.check("неотслеживаемое в главном дереве не мешает; красный шаг — код 1", code, 1)
        res.ok("дерево посадки — sandbox/land-<имя>/wt", wt.is_dir())
        res.check("после красного шаги не идут", ran, ["g1", "g0", "g2"])
        for row in ("| сведение feat/a | ок", "| сведение feat/b | ок", "| g1 | ок",
                    "| g0 | —", "| g2 | КРАСНОЕ"):
            res.ok(f"строка в таблице: {row}", row in rep, rep)
        res.ok("красное — с путём к журналу", "03-g2.log" in rep and "03-g2.log" in out, rep)
        res.ok("шага после красного в таблице нет", "| g3 |" not in rep, rep)
        res.check("ветки слиты --no-ff — два слияния",
                  git("rev-list", "--merges", "--count", f"{base}..land/ab"), "2")
        res.check("main не переведён", git("rev-parse", "main"), base)

        code, _ = land(["feat/a"], "ab", gates=[])
        res.check("ветка посадки уже есть, без --again — отказ", code, 1)

        ran.clear()
        code, out = land(["feat/a", "feat/b"], "ab", again=True, gates=[gate("g1", True)])
        res.check("--again и всё зелёное — код 0", code, 0)
        lines = [ln.strip() for ln in out.splitlines()]
        for cmd in ("git merge --ff-only land/ab", "git push origin main", ".\\dev wt rm land-ab"):
            res.ok(f"в конце отдельной строкой: {cmd}", cmd in lines, out)
        res.ok("в конце — команда CI с хешем вершины",
               any(ln.startswith(".\\dev ci ") for ln in lines), out)
        res.ok("сводка для отчёта — с хешем и шагами",
               "Сводка для отчёта:" in out and "- g1: ок" in out, out)
        res.check("main по-прежнему не переведён и не запушен",
                  (git("rev-parse", "main"), git("rev-parse", "origin/main")), (base, base))

        ran.clear()
        code, _ = land([], "ab", resume=True, start="g2", gates=[gate("g1", True), gate("g2", True)])
        res.check("--resume --from g2 — шаги до g2 пропущены", (code, ran), (0, ["g2"]))
        ran.clear()
        code, _ = land([], "ab", resume=True, skip={"g1"}, gates=[gate("g1", True), gate("g2", True)])
        res.check("--skip g1 — g1 не идёт", (code, ran), (0, ["g2"]))

        ran.clear()
        three = [gate("g1", True), gate("g2", True), gate("g3", True)]
        code, out = land(["feat/a", "feat/b"], "ab", again=True, gates=three, stop_before="g2")
        res.check("--stop-before g2 — пауза, код паузы, g2 не идёт", (code, ran),
                  (dev.LAND_PAUSED, ["g1"]))
        res.ok("…и сказано, как продолжить", "--resume --name ab --from g2" in out, out)
        ran.clear()
        code, out = land([], "ab", resume=True, start="g2", gates=three)
        rep = (tmp / "sandbox" / "land-ab" / "report.md").read_text(encoding="utf-8")
        res.check("продолжение с g2 — идут g2 и g3", (code, ran), (0, ["g2", "g3"]))
        res.ok("таблица продолжения хранит строки прошлого запуска",
               "| сведение feat/a | ок" in rep and "| g1 | ок" in rep and "| g3 | ок" in rep, rep)
        res.ok("…и сводка — целиком", "- g1: ок" in out and "- g3: ок" in out, out)
        res.ok("строка «пропущено (--from)» не затирает прошлый итог",
               "| g1 | — |" not in rep, rep)

        ran.clear()
        code, _ = land(["feat/a", "feat/c"], "ac", gates=[gate("g1", True)])
        rep = (tmp / "sandbox" / "land-ac" / "report.md").read_text(encoding="utf-8")
        res.check("конфликт — стоп до ворот", (code, ran), (1, []))
        res.ok("конфликт назван файлом", "конфликт в a.txt" in rep, rep)
        st = subprocess.run(["git", "status", "--porcelain"], cwd=tmp / "sandbox" / "land-ac" / "wt",
                            capture_output=True, text=True).stdout.strip()
        res.check("слияние отменено — дерево посадки чистое", st, "")
        with contextlib.redirect_stdout(io.StringIO()):
            res.check("--resume без имени при двух посадках — отказ", dev.cmd_land(["--resume"]), 2)

        # карта экранов: правка одних концов строк возвращается, настоящая — коммитом
        git("config", "core.autocrlf", "true")
        git("checkout", "-q", "-b", "feat/map", "main")
        commit({"frontend/src/app/routes.ts": "a\nb\n", "docs/map.md": "map\n",
                "scripts/screen_map.py": _FAKE_MAP})
        git("checkout", "-q", "main")
        code, out = land(["feat/map"], "map", gates=[])
        mwt = tmp / "sandbox" / "land-map" / "wt"
        rep = (tmp / "sandbox" / "land-map" / "report.md").read_text(encoding="utf-8")
        res.check("посадка с пересборкой карты — код 0", code, 0)
        res.ok("карта пересобрана и названа", "пересобрана: docs/map.md" in rep, rep)
        st = subprocess.run(["git", "status", "--porcelain"], cwd=mwt, capture_output=True,
                            text=True).stdout.strip()
        res.check("после карты дерево чистое (концы строк возвращены)", st, "")
        res.check("коммит карты — только настоящая правка",
                  git("show", "--name-only", "--format=", "land/map"), "docs/map.md")

        with contextlib.redirect_stdout(io.StringIO()):
            res.check("неизвестный шаг в --skip — отказ", dev.cmd_land(["--skip", "nope", "feat/a"]), 2)
            res.check("уборка посадки — своим `wt rm`", dev.wt_rm("land-ab"), 0)
        res.ok("…ветка посадки осталась", bool(git("branch", "--list", "land/ab")))
        write({"scripts/motion_check.py": "ap.add_argument('--only')\n"})
        res.check("стенд без своего --clock — обёртка", dev.mc_knows_clock(repo), False)
        write({"scripts/motion_check.py": 'ap.add_argument("--clock", default="")\n'})
        res.check("стенд со своим --clock — ключом стенда", dev.mc_knows_clock(repo), True)
        steps = list(dev.LAND_STEPS)
        res.ok("сборка клиента — до стендов", steps.index("build") < steps.index("motion-day"))
        bundle = repo / "bot" / "app" / "static" / "js" / "bundle.js"
        write({"frontend/src/x.ts": "x\n"})
        res.check("бандла нет — False", dev.bundle_state(repo)[0], False)
        write({"bot/app/static/js/bundle.js": "b\n"})
        old = time.time() - 3600
        os.utime(bundle, (old, old))
        res.check("бандл старше исходников — None", dev.bundle_state(repo)[0], None)
        os.utime(bundle, None)
        res.check("бандл свежее исходников — True", dev.bundle_state(repo)[0], True)
        res.check("шаги по умолчанию — те, что знает --skip",
                  [k for k, _ in dev._land_gates(wt, base, "22:30", home)], list(dev.LAND_STEPS))
    res.check("версия ruff — из workflow CI", dev.ci_ruff(ROOT),
              re.search(r"ruff==(\d+(?:\.\d+)+)", (ROOT / ".github" / "workflows" / "tests.yml")
                        .read_text(encoding="utf-8")).group(1))


def suite_land_no_stands(res: Result) -> None:
    """`dev land --no-stands "<причина>"` — без стендов экрана, только у правки мимо них.

    Посадка серверной починки шла больше часа, из них большую часть — стенды экрана,
    которые такую правку не проверяют. Ключ их пропускает, но с причиной, строкой
    отчёта «пропущено: <причина>», а не «ок», и только если ветки не трогают того,
    что стенды видят (`dev.STAND_SEEN`). Без ключа у такой правки — подсказка.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    ran: list = []
    why = "серверная правка печати"

    def gate(key: str, ok=True):
        def fn(log: pathlib.Path):
            ran.append(key)
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(f"{key}: журнал\n", encoding="utf-8")
            return ok, f"{key} итог"
        return key, fn

    gates = [gate("test"), *(gate(k) for k in dev.LAND_STANDS)]

    def land(*args, **kw) -> tuple[int, str]:
        ran.clear()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.land(*args, **kw)
        return code, out.getvalue()

    def cmd(argv: list) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.cmd_land(argv)
        return code, out.getvalue()

    res.ok("стенды экрана — шаги посадки", set(dev.LAND_STANDS) <= set(dev.LAND_STEPS),
           f"{dev.LAND_STANDS} против {dev.LAND_STEPS}")
    res.check("стенды — последние шаги посадки",
              list(dev.LAND_STEPS[-len(dev.LAND_STANDS):]), list(dev.LAND_STANDS))

    screen = {"feat/front": "frontend/src/a.ts", "feat/shell": "shell/src/main.rs",
              "feat/static": "bot/app/static/css/x.css", "feat/layout": "bot/app/core/layout.py",
              "feat/theme": "bot/app/core/theme.py"}
    with _own_locks(), _git_repo(dev) as (tmp, repo, git, write, commit):
        base = commit({"bot/app/core/pdf.py": "1\n", **{f: "1\n" for f in screen.values()}})
        git("update-ref", "refs/remotes/origin/main", base)
        for br, rel in (("feat/srv", "bot/app/core/pdf.py"), *screen.items()):
            git("checkout", "-q", "-b", br, "main")
            commit({rel: "2\n"})
        git("checkout", "-q", "main")

        code, out = cmd(["feat/srv", "--no-stands"])
        res.ok("--no-stands без причины — отказ словами", code == 2 and "причин" in out, out)
        code, out = cmd(["--no-stands", "feat/srv"])
        res.ok("ветка вместо причины — отказ", code == 2 and "это ветка" in out, out)
        for bad in ("--no-stands=", "--no-stands=  "):
            code, out = cmd(["feat/srv", bad])
            res.ok(f"пустая причина ({bad!r}) — отказ", code == 2 and "причин" in out, out)
        code, out = cmd(["feat/srv", "--no-stands", "--no-wait"])
        res.ok("ключ вместо причины — отказ", code == 2 and "причин" in out, out)
        res.ok("отказы — до посадки: ветки land/ нет", not git("branch", "--list", "land/*"))

        for br, rel in screen.items():
            code, out = land([br], "x", gates=gates, no_stands=why)
            res.ok(f"правка {rel} с --no-stands — отказ, файл назван",
                   code == 2 and rel in out and not ran, out)
        code, out = land(["feat/srv", "feat/front"], "x", gates=gates, no_stands=why)
        res.ok("две ветки, одна трогает экран — отказ", code == 2 and "frontend/src/a.ts" in out, out)
        res.ok("отказ — до сведения: ветки land/x нет", not git("branch", "--list", "land/x"))

        code, out = land(["feat/srv"], "srv", gates=gates, no_stands=why)
        rep = (tmp / "sandbox" / "land-srv" / "report.md").read_text(encoding="utf-8")
        res.check("серверная правка с --no-stands — зелёная, стенды не шли", (code, ran), (0, ["test"]))
        for key in dev.LAND_STANDS:
            res.ok(f"в отчёте: {key} — «пропущено: <причина>»", f"| {key} | — | пропущено: {why} |" in rep,
                   rep)
            res.ok(f"…{key} не «ок»", f"| {key} | ок |" not in rep, rep)
        res.ok("итог говорит, что стенды пропущены", f"без стендов экрана (--no-stands: {why})" in out, out)
        res.ok("подсказки при ключе нет", "можно пропустить" not in out, out)

        code, out = land(["feat/srv"], "srv", again=True, gates=gates)
        res.check("без ключа — полный набор", (code, ran), (0, ["test", *dev.LAND_STANDS]))
        res.ok("…и подсказка про --no-stands в начале",
               out.lstrip().startswith("Правка не трогает") and "--no-stands" in out, out)
        code, out = land(["feat/front"], "front", gates=gates)
        res.check("правка экрана без ключа — полный набор", (code, ran), (0, ["test", *dev.LAND_STANDS]))
        res.ok("…и без подсказки", "--no-stands" not in out, out)

        code, out = land([], "front", resume=True, gates=gates, no_stands=why)
        res.ok("продолжение посадки экрана с --no-stands — отказ", code == 2 and not ran, out)
        code, out = land(["feat/srv"], "srv", again=True, gates=gates, no_stands=why,
                         stop_before="bench")
        res.ok("пауза помнит ключ в команде продолжения",
               code == dev.LAND_PAUSED and f'--from bench --no-stands "{why}"' in out, out)
        code, out = land([], "srv", resume=True, start="bench", gates=gates, no_stands=why)
        rep = (tmp / "sandbox" / "land-srv" / "report.md").read_text(encoding="utf-8")
        res.ok("продолжение с ключом — bench «пропущено: <причина>»",
               code == 0 and not ran and f"| bench | — | пропущено: {why} |" in rep, rep)

        files, err = dev.stand_files(["main...feat/nope"])
        res.ok("неизвестная ветка — ошибка git, не «экран не тронут»", bool(err) and not files, err)
        code, out = land(["feat/nope"], "nope", gates=gates, no_stands=why)
        res.ok("…и с --no-stands — отказ", code == 2 and "не сравнить" in out, out)


def suite_retry_ci_heavy(res: Result) -> None:
    """Повтор упавших наборов честен, `dev ci` не перезапускает, `dev heavy` — под замком.

    Шаткий под нагрузкой набор (таймауты подписи PDF) повторяется один раз, но
    итог говорит, сколько упало и сколько прошло повтором. Красный CI после пуша
    называется с номером прогона и упавшими работами — без слепого перезапуска.
    """
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")

    class _Proc:
        def __init__(self, code):
            self.returncode = code

    class _Fake:
        def __init__(self, label, code, rep):
            self.label, self.proc, self._rep, self.log = label, _Proc(code), rep, "log"

        def result(self):
            return self._rep

    def rep(*suites, red=()):
        return {"passed": 1, "total": 2 if red else 1,
                "failed": [("x", "таймаут")] if red else [],
                "suites": [{"name": n, "checks": 1, "secs": 1.0, "red": int(n in red)}
                           for n in suites]}

    def code(parts, retried):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = dev._summary(parts, ["A", "B"], 1.0, retried)
        return got, out.getvalue()

    parts = [_Fake("часть 1/2", 1, rep("A", red=("A",))), _Fake("часть 2/2", 0, rep("B"))]
    got, out = code(parts, {"A": True})
    res.check("упавший прошёл повтором — итог зелёный", got, 0)
    res.ok("…но сказано: упало 1, повтор 1/1", "упало наборов 1, повтор 1/1" in out, out)
    res.ok("…и находки первого прогона напечатаны", "таймаут" in out, out)
    res.check("повтор тоже красный — итог красный", code(parts, {"A": False})[0], 1)
    res.check("без повтора — красный, как раньше", code(parts, {})[0], 1)
    res.check("красное без набора-виновника повтором не лечится",
              code([_Fake("часть 1/2", 1, {**rep("A"), "failed": [("x", "y")]}),
                    _Fake("часть 2/2", 0, rep("B"))], {"A": True})[0], 1)
    class _Again:
        def __init__(self, label, args, run_dir, tag):
            self.label, self.args, self.proc = label, list(args), _Proc(0)

        def done(self):
            return True

        def line(self):
            return self.label

        def result(self):
            return rep(self.args[0])

    saved_part, again = dev._Part, []
    dev._Part = lambda *a: again.append(_Again(*a)) or again[-1]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            got = dev._retry_failed([_Fake("ч", 1, rep("A", "B", red=("A",)))], None)
    finally:
        dev._Part = saved_part
    res.check("повторяется только упавший набор, по имени", [a.args for a in again], [["A"]])
    res.check("…и его повтор засчитан", got, {"A": True})
    many = [_Fake("ч", 1, rep(*"CDEFGH", red=tuple("CDEFGH")))]
    with contextlib.redirect_stdout(io.StringIO()):
        res.check(f"упало больше {dev.RETRY_MAX} — повтора нет", dev._retry_failed(many, None), {})

    import json
    calls: list = []
    answers = {
        "list": json.dumps([
            {"databaseId": 11, "workflowName": "tests", "status": "completed",
             "conclusion": "failure", "url": "u11", "event": "push"},
            {"databaseId": 12, "workflowName": "pages", "status": "completed",
             "conclusion": "success", "url": "u12", "event": "push"}]),
        "view": json.dumps({"jobs": [{"name": "Движок 2/6", "conclusion": "failure"},
                                     {"name": "lint", "conclusion": "success"}]}),
    }
    saved = dev._gh

    def fake_gh(*args):
        calls.append(args)
        return subprocess.CompletedProcess(["gh"], 0, answers[args[1]], "")

    dev._gh = fake_gh
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = dev.cmd_ci(["HEAD"])
        text = out.getvalue()
        res.check("красный CI — код 1", got, 1)
        res.ok("номер прогона и упавшая работа названы",
               "#11" in text and "Движок 2/6" in text and "--log-failed" in text, text)
        res.ok("зелёная работа красной не названа", "✗ lint" not in text, text)
        res.ok("перезапуска нет", not any("rerun" in a for a in calls), repr(calls))
        answers["list"] = json.dumps([{"databaseId": 13, "workflowName": "tests",
                                       "status": "in_progress", "conclusion": "", "url": "u",
                                       "event": "push"}])
        with contextlib.redirect_stdout(io.StringIO()):
            res.check("прогон ещё идёт — код 4", dev.cmd_ci(["HEAD"]), 4)
        answers["list"] = "[]"
        with contextlib.redirect_stdout(io.StringIO()):
            res.check("прогонов нет — код 2", dev.cmd_ci(["HEAD"]), 2)
    finally:
        dev._gh = saved

    seen: list = []
    real_run = dev.run
    with _own_locks():
        dev.run = lambda cmd, *a, **k: seen.append((list(cmd), dev._HELD is not None)) or 0
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                dev.cmd_heavy(["--no-wait", "python", "probe.py", "--x"])
                res.check("heavy без команды — отказ", dev.cmd_heavy([]), 2)
        finally:
            dev.run = real_run
    res.check("heavy: команда как есть, под замком", seen, [(["python", "probe.py", "--x"], True)])

    with tempfile.TemporaryDirectory() as tmp:
        log = pathlib.Path(tmp) / "vitest.log"
        log.write_text(" Test Files  117 passed (117)\n      Tests  1832 passed (1832)\n"
                       "   Duration  111.01s (environment 50%, tests 36%)\n", encoding="utf-8")
        res.check("итог шага vitest — строка проверок, не время", dev._log_verdict(log),
                  "Tests  1832 passed (1832)")
