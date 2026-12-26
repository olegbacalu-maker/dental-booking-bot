import { afterEach, describe, expect, it, vi } from 'vitest'
import { fromOf } from './move'
import { withWas, type Was } from './was'

const SEEN: Was = { date: '2026-12-28', time: '09:00', status: 'confirmed' }
const sent = async (id: number, was?: Was, ok = true) => {
  let body: unknown = null
  await withWas(id, was, (w) => { body = w; return ok ? Promise.resolve(1) : Promise.reject(new Error('409')) }).catch(() => 0)
  return body
}

describe('«было» команды визиту', () => {
  afterEach(() => vi.useRealTimers())

  it('уходит то, что было на экране; без него — ничего', async () => {
    expect(await sent(1, SEEN)).toEqual({ was: SEEN })
    expect(await sent(2)).toEqual({})
  })

  it('второй щелчок по тому же кадру после своей команды — без «было», чужой визит — с ним', async () => {
    await sent(1, SEEN)
    expect(await sent(1, SEEN)).toEqual({})
    expect(await sent(1, { date: SEEN.date, time: SEEN.time, doctor: 'd2' })).toEqual({})
    expect(await sent(2, SEEN)).toEqual({ was: SEEN })
  })

  it('экран показал новое состояние или вышло время — снова с «было»', async () => {
    vi.useFakeTimers()
    await sent(1, SEEN)
    const next = { ...SEEN, status: 'waiting' }
    expect(await sent(1, next)).toEqual({ was: next })
    await sent(3, SEEN)
    vi.advanceTimersByTime(6000)
    expect(await sent(3, SEEN)).toEqual({ was: SEEN })
  })

  it('отказ своей командой не считается', async () => {
    await sent(1, SEEN, false)
    expect(await sent(1, SEEN)).toEqual({ was: SEEN })
  })

  it('место «откуда»: у плитки — день экрана, у карточки лотка — её день, у ничьей колонки врача нет', () => {
    const d = { id: 1, dk: 'd2', min: 605, dur: 30, nm: 'X' }
    expect(fromOf(d, '2026-12-28')).toEqual({ date: '2026-12-28', time: '10:05', doctor: 'd2' })
    expect(fromOf({ ...d, date: '2026-12-20' }, '2026-12-28').date).toBe('2026-12-20')
    expect(fromOf({ ...d, dk: '' }, '2026-12-28')).toEqual({ date: '2026-12-28', time: '10:05' })
  })
})
