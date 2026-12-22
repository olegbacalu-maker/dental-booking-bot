/* Шапка вне прокрутки (иначе не липла бы к окну) и едет за телом; сдвинул её сам браузер — тело едет туда же. Позиция —
   ключ первого видимого врача, не номер: конверт, выбор и ширина меняют номер, а врач остаётся; в канал она не едет. */
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type RefObject } from 'react'
import { motionOk } from '../../utils/motion'
import { clinicNow, clinicTz, COL_MIN, COLS_MAX } from './dashFx'

export interface Row {
  /** сколько колонок видно */
  k: number
  /** ширина колонки в ряду с прокруткой; 0 — прокрутки нет, колонки делят ширину как раньше */
  colw: number
}

const FIT: Row = { k: 0, colw: 0 }

/** Ряд на ширину `area` (px): `n` работающих, `s` полос неработающих шириной `strip`; `gap` — промежуток, `cap` — потолок. */
export function rowOf(area: number, n: number, gap: number, s = 0, strip = 0, cap = COLS_MAX): Row {
  if (area <= 0) return FIT
  const k = Math.max(1, Math.min(cap, Math.floor((area + gap) / (COL_MIN + gap))))
  /* полосы тоже отнимают ширину: четверо работающих при дюжине выходных не сжимаются уже COL_MIN */
  if (n <= k && (s === 0 || (area - s * (strip + gap) - (n - 1) * gap) / n >= COL_MIN)) return FIT
  return { k, colw: (area - (k - 1) * gap) / k }
}

/** Потолок ряда: выбор клиники `<html data-cols>` (Setări › Aspectul clinicii), «auto» и прежний сервер — `COLS_MAX`. */
export function useRowCap(): number {
  return useSyncExternalStore(onCap, capOf)
}

function capOf(): number {
  const v = Number(document.documentElement.dataset.cols)
  return Number.isInteger(v) && v > 0 ? v : COLS_MAX
}

function onCap(changed: () => void): () => void {
  const mo = new MutationObserver(changed)
  mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-cols'] })
  return () => mo.disconnect()
}

/** Наибольший номер первого видимого: дальше справа пусто. */
export function lastFirst(n: number, k: number): number {
  return Math.max(0, n - k)
}

/** Сдвиг ряда, при котором первым стоит `i`-й работающий. */
export function leftOf(i: number, colw: number, gap: number): number {
  return i * (colw + gap)
}

/** Первый видимый по сдвигу: ближайшая остановка. Полосы неработающих в конце номера не дают. */
export function firstAt(left: number, colw: number, gap: number, n: number, k: number): number {
  const step = colw + gap
  if (step <= 0) return 0
  return Math.max(0, Math.min(lastFirst(n, k), Math.round(left / step)))
}

/** Сдвиг, у которого ряд кончается: полосы неработающих правее последнего экрана работающих — ещё одна остановка. */
export function endOf(max: number, colw: number, gap: number, n: number, k: number): number {
  return Math.max(max, leftOf(lastFirst(n, k), colw, gap))
}

/** Последняя остановка: `lastFirst` или, если за ней ещё полосы, — конец ряда. */
export function lastStop(max: number, colw: number, gap: number, n: number, k: number): number {
  const lf = lastFirst(n, k)
  return endOf(max, colw, gap, n, k) > leftOf(lf, colw, gap) + 1 ? lf + 1 : lf
}

/** Первый видимый у конца ряда — той же ближайшей остановкой, но без предела `lastFirst`: полосы шириной `strip` сдвигают
 *  за левый край и работающих последнего экрана; ушли все — номер первой видимой полосы. */
export function firstAtEnd(left: number, colw: number, gap: number, n: number, strip: number): number {
  const over = left - leftOf(n, colw, gap)
  return over > 0 ? n + Math.round(over / (strip + gap)) : Math.round(left / (colw + gap))
}

/** Остановка по сдвигу `left`; `max` — наибольший сдвиг прокрутки. */
export function stopAt(left: number, max: number, colw: number, gap: number, n: number, k: number): number {
  const last = lastStop(max, colw, gap, n, k)
  return last > lastFirst(n, k) && left >= max - 1 ? last : firstAt(left, colw, gap, n, k)
}

/** Сдвиг остановки `s`. */
export function stopLeft(s: number, max: number, colw: number, gap: number, n: number, k: number): number {
  return s > lastFirst(n, k) ? endOf(max, colw, gap, n, k) : leftOf(s, colw, gap)
}

/** Первый видимый по ключу памяти; врача нет среди работающих этого дня — с первого. */
export function firstOf(keys: readonly string[], key: string | null, k: number): number {
  const i = key === null ? -1 : keys.indexOf(key)
  return i < 0 ? 0 : Math.min(i, lastFirst(keys.length, k))
}

/** Номера видимых для счётчика «Medici 3–6 din 8», с единицы; полосы в конце — когда ряд дошёл до конца. */
export function shownRange(first: number, k: number, n: number, total: number, end: boolean): [number, number] {
  return [first + 1, end ? total : Math.min(first + k, n)]
}

/** Первый работающий, чья колонка при сдвиге `left` на экране целиком. */
export function wholeFrom(left: number, colw: number, gap: number): number {
  return Math.ceil((left - 1) / (colw + gap))
}

/** Остановка, при которой врач `i` (работающие, за ними полосы) виден: за правым краем встаёт последним, за левым
 *  или урезанный у конца ряда — первым, видимый — на месте, полоса неработающего — конец ряда. */
export function edgeStop(i: number, at: number, k: number, n: number, last: number, whole = at): number {
  if (i >= n) return last
  const lf = lastFirst(n, k)
  const first = Math.min(at, lf)
  if (i < first) return i
  if (at > first && i < whole) return Math.min(i, lf)
  if (i >= first + k) return i - k + 1
  return at
}

/** Остановка, на которой видно то, к чему браузер сам сдвинул шапку с `from` до `left`: открывшееся с этой стороны
 *  остаётся на экране и когда он подвёл к краю, и когда поставил в середину; при одной колонке — ближайшая. */
export function stopToward(left: number, from: number, colw: number, gap: number, k: number): number {
  const s = left / (colw + gap)
  return k === 1 ? Math.round(s) : left > from ? Math.ceil(s - 0.01) : Math.floor(s + 0.01)
}

/** Ряд лиц шапки (`.drow` в app.css): лицо и «+N» по 30 px через 8, черта перед неработающими 1 px, поля 16 и 4. */
const FACE_W = 30
const FACE_GAP = 8
const SEP_W = 1
const ROW_PAD = 20

/** Какие лица видны: работающие `from…to-1` и первые `greys` неработающих; остальные — в «+N». */
export interface Faces { from: number; to: number; greys: number }

function rowWidth(items: number, sep: boolean): number {
  return ROW_PAD + items * FACE_W + (items - 1) * FACE_GAP + (sep ? SEP_W + FACE_GAP : 0)
}

/** Окно лиц длины `w` с рамкой `first…first+k-1` внутри: окна идут страницами, чтобы щелчок внутри окна его не двигал. */
function pageOf(first: number, w: number, k: number, n: number): number {
  const p = w - k + 1
  return Math.max(0, Math.min(n - w, Math.floor(first / p) * p))
}

/** Сколько лиц влезает в `avail` px: сперва в «+N» уходят неработающие, потом работающие, видимые на экране — никогда. */
export function fitFaces(avail: number, n: number, s: number, first: number, k: number): Faces {
  if (avail <= 0 || rowWidth(n + s, s > 0) <= avail) return { from: 0, to: n, greys: s }
  for (let g = s - 1; g >= 0; g--) if (rowWidth(n + g + 1, g > 0) <= avail) return { from: 0, to: n, greys: g }
  const kk = Math.max(1, Math.min(k, n))
  for (let w = n - 1; w > kk; w--) {
    const from = pageOf(first, w, kk, n)
    const chips = (from > 0 ? 1 : 0) + (from + w < n || s > 0 ? 1 : 0)
    if (rowWidth(w + chips, false) <= avail) return { from, to: from + w, greys: 0 }
  }
  const from = Math.max(0, Math.min(first, n - kk))
  return { from, to: from + kk, greys: 0 }
}

/* память позиции — на окно программы: после перезапуска ряд снова с первого; у главной ещё и каждое утро */
const memory = new Map<string, { key: string; day: string }>()

/** Ключ первого видимого врача ряда `row`; у ряда главной (`day` — день клиники) — только сегодняшний. */
export function recall(row: string, day = ''): string | null {
  const m = memory.get(row)
  return m && m.day === day ? m.key : null
}

export function remember(row: string, key: string, day = ''): void {
  memory.set(row, { key, day })
}

/** Для проверок: окно программы заново. */
export function forgetRows(): void {
  memory.clear()
}

/** Ряд главной помнит позицию только до конца дня клиники. */
function stampOf(row: string): string {
  return row === 'dash' ? clinicNow(clinicTz(), new Date()).day : ''
}

export interface DocRow {
  row: Row
  /** номер первого видимого; у конца ряда за полосами — и не меньше числа работающих, когда на экране одни полосы */
  first: number
  /** остановка ряда и последняя из них: за последним экраном работающих может быть ещё конец с полосами */
  at: number
  last: number
  /** первый работающий, видимый целиком: у конца ряда за полосами он правее остановки */
  whole: number
  /** ряд дошёл до конца: видны и полосы неработающих */
  end: boolean
  /** сдвинуть ряд на `d` остановок (стрелка, перенос через край) */
  step: (d: number) => void
  /** поставить ряд на остановку `i` (полоса внизу); `now` — без плавности, пока ползунок в руке */
  go: (i: number, now?: boolean) => void
}

function gapOf(el: HTMLElement): number {
  return parseFloat(getComputedStyle(el).columnGap) || 0
}

function maxOf(el: HTMLElement): number {
  return el.scrollWidth - el.clientWidth
}

/** Шапка едет за телом. `laid` — куда она встала на самом деле: сдвиг, отличный от него, сделали не мы. */
function follow(el: HTMLElement, head: HTMLElement | null, laid: { current: number }): void {
  if (!head) return
  head.scrollLeft = el.scrollLeft
  laid.current = head.scrollLeft
}

function place(el: HTMLElement, head: HTMLElement | null, laid: { current: number }, left: number): void {
  el.scrollLeft = left
  follow(el, head, laid)
}

function slide(el: HTMLElement, left: number, now: boolean): void {
  if (typeof el.scrollTo === 'function') el.scrollTo({ left, behavior: !now && motionOk() ? 'smooth' : 'auto' })
  else el.scrollLeft = left
}

function stripOf(el: HTMLElement): number {
  return el.querySelector<HTMLElement>(':scope > .strip')?.offsetWidth ?? 0
}

interface Pos { first: number; at: number; last: number; whole: number; end: boolean }

const START: Pos = { first: 0, at: 0, last: 0, whole: 0, end: false }

function posOf(el: HTMLElement, r: Row, n: number): Pos {
  const gap = gapOf(el), max = maxOf(el)
  const at = stopAt(el.scrollLeft, max, r.colw, gap, n, r.k)
  const end = el.scrollLeft >= endOf(max, r.colw, gap, n, r.k) - 1
  return { first: end ? firstAtEnd(el.scrollLeft, r.colw, gap, n, stripOf(el)) : at, at,
    last: lastStop(max, r.colw, gap, n, r.k), whole: end ? wholeFrom(el.scrollLeft, r.colw, gap) : at, end }
}

/** Ряд на остановку `i`; он уже там — цели нет: события прокрутки не будет, и снять её было бы некому. */
function run(el: HTMLElement, r: Row, n: number, aim: { current: number }, i: number, now = false): void {
  const gap = gapOf(el), max = maxOf(el)
  const to = Math.max(0, Math.min(lastStop(max, r.colw, gap, n, r.k), i))
  const left = stopLeft(to, max, r.colw, gap, n, r.k)
  aim.current = Math.abs(left - el.scrollLeft) < 1 ? -1 : to
  slide(el, left, now)
}

const samePos = (a: Pos, b: Pos) =>
  a.first === b.first && a.at === b.at && a.last === b.last && a.whole === b.whole && a.end === b.end

/** Ряд врачей: `keys` — работающие по порядку, `strips` — полос в конце, `row` — чья память, пусто — без памяти. */
export function useDocRow(scroller: RefObject<HTMLDivElement | null>, head: RefObject<HTMLDivElement | null>,
  keys: readonly string[], strips: number, row: string, cap = COLS_MAX): DocRow {
  const [r, setRow] = useState<Row>(FIT)
  const [pos, setPos] = useState<Pos>(START)
  const n = keys.length
  const seen = useRef<{ r: Row; keys: readonly string[]; row: string }>({ r: FIT, keys: [], row: '' })
  /* цель шага, пока он едет: второе нажатие идёт от неё, а не от того, что успело доехать */
  const aim = useRef(-1)
  const laid = useRef(0)
  useLayoutEffect(() => {
    seen.current = { r, keys, row }
  })

  useLayoutEffect(() => {
    const el = scroller.current
    if (!el) return
    const measure = () => {
      const next = rowOf(el.clientWidth, n, gapOf(el), strips, stripOf(el), cap)
      setRow((was) => (was.k === next.k && Math.abs(was.colw - next.colw) < 0.01 ? was : next))
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    return () => ro.disconnect()
  }, [scroller, n, strips, cap])

  /* по ключу — до отрисовки и только когда ряд правда сменился: живой канал не дёргает ряд каждым опросом */
  const sig = keys.join('\n')
  const { k, colw } = r
  useLayoutEffect(() => {
    const el = scroller.current
    if (!el) return
    const restore = () => {
      const ks = sig ? sig.split('\n') : []
      const i = colw ? firstOf(ks, row ? recall(row, stampOf(row)) : null, k) : 0
      place(el, head.current, laid, colw ? leftOf(i, colw, gapOf(el)) : 0)
      aim.current = -1
      const next = colw ? posOf(el, { k, colw }, ks.length) : START
      setPos((was) => (samePos(was, next) ? was : next))
    }
    restore()
  }, [scroller, head, sig, k, colw, row, strips])

  useEffect(() => {
    const el = scroller.current, top = head.current
    if (!el || !top) return
    const onScroll = () => {
      follow(el, top, laid)
      const { r: cur, keys: ks, row: rk } = seen.current
      if (!cur.colw) return
      const next = posOf(el, cur, ks.length)
      setPos((was) => (samePos(was, next) ? was : next))
      if (aim.current >= 0 && Math.abs(stopLeft(aim.current, maxOf(el), cur.colw, gapOf(el), ks.length, cur.k) - el.scrollLeft) < 1)
        aim.current = -1
      const key = ks[Math.min(next.at, lastFirst(ks.length, cur.k))]
      if (rk && key !== undefined) remember(rk, key, stampOf(rk))
    }
    const settled = () => { aim.current = -1 }
    /* шапку сдвинули не мы: она возвращается к телу до отрисовки, а ряд едет туда, куда её подвинули */
    const onHead = () => {
      const left = top.scrollLeft
      if (left === laid.current) return
      follow(el, top, laid)
      const { r: cur, keys: ks } = seen.current
      if (cur.colw && aim.current < 0) run(el, cur, ks.length, aim, stopToward(left, laid.current, cur.colw, gapOf(el), cur.k))
    }
    /* окно программы теряет фокус, а врач под ним — нет: возврат в окно ряд не двигает */
    let kept: Element | null = null
    const onBlur = () => { kept = document.activeElement }
    /* фокус от нажатия мышью приходит в той же задаче: врач уже под ней, а уехавший ряд увёл бы его из-под отпускания */
    let pressed = false
    const onPress = () => {
      pressed = true
      setTimeout(() => { pressed = false })
    }
    /* фокус приходит раньше, чем браузер сдвинет шапку: остановка — та же, что у щелчка по лицу */
    const onFocus = (e: FocusEvent) => {
      const back = kept === e.target
      kept = null
      if (back || pressed) return
      const { r: cur, keys: ks } = seen.current
      const i = Array.from(top.children).findIndex((c) => e.target instanceof Node && c.contains(e.target))
      if (!cur.colw || i < 0) return
      const { at, last, whole } = posOf(el, cur, ks.length)
      const base = aim.current >= 0 ? aim.current : at
      const to = edgeStop(i, base, cur.k, ks.length, last, aim.current >= 0 ? base : whole)
      if (to !== base) run(el, cur, ks.length, aim, to)
    }
    el.addEventListener('scroll', onScroll, { passive: true })
    el.addEventListener('scrollend', settled)
    top.addEventListener('scroll', onHead, { passive: true })
    top.addEventListener('mousedown', onPress, true)
    top.addEventListener('focusin', onFocus)
    top.addEventListener('focusout', onBlur)
    return () => {
      el.removeEventListener('scroll', onScroll)
      el.removeEventListener('scrollend', settled)
      top.removeEventListener('scroll', onHead)
      top.removeEventListener('mousedown', onPress, true)
      top.removeEventListener('focusin', onFocus)
      top.removeEventListener('focusout', onBlur)
    }
  }, [scroller, head])

  const go = (i: number, now = false) => {
    const el = scroller.current
    const { r: cur, keys: ks } = seen.current
    if (el && cur.colw) run(el, cur, ks.length, aim, i, now)
  }

  const step = (d: number) => {
    const el = scroller.current
    const cur = seen.current.r
    if (!el || !cur.colw) return
    go((aim.current >= 0 ? aim.current : posOf(el, cur, seen.current.keys.length).at) + d)
  }

  const rolls = colw > 0
  return { row: r, first: rolls ? pos.first : 0, at: rolls ? pos.at : 0,
    last: rolls ? pos.last : 0, whole: rolls ? pos.whole : 0, end: rolls && pos.end, step, go }
}
