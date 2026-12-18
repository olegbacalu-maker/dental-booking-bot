import { useRouteLoaderData } from 'react-router'
import type { MountNode } from '../../app/doc'
import type { DashCanvasModel, DashColumn } from './dash'
import type { DayGroup, DayModel } from './day'

/* Кого показывать на «Programări». Отбирает браузер: сервер всегда отдаёт весь день, и окна записи и переноса
   видят всех врачей, а не только показанных. */

const KEY = 'dp_docs'
const NONE: readonly string[] = []
/** Набор сменили не с самого экрана дня. */
export const PICKED = 'dp:docs'

type Docs = readonly { id: string }[]

/** Группа в памяти компьютера — номером: состав правят в настройках, и компьютер видит новый. */
export interface GroupPick {
  g: string
  /** Добавленные к группе галочкой. */
  plus: readonly string[]
}

/** Свой набор врачей или группа. */
export type Pick = readonly string[] | GroupPick

/** Группа на кнопке шапки. */
export interface ShownGroup {
  id: string
  name: string
  n: number
  plus: number
}

export const NO_GROUPS: readonly DayGroup[] = []
const strs = (v: unknown[]): string[] => v.filter((x): x is string => typeof x === 'string')
const isGroup = (p: Pick): p is GroupPick => !Array.isArray(p)

/** Набор врачей этого компьютера; пусто — все. Один врач здесь не хранится: он живёт в адресе своего дня. */
export function readPick(): Pick {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    if (Array.isArray(v)) return strs(v)
    if (v && typeof v === 'object' && 'g' in v && typeof v.g === 'string') {
      return { g: v.g, plus: 'plus' in v && Array.isArray(v.plus) ? strs(v.plus) : NONE }
    }
    return NONE
  } catch {
    return NONE
  }
}

export function savePick(p: Pick): void {
  try {
    if (isGroup(p)) localStorage.setItem(KEY, JSON.stringify({ g: p.g, plus: p.plus }))
    else if (p.length > 1) localStorage.setItem(KEY, JSON.stringify(p))
    else localStorage.removeItem(KEY)
  } catch { /* приватный режим: выбор живёт до закрытия экрана */ }
}

/** Врачи группы, которые есть в этом дне, в порядке справочника. */
export function members(g: DayGroup, docs: Docs): string[] {
  return docs.filter((d) => g.doctors.includes(d.id)).map((d) => d.id)
}

function groupIn(p: Pick, docs: Docs, groups: readonly DayGroup[]): { g: DayGroup; base: string[] } | null {
  const g = isGroup(p) ? groups.find((x) => x.id === p.g) : undefined
  const base = g ? members(g, docs) : []
  return g && base.length ? { g, base } : null
}

/** Отмеченные в порядке справочника; отмечены все — пусто, то есть «все». */
export function orAll(ids: readonly string[], docs: Docs): readonly string[] {
  const on = docs.filter((d) => ids.includes(d.id)).map((d) => d.id)
  return on.length === docs.length ? NONE : on
}

/** Набор из памяти на врачей этого дня: удалённые и выключенные выпали, осталось меньше двух — все; группы нет — все. */
export function remembered(p: Pick, docs: Docs, groups: readonly DayGroup[] = NO_GROUPS): readonly string[] {
  const at = groupIn(p, docs, groups)
  if (isGroup(p) && !at) return NONE
  const on = orAll([...at?.base ?? [], ...isGroup(p) ? p.plus : p], docs)
  return on.length > 1 ? on : NONE
}

/** Отмеченное — в память: группа держится, пока отмечены все её врачи, сверх них — добавленные. */
export function pickOf(ids: readonly string[], docs: Docs, groups: readonly DayGroup[], was: Pick): Pick {
  const on = orAll(ids, docs)
  const at = on.length ? groupIn(was, docs, groups) : null
  return at && at.base.every((id) => on.includes(id)) ? { g: at.g.id, plus: on.filter((id) => !at.base.includes(id)) } : on
}

/** Что сказать на кнопке шапки о показанных `ids`: группа и её число, или «+N» — сколько добавлено к ней галочкой. */
export function groupOf(ids: readonly string[], p: Pick, docs: Docs, groups: readonly DayGroup[]): ShownGroup | null {
  const at = ids.length ? groupIn(p, docs, groups) : null
  if (!at || !at.base.every((id) => ids.includes(id))) return null
  return { id: at.g.id, name: at.g.name, n: ids.length, plus: ids.length - at.base.length }
}

/** Запись врача, которого набор компьютера прячет: он добавляется в показ, иначе запись пропала бы с глаз. */
export function showDoctor(dk: string, docs: Docs, groups: readonly DayGroup[] = NO_GROUPS): void {
  const was = readPick()
  /* окна записи групп не знают: врач ложится к группе, а покажет его день, если группа жива */
  if (isGroup(was) && !groups.some((g) => g.id === was.g)) {
    if (was.plus.includes(dk) || !docs.some((d) => d.id === dk)) return
    savePick({ g: was.g, plus: [...was.plus, dk] })
    window.dispatchEvent(new Event(PICKED))
    return
  }
  const now = remembered(was, docs, groups)
  if (!now.length || now.includes(dk) || !docs.some((d) => d.id === dk)) return
  savePick(pickOf([...now, dk], docs, groups, was))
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

/** Правит ли вошедший группы врачей: тот, кто правит настройки клиники. */
export function useEditsGroups(): boolean {
  const who = (useRouteLoaderData('doc') as MountNode | undefined)?.shell?.identity
  return !who || (who.can.clinic ?? who.can.settings)
}
