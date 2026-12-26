/** Каким визит стоял на экране: сервер по нему видит, что визит уже изменили с другого компьютера. */
export interface Was {
  date: string
  time: string
  doctor?: string
  status?: string
}

/** Визит уже не такой: `routes._STALE` сервера; слово отказа одно, экран перечитывает себя на любом. */
const STALE = new Set(['appt_stale', 'appt_moved', 'appt_cancelled', 'appt_came', 'appt_closed'])
export const isStale = (code: string | undefined): boolean => STALE.has(code ?? '')

/* Своя команда прошла, а экран ещё показывает прежнее: это прежнее — не чужая правка. */
const OWN_MS = 5000
const own = new Map<number, { seen: Was; now: Was; at: number }>()
const going = new Map<number, Promise<unknown>>()

const alike = (a: Was, b: Was): boolean =>
  (['date', 'time', 'doctor', 'status'] as const).every((k) => !a[k] || !b[k] || a[k] === b[k])

/** Команда визиту `id`: `seen` — что на экране, `change` — чем он станет; `send` получает «было» для тела запроса. */
export async function withWas<T>(id: number, seen: Was, change: Partial<Was>, send: (was: Was) => Promise<T>): Promise<T> {
  // щелчок раньше ответа на прошлую команду этому же визиту ждёт её исхода
  while (going.has(id)) await going.get(id)?.catch(() => undefined)
  const last = own.get(id)
  const was = last && Date.now() - last.at < OWN_MS && alike(last.seen, seen) ? { ...seen, ...last.now } : seen
  const run = send(was)
  going.set(id, run)
  try {
    const r = await run
    own.set(id, { seen, now: { ...was, ...change }, at: Date.now() })
    return r
  } finally {
    going.delete(id)
  }
}

/** Память живёт дольше экрана: проверкам — чистый лист. */
export const forgetOwn = (): void => { own.clear(); going.clear() }
