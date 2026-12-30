import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screenRoute } from '../../hooks/useRouteLoad'
import { shift } from '../../utils/date'
import { DashScreen, loadDash } from './DashScreen'
import { clinicNow } from './dashFx'
import { allowMotion } from '../../test/motion'
import { ConfirmHost } from '../../components/ConfirmHost'
import { Bell } from '../notices/Bell'
import { seenOf, type DashAppt, type DashModel, type TelInboxModel, type TelRow } from './dash'

/* Панель дня целиком: ОДИН конверт кормит пять блоков, и экран живой.
   Фикстуры ТОЛЬКО этих проверок. */

const NOW = new Date(2026, 8, 19, 11, 30).getTime()
const TODAY = clinicNow('', new Date(NOW)).day

function model(over: Partial<DashModel> = {}): DashModel {
  return {
    screen: 'panel', date: TODAY, day_label: 'Sâ 19.09.2026',
    day_long: 'Sâmbătă, 19 septembrie 2026', live: true,
    canvas: {
      date: TODAY, empty: false, base_min: 540, tight: false,
      hours: [{ h: 9, label: '09:00', now: false }, { h: 10, label: '10:00', now: true }],
      bands: { top: null, bottom: null },
      columns: [{
        key: 'k:d2', id: 'd2', name: 'Dr. Ion', orphan: false, spec: 'Terapeut',
        off: false, hue: 'var(--teal)', photo: '', initials: 'DI', room: '', phone: '',
        count: 1, free: '10:00', occupancy: { busy: 60, cap: 480, pct: 13 },
        title: 'Dr. Ion', cells: [true, true], relink: null,
        blocks: [{
          kind: 'appt', id: 1, time: '09:00', min: 540, dur: 60, busy: true, movable: true,
          top: 0, height: 1, col: 0, of: 1, title: '09:00 · 60′ · Consultație · Ion Popa',
          name: 'Ion Popa', service: 'Consultație', phone: '069000000',
          status: 'confirmed', status_label: 'confirmată', urgent: false, source: 'manual',
          comment: '', comment_cut: '', age: null,
          doctor: 'Dr. Ion', pid: 17, rec: false, call: '', callable: true, clickable: true,
          service_id: 'consult', service_edit: true,
          bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null,
        }],
      }],
    },
    agenda: {
      count: 1, today: true,
      items: [{
        id: 1, time: '09:00', dur: 60, name: 'Ion Popa', service: 'Consultație',
        status: 'confirmed', badge: { cls: 'act', label: 'Confirmată' }, urgent: false,
        bar: 'var(--green)', state: 'future', clickable: true, patient_id: 17,
        wait_since: null, comment: '',
        doctor: 'Dr. Ion', doctor_id: 'd2', phone: '069 123 456',
        start_ms: NOW - 150 * 60_000, end_ms: NOW - 90 * 60_000, end: '10:00', in_at: '',
      }],
    },
    occupancy: { value: 13 },
    actions: { confirmed: [{ to: 'waiting', cls: 'b-wait', label: 'A venit', confirm: '' }] },
    note_actions: { confirmed: [{ to: 'cancelled', cls: 'b-cancel', label: 'Șterge', confirm: '' }] },
    note_ends: [10, 11, 12],
    desk: {
      confirm_today: { day: 'azi', date: '2026-09-20', n: 0, n_ok: 0, n_left: 0, items: [] },
      confirm: { day: 'mâine', date: '2026-09-21', n: 1, n_ok: 0, n_left: 1, items: [
        { id: 7, pid: 17, time: '09:00', name: 'Ion Popa', phone: '069000000', doctor: 'Dr. Ion', service: 'Consultație', call: '', call_at: '', call_by: '' },
      ] },
      unscheduled: { items: [], n: 0, sum_s: '0' },
      unclosed: { items: [], n: 0 },
      lost: { items: [], n: 0 },
      collect: null,
      free: [{ dk: 'd2', name: 'Dr. Ion', when: 'azi 11:00', today: true, href: `/admin?date=${TODAY}` }],
      recall: null,
    },
    slotform: { services: [{ id: 'consult', label: 'Consultație' }], birth_max: TODAY,
      sms: false },
    minical: {
      title: 'Septembrie 2026', weekdays: ['Lu', 'Ma', 'Mi', 'Jo', 'Vi', 'Sâ', 'Du'],
      weeks: [[
        { date: TODAY, day: 19, other: false, today: true, selected: true, busy: true,
          href: `/admin?date=${TODAY}` },
      ]],
      prev: { date: '2026-08-01', href: '/admin?date=2026-08-01' },
      next: { date: '2026-10-01', href: '/admin?date=2026-10-01' },
    },
    ...over,
  }
}

function reply(status: number, data: unknown, head: Record<string, string> = {}): Response {
  const headers: Record<string, string> = {
    'X-DP-V': '1.27.0', 'X-DP-Hash': 'h1', ...head,
  }
  if (data !== null) headers['content-type'] = 'application/json'
  return new Response(
    data === null ? null : JSON.stringify({ ok: true, code: '', text: '', tone: 'ok', data }),
    { status, headers })
}

/** Тело POST из записанного вызова `fetch`: мок объявлен одним параметром, второй — приведением. */
function bodyOf(call: unknown): Record<string, unknown> {
  return JSON.parse(String((call as [string, RequestInit])[1].body))
}

/** Ответ КОМАНДЫ живой поверхности: код и слово, и НИ БАЙТА состояния. */
function cmdReply(code: string, text: string, status = 200): Response {
  return new Response(
    JSON.stringify({ ok: status === 200, code, text, tone: status === 200 ? 'ok' : 'err' }),
    { status, headers: { 'content-type': 'application/json' } })
}

beforeEach(() => {
  document.body.dataset.v = '1.27.0'
  vi.useFakeTimers({ shouldAdvanceTime: true })
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  /* память дня — в sessionStorage, ключом на день: не чистить — следующая проверка начнёт со снимком предыдущей */
  sessionStorage.clear()
})

/* экран — тем же маршрутом, что в App.tsx: первый ответ канала добывает `loadDash`, дальше опрос `useLive`;
   без загрузчика экран ждёт засев вечно */
function mount(url = `/admin?date=${TODAY}`, navigate: (u: string) => void = () => {}) {
  const router = createMemoryRouter([screenRoute('/admin', <DashScreen />, loadDash, navigate)],
    { initialEntries: [url] })
  return { router, ...render(<RouterProvider router={router} />) }
}

const show = async (url?: string) => {
  mount(url)
  await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
}

describe('первый ответ канала — загрузчиком', () => {
  /* Маршрут ТОТ ЖЕ, что в App.tsx (`LOADS.schedule_dash`): загрузчик добывает
     первый ответ, экран получает его засевом. */
  const mountLoaded = (url = `/admin?date=${TODAY}`) => {
    const router = createMemoryRouter([screenRoute('/admin', <DashScreen />, loadDash)],
      { initialEntries: [url] })
    return { router, ...render(<RouterProvider router={router} />) }
  }

  it('панель стоит в первом кадре маршрута: один запрос до отрисовки, опрос продолжается с его отпечатком', async () => {
    const f = vi.fn(async () => reply(200, model(), { 'X-DP-Hash': 'h1' }))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    const { router } = mountLoaded()
    /* пока загрузчик бежит, узел в ожидании, а не пуст без объяснения */
    await waitFor(() => expect(router.state.initialized).toBe(true))
    await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
    expect(f).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(f).toHaveBeenCalledTimes(2))
    expect((f.mock.calls[1] as unknown as [string, RequestInit])[1].headers).toEqual({ 'X-DP-Hash': 'h1' })
  })

  it('загрузчик: сессия кончилась — уход на вход, как у всех экранов', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 401 })) as unknown as typeof fetch)
    const leave = vi.fn()
    const router = createMemoryRouter([screenRoute('/admin', <DashScreen />, loadDash, leave)],
      { initialEntries: [`/admin?date=${TODAY}`] })
    render(<RouterProvider router={router} />)
    await waitFor(() => expect(leave).toHaveBeenCalledWith(expect.stringContaining('/admin/login')))
  })
})

describe('панель дня — экран целиком', () => {
  it('ОДИН конверт кормит все четыре блока сразу', async () => {
    /* панель включается целиком: половина на новых данных и половина на старых — два разных дня рядом */
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await show()

    expect(document.querySelectorAll('.gridbody .gcol').length).toBe(1)
    expect(document.querySelector('.mcal b')?.textContent).toBe('Septembrie 2026')
    /* у сегодняшнего дня счётчик — цифра вкладки «Toate» над повесткой */
    expect(document.querySelector('.fl-tab.on span')?.textContent).toBe('Toate')
    expect(document.querySelector('.fl-tab.on b')?.textContent).toBe('1')
    /* цифры дня — строкой шапки «La recepție», списки стойки — из того же конверта */
    /* подзаголовок — из того же конверта: дата словами, число, загрузка */
    expect(document.querySelector('.dp-react-root > .sub')?.textContent)
      .toBe('Sâmbătă, 19 septembrie 2026 · 1 programare · 13% ocupare')
    expect(document.querySelector('.mcal .dot')).toBeTruthy()
    expect(document.querySelector('.desk')?.textContent).toContain('De confirmat mâine')
    expect(document.querySelector('.desk')?.textContent).toContain('Dr. Ion')
  })

  it('«După stare»: квадраты стадий — сразу за «Zi · Săptămâna», строки слов на главной нет', async () => {
    const m = model()
    vi.stubGlobal('fetch', vi.fn(async () => reply(200,
      { ...m, canvas: { ...m.canvas, fill: [{ key: 'conf', label: 'confirmată' }] } })))
    document.documentElement.dataset.fill = 'status'
    try {
      await show()
      const dots = document.querySelector('.dp-daynav > .dp-fill-dots')
      expect(dots?.previousElementSibling?.classList.contains('dp-seg')).toBe(true)
      expect(dots?.querySelector('.dp-fill-sq')?.getAttribute('title')).toBe('confirmată · 0')
      expect(document.querySelector('.dp-fill-lgd')).toBeNull()
    } finally {
      document.documentElement.removeAttribute('data-fill')
    }
  })

  it('ряд лиц — последним в строке заголовка, после «Zi · Săptămâna» и квадратов стадий; щелчок по лицу запроса не шлёт', async () => {
    const col = model().canvas.columns[0]!
    const m = model({ canvas: { ...model().canvas, fill: [{ key: 'conf', label: 'confirmată' }],
      columns: Array.from({ length: 8 }, (_, i) => ({
        ...col, key: `k:x${i}`, id: `x${i}`, name: `Dr. Medic${i} Ion`, initials: `M${i}`, blocks: [] })) } })
    document.documentElement.dataset.fill = 'status'
    const f = vi.fn(async () => reply(200, m))
    vi.stubGlobal('fetch', f)
    /* jsdom ширины не знает: ряд на 838 px — четверо врачей видны, ряд прокручивается */
    const spy = vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get')
      .mockImplementation(function w(this: HTMLElement) { return this.classList.contains('gscroll') ? 838 : 0 })
    try {
      await show()
      const nav = document.querySelector('.dp-daynav')!
      const slot = nav.querySelector<HTMLElement>('.drow-slot')!
      expect(nav.lastElementChild).toBe(slot)
      expect(slot.previousElementSibling?.classList.contains('dp-fill-dots')).toBe(true)
      expect(slot.previousElementSibling?.previousElementSibling?.classList.contains('dp-seg')).toBe(true)
      await waitFor(() => expect(slot.querySelectorAll('.drow-av')).toHaveLength(8))
      const before = f.mock.calls.length
      fireEvent.click(slot.querySelectorAll('.drow-av')[6]!)
      expect(f.mock.calls.length).toBe(before)
      expect(document.querySelector('.gscroll > .gcol.lit')!.getAttribute('data-dk')).toBe('x6')
    } finally {
      spy.mockRestore()
      document.documentElement.removeAttribute('data-fill')
    }
  })

  it('ряд не прокручивается — слот в строке пуст', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await show()
    expect(document.querySelector('.dp-daynav .drow-slot')!.childElementCount).toBe(0)
  })

  it('отметка звонка — командой панели без состояния, потом опрос канала', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/desk/call/')
      ? cmdReply('', '')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    fireEvent.click(screen.getByRole('button', { name: 'Confirmat: Ion Popa' }))
    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).includes('/desk/call/7'))).toBe(true))
    const call = f.mock.calls.find((c) => String(c[0]).includes('/desk/call/'))!
    expect(String(call[0])).toBe(`/api/schedule/desk/call/7?screen=panel&date=${TODAY}`)
    expect(bodyOf(call)).toEqual({ result: 'ok' })
    await waitFor(() => expect(String(f.mock.calls[f.mock.calls.length - 1]![0])).toContain('/schedule/live'))
  })

  it('поток пациента — кнопка во вкладке шлёт ОБЫЧНУЮ команду статуса, потом опрос канала', async () => {
    /* «Întârzie» → «A venit»: та же команда, что у карточки и меню блока
       (`/appointments/{id}/status`, тело {to}), слово кнопки — из матрицы. */
    const f = vi.fn(async (url: string) => (String(url).includes('/status')
      ? cmdReply('', '')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    fireEvent.click(screen.getByRole('tab', { name: /^Întârzie/ }))
    fireEvent.click(screen.getByRole('button', { name: 'A venit: Ion Popa' }))
    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).includes('/status'))).toBe(true))
    const call = f.mock.calls.find((c) => String(c[0]).includes('/status'))!
    expect(String(call[0])).toBe(`/api/schedule/appointments/1/status?screen=panel&date=${TODAY}`)
    expect(bodyOf(call)).toEqual({ to: 'waiting', was: { date: TODAY, time: '09:00', doctor: 'd2', status: 'confirmed' } })
    await waitFor(() => expect(String(f.mock.calls[f.mock.calls.length - 1]![0])).toContain('/schedule/live'))
  })

  it('спрашивает СВОЙ адрес канала и шлёт отпечаток со второго запроса', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()

    expect((f.mock.calls[0] as unknown as [string])[0])
      .toBe(`/api/schedule/live?screen=panel&date=${TODAY}`)
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(f.mock.calls.length).toBeGreaterThan(1))
    expect((f.mock.calls[1] as unknown as [string, RequestInit])[1].headers)
      .toEqual({ 'X-DP-Hash': 'h1' })
  })

  it('живой: запись, добавленная ДРУГИМ рабочим местом, приезжает сама', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()
    expect(document.querySelectorAll('.gridbody [data-appt]').length).toBe(1)

    const second = model()
    second.canvas.columns[0]!.blocks.push({
      kind: 'appt', id: 2, time: '10:00', min: 600, dur: 60, busy: true, movable: true,
      top: 1, height: 1, col: 0, of: 1, title: '10:00 · 60′ · Consultație · Maria Rusu',
      name: 'Maria Rusu', service: 'Consultație', phone: '069000001',
      status: 'confirmed', status_label: 'confirmată', urgent: false, source: 'bot',
      comment: '', comment_cut: '', age: null,
      doctor: 'Dr. Ion', pid: 18, rec: false, call: '', callable: true, clickable: true,
      service_id: 'consult', service_edit: true,
      bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null,
    })
    second.agenda = { count: 2, today: true, items: [...model().agenda.items] }
    f.mockImplementation(async () => reply(200, second, { 'X-DP-Hash': 'h2' }))

    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() =>
      expect(document.querySelectorAll('.gridbody [data-appt]').length).toBe(2))
    expect(document.querySelector('[data-appt="2"] b')?.textContent).toContain('Maria Rusu')
    /* соседний блок не поехал: геометрия у него та же */
    expect((document.querySelector('[data-appt="1"]') as HTMLElement).style.top)
      .toBe((document.querySelector('[data-appt="2"]') as HTMLElement).style.top
        .replace('1', '0'))
  })

  it('лист бланков едет каналом: подпись со второго места снимает его на следующем опросе', async () => {
    const unsigned = model()
    const blk = unsigned.canvas.columns[0]!.blocks[0]!
    if (blk.kind === 'appt') blk.docs = [{ key: 'acord195', state: 'none', sign: true }]
    const f = vi.fn(async () => reply(200, unsigned))
    vi.stubGlobal('fetch', f)
    await show()
    const pen = () => document.querySelector('[data-appt="1"] > b > .vf-pen')
    expect(pen()?.getAttribute('href')).toBe('/admin/patient/17?tab=docs&form=acord195')
    expect(pen()?.getAttribute('title')).toBe('De semnat: Acord 195 — semnează pe ecran')

    f.mockImplementation(async () => reply(200, model(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(pen()).toBeNull())
    expect(document.querySelector('[data-appt="1"]')?.classList.contains('has-pen')).toBe(false)
  })

  it('204 «не менялось» не трогает экран вовсе', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()
    const before = document.querySelector('.dash')!.innerHTML

    f.mockImplementation(async () => reply(204, null))
    await vi.advanceTimersByTimeAsync(12_000 * 3)

    expect(document.querySelector('.dash')!.innerHTML).toBe(before)
  })

  it('под сеткой подсказки нет', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await show()
    expect(document.querySelector('.dashmain .hint')).toBeNull()
  })

  it('класс anim снимается на ПЕРВОМ ОБНОВЛЕНИИ, и снять его больше некому', async () => {
    /* иначе `.anim .ag-i` переигрывали бы вход на каждом узле канала; сцена этого не видит — анимация CSS
       мутацией DOM не является */
    document.documentElement.classList.add('anim')
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()
    /* первая отрисовка анимируется */
    expect(document.documentElement.classList.contains('anim')).toBe(true)

    const second = model()
    second.agenda = { count: 2, today: true, items: [...model().agenda.items] }
    f.mockImplementation(async () => reply(200, second, { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() =>
      expect(document.documentElement.classList.contains('anim')).toBe(false))
  })

  it('движок молчит на первой загрузке → отказ с кнопкой, а не пустой экран', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline') }))
    mount()
    await waitFor(() => expect(document.querySelector('.banner.err')).toBeTruthy())
    expect(document.querySelector('.banner.err')!.textContent).toMatch(/Reîncercăm automat/)
    expect(screen.getByRole('button', { name: /Reîncarcă/ })).toBeTruthy()
  })

  it('отказ канала повторяется САМ: движок ожил — панель встала без человека', async () => {
    /* типичный случай — движок перезапускается после тихого обновления и через несколько секунд отвечает */
    const f = vi.fn(async (): Promise<Response> => { throw new TypeError('offline') })
    vi.stubGlobal('fetch', f)
    mount()
    await waitFor(() => expect(document.querySelector('.banner.err')).toBeTruthy())
    const before = f.mock.calls.length
    f.mockImplementation(async () => reply(200, model()))
    await vi.advanceTimersByTimeAsync(5_000)
    await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
    expect(f.mock.calls.length).toBeGreaterThan(before)
    expect(document.querySelector('.banner.err')).toBeNull()
  })

  it('пока движок молчит, повтор идёт раз в пять секунд — не чаще', async () => {
    const f = vi.fn(async (): Promise<Response> => { throw new TypeError('offline') })
    vi.stubGlobal('fetch', f)
    mount()
    await waitFor(() => expect(document.querySelector('.banner.err')).toBeTruthy())
    const before = f.mock.calls.length
    await vi.advanceTimersByTimeAsync(4_000)
    expect(f.mock.calls.length).toBe(before)
    await vi.advanceTimersByTimeAsync(1_500)
    await waitFor(() => expect(f.mock.calls.length).toBe(before + 1))
    await waitFor(() => expect(document.querySelector('.banner.err')).toBeTruthy())
  })

  it('«Reîncarcă» перезагружает документ', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline') }))
    const reload = vi.fn()
    const router = createMemoryRouter(
      [screenRoute('/admin', <DashScreen reload={reload} />, loadDash)],
      { initialEntries: [`/admin?date=${TODAY}`] })
    render(<RouterProvider router={router} />)
    fireEvent.click(await screen.findByRole('button', { name: /Reîncarcă/ }))
    expect(reload).toHaveBeenCalledTimes(1)
  })

  it('непонятный ответ канала (4xx) → тоже повтор и кнопка, а не вечное молчание', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()
    f.mockImplementation(async () => new Response('{}', { status: 422 }))
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(document.querySelector('.banner.err')).toBeTruthy())
    expect(document.querySelector('.banner.err')!.textContent).toMatch(/nu se mai actualizează/)
    f.mockImplementation(async () => reply(200, model(), { 'X-DP-Hash': 'h9' }))
    await vi.advanceTimersByTimeAsync(5_000)
    await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
  })
})

describe('день — из адреса, шапка — из эха канала (полночь)', () => {
  /* день — «что сказал адрес», шапка — «что ответил сервер»: иначе ночная вкладка утром показывала бы вчера */
  const NEXT = shift(TODAY, 1)
  type Calls = { mock: { calls: unknown[] } }
  const urls = (f: Calls) => f.mock.calls.map((c) => (c as [string])[0])
  const url0 = (f: Calls) => urls(f)[0]
  /* подпись дня — в подзаголовке, ссылки — стрелки на день, «Azi», сегмент */
  const nav = () => ({
    label: document.querySelector('.dp-react-root > .sub b')?.textContent ?? null,
    links: Array.from(document.querySelectorAll('.nav a')).map((a) => a.getAttribute('href')),
  })
  const linksOf = (day: string) => [
    `/admin?date=${shift(day, -1)}`, `/admin?date=${shift(day, 1)}`, '/admin',
    `/admin?date=${day}`, `/admin/week?date=${day}`,
  ]
  /** Утро после полуночи: другой день, другая подпись, другая запись. */
  const morning = (): DashModel => {
    const m = model({ date: NEXT, day_label: 'Du 20.09.2026', day_long: 'Duminică, 20 septembrie 2026' })
    const col = m.canvas.columns[0]!
    m.canvas = { ...m.canvas, date: NEXT,
      columns: [{ ...col, blocks: [{ ...(col.blocks[0] as DashAppt), id: 5, name: 'Ana Dimineață' }] }] }
    m.agenda = { ...m.agenda, items: [{ ...m.agenda.items[0]!, id: 5, name: 'Ana Dimineață' }] }
    return m
  }

  it('адрес БЕЗ даты уходит в канал без даты: «сегодня» решает сервер', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show('/admin')
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(f.mock.calls.length).toBeGreaterThan(1))
    expect(new Set(urls(f))).toEqual(new Set(['/api/schedule/live?screen=panel']))
  })

  it('шапка — эхо канала: подпись и ссылки от дня, на который ОТВЕТИЛ сервер', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await show('/admin')
    expect(nav()).toEqual({ label: 'Sâmbătă, 19 septembrie 2026', links: linksOf(TODAY) })
  })

  it('полночь: новый день приезжает ОДНИМ ответом — шапка, ссылки и данные', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show('/admin')

    f.mockImplementation(async () => reply(200, morning(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() => expect(nav().label).toBe('Duminică, 20 septembrie 2026'))
    expect(nav().links).toEqual(linksOf(NEXT))
    expect(document.querySelector('[data-appt="5"] b')?.textContent).toContain('Ana Dimineață')
    /* и адрес опроса НЕ застыл на вчерашнем дне */
    expect(new Set(urls(f))).toEqual(new Set(['/api/schedule/live?screen=panel']))
  })

  it('полночь не подсвечивает весь новый день как «только что приехал»', async () => {
    /* Первый показ дня не подсвечивает ничего — и новый день в полночь тоже
       первый его показ. Снимок прошлого дня в сравнении подсветил бы всё. */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show('/admin')

    f.mockImplementation(async () => reply(200, morning(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() => expect(document.querySelector('[data-appt="5"]')).toBeTruthy())
    expect(document.querySelectorAll('.fresh').length).toBe(0)
    await waitFor(() => expect(
      JSON.parse(sessionStorage.getItem(`dp_seen_${NEXT}`) ?? 'null')).toEqual(['5', '5']))
  })

  it('полночь закрывает карточку прежнего дня, а не хоронит запись', async () => {
    /* В конверте нового дня вчерашней записи нет, и надгробие сказало бы
       «Programarea nu mai există» о записи, которая есть. */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show('/admin')
    fireEvent.click(document.querySelector('[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())

    f.mockImplementation(async () => reply(200, morning(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() => expect(nav().label).toBe('Duminică, 20 septembrie 2026'))
    expect(document.querySelector('dialog')).toBeNull()
  })

  it('полночь закрывает пустой час: набранное на новый день не переезжает', async () => {
    /* смена дня — как перезагрузка страницы: иначе «Salvează» записал бы на СЕГОДНЯ набранное на вчера */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show('/admin')
    fireEvent.click(document.querySelector('.gcell[data-h="10"]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    fireEvent.change(document.querySelector('dialog input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLElement,
      { target: { value: 'Ana Munteanu' } })

    f.mockImplementation(async () => reply(200, morning(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() => expect(nav().label).toBe('Duminică, 20 septembrie 2026'))
    expect(document.querySelector('dialog')).toBeNull()
  })

  it('повтор `?date=` читается как у сервера: побеждает ПОСЛЕДНИЙ', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show(`/admin?date=2026-09-01&date=${TODAY}`)
    expect(url0(f)).toBe(`/api/schedule/live?screen=panel&date=${TODAY}`)
  })

  it('кривая дата уходит серверу как есть, а ссылки строятся от его ЭХА', async () => {
    /* Сервер кривую дату молча меняет на сегодня — и экран обязан показать
       то же, что сервер, а не то, что набрано в адресе. */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show('/admin?date=zz')
    expect(url0(f)).toBe('/api/schedule/live?screen=panel&date=zz')
    expect(nav().links).toEqual(linksOf(TODAY))
  })

  it('отказ первой загрузки: шапка есть — от дня адреса и БЕЗ подписи', async () => {
    /* Листать дни надо и тогда, когда данных нет. А подпись — только
       серверная: дни недели по-румынски браузер не знает. */
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline') }))
    mount(`/admin?date=${TODAY}`)
    await waitFor(() => expect(document.querySelector('.banner.err')).toBeTruthy())
    expect(nav()).toEqual({ label: null, links: linksOf(TODAY) })
  })

  it('отказ на адресе без даты или с кривой — ссылки от сегодня клиники, экран жив', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('offline') }))
    mount('/admin?date=2026-9-4')
    await waitFor(() => expect(document.querySelector('.banner.err')).toBeTruthy())
    expect(nav()).toEqual({ label: null, links: linksOf(clinicNow('', new Date()).day) })
  })

  it('при загрузке шапки нет: она приходит вместе с данными, а не раньше', async () => {
    let answer: (r: Response) => void = () => {}
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>((ok) => { answer = ok })))
    mount('/admin')
    await waitFor(() => expect(document.querySelector('.dp-react-root')).toBeTruthy())
    expect(document.querySelector('.nav')).toBeNull()
    answer(reply(200, model()))
    await waitFor(() => expect(nav().label).toBe('Sâmbătă, 19 septembrie 2026'))
    expect(document.querySelector('.gridbody')).toBeTruthy()
  })
})

describe('диалог визита', () => {
  const openFirst = async () => {
    await show()
    fireEvent.click(document.querySelector('[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
  }

  it('«Confirmare telefonică» в карточке — отметка командой панели, окно остаётся открытым', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/desk/call/')
      ? cmdReply('', '')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openFirst()
    const row = document.querySelector('dialog .dp-card-call') as HTMLElement
    expect(row).toBeTruthy()
    expect(Array.from(row.querySelectorAll('button')).map((b) => b.textContent?.trim()))
      .toEqual(['Confirmat', 'Nu răspunde'])
    fireEvent.click(row.querySelector('button') as HTMLButtonElement)
    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).includes('/desk/call/'))).toBe(true))
    const call = f.mock.calls.find((c) => String(c[0]).includes('/desk/call/'))!
    expect(String(call[0])).toBe(`/api/schedule/desk/call/1?screen=panel&date=${TODAY}`)
    expect(bodyOf(call)).toEqual({ result: 'ok' })
    expect(document.querySelector('dialog[open]')).toBeTruthy()
  })

  it('сохранённый комментарий закрывает окно; отказ — окно и набранное остаются', async () => {
    let refuse = true
    const f = vi.fn(async (url: string) => (String(url).includes('/comment')
      ? (refuse ? cmdReply('', 'Comentariul nu s-a salvat', 422) : cmdReply('ok_comment', 'Comentariu salvat'))
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openFirst()
    const area = () => document.querySelector('dialog textarea') as HTMLTextAreaElement
    fireEvent.change(area(), { target: { value: 'de sunat înainte' } })
    fireEvent.submit(document.querySelector('dialog .dp-card-cmt') as HTMLFormElement)
    await waitFor(() => expect(document.body.textContent).toContain('Comentariul nu s-a salvat'))
    expect(document.querySelector('dialog[open]')).toBeTruthy()
    expect(area().value).toBe('de sunat înainte')

    refuse = false
    fireEvent.submit(document.querySelector('dialog .dp-card-cmt') as HTMLFormElement)
    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    expect(document.body.textContent).toContain('Comentariu salvat')
  })

  it('где сервер сказал «нельзя» (callable false) — ни строки в карточке, ни пунктов в меню', async () => {
    const m = model()
    const b = m.canvas.columns[0]!.blocks[0]!
    if (b.kind === 'appt') b.callable = false
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, m)))
    await show()
    fireEvent.click(document.querySelector('[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    expect(document.querySelector('dialog .dp-card-call')).toBeNull()
    fireEvent.click(document.querySelector('dialog [aria-label]') as HTMLElement)
    fireEvent.contextMenu(document.querySelector('.gappt[data-appt="1"]') as HTMLElement, { clientX: 120, clientY: 140 })
    expect(document.querySelector('.dp-cmenu .dp-cmenu-call')).toBeNull()
  })

  it('карточка открывается и по блоку канвы, и по строке повестки', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await openFirst()
    expect(document.querySelector('dialog .dlg-head span')?.textContent)
      .toContain('Ion Popa')

    fireEvent.click(document.querySelector('dialog [aria-label]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())

    fireEvent.click(document.querySelector('.ag-i') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
  })

  it('ссылки показываются по pid/rec, а НЕ по clickable', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await openFirst()
    const links = Array.from(document.querySelectorAll('dialog .dp-card-link'))
      .map((a) => a.getAttribute('href'))
    expect(links).toEqual(['/admin/patient/17', `/admin/visit/1?back=${encodeURIComponent(`/admin?date=${TODAY}`)}`])
  })

  it('у записи БЕЗ пациента ссылок нет вовсе', async () => {
    /* на демо у всех записей есть пациент, а у клиники бывает строка без него: ссылка вела бы на
       `/admin/patient/null` */
    const m = model()
    const blk = m.canvas.columns[0]!.blocks[0]!
    if (blk.kind === 'appt') { blk.pid = null; blk.rec = false }
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, m)))
    await openFirst()
    expect(document.querySelectorAll('dialog .dp-card-link').length).toBe(0)
    /* но сама карточка открыта и комментарий править можно */
    expect(document.querySelector('dialog textarea')).toBeTruthy()
  })

  it('грязный черновик переживает конверт, а КАНВА под ним обновляется', async () => {
    /* черновик держит себя, а не экран: замороженная окном страница не узнавала бы о бронях */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await openFirst()
    const area = document.querySelector('dialog textarea') as HTMLTextAreaElement
    fireEvent.change(area, { target: { value: 'de sunat inainte' } })

    const second = model()
    const b2 = second.canvas.columns[0]!.blocks[0]!
    if (b2.kind === 'appt') b2.comment = 'правка со второго места'
    second.canvas.columns[0]!.blocks.push({
      kind: 'appt', id: 2, time: '10:00', min: 600, dur: 60, busy: true, movable: true,
      top: 1, height: 1, col: 0, of: 1, title: '10:00', name: 'Maria Rusu',
      service: 'Consultație', phone: '069000001', status: 'confirmed',
      status_label: 'confirmată', urgent: false, source: 'bot', comment: '',
      comment_cut: '', age: null, doctor: 'Dr. Ion', pid: 18, rec: false,
      call: '', callable: true, clickable: true, bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null,
      service_id: 'consult', service_edit: true,
    })
    f.mockImplementation(async () => reply(200, second, { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() =>
      expect(document.querySelectorAll('.gridbody [data-appt]').length).toBe(2))
    expect((document.querySelector('dialog textarea') as HTMLTextAreaElement).value)
      .toBe('de sunat inainte')
  })

  it('чистый черновик ПЕРЕСЕВАЕТСЯ приехавшим значением', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await openFirst()

    const second = model()
    const b2 = second.canvas.columns[0]!.blocks[0]!
    if (b2.kind === 'appt') b2.comment = 'правка со второго места'
    f.mockImplementation(async () => reply(200, second, { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() =>
      expect((document.querySelector('dialog textarea') as HTMLTextAreaElement).value)
        .toBe('правка со второго места'))
  })

  it('запись исчезла — НАДГРОБИЕ: словом, и все кнопки исхода убраны', async () => {
    /* Молча размонтировать нельзя: человек решит, что промахнулся мимо
       кнопки. Врать «она есть» тоже нельзя. */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await openFirst()
    expect(document.querySelectorAll('dialog .dp-card-next, dialog .dp-card-step').length)
      .toBeGreaterThan(0)

    const empty = model()
    empty.canvas.columns[0]!.blocks = []
    f.mockImplementation(async () => reply(200, empty, { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() =>
      expect(document.querySelector('dialog .banner.err')?.textContent)
        .toBe('Programarea nu mai există.'))
    expect(document.querySelectorAll('dialog .dp-card-next, dialog .dp-card-step').length).toBe(0)
    /* и то, что человек ОТКРЫВАЛ, на экране осталось */
    expect(document.querySelector('dialog .dlg-head span')?.textContent)
      .toContain('Ion Popa')
  })

  it('команда не приносит состояния: экран берёт его у КАНАЛА', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/comment')
      /* ответ действия БЕЗ `data` — так отвечает `screen=panel` */
      ? new Response(JSON.stringify({ ok: true, code: 'ok_comment', text: 'Salvat', tone: 'ok' }),
        { status: 200, headers: { 'content-type': 'application/json' } })
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openFirst()
    const before = f.mock.calls.length

    fireEvent.change(document.querySelector('dialog textarea') as HTMLTextAreaElement,
      { target: { value: 'nou' } })
    fireEvent.submit(document.querySelector('dialog form') as HTMLFormElement)

    await waitFor(() => expect(f.mock.calls.length).toBeGreaterThan(before + 1))
    const urls = f.mock.calls.map((c) => String(c[0]))
    /* команда ушла с пометкой поверхности... */
    expect(urls.some((u) => u.includes('/comment?screen=panel'))).toBe(true)
    /* ...и сразу за ней экран спросил КАНАЛ — второй двери к состоянию нет */
    expect(urls[urls.length - 1]).toContain('/schedule/live')
  })
})

/* в блоке канвы — только ключ и `service_edit`: список услуг окно спрашивает само, в каждом конверте он не едет */
describe('смена процедуры в окне визита', () => {
  const OPTS = { service_id: 'consult', options: [{ id: 'consult', label: 'Consultație' },
    { id: 'pain', label: 'Durere acută' }] }
  const pick = () => document.querySelector('dialog select[aria-label="Procedura"]') as
    HTMLSelectElement | null
  const isPost = (init: unknown) => (init as RequestInit | undefined)?.method === 'POST'
  const pen = () => document.querySelector('dialog button[aria-label="Schimbă procedura"]') as
    HTMLButtonElement | null
  /* список окно спрашивает при открытии, а на экран его выводит карандаш */
  const open1 = async () => {
    await show()
    fireEvent.click(document.querySelector('[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(pen()).toBeTruthy())
    fireEvent.click(pen() as HTMLButtonElement)
    await waitFor(() => expect(pick()).toBeTruthy())
  }
  const fetchWith = (cmd: () => Response) => vi.fn(async (url: string, init?: unknown) => {
    if (!String(url).includes('/service')) return reply(200, model())
    return isPost(init) ? cmd() : reply(200, OPTS)
  })

  it('список — ответ GET окна, а не поле блока конверта', async () => {
    const f = fetchWith(() => cmdReply('ok_svc', ''))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await open1()
    expect(Array.from(pick()?.options ?? []).map((o) => o.value)).toEqual(['consult', 'pain'])
    expect(f.mock.calls.some((c) => String(c[0]).endsWith('/api/schedule/appointments/1/service')
      && !isPost(c[1]))).toBe(true)
  })

  it('команда не приносит состояния: окно закрывается, экран спрашивает КАНАЛ', async () => {
    const f = fetchWith(() => cmdReply('ok_svc', 'Procedura a fost schimbată'))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await open1()
    const before = f.mock.calls.length
    fireEvent.change(pick() as HTMLSelectElement, { target: { value: 'pain' } })
    fireEvent.submit(document.querySelector('dialog form.dp-card-svc') as HTMLFormElement)
    await waitFor(() => expect(f.mock.calls.length).toBeGreaterThan(before + 1))
    const urls = f.mock.calls.map((c) => String(c[0]))
    const cmd = f.mock.calls.findIndex((c) => isPost(c[1]) && String(c[0]).includes('/service'))
    expect(urls[cmd]).toContain('/api/schedule/appointments/1/service?screen=panel')
    expect(bodyOf(f.mock.calls[cmd])).toEqual({ service_id: 'pain' })
    expect(urls[urls.length - 1]).toContain('/schedule/live')
    await waitFor(() => expect(document.querySelector('dialog')).toBeNull())
  })

  it('на 409 окно открыто, слово отказа — в окне, канал всё равно спрошен', async () => {
    const f = fetchWith(() => cmdReply('conflict', 'Intervalul este deja ocupat la acest medic', 409))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await open1()
    const before = f.mock.calls.length
    fireEvent.change(pick() as HTMLSelectElement, { target: { value: 'pain' } })
    fireEvent.submit(document.querySelector('dialog form.dp-card-svc') as HTMLFormElement)
    await waitFor(() => expect(document.querySelector('dialog form.dp-card-svc .banner.err')
      ?.textContent).toBe('Intervalul este deja ocupat la acest medic'))
    await waitFor(() => expect(f.mock.calls.length).toBeGreaterThan(before + 1))
    expect(String(f.mock.calls[f.mock.calls.length - 1]?.[0])).toContain('/schedule/live')
    expect(document.querySelector('dialog[open]')).toBeTruthy()
    expect(document.querySelector('.toastbox')).toBeNull()
  })
})

describe('диалог пустого часа', () => {
  const fill = (name: string, phone: string) => {
    fireEvent.change(document.querySelector('dialog input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLElement,
      { target: { value: name } })
    fireEvent.change(document.querySelector('dialog input[placeholder="Telefon"]') as HTMLElement,
      { target: { value: phone } })
  }

  const openSlot = async (h = 10) => {
    await show()
    fireEvent.click(document.querySelector(`.gcell[data-h="${h}"]`) as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
  }

  it('открывается на СВОЕЙ ячейке: врач колонки и её час', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await openSlot()
    expect(document.querySelector('dialog .dlg-head span')?.textContent)
      .toBe('Dr. Ion — 10:00')
    expect(document.querySelectorAll('.dp-minpick .mp')[0]?.className).toContain('on')
    /* услуги и потолок «даты рождения» — ИЗ КОНВЕРТА, второго запроса нет */
    expect(Array.from(document.querySelectorAll('dialog select option'))
      .map((o) => o.textContent)).toEqual(['Consultație'])
    expect(document.querySelector('dialog input[type="date"]')?.getAttribute('max'))
      .toBe(TODAY)
  })

  it('получас меняет ТОЛЬКО время записи: концы блокировки остаются часовыми', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await openSlot()
    const ends = () => {
      fireEvent.click(document.querySelectorAll('.tabbtn')[1] as HTMLElement)
      const sel = document.querySelector('dialog select') as HTMLSelectElement
      return Array.from(sel.options).map((o) => o.value)
    }
    /* концы приезжают конвертом (`note_ends`) и режутся началом часа: у `10:00` это 11 и 12 */
    expect(ends()).toEqual(['11', '12'])

    fireEvent.click(document.querySelectorAll('.tabbtn')[0] as HTMLElement)
    fireEvent.click(document.querySelectorAll('.dp-minpick .mp')[6] as HTMLElement)
    expect(document.querySelector('dialog .dlg-head span')?.textContent)
      .toBe('Dr. Ion — 10:30')
    expect(ends()).toEqual(['11', '12'])
  })

  it('набранное переживает конверт, а КАНВА под ним обновляется', async () => {
    /* То же, что у карточки, и по той же причине: открытый диалог не имеет
       права замораживать живой экран. Здесь это даётся построением — поля
       заводятся при монтировании, пересевать их нечему. */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await openSlot()
    const name = document.querySelector('dialog input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement
    fireEvent.change(name, { target: { value: 'Ana Munteanu' } })

    const second = model()
    second.canvas.columns[0]!.blocks.push({
      kind: 'appt', id: 2, time: '10:00', min: 600, dur: 60, busy: true, movable: true,
      top: 1, height: 1, col: 0, of: 1, title: '10:00', name: 'Maria Rusu',
      service: 'Consultație', phone: '069000001', status: 'confirmed',
      status_label: 'confirmată', urgent: false, source: 'bot', comment: '',
      comment_cut: '', age: null, doctor: 'Dr. Ion', pid: 18, rec: false,
      call: '', callable: true, clickable: true, bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null,
      service_id: 'consult', service_edit: true,
    })
    f.mockImplementation(async () => reply(200, second, { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() =>
      expect(document.querySelectorAll('.gridbody [data-appt]').length).toBe(2))
    expect((document.querySelector('dialog input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement)
      .value).toBe('Ana Munteanu')
  })

  it('команда уходит с пометкой поверхности, а состояние берётся у КАНАЛА', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/schedule/appointments')
      ? cmdReply('ok', 'Programare adăugată')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openSlot()
    fill('Ana Munteanu', '069111222')
    fireEvent.submit(document.querySelector('dialog .dlg-form') as HTMLFormElement)

    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    const urls = f.mock.calls.map((c) => String(c[0]))
    expect(urls.some((u) => u.includes(`/schedule/appointments?screen=panel&date=${TODAY}`)))
      .toBe(true)
    /* ...и сразу за командой экран спросил КАНАЛ: второй двери к состоянию нет */
    expect(urls[urls.length - 1]).toContain('/schedule/live')
  })

  it('`nophone` — намерение ИЗ ФОРМЫ, а не «телефон пустой»', async () => {
    /* Пустой номер БЕЗ галочки остаётся отказом `bad_phone` — это правило
       сервера. Если бы клиент выводил намерение из пустоты поля, тот же ввод
       давал бы разный результат в зависимости от того, что в поле осталось. */
    const f = vi.fn(async (url: string) => (String(url).includes('/schedule/appointments')
      ? cmdReply('ok', 'Programare adăugată')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openSlot()
    fill('Ana Munteanu', '069111222')
    fireEvent.click(document.querySelector('dialog .nophone input') as HTMLElement)
    fireEvent.submit(document.querySelector('dialog .dlg-form') as HTMLFormElement)

    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    const body = bodyOf(f.mock.calls.find(
      (c) => String(c[0]).includes('/schedule/appointments')))
    expect([body.nophone, body.phone, body.time]).toEqual([true, '', '10:00'])
  })

  /* галочка «SMS reminder» видна по `slotform.sms` конверта; номер справляется телом запроса, снятая — `sms: false` */
  it('«SMS reminder»: нет `slotform.sms` — галочки нет', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await openSlot()
    expect(document.querySelectorAll('dialog label.nophone').length).toBe(2)
  })

  it('«SMS reminder»: по `slotform.sms`, стоит у нового номера, снятая уходит `sms: false`', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/schedule/appointments')
      ? cmdReply('ok', 'Programare adăugată')
      : String(url).includes('/schedule/sms-of') ? reply(200, { sms: true })
        : reply(200, model({ slotform: { ...model().slotform, sms: true } }))))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openSlot()
    const box = () => Array.from(document.querySelectorAll('dialog label.nophone'))
      .find((l) => l.textContent?.includes('SMS reminder'))?.querySelector('input') as HTMLInputElement
    expect(box().checked).toBe(true)
    fill('Ana Munteanu', '069111222')
    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).includes('/schedule/sms-of')))
      .toBe(true))
    expect(bodyOf(f.mock.calls.find((c) => String(c[0]).includes('/schedule/sms-of'))))
      .toEqual({ phone: '069111222' })
    fireEvent.click(box())
    fireEvent.submit(document.querySelector('dialog .dlg-form') as HTMLFormElement)

    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    const body = bodyOf(f.mock.calls.find(
      (c) => String(c[0]).includes('/schedule/appointments')))
    expect(body.sms).toBe(false)
  })

  it('на 409 диалог НЕ закрывается, набранное на месте, и канал всё равно спрошен', async () => {
    /* 409 значит «каноническое состояние уже изменилось под тобой», а отказ
       приходит БЕЗ данных: не спроси экран канал — человек прочтёт «интервал
       занят» и будет смотреть на пустую ячейку. */
    const f = vi.fn(async (url: string) => (String(url).includes('/schedule/appointments')
      ? cmdReply('conflict', 'Intervalul este deja ocupat la acest medic', 409)
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openSlot()
    fill('Ana Munteanu', '069111222')
    const before = f.mock.calls.length
    fireEvent.submit(document.querySelector('dialog .dlg-form') as HTMLFormElement)

    await waitFor(() => expect(f.mock.calls.length).toBeGreaterThan(before + 1))
    expect(document.querySelector('dialog[open]')).toBeTruthy()
    expect((document.querySelector('dialog input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement)
      .value).toBe('Ana Munteanu')
    /* слово отказа — в окне: плашка экрана под модальным окном не видна (top layer) */
    expect(document.querySelector('.toastbox')).toBeNull()
    expect(document.querySelector('dialog .banner.err')?.textContent)
      .toContain('Intervalul este deja ocupat')
    expect(String(f.mock.calls[f.mock.calls.length - 1]![0])).toContain('/schedule/live')
  })

  it('кнопка ЗАПЕРТА, пока команда в полёте: второй клик — второй ответ', async () => {
    let release: () => void = () => {}
    const held = new Promise<void>((r) => { release = r })
    const f = vi.fn(async (url: string) => {
      if (String(url).includes('/schedule/appointments')) {
        await held
        return cmdReply('ok', 'Programare adăugată')
      }
      return reply(200, model())
    })
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openSlot()
    fill('Ana Munteanu', '069111222')
    const btn = document.querySelector('dialog .dlg-form > button') as HTMLButtonElement
    expect(btn.disabled).toBe(false)
    fireEvent.submit(document.querySelector('dialog .dlg-form') as HTMLFormElement)

    await waitFor(() => expect(
      (document.querySelector('dialog .dlg-form > button') as HTMLButtonElement).disabled)
      .toBe(true))
    release()
    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
  })

  it('заметка из вкладки уходит ГОЛЫМ часом и своим концом', async () => {
    /* Получас двигает только время записи: сервер берёт час как
       `int(ntime.split(":")[0])` и молча округлил бы получас вниз. */
    const f = vi.fn(async (url: string) => (String(url).includes('/schedule/notes')
      ? cmdReply('ok_note', 'Notiță adăugată — ora este blocată')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openSlot()
    fireEvent.click(document.querySelectorAll('.dp-minpick .mp')[6] as HTMLElement)
    fireEvent.click(document.querySelectorAll('.tabbtn')[1] as HTMLElement)
    fireEvent.change(document.querySelector('dialog .dlg-form input') as HTMLElement,
      { target: { value: 'Pauză de masă' } })
    fireEvent.submit(document.querySelector('dialog .dlg-form') as HTMLFormElement)

    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    const call = f.mock.calls.find((c) => String(c[0]).includes('/schedule/notes'))!
    expect(String(call[0])).toContain('screen=panel')
    expect(bodyOf(call))
      .toEqual({ date: TODAY, time: '10:00', doctor: 'd2', text: 'Pauză de masă', until: 11 })
  })
})

describe('диалог заметки стойки', () => {
  /* текст длиной 120, как в базе, а блок покажет 40: при совпадении обрезка и полного проверка ничего не стоит */
  const TEXT = `Pauză de masă și ședință cu tot personalul ${'9'.repeat(78)}`
  const NOTE = {
    kind: 'note' as const, id: 7, time: '10:00', min: 600, dur: 60, busy: true,
    movable: true, top: 1, height: 1, col: 0, of: 1, status: 'confirmed',
    title: TEXT.slice(0, 80), text: TEXT, label: TEXT.slice(0, 40),
  }
  const withNote = () => {
    const m = model()
    m.canvas.columns[0]!.blocks.push({ ...NOTE })
    return m
  }
  const openNote = async () => {
    await show()
    fireEvent.click(document.querySelector('[data-appt="7"]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
  }

  it('показывает ПОЛНЫЙ текст — тот, что на панели не виден больше нигде', async () => {
    /* в блоке 40 знаков, в подсказке 80, в базе 120 */
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, withNote())))
    await openNote()
    expect(document.querySelector('dialog .dp-note-text')?.textContent).toBe(TEXT)
    expect(document.querySelector('[data-appt="7"] b')?.textContent)
      .toContain(TEXT.slice(0, 40))
    expect(document.querySelector('[data-appt="7"] b')?.textContent)
      .not.toContain(TEXT.slice(0, 41))
  })

  it('правая кнопка по блоку: меню с исходами СЕРВЕРА и ссылкой на фишу; выбор шлёт статус', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/status')
      ? cmdReply('ok_wait', 'Pacientul a venit')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    const block = document.querySelector('.gappt[data-appt="1"]') as HTMLElement
    fireEvent.contextMenu(block, { clientX: 120, clientY: 140 })
    const menu = document.querySelector('.dp-cmenu') as HTMLElement
    expect(menu).toBeTruthy()
    /* диалога по правой кнопке НЕТ — это меню, а не карточка */
    expect(document.querySelector('dialog[open]')).toBeNull()
    /* исходы сервера, потом звонок (запись programată сегодня — `callable`) */
    expect(Array.from(menu.querySelectorAll('button')).map((b) => b.textContent?.trim()))
      .toEqual(['A venit', 'Confirmat', 'Nu răspunde', 'Mută în altă zi', 'Copiază în altă zi'])
    /* две ссылки под чертой: одонтограмма и фиша */
    expect(Array.from(menu.querySelectorAll('a')).map((x) => x.getAttribute('href')))
      .toEqual(['/admin/patient/17/odontograma', '/admin/patient/17'])
    fireEvent.click(menu.querySelector('button') as HTMLButtonElement)
    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).includes('/status'))).toBe(true))
    const call = f.mock.calls.find((c) => String(c[0]).includes('/status'))!
    expect(String(call[0])).toBe(`/api/schedule/appointments/1/status?screen=panel&date=${TODAY}`)
    expect(bodyOf(call)).toEqual({ to: 'waiting', was: { date: TODAY, time: '09:00', doctor: 'd2', status: 'confirmed' } })
    await waitFor(() => expect(document.querySelector('.dp-cmenu')).toBeNull())
  })

  it('«Anulează» в меню правой кнопки сначала СПРАШИВАЕТ (вопрос — с сервера); отказ — без запроса', async () => {
    /* текст вопроса едет в матрице `actions` (core/visits._ASK_CANCEL) */
    const Q = 'Anulați programarea? Ea dispare din grila zilei; o puteți redeschide din «Lista zilei».'
    const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    const withCancel = model({ actions: { confirmed: [
      { to: 'waiting', cls: 'b-waiting', label: 'A venit', confirm: '' },
      { to: 'cancelled', cls: 'b-cancel', label: 'Anulează', confirm: Q },
    ] } })
    const f = vi.fn(async (url: string) => (String(url).includes('/status')
      ? cmdReply('', '')
      : reply(200, withCancel)))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    const open = () => fireEvent.contextMenu(document.querySelector('.gappt[data-appt="1"]') as HTMLElement,
      { clientX: 120, clientY: 140 })
    const cancelBtn = () => Array.from(document.querySelectorAll('.dp-cmenu button'))
      .find((b) => b.textContent?.trim() === 'Anulează') as HTMLButtonElement
    open()
    fireEvent.click(cancelBtn())
    await waitFor(() => expect(ask).toHaveBeenCalledWith(Q))
    expect(f.mock.calls.some((c) => String(c[0]).includes('/status'))).toBe(false)
    if (!document.querySelector('.dp-cmenu')) open()
    fireEvent.click(cancelBtn())
    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).includes('/status'))).toBe(true))
    expect(ask).toHaveBeenCalledTimes(2)
    expect(bodyOf(f.mock.calls.find((c) => String(c[0]).includes('/status'))!)).toEqual({ to: 'cancelled', was: { date: TODAY, time: '09:00', doctor: 'd2', status: 'confirmed' } })
    ask.mockRestore()
  })

  it('«Anulează» с выбором «кто отменил»: ответы — кнопками сервера, выбранный уходит телом; «Renunță» — без запроса', async () => {
    const Q = 'Anulați programarea? Ea dispare din grila zilei; o puteți redeschide din «Lista zilei».'
    const by = [{ key: 'pacient', label: 'A anulat pacientul' }, { key: 'clinica', label: 'A anulat clinica' }]
    const withCancel = model({ actions: { confirmed: [
      { to: 'waiting', cls: 'b-waiting', label: 'A venit', confirm: '' },
      { to: 'cancelled', cls: 'b-cancel', label: 'Anulează', confirm: Q, by },
    ] } })
    const f = vi.fn(async (url: string) => (String(url).includes('/status')
      ? cmdReply('', '')
      : reply(200, withCancel)))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    render(<ConfirmHost />)
    await show()
    const open = () => fireEvent.contextMenu(document.querySelector('.gappt[data-appt="1"]') as HTMLElement,
      { clientX: 120, clientY: 140 })
    const cancelBtn = () => Array.from(document.querySelectorAll('.dp-cmenu button'))
      .find((b) => b.textContent?.trim() === 'Anulează') as HTMLButtonElement
    const ask = () => document.querySelector('dialog.dp-ask') as HTMLDialogElement
    open()
    fireEvent.click(cancelBtn())
    await waitFor(() => expect(ask().open).toBe(true))
    expect(ask().textContent).toContain(Q)
    expect(Array.from(ask().querySelectorAll('.dp-ask-btns button')).map((b) => b.textContent))
      .toEqual(['Renunță', 'A anulat pacientul', 'A anulat clinica'])
    fireEvent.click(screen.getByRole('button', { name: 'Renunță' }))
    await waitFor(() => expect(ask().open).toBe(false))
    expect(f.mock.calls.some((c) => String(c[0]).includes('/status'))).toBe(false)
    if (!document.querySelector('.dp-cmenu')) open()
    fireEvent.click(cancelBtn())
    await waitFor(() => expect(ask().open).toBe(true))
    fireEvent.click(screen.getByRole('button', { name: 'A anulat pacientul' }))
    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).includes('/status'))).toBe(true))
    expect(bodyOf(f.mock.calls.find((c) => String(c[0]).includes('/status'))!)).toEqual({ to: 'cancelled', by: 'pacient', was: { date: TODAY, time: '09:00', doctor: 'd2', status: 'confirmed' } })
  })

  it('правая кнопка по строке повестки — то же меню; Esc закрывает без запроса', async () => {
    const f = vi.fn(async (url: string) => reply(200, model(), { 'X-DP-From': String(url).length ? 'x' : 'y' }))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    fireEvent.contextMenu(document.querySelector('.ag-i[data-appt="1"]') as HTMLElement, { clientX: 900, clientY: 300 })
    expect(document.querySelector('.dp-cmenu .dp-cmenu-h')?.textContent).toBe('09:00 — Ion Popa')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(document.querySelector('.dp-cmenu')).toBeNull()
    expect(f.mock.calls.some((c) => String(c[0]).includes('/status'))).toBe(false)
  })

  it('у заметки РОВНО ОДНА кнопка, и слово у неё серверное', async () => {
    /* Матрица заметки знает два состояния из шести: прихода и исхода у неё
       нет, есть «убрать» и «вернуть». Своего списка в браузере нет. */
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, withNote())))
    await openNote()
    const buttons = Array.from(document.querySelectorAll('dialog .dlg-status button'))
    expect(buttons.map((b) => b.textContent)).toEqual(['Șterge'])
  })

  it('текст заметки НЕ правится: поля ввода в диалоге нет вовсе', async () => {
    /* Маршрута для правки не существует — текст пишется один раз при вставке,
       и ни один UPDATE appointments не трогает колонку service. Поле ввода
       было бы обещанием, которого сервер не выполнит. */
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, withNote())))
    await openNote()
    expect(document.querySelectorAll('dialog textarea').length).toBe(0)
    expect(document.querySelectorAll('dialog input').length).toBe(0)
    /* и это НЕ карточка визита: ни фиши, ни дневника у заметки не бывает */
    expect(document.querySelectorAll('dialog .dp-card-link').length).toBe(0)
  })

  it('убрали со второго рабочего места — НАДГРОБИЕ, и кнопок больше нет', async () => {
    const f = vi.fn(async () => reply(200, withNote()))
    vi.stubGlobal('fetch', f)
    await openNote()
    expect(document.querySelectorAll('dialog .dlg-status button').length).toBe(1)

    f.mockImplementation(async () => reply(200, model(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() =>
      expect(document.querySelector('dialog .banner.err')?.textContent)
        .toBe('Notița nu mai există.'))
    expect(document.querySelectorAll('dialog .dlg-status button').length).toBe(0)
    /* и то, что человек ОТКРЫВАЛ, на экране осталось */
    expect(document.querySelector('dialog .dp-note-text')?.textContent).toBe(TEXT)
  })

  it('«Șterge» шлёт `to` СЕРВЕРА тем же маршрутом статуса — и без вопроса', async () => {
    /* не удаление — заметка уходит в `cancelled`; вопрос серверный: «Șterge» не спрашивает, спрашивает
       «Restabilește» — полярность обратная ожидаемой, и чинить её на клиенте нельзя */
    const ask = vi.spyOn(window, 'confirm')
    const f = vi.fn(async (url: string) => (String(url).includes('/status')
      /* у снятия блокировки кода сообщения нет: пустая строка — успех без плашки */
      ? cmdReply('', '')
      : reply(200, withNote())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await openNote()
    fireEvent.submit(document.querySelector('dialog .dlg-status form') as HTMLFormElement)

    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    const call = f.mock.calls.find((c) => String(c[0]).includes('/status'))!
    expect(String(call[0]))
      .toBe(`/api/schedule/appointments/7/status?screen=panel&date=${TODAY}`)
    expect(bodyOf(call)).toEqual({ to: 'cancelled', was: { date: TODAY, time: '10:00', doctor: 'd2', status: 'confirmed' } })
    expect(ask).not.toHaveBeenCalled()
    expect(String(f.mock.calls[f.mock.calls.length - 1]![0])).toContain('/schedule/live')
    ask.mockRestore()
  })
})

describe('перенос перетаскиванием', () => {
  /** Не `fireEvent.drop(el, {clientY})`: в jsdom нет `DragEvent`, и `clientY` пришёл бы нулём. */
  const dragTo = (el: Element, type: 'dragover' | 'drop', clientY: number) =>
    fireEvent(el, new MouseEvent(type, { bubbles: true, cancelable: true, clientY }))

  /* jsdom геометрию не считает: ряды по 40 пикселей со сотого, 9-й 100–140,
     10-й 140–180. */
  const stubRects = () => {
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(
      function rect(this: Element) {
        const h = (this as HTMLElement).dataset?.h
        const i = h === undefined ? -1 : [9, 10].indexOf(Number(h))
        const top = i < 0 ? 0 : 100 + i * 40
        return { top, height: i < 0 ? 0 : 40, bottom: top + 40, left: 0, right: 0,
          width: 0, x: 0, y: top, toJSON: () => ({}) } as DOMRect
      })
  }

  const withTwo = () => {
    const m = model()
    m.canvas.columns[0]!.blocks.push({
      kind: 'appt', id: 2, time: '10:00', min: 600, dur: 60, busy: true, movable: true,
      top: 1, height: 1, col: 0, of: 1, title: '10:00', name: 'Maria Rusu',
      service: 'Consultație', phone: '069000001', status: 'confirmed',
      status_label: 'confirmată', urgent: false, source: 'manual', comment: '',
      comment_cut: '', age: null, doctor: 'Dr. Ion', pid: 18, rec: false,
      call: '', callable: true, clickable: true, bg: 'var(--green-soft)', bar: 'var(--green)', wait_since: null,
      service_id: 'consult', service_edit: true,
    })
    return m
  }

  /** Взять блок 1 и бросить в колонку на координату `y`. */
  const dropAt = async (y: number) => {
    stubRects()
    fireEvent.dragStart(document.querySelector('[data-appt="1"]') as HTMLElement)
    dragTo(document.querySelector('.gridbody .gcol') as HTMLElement, 'drop', y)
  }

  it('перенос уходит командой, а состояние приезжает КАНАЛОМ', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/move')
      ? cmdReply('ok_move', 'Programare mutată')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    await dropAt(165)                       // низ ряда 10:00 → 10:30

    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    expect(document.querySelector('dialog .mv-rows')?.textContent)
      .toContain('Dr. Ion · 10:30')
    fireEvent.click(document.querySelectorAll('dialog .mv-act button')[1] as HTMLElement)

    await waitFor(() => expect(
      f.mock.calls.some((c) => String(c[0]).includes('/move'))).toBe(true))
    const call = f.mock.calls.find((c) => String(c[0]).includes('/move'))!
    expect(String(call[0]))
      .toBe(`/api/schedule/appointments/1/move?screen=panel&date=${TODAY}`)
    expect(bodyOf(call)).toEqual({ date: TODAY, time: '10:30', doctor: 'd2', was: { date: TODAY, time: '09:00', doctor: 'd2' } })
    expect(String(f.mock.calls[f.mock.calls.length - 1]![0])).toContain('/schedule/live')
  })

  it('час меняют в окне: бросок дал 10:30, выбрали час 09 и :05 — уходит 09:05', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/move')
      ? cmdReply('ok_move', 'Programare mutată')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    await dropAt(165)

    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    const hour = document.querySelector('dialog .dp-hourpick select') as HTMLSelectElement
    expect(hour.value).toBe('10:00')
    expect(Array.from(hour.options).map((o) => o.value)).toContain('09:00')
    const yes = () => document.querySelectorAll('dialog .mv-act button')[1] as HTMLButtonElement
    const mins = () => Array.from(document.querySelectorAll('dialog .dp-minpick .mp')) as HTMLButtonElement[]
    fireEvent.change(hour, { target: { value: '09:00' } })
    expect(document.querySelector('dialog .mv-rows')?.textContent).toContain('Dr. Ion · 09:30')
    /* занятость пересчитана под новый час: сам визит себе не помеха */
    expect(mins().some((b) => b.disabled)).toBe(false)
    /* своё же место (09:00) — подтвердить нельзя */
    fireEvent.click(mins()[0] as HTMLElement)
    expect(yes().disabled).toBe(true)
    fireEvent.click(mins()[1] as HTMLElement)
    expect(yes().disabled).toBe(false)
    fireEvent.click(yes())

    await waitFor(() => expect(
      f.mock.calls.some((c) => String(c[0]).includes('/move'))).toBe(true))
    expect(bodyOf(f.mock.calls.find((c) => String(c[0]).includes('/move'))!))
      .toEqual({ date: TODAY, time: '09:05', doctor: 'd2', was: { date: TODAY, time: '09:00', doctor: 'd2' } })
  })

  it('минуту доводят в окне: бросок дал 10:30, выбрали :05 — уходит 10:05', async () => {
    const f = vi.fn(async (url: string) => (String(url).includes('/move')
      ? cmdReply('ok_move', 'Programare mutată')
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    await dropAt(165)

    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    const mins = Array.from(document.querySelectorAll('dialog .dp-minpick .mp')) as HTMLButtonElement[]
    expect(mins).toHaveLength(12)
    expect(mins.filter((b) => b.className.includes(' on')).map((b) => b.textContent)).toEqual([':30'])
    fireEvent.click(mins[1] as HTMLElement)
    expect(document.querySelector('dialog .mv-rows')?.textContent).toContain('Dr. Ion · 10:05')
    fireEvent.click(document.querySelectorAll('dialog .mv-act button')[1] as HTMLElement)

    await waitFor(() => expect(
      f.mock.calls.some((c) => String(c[0]).includes('/move'))).toBe(true))
    expect(bodyOf(f.mock.calls.find((c) => String(c[0]).includes('/move'))!))
      .toEqual({ date: TODAY, time: '10:05', doctor: 'd2', was: { date: TODAY, time: '09:00', doctor: 'd2' } })
  })

  it('бросок на СВОЁ ЖЕ место — не перенос: ни диалога, ни запроса', async () => {
    /* Сервер такой запрос ПРИНИМАЕТ и пишет строку в летопись пациента, а
       летопись не переписывают. Правило браузерное, и обойтись без него
       нельзя. */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()
    await dropAt(105)                       // верх ряда 09:00 — откуда и взяли

    expect(document.querySelector('dialog')).toBeNull()
    expect(f.mock.calls.some(
      (c) => String((c as unknown as [string])[0]).includes('/move'))).toBe(false)
  })

  it('занятый час — подсказка в диалоге, и подтвердить нельзя', async () => {
    /* это подсказка, правду говорит сервер; но кнопка заперта — иначе регистратура слала бы заведомый отказ */
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, withTwo())))
    await show()
    await dropAt(145)                       // верх ряда 10:00, где стоит визит 2

    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    expect(document.querySelector('dialog .banner.err')?.textContent)
      .toContain('10:00')
    expect((document.querySelectorAll('dialog .mv-act button')[1] as HTMLButtonElement)
      .disabled).toBe(true)
  })

  it('отказ сервера — блок остаётся на месте, и это состояние КАНАЛА', async () => {
    /* React не двигает блок сам: он ушёл командой и вернётся конвертом. На
       отказе двигать нечего — и именно поэтому экран не «откатывает». */
    const f = vi.fn(async (url: string) => (String(url).includes('/move')
      ? cmdReply('conflict', 'Intervalul este deja ocupat la acest medic', 409)
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    await dropAt(165)

    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    fireEvent.click(document.querySelectorAll('dialog .mv-act button')[1] as HTMLElement)

    await waitFor(() => expect(document.querySelector('.toastbox')?.textContent)
      .toContain('Intervalul este deja ocupat'))
    /* блок там же, где был: локального мира расписания у React нет */
    expect(document.querySelector('[data-appt="1"] small')?.textContent)
      .toContain('09:00')
    expect(String(f.mock.calls[f.mock.calls.length - 1]![0])).toContain('/schedule/live')
  })
})

/* «Mută» окна визита на панели: день и врача выбирают в окне, канва выбранного
   дня спрашивается у журнала (`/schedule/day`), команда — та же `…/move` без
   состояния. В отличие от броска окно ждёт ответа: отказ печатается в нём. */
describe('«Mută» окна визита: перенос на другой день', () => {
  const NEXT_DAY = shift(TODAY, 2)
  const dayModel = (date: string) => ({ date, canvas: { ...model().canvas, date,
    columns: model().canvas.columns.map((c) => ({ ...c, blocks: [] })) },
  form: { doctors: [{ id: 'd2', name: 'Dr. Ion', spec: '' }] } })
  const stub = (move: () => Response) => {
    const f = vi.fn(async (url: string) => {
      const u = String(url)
      if (u.includes('/move')) return move()
      if (u.includes('/schedule/day')) return reply(200, dayModel(/date=([0-9-]+)/.exec(u)?.[1] ?? TODAY))
      return reply(200, model())
    })
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    return f
  }
  const yes = () => document.querySelectorAll('dialog .mv-act button')[1] as HTMLButtonElement
  const openMove = async () => {
    await show()
    fireEvent.click(document.querySelector('[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog .dp-card-move')).toBeTruthy())
    fireEvent.click(document.querySelector('dialog .dp-card-move') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog .mv-rows')).toBeTruthy())
  }
  const pickDate = async (iso: string) => {
    fireEvent.change(document.querySelector('dialog input[type="date"]') as HTMLElement, { target: { value: iso } })
    await waitFor(() => expect(document.querySelector('dialog .dlg-form')?.getAttribute('aria-busy')).toBeNull())
  }

  it('команда уходит с датой окна, состояние приезжает каналом, плашка ведёт в новый день', async () => {
    const f = stub(() => cmdReply('ok_move', 'Programare mutată'))
    await openMove()
    expect(yes().disabled).toBe(true)
    await pickDate(NEXT_DAY)
    expect(f.mock.calls.some((c) => String(c[0]) === `/api/schedule/day?date=${NEXT_DAY}`)).toBe(true)
    fireEvent.click(yes())

    await waitFor(() => expect(f.mock.calls.some((c) => String(c[0]).includes('/move'))).toBe(true))
    const call = f.mock.calls.find((c) => String(c[0]).includes('/move'))!
    expect(String(call[0])).toBe(`/api/schedule/appointments/1/move?screen=panel&date=${TODAY}`)
    expect(bodyOf(call)).toEqual({ date: NEXT_DAY, time: '09:00', doctor: 'd2', was: { date: TODAY, time: '09:00', doctor: 'd2' } })
    await waitFor(() => expect(document.querySelector('dialog')).toBeNull())
    expect(String(f.mock.calls[f.mock.calls.length - 1]![0])).toContain('/schedule/live')
    const toast = document.querySelector('.toastbox') as HTMLElement
    expect(toast.textContent).toContain('Programare mutată')
    expect(toast.querySelector('a')?.getAttribute('href')).toBe(`/admin?date=${NEXT_DAY}`)
  })

  it('отказ сервера — словами в окне, окно остаётся; канал всё равно спрошен', async () => {
    const f = stub(() => cmdReply('conflict', 'Intervalul este deja ocupat la acest medic', 409))
    await openMove()
    await pickDate(NEXT_DAY)
    const before = f.mock.calls.filter((c) => String(c[0]).includes('/schedule/live')).length
    fireEvent.click(yes())
    await waitFor(() => expect(document.querySelector('dialog .banner.err')?.textContent)
      .toBe('Intervalul este deja ocupat la acest medic'))
    expect(document.querySelector('dialog .mv-rows')).toBeTruthy()
    expect(document.querySelector('.toastbox')).toBeNull()
    await waitFor(() => expect(
      f.mock.calls.filter((c) => String(c[0]).includes('/schedule/live')).length).toBeGreaterThan(before))
  })

  it('у надгробия и у закрытой записи кнопки «Mută» нет', async () => {
    const closed = model()
    const b = closed.canvas.columns[0]!.blocks[0] as DashAppt
    Object.assign(b, { status: 'done', movable: false, busy: false })
    closed.actions = { ...closed.actions, done: [{ to: 'confirmed', cls: 'b-reopen', label: 'Redeschide', confirm: '' }] }
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, closed)) as unknown as typeof fetch)
    await show()
    fireEvent.click(document.querySelector('[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog .dp-card-acts')).toBeTruthy())
    expect(document.querySelector('dialog .dp-card-move')).toBeNull()
  })
})

describe('подсветка приехавшей записи', () => {
  const NEW_BLOCK = {
    kind: 'appt' as const, id: 2, time: '10:00', min: 600, dur: 60, busy: true,
    movable: true, top: 1, height: 1, col: 0, of: 1, title: '10:00',
    name: 'Maria Rusu', service: 'Consultație', phone: '069000001',
    status: 'confirmed', status_label: 'confirmată', urgent: false, source: 'bot',
    comment: '', comment_cut: '', age: null, doctor: 'Dr. Ion', pid: 18,
    rec: false, call: '' as const, callable: true, clickable: true, bg: 'var(--green-soft)', bar: 'var(--green)',
    service_id: 'consult', service_edit: true,
    wait_since: null,
  }
  const withNew = () => {
    const m = model()
    m.canvas.columns[0]!.blocks.push({ ...NEW_BLOCK })
    m.agenda = {
      count: 2,
      today: true,
      items: [...model().agenda.items, {
        id: 2, time: '10:00', dur: 60, name: 'Maria Rusu', service: 'Consultație',
        status: 'confirmed', badge: { cls: 'act', label: 'Confirmată' },
        urgent: false, bar: 'var(--green)', state: 'future' as const,
        clickable: true, patient_id: 18, wait_since: null, comment: '',
        doctor: 'Dr. Ion', doctor_id: 'd2', phone: '069 123 456', start_ms: 0, end_ms: 0, end: '10:00', in_at: '',
      }],
    }
    return m
  }
  const marked = () => Array.from(document.querySelectorAll('.fresh'))
    .map((el) => el.getAttribute('data-appt'))

  it('первый показ дня не подсвечивает НИЧЕГО, но снимок ПИШЕТ', async () => {
    /* Новым является всё, и вспышка целого экрана — это не сигнал, а мигание.
       А снимок обязан лечь, иначе не будет виден следующий приезд. */
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await show()
    expect(marked()).toEqual([])
    /* снимок кладёт эффект, он доезжает после отрисовки: сразу проверять нельзя */
    await waitFor(() => expect(
      JSON.parse(sessionStorage.getItem(`dp_seen_${TODAY}`) ?? 'null'))
      .toEqual(['1', '1']))
  })

  it('приехавшая запись подсвечена — и в канве, и в повестке, и ТОЛЬКО она', async () => {
    /* То самое событие, ради которого журнал висит открытым на стойке. */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()

    f.mockImplementation(async () => reply(200, withNew(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() => expect(marked().length).toBe(2))
    expect(marked()).toEqual(['2', '2'])
    /* класс `fresh` — оформление лежит в panel.css */
    expect(document.querySelector('.gridbody [data-appt="2"]')?.className)
      .toContain('fresh')
    expect(document.querySelector('.ag-l [data-appt="2"]')?.className)
      .toContain('fresh')
  })

  it('пометка НЕ ЗАЛИПАЕТ: снимается по таймеру, а не по animationend', async () => {
    /* под reduced-motion события нет; залипшая пометка — вторая такая же запись уже не мигнёт */
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()
    f.mockImplementation(async () => reply(200, withNew(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(marked().length).toBe(2))

    await vi.advanceTimersByTimeAsync(2_000)
    await waitFor(() => expect(marked()).toEqual([]))
    /* и сама запись на месте — ушла пометка, а не узел */
    expect(document.querySelector('.gridbody [data-appt="2"]')).toBeTruthy()
  })

  it('СВОЁ действие не подсвечивает ничего: подсветка родится из КАНАЛА', async () => {
    /* «Приехало» — это то, что сказал канал, а не то, что мы сами сделали
       минуту назад. Если бы подсветку ставило локальное действие, она
       загоралась бы и там, где состояние не менялось вовсе. */
    const f = vi.fn(async (url: string) => (String(url).includes('/comment')
      ? new Response(JSON.stringify({ ok: true, code: 'ok_comment', text: 'Salvat', tone: 'ok' }),
        { status: 200, headers: { 'content-type': 'application/json' } })
      : reply(200, model())))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    fireEvent.click(document.querySelector('[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog')).toBeTruthy())
    fireEvent.change(document.querySelector('dialog textarea') as HTMLTextAreaElement,
      { target: { value: 'nou' } })
    fireEvent.submit(document.querySelector('dialog form') as HTMLFormElement)

    await waitFor(() => expect(f.mock.calls.length).toBeGreaterThan(2))
    expect(marked()).toEqual([])
  })
})

describe('подсветка записи, у которой сменился статус', () => {
  /* тот же день, та же запись №1 — другой статус: так выглядит и своя команда
     (состояние приходит каналом), и статус, поставленный с другого места */
  const turned = () => {
    const m = model()
    const b = m.canvas.columns[0]!.blocks[0]!
    if (b.kind !== 'appt') throw new Error('фикстура: первым блоком ждали визит')
    m.canvas.columns[0]!.blocks[0] = { ...b, status: 'waiting', status_label: 'a venit' }
    m.agenda.items[0] = { ...m.agenda.items[0]!, status: 'waiting', badge: { cls: 'wait', label: 'A venit' } }
    return m
  }
  const moved = () => Array.from(document.querySelectorAll('.moved'))
    .map((el) => el.getAttribute('data-appt'))

  it('первый показ дня не подсвечивает ничего', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, turned())))
    await show()
    expect(moved()).toEqual([])
  })

  it('сменился статус в конверте — подсвечены блок сетки и строка повестки, и только они', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()

    f.mockImplementation(async () => reply(200, turned(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)

    await waitFor(() => expect(moved().length).toBe(2))
    expect(document.querySelector('.gridbody [data-appt="1"]')?.className).toContain('moved')
    expect(document.querySelector('.ag-l [data-appt="1"]')?.className).toContain('moved')
    /* это не приезд: `fresh` остаётся новым номерам */
    expect(document.querySelectorAll('.fresh').length).toBe(0)

    /* пометка не залипает — снимает таймер, как у `fresh` */
    await vi.advanceTimersByTimeAsync(1_500)
    await waitFor(() => expect(moved()).toEqual([]))
  })

  it('опрос без изменений (204) не подсвечивает ничего', async () => {
    const f = vi.fn(async () => reply(200, model()))
    vi.stubGlobal('fetch', f)
    await show()
    f.mockImplementation(async () => new Response(null, { status: 204 }))
    await vi.advanceTimersByTimeAsync(36_000)
    expect(f.mock.calls.length).toBeGreaterThan(2)
    expect(moved()).toEqual([])
  })
})

describe('Premium 2а: ответ пациента ссылкой на главной — галочка «Vin», слово на блоке, плашки', () => {
  /** Конверт, где визит №1 отмечен так, как велено, а в `desk.answers` — ответы. */
  const marked = (call: '' | 'ok' | 'cant', via = 'sms', answers: unknown = null) => {
    const m = model()
    const b = m.canvas.columns[0]!.blocks[0]!
    if (b.kind !== 'appt') throw new Error('фикстура: первым блоком ждали визит')
    m.canvas.columns[0]!.blocks[0] = { ...b, call, call_via: call ? via : '', call_at: call ? '27.11, 10:04' : '' }
    m.desk = {
      ...m.desk,
      confirm_today: { day: 'azi', date: TODAY, n: 1, n_ok: call === 'ok' ? 1 : 0, n_left: call ? 0 : 1,
        n_cant: call === 'cant' ? 1 : 0, items: [
          { id: 1, pid: 17, time: '09:00', name: 'Ion Popa', phone: '069000000', doctor: 'Dr. Ion', service: '',
            call, call_via: call ? via : '', call_at: call ? '10:04' : '', call_by: '' }] },
      answers: answers as never,
    }
    return m
  }
  const ANS = (call: 'ok' | 'cant', at = '2026-09-19T08:04:00Z') =>
    [{ id: 1, pid: 17, name: 'Ion Popa', call, when: 'azi, 09:00', answer_at: at }]
  const vin = () => Array.from(document.querySelectorAll('.gappt.vin')).map((el) => el.getAttribute('data-appt'))
  const plates = () => Array.from(document.querySelectorAll('.dp-ans .dp-ans-t')).map((el) => el.textContent)

  it('первый показ дня с уже «Vin» (ночной ответ): ни галочки, ни плашки', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, marked('ok', 'sms', ANS('ok')))))
    await show()
    await vi.advanceTimersByTimeAsync(100)
    expect(vin()).toEqual([])
    expect(document.querySelector('.gvin')).toBeNull()
    expect(plates()).toEqual([])
  })

  it('«Vin» приехал опросом: галочка на блоке на миг и плашка «a confirmat»; опрос 204 — ничего нового', async () => {
    const f = vi.fn(async () => reply(200, marked('', '', [])))
    vi.stubGlobal('fetch', f)
    await show()
    f.mockImplementation(async () => reply(200, marked('ok', 'sms', ANS('ok')), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(vin()).toEqual(['1']))
    expect(document.querySelector('.gridbody [data-appt="1"] .gvin svg')).toBeTruthy()
    expect(plates()).toEqual(['Ion Popa · azi, 09:00 — a confirmat'])
    // галочка не залипает — снимает таймер; плашка «Vin» при этом ещё висит (уходит через ~8 с)
    await vi.advanceTimersByTimeAsync(2_000)
    await waitFor(() => expect(vin()).toEqual([]))
    expect(document.querySelector('.gvin')).toBeNull()
    await vi.advanceTimersByTimeAsync(3_000)
    expect(plates()).toEqual(['Ion Popa · azi, 09:00 — a confirmat'])
    // следующий опрос 204: ни новой галочки, ни второй плашки
    f.mockImplementation(async () => new Response(null, { status: 204 }))
    await vi.advanceTimersByTimeAsync(12_000)
    expect(vin()).toEqual([])
    expect(plates().length).toBeLessThanOrEqual(1)
  })

  it('звонок стойки «Confirmat» — не «Vin»: ни галочки, ни плашки', async () => {
    const f = vi.fn(async () => reply(200, marked('', '', [])))
    vi.stubGlobal('fetch', f)
    await show()
    f.mockImplementation(async () => reply(200, marked('ok', '', []), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)
    await vi.advanceTimersByTimeAsync(100)
    expect(vin()).toEqual([])
    expect(plates()).toEqual([])
  })

  it('«Nu pot veni»: слово «nu poate veni» на блоке цветом предупреждения, плашка висит; нажатие открывает окно визита', async () => {
    const f = vi.fn(async () => reply(200, marked('', '', [])))
    vi.stubGlobal('fetch', f)
    await show()
    f.mockImplementation(async () => reply(200, marked('cant', 'sms', ANS('cant')), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(plates()).toEqual(['Ion Popa · azi, 09:00 — nu poate veni']))
    const word = document.querySelector('.gridbody [data-appt="1"] .stat') as HTMLElement
    expect([word.textContent, word.className]).toEqual(['nu poate veni · pacient', 'stat said s-cant'])
    expect(vin()).toEqual([])
    await vi.advanceTimersByTimeAsync(30_000)                  // висит до крестика
    expect(plates().length).toBe(1)
    fireEvent.click(document.querySelector('.dp-ans-open') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog .dp-card-cant')).toBeTruthy())
    expect(document.querySelector('dialog .dp-card-cant b')!.textContent).toBe('Nu poate veni · pacient')
  })

  it('«Întârzii» приехал опросом: слово на блоке, плашка, полоса в окне; крестик плашки закрывает его командой', async () => {
    const late = (open: boolean) => {
      const m = marked('ok', 'sms', [{ ...ANS('ok')[0], ...(open ? { late: 20 } : {}) }])
      const b = m.canvas.columns[0]!.blocks[0]!
      if (open && b.kind === 'appt') b.late = { min: 20, at: '27.11, 10:04' }
      return m
    }
    const f = vi.fn<(url?: unknown, init?: RequestInit) => Promise<Response>>(async () => reply(200, marked('', '', [])))
    vi.stubGlobal('fetch', f)
    await show()
    f.mockImplementation(async () => reply(200, late(true), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(plates()).toEqual(['Ion Popa · azi, 09:00 — întârzie ~20 min']))
    const word = document.querySelector('.gridbody [data-appt="1"] .stat') as HTMLElement
    expect([word.textContent, word.className]).toEqual(['întârzie ~20 min', 'stat said s-late'])
    f.mockImplementation(async (_, init) => init?.method === 'POST'
      ? reply(200, { ok: true, code: '', tone: 'ok', text: '' }) : reply(200, late(false), { 'X-DP-Hash': 'h3' }))
    fireEvent.click(document.querySelector('.dp-ans [aria-label="Am văzut"]') as HTMLElement)
    await waitFor(() => expect(f.mock.calls.some(([u]) => String(u).includes('/schedule/appointments/1/late/seen?screen=panel'))).toBe(true))
    expect(JSON.parse(String(f.mock.calls.find(([u]) => String(u).includes('/late/seen'))![1]!.body))).toEqual({ minutes: 20 })
    await waitFor(() => expect(document.querySelector('.gridbody [data-appt="1"] .stat')?.textContent).toBe('confirmat · pacient'))
    await vi.advanceTimersByTimeAsync(1_000)
    expect(plates()).toEqual([])
  })

  it('`answers: null` (плашки выключены) — плашек нет, галочка на блоке остаётся', async () => {
    const f = vi.fn(async () => reply(200, marked('', '', null)))
    vi.stubGlobal('fetch', f)
    await show()
    f.mockImplementation(async () => reply(200, marked('ok', 'sms', null), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(vin()).toEqual(['1']))
    expect(document.querySelector('.dp-ans')).toBeNull()
  })
  it('плашка про визит другого дня (завтра): переход на его день, окно визита открывается, когда день приехал', async () => {
    const TOMORROW = '2026-09-21'
    const base = () => {
      const m = model()
      m.desk = { ...m.desk, answers: [] }
      return m
    }
    const answered = () => {
      const m = base()
      m.desk = { ...m.desk, confirm: { ...m.desk.confirm, n_cant: 1, items: [{ ...m.desk.confirm.items[0]!,
        call: 'cant', call_via: 'sms', call_at: '10:04' }] },
      answers: [{ id: 7, pid: 17, name: 'Ion Popa', call: 'cant', when: 'luni 21.09, 09:00', answer_at: '2026-09-19T08:04:00Z' }] }
      return m
    }
    const nextDay = () => {
      const m = answered()
      const b = m.canvas.columns[0]!.blocks[0]!
      if (b.kind !== 'appt') throw new Error('фикстура: первым блоком ждали визит')
      m.date = TOMORROW
      m.canvas = { ...m.canvas, date: TOMORROW, columns: [{ ...m.canvas.columns[0]!, blocks: [
        { ...b, id: 7, call: 'cant', call_via: 'sms', call_at: '19.09, 10:04' }] }] }
      return m
    }
    const f = vi.fn(async () => reply(200, base()))
    vi.stubGlobal('fetch', f)
    const { router } = mount()
    await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
    f.mockImplementation(async () => reply(200, answered(), { 'X-DP-Hash': 'h2' }))
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(document.querySelector('.dp-ans-open')).toBeTruthy())
    f.mockImplementation(async (url?: unknown) => reply(200, String(url).includes(TOMORROW) ? nextDay() : answered(),
      { 'X-DP-Hash': String(url).includes(TOMORROW) ? 'h3' : 'h2' }))
    fireEvent.click(document.querySelector('.dp-ans-open') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog .dp-card-cant')).toBeTruthy())
    expect(router.state.location.search).toBe(`?date=${TOMORROW}`)
  })
})

/* учётка `medic` без привязки: пустая панель и подсказка сервера в конверте, под подзаголовком */
describe('права врача: подсказка учётки без врача на панели', () => {
  it('notice конверта печатается, без него — нет', async () => {
    const notice = { code: 'no_doctor_link', tone: 'warn', text: 'Contul nu e legat de un medic' }
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model({
      canvas: { ...model().canvas, columns: [] }, agenda: { count: 0, today: true, items: [] }, notice,
    }))))
    mount()
    const n = await screen.findByText('Contul nu e legat de un medic')
    expect(n.className).toBe('banner warn')
    expect(document.querySelectorAll('.gridbody .gcol').length).toBe(0)
    cleanup()
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    await show()
    expect(document.querySelector('.banner.warn')).toBeNull()
  })
})

describe('клавиши главной: T, ← / →, N, «/»', () => {
  const at = async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, model())))
    const m = mount()
    await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
    return m.router
  }

  it('← / → листают день, T — сегодня', async () => {
    const router = await at()
    fireEvent.keyDown(document.body, { key: 'ArrowRight', code: 'ArrowRight' })
    await waitFor(() => expect(router.state.location.search).toBe(`?date=${shift(TODAY, 1)}`))
    fireEvent.keyDown(document.body, { key: 'ArrowLeft', code: 'ArrowLeft' })
    await waitFor(() => expect(router.state.location.search).toBe(`?date=${TODAY}`))
    fireEvent.keyDown(document.body, { key: 'ArrowLeft', code: 'ArrowLeft' })
    await waitFor(() => expect(router.state.location.search).toBe(`?date=${shift(TODAY, -1)}`))
    fireEvent.keyDown(document.body, { key: 't', code: 'KeyT' })
    await waitFor(() => expect(router.state.location.search).toBe(''))
  })

  it('N жмёт «Programare nouă» шапки, «/» открывает поиск (как Ctrl K) — и на русской раскладке', async () => {
    await at()
    const add = vi.fn()
    const btn = document.createElement('a')
    btn.className = 'newbtn'
    btn.addEventListener('click', (e) => { e.preventDefault(); add() })
    document.body.appendChild(btn)
    const finds: KeyboardEvent[] = []
    const spy = (e: KeyboardEvent) => { if (e.ctrlKey && e.key === 'k') finds.push(e) }
    document.addEventListener('keydown', spy)
    fireEvent.keyDown(document.body, { key: 'т', code: 'KeyN' })
    expect(add).toHaveBeenCalledTimes(1)
    fireEvent.keyDown(document.body, { key: '/', code: 'Slash' })
    fireEvent.keyDown(document.body, { key: '/', code: 'Backslash' })
    expect(finds).toHaveLength(2)
    document.removeEventListener('keydown', spy)
    btn.remove()
  })

  it('не перехватывает: в поле ввода, с Ctrl или Alt и при открытом окне', async () => {
    const router = await at()
    const input = document.createElement('input')
    document.body.appendChild(input)
    input.focus()
    fireEvent.keyDown(input, { key: 'ArrowRight', code: 'ArrowRight' })
    fireEvent.keyDown(document.body, { key: 'ArrowRight', code: 'ArrowRight', ctrlKey: true })
    fireEvent.keyDown(document.body, { key: 'ArrowRight', code: 'ArrowRight', altKey: true })
    input.remove()
    const dlg = document.createElement('dialog')
    dlg.setAttribute('open', '')
    document.body.appendChild(dlg)
    fireEvent.keyDown(document.body, { key: 't', code: 'KeyT' })
    fireEvent.keyDown(document.body, { key: 'ArrowRight', code: 'ArrowRight' })
    dlg.remove()
    await vi.advanceTimersByTimeAsync(50)
    expect(router.state.location.search).toBe(`?date=${TODAY}`)
  })

  it('закрытая панель колокольчика стоит в DOM — клавиши живы; открытая — слой, стрелка остаётся ей', async () => {
    vi.stubGlobal('fetch', vi.fn(async (u: RequestInfo | URL) => String(u).includes('/notices') ? reply(204, null) : reply(200, model())))
    const { router } = mount()
    render(<Bell initial={0} tz="Europe/Chisinau" />)
    await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
    expect(document.querySelector('.dp-bell-pop[role="dialog"]')).not.toBeNull()
    fireEvent.keyDown(document.body, { key: 'ArrowRight', code: 'ArrowRight' })
    await waitFor(() => expect(router.state.location.search).toBe(`?date=${shift(TODAY, 1)}`))
    fireEvent.click(screen.getByRole('button', { name: 'Notificări' }))
    expect(screen.getByRole('button', { name: 'Notificări' }).getAttribute('aria-expanded')).toBe('true')
    fireEvent.keyDown(document.body, { key: 'ArrowRight', code: 'ArrowRight' })
    await vi.advanceTimersByTimeAsync(50)
    expect(router.state.location.search).toBe(`?date=${shift(TODAY, 1)}`)
  })
})

/* Окно визита после «Finalizat» не
   закрывается и предлагает следующий визит; у будущей записи — чип
   «Copiază pentru WhatsApp». Данные блока, место и текст окно спрашивает
   своими запросами: в конверте живого канала их нет. */
describe('окно визита: остаётся после «Finalizat», следующий визит, WhatsApp', () => {
  const ACTIONS = {
    confirmed: [{ to: 'waiting', cls: 'b-waiting', label: 'A venit', confirm: '' },
      { to: 'done', cls: 'b-done', label: 'Finalizat', confirm: '' }],
    done: [{ to: 'confirmed', cls: 'b-reopen', label: 'Redeschide', confirm: '' }],
  }
  const NEXT = {
    doctor: { dk: 'd2', name: 'Dr. Ion' }, dur: 60, service: 'consult',
    person: { id: 17, name: 'Ion Popa', phone: '069000000', year: '1985', file_no: '', last: '19.09.2026' },
    targets: [{ weeks: 1, date: '2026-09-26', label: 'sâ 26.09' }, { weeks: 2, date: '2026-10-03', label: 'sâ 03.10' },
      { weeks: 4, date: '2026-10-17', label: 'sâ 17.10' }],
    booked: null, blocked: null,
  }
  const PLACE = { date: '2026-10-03', time: '09:00', found: true, shifted: false,
    note: [{ t: 'Următoarea vizită, peste 2 săptămâni după cea din 19.09.2026. ', b: false },
      { t: 'sâmbătă, 3 octombrie', b: true }, { t: ' — primul loc liber la Dr. Ion: ', b: false },
      { t: '09:00', b: true }, { t: '.', b: false }] }
  const FORM = {
    doctors: [{ id: 'd2', name: 'Dr. Ion', spec: '' }], times: { d2: ['09:00', '10:00'] }, hours: ['09:00', '10:00'],
    services: [{ id: 'consult', label: 'Consultație', dur: 60 }], durations: [30, 60], dur_step: 5, dur_max: 240,
    step: 5, doctor: 'd2', time: '', birth_max: TODAY,
  }
  const WA = { text: 'Bună ziua! Vă așteptăm la Clinica Test sâmbătă, 19 septembrie, la ora 09:00.', lang: 'ro' }
  const inCard = (word: string) => Array.from(document.querySelectorAll('dialog button'))
    .find((b) => b.textContent?.trim().startsWith(word)) as HTMLButtonElement

  /** Сервер стенда: статус «finalizată» меняет следующий конверт канала. */
  function server() {
    let done = false
    const day = (): DashModel => {
      const m = model({ actions: ACTIONS })
      if (done) {
        const b = m.canvas.columns[0]!.blocks[0] as DashAppt
        m.canvas.columns[0]!.blocks[0] = { ...b, status: 'done', status_label: 'finalizată', callable: false }
        m.agenda.items[0] = { ...m.agenda.items[0]!, status: 'done' }
      }
      return m
    }
    const f = vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (u.includes('/status')) { done = true; return cmdReply('', '') }
      if (u.includes('/next/place')) return reply(200, PLACE)
      if (u.endsWith('/next')) return reply(200, NEXT)
      if (u.endsWith('/wa')) return reply(200, WA)
      if (u.includes('/schedule/day')) return reply(200, { date: '2026-10-03', form: FORM })
      if (u.includes('/schedule/appointments?') && init?.method === 'POST') return cmdReply('ok', 'Programare adăugată')
      return reply(200, day(), { 'X-DP-Hash': done ? 'h2' : 'h1' })
    })
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    return f
  }
  const called = (f: ReturnType<typeof server>, part: string) => f.mock.calls.filter((c) => String(c[0]).includes(part))

  it('«Finalizat» в окне: окно остаётся; канал принёс «finalizată» — зелёная строка и блок; кнопка недели открывает окно записи', async () => {
    const f = server()
    await show()
    fireEvent.click(document.querySelector('.gappt[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(inCard('Finalizat')).toBeTruthy())
    /* блок не спрошен, пока запись не завершена */
    expect(called(f, '/next')).toHaveLength(0)
    fireEvent.click(inCard('Finalizat'))
    await waitFor(() => expect(called(f, '/status')).toHaveLength(1))
    expect(String(called(f, '/status')[0]![0])).toBe(`/api/schedule/appointments/1/status?screen=panel&date=${TODAY}`)
    await waitFor(() => expect(document.querySelector('dialog .dp-card-done')?.textContent?.trim())
      .toBe('Vizită finalizată.'))
    expect(document.querySelector('dialog[open] .dlg-head span')?.textContent).toBe('09:00 — Ion Popa')
    await waitFor(() => expect(inCard('2 săptămâni')).toBeTruthy())
    expect(document.querySelector('dialog .dp-card-nx')?.classList.contains('plain')).toBe(false)
    expect(Array.from(document.querySelectorAll('dialog .dp-card-next, dialog .dp-card-step')).map((b) => b.textContent?.trim()))
      .toEqual(['Redeschide'])

    fireEvent.click(inCard('2 săptămâni'))
    await waitFor(() => expect(document.querySelector('dialog.dp-adddlg')).not.toBeNull())
    expect(String(called(f, '/next/place')[0]![0])).toBe('/api/schedule/appointments/1/next/place?weeks=2')
    /* форма спрошена на день записи: у главной формы дня нет */
    expect(String(called(f, '/schedule/day')[0]![0])).toContain('date=2026-10-03')
    expect(document.querySelector('dialog .dp-card-side')).toBeNull()
    expect(document.querySelector('dialog.dp-adddlg .dlg-head span')?.textContent?.trim()).toBe('Următoarea programare')
    expect(document.querySelector('dialog.dp-adddlg')?.textContent).toContain('Ion Popa')
    fireEvent.submit(document.querySelector('dialog.dp-adddlg form') as HTMLFormElement)
    await waitFor(() => expect(called(f, '/schedule/appointments?')).toHaveLength(1))
    const add = called(f, '/schedule/appointments?')[0]!
    expect(String(add[0])).toBe(`/api/schedule/appointments?screen=panel&date=${TODAY}`)
    expect(bodyOf(add)).toMatchObject({ date: '2026-10-03', time: '09:00', doctor: 'd2', service: 'consult', pid: 17 })
    expect(bodyOf(add)).not.toHaveProperty('duration')
    await waitFor(() => expect(document.querySelector('dialog.dp-adddlg')).toBeNull())
    /* запись легла на другой день — плашка ведёт туда */
    await waitFor(() => expect(document.querySelector('.toastbox a')?.getAttribute('href')).toBe('/admin?date=2026-10-03'))
  })

  it('завершённый визит, открытый позже из журнала: тот же блок без зелёной строки', async () => {
    const f = server()
    await show()
    fireEvent.click(document.querySelector('.gappt[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(inCard('Finalizat')).toBeTruthy())
    fireEvent.click(inCard('Finalizat'))
    await waitFor(() => expect(inCard('2 săptămâni')).toBeTruthy())
    fireEvent.click(document.querySelector('dialog[open] .dlg-head button') as HTMLElement)
    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    fireEvent.click(document.querySelector('.gappt[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(inCard('2 săptămâni')).toBeTruthy())
    expect(document.querySelector('dialog .dp-card-done')).toBeNull()
    expect(document.querySelector('dialog .dp-card-nx')?.classList.contains('plain')).toBe(true)
    expect(called(f, '/status')).toHaveLength(1)
  })

  it('прочий исход («A venit») окно закрывает', async () => {
    const f = server()
    await show()
    fireEvent.click(document.querySelector('.gappt[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(inCard('A venit')).toBeTruthy())
    fireEvent.click(inCard('A venit'))
    await waitFor(() => expect(document.querySelector('dialog[open]')).toBeNull())
    expect(bodyOf(called(f, '/status')[0]!)).toEqual({ to: 'waiting', was: { date: TODAY, time: '09:00', doctor: 'd2', status: 'confirmed' } })
  })

  it('будущая запись с пациентом: чип «Copiază pentru WhatsApp» — текст спрошен при открытии окна, не каналом', async () => {
    const f = server()
    await show()
    fireEvent.click(document.querySelector('.gappt[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect((document.querySelector('dialog .dp-card-wa') as HTMLButtonElement)?.disabled).toBe(false))
    expect(String(called(f, '/wa')[0]![0])).toBe('/api/schedule/appointments/1/wa')
    expect(document.querySelector('dialog .dp-card-wa span[aria-hidden="false"]')?.textContent?.trim())
      .toBe('Copiază pentru WhatsApp')
  })
  /** Окно визита по кадрам DOM от этой минуты до ухода из дерева: есть ли блок следующего визита и
   *  кнопка «Finalizat», открыто ли. Уход с движением: окно держится ещё ступень закрытым. */
  function watchCard(): () => { nx: boolean; fin: boolean; open: boolean }[] {
    const d = Array.from(document.querySelectorAll('dialog')).find((x) => !x.classList.contains('dp-adddlg'))!
    const seen: { nx: boolean; fin: boolean; open: boolean }[] = []
    const look = () => seen.push({
      nx: !!d.querySelector('.dp-card-nx'),
      fin: Array.from(d.querySelectorAll('button')).some((b) => b.textContent?.trim() === 'Finalizat'),
      open: d.hasAttribute('open'),
    })
    const mo = new MutationObserver(look)
    mo.observe(d, { subtree: true, childList: true, attributes: true, characterData: true })
    look()
    return () => { mo.disconnect(); return seen }
  }

  /* Уходящее окно рисовалось снимком щелчка по плитке («în cabinet»): после «Finalizat» оно жило дальше,
     и при закрытии за кадр до затухания теряло блок, получало «Finalizat» и садилось по высоте. */
  it('с движением: «2 săptămâni» — уходящее окно визита до конца с блоком, без «Finalizat»', async () => {
    allowMotion()
    server()
    await show()
    fireEvent.click(document.querySelector('.gappt[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(inCard('Finalizat')).toBeTruthy())
    fireEvent.click(inCard('Finalizat'))
    await waitFor(() => expect(inCard('2 săptămâni')).toBeTruthy())
    const seen = watchCard()
    fireEvent.click(inCard('2 săptămâni'))
    await waitFor(() => expect(document.querySelector('dialog.dp-adddlg')).not.toBeNull())
    await waitFor(() => expect(Array.from(document.querySelectorAll('dialog'))
      .filter((x) => !x.classList.contains('dp-adddlg'))).toHaveLength(0))
    const frames = seen()
    expect(frames.some((f) => !f.open)).toBe(true)
    expect(frames.filter((f) => !f.nx || f.fin)).toEqual([])
  })

  it('с движением: «Finalizat», потом крестик — уходящее окно с блоком, без «Finalizat»', async () => {
    allowMotion()
    server()
    await show()
    fireEvent.click(document.querySelector('.gappt[data-appt="1"]') as HTMLElement)
    await waitFor(() => expect(inCard('Finalizat')).toBeTruthy())
    fireEvent.click(inCard('Finalizat'))
    await waitFor(() => expect(inCard('2 săptămâni')).toBeTruthy())
    const seen = watchCard()
    fireEvent.click(document.querySelector('dialog[open] .dlg-head button') as HTMLElement)
    await waitFor(() => expect(document.querySelectorAll('dialog')).toHaveLength(0))
    const frames = seen()
    expect(frames.some((f) => !f.open)).toBe(true)
    expect(frames.filter((f) => !f.nx || f.fin)).toEqual([])
  })
})

/* Лоток «De mutat» на главной: состояние компьютера, в канал панели не едет; положить — те же команды панели. */
describe('лоток «De mutat» на главной', () => {
  const HELD = { id: 55, copy: false, at: 1 }
  const NOW_55 = { id: 55, date: shift(TODAY, -1), min: 600, dur: 30, dk: 'd2', doctor: 'Dr. Ion', name: 'Rusu Maria',
    service: 'Consultație', service_id: 'consult', svc_ok: true, comment: '', pid: 8, movable: true,
    bar: 'var(--green)' }
  const net = (cmd: (url: string) => Response | null = () => null) => {
    const f = vi.fn(async (url: string) => {
      const u = String(url)
      if (u.includes('/schedule/tray')) {
        return reply(200, { items: [NOW_55, { ...NOW_55, id: 1, date: TODAY, min: 540, name: 'Ion Popa' }], gone: [] })
      }
      return cmd(u) ?? reply(200, model())
    })
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    return f
  }
  const urls = (f: ReturnType<typeof net>, part: string) => f.mock.calls.map((c) => String(c[0])).filter((u) => u.includes(part))
  const stubRects = () => {
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(
      function rect(this: Element) {
        const h = (this as HTMLElement).dataset?.h
        const i = h === undefined ? -1 : [9, 10].indexOf(Number(h))
        const top = i < 0 ? 0 : 100 + i * 40
        return { top, height: i < 0 ? 0 : 40, bottom: top + 40, left: 0, right: 0,
          width: 0, x: 0, y: top, toJSON: () => ({}) } as DOMRect
      })
  }
  const drop = (y: number) => fireEvent(document.querySelector('.gridbody .gcol') as HTMLElement,
    new MouseEvent('drop', { bubbles: true, cancelable: true, clientY: y }))

  beforeEach(() => { localStorage.removeItem('dp_tray'); localStorage.removeItem('dp_tray_open') })
  afterEach(() => { localStorage.removeItem('dp_tray'); localStorage.removeItem('dp_tray_open'); vi.restoreAllMocks() })

  it('пустой лоток сервер не спрашивает; «Mută în altă zi» кладёт визит в лоток без команды, полка сама не встаёт', async () => {
    const f = net()
    await show()
    expect(urls(f, '/schedule/tray')).toHaveLength(0)
    fireEvent.contextMenu(document.querySelector('.gappt[data-appt="1"]') as HTMLElement, { clientX: 120, clientY: 140 })
    fireEvent.click(Array.from(document.querySelectorAll<HTMLElement>('.dp-cmenu button'))
      .find((x) => x.textContent?.trim() === 'Mută în altă zi') as HTMLElement)
    await waitFor(() => expect(document.querySelector('.gappt[data-appt="1"]')?.hasAttribute('data-tray')).toBe(true))
    expect(document.querySelector('.dp-tray')).toBeNull()
    expect(document.querySelector('.dp-tray-chip b')?.textContent).toBe('1')
    expect(JSON.parse(localStorage.getItem('dp_tray')!)).toEqual([{ id: 1, copy: false, at: expect.any(Number) }])
    expect(f.mock.calls.some((c) => (c as unknown as [string, RequestInit?])[1]?.method === 'POST')).toBe(false)
    /* о лотке спрашивают отдельным адресом, канал панели тот же; поле спрашивает свежий комментарий тем же адресом */
    await waitFor(() => expect(urls(f, '/schedule/tray').length).toBeGreaterThan(0))
    expect(urls(f, '/schedule/tray').every((u) => u === '/api/schedule/tray?ids=1')).toBe(true)
  })

  it('набрали в меню и щёлкнули мимо: текст уходит командой комментария, визит в лоток не кладётся', async () => {
    const f = net()
    await show()
    fireEvent.contextMenu(document.querySelector('.gappt[data-appt="1"]') as HTMLElement, { clientX: 120, clientY: 140 })
    fireEvent.change(document.querySelector('.dp-cmenu .dp-wish-line textarea') as HTMLTextAreaElement, { target: { value: 'după 10 ianuarie' } })
    fireEvent.pointerDown(document.body)
    await waitFor(() => expect(urls(f, '/comment')).toHaveLength(1))
    const sent = f.mock.calls.find((c) => String(c[0]).includes('/comment')) as unknown as [string, RequestInit]
    expect(JSON.parse(String(sent[1].body))).toEqual({ comment: 'după 10 ianuarie', was: '' })
    expect(localStorage.getItem('dp_tray')).toBeNull()
    expect(document.querySelector('.gappt[data-appt="1"]')?.hasAttribute('data-tray')).toBe(false)
  })

  it('полка раскрыта — клавиши главной живы; открытое поле карточки забирает их, Esc закрывает его первым', async () => {
    localStorage.setItem('dp_tray', JSON.stringify([HELD]))
    localStorage.setItem('dp_tray_open', '1')
    net()
    const { router } = mount()
    await waitFor(() => expect(document.querySelectorAll('.dp-tray .dp-tray-card')).toHaveLength(1))
    const add = vi.fn()
    const btn = document.createElement('a')
    btn.className = 'newbtn'
    btn.addEventListener('click', (e) => { e.preventDefault(); add() })
    document.body.appendChild(btn)
    fireEvent.keyDown(document.body, { key: 'n', code: 'KeyN' })
    btn.remove()
    expect(add).toHaveBeenCalledTimes(1)
    fireEvent.keyDown(document.body, { key: 'ArrowRight', code: 'ArrowRight' })
    await waitFor(() => expect(router.state.location.search).toBe(`?date=${shift(TODAY, 1)}`))
    await waitFor(() => expect(document.querySelectorAll('.dp-tray .dp-tray-card')).toHaveLength(1))

    fireEvent.click(document.querySelector('.dp-tray-card') as HTMLElement)
    expect(document.querySelector('.dp-tray-when textarea')).toBeTruthy()
    fireEvent.keyDown(document.body, { key: 'ArrowLeft', code: 'ArrowLeft' })
    fireEvent.keyDown(document.body, { key: 't', code: 'KeyT' })
    await vi.advanceTimersByTimeAsync(50)
    expect(router.state.location.search).toBe(`?date=${shift(TODAY, 1)}`)
    fireEvent.keyDown(document.querySelector('.dp-tray-when textarea') as HTMLElement, { key: 'Escape' })
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    expect(document.querySelector('.dp-tray')).toBeTruthy()
    fireEvent.keyDown(document.body, { key: 'ArrowLeft', code: 'ArrowLeft' })
    await waitFor(() => expect(router.state.location.search).toBe(`?date=${TODAY}`))
  })

  it('карточку с полки ставят на сегодня: команда панели с днём экрана, состояние приезжает каналом, полка пустеет', async () => {
    localStorage.setItem('dp_tray', JSON.stringify([HELD]))
    localStorage.setItem('dp_tray_open', '1')
    const f = net((u) => (u.includes('/move') ? cmdReply('ok_move', 'Programare mutată') : null))
    await show()
    await waitFor(() => expect(document.querySelectorAll('.dp-tray-card')).toHaveLength(1))
    stubRects()
    fireEvent.dragStart(document.querySelector('.dp-tray-card') as HTMLElement)
    drop(141)
    await waitFor(() => expect(document.querySelector('dialog .mv-rows')).toBeTruthy())
    expect(document.querySelectorAll('dialog .mv-rows b')[1]?.textContent).toContain('10:00 · Dr. Ion')
    fireEvent.click(document.querySelectorAll('dialog .mv-act button')[1] as HTMLElement)
    await waitFor(() => expect(urls(f, '/move')).toEqual([`/api/schedule/appointments/55/move?screen=panel&date=${TODAY}`]))
    expect(bodyOf(f.mock.calls.find((c) => String(c[0]).includes('/move')))).toEqual({ date: TODAY, time: '10:00', doctor: 'd2',
      was: { date: shift(TODAY, -1), time: '10:00', doctor: 'd2' } })
    await waitFor(() => expect(localStorage.getItem('dp_tray')).toBeNull())
    expect(document.querySelector('.dp-tray')).toBeNull()
  })

  it('визит карточки изменили с другого компьютера: слово сервера, карточка на полке, лоток спрошен заново', async () => {
    localStorage.setItem('dp_tray', JSON.stringify([HELD]))
    localStorage.setItem('dp_tray_open', '1')
    /* канал после отказа молчит (204): день экрана не менялся, менялся визит другого дня */
    let lives = 0
    const f = net((u) => {
      if (u.includes('/move')) return cmdReply('appt_stale', 'Programarea s-a schimbat', 409)
      if (!u.includes('/schedule/live') || lives++ === 0) return null
      return new Response(null, { status: 204, headers: { 'X-DP-V': '1.27.0' } })
    })
    await show()
    await waitFor(() => expect(document.querySelectorAll('.dp-tray-card')).toHaveLength(1))
    stubRects()
    fireEvent.dragStart(document.querySelector('.dp-tray-card') as HTMLElement)
    drop(141)
    await waitFor(() => expect(document.querySelector('dialog .mv-rows')).toBeTruthy())
    const before = urls(f, '/schedule/tray').length
    fireEvent.click(document.querySelectorAll('dialog .mv-act button')[1] as HTMLElement)
    await waitFor(() => expect(document.querySelector('.toastbox')?.textContent).toContain('Programarea s-a schimbat'))
    await waitFor(() => expect(urls(f, '/schedule/tray').length).toBeGreaterThan(before))
    expect(JSON.parse(localStorage.getItem('dp_tray')!)).toHaveLength(1)
  })
})

describe('seenOf: каким экран показывает визит', () => {
  it('визит дня — с днём экрана, строка прошлых дней — со своим днём, незнакомый — пустое «было», сервер его не сверяет', () => {
    const m = model()
    m.desk = { ...m.desk, unclosed: { n: 1, items: [{ id: 90, pid: 4, date: '12.09', iso: '2026-09-12', time: '11:15', name: 'X',
      phone: '', doctor: 'Dr. Ion', status: 'arrived', status_label: '' }] } }
    expect(seenOf(m, 1)).toEqual({ date: TODAY, time: '09:00', doctor: 'd2', status: 'confirmed' })
    expect(seenOf(m, 90)).toEqual({ date: '2026-09-12', time: '11:15', status: 'arrived' })
    expect(seenOf(m, 12345)).toEqual({ date: TODAY, time: '', status: '' })
  })
})

describe('бронь с телефона без пациента', () => {
  const hold = { id: 40, by: 'Ana Probă', interval: '10:00–10:45', at: '08.12, 14:26',
  actions: [{ to: 'cancelled', cls: 'b-cancel', label: 'Eliberează ora', confirm: 'Eliberați ora?' }] }
  const held = (ids: number[]): DashModel => {
    const m = model()
    m.canvas.columns[0]!.blocks.push(...ids.map((id) => ({
      kind: 'note' as const, id, time: '10:00', min: 600, dur: 45, busy: true, movable: true, status: 'confirmed',
      top: 1, height: 0.75, col: 0, of: 1, title: 'x', text: 'x', label: 'x', hold: { ...hold, id } })))
    m.agenda.holds = ids.map((id) => ({ id, time: '10:00', end: '10:45', dur: 45, name: 'Rezervat, fără pacient', state: 'future',
      doctor: 'Dr. Ion', doctor_id: 'd2', start_ms: NOW - 90 * 60_000, end_ms: NOW, hold: { ...hold, id } }))
    return m
  }

  it('плитка и строка повестки открывают окно; «Eliberează ora» уходит с признаком брони', async () => {
    const f = vi.fn(async (u: string, init?: RequestInit) => (init?.method === 'POST'
      ? cmdReply('hold_freed', 'Ora a fost eliberată') : reply(200, held([40]), { 'X-DP-Hash': `h-${u.length}` })))
    vi.stubGlobal('fetch', f)
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    await show()
    expect(document.querySelector('.toastbox')).toBeNull()
    for (const sel of ['.gappt.ghold', '.dp-aghold .ag-next']) {
      fireEvent.click(document.querySelector(sel) as HTMLElement)
      await waitFor(() => expect(document.querySelector('dialog[open] .dp-holdband')).toBeTruthy())
      if (sel === '.gappt.ghold') fireEvent.click(document.querySelector('dialog[open] button[aria-label="Închide"]') as HTMLElement)
    }
    fireEvent.click(document.querySelector('.dp-holdfree button') as HTMLElement)
    await waitFor(() => expect(f.mock.calls.some((c) => c[1]?.method === 'POST')).toBe(true))
    const call = f.mock.calls.find((c) => c[1]?.method === 'POST')
    expect(call?.[0]).toContain('/schedule/appointments/40/status')
    expect(bodyOf(call)).toEqual({ to: 'cancelled', hold: true, was: { date: TODAY, time: '10:00', doctor: 'd2', status: 'confirmed' } })
    vi.restoreAllMocks()
  })

  it('пришла, пока экран открыт, — плашка; возвращённая и та же — без плашки', async () => {
    let now = held([])
    let n = 0
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, now, { 'X-DP-Hash': `h${n++}` })))
    await show()
    const plate = () => document.querySelector('.toastbox')?.textContent ?? ''
    now = held([40])
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(plate()).toContain('Oră rezervată de pe telefon: '))
    expect(plate()).toContain(', 10:00–10:45 · Dr. Ion')
    fireEvent.click(document.querySelector('.toastbox button') as HTMLElement)
    now = held([])
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(document.querySelector('.gappt.ghold')).toBeNull())
    now = held([40])
    await vi.advanceTimersByTimeAsync(12_000)
    await waitFor(() => expect(document.querySelector('.gappt.ghold')).toBeTruthy())
    expect(plate()).not.toContain('Oră rezervată')
  })
})

/* «Пришло с телефона»: кнопки списка — теми же командами журнала, `por` называет поручение, на которое ответили. */
describe('«пришло с телефона» на панели', () => {
  const ASK = { la: `${TODAY}T16:00`, dk: 'd2', med: 'Dr. Ion', serv: '', mark: '', cine: 'pacient' }
  const VIZ = { id: 1, la: `${TODAY}T09:00`, dk: 'd2', med: 'Dr. Ion', st: 'confirmed' }
  const row = (over: Partial<TelRow>): TelRow => ({ id: 'p1', op: 'muta', by: 'Ana', who: { name: 'Ion Popa', phone: '' },
    why: { cod: 'schimbat' }, acts: ['ramane', 'muta'], ask: ASK, viz: VIZ, ...over })
  const FORM = { ...model().slotform, doctors: [{ id: 'd2', name: 'Dr. Ion', spec: '' }], times: { d2: ['09:00', '10:00'] },
    hours: ['09:00', '10:00'], doctor: 'd2', time: '' }
  const start = async (r: TelRow, cmd: () => Response = () => cmdReply('ok', 'gata')) => {
    const f = vi.fn(async (url: string, init?: RequestInit) => {
      const u = String(url)
      if (init?.method === 'POST') return u.includes('sms-of') ? reply(200, { sms: true }) : cmd()
      if (u.includes('/schedule/inbox/')) {
        return reply(200, { preset: { name: 'Tudor Probă', phone: '069000071', doctor: 'd2', date: TODAY, time: '10:15' },
          cerere: { id: 'c1', rev: 2 }, people: [] })
      }
      if (u.includes('/schedule/day')) {
        return reply(200, { date: TODAY, canvas: model().canvas, form: FORM })
      }
      return u.includes('/schedule/live') ? reply(200, model({ inbox: { open: [r], n_open: 1, done: [], n_done: 0 } })) : reply(200, { rows: [], items: [] })
    })
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    await show()
    toggle()
    const sent = () => f.mock.calls.filter((c) => c[1]?.method === 'POST' && !String(c[0]).includes('sms-of'))
    return { f, sent }
  }
  const press = (text: string) => fireEvent.click(screen.getByRole('button', { name: text }))
  const toggle = () => fireEvent.click(document.querySelector('.dp-dmark') as HTMLElement)
  const list = () => document.querySelector('.tel-in')

  /** Канал, чей ответ меняют по ходу; `poll` — следующий опрос. */
  const channel = async (first: TelInboxModel | undefined, url?: string) => {
    let now = first
    vi.stubGlobal('fetch', vi.fn(async (u: string) => (String(u).includes('/schedule/live')
      ? reply(200, model(now ? { inbox: now } : {})) : reply(200, { rows: [], items: [] }))) as unknown as typeof fetch)
    const { router } = mount(url)
    await waitFor(() => expect(document.querySelector('.gridbody')).toBeTruthy())
    return { router, poll: async (next: TelInboxModel | undefined) => { now = next; await act(async () => { await vi.advanceTimersByTimeAsync(12_000) }) } }
  }
  const WAIT: TelInboxModel = { open: [row({})], n_open: 1, done: [], n_done: 0 }

  it('сам не открывается; значок открывает и закрывает, крестик закрывает, щелчок по сетке — нет', async () => {
    await channel(WAIT)
    expect(list()).toBeNull()
    toggle()
    expect(list()).toBeTruthy()
    fireEvent.pointerDown(document.querySelector('.gridbody') as HTMLElement)
    fireEvent.click(document.querySelector('.gridbody') as HTMLElement)
    expect(list()).toBeTruthy()
    toggle()
    expect(list()).toBeNull()
    toggle()
    fireEvent.click(document.querySelector('.tel-x') as HTMLElement)
    expect(document.activeElement).toBe(document.querySelector('.dp-dmark'))
    expect(list()).toBeNull()
  })

  it('между заголовком и журналом ничего не встаёт; без ключа нет и значка', async () => {
    await channel(WAIT)
    const kids = () => [...document.querySelectorAll('.dp-react-root > *')].map((x) => x.className)
    const was = kids().slice(0, kids().indexOf('dash') + 1)
    cleanup()
    await channel(undefined)
    expect(was.filter((x) => x !== 'dp-dmarks')).toEqual(kids().slice(0, kids().indexOf('dash') + 1))
    expect(document.querySelector('.dp-dmark')).toBeNull()
  })

  it('всё решили — закрыт, и следующее поручение его не открывает', async () => {
    const { poll } = await channel(WAIT)
    toggle()
    await poll(undefined)
    await waitFor(() => expect(document.querySelector('.dp-dmark')).toBeNull())
    await poll(WAIT)
    await waitFor(() => expect(document.querySelector('.dp-dmark')).toBeTruthy())
    expect(list()).toBeNull()
  })

  it('строка колокольчика открывает список, повторная — снова; F5 на том же адресе — нет', async () => {
    const at = `/admin?date=${TODAY}#de-pe-telefon`
    const { router } = await channel(WAIT, at)
    expect(list()).toBeNull()
    await act(async () => { await router.navigate('/admin#de-pe-telefon') })
    await waitFor(() => expect(list()).toBeTruthy())
    toggle()
    expect(list()).toBeNull()
    await act(async () => { await router.navigate('/admin#de-pe-telefon') })
    await waitFor(() => expect(list()).toBeTruthy())
  })

  it('«Rămâne» закрывает вопрос и спрашивает канал', async () => {
    const { f, sent } = await start(row({}))
    press('Rămâne 09:00')
    await waitFor(() => expect(sent().map((c) => c[0])).toEqual(['/api/schedule/inbox/p1/close']))
    await waitFor(() => expect(String(f.mock.calls.at(-1)![0])).toContain('/schedule/live'))
    expect(list()).toBeTruthy()
  })

  it('«Mută la» — перенос на просимый час, «было» — каким визит в строке', async () => {
    const { sent } = await start(row({}))
    press('Mută la 16:00')
    await waitFor(() => expect(sent()).toHaveLength(1))
    expect(sent()[0]![0]).toBe(`/api/schedule/appointments/1/move?screen=panel&date=${TODAY}`)
    expect(bodyOf(sent()[0])).toEqual({ date: TODAY, time: '16:00', doctor: 'd2', por: 'p1',
      was: { date: TODAY, time: '09:00', doctor: 'd2', status: 'confirmed' } })
  })

  it('«Anulează vizita» — отмена с тем, кто отменил; отказ — плашкой', async () => {
    const { sent } = await start(row({ op: 'anuleaza', acts: ['ramane', 'anuleaza'] }),
      () => cmdReply('', 'Întrebarea a fost deja rezolvată de pe telefon.', 409))
    press('Anulează vizita de la 09:00')
    await waitFor(() => expect(sent()).toHaveLength(1))
    expect(bodyOf(sent()[0])).toMatchObject({ to: 'cancelled', by: 'pacient', por: 'p1' })
    await waitFor(() => expect(document.querySelector('.toastbox')?.textContent).toContain('Întrebarea a fost deja rezolvată de pe telefon.'))
  })

  it('«Alege altă oră» у записи: окно заполнено, запись несёт поручение и заявку', async () => {
    const { sent } = await start(row({ op: 'programeaza', acts: ['renunta', 'alege'], why: { cod: 'ocupat' }, viz: undefined as never }))
    press('Alege altă oră')
    await waitFor(() => expect(document.querySelector('dialog .dp-addform')).toBeTruthy())
    expect(document.querySelector('dialog .dp-when-req')?.textContent).toContain('Cerut: azi, 16:00, Dr. Ion')
    expect((screen.getByLabelText('Telefon') as HTMLInputElement).value).toBe('069000071')
    fireEvent.click(document.querySelector('dialog .dp-addgo button') as HTMLElement)
    await waitFor(() => expect(sent()).toHaveLength(1))
    expect(bodyOf(sent()[0])).toMatchObject({ date: TODAY, time: '10:15', doctor: 'd2', name: 'Tudor Probă', phone: '069000071',
      por: 'p1', cerere: { id: 'c1', rev: 2 } })
    await waitFor(() => expect(document.querySelector('dialog')).toBeNull())
  })

  it('визит тем временем ушёл с дня — слово о переносе, а не «программа молчит»; окна нет', async () => {
    await start(row({ acts: ['ramane', 'alege'], why: { cod: 'ocupat' }, viz: { ...VIZ, id: 777 } }))
    press('Alege altă oră')
    await waitFor(() => expect(document.querySelector('.toastbox')?.textContent).toContain('Vizita a fost mutată la clinică'))
    expect(document.querySelector('dialog')).toBeNull()
  })

  it('«Alege altă oră» у переноса: окно переноса на дне визита, отказ остаётся в нём', async () => {
    const { sent } = await start(row({ acts: ['ramane', 'alege'], why: { cod: 'ocupat' } }),
      () => cmdReply('conflict', 'Intervalul este deja ocupat la acest medic', 409))
    press('Alege altă oră')
    await waitFor(() => expect(document.querySelector('dialog .mv-rows')).toBeTruthy())
    fireEvent.change(document.querySelector('dialog .dp-hourpick select') as HTMLElement, { target: { value: '10:00' } })
    fireEvent.click(document.querySelectorAll('dialog .mv-act button')[1] as HTMLElement)
    await waitFor(() => expect(sent()).toHaveLength(1))
    expect(bodyOf(sent()[0])).toMatchObject({ por: 'p1', doctor: 'd2', was: { date: TODAY, time: '09:00' } })
    await waitFor(() => expect(document.querySelector('dialog .banner.err')?.textContent).toBe('Intervalul este deja ocupat la acest medic'))
  })
})
