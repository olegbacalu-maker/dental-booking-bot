import { useCallback, useEffect, useLayoutEffect, useState, useSyncExternalStore } from 'react'
import { FOLD_FREE } from './Fold'

/* Считается в браузере: высоту часа и ступени сжатия решает окно (правило — «влез ли текст», не порог числом);
   линия «сейчас» и минуты ожидания меняются непрерывно — серверная строка меняла бы отпечаток канала. */

/* пол замерен браузером на 1920/1600/1366: ниже блок не вмещает две строки с бейджем — услуга липнет к имени */
export const CELL_MIN = 64
/* потолок: у клиники с коротким днём час раздулся бы до сотен пикселей */
export const CELL_MAX = 96
/** Врачей в ряд — сколько влезает колонок не уже `COL_MIN` (px), но не больше `COLS_MAX` или выбора клиники; остальные — за стрелкой. */
export const COLS_MAX = 5
export const COL_MIN = 200

/**
 * Шаги масштаба сетки: `cell` — высота часа (0 — подгон под окно), `snap` —
 * деление для щелчка и броска, `marks` — шаг подписей в колонке часов.
 * Высоты кратны 12: пять минут — целое число пикселей, линии не дрожат.
 */
export const GRID_ZOOMS = [
  { cell: 0, snap: 15, marks: 0 },
  { cell: 132, snap: 5, marks: 15 },
  { cell: 204, snap: 5, marks: 5 },
] as const

const ZOOM_KEY = 'dp_grid_zoom'

function storedZoom(): number {
  try {
    const z = Number(localStorage.getItem(ZOOM_KEY))
    return z >= 1 && z < GRID_ZOOMS.length ? z : 0
  } catch {
    return 0
  }
}

/** Шаг масштаба с памятью на этом компьютере: удобство места, не данные клиники. */
export function useGridZoom(): [number, (z: number) => void] {
  const [zoom, setZoom] = useState(storedZoom)
  const pick = useCallback((z: number) => {
    const next = Math.max(0, Math.min(GRID_ZOOMS.length - 1, z))
    try {
      if (next) localStorage.setItem(ZOOM_KEY, String(next))
      else localStorage.removeItem(ZOOM_KEY)
    } catch {
      /* приватный режим: просто без памяти */
    }
    setZoom(next)
  }, [])
  return [zoom, pick]
}

/** Высота часа (замеры — у вызывающего); `over` — только если ниже всех кончается сама сетка, иначе дыра под ней. */
export function cellPx(avail: number, hours: number, over = 0): number {
  const n = Math.max(1, hours)
  const c = Math.max(CELL_MIN, Math.min(CELL_MAX, Math.floor(avail / n)))
  return over > 0 ? Math.max(CELL_MIN, c - Math.ceil(over / n)) : c
}

/** С какой минуты ожидание показывается: «пришёл и сразу позвали» — не ожидание, «așteaptă 0 min» — шум. */
export const WAIT_SHOW_MIN = 5
/** С какой минуты ожидание — «засиделся», красным; порог один на повестку, сетку и вкладки потока (`flow.ts`). */
export const WAIT_LONG_MIN = 15

export function waitLabel(since: number, now: number): { text: string; long: boolean } | null {
  const m = Math.max(0, Math.floor((now - since) / 60_000))
  if (m < WAIT_SHOW_MIN) return null
  return { text: `așteaptă ${m} min`, long: m >= WAIT_LONG_MIN }
}

/** Часы клиники сейчас — в поясе клиники, не устройства: через туннель браузер живёт в своём поясе. */
export function clinicNow(tz: string, at: Date): { day: string; hh: number; mm: number } {
  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: tz || undefined, hourCycle: 'h23',
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit',
    }).formatToParts(at)
    const m: Record<string, string> = {}
    for (const p of parts) m[p.type] = p.value
    return { day: `${m.year}-${m.month}-${m.day}`, hh: +(m.hour ?? 0), mm: +(m.minute ?? 0) }
  } catch {
    /* пояс не знаком движку — часы устройства лучше пустоты */
    const p2 = (n: number) => String(n).padStart(2, '0')
    return {
      day: `${at.getFullYear()}-${p2(at.getMonth() + 1)}-${p2(at.getDate())}`,
      hh: at.getHours(), mm: at.getMinutes(),
    }
  }
}

/** Линия «сейчас» в долях ячейки (пиксели — у CSS `--cell`); ряд — по номеру часа: крайние закрытые срезаны. */
export function nowlineRows(
  hours: number[], day: string, at: { day: string; hh: number; mm: number },
): number | null {
  if (day !== at.day) return null
  const row = hours.indexOf(at.hh)
  if (row < 0) return null                       // час вне сетки дня
  return row + at.mm / 60
}

/** Пояс клиники из подвала сайдбара (серверная разметка каркаса). */
export function clinicTz(): string {
  return document.getElementById('sf_clock')?.getAttribute('data-tz') ?? ''
}

/** Тик часов; у линии — 30 с, у ожидания — минута: общий тик гонял бы ожидание вдвое чаще или дёргал линию. */
export function useClockTick(everyMs: number): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), everyMs)
    return () => clearInterval(id)
  }, [everyMs])
  return now
}

/** Фокус на час сетки; занятый целиком (кнопка выключена) — на ближайший свободный час той же колонки, сперва ниже. */
export function focusHour(cell: HTMLElement): void {
  const cells = Array.from(cell.parentElement?.querySelectorAll<HTMLButtonElement>('button.gcell') ?? [])
  const i = cells.findIndex((c) => c === cell)
  const free = (c: HTMLButtonElement) => !c.disabled
  const to = i < 0 || free(cells[i]!) ? cell : cells.slice(i + 1).find(free) ?? cells.slice(0, i).reverse().find(free)
  to?.focus()
}

/** Блок правой колонки свернули или раскрыли: её низ — опора часа. `toggle` не всплывает, а колонка монтируется
 *  позже сетки — слушатель на документе, на спуске. */
export function onFold(rail: React.RefObject<HTMLElement | null>, run: () => void): () => void {
  const on = (e: Event) => {
    if (e.target instanceof Node && rail.current?.contains(e.target)) run()
  }
  document.addEventListener('toggle', on, true)
  document.addEventListener(FOLD_FREE, on, true)
  return () => {
    document.removeEventListener('toggle', on, true)
    document.removeEventListener(FOLD_FREE, on, true)
  }
}

/** Час под окно до низа правой колонки; опоры — до растяжения, от документа, по содержимому рельса: иначе час растёт сам. */
export function useFitGrid(
  body: React.RefObject<HTMLDivElement | null>,
  rail: React.RefObject<HTMLDivElement | null>,
  hours: number,
  fixed = 0,
  keepRef?: React.RefObject<number | null>,
  refit?: unknown,
  foot = false,
): void {
  /* слой раскладки — час встаёт до первой отрисовки; результат — в CSS-переменную, а не в состояние:
     иначе лишний рендер на каждый resize */
  useLayoutEffect(() => {
    const fit = () => {
      const gb = body.current
      if (!gb || hours < 1) return
      if (fixed) { gb.style.setProperty('--cell', `${fixed}px`); return }
      gb.style.setProperty('--cell', `${CELL_MIN}px`)
      const sy = window.scrollY
      const top0 = gb.getBoundingClientRect().top + sy
      const last = rail.current?.lastElementChild ?? rail.current
      const railEnd = last ? last.getBoundingClientRect().bottom + sy : 0
      const bar = foot ? gb.parentElement?.querySelector<HTMLElement>(':scope > .grow-bar')?.offsetHeight ?? 0 : 0
      const avail = Math.max(window.innerHeight - top0 - 24, railEnd - top0) - bar
      gb.style.setProperty('--cell', `${cellPx(avail, hours)}px`)
      /* ужимать час имеет смысл, только если страницу распирает САМА сетка */
      const railLower = rail.current
        && rail.current.getBoundingClientRect().bottom > gb.getBoundingClientRect().bottom
      const over = railLower ? 0 : document.documentElement.scrollHeight - window.innerHeight
      gb.style.setProperty('--cell', `${cellPx(avail, hours, over)}px`)
    }
    fit()
    /* смена масштаба или режима: час, стоявший посреди окна, остаётся посреди окна */
    const gb = body.current
    if (gb && keepRef && keepRef.current !== null) {
      const r = gb.getBoundingClientRect()
      window.scrollBy(0, r.top + keepRef.current * r.height - window.innerHeight / 2)
      keepRef.current = null
    }
    window.addEventListener('resize', fit)
    const off = onFold(rail, fit)
    return () => {
      window.removeEventListener('resize', fit)
      off()
    }
  }, [body, rail, hours, fixed, keepRef, refit, foot])
}

/** Вид карточки `<html data-card>` — подпиской: голову чужого адреса оболочка кладёт после перемера ступеней. */
export function useCardView(): string {
  return useSyncExternalStore(onCardView, cardView)
}

function cardView(): string {
  return document.documentElement.dataset.card ?? ''
}

function onCardView(changed: () => void): () => void {
  const mo = new MutationObserver(changed)
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-card'] })
  return () => mo.disconnect()
}

export type OdoMode = 'on' | 'hover' | 'off'

/** Навести нечем или есть сенсор: кнопка «при наведении» видна всегда. ПК с мышью и сенсором отвечает `hover: hover`. */
export const NO_HOVER = '(hover: none), (any-pointer: coarse)'

/** Вид кнопки одонтограммы: выбор клиники `<html data-odo>` и устройство — подпиской, они меняются без новой модели. */
export function useOdoButton(): OdoMode {
  return useSyncExternalStore(onOdo, odoMode)
}

function noHover(): MediaQueryList | null {
  return typeof window.matchMedia === 'function' ? window.matchMedia(NO_HOVER) : null
}

/* документ без атрибута (прежний сервер) рисует кнопку всегда */
function odoMode(): OdoMode {
  const v = document.documentElement.dataset.odo
  if (v === 'off') return 'off'
  return v === 'hover' && !noHover()?.matches ? 'hover' : 'on'
}

function onOdo(changed: () => void): () => void {
  const mo = new MutationObserver(changed)
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-odo'] })
  const mq = noHover()
  mq?.addEventListener('change', changed)
  return () => {
    mo.disconnect()
    mq?.removeEventListener('change', changed)
  }
}

/** Уже этой ширины (px) блок кнопку зуба не рисует: зуб в правом нижнем углу
 *  накрыл бы строку услуги и слово статуса. Замер `card_fit` на 1366: блок 86px
 *  (два кабинета и полоса Control) — накрывает, 108px (два кабинета) — нет. */
export const THIN_W = 96
/** Уже этой ширины (px) плитка не рисует ни зуба, ни листа бланков: значок — в полный рост или никак. */
export const ICON_W = 120

/** Уже этой ширины (px) статус «a venit», «în cabinet» на плитке — точкой, а не словом. */
export const STAT_W = 150
/** Уже этой ширины (px) у времени остаётся только начало. */
export const TIME_W = 130

/** Уже этой ширины (px) карточка несёт факты полосой: справа от головы потоку не осталось бы колонки. */
export const VF_FLOW_W = 480
const VF_LEGIBLE = 24

/** Ступени сжатия блока мимо React (classList): всё, что меняет className без новой модели, — в зависимостях. */
export function useFitAppts(
  body: React.RefObject<HTMLDivElement | null>, tick: number, deps: unknown, view = '',
  marks: unknown = null, marks2: unknown = null, zoom = 0, marks3: unknown = null, odo: OdoMode = 'on', refit: unknown = null,
  size = '',
): void {
  useLayoutEffect(() => {
    const gb = body.current
    if (!gb) return
    for (const a of gb.querySelectorAll<HTMLElement>('.gappt')) {
      a.classList.remove('ck-low')
      fitOne(a, odo)
      /* галочке не нашлось места после времени: нижняя строка — только если там она видна и плитка не теряет ни
         ступени, ни зуба; иначе завершённый узнаётся по серой плитке */
      if (checkLost(a)) {
        const [step, tooth] = fitDepth(a)
        a.classList.add('ck-low')
        fitOne(a, odo)
        const [step2, tooth2] = fitDepth(a)
        if (checkLost(a) || step2 > step || tooth2 > tooth) {
          a.classList.remove('ck-low')
          fitOne(a, odo)
        }
      }
    }
  }, [body, tick, deps, view, marks, marks2, zoom, marks3, odo, refit, size])
}

function fitOne(a: HTMLElement, odo: OdoMode): void {
  /* блок уже кнопки зуба с полями зуб не рисует — закрыл бы весь блок; ставится ДО замера, чтобы место ушло тексту.
     jsdom ширины не знает (0) — там ступени нет */
  const noIc = a.clientWidth > 0 && a.clientWidth < ICON_W
  a.classList.toggle('no-ic', noIc)
  /* место под лист бланков (`has-pen`) в узкой плитке отдаётся имени; шире — возвращается по самому листу */
  a.classList.toggle('has-pen', !noIc && !!a.querySelector(':scope > b > .vf-pen'))
  a.classList.toggle('thin', a.clientWidth > 0 && a.clientWidth < THIN_W)
  a.classList.toggle('st-dot', a.clientWidth > 0 && a.clientWidth < STAT_W)
  a.classList.toggle('t-short', a.clientWidth > 0 && a.clientWidth < TIME_W)
  a.classList.toggle('vf-strip', a.classList.contains('has-vf') && a.offsetWidth > 0 && a.offsetWidth < VF_FLOW_W)
  a.classList.remove('odo-sm')
  a.classList.toggle('odo-free', odo !== 'on' || noIc)
  fitSteps(a)
  for (const step of noIc ? [] : odo === 'hover' ? ODO_STEPS : odo === 'on' ? [ODO_SMALL] : []) {
    if (!toothCovers(a, odo === 'on')) break
    step(a.classList)
    fitSteps(a)
  }
  if (statCut(a)) a.classList.add('st-dot')
  if (!a.classList.contains('t-short') && timeEndYields(a)) a.classList.add('t-short')
}

function fitSteps(a: HTMLElement): void {
  const over = () => a.scrollHeight > a.clientHeight
  a.classList.remove('slim', 'duo', 'tiny', 'micro', 'bare')
  /* ступень — как без листа бланков в строке: иначе она зависела бы от прошлого замера и прыгала на опросе */
  a.classList.toggle('pen-corner', a.classList.contains('has-pen'))
  if (over()) a.classList.add('slim', 'duo')
  if (over()) a.classList.remove('duo')
  if (over()) a.classList.add('tiny')
  if (over()) a.classList.add('micro')
  if (over()) a.classList.add('bare')
  fitPen(a)
  fitFacts(a)
}

const ODO_SMALL = (c: DOMTokenList) => c.add('odo-sm')
/** Кнопка «при наведении» легла бы на занятое место: держать его под неё, как у «всегда»; уменьшить; не рисовать. */
const ODO_STEPS: ((c: DOMTokenList) => void)[] = [
  (c) => c.remove('odo-free'), ODO_SMALL, (c) => c.add('thin', 'odo-free'),
]

/** Что всплывшая кнопка зуба накрыть не вправе: лист бланков, слово и значок статуса, предупреждения и «+N». */
const ODO_CLEAR = '.vf-pen, .stat, .gck, .chip, .stt, .vf-chip, .vf-more, .vf-doc'

/** Слово статуса урезано или вытеснено из строки: тогда — точкой, обрубка слова не бывает ни на какой ширине. */
export function statCut(a: HTMLElement): boolean {
  const st = a.querySelector<HTMLElement>(':scope > .gl1 > .stat')
  if (!st || !st.offsetWidth || a.classList.contains('st-dot')) return false
  if (st.scrollWidth > st.clientWidth + 1) return true
  const r = st.getBoundingClientRect()
  const g = st.parentElement!.getBoundingClientRect()
  return g.width > 0 && (r.right > g.right + 0.5 || r.top >= g.bottom - 0.5)
}

/** Конец интервала времени уходит раньше фамилии и знака статуса: им в строке не хватило места. */
export function timeEndYields(a: HTMLElement): boolean {
  if (!a.querySelector<HTMLElement>(':scope > .gl1 .gte')?.offsetWidth) return false
  const b = a.querySelector<HTMLElement>(':scope > b')
  if (b && b.offsetWidth < PEN_NAME_MIN && b.scrollWidth > b.clientWidth + 1) return true
  const sg = a.querySelector<HTMLElement>(':scope > .gl1 > .gck, :scope.st-dot > .gl1 > .stat')
  if (!sg?.offsetWidth) return false
  const r = sg.getBoundingClientRect()
  const ar = a.getBoundingClientRect()
  const g = sg.parentElement!.getBoundingClientRect()
  const edge = ar.right - parseFloat(getComputedStyle(a).paddingRight || '0')
  return r.right > edge + 0.5 || (g.width > 0 && r.top >= g.bottom - 0.5)
}

/** Галочки завершённого не видно там, где она стоит: её съело многоточие строки услуги или перенос строки интервала. */
export function checkLost(a: HTMLElement): boolean {
  const ck = Array.from(a.querySelectorAll<HTMLElement>(':scope > .gl1 > .gck, :scope > small .gt > .gck'))
    .find((e) => e.offsetWidth > 0)
  if (!ck) return false
  const line = ck.closest<HTMLElement>('.gl1, small')!
  const g = line.getBoundingClientRect()
  if (!g.width) return false
  const cs = getComputedStyle(line)
  /* многоточие встаёт в конец строки и прячет значок, чьё поле на него легло; само оно не шире кегля */
  const ell = cs.textOverflow === 'ellipsis' && line.scrollWidth > line.clientWidth + 1 ? parseFloat(cs.fontSize) || 0 : 0
  const r = ck.getBoundingClientRect()
  const right = r.right + (parseFloat(getComputedStyle(ck).marginRight) || 0)
  return right > g.right - (parseFloat(cs.paddingRight) || 0) - ell + 0.5 || r.top >= g.bottom - 0.5
}

/** Глубина сжатия плитки: ступень (полный 0 … пустой 5) и зуб (полный 0, малый 1, нет 2). */
function fitDepth(a: HTMLElement): [number, number] {
  const c = a.classList
  const step = c.contains('bare') ? 5 : c.contains('micro') ? 4 : c.contains('tiny') ? 3
    : c.contains('slim') ? (c.contains('duo') ? 1 : 2) : 0
  return [step, c.contains('thin') || c.contains('no-ic') ? 2 : c.contains('odo-sm') ? 1 : 0]
}

/** Ближе этого (px) рисунок зуба к листу бланков не стоит: два значка сливаются в один. */
const ODO_GAP = 3

/** Ляжет ли кнопка зуба на занятое место; решается замером до наведения — при наведении не сдвигается ничего.
 *  Видимая всегда стоит без фона: в счёт только рисунок зуба у листа бланков (`drawn`). */
export function toothCovers(a: HTMLElement, drawn = false): boolean {
  const t = a.querySelector(`:scope > .apact${drawn ? ' svg' : ''}`)?.getBoundingClientRect()
  if (!t?.width) return false
  const gap = drawn ? ODO_GAP : 0
  return Array.from(a.querySelectorAll(drawn ? '.vf-pen' : ODO_CLEAR)).some((e) => {
    const r = e.getBoundingClientRect()
    return r.width > 0 && r.right + gap > t.left && r.left - gap < t.right && r.bottom + gap > t.top && r.top - gap < t.bottom
  })
}

/** Имени рядом с листом бланков остаётся меньше этого (px) — лист уходит меткой в угол плитки. */
export const PEN_NAME_MIN = 20

/** Лист бланков: в строке имени, пока имени хватает места и ступень та же, иначе меткой в углу (`pen-corner`). */
export function fitPen(a: HTMLElement): void {
  a.classList.remove('pen-corner')
  const b = a.querySelector<HTMLElement>(':scope > b')
  const pen = b?.querySelector<HTMLElement>(':scope > .vf-pen')
  if (!b || !pen || !a.clientWidth || a.classList.contains('bare') || a.classList.contains('no-ic')) return
  const nm = b.querySelector<HTMLElement>(':scope > .vf-nm')
  const br = b.getBoundingClientRect()
  const nr = nm?.getBoundingClientRect()
  /* короткое имя целиком — не урезано, даже если уже порога */
  const cut = !!nm && !!nr && nm.scrollWidth > nm.clientWidth + 1 && Math.min(nr.right, br.right) - nr.left < PEN_NAME_MIN
  if (cut || a.scrollHeight > a.clientHeight
    || pen.getBoundingClientRect().right > Math.min(br.right, a.getBoundingClientRect().right) + 0.5) {
    a.classList.add('pen-corner')
  }
}

/** Факты (`FactCols`, `FactStrip`): лишнее прячется с конца в «+N»; мерить после ступени, у каждого списка. */
export function fitFacts(a: HTMLElement): void {
  for (const col of a.querySelectorAll<HTMLElement>('.vf-col, .vf-sl')) {
    const more = col.querySelector<HTMLElement>(':scope > .vf-more')
    if (!more) continue
    more.classList.remove('on')
    more.textContent = ''
    more.removeAttribute('title')
    col.classList.remove('vf-off')
    const kids = Array.from(col.children).filter((e): e is HTMLElement => e !== more)
    for (const k of kids) k.classList.remove('vf-cut', 'vf-shrink')
    const items = kids.filter((k) => getComputedStyle(k).display !== 'none')
    const over = () => col.scrollHeight > col.clientHeight + 0.5
      || col.scrollWidth > col.clientWidth + 0.5
    if (!over()) continue
    more.classList.add('on')
    const cut: string[] = []
    for (let i = items.length - 1; i > 0 && over(); i--) {
      const it = items[i]!
      it.classList.add('vf-cut')
      cut.unshift(it.title || (it.textContent ?? '').trim())
      more.textContent = `+${cut.length}`
    }
    if (!cut.length) more.classList.remove('on')
    else more.title = cut.join('\n')
    const first = items[0]
    if (!first || !over()) continue
    first.classList.add('vf-shrink')
    if (!col.classList.contains('vf-sl') || (!over() && first.clientWidth >= VF_LEGIBLE)) continue
    /* первая строка сжимается, а не режется; полосе и это не по силам — всё в «+N», иначе предупреждение пропало бы */
    first.classList.replace('vf-shrink', 'vf-cut')
    cut.unshift(first.title || (first.textContent ?? '').trim())
    more.classList.add('on')
    more.textContent = `+${cut.length}`
    more.title = cut.join('\n')
    if (over()) col.classList.add('vf-off')
  }
}
