import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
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

  it('отказ в праве при загрузке — уход на главную словом кода; экран не монтируется', async () => {
    get.mockRejectedValueOnce(new ApiError({ kind: 'forbidden', code: 'no_access', text: 'Nu aveți acces' }, 'f'))
    const navigate = vi.fn()
    open('/admin/locuri', navigate)
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/admin?msg=no_access'))
    expect(document.querySelector('.dp-places-scr')).toBeNull()
  })

  it('движок не ответил — «Reîncearcă» спрашивает заново', async () => {
    get.mockRejectedValueOnce(new ApiError({ kind: 'network', detail: 'x' }, 'x'))
    get.mockResolvedValueOnce(ok(DATA))
    open()
    fireEvent.click(await screen.findByRole('button', { name: /Reîncearcă/ }))
    await waitFor(() => expect(rows().length).toBe(4))
  })
})

/* SMS о месте (Premium): плашка «N SMS despre locuri», колонка «SMS», «automat», судьба SMS «mutată». */
describe('PlacesScreen — SMS о месте', () => {
  const SMS: PlacesList = {
    ...DATA,
    sms: { on: true, n: 7 },
    rows: [
      row({ sms: { sent: 3, asked: 1, hold: '', hold_text: '' },
        moved: { pid: 5, appt: 11, name: 'Popescu Ana', from: 'marți 08.12, 10:00', by: 'automat', at: '29.11, 11:42',
          sms: 'undelivered', sms_text: 'SMS nelivrat — sunați pacientul' } }),
      row({ id: 2, state: 'open', outcome: 'deschis', moved: null, by: '', closed_at: '',
        sms: { sent: 0, asked: 0, hold: 'lead', hold_text: 'Mai puțin de 3 ore până la loc — prea târziu pentru SMS' } }),
      row({ id: 3, state: 'filled', moved: { pid: 6, name: 'Ionescu Maria', from: 'joi 10.12, 11:30', by: 'Maria',
        at: '29.11, 12:00', sms: 'delivered', sms_text: 'SMS trimis · livrat' }, sms: { sent: 2, asked: 2, hold: '', hold_text: '' } }),
    ],
  }

  it('плашка и колонка: «3 trimise · 1 a cerut»; без SMS — прочерк и причина словом сервера', async () => {
    get.mockResolvedValueOnce(ok(SMS))
    open()
    await waitFor(() => expect(rows().length).toBe(3))
    const chip = document.querySelector('.dp-pls-chip.sms') as HTMLElement
    expect(chip.textContent).toBe(' 7 SMS despre locuri')
    expect(chip.querySelector('svg')).toBeTruthy()
    expect([...document.querySelectorAll('thead th')].map((t) => t.textContent)).toContain('SMS')
    const cells = rows().map((r) => r.querySelector('td.dp-pls-sms')?.textContent)
    expect(cells).toEqual(['3 trimise · 1 a cerut', '—Mai puțin de 3 ore până la loc — prea târziu pentru SMS', '2 trimise · 2 au cerut'])
  })

  it('перенос: «automat» меткой вместо имени, SMS «mutată» — значком и словом; недоставленная — красным', async () => {
    get.mockResolvedValueOnce(ok(SMS))
    open()
    await waitFor(() => expect(rows().length).toBe(3))
    const [auto, , desk] = rows()
    expect(auto?.querySelector('.dp-pls-auto')?.textContent).toBe(' automat')
    const ms = auto?.querySelector('small.dp-pls-ms') as HTMLElement
    expect(ms.textContent).toBe(' SMS nelivrat — sunați pacientul')
    expect(ms.classList.contains('bad')).toBe(true)
    expect(ms.querySelector('svg')).toBeTruthy()
    expect(desk?.querySelector('.dp-pls-auto')).toBeNull()
    expect(desk?.textContent).toContain('Maria')
    expect(desk?.querySelector('small.dp-pls-ms')?.classList.contains('ok')).toBe(true)
  })

  it('без Premium и без SMS за период — ни плашки, ни колонки', async () => {
    get.mockResolvedValueOnce(ok({ ...DATA, sms: { on: false, n: 0 } }))
    open()
    await waitFor(() => expect(rows().length).toBe(4))
    expect(document.querySelector('.dp-pls-chip.sms')).toBeNull()
    expect(document.querySelector('td.dp-pls-sms')).toBeNull()
    expect([...document.querySelectorAll('thead th')].map((t) => t.textContent)).not.toContain('SMS')
  })
})
