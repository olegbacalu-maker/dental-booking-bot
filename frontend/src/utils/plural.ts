/** Форма при числе: 1 — «1 zi»; 0, 2–19 и окончания 01–19 — «105 zile»; прочее — «20 de zile». Слова — у экрана. */
export type RoForm = 'one' | 'few' | 'many'

export function roForm(n: number): RoForm {
  const a = Math.abs(Math.trunc(n))
  if (a === 1) return 'one'
  const tail = a % 100
  return a >= 20 && (tail === 0 || tail >= 20) ? 'many' : 'few'
}

/** Строка нужной формы; `{n}` в ней заменяется числом. */
export function roCount(n: number, forms: Record<RoForm, string>): string {
  return forms[roForm(n)].replace('{n}', String(n))
}
