import type { Choice } from '../../components/confirm'
import { api, type ApiResult } from '../../services/api'
import type { HoldView } from '../schedule/day'
import type { DoctorGroupsData } from '../settings/settings'
import { withWas, type Was } from '../schedule/was'
import type { GdocList, GdocView } from './gdoc'

/* Формы ответов — bot/app/modules/doctors/api.py. Цвета, инициалы, подписи
   состояний и часов приходят с сервера: клиент их не считает и не переводит. */

export interface DoctorStats {
  n: number
  pct: number
  noshow: number
}

export interface DoctorSummary {
  id: string
  name: string
  spec: string
  status: string
  room: string
  phone: string
  hours: string
  color: string
  initials: string
  photo: string
  archived: boolean
  stats: DoctorStats
}

export interface DoctorsList {
  doctors: DoctorSummary[]
  same_color: boolean
  /** Подписи состояний: activ / concediu / arhivat. */
  states: Record<string, string>
}

/** Экран Medici: список, календари врачей в Google и группы — одним кадром (три запроса загрузчика). */
export interface DoctorsScreen extends DoctorsList {
  gdoc: GdocList | null
  /** `null` — блока групп нет: правит их тот, кто правит настройки клиники. */
  groups: DoctorGroupsData | null
}

export interface WeekCell {
  date: string
  label: string
  dm: string
  count: number
  open: boolean
}

/** Кнопка исхода: та же матрица, что у списка дня (`core.visits.status_actions`). */
export interface StatusAction {
  to: string
  cls: string
  label: string
  /** Непусто — спросить подтверждение этими словами (возврат закрытой записи). */
  confirm: string
  /** У отмены — кнопки «кто отменил» вместо одного согласия. */
  by?: Choice[]
}

export interface TodayRow {
  id: number
  time: string
  patient: string
  patient_id: number | null
  phone: string
  service: string
  status: string
  status_label: string
  note: boolean
  hold?: HoldView
  comment: string
}

export interface ServiceRow {
  id: string
  name: string
  checked: boolean
  note: string
}

export interface DoctorCard {
  id: string
  name: string
  spec: string
  room: string
  /** Кабинеты врача по порядку, первый — основной. */
  rooms?: { id: string; name: string }[]
  rooms_all?: { id: string; name: string }[]
  rooms_max?: number
  /** Галочка «Programări paralele»: в колонке врача узкая дорожка Control. */
  parallel?: boolean
  phone: string
  email: string
  status: string
  color: string
  auto_color: boolean
  work_from: number | null
  work_to: number | null
  hours: { min: number; max: number }
  initials: string
  photo: string
  max_photo_mb: number
  future: number
  stats: DoctorStats
  warning: string
  week: WeekCell[]
  today: TodayRow[]
  /** Кнопки исхода по состоянию записи и по состоянию заметки стойки. */
  actions: Record<string, StatusAction[]>
  note_actions: Record<string, StatusAction[]>
  services: ServiceRow[]
  states: Record<string, { label: string; hint: string }>
  /** Блок «Calendarul medicului în Google» тем же кадром, что карточка; null — блока нет. */
  google?: GdocView | null
}

/** Что принимает POST /api/doctors/{dk}. */
export interface DoctorProfile {
  name: string
  spec: string
  room: string
  /** Кабинеты именами по порядку; имя известного кабинета — он же. */
  rooms?: { name: string }[]
  phone: string
  email: string
  color: string
  auto_color: boolean
  work_from: number | null
  work_to: number | null
  status: string
}

export const doctors = {
  list: (signal?: AbortSignal): Promise<ApiResult<DoctorsList>> =>
    api.get<DoctorsList>('/doctors', signal ? { signal } : {}),
  add: (name: string, spec: string): Promise<ApiResult<{ id: string }>> =>
    api.post<{ id: string }>('/doctors', { name, spec }),
  resetColors: (): Promise<ApiResult<undefined>> => api.post<undefined>('/doctors/colors', {}),
  card: (dk: string, signal?: AbortSignal): Promise<ApiResult<DoctorCard>> =>
    api.get<DoctorCard>(`/doctors/${encodeURIComponent(dk)}`, signal ? { signal } : {}),
  save: (dk: string, profile: DoctorProfile): Promise<ApiResult<DoctorCard>> =>
    api.post<DoctorCard>(`/doctors/${encodeURIComponent(dk)}`, profile),
  setParallel: (dk: string, on: boolean): Promise<ApiResult<DoctorCard>> =>
    api.post<DoctorCard>(`/doctors/${encodeURIComponent(dk)}/parallel`, { on }),
  /** `touched` — чьи галочки меняли: услугу, которой экран не показывал, сервер не тронет. */
  setServices: (dk: string, ids: string[], touched: string[]): Promise<ApiResult<{ services: ServiceRow[] }>> =>
    api.post<{ services: ServiceRow[] }>(`/doctors/${encodeURIComponent(dk)}/services`, {
      services: ids, touched,
    }),
  uploadPhoto: (dk: string, file: File): Promise<ApiResult<{ photo: string }>> => {
    const form = new FormData()
    form.append('file', file)
    return api.postForm<{ photo: string }>(`/doctors/${encodeURIComponent(dk)}/photo`, form)
  },
  deletePhoto: (dk: string): Promise<ApiResult<{ photo: string }>> =>
    api.post<{ photo: string }>(`/doctors/${encodeURIComponent(dk)}/photo/delete`, {}),
  /** Маршрут журнала: у состояния визита один владелец; день журнала в ответе фише врача не нужен. */
  status: (id: number, to: string, by: string | undefined, seen: Was): Promise<ApiResult<undefined>> =>
    withWas(id, seen, { status: to }, (was) =>
      api.post<undefined>(`/schedule/appointments/${id}/status?screen=med`, { to, ...(by ? { by } : {}), was })),
  hold: (id: number, to: string, seen: Was): Promise<ApiResult<undefined>> =>
    withWas(id, seen, { status: to }, (was) =>
      api.post<undefined>(`/schedule/appointments/${id}/status?screen=med`, { to, hold: true, was })),
}
