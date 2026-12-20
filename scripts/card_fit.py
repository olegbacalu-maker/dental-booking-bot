# -*- coding: utf-8 -*-
"""Стенд в Edge: карточка визита влезает в свой блок в обоих видах; `--pair` — копии с поломкой обязаны краснеть."""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import time
from datetime import date, timedelta

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

from harness import BOT, Client, Server, clinic_today  # noqa: E402
from odo_shots import CDP, Page, login_cookie, start_edge  # noqa: E402

# Пол блока — из исходника канвы: записанное здесь число разошлось бы с ней молча.
FLOOR_MIN = int(re.search(r"^FLOOR_MIN\s*=\s*(\d+)", (BOT / "app/modules/schedule/canvas.py")
                          .read_text(encoding="utf-8"), re.M).group(1))
# Блок ниже своих минут на зазор между соседними записями.
BLOCK_GAP = 2

# Свой порт отладки (9337–9346 и 9352/9353 — у соседних стендов): запуск на занятом
# МОЛЧА подключается к чужому браузеру.
PORT = 9347
SIZE = (1366, 768)
VIEWS = ("name", "time")

# Длительности услуг стенда: короткая, средняя, длинная. 60 — у остальных.
DUR = {"consult": 30, "hygiene": 45, "long": 120}
# 15 минут — своя услуга: у фикстуры такой длины нет
SHORT = {"id": "xray", "ro": "Radiografie dentară", "ru": "Рентген", "duration": 15}
# 90 минут — день врача: пять строк колонки на полу часа, и восемь
# рисков в них не влезают
LONG90 = {"id": "impl90", "ro": "Implant dentar", "ru": "Имплант", "duration": 90}
# (врач, час, услуга, имя, статус): у 60-минутных — каждое слово статуса,
# которое печатается на блоке, и одно длинное имя.
ROWS = [
    ("d2", "08:00", "consult", "Proba Treizeci", ""),
    ("d2", "09:00", "pain", "Proba Asteapta", "waiting"),
    ("d2", "10:00", "hygiene", "Proba Patruzeci", "arrived"),
    ("d3", "08:00", "pain", "Proba Simplu", ""),
    ("d3", "09:00", "pain", "Proba Finalizata", "done"),
    ("d3", "10:00", "consult", "Proba Nu Venit", "noshow"),
    ("d4", "08:00", "long", "Proba Lung Popescu-Vasilescu", ""),
    ("d4", "10:00", "pain", "Proba In Cabinet", "arrived"),
    ("d3", "11:00", "xray", "Proba Scurt", "waiting"),
    ("d2", "12:00", "impl90", "Proba Riscuri", ""),
]
# День врача: d2 — первые три строки ROWS и 90-минутный визит с рисками
DOC = "d2"
RISKY = "Proba Riscuri"
# Дорожки: врачу с визитами на 60, 30 и 15 минут заводятся два кабинета —
# его записи встают в первую дорожку (кабинет по умолчанию)
LANES_DOC = "d3"
LANE_ROOMS = [{"name": "Cabinet 1"}, {"name": "Cabinet 2"}]
# Полоса Control: контроль поверх первого визита врача дорожек
CONTROL = "~control"
CONTROL_ROW = ("08:00", "xray", "Proba Control")
CONTROL_MIN_PX, CONTROL_EDGE_PX, ROOM_TAG_W = 34, 16, 128  # controlLanes.ts и move.ts
# День врача с одним кабинетом: завершённый визит и новый поверх него делят основную дорожку пополам; контроль
# в их часе делит колонку 52/48 — пара ещё уже (полоса фактов); четверть часа — ступень tiny
DOC_ROOM = [{"name": "Cabinet 1"}]
PAIR_ROWS = [(DOC, "10:45", "pain", "Proba Gata", "done"), (DOC, "11:15", "consult", "Proba Peste", ""),
             (DOC, "14:30", "xray", "Proba Sfert", "")]
DOC_CONTROL = ("11:00", "xray", "Proba Control Doi")
# Узкие карточки обычной колонки: завершённый и сидящий в кресле в одном часе
NARROW_DOC = "d4"
NARROW_ROWS = [("12:00", "Proba Gata Ingusta", ("arrived", "done")), ("12:15", "Proba Ingusta", ("arrived",))]
# Полчаса рядом в дорожке кабинета, контроль в их часе делит колонку: срочный ждёт в плитке уже порога значков —
# листа бланков нет, знак срочности накрыть нечем
URGENT_ROWS = [("16:00", "Proba Gata Urgenta", ("arrived", "done")), ("16:10", "Proba Urgenta", ())]
URGENT_CONTROL = ("16:00", "xray", "Proba Control Trei")

# Обрезанный текст: за краем блока, внутри своей строки (у строчных высоты нет — только край) и наезд:
# сетка ужимает строку, элемент вылезает в соседнюю, а края целы — поэтому строки сверяются попарно.
MEASURE = r"""(() => {
  const out = [];
  for (const a of document.querySelectorAll('.gappt:not(.gnote)')) {
    const r = a.getBoundingClientRect();
    const mode = ['bare', 'tiny', 'duo', 'slim'].find((c) => a.classList.contains(c)) || 'full';
    const shown = (q) => { const e = a.querySelector(q); return !!e && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0; };
    const nb = a.querySelector('b');
    const cut = [], rows = [];
    for (const k of a.querySelectorAll('b, small, .gtm, .stat')) {
      const s = getComputedStyle(k);
      if (s.display === 'none' || !k.getClientRects().length || !(k.textContent || '').trim()) continue;
      const q = k.getBoundingClientRect();
      const nm = k.className || k.tagName.toLowerCase();
      if (s.display !== 'inline' && k.scrollHeight > k.clientHeight + 1) cut.push(nm + ': внутри строки');
      else if (q.bottom > r.bottom + 0.5 || q.top < r.top - 0.5) cut.push(nm + ': за краем блока');
      if (!k.classList.contains('stat')) rows.push([nm, q]);
    }
    for (let i = 0; i < rows.length; i++) {
      for (let j = i + 1; j < rows.length; j++) {
        const [n1, p] = rows[i], [n2, q] = rows[j];
        const w = Math.min(p.right, q.right) - Math.max(p.left, q.left);
        const h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
        /* (08.10) только СОСЕДНИЕ СТРОКИ: у сжатой строки в одну линию
           многоточие контейнера дорисовывается к последнему видимому боксу, и
           его прямоугольник накрывает спрятанный за ним следующий — это не
           наезд, а усечение. Наезд — разные строки с общей высотой. */
        if (w > 1 && h > 1 && Math.abs(p.top - q.top) > 2) cut.push(n1 + ' наезжает на ' + n2);
      }
    }
    const gtm = a.querySelector('.gtm'), b = a.querySelector('b');
    const gtmShown = !!gtm && getComputedStyle(gtm).display !== 'none';
    out.push({
      title: a.getAttribute('title') || '', mode, h: Math.round(r.height * 10) / 10, cut, ctl: a.classList.contains('gctl'),
      odo: shown('.apact'), icon: shown('.stt'), word: shown('.gl1 .stat'),
      nameW: nb && shown('b') ? Math.round(nb.getBoundingClientRect().width) : 0,
      startsWithTime: gtmShown && !!b && gtm.getBoundingClientRect().left <= b.getBoundingClientRect().left,
    });
  }
  const gb = document.querySelector('.gridbody');
  return JSON.stringify({ card: document.documentElement.dataset.card || '',
    cell: gb ? getComputedStyle(gb).getPropertyValue('--cell').trim() : '', blocks: out });
})()"""


# Факты (утверждение 10) мерятся сами: поток абсолютен, полоса в строке, оба с overflow:hidden — блок не растят.
# Спрятанное в «+N» (`vf-cut`, display:none) не мерится, а считается. Имя — видимая ширина узла имени.
FACTS = r"""(() => {
  const vis = (e) => !!e && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0;
  const out = [];
  for (const a of document.querySelectorAll('.gappt:not(.gnote)')) {
    const r = a.getBoundingClientRect();
    const mode = ['bare', 'micro', 'tiny', 'duo', 'slim'].find((c) => a.classList.contains(c)) || 'full';
    const b = a.querySelector(':scope > b');
    const nm = (b && b.querySelector(':scope > .vf-nm')) || b;
    let nameW = 0;
    if (vis(b) && vis(nm)) {
      const p = nm.getBoundingClientRect(), q = b.getBoundingClientRect();
      nameW = Math.max(0, Math.round(Math.min(p.right, q.right, r.right) - Math.max(p.left, q.left, r.left)));
    }
    const cut = [], lists = [];
    let more = 0, ell = 0;
    const vf = a.querySelector(':scope > .vf');
    const flow = vis(vf);
    if (flow) {
      const vr = vf.getBoundingClientRect();
      if (vr.bottom > r.bottom + 0.5 || vr.top < r.top - 0.5 || vr.right > r.right + 0.5) cut.push('поток за краем блока');
      if (vis(b) && b.getBoundingClientRect().right > vr.left + 0.5) cut.push('имя заходит под поток');
      for (const col of vf.querySelectorAll(':scope > .vf-col')) lists.push(['поток', col]);
    }
    const strips = Array.from(a.querySelectorAll('.vf-sl')).filter(vis);
    for (const sl of strips) lists.push([sl.parentElement.tagName === 'B' ? 'полоса имени' : 'полоса услуги', sl]);
    for (const [ln, col] of lists) {
      const cr = col.getBoundingClientRect();
      if (cr.right > r.right + 0.5 || cr.bottom > r.bottom + 0.5) cut.push(ln + ': за краем блока');
      if (col.scrollHeight > col.clientHeight + 0.5) cut.push(ln + ': переполнен по высоте');
      if (col.scrollWidth > col.clientWidth + 0.5) cut.push(ln + ': переполнен по ширине');
      const m = col.querySelector(':scope > .vf-more');
      const on = vis(m);
      const mr = on ? m.getBoundingClientRect() : null;
      let hid = 0;
      for (const k of col.children) {
        if (k === m) continue;
        if (getComputedStyle(k).display === 'none') { hid += k.classList.contains('vf-cut') ? 1 : 0; continue; }
        const q = k.getBoundingClientRect();
        const t = (k.textContent || '').trim().slice(0, 28);
        if (q.bottom > Math.min(cr.bottom, r.bottom) + 0.5 || q.top < Math.max(cr.top, r.top) - 0.5
            || q.right > cr.right + 1 || q.left < cr.left - 1)
          cut.push(ln + ': строка «' + t + '» срезана краем');
        if (mr && q.bottom > mr.top + 1 && q.top < mr.bottom - 1 && q.right > mr.left + 0.5 && q.left < mr.right - 0.5)
          cut.push(ln + ': «+N» наезжает на «' + t + '»');
        const e = k.querySelector('.vf-proc') || k;
        if (e.scrollWidth > e.clientWidth + 1) ell += 1;
      }
      if (on) {
        more += 1;
        if ((m.textContent || '') !== '+' + hid) cut.push(ln + ': «' + m.textContent + '» при спрятанных ' + hid);
        if (mr.right > cr.right + 1 || mr.bottom > cr.bottom + 0.5) cut.push(ln + ': «+N» срезан краем');
      } else if (hid) cut.push(ln + ': спрятано ' + hid + ', а «+N» нет');
    }
    /* лист бланков (утверждение 19): значок виден, внутри блока, своим цветом — общее правило значков имени
       красит svg серым; в строке — не срезан ею и имени оставил порог, в углу (абсолютный) — не на зубе и не на значке */
    const pn = b && b.querySelector(':scope > .vf-pen');
    let pen = null;
    if (pn) {
      const pr = pn.getBoundingClientRect(), ico = pn.querySelector('svg');
      const ir = vis(ico) ? ico.getBoundingClientRect() : null;
      const br = b.getBoundingClientRect();
      const on = (e) => vis(e) && (() => { const z = e.getBoundingClientRect();
        return Math.min(pr.right, z.right) - Math.max(pr.left, z.left) > 0.5 && Math.min(pr.bottom, z.bottom) - Math.max(pr.top, z.top) > 0.5 })();
      pen = { shown: vis(pn) && !!ir && ir.width > 1 && ir.height > 1,
        inside: pr.left >= r.left - 0.5 && pr.right <= r.right + 0.5 && pr.top >= r.top - 0.5 && pr.bottom <= r.bottom + 0.5,
        clip: pr.right > br.right + 0.5 || pr.left < br.left - 0.5, h: Math.round(ir ? ir.height : 0),
        ink: !!ico && getComputedStyle(ico).color === getComputedStyle(pn).color,
        corner: getComputedStyle(pn).position === 'absolute',
        size: ir ? [ir.width, ir.height].map((v) => Math.round(v * 10) / 10) : null,
        frame: getComputedStyle(pn).boxShadow !== 'none' || parseFloat(getComputedStyle(pn).borderTopWidth) > 0,
        lines: !!ico && vis(ico.querySelector('path')),
        grow: b.getBoundingClientRect().height > parseFloat(getComputedStyle(b).lineHeight) + 0.6,
        sliced: !!ir && getComputedStyle(pn).position !== 'absolute' && getComputedStyle(b).overflowY !== 'visible'
          && (ir.top < br.top - 0.3 || ir.bottom > br.bottom + 0.3),
        gap: !ico ? null : (() => { const t = a.querySelector(':scope > .apact'); if (!t || !vis(t)) return null;
          /* рисунок, а не клетка значка: у обоих поля в 2–3 px */
          const box = (s) => { const q = Array.from(s.querySelectorAll('path')).filter(vis).map((x) => x.getBoundingClientRect());
            const k = s.getBoundingClientRect().width / 24 * parseFloat(getComputedStyle(s).strokeWidth) / 2;
            return [Math.min(...q.map((x) => x.left)) - k, Math.min(...q.map((x) => x.top)) - k, Math.max(...q.map((x) => x.right)) + k, Math.max(...q.map((x) => x.bottom)) + k]; };
          const p1 = box(ico), p2 = box(t.querySelector('svg'));
          return Math.round(10 * Math.max(Math.max(p1[0], p2[0]) - Math.min(p1[2], p2[2]), Math.max(p1[1], p2[1]) - Math.min(p1[3], p2[3]))) / 10; })(),
        nameCut: nm !== b && nm.scrollWidth > nm.clientWidth + 1,
        onTooth: on(a.querySelector(':scope > .apact')), onStt: on(a.querySelector(':scope > .stt')) };
    }
    const ctl = a.classList.contains('gctl');
    out.push({ title: a.getAttribute('title') || '', mode, has: a.classList.contains('has-vf'), flow,
      strip: strips.length > 0, ctl, thin: a.classList.contains('thin'), noIc: a.classList.contains('no-ic'),
      tooth: vis(a.querySelector(':scope > .apact')), penShown: !!pen && pen.shown,
      w: Math.round(r.width), nameW, cut, more, ell, tag: !!(b && b.querySelector('.groom:not(.gctl-tag)')),
      pen, penTiny: !!pn && mode === 'tiny' && !ctl, penCtl: !!pn && ctl, penCorner: !!pen && pen.corner,
      lab: a.querySelectorAll('.vf-lab').length });
  }
  return JSON.stringify(out);
})()"""

# Утверждение 20: подсказку строки фактов достаёт мышь. Точка — середина строки: что браузер найдёт в ней, то и
# спросит о `title`; поток над блоком без своего захвата мыши отдал бы подсказку блока, и строку не прочесть.
TIP_KINDS = ("риск", "неявка", "поздняя отмена", "лаборатория", "+N")
TIPS = r"""(() => {
  const vis = (e) => !!e && getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0;
  const KINDS = [['риск', '.vf-chip:not(.vf-ns):not(.vf-lc):not(.vf-lab):not(.grey)'], ['неявка', '.vf-ns'],
                 ['поздняя отмена', '.vf-lc'], ['лаборатория', '.vf-lab'], ['+N', '.vf-more.on']];
  const out = [];
  for (const a of document.querySelectorAll('.gappt.has-vf')) {
    const lists = [];
    const vf = a.querySelector(':scope > .vf');
    if (vis(vf)) lists.push(['поток', vf]);
    for (const sl of a.querySelectorAll('.vf-sl')) if (vis(sl)) lists.push(['полоса', sl]);
    if (!lists.length) continue;
    a.scrollIntoView({ block: 'center' });
    const rows = [];
    for (const [where, list] of lists) {
      for (const [kind, sel] of KINDS) {
        for (const k of list.querySelectorAll(sel)) {
          if (!vis(k) || !k.title) continue;
          const q = k.getBoundingClientRect();
          const hit = document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2);
          const tip = hit && hit.closest('[title]');
          rows.push({ where, kind, text: (k.textContent || '').trim().slice(0, 28), ok: tip === k,
            got: !tip ? 'подсказки нет' : tip === a ? 'подсказка блока' : 'подсказка «' + tip.className + '»' });
        }
      }
    }
    out.push({ title: a.getAttribute('title') || '', rows });
  }
  return JSON.stringify(out);
})()"""


# Range отдаёт текст целиком, а многоточие стоит до правого отступа строки — хвост за ним не виден.
# Сверяется значок, а не кнопка: её поле задевает строку над ним, не закрывая букв.
LANES = r"""(() => {
  const cut = (p, q) => ({ left: Math.max(p.left, q.left), right: Math.min(p.right, q.right),
    top: Math.max(p.top, q.top), bottom: Math.min(p.bottom, q.bottom) });
  const area = (r) => r.right - r.left > 1 && r.bottom - r.top > 1;
  const out = [];
  for (const a of document.querySelectorAll('.gcol[data-lanes] .gappt:not(.gnote)')) {
    const r = a.getBoundingClientRect();
    const mode = ['bare', 'tiny', 'duo', 'slim'].find((c) => a.classList.contains(c)) || 'full';
    const t = a.querySelector('.apact');
    const ts = t ? getComputedStyle(t) : null;
    const ico = t && t.querySelector('svg');
    const ir = ico ? ico.getBoundingClientRect() : null;
    const odo = !!t && ts.display !== 'none' && ts.visibility !== 'hidden' && !!ir && ir.width > 1;
    const inside = odo && ir.left >= r.left - 0.5 && ir.right <= r.right + 0.5
      && ir.top >= r.top - 0.5 && ir.bottom <= r.bottom + 0.5;
    const over = [];
    if (odo) {
      for (const k of a.querySelectorAll('b, .gtm, small, .stat')) {
        const s = getComputedStyle(k);
        if (s.display === 'none' || !k.getClientRects().length || !(k.textContent || '').trim()) continue;
        const kb = k.getBoundingClientRect();
        const pad = s.textOverflow === 'ellipsis' && s.overflowX === 'hidden' ? parseFloat(s.paddingRight) : 0;
        const box = cut({ left: kb.left, right: kb.right - pad, top: kb.top, bottom: kb.bottom }, r);
        const rg = document.createRange();
        rg.selectNodeContents(k);
        for (const q of rg.getClientRects()) {
          if (area(cut(cut(q, box), ir))) { over.push(k.className || k.tagName.toLowerCase()); break; }
        }
      }
    }
    const col = a.closest('.gcol').getBoundingClientRect();
    const seen = (k) => { if (!k) return false; const s = getComputedStyle(k), b = k.getBoundingClientRect();
      return s.display !== 'none' && s.visibility !== 'hidden' && b.width > 1
        && b.left >= r.left - 0.5 && b.right <= r.right + 0.5 && b.top >= r.top - 0.5 && b.bottom <= r.bottom + 0.5; };
    const sn = a.querySelector('.gsn');
    out.push({ title: a.getAttribute('title') || '', mode, pid: !!t, odo, inside, over,
      ctl: a.classList.contains('gctl'), thin: a.classList.contains('thin'), noIc: a.classList.contains('no-ic'), left: r.left, right: r.right, top: r.top, bottom: r.bottom,
      cl: col.left, cr: col.right, tag: seen(a.querySelector('.gctl-tag')), time: seen(a.querySelector('.gl1 .gtm')),
      sn: seen(sn) && sn.scrollWidth <= sn.clientWidth + 0.5, room: seen(a.querySelector('b .groom')) });
  }
  return JSON.stringify(out);
})()"""


# Кнопка зуба «при наведении» (утверждения 21–24): снимок блока до наведения и при нём. Места — от самого блока: он
# под мышью поднимается целиком. Накрыть кнопка не вправе ничего из `ODO_CLEAR` клиента (dashFx).
ODO_MODES = ("hover", "off")
ODO = r"""((id) => {
  const a = document.querySelector('.gappt[data-appt="' + id + '"]');
  const r = a.getBoundingClientRect(), s = getComputedStyle(a);
  const vis = (e) => getComputedStyle(e).display !== 'none' && e.getClientRects().length > 0;
  const at = (e) => { const q = e.getBoundingClientRect(); return [q.left - r.left, q.top - r.top, q.width, q.height].map((v) => Math.round(v * 10) / 10).join(' '); };
  const spots = {};
  for (const [nm, q] of [['имя', ':scope > b'], ['услуга', ':scope > small'], ['интервал', '.gtm'], ['статус', '.gl1 .stat, .gl1 .chip'],
    ['ожидание', '.wait-min'], ['значок', '.stt'], ['бланки', '.vf-pen'], ['поток', ':scope > .vf'], ['факты', '.vf-col > *, .vf-sl > *']]) {
    const all = Array.from(a.querySelectorAll(q)).filter(vis).map(at);
    if (all.length) spots[nm] = all.join(' | ');
  }
  const step = a.className.split(' ').filter((c) => !['fresh', 'moved'].includes(c)).join(' ');
  /* место нажатия листа бланков: сколько по горизонтали и вертикали от его середины отвечает ссылкой; знак срочности —
     сколько от самого «!» до метки */
  const p = a.querySelector('.vf-pen'), u = a.querySelector('.chip.urg');
  let press = null, urg = null;
  if (p && vis(p)) {
    const q = p.getBoundingClientRect(), cx = q.left + q.width / 2, cy = q.top + q.height / 2;
    const mine = (x, y) => { const e = document.elementFromPoint(x, y); return !!e && e.closest('.vf-pen') === p; };
    press = [0, 0];
    for (let d = -20; d <= 20; d += 0.5) { if (mine(cx + d, cy)) press[0] += 0.5; if (mine(cx, cy + d)) press[1] += 0.5; }
    if (u && vis(u) && a.classList.contains('pen-corner')) {
      const z = u.getBoundingClientRect(), sign = Math.max(...Array.from(u.querySelectorAll('path')).map((x) => x.getBoundingClientRect().right));
      urg = Math.round(((z.top < q.bottom && z.bottom > q.top ? q.left : r.right) - sign) * 10) / 10;
    }
  }
  const t = a.querySelector(':scope > .apact');
  let tooth = null;
  if (t && vis(t)) {
    const q = t.getBoundingClientRect(), z = getComputedStyle(t);
    const on = Array.from(a.querySelectorAll('.vf-pen, .stat, .chip, .stt, .vf-chip, .vf-more, .vf-doc')).filter(vis).filter((e) => {
      const p = e.getBoundingClientRect();
      return Math.min(p.right, q.right) - Math.max(p.left, q.left) > 0.5 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 0.5; });
    const hit = document.elementFromPoint(q.left + q.width / 2, q.top + q.height / 2);
    const solid = !z.backgroundColor.startsWith('rgba') && !z.backgroundColor.includes('/');
    tooth = { op: Number(z.opacity), solid, over: on.map((e) => e.className.baseVal || e.className),
      hit: hit && hit.closest('.apact') === t ? 'зуб' : hit && hit.closest('.gappt') === a ? 'блок' : 'мимо',
      inside: q.left >= r.left - 0.5 && q.right <= r.right + 0.5 && q.top >= r.top - 0.5 && q.bottom <= r.bottom + 0.5 };
  }
  return JSON.stringify({ title: a.getAttribute('title') || '', step, h: Math.round(r.height * 10) / 10, w: Math.round(r.width * 10) / 10,
    font: s.fontSize, spots, tooth, press, urg });
})"""


def prepare(dir_: pathlib.Path) -> None:
    """Профиль стенда: длительности услуг; пин наборов `ui` снят — мерится вид клиники по умолчанию."""
    p = dir_ / "clinic.json"
    cfg = json.loads(p.read_text(encoding="utf-8"))
    for s in cfg.get("services", []):
        if s.get("id") in DUR:
            s["duration"] = DUR[s["id"]]
    cfg["services"].append(SHORT)
    cfg["services"].append(LONG90)
    cfg.pop("ui", None)
    cfg.pop("_ui_comment", None)
    p.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")


def seed(c: Client, day: str) -> None:
    for i, (dk, at, svc, name, _) in enumerate(ROWS):
        c.post_json("/api/schedule/appointments", {"date": day, "time": at, "doctor": dk,
                                                  "service": svc, "name": name,
                                                  "phone": f"069{i:06d}"})
    canvas = json.loads(c.get(f"/api/schedule/canvas?date={day}").body)["data"]
    ids = {b["name"]: b["id"] for col in canvas["columns"] for b in col["blocks"]
           if b["kind"] == "appt"}
    missing = [r[3] for r in ROWS if r[3] not in ids]
    if missing:
        raise SystemExit(f"засев не удался, нет блоков: {missing}")
    for _, _, _, name, status in ROWS:
        if status:
            c.post_json(f"/api/schedule/appointments/{ids[name]}/status", {"to": status})
    seed_facts(c, day, canvas)


def seed_facts(c: Client, day: str, canvas: dict) -> None:
    """Факты 90-минутного визита: восемь рисков, четыре процедуры, три прошлых визита, следующий, две неявки, поздняя отмена, два заказа."""
    pid = next(b["pid"] for col in canvas["columns"] for b in col["blocks"]
               if b["kind"] == "appt" and b["name"] == RISKY)
    for kind, text in (("allergy", "Alergie: penicilină"), ("medication", "Anticoagulant: Xarelto"),
                       ("warning", "Sarcină, trimestrul II")):
        c.post_json(f"/api/patients/{pid}/alerts", {"kind": kind, "text": text})
    c.post_json(f"/api/patients/{pid}/anamneza",
                {"flags": ["diabet", "astm", "epilepsie", "tiroida"], "alergii": "latex"})
    for tooth, proc in (("46", "Implant Osstem"), ("45", "Obturație compozit"),
                        ("11", "Coroană ceramică"), ("36", "Tratament endodontic")):
        c.post_json(f"/api/patients/{pid}/plan", {"tooth": tooth, "procedure": proc,
                                                 "doctor": "", "price": "900", "due_date": ""})
    # прошлые визиты и следующий — тем же телефоном, то есть тем же пациентом; недели целые — врач работает
    phone = f"069{[r[3] for r in ROWS].index(RISKY):06d}"
    for days, svc in ((-40, "pain"), (-70, "consult"), (-98, "hygiene"), (7, LONG90["id"]),
                      (-14, "consult"), (-126, "consult"), (-21, "consult")):
        at = (date.fromisoformat(day) + timedelta(days=days)).isoformat()
        c.post_json("/api/schedule/appointments", {"date": at, "time": "09:00", "doctor": DOC,
                                                  "service": svc, "name": RISKY, "phone": phone})
    # отмена пациентом задним числом — позже начала визита, то есть поздняя
    for days, to in ((-14, {"to": "noshow"}), (-126, {"to": "noshow"}), (-21, {"to": "cancelled", "by": "pacient"})):
        at = (date.fromisoformat(day) + timedelta(days=days)).isoformat()
        aid = next(r["id"] for r in json.loads(c.get(f"/api/schedule/day?date={at}").body)["data"]["list"]
                   if r["name"] == RISKY)
        r = c.post_json(f"/api/schedule/appointments/{aid}/status", to)
        if r.status != 200 or r.msg:
            raise SystemExit(f"исход {to} на {at} не лёг: {r.status} {r.msg!r}")
    # просроченный заказ и готовый незабранный — ещё две строки предупреждений, их «+N» обязан забрать, не срезав
    r = c.post_json("/api/settings/lab/item", {"name": "Dental Lab Prim", "days": 3})
    lab_id = json.loads(r.body)["data"]["id"] if r.msg == "ok_lab_item" else None
    on = lambda n: (date.fromisoformat(day) - timedelta(days=n)).isoformat()  # noqa: E731
    for back, due, step in ((10, 3, ""), (20, 15, "gata")):
        r = c.post_json("/api/lab/order", {"pid": pid, "lab_id": lab_id, "doctor_id": DOC, "sent_on": on(back),
                                           "due_on": on(due), "items": [{"work": "Coroană zirconiu", "teeth": [11]}]})
        if r.msg != "ok_lab_new" or (step and c.post_json(f"/api/lab/order/{json.loads(r.body)['data']['id']}/step",
                                                         {"to": step}).msg != "ok_lab_step"):
            raise SystemExit(f"заказ в лабораторию не лёг: {r.status} {r.msg!r}")


def measure(page: Page, c: Client, view: str, day: str, doctor: str = "", odo: str = "on", wide: bool = False) -> dict:
    """Замер экрана: день врача `doctor`, иначе главная; `wide` — «Programări» (колонки шире, дорожки — с зубом)."""
    r = c.post_json("/api/settings/theme", {"style": "fluent", "primary": "#0E9F8A",
                                            "custom": "", "card": view, "odo_btn": odo, "cols": "auto"})
    if r.msg != "ok_theme":
        raise SystemExit(f"вид {view} не сохранился: {r.msg}")
    page.go(f"/admin/doctor/{doctor}?date={day}" if doctor else f"/admin/all?date={day}" if wide else f"/admin?date={day}")
    time.sleep(1.0)
    m = json.loads(page.js(MEASURE))
    m["facts"] = json.loads(page.js(FACTS))
    m["tips"] = json.loads(page.js(TIPS)) if doctor else []
    m["odo"] = page.js("document.documentElement.dataset.odo || ''")
    return m


def hover_probe(page: Page) -> list[tuple[dict, dict]]:
    """Каждый блок экрана: снимок без мыши и с мышью у левого края блока (там нет ни зуба, ни строк фактов)."""
    ids = json.loads(page.js("JSON.stringify(Array.from(document.querySelectorAll('.gappt:not(.gnote)')).map((a) => a.dataset.appt))"))
    move = lambda x, y: page.cdp.cmd("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)  # noqa: E731
    out = []
    for i in ids:
        tile = f"document.querySelector('.gappt[data-appt=\"{i}\"]')"
        page.js(f"{tile}.scrollIntoView({{ block: 'center' }})")
        move(2, 2)
        time.sleep(0.3)
        before = json.loads(page.js(f"{ODO}('{i}')"))
        x, y = json.loads(page.js(f"(() => {{ const r = {tile}.getBoundingClientRect();"
                                  " return JSON.stringify([r.left + 9, r.top + r.height / 2]) })()"))
        move(x, y)
        time.sleep(0.4)
        out.append((before, json.loads(page.js(f"{ODO}('{i}')"))))
    move(2, 2)
    return out


def verdict_hover(pairs: list[tuple[dict, dict]], urgent: bool = False) -> list[str]:
    """Утверждения 21–24: до наведения зуба нет, при наведении он есть и никого не накрыл, а в блоке не сдвинулось ничего."""
    bad, seen, urg = [], 0, []
    for a, b in pairs:
        who = a["title"].split(" · ")[3] if a["title"].count(" · ") >= 3 else a["title"]
        step = a["step"].split()
        where = f"{who} ({dur_of(a)}′, {' '.join(k for k in step if k in ('slim', 'duo', 'tiny', 'micro', 'bare', 'thin', 'no-ic')) or 'full'}, {a['w']}px)"
        for k in sorted(set(a["spots"]) | set(b["spots"])):
            if a["spots"].get(k) != b["spots"].get(k):
                bad.append(f"{where}: при наведении сдвинулось «{k}»: {a['spots'].get(k)} — {b['spots'].get(k)}")
        if (a["step"], a["h"], a["w"], a["font"]) != (b["step"], b["h"], b["w"], b["font"]):
            bad.append(f"{where}: при наведении сменились ступень или размер блока: {a['step']} {a['h']}px — {b['step']} {b['h']}px")
        if b["press"]:
            need = PRESS_SMALL if any(k in step for k in ("tiny", "micro")) else PRESS
            if b["press"][0] < need[0] or b["press"][1] < need[1]:
                bad.append(f"{where}: место нажатия листа бланков {b['press']} — меньше {need}")
        if a["urg"] is not None:
            urg.append(a["urg"])
            if a["urg"] < URG_SEEN:
                bad.append(f"{where}: знак срочности под меткой бланков — от «!» до неё {a['urg']}px")
        if any(k in step for k in ("tiny", "micro", "bare", "thin", "no-ic")):
            if a["tooth"] or b["tooth"]:
                bad.append(f"{where}: зуб на ступени, где его нет")
            continue
        seen += 1
        if not a["tooth"] or not b["tooth"]:
            bad.append(f"{where}: при наведении нет кнопки зуба")
            continue
        if a["tooth"]["op"] > 0.01:
            bad.append(f"{where}: зуб виден до наведения")
        if a["tooth"]["hit"] != "блок":
            bad.append(f"{where}: скрытый зуб ловит щелчок ({a['tooth']['hit']})")
        if b["tooth"]["op"] < 0.99 or b["tooth"]["hit"] != "зуб":
            bad.append(f"{where}: при наведении зуб не виден или не нажимается ({b['tooth']['op']}, {b['tooth']['hit']})")
        if not b["tooth"]["solid"]:
            bad.append(f"{where}: сквозь зуб просвечивают буквы — фон не сплошной")
        if not b["tooth"]["inside"]:
            bad.append(f"{where}: при наведении зуб за краем блока")
        if b["tooth"]["over"]:
            bad.append(f"{where}: зуб накрыл {', '.join(sorted(set(b['tooth']['over'])))}")
    if not seen:
        bad.append("нет ни одного блока, где зуб обязан быть, — случай не засеян")
    # срочный уже порога: листа бланков нет вовсе, и знак срочности им не накрыть
    narrow = [a for a, _ in pairs if "urg" in a["step"].split() and 0 < a["w"] < ICON_W]
    if urgent and not narrow:
        bad.append(f"нет срочного блока уже {ICON_W} px — случай не засеян")
    for a in narrow:
        if "no-ic" not in a["step"].split() or a["press"] is not None:
            bad.append(f"срочный блок {a['w']}px уже порога значков, а лист бланков на месте — знак срочности под меткой")
    return bad


def odo_pass(page: Page, c: Client, day: str, label: str, where: str, view: str, doctor: str = "") -> list[str]:
    """Кнопка зуба «при наведении» и «скрыт» на той же сцене: текст влезает, зуб там и тогда, где обещан."""
    problems = []
    for odo in ODO_MODES:
        m = measure(page, c, view, day, doctor, odo)
        bad = [] if m["odo"] == odo else [f"документ несёт data-odo={m['odo']!r}, а выбран {odo!r}"]
        for b in m["blocks"]:
            if b["cut"]:
                bad.append(f"{b['title'].split(' · ')[3]} ({dur_of(b)}′, {b['mode']}): текст обрезан — {', '.join(b['cut'])}")
            if odo == "off" and b["odo"]:
                bad.append(f"{b['title'].split(' · ')[3]}: зуб скрыт клиникой, а нарисован")
        bad += [x for f in m["facts"] for x in pen_bad(f, f["title"].split(" · ")[3], dur_of(f))]
        bad += [f"{f['title'].split(' · ')[3]}: {x}" for f in m["facts"] for x in f["cut"]]
        pairs = hover_probe(page) if odo == "hover" else []
        bad += verdict_hover(pairs, where == "узкие") if odo == "hover" else []
        free = sum("odo-free" in a["step"].split() and bool(a["tooth"]) for a, _ in pairs)
        small = sum("odo-sm" in a["step"].split() and bool(a["tooth"]) for a, _ in pairs)
        note = f"  блоков {len(pairs)}, место тексту {free}, малых {small}, без зуба {sum(not a['tooth'] for a, _ in pairs)}" if pairs else ""
        print(f"{'OK ' if not bad else 'RED'} {label}: {view:<4} {where:<8} зуб «{odo}»{note}")
        for b in bad:
            print(f"    ✗ {b}")
        problems += [f"{view} {where} зуб «{odo}»: {b}" for b in bad]
    return problems


def dur_of(block: dict) -> int:
    return int(re.search(r"(\d+)′", block["title"]).group(1))


def verdict(view: str, m: dict, rows: list = ROWS) -> list[str]:
    bad = []
    if m["card"] != view:
        bad.append(f"документ несёт data-card={m['card']!r}, а выбран {view!r}")
    if m["cell"] != "64px":
        bad.append(f"час не на полу: --cell={m['cell']} — запас 58px не проверен")
    if len(m["blocks"]) != len(rows):
        bad.append(f"блоков {len(m['blocks'])}, засеяно {len(rows)} — стенд мерил не то")
    for b in m["blocks"]:
        dur = dur_of(b)
        who = b["title"].split(" · ")[3] if b["title"].count(" · ") >= 3 else b["title"]
        if b["cut"]:
            bad.append(f"{who} ({dur}′, {b['mode']}): текст обрезан — {', '.join(b['cut'])}")
        if dur >= 60 and b["mode"] != "full":
            bad.append(f"{who} ({dur}′): сжат в {b['mode']} — полный вид не влез в блок {b['h']}px")
        # «полный» Control — две строки в 34 px: его читаемость — утверждения 14–15
        if dur <= 30 and b["mode"] == "full" and not b["ctl"]:
            bad.append(f"{who} ({dur}′): «полный» в блоке {b['h']}px — сжатие не сработало")
        if view == "time" and b["mode"] in ("slim", "duo") and not b["startsWithTime"]:
            bad.append(f"{who} ({dur}′): сжатая строка «времени впереди» не начинается интервалом")
        # короткий визит читается — имя, зуб, статус словом
        floor = int(m["cell"].rstrip("px") or 0) * FLOOR_MIN / 60 - BLOCK_GAP
        if dur <= FLOOR_MIN and b["h"] < floor - 0.5:
            bad.append(f"{who} ({dur}′): блок {b['h']}px ниже пола {FLOOR_MIN}′ ({floor}px) — пол не держится")
        if b["mode"] in ("slim", "duo"):
            if not b["odo"]:
                bad.append(f"{who} ({dur}′, {b['mode']}): нет кнопки зуба")
            if b["nameW"] < 20:
                bad.append(f"{who} ({dur}′, {b['mode']}): имени не видно ({b['nameW']}px)")
            if b["icon"]:
                bad.append(f"{who} ({dur}′, {b['mode']}): значок статуса в углу вместо слова")
        if dur == 45 and m["cell"] == "64px" and b["mode"] != "duo":
            bad.append(f"{who} (45′): при часе 64px — {b['mode']}, а не две строки")
    return bad


# у пациентов засева бланков нет: «Acord 195» ждут у всех, лист — у каждой карточки дня врача
# какую ступень главной лист обязан пройти — по первому проходу стенда
MAIN_PENS = ("penTiny",)
NEED_WORD = {"flow": "потока", "strip": "полосы", "penTiny": "листа бланков на ступени tiny основной дорожки",
             "penCtl": "листа бланков на полосе Control", "penCorner": "метки бланков в углу"}
# Лист бланков: рисунок в строке, в углу и на ступенях `tiny`/`micro`; место нажатия — ширина и высота, не меньше
PEN_SIZE, PEN_CORNER, PEN_SMALL = 18, 16, 12
PRESS, PRESS_SMALL = (20, 16), (16, 13)
# просвет между рисунками зуба и листа — не меньше (`dashFx.ODO_GAP`)
PEN_GAP = 3
# от «!» до метки в углу — не меньше половины толщины его черты
URG_SEEN = 1
# `dashFx.PEN_NAME_MIN`: имени рядом с листом бланков в строке не меньше
PEN_NAME_MIN = 20
# `dashFx.ICON_W`: уже этой ширины плитка не рисует ни зуба, ни листа бланков
ICON_W = int(re.search(r"export const ICON_W = (\d+)", (ROOT / "frontend/src/features/schedule/dashFx.ts")
                       .read_text(encoding="utf-8")).group(1))


def verdict_facts(m: dict, expect: int, need: tuple = ()) -> list[str]:
    """Утверждения 9–11 и 16–20: факты дня врача, имя, полоса Control, метка кабинета, лист бланков, подсказки строк."""
    bad = []
    mine = [f for f in m["facts"] if f["has"]]
    if len(mine) != expect:
        bad.append(f"факты у {len(mine)} карточек из {expect} — факты не приехали")
    bad += pens_count(m)
    for f in m["facts"]:
        dur = dur_of(f)
        who = f["title"].split(" · ")[3] if f["title"].count(" · ") >= 3 else f["title"]
        if f["mode"] != "bare" and f["nameW"] < 20:
            bad.append(f"{who} ({dur}′, {f['mode']}, {f['w']}px): имя стёрто ({f['nameW']}px)")
        bad += pen_bad(f, who, dur)
        if f["tag"]:
            bad.append(f"{who} ({dur}′): метка кабинета при одной основной дорожке")
        if f["ctl"]:
            if f["has"]:
                bad.append(f"{who} ({dur}′): у записи полосы Control факты")
            continue
        if not f["has"]:
            continue
        if not (f["flow"] or f["strip"]) and f["mode"] not in ("tiny", "micro", "bare") and not f["thin"]:
            bad.append(f"{who} ({dur}′, {f['mode']}, {f['w']}px): фактов не видно")
        for x in f["cut"]:
            bad.append(f"{who} ({dur}′, {f['mode']}): {x}")
        if who == RISKY and not f["more"]:
            bad.append(f"{who} ({dur}′): восемь рисков влезли без «+N» — переполнение не засеяно")
        if who == RISKY and not f["lab"]:
            bad.append(f"{who} ({dur}′): строк лаборатории нет — заказы не приехали")
    for kind in (k for k in need if k in NEED_WORD):
        if not any(f[kind] for f in (m["facts"] if kind.startswith("pen") else mine)):
            bad.append(f"ни у одной карточки нет {NEED_WORD[kind]} — случай не засеян")
    for t in m["tips"]:
        who = t["title"].split(" · ")[3] if t["title"].count(" · ") >= 3 else t["title"]
        for r in t["rows"]:
            if not r["ok"]:
                bad.append(f"{who}: подсказка строки «{r['kind']}» ({r['where']}, «{r['text']}») мышью не "
                           f"достаётся — в её середине {r['got']}")
        # нет вида строки в широкой карточке RISKY — утверждение 20 о нём молчит
        flow = {r["kind"] for r in t["rows"] if r["where"] == "поток"}
        if who == RISKY and "tips" in need:
            for kind in TIP_KINDS:
                if kind not in flow:
                    bad.append(f"{who}: в потоке нет строки «{kind}» с подсказкой — случай не засеян")
    if "tips" in need and not any(f" · {RISKY}" in t["title"] for t in m["tips"]):
        bad.append(f"{RISKY}: строк фактов на карточке нет — подсказки не проверены")
    return bad


def pens_count(m: dict) -> list[str]:
    wide = [f for f in m["facts"] if not f["noIc"]]
    pens = sum(1 for f in wide if f["pen"])
    bad = [] if pens == len(wide) else [f"лист бланков у {pens} карточек из {len(wide)} — бланки не приехали"]
    return bad + icon_bad(m["facts"])


def icon_bad(facts: list) -> list[str]:
    """Утверждение 25: плитка уже ICON_W — без зуба и без листа бланков, шире — порог её не трогает."""
    bad = []
    for f in facts:
        who = f"{f['title'].split(' · ')[3] if f['title'].count(' · ') >= 3 else f['title']} ({f['mode']}, {f['w']}px)"
        if f["noIc"] != (0 < f["w"] < ICON_W):
            bad.append(f"{who}: порог значков {ICON_W} px не сработал (no-ic={f['noIc']})")
        if f["noIc"] and (f["tooth"] or f["penShown"]):
            bad.append(f"{who}: уже {ICON_W} px, а {'зуб' if f['tooth'] else 'лист бланков'} нарисован")
    return bad


def pen_bad(f: dict, who: str, dur: int) -> list[str]:
    """Утверждение 19 у одного блока: лист бланков в строке имени или меткой в углу — виден, в блоке, своим цветом."""
    pen, bad = f["pen"], []
    if not pen or f["mode"] == "bare" or f["noIc"]:
        return bad
    where = f"{who} ({dur}′, {f['mode']}{', Control' if f['ctl'] else ''}, {f['w']}px)"
    if not pen["shown"]:
        bad.append(f"{where}: лист бланков не виден{' (метка в углу)' if pen['corner'] else ''}")
    elif not pen["inside"]:
        bad.append(f"{where}: лист бланков за краем блока")
    elif pen["corner"] and (pen["onTooth"] or pen["onStt"]):
        bad.append(f"{where}: метка бланков на {'кнопке зуба' if pen['onTooth'] else 'значке статуса'}")
    elif not pen["corner"] and pen["clip"]:
        bad.append(f"{where}: лист бланков вышел за край строки имени")
    elif not pen["corner"] and pen["nameCut"] and f["nameW"] < PEN_NAME_MIN:
        bad.append(f"{where}: лист бланков в строке оставил имени {f['nameW']}px — нужна метка в углу")
    if pen["shown"] and not pen["ink"]:
        bad.append(f"{where}: лист бланков не своим цветом")
    small = f["mode"] in ("tiny", "micro")
    want = PEN_SMALL if small else PEN_CORNER if pen["corner"] else PEN_SIZE
    if pen["shown"] and pen["size"] != [want, want]:
        bad.append(f"{where}: лист бланков {pen['size']} вместо {want}px")
    if pen["shown"] and pen["lines"] == small:
        bad.append(f"{where}: строки листа {'слились — в мелком их нет' if small else 'пропали'}")
    if pen["frame"]:
        bad.append(f"{where}: лист бланков снова в рамке")
    if not pen["corner"] and pen["grow"]:
        bad.append(f"{where}: лист бланков растит строку имени")
    if pen["sliced"]:
        bad.append(f"{where}: лист бланков срезан строкой имени")
    if pen["gap"] is not None and pen["gap"] < PEN_GAP:
        bad.append(f"{where}: рисунок зуба {'лёг на лист бланков' if pen['gap'] <= 0 else 'вплотную к листу бланков'} ({pen['gap']}px)")
    return bad


def verdict_pens(m: dict, need: tuple = ()) -> list[str]:
    """Утверждение 19 на главной — плитка, дорожка кабинета и полоса Control: бланки едут блоком канвы."""
    bad = pens_count(m)
    for f in m["facts"]:
        bad += pen_bad(f, f["title"].split(" · ")[3] if f["title"].count(" · ") >= 3 else f["title"], dur_of(f))
    for kind in need:
        if not any(f[kind] for f in m["facts"]):
            bad.append(f"ни у одного блока нет {NEED_WORD[kind]} — случай не засеян")
    return bad


def tips_note(m: dict) -> str:
    """Сколько подсказок строк мышь достаёт из проверенных (утверждение 20)."""
    rows = [r for t in m["tips"] for r in t["rows"]]
    return f"  подсказки={sum(r['ok'] for r in rows)}/{len(rows)}"


def facts_line(m: dict) -> str:
    """Строка прохода: у каждой карточки с фактами — ширина, ступень, поток или полоса, «+N»."""
    cards = "  ".join(f"{dur_of(f)}′={f['mode']}:{f['w']}px/{'поток' if f['flow'] else 'полоса' if f['strip'] else '—'}"
                      f"{'+' if f['more'] else ''}{'/✎' if f['pen'] and f['pen']['shown'] else ''}"
                      for f in m["facts"] if f["has"] or f["ctl"])
    return f"{tips_note(m)}  {cards}"


def control_line(label: str, view: str, wide: bool, lanes: list, bad: list[str]) -> list[str]:
    """Строка прохода полосы Control: ширины блоков, ступени, зуб; находки — с местом."""
    modes = "  ".join(f"{dur_of(b)}′={b['mode']}:{round(b['right'] - b['left'])}px{'/C' if b['ctl'] else ''}"
                      f"{'/thin' if b['thin'] else ''}{'/no-ic' if b['noIc'] else ''}"
                      f"{'' if b['odo'] else '/без зуба'}" for b in lanes)
    where = "Control Programări" if wide else "Control"
    print(f"{'OK ' if not bad else 'RED'} {label}: {view:<4} {where}  {modes}")
    for b in bad:
        print(f"    ✗ {b}")
    return [f"{view} {where}: {b}" for b in bad]


def lanes_on(c: Client, dk: str = LANES_DOC, rooms: list = LANE_ROOMS) -> None:
    """Врачу — кабинеты из его фиши (как заводит клиника)."""
    card = json.loads(c.get(f"/api/doctors/{dk}").body)["data"]
    body = {k: card[k] for k in ("name", "spec", "phone", "email", "color", "auto_color", "status")}
    body.update({k: "" if card[k] is None else str(card[k]) for k in ("work_from", "work_to")})
    r = c.post_json(f"/api/doctors/{dk}", {**body, "rooms": rooms})
    if r.msg != "ok_med" or len(json.loads(r.body)["data"]["rooms"]) != len(rooms):
        raise SystemExit(f"кабинеты врачу {dk} не завелись: {r.msg}")


def verdict_lanes(lanes: list, need: bool = True) -> list[str]:
    """Утверждения 12–13: зуб в дорожке кабинета; `need` — хоть один блок обязан быть шире порога значков."""
    mine = [r for r in ROWS if r[0] == LANES_DOC]
    if len(lanes) != len(mine):
        return [f"в дорожках {len(lanes)} блоков из {len(mine)} — дорожек нет, стенд мерил не то"]
    bad, seen = [], 0
    for b in lanes:
        dur = dur_of(b)
        who = b["title"].split(" · ")[3] if b["title"].count(" · ") >= 3 else b["title"]
        # `thin` и `no-ic` — блок уже кнопки зуба (`dashFx.THIN_W`, `dashFx.ICON_W`): зуба нет по правилу
        if b["mode"] not in ("full", "slim", "duo") or not b["pid"] or b.get("thin") or b.get("noIc"):
            if b.get("noIc") and b["odo"]:
                bad.append(f"{who} ({dur}′, {b['mode']}): блок уже {ICON_W} px, а зуб нарисован")
            continue
        seen += 1
        if not b["odo"]:
            bad.append(f"{who} ({dur}′, {b['mode']}): нет кнопки зуба в дорожке кабинета")
        elif not b["inside"]:
            bad.append(f"{who} ({dur}′, {b['mode']}): кнопка зуба за краем блока")
        for x in b["over"]:
            bad.append(f"{who} ({dur}′, {b['mode']}): зуб накрывает текст ({x})")
    if need and not seen:
        bad.append(f"ни один блок дорожки не шире {ICON_W} px — зуб в дорожке не проверен")
    if not any(b["mode"] == "full" for b in lanes) or not any(b["mode"] in ("slim", "duo") for b in lanes):
        bad.append("в дорожке нет полного или сжатого блока — случай не засеян: "
                   + "  ".join(f"{dur_of(b)}′={b['mode']}" for b in lanes))
    return bad


def control_on(c: Client, day: str, dk: str = LANES_DOC, row: tuple = CONTROL_ROW,
               phone: str = "069999001") -> None:
    """Врачу — галочка полосы Control и контроль поверх его визита."""
    r = c.post_json(f"/api/doctors/{dk}/parallel", {"on": True})
    if r.msg != "ok_par_on":
        raise SystemExit(f"полоса Control врачу {dk} не завелась: {r.msg}")
    at, svc, name = row
    r = c.post_json("/api/schedule/appointments", {"date": day, "time": at, "doctor": dk,
                                                   "service": svc, "name": name, "phone": phone,
                                                   "room": CONTROL})
    if not r.msg.startswith("ok"):
        raise SystemExit(f"контроль в полосу не лёг: {r.msg}")


def seed_pair(c: Client, day: str) -> None:
    """Врачу `DOC` — один кабинет и пара визитов в одном часе: завершённый и новый поверх него."""
    lanes_on(c, DOC, DOC_ROOM)
    for i, (dk, at, svc, name, status) in enumerate(PAIR_ROWS):
        r = c.post_json("/api/schedule/appointments", {"date": day, "time": at, "doctor": dk, "service": svc,
                                                       "name": name, "phone": f"06999810{i}"})
        if not r.msg.startswith("ok"):
            raise SystemExit(f"пара визитов не легла ({name}): {r.msg}")
        if status:
            canvas = json.loads(c.get(f"/api/schedule/canvas?date={day}").body)["data"]
            aid = next(b["id"] for col in canvas["columns"] for b in col["blocks"]
                       if b["kind"] == "appt" and b["name"] == name)
            for to in ("arrived", status):
                c.post_json(f"/api/schedule/appointments/{aid}/status", {"to": to})


def seed_narrow(c: Client, day: str) -> None:
    """Пары рядом: час в обычной колонке — слово статуса доходит до угла, где стоял бы зуб; полчаса в дорожке — срочный."""
    rows = [(NARROW_DOC, {}, *r) for r in NARROW_ROWS] + [(LANES_DOC, {"duration": "30"}, *r) for r in URGENT_ROWS]
    for i, (dk, more, at, name, steps) in enumerate(rows):
        r = c.post_json("/api/schedule/appointments", {"date": day, "time": at, "doctor": dk, "service": "pain", **more,
                                                       "name": name, "phone": f"06999820{i}"})
        if not r.msg.startswith("ok"):
            raise SystemExit(f"узкая пара не легла ({name}): {r.msg}")
        canvas = json.loads(c.get(f"/api/schedule/canvas?date={day}").body)["data"]
        aid = next(b["id"] for col in canvas["columns"] for b in col["blocks"] if b["kind"] == "appt" and b["name"] == name)
        for to in steps:
            c.post_json(f"/api/schedule/appointments/{aid}/status", {"to": to})
    at, svc, name = URGENT_CONTROL
    r = c.post_json("/api/schedule/appointments", {"date": day, "time": at, "doctor": LANES_DOC, "service": svc,
                                                   "name": name, "phone": "069999003", "room": CONTROL})
    if not r.msg.startswith("ok"):
        raise SystemExit(f"контроль узкой пары не лёг: {r.msg}")


def verdict_control(lanes: list, need: bool = True) -> list[str]:
    """Утверждения 14–15: полоса Control рядом с дорожками кабинетов — деление, кромка, плитка 34 px."""
    ctl = [b for b in lanes if b["ctl"]]
    main = [b for b in lanes if not b["ctl"]]
    if len(ctl) != 1:
        return [f"блоков полосы Control {len(ctl)}, а не один — полосы нет, стенд мерил не то"]
    c = ctl[0]
    bad = [f"кабинеты: {x}" for x in verdict_lanes(main, need)]
    if c["left"] < c["cl"] - 0.5 or c["right"] > c["cr"] + 0.5:
        bad.append("блок Control за краем колонки")
    if c["bottom"] - c["top"] < CONTROL_MIN_PX - 0.5:
        bad.append(f"плитка Control ниже {CONTROL_MIN_PX} px ({c['bottom'] - c['top']:.1f})")
    if not (c["tag"] and c["time"] and c["sn"]):
        bad.append(f"плитка Control не читается: «C» {c['tag']}, время {c['time']}, фамилия целиком {c['sn']}")
    edge = c["cr"] - 4 - CONTROL_EDGE_PX
    for b in main:
        if b.get("thin") and b["odo"]:
            bad.append(f"{dur_of(b)}′: блок уже кнопки зуба, а зуб нарисован")
        who = b["title"].split(" · ")[3] if b["title"].count(" · ") >= 3 else b["title"]
        if b["right"] > c["left"] + 0.5 and b["top"] < c["bottom"] and c["top"] < b["bottom"]:
            bad.append(f"блок кабинета {who} наезжает на полосу Control")
        if b["right"] > edge + 0.5:
            bad.append(f"блок кабинета {who} заходит на кромку Control ({b['right'] - edge:.1f} px)")
        if b["room"] and b["right"] - b["left"] < ROOM_TAG_W - 0.5:
            bad.append(f"{who}: блок уже {ROOM_TAG_W} px, а метка кабинета отнимает место у фамилии")
    return bad


# окна выше обычных: четырнадцать часов засева держат час на полу, и полоса ряда его не меняла бы
ROW_SIZES = ((1920, 1320), (1500, 1180))


def control_rolls(page: Page, day: str, label: str) -> list[str]:
    """Утверждение 26: ряд врачей листается — полоса ряда сжала час, а плитка Control не ниже 34 px, и после смены окна."""
    problems, cells = [], set()
    page.size(*ROW_SIZES[0])
    try:
        page.go(f"/admin?date={day}")
        time.sleep(1.0)
        cells.add(page.js("document.querySelector('.gridbody').style.getPropertyValue('--cell')"))
        page.js("document.documentElement.dataset.cols = '2'; 1")
        for size in ROW_SIZES:
            page.size(*size)
            time.sleep(0.8)
            h, cell, rolls = json.loads(page.js(
                "(() => { const c = document.querySelector('.gcol .gappt.gctl'), g = document.querySelector('.gridbody');"
                " return JSON.stringify([c ? c.getBoundingClientRect().height : 0, g.style.getPropertyValue('--cell'),"
                " !!document.querySelector('.gridcard.rolls > .grow-bar')]) })()"))
            cells.add(cell)
            bad = [] if rolls and h else ["ряд не листается или плитки Control нет — случай не засеян"]
            if rolls and h and h < CONTROL_MIN_PX - 0.5:
                bad.append(f"при прокрутке ряда плитка Control ниже {CONTROL_MIN_PX} px ({h:.1f})")
            print(f"{'OK ' if not bad else 'RED'} {label}: ряд листается, окно {size[0]}×{size[1]}  --cell={cell}  Control {h:.1f}px")
            for b in bad:
                print(f"    ✗ {b}")
            problems += [f"ряд листается, окно {size[0]}×{size[1]}: {b}" for b in bad]
        if len(cells) < 3:
            problems.append(f"полоса ряда и окно час не меняли ({sorted(cells)}) — случай не засеян")
            print(f"RED {label}: {problems[-1]}")
    finally:
        page.size(*SIZE)
    return problems


def doc_pass(page: Page, c: Client, day: str, label: str, where: str, rows: list, expect: int,
             need: tuple) -> list[str]:
    """День врача `DOC` в обоих видах: утверждения 1–8 по его записям и факты."""
    problems = []
    for view in VIEWS:
        m = measure(page, c, view, day, DOC)
        bad = verdict(view, m, rows) + verdict_facts(m, expect, need)
        print(f"{'OK ' if not bad else 'RED'} {label}: {view:<4} {where:<8} {facts_line(m)}")
        for b in bad:
            print(f"    ✗ {b}")
        problems += [f"{view} день {DOC} {where}: {b}" for b in bad]
    return problems


def run(bot: pathlib.Path | None, label: str, parts: str = "base odo") -> list[str]:
    """Один проход: свой сервер (из дерева `bot` или настоящего), оба вида; `parts` — `base` (зуб виден всегда), `odo`."""
    base, odo = (VIEWS if "base" in parts else ()), (VIEWS if "odo" in parts else ())
    day = (clinic_today() - timedelta(days=1)).isoformat()
    s1 = Server(keep_dir=True, **({"bot": bot} if bot else {}))
    prepare(s1.dir)
    profile = os.path.join(os.environ["TEMP"], "dp-edge-card-fit")
    proc, problems = None, []
    try:
        with s1:
            c = Client(s1.url).login()
            seed(c, day)
            proc, ws = start_edge(profile, port=PORT)
            cdp = CDP(ws)
            for dom in ("Page", "Runtime", "Network"):
                cdp.cmd(f"{dom}.enable")
            cdp.cmd("Network.setCacheDisabled", cacheDisabled=True)
            cdp.cmd("Network.setCookie", name="admin_auth", value=login_cookie(s1.url), url=s1.url + "/")
            page = Page(cdp, s1.url)
            page.size(*SIZE)
            for view in base:
                for doctor in ("", DOC):
                    m = measure(page, c, view, day, doctor)
                    mine = [r for r in ROWS if r[0] == DOC]
                    bad = (verdict(view, m, mine) + verdict_facts(m, len(mine), ("flow", "tips"))
                           if doctor else verdict(view, m) + verdict_pens(m, MAIN_PENS))
                    where = f"день {doctor}" if doctor else "главная"
                    modes = "  ".join(f"{dur_of(b)}′={b['mode']}" for b in m["blocks"])
                    more = f"  «+N»={sum(f['more'] for f in m['facts'])}{tips_note(m)}" if doctor else ""
                    print(f"{'OK ' if not bad else 'RED'} {label}: {view:<4} {where:<8} "
                          f"--cell={m['cell']}  {modes}{more}")
                    for b in bad:
                        print(f"    ✗ {b}")
                    problems += [f"{view} {where}: {b}" for b in bad]
            for view in odo:
                problems += odo_pass(page, c, day, label, "главная", view)
                problems += odo_pass(page, c, day, label, f"день {DOC}", view, DOC)
            # дорожки — последним: кабинеты меняют раскладку колонки врача
            lanes_on(c)
            # на главной дорожки уже порога значков (утв. 25), зуб дорожки — на «Programări»
            for view, wide in ((v, w) for v in base for w in (False, True)):
                m = measure(page, c, view, day, wide=wide)
                lanes = json.loads(page.js(LANES))
                bad = verdict_lanes(lanes, wide) + verdict_pens(m)
                modes = "  ".join(f"{dur_of(b)}′={b['mode']}:{round(b['right'] - b['left'])}px{'' if b['odo'] else '/без зуба'}"
                                  for b in lanes)
                where = "дорожки Programări" if wide else "дорожки"
                print(f"{'OK ' if not bad else 'RED'} {label}: {view:<4} {where}  {modes}")
                for b in bad:
                    print(f"    ✗ {b}")
                problems += [f"{view} {where}: {b}" for b in bad]
            control_on(c, day)
            # лист на полосе Control и метка в углу — на главной или на «Programări»: узкие плитки главной без значков
            for view in base:
                kinds = set()
                for wide in (False, True):
                    m = measure(page, c, view, day, wide=wide)
                    lanes = json.loads(page.js(LANES))
                    kinds |= {k for k in ("penCtl", "penCorner") if any(f[k] for f in m["facts"])}
                    problems += control_line(label, view, wide, lanes, verdict_control(lanes, wide) + verdict_pens(m))
                for k in ("penCtl", "penCorner"):
                    if k not in kinds:
                        print(f"RED {label}: {view:<4} Control  ни на главной, ни на «Programări» нет {NEED_WORD[k]}")
                        problems.append(f"{view} Control: нет {NEED_WORD[k]} — случай не засеян")
            if base:
                problems += control_rolls(page, day, label)
            # дорожки и полоса Control сразу: на главной узко, на «Programări» и дне врача кабинетов — шире
            for view in odo:
                problems += odo_pass(page, c, day, label, "Control", view)
                problems += odo_pass(page, c, day, label, f"день {LANES_DOC}", view, LANES_DOC)
            # день врача с одним кабинетом: пара в часе, затем полоса Control — меняют колонку `DOC`
            seed_pair(c, day)
            mine = [r for r in ROWS if r[0] == DOC] + PAIR_ROWS
            if base:
                problems += doc_pass(page, c, day, label, "пара", mine, len(mine), ("flow", "penTiny"))
            control_on(c, day, DOC, DOC_CONTROL, "069999002")
            ctl = mine + [(DOC, *DOC_CONTROL, "")]
            if base:
                problems += doc_pass(page, c, day, label, "Control", ctl, len(mine), ("flow", "strip", "penTiny", "penCtl"))
            if odo:
                seed_narrow(c, day)
            for view in odo:
                problems += odo_pass(page, c, day, label, "узкие", view)
                problems += odo_pass(page, c, day, label, f"день {DOC} C", view, DOC)
    finally:
        if proc:
            proc.kill()
        s1.drop()
    return problems


# Первая пара: строки блока сеткой, ужимающей ряды (minmax(0,1fr)), — режутся и наезжают, а fitAppts
# не видит. В конце таблицы копии: перебивает рабочие правила порядком при той же специфичности.
_GRID = """
@media (min-width:641px){
 [data-card="time"] .gappt:not(.slim):not(.tiny):not(.bare):not(.gnote):has(> .gl1){display:grid;
   grid-template-rows:repeat(3,minmax(0,1fr));align-content:stretch}
 [data-card="time"] .gappt:not(.slim):not(.tiny):not(.bare):not(.gnote)>*{min-height:0}
}
"""


# Третья пара: зуб в дорожке кабинета снят правилом `display:none`, как было
# до починки. Утверждение 12 обязано это увидеть.
_NO_LANE_ODO = """
.gcol[data-lanes] .gappt.gappt.gappt .apact{display:none}
"""


# Вторая пара: факты дня врача без «+N» — строки режутся краем списка, а блок «не переполнен».
# Утверждение 10 обязано это увидеть.
_NO_MORE = """
.vf-col > .vf-cut,.vf-sl > .vf-cut{display:block !important}
.vf-more.on{display:none !important}
"""


# Четвёртая пара: отступ головы фактов от КОЛОНКИ (67 %), как было до починки: у карточки уже колонки имя
# стирается до нуля. Утверждение 16 обязано это увидеть.
_PAD_COL = """
.gcol .gappt.has-vf:not(.tiny):not(.bare):not(.gnote){padding-right:67% !important}
"""


# Пятая пара: лист бланков на ступенях `tiny` и `micro` снят, как его снимает общее `.gappt.tiny b svg` без
# исключения, а на остальных серый, как его красит общее `.gappt b svg`. Утверждение 19 обязано увидеть оба.
_PEN_TINY = """
.gappt.tiny b .vf-pen svg{display:none !important}
.gappt:not(.tiny) b .vf-pen svg{color:var(--text3) !important}
"""


# Седьмая и восьмая пары: метки в углу нет — снята, или лист бланков оставлен в строке имени, как было до метки.
# Утверждение 19 обязано увидеть и пропажу, и имя, съеденное листом.
_PEN_CORNER = """
.gappt.pen-corner > b > .vf-pen{display:none !important}
"""
_PEN_INLINE = """
.gcol .gappt.has-pen.pen-corner:not(.bare):not(.gnote) > b{display:flex !important;align-items:center;min-width:0}
.gappt.pen-corner > b > .vf-pen{position:static !important;margin-left:2px !important}
"""


# Шестая пара: поток мышь не ловит, как было до починки, — в середине строки браузер находит блок и показывает его
# подсказку. Утверждение 20 обязано это увидеть.
_TIPS_OFF = """
.gappt .vf{pointer-events:none !important}
"""


# Пары зуба «при наведении» и листа бланков (19, 21–24): имя, поломка, слова своего утверждения, часть прохода.
_ODO_PAIRS = (
    ("зуб виден до наведения", ".gappt .apact.on-hov{opacity:1 !important}", "зуб виден до наведения"),
    ("скрытый зуб ловит щелчок", ".gappt .apact.on-hov{pointer-events:auto !important}", "скрытый зуб ловит щелчок"),
    ("зуб не всплывает", ".gappt .apact.on-hov{opacity:0 !important}", "при наведении зуб не виден"),
    ("зуб без фона", ".gappt .apact.on-hov{background:none !important}", "сквозь зуб просвечивают буквы"),
    # размер меняется вместе с наведением: поломку, видную до него, обойдёт замер карточки
    ("зуб в полный размер на узкой карточке",
     ".gcol .gappt.gappt.gappt.odo-sm[data-hov]:not(.slim) .apact{right:3px;bottom:3px;width:36px;height:36px}",
     "зуб накрыл"),
    ("место под зуб берётся при наведении", ".gappt[data-hov]:not(.slim) b{padding-right:60px !important}"
     ".gappt[data-hov] .vf-pen{margin-left:9px !important}", "при наведении сдвинулось"),
    ("карточка при наведении выше", ".gappt[data-hov]{padding-bottom:9px !important;min-height:70px !important}",
     "при наведении сменились ступень или размер"),
    ("лист бланков: мал, в рамке, срезан, растит строку, нажать некуда",
     ".gappt:not(.slim) b .vf-pen svg{width:14px !important;height:14px !important}.gappt.tiny .vf-pen{box-shadow:0 0 0 1px red}"
     ".gcol .gappt.slim.has-pen:not(.tiny) > b{overflow:hidden !important}.gappt.duo:not(.tiny) .vf-pen{height:17px !important}"
     ".gappt.tiny .vf-pen path:first-child{display:inline !important}.gappt .vf-pen::after{display:none !important}",
     ("вместо 18px", "снова в рамке", "срезан строкой имени", "растит строку имени", "слились", "место нажатия")),
    ("лист бланков на срочной плитке уже порога", ".gcol .gappt.gappt.no-ic > b > .vf-pen{display:inline-flex !important}",
     "знак срочности под меткой"),
    # при «всегда»: там кнопка только уменьшается, и остаток наложения виден лишь стенду
    ("рисунок зуба на листе бланков",
     ".gcol .gappt.gappt.gappt .apact{top:1px !important;bottom:auto !important;right:0 !important;transform:none !important}",
     "рисунок зуба лёг на лист", "base"),
    ("зуб в дорожке вплотную под листом бланков",
     ".gcol[data-lanes] .gappt.gappt.gappt.odo-sm:not(.slim) .apact{width:22px;height:22px;bottom:2px}"
     ".gcol[data-lanes] .gappt.gappt.gappt.odo-sm:not(.slim) .apact svg{width:16px;height:16px}",
     "вплотную к листу бланков", "base"),
    ("плитка Control ниже пола, только когда ряд листается", ".gridcard.rolls .gappt.gctl{max-height:32px !important}",
     "при прокрутке ряда плитка Control ниже", "base"),
)


# правила, к которым пары дописывают поломку (`broken_tree`): `--ready` сверяет их до Edge
PAIR_MARKS = (b'[data-card="time"] .gappt', b".vf-more", b".gcol[data-lanes]", b".has-vf", b".vf-pen",
              b".pen-corner", b".vf-col", b".on-hov")


def stale_marks(bot: pathlib.Path = BOT) -> list[str]:
    """Правила пар, которых нет в стилях дерева `bot`: такая пара отказала бы после прогона дерева."""
    css = bot / "app" / "static" / "css"
    text = b"".join((css / n).read_bytes() for n in ("panel.css", "bundle.css") if (css / n).exists())
    return [m.decode() for m in PAIR_MARKS if m not in text]


def broken_tree(tail: str = _GRID, marker: bytes = b'[data-card="time"] .gappt') -> pathlib.Path:
    """Копия `bot/` с правилом поломки в конце panel.css; нет в стилях `marker` — стенд устарел вместе с CSS."""
    dst = pathlib.Path(tempfile.mkdtemp(prefix="dp_cardfit_")) / "bot"
    shutil.copytree(BOT, dst, ignore=shutil.ignore_patterns("__pycache__"))
    css = dst / "app" / "static" / "css"
    if not any(marker in (css / n).read_bytes() for n in ("panel.css", "bundle.css")
               if (css / n).exists()):
        raise SystemExit(f"пара: правила {marker.decode()} нет — стенд устарел вместе с CSS")
    with open(css / "panel.css", "ab") as f:
        f.write(tail.encode("utf-8"))
    return dst


def main(argv: list[str]) -> int:
    if "--ready" in argv:
        stale = stale_marks() if "--pair" in argv else []
        if stale:
            print(f"пара: правил {', '.join(stale)} нет — стенд устарел вместе с CSS")
            return 2
        print("условия стенда сошлись" + (": правила пар на месте" if "--pair" in argv else ""))
        return 0
    problems = run(None, "дерево")
    print(f"\n{'0 расхождений' if not problems else f'{len(problems)} расхождений'}: "
          f"карточка влезает в блок в обоих видах" + ("" if not problems else " — НЕТ"))
    if "--pair" not in argv:
        return 1 if problems else 0
    copy = broken_tree()
    try:
        broken = run(copy, "сетка", "base")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    seen = bool(broken)
    print(f"пара: раскладка сеткой {'видна (красное)' if seen else 'НЕ ВИДНА — стенд слеп'}")
    copy = broken_tree(_NO_MORE, b".vf-more")
    try:
        cols = run(copy, "без +N", "base")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    # красное — именно утверждением 10, а не случайным соседом
    seen_cols = any("срезана краем" in p or "переполнен" in p for p in cols)
    print(f"пара: факты без «+N» {'видны (красное)' if seen_cols else 'НЕ ВИДНЫ — стенд слеп'}")
    copy = broken_tree(_NO_LANE_ODO, b".gcol[data-lanes]")
    try:
        odo = run(copy, "без зуба", "base")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    seen_odo = any("нет кнопки зуба в дорожке" in p for p in odo)
    print(f"пара: дорожка без зуба {'видна (красное)' if seen_odo else 'НЕ ВИДНА — стенд слеп'}")
    copy = broken_tree(_PAD_COL, b".has-vf")
    try:
        pad = run(copy, "отступ 67%", "base")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    seen_pad = any("имя стёрто" in p for p in pad)
    print(f"пара: отступ головы от колонки {'виден (красное)' if seen_pad else 'НЕ ВИДЕН — стенд слеп'}")
    copy = broken_tree(_PEN_TINY, b".vf-pen")
    try:
        pen = run(copy, "без листа", "base")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    # и на главной: там бланки едут блоком канвы, не фактами дня врача
    seen_pen = all(any(w in p and (not main or " главная: " in p) for p in pen)
                   for w in ("лист бланков не виден", "лист бланков не своим цветом") for main in (False, True))
    print(f"пара: лист бланков на tiny и его цвет {'видны (красное)' if seen_pen else 'НЕ ВИДНЫ — стенд слеп'}")
    copy = broken_tree(_PEN_CORNER, b".pen-corner")
    try:
        corner = run(copy, "без метки", "base")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    # Control micro на главной уходит в угол всегда — пропажа обязана быть видна там
    seen_corner = any("лист бланков не виден (метка в углу)" in p and " Control: " in p for p in corner)
    print(f"пара: метка в углу снята {'видна (красное)' if seen_corner else 'НЕ ВИДНА — стенд слеп'}")
    copy = broken_tree(_PEN_INLINE, b".pen-corner")
    try:
        inline = run(copy, "метка в строке", "base")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    seen_inline = any("нужна метка в углу" in p or "лист бланков за краем блока" in p for p in inline)
    print(f"пара: лист бланков в строке вместо метки {'виден (красное)' if seen_inline else 'НЕ ВИДЕН — стенд слеп'}")
    copy = broken_tree(_TIPS_OFF, b".vf-col")
    try:
        tips = run(copy, "поток без мыши", "base")
    finally:
        shutil.rmtree(copy.parent, ignore_errors=True)
    seen_tips = all(any(f"«{k}» (поток" in p and "подсказка блока" in p for p in tips) for k in TIP_KINDS)
    print(f"пара: подсказки строк потока под блоком {'видны (красное)' if seen_tips else 'НЕ ВИДНЫ — стенд слеп'}")
    seen_odo_all = True
    for name, tail, word, *part in _ODO_PAIRS:
        copy = broken_tree("\n" + tail + "\n", b".on-hov")
        try:
            got = run(copy, name, *(part or ["odo"]))
        finally:
            shutil.rmtree(copy.parent, ignore_errors=True)
        hit = all(any(w in p for p in got) for w in ((word,) if isinstance(word, str) else word))
        seen_odo_all = seen_odo_all and hit
        print(f"пара: {name} — {'видно (красное)' if hit else 'НЕ ВИДНО — стенд слеп'}")
    return 1 if problems or not (seen_odo_all and seen and seen_cols and seen_odo and seen_pad and seen_pen and seen_corner
                                 and seen_inline and seen_tips) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
