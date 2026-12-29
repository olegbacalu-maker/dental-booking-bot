import type { DashAgendaItem } from './dash'
import { WAIT_LONG_MIN, WAIT_SHOW_MIN } from './dashFx'

/* Поток пациента на главной. Минуты считает браузер по отметкам повестки и тику: «N min» с сервера менял бы
   отпечаток живого канала каждую минуту. Состояния — коды кнопок окна визита, своего словаря нет. */

export type FlowKind = 'late' | 'waiting' | 'incab'

/** С какой минуты опоздания запись попадает в «Întârzie». */
export const LATE_AFTER_MIN = 5
/** Красное: опоздание и ожидание от стольких минут — общий порог повестки и сетки, не свой. */
export const LONG_MIN = WAIT_LONG_MIN
/** Меньше — «a venit acum»: тот же порог тишины, что у повестки. */
export const JUST_CAME_MIN = WAIT_SHOW_MIN

export interface FlowNext {
  name: string
  time: string
  /** уже ждёт в приёмной — сколько минут; null — ещё не пришёл */
  waiting: number | null
}

export interface FlowRow {
  it: DashAgendaItem
  /** минуты: опоздания (late), ожидания (waiting), сверх плана (incab) */
  min: number
  long: boolean
  /** «Întârzie»: на сколько минут пациент предупредил сам; `min` 0 — по часам ещё не опаздывает */
  said?: number | undefined
  /** «A venit»: врач занят — до какого часа по плану и на сколько уже сверх
   *  него; null — свободен, можно звать в кабинет */
  busy: { until: string; over: number } | null
  /** «În cabinet»: сколько минут до планового конца (0 — сверх плана) */
  left: number
  /** «În cabinet»: приём затянулся — кого он задержит */
  next: FlowNext | null
}

export interface Flow {
  late: FlowRow[]
  waiting: FlowRow[]
  incab: FlowRow[]
}

const mins = (ms: number) => Math.floor(ms / 60_000)
/** На сколько целых минут «сейчас» ушло за плановый конец: «+N min» вкладки «În cabinet» и метки врача. */
export const overOf = (endMs: number, nowMs: number) => mins(nowMs - endMs)
/* у врача с несколькими кабинетами очередь своя у каждого кабинета */
const docOf = (it: DashAgendaItem) => `${it.doctor_id || it.doctor}|${it.room_id ?? ''}`

/** Закрытые визиты повестки — перечислением, не «всё, кроме живых»: новый
 *  статус не должен молча уехать в конец списка. */
const CLOSED = new Set(['done', 'noshow', 'cancelled'])

/** «Toate» повестки: сперва те, с кем ещё есть дело (по времени), закрытые —
 *  в конце, тоже по времени. Порядок внутри групп — порядок сервера. */
export function closedLast<T extends { status: string }>(items: readonly T[]): T[] {
  return [...items.filter((it) => !CLOSED.has(it.status)), ...items.filter((it) => CLOSED.has(it.status))]
}

export function flowOf(items: DashAgendaItem[], now: number): Flow {
  const late: FlowRow[] = []
  const waiting: FlowRow[] = []
  const incab: FlowRow[] = []
  for (const it of items) {
    if (it.status === 'confirmed') {
      const m = mins(now - it.start_ms)
      const over = m >= LATE_AFTER_MIN
      if (over || it.late) {
        late.push({ it, min: over ? m : 0, long: m >= LONG_MIN, said: it.late?.min, busy: null, left: 0, next: null })
      }
    } else if (it.status === 'waiting') {
      const m = it.wait_since ? Math.max(0, mins(now - it.wait_since)) : 0
      const cab = items.find((x) => x.status === 'arrived' && docOf(x) === docOf(it))
      const busy = cab ? { until: cab.end, over: Math.max(0, overOf(cab.end_ms, now)) } : null
      waiting.push({ it, min: m, long: m >= LONG_MIN, busy, left: 0, next: null })
    } else if (it.status === 'arrived') {
      const over = overOf(it.end_ms, now)
      let next: FlowNext | null = null
      if (over > 0) {
        // кого задержит: ближайшая следующая запись того же врача, ещё не начатая
        const n = items
          .filter((x) => x.id !== it.id && docOf(x) === docOf(it) && x.start_ms >= it.start_ms
            && (x.status === 'confirmed' || x.status === 'waiting'))
          .sort((a, b) => a.start_ms - b.start_ms)[0]
        if (n) {
          next = {
            name: n.name, time: n.time,
            waiting: n.status === 'waiting' && n.wait_since ? Math.max(0, mins(now - n.wait_since)) : null,
          }
        }
      }
      incab.push({ it, min: Math.max(0, over), long: false, busy: null,
        left: Math.max(0, mins(it.end_ms - now)), next })
    }
  }
  // сперва опоздавшие по часам, за ними предупредившие — по времени визита
  late.sort((a, b) => b.min - a.min || a.it.start_ms - b.it.start_ms)
  waiting.sort((a, b) => b.min - a.min)
  // затянувшиеся — первыми: это то, ради чего вкладка
  incab.sort((a, b) => (b.min > 0 ? 1 : 0) - (a.min > 0 ? 1 : 0) || a.it.end_ms - b.it.end_ms)
  return { late, waiting, incab }
}

/** «12 min», «1 h 05 min» — длительность словами клиники. */
export function dur(m: number): string {
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const r = m % 60
  return r ? `${h} h ${String(r).padStart(2, '0')} min` : `${h} h`
}

/** Визит для «Anunță întârzierea»: отметки в мс (у канвы — минута дня × 60 000), дорожка — кабинет записи. */
export interface LateSlot {
  id: number
  lane: string
  start: number
  end: number
  status: string
  name: string
  time: string
  phone: string
  pid: number | null
}

export interface LateRow {
  slot: LateSlot
  /** на сколько минут позже начнётся по расчёту, кратно 5 */
  lag: number
  /** «12:20» — когда примерно начнётся */
  at: string
}

export interface LateList {
  /** ещё не пришли — их предупреждают */
  rows: LateRow[]
  /** уже в приёмной — им говорят на месте */
  here: LateSlot[]
  /** откуда идёт задержка: конец приёма в кабинете или «сейчас» — врача в кабинете нет */
  from: 'cab' | 'now'
  /** записи дня позже «сейчас», которых опоздание не заденет: оно тает в окнах */
  rest: number
}

/** Выбор «на сколько опаздывает», минуты. */
export const LATE_STEPS = [10, 15, 20, 30, 45, 60] as const

const MIN = 60_000
const ceil5 = (m: number) => Math.ceil(m / 5) * 5
const QUEUE = new Set(['confirmed', 'waiting'])

/* В кабинете — последний заведённый: ранний `arrived` той же дорожки — забытое «Finalizează», не опоздание. */
function cabsOf(slots: readonly LateSlot[]): Map<string, LateSlot> {
  const cabs = new Map<string, LateSlot>()
  for (const s of slots) {
    const c = cabs.get(s.lane)
    if (s.status === 'arrived' && (!c || s.start > c.start)) cabs.set(s.lane, s)
  }
  return cabs
}

/** Опоздание врача сейчас — самый затянувшийся приём в кабинете; меньше LATE_AFTER_MIN — 0, идёт по плану. */
export function lateNow(slots: readonly LateSlot[], now: number): number {
  let m = 0
  for (const c of cabsOf(slots).values()) m = Math.max(m, overOf(c.end, now))
  return m >= LATE_AFTER_MIN ? m : 0
}

/** Ступень выбора по умолчанию — первая не меньше опоздания сейчас. */
export function lateStep(min: number): number {
  return LATE_STEPS.find((s) => s >= min) ?? LATE_STEPS[LATE_STEPS.length - 1]!
}

/** «11:40» + 25 → «12:05». */
export function plusMin(time: string, m: number): string {
  const [h = 0, mm = 0] = time.split(':').map(Number)
  const t = (h * 60 + mm + m) % (24 * 60)
  return `${String(Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`
}

/** Кого заденет опоздание на `delay` минут: задержка идёт по очереди дорожки и гаснет в её окнах; прошедший новый час
 *  пациенту не называют. */
export function lateList(slots: readonly LateSlot[], delay: number, now: number): LateList {
  const lanes = new Map<string, LateSlot[]>()
  for (const s of slots) lanes.set(s.lane, [...(lanes.get(s.lane) ?? []), s])
  /* опоздание там, где приём уже затянулся; нет такого — где врач сейчас; в кабинете никого — врач не пришёл */
  const all = cabsOf(slots)
  const over = new Map([...all].filter(([, c]) => overOf(c.end, now) > 0))
  const cabs = over.size ? over : all
  const rows: LateRow[] = []
  const here: LateSlot[] = []
  const hit = new Set<number>()
  for (const [lane, list] of lanes) {
    const cab = cabs.get(lane)
    if (!cab && cabs.size) continue
    let free = (cab ? cab.end : now) + delay * MIN
    const from = cab ? cab.start : now
    for (const s of [...list].sort((a, b) => a.start - b.start || a.id - b.id)) {
      if (!QUEUE.has(s.status) || s.start < from || s.id === cab?.id) continue
      const at = Math.max(s.start, free)
      const lag = Math.floor((at - s.start) / MIN)
      if (lag <= 0) break
      free = at + (s.end - s.start)
      if (at < now) continue
      if (s.status === 'waiting') here.push(s)
      else if (lag >= LATE_AFTER_MIN) {
        const m = ceil5(lag)
        rows.push({ slot: s, lag: m, at: plusMin(s.time, m) })
        hit.add(s.id)
      }
    }
  }
  rows.sort((a, b) => a.slot.start - b.slot.start || a.slot.id - b.slot.id)
  here.sort((a, b) => a.start - b.start)
  const rest = slots.filter((s) => s.status === 'confirmed' && s.start >= now && !hit.has(s.id)).length
  return { rows, here, rest, from: cabs.size ? 'cab' : 'now' }
}

/** Есть ли кого предупредить хотя бы при верхней ступени: нет — у врача ни метки, ни значка (незакрытый с утра приём —
 *  не опоздание). */
export function lateReach(slots: readonly LateSlot[], now: number): boolean {
  const l = lateList(slots, LATE_STEPS[LATE_STEPS.length - 1]!, now)
  return l.rows.length + l.here.length > 0
}
