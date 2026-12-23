/** «1800», «12,50», «1.800», «1 800,50» → баны; пусто — `null`; не прочесть однозначно — NaN. */
export function toBani(s: string): number | null {
  const t = s.replace(/\s/g, ' ').trim()
  if (t === '') return null
  const grouped = /^[1-9]\d{0,2}(?:(?: \d{3})+(?:[.,]\d{0,2})?|(?:\.\d{3})+(?:,\d{0,2})?)$/.test(t)
  const plain = grouped ? t.replace(/[ .](?=\d{3}(?!\d))/g, '') : t
  return /^(?:\d+(?:[.,]\d{0,2})?|[.,]\d{1,2})$/.test(plain) ? Math.round(Number(plain.replace(',', '.')) * 100) : NaN
}

/** То же в целых леях: копейки — NaN. */
export function toLei(s: string): number | null {
  const b = toBani(s)
  return b === null ? null : b % 100 ? NaN : b / 100
}

/** Набор в поле целых леев: «1.800» сразу становится 1800, непонятное остаётся как набрано. */
export function typeLei(s: string): string {
  const t = s.replace(/[^\d.,\s]/g, '')
  return /\d[.\s]\d{3}\s*$/.test(t) && toLei(t) ? String(toLei(t)) : t
}
