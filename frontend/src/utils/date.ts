/** Даты в браузере: только арифметика и числовой формат — румынские слова приходят с сервера. */

/** ISO-дата, сдвинутая на `days`; полдень, а не полночь: у Кишинёва полночь при `toISOString()` уезжает на сутки. */
export function shift(iso: string, days: number): string {
  const d = iso ? new Date(`${iso}T12:00:00`) : new Date()
  d.setDate(d.getDate() + days)
  return d.toISOString().slice(0, 10)
}

/** `2026-09-24` → `24.09`: короткая подпись соседнего дня на кнопке. */
export function dm(iso: string): string {
  const [, m, d] = iso.split('-')
  return `${d}.${m}`
}
