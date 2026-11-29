import { cleanup, fireEvent, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { openScreen } from '../../test/openScreen'
import { loadPlaces, PlacesScreen } from './PlacesScreen'
import type { PlacesList, PlacesRow } from './waitlist'

/* Экран «Locuri eliberate» (все тарифы): места за период с исходами и переносы. Слова
   исхода — сервера (`outcome`); отбор — адресом, загрузчик перечитывает список. */

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post: vi.fn() }, loginUrl: () => '/admin/login?next=x' }
})

const ok = <T,>(data: T): ApiResult<T> => ({ data, code: '', text: '', tone: 'ok' })

function row(over: Partial<PlacesRow> = {}): PlacesRow {
  return {
    id: 1, doctor_id: 'd2', doctor: 'Dr. Elena Rusu', when: 'joi 03.12, 14:00', date: '2026-12-03',
    minutes: 45, cause: 'cancel', cause_label: 'eliberat prin anulare', state: 'filled', outcome: 'mutat',
    n: 2, by: 'Maria', closed_at: '29.11, 11:42',
    moved: { pid: 5, name: 'Popescu Ana', from: 'marți 08.12, 10:00', by: 'Maria', at: '29.11, 11:42' }, ...over,
  }
}

const DATA: PlacesList = {
  days: 30, doctor: '', kind: 'all', n: 4, keep_days: 90,
  sums: { filled: 1, open: 1, taken: 1, passed: 0, dropped: 1 },
  doctors: [{ id: 'd2', name: 'Dr. Elena Rusu' }, { id: 'd3', name: 'Dr. Ana Codreanu' }],
  rows: [
    row(),
    row({ id: 2, when: 'marți 08.12, 10:00', state: 'open', outcome: 'deschis', moved: null, by: '', closed_at: '' }),
    row({ id: 3, when: 'sâmbătă 28.11, 16:00', state: 'taken', outcome: 'ocupat manual', moved: null, by: '' }),
    row({ id: 4, when: 'vineri 20.11, 13:30', state: 'dropped', outcome: 'închis de recepție', moved: null,
      closed_at: '19.11, 10:12' }),
  ],
}

const open = (url = '/admin/locuri', navigate?: (u: string) => void) =>
  openScreen('/admin/locuri', url, <PlacesScreen {...(navigate ? { navigate } : {})} />, loadPlaces, navigate)
const rows = () => Array.from(document.querySelectorAll('tbody tr')) as HTMLElement[]

afterEach(() => { cleanup(); get.mockReset() })

describe('PlacesScreen', () => {
  it('сводка, строки с исходами сервера, перенос с «de pe», ссылка на день', async () => {
    get.mockResolvedValueOnce(ok(DATA))
    open()
    await waitFor(() => expect(rows().length).toBe(4))
    expect(Array.from(document.querySelectorAll('.dp-pls-chip')).map((c) => c.textContent))
      .toEqual(['4 locuri eliberate cu doritori', '1 mutate', '1 deschise', '1 ocupate manual', '1 închise de recepție'])
    const [won, opened, taken, dropped] = rows()
    expect(won?.textContent).toContain('Popescu Ana')
    expect(won?.textContent).toContain('de pe marți 08.12, 10:00')
    expect(won?.querySelector('.dk-lnk')?.getAttribute('href')).toBe('/admin/all?date=2026-12-03')
    expect(opened?.textContent).toContain('2 pacienți vor mai devreme — rândul este în „La recepție”')
    expect(taken?.textContent).toContain('locul a fost dat altui pacient')
    expect(dropped?.textContent).toContain('„Nu mai arăta” — Maria, 19.11, 10:12 · erau 2 doritori')
  })

  it('отбор — адресом: загрузчик спрашивает сервер с периодом, врачом и исходом', async () => {
    get.mockResolvedValue(ok(DATA))
    open('/admin/locuri?days=90&doctor=d3&kind=won')
    await waitFor(() => expect(get).toHaveBeenCalled())
    expect(get.mock.calls[0]?.[0]).toBe('/schedule/places?days=90&kind=won&doctor=d3')
  })

  it('чужое значение отбора — умолчание, а не отказ', async () => {
    get.mockResolvedValue(ok(DATA))
    open('/admin/locuri?days=5&kind=x')
    await waitFor(() => expect(get).toHaveBeenCalled())
    expect(get.mock.calls[0]?.[0]).toBe('/schedule/places?days=30&kind=all')
  })

  it('смена периода уводит на адрес с отбором', async () => {
    get.mockResolvedValue(ok(DATA))
    const nav = vi.fn()
    open('/admin/locuri', nav)
    await waitFor(() => expect(rows().length).toBe(4))
    fireEvent.change(document.querySelector('select[aria-label="Perioada"]') as HTMLSelectElement,
      { target: { value: '7' } })
    expect(nav).toHaveBeenCalledWith('/admin/locuri?days=7&kind=all')
  })

  it('пусто — слово, что значит место, и срок хранения', async () => {
    get.mockResolvedValueOnce(ok({ ...DATA, rows: [], n: 0, sums: { filled: 0, open: 0, taken: 0, passed: 0, dropped: 0 } }))
    open()
    await waitFor(() => expect(document.querySelector('.dp-pl-none')).not.toBeNull())
    expect(document.querySelector('.dp-pl-none')?.textContent).toContain('Niciun loc eliberat')
    expect(document.querySelector('.dp-places-scr > .hint')?.textContent).toContain('90 de zile')
  })
})
