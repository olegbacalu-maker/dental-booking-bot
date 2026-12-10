/* Подсветка приехавшей записи — ради неё журнал висит открытым на стойке. Свежее — «номера не было на экране
   в прошлый раз», не «недавно создано»: вернувшаяся из отмены подсветится, переехавшая на другой час — нет. */

/** Пометка: анимация 1.6 с плюс запас; снимает таймер, не `animationend` — при reduced-motion события не будет. */
export const FRESH_MS = 1800

/** Сколько держать пометку сменившегося статуса: анимация 1.2 с
 *  (`.gappt.moved` в panel.css) плюс запас. Снимает таймер — по той же
 *  причине, что и `fresh`. */
export const MOVED_MS = 1400

/** Сменившие статус — из разницы двух конвертов, не из щелчка: чужая смена видна как своя; первый показ — пусто. */
export function movedOf(
  prev: ReadonlyMap<string, string> | null, now: ReadonlyMap<string, string>,
): string[] {
  if (prev === null) return []
  const out: string[] = []
  for (const [id, status] of now) {
    const was = prev.get(id)
    if (was !== undefined && was !== status) out.push(id)
  }
  return out
}

/** Сколько держать галочку «Vin» на блоке: анимация 1.6 с (`.gappt.vin .gvin` в panel.css) плюс
 *  запас; снимает таймер — по той же причине, что и `fresh`. */
export const VIN_MS = 1800

/** Отметка блока для сравнения конвертов: канал важен — «Vin» ссылкой и звонок стойки различны. */
export const VIN_MARK = 'ok|sms'

/** Ответившие «Vin» ссылкой — из разницы двух конвертов, как `moved`; первый показ — пусто: ночные ответы не играют. */
export function vinOf(
  prev: ReadonlyMap<string, string> | null, now: ReadonlyMap<string, string>,
): string[] {
  if (prev === null) return []
  const out: string[] = []
  for (const [id, mark] of now) {
    const was = prev.get(id)
    if (mark === VIN_MARK && was !== undefined && was !== VIN_MARK) out.push(id)
  }
  return out
}

/** Ключ памяти дня. */
export function seenKey(day: string): string {
  return `dp_seen_${day}`
}

/** Что было на экране в прошлый раз. `null` — не смотрели вовсе. */
export function readSeen(day: string): string[] | null {
  try {
    const raw = sessionStorage.getItem(seenKey(day))
    const got: unknown = raw === null ? null : JSON.parse(raw)
    return Array.isArray(got) ? got.map(String) : null
  } catch {
    /* приватный режим, запрещённое хранилище, чужой мусор в ключе */
    return null
  }
}

export function writeSeen(day: string, ids: string[]): void {
  try {
    sessionStorage.setItem(seenKey(day), JSON.stringify(ids))
  } catch {
    /* приватный режим: подсветки не будет, но экран работает */
  }
}

/** Что приехало: номера, которых в прошлом снимке не было; первый показ дня (`seen === null`) — пусто, а не всё. */
export function freshOf(seen: readonly string[] | null, now: readonly string[]): string[] {
  if (seen === null) return []
  const was = new Set(seen)
  return now.filter((id) => !was.has(id))
}
