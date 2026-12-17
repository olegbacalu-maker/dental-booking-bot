import { useRouteLoaderData } from 'react-router'
import type { MountNode } from '../../app/doc'
import type { DashCanvasModel, DashColumn } from './dash'
import type { DayModel } from './day'

/* Кого показывать на «Programări». Отбирает браузер: сервер всегда отдаёт весь день, и окна записи и переноса
   видят всех врачей, а не только показанных. */

const KEY = 'dp_docs'
const NONE: readonly string[] = []
/** Набор сменили не с самого экрана дня. */
export const PICKED = 'dp:docs'

type Docs = readonly { id: string }[]

/** Набор врачей этого компьютера; пусто — все. Один врач здесь не хранится: он живёт в адресе своего дня. */
export function readPick(): readonly string[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : NONE
  } catch {
    return NONE
  }
}

export function savePick(ids: readonly string[]): void {
  try {
    if (ids.length > 1) localStorage.setItem(KEY, JSON.stringify(ids))
    else localStorage.removeItem(KEY)
  } catch { /* приватный режим: выбор живёт до закрытия экрана */ }
}

/** Отмеченные в порядке справочника; отмечены все — пусто, то есть «все». */
export function orAll(ids: readonly string[], docs: Docs): readonly string[] {
  const on = docs.filter((d) => ids.includes(d.id)).map((d) => d.id)
  return on.length === docs.length ? NONE : on
}

/** Набор из памяти на врачей этого дня: удалённые и выключенные выпали, осталось меньше двух — все. */
export function remembered(ids: readonly string[], docs: Docs): readonly string[] {
  const on = orAll(ids, docs)
  return on.length > 1 ? on : NONE
}

/** Запись врача, которого набор компьютера прячет: он добавляется в показ, иначе запись пропала бы с глаз. */
export function showDoctor(dk: string, docs: Docs): void {
  const now = remembered(readPick(), docs)
  if (!now.length || now.includes(dk) || !docs.some((d) => d.id === dk)) return
  savePick(orAll([...now, dk], docs))
  window.dispatchEvent(new Event(PICKED))
}

/** Канва показанных врачей. Колонки без врача справочника видны только среди всех; пустой сетки не бывает. */
export function pickCanvas(c: DashCanvasModel, ids: readonly string[]): DashCanvasModel {
  const columns = c.columns.filter((x) => x.id !== null && ids.includes(x.id))
  return columns.length ? { ...c, columns, tight: columns.length > 4 } : c
}

/** Строка окошка выбора. */
export interface PickRowView {
  id: string
  name: string
  room: string
  /** «08–19» по приёмным часам дня; пусто — врач в этот день не принимает. */
  hours: string
  count: number
  off: boolean
  hue: string
  photo: string
  initials: string
}

const p2 = (n: number) => String(n).padStart(2, '0')

function hoursOf(c: DashCanvasModel, col: DashColumn | undefined): string {
  const open = c.hours.filter((_, i) => col?.cells[i] === true)
  return open.length ? `${p2(open[0]!.h)}–${p2(open.at(-1)!.h + 1)}` : ''
}

/** Врачи дня строками окошка: порядок клиники, не принимающие в этот день — в конце. */
export function pickRows(m: DayModel): PickRowView[] {
  const rows = m.doctors.map((d) => {
    const col = m.canvas.columns.find((x) => x.id === d.id)
    return {
      id: d.id, name: d.name, room: col?.room ?? (d.rooms ?? []).filter((r) => !r.control).map((r) => r.name).join(', '),
      hours: hoursOf(m.canvas, col), count: col?.count ?? 0, off: col?.off ?? false,
      hue: col?.hue ?? '', photo: col?.photo ?? '', initials: col?.initials ?? '',
    }
  })
  return [...rows.filter((r) => r.hours), ...rows.filter((r) => !r.hours)]
}

/** Видит ли вошедший весь журнал: врачу без этого права выбирать не из кого, и набор компьютера не его. */
export function useSeesAll(): boolean {
  const who = (useRouteLoaderData('doc') as MountNode | undefined)?.shell?.identity
  return !who || who.can.schedule_all
}
