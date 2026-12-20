import { describe, expect, it } from 'vitest'
import { FREE_MIN, freeFrom, freeLabel, freeSlots, freeStart } from './free'
import { CONTROL, hhmm } from './move'
import type { DashBlock, DashCanvasModel, DashColumn } from './dash'

/* «Свободен с» — одна функция шапки колонки и «Primul loc liber». */

let seq = 1
function appt(at: string, dur: number, room_id?: string): DashBlock {
  const [h, m] = at.split(':').map(Number)
  return { id: seq++, kind: 'appt', min: h! * 60 + m!, dur, busy: true, top: 0, height: 1, col: 0, of: 1,
    time: at, movable: true, title: '', label: '', status: 'confirmed', ...(room_id ? { room_id } : {}) } as unknown as DashBlock
}

function note(at: string, dur: number): DashBlock {
  return { ...appt(at, dur), kind: 'note' } as DashBlock
}

const HOURS = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18]

function col(over: Partial<DashColumn> = {}): DashColumn {
  return {
    key: 'd1', id: 'd1', name: 'Dr. Ion Rusu', orphan: false, spec: 'Terapie', off: false,
    hue: '#2e8b57', photo: '', initials: 'IR', count: 0, free: null, occupancy: null,
    title: '', cells: HOURS.map(() => true), blocks: [], relink: null, ...over,
  }
}

const at = (c: DashColumn, from: number) => {
  const m = freeFrom(c, HOURS, from)
  return m === null ? null : hhmm(m)
}

describe('freeFrom', () => {
  it('завтра и дальше — с начала дня: 08:00', () => {
    expect(at(col(), 0)).toBe('08:00')
  })
  it('сегодня в 13:25 врач свободен с утра — 13:25, а не 08:00', () => {
    expect(at(col(), 13 * 60 + 25)).toBe('13:25')
  })
  it('между делениями «сейчас» — ближайшие пять минут вперёд', () => {
    expect(at(col(), 13 * 60 + 27)).toBe('13:30')
  })
  it('завтра утренний визит 08:00–09:00 — с его конца', () => {
    expect(at(col({ blocks: [appt('08:00', 60)] }), 0)).toBe('09:00')
  })
  it(`окно короче ${FREE_MIN} минут не в счёт`, () => {
    expect(at(col({ blocks: [appt('08:00', 50), appt('09:00', 60)] }), 0)).toBe('10:00')
  })
  it('врач с Control: визит в полосе Control свободного времени не отнимает', () => {
    const rooms = [{ id: 'r1', name: 'Cabinet 1' }, { id: CONTROL, name: 'Control', control: true }]
    expect(at(col({ rooms, blocks: [appt('13:25', 15, CONTROL)] }), 13 * 60 + 25)).toBe('13:25')
  })
  it('врач с Control: основная занята — Control свободным не считается', () => {
    const rooms = [{ id: 'r1', name: 'Cabinet 1' }, { id: CONTROL, name: 'Control', control: true }]
    expect(at(col({ rooms, blocks: [appt('13:00', 60, 'r1')] }), 13 * 60)).toBe('14:00')
  })
  it('два кабинета: свободен, пока свободен хоть один', () => {
    const rooms = [{ id: 'r1', name: 'Cabinet 1' }, { id: 'r2', name: 'Cabinet 2' }]
    expect(at(col({ rooms, blocks: [appt('08:00', 120, 'r1')] }), 0)).toBe('08:00')
  })
  it('заметка стойки занимает все кабинеты', () => {
    const rooms = [{ id: 'r1', name: 'Cabinet 1' }, { id: 'r2', name: 'Cabinet 2' }]
    expect(at(col({ rooms, blocks: [note('08:00', 60)] }), 0)).toBe('09:00')
  })
  it('закрытые часы пропускаются, окно не заходит за конец приёма', () => {
    const cells = HOURS.map((h) => h >= 10 && h < 12)
    expect(at(col({ cells }), 0)).toBe('10:00')
    expect(at(col({ cells }), 11 * 60 + 45)).toBeNull()
  })
  it('выключенный врач и сирота — нет', () => {
    expect(at(col({ off: true }), 0)).toBeNull()
    expect(at(col({ orphan: true, id: null }), 0)).toBeNull()
  })
})

describe('freeLabel: пациент в кабинете', () => {
  const NOW = 11 * 60 + 40
  const inside = (t: string, dur: number, room_id?: string) => ({ ...appt(t, dur, room_id), status: 'arrived' }) as DashBlock
  const word = (c: DashColumn, from = NOW, today = true) => freeLabel(c, HOURS, from, today).text
  const CTL = { id: CONTROL, name: 'Control', control: true }

  it('визит 11:00–11:30 затянулся, следующий в 12:30 — «în cabinet»; ушёл — «liber acum»', () => {
    expect(word(col({ blocks: [inside('11:00', 30), appt('12:30', 30)] }))).toBe('în cabinet')
    expect(word(col({ blocks: [{ ...inside('11:00', 30), status: 'done' } as DashBlock, appt('12:30', 30)] }))).toBe('liber acum')
  })
  it('два кабинета: вторая дорожка пуста — «liber acum», заняты обе — «în cabinet»', () => {
    const rooms = [{ id: 'r1', name: 'Cabinet 1' }, { id: 'r2', name: 'Cabinet 2' }]
    expect(word(col({ rooms, blocks: [inside('11:00', 30, 'r1')] }))).toBe('liber acum')
    expect(word(col({ rooms, blocks: [inside('11:00', 30, 'r1'), inside('11:00', 30, 'r2')] }))).toBe('în cabinet')
  })
  it('пациент Control основную дорожку не держит, а пациент основной — держит и при пустом Control', () => {
    const rooms = [{ id: 'r1', name: 'Cabinet 1' }, CTL]
    expect(word(col({ rooms, blocks: [inside('11:00', 15, CONTROL)] }))).toBe('liber acum')
    expect(word(col({ rooms, blocks: [inside('11:00', 30, 'r1')] }))).toBe('în cabinet')
  })
  it('пришёл раньше своей записи и уже в кабинете — «în cabinet»', () => {
    expect(word(col({ blocks: [inside('14:00', 30)] }))).toBe('în cabinet')
  })
  it('другой день, час по расписанию и «Primul loc liber» — без изменений', () => {
    expect(word(col({ blocks: [inside('11:00', 30)] }), 0, false)).toBe('liber 08:00')
    expect(word(col({ blocks: [inside('11:30', 30)] }))).toBe('liber 12:00')
    expect(at(col({ blocks: [inside('11:00', 30)] }), NOW)).toBe('11:40')
  })
})

describe('freeStart', () => {
  it('сегодня — минута «сейчас», другой день — полночь', () => {
    expect(freeStart('2026-12-18', { day: '2026-12-18', hh: 13, mm: 25 })).toBe(13 * 60 + 25)
    expect(freeStart('2026-12-19', { day: '2026-12-18', hh: 13, mm: 25 })).toBe(0)
  })
})

describe('freeSlots («Primul loc liber»)', () => {
  const canvas = (columns: DashColumn[]): DashCanvasModel => ({
    date: '2026-12-18', empty: false, base_min: 480, tight: false,
    hours: HOURS.map((h) => ({ h, label: `${h}:00`, now: false })), bands: { top: null, bottom: null }, columns })
  it('та же функция, что у шапки: 13:25 сегодня, сирота не в списке, у выключенного часа нет', () => {
    const rows = freeSlots(canvas([
      col(),
      col({ key: 'x', id: null, orphan: true }),
      col({ key: 'off', id: 'd9', off: true }),
    ]), 13 * 60 + 25)
    expect(rows.map((r) => [r.dk, r.hour])).toEqual([['d1', '13:25'], ['d9', null]])
  })
})
