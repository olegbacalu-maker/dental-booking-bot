import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ShellModel } from '../../layouts/shell'
import { ApiError } from '../../types/api'
import { dateWords, whereLabel, type NoutEntry, type NoutModel } from './noutati'
import { UpdateNotes } from './UpdateNotes'
import { FIRST_MS, WAIT_MS, WhatsNewHost } from './WhatsNew'

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => ({
  ...await importOriginal<typeof import('../../services/api')>(), api: { get, post },
}))

const NAV = [
  { key: 'dash', href: '/admin', icon: 'nav-dash', label: 'Panou' },
  { key: 'prog', href: '/admin/all', icon: 'nav-prog', label: 'Programări' },
  { key: 'pat', href: '/admin/search', icon: 'nav-pat', label: 'Pacienți' },
  { key: 'set', href: '/admin/settings', icon: 'nav-set', label: 'Setări' },
]

const SHELL = {
  identity: { name: 'Ion', role: 'director', role_label: 'Director', initials: 'I',
    can: { money: true, settings: true, doctors: true, schedule_all: true }, doctor: '' },
  nav: { active: 'set', items: NAV, sync: [] },
} as unknown as ShellModel

const item = (title: string, where = '/admin/all', icon = 'cal') => ({ icon, title, text: `Despre ${title}.`, where })
const V31: NoutEntry = { version: '2.31.0', date: '2026-12-18', main: 'Ecran complet și grupuri de medici',
  items: [item('Ecran complet', '/admin/all?full=1', 'full-in'), item('Grupuri de medici', '/admin/medici', 'users')] }
const V30: NoutEntry = { version: '2.30.0', date: '2026-12-13', main: 'Fereastra programării în două coloane',
  items: [item('Două coloane'), item('Cine a anulat', '/admin/search', 'pat')] }

const ok = <T,>(data: T) => Promise.resolve({ data, code: '', text: '', tone: 'ok' as const })
const model = (over: Partial<NoutModel> = {}): NoutModel =>
  ({ version: '2.31.0', show: true, unseen: [V31], more: 0, ...over })

function serve(first: NoutModel, history: NoutEntry[] = [V31, V30]) {
  get.mockImplementation((path: string) => ok(path === '/noutati?all=1'
    ? { ...first, show: false, history } : first))
  post.mockImplementation(() => ok({ ...first, show: false, unseen: [] }))
}

const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms) })

/** Ответ движка приходит до отсчёта: иначе поддельные часы прыгнут раньше, чем окно начнёт ждать. */
async function mount(m: ShellModel = SHELL) {
  const router = createMemoryRouter([{ path: '*', element: <WhatsNewHost m={m} /> }],
    { initialEntries: ['/admin/settings'] })
  render(<RouterProvider router={router} />)
  await wait(0)
  return router
}
const win = () => document.querySelector('dialog.dp-nou')
const shown = () => win()?.hasAttribute('open') ?? false
const close = (d: Element | null) => { act(() => { d?.dispatchEvent(new Event('close')) }) }

beforeEach(() => { vi.useFakeTimers() })
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  get.mockReset()
  post.mockReset()
  document.body.innerHTML = ''
})

describe('окно «Ce e nou» после обновления', () => {
  it('встаёт само, когда экран встал: версия в заголовке, пункты со значком и «где» — именем раздела меню', async () => {
    serve(model())
    await mount()
    await wait(FIRST_MS - 100)
    expect(win()).toBeNull()
    await wait(200)
    const d = screen.getByRole('dialog', { name: 'Ce e nou în DentPilot 2.31.0' })
    expect(shown()).toBe(true)
    expect(within(d).getByText(/Programul a trecut la versiunea 2\.31\.0\. Ce s-a schimbat/)).toBeTruthy()
    expect([...d.querySelectorAll('.dp-nou-it b')].map((b) => b.textContent)).toEqual(['Ecran complet', 'Grupuri de medici'])
    expect(d.querySelectorAll('.dp-nou-ico svg')).toHaveLength(2)
    /* «Medici» в меню этого человека нет — ссылки «где» нет, пункт остаётся */
    const links = within(d).getAllByRole('link')
    expect(links.map((a) => [a.textContent?.trim(), a.getAttribute('href')])).toEqual([['Programări', '/admin/all?full=1']])
    expect(d.querySelector('h3')).toBeNull()
    expect(document.activeElement).toBe(within(d).getByRole('button', { name: 'Am înțeles' }))
  })

  it('без вошедшего (ключ сервера, демо) не спрашивает и не встаёт', async () => {
    serve(model())
    await mount({ ...SHELL, identity: null })
    await wait(FIRST_MS * 3)
    expect(get).not.toHaveBeenCalled()
    expect(win()).toBeNull()
  })

  it('нечего показать или движок не ответил — окна нет', async () => {
    serve(model({ show: false, unseen: [] }))
    await mount()
    await wait(FIRST_MS * 2)
    expect(win()).toBeNull()
    cleanup()
    get.mockImplementation(() => Promise.reject(new ApiError({ kind: 'network', detail: '' }, 'x')))
    await mount()
    await wait(FIRST_MS * 2)
    expect(win()).toBeNull()
  })

  it('не поверх окна визита, «Ecran complet», меню, раскрытого выбора и поля ввода — ждёт, пока закроются', async () => {
    serve(model())
    const visit = document.createElement('dialog')
    visit.setAttribute('open', '')
    document.body.append(visit)
    await mount()
    await wait(FIRST_MS + WAIT_MS * 3)
    expect(win()).toBeNull()

    visit.remove()
    const full = Object.assign(document.createElement('div'), { className: 'main dp-full' })
    document.body.append(full)
    await wait(WAIT_MS * 2)
    expect(win()).toBeNull()

    full.remove()
    const pick = document.createElement('button')
    pick.setAttribute('aria-haspopup', 'dialog')
    pick.setAttribute('aria-expanded', 'true')
    document.body.append(pick)
    await wait(WAIT_MS * 2)
    expect(win()).toBeNull()

    pick.remove()
    const field = document.createElement('input')
    document.body.append(field)
    field.focus()
    await wait(WAIT_MS * 2)
    expect(win()).toBeNull()

    field.blur()
    await wait(WAIT_MS + 10)
    expect(shown()).toBe(true)
  })

  it('раскрытая секция без всплывающего (группа врачей, шаблон) окну не мешает', async () => {
    serve(model())
    const section = document.createElement('button')
    section.setAttribute('aria-expanded', 'true')
    document.body.append(section)
    await mount()
    await wait(FIRST_MS + 10)
    expect(shown()).toBe(true)
  })

  it('«Am înțeles» — отметка версии программы, окно уходит и больше не встаёт', async () => {
    serve(model())
    await mount()
    await wait(FIRST_MS + 10)
    fireEvent.click(screen.getByRole('button', { name: 'Am înțeles' }))
    expect(post).toHaveBeenCalledWith('/noutati/seen', { version: '2.31.0' })
    expect(win()).toBeNull()
    await wait(FIRST_MS * 3)
    expect(win()).toBeNull()
    expect(post).toHaveBeenCalledTimes(1)
  })

  it('Esc и крестик — тоже «увидел»: окно приходит один раз, а не до кнопки', async () => {
    serve(model())
    await mount()
    await wait(FIRST_MS + 10)
    close(win())
    expect(post).toHaveBeenCalledTimes(1)
    cleanup()
    post.mockClear()
    await mount()
    await wait(FIRST_MS + 10)
    fireEvent.click(screen.getByRole('button', { name: 'Închide' }))
    expect(post).toHaveBeenCalledWith('/noutati/seen', { version: '2.31.0' })
    expect(win()).toBeNull()
  })

  it('пропущено несколько версий — одно окно, пункты по версиям, остаток числом', async () => {
    serve(model({ unseen: [V31, V30], more: 2 }))
    await mount()
    await wait(FIRST_MS + 10)
    const d = win() as HTMLElement
    expect(within(d).getByText(/Cel mai important din ultimele 2 versiuni:/)).toBeTruthy()
    expect([...d.querySelectorAll('.dp-nou-ver')].map((h) => h.textContent))
      .toEqual(['2.31.0 · 18 decembrie 2026', '2.30.0 · 13 decembrie 2026'])
    expect(within(d).getByText('Și încă 2 schimbări — în «Toate versiunile».')).toBeTruthy()
  })

  it('щелчок по «где» ведёт роутером на экран и закрывает окно с отметкой', async () => {
    serve(model())
    const router = await mount()
    await wait(FIRST_MS + 10)
    fireEvent.click(screen.getByRole('link', { name: 'Programări' }))
    await wait(10)
    expect(router.state.location.pathname).toBe('/admin/all')
    expect(router.state.location.search).toBe('?full=1')
    expect(post).toHaveBeenCalledWith('/noutati/seen', { version: '2.31.0' })
    expect(win()).toBeNull()
  })

  it('«Toate versiunile» — отметка и то же окно с историей: версии слева, нынешняя — «instalată»', async () => {
    serve(model())
    await mount()
    await wait(FIRST_MS + 10)
    fireEvent.click(screen.getByRole('button', { name: /Toate versiunile/ }))
    expect(post).toHaveBeenCalledTimes(1)
    await wait(10)
    const d = screen.getByRole('dialog', { name: 'Ce e nou în DentPilot' })
    expect(d.classList.contains('all')).toBe(true)
    expect(document.activeElement).toBe(within(d).getAllByRole('button', { name: 'Închide' }).at(-1))
    expect(get).toHaveBeenLastCalledWith('/noutati?all=1', expect.anything())
    const rows = [...d.querySelectorAll('.dp-nou-side button')]
    expect(rows.map((b) => b.textContent)).toEqual(['2.31.0instalată18 decembrie 2026', '2.30.013 decembrie 2026'])
    const pane = within(d).getByRole('region', { name: 'Versiunea 2.31.0' })
    expect(within(pane).getByText('18 decembrie 2026 · Ecran complet și grupuri de medici')).toBeTruthy()
    fireEvent.keyDown(rows[0] as HTMLElement, { key: 'ArrowDown' })
    expect(within(d).getByRole('region', { name: 'Versiunea 2.30.0' })).toBeTruthy()
    expect(document.activeElement).toBe(rows[1])
    fireEvent.click(rows[0] as HTMLElement)
    expect(within(d).getByRole('region', { name: 'Versiunea 2.31.0' })).toBeTruthy()
    fireEvent.click(within(d).getAllByRole('button', { name: 'Închide' }).at(-1) as HTMLElement)
    expect(win()).toBeNull()
    expect(post).toHaveBeenCalledTimes(1)
  })
})

describe('слова и подписи', () => {
  it('дата словами; не дата — как есть', () => {
    expect(dateWords('2026-01-05')).toBe('5 ianuarie 2026')
    expect(dateWords('2026-13-05')).toBe('2026-13-05')
    expect(dateWords('')).toBe('')
  })

  it('«где» — самый длинный раздел меню; панель подходит только сама себе', () => {
    const nav = { items: [...NAV, { key: 'sms', href: '/admin/settings/sms', icon: 'nav-sms', label: 'SMS' }], sync: [] }
    expect(whereLabel('/admin/settings/sms?tab=x', nav)).toBe('SMS')
    expect(whereLabel('/admin/settings/aspect', nav)).toBe('Setări')
    expect(whereLabel('/admin', nav)).toBe('Panou')
    expect(whereLabel('/admin/medici', nav)).toBe('')
    expect(whereLabel('/admin/allx', nav)).toBe('')
  })
})

describe('«Ce aduce X» в «Stare sistem»', () => {
  const notes = { main: 'Ecran complet, medicii pe ecran', items: Array.from({ length: 8 }, (_, i) => ({ title: `P${i}`, text: `t${i}` })) }

  it('пять пунктов сразу, остальные кнопкой; номер без «v»', () => {
    vi.useRealTimers()
    render(<UpdateNotes notes={notes} latest="v2.32.0" />)
    expect(screen.getByText('Ce aduce versiunea 2.32.0')).toBeTruthy()
    expect(document.querySelectorAll('.dp-nou-notes li')).toHaveLength(5)
    fireEvent.click(screen.getByRole('button', { name: /Toate cele 8 noutăți/ }))
    expect(document.querySelectorAll('.dp-nou-notes li')).toHaveLength(8)
    fireEvent.click(screen.getByRole('button', { name: /Mai puține/ }))
    expect(document.querySelectorAll('.dp-nou-notes li')).toHaveLength(5)
  })

  it('без пунктов — одно главное, кнопки нет', () => {
    vi.useRealTimers()
    render(<UpdateNotes notes={{ main: 'Doar atât', items: [] }} latest="2.32.0" />)
    expect(screen.getByText('Doar atât')).toBeTruthy()
    expect(document.querySelector('.dp-nou-notes ul')).toBeNull()
    expect(screen.queryByRole('button')).toBeNull()
  })
})
