import { createRef } from 'react'
import { act, cleanup, createEvent, fireEvent, render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DashCanvas } from './DashCanvas'
import type { DashBlock, DashCanvasModel, DashColumn } from './dash'
import { CONTROL_EDGE_PX, CONTROL_MIN_PX } from './controlLanes'
import { FOLD_FREE } from './Fold'
import { CONTROL, type Drag, type Room } from './move'

/* Вид Control на канве: колонка делится 52/48 только там, где плитки совпали; иначе Control — кромка 16 px.
   Геометрию решает `controlLanes` (своя проверка), здесь — что канва рисует и куда ведут щелчок и бросок. */

const ONE: Room[] = [{ id: 'r-1', name: 'Cabinet 1' }, { id: CONTROL, name: 'Control', control: true }]
const TWO: Room[] = [{ id: 'r-1', name: 'Cabinet 1' }, { id: 'r-2', name: 'Cabinet 2' },
  { id: CONTROL, name: 'Control', control: true }]

afterEach(() => { cleanup(); vi.restoreAllMocks() })

type Appt = Extract<DashBlock, { kind: 'appt' }>

/** Визит, как его отдаёт сервер: `top`/`height` — доли часа от 09:00, высота не ниже 15 минут. */
function appt(id: number, t: string, dur: number, over: Partial<Appt> = {}): Appt {
  const [h = 0, m = 0] = t.split(':').map(Number)
  const min = h * 60 + m
  return {
    kind: 'appt', id, time: t, min, dur, busy: true, movable: true,
    top: (min - 540) / 60, height: Math.max(dur, 15) / 60, col: 0, of: 2, title: '', name: `Pacient${id} Ion`,
    service: 'Consultație', phone: '', status: 'confirmed', status_label: 'programată', urgent: false,
    source: 'manual', comment: '', comment_cut: '', age: null, doctor: 'Dr. Ion', pid: 17, rec: false, call: '',
    callable: true, clickable: true, service_id: 'consult', service_edit: true,
    room_id: 'r-1', room: 'Cabinet 1', bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null, ...over,
  }
}
const ctl = (id: number, t: string, dur: number, over: Partial<Appt> = {}) =>
  appt(id, t, dur, { col: 1, room_id: CONTROL, room: 'Control', service: 'Control', ...over })

function canvas(blocks: DashBlock[], rooms: Room[] = ONE): DashCanvasModel {
  const col: DashColumn = {
    key: 'k:d2', id: 'd2', name: 'Dr. Ion Rusu', orphan: false, spec: '', off: false, hue: 'var(--teal)',
    photo: '', initials: 'IR', room: '', rooms, phone: '', count: blocks.length,
    free: null, occupancy: null, title: '', cells: [true, true, true], blocks, relink: null,
  }
  return {
    date: '2026-11-17', empty: false, base_min: 540, tight: false,
    hours: [9, 10, 11].map((h) => ({ h, label: `${h}:00`.padStart(5, '0'), now: false })),
    bands: { top: null, bottom: null }, columns: [col],
  }
}

interface Hooks { onSlot: ReturnType<typeof vi.fn>; onHover: ReturnType<typeof vi.fn>; onDrop: ReturnType<typeof vi.fn> }

/** Ячейка часа — 300×60 в (0, 0); колонка той же ширины: W = 292, кромка Control — x от 280 до 296. */
function draw(model: DashCanvasModel, drag: Drag | null = null, hover = ''): Hooks & { rerender: (d: Drag | null, h?: string) => void } {
  const hooks = { onSlot: vi.fn(), onHover: vi.fn(), onDrop: vi.fn() }
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(
    () => ({ left: 0, top: 0, width: 300, height: 60, right: 300, bottom: 60, x: 0, y: 0, toJSON: () => ({}) }))
  const el = (d: Drag | null, h: string) => (
    <DashCanvas model={model} rail={createRef<HTMLDivElement>()} waitTick={0} lineTick={0}
      onCard={() => {}} onSlot={hooks.onSlot} onNote={() => {}} drag={d} hover={h} onDrag={() => {}}
      onHover={hooks.onHover} onDrop={hooks.onDrop} fresh={new Set()} />
  )
  const r = render(el(drag, hover))
  return { ...hooks, rerender: (d, h = '') => r.rerender(el(d, h)) }
}

const blk = (id: number) => document.querySelector(`[data-appt="${id}"]`) as HTMLElement
const cell = (h: number) => document.querySelector(`.gcell[data-h="${h}"]`) as HTMLButtonElement
const cellPx = () => parseFloat((document.querySelector('.gridbody') as HTMLElement).style.getPropertyValue('--cell'))
/** Событие переноса с координатами: в jsdom у DragEvent нет clientX/clientY. */
function dragAt(type: 'dragOver' | 'drop', el: Element, x: number, y: number) {
  const ev = createEvent[type](el)
  Object.defineProperties(ev, { clientX: { value: x }, clientY: { value: y } })
  fireEvent(el, ev)
}
/** Край `calc(f*(100% - 8px) + px)` числами: jsdom переставляет слагаемые calc. */
function lx(s: string): { f: number; px: number } {
  const term = /(-?[\d.]+) ?\* ?\(100% - 8px\)/
  const f = term.exec(s)
  const px = /(-?[\d.]+)px/.exec(s.replace(term, ''))
  return { f: f ? Number(f[1]) : 0, px: px ? Number(px[1]) : 0 }
}
const left = (el: HTMLElement) => lx(el.style.left)
const width = (el: HTMLElement) => lx(el.style.width)
/** Высота плитки в пикселях из её `calc(доля*var(--cell) - N px)`. */
function heightPx(el: HTMLElement): number {
  const m = /^calc\(([\d.]+)\*var\(--cell\) - (\d+)px\)$/.exec(el.style.height)
  expect(m, el.style.height).not.toBeNull()
  return Number(m![1]) * cellPx() - Number(m![2])
}

/** Рамка подсказки в точках ячейки 300×60 — по переменным, из которых её строит panel.css; `null` — рамки нет. */
function aimed(el: HTMLElement): { l: number; r: number; t: number; b: number } | null {
  if (el.hasAttribute('data-mute')) return null
  const v = (k: string) => Number(el.style.getPropertyValue(k) || 0)
  return { l: v('--fl') * 292 + v('--flp') + 4, r: 296 - v('--fr') * 292 - v('--frp'),
    t: v('--ft') * 60, b: 60 - v('--fb') * 60 }
}

describe('вид Control: кромка и деление по времени', () => {
  it('нет совпадений: основная — во всю ширину без кромки, Control — кромка 16 px весь день', () => {
    expect(CONTROL_EDGE_PX).toBe(16)
    draw(canvas([appt(1, '09:00', 60, { of: 1, col: 0 })]))
    expect([left(blk(1)), width(blk(1))]).toEqual([{ f: 0, px: 4 }, { f: 1, px: -2 - CONTROL_EDGE_PX }])
    const spans = Array.from(document.querySelectorAll<HTMLElement>('.gctl-span'))
    expect(spans.map((s) => s.classList.contains('split'))).toEqual([false])
    const edge = spans[0]!.querySelector<HTMLElement>('.gctl-edge')!
    expect([left(edge), width(edge)]).toEqual([{ f: 1, px: 4 - CONTROL_EDGE_PX }, { f: 0, px: CONTROL_EDGE_PX }])
  })

  it('совпали: основная 52 %, Control 48 % — только на время цепочки; до и после — кромка', () => {
    draw(canvas([appt(1, '09:00', 60), ctl(2, '09:30', 15), appt(3, '10:30', 30, { of: 1 })]))
    expect(width(blk(1))).toEqual({ f: 0.52, px: -2 })
    expect([left(blk(2)), width(blk(2))]).toEqual([{ f: 0.52, px: 4 }, { f: 0.48, px: -2 }])
    // после цепочки — снова во всю ширину без кромки
    expect(width(blk(3))).toEqual({ f: 1, px: -2 - CONTROL_EDGE_PX })
    expect(Array.from(document.querySelectorAll('.gctl-span'), (s) => s.classList.contains('split')))
      .toEqual([true, false])
    // штриховка одной ширины: вне совпадения её несёт сама кромка, в совпадении — panel.css по `--ctl-edge`
    const [pair, free] = Array.from(document.querySelectorAll<HTMLElement>('.gctl-span'))
    expect(pair!.style.getPropertyValue('--ctl-edge')).toBe(`${width(free!.querySelector('.gctl-edge')!).px}px`)
  })

  it('плитка Control на 10 минут — не ниже 34 px; основная — высотой сервера', () => {
    draw(canvas([appt(1, '09:00', 60), ctl(2, '09:20', 10)]))
    expect(heightPx(blk(2))).toBeGreaterThanOrEqual(CONTROL_MIN_PX)
    expect(blk(1).style.height).toBe('calc(1*var(--cell) - 6px)')
  })

  it('два кабинета и Control: в делении 52 : 52 : 48, на кромке кабинеты делят ширину без неё', () => {
    draw(canvas([appt(1, '09:00', 60, { of: 3 }), appt(2, '09:00', 60, { col: 1, of: 3, room_id: 'r-2' }),
      ctl(3, '09:15', 15, { col: 2, of: 3 }), appt(4, '11:00', 60, { col: 1, of: 3, room_id: 'r-2' })], TWO))
    expect([1, 2, 3].map((id) => +width(blk(id)).f.toFixed(4))).toEqual([0.3421, 0.3421, 0.3158])
    // 11:00 — Control рядом нет: кабинеты делят ширину без кромки пополам, кромка остаётся
    expect([left(blk(4)), width(blk(4))]).toEqual([{ f: 0.5, px: 4 - CONTROL_EDGE_PX / 2 }, { f: 0.5, px: -2 - CONTROL_EDGE_PX / 2 }])
  })

  it('заметка стойки и неявка в одном кластере — обе в основной дорожке, не в полосе', () => {
    const note: DashBlock = { kind: 'note', id: 5, min: 540, dur: 60, busy: true, movable: true, top: 0, height: 1,
      col: 0, of: 4, title: 'Sterilizare', label: 'Sterilizare', text: 'Sterilizare' } as DashBlock
    draw(canvas([note, appt(6, '09:15', 60, { col: 1, of: 4, status: 'noshow', busy: false })]))
    // правый край обеих — левее кромки Control
    for (const id of [5, 6]) {
      const [l, w] = [left(blk(id)), width(blk(id))]
      expect(l.f + w.f + (l.px + w.px - 4) / 292, `блок ${id}`).toBeLessThanOrEqual(1 - CONTROL_EDGE_PX / 292 + 1e-9)
    }
    expect([left(blk(5)), left(blk(6))]).toEqual([{ f: 0, px: 4 }, { f: 0.5, px: 4 - CONTROL_EDGE_PX / 2 }])
  })
})

describe('плитка Control: «C», время и фамилия', () => {
  it('«C» — в строке времени перед началом, в строке имени только имя', () => {
    draw(canvas([appt(1, '09:00', 60), ctl(2, '09:30', 15, { name: 'Cebotari Ion' })]))
    const gl1 = blk(2).querySelector('.gl1')!
    expect(gl1.firstElementChild?.classList.contains('gctl-tag')).toBe(true)
    expect(gl1.querySelector('.gctl-tag + .gtm')?.textContent).toMatch(/^09:30/)
    expect(blk(2).querySelector(':scope > b .gctl-tag')).toBeNull()
    expect([blk(2).querySelector('.gsn')?.textContent, blk(2).querySelector('.gfn')?.textContent])
      .toEqual(['Cebotari', ' Ion'])
    // у основной плитки «C» нет
    expect(blk(1).querySelector('.gctl-tag')).toBeNull()
  })

  it('неявка на Control — плитка с пометкой неявки и полосы: фамилию зачёркивает panel.css', () => {
    draw(canvas([appt(1, '09:00', 60), ctl(2, '09:30', 15, { status: 'noshow', busy: false })]))
    expect([blk(2).classList.contains('gctl'), blk(2).classList.contains('noshow')]).toEqual([true, true])
  })

  it('лист бланков на плитке Control — тот же, что у основной плитки', () => {
    const docs = [{ key: 'acord195', state: 'none' as const, sign: false }]
    draw(canvas([appt(1, '09:00', 60), ctl(2, '09:30', 15, { docs })]))
    expect(blk(2).classList.contains('has-pen')).toBe(true)
    expect(blk(2).querySelector(':scope > b > .vf-pen')?.getAttribute('href')).toMatch(/form=acord195$/)
  })
})

describe('щелчок, наведение и бросок у врача с Control', () => {
  it('щелчок по кромке — Control; по основной — основная; в делении правые 48 % — Control', () => {
    const { onSlot } = draw(canvas([appt(1, '09:00', 30, { of: 1 }), appt(2, '10:00', 60), ctl(3, '10:20', 15)]))
    // 09:45 — кромка: основная свободна, справа 12 px — Control
    fireEvent.click(cell(9), { clientX: 294, clientY: 45, detail: 1 })
    expect(onSlot.mock.lastCall?.[4]).toBe(CONTROL)
    fireEvent.click(cell(9), { clientX: 200, clientY: 45, detail: 1 })
    expect(onSlot.mock.lastCall?.[4]).toBe('r-1')
    // 10:45 — деление (основная до 11:00 рядом с Control): правая половина — Control
    fireEvent.click(cell(10), { clientX: 200, clientY: 45, detail: 1 })
    expect(onSlot.mock.lastCall?.[4]).toBe(CONTROL)
  })

  it('наведение на кромку — рамка самой кромки с подсказкой; на основную — рамка основной', () => {
    draw(canvas([appt(1, '09:00', 30, { of: 1 })]))
    fireEvent.mouseMove(cell(9), { clientX: 294, clientY: 45 })
    expect(cell(9).hasAttribute('data-edge')).toBe(true)
    expect(cell(9).title).toBe('Control — a doua programare în paralel')
    expect([cell(9).style.getPropertyValue('--fl'), cell(9).style.getPropertyValue('--flp')]).toEqual(['1', `${-CONTROL_EDGE_PX}`])
    fireEvent.mouseMove(cell(9), { clientX: 100, clientY: 45 })
    expect(cell(9).hasAttribute('data-edge')).toBe(false)
    expect(cell(9).hasAttribute('title')).toBe(false)
    expect([cell(9).style.getPropertyValue('--fr'), cell(9).style.getPropertyValue('--frp')]).toEqual(['0', `${CONTROL_EDGE_PX}`])
  })

  it('совпадение кончилось посреди часа: рамка кромки — кромка, а не половина колонки', () => {
    const { onSlot } = draw(canvas([appt(1, '09:00', 70), ctl(2, '09:10', 15)]))
    fireEvent.mouseMove(cell(10), { clientX: 294, clientY: 45 })
    expect(cell(10).hasAttribute('data-edge')).toBe(true)
    expect(cell(10).title).toBe('Control — a doua programare în paralel')
    const f = aimed(cell(10))!
    expect([f.l, f.r]).toEqual([296 - CONTROL_EDGE_PX, 296])
    fireEvent.click(cell(10), { clientX: (f.l + f.r) / 2, clientY: (f.t + f.b) / 2, detail: 1 })
    expect(onSlot.mock.lastCall?.[4]).toBe(CONTROL)
  })

  it.each([
    ['цепочка кончается в часе', ONE, [appt(1, '09:30', 35), ctl(2, '09:50', 20)], 10],
    ['Control кончился раньше основного', ONE, [appt(1, '09:30', 60), ctl(2, '09:30', 10)], 10],
    ['цепочка начинается в часе', ONE, [appt(1, '10:30', 60), ctl(2, '10:40', 15)], 10],
    ['две цепочки в одном часе', ONE, [appt(1, '09:50', 15), ctl(2, '09:30', 15), appt(3, '10:45', 30), ctl(4, '10:50', 10)], 10],
    ['основная занята весь час', ONE, [appt(1, '10:00', 60, { of: 1 })], 10],
    ['два кабинета, один занят', TWO, [appt(1, '10:00', 60, { of: 3 }), ctl(2, '10:00', 15, { col: 2, of: 3 })], 10],
    ['короткий Control дотянут ниже своих минут', ONE, [appt(1, '10:00', 60), ctl(2, '10:30', 15)], 10],
    ['два коротких Control подряд', ONE, [ctl(2, '09:45', 15, { of: 1, col: 0 }), ctl(3, '10:30', 15, { of: 1, col: 0 })], 10],
  ] as [string, Room[], Appt[], number][])('рамка — место щелчка: любая её точка ведёт туда же (%s)', (_, rooms, blocks, h) => {
    const { onSlot } = draw(canvas(blocks, rooms))
    const el = cell(h)
    const go = (x: number, y: number) => {
      fireEvent.click(el, { clientX: x, clientY: y, detail: 1 })
      return onSlot.mock.lastCall?.[4] as string
    }
    const seen = new Set<string>()
    for (let y = 1; y < 60; y += 2) {
      for (const x of [2, 40, 100, 150, 170, 220, 280, 290, 294, 298]) {
        fireEvent.mouseMove(el, { clientX: x, clientY: y })
        const f = aimed(el)
        const at = `мышь ${x}:${y}, рамка ${JSON.stringify(f)}`
        const edge = el.hasAttribute('data-edge')
        expect(el.hasAttribute('title'), at).toBe(edge)
        const to = go(x, y)
        if (!f) { expect(edge, at).toBe(false); continue }
        expect(y >= f.t && y < f.b, at).toBe(true)
        seen.add(`${to}${edge ? ' кромка' : ''}`)
        // два кабинета: занятый уводит щелчок в свободный, рамка — там же
        if (rooms === ONE && y >= f.t && y < f.b) expect(x >= f.l - 4 && x <= f.r + 4, at).toBe(true)
        if (edge) expect(to, at).toBe(CONTROL)
        for (const fx of [0.02, 0.5, 0.98]) {
          for (const fy of [0.02, 0.5, 0.98]) {
            expect(go(f.l + fx * (f.r - f.l), f.t + fy * (f.b - f.t)), `${at}, точка ${fx}:${fy}`).toBe(to)
          }
        }
      }
    }
    expect(seen.size).toBeGreaterThan(0)
  })

  it('короткий Control дотянут ниже своих минут: под его хвостом рамки нет, щелчок открывает настоящую минуту', () => {
    const { onSlot } = draw(canvas([appt(1, '09:00', 60), ctl(2, '09:30', 15)]))
    const el = cell(9)
    const tail = Number(/^calc\(([\d.]+)\*/.exec(blk(2).style.height)![1]) * 60
    expect(tail).toBeGreaterThan(15)
    // выше плитки — рамка свободного получаса
    fireEvent.mouseMove(el, { clientX: 290, clientY: 20 })
    expect(aimed(el)).toMatchObject({ t: 0, b: 30 })
    // полоска справа от плитки и щель под ней: по минутам 09:45 свободно, на экране там хвост плитки
    for (const y of [38, 42, 30 + tail - 1]) {
      fireEvent.mouseMove(el, { clientX: 295, clientY: y })
      expect(aimed(el), `мышь на ${y}-й минуте`).toBeNull()
      fireEvent.click(el, { clientX: 295, clientY: y, detail: 1 })
      expect(onSlot.mock.lastCall?.slice(2), `щелчок на ${y}-й минуте`).toEqual(['09:00', 45, CONTROL])
    }
    // ниже хвоста — рамка того, что видно свободным
    fireEvent.mouseMove(el, { clientX: 290, clientY: 58 })
    const low = aimed(el)!
    expect(low.t).toBeGreaterThanOrEqual(30 + tail)
    expect([low.t <= 58, low.b]).toEqual([true, 60])
  })

  it('пока визит в руке — дорожка Control целиком: плитки 52 %, бросок справа идёт в Control', async () => {
    const drag: Drag = { id: 1, dk: 'd2', min: 540, dur: 60, nm: 'Pacient1 Ion', room: 'r-1', grab: 0 }
    const h = draw(canvas([appt(1, '09:00', 60, { of: 1 }), appt(2, '10:30', 30, { of: 1 })]))
    expect(width(blk(2))).toEqual({ f: 1, px: -2 - CONTROL_EDGE_PX })
    h.rerender(drag)
    await act(async () => { await new Promise((r) => requestAnimationFrame(() => r(null))) })
    expect(width(blk(2))).toEqual({ f: 0.52, px: -2 })
    expect(Array.from(document.querySelectorAll('.gctl-span'), (s) => s.classList.contains('split'))).toEqual([true])
    const col = document.querySelector('.gcol') as HTMLElement
    dragAt('dragOver', col, 250, 30)
    expect(h.onHover).toHaveBeenLastCalledWith('d2|570|1')
    dragAt('drop', col, 250, 30)
    expect(h.onDrop).toHaveBeenLastCalledWith({ dk: 'd2', min: 570, room: CONTROL })
    dragAt('drop', col, 100, 30)
    expect(h.onDrop).toHaveBeenLastCalledWith({ dk: 'd2', min: 570, room: 'r-1' })
    h.rerender(drag, 'd2|570|1')
    const gd = document.querySelector('.gdrop') as HTMLElement
    expect([left(gd), width(gd)]).toEqual([{ f: 0.52, px: 4 }, { f: 0.48, px: -2 }])
    h.rerender(null)
    expect(width(blk(2))).toEqual({ f: 1, px: -2 - CONTROL_EDGE_PX })
  })

  it('метка кабинета — у плитки не уже 128 px: у узкой фамилия важнее метки', () => {
    const blocks = [appt(1, '09:00', 60, { of: 3 }), appt(2, '09:00', 60, { col: 1, of: 3, room_id: 'r-2', room: 'Cabinet 2' })]
    const colW = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(300)
    draw(canvas(blocks, TWO))
    expect(blk(1).querySelector('.groom:not(.gctl-tag)')?.textContent).toBe('1')
    cleanup()
    colW.mockReturnValue(250)
    draw(canvas(blocks, TWO))
    expect(blk(1).querySelector('.groom')).toBeNull()
    expect(blk(1).querySelector('.gsn')?.textContent).toBe('Pacient1')
  })

  it('ширина колонки перечитывается, когда врач того же дня стал полосой выходного', () => {
    const blocks = [appt(1, '09:00', 60, { of: 3 }), appt(2, '09:00', 60, { col: 1, of: 3, room_id: 'r-2', room: 'Cabinet 2' })]
    const day = (off: boolean): DashCanvasModel => {
      const m = canvas(blocks, TWO)
      const other: DashColumn = { ...m.columns[0]!, key: 'k:d3', id: 'd3', rooms: [], blocks: [], count: 0,
        cells: m.columns[0]!.cells.map(() => !off) }
      return { ...m, columns: [m.columns[0]!, other] }
    }
    const colW = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(250)
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(
      () => ({ left: 0, top: 0, width: 300, height: 60, right: 300, bottom: 60, x: 0, y: 0, toJSON: () => ({}) }))
    const el = (m: DashCanvasModel) => (
      <DashCanvas model={m} rail={createRef<HTMLDivElement>()} waitTick={0} lineTick={0} onCard={() => {}}
        onSlot={() => {}} onNote={() => {}} drag={null} hover="" onDrag={() => {}} onHover={() => {}} onDrop={() => {}}
        fresh={new Set()} />
    )
    const r = render(el(day(false)))
    expect(blk(1).querySelector('.groom')).toBeNull()
    colW.mockReturnValue(300)
    r.rerender(el(day(true)))
    expect(document.querySelector('.gcol.strip')).not.toBeNull()
    expect(blk(1).querySelector('.groom:not(.gctl-tag)')?.textContent).toBe('1')
  })

  /* высота — из стиля плитки и `--cell`; текст просит 34 px, одной строкой 20, метка кабинета — ещё 60 */
  const heights = (width = () => 300) => {
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(width)
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      const [, f, off] = /calc\((-?[\d.]+) ?\* ?var\(--cell\) - (\d+)px\)/.exec(this.style.height) ?? ['', '0', '0']
      return this.classList.contains('gappt') ? Math.round(Number(f) * cellPx() - Number(off)) : 0
    })
    vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(function h(this: HTMLElement) {
      if (!this.classList.contains('gappt')) return 0
      return (this.classList.contains('slim') ? 20 : 34) + (this.querySelector('.groom:not(.gctl-tag)') ? 60 : 0)
    })
  }

  it('масштаб вернули — плитка Control с новой высотой перемерена сразу, а не по тику минуты', () => {
    heights()
    draw(canvas([ctl(1, '09:00', 15)]))
    const steps = () => blk(1).className
    const open = steps()
    expect(open).not.toContain('slim')
    const zoom = document.querySelectorAll<HTMLButtonElement>('.gzoom button')
    fireEvent.click(zoom[1]!)
    fireEvent.click(zoom[0]!)
    expect(blk(1).clientHeight).toBeGreaterThanOrEqual(CONTROL_MIN_PX)
    expect(steps()).toBe(open)
  })

  it('час под фокусом заняли целиком — фокус не теряется, а уходит на ближайший свободный час колонки', () => {
    const solo: Room[] = [{ id: 'r-1', name: 'Cabinet 1' }]
    const el = (m: DashCanvasModel) => (
      <DashCanvas model={m} rail={createRef<HTMLDivElement>()} waitTick={0} lineTick={0} onCard={() => {}}
        onSlot={() => {}} onNote={() => {}} drag={null} hover="" onDrag={() => {}} onHover={() => {}} onDrop={() => {}}
        fresh={new Set()} />
    )
    const r = render(el(canvas([], solo)))
    cell(10).focus()
    r.rerender(el(canvas([appt(1, '10:30', 15)], solo)))
    expect(document.activeElement).toBe(cell(10))
    r.rerender(el(canvas([appt(1, '10:00', 60)], solo)))
    expect(cell(10).disabled).toBe(true)
    expect(document.activeElement).toBe(cell(11))
  })

  it('блок правой колонки свернули — час подогнан под окно сразу, Control остаётся не ниже 34 px', () => {
    const tall = window.innerHeight
    Object.defineProperty(window, 'innerHeight', { value: 230, configurable: true })
    try {
      let railEnd = 288
      vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
        const bottom = this.closest('.rail') ? railEnd : 60
        return { left: 0, top: 0, width: 300, height: bottom, right: 300, bottom, x: 0, y: 0, toJSON: () => ({}) }
      })
      const rail = createRef<HTMLDivElement>()
      render(<>
        <DashCanvas model={canvas([ctl(1, '09:00', 15)])} rail={rail} waitTick={0} lineTick={0} onCard={() => {}}
          onSlot={() => {}} onNote={() => {}} drag={null} hover="" onDrag={() => {}} onHover={() => {}} onDrop={() => {}}
          fresh={new Set()} />
        <div className="rail" ref={rail}><details open><summary>Agenda zilei</summary></details></div>
        <details id="alien"><summary>x</summary></details>
      </>)
      act(() => { window.dispatchEvent(new Event('resize')) })
      expect(cellPx()).toBe(96)
      railEnd = 100
      fireEvent(document.getElementById('alien')!, new Event('toggle'))
      expect(cellPx()).toBe(96)
      fireEvent(document.querySelector('.rail details')!, new Event('toggle'))
      expect(cellPx()).toBe(68)
      expect(Math.floor(heightPx(blk(1)))).toBe(CONTROL_MIN_PX)
      /* колонка отпустила удержанную высоту (`Fold`): низ страницы другой — час подогнан ещё раз */
      railEnd = 288
      fireEvent(document.querySelector('.rail')!, new Event(FOLD_FREE))
      expect(cellPx()).toBe(96)
    } finally {
      Object.defineProperty(window, 'innerHeight', { value: tall, configurable: true })
    }
  })

  it('полку «De mutat» раскрыли — час подогнан под окно, свернули — вернулся; плитка в руке час не трогает', () => {
    const tall = window.innerHeight
    Object.defineProperty(window, 'innerHeight', { value: 230, configurable: true })
    try {
      let page = 230
      vi.spyOn(Element.prototype, 'scrollHeight', 'get').mockImplementation(() => page)
      vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(
        () => ({ left: 0, top: 0, width: 300, height: 60, right: 300, bottom: 60, x: 0, y: 0, toJSON: () => ({}) }))
      const rail = createRef<HTMLDivElement>()
      const grid = (shelf: boolean, held = false) => (
        <DashCanvas model={canvas([ctl(1, '09:00', 15)])} rail={rail} waitTick={0} lineTick={0} onCard={() => {}}
          onSlot={() => {}} onNote={() => {}} drag={held ? { id: 1, dk: 'd1', min: 540, dur: 15, nm: 'Popa Ion' } : null}
          hover="" onDrag={() => {}} onHover={() => {}} onDrop={() => {}} fresh={new Set()} shelf={shelf} />
      )
      const { rerender } = render(grid(false))
      expect(cellPx()).toBe(68)
      /* документ длиннее окна на высоту полки; пока её не раскрыли кнопкой, час стоит — и с плиткой в руке */
      page = 242
      rerender(grid(false, true))
      expect(cellPx()).toBe(68)
      rerender(grid(true))
      expect(cellPx()).toBe(64)
      expect(Math.floor(heightPx(blk(1)))).toBe(CONTROL_MIN_PX)
      page = 230
      rerender(grid(false))
      expect(cellPx()).toBe(68)
    } finally {
      Object.defineProperty(window, 'innerHeight', { value: tall, configurable: true })
    }
  })

  it('ширина колонки измерена — метка кабинета ушла, и плитка перемерена без неё', () => {
    heights(() => 250)
    draw(canvas([appt(1, '09:00', 60, { of: 3 }), appt(2, '09:00', 60, { col: 1, of: 3, room_id: 'r-2', room: 'Cabinet 2' })], TWO))
    expect(blk(1).querySelector('.groom')).toBeNull()
    expect(blk(1).className).not.toContain('slim')
  })
})
