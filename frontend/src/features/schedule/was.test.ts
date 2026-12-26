import { afterEach, describe, expect, it, vi } from 'vitest'
import { fromOf } from './move'
import { withWas, type Was } from './was'

const SEEN: Was = { date: '2026-12-28', time: '09:00', status: 'confirmed' }
const sent = async (id: number, seen: Was, ok = true, change: Partial<Was> = { status: 'waiting' }) => {
  let body: unknown = null
  await withWas(id, seen, change, (w) => { body = w; return ok ? Promise.resolve(1) : Promise.reject(new Error('409')) }).catch(() => 0)
  return body
}

describe('«было» команды визиту', () => {
  afterEach(() => vi.useRealTimers())

  it('уходит то, что было на экране', async () => {
    expect(await sent(1, SEEN)).toEqual(SEEN)
  })

  it('второй щелчок по тому же кадру — «было» уже после своей команды; чужому визиту — как на экране', async () => {
    await sent(1, SEEN)
    expect(await sent(1, SEEN, true, { time: '10:00' })).toEqual({ ...SEEN, status: 'waiting' })
    expect(await sent(1, SEEN)).toEqual({ ...SEEN, time: '10:00', status: 'waiting' })
    expect(await sent(2, SEEN)).toEqual(SEEN)
  })

  it('перенёс и тут же отметил, не дождавшись ответа: вторая команда ждёт первую и знает новое место', async () => {
    const log: unknown[] = []
    let done: () => void = () => undefined
    const move = withWas(1, SEEN, { time: '11:00', doctor: 'd3' }, (w) => { log.push(w); return new Promise<void>((r) => { done = r }) })
    const mark = withWas(1, SEEN, { status: 'noshow' }, (w) => { log.push(w); return Promise.resolve() })
    await Promise.resolve()
    expect(log).toEqual([SEEN])
    done()
    await Promise.all([move, mark])
    expect(log).toEqual([SEEN, { ...SEEN, time: '11:00', doctor: 'd3' }])
  })

  it('экран показал новое состояние или вышло время — снова с «было»', async () => {
    vi.useFakeTimers()
    await sent(1, SEEN)
    const next = { ...SEEN, status: 'waiting' }
    expect(await sent(1, next)).toEqual(next)
    await sent(3, SEEN)
    vi.advanceTimersByTime(6000)
    expect(await sent(3, SEEN)).toEqual(SEEN)
  })

  it('отказ своей командой не считается', async () => {
    await sent(1, SEEN, false)
    expect(await sent(1, SEEN)).toEqual(SEEN)
  })

  it('место «откуда»: у плитки — день экрана, у карточки лотка — её день, у ничьей колонки врача нет', () => {
    const d = { id: 1, dk: 'd2', min: 605, dur: 30, nm: 'X' }
    expect(fromOf(d, '2026-12-28')).toEqual({ date: '2026-12-28', time: '10:05', doctor: 'd2' })
    expect(fromOf({ ...d, date: '2026-12-20' }, '2026-12-28').date).toBe('2026-12-20')
    expect(fromOf({ ...d, dk: '' }, '2026-12-28')).toEqual({ date: '2026-12-28', time: '10:05' })
  })
})
