import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DashBlock, DashColumn } from './dash'
import type { DocRow as RowState } from './docScroll'
import { DocRow } from './DocRow'

/* Ряд лиц главной: вид и прыжок. Состояние ряда — подделка `useDocRow`: само оно проверено в docScroll.test и
   DashCanvas.test. Ширина слота — число стенда: jsdom раскладки не знает. */

const HOURS = [9, 10, 11, 12]

function arrived(over: Partial<Extract<DashBlock, { kind: 'appt' }>> = {}): Extract<DashBlock, { kind: 'appt' }> {
  return {
    kind: 'appt', id: 1, time: '10:00', min: 600, dur: 45, busy: true, movable: true,
    top: 1, height: 0.75, col: 0, of: 1, title: '', name: 'Popa Ion', service: 'Consultație', phone: '',
    status: 'arrived', status_label: 'în cabinet', urgent: false, source: 'manual', comment: '', comment_cut: '',
    age: null, doctor: '', pid: 1, rec: false, call: '', callable: false, clickable: true,
    service_id: 'consult', service_edit: true, bg: '', bar: '', wait_since: null, ...over,
  }
}

const doc = (i: number, over: Partial<DashColumn> = {}): DashColumn => ({
  key: `k:d${i}`, id: `d${i}`, name: `Dr. Medic${i} Ion`, orphan: false, spec: 'Terapeut', off: false,
  hue: 'var(--teal)', photo: '', initials: `M${i}`, rooms: [{ id: 'r-cabinet-1', name: 'Cabinet 1' }],
  room: 'Cabinet 1', count: 2, free: null, occupancy: null, title: '', cells: [true, true, false, true],
  blocks: [], relink: null, ...over,
})
const off = (i: number) => doc(i, { cells: [false, false, false, false], count: 0 })

/** `n` работающих, за ними `s` неработающих — как канва кладёт колонки. */
const cols = (n: number, s = 0) => [...Array.from({ length: n }, (_, i) => doc(i)),
  ...Array.from({ length: s }, (_, i) => off(n + i))]

const state = (over: Partial<RowState> = {}): RowState => ({
  row: { k: 4, colw: 205 }, first: 0, at: 0, last: 4, whole: over.at ?? 0, end: false, step: vi.fn(), go: vi.fn(), ...over,
})

function slot(width: number): HTMLElement {
  const el = document.createElement('div')
  Object.defineProperty(el, 'clientWidth', { value: width, configurable: true })
  return el
}

function show(columns: DashColumn[], n: number, docs: RowState, width = 600, today = true) {
  const onLit = vi.fn()
  render(<DocRow columns={columns} n={n} docs={docs} box={slot(width)} hours={HOURS} today={today} from={9 * 60}
    onLit={onLit} />)
  return { onLit }
}

const faces = () => Array.from(document.querySelectorAll<HTMLButtonElement>('.drow > .drow-faces > .drow-av, .drow > .drow-av'))
const frame = () => document.querySelector<HTMLElement>('.drow-faces')!.style
const pointer = (el: Element, type: string) => {
  const e = new MouseEvent('pointerover', { bubbles: true })
  Object.assign(e, { pointerType: type })
  act(() => { el.dispatchEvent(e) })
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('ряд лиц: что видно', () => {
  it('работающие по порядку клиники в рамке окна ряда, неработающие — после черты, пунктиром', () => {
    show(cols(7, 1), 7, state({ first: 2, at: 2, last: 4 }))
    expect(faces().map((f) => f.textContent)).toEqual(['M0', 'M1', 'M2', 'M3', 'M4', 'M5', 'M6', 'M7'])
    expect(frame().getPropertyValue('--fr')).toBe('2')
    expect(frame().getPropertyValue('--k')).toBe('4')
    expect(document.querySelector('.drow-sep')).not.toBeNull()
    expect(faces().at(-1)!.classList.contains('off')).toBe(true)
    expect(faces().filter((f) => f.classList.contains('off'))).toHaveLength(1)
    expect(faces()[2]!.getAttribute('aria-label')).toBe('Dr. Medic2 Ion · pe ecran')
    expect(faces()[6]!.getAttribute('aria-label')).toBe('Dr. Medic6 Ion')
    expect(faces()[7]!.getAttribute('aria-label')).toBe('Dr. Medic7 Ion · nu lucrează azi')
    /* счётчика в ряду нет — он у полосы ряда */
    expect(document.querySelector('.drow')!.textContent).not.toMatch(/din/)
  })

  it('у конца ряда рамка — на последних работающих, неработающие тоже «на экране»', () => {
    show(cols(7, 1), 7, state({ first: 3, at: 4, last: 4, end: true }))
    expect(frame().getPropertyValue('--fr')).toBe('3')
    expect(faces()[7]!.getAttribute('aria-label')).toBe('Dr. Medic7 Ion · nu lucrează azi')
  })
})

describe('ряд лиц: щелчок — прыжок', () => {
  it('за правым краем — последним видимым, за левым — первым, видимый — на месте, неработающий — конец ряда', () => {
    const docs = state({ first: 2, at: 2, last: 4 })
    const { onLit } = show(cols(7, 1), 7, docs)
    fireEvent.click(faces()[6]!)
    fireEvent.click(faces()[0]!)
    fireEvent.click(faces()[3]!)
    fireEvent.click(faces()[7]!)
    expect(vi.mocked(docs.go).mock.calls.map((c) => c[0])).toEqual([3, 0, 2, 4])
    /* подсветка колонки — по номеру колонки канвы */
    expect(onLit.mock.calls.map((c) => c[0])).toEqual([6, 0, 3, 7])
  })

  it('у конца ряда за несколькими полосами урезанный врач — ряд возвращается к нему, целый — на месте', () => {
    const docs = state({ first: 5, at: 4, last: 4, whole: 5, end: true })
    show(cols(7, 9), 7, docs)
    fireEvent.click(faces()[4]!)
    fireEvent.click(faces()[5]!)
    expect(vi.mocked(docs.go).mock.calls.map((c) => c[0])).toEqual([3, 4])
  })

  it('Enter на лице — тот же прыжок (кнопка)', () => {
    const docs = state()
    show(cols(7), 7, docs)
    expect(faces()[5]!.tagName).toBe('BUTTON')
    expect(faces()[5]!.getAttribute('type')).toBe('button')
  })
})

describe('ряд лиц: карточка врача', () => {
  it('наведение мышью: имя, кабинет и часы, записи и «liber», кто в кресле и до скольки, подсказка щелчка', () => {
    const columns = cols(7)
    columns[5] = doc(5, { blocks: [arrived(), arrived({ id: 2, min: 540, name: 'Rusu Ana' })] })
    show(columns, 7, state())
    pointer(faces()[5]!, 'mouse')
    const tip = screen.getByRole('tooltip')
    expect(tip.textContent).toContain('Dr. Medic5 Ion')
    expect(tip.textContent).toContain('Terapeut')
    expect(tip.querySelector('.dt-room')!.textContent).toBe('C1')
    expect(tip.textContent).toContain('09:00–13:00')
    expect(tip.textContent).toContain('2 programări')
    expect(tip.textContent).toContain('În cabinet acum: Popa Ion, până la 10:45')
    expect(tip.querySelector('.dt-ft')!.textContent).toBe('Clic — aduce coloana pe ecran')
    expect(faces()[5]!.getAttribute('aria-describedby')).toBe(tip.id)
    act(() => { faces()[5]!.dispatchEvent(new MouseEvent('pointerout', { bubbles: true })) })
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('«liber» — та же функция, что у шапки врача; врач на экране — «arată coloana»; в кресле никого — так и сказано', () => {
    show(cols(7), 7, state())
    pointer(faces()[1]!, 'mouse')
    const tip = screen.getByRole('tooltip')
    expect(tip.textContent).toContain('2 programări · liber acum')
    expect(tip.textContent).toContain('Nimeni în cabinet acum')
    expect(tip.querySelector('.dt-ft')!.textContent).toBe('Pe ecran · clic — arată coloana')
  })

  it('не сегодня — о кресле ни слова; неработающий — «Nu lucrează», щелчок ведёт в конец ряда', () => {
    show(cols(7, 1), 7, state(), 600, false)
    pointer(faces()[2]!, 'mouse')
    expect(screen.getByRole('tooltip').textContent).not.toMatch(/cabinet acum/)
    pointer(faces()[7]!, 'mouse')
    const tip = screen.getByRole('tooltip')
    expect(tip.querySelector('.dt-off')!.textContent).toBe('Nu lucrează')
    expect(tip.querySelector('.dt-ft')!.textContent).toBe('Clic — la capătul rândului')
  })

  it('касание пальцем — карточки нет, сразу прыжок', () => {
    const docs = state()
    show(cols(7), 7, docs)
    pointer(faces()[6]!, 'touch')
    expect(screen.queryByRole('tooltip')).toBeNull()
    fireEvent.click(faces()[6]!)
    expect(docs.go).toHaveBeenCalledWith(3)
    expect(screen.queryByRole('tooltip')).toBeNull()
  })

  it('фокус с клавиатуры — карточка; на сенсорном экране (hover: none) фокус её не открывает', () => {
    show(cols(7), 7, state())
    act(() => { faces()[4]!.focus() })
    expect(screen.getByRole('tooltip').textContent).toContain('Dr. Medic4 Ion')
    act(() => { faces()[4]!.blur() })
    expect(screen.queryByRole('tooltip')).toBeNull()
    cleanup()
    vi.stubGlobal('matchMedia', (q: string) => ({ matches: q.includes('hover: none'), media: q,
      addEventListener: () => {}, removeEventListener: () => {} }))
    show(cols(7), 7, state())
    act(() => { faces()[4]!.focus() })
    expect(screen.queryByRole('tooltip')).toBeNull()
  })
})

describe('ряд лиц: «+N» — кто не влез', () => {
  /* 13 работающих и 2 неработающих в 330 px: 7 лиц и «+8» */
  it('тесно — сперва уходят неработающие, потом хвост; рамка — всегда лицами', () => {
    show(cols(13, 2), 13, state({ last: 10 }), 330)
    expect(faces()).toHaveLength(7)
    const more = document.querySelector<HTMLButtonElement>('.drow-more')!
    expect(more.textContent).toBe('+8')
    expect(more.getAttribute('aria-label')).toBe('Încă 8 medici')
    expect(more.getAttribute('aria-expanded')).toBe('false')
    expect(document.querySelector('.drow-sep')).toBeNull()
  })

  it('ряд и квадратики статусов вместе на 1366, 15 врачей: места меньше — меньше лиц, «+N» больше', () => {
    /* замер стенда (засев grid_seed: 14 работающих и выходной): слот 493 px; квадратики пункта 13 (130 px + 8) — 355 */
    show(cols(14, 1), 14, state({ last: 10 }), 493)
    expect(faces()).toHaveLength(11)
    expect(document.querySelector('.drow-more')!.textContent).toBe('+4')
    cleanup()
    show(cols(14, 1), 14, state({ last: 10 }), 355)
    expect(faces()).toHaveLength(8)
    expect(document.querySelector('.drow-more')!.textContent).toBe('+7')
    expect(frame().getPropertyValue('--k')).toBe('4')
  })

  it('пациент в кабинете дольше своей записи — в карточке «în cabinet», как в шапке врача', () => {
    const columns = cols(7)
    columns[1] = doc(1, { blocks: [arrived({ min: 510, dur: 15 })] })
    show(columns, 7, state())
    pointer(faces()[1]!, 'mouse')
    expect(screen.getByRole('tooltip').textContent).toContain('2 programări · în cabinet')
  })

  it('рамка ушла за окно лиц — окно идёт следом страницей, спрятанные слева — своим «+N»', () => {
    show(cols(13, 2), 13, state({ first: 6, at: 6, last: 10 }), 330)
    const shown = faces().map((f) => f.textContent)
    expect(shown).toEqual(['M6', 'M7', 'M8', 'M9', 'M10', 'M11'])
    expect(Array.from(document.querySelectorAll('.drow-more')).map((m) => m.textContent)).toEqual(['+6', '+3'])
  })

  it('щелчок по «+N» — список спрятанных: фамилия, кабинет, часы, «liber»; неработающие — под своей строкой', () => {
    show(cols(13, 2), 13, state({ last: 10 }), 330)
    fireEvent.click(document.querySelector('.drow-more')!)
    const menu = screen.getByRole('menu')
    const items = screen.getAllByRole('menuitem')
    expect(items.map((i) => i.querySelector('strong')!.textContent)).toEqual(
      ['Medic7', 'Medic8', 'Medic9', 'Medic10', 'Medic11', 'Medic12', 'Medic13', 'Medic14'])
    expect(items[0]!.querySelector('small')!.textContent).toBe('C1 · 09:00–13:00 · liber acum')
    expect(menu.querySelector('.drow-lh')!.textContent).toBe('Nu lucrează azi')
    expect(items[7]!.querySelector('small')!.textContent).toBe('nu lucrează azi')
    expect(document.activeElement).toBe(items[0])
    expect(document.querySelector('.drow-more')!.getAttribute('aria-expanded')).toBe('true')
  })

  it('строка списка — прыжок, список закрыт; Esc — закрыт, фокус на «+N»; щелчок мимо — закрыт', () => {
    const docs = state({ last: 10 })
    const { onLit } = show(cols(13, 2), 13, docs, 330)
    const more = document.querySelector<HTMLButtonElement>('.drow-more')!
    fireEvent.click(more)
    fireEvent.click(screen.getAllByRole('menuitem')[3]!)
    expect(docs.go).toHaveBeenCalledWith(7)
    expect(onLit).toHaveBeenCalledWith(10)
    expect(screen.queryByRole('menu')).toBeNull()
    fireEvent.click(more)
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'ArrowDown' })
    expect(document.activeElement).toBe(screen.getAllByRole('menuitem')[1])
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' })
    expect(screen.queryByRole('menu')).toBeNull()
    expect(document.activeElement).toBe(more)
    fireEvent.click(more)
    fireEvent.pointerDown(document.body)
    expect(screen.queryByRole('menu')).toBeNull()
  })
})
