import { asApiError } from '../services/api'

/** Тронутое в форме: `now` — набранное, `was` — что экран показывал до правки. Прочие поля берутся из записи,
 *  поэтому чужое действие на том же экране набранного не гасит, а сервер пишет только тронутое. */
export interface Touched {
  was: Record<string, string>
  now: Record<string, string>
}

export type TouchedBody = Record<string, unknown> & { was: Record<string, unknown> }

export const UNTOUCHED: Touched = { was: {}, now: {} }

export function touch(t: Touched, k: string, v: string, shown: string): Touched {
  const was = t.was[k] ?? shown
  const next: Touched = { was: { ...t.was, [k]: was }, now: { ...t.now, [k]: v } }
  if (v === was) {
    delete next.was[k]
    delete next.now[k]
  }
  return next
}

/** Поля формы на экране: запись, поверх неё — набранное. */
export const overlay = <T extends object>(saved: T, t: Touched): T => ({ ...saved, ...t.now })

/** Есть ли в форме то, чего нет в записи (пробелы по краям сервер срежет). */
export const isTouched = (t: Touched, saved: object): boolean =>
  Object.entries(t.now).some(([k, v]) => v.trim() !== ((saved as Record<string, string | undefined>)[k] ?? '').trim())

export const touchedBody = (t: Touched): TouchedBody => ({ ...t.now, was: { ...t.was } })

/** Отказ «запись изменилась»: новые значения полей от сервера, иначе `null`. */
export function staleOf(e: unknown): Record<string, unknown> | null {
  const f = e === null ? null : asApiError(e).failure
  if (f?.kind !== 'conflict' || f.code !== 'card_stale') return null
  return (f.data as { now?: Record<string, unknown> } | undefined)?.now ?? {}
}

/** Человек прочёл отказ с новым значением: следующая запись сверяется уже с ним, набранное остаётся. */
export function rebase(t: Touched, fresh: Record<string, unknown>): Touched {
  const was = { ...t.was }
  for (const k of Object.keys(t.now)) if (typeof fresh[k] === 'string') was[k] = fresh[k]
  return { ...t, was }
}
