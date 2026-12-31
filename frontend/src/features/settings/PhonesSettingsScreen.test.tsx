import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
import { openScreen } from '../../test/openScreen'
import type { PhonePerson, PhoneRow, PhonesData, PhoneWindow } from './phones'
import { loadPhonesSettings, PhonesSettingsScreen } from './PhonesSettingsScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках. */
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })
const fail = (code: string, text: string) => new ApiError({ kind: 'conflict', code, text }, '')
const ROW: PhoneRow = { id: 't_1', label: 'Samsung A54', name: 'Ana', role: 'receptie', state: 'on', linked: '24.12.2026', used: '', off: '' }
const ACK = ['Telefonul se blochează singur, cu cod, amprentă sau față.', 'Îl folosește numai Ana.', 'Dacă îl pierde, spune imediat directorului.']
const PERSON: PhonePerson = {
  uid: 'u2', om: 'o_2', name: 'Ana', role: 'receptie', role_label: 'Recepție', gata: true, why: '', ramane: false, peste: false, limita: false,
  phones: [], sees: 'vede toți medicii', vede: ['Programările tuturor medicilor'], nu_vede: ['Banii încasați pe zi'], ack: ACK,
}
const BOSS: PhonePerson = { ...PERSON, uid: 'u1', om: 'o_1', name: 'Director', role: 'director', role_label: 'Director', ramane: true, sees: 'vede toată clinica' }
const WITH: PhonePerson = { ...PERSON, phones: [ROW] }
const DATA: PhonesData = {
  max: 3, n: 0, until: '', people: [BOSS, PERSON], others: [], ack: '28.12.2026', elsewhere: null, readonly: false, account: '/cont/x', remote: null,
  copy: { on: true, stare: 'la_zi', stale: false, notice: null, rekey: false, fise: 2418, total: 2418, failed: 0, missing: [], late: false, left: false, erased: null, need: null,
    at: { zi: '28.12.2026', ora: '10:19', ms: 1 } },
}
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
async function openDialog() {
  fireEvent.click(await screen.findByRole('button', { name: 'Leagă un telefon' }))
  return screen.findByRole('dialog')
}
const poll = () => act(() => vi.advanceTimersByTimeAsync(1000))

async function openWindow() {
  open()
  const dlg = await openDialog()
  fireEvent.click(within(dlg).getByRole('radio', { name: 'Ana' }))
  for (const t of ACK) fireEvent.click(within(dlg).getByLabelText(t))
  windows = [WIN]
  post.mockResolvedValueOnce(ok({ window: WIN }))
  fireEvent.click(within(dlg).getByRole('button', { name: 'Arată codul QR' }))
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
  it('никого: слова, счёт мест и кнопка', async () => {
    open()
    expect(await screen.findByText('Niciun telefon legat.')).toBeTruthy()
    expect(screen.getByText('Cine intră de pe telefon · 0 din 3 persoane')).toBeTruthy()
    expect((screen.getByRole('button', { name: 'Leagă un telefon' }) as HTMLButtonElement).disabled).toBe(false)
    expect(screen.queryByRole('button', { name: 'Oprește toate telefoanele' })).toBeNull()
  })

  it('слова каждого состояния; у отключённого — «Pierdut sau furat», у работающего — «Oprește telefonul»', async () => {
    list = { ...DATA, n: 1, people: [BOSS, { ...PERSON, phones: (['on', 'over', 'staff', 'relink', 'off_wait', 'off'] as const)
      .map((state) => ({ ...ROW, id: state, label: state, state, off: '20.12.2026' })) }] }
    open()
    for (const t of ['legat la 24.12.2026', 'nu deschide nimic: abonamentul permite mai puține persoane', 'nu se poate folosi acum',
      'trebuie legat din nou', 'oprit · se oprește pe server când revine internetul',
      'oprit la 20.12.2026. Datele se șterg de pe el când se deschide cu internet.']) {
      expect(await screen.findByText(t)).toBeTruthy()
    }
    expect(screen.getAllByRole('button', { name: /^Oprește telefonul/ }).map((b) => b.getAttribute('aria-label')))
      .toEqual(['on', 'over', 'staff', 'relink'].map((s) => `Oprește telefonul: ${s}`))
    expect(screen.getAllByRole('button', { name: /^Pierdut sau furat/ }).map((b) => b.getAttribute('aria-label')))
      .toEqual(['off_wait', 'off'].map((s) => `Pierdut sau furat: ${s}`))
    expect(document.body.textContent).not.toMatch(/Basic|Plus|Premium/)
  })

  it('из сети: список и слова сервера, кнопок нет, переключатель погашен', async () => {
    list = { ...DATA, n: 1, people: [WITH], remote: { code: 'phone_local', tone: 'err', text: 'Doar de pe calculator' } }
    open()
    expect(await screen.findByText('Doar de pe calculator')).toBeTruthy()
    expect(screen.getByText('Samsung A54')).toBeTruthy()
    expect(screen.queryAllByRole('button').filter((b) => !(b as HTMLButtonElement).disabled)).toHaveLength(0)
    expect((screen.getByRole('switch') as HTMLInputElement).disabled).toBe(true)
  })

  it.each([
    ['Oprește telefonul: Samsung A54', '„Samsung A54”', '/settings/phones/t_1/off', {}],
    ['Oprește accesul: Ana', 'pentru Ana', '/settings/phones/person/o_2/off', {}],
    ['Oprește toate telefoanele', 'toate telefoanele', '/settings/phones/all-off', {}],
    ['Oprește și șterge copia', 'se șterge de pe server', '/settings/phones/copy', { on: false }],
  ])('%s — после вопроса, отказ ничего не шлёт', async (name, said, path, body) => {
    list = { ...DATA, n: 1, people: [WITH] }
    const asked = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    open()
    const b = await screen.findByRole('button', { name })
    fireEvent.click(b)
    await waitFor(() => expect(asked).toHaveBeenCalledTimes(1))
    expect(asked.mock.calls[0]?.[0]).toContain(said)
    expect(post).not.toHaveBeenCalled()
    post.mockResolvedValueOnce(ok(DATA, 'x', 'Gata'))
    fireEvent.click(b)
    expect(await screen.findByText('Gata')).toBeTruthy()
    expect(post).toHaveBeenCalledWith(path, body)
  })

  it('«Pierdut sau furat» спрашивает про смену ключей', async () => {
    list = { ...DATA, people: [], others: [{ ...ROW, state: 'off', off: '20.12.2026' }] }
    const asked = vi.spyOn(window, 'confirm').mockReturnValueOnce(true)
    open()
    post.mockResolvedValueOnce(ok(DATA, 'phone_out', 'Gata'))
    fireEvent.click(await screen.findByRole('button', { name: 'Pierdut sau furat: Samsung A54' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/settings/phones/t_1/lost', {}))
    expect(asked.mock.calls[0]?.[0]).toMatch(/^Schimbați cheile copiei\? Telefonul „Samsung A54”/)
  })

  it('мест стало меньше: выбор «кто остаётся», директор отмечен без права снять', async () => {
    list = { ...DATA, n: 2, max: 1, until: '11.01.2027', people: [{ ...BOSS, phones: [{ ...ROW, id: 't_0' }] }, WITH] }
    open()
    expect(await screen.findByText(/permite acum 1 persoane.*până la 11.01.2027/)).toBeTruthy()
    const boss = screen.getByLabelText('rămâne: Director') as HTMLInputElement
    expect([boss.checked, boss.disabled]).toEqual([true, true])
    const save = screen.getByRole('button', { name: 'Salvează' }) as HTMLButtonElement
    expect(save.disabled).toBe(true)
    fireEvent.click(screen.getByLabelText('rămâne: Ana'))
    post.mockResolvedValueOnce(ok(DATA, 'ok_set', 'Setări salvate'))
    fireEvent.click(save)
    expect(await screen.findByText('Setări salvate')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/phones/keep', { om: ['o_2'] })
  })

  it('режим чтения: открыты только отключения, оплаты ждут только карточки, слов о смене ключей нет', async () => {
    list = { ...DATA, readonly: true, n: 1, copy: { ...DATA.copy, stare: 'ramane', rekey: true, late: true },
      people: [{ ...WITH, phones: [ROW, { ...ROW, id: 't_2', label: 'iPhone', state: 'off_wait' }] }] }
    const asked = vi.spyOn(window, 'confirm').mockReturnValue(false)
    open()
    expect(await screen.findByText(/^Programul este în regim de citire: aici puteți doar opri/)).toBeTruthy()
    const live = () => screen.getAllByRole('button').filter((b) => !(b as HTMLButtonElement).disabled).map((b) => b.getAttribute('aria-label') ?? b.textContent)
    expect(live()).toEqual(['Oprește accesul: Ana', 'Oprește telefonul: Samsung A54', 'Pierdut sau furat: iPhone', 'Oprește toate telefoanele', 'Oprește și șterge copia'])
    expect((screen.getByRole('switch') as HTMLInputElement).disabled).toBe(false)
    expect(screen.getByText('oprit · se oprește pe server când revine internetul')).toBeTruthy()
    expect(screen.getAllByText('așteaptă plata abonamentului')).toHaveLength(1)
    expect(document.body.textContent).not.toMatch(/Cheile se schimbă|așteaptă internetul|singură|la zi|șterge[^.]*plata/)
    for (const name of ['Oprește accesul: Ana', 'Oprește telefonul: Samsung A54', 'Oprește și șterge copia']) fireEvent.click(screen.getByRole('button', { name }))
    await waitFor(() => expect(asked).toHaveBeenCalledTimes(3))
    const said = asked.mock.calls.map((c) => String(c[0]))
    expect(said.slice(0, 2).join(' ')).not.toContain('cheile')
    expect(said[2]).toContain('copia se șterge de pe server. În program')
    expect(said.join(' ')).not.toContain('plata')
    cleanup()
    list = { ...DATA, readonly: true, copy: { ...DATA.copy, on: false, stare: 'se_sterge', at: null } }
    open()
    expect(await screen.findByText('Copia se șterge de pe server.')).toBeTruthy()
    expect((screen.getByRole('switch') as HTMLInputElement).disabled).toBe(true)
  })

  it('дневной предел чтения — с именем', async () => {
    list = { ...DATA, n: 1, people: [{ ...WITH, limita: true }] }
    open()
    expect(await screen.findByText(/^Ana a descărcat astăzi neobișnuit de multe fișe/)).toBeTruthy()
  })

  it('копию ведёт другой компьютер: менять нельзя, перевести — после вопроса', async () => {
    list = { ...DATA, elsewhere: { code: 'copie_elsewhere', tone: 'warn', text: 'Copia o trimite alt calculator' } }
    vi.spyOn(window, 'confirm').mockReturnValueOnce(true)
    open()
    const b = await screen.findByRole('button', { name: 'Mută pe acest calculator' })
    expect((screen.getByRole('button', { name: 'Leagă un telefon' }) as HTMLButtonElement).disabled).toBe(true)
    expect((screen.getByRole('switch') as HTMLInputElement).disabled).toBe(true)
    post.mockResolvedValueOnce(ok(undefined, 'app_here', 'Mutată'))
    list = DATA
    fireEvent.click(b)
    expect(await screen.findByText('Mutată')).toBeTruthy()
    expect(post).toHaveBeenCalledWith('/settings/app-here', {})
    expect(screen.queryByText('Copia o trimite alt calculator')).toBeNull()
  })

  it('сервер не включил копию: причина стоит на экране, рядом — кабинет', async () => {
    list = { ...DATA, copy: { ...DATA.copy, on: false, stare: 'oprita', at: null } }
    open()
    post.mockRejectedValueOnce(fail('no_acord', 'Mai întâi directorul acceptă acordul'))
    fireEvent.click(await screen.findByRole('switch'))
    expect(await screen.findByText('Mai întâi directorul acceptă acordul')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Deschide contul' }).getAttribute('href')).toBe('/cont/x')
    expect(post).toHaveBeenCalledWith('/settings/phones/copy', { on: true })
  })

  it('ключи пропали, а копия на сервере осталась: стереть её всё равно можно', async () => {
    list = { ...DATA, copy: { ...DATA.copy, on: false, stare: 'oprita', at: null, left: true } }
    open()
    expect(await screen.findByRole('button', { name: 'Oprește și șterge copia' })).toBeTruthy()
    cleanup()
    list = { ...DATA, copy: { ...DATA.copy, on: false, stare: 'oprita', at: null } }
    open()
    await screen.findByRole('switch')
    expect(screen.queryByRole('button', { name: 'Oprește și șterge copia' })).toBeNull()
  })

  it('идёт первая копия: экран сам видит, когда она закончилась, и открывает подключение', async () => {
    list = { ...DATA, copy: { ...DATA.copy, stare: 'prima', fise: 43, at: null } }
    open()
    expect(await screen.findByText(/^Se trimite prima copie: 43 din 2.418 fișe\./)).toBeTruthy()
    const add = () => screen.getByRole('button', { name: 'Leagă un telefon' }) as HTMLButtonElement
    expect(add().disabled).toBe(true)
    list = DATA
    await act(() => vi.advanceTimersByTimeAsync(3000))
    expect(await screen.findByText('Trimisă la 10:19')).toBeTruthy()
    expect(add().disabled).toBe(false)
  })
})

describe('окно подключения', () => {
  it('код — только после всех условий; другой человек — отметки сначала', async () => {
    open()
    const dlg = await openDialog()
    const go = within(dlg).getByRole('button', { name: 'Arată codul QR' }) as HTMLButtonElement
    expect(within(dlg).getByText('Ce va vedea Director')).toBeTruthy()
    const tick = (n: number) => { for (const t of ACK.slice(0, n)) fireEvent.click(within(dlg).getByLabelText(t)) }
    tick(2)
    expect(go.disabled).toBe(true)
    fireEvent.click(within(dlg).getByLabelText(ACK[2] as string))
    expect(go.disabled).toBe(false)
    fireEvent.click(within(dlg).getByRole('radio', { name: 'Ana' }))
    expect(go.disabled).toBe(true)
    tick(3)
    post.mockResolvedValueOnce(ok({ window: WIN }))
    windows = [WIN]
    fireEvent.click(go)
    await within(dlg).findByText('ABCD EFGH')
    expect(post).toHaveBeenCalledWith('/settings/phones/link', { uid: 'u2', ack: '28.12.2026' })
  })

  it('кому нельзя — видно почему, и выбрать его нельзя', async () => {
    const three = ['a', 'b', 'c'].map((id) => ({ ...ROW, id }))
    list = { ...DATA, n: 3, people: [{ ...BOSS, phones: three }, WITH, { ...PERSON, uid: 'u3', name: 'Ion' },
      { ...PERSON, uid: 'u4', name: 'Med', gata: false, why: 'Legați întâi contul de un medic: Setări › Utilizatori.' }] }
    open()
    const dlg = await openDialog()
    const can = (name: string) => !(within(dlg).getByRole('radio', { name }) as HTMLInputElement).disabled
    expect([can('Director'), can('Ana'), can('Ion'), can('Med')]).toEqual([false, true, false, false])
    expect((within(dlg).getByRole('radio', { name: 'Ana' }) as HTMLInputElement).checked).toBe(true)
    for (const t of [/are deja trei telefoane/, /are deja un telefon/, /Locurile sunt ocupate/, /Legați întâi contul de un medic/]) {
      expect(within(dlg).getByText(t)).toBeTruthy()
    }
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
    post.mockResolvedValueOnce(ok({ ...DATA, n: 1, people: [BOSS, WITH] }, 'phone_linked', 'Telefonul a fost legat'))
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
    await act(async () => { answer(ok({ ...DATA, n: 1, people: [BOSS, WITH] }, 'phone_linked', 'Telefonul a fost legat')) })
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
    expect(post).toHaveBeenLastCalledWith('/settings/phones/link', { uid: 'u2', ack: '28.12.2026' })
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
