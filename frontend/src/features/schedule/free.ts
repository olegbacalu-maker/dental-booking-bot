import type { DashCanvasModel, DashColumn } from './dash'
import { clashAmong, hhmm, lanesOf } from './move'

/** Порог строки «Liberi · 30 min». */
export const FREE_MIN = 30
const STEP = 5

/** «Primul loc liber»: ближайшее свободное окно врача по канве на экране — подсказка, правду говорит сервер. */
export interface FreeSlot {
  dk: string
  name: string
  initials: string
  hue: string
  hour: string | null
}

/** Минута дня, с которой у врача окно в `need` минут: не раньше `from`, в его часах приёма, по основным дорожкам. */
export function freeFrom(col: DashColumn, hours: number[], from: number, need = FREE_MIN): number | null {
  if (col.off || col.orphan) return null
  const open = new Set(hours.filter((_, i) => col.cells[i]))
  const rooms = col.rooms ?? []
  /* Control свободного времени не даёт: в него пишут только явным выбором */
  const lanes = lanesOf(col.blocks, rooms).filter((_, i) => !rooms[i]?.control)
  const inHours = (t: number) => {
    for (let m = t; m < t + need; m += STEP) if (!open.has(Math.floor(m / 60))) return false
    return true
  }
  for (let t = Math.ceil(from / STEP) * STEP; t < 24 * 60; t += STEP) {
    if (inHours(t) && lanes.some((lane) => clashAmong(lane, t, need, -1) < 0)) return t
  }
  return null
}

const WORDS = { off: 'inactiv', full: 'complet', now: 'liber acum', inside: 'în cabinet', free: 'liber' } as const

/** Пациент в кабинете держит свою дорожку, пока не ушёл: и после конца записи, и раньше её начала. */
function seated(col: DashColumn): DashColumn {
  return { ...col, blocks: col.blocks.map((b) => (
    b.kind === 'appt' && b.status === 'arrived' ? { ...b, min: 0, dur: 24 * 60, busy: true } : b)) }
}

/** Слово «свободен с» — одно у шапки врача и у карточки ряда лиц; `at` — минута окна или `null`. */
export function freeLabel(col: DashColumn, hours: number[], from: number, today: boolean): { at: number | null; text: string } {
  const at = freeFrom(col, hours, from)
  if (at === null) return { at, text: col.off ? WORDS.off : WORDS.full }
  if (!today || at - from >= 5) return { at, text: `${WORDS.free} ${hhmm(at)}` }
  return { at, text: freeFrom(seated(col), hours, from) === at ? WORDS.now : WORDS.inside }
}

export function freeStart(date: string, now: { day: string; hh: number; mm: number }): number {
  return now.day === date ? now.hh * 60 + now.mm : 0
}

export function freeSlots(canvas: DashCanvasModel, from: number): FreeSlot[] {
  const hours = canvas.hours.map((h) => h.h)
  return canvas.columns
    .filter((c) => c.id !== null && !c.orphan)
    .map((c) => {
      const m = freeFrom(c, hours, from)
      return { dk: c.id!, name: c.name, initials: c.initials, hue: c.hue, hour: m === null ? null : hhmm(m) }
    })
}
