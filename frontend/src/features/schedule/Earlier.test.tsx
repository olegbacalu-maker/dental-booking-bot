import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../types/api'
import { CardDialog } from './CardDialog'
import type { VisitCardView } from './day'
import { EarlierRow, PlacesSection } from './Earlier'
import { SlotDialog, type Fail } from './SlotDialog'
import type { DeskEarlier, Place } from './waitlist'

/* «Vrea mai devreme»: галочка окна часа, строка окна визита, раздел главной.
   Кому место подходит и чем кончилась команда — решает сервер: здесь только то, что
   рисует и шлёт экран. «Mută» — два нажатия: проба, потом перенос; отказ — словом
   сервера на месте строки «acum». */

const { post } = vi.hoisted(() => ({ post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get: vi.fn(), post } }
})

const okRes = { data: undefined, code: '', text: '', tone: 'ok' }
const refuse = (code: string, text: string) => new ApiError({ kind: 'conflict', code, text }, code)

afterEach(() => { cleanup(); post.mockReset(); localStorage.clear() })

/* ---------- окно часа: третья галочка ---------- */
const FORM = { services: [{ id: 'consult', label: 'Consultație' }], birth_max: '2026-10-17' }
const SLOT = { dk: 'd2', name: 'Dr. Ion', hour: '10:00' }

function slot(onAdd: (b: unknown, f: Fail) => Promise<boolean>) {
  return render(<SlotDialog open slot={SLOT} date="2026-10-17" form={FORM} noteEnds={[11]} taken={[]}
    busy={false} onClose={() => {}} onAdd={onAdd} onNote={async () => true} />)
}
const label = (t: string) => Array.from(document.querySelectorAll('dialog label.nophone'))
  .find((l) => l.textContent?.includes(t))?.querySelector('input') as HTMLInputElement
const fill = () => {
  fireEvent.change(document.querySelector('dialog input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLElement,
    { target: { value: 'Ion Popa' } })
  fireEvent.change(document.querySelector('dialog input[placeholder="Telefon"]') as HTMLElement,
    { target: { value: '069000000' } })
}
const send = () => document.querySelector('dialog form button:not([type="button"])') as HTMLButtonElement

describe('окно часа: галочка «vrea mai devreme»', () => {
  it('третьей в ряду; нетронутая — в теле поля нет', async () => {
    const onAdd = vi.fn<(b: unknown, f: Fail) => Promise<boolean>>(async () => true)
    slot(onAdd)
    expect(Array.from(document.querySelectorAll('dialog label.nophone')).map((l) => l.textContent?.trim()))
      .toEqual(['fără telefon', 'vrea mai devreme'])
    fill()
    await act(async () => { fireEvent.click(send()) })
    expect(onAdd.mock.calls[0]?.[0]).not.toHaveProperty('earlier')
  })

  it('поставленная — `earlier: true` в теле', async () => {
    const onAdd = vi.fn<(b: unknown, f: Fail) => Promise<boolean>>(async () => true)
    slot(onAdd)
    fill()
    fireEvent.click(label('vrea mai devreme'))
    await act(async () => { fireEvent.click(send()) })
    expect(onAdd.mock.calls[0]?.[0]).toMatchObject({ earlier: true })
  })

  it('«fără telefon» выключает её и снимает поле: звонить о месте некому', async () => {
    const onAdd = vi.fn<(b: unknown, f: Fail) => Promise<boolean>>(async () => true)
    slot(onAdd)
    fireEvent.click(label('vrea mai devreme'))
    fireEvent.click(label('fără telefon'))
    expect(label('vrea mai devreme').disabled).toBe(true)
    expect(label('vrea mai devreme').checked).toBe(false)
    fireEvent.change(document.querySelector('dialog input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLElement,
      { target: { value: 'Ion Popa' } })
    await act(async () => { fireEvent.click(send()) })
    expect(onAdd.mock.calls[0]?.[0]).not.toHaveProperty('earlier')
  })
})

/* ---------- окно визита: строка под «Confirmare telefonică» ---------- */
function card(over: Partial<VisitCardView> = {}): VisitCardView {
  return {
    time: '09:00', name: 'Ion Popa', service: 'Consultație', doctor: 'Dr. Activ Doi',
    phone: '069000000', age: 41, comment: '', status: 'confirmed', pid: 7, rec: false,
    call: '', callable: true, service_id: 'consult', service_edit: true, ...over,
  }
}
const visit = (c: VisitCardView, onEarlier?: (on: boolean) => Promise<boolean>) =>
  render(<CardDialog open id={1} card={c} actions={[]} back="/admin" busy={false} onClose={() => {}}
    onComment={async () => true} onStatus={async () => true} {...(onEarlier ? { onEarlier } : {})} />)
const row = () => document.querySelector('dialog .dp-card-early')

describe('окно визита: «Vrea mai devreme»', () => {
  it('стоит — «Da», подстрочник с днём и автором; щелчок снимает', async () => {
    const onEarlier = vi.fn(async () => true)
    visit(card({ earlier: { on: true, since: '27.11', by: 'Maria' } }), onEarlier)
    expect(row()?.querySelector('button')?.textContent?.trim()).toBe('Da')
    expect(row()?.querySelector('.dp-card-early-s')?.textContent).toBe('din 27.11 · Maria')
    fireEvent.click(row()?.querySelector('button') as HTMLButtonElement)
    expect(onEarlier).toHaveBeenCalledWith(false)
  })

  it('не стоит — «Bifează» и что будет; щелчок ставит', () => {
    const onEarlier = vi.fn(async () => true)
    visit(card({ earlier: { on: false, since: '', by: '' } }), onEarlier)
    expect(row()?.querySelector('.dp-card-early-s')?.textContent)
      .toBe('rândul apare la recepție când se eliberează un loc')
    fireEvent.click(row()?.querySelector('button') as HTMLButtonElement)
    expect(onEarlier).toHaveBeenCalledWith(true)
  })

  it('снялась сама при переносе раньше — слово сервера в подстрочнике', () => {
    visit(card({ earlier: { on: false, since: '', by: '' },
      earlier_gone: { kind: 'moved', text: 'Mutată mai devreme, de pe luni 14.12, 09:30.' } }))
    expect(row()?.querySelector('.dp-card-early-s')?.textContent).toBe('Mutată mai devreme, de pe luni 14.12, 09:30.')
  })

  it('визит закрыт — строки-переключателя нет, только слово сервера', () => {
    visit(card({ status: 'done', earlier: null,
      earlier_gone: { kind: 'done', text: 'Vrea mai devreme: nu mai este valabil — vizita s-a încheiat.' } }))
    expect(row()?.className).toContain('off')
    expect(row()?.querySelector('button')).toBeNull()
    expect(row()?.textContent).toContain('vizita s-a încheiat')
  })

  it('сервер не положил — строки нет', () => {
    visit(card({ earlier: null }))
    expect(row()).toBeNull()
  })

  it('EarlierRow без команды — кнопка выключена', () => {
    render(<EarlierRow mark={{ on: true, since: '01.12', by: 'Ana' }} gone={null} busy={false} />)
    expect((document.querySelector('.dp-card-early button') as HTMLButtonElement).disabled).toBe(true)
  })
})

/* ---------- раздел главной ---------- */
const PLACE: Place = {
  id: 7, doctor_id: 'd2', doctor: 'Dr. Elena Rusu', when: 'joi 03.12, 14:00', date: '2026-12-03',
  time: '14:00', minutes: 45, cause: 'cancel', n: 2,
  people: [
    { appt: 11, pid: 1, q: 1, name: 'Popescu Ana', phone: '069112233', now: 'marți 08.12, 10:00' },
    { appt: 12, pid: 2, q: 2, name: 'Ionescu Maria', phone: '078440120', now: 'joi 10.12, 11:30' },
  ],
}
const desk = (over: Partial<DeskEarlier> = {}): DeskEarlier =>
  ({ n: 1, n_wait: 3, places: [PLACE], moved: [], waiting: [], ...over })
const section = (e: DeskEarlier | undefined, onDone = () => {}) => {
  localStorage.setItem('dp_fold:places', '1')
  return render(<PlacesSection earlier={e} busy={false} onDone={onDone} />)
}
const moveBtn = (i: number) => document.querySelectorAll('.dp-pl-move')[i] as HTMLButtonElement

describe('раздел «Locuri eliberate»', () => {
  it('никто не хочет раньше и переносов нет — раздела нет', () => {
    section(desk({ n: 0, n_wait: 0, places: [] }))
    expect(document.querySelector('.dp-places')).toBeNull()
    cleanup()
    section(undefined)
    expect(document.querySelector('.dp-places')).toBeNull()
  })

  it('свёрнут по умолчанию — заголовок с числом мест', () => {
    render(<PlacesSection earlier={desk()} busy={false} onDone={() => {}} />)
    const det = document.querySelector('.dp-places details') as HTMLDetailsElement
    expect(det.open).toBe(false)
    expect(det.querySelector('summary')?.textContent).toContain('Locuri eliberate')
    expect(det.querySelector('.dk-cnt')?.textContent).toBe('1 loc')
  })

  it('якорь повода колокольчика раскрывает свёрнутый раздел и запоминает это', async () => {
    localStorage.setItem('dp_fold:places', '0')
    Element.prototype.scrollIntoView = vi.fn()
    await act(async () => {
      render(<PlacesSection earlier={desk()} busy={false} onDone={() => {}} hash="#locuri-eliberate" />)
    })
    expect((document.querySelector('.dp-places details') as HTMLDetailsElement).open).toBe(true)
    expect(localStorage.getItem('dp_fold:places')).toBe('1')
    expect(document.getElementById('locuri-eliberate')).not.toBeNull()
  })

  it('мест нет, желающие есть — раздел стоит: «0 locuri» и кто ждёт', () => {
    section(desk({ n: 0, places: [], waiting: [{ appt: 1, pid: 1, name: 'Popescu Ana', doctor: 'Dr. Elena Rusu' }] }))
    expect(document.querySelector('.dk-cnt')?.textContent).toBe('0 locuri')
    expect(document.querySelector('.dp-pl-none')?.textContent).toContain('Popescu Ana · Dr. Elena Rusu')
  })

  it('место: день и час, врач, минуты, очередь с телефоном и нынешней записью', () => {
    section(desk())
    const pl = document.querySelector('.dp-pl') as HTMLElement
    expect(pl.querySelector('.dp-pl-t')?.textContent).toBe('Loc liber joi 03.12, 14:00')
    expect(pl.textContent).toContain('Dr. Elena Rusu · 45 min')
    expect(pl.textContent).toContain('2 pacienți vor mai devreme — în ordinea cererii')
    expect(Array.from(pl.querySelectorAll('.dp-pl-p b')).map((b) => b.textContent)).toEqual(['Popescu Ana', 'Ionescu Maria'])
    expect(pl.querySelector('.dp-pl-tel')?.getAttribute('href')).toBe('tel:069112233')
    expect(pl.textContent).toContain('acum: marți 08.12, 10:00')
  })

  it('«Mută» — проба, потом «Confirmă: joi 14:00», второе нажатие переносит', async () => {
    post.mockResolvedValue(okRes)
    const onDone = vi.fn()
    section(desk(), onDone)
    await act(async () => { fireEvent.click(moveBtn(0)) })
    expect(post).toHaveBeenLastCalledWith('/schedule/places/7/probe', { appt: 11 })
    expect(moveBtn(0).textContent).toBe(' Confirmă: joi 14:00')
    expect(moveBtn(1).disabled).toBe(true)
    expect(document.querySelector('.dp-pl-cancel')?.textContent).toBe('Renunță')
    await act(async () => { fireEvent.click(moveBtn(0)) })
    expect(post).toHaveBeenLastCalledWith('/schedule/places/7/move', { appt: 11 })
    expect(onDone).toHaveBeenCalled()
  })

  it('«Renunță» возвращает «Mută» и строку «acum»', async () => {
    post.mockResolvedValue(okRes)
    section(desk())
    await act(async () => { fireEvent.click(moveBtn(0)) })
    fireEvent.click(document.querySelector('.dp-pl-cancel') as HTMLButtonElement)
    expect(moveBtn(0).textContent).toBe(' Mută')
    expect(document.querySelector('.dp-pl-p')?.textContent).toContain('acum: marți 08.12, 10:00')
  })

  it('отказ — словом сервера на месте «acum», кнопка выключена', async () => {
    post.mockRejectedValue(refuse('wl_taken', 'Locul a fost ocupat'))
    section(desk())
    await act(async () => { fireEvent.click(moveBtn(0)) })
    const r = document.querySelector('.dp-pl-p') as HTMLElement
    expect(r.querySelector('.dp-pl-no')?.textContent).toContain('Locul a fost ocupat')
    expect(r.textContent).not.toContain('acum:')
    expect(moveBtn(0).disabled).toBe(true)
  })

  it('крестик закрывает место и спрашивает канал', async () => {
    post.mockResolvedValue(okRes)
    const onDone = vi.fn()
    section(desk(), onDone)
    await act(async () => { fireEvent.click(document.querySelector('.dp-pl-x') as HTMLButtonElement) })
    expect(post).toHaveBeenLastCalledWith('/schedule/places/7/drop', {})
    expect(onDone).toHaveBeenCalled()
  })

  it('место ушло из конверта — призрак стоит, потом уходит сам', async () => {
    vi.useFakeTimers()
    try {
      const r = section(desk())
      r.rerender(<PlacesSection earlier={desk({ n: 0, places: [] })} busy={false} onDone={() => {}} />)
      expect(document.querySelector('.dp-pl.gone')?.textContent).toContain('Locul nu mai este liber')
      await act(async () => { vi.advanceTimersByTime(4100) })
      expect(document.querySelector('.dp-pl.gone')).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('«Mutări azi» — число и строки, ссылка на экран', () => {
    section(desk({ moved: [{ id: 1, pid: 1, name: 'Popescu Ana', doctor: 'Dr. Elena Rusu', to: 'joi 03.12, 14:00',
      date: '2026-12-03', from: 'marți 08.12, 10:00', by: 'Maria' }] }))
    expect(document.querySelector('.dp-pl-moved b')?.textContent).toBe('Mutări azi: 1')
    expect(document.querySelector('.dp-pl-m')?.textContent).toContain('joi 03.12, 14:00 · de pe marți 08.12, 10:00 · Maria')
    expect(document.querySelector('.dp-pl-foot a')?.getAttribute('href')).toBe('/admin/locuri')
  })
})

describe('сеть молчит', () => {
  it('проба без ответа — общая фраза, не код', async () => {
    post.mockRejectedValue(new Error('offline'))
    section(desk())
    await act(async () => { fireEvent.click(moveBtn(0)) })
    await waitFor(() => expect(document.querySelector('.dp-pl-no')?.textContent).toContain('încercați din nou'))
  })
})
