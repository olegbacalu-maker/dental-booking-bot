import type { ServerNotice } from '../../components/Notice'
import { api, type ApiResult } from '../../services/api'
import type { StatusAction } from './day'
import { withWas, type Was } from './was'

/* Экран «у кресла» ничего не решает сам: кто в кресле, кто не завершён, очередь и кнопки статуса —
   ответ сервера (`api_chair`, правило — `schedule/chair.py`). */

/** Строка — та же, что у повестки панели (`panel.agenda`): слово статуса
    приходит готовым, второго словаря статусов в браузере нет. */
export interface ChairItem {
  id: number
  time: string
  dur: number
  name: string
  service: string
  status: string
  badge: { cls: string; label: string }
  urgent: boolean
  bar: string
  state: 'future' | 'current' | 'past' | null
  clickable: boolean
  patient_id: number | null
  wait_since: number | null
  room_id?: string
}

export interface ChairDoctor {
  dk: string
  name: string
}

export interface ChairData {
  date: string
  today?: boolean
  doctors: ChairDoctor[]
  /** `null` — врач не выбран: ни в адресе, ни привязкой учётки. */
  doctor: ChairDoctor | null
  chair: ChairItem | null
  /** Сидящие по кабинетам врача (по одному на кабинет); `chair` — последний. */
  chairs?: ChairItem[]
  rooms?: { id: string; name: string }[]
  /** Заведены в кабинет раньше того, кто в кресле, и не завершены. */
  stale: ChairItem[]
  queue: ChairItem[]
  actions: Record<string, StatusAction[]>
  /** Подсказка сервера: учётка врача без привязки — ничьё кресло, выбирать некого (`doctors` пуст). */
  notice?: ServerNotice | null
}

const query = (doctor: string) => (doctor ? `?doctor=${encodeURIComponent(doctor)}` : '')

export const chair = {
  get: (doctor: string, signal?: AbortSignal): Promise<ApiResult<ChairData>> =>
    api.get<ChairData>(`/chair${query(doctor)}`, signal ? { signal } : {}),
  /** Исход визита — тот же маршрут, что у журнала; ответ экрану не нужен:
      следом он перечитывает кресло. */
  status: (id: number, to: string, seen: Was) =>
    withWas(id, seen, { status: to }, (was) => api.post<unknown>(`/schedule/appointments/${id}/status`, { to, was })),
}
