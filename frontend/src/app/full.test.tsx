import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DashCanvasModel, DashMiniCalCell } from '../features/schedule/dash'
import type { DayModel } from '../features/schedule/day'
import type { ShellModel } from '../layouts/shell'
import { ApiError } from '../types/api'
import { App, appHydration, appRoutes, type MountNode } from './App'
import { escLeaves } from './full'

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})
const { fetchDoc } = vi.hoisted(() => ({ fetchDoc: vi.fn() }))
vi.mock('../services/doc', () => ({ fetchDoc }))
const { leave } = vi.hoisted(() => ({ leave: vi.fn() }))
vi.mock('../hooks/useLoad', async (importOriginal) => ({
  ...await importOriginal<typeof import('../hooks/useLoad')>(),
  defaultNavigate: leave,
}))

const ION: ShellModel['identity'] = { name: 'Ion Director', role: 'director', role_label: 'Director',
  initials: 'ID', can: { money: true, settings: true, doctors: true, schedule_all: true }, doctor: '' }
const ANA: ShellModel['identity'] = { name: 'Ana Recepție', role: 'receptie', role_label: 'Recepție',
  initials: 'AR', can: { money: false, settings: false, doctors: true, schedule_all: true }, doctor: '' }
const MEDIC: ShellModel['identity'] = { name: 'Dr. Doi', role: 'medic', role_label: 'Medic',
  initials: 'DD', can: { money: false, settings: false, doctors: false, schedule_all: false }, doctor: 'd2' }

const SHELL: ShellModel = {
  identity: ION,
  clinic: { name: 'Clinica Test', mark: '', logo_topbar: '', logo: '' },
  runtime: { version: '9.9.9', tz: 'Europe/Chisinau' },
  about: { data: 'C:\\ProgramData\\DentPilot', license_until: '31.12.2026' },
  entry: { pin: false, pin_max: 8, backdrop: '' },
  nav: {
    active: 'prog',
    items: [
      { key: 'prog', href: '/admin/all', icon: 'cal', label: 'Programări' },
      { key: 'set', href: '/admin/settings', icon: 'set', label: 'Setări' },
    ],
    sync: [],
  },
  signals: {
    license: { shown: false, html: '' },
    tamper: { shown: false, html: '' },
    split: { shown: false, html: '' },
    slot: { shown: false, html: '' },
    setup: { shown: false, html: '' },
    demo: { shown: false, html: '' },
    backup: { shown: false, html: '' },
  },
  frame: {
    title: 'Programări', sub: '', crumbs: [], rail: false, msg: '',
    site: { href: 'https://dentpilot.md', mark: '<svg class="bcmark"></svg>' },
    feedback: { email: 'x@y.md', href: 'mailto:x@y.md' }, today: '2026-09-24',
  },
}
const SETTINGS: ShellModel = { ...SHELL, nav: { ...SHELL.nav, active: 'set' }, frame: { ...SHELL.frame, title: 'Setări' } }

const CANVAS: DashCanvasModel = {
  date: '2026-09-23', empty: false, base_min: 540, tight: false,
  hours: [9, 10].map((h) => ({ h, label: `0${h}:00`.slice(-5), now: false })),
  bands: { top: null, bottom: null },
  columns: [{
    key: 'k:d2', id: 'd2', name: 'Dr. Doi', orphan: false, spec: 'Terapeut', off: false,
    hue: 'var(--teal)', photo: '', initials: 'DD', count: 0, free: '09:00', occupancy: null,
    title: 'Dr. Doi', cells: [true, true], blocks: [], relink: null,
  }],
}
const cell = (d: string): DashMiniCalCell => ({ date: d, day: Number(d.slice(8)), other: false, today: false,
  selected: d === '2026-09-23', busy: false, href: `/admin/all?date=${d}` })
const DAY: DayModel = {
  date: '2026-09-23', day_label: 'Mi 23.09.2026', day_long: 'Miercuri, 23 septembrie 2026', canvas: CANVAS,
  doctors: [{ id: 'd2', name: 'Dr. Doi', spec: 'Terapeut' }], hours: [], form: null, note_ends: [],
  cards: {}, actions: {}, note_actions: {}, list: [], filter: null,
  minical: {
    title: 'septembrie 2026', weekdays: ['L', 'Ma', 'Mi', 'J', 'V', 'S', 'D'],
    weeks: [[21, 22, 23, 24, 25, 26, 27].map((d) => cell(`2026-09-${d}`))],
    prev: { date: '2026-08-23', href: '/admin/all?date=2026-08-23' },
    next: { date: '2026-10-23', href: '/admin/all?date=2026-10-23' },
  },
}
const OFFLINE = new ApiError({ kind: 'network', detail: 'x' }, 'x')

const node = (screenName: string, shell: ShellModel): MountNode => ({ screen: screenName, params: {}, shell })

function openDay(shell: ShellModel = SHELL, url = '/admin/all?date=2026-09-23') {
  get.mockImplementation((path: string) => path.startsWith('/schedule/day')
    ? Promise.resolve({ data: DAY, code: '', text: '', tone: 'ok' })
    : Promise.reject(OFFLINE))
  const router = createMemoryRouter(appRoutes(), { initialEntries: [url], hydrationData: appHydration(node('schedule_all', shell)) })
  return { router, ...render(<App router={router} />) }
}

const inBtn = () => screen.queryByRole('button', { name: 'Ecran complet' })
const outBtn = () => screen.queryByRole('button', { name: 'Ieși din ecran complet' })
const full = () => document.querySelector('.main')?.classList.contains('dp-full') ?? false
const esc = () => act(() => { fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' }) })

async function enter() {
  const b = await screen.findByRole('button', { name: 'Ecran complet' })
  act(() => { fireEvent.click(b) })
  expect(full()).toBe(true)
}

let width = 0
beforeAll(() => { window.scrollTo = vi.fn() as unknown as typeof window.scrollTo })
beforeEach(() => {
  width = window.innerWidth
  window.innerWidth = 1366
  sessionStorage.clear()
})
afterEach(() => {
  cleanup()
  window.innerWidth = width
  sessionStorage.clear()
  get.mockReset()
  post.mockReset()
  fetchDoc.mockReset()
  leave.mockReset()
})

describe('«Ecran complet» дня журнала', () => {
  it('вход: меню, заголовок, подсказка и список спрятаны, строка дня — в верхней строке, фокус на выходе', async () => {
    openDay()
    await enter()
    expect((document.querySelector('aside.side') as HTMLElement).classList.contains('side-full')).toBe(true)
    /* шапка дня переехала, а не продублирована */
    expect(document.querySelectorAll('.dp-dayhead')).toHaveLength(1)
    expect(document.querySelector('.top > .dp-fs-slot > .dp-dayhead')).not.toBeNull()
    expect(document.querySelector('section.dp-react-root > .dp-dayhead')).toBeNull()
    /* справа в строке: поиск, запись, колокольчик, выход словами; выгрузки и кнопки входа нет */
    const top = Array.from(document.querySelectorAll('.top > :not(.dp-fs-slot)')).map((e) => e.className)
    expect(top.filter((c) => /dp-fs-|newbtn|dp-bell/.test(c)))
      .toEqual(['dp-fs-sep', 'dp-fs-find', 'newbtn', 'dp-bell', 'dp-fs-out'])
    expect(document.querySelector('.dp-dh-r [aria-label="Excel"]')).toBeNull()
    /* на узком окне от записи остаётся «+»: имя — у ссылки, не у спрятанной подписи */
    expect(document.querySelector('.top .newbtn')?.getAttribute('aria-label')).toBe('Programare nouă')
    expect(inBtn()).toBeNull()
    expect(document.activeElement).toBe(outBtn())
    /* сетка та же: день не перечитывался */
    expect(get.mock.calls.filter(([p]) => String(p).startsWith('/schedule/day'))).toHaveLength(1)
  })

  it('выход кнопкой: обычный экран, фокус — на кнопке входа', async () => {
    openDay()
    await enter()
    act(() => { fireEvent.click(outBtn() as HTMLElement) })
    expect(full()).toBe(false)
    expect(document.querySelector('section.dp-react-root > .dp-dayhead')).not.toBeNull()
    expect(document.querySelector('.dp-fs-slot')).toBeNull()
    expect(document.activeElement).toBe(inBtn())
    expect(sessionStorage.getItem('dp_full')).toBeNull()
  })

  it('Esc — по одному слою: сперва календарь, следующим — режим', async () => {
    openDay()
    await enter()
    const cal = document.querySelector('.dp-calbtn > button') as HTMLElement
    act(() => { fireEvent.click(cal) })
    expect(cal.getAttribute('aria-expanded')).toBe('true')
    await esc()
    expect(cal.getAttribute('aria-expanded')).toBe('false')
    expect(full()).toBe(true)
    await esc()
    expect(full()).toBe(false)
    expect(document.activeElement).toBe(inBtn())
  })

  it('слой, который закрывается тем же нажатием и сразу, забирает его себе — режим ждёт следующего', async () => {
    openDay()
    await enter()
    /* окно, чей обработчик снимает его из DOM синхронно: режим должен увидеть слой ДО него */
    const pop = document.createElement('div')
    pop.setAttribute('role', 'dialog')
    document.body.append(pop)
    const shut = (e: KeyboardEvent) => { if (e.key === 'Escape') pop.remove() }
    document.addEventListener('keydown', shut)
    try {
      await esc()
      expect(pop.isConnected).toBe(false)
      expect(full()).toBe(true)
    } finally { document.removeEventListener('keydown', shut) }
    await esc()
    expect(full()).toBe(false)
  })

  it('полка «De mutat» раскрыта — Esc выходит из режима; открытое поле карточки закрывается первым', async () => {
    const held = { id: 55, date: '2026-09-22', min: 600, dur: 30, dk: 'd2', doctor: 'Dr. Doi', name: 'Rusu Maria',
      service: 'Consultație', service_id: 'consult', svc_ok: true, comment: '', pid: 8, movable: true, bar: 'var(--green)' }
    localStorage.setItem('dp_tray', JSON.stringify([{ id: 55, copy: false, at: 1 }]))
    localStorage.setItem('dp_tray_open', '1')
    try {
      openDay()
      get.mockImplementation((path: string) => Promise.resolve({ code: '', text: '', tone: 'ok',
        data: path.startsWith('/schedule/tray') ? { items: [held], gone: [] } : DAY }))
      await enter()
      await waitFor(() => expect(document.querySelectorAll('.dp-tray .dp-tray-card')).toHaveLength(1))
      fireEvent.click(document.querySelector('.dp-tray-card') as HTMLElement)
      expect(document.querySelector('.dp-tray-when textarea')).not.toBeNull()
      await act(() => { fireEvent.keyDown(document.querySelector('.dp-tray-when textarea') as HTMLElement, { key: 'Escape' }) })
      expect(document.querySelector('.dp-tray-when')).toBeNull()
      expect(full()).toBe(true)
      expect(document.querySelector('.dp-tray')).not.toBeNull()
      await esc()
      expect(full()).toBe(false)
      expect(document.querySelector('.dp-tray')).not.toBeNull()
    } finally {
      localStorage.removeItem('dp_tray')
      localStorage.removeItem('dp_tray_open')
    }
  })

  it('Esc в поле ввода сперва снимает фокус, а режим ждёт следующего', () => {
    const q = document.createElement('input')
    document.body.append(q)
    q.focus()
    expect(escLeaves()).toBe(false)
    expect(document.activeElement).not.toBe(q)
    expect(escLeaves()).toBe(true)
    q.remove()
  })

  it('без режима Esc ничего не делает', async () => {
    openDay()
    await screen.findByRole('button', { name: 'Ecran complet' })
    await esc()
    expect(full()).toBe(false)
    expect(sessionStorage.getItem('dp_full')).toBeNull()
  })

  it('F5 держит режим; колокольчик и запись — те же узлы, не перемонтированы', async () => {
    openDay()
    await screen.findByRole('button', { name: 'Ecran complet' })
    const bell = document.querySelector('.dp-bell')
    const add = document.querySelector('.top .newbtn')
    await enter()
    expect(document.querySelector('.dp-bell')).toBe(bell)
    expect(document.querySelector('.top .newbtn')).toBe(add)
    cleanup()
    openDay()
    await waitFor(() => expect(document.querySelector('.top > .dp-fs-slot > .dp-dayhead')).not.toBeNull())
    expect(full()).toBe(true)
  })

  it('другой раздел — обычный экран; назад в журнал — снова режим', async () => {
    const { router } = openDay()
    await enter()
    fetchDoc.mockResolvedValue({ kind: 'page', node: node('settings_clinic', SETTINGS) })
    await act(async () => { await router.navigate('/admin/settings/clinic') })
    await waitFor(() => expect(router.state.location.pathname).toBe('/admin/settings/clinic'))
    expect(full()).toBe(false)
    expect((document.querySelector('aside.side') as HTMLElement).classList.contains('side-full')).toBe(false)
    fetchDoc.mockResolvedValue({ kind: 'page', node: node('schedule_all', SHELL) })
    await act(async () => { await router.navigate('/admin/all?date=2026-09-23') })
    await waitFor(() => expect(document.querySelector('.top > .dp-fs-slot > .dp-dayhead')).not.toBeNull())
    expect(full()).toBe(true)
  })

  it('режим — того, кто его включил: у другого человека обычный экран', async () => {
    openDay()
    await enter()
    cleanup()
    openDay({ ...SHELL, identity: ANA })
    await screen.findByRole('button', { name: 'Ecran complet' })
    expect(full()).toBe(false)
  })

  it('«Ieșire din cont» снимает режим: тот же человек после PIN — обычный экран', async () => {
    post.mockResolvedValue({ data: null, code: '', text: '', tone: 'ok' })
    const PIN: ShellModel = { ...SHELL, entry: { pin: true, pin_max: 8, backdrop: '' } }
    openDay(PIN)
    await enter()
    await act(async () => { fireEvent.click(screen.getByTitle('Ieșire din cont')) })
    expect(await screen.findByLabelText('PIN')).toBeTruthy()
    expect(sessionStorage.getItem('dp_full')).toBeNull()
  })

  it('окно 1000 px и уже — кнопки нет, и записанный режим не включается', async () => {
    openDay()
    await enter()
    cleanup()
    window.innerWidth = 1000
    openDay()
    await waitFor(() => expect(document.querySelector('.dp-dayhead')).not.toBeNull())
    expect(inBtn()).toBeNull()
    expect(full()).toBe(false)
    /* окно расширили — режим вернулся сам */
    act(() => { window.innerWidth = 1366; window.dispatchEvent(new Event('resize')) })
    expect(full()).toBe(true)
  })

  it('кнопка есть у каждой роли', async () => {
    for (const who of [ION, ANA, MEDIC]) {
      openDay({ ...SHELL, identity: who })
      expect(await screen.findByRole('button', { name: 'Ecran complet' })).toBeTruthy()
      cleanup()
    }
  })

  it('вне дня журнала кнопки нет и режим не включается', async () => {
    sessionStorage.setItem('dp_full', `${ION?.role}:${ION?.name}`)
    get.mockReturnValue(new Promise(() => {}))
    const router = createMemoryRouter(appRoutes(), { initialEntries: ['/admin/settings/clinic'],
      hydrationData: appHydration(node('settings_clinic', SETTINGS)) })
    render(<App router={router} />)
    expect(full()).toBe(false)
    expect(inBtn()).toBeNull()
  })
})
