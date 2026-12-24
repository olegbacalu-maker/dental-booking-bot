import { api, type ApiResult } from '../../services/api'
import type { ServerNotice } from '../../components/Notice'

/* Формы ответов — bot/app/modules/settings/phones.py. */

export interface PhonePerson {
  id: string
  name: string
  role: string
  role_label: string
  /** Тариф разрешает этой роли бронировать. */
  open: boolean
}

export interface PhoneRow {
  id: string
  label: string
  name: string
  role: string
  state: 'on' | 'over' | 'staff' | 'relink' | 'off_wait' | 'off'
  linked: string
  used: string
  off: string
}

export interface PhonesData {
  on: boolean
  max: number
  /** Приём ведёт другой компьютер клиники — слова сервера. */
  elsewhere: ServerNotice | null
  staff: boolean
  staff_note: string
  people: PhonePerson[]
  phones: PhoneRow[]
  rez_by: { title: string; value: string; options: { value: string; label: string }[] }
  remote: ServerNotice | null
}

export interface PhoneWindow {
  id: string
  state: 'code' | 'compare' | 'refused' | 'expired'
  code: string
  qr: string
  left: number
  ios: boolean
  cod: string
  label: string
  name: string
  role: string
  role_label: string
  notice: ServerNotice | null
}

type Link = { window: PhoneWindow | null }

export const phonesApi = {
  list: (signal?: AbortSignal): Promise<ApiResult<PhonesData>> =>
    api.get<PhonesData>('/settings/phones', signal ? { signal } : {}),
  window: (signal: AbortSignal): Promise<ApiResult<Link>> => api.get<Link>('/settings/phones/link', { signal }),
  start: (uid: string): Promise<ApiResult<Link>> => api.post<Link>('/settings/phones/link', { uid }),
  end: (id: string, yes: boolean): Promise<ApiResult<PhonesData>> =>
    api.post<PhonesData>('/settings/phones/link/end', { id, yes }),
  off: (id: string): Promise<ApiResult<PhonesData>> =>
    api.post<PhonesData>(`/settings/phones/${encodeURIComponent(id)}/off`, {}),
  rezBy: (value: string): Promise<ApiResult<PhonesData>> => api.post<PhonesData>('/settings/phones/rez-by', { value }),
  here: (): Promise<ApiResult<undefined>> => api.post<undefined>('/settings/app-here', {}),
}
