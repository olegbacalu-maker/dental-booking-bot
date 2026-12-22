import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { sameSlot } from './move'
import {
  byDay, byDoctor, dragOfItem, found, keyOf, put, readTray, synced, tipOf, TRAY_MAX, useTray, whenWord, without,
  writeTray, type TrayItem, type TrayNow,
} from './tray'

const TODAY = '2026-12-22'

const item = (over: Partial<TrayItem> = {}): TrayItem => ({
  id: 1, copy: false, date: TODAY, min: 765, dur: 60, dk: 'd2', doctor: 'Dr. Ciobanu Andrei', nm: 'Morari Sergiu',
  service: 'Consultație', sid: 'consult', comment: '', pid: 7, bar: 'var(--green)', at: 100, ...over,
})

const now = (over: Partial<TrayNow> = {}): TrayNow => ({
  id: 1, date: TODAY, min: 765, dur: 60, dk: 'd2', doctor: 'Dr. Ciobanu Andrei', name: 'Morari Sergiu',
  service: 'Consultație', service_id: 'consult', comment: '', pid: 7, movable: true, ...over,
})

const reply = (data: unknown) => new Response(JSON.stringify({ ok: true, code: '', tone: '', text: '', data }),
  { status: 200, headers: { 'Content-Type': 'application/json' } })

beforeEach(() => localStorage.clear())
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('лоток: память компьютера', () => {
  it('положенный последним — первый; тот же визит второй раз не двоится, а встаёт первым', () => {
    let t = put([], item({ id: 1, at: 1 }))
    t = put(t, item({ id: 2, at: 2 }))
    t = put(t, item({ id: 1, at: 3 }))
    expect(t.map((i) => i.id)).toEqual([1, 2])
    writeTray(t)
    expect(readTray().map((i) => i.id)).toEqual([1, 2])
  })

  it('перенос и копия одного визита — две разные карточки', () => {
    const t = put(put([], item({ at: 1 })), item({ copy: true, at: 2 }))
    expect(t.map(keyOf)).toEqual(['c1', 'm1'])
    expect(without(t, 'c1').map(keyOf)).toEqual(['m1'])
  })

  it('сверх потолка сервера уходят самые старые', () => {
    let t: TrayItem[] = []
    for (let n = 1; n <= TRAY_MAX + 3; n++) t = put(t, item({ id: n, at: n }))
    expect(t).toHaveLength(TRAY_MAX)
    expect(t[0]!.id).toBe(TRAY_MAX + 3)
    expect(t.some((i) => i.id === 1)).toBe(false)
  })

  it('мусор в памяти лоток не роняет', () => {
    localStorage.setItem('dp_tray', '{"не":"список"}')
    expect(readTray()).toEqual([])
    localStorage.setItem('dp_tray', JSON.stringify([{ id: 'x' }, item({ id: 5 })]))
    expect(readTray().map((i) => i.id)).toEqual([5])
  })
})

describe('лоток: ответ сервера', () => {
  it('исчезнувший визит уходит, закрытый — тоже; копии закрытого визита это не касается', () => {
    const t = [item({ id: 1 }), item({ id: 2 }), item({ id: 3 }), item({ id: 3, copy: true })]
    const out = synced(t, { items: [now({ id: 1 }), now({ id: 3, movable: false })], gone: [2] })
    expect(out.map(keyOf)).toEqual(['m1', 'c3'])
  })

  it('визит, которого сервер вошедшему не назвал, лежит как был', () => {
    const t = [item({ id: 9, nm: 'Alt Pacient' })]
    expect(synced(t, { items: [], gone: [] })).toEqual(t)
  })

  it('место, комментарий и кабинет — нынешние: визит перенесли в другом окне', () => {
    const [it0] = synced([item({ room: 'r-1' })],
      { items: [now({ date: '2026-12-28', min: 600, dk: 'd3', doctor: 'Dr. Rusu', comment: 'vrea 02.01' })], gone: [] })
    expect(it0).toMatchObject({ date: '2026-12-28', min: 600, dk: 'd3', doctor: 'Dr. Rusu', comment: 'vrea 02.01' })
    expect(it0).not.toHaveProperty('room')
    expect(it0!.at).toBe(100)
  })
})

describe('лоток: слова и списки', () => {
  it('когда визит стоит сейчас: azi, ieri, mâine, иначе число', () => {
    expect(whenWord(item(), TODAY)).toBe('azi 12:45')
    expect(whenWord(item({ date: '2026-12-21', min: 540 }), TODAY)).toBe('ieri 09:00')
    expect(whenWord(item({ date: '2026-12-23' }), TODAY)).toBe('mâine 12:45')
    expect(whenWord(item({ date: '2026-12-18' }), TODAY)).toBe('18.12 12:45')
  })

  it('подсказка — как у плитки: комментарий строкой ниже', () => {
    expect(tipOf(item(), TODAY, 'Comentariu')).toBe('Morari Sergiu · 60′ · Consultație · azi 12:45 · Dr. Ciobanu Andrei')
    expect(tipOf(item({ comment: 'vrea 02.01.2027' }), TODAY, 'Comentariu').split('\n')[1])
      .toBe('Comentariu: vrea 02.01.2027')
  })

  it('поиск — по началу слова имени, без диакритики и регистра', () => {
    const t = [item({ id: 1, nm: 'Țurcanu Ștefan' }), item({ id: 2, nm: 'Stratan Ana' }), item({ id: 3, nm: 'Morari Sergiu' })]
    expect(found(t, 'tur').map((i) => i.id)).toEqual([1])
    expect(found(t, 'ST').map((i) => i.id)).toEqual([1, 2])
    expect(found(t, 'ana str').map((i) => i.id)).toEqual([2])
    expect(found(t, 'ari')).toEqual([])
    expect(found(t, '  ')).toHaveLength(3)
  })

  it('по дню «откуда»: сегодня первым, дальше по календарю, внутри по времени', () => {
    const t = [
      item({ id: 1, date: '2026-12-21', min: 600 }), item({ id: 2, min: 900 }), item({ id: 3, min: 540 }),
      item({ id: 4, date: '2026-12-18', min: 480 }),
    ]
    const g = byDay(t, TODAY)
    expect(g.map((x) => x.label)).toEqual(['Azi, marți 22.12', 'Vineri 18.12', 'Luni 21.12'])
    expect(g[0]!.items.map((i) => i.id)).toEqual([3, 2])
  })

  it('по врачу: фамилии по алфавиту, внутри по дню и времени', () => {
    const t = [
      item({ id: 1, doctor: 'Dr. Rusu Elena' }), item({ id: 2, min: 540 }),
      item({ id: 3, date: '2026-12-21' }),
    ]
    const g = byDoctor(t)
    expect(g.map((x) => x.label)).toEqual(['Dr. Ciobanu Andrei', 'Dr. Rusu Elena'])
    expect(g[0]!.items.map((i) => i.id)).toEqual([3, 2])
  })
})

describe('лоток: карточку несут на сетку', () => {
  it('то же время у того же врача в ДРУГОМ дне — перенос, а не «своё же место»', () => {
    const d = dragOfItem(item({ date: '2026-12-21' }))
    expect(d).toMatchObject({ id: 1, dk: 'd2', min: 765, dur: 60, date: '2026-12-21' })
    expect(sameSlot(d, { dk: 'd2', min: 765 }, TODAY)).toBe(false)
    expect(sameSlot(dragOfItem(item()), { dk: 'd2', min: 765 }, TODAY)).toBe(true)
  })

  it('копия на место оригинала — не «своё же место»: решает сервер', () => {
    expect(sameSlot(dragOfItem(item({ copy: true })), { dk: 'd2', min: 765 }, TODAY)).toBe(false)
  })

  it('плитка дня экрана без дня-источника — прежнее правило', () => {
    expect(sameSlot({ id: 1, dk: 'd2', min: 540, dur: 60, nm: '' }, { dk: 'd2', min: 540 }, TODAY)).toBe(true)
  })
})

describe('лоток: хук экрана', () => {
  it('пустой лоток сервер не спрашивает', async () => {
    const f = vi.fn(async () => reply({ items: [], gone: [] }))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1, true))
    await Promise.resolve()
    expect(f).not.toHaveBeenCalled()
    expect(result.current.items).toEqual([])
  })

  it('положили — бледным считается перенос, не копия; сервер спрошен по номерам', async () => {
    const f = vi.fn(async () => reply({ items: [now({ id: 1 }), now({ id: 2 })], gone: [] }))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1, true))
    act(() => {
      result.current.put(item({ id: 1, at: 1 }))
      result.current.put(item({ id: 2, copy: true, at: 2 }))
    })
    expect(result.current.items.map(keyOf)).toEqual(['c2', 'm1'])
    expect([...result.current.held]).toEqual([1])
    await waitFor(() => expect(f).toHaveBeenCalled())
    expect(String((f.mock.calls.at(-1) as unknown as [string])[0])).toContain('/schedule/tray?ids=1,2')
  })

  it('сервер назвал визит закрытым — карточка ушла сама и из памяти', async () => {
    writeTray([item({ id: 1 }), item({ id: 2 })])
    vi.stubGlobal('fetch', vi.fn(async () => reply({ items: [now({ id: 1, movable: false })], gone: [2] })) as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1, true))
    await waitFor(() => expect(result.current.items).toEqual([]))
    expect(readTray()).toEqual([])
  })

  it('без права на всех врачей карточки не видны, пока сервер не назвал свои; чужая остаётся в памяти', async () => {
    writeTray([item({ id: 1, nm: 'Al Meu' }), item({ id: 2, nm: 'Al Altuia', at: 50 })])
    let free!: () => void
    const wait = new Promise<void>((r) => { free = r })
    vi.stubGlobal('fetch', vi.fn(async () => { await wait; return reply({ items: [now({ id: 1, name: 'Al Meu' })], gone: [] }) }) as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1, false))
    expect(result.current.items).toEqual([])
    free()
    await waitFor(() => expect(result.current.items.map((i) => i.nm)).toEqual(['Al Meu']))
    expect(readTray()).toHaveLength(2)
    act(() => result.current.clear())
    expect(readTray().map((i) => i.nm)).toEqual(['Al Altuia'])
  })

  it('данные экрана сменились — состояние спрошено заново; комментарий виден сразу', async () => {
    writeTray([item({ id: 1 })])
    const f = vi.fn(async () => reply({ items: [now({ id: 1 })], gone: [] }))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    const { result, rerender } = renderHook(({ s }) => useTray(s, true), { initialProps: { s: 1 } })
    await waitFor(() => expect(f).toHaveBeenCalledTimes(1))
    rerender({ s: 2 })
    await waitFor(() => expect(f).toHaveBeenCalledTimes(2))
    act(() => result.current.note(1, 'vrea joi'))
    expect(result.current.items[0]!.comment).toBe('vrea joi')
  })
})
