"""Части прогона и мутации облака: деление по кругу и ключи — те же, что у `tests/run_tests.py` движка."""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]


def part(items: list, k: int, n: int) -> list:
    """Часть `k` из `n` (с единицы), по кругу: объединение частей — всё, новое попадает в часть само."""
    if not 1 <= k <= n:
        raise ValueError(f"часть {k}/{n}: нужно 1 <= k <= n")
    return [s for i, s in enumerate(items) if i % n == k - 1]


def parse(argv: list) -> tuple[dict, list]:
    """`[-j N] [--part k/N] [--report путь] [--keys K,…] [--list]` и остаток аргументов."""
    opts = {"jobs": 1, "part": None, "report": None, "keys": None, "list": False}
    rest, i = [], 0
    while i < len(argv):
        a, v = argv[i], argv[i + 1] if i + 1 < len(argv) else None
        if a.startswith("-j") and a[2:].isdigit():
            a, v, i = "-j", a[2:], i - 1
        if a in ("-j", "--part", "--report", "--keys"):
            if v is None:
                raise ValueError(f"{a}: нужно значение")
            if a == "-j":
                if not v.isdigit() or int(v) < 1:
                    raise ValueError(f"-j {v!r}: нужно целое число от 1")
                opts["jobs"] = int(v)
            elif a == "--part":
                k, _, n = v.partition("/")
                if not (k.isdigit() and n.isdigit()):
                    raise ValueError(f"--part {v!r}: нужно k/N. Пример: --part 2/3")
                part([], int(k), int(n))        # 0/3, 4/3 — отказ до работы
                opts["part"] = (int(k), int(n))
            elif a == "--keys":
                opts["keys"] = [x for x in v.split(",") if x]
            else:
                opts["report"] = v
            i += 2
            continue
        if a == "--list":
            opts["list"] = True
        elif a.startswith("-"):
            raise ValueError(f"не знаю аргумента {a!r}: {parse.__doc__}")
        else:
            rest.append(a)
        i += 1
    if opts["jobs"] > 1 and opts["part"]:
        raise ValueError("-j и --part вместе не бывают: одна часть — один процесс")
    return opts, rest


def together(command: str, jobs: int, argv: list) -> int:
    """Части разом: их гонит и сводит `scripts/dev.py` (`cloud`, `cloud-mutate`), второй сводки нет."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import dev
    return dev.COMMANDS[command](["-j", str(jobs), *argv], python=pathlib.Path(sys.executable))


def select(suites: list, argv: list) -> tuple[list, dict]:
    """Наборы по аргументам: фильтр (кусок имени) — до деления, иначе часть осталась бы пустой."""
    opts, rest = parse(argv)
    if len(rest) > 1 or opts["keys"] is not None:
        raise ValueError(f"не понимаю {argv}: фильтр один, --keys — у мутации")
    opts["only"] = rest[0].lower() if rest else ""
    chosen = [s for s in suites if opts["only"] in s[0].lower()]
    return part(chosen, *opts["part"]) if opts["part"] else chosen, opts


def main(suites: list, run, argv: list) -> int:
    """Запуск прогона: без ключей — все наборы подряд, одним процессом."""
    try:
        chosen, opts = select(suites, argv)
    except ValueError as e:
        print(e)
        return 2
    if opts["list"]:
        print(json.dumps([name for name, _ in chosen], ensure_ascii=False))
        return 0
    if not chosen:
        print(f"Нет наборов: фильтр {opts['only']!r}, часть {opts['part']}")
        return 2
    if opts["jobs"] > 1:
        return together("cloud", opts["jobs"], [opts["only"]] if opts["only"] else [])
    if opts["part"]:
        print(f"Часть {opts['part'][0]}/{opts['part'][1]}: {len(chosen)} наборов из {len(suites)}")
    return run(chosen, report=opts["report"])
