import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { sameSlot } from './move'
import {
  byDay, byDoctor, dragOfItem, fits, found, infoOf, keyOf, put, readTray, synced, tipOf, TRAY_MAX, useTray, whenWord,
  without, writeTray, type TrayItem, type TrayNow, type TrayRef,
} from './tray'

const TODAY = '2026-12-22'

const item = (over: Partial<TrayItem> = {}): TrayItem => ({
  id: 1, copy: false, date: TODAY, min: 765, dur: 60, dk: 'd2', doctor: 'Dr. Ciobanu Andrei', nm: 'Morari Sergiu',
  service: 'Consultație', sid: 'consult', comment: '', pid: 7, bar: 'var(--green)', at: 100, ...over,
})

const now = (over: Partial<TrayNow> = {}): TrayNow => ({
  id: 1, date: TODAY, min: 765, dur: 60, dk: 'd2', doctor: 'Dr. Ciobanu Andrei', name: 'Morari Sergiu',
  service: 'Consultație', service_id: 'consult', svc_ok: true, comment: '', pid: 7, movable: true, bar: 'var(--green)',
  ...over,
})

const ref = (id: number, over: Partial<TrayRef> = {}): TrayRef => ({ id, copy: false, at: 100, ...over })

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

  it('в память уходят только номер, способ и время: карточка, отданная целиком, имени на диск не несёт', () => {
    writeTray(put([], item({ nm: 'Morari Sergiu', comment: 'vrea joi', doctor: 'Dr. Ciobanu Andrei' })))
    const raw = localStorage.getItem('dp_tray')!
    expect(JSON.parse(raw)).toEqual([{ id: 1, copy: false, at: 100 }])
    expect(raw).not.toMatch(/Morari|vrea|Ciobanu|Consult/)
  })

  it('потолок: полный лоток новый визит не берёт, лежащий — переставляет; хвост молча не режется', () => {
    let t: TrayRef[] = []
    for (let n = 1; n <= TRAY_MAX; n++) t = put(t, ref(n, { at: n }))
    expect(t).toHaveLength(TRAY_MAX)
    expect(fits(t, ref(TRAY_MAX + 1))).toBe(false)
    expect(fits(t, ref(3))).toBe(true)
    expect(fits(t, ref(3, { copy: true }))).toBe(false)
    expect(fits(t.slice(1), ref(TRAY_MAX + 1))).toBe(true)
    expect(put(t, ref(TRAY_MAX + 1))).toHaveLength(TRAY_MAX + 1)
  })

  it('мусор в памяти лоток не роняет; запись прежнего вида читается номером, без имени', () => {
    localStorage.setItem('dp_tray', '{"не":"список"}')
    expect(readTray()).toEqual([])
    localStorage.setItem('dp_tray', JSON.stringify([{ id: 'x' }, item({ id: 5 })]))
    expect(readTray()).toEqual([{ id: 5, copy: false, at: 100 }])
  })

  it('не номер визита (дробь, минус, ноль, число за пределом точного целого) в лоток не читается', () => {
    localStorage.setItem('dp_tray', '[{"id":1e30,"copy":false,"at":1},{"id":-3,"at":2},{"id":1.5,"at":3},{"id":0,"at":4},'
      + '{"id":9007199254740993,"at":5},{"id":8,"at":null},{"id":7,"copy":false,"at":6}]')
    expect(readTray()).toEqual([{ id: 7, copy: false, at: 6 }])
  })

  it('экран с лотком убирает с диска мусор и поля записи прежнего вида: хвоста в памяти не остаётся', () => {
    localStorage.setItem('dp_tray', JSON.stringify([item({ id: 5, nm: 'Morari Sergiu' }), { id: 1e30, copy: false, at: 1 }]))
    vi.stubGlobal('fetch', vi.fn(async () => reply({ items: [now({ id: 5 })], gone: [] })) as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1))
    expect(localStorage.getItem('dp_tray')).toBe('[{"id":5,"copy":false,"at":100}]')
    expect(result.current.held.has(5)).toBe(true)
    localStorage.setItem('dp_tray', '[{"id":1e30,"copy":false,"at":1}]')
    renderHook(() => useTray(1))
    expect(localStorage.getItem('dp_tray')).toBeNull()
  })
})

describe('лоток: ответ сервера', () => {
  it('исчезнувший визит уходит, закрытый — тоже; копии закрытого визита это не касается', () => {
    const t = [item({ id: 1 }), item({ id: 2 }), item({ id: 3 }), item({ id: 3, copy: true })]
    const out = synced(t, { items: [now({ id: 1 }), now({ id: 3, movable: false })], gone: [2] })
    expect(out.map(keyOf)).toEqual(['m1', 'c3'])
  })

  it('визит, которого сервер вошедшему не назвал, лежит как был', () => {
    const t = [ref(9)]
    expect(synced(t, { items: [], gone: [] })).toEqual(t)
  })

  it('место, комментарий, цвет и кабинет карточки — из ответа сервера', () => {
    const i = infoOf(now({ date: '2026-12-28', min: 600, dk: 'd3', doctor: 'Dr. Rusu', comment: 'vrea 02.01', bar: 'var(--red)' }))
    expect(i).toMatchObject({ date: '2026-12-28', min: 600, dk: 'd3', doctor: 'Dr. Rusu', nm: 'Morari Sergiu',
      comment: 'vrea 02.01', bar: 'var(--red)', sid: 'consult' })
    expect(i).not.toHaveProperty('room')
    expect(infoOf(now({ room_id: 'r-1' })).room).toBe('r-1')
    expect('pickSvc' in infoOf(now())).toBe(false)
    expect(infoOf(now({ service_id: 'albire', svc_ok: false })).pickSvc).toBe(true)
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
    const { result } = renderHook(() => useTray(1))
    await Promise.resolve()
    expect(f).not.toHaveBeenCalled()
    expect(result.current.items).toEqual([])
  })

  it('положили — карточка видна сразу, бледным считается перенос, не копия; сервер спрошен по номерам', async () => {
    const f = vi.fn(async () => reply({ items: [now({ id: 1 }), now({ id: 2 })], gone: [] }))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1))
    act(() => {
      expect(result.current.put(item({ id: 1, at: 1 }))).toBe('')
      expect(result.current.put(item({ id: 2, copy: true, at: 2 }))).toBe('')
    })
    expect(result.current.items.map(keyOf)).toEqual(['c2', 'm1'])
    expect(result.current.items[1]!.nm).toBe('Morari Sergiu')
    expect([...result.current.held]).toEqual([1])
    await waitFor(() => expect(f).toHaveBeenCalled())
    expect(String((f.mock.calls.at(-1) as unknown as [string])[0])).toContain('/schedule/tray?ids=1,2')
  })

  it('сервер назвал визит закрытым — карточка ушла сама и из памяти', async () => {
    writeTray([ref(1), ref(2)])
    vi.stubGlobal('fetch', vi.fn(async () => reply({ items: [now({ id: 1, movable: false })], gone: [2] })) as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1))
    await waitFor(() => expect(readTray()).toEqual([]))
    expect(result.current.items).toEqual([])
  })

  it('открытый визит прошедшего дня лежит: пропущенный приём как раз переносят', async () => {
    writeTray([ref(1)])
    vi.stubGlobal('fetch', vi.fn(async () => reply({ items: [now({ id: 1, date: '2026-12-01' })], gone: [] })) as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1))
    await waitFor(() => expect(result.current.items.map((i) => i.date)).toEqual(['2026-12-01']))
    expect(readTray()).toHaveLength(1)
  })

  it('имён в памяти нет: до ответа сервера полка пуста, после — только названные вошедшему; чужая лежит', async () => {
    writeTray([ref(1), ref(2, { at: 50 })])
    let free!: () => void
    const wait = new Promise<void>((r) => { free = r })
    vi.stubGlobal('fetch', vi.fn(async () => { await wait; return reply({ items: [now({ id: 1, name: 'Al Meu' })], gone: [] }) }) as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1))
    expect(result.current.items).toEqual([])
    free()
    await waitFor(() => expect(result.current.items.map((i) => i.nm)).toEqual(['Al Meu']))
    expect(readTray()).toHaveLength(2)
    act(() => result.current.clear())
    expect(readTray().map((i) => i.id)).toEqual([2])
  })

  it('вошёл другой человек: экран смонтирован заново, имя прежнего с полки не показано', async () => {
    const f = vi.fn(async () => reply({ items: [now({ id: 1, name: 'Popa Ion' })], gone: [] }))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    const desk = renderHook(() => useTray(1))
    act(() => { desk.result.current.put(item({ id: 1, nm: 'Popa Ion' })) })
    await waitFor(() => expect(f).toHaveBeenCalled())
    desk.unmount()
    vi.stubGlobal('fetch', vi.fn(async () => reply({ items: [], gone: [] })) as unknown as typeof fetch)
    const med = renderHook(() => useTray(1))
    expect(med.result.current.items).toEqual([])
    await act(async () => { await Promise.resolve(); await Promise.resolve() })
    expect(med.result.current.items).toEqual([])
    expect(readTray().map((i) => i.id)).toEqual([1])
    expect(localStorage.getItem('dp_tray')).not.toContain('Popa')
  })

  it('полный лоток: пятьдесят первый не ложится и отказ назван; лежащий встаёт первым', () => {
    writeTray(Array.from({ length: TRAY_MAX }, (_, n) => ref(n + 1, { at: n + 1 })))
    vi.stubGlobal('fetch', vi.fn(async () => reply({ items: [], gone: [] })) as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1))
    act(() => { expect(result.current.put(item({ id: 900, at: 999 }))).toBe('full') })
    expect(readTray()).toHaveLength(TRAY_MAX)
    expect(readTray().some((i) => i.id === 900)).toBe(false)
    act(() => { expect(result.current.put(item({ id: 1, at: 999 }))).toBe('') })
    expect(readTray()[0]!.id).toBe(1)
    expect(readTray()).toHaveLength(TRAY_MAX)
  })

  it('запись закрыта (режим чтения): лежащее видно, новое не ложится — со словом сервера', async () => {
    writeTray([ref(1)])
    vi.stubGlobal('fetch', vi.fn(async () => reply({ items: [now({ id: 1 })], gone: [], locked: 'Regim de citire.' })) as unknown as typeof fetch)
    const { result } = renderHook(() => useTray(1))
    await waitFor(() => expect(result.current.locked).toBe('Regim de citire.'))
    expect(result.current.items.map((i) => i.id)).toEqual([1])
    act(() => { expect(result.current.put(item({ id: 2, at: 200 }))).toBe('locked') })
    expect(readTray().map((i) => i.id)).toEqual([1])
  })

  it('запись закрыта, а лоток был пуст: первый положенный визит возвращается со словом, не молча', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply({ items: [now({ id: 1 })], gone: [], locked: 'Regim de citire.' })) as unknown as typeof fetch)
    const said: string[] = []
    const { result } = renderHook(() => useTray(1, (t) => said.push(t)))
    act(() => { expect(result.current.put(item({ id: 1 }))).toBe('') })
    await waitFor(() => expect(said).toEqual(['Regim de citire.']))
    expect(readTray()).toEqual([])
    await waitFor(() => expect(result.current.items).toEqual([]))
    expect(result.current.held.size).toBe(0)
  })

  it('данные экрана сменились — состояние спрошено заново; комментарий виден сразу', async () => {
    writeTray([ref(1)])
    const f = vi.fn(async () => reply({ items: [now({ id: 1 })], gone: [] }))
    vi.stubGlobal('fetch', f as unknown as typeof fetch)
    const { result, rerender } = renderHook(({ s }) => useTray(s), { initialProps: { s: 1 } })
    await waitFor(() => expect(f).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(result.current.items).toHaveLength(1))
    rerender({ s: 2 })
    await waitFor(() => expect(f).toHaveBeenCalledTimes(2))
    act(() => result.current.note(1, 'vrea joi'))
    expect(result.current.items[0]!.comment).toBe('vrea joi')
  })
})
