# -*- coding: utf-8 -*-
"""Чужое, что едет клинике: опись `static/licenses/index.json` и тексты лицензий рядом; `--help` — ключи."""
from __future__ import annotations

import argparse
import ast
import base64
import ctypes
import hashlib
import html
import importlib.metadata as metadata
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
VENV_PY = ROOT / ".venv-desktop" / "Scripts" / "python.exe"
SITE = ROOT / ".venv-desktop" / "Lib" / "site-packages"
MODULES = ROOT / "frontend" / "node_modules"
OUT = ROOT / "bot" / "app" / "static" / "licenses"
WORK = ROOT / "build" / "licenses"
BUNDLE = ROOT / "build" / "bundle-parts.json"
TARGET = "x86_64-pc-windows-msvc"
RAW = "https://raw.githubusercontent.com"
SEP = "=" * 78

GROUPS = {"ui": "Interfața programului", "engine": "Motorul programului",
          "window": "Fereastra programului", "setup": "Programul de instalare"}

# Лицензия → слова из самих условий: упоминание лицензии по имени текстом не считается. Порядок — предпочтение там, где автор даёт выбор («MIT OR Apache»).
ALLOWED = {
    "MIT": "permission is hereby granted, free of charge",
    "MIT-0": "permission is hereby granted, free of charge",
    "ISC": "permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted, provided that",
    "0BSD": "zero clause bsd",
    "BSD-2-Clause": "redistribution and use in source and binary forms",
    "BSD-3-Clause": "redistribution and use in source and binary forms",
    "Zlib": "this software is provided 'as-is'",
    "MIT-CMU": "permission to use, copy, modify and distribute this software",
    "Apache-2.0": "terms and conditions for use, reproduction, and distribution",
    "PSF-2.0": "psf is making python available to licensee",
    "Unicode-3.0": "unicode license v3",
    "OFL-1.1": "sil open font license version 1.1 - 26 february 2007",
    "Unlicense": "this is free and unencumbered software",
    "CC0-1.0": "statement of purpose",
    "Public-Domain": "public domain",
}
# Условия, которым мало приложенного текста: такую часть пускает только строка в REVIEWED.
STRICT = re.compile(r"(?<!previously distributed under the gnu )general public licen[sc]e|mozilla public licen|"
                    r"common public licen|eclipse public|european union public|server side public|"
                    r"(?<!commercial or )non-?commercial|\bcc-by-n|business source licen")
REVIEWED = {
    "option-ext": ("MPL-2.0", "исходник не меняли, адрес его стоит в списке"),
    "validate-pyproject": ("MPL-2.0 AND BSD-3-Clause", "исходник не меняли, адрес его стоит в списке"),
    "PyInstaller": ("GPL-2.0-or-later WITH Bootloader-exception", "загрузчик разрешено вкладывать в любую программу"),
    "Microsoft Visual C++ Runtime": ("Microsoft Distributable Code", "распространять можно, условия — в договоре"),
    "Microsoft Edge WebView2 Setup": ("Microsoft Software License", "вкладывать в установщик можно, файл не изменён"),
    "Microsoft WebView2 SDK": ("BSD-3-Clause", "LGPL названа в разрешении отлаживать такие библиотеки, самих их нет"),
    "Inno Setup": ("Inno Setup License", "продажа разрешена"),
    "RemObjects Pascal Script": ("Pascal Script License", "просит строку с адресом в «О программе»: это наш список"),
    "LZMA SDK (SetupLdr)": ("LGPL OR CPL WITH linking exception", "вкладывать разрешено"),
    "Pillow": ("MIT-CMU", "FreeType и Raqm дают выбор, взята не GPL"),
    "liblzma": ("Public-Domain", "GPL только у скриптов и getopt, в сборке их нет"),
}
# Файлы в static и installer, у которых нет своего пакета: чьи они и где взять текст.
INTER = "4.1"
FILES = {
    "static/fonts/inter-cyrillic-ext.woff2": "Inter",
    "static/fonts/inter-cyrillic.woff2": "Inter",
    "static/fonts/inter-latin-ext.woff2": "Inter",
    "static/fonts/inter-latin.woff2": "Inter",
    "installer/MicrosoftEdgeWebView2Setup.exe": "Microsoft Edge WebView2 Setup",
}
# Рисунки, перенесённые в core/icons._I: версия набора и коммит, с которого они взяты.
DRAWN = {"Phosphor Icons": ("2.1.1", "2b75f3ad12b4"), "Lucide (bifa)": ("1.94.0", "")}
# Своё: noise.png рисует scripts/make_noise.py, остальное кладёт сборка клиента.
OWN_FILES = {"static/img/noise.png", "static/js/bundle.js", "static/js/bundle.js.map", "static/js/three.js",
             "static/js/three-core.js", "static/js/teeth.js"}

LICENSE_FILE = re.compile(r"(un)?licen[sc]e|copying|notice|copyright", re.I)
PY_DLLS = re.compile(r"python3\d*|libcrypto-3|libssl-3|libffi-8|sqlite3|vcruntime140(_1)?", re.I)


class Fail(Exception):
    """Опись собрать нельзя; текст — человеку."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def flat(text: str) -> str:
    return re.sub(r"[\s>*#]+", " ", text.replace("’", "'").replace("``", "'").replace("''", "'")).lower()


# ---------- что сверяется без сети и без установленных пакетов ----------

def locks(root: pathlib.Path) -> dict[str, dict[str, str]]:
    """Отпечатки списков версий по группам: сменился список — тексты пора собирать заново."""
    npm = json.loads((root / "frontend/package-lock.json").read_text(encoding="utf-8"))["packages"]
    ui = [f"{path.rpartition('node_modules/')[2]} {p['version']}" for path, p in npm.items() if path and not p.get("dev")]
    cargo = re.findall(r'^name = "(.+)"\r?\nversion = "(.+)"', (root / "shell/Cargo.lock").read_text(encoding="utf-8"), re.M)
    digest = {"ui": ui, "engine": [f"{n} {v}" for n, v in python_lock(root).items()],
              "window": [f"{n} {v}" for n, v in cargo]}
    return {g: {"lock": sha("\n".join(sorted(rows)).encode())} for g, rows in digest.items()}


def python_lock(root: pathlib.Path) -> dict[str, str]:
    """`имя: версия` из lock движка — только то, что ставится на Windows."""
    out = {}
    for line in (root / "bot/requirements-desktop.lock").read_text(encoding="utf-8").splitlines():
        m = re.match(r"([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==([^\s;\\]+)\s*(?:;([^\\]*))?", line)
        if m and not re.search(r"(sys_platform|platform_system) (!= 'win|== '(?!win))", (m.group(3) or "").lower()):
            out[norm(m.group(1))] = m.group(2)
    return out


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def foreign_files(app: pathlib.Path, installer: pathlib.Path) -> dict[str, pathlib.Path]:
    """Файлы, которые едут клинике как есть: шрифты, картинки, скрипты и чужие программы."""
    found = [(f"static/{p.relative_to(app / 'static').as_posix()}", p) for d in ("fonts", "img", "js")
             for p in sorted((app / "static" / d).rglob("*")) if p.is_file()]
    found += [(f"installer/{p.name}", p) for p in sorted(installer.glob("*")) if p.suffix in (".exe", ".dll", ".msi")]
    return {name: p for name, p in found if name not in OWN_FILES}


def problems(index: dict, texts: dict[str, str], root: pathlib.Path, app: pathlib.Path,
             installer: pathlib.Path) -> list[str]:
    """Чем опись расходится с репозиторием: новая часть без текста, другая версия, недозволенная лицензия."""
    bad = []
    groups = index.get("groups") or {}
    parts = {g: {p["name"]: p for p in groups.get(g, {}).get("parts", [])} for g in GROUPS}
    for g, name in GROUPS.items():
        if not parts[g]:
            bad.append(f"{name}: в описи ни одной части")
            continue
        body = sections(texts.get(g, ""))
        for p in groups[g]["parts"]:
            text = body[p["text"]] if 0 <= p["text"] < len(body) else ""
            bad += judge(p["name"], p["license"], text)
    for g, want in locks(root).items():
        if groups.get(g, {}).get("inputs", {}).get("lock") != want["lock"]:
            bad.append(f"{GROUPS[g]}: список версий сменился, тексты прежние")
    for name, version in python_lock(root).items():
        got = {norm(n): p["version"] for n, p in parts["engine"].items()}.get(name)
        if got != version:
            bad.append(f"{name} {version}: в описи {got or 'нет'}")
    known = {f: v for g in ("ui", "setup") for f, v in groups.get(g, {}).get("inputs", {}).items()}
    for rel, path in foreign_files(app, installer).items():
        if rel not in FILES:
            bad.append(f"{rel}: чужой файл без лицензии — чей он, говорит FILES в scripts/licenses.py")
        elif known.get(rel) != sha(path.read_bytes()):
            bad.append(f"{rel}: файл сменился, версия и текст прежние")
    return bad


def stale(index: dict) -> list[str]:
    """Строки REVIEWED и FILES, которым больше нечего разрешать."""
    names = {p["name"] for g in index["groups"].values() for p in g["parts"]}
    return [f"{n}: исключение протухло" for n in sorted({*REVIEWED, *FILES.values()} - names)]


def sections(text: str) -> list[str]:
    """Тексты файла группы по порядку: номер в описи — место в этом списке."""
    return [s.strip("\n") for s in text.split(f"\n{SEP}\n")[2::2]]


def judge(name: str, spdx: str, text: str) -> list[str]:
    """Годится ли часть: текст есть, он той самой лицензии, а строгие условия кто-то прочёл."""
    if len(text) < 60:
        return [f"{name}: нет текста лицензии"]
    if REVIEWED.get(name, ("",))[0] == spdx:
        return []
    bad = [f"{name}: лицензия {one} не в списке разрешённых" for one in spdx.split(" AND ") if one not in ALLOWED]
    if bad:
        return bad
    bad = [f"{name}: текст не похож на {one}" for one in spdx.split(" AND ") if ALLOWED[one] not in flat(text)]
    strict = STRICT.search(flat(text))
    if strict:
        bad.append(f"{name}: в тексте «{strict.group(0)}» — прочесть условия и занести в REVIEWED")
    return bad


# ---------- выбор лицензии и текстов ----------

def options(spdx: str) -> list[list[str]]:
    """Выражение лицензии → варианты на выбор, каждый — список того, что действует вместе."""
    tokens = re.findall(r"[()]|[^\s()/]+|/", spdx)

    def either() -> list[list[str]]:
        out = both()
        while tokens and tokens[0].upper() in ("OR", "/"):
            tokens.pop(0)
            out = out + both()
        return out

    def both() -> list[list[str]]:
        out = atom()
        while tokens and tokens[0].upper() == "AND":
            tokens.pop(0)
            out = [a + b for a in out for b in atom()]
        return out

    def atom() -> list[list[str]]:
        head = tokens.pop(0)
        if head == "(":
            inner = either()
            tokens.pop(0)
            return inner
        if tokens[:1] == ["WITH"]:
            head = f"{head} WITH {tokens[1]}"
            del tokens[:2]
        return [[head]]

    return either()


def choose(name: str, spdx: str, texts: dict[str, str]) -> tuple[str, str]:
    """Взять самую простую из предложенных лицензий, у которой есть текст, и сам текст."""
    order = list(ALLOWED)
    ranked = sorted(options(spdx), key=lambda ids: max(order.index(i) if i in order else 99 for i in ids))
    for ids in ranked:
        hits = {f: t for f, t in texts.items() if any(i not in ALLOWED or ALLOWED[i] in flat(t) for i in ids)}
        if hits and all(i not in ALLOWED or any(ALLOWED[i] in flat(t) for t in hits.values()) for i in ids):
            # имя автора бывает в отдельном коротком файле рядом с полным текстом лицензии
            notes = {f: t for f, t in texts.items() if re.search(r"notice|copyright", f, re.I)
                     or (re.search(r"copyright (\(c\)|©|\d)", flat(t)) and not any(s in flat(t) for s in ALLOWED.values()))}
            return " AND ".join(dict.fromkeys(ids)), glue({**hits, **notes})
    raise Fail(f"{name} ({spdx}): в пакете нет текста лицензии, файлы: {', '.join(texts) or 'ни одного'}")


def glue(texts: dict[str, str]) -> str:
    """Несколько файлов одной части — подряд, повторы один раз."""
    once = {clean(t): pathlib.PurePath(f).name for f, t in reversed(texts.items())}
    rows = [(f, t) for t, f in reversed(once.items())]
    return rows[0][1] if len(rows) == 1 else "\n\n".join(f"--- {f} ---\n\n{t}" for f, t in rows)


def clean(text: str) -> str:
    """Текст как у автора; срезаны только пустые строки по краям."""
    return text.strip("\n")


def part(name: str, version: str, spdx: str, url: str, text: str) -> dict:
    return {"name": name, "version": version, "license": spdx, "url": url, "body": clean(text)}


# ---------- откуда берутся тексты ----------

def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "license-texts"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()
    except OSError as e:
        raise Fail(f"не скачалось {url}: {e}") from e


def raw(path: str) -> str:
    return fetch(f"{RAW}/{path}").decode("utf-8").replace("\r\n", "\n")


def read(path: pathlib.Path) -> str:
    data = path.read_bytes().replace(b"\r\n", b"\n")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def file_version(path: pathlib.Path) -> str:
    """Версия файла Windows из его свойств."""
    api = ctypes.windll.version
    size = api.GetFileVersionInfoSizeW(str(path), None)
    buf = ctypes.create_string_buffer(size)
    ptr, length = ctypes.c_void_p(), ctypes.c_uint()
    if not (size and api.GetFileVersionInfoW(str(path), 0, size, buf)
            and api.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length))):
        raise Fail(f"{path}: нет версии файла")
    v = (ctypes.c_uint32 * 4).from_address(ptr.value)
    return f"{v[2] >> 16}.{v[2] & 0xffff}.{v[3] >> 16}.{v[3] & 0xffff}"


def npm_part(name: str, version: str) -> dict:
    base = MODULES / name
    pkg = json.loads(read(base / "package.json"))
    if pkg["version"] != version:
        raise Fail(f"{name}: в бандле {version}, в node_modules {pkg['version']} — npm ci и npm run build")
    texts = {p.name: read(p) for p in sorted(base.iterdir()) if p.is_file() and LICENSE_FILE.match(p.name)}
    return part(name, version, *with_url(choose(name, pkg["license"], texts),
                                         f"https://www.npmjs.com/package/{name}/v/{version}"))


def with_url(chosen: tuple[str, str], url: str) -> tuple[str, str, str]:
    return chosen[0], url, chosen[1]


# Пакеты, которые называют лицензию словами, а не кодом.
PY_SPDX = {"aiosqlite": "MIT", "colorama": "BSD-3-Clause", "h11": "MIT", "pycryptodomex": "BSD-2-Clause AND Public-Domain",
           "qrcode": "BSD-3-Clause", "tzdata": "Apache-2.0", "backports-tarfile": "MIT", "jaraco-text": "MIT",
           "pyinstaller": "GPL-2.0-or-later WITH Bootloader-exception", "pyzipper": "MIT AND PSF-2.0",
           "sqlcipher3": "Zlib"}  # в описании пакета MIT, но приложенный текст — zlib
PY_NAMES = {"pyinstaller": "PyInstaller", "pillow": "Pillow"}


def python_part(dist: metadata.Distribution) -> dict:
    key = norm(dist.name)
    spdx = PY_SPDX.get(key) or dist.metadata.get("License-Expression")
    if not spdx:
        raise Fail(f"{dist.name} {dist.version}: пакет не называет лицензию кодом — прочесть и занести в PY_SPDX")
    texts = {}
    for f in dist.files or []:
        # у setuptools внутри чужие пакеты со своими текстами: они в описи отдельно
        if LICENSE_FILE.match(f.name) and not f.parts[0] == "setuptools":
            texts[str(f)] = read(pathlib.Path(dist.locate_file(f)))
    if not texts:
        raise Fail(f"{dist.name} {dist.version}: в пакете нет текста лицензии")
    name = PY_NAMES.get(key, dist.name)
    url = f"https://pypi.org/project/{dist.name}/{dist.version}/"
    if " AND " in spdx or " WITH " in spdx:
        return part(name, dist.version, spdx, url, glue(texts))
    return part(name, dist.version, *with_url(choose(name, spdx, texts), url))


def cargo_env(home: pathlib.Path | None = None) -> tuple[dict[str, str], pathlib.Path]:
    """Окружение Rust: приложение, из которого запущена сборка, переменных пользователя не видит."""
    env, disk = dict(os.environ), pathlib.Path("D:/Rust")
    if disk.is_dir():
        env.setdefault("CARGO_HOME", str(disk / "cargo"))
        env.setdefault("RUSTUP_HOME", str(disk / "rustup"))
    base = pathlib.Path(env.get("CARGO_HOME") or pathlib.Path.home() / ".cargo")
    if home:
        env["CARGO_HOME"] = str(home)
    return env, base / "bin"


def rust(tool: str, *args: str, home: pathlib.Path | None = None) -> str:
    env, bin_dir = cargo_env(home)
    exe = shutil.which(tool, path=str(bin_dir)) or shutil.which(tool)
    if not exe:
        raise Fail(f"нет {tool} — docs/dentpilot-2/tauri.md")
    WORK.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([exe, *args], cwd=WORK, env=env, capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise Fail(f"{tool} {args[0]}: {r.stderr.strip()[-800:]}")
    return r.stdout


def crates(manifest: pathlib.Path, home: pathlib.Path | None = None) -> list[dict]:
    """Крейты, которые попадают в саму программу Windows: без сборочных и без макросов."""
    tree = rust("cargo", "tree", "--locked", "--manifest-path", str(manifest), "-e", "normal,no-proc-macro",
                "--target", TARGET, "--prefix", "none", "-f", "{p}|{l}", home=home)
    rows = {line.replace(" (*)", "") for line in tree.splitlines() if line.strip()}
    env, _ = cargo_env(home)
    out = []
    for row in sorted(rows):
        m = re.fullmatch(r"(\S+) v(\S+)(?: \((.+)\))?\|(.*)", row)
        if not m:
            raise Fail(f"cargo tree: непонятная строка {row!r}")
        if m.group(3):
            continue
        name, version, spdx = m.group(1), m.group(2), m.group(4)
        base = next(pathlib.Path(env["CARGO_HOME"]).glob(f"registry/src/*/{name}-{version}"), None)
        if base is None:
            raise Fail(f"{name} {version}: исходника нет в кэше cargo")
        texts = {p.name: read(p) for p in sorted(base.iterdir()) if p.is_file() and LICENSE_FILE.match(p.name)}
        texts = texts or crate_remote(name, base)
        out.append(part(name, version, *with_url(choose(name, spdx, texts), f"https://crates.io/crates/{name}/{version}")))
    return out


def crate_remote(name: str, base: pathlib.Path) -> dict[str, str]:
    """Текст из репозитория автора на том самом коммите: в часть пакетов файл лицензии не положен."""
    repo = re.search(r'^repository = "https://github\.com/([^/"]+/[^/"]+?)(?:\.git)?/?"', read(base / "Cargo.toml"), re.M)
    vcs = base / ".cargo_vcs_info.json"
    if not repo or not vcs.is_file():
        raise Fail(f"{name}: нет ни файла лицензии, ни адреса исходника")
    commit = json.loads(read(vcs))["git"]["sha1"]
    out = {}
    for f in ("LICENSE", "LICENSE-MIT", "LICENSE.md", "LICENSE.txt", "COPYING"):
        try:
            out[f] = raw(f"{repo.group(1)}/{commit}/{f}")
        except Fail:
            continue
    return out


def rust_std(version: str, commit: str, where: str) -> dict:
    """Стандартная библиотека Rust: вшита в каждую программу на нём вместе со своими частями."""
    sysroot = pathlib.Path(rust("rustc", "--print", "sysroot").strip())
    doc = sysroot / "share" / "doc" / "rust"
    page = read(doc / "COPYRIGHT-library.html")
    linked = {m.group(1) for p in (sysroot / f"lib/rustlib/{TARGET}/lib").glob("lib*.rlib")
              if (m := re.match(r"lib(\w+)-[0-9a-f]+\.rlib", p.name))} - {"getopts", "test"}
    tree, _, deps = page.partition('<h2 id="out-of-tree-dependencies">')
    words = html.unescape(re.sub(r"<[^>]+>", "", tree.partition('<h2 id="in-tree-files">')[2]))
    texts = {"LICENSE-MIT": raw(f"rust-lang/rust/{commit}/LICENSE-MIT"),
             "COPYRIGHT": "\n".join(line.strip() for line in words.splitlines() if line.strip()),
             "Unicode-3.0": read(doc / "licenses" / "Unicode-3.0.txt")}
    for block in deps.split("<h3>")[1:]:
        title = re.match(r"\W*(\S+)-(\d[^<]*)</h3>", block)
        if not title or title.group(1).replace("-", "_") not in linked:
            continue
        for f, pre in re.findall(r"<code>([^<]+)</code></summary>\s*<pre>(.*?)</pre>", block, re.S):
            if "MIT" in f.upper():
                texts[f"{title.group(1)} {title.group(2)} {f}"] = html.unescape(pre)
    if len(texts) < 4:
        raise Fail("стандартная библиотека Rust: страница лицензий изменила вид")
    return part(f"Rust standard library ({where})", version, "MIT AND Unicode-3.0",
                f"https://github.com/rust-lang/rust/tree/{version}", glue(texts))


# ---------- группы ----------

def ui_inputs(old: dict) -> dict[str, str]:
    """Состав бандла говорит сборка клиента; без неё — прежний список с версиями из node_modules."""
    if BUNDLE.is_file():
        npm = json.loads(read(BUNDLE))
    else:
        names = [k[4:] for k in old if k.startswith("npm:")]
        npm = {n: json.loads(read(MODULES / n / "package.json"))["version"] for n in names}
    if not npm:
        raise Fail("нет build/bundle-parts.json — сначала npm run build в frontend")
    return {f"npm:{n}": v for n, v in npm.items()} | {n: " ".join(v).strip() for n, v in DRAWN.items()}


def ui_parts(inputs: dict[str, str]) -> list[dict]:
    out = [npm_part(k[4:], v) for k, v in inputs.items() if k.startswith("npm:")]
    out.append(part("Inter", INTER, "OFL-1.1", "https://rsms.me/inter/", raw(f"rsms/inter/v{INTER}/LICENSE.txt")))
    version, commit = DRAWN["Phosphor Icons"]
    out.append(part("Phosphor Icons", version, "MIT", "https://phosphoricons.com/",
                    raw(f"phosphor-icons/core/{commit}/LICENSE")) | {"commit": commit})
    version, _ = DRAWN["Lucide (bifa)"]
    out.append(part("Lucide (bifa)", version, "ISC AND MIT", "https://lucide.dev/",
                    raw(f"lucide-icons/lucide/{version}/LICENSE")))
    return out


def dists() -> dict[str, metadata.Distribution]:
    """Установленные пакеты по имени; вложенные в setuptools — под его именем: у них свои версии и лицензии."""
    out = {norm(d.name): d for d in metadata.distributions(path=[str(SITE)])}
    out |= {f"setuptools/{norm(d.name)}": d for d in metadata.distributions(path=[str(SITE / "setuptools" / "_vendor")])}
    return out


def dist_map() -> dict[str, str]:
    """Файл site-packages → имя пакета, который его поставил."""
    return {os.path.normcase(os.path.abspath(dist.locate_file(f))): key for key, dist in dists().items()
            for f in dist.files or [] if "/" in key or "_vendor" not in f.parts}


def built_dists(build: pathlib.Path) -> dict[str, str]:
    """Чьи файлы взял PyInstaller: `пакет: версия` по его же описи; непонятное происхождение — отказ."""
    owners, have, real = dist_map(), dists(), SITE.resolve()
    base = os.path.normcase(sys.base_prefix)
    found, lost = {"pyinstaller": have["pyinstaller"].version}, []
    rows = [r for toc in ("PYZ-00.toc", "COLLECT-00.toc", "PKG-00.toc")
            for r in toc_rows(ast.literal_eval(read(build / toc)))]
    # своё — дерево, из которого собирали: рядом с точкой входа
    own = os.path.normcase(str(next(pathlib.Path(src) for name, src, _ in rows if name == "desktop").parents[1]))
    for _, src, kind in rows:
        if not src or src == "-" or not os.path.isabs(src):
            continue
        path = os.path.normcase(os.path.abspath(src))
        for site in (str(SITE), str(real)):
            path = path.replace(os.path.normcase(site), os.path.normcase(str(SITE)), 1)
        if path.startswith(os.path.normcase(str(SITE)) + os.sep):
            key = owners.get(path) or owners.get(re.sub(r"__pycache__\\(.+)\.cpython-\d+\.pyc$", r"\1.py", path))
            if key is None:
                lost.append(src)
            else:
                found[key] = have[key].version
                if "_validate_pyproject" in path:
                    found["validate-pyproject"] = have[key].version
        elif path.startswith(base + os.sep):
            if path.endswith(".dll") and not PY_DLLS.fullmatch(pathlib.Path(path).stem):
                lost.append(src)
        elif not path.startswith(own + os.sep):
            lost.append(src)
    if lost:
        raise Fail("в сборке файлы, про которые неизвестно, чьи они:\n  " + "\n  ".join(sorted(set(lost))[:20]))
    return found


def toc_rows(node) -> list[tuple]:
    """Строки `(имя, файл, вид)` из описи PyInstaller, на какой бы глубине она их ни держала."""
    if isinstance(node, tuple) and len(node) == 3 and all(x is None or isinstance(x, str) for x in node):
        return [node]
    return [r for x in node for r in toc_rows(x)] if isinstance(node, (list, tuple)) else []


def engine_inputs(old: dict, build: pathlib.Path | None) -> dict[str, str]:
    """Пакеты движка — из описи сборки; без сборки прежний список и lock, версии всегда из окружения."""
    import sqlite3
    import ssl
    import zlib

    import sqlcipher3.dbapi2 as cipher
    from PIL import _avif

    if build:
        used = built_dists(build)
    else:
        have = {n: d.version for n, d in dists().items()}
        have["validate-pyproject"] = have.get("setuptools")
        names = {k[3:] for k in old if k.startswith("py:")} | set(python_lock(ROOT))
        used = {n: have[n] for n in names if have.get(n)}
    con = cipher.connect(":memory:")
    con.execute("PRAGMA key='x'")
    ask = {p: con.execute(f"PRAGMA {p}").fetchone()[0].split() for p in ("cipher_version", "cipher_provider_version")}
    codecs = dict(re.findall(r"(\w+) \[\w+\]:v?([\d.]+)", _avif.codec_versions()))
    if set(codecs) != {"dav1d", "aom"}:
        raise Fail(f"Pillow: другой набор кодеков AVIF — {_avif.codec_versions()}")
    core = (SITE / "pydantic_core").glob("*.pyd")
    commit = re.search(rb"/rustc/([0-9a-f]{40})", next(core).read_bytes())
    return {**{f"py:{n}": v for n, v in sorted(used.items())},
            "python": sys.version.split()[0], "openssl": ssl.OPENSSL_VERSION.split()[1], "sqlite": sqlite3.sqlite_version,
            "sqlcipher": ask["cipher_version"][0], "sqlcipher-openssl": ask["cipher_provider_version"][1],
            "sqlcipher-sqlite": cipher.sqlite_version, "zlib-ng": zlib.ZLIBNG_VERSION, **codecs,
            "vcruntime": file_version(pathlib.Path(sys.base_prefix) / "vcruntime140.dll"),
            "pydantic-core-rust": commit.group(1).decode() if commit else ""}


def engine_parts(v: dict[str, str]) -> list[dict]:
    """Пакеты Python, сам Python и то, что вкомпилировано в их библиотеки без своего текста."""
    have = dists()
    out = [python_part(have[k[3:]]) for k in v if k.startswith("py:") and k != "py:validate-pyproject"]
    if "py:validate-pyproject" in v:
        notice = SITE / "setuptools" / "config" / "_validate_pyproject" / "NOTICE"
        out.append(part("validate-pyproject", f"setuptools {v['py:setuptools']}", "MPL-2.0 AND BSD-3-Clause",
                        "https://github.com/abravalheri/validate-pyproject", read(notice)))
    py = v["python"]
    home = read(pathlib.Path(sys.base_prefix) / "LICENSE.txt")
    more = raw(f"python/cpython/v{py}/Doc/license.rst")
    more = more[more.index("Licenses and Acknowledgements for Incorporated Software"):]
    externals = raw(f"python/cpython/v{py}/PCbuild/get_externals.bat")
    xz = re.search(r"xz-([\d.]+)", externals).group(1)
    ms = re.search(r"Additional Conditions for this Windows binary build\s+-+\n(.+?)\n-{60,}", home, re.S).group(1)
    out.append(part("Python", py, "PSF-2.0", "https://www.python.org/", glue({"LICENSE.txt": home, "Doc/license.rst": more})))
    for ver, where in ((v["openssl"], "Python"), (v["sqlcipher-openssl"], "SQLCipher")):
        out.append(part(f"OpenSSL ({where})", ver, "Apache-2.0", "https://openssl-library.org/",
                        raw(f"openssl/openssl/openssl-{ver}/LICENSE.txt")))
    for ver, where in ((v["sqlite"], "Python"), (v["sqlcipher-sqlite"], "SQLCipher")):
        out.append(part(f"SQLite ({where})", ver, "Public-Domain", "https://sqlite.org/",
                        raw(f"sqlite/sqlite/version-{ver}/LICENSE.md")))
    hacl = raw(f"python/cpython/v{py}/Modules/_hacl/Hacl_Hash_SHA2.c")
    pillow = v["py:pillow"]
    compat = raw(f"python-pillow/Pillow/{pillow}/src/thirdparty/pythoncapi_compat.h")
    aom = {f: base64.b64decode(fetch(f"https://aomedia.googlesource.com/aom/+/refs/tags/v{v['aom']}/{f}?format=TEXT")).decode()
           for f in ("LICENSE", "PATENTS")}
    out += [
        part("SQLCipher", v["sqlcipher"], "BSD-3-Clause", "https://www.zetetic.net/sqlcipher/",
             raw(f"sqlcipher/sqlcipher/v{v['sqlcipher']}/LICENSE.md")),
        part("liblzma", xz, "Public-Domain", "https://tukaani.org/xz/", raw(f"tukaani-project/xz/v{xz}/COPYING")),
        part("zlib-ng", v["zlib-ng"], "Zlib", "https://github.com/zlib-ng/zlib-ng",
             raw(f"zlib-ng/zlib-ng/{v['zlib-ng']}/LICENSE.md")),
        part("HACL*", f"Python {py}", "MIT", "https://github.com/hacl-star/hacl-star",
             re.sub(r"(?m)^ ?\*(/| ?)", "", hacl[2:hacl.index("*/")])),
        part("Raqm", f"Pillow {pillow}", "MIT", "https://github.com/HOST-Oman/libraqm",
             raw(f"python-pillow/Pillow/{pillow}/src/thirdparty/raqm/COPYING")),
        part("pythoncapi-compat", f"Pillow {pillow}", "0BSD", "https://github.com/python/pythoncapi-compat",
             re.sub(r"(?m)^// ?", "", compat[:compat.index("#ifndef")])),
        part("libaom", v["aom"], "BSD-2-Clause", "https://aomedia.googlesource.com/aom/", glue(aom)),
        part("dav1d", v["dav1d"], "BSD-2-Clause", "https://www.videolan.org/projects/dav1d.html",
             raw(f"videolan/dav1d/{v['dav1d']}/COPYING")),
        part("Microsoft Visual C++ Runtime", v["vcruntime"], "Microsoft Distributable Code",
             "https://visualstudio.microsoft.com/license-terms/", ms),
    ]
    if "py:qrcode" in v:
        out.append(part("QRCode for JavaScript", f"qrcode {v['py:qrcode']}", "MIT",
                        "https://github.com/kazuhikoarase/qrcode-generator",
                        raw("kazuhikoarase/qrcode-generator/517b9e6c3882f3ad28e4f776bbf1e1495869dc4c/LICENSE")))
    if "py:cffi" in v:
        out.append(part("libffi (cffi)", f"cffi {v['py:cffi']}", "MIT", "https://sourceware.org/libffi/",
                        raw(f"python-cffi/cffi/v{v['py:cffi']}/src/c/libffi_x86_x64/LICENSE")))
    commit = v["pydantic-core-rust"]
    return out + pydantic_crates(v["py:pydantic-core"]) + [
        rust_std(raw(f"rust-lang/rust/{commit}/src/version").strip(), commit, "pydantic-core")]


def pydantic_crates(version: str) -> list[dict]:
    """Крейты, вшитые в `pydantic_core.pyd`: колесо их не называет, исходник с lock лежит на PyPI."""
    meta = json.loads(fetch(f"https://pypi.org/pypi/pydantic-core/{version}/json"))
    src = next(u for u in meta["urls"] if u["packagetype"] == "sdist")
    data = fetch(src["url"])
    if sha(data) != src["digests"]["sha256"]:
        raise Fail(f"{src['url']}: сумма не сошлась")
    box = WORK / "pydantic-core"
    shutil.rmtree(box, ignore_errors=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(box, filter="data")
    return crates(next(box.glob("*/Cargo.toml")), home=WORK / "cargo")


def window_inputs(old: dict) -> dict[str, str]:
    try:
        info = rust("rustc", "-vV")
    except Fail:
        if not old.get("rustc"):
            raise
        return {"rustc": old["rustc"]}
    return {"rustc": " ".join(re.search(rf"^{k}: (\S+)", info, re.M).group(1) for k in ("release", "commit-hash"))}


def window_parts(v: dict[str, str]) -> list[dict]:
    out = crates(ROOT / "shell" / "Cargo.toml")
    env, _ = cargo_env()
    link = next(p["version"] for p in out if p["name"] == "webview2-com-sys")
    src = next(pathlib.Path(env["CARGO_HOME"]).glob(f"registry/src/*/webview2-com-sys-{link}/src/bindings.rs"))
    sdk = "1.0." + re.search(r'w!\("\d+\.0\.(\d+\.\d+)"\)', read(src)).group(1)
    pkg = zipfile.ZipFile(io.BytesIO(fetch(
        f"https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/{sdk}/microsoft.web.webview2.{sdk}.nupkg")))
    out.append(part("Microsoft WebView2 SDK", sdk, "BSD-3-Clause",
                    f"https://www.nuget.org/packages/Microsoft.Web.WebView2/{sdk}",
                    glue({f: pkg.read(f).decode("utf-8-sig") for f in ("LICENSE.txt", "NOTICE.txt")})))
    return out + [rust_std(*v["rustc"].split(), "DentPilot.exe")]


def inno_version() -> str:
    """Версия Inno Setup — из записи об установке: в свойствах его ISCC.exe стоят нули."""
    import winreg

    key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1"
    for hive, view in ((winreg.HKEY_CURRENT_USER, 0), (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY)):
        try:
            with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as k:
                return winreg.QueryValueEx(k, "DisplayVersion")[0]
        except OSError:
            continue
    raise Fail("Inno Setup 6 стоит, но записи об установке нет")


def inno_dir() -> pathlib.Path | None:
    bases = [(os.environ.get("LOCALAPPDATA"), "Programs"), (os.environ.get("ProgramFiles(x86)"), ""),
             (os.environ.get("ProgramFiles"), "")]
    found = [pathlib.Path(b, sub, "Inno Setup 6") for b, sub in bases if b]
    return next((d for d in found if (d / "ISCC.exe").is_file()), None)


def setup_inputs(old: dict) -> dict[str, str]:
    if inno_dir():
        return {"inno": inno_version()}
    if not old.get("inno"):
        raise Fail("нет Inno Setup 6 — winget install --id JRSoftware.InnoSetup")
    return {"inno": old["inno"]}


BOOTSTRAPPER = """\
Microsoft Edge WebView2 Runtime, Evergreen Bootstrapper (MicrosoftEdgeWebView2Setup.exe).
Copyright (c) Microsoft Corporation. Toate drepturile rezervate.

Fișierul face parte din programul de instalare DentPilot exact așa cum îl publică Microsoft: nemodificat și cu
semnătura digitală Microsoft. Microsoft permite aplicațiilor să-l includă în propriul program de instalare:
https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution
"""


def setup_parts(v: dict[str, str]) -> list[dict]:
    """Мастер установки: он остаётся у клиники и как программа удаления."""
    tag = "is-" + v["inno"].replace(".", "_")
    src, inno = f"jrsoftware/issrc/{tag}", inno_dir()
    sdk = re.search(r'MY_VERSION_NUMBERS "([\d.]+)', raw(f"{src}/Components/Lzma2/7zVersion.h")).group(1)
    small = raw(f"{src}/Projects/Src/Compression.LZMA1SmallDecompressor/LzmaDecode/LzmaDecodeSize.c")
    boot = ROOT / "installer" / "MicrosoftEdgeWebView2Setup.exe"
    return [
        part("Inno Setup", v["inno"], "Inno Setup License", "https://jrsoftware.org/isinfo.php",
             read(inno / "license.txt") if inno else raw(f"{src}/license.txt")),
        part("RemObjects Pascal Script", f"Inno Setup {v['inno']}", "Pascal Script License",
             "https://github.com/remobjects/pascalscript", raw(f"{src}/Components/UniPs/LICENSE.md")),
        part("LZMA SDK", sdk, "Public-Domain", "https://www.7-zip.org/sdk.html", raw(f"{src}/Components/Lzma2/7zC.txt")),
        part("LZMA SDK (SetupLdr)", re.search(r"LZMA SDK ([\d.]+)", small).group(1),
             "LGPL OR CPL WITH linking exception", "https://www.7-zip.org/sdk.html", small[2:small.index("*/")]),
        part("Microsoft Edge WebView2 Setup", file_version(boot), "Microsoft Software License",
             "https://developer.microsoft.com/microsoft-edge/webview2/", BOOTSTRAPPER),
    ]


# ---------- запись ----------

def render(group: str, parts: list[dict]) -> tuple[str, list[dict]]:
    """Файл текстов группы и её строки описи: одинаковый текст пишется один раз на всех, у кого он такой."""
    parts = sorted(parts, key=lambda p: (p["name"].lower(), p["version"]))
    bodies: dict[str, list[dict]] = {}
    for p in parts:
        bodies.setdefault(p["body"], []).append(p)
    torn = [same[0]["name"] for body, same in bodies.items() if f"\n{SEP}\n" in f"\n{body}\n"]
    if torn:
        raise Fail(f"{torn[0]}: в тексте строка-разделитель, файл группы разрезался бы не там")
    out, order = [f"DentPilot — componente ale altor autori: {GROUPS[group]}\n"], list(bodies)
    for body, same in bodies.items():
        head = "\n".join(f"{p['name']} {p['version']} | {p['license']} | {p['url']}" for p in same)
        out.append(f"\n{SEP}\n{head}\n{SEP}\n\n{body}\n")
    rows = [{k: p[k] for k in ("name", "version", "license", "url", "commit") if k in p}
            | {"text": order.index(p["body"])} for p in parts]
    return "".join(out), rows


def load(folder: pathlib.Path = OUT) -> tuple[dict, dict[str, str]]:
    """Опись и тексты с диска; чего нет — пусто."""
    path = folder / "index.json"
    texts = {g: (folder / f"{g}-LICENSE.txt") for g in GROUPS}
    return (json.loads(read(path)) if path.is_file() else {"groups": {}},
            {g: read(p) if p.is_file() else "" for g, p in texts.items()})


def refresh(build: pathlib.Path | None, force: bool) -> list[str]:
    """Собрать группы, у которых сменились части; остальные остаются как есть, без сети. Имена собранных."""
    index, texts = load()
    files = {rel: sha(p.read_bytes()) for rel, p in foreign_files(ROOT / "bot" / "app", ROOT / "installer").items()}
    lock, done = locks(ROOT), []
    read_inputs = {"ui": ui_inputs, "engine": lambda old: engine_inputs(old, build),
                   "window": window_inputs, "setup": setup_inputs}
    make = {"ui": ui_parts, "engine": engine_parts, "window": window_parts, "setup": setup_parts}
    for g in GROUPS:
        old = index["groups"].get(g, {})
        mine = {rel: s for rel, s in files.items() if rel.startswith("installer/") == (g == "setup")}
        inputs = {**read_inputs[g](old.get("inputs", {})), **lock.get(g, {}), **(mine if g in ("ui", "setup") else {})}
        if not force and inputs == old.get("inputs") and texts[g]:
            continue
        text, rows = render(g, make[g](inputs))
        index["groups"][g] = {"title": GROUPS[g], "inputs": inputs, "parts": rows}
        texts[g] = text
        done.append(g)
        print(f"  {GROUPS[g]}: частей {len(rows)}, текстов {len(sections(text))}")
    bad = problems(index, texts, ROOT, ROOT / "bot" / "app", ROOT / "installer")
    if bad:
        raise Fail("опись не принята:\n  " + "\n  ".join(bad))
    if done:
        OUT.mkdir(parents=True, exist_ok=True)
        order = {"groups": {g: index["groups"][g] for g in GROUPS}}
        (OUT / "index.json").write_text(json.dumps(order, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        for g in done:
            (OUT / f"{g}-LICENSE.txt").write_text(texts[g], encoding="utf-8", newline="\n")
    return done


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="licenses", description="Тексты лицензий всего чужого, что едет клинике.")
    ap.add_argument("--build", type=pathlib.Path, help="папка работы PyInstaller: состав движка — из его описи")
    ap.add_argument("--into", type=pathlib.Path, help="положить готовое и сюда — в собранный движок")
    ap.add_argument("--force", action="store_true", help="собрать все группы заново, даже если версии те же")
    args = ap.parse_args(argv)
    if pathlib.Path(sys.prefix).resolve() != VENV_PY.parents[1].resolve():
        return subprocess.run([VENV_PY, "-X", "utf8", __file__, *argv]).returncode
    try:
        done = refresh(args.build and args.build.resolve(), args.force)
    except Fail as e:
        print(f"ЛИЦЕНЗИИ: {e}")
        return 1
    if args.into:
        shutil.rmtree(args.into, ignore_errors=True)
        shutil.copytree(OUT, args.into)
    total = sum(len(g["parts"]) for g in load()[0]["groups"].values())
    print(f"Лицензии: частей {total}, " + (f"обновлено: {', '.join(done)} — закоммитить" if done else "всё как было"))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main(sys.argv[1:]))
