import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
import type { DayForm } from '../schedule/day'
import type { PatientsPage, PatientsSummary } from './patients'
import { filtersFromParams, filtersToQuery } from './patients'
import { nativeClick } from '../../test/nativeClick'
import { openScreen } from '../../test/openScreen'
import { filtersOf, loadPatientsSearch, PatientsSearchScreen } from './PatientsSearchScreen'

/* Подмена слоя сети — ТОЛЬКО в этих проверках. */
const { get, post, postForm } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), postForm: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post, postForm }, loginUrl: () => '/admin/login?next=x' }
})

const SUMMARY: PatientsSummary = {
  tiles: [
    { icon: 'users', tone: 'g', value: '14', foot: "<span class='up'>+3</span> luna aceasta", href: '' },
    { icon: 'med', tone: 'b', value: '3', foot: 'la fel ca luna trecută', href: '' },
    { icon: 'cal', tone: 'v', value: '7', foot: '<span class=\'up\'>+7</span> față de luna trecută (0)', href: '/admin/stats' },
  ],
  doctors: ['Dr. Activ Doi', 'Dr. Activ Trei'],
  channels: [{ id: 'manual', label: 'Recepție' }, { id: 'excel', label: 'Import din fișier' }],
  statuses: [
    { id: 'arhivat', label: 'Arhivat', cls: 'arh' },
    { id: 'atentie', label: 'Necesită atenție', cls: 'att' },
    { id: 'tratament', label: 'În tratament', cls: 'trt' },
    { id: 'fara_vizite', label: 'Fără vizite', cls: 'off' },
    { id: 'inactiv', label: 'Inactiv', cls: 'off' },
    { id: 'activ', label: 'Activ', cls: 'act' },
  ],
  per: [10, 20, 50],
  clinic_doctors: ['Dr. Activ Doi', 'Dr. Activ Trei'],
}

const ROW = {
  id: 6, name: 'Avans Popescu', initials: 'AP', phone: '022220022', email: '', channel: 'manual',
  birth: '', year: '', file_no: '', age: null, doctor: 'Dr. Activ Doi', doctor_own: false, last: '14.09.2026', next: '',
  n_visits: 1, debt: -300, status: 'activ', archived: false,
}
const ROW2 = {
  id: 2, name: 'Dumitru Ganea', initials: 'DG', phone: '', email: 'dg@example.com', channel: 'excel',
  birth: '01.01.2003', year: '2003', file_no: 'D-77', age: 23, doctor: 'Dr. Activ Trei', doctor_own: true, last: '12.09.2026',
  next: '20.09 10:00', n_visits: 2, debt: 1200, status: 'atentie', archived: false,
}
const PAGE: PatientsPage = {
  rows: [ROW, ROW2], total: 14, page: 1, pages: 2, per: 10, sort: 'last', hidden_arh: 1, n_arh: 1,
}

const FORM: DayForm = {
  doctors: [{ id: 'd2', name: 'Dr. Activ Doi', spec: '' }], times: { d2: ['09:00', '10:00'] },
  hours: ['09:00', '10:00'], services: [{ id: 'consult', label: 'Consultație' }],
  doctor: 'd2', time: '09:30', birth_max: '2026-10-22',
}

const ok = <T,>(data: T, code = '', text = ''): ApiResult<T> => ({ data, code, text, tone: 'ok' })

/** Ответы по адресу: сводка — одна, страницы — по строке запроса. */
function serve(pages: Record<string, PatientsPage> = { '': PAGE }) {
  get.mockImplementation((path: string) => {
    if (path === '/patients/summary') return Promise.resolve(ok(SUMMARY))
    if (path.startsWith('/patients?') || path === '/patients') {
      const qs = path.slice('/patients'.length)
      const page = pages[qs]
      return page ? Promise.resolve(ok(page)) : Promise.reject(new Error(`no page for ${qs}`))
    }
    return Promise.reject(new Error(`unexpected ${path}`))
  })
}

function pageCalls(): string[] {
  return get.mock.calls.map((c) => c[0] as string).filter((p) => p !== '/patients/summary')
}
const summaryCalls = () => get.mock.calls.filter((c) => c[0] === '/patients/summary').length

/* Экран открывается маршрутом: отбор приходит из АДРЕСА. */
function open(url = '/admin/search', props: { navigate?: (u: string) => void; debounceMs?: number } = {}) {
  const { navigate, debounceMs = 0 } = props
  return openScreen('/admin/search', url,
    <PatientsSearchScreen debounceMs={debounceMs} {...(navigate ? { navigate } : {})} />,
    loadPatientsSearch, navigate)
}

afterEach(() => {
  cleanup()
  get.mockReset()
  post.mockReset()
})

describe('filters', () => {
  it('из параметров узла и обратно в адрес — без значений по умолчанию', () => {
    const f = filtersFromParams({ q: 'balan', st: 'inactiv', per: '10', sort: 'zzz', page: '3' })
    expect(f).toEqual({ q: 'balan', med: '', st: 'inactiv', ch: '', dat: '', imp: '', sort: 'last', page: 3, per: 10 })
    expect(filtersToQuery(filtersFromParams({ imp: '7', q: 'ana' }))).toBe('?q=ana&imp=7')
    expect(['abc', '0', '-3', '7;drop'].map((imp) => filtersFromParams({ imp }).imp)).toEqual(['', '', '', ''])
    expect(filtersToQuery(f)).toBe('?q=balan&st=inactiv&per=10&page=3')
    expect(filtersToQuery(f, false)).toBe('?q=balan&st=inactiv&per=10')
    expect(filtersToQuery(filtersFromParams({}))).toBe('')
    expect(filtersFromParams({ per: '7', page: '0' })).toMatchObject({ per: 20, page: 1 })
  })

  it('из АДРЕСА — правилом сервера: повтор ключа — последний, q обрезан', () => {
    const f = filtersOf(new URLSearchParams('q=%20gan%20&st=activ&st=inactiv&page=2'))
    expect(f).toMatchObject({ q: 'gan', st: 'inactiv', page: 2 })
  })
})

describe('PatientsSearchScreen', () => {
  it('из сети: вместо «Exportă» — слова сервера, картотека файлом только на ПК программы', async () => {
    serve({ '': { ...PAGE, remote: { code: 'only_local', tone: 'warn', text: 'Această acțiune se face doar pe calculatorul principal al clinicii' } } })
    open()
    expect(await screen.findByText('Avans Popescu')).toBeTruthy()
    expect(document.querySelector('a[href^="/admin/patients.xlsx"]')).toBeNull()
    expect(screen.getByRole('note').textContent).toMatch(/doar pe calculatorul principal/)
  })

  it('отбор по импорту: строка «Doar din importul…», запрос несёт imp, «Arată toți pacienții» снимает его', async () => {
    const only = { ...PAGE, rows: [ROW2], total: 1,
      import: { id: 7, gone: false, file: 'pacienti.xlsx', at: '13.11.2026 09:32', left: 36, undone: false } }
    serve({ '?imp=7': only, '': PAGE })
    const { router } = open('/admin/search?imp=7')
    expect(await screen.findByText('Dumitru Ganea')).toBeTruthy()
    expect(pageCalls()).toEqual(['/patients?imp=7'])
    const line = document.querySelector('.dp-pl-only') as HTMLElement
    expect(line.textContent).toContain('Doar din importul „pacienti.xlsx” · 13.11.2026 09:32 · 36 de fișe')
    expect(document.querySelector('a[href^="/admin/patients.xlsx"]')?.getAttribute('href')).toBe('/admin/patients.xlsx?imp=7')
    fireEvent.click(screen.getByRole('button', { name: 'Arată toți pacienții' }))
    expect(await screen.findByText('Avans Popescu')).toBeTruthy()
    expect(router.state.location.search).toBe('')
    expect(document.querySelector('.dp-pl-only')).toBeNull()
  })

  it('отбор по импорту: отменённый — словом; импорта нет — слова сервера и выход ко всем', async () => {
    serve({ '?imp=7': { ...PAGE, import: { id: 7, gone: false, file: 'a.csv', at: '13.11.2026 09:32', left: 1, undone: true } },
      '?imp=9': { ...PAGE, rows: [], total: 0, import: { id: 9, gone: true, text: 'Importul nu mai există sau a fost anulat' } } })
    open('/admin/search?imp=7')
    await waitFor(() => expect(document.querySelector('.dp-pl-only')?.textContent).toContain('1 fișă · import anulat'))
    cleanup()
    open('/admin/search?imp=9')
    await waitFor(() => expect(document.querySelector('.dp-pl-only')?.textContent).toContain('Importul nu mai există sau a fost anulat'))
    expect(screen.getByRole('button', { name: 'Arată toți pacienții' })).toBeTruthy()
  })

  it('«Importă» рядом с «Exportă» — только по праву сервера и только на ПК программы', async () => {
    serve({ '': { ...PAGE, can_import: true } })
    open()
    expect(await screen.findByText('Avans Popescu')).toBeTruthy()
    expect(screen.getByRole('link', { name: /Importă/ }).getAttribute('href')).toBe('/admin/patients/import')
    cleanup()
    serve()
    open()
    expect(await screen.findByText('Avans Popescu')).toBeTruthy()
    expect(document.querySelector('a[href="/admin/patients/import"]')).toBeNull()
    cleanup()
    serve({ '': { ...PAGE, can_import: true, remote: { code: 'only_local', tone: 'warn', text: 'doar pe calculatorul principal' } } })
    open()
    expect(await screen.findByText('Avans Popescu')).toBeTruthy()
    expect(document.querySelector('a[href="/admin/patients/import"]')).toBeNull()
  })

  it('строки: имя, «возраст · канал» второй строкой, долг и аванс, статус словами сервера, врач с последнего визита', async () => {
    serve()
    open()
    expect(await screen.findByText('Avans Popescu')).toBeTruthy()
    /* под именем «возраст · канал» словами сервера; e-mail остаётся в предпросмотре */
    expect(screen.getByText('Recepție', { selector: 'small' })).toBeTruthy()
    expect(screen.getByText('23 ani · Import din fișier', { selector: 'small' })).toBeTruthy()
    expect(screen.queryByText('dg@example.com')).toBeNull()
    expect(screen.getByText('avans 300').className).toBe('chip ok')
    expect(screen.getByText('1 200 MDL').className).toBe('chip bad')
    expect(screen.getByText('Activ', { selector: 'span' }).className).toBe('chip ok')
    expect(screen.getByText('Necesită atenție', { selector: 'span' }).className).toBe('chip warn')
    expect(screen.getByText('Dr. Activ Doi', { selector: 'td span' }).className).toBe('dp-pl-docn dim')
    expect(screen.getByText('› 20.09 10:00')).toBeTruthy()
    expect(screen.getByText('Fără telefon').tagName).toBe('I')
    /* подпись шапки — числа списка; кнопок «глаз»/«фиша» в строках нет */
    expect(document.querySelector('.dp-react-root > .sub')?.textContent).toBe('2 afișați din 14 · +3 luna aceasta')
    expect(document.querySelector('.pl-acts')).toBeNull()
    expect(screen.getByText('Total pacienți').parentElement?.querySelector('b')?.textContent).toBe('14')
    expect(screen.getByText(/Afișare 1–10 din 14 pacienți/)).toBeTruthy()
    expect(screen.getByText('arată')).toBeTruthy()
    expect((screen.getByText('Exportă').closest('a') as HTMLAnchorElement).getAttribute('href')).toBe('/admin/patients.xlsx')
    expect(screen.getByText('Ultima vizită').closest('a')?.querySelector('svg')).toBeTruthy()
    const opts = Array.from((screen.getByLabelText('Medic', { selector: 'select' }) as HTMLSelectElement).options).map((o) => o.value)
    expect(opts).toEqual(['', '-', 'Dr. Activ Doi', 'Dr. Activ Trei'])
    expect(screen.queryByText('Caută')).toBeNull()
    expect(screen.queryByText('Resetează')).toBeNull()
    expect(pageCalls()).toEqual(['/patients'])
  })

  it('«Fără vizite»: нейтральный бейдж словом сервера, дата записи рядом; свой пункт фильтра', async () => {
    const never = { ...ROW, status: 'fara_vizite', last: '', next: '20.09 10:00', debt: 0 }
    serve({ '': { ...PAGE, rows: [never] }, '?st=fara_vizite': { ...PAGE, rows: [never], total: 1, pages: 1 } })
    open()
    const row = (await screen.findByText('Avans Popescu')).closest('tr') as HTMLElement
    expect(row.querySelector('.chip')?.className).toBe('chip mute')
    expect(row.querySelector('.chip')?.textContent).toBe('Fără vizite')
    expect(row.textContent).toContain('› 20.09 10:00')
    const filter = screen.getByLabelText('Status', { selector: 'select' })
    expect([...filter.querySelectorAll('option')].map((o) => o.textContent)).toEqual(
      ['Toate statusurile', 'Arhivat', 'Necesită atenție', 'În tratament', 'Fără vizite', 'Inactiv', 'Activ'])
    fireEvent.change(filter, { target: { value: 'fara_vizite' } })
    await waitFor(() => expect(pageCalls()).toContain('/patients?st=fara_vizite'))
  })

  it('поиск: буква ждёт паузу и уезжает параметром q, адрес страницы повторяет отбор', async () => {
    const found: PatientsPage = { ...PAGE, rows: [ROW2], total: 1, pages: 1, hidden_arh: 0 }
    serve({ '': PAGE, '?q=gan': found })
    const { router } = open()
    await screen.findByText('Avans Popescu')
    fireEvent.change(screen.getByLabelText('Caută pacient, telefon, e-mail…'), { target: { value: 'gan' } })
    expect(await screen.findByText(/Afișare 1–1 din 1 pacienți/)).toBeTruthy()
    expect(screen.queryByText('Avans Popescu')).toBeNull()
    expect(pageCalls()).toEqual(['/patients', '/patients?q=gan'])
    expect(router.state.location.search).toBe('?q=gan')
    expect(router.state.historyAction).toBe('REPLACE')
    expect(screen.getByText('Resetează')).toBeTruthy()
    fireEvent.click(screen.getByText('Resetează'))
    expect(await screen.findByText('Avans Popescu')).toBeTruthy()
    expect(router.state.location.search).toBe('')
    expect((screen.getByLabelText('Caută pacient, telefon, e-mail…') as HTMLInputElement).value).toBe('')
  })

  it('фильтр статуса и сортировка идут сразу, страница сбрасывается', async () => {
    serve({ '?page=2': { ...PAGE, page: 2 }, '?st=atentie': { ...PAGE, rows: [ROW2], total: 1, pages: 1 },
            '?st=atentie&sort=name': { ...PAGE, rows: [ROW2], total: 1, pages: 1, sort: 'name' } })
    const { router } = open('/admin/search?page=2')
    await screen.findByText('Avans Popescu')
    expect(pageCalls()).toEqual(['/patients?page=2'])
    fireEvent.change(screen.getByLabelText('Status', { selector: 'select' }), { target: { value: 'atentie' } })
    await waitFor(() => expect(pageCalls()).toContain('/patients?st=atentie'))
    fireEvent.click(screen.getByText('Pacient'))
    await waitFor(() => expect(pageCalls()).toContain('/patients?st=atentie&sort=name'))
    expect(router.state.location.search).toBe('?st=atentie&sort=name')
  })

  it('страницы: ссылки с адресом, размер страницы с сервера', async () => {
    serve({ '': PAGE, '?page=2': { ...PAGE, rows: [ROW2], page: 2 },
            '?per=50': { ...PAGE, rows: [ROW, ROW2], per: 50, pages: 1 } })
    open()
    await screen.findByText('Avans Popescu')
    const next = screen.getByText('›', { selector: 'a' }) as HTMLAnchorElement
    expect(next.getAttribute('href')).toBe('/admin/search?page=2')
    fireEvent.click(next)
    await waitFor(() => expect(pageCalls()).toContain('/patients?page=2'))
    expect(await screen.findByText(/Afișare 11–14 din 14/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText('/ pagină'), { target: { value: '50' } })
    await waitFor(() => expect(pageCalls()).toContain('/patients?per=50'))
  })

  it('клик по строке: предпросмотр приходит куском сервера, Escape закрывает', async () => {
    serve()
    get.mockImplementationOnce((path: string) => (path === '/patients/summary' ? Promise.resolve(ok(SUMMARY)) : Promise.resolve(ok(PAGE))))
    const base = get.getMockImplementation()!
    get.mockImplementation((path: string) => (path === '/patients/6/peek'
      ? Promise.resolve(ok({ html: "<div class='pp-head'><b>Avans Popescu</b></div><a href='/admin/patient/6'>Editează</a>" }))
      : base(path)))
    const { router } = open()
    fireEvent.click(await screen.findByText('Avans Popescu'))
    expect(await screen.findByText('Editează')).toBeTruthy()
    expect(document.querySelector('aside')?.className).toBe('ppanel open')
    expect(document.getElementById('plr6')?.className).toBe('on')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(document.querySelector('aside')?.className).toBe('ppanel')
    expect(screen.queryByText('Editează')).toBeNull()

    /* ссылка в прозе предпросмотра — переход роутером, не документ: голая перезагружала бы окно */
    fireEvent.click(screen.getByText('Avans Popescu'))
    const link = await screen.findByText('Editează')
    let native = true
    await act(async () => { native = nativeClick(link) })
    expect(native).toBe(false)
    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/patient/6'))
  })

  it('от пациента к пациенту — прежняя сводка стоит до ответа, «Se încarcă…» только у задержавшегося', async () => {
    serve()
    const base = get.getMockImplementation()!
    let release: (v: unknown) => void = () => undefined
    const held = new Promise((r) => { release = r })
    get.mockImplementation((path: string) => (
      path === '/patients/6/peek' ? Promise.resolve(ok({ html: "<div class='pp-head'><b>Sumar Avans</b></div>" }))
        : path === '/patients/2/peek' ? held
          : base(path)))
    open()
    fireEvent.click(await screen.findByText('Avans Popescu'))
    expect(await screen.findByText('Sumar Avans')).toBeTruthy()

    /* щелчок по другому: выбран уже он, а в панели — прежняя сводка, без слова
       ожидания и не нажимаемая (её ссылки ведут к прежнему пациенту) */
    fireEvent.click(document.querySelector('#plr2 button') as HTMLButtonElement)
    expect(document.getElementById('plr2')?.className).toBe('on')
    expect(screen.queryByText('Se încarcă…')).toBeNull()
    const stale = screen.getByText('Sumar Avans').closest('[inert]')
    expect(stale).toBeTruthy()
    expect(stale?.getAttribute('aria-busy')).toBe('true')

    /* ответ задержался — тогда словом */
    expect(await screen.findByText('Se încarcă…')).toBeTruthy()
    expect(screen.queryByText('Sumar Avans')).toBeNull()

    await act(async () => { release(ok({ html: "<div class='pp-head'><b>Sumar Ganea</b></div>" })) })
    const fresh = await screen.findByText('Sumar Ganea')
    expect(fresh.closest('[inert]')).toBeNull()
    expect(screen.queryByText('Se încarcă…')).toBeNull()
  })

  it('Escape, пока сводка в пути, — опоздавший ответ панель не открывает', async () => {
    serve()
    const base = get.getMockImplementation()!
    let release: (v: unknown) => void = () => undefined
    const held = new Promise((r) => { release = r })
    get.mockImplementation((path: string) => (path === '/patients/6/peek' ? held : base(path)))
    open()
    fireEvent.click(await screen.findByText('Avans Popescu'))
    expect(document.querySelector('aside')?.className).toBe('ppanel open')
    fireEvent.keyDown(document, { key: 'Escape' })
    await act(async () => { release(ok({ html: '<b>Sumar tardiv</b>' })) })
    expect(document.querySelector('aside')?.className).toBe('ppanel')
    expect(screen.queryByText('Sumar tardiv')).toBeNull()
  })

  it('панель-ящик уезжает со своей сводкой, подсказка возвращается после выезда', async () => {
    serve()
    const base = get.getMockImplementation()!
    get.mockImplementation((path: string) => (path === '/patients/6/peek'
      ? Promise.resolve(ok({ html: "<div class='pp-head'><b>Sumar Avans</b></div><a href='/admin/patient/6'>Editează</a>" }))
      : base(path)))
    /* узкое окно: таблица стилей делает панель ящиком (`position: fixed`);
       jsdom стилей не считает — положение подставлено */
    const real = window.getComputedStyle
    const spy = vi.spyOn(window, 'getComputedStyle').mockImplementation((el, pseudo) => {
      const cs = real(el, pseudo)
      return (el as Element).classList?.contains('ppanel')
        ? new Proxy(cs, { get: (t, k) => (k === 'position' ? 'fixed' : Reflect.get(t, k)) }) : cs
    })
    try {
      open()
      fireEvent.click(await screen.findByText('Avans Popescu'))
      expect(await screen.findByText('Sumar Avans')).toBeTruthy()
      fireEvent.keyDown(document, { key: 'Escape' })
      const aside = document.querySelector('aside') as HTMLElement
      /* закрыта, выбор снят — а содержимое прежнее и не нажимается */
      expect(aside.className).toBe('ppanel')
      expect(document.getElementById('plr6')?.className ?? '').not.toContain('on')
      expect(screen.getByText('Sumar Avans').closest('[inert]')).toBeTruthy()
      expect(screen.queryByText(/Alegeți un pacient/)).toBeNull()
      /* выезд кончился — подсказка пустой панели на месте */
      const done = new Event('transitionend', { bubbles: true })
      Object.defineProperty(done, 'propertyName', { value: 'transform' })
      fireEvent(aside, done)
      expect(screen.queryByText('Sumar Avans')).toBeNull()
      expect(screen.getByText(/Alegeți un pacient/)).toBeTruthy()
    } finally {
      spy.mockRestore()
    }
  })

  it('прежняя сводка ушла, новая в пути — место под ней держится прежней высоты', async () => {
    serve()
    const base = get.getMockImplementation()!
    get.mockImplementation((path: string) => (
      path === '/patients/6/peek' ? Promise.resolve(ok({ html: '<b>Sumar Avans</b>', person: null }))
        : path === '/patients/2/peek' ? new Promise(() => undefined) : base(path)))
    const spy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 278, 321))
    try {
      open()
      fireEvent.click(await screen.findByText('Avans Popescu'))
      await screen.findByText('Sumar Avans')
      fireEvent.click(document.querySelector('#plr2 button') as HTMLButtonElement)
      const wait = (await screen.findByText('Se încarcă…')).closest('.pp-empty') as HTMLElement
      expect(wait.style.minHeight).toBe('321px')
    } finally {
      spy.mockRestore()
    }
  })

  it('предпросмотр исчезнувшей фиши — своя фраза', async () => {
    serve()
    const base = get.getMockImplementation()!
    get.mockImplementation((path: string) => (path === '/patients/2/peek'
      ? Promise.reject(new ApiError({ kind: 'server', status: 404, code: '', text: '' }, 'nf'))
      : base(path)))
    open()
    await screen.findByText('Dumitru Ganea')
    fireEvent.click(document.querySelector('#plr2 button') as HTMLButtonElement)
    expect(await screen.findByText('Fișa nu mai există.')).toBeTruthy()
  })

  it('новая фиша: диалог шлёт поля и уводит по адресу сервера; отказ — словами', async () => {
    serve()
    const navigate = vi.fn()
    post.mockRejectedValueOnce(new ApiError({ kind: 'validation', code: 'bad_pat', text: 'Lipsește numele', field: 'name' }, 'v'))
    post.mockResolvedValueOnce(ok({ id: 9, url: '/admin/patient/9?msg=new_pat' }, 'new_pat', 'Pacient adăugat'))
    const { router } = open('/admin/search', { navigate })
    await screen.findByText('Avans Popescu')
    fireEvent.click(screen.getByRole('button', { name: 'Adaugă pacient' }))
    const form = document.querySelector('dialog form') as HTMLFormElement
    fireEvent.submit(form)
    expect(await screen.findByText('Lipsește numele')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Nume și prenume'), { target: { value: 'Ion Nou' } })
    fireEvent.change(screen.getByLabelText('Telefon', { selector: 'dialog input' }), { target: { value: '060 111 222' } })
    fireEvent.change(screen.getByLabelText('Data nașterii', { selector: 'dialog input' }), { target: { value: '1990-05-06' } })
    fireEvent.change(screen.getByLabelText('Medic curant'), { target: { value: 'Dr. Activ Trei' } })
    fireEvent.submit(form)
    /* новая фиша открывается ПЕРЕХОДОМ по адресу сервера (с ?msg= для плашки оболочки), а не
       документом — `navigate` экрана остаётся входу. */
    await waitFor(() => expect(router.state.location.pathname + router.state.location.search)
      .toBe('/admin/patient/9?msg=new_pat'))
    expect(navigate).not.toHaveBeenCalled()
    expect(post).toHaveBeenLastCalledWith('/patients', {
      name: 'Ion Nou', phone: '060 111 222', birth_date: '1990-05-06', email: '', primary_doctor: 'Dr. Activ Trei',
    })
  })

  it('«fără telefon» выключает и чистит поле телефона', async () => {
    serve()
    open()
    await screen.findByText('Avans Popescu')
    const phone = screen.getByLabelText('Telefon', { selector: 'dialog input' }) as HTMLInputElement
    fireEvent.change(phone, { target: { value: '069' } })
    fireEvent.click(screen.getByLabelText('fără telefon'))
    expect(phone.disabled).toBe(true)
    expect(phone.value).toBe('')
  })

  it('пустые виды: «Nimic găsit» при отборе, «Toți … în arhivă» без отбора', async () => {
    const empty: PatientsPage = { ...PAGE, rows: [], total: 0, pages: 1, hidden_arh: 0 }
    serve({ '': { ...empty, n_arh: 2 }, '?q=zz': { ...empty, n_arh: 2 } })
    open()
    expect(await screen.findByText('Toți pacienții sunt în arhivă')).toBeTruthy()
    expect(screen.getByText(/2 fișe arhivate/)).toBeTruthy()
    expect(screen.queryByText(/Afișare/)).toBeNull()
    fireEvent.change(screen.getByLabelText('Caută pacient, telefon, e-mail…'), { target: { value: 'zz' } })
    expect(await screen.findByText('Niciun pacient găsit')).toBeTruthy()
  })

  it('401 при загрузке — уходим на вход, экран не рисуется', async () => {
    get.mockRejectedValue(new ApiError({ kind: 'unauthenticated' }, 'u'))
    const navigate = vi.fn()
    open('/admin/search', { navigate })
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/admin/login?next=x'))
    expect(document.querySelector('.dp-pl-grid')).toBeNull()
  })

  it('движок молчит — плашка и повтор', async () => {
    get.mockRejectedValueOnce(new ApiError({ kind: 'network', detail: 'down' }, 'n'))
    open()
    expect(await screen.findByText(/Programul nu răspunde/)).toBeTruthy()
    serve()
    fireEvent.click(screen.getByText('Reîncearcă'))
    expect(await screen.findByText('Avans Popescu')).toBeTruthy()
  })
  it('сводка — ОДИН раз на открытие: смена отбора тянет только страницу списка', async () => {
    serve({ '': PAGE, '?st=atentie': { ...PAGE, rows: [ROW2], total: 1, pages: 1 },
            '?st=atentie&sort=name': { ...PAGE, rows: [ROW2], total: 1, pages: 1, sort: 'name' } })
    open()
    await screen.findByText('Avans Popescu')
    fireEvent.change(screen.getByLabelText('Status', { selector: 'select' }), { target: { value: 'atentie' } })
    await waitFor(() => expect(pageCalls()).toContain('/patients?st=atentie'))
    fireEvent.click(screen.getByText('Pacient'))
    await waitFor(() => expect(pageCalls()).toContain('/patients?st=atentie&sort=name'))
    expect(summaryCalls()).toBe(1)
  })

  it('F5 на адресе отбора — тот же список: свежий роутер просит то же', async () => {
    serve({ '': PAGE, '?st=atentie': { ...PAGE, rows: [ROW2], total: 1, pages: 1 } })
    const { router } = open()
    await screen.findByText('Avans Popescu')
    fireEvent.change(screen.getByLabelText('Status', { selector: 'select' }), { target: { value: 'atentie' } })
    await screen.findByText(/Afișare 1–1 din 1 pacienți/)
    const last = pageCalls().at(-1)
    const at = router.state.location.pathname + router.state.location.search
    cleanup()
    get.mockClear()
    open(at)
    expect(await screen.findByText(/Afișare 1–1 din 1 pacienți/)).toBeTruthy()
    expect(pageCalls()).toEqual([last])
    expect((screen.getByLabelText('Status', { selector: 'select' }) as HTMLSelectElement).value).toBe('atentie')
  })

  it('буква ждёт паузу: до неё адрес прежний, после — с q', async () => {
    serve({ '': PAGE, '?q=gan': { ...PAGE, rows: [ROW2], total: 1, pages: 1, hidden_arh: 0 } })
    const { router } = open('/admin/search', { debounceMs: 60 })
    await screen.findByText('Avans Popescu')
    fireEvent.change(screen.getByLabelText('Caută pacient, telefon, e-mail…'), { target: { value: 'gan' } })
    expect(router.state.location.search).toBe('')
    expect((screen.getByLabelText('Caută pacient, telefon, e-mail…') as HTMLInputElement).value).toBe('gan')
    await waitFor(() => expect(router.state.location.search).toBe('?q=gan'))
    expect(await screen.findByText(/Afișare 1–1 din 1 pacienți/)).toBeTruthy()
  })

  it('щелчок по сортировке за миг до паузы не теряет набранное', async () => {
    serve({ '': PAGE, '?q=gan&sort=name': { ...PAGE, rows: [ROW2], total: 1, pages: 1, sort: 'name' } })
    const { router } = open('/admin/search', { debounceMs: 10_000 })
    await screen.findByText('Avans Popescu')
    fireEvent.change(screen.getByLabelText('Caută pacient, telefon, e-mail…'), { target: { value: 'gan' } })
    fireEvent.click(screen.getByText('Pacient'))
    await waitFor(() => expect(router.state.location.search).toBe('?q=gan&sort=name'))
    await waitFor(() => expect(pageCalls()).toContain('/patients?q=gan&sort=name'))
  })

  it('страница за пределом: сервер схлопнул — адрес за ним, список по поправленному', async () => {
    serve({ '': PAGE, '?page=9': { ...PAGE, rows: [ROW2], page: 2 }, '?page=2': { ...PAGE, rows: [ROW2], page: 2 } })
    const { router } = open()
    await screen.findByText('Avans Popescu')
    await act(() => router.navigate('/admin/search?page=9', { replace: true }))
    await waitFor(() => expect(router.state.location.search).toBe('?page=2'))
    expect(await screen.findByText(/Afișare 11–/)).toBeTruthy()
  })

  it('отказ дочитки — плашка, и «занято» не висит', async () => {
    serve({ '': PAGE })
    open()
    await screen.findByText('Avans Popescu')
    fireEvent.change(screen.getByLabelText('Status', { selector: 'select' }), { target: { value: 'inactiv' } })
    expect(await screen.findByText(/Programul nu răspunde/)).toBeTruthy()
    expect(document.querySelector('section')?.getAttribute('aria-busy')).toBe('false')
  })
})

describe('«Programează» из списка', () => {
  const dlg = () => document.querySelector('dialog.dp-adddlg') as HTMLDialogElement | null
  const peekOf = (p: typeof ROW | typeof ROW2, note = '') => ok({
    html: `<div class='pp-btns'><button type='button' data-book>Programează</button><a href='/admin/patient/${p.id}'>Profil</a></div><i>${note}</i>`,
    person: { id: p.id, name: p.name, phone: p.phone, year: p.year, file_no: p.file_no, last: p.last },
  })

  /** Сервер списка, сводки и формы дня; `peeks` и `lists` — ответы по очереди, последний остаётся. */
  function serveBooking({ rows = [PAGE], peeks = [peekOf(ROW)] }: {
    rows?: PatientsPage[]; peeks?: ApiResult<unknown>[]
  } = {}) {
    const next = <T,>(xs: T[]) => (xs.length > 1 ? xs.shift() : xs[0]) as T
    const lists = [...rows]
    const sums = [...peeks]
    get.mockImplementation((path: string) => {
      if (path === '/patients/summary') return Promise.resolve(ok(SUMMARY))
      if (path.startsWith('/patients?') || path === '/patients') return Promise.resolve(ok(next(lists)))
      if (path.endsWith('/peek')) return Promise.resolve(next(sums))
      if (path === '/schedule/day?screen=new_appt') return Promise.resolve(ok({ date: '2026-10-22', form: FORM }))
      return Promise.reject(new Error(`unexpected ${path}`))
    })
    post.mockImplementation((path: string) => (path.startsWith('/schedule/appointments')
      ? Promise.resolve(ok(undefined, 'ok', 'Programare adăugată')) : Promise.reject(new Error(`unexpected ${path}`))))
  }
  const booked = () => post.mock.calls.filter((c) => (c[0] as string).startsWith('/schedule/appointments'))
  const peeks = () => get.mock.calls.filter((c) => (c[0] as string).endsWith('/peek')).length
  const send = () => act(async () => { fireEvent.submit(dlg()?.querySelector('form') as HTMLFormElement) })

  it('кнопка сводки: окно с этим пациентом, запись по номеру фиши, человек остаётся в своём отборе', async () => {
    const after = { ...PAGE, rows: [{ ...ROW, next: '22.10 09:30' }, ROW2] }
    serveBooking({ rows: [PAGE, after], peeks: [peekOf(ROW), peekOf(ROW, 'Următoarea vizită')] })
    const { router } = open('/admin/search?imp=7&page=1')
    fireEvent.click(await screen.findByText('Avans Popescu'))
    const from = await screen.findByText('Programează', { selector: '[data-book]' })
    from.focus()
    fireEvent.click(from)
    await waitFor(() => expect(dlg()?.open).toBe(true))
    expect(dlg()?.textContent).toContain('Avans Popescu')
    expect((dlg()?.querySelector('input[placeholder="Telefon"]') as HTMLInputElement).value).toBe('022220022')
    const before = document.getElementById('plr6')

    await send()
    expect(booked().length).toBe(1)
    expect(booked()[0]?.[0]).toBe('/schedule/appointments?screen=new_appt')
    expect(booked()[0]?.[1]).toMatchObject({ pid: 6, doctor: 'd2', date: '2026-10-22', time: '09:30', nophone: false })
    expect(await screen.findByText(/22\.10 09:30/)).toBeTruthy()
    /* строка обновлена на месте: тот же узел, тот же отбор, та же выбранная фиша */
    expect(document.getElementById('plr6')).toBe(before)
    expect(before?.className).toBe('on')
    expect(router.state.location.search).toBe('?imp=7&page=1')
    expect(pageCalls().filter((p) => !p.endsWith('/peek') && p.startsWith('/patients'))).toEqual(['/patients?imp=7', '/patients?imp=7'])
    expect(await screen.findByText('Următoarea vizită')).toBeTruthy()
    expect(document.activeElement).toBe(document.querySelector('[data-book]'))
    const toast = document.querySelector('.toastbox')
    expect(toast?.textContent).toContain('Programare adăugată')
    expect(toast?.querySelector('a')?.getAttribute('href')).toBe('/admin/all?date=2026-10-22')
    expect(toast?.querySelector('a')?.textContent).toBe('Vezi în jurnal ›')
  })

  it('пока свежий список в пути — прежний стоит, «занято» нет', async () => {
    serveBooking()
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'Programează: Avans Popescu' }))
    await waitFor(() => expect(dlg()?.open).toBe(true))
    const base = get.getMockImplementation()!
    get.mockImplementation((path: string) => (path === '/patients' ? new Promise(() => undefined) : base(path)))
    await send()
    expect(pageCalls().filter((p) => p === '/patients').length).toBe(2)
    expect(document.querySelectorAll('.dp-pl-tbl tbody tr').length).toBe(2)
    expect(document.querySelector('section.dp-react-root')?.getAttribute('aria-busy')).toBe('false')
  })

  it('значок строки открывает окно, а не предпросмотр; у архивной фиши значка нет', async () => {
    serveBooking({ rows: [{ ...PAGE, rows: [ROW2, { ...ROW, status: 'arhivat', archived: true }] }] })
    open()
    await screen.findByText('Avans Popescu')
    const icons = screen.getAllByRole('button', { name: /^Programează/ })
    expect(icons.map((b) => b.closest('tr')?.id)).toEqual(['plr2'])
    fireEvent.click(icons[0] as HTMLElement)
    await waitFor(() => expect(dlg()?.open).toBe(true))
    expect(peeks()).toBe(0)
    expect(document.querySelector('aside')?.className).toBe('ppanel')
    expect(document.getElementById('plr2')?.className).toBe('')
    /* пациент без телефона: запись уходит с отметкой «fără telefon» и номером фиши */
    expect(dlg()?.textContent).toContain('Dumitru Ganea')
    await send()
    expect(booked()[0]?.[1]).toMatchObject({ pid: 2, phone: '', nophone: true })
  })

  it('Escape при открытом окне закрывает окно, а не панель под ним', async () => {
    serveBooking()
    open()
    fireEvent.click(await screen.findByText('Avans Popescu'))
    fireEvent.click(await screen.findByText('Programează', { selector: '[data-book]' }))
    await waitFor(() => expect(dlg()?.open).toBe(true))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(document.querySelector('aside')?.className).toBe('ppanel open')
    expect(document.getElementById('plr6')?.className).toBe('on')
    fireEvent.click(dlg()?.querySelector('.dlg-head button') as HTMLButtonElement)
    await waitFor(() => expect(dlg()).toBeNull())
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(document.querySelector('aside')?.className).toBe('ppanel')
  })

  it('отказ записи — в окне; список не перечитан', async () => {
    serveBooking()
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'Programează: Avans Popescu' }))
    await waitFor(() => expect(dlg()?.open).toBe(true))
    post.mockImplementation((path: string) => Promise.reject(path.startsWith('/schedule/appointments')
      ? new ApiError({ kind: 'conflict', code: 'conflict', text: 'Medicul este ocupat' }, 'x') : new Error(path)))
    await send()
    expect(dlg()?.open).toBe(true)
    expect(dlg()?.querySelector('[role=alert]')?.textContent).toBe('Medicul este ocupat')
    expect(pageCalls().filter((p) => p === '/patients').length).toBe(1)
  })
})
