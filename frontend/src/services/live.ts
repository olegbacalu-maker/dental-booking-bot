/* Живой канал данными: транспорт и правило «что делать с ответом». Не `api.request`: два исхода из четырёх
   без тела (204 там — «ошибка сервера»), и заголовки свои — `X-DP-Hash`, `X-DP-V`. */
import { type ApiEnvelope } from '../types/api'

/** Период опроса живого канала. */
export const LIVE_MS = 12_000

/** Снимок ответа канала. `fresh: false` — это 204 «состояние прежнее». */
export interface LivePoll<T> {
  fresh: boolean
  data: T | null
  /** Отпечаток состояния: его же клиент пришлёт следующим запросом. */
  tag: string
  /** Версия программы. Разошлась со своей — exe обновили под открытой вкладкой. */
  version: string
}

/** Исход запроса — ни один не исключение: опрос идёт весь день, перезапуск сервера — не ошибка экрана. */
export type LiveResult<T> =
  | { kind: 'ok'; poll: LivePoll<T> }
  /** 401 или редирект на форму входа: сессия кончилась. */
  | { kind: 'signout' }
  /** Сеть молчит или движок отвечает не тем: молча ждём следующего тика. */
  | { kind: 'offline' }
  /** Ответ, которого клиент не понимает (422 и подобное): опрос прекращаем. */
  | { kind: 'broken'; status: number }

const LIVE_TAG = 'X-DP-Hash'
const LIVE_V = 'X-DP-V'

/** Один запрос живого канала. Путь — без `/api`, как у `api.get`. */
export async function pollLive<T>(
  path: string,
  tag: string,
  signal?: AbortSignal,
): Promise<LiveResult<T>> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method: 'GET',
      credentials: 'same-origin',
      // редирект не глотать: 303 на форму входа приехал бы 200 с HTML, и опрос замер бы молча
      redirect: 'manual',
      // у WebView2 и туннеля свои кеши: «не менялось» пришло бы от кеша, а не от движка
      cache: 'no-store',
      ...(signal ? { signal } : {}),
      ...(tag ? { headers: { [LIVE_TAG]: tag } } : {}),
    })
  } catch {
    return { kind: 'offline' }
  }

  if (response.type === 'opaqueredirect' || response.status === 401) {
    return { kind: 'signout' }
  }

  const head = (name: string) => response.headers.get(name) ?? ''
  const meta = { tag: head(LIVE_TAG), version: head(LIVE_V) }

  // 204 — неподвижность экрана, а не пустой ответ: заголовки те же, и обновление exe видно в тихий день
  if (response.status === 204) return { kind: 'ok', poll: { fresh: false, data: null, ...meta } }

  if (response.status !== 200) {
    // 5xx — движок перезапускается после тихого обновления: это «подождать», а
    // не «сломалось». 4xx — клиент просит то, чего сервер не понимает.
    return response.status >= 500
      ? { kind: 'offline' }
      : { kind: 'broken', status: response.status }
  }

  let envelope: ApiEnvelope<T> | null
  try {
    envelope = (await response.json()) as ApiEnvelope<T>
  } catch {
    return { kind: 'offline' }
  }
  if (!envelope?.ok || envelope.data === undefined) return { kind: 'offline' }
  return { kind: 'ok', poll: { fresh: true, data: envelope.data, ...meta } }
}

/** Что экран обязан сделать с ответом. */
export type LiveAction<T> =
  /** Ничего: состояние прежнее, или связи нет, или человек сейчас тащит. */
  | { do: 'keep' }
  | { do: 'apply'; data: T; tag: string }
  /** Полная перезагрузка адреса: под вкладкой поменялось то, что она не может
   *  доиграть сама, — версия программы. */
  | { do: 'reload'; why: 'version' }
  /** Сессия кончилась: уходим на вход. */
  | { do: 'leave' }
  /** Опрос прекращаем и говорим об этом словом, а не молчим. */
  | { do: 'stop'; why: 'broken' | 'not-live' }

export interface LiveSelf {
  /** Версия, с которой загружена страница: `document.body.dataset.v`. */
  version: string
}

/** Правило живого канала, чистая функция; порядок веток несущий: `hold` выше перезагрузки — блок под мышью. */
export function nextLive<T>(
  res: LiveResult<T>,
  self: LiveSelf,
  hold = false,
): LiveAction<T> {
  if (res.kind === 'signout') return { do: 'leave' }
  if (res.kind === 'offline') return { do: 'keep' }
  if (res.kind === 'broken') return { do: 'stop', why: 'broken' }
  if (hold) return { do: 'keep' }

  const { poll } = res
  // версия — раньше состояния: новые данные в страницу со старым кодом и CSS не вклеивать
  if (poll.version && self.version && poll.version !== self.version) {
    return { do: 'reload', why: 'version' }
  }
  if (!poll.fresh) return { do: 'keep' }
  // `live:false` по проводу сегодня недостижим; ветка явная: молча замерший экран неотличим от живого
  const data = poll.data as (T & { live?: boolean }) | null
  if (data && data.live === false) return { do: 'stop', why: 'not-live' }
  if (data === null) return { do: 'keep' }
  return { do: 'apply', data, tag: poll.tag }
}
