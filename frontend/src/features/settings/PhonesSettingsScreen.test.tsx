import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
import { openScreen } from '../../test/openScreen'
import type { PhoneRow, PhonesData, PhoneWindow } from './phones'
import { loadPhonesSettings, PhonesSettingsScreen } from './PhonesSettingsScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках. */
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })
const DATA: PhonesData = {
  on: true, max: 5, elsewhere: null, staff: true, staff_note: 'Telefoanele recepției nu pot rezerva ore acum.',
  people: [{ id: 'u1', name: 'Director', role: 'director', role_label: 'Director', open: true },
    { id: 'u2', name: 'Ana', role: 'receptie', role_label: 'Recepție', open: true }],
  phones: [],
  rez_by: { title: 'Cine poate rezerva de pe telefon', value: 'receptie',
    options: [{ value: 'director', label: 'Doar directorul' }, { value: 'receptie', label: 'Directorul și recepția' }] },
  remote: null,
}
const ROW: PhoneRow = { id: 't_1', label: 'Samsung A54', name: 'Ana', role: 'receptie', state: 'on', linked: '24.12.2026', used: '', off: '' }
const WIN: PhoneWindow = {
  id: 'w1', state: 'code', code: 'ABCDEFGH', qr: 'data:image/png;base64,AA', left: 590, ios: false, cod: '', label: '', name: 'Ana',
  role: 'receptie', role_label: 'Recepție', notice: null,
}
const COMPARE: PhoneWindow = { ...WIN, state: 'compare', cod: '482913', label: 'Samsung A54' }

/** Ответы опроса окна по очереди; последний повторяется. */
let windows: (PhoneWindow | null)[] = []
let list: PhonesData = DATA

const open = (navigate?: (url: string) => void) => openScreen('/admin/settings/telefoane', '/admin/settings/telefoane',
  <PhonesSettingsScreen {...(navigate ? { navigate } : {})} />, loadPhonesSettings, navigate)
/** Кнопка на экране до данных, но погашена: нажимать, когда загорится. */
async function openDialog() {
  const add = await screen.findByRole<HTMLButtonElement>('button', { name: 'Adaugă un telefon' })
  await waitFor(() => expect(add.disabled).toBe(false))
  fireEvent.click(add)
  return screen.findByRole('dialog')
}
const poll = () => act(() => vi.advanceTimersByTimeAsync(1000))

async function openWindow() {
  open()
  const dlg = await openDialog()
  fireEvent.change(within(dlg).getByLabelText('Al cui este telefonul?'), { target: { value: 'u2' } })
  windows = [WIN]
  post.mockResolvedValueOnce(ok({ window: WIN }))
  fireEvent.click(within(dlg).getByRole('button', { name: 'Adaugă un telefon' }))
  await within(dlg).findByText('ABCD EFGH')
  return dlg
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  windows = []
  list = DATA
  get.mockImplementation((url: string) => Promise.resolve(url === '/settings/phones/link'
    ? ok({ window: windows.length > 1 ? windows.shift() : windows[0] ?? null }) : ok(list)))
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  get.mockReset()
  post.mockReset()
})

describe('PhonesSettingsScreen', () => {
  it('пусто: подсказка и кнопка', async () => {
    open()
    expect(await screen.findByText(/Niciun telefon legat/)).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Adaugă un telefon' }) as HTMLButtonElement).disabled).toBe(false)
  })

  it('метка каждого состояния; убрать можно только не убранный', async () => {
    list = { ...DATA, phones: (['on', 'over', 'staff', 'relink', 'off_wait', 'off'] as const)
      .map((state) => ({ ...ROW, id: state, label: state, state, off: '20.12.2026', used: state === 'on' ? '23.12.2026' : '' })) }
    open()
    expect(await screen.findByText('ultima rezervare: 23.12.2026')).toBeTruthy()
    for (const t of ['nu poate rezerva: abonamentul permite mai puține telefoane', 'nu poate rezerva acum',
      'trebuie legat din nou', 'scos · se oprește pe server când revine internetul', 'scos la 20.12.2026']) {
      expect(screen.getByText(t)).toBeTruthy()
    }
    expect(screen.getAllByRole('button', { name: /^Scoate telefonul/ }).map((b) => b.getAttribute('aria-label')))
      .toEqual(['on', 'over', 'staff', 'relink'].map((s) => `Scoate telefonul: ${s}`))
    expect(screen.getByText(/Telefoanele recepției nu mai pot rezerva ore/)).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/Basic|Plus|Premium/)
  })

  it('из сети: список и слова сервера, кнопок нет', async () => {
    list = { ...DATA, phones: [ROW], remote: { code: 'phone_local', tone: 'err', text: 'Doar de pe calculator' } }
    open()
    expect(await screen.findByText('Doar de pe calculator')).toBeTruthy()
    expect(screen.queryAllByRole('button')).toHaveLength(0)
    expect((screen.getByLabelText('Doar directorul') as HTMLInputElement).disabled).toBe(true)
  })

  it('убрать — после вопроса с именем телефона', async () => {
    list = { ...DATA, phones: [ROW] }
    const asked = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    open()
    const b = await screen.findByRole('button', { name: 'Scoate telefonul: Samsung A54' })
    fireEvent.click(b)
    await waitFor(() => expect(asked).toHaveBeenCalledTimes(1))
    expect(asked.mock.calls[0]?.[0]).toContain('„Samsung A54”')
    expect(post).not.toHaveBeenCalled()
    post.mockResolvedValueOnce(ok({ ...DATA, phones: [{ ...ROW, state: 'off_wait' }] }, 'phone_out', 'Telefonul a fost scos'))
    fireEvent.click(b)
    expect(await screen.findByText('Telefonul a fost scos')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/phones/t_1/off', {})
  })

  it('кто бронирует: отмечено то, что ответил сервер', async () => {
    open()
    post.mockResolvedValueOnce(ok({ ...DATA, rez_by: { ...DATA.rez_by, value: 'director' } }, 'ok_set', 'Setări salvate'))
    fireEvent.click(await screen.findByLabelText('Doar directorul'))
    await waitFor(() => expect((screen.getByLabelText('Doar directorul') as HTMLInputElement).checked).toBe(true))
    expect(post).toHaveBeenCalledWith('/settings/phones/rez-by', { value: 'director' })
  })

  it('приём на другом компьютере: добавить нельзя, перевести — после вопроса', async () => {
    list = { ...DATA, elsewhere: { code: 'app_elsewhere', tone: 'warn', text: 'Le primește alt calculator' } }
    vi.spyOn(window, 'confirm').mockReturnValueOnce(true)
    open()
    const b = await screen.findByRole('button', { name: 'Acest calculator le primește' })
    expect((screen.getByRole('button', { name: 'Adaugă un telefon' }) as HTMLButtonElement).disabled).toBe(true)
    post.mockResolvedValueOnce(ok(undefined, 'app_here', 'Primește acum'))
    list = DATA
    fireEvent.click(b)
    expect(await screen.findByText('Primește acum')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/app-here', {})
    expect(screen.queryByText('Le primește alt calculator')).toBeNull()
  })
})

describe('окно подключения', () => {
  it('тариф не даёт телефон регистратуре: слова вместо кода, кнопка погашена', async () => {
    list = { ...DATA, staff: false, people: DATA.people.map((p) => ({ ...p, open: p.role === 'director' })) }
    open()
    const dlg = await openDialog()
    const go = within(dlg).getByRole('button', { name: 'Adaugă un telefon' }) as HTMLButtonElement
    expect(go.disabled).toBe(false)
    fireEvent.change(within(dlg).getByLabelText('Al cui este telefonul?'), { target: { value: 'u2' } })
    expect(within(dlg).getByText(DATA.staff_note)).toBeTruthy()
    expect(go.disabled).toBe(true)
  })

  it('код, срок и строка про iPhone — по ответу сервера', async () => {
    const dlg = await openWindow()
    expect(within(dlg).getByAltText('Cod QR').getAttribute('src')).toBe(WIN.qr)
    expect(within(dlg).getByText('valabil încă 10 min')).toBeTruthy()
    expect(within(dlg).getByText(/doar telefoane Android/)).toBeTruthy()
    windows = [{ ...WIN, ios: true, left: 61 }]
    await poll()
    expect(await within(dlg).findByText(/^Pe iPhone/)).toBeTruthy()
    expect(within(dlg).getByText('valabil încă 2 min')).toBeTruthy()
    expect(within(dlg).queryByRole('button', { name: 'Da, sunt aceleași' })).toBeNull()
  })

  it('цифры: чей, кем работает, фокус не на «Da»; подтверждение ведёт в список', async () => {
    const dlg = await openWindow()
    windows = [COMPARE]
    await poll()
    expect(await within(dlg).findByText('482 913')).toBeTruthy()
    expect(within(dlg).getByText('Samsung A54')).toBeTruthy()
    expect(within(dlg).getByText('Recepție')).toBeTruthy()
    const yes = within(dlg).getByRole('button', { name: 'Da, sunt aceleași' })
    expect(document.activeElement).not.toBe(yes)
    post.mockResolvedValueOnce(ok({ ...DATA, phones: [ROW] }, 'phone_linked', 'Telefonul a fost legat'))
    fireEvent.click(yes)
    expect(await screen.findByText('Telefonul a fost legat')).toBeTruthy()
    expect(post).toHaveBeenLastCalledWith('/settings/phones/link/end', { id: 'w1', yes: true })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(screen.getByText('Samsung A54')).toBeTruthy()
  })

  it('роль, равная имени, третьей строкой не повторяется', async () => {
    const dlg = await openWindow()
    windows = [{ ...COMPARE, name: 'Director', role: 'director', role_label: 'Director' }]
    await poll()
    await within(dlg).findByText('482 913')
    expect(within(dlg).queryByText('Va lucra ca')).toBeNull()
  })

  it('«Da» без сети: окно и цифры на месте, причина видна', async () => {
    const dlg = await openWindow()
    windows = [COMPARE]
    await poll()
    post.mockRejectedValueOnce(new ApiError({ kind: 'server', status: 503, code: 'license_request_offline', text: 'Serverul nu a răspuns' }, ''))
    fireEvent.click(await within(dlg).findByRole('button', { name: 'Da, sunt aceleași' }))
    expect(await within(dlg).findByText('Serverul nu a răspuns')).toBeTruthy()
    expect(within(dlg).getByText('482 913')).toBeTruthy()
  })

  it('пока «Da» в пути, окно не спрашивает и не говорит «истёк»', async () => {
    const dlg = await openWindow()
    windows = [COMPARE]
    await poll()
    const yes = await within(dlg).findByRole('button', { name: 'Da, sunt aceleași' })
    let answer: (r: ApiResult<PhonesData>) => void = () => {}
    post.mockReturnValueOnce(new Promise((res) => { answer = res }))
    fireEvent.click(yes)
    windows = [null]
    await poll()
    await poll()
    expect(within(dlg).queryByText('Codul a expirat.')).toBeNull()
    expect(within(dlg).getByText('482 913')).toBeTruthy()
    await act(async () => { answer(ok({ ...DATA, phones: [ROW] }, 'phone_linked', 'Telefonul a fost legat')) })
    expect(await screen.findByText('Telefonul a fost legat')).toBeTruthy()
  })

  it('истёк или закрыт сервером: старого кода нет, есть новый', async () => {
    const dlg = await openWindow()
    windows = [null]
    await poll()
    expect(await within(dlg).findByText('Codul a expirat.')).toBeTruthy()
    expect(within(dlg).queryByText('ABCD EFGH')).toBeNull()
    windows = [{ ...WIN, id: 'w2', code: 'JKLMNPQR' }]
    post.mockResolvedValueOnce(ok({ window: { ...WIN, id: 'w2', code: 'JKLMNPQR' } }))
    fireEvent.click(within(dlg).getByRole('button', { name: 'Cod nou' }))
    expect(await within(dlg).findByText('JKLM NPQR')).toBeTruthy()
    expect(post).toHaveBeenLastCalledWith('/settings/phones/link', { uid: 'u2' })
  })

  it('отказ на полпути — словами сервера, без цифр', async () => {
    const dlg = await openWindow()
    windows = [{ ...WIN, state: 'refused', code: '', qr: '', notice: { code: 'phone_refused', tone: 'ok', text: 'Legarea a fost refuzată' } }]
    await poll()
    expect(await within(dlg).findByText('Legarea a fost refuzată')).toBeTruthy()
    expect(within(dlg).queryByRole('button', { name: 'Da, sunt aceleași' })).toBeNull()
  })

  it('закрыли крестиком: код сгорает, опрос кончился', async () => {
    const dlg = await openWindow()
    post.mockResolvedValueOnce(ok(DATA, 'phone_refused', 'x'))
    fireEvent.click(within(dlg).getByRole('button', { name: 'Închide' }))
    expect(post).toHaveBeenLastCalledWith('/settings/phones/link/end', { id: 'w1', yes: false })
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const n = get.mock.calls.length
    await poll()
    await poll()
    expect(get.mock.calls.length).toBe(n)
  })
})
