import type { DashCanvasModel, DashColumn } from './dash'

/** «Primul loc liber»: ближайший свободный целый час врача по канве на экране — подсказка, правду говорит сервер. */
export interface FreeSlot {
  dk: string
  name: string
  initials: string
  hue: string
  /** Час «HH:00» или `null` — свободных целых часов нет. */
  hour: string | null
}

/** Первый открытый час колонки, не ниже `fromHour`, не задетый блоками — и заметкой стойки: она тоже занимает кресло. */
export function firstFreeHour(col: DashColumn, hours: number[], fromHour: number): number | null {
  for (let i = 0; i < hours.length; i++) {
    const h = hours[i]!
    if (h < fromHour || !col.cells[i]) continue
    const taken = col.blocks.some((b) => b.top < i + 1 && b.top + b.height > i)
    if (!taken) return h
  }
  return null
}

/** По колонкам врачей, не сирот; `now` — часы клиники у сегодняшнего дня (в 11:01 — с 12:00), иначе `null`. */
export function freeSlots(canvas: DashCanvasModel, now: { hh: number; mm: number } | null): FreeSlot[] {
  const from = now === null ? 0 : now.mm > 0 ? now.hh + 1 : now.hh
  const hours = canvas.hours.map((h) => h.h)
  return canvas.columns
    .filter((c) => c.id !== null && !c.orphan)
    .map((c) => {
      const h = c.off ? null : firstFreeHour(c, hours, from)
      return { dk: c.id!, name: c.name, initials: c.initials, hue: c.hue,
        hour: h === null ? null : `${String(h).padStart(2, '0')}:00` }
    })
}
