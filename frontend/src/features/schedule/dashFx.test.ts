import { act, render } from '@testing-library/react'
import { createElement, useRef } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CELL_MAX, CELL_MIN, VF_FLOW_W, cellPx, clinicNow, nowlineRows, useCardView, useFitAppts, waitLabel } from './dashFx'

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
