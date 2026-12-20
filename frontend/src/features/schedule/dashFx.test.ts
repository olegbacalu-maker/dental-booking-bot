import { act, render } from '@testing-library/react'
import { createElement, useRef } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  CELL_MAX, CELL_MIN, ICON_W, PEN_NAME_MIN, VF_FLOW_W, cellPx, clinicNow, nowlineRows, useCardView, useFitAppts, useFitGrid,
  waitLabel,
} from './dashFx'

describe('dashFx — высота часа', () => {
  it('держится между полом и потолком', () => {
    /* ниже пола двустрочная запись схлопывается в одну строку; потолок не даёт рельсу раздуть час короткого дня */
    expect(cellPx(10, 8)).toBe(CELL_MIN)
    expect(cellPx(100_000, 8)).toBe(CELL_MAX)
    expect(cellPx(744, 10)).toBe(74)
  })

  it('ИДЕМПОТЕНТНА: второй расчёт не двигает час', () => {
    /* зазор, замеренный после растяжения, даёт обратную связь: час подрастал бы на пиксель за вызов */
    const once = cellPx(744, 9)
    expect(cellPx(744, 9)).toBe(once)
    expect(cellPx(9 * once, 9)).toBe(once)
  })

  it('поправка на переполнение не пробивает пол', () => {
    expect(cellPx(744, 9, 100_000)).toBe(CELL_MIN)
    expect(cellPx(744, 9, 0)).toBeGreaterThan(CELL_MIN)
  })

  it('раскладка вокруг сетки сменилась («Ecran complet») — час подогнан заново, час посреди окна остался посреди', () => {
    let top = 400
    const scroll = vi.spyOn(window, 'scrollBy').mockImplementation(() => {})
    function Grid({ refit, keep }: { refit: unknown; keep: number | null }) {
      const body = useRef<HTMLDivElement | null>(null)
      const rail = useRef<HTMLDivElement | null>(null)
      const k = useRef<number | null>(keep)
      k.current = keep
      useFitGrid(body, rail, 10, 0, k, refit)
      return createElement('div', { ref: (el: HTMLDivElement | null) => {
        body.current = el
        if (el) el.getBoundingClientRect = () => ({ top, height: 640, bottom: top + 640 }) as DOMRect
      } })
    }
    const { container, rerender } = render(createElement(Grid, { refit: null, keep: null }))
    const cell = () => (container.firstChild as HTMLElement).style.getPropertyValue('--cell')
    const before = cell()
    top = 80
    rerender(createElement(Grid, { refit: document.body, keep: 0.5 }))
    expect(Number.parseInt(cell())).toBeGreaterThan(Number.parseInt(before))
    expect(scroll).toHaveBeenCalledWith(0, 80 + 320 - window.innerHeight / 2)
  })
})

describe('dashFx — минуты ожидания', () => {
  const t0 = 1_758_000_000_000
  const ago = (min: number) => t0 - min * 60_000

  it('первые пять минут — молчание', () => {
    /* «пришёл и сразу позвали» — не ожидание, а «așteaptă 0 min» на каждом пришедшем — шум */
    expect(waitLabel(ago(0), t0)).toBeNull()
    expect(waitLabel(ago(4), t0)).toBeNull()
  })

  it('с пяти минут говорит, с пятнадцати — тревожно', () => {
    expect(waitLabel(ago(5), t0)).toEqual({ text: 'așteaptă 5 min', long: false })
    expect(waitLabel(ago(14), t0)).toEqual({ text: 'așteaptă 14 min', long: false })
    expect(waitLabel(ago(15), t0)).toEqual({ text: 'așteaptă 15 min', long: true })
  })

  it('отметка из будущего не даёт отрицательных минут', () => {
    expect(waitLabel(t0 + 60_000, t0)).toBeNull()
  })
})

describe('dashFx — линия «сейчас»', () => {
  const at = { day: '2026-09-19', hh: 11, mm: 30 }

  it('стоит на своём часе плюс доля минут', () => {
    expect(nowlineRows([9, 10, 11, 12], '2026-09-19', at)).toBe(2.5)
  })

  it('считает по НОМЕРУ часа, а не по расстоянию от начала дня', () => {
    /* День со сдвинутым графиком: крайние закрытые часы срезаны в полоски.
       «Час минус первый час» дал бы 2 вместо 1 — линия встала бы этажом ниже. */
    expect(nowlineRows([10, 11, 12], '2026-09-19', at)).toBe(1.5)
  })

  it('в чужом дне и вне сетки линии нет', () => {
    expect(nowlineRows([9, 10, 11], '2026-09-18', at)).toBeNull()
    expect(nowlineRows([9, 10], '2026-09-19', at)).toBeNull()
  })
})

describe('dashFx — часы КЛИНИКИ, а не устройства', () => {
  it('день и час берутся в названном поясе', () => {
    /* В облаке через туннель браузер живёт в своём поясе, и линия по часам
       устройства стояла бы на чужом часе. */
    const at = new Date(Date.UTC(2026, 8, 19, 21, 30))
    expect(clinicNow('Europe/Chisinau', at)).toEqual({ day: '2026-09-20', hh: 0, mm: 30 })
    expect(clinicNow('UTC', at)).toEqual({ day: '2026-09-19', hh: 21, mm: 30 })
  })

  it('незнакомый пояс не роняет экран — берутся часы устройства', () => {
    const at = new Date(2026, 8, 19, 8, 5)
    expect(clinicNow('Nowhere/Nothing', at))
      .toEqual({ day: '2026-09-19', hh: 8, mm: 5 })
  })
})

describe('dashFx — вид карточки визита', () => {
  afterEach(() => document.documentElement.removeAttribute('data-card'))

  function Probe() {
    return createElement('i', null, useCardView() || '-')
  }

  it('атрибут документа сменился — экран перерисован, то есть ступени перемеряны', async () => {
    /* Голову чужого адреса кладёт слой раскладки оболочки ПОСЛЕ перемера
       блоков того же кадра: без подписки сжатые виды остались бы посчитанными
       под прежний вид. Перемер зависит от того, что вернул хук. */
    document.documentElement.dataset.card = 'name'
    const { container } = render(createElement(Probe))
    expect(container.textContent).toBe('name')
    await act(async () => { document.documentElement.dataset.card = 'time' })
    expect(container.textContent).toBe('time')
  })
})

describe('dashFx — ступени сжатия блока', () => {
  /* jsdom геометрию не считает — сколько блок ПРОСИТ, подставлено по его
     классам, а сколько у него есть — атрибутом: полный вид 58 px, две строки
     40, одна строка 20, только имя 12, мелкая строка 10, пустой блок — ноль. */
  const NEED = (el: HTMLElement) => (el.classList.contains('bare') ? 0
    : el.classList.contains('micro') ? 10
      : el.classList.contains('tiny') ? 12
      : el.classList.contains('duo') ? 40
        : el.classList.contains('slim') ? 20 : 58)
  afterEach(() => {
    delete (HTMLElement.prototype as { scrollHeight?: number }).scrollHeight
    delete (HTMLElement.prototype as { clientHeight?: number }).clientHeight
  })

  function Probe({ heights }: { heights: number[] }) {
    const body = useRef<HTMLDivElement>(null)
    useFitAppts(body, 0, heights)
    return createElement('div', { ref: body }, heights.map((h, i) =>
      createElement('div', { key: i, className: 'gappt', 'data-h': h })))
  }

  it('раскладка вокруг сетки сменилась («Ecran complet»), модель та же — ступени перемерены', () => {
    Object.defineProperty(HTMLElement.prototype, 'scrollHeight', {
      configurable: true, get() { return (this as HTMLElement).classList.contains('gappt') ? NEED(this) : 0 },
    })
    let room = 26
    Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
      configurable: true, get() { return (this as HTMLElement).classList.contains('gappt') ? room : 0 },
    })
    const heights = [0]
    function Grid({ refit }: { refit: unknown }) {
      const body = useRef<HTMLDivElement>(null)
      useFitAppts(body, 0, heights, '', null, null, 0, null, 'on', refit)
      return createElement('div', { ref: body }, createElement('div', { className: 'gappt' }))
    }
    const { container, rerender } = render(createElement(Grid, { refit: null }))
    const cls = () => (container.querySelector('.gappt') as HTMLElement).className
    expect(cls()).toContain('slim')
    room = 90
    rerender(createElement(Grid, { refit: document.body }))
    expect(cls()).not.toContain('slim')
  })

  it('две строки — раньше одной: блок берёт самый полный вид, какой влез', () => {
    /* две строки — разновидность сжатого вида (`slim duo`), не своя ступень: правила `:not(.slim)` её не задевают */
    Object.defineProperty(HTMLElement.prototype, 'scrollHeight', {
      configurable: true, get() { return (this as HTMLElement).classList.contains('gappt') ? NEED(this) : 0 },
    })
    Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
      configurable: true, get() { return Number((this as HTMLElement).dataset.h ?? 0) },
    })
    const { container } = render(createElement(Probe, { heights: [90, 42, 26, 14, 11, 3] }))
    expect([...container.querySelectorAll('.gappt')].map((a) => a.className)).toEqual([
      'gappt', 'gappt slim duo', 'gappt slim', 'gappt slim tiny', 'gappt slim tiny micro',
      'gappt slim tiny micro bare',
    ])
  })
})

describe('dashFx — поток фактов или полоса', () => {
  afterEach(() => { vi.restoreAllMocks() })

  function Cards({ widths }: { widths: number[] }) {
    const body = useRef<HTMLDivElement>(null)
    useFitAppts(body, 0, widths)
    return createElement('div', { ref: body }, widths.map((w, i) =>
      createElement('div', { key: i, className: i === 2 ? 'gappt' : 'gappt has-vf', 'data-w': w })))
  }

  it('уже порога карточка с фактами несёт их полосой; без фактов и без ширины (jsdom) — нет', () => {
    vi.spyOn(HTMLElement.prototype, 'offsetWidth', 'get').mockImplementation(function w(this: HTMLElement) {
      return Number(this.dataset.w ?? 0)
    })
    const { container } = render(createElement(Cards, { widths: [VF_FLOW_W - 1, VF_FLOW_W, 300, 0] }))
    expect([...container.querySelectorAll('.gappt')].map((a) => a.classList.contains('vf-strip')))
      .toEqual([true, false, false, false])
  })
})

describe('dashFx — лист бланков: в строке имени или меткой в углу', () => {
  afterEach(() => { vi.restoreAllMocks() })

  /* jsdom геометрию не считает: края узлов — `data-r` «левый,правый», ширина плитки — `data-w`, имя — `data-sw` /
     `data-cw` (сколько просит и сколько видно) */
  type Tile = { w: number; b: string; nm: string; sw: number; cw: number; pen: string }
  function Pens({ tiles }: { tiles: Tile[] }) {
    const body = useRef<HTMLDivElement>(null)
    useFitAppts(body, 0, tiles)
    return createElement('div', { ref: body }, tiles.map((t, i) =>
      createElement('div', { key: i, className: 'gappt has-pen', 'data-w': t.w, 'data-r': `0,${t.w}` },
        createElement('b', { 'data-r': t.b },
          createElement('span', { className: 'vf-nm', 'data-r': t.nm, 'data-sw': t.sw, 'data-cw': t.cw }, 'Nume'),
          createElement('a', { className: 'vf-pen', 'data-r': t.pen })))))
  }
  const mock = () => {
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function r(this: Element) {
      const [l, rr] = (this.getAttribute('data-r') ?? '0,0').split(',').map(Number) as [number, number]
      return { left: l, right: rr, top: 0, bottom: 10, width: rr - l, height: 10, x: l, y: 0, toJSON: () => ({}) }
    })
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(function w(this: HTMLElement) {
      return Number(this.dataset.cw ?? this.dataset.w ?? 0)
    })
    vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(function w(this: HTMLElement) {
      return Number(this.dataset.sw ?? 0)
    })
  }

  it('имя урезано ниже порога или лист не влез — метка в углу; имя целиком или хватает — в строке', () => {
    mock()
    const left = PEN_NAME_MIN - 8
    const { container } = render(createElement(Pens, { tiles: [
      { w: ICON_W, b: '10,90', nm: `10,${10 + left}`, sw: 60, cw: left, pen: '26,42' },
      { w: ICON_W, b: '10,90', nm: '10,40', sw: 60, cw: 30, pen: '44,60' },
      { w: ICON_W, b: '10,90', nm: '10,25', sw: 15, cw: 15, pen: '29,45' },
      { w: ICON_W, b: '10,90', nm: '10,10', sw: 0, cw: 0, pen: '100,116' },
      { w: 0, b: '0,0', nm: '0,0', sw: 60, cw: 0, pen: '0,0' },
    ] }))
    expect([...container.querySelectorAll('.gappt')].map((a) => a.classList.contains('pen-corner')))
      .toEqual([true, false, false, true, false])
  })

  it('ступень меряется как без листа в строке: блок, которому он стоил бы ступени, несёт метку', () => {
    mock()
    /* jsdom высоты не считает: блок «переполнен», пока лист в строке и ступень полная */
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('gappt') && !this.classList.contains('pen-corner') && !this.classList.contains('slim')
        ? 99 : 0
    })
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      return this.classList.contains('gappt') ? 58 : 0
    })
    /* шире STAT_W: слово статуса и интервал здесь ни при чём */
    const wide = { w: 200, b: '10,90', nm: '10,60', sw: 50, cw: 50, pen: '64,80' }
    const { container, rerender } = render(createElement(Pens, { tiles: [wide] }))
    const cls = () => container.querySelector('.gappt')!.className
    expect(cls()).toBe('gappt has-pen pen-corner')
    rerender(createElement(Pens, { tiles: [{ ...wide }] }))
    expect(cls()).toBe('gappt has-pen pen-corner')
  })

  it('метка — тот же узел: новый замер возвращает его в строку', () => {
    mock()
    const narrow = { w: ICON_W, b: '10,90', nm: '10,14', sw: 60, cw: 4, pen: '18,34' }
    const { container, rerender } = render(createElement(Pens, { tiles: [narrow] }))
    expect(container.querySelector('.gappt')!.classList.contains('pen-corner')).toBe(true)
    rerender(createElement(Pens, { tiles: [{ ...narrow, nm: '10,60', cw: 50, pen: '64,80' }] }))
    expect(container.querySelector('.gappt')!.classList.contains('pen-corner')).toBe(false)
    expect(container.querySelectorAll('.vf-pen')).toHaveLength(1)
  })

  it('уже ICON_W листа нет вовсе: ни метки, ни места под неё; шире — лист возвращается тем же узлом', () => {
    mock()
    const thin = { w: ICON_W - 1, b: '10,90', nm: '10,14', sw: 60, cw: 4, pen: '18,34' }
    const { container, rerender } = render(createElement(Pens, { tiles: [thin] }))
    const a = () => container.querySelector('.gappt')!.classList
    expect([a().contains('no-ic'), a().contains('has-pen'), a().contains('pen-corner'), a().contains('odo-free')])
      .toEqual([true, false, false, true])
    rerender(createElement(Pens, { tiles: [{ ...thin, w: ICON_W }] }))
    expect([a().contains('no-ic'), a().contains('has-pen'), a().contains('pen-corner')]).toEqual([false, true, true])
    expect(container.querySelectorAll('.vf-pen')).toHaveLength(1)
  })
})
