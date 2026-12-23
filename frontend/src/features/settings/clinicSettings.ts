import { api, type ApiResult } from '../../services/api'

/** Что отдаёт GET /api/settings/clinic (bot/app/modules/settings/api.py). */
export interface ClinicSettings {
  name: string
  phone: string
  address: { ro: string; ru: string }
  /** Юрлицо и IDNO — только для подписываемых бумаг (acord, 043/e); пусто = имя и жёлтый пропуск. */
  legal_name: string
  idno: string
  /** Профиль ещё шаблонный (демо-данные) — экран показывает `hint`. */
  template: boolean
  /** Текст подсказки для шаблонного профиля — тот же, что в баннере каркаса. */
  hint: string
}

/** Что принимает POST. */
export type ClinicForm = Pick<ClinicSettings, 'name' | 'phone' | 'address' | 'legal_name' | 'idno'>

/** Тело записи — только тронутое; `was` — значения, которые экран показывал до правки. */
export type ClinicTouched = Partial<Omit<ClinicForm, 'address'>> & { address?: Partial<ClinicForm['address']> }
export type ClinicSave = ClinicTouched & { was: ClinicTouched }

/** Слой данных экрана: только адреса и типы, никакой логики. */
export const clinicSettings = {
  load: (signal?: AbortSignal): Promise<ApiResult<ClinicSettings>> =>
    api.get<ClinicSettings>('/settings/clinic', signal ? { signal } : {}),
  save: (form: ClinicSave): Promise<ApiResult<ClinicSettings>> =>
    api.post<ClinicSettings>('/settings/clinic', form),
}
