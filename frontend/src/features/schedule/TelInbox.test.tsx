import { cleanup, fireEvent, render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { TelInboxModel, TelRow } from './dash'
import { TelInbox } from './TelInbox'

/* Полоса «пришло с телефона»: спорное раскрыто с кнопками, вошедшее — одной строкой. Слова — из `texts.md` › 11. */

const TODAY = '2026-12-30'

const row = (over: Partial<TelRow> = {}): TelRow => ({
  id: 'a', op: 'programeaza', by: 'Ana', who: { name: 'Tudor Probă', phone: '060000071', nou: true },
  why: { cod: 'ocupat', who: 'Nina Model', at: '2026-12-29T19:10' }, acts: ['renunta', 'alege'],
  ask: { la: `${TODAY}T10:30`, dk: 'd2', med: 'Dr. Exemplu', serv: 'Consultație', mark: '', cine: '' }, ...over,
})
const VIZ = { id: 7, la: `${TODAY}T13:00`, dk: 'd2', med: 'Dr. Model', st: 'confirmed' }
const MOVE = { la: `${TODAY}T16:00`, dk: 'd2', med: 'Dr. Model', serv: '', mark: '', cine: '' }
const NONE = { la: '', dk: '', med: '', serv: '', mark: '', cine: '' }
const done = (id: string, name: string, viz: number, op = 'programeaza') =>
  ({ id, op, by: 'Ana', at: `${TODAY}T07:00`, viz, name, la: `${TODAY}T11:30`, med: 'Dr. Exemplu', serv: 'Control' })
const model = (open: TelRow[], over: Partial<TelInboxModel> = {}): TelInboxModel =>
  ({ open, n_open: open.length, done: [], n_done: 0, ...over })

const show = (m: TelInboxModel | undefined, busy = false) => {
  const onAct = vi.fn()
  render(<MemoryRouter><TelInbox m={m} busy={busy} onAct={onAct} /></MemoryRouter>)
  return onAct
}
const q = (s: string) => document.querySelector(s)?.textContent
const lines = (r: TelRow) => { show(model([r])); return [q('.tel-w'), q('.tel-a'), q('.tel-y')] }
const words = () => [...document.querySelectorAll('.tel-btn')].map((b) => b.textContent)

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date(2026, 11, 30, 9, 0))
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe('полоса «пришло с телефона»', () => {
  it('ничего не приходило — полосы нет', () => {
    show(undefined)
    expect(document.querySelector('.tel-in')).toBeNull()
  })

  it('шапка: связи не было — срок словами; счёт называет всех, а не строки', () => {
    show(model([row()], { n_open: 60, from: '2026-12-29T19:02', to: `${TODAY}T08:05` }))
    expect(q('.tel-t b')).toBe('De pe telefon, cât programul nu a avut legătură')
    expect(q('.tel-t small')).toBe('de ieri, 19:02, până azi, 08:05')
    expect(q('.tel-n')).toBe('60 de rezolvat')
  })

  it('связь была — простой заголовок, один вопрос — «una»', () => {
    show(model([row()]))
    expect([q('.tel-t'), q('.tel-n')]).toEqual(['De pe telefon', 'una de rezolvat'])
  })

  it('запись на занятый час: кто просит, чего, кем занято', () => {
    expect(lines(row())).toEqual(['Tudor Probă · pacient nou · 060000071', 'Cerut: azi, 10:30, Dr. Exemplu, Consultație',
      'Ora este ocupată: Nina Model, scrisă aici ieri, 19:10'])
    expect(words()).toEqual(['Renunță', 'Alege altă oră'])
  })

  it('занявший пришёл тоже с телефона — без «scrisă aici»; чужой врачу — без имени', () => {
    expect(lines(row({ why: { cod: 'ocupat', who: 'Nina Model' } }))[2]).toBe('Ora este ocupată: Nina Model')
    cleanup()
    expect(lines(row({ why: { cod: 'ocupat' } }))[2]).toBe('Ora este ocupată')
    cleanup()
    expect(lines(row({ why: { cod: 'ocupat', free: true } }))[2]).toBe('Ora era ocupată, acum este liberă')
  })

  it('перенос, который разошёлся: оба часа на кнопках, у другого дня назван день', () => {
    const r = row({ op: 'muta', who: { name: 'Radu Exemplu', phone: '' }, why: { cod: 'schimbat' }, acts: ['ramane', 'muta'], ask: MOVE, viz: VIZ })
    expect(lines(r)).toEqual(['Radu Exemplu', 'Cerut: mutare azi la 16:00, Dr. Model', 'Mutat între timp aici, la 13:00'])
    expect(words()).toEqual(['Rămâne 13:00', 'Mută la 16:00'])
    cleanup()
    expect(lines({ ...r, viz: { ...VIZ, la: '2027-01-14T13:00' } })[2]).toBe('Mutat între timp aici: joi, 14.01, 13:00')
  })

  it('отмена перенесённого визита называет час на кнопке', () => {
    lines(row({ op: 'anuleaza', why: { cod: 'schimbat' }, acts: ['ramane', 'anuleaza'], ask: { ...NONE, cine: 'pacient' }, viz: VIZ }))
    expect(q('.tel-a')).toBe('Cerut: anulare')
    expect(words()).toEqual(['Rămâne 13:00', 'Anulează vizita de la 13:00'])
  })

  it('«a venit» за вчера: одна строка и одна кнопка', () => {
    const r = row({ op: 'stare', why: { cod: 'nu_azi' }, acts: ['inteles'], ask: { ...NONE, mark: 'a venit' }, viz: { ...VIZ, la: '2026-12-29T09:00' } })
    expect(lines(r).slice(1)).toEqual(['Cerut: „a venit” pentru ieri, 09:00. Nu s-a marcat.', undefined])
    expect(words()).toEqual(['Am înțeles'])
  })

  it('непонятное и отключённый телефон: имя — чей телефон, причина названа', () => {
    expect(lines(row({ op: 'altceva', who: null, why: { cod: 'nou_cod' }, acts: ['inteles'], ask: NONE })))
      .toEqual(['Ana', undefined, 'Programul nu a putut scrie'])
    cleanup()
    expect(lines(row({ who: null, by: '', why: { cod: 'telefon_oprit' } }))).toEqual(['De pe telefon', expect.stringContaining('Cerut:'),
      'Trimis de pe un telefon oprit între timp. Nu s-a scris nimic.'])
  })

  it('кнопка отдаёт действие и строку; команда в полёте запирает все', () => {
    const r = row()
    const onAct = show(model([r]))
    fireEvent.click(document.querySelectorAll('.tel-btn')[1] as HTMLElement)
    expect(onAct).toHaveBeenCalledWith('alege', r)
    cleanup()
    show(model([r]), true)
    expect([...document.querySelectorAll<HTMLButtonElement>('.tel-btn')].every((b) => b.disabled)).toBe(true)
  })

  it('вошедшее — одной строкой с именами; щелчок раскрывает, визит — ссылкой, отменённый — словом', () => {
    show(model([], { done: [done('x', 'Vera Probă', 8), done('y', 'Pavel Machetă', 9, 'anuleaza')], n_done: 2 }))
    expect(document.querySelector('.tel-h')).toBeNull()
    expect(q('.tel-dn')).toBe('De pe telefon · 2 au intrat singure în jurnal · Vera Probă, Pavel Machetă')
    expect(document.querySelector('.tel-e')).toBeNull()
    fireEvent.click(document.querySelector('.tel-d') as HTMLElement)
    const rows = [...document.querySelectorAll('.tel-e li')]
    expect(rows.map((x) => x.textContent)).toEqual(['Vera Probă · azi, 11:30, Dr. Exemplu, Control', 'Pavel Machetă · anulată · azi, 11:30, Dr. Exemplu, Control'])
    expect(rows.map((x) => x.querySelector('a')?.getAttribute('href'))).toEqual([`/admin/all?date=${TODAY}#vizita-8`, undefined])
  })

  it('одно вошло рядом со спорным', () => {
    show(model([row()], { done: [done('x', 'Vera Probă', 8)], n_done: 1 }))
    expect(q('.tel-dn')).toBe('una a intrat singură în jurnal · Vera Probă')
  })
})
