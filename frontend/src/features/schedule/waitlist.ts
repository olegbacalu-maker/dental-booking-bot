import { api } from '../../services/api'

/* «Vrea mai devreme»: формы ответов сервера — `core/visits.earlier_fields`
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

/** SMS о месте у человека (Premium): `sent` — ушла, `want` / `no` — ответил ссылкой, `call` —
 *  SMS ему не уйдёт (причина словом сервера), `wait` — ещё уйдёт (пауза, волна, часы клиники). */
export interface PersonSms {
  state: 'sent' | 'want' | 'no' | 'call' | 'wait'
  /** Час SMS или нажатия «14:10» — только час: день меняется в полночь, тело канала нет. */
  at: string
  /** День и час SMS словами для подсказки; у `call` / `wait` нет. */
  day?: string
  /** Доставка словом сервера («livrat», «nelivrat»); пусто — оператор ещё не ответил. */
  dlr?: string
  why: string
  why_text: string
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
  /** Работа лаборатории к записи не принята — «Mută» можно, стойка решает сама. */
  lab?: boolean
  sms?: PersonSms
}

/** SMS о месте у места (Premium): волна, когда уйдёт первая SMS, почему не уходит. */
export interface PlaceSms {
  wave: number
  hold: string
  /** Почему SMS о месте нет — слово сервера; пусто — уходят. */
  hold_text: string
  /** Когда уйдёт первая SMS: словами, днём ISO и часом; пусто — волна ушла или SMS не будет. */
  send_at: string
  send_day: string
  send_hm: string
  /** Сколько SMS о месте ушло и сколько из них попросили место. */
  sent: number
  asked: number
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
  sms?: PlaceSms
}

/** Состояние SMS «mutată» у переноса; «» — перенос без SMS о месте, SMS не ждут. */
export type MovedSms = '' | 'sent' | 'delivered' | 'undelivered' | 'wait' | 'none'

export interface PlaceMoved {
  id: number
  pid: number
  /** Запись, перенесённая на место, — «Deschide vizita». */
  appt?: number
  name: string
  doctor: string
  to: string
  date: string
  from: string
  /** «automat» — перенесла программа по нажатию пациента; иначе кто нажал «Mută». */
  by: string
  sms?: MovedSms
  sms_text?: string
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
  /** Можно ли «Trimite acum» (право мест); `false` — кнопки нет, строка часа остаётся. */
  send?: boolean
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
  moved: {
    pid: number; appt?: number; name: string; from: string; by: string; at: string
    sms?: MovedSms; sms_text?: string
  } | null
  /** SMS о месте: сколько ушло и сколько попросили; у места без SMS — причина словом. */
  sms?: { sent: number; asked: number; hold: string; hold_text: string }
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
  /** SMS о месте: работают ли сейчас и сколько ушло за период — плашка и колонка «SMS». */
  sms?: { on: boolean; n: number }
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
  /** «Trimite acum»: пауза места снимается, SMS уходят следующим тиком. */
  send: (place: number) =>
    api.post<void>(`/schedule/places/${place}/send`, {}),
  list: (days: number, doctor: string, kind: PlacesKind, signal?: AbortSignal) => {
    const q = new URLSearchParams({ days: String(days), kind })
    if (doctor) q.set('doctor', doctor)
    return api.get<PlacesList>(`/schedule/places?${q.toString()}`, signal ? { signal } : undefined)
  },
}
