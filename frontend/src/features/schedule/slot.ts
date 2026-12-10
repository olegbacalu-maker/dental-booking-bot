import { clashAmong, clashLanes, type Occupies } from './move'

/* Пустой час. Времён два, минута двигает только время записи: заметка почасовая — сервер берёт её целый
   час и молча округлил бы «10:30» до 10:00. Оба времени считает одна функция. */

/** Ячейка, по которой нажали: врач и его час. */
export interface Slot {
  /** Ключ врача — `data-dk` колонки; у колонки-сироты его нет, и слота тоже. */
  dk: string
  /** Имя врача — оно стоит в заголовке диалога. */
  name: string
  /** Час ячейки, «HH:00». */
  hour: string
  /** Минута, в которую попал щелчок по сетке; нет — первая свободная. */
  minute?: number
  /** Кабинет дорожки, в которую попал щелчок; нет — первый свободный. */
  room?: string
}

/** Узкий вид под `DayForm` и `DashSlotForm`: окно пустого часа у двух экранов одно, второе разошлось бы молча. */
export interface SlotFormView {
  services: { id: string; label: string; dur?: number }[]
  /** Быстрые значения «Durată»; нет поля — выбора нет. */
  durations?: number[]
  dur_step?: number
  dur_max?: number
  step?: number
  /** Потолок поля «дата рождения» — сегодня В ЧАСАХ КЛИНИКИ. */
  birth_max: string
  /** Галочка «SMS reminder» (`day.sms_box`); нет поля — галочки нет. */
  sms?: boolean
}

export interface SlotTimes {
  /** Время ЗАПИСИ: «HH:MM» — минуту и двигает выбор в окне. */
  atime: string
  /** Начало ЗАМЕТКИ: целый час, про минуты не знает. */
  ntime: string
  /** Часы конца блокировки, только позже начала; обеденного часа нет уже у сервера — правило, не дыра. */
  ends: number[]
}

export function slotTimes(hour: string, minute: number, noteEnds: number[]): SlotTimes {
  const hh = hour.split(':')[0] ?? ''
  const start = Number(hh)
  return {
    atime: `${hh}:${String(minute).padStart(2, '0')}`,
    ntime: `${hh}:00`,
    ends: noteEnds.filter((e) => e > start),
  }
}

/** Час ячейки канвы в тот же вид, что печатал сервер (`f"{h:02d}:00"`). */
export function hourLabel(h: number): string {
  return `${String(h).padStart(2, '0')}:00`
}

export function hourMinutes(step: number): number[] {
  const out: number[] = []
  for (let m = 0; m < 60; m += step > 0 ? step : 5) out.push(m)
  return out
}

/** Старты часа, с которых запись длиной `dur` не встаёт ни в один из списков
 *  занятости (`lanes` — по кабинетам); подсказка окну. */
export function takenMinutes(lanes: Occupies[][], hour: number, dur: number,
  step: number, self = -1): Set<number> {
  const out = new Set<number>()
  for (const m of hourMinutes(step)) {
    if (clashLanes(lanes, hour * 60 + m, dur, self) >= 0) out.add(m)
  }
  return out
}

/**
 * Свободные отрезки часа у врача по блокам его колонки канвы; минуты часа, `[from, to)`.
 *
 * Это ПОДСКАЗКА: правду говорит сервер под своим замком.
 */
export interface FreeSpan {
  from: number
  to: number
}

export function freeSpans(items: Occupies[], hour: number, step = 5): FreeSpan[] {
  const out: FreeSpan[] = []
  for (const m of hourMinutes(step)) {
    if (clashAmong(items, hour * 60 + m, step, -1) >= 0) continue
    const last = out[out.length - 1]
    if (last && last.to === m) last.to = m + step
    else out.push({ from: m, to: m + step })
  }
  return out
}

/** Отрезок под минутой `at`, а вне отрезков — ближайший к ней. */
export function spanAt(spans: FreeSpan[], at: number): FreeSpan | null {
  let best: FreeSpan | null = null
  let gap = Infinity
  for (const s of spans) {
    const d = at < s.from ? s.from - at : at >= s.to ? at - s.to + 1 : 0
    if (d < gap) { best = s; gap = d }
  }
  return best
}

/**
 * С какой минуты часа открыть окно записи по щелчку в `at` (`null` — с клавиатуры):
 * деление `snap` под щелчком, но внутри свободного отрезка. В дыре короче двух
 * делений запись встаёт в её начало. `null` — свободного в часе нет.
 */
export function startIn(spans: FreeSpan[], at: number | null, snap: number,
  step = 5): number | null {
  const first = spans[0]
  if (!first) return null
  if (at === null) return first.from
  const s = spanAt(spans, at) ?? first
  if (s.to - s.from < 2 * snap) return s.from
  const m = Math.floor(at / snap) * snap
  return Math.max(s.from, Math.min(m, s.to - step))
}
