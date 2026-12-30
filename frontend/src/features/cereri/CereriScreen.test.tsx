import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
import { openScreen } from '../../test/openScreen'
import type { DayForm } from '../schedule/day'
import { CereriScreen, loadCereri } from './CereriScreen'
import type { Cerere, CereriData, CerereWindow } from './cereri'
import { navWith, setCereriMenu } from './live'

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})

const ok = <T,>(data: T, code = '', text = '', tone: 'ok' | 'warn' = 'ok'): ApiResult<T> => ({ data, code, text, tone })
const refuse = (code: string, text: string) => new ApiError({ kind: 'conflict', code, text }, text)
const IMG = '<img src=x onerror=alert(1)>'
const AT = '2026-12-21T05:41:00Z'

function row(over: Partial<Cerere> = {}): Cerere {
  return {
    id: 'A1', rev: 3, nume: 'Ion Cerere', tel: '+37369111222', zi: '2026-12-23', parte: 'dimineata', parte_text: 'dimineața',
    ore: '09–12', motiv_text: 'Consultație', a_mai_fost: false, src: 'app', state: 'noua', state_text: 'nouă', open: true,
    tries: 0, state_at: null, at: AT, repetata: 0, while_closed: false, in_fisa: [], ...over,
  }
}
const ION = { id: 7, name: 'Ion Cerere', file_no: '142', archived: false, same: true }
const item = (count: number) => ({ key: 'cer', href: '/admin/cereri', icon: 'nav-cer', label: 'Cereri', count })

function data(over: Partial<CereriData> = {}): CereriData {
  return {
    rows: [row()], noua: 1, deschise: 1, inchise: 4, closed_time: 0,
    app: { known: true, on: true, elsewhere: false, lost: 0 }, readonly: false, can_take: false, rez: false, tz: 'Europe/Chisinau',
    menu: { item: item(1), stamp: 's1' }, ...over,
  }
}

const FORM: DayForm = {
  doctors: [{ id: 'd2', name: 'Dr. Activ Doi', spec: '' }, { id: 'd3', name: 'Dr. Activ Trei', spec: '' }],
  times: { d2: ['09:00', '10:00'], d3: ['09:00', '10:00'] }, hours: ['09:00', '10:00'],
  services: [{ id: 'consult', label: 'Consultație' }, { id: 'pain', label: 'Durere acută' }],
  doctor: 'd2', time: '09:00', birth_max: '2026-12-21',
}
const PICK = { id: 7, name: 'Ion Cerere', phone: '069111222', year: '1980', file_no: '142', last: '' }

let list: CereriData
let win: CerereWindow | ApiError
beforeEach(() => {
  list = data()
  win = { cerere: row(), preset: { date: '2026-12-23', service: 'pain', doctor: 'd3', time: '10:00' }, people: [], visit: null }
  get.mockImplementation((path: string) => {
    if (path.startsWith('/cereri')) return Promise.resolve(ok(list))
    if (path.startsWith('/schedule/cerere/')) return win instanceof ApiError ? Promise.reject(win) : Promise.resolve(ok(win))
    if (path.startsWith('/schedule/day')) return Promise.resolve(ok({ date: '2026-12-23', form: FORM }))
    return Promise.resolve(ok({}))
  })
  post.mockImplementation((path: string) => Promise.resolve(path.startsWith('/schedule/pick') ? ok({ rows: [], phone: null, name: [] })
    : ok(null, 'ok_recall', 'Marcaj salvat.')))
})
afterEach(() => {
  cleanup()
  act(() => setCereriMenu(undefined))
  vi.restoreAllMocks()
  get.mockReset()
  post.mockReset()
})

const open = async (url = '/admin/cereri') => {
  const r = openScreen('/admin/cereri', url, <CereriScreen navigate={leave} />, loadCereri, leave)
  await screen.findByRole('tab', { name: /Deschise/ })
  return r
}
const leave = vi.fn()
const rows = () => Array.from(document.querySelectorAll<HTMLElement>('.cer-row'))
const rows0 = () => rows()[0]?.dataset.id
const lists = () => get.mock.calls.filter(([p]) => String(p).startsWith('/cereri')).length
const sent = (part: string) => post.mock.calls.filter(([p]) => String(p).includes(part))
const menuOf = () => { fireEvent.click(screen.getByRole('button', { name: /Marchează/ })); return screen.getByRole('menu') }

describe('список', () => {
  it('строка говорит, чего просил пациент, и кто он клинике', async () => {
    list = data({ rows: [
      row({ in_fisa: [ION], repetata: 3, a_mai_fost: true, src: 'qr' }),
      row({ id: 'A2', state: 'nu_raspunde', state_text: 'nu răspunde', tries: 2, state_at: '2026-12-10T08:05:00Z', a_mai_fost: null,
        parte_text: 'oricând', ore: '', src: 'nou' }),
    ] })
    await open()
    const [a, b] = rows()
    expect(a!.textContent).toContain('miercuri, 23.12 · dimineața')
    expect(a!.textContent).toContain('09–12 · Consultație · a mai fost')
    expect(a!.textContent).toContain('3 cereri azi de la acest număr')
    expect(a!.textContent).toContain('07:41 · de pe codul QR')
    expect(within(a!).getByRole('link', { name: /are fișă · dosar 142/ }).getAttribute('href')).toBe('/admin/patient/7')
    expect(within(a!).getByRole('link', { name: /Sună/ }).getAttribute('href')).toBe('tel:+37369111222')
    expect(b!.textContent).toContain('pacient nou')
    expect(b!.textContent).toContain('nu răspunde ×2 · 10.12, 10:05')
    expect(b!.textContent).toMatch(/oricând.*Consultație/)
    expect(b!.textContent).not.toMatch(/prima dată|undefined|null/)
  })

  it('имя, телефон и причина — только текстом', async () => {
    list = data({ rows: [row({ nume: IMG, tel: IMG, motiv_text: IMG, in_fisa: [{ ...ION, name: IMG, file_no: IMG }] })] })
    await open()
    expect(document.querySelector('.cer-row img')).toBeNull()
    expect(rows()[0]!.querySelector('.rc-who b')!.textContent).toBe(IMG)
  })

  it('закрытые — своим запросом, одно действие', async () => {
    await open()
    list = data({ rows: [row({ state: 'fals', state_text: 'falsă', open: false, state_at: AT })] })
    fireEvent.click(screen.getByRole('tab', { name: /Închise/ }))
    const again = await screen.findByRole('button', { name: 'Redeschide cererea' })
    expect(get).toHaveBeenCalledWith('/cereri?tab=inchise', expect.anything())
    expect(screen.queryByRole('button', { name: /Programează/ })).toBeNull()
    expect(document.body.textContent).toContain('Se șterg din program după 30 de zile.')
    fireEvent.click(again)
    await waitFor(() => expect(sent('/reopen')).toEqual([['/cereri/A1/reopen', { rev: 3 }]]))
  })

  it('пусто: ждём заявок или клиника их не включила', async () => {
    list = data({ rows: [], deschise: 0, noua: 0 })
    await open()
    expect(document.body.textContent).toContain('Cererile noi apar aici singure.')
    cleanup()
    list = data({ rows: [], app: { known: true, on: false, elsewhere: false, lost: 0 } })
    await open()
    expect(document.body.textContent).toContain('Clinica nu primește cereri.')
  })
})

describe('отметки', () => {
  it('фокус остаётся рядом: на той же строке, на вставшей на её место, на вкладке', async () => {
    list = data({ rows: [row(), row({ id: 'A2' }), row({ id: 'A3' })] })
    await open()
    const pick = async (n: number, name: RegExp) => {
      fireEvent.click(within(rows()[n]!).getByRole('button', { name: /Marchează/ }))
      fireEvent.click(screen.getByRole('menuitem', { name }))
      await act(async () => { await new Promise((r) => { setTimeout(r, 30) }) })
      return document.activeElement!.closest<HTMLElement>('.cer-row')?.dataset.id ?? document.activeElement!.textContent
    }
    expect(await pick(1, /Am sunat/)).toBe('A2')
    list = data({ rows: [row(), row({ id: 'A3' })] })
    expect(await pick(1, /Pacientul a renunțat/)).toBe('A3')
    list = data({ rows: [], deschise: 0 })
    expect(await pick(1, /Pacientul a renunțat/)).toContain('Deschise')
  })

  it('уходит с номером правки, который видел человек, и список перечитывается', async () => {
    await open()
    const n = lists()
    list = data({ menu: { item: item(0), stamp: 's2' } })
    fireEvent.click(within(menuOf()).getByRole('menuitem', { name: /Nu răspunde/ }))
    await waitFor(() => expect(sent('/mark')).toEqual([['/cereri/A1/mark', { rev: 3, state: 'nu_raspunde' }]]))
    await waitFor(() => expect(lists()).toBe(n + 1))
    expect(screen.queryByRole('menu')).toBeNull()
    expect(screen.getByRole('status').textContent).toContain('Marcaj salvat.')
    await act(async () => { await new Promise((r) => { setTimeout(r, 30) }) })
    expect(lists(), 'своя команда сменила отпечаток — второго запроса нет').toBe(n + 1)
  })

  it('«falsă» — только после вопроса', async () => {
    const said = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await open()
    fireEvent.click(within(menuOf()).getByRole('menuitem', { name: /Cerere falsă/ }))
    await waitFor(() => expect(said).toHaveBeenCalledWith(expect.stringMatching(/^Marcați cererea ca falsă\?.* abia la 24 de ore după aceasta\.$/)))
    expect(sent('/mark')).toEqual([])
    said.mockReturnValue(true)
    fireEvent.click(within(menuOf()).getByRole('menuitem', { name: /Cerere falsă/ }))
    await waitFor(() => expect(sent('/mark')).toEqual([['/cereri/A1/mark', { rev: 3, state: 'fals' }]]))
  })

  it('отметили на другом компьютере: слово отказа и свежая строка', async () => {
    await open()
    post.mockRejectedValueOnce(refuse('cerere_stale', 'Cererea a fost deja marcată.'))
    list = data({ rows: [row({ rev: 4, state: 'sunat', state_text: 'am sunat', state_at: AT })] })
    fireEvent.click(within(menuOf()).getByRole('menuitem', { name: /Am sunat/ }))
    expect((await screen.findByRole('alert')).textContent).toContain('Cererea a fost deja marcată.')
    await waitFor(() => expect(rows()[0]!.dataset.state).toBe('sunat'))
  })

  it('внизу экрана меню раскрывается вверх, а если и сверху тесно — вниз', async () => {
    await open()
    const at = vi.spyOn(Element.prototype, 'getBoundingClientRect')
    for (const [top, up] of [[100, false], [window.innerHeight - 100, true]] as const) {
      at.mockReturnValue(new DOMRect(0, top, 300, 250))
      expect(menuOf().classList.contains('up')).toBe(up)
      fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
    }
  })

  it('меню с клавиатуры: стрелки по кругу, Esc возвращает фокус', async () => {
    await open()
    const box = menuOf()
    const all = within(box).getAllByRole('menuitem')
    expect(document.activeElement).toBe(all[0])
    fireEvent.keyDown(all[0]!, { key: 'ArrowUp' })
    expect(document.activeElement).toBe(all[3])
    fireEvent.keyDown(all[3]!, { key: 'Escape' })
    expect(screen.queryByRole('menu')).toBeNull()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: /Marchează/ }))
  })
})

describe('полосы', () => {
  it('пока сервер ничего не сказал — ни одной', async () => {
    list = data({ app: { known: false, on: false, elsewhere: true, lost: 5 } })
    await open()
    expect(document.querySelectorAll('.banner, .cer-strip')).toHaveLength(0)
  })

  it('режим чтения: сказано, и ничего не нажать, кроме звонка', async () => {
    list = data({ readonly: true })
    await open()
    expect(document.querySelector('.banner.warn')!.textContent).toContain('în modul „doar citire”')
    for (const name of [/Programează/, /Marchează/]) expect(screen.getByRole<HTMLButtonElement>('button', { name }).disabled).toBe(true)
    expect(screen.getByRole('link', { name: /Sună/ })).toBeTruthy()
  })

  it('другой компьютер: кнопка — директору, и только после вопроса', async () => {
    const app = { known: true, on: true, elsewhere: true, lost: 0 }
    list = data({ app })
    await open()
    expect(document.body.textContent).toContain('Cererile pacienților ajung acum pe alt calculator')
    expect(screen.queryByRole('button', { name: 'Acest calculator le primește' })).toBeNull()
    cleanup()
    list = data({ app, can_take: true })
    const said = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await open()
    fireEvent.click(screen.getByRole('button', { name: 'Acest calculator le primește' }))
    await waitFor(() => expect(said).toHaveBeenCalledWith('Primiți cererile pe acest calculator? Celălalt nu le va mai primi.'))
    expect(document.body.textContent).not.toMatch(/rezerv|telefoanele/)
    expect(sent('app-here')).toEqual([])
    said.mockReturnValue(true)
    fireEvent.click(screen.getByRole('button', { name: 'Acest calculator le primește' }))
    await waitFor(() => expect(sent('app-here')).toEqual([['/settings/app-here', {}]]))
  })

  it('с телефонов ещё и пишут: слова говорят и о правках', async () => {
    list = data({ app: { known: true, on: true, elsewhere: true, lost: 0 }, can_take: true, rez: true })
    const said = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await open()
    expect(document.body.textContent).toContain('Cererile și modificările de pe telefoane le primește alt calculator')
    fireEvent.click(screen.getByRole('button', { name: 'Acest calculator le primește' }))
    await waitFor(() => expect(said).toHaveBeenCalledWith(expect.stringMatching(/cererilor și a modificărilor de pe telefoane\?.*telefoanele trebuie legate din nou/)))
  })

  it('непрочитанные и пришедшие до пуска — с числом; «Vezi» ведёт к тем самым и с другой вкладки', async () => {
    const rows = [row(), row({ id: 'A2', while_closed: true }), row({ id: 'A3', while_closed: true })]
    list = data({ rows, closed_time: 2, app: { known: true, on: true, elsewhere: false, lost: 3 } })
    await open()
    expect(document.body.textContent).toContain('Cereri care nu pot fi citite: 3.')
    expect(document.body.textContent).toContain('Cereri primite cât timp programul a fost închis: 2')
    const into = vi.fn(function (this: Element) { return (this as HTMLElement).dataset.id })
    Element.prototype.scrollIntoView = into
    fireEvent.click(screen.getByRole('button', { name: 'Vezi' }))
    expect(into.mock.results.map((x) => x.value as string)).toEqual(['A2'])
    const waiting = list
    list = data({ rows: [row({ id: 'B1', state: 'fals', open: false })], closed_time: 2 })
    fireEvent.click(screen.getByRole('tab', { name: /Închise/ }))
    await waitFor(() => expect(rows0()).toBe('B1'))
    list = waiting
    fireEvent.click(screen.getByRole('button', { name: 'Vezi' }))
    await waitFor(() => expect(into.mock.results.map((x) => x.value as string)).toEqual(['A2', 'A2']))
  })
})

describe('опрос колокольчика', () => {
  it('сменился отпечаток — список перечитан один раз; под открытым меню строки стоят', async () => {
    await open()
    const n = lists()
    menuOf()
    list = data({ noua: 2, menu: { item: item(2), stamp: 's2' } })
    act(() => setCereriMenu({ item: item(2), stamp: 's2' }))
    expect(lists()).toBe(n)
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
    await waitFor(() => expect(lists()).toBe(n + 1))
    act(() => setCereriMenu({ item: item(2), stamp: 's2' }))
    expect(lists()).toBe(n + 1)
  })

  it('пункт меню встаёт после «Programări» и уходит вместе с разделом', () => {
    const nav = ['dash', 'prog', 'pat'].map((key) => ({ key, href: `/${key}`, icon: '', label: key }))
    const live = { item: item(2), stamp: 'x' }
    expect(navWith(nav, undefined)).toBe(nav)
    expect(navWith(nav, null)).toBe(nav)
    const got = navWith(nav, live)
    expect(got.map((x) => x.key)).toEqual(['dash', 'prog', 'cer', 'pat'])
    expect(navWith(got, { ...live, item: item(5) }).map((x) => x.count)).toEqual([undefined, undefined, 5, undefined])
    expect(navWith(got, null).map((x) => x.key)).toEqual(['dash', 'prog', 'pat'])
  })
})

describe('запись из заявки', () => {
  const book = async () => {
    await open()
    fireEvent.click(screen.getByRole('button', { name: /Programează/ }))
    return screen.findByRole('dialog', { hidden: true })
  }
  const go = (dlg: HTMLElement) => fireEvent.submit(dlg.querySelector('form')!)
  const body = () => sent('/schedule/appointments').at(-1)![1] as Record<string, unknown>

  it('новый пациент: имя, телефон, день, час, врач и услуга подставлены; удача перечитывает список', async () => {
    post.mockImplementation((p: string) => Promise.resolve(p.includes('/appointments') ? ok(null, 'ok_cerere', 'Cererea a fost programată.')
      : ok({ rows: [], phone: null, name: [] })))
    const dlg = await book()
    expect(dlg.textContent).toContain('Din cerere: miercuri, 23.12 · dimineața (09–12)')
    expect(dlg.textContent).toContain('După salvare, cererea se închide.')
    expect(get).toHaveBeenCalledWith('/schedule/day?screen=new_appt&date=2026-12-23', expect.anything())
    const n = lists()
    go(dlg)
    await waitFor(() => expect(lists()).toBe(n + 1))
    expect(body()).toMatchObject({ date: '2026-12-23', time: '10:00', doctor: 'd3', service: 'pain', name: 'Ion Cerere',
      phone: '+37369111222', cerere: { id: 'A1', rev: 3 } })
    expect(body()).not.toHaveProperty('pid')
    expect(screen.getByRole('status').textContent).toContain('Cererea a fost programată.')
  })

  it('номер в одной фише с тем же именем — фиша выбрана', async () => {
    win = { ...(win as CerereWindow), cerere: row({ in_fisa: [ION] }), people: [PICK] }
    const dlg = await book()
    expect(dlg.textContent).toContain('Telefonul din cerere este deja în fișa: Ion Cerere · dosar 142')
    go(dlg)
    await waitFor(() => expect(sent('/schedule/appointments')).toHaveLength(1))
    expect(body()).toMatchObject({ pid: 7 })
  })

  it('фиша с другим именем названа, но не выбрана; несколько — выбирает человек', async () => {
    win = { ...(win as CerereWindow), cerere: row({ in_fisa: [{ ...ION, name: 'Mama Cerere', same: false }] }), people: [PICK] }
    const one = await book()
    expect(one.textContent).toContain('în fișa: Mama Cerere · dosar 142')
    go(one)
    await waitFor(() => expect(sent('/schedule/appointments')).toHaveLength(1))
    expect(body()).not.toHaveProperty('pid')
    cleanup()
    win = { ...win, cerere: row({ in_fisa: [ION, { ...ION, id: 8, file_no: '143', same: false }] }),
      people: [PICK, { ...PICK, id: 8, name: 'Fiu Cerere', file_no: '' }] }
    const two = await book()
    expect(two.querySelector('.dp-addperson.on')).toBeNull()
    fireEvent.click(within(two).getByRole('button', { name: /Fiu Cerere · dosar 143/, hidden: true }))
    go(two)
    await waitFor(() => expect(sent('/schedule/appointments')).toHaveLength(2))
    expect(body()).toMatchObject({ pid: 8 })
  })

  it('заявку изменили на другом компьютере: слово в окне, набранное цело, повтор идёт со свежей правкой', async () => {
    const dlg = await book()
    const phone = within(dlg).getByLabelText<HTMLInputElement>('Telefon')
    fireEvent.change(phone, { target: { value: '068000999' } })
    post.mockRejectedValueOnce(refuse('cerere_stale', 'Cererea a fost deja marcată.'))
    win = { ...(win as CerereWindow), cerere: row({ rev: 4 }) }
    const n = lists()
    go(dlg)
    await waitFor(() => expect(within(dlg).getByRole('alert', { hidden: true }).textContent).toContain('deja marcată'))
    await waitFor(() => expect(lists()).toBe(n + 1))
    expect(phone.value).toBe('068000999')
    await act(async () => { await Promise.resolve() })
    go(dlg)
    await waitFor(() => expect(sent('/schedule/appointments')).toHaveLength(2))
    expect(body()).toMatchObject({ phone: '068000999', cerere: { id: 'A1', rev: 4 } })
  })

  it('по заявке уже есть визит: сказано в окне со ссылкой, второй — только после вопроса', async () => {
    const visit = { id: 5, text: 'Pentru această cerere există deja o programare: 23.12.2026, 09:00, Dr. Activ Doi.', href: '/admin/all?date=2026-12-23#vizita-5' }
    win = { ...(win as CerereWindow), visit }
    const other = { ...visit, id: 6, text: 'alta' }
    post.mockImplementation((p: string, b?: { cerere?: { visit?: number } }) => {
      if (!p.includes('/appointments')) return Promise.resolve(ok({ rows: [], phone: null, name: [] }))
      const now = b?.cerere?.visit === 5 ? other : b?.cerere?.visit === 6 ? null : visit
      if (!now) return Promise.resolve(ok(null, 'ok_cerere', 'gata'))
      return Promise.reject(new ApiError({ kind: 'conflict', code: 'cerere_visit', text: now.text, data: { visit: now } }, now.text))
    })
    const said = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const dlg = await book()
    expect(dlg.textContent).toContain(visit.text)
    expect(within(dlg).getByRole('link', { name: /Vezi în jurnal/, hidden: true }).getAttribute('href')).toBe(visit.href)
    go(dlg)
    await waitFor(() => expect(said).toHaveBeenCalledWith(`${visit.text} Adăugați încă una?`))
    expect(sent('/schedule/appointments')).toHaveLength(1)
    expect(screen.queryByRole('dialog', { hidden: true })).not.toBeNull()
    said.mockReturnValue(true)
    go(dlg)
    await waitFor(() => expect(sent('/schedule/appointments')).toHaveLength(4))
    expect(sent('/schedule/appointments').map((x) => (x[1] as { cerere: { visit?: number } }).cerere.visit)).toEqual([undefined, undefined, 5, 6])
    expect(said).toHaveBeenLastCalledWith('alta Adăugați încă una?')
  })

  it('закрыли окно, не записав: на сервер ничего не ушло', async () => {
    const dlg = await book()
    fireEvent.click(within(dlg).getByRole('button', { name: 'Închide', hidden: true }))
    await waitFor(() => expect(screen.queryByRole('dialog', { hidden: true })).toBeNull())
    expect(sent('/schedule/appointments')).toEqual([])
    expect(sent('/cereri')).toEqual([])
  })

  it('заявку уже закрыли: окно не открывается, слово и свежий список', async () => {
    win = refuse('cerere_gone', 'Cererea nu mai există.')
    await open()
    const n = lists()
    fireEvent.click(screen.getByRole('button', { name: /Programează/ }))
    expect((await screen.findByRole('alert')).textContent).toContain('Cererea nu mai există.')
    await waitFor(() => expect(lists()).toBe(n + 1))
    expect(screen.queryByRole('dialog', { hidden: true })).toBeNull()
  })
})
