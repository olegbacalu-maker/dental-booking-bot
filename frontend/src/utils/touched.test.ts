import { describe, expect, it } from 'vitest'
import { isTouched, touched } from './touched'

describe('touched', () => {
  it('только изменённые поля, с прежним значением рядом', () => {
    const base = { a: 'x', docs: ['d1'], n: 1 }
    expect(touched(base, { a: 'x', docs: ['d1', 'd2'], n: 2 })).toEqual(
      { was: { docs: ['d1'], n: 1 }, now: { docs: ['d1', 'd2'], n: 2 } })
    expect(isTouched(touched(base, { ...base, docs: ['d1'] }))).toBe(false)
  })

  it('поля не было у экрана — в «было» его нет: сравнивать серверу не с чем', () => {
    const base: { a: string; recall?: number } = { a: 'x' }
    expect(touched(base, { a: 'x', recall: 3 })).toEqual({ was: {}, now: { recall: 3 } })
  })
})
