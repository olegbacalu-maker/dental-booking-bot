/** Каким визит стоял на экране: сервер по нему видит, что визит уже изменили с другого компьютера (`appt_stale`). */
export interface Was {
  date: string
  time: string
  doctor?: string
  status?: string
}

export const STALE = 'appt_stale'

/* Своя команда прошла, а экран ещё показывает прежнее: это прежнее — не чужая правка. */
const OWN_MS = 5000
const own = new Map<number, { was: Was; at: number }>()

const alike = (a: Was, b: Was): boolean =>
  (['date', 'time', 'doctor', 'status'] as const).every((k) => !a[k] || !b[k] || a[k] === b[k])

/** Команда визиту `id` с «было»; `send` получает поле для тела запроса — пустое, если сверять не с чем. */
export async function withWas<T>(id: number, was: Was | undefined, send: (body: { was?: Was }) => Promise<T>): Promise<T> {
  const last = own.get(id)
  const mine = !!was && !!last && Date.now() - last.at < OWN_MS && alike(last.was, was)
  const r = await send(was && !mine ? { was } : {})
  if (was) own.set(id, { was, at: Date.now() })
  return r
}

/** Память живёт дольше экрана: проверкам — чистый лист. */
export const forgetOwn = (): void => own.clear()
