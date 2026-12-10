"""Исполняет ли СОБРАННЫЙ движок ветку `unique`: открыт старый корень, назначение пустое, вердикт в логе."""
import argparse
import http.cookiejar
import json
import os
import pathlib
import secrets
import shutil
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

# консоль Windows в cp1251: без этого стенд падал на кириллице в блоке уборки,
# унося и жалобу, и удаление лаборатории
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from engine_check import READY_LIMIT, STOP_LIMIT, Engine  # noqa: E402 — тот же разговор, что у оболочки
from harness import RUN_TMP, _rmtree_settled, free_port  # noqa: E402

KEY = "lab-relocate-key"
CLINIC_MARK = "LABORATOR RADACINA VECHE"


class Lab:
    """Что нужно `engine_check.Engine`: exe, папка для stderr, корень данных
    (для хвоста лога) и окружение запуска."""

    def __init__(self, lab: pathlib.Path, exe: pathlib.Path, old: pathlib.Path,
                 anchor: pathlib.Path) -> None:
        self.dir, self.exe, self.data, self.anchor = lab, exe, old, anchor

    def env(self, port: int) -> dict:
        anchor = self.anchor
        # TEMP — внутри лаборатории, но вне Old и Anchor
        tmp = self.dir / "tmp"
        tmp.mkdir(exist_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("DENTART_")}
        # назначение — явно: без него движок ушёл бы в %ProgramData%\DentPilot и молча
        # проверял бы живую картотеку машины
        env.update({"DENTART_SHELL": "tauri", "DENTART_SHELL_TOKEN": secrets.token_hex(16),
                    "DENTART_PORT": str(port), "ADMIN_KEY": KEY,
                    "DENTART_DATA_DIR": str(anchor), "TEMP": str(tmp), "TMP": str(tmp),
                    "DENTART_PROFILE_DIR": str(self.dir / "webview"),
                    "DENTART_UPDATE_CHECK": "off"})
        return env


def build_lab(lab: pathlib.Path, exe: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    """Старый корень с профилем и пустое назначение: (exe в лаборатории, старый корень, назначение)."""
    # маркеры — в engine\, а не над ним: источник `self` — папка самого процесса
    old = lab / "Old" / "engine"
    anchor = lab / "Anchor"
    shutil.copytree(exe.parent, old)
    anchor.mkdir(parents=True)

    # базы нет намеренно: clinic.json — такой же маркер данных, а журнал программа заведёт
    # там, куда ушла, — разница видна на диске
    profile = json.loads((ROOT / "bot" / "app" / "clinic_new.json")
                         .read_text(encoding="utf-8"))
    profile["name"] = CLINIC_MARK
    (old / "clinic.json").write_text(json.dumps(profile, ensure_ascii=False,
                                                indent=2), encoding="utf-8")
    # пишем сами, чтобы лаунчер не создавал файл и не засевал канал — засев проверяет
    # другой стенд
    (old / "dental.env").write_text("ADMIN_KEY=\n",
                                    encoding="utf-8")
    return old / exe.name, old, anchor


def admin_page(base: str) -> tuple[str, str]:
    """Журнал глазами вошедшего: `(страница, чем_плохо)`; провал входа — своя жалоба, не «на странице нет»."""
    # только форма с куки-джаром, как у человека: ключ в адресе и самодельная кука не принимаются
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    data = urllib.parse.urlencode({"password": KEY}).encode()
    try:
        op.open(base + "/admin/login", data=data, timeout=10).read()
    except urllib.error.HTTPError as e:
        return "", f"вход отклонён: HTTP {e.code} на /admin/login (поле формы?)"
    except OSError as e:
        return "", f"вход не состоялся: {e}"
    if not any(c.name == "admin_auth" for c in jar):
        return "", "вход прошёл без куки admin_auth — стенд не в журнале"
    try:
        with op.open(base + "/admin", timeout=10) as r:
            return r.read().decode("utf-8", "replace"), ""
    except OSError as e:
        return "", f"журнал не открылся: {e}"


def read_log(path: pathlib.Path) -> tuple[str, str]:
    """Текст лога и жалоба, если он НЕ в utf-8: ANSI клиники (cp1250) теряет русские записи целиком."""
    if not path.exists():
        return "", ""
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8"), ""
    except UnicodeDecodeError:
        import locale
        ansi = locale.getpreferredencoding(False)
        return (raw.decode(ansi, "replace"),
                f"лог написан не в utf-8, а в ANSI машины ({ansi}): у клиники "
                "с румынской Windows русские строки лога пропадут целиком")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(ROOT / "dist" / "DentPilot-Engine" / "DentPilot-Engine.exe"))
    ap.add_argument("--keep", action="store_true",
                    help="не удалять лабораторию (разбор после красноты)")
    args = ap.parse_args()

    exe = pathlib.Path(args.exe)
    if not exe.exists():
        # вслух и своим кодом: молчаливый пропуск обёртка приняла бы за «проверено»
        print(f"ПРОПУЩЕНО: {exe} не собран — проверять нечего.")
        print("Соберите: powershell -File Build-Engine.ps1")
        return 2

    # лаборатория — в папке прогона харнесса (её сносит выход), с --keep — рядом:
    # иначе «оставлена» значило бы «снесена на выходе»
    lab = pathlib.Path(tempfile.mkdtemp(prefix="dp_relocate_",
                                        dir=str(RUN_TMP.parent if args.keep else RUN_TMP)))
    run_exe, old, anchor = build_lab(lab, exe)
    e = Engine(Lab(lab, run_exe, old, anchor), free_port())
    bad = []
    try:
        e.start()
        ev = e.wait_event({"ready", "busy", "fatal"}, READY_LIMIT)
        if ev is None or ev.get("event") != "ready":
            print(f"КРАСНО: движок не сказал ready (пришло {ev!r}).{e.tail()}")
            print(f"  лаборатория: {lab}")
            return 1
        base = f"http://127.0.0.1:{e.port}"

        # 1. работаем из СТАРОГО корня — это видно по профилю на странице
        page, trouble = admin_page(base)
        if trouble:
            # не «профиль чужой»: не вошедший стенд о профиле ничего не знает
            bad.append(f"проверить профиль не удалось — {trouble}")
        elif CLINIC_MARK not in page:
            bad.append("на странице нет имени клиники из старого корня: "
                       "программа открыла ЧУЖОЙ профиль")
        if pathlib.Path(ev.get("data") or ".").resolve() != old.resolve():
            bad.append(f"движок назвал оболочке папку данных {ev.get('data')!r}, а не {old}")

        # 2. назначение осталось пустым
        left = sorted(p.name for p in anchor.iterdir())
        if left:
            bad.append(f"в назначении появилось: {left} — ветка не сработала, "
                       "журнал заведён не там")

        # 3. вердикт записан
        log = old / "data" / "dentpilot.log"
        text, log_trouble = read_log(log)
        if "раскладка: unique" not in text:
            bad.append(f"в {log} нет строки вердикта с исходом unique")
        if log_trouble:
            bad.append(log_trouble)

        if not (old / "data" / "dental.db").exists():
            bad.append("в старом корне не появилась база — журнал открылся не там")
    finally:
        if e.proc is not None and e.proc.poll() is None:
            try:
                code, _secs = e.wait_exit(e.send_stop(), STOP_LIMIT + 5)
            except OSError:
                code = None
            if code != 0:
                bad.append(f"движок не остановился словом stop (код {code})")
        e.close()
        if args.keep:
            print(f"лаборатория оставлена: {lab}")
        else:
            # вслух: файлы может держать недобитый процесс — мусор и порт достались бы соседу
            _rmtree_settled(lab)
            if lab.exists():
                print(f"⚠️  лаборатория НЕ удалена: {lab}")

    if bad:
        print("КРАСНО:")
        for b in bad:
            print(f"  · {b}")
        return 1
    print("ЗЕЛЕНО: ветка unique исполнена собранным движком.")
    print("  · журнал открыт в СТАРОМ корне (имя клиники оттуда)")
    print("  · назначение осталось пустым")
    print("  · вердикт unique записан в лог")
    return 0


if __name__ == "__main__":
    sys.exit(main())
