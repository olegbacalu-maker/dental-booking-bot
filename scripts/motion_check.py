# -*- coding: utf-8 -*-
"""Стенд движения в Edge: оно есть, где задумано, и нет, где не должно; `--pair` — пары, `--styles` — стили."""
from __future__ import annotations

import argparse
import contextlib
import inspect
import json
import os
import pathlib
import shutil
import sys
import sqlite3
import tempfile
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import harness  # noqa: E402
from harness import BOT, TZ, Client, Server, new_patient  # noqa: E402
from test_plink import _license as plink_license  # noqa: E402
from test_sms import KEY_ENV, TICK as SMS_TICK, TOKEN as SMS_TOKEN  # noqa: E402
from odo_shots import CDP, Page, login_cookie, start_edge  # noqa: E402

SIZE = (1366, 768)
LIVE_S = 12            # период опроса живого канала (services/live.ts › LIVE_MS)
EDGE_MIN = 15          # шаг стартов «Primul loc liber» (eng.OFFER_STEP): на его границе конверт меняется законно
SCENARIOS = ("idle", "dialog", "status", "menu", "toast", "reduce", "leave", "close", "move", "stats", "print", "plan", "licente",
             "noutati",
             "tile", "event", "agenda", "focus", "tarife", "picker", "pimport", "patient", "answer", "nextvisit", "nextvisit-busy", "wa", "wa-noaddr", "notices-row", "bell",
             "list-book",
             "wl-tick", "wl-section", "wl-muta", "wl-screen", "wl-sms", "sms-accept", "late", "row")
STYLE_SCENARIOS = ("dialog", "status", "menu", "toast", "close", "reduce")

# Замеры в странице: кадры, изменения узлов, сеть, сдвиги раскладки, запуски
# анимаций и переходов. Код программы не трогается — всё вводится по CDP.
# Повестка у человека, который её не трогал, свёрнута (память блока `dp_fold:agenda`
# пуста), а сценарии жмут кнопки шага и вкладки потока внутри неё. Стенд открывает её
# так же, как открыл бы человек и как это запомнил бы компьютер, — до первого кадра.
OPEN_AGENDA = "try { localStorage.setItem('dp_fold:agenda', '1') } catch (e) {}"

INSTR = r"""(() => {
  if (window.__mc) return 1;
  const M = window.__mc = { frames: [], samples: [], muts: [], res: [], shifts: [], runs: [], ends: [], waapi: [], img: null,
    on: false, sample: null, cut: -1 };
  const sel = (n) => {
    if (!n) return 'null';
    if (n.nodeType === 3) return '#text<' + (n.parentElement ? sel(n.parentElement) : '') + '>';
    if (n.nodeType !== 1) return n.nodeName;
    let s = n.tagName.toLowerCase();
    if (n.id) s += '#' + n.id;
    const c = (typeof n.className === 'string' ? n.className : '').trim();
    if (c) s += '.' + c.split(/\s+/).join('.');
    return s.slice(0, 80);
  };
  M.reset = () => { M.frames = []; M.samples = []; M.muts = []; M.res = []; M.shifts = []; M.runs = []; M.ends = [];
    M.waapi = []; M.cut = -1; M.on = true; };
  // съёмка включается раньше, чем приходит щелчок: `cut` — сколько кадров успело до него
  const hit = (e) => { if (M.on && e.isTrusted && M.cut < 0) M.cut = M.samples.length; };
  window.addEventListener('click', hit, true);
  window.addEventListener('contextmenu', hit, true);
  // Web Animations блоков визита (метка `tile`): у них нет событий запуска — считаем вызовы
  const animate = Element.prototype.animate;
  Element.prototype.animate = function (frames, opts) {
    if (M.on && opts && opts.id === 'tile') { const t = this.closest('.gappt');
      M.waapi.push({ appt: t ? t.dataset.appt || '' : '', props: Object.keys(frames[0] || {}).sort().join('+') }); }
    return animate.call(this, frames, opts);
  };
  // картинка переноса: что блок отдал браузеру под курсор
  const setImg = DataTransfer.prototype.setDragImage;
  DataTransfer.prototype.setDragImage = function (el, x, y) {
    const copy = el.querySelector('.gappt');
    M.img = { cls: el.className, x, y, w: el.offsetWidth, h: el.offsetHeight, rot: copy ? getComputedStyle(copy).rotate : '' };
    return setImg.call(this, el, x, y);
  };
  const dur = (e) => {
    try {
      const all = e.target.getAnimations({ subtree: false }).concat(
        e.pseudoElement ? document.getAnimations().filter((a) => a.effect && a.effect.target === e.target
          && a.effect.pseudoElement === e.pseudoElement) : []);
      const mine = all.filter((a) => (a.animationName || a.transitionProperty) === (e.animationName || e.propertyName));
      return mine.length ? Math.max(...mine.map((a) => Number(a.effect.getComputedTiming().duration) || 0)) : -1;
    } catch (x) { return -1; }
  };
  const run = (kind) => (e) => { if (M.on) M.runs.push({ kind, name: e.animationName || e.propertyName,
    target: sel(e.target), pseudo: e.pseudoElement || '', dur: dur(e), off: !!e.target.disabled }); };
  document.addEventListener('animationstart', run('animation'), true);
  document.addEventListener('animationiteration', run('iteration'), true);
  document.addEventListener('transitionrun', run('transition'), true);
  // доигранный переход: у узла, снятого посреди перехода, события конца нет
  document.addEventListener('transitionend', (e) => { if (M.on) M.ends.push({ name: e.propertyName,
    target: sel(e.target), pseudo: e.pseudoElement || '' }); }, true);
  const watch = () => new MutationObserver((recs) => {
    if (!M.on) return;
    for (const r of recs) {
      const now = r.type === 'attributes' ? String(r.target.getAttribute(r.attributeName)) : '';
      // перемер ступеней блоков раз в минуту переписывает класс тем же значением — не изменение
      if (r.type === 'attributes' && String(r.oldValue) === now) continue;
      M.muts.push(sel(r.target) + (r.attributeName ? ' @' + r.attributeName : ''));
    }
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true,
    characterData: true, attributeOldValue: true });
  if (document.documentElement) watch(); else document.addEventListener('readystatechange', watch, { once: true });
  const loop = () => {
    if (M.on) {
      M.frames.push(performance.now());
      if (M.sample) { try { M.samples.push(M.sample()); } catch (e) { /* узла ещё нет */ } }
    }
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
  new PerformanceObserver((l) => { if (!M.on) return; for (const e of l.getEntries())
    M.res.push({ name: e.name.replace(location.origin, ''), status: e.responseStatus });
  }).observe({ type: 'resource', buffered: false });
  try { new PerformanceObserver((l) => { if (!M.on) return; for (const e of l.getEntries())
    M.shifts.push(Math.round(e.value * 10000) / 10000);
  }).observe({ type: 'layout-shift', buffered: false }); } catch (e) { /* движок без layout-shift */ }
  return 1;
})()"""

# Блок — НЕ завершённый: сценарии статуса доводят записи до «Finalizat», а у
# закрытого визита карандаша смены процедуры нет (режим --styles ходит по кругу).
BLOCK = "document.querySelector('.gappt:not(.gnote):not(.done)')"
STEP = "document.querySelector('.ag-l .ag-i .ag-next')"
WAIT_BTN = ("Array.from(document.querySelectorAll('.ag-l .ag-i .ag-next'))"
            ".filter((b) => b.textContent.trim() === 'A venit')[{i}]")
DLG = ("() => { const d = document.querySelector('dialog[open]'); if (!d) return null;"
       " return [Number(getComputedStyle(d).opacity), d.offsetHeight, !!d.querySelector('button.dp-card-pen')]; }")

# Окна плана лечения в фише. Место и высота — раскладкой (`offset*`): прямоугольник
# экрана видит и transform перехода появления, а он раскладку не двигает.
TPL = "document.querySelector('dialog.dp-plan-tpl:not(.save)')"
BOX = ("() => {{ const d = {dlg}; return d ? [d.offsetTop, d.offsetHeight, d.open,"
       " Number(getComputedStyle(d).opacity)] : null; }}")
BY_TEXT = "Array.from(document.querySelectorAll('{sel}')).find((b) => b.textContent.includes('{text}'))"
# Свои фиши и записи сценариев patient и answer: имена не встречаются в засеве других сценариев, и
# что выберет поиск или что останется «programată», не зависит ни от часа, ни от соседей по прогону.
PICK_NAMES = ("Alegerescu Fisa 1", "Alegerescu Fisa 2", "Alegerescu Fisa 3")
PICK_PHONE = "069775101"            # телефон первой из PICK_NAMES
ANSWER_NAMES = ("Raspunsescu Vin", "Raspunsescu Refuz", "Raspunsescu Tarziu")
# свои записи сценариев nextvisit и wa: имя и телефон фиши
NEXT_OWN = ("Urmatorescu Vizita", "069775301")
WA_OWN = ("Mesajescu Copie", "069775401")
BUSY_OWN = ("Ocupatescu Viitor", "069775501")
NOADDR_OWN = ("Faradresescu Mesaj", "069775601")
# сценарий notices-row: сервер с токеном оболочки — строка «Notificări Windows» есть только при нём
SHELL_TOKEN = "motioncheck" + "0" * 24
SHELL_HDR = {"X-DentPilot-Shell": SHELL_TOKEN}
NROW = "Array.from(document.querySelectorAll('table.set th')).find((x) => x.textContent.trim() === 'Notificări Windows')"
# сценарий bell: версия — подставной адрес проверки (`update._check`), ответы — строками базы
BELL_UPD = {"DENTART_FAKE_UPDATE_URL": "http://127.0.0.1:9/DentPilot-Setup-9.9.9.zip"}
BELL_RECTS = ("(() => { const q = (s) => { const e = document.querySelector(s); if (!e) return null;"
              " const r = e.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round); };"
              " return JSON.stringify([q('.top .newbtn'), q('.top .dp-bell'), q('.top .who'), q('.top form.searchf')]); })()")
BELL_N = "(() => { const n = document.querySelector('.top .dp-bell .dp-bell-n'); return n ? n.textContent : ''; })()"
BELL_POLL = "window.dispatchEvent(new Event('focus')); 1"
BELL_N_SEED = 12                    # своих визитов сценария bell
# Шаблоны засева: с зубом и без, короткий и длиннее окна — высота окна от них не зависит.
PLAN_TPLS = [
    {"name": "Proba canal", "note": "pentru molari", "rows": [
        {"procedure": "Consultație de probă", "tooth": False, "price": 200},
        {"procedure": "Tratament de canal de probă", "tooth": True, "price": 1500},
        {"procedure": "Bont de probă", "tooth": True, "price": 3000},
        {"procedure": "Coroană de probă", "tooth": True, "price": 4500}]},
    {"name": "Proba igienă", "rows": [{"procedure": "Igienizare de probă", "tooth": False, "price": 900}]},
    {"name": "Proba lungă", "rows": [{"procedure": f"Procedură de probă {i}", "tooth": True, "price": 100 * i}
                                      for i in range(1, 15)]},
]

# сценарий licente: «Despre» есть только в окне программы — страница видит подставную оболочку
LIC_SHELL = "window.dpShell = { v: 1, version: '0.0.0', send() {} };"
LIC = "document.querySelector('dialog.dp-oss')"
LIC_BOX = ("() => { const d = " + LIC + "; if (!d) return null;"
           " const at = (s) => { const e = d.querySelector(s); return e ? [e.offsetLeft, e.offsetTop, e.offsetWidth, e.clientWidth, e.offsetHeight] : 0; };"
           " return [d.offsetTop, d.offsetHeight, d.open, Number(getComputedStyle(d).opacity),"
           " JSON.stringify([d.offsetLeft, d.offsetWidth, at('.dp-oss-two'), at('.dp-oss-side input'), at('.dp-oss-list')]),"
           " d.querySelectorAll('.dp-oss-list button').length, (d.querySelector('.dp-oss-text pre') || {}).textContent ? 1 : 0]; }")
# сценарий noutati: «Ajutor › Ce e nou în DentPilot» — тоже только в окне программы, та же подставная оболочка
NOU = "document.querySelector('dialog.dp-nou')"
NOU_BOX = ("() => { const d = " + NOU + "; if (!d) return null;"
           " const at = (s) => { const e = d.querySelector(s); return e ? [e.offsetLeft, e.offsetTop, e.offsetWidth, e.offsetHeight] : 0; };"
           " return [d.offsetTop, d.offsetHeight, d.open, Number(getComputedStyle(d).opacity),"
           " JSON.stringify([d.offsetLeft, d.offsetWidth, at('.dp-nou-two'), at('.dp-nou-side'), at('.dp-nou-foot')]),"
           " d.querySelectorAll('.dp-nou-side button').length, d.querySelectorAll('.dp-nou-pane .dp-nou-it').length]; }")


# имя блока — текст строки имени (фамилия `.gsn`, остальное `.gfn`) без меток и значков;
# с карандашом бланков или фактами имя вложено в `.vf-nm`
NAME_JS = ("(() => {{ const b = {tile}.querySelector('b'); const n = b.querySelector(':scope > .vf-nm') || b;"
           " return Array.from(n.childNodes).filter((x) => x.nodeType === 3 || (x.nodeType === 1 && x.matches('.gsn, .gfn')))"
           ".map((x) => x.textContent).join('').trim() }})()")


class Own(NamedTuple):
    """Свой засев: фамилия — первое слово имени каждой фиши и записи, семь цифр — начало каждого
    телефона (ещё две цифры — номер по порядку, до 99)."""
    prefix: str
    phones: str


# Общий засев `seed` («Proba Miscare N»): его берут только сценарии LEGACY.
COMMON = Own("Proba", "0697700")
# Сценарии, написанные до правила «у каждого свой засев»: меряют блоки общего засева. Список не
# растёт — новый сценарий заводит свой засев (OWN) или не сеет ничего (SEEDLESS).
LEGACY = ("idle", "dialog", "status", "menu", "toast", "reduce", "leave", "close", "move", "stats", "print", "plan",
          "tile", "event", "agenda", "focus", "tarife", "picker", "pimport")
SEEDLESS = ("notices-row", "sms-accept", "licente", "noutati", "row")
# Семья сценариев делит один засев на сервер (места «Vrea mai devreme» — одни на все четыре).
FAMILIES = {"wl": ("wl-tick", "wl-section", "wl-muta", "wl-screen")}
# Свои засевы по семьям (сценарий без семьи — сам себе семья); первый — тот, что даёт `Run.own(семья)`.
OWN: dict[str, tuple[Own, ...]] = {
    "patient": (Own("Alegerescu", "0697751"),),
    "answer": (Own("Raspunsescu", "0697752"),),
    "nextvisit": (Own("Urmatorescu", "0697753"),),
    "wa": (Own("Mesajescu", "0697754"),),
    "nextvisit-busy": (Own("Ocupatescu", "0697755"),),
    "wa-noaddr": (Own("Faradresescu", "0697756"),),
    # свои записи руками через `own_appt` (LEAVE_OWN, CROSS_OWN в их блоке): своя фамилия и свой диапазон
    "nextvisit-leave": (Own("Plecatescu", "0697757"),),
    "nextvisit-cross": (Own("Crucescu", "0697758"),),
    "bell": (Own("Clopotelescu", "0697790"),),
    "wl": (Own("Elibereaza", "0697782"), Own("Doritorescu", "0697781"), Own("Fereastra", "0697783")),
    "wl-sms": (Own("Locsmsescu", "0697786"),),
    "list-book": (Own("Listaescu", "0697759"),),
    "late": (Own("Intarziescu", "0697760"),),
}
# Отказ записи, после которого помощник засева пробует следующий старт: место занято или вне часов.
SLOT_TAKEN = ("conflict", "outside", "outside_doc")


def family(name: str) -> str:
    return next((f for f, members in FAMILIES.items() if name in members), name)


# Чем сценарий берёт чужое вместо своего: (образец в исходнике, что это значит).
BORROWED = (
    (re.escape(COMMON.prefix + " Miscare"), "берёт общий засев («Proba Miscare N», `seed`)"),
    (r"querySelector\(\s*['\"]\.gappt(\[data-st=[^\]]*\])?['\"]\s*\)", "берёт первый блок сетки, а не свою запись"),
    (r"querySelectorAll\(\s*['\"]\.gappt[^'\"]*['\"]\s*\)\s*\[\s*0\s*\]", "берёт первый блок сетки, а не свою запись"),
    (r"\[\s*['\"]rows['\"]\s*\]\s*\[\s*0\s*\]|\brows\s*\[\s*0\s*\]", "берёт первую строку поиска, а не свою фишу"),
    (r"\.dp-pick-[a-z]+['\"]\s*\)\s*(\[\s*0\s*\])?\s*\.click|querySelectorAll\([^)]*dp-pick[^)]*\)\s*\[\s*0\s*\]",
     "берёт первую строку списка фиш, а не свою"),
)
SEEDING = re.compile(r"/api/schedule/appointments['\"]|/api/patients['\"]|new_patient\(")


def scenario_code(name: str) -> dict[str, str]:
    """Исходники сценария: его метод и методы его семьи и его имени (`bell_*`, `wl_*`, `answer_*`)."""
    meth = name.replace("-", "_")
    heads = {meth + "_", family(name).replace("-", "_") + "_"}
    out = {}
    for attr, fn in vars(Run).items():
        if callable(fn) and (attr == meth or any(attr.startswith(h) for h in heads)):
            out[attr] = inspect.getsource(fn)
    return out


def check_seeds() -> list[str]:
    """Правило засева, проверенное до Edge и до серверов: что нарушено — словами; пусто — всё в порядке.

    У каждого нового сценария свой засев (`OWN`, помощник `Seed`) или нет засева вовсе (`SEEDLESS`):
    общий засев к его очереди съеден соседями, а «первая строка» зависит от их порядка и от часа — так
    сценарии краснели не своей виной и чинились заново в каждой сессии."""
    bad = []
    for name in SCENARIOS:
        if name in LEGACY:
            continue
        fam = family(name)
        if name not in SEEDLESS and fam not in OWN:
            bad.append(f"сценарий {name}: нет своего засева — строка в OWN (или в SEEDLESS, если он ничего не сеет)")
        if not scenario_code(name):
            bad.append(f"сценарий {name}: в Run нет метода {name.replace('-', '_')}")
        for attr, code in scenario_code(name).items():
            for pat, what in BORROWED:
                if re.search(pat, code):
                    bad.append(f"сценарий {name} ({attr}): {what}")
            if name in SEEDLESS and SEEDING.search(code):
                bad.append(f"сценарий {name} ({attr}): в SEEDLESS, а заводит записи или фиши — нужна строка в OWN")
    owns = [COMMON] + [o for os_ in OWN.values() for o in os_]
    for key, label in ((lambda o: o.prefix.lower(), "фамилия"), (lambda o: o.phones, "начало телефона")):
        seen: dict[str, int] = {}
        for o in owns:
            seen[key(o)] = seen.get(key(o), 0) + 1
        bad += [f"засев: {label} {k!r} у двух засевов" for k, n in seen.items() if n > 1]
    bad += [f"засев {o.prefix}: начало телефона {o.phones!r} — не семь цифр «0697…»" for o in owns
            if not (len(o.phones) == 7 and o.phones.isdigit() and o.phones.startswith("0697"))]
    bad += [f"засев {o.prefix}: фамилия — одно слово с заглавной" for o in owns
            if not re.fullmatch(r"[A-Z][a-z]+", o.prefix)]
    bad += [f"LEGACY: {n} — не сценарий стенда" for n in LEGACY if n not in SCENARIOS]
    return bad


# Блок визита по номеру записи и раскладка всех блоков (место, размер, ступень сжатия) —
# то, что движение блока менять не вправе: высоту читает перемер ступеней.
TILE = "document.querySelector('.gappt[data-appt=\"{id}\"]')"
LAYOUT = ("JSON.stringify(Object.fromEntries(Array.from(document.querySelectorAll('.gappt')).map((a) => [a.dataset.appt,"
          " [a.className.replace(/ ?(fresh|moved|done)\\b/g, '').trim(), a.offsetTop, a.offsetLeft, a.offsetWidth,"
          " a.offsetHeight, a.scrollHeight, a.clientHeight]])))")
# Только место и размер: слово статуса на блоке законно меняет ступень сжатия.
PLACE = ("JSON.stringify(Object.fromEntries(Array.from(document.querySelectorAll('.gappt')).map((a) => [a.dataset.appt,"
         " [a.offsetTop, a.offsetLeft, a.offsetWidth, a.offsetHeight]])))")
# Подъём блока и пометка наведения по кадрам.
LIFT = ("() => {{ const t = {tile}; const v = getComputedStyle(t).translate;"
        " return [v === 'none' ? 0 : parseFloat(v.split(' ')[1] || '0'), t.hasAttribute('data-hov') ? 1 : 0]; }}")
# Кнопка одонтограммы блока: прозрачность, ловит ли мышь, нарисована ли.
TOOTH = ("() => {{ const l = {tile}.querySelector('.apact'); if (!l) return null; const s = getComputedStyle(l);"
         " return [Number(s.opacity), s.pointerEvents === 'none' ? 0 : 1, s.display === 'none' ? 0 : 1]; }}")
# Окно на экране (открытое или гаснущее; окно подтверждения стоит в дереве всегда): масштаб
# по экрану, прозрачность, открыто ли, и масштаб, к которому ведёт переход transform, — он
# известен с первого кадра закрытия, а промежуточных кадров у headless-Edge на ступень один-три;
# так же — масштаб, с которого окно растёт (первый кадр его Web-анимации).
WIN = ("() => { const d = Array.from(document.querySelectorAll('dialog:not(.dp-ask)'))"
       ".find((x) => x.open || getComputedStyle(x).display !== 'none'); if (!d) return null;"
       " const cs = getComputedStyle(d); const a = (t) => (t === 'none' ? 1 : new DOMMatrix(t).a);"
       " const tr = d.getAnimations().find((x) => x.transitionProperty === 'transform');"
       " const to = tr ? tr.effect.getKeyframes().slice(-1)[0].transform : '';"
       " const up = d.getAnimations().find((x) => !x.transitionProperty && !x.animationName);"
       " const from = up ? up.effect.getKeyframes()[0].transform : '';"
       " return [Math.round(a(cs.transform) * 1000) / 1000, Number(cs.opacity), d.open ? 1 : 0,"
       " to ? Math.round(a(to) * 1000) / 1000 : null, from ? Math.round(a(from) * 1000) / 1000 : null]; }")
# Пока плитка в руке: полки нет, кнопка «De mutat» зовёт бросить, а у видимого низа сетки под курсором — сетка.
# Прежняя полка (60 px во всю ширину сетки) закрывала от 60 000 px².
AIM_COVER = 12000
AIM_JS = ("(() => { const g = document.querySelector('.gridbody').getBoundingClientRect();"
          " const c = document.querySelector('.dp-tray-chip.aim'); const r = c ? c.getBoundingClientRect() : null;"
          " const bar = document.querySelector('.grow-bar'); const low = Math.min(g.bottom, innerHeight - (bar ? bar.offsetHeight : 0)) - 6;"
          " const el = document.elementFromPoint(g.left + 90, low);"
          " const w = r ? Math.max(0, Math.min(r.right, g.right) - Math.max(r.left, g.left)) : 0;"
          " const h = r ? Math.max(0, Math.min(r.bottom, g.bottom) - Math.max(r.top, g.top)) : 0;"
          " return JSON.stringify({ shelf: !!document.querySelector('.dp-tray'), aim: !!r && r.height >= 22 && r.width > 100,"
          " cover: Math.round(w * h), low: !!el && !!el.closest('.gridbody') && !el.closest('.dp-tray-chip') }) })()")
# Что видит обработчик блока в миг хвата: сдвиг блока от места раскладки, пометки канвы и источника.
GRAB = ("window.__ds = null; document.addEventListener('dragstart', (e) => { const t = e.target.closest('.gappt');"
        " const r = t.getBoundingClientRect(); let top = 0, n = t;"
        " while (n && !n.classList.contains('gridbody')) { top += n.offsetTop; n = n.offsetParent; }"
        " const g = document.querySelector('.gridbody');"
        " window.__ds = { dy: Math.round((r.top - (g.getBoundingClientRect().top + top)) * 100) / 100,"
        " h: Math.round(r.height * 100) / 100, lh: t.offsetHeight, dragging: g.hasAttribute('data-dragging') }; }, { once: true }); 1")

# Что считается НОВЫМ движением первой волны (сценарий reduce): цель и свойство.
# Наведение и фокус старых правил сюда не входят — их гасит прежний блок под `.anim`.
NEW = (
    ("dialog", ("opacity", "transform")),
    (".dp-cmenu", ("opacity", "transform")),
    (".fl-list", ("opacity",)), (".fl-empty", ("opacity",)),
    (".banner", ("dp-toast",)),
    (".side", ("width", "flex-basis")),
    ("", ("dp-moved", "dp-moved-g")),
    # блок визита отвечает на курсор и на событие: под «без движения» не играет ничего из этого
    ("", ("g-flash", "g-sweep", "g-beat", "g-flip", "g-droppulse", "dp-draw", "dp-pop", "dp-shake")),
    # ответ пациента ссылкой (Premium 2а): галочка на блоке
    ("", ("dp-vin",)),
    (".stat", ("background-color", "color")), (".pl-badge", ("background-color", "color")),
    (".gappt", ("background-color", "opacity", "translate", "scale", "box-shadow")),
    (".ag-i", ("border-left-color", "border-top-color", "opacity")),
    ("b", ("color",)),
)


def is_new(r: dict) -> bool:
    if r["dur"] == 0:
        return False            # ступенька без длительности — не движение
    tag, *classes = r["target"].split("#")[0].split(".")
    for who, props in NEW:
        hit = not who or (who[1:] in classes if who.startswith(".") else who == tag)
        if hit and r["name"] in props:
            return True
    return r["off"] and r["name"] == "opacity"     # затухание выключенной кнопки


# Слово чипа — по надписи, которую видит человек: класс у «fără link» и «Nu s-a copiat» один.
WA_SAID = ("(w) => { const t = Array.from(w.children).filter((c) => getComputedStyle(c).visibility === 'visible')"
           ".map((c) => c.textContent.trim()).join('|');"
           " return {'Copiat — lipiți în WhatsApp': 'ok', 'Copiat fără link': 'bare', 'Nu s-a copiat': 'fail',"
           " 'Copiază pentru WhatsApp': w.disabled ? 'off' : 'on'}[t] ?? t; }")
# ответ программы «ссылка есть»: живого сервера ссылок у стенда нет
WA_LINKED = ("(() => { const real = window.fetch; window.fetch = (u, o) => /\\/appointments\\/\\d+\\/link$/.test(String(u))"
             " ? Promise.resolve(new Response(JSON.stringify({ok: true, code: 'ok', tone: 'ok', text: '',"
             " data: {link: true, why: '', text: 'Proba https://exemplu.test/v/1', lang: 'ro'}}),"
             " {status: 200, headers: {'Content-Type': 'application/json'}})) : real(u, o); return 1; })()")


class Run:
    """Одна страница главной на одном сервере; собирает утверждения."""

    def __init__(self, cdp: CDP, url: str, label: str, client: Client, day: str):
        self.cdp, self.url, self.label = cdp, url, label
        self.client, self.day = client, day
        self.page = Page(cdp, url)
        self.bad: list[str] = []
        self.n = 0
        self.pid = 0            # фиша с планом лечения (сценарий plan)
        self.listed = ""        # услуга прайса с ценой одним числом
        self.price_dir: pathlib.Path | None = None     # куда класть файл импорта (сценарий tarife)
        self.round = 0          # проход сценария tarife: имена файла и категории свои у каждого стиля
        self.data_dir: pathlib.Path | None = None      # папка данных сервера (сценарий answer пишет ответ в базу)
        self.bell_ids: list[int] = []                   # свои визиты сценария bell (`bell_seed`)
        self.clinic: pathlib.Path | None = None         # clinic.json сервера (часы клиники)
        self.wl: dict = {}      # засев «Vrea mai devreme» (seed_wait)
        self.seeds: dict[tuple[str, str], Seed] = {}   # свои засевы сценариев на этом сервере (`own`)
        self.bot: pathlib.Path | None = None            # дерево сервера (у пары — копия со сломанным правилом)
        self.style = ""                                  # стиль прохода (`--styles`); пусто — как сохранён

    def own(self, fam: str, prefix: str = "") -> "Seed":
        """Свой засев семьи сценариев `fam` на этом сервере (один на сервер: живёт через все стили);
        `prefix` — второй и следующие засевы семьи из OWN."""
        owns = OWN.get(fam)
        if not owns:
            raise SystemExit(f"стенд: у семьи сценариев {fam!r} нет своего засева в OWN")
        own = next((o for o in owns if o.prefix == prefix), None) if prefix else owns[0]
        if own is None:
            raise SystemExit(f"стенд: у семьи {fam!r} нет засева {prefix!r} в OWN")
        key = (fam, own.prefix)
        if key not in self.seeds:
            self.seeds[key] = Seed(self, fam, own)
        return self.seeds[key]

    def ok(self, cond: bool, text: str) -> None:
        self.n += 1
        if not cond:
            self.bad.append(text)
        print(f"  {'OK ' if cond else 'RED'} {text}")

    def js(self, expr: str):
        return self.page.js(expr)

    loaded: datetime | None = None

    def home(self) -> None:
        self.loaded = datetime.now(TZ)
        self.cdp.cmd("Network.setCookie", name="admin_auth", value=login_cookie(self.url), url=self.url + "/")
        self.page.size(*SIZE)
        self.page.go("/admin")
        time.sleep(1.2)

    def tap(self, finder: str, wait: float, sample: str = "", button: str = "left", *, scroll: bool = True,
            before: bool = False, after: bool = False) -> dict:
        """Настоящий щелчок и всё за `wait` секунд; `after=True` — кадры только после него (не дошёл — кадров нет)."""
        # где мерят место на экране, прокрутка стенда сама сдвинула бы страницу: там `scroll=False`
        if scroll:
            self.js(f"(() => {{ const el = {finder}; if (el) el.scrollIntoView({{block: 'center'}}); }})()")
        time.sleep(0.3)
        x, y = self.page.center(finder)
        m = self.cdp.cmd
        m("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        time.sleep(0.35)                 # наведение доиграло свои переходы
        # React отрисовывает щелчок раньше первого кадра выборки: `before` снимает кадр до щелчка
        first = " __mc.samples.push(__mc.sample());" if before and sample else ""
        self.js(f"__mc.sample = {sample or 'null'}; __mc.reset();{first} 1")
        m("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button=button, clickCount=1)
        m("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button=button, clickCount=1)
        self.cdp.drain(wait)
        d = self.take()
        if after:
            d["samples"] = d["samples"][d["cut"]:] if d["cut"] >= 0 else []
        return d

    def take(self) -> dict:
        return json.loads(self.js("(() => { __mc.on = false; return JSON.stringify({samples: __mc.samples,"
                                  " muts: __mc.muts, res: __mc.res, shifts: __mc.shifts, runs: __mc.runs, ends: __mc.ends,"
                                  " waapi: __mc.waapi, cut: __mc.cut,"
                                  " frames: __mc.frames.length}) })()"))

    def esc(self) -> None:
        self.page.key("Escape")

    # ---------- сценарии ----------

    def idle(self, polls: int) -> None:
        span = polls * LIVE_S + 3
        now = datetime.now(TZ)
        ago = (now.minute % EDGE_MIN) * 60 + now.second + now.microsecond / 1e6
        left = EDGE_MIN * 60 - ago
        if left < span + 5:
            print(f"  … до границы четверти часа {int(left)} с — жду её: на ней сервер законно меняет конверт")
            time.sleep(left + 3)
            self.home()
        elif self.loaded and now - timedelta(seconds=ago) >= self.loaded:
            # страница открыта до границы: первый опрос после неё законно принесёт новый конверт
            print(f"  … граница четверти часа прошла {int(ago)} с назад, страница старше — открываю заново")
            time.sleep(max(0.0, 3 - ago))
            self.home()
        self.js("__mc.sample = null; __mc.reset(); 1")
        self.cdp.drain(span)
        d = self.take()
        live = [r["status"] for r in d["res"] if "/schedule/live" in r["name"]]
        self.ok(len(live) >= polls and all(s == 204 for s in live),
                f"покой: опросов {len(live)}, все 204 «не менялось»: {live}")
        self.ok(not d["runs"], f"покой: запусков анимаций и переходов {len(d['runs'])}"
                + (f" — {[r['name'] + ' ' + r['target'] for r in d['runs'][:4]]}" if d["runs"] else ""))
        noise = [m for m in d["muts"] if "sf_clock" not in m and "nowline" not in m]
        self.ok(not noise, f"покой: изменившихся узлов {len(noise)}" + (f" — {noise[:4]}" if noise else ""))
        waapi = self.js("document.getAnimations().filter((a) => a.playState === 'running').length")
        self.ok(waapi == 0, f"покой: идущих анимаций (и Web Animations — смыкание, переезд) {waapi}")

    def dialog(self) -> None:
        step = self.js("getComputedStyle(document.documentElement).getPropertyValue('--dur-fast').trim()")
        want = float(step.rstrip("s")) * (1 if step.endswith("ms") else 1000) if step else -1
        d = self.tap(BLOCK, 0.9, DLG)
        seen = [s for s in d["samples"] if s]
        ops = [s[0] for s in seen]
        self.ok(bool(ops) and ops[0] < 0.2 and ops[-1] == 1 and ops == sorted(ops),
                f"окно: прозрачность по кадрам растёт от нуля до единицы ({ops[:1]} … {ops[-1:]}, кадров {len(ops)})")
        mine = [r for r in d["runs"] if r["target"].startswith("dialog") and r["name"] == "opacity" and not r["pseudo"]]
        self.ok(len(mine) == 1 and abs(mine[0]["dur"] - want) < 1,
                f"окно: переход прозрачности один и длится ступень --dur-fast ({step}): {[r['dur'] for r in mine]} мс")
        back = [r for r in d["runs"] if r["target"].startswith("dialog") and r["pseudo"] == "::backdrop"]
        self.ok(bool(back), "окно: затемнение темнеет переходом вместе с окном")
        self.ok(len({s[1] for s in seen}) == 1 and any(s[2] for s in seen),
                f"окно: карандаш пришёл и высоту окна не изменил ({sorted({s[1] for s in seen})})")
        self.ok(not d["shifts"], f"окно: сдвигов раскладки после открытия нет ({d['shifts']})")
        self.ok(self.js("(() => { const d = document.querySelector('dialog[open]'); const r = d.getBoundingClientRect();"
                        " return d.contains(document.elementFromPoint(r.left + r.width / 2, r.top + 20)); })()"),
                "окно: под курсором — само окно, а не слой поверх (кликабельно)")
        self.esc()
        time.sleep(0.3)

    def status(self) -> None:
        look = ("() => { const bs = Array.from(document.querySelectorAll('.ag-next, .dk-btn, .dp-free-btn'));"
                " return [Math.min(...bs.map((b) => Number(getComputedStyle(b).opacity))),"
                " bs.filter((b) => b.disabled).length, bs.length]; }")
        self.cdp.cmd("Emulation.setCPUThrottlingRate", rate=4)
        time.sleep(0.3)
        try:
            before = self.js(f"({look})()[0]")
            d = self.tap(STEP, 1.8, look)
        finally:
            self.cdp.cmd("Emulation.setCPUThrottlingRate", rate=1)
        posts = [r for r in d["res"] if "/status" in r["name"]]
        self.ok(len(posts) == 1 and posts[0]["status"] == 200, f"статус: одна команда, ответ 200 ({[r['status'] for r in posts]})")
        self.ok(any(s[1] == s[2] and s[2] > 1 for s in d["samples"]),
                "статус: на время команды кнопки шага выключены все (защита от второго щелчка цела)")
        lows = sorted({s[0] for s in d["samples"]})
        self.ok(lows == [before], f"статус: вид кнопок не менялся ни на одном кадре (прозрачность {lows}, до щелчка {before})")
        time.sleep(1.6)                  # пометка сменившегося статуса доиграла

    def menu(self) -> None:
        d = self.tap(BLOCK, 0.6, "() => { const m = document.querySelector('.dp-cmenu');"
                     " return m ? Number(getComputedStyle(m).opacity) : null; }", button="right")
        ops = [s for s in d["samples"] if s is not None]
        self.ok(bool(ops) and ops[0] < 0.3 and ops[-1] == 1 and ops == sorted(ops),
                f"меню: проявляется по кадрам ({ops[:1]} … {ops[-1:]}, кадров {len(ops)})")
        self.esc()
        time.sleep(0.3)

    def toast(self) -> None:
        if self.js("document.documentElement.classList.contains('anim')"):
            self.tap(STEP, 1.8)          # первое изменение дня снимает `anim` — как у стойки
            time.sleep(1.6)
        self.ok(not self.js("document.documentElement.classList.contains('anim')"),
                "ответ: класс anim к этому времени снят (первым изменением дня)")
        self.tap(BLOCK, 0.9)
        self.js("(() => { const t = document.querySelector('dialog[open] textarea');"
                " Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(t, 'de sunat înapoi ' + Date.now());"
                " t.dispatchEvent(new Event('input', { bubbles: true })); return 1 })()")
        time.sleep(0.3)
        d = self.tap("Array.from(document.querySelectorAll('dialog[open] button')).find((b) => b.textContent.includes('Salvează'))",
                     1.2, "() => { const b = document.querySelector('.toastbox .banner');"
                          " return b ? [Number(getComputedStyle(b).opacity), Math.round(b.getBoundingClientRect().top)] : null; }")
        seen = [s for s in d["samples"] if s]
        self.ok(bool(seen) and seen[0][0] < 0.5 and seen[-1][0] == 1 and seen[0][1] > seen[-1][1],
                "ответ: плашка въезжает — прозрачность и место меняются по кадрам "
                + (f"({seen[0]} → {seen[-1]})" if seen else "(плашки нет)"))
        if self.js("!!document.querySelector('.toastbox .t-x')"):
            self.js("document.querySelector('.toastbox .t-x').click()")

    def tooth_modes(self, tile: str, aid: str, base: str, mine) -> None:
        """Кнопка одонтограммы блока: «при наведении» всплывает ступенью и гаснет, «всегда» стоит; место блоков то же."""
        x, y, w, h = self.rect(tile)
        see = TOOTH.format(tile=tile)

        def over() -> dict:
            self.move_to(5, 5)
            time.sleep(0.5)
            self.js(f"__mc.sample = {see}; __mc.reset(); __mc.samples.push(__mc.sample()); 1")
            self.move_to(x + w * 0.3, y + h * 0.4)
            self.cdp.drain(0.8)
            return self.take()

        def ran(d: dict) -> list[float]:
            return [r["dur"] for r in d["runs"] if ".apact" in r["target"] and r["name"] == "opacity"]

        self.ok(self.js("document.documentElement.dataset.odo") == "hover", "зубчик: у клиники без выбора — при наведении")
        d = over()
        ops = [s[0] for s in d["samples"] if s]
        self.ok(bool(ops) and d["samples"][0] == [0, 0, 1], f"зубчик: до наведения не виден и мышь не ловит ({d['samples'][:1]})")
        self.ok(bool(ops) and d["samples"][-1] == [1, 1, 1] and all(p <= q for p, q in zip(ops, ops[1:])),
                f"зубчик: при наведении виден и ловит мышь ({d['samples'][-1:]})")
        self.ok(len(ran(d)) == 1 and 0 < ran(d)[0] <= 200, f"зубчик: всплывает одной короткой ступенью ({ran(d)} мс)")
        self.ok("rotate" in mine(d, aid), f"зубчик: всплывая, делает свой оборот ({mine(d, aid)})")
        self.ok(self.js(LAYOUT) == base, "зубчик: всплыл — место, размер и ступени всех блоков те же")
        self.move_to(5, 5)
        time.sleep(0.5)
        got = json.loads(self.js(f"JSON.stringify(({see})())"))
        self.ok(got == [0, 0, 1], f"зубчик: курсор ушёл — погас ({got})")
        self.cdp.cmd("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        try:
            d = over()
            self.ok(not ran(d) and d["samples"][-1] == [1, 1, 1],
                    f"зубчик без движения: появляется сразу, без перехода ({ran(d)}, {d['samples'][-1:]})")
        finally:
            self.cdp.cmd("Emulation.setEmulatedMedia", features=[])
        self.js("document.documentElement.dataset.odo = 'on'; 1")
        d = over()
        self.ok(d["samples"][0] == [1, 1, 1] and "rotate" in mine(d, aid),
                f"зубчик «всегда»: виден до наведения, оборот цел ({d['samples'][:1]}, {mine(d, aid)})")
        self.js("document.documentElement.dataset.odo = 'hover'; 1")
        self.move_to(5, 5)
        time.sleep(0.5)

    def reduce(self) -> None:
        if self.js("document.documentElement.classList.contains('anim')"):
            self.tap(STEP, 1.8)          # дальше — как у стойки: `anim` снят, прежний выключатель не работает
            time.sleep(1.6)
        self.cdp.cmd("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        runs: list[dict] = []
        try:
            d = self.tap(BLOCK, 0.6, DLG)
            first = next((s for s in d["samples"] if s), None)
            self.ok(first is not None and first[0] == 1, f"без движения: окно стоит целиком с первого кадра ({first})")
            runs += d["runs"]
            self.esc()
            time.sleep(0.2)
            d = self.tap(BLOCK, 0.5, "() => { const m = document.querySelector('.dp-cmenu');"
                         " return m ? Number(getComputedStyle(m).opacity) : null; }", button="right")
            first = next((s for s in d["samples"] if s is not None), None)
            self.ok(first == 1, f"без движения: меню стоит целиком с первого кадра ({first})")
            runs += d["runs"]
            self.esc()
            time.sleep(0.2)
            runs += self.tap("document.querySelectorAll('.fl-tab')[1]", 0.4)["runs"]
            runs += self.tap("document.querySelectorAll('.fl-tab')[0]", 0.4)["runs"]
            d = self.tap(STEP, 2.0, "() => Array.from(document.querySelectorAll('.moved')).filter((el) =>"
                         " / 0px 0px 0px 3px/.test(' ' + getComputedStyle(el).boxShadow)).length")
            runs += d["runs"]
            self.ok(max(d["samples"] or [0]) >= 2,
                    f"без движения: запись со сменившимся статусом помечена кольцом без анимации ({max(d['samples'] or [0])} узла)")
            if self.js("!!document.querySelector('.side .side-fold')"):
                runs += self.tap("document.querySelector('.side .side-fold')", 0.5)["runs"]
                runs += self.tap("document.querySelector('.side .side-fold')", 0.5)["runs"]
            # уход: окно по Esc — сразу из дерева; строка со вкладки — без призрака
            self.tap(BLOCK, 0.5)
            # окно подтверждения стоит в дереве всегда; считается закрытое и ВИДИМОЕ
            d = self.key("Escape", 27, 0.4, "() => Array.from(document.querySelectorAll('dialog:not([open])'))"
                         ".filter((x) => getComputedStyle(x).display !== 'none').length")
            runs += d["runs"]
            self.ok(not any(d["samples"]), "без движения: закрытое окно не видно ни кадра")
            self.tap(WAIT_BTN.format(i=0), 1.2)      # на свежем сервере в «A venit» никого нет
            self.tap("document.querySelectorAll('.fl-tab')[2]", 0.4)
            d = self.tap("document.querySelector('.fl-list .fl-row .dk-btn')", 1.2,
                         "() => document.querySelectorAll('.fl-row.leaving').length")
            runs += d["runs"]
            self.ok(not any(d["samples"]), "без движения: ушедшая строка без призрака")
            self.tap("document.querySelectorAll('.fl-tab')[0]", 0.3)
        finally:
            self.cdp.cmd("Emulation.setEmulatedMedia", features=[])
        new = [r for r in runs if is_new(r)]
        if os.environ.get("MC_VERBOSE"):       # что именно запускалось — глазами, при разборе
            for line in sorted({f"{r['kind']} {r['name']} {r['target'][:40]} {r['pseudo']} {r['dur']}" for r in runs}):
                print("      ·", line)
        self.ok(not new, f"без движения: новых переходов и анимаций с длительностью {len(new)} из {len(runs)} запусков"
                + (f" — {[(r['name'], r['target'][:30], r['pseudo'], r['dur']) for r in new[:4]]}" if new else ""))

    def key(self, key: str, vk: int, wait: float, sample: str = "") -> dict:
        self.js(f"__mc.sample = {sample or 'null'}; __mc.reset(); 1")
        self.cdp.cmd("Input.dispatchKeyEvent", type="keyDown", key=key, code=key, windowsVirtualKeyCode=vk)
        self.cdp.cmd("Input.dispatchKeyEvent", type="keyUp", key=key, code=key, windowsVirtualKeyCode=vk)
        self.cdp.drain(wait)
        return self.take()

    def leave(self) -> None:
        # две записи «a venit», вкладка потока «A venit», первая уходит в кабинет
        self.tap(WAIT_BTN.format(i=0), 1.6)
        self.tap(WAIT_BTN.format(i=0), 1.6)
        time.sleep(1.6)
        self.tap("document.querySelectorAll('.fl-tab')[2]", 0.5)
        self.ok(self.js("document.querySelectorAll('.fl-list .fl-row').length") >= 2, "смыкание: на вкладке не меньше двух строк")
        second = self.js("document.querySelectorAll('.fl-list .fl-row')[1].getAttribute('data-appt')")
        smp = (f"() => {{ const g = document.querySelector('.fl-row.leaving'); const r = document.querySelector('.fl-row[data-appt=\"{second}\"]');"
               " if (!r) return null; const b = r.parentElement.getBoundingClientRect();"
               " return [g ? Number(getComputedStyle(g).opacity) : null, Math.round((r.getBoundingClientRect().top - b.top) * 10) / 10,"
               " getComputedStyle(r).transform, r.offsetTop, r.getAnimations().length]; }")
        d = self.tap("document.querySelector('.fl-list .fl-row .dk-btn')", 1.4, smp)
        seen = [s for s in d["samples"] if s]
        ghost = [s[0] for s in seen if s[0] is not None]
        self.ok(len(ghost) >= 2 and ghost[0] > 0.6 and ghost[-1] < 0.3 and ghost == sorted(ghost, reverse=True),
                f"смыкание: призрак ушедшей строки гаснет по кадрам ({ghost[:1]} … {ghost[-1:]}, кадров {len(ghost)})")
        tops = [s[1] for s in seen]
        mid = [t for t in tops if tops[0] > t > tops[-1]]
        self.ok(len(mid) >= 3 and tops[-1] < tops[0] and all(a >= b for a, b in zip(tops, tops[1:])),
                f"смыкание: соседняя строка доезжает сдвигом ({tops[0]} → {tops[-1]}, промежуточных положений {len(mid)})")
        end = seen[-1] if seen else None
        self.ok(end is not None and end[2] == "none" and abs(end[1] - end[3]) < 1,
                f"смыкание: по концу — без остатка transform, на месте раскладки ({end[2:] if end else '—'})")
        self.tap("document.querySelectorAll('.fl-tab')[0]", 0.4)

    def close(self) -> None:
        smp = ("() => { const d = document.querySelector('dialog:not(.dp-ask)'); const t = document.querySelectorAll('.fl-tab')[1];"
               " return [d ? Number(getComputedStyle(d).opacity) : null, d ? d.open : null, t.getAttribute('aria-selected')]; }")
        tab = "document.querySelectorAll('.fl-tab')[1]"
        self.tap(BLOCK, 0.9)
        # `tap` прокрутил страницу к БЛОКУ: вкладка потока может уйти под липкую шапку, и сырой
        # щелчок попал бы в шапку. Вкладку — в видимую область, координаты — после.
        self.js(f"{tab}.scrollIntoView({{block: 'center'}}); 1")
        time.sleep(0.2)
        x, y = self.page.center(tab)
        self.js(f"__mc.sample = {smp}; __mc.reset(); 1")
        m = self.cdp.cmd
        m("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        m("Input.dispatchKeyEvent", type="keyUp", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        time.sleep(0.04)
        # Что под точкой щелчка, пока окно гаснет: вкладка — продукт ввод пропускает; окно —
        # держит (законное красное ниже); иное — стенд промахнулся, и это не про продукт.
        hit = self.js(f"(() => {{ const e = document.elementFromPoint({x}, {y}); if (!e) return 'ничего';"
                      f" return e.closest('.fl-tab') === {tab} ? 'вкладка' : e.closest('dialog') ? 'окно'"
                      " : e.tagName.toLowerCase() + (typeof e.className === 'string' && e.className ? '.' + e.className : ''); })()")
        if hit not in ("вкладка", "окно"):
            raise SystemExit(f"стенд: под точкой щелчка ({x:.0f}, {y:.0f}) не вкладка потока и не окно, а {hit}"
                             " — промах стенда, о вводе продукта он ничего не говорит")
        m("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        m("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        m("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=1)
        self.cdp.drain(0.8)
        d = self.take()
        seen = d["samples"]
        fading = [s[0] for s in seen if s[0] is not None and s[1] is False and 0 < s[0] < 1]
        # Промежуточных кадров мало из-за стенда: headless-Edge без видеокарты рисует Sticlă кадром в 50–60 мс;
        # на 150 мс — один-три кадра. Поэтому главное утверждение — сам переход длиной в ступень.
        step = self.js("getComputedStyle(document.documentElement).getPropertyValue('--dur-fast').trim()")
        want = float(step.rstrip("ms").rstrip("s")) * (1 if step.endswith("ms") else 1000) if step else -1
        mine = [r for r in d["runs"] if r["target"].startswith("dialog") and r["name"] == "opacity" and not r["pseudo"]]
        self.ok(len(mine) == 1 and abs(mine[0]["dur"] - want) < 1 and fading and fading == sorted(fading, reverse=True),
                f"закрытие: окно гаснет переходом в ступень ({[r['dur'] for r in mine]} мс, промежуточных кадров {len(fading)})")
        self.ok(seen and seen[-1][0] is None, "закрытие: по концу окна в дереве нет")
        self.ok(seen and seen[-1][2] == "true",
                f"закрытие: щелчок по вкладке во время затухания сработал — ввод не задержан (под точкой: {hit})")
        self.tap("document.querySelectorAll('.fl-tab')[0]", 0.3)
        # меню
        self.tap(BLOCK, 0.5, button="right")
        d = self.key("Escape", 27, 0.6, "() => { const m = document.querySelector('.dp-cmenu'); return m ? Number(getComputedStyle(m).opacity) : null; }")
        ops = [s for s in d["samples"] if s is not None and s < 1]
        self.ok(len(ops) >= 2 and ops == sorted(ops, reverse=True) and d["samples"][-1] is None,
                f"закрытие: меню гаснет по кадрам и уходит ({ops[:1]} … {ops[-1:]}, кадров {len(ops)})")
        # плашка
        self.tap(BLOCK, 0.9)
        self.js("(() => { const t = document.querySelector('dialog[open] textarea');"
                " Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(t, 'de sunat ' + Date.now());"
                " t.dispatchEvent(new Event('input', { bubbles: true })); return 1 })()")
        time.sleep(0.3)
        self.tap("Array.from(document.querySelectorAll('dialog[open] button')).find((b) => b.textContent.includes('Salvează'))", 1.0)
        d = self.tap("document.querySelector('.toastbox .t-x')", 0.8,
                     "() => { const b = document.querySelector('.toastbox'); return b ? Number(getComputedStyle(b).opacity) : null; }")
        ops = [s for s in d["samples"] if s is not None and s < 1]
        self.ok(len(ops) >= 2 and ops == sorted(ops, reverse=True) and d["samples"][-1] is None,
                f"закрытие: плашка гаснет по крестику и уходит ({ops[:1]} … {ops[-1:]}, кадров {len(ops)})")

    def move(self) -> None:
        # перенос с «другого рабочего места»: команда мимо этой страницы, ждём опрос
        info = self.js("(() => { const b = document.querySelector('.gappt:not(.gnote):not(.done)'); const c = b.closest('.gcol');"
                       " const h = c.querySelector('.gcell[data-h]:not([disabled])'); return JSON.stringify([b.dataset.appt, c.dataset.dk, h ? h.dataset.hh : '']); })()")
        bid, dk, free_hh = json.loads(info)
        self.ok(bool(free_hh), f"переезд: свободный час в колонке есть ({free_hh})")
        smp = (f"() => {{ const b = document.querySelector('.gappt[data-appt=\"{bid}\"]'); if (!b) return null;"
               " const g = document.querySelector('.gridbody').getBoundingClientRect(); const r = b.getBoundingClientRect();"
               " return [Math.round(r.top - g.top), Math.round(r.left - g.left), getComputedStyle(b).transform, b.offsetTop]; }")
        self.js(f"__mc.sample = {smp}; __mc.reset(); 1")
        r = self.client.post_json(f"/api/schedule/appointments/{bid}/move", {"date": self.day, "time": free_hh, "doctor": dk})
        self.ok(r.status == 200, f"переезд: команда переноса принята ({r.status})")
        self.cdp.drain(LIVE_S + 2.5)
        d = self.take()
        seen = [s for s in d["samples"] if s]
        tops = [s[0] for s in seen]
        mid = sorted({t for t in tops if min(tops[0], tops[-1]) < t < max(tops[0], tops[-1])})
        self.ok(tops and tops[0] != tops[-1] and len(mid) >= 3,
                f"переезд: блок доезжает до нового места сдвигом ({tops[0]} → {tops[-1]}, промежуточных положений {len(mid)})")
        end = seen[-1] if seen else None
        self.ok(end is not None and end[2] == "none" and abs(end[0] - end[3]) < 1,
                f"переезд: по концу — без остатка transform, на месте раскладки ({end[2:] if end else '—'})")

    def stats(self) -> None:
        if self.js("document.documentElement.classList.contains('anim')"):
            self.tap(STEP, 1.8)          # первое изменение дня снимает `anim` с документа
            time.sleep(1.6)
        self.ok(not self.js("document.documentElement.classList.contains('anim')"), "Statistici: класс anim с документа снят")
        names = "(q) => Array.from(document.querySelectorAll(q)).flatMap((e) => e.getAnimations().map((a) => a.animationName)).join(',')"
        smp = (f"() => {{ const n = {names};"
               " return [!!document.querySelector('.dp-react-root.anim'), n('.dp-react-root .spark'),"
               " Array.from(document.querySelectorAll('.stx-kpi-v')).map((v) => v.textContent.trim()).join('|'),"
               " n('.stx-bar'), n('.stx-tbl tbody tr')]; }")
        d = self.tap("document.querySelector('.side nav a[href=\"/admin/stats\"]')", 1.6, smp)
        seen = [s for s in d["samples"] if s and s[0]]
        self.ok(bool(seen), "Statistici: экран пришёл с классом anim на своём корне")
        self.ok(any("dp-wipe" in s[1] for s in seen), "Statistici: графики проявляются (dp-wipe идёт)")
        vals = [s[2] for s in seen]
        self.ok(len(set(vals)) >= 3, f"Statistici: цифры плиток считают по кадрам ({len(set(vals))} состояний)")
        self.ok(any("stx-grow-y" in s[3] for s in seen), "Statistici: столбцы графика растут")
        self.ok(any("dp-in" in s[4] for s in seen), "Statistici: строки таблицы въезжают")
        self.ok(not self.js("!!document.querySelector('.dp-react-root.anim')"), "Statistici: по концу входа класс снят")
        # смена периода — новые узлы, но вход не играет заново
        d = self.tap("document.querySelector('.stx-seg a:not(.on)')", 1.0,
                     f"() => {{ const n = {names}; return n('.stx-bar') + n('.stx-tbl tbody tr') + n('.spark'); }}")
        self.ok(not any(d["samples"]), f"Statistici: смена периода вход не повторяет ({sorted(set(d['samples']))[:3]})")
        self.tap("document.querySelector('.side nav a[href=\"/admin\"]')", 1.0)

    def print(self) -> None:
        state = ("JSON.stringify({ css: document.getAnimations().filter((a) => a.playState === 'running'"
                 " && (a.animationName || a.transitionProperty)).length,"
                 " waapi: document.getAnimations().filter((a) => a.playState === 'running' && !(a.animationName || a.transitionProperty)).length,"
                 " ghosts: Array.from(document.querySelectorAll('.fl-row.leaving')).filter((e) => getComputedStyle(e).display !== 'none').length,"
                 " closing: Array.from(document.querySelectorAll('dialog:not([open])')).filter((e) => getComputedStyle(e).display !== 'none').length,"
                 " moved: Array.from(document.querySelectorAll('.fl-row')).filter((e) => getComputedStyle(e).transform !== 'none').length })")
        m = self.cdp.cmd

        def press(finder: str) -> None:
            x, y = self.page.center(finder)
            for t in ("mousePressed", "mouseReleased"):
                m("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)

        # строка уходит со вкладки — печать в момент призрака и сдвига
        self.tap(WAIT_BTN.format(i=0), 1.2)
        self.tap(WAIT_BTN.format(i=0), 1.2)
        self.tap("document.querySelectorAll('.fl-tab')[2]", 0.4)
        press("document.querySelector('.fl-list .fl-row .dk-btn')")
        for _ in range(60):
            if self.js("!!document.querySelector('.fl-row.leaving')"):
                break
            time.sleep(0.01)
        m("Emulation.setEmulatedMedia", media="print")
        # Подмена носителя `beforeprint` не шлёт, а `matchMedia('print')` приходит событием к следующему кадру —
        # его и ждём (настоящая печать шлёт `beforeprint` до раскладки листа, utils/flip слушает оба)
        time.sleep(0.1)
        s = json.loads(self.js(state))
        m("Emulation.setEmulatedMedia", media="")
        self.ok(not any(s.values()), f"печать посреди смыкания: на листе конечный вид ({s})")
        self.tap("document.querySelectorAll('.fl-tab')[0]", 0.4)
        # окно гаснет — печать в момент затухания
        self.tap(BLOCK, 0.6)
        m("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        m("Input.dispatchKeyEvent", type="keyUp", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        time.sleep(0.03)
        m("Emulation.setEmulatedMedia", media="print")
        s = json.loads(self.js(state))
        m("Emulation.setEmulatedMedia", media="")
        self.ok(not any(s.values()), f"печать посреди закрытия окна: на листе конечный вид ({s})")

    def pick(self, finder: str, value: str, wait: float, sample: str = "") -> dict:
        """Выбор в <select> так, как его видит React: значение и событие change."""
        self.js(f"__mc.sample = {sample or 'null'}; __mc.reset(); 1")
        self.js(f"(() => {{ const s = {finder}; Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')"
                f".set.call(s, {json.dumps(value)}); s.dispatchEvent(new Event('change', {{ bubbles: true }})); return 1 }})()")
        self.cdp.drain(wait)
        return self.take()

    def type_in(self, finder: str, text: str, wait: float, sample: str = "") -> dict:
        """Текст в поле так, как его видит React: значение и событие input."""
        self.js(f"__mc.sample = {sample or 'null'}; __mc.reset(); 1")
        self.js(f"(() => {{ const el = {finder}; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')"
                f".set.call(el, {json.dumps(text)}); el.dispatchEvent(new Event('input', {{ bubbles: true }})); return 1 }})()")
        self.cdp.drain(wait)
        return self.take()

    def fades(self, what: str, dlg: str, d: dict) -> None:
        """Окно `dlg` (условно смонтированное) после закрытия: `d` — замеры `BOX` с
        момента закрытия. Гаснет переходом в ступень, доигрывает его и только потом
        уходит из дерева. Доказательство — событие конца перехода на самом окне (у узла,
        снятого посреди перехода, его нет); промежуточных кадров у headless-Edge на
        ступень выходит от нуля до трёх, поэтому их число не утверждается."""
        step = self.js("getComputedStyle(document.documentElement).getPropertyValue('--dur-fast').trim()")
        want = float(step.rstrip("ms").rstrip("s")) * (1 if step.endswith("ms") else 1000) if step else -1
        seen = d["samples"]
        fading = [s[3] for s in seen if s and s[2] is False and 0 < s[3] < 1]
        mine = [r for r in d["runs"] if r["target"].startswith("dialog") and r["name"] == "opacity" and not r["pseudo"]]
        done = [e for e in d["ends"] if e["target"].startswith("dialog") and e["name"] == "opacity" and not e["pseudo"]]
        self.ok(len(mine) == 1 and abs(mine[0]["dur"] - want) < 1 and len(done) == 1 and fading == sorted(fading, reverse=True),
                f"{what}: окно гаснет переходом в ступень и доигрывает его ({[r['dur'] for r in mine]} мс,"
                f" доиграно {len(done)}, промежуточных кадров {len(fading)})")
        self.ok(bool(seen) and seen[-1] is None and self.js(f"{dlg} === null"), f"{what}: по концу окна в дереве нет")

    def plan(self) -> None:
        if not self.pid:
            raise SystemExit("стенд: фиша с планом не засеяна — сценарий plan не прогнан")
        m = self.cdp.cmd
        self.page.go(f"/admin/patient/{self.pid}?tab=plan")
        time.sleep(0.8)
        box = BOX.format(dlg=TPL)
        open_tpl = "document.querySelector('.plan-add .ptpl-open')"
        cancel = f"Array.from({TPL}.querySelectorAll('.tp-foot .dp-btn')).find((b) => !b.classList.contains('pri'))"
        tooth = f"{TPL}.querySelector('.tp-fields select')"

        # 1. место и высота окна шаблона — от первого кадра (шаблоны ещё грузятся) и дальше
        seen = self.tap(open_tpl, 1.2, box)["samples"]
        self.ok(self.js(f"{TPL}.querySelectorAll('.tp-item').length") == len(PLAN_TPLS),
                f"окно шаблона: открылось со списком из {len(PLAN_TPLS)} шаблонов")
        warn = f"(() => {{ const w = {TPL}.querySelector('.tp-warn'); return w ? w.textContent.trim() : null; }})()"
        said = [self.js(warn)]
        for value in ("36", "", "36"):
            seen += self.pick(tooth, value, 0.5, box)["samples"]
            said.append(self.js(warn))
        self.ok(bool(said[0]) and bool(said[2]) and not said[1] and not said[3],
                f"окно шаблона: предупреждение о зубе есть без зуба и молчит с зубом ({[bool(x) for x in said]})")
        for i in (1, 2, 0):
            seen += self.tap(f"{TPL}.querySelectorAll('.tp-item')[{i}]", 0.5, box)["samples"]
        self.ok(self.js(f"{TPL}.querySelector('.tp-main').scrollHeight <= {TPL}.querySelector('.tp-main').clientHeight"),
                "окно шаблона: короткий шаблон виден целиком, без прокрутки")
        frames = [s for s in seen if s and s[2]]
        sizes = sorted({(s[0], s[1]) for s in frames})
        self.ok(len(frames) > 20 and len(sizes) == 1,
                f"окно шаблона: место и высота одни при загрузке, выборе зуба и смене шаблона"
                f" (верх, высота: {sizes[:4]}, кадров {len(frames)})")

        # 2. закрытие: «Renunță», Esc, удачная вставка
        self.fades("вставка, «Renunță»", TPL, self.tap(cancel, 0.8, box))
        self.tap(open_tpl, 1.0)
        self.fades("вставка, Esc", TPL, self.key("Escape", 27, 0.8, box))
        self.tap(open_tpl, 1.0)
        self.pick(tooth, "36", 0.3)
        d = self.tap(f"{TPL}.querySelector('.tp-foot .dp-btn.pri')", 1.4, box)
        posts = [r["status"] for r in d["res"] if "/plan/from-template" in r["name"]]
        self.ok(posts == [200], f"вставка: шаблон ушёл в план одной командой ({posts})")
        self.fades("вставка, после записи", TPL, d)
        self.ok(self.js("document.querySelectorAll('.plan-row').length") >= 4, "вставка: строки шаблона встали в план")
        time.sleep(0.4)

        # 3. правка позиции: меню строки → «Editează»
        edit = "document.querySelector('dialog.dp-plan-edit')"
        self.tap("document.querySelector('.plan-row .pact .dp-more')", 0.5)
        self.tap(BY_TEXT.format(sel=".dp-cmenu [role=menuitem]", text="Editează"), 0.8)
        self.ok(self.js(f"!!{edit} && {edit}.open"), "правка позиции: окно открылось")
        # подсказка прайса приходит и уходит с набором процедуры — высота окна та же
        ebox = BOX.format(dlg=edit)
        seen, notes = [], []
        for text in (self.listed, "Ceva în afara listei", self.listed):
            seen += self.type_in(f"{edit}.querySelector('.dp-svc input')", text, 0.4, ebox)["samples"]
            notes.append(self.js(f"!!{edit}.querySelector('.dp-price-note')"))
        sizes = sorted({(s[0], s[1]) for s in seen if s and s[2]})
        self.ok(notes == [True, False, True] and len(sizes) == 1,
                f"правка позиции: подсказка прайса есть и нет ({notes}), место и высота окна одни ({sizes})")
        self.type_in(f"{edit}.querySelector('.dp-svc input')", "Coroană de probă", 0.3)     # как было: закрытие без вопроса
        # набор открыл список услуг (ServicePicker), и Esc закрыл бы только его: поле отпускается, список уходит
        self.js("document.activeElement && document.activeElement.blur(); 1")
        time.sleep(0.2)
        self.fades("правка позиции, Esc", edit, self.key("Escape", 27, 0.8, ebox))

        # 4. «Salvează ca șablon»: меню карточки плана
        save = "document.querySelector('dialog.dp-plan-tpl.save')"
        self.tap("document.querySelector('h3.plan-h .dp-more')", 0.5)
        self.tap(BY_TEXT.format(sel=".dp-cmenu [role=menuitem]", text="Salvează ca șablon"), 0.8)
        self.ok(self.js(f"!!{save} && {save}.open"), "«Salvează ca șablon»: окно открылось")
        self.fades("«Salvează ca șablon», «Renunță»", save,
                   self.tap(f"Array.from({save}.querySelectorAll('.tp-foot .dp-btn')).find((b) => !b.classList.contains('pri'))",
                            0.8, BOX.format(dlg=save)))

        # 5. подпись на экране — где сервер её даёт (нужен Edge для PDF: у стенда он есть)
        sign = "document.querySelector('dialog.dp-sign')"
        sign_btn = BY_TEXT.format(sel=".dp-consent button.lnk", text="Semnează")
        self.ok(self.js(f"!!{sign_btn}"), "подпись: кнопка «Semnează pe ecran» в полосе согласия есть")
        if self.js(f"!!{sign_btn}"):
            self.tap(sign_btn, 1.2)
            self.fades("подпись, «Renunță»", sign,
                       self.tap(f"{sign}.querySelector('.sg-foot .pl-btn')", 0.8, BOX.format(dlg=sign)))

        # 6. печать посреди закрытия окна вставки
        self.tap(open_tpl, 1.0)
        x, y = self.page.center(cancel)
        for t in ("mousePressed", "mouseReleased"):
            m("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
        time.sleep(0.03)
        m("Emulation.setEmulatedMedia", media="print")
        s = json.loads(self.js(
            "JSON.stringify({ css: document.getAnimations().filter((a) => a.playState === 'running'"
            " && (a.animationName || a.transitionProperty)).length,"
            " waapi: document.getAnimations().filter((a) => a.playState === 'running' && !(a.animationName || a.transitionProperty)).length,"
            " closing: Array.from(document.querySelectorAll('dialog:not([open])')).filter((e) => getComputedStyle(e).display !== 'none').length })"))
        m("Emulation.setEmulatedMedia", media="")
        self.ok(not any(s.values()), f"печать посреди закрытия окна вставки: на листе конечный вид ({s})")
        time.sleep(0.4)
        self.ok(self.js(f"{TPL} === null"), "печать посреди закрытия: после неё окно из дерева ушло")

    def licente(self) -> None:
        """«Despre» › «Licențe»: окно проявляется, стоит на месте при ответе, поиске и выборе, гаснет за ступень."""
        hook = self.cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=LIC_SHELL)["identifier"]
        try:
            self.page.go("/admin/settings")
        finally:
            self.cdp.cmd("Page.removeScriptToEvaluateOnNewDocument", identifier=hook)
        time.sleep(1.0)
        link = "document.querySelector('dialog.dp-about[open] .dp-about-lnk')"
        self.js("window.dpRun('act:about')")
        time.sleep(0.6)
        if not self.js(f"!!{link}"):
            raise SystemExit("стенд: в «Despre» нет строки «Licențe» — сценарий licente не прогнан")
        step = self.js("getComputedStyle(document.documentElement).getPropertyValue('--dur-fast').trim()")
        want = float(step.rstrip("ms").rstrip("s")) * (1 if step.endswith("ms") else 1000)
        d = self.tap(link, 1.5, LIC_BOX)
        seen = [s for s in d["samples"] if s]
        ops = [s[3] for s in seen]
        mine = [r for r in d["runs"] if r["target"].startswith("dialog") and r["name"] == "opacity" and not r["pseudo"]]
        self.ok(bool(ops) and ops[0] < 0.2 and ops[-1] == 1 and ops == sorted(ops) and len(mine) == 1
                and abs(mine[0]["dur"] - want) < 1,
                f"лицензии: окно проявляется одним переходом в ступень ({ops[:1]} … {ops[-1:]}, {[r['dur'] for r in mine]} мс)")
        self.ok(bool(seen) and seen[-1][5] > 100 and seen[-1][6] == 1, f"лицензии: список и текст пришли ({seen[-1][5:] if seen else ''})")
        self.ok(not d["shifts"], f"лицензии: сдвигов раскладки после открытия нет ({d['shifts']})")
        self.shot("licente")

        rows = f"{LIC}.querySelectorAll('.dp-oss-list button')"
        find = f"{LIC}.querySelector('.dp-oss-side input')"
        total = seen[-1][5]
        seen += self.tap(f"{rows}[3]", 0.6, LIC_BOX)["samples"]
        seen += self.key("ArrowDown", 40, 0.6, LIC_BOX)["samples"]
        self.ok(self.js(f"{rows}[4].classList.contains('on') && document.activeElement === {rows}[4]"),
                "лицензии: стрелка вниз — следующая строка и её текст")
        counts = []
        for text in ("mit", "python", "zzzz", ""):
            got = self.type_in(find, text, 0.6, LIC_BOX)["samples"]
            seen += got
            counts.append(got[-1][5])
        self.ok(total > counts[0] > counts[1] > counts[2] == 0 and counts[3] == total, f"лицензии: поиск сужает список ({total} → {counts})")
        looks = sorted({(s[0], s[1], s[4]) for s in seen if s and s[2]})
        self.ok(len(looks) == 1, f"лицензии: окно, поле и список на месте при ответе, выборе и поиске ({looks[:3]})")

        under = "document.querySelector('dialog.dp-about').open"
        cross = f"{LIC}.querySelector('.dlg-head button')"
        done = f"{LIC}.querySelector('.dp-ask-btns button')"
        self.fades("лицензии, Esc", LIC, self.key("Escape", 27, 0.8, LIC_BOX))
        for how, btn in (("крестик", cross), ("«Închide»", done)):
            self.tap(link, 0.8)
            self.fades(f"лицензии, {how}", LIC, self.tap(btn, 0.8, LIC_BOX))
        self.ok(self.js(under), "лицензии: «Despre» под окном остаётся открытым")

    def noutati_open(self, wait: float) -> dict:
        """Пункт меню окна — как его зовёт оболочка; замеры с момента вызова."""
        self.js(f"__mc.sample = {NOU_BOX}; __mc.reset(); window.dpRun('act:whatsNew'); 1")
        self.cdp.drain(wait)
        return self.take()

    def noutati(self) -> None:
        """«Ce e nou» из меню: окно проявляется за ступень, стоит на месте при ответе и выборе версии, гаснет за ступень."""
        hook = self.cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=LIC_SHELL)["identifier"]
        try:
            self.page.go("/admin/settings")
        finally:
            self.cdp.cmd("Page.removeScriptToEvaluateOnNewDocument", identifier=hook)
        time.sleep(1.0)
        if not self.js("!!window.dpRun && window.dpMenu('help').items.some((i) => i.id === 'act:whatsNew' && i.enabled)"):
            raise SystemExit("стенд: в меню «Ajutor» нет «Ce e nou în DentPilot» — сценарий noutati не прогнан")
        step = self.js("getComputedStyle(document.documentElement).getPropertyValue('--dur-fast').trim()")
        want = float(step.rstrip("ms").rstrip("s")) * (1 if step.endswith("ms") else 1000)
        d = self.noutati_open(1.5)
        seen = [s for s in d["samples"] if s]
        ops = [s[3] for s in seen]
        mine = [r for r in d["runs"] if r["target"].startswith("dialog") and r["name"] == "opacity" and not r["pseudo"]]
        self.ok(bool(ops) and ops[0] < 0.2 and ops[-1] == 1 and ops == sorted(ops) and len(mine) == 1
                and abs(mine[0]["dur"] - want) < 1,
                f"ce e nou: окно проявляется одним переходом в ступень ({ops[:1]} … {ops[-1:]}, {[r['dur'] for r in mine]} мс)")
        self.ok(bool(seen) and seen[-1][5] >= 1 and seen[-1][6] >= 1,
                f"ce e nou: версии и пункты пришли ({seen[-1][5:] if seen else ''})")
        self.ok(not d["shifts"], f"ce e nou: сдвигов раскладки после открытия нет ({d['shifts']})")
        self.shot("noutati")

        rows = f"{NOU}.querySelectorAll('.dp-nou-side button')"
        seen += self.tap(f"{rows}[0]", 0.6, NOU_BOX)["samples"]
        seen += self.key("ArrowDown", 40, 0.6, NOU_BOX)["samples"]
        looks = sorted({(s[0], s[1], s[4]) for s in seen if s and s[2]})
        self.ok(len(looks) == 1, f"ce e nou: окно, список версий и низ на месте при ответе и выборе ({looks[:3]})")

        cross = f"{NOU}.querySelector('.dlg-head button')"
        done = f"{NOU}.querySelector('.dp-nou-foot .savebtn')"
        self.fades("ce e nou, Esc", NOU, self.key("Escape", 27, 0.8, NOU_BOX))
        for how, btn in (("крестик", cross), ("«Închide»", done)):
            self.noutati_open(0.8)
            self.fades(f"ce e nou, {how}", NOU, self.tap(btn, 0.8, NOU_BOX))

    def move_to(self, x: float, y: float) -> None:
        self.cdp.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)

    def rect(self, finder: str) -> list[float]:
        """Прямоугольник элемента на экране; элемент — в видимую область."""
        self.js(f"(() => {{ const el = {finder}; if (el) el.scrollIntoView({{block: 'center'}}); }})()")
        time.sleep(0.3)
        return json.loads(self.js(f"(() => {{ const r = ({finder}).getBoundingClientRect();"
                                  " return JSON.stringify([r.left, r.top, r.width, r.height]) })()"))

    def press(self, x: float, y: float, hold: float = 0.0) -> None:
        m = self.cdp.cmd
        m("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        if hold:
            time.sleep(hold)
        m("Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=1)

    def tile(self) -> None:
        m = self.cdp.cmd
        ids = json.loads(self.js("JSON.stringify(Array.from(document.querySelectorAll('.gcol')).map((c) =>"
                                 " Array.from(c.querySelectorAll('.gappt:not(.gnote):not(.done)')).map((a) => a.dataset.appt))"
                                 ".find((l) => l.length >= 3) || [])"))
        if len(ids) < 3:
            raise SystemExit("стенд: в колонке нет трёх блоков визита — сценарий tile не прогнан")
        a, b, c = (TILE.format(id=i) for i in ids[:3])

        def mine(d: dict, i: str) -> list[str]:
            return sorted(r["props"] for r in d["waapi"] if r["appt"] == i)

        base = self.js(LAYOUT)
        lift = float((self.js("getComputedStyle(document.documentElement).getPropertyValue('--lift-block').trim()") or "0")
                     .replace("px", "") or 0)
        self.ok(lift < 0, f"стенд: подъём блока задан ({lift} px) — иначе наведение мерить нечем")

        # 1. наведение: подъём на ступень, раскладка та же, зубчик и блик — раз
        x, y, w, h = self.rect(a)
        self.move_to(5, 5)
        time.sleep(0.3)
        self.js(f"__mc.sample = {LIFT.format(tile=a)}; __mc.reset(); 1")
        self.move_to(x + w / 2, y + h / 2)
        self.cdp.drain(0.6)
        d = self.take()
        ys = [s[0] for s in d["samples"]]
        self.ok(bool(ys) and ys[-1] == lift and d["samples"][-1][1] == 1 and all(p >= q for p, q in zip(ys, ys[1:])),
                f"наведение: блок поднимается на ступень и стоит ({ys[:1]} … {ys[-1:]} px, кадров {len(ys)})")
        self.ok(self.js(LAYOUT) == base, "наведение: место, размер и ступени сжатия всех блоков те же")
        tooth = bool(self.js(f"(() => {{ const l = {a}.querySelector('.apact'); return !!l && getComputedStyle(l).display !== 'none'; }})()"))
        want = sorted(["opacity+translate"] + (["rotate"] if tooth else []))
        self.ok(mine(d, ids[0]) == want, f"наведение: оборот зубчика и блик — по одному запуску ({mine(d, ids[0])}, зуб {'есть' if tooth else 'нет'})")
        self.js("__mc.sample = null; __mc.reset(); 1")
        for i in range(8):                      # курсор ходит внутри блока: с имени на зуб и обратно
            self.move_to(x + w * (0.25 + 0.07 * i), y + h * (0.4 + 0.03 * (i % 3)))
            time.sleep(0.12)
        time.sleep(0.5)
        self.ok(not mine(self.take(), ids[0]), "наведение: курсор ходит внутри блока — повтора нет")
        self.js("__mc.sample = null; __mc.reset(); 1")
        self.move_to(5, 5)
        time.sleep(0.3)
        self.move_to(x + w / 2, y + h / 2)
        time.sleep(0.9)
        self.ok(mine(self.take(), ids[0]) == want, "наведение: ушёл и вернулся — играет снова")
        self.tooth_modes(a, ids[0], base, mine)

        # 2. нижняя кромка: курсор в полоске под поднятым блоком, рука дрожит в пределах пикселя
        self.move_to(5, 5)
        time.sleep(0.4)
        x, y, w, h = self.rect(b)
        self.js(f"__mc.sample = {LIFT.format(tile=b)}; __mc.reset(); 1")
        self.move_to(x + w / 2, y + h - 0.6)
        self.cdp.drain(1.0)
        for i in range(14):
            self.move_to(x + w / 2 + (i % 2) * 0.6, y + h - 0.6 - (i % 3) * 0.3)
            time.sleep(0.12)
        ys = [s[0] for s in self.take()["samples"]]
        turns, last = 0, 0
        for p, q in zip(ys, ys[1:]):
            way = (q > p) - (q < p)
            if way and last and way != last:
                turns += 1
            last = way or last
        self.ok(bool(ys) and min(ys) == lift and turns == 0,
                f"кромка: блок поднят и не дёргается — разворотов движения {turns} (кадров {len(ys)}, от {min(ys or [0])} до {max(ys or [0])} px)")

        # 3. щелчок посреди анимации у края блока: окно ЭТОГО визита, растёт из блока
        self.move_to(5, 5)
        time.sleep(0.5)
        x, y, w, h = self.rect(c)
        name = self.js(NAME_JS.format(tile=c))
        px, py = x + w * 0.12, y + h * 0.25
        self.move_to(px, y - 12)
        time.sleep(0.2)
        self.js(f"__mc.sample = {WIN}; __mc.reset(); 1")
        self.move_to(px, py)
        time.sleep(0.14)
        self.press(px, py, 0.06)
        self.cdp.drain(0.9)
        d = self.take()
        seen = [s for s in d["samples"] if s]
        got = self.js("(() => { const w = document.querySelector('dialog[open]'); return w ? w.textContent.slice(0, 300) : ''; })()")
        self.ok(bool(name) and name in got, f"щелчок посреди анимации у края блока открыл карточку этого визита ({name})")
        scales = [s[0] for s in seen]
        starts = sorted({s[4] for s in seen if s[4] is not None})
        self.ok(bool(starts) and starts[0] < 0.8 and bool(scales) and scales[-1] == 1 and all(p <= q for p, q in zip(scales, scales[1:])),
                f"окно: растёт из блока до своего размера (с масштаба {starts[:1]}, по кадрам {scales[:1]} … {scales[-1:]}, кадров {len(scales)})")
        ops = [s[1] for s in seen]
        self.ok(bool(ops) and ops[-1] == 1 and all(p <= q for p, q in zip(ops, ops[1:])) and not d["shifts"],
                f"окно: прозрачность только растёт, сдвигов раскладки нет ({ops[:1]} … {ops[-1:]}, сдвиги {d['shifts']})")
        self.ok(self.js("(() => { const w = document.querySelector('dialog[open]'); const r = w.getBoundingClientRect();"
                        " return w.contains(document.elementFromPoint(r.left + r.width / 2, r.top + 20)); })()"),
                "окно: встало на место и кликабельно")
        d = self.key("Escape", 27, 0.9, WIN)
        closing = [s for s in d["samples"] if s and s[2] == 0]
        aims = sorted({s[3] for s in closing if s[3] is not None})
        done = [e for e in d["ends"] if e["target"].startswith("dialog") and e["name"] == "opacity" and not e["pseudo"]]
        # Окно ушло СВОИМ переходом, а не снятием узла: доказательство — событие конца перехода на
        # самом окне. Обычно это прозрачность; примерно раз из сорока заходов окно уходит по концу
        # своего перехода `display` на кадр раньше, и конец прозрачности (она к этому кадру у нуля)
        # движок уже не шлёт. У узла, снятого посреди перехода, нет ни того, ни другого.
        left = [e for e in d["ends"] if e["target"].startswith("dialog") and e["name"] == "display" and not e["pseudo"]]
        faded = min([s[1] for s in closing] or [1])
        self.ok(bool(aims) and aims[0] < 0.8 and (len(done) == 1 or len(left) == 1) and faded < 0.3,
                f"окно: по Esc сворачивается в блок и доигрывает переход (масштаб цели {aims[:1]},"
                f" конец прозрачности {len(done)}, конец display {len(left)}, погасло до {round(faded, 3)})")
        if not (done or left) or os.environ.get("MC_VERBOSE"):      # что было с окном — глазами, при разборе
            for r in d["runs"]:
                if r["target"].startswith("dialog"):
                    print("      · запуск", r["kind"], r["name"], r["pseudo"], r["dur"])
            for e in d["ends"]:
                if e["target"].startswith("dialog"):
                    print("      · конец", e["name"], e["pseudo"])
            print("      · кадры (масштаб, прозрачность, открыто, цель):", [s[:4] if s else None for s in d["samples"]][:40])
        self.ok(bool(d["samples"]) and d["samples"][-1] is None, "окно: по концу сворачивания окна на экране нет")

        # 4. перенос, начатый посреди анимации наведения
        self.move_to(5, 5)
        time.sleep(0.6)
        x, y, w, h = self.rect(a)
        name = self.js(NAME_JS.format(tile=a))
        self.js(GRAB)
        self.js("__mc.img = null; 1")
        m("Input.setInterceptDrags", enabled=True)
        try:
            px, py = x + w * 0.5, y + h * 0.3
            self.move_to(px, y - 12)
            time.sleep(0.2)
            self.move_to(px, py)
            time.sleep(0.12)
            m("Input.dispatchMouseEvent", type="mousePressed", x=px, y=py, button="left", clickCount=1)
            self.cdp.events = []
            for i in range(1, 6):
                m("Input.dispatchMouseEvent", type="mouseMoved", x=px + 2, y=py + i * 6, button="left", buttons=1)
                time.sleep(0.03)
            self.cdp.drain(0.5)
            data = next((e["params"]["data"] for e in self.cdp.events if e["method"] == "Input.dragIntercepted"), None)
            ds = json.loads(self.js("JSON.stringify(window.__ds)") or "null")
            img = json.loads(self.js("JSON.stringify(__mc.img)") or "null")
            self.ok(data is not None and ds is not None, "перенос посреди анимации начался")
            self.ok(bool(ds) and abs(ds["dy"]) < 0.6 and abs(ds["h"] - ds["lh"]) < 0.6 and ds["dragging"],
                    f"перенос: в миг хвата блок стоит ровно на своём месте ({ds})")
            self.ok(bool(img) and img["cls"] == "gdragimg" and img["rot"] not in ("", "none")
                    and 0 < img["x"] < img["w"] and 0 < img["y"] < img["h"],
                    f"перенос: под курсор отдана наклонённая копия блока, курсор держит её внутри ({img})")
            ty = py + 2 * h + 40
            if data is not None:
                for kind in ("dragEnter", "dragOver", "dragOver"):
                    m("Input.dispatchDragEvent", type=kind, x=px, y=ty, data=data)
                    time.sleep(0.08)
            mid = json.loads(self.js(f"(() => {{ const t = {a}; const g = document.querySelector('.gdrop');"
                                     " return JSON.stringify({ src: t.hasAttribute('data-src'), op: Number(getComputedStyle(t).opacity),"
                                     " drop: g ? getComputedStyle(g).animationName : '', at: g ? g.dataset.at : '' }) })()"))
            self.ok(mid["src"] and mid["op"] < 0.5, f"перенос: блок на старом месте бледнеет, пока его несут (opacity {mid['op']})")
            self.ok(mid["drop"] == "g-droppulse" and bool(mid["at"]), f"перенос: место броска светится ({mid['drop']}, {mid['at']})")
            aim = json.loads(self.js(AIM_JS))
            self.ok(not aim["shelf"] and aim["aim"], f"перенос: полка «De mutat» сама не встаёт, цель броска — её кнопка ({aim})")
            self.ok(aim["low"] and aim["cover"] <= AIM_COVER,
                    f"перенос: низ сетки свободен для броска, кнопка закрывает не больше {AIM_COVER} px² ({aim})")
            if data is not None:
                m("Input.dispatchDragEvent", type="drop", x=px, y=ty, data=data)
            m("Input.dispatchMouseEvent", type="mouseReleased", x=px, y=ty, button="left", clickCount=1)
            time.sleep(0.7)
            got = self.js("(() => { const w = document.querySelector('dialog[open]'); return w ? w.textContent.slice(0, 200) : ''; })()")
            self.ok(bool(name) and name in got, f"перенос: бросок открыл окно переноса этого визита ({got[:40]!r})")
            self.esc()
            self.move_to(px, ty + 3)
            time.sleep(0.2)
            left = self.js("document.querySelectorAll('[data-dragging], [data-src], .gdragimg').length")
            self.ok(left == 0, f"перенос: после броска пометок и копии не осталось ({left})")
        finally:
            m("Input.setInterceptDrags", enabled=False)
        self.move_to(5, 5)
        time.sleep(0.4)

    def event(self) -> None:
        m = self.cdp.cmd
        now = datetime.now(TZ)
        left = (EDGE_MIN - now.minute % EDGE_MIN) * 60 - now.second
        if left < 75:
            print(f"  … до границы шага стартов {left} с — жду её: на ней сервер законно меняет конверт")
            time.sleep(left + 3)
            self.home()
        ids = json.loads(self.js("JSON.stringify(Array.from(document.querySelectorAll('.gappt[data-st=\"confirmed\"]'))"
                                 ".map((a) => a.dataset.appt))"))
        if len(ids) < 2:
            raise SystemExit("стенд: нет двух записей «programată» — сценарий event не прогнан")
        first, second = ids[0], ids[1]
        step = "document.querySelector('.ag-l .ag-i[data-appt=\"{id}\"] .ag-next')"
        base = self.js(PLACE)

        def names(d: dict, kind: str) -> list[str]:
            return [r["name"] for r in d["runs"] if r["kind"] == kind and r["name"].startswith("g-")]


        d = self.tap(step.format(id=first), 1.7)
        self.ok(self.js(f"{TILE.format(id=first)}.dataset.st") == "waiting" and sorted(names(d, "animation")) == ["g-flash", "g-sweep"],
                f"«a venit»: вспышка и блик — по одному разу ({names(d, 'animation')})")
        d = self.tap(step.format(id=first), 1.9)
        self.ok(self.js(f"{TILE.format(id=first)}.dataset.st") == "arrived"
                and names(d, "animation") == ["g-beat"] and names(d, "iteration") == ["g-beat", "g-beat"],
                f"«în cabinet»: полоска бьёт три раза и замолкает (запуск {names(d, 'animation')}, повторов {len(names(d, 'iteration'))})")
        turn = (f"() => {{ const t = {TILE.format(id=first)}; return [getComputedStyle(t).transform === 'none' ? 0 : 1, t.dataset.st]; }}")
        d = self.tap(step.format(id=first), 1.9, turn)
        flips = [r for r in d["runs"] if r["kind"] == "animation" and r["name"] == "g-flip"]
        seen = [s for s in d["samples"] if s]
        self.ok(len(flips) == 1 and abs(flips[0]["dur"] - 600) < 1 and any(s[0] for s in seen) and bool(seen) and seen[-1] == [0, "done"],
                f"«finalizat»: блок переворачивается один раз за 600 мс, по концу без остатка transform"
                f" ({[r['dur'] for r in flips]} мс, кадров с поворотом {sum(s[0] for s in seen)})")
        self.ok(self.js(PLACE) == base, "события: место и размер всех блоков те же")
        # опрос живого канала после событий: всё отыграло, пометок нет — не играет ничего
        self.js("__mc.sample = null; __mc.reset(); 1")
        self.cdp.drain(LIVE_S + 3)
        d = self.take()
        live = [r["status"] for r in d["res"] if "/schedule/live" in r["name"]]
        self.ok(bool(live) and all(s == 204 for s in live) and not d["runs"] and not d["waapi"],
                f"события: опрос после них — {live}, запусков {len(d['runs'])}"
                + (f" — {[r['name'] + ' ' + r['target'][:30] for r in d['runs'][:4]]}" if d["runs"] else ""))
        # печать посреди переворота
        self.tap(step.format(id=second), 1.7)
        self.tap(step.format(id=second), 1.9)
        x, y = self.page.center(step.format(id=second))
        self.move_to(x, y)
        time.sleep(0.3)
        self.press(x, y)
        for _ in range(150):
            if self.js(f"!!document.querySelector('.gappt.moved[data-appt=\"{second}\"][data-st=\"done\"]')"):
                break
            time.sleep(0.01)
        time.sleep(0.05)
        going = self.js("document.getAnimations().filter((a) => a.animationName === 'g-flip' && a.playState === 'running').length")
        m("Emulation.setEmulatedMedia", media="print")
        s = json.loads(self.js(
            "JSON.stringify({ css: document.getAnimations().filter((a) => a.playState === 'running'"
            " && (a.animationName || a.transitionProperty)).length,"
            " waapi: document.getAnimations().filter((a) => a.playState === 'running' && !(a.animationName || a.transitionProperty)).length,"
            " turned: Array.from(document.querySelectorAll('.gappt')).filter((e) => getComputedStyle(e).transform !== 'none').length })"))
        m("Emulation.setEmulatedMedia", media="")
        self.ok(going == 1 and not any(s.values()), f"печать посреди переворота: на листе конечный вид (шёл переворот: {going}, на листе {s})")
        time.sleep(1.6)

    def answer_put(self, aid: str, result: str) -> None:
        """Пациент нажал ссылку: строка `appt_calls` каналом `sms` — то, что пишет `schedule/plink.apply`."""
        con = sqlite3.connect(str(self.data_dir / "dental.db"), timeout=5)
        try:
            con.execute(
                "INSERT INTO appt_calls(appointment_id, result, actor, at, via) VALUES(?, ?, 'pacient', ?, 'sms')"
                " ON CONFLICT(appointment_id) DO UPDATE SET result = excluded.result, actor = excluded.actor,"
                " at = excluded.at, via = excluded.via",
                (int(aid), result, datetime.now(timezone.utc).replace(microsecond=0).isoformat()))
            con.commit()
        finally:
            con.close()

    def answer_wait(self, finder: str, sample: str = "", extra: float = 1.0) -> dict:
        """Ждать опроса, который принесёт ответ (до двух периодов), и ещё `extra` секунд после."""
        self.js(f"__mc.sample = {sample or 'null'}; __mc.reset(); 1")
        for _ in range(int((2 * LIVE_S + 4) / 0.25)):
            self.cdp.drain(0.25)
            if self.js(f"!!({finder})"):
                break
        self.cdp.drain(extra)
        return self.take()

    def answer_seed(self) -> list[str]:
        """Три СВОИ записи «programată» (имена — `ANSWER_NAMES`) на целиком свободные часы сетки, не ближе
        двух часов от «сейчас», как у `seed`. Общий засев к очереди сценария съеден соседями (статусы,
        уход, закрытие), а сколько его осталось, зависит от порядка и числа сценариев перед этим."""
        t = datetime.now(TZ)
        t = t.hour + t.minute / 60
        cells = json.loads(self.js(
            "JSON.stringify(Array.from(document.querySelectorAll('.gcol[data-dk] .gcell[data-free=\"all\"]:not([disabled])'))"
            ".map((c) => [c.closest('.gcol').dataset.dk, Number(c.dataset.h)]))"))
        cells = [(dk, h) for dk, h in cells if abs(h - t) >= 2][:len(ANSWER_NAMES)]
        if len(cells) < len(ANSWER_NAMES):
            raise SystemExit(f"стенд: на сетке нет {len(ANSWER_NAMES)} свободных часов не ближе двух от «сейчас»"
                             " — сценарий answer не прогнан")
        for n, ((dk, h), name) in enumerate(zip(cells, ANSWER_NAMES), 1):
            r = self.client.post_json("/api/schedule/appointments", {
                "date": self.day, "time": f"{h:02d}:00", "doctor": dk, "service": "pain",
                "name": name, "phone": f"06977520{n}"})
            if r.status != 200:
                raise SystemExit(f"засев answer не удался ({h:02d}:00 {dk}): {r.status} {r.body[:120]}")
        return list(ANSWER_NAMES)

    def answer(self) -> None:
        if self.data_dir is None:
            raise SystemExit("стенд: сценарий answer без засева права sms_link")
        now = datetime.now(TZ)
        left = (EDGE_MIN - now.minute % EDGE_MIN) * 60 - now.second
        if left < 110:
            print(f"  … до границы шага стартов {left} с — жду её: на ней сервер законно меняет конверт")
            time.sleep(left + 3)
        own = self.answer_seed()
        self.home()
        if self.js("document.documentElement.classList.contains('anim')"):
            # как у стойки: первое изменение дня снимает `anim`; шагом — чужой записи, свои нужны «programată»
            step = ("Array.from(document.querySelectorAll('.ag-l .ag-i')).filter((i) => !" + json.dumps(own)
                    + ".some((n) => i.textContent.includes(n))).map((i) => i.querySelector('.ag-next')).find(Boolean)")
            if not self.js(f"!!({step})"):
                raise SystemExit("стенд: в повестке нет чужой записи со следующим шагом — `anim` не снять,"
                                 " сценарий answer не прогнан")
            self.tap(step, 1.8)
            time.sleep(1.6)
        found = json.loads(self.js("JSON.stringify(Array.from(document.querySelectorAll('.gappt[data-st=\"confirmed\"]'))"
                                   ".map((a) => [a.dataset.appt, a.title || '']))"))
        mine = [next((aid for aid, title in found if n in title), "") for n in own]
        if not all(mine):
            raise SystemExit(f"стенд: свои записи сценария answer не «programată» на экране ({dict(zip(own, mine))})"
                             " — сценарий answer не прогнан")
        yes, no, late = mine
        base = self.js(PLACE)
        plate = ("() => {{ const b = Array.from(document.querySelectorAll('.dp-ans .dp-ans-t'))"
                 ".find((x) => x.dataset.appt === '{id}'); return b ? [Number(getComputedStyle(b).opacity),"
                 " Math.round(b.getBoundingClientRect().top), b.parentElement.classList.contains('out') ? 1 : 0,"
                 " Number(getComputedStyle(b.parentElement).opacity)] : null; }}")

        # «Vin» приехал опросом
        self.answer_put(yes, "ok")
        d = self.answer_wait(f"document.querySelector('.dp-ans-t[data-appt=\"{yes}\"]')", plate.format(id=yes), 1.8)
        vin = [r for r in d["runs"] if r["kind"] == "animation" and r["name"] == "dp-vin"]
        toast = [r for r in d["runs"] if r["kind"] == "animation" and r["name"] == "dp-toast" and "dp-ans-t" in r["target"]]
        seen = [x for x in d["samples"] if x]
        self.ok(len(vin) == 1 and abs(vin[0]["dur"] - 1600) < 1,
                f"«Vin»: галочка на блоке выскакивает один раз за 1,6 с ({[r['dur'] for r in vin]} мс)")
        self.ok(len(toast) == 1 and bool(seen) and seen[0][0] < 0.6 and seen[0][1] > seen[-1][1],
                "«Vin»: плашка въезжает — прозрачность и место по кадрам "
                + (f"({seen[0]} → {seen[-1]})" if seen else "(плашки нет)"))
        self.ok(self.js(PLACE) == base, "«Vin»: место и размер всех блоков те же")
        self.ok(not self.js(f"!!document.querySelector('.gappt[data-appt=\"{yes}\"] .gvin')"),
                "«Vin»: галочка ушла с блока (таймер пометки)")
        # «Vin» гаснет сама (~8 с с прихода) и уходит из дерева; опросы за это время — 204 без анимаций
        self.js(f"__mc.sample = {plate.format(id=yes)}; __mc.reset(); 1")
        for _ in range(60):
            self.cdp.drain(0.25)
            if not self.js(f"!!document.querySelector('.dp-ans-t[data-appt=\"{yes}\"]')"):
                break
        # и ещё период опроса после ухода: в окне замера обязан быть опрос (он и должен ответить 204)
        self.cdp.drain(LIVE_S + 1)
        d = self.take()
        fade = [r for r in d["runs"] if r["kind"] == "transition" and r["name"] == "opacity" and "dp-ans-w" in r["target"]]
        mid = [x for x in d["samples"] if x and x[2] and 0 < x[3] < 1]
        self.ok(bool(fade) and bool(mid) and not self.js(f"!!document.querySelector('.dp-ans-t[data-appt=\"{yes}\"]')"),
                f"«Vin»: плашка гаснет переходом и уходит из дерева (переходов {len(fade)}, кадров затухания {len(mid)})")
        live = [r["status"] for r in d["res"] if "/schedule/live" in r["name"]]
        news = [r for r in d["runs"] if r["kind"] == "animation"]
        self.ok(bool(live) and all(x == 204 for x in live) and not news,
                f"«Vin»: опросы после ответа — {live}, анимаций {len(news)}"
                + (f" — {[r['name'] + ' ' + r['target'][:30] for r in news[:4]]}" if news else ""))

        # «Nu pot veni»: висит, слово на блоке, «De confirmat»
        self.js("try { localStorage.setItem('dp_fold:desk:confirm_today', '1') } catch (e) {} 1")
        self.answer_put(no, "cant")
        self.answer_wait(f"document.querySelector('.dp-ans-t[data-appt=\"{no}\"]')", "", 0.5)
        self.cdp.drain(9)
        self.ok(self.js(f"!!document.querySelector('.dp-ans-t.cant[data-appt=\"{no}\"]:not(.out)')"),
                "«Nu pot veni»: плашка висит и через 9 с")
        word = self.js(f"(() => {{ const w = document.querySelector('.gappt[data-appt=\"{no}\"] .stat');"
                       " return w ? w.className + '|' + w.textContent : ''; })()")
        self.ok(word == "stat said s-cant|nu poate veni · pacient", f"«Nu pot veni»: слово на блоке цветом предупреждения ({word!r})")
        self.home()
        self.js("__mc.sample = null; __mc.reset(); 1")
        first = self.js("(() => { const r = document.querySelector('[data-fold=\"desk:confirm_today\"] .dk-row');"
                        " const c = document.querySelector('[data-fold=\"desk:confirm_today\"] .dk-cnt');"
                        " return (r ? r.dataset.appt : '') + '|' + (c ? c.className : ''); })()")
        self.ok(first == f"{no}|dk-cnt amber", f"«De confirmat azi»: «Nu poate veni» наверху, счёт цветом предупреждения ({first!r})")
        self.ok(not self.js("!!document.querySelector('.dp-ans')"),
                "первый показ главной (вернулись на экран): старые ответы плашками не всплывают")

        # окно визита из плашки: свежий ответ, щелчок по плашке
        self.answer_put(no, "cant")      # новое время ответа — новая пара, плашка снова
        con = sqlite3.connect(str(self.data_dir / "dental.db"), timeout=5)
        con.execute("UPDATE appt_calls SET at = ? WHERE appointment_id = ?",
                    ((datetime.now(timezone.utc) + timedelta(seconds=1)).replace(microsecond=0).isoformat(), int(no)))
        con.commit()
        con.close()
        self.answer_wait(f"document.querySelector('.dp-ans-t[data-appt=\"{no}\"]')", "", 0.6)
        d = self.tap(f"document.querySelector('.dp-ans-t[data-appt=\"{no}\"] .dp-ans-open')", 0.9, DLG)
        seen = [x for x in d["samples"] if x]
        ops = [x[0] for x in seen]
        self.ok(bool(ops) and ops[0] < 0.3 and ops[-1] == 1 and ops == sorted(ops),
                f"окно из плашки: проявляется по кадрам ({ops[:1]} … {ops[-1:]}, кадров {len(ops)})")
        self.ok(len({x[1] for x in seen}) == 1 and self.js("!!document.querySelector('dialog[open] .dp-card-cant')"),
                f"окно из плашки: жёлтая полоса на месте, высота окна по кадрам одна ({sorted({x[1] for x in seen})})")
        self.ok(not d["shifts"], f"окно из плашки: сдвигов раскладки нет ({d['shifts']})")
        self.esc()
        time.sleep(0.4)

        # без движения: плашка и галочка встают сразу
        self.cdp.cmd("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        try:
            self.answer_put(late, "ok")
            d = self.answer_wait(f"document.querySelector('.dp-ans-t[data-appt=\"{late}\"]')", "", 1.0)
        finally:
            self.cdp.cmd("Emulation.setEmulatedMedia", features=[])
        moving = [r for r in d["runs"] if r["dur"] > 0 and r["name"] in ("dp-vin", "dp-toast")]
        self.ok(not moving, f"без движения: «Vin» — без анимаций ({[r['name'] for r in moving]})")
        if self.js("!!document.querySelector('.dp-ans .t-x')"):
            self.js("document.querySelectorAll('.dp-ans .t-x').forEach((b) => b.click()); 1")
        time.sleep(0.4)

    def agenda(self) -> None:
        box = "document.querySelector('details[data-fold=\"agenda\"]')"
        btn = "Array.from(document.querySelectorAll('.ag-view button')).find((b) => b.textContent.trim() === '{t}')"
        place = "(() => {{ const r = {b}.getBoundingClientRect(); return JSON.stringify([Math.round(r.left * 10) / 10, Math.round(r.top * 10) / 10]) }})()"
        self.ok(bool(self.js(f"{box}.open && !!{btn.format(t='compactă')} && !!{btn.format(t='detaliată')}"
                             f" && {btn.format(t='detaliată')}.closest('summary') === {box}.querySelector('summary')")),
                "вид повестки: переключатель стоит в шапке открытого блока")
        for t, compact in (("detaliată", False), ("compactă", True)):
            b = btn.format(t=t)
            x, y, w, h = self.rect(b)
            cx, cy = x + w / 2, y + h / 2
            self.move_to(cx, cy)
            time.sleep(0.2)
            tall = self.js(f"{box}.querySelector('.ag-l').offsetHeight")
            before = json.loads(self.js(place.format(b=b)))
            self.press(cx, cy)
            time.sleep(0.5)
            after = json.loads(self.js(place.format(b=b)))
            under = self.js(f"document.elementFromPoint({cx}, {cy}) === {b}")
            now = self.js(f"{box}.querySelector('.ag-l').offsetHeight")
            self.ok(before == after and bool(under) and self.js(f"{box}.open") and self.js(f"{box}.classList.contains('cmp')") == compact
                    and now != tall,
                    f"«{t}»: кнопка осталась под курсором на месте ({before} → {after}), список {tall} → {now} px, блок открыт")
        head = f"{box}.querySelector('summary b')"
        self.tap(head, 0.6)
        shown = self.js(f"getComputedStyle({box}.querySelector('.ag-view')).display")
        self.ok(not self.js(f"{box}.open") and shown == "none", f"вид повестки: у свёрнутого блока переключателя нет ({shown})")
        self.tap(head, 0.6)
        shown = self.js(f"getComputedStyle({box}.querySelector('.ag-view')).display")
        self.ok(self.js(f"{box}.open") and shown != "none" and self.js(f"{box}.classList.contains('cmp')")
                and self.js("localStorage.getItem('dp_fold:agenda')") == "1",
                f"вид повестки: открыли снова — переключатель на месте, вид тот же, блок помнит, что открыт ({shown})")

    def enter(self, wait: float) -> None:
        """Enter с символом: нажатие без него не отправляет форму и не нажимает кнопку."""
        for kind in ("keyDown", "keyUp"):
            self.cdp.cmd("Input.dispatchKeyEvent", type=kind, key="Enter", code="Enter", windowsVirtualKeyCode=13,
                         **({"text": chr(13)} if kind == "keyDown" else {}))
        self.cdp.drain(wait)

    def focus(self) -> None:
        # Последний целиком свободный час дня: вечер, после засева, записи в прошлое нет.
        where = json.loads(self.js(
            "(() => { const all = Array.from(document.querySelectorAll('.gcell[data-free=\"all\"]:not([disabled])'));"
            " const c = all.at(-1); if (!c) return 'null';"
            " return JSON.stringify([Array.from(document.querySelectorAll('.gcol')).indexOf(c.closest('.gcol')),"
            " c.getAttribute('data-hh')]) })()"))
        self.ok(bool(where) and where[0] >= 0, f"фокус: свободный час для записи есть ({where})")
        if not where or where[0] < 0:
            return
        cell = f"document.querySelectorAll('.gcol')[{where[0]}].querySelector('.gcell[data-hh=\"{where[1]}\"]')"
        ringed = "document.querySelectorAll('.gcell:focus-visible').length"
        opened = "!!document.querySelector('dialog[open] input[placeholder=\"Nume, telefon sau nr. fișei\"]')"
        field = "document.querySelector('dialog[open] input[placeholder=\"{p}\"]')"

        self.tap(cell, 0.8)
        was = self.js(opened)
        self.esc()
        time.sleep(0.6)
        self.ok(bool(was) and not self.js(opened) and self.js(ringed) == 0,
                f"мышь и Esc: окно открылось ({was}) и закрылось, рамки клавиатуры на часе нет ({self.js(ringed)})")

        self.tap(cell, 0.8)
        self.pick("Array.from(document.querySelectorAll('dialog[open] select'))"
                  ".find((s) => Array.from(s.options).some((o) => o.value === '15'))", "15", 0.2)
        self.type_in(field.format(p="Nume, telefon sau nr. fișei"), "Proba Focus", 0.1)
        self.type_in(field.format(p="Telefon"), "069770999", 0.1)
        self.js(f"{field.format(p='Nume, telefon sau nr. fișei')}.focus(); 1")
        self.enter(1.6)
        made = self.js("Array.from(document.querySelectorAll('.gappt')).filter((b) => (b.title || '').includes('Proba Focus')).length")
        free = self.js(f"(() => {{ const c = {cell}; return c ? c.getAttribute('data-free') + (c.disabled ? ' off' : '') : 'null' }})()")
        self.ok(made == 1 and not self.js(opened) and free == "part" and self.js(ringed) == 0,
                f"мышь и Enter: запись внесена ({made}), час остался со свободным отрезком ({free}),"
                f" рамки клавиатуры на нём нет ({self.js(ringed)})")

        # с клавиатуры: последним было нажатие клавиши, фокус из скрипта браузер считает клавиатурным
        had = self.js(f"(() => {{ const c = {cell}; c.focus(); return c.matches(':focus-visible') }})()")
        self.enter(0.8)
        was = self.js(opened)
        self.esc()
        time.sleep(0.6)
        back = self.js(f"(() => {{ const c = {cell}; return document.activeElement === c && c.matches(':focus-visible') }})()")
        self.ok(bool(had) and bool(was) and bool(back) and not self.js(opened),
                f"клавиатура: час с рамкой ({had}) открыл окно клавишей ({was}), после Esc фокус и рамка вернулись ({back})")
        self.js("document.activeElement && document.activeElement.blur(); 1")

    # ---------- импорт пациентов с записями ----------

    def shot(self, name: str) -> None:
        """Кадр страницы целиком в папку $MC_SHOTS (не задана — кадров нет)."""
        folder = os.environ.get("MC_SHOTS")
        if not folder:
            return
        import base64
        # окно во всю высоту страницы: кадр «за окном» рисует шапку и меню там, где стоит прокрутка
        y = self.js("Math.round(scrollY)")
        h = self.js("Math.ceil(document.documentElement.scrollHeight)")
        self.page.size(SIZE[0], max(SIZE[1], h))
        time.sleep(0.4)
        shot = self.cdp.cmd("Page.captureScreenshot", format="png")
        self.page.size(*SIZE)
        self.js(f"window.scrollTo(0, {y}); 1")
        time.sleep(0.3)
        out = pathlib.Path(folder) / f"{self.label.split(' · ')[-1]}-{name}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(base64.b64decode(shot["data"]))

    def pimport(self) -> None:
        if not self.price_dir:
            raise SystemExit("стенд: файл импорта не приготовлен — сценарий pimport не прогнан")
        book = visits_book(self.price_dir, self.round)
        self.round += 1
        # место — от верха документа: щелчок прокручивает страницу к кнопке, а полоса шагов от этого не едет
        frame = ("() => { const st = document.querySelector('.pi .pi-steps'); const f = document.querySelector('.pi .pi-file');"
                 " if (!st) return null; const y = scrollY, r = st.getBoundingClientRect();"
                 " return [Math.round(r.top + y), Math.round(r.height), f ? Math.round(f.getBoundingClientRect().top + y) : null,"
                 " f ? f.offsetHeight : null]; }")
        self.page.go("/admin/patients/import")
        time.sleep(1.2)
        self.ok(self.js("!!document.querySelector('.pi .pi-pick')"), "импорт: экран открылся на шаге «Fișier»")
        self.shot("1-fisier")
        d = self.file_in(book, 2.5, frame, selector=".pi input[type=file]")
        steps = [s for s in d["samples"] if s]
        self.ok(self.js("!!document.querySelector('.pi .pi-preview')"), "импорт: файл прочитан — шаг «Coloane»")
        self.shot("2-coloane")
        seen = steps[-1:]
        d = self.tap(BY_TEXT.format(sel=".pi .pi-cols .dp-btn", text="Verifică"), 1.6, frame)
        seen += [s for s in d["samples"] if s and s[2] is not None]
        self.ok(self.js("!!document.querySelector('.pi .pi-docs')"), "импорт: незнакомый врач — шаг «Medici»")
        self.ok(self.js("Array.from(document.querySelectorAll('.pi-docs option')).some((o) => o.textContent === 'Fără medic — nu programa')"),
                "импорт, «Medici»: «Fără medic» с датой записи значит «не programa»")
        self.shot("3-medici")
        d = self.tap(BY_TEXT.format(sel=".pi .pi-docs .dp-btn", text="Continuă"), 1.0, frame)
        seen += [s for s in d["samples"] if s and s[2] is not None]
        self.ok(self.js("!!document.querySelector('.pi .pi-visits')"), "импорт: «Verificare» с блоком «Programări din fișier»")
        looks = sorted({tuple(x) for x in seen})
        self.ok(len(looks) == 1, f"импорт: полоса шагов и карточка файла на одном месте на каждом шаге ({looks[:3]})")

        # галочки и процедура: перепроверка файла, а галочка и всё выше блока на месте
        past = "document.querySelector('.pi .pi-visits input[type=checkbox]')"
        place = ("() => { const b = " + past + "; const v = document.querySelector('.pi .pi-visits');"
                 " const c = document.querySelector('.pi .pi-check > .pi-counts'); if (!b || !v) return null;"
                 " const r = b.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.left),"
                 " Math.round(v.getBoundingClientRect().top), c ? Math.round(c.getBoundingClientRect().top) : null]; }")
        self.js(f"{past}.scrollIntoView({{block: 'center'}}); 1")
        time.sleep(0.4)
        before = self.at(BY_TEXT.format(sel=".pi .pi-visits .pi-count", text="Programări noi"))
        seen = []
        reqs = []
        for _ in range(2):
            d = self.tap(past, 1.2, place)
            seen += d["samples"]
            reqs += [r["status"] for r in d["res"] if "/pimport/check" in r["name"]]
        sel = "document.querySelector('.pi .pi-visits .pi-svc select')"
        d = self.pick(sel, self.js(f"{sel}.options[1].value"), 1.2, place)
        seen += d["samples"]
        reqs += [r["status"] for r in d["res"] if "/pimport/check" in r["name"]]
        looks = sorted({tuple(x) for x in seen if x})
        self.ok(reqs == [200, 200, 200], f"импорт: галочки и процедура перепроверяют файл ({reqs})")
        # сдвиги раскладки НИЖЕ блока законны: ответ меняет группы визитов под галочками
        self.ok(len(looks) == 1,
                f"импорт: галочка, блок и счётчики выше на месте на каждом кадре перепроверки ({looks[:3]})")
        self.ok(before == self.at(BY_TEXT.format(sel=".pi .pi-visits .pi-count", text="Programări noi")),
                "импорт: счётчики визитов на месте после перепроверки")
        self.js("window.scrollTo(0, 0); 1")
        self.shot("4-verificare")

        # импорт: вопрос своим окном, итог со строкой визитов
        go = BY_TEXT.format(sel=".pi .pi-acts .dp-btn.pri", text="Importă")
        said = self.js(f"{go}.textContent")
        self.tap(go, 0.8)
        d = self.tap("Array.from(document.querySelectorAll('dialog.dp-ask button')).find((b) => b.textContent.trim() === 'Importă')", 3.0)
        runs = [r["status"] for r in d["res"] if "/pimport/run" in r["name"]]
        done = self.js("Array.from(document.querySelectorAll('.pi .pi-done .pi-done-n')).map((x) => x.textContent).join(' | ')")
        self.ok(bool(runs) and set(runs) == {200} and "programări puse" in (done or ""),
                f"импорт: «{said.strip()}» — порции {runs}, итог «{done}»")
        self.shot("5-final")


    # ---------- прайс и поиск услуги ----------

    def at(self, finder: str):
        """Прямоугольник без прокрутки к элементу: место там, где его видит человек."""
        v = self.js(f"(() => {{ const e = {finder}; if (!e) return null; const r = e.getBoundingClientRect();"
                    " return JSON.stringify([Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]) })()")
        return json.loads(v) if v else None

    def file_in(self, path: pathlib.Path, wait: float, sample: str = "", selector: str = "[data-testid=tf-file]") -> dict:
        """Файл в поле выбора окна импорта — как его кладёт системное окно выбора."""
        self.js(f"__mc.sample = {sample or 'null'}; __mc.reset(); 1")
        doc = self.cdp.cmd("DOM.getDocument", depth=-1)
        node = self.cdp.cmd("DOM.querySelector", nodeId=doc["root"]["nodeId"], selector=selector)
        self.cdp.cmd("DOM.setFileInputFiles", files=[str(path)], nodeId=node["nodeId"])
        self.cdp.drain(wait)
        return self.take()

    def chars(self, text: str, wait: float, sample: str = "") -> dict:
        """Набор с клавиатуры по букве — как печатает человек (список меняет высоту на каждой)."""
        self.js(f"__mc.sample = {sample or 'null'}; __mc.reset(); 1")
        for ch in text:
            self.cdp.cmd("Input.insertText", text=ch)
            time.sleep(0.04)
        self.cdp.drain(wait)
        return self.take()

    def tarife(self) -> None:
        if not self.price_dir:
            raise SystemExit("стенд: прайс не засеян — сценарий tarife не прогнан")
        m = self.cdp.cmd
        csv_file = price_csv(self.price_dir, self.round)
        rail = "document.querySelectorAll('.tf .dp-rail button.dp-ri')[{i}]"
        head = ("() => { const h = document.querySelector('.tf .st-head'); const t = document.querySelector('.tf .tf-tbl thead');"
                " const f = document.querySelector('.tf .tf-find input'); const r = f.getBoundingClientRect();"
                " return [h.offsetHeight, Math.round(t.getBoundingClientRect().top),"
                " Array.from(t.querySelectorAll('th')).map((x) => x.offsetWidth).join(','), Math.round(r.left), Math.round(r.width)]; }")
        self.tap("document.querySelector('a[href=\"/admin/tarife\"]')", 1.6)
        self.ok(self.js("location.pathname") == "/admin/tarife" and self.js("!!document.querySelector('.tf .tf-tbl')"),
                "прайс: экран открылся из меню")

        # 1. меню категорий: шапка, верх таблицы, ширины колонок и место поля поиска — одни. С верха страницы и
        # без прокрутки к пункту: вид чуть длиннее окна (над экраном баннер) прокручивался щелчком стенда на
        # пиксель, следующий вид короче окна возвращал прокрутку к нулю — «скачок» делал сам стенд.
        self.js("window.scrollTo(0, 0); 1")
        time.sleep(0.2)
        seen, moved = [], []
        for i in (1, 2, 3, 0):
            before = self.at(rail.format(i=i))
            if not before or before[1] < 0 or before[1] + before[3] > self.js("innerHeight"):
                raise SystemExit(f"стенд: пункт меню прайса {i} не виден с верха страницы ({before})"
                                 " — сценарий tarife не прогнан")
            seen += self.tap(rail.format(i=i), 0.5, head, scroll=False)["samples"]
            moved.append(before == self.at(rail.format(i=i)))
        looks = sorted({tuple(s) for s in seen if s})
        self.ok(len(looks) == 1 and all(moved),
                f"прайс, меню: шапка, таблица и колонки одни во всех видах, пункт меню под курсором ({looks[:3]}, {moved})")
        # 2. поиск: поле не сужается с первой буквой и не растёт с пустым
        find = "document.querySelector('.tf .tf-find input')"
        seen = []
        for text in ("c", "coroana", "zzz", ""):
            seen += self.type_in(find, text, 0.35, head)["samples"]
        looks = sorted({tuple(s) for s in seen if s})
        self.ok(len(looks) == 1, f"прайс, поиск: поле, шапка и таблица на месте с числом найденного и без ({looks[:3]})")

        # 3. плитка ↔ правка: строка той же высоты, соседи и колонки на месте, «Gata» — на месте карандаша
        pen = "document.querySelectorAll('.tf tbody tr[data-row]:not(.tf-new) .tf-act .tf-pen')[2]"
        prow = "document.querySelectorAll('.tf tbody tr[data-row]:not(.tf-new)')[2]"
        pnext = f"{prow}.nextElementSibling"
        cols = "Array.from(document.querySelectorAll('.tf .tf-tbl thead th')).map((x) => x.offsetWidth).join(',')"
        self.js(f"{prow}.scrollIntoView({{block: 'center'}}); 1")
        time.sleep(0.3)
        p0, q0, c0, b0 = self.at(prow), self.at(pnext), self.js(cols), self.at(pen)
        d = self.tap(pen, 0.6)
        g0 = self.at(f"{prow}.querySelector('.tf-act .tf-pen')")
        opened = self.js(f"{prow}.classList.contains('tf-open') && !!{prow}.querySelector('input')")
        self.ok(opened and self.at(prow) == p0 and self.at(pnext) == q0 and self.js(cols) == c0 and not d["shifts"],
                f"прайс, карандаш: строка открыта той же высоты, соседняя и колонки на месте ({p0} → {self.at(prow)},"
                f" {q0} → {self.at(pnext)}, колонки {c0} → {self.js(cols)}, сдвиги {d['shifts']})")
        self.ok(g0 == b0, f"прайс, карандаш: «Gata» стоит на месте карандаша ({b0} → {g0})")
        d = self.tap(f"{prow}.querySelector('.tf-act .tf-pen')", 0.6)
        closed = self.js(f"!{prow}.classList.contains('tf-open') && !{prow}.querySelector('input')")
        self.ok(closed and self.at(prow) == p0 and self.at(pnext) == q0 and not d["shifts"],
                f"прайс, «Gata»: строка снова плитка той же высоты ({self.at(prow)}, сдвиги {d['shifts']})")
        # «Renunță» стоит в липкой полосе: `tap` прокручивает к ней страницу, поэтому место строк — от верха таблицы
        rel = ("(() => {{ const t = document.querySelector('.tf .tf-tbl').getBoundingClientRect();"
               " return [{r}, {n}].map((e) => {{ const b = e.getBoundingClientRect(); return [Math.round(b.top - t.top), Math.round(b.height)]; }}); }})()")
        self.tap(pen, 0.4)
        self.type_in(f"{prow}.querySelector('.tf-price')", str(777 + self.round), 0.3)
        r0 = self.js(rel.format(r=prow, n=pnext))
        d = self.tap(BY_TEXT.format(sel=".tf .tf-save button", text="Renunță"), 0.6)
        n_open = self.js("document.querySelectorAll('.tf tbody tr.tf-open').length")
        r1 = self.js(rel.format(r=prow, n=pnext))
        self.ok(n_open == 0 and r1 == r0 and not d["shifts"],
                f"прайс, «Renunță»: строки снова плитки, ничего не съехало (открытых {n_open}, от верха таблицы {r0} → {r1},"
                f" сдвиги {d['shifts']})")

        # 4. удаление строки: строка той же высоты, отмена — на месте корзины, ниже ничего не съезжает
        first = "document.querySelector('.tf tbody tr[data-row]:not(.tf-new):has(.tf-pen)')"
        self.js(f"{first}.scrollIntoView({{block: 'center'}}); 1")
        time.sleep(0.3)
        self.js("(() => { const r = Array.from(document.querySelectorAll('.tf tbody tr[data-row]:not(.tf-new)'))"
                ".find((x) => !x.querySelector('.tf-chip.mute')); r.querySelector('.tf-pen').click(); return 1; })()")
        time.sleep(0.4)
        trash = "document.querySelector('.tf tbody tr.tf-open .tf-del')"
        row = f"{trash}.closest('tr')"
        nxt = "document.querySelector('.tf tbody tr.tf-gone, .tf tbody tr.tf-open:has(.tf-del)').nextElementSibling"
        r0, n0, t0 = self.at(row), self.at(nxt), self.at(trash)
        self.tap(trash, 0.8)
        d = self.tap("Array.from(document.querySelectorAll('dialog.dp-ask button')).find((b) => b.textContent.includes('Șterge'))", 0.6)
        row = "document.querySelector('.tf tbody tr.tf-gone')"
        undo = f"{row}.querySelector('.tf-act .tf-undo')"
        u = self.at(undo)
        near = bool(u) and abs((u[0] + u[2] / 2) - (t0[0] + t0[2] / 2)) <= 2 and abs((u[1] + u[3] / 2) - (t0[1] + t0[3] / 2)) <= 2
        self.ok(self.at(row) == r0 and self.at(nxt) == n0 and not d["shifts"],
                f"прайс, удаление: строка той же высоты, следующая на месте ({r0} → {self.at(row)}, {n0} → {self.at(nxt)},"
                f" сдвиги {d['shifts']})")
        self.ok(near and u[0] + u[2] <= self.at(row)[0] + self.at(row)[2],
                f"прайс, удаление: отмена стоит на месте корзины и в строке целиком (корзина {t0}, отмена {u})")
        self.tap(undo, 0.4)
        # после отмены правки нет и полоса погашена (`inert`): строку закрывает её «Gata»
        self.js("document.querySelectorAll('.tf tbody tr.tf-open .tf-pen').forEach((b) => b.click()); 1")
        time.sleep(0.3)

        # 5. полоса записи: проявляется, у прокрученной до низа страницы запись ничего не сдвигает
        bar = "document.querySelector('.tf .tf-save')"
        last = "Array.from(document.querySelectorAll('.tf tbody tr[data-row] .tf-price')).at(-1)"
        lastpen = "Array.from(document.querySelectorAll('.tf tbody tr[data-row] .tf-pen')).at(-1)"
        look = ("() => { const b = " + bar + "; return b ? [Number(getComputedStyle(b).opacity), getComputedStyle(b).visibility,"
                " Math.round(b.getBoundingClientRect().top)] : null; }")
        self.js("window.scrollTo(0, document.documentElement.scrollHeight); 1")
        time.sleep(0.3)
        self.js(f"{lastpen}.click(); 1")
        time.sleep(0.4)
        n_open = self.js("document.querySelectorAll('.tf tbody tr.tf-open').length")
        d = self.type_in(last, str(4321 + self.round), 0.5, look)   # своё число у каждого прохода: иначе правки нет
        ops = [s[0] for s in d["samples"] if s and s[1] == "visible"]
        fade = [r for r in d["runs"] if "tf-save" in r["target"] and r["name"] == "opacity"]
        self.ok(bool(ops) and ops[0] < 0.5 and ops[-1] == 1 and bool(fade) and not d["shifts"],
                f"прайс, полоса записи: проявляется переходом с первой правкой ({ops[:1]} … {ops[-1:]}, переходов {len(fade)},"
                f" открытых строк {n_open})")
        self.js("window.scrollTo(0, document.documentElement.scrollHeight); 1")
        time.sleep(0.3)
        # строка, а не поле: после записи строка снова плитка, поля в ней нет — место то же
        lastrow = f"{last}.closest('tr')"
        self.js(f"window.__mcRow = {lastrow}; 1")
        lastrow = "window.__mcRow"
        y0, s0 = self.at(lastrow), self.js("Math.round(scrollY)")
        x, y = self.page.center(BY_TEXT.format(sel=".tf .tf-save button", text="Salvează"))
        self.js("__mc.sample = null; __mc.reset(); 1")
        for t in ("mousePressed", "mouseReleased"):
            m("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)
        self.cdp.drain(1.0)
        d = self.take()
        posts = [r["status"] for r in d["res"] if r["name"].startswith("/api/tarife")]
        self.ok(posts == [200] and self.at(lastrow) == y0 and self.js("Math.round(scrollY)") == s0 and not d["shifts"],
                f"прайс, запись внизу страницы: ничего не съехало (строка {y0} → {self.at(lastrow)}, прокрутка {s0} →"
                f" {self.js('Math.round(scrollY)')}, ответ {posts}, сдвиги {d['shifts']})")
        self.ok(self.js(f"(() => {{ const b = {bar}; return !b || getComputedStyle(b).visibility === 'hidden' }})()"),
                "прайс: после записи полосы не видно")
        self.js("window.scrollTo(0, 0); 1")
        time.sleep(0.3)

        # 6. окно категории: одной высоты с отказом и без; три закрытия гаснут
        cat = "document.querySelector('dialog.tf-dlg:not(.tf-imp)')"
        cbox = BOX.format(dlg=cat)
        ren = BY_TEXT.format(sel=".tf .rg-btn", text="Redenumește")
        self.tap(rail.format(i=1), 0.4)
        seen = self.tap(ren, 0.8, cbox)["samples"]
        seen += self.type_in(f"{cat}.querySelector('input')", "", 0.2, cbox)["samples"]
        seen += self.tap(BY_TEXT.format(sel="dialog.tf-dlg .rg-dlg-f button", text="Salvează"), 0.4, cbox)["samples"]
        said = self.js(f"{cat}.querySelector('.st-err').textContent")
        seen += self.type_in(f"{cat}.querySelector('input')", "Terapie", 0.2, cbox)["samples"]
        sizes = sorted({(s[0], s[1]) for s in seen if s and s[2]})
        self.ok(bool(said) and len(sizes) == 1, f"окно категории: место и высота одни с отказом «{said}» и без ({sizes})")
        self.fades("окно категории, Esc", cat, self.key("Escape", 27, 0.8, cbox))
        self.tap(ren, 0.8)
        self.fades("окно категории, крестик", cat, self.tap(f"{cat}.querySelector('.rg-x')", 0.8, cbox))
        self.tap(ren, 0.8)
        self.type_in(f"{cat}.querySelector('input')", f"Terapie {self.round}", 0.2)
        self.fades("окно категории, после записи", cat,
                   self.tap(BY_TEXT.format(sel="dialog.tf-dlg .rg-dlg-f button", text="Salvează"), 1.2, cbox))

        # 7. окно импорта: место и высота одни до файла, со сравнением и на каждой вкладке; вкладки не толкают соседей
        imp = "document.querySelector('dialog.tf-imp')"
        ibox = BOX.format(dlg=imp)
        btn = BY_TEXT.format(sel=".tf .rg-btn", text="Importă")
        self.tap(rail.format(i=0), 0.4)
        seen = self.tap(btn, 0.8, ibox)["samples"]
        seen += self.file_in(csv_file, 2.0, ibox)["samples"]
        tabs = f"{imp}.querySelectorAll('.tf-imp-tabs button')"
        n = self.js(f"{tabs}.length")
        self.ok(n == 4, f"окно импорта: файл проверен, вкладок сравнения {n}")
        # края вкладок — в долях пикселя: округление прямоугольника делает из 1/64 px целый пиксель
        edges = f"JSON.stringify(Array.from({tabs}).map((b) => {{ const r = b.getBoundingClientRect(); return [r.left, r.right]; }}).flat())"
        rows = []
        for i in (1, 2, 3, 0):
            seen += self.tap(f"{tabs}[{i}]", 0.35, ibox)["samples"]
            rows.append(json.loads(self.js(edges)))
        spread = max(max(col) - min(col) for col in zip(*rows))
        sizes = sorted({(s[0], s[1]) for s in seen if s and s[2]})
        self.ok(len(sizes) == 1, f"окно импорта: место и высота одни до файла, со сравнением и на вкладках ({sizes})")
        self.ok(spread < 0.5, f"окно импорта: нажатая вкладка не толкает соседей (края вкладок гуляют на {spread:.2f} px)")
        self.fades("окно импорта, Esc", imp, self.key("Escape", 27, 0.8, ibox))
        self.tap(btn, 0.8)
        self.fades("окно импорта, крестик", imp, self.tap(f"{imp}.querySelector('.rg-x')", 0.8, ibox))
        self.tap(btn, 0.8)
        self.file_in(csv_file, 2.0)
        d = self.tap(BY_TEXT.format(sel="dialog.tf-imp .rg-dlg-f button", text="Importă:"), 2.5, ibox)
        runs = [r["status"] for r in d["res"] if "/import/run" in r["name"]]
        self.ok(runs == [200], f"окно импорта: импорт прошёл ({runs})")
        self.fades("окно импорта, после импорта", imp, d)

        # 8. уход с правкой — вопрос своим окном, проявляется
        ask = ("() => { const d = document.querySelector('dialog.dp-ask'); return d && d.open ? Number(getComputedStyle(d).opacity) : null; }")
        self.js("document.querySelectorAll('.tf tbody tr[data-row] .tf-pen')[1].click(); 1")
        time.sleep(0.3)
        self.type_in("document.querySelectorAll('.tf tbody tr[data-row] .tf-price')[0]", "1111", 0.3)
        d = self.tap(BY_TEXT.format(sel="nav a, .side a", text="Pacienți"), 0.6, ask)
        ops = [s for s in d["samples"] if s is not None]
        self.ok(bool(ops) and ops[0] < 0.5 and ops[-1] == 1 and self.js("location.pathname") == "/admin/tarife",
                f"уход с правкой: вопрос проявляется, экран остался ({ops[:1]} … {ops[-1:]})")
        self.esc()
        time.sleep(0.5)

        # 9. без движения: полоса встаёт и уходит без перехода
        m("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        try:
            self.tap(BY_TEXT.format(sel=".tf .tf-save button", text="Renunță"), 0.4)
            self.js("document.querySelectorAll('.tf tbody tr[data-row] .tf-pen')[1].click(); 1")
            time.sleep(0.3)
            d = self.type_in("document.querySelectorAll('.tf tbody tr[data-row] .tf-price')[0]", "2222", 0.4, look)
            first = next((s for s in d["samples"] if s and s[1] == "visible"), None)
            slow = [r for r in d["runs"] if "tf-save" in r["target"] and r["dur"] > 0]
            self.ok(first is not None and first[0] == 1 and not slow,
                    f"без движения: полоса записи встаёт целиком с первого кадра ({first}, переходов {len(slow)})")
            self.tap(BY_TEXT.format(sel=".tf .tf-save button", text="Renunță"), 0.3)
            d = self.tap(btn, 0.4, ibox)
            first = next((s for s in d["samples"] if s), None)
            self.ok(first is not None and first[3] == 1, f"без движения: окно импорта стоит целиком с первого кадра ({first})")
            d = self.key("Escape", 27, 0.3, ibox)
            self.ok(self.js(f"{imp} === null") and not [r for r in d["runs"] if r["dur"] > 0 and r["target"].startswith("dialog")],
                    "без движения: окно импорта ушло из дерева без перехода")
        finally:
            m("Emulation.setEmulatedMedia", features=[])

        # 10. «Setări › Servicii»: карандаш раскрывает фишу под сводкой — сводка той же высоты, кнопка на месте,
        #     фиша сразу под строкой и проявляется ступенью; «Gata» её уносит, соседняя строка возвращается
        self.page.go("/admin/settings/services")
        time.sleep(1.2)
        sums = "document.querySelectorAll('.dp-react-root table.sv-tbl tbody tr.sv-sum')"
        srow, snext = f"{sums}[1]", f"{sums}[2]"
        spanel = f"(() => {{ const n = {srow}.nextElementSibling; return n && n.matches('tr.sv-panel') ? n : null }})()"
        spen = f"{srow}.querySelector('td.sv-act .sv-ib')"
        self.js(f"{spen}.scrollIntoView({{block: 'center'}}); 1")   # `tap` ставит кнопку в центр сам — до замера
        time.sleep(0.3)
        s0, t0, b0 = self.at(srow), self.at(snext), self.at(spen)
        step = self.js("getComputedStyle(document.documentElement).getPropertyValue('--dur-fast').trim()")
        want = float(step.rstrip("ms").rstrip("s")) * (1 if step.endswith("ms") else 1000) if step else -1
        d = self.tap(spen, 0.6)
        pan = self.at(spanel)
        fields = self.js(f"(() => {{ const p = {spanel}; return p ? p.querySelectorAll('input[type=text]').length : 0 }})()")
        fade = [r["dur"] for r in d["runs"] if r["name"] == "opacity" and r["target"].startswith("td")]
        under = bool(pan) and abs(pan[1] - (s0[1] + s0[3])) <= 1
        moved = bool(pan) and abs(self.at(snext)[1] - (t0[1] + pan[3])) <= 1
        self.ok(fields >= 2 and under and moved and self.at(srow) == s0 and self.at(spen) == b0,
                f"Setări › Servicii, карандаш: фиша под сводкой, сводка той же высоты, кнопка на месте ({s0} → {self.at(srow)},"
                f" фиша {pan}, полей {fields}, соседняя {t0} → {self.at(snext)}, кнопка {b0} → {self.at(spen)})")
        self.ok(len(fade) == 1 and abs(fade[0] - want) < 1, f"Setări › Servicii: фиша проявляется ступенью ({fade} мс, ступень {want})")
        d = self.tap(spen, 0.6)
        self.ok(self.js(f"{spanel} === null") and self.at(srow) == s0 and self.at(snext) == t0 and self.at(spen) == b0,
                f"Setări › Servicii, «Gata»: фиши нет, сводка и соседняя на прежнем месте ({self.at(srow)}, {self.at(snext)})")
        self.round += 1

    def picker(self) -> None:
        if not self.pid:
            raise SystemExit("стенд: фиша с планом не засеяна — сценарий picker не прогнан")
        lst = ("() => {{ const f = {field}; const l = document.querySelector('.dp-svc-list'); const d = f.closest('dialog');"
               " const a = f.getBoundingClientRect(); const b = l ? l.getBoundingClientRect() : null;"
               " return [Math.round(a.top), Math.round(a.left), b ? Math.round(b.top - a.bottom) : null, b ? Math.round(b.height) : 0,"
               " d ? d.offsetTop : -1, d ? d.offsetHeight : -1]; }}")

        def clear(field: str) -> None:
            self.type_in(field, "", 0.2)
            self.js("document.activeElement && document.activeElement.blur(); 1")
            time.sleep(0.2)

        def drive(where: str, field: str) -> None:
            """Щелчок, ↓, набор (список меняет высоту), Esc, набор и Enter: поле, окно и список на местах."""
            s = lst.format(field=field)
            clear(field)
            seen = self.tap(field, 0.4, s)["samples"]
            seen += self.key("ArrowDown", 40, 0.25, s)["samples"]
            seen += self.chars("coroana", 0.4, s)["samples"]
            grew = sorted({x[3] for x in seen if x and x[2] is not None})
            d = self.key("Escape", 27, 0.3, s)
            seen += d["samples"]
            esc_ok = self.js("!!document.querySelector('.dp-svc-list')") is False and (
                where == "фиша" or where == "шаблон" or self.js(f"!!{field}.closest('dialog[open]')"))
            clear(field)
            self.tap(field, 0.3)
            seen += self.chars("coroana zirc", 0.3, s)["samples"]
            seen += self.key("Enter", 13, 0.5, s)["samples"]
            picked = self.js(f"{field}.value")
            frames = [x for x in seen if x]
            places = sorted({(x[0], x[1], x[4], x[5]) for x in frames})
            gaps = sorted({x[2] for x in frames if x[2] is not None})
            self.ok(len(places) == 1, f"поиск услуги, {where}: поле и окно на месте весь сеанс (поле, окно: {places[:3]})")
            self.ok(len(grew) > 1 and len(gaps) == 1 and 0 <= gaps[0] <= 8,
                    f"поиск услуги, {where}: список меняет высоту ({grew[:4]}) и стоит под полем ({gaps})")
            self.ok(esc_ok and picked == "Coroană din zirconiu",
                    f"поиск услуги, {where}: Esc закрыл только список, Enter выбрал строку («{picked}»)")

        # уход со страницы с черновиком спрашивал бы Edge (beforeunload) — сценарий не о нём
        hook = self.cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=NO_UNLOAD)["identifier"]
        try:
            self._picker(drive)
        finally:
            self.cdp.cmd("Page.removeScriptToEvaluateOnNewDocument", identifier=hook)

    def _picker(self, drive) -> None:
        # 1. форма плана фиши
        self.page.go(f"/admin/patient/{self.pid}?tab=plan")
        time.sleep(0.8)
        self.tap("document.querySelector('.plan-add > button')", 0.6)
        drive("фиша", "document.querySelector('.dp-svc input')")
        # 2. «Editează procedura»
        edit = "document.querySelector('dialog.dp-plan-edit')"
        self.tap("document.querySelector('.plan-row .pact .dp-more')", 0.5)
        self.tap(BY_TEXT.format(sel=".dp-cmenu [role=menuitem]", text="Editează"), 0.8)
        drive("«Editează procedura»", f"{edit}.querySelector('.dp-svc input')")
        self.esc()
        time.sleep(0.6)
        # 3. «Adaugă în plan · dintele 36» с одонтограммы
        self.page.go(f"/admin/patient/{self.pid}/odontograma")
        time.sleep(1.4)
        self.tap("document.querySelector('.odop .arch .tooth-btn[data-n=\"36\"]')", 0.5, button="right")
        self.tap(BY_TEXT.format(sel=".dp-cmenu [role=menuitem]", text="Adaugă în plan"), 0.8)
        drive("окно с зуба", "document.querySelector('dialog.dp-plan-dlg .dp-svc input')")
        self.esc()
        time.sleep(0.6)
        # 4. строка шаблона в «Setări › Șabloane › Plan de tratament»
        self.page.go("/admin/settings/templates?tab=plan")
        time.sleep(1.0)
        drive("шаблон", "document.querySelectorAll('.pt-table .dp-svc input')[1]")
        # 5. окно в стиле Sticlă: у окна backdrop-filter, и `fixed` внутри него считался бы от окна —
        #    список уезжал на высоту окна вниз и резался краем. Прогон стилем Clar этого не видит, поэтому
        #    окно правки здесь проходится и в Sticlă (стиль возвращается прежним).
        was = self.js("document.documentElement.dataset.style")
        if was != "sticla":
            theme = {"primary": "#0E9F8A", "custom": "", "menu": "soft"}
            r = self.client.post_json("/api/settings/theme", {"style": "sticla", **theme})
            try:
                self.ok(r.msg == "ok_theme", f"поиск услуги: стиль Sticlă включён ({r.msg})")
                self.page.go(f"/admin/patient/{self.pid}?tab=plan")
                time.sleep(0.8)
                self.tap("document.querySelector('.plan-row .pact .dp-more')", 0.5)
                self.tap(BY_TEXT.format(sel=".dp-cmenu [role=menuitem]", text="Editează"), 0.8)
                drive("«Editează procedura» в Sticlă", f"{edit}.querySelector('.dp-svc input')")
                self.esc()
                time.sleep(0.6)
            finally:
                self.client.post_json("/api/settings/theme", {"style": was or "clar", **theme})

    def own_appt(self, own: tuple[str, str], what: str) -> str:
        """Своя запись «programată» сценария `what` (имя и телефон — `own`) на целиком свободный час сетки,
        не ближе двух часов от «сейчас», как у `answer_seed`; возвращает её номер — по имени в `title` блока.
        Общий засев к очереди сценария съеден соседями (статусы, уход, закрытие), и что от него осталось,
        зависит от их порядка и числа."""
        name, phone = own
        t = datetime.now(TZ)
        t = t.hour + t.minute / 60
        cells = json.loads(self.js(
            "JSON.stringify(Array.from(document.querySelectorAll('.gcol[data-dk] .gcell[data-free=\"all\"]:not([disabled])'))"
            ".map((c) => [c.closest('.gcol').dataset.dk, Number(c.dataset.h)]))"))
        cells = [(dk, h) for dk, h in cells if abs(h - t) >= 2]
        if not cells:
            raise SystemExit(f"стенд: на сетке нет свободного часа не ближе двух от «сейчас» — сценарий {what} не прогнан")
        dk, h = cells[0]
        r = self.client.post_json("/api/schedule/appointments", {
            "date": self.day, "time": f"{h:02d}:00", "doctor": dk, "service": "pain", "name": name, "phone": phone})
        if r.status != 200:
            raise SystemExit(f"засев {what} не удался ({h:02d}:00 {dk}): {r.status} {r.body[:120]}")
        self.home()
        found = json.loads(self.js("JSON.stringify(Array.from(document.querySelectorAll('.gappt[data-st=\"confirmed\"]'))"
                                   ".map((a) => [a.dataset.appt, a.title || '']))"))
        aid = next((a for a, title in found if name in title), "")
        if not aid:
            raise SystemExit(f"стенд: своя запись сценария {what} («{name}») не «programată» на экране — сценарий не прогнан")
        return aid

    def nextvisit(self) -> None:
        """«Finalizat» в окне визита: окно остаётся, блок следующего визита его не подращивает; «2 săptămâni»
        открывает окно записи со строкой «откуда запись» на месте с первого кадра. Запись своя (`NEXT_OWN`)."""
        aid = self.own_appt(NEXT_OWN, "nextvisit")
        self.tap(TILE.format(id=aid), 0.9)
        fin = "Array.from(document.querySelectorAll('dialog[open] button')).find((b) => b.textContent.trim() === 'Finalizat')"
        if not self.js(f"!!({fin})"):
            raise SystemExit("стенд: в окне своей записи нет кнопки «Finalizat» — сценарий nextvisit не прогнан")
        smp = ("() => { const d = document.querySelector('dialog[open]'); if (!d) return null;"
               " const nx = d.querySelector('.dp-card-nx');"
               " return [d.offsetTop, d.offsetHeight, !!d.querySelector('.dp-card-done'),"
               " nx ? (nx.getAttribute('aria-busy') ? 1 : 2) : 0, d.querySelectorAll('.dp-card-wk').length]; }")
        d = self.tap(fin, 2.2, smp)
        seen = [s for s in d["samples"] if s]
        after = [s for s in seen if s[2] or s[3]]
        last = seen[-1] if seen else [0, 0, False, 0, 0]
        self.ok(bool(after) and last[2] and last[3] == 2 and last[4] == 4,
                f"следующий визит: после «Finalizat» окно осталось — зелёная строка, блок и четыре кнопки ({last[2:]})")
        self.ok(bool(after) and all(s[2] and s[3] for s in after),
                "следующий визит: зелёная строка и место блока приходят одним кадром"
                f" (кадров с одним без другого: {sum(1 for s in after if not (s[2] and s[3]))})")
        places = sorted({(s[0], s[1]) for s in after})
        self.ok(len(places) == 1,
                f"следующий визит: блок, получив ответ, окно не двигает и не подращивает ({places[:4]};"
                f" кадров «ответ в пути» {sum(1 for s in after if s[3] == 1)})")
        wk = "Array.from(document.querySelectorAll('dialog[open] .dp-card-wk')).find((b) => b.textContent.includes('2 săptămâni'))"
        add = ("() => { const d = document.querySelector('dialog.dp-adddlg[open]'); if (!d) return null;"
               " const n = d.querySelector('.dp-addnote'); const f = d.querySelector('form');"
               " return [d.offsetTop, d.offsetHeight, n ? n.offsetTop : null, n ? n.offsetHeight : null,"
               " f ? f.offsetTop : null]; }")
        d = self.tap(wk, 2.5, add)
        seen = [s for s in d["samples"] if s]
        chip = self.js("(() => { const c = document.querySelector('dialog.dp-adddlg[open] .dp-pick-chip');"
                       " return c ? c.getAttribute('aria-label') || '' : ''; })()")
        head = self.js("(() => { const h = document.querySelector('dialog.dp-adddlg[open] .dlg-head span');"
                       " return h ? h.textContent.trim() : ''; })()")
        self.ok(bool(seen) and head == "Următoarea programare" and chip.startswith(NEXT_OWN[0])
                and self.js("document.querySelectorAll('dialog[open]').length") == 1,
                f"следующий визит: «2 săptămâni» открыло окно записи с выбранной фишей («{head}», «{chip}»), окно визита закрыто")
        self.ok(bool(seen) and all(s[2] is not None for s in seen) and len({tuple(s) for s in seen}) == 1,
                "следующий визит: строка над формой стоит с первого кадра, окно и форма на одном месте"
                f" ({sorted({tuple(s) for s in seen})[:3]})")
        self.esc()
        time.sleep(0.6)
        # тот же визит из журнала, уже завершённый: блок приходит ответом после открытия окна
        self.home()
        d = self.tap(TILE.format(id=aid), 1.6, smp)
        seen = [s for s in d["samples"] if s]
        tail = seen[-1] if seen else [0, 0, True, 0, 0]
        self.ok(bool(seen) and not any(s[2] for s in seen) and tail[3] == 2 and tail[4] == 4,
                f"следующий визит: завершённый из журнала — блок с кнопками, без зелёной строки ({tail[2:]})")
        self.ok(bool(seen) and len({(s[0], s[1]) for s in seen}) == 1,
                f"следующий визит: завершённый из журнала — одна высота окна от открытия ({sorted({(s[0], s[1]) for s in seen})[:4]})")
        self.esc()
        time.sleep(0.6)

    def pid_of(self, name: str) -> int:
        r = self.client.get("/api/patients?q=" + name.split()[0].lower())
        rows = json.loads(r.body).get("data", {}).get("rows", []) if r.status == 200 else []
        pid = next((x["id"] for x in rows if x.get("name") == name), 0)
        if not pid:
            raise SystemExit(f"стенд: фиша «{name}» не найдена поиском ({r.status})")
        return pid

    def nextvisit_busy(self) -> None:
        """Окно визита растёт вниз от верха открытия; у пациента с будущей записью блок «Finalizat» тихий."""
        aid = self.own_appt(BUSY_OWN, "nextvisit-busy")
        pid = self.pid_of(BUSY_OWN[0])
        dk = self.js(f"{TILE.format(id=aid)}.closest('.gcol').dataset.dk")
        base = datetime.fromisoformat(self.day)
        later = ""
        for k in range(3, 15):
            day = (base + timedelta(days=k)).date().isoformat()
            for hh in ("10:00", "12:00", "14:00", "09:00", "16:00"):
                r = self.client.post_json("/api/schedule/appointments", {
                    "date": day, "time": hh, "doctor": dk, "service": "pain", "pid": pid})
                if r.status == 200:
                    later = day
                    break
            if later:
                break
        if not later:
            raise SystemExit("стенд: будущая запись сценария nextvisit-busy не легла ни в один из 12 дней")
        # верх — раскладкой: прямоугольник видел бы окно посреди раскрытия из плитки
        opened = self.tap(TILE.format(id=aid), 0.9, "() => { const d = document.querySelector('dialog[open]');"
                                                    " return d ? d.offsetTop : null; }")
        at_open = sorted({s for s in opened["samples"] if s is not None})
        smp = ("() => { const d = document.querySelector('dialog[open]'); if (!d) return null;"
               " const b = d.getBoundingClientRect(); return [Math.round(b.top), d.offsetHeight,"
               " d.querySelectorAll('.dp-card-wk').length, !!d.querySelector('form.dp-card-svc')]; }")
        pen = "document.querySelector('dialog[open] button.dp-card-pen[title=\"Schimbă procedura\"]')"
        for _ in range(30):
            if self.js(f"!!{pen}"):
                break
            time.sleep(0.1)
        if not self.js(f"!!{pen}"):
            raise SystemExit("стенд: в окне своей записи нет карандаша процедуры — сценарий nextvisit-busy не прогнан")
        seen = [s for s in self.tap(pen, 0.6, smp, scroll=False, before=True)["samples"] if s]
        # в две колонки форма процедуры может уложиться в высоту правой; рост окна доказывает «Încă o programare» ниже
        self.ok(len(seen) > 1 and not seen[0][3] and seen[-1][3] and seen[-1][1] >= seen[0][1]
                and len({s[0] for s in seen}) == 1,
                f"окно визита: форма процедуры раскрылась, окно не ниже прежнего — верх окна на месте"
                f" (верх {sorted({s[0] for s in seen})[:4]}, высота {sorted({s[1] for s in seen})[:4]})")
        tops = [s[0] for s in seen]
        back = BY_TEXT.format(sel="dialog[open] form.dp-card-svc button", text="Renunță")
        seen = [s for s in self.tap(back, 0.6, smp, scroll=False, before=True)["samples"] if s]
        self.ok(bool(seen) and not seen[-1][3] and {s[0] for s in seen} == set(tops[:1]),
                f"окно визита: «Renunță» свернуло форму — верх окна тот же ({sorted({s[0] for s in seen})[:4]})")
        tops += [s[0] for s in seen]
        fin = "Array.from(document.querySelectorAll('dialog[open] button')).find((b) => b.textContent.trim() === 'Finalizat')"
        if not self.js(f"!!({fin})"):
            raise SystemExit("стенд: в окне своей записи нет кнопки «Finalizat» — сценарий nextvisit-busy не прогнан")
        tops += [s[0] for s in self.tap(fin, 2.2, smp, scroll=False, before=True)["samples"] if s]
        more = "Array.from(document.querySelectorAll('dialog[open] button')).find((b) => b.textContent.includes('Încă o programare'))"
        quiet = self.js("(() => { const n = document.querySelector('dialog[open] .dp-card-nx');"
                        " return !!n && n.classList.contains('plain') && !!n.querySelector('.dp-card-nx-has')"
                        " && !n.querySelector('.dp-card-wk'); })()")
        self.ok(quiet and self.js(f"!!({more})"),
                "следующий визит, есть запись: блок тихий, называет будущую запись, кнопок недель нет, есть «Încă o programare»")
        d = self.tap(more, 0.9, smp, scroll=False, before=True)
        seen = [s for s in d["samples"] if s]
        here = sorted({s[0] for s in seen})
        self.ok(bool(seen) and seen[0][2] == 0 and seen[-1][2] == 4,
                "следующий визит, есть запись: «Încă o programare» раскрыло четыре кнопки"
                f" (до щелчка {seen[0][2] if seen else '—'}, после {seen[-1][2] if seen else 0})")
        self.ok(len(here) == 1 and bool(seen) and seen[0][2] == 0 and seen[-1][1] > seen[0][1],
                f"следующий визит, есть запись: кнопки раскрылись вниз — окно выросло, верх на месте (верх {here[:4]},"
                f" высота {seen[0][1] if seen else '—'} → {seen[-1][1] if seen else '—'})")
        tops += [s[0] for s in seen]
        self.ok(len(at_open) == 1 and set(tops) == set(at_open),
                f"окно визита: от открытия до раскрытого блока один верх (открытие {at_open[:3]},"
                f" карандаш, «Finalizat» и блок {sorted(set(tops))[:4]})")
        self.esc()
        time.sleep(0.6)

    def wa(self) -> None:
        """Чип WhatsApp: слово чипа без ссылки и со ссылкой, и от него не двигаются ни чип, ни соседи, ни окно."""
        aid = self.own_appt(WA_OWN, "wa")
        try:
            # буфер headless-Edge без разрешения отказывает, и чип ушёл бы на запасной путь
            self.cdp.cmd("Browser.grantPermissions", origin=self.url,
                         permissions=["clipboardReadWrite", "clipboardSanitizedWrite"])
        except Exception as e:  # noqa: BLE001 — без разрешения остаётся запасной путь, итог тот же
            print(f"  … разрешение буфера не выдано ({str(e)[:80]}) — чип пойдёт запасным путём")
        smp = ("() => { const d = document.querySelector('dialog[open]'); if (!d) return null;"
               " const w = d.querySelector('.dp-card-wa');"
               " const row = w ? Array.from(w.parentElement.children).map((c) => [c.offsetLeft, c.offsetTop, c.offsetWidth]) : null;"
               " return [d.offsetTop, d.offsetHeight, JSON.stringify(row),"
               f" w ? ({WA_SAID})(w) : '',"
               " !!d.querySelector('.dp-card-wa-txt')]; }")
        chip = "document.querySelector('dialog[open] .dp-card-wa')"
        d = self.tap(TILE.format(id=aid), 1.5, smp)
        seen = [s for s in d["samples"] if s]
        for _ in range(20):
            if self.js(f"(() => {{ const w = {chip}; return !!w && !w.disabled; }})()"):
                break
            time.sleep(0.15)
        ready = self.js(f"(() => {{ const w = {chip}; return !!w && !w.disabled; }})()")
        self.ok(bool(seen) and all(s[3] for s in seen) and ready,
                f"WhatsApp: чип в ряду с первого кадра окна и включился, когда пришёл текст ({sorted({s[3] for s in seen})})")
        self.ok(bool(seen) and len({(s[0], s[1], s[2]) for s in seen}) == 1,
                "WhatsApp: пока текст в пути и когда пришёл — окно и чипы ряда на одном месте"
                f" ({sorted({(s[0], s[1]) for s in seen})[:3]})")
        base = seen[-1] if seen else None
        for word, wait, what in (("bare", 6.8, "сервер ссылок не отвечает — «Copiat fără link»"),
                                 ("ok", 3.8, "ссылка есть — «Copiat»")):
            if word == "ok":
                self.js(WA_LINKED)
            d = self.tap(chip, wait, smp, scroll=False)
            seen = [s for s in d["samples"] if s]
            said = [s[3] for s in seen]
            self.ok(set(said) == {word, "on"} and said[-1] == "on" and not any(s[4] for s in seen),
                    f"WhatsApp: {what}, через три секунды подпись вернулась ({sorted(set(said))},"
                    f" в конце «{said[-1] if said else ''}»)")
            self.ok(bool(seen) and base is not None and {(s[0], s[1], s[2]) for s in seen} == {(base[0], base[1], base[2])},
                    f"WhatsApp: {what} — ширина чипа, места чипов ряда, место и высота окна те же"
                    f" (видов {len({(s[0], s[1], s[2]) for s in seen})})")
        self.esc()
        time.sleep(0.6)

    def wa_noaddr(self) -> None:
        """Клиника без адреса: жёлтая строка «без адреса» стоит с первого кадра окна (слово едет в карточке визита),
        окно одной высоты и на одном месте от открытия до прихода текста и ещё секунду; щелчок по чипу ничего не
        двигает. Адрес снимается путём клиники (Setări › Clinica) и возвращается."""
        r = self.client.get("/api/settings/clinic")
        cfg = json.loads(r.body)["data"]
        keep = {k: cfg[k] for k in ("name", "phone", "address", "legal_name", "idno")}
        r = self.client.post_json("/api/settings/clinic", {**keep, "address": {"ro": "", "ru": ""}})
        if r.msg != "ok_set":
            raise SystemExit(f"стенд: адрес клиники не снят ({r.status} {r.msg}) — сценарий wa-noaddr не прогнан")
        try:
            aid = self.own_appt(NOADDR_OWN, "wa-noaddr")
            smp = ("() => { const d = document.querySelector('dialog[open]'); if (!d) return null;"
                   " const w = d.querySelector('.dp-card-wa');"
                   " const row = w ? Array.from(w.parentElement.children).map((c) => [c.offsetLeft, c.offsetTop, c.offsetWidth]) : null;"
                   " return [d.offsetTop, d.offsetHeight, !!d.querySelector('.dp-card-warn'), JSON.stringify(row),"
                   " !!w && !w.disabled]; }")
            chip = "document.querySelector('dialog[open] .dp-card-wa')"
            self.js(f"__mc.sample = {smp}; 1")
            d = self.tap(TILE.format(id=aid), 0.4, smp)
            seen = [s for s in d["samples"] if s]
            self.js(f"__mc.sample = {smp}; __mc.reset(); 1")
            for _ in range(40):
                self.cdp.drain(0.1)
                if self.js(f"(() => {{ const w = {chip}; return !!w && !w.disabled; }})()"):
                    break
            self.cdp.drain(1.0)
            seen += [s for s in self.take()["samples"] if s]
            self.ok(bool(seen) and seen[0][2] and all(s[2] for s in seen),
                    f"WhatsApp без адреса: жёлтая строка с первого кадра окна (кадров без неё {sum(1 for s in seen if not s[2])})")
            self.ok(bool(seen) and seen[-1][4], "WhatsApp без адреса: чип включился, когда пришёл текст")
            self.ok(bool(seen) and len({(s[0], s[1]) for s in seen}) == 1,
                    "WhatsApp без адреса: окно одной высоты и на одном месте от открытия до текста и ещё секунду"
                    f" ({sorted({(s[0], s[1]) for s in seen})[:4]})")
            base = seen[-1] if seen else None
            d = self.tap(chip, 1.0, smp, scroll=False)
            got = [s for s in d["samples"] if s]
            self.ok(bool(got) and base is not None and {(s[0], s[1], s[3]) for s in got} == {(base[0], base[1], base[3])},
                    f"WhatsApp без адреса: щелчок по чипу — высота окна и места чипов те же (видов {len({(s[0], s[1], s[3]) for s in got})})")
            self.esc()
            time.sleep(0.6)
        finally:
            self.client.post_json("/api/settings/clinic", keep)

    def notices_row(self) -> None:
        """Stare sistem: «Trimite o notificare de test» → «Se așteaptă…» → исход — строки ниже на месте.
        Состояние и исход шлёт стенд дверью оболочки (токен — `SHELL_TOKEN` сервера), как окно программы."""
        door = Client(self.url)
        body = {"v": 1, "state": "on", "why": "", "centre": True, "shown": []}
        if door.post_json("/shell/notices/state", body, headers=SHELL_HDR).status != 200:
            raise SystemExit("стенд: дверь оболочки не приняла состояние — сценарий notices-row не прогнан")
        smp = ("() => { const th = " + NROW + "; if (!th) return null; const tr = th.parentElement; const below = [];"
               " for (let n = tr.nextElementSibling; n; n = n.nextElementSibling) below.push(n.offsetTop);"
               " const st = tr.querySelector('.dp-notice-test');"
               " return [tr.offsetHeight, JSON.stringify(below), st ? st.textContent.trim() : '']; }")
        btn = ("Array.from(document.querySelectorAll('button.dp-check-btn'))"
               ".find((b) => b.textContent.includes('Trimite o notificare de test'))")
        rounds = [(w, result, why, word) for w in (SIZE[0], 960)
                  for result, why, word in (("banner", "", "Windows a afișat"), ("quiet", "fullscreen", "fără banner"))]
        for width, result, why, word in rounds:
            # состояние — до нажатия и на весь круг: окно во весь экран длится, пока ждут ответа
            now = {**body, "state": "quiet" if why else "on", "why": why}
            door.post_json("/shell/notices/state", now, headers=SHELL_HDR)
            self.page.size(width, SIZE[1] if width == SIZE[0] else 640)
            self.page.go("/admin/settings/system")
            for _ in range(40):
                if self.js(f"!!({NROW})"):
                    break
                time.sleep(0.2)
            if not self.js(f"!!({NROW})"):
                raise SystemExit("стенд: на «Stare sistem» нет строки «Notificări Windows» — сценарий notices-row не прогнан")
            time.sleep(0.6)
            for _ in range(30):
                if self.js(f"(() => {{ const b = {btn}; return !!b && !b.disabled; }})()"):
                    break
                time.sleep(0.2)
            d = self.tap(btn, 1.2, smp)
            wait = [s for s in d["samples"] if s]
            items = json.loads(door.get("/shell/notices", headers=SHELL_HDR).body)["items"]
            tid = next((i["id"] for i in items if i["id"].startswith("test:")), "")
            if not tid or not wait or not wait[-1][2].startswith("Se așteaptă"):
                raise SystemExit(f"стенд: проверка не встала в ожидание ({tid!r}, {wait[-1][2][:40] if wait else ''})"
                                 " — сценарий notices-row не прогнан")
            self.js(f"__mc.sample = {smp}; __mc.reset(); 1")
            door.post_json("/shell/notices/state", {**now, "shown": [{"id": tid, "result": result, "why": why}]},
                           headers=SHELL_HDR)
            for _ in range(40):
                self.cdp.drain(0.25)
                if self.js(f"(() => {{ const th = {NROW}; const s = th && th.parentElement.querySelector('.dp-notice-test');"
                           f" return !!s && s.textContent.includes({json.dumps(word)}); }})()"):
                    break
            self.cdp.drain(0.8)
            done = [s for s in self.take()["samples"] if s]
            frames = wait[-1:] + done
            said = done[-1][2] if done else ""
            self.ok(word in said, f"строка уведомлений, {width}: исход «{result}» назван словами («{said[:60]}»)")
            self.ok(len({(s[0], s[1]) for s in frames}) == 1,
                    f"строка уведомлений, {width}: «Se așteaptă…» → «{result}» — строки ниже на месте"
                    f" (высота строки {sorted({s[0] for s in frames})})")
        door.post_json("/shell/notices/state", body, headers=SHELL_HDR)
        self.page.size(*SIZE)

    def patient(self) -> None:
        """Выбор фиши в окнах записи: «Recenți», поиск, ↓, Esc, Enter, «Alt pacient», совпавший
        номер — окно не двигается и не меняет высоту ни в одном состоянии, список стоит под полем
        в верхнем слое; в Clar и Sticlă, в окне шапки и в окне свободного часа. Ищет СВОИ фиши (`seed_pick`):
        поиск ставит первым того, чей визит прошёл последним, и первая строка «proba» зависела бы от часа."""
        smp = ("() => { const d = document.querySelector('dialog[open]'); if (!d) return null;"
               " const f = d.querySelector('.dp-pick-chip, span.dp-pick:not(.has-pill) > input[role=combobox],"
               " span.dp-pick > input[role=combobox]'); const l = document.querySelector('.dp-pick-list');"
               " const a = f ? f.getBoundingClientRect() : null; const b = l ? l.getBoundingClientRect() : null;"
               " return [d.offsetTop, d.offsetHeight, a && b ? Math.round(b.top - a.bottom) : null,"
               " l ? l.matches(':popover-open') : null]; }")
        name = "document.querySelector('dialog[open] input[role=combobox]')"
        phone = "document.querySelector('dialog[open] input[placeholder=\"Telefon\"]')"

        def drive(where: str, opener: str) -> None:
            seen = self.tap(opener, 0.9, smp)["samples"]
            seen += self.tap(name, 0.8, smp)["samples"]
            recent = self.js("!!document.querySelector('.dp-pick-list .dp-pick-head')")
            seen += self.chars("alegerescu", 0.8, smp)["samples"]
            seen += self.key("ArrowDown", 40, 0.3, smp)["samples"]
            seen += self.key("Escape", 27, 0.3, smp)["samples"]
            esc_ok = self.js("!document.querySelector('.dp-pick-list') && !!document.querySelector('dialog[open]')")
            seen += self.key("ArrowDown", 40, 0.5, smp)["samples"]
            seen += self.key("Enter", 13, 0.5, smp)["samples"]
            chip = self.js("(() => { const c = document.querySelector('dialog[open] .dp-pick-chip'); return c ? c.getAttribute('aria-label') : ''; })()")
            seen += self.tap("document.querySelector('dialog[open] .dp-pick-x')", 0.5, smp)["samples"]
            seen += self.tap(phone, 0.3, smp)["samples"]
            seen += self.chars(PICK_PHONE, 1.2, smp)["samples"]
            pill = self.js("(() => { const b = document.querySelector('dialog[open] .dp-pick-pill'); return b ? b.textContent : ''; })()")
            frames = [x for x in seen if x]
            places = sorted({(x[0], x[1]) for x in frames})
            gaps = sorted({x[2] for x in frames if x[2] is not None})
            tops = {x[3] for x in frames if x[3] is not None}
            self.ok(len(places) == 1, f"выбор фиши, {where}: окно на месте и одной высоты весь сеанс ({places[:4]})")
            self.ok(recent and bool(gaps) and all(0 <= g <= 8 for g in gaps) and tops == {True},
                    f"выбор фиши, {where}: «Recenți» и поиск — список под полем ({gaps}) в верхнем слое ({tops})")
            self.ok(esc_ok and chip.startswith("Alegerescu Fisa"),
                    f"выбор фиши, {where}: Esc закрыл только список, Enter выбрал фишу («{chip}»)")
            self.ok(pill.startswith(f"Fișă existentă: {PICK_NAMES[0]}"), f"выбор фиши, {where}: совпавший номер подсказан («{pill}»)")
            self.esc()
            time.sleep(0.6)

        was = self.js("document.documentElement.dataset.style") or "clar"
        theme = {"primary": "#0E9F8A", "custom": "", "menu": "soft"}
        try:
            for style in dict.fromkeys((was, "sticla")):
                if style != was:
                    r = self.client.post_json("/api/settings/theme", {"style": style, **theme})
                    self.ok(r.msg == "ok_theme", f"выбор фиши: стиль {style} включён ({r.msg})")
                self.home()
                drive(f"окно шапки · {style}", "document.querySelector('.top .newbtn')")
                self.home()
                drive(f"окно свободного часа · {style}",
                      "Array.from(document.querySelectorAll('.gcell[data-free=\"all\"]:not([disabled])')).at(-1)")
        finally:
            if was != "sticla":
                self.client.post_json("/api/settings/theme", {"style": was, **theme})

    def bell_answer(self, ids: list[int], back_s: int) -> None:
        """Пациенты ответили «Nu pot veni» ссылкой — строки `appt_calls`, как их пишет `schedule/plink.apply`.
        Своё время у каждого вызова: id строки колокольчика несёт его, и строка снова непрочитана."""
        if self.data_dir is None:
            raise SystemExit("стенд: папка данных сервера не известна — сценарий bell не прогнан")
        con = sqlite3.connect(self.data_dir / "dental.db")
        at = datetime.now(timezone.utc).replace(microsecond=0)
        for i, aid in enumerate(ids):
            when = (at - timedelta(seconds=back_s + 60 * i)).isoformat(timespec="seconds")
            con.execute("INSERT INTO appt_calls(appointment_id, result, actor, at, via) VALUES(?, 'cant', 'pacient', ?, 'sms')"
                        " ON CONFLICT(appointment_id) DO UPDATE SET result = 'cant', at = excluded.at, via = 'sms'", (aid, when))
        con.commit()
        con.close()

    def bell_seed(self) -> list[int]:
        """Свои визиты сценария (`OWN["bell"]`) — в первый рабочий день клиники после сегодняшнего: сетку дня,
        которую меряют соседние сценарии, засев не трогает, и час запуска ему не важен. Ответы пациентов
        колокольчик берёт по визиту, где бы он ни стоял. Один раз на сервер."""
        if self.bell_ids:
            return self.bell_ids
        seed = self.own("bell")
        day = seed.workday(after=1, hours=4)
        self.bell_ids = [seed.book(day, service="consult") for _ in range(BELL_N_SEED)]
        return self.bell_ids

    def bell_wait(self, cond: str, what: str, tries: int = 30) -> None:
        for _ in range(tries):
            self.js(BELL_POLL)
            self.cdp.drain(0.3)
            if self.js(cond):
                return
        raise SystemExit(f"стенд: {what} — сценарий bell не прогнан")

    def bell(self) -> None:
        """Колокольчик: число без сдвига соседей, панель поверх, новая строка не толкает строку под
        курсором, «прочитано» не меняет высоту строки, опрос 204 тих, печать и без движения."""
        if self.data_dir is None:
            raise SystemExit("стенд: папка данных сервера не известна — сценарий bell не прогнан")
        ids = self.bell_seed()
        self.client.post_json("/api/settings/system/check", {})
        pop = "document.querySelector('.dp-bell-pop')"
        rows = ("() => { const l = document.querySelector('.dp-bell-pop'); if (!l) return null;"
                " const lis = Array.from(l.querySelectorAll('.dp-bell-row'));"
                " return [l.offsetHeight, JSON.stringify(lis.map((x) => [x.dataset.id,"
                " Math.round(x.getBoundingClientRect().height * 10) / 10])),"
                " lis[1] ? Math.round(lis[1].getBoundingClientRect().top) : null,"
                " !!l.querySelector('.dp-bell-more'), l.matches(':popover-open')]; }")
        screen = ("() => { const c = document.querySelector('.content').getBoundingClientRect();"
                  " return JSON.stringify([Math.round(c.left), Math.round(c.top), Math.round(c.width), Math.round(c.height),"
                  " Math.round(document.scrollingElement.scrollTop), document.scrollingElement.scrollHeight]); }")
        was = self.js("document.documentElement.dataset.style") or "clar"
        theme = {"primary": "#0E9F8A", "custom": "", "menu": "soft"}
        try:
            for k, style in enumerate(dict.fromkeys((was, "sticla"))):
                if style != was:
                    r = self.client.post_json("/api/settings/theme", {"style": style, **theme})
                    self.ok(r.msg == "ok_theme", f"колокольчик: стиль {style} включён ({r.msg})")
                back = 3600 * (k + 1)
                self.bell_answer(ids[:3], back)
                self.home()
                self.bell_wait(f"{BELL_N} !== ''", "число на колокольчике не встало")
                few = (self.js(BELL_N), self.js(BELL_RECTS))
                self.bell_answer(ids[3:], back + 600)
                self.bell_wait(f"{BELL_N} === '9+'", "число не выросло до «9+»")
                many = (self.js(BELL_N), self.js(BELL_RECTS))
                self.ok(few[1] == many[1], f"колокольчик · {style}: число {few[0]} → {many[0]} — «Programare nouă»,"
                        f" колокольчик, человек и поиск на месте ({few[1]} / {many[1]})")
                before = self.js(f"({screen})()")
                d = self.tap("document.querySelector('.top .dp-bell')", 0.8, rows, scroll=False)
                seen = [x for x in d["samples"] if x]
                after = self.js(f"({screen})()")
                self.ok(bool(seen) and seen[-1][4], f"колокольчик · {style}: панель в верхнем слое ({seen[-1][4] if seen else None})")
                self.ok(before == after, f"колокольчик · {style}: экран под панелью не сдвинулся ({before} / {after})")
                inside = self.js(f"(() => {{ const r = {pop}.getBoundingClientRect(); return r.top > 40 && r.right <= innerWidth"
                                 " && r.bottom <= innerHeight + 1 && r.left >= 0; })()")
                self.ok(inside, f"колокольчик · {style}: панель целиком в окне, под колокольчиком")
                # новая строка при открытом списке: курсор над второй строкой, строка на месте
                x, y = self.page.center("document.querySelectorAll('.dp-bell-row')[1]")
                self.move_to(x, y)
                time.sleep(0.3)
                base = json.loads(self.js(f"JSON.stringify(({rows})())"))
                self.js(f"__mc.sample = {rows}; __mc.reset(); 1")
                self.bell_answer(ids[:1], 30 + k)
                for _ in range(20):
                    self.js(BELL_POLL)
                    self.cdp.drain(0.3)
                    if self.js(f"!!{pop}.querySelector('.dp-bell-more')"):
                        break
                self.cdp.drain(0.5)
                got = [x for x in self.take()["samples"] if x]
                self.ok(bool(got) and got[-1][3], f"колокольчик · {style}: пришла новая строка — полоса «notificare nouă»")
                self.ok(bool(got) and {(g[0], g[2]) for g in got} == {(base[0], base[2])},
                        f"колокольчик · {style}: строка под курсором и высота панели на месте"
                        f" ({sorted({(g[0], g[2]) for g in got})[:3]} / {(base[0], base[2])})")
                # «прочитано» — высота каждой строки та же
                heights = dict(json.loads(base[1]))
                d = self.tap(f"{pop}.querySelector('.dp-bell-all')", 1.2, rows, scroll=False)
                done = [x for x in d["samples"] if x]
                after_h = dict(json.loads(done[-1][1])) if done else {}
                # строка повторно ответившего визита сменила id (новый ответ) — сравниваются общие
                same = {i: (heights[i], after_h[i]) for i in heights if i in after_h and abs(after_h[i] - heights[i]) > 0.05}
                self.ok(bool(done) and len(set(heights) & set(after_h)) >= 3 and not same,
                        f"колокольчик · {style}: «Marchează toate» — высота строк та же (общих {len(set(heights) & set(after_h))}, иначе: {same})")
                self.ok(self.js(BELL_N) == "" and self.js(BELL_RECTS) == few[1],
                        f"колокольчик · {style}: после «прочитано» числа нет, соседи на месте ({self.js(BELL_RECTS)})")
                # опрос без изменений — 204, узлы панели не меняются
                self.js("__mc.sample = null; __mc.reset(); 1")
                self.js(BELL_POLL)
                self.cdp.drain(1.5)
                q = self.take()
                st = [r["status"] for r in q["res"] if "/api/notices" in r["name"]]
                noise = [m for m in q["muts"] if "dp-bell" in m]
                self.ok(bool(st) and all(x == 204 for x in st) and not noise,
                        f"колокольчик · {style}: опрос без изменений — {st}, узлов панели изменилось {len(noise)}")
                self.esc()
                time.sleep(0.4)
                self.ok(not self.js(f"{pop}.matches(':popover-open')"), f"колокольчик · {style}: Esc закрыл панель")
                # лист: ни кнопки, ни панели
                self.tap("document.querySelector('.top .dp-bell')", 0.5, scroll=False)
                self.cdp.cmd("Emulation.setEmulatedMedia", media="print")
                shown = self.js(f"[getComputedStyle(document.querySelector('.top .dp-bell')).display,"
                                f" getComputedStyle({pop}).display].join(',')")
                self.cdp.cmd("Emulation.setEmulatedMedia", media="")
                self.ok(shown == "none,none", f"колокольчик · {style}: на листе ни кнопки, ни панели ({shown})")
                self.esc()
                time.sleep(0.4)
                # без движения: панель встаёт без перехода
                self.cdp.cmd("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
                try:
                    d = self.tap("document.querySelector('.top .dp-bell')", 0.5, scroll=False)
                    moving = [r for r in d["runs"] if "dp-bell-pop" in r["target"]]
                    self.ok(not moving, f"колокольчик · {style}: без движения панель без перехода ({moving[:2]})")
                    self.esc()
                    time.sleep(0.3)
                finally:
                    self.cdp.cmd("Emulation.setEmulatedMedia", features=[])
        finally:
            if was != "sticla":
                self.client.post_json("/api/settings/theme", {"style": was, **theme})
    # ---------- «Vrea mai devreme» ----------

    WL_DLG = ("() => { const d = document.querySelector('dialog[open]'); return d ? [d.offsetTop, d.offsetHeight] : null; }")
    # окно визита в две колонки: левая короче правой, и сдвиг под переключателем виден по комментарию, не по высоте окна
    WL_CARD = ("() => { const d = document.querySelector('dialog[open]'); if (!d) return null;"
               " const c = d.querySelector('.dp-card-cmt'); return [d.offsetTop, d.offsetHeight, c ? c.offsetTop : -1]; }")

    def wl_free(self, k: int) -> list[int]:
        """`k` своих визитов, которые сценарий отменит, чтобы освободить место: засев общий на все стили
        одного сервера, и отменённое в первом стиле во втором уже не освобождается — старт, уже взятый
        засевом, он больше не берёт."""
        seed = self.own("wl")
        days = [wl_day(d) for d in WL_DAYS]
        return [seed.book(days, doctors=("d2",), minutes=30, minute=30, service="consult", tag="Loc {n}")
                for _ in range(k)]

    def wl_seed(self) -> dict:
        """Желающие у d2 и визит, у которого стоит галочка: свои засевы семьи `wl` (`OWN`). Места
        сначала нет — сценарий освобождает его сам (`wl_free`). Один раз на сервер."""
        if self.wl:
            return self.wl
        want = self.own("wl", "Doritorescu")
        out: dict = {"want": [want.book(wl_day(8 + i), doctors=("d2",), minutes=30, at="10:00", service="consult",
                                        tag=t, earlier=True) for i, t in enumerate(("Ana", "Ion", "Vlad"))]}
        out["card"] = self.own("wl", "Fereastra").book(wl_day(7), doctors=("d2",), minutes=30, at="11:00",
                                                       service="consult", tag="Vizita")
        self.wl = out
        return out

    def wl_clear(self) -> None:
        """Открытые места прежних сценариев и стилей — закрыть крестиком: сценарий начинает с нуля мест."""
        rows = json.loads(self.client.get("/api/schedule/places?days=90&kind=open").body)["data"]["rows"]
        for r in rows:
            self.client.post_json(f"/api/schedule/places/{r['id']}/drop", {})

    def wl_into_view(self) -> None:
        """Раздел мест — в окне: над экраном может стоять баннер (условия Premium в полном прогоне), и
        раздел уходит ниже 768; щелчок мимо окна ничего не нажал бы."""
        self.js("(() => { const s = document.querySelector('.dp-places'); if (s) window.scrollTo(0,"
                " Math.max(0, s.getBoundingClientRect().top + window.scrollY - 90)); return 1; })()")
        time.sleep(0.4)

    def wl_go(self, path: str) -> None:
        self.page.go(path)
        time.sleep(1.2)

    def wl_tick(self) -> None:
        """«Vrea mai devreme»: галочка окон записи, «fără telefon» и переключатель окна визита не двигают окно."""
        label = ("Array.from(document.querySelectorAll('dialog[open] label.nophone'))"
                 ".find((l) => l.textContent.includes('{t}')).querySelector('input')")
        for what, opener in (("окно записи", "document.querySelector('a.newbtn')"),
                             ("окно часа", "document.querySelector('.gcol[data-dk=\"d2\"] .gcell[data-free=\"all\"]:not([disabled])')")):
            if what == "окно часа":
                self.wl_go(f"/admin?date={wl_day(9)}")
            d = self.tap(opener, 1.0, self.WL_DLG)
            base = next((s for s in reversed(d["samples"]) if s), None)
            if base is None:
                self.ok(False, f"«Vrea mai devreme»: {what} не открылось")
                continue
            seen = []
            for t in ("vrea mai devreme", "fără telefon", "fără telefon", "vrea mai devreme"):
                d = self.tap(label.format(t=t), 0.5, self.WL_DLG, scroll=False)
                seen += [tuple(s) for s in d["samples"] if s]
            self.ok(bool(seen) and set(seen) == {tuple(base)},
                    f"«Vrea mai devreme»: {what} — галочка и «fără telefon» не меняют высоту и место окна"
                    f" ({sorted(set(seen) | {tuple(base)})[:3]})")
            self.js(label.format(t="fără telefon") + ".click()")
            self.ok(bool(self.js(label.format(t="vrea mai devreme") + ".disabled")),
                    f"«Vrea mai devreme»: {what} — при «fără telefon» галочка выключена")
            self.esc()
            time.sleep(0.6)
        self.wl_go(f"/admin?date={wl_day(7)}")
        d = self.tap(TILE.format(id=self.wl["card"]), 1.2, self.WL_CARD)
        base = next((s for s in reversed(d["samples"]) if s), None)
        btn = "document.querySelector('dialog[open] .dp-card-early .dp-card-tog')"
        seen = []
        for _ in range(2):
            d = self.tap(btn, 1.5, self.WL_CARD, scroll=False)
            seen += [tuple(s) for s in d["samples"] if s]
        self.js(f"__mc.sample = {self.WL_CARD}; __mc.reset(); 1")
        self.cdp.drain(LIVE_S + 1.5)
        seen += [tuple(s) for s in self.take()["samples"] if s]
        self.ok(base is not None and bool(seen) and set(seen) == {tuple(base)},
                "«Vrea mai devreme»: окно визита — переключатель туда и обратно и тик канала, окно и комментарий на месте"
                f" ({sorted(set(seen) | ({tuple(base)} if base else set()))[:3]})")
        self.esc()
        time.sleep(0.6)

    SEC = ("() => { const s = document.querySelector('.dp-places'); if (!s) return null;"
           " const h = s.querySelector('summary'); const cal = s.previousElementSibling;"
           " const ag = s.nextElementSibling;"
           " return [Math.round(s.getBoundingClientRect().top), Math.round(h.getBoundingClientRect().height),"
           " s.offsetHeight, cal ? Math.round(cal.getBoundingClientRect().top) : -1,"
           " ag ? Math.round(ag.getBoundingClientRect().top) : -1]; }")

    def wl_section(self) -> None:
        """Раздел под мини-календарём: заголовок одной высоты при 0, 1 и 3 местах; раскрытие вниз; раскрытый
        раздел одной высоты; место, пришедшее каналом, не сдвигает повестку под ним."""
        self.js("localStorage.setItem('dp_fold:places', '0'); 1")
        self.wl_clear()
        frees = self.wl_free(4)
        # 0 мест (желающие есть), потом 1, потом 3: отменяются визиты засева
        got = []
        for k, upto in enumerate((0, 1, 3)):
            for aid in frees[(0, 0, 1)[k]:upto]:
                wl_cancel(self.client, aid)
            self.home()
            got.append(self.js(f"({self.SEC})()"))
        cnts = self.js("document.querySelector('.dp-places .dk-cnt').textContent")
        self.ok(all(got) and len({g[1] for g in got}) == 1 and len({g[0] for g in got}) == 1,
                f"раздел мест: заголовок одной высоты и на месте при 0, 1 и 3 местах ({[g and g[:2] for g in got]}, «{cnts}»)")
        before = got[-1]
        d = self.tap("document.querySelector('.dp-places summary')", 0.8, self.SEC, scroll=False)
        seen = [s for s in d["samples"] if s]
        self.ok(bool(seen) and before is not None and {(s[0], s[3]) for s in seen} == {(before[0], before[3])},
                f"раздел мест: раскрытие вниз — верх раздела и календаря на месте ({sorted({(s[0], s[3]) for s in seen})[:3]})")
        opened = seen[-1] if seen else None
        # место приходит каналом (отмена со «второго ПК») — раскрытый раздел и повестка под ним на месте
        self.js(f"__mc.sample = {self.SEC}; __mc.reset(); 1")
        wl_cancel(self.client, frees[3])
        self.cdp.drain(LIVE_S + 1.5)
        d = self.take()
        seen = [s for s in d["samples"] if s]
        live = [r["status"] for r in d["res"] if "/schedule/live" in r["name"]]
        self.ok(200 in live and opened is not None and {(s[2], s[4]) for s in seen} == {(opened[2], opened[4])},
                f"раздел мест: место пришло каналом ({live}) — высота раздела и верх повестки те же"
                f" ({sorted({(s[2], s[4]) for s in seen})[:3]})")
        self.js("localStorage.setItem('dp_fold:places', '0'); 1")

    ROW = ("() => { const r = document.querySelector('.dp-pl-p'); const s = document.querySelector('.dp-places');"
           " return r && s ? [r.offsetHeight, Math.round(s.getBoundingClientRect().top), s.offsetHeight,"
           " r.querySelector('.dp-pl-move').textContent.trim()] : null; }")

    def wl_muta(self) -> None:
        """«Mută» → «Confirmă: …» → перенос; и отказ, когда место заняли между нажатиями: строка человека одной
        высоты, раздел на месте и одной высоты."""
        self.js("localStorage.setItem('dp_fold:places', '1'); 1")
        self.wl_clear()
        for aid in self.wl_free(2):
            wl_cancel(self.client, aid)
        self.home()
        self.wl_into_view()
        base = self.js(f"({self.ROW})()")
        btn = "document.querySelector('.dp-pl-p .dp-pl-move')"
        hit = self.js(f"(() => {{ const b = {btn}; if (!b) return 'нет кнопки'; const r = b.getBoundingClientRect();"
                      " const n = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
                      " return (b.disabled ? 'выключена; ' : '') + (n ? n.tagName + '.' + n.className : 'вне окна')"
                      " + ' @' + Math.round(r.top); })()")
        d = self.tap(btn, 1.0, self.ROW, scroll=False)
        seen = [s for s in d["samples"] if s]
        said = {s[3] for s in seen}
        self.ok(any(w.startswith("Confirmă") for w in said) and base is not None
                and {(s[0], s[1], s[2]) for s in seen} == {(base[0], base[1], base[2])},
                f"«Mută»: первое нажатие — «Confirmă: …», строка и раздел на месте ({sorted(said)}; под точкой — {hit})")
        d = self.tap(btn, 2.0, self.ROW, scroll=False)
        seen = [s for s in d["samples"] if s]
        posts = [r["status"] for r in d["res"] if "/places/" in r["name"]]
        self.ok(posts == [200] and bool(seen) and {(s[1], s[2]) for s in seen} == {(base[1], base[2])},
                f"«Mută»: перенос — ответ {posts}, раздел на месте и одной высоты")
        # отказ: проба прошла, место заняли «со второго ПК» — слово сервера на месте «acum»
        self.home()
        self.wl_into_view()
        base = self.js(f"({self.ROW})()")
        d = self.tap(btn, 1.0, self.ROW, scroll=False)
        place = self.js("document.querySelector('.dp-pl').dataset.place")
        day = self.js("(() => { const t = document.querySelector('.dp-pl .dp-pl-t b').textContent;"
                      " return t; })()")
        body = json.loads(self.client.get("/api/schedule/places?days=90").body)["data"]["rows"]
        row = next((r for r in body if str(r["id"]) == str(place)), None)
        if row:
            self.client.post_json("/api/schedule/appointments", {
                "date": row["date"], "time": row["when"].split(", ")[-1], "doctor": row["doctor_id"],
                "service": "consult", "name": "Ocupat De Mana", "phone": "069778401", "duration": "30"})
        d = self.tap(btn, 1.5, self.ROW, scroll=False)
        seen = [s for s in d["samples"] if s]
        no = self.js("(() => { const n = document.querySelector('.dp-pl-p .dp-pl-no'); return n ? n.textContent.trim() : ''; })()")
        self.ok(bool(no) and base is not None and bool(seen) and {s[0] for s in seen} == {base[0]}
                and {(s[1], s[2]) for s in seen} == {(base[1], base[2])},
                f"«Mută»: отказ «{no}» ({day}) — на месте строки «acum», высота строки и раздел те же")
        self.js("localStorage.setItem('dp_fold:places', '0'); 1")

    def wl_screen(self) -> None:
        """Экран «Locuri eliberate» ссылкой из раздела: таблица на месте с первого кадра, без сдвигов."""
        self.js("localStorage.setItem('dp_fold:places', '1'); 1")
        self.wl_clear()
        wl_cancel(self.client, self.wl_free(1)[0])
        self.home()
        # ссылка «lista ›» — внизу прокручиваемого списка раздела: довести её до глаз до замера
        self.js("document.querySelector('.dp-pl-foot a').scrollIntoView({block: 'center'}); 1")
        time.sleep(0.4)
        smp = ("() => { const t = document.querySelector('.dp-places-scr table, .dp-places-scr .dp-pl-none');"
               " return t ? Math.round(t.getBoundingClientRect().top) : null; }")
        self.js("window.__wlShift = []; new PerformanceObserver((l) => { for (const e of l.getEntries())"
                " for (const x of e.sources || []) { const n = x.node; window.__wlShift.push(n && n.nodeType === 1 ?"
                " [n.tagName + '.' + n.className, !!n.closest('.dp-places-scr')] : ['#text', !!(n && n.parentElement"
                " && n.parentElement.closest('.dp-places-scr'))]); } }).observe({ type: 'layout-shift', buffered: false }); 1")
        d = self.tap("document.querySelector('.dp-pl-foot a')", 1.5, smp, scroll=False)
        tops = [s for s in d["samples"] if s is not None]
        moved = self.js("JSON.stringify(window.__wlShift || [])")
        mine = [m for m in json.loads(moved or "[]") if m[1]]
        self.ok(bool(tops) and len(set(tops)) == 1 and not mine,
                f"экран мест: таблица с первого кадра на месте ({sorted(set(tops))}), сдвигов узлов экрана {len(mine)}"
                f" (всех сдвигов {len(d['shifts'])}: {moved[:160]})")
        self.js("localStorage.setItem('dp_fold:places', '0'); 1")

    # ---------- SMS о месте и окно согласия (Premium): свой сервер ----------

    @contextlib.contextmanager
    def offer_server(self):
        """Свой сервер Premium на время сценария: право `sms_link`, счёт SMS и ссылки — у подставного облака
        (как у набора `test_waitlist.suite_sms`), SMS о месте включены, автоперенос и напоминания выключены.
        Общий сервер стенда их не включает: строки SMS легли бы в разделы мест семьи `wl`, а живое облако
        ссылок — под плашки `answer`. Страница, клиент, папка данных и засевы на время блока — его."""
        from test_waitlist import OfferStand
        stand = OfferStand()
        env = {**KEY_ENV, **SMS_TICK, "DENTART_PLINK_TICK_S": "600", "DENTART_OFFER_TICK_S": "0.3"}
        s = Server(keep_dir=True, env=env, **({"bot": self.bot} if self.bot else {}))
        cfg = json.loads(s.clinic.read_text(encoding="utf-8"))
        cfg["sms"] = {**(cfg.get("sms") or {}),
                      "day_before": {"on": False, "hour": 10, "variant": "standard"},
                      "same_day": {"on": False, "hours": 2, "variant": "standard"},
                      "link": {"confirm": False, "notify": True, "offer": True, "offer_auto": False,
                               "offer_chain": 1, "offer_daily": 50}}
        s.clinic.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        plink_license(s.dir, {"url": stand.url, "token": SMS_TOKEN}, {"sms_link": 400})
        was = (self.url, self.client, self.page, self.data_dir, self.clinic, self.seeds)
        try:
            with s:
                c = Client(s.url).login()
                if self.style:
                    r = c.post_json("/api/settings/theme", {"style": self.style, "primary": "#0E9F8A", "custom": "",
                                                            "menu": "soft"})
                    if r.msg != "ok_theme":
                        raise SystemExit(f"стиль {self.style} не сохранился на сервере Premium: {r.msg}")
                self.url, self.client, self.page = s.url, c, Page(self.cdp, s.url)
                self.data_dir, self.clinic, self.seeds = s.dir, s.clinic, {}
                try:
                    yield stand
                finally:
                    # страница уходит с сервера до его остановки: опрос канала не стучится в закрытый порт
                    self.cdp.cmd("Page.navigate", url="about:blank")
                    self.cdp.drain(0.5)
        finally:
            self.url, self.client, self.page, self.data_dir, self.clinic, self.seeds = was
            s.drop()
            stand.close()

    PLACE_SMS = ("() => { const s = document.querySelector('.dp-places'); const p = s && s.querySelector('.dp-pl');"
                 " if (!p) return null; const l = p.querySelector('.dp-pl-sms');"
                 " return [Math.round(s.getBoundingClientRect().top), s.offsetHeight, p.offsetHeight,"
                 " l ? l.offsetHeight : -1, Array.from(p.querySelectorAll('.dp-pl-p')).map((r) => r.offsetHeight).join(','),"
                 " l ? l.textContent.trim() : '',"
                 " Array.from(p.querySelectorAll('.dp-pl-w')).filter((w) => w.textContent.trim()).length,"
                 " !!p.querySelector('.dp-pl-send')]; }")

    def wl_sms(self) -> None:
        """SMS о месте на своём сервере Premium: строка паузы «SMS pleacă la ora …» с «Trimite acum» → волна →
        «SMS: N trimise» и слова людей; место, строки людей и раздел одной высоты на каждом кадре. Клиника
        закрыта (вечер) — кнопки нет, строка и раздел неподвижны на опросе канала."""
        with self.offer_server() as stand:
            seed = self.own("wl-sms")
            for i, t in enumerate(("Ana", "Ion", "Vlad")):
                seed.book(wl_day(8 + i), doctors=("d2",), minutes=30, at="10:00", service="consult", tag=t,
                          earlier=True)
            wl_cancel(self.client, seed.book([wl_day(d) for d in WL_DAYS], doctors=("d2",), minutes=30, minute=30,
                                             service="consult", tag="Loc"))
            time.sleep(2.0)             # час первой SMS решает таймер мест (доли секунды)
            self.home()
            self.js("localStorage.setItem('dp_fold:places', '1'); 1")
            self.home()
            self.wl_into_view()
            base = self.js(f"({self.PLACE_SMS})()")
            if base is None:
                self.ok(False, "SMS о месте: места в разделе нет")
                return
            if base[7]:
                d = self.tap("document.querySelector('.dp-places .dp-pl .dp-pl-send')", LIVE_S + 3, self.PLACE_SMS,
                             scroll=False)
            else:
                self.js(f"__mc.sample = {self.PLACE_SMS}; __mc.reset(); 1")
                self.cdp.drain(LIVE_S + 1.5)
                d = self.take()
            seen = [s for s in d["samples"] if s]
            last = seen[-1] if seen else base
            geo = sorted({tuple(s[:5]) for s in seen} | {tuple(base[:5])})
            self.ok(base[5].startswith("SMS pleacă"), f"SMS о месте: строка паузы «{base[5]}»"
                    f" ({'с «Trimite acum»' if base[7] else 'без кнопки: клиника закрыта'})")
            if base[7]:
                posts = [r["status"] for r in d["res"] if r["name"].endswith("/send")]
                sent = sum(1 for x in stand.sends if x["json"].get("kind") == "offer")
                self.ok(posts == [200] and last[5].startswith("SMS:") and last[6] >= 1 and sent >= 1 and len(geo) == 1,
                        f"SMS о месте: «Trimite acum» ({posts}) → «{last[5]}», слов людей {last[6]}, SMS ушло {sent} —"
                        f" место, строки людей и раздел одной высоты ({geo[:3]})")
            else:
                self.ok(len(geo) == 1 and last[5] == base[5],
                        f"SMS о месте: опрос канала — строка «{last[5]}», место и раздел неподвижны ({geo[:3]})")
            self.js("localStorage.setItem('dp_fold:places', '0'); 1")

    ACK = ("() => { const d = document.querySelector('dialog.dp-ask[open]'); if (!d) return null;"
           " const ok = d.querySelector('.dp-ask-btns .savebtn'); const b = document.querySelector('.dp-sms-pl');"
           " return [d.offsetTop, d.offsetHeight, d.offsetWidth, b ? Math.round(b.getBoundingClientRect().top) : -1,"
           " ok ? ok.disabled : null]; }")
    AUTO = "document.querySelector('.dp-sms-pl .dp-sms-sub input[type=checkbox]')"

    def sms_accept(self) -> None:
        """«Mută automat» на экране SMS (сервер Premium): окно «Am citit și accept» — высота, ширина и место
        одни до и после галочки согласия, «Pornește» выключена без неё; «Renunță» — галочка снята и записи
        нет; согласие — запись, галочка стоит, окно ушло."""
        with self.offer_server():
            self.home()
            self.page.go("/admin/settings/sms")
            time.sleep(1.0)
            if not self.js(f"(() => {{ const a = {self.AUTO}; return !!a && !a.disabled && !a.checked; }})()"):
                self.ok(False, "окно согласия: галочки «Mută automat» нет, она выключена или уже стоит")
                return
            agree = "document.querySelector('dialog.dp-ask[open] .dp-ask-agree input')"
            for keep in (False, True):
                d = self.tap(self.AUTO, 1.0, self.ACK)
                opened = [s for s in d["samples"] if s]
                if not opened:
                    self.ok(False, "окно согласия: «Mută automat» не открыло окна")
                    return
                base = opened[-1]
                d = self.tap(agree, 0.6, self.ACK, scroll=False)
                seen = [s for s in d["samples"] if s]
                geo = sorted({tuple(s[:4]) for s in seen} | {tuple(base[:4])})
                self.ok(base[4] is True and bool(seen) and seen[-1][4] is False and len(geo) == 1,
                        f"окно согласия: галочка «Am citit și accept» включает «Pornește»"
                        f" ({base[4]} → {seen[-1][4] if seen else None}), окно и блок на месте ({geo[:3]})")
                btn = ".dp-ask-btns .savebtn" if keep else ".dp-ask-btns .pl-btn"
                d = self.tap(f"document.querySelector('dialog.dp-ask[open] {btn}')", 1.5, scroll=False)
                saves = [r["status"] for r in d["res"] if r["name"] == "/api/settings/sms"]
                on = self.js(f"{self.AUTO}.checked")
                gone = self.js("!document.querySelector('dialog.dp-ask[open]')")
                if keep:
                    self.ok(200 in saves and on is True and gone,
                            f"окно согласия: «Pornește» — запись {saves}, галочка стоит ({on}), окно ушло ({gone})")
                else:
                    self.ok(not saves and on is False and gone,
                            f"окно согласия: «Renunță» — записи нет {saves}, галочка снята ({on}), окно ушло ({gone})")

    def list_book(self) -> None:
        """«Programează» из списка пациентов: наведение, карточка, окно и запись ничего не двигают."""
        place = ("() => { const t = document.querySelector('.dp-pl-tbl'); if (!t) return 'списка нет';"
                 " const r = (e) => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.width, b.height]"
                 ".map(Math.round).join(); }; return [scrollY, document.documentElement.clientWidth,"
                 " ...Array.from(t.querySelectorAll('tr, th'), (e) => e.id + ':' + r(e))].join(' '); }")
        btns = ("() => { const b = document.querySelector('.ppanel .pp-btns'); if (!b) return 'кнопок нет';"
                " const r = b.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round).join(); }")
        seen_by = "Number(getComputedStyle({book}).opacity)"
        def still(frames: list) -> bool:
            return len(frames) > 5 and len(set(frames)) == 1

        was = self.js("document.documentElement.dataset.style") or "clar"
        theme = {"primary": "#0E9F8A", "custom": "", "menu": "soft"}
        try:
            for k, style in enumerate(dict.fromkeys((was, "sticla"))):
                if style != was:
                    r = self.client.post_json("/api/settings/theme", {"style": style, **theme})
                    self.ok(r.msg == "ok_theme", f"запись из списка: стиль {style} включён ({r.msg})")
                with self.own("list-book") as seed:
                    short, two_lines = seed.patient("Ana {n}"), seed.patient("Constantina Alexandrina {n}")
                    row = f"document.querySelector('#plr{two_lines}')"
                    book = row + ".querySelector('.dp-pl-book')"
                    self.home()
                    self.page.size(1500, 900)         # карточка пристыкована: строки рядом с ней доступны
                    self.page.go(f"/admin/search?q={seed.own.prefix}&sort=name")
                    time.sleep(1.2)
                    hidden = self.js(seen_by.format(book=book))
                    x, y = self.page.center(row)
                    self.js(f"__mc.sample = {place}; __mc.reset(); __mc.samples.push(__mc.sample()); 1")
                    self.move_to(x, y)
                    self.cdp.drain(0.6)
                    frames = self.take()["samples"]
                    shown = self.js(seen_by.format(book=book))
                    self.ok((hidden, shown) == (0, 1) and still(frames),
                            f"запись из списка, {style}: наведение проявляет кнопку ({hidden} → {shown}), строки и колонки"
                            f" стоят (видов {len(set(frames))})")

                    self.tap(f"document.querySelector('#plr{short}')", 1.0)
                    frames = self.tap(row, 1.0, btns, before=True)["samples"]
                    name = self.js("document.querySelector('.ppanel .pp-id b').textContent")
                    self.ok("Constantina" in name and still(frames),
                            f"запись из списка, {style}: карточка другого человека — кнопки на месте ({sorted(set(frames))[:3]})")

                    frames = self.tap(book, 0.9, place, before=True)["samples"]
                    chip = self.js("(document.querySelector('dialog[open] .dp-pick-chip') || {}).textContent || ''")
                    frames += self.key("Escape", 27, 0.7, place)["samples"]
                    back = self.js(f"document.activeElement === {book} && !!document.querySelector('.ppanel.open')"
                                   " && !document.querySelector('dialog[open]')")
                    self.ok("Constantina" in chip and back and still(frames),
                            f"запись из списка, {style}: окно с этим пациентом и Esc — список стоит (видов"
                            f" {len(set(frames))}), карточка открыта, фокус на кнопке ({back})")

                    day = seed.workday(after=15 + k).isoformat()
                    self.tap("document.querySelector('.ppanel [data-book]')", 0.9)
                    self.type_in("document.querySelector('dialog[open] input[type=date]')", day, 0.8)
                    frames = self.tap("document.querySelector('dialog[open] .dp-addgo > button:last-of-type')", 1.6,
                                      place, scroll=False, before=True)["samples"]
                    rows = json.loads(self.client.get(f"/api/schedule/day?date={day}").body)["data"]["list"]
                    seed.ids += [int(x["id"]) for x in rows if str(x.get("name") or "").startswith(seed.own.prefix)]
                    text = self.js(row + ".innerText")
                    back = self.js("document.activeElement === document.querySelector('.ppanel [data-book]')")
                    self.ok(len(seed.ids) == 1 and "›" in text and back and still(frames),
                            f"запись из списка, {style}: после записи строка обновилась на месте (видов {len(set(frames))},"
                            f" записей {len(seed.ids)}), фокус на кнопке ({back})")
                    marks = self.js("(() => { const b = document.querySelector('.toastbox .banner'); if (!b) return -1;"
                                    " const p = getComputedStyle(b, '::before');"
                                    " return b.querySelectorAll(':scope > svg').length"
                                    " + (p.display !== 'none' && p.content !== 'none' ? 1 : 0) })()")
                    self.ok(marks == 1, f"запись из списка, {style}: у ответа один знак ({marks})")
        finally:
            if was != "sticla":
                self.client.post_json("/api/settings/theme", {"style": was, **theme})

    def row(self) -> None:
        """Ряд лиц главной: в покое не шевелится; щелчок за краем — ряд и рамка едут, колонка горит секунду и гаснет."""
        faces = "Array.from(document.querySelectorAll('.drow-faces > .drow-av'))"
        work = self.js("document.querySelectorAll('.gscroll > .gcol:not(.strip)').length")
        if work < 3:
            raise SystemExit(f"стенд: в сетке {work} работающих — ряду лиц нечего прокручивать, сценарий row не прогнан")
        # потолок клиники на одного меньше работающих — ряд прокручивается (выбор едет атрибутом, как из Setări)
        was = self.js("document.documentElement.dataset.cols || ''")
        self.js(f"document.documentElement.dataset.cols = '{work - 1}'; 1")
        try:
            for _ in range(30):
                if self.js(f"{faces}.length") >= work:
                    break
                time.sleep(0.1)
            n = self.js(f"{faces}.length")
            if n < work:
                raise SystemExit(f"стенд: в ряду лиц {n} лиц из {work} — сценарий row не прогнан")
            mine = re.compile(r"drow|\.lit\b|gcol.*@class")

            def quiet(d: dict) -> list[str]:
                return [m for m in d["muts"] if mine.search(m)] + [f"{r['kind']} {r['name']} {r['target']}"
                                                                   for r in d["runs"] if mine.search(r["target"])]

            self.move_to(5, 5)
            self.js("__mc.sample = null; __mc.reset(); 1")
            self.cdp.drain(LIVE_S + 1.5)
            d = self.take()
            self.ok(not quiet(d), f"ряд лиц: в покое (опрос канала прошёл) ряд и колонки не шевелятся ({quiet(d)[:3]})")

            target = f"{faces}[{work - 1}]"
            spots = f"JSON.stringify({faces}.map((f) => {{ const r = f.getBoundingClientRect(); return [r.left, r.top] }}))"
            before = self.js(spots)
            x, y = self.page.center(target)
            self.move_to(x, y)
            time.sleep(0.5)
            tip = self.js("(() => { const t = document.querySelector('.drow-tip[role=tooltip]'); return t ? t.textContent : '' })()")
            self.ok(bool(tip) and self.js(spots) == before, f"ряд лиц: наведение — карточка врача, лица на месте ({tip[:40]!r})")

            sample = ("() => { const s = document.querySelector('.gscroll'), f = document.querySelector('.drow-frame');"
                      " return [s ? Math.round(s.scrollLeft) : -1, f ? getComputedStyle(f).transform : '',"
                      " document.querySelectorAll('.gcol.lit, .gh-doc.lit').length]; }")
            # чей сдвиг — словом: шапка врача (место под стрелку ‹), бегунок полосы, строка заголовка, прочее
            self.js("(() => { window.__rowls = []; if (window.__rowpo) window.__rowpo.disconnect();"
                    " window.__rowpo = new PerformanceObserver((l) => { for (const e of l.getEntries()) for (const s of e.sources || []) {"
                    " const n = s.node && (s.node.nodeType === 1 ? s.node : s.node.parentElement);"
                    " window.__rowls.push(!n ? 'gone' : n.closest('.gh-doc') ? 'head' : n.closest('.grow-track') ? 'thumb'"
                    " : n.closest('.dp-daynav') ? 'nav'"
                    " : n.tagName.toLowerCase() + '.' + String(n.className).trim().split(/\\s+/).join('.')); } });"
                    " window.__rowpo.observe({ type: 'layout-shift', buffered: false }); return 1 })()")
            d = self.tap(target, 1.7, sample, scroll=False, before=True)
            moved = json.loads(self.js("(() => { window.__rowpo.disconnect(); return JSON.stringify(window.__rowls) })()"))
            ss = [s for s in d["samples"] if s]
            lefts = [s[0] for s in ss]
            self.ok(len(set(lefts)) >= 4 and lefts == sorted(lefts) and lefts[-1] > lefts[0],
                    f"ряд лиц: щелчок за краем — ряд едет плавно и в одну сторону ({lefts[:1]} … {lefts[-1:]}, видов {len(set(lefts))})")
            said, first = (self.js(f"{faces}[{i}].getAttribute('aria-label')") for i in (work - 1, 0))
            self.ok(said.endswith(" · pe ecran") and not first.endswith(" · pe ecran"),
                    f"ряд лиц: врач встал последним видимым, первый ушёл за край ({said!r}, {first!r})")
            frames = {s[1] for s in ss}
            runs = [(r["name"], r["target"], r["pseudo"]) for r in d["runs"] if r["kind"] == "transition"]
            self.ok(len(frames) >= 3 and any(n == "transform" and "drow-frame" in t for n, t, _p in runs),
                    f"ряд лиц: рамка «на экране» едет за рядом ({len(frames)} видов)")
            lit = [s[2] for s in ss]
            glow = [(n, t) for n, t, p in runs if (n == "box-shadow" and "gcol" in t and p == "::after")
                    or (n == "outline-color" and "gh-doc" in t)]
            self.ok(2 in lit and lit[-1] == 0 and len(glow) >= 4,
                    f"ряд лиц: колонка и шапка загораются и гаснут переходом (горело кадров {lit.count(2)},"
                    f" в конце {lit[-1:]}, переходов {len(glow)})")
            own = [r["name"] for r in d["res"] if "/api/schedule/live" not in r["name"]]
            self.ok(not own and not moved, f"ряд лиц: без своих запросов ({own[:2]}) и без сдвигов раскладки"
                                           f" ({sorted(set(moved))[:4]}, узлов {len(moved)})")

            self.move_to(5, 5)
            time.sleep(0.4)
            self.js("__mc.sample = null; __mc.reset(); 1")
            self.cdp.drain(1.5)
            d = self.take()
            self.ok(not quiet(d), f"ряд лиц: после подсветки — покой ({quiet(d)[:3]})")
        finally:
            self.js(f"document.documentElement.dataset.cols = {json.dumps(was)}; 1" if was
                    else "delete document.documentElement.dataset.cols; 1")
        self.row_after_free()
        self.row_keys()

    def row_after_free(self) -> None:
        """Выходной снимает сетку с экрана: на рабочем дне после него шапка едет за колонками, полоса и ‹ меняются."""
        got = json.loads(self.client.get("/api/settings/hours").body)["data"]["hours"]
        day, today = None, datetime.now(TZ).date()
        for k in range(8, 22):
            d = today + timedelta(days=k)
            if d.weekday() != today.weekday() and got[DAYS[(d + timedelta(days=1)).weekday()]]:
                r = self.client.post_json("/api/settings/hours", {"hours": {**got, DAYS[d.weekday()]: None}})
                free = json.loads(self.client.get(f"/api/schedule/canvas?date={d}").body)["data"]["empty"]
                if r.status == 200 and free:
                    day = d
                    break
        try:
            if day is None:
                raise SystemExit("стенд: за три недели нет дня без записей под выходной — сценарий row не прогнан")
            for path, where in (("/admin", "главная"), ("/admin/all", "«Programări»")):
                self.page.go(f"{path}?date={day}")
                time.sleep(1.2)
                self.row_step(f"{where}, выходной → рабочий")
                self.tap("document.querySelector('[aria-label=\"Ziua precedentă\"]')", 1.2)
                self.row_step(f"{where}, рабочий → выходной → рабочий")
        finally:
            self.client.post_json("/api/settings/hours", {"hours": got})

    def row_step(self, way: str) -> None:
        """С выходного — на следующий день и › : левый край каждой видимой шапки — на краю своей колонки."""
        if not self.js("!!document.querySelector('.dp-freeday')"):
            raise SystemExit(f"стенд: {way} — выходного на экране нет, сценарий row не прогнан")
        self.tap("document.querySelector('[aria-label=\"Ziua următoare\"]')", 1.2)
        # потолок на два меньше работающих: у ряда две остановки — вторая для захода, где первую уже помнит память
        self.js("(() => { const n = document.querySelectorAll('.gscroll > .gcol:not(.strip)').length;"
                " document.documentElement.dataset.cols = String(Math.max(1, n - 2)); return 1 })()")
        time.sleep(0.4)
        if not self.js("!!document.querySelector('.grow-arr.r')"):
            raise SystemExit(f"стенд: {way} — стрелки › нет, ряду нечего прокручивать, сценарий row не прогнан")
        was = self.row_state()
        self.tap("document.querySelector('.grow-arr.r')", 1.5)
        now = self.row_state()
        self.ok(now["at"] > was["at"] and now["n"] > 0 and not now["off"] and now["back"] and now["bar"] != was["bar"],
                f"ряд врачей, {way}: › сдвинула колонки ({was['at']} → {now['at']} px), шапки над своими колонками"
                f" (видимых {now['n']}, мимо на {now['off']} px), полоса «{was['bar']}» → «{now['bar']}», ‹ есть ({now['back']})")

    def row_state(self) -> dict:
        """Ряд врачей на экране: сдвиг, шапки мимо своих колонок, полоса; врач под фокусом — виден ли его столбец целиком."""
        return json.loads(self.js(
            "(() => { const s = document.querySelector('.gscroll'), b = s.getBoundingClientRect();"
            " const heads = [...document.querySelectorAll('.ghrow > .gh-doc')], x = (e) => Math.round(e.getBoundingClientRect().left);"
            " const seen = [...s.children].map((c, i) => [c, heads[i]]).filter(([c]) => {"
            " const r = c.getBoundingClientRect(); return r.right > b.left + 2 && r.left < b.right - 2 });"
            " const f = heads.findIndex((h) => h.contains(document.activeElement)), c = f < 0 ? null : s.children[f].getBoundingClientRect();"
            " return JSON.stringify({ at: Math.round(s.scrollLeft), n: seen.length,"
            " off: seen.map(([c, h]) => x(h) - x(c)).filter((d) => Math.abs(d) > 1),"
            " bar: document.querySelector('.grow-n').textContent, back: !!document.querySelector('.grow-arr.l'),"
            " who: f, whole: !!c && c.left >= b.left - 1 && c.right <= b.right + 1 }) })()"))

    def row_keys(self) -> None:
        """Шапку двигает и сам браузер: Tab, Shift+Tab, показ элемента — колонки едут за ней, врозь ни кадра."""
        both = "() => [document.querySelector('.gscroll').scrollLeft, document.querySelector('.ghrow').scrollLeft]"
        names = "[...document.querySelectorAll('.ghrow > .gh-doc:not(.strip) .nm a[href]')]"
        for path, where in (("/admin", "главная"), ("/admin/all", "«Programări»")):
            self.page.go(path)
            time.sleep(1.2)
            n = self.js(f"{names}.length")
            self.js(f"document.documentElement.dataset.cols = '{max(1, n - 2)}'; 1")
            time.sleep(0.4)
            if n < 3 or not self.js("!!document.querySelector('.grow-arr.r')"):
                raise SystemExit(f"стенд: {where} — врачей {n}, ряду нечего прокручивать, сценарий row не прогнан")
            for shift, way in ((0, "Tab"), (8, "Shift+Tab")):
                end = n - 1 if not shift else 0
                self.js(f"{names}[{n - 1 - end}].focus({{ preventScroll: true }}); 1")
                was, apart, lost = self.row_state(), [], []
                for _ in range(4 * n):
                    if self.row_state()["who"] == end:
                        break
                    self.js(f"__mc.sample = {both}; __mc.reset(); 1")
                    for kind in ("keyDown", "keyUp"):
                        self.cdp.cmd("Input.dispatchKeyEvent", type=kind, key="Tab", code="Tab", windowsVirtualKeyCode=9, modifiers=shift)
                    self.cdp.drain(0.9)
                    apart += [round(h - s) for s, h in (x for x in self.take()["samples"] if x) if abs(h - s) > 1]
                    got = self.row_state()
                    if got["who"] >= 0 and (got["off"] or not got["whole"]):
                        lost.append((got["who"], got["off"], got["whole"]))
                now = self.row_state()
                self.ok(now["who"] == end and now["at"] != was["at"] and not lost and not apart and not now["off"],
                        f"ряд врачей, {where}, {way} до края: колонки едут за фокусом ({was['at']} → {now['at']} px), врач под"
                        f" фокусом виден целиком (мимо: {lost[:2]}), шапка и колонки врозь — кадров {len(apart)} {sorted(set(apart))[:3]}")
            self.js("document.activeElement.blur(); 1")
            was = self.row_state()
            self.js(f"__mc.sample = {both}; __mc.reset(); {names}[{n - 1}].scrollIntoView({{ block: 'nearest', inline: 'nearest' }}); 1")
            self.cdp.drain(1.2)
            apart = [round(h - s) for s, h in (x for x in self.take()["samples"] if x) if abs(h - s) > 1]
            now = self.row_state()
            self.ok(now["at"] > was["at"] and not now["off"] and not apart,
                    f"ряд врачей, {where}, браузер подвёл к фамилии за краем: колонки едут туда же ({was['at']} → {now['at']} px),"
                    f" шапка и колонки врозь — кадров {len(apart)} {sorted(set(apart))[:3]}")

    def scenario(self, name: str, polls: int) -> None:
        print(f"[{self.label}] {name}")
        self.home()
        self.idle(polls) if name == "idle" else getattr(self, name.replace("-", "_"))()

    def late(self) -> None:
        """«Anunță întârzierea»: окно от метки, значка и вкладки не двигается от текстов, ступеней и «Copiat»."""
        dlg = "document.querySelector('dialog.dp-late')"
        box = ("() => { const d = document.querySelector('dialog.dp-late'); if (!d) return null;"
               " const b = d.querySelector('.lt-copy'), l = d.querySelector('.lt-list'), m = d.querySelector('.lt-msg');"
               " return [d.offsetTop, d.offsetHeight, d.open, Number(getComputedStyle(d).opacity),"
               " l ? l.offsetHeight : -1, m ? m.offsetTop : -1, d.querySelectorAll('.lt-row').length,"
               " b ? [b.offsetLeft, b.offsetTop, b.offsetWidth, b.disabled] : null,"
               " b ? (b.querySelector('span.on') || {textContent: ''}).textContent : '']; }")

        def place(s: list) -> tuple:
            """Место и высота окна, высота списка, место образца текста."""
            return (s[0], s[1], s[4], s[5])

        step = "Array.from({dlg}.querySelectorAll('.lt-steps button')).find((b) => b.textContent === '{m} min')"
        copy = f"{dlg}.querySelector('.lt-copy')"
        try:
            self.cdp.cmd("Browser.grantPermissions", origin=self.url,
                         permissions=["clipboardReadWrite", "clipboardSanitizedWrite"])
        except Exception as e:  # noqa: BLE001 — без разрешения остаётся запасной путь, итог тот же
            print(f"  … разрешение буфера не выдано ({str(e)[:80]}) — копия пойдёт запасным путём")
        with self.own("late") as seed:
            had = set(seed.used)
            now = datetime.now(TZ)
            t_now = now.hour * 60 + now.minute
            hours = seed.week().get(DAYS[date.fromisoformat(self.day).weekday()])

            def hhmm(m: int) -> str:
                return f"{m // 60:02d}:{m % 60:02d}"

            def fits(m: int, span: int) -> bool:
                return bool(hours) and hours[0] * 60 <= m and m + span <= hours[1] * 60

            def one(m: int, doctors: tuple, tag: str) -> int:
                """Запись ровно на минуту `m` дня (или громкий отказ засева) — 30 минут."""
                return seed.book(self.day, doctors=doctors, minutes=30, at=hhmm(m), minute=m - hours[0] * 60,
                                 step=24 * 60, away=0, tag=tag)

            def new_dk() -> tuple[str, str]:
                ((_, t, k),) = seed.used - had
                had.update(seed.used)
                return t, k

            # Врач значка выбирается до метки: соседи оставляют приёмы «În cabinet», а врач в кабинете значка не
            # получает — иначе в полном наборе значок молча не проверялся. Метке — врач со свободным окном.
            cols = json.loads(self.client.get(f"/api/schedule/canvas?date={self.day}").body)["data"]["columns"]
            taken = {c["id"]: [(int(b["time"][:2]) * 60 + int(b["time"][3:]), int(b["dur"])) for b in c["blocks"]]
                     for c in cols if c.get("id")}
            inside = {c["id"] for c in cols if any(b.get("status") == "arrived" for b in c["blocks"])}

            def free(k: str, m: int, span: int) -> bool:
                return all(a + d <= m or a >= m + span for a, d in taken.get(k, ()))

            soon = (t_now + 34) // 5 * 5
            ask_dk = next((k for k in ("d3", "d4", "d2") if k not in inside and free(k, soon, 30)), None)
            if fits(soon, 30) and ask_dk is None:
                raise SystemExit(f"стенд: у каждого из d2–d4 приём «În cabinet» ({sorted(inside)}) или занят {hhmm(soon)}"
                                 " — значку «врач не пришёл» некого дать, сценарий late не прогнан")
            # приём затянулся на ~20 минут; не втиснуть его в часы клиники до «сейчас» — приём с утра, незакрытый
            start = (t_now - 50) // 5 * 5
            pool = [k for k in ("d2", "d3", "d4") if k != ask_dk]
            if fits(start, 105):
                cab = one(start, tuple([k for k in pool if free(k, start, 105)] or pool), "Cabinet")
            else:
                cab = seed.book(self.day, doctors=tuple(pool), minutes=30, step=30, away=0.75, tag="Cabinet")
            t0, dk = new_dk()
            start = int(t0[:2]) * 60 + int(t0[3:])
            over = t_now - (start + 30)
            nxt = [one(start + 30, (dk,), "Urmator {n}"), one(start + 75, (dk,), "Urmator {n}")]
            had.update(seed.used)
            for to in ("waiting", "arrived"):
                r = self.client.post_json(f"/api/schedule/appointments/{cab}/status?screen=panel", {"to": to})
                if r.status != 200:
                    raise SystemExit(f"стенд: приём засева late не стал «{to}» ({r.status} {r.msg}) — сценарий не прогнан")
            head = ("(() => {{ const i = Array.from(document.querySelectorAll('.gscroll > .gcol'))"
                    ".findIndex((c) => c.dataset.dk === '{dk}');"
                    " return i < 0 ? null : document.querySelectorAll('.ghrow > .gh-doc')[i]; }})()")
            label = f"{head.format(dk=dk)}.querySelector('.dc-late')"
            ann = f"document.querySelector('.fl-row[data-appt=\"{cab}\"] .fl-late')"
            h_label = -1
            self.home()
            if over > 95:
                # незакрытый приём: новые часы следующих пациентов прошли — предупреждать некого, метки нет
                bare = self.js(f"(() => {{ const h = {head.format(dk=dk)}; return !!h && !h.querySelector('.dc-late, .dc-late-ask'); }})()")
                self.ok(bool(bare), f"незакрытый приём {t0} (+{over} мин по часам стенда): в шапке врача {dk}"
                                    " ни «+N min», ни значка — новые часы следующих прошли, предупреждать некого")
                self.tap("document.querySelectorAll('.fl-tab')[3]", 0.5)
                row = self.js(f"!!document.querySelector('.fl-row[data-appt=\"{cab}\"]')")
                self.ok(bool(row) and not self.js(f"!!{ann}"),
                        f"вкладка «În cabinet»: приём {t0} в ней есть, кнопки «Anunță» у него нет (строка {bool(row)})")
                self.tap("document.querySelectorAll('.fl-tab')[0]", 0.3)
                print("  … окно метки, ступени, «Copiat» и «Anunță» проверяются в часы клиники: сейчас приём не втиснуть"
                      " до «сейчас»")
            elif over < 10 or over > 60:
                print(f"  … пропуск метки: приём {t0} затянулся на {over} мин — ни опоздания (10…60), ни незакрытого"
                      " приёма; окно проверяется от значка")
            else:
                said = self.js(f"(() => {{ const l = {label}; return l ? l.textContent : ''; }})()") or ""
                shown = int(said[1:].split(" ")[0]) if said.startswith("+") else -1
                self.ok(abs(shown - over) <= 1,
                        f"метка: «{said}» в шапке врача {dk}, чей приём {t0} затянулся (по часам стенда +{over})")

                # 1. окно от метки: тексты пациентам в пути и пришли — окно, список и образец на месте
                d = self.tap(label, 1.0, box, before=True)
                seen = [s for s in d["samples"] if s]
                for _ in range(30):
                    if self.js(f"(() => {{ const b = {copy}; return !!b && !b.disabled; }})()"):
                        break
                    time.sleep(0.1)
                seen += [s for s in self.tap(f"{dlg}.querySelector('.lt-h')", 0.4, box, scroll=False)["samples"] if s]
                self.ok(bool(seen) and seen[0][2] and len({place(s) for s in seen}) == 1,
                        "окно метки: от первого кадра до прихода текстов окно, список и образец на месте"
                        f" ({sorted({place(s) for s in seen})[:3]})")
                self.ok(bool(seen) and seen[-1][7] is not None and not seen[-1][7][3],
                        f"окно метки: «Copiază» включилась, когда пришёл текст с сервера ({seen[-1][7] if seen else '—'})")
                h_label = seen[-1][1] if seen else -1

                # 2. ступени задержки: задето разное число людей — высота окна и списка та же
                by = {}
                for m in (10, 60, 10, 60):
                    d = self.tap(step.format(dlg=dlg, m=m), 0.5, box, scroll=False, after=True)
                    got = [s for s in d["samples"] if s]
                    by.setdefault(m, set()).update(s[6] for s in got)
                    seen += got
                self.ok(len(by.get(10, ())) == 1 and len(by.get(60, ())) == 1 and by[10] != by[60],
                        f"ступени: на 10 и 60 минутах задето разное число людей ({by}; записи {nxt})")
                self.ok(len({place(s) for s in seen}) == 1,
                        f"ступени: окно, список и образец не двигаются ({sorted({place(s) for s in seen})[:4]})")
                self.tap(step.format(dlg=dlg, m=60), 0.3, box, scroll=False)

                # 3. «Copiat»: ширина кнопки и место окна те же
                for _ in range(30):
                    if self.js(f"(() => {{ const b = {copy}; return !!b && !b.disabled; }})()"):
                        break
                    time.sleep(0.1)
                base = [s for s in self.take()["samples"] if s] or seen[-1:]
                got = [s for s in self.tap(copy, 1.0, box, scroll=False)["samples"] if s]
                words = [s[8] for s in got]
                self.ok(bool(words) and words[-1] == "Copiat",
                        f"«Copiază» → «Copiat» и остаётся: кому скопировано, видно ({sorted(set(words))})")
                looks = {(place(s), tuple(s[7][:3]) if s[7] else None) for s in got + base}
                self.ok(len(looks) == 1, f"«Copiat»: кнопка той же ширины, окно на месте (видов {len(looks)})")

                # 4. «Închide» — окно гаснет ступенью и уходит из дерева
                self.fades("окно опоздания, «Închide»", dlg,
                           self.tap(f"{dlg}.querySelector('.dlg-head button')", 0.8, box, scroll=False))

                # 5. вкладка «În cabinet»: «Anunță» открывает то же окно
                self.tap("document.querySelectorAll('.fl-tab')[3]", 0.5)
                has = self.js(f"!!{ann}")
                self.ok(has, "вкладка «În cabinet»: у затянувшегося приёма кнопка «Anunță»")
                if has:
                    got = [s for s in self.tap(ann, 1.0, box)["samples"] if s]
                    self.ok(bool(got) and got[-1][2] and {s[1] for s in got} == {h_label},
                            f"«Anunță»: окно открылось, высота та же, что от метки ({sorted({s[1] for s in got})} и {h_label})")
                    self.esc()
                    time.sleep(0.6)
                self.tap("document.querySelectorAll('.fl-tab')[0]", 0.3)

            # 6. значок «врач ещё не пришёл»: у врача, чей приём через полчаса, — место занято до наведения
            if not fits(soon, 30):
                none = self.js("!document.querySelector('.gridhead .dc-late-ask')")
                if hours and t_now >= hours[1] * 60:
                    self.ok(bool(none), "значок: клиника закрыта, приёмов впереди нет — значка нет ни у одного врача")
                print(f"  … значок «врач не пришёл» проверяется в часы клиники: приём на {hhmm(soon)} не втиснуть")
                return
            # врач в кабинете значка не получает — правило отмеченного держит late.test
            print(f"  … значок — у {ask_dk} (без «În cabinet»); метка — у {dk}"
                  + (f"; «În cabinet» у соседей: {sorted(inside)}" if inside else ""))
            one(soon, (ask_dk,), "Curand")
            t1, dk1 = new_dk()
            self.home()
            ask = f"{head.format(dk=dk1)}.querySelector('.dc-late-ask')"
            if not self.js(f"!!{ask}"):
                col = (f"(() => {{ const c = document.querySelector('.gscroll > .gcol[data-dk=\"{dk1}\"]');"
                       " const h = " + head.format(dk=dk1) + ";"
                       " if (!c || !h) return 'колонки нет';"
                       " return h.querySelector('.dc-load').textContent + ' | ' + Array.from(c.querySelectorAll('.gappt'))"
                       ".map((a) => a.dataset.st + ' ' + (a.getAttribute('title') || '').slice(0, 24)).join('; '); })()")
                raise SystemExit(f"стенд: у врача {dk1} с приёмом на {t1} нет значка «врач не пришёл» ({self.js(col)})"
                                 " — сценарий late не прогнан")
            look = (f"(() => {{ const a = {ask}; const r = a.getBoundingClientRect();"
                    " const row = Array.from(a.parentElement.children).map((c) => { const q = c.getBoundingClientRect();"
                    " return [Math.round(q.left), Math.round(q.top), Math.round(q.width)]; });"
                    " return JSON.stringify([Math.round(r.width), Number(getComputedStyle(a).opacity), row]); })()")
            m = self.cdp.cmd
            m("Input.dispatchMouseEvent", type="mouseMoved", x=SIZE[0] - 4, y=SIZE[1] - 4)
            time.sleep(0.3)
            cold = json.loads(self.js(look))
            x, y = self.page.center(f"{ask}.closest('.gh-doc')")
            m("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
            time.sleep(0.3)
            warm = json.loads(self.js(look))
            self.ok(cold[0] > 0 and cold[1] == 0,
                    f"значок: до наведения невидим, но место занято (ширина {cold[0]}, прозрачность {cold[1]})")
            self.ok(warm[1] == 1 and warm[2] == cold[2],
                    f"значок: наведение проявляет его, строка шапки не двигается ({cold[2]} → {warm[2]})")
            got = [s for s in self.tap(ask, 1.0, box, scroll=False, before=True)["samples"] if s]
            want = h_label if h_label > 0 else (got[-1][1] if got else -1)
            self.ok(bool(got) and got[0][2] and len({place(s) for s in got}) == 1 and got[-1][1] == want,
                    f"окно значка: с первого кадра на месте, высота та же, что у окна метки ({sorted({place(s) for s in got})[:3]},"
                    f" от метки {h_label})")
            self.esc()
            time.sleep(0.6)

def seed_start(now: datetime, day: list[int] | None, hours: int) -> int:
    """Самое раннее окно дня клиники не ближе двух часов от `now` (у верха сетки щелчок не прокручивает); нет — отказ."""
    if not day:
        raise SystemExit(f"засев: {now:%d.%m} у клиники выходной — записать некуда, стенд не прогнан")
    t = now.hour + now.minute / 60
    gap = 2 if hours <= 3 else 1
    for h0 in range(day[0], day[1] - hours + 1):
        if all(abs(h - t) >= gap for h in range(h0, h0 + hours)):
            return h0
    raise SystemExit(f"засев: в часах клиники {day[0]}–{day[1]} нет {hours} ч записей не ближе {gap} ч"
                     f" от {now:%H:%M} — стенд не прогнан")


def seed(c: Client, clinic: pathlib.Path, hours: int = 3) -> None:
    """Записи на сегодня (по три врача на час), не ближе двух часов от «сейчас»: в
    покое у них нет ни минутных порогов, ни прошедшего на глазах начала. Режим
    стилей сеет больше часов — сценарии статуса проходят по записям в каждом стиле.
    Часы — из `clinic.json` сервера (`seed_start`)."""
    now = datetime.now(TZ)
    week = json.loads(clinic.read_text(encoding="utf-8"))["hours"]
    h0 = seed_start(now, week.get(("mon", "tue", "wed", "thu", "fri", "sat", "sun")[now.weekday()]), hours)
    print(f"  засев: {hours} ч с {h0:02d}:00 (сейчас {now:%H:%M})")
    day = now.date().isoformat()
    n = 0
    for dh in range(hours):
        for dk in ("d2", "d3", "d4"):
            n += 1
            r = c.post_json("/api/schedule/appointments", {
                "date": day, "time": f"{h0 + dh:02d}:00", "doctor": dk, "service": "pain",
                "name": f"Proba Miscare {n}", "phone": f"06977{n:04d}"})
            if r.status != 200:
                raise SystemExit(f"засев не удался ({h0 + dh:02d}:00 {dk}): {r.status} {r.body[:120]}")


class Seed:
    """Свой засев сценария (семьи сценариев) на одном сервере — заготовка нового сценария.

    Имена — фамилия семьи и номер или слово (`person`), телефоны — из её диапазона: ни поиск, ни
    «первая строка», ни сосед по прогону не подсунут чужую фишу. Запись — на первый СВОБОДНЫЙ старт
    рабочего дня клиники (`book`), а не на жёсткий час: занятое соседом место (`SLOT_TAKEN`)
    пропускается, сегодня — не ближе `away` часов от «сейчас» (у таких записей нет минутных порогов),
    старт, уже взятый этим засевом, второй раз не берётся. Уборка — `drop`: строки своих записей
    уходят из базы целиком, без отмены — отмена освобождает место «Vrea mai devreme» и зажигает
    колокольчик у соседей."""

    def __init__(self, run: "Run", fam: str, own: Own):
        self.run, self.fam, self.own = run, fam, own
        self.n = 0
        self.ids: list[int] = []
        self.used: set[tuple[str, str, str]] = set()

    def person(self, tag: str = "") -> tuple[str, str]:
        """Новые имя и телефон: «Фамилия tag» (`{n}` в tag — номер по порядку; без tag — номер)."""
        self.n += 1
        if self.n > 99:
            raise SystemExit(f"стенд: у засева {self.own.prefix} кончились телефоны — сценарий {self.fam} не прогнан")
        name = f"{self.own.prefix} {tag.format(n=self.n) if tag else self.n}"
        return name, f"{self.own.phones}{self.n:02d}"

    def week(self) -> dict:
        if self.run.clinic is None:
            raise SystemExit(f"стенд: clinic.json сервера не известен — сценарий {self.fam} не прогнан")
        return json.loads(self.run.clinic.read_text(encoding="utf-8"))["hours"]

    def workday(self, after: int = 1, hours: int = 4, within: int = 14) -> date:
        """Первый рабочий день клиники не раньше `after` дней от сегодня, открытый не меньше `hours` часов."""
        week, today = self.week(), datetime.now(TZ).date()
        for k in range(after, after + within):
            d = today + timedelta(days=k)
            h = week.get(DAYS[d.weekday()])
            if h and h[1] - h[0] >= hours:
                return d
        raise SystemExit(f"стенд: за {within} дней нет рабочего дня в {hours} ч — сценарий {self.fam} не прогнан")

    def starts(self, day: date, minutes: int, minute: int, step: int, at: str, away: float) -> list[str]:
        h = self.week().get(DAYS[day.weekday()])
        if not h:
            return []
        out = [at] if at else []
        t = h[0] * 60 + minute
        while t + minutes <= h[1] * 60:
            out.append(f"{t // 60:02d}:{t % 60:02d}")
            t += step
        now = datetime.now(TZ)
        if day == now.date():
            t_now = now.hour * 60 + now.minute
            out = [x for x in out if abs(int(x[:2]) * 60 + int(x[3:]) - t_now) >= away * 60]
        return list(dict.fromkeys(out))

    def book(self, days, *, doctors=("d2", "d3", "d4"), minutes: int | None = None, service: str = "pain",
             at: str = "", minute: int = 0, step: int = 60, away: float = 2, tag: str = "", **extra) -> int:
        """Своя запись на первый свободный старт: дни `days` по порядку (день или список; строка ISO
        или date), в дне — `at`, если дан, затем от открытия клиники шагом `step` минут с `minute`
        минут часа, на каждом старте — врачи `doctors` по порядку. `minutes` — длительность, выбранная
        руками (нет — длительность услуги; поиск тогда считает час). Номер записи — по своему имени."""
        days = [days] if isinstance(days, (str, date)) else list(days)
        name, phone = self.person(tag)
        body = {"service": service, "name": name, "phone": phone, **extra}
        if minutes:
            body["duration"] = str(minutes)
        for d in days:
            d = date.fromisoformat(d) if isinstance(d, str) else d
            for t in self.starts(d, minutes or 60, minute, step, at, away):
                for dk in doctors:
                    if (d.isoformat(), t, dk) in self.used:
                        continue
                    r = self.run.client.post_json("/api/schedule/appointments",
                                                  {**body, "date": d.isoformat(), "time": t, "doctor": dk})
                    if r.status != 200 and r.msg in SLOT_TAKEN:
                        continue
                    if r.status != 200:
                        raise SystemExit(f"засев {self.fam} не удался ({d} {t} {dk}, {name}): {r.status} {r.body[:120]}")
                    self.used.add((d.isoformat(), t, dk))
                    rows = json.loads(self.run.client.get(f"/api/schedule/day?date={d.isoformat()}").body)["data"]["list"]
                    aid = next((int(x["id"]) for x in rows if x.get("name") == name and not x.get("is_note")), 0)
                    if not aid:
                        raise SystemExit(f"стенд: запись засева {self.fam} «{name}» не нашлась в дне {d} — сценарий не прогнан")
                    self.ids.append(aid)
                    return aid
        raise SystemExit(f"стенд: свободного старта для засева {self.fam} нет ни в одном из дней {[str(x) for x in days]}"
                         " — сценарий не прогнан")

    def patient(self, tag: str = "") -> int:
        """Своя фиша без визитов — путём клиники; номер фиши."""
        name, phone = self.person(tag)
        return new_patient(self.run.client, name, phone)

    def drop(self) -> None:
        """Убрать свои записи: строки визитов и всё, что на них ссылается, — из базы сервера. Фиши
        остаются: их имена свои и чужому поиску не попадутся."""
        if not self.ids or self.run.data_dir is None:
            return
        con = sqlite3.connect(str(self.run.data_dir / "dental.db"), timeout=5)
        try:
            ids = ",".join(str(int(i)) for i in self.ids)
            for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
                cols = {r[1] for r in con.execute(f'PRAGMA table_info("{table}")')}
                refs = {r[3] for r in con.execute(f'PRAGMA foreign_key_list("{table}")') if r[2] == "appointments"}
                for col in (refs | (cols & {"appointment_id", "appt_id"})) if table != "appointments" else ():
                    con.execute(f'DELETE FROM "{table}" WHERE "{col}" IN ({ids})')
            con.execute(f"DELETE FROM appointments WHERE id IN ({ids})")
            con.commit()
        finally:
            con.close()
        self.ids.clear()

    def __enter__(self) -> "Seed":
        return self

    def __exit__(self, *exc) -> None:
        self.drop()


DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WL_DAYS = (3, 4, 5, 6)      # дни мест «Vrea mai devreme» от сегодня; желающие — позже, с 8-го


def wl_day(n: int) -> str:
    return (datetime.now(TZ).date() + timedelta(days=n)).isoformat()


def wl_cancel(c: Client, aid: int) -> None:
    c.post_json(f"/api/schedule/appointments/{aid}/status?screen=panel", {"to": "cancelled"})


def seed_link(s1: Server) -> None:
    """Premium 2а до старта сервера: файл лицензии с правом `sms_link` (ключ прогона) и галочки ссылки и
    плашки ответов в clinic.json — как у клиники Premium, включившей их на экране SMS."""
    cfg = json.loads(s1.clinic.read_text(encoding="utf-8"))
    cfg["sms"] = {**(cfg.get("sms") or {}), "link": {"confirm": True, "notify": True}}
    s1.clinic.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    plink_license(s1.dir, {"url": "http://127.0.0.1:9/", "token": "stand-" + "z" * 40}, {"sms_link": 400})


def seed_pick(c: Client) -> None:
    """Фиши сценария patient (`PICK_NAMES`) без визитов — путём клиники, у каждой свой телефон."""
    for n, name in enumerate(PICK_NAMES):
        phone = PICK_PHONE[:-1] + str(int(PICK_PHONE[-1]) + n)
        r = c.post_json("/api/patients", {"name": name, "phone": phone})
        if not json.loads(r.body).get("ok") or r.msg == "dup_pat":
            raise SystemExit(f"засев: фиша {name} не заведена: {r.status} {r.body[:160]}")


def seed_plan(c: Client) -> tuple[int, str]:
    """Фиша с планом лечения и шаблоны плана клиники — путём клиники; id фиши и имя
    услуги прайса с ценой одним числом (под ней окно правки показывает подсказку)."""
    r = c.post_json("/api/settings/plan-templates", {"new": PLAN_TPLS})
    if r.msg != "ok_set":
        raise SystemExit(f"засев: шаблоны плана не сохранились: {r.status} {r.body[:160]}")
    pid = new_patient(c, "Proba Plan Miscare", "069778800")
    for body in ({"procedure": "Coroană de probă", "tooth": "26", "price": "3000"},
                 {"procedure": "Detartraj de probă", "price": "700"}):
        r = c.post_json(f"/api/patients/{pid}/plan", body)
        if r.status != 200:
            raise SystemExit(f"засев: позиция плана не записалась: {r.status} {r.body[:160]}")
    priced = [s["label"] for s in json.loads(r.body)["data"]["appoint"]["services"] if s["price"] is not None]
    if not priced:
        raise SystemExit("засев: в прайсе клиники нет услуги с ценой одним числом — сценарий plan не прогнан")
    return pid, priced[0]


# Прайс засева: категории и строки «только план» — путём клиники (POST /api/tarife).
TARIFE_CATS = {
    "Terapie": [f"Restaurare pe {n} suprafețe – {m}" for m in ("compozit", "fluid", "ionomer") for n in (1, 2, 3)],
    "Endodonție": [f"Tratament endodontic – {n} canale" for n in (1, 2, 3, 4)] + ["Pansament calmant", "Ax radicular"],
    "Protetică": [f"Coroană {m}" for m in ("din zirconiu", "metalo-ceramică", "E.max", "provizorie", "telescopică")],
    "Chirurgie": [f"Extracție {m}" for m in ("monoradicular", "pluriradicular", "molar de minte", "rest radicular")],
}
# Окна, стоящие на странице с черновиком, спрашивали бы Edge при уходе: сценарию поиска услуги это не нужно.
NO_UNLOAD = ("(() => { const add = window.addEventListener; window.addEventListener = function (t, ...r) {"
             " if (t === 'beforeunload') return; return add.call(this, t, ...r); }; })()")


def seed_tarife(c: Client) -> None:
    cats = [{"key": f"k{i}", "name": n} for i, n in enumerate(TARIFE_CATS)]
    new = [{"ro": ro, "ru": "", "price": str(300 + 50 * j), "cat": f"k{i}"}
           for i, rows in enumerate(TARIFE_CATS.values()) for j, ro in enumerate(rows)]
    new.append({"ro": "Consultație de probă fără categorie", "ru": "", "price": "150", "cat": ""})
    r = c.post_json("/api/tarife", {"cats_new": cats, "new": new})
    if r.status != 200:
        raise SystemExit(f"засев: прайс не записался: {r.status} {r.body[:160]}")


def price_csv(folder: pathlib.Path, n: int) -> pathlib.Path:
    """Файл импорта: новые строки в новых категориях, две изменённые цены, две строки с ошибкой.
    Имена — свои у каждого прохода: второй стиль импортирует снова, а не «нечего импортировать»."""
    rows = ["Categoria;Denumire;Preț"]
    for k, cat in enumerate(("Igienă", "Ortodonție", "Radiologie")):
        rows += [f"{cat} {n};Procedură de import {n}.{k}.{i};{100 + 10 * i}" for i in range(14)]
    rows += [f"Terapie;{TARIFE_CATS['Terapie'][0]};{555 + n}", f"Chirurgie;{TARIFE_CATS['Chirurgie'][0]};{666 + n}"]
    rows += [";;100", f"Igienă {n};;200"]
    path = folder / f"pret-{n}.csv"
    path.write_text("".join(r + chr(10) for r in rows), encoding="utf-8")
    return path


def visits_book(folder: pathlib.Path, n: int) -> pathlib.Path:
    """Файл импорта с записями: 48 пациентов на неделю вперёд и в прошлом, три врача клиники и
    незнакомый (шаг «Medici»), строки без часа, пересечение у одного врача. Имена и телефоны — свои у
    каждого прохода: второй стиль импортирует снова, а не «există deja»."""
    import pimport_samples as S
    from datetime import date as _date, time as _time, timedelta as _td
    today = datetime.now(TZ).date()
    docs = ["Activ Doi", "Activ Trei", "Activ Patru", "Popescu"]
    rows = [["Nume", "Telefon", "Data programării", "Ora", "Medic", "Procedură"]]
    for i in range(48):
        day = today + _td(days=7 + i % 5) if i % 6 else today - _td(days=40 + i)
        hour = None if i % 9 == 4 else (4, _time(8 + (i // 4) % 10, 30 * (i % 2)))
        rows.append([f"Importescu{n} Pacient{i}", f"0697{n % 10}{i:04d}", (1, _date(day.year, day.month, day.day)),
                     hour, docs[i % 4], "Consultație" if i % 3 else None])
    path = folder / f"programari-{n}.xlsx"
    path.write_bytes(S.timed_book(rows))
    return path


def broken_tree(css: str = "", patch: tuple[str, str, str] | None = None, swap: tuple[str, str] | None = None) -> pathlib.Path:
    """Копия `bot/` с поломкой: дописка или замена (`swap`) в panel.css, замена в движке (`patch`); нечего ломать — устарел."""
    dst = pathlib.Path(tempfile.mkdtemp(prefix="dp_motion_")) / "bot"
    shutil.copytree(BOT, dst, ignore=shutil.ignore_patterns("__pycache__"))
    sheet = dst / "app" / "static" / "css" / "panel.css"
    if swap:
        text = sheet.read_text(encoding="utf-8")
        if swap[0] not in text:
            raise SystemExit(f"пара: в panel.css нет {swap[0]!r} — стенд устарел вместе с CSS")
        sheet.write_text(text.replace(swap[0], swap[1], 1), encoding="utf-8", newline="")
    if css:
        with open(sheet, "ab") as f:
            f.write(("\n" + css + "\n").encode("utf-8"))
    if patch:
        p = dst / patch[0]
        text = p.read_text(encoding="utf-8")
        if patch[1] not in text:
            raise SystemExit(f"пара: в {patch[0]} нет {patch[1]!r} — стенд устарел вместе с кодом")
        p.write_text(text.replace(patch[1], patch[2], 1), encoding="utf-8", newline="")
    return dst


# (сценарий, чем сломано, как сломать) — каждая обязана покраснеть СВОИМ сценарием
PAIRS = [
    ("idle", "«сейчас» в конверте канала", {"patch": (
        "app/core/api.py", 'out = {"screen": screen, "date": d.isoformat(), "live": state is not None}',
        'out = {"screen": screen, "date": d.isoformat(), "live": state is not None, "now": __import__("time").time()}')}),
    ("idle", "бесконечный пульс цифры вкладки", {"css": "@keyframes mc-pulse{50%{opacity:.6}}.fl-tab b{animation:mc-pulse 1s infinite}"}),
    ("dialog", "окно без перехода", {"css": "dialog[open]{transition:none !important}"}),
    ("row", "рамка ряда лиц прыгает без перехода", {"css": ".drow-frame{transition:none !important}"}),
    ("row", "колонка гаснет без перехода", {"css": ".gscroll>.gcol::after{transition:none !important}"}),
    ("row", "лица ряда пульсируют в покое", {"css": "@keyframes mc-row{50%{opacity:.8}}.drow-av{animation:mc-row 1s infinite}"}),
    ("row", "подсветка сдвигает ряд лиц в строке заголовка", {"css": "body:has(.gcol.lit) .drow{margin-top:8px}"}),
    ("row", "место под стрелку переезжает к первому видимому",
     {"css": ".gridcard.rolls .ghrow>.gh-doc:not(.arr-l) .dc-top{padding-left:4px !important}"}),
    ("row", "бегунок ряда едет раскладкой", {"js": "new MutationObserver(() => { const i = document.querySelector('.grow-track i');"
                                             " const m = i && /translateX\\(([-\\d.e]+)%\\)/.exec(i.style.transform); if (!m) return;"
                                             " i.style.transform = ''; i.style.left = (parseFloat(m[1]) * parseFloat(i.style.width) / 100) + '%';"
                                             " }).observe(document, { subtree: true, attributes: true, attributeFilter: ['style'] });"}),
    ("row", "слушатель ряда не возвращается после выходного",
     {"js": "(() => { let free = false; const add = EventTarget.prototype.addEventListener;"
            " new MutationObserver(() => { if (document.querySelector('.dp-freeday')) free = true; })"
            ".observe(document, { subtree: true, childList: true });"
            " EventTarget.prototype.addEventListener = function (type, ...rest) {"
            " if (free && type === 'scroll' && this instanceof Element && this.matches('.gscroll')) return;"
            " return add.call(this, type, ...rest); }; })();"}),
    ("row", "шапка едет за фокусом без колонок",
     {"js": "(() => { const add = EventTarget.prototype.addEventListener;"
            " EventTarget.prototype.addEventListener = function (type, ...rest) {"
            " if (this instanceof Element && this.matches('.ghrow')) return;"
            " return add.call(this, type, ...rest); }; })();"}),
    ("answer", "галочка «Vin» без движения", {"css": ".gappt.vin .gvin{animation:none !important}"}),
    ("answer", "плашка ответа без затухания", {"css": ".toastbox .dp-ans-w{transition:none !important}"}),
    ("status", "вид выключенной кнопки без задержки", {"css": ".savebtn.ag-next:disabled,.dk-btn:disabled,.dp-free-btn:disabled{transition:none !important}"}),
    ("menu", "меню без перехода", {"css": ".dp-cmenu{transition:none !important}"}),
    ("toast", "въезд ответа снова под .anim", {"swap": (" .toastbox .banner{animation:dp-toast .3s ease both}",
                                                         " .anim .toastbox .banner{animation:dp-toast .3s ease both}")}),
    ("reduce", "появление окна без охраны reduced-motion", {"css": "dialog[open]{transition:opacity var(--dur-fast) ease !important}"
                                                               "@starting-style{dialog[open]{opacity:0}}"}),
    ("leave", "смыкание выключено", {"css": ".fl-list{--motion-flip:none}"}),
    ("leave", "призрака ушедшей строки нет", {"css": ".fl-row.leaving{display:none !important}"}),
    ("close", "окно без затухания", {"css": "dialog{transition:none !important}"}),
    ("close", "окно модально, пока гаснет", {"js": "document.addEventListener('cancel', (e) => { if (e.target.tagName === 'DIALOG')"
                                                " { e.preventDefault(); setTimeout(() => e.target.close(), 200); } }, true);"}),
    ("close", "меню не гаснет", {"css": ".dp-cmenu.out{opacity:1 !important}"}),
    ("close", "плашка не гаснет", {"css": ".toastbox.out{opacity:1 !important}"}),
    ("move", "переезд блока выключен", {"css": ".gridbody{--motion-flip:none}"}),
    ("stats", "графики Statistici без проявления", {"css": ".dp-react-root.anim .spark{animation:none !important}"}),
    ("stats", "столбцы Statistici не растут", {"css": ".anim .stx-bar{animation:none !important}"}),
    ("stats", "вход Statistici играет и на смене периода", {"css": ".stx-bar{animation:stx-grow-y .55s both !important}"}),
    ("print", "призрак строки на листе", {"css": "@media print{.fl-row.leaving{display:flex !important;animation:fl-out 9s both !important}}"}),
    ("plan", "хозяин снимает окно в кадре закрытия", {"js": "(() => { const real = window.matchMedia.bind(window);"
                                                         " window.matchMedia = (q) => (/prefers-reduced-motion/.test(q)"
                                                         " ? { matches: false, media: q, onchange: null, addEventListener() {}, removeEventListener() {},"
                                                         " addListener() {}, removeListener() {}, dispatchEvent: () => false } : real(q)); })();"}),
    ("plan", "высота окна шаблона по содержимому", {"css": ".dp-react-root .dp-plan-tpl .tp-win{height:auto !important}"
                                                        ".dp-react-root .dp-plan-tpl .tp-warn[aria-hidden]{display:none !important}"}),
    ("plan", "подсказка прайса в окне правки без места", {"css": ".dp-react-root .dp-plan-edit .pe-note{min-height:0 !important}"}),
    ("plan", "гаснущее окно на листе", {"css": "@media print{dialog:not([open]){display:block !important}}"}),
    ("licente", "окно лицензий снимается без затухания", {"css": "dialog.dp-oss{transition:none !important}"}),
    ("licente", "высота окна лицензий по содержимому", {"css": ".dp-oss-two{height:auto !important;max-height:460px}"}),
    ("tile", "подъём на :hover вместо пометки", {"css": ".gappt:not(:hover){translate:none !important}"
                                                      ".gappt:hover{translate:0 var(--lift-block) !important}"}),
    ("tile", "блок не поднимается", {"css": ".gappt[data-hov]{translate:none !important}"}),
    ("tile", "в миг хвата блок не на своём месте", {"css": ".gridbody[data-dragging] .gappt{translate:0 -9px !important}"}),
    ("tile", "зубчик виден до наведения", {"css": ".gappt .apact.on-hov{opacity:1 !important}"}),
    ("tile", "зубчик при наведении не всплывает", {"css": ".gappt .apact.on-hov{opacity:0 !important}"}),
    ("tile", "скрытый зубчик ловит мышь", {"css": ".gappt .apact.on-hov{pointer-events:auto !important}"}),
    ("tile", "зубчик всплывает рывком", {"css": ".gappt .apact.on-hov{transition:none !important}"}),
    ("tile", "зубчик снят из разметки до наведения — оборота нет",
     {"css": ".gappt:not([data-hov]) .apact.on-hov{display:none !important}"}),
    ("tile", "зубчик проявляется и без движения", {"css": ".gappt .apact.on-hov{transition:opacity .15s ease !important}"}),
    ("tile", "место под зубчик берётся при наведении", {"css": ".gappt[data-hov]:not(.slim) b{padding-right:38px !important}"
                                                        ".gappt[data-hov]{height:calc(var(--cell) * .8) !important}"}),
    ("tile", "цель броска «De mutat» накрывает низ сетки, как прежняя полка",
     {"css": ".dp-tray-chip.aim{position:fixed !important;left:0 !important;right:0 !important;bottom:0 !important;"
             "height:60px !important}"}),
    ("tile", "кнопка «De mutat» не зовёт бросить", {"css": ".dp-tray-chip.aim{display:none !important}"}),
    ("tile", "окно не сворачивается в блок", {"css": "dialog[data-grow]:not([open]){transform:none !important}"}),
    ("tile", "окно уходит без своего перехода", {"css": "dialog[data-grow]:not([open]){transition:transform var(--dur-fast) ease !important}"}),
    ("tile", "клиенту сказано «движения нет»", {"js": "(() => { const real = window.matchMedia.bind(window);"
                                                   " window.matchMedia = (q) => (/prefers-reduced-motion/.test(q)"
                                                   " ? { matches: false, media: q, onchange: null, addEventListener() {}, removeEventListener() {},"
                                                   " addListener() {}, removeListener() {}, dispatchEvent: () => false } : real(q)); })();"}),
    ("event", "вспышки «a venit» нет", {"css": ".gappt.moved[data-st=\"waiting\"] .gfx{animation:none !important}"}),
    ("event", "пульс «în cabinet» без конца", {"css": ".gappt[data-st=\"arrived\"] .gfx::before{content:'';position:absolute;left:0;"
                                                    "top:0;bottom:0;width:6px;background:var(--bar);"
                                                    "animation:g-beat .44s ease-in-out infinite !important}"}),
    ("event", "завершённый блок не переворачивается", {"css": ".gappt.moved[data-st=\"done\"]{animation:dp-moved-g 1.2s ease !important}"}),
    ("event", "переворот на листе", {"css": "@media print{.gappt.moved[data-st=\"done\"]{animation:g-flip 9s !important}}"}),
    ("agenda", "нажатая кнопка вида шире — соседняя сдвигается", {"css": ".ag-view button::after{content:none !important}"}),
    ("agenda", "переключатель вида у свёрнутого блока", {"css": ".dp-react-root .agenda.dp-fold:not([open]) > summary .ag-view"
                                                             "{display:inline-flex !important}"}),
    ("focus", "клиент не снимает фокус с открывшего окно", {"js": "HTMLElement.prototype.blur = function () {};"}),
    ("pimport", "подсказки блока визитов прячутся на время проверки", {"css": ".pi[aria-busy=true] .pi-visits > .hint"
                                                                         "{display:none !important}"}),
    ("pimport", "полоса шагов выше на шаге «Medici»", {"css": ".pi:has(.pi-docs) .pi-steps{margin-top:12px !important}"}),
    ("tarife", "окно импорта по содержимому", {"css": "dialog.tf-imp .rg-dlg-b{height:auto !important}"}),
    ("tarife", "нажатая вкладка импорта шире", {"css": "dialog.tf-imp .tf-imp-tabs>button::after{content:none !important}"}),
    ("tarife", "поле поиска забирает свободное место ряда", {"css": ".tf .tf-find{flex:1 1 220px !important}"}),
    ("tarife", "число найденного в потоке, без места", {"css": ".tf .tf-find{display:flex !important;gap:8px}"
                                                      ".tf .tf-find>span{position:static !important;translate:none !important}"
                                                      ".tf .tf-find>span:empty{display:none !important}"
                                                      ".tf .tf-find .dp-fld{padding-right:12px !important}"}),
    ("tarife", "полоса записи снимается без правки", {"css": ".tf .tf-save.off{display:none !important}"}),
    ("tarife", "полоса записи без перехода", {"css": ".tf .tf-save{transition:none !important}"}),
    ("tarife", "пометка удаления строкой под именем", {"css": ".tf .tf-tbl tr.tf-gone td:first-child::after"
                                                       "{content:'se șterge la salvare';display:block;font-size:12px}"}),
    ("tarife", "отмена удаления шире корзины", {"css": ".tf .tf-tbl .rg-ib.tf-undo{width:auto !important}"
                                                  ".tf .tf-tbl .rg-ib.tf-undo::after{content:' Anulează';font-size:13px}"}),
    ("tarife", "плитка ниже строки правки", {"css": ".tf .tf-val{height:auto !important;line-height:1.2 !important}"
                                              ".tf .tf-tbl tr:not(.tf-open) td.tf-act>*{height:22px !important}"}),
    ("tarife", "в правке у строки одна кнопка вместо двух мест", {"css": ".tf .tf-tbl tr.tf-open td.tf-act>.tf-pen{display:none !important}"}),
    ("tarife", "сводка Setări выше в правке", {"css": ".dp-react-root table.sv-tbl tr.sv-sum.on>td{padding-block:14px !important}"}),
    ("tarife", "фиша Setări без проявления", {"css": ".dp-react-root table.sv-tbl tr.sv-panel>td{transition:none !important}"}),
    ("tarife", "строка отказа окна категории без места", {"css": "dialog.tf-dlg .st-err:empty{display:none !important}"}),
    ("tarife", "полоса записи проявляется и без движения", {"css": ".tf .tf-save{transition:opacity .15s ease !important}"}),
    ("picker", "подсказка прайса в окне с зуба без места", {"css": "dialog.dp-plan-dlg .pd-note{min-height:0 !important}"}),
    ("picker", "список услуг в потоке окна", {"css": ".dp-svc-list{position:static !important}"}),
    ("picker", "список услуг не в верхнем слое", {"js": "delete HTMLElement.prototype.showPopover;"}),
    ("patient", "плашка выбранной фиши выше поля", {"css": ".dp-pick-chip{height:auto !important;padding:10px !important}"}),
    ("patient", "дата рождения при выбранной фише снята без места", {"css": ".dp-pick-off{display:none !important}"}),
    ("patient", "список фиш не в верхнем слое", {"js": "delete HTMLElement.prototype.showPopover;"}),
    ("nextvisit", "блок следующего визита без места под ответ", {"css": ".dp-react-root .dp-card-nx{min-height:0 !important}"}),
    ("nextvisit-busy", "окно визита растёт от центра", {"css": "dialog{margin-top:auto !important;margin-bottom:auto !important}"}),
    # в списке действий кнопка во всю ширину колонки: подпись держат обе защиты, и пара снимает обе
    ("wa", "кнопка по содержимому, скрытые подписи сняты из потока",
     {"css": ".dp-react-root .dlg-form .dp-card-act.dp-card-wa{align-self:flex-start !important;width:auto !important}"
             ".dp-react-root .dp-card-wa > span[aria-hidden=\"true\"]{display:none !important}"}),
    ("wa", "буфер отказывает", {"js": "if (navigator.clipboard) for (const k of ['write', 'writeText'])"
                                      " Object.defineProperty(navigator.clipboard, k, {value: () => Promise.reject(new Error('no'))});"
                                      " Document.prototype.execCommand = () => false;"}),
    ("wa", "без ссылки сказано «Copiat»", {"js": WA_LINKED}),
    ("wa-noaddr", "строки «без адреса» нет в карточке визита", {"patch": (
        "app/core/visits.py", 'out["wa_warn"] = msg_text("wa_no_address")', 'pass')}),
    ("notices-row", "у ответа проверки нет места под две строки", {"css": ".dp-notice-test{min-height:0 !important}"}),
    ("bell", "число на колокольчике в ряду, кнопка по содержимому", {"css": ".dp-bell{width:auto !important;padding:0 8px !important}"
                                                                       ".dp-bell-n{position:static !important}"}),
    ("bell", "панель колокольчика не в верхнем слое", {"js": "delete HTMLElement.prototype.showPopover;"}),
    ("bell", "полоса новой строки в потоке списка", {"css": ".dp-bell-more{position:static !important;transform:none !important}"}),
    ("bell", "непрочитанная строка выше прочитанной", {"css": ".dp-bell-row.new{padding-bottom:19px !important}"}),
    ("wl-tick", "подстрочник галочки окна визита есть только у стоящей",
     {"css": ".dp-react-root .dp-card-early:has(.dp-card-tog:not(.on)) .dp-card-early-s{display:none !important}"}),
    ("wl-tick", "ряд галочек окна записи ломается от галочки",
     {"css": ".dp-addrow:has(input:checked){flex-direction:column !important}"}),
    ("wl-section", "раскрытый раздел мест растёт со списком",
     {"css": ".dp-places .dp-pl-list{height:auto !important;max-height:none !important}"}),
    ("wl-section", "счётчик пустого раздела выше прочих",
     {"css": ".dp-places .dk-cnt.muted{padding:16px 10px !important}"}),
    ("wl-muta", "у строки «Confirmă» нет третьей строки",
     {"css": ".dp-pl-p:has(.dp-pl-cancel) .dk-b > small:last-child{display:none !important}"}),
    ("wl-screen", "таблица экрана мест въезжает",
     {"css": "@keyframes mc-in{from{margin-top:60px}}.dp-places-scr .dp-pls-tab{animation:mc-in .6s ease both}"}),
    ("wl-sms", "слово человека без места заранее", {"css": ".dp-pl-wl[aria-hidden]{display:none !important}"}),
    ("list-book", "кнопка строки занимает место только при наведении",
     {"css": ".dp-react-root .dp-pl-tbl tr:not(:hover) .dp-pl-book{display:none !important}"}),
    ("list-book", "место под имя в карточке — по имени", {"css": ".dp-react-root .ppanel .pp-head{min-height:0 !important}"}),
    ("list-book", "колонка врача по содержимому",
     {"css": ".dp-react-root .dp-pl-tbl .dp-pl-doc,.dp-react-root .dp-pl-docn{width:auto !important;min-width:0 !important}"}),
    ("list-book", "у ответа две галочки", {"css": ".toastbox .banner.ok::before{display:inline-block !important}"}),
    ("sms-accept", "галочка согласия меняет высоту окна",
     {"css": ".dp-ask-agree:has(input:checked){padding-bottom:20px !important}"}),
    ("late", "список окна опоздания по содержимому", {"css": ".dp-late .lt-list{height:auto !important}"}),
    ("late", "подписи «Copiază» и «Copiat» сняты из потока",
     {"css": ".dlg-form button.lt-copy>span:not(.on){display:none !important}"}),
    ("late", "место образца текста без строк снято", {"css": ".dp-late .lt-msg.off{display:none !important}"}),
    ("late", "значок «врач не пришёл» без места до наведения",
     {"css": ".gh-doc .dc-late-ask{display:none !important}.gh-doc:hover .dc-late-ask{display:inline-flex !important}"}),
    ("late", "окно опоздания без перехода", {"css": "dialog.dp-late{transition:none !important}"}),
    ("noutati", "окно «Ce e nou» без перехода", {"css": "dialog.dp-nou{transition:none !important}"}),
    ("noutati", "история версий растёт с ответом", {"css": ".dp-nou-two{height:auto !important}"}),
]


def run_tree(cdp: CDP, bot: pathlib.Path | None, label: str, names, polls: int, styles=(), js: str = "") -> tuple[int, list[str]]:
    """js — скрипт, который ломает КЛИЕНТ на каждой новой странице этого прогона (пара
    без копии дерева); снимается по выходе — сессия CDP одна на все прогоны."""
    answer = "answer" in names
    # без лицензии со ссылкой чип копирует сразу, и «сервер ссылок не отвечает» не наступает
    linked = answer or "wa" in names
    env = {**(dict(KEY_ENV) if linked else {}), **({"DENTART_SHELL_TOKEN": SHELL_TOKEN} if "notices-row" in names else {}),
           **(BELL_UPD if "bell" in names else {})}
    s1 = Server(keep_dir=True, **({"bot": bot} if bot else {}), **({"env": env} if env else {}))
    if linked:
        seed_link(s1)
    hook = None
    try:
        if js:
            hook = cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=js)["identifier"]
        with s1:
            c = Client(s1.url).login()
            seed(c, s1.clinic, 6 if styles else 3)
            run = Run(cdp, s1.url, label, c, datetime.now(TZ).date().isoformat())
            run.data_dir = s1.dir
            run.clinic = s1.clinic
            run.bot = bot
            if "plan" in names or "picker" in names:
                run.pid, run.listed = seed_plan(c)
            if "tarife" in names or "picker" in names:
                seed_tarife(c)
            if "patient" in names:
                seed_pick(c)
            if any(family(n) == "wl" for n in names):
                run.wl_seed()
            if "tarife" in names or "picker" in names or "pimport" in names:
                run.price_dir = pathlib.Path(tempfile.mkdtemp(prefix="dp_motion_csv_"))
            cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=OPEN_AGENDA)
            cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=INSTR)
            if styles:
                for style in styles:
                    r = c.post_json("/api/settings/theme", {"style": style, "primary": "#0E9F8A", "custom": "", "menu": "soft"})
                    if r.msg != "ok_theme":
                        raise SystemExit(f"стиль {style} не сохранился: {r.msg}")
                    run.label = f"{label} · {style}"
                    run.style = style
                    # названные ключом --only сценарии — в каждом стиле; без него — набор стилей
                    for name in (names if len(names) < len(SCENARIOS) else STYLE_SCENARIOS):
                        run.scenario(name, polls)
            else:
                for name in names:
                    run.scenario(name, polls)
            errs = cdp.errors()
            run.ok(not errs, f"ошибок консоли нет ({errs[:3]})")
            return run.n, run.bad
    finally:
        if hook:
            cdp.cmd("Page.removeScriptToEvaluateOnNewDocument", identifier=hook)
        s1.drop()


# ---------- уход окна визита после «Finalizat»: передача окну записи и крестик ----------
# Окно визита живёт после «Finalizat», и уходящее окно обязано гаснуть с тем, что было на его
# последнем открытом кадре, а не со снимком щелчка по плитке. Сценарий `nextvisit` этого не видел:
# он меряет только `dialog[open]` и раскладкой (`offsetTop/Height`), а прыжок — у ЗАКРЫТОГО окна,
# которое ещё стоит на экране, и сворачивание в плитку идёт transform-ом. Здесь выборка — все
# `dialog` с прямоугольником, место — по `getBoundingClientRect`.

LEAVE_OWN = ("Plecatescu Fereastra", "069775701")
CROSS_OWN = ("Crucescu Inchidere", "069775801")
# сдвиг центра уходящего окна, который ещё «на месте»: свой уход окна — translateY(8px) scale(.985)
LEAVE_DRIFT = 20

LEAVE_SAMPLE = ("() => { const all = Array.from(document.querySelectorAll('dialog')).filter((d) => d.getClientRects().length);"
                " const v = all.find((d) => !d.classList.contains('dp-adddlg'));"
                " const a = all.find((d) => d.classList.contains('dp-adddlg'));"
                " if (!v) return ['gone', !!(a && a.open)];"
                " const r = v.getBoundingClientRect();"
                " return ['v', v.open, v.offsetHeight, Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2),"
                " !!v.querySelector('.dp-card-nx'),"
                " Array.from(v.querySelectorAll('button')).some((b) => b.textContent.trim() === 'Finalizat'),"
                " v.hasAttribute('data-grow'), !!(a && a.open)]; }")
LEAVE_FIN = "Array.from(document.querySelectorAll('dialog[open] button')).find((b) => b.textContent.trim() === 'Finalizat')"
LEAVE_WEEK = ("Array.from(document.querySelectorAll('dialog[open] .dp-card-wk:not(:disabled)'))"
              ".find((b) => b.textContent.includes('2 săptămâni'))")


def _leave_open(run, own: tuple[str, str], what: str) -> None:
    """Своя запись, окно визита щелчком по плитке, «Finalizat» в окне — до четырёх кнопок недель."""
    aid = run.own_appt(own, what)
    run.tap(TILE.format(id=aid), 0.9)
    if not run.js(f"!!({LEAVE_FIN})"):
        raise SystemExit(f"стенд: в окне своей записи нет кнопки «Finalizat» — сценарий {what} не прогнан")
    run.tap(LEAVE_FIN, 2.2)
    for _ in range(30):
        if run.js(f"!!({LEAVE_WEEK})"):
            return
        time.sleep(0.1)
    raise SystemExit(f"стенд: после «Finalizat» нет кнопок недель — сценарий {what} не прогнан")


LEAVE_NOW = LEAVE_SAMPLE.replace("() => {", "(() => {", 1) + ")()"


def _leave_frames(before: list | None, samples: list) -> tuple[list, list]:
    """Последний открытый кадр окна визита и кадры его ухода (закрыто, но ещё на экране). Опора —
    последний открытый кадр выборки, а без него — кадр до щелчка: крестик закрывает окно тем же
    щелчком, и выборка открытого окна не застаёт."""
    vis = [s for s in samples if s and s[0] == "v"]
    opened = [s for s in vis if s[1]]
    last = opened[-1:] or ([before] if before and before[0] == "v" else [])
    after = vis[vis.index(opened[-1]) + 1:] if opened else vis
    return last, [s for s in after if not s[1]]


def _nextvisit_leave(self) -> None:
    """«2 săptămâni» после «Finalizat»: уходящее окно визита до конца с блоком, без «Finalizat», той же
    высоты, и гаснет на месте — в плитку не сворачивается, окно записи открыто."""
    _leave_open(self, LEAVE_OWN, "nextvisit-leave")
    before = self.js(LEAVE_NOW)
    d = self.tap(LEAVE_WEEK, 1.4, LEAVE_SAMPLE, scroll=False)
    last, going = _leave_frames(before, d["samples"])
    booked = any(s and s[0] == "v" and s[8] or s and s[0] == "gone" and s[1] for s in d["samples"])
    self.ok(bool(last) and bool(going) and booked,
            f"уход окна визита: «2 săptămâni» — окно визита гасло {len(going)} кадров, окно записи открылось ({booked})")
    h = last[0][2] if last else 0
    self.ok(bool(going) and all(s[2] == h and s[5] and not s[6] for s in going),
            "уход окна визита: до конца с блоком, без «Finalizat», той же высоты"
            f" ({h} → {sorted({s[2] for s in going})[:4]}; без блока {sum(1 for s in going if not s[5])},"
            f" с «Finalizat» {sum(1 for s in going if s[6])})")
    cx, cy = (last[0][3], last[0][4]) if last else (0, 0)
    far = max((max(abs(s[3] - cx), abs(s[4] - cy)) for s in going), default=0)
    self.ok(bool(going) and far <= LEAVE_DRIFT and not any(s[7] for s in going),
            f"уход окна визита: передача окну записи — гаснет на месте, не сворачивается в плитку"
            f" (центр ушёл на {far} px, предел {LEAVE_DRIFT}; сворачивание {any(s[7] for s in going)})")
    self.esc()
    time.sleep(0.6)


def _nextvisit_cross(self) -> None:
    """«Finalizat», потом крестик: уходящее окно визита до конца с блоком, без «Finalizat», той же высоты
    (сворачивание в плитку при крестике законно — место не меряется)."""
    _leave_open(self, CROSS_OWN, "nextvisit-cross")
    before = self.js(LEAVE_NOW)
    d = self.tap("document.querySelector('dialog[open] .dlg-head button')", 1.0, LEAVE_SAMPLE, scroll=False)
    last, going = _leave_frames(before, d["samples"])
    h = last[0][2] if last else 0
    self.ok(bool(going) and all(s[2] == h and s[5] and not s[6] for s in going),
            f"уход окна визита: крестик после «Finalizat» — с блоком, без «Finalizat», той же высоты"
            f" (кадров ухода {len(going)}; {h} → {sorted({s[2] for s in going})[:4]})")
    time.sleep(0.4)


Run.nextvisit_leave = _nextvisit_leave
Run.nextvisit_cross = _nextvisit_cross
SCENARIOS = SCENARIOS + ("nextvisit-leave", "nextvisit-cross")


def _bundle_swap(pattern: str, repl) -> tuple[str, str, str]:
    """Пара на собранном клиенте: имена в бандле — от сборки, поэтому «было» ищется выражением по
    нынешнему бандлу. Не нашлось — пара скажет «стенд устарел» сама (`broken_tree`)."""
    import re
    path = "app/static/js/bundle.js"
    try:
        text = (BOT / path).read_text(encoding="utf-8")
    except OSError:
        return (path, "\0нет бандла", "")
    m = list(re.finditer(pattern, text))
    if len(m) != 1:
        return (path, f"\0в бандле {len(m)} мест «{pattern}»", "")
    return (path, m[0].group(0), repl(m[0]))


# окно визита уходит снимком щелчка (как до починки): «последний открытый кадр» заменён снимком
_SNAP = _bundle_swap(r"[\w$]+\(([\w$]+)\.shown\?\.id\?\?null,([\w$]+),[\w$]+\.leaving\)\?\?[\w$]+\.shown\?\.at\?\?null",
                     lambda m: f"{m.group(2)}??{m.group(1)}.shown?.at??null")
# окно, передающее дело окну записи, снова сворачивается в источник
_STAY = _bundle_swap(r"([\w$]+)\?\.current\?null:([\w$]+)\.current", lambda m: f"{m.group(2)}.current")
PAIRS += [
    ("nextvisit-leave", "окно визита уходит снимком щелчка по плитке", {"patch": _SNAP}),
    ("nextvisit-cross", "окно визита уходит снимком щелчка по плитке", {"patch": _SNAP}),
    ("nextvisit-leave", "передача окну записи сворачивает окно визита в плитку", {"patch": _STAY}),
]


# Подмена `Date` в каждой странице: тот же сдвиг, что у сервера и у стенда (`clock_at`).
CLOCK_JS = ("(() => { const D = Date, off = %d;"
            " function F(...a) { if (!new.target) return new D(D.now() + off).toString();"
            " return a.length ? new D(...a) : new D(D.now() + off); }"
            " F.prototype = D.prototype; F.now = () => D.now() + off; F.parse = D.parse; F.UTC = D.UTC;"
            " Object.setPrototypeOf(F, D); window.Date = F; })()")


def clock_at(hhmm: str) -> datetime:
    """Назначенный час СЕГОДНЯ в поясе клиники: «ЧЧ:ММ» — или отказ словами."""
    try:
        hh, mm = (int(x) for x in hhmm.split(":"))
        return datetime.now(TZ).replace(hour=hh, minute=mm, second=0, microsecond=0)
    except ValueError:
        raise SystemExit(f"--clock: нужен час вида 22:30, а не {hhmm!r}") from None


def main(argv: list[str]) -> int:
    """Разбор ключей; `--clock` — одни часы у серверов, стенда и Edge, иначе проверка увидит не тот час."""
    global datetime
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", action="store_true")
    ap.add_argument("--styles", default="")
    ap.add_argument("--polls", type=int, default=3)
    ap.add_argument("--only", default="")
    # порт отладки Edge: названный — только он (занят — отказ словами), без ключа — любой свободный
    ap.add_argument("--debug-port", type=int, default=None, metavar="N")
    ap.add_argument("--clock", default="", metavar="HH:MM",
                    help="поддельный час сегодня у серверов, стенда и Edge; часы идут от него")
    ap.add_argument("--ready", action="store_true")
    a = ap.parse_args(argv)
    # порт 0 система принимает как «любой», и Edge поднимался без отладки: стенд падал «Edge не поднял страницу»
    if a.debug_port is not None and not 1024 <= a.debug_port <= 65535:
        raise SystemExit(f"--debug-port: нужен порт 1024–65535, а не {a.debug_port}")
    if a.ready:
        if a.clock:
            clock_at(a.clock)
        why = refusal(a)
        if why:
            raise SystemExit(why)
        print("условия стенда сошлись: ключи, засев" + (", пары" if a.pair else ""))
        return 0
    if not a.clock:
        return run_all(a, "")
    real = datetime
    with harness.Clock(clock_at(a.clock)) as clock:
        class ClockDT(real):
            @classmethod
            def now(cls, tz=None):
                return clock.now(tz) if tz is not None else clock.now(TZ).replace(tzinfo=None)

        datetime = ClockDT
        try:
            shift = clock.now(TZ) - real.now(TZ)
            print(f"  часы: {clock.now(TZ):%d.%m %H:%M} (сдвиг {shift.total_seconds() / 3600:+.2f} ч)", flush=True)
            return run_all(a, CLOCK_JS % int(shift.total_seconds() * 1000))
        finally:
            datetime = real


def stale_pairs(names: list[str]) -> list[str]:
    """Пары сценариев `names`, которым нечего ломать (`broken_tree` отказал бы посреди прогона)."""
    try:
        css = (BOT / "app" / "static" / "css" / "panel.css").read_text(encoding="utf-8")
    except OSError:
        css = ""
    out = []
    for name, what, how in PAIRS:
        swap, patch = how.get("swap"), how.get("patch")
        if name not in names:
            continue
        if swap and swap[0] not in css:
            out.append(f"{name} · {what}: в panel.css нет {swap[0]!r}")
        if patch:
            try:
                text = (BOT / patch[0]).read_text(encoding="utf-8")
            except OSError:
                text = ""
            if patch[1] not in text:
                said = patch[1][1:] if patch[1].startswith("\0") else f"нет {patch[1]!r}"
                out.append(f"{name} · {what}: в {patch[0]} {said}")
    return out


def refusal(a: argparse.Namespace) -> str | None:
    """Отказ, известный до Edge: засев, незнакомый сценарий `--only`, пара без поломки; None — запускать."""
    broken = check_seeds()
    if broken:
        return ("стенд не запущен — правило засева нарушено:\n  " + "\n  ".join(broken)
                + "\n  (как завести свой засев — «Новый сценарий за 10 минут» в начале файла)")
    only = [n for n in a.only.split(",") if n]
    unknown = [n for n in only if n not in SCENARIOS]
    if unknown:
        # незнакомое имя отсеялось бы молча, и прогон без сценария вышел бы зелёным
        return f"--only: сценариев {', '.join(unknown)} нет; есть: {', '.join(SCENARIOS)}"
    stale = stale_pairs([n for n in SCENARIOS if not only or n in only]) if a.pair else []
    if stale:
        return "стенд не запущен — паре нечего ломать, стенд устарел вместе с кодом:\n  " + "\n  ".join(stale)
    return None


def run_all(a: argparse.Namespace, clock_js: str) -> int:
    why = refusal(a)
    if why:
        raise SystemExit(why)
    names = [n for n in SCENARIOS if not a.only or n in a.only.split(",")]
    styles = [s for s in a.styles.split(",") if s]
    # профиль свой у процесса: два запуска с одним профилем делят один Edge, как и с одним портом
    profile = os.path.join(os.environ.get("TEMP", tempfile.gettempdir()), f"dp-edge-motion-check-{os.getpid()}")
    shutil.rmtree(profile, ignore_errors=True)
    proc, ws = start_edge(profile, port=a.debug_port, strict=a.debug_port is not None)
    print(f"  порт отладки Edge: {ws.split('://', 1)[1].split('/', 1)[0].rsplit(':', 1)[1]}", flush=True)
    blind: list[str] = []
    ran = 0
    try:
        cdp = CDP(ws)
        for dom in ("Page", "Runtime", "Network"):
            cdp.cmd(f"{dom}.enable")
        if clock_js:
            cdp.cmd("Page.addScriptToEvaluateOnNewDocument", source=clock_js)
        cdp.cmd("Network.setCacheDisabled", cacheDisabled=True)
        total, bad = run_tree(cdp, None, "дерево", names, a.polls, styles)
        print(f"\n{'OK ' if not bad else 'RED'} дерево: {total - len(bad)}/{total}" + ("" if not bad else " — " + "; ".join(bad[:6])))
        if a.pair:
            for name, what, how in PAIRS:
                if a.only and name not in a.only.split(","):
                    continue
                ran += 1
                how = dict(how)
                js = how.pop("js", "")
                copy = broken_tree(**how) if how else None
                try:
                    _n, red = run_tree(cdp, copy, f"пара · {what}", [name], min(a.polls, 2), js=js)
                finally:
                    if copy:
                        shutil.rmtree(copy.parent, ignore_errors=True)
                seen = bool(red)
                print(f"пара {name}: {what} — {'видна (красное: ' + red[0][:90] + ')' if seen else 'НЕ ВИДНА — стенд слеп'}\n")
                if not seen:
                    blind.append(f"{name}: {what}")
    finally:
        proc.kill()
        shutil.rmtree(profile, ignore_errors=True)
    okay = not bad and not blind
    tail = f"движение: {total - len(bad)}/{total} утверждений" + (f", стилей {len(styles)}" if styles else "")
    if a.pair:
        tail += f", пар {ran - len(blind)}/{ran} краснеют"
    print(("OK  " if okay else "RED ") + tail + ("" if okay else " — " + "; ".join((bad + ["слепая пара " + b for b in blind])[:4])))
    return 0 if okay else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
