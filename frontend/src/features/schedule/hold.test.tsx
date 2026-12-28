import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { canvasHold, holdOf, type DashCanvasModel, type DashNote } from './dash'
import type { HoldView } from './day'
import { HoldTile } from './HoldTile'
import { SlotDialog, type Fail } from './SlotDialog'

const ASK = 'Eliberați ora 11:15–12:00?'
const HOLD: HoldView = { id: 40, by: 'Ana <b>Probă</b>', interval: '11:15–12:00', at: '08.12, 14:26',
  actions: [{ to: 'cancelled', cls: 'b-cancel', label: 'Eliberează ora', confirm: ASK }] }
const BLOCK = { kind: 'note', id: 40, time: '11:15', min: 675, dur: 45, busy: true, movable: true, status: 'confirmed',
  top: 2.25, height: 0.75, col: 0, of: 1, title: 'Rezervat', text: 'Rezervat', label: 'Rezervat · 11:15–12:00',
  room_id: 'r-1', hold: HOLD } as DashNote & { hold: HoldView }
const CANVAS = { hours: [], columns: [{ key: 'k:d2', id: 'd2', name: 'Dr. Ion', blocks: [BLOCK], cells: [] }] } as unknown as DashCanvasModel
const FORM = { services: [{ id: 'consult', label: 'Consultație', dur: 60 }], durations: [30, 45, 60], birth_max: '2026-12-08' }

const onClose = vi.fn()
afterEach(() => { cleanup(); onClose.mockClear(); vi.restoreAllMocks() })

const text = () => document.body.textContent ?? ''
const input = (ph: string) => document.querySelector(`dialog input[placeholder="${ph}"]`) as HTMLInputElement
const NAME = 'Nume, telefon sau nr. fișei'
const go = () => document.querySelector('dialog form button:not([type="button"])') as HTMLButtonElement
const free = () => document.querySelector('.dp-holdfree button') as HTMLButtonElement

function show(onAdd = vi.fn<(b: unknown, f: Fail) => Promise<boolean>>(async () => true),
  onFree = vi.fn<(id: number, to: string, f: Fail) => Promise<boolean>>(async () => true)) {
  const slot = canvasHold(CANVAS, 40)!
  render(<SlotDialog open slot={slot} date="2026-12-08" form={FORM} noteEnds={[12]} taken={[BLOCK]} busy={false}
    hold={holdOf(slot)} onFree={onFree} onClose={onClose} onAdd={onAdd} onNote={vi.fn(async () => true)} />)
  return { onAdd, onFree }
}
const fill = () => {
  fireEvent.change(input(NAME), { target: { value: 'Ion Popa' } })
  fireEvent.change(input('Telefon'), { target: { value: '069000000' } })
}

describe('плитка брони', () => {
  const tile = (onOpen = vi.fn()) => {
    render(<HoldTile block={BLOCK} pos={{}} fx="" grab={{}} onOpen={onOpen} />)
    return { el: document.querySelector('.gappt.ghold') as HTMLElement, onOpen }
  }

  it('слово, часы, кто поставил; имя сотрудника — текстом, не разметкой', () => {
    const { el } = tile()
    expect(el.textContent).toContain('Rezervat · 11:15–12:00')
    expect(el.textContent).toContain('Ana <b>Probă</b>, de pe telefon')
    expect(el.textContent).toContain('Completează pacientul')
    expect(el.dataset.appt).toBe('40')
    expect(el.classList.contains('gnote')).toBe(true)
  })

  it('открывают щелчок, Enter и пробел', () => {
    const { el, onOpen } = tile()
    fireEvent.click(el)
    fireEvent.keyDown(el, { key: 'Enter' })
    fireEvent.keyDown(el, { key: ' ' })
    fireEvent.keyDown(el, { key: 'a' })
    expect(onOpen.mock.calls).toEqual([[40], [40], [40]])
    expect(el.tabIndex).toBe(0)
  })
})

describe('окно «Completează pacientul»', () => {
  it('час, врач и длительность брони; кто и когда поставил; заметки здесь нет', () => {
    show()
    expect(document.querySelector('.dlg-head span')?.textContent).toBe('Dr. Ion — 11:15')
    expect(document.querySelector('.dp-holdband')?.textContent)
      .toBe('Rezervat de pe telefon, fără pacientAna <b>Probă</b> · 08.12, 14:26. Ora este păstrată — completați pacientul și salvați.')
    expect((document.querySelector('.dp-dur') as HTMLSelectElement).value).toBe('45')
    expect(document.querySelector('.dlg-tabs')).toBeNull()
    expect(document.querySelector('dialog .banner.err')).toBeNull()
    expect(go().disabled).toBe(false)
  })

  it('запись уходит прежним путём с номером брони и её длительностью', async () => {
    const { onAdd } = show()
    fill()
    await act(async () => { fireEvent.click(go()) })
    expect(onAdd.mock.calls[0]?.[0]).toMatchObject({ date: '2026-12-08', time: '11:15', doctor: 'd2', duration: 45, hold: 40, name: 'Ion Popa' })
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('«было» — час и врач открытого окна, даже когда минуту в окне сменили', async () => {
    const { onAdd } = show()
    fill()
    fireEvent.click([...document.querySelectorAll<HTMLButtonElement>('dialog form button[type="button"]')].find((b) => b.textContent === ':10')!)
    await act(async () => { fireEvent.click(go()) })
    expect(onAdd.mock.calls[0]?.[0]).toMatchObject({ time: '11:10', hold: 40,
      was: { date: '2026-12-08', time: '11:15', doctor: 'd2', status: 'confirmed' } })
  })

  it.each(['hold_taken', 'hold_gone', 'appt_moved'])('отказ %s: слова сервера в окне, набранное цело', async (code) => {
    show(vi.fn(async (_b: unknown, f: Fail) => { f(`cuvinte ${code}`, code); return false }))
    fill()
    await act(async () => { fireEvent.click(go()) })
    expect(document.querySelector('dialog .banner.err')?.textContent).toBe(`cuvinte ${code}`)
    expect(input(NAME).value).toBe('Ion Popa')
    expect(input('Telefon').value).toBe('069000000')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('«Eliberează ora» спрашивает словами сервера; «нет» не шлёт ничего', async () => {
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const { onFree } = show()
    await act(async () => { fireEvent.click(free()) })
    expect(ask).toHaveBeenCalledWith(ASK)
    expect(onFree).not.toHaveBeenCalled()
    ask.mockReturnValue(true)
    await act(async () => { fireEvent.click(free()) })
    expect(onFree.mock.calls[0]?.slice(0, 2)).toEqual([40, 'cancelled'])
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it.each([['вписали', true], ['закрыли без записи', false]])('пришли с клавиатуры, %s — фокус', async (_n, filled) => {
    const col = document.createElement('div')
    col.className = 'gcol'
    col.dataset.dk = 'd2'
    col.innerHTML = '<button class="gcell" data-h="11"></button><button class="gcell" data-h="12"></button><i tabindex="0"></i>'
    document.body.append(col)
    const tile = col.querySelector('i')!
    const real = tile.matches.bind(tile)
    tile.matches = (sel: string) => sel === ':focus-visible' || real(sel)
    tile.focus()
    const slot = canvasHold(CANVAS, 40)!
    const Host = () => {
      const [open, setOpen] = useState(true)
      return <SlotDialog open={open} slot={slot} date="2026-12-08" form={FORM} noteEnds={[12]} taken={[BLOCK]} busy={false}
        hold={holdOf(slot)} onClose={() => setOpen(false)} onAdd={async () => true} onNote={async () => true} />
    }
    render(<Host />)
    fill()
    await act(async () => { fireEvent.click(filled ? go() : document.querySelector('.dlg-head button')!) })
    expect(document.activeElement).toBe(filled ? col.querySelector('[data-h="11"]') : tile)
    col.remove()
  })

  it('освобождать поздно — отказ в окне, окно открыто', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    show(undefined, vi.fn(async (_i: number, _t: string, f: Fail) => { f('are deja pacient', 'hold_taken'); return false }))
    await act(async () => { fireEvent.click(free()) })
    expect(text()).toContain('are deja pacient')
    expect(onClose).not.toHaveBeenCalled()
  })
})

it('окно без брони — прежнее: вкладки на месте, ни полосы, ни кнопки, ни поля `hold` в записи', async () => {
  const onAdd = vi.fn<(b: unknown, f: Fail) => Promise<boolean>>(async () => true)
  render(<SlotDialog open slot={{ dk: 'd2', name: 'Dr. Ion', hour: '11:00' }} date="2026-12-08" form={FORM} noteEnds={[12]}
    taken={[]} busy={false} onClose={onClose} onAdd={onAdd} onNote={vi.fn(async () => true)} />)
  expect(document.querySelectorAll('.dlg-tabs .tabbtn')).toHaveLength(2)
  expect(document.querySelector('.dp-holdband, .dp-holdfree')).toBeNull()
  fill()
  await act(async () => { fireEvent.click(go()) })
  expect(onAdd).toHaveBeenCalledTimes(1)
  expect(onAdd.mock.calls[0]?.[0]).not.toHaveProperty('hold')
  expect(onAdd.mock.calls[0]?.[0]).not.toHaveProperty('was')
  expect(onAdd.mock.calls[0]?.[0]).not.toHaveProperty('duration')
})

it('заметка стойки и визит бронью не считаются', () => {
  const note: DashNote = { ...BLOCK }
  delete note.hold
  const c = { ...CANVAS, columns: [{ ...CANVAS.columns[0]!, blocks: [note] }] } as DashCanvasModel
  expect(canvasHold(c, 40)).toBeNull()
  expect(canvasHold(CANVAS, 41)).toBeNull()
  expect(holdOf({ dk: 'd2', name: 'x', hour: '10:00' })).toBeUndefined()
})

