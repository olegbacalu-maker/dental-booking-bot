import { afterEach, describe, expect, it } from 'vitest'
import { COL_MIN, COLS_MAX } from './dashFx'
import {
  edgeStop, endOf, firstAt, firstAtEnd, firstOf, fitFaces, forgetRows, lastFirst, lastStop, leftOf, recall, remember, rowOf, shownRange,
  stopAt, stopLeft, stopToward, wholeFrom,
} from './docScroll'

/* Ряд врачей: сколько видно, ключ первого видимого ↔ сдвиг ряда, счётчик, память. Ширины рядов — замер стенда сессии
   25 при 8 и 15 врачах: главная 1366 — 838 px, «Programări» 1366 — 1194, главная 1920 — 1234, «Programări» 1920 — 1589. */

const GAP = 6

afterEach(() => forgetRows())

describe('docScroll — сколько врачей в ряд', () => {
  it('все влезают — прокрутки нет, колонки делят ширину как раньше', () => {
    expect(rowOf(838, 4, GAP)).toEqual({ k: 0, colw: 0 })
    expect(rowOf(1589, 5, GAP)).toEqual({ k: 0, colw: 0 })
    expect(rowOf(0, 15, GAP)).toEqual({ k: 0, colw: 0 })
  })

  it('1366: главная — 4, «Programări» — 5; 1920 — потолок 5; колонка не уже COL_MIN', () => {
    expect(rowOf(838, 7, GAP)).toEqual({ k: 4, colw: 205 })
    expect(rowOf(1194, 14, GAP)).toEqual({ k: 5, colw: 234 })
    expect(rowOf(1234, 7, GAP).k).toBe(COLS_MAX)
    expect(rowOf(1589, 14, GAP)).toEqual({ k: 5, colw: 313 })
    for (const area of [400, 838, 1000, 1194]) expect(rowOf(area, 20, GAP).colw).toBeGreaterThanOrEqual(COL_MIN)
  })

  it('выбор клиники — потолок вместо COLS_MAX; промежутки тоже ширина: колонка не уже COL_MIN и при шести', () => {
    expect(rowOf(838, 7, GAP, 0, 0, 3)).toEqual({ k: 3, colw: (838 - 2 * GAP) / 3 })
    expect(rowOf(1234, 7, GAP, 0, 0, 6)).toEqual({ k: 6, colw: (1234 - 5 * GAP) / 6 })
    expect(rowOf(838, 7, GAP, 0, 0, 6)).toEqual({ k: 4, colw: 205 })
    expect(rowOf(1194, 7, GAP, 0, 0, 6)).toEqual({ k: 5, colw: 234 })
    expect(rowOf(1228, 7, GAP, 0, 0, 6).k).toBe(5)
    for (const area of [400, 838, 1000, 1194, 1228, 1230, 1234, 1589]) {
      for (const cap of [3, 4, 5, 6]) expect(rowOf(area, 20, GAP, 0, 0, cap).colw).toBeGreaterThanOrEqual(COL_MIN)
    }
    /* все при выборе влезают — прокрутки нет, как при «Automat» */
    expect(rowOf(838, 3, GAP, 0, 0, 3)).toEqual({ k: 0, colw: 0 })
  })

  it('окно уже одной колонки — одна колонка во всю ширину', () => {
    expect(rowOf(150, 3, GAP)).toEqual({ k: 1, colw: 150 })
  })

  it('полосы неработающих отнимают ширину: работающие не сжимаются уже COL_MIN, ряд тогда прокручивается', () => {
    expect(rowOf(1194, 5, GAP, 1, 36)).toEqual({ k: 0, colw: 0 })
    expect(rowOf(838, 2, GAP, 8, 36)).toEqual({ k: 0, colw: 0 })
    /* главная 1366: четверо и один выходной — колонки 194 px, уже COL_MIN */
    expect(rowOf(838, 4, GAP, 1, 36)).toEqual({ k: 4, colw: 205 })
    expect(rowOf(838, 4, GAP, 11, 36)).toEqual({ k: 4, colw: 205 })
    expect(rowOf(838, 2, GAP, 12, 36)).toEqual({ k: 4, colw: 205 })
  })
})

describe('docScroll — первый видимый и сдвиг ряда', () => {
  it('сдвиг ↔ номер в обе стороны; между остановками — ближайшая', () => {
    for (let i = 0; i <= lastFirst(8, 4); i++) expect(firstAt(leftOf(i, 205, GAP), 205, GAP, 8, 4)).toBe(i)
    expect(firstAt(leftOf(2, 205, GAP) + 90, 205, GAP, 8, 4)).toBe(2)
    expect(firstAt(leftOf(2, 205, GAP) + 120, 205, GAP, 8, 4)).toBe(3)
  })

  it('за последней остановкой — полосы неработающих: номер не уходит дальше последнего экрана', () => {
    expect(lastFirst(8, 4)).toBe(4)
    expect(firstAt(leftOf(4, 205, GAP) + 42, 205, GAP, 8, 4)).toBe(4)
    expect(firstAt(99999, 205, GAP, 8, 4)).toBe(4)
  })

  it('ключ памяти: тот же врач первым, где бы он ни стоял; пропал из дня — с первого; у конца — последний экран', () => {
    const keys = ['k:a', 'k:b', 'k:c', 'k:d', 'k:e', 'k:f', 'k:g']
    expect(firstOf(keys, 'k:c', 4)).toBe(2)
    expect(firstOf(['k:new', ...keys], 'k:c', 4)).toBe(3)
    expect(firstOf(keys.filter((k) => k !== 'k:c'), 'k:c', 4)).toBe(0)
    expect(firstOf(keys, 'k:g', 4)).toBe(3)
    expect(firstOf(keys, null, 4)).toBe(0)
  })

  it('счётчик: номера с единицы; полосы неработающих — когда ряд дошёл до конца', () => {
    expect(shownRange(0, 4, 7, 8, false)).toEqual([1, 4])
    expect(shownRange(2, 4, 7, 8, false)).toEqual([3, 6])
    expect(shownRange(3, 4, 7, 8, false)).toEqual([4, 7])
    expect(shownRange(3, 4, 7, 8, true)).toEqual([4, 8])
    expect(shownRange(0, 4, 2, 14, false)).toEqual([1, 2])
  })

  it('полосы за последним экраном работающих — ещё одна остановка, конец ряда', () => {
    /* 7 работающих по 205 и полоса 36 при ряде 838: последний экран работающих — сдвиг 633, конец ряда — 675 */
    const max = 7 * 211 + 42 - GAP - 838
    expect(lastStop(max, 205, GAP, 7, 4)).toBe(4)
    expect(stopLeft(3, max, 205, GAP, 7, 4)).toBe(633)
    expect(stopLeft(4, max, 205, GAP, 7, 4)).toBe(675)
    expect([633, 650, 674, 675].map((x) => stopAt(x, max, 205, GAP, 7, 4))).toEqual([3, 3, 4, 4])
    /* полос нет или они влезли в последний экран — конец ряда совпадает с последним экраном */
    expect(lastStop(633, 205, GAP, 7, 4)).toBe(3)
    expect(stopAt(633, 633, 205, GAP, 7, 4)).toBe(3)
    /* jsdom: ширины содержимого нет — конец ряда там, где последний экран */
    expect(endOf(-838, 205, GAP, 7, 4)).toBe(633)
    expect(lastStop(-838, 205, GAP, 7, 4)).toBe(3)
  })

  it('первый видимый у конца ряда: колонка — пока видна хотя бы половина, дальше полосы', () => {
    const end = (strips: number) => leftOf(3, 205, GAP) + strips * (36 + GAP)
    expect([0, 1, 2, 3, 4, 5].map((s) => firstAtEnd(end(s), 205, GAP, 7, 36))).toEqual([3, 3, 3, 4, 4, 4])
    /* все семеро за краем: ряд 838 шире двадцати полос — первая видимая из 22 — третья */
    expect(firstAtEnd(end(22), 205, GAP, 7, 36)).toBe(7 + 2)
  })
})

describe('docScroll — шапку сдвинул браузер: куда ехать ряду', () => {
  const W = 200
  const step = W + GAP
  const leftEdge = (i: number) => i * step + 22
  const rightEdge = (i: number) => i * step + 150
  const seen = (i: number, s: number, k: number) => s * step <= leftEdge(i) && rightEdge(i) <= s * step + k * step - GAP

  it('врач виден целиком и когда его подвели к краю, и когда поставили в середину — в обе стороны', () => {
    for (const k of [2, 3, 5]) {
      const area = k * step - GAP
      const mid = (i: number) => (leftEdge(i) + rightEdge(i)) / 2 - area / 2
      for (const i of [5, 6, 7]) {
        expect(seen(i, stopToward(rightEdge(i) - area, 0, W, GAP, k), k)).toBe(true)
        expect(seen(i, stopToward(mid(i), 0, W, GAP, k), k)).toBe(true)
      }
      for (const i of [1, 2]) {
        const from = 8 * step
        expect(seen(i, stopToward(leftEdge(i), from, W, GAP, k), k)).toBe(true)
        expect(seen(i, Math.max(0, stopToward(mid(i), from, W, GAP, k)), k)).toBe(true)
      }
    }
  })

  it('одна колонка — ближайшая; ровно на остановке — она сама', () => {
    expect(stopToward(3 * step - 14, 6 * step, W, GAP, 1)).toBe(3)
    expect(stopToward(3 * step, 0, W, GAP, 3)).toBe(3)
    expect(stopToward(3 * step, 6 * step, W, GAP, 3)).toBe(3)
  })
})

describe('docScroll — ряд лиц: куда встать по щелчку', () => {
  /* 8 работающих, видно 4, полоса неработающего — ещё одна остановка (last = 5) */
  it('за правым краем — встаёт последним видимым, за левым — первым, видимый — на месте', () => {
    expect(edgeStop(6, 0, 4, 8, 5)).toBe(3)
    expect(edgeStop(7, 2, 4, 8, 5)).toBe(4)
    expect(edgeStop(1, 3, 4, 8, 5)).toBe(1)
    for (const i of [3, 4, 5, 6]) expect(edgeStop(i, 3, 4, 8, 5)).toBe(3)
  })

  it('неработающий — конец ряда; урезанный первый у конца ряда — целиком', () => {
    expect(edgeStop(8, 0, 4, 8, 5)).toBe(5)
    expect(edgeStop(9, 2, 4, 8, 5)).toBe(5)
    /* у конца ряда первый видимый (4) стоит урезанным: щелчок по нему ставит его первым целиком */
    expect(edgeStop(4, 5, 4, 8, 5)).toBe(4)
    expect(edgeStop(6, 5, 4, 8, 5)).toBe(5)
  })

  /* 7 работающих по 205 px через 6, видно 4, девять полос: конец ряда на 1011 px — трое ушли целиком, четвёртый
     виден на пятую часть (замер стенда, главная 1366) */
  it('несколько полос увели за край и работающих последнего экрана — ряд возвращается к каждому из них', () => {
    const whole = wholeFrom(1011, 205, GAP)
    expect(whole).toBe(5)
    expect(edgeStop(4, 4, 4, 7, 4, whole)).toBe(3)
    expect(edgeStop(3, 4, 4, 7, 4, whole)).toBe(3)
    expect(edgeStop(2, 4, 4, 7, 4, whole)).toBe(2)
    for (const i of [5, 6]) expect(edgeStop(i, 4, 4, 7, 4, whole)).toBe(4)
    /* не у конца ряда урезанных нет: остановка — целая колонка */
    expect(wholeFrom(leftOf(3, 205, GAP), 205, GAP)).toBe(3)
  })
})

describe('docScroll — ряд лиц: сколько влезает', () => {
  /* ширина ряда: поля 20, лицо 30 через 8, черта перед неработающими 1 + 8 */
  it('все влезают — все лица, без «+N»', () => {
    expect(fitFaces(500, 7, 1, 0, 4)).toEqual({ from: 0, to: 7, greys: 1 })
    /* 7 + 1 лицо: 20 + 8·30 + 7·8 + 9 = 325 */
    expect(fitFaces(325, 7, 1, 0, 4)).toEqual({ from: 0, to: 7, greys: 1 })
    /* jsdom и кадр всей страницы: ширины нет — ряд как есть */
    expect(fitFaces(0, 13, 2, 0, 4)).toEqual({ from: 0, to: 13, greys: 2 })
  })

  it('не влезают — сперва в «+N» уходят неработающие, потом хвост работающих', () => {
    expect(fitFaces(324, 7, 1, 0, 4)).toEqual({ from: 0, to: 7, greys: 0 })
    expect(fitFaces(330, 13, 2, 0, 4)).toEqual({ from: 0, to: 7, greys: 0 })
  })

  it('видимые на экране — всегда лицами: окно лиц идёт страницами и держит рамку внутри', () => {
    for (let first = 0; first <= 9; first++) {
      const f = fitFaces(330, 13, 2, first, 4)
      expect(f.to - f.from).toBe(f.from > 0 ? 6 : 7)
      expect(f.from).toBeLessThanOrEqual(first)
      expect(f.to).toBeGreaterThanOrEqual(first + 4)
    }
    /* щелчок внутри окна окно не двигает: рамка 0…3 и 3…6 — одно окно */
    expect(fitFaces(330, 13, 2, 0, 4).from).toBe(fitFaces(330, 13, 2, 3, 4).from)
  })

  it('совсем тесно — только рамка, остальное в «+N»', () => {
    expect(fitFaces(150, 13, 2, 5, 4)).toEqual({ from: 5, to: 9, greys: 0 })
    expect(fitFaces(150, 13, 2, 11, 4)).toEqual({ from: 9, to: 13, greys: 0 })
  })
})

describe('docScroll — память позиции', () => {
  it('у ряда главной — только на свой день клиники; у «Programări» — без дня', () => {
    remember('dash', 'k:c', '2026-12-19')
    expect(recall('dash', '2026-12-19')).toBe('k:c')
    expect(recall('dash', '2026-12-20')).toBeNull()
    remember('day', 'k:e')
    expect(recall('day')).toBe('k:e')
    expect(recall('dash', '2026-12-19')).toBe('k:c')
  })

  it('окно программы заново — с первого', () => {
    remember('day', 'k:e')
    forgetRows()
    expect(recall('day')).toBeNull()
  })
})
