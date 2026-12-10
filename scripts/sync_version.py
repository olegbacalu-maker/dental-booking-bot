# -*- coding: utf-8 -*-
"""Один источник версии на всю программу — `bot/app/version.py`.

    python scripts\\sync_version.py           # привести всех потребителей к нему
    python scripts\\sync_version.py --check   # только проверить, ничего не писать

Потребители — программа (по номеру решает, обновляться ли), `frontend/package.json` и ресурс свойств exe
(`--version-file` PyInstaller); разойдутся — exe работает, а в свойствах стоит не то.
Ресурс генерируется здесь, а не лежит правленым файлом: тот был бы вторым источником правды.
`--check` ничего не пишет: красное значит «номера разошлись», а не «сборка сломана».
"""
import argparse
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
VERSION = ROOT / "bot" / "app" / "version.py"
ENGINE = ROOT / "bot" / "app" / "engine.py"
PACKAGE = ROOT / "frontend" / "package.json"
VERSION_FILE = ROOT / "build" / "version_info.txt"
INSTALLER = ROOT / "installer" / "DentPilot.iss"

# Издатель — поставщик, тот же, что `AppPublisher` установщика (сверяет `check()`); окно UAC и SmartScreen
# берут его только из подписи: «неизвестный издатель» уходит сертификатом, не этой строкой
COMPANY = "A.I. Oleg Bacalu"
PRODUCT = "DentPilot"
DESCRIPTION = "DentPilot — registrul clinicii stomatologice"
COPYRIGHT = f"© {COMPANY}"


def app_version() -> str:
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"',
                  VERSION.read_text(encoding="utf-8"))
    if not m:
        raise SystemExit("в bot/app/version.py нет APP_VERSION")
    v = m.group(1)
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        raise SystemExit(f"APP_VERSION = {v!r} — нужны ровно три числа")
    return v


def version_info(version: str) -> str:
    """Ресурс VERSIONINFO для PyInstaller; четвёртое число — ноль: номер сборки нигде не хранится."""
    a, b, c = version.split(".")
    quad = f"({a}, {b}, {c}, 0)"
    return f'''# Сгенерировано scripts/sync_version.py из bot/app/version.py. Не править руками.
VSVersionInfo(
  ffi=FixedFileInfo(filevers={quad}, prodvers={quad}, mask=0x3f, flags=0x0,
                    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([
      StringTable(
        "040904B0",
        [StringStruct("CompanyName", "{COMPANY}"),
         StringStruct("FileDescription", "{DESCRIPTION}"),
         StringStruct("FileVersion", "{version}"),
         StringStruct("InternalName", "DentPilot"),
         StringStruct("OriginalFilename", "DentPilot.exe"),
         StringStruct("ProductName", "{PRODUCT}"),
         StringStruct("ProductVersion", "{version}"),
         StringStruct("LegalCopyright", "{COPYRIGHT}")])]),
    VarFileInfo([VarStruct("Translation", [1033, 1200])])
  ]
)
'''


def package_version() -> str:
    return json.loads(PACKAGE.read_text(encoding="utf-8")).get("version", "")


def installer_publisher() -> str:
    """`#define AppPublisher "…"` из установщика — имя в «Установленных
    приложениях». Файл с BOM, поэтому utf-8-sig."""
    m = re.search(r'^#define\s+AppPublisher\s+"([^"]*)"',
                  INSTALLER.read_text(encoding="utf-8-sig"), flags=re.M)
    return m.group(1) if m else ""


def _resource_body(text: str) -> list[str]:
    """Ресурс без строк-комментариев: сравнивается то, что уедет в свойства exe,
    а не заголовок, в котором назван исходник."""
    return [l for l in text.splitlines() if not l.startswith("#")]


def check() -> list[str]:
    """Расхождения словами. Пустой список — всё сходится."""
    v = app_version()
    bad = []
    if package_version() != v:
        bad.append(f"frontend/package.json: {package_version()!r}, а в version.py {v!r}")
    # `eng.APP_VERSION` — импорт из version.py. Своя строка в engine.py дала бы
    # второй источник: /health сказал бы одно, текстовые читатели — другое.
    if re.search(r"^\s*APP_VERSION\s*=", ENGINE.read_text(encoding="utf-8"), flags=re.M):
        bad.append("bot/app/engine.py: своя строка APP_VERSION, источник — version.py")
    # Издатель в двух местах — установщик и свойства exe. Разъедутся — в списке
    # программ одно имя, в свойствах файла другое, и заметно это только
    # человеку, открывшему оба окна; отсюда сверка здесь, рядом с версией.
    if installer_publisher() != COMPANY:
        bad.append(f"installer/DentPilot.iss: издатель {installer_publisher()!r}, "
                   f"а в свойствах exe {COMPANY!r}")
    # нет ресурса — не расхождение: `build\` в .gitignore, его пишет сборка; иначе CI краснел бы всегда
    if (VERSION_FILE.exists()
            and _resource_body(VERSION_FILE.read_text(encoding="utf-8"))
            != _resource_body(version_info(v))):
        bad.append(f"{VERSION_FILE.relative_to(ROOT)} описывает не {v}")
    return bad


def write() -> str:
    v = app_version()
    pkg = json.loads(PACKAGE.read_text(encoding="utf-8"))
    if pkg.get("version") != v:
        # одно поле текстом, а не json.dumps: порядок ключей и отступы читают человек и npm
        raw = PACKAGE.read_text(encoding="utf-8")
        raw = re.sub(r'("version"\s*:\s*")[^"]+(")', rf'\g<1>{v}\g<2>', raw, count=1)
        PACKAGE.write_text(raw, encoding="utf-8")
    VERSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    VERSION_FILE.write_text(version_info(v), encoding="utf-8")
    return v


def main() -> int:
    # вывод переключается только из консоли: импортёры (`dev check`, прогон) подменяют stdout на StringIO,
    # и импорт падал бы AttributeError
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true",
                    help="только проверить; красное = номера разошлись")
    args = ap.parse_args()
    if args.check:
        bad = check()
        for b in bad:
            print(f"  [!!]  {b}")
        if not bad:
            print(f"  [ок]  версия всюду одна: {app_version()}")
        return 1 if bad else 0
    v = write()
    print(f"  [ок]  версия разослана из version.py: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
