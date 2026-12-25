import { api, type ApiResult } from '../../services/api'
import type { PickRow } from '../schedule/PatientPick'
import type { CereriMenu } from './live'

/** Заявка пациента, какой её отдаёт сервер (`core/cereri._view`); имя, телефон и причина — чужой текст, только текстом. */
export interface Cerere {
  id: string
  /** Номер правки: команда уходит с тем, что видел человек. */
  rev: number
  nume: string
  tel: string
  /** «YYYY-MM-DD» или пусто. */
  zi: string
  parte: string
  parte_text: string
  /** «09–12»; у «oricând» и незнакомой части — пусто. */
  ore: string
  motiv_text: string
  a_mai_fost: boolean | null
  src: string
  state: CerereState
  state_text: string
  open: boolean
  tries: number
  state_at: string | null
  at: string | null
  /** Сколько заявок с этого номера сегодня; 0 — одна. */
  repetata: number
  /** Одна из тех, что пришли при закрытой программе и ещё не тронуты. */
  while_closed: boolean
  in_fisa: { id: number; name: string; file_no: string; archived: boolean; same: boolean }[]
}

export type CerereState = 'noua' | 'sunat' | 'nu_raspunde' | 'programat' | 'refuzat' | 'fals'
export type CerereMark = 'sunat' | 'nu_raspunde' | 'refuzat' | 'fals'

export interface CereriData {
  rows: Cerere[]
  noua: number
  deschise: number
  inchise: number
  /** Пришли, пока программа была закрыта, и ещё не тронуты. */
  closed_time: number
  /** Что сказал сервер заявок; `known: false` — ещё ничего, полос нет. */
  app: { known: boolean; on: boolean; elsewhere: boolean; lost: number }
  readonly: boolean
  can_take: boolean
  /** С телефонов ещё и бронируют: слова о переводе приёма говорят и об этом. */
  rez: boolean
  tz: string
  menu: CereriMenu | null
}

/** Окно записи из заявки: что подставить и чьи фиши с этим номером. */
export interface CerereWindow {
  cerere: Cerere
  preset: { date: string; service: string; doctor?: string; time?: string }
  people: PickRow[]
  visit: CerereVisit | null
}

/** Визит, уже стоящий по этой заявке; `text` — слова сервера: день, час, врач. */
export interface CerereVisit {
  id: number
  text: string
  href: string
}

export const cereriApi = {
  list: (closed: boolean, signal?: AbortSignal): Promise<ApiResult<CereriData>> =>
    api.get<CereriData>(`/cereri${closed ? '?tab=inchise' : ''}`, signal ? { signal } : {}),
  window: (id: string, signal?: AbortSignal): Promise<ApiResult<CerereWindow>> =>
    api.get<CerereWindow>(`/schedule/cerere/${id}`, signal ? { signal } : {}),
  mark: (r: Cerere, state: CerereMark) => api.post<null>(`/cereri/${r.id}/mark`, { rev: r.rev, state }),
  reopen: (r: Cerere) => api.post<null>(`/cereri/${r.id}/reopen`, { rev: r.rev }),
  /** «Acest calculator le primește»: ключ приёма переходит сюда, ответ — словом сервера. */
  takeOver: () => api.post<null>('/settings/app-here', {}),
}
