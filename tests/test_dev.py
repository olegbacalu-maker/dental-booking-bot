"""`scripts/dev.py` — рутина разработки: то, что в ней решает за человека.

`.\\dev check` отвечает, есть ли что выпускать, и ошибка в обе стороны стоит
дорого: ложное «нечего» прячет готовую правку от клиник, ложное «изменено»
зовёт выпустить релиз, который не откатить и который везёт клиникам 30 МБ.
"""
from __future__ import annotations

import ast
import collections
import contextlib
import importlib
import io
import json
import os
import pathlib
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from harness import ROOT, Result  # noqa: E402


def suite_release_content(res: Result) -> None:
    """Тесты клиента и стенды оболочки — не содержание выпуска; репозиторий временный: CI берёт исходники без тегов."""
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
        # клинике едут оболочка и мастер — а стенды оболочки нет
        stands = commit({"shell/dev/run.ps1": "2\n"})
        native = commit({"shell/src/main.rs": "2\n", "installer/DentPilot.iss": "2\n"})

        real = dev.ROOT
        dev.ROOT = repo
        try:
            stat, tests = dev.shipped_since("v1.0.0", tests_only)
            res.check("коммит из одних тестов клиента — не содержание выпуска", stat, [])
            res.check("вычтенные тесты названы числом", tests, 3)
            # пара: без вычета те же тесты обязаны посчитаться — иначе
            # пустой счёт выше значил бы «git их не увидел», а не «вычтены»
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

            # dev check: правка одних комментариев выпуска не просит — exe везёт тот же код
            code0 = commit({"bot/app/m.py": "x = 1  # старое\n", "frontend/src/a.css": "a { b: c; }\n"})
            prose = commit({"bot/app/m.py": "x = 1  # новое\n", "frontend/src/a.css": "a { b: c; } /* x */\n"})
            stat, _t, bumped, only = dev.shipped_change(code0, prose)
            res.ok("одна проза в содержании выпуска — «только проза»", len(stat) == 2 and only, stat)
            bump = commit({"bot/app/version.py": 'APP_VERSION = "1.0.1"\n', "bot/app/m.py": "x = 1  # третье\n"})
            stat, _t, bumped, only = dev.shipped_change(prose, bump)
            res.ok("подъём версии и проза — «только проза», версия вычтена",
                   only and bumped == {"bot/app/version.py"}, (stat, bumped))
            code1 = commit({"bot/app/m.py": "x = 2  # третье\n", "frontend/src/a.css": "a { b: d; }\n"})
            stat, _t, _b, only = dev.shipped_change(bump, code1)
            res.ok("хоть одно настоящее изменение — есть что выпускать", len(stat) == 2 and not only, stat)
            stat, _t, _b, only = dev.shipped_change(code0, code1)
            res.ok("проза и код вперемешку — есть что выпускать", not only, stat)
            stat, _t, bumped, only = dev.shipped_change(code1, commit(
                {"bot/app/version.py": 'APP_VERSION = "1.0.2"\n'}))
            res.ok("один подъём версии — не «проза»: его считает «только подъём версии»",
                   len(stat) == 1 and len(bumped) == 1 and not only, (stat, bumped))
        finally:
            dev.ROOT = real
        # список ВКЛЮЧАЕТ требование — гниёт молча: переедет папка, и счёт
        # станет нулём навсегда (CLAUDE.md, тесты)
        missing = [p for p in dev.SHIPPED if not (ROOT / p).exists()]
        res.check("пути содержания выпуска есть в дереве", missing, [])
        res.check("строка проверки называет папки из SHIPPED", dev.shipped_areas(),
                  "bot/, frontend/, shell/, installer/")


def suite_child_temp(res: Result) -> None:
    """Временное запусков dev — на диске проекта, а не в %TEMP%: вернись оно на C, видно было бы только по диску."""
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
    """Песочница `up` — на диске проекта, а не в %LOCALAPPDATA%: поломку там видит лишь человек в обычном окне."""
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
    """`up` находит прошлый сервер на порту: живой сокет прогона — с первого раза, IPv4 и IPv6; без listen — нет."""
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
    """Части прогона CI — все наборы ровно по разу: потерянный набор не краснеет нигде, его просто никто не гонит."""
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
    """Мутация в CI — только когда тронуты сторожа; ошибка в сторону «не гнать» молчит, поэтому неясное — «гнать»."""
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
    """`dev test` зовёт мутацию и тогда, когда сторожа тронуты В КОММИТАХ; неясное — «гнать»: «не гнать» молчит."""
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
        dev.run_mutate_parts = lambda jobs, keys=None: calls.append(("parts", jobs)) or 0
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


def _ci_cloud_problems(wf: str) -> list[tuple[str, str]]:
    """(проверка, что не так) по работе облака в workflow; пусто — зелёная."""
    block = _job_block(wf, "cloud")
    got = _ci_parts_list(block)
    tail = " --part ${{ matrix.part }}/${{ strategy.job-total }}"
    return [
        ("облако в CI: части — ровно 1..N подряд, больше одной",
         "" if len(got) > 1 and got == list(range(1, len(got) + 1)) else f"{got}"),
        ("облако в CI: прогон и мутация — частью k/N, N = числом работ",
         ", ".join(f"нет {cmd + tail!r}" for cmd in ("tests/run_tests.py", "tests/mutate.py")
                   if not re.search(re.escape(f"run: python {cmd}{tail}") + r"\s*$", block, re.M))),
        ("облако в CI: имя работы — «<имя> k/N» (его читает release.ci_verdict)",
         "" if re.search(r"^\s*name:.*\S \$\{\{ matrix\.part \}\}/\$\{\{ strategy\.job-total \}\}\s*$", block, re.M)
         else "имя без k/N"),
    ]


# Облако в миниатюре: настоящие parts.py, harness.py и mutate.py, свои наборы и пары. DP_FAKE ломает прогон
# так, как он ломался бы на деле: часть умирает, набор не попадает ни в одну часть, проверка краснеет.
# Перевод вывода в UTF-8 — строками настоящего run_tests.py: пропадёт там — покраснеет здесь.
_CLOUD_RUN = """import os, pathlib, sys, tempfile, time
from harness import free_port, run
from parts import main
BREAK = os.environ.get("DP_FAKE", "")
NOTE = pathlib.Path(os.environ["DP_NOTE"])
def suite(i):
    def fn(res):
        if BREAK == "dies" and i == 2:
            os._exit(3)
        (NOTE / f"{i}.txt").write_text(f"{os.getpid()} {tempfile.gettempdir()} {free_port()}", encoding="utf-8")
        time.sleep(0.3)
        for k in range(i):
            res.check(f"набор {i}: {k}", BREAK == "red" and i == 5, False)
    return fn
SUITES = [(f"Набор {i}" + " чётный" * (i % 2 == 0), suite(i)) for i in range(1, 7)]
if BREAK == "lost" and "--part" in sys.argv:
    del SUITES[3]
sys.exit(main(SUITES, run, sys.argv[1:]))
"""
_CLOUD_SUITE = "from app import rule\n\ndef suite(res):\n    for k in 'abcde':\n        res.ok(f'правило {k}', getattr(rule, k) == 1)\n"
_CLOUD_MUT = """import os, sys
import real_mutate as m
BREAK = os.environ.get("DP_FAKE", "")
m.MUTATIONS = [(f"пара {k}", "app/rule.py", f"{k} = 1", f"{k} = 2", ["test_rule.suite"], f"правило {k}") for k in "abcde"]
if BREAK == "blind":
    m.MUTATIONS[1] = ("пара b", "app/rule.py", "b = 1", "b = 1  # x", ["test_rule.suite"], "правило b")
if BREAK == "stale":
    m.MUTATIONS[1] = ("пара b", "app/rule.py", "нет такого", "x", ["test_rule.suite"], "правило b")
if BREAK == "lost" and "--part" in sys.argv:
    real = m.jobs
    m.jobs = lambda: [j for j in real() if j[0] != "M3"]
if BREAK == "dies":
    real_pair = m._pair
    m._pair = lambda cloud, pair: os._exit(3) if pair[0] == "пара c" else real_pair(cloud, pair)
sys.exit(m.main(sys.argv[1:]))
"""


def _fake_cloud(root: pathlib.Path) -> pathlib.Path:
    cloud, real = root / "cloud", ROOT / "cloud" / "tests"
    (cloud / "tests").mkdir(parents=True)
    (cloud / "app").mkdir()
    for name, to in (("parts.py", "parts.py"), ("harness.py", "harness.py"), ("mutate.py", "real_mutate.py")):
        shutil.copyfile(real / name, cloud / "tests" / to)
    utf8 = [x for x in (real / "run_tests.py").read_text(encoding="utf-8").splitlines(True) if x.startswith("sys.std")]
    for rel, text in {"app/__init__.py": "", "app/auth.py": "def make_hash(p, iters=0):\n    return p\n",
                      "app/rule.py": "".join(f"{k} = 1\n" for k in "abcde"),
                      "tests/run_tests.py": "import sys\n" + "".join(utf8) + _CLOUD_RUN, "tests/mutate.py": _CLOUD_MUT,
                      "tests/test_rule.py": _CLOUD_SUITE}.items():
        (cloud / rel).write_text(text, encoding="utf-8")
    return cloud


def suite_cloud_parts(res: Result) -> None:
    """Облако частями: проверки ровно те же, что подряд; молчание части, набора или пары — красное."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    mutate = ROOT / "cloud" / "tests" / "mutate.py"

    def keys(*args: str) -> tuple[int, list]:
        r = subprocess.run([sys.executable, str(mutate), "--list", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env={**os.environ, "PYTHONUTF8": "1"})
        return r.returncode, json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 else []

    _, every = keys()
    res.ok("пары облака нашлись", len(every) > 100, len(every))
    for n in (2, 4, 10):
        got = [keys("--part", f"{k}/{n}")[1] for k in range(1, n + 1)]
        res.check(f"пары облака, n={n}: каждая ровно в одной части", _cover_problems(every, got), [])
    res.check("часть 4/3, пара M99999 и чужой ключ отвергнуты до работы",
              [keys(*a)[0] for a in (["--part", "4/3"], ["--keys", "M99999"], ["--since"])], [2, 2, 2])

    wf = _workflow()
    for label, why in _ci_cloud_problems(wf):
        res.ok(label, not why, why)
    block = _job_block(wf, "cloud")
    lst = re.search(r"part:\s*\[[^\]]*\]", block)
    tail = " --part ${{ matrix.part }}/${{ strategy.job-total }}"
    for what, old, new in (("часть потерялась", lst.group(0) if lst else "?", "part: [1, 2, 4]"),
                           ("одна часть", lst.group(0) if lst else "?", "part: [1]"),
                           ("прогон целиком", "run_tests.py" + tail, "run_tests.py"),
                           ("мутация целиком", "mutate.py" + tail, "mutate.py"),
                           ("имя без k/N", " ${{ matrix.part }}/${{ strategy.job-total }}\n    if:", "\n    if:")):
        text = wf.replace(block, block.replace(old, new))
        res.ok(f"сторож облака в CI краснеет: {what}",
               text != wf and any(why for _, why in _ci_cloud_problems(text)), "зелёный на сломанном workflow")

    with contextlib.redirect_stdout(io.StringIO()):
        verdict = importlib.import_module("release").ci_verdict
    base = re.search(r"^\s*name:\s*(.*\S) \$\{\{", block, re.M)
    base, n = base.group(1) if base else "?", len(_ci_parts_list(block))

    def ci(*names: str, **concl: str) -> str:
        return verdict([{"id": i, "name": x, "status": "completed", "conclusion": concl.get(f"at{i}", "success")}
                        for i, x in enumerate(names)])[0]

    parts = [f"{base} {k}/{n}" for k in range(1, n + 1)]
    res.check("publish: все части облака зелёные — green", ci("Движок 1/1", *parts), "green")
    res.check("publish: каждая пропавшая часть облака — не проверено, а не green",
              {ci("Движок 1/1", *(p for p in parts if p != gone)) for gone in parts}, {"pending"})
    res.check("publish: красная часть облака — red", ci("Движок 1/1", *parts, at2="failure"), "red")
    res.check("publish: у прежних тегов облако одной работой — зелёная green, красная red",
              [ci("Движок 1/1", base), ci("Движок 1/1", base, at1="failure")], ["green", "red"])

    saved = dev._CloudPart.cwd, dev._CloudPart.python, dev.cloud_python, dev.default_jobs, dev.heavy_run
    with _own_locks() as tmp:
        env = {k: os.environ.get(k) for k in ("DP_FAKE", "DP_NOTE", "DP_TEMP", "PYTHONIOENCODING")}
        note = tmp / "note"
        note.mkdir()
        # кодовая страница без кириллицы, как у сборщика CI
        os.environ.update({"DP_NOTE": str(note), "DP_TEMP": str(tmp / "temp"), "PYTHONIOENCODING": "cp1252"})
        dev._CloudPart.cwd = _fake_cloud(tmp)
        dev.cloud_python = lambda tree: pathlib.Path(sys.executable)

        def go(cmd, *argv: str, fake: str = "") -> tuple[int, str]:
            os.environ["DP_FAKE"] = fake
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cmd(list(argv))
            return code, out.getvalue()

        try:
            code, text = go(dev.cmd_cloud, "-j", "3")
            res.ok("прогон облака частями: все проверки всех частей в одной сумме, код 0",
                   code == 0 and "21/21 прошло, наборов 6 из 6" in text, text[-500:])
            seen = [f.read_text(encoding="utf-8").split() for f in sorted(note.glob("*.txt"))]
            res.check("частей три — три процесса, у каждого своя временная папка",
                      [len({r[0] for r in seen}), len({r[1] for r in seen}), len(seen)], [3, 3, 6])
            res.check("порт у каждого набора свой, хоть части идут разом", len({r[2] for r in seen}), 6)
            code, text = go(dev.cmd_cloud, "-j", "2", "набор 3")
            res.ok("фильтр — до деления: одна часть, один набор", code == 0 and "3/3 прошло, наборов 1 из 1" in text,
                   text[-300:])
            code, text = go(dev.cmd_cloud, "-j", "2", "чётный")
            res.ok("…и наборы, которые без фильтра легли бы в одну часть, делятся на обе",
                   code == 0 and "12/12 прошло, наборов 3 из 3" in text and "часть 2/2: ок" in text, text[-300:])
            code, text = go(dev.cmd_cloud, "-j", "3", fake="red")
            res.ok("красная проверка в части — красное, и она названа", code == 1 and "✗ набор 5: 0" in text, text[-500:])
            code, text = go(dev.cmd_cloud, "-j", "3", fake="dies")
            res.ok("пропавшая часть — красное: названы часть и её наборы, а не меньшее число молча",
                   code == 1 and "часть 2/3: упала" in text and "ни в одной части: Набор 2" in text
                   and "ни в одной части: Набор 5" in text, text[-700:])
            code, text = go(dev.cmd_cloud, "-j", "3", fake="lost")
            res.ok("набор выпал из всех частей — красное, хотя каждая часть зелёная",
                   code == 1 and "ни в одной части: Набор 4" in text and "упала" not in text, text[-700:])

            code, text = go(dev.cmd_cloud_mutate, "-j", "2")
            res.ok("мутация облака частями: каждая пара прошла, итог — последней строкой",
                   code == 0 and "прогонов 5 из 5" in text
                   and text.strip().splitlines()[-1] == "все сторожа краснеют (пар: 5)", text[-500:])
            code, text = go(dev.cmd_cloud_mutate, "-j", "2", "--keys", "M1,M4")
            res.ok("мутация облака: --keys — только названные пары", code == 0 and "2 из 5" in text, text[-300:])
            res.check("мутация облака: чужой ключ — отказ, а не «ноль пар красные»",
                      go(dev.cmd_cloud_mutate, "-j", "2", "--keys", "M9")[0], 2)
            code, text = go(dev.cmd_cloud_mutate, "-j", "2", fake="blind")
            res.ok("слепая пара — красное с названием", code == 1 and "✗ пара b:" in text, text[-500:])
            code, text = go(dev.cmd_cloud_mutate, "-j", "2", fake="stale")
            res.ok("устаревшая пара — красное до частей", code != 0 and "УСТАРЕЛО ПАР: 1" in text and "часть 1" not in text,
                   text[-500:])
            code, text = go(dev.cmd_cloud_mutate, "-j", "2", fake="dies")
            res.ok("пропавшая часть мутации — красное", code == 1 and "упала" in text and "ни в одной части" in text,
                   text[-500:])
            code, text = go(dev.cmd_cloud_mutate, "-j", "2", fake="lost")
            res.ok("пара выпала из всех частей — красное", code == 1 and "ни в одной части: M3" in text, text[-500:])

            dev.default_jobs = lambda: 2
            res.ok("без -j частей не больше, чем у программы", "в 2 частях разом" in go(dev.cmd_cloud)[1])
            took: list = []
            dev.heavy_run = lambda what, wait, fn: took.append((what, wait)) or 0
            dev.default_jobs = lambda: 10
            for cmd in (dev.cmd_cloud, dev.cmd_cloud_mutate):
                go(cmd)
                go(cmd, "-j", "9")
            res.check("без -j у облака не больше четырёх частей, явный -j потолок не режет", [w for w, _ in took],
                      ["cloud -j 4", "cloud -j 9", "cloud-mutate -j 4", "cloud-mutate -j 9"])
            took.clear()
            go(dev.cmd_cloud, "-j", "3", "--no-wait")
            go(dev.cmd_cloud_mutate, "-j", "1")
            res.check("замок тяжёлых прогонов — один на команду, --no-wait доходит", took,
                      [("cloud -j 3", False), ("cloud-mutate -j 1", True)])
            took.clear()
            code, text = go(dev.cmd_cloud, "-j", "1", "набор 3")
            go(dev.cmd_cloud, "--list")
            res.check("один набор одним процессом и список — без тяжёлого замка", (code, took), (0, []))
            go(dev.cmd_cloud, "-j", "2", "набор")
            go(dev.cmd_cloud, "-j", "1")
            go(dev.cmd_cloud_mutate, "-j", "1", "--keys", "M1")
            res.check("…а части, весь прогон и мутация — под ним", [w for w, _ in took],
                      ["cloud -j 2 набор", "cloud -j 1", "cloud-mutate -j 1 --keys M1"])
        finally:
            dev._CloudPart.cwd, dev._CloudPart.python, dev.cloud_python, dev.default_jobs, dev.heavy_run = saved
            for k, v in env.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v


@contextlib.contextmanager
def _own_locks():
    """Своя папка замков на время набора: живой прогон соседа (или тот `dev test`,
    что гонит этот набор) держит настоящий замок машины, и набор ждал бы его.
    Подписи держателя-родителя и «мутация уже прошла» из окружения тоже убираются."""
    keys = ("DP_LOCKS", "DP_HEAVY_HELD", "DP_QUICK_HELD", "DP_MUTATION_DONE", "DP_SESSION")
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


_STANDS_IN_LINE = ("import sys, time; sys.path.insert(0, sys.argv[1]); import dev; "
                   "dev._Place('Heavy', 'heavy снимок'); print('стою', flush=True); time.sleep(120)")
_WAITER = ("import pathlib, sys, time; sys.path.insert(0, sys.argv[1]); import dev; "
           "lock = dev.take_heavy('heavy снимок'); time.sleep(float(sys.argv[3])); "
           "pathlib.Path(sys.argv[2]).write_text('прошёл', encoding='utf-8'); lock.release()")
_LAND_PROBE = ("import sys; sys.path.insert(0, sys.argv[1]); import dev; "
               "print(type(dev.take_landing('land b', wait=False)).__name__)")
_LANDING = ("import sys, time; sys.path.insert(0, sys.argv[1]); import dev; "
            "got = dev.take_landing('land b', wait=False); print('сажаю', flush=True); time.sleep(1.5); got.release()")


def _stranger(code: str, *args, who: str = "сосед") -> subprocess.Popen:
    """Процесс другой сессии: папка замков общая с набором, родства с держателем нет."""
    env = {k: v for k, v in os.environ.items() if k != "DP_HEAVY_HELD"}
    return subprocess.Popen([_PY, "-c", code, str(ROOT / "scripts"), *map(str, args)],
                            env={**env, "DP_SESSION": who, "PYTHONIOENCODING": "utf-8"},
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")


def _until(what, secs: float = 20.0) -> bool:
    end = time.monotonic() + secs
    while not what() and time.monotonic() < end:
        time.sleep(0.05)
    return bool(what())


_STAND = ("import sys; sys.path.insert(0, sys.argv[1]); import dev; "
          "lock = dev.take_heavy('heavy ' + sys.argv[2], light=sys.argv[3] == 'light'); "
          "print(type(lock).__name__, flush=True); sys.stdin.readline(); lock.release(); "
          "print('рядом', (lock.mate or {}).get('who'), flush=True); sys.stdin.readline()")
# dev.py до очереди и пар: знает один мьютекс, места не занимает, подпись — без «лёгкий»
_OLD_DEV = ("import sys; sys.path.insert(0, sys.argv[1]); import dev; m = dev._Mutex('Heavy'); "
            "print('пришёл', flush=True); m.acquire(120); dev._write_sign(dev._sign_file(), 'heavy старый'); "
            "print('взял', flush=True); sys.stdin.readline(); dev._sign_file().unlink(); m.release()")
# сосед, которого набор так и не отпустил, уходит сам: иначе сломанный замок не краснел бы, а вешал прогон
_LEAVES = "import os, threading; t = threading.Timer(60, os._exit, (9,)); t.daemon = True; t.start(); "


class _Neighbours:
    """Соседи лёгкого стенда: каждый — свой процесс, заканчивает по строке в stdin."""

    def __init__(self):
        self.all: list = []

    def come(self, code: str, *args, who: str) -> subprocess.Popen:
        self.all.append(_stranger(_LEAVES + code, *args, who=who))
        return self.all[-1]

    def stand(self, who: str, kind: str = "light") -> tuple[subprocess.Popen, str]:
        p = self.come(_STAND, f"стенд {who}", kind, who=who)
        return p, p.stdout.readline().strip()

    @staticmethod
    def finish(p: subprocess.Popen) -> None:
        p.stdin.write("\n")
        p.stdin.flush()

    def gone(self) -> None:
        for p in self.all:
            if p.poll() is None:
                p.kill()
            p.wait(10)
        self.all.clear()


def suite_light_pair(res: Result) -> None:
    """Второе место — только лёгкому и только рядом с лёгким; для всех прочих замок занят, пока идут оба."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")

    def take(light: bool, **kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = dev.take_heavy("heavy мой", light=light, **(kw or {"wait": False}))
        return type(got).__name__, got, out.getvalue()

    def refused(label: str, light: bool, **kw) -> str:
        name, got, out = take(light, **kw)
        if got:
            got.release()
        res.check(label, name, "NoneType")
        return out

    def old_gets() -> bool:
        m = dev._Mutex("Heavy")
        got = m.acquire(0)
        m.release()
        m.close()
        return bool(got)

    near, lock = _Neighbours(), None
    with _own_locks():
        try:
            first, took = near.stand("первый")
            res.check("якорь: лёгкий взял сам замок", took, "_Light")
            name, lock, out = take(True)
            res.check("второй лёгкий садится рядом и знает, с кем", (name, lock and (lock.mate or {}).get("who")),
                      ("_Second", "первый"))
            probe = subprocess.run([_PY, "-c", _PROBE, str(ROOT / "scripts")], env=dict(os.environ),
                                   capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
            res.check("ребёнок второго замок не ждёт — иначе ждали бы друг друга", probe.strip(), "_Nested")
            third = near.come(_PROBE.replace("wait=False", "wait=False, light=True"), who="третий")
            said = third.communicate(timeout=60)[0]
            res.ok("третьему лёгкому места нет, названы оба",
                   said.strip().endswith("NoneType") and "первый" in said and str(os.getpid()) in said, said)

            near.finish(first)
            res.ok("первый закончил — замок закрыт для новых, но не отпущен",
                   _until(lambda: (dev.heavy_holder() or {}).get("closed")) and not old_gets(), dev.heavy_holder())
            said = first.stdout.readline()
            res.ok("…и сказано, кого он ждёт", "Свой стенд закончен" in said and str(os.getpid()) in said, said)
            lock.release()
            lock = None
            res.check("первый знает, с кем шёл", first.stdout.readline().strip(), f"рядом {dev._who()}")
            res.check("ушли оба — замок свободен для всех", (old_gets(), dev.heavy_holder(), dev._beside()),
                      (True, None, None))

            first, _ = near.stand("первый")
            second, took = near.stand("второй")
            res.check("якорь: идут двое соседей", took, "_Second")
            out = refused("тяжёлый при двух лёгких не начинает", False)
            res.ok("…и названы оба", "стенд первый" in out and "стенд второй" in out, out)
            near.finish(first)
            res.ok("якорь: первый закончил и ждёт второго", _until(lambda: (dev.heavy_holder() or {}).get("closed")))
            refused("тяжёлый ждёт и второго", False, patience=2)
            near.finish(second)
            name, lock, out = take(False, patience=20)
            res.check("закончили оба — тяжёлый идёт", name, "_Heavy")
            if lock:
                lock.release()
                lock = None

            first, _ = near.stand("первый")
            dead = dev.heavy_holder()
            waits = near.come(_STAND, "стенд тяжёлый", "heavy", who="тяжёлый")
            res.ok("якорь: тяжёлый ждёт в очереди", _until(lambda: len(dev.lock_queue()) == 1))
            refused("тяжёлый уже ждёт — лёгкий рядом с идущим не садится", True)
            refused("…и в очереди его не обходит", True, patience=2)
            waits.kill()
            waits.wait(10)
            old = near.come(_OLD_DEV, who="старый")
            old.stdout.readline()
            refused("ждёт старый dev.py, места не занявший, — рядом не садятся", True)
            old.kill()
            old.wait(10)
            dev._put_sign(dev._sign_file(), {**dev.heavy_holder(), "closed": True})
            refused("первый уже закрыл замок — к нему не садятся", True)
            dev._put_sign(dev._sign_file(), {**dev.heavy_holder(), "closed": False})
            name, lock, out = take(True)
            res.check("ждущих нет — место снова есть", name, "_Second")
            if lock:
                lock.release()
                lock = None

            second, took = near.stand("второй")
            res.check("якорь: второй сел рядом", took, "_Second")
            first.kill()
            first.wait(10)
            out = refused("первого убили — тяжёлый ждёт второго, он ещё идёт", False, patience=3)
            res.ok("…и назван второй", "стенд второй" in out, out)
            near.finish(second)
            name, lock, out = take(False, patience=20)
            res.check("второй закончил — тяжёлый идёт", name, "_Heavy")
            if lock:
                lock.release()
                lock = None

            old = near.come(_OLD_DEV, who="старый")
            res.check("якорь: старый dev.py держит замок", [old.stdout.readline().strip() for _ in range(2)],
                      ["пришёл", "взял"])
            refused("рядом со старым dev.py лёгкий ждёт, как раньше", True)
            dev._put_sign(dev._sign_file(), dead)
            refused("подпись ещё от убитого лёгкого, а замок уже у старого — не садятся", True)
            near.finish(old)
            old.wait(10)
            first, took = near.stand("новый", "heavy")
            res.check("якорь: замок у тяжёлого", took, "_Heavy")
            refused("рядом с тяжёлым лёгкий не начинает", True)
        finally:
            if lock:
                lock.release()
            near.gone()


_SHORT = ("import pathlib, sys; sys.path.insert(0, sys.argv[1]); import dev; dev.ROOT = pathlib.Path(sys.argv[2]); "
          "got = dev.take_quick('quick ' + sys.argv[2]); print('сел', type(got).__name__, flush=True); "
          "sys.stdin.readline(); got.release(); print('ушёл', flush=True); sys.stdin.readline()")
_LOCKED = ("import sys; sys.path.insert(0, sys.argv[1]); import dev; lock = dev.take_heavy(sys.argv[2]); "
           "print('взял', flush=True); sys.stdin.readline(); lock.release(); print('отпустил', flush=True)")
# класс приоритета свой и ребёнка — в файл: вывод короткого прогона идёт мимо подмены stdout
_CLASS = ("import ctypes, pathlib, subprocess, sys; k = ctypes.windll.kernel32; "
          "k.GetCurrentProcess.restype = ctypes.c_void_p; k.GetPriorityClass.argtypes = [ctypes.c_void_p]; "
          "open(sys.argv[1], 'a').write(f'{k.GetPriorityClass(k.GetCurrentProcess()):x} '); "
          "len(sys.argv) > 2 and subprocess.run([sys.executable, '-c', sys.argv[2], sys.argv[1]]); sys.exit(7)")


def _said(p: subprocess.Popen, secs: float = 30.0) -> str:
    """Строка соседа; молчит дольше `secs` — он убит и строка пустая: сломанный замок краснеет, а не вешает прогон."""
    late = threading.Timer(secs, p.kill)
    late.start()
    try:
        return p.stdout.readline().strip()
    finally:
        late.cancel()


def suite_quick(res: Result) -> None:
    """Короткие прогоны: три места на машину, одно на копию; при посадке и стендах ждут; умер держатель — место свободно."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    near, saved = _Neighbours(), (dev.ROOT, dev.QUICK_SECS)

    def take(tree: str, **kw) -> tuple[str, str]:
        dev.ROOT = pathlib.Path(tree)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = dev.take_quick("quick мой", **(kw or {"wait": False}))
        if got:
            got.release()
        return type(got).__name__, out.getvalue()

    def sits(who: str, tree: str) -> subprocess.Popen:
        p = near.come(_SHORT, tree, who=who)
        res.check(f"якорь: {who} сел", _said(p), "сел _Quick")
        return p

    with _own_locks() as tmp:
        was = os.environ.get("DP_TEMP")
        os.environ["DP_TEMP"] = str(tmp / "temp")
        try:
            first = sits("первый", "D:/a")
            name, out = take("D:/a")
            res.ok("второй в той же рабочей копии ждёт, хоть мест ещё два", name == "NoneType" and "копии" in out, out)
            res.check("…а из другой копии садится", take("D:/b")[0], "_Quick")
            second, _ = sits("второй", "D:/b"), sits("третий", "D:/c")
            name, out = take("D:/d", patience=2)
            res.ok("четвёртый ждёт, и названы все трое",
                   name == "NoneType" and all(w in out for w in ("первый", "второй", "третий")), out)
            with contextlib.redirect_stdout(io.StringIO()):
                code = dev.cmd_quick(["--no-wait", sys.executable, "-c", "pass"])
            res.check("--no-wait при занятых местах — код занятости", code, dev.BUSY)
            fourth = near.come(_SHORT, "D:/d", who="четвёртый")
            res.ok("якорь: четвёртый в очереди", _until(lambda: len(dev.lock_queue("Quick")) == 1))
            near.finish(first)
            _said(fourth)
            res.check("место освободилось — четвёртый садится сам", _said(fourth), "сел _Quick")
            second.kill()
            second.wait(10)
            res.check("держатель умер, не отпустив, — место свободно без уборки", take("D:/e")[0], "_Quick")
            res.check("…и его рабочая копия тоже", take("D:/b")[0], "_Quick")
            near.gone()

            lands = near.come(_LOCKED, "land app-mea", who="посадка")
            _said(lands)
            name, out = take("D:/a", patience=2)
            res.ok("замок держит посадка — короткое ждёт и говорит кого", name == "NoneType" and "land app-mea" in out, out)
            waits = near.come(_SHORT, "D:/a", who="ждущий")
            res.ok("якорь: ждёт посадку в очереди", _until(lambda: len(dev.lock_queue("Quick")) == 1))
            near.finish(lands)
            _said(waits)
            res.check("посадка отпустила замок — короткое пошло", _said(waits), "сел _Quick")
            near.gone()

            def beside(what: str, pid: int, **more) -> bool:
                dev._put_sign(dev._sign_file(), {"pid": pid, "who": "сосед", "what": what, **more})
                return take("D:/a")[0] == "_Quick"

            me = os.getpid()
            stop = ["land x --name y", "bench --lanes", "full mutate 1234abcd", "motion --together",
                    "heavy powershell -File Build-Installer.ps1", "heavy .venv-desktop\\Scripts\\python.exe scripts\\dev.py bench",
                    "heavy python scripts\\motion_check.py"]
            go = ["test -j 4", "mutate", "cloud -j 4", "heavy python mut.py bench", "heavy python D:\\land\\x.py", "vitest"]
            res.check("при посадке, стендах, полном наборе и сборке короткое не идёт", [w for w in stop if beside(w, me)], [])
            res.check("рядом с прогоном, мутацией и своей командой — идёт", [w for w in go if not beside(w, me)], [])
            res.check("замер (`heavy --alone`) — не идёт", beside("heavy python zamer.py", me, alone=True), False)
            res.check("посадка умерла, подпись осталась — идёт", beside("land x", 4_000_000), True)
            dev._sign_file().unlink()

            note = tmp / "note.txt"
            with contextlib.redirect_stdout(io.StringIO()):
                code = dev.cmd_heavy(["--alone", _PY, "-c", "import sys, shutil; shutil.copy(sys.argv[1], sys.argv[2])",
                                      str(dev._sign_file()), str(note)])
            res.ok("heavy --alone подписывает замок замером", code == 0 and json.loads(
                note.read_text(encoding="utf-8")).get("alone") is True, note.read_text(encoding="utf-8"))

            early = sits("ранний", "D:/f")
            code = ("import sys; sys.path.insert(0, sys.argv[1]); import dev; dev.LOCK_TICK = 0.3; "
                    "dev.heavy_run('heavy замер', True, lambda: print('пошёл', flush=True) or 0, alone=True); sys.stdin.readline()")
            gauge = near.come(code, who="замер")
            said = _said(gauge)
            res.ok("замер ждёт короткого, севшего раньше него, и называет его", "Замер ждёт" in said and "ранний" in said, said)
            res.check("…а новое короткое при ждущем замере не садится", take("D:/g")[0], "NoneType")
            near.finish(early)
            near.finish(gauge)
            res.ok("короткое ушло — замер пошёл",
                   any(line == "пошёл" for line in iter(lambda: _said(gauge), "")), "молчит")
            near.gone()

            if sys.platform == "win32":
                note.unlink()
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    code = dev.cmd_quick(["--no-wait", _PY, "-c", _CLASS, str(note), _CLASS])
                res.check("приоритет ниже обычного — у прогона и у его ребёнка; код — команды",
                          (note.read_text().split(), code), (["4000", "4000"], 7))
                res.ok("короткое уложилось — без предупреждения", "heavy" not in out.getvalue(), out.getvalue())
            dev.QUICK_SECS = 0.5
            with contextlib.redirect_stdout(io.StringIO()) as out:
                code = dev.cmd_quick(["--no-wait", _PY, "-c", "import time; time.sleep(1.5)"])
            res.ok("дольше предела — предупреждение с советом взять heavy, прогон не оборван",
                   code == 0 and "dev heavy" in out.getvalue(), out.getvalue())

            mine = dev.take_quick("quick мой", wait=False)
            res.check("внутри короткого: второй раз место не берут, частей по умолчанию одна",
                      (type(dev.take_quick("quick внутри", wait=False)).__name__, dev.default_jobs()), ("_Nested", 1))
            mine.release()
            res.ok("после — снова частями", dev.default_jobs() > 1 or os.cpu_count() <= dev.JOBS_SPARE + 1)
        finally:
            dev.ROOT, dev.QUICK_SECS = saved
            near.gone()
            os.environ.pop("DP_TEMP", None)
            if was is not None:
                os.environ["DP_TEMP"] = was


def suite_light_retry(res: Result) -> None:
    """Лёгкий — только названный стенд своего дерева; красное в паре не исчезает: повтор один, в одиночку и вслух."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    scripts = ROOT / "scripts"
    res.check("лёгкие стенды на месте", [n for n in dev.LIGHT_STANDS if not (scripts / f"{n}.py").is_file()], [])
    timed = {"motion_check", "loader_hold", "spa_shift", "perm_gate", "bench"}
    res.check("меряющих время и не проверенных в паре среди лёгких нет", timed & set(dev.LIGHT_STANDS), set())
    for label, cmd, want in (
            ("относительный путь", ["python", "scripts/card_fit.py"], "card_fit"),
            ("ключи python и стенда", ["C:/Py/python.exe", "-X", "utf8", "-u", scripts / "look_sweep.py", "--tag", "a"],
             "look_sweep"),
            ("motion_check", ["python", "scripts/motion_check.py", "--only", "menu"], None),
            ("loader_hold", ["python", "scripts/loader_hold.py"], None),
            ("стенд того же имени в чужой папке", ["python", "../card_fit.py"], None),
            ("пара с поломкой", ["python", "scripts/card_fit.py", "--pair"], None),
            ("код строкой", ["python", "-c", "scripts/card_fit.py"], None),
            ("не python", ["bash", "scripts/card_fit.py"], None),
            ("один python", ["python", "-X"], None)):
        res.check(f"лёгкий или тяжёлый: {label}", dev.light_stand(cmd, ROOT), want)

    near, tries = _Neighbours(), []

    def go(codes: list, before=lambda: None, wait: bool = True) -> tuple:
        tries.clear()

        def fn(n: int) -> int:
            tries.append((n, type(dev._HELD).__name__, dev._beside() is not None))
            if n == 1:
                before()
            return codes[n - 1]

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = dev.light_run("heavy мой", wait, fn)
        return got, out.getvalue()

    with _own_locks() as tmp:
        try:
            first, _ = near.stand("сосед")
            code, out = go([1, 0], lambda: near.finish(first))
            res.check("красное в паре повторено один раз, в одиночку, под полным замком", tries,
                      [(1, "_Second", True), (2, "_Heavy", False)])
            res.check("…код — повтора", code, 0)
            res.ok("…но красное названо: код, с кем шёл, чем кончился повтор",
                   all(w in out for w in ("КРАСНОЕ В ПАРЕ, код 1", "сосед", "ИТОГ", "зелёный")), out)

            def joined() -> None:
                second, took = near.stand("подсевший")
                res.check("якорь: сосед подсел к моему стенду", took, "_Second")
                near.finish(second)
                second.stdout.readline()

            code, out = go([1, 5], joined)
            res.check("красное у первого, к которому подсели, — тоже повтор", tries,
                      [(1, "_Light", False), (2, "_Heavy", False)])
            res.ok("повтор тоже красный — красное с его кодом", code == 5 and "тоже красный (код 5)" in out
                   and "подсевший" in out, (code, out))
            code, out = go([1, 0])
            res.check("красное без соседа не повторяется", (code, len(tries)), (1, 1))

            first, _ = near.stand("сосед")
            code, out = go([dev.NOT_RUN, 0])
            res.check("стенд отказался начинать — повторять нечего", (code, len(tries)), (dev.NOT_RUN, 1))
            code, out = go([0, 1])
            res.ok("зелёное в паре — без повтора, но сказано, с кем шёл", (code, len(tries)) == (0, 1)
                   and "Шёл в паре: сосед" in out, (code, out))
            code, out = go([1, 0], wait=False)
            res.check("--no-wait, замок ещё занят — повтора нет, итог красный", (code, len(tries)), (1, 1))
            res.ok("…и сказано, почему", "Повтора не было" in out, out)
            near.gone()

            saved, seen, was = dev.run, [], os.environ.get("DP_TEMP")
            os.environ["DP_TEMP"] = str(tmp / "temp")

            def run(cmd, cwd=None, env=None, tmp=None) -> int:
                tmp.mkdir(parents=True)
                seen.append((type(dev._HELD).__name__, tmp))
                return 0

            dev.run, ready = run, dev.stand_ready
            # условия стенда (бандл, `--ready`) — свой набор; здесь — только место лёгкого
            dev.stand_ready = lambda cmd, cwd: None
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = dev.cmd_heavy(["python", str(scripts / "card_fit.py")])
            finally:
                dev.run, dev.stand_ready = saved, ready
                os.environ.pop("DP_TEMP")
                if was is not None:
                    os.environ["DP_TEMP"] = was
            res.check("dev heavy <лёгкий стенд> — на месте лёгкого", (code, seen and seen[0][0]), (0, "_Light"))
            res.ok("…со своим TEMP: имя профиля Edge у стенда одно на всех; после зелёного он убран",
                   seen and seen[0][1].is_relative_to(tmp / "temp" / "dev-light") and not seen[0][1].exists(), seen)
        finally:
            near.gone()


def suite_lock_queue(res: Result) -> None:
    """К замку подходят по очереди: мёртвый и зависший её не держат, отпустивший встаёт в конец."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")

    def take(**kw):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            got = dev.take_heavy("mutate", **kw)
        return got, out.getvalue()

    with _own_locks() as tmp:
        procs = [_stranger(_STANDS_IN_LINE)]
        lock = None
        try:
            res.check("якорь: сосед стоит в очереди, замок свободен",
                      (procs[0].stdout.readline().strip(), len(dev.lock_queue()), dev.heavy_holder()),
                      ("стою", 1, None))
            got, out = take(wait=False)
            res.ok("--no-wait при свободном замке, но с очередью — отказ", got is None, out)
            res.ok("…и назван тот, кто впереди: сессия, команда, с какого времени",
                   all(w in out for w in ("сосед", "heavy снимок", time.strftime("%d.%m"))), out)
            got, out = take(tick=1, patience=2)
            res.ok("пришедший позже не обходит очередь", got is None and "впереди 1" in out, out)
            res.check("…а не дождавшись, освобождает своё место", len(dev.lock_queue()), 1)

            place = dev.lock_queue()[0]
            long_ago = time.time() - dev.PLACE_STALE - 5
            os.utime(place, (long_ago, long_ago))
            lock, out = take(patience=3)
            res.ok("зависший, который место не подтверждает, очередь не держит", lock is not None, out)
            if lock:
                lock.release()
            os.utime(place)
            procs[0].kill()
            procs[0].wait(10)
            lock, out = take(patience=3)
            res.ok("умерший в очереди её не держит", lock is not None, out)
            res.ok("…и место его убрано", not place.exists())

            done = tmp / "waiter.txt"
            procs.append(_stranger(_WAITER, done, 0.5))
            res.ok("якорь: ждущий занял место при занятом замке", _until(lambda: len(dev.lock_queue()) == 1))
            place = dev.lock_queue()[0]
            os.utime(place, (time.time() - 30, time.time() - 30))
            res.ok("ждущий сам подтверждает место", _until(lambda: time.time() - place.stat().st_mtime < 5))
            with contextlib.redirect_stdout(io.StringIO()):
                lock = dev.pass_heavy(lock, "land x")
            res.ok("отпустивший замок берёт его снова после ждавшего", done.exists())
            res.ok("…и знает, сколько ждал и кого пропустил",
                   lock.waited >= 0.2 and [i["who"] for i in lock.passed] == ["сосед"],
                   (lock.waited, lock.passed))
            res.check("после уступки держатель — снова этот процесс, и дети его узнают",
                      ((dev.heavy_holder() or {}).get("pid"), os.environ.get("DP_HEAVY_HELD")),
                      (os.getpid(), str(os.getpid())))
            inner = dev.take_heavy("inner")
            res.ok("вложенный вызов уступить чужой замок не может",
                   dev.pass_heavy(inner, "inner") is inner and dev._HELD is lock)
            stop = threading.Event()

            def reads() -> None:
                while not stop.is_set():
                    dev.heavy_holder()
                    time.sleep(0.0005)

            eyes = [threading.Thread(target=reads, daemon=True) for _ in range(3)]
            for t in eyes:
                t.start()
            try:
                for _ in range(30):
                    lock = dev.pass_heavy(lock, "land x")
                left = (dev.heavy_holder() or {}).get("pid")
                lock.release()
                lock = None
            except PermissionError as e:
                left = repr(e)
            stop.set()
            for t in eyes:
                t.join()
            res.check("подпись меняется и снимается, даже когда её читают соседи", left, os.getpid())
            res.check("после всех — ни места, ни подписи", (dev.lock_queue(), dev.heavy_holder()), ([], None))
        finally:
            for p in procs:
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
             "test_mutation_needed", "tree_paths", "bundle_state", "stand_ready")
    saved = {n: getattr(dev, n) for n in names}
    asked: list = []

    def mark(*a, **k):
        seen.append(dev._HELD is not None)
        return 0

    def ready(cmd, cwd):
        # голый «python» из .venv-desktop Windows ищет сперва в папке своего exe — там Python без пакетов
        # стендов; сами условия держит свой набор
        asked.append((pathlib.Path(str(cmd[1])).stem, dev._HELD is None))

    def call(fn, argv, mutation=False) -> tuple[int, str]:
        seen.clear()
        asked.clear()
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
            dev.stand_ready = ready
            before: dict = {}
            for label, fn, argv, heavy in (
                    ("test без фильтра", dev.cmd_test, ["-j", "2"], [True]),
                    ("test с фильтром, сторожа не тронуты", dev.cmd_test, ["-j", "2", "Рутина"],
                     [False]),
                    ("mutate", dev.cmd_mutate, ["-j", "2"], [True]),
                    ("bench", dev.cmd_bench, [], [True]),
                    ("motion", dev.cmd_motion, ["--only", "menu"], [True])):
                call(fn, argv)
                res.check(f"{label}: {'под замком' if heavy[0] else 'без замка'}", seen, heavy)
                before[label] = list(asked)
            res.check("bench и motion: условия каждого стенда — до замка",
                      (before["bench"], before["motion"]),
                      ([(n, True) for n, _ in dev.BENCHES], [("motion_check", True)]))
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
    t0 = time.monotonic()
    m = dev._JS_TEST.search('it("' + "\\a" * 24)
    res.ok("имя теста без закрывающей кавычки — без экспоненты (CodeQL py/redos)",
           m is None and time.monotonic() - t0 < 0.5, f"{time.monotonic() - t0:.2f} с")
    m = dev._JS_TEST.search('it("a\\"b", () => {})')
    res.check("…экранированная кавычка — внутри имени", m and m.group(2), 'a\\"b')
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
                  sorted(got - want - {("scripts/x.ps1", 2)}), [])
        kinds = {(p, ln): w for p, ln, _t, w in hits}
        res.ok("блок `<# #>` в три строки — многословие", "многословие" in kinds.get(("scripts/x.ps1", 2), ""),
               repr(kinds))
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
        _comments_all_checks(res, dev, want, write)
    _verbose_checks(res, dev)
    _doc_read_checks(res, dev)


def _lines(*rows: str) -> str:
    return "".join(r + "\n" for r in rows)


_CODE20 = [f"v{k} = {k}" for k in range(20)]
_VERBOSE = {
    "bot/v.py": _lines('"""Модуль.', "", 'Вторая строка."""', "# раз", "# два", "# три", "x = 1  # хвост",
                       "# noqa: E501", "# раз", "# два", "def f():", '    """Одна строка."""', "    return 1",
                       "def g():", '    """Две', '    строки."""', "    return 2"),
    "scripts/dev.py": _lines('"""Справка.', "", 'Вторая строка."""', "def cmd_wt(argv):", '    """Справка',
                             '    команды."""', "    print(cmd_wt.__doc__)", "def other():", '    """Не',
                             '    справка."""'),
    "frontend/src/A.tsx": _lines("const a = (", "  <div>", "    {/* раз", "       два", "       три */}",
                                 "  </div>", ")", "/* MIT, © авторы */", "// раз", "// два"),
    "frontend/src/gen.ts": _lines("// Сгенерировано scripts/gen.py.", "// раз", "// два", "// три", "const x = 1"),
    "tests/test_v.py": _lines("def suite_v(res):", *[f'    res.ok("метка {k}", True)' for k in range(24)]),
    "bot/dense.py": _lines(*[r for k in range(4) for r in (f"# почему {k}", f"# и ещё {k}", f"w{k} = {k}")],
                           *_CODE20),
    "bot/sparse.py": _lines("# почему", *_CODE20, "# и ещё"),
    "bot/short.py": _lines("# раз", "# два", "x = 1", "# три", "# четыре"),
}


def _verbose_checks(res: Result, dev) -> None:
    """Многословие добавленных строк: блок, docstring, доля; исключения и доля в чистке прозы."""
    with _git_repo(dev) as (_tmp, repo, git, write, commit):
        base = commit({"bot/keep.py": "x = 1\n", "bot/prose.py": _lines(*_CODE20)})
        write(_VERBOSE)
        hits = {(p, ln): w for p, ln, _t, w in dev.comment_findings(base) or []}
        want = {("bot/v.py", 1): "docstring, строк 3", ("bot/v.py", 4): "подряд, строк 3",
                ("bot/v.py", 15): "docstring, строк 2", ("scripts/dev.py", 9): "docstring, строк 2",
                ("frontend/src/A.tsx", 3): "подряд, строк 3", ("bot/dense.py", 1): "комментарии 25 %"}
        for (p, ln), what in want.items():
            res.ok(f"многословие: {p}:{ln} — {what}", what in hits.get((p, ln), ""), repr(hits))
        res.check("многословия сверх ожидаемого нет: директива и MIT не в счёт, генерат, метки тестов, "
                  "справка из __doc__, доля меньше 20 строк и не выше 20 %", sorted(set(hits) - set(want)), [])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.cmd_comments([base])
        res.ok("многословие — та же печать файл:строка и код 1",
               code == 1 and "bot/v.py:4: # раз   [многословие: комментарий подряд, строк 3]" in out.getvalue(),
               out.getvalue())
        dirs = dev.COMMENT_DIRS
        dev.COMMENT_DIRS = ("bot/dense.py",)
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = dev.cmd_comments([base])
        finally:
            dev.COMMENT_DIRS = dirs
        rows = [x for x in out.getvalue().splitlines() if ":" in x and not x.startswith("Находок")]
        res.ok("один файл (как зовёт хук): только его строки, код 1",
               code == 1 and rows and all(x.startswith("bot/dense.py:") for x in rows), out.getvalue())
        git("add", "-A")
        git("commit", "-q", "-m", "v")
        base = git("rev-parse", "HEAD")
        write({"bot/prose.py": _lines(*[r for v in _CODE20 for r in (f"# почему {v}", v)])})
        write({"bot/keep.py": _lines("# раз", "# два", "# три", "x = 1")})
        hits = {(p, ln): w for p, ln, _t, w in dev.comment_findings(base) or []}
        res.check("правка одной прозы: доли нет, блок длиннее двух строк — есть",
                  sorted(hits), [("bot/keep.py", 1)])
        write({"bot/prose.py": _lines(*[r for v in _CODE20 for r in (f"# почему {v}", v + "0")])})
        res.ok("правка кода с комментариями — доля есть",
               any(p == "bot/prose.py" for p, _ln, _t, _w in dev.comment_findings(base) or []))
        git("checkout", "-q", "-b", "cmt/x")
        res.check("ветка cmt/…: доли нет, блок — есть",
                  sorted((p, ln) for p, ln, _t, _w in dev.comment_findings(base) or []), [("bot/keep.py", 1)])


def _doc_read_checks(res: Result, dev) -> None:
    """DOC_READ — ровно те docstring'и, которые читают через `__doc__`: имя пропало или новое — красное."""
    import ast
    files = [f for f in subprocess.run(["git", "ls-files", "--", *dev.COMMENT_DIRS], cwd=str(ROOT),
                                       capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
             if f.endswith(".py")]
    stems = collections.defaultdict(list)
    for f in files:
        stems[pathlib.PurePosixPath(f).stem].append(f)
    found = set()
    for f in files:
        src = (ROOT / f).read_text(encoding="utf-8", errors="replace")
        if "__doc__" not in src:
            continue
        tree = ast.parse(src)
        defs = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        for n in ast.walk(tree):
            if isinstance(n, ast.Name) and n.id == "__doc__":
                found.add((f, ""))
            elif isinstance(n, ast.Attribute) and n.attr == "__doc__" and isinstance(n.value, ast.Name):
                who = n.value.id
                if who in defs:
                    found.add((f, who))
                elif len(stems.get(who, [])) == 1:
                    found.add((stems[who][0], ""))
    res.ok("исходники нашлись: читатели __doc__ есть", len(found) > 5, repr(sorted(found)))
    listed = {(p, n) for p, names in dev.DOC_READ.items() for n in names}
    res.check("DOC_READ — ровно читатели __doc__ (лишнее имя гниёт молча, новое — краснеет)",
              (sorted(listed - found), sorted(found - listed)), ([], []))


def _comments_all_checks(res: Result, dev, want: set, write) -> None:
    """`comments --all` по тому же дереву: находки всех строк, не только добавленных."""
    every = dev.comment_census(list(dev.COMMENT_DIRS))
    res.ok("--all: исходники нашлись", every is not None and bool(every[0]))
    hits, mods = every or ([], {})
    got = {(p, ln) for p, ln, _t, _w in hits}
    res.check("--all: находки всех строк — и старая строка основания тоже",
              sorted(got), sorted(want | {("bot/old.py", 1)}))
    res.check("--all: счёт модуля — файлы, находки по видам",
              {k: mods.get("bot (корень)", {}).get(k) for k in ("файлов", "находок", "знак", "дата")},
              {"файлов": 1, "находок": 3, "знак": 2, "дата": 1})
    res.ok("--all: .md отсеян и рядом с папкой",
           not any(p.endswith(".md") for p, _ in got) and dev.comment_census(["bot/notes.md"]) is None)

    def run(*argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.cmd_comments(list(argv))
        return code, out.getvalue()

    code, out = run("--all")
    res.check("--all: находки есть — код 1", code, 1)
    for row in ("| bot (корень) | 1 | 3 | 2 | 0 | 1 | 0 |", "| продукт |", "| scripts |", "| ИТОГО |"):
        res.ok(f"--all: таблица — строка «{row}»", row in out, out)
    res.ok("--all без --files — без списка находок", "bot/old.py:1:" not in out, out)
    code, out = run("--all", "--files", "bot")
    res.ok("--all --files bot — находки списком, только своего пути",
           code == 1 and "bot/old.py:1: # ⛔ старое правило" in out and "scripts/x.ps1" not in out, out)
    code, out = run("--all", "docs")
    res.ok("--all с путём вне COMMENT_DIRS — смотрит его, часть «прочее»",
           code == 1 and "| docs (корень) | 1 | 1 |" in out and "| прочее | 1 | 1 |" in out
           and "| ИТОГО | 1 | 1 |" in out, out)
    write({"bot/clean.py": "# почему так: строка нужна раньше\nx = 1\n"})
    code, out = run("--all", "bot/clean.py")
    res.ok("--all по чистому файлу — код 0", code == 0 and "нет" in out, out)
    res.check("--all по пути без файлов — код 2", run("--all", "no/such")[0], 2)
    res.check("--all по одному .md — файлов нет, код 2", run("--all", "bot/notes.md")[0], 2)
    res.check("--files без --all — код 2", run("--files")[0], 2)


# (что проверяется, путь, было, стало, только проза?); None — файла нет на этой стороне.
# Метки проверок и имена тестов — проза только в файлах тестов.
_SAME_CASES = (
    ("py: комментарий", "bot/c1.py", "x = 1  # старое\n", "x = 1  # новое, длиннее\n", True),
    ("py: docstring переписан", "bot/c2.py", 'def f():\n    """Старое."""\n    return 1\n',
     'def f():\n    """Новое,\n    в две строки."""\n    return 1\n', True),
    ("py: docstring снят целиком", "bot/c3.py", 'def f():\n    """Старое."""\n    return 1\n',
     "def f():\n    return 1\n", True),
    ("py: docstring модуля снят", "bot/c4.py", '"""Модуль."""\nx = 1\n', "x = 1\n", True),
    ("py: только концы строк", "bot/c5.py", "x = 1\n", "x = 1\r\n", True),
    ("py: число", "bot/c6.py", "x = 1\n", "x = 2\n", False),
    ("py: строка-данные", "bot/c7.py", 'y = "a"  # почему\n', 'y = "b"  # почему\n', False),
    ("py: метка вне файла тестов — код", "bot/c8.py", 'res.ok("a", True)\n', 'res.ok("b", True)\n', False),
    ("py: снят noqa", "bot/c9.py", "import os  # noqa: F401\n", "import os\n", False),
    ("py: не разбирается", "bot/c10.py", "x = 1\n", "x = (\n", False),
    ("py: знак BOM", "bot/c11.py", "x = 1\n", "\ufeffx = 1\n", False),
    ("py тест: метка", "tests/test_c1.py", 'res.ok("метка 28.11", True)\n', 'res.ok("метка", True)\n',
     True),
    ("py тест: метка f-строкой", "tests/test_c2.py", 'res.ok(f"n={n} 28.11", True)\n',
     'res.ok(f"n={n}", True)\n', True),
    ("py тест: имя набора", "tests/test_c3.py", 'SUITES = [("Набор волна 2б", suite_x)]\n',
     'SUITES = [("Набор", suite_x)]\n', True),
    ("py тест: подстановка в метке — код", "tests/test_c4.py", 'res.ok(f"n={n}", True)\n',
     'res.ok(f"n={m}", True)\n', False),
    ("py тест: данные", "tests/test_c5.py", 'clock = "28.11"\n', 'clock = "29.11"\n', False),
    ("css: комментарий снят", "frontend/src/c1.css", ".a { color: red; } /* ⚠ */\n",
     ".a { color: red; }\n", True),
    ("css: пробелы и комментарий", "frontend/src/c2.css", ".a { color: red; }\n/* x */\n",
     ".a {  color: red; }\n", True),
    ("css: значение", "frontend/src/c3.css", ".a { color: red; }\n", ".a { color: blue; }\n", False),
    ("rs: комментарий", "shell/src/c1.rs", "let a = 1; // ⚠ почему\n", "let a = 1; // почему\n", True),
    ("rs: строка с //", "shell/src/c2.rs", 'let s = "// x";\n', 'let s = "// y";\n', False),
    ("rs: правка сырой строки после //", "shell/src/c3.rs", 'let s = r#"http://a"#;\n', 'let s = r#"http://b"#;\n',
     False),
    ("rs: комментарий после сырой строки", "shell/src/c4.rs", 'let s = r##"a"#"##; // ⚠ x\n',
     'let s = r##"a"#"##;\n', True),
    ("rs: вложенный /* */ снят", "shell/src/c5.rs", "/* a /* b */ c */ let x = 1;\n", "let x = 1;\n", True),
    ("js: комментарий в строке кода", "scripts/c1.js", "const a = 1 // старое\n", "const a = 1\n", True),
    ("js: строка комментария между командами", "scripts/c2.js", "a()\n// x\nb()\n", "a()\nb()\n", True),
    ("js: две команды в одну строку", "scripts/c3.js", "a()\nb()\n", "a(); b()\n", False),
    ("js: комментарий в ${…} шаблона снят", "scripts/c4.js", "const s = `a${b /* x */}c`\n", "const s = `a${b}c`\n",
     True),
    ("js: код в ${…} шаблона", "scripts/c5.js", "const s = `a${b}c`\n", "const s = `a${d}c`\n", False),
    ("ps1: комментарий", "scripts/c1.ps1", "$a = 1  # coordinator\n", "$a = 1  # why\n", True),
    ("ps1: блок <# #> снят", "scripts/c2.ps1", "<#\n block\n#>\n$b = 1\n", "$b = 1\n", True),
    ("ps1: строка с #", "scripts/c3.ps1", '$a = "# x"\n', '$a = "# y"\n', False),
    ("ps1: here-string с #", "scripts/c4.ps1", '$s = @"\n# x\n"@\n', '$s = @"\n# y\n"@\n', False),
    ("ps1: комментарий после here-string", "scripts/c5.ps1", "$s = @'\n# x\n'@\n$b = 1  # 05.12\n",
     "$s = @'\n# x\n'@\n$b = 1\n", True),
    ("sh: комментарий", "cloud/deploy/c1.sh", "set -eu\n# ⚠ x\nexit 0  # x\n", "set -eu\nexit 0\n", True),
    ("sh: # в here-документе", "cloud/deploy/c2.sh", "cat <<EOF\n# x\nEOF\n", "cat <<EOF\n# y\nEOF\n", False),
    ("sh: ${#…} — не комментарий", "cloud/deploy/c3.sh", "echo ${#a} x\n", "echo ${#a} y\n", False),
    ("sh: комментарий после ;", "cloud/deploy/c4.sh", "cd /;# ⚠ x\n", "cd /;\n", True),
    ("sh: <<< — не here-документ", "cloud/deploy/c5.sh", 'cat <<< "w"\n# ⚠ x\necho 1\n', 'cat <<< "w"\necho 1\n',
     True),
    ("sh: сдвиг << — не here-документ", "cloud/deploy/c6.sh", "echo $(( a << b ))\n# ⚠ x\n",
     "echo $(( a << b ))\n", True),
    ("yml: апостроф в значении — не строка", "cloud/deploy/c4.yml", "a: it's  # ⚠ x\nb: 2\n", "a: it's\nb: 2\n",
     True),
    ("yml: комментарий", "cloud/deploy/c1.yml", "a: 1  # ⚠ x\n# y\nb: 2\n", "a: 1\nb: 2\n", True),
    ("yml: # в блоке |", "cloud/deploy/c2.yml", "run: |\n  echo # x\n", "run: |\n  echo # y\n", False),
    ("yml: отступ", "cloud/deploy/c3.yml", "a:\n  b: 1\n", "a:\nb: 1\n", False),
    ("toml: комментарий", "cloud/c1.toml", "a = 1  # x\n", "a = 1\n", True),
    ("toml: # без пробела", "cloud/c2.toml", "a = 1#x\n", "a = 1\n", True),
    ("ini: # в значении — код", "cloud/c1.ini", "a = x # y\n", "a = x # z\n", False),
    ("html: комментарий <!-- --> снят", "cloud/c1.html", "<p>a</p>\n<!-- ⚠ x -->\n<p>b</p>\n",
     "<p>a</p>\n<p>b</p>\n", True),
    ("html: пробелы в значении атрибута", "cloud/c2.html", '<p title="a  b">x</p>\n', '<p title="a b">x</p>\n',
     False),
    ("html: комментарий в <script>", "cloud/c3.html", "<script>f() // x\n</script>\n", "<script>f()\n</script>\n",
     True),
    ("прочее: json", "bot/c1.json", '{"a": 1}\n', '{"a": 1} \n', False),
    ("прочее: md", "docs/c1.md", "старое\n", "новое\n", False),
    ("новый файл", "bot/n1.py", None, "# почему\n", False),
    ("файл удалён", "bot/d1.py", "# почему\n", None, False),
)
_SAME_TS = (
    ("ts: комментарий", "frontend/src/t1.ts", "const a = 1 // x\n", "const a = 1\n", True),
    ("ts: JSDoc", "frontend/src/t2.ts", "/** старое */\nexport const a = 1\n",
     "/** новое,\n * длиннее */\nexport const a = 1\n", True),
    ("tsx: пустое {/* */} снято", "frontend/src/t3.tsx", "const v = <div>{/* x */}<b /></div>\n",
     "const v = <div><b /></div>\n", True),
    ("tsx: текст JSX — пробелы", "frontend/src/t4.tsx", "const v = <div>\n  hi\n</div>\n",
     "const v = <div>hi</div>\n", True),
    ("ts: строка", "frontend/src/t5.ts", "const s = 'a'\n", "const s = 'b'\n", False),
    ("ts: ключевое слово", "frontend/src/t6.ts", "let a = 1\n", "const a = 1\n", False),
    ("ts: снят @ts-expect-error", "frontend/src/t7.ts", "// @ts-expect-error x\nconst a: number = 's'\n",
     "const a: number = 's'\n", False),
    ("ts тест: имя теста", "frontend/src/t8.test.ts", "it('⭐ имя', () => {})\n",
     "it('имя', () => {})\n", True),
    ("ts вне тестов: имя it() — код", "frontend/src/t9.ts", "it('x', () => {})\n", "it('y', () => {})\n",
     False),
)


def suite_same(res: Result) -> None:
    """`dev same` — изменилась только проза: по каждому языку проза и код, BOM, директивы, коды выхода."""
    # пары на места, где `#` или `//` — текст: иначе правка такого текста прошла бы прозой
    import shutil
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    with _git_repo(dev) as (_tmp, repo, git, write, commit):
        ts = bool(shutil.which("node") and dev._ts_lib(repo))
        cases = (*_SAME_CASES, *_SAME_TS)
        base = commit({p: was for _n, p, was, _now, _ok in cases if was is not None})
        for _n, p, _was, now, _ok in cases:
            if now is None:
                (repo / p).unlink()
            else:
                write({p: now})
        got = {p: (ok, why) for p, ok, why in dev.prose_only(base) or []}
        res.check("исходники нашлись: вердикт на каждый файл", len(got), len(cases))
        for name, p, _was, _now, want in (*_SAME_CASES, *(_SAME_TS if ts else ())):
            res.ok(f"{name} — {'проза' if want else 'код'}", got.get(p, (None,))[0] is want, repr(got.get(p)))
        for name, p, _was, _now, _want in (() if ts else _SAME_TS):
            res.ok(f"{name} — без TypeScript «не сверить», не проза",
                   got.get(p, (True, ""))[0] is False and "не сверить" in got.get(p, (0, ""))[1], repr(got.get(p)))
        for p, word in (("bot/c11.py", "BOM"), ("bot/c9.py", "директива"), ("bot/c1.json", "не сверяется"),
                        ("bot/n1.py", "новый файл"), ("bot/d1.py", "удалён"), ("bot/c6.py", "x = 2")):
            res.ok(f"почему — названо: {p} «{word}»", word in got.get(p, (0, ""))[1], repr(got.get(p)))
        first = dev.prose_only(base, stop=True) or []
        res.ok("stop — до первого тронутого кода", bool(first) and len(first) < len(cases)
               and first[-1][1] is False, first)

        def run(*argv: str) -> tuple[int, str]:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = dev.cmd_same(list(argv))
            return code, out.getvalue()

        after = commit({})
        code, out = run(f"{base}..{after}")
        res.ok("пара коммитов с кодом — код 1, файлы названы",
               code == 1 and "КОД    bot/c6.py" in out and "проза  bot/c1.py" in out, out)
        p1 = commit({"bot/p.py": "x = 1  # первое\n"})
        p2 = commit({"bot/p.py": "x = 1  # второе\n"})
        code, out = run(f"{p1}..{p2}")
        res.ok("пара коммитов одной прозы — код 0", code == 0 and "только проза" in out, out)
        res.check("A...B — B и точка расхождения", dev.same_range(f"{p1}...{p2}"), (p1, p2))
        res.ok("без изменений — код 0", run(f"{p2}..{p2}")[0] == 0)
        git("update-ref", "refs/remotes/origin/main", p1)
        write({"bot/p.py": "x = 1  # третье\n"})
        code, out = run()
        res.ok("без аргумента — рабочее дерево против origin/main", code == 0 and "рабочее дерево" in out, out)
        res.check("ревизии нет — код 2", run("no-such")[0], 2)
        res.check("пара с несуществующей ревизией — код 2", run("nope..HEAD")[0], 2)


# Правки сторожей подпроцессом: `mutate.py` импортирует `app.db` с деревом программы,
# а в процессе прогона это чужой модуль (как у `_mutate_cli`).
_ANCHORS = r"""
import importlib.util, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
sys.path.insert(0, str(root / 'tests'))
import mutate
out = {'mutate': [], 'red': []}
for key, expect, rel, patch in mutate.jobs():
    if rel is not None and not isinstance(patch, str):
        out['mutate'].append([key, expect, rel, [list(p) for p in (patch if isinstance(patch, list) else [patch])]])
for name in ('check_split_red', 'check_privileged_red'):
    spec = importlib.util.spec_from_file_location(name, root / 'scripts' / (name + '.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for b in m.BREAKS:
        pairs = b[2] if isinstance(b[2], list) else [(b[2], b[3])]
        out['red'].append([name, b[0], b[1], [list(p) for p in pairs]])
spec = importlib.util.spec_from_file_location('cloud_mutate', root / 'cloud' / 'tests' / 'mutate.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
out['cloud'] = [[name, rel, old] for name, rel, old, _new, _suites, _mark in m.MUTATIONS]
sys.stdout.write(json.dumps(out, ensure_ascii=False))
"""


def _mutate_file(rel: str) -> pathlib.Path:
    """Путь правки `mutate.py` в дереве: от `bot/`, клиент — `_frontend`, мастер — `_installer`,
    файлы сборки — `_build` от корня (как раскладывает копию `mutate._copy`)."""
    for pre, where in (("_frontend/", ROOT / "frontend" / "src"), ("_installer/", ROOT / "installer"),
                       ("_build/", ROOT)):
        if rel.startswith(pre):
            return where / rel[len(pre):]
    return ROOT / "bot" / rel


_SPANS: dict = {}


def _prose_spans(dev, p: pathlib.Path, src: str) -> list:
    """[(строка, начало, конец)] кусков прозы файла смещениями в тексте; кусок, который в своей
    строке буквально не нашёлся (docstring собран из нескольких строк), — целой строкой."""
    if p not in _SPANS:
        starts = [0]
        for line in src.splitlines(keepends=True):
            starts.append(starts[-1] + len(line))
        spans = []
        for ln, segs in (dev.prose_lines(p.name, src) or {}).items():
            line = src[starts[ln - 1]:starts[ln]] if ln < len(starts) else ""
            for s in segs:
                t = s.strip()
                k = line.find(t) if t else -1
                if len(t) >= 2:
                    spans.append((ln, starts[ln - 1] + max(k, 0), starts[ln - 1] + (k + len(t) if k >= 0
                                                                                     else len(line))))
        _SPANS[p] = spans
    return _SPANS[p]


def _on_prose(dev, p: pathlib.Path, src: str, at: int, was: str) -> list:
    """Строки, где кусок `was` с позиции `at` задевает прозу; перевод строки в конце — не задевает."""
    body = was.rstrip("\n")
    end = at + len(body)
    # хвостовой пробел чистка снимет вместе с комментарием за ним, и кусок перестанет находиться
    if body != body.rstrip(" \t"):
        while end < len(src) and src[end] in " \t":
            end += 1
        end += 1
    return [ln for ln, a, b in _prose_spans(dev, p, src) if a < end and at < b]


def suite_anchors(res: Result) -> None:
    """Якоря правок `mutate.py` и `check_*_red.py` есть в живом дереве и не лежат на прозе.

    Правка, которая «что было» уже не находит, сторожа не ломает: `mutate.py` скажет об этом
    только своим прогоном, а `check_*_red.py` запускают руками — до тех пор сторож считается
    проверенным. Якорь на комментарии ломается чисткой комментариев, а не правкой кода.
    """
    import json
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    _SPANS.clear()
    r = subprocess.run([sys.executable, "-c", _ANCHORS, str(ROOT)], cwd=str(ROOT), capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    try:
        got = json.loads(r.stdout)
    except ValueError:
        got = {"mutate": [], "red": []}
    got.setdefault("cloud", [])
    res.ok("исходники нашлись: правки mutate.py, check_*_red.py и cloud/tests/mutate.py разобраны",
           len(got["mutate"]) > 100 and len(got["red"]) > 20 and len(got["cloud"]) > 100,
           (r.stderr or r.stdout)[-600:])
    texts: dict = {}

    def text_of(p: pathlib.Path) -> str | None:
        if p not in texts:
            try:
                texts[p] = p.read_text(encoding="utf-8")
            except OSError:
                texts[p] = None
        return texts[p]

    lost, prose = [], []
    for key, expect, rel, pairs in got["mutate"]:
        p = _mutate_file(rel)
        src = text_of(p)
        for was, _now in pairs:
            at = -1 if src is None else src.find(was)
            if at < 0:
                lost.append(f"якорь {was[:60]!r} в файле {p.relative_to(ROOT).as_posix()} не найден "
                            f"({key}, «{expect}») — поправь якорь вместе с кодом")
                continue
            touched = _on_prose(dev, p, src, at, was)
            if touched:
                prose.append(f"якорь {was[:60]!r} в файле {p.relative_to(ROOT).as_posix()}:{touched[0]} "
                             f"лежит на комментарии ({key}, «{expect}») — чистка его сломает; "
                             f"переставь якорь на код")
    res.check("якоря mutate.py найдены в исходниках", lost, [])
    res.check("якоря mutate.py не лежат на прозе (комментарии, docstring'и)", prose, [])
    # пара: якорь с комментарием в хвосте строки проверка видит, тот же код без него — нет
    probe = pathlib.Path("probe.py")
    src = ('class A:\n    """Список полей."""\n    id: int\n    service: str = ""   # только "name"\n'
           'LIMIT = 3     # почему три\n')
    res.check("проверка видит якорь на комментарии и пропускает тот же код без него",
              [bool(_on_prose(dev, probe, src, src.find(w), w)) for w in
               ('    service: str = ""   # только "name"\n', '    service: str = ""', "    id: int\n",
                'class A:\n    """Список', "LIMIT = 3 ", "LIMIT = 3")],
              [True, False, False, True, True, False])
    # Мутация облака ищет место слома так же — точным текстом, ровно один раз; а её прогон
    # посадка зовёт, только если ветка трогает облако, — устаревший якорь виден здесь раньше.
    lost, prose = [], []
    for name, rel, was in got["cloud"]:
        where = posixpath.normpath("cloud/" + rel)
        p = ROOT / where
        src = text_of(p)
        n = 0 if src is None else src.count(was)
        if n != 1:
            lost.append(f"место слома {was[:60]!r} в файле {where} встретилось {n} раз, нужно ровно 1 "
                        f"(«{name}») — поправь пару вместе с кодом")
            continue
        touched = _on_prose(dev, p, src, src.find(was), was)
        if touched:
            prose.append(f"место слома {was[:60]!r} в файле {where}:{touched[0]} лежит на комментарии "
                         f"(«{name}») — чистка его сломает; переставь пару на код")
    res.check("пары cloud/tests/mutate.py — место слома ровно по разу в живом дереве", lost, [])
    res.check("пары cloud/tests/mutate.py не лежат на прозе (комментарии, docstring'и)", prose, [])
    bad = []
    for script, name, rel, pairs in got["red"]:
        src = text_of(ROOT / rel)
        for was, _now in pairs:
            n = 0 if src is None else src.count(was)
            if n != 1:
                bad.append(f"якорь {was[:60]!r} в файле {rel} не найден"
                           + (f" однозначно (вхождений {n})" if n else "")
                           + f" ({script}, «{name}») — поправь якорь вместе с кодом")
    res.check("якоря check_split_red.py и check_privileged_red.py — ровно по разу в живом дереве", bad, [])


_RELEASE_HELP = ("import sys; sys.argv = ['release.py']; sys.path.insert(0, 'scripts'); import release; "
                 "release.find_token = lambda: 'x'; sys.exit(release.main())")


def suite_help(res: Result) -> None:
    """Справки из docstring'ов: `.\\dev` и его команды, `release.py`, `license_fixtures.py` отвечают."""
    # снятый чисткой docstring роняет справку на `None.split`, а прогон этих путей не проходит
    import ast
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    scripts = ROOT / "scripts"
    names = ("dev.py", "release.py", "license_fixtures.py")
    res.ok("исходники нашлись: dev.py, release.py, license_fixtures.py",
           all((scripts / n).is_file() for n in names))

    def first_line(name: str) -> str:
        try:
            doc = ast.get_docstring(ast.parse((scripts / name).read_text(encoding="utf-8")))
        except (OSError, SyntaxError):
            return ""
        return next((ln.strip() for ln in (doc or "").splitlines() if ln.strip()), "")

    def run(*args: str) -> tuple[int, str]:
        r = subprocess.run([sys.executable, *args], cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env={**os.environ, "PYTHONUTF8": "1"},
                           timeout=120)
        return r.returncode, (r.stdout or "") + (r.stderr or "")

    head = first_line("dev.py")
    code, out = run(str(scripts / "dev.py"), "--help")
    res.ok("`.\\dev --help` — код 0, справка из docstring'а",
           code == 0 and bool(head) and head in out and "Traceback" not in out, out[-400:])
    code, out = run(str(scripts / "dev.py"))
    res.ok("`.\\dev` без аргументов — та же справка, код 2",
           code == 2 and bool(head) and head in out and "Traceback" not in out, out[-400:])
    head = first_line("release.py")
    code, out = run("-c", _RELEASE_HELP)
    res.ok("`release.py` без команды — справка из docstring'а, код 2",
           code == 2 and bool(head) and head in out and "Traceback" not in out, out[-400:])
    head = first_line("license_fixtures.py")
    code, out = run(str(scripts / "license_fixtures.py"), "--help")
    res.ok("`license_fixtures.py --help` — код 0, описание из docstring'а",
           code == 0 and bool(head) and head in out and "Traceback" not in out, out[-400:])

    # команды, печатающие свой docstring справкой, — по исходнику: новая такая команда
    # попадает сюда сама
    src = (scripts / "dev.py").read_text(encoding="utf-8")
    own = sorted(set(re.findall(r"print\((cmd_\w+)\.__doc__\)", src)))
    res.ok("команды со справкой из docstring'а нашлись (wt, land, heavy)",
           {"cmd_wt", "cmd_land", "cmd_heavy"} <= set(own), own)
    res.check("у каждой такой команды docstring не пустой",
              [n for n in own if not (getattr(dev, n, None).__doc__ or "").strip()], [])
    for name, argv in (("cmd_wt", ["?"]), ("cmd_land", []), ("cmd_heavy", [])):
        out_io = io.StringIO()
        with contextlib.redirect_stdout(out_io):
            code = getattr(dev, name)(argv)
        text = out_io.getvalue().strip()
        res.ok(f"`.\\dev {name[4:]}` без нужных аргументов — справка, а не «None»",
               code == 2 and bool(text) and text != "None", text[:200])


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
        res.ok("сборка клиента — до стендов", steps.index("build") < steps.index("motion"))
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
        _land_cloud_checks(res, dev, tmp, repo, git, commit, base)
    res.check("версия ruff — из workflow CI", dev.ci_ruff(ROOT),
              re.search(r"ruff==(\d+(?:\.\d+)+)", (ROOT / ".github" / "workflows" / "tests.yml")
                        .read_text(encoding="utf-8")).group(1))


class _Stopwatch:
    """Часы посадки в руках набора: запуск чужих процессов в её счёт не идёт."""

    def __init__(self):
        self.shift = 0.0

    def __getattr__(self, name):
        return getattr(time, name)

    def monotonic(self) -> float:
        return time.monotonic() + self.shift

    def lasts(self, secs: float, does) -> None:
        """`does()` для посадки длится ровно `secs`."""
        t0 = time.monotonic()
        does()
        self.shift += secs - (time.monotonic() - t0)


_FAKE_MC = '''import argparse, os, pathlib, sys, time
ap = argparse.ArgumentParser()
ap.add_argument("--clock", default="")
ap.add_argument("--styles", default="")
a = ap.parse_args()
kind = "styles" if a.styles else "evening" if a.clock == "22:30" else "day"
runs = pathlib.Path(__file__).with_name(kind + ".runs")
n = int(runs.read_text()) + 1 if runs.exists() else 1
runs.write_text(str(n))
pathlib.Path(__file__).with_name(kind + ".clock").write_text(a.clock)
t0 = time.time()
time.sleep({"day": 3.0, "evening": 4.0, "styles": 0.5}[kind])
with open(pathlib.Path(__file__).with_name("spans.txt"), "a") as f:
    f.write(f"{kind} {n} {t0} {time.time()}\\n")
red = os.environ.get("DP_FAKE_RED", "").split(",")
if kind in red and (n == 1 or "always" in red):
    print(f"RED {kind}: прыжок")
    sys.exit(1)
print(f"OK {kind}: движение 3/3")
'''


def _quiet(fn, *args, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(*args, **kw)
    return code, out.getvalue()


def suite_dev_ps1_lists(res: Result) -> None:
    """dev.ps1: список через запятую без кавычек PowerShell делает массивом — до dev.py он доходит одним словом."""
    with tempfile.TemporaryDirectory() as tmp:
        box = pathlib.Path(tmp)
        (box / "scripts").mkdir()
        (box / "scripts" / "dev.py").write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
        shutil.copy2(ROOT / "dev.ps1", box / "dev.ps1")
        # python.exe из venv ищет pyvenv.cfg уровнем выше Scripts: связать весь venv, иначе — одну папку
        venv = sys.prefix != sys.base_prefix
        link = box / ".venv-desktop" / ("" if venv else "Scripts")
        link.parent.mkdir(exist_ok=True)
        target = sys.prefix if venv else str(pathlib.Path(sys.executable).parent)
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), target], capture_output=True, text=True)
        try:
            res.ok("якорь: python.exe копии на месте", made.returncode == 0 and (
                box / ".venv-desktop" / "Scripts" / "python.exe").is_file(), made.stdout + made.stderr)
            cmd = f"& '{box / 'dev.ps1'}' heavy x --styles clar,sticla --grid 8,15 'a b' 'c,d' -j 4"
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            got = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else r.stderr
            res.check("`--styles clar,sticla` и `--grid 8,15` — одним словом, прочее как было", got,
                      ["heavy", "x", "--styles", "clar,sticla", "--grid", "8,15", "a b", "c,d", "-j", "4"])
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(box / "dev.ps1"),
                                "bench", "--skip", "a,b"], capture_output=True, text=True, encoding="utf-8")
            res.check("через -File (строки) — как было", json.loads(r.stdout.strip() or "null"),
                      ["bench", "--skip", "a,b"])
        finally:
            if link.exists():
                os.rmdir(link)                  # снять саму связь: обход rmtree ушёл бы внутрь Python


def suite_land_pick(res: Result) -> None:
    """Посадка гонит стенды и мутацию по тронутому, движение тройкой разом, весь набор — отметкой перед сборкой."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    _stand_pick_checks(res, dev)
    _motion_together_checks(res, dev)
    _bench_lanes_checks(res, dev)
    _old_step_names_checks(res, dev)
    with _own_locks(), _git_repo(dev) as (tmp, repo, git, write, commit):
        _mutation_pick_checks(res, dev, git, write, commit)
        _full_mark_checks(res, dev, git, write, commit)
        _land_pick_checks(res, dev, tmp, repo, git, commit)


def _bench_lanes_checks(res: Result, dev) -> None:
    """Дорожки bench: spa_shift рядом с лёгкими, красное — ещё раз в одиночку после обеих, прочие — потом."""
    todo = [(n, d) for n, d in dev.BENCHES if n != "motion_check"]
    lane, side = dev.BENCH_LANE, [n for n, _ in todo if n in dev.LIGHT_STANDS]
    rest = [n for n, _ in todo if n != lane and n not in side]
    res.ok("якорь: у дорожки spa_shift есть лёгкие соседи и стенды после", lane in dict(todo) and side and rest,
           (side, rest))
    spans: dict = {}
    guard = threading.Lock()

    def fake(red: dict):
        def run(python, name, log=None):
            t0 = time.time()
            time.sleep(0.8 if name == lane else 0.1)
            with guard:
                spans.setdefault(name, []).append((t0, time.time()))
                n = len(spans[name])
            if log:
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text(name, encoding="utf-8")
            return (red.get(name, {}).get(n, 0), [f"{name} итог {n}"], "", time.time() - t0)
        return run

    real = dev._bench_run
    try:
        with tempfile.TemporaryDirectory() as tmp:
            dev._bench_run = fake({side[-1]: {1: 1}, rest[0]: {1: 1}})
            code, out = _quiet(dev._bench_body, "py", todo, True, pathlib.Path(tmp))
            first = min(spans[side[0]])
            res.ok("spa_shift идёт рядом с первым лёгким стендом",
                   spans[lane][0][0] < first[1] and first[0] < spans[lane][0][1], spans)
            res.ok("лёгкие — по одному друг за другом",
                   all(spans[a][0][1] <= spans[b][0][0] for a, b in zip(side, side[1:])), spans)
            res.ok("красное дорожкой — ещё раз в одиночку, после обеих дорожек",
                   len(spans[side[-1]]) == 2 and spans[side[-1]][1][0] >= spans[lane][0][1], spans)
            res.ok("…оба итога в выводе, решает одиночный", f"дорожкой: {side[-1]} итог 1" in out
                   and f"в одиночку: {side[-1]} итог 2" in out and "/" in out, out)
            res.ok("прочие стенды — после дорожек, без повтора", all(
                spans[n][0][0] >= spans[lane][0][1] for n in rest) and len(spans[rest[0]]) == 1, spans)
            res.check("красный из прочих красит итог", code, 1)
            res.ok("--logs: вывод каждого прогона своим файлом", {f"{side[-1]}.log", f"{side[-1]}-alone.log",
                   f"{lane}.log"} <= {p.name for p in pathlib.Path(tmp).iterdir()}, sorted(os.listdir(tmp)))
        spans.clear()
        dev._bench_run = fake({lane: {1: 1, 2: 1}, side[0]: {1: dev.NOT_RUN}})
        code, out = _quiet(dev._bench_body, "py", todo, True)
        res.ok("красное и в одиночку — красное; «не начинал» не повторяется",
               code == 1 and len(spans[lane]) == 2 and len(spans[side[0]]) == 1 and "RED spa_shift" in out, out)
        spans.clear()
        dev._bench_run = fake({side[-1]: {1: 1}})
        code, out = _quiet(dev._bench_body, "py", todo)
        order = sorted(spans, key=lambda n: spans[n][0][0])
        res.ok("без --lanes — подряд, по списку, без повтора", code == 1 and order == [n for n, _ in todo]
               and all(len(v) == 1 for v in spans.values()) and all(
                   spans[a][0][1] <= spans[b][0][0] for a, b in zip(order, order[1:])), (order, out))
        spans.clear()
        ok_run = fake({})

        def broken(python, name, log=None):
            if name == lane and lane not in spans:
                spans[lane] = [(time.time(), time.time())]
                raise OSError("python пропал")
            return ok_run(python, name, log)
        dev._bench_run = broken
        try:
            code, out = _quiet(dev._bench_body, "py", todo, True)
        except Exception as e:
            code, out = None, f"{type(e).__name__}: {e}"
        res.ok("упавшая дорожка — красное со своей ошибкой, решает повтор в одиночку",
               code == 0 and "OSError: python пропал" in out and len(spans[lane]) == 2, out)
    finally:
        dev._bench_run = real
    with tempfile.TemporaryDirectory() as tmp:
        tree, got = pathlib.Path(tmp), {}
        (tree / "scripts").mkdir()
        for new in (True, False):
            keys = '"--skip", "--lanes"' if new else '"--skip"'
            (tree / "scripts" / "dev.py").write_text(f"import sys\nprint('7/7', *sys.argv[1:])  # {keys}\n",
                                                     encoding="utf-8")
            got[new] = dict(dev._land_gates(tree, "x", "22:30", tree / "home"))["bench"](tree / "bench.log")
        res.ok("посадка гонит bench дорожками; сводимый dev.py без --lanes — подряд",
               got[True][0] and "--lanes" in got[True][1] and got[False][0] and "--lanes" not in got[False][1], got)


def _old_step_names_checks(res: Result, dev) -> None:
    """Прежние шаги motion-day/-evening/-styles — синонимы шага motion, со строкой об этом."""
    got = {}
    real = dev.land
    dev.land = lambda argv, name, **kw: got.update(kw) or 0
    try:
        code, out = _quiet(dev.cmd_land, ["--skip", "motion-day,motion-styles", "feat/a"])
        res.ok("--skip motion-day — шаг motion, сказано словами",
               code == 0 and got.get("skip") == {"motion"} and "один шаг motion" in out, (got, out))
        code, out = _quiet(dev.cmd_land, ["--name", "x", "--from", "motion-evening", "--stop-before", "motion-day"])
        res.ok("--from / --stop-before по прежнему имени — motion",
               code == 0 and got.get("start") == "motion" and got.get("stop_before") == "motion", got)
    finally:
        dev.land = real


def _stand_pick_checks(res: Result, dev) -> None:
    """Файл → стенды, которые его импортируют; мимо всех — ни одного; прочее и сам dev.py — весь набор."""
    names = [n for n, _ in dev.BENCHES]
    seen = dev.stand_closure()
    res.ok("якорь: у каждого стенда bench замыкание со своим файлом",
           all(f"scripts/{n}.py" in seen[n] and (ROOT / "scripts" / f"{n}.py").is_file() for n in names), seen)
    res.ok("файл стенда — его стенд в выборе", all(n in dev.stand_pick([f"scripts/{n}.py"])[0] for n in names))
    solo = sorted(f for f in set().union(*seen.values())
                  if f.startswith("tests/") and sum(f in s for s in seen.values()) == 1)
    f = solo[0] if solo else "tests/нет_такого.py"
    owner = [n for n in names if f in seen[n]]
    res.ok("якорь: файл тестов, который импортирует один стенд", len(owner) == 1, seen)
    res.check(f"{f} — только {owner}", dev.stand_pick([f]), (owner, [f"{f} — {', '.join(owner)}"]))
    blind = ["cloud/app/x.py", "docs/a.md", "README.md", ".github/workflows/t.yml",
             "frontend/src/a.test.tsx", "tests/test_nostand.py", "scripts/nostand.py"]
    res.check("мимо всех стендов (облако, документы, тесты клиента, наборы) — ни одного",
              dev.stand_pick(blind), ([], []))
    res.check("…и рядом с файлом стенда — только он", dev.stand_pick([*blind, f])[0], owner)
    for other in ("bot/app/core/pdf.py", "frontend/src/x.ts", "shell/src/main.rs", "installer/x.iss",
                  "tests/fixtures/x.json", "scripts/dev.py", "frontend/src/hooks/README.md", "new_dir/new.file"):
        res.check(f"{other} — весь набор, сказано почему", dev.stand_pick([f, other]),
                  (names, [f"{other} — весь набор"]))
    # что едет клинике или видно стенду, ни одним шаблоном слепоты не накрыто — кроме тестов клиента
    seen_files = set(dev.git_run("ls-files", "--", *dev.STAND_SEEN, *dev.SHIPPED).stdout.split("\n")) - {""}
    tests = set(dev.git_run("ls-files", "--", *(f":(glob){g}" for g in dev.CLIENT_TESTS)).stdout.split("\n"))
    res.ok("якорь: файлы выпуска и стендов нашлись", len(seen_files - tests) > 300, len(seen_files))
    lost = sorted(f for f in seen_files - tests if dev.stand_pick([f])[0] != names)
    res.check("файл выпуска или стендов без стенда — весь набор (ни один не выпал из выбора)", lost[:8], [])
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        files = {f"scripts/{n}.py": "import helper\n" for n in names}
        files.update({"scripts/helper.py": "from harness import x\n", "tests/harness.py": "RUN = 'lone.py'\n",
                      "tests/lone.py": "y = 1\n", "scripts/lone2.py": "import os\n"})
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        got = dev.stand_closure(root)
        res.ok("импорт — ребро, и через соседа: helper и harness видят все стенды",
               all({"scripts/helper.py", "tests/harness.py"} <= got[n] for n in names), got)
        res.ok("имя файла в строке — не импорт", not any("tests/lone.py" in got[n] for n in names), got)
        (root / f"scripts/{names[0]}.py").write_text("import (\n", encoding="utf-8")
        res.ok("стенд не разобрать — видит все файлы", {"tests/lone.py", "scripts/lone2.py"}
               <= dev.stand_closure(root)[names[0]])


def _mutation_pick_checks(res: Result, dev, git, write, commit) -> None:
    """Прогоны мутации — те, чья мишень тронута, и пустое дерево; тронуты входы — целиком."""
    inputs, jobs = dev._mutation_targets()
    target = next((t for _k, _e, t in jobs if t), "")
    mine = {k for k, _e, t in jobs if t == target}
    bare = {k for k, _e, t in jobs if t is None}
    res.ok("якорь: мишени мутации прочитаны, прогон пустого дерева есть",
           bool(target) and bool(bare) and "tests/mutate.py" in inputs, (target, bare, inputs))
    res.ok("каждая мишень — файл живого дерева", all((ROOT / t).is_file() for _k, _e, t in jobs if t),
           [t for _k, _e, t in jobs if t and not (ROOT / t).is_file()][:5])
    base = commit({target: "1\n", "docs/a.md": "1\n", "tests/mutate.py": "1\n"})
    git("checkout", "-q", "-b", "feat/mut")
    commit({"docs/a.md": "2\n"})
    keys, why = dev.mutation_pick(base)
    res.ok("мишени не тронуты — только пустое дерево, сказано словами",
           set(keys or ()) == bare and "не тронуты" in why, (keys, why))
    write({target: "2\n"})
    keys, why = dev.mutation_pick(base)
    res.ok("мишень тронута в дереве — её мутации и пустое дерево, файл и число названы",
           set(keys or ()) == mine | bare and f"{target} ({len(mine)})" in why, (keys, why))
    commit({target: "2\n"})
    res.check("…и в коммите ветки", set(dev.mutation_pick(base)[0] or ()), mine | bare)
    commit({"tests/mutate.py": "2\n"})
    keys, why = dev.mutation_pick(base)
    res.ok("тронут вход мутации — целиком, вход назван", keys is None and "tests/mutate.py" in why, why)
    keys, why = dev.mutation_pick("нет-такой-ветки")
    res.ok("разница не считается — целиком", keys is None and "целиком" in why, why)
    py = [str(dev.PYTHON), str(ROOT / "tests" / "mutate.py")]
    r = subprocess.run([*py, "--keys", ",".join(sorted(mine | bare)), "--list"], capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    res.check("mutate.py --keys … --list — ровно они", sorted(re.findall(r'"(\w+)"', r.stdout)),
              sorted(mine | bare))
    r = subprocess.run([*py, "--keys", "M0,Q9", "--list"], capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    res.ok("неизвестный ключ — отказ, ключ назван", r.returncode == 2 and "Q9" in r.stdout + r.stderr,
           r.stdout + r.stderr)
    git("checkout", "-q", "main")


def _full_mark_checks(res: Result, dev, git, write, commit) -> None:
    """Отметка коммита по частям: full гонит недостающие, подъём версии её не снимает, правка — снимает."""
    ver = {"bot/app/version.py": 'APP_VERSION = "1.0.0"\n', "frontend/package.json": '{\n "version": "1.0.0"\n}\n'}
    git("checkout", "-q", "-b", "rel/a")
    a = commit({**ver, "bot/x.py": "1\n"})
    ok, why = dev.full_covers()
    res.ok("отметки нет — не пройдено, части и команда названы",
           not ok and "mutate, motion, bench" in why and "dev full" in why, why)
    dev.full_mark_write(a, "land x", ["mutate"])
    ok, why = dev.full_covers()
    res.ok("одна часть — мало, недостающие названы", not ok and "не пройдены: motion, bench" in why, why)
    dev.full_mark_write(a, "land y", ["motion", "bench"])
    res.check("вторая отметка того же коммита дописывает части", dev.full_covers()[0], True)
    b = commit({k: v.replace("1.0.0", "1.0.1") for k, v in ver.items()})
    ok, why = dev.full_covers()
    res.ok("подъём версии одной строкой — отметка предка в силе", ok and a[:8] in why, why)
    c = commit({"bot/x.py": "2\n"})
    res.check("правка после отметки — не пройдено", dev.full_covers()[0], False)
    git("checkout", "-q", "-b", "rel/b", a)
    commit({"bot/app/version.py": 'APP_VERSION = "1.0.1"\n# и ещё\n'})
    res.check("подъём версии с лишней строкой — не пройдено", dev.full_covers()[0], False)
    (dev.full_marks() / f"{c}.json").write_text("{", encoding="utf-8")
    res.check("битая отметка — не пройдено, без падения", dev.full_covers(c)[0], False)
    res.check("full --verify: 0 со всеми частями, 1 без", (_quiet(dev.cmd_full, ["--verify", b])[0],
                                                          _quiet(dev.cmd_full, ["--verify", c])[0]), (0, 1))
    res.check("посадка: целиком — все три части",
              dev._land_whole([("mutate", "ок", "все сторожа краснеют", "", ""), ("motion", "ок", "разом", "", ""),
                               ("bench", "ок", "стендов 9", "", "")]), list(dev.FULL_PARTS))
    res.check("…по тронутому, по файлам, пропуск и красное — не целиком; движение целиком",
              dev._land_whole([("mutate", "ок", "все сторожа краснеют (по тронутому: 4 из 443)", "", ""),
                               ("motion", "ок", "разом", "", ""),
                               ("bench", "ок", "стендов 1 (по файлам: card_fit)", "", "")]), ["motion"])
    res.check("…пропуск и красное — не целиком",
              dev._land_whole([("mutate", "КРАСНОЕ", "x", "", ""), ("motion", "—", "мимо", "", ""),
                               ("bench", "—", "пропущено", "", "")]), [])
    names = ("heavy_run", "run", "run_mutate_parts", "motion_together", "_bench_body", "_full_tools")
    saved = {n: getattr(dev, n) for n in names}
    ran: list = []
    bench, lanes = [0], []
    try:
        dev.heavy_run = lambda what, wait, fn: (ran.append(what.split()[1]), fn())[1]
        dev.run = lambda *a, **k: 0
        dev.run_mutate_parts = lambda jobs, keys=None: 0
        dev.motion_together = lambda *a: [("day", 0, "OK", 1.0)]
        dev._bench_body = lambda python, todo, lane=False, *a: (lanes.append(lane), bench[0])[1]
        dev._full_tools = lambda: ("python", "npm")
        git("checkout", "-q", "-b", "rel/c", c)
        code, out = _quiet(dev.cmd_full, [])
        res.check("нет отметки — сборка клиента и три части", (code, ran), (0, ["build", *dev.FULL_PARTS]))
        res.check("…bench — дорожками", lanes, [True])
        res.ok("…и все части в отметке", dev.full_covers()[0], out)
        ran.clear()
        res.check("второй раз — ничего", (_quiet(dev.cmd_full, [])[0], ran), (0, []))
        e = commit({"bot/x.py": "3\n"})
        dev.full_mark_write(e, "land z", ["motion", "bench"])
        ran.clear()
        _quiet(dev.cmd_full, [])
        res.check("посадка прошла стенды целиком — только мутация, без сборки клиента", ran, ["mutate"])
        commit({"bot/x.py": "4\n"})
        bench[0] = 1
        code, out = _quiet(dev.cmd_full, [])
        res.ok("красный bench — код 1, bench не в отметке, прошедшие части — в ней",
               code == 1 and set(dev.full_done()[0]) == {"mutate", "motion"}, out)
        write({"bot/x.py": "грязь\n"})
        res.check("грязное дерево — отказ", _quiet(dev.cmd_full, [])[0], 2)
        git("checkout", "--", "bot/x.py")
    finally:
        for n, v in saved.items():
            setattr(dev, n, v)
    git("checkout", "-q", "main")


def _motion_together_checks(res: Result, dev) -> None:
    """Тройка движения: три процесса разом, своё время у каждого, красный — повтор после всех, в одиночку."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "scripts").mkdir()
        (root / "scripts" / "motion_check.py").write_text(_FAKE_MC, encoding="utf-8")
        logs = {key: root / "logs" / f"{key}.log" for key, *_ in dev.MOTION_RUNS}
        spans = root / "scripts" / "spans.txt"

        def go(red: str) -> tuple[dict, list]:
            for p in (root / "scripts").glob("*.runs"):
                p.unlink()
            spans.unlink(missing_ok=True)
            os.environ["DP_FAKE_RED"] = red
            try:
                got = {k: (code, said, secs) for k, code, said, secs in
                       dev.motion_together(root, sys.executable, logs, dev.LAND_EVENING)}
            finally:
                os.environ.pop("DP_FAKE_RED", None)
            rows = [line.split() for line in spans.read_text(encoding="utf-8").splitlines()]
            return got, [(k, int(n), float(t0), float(t1)) for k, n, t0, t1 in rows]

        got, rows = go("")
        res.check("три прогона, все зелёные", {k: v[0] for k, v in got.items()}, {"day": 0, "evening": 0, "styles": 0})
        first = {k: (t0, t1) for k, n, t0, t1 in rows if n == 1}
        res.ok("шли разом: каждый начался до конца дневного",
               len(first) == 3 and all(t0 < first["day"][1] for t0, _t1 in first.values()), first)
        res.ok("время — своё у каждого: стили короче дня", got["styles"][2] + 1.2 < got["day"][2],
               {k: round(v[2], 2) for k, v in got.items()})
        got, rows = go("day")
        alone = [t0 for k, n, t0, _t1 in rows if n == 2]
        res.ok("красное разом, зелёное в одиночку — зелёный, оба итога в словах",
               got["day"][0] == 0 and "разом красное" in got["day"][1] and "зелёное" in got["day"][1], got["day"])
        res.ok("…повтор — после всех трёх, а не рядом с идущими", len(alone) == 1
               and alone[0] >= max(t1 for _k, n, _t0, t1 in rows if n == 1), rows)
        got, _rows = go("styles,always")
        res.ok("красное и в одиночку — красный, сказано «тоже красное»",
               got["styles"][0] != 0 and "тоже красное" in got["styles"][1], got["styles"])
        clock = {k: (root / "scripts" / f"{k}.clock").read_text(encoding="utf-8") for k in ("day", "evening", "styles")}
        res.check("днём и стили — свой час посадки, вечер — вечерний", clock,
                  {"day": dev.LAND_DAY, "evening": dev.LAND_EVENING, "styles": dev.LAND_DAY})
        dev.motion_together(root, sys.executable, logs, dev.LAND_EVENING, dev.NOW)
        res.check("`now` — настоящий час: днём без --clock",
                  (root / "scripts" / "day.clock").read_text(encoding="utf-8"), "")


def _land_pick_checks(res: Result, dev, tmp, repo, git, commit) -> None:
    """Строка выбора в отчёте посадки, --full в командах продолжения, отметка частей, прошедших целиком."""
    names = [n for n, _ in dev.BENCHES]
    stand = {f"scripts/{n}.py": ("import helper\n" if n == names[0] else "x = 1\n") for n in names}
    base = commit({**stand, "scripts/helper.py": "y = 1\n", "bot/x.py": "1\n", "docs/a.md": "1\n"})
    git("update-ref", "refs/remotes/origin/main", base)
    for br, rel in (("feat/helper", "scripts/helper.py"), ("feat/docs", "docs/a.md"), ("feat/bot", "bot/x.py")):
        git("checkout", "-q", "-b", br, base)
        commit({rel: "2\n"})
    git("checkout", "-q", "-b", "feat/del", base)
    git("rm", "-q", "scripts/helper.py")
    git("commit", "-q", "-m", "del")
    git("checkout", "-q", "main")
    verdict = {"mutate": "все сторожа краснеют", "motion": "разом — днём ок", "bench": "стендов 9"}

    def gate(key: str):
        def fn(log: pathlib.Path):
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(f"{key}\n", encoding="utf-8")
            return True, verdict.get(key, "ок")
        return key, fn

    gates = [gate(k) for k in ("test", *dev.FULL_PARTS)]

    def row(name: str) -> str:
        rep = (tmp / "sandbox" / f"land-{name}" / "report.md").read_text(encoding="utf-8")
        return next((ln for ln in rep.splitlines() if ln.startswith(f"| {dev.PICK_ROW} |")), rep)

    verdict["mutate"] = "все сторожа краснеют (по тронутому: 4 из 443)"
    code, out = _quiet(dev.land, ["feat/helper"], "p1", gates=gates)
    res.ok("правка помощника одного стенда — в отчёте он один и «весь набор перед сборкой»",
           code == 0 and f"1 из {len(names)}: {names[0]};" in row("p1") and "dev full" in row("p1"), row("p1"))
    ok, why = dev.full_covers(git("rev-parse", "land/p1"))
    res.ok("мутация по тронутому — в отметке только стенды, мутация названа недостающей",
           not ok and "не пройдены: mutate" in why, why)
    code, out = _quiet(dev.land, ["feat/docs"], "p2", gates=gates)
    res.ok("правка мимо стендов — «ни одного»", code == 0 and "ни одного" in row("p2"), row("p2"))
    code, out = _quiet(dev.land, ["feat/del"], "p5", gates=gates)
    res.ok("удалённый модуль, который стенд ещё импортирует, — весь набор",
           code == 0 and "scripts/helper.py удалён — весь набор" in row("p5"), row("p5"))
    verdict["mutate"] = "все сторожа краснеют"
    code, out = _quiet(dev.land, ["feat/bot"], "p3", gates=gates)
    res.ok("незнакомый файл — весь набор, файл назван", code == 0 and "весь набор: bot/x.py" in row("p3"),
           row("p3"))
    ok, why = dev.full_covers(git("rev-parse", "land/p3"))
    res.ok("зелёная посадка всех трёх частей целиком — отметка её вершины", ok, why)
    code, out = _quiet(dev.land, ["feat/bot"], "p4", gates=gates, full=True, stop_before="bench")
    res.ok("--full: строка выбора и ключ в команде продолжения",
           code == dev.LAND_PAUSED and "--full" in row("p4") and "--from bench --full" in out, out)


_READY_STUB = """import sys
if "--ready" in sys.argv:
    print("паспорт «до» не сошёлся" if "--bad" in sys.argv else "сошлись")
    sys.exit(2 if "--bad" in sys.argv else 0)
"""
# импорт тестового файла из исходника клиента: тогда тест ехал бы в бандл, и его правка старила бы бандл
_TEST_IMPORT = re.compile(r"""(?:from|import)\s*\(?\s*['"][^'"]*(?:\.test(?:\.[jt]sx?)?|/test/[^'"]*)['"]""")


def suite_stand_ready(res: Result) -> None:
    """Стенд экрана сверяет бандл и свои условия до очереди: отказ, известный заранее, — сразу, а не после ожидания."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    for n in ("look_sweep", "motion_check", "card_fit", "loader_hold", "mount_sweep"):
        res.ok(f"якорь: {n} знает {dev.READY}", f'"{dev.READY}"' in (ROOT / "scripts" / f"{n}.py").read_text(encoding="utf-8"))
    src = ROOT / "frontend" / "src"
    files = [f for f in src.rglob("*.ts*") if not dev.client_test(f, ROOT)]
    res.ok("якорь: исходники клиента нашлись", len(files) > 50, len(files))
    res.check("исходник клиента не импортирует тест: правка теста бандл не старит",
              [str(f.relative_to(ROOT)) for f in files if _TEST_IMPORT.search(f.read_text(encoding="utf-8"))], [])
    card = ast.parse((ROOT / "scripts" / "card_fit.py").read_text(encoding="utf-8"))
    listed = {e.value for n in ast.walk(card) if isinstance(n, ast.Assign)
              and any(getattr(t, "id", "") == "PAIR_MARKS" for t in n.targets) for e in n.value.elts}
    used = {a.value for n in ast.walk(card) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "broken_tree"
            for a in n.args[1:2] if isinstance(a, ast.Constant)}
    used |= {d.value for n in ast.walk(card) if isinstance(n, ast.FunctionDef) and n.name == "broken_tree"
             for d in n.args.defaults if isinstance(d, ast.Constant) and isinstance(d.value, bytes)}
    res.ok("якорь: метки пар card_fit нашлись", len(used) >= 5, used)
    res.check("каждая метка пары card_fit — в PAIR_MARKS: её сверяет --ready до очереди", sorted(used - listed), [])
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        stub = root / "scripts" / "look_sweep.py"
        stub.parent.mkdir()
        stub.write_text(_READY_STUB, encoding="utf-8")
        (root / "scripts" / "helper.py").write_text(_READY_STUB, encoding="utf-8")
        (root / "frontend" / "src").mkdir(parents=True)
        (root / "frontend" / "src" / "main.tsx").write_text("x\n", encoding="utf-8")
        bundle = root / "bot" / "app" / "static" / "js" / "bundle.js"
        cmd = [sys.executable, "scripts/look_sweep.py", "--tag", "a"]
        res.check("не стенд экрана — не его дело", _quiet(dev.stand_ready, [sys.executable, "scripts/helper.py"], root)[0],
                  None)
        code, out = _quiet(dev.stand_ready, cmd, root)
        res.ok("бандла нет — отказ до очереди", code == dev.NOT_RUN and "не встаёт в очередь" in out, out)
        bundle.parent.mkdir(parents=True)
        bundle.write_text("b\n", encoding="utf-8")
        old = time.time() - 3600
        os.utime(bundle, (old, old))
        code, out = _quiet(dev.stand_ready, cmd, root)
        res.ok("бандл старше исходников — отказ до очереди, а не предупреждение", code == dev.NOT_RUN and "старше" in out, out)
        os.utime(root / "frontend" / "src" / "main.tsx", (old - 60, old - 60))
        test = root / "frontend" / "src" / "x" / "late.test.tsx"
        test.parent.mkdir()
        test.write_text("t\n", encoding="utf-8")
        code, out = _quiet(dev.stand_ready, cmd, root)
        res.ok("тест клиента новее бандла — бандл свежий, условия сошлись", code is None and "сошлись" in out, out)
        code, out = _quiet(dev.stand_ready, [*cmd, "--bad"], root)
        res.ok("условия стенда не сошлись — его код и его слова", code == 2 and "не сошёлся" in out, out)
        saved, queued = (dev.heavy_run, dev.light_run), []
        dev.heavy_run = dev.light_run = lambda *a, **k: queued.append(a) or 0
        was = pathlib.Path.cwd()
        os.chdir(root)
        try:
            code, out = _quiet(dev.cmd_heavy, [*cmd, "--bad"])
            res.check("dev heavy: отказ условий — код стенда, в очередь не встал", (code, len(queued)), (2, 0))
            code, out = _quiet(dev.cmd_heavy, cmd)
            res.check("dev heavy: условия сошлись — в очередь", (code, len(queued)), (0, 1))
        finally:
            os.chdir(was)
            dev.heavy_run, dev.light_run = saved
    for hour, bad in (("11:40", False), ("now", False), (None, False), ("25:00", True), ("1140", True)):
        res.check(f"час прогона {hour!r}", bool(dev.motion_hour_error(hour)), bad)


def _affected_gates(ran: list, red: set):
    """Подставные ворота с именами шагов посадки: красные — из `red`."""
    def gate(key: str):
        def fn(log: pathlib.Path):
            ran.append(key)
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(f"{key}\n", encoding="utf-8")
            return key not in red, f"{key} итог"
        return key, fn
    return [gate(k) for k in ("comments", "mutate", "test", "vitest", "build", "motion", "bench")]


_FAKE_MUTATE = """import json, sys
print(json.dumps({"inputs": ["tests/mutate.py"], "jobs": [["M0", "x", "bot/x.py"], ["L0", "bare", None]]}))
"""


def suite_land_affected(res: Result) -> None:
    """После починки в ветке — свести заново и повторить только задетое; сомнение — весь набор; отметка — не от неполного."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")
    ran: list = []
    with _own_locks(), _git_repo(dev) as (tmp, repo, git, write, commit):
        names = [n for n, _ in dev.BENCHES]
        stand = {f"scripts/{n}.py": "x = 1\n" for n in names}
        base = commit({**stand, "tests/mutate.py": _FAKE_MUTATE, "bot/x.py": "1\n", "docs/a.md": "1\n",
                       "frontend/src/a.ts": "1\n"})
        git("update-ref", "refs/remotes/origin/main", base)
        git("checkout", "-q", "-b", "feat/x", base)
        commit({"bot/x.py": "2\n", "frontend/src/a.ts": "2\n"})
        git("checkout", "-q", "main")
        home = tmp / "sandbox" / "land-af"

        def rows() -> dict:
            rep = (home / "report.md").read_text(encoding="utf-8")
            return {ln.split(" | ")[0][2:]: ln for ln in rep.splitlines() if ln.startswith("| ")}

        code, out = _quiet(dev.land, ["feat/x"], "af", gates=_affected_gates(ran, {"motion"}))
        res.check("якорь: первый запуск красный на motion, до него — зелёные", (code, ran),
                  (1, ["comments", "mutate", "test", "vitest", "build", "motion"]))
        res.ok("стоп называет повтор задетого", "--again --affected --name af" in out, out)
        git("checkout", "-q", "feat/x")
        commit({"frontend/src/late.test.tsx": "t\n", f"scripts/{names[0]}.py": "x = 2\n"})
        git("checkout", "-q", "main")
        ran.clear()
        code, out = _quiet(dev.land, [], "af", again=True, affected=True, gates=_affected_gates(ran, set()))
        got = rows()
        res.check("починка мимо мутации: мутация не повторяется, прочее — да", (code, ran),
                  (0, ["comments", "test", "vitest", "build", "motion", "bench"]))
        res.ok("строка мутации — «не задет», с чего и прошлый итог", "| mutate | — | не задет с " in got.get("mutate", "")
               and "там ок — mutate итог" in got.get("mutate", ""), got.get("mutate"))
        res.ok("строка «повтор задетого» — что не повторяется", "не повторяются mutate" in got.get(dev.AFFECTED_ROW, ""),
               got.get(dev.AFFECTED_ROW))
        tip = git("rev-parse", "land/af")
        res.check("мутация не прошла здесь — в отметку она не идёт", "mutate" in dev.full_done(tip)[0], False)
        res.ok("ветки — из прошлого отчёта", "feat/x" in out, out)

        git("checkout", "-q", "feat/x")
        commit({"docs/a.md": "2\n"})
        git("checkout", "-q", "main")
        ran.clear()
        code, out = _quiet(dev.land, [], "af", again=True, affected=True, gates=_affected_gates(ran, set()))
        res.check("правка мимо всего: повторяется только то, что видит всё дерево", (code, ran),
                  (0, ["comments", "test", "build"]))
        tip = git("rev-parse", "land/af")
        res.check("неполный набор — full --verify не зеленеет", _quiet(dev.cmd_full, ["--verify", tip])[0], 1)
        plan, _said, _lines = dev._land_affected(dev._land_prev(home), home / "wt", base, tip, [dev.LAND_DAY,
                                                 dev.LAND_EVENING], None)
        res.check("мутация не задета — прогон движка её не повторит (её вершина — эта)", plan["mutated_at"], tip)
        plan, _said, lines = dev._land_affected(dev._land_prev(home), home / "wt", base, tip, ["now", dev.LAND_EVENING],
                                                None)
        res.ok("другой час днём — движение повторяется", "motion" not in plan["skip"], lines)

        # шаги облака гонит и сводит dev.py дерева: его правка повторяет их наравне с правкой cloud/
        git("checkout", "-q", "-b", "cloud-sees", base)
        shas = [base, commit({"docs/c.md": "1\n"}), commit({"scripts/dev.py": "1\n"}), commit({"cloud/app/x.py": "1\n"})]
        git("checkout", "-q", "main")
        kept = []
        for was, now in zip(shas, shas[1:]):
            green = {k: {"sha": was, "t": time.time()} for k in ("cloud", "cloud-mutate")}
            plan, _said, _lines = dev._land_affected({"green": green, "tip": was, "base": base}, repo, base, now, [], None)
            kept.append(sorted(plan["skip"]))
        res.check("шаги облака: мимо — не повторяются; тронут dev.py или cloud/ — повторяются", kept,
                  [["cloud", "cloud-mutate"], [], []])

        old = json.loads((home / "report.json").read_text(encoding="utf-8"))
        for g in old["green"].values():
            g["t"] -= 2 * 86400
        (home / "report.json").write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
        ran.clear()
        _quiet(dev.land, [], "af", again=True, affected=True, gates=_affected_gates(ran, set()))
        res.check("зелёное не сегодняшнее — весь набор", ran, ["comments", "mutate", "test", "vitest", "build", "motion",
                                                             "bench"])
        moved = commit({"docs/b.md": "1\n"})
        git("update-ref", "refs/remotes/origin/main", moved)
        ran.clear()
        code, out = _quiet(dev.land, [], "af", again=True, affected=True, gates=_affected_gates(ran, set()))
        res.ok("main ушёл — весь набор, словами", len(ran) == 7 and "main ушёл" in rows().get(dev.AFFECTED_ROW, ""),
               (ran, rows().get(dev.AFFECTED_ROW)))

        ran.clear()
        code, out = _quiet(dev.land, ["feat/x"], "kg", gates=_affected_gates(ran, {"test", "build"}), keep_going=True)
        rep = (tmp / "sandbox" / "land-kg" / "report.md").read_text(encoding="utf-8")
        res.check("--keep-going: после красного шаги идут, стенды — нет при красной сборке", (code, ran),
                  (1, ["comments", "mutate", "test", "vitest", "build"]))
        res.ok("…стенды строкой «не запускался: build красный», итог красный с повтором задетого",
               "| motion | — | не запускался: build красный" in rep and "--again --affected --name kg" in rep, rep)
        ran.clear()
        _quiet(dev.land, ["feat/x"], "kg", again=True, gates=_affected_gates(ran, {"test"}), keep_going=True)
        res.check("--keep-going: красный прогон движка стендов не останавливает", ran,
                  ["comments", "mutate", "test", "vitest", "build", "motion", "bench"])
    with contextlib.redirect_stdout(io.StringIO()):
        for argv in (["--affected", "--resume", "--name", "af"], ["--affected", "--full", "--name", "af"],
                     ["--day", "99:99", "feat/x"]):
            res.check(f"dev land {' '.join(argv)} — отказ", dev.cmd_land(argv), 2)


def suite_land_queue(res: Result) -> None:
    """Посадка отпускает замок между шагами: ждущий не ждёт её всю, но и она не голодает."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev = importlib.import_module("dev")

    def land(*args, **kw) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.land(*args, **kw)
        return code, out.getvalue()

    with _own_locks(), _git_repo(dev) as (tmp, repo, git, write, commit):
        base = commit({"a.txt": "1\n"})
        git("update-ref", "refs/remotes/origin/main", base)
        git("checkout", "-q", "-b", "feat/a", "main")
        commit({"a.txt": "2\n"})
        git("checkout", "-q", "main")
        procs, seen = [], {}
        first, second = tmp / "first.txt", tmp / "second.txt"
        watch = dev.time = _Stopwatch()

        def gate(key: str, does=None, secs: float = 0.1):
            def fn(log: pathlib.Path):
                seen[key] = (first.exists(), second.exists())
                watch.lasts(secs, does or (lambda: None))
                return True, f"{key} итог"
            return key, fn

        def waiter(mark: pathlib.Path, secs: float, who: str) -> None:
            procs.append(_stranger(_WAITER, mark, secs, who=who))
            res.ok(f"якорь: {who} ждёт, пока идёт шаг", _until(lambda: len(dev.lock_queue()) == 1))

        def probe() -> None:
            p = _stranger(_LAND_PROBE)
            seen["probe"] = p.communicate(timeout=60)[0].strip().splitlines()[-1:]

        try:
            code, out = land(["feat/a"], "q", gates=[
                gate("g1", lambda: waiter(first, 1.0, "короткий")),
                gate("g2", lambda: waiter(second, 0.5, "следующий")),
                gate("g3", probe, secs=600.0), gate("g4")])
            rep = (tmp / "sandbox" / "land-q" / "report.md").read_text(encoding="utf-8")
            res.check("посадка с ждущими — зелёная", code, 0)
            res.check("ждавший первый шаг прошёл до второго", seen["g2"][0], True)
            res.check("чужого прошло больше своего — следующий ждёт, посадка идёт дальше", seen["g3"],
                      (True, False))
            res.check("отработав своё, посадка пропускает и следующего", seen["g4"], (True, True))
            rows = [ln for ln in rep.splitlines() if ln.startswith("| очередь |")]
            res.ok("в таблице — кого пропустила и сколько ждала",
                   len(rows) == 2 and "короткий" in rows[0] and "heavy снимок" in rows[0]
                   and "следующий" in rows[1], rep)
            res.check("вторая посадка между шаги первой не вклинивается", seen["probe"], ["NoneType"])
            res.check("после посадки — ни замка, ни места",
                      (dev.heavy_holder(), dev.heavy_holder("Land"), dev.lock_queue()), (None, None, []))

            holder = _stranger(_HOLDER)
            procs.append(holder)
            holder.stdout.readline()
            ran: list = []
            code, out = land([], "q", resume=True, wait=False, gates=[gate("g1", lambda: ran.append(1))])
            res.check("замок занят, --no-wait — код занятости, шаги не идут", (code, ran), (dev.BUSY, []))
            res.check("…и посадку другим не занимает", dev.heavy_holder("Land"), None)
            holder.kill()
            holder.wait(10)

            other = _stranger(_LANDING, who="другая посадка")
            procs.append(other)
            other.stdout.readline()
            code, out = land([], "q", resume=True, gates=[gate("g1")])
            rep = (tmp / "sandbox" / "land-q" / "report.md").read_text(encoding="utf-8")
            res.ok("ждала конца другой посадки — в таблице названо, чьей",
                   code == 0 and any(ln.startswith("| очередь |") and "другая посадка" in ln and "land b" in ln
                                     for ln in rep.splitlines()), rep)

            code, out = land([], "q", resume=True, start="g2", stop_before="g2",
                             gates=[gate("g1"), gate("g2")])
            res.check("пауза --stop-before отпускает и замок, и место посадки",
                      (code, dev.heavy_holder(), dev.heavy_holder("Land")), (dev.LAND_PAUSED, None, None))

            wt = tmp / "sandbox" / "land-q" / "wt"
            for label, does, word, cmd in (
                    ("незакоммиченное в дереве посадки", lambda: write({"a.txt": "чужое\n"}, wt),
                     "незакоммиченное: a.txt", "--resume --name q --from g2"),
                    ("чужой коммит в дереве посадки", lambda: commit({"a.txt": "чужое\n"}, wt),
                     "вершина дерева посадки", "--resume --name q --from g2"),
                    ("main ушёл вперёд", lambda: git("update-ref", "refs/heads/main", "feat/a"),
                     "main ушёл", "--again feat/a --name q")):
                seen.clear()
                git("reset", "-q", "--hard", cwd=wt)
                code, out = land([], "q", resume=True, gates=[gate("g1", does), gate("g2")])
                res.check(f"{label} между шагами — стоп, следующий шаг не идёт",
                          (code, sorted(seen)), (1, ["g1"]))
                res.ok("…сказано, что сменилось и чем продолжить", word in out and cmd in out, out)
        finally:
            dev.time = time
            for p in procs:
                if p.poll() is None:
                    p.kill()
                p.wait(10)


def _land_cloud_checks(res: Result, dev, tmp, repo, git, commit, base) -> None:
    """Шаги cloud и cloud-mutate: только у правки в cloud/; нет окружения облака — красное словами."""
    steps = list(dev.LAND_STEPS)
    res.ok("шаги облака — после ruff, до стендов",
           steps.index("ruff") < steps.index("cloud") < steps.index("cloud-mutate") < steps.index("motion"),
           steps)
    venv = tmp / "tree" / "cloud" / ".venv" / "Scripts" / "python.exe"
    venv.parent.mkdir(parents=True)
    venv.write_bytes(b"")
    res.check("окружение облака — своё у дерева", dev.cloud_python(tmp / "tree"), venv)
    home = tmp / "sandbox" / "land-cloud"
    git("checkout", "-q", "-b", "feat/cloud-gate", base)
    real = dev.cloud_python
    try:
        gates = dict(dev._land_gates(repo, base, "22:30", home))
        res.check("cloud/ не тронут — оба шага пропущены",
                  [gates[k](home / f"{k}.log") for k in ("cloud", "cloud-mutate")],
                  [(None, "cloud/ не тронут")] * 2)
        commit({"cloud/tests/run_tests.py": "print('3/3 прошло за 0.1 с')\n",
                "cloud/tests/mutate.py": "print('ok пара: код 1, красных 2')\nprint('все 2 мутаций красные')\n"})
        ok, why = gates["cloud"](home / "c.log")
        res.ok("окружения облака нет — красное, сказано где и как завести", ok is False and ".venv" in why, why)
        dev.cloud_python = lambda tree: pathlib.Path(sys.executable)
        ok, why = gates["cloud"](home / "c.log")
        res.ok("прогон облака — итог прогона", ok is True and "3/3 прошло" in why, why)
        ok, why = gates["cloud-mutate"](home / "m.log")
        res.ok("мутация облака — её последняя строка, а не строка пары",
               ok is True and why == "все 2 мутаций красные", why)
        commit({"cloud/tests/mutate.py": "print('✗ пара: код 0')\nprint('СЛЕПЫХ: 1 из 2')\nraise SystemExit(1)\n"})
        ok, why = gates["cloud-mutate"](home / "m.log")
        res.ok("слепая пара — красное с итогом мутации", ok is False and "СЛЕПЫХ: 1 из 2" in why, why)
        # свой dev.py у сводимого кода: шаги облака идут его командами, частями, и -j посадки до них доходит
        commit({"scripts/dev.py": "import sys\ndef cmd_cloud(a):\n    return a\nprint('7/7 прошло', *sys.argv[1:])\n"})
        got = [dict(dev._land_gates(repo, base, "22:30", home, jobs=n))[k](home / "j.log")
               for n in (4, None) for k in ("mutate", "test", "cloud", "cloud-mutate")]
        res.check("посадка с -j 4: мутация, прогон и оба шага облака — в 4 частях; без ключа — по умолчанию dev",
                  got, [(True, f"7/7 прошло {w}") for w in ("mutate -j 4", "test -j 4", "cloud -j 4", "cloud-mutate -j 4",
                                                          "mutate", "test", "cloud", "cloud-mutate")])
    finally:
        dev.cloud_python = real
        git("checkout", "-q", "main")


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
        _land_prose_checks(res, dev, tmp, repo, git, commit, gate, land, base)


def _land_prose_checks(res: Result, dev, tmp, repo, git, commit, gate, land, base) -> None:
    """Ветки чистки `cmt/…`: шаг same после comments; зелёный — стенды «пропущено» без
    ручной причины, тронутый код — стоп."""
    steps = list(dev.LAND_STEPS)
    res.check("шаг same — сразу после comments", steps.index("same"), steps.index("comments") + 1)
    res.check("ветка чистки узнаётся по имени",
              [dev.prose_branch(b) for b in ("cmt/x", "refs/heads/cmt/x", "feat/cmt-tools", "feat/cmt/x")],
              [True, True, False, False])
    for br, text in (("cmt/ok", "1  # почему\n"), ("cmt/bad", "2\n")):
        git("checkout", "-q", "-b", br, "main")
        commit({"bot/app/core/pdf.py": text})
    git("checkout", "-q", "main")

    home = tmp / "sandbox" / "land-real"
    real = dict(dev._land_gates(repo, base, "22:30", home, ["cmt/ok"]))
    ok, why = real["same"](home / "same.log")
    res.ok("настоящий шаг same: ветка одной прозы — зелёный", ok is True and "только проза" in why, why)
    ok, why = dict(dev._land_gates(repo, base, "22:30", home, ["cmt/bad"]))["same"](home / "same.log")
    res.ok("…ветка с кодом — красный, файл назван", ok is False and "bot/app/core/pdf.py" in why, why)
    ok, why = dict(dev._land_gates(repo, base, "22:30", home, ["feat/srv"]))["same"](home / "same.log")
    res.ok("…без веток чистки — пропуск", ok is None, why)
    ok, why = dict(dev._land_gates(repo, base, "22:30", home, ["feat/srv", "cmt/ok"]))["same"](home / "s.log")
    res.ok("…смешанная посадка — сверяет только ветку чистки", ok is True, why)

    verdict = [True]

    def same(log: pathlib.Path):
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("same: журнал\n", encoding="utf-8")
        return verdict[0], "same итог"

    stands = list(dev.LAND_STANDS)
    gates = [gate("comments"), ("same", same), gate("test"), *(gate(k) for k in stands)]
    skipped = f"пропущено: {dev.PROSE_STANDS}"

    code, out = land(["cmt/ok"], "c1", gates=gates)
    rep = (tmp / "sandbox" / "land-c1" / "report.md").read_text(encoding="utf-8")
    res.ok("cmt/…, same зелёный — посадка зелёная без стендов", code == 0, out)
    for key in stands:
        res.ok(f"…{key} — «{skipped}»", f"| {key} | — | {skipped} |" in rep, rep)
    res.ok("…итог называет причину", f"без стендов экрана ({dev.PROSE_STANDS})" in out, out)
    res.ok("…ключ --no-stands не понадобился, сказано в начале", "Ветки cmt/" in out, out)

    code, out = land([], "c1", resume=True, start="test", gates=gates)
    rep = (tmp / "sandbox" / "land-c1" / "report.md").read_text(encoding="utf-8")
    res.ok("продолжение без same: ветки из прошлого запуска, same «ок» оттуда — стенды пропущены",
           code == 0 and f"| bench | — | {skipped} |" in rep, rep)

    verdict[0] = False
    code, out = land(["cmt/bad"], "c2", gates=gates)
    res.ok("same красный — посадка стоп на нём, стенды не шли",
           code == 1 and "КРАСНОЕ на «same»" in out and not any(k in out for k in ("> test", "> bench")), out)
    code, out = land(["cmt/bad"], "c3", gates=gates, no_stands="только комментарии")
    res.ok("…и с --no-stands: ключ не заменяет same", code == 1 and "здесь не нужен" in out
           and "КРАСНОЕ на «same»" in out, out)

    verdict[0] = None
    code, out = land(["cmt/ok"], "c4", gates=gates)
    rep = (tmp / "sandbox" / "land-c4" / "report.md").read_text(encoding="utf-8")
    res.ok("same пропущен — стенды идут", code == 0 and "| bench | ок |" in rep, rep)

    verdict[0] = True
    code, out = land(["feat/front", "cmt/ok"], "c5", gates=gates)
    rep = (tmp / "sandbox" / "land-c5" / "report.md").read_text(encoding="utf-8")
    res.ok("смешанная посадка — стенды идут и при зелёном same", code == 0 and "| bench | ок |" in rep, rep)


def suite_shot_base(res: Result) -> None:
    """Готовую папку «до» берут, только если кадры сравнимы; иначе отказ называет, что разошлось."""
    sys.path.insert(0, str(ROOT / "scripts"))
    dev, sb = importlib.import_module("dev"), importlib.import_module("shot_base")
    res.check("файлы стенда, по которым сверяют, на месте", [f for f in sb.STAND if not (ROOT / f).is_file()], [])
    shot = {"clock": "2026-12-17 11:40", "grid": 8, "styles": ["clar", "sticla"], "menu": "soft", "only": None}
    with _git_repo(dev) as (tmp, repo, git, write, commit):
        bundle = {"bot/app/static/js/bundle.js": "b\n"}

        def at(ref: str, files: dict | None = None, branch: str = "") -> str:
            git("checkout", "-q", *(["-b", branch] if branch else []), ref)
            sha = commit(files) if files else git("rev-parse", "HEAD")
            write(bundle)
            return sha

        def before(name: str, **over) -> pathlib.Path:
            box = tmp / name
            box.mkdir(exist_ok=True)
            sb.write(box, sb.passport(repo, **{**shot, **over}))
            return box

        def said(label: str, why: list, *words: str) -> None:
            ok = len(why) == (1 if words else 0) and all(w in "".join(why) for w in words)
            res.ok(label, ok, why)

        base = commit({".gitignore": "bundle.js\n", "bot/app/a.py": "1\n", "cloud/c.py": "1\n",
                       "frontend/src/x.tsx": "x\n", "scripts/grid_seed.py": "1\n"})
        write(bundle)
        wave = before("wave")
        at("main", {"bot/app/a.py": "моё\n"}, "feat/a")
        said("«до» с основания ветки, правка моя — сравнивать можно", sb.refuse(wave, repo, **shot))
        write({"bot/app/a.py": "ещё не в коммите\n"})
        said("незакоммиченная правка у «после» — тоже можно", sb.refuse(wave, repo, **shot))
        dirty = before("dirty")
        git("checkout", "-q", "--", ".")
        said("«до» с незакоммиченной правкой — отказ с файлом", sb.refuse(dirty, repo, **shot), "bot/app/a.py")
        write({"bot/app/new.py": "новый файл\n"})
        dirty = before("dirty")
        (repo / "bot/app/new.py").unlink()
        said("…и с новым файлом вне git — тоже", sb.refuse(dirty, repo, **shot), "bot/app/new.py")
        mid = before("mid")
        at("feat/a", {"bot/app/a.py": "второй шаг\n"})
        said("«до» с прошлого шага своей ветки — можно", sb.refuse(mid, repo, **shot))

        at("main", {"cloud/c.py": "2\n"})
        cloud = before("cloud")
        git("checkout", "-q", "feat/a")
        said("main ушёл только облаком — кадры те же, можно", sb.refuse(cloud, repo, **shot))
        newer = at("main", {"bot/app/b.py": "чужое\n", "frontend/src/x.test.tsx": "t\n"})
        later = before("later")
        git("checkout", "-q", "feat/a")
        said("«до» с main новее основания — отказ: коммит и чужой файл, тест клиента не в счёт",
             sb.refuse(later, repo, **shot), newer[:8], base[:8], "bot/app/b.py")
        at("main", branch="feat/b")
        said("«до» старше основания ветки — отказ", sb.refuse(wave, repo, **shot), base[:8], "bot/app/b.py")
        said("…а названный нарочно коммит — можно", sb.refuse(wave, repo, commit=base[:10], **shot))
        said("…но только тот, с которого снято", sb.refuse(wave, repo, commit=newer, **shot), "а не с")
        said("…и не выдуманный", sb.refuse(wave, repo, commit="nope", **shot), "а не с nope")
        git("branch", "-q", "-m", "main", "trunk")
        try:
            sb.refuse(wave, repo, **shot)
            res.ok("git не ответил — стоп словами, а не «сравнивать можно»", False)
        except SystemExit as e:
            res.ok("git не ответил — стоп словами, а не «сравнивать можно»", "merge-base" in str(e), e)
        git("branch", "-q", "-m", "trunk", "main")
        git("checkout", "-q", "feat/a")

        for key, now, words in (("clock", "2026-12-18 11:40", ("часы", "12-17", "12-18")), ("grid", 15, ("сетке",)),
                                ("menu", "brand", ("меню",)), ("styles", ["clar", "calm"], ("стили", "calm"))):
            said(f"другое условие съёмки ({key}) — отказ словами", sb.refuse(wave, repo, **{**shot, key: now}), *words)
        said("часть стилей и экранов «до» — можно",
             sb.refuse(wave, repo, **{**shot, "styles": ["clar"], "only": ["patients"]}))
        said("«до» снято не по всем экранам — отказ", sb.refuse(before("few", only=["patients"]), repo, **shot), "экраны")

        write({"scripts/grid_seed.py": "другой засев\n"})
        said("засев в ветке другой — отказ с файлом и выходом", sb.refuse(wave, repo, **shot),
             "grid_seed.py", "переснять")
        git("checkout", "-q", "--", "scripts/grid_seed.py")
        own = tmp / "stand.py"
        own.write_text("1", encoding="utf-8")
        sb.write(tmp / "mid", sb.passport(repo, (own,), **shot))
        own.write_text("2", encoding="utf-8")
        said("свой стенд сессии сменился — отказ", sb.refuse(tmp / "mid", repo, (own,), **shot), "stand.py")
        old = time.time() - 3600
        os.utime(repo / "bot/app/static/js/bundle.js", (old, old))
        said("клиент не пересобран после правки — отказ: «после» было бы прежним",
             sb.refuse(wave, repo, **shot), "«после»", "npm run build")
        write(bundle)
        sb.forget(wave)
        said("папка без паспорта — отказ", sb.refuse(wave, repo, **shot), "нет паспорта")
        lost = sb.read(cloud)
        sb.write(cloud, {**lost, "commit": "0" * 40})
        said("коммита «до» в репозитории нет — отказ", sb.refuse(cloud, repo, **shot), "00000000")
        _look_sweep_checks(res, sb, repo, tmp)


def _look_sweep_checks(res: Result, sb, repo: pathlib.Path, tmp: pathlib.Path) -> None:
    """`look_sweep --against <папка>`: условия — из «до», отказ — до съёмки и до сравнения."""
    import types
    if "websocket" not in sys.modules:
        sys.modules["websocket"] = types.ModuleType("websocket")
    ls = importlib.import_module("look_sweep")
    shot, shots = [], tmp / "shots"
    saved = {n: getattr(ls, n) for n in ("ROOT", "audit", "_shoot", "compare")}

    def call(*argv: str) -> tuple:
        was, sys.argv = sys.argv, ["look_sweep", "--out", str(shots), *argv]
        shot.clear()
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                return ls.main(), out.getvalue()
        finally:
            sys.argv = was

    def fake(rows, out, styles, menu, font, grid, at, clock, port):
        shot.append((grid, styles, menu, at.strftime("%Y-%m-%d %H:%M"), clock is not None, sb.read(out)))

    try:
        ls.ROOT, ls.audit, ls._shoot = repo, lambda: [{"path": "/admin", "screen": "day"}], fake
        code, out = call("--tag", "before", "--grid", "8,15", "--styles", "clar,sticla", "--menu", "soft",
                         "--clock", "2026-12-01 09:15")
        ls.compare = lambda *a: 0
        base = shots / "before"
        res.check("«до»: паспорт у каждой сетки", (code, [f.name for f in sb.folders(base)]), (0, ["g15", "g8"]))
        want = (["clar", "sticla"], "soft", "2026-12-01 09:15", True, None)
        code, out = call("--tag", "after", "--against", str(base))
        res.check("«после» без условий берёт их у «до»: сетки, стили, меню, часы с датой", (code, sorted(shot)),
                  (0, [(8, *want), (15, *want)]))
        code, out = call("--tag", "after2", "--against", str(base), "--clock", "10:00")
        res.check("своё условие спорит с «до» — отказ до съёмки", (code, shot), (ls.REFUSED, []))
        res.ok("…словами: часы «до» и свои", "2026-12-01 09:15" in out and "10:00" in out, out)
        for tag in ("before", "before/g8"):
            with contextlib.redirect_stderr(io.StringIO()) as err:
                try:
                    call("--tag", tag, "--against", str(base))
                except SystemExit as e:
                    res.check(f"«после» в папку «до» ({tag}) — отказ до съёмки", (e.code, shot), (2, []))
            res.ok("…словами", "затёрла бы" in err.getvalue(), err.getvalue())
        for name in ("after/g8/clar/old.png", "after/g8/calm/old.png", "before/g15/clar/day.png"):
            (shots / name).parent.mkdir(parents=True, exist_ok=True)
            (shots / name).write_bytes(b"")
        call("--tag", "after", "--against", str(base))
        res.check("кадр прошлой съёмки в снимаемом стиле убран", (shots / "after/g8/clar/old.png").exists(), False)
        (shots / "after/g8/clar/day.png").write_bytes(b"")
        res.check("кадры стиля, которого нет в паспорте, не сверяются",
                  [p.relative_to(shots).as_posix() for p in ls.frames(shots / "after")], ["after/g8/clar/day.png"])
        sb.forget(base / "g15")
        code, out = call("--tag", "after4", "--against", str(base))
        res.check("у «до» сетка недоснята — отказ, а не сверка одной второй", (code, shot), (ls.REFUSED, []))
        res.ok("…названа сетка", "g15" in out, out)
        sb.write(base / "g15", {**sb.read(base / "g8"), "shot": {**sb.read(base / "g8")["shot"], "grid": 15}})
        code, out = call("--tag", "after3", "--against", str(tmp / "nothing"))
        res.check("папки «до» нет — отказ до съёмки", (code, shot), (ls.REFUSED, []))

        def broken(*a):
            raise SystemExit("Edge не поднял страницу")

        ls._shoot = broken
        try:
            call("--tag", "after", "--against", str(base))
        except SystemExit:
            pass
        res.check("съёмка оборвалась — паспорта у папки больше нет", sb.read(shots / "after" / "g15"), None)
        ls.compare = saved["compare"]
        (shots / "after/g15/clar").mkdir(parents=True, exist_ok=True)
        (shots / "after/g15/clar/day.png").write_bytes(b"")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            res.check("сетка «после» недоснята — отказ, хоть вторая и готова",
                      ls.compare("before", "after", root=shots), ls.REFUSED)
        res.ok("…названа", "g15: съёмка не закончена" in out.getvalue(), out.getvalue())
        (shots / "after" / "g8").mkdir(parents=True, exist_ok=True)
        with contextlib.redirect_stdout(io.StringIO()):
            res.check("--compare с недоснятой папкой — отказ", ls.compare("after", "before", root=shots), ls.REFUSED)
            (shots / "after" / "g8" / sb.NAME).unlink(missing_ok=True)
            res.check("--compare недоснятой «после» — отказ", ls.compare("before", "after", root=shots), ls.REFUSED)
    finally:
        for n, v in saved.items():
            setattr(ls, n, v)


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
