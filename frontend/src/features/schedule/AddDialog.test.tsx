import { act, cleanup, fireEvent, render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../../services/api'
import { AddDialog, type AddPreset } from './AddDialog'
import { day, type DayForm } from './day'

/* Час, который никто не назвал. Часы браузера здесь отстают от клиники на годы: правда — `form.now`. */

const DAY = '2026-12-17'
const hours = (a: number, b: number) =>
  Array.from({ length: b - a }, (_, i) => `${String(a + i).padStart(2, '0')}:00`)

const formAt = (now: string, over: Partial<DayForm> = {}): DayForm => ({
  doctors: [{ id: 'd2', name: 'Dr. Ion', spec: '' }, { id: 'd3', name: 'Dr. Ana', spec: '' }],
  times: { d2: hours(8, 18), d3: ['10:00', '12:00', '14:00', '15:00'] },
  hours: hours(8, 20),
  services: [{ id: 'consult', label: 'Consultație' }],
  doctor: 'd2', time: '', birth_max: DAY, now: `${DAY}T${now}`, got: Date.now(),
  ...over,
})

const show = (form: DayForm, preset?: AddPreset, date = DAY) => render(
  <AddDialog open form={form} date={date} of="" busy={false} preset={preset}
             onClose={() => {}} onAdd={async () => true} />)

const hourBox = () => document.querySelector('dialog .dp-hourpick select') as HTMLSelectElement
/** Час в поле и в строке под заголовком: поле с часом не из списка браузер молча ставит на первый. */
const shown = () => {
  const head = /· (\d\d:\d\d)/.exec(document.querySelector('dialog .dp-when')?.textContent ?? '')?.[1]
  return head?.slice(0, 2) === hourBox().value.slice(0, 2) ? head : `${hourBox().value} / ${head}`
}
const dateBox = () => document.querySelector('dialog input[type=date]') as HTMLInputElement
const doctorBox = () => document.querySelector('dialog select[aria-label="Medic"]') as HTMLSelectElement
const set = (el: HTMLElement, value: string) => act(async () => { fireEvent.change(el, { target: { value } }) })

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date('2020-01-01T03:00:00Z'))
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks() })

describe('окно записи: час, который никто не назвал', () => {
  it.each([
    ['до открытия', '06:40:00', '08:00'],
    ['посреди часа', '12:15:00', '13:00'],
    ['за секунду до часа', '12:59:59', '13:00'],
    ['ровно в начале часа: он уже идёт', '13:00:00', '14:00'],
    ['последний час идёт', '17:05:00', '08:00'],
    ['после конца дня', '21:30:00', '08:00'],
  ])('сегодня, %s (%s) — %s', (_, now, want) => {
    show(formAt(now))
    expect(shown()).toBe(want)
    expect(dateBox().value).toBe(DAY)
  })

  it('перерыв врача: первый час после него', () => {
    show(formAt('12:15:00', { times: { d2: ['09:00', '12:00', '14:00', '15:00'] } }))
    expect(shown()).toBe('14:00')
  })

  it('прошедшие часы остаются в списке и выбираются', async () => {
    show(formAt('12:15:00'))
    expect(Array.from(hourBox().options, (o) => o.value)).toEqual(hours(8, 18))
    await set(hourBox(), '09:00')
    expect(shown()).toBe('09:00')
  })

  it('день экрана другой — первый час дня, и вчера тоже', () => {
    show(formAt('12:15:00'), undefined, '2026-12-18')
    expect(shown()).toBe('08:00')
    cleanup()
    show(formAt('12:15:00'), undefined, '2026-12-16')
    expect(shown()).toBe('08:00')
  })

  it('названное время — как назвали, даже прошедшее: клетка, календарь, следующий визит', () => {
    show(formAt('12:15:00'), { time: '09:30' })
    expect(shown()).toBe('09:30')
    cleanup()
    show(formAt('12:15:00', { time: '10:15' }))
    expect(shown()).toBe('10:15')
  })

  it('смена врача: нетронутый час — ближайший у нового, выбранный держится', async () => {
    show(formAt('12:15:00'))
    await set(doctorBox(), 'd3')
    expect(shown()).toBe('14:00')
    await set(doctorBox(), 'd2')
    expect(shown()).toBe('13:00')
    await set(hourBox(), '15:00')
    await set(doctorBox(), 'd3')
    expect(shown()).toBe('15:00')
  })

  it('смена даты: завтра — первый час, снова сегодня — ближайший; выбранный час держится', async () => {
    vi.spyOn(day, 'get').mockImplementation(async (at) => ({
      data: { date: at, form: formAt('12:15:00') } as Awaited<ReturnType<typeof day.get>>['data'],
      code: '', text: '', tone: 'ok' }))
    show(formAt('12:15:00'))
    await set(dateBox(), '2026-12-18')
    await waitFor(() => expect(shown()).toBe('08:00'))
    await set(dateBox(), DAY)
    expect(shown()).toBe('13:00')
    await set(hourBox(), '10:00')
    await set(dateBox(), '2026-12-18')
    expect(shown()).toBe('10:00')
  })

  it('день простоял открытым три часа — час от «сейчас», а не от загрузки', async () => {
    vi.spyOn(api, 'get').mockResolvedValue({
      data: { date: DAY, form: formAt('12:15:00', { got: 0 }) }, code: '', text: '', tone: 'ok' })
    const { data } = await day.get(DAY, '')
    vi.setSystemTime(new Date('2020-01-01T06:00:00Z'))
    show(data.form as DayForm)
    expect(shown()).toBe('16:00')
  })

  it('день пришёл ответом команды — возраст считается и от него', async () => {
    vi.spyOn(api, 'post').mockResolvedValue({
      data: { date: DAY, form: formAt('09:10:00', { got: 0 }) }, code: '', text: '', tone: 'ok' })
    const { data } = await day.status(DAY, '', '', 1, 'done', undefined, { date: DAY, time: '09:00' })
    vi.setSystemTime(new Date('2020-01-01T04:00:00Z'))
    show(data.form as DayForm)
    expect(shown()).toBe('11:00')
  })

  it('открытое окно час само не двигает', () => {
    const form = formAt('12:59:00')
    const { rerender } = show(form)
    vi.setSystemTime(new Date('2020-01-01T03:05:00Z'))
    rerender(<AddDialog open form={form} date={DAY} of="" busy preset={undefined}
                        onClose={() => {}} onAdd={async () => true} />)
    expect(shown()).toBe('13:00')
  })

  it('ответ без часов сервера — первый час дня', () => {
    const form = formAt('12:15:00')
    delete form.now
    show(form)
    expect(shown()).toBe('08:00')
  })
})
