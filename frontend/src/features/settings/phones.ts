import { api, type ApiResult } from '../../services/api'
import type { ServerNotice } from '../../components/Notice'

/* Формы ответов — bot/app/modules/settings/phones.py. */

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

export interface PhonePerson {
  uid: string
  /** Номер человека на сервере; пусто — телефона у него ещё не было. */
  om: string
  name: string
  role: string
  role_label: string
  /** Телефон подключить можно; нельзя — причина в `why`. */
  gata: boolean
  why: string
  /** Остаётся, когда мест меньше, чем людей: директор или выбранный. */
  ramane: boolean
  peste: boolean
  /** Сегодня упёрся в дневной предел чтения фиш. */
  limita: boolean
  phones: PhoneRow[]
  sees: string
  vede: string[]
  nu_vede: string[]
  /** Условия, которые директор отмечает до кода. */
  ack: string[]
}

export interface CopyState {
  on: boolean
  /** `prima`, `la_zi`, `ramane`, `se_sterge`, `oprita` или код отказа — слова тогда в `notice`. */
  stare: string
  /** Файл ключей откатили: первой стоит «Schimbă cheile». */
  stale: boolean
  notice: ServerNotice | null
  rekey: boolean
  /** Фиш, принятых сервером; `null` — после запуска ещё сверяется. */
  fise: number | null
  /** Фиш, которые программа отправляет. */
  total: number
  at: { zi: string; ora: string; ms: number } | null
  /** Фиш, которые не удалось отправить. */
  failed: number
  /** Выключена, а на сервере ещё лежит: файл ключей пропал. */
  left: boolean
  /** Когда сервер ответил, что копию стёр. */
  erased: { zi: string; ora: string; ms: number } | null
  /** Чего не хватает, чтобы включить: опция или согласие; не знаем — `null`. */
  need: ServerNotice | null
}

export interface PhonesData {
  max: number
  /** Людей с работающим телефоном. */
  n: number
  /** До какого дня выбрать, кто остаётся; пусто — мест хватает. */
  until: string
  people: PhonePerson[]
  /** Телефоны тех, кого в списке людей уже нет. */
  others: PhoneRow[]
  copy: CopyState
  /** Дата текста условий: возвращается с запросом кода. */
  ack: string
  elsewhere: ServerNotice | null
  account: string | null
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
type Reply = Promise<ApiResult<PhonesData>>

export const isOff = (p: PhoneRow): boolean => p.state === 'off' || p.state === 'off_wait'
export const hasPhone = (p: PhonePerson): boolean => p.phones.some((t) => !isOff(t))
/** Копия на сервере целая: подключённому телефону есть что открыть. */
export const copyReady = (c: CopyState): boolean => c.stare === 'la_zi' || c.stare === 'ramane'

/** Отказы, на которые отвечает кабинет: стоят на экране со ссылкой туда, а не гаснут плашкой. */
export const IN_ACCOUNT = ['opt_off', 'opt_neplatit', 'no_acord']

const post = (path: string, body: object): Reply => api.post<PhonesData>(`/settings/phones${path}`, body)

export const phonesApi = {
  list: (signal?: AbortSignal): Reply => api.get<PhonesData>('/settings/phones', signal ? { signal } : {}),
  window: (signal: AbortSignal): Promise<ApiResult<Link>> => api.get<Link>('/settings/phones/link', { signal }),
  start: (uid: string, ack: string): Promise<ApiResult<Link>> => api.post<Link>('/settings/phones/link', { uid, ack }),
  end: (id: string, yes: boolean): Reply => post('/link/end', { id, yes }),
  off: (id: string): Reply => post(`/${encodeURIComponent(id)}/off`, {}),
  lost: (id: string): Reply => post(`/${encodeURIComponent(id)}/lost`, {}),
  personOff: (om: string): Reply => post(`/person/${encodeURIComponent(om)}/off`, {}),
  allOff: (): Reply => post('/all-off', {}),
  keep: (om: string[]): Reply => post('/keep', { om }),
  copy: (on: boolean): Reply => post('/copy', { on }),
  check: (): Reply => post('/copy/check', {}),
  keys: (): Reply => post('/copy/keys', { yes: true }),
  here: (): Promise<ApiResult<undefined>> => api.post<undefined>('/settings/app-here', {}),
}
