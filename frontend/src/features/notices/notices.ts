/**
 * Колокольчик в шапке: что приходит с сервера (`GET /api/notices`) и как сказать
 * время строки.
 *
 * Слова поводов — только сервера (`core/notices.py`): заголовок, текст, подпись
 * ссылки, «Spuneți directorului», подсказка пустого списка и подвал приезжают
 * готовыми. Здесь — подписи самой панели и время.
 */
import { api } from '../../services/api'
import { pollLive, type LiveResult } from '../../services/live'
import type { CereriMenu } from '../cereri/live'

export interface NoticeItem {
  /** Детерминирован: тот же на каждом опросе, новый — когда повод надо показать снова. */
  id: string
  /** `state` верно, пока не исправили, и уходит само; `event` случилось в момент. */
  kind: 'state' | 'event'
  icon: string
  tone: '' | 'warn' | 'brand'
  title: string
  text: string
  /** ЗАПИСАННОЕ время, UTC ISO: у состояния «с какого», у события — когда случилось. */
  at: string
  /** Путь экрана; пусто — переходить некуда (экран закрыт этому человеку). */
  open: string
  act: string | null
  tell: string | null
  /** Кнопка действия прямо в строке — формой на серверный маршрут (обновление у того,
   *  кому директор дал право, но не весь экран Stare sistem); null — кнопки нет. */
  run: { label: string; action: string } | null
  unread: boolean
}

export interface NoticeList {
  items: NoticeItem[]
  unread: number
  /** Подсказка пустого списка — что сюда приходит этому человеку. */
  empty: string
  /** Строка правила внизу панели. */
  foot: string
  /** Пункт меню «Cereri» тем же опросом; нет поля — раздела нет. */
  cereri?: CereriMenu
}

/** Опрос раз в минуту: состояние меняется редко, а живой журнал ходит своей дверью. */
export const NOTICES_MS = 60_000

export function pollNotices(tag: string, signal?: AbortSignal): Promise<LiveResult<NoticeList>> {
  return pollLive<NoticeList>('/notices', tag, signal)
}

/** «Прочитано»: строки, по которым нажали, или все. Ответ — свежий список. */
export async function markRead(what: { ids: string[] } | { all: true }): Promise<NoticeList | null> {
  const r = await api.post<NoticeList>('/notices/read', what)
  return r.data ?? null
}

const p2 = (n: number) => String(n).padStart(2, '0')

/** Число на значке: от десяти — «9+». */
export function badge(n: number): string {
  return n > 9 ? '9+' : String(n)
}

/** Части даты в поясе клиники (`runtime.tz`), не устройства. */
function parts(d: Date, tz: string): { y: number; m: number; d: number; hm: string } {
  try {
    const f = new Intl.DateTimeFormat('en-CA', {
      timeZone: tz || undefined, year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    })
    const o: Record<string, string> = {}
    for (const x of f.formatToParts(d)) o[x.type] = x.value
    return { y: Number(o.year), m: Number(o.month), d: Number(o.day), hm: `${o.hour ?? ''}:${o.minute ?? ''}` }
  } catch {
    return { y: d.getFullYear(), m: d.getMonth() + 1, d: d.getDate(), hm: `${p2(d.getHours())}:${p2(d.getMinutes())}` }
  }
}

/**
 * Когда: «azi, 10:05», «ieri, 23:14», раньше — «28.11, 09:03»; у состояния, которое
 * длится с прошлых дней, — «din 28.11, 09:03». Считает клиент по записанному `at`:
 * сервер не кладёт в ответ «сейчас», иначе отпечаток менялся бы каждый опрос.
 */
export function when(it: Pick<NoticeItem, 'at' | 'kind'>, tz: string, now: Date = new Date()): string {
  const at = new Date(it.at)
  if (Number.isNaN(at.getTime())) return ''
  const a = parts(at, tz)
  const n = parts(now, tz)
  const days = Math.round((Date.UTC(n.y, n.m - 1, n.d) - Date.UTC(a.y, a.m - 1, a.d)) / 86_400_000)
  if (days === 0) return `azi, ${a.hm}`
  if (days === 1) return `ieri, ${a.hm}`
  const day = `${p2(a.d)}.${p2(a.m)}`
  return `${it.kind === 'state' ? 'din ' : ''}${day}, ${a.hm}`
}
