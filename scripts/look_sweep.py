# -*- coding: utf-8 -*-
"""Снимки всех экранов карты во всех стилях темы и попиксельная сверка «до/после» правки оформления."""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bot"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import grid_seed  # noqa: E402
import shot_base  # noqa: E402
from harness import TZ, Client, Clock, Server, clinic_today  # noqa: E402
from mount_sweep import PIN, SCREEN_JS, fill, open_sections, other_screen, pin_cookie, preconditions, seed  # noqa: E402
from odo_shots import CDP, Page, start_edge  # noqa: E402
from parity_audit import audit  # noqa: E402

WIDE = (1500, 950)
# Свой порт отладки (9337–9352 — у соседних стендов): запуск на занятом
# МОЛЧА подключается к чужому браузеру.
PORT = 9353
OUT = ROOT / "build" / "shots" / "look"
# Порог «отличается»: пикселей на кадр. Сглаживание ±1px радиуса — единицы,
# пропавшая тень — сотни, сдвиг — тысячи.
LIMIT = 120
CHANNEL = 24
REFUSED = 2          # код отказа: сравнивать нельзя, а не «разошлось»
STYLES = "fluent,modern,elegant,calm"

MASK_CSS = (
    "*,*::before,*::after{animation:none!important;transition:none!important;"
    "caret-color:transparent!important}"
    "#sf_clock,.wait-min,.nowline{visibility:hidden!important}"
)
# Ставится ДО первой отрисовки каждого документа: тег стиля в <head> сразу,
# как только он появился (скрипт нового документа идёт раньше разметки).
MASK_JS = """(() => {
  const put = () => { if (!document.head) return false;
    const s = document.createElement('style'); s.id = 'dp-look-mask';
    s.textContent = %s; document.head.appendChild(s); return true; };
  // ⚠️ в момент скрипта нового документа нет ещё и <html>: наблюдать можно
  // только сам document, поддеревом
  if (!put()) new MutationObserver((_, o) => { if (put()) o.disconnect(); })
    .observe(document, { childList: true, subtree: true });
})()""" % json.dumps(MASK_CSS)

# Время ЧЧ:ММ в тексте — нулями той же длины. Только текстовые узлы: значения
# полей (даты периода статистики) и атрибуты не трогаются.
ZERO_TIME_JS = """(() => {
  const keep = %s;
  const re = /\\b([01]?\\d|2[0-3]):[0-5]\\d\\b/g;
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n = 0, t;
  while ((t = w.nextNode())) {
    if (keep && t.parentElement && t.parentElement.closest(keep)) continue;
    if (re.test(t.nodeValue)) { t.nodeValue = t.nodeValue.replace(re, (m) => m.replace(/\\d/g, '0')); n++; }
    re.lastIndex = 0;
  }
  return n;
})()"""
# сетка и «Lista zilei» под остановленными часами показывают только часы засева — их видно глазами
GRID_KEEP = ".gridcard, .dp-dl"

# Кадр всей страницы Edge снимает, на миг сжав окно до 1×1: без придержки замеры страницы видят нулевую ширину,
# и React перестраивает экран под неё прямо в кадр (ряд врачей — без стрелок и полосы).
HOLD_JS = """(() => {
  const RO = window.ResizeObserver;
  window.__dpLookHold = false;
  if (RO) window.ResizeObserver = class ResizeObserver extends RO {
    constructor(cb) { super((entries, ob) => { if (!window.__dpLookHold) cb(entries, ob); }); }
  };
  window.addEventListener('resize', (e) => { if (window.__dpLookHold) e.stopImmediatePropagation(); }, true);
})()"""
# засев сетки в окно стенда не влезает: на этих экранах ряд врачей листается — и в самом кадре тоже
ROLLS = ("schedule_all", "schedule_dash")
ROW_JS = """(() => {
  const g = document.querySelector('.gridcard');
  if (!g || !g.querySelector('.gscroll')) return null;
  const shown = (s) => { const e = g.querySelector(s); return !!e && e.getClientRects().length > 0; };
  const on = () => g.classList.contains('rolls') && shown('.grow-arr') && shown(':scope > .grow-bar');
  const row = window.__dpLookRow = { was: on(), lost: 0 };
  new MutationObserver(() => { if (on() !== row.was) row.lost++; })
    .observe(g, { attributes: true, childList: true, subtree: true });
  return row.was;
})()"""

# Час «сейчас» колонки часов выглядит как соседние: у снимков из разных часов он расходился законно.
# Класс снимается после отрисовки — React вернёт его, только если сменится сам час.
NOWH_JS = "document.querySelectorAll('.nowh').forEach((e) => e.classList.remove('nowh'))"

# `Date` страницы со сдвигом к часам стенда — тот же приём, что у `motion_check --clock`.
CLOCK_JS = ("(() => { const D = Date, off = %d;"
            " function F(...a) { if (!new.target) return new D(D.now() + off).toString();"
            " return a.length ? new D(...a) : new D(D.now() + off); }"
            " F.prototype = D.prototype; F.now = () => D.now() + off; F.parse = D.parse; F.UTC = D.UTC;"
            " Object.setPrototypeOf(F, D); window.Date = F; })()")
# середина утра: позади — finalizate и неявки, сейчас — в кабинете, впереди — приёмная и звонки
GRID_CLOCK = "11:40"
# кадр позже полуминуты от завода часов — и счётчик ожидания засева (`grid_seed.WAIT`) сменит минуту
DRIFT_MS = 30_000

SETTLED_JS = """(() => {
  const r = document.querySelector('.dp-react-root');
  const root = document.getElementById('root');
  if (root && !r) return false;                  // React ещё не смонтировался
  if (r && r.getAttribute('aria-busy') === 'true') return false;
  return document.readyState === 'complete';
})()"""


def settle(page: Page, timeout: float = 8.0, keep: str = "") -> None:
    end = time.time() + timeout
    while time.time() < end:
        if page.js(SETTLED_JS):
            break
        time.sleep(0.2)
    page.cdp.drain(0.6)
    page.js("window.scrollTo(0,0)")
    page.js(NOWH_JS)
    page.js(ZERO_TIME_JS % json.dumps(keep))
    page.cdp.drain(0.2)


def frame(page: Page, path: pathlib.Path, url: str, rolls: bool, said: set) -> None:
    """Кадр всей страницы, какой она стоит в окне; `rolls` — ряд врачей этого экрана обязан листаться."""
    row = page.js(ROW_JS)
    if rolls and row is None and "row" not in said:
        said.add("row")
        print("  ряда врачей с прокруткой в этой сборке нет — стрелки и полоса не проверяются")
    elif rolls and row is False:
        raise SystemExit(f"{url}: ряд врачей не листается в окне {WIDE[0]} px — нет стрелок и полосы «Medici … din …»")
    page.js("window.__dpLookHold = true")
    try:
        page.png(path)
    finally:
        page.js("window.__dpLookHold = false")
    if row is not None and page.js("window.__dpLookRow.lost"):
        raise SystemExit(f"{url}: ряд врачей перестроился во время кадра — снят не тот экран, что стоит в окне")


def clock_at(hhmm: str) -> datetime | None:
    """«ЧЧ:ММ» сегодня (или с датой впереди) в поясе клиники; пусто — часы настоящие."""
    if not hhmm:
        return None
    try:
        if " " in hhmm:
            return datetime.strptime(hhmm, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
        hh, mm = (int(x) for x in hhmm.split(":"))
        return datetime.now(TZ).replace(hour=hh, minute=mm, second=0, microsecond=0)
    except ValueError:
        raise SystemExit(f"--clock: нужен час вида 11:40 или «2026-12-17 11:40», а не {hhmm!r}") from None


def pin_edge(cdp: CDP, prev: str, at: datetime) -> str:
    """Часы следующей страницы — на `at`, как у сервера после `Clock.set`; ответ — id скрипта для замены."""
    if prev:
        cdp.cmd("Page.removeScriptToEvaluateOnNewDocument", identifier=prev)
    shift = int((at - datetime.now(timezone.utc)).total_seconds() * 1000)
    return cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=CLOCK_JS % shift)["identifier"]


def shot_of(styles: list[str], only: set[str] | None, menu: str, font: str, grid: int,
            at: datetime | None) -> dict:
    """Условия съёмки для паспорта; по настоящим часам сравнимы только кадры одного часа."""
    return {"clock": at.strftime("%Y-%m-%d %H:%M") if at else time.strftime("настоящие, %Y-%m-%d %H ч"),
            "grid": grid, "styles": styles, "menu": menu, "font": font, "only": sorted(only) if only else None}


def shoot(tag: str, styles: list[str], only: set[str] | None, menu: str = "brand", font: str = "inter",
          grid: int = 0, at: datetime | None = None, port: int = PORT, root: pathlib.Path = OUT) -> pathlib.Path:
    """Кадры одного засева; `grid` — врачей в засеве сетки (0 — засев `mount_sweep`), `at` — часы стенда."""
    at = at or (clock_at(GRID_CLOCK) if grid else None)
    rows = [r for r in audit() if r["path"] and (not only or r["screen"] in only)]
    if not rows:
        raise SystemExit("нечего снимать: аудит не дал ни одного экрана с адресом")
    out = root / tag / f"g{grid}" if grid else root / tag
    out.mkdir(parents=True, exist_ok=True)
    card = shot_base.passport(ROOT, **shot_of(styles, only, menu, font, grid, at))
    shot_base.forget(out)
    for old in [p for s in styles for p in (out / s).glob("*.png")]:
        old.unlink()
    # часы стоят: перед каждым кадром сервер и страница возвращаются на `at`, и минуты ожидания,
    # опоздания и «прошло» в повестке одни у любого прогона
    with Clock(at) if at else nullcontext() as clock:
        _shoot(rows, out, styles, menu, font, grid, at, clock, port)
    shot_base.write(out, card)
    return out


def _shoot(rows: list, out: pathlib.Path, styles: list[str], menu: str, font: str,
           grid: int, at: datetime | None, clock: Clock | None, port: int) -> None:
    day = clinic_today().isoformat()
    s1 = Server(keep_dir=True)
    preconditions(s1.dir)
    s1.extra_env["DENTART_ENV_FILE"] = str(s1.dir / "dental.env")
    try:
        with s1:
            c = Client(s1.url).login(PIN)
            cant = grid_seed.seed(c, day, grid, clock, at) if grid else []
            ids = None if grid else seed(c, day)
        if cant:
            grid_seed.answer_cant(s1.dir / "dental.db", cant, at - timedelta(hours=1))
    except BaseException:
        s1.drop()
        raise
    cfg = json.loads(s1.clinic.read_text(encoding="utf-8"))
    cfg.pop("ui", None)          # то, что клиника видит по умолчанию (см. mount_sweep)
    cfg.pop("_ui_comment", None)
    s1.clinic.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    open_sections(s1.dir)

    profile = os.path.join(os.environ["TEMP"], "dp-edge-look-sweep")
    proc = None
    s2 = Server(dir_=s1.dir, env={"DENTART_ENV_FILE": str(s1.dir / "dental.env")})
    n = 0
    t0 = time.time()
    try:
        with s2:
            origin = s2.url
            api = Client(origin).login(PIN)
            if grid:
                ids = grid_seed.check(api, day, grid)
            cookie = pin_cookie(origin)
            proc, ws_url = start_edge(profile, port=port)
            cdp = CDP(ws_url)
            for dom in ("Network", "Runtime", "Page"):
                cdp.cmd(f"{dom}.enable")
            cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=MASK_JS)
            cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=HOLD_JS)
            cdp.cmd("Network.setCookie", name="admin_auth", value=cookie, url=origin + "/")
            page = Page(cdp, origin)
            page.size(*WIDE)
            pin = ""
            said: set = set()

            for style in styles:
                r = api.post_json("/api/settings/theme",
                                  {"style": style, "primary": "#0E9F8A", "custom": "",
                                   "logo_topbar": False, "menu": menu, "font": font})
                if r.status != 200:
                    raise SystemExit(f"стиль {style!r} не применился: HTTP {r.status} {r.body[:200]}")
                sdir = out / style
                sdir.mkdir(exist_ok=True)
                for row in rows:
                    path = fill(row["path"], ids)
                    variants = [("", path)]
                    for suffix, url in variants:
                        if clock:
                            clock.set(at)
                            pin = pin_edge(cdp, pin, at)
                        page.go(url)
                        settle(page, keep=GRID_KEEP if clock else "")
                        if other := other_screen(page.js(SCREEN_JS), row["screen"]):
                            raise SystemExit(f"{url}: {other}")
                        if clock and not 0 <= page.js(f"Date.now() - {int(at.timestamp() * 1000)}") < DRIFT_MS:
                            raise SystemExit(f"{url}: часы страницы не на {at:%H:%M} или кадр дольше {DRIFT_MS} мс")
                        frame(page, sdir / f"{row['screen']}{suffix}.png", url,
                              bool(grid) and row["screen"] in ROLLS, said)
                        n += 1
                print(f"  {style}: {n} кадров, {time.time() - t0:.0f} с")
    finally:
        if proc:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True)
        s1.drop()
    print(f"снято {n} кадров → {out}")


def refused(why: list[str], base: pathlib.Path) -> int:
    print(f"Сравнивать с {base} нельзя:")
    for line in dict.fromkeys(why):
        print(f"  - {line}")
    return REFUSED


def unfinished(shots: pathlib.Path) -> list[str]:
    """Сетки, где кадры есть, а паспорта нет: съёмка оборвалась, и кадры могут быть прошлыми."""
    boxes = {p.parent.parent for p in shots.rglob("*.png") if p.parent.name != "diff"}
    return [f"{b}: съёмка не закончена, паспорта нет" for b in sorted(boxes) if not shot_base.read(b)]


def frames(shots: pathlib.Path) -> list[pathlib.Path]:
    """Кадры, за которые отвечают паспорта: стиль от прошлой съёмки в ту же папку не в счёт."""
    return [p for box in shot_base.folders(shots) for s in shot_base.read(box)["shot"]["styles"]
            for p in sorted((box / s).glob("*.png"))]


def compare(base_tag: str, new_tag: str, root: pathlib.Path = OUT, commit: str = "") -> int:
    base, new = root / base_tag, root / new_tag
    if not base.is_dir() or not new.is_dir():
        raise SystemExit(f"нет папки снимков: {base if not base.is_dir() else new}")
    shots = [f.relative_to(new) for f in shot_base.folders(new)]
    why = unfinished(new)
    why += [w for rel in shots
            for w in shot_base.differs(shot_base.read(base / rel), shot_base.read(new / rel), ROOT, commit)]
    if why or not shots:
        return refused(why or [f"у {new} нет паспорта: съёмка не закончена"], base)

    import numpy as np
    from PIL import Image

    diff_dir = new / "diff"
    red, seen, missing = [], 0, []
    for p in frames(new):
        rel = p.relative_to(new)
        q = base / rel
        if not q.exists():
            missing.append(str(rel))
            continue
        seen += 1
        a = np.asarray(Image.open(q).convert("RGB"), dtype=np.int16)
        b = np.asarray(Image.open(p).convert("RGB"), dtype=np.int16)
        if a.shape != b.shape:
            red.append((str(rel), f"размер {a.shape[1]}x{a.shape[0]} → {b.shape[1]}x{b.shape[0]}"))
            continue
        d = np.abs(a - b).max(axis=2)
        mask = d > CHANNEL
        count = int(mask.sum())
        if count > LIMIT:
            ys, xs = np.nonzero(mask)
            box = f"x{xs.min()}–{xs.max()} y{ys.min()}–{ys.max()}"
            red.append((str(rel), f"{count} px (max {int(d.max())}), {box}"))
            diff_dir.mkdir(exist_ok=True)
            heat = (a * 0.35).astype(np.uint8)
            heat[mask] = (255, 0, 0)
            Image.fromarray(heat).save(diff_dir / ("-".join((rel.stem, *reversed(rel.parent.parts))) + ".png"))
        elif count:
            print(f"  ~ {rel}: {count} px (в допуске)")
    print(f"\nсверено {seen} кадров: {new_tag} против {base_tag}")
    if missing:
        print(f"нет в эталоне ({len(missing)}): " + ", ".join(missing[:6]))
    if not seen:
        red.append((new_tag, "не сверено ни одного кадра"))
    for rel, said in red:
        print(f"RED {rel}: {said}")
    if red:
        print(f"карты отличий: {diff_dir}")
    print("ЧИСТО" if not red else f"КРАСНЫХ: {len(red)}")
    return 1 if red else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", help="имя снимка (папка <out>/<tag>)")
    ap.add_argument("--against", metavar="ЭТАЛОН",
                    help="«до» для сверки: имя снимка или путь к готовой папке; неназванные условия съёмки — её")
    ap.add_argument("--base-commit", default="", metavar="КОММИТ",
                    help="«до» нарочно снято с этого коммита, а не с основания ветки")
    ap.add_argument("--compare", nargs=2, metavar=("BASE", "NEW"), help="только сверить")
    ap.add_argument("--styles", default="", help=f"стили через запятую; по умолчанию {STYLES}")
    ap.add_argument("--menu", default="", help="вариант меню: brand (по умолчанию) | neutral | soft")
    ap.add_argument("--font", default="", help="шрифт: inter (по умолчанию) | system")
    ap.add_argument("--only", default="", help="экраны через запятую")
    ap.add_argument("--grid", default="", help=f"засев сетки журнала, врачей через запятую: {grid_seed.SIZES}")
    ap.add_argument("--clock", default="", metavar="HH:MM",
                    help=f"часы сервера и страниц стоят на этом часе сегодня (или «ГГГГ-ММ-ДД ЧЧ:ММ»); "
                         f"с --grid — {GRID_CLOCK}")
    ap.add_argument("--out", default=str(OUT), help="папка снимков")
    ap.add_argument("--debug-port", type=int, default=PORT, metavar="N", help="порт отладки Edge")
    ap.add_argument("--ready", action="store_true", help="только сверить условия и паспорт «до», без съёмки")
    a = ap.parse_args()
    root = pathlib.Path(a.out)
    if a.compare and a.ready:
        return 0
    if a.compare:
        return compare(*a.compare, root=root, commit=a.base_commit)
    if not a.tag:
        ap.error("нужен --tag или --compare")
    if a.against:
        here, there = (root / a.tag).resolve(), (root / a.against).resolve()
        if here.is_relative_to(there) or there.is_relative_to(here):
            ap.error(f"--tag и --against — одна папка {there}: съёмка затёрла бы «до»")
    ready = shot_base.folders(root / a.against) if a.against else []
    if a.against and not ready:
        return refused(shot_base.differs(None, {}, ROOT), root / a.against)
    if ready and not a.grid and unfinished(root / a.against):
        return refused(unfinished(root / a.against), root / a.against)
    like = shot_base.read(ready[0])["shot"] if ready else {}
    try:
        grids = ([int(x) for x in a.grid.split(",") if x]
                 or [shot_base.read(f)["shot"]["grid"] for f in ready] or [0])
    except ValueError:
        ap.error(f"--grid: числа врачей через запятую, а не {a.grid!r}")
    if a.grid and not set(grids) <= set(grid_seed.SIZES):
        ap.error(f"--grid: засев знает {grid_seed.SIZES} врачей, а не {a.grid}")
    stopped = like.get("clock", "") if not like.get("clock", "").startswith("настоящие") else ""
    at = clock_at(a.clock or stopped or (GRID_CLOCK if any(grids) else ""))
    only = {s for s in a.only.split(",") if s} or set(like.get("only") or ()) or None
    styles = [s for s in a.styles.split(",") if s] or like.get("styles") or STYLES.split(",")
    menu, font = a.menu or like.get("menu", "brand"), a.font or like.get("font", "inter")
    if ready:
        why = [w for g in grids
               for w in shot_base.refuse(root / a.against / (f"g{g}" if g else ""), ROOT, commit=a.base_commit,
                                         **shot_of(styles, only, menu, font, g, at))]
        if why:
            return refused(why, root / a.against)
        clock = f"{at:%Y-%m-%d %H:%M}" if at else "настоящие"
        print(f"«до» — {root / a.against}: сетка {grids}, стили {','.join(styles)}, меню {menu}, часы {clock}")
    if a.ready:
        return 0
    for grid in grids:
        shoot(a.tag, styles, only, menu=menu, font=font, grid=grid, at=at, port=a.debug_port, root=root)
    return compare(a.against, a.tag, root, a.base_commit) if a.against else 0


if __name__ == "__main__":
    sys.exit(main())
