import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../../services/api'
import { shift } from '../../utils/date'
import type { DashAppt } from './dash'
import { splitName } from './docHead'
import { hhmm, type Drag } from './move'
import { dayShort } from './when'

/* Лоток «De mutat»: визиты, которые ждут места в другом дне. Память компьютера — в базе визит стоит на своём
   времени, пока его не положат; в живой канал лоток не едет, иначе отпечаток зависел бы от компьютера. */

const KEY = 'dp_tray'
const OPEN = 'dp_tray_open'
/** Лоток сменили в другом месте экрана или в другом окне. */
export const TRAY = 'dp:tray'
/** Потолок сервера на один запрос состояния (`routes.TRAY_MAX`). */
export const TRAY_MAX = 50

export interface TrayItem {
  id: number
  /** Копия: оригинал остаётся на месте, на новое место ляжет новая запись. */
  copy: boolean
  /** День, час и врач «откуда» — нынешнее место визита. */
  date: string
  min: number
  dur: number
  dk: string
  doctor: string
  nm: string
  service: string
  sid: string
  room?: string
  comment: string
  pid: number | null
  /** Цвет палочки плитки в момент, когда визит взяли. */
  bar: string
  /** Когда положили: последний — первым. */
  at: number
}

/** Ответ `GET /api/schedule/tray`. */
export interface TrayNow {
  id: number
  date: string
  min: number
  dur: number
  dk: string
  doctor: string
  name: string
  service: string
  service_id: string
  comment: string
  pid: number | null
  movable: boolean
  room_id?: string
}

export interface TrayState {
  items: TrayNow[]
  gone: number[]
}

export const trayApi = {
  state: (ids: readonly number[], signal?: AbortSignal) =>
    api.get<TrayState>(`/schedule/tray?ids=${ids.join(',')}`, signal ? { signal } : {}),
}

export const keyOf = (i: Pick<TrayItem, 'id' | 'copy'>): string => `${i.copy ? 'c' : 'm'}${i.id}`

const isItem = (v: unknown): v is TrayItem => {
  const i = v as Partial<TrayItem> | null
  return !!i && typeof i.id === 'number' && typeof i.date === 'string' && typeof i.min === 'number'
    && typeof i.dur === 'number' && typeof i.dk === 'string' && typeof i.nm === 'string' && typeof i.at === 'number'
}

const lastFirst = (a: TrayItem, b: TrayItem) => b.at - a.at

export function readTray(): TrayItem[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(v) ? v.filter(isItem).sort(lastFirst) : []
  } catch {
    return []
  }
}

export function writeTray(items: readonly TrayItem[]): void {
  try {
    if (items.length) localStorage.setItem(KEY, JSON.stringify(items))
    else {
      localStorage.removeItem(KEY)
      /* опустевшая полка сворачивается: следующий визит снова покажет её сам и сам уберёт */
      localStorage.removeItem(OPEN)
    }
  } catch { /* приватный режим: лоток живёт до закрытия экрана */ }
  window.dispatchEvent(new Event(TRAY))
}

/** Полку раскрыли кнопкой: она остаётся, пока её не свернут. */
export function readPinned(): boolean {
  try { return localStorage.getItem(OPEN) === '1' } catch { return false }
}

export function writePinned(on: boolean): void {
  try {
    if (on) localStorage.setItem(OPEN, '1')
    else localStorage.removeItem(OPEN)
  } catch { /* приватный режим */ }
}

/** Карточка лотка из плитки сетки. */
export function itemOf(b: DashAppt, dk: string, date: string, copy: boolean, at: number): TrayItem {
  return {
    id: b.id, copy, date, min: b.min, dur: b.dur || 60, dk, doctor: b.doctor, nm: b.name, service: b.service,
    sid: b.service_id, ...(b.room_id ? { room: b.room_id } : {}), comment: b.comment, pid: b.pid, bar: b.bar, at,
  }
}

/** Положить: тот же визит тем же способом второй раз не ложится, а встаёт первым; сверх потолка уходят старые. */
export function put(items: readonly TrayItem[], it: TrayItem): TrayItem[] {
  return [it, ...items.filter((x) => keyOf(x) !== keyOf(it))].slice(0, TRAY_MAX)
}

export function without(items: readonly TrayItem[], key: string): TrayItem[] {
  return items.filter((x) => keyOf(x) !== key)
}

/** Лоток после ответа сервера: исчезнувшие уходят, закрытый визит переносить нечем; чужие вошедшему лежат как были. */
export function synced(items: readonly TrayItem[], st: TrayState): TrayItem[] {
  const now = new Map(st.items.map((x) => [x.id, x]))
  const gone = new Set(st.gone)
  const out: TrayItem[] = []
  for (const i of items) {
    const s = now.get(i.id)
    if (gone.has(i.id) || (s && !i.copy && !s.movable)) continue
    if (!s) { out.push(i); continue }
    const rest: TrayItem = { ...i }
    delete rest.room
    out.push({
      ...rest, date: s.date, min: s.min, dur: s.dur, dk: s.dk || i.dk, doctor: s.doctor, nm: s.name,
      service: s.service, sid: s.service_id, comment: s.comment, pid: s.pid,
      ...(s.room_id ? { room: s.room_id } : {}),
    })
  }
  return out
}

const same = (a: readonly TrayItem[], b: readonly TrayItem[]) => JSON.stringify(a) === JSON.stringify(b)

/** Что тащат с полки: место «откуда» и его день — окну переноса. */
export function dragOfItem(i: TrayItem): Drag {
  return {
    id: i.id, dk: i.dk, min: i.min, dur: i.dur, nm: i.nm, date: i.date,
    ...(i.room ? { room: i.room } : {}), ...(i.copy ? { copy: true } : {}),
  }
}

/** «azi 12:45», «ieri 09:00», «21.12 10:30» — когда визит стоит сейчас. */
export function whenWord(i: Pick<TrayItem, 'date' | 'min'>, today: string): string {
  const day = i.date === today ? 'azi' : i.date === shift(today, -1) ? 'ieri'
    : i.date === shift(today, 1) ? 'mâine' : `${i.date.slice(8, 10)}.${i.date.slice(5, 7)}`
  return `${day} ${hhmm(i.min)}`
}

/** Фамилия пациента — первое слово, как на плитке. */
export function surname(nm: string): { last: string; rest: string } {
  const [last = nm, ...rest] = nm.trim().split(/\s+/)
  return { last, rest: rest.join(' ') }
}

export const docLast = (doctor: string): string => splitName(doctor).last

/** Подсказка карточки и строки: всё, что на плитке не уместилось, и комментарий строкой ниже — как у плитки сетки. */
export function tipOf(i: TrayItem, today: string, comment: string): string {
  const head = [i.nm, `${i.dur}′`, i.service, whenWord(i, today), i.doctor].filter(Boolean).join(' · ')
  return i.comment ? `${head}\n${comment}: ${i.comment}` : head
}

const plain = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

/** Поиск по имени: каждое слово запроса — начало какого-то слова имени; диакритика и регистр не в счёт. */
export function found(items: readonly TrayItem[], q: string): TrayItem[] {
  const ask = plain(q).split(/\s+/).filter(Boolean)
  if (!ask.length) return [...items]
  return items.filter((i) => {
    const words = plain(i.nm).split(/\s+/)
    return ask.every((a) => words.some((w) => w.startsWith(a)))
  })
}

export interface TrayGroup {
  key: string
  label: string
  items: TrayItem[]
}

const byTime = (a: TrayItem, b: TrayItem) => a.date.localeCompare(b.date) || a.min - b.min || a.id - b.id
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

/** По дню «откуда»: сегодня первым, дальше дни по календарю; внутри — по времени. */
export function byDay(items: readonly TrayItem[], today: string): TrayGroup[] {
  const days = [...new Set(items.map((i) => i.date))]
    .sort((a, b) => Number(b === today) - Number(a === today) || a.localeCompare(b))
  return days.map((d) => ({
    key: d,
    label: d === today ? `Azi, ${dayShort(d).replace(',', '')}` : cap(dayShort(d).replace(',', '')),
    items: items.filter((i) => i.date === d).sort(byTime),
  }))
}

/** По врачу: фамилии по алфавиту, внутри — по дню и времени. */
export function byDoctor(items: readonly TrayItem[]): TrayGroup[] {
  const docs = [...new Set(items.map((i) => i.doctor))]
    .sort((a, b) => docLast(a).localeCompare(docLast(b), 'ro'))
  return docs.map((d) => ({ key: d, label: d || '—', items: items.filter((i) => i.doctor === d).sort(byTime) }))
}

const NO_IDS: ReadonlySet<number> = new Set()

export interface Tray {
  /** Карточки, которые вошедший вправе видеть, последняя положенная — первой. */
  items: readonly TrayItem[]
  /** Визиты, ждущие переноса: их плитки на сетке бледные. Копии сюда не входят. */
  held: ReadonlySet<number>
  put: (it: TrayItem) => void
  remove: (key: string) => void
  clear: () => void
  /** Комментарий сохранён: карточка показывает его, не дожидаясь ответа о состоянии. */
  note: (id: number, comment: string) => void
}

/** `stamp` — данные экрана: сменились — состояние спрашивается заново; без `sees` карточек нет, пока сервер не назвал свои. */
export function useTray(stamp: unknown, sees: boolean): Tray {
  const [all, setAll] = useState(readTray)
  const [hidden, setHidden] = useState<ReadonlySet<number> | null>(null)

  useEffect(() => {
    const reread = () => setAll((was) => { const now = readTray(); return same(was, now) ? was : now })
    window.addEventListener(TRAY, reread)
    window.addEventListener('storage', reread)
    return () => {
      window.removeEventListener(TRAY, reread)
      window.removeEventListener('storage', reread)
    }
  }, [])

  const ids = useMemo(() => [...new Set(all.map((i) => i.id))].sort((a, b) => a - b).join(','), [all])
  useEffect(() => {
    if (!ids) return
    const ctl = new AbortController()
    const asked = ids.split(',').map(Number)
    trayApi.state(asked, ctl.signal).then((r) => {
      const named = new Set([...r.data.items.map((x) => x.id), ...r.data.gone])
      setHidden(new Set(asked.filter((id) => !named.has(id))))
      const was = readTray()
      const next = synced(was, r.data)
      if (!same(was, next)) writeTray(next)
    }).catch(() => { /* нет ответа — лоток остаётся как был; о сети говорит сам экран */ })
    return () => ctl.abort()
  }, [ids, stamp])

  const items = useMemo(() => (hidden ? all.filter((i) => !hidden.has(i.id)) : sees ? all : []), [all, hidden, sees])
  const held = useMemo(() => {
    const on = items.filter((i) => !i.copy).map((i) => i.id)
    return on.length ? new Set(on) : NO_IDS
  }, [items])

  const putIt = useCallback((it: TrayItem) => writeTray(put(readTray(), it)), [])
  const remove = useCallback((key: string) => writeTray(without(readTray(), key)), [])
  const clear = useCallback(() => {
    const mine = new Set(items.map(keyOf))
    writeTray(readTray().filter((i) => !mine.has(keyOf(i))))
  }, [items])
  const note = useCallback((id: number, comment: string) => {
    writeTray(readTray().map((i) => (i.id === id ? { ...i, comment } : i)))
  }, [])

  return useMemo(() => ({ items, held, put: putIt, remove, clear, note }), [items, held, putIt, remove, clear, note])
}
