import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'
import { App, appHydration, appRoutes, type MountNode } from '../../app/App'
import { installShellBridge, type DpShell } from '../../app/bridge'
import type { MenuItem } from '../../app/commands'
import type { ShellModel } from '../../layouts/shell'
import type { ApiResult } from '../../services/api'
import { ApiError } from '../../types/api'
import type { VisitPage } from '../visits/visits'
import type { DayForm } from './day'

/* «Programare nouă» вне дня журнала: окно поверх экрана, где стоишь, без перехода; экран под ним
   не перечитывается, после записи — плашка со ссылкой в журнал. Окно дня журнала — DayScreen.test. */

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post }, loginUrl: () => '/admin/login?next=x' }
})
const { fetchDoc } = vi.hoisted(() => ({ fetchDoc: vi.fn() }))
vi.mock('../../services/doc', () => ({ fetchDoc }))
const { leave } = vi.hoisted(() => ({ leave: vi.fn() }))
vi.mock('../../hooks/useLoad', async (importOriginal) => ({
  ...await importOriginal<typeof import('../../hooks/useLoad')>(),
  defaultNavigate: leave,
}))

/* Фиша — заглушкой с полем ввода: проверяется ОБОЛОЧКА, а не фиша. `createElement`, не JSX:
   фабрика подмены исполняется раньше импортов файла. */
const { fisaLoad, mounts } = vi.hoisted(() => ({ fisaLoad: vi.fn(), mounts: { n: 0 } }))
vi.mock('../patients/card/PatientCardScreen', async () => {
  const { createElement, useEffect, useState } = await import('react')
  function PatientCardScreen() {
    const [text, setText] = useState('')
    useEffect(() => { mounts.n += 1 }, [])
    return createElement('section', { className: 'dp-react-root' },
      createElement('textarea', { 'aria-label': 'Notă fișă', value: text,
        onChange: (e: { target: { value: string } }) => setText(e.target.value) }))
  }
  return { PatientCardScreen, loadPatientCard: { load: fisaLoad } }
})

const ok = <T,>(data: T, code = '', text = '', tone: 'ok' | 'warn' = 'ok'): ApiResult<T> =>
  ({ data, code, text, tone })

const TODAY = '2026-10-22'
const OPENING = '/schedule/day?screen=new_appt'
const FORM: DayForm = {
  doctors: [{ id: 'd2', name: 'Dr. Activ Doi', spec: '' }, { id: 'd3', name: 'Dr. Activ Trei', spec: '' }],
  times: { d2: ['09:00', '10:00'], d3: ['10:00'] },
  hours: ['09:00', '10:00'],
  services: [{ id: 'consult', label: 'Consultație' }],
  doctor: 'd2', time: '09:30', birth_max: TODAY,
}

const VPAGE: VisitPage = {
  appt: { id: 3, when: '22.10.2026 09:30', patient_id: 5, patient: 'Pin Test', service: 'Consultație',
    doctor: 'Dr. Activ Doi', status: 'confirmed', status_label: 'confirmată', comment: '', tpl: false },
  record: null, editable: true, note: '',
  fields: [{ id: 'acuze', label: 'Acuze / motivul prezentării', rows: 2, placeholder: '' }],
  templates: [], plan: { linked: [], open: [] },
  back: '/admin/patient/5',
}

const SHELL: ShellModel = {
  identity: { name: 'Ana Recepție', role: 'receptie', role_label: 'Recepție', initials: 'AR',
    can: { money: false, settings: false, doctors: true, schedule_all: true }, doctor: '' },
  clinic: { name: 'Clinica Test', mark: '', logo_topbar: '', logo: '' },
  runtime: { version: '9.9.9', tz: 'Europe/Chisinau' },
  about: { data: '', license_until: '' },
  entry: { pin: true, pin_max: 8, backdrop: '' },
  nav: { active: 'pat', items: [
    { key: 'dash', href: '/admin', icon: 'home', label: 'Panoul principal' },
    { key: 'prog', href: '/admin/all', icon: 'cal', label: 'Programări' },
    { key: 'pat', href: '/admin/search', icon: 'pat', label: 'Pacienți' },
  ], sync: [] },
  signals: {
    license: { shown: false, html: '' }, tamper: { shown: false, html: '' },
    split: { shown: false, html: '' }, slot: { shown: false, html: '' },
    setup: { shown: false, html: '' }, demo: { shown: false, html: '' },
    backup: { shown: false, html: '' },
  },
  frame: {
    title: 'Pacienți', sub: '', crumbs: [], rail: false, msg: '',
    site: { href: 'https://dentpilot.md', mark: '' },
    feedback: { email: 'x@y.md', href: 'mailto:x@y.md' }, today: '2026-10-21',
  },
}

const OFFLINE = new ApiError({ kind: 'network', detail: 'test' }, 'offline')

/** Сервер: форма окна — день БЕЗ даты (его выбирает сервер), дневник визита;
 *  остальное — отказ сети (экран с плашкой — законный конец перехода). */
function serve() {
  fisaLoad.mockResolvedValue(ok({}))
  get.mockImplementation((path: string) => {
    if (path === OPENING) return Promise.resolve(ok({ date: TODAY, form: FORM }))
    if (path.startsWith('/visits/3')) return Promise.resolve(ok(VPAGE))
    return Promise.reject(OFFLINE)
  })
}

const node = (name: string): MountNode => ({ screen: name, params: {}, shell: SHELL })

let dispose: () => void = () => {}

function open(url: string, name: string, { shell = false } = {}) {
  const router = createMemoryRouter(appRoutes(), { initialEntries: [url], hydrationData: appHydration(node(name)) })
  if (shell) window.dpShell = { v: 1, version: '0.1.0', send: vi.fn() } satisfies DpShell
  dispose = installShellBridge(router, SHELL)
  return { router, ...render(<App router={router} />) }
}

const here = (r: ReturnType<typeof open>['router']) =>
  r.state.location.pathname + r.state.location.search + r.state.location.hash
const addDialog = () => document.querySelector('dialog.dp-adddlg') as HTMLDialogElement | null
const newBtn = () => screen.getByText('Programare nouă', { selector: '.nb-t' }).closest('a') as HTMLAnchorElement
const fisaNote = () => screen.getByLabelText('Notă fișă') as HTMLTextAreaElement

/** Фиша открыта, заметка в поле набрана. */
async function onFisa(opts: { shell?: boolean } = {}) {
  serve()
  const r = open('/admin/patient/5?tab=date', 'patient_card', opts)
  fireEvent.change(await screen.findByLabelText('Notă fișă'), { target: { value: 'Dr. Doi: carie 26, revine joi' } })
  return r
}

async function fillAndSend() {
  const d = addDialog() as HTMLDialogElement
  fireEvent.change(d.querySelector('input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement,
    { target: { value: 'Maria Al Doilea' } })
  fireEvent.change(d.querySelector('input[placeholder="Telefon"]') as HTMLInputElement,
    { target: { value: '069111222' } })
  await act(async () => { fireEvent.submit(d.querySelector('form') as HTMLFormElement) })
}

beforeAll(() => { window.scrollTo = vi.fn() as unknown as typeof window.scrollTo })

afterEach(() => {
  cleanup()
  dispose()
  delete window.dpShell
  get.mockReset()
  post.mockReset()
  fetchDoc.mockReset()
  fisaLoad.mockReset()
  leave.mockReset()
  mounts.n = 0
  vi.restoreAllMocks()
})

describe('«Programare nouă» с фиши — окно на месте', () => {
  it('окно открывается без перехода: адрес, документ и фиша те же, ввод цел, пациента в окне нет', async () => {
    const { router } = await onFisa()
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    expect(here(router)).toBe('/admin/patient/5?tab=date')
    expect(fetchDoc).not.toHaveBeenCalled()
    expect(fisaLoad).toHaveBeenCalledTimes(1)
    expect(mounts.n).toBe(1)
    expect(fisaNote().value).toBe('Dr. Doi: carie 26, revine joi')
    /* форма — день БЕЗ даты: его выбирает сервер, не модель шапки */
    expect(get).toHaveBeenCalledWith(OPENING, expect.anything())
    const d = addDialog() as HTMLDialogElement
    expect((d.querySelector('input[type=date]') as HTMLInputElement).value).toBe(TODAY)
    expect((d.querySelector('input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement).value).toBe('')
    expect((d.querySelector('input[placeholder="Telefon"]') as HTMLInputElement).value).toBe('')
  })

  it('окно стоит в своём `.dp-react-root`: стили окон записи привязаны к этому контейнеру', async () => {
    await onFisa()
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    const d = addDialog() as HTMLDialogElement
    expect(d.querySelectorAll('.dp-minpick .mp').length).toBeGreaterThan(0)
    const box = d.closest('.dp-react-root')
    expect(box).not.toBeNull()
    /* стенды читают экран первым `.dp-react-root` документа: контейнер окна — не он и не внутри него */
    expect(document.querySelector('.dp-react-root')).toBe(fisaNote().closest('.dp-react-root'))
    expect(box).not.toBe(fisaNote().closest('.dp-react-root'))
    fireEvent.click(screen.getByRole('button', { name: 'Închide' }))
    await waitFor(() => expect(addDialog()).toBeNull())
    expect(document.querySelectorAll('.dp-react-root').length).toBe(1)
  })

  it('шапка окна оболочки показывает выбранное время и меняется на минуте', async () => {
    await onFisa()
    get.mockImplementation((path: string) => path === OPENING
      ? Promise.resolve(ok({ date: TODAY, form: { ...FORM, services: [{ id: 'consult', label: 'Consultație', dur: 30 }] } }))
      : Promise.reject(OFFLINE))
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    const d = addDialog() as HTMLDialogElement
    const when = () => d.querySelector('.dp-when')?.textContent?.replace(/\s+/g, ' ').trim() ?? ''
    expect(d.closest('.dp-react-root')?.contains(d.querySelector('.dp-when'))).toBe(true)
    expect(when()).toBe('joi, 22.10 · 09:30–10:00')
    fireEvent.click(screen.getByRole('button', { name: '09:45' }))
    expect(when()).toBe('joi, 22.10 · 09:45–10:15')
  })

  describe('вечером сервер отвечает днём вперёд', () => {
    const NEXT = '2026-10-23'
    const EVENING: DayForm = { ...FORM, times: { d2: ['07:00', '08:00'], d3: ['10:00', '11:00'] }, time: '',
      now: `${TODAY}T21:30:00` }

    async function atNight() {
      const r = await onFisa()
      get.mockImplementation((path: string) => {
        if (path === OPENING) return Promise.resolve(ok({ date: NEXT, form: EVENING }))
        if (path === `/schedule/day?date=${TODAY}`) return Promise.resolve(ok({ date: TODAY, form: EVENING }))
        return Promise.reject(OFFLINE)
      })
      get.mockClear()
      return r
    }
    const days = () => get.mock.calls.map((c) => String(c[0])).filter((p) => p.startsWith('/schedule/day'))
    const part = (css: string) => addDialog()?.querySelector(css) as HTMLInputElement | HTMLSelectElement
    /** День, час и строка окна — вместе: разойтись им нельзя ни на одном кадре. */
    const stands = () => [part('input[type=date]').value, part('.dp-hourpick select').value,
      addDialog()?.querySelector('.dp-when')?.textContent?.replace(/\s+/g, ' ').trim().slice(0, 19)]

    it('день, час и строка верны с первого кадра, запрос один', async () => {
      await atNight()
      const frames: unknown[] = []
      const eye = new MutationObserver(() => { if (addDialog()) frames.push(stands()) })
      eye.observe(document.body, { childList: true, subtree: true, attributes: true, characterData: true })
      fireEvent.click(newBtn())
      await waitFor(() => expect(addDialog()?.open).toBe(true))
      await act(async () => {})
      eye.disconnect()
      const first = [NEXT, '07:00', 'vineri, 23.10 · 07:']
      expect(stands()).toEqual(first)
      expect(frames.length).toBeGreaterThan(0)
      expect(new Set(frames.map((x) => JSON.stringify(x)))).toEqual(new Set([JSON.stringify(first)]))
      expect(days()).toEqual([OPENING])
    })

    it('смена врача день не двигает; день, выбранный человеком, остаётся', async () => {
      await atNight()
      fireEvent.click(newBtn())
      await waitFor(() => expect(addDialog()?.open).toBe(true))
      const doctor = screen.getByLabelText('Medic')
      fireEvent.change(doctor, { target: { value: 'd3' } })
      expect(stands().slice(0, 2)).toEqual([NEXT, '10:00'])
      await act(async () => { fireEvent.change(part('input[type=date]'), { target: { value: TODAY } }) })
      expect(stands().slice(0, 2)).toEqual([TODAY, '10:00'])
      await act(async () => { fireEvent.change(doctor, { target: { value: 'd2' } }) })
      expect(stands().slice(0, 2)).toEqual([TODAY, '07:00'])
      expect(days()).toEqual([OPENING, `/schedule/day?date=${TODAY}`])
    })

    it('запись и ссылка «Vezi în jurnal» — на день окна', async () => {
      await atNight()
      post.mockResolvedValue(ok(undefined, 'ok', 'Programare adăugată'))
      fireEvent.click(newBtn())
      await waitFor(() => expect(addDialog()?.open).toBe(true))
      await fillAndSend()
      expect(post.mock.calls[0]).toEqual(['/schedule/appointments?screen=new_appt',
        expect.objectContaining({ date: NEXT, time: '07:00', doctor: 'd2' })])
      expect((await screen.findByRole('link', { name: 'Vezi în jurnal ›' })).getAttribute('href'))
        .toBe(`/admin/all?date=${NEXT}`)
    })
  })

  it('запись: без состояния (`screen=new_appt`), окно закрыто, плашка со ссылкой в журнал; фиша не тронута', async () => {
    const { router } = await onFisa()
    post.mockResolvedValue(ok(undefined, 'ok', 'Programare adăugată'))
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    await fillAndSend()
    expect(post).toHaveBeenCalledWith('/schedule/appointments?screen=new_appt', {
      date: TODAY, time: '09:30', doctor: 'd2', service: 'consult', name: 'Maria Al Doilea',
      phone: '069111222', nophone: false, birth: '',
    })
    await waitFor(() => expect(addDialog()).toBeNull())
    const toast = document.querySelector('.toastbox') as HTMLElement
    expect(toast.textContent).toContain('Programare adăugată')
    const link = screen.getByRole('link', { name: 'Vezi în jurnal ›' })
    expect(link.getAttribute('href')).toBe(`/admin/all?date=${TODAY}`)
    expect(here(router)).toBe('/admin/patient/5?tab=date')
    expect(fisaLoad).toHaveBeenCalledTimes(1)
    expect(mounts.n).toBe(1)
    expect(fisaNote().value).toBe('Dr. Doi: carie 26, revine joi')
    /* ссылка — переход роутером, плашка уходит вместе с ним */
    fetchDoc.mockResolvedValue({ kind: 'page', node: node('schedule_all') })
    await act(async () => { fireEvent.click(link) })
    await waitFor(() => expect(here(router)).toBe(`/admin/all?date=${TODAY}`))
    expect(document.querySelector('.toastbox')).toBeNull()
    expect(leave).not.toHaveBeenCalled()
  })

  it('журнал показывает не всех врачей: ссылка плашки добавляет в показ врача записи, сама запись — нет', async () => {
    localStorage.setItem('dp_docs', '["d3","d4"]')
    try {
      await onFisa()
      get.mockImplementation((path: string) => path === OPENING
        ? Promise.resolve(ok({ date: TODAY, form: { ...FORM, doctors: [...FORM.doctors, { id: 'd4', name: 'Dr. Activ Patru', spec: '' }] } }))
        : Promise.reject(OFFLINE))
      post.mockResolvedValue(ok(undefined, 'ok', 'Programare adăugată'))
      fireEvent.click(newBtn())
      await waitFor(() => expect(addDialog()?.open).toBe(true))
      await fillAndSend()
      const link = await screen.findByRole('link', { name: 'Vezi în jurnal ›' })
      expect(localStorage.getItem('dp_docs')).toBe('["d3","d4"]')
      fetchDoc.mockResolvedValue({ kind: 'page', node: node('schedule_all') })
      await act(async () => { fireEvent.click(link) })
      expect(localStorage.getItem('dp_docs')).toBeNull()
    } finally {
      localStorage.removeItem('dp_docs')
    }
  })

  it('предупреждение сервера (`ok_other`) — его словом и тоном: висит, пока не закроют', async () => {
    await onFisa()
    post.mockResolvedValue(ok(undefined, 'ok_other', 'Programare adăugată — dar la fișa unui pacient', 'warn'))
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    await fillAndSend()
    const toast = await waitFor(() => document.querySelector('.toastbox[data-kind=warn]') as HTMLElement)
    expect(toast.textContent).toContain('la fișa unui pacient')
    expect(screen.getByRole('link', { name: 'Vezi în jurnal ›' })).toBeTruthy()
  })

  it('низ окна не прокручивается с полями: кнопка вне формы записывает, слово отказа — рядом с ней', async () => {
    await onFisa()
    post.mockRejectedValue(new ApiError(
      { kind: 'conflict', code: 'conflict', text: 'Intervalul este deja ocupat la acest medic' }, 'c'))
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    const d = addDialog() as HTMLDialogElement
    const go = within(d).getByRole('button', { name: 'Adaugă programarea' }) as HTMLButtonElement
    expect(go.closest('form')).toBeNull()
    expect(go.form).toBe(d.querySelector('form'))
    fireEvent.change(d.querySelector('input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement,
      { target: { value: 'Maria Al Doilea' } })
    fireEvent.change(d.querySelector('input[placeholder="Telefon"]') as HTMLInputElement, { target: { value: '069111222' } })
    await act(async () => { fireEvent.click(go) })
    expect(post).toHaveBeenCalledTimes(1)
    expect(d.querySelector('[role=alert]')?.parentElement).toBe(go.parentElement)
  })

  it('отказ — словом сервера В ОКНЕ: окно открыто, набранное цело, плашки нет', async () => {
    await onFisa()
    post.mockRejectedValue(new ApiError(
      { kind: 'conflict', code: 'conflict', text: 'Intervalul este deja ocupat la acest medic' }, 'c'))
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    await fillAndSend()
    const d = addDialog() as HTMLDialogElement
    expect(d.open).toBe(true)
    expect(d.querySelector('[role=alert]')?.textContent).toBe('Intervalul este deja ocupat la acest medic')
    expect((d.querySelector('input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement).value).toBe('Maria Al Doilea')
    expect(document.querySelector('.toastbox')).toBeNull()
  })

  it('«Închide» закрывает окно; следующее открытие — с чистого листа', async () => {
    await onFisa()
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    fireEvent.change((addDialog() as HTMLDialogElement).querySelector('input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement,
      { target: { value: 'Ciornă' } })
    fireEvent.click(screen.getByRole('button', { name: 'Închide' }))
    await waitFor(() => expect(addDialog()).toBeNull())
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    expect(((addDialog() as HTMLDialogElement).querySelector('input[placeholder="Nume, telefon sau nr. fișei"]') as HTMLInputElement).value).toBe('')
    expect(fisaNote().value).toBe('Dr. Doi: carie 26, revine joi')
  })

  it('форма не пришла — плашка отказа, окна нет; 401 — на вход', async () => {
    serve()
    get.mockImplementation(() => Promise.reject(OFFLINE))
    fisaLoad.mockResolvedValue(ok({}))
    open('/admin/patient/5', 'patient_card')
    await screen.findByLabelText('Notă fișă')
    fireEvent.click(newBtn())
    await waitFor(() => expect(document.querySelector('.toastbox[data-kind=err]')).not.toBeNull())
    expect(addDialog()).toBeNull()
    get.mockImplementation(() => Promise.reject(new ApiError({ kind: 'unauthenticated' }, '')))
    fireEvent.click(newBtn())
    await waitFor(() => expect(leave).toHaveBeenCalledWith('/admin/login?next=x'))
  })
})

describe('настоящий экран под окном — дневник визита', () => {
  it('записи врача в поле целы, дневник не перечитан', async () => {
    serve()
    const { router } = open('/admin/visit/3?back=%2Fadmin%2Fpatient%2F5', 'visit')
    const acuze = await screen.findByLabelText('Acuze / motivul prezentării') as HTMLTextAreaElement
    fireEvent.change(acuze, { target: { value: 'Durere la rece, 26' } })
    const visitGets = () => get.mock.calls.filter(([p]) => String(p).startsWith('/visits/3')).length
    expect(visitGets()).toBe(1)
    post.mockResolvedValue(ok(undefined, 'ok', 'Programare adăugată'))
    fireEvent.click(newBtn())
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    await fillAndSend()
    await screen.findByRole('link', { name: 'Vezi în jurnal ›' })
    expect(here(router)).toBe('/admin/visit/3?back=%2Fadmin%2Fpatient%2F5')
    expect(visitGets()).toBe(1)
    expect((screen.getByLabelText('Acuze / motivul prezentării') as HTMLTextAreaElement).value).toBe('Durere la rece, 26')
  })
})

describe('Ctrl+N и меню окна Tauri — туда же', () => {
  it('Ctrl+N (и при русской раскладке) открывает то же окно без перехода', async () => {
    const { router } = await onFisa({ shell: true })
    let free = true
    await act(async () => { free = fireEvent.keyDown(document.body, { code: 'KeyN', key: 'т', ctrlKey: true }) })
    expect(free).toBe(false)
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    expect(here(router)).toBe('/admin/patient/5?tab=date')
    expect(fetchDoc).not.toHaveBeenCalled()
    expect(fisaNote().value).toBe('Dr. Doi: carie 26, revine joi')
  })

  it('пункт «Programare nouă…» заявлен кнопкой шапки и открывает то же окно', async () => {
    const { router } = await onFisa({ shell: true })
    const item = () => window.dpMenu?.('file').items
      .find((e): e is MenuItem => !('sep' in e) && e.id === 'act:newAppt')
    await waitFor(() => expect(item()?.enabled).toBe(true))
    act(() => { expect(window.dpRun?.('act:newAppt')).toBe(true) })
    await waitFor(() => expect(addDialog()?.open).toBe(true))
    expect(here(router)).toBe('/admin/patient/5?tab=date')
    expect(fisaLoad).toHaveBeenCalledTimes(1)
  })
})

describe('на дне журнала — своё окно дня', () => {
  it('кнопка и Ctrl+N ведут на окно ЭТОГО дня (`#addform`), окна оболочки нет', async () => {
    serve()
    fetchDoc.mockResolvedValue({ kind: 'page', node: node('schedule_all') })
    const { router } = open('/admin/all?date=2026-10-23', 'schedule_all', { shell: true })
    expect(newBtn().getAttribute('href')).toBe('/admin/all?date=2026-10-23#addform')
    await act(async () => { fireEvent.click(newBtn()) })
    await waitFor(() => expect(here(router)).toBe('/admin/all?date=2026-10-23#addform'))
    await act(async () => { await router.navigate('/admin/all?date=2026-10-23', { replace: true }) })
    await act(async () => { fireEvent.keyDown(document.body, { code: 'KeyN', key: 'n', ctrlKey: true }) })
    await waitFor(() => expect(here(router)).toBe('/admin/all?date=2026-10-23#addform'))
    /* форму дня берёт экран дня своим запросом; окно оболочки не спрашивало */
    expect(get).not.toHaveBeenCalledWith(OPENING, expect.anything())
  })
})
