import { useEffect } from 'react'
import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Drag } from './move'
import { PEEK_MS, TrayChip, TrayShelf, WHEN_MAX, useTrayDock, type TrayDock } from './TrayShelf'
import { FRESH_MS, keyOf, readTray, useTray, writeTray, type TrayItem, type TrayState } from './tray'

/* Полка «De mutat»: что видно, когда она открыта, и что уходит наружу. Сеть — только состояние визитов лотка. */
const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('../../services/api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../services/api')>()
  return { ...real, api: { get, post: vi.fn() } }
})

const TODAY = '2026-12-22'
const item = (id: number, over: Partial<TrayItem> = {}): TrayItem => ({
  id, copy: false, date: TODAY, min: 600, dur: 30, dk: 'd2', doctor: 'Dr. Ana Lungu', nm: `Popa Ion${id}`,
  service: 'Consultație', sid: 'consult', comment: '', pid: 7, bar: 'var(--green)', at: id, ...over,
})
/* сервер называет каждый визит полки таким, какой он в лотке: спрятанных и пропавших нет */
const named = (items: readonly TrayItem[]): TrayState => ({
  items: items.map((i) => ({ id: i.id, date: i.date, min: i.min, dur: i.dur, dk: i.dk, doctor: i.doctor, name: i.nm,
    service: i.service, service_id: i.sid, svc_ok: true, comment: i.comment, pid: i.pid, movable: true, bar: i.bar,
    ...(i.room ? { room_id: i.room } : {}) })),
  gone: [],
})
const seed = (items: TrayItem[], pinned = true) => {
  localStorage.setItem('dp_tray', JSON.stringify(items.map(({ id, copy, at }) => ({ id, copy, at }))))
  if (pinned) localStorage.setItem('dp_tray_open', '1')
  get.mockResolvedValue({ data: named(items) })
}

interface Out { dock: TrayDock | null }
function Host({ onDock, canTake = false, onNote = () => Promise.resolve(true), onDrag = () => {}, onTake = () => {},
  onRefuse = () => {} }: {
  onDock?: (d: TrayDock) => void; canTake?: boolean
  onNote?: (id: number, text: string, was: string) => Promise<boolean>; onDrag?: (d: Drag | null) => void
  onTake?: () => void
  onRefuse?: (text: string) => void
}) {
  const tray = useTray(0)
  const dock = useTrayDock(tray.items.length)
  useEffect(() => { onDock?.(dock) })
  return (
    <section className="dp-react-root">
      <TrayChip n={tray.items.length} dock={dock} aim={canTake} onTake={onTake} />
      <TrayShelf tray={tray} dock={dock} today={TODAY} canTake={canTake} busy={false}
        onDrag={onDrag} onTake={onTake} onNote={onNote} onRefuse={onRefuse} />
    </section>
  )
}

const shelf = () => document.querySelector('.dp-tray')
const cards = () => Array.from(document.querySelectorAll<HTMLElement>('.dp-tray-card'))
const chip = () => document.querySelector<HTMLElement>('.dp-tray-chip')
const names = () => cards().map((c) => c.querySelector('b')?.textContent)

beforeEach(() => { localStorage.clear(); get.mockResolvedValue({ data: { items: [], gone: [] } }) })
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); get.mockReset(); localStorage.clear() })

describe('полка и кнопка', () => {
  it('в покое — кнопка с числом; раскрытая кнопкой полка остаётся, пока её не свернут', async () => {
    seed([item(1), item(2)], false)
    render(<Host />)
    await waitFor(() => expect(chip()?.querySelector('b')?.textContent).toBe('2'))
    expect(shelf()).toBeNull()
    fireEvent.click(chip()!)
    expect(cards()).toHaveLength(2)
    expect(localStorage.getItem('dp_tray_open')).toBe('1')
    expect(chip()?.getAttribute('aria-expanded')).toBe('true')
    fireEvent.click(document.querySelector('.dp-tray-fold')!)
    expect(shelf()).toBeNull()
    expect(localStorage.getItem('dp_tray_open')).toBeNull()
  })

  it('последний визит первым; × снимает карточку, опустевшая полка сворачивается и забывает «раскрыта»', async () => {
    seed([item(1), item(2)])
    render(<Host />)
    await waitFor(() => expect(names()).toEqual(['Popa Ion2', 'Popa Ion1']))
    fireEvent.click(cards()[0]!.querySelector('.x')!)
    expect(names()).toEqual(['Popa Ion1'])
    fireEvent.click(cards()[0]!.querySelector('.x')!)
    expect(shelf()).toBeNull()
    expect(chip()).toBeNull()
    expect(readTray()).toEqual([])
    expect(localStorage.getItem('dp_tray_open')).toBeNull()
  })

  it('только что положили: полка сама не встаёт — кнопка отмечает число, поле «когда хочет» открывается у кнопки', async () => {
    vi.useFakeTimers()
    seed([item(1)], false)
    const out: Out = { dock: null }
    render(<Host onDock={(d) => { out.dock = d }} />)
    await act(async () => { await Promise.resolve() })
    act(() => out.dock!.show(keyOf(item(1)), false))
    expect(shelf()).toBeNull()
    expect(chip()?.classList.contains('new')).toBe(true)
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    act(() => { vi.advanceTimersByTime(PEEK_MS + 10) })
    expect(chip()?.classList.contains('new')).toBe(false)

    act(() => out.dock!.show(keyOf(item(1)), true))
    expect(shelf()).toBeNull()
    expect(document.querySelector('.dp-tray-when textarea')).toBeTruthy()
    act(() => { vi.advanceTimersByTime(PEEK_MS + 10) })
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    expect(localStorage.getItem('dp_tray_open')).toBeNull()

    /* раскрытую кнопкой ничто не сворачивает, поле спрашивают у карточки */
    fireEvent.click(chip()!)
    act(() => out.dock!.show(keyOf(item(1)), true))
    expect(document.querySelector('.dp-tray-when textarea')).toBeTruthy()
    act(() => { vi.advanceTimersByTime(PEEK_MS + 10) })
    expect(cards()).toHaveLength(1)
  })

  it('плитка в руке: полка не встаёт, цель броска — кнопка, и при пустом лотке; бросок — наружу', async () => {
    const onTake = vi.fn()
    const { rerender } = render(<Host onTake={onTake} />)
    expect(chip()).toBeNull()
    rerender(<Host canTake onTake={onTake} />)
    expect(shelf()).toBeNull()
    expect(chip()?.classList.contains('aim')).toBe(true)
    expect(chip()?.textContent).toBe('Trageți aici — pentru altă zi')
    /* пустую полку щелчком не закрепить: первый положенный визит раскрыл бы её сам */
    fireEvent.click(chip()!)
    expect(localStorage.getItem('dp_tray_open')).toBeNull()
    fireEvent.dragOver(chip()!)
    expect(chip()?.classList.contains('over')).toBe(true)
    fireEvent.drop(chip()!)
    expect(onTake).toHaveBeenCalledTimes(1)
    /* отпустили мимо или несут заметку стойки — кнопки пустого лотка нет */
    rerender(<Host onTake={onTake} />)
    expect(chip()).toBeNull()
  })

  it('плитка в руке, в лотке уже лежат визиты: кнопка зовёт словом и держит число, полка свёрнута', async () => {
    seed([item(1), item(2)], false)
    const { rerender } = render(<Host />)
    await waitFor(() => expect(chip()?.querySelector('b')?.textContent).toBe('2'))
    rerender(<Host canTake />)
    expect(shelf()).toBeNull()
    expect(chip()?.classList.contains('aim')).toBe(true)
    expect(chip()?.textContent).toBe('Trageți aici — pentru altă zi2')
  })

  it('раскрытая полка — цель сама: на ней зона «Trageți aici», кнопка не целится', async () => {
    const onTake = vi.fn()
    seed([item(1)])
    render(<Host canTake onTake={onTake} />)
    await waitFor(() => expect(cards()).toHaveLength(1))
    expect(chip()?.classList.contains('aim')).toBe(false)
    expect(document.querySelector('.dp-tray-zone')?.textContent).toBe('Trageți aici')
    fireEvent.drop(shelf()!)
    expect(onTake).toHaveBeenCalledTimes(1)
  })

  it('запись закрыта (режим чтения): карточки видны, но с полки не уходят — экрану слово сервера', async () => {
    const onDrag = vi.fn()
    const onRefuse = vi.fn()
    seed([item(1), item(2, { copy: true })])
    get.mockResolvedValue({ data: { ...named([item(1), item(2, { copy: true })]), locked: 'Programul este în regim de citire.' } })
    render(<Host onDrag={onDrag} onRefuse={onRefuse} />)
    await waitFor(() => expect(cards()).toHaveLength(2))
    await waitFor(() => { fireEvent.dragStart(cards()[1]!); expect(onRefuse).toHaveBeenCalled() })
    expect(onRefuse).toHaveBeenLastCalledWith('Programul este în regim de citire.')
    fireEvent.dragStart(cards()[0]!)
    expect(onDrag).not.toHaveBeenCalled()
    expect(readTray()).toHaveLength(2)
  })

  it('карточку с полки несут: наружу уходят визит, его день и место «откуда»; копия — с признаком', async () => {
    const onDrag = vi.fn()
    seed([item(1, { date: '2026-12-21', min: 615, room: 'r-2' }), item(2, { copy: true })])
    render(<Host onDrag={onDrag} />)
    await waitFor(() => expect(cards()).toHaveLength(2))
    const [copy, moved] = cards()
    fireEvent.dragStart(moved!)
    expect(onDrag).toHaveBeenLastCalledWith({ id: 1, dk: 'd2', min: 615, dur: 30, nm: 'Popa Ion1', date: '2026-12-21', room: 'r-2' })
    fireEvent.dragEnd(moved!)
    expect(onDrag).toHaveBeenLastCalledWith(null)
    fireEvent.dragStart(copy!)
    expect(onDrag).toHaveBeenLastCalledWith(expect.objectContaining({ id: 2, copy: true, date: TODAY }))
    expect(copy!.querySelector('.cp')?.textContent).toBe('copie')
    /* вторая строка: откуда визит; подсказка — всё, что не уместилось */
    expect(moved!.querySelector('small')?.textContent).toBe('30′ · ieri 10:15 · Lungu')
    expect(moved!.title).toContain('Consultație')
  })

  it('«Golește» спрашивает и снимает всё; визиты остаются как были', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    seed([item(1), item(2)])
    render(<Host />)
    await waitFor(() => expect(cards()).toHaveLength(2))
    fireEvent.click(document.querySelector('.dp-tray-q')!)
    await waitFor(() => expect(shelf()).toBeNull())
    expect(readTray()).toEqual([])
  })
})

describe('комментарий и поле «Când dorește pacientul?»', () => {
  it('комментарий — второй строкой карточки вместо места «откуда» и строкой подсказки', async () => {
    seed([item(1, { comment: 'după 10 ianuarie, doar dimineața' })])
    render(<Host />)
    await waitFor(() => expect(cards()).toHaveLength(1))
    expect(cards()[0]!.querySelector('small .nt')?.textContent).toBe('după 10 ianuarie, doar dimineața')
    expect(cards()[0]!.title).toContain('Comentariu: după 10 ianuarie, doar dimineața')
  })

  it('у только что положенной карточки поле открыто с прежним текстом; Enter сохраняет дверью экрана', async () => {
    const onNote = vi.fn(() => Promise.resolve(true))
    seed([item(1, { comment: 'sună mama' })])
    const out: Out = { dock: null }
    render(<Host onDock={(d) => { out.dock = d }} onNote={onNote} />)
    await waitFor(() => expect(chip()).toBeTruthy())
    act(() => out.dock!.show(keyOf(item(1)), true))
    const input = document.querySelector<HTMLTextAreaElement>('.dp-tray-when textarea')!
    expect(input.value).toBe('sună mama')
    /* дописывают в конец: курсор стоит за прежним текстом */
    expect(document.activeElement).toBe(input)
    expect(input.selectionStart).toBe('sună mama'.length)
    expect(input.maxLength).toBe(WHEN_MAX)
    fireEvent.change(input, { target: { value: ' sună mama; după 10 ianuarie ' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(document.querySelector('.dp-tray-when')).toBeNull())
    expect(onNote).toHaveBeenCalledWith(1, 'sună mama; după 10 ianuarie', 'sună mama')
    expect(cards()[0]!.textContent).toContain('sună mama; după 10 ianuarie')
    expect(localStorage.getItem('dp_tray')).not.toContain('sună')
  })

  it('нетронутое поле закрывается само вместе с полкой; Enter без правки ничего не шлёт; отказ оставляет поле', async () => {
    vi.useFakeTimers()
    const onNote = vi.fn(() => Promise.resolve(false))
    seed([item(1)], false)
    const out: Out = { dock: null }
    render(<Host onDock={(d) => { out.dock = d }} onNote={onNote} />)
    await act(async () => { await Promise.resolve() })
    act(() => out.dock!.show(keyOf(item(1)), true))
    expect(document.querySelector('.dp-tray-when')).toBeTruthy()
    act(() => { vi.advanceTimersByTime(PEEK_MS + 10) })
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    expect(shelf()).toBeNull()

    act(() => out.dock!.show(keyOf(item(1)), true))
    const input = () => document.querySelector<HTMLTextAreaElement>('.dp-tray-when textarea')!
    fireEvent.change(input(), { target: { value: 'doar dimineața' } })
    /* набирают — таймер поле не закрывает */
    act(() => { vi.advanceTimersByTime(PEEK_MS + 10) })
    fireEvent.keyDown(input(), { key: 'Enter' })
    await act(async () => { await Promise.resolve() })
    expect(onNote).toHaveBeenCalledWith(1, 'doar dimineața', '')
    expect(input().value).toBe('doar dimineața')
    fireEvent.keyDown(input(), { key: 'Escape' })
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    expect(onNote).toHaveBeenCalledTimes(1)
  })

  const field = () => document.querySelector<HTMLTextAreaElement>('.dp-tray-when textarea')!
  const opened = async (it: TrayItem, onNote: (id: number, text: string, was: string) => Promise<boolean>) => {
    seed([it])
    const out: Out = { dock: null }
    render(<Host onDock={(d) => { out.dock = d }} onNote={onNote} />)
    await waitFor(() => expect(cards()).toHaveLength(1))
    act(() => out.dock!.show(keyOf(it), true))
    return out
  }

  it('поле открывается на свежем комментарии: пока ответ едет — прежний текст и писать нельзя', async () => {
    const onNote = vi.fn(() => Promise.resolve(true))
    seed([item(1, { comment: 'vechi' })])
    render(<Host onNote={onNote} />)
    await waitFor(() => expect(cards()).toHaveLength(1))
    let reply: (v: unknown) => void = () => {}
    get.mockImplementationOnce(() => new Promise((r) => { reply = r }))
    fireEvent.click(cards()[0]!)
    expect(field().value).toBe('vechi')
    expect(field().readOnly).toBe(true)
    expect(get.mock.calls.at(-1)?.[0]).toBe('/schedule/tray?ids=1')
    await act(async () => { reply({ data: named([item(1, { comment: 'NOU: alergie' })]) }); await Promise.resolve() })
    await waitFor(() => expect(field().readOnly).toBe(false))
    expect(field().value).toBe('NOU: alergie')
    expect(document.querySelector('.dp-wish .hint.now')).toBeNull()
    fireEvent.change(field(), { target: { value: 'NOU: alergie + joi' } })
    fireEvent.keyDown(field(), { key: 'Enter' })
    await waitFor(() => expect(document.querySelector('.dp-tray-when')).toBeNull())
    expect(onNote).toHaveBeenCalledWith(1, 'NOU: alergie + joi', 'NOU: alergie')
  })

  it('сервер молчит: поле даёт писать по прежнему тексту, запись несёт его как начало правки', async () => {
    vi.useFakeTimers()
    const onNote = vi.fn(() => Promise.resolve(true))
    seed([item(1, { comment: 'vechi' })])
    render(<Host onNote={onNote} />)
    await act(async () => { await Promise.resolve() })
    get.mockImplementation(() => new Promise(() => {}))
    fireEvent.click(cards()[0]!)
    expect(field().readOnly).toBe(true)
    act(() => { vi.advanceTimersByTime(FRESH_MS + 10) })
    expect(field().readOnly).toBe(false)
    fireEvent.change(field(), { target: { value: 'vechi + joi' } })
    fireEvent.keyDown(field(), { key: 'Enter' })
    await act(async () => { await Promise.resolve() })
    expect(onNote).toHaveBeenCalledWith(1, 'vechi + joi', 'vechi')
  })

  it('отказ «комментарий сменили»: набранное остаётся, поле называет свежий текст, вторая запись идёт от него', async () => {
    const onNote = vi.fn<(id: number, text: string, was: string) => Promise<boolean>>()
      .mockResolvedValueOnce(false).mockResolvedValue(true)
    await opened(item(1, { comment: 'vechi' }), onNote)
    await waitFor(() => expect(field().readOnly).toBe(false))
    get.mockResolvedValue({ data: named([item(1, { comment: 'NOU: alergie' })]) })
    fireEvent.change(field(), { target: { value: 'vechi + joi' } })
    fireEvent.keyDown(field(), { key: 'Enter' })
    await waitFor(() => expect(document.querySelector('.dp-wish .hint.now')?.textContent).toContain('„NOU: alergie”'))
    expect(onNote).toHaveBeenLastCalledWith(1, 'vechi + joi', 'vechi')
    expect(field().value).toBe('vechi + joi')
    expect(cards()[0]!.textContent).toContain('NOU: alergie')
    fireEvent.change(field(), { target: { value: 'NOU: alergie + joi' } })
    fireEvent.keyDown(field(), { key: 'Enter' })
    await waitFor(() => expect(document.querySelector('.dp-tray-when')).toBeNull())
    expect(onNote).toHaveBeenLastCalledWith(1, 'NOU: alergie + joi', 'NOU: alergie')
  })

  it('комментарий в две строки: поле держит переносы, дописанное в конец уходит с прежними строками', async () => {
    const TWO = 'Alergie la lidocaină\nSună după 17'
    const onNote = vi.fn(() => Promise.resolve(true))
    await opened(item(1, { comment: TWO }), onNote)
    expect(field().value).toBe(TWO)
    expect(field().rows).toBe(2)
    /* Shift+Enter — новая строка, не сохранение */
    fireEvent.keyDown(field(), { key: 'Enter', shiftKey: true })
    expect(onNote).not.toHaveBeenCalled()
    fireEvent.change(field(), { target: { value: `${TWO} joi` } })
    fireEvent.keyDown(field(), { key: 'Enter' })
    await waitFor(() => expect(document.querySelector('.dp-tray-when')).toBeNull())
    expect(onNote).toHaveBeenCalledWith(1, `${TWO} joi`, TWO)
  })

  it('поле растёт до трёх строк, дальше текст листается внутри; прокрутка внутри поля его не закрывает', async () => {
    const onNote = vi.fn(() => Promise.resolve(true))
    await opened(item(1), onNote)
    expect(field().rows).toBe(1)
    fireEvent.change(field(), { target: { value: 'a\nb\nc\nd\ne' } })
    expect(field().rows).toBe(3)
    fireEvent.scroll(field())
    expect(field()).toBeTruthy()
    expect(onNote).not.toHaveBeenCalled()
  })

  it('набранное не пропадает: щелчок мимо, размер окна и прокрутка страницы сохраняют его, как Enter', async () => {
    for (const leave of [() => fireEvent.pointerDown(document.body), () => fireEvent(window, new Event('resize')),
      () => fireEvent.scroll(document)]) {
      const onNote = vi.fn(() => Promise.resolve(true))
      await opened(item(1, { comment: 'sună mama' }), onNote)
      fireEvent.change(field(), { target: { value: 'sună mama; după 10 ianuarie ' } })
      leave()
      await waitFor(() => expect(document.querySelector('.dp-tray-when')).toBeNull())
      expect(onNote).toHaveBeenCalledWith(1, 'sună mama; după 10 ianuarie', 'sună mama')
      expect(cards()[0]!.textContent).toContain('după 10 ianuarie')
      cleanup()
      localStorage.clear()
    }
  })

  it('нетронутое поле щелчок мимо закрывает без записи; Esc набранное бросает; отказ сервера оставляет поле с текстом', async () => {
    const onNote = vi.fn(() => Promise.resolve(false))
    const out = await opened(item(1, { comment: 'sună mama' }), onNote)
    fireEvent.pointerDown(document.body)
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    expect(onNote).not.toHaveBeenCalled()

    act(() => out.dock!.show(keyOf(item(1)), true))
    fireEvent.change(field(), { target: { value: 'doar dimineața' } })
    fireEvent.pointerDown(document.body)
    await act(async () => { await Promise.resolve() })
    expect(onNote).toHaveBeenCalledWith(1, 'doar dimineața', 'sună mama')
    expect(field().value).toBe('doar dimineața')
    fireEvent.keyDown(field(), { key: 'Escape' })
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    expect(onNote).toHaveBeenCalledTimes(1)
  })

  it('набрали и щёлкнули по другой карточке: текст первой сохранён, поле второй остаётся открытым', async () => {
    let done: (ok: boolean) => void = () => {}
    const onNote = vi.fn(() => new Promise<boolean>((r) => { done = r }))
    seed([item(1), item(2)])
    render(<Host onNote={onNote} />)
    await waitFor(() => expect(cards()).toHaveLength(2))
    const card = (id: number) => cards().find((c) => c.dataset.key === keyOf(item(id)))!
    fireEvent.click(card(1))
    fireEvent.change(field(), { target: { value: 'doar dimineața' } })
    fireEvent.pointerDown(card(2))
    fireEvent.click(card(2))
    expect(onNote).toHaveBeenCalledWith(1, 'doar dimineața', '')
    await act(async () => { done(true); await Promise.resolve() })
    expect(field()).toBeTruthy()
    expect(field().value).toBe('')
    expect(card(1).textContent).toContain('doar dimineața')
  })

  it('у карточки-копии поля нет: ни само, ни по щелчку, ни с клавиатуры — пожелание не пишется в чужой визит', async () => {
    const onNote = vi.fn(() => Promise.resolve(true))
    const copy = item(1, { copy: true, comment: 'sună mama' })
    await opened(copy, onNote)
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    fireEvent.click(cards()[0]!)
    fireEvent.keyDown(cards()[0]!, { key: 'Enter' })
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    /* комментарий оригинала на копии виден: он подсказывает, чей это визит, но не правится */
    expect(cards()[0]!.textContent).toContain('sună mama')
    expect(onNote).not.toHaveBeenCalled()
  })

  it('перенос и копия одного визита лежат рядом: поле есть только у переноса', async () => {
    seed([item(1), item(1, { copy: true, at: 2 })])
    render(<Host />)
    await waitFor(() => expect(cards()).toHaveLength(2))
    const [copy, move] = [cards().find((c) => c.hasAttribute('data-copy'))!, cards().find((c) => !c.hasAttribute('data-copy'))!]
    fireEvent.click(copy)
    expect(document.querySelector('.dp-tray-when')).toBeNull()
    fireEvent.click(move)
    expect(document.querySelector('.dp-tray-when')).toBeTruthy()
  })

  it('щелчок по карточке открывает то же поле — дописать можно и позже', async () => {
    seed([item(1)])
    render(<Host />)
    await waitFor(() => expect(cards()).toHaveLength(1))
    fireEvent.click(cards()[0]!)
    expect(document.querySelector('.dp-tray-when label')?.textContent).toContain('Când dorește pacientul?')
  })
})

describe('«Toate (N)»', () => {
  const MANY = [
    item(1, { nm: 'Popa Ion', date: TODAY, min: 540 }),
    item(2, { nm: 'Rusu Maria', date: '2026-12-21', min: 600, doctor: 'Dr. Vlad Ciobanu', dk: 'd3', comment: 'doar după-amiază' }),
    item(3, { nm: 'Țurcanu Elena', date: '2026-12-21', min: 660, copy: true }),
    item(4, { nm: 'Popescu Dan', date: '2026-12-18', min: 720, doctor: 'Dr. Vlad Ciobanu', dk: 'd3' }),
    item(5, { nm: 'Stratan Ana', date: TODAY, min: 480 }),
  ]
  const openList = async (props: Parameters<typeof Host>[0] = {}) => {
    /* jsdom ширины не считает: место под две карточки */
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(420)
    seed(MANY)
    render(<Host {...props} />)
    await waitFor(() => expect(document.querySelector('.dp-tray-all')).toBeTruthy())
    fireEvent.click(document.querySelector('.dp-tray-all')!)
  }
  const rows = () => Array.from(document.querySelectorAll<HTMLElement>('.dp-tray-list .row'))
  const heads = () => Array.from(document.querySelectorAll('.dp-tray-list .gh')).map((g) => g.firstChild?.textContent)

  it('не влезли — кнопка с общим числом; список по дню «откуда», сегодня первым', async () => {
    await openList()
    expect(cards()).toHaveLength(2)
    expect(document.querySelector('.dp-tray-all')?.textContent).toBe('Toate (5)')
    expect(heads()).toEqual(['Azi, marți 22.12', 'Vineri 18.12', 'Luni 21.12'])
    expect(rows().map((r) => r.querySelector('b')?.firstChild?.textContent))
      .toEqual(['Stratan', 'Popa', 'Popescu', 'Rusu', 'Țurcanu'])
    /* строка: час, имя, услуга, комментарий, врач */
    expect(rows()[3]!.querySelector('.tm')?.textContent).toBe('10:00')
    expect(rows()[3]!.querySelector('.nt')?.textContent).toBe('doar după-amiază')
    expect(rows()[3]!.querySelector('.dc')?.textContent).toBe('Ciobanu')
    expect(rows()[4]!.querySelector('.cp')?.textContent).toBe('copie')
  })

  it('поиск по началу фамилии, без диакритики, со счётчиком; «După medic» группирует по врачу', async () => {
    await openList()
    const find = document.querySelector<HTMLInputElement>('.dp-tray-list .find input')!
    fireEvent.change(find, { target: { value: 'turc' } })
    expect(rows().map((r) => r.querySelector('b')?.firstChild?.textContent)).toEqual(['Țurcanu'])
    expect(document.querySelector('.dp-tray-list .cnt')?.textContent).toBe('1 din 5')
    fireEvent.change(find, { target: { value: 'zzz' } })
    expect(document.querySelector('.dp-tray-list .none')).toBeTruthy()
    fireEvent.change(find, { target: { value: '' } })
    fireEvent.click(Array.from(document.querySelectorAll('.dp-tray-list .dp-seg button')).find((b) => b.textContent === 'După medic')!)
    expect(heads()).toEqual(['Dr. Vlad Ciobanu', 'Dr. Ana Lungu'])
    /* врач — в заголовке группы, в строке — день и час */
    expect(rows()[0]!.querySelector('.dc')).toBeNull()
  })

  it('щелчок по строке ставит визит первым на полке и закрывает список; × в строке снимает', async () => {
    await openList()
    fireEvent.click(rows()[2]!.querySelector('.x')!)
    expect(rows()).toHaveLength(4)
    fireEvent.click(rows()[2]!)
    expect(document.querySelector('.dp-tray-list')).toBeNull()
    expect(names()[0]).toBe('Rusu Maria')
  })

  it('строку несут в сетку: список прячется, но остаётся в документе до конца переноса', async () => {
    const onDrag = vi.fn()
    await openList({ onDrag })
    const row = rows()[0]!
    fireEvent.dragStart(row)
    expect(onDrag).toHaveBeenLastCalledWith(expect.objectContaining({ id: 5, date: TODAY }))
    expect(document.querySelector('.dp-tray-list')?.classList.contains('lifting')).toBe(true)
    fireEvent.dragEnd(row)
    expect(onDrag).toHaveBeenLastCalledWith(null)
    expect(document.querySelector('.dp-tray-list')).toBeNull()
  })
})

it('лоток пишет только себя: положенное видно другой полке этого компьютера', async () => {
  get.mockResolvedValue({ data: named([item(1)]) })
  localStorage.setItem('dp_tray_open', '1')
  render(<Host />)
  act(() => writeTray([item(1)]))
  await waitFor(() => expect(names()).toEqual(['Popa Ion1']))
})
