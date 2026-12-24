import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useEffect } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { LiveResult } from '../../services/live'
import { cereriMenu, useCereriMenu } from '../cereri/live'
import type { NoticeItem, NoticeList } from './notices'

/* Колокольчик в шапке: число без сдвига соседей, панель — снимок открытия, новая строка
   ждёт щелчка по полосе, «прочитано» — точкой, опрос 204 ничего не трогает. Сеть подменена
   на уровне `notices.ts`: сам опрос и конверт держит `services/live.test`. */

const poll = vi.fn<(tag: string) => Promise<LiveResult<NoticeList>>>()
const mark = vi.fn<(what: unknown) => Promise<NoticeList | null>>()

vi.mock('./notices', async (orig) => {
  const real = await orig<typeof import('./notices')>()
  return { ...real, pollNotices: (tag: string) => poll(tag), markRead: (what: unknown) => mark(what) }
})

const { Bell } = await import('./Bell')
const { badge, when } = await import('./notices')

const row = (id: string, over: Partial<NoticeItem> = {}): NoticeItem => ({
  id, kind: 'event', icon: 'phone-off', tone: 'warn', title: `Pacient ${id} nu poate veni`,
  text: 'Vizita de joi 03.12, 11:00 · Dr. Activ Doi — a răspuns prin SMS.', at: '2026-12-02T06:00:00Z',
  open: '/admin/all?date=2026-12-03#vizita-1', act: 'Deschide vizita', tell: null, run: null, unread: true, ...over,
})
const list = (items: NoticeItem[]): NoticeList => ({
  items, unread: items.filter((x) => x.unread).length, empty: 'Aici apar versiunile noi.', foot: '«Citit» este al fiecărui om.',
})
const fresh = (d: NoticeList, tag = 't1'): LiveResult<NoticeList> =>
  ({ kind: 'ok', poll: { fresh: true, data: d, tag, version: '' } })
const same = (tag = 't1'): LiveResult<NoticeList> => ({ kind: 'ok', poll: { fresh: false, data: null, tag, version: '' } })

function mount(initial: number | null = null) {
  const router = createMemoryRouter([{ path: '*', element: <div className="top"><Bell initial={initial} tz="Europe/Chisinau" /></div> }],
    { initialEntries: ['/admin'] })
  return render(<RouterProvider router={router} />)
}

const bell = () => screen.getByRole('button', { name: 'Notificări' })
const flush = () => act(async () => { await Promise.resolve(); await Promise.resolve() })

beforeEach(() => {
  poll.mockReset()
  mark.mockReset()
})
afterEach(() => cleanup())

describe('колокольчик: число', () => {
  it('число из модели оболочки — до первого опроса; кнопка есть и при нуле', async () => {
    poll.mockReturnValue(new Promise(() => {}))
    mount(3)
    expect(bell().querySelector('.dp-bell-n')?.textContent).toBe('3')
    cleanup()
    mount(0)
    expect(bell()).toBeTruthy()
    expect(bell().querySelector('.dp-bell-n')).toBeNull()
  })

  it('от десяти — «9+»; число — кружком внутри кнопки, в ряду места не занимает', async () => {
    expect([badge(0), badge(9), badge(10), badge(12)]).toEqual(['0', '9', '9+', '9+'])
    poll.mockResolvedValue(fresh(list(Array.from({ length: 12 }, (_, i) => row(`c${i}`)))))
    mount(null)
    await flush()
    const n = bell().querySelector('.dp-bell-n')
    expect(n?.textContent).toBe('9+')
    expect(n?.parentElement).toBe(bell())
  })
})

describe('колокольчик: пункт «Cereri»', () => {
  it('едет опросом: появился, стоит на 204, ушёл вместе с полем; с выходом человека забыт', async () => {
    const seen: unknown[] = []
    const Spy = () => { const m = useCereriMenu(); useEffect(() => { seen.push(m === undefined ? '?' : m && m.item.count) }, [m]); return null }
    render(<Spy />)
    const item = { key: 'cer', href: '/admin/cereri', icon: 'nav-cer', label: 'Cereri', count: 2 }
    poll.mockResolvedValueOnce(fresh({ ...list([]), cereri: { item, stamp: 's1' } })).mockResolvedValueOnce(same())
      .mockResolvedValueOnce(fresh(list([])))
    const bellTree = mount()
    await flush()
    for (let i = 0; i < 2; i++) {
      act(() => { window.dispatchEvent(new Event('focus')) })
      await flush()
    }
    expect(poll).toHaveBeenCalledTimes(3)
    expect(seen).toEqual(['?', 2, null])
    bellTree.unmount()
    expect(seen).toEqual(['?', 2, null, '?'])
  })

  it('ответ, пришедший после выхода, пункта не возвращает', async () => {
    let answer: (r: LiveResult<NoticeList>) => void = () => undefined
    poll.mockReturnValue(new Promise((ok) => { answer = ok }))
    const bellTree = mount()
    bellTree.unmount()
    const item = { key: 'cer', href: '/admin/cereri', icon: 'nav-cer', label: 'Cereri', count: 2 }
    answer(fresh({ ...list([]), cereri: { item, stamp: 's1' } }))
    await flush()
    expect(cereriMenu()).toBeUndefined()
  })
})

describe('колокольчик: панель', () => {
  it('открытие показывает строки сервера; непрочитанная — точкой (класс), заголовок тот же узел', async () => {
    poll.mockResolvedValue(fresh(list([row('a'), row('b', { unread: false, kind: 'state', title: 'Versiune nouă DentPilot 9.9.9',
      tell: 'Spuneți directorului', act: null, open: '' })])))
    mount()
    await flush()
    fireEvent.click(bell())
    const rows = [...document.querySelectorAll('.dp-bell-row')]
    expect(rows).toHaveLength(2)
    expect(rows[0]?.classList.contains('new')).toBe(true)
    expect(rows[1]?.classList.contains('new')).toBe(false)
    expect(screen.getByText('Spuneți directorului')).toBeTruthy()
    expect(rows[1]?.querySelector('a')).toBeNull()
    expect(screen.getByText('1 necitită')).toBeTruthy()
    expect(screen.getByText('«Citit» este al fiecărui om.')).toBeTruthy()
    expect(bell().getAttribute('aria-expanded')).toBe('true')
  })

  it('новая строка при открытом списке не встаёт сама: полоса «1 notificare nouă — arată», по щелчку — наверх', async () => {
    poll.mockResolvedValueOnce(fresh(list([row('a'), row('b')])))
    mount()
    await flush()
    fireEvent.click(bell())
    const before = [...document.querySelectorAll('.dp-bell-row')].map((x) => x.getAttribute('data-id'))
    poll.mockResolvedValueOnce(fresh(list([row('n'), row('a'), row('b')]), 't2'))
    await act(async () => { window.dispatchEvent(new Event('focus')) })
    await flush()
    expect([...document.querySelectorAll('.dp-bell-row')].map((x) => x.getAttribute('data-id'))).toEqual(before)
    expect(bell().querySelector('.dp-bell-n')?.textContent).toBe('3')
    fireEvent.click(screen.getByText('1 notificare nouă — arată'))
    expect([...document.querySelectorAll('.dp-bell-row')].map((x) => x.getAttribute('data-id'))).toEqual(['n', 'a', 'b'])
    expect(screen.queryByText('1 notificare nouă — arată')).toBeNull()
  })

  it('опрос 204 — список и число не перерисовываются (мутаций 0), отпечаток уходит прежний', async () => {
    poll.mockResolvedValueOnce(fresh(list([row('a')]), 'h1'))
    mount()
    await flush()
    fireEvent.click(bell())
    const seen: MutationRecord[] = []
    const mo = new MutationObserver((m) => seen.push(...m))
    mo.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true })
    poll.mockResolvedValueOnce(same('h1'))
    await act(async () => { window.dispatchEvent(new Event('focus')) })
    await flush()
    mo.disconnect()
    expect(poll).toHaveBeenLastCalledWith('h1')
    expect(seen).toHaveLength(0)
  })

  it('«Marchează toate ca citite» — отметка всех; строки на месте, точки ушли', async () => {
    const read = list([row('a', { unread: false }), row('b', { unread: false })])
    /* сервер после отметки отвечает уже прочитанным — и опросу, что идёт за ней */
    poll.mockImplementation(async () => fresh(mark.mock.calls.length ? read : list([row('a'), row('b')])))
    mark.mockResolvedValue(read)
    mount()
    await flush()
    fireEvent.click(bell())
    await act(async () => { fireEvent.click(screen.getByText('Marchează toate ca citite')) })
    await flush()
    expect(mark).toHaveBeenCalledWith({ all: true })
    const rows = document.querySelectorAll('.dp-bell-row')
    expect(rows).toHaveLength(2)
    expect([...rows].some((x) => x.classList.contains('new'))).toBe(false)
    expect(bell().querySelector('.dp-bell-n')).toBeNull()
  })

  it('щелчок по строке — «прочитано» этой строки; открытие списка само не читает', async () => {
    poll.mockResolvedValue(fresh(list([row('a'), row('b')])))
    mark.mockResolvedValue(list([row('a', { unread: false }), row('b')]))
    mount()
    await flush()
    fireEvent.click(bell())
    expect(mark).not.toHaveBeenCalled()
    await act(async () => { fireEvent.click(document.querySelector('.dp-bell-row .dp-bell-s') as Element) })
    expect(mark).toHaveBeenCalledWith({ ids: ['a'] })
  })

  it('просьба места (Premium): значок, слова и кнопка «Deschide locurile» — как прислал сервер', async () => {
    poll.mockResolvedValue(fresh(list([row('want:7', { icon: 'chat', tone: 'brand', title: 'Popescu Ana vrea locul de joi 03.12, 14:00',
      text: 'A cerut prin SMS · Dr. Activ Doi, 30 min.', open: '/admin#locuri-eliberate', act: 'Deschide locurile' })])))
    mount()
    await flush()
    fireEvent.click(bell())
    expect(screen.getByText('Popescu Ana vrea locul de joi 03.12, 14:00')).toBeTruthy()
    expect(screen.getByText('A cerut prin SMS · Dr. Activ Doi, 30 min.')).toBeTruthy()
    const go = screen.getByText('Deschide locurile').closest('a') as HTMLAnchorElement
    expect(go.getAttribute('href')).toBe('/admin#locuri-eliberate')
    expect(document.querySelector('.dp-bell-row svg')).toBeTruthy()
  })

  it('регистратура «fără aprobare»: «Actualizează acum» — ФОРМОЙ на маршрут сервера; щелчок не читает строку', async () => {
    poll.mockResolvedValue(fresh(list([row('update:2.27.1:2026-12-03', { kind: 'state', icon: 'upload', tone: 'brand',
      title: 'Versiune nouă DentPilot 2.27.1', open: '', act: null,
      run: { label: 'Actualizează acum', action: '/admin/update/run' } })])))
    mount()
    await flush()
    fireEvent.click(bell())
    const btn = screen.getByRole('button', { name: /Actualizează acum/ })
    /* Не fetch: маршрут подменяет exe и отвечает целой страницей, как и у «Stare sistem» */
    const form = btn.closest('form') as HTMLFormElement
    expect(form.getAttribute('action')).toBe('/admin/update/run')
    expect(form.getAttribute('method')).toBe('post')
    expect(screen.queryByText('Spuneți directorului')).toBeNull()
    fireEvent.submit(form)
    const busy = screen.getByRole('button', { name: /Se pregătește actualizarea/ }) as HTMLButtonElement
    expect(busy.disabled).toBe(true)
    fireEvent.click(busy)
    expect(mark).not.toHaveBeenCalled()
  })

  it('пусто — честное слово сервера', async () => {
    poll.mockResolvedValue(fresh(list([])))
    mount()
    await flush()
    fireEvent.click(bell())
    expect(screen.getByText('Nicio notificare')).toBeTruthy()
    expect(screen.getByText('Aici apar versiunile noi.')).toBeTruthy()
    expect((screen.getByText('Marchează toate ca citite').closest('button') as HTMLButtonElement).disabled).toBe(true)
  })

  it('Esc закрывает панель', async () => {
    poll.mockResolvedValue(fresh(list([row('a')])))
    mount()
    await flush()
    fireEvent.click(bell())
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(bell().getAttribute('aria-expanded')).toBe('false')
  })
})

describe('колокольчик: время строки', () => {
  const now = new Date('2026-12-02T10:00:00Z')               // 12:00 в Кишинёве
  it('azi / ieri по поясу клиники; у давнего состояния — «din»', () => {
    expect(when({ at: '2026-12-02T06:05:00Z', kind: 'event' }, 'Europe/Chisinau', now)).toBe('azi, 08:05')
    expect(when({ at: '2026-12-01T21:14:00Z', kind: 'event' }, 'Europe/Chisinau', now)).toBe('ieri, 23:14')
    expect(when({ at: '2026-11-28T07:03:00Z', kind: 'state' }, 'Europe/Chisinau', now)).toBe('din 28.11, 09:03')
    expect(when({ at: '2026-11-28T07:03:00Z', kind: 'event' }, 'Europe/Chisinau', now)).toBe('28.11, 09:03')
    // 23:30 UTC 1 декабря — уже 2 декабря в Кишинёве
    expect(when({ at: '2026-12-01T23:30:00Z', kind: 'event' }, 'Europe/Chisinau', now)).toBe('azi, 01:30')
  })
})
