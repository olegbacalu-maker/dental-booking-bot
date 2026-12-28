"""Дымовой тест СОБРАННОЙ программы: потерянный `--add-data` виден только на exe; фазы wall/grace — `tests.md`."""
import html
import json
import pathlib
import re
import sqlite3
import subprocess
import sys
import urllib.parse
from datetime import datetime, timezone

# консоль Windows в cp1251, а названия проверок румынские: без замены печать отчёта падала бы
# UnicodeEncodeError посреди прогона — плохой символ дешевле потерять, чем весь отчёт
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from harness import Client, _listener_pids  # noqa: E402

WALL, GRACE, PAGES = "wall", "grace", "pages"


def main(base: str, password: str, phase: str = PAGES, data_dir: str = "") -> int:
    bad: list[str] = []
    total = 0

    def check(label: str, cond: bool, detail: str = "") -> None:
        nonlocal total
        total += 1
        print(f"   {'OK  ' if cond else 'FAIL'} {label}" + (f" — {detail}" if not cond else ""))
        if not cond:
            bad.append(label)

    c = Client(base)

    r = c.get("/health")
    ver = json.loads(r.body).get("version", "") if r.status == 200 else ""
    check("/health отвечает", bool(ver), f"код {r.status}")

    _static(c, check)
    _seal(base, check)
    if phase == WALL:
        _wall(c, check, password, data_dir)
    else:
        _pages(c, check, password, grace=(phase == GRACE))

    tag = f" [{phase}]" if phase != PAGES else ""
    print(f"\n   дымовой тест{tag}: {'ПРОВАЛ' if bad else 'OK'} ({len(bad)} из "
          f"{total} проверок красные)" if bad
          else f"\n   дымовой тест собранной программы{tag}: OK, версия {ver}")
    return 1 if bad else 0


def _exe_of(base: str) -> str:
    """Путь программы, отвечающей по адресу `base`; '' — не нашлась."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD))
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    for pid in _listener_pids(urllib.parse.urlsplit(base).port or 80):
        h = k32.OpenProcess(0x1000, False, pid)         # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            continue
        try:
            buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value
        finally:
            k32.CloseHandle(h)
    return ""


def _seal(base: str, check) -> None:
    """Шифрование приложения внутри сборки: вторым запуском того же exe. Судит код выхода: консоли у движка может не быть."""
    exe, code, said = _exe_of(base), None, "exe движка не найден"
    if exe.lower().endswith("dentpilot-engine.exe"):
        try:
            p = subprocess.run([exe, "--check-seal"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=60)
            code, said = p.returncode, (p.stdout + p.stderr)[-400:]
        except (OSError, subprocess.TimeoutExpired) as e:
            said = repr(e)
    check("шифрование приложения работает в сборке", code == 0, f"код {code}: {said}")


def _static(c: Client, check) -> None:
    """Файлы, вшитые в сборку: не зависят ни от входа, ни от лицензии."""
    r = c.get("/favicon.ico")
    check("значок отдаётся", r.status == 200 and len(r.body) > 50, f"код {r.status}")

    # Значок приложения РИСУЕТСЯ через PIL, а тот попадает в сборку только
    # потому, что его просит загрузка снимков в фише. Пропади он — телефон
    # получит 500 на иконку и поставит на домашний экран серый квадрат;
    # ни одна страница об этом не скажет, и прогон по исходникам тоже.
    r = c.get("/icon-192.png")
    check("значок приложения рисуется в сборке",
          r.status == 200 and r.raw[:8] == b"\x89PNG\r\n\x1a\n",
          f"код {r.status}, первые байты {r.raw[:8]!r}")
    r = c.get("/manifest.webmanifest")
    check("манифест отдаётся из сборки",
          r.status == 200 and '"standalone"' in r.body, f"код {r.status}")

    # Оформление — отдельный файл внутри бандла. Если он не попал в сборку,
    # страницы откроются «голыми», а /health об этом не скажет ни слова.
    r = c.get("/static/css/panel.css")
    check("таблица стилей отдаётся из сборки",
          r.status == 200 and ".banner" in r.body and len(r.body) > 10000,
          f"код {r.status}, {len(r.body)} б")
    check("стили кешируются у клиники",
          "immutable" in r.header("Cache-Control"),
          f"Cache-Control: {r.header('Cache-Control')!r}")

    # бандл React собирает npm ДО PyInstaller, и едет он тем же --add-data: пропади шаг сборки —
    # экраны не откроются, а /health и всё выше останется зелёным
    r = c.get("/static/js/bundle.js")
    check("бандл React отдаётся из сборки",
          r.status == 200 and len(r.raw) > 50000,
          f"код {r.status}, {len(r.raw)} б (npm run build не выполнен?)")
    r = c.get("/static/css/bundle.css")
    check("стили React отдаются из сборки",
          r.status == 200 and len(r.body) > 50, f"код {r.status}, {len(r.body)} б")
    # three.js едет отдельным файлом и грузится только с видом 3D: потерю заметит лишь врач,
    # нажавший «3D», — поэтому ловим на собранном exe
    r = c.get("/static/js/three.js")
    check("three.js для объёмной одонтограммы отдаётся из сборки",
          r.status == 200 and len(r.raw) > 100000,
          f"код {r.status}, {len(r.raw)} б (копия на сборке не сделана?)")
    # ядро three (r170+) едет вторым файлом: без него three.js падает на импорте
    r = c.get("/static/js/three-core.js")
    check("ядро three.js отдаётся из сборки",
          r.status == 200 and len(r.raw) > 100000, f"код {r.status}, {len(r.raw)} б")
    # свои модели зубов — тоже отдельный файл: без него 3D не падает, а молча строит коронки-формулы,
    # и заметно это только глазами
    r = c.get("/static/js/teeth.js")
    check("таблицы своих моделей зубов отдаются из сборки",
          r.status == 200 and len(r.raw) > 100000 and b"SCULPT_OF" in r.raw,
          f"код {r.status}, {len(r.raw)} б (копия на сборке не сделана?)")

    # без шрифта страница не ломается, а молча рисуется Segoe UI; считается `@font-face{`, а не слово:
    # оно есть и в пояснениях файла
    r = c.get("/static/css/fonts.css")
    check("объявление шрифта отдаётся из сборки",
          r.status == 200 and r.body.count("@font-face{") == 4,
          f"код {r.status}, правил {r.body.count('@font-face{')} — ждём 4")
    # вход panel.css не подключает намеренно: объявление шрифта у него своё, прямо в <style>
    r = c.get("/admin/login")
    check("экран входа несёт объявление шрифта",
          r.status == 200 and "@font-face{" in r.body,
          f"код {r.status}, @font-face нет — вход уедет на Segoe UI")
    # шрифт — двоичный, путь в маршруте свой; сигнатура, а не код: 200 бывает и с HTML-ошибкой внутри
    r = c.get("/static/fonts/inter-latin.woff2")
    check("шрифт отдаётся из сборки",
          r.status == 200 and r.raw[:4] == b"wOF2",
          f"код {r.status}, начало {r.raw[:8]!r}")


def _wall(c: Client, check, password: str, data_dir: str) -> None:
    """Свежая установка с ключом в exe: стена активации без двери наружу."""
    # шлюз стоит ДО маршрута: даже без входа журнал ведёт на активацию,
    # а сама активация — на вход (войти всё равно надо)
    r = c.get("/admin")
    check("стена: журнал без входа ведёт на /admin/license",
          r.status == 303 and "/admin/license" in r.location, f"код {r.status}, {r.location!r}")
    r = c.get("/admin/license")
    check("активация без входа ведёт на вход",
          r.status == 303 and "login" in r.location, f"код {r.status}, {r.location!r}")

    c.post("/admin/login", password=password, next="/admin")
    for path in ("/admin", "/admin/all", "/admin/settings"):
        r = c.get(path)
        check(f"стена: {path} после входа ведёт на /admin/license",
              r.status == 303 and "/admin/license" in r.location, f"код {r.status}, {r.location!r}")
    r = c.get("/admin/license")
    check("страница активации открывается",
          r.status == 200 and len(r.body) > 1000, f"код {r.status}, {len(r.body)} б")
    check("активация: заявка на пробный уходит на сервер лицензий",
          "action='/admin/license/request'" in r.body and "Activare automată" in r.body,
          "формы заявки нет")
    # клиника файла не видит — ни поля загрузки, ни слова о нём
    check("активация: формы файла нет (02.10)",
          "type='file'" not in r.body and 'type="file"' not in r.body and "fișier" not in r.body,
          "на странице осталась загрузка файла")
    # ворота записи за стеной — своим кодом, до разбора тела
    r = c.post_json("/api/patients", {"name": "Smoke Zid", "phone": "069000001"})
    check("за стеной запись отказывает 423 license_missing",
          r.status == 423 and "license_missing" in r.body, f"код {r.status}, {r.body[:120]!r}")
    # и /health при этом жив — по нему лаунчер понимает, что сервер поднялся
    check("/health открыт и за стеной", c.get("/health").status == 200)

    if data_dir:
        check("лаборатория: пациент заведён в картотеку для фазы grace",
              _seed_patient(pathlib.Path(data_dir)), "dental.db не найдена или не записалась")


def _seed_patient(root: pathlib.Path) -> bool:
    """Один пациент прямо в dental.db лаборатории: так exe на следующем старте
    видит живую картотеку (льгота), а не пустую (стена). Мимо программы —
    намеренно: за стеной она пациента не заведёт, а источник второй фазы
    должен быть тем же exe, не сервером из исходников."""
    for db in (root / "data" / "dental.db", root / "dental.db"):
        if db.exists():
            break
    else:
        return False
    try:
        con = sqlite3.connect(str(db), timeout=15)
        try:
            # триггер номера зовёт функцию программы; сам номер посчитает следующий старт exe
            con.create_function("dp_phone", 1, lambda _phone: None, deterministic=True)
            con.execute(
                "INSERT INTO patients(session_key, name, phone, lang, created_at) VALUES(?, ?, ?, ?, ?)",
                ("smoke-exe-grace", "Pacient Smoke", "069000000", "ro",
                 datetime.now(timezone.utc).isoformat(timespec="seconds")))
            con.commit()
            n = con.execute("SELECT count(*) FROM patients").fetchone()[0]
        finally:
            con.close()
        return n >= 1
    except sqlite3.Error as e:
        print(f"   (sqlite: {e!r})")
        return False


def _shell_signal(page: str, name: str) -> dict:
    """Сигнал `name` из модели оболочки React (`data-shell="…"` — JSON в атрибуте,
    экранированный как HTML). Пусто — атрибута нет или он не разбирается."""
    m = re.search(r'data-shell="([^"]*)"', page)
    if not m:
        return {}
    try:
        model = json.loads(html.unescape(m.group(1)))
    except ValueError:
        return {}
    sig = (model.get("signals") or {}).get(name)
    return sig if isinstance(sig, dict) else {}


def _pages(c: Client, check, password: str, *, grace: bool) -> None:
    """Живая картотека: страницы открываются; при ключе в exe — с баннером льготы."""
    r = c.get("/admin")
    check("журнал закрыт без входа",
          r.status == 303 and "login" in r.location, f"код {r.status}")

    c.post("/admin/login", password=password, next="/admin")
    pages = ["/admin", "/admin/all", "/admin/week", "/admin/stats",
             "/admin/settings", "/admin/medici", "/admin/search"]
    for path in pages:
        r = c.get(path)
        check(f"{path} открывается",
              r.status == 200 and len(r.body) > 1000, f"код {r.status}, {len(r.body)} б")
    home = c.get("/admin")
    if grace:
        # Баннер бывает ТОЛЬКО когда ключ выдачи есть (lic.applies()): это и
        # есть доказательство, что rsa_verify.KEYS уехал в сборку. /admin —
        # оболочка React: баннер едет в ней СИГНАЛОМ внутри модели, вшитой в
        # атрибут data-shell (react_shell: JSON, экранированный как
        # HTML-атрибут) — разбираем ровно так, как её читает клиент.
        sig = _shell_signal(home.body, "license")
        check("льгота: оболочка React получает сигнал лицензии со ссылкой на активацию",
              bool(sig) and sig.get("shown") is True and "Licența lipsește" in sig.get("html", "")
              and "/admin/license" in sig.get("html", ""),
              "сигнала лицензии в модели оболочки нет — ключа в exe нет?" if not sig else repr(sig)[:200])
        check("льгота: стены нет, страница активации открывается",
              c.get("/admin/license").status == 200)
        # картотека живая: пациент из фазы wall виден списку (JSON API, ASCII-имя)
        r = c.get("/api/patients?q=Smoke")
        check("пациент, заведённый в лаборатории, виден списку пациентов",
              r.status == 200 and "Pacient Smoke" in r.body, f"код {r.status}, {r.body[:160]!r}")

    # живой канал панели страницы не задевают вовсе, а ломается он, как всё в exe, потерянным
    # модулем — и панель у клиники перестаёт обновляться сама
    r = c.get("/api/schedule/live?screen=panel")
    ok = False
    try:
        d = json.loads(r.body).get("data") or {}
        ok = r.status == 200 and d.get("live") is True and "canvas" in d
    except Exception:
        ok = False
    check("живой канал панели отвечает состоянием в сборке",
          ok and r.header("X-DP-Hash") != "" and r.header("X-DP-V") != "",
          f"код {r.status}, отпечаток {r.header('X-DP-Hash')!r}, "
          f"версия {r.header('X-DP-V')!r}")

    # Выгрузка в Excel собирается zip'ом на лету (core/xlsx). В СОБРАННОЙ
    # программе это стоит проверить отдельно: страницы её не задевают, а
    # сжатие живёт в модуле, который PyInstaller тянет неявно.
    r = c.get("/admin/export.xlsx")
    check("выгрузка Excel собирается в сборке",
          r.status == 200 and r.raw[:2] == b"PK" and len(r.raw) > 800,
          f"код {r.status}, {len(r.raw)} б, первые байты {r.raw[:4]!r}")

    check("страница ссылается на таблицу стилей",
          "/static/css/panel.css?v=" in home.body, "нет <link> на panel.css")
    check("журнал подключает объявление шрифта",
          "/static/css/fonts.css?v=" in home.body, "нет <link> на fonts.css")

    # Маршруты вынесенных модулей. Если подпакет не попал в сборку, роутер не
    # подключится и адрес ответит 404 — а страницы выше при этом будут целы,
    # то есть без такой проверки потеря целого модуля выглядела бы как успех.
    r = c.get("/admin/patient/999999")
    check("маршруты модуля «пациенты» подключены",
          r.status in (200, 303), f"код {r.status} (404 = модуль не в сборке)")
    # у JSON API пациентов свой роутер: пропади он из сборки, адреса страниц выше ответили бы
    # как ни в чём не бывало
    r = c.get("/api/patients/summary")
    try:
        api_ok = r.status == 200 and json.loads(r.body).get("ok") is True
    except ValueError:
        api_ok = False
    check("JSON API пациентов подключён", api_ok, f"код {r.status}")
    # описания версий — файл рядом с кодом: потерянный `--add-data` оставляет окно «Ce e nou» пустым при целых страницах
    r = c.get("/api/noutati?all=1")
    try:
        versions = [h.get("version") for h in (json.loads(r.body).get("data") or {}).get("history") or []]
    except ValueError:
        versions = []
    check("описания версий «Ce e nou» в сборке", r.status == 200 and bool(versions),
          f"код {r.status}, версий {len(versions)} (пусто = noutati.json не попал в сборку)")
    r = c.get("/admin/visit/999999")
    check("дневник визита (consultația) подключён", r.status in (200, 303),
          f"код {r.status} (404 = visit.py не попал в сборку)")
    # печатные листы — отдельные файлы модуля: их пропажа из сборки не видна
    # ни по /health, ни по страницам журнала
    r = c.get("/admin/patient/999999/fisa043")
    check("печатная 043/e подключена", r.status in (200, 303),
          f"код {r.status} (404 = fisa043.py не попал в сборку)")
    r = c.get("/admin/patient/999999/acord")
    check("формуляр informare/acord подключён", r.status in (200, 303),
          f"код {r.status} (404 = acord.py не попал в сборку)")
    r = c.get("/admin/patient/999999/parodontograma")
    check("пародонтограмма подключена", r.status in (200, 303),
          f"код {r.status} (404 = perio.py не попал в сборку)")
    # касса живёт в другом модуле (stats), но по той же причине: отдельный
    # файл, который может не уехать в бандл, и по /health этого не видно
    r = c.get("/admin/casa")
    check("отчёт кассы подключён", r.status in (200, 303),
          f"код {r.status} (404 = casa.py не попал в сборку)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Укажите адрес: python tests\\smoke_exe.py http://127.0.0.1:8100 [пароль] [wall|grace] [папка]")
    _phase = sys.argv[3] if len(sys.argv) > 3 else PAGES
    if _phase not in (WALL, GRACE, PAGES):
        sys.exit(f"фаза {_phase!r}: ожидается wall, grace или ничего")
    sys.exit(main(sys.argv[1].rstrip("/"),
                  sys.argv[2] if len(sys.argv) > 2 else "smoke1234",
                  _phase, sys.argv[4] if len(sys.argv) > 4 else ""))
