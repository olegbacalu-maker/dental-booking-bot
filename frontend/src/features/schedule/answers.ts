import type { DeskAnswer, DeskConfirm } from './desk'
import type { DeskEarlier } from './waitlist'

/* Плашки «пациент ответил» и о местах: новое — только из разницы двух конвертов (в конверте нет «сейчас»);
   первый показ не всплывает ничем — пачка утренних плашек была бы шумом, а не сигналом. */

/** Сколько висит плашка «Vin» (мс). «Nu poate veni» и «Întârzie» висят до крестика. */
export const ANSWER_MS = 8000
/** Плашек в стопке не больше: новая снизу, у угла; лишняя сверху уходит. */
export const ANSWER_MAX = 3

/** Плашка на экране: ответ и ключ его пары. */
export interface AnswerPlate { key: string; a: DeskAnswer }

/**
 * Плашка о месте (Premium, «Locuri eliberate»): пациент попросил место ссылкой из SMS (`want`) или
 * программа перенесла его сама (`auto`). Новое — так же только из разницы двух конвертов
 * (`desk.earlier`), по тем же правилам первого показа и выключенных плашек, что у ответов.
 */
export interface PlaceNote {
  kind: 'want' | 'auto'
  name: string
  /** Место словами сервера: «joi 03.12, 14:00». */
  when: string
  /** Запись, перенесённая на место (`auto`), — для «Deschide vizita». */
  appt?: number | undefined
  /** День места (ISO): окно визита открывается в своём дне. */
  date: string
}

export interface PlacePlate { key: string; p: PlaceNote }

/** Плашка стопки: ответ на напоминание или новость о месте. */
export type Plate = AnswerPlate | PlacePlate

export function isPlacePlate(x: Plate): x is PlacePlate {
  return 'p' in x
}

/** Новости о местах конверта по ключам: просьба — место, запись и час нажатия (вторая просьба
 *  после «Nu» — новая плашка); автоперенос — перенос и запись. */
export function placeNotes(e: DeskEarlier | null | undefined): Map<string, PlaceNote> {
  const out = new Map<string, PlaceNote>()
  if (!e) return out
  for (const pl of e.places) {
    for (const x of pl.people) {
      if (x.sms?.state !== 'want') continue
      out.set(`want|${pl.id}|${x.appt}|${x.sms.at}`, { kind: 'want', name: x.name, when: pl.when, date: pl.date })
    }
  }
  for (const m of e.moved) {
    if (m.by !== 'automat') continue
    out.set(`auto|${m.id}|${m.appt ?? 0}`, { kind: 'auto', name: m.name, when: m.to, appt: m.appt, date: m.date })
  }
  return out
}

/** Ключи новостей о местах; `null` — плашки выключены (как у ответов: память забывается). */
export function placeKeys(e: DeskEarlier | null | undefined, on: boolean): Set<string> | null {
  return on ? new Set(placeNotes(e).keys()) : null
}

/** Что появилось с прошлого конверта; `prev === null` — первый показ: пусто. */
export function newPlaces(
  prev: ReadonlySet<string> | null, e: DeskEarlier | null | undefined,
): PlacePlate[] {
  if (prev === null) return []
  return [...placeNotes(e)].filter(([k]) => !prev.has(k)).map(([key, p]) => ({ key, p }))
}

/** «joi 03.12, 14:00» → «joi 14:00»: в плашке хватает дня недели, дата — в разделе. */
export function shortWhen(when: string): string {
  const m = /^(\S+) \d{2}\.\d{2}, (\d{2}:\d{2})$/.exec(when)
  return m ? `${m[1]} ${m[2]}` : when
}

export function answerKey(a: DeskAnswer): string {
  return `${a.id}|${a.answer_at}|${a.late ? 'late' : a.call}`
}

/** Ключи ответов конверта; `null` — плашки выключены (память забывается). */
export function answerKeys(now: readonly DeskAnswer[] | null | undefined): Set<string> | null {
  return now ? new Set(now.map(answerKey)) : null
}

/** Что появилось с прошлого конверта. `prev === null` — первый показ: пусто.
 *  Опоздание закрыли — остаётся «Vin» того же нажатия: он уже был сказан, второй плашки нет. */
export function newAnswers(
  prev: ReadonlySet<string> | null, now: readonly DeskAnswer[] | null | undefined,
): DeskAnswer[] {
  if (prev === null || !now) return []
  return now.filter((a) => !prev.has(answerKey(a)) && !prev.has(`${a.id}|${a.answer_at}|late`))
}

/** Стопка после прихода новых: прежняя плашка того же визита уступает новой (ответ сменили),
 *  новые — снизу, лишние сверху уходят. */
export function stackAnswers(shown: Plate[], got: readonly DeskAnswer[]): Plate[] {
  if (!got.length) return shown
  const ids = new Set(got.map((a) => a.id))
  const next = [...shown.filter((p) => isPlacePlate(p) || !ids.has(p.a.id)), ...got.map((a) => ({ key: answerKey(a), a }))]
  return next.slice(-ANSWER_MAX)
}

/** Опоздание закрыли крестиком в окне визита или на втором компьютере — его плашке висеть не о чем. */
export function dropSeenLate(shown: Plate[], now: readonly DeskAnswer[] | null | undefined): Plate[] {
  const open = new Set((now ?? []).filter((a) => a.late).map(answerKey))
  const left = shown.filter((p) => isPlacePlate(p) || !p.a.late || open.has(p.key))
  return left.length === shown.length ? shown : left
}

/** Новости о местах — в ту же стопку: снизу, лишние сверху уходят. */
export function stackPlaces(shown: readonly Plate[], got: readonly PlacePlate[]): Plate[] {
  if (!got.length) return [...shown]
  const keys = new Set(got.map((p) => p.key))
  return [...shown.filter((p) => !keys.has(p.key)), ...got].slice(-ANSWER_MAX)
}

/** День визита ответа (ISO) — из списков обзвона, откуда сервер его и собрал; нет — `null`. */
export function answerDay(a: DeskAnswer, lists: readonly DeskConfirm[]): string | null {
  for (const l of lists) {
    if (l.items.some((it) => it.id === a.id)) return l.date
  }
  return null
}
