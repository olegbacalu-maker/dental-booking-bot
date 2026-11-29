import { api } from '../../services/api'

/* «Vrea mai devreme» (выпуск Б): формы ответов сервера — `core/visits.earlier_fields`
   (окно визита), `modules/schedule/waitlist.py` (раздел главной и экран «Locuri
   eliberate»). Правило «кому место подходит» считает сервер; здесь — только раскладка
   и команды. */

/** Галочка на карточке визита; `null` у поля карточки — записи она не положена. */
export interface EarlierMark {
  on: boolean
  /** День постановки «27.11»; пусто у снятой. */
  since: string
  /** Кто поставил; пусто у снятой. */
  by: string
}

/** Слово сервера: галочка больше не действует (перенесли раньше, визит закрыт, отменён). */
export interface EarlierGone {
  kind: 'moved' | 'done' | 'cancelled'
  text: string
}

export interface PlacePerson {
  appt: number
  pid: number
  /** Номер в очереди «кто раньше попросил». */
  q: number
  name: string
  phone: string
  /** Нынешняя запись словами: «marți 08.12, 10:00». */
  now: string
}

export interface Place {
  id: number
  doctor_id: string
  doctor: string
  /** «joi 03.12, 14:00». */
  when: string
  date: string
  time: string
  minutes: number
  cause: string
  /** Всего желающих, кому место подходит; строками — первые. */
  n: number
  people: PlacePerson[]
}

export interface PlaceMoved {
  id: number
  pid: number
  name: string
  doctor: string
  to: string
  date: string
  from: string
  by: string
}

/** Кусок `desk.earlier` живого конверта. */
export interface DeskEarlier {
  /** Мест с желающими — число в заголовке раздела. */
  n: number
  /** Записей с галочкой с сегодняшнего дня: раздел стоит, пока они есть. */
  n_wait: number
  places: Place[]
  moved: PlaceMoved[]
  /** Первые желающие — кто ждёт места, когда мест нет. */
  waiting: { appt: number; pid: number; name: string; doctor: string }[]
}

export interface PlacesRow {
  id: number
  doctor_id: string
  doctor: string
  when: string
  date: string
  minutes: number
  cause: string
  cause_label: string
  state: 'open' | 'filled' | 'taken' | 'passed' | 'dropped'
  outcome: string
  n: number
  by: string
  closed_at: string
  moved: { pid: number; name: string; from: string; by: string; at: string } | null
}

export interface PlacesList {
  days: number
  doctor: string
  kind: PlacesKind
  rows: PlacesRow[]
  n: number
  sums: Record<PlacesRow['state'], number>
  doctors: { id: string; name: string }[]
  keep_days: number
}

export type PlacesKind = 'all' | 'won' | 'open'

/** Слова — одни на окна записи, окно визита, раздел главной и экран. */
export const EARLIER_WORDS = {
  label: 'Vrea mai devreme',
  check: 'vrea mai devreme',
  on: 'Da',
  set: 'Bifează',
  since: 'din {since} · {by}',
  hint: 'rândul apare la recepție când se eliberează un loc',
  undo: 'Scoate bifa',
} as const

export const earlierApi = {
  /** Галочка окна визита: команда без состояния, как отметка звонка. */
  set: (id: number, on: boolean, query: string) =>
    api.post<void>(`/schedule/appointments/${id}/earlier${query}`, { on }),
  probe: (place: number, appt: number) =>
    api.post<void>(`/schedule/places/${place}/probe`, { appt }),
  move: (place: number, appt: number) =>
    api.post<void>(`/schedule/places/${place}/move`, { appt }),
  drop: (place: number) =>
    api.post<void>(`/schedule/places/${place}/drop`, {}),
  list: (days: number, doctor: string, kind: PlacesKind, signal?: AbortSignal) => {
    const q = new URLSearchParams({ days: String(days), kind })
    if (doctor) q.set('doctor', doctor)
    return api.get<PlacesList>(`/schedule/places?${q.toString()}`, signal ? { signal } : undefined)
  },
}
