import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../services/api'
import { shift } from '../../utils/date'
import type { DashAppt } from './dash'
import { splitName } from './docHead'
import { hhmm, type Drag } from './move'
import { dayShort } from './when'

/* Лоток в живой канал не едет: отпечаток зависел бы от компьютера. В памяти компьютера — только номера визитов:
   за ним сидят разные люди, имя и комментарий называет сервер тому, кто вправе их видеть. */

const KEY = 'dp_tray'
const OPEN = 'dp_tray_open'
/** Лоток сменили в другом месте экрана или в другом окне. */
export const TRAY = 'dp:tray'
/** Потолок сервера на один запрос состояния (`routes.TRAY_MAX`): больше лоток не держит. */
export const TRAY_MAX = 50

/** Что лежит в памяти компьютера: номер визита и служебное, без данных пациента. */
export interface TrayRef {
  id: number
  /** Копия: оригинал остаётся на месте, на новое место ляжет новая запись. */
  copy: boolean
  /** Когда положили: последний — первым. */
  at: number
}

/** Карточка: номер из памяти и то, что о визите назвал сервер или сам экран. */
export interface TrayItem extends TrayRef {
  /** День, час и врач «откуда» — нынешнее место визита. */
  date: string
  min: number
  dur: number
  dk: string
  doctor: string
  nm: string
  service: string
  sid: string
  /** Услугу оригинала дверь записи не возьмёт (нет ключа, убрана из журнала): копии выбирают другую. */
  pickSvc?: boolean
  room?: string
  comment: string
  pid: number | null
  /** Цвет палочки плитки. */
  bar: string
}

type TrayInfo = Omit<TrayItem, keyof TrayRef>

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
  svc_ok: boolean
  comment: string
  pid: number | null
  movable: boolean
  bar: string
  room_id?: string
}

export interface TrayState {
  items: TrayNow[]
  gone: number[]
  /** Слово сервера, когда запись закрыта (лицензия в режиме чтения): положить в лоток нечего и некуда. */
  locked?: string
}

export const trayApi = {
  state: (ids: readonly number[], signal?: AbortSignal) =>
    api.get<TrayState>(`/schedule/tray?ids=${ids.join(',')}`, signal ? { signal } : {}),
}

export const keyOf = (i: Pick<TrayRef, 'id' | 'copy'>): string => `${i.copy ? 'c' : 'm'}${i.id}`
export const idOfKey = (key: string): number => Number(key.slice(1))

/** Сколько поле ждёт свежего комментария, прежде чем дать писать по тому, что есть: чужую правку стережёт сервер. */
export const FRESH_MS = 1500

/** Комментарий визита, каков он сейчас на сервере; `null` — ответа нет или визит вошедшему не назван. */
export const freshComment = (id: number, signal?: AbortSignal): Promise<string | null> =>
  trayApi.state([id], signal).then((r) => r.data.items.find((x) => x.id === id)?.comment ?? null).catch(() => null)

const isRef = (v: unknown): v is TrayRef => {
  const i = v as Partial<TrayRef> | null
  /* номер визита — целое, которое браузер держит точно: иное сервер не назовёт ни своим, ни исчезнувшим */
  return !!i && Number.isSafeInteger(i.id) && (i.id as number) > 0 && typeof i.at === 'number' && Number.isFinite(i.at)
}

const lastFirst = (a: TrayRef, b: TrayRef) => b.at - a.at
/* в память — ровно три поля: карточка, отданная сюда целиком, не унесёт на диск имя пациента */
const bare = (i: TrayRef): TrayRef => ({ id: i.id, copy: i.copy === true, at: i.at })

export function readTray(): TrayRef[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(KEY) ?? '[]')
    return Array.isArray(v) ? v.filter(isRef).map(bare).sort(lastFirst) : []
  } catch {
    return []
  }
}

export function writeTray(items: readonly TrayRef[]): void {
  try {
    if (items.length) localStorage.setItem(KEY, JSON.stringify(items.map(bare)))
    else {
      localStorage.removeItem(KEY)
      /* опустевшая полка сворачивается: следующий визит ляжет под кнопку, а не раскроет полку сам */
      localStorage.removeItem(OPEN)
    }
  } catch { /* приватный режим: лоток живёт до закрытия экрана */ }
  window.dispatchEvent(new Event(TRAY))
}

/** С диска уходит всё, чего лоток не читает: мусор и поля записи прежнего вида. */
export function tidyTray(): void {
  try {
    const raw = localStorage.getItem(KEY)
    if (raw === null) return
    const clean = readTray()
    if (raw !== JSON.stringify(clean)) writeTray(clean)
  } catch { /* приватный режим */ }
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
    sid: b.service_id, ...(b.service_id ? {} : { pickSvc: true }), ...(b.room_id ? { room: b.room_id } : {}),
    comment: b.comment, pid: b.pid, bar: b.bar, at,
  }
}

/** Положить: тот же визит тем же способом второй раз не ложится, а встаёт первым. */
export function put(items: readonly TrayRef[], it: TrayRef): TrayRef[] {
  return [bare(it), ...items.filter((x) => keyOf(x) !== keyOf(it))]
}

/** Есть ли место: лежащий визит встаёт первым и при полном лотке, новый сверх потолка — отказ словом. */
export function fits(items: readonly TrayRef[], it: TrayRef): boolean {
  return items.length < TRAY_MAX || items.some((x) => keyOf(x) === keyOf(it))
}

export function without(items: readonly TrayRef[], key: string): TrayRef[] {
  return items.filter((x) => keyOf(x) !== key)
}

/** Лоток после ответа сервера: исчезнувшие уходят, закрытый визит переносить нечем; чужие вошедшему лежат как были. */
export function synced(items: readonly TrayRef[], st: TrayState): TrayRef[] {
  const now = new Map(st.items.map((x) => [x.id, x]))
  const gone = new Set(st.gone)
  return items.filter((i) => !gone.has(i.id) && (i.copy || now.get(i.id)?.movable !== false))
}

/** То, что сервер назвал о визите, — данными карточки. */
export function infoOf(s: TrayNow): TrayInfo {
  return {
    date: s.date, min: s.min, dur: s.dur, dk: s.dk, doctor: s.doctor, nm: s.name, service: s.service,
    sid: s.service_id, ...(s.svc_ok ? {} : { pickSvc: true }), ...(s.room_id ? { room: s.room_id } : {}),
    comment: s.comment, pid: s.pid, bar: s.bar,
  }
}

const same = (a: readonly TrayRef[], b: readonly TrayRef[]) => JSON.stringify(a) === JSON.stringify(b)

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
const NO_INFO: ReadonlyMap<number, TrayInfo> = new Map()

/** Почему визит не лёг в лоток: потолок или слово сервера о закрытой записи. */
export type PutRefusal = '' | 'full' | 'locked'

export interface Tray {
  /** Карточки, которые вошедший вправе видеть, последняя положенная — первой. */
  items: readonly TrayItem[]
  /** Визиты, ждущие переноса: их плитки на сетке бледные. Копии сюда не входят. */
  held: ReadonlySet<number>
  /** Слово сервера, пока запись закрыта (режим чтения): лежащее видно, положить нельзя. */
  locked: string
  put: (it: TrayItem) => PutRefusal
  remove: (key: string) => void
  clear: () => void
  /** Комментарий сохранён: карточка показывает его, не дожидаясь ответа о состоянии. */
  note: (id: number, comment: string) => void
  /** Спросить сервер заново: визит карточки изменили с другого компьютера. */
  again: () => void
}

/** `stamp` — данные экрана: сменились — состояние спрашивается заново; `bounce` — слово о визите, положенном до того,
 *  как сервер сказал, что запись закрыта. */
export function useTray(stamp: unknown, bounce?: (text: string) => void): Tray {
  const [refs, setRefs] = useState(readTray)
  const [info, setInfo] = useState(NO_INFO)
  const [locked, setLocked] = useState('')
  const [asked, setAsked] = useState(0)
  const fresh = useRef<Set<string>>(new Set())
  const say = useRef(bounce)
  useEffect(() => { say.current = bounce })

  useEffect(() => {
    tidyTray()
    const reread = () => setRefs((was) => { const now = readTray(); return same(was, now) ? was : now })
    window.addEventListener(TRAY, reread)
    window.addEventListener('storage', reread)
    return () => {
      window.removeEventListener(TRAY, reread)
      window.removeEventListener('storage', reread)
    }
  }, [])

  const ids = useMemo(() => [...new Set(refs.map((i) => i.id))].sort((a, b) => a - b).join(','), [refs])
  useEffect(() => {
    if (!ids) return
    const ctl = new AbortController()
    trayApi.state(ids.split(',').map(Number), ctl.signal).then((r) => {
      /* не названный сервером визит — чужой вошедшему: в памяти лежит, на полке его нет */
      setInfo(new Map(r.data.items.map((x) => [x.id, infoOf(x)])))
      setLocked(r.data.locked ?? '')
      const was = readTray()
      let next = synced(was, r.data)
      if (r.data.locked && fresh.current.size) {
        next = next.filter((i) => !fresh.current.has(keyOf(i)))
        say.current?.(r.data.locked)
      }
      fresh.current.clear()
      if (!same(was, next)) writeTray(next)
    }).catch(() => { /* нет ответа — лоток остаётся как был; о сети говорит сам экран */ })
    return () => ctl.abort()
  }, [ids, stamp, asked])

  const items = useMemo(() => refs.flatMap((r) => {
    const i = info.get(r.id)
    return i ? [{ ...r, ...i }] : []
  }), [refs, info])
  const held = useMemo(() => {
    const on = refs.filter((i) => !i.copy).map((i) => i.id)
    return on.length ? new Set(on) : NO_IDS
  }, [refs])

  const putIt = useCallback((it: TrayItem): PutRefusal => {
    const was = readTray()
    if (locked) return 'locked'
    if (!fits(was, it)) return 'full'
    const { id, copy, at, ...rest } = it
    fresh.current.add(keyOf(it))
    setInfo((m) => new Map(m).set(id, rest))
    writeTray(put(was, { id, copy, at }))
    return ''
  }, [locked])
  const remove = useCallback((key: string) => writeTray(without(readTray(), key)), [])
  const clear = useCallback(() => {
    const mine = new Set(items.map(keyOf))
    writeTray(readTray().filter((i) => !mine.has(keyOf(i))))
  }, [items])
  const note = useCallback((id: number, comment: string) => {
    setInfo((m) => { const i = m.get(id); return i ? new Map(m).set(id, { ...i, comment }) : m })
  }, [])

  const again = useCallback(() => setAsked((n) => n + 1), [])

  return useMemo(() => ({ items, held, locked, put: putIt, remove, clear, note, again }),
    [items, held, locked, putIt, remove, clear, note, again])
}
